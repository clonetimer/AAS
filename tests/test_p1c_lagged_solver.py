import copy
import math
import os
import pytest
from scripts.server import diagnostic_lagged_solver as solver
from tests.diagnostic_design_http_fixture import design_http_server
from urllib.request import build_opener,HTTPCookieProcessor,Request
from urllib.error import HTTPError
import json

def _series(delay,phase,steps=72):
    u=[0.45*math.sin(.11*t+phase)+.22*math.cos(.047*t+phase*.7)+(0.18 if t>24+int(phase*2) else 0.0) for t in range(steps)]
    y=[];prev=0.0
    for t in range(steps):
        delayed=u[t-delay] if t>=delay else 0.0
        prev=.1+.76*prev+.21*delayed+.002*math.sin(.31*t+phase)
        y.append(prev)
    return u,y

def fixture():
    train=[]
    for i,phase in enumerate((0.0,.7,1.4,2.1)):
        u,y=_series(2,phase)
        train.append({"sequence_id":"normal_"+str(i),"scenario_id":"train_scenario_"+str(i),"role":"TRAIN_NORMAL_SIMULATION",
                      "time_s":[round(.1*t,6) for t in range(len(u))],"input":u,"output":y})
    weak=[0.0]*8+[.25]*40+[0.0]*24
    strong=[0.0]*8+[2.0]*24+[-1.0]*16+[0.0]*24
    observed=[];previous=0.0
    for t,value in enumerate(weak):
        delayed=weak[t-2] if t>=2 else 0.0
        previous=.1+.76*previous+.21*delayed+.002*math.sin(.31*t+.3)
        observed.append(previous)
    validation=[]
    for i,phase in enumerate((2.8,3.5,4.2,4.9)):
        u,y=_series(2,phase)
        validation.append({"sequence_id":"validation_"+str(i),"scenario_id":"validation_scenario_"+str(i),"role":"VALIDATION_NORMAL_SIMULATION",
                           "time_s":[round(.1*t,6) for t in range(len(u))],"input":u,"output":y})
    return {
        "schema":solver.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False},
        
        "hypothesis":{"id":"H2","family":"lagged_response",
            "driver":{"id":"C1","name":"input_u","unit":"V"},
            "response":{"id":"C2","name":"output_y","unit":"degC"},
            "support_status":"HYPOTHESIS_ONLY","scope":"lagged",
            "evidence":[{"id":"S1","text":"响应相对于输入存在可观察的时间滞后。"}],
            "contradictions":[],"assumption_codes":["time_history"],"signal_codes":["lag_response"],
            "simulator_contract":{"adapter":"NEW_SOLVER_ADAPTER_REQUIRED","inputs":["time_history","sampling_interval","lagged_input_output_pairs"],"outputs":["lag_response"],"assumptions":["time_history"],"requires_operator_model_review":True,"requires_simulation_bank":True,"ready_for_isgn":False},
            "proposal_is_evidence":False,"execution_authorized":False},
        "source_evidence":[{"id":"S1","text":"响应相对于输入存在可观察的时间滞后。"}],
        "training_sequences":train,"validation_sequences":validation,"max_delay_samples":3,
        "experiments":[
            {"experiment_id":"calibration_replay","input_profile":weak,"initial_input":0.0,"initial_output":0.0,
             "repeats":1,"unit_cost":.2,"execution_mode":"OFFLINE_REPLAY","safety_eligible":True,
             "observed_output":observed,"observation_role":"SIMULATION_REPLAY_CALIBRATION","scenario_id":"calibration_scenario_0"},
            {"experiment_id":"weak","input_profile":weak,"initial_input":0.0,"initial_output":0.0,
             "repeats":1,"unit_cost":1.0,"execution_mode":"SIMULATION","safety_eligible":True},
            {"experiment_id":"strong","input_profile":strong,"initial_input":0.0,"initial_output":0.0,
             "repeats":1,"unit_cost":1.0,"execution_mode":"SIMULATION","safety_eligible":True}
        ],
        "remaining_budget":2.0
    }

def test_lagged_solver_builds_evidence_bound_isgn_bank():
    request=fixture()
    active,receipt=solver.build_active_request(request)
    assert receipt["model"]==solver.MODEL_ID
    assert len(receipt["hypothesis_bundle_sha256"])==64
    assert receipt["hypothesis_space_coverage_complete"] is False
    assert receipt["training_sequences"]==4
    report=receipt["validation_report"]
    assert report["validation_sequences"]==4 and report["training_validation_scenario_overlap"] is False
    assert report["validation_used_for_fitting"] is False and report["validation_used_as_isgn_observation"] is False
    assert report["forecast_mode"]=="FREE_RUN_RECURSIVE_NO_TEACHER_FORCING"
    assert report["selected_delay_samples"]==2
    assert report["selection_status"]=="PROVISIONAL_BEST_ON_SMALL_VALIDATION_SET"
    assert report["validation_sample_size_interpretation"]=="EXPLORATORY_SMALL_N"
    assert report["scenario_independence_verified"] is False
    assert any(x["delay_samples"]==2 and x["status"]=="PROVISIONAL_PREDICTIVE_GAIN_SMALL_N" for x in report["comparisons"])
    assert len(receipt["delay_structures"])>=2
    assert {x["delay_samples"] for x in receipt["delay_structures"]}.issubset({0,1,2,3})
    assert len(active["particles"])==receipt["particle_count"]<=16
    assert len(active["bank"])==len(active["particles"])*3
    assert len(active["observations"])==1
    assert all(len(s)==8 for row in active["bank"] for s in row["samples"])
    assert all(row["execution_mode"]!="LIVE" for row in active["experiments"])

