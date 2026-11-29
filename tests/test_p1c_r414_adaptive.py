"""R4.14 routing/receipt tests; no live-model quality claim."""
import copy
import pytest
from scripts.server import diagnostic_adaptive_selector as a
from tests.test_p1c_r413_residual import payload, mock_model

@pytest.mark.parametrize("goal",[
    "Investigate abnormal valve_position behavior.",
    "Review valve_position response.",
    "Check valve_position instability.",
    "调查 valve_position 异常，原因未说明。",
    "Check valve_position or motor_temp.",
    "Check valve_position and motor_temp.",
    "Do not inspect valve_position.",
])
def test_generic_or_unsafe_intent_does_not_configure_model(monkeypatch,goal):
    def forbidden(*args,**kwargs):
        raise AssertionError("must not invoke or configure the model")
    monkeypatch.setattr(a.planner,"config",forbidden)
    out=a.select(payload(goal))
    assert out["selection_generation_calls"]==0
    assert not out["selected_candidates"]
    assert not out["execution_authorized"]

@pytest.mark.parametrize("goal",[
    "Investigate valve_position continuing to change after input is held fixed.",
    "Investigate valve_position near the lower and upper input limits.",
    "Investigate valve_position depending on whether the input was increasing or decreasing.",
    "调查 valve_position 在输入很低和很高时保持不变的现象。",
])
def test_descriptive_compounds_preserve_original_goal_and_allow_one_call(monkeypatch,goal):
    calls=mock_model(monkeypatch)
    out=a.select(payload(goal))
    assert out["selection_generation_calls"]==len(calls)==1
    messages,schema,budget=calls[0]
    assert goal in messages[1]["content"]
    assert budget==32
    assert schema["properties"]["choice"]["enum"]==["H1","H2","NONE"]
    assert "motor_temp" not in messages[1]["content"]
    for hit in out["adaptive_decision"]["intent"]["paired_condition_spans"]+out["adaptive_decision"]["intent"]["behavior_spans"]:
        assert goal[hit["start"]:hit["end"]]==hit["text"]
    assert out["selection_receipt"]["decision_sha256"]==a.planner.digest(out["adaptive_decision"])
    assert out["selection_receipt"]["selected_plan_sha256"]==out["advisory_plan"]["plan_sha256"]
    assert all(not t["execution_authorized"] and t["candidate_ids"]==["H1"] for t in out["advisory_plan"]["tasks"])

def test_force_control_same_prompt_and_no_adaptive_fallback(monkeypatch):
    calls=mock_model(monkeypatch)
    p=payload("Investigate valve_position following a step in input.")
    adaptive=a.select(p)
    forced=a.select(p,force_control=True)
    assert len(calls)==2
    assert calls[0]==calls[1]
    assert adaptive["adaptive_decision"]["prompt_sha256"]==forced["adaptive_decision"]["prompt_sha256"]
    generic=payload("Investigate abnormal valve_position behavior.")
    assert a.select(generic)["selection_generation_calls"]==0
    assert a.select(generic,force_control=True)["selection_generation_calls"]==1
    explicit=payload("Monitor valve_position saturation")
    assert a.select(explicit)["selection_generation_calls"]==0
    assert a.select(explicit,force_control=True)["selection_generation_calls"]==1

def test_source_conflict_blocks_both_arms(monkeypatch):
    local=a.evidence.select_grounded_candidates(payload())
    local["rejections"]=[{"reason":"EXPLICIT_NEGATION"}]
    monkeypatch.setattr(a.evidence,"select_grounded_candidates",lambda _:copy.deepcopy(local))
    def forbidden(*args,**kwargs):raise AssertionError("source conflict")
    monkeypatch.setattr(a.planner,"config",forbidden)
    for forced in (False,True):
        out=a.select(payload(),force_control=forced)
        assert out["selection_generation_calls"]==0
        assert not out["selected_candidates"]
        assert out["adaptive_decision"]["reason"]=="SOURCE_REVIEW_REQUIRED"

@pytest.mark.parametrize("choice",["H3","H999"])
def test_invalid_model_choice_charged_and_rejected(monkeypatch,choice):
    calls=mock_model(monkeypatch,choice)
    out=a.select(payload())
    assert len(calls)==out["selection_generation_calls"]==1
    assert out["selection_status"]=="NEEDS_OPERATOR_SELECTION"
    assert out["selection_usage"]["input_tokens"]==145
    assert not out["selected_candidates"]

def test_no_cloud_and_failed_model_usage_unknown(monkeypatch):
    calls=mock_model(monkeypatch,provider="openai")
    assert a.select(payload())["selection_generation_calls"]==0 and not calls
    mock_model(monkeypatch)
    def fail(*args,**kwargs):raise OSError("interrupted")
    monkeypatch.setattr(a.planner,"generate",fail)
    out=a.select(payload())
    assert out["selection_generation_calls"]==1
    assert out["selection_usage"]["input_tokens"] is None
    assert not out["selected_candidates"]


def test_r414b_restores_exact_prior_prompt_without_changing_routing(monkeypatch):
    from scripts.server import diagnostic_residual_selector as prior
    calls=mock_model(monkeypatch)
    p=payload("Investigate valve_position following a step in input.")
    old=prior.select(p)
    ablation=a.select(p,prompt_variant="r413")
    forced=a.select(p,force_control=True,prompt_variant="r413")
    assert len(calls)==3
    assert calls[0]==calls[1]==calls[2]
    assert old["residual_decision"]["prompt_sha256"]==ablation["adaptive_decision"]["prompt_sha256"]
    assert ablation["adaptive_decision"]["prompt_sha256"]==forced["adaptive_decision"]["prompt_sha256"]
    assert ablation["selection_policy"]==a.ABLATION_VERSION
    assert ablation["adaptive_decision"]["prompt_variant"]=="r413"
    assert ablation["selection_receipt"]["schema"]==a.ABLATION_VERSION
    assert a.select(payload("Review valve_position response."),prompt_variant="r413")["selection_generation_calls"]==0
    with pytest.raises(ValueError,match="unknown prompt"):
        a.select(p,prompt_variant="unknown")

def test_r414b_admits_descriptive_compound_but_not_unresolved_targets(monkeypatch):
    calls=mock_model(monkeypatch)
    p=payload("Investigate valve_position depending on whether the input was increasing or decreasing.")
    out=a.select(p,prompt_variant="r413")
    assert len(calls)==out["selection_generation_calls"]==1
    assert p["metadata"]["goal"] in calls[0][0][1]["content"]
    assert a.select(payload("Investigate valve_position or motor_temp."),prompt_variant="r413")["selection_generation_calls"]==0
