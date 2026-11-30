import copy
import math
import random
import pytest
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_model_portfolio as portfolio

def _sweep(direction,seed,mode="saturation",noise=.008,n=96):
    rng=random.Random(20261130+seed*97)
    u=[-2.0+4.0*i/(n-1) for i in range(n)]
    if direction=="DECREASING":u.reverse()
    y=[];previous=0.0
    for t,value in enumerate(u):
        if mode=="saturation":
            response=.2+1.1*max(-.8,min(1.0,value))
        elif mode=="linear":
            response=.2+1.1*value
        else:
            delayed=u[t-2] if t>=2 else u[0]
            previous=.1+.76*previous+.21*delayed
            response=previous
        y.append(response+rng.gauss(0.0,noise))
    return {"time_s":[round(.1*i,6) for i in range(n)],"input":u,"output":y}

def fixture(mode="saturation",noise=.008):
    train=[];validation=[]
    for i in range(8):
        direction="INCREASING" if i%2==0 else "DECREASING"
        row=_sweep(direction,i,mode,noise)
        train.append({"sequence_id":"train_"+str(i),"scenario_id":"train_scenario_"+str(i),
            "role":"TRAIN_NORMAL_SIMULATION","sweep_direction":direction,**row})
    for i in range(8):
        direction="INCREASING" if i%2==0 else "DECREASING"
        row=_sweep(direction,20+i,mode,noise)
        validation.append({"sequence_id":"validation_"+str(i),"scenario_id":"validation_scenario_"+str(i),
            "role":"VALIDATION_NORMAL_SIMULATION","sweep_direction":direction,**row})
    experiments=[]
    for i,direction in enumerate(("INCREASING","DECREASING")):
        row=_sweep(direction,50+i,mode,noise)
        experiments.append({"experiment_id":"calibration_"+direction.lower(),
            "input_profile":row["input"],"initial_input":row["input"][0],"initial_output":0.0,
            "sweep_direction":direction,"repeats":1,"unit_cost":.2,
            "execution_mode":"OFFLINE_REPLAY","safety_eligible":True,
            "observed_output":row["output"],"observation_role":"SIMULATION_REPLAY_CALIBRATION",
            "scenario_id":"calibration_scenario_"+str(i)})
    for i,direction in enumerate(("INCREASING","DECREASING")):
        row=_sweep(direction,60+i,mode,noise)
        experiments.append({"experiment_id":"probe_"+direction.lower(),
            "input_profile":row["input"],"initial_input":row["input"][0],"initial_output":0.0,
            "sweep_direction":direction,"repeats":1,"unit_cost":1.0,
            "execution_mode":"SIMULATION","safety_eligible":True})
    evidence=[
        {"id":"S1","text":"响应相对于输入存在可观察的动态滞后。"},
        {"id":"S2","text":"输入增大后，输出在上下工作边界附近呈现平台。"}
    ]
    hypotheses=[
        {"id":"H_lag","family":"lagged_response",
         "driver":{"id":"C1","name":"command_u","unit":"V"},
         "response":{"id":"C2","name":"response_y","unit":"N"},
         "support_status":"HYPOTHESIS_ONLY","scope":"lagged",
         "evidence":[{"id":"S1","text":evidence[0]["text"]}],
         "contradictions":[],"assumption_codes":["time_history"],"signal_codes":["lag_response"],
         "simulator_contract":{"adapter":"NEW_SOLVER_ADAPTER_REQUIRED","ready_for_isgn":False},
         "proposal_is_evidence":False,"execution_authorized":False},
        {"id":"H_sat","family":"saturation",
         "driver":{"id":"C1","name":"command_u","unit":"V"},
         "response":{"id":"C2","name":"response_y","unit":"N"},
         "support_status":"HYPOTHESIS_ONLY","scope":"conditional",
         "evidence":[{"id":"S2","text":evidence[1]["text"]}],
         "contradictions":[],"assumption_codes":["input_range"],"signal_codes":["saturation_plateau"],
         "simulator_contract":{"adapter":portfolio.saturation.MODEL_ID,
             "model_scope":"two_sided_static_memoryless","ready_for_isgn":False},
         "proposal_is_evidence":False,"execution_authorized":False}
    ]
    return {"schema":portfolio.SCHEMA,"authorized":True,
        "source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False},
        "source_evidence":evidence,"hypotheses":hypotheses,
        "training_sequences":train,"validation_sequences":validation,
        "max_delay_samples":3,"experiments":experiments,"remaining_budget":2.0}

