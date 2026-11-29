import copy
import json
import math
import os
import random
import pytest
from scripts.server import diagnostic_saturation_solver as solver
from tests.diagnostic_design_http_fixture import design_http_server
from urllib.request import build_opener,HTTPCookieProcessor,Request
from urllib.error import HTTPError

def _sweep(direction,seed,*,mode="saturated",noise=.008,low=-.8,high=1.0,amplitude=1.0,n=96,weak=False):
    rng=random.Random(20261129+seed*101)
    lo,hi=(-.4,.4) if weak else (-2.0,2.0)
    x=[lo+(hi-lo)*i/(n-1) for i in range(n)]
    if direction=="DECREASING":x.reverse()
    y=[]
    for u in x:
        if mode=="linear":response=.2+1.1*u
        elif mode=="one_sided":response=.2+1.1*min(u,high)
        else:response=.2+1.1*min(max(u,low),high)
        if mode=="hysteresis":response+=.24 if direction=="INCREASING" else -.24
        y.append(response+rng.gauss(0.0,noise))
    return {"time_s":[round(.1*i,6) for i in range(n)],"input":x,"output":y}

def fixture(mode="saturated",noise=.008,weak=False):
    train=[];validation=[]
    for i in range(8):
        direction="INCREASING" if i%2==0 else "DECREASING"
        row=_sweep(direction,i,mode=mode,noise=noise,weak=weak)
        train.append({"sequence_id":"train_"+str(i),"scenario_id":"train_scenario_"+str(i),
            "role":"TRAIN_NORMAL_SIMULATION","sweep_direction":direction,**row})
    for i in range(8):
        direction="INCREASING" if i%2==0 else "DECREASING"
        row=_sweep(direction,20+i,mode=mode,noise=noise,weak=weak)
        validation.append({"sequence_id":"validation_"+str(i),"scenario_id":"validation_scenario_"+str(i),
            "role":"VALIDATION_NORMAL_SIMULATION","sweep_direction":direction,**row})
    experiments=[]
    for i,direction in enumerate(("INCREASING","DECREASING")):
        row=_sweep(direction,50+i,mode=mode,noise=noise,weak=weak)
        experiments.append({"experiment_id":"calibration_"+direction.lower(),"input_profile":row["input"],
            "initial_input":row["input"][0],"initial_output":0.0,"sweep_direction":direction,
            "repeats":1,"unit_cost":.2,"execution_mode":"OFFLINE_REPLAY","safety_eligible":True,
            "observed_output":row["output"],"observation_role":"SIMULATION_REPLAY_CALIBRATION",
            "scenario_id":"calibration_scenario_"+str(i)})
    for i,direction in enumerate(("INCREASING","DECREASING")):
        row=_sweep(direction,60+i,mode=mode,noise=noise,weak=weak)
        experiments.append({"experiment_id":"probe_"+direction.lower(),"input_profile":row["input"],
            "initial_input":row["input"][0],"initial_output":0.0,"sweep_direction":direction,
            "repeats":1,"unit_cost":1.0,"execution_mode":"SIMULATION","safety_eligible":True})
    return {
        "schema":solver.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False},
        "hypothesis":{"id":"H_sat","family":"saturation",
            "driver":{"id":"C1","name":"command_u","unit":"V"},
            "response":{"id":"C2","name":"response_y","unit":"N"},
            "support_status":"HYPOTHESIS_ONLY","scope":"conditional",
            "evidence":[{"id":"S1","text":"输入增大后，输出在上下工作边界附近呈现平台。"}],
            "contradictions":[],"assumption_codes":["input_range"],"signal_codes":["saturation_plateau"],
            "simulator_contract":{"adapter":solver.MODEL_ID,"model_scope":"two_sided_static_memoryless","ready_for_isgn":False},
            "proposal_is_evidence":False,"execution_authorized":False},
        "source_evidence":[{"id":"S1","text":"输入增大后，输出在上下工作边界附近呈现平台。"}],
        "training_sequences":train,"validation_sequences":validation,
        "experiments":experiments,"remaining_budget":2.0
    }

def test_saturation_solver_builds_two_model_bank_and_validation_receipt():
    active,receipt=solver.build_active_request(fixture())
    assert receipt["model"]==solver.MODEL_ID
    assert receipt["hypothesis_family"]=="saturation"
    assert len(active["particles"])==16
    assert {x["structure_id"] for x in active["particles"]}=={"affine_reference","saturated_candidate"}
    assert len(active["observations"])==2
    assert len(active["bank"])==64
    assert receipt["validation_report"]["validation_sequences"]==8
    assert receipt["validation_report"]["validation_used_for_fitting"] is False
    assert receipt["validation_report"]["validation_used_as_isgn_observation"] is False
    assert receipt["hypothesis_space_coverage_complete"] is False
    assert receipt["execution_authorized"] is False
    assert "one-sided saturation" in receipt["not_supported"]
    assert receipt["full_data_fit"]["plateau_slope_ratio"]<.35