def test_lagged_solver_actual_pinned_isgn_and_dor(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        pytest.skip("optional exact-source runtime not prepared")
    result=solver.run_solver(tmp_path,fixture())
    assert result["schema"]==solver.RESULT_SCHEMA
    assert result["active_discovery"]["provider_commit"]=="604fea653fb9f3f640ac2693496fff24d5dcd097"
    assert result["active_discovery"]["observations_used"]==1
    assert result["active_discovery"]["generation_calls"]==0
    assert result["active_discovery"]["input_tokens"]==result["active_discovery"]["output_tokens"]==0
    assert result["active_discovery"]["execution_authorized"] is False
    assert result["solver_receipt"]["model"]==solver.MODEL_ID
    assert result["solver_receipt"]["hypothesis_space_coverage_complete"] is False
    assert result["active_discovery"]["advisory"]["identifiability_status"]!="UNIQUE_SUPPORTED"
    assert result["execution_authorized"] is False and result["diagnosis_claim_allowed"] is False
    # Raw training sequences and raw output vectors are not copied into the receipt.
    assert result["solver_receipt"]["training_sequences"]==4
    assert result["solver_receipt"]["validation_report"]["validation_used_for_fitting"] is False
    assert result["solver_receipt"]["validation_report"]["selected_delay_samples"]==2
    assert result["solver_receipt"]["validation_report"]["validation_sample_size_interpretation"]=="EXPLORATORY_SMALL_N"
    assert "observed_output" not in json.dumps(result["solver_receipt"])
    assert "input_profile" not in json.dumps(result["solver_receipt"])

@pytest.mark.parametrize("mutate",[
    lambda q:q["hypothesis"].update(family="hysteresis"),
    lambda q:q["hypothesis"].update(assumption_codes=["normal_only"]),
    lambda q:q["hypothesis"].update(scope="all"),
    lambda q:q["hypothesis"].update(evidence=[{"id":"S99","text":"fabricated"}]),
    lambda q:q["training_sequences"][0].update(role="FINAL_TEST"),
    lambda q:q["training_sequences"][0]["time_s"].__setitem__(2,99.0),
    lambda q:q["experiments"][0].update(execution_mode="LIVE"),
    lambda q:q["experiments"][0].update(observation_role="FINAL_TEST"),
    lambda q:q.update(max_delay_samples=4),
    lambda q:q["truth_quarantine"].update(true_structure_loaded=True),
])
def test_lagged_solver_refuses_out_of_contract_inputs(mutate):
    request=fixture();mutate(request)
    with pytest.raises((ValueError,TypeError)):
        solver.build_active_request(request)

def test_lagged_solver_http_endpoint_requires_auth_and_runs_real_solver(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        pytest.skip("optional exact-source runtime not prepared")
    with design_http_server(tmp_path) as (url,_):
        endpoint=url+"/api/v2/diagnostic-design/lagged-solver"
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
        with pytest.raises(HTTPError) as invalid:post(endpoint,{**fixture(),"truth_quarantine":{"truth_channels_allowed":True,"held_out_truth_loaded":False,"true_structure_loaded":False}})
        assert invalid.value.code==400


def test_lagged_solver_validation_is_not_used_for_parameter_fitting():
    request=fixture()
    _,original=solver.build_active_request(request)
    changed=copy.deepcopy(request)
    for sequence in changed["validation_sequences"]:
        sequence["output"]=[x+3.0 for x in sequence["output"]]
    _,altered=solver.build_active_request(changed)
    assert original["delay_structures"]==altered["delay_structures"]
    assert original["validation_report"]!=altered["validation_report"]

@pytest.mark.parametrize("mutate",[
    lambda q:q["validation_sequences"][0].update(role="FINAL_TEST"),
    lambda q:q["validation_sequences"][0].update(scenario_id=q["training_sequences"][0]["scenario_id"]),
    lambda q:q["validation_sequences"][0]["time_s"].__setitem__(3,-1.0),
    lambda q:q["validation_sequences"].pop(),
    lambda q:q["experiments"][0].update(scenario_id=q["validation_sequences"][0]["scenario_id"]),
])
def test_lagged_solver_rejects_validation_leakage_and_bad_splits(mutate):
    request=fixture();mutate(request)
    with pytest.raises((ValueError,TypeError)):
        solver.build_active_request(request)

def test_lagged_solver_never_passes_validation_sequences_to_isgn():
    active,_=solver.build_active_request(fixture())
    encoded=json.dumps(active)
    for index in range(4):
        assert "validation_scenario_"+str(index) not in encoded
    assert len(active["observations"])==1
    assert active["observations"][0]["experiment_id"]=="calibration_replay"


def test_lagged_solver_requires_eight_scenarios_for_nonprovisional_status():
    request=fixture()
    for i,phase in enumerate((5.6,6.3,7.0,7.7),start=4):
        u,y=_series(2,phase)
        request["validation_sequences"].append({
            "sequence_id":"validation_"+str(i),"scenario_id":"validation_scenario_"+str(i),
            "role":"VALIDATION_NORMAL_SIMULATION",
            "time_s":[round(.1*t,6) for t in range(len(u))],"input":u,"output":y})
    _,receipt=solver.build_active_request(request)
    report=receipt["validation_report"]
    assert report["validation_sequences"]==8
    assert report["validation_sample_size_interpretation"]=="FULL_VALIDATION"
    assert report["scenario_independence_verified"] is False
    assert report["selection_status"]=="DELAYED_MODEL_SUPPORTED_ON_HELD_OUT_SIMULATIONS"
    assert any(x["delay_samples"]==2 and x["status"]=="SUPPORTED_PREDICTIVE_GAIN" for x in report["comparisons"])
