"""Transport conformance, not a semantic quality test."""
import pytest
from scripts.server import diagnostic_investigation_intent as i
from tests.test_p1c_r413_residual import payload

def mock(monkeypatch,choice):
    calls=[]
    monkeypatch.setattr(i.planner,"config",lambda:{"configured":True,"provider":"ollama","model":"fixture"})
    monkeypatch.setattr(i.planner,"_model_identity",lambda cfg:"fixture")
    def generate(cfg,messages,schema,max_tokens):
        calls.append((messages,schema,max_tokens))
        return {"choice":choice},{"input_tokens":180,"output_tokens":6,"cached_input_tokens":0,"latency_ms":1},"fixture"
    monkeypatch.setattr(i.planner,"generate",generate)
    return calls

def test_explicit_comparison_no_model(monkeypatch):
    def forbidden(*a,**k):raise AssertionError("explicit comparison must not configure model")
    monkeypatch.setattr(i.planner,"config",forbidden)
    out=i.plan(payload("比较 valve_position 的滞后与饱和"))
    assert out["action"]=="COMPARE" and out["generation_calls"]==0
    assert len(out["competition_candidates"])==2
    assert len(out["contrast_requirements"])==1
    assert not out["execution_authorized"]

@pytest.mark.parametrize("goal,choice,action",[
    ("Design observations to distinguish valve_position settling from flattening at input limits.","COMPARE","COMPARE"),
    ("Design observations to distinguish valve_position settling from flattening at input limits.","H1","CLARIFY"),
    ("Investigate valve_position after input changes.","H1","FOCUS"),
    ("Investigate valve_position after input changes.","COMPARE","CLARIFY"),
    ("Investigate valve_position after input changes.","H99","CLARIFY"),
])
def test_model_action_and_all_competitors_retained(monkeypatch,goal,choice,action):
    calls=mock(monkeypatch,choice)
    out=i.plan(payload(goal))
    assert out["generation_calls"]==len(calls)==1
    assert out["action"]==action
    assert out["competition_candidate_ids"]==["H1","H2"]
    assert out["receipt_sha256"]==i.planner.digest(out["receipt"])
    assert calls[0][2]==32
    assert not out["focus_prunes_competitors"] and not out["physical_truth_verified"]
    assert len(out["contrast_requirements"])==(1 if action=="COMPARE" else 0)

@pytest.mark.parametrize("goal",["Investigate abnormal valve_position.",
                                 "Do not investigate valve_position.",
                                 "Investigate valve_position or motor_temp."])
def test_unresolved_no_model(monkeypatch,goal):
    def forbidden(*a,**k):raise AssertionError("must clarify before model")
    monkeypatch.setattr(i.planner,"config",forbidden)
    out=i.plan(payload(goal))
    assert out["generation_calls"]==0 and out["action"]=="CLARIFY"