def test_saturation_solver_detects_two_sided_plateau_and_beats_affine():
    _,receipt=solver.build_active_request(fixture())
    report=receipt["validation_report"]
    assert report["validation_coverage"]["passed"] is True
    assert report["directional_consistency"]["directional_dependence_suspected"] is False
    assert report["selection_status"]=="SUPPORTED_SATURATION_PREDICTIVE_GAIN"
    fit=receipt["full_data_fit"]
    assert abs(fit["lower_limit"]-(-.8))<.5
    assert abs(fit["upper_limit"]-1.0)<.5
    assert report["median_relative_rmse_gain"]>.05

def test_linear_response_does_not_force_a_saturation_claim():
    _,receipt=solver.build_active_request(fixture(mode="linear"))
    report=receipt["validation_report"]
    with pytest.raises(ValueError,match="平坦平台"):
        solver.build_active_request(fixture(mode="linear"))

def test_high_noise_reports_uncertainty_without_claiming_device_accuracy():
    _,receipt=solver.build_active_request(fixture(noise=.035))
    report=receipt["validation_report"]
    assert report["bootstrap_replicates"]==2000
    assert report["relative_gain_confidence_interval"][0]<=report["relative_gain_confidence_interval"][1]
    assert report["physical_mechanism_certified"] is False

def test_weak_excitation_without_plateaus_is_rejected():
    with pytest.raises(ValueError,match="平坦平台"):
        solver.build_active_request(fixture(weak=True))

def test_directional_dependence_abstains_instead_of_claiming_static_saturation():
    _,receipt=solver.build_active_request(fixture(mode="hysteresis"))
    report=receipt["validation_report"]
    assert report["directional_consistency"]["directional_dependence_suspected"] is True
    assert report["selection_status"]=="HYSTERESIS_OR_DIRECTION_DEPENDENCE_REVIEW_REQUIRED"
    assert report["selected_model"]=="NONE_REVIEW_REQUIRED"

def test_validation_outputs_never_change_training_fit():
    request=fixture()
    _,before=solver.build_active_request(request)
    changed=copy.deepcopy(request)
    for sequence in changed["validation_sequences"]:
        sequence["output"]=[x+1.5 for x in sequence["output"]]
    _,after=solver.build_active_request(changed)
    assert before["fit_models"]==after["fit_models"]
    assert before["validation_report"]!=after["validation_report"]

@pytest.mark.parametrize("mutate",[
    lambda q:q["training_sequences"][0].update(role="FINAL_TEST"),
    lambda q:q["validation_sequences"][0].update(scenario_id=q["training_sequences"][0]["scenario_id"]),
    lambda q:q["validation_sequences"][0].update(sweep_direction="DECREASING"),
    lambda q:q["experiments"][0].update(scenario_id=q["validation_sequences"][0]["scenario_id"]),
    lambda q:q["experiments"][0].update(execution_mode="LIVE"),
    lambda q:q["truth_quarantine"].update(true_structure_loaded=True),
    lambda q:q["hypothesis"].update(family="hysteresis"),
    lambda q:q["hypothesis"].update(signal_codes=["directional_hysteresis"]),
])
def test_saturation_solver_rejects_truth_leakage_or_out_of_contract_inputs(mutate):
    request=fixture();mutate(request)
    with pytest.raises((ValueError,TypeError)):
        solver.build_active_request(request)

def test_saturation_solver_http_endpoint_requires_auth_and_runs_real_solver(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        pytest.skip("optional exact-source runtime not prepared")
    with design_http_server(tmp_path) as (url,_):
        endpoint=url+"/api/v2/diagnostic-design/saturation-solver"
        client=build_opener(HTTPCookieProcessor())
        def post(path,payload):
            raw=json.dumps(payload,ensure_ascii=False).encode()
            with client.open(Request(path,data=raw,headers={"Content-Type":"application/json"}),timeout=90) as response:
                return json.load(response)
        with pytest.raises(HTTPError) as denied:post(endpoint,fixture())
        assert denied.value.code==401
        for op in ("setup","login"):
            post(url+"/api/auth/"+op,{"username":"fixture-admin","password":"Fixture-password-123"})
        result=post(endpoint,fixture())
        assert result["solver_receipt"]["model"]==solver.MODEL_ID
        assert result["active_discovery"]["generation_calls"]==0
        assert result["execution_authorized"] is False
        with pytest.raises(HTTPError) as invalid:post(endpoint,{**fixture(),"truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":True}})
        assert invalid.value.code==400
