"""R4.13 contract tests. Transport fixtures are not live-model evidence."""
import copy
import pytest
from scripts.server import diagnostic_residual_selector as r
from scripts.server import diagnostic_hypothesis_evidence as e

def payload(goal="Investigate valve_position response after the input becomes constant"):
    return {"authorized":True,
        "metadata":{"equipment":"test valve","goal":goal,"time_column":"time_s",
                    "label_column":"fault_label","context_column":"mode","observable_confirmed":True,
                    "observations":[{"name":"valve_input","unit":"V"},{"name":"valve_position","unit":"mm"},
                                    {"name":"motor_power","unit":"W"},{"name":"motor_temp","unit":"K"}]},
        "document":"valve_input 到 valve_position 的响应存在动态滞后。\n\n"
                   "valve_input 到 valve_position 的响应存在双侧饱和平台。\n\n"
                   "motor_power 增大时 motor_temp 近似线性增加。"}

def mock_model(monkeypatch, choice="H1", provider="ollama"):
    calls=[]
    monkeypatch.setattr(r.planner,"config",lambda:{"configured":True,"provider":provider,"model":"fixture","port":11434})
    monkeypatch.setattr(r.planner,"_model_identity",lambda cfg:"fixture-digest")
    def generate(cfg,messages,schema,max_tokens):
        calls.append((messages,schema,max_tokens))
        return {"choice":choice},{"input_tokens":145,"output_tokens":7,"cached_input_tokens":0,"latency_ms":3},"fixture"
    monkeypatch.setattr(r.planner,"generate",generate)
    return calls

def test_residual_one_call_compact_allowlist_receipt(monkeypatch):
    calls=mock_model(monkeypatch)
    out=r.select(payload())
    assert len(calls)==out["selection_generation_calls"]==1
    assert out["selection_status"]=="SELECTED_BY_MODEL"
    assert out["selected_candidate_ids"]==["H1"]
    messages,schema,budget=calls[0]
    assert schema["properties"]["choice"]["enum"]==["H1","H2","NONE"]
    assert "motor_temp" not in messages[1]["content"]
    assert budget==32
    assert out["selection_current_usage"]["input_tokens"]==145
    assert out["selection_receipt_sha256"]==r.planner.digest(out["selection_receipt"])
    assert out["selection_receipt"]["decision_sha256"]==r.planner.digest(out["residual_decision"])
    assert out["selection_receipt"]["selected_plan_sha256"]==out["advisory_plan"]["plan_sha256"]
    assert all(t["candidate_ids"]==["H1"] and not t["execution_authorized"] for t in out["advisory_plan"]["tasks"])
    assert not out["execution_authorized"] and not out["semantic_truth_verified"]

@pytest.mark.parametrize("choice,status",[("NONE","CLARIFICATION_REQUIRED"),("H3","NEEDS_OPERATOR_SELECTION"),("H999","NEEDS_OPERATOR_SELECTION")])
def test_residual_abstention_and_outside_shortlist(monkeypatch,choice,status):
    calls=mock_model(monkeypatch,choice)
    out=r.select(payload())
    assert len(calls)==1 and out["selection_status"]==status
    assert not out["selected_candidates"] and not out["advisory_plan"]["tasks"]
    assert out["selection_usage"]["input_tokens"]==145

@pytest.mark.parametrize("goal",["Investigate equipment anomaly","Monitor valve_position saturation",
                                 "Investigate valve_position or motor_temp","Monitor position",
                                 "Check valve_position and motor_temp"])
def test_non_residual_routes_never_configure_model(monkeypatch,goal):
    # The quantity-only alias lacks an exact response anchor.
    def forbidden(*a,**k):
        raise AssertionError("non-residual request cannot call a model")
    monkeypatch.setattr(r.planner,"config",forbidden)
    monkeypatch.setattr(r.planner,"generate",forbidden)
    assert r.select(payload(goal))["selection_generation_calls"]==0

def test_cloud_never_called_and_unknown_usage_on_provider_failure(monkeypatch):
    calls=mock_model(monkeypatch,provider="openai")
    assert r.select(payload())["selection_generation_calls"]==0 and not calls
    mock_model(monkeypatch)
    def fail(*a,**k):
        raise OSError("provider interrupted")
    monkeypatch.setattr(r.planner,"generate",fail)
    out=r.select(payload())
    assert out["selection_generation_calls"]==1
    assert out["selection_usage"]["input_tokens"] is None
    assert not out["selected_candidates"]

def test_source_conflict_blocks_residual_even_if_shortlist_exists(monkeypatch):
    local=e.select_grounded_candidates(payload())
    local["rejections"]=[{"reason":"EXPLICIT_NEGATION"}]
    monkeypatch.setattr(e,"select_grounded_candidates",lambda _:local)
    def forbidden(*a,**k):raise AssertionError("source conflict cannot reach model")
    monkeypatch.setattr(r.planner,"config",forbidden)
    out=r.select(payload())
    assert out["selection_generation_calls"]==0 and not out["selected_candidates"]
    assert out["residual_decision"]["reason"]=="SOURCE_REVIEW_REQUIRED"