def test_joint_portfolio_merges_both_families_with_equal_family_prior_mass():
    active,receipt=portfolio.build_active_request(fixture())
    assert receipt["adapter_statuses"]["lagged_response"]["status"]=="READY"
    assert receipt["adapter_statuses"]["saturation"]["status"]=="READY"
    assert len(active["particles"])<=discovery.MAX_PARTICLES
    assert len(active["particles"])==sum(receipt["merge_report"]["selected_particles_per_structure"].values())
    assert 8<=len(active["particles"])<=discovery.MAX_PARTICLES
    assert all(2<=n<=4 for n in receipt["merge_report"]["selected_particles_per_structure"].values())
    assert receipt["merge_report"]["particle_compression_ratio"]<.5
    assert len(active["bank"])==len(active["particles"])*4
    assert len(active["observations"])==2
    assert sum(receipt["merge_report"]["family_prior_mass"].values())==pytest.approx(1.0)
    assert receipt["merge_report"]["family_prior_mass"]=={
        "lagged_response":.5,"saturation":.5}
    assert sum(active["structure_prior_weights"].values())==pytest.approx(1.0)
    assert len(set(x["scenario_id"] for x in fixture()["validation_sequences"]))==8
    assert receipt["cross_family_validation"]["same_scenarios_for_all_models"] is True
    assert receipt["diagnosis_claim_allowed"] is False
    discovery.validate_request(active)

def test_cross_family_report_uses_same_episode_ids_and_never_claims_certification():
    _,receipt=portfolio.build_active_request(fixture())
    report=receipt["cross_family_validation"]
    assert len(report["scenario_ids"])==8
    assert report["validation_used_for_fitting"] is False
    assert report["validation_used_as_isgn_observation"] is False
    assert report["physical_mechanism_certified"] is False
    assert report["cross_family_policy"].startswith("Direct paired per-scenario RMSE")
    assert report["selection_status"]=="ONLY_ONE_CANDIDATE_PASSES_WITHIN_FAMILY_GATES_NOT_CROSS_FAMILY_IDENTIFIED"
    assert report["selected_model"] is None and report["cross_family_identified"] is False
    assert report["pairwise_comparison_count"]==0
    assert all(len(x["per_episode_rmse"])==8 for x in report["candidate_gate_results"])

def test_linear_data_abstains_saturation_adapter_but_keeps_valid_lagged_portfolio():
    active,receipt=portfolio.build_active_request(fixture(mode="linear"))
    assert receipt["adapter_statuses"]["saturation"]["status"]=="ABSTAINED"
    assert receipt["adapter_statuses"]["lagged_response"]["status"]=="READY"
    assert len(active["particles"])<=discovery.MAX_PARTICLES
    assert "unavailable_saturation" in active["unresolved_candidate_structures"]
    discovery.validate_request(active)

@pytest.mark.parametrize("mutate",[
    lambda q:q["validation_sequences"][0].update(scenario_id=q["training_sequences"][0]["scenario_id"]),
    lambda q:q["hypotheses"][1]["driver"].update(unit="A"),
    lambda q:q["truth_quarantine"].update(true_structure_loaded=True),
    lambda q:q["experiments"][0].update(execution_mode="LIVE"),
])
def test_joint_portfolio_rejects_shared_evidence_and_safety_contract_violations(mutate):
    request=fixture();mutate(request)
    with pytest.raises((ValueError,TypeError)):
        portfolio.build_active_request(request)

def test_explicit_structure_prior_weights_are_validated_and_preserved():
    active,receipt=portfolio.build_active_request(fixture())
    req={**active,"structure_prior_weights":{k:v for k,v in active["structure_prior_weights"].items()}}
    assert discovery.validate_request(req)["structure_prior_weights"]==active["structure_prior_weights"]
    req["structure_prior_weights"]={k:v*2 for k,v in active["structure_prior_weights"].items()}
    with pytest.raises(ValueError,match="之和必须为 1"):
        discovery.validate_request(req)

def test_portfolio_receipt_is_deterministic_for_fixed_simulation_inputs():
    _,first=portfolio.build_active_request(fixture())
    _,second=portfolio.build_active_request(fixture())
    assert first["cross_family_validation"]==second["cross_family_validation"]
    assert first["merge_report"]==second["merge_report"]


