import pytest
from scripts.server import diagnostic_lagged_solver as solver
from scripts.benchmark_p1c_lagged_robustness import build_case,CASES

def report(name):
    spec=next(x for x in CASES if x["name"]==name)
    request,evaluator=build_case(spec)
    _,receipt=solver.build_active_request(request)
    return request,evaluator,receipt["validation_report"]

@pytest.mark.parametrize("name,expected_delay",[
    ("clean_dt_0p1",1),
    ("fast_sample_dt_0p05",2),
])
def test_lagged_solver_recovers_delay_across_sampling_intervals(name,expected_delay):
    request,evaluator,validation=report(name)
    assert evaluator["true_delay_samples"]==expected_delay
    assert validation["selected_delay_samples"]==expected_delay
    assert validation["validation_sample_size_interpretation"]=="FULL_VALIDATION"
    assert validation["validation_used_for_fitting"] is False
    assert validation["validation_used_as_isgn_observation"] is False
    assert validation["distribution_shift"]["drift_suspected"] is False

def test_high_noise_keeps_model_selection_evidence_visible():
    _,_,validation=report("high_noise")
    assert validation["validation_sequences"]==8
    assert validation["comparisons"]
    assert validation["bootstrap_replicates"]==2000
    assert validation["multiple_comparison_method"]=="BONFERRONI_OVER_NONZERO_DELAY_CANDIDATES"

def test_weak_excitation_does_not_claim_supported_delay_without_practical_gain():
    _,_,validation=report("weak_excitation_high_noise")
    delay_rows=[x for x in validation["comparisons"] if x["delay_samples"]>0]
    assert delay_rows
    assert all(x["status"] not in ("SUPPORTED_PREDICTIVE_GAIN","PROVISIONAL_PREDICTIVE_GAIN_SMALL_N") for x in delay_rows)

def test_within_episode_parameter_drift_causes_abstention():
    _,evaluator,validation=report("within_episode_parameter_drift")
    assert evaluator["parameter_drift_in_validation"] is True
    assert validation["distribution_shift"]["drift_suspected"] is True
    assert validation["selection_status"]=="DISTRIBUTION_SHIFT_SUSPECTED_REVIEW_REQUIRED"
    assert validation["selected_delay_samples"]==0
    assert all(x["status"] in ("REFERENCE_BASELINE","DISTRIBUTION_SHIFT_SUSPECTED") for x in validation["comparisons"])

def test_evaluator_truth_never_enters_solver_request():
    request,evaluator,_=report("clean_dt_0p1")
    serialized=repr(request)
    assert "true_delay_samples" not in serialized
    assert "parameter_drift_in_validation" not in serialized
    assert "evaluator_truth" not in serialized
    assert evaluator["true_delay_samples"]==1


def test_robustness_matrix_uses_two_disjoint_calibration_interventions():
    request,_,_=report("clean_dt_0p1")
    calibrations=[x for x in request["experiments"] if "observed_output" in x]
    assert len(calibrations)==2
    ids={x["scenario_id"] for x in calibrations}
    train={x["scenario_id"] for x in request["training_sequences"]}
    validation={x["scenario_id"] for x in request["validation_sequences"]}
    assert len(ids)==2 and not ids&train and not ids&validation