def test_sweep_direction_mismatch_abstains_only_the_static_saturation_adapter():
    request=fixture()
    request["validation_sequences"][0]["sweep_direction"]="DECREASING"
    active,receipt=portfolio.build_active_request(request)
    assert receipt["adapter_statuses"]["saturation"]["status"]=="ABSTAINED"
    assert receipt["adapter_statuses"]["lagged_response"]["status"]=="READY"
    assert "unavailable_saturation" in active["unresolved_candidate_structures"]
    discovery.validate_request(active)


def _fake_cross_family_receipts(lag_values=(.7,.7),sat_values=(1.0,1.0),
                                lag_eligible=True,sat_eligible=True,include_second_lag=False):
    ids=["scenario_"+str(i) for i in range(8)]
    def rows(values):
        return [{"scenario_id":sid,"rmse":values[i%len(values)]} for i,sid in enumerate(ids)]
    lag_comparisons=[
        {"delay_samples":0,"status":"REFERENCE_BASELINE","per_episode_rmse":rows([1.2])},
        {"delay_samples":1,"status":"SUPPORTED_PREDICTIVE_GAIN" if lag_eligible else "INCONCLUSIVE",
         "statistical_status":"SUPPORTED_PREDICTIVE_GAIN" if lag_eligible else "INCONCLUSIVE",
         "per_episode_rmse":rows(lag_values)}
    ]
    if include_second_lag:
        lag_comparisons.append({"delay_samples":2,
            "status":"SUPPORTED_PREDICTIVE_GAIN" if lag_eligible else "INCONCLUSIVE",
            "statistical_status":"SUPPORTED_PREDICTIVE_GAIN" if lag_eligible else "INCONCLUSIVE",
            "per_episode_rmse":rows([.8]*8)})
    lag={"validation_report":{"comparisons":lag_comparisons,
        "distribution_shift":{"drift_suspected":False}}}
    sat={"validation_report":{"per_model_per_episode_rmse":{
        "affine_reference":rows([1.2]),"saturated_candidate":rows(sat_values)},
        "selection_status":"SUPPORTED_SATURATION_PREDICTIVE_GAIN" if sat_eligible else "INCONCLUSIVE",
        "validation_coverage":{"passed":True},
        "directional_consistency":{"directional_dependence_suspected":False}}}
    return {"lagged_response":lag,"saturation":sat}

def test_one_candidate_passing_its_own_gate_is_not_called_cross_family_winner():
    report=portfolio._cross_family_validation(
        _fake_cross_family_receipts(lag_eligible=False,sat_eligible=True),
        {"lagged_response":{"status":"READY"},"saturation":{"status":"READY"}})
    assert report["eligible_candidate_models"]==["saturation__saturated_candidate"]
    assert report["selected_model"] is None
    assert report["cross_family_identified"] is False
    assert report["selection_status"]=="ONLY_ONE_CANDIDATE_PASSES_WITHIN_FAMILY_GATES_NOT_CROSS_FAMILY_IDENTIFIED"

def test_cross_family_winner_requires_direct_paired_separation_from_every_eligible_rival():
    report=portfolio._cross_family_validation(
        _fake_cross_family_receipts(lag_values=[.6]*8,sat_values=[1.0]*8),
        {"lagged_response":{"status":"READY"},"saturation":{"status":"READY"}})
    assert report["selection_status"]=="CROSS_FAMILY_WINNER_SEPARATED"
    assert report["selected_model"]=="lagged_response__delay_1"
    assert report["pairwise_comparison_count"]==1
    pair=report["pairwise_comparisons"][0]
    assert pair["a_beats_b"] is True
    assert pair["a_vs_b_familywise_interval"][0]>.05

def test_pairwise_ambiguity_abstains_and_bonferroni_adjusts_all_model_pairs():
    report=portfolio._cross_family_validation(
        _fake_cross_family_receipts(lag_values=[.8]*8,sat_values=[.8]*8,include_second_lag=True),
        {"lagged_response":{"status":"READY"},"saturation":{"status":"READY"}})
    assert report["pairwise_comparison_count"]==3
    assert report["ordered_pairwise_test_count"]==6
    assert report["per_pair_alpha"]==pytest.approx(.05/6)
    assert report["selection_status"]=="MULTIPLE_CANDIDATES_NOT_DISCRIMINATED"
    assert report["selected_model"] is None
    assert len(report["pairwise_comparisons"])==3
