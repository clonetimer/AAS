import pytest
from scripts.server import diagnostic_stage_residual_planner as b
from tests.test_p1c_r419_htn import payload

def mock(monkeypatch,raw):
    calls=[]
    monkeypatch.setattr(b.planner,"config",lambda:{"configured":True,"provider":"ollama","model":"fixture"})
    monkeypatch.setattr(b.planner,"_model_identity",lambda cfg:"fixture")
    def generate(cfg,messages,schema,max_tokens):
        calls.append((messages,schema,max_tokens))
        return raw,{"input_tokens":200,"output_tokens":8,"cached_input_tokens":0,"latency_ms":1},"fixture"
    monkeypatch.setattr(b.planner,"generate",generate)
    return calls

def test_explicit_reversed_order_zero_call(monkeypatch):
    monkeypatch.setattr(b.planner,"config",lambda:pytest.fail("no call"))
    out=b.plan(payload("先检查 panel_temp 的线性响应，再比较 wheel_speed 的滞后与饱和"))
    assert out["generation_calls"]==0
    phases=out["review_plan"]["phases"]
    assert [p["response"]["name"] for p in phases]==["panel_temp","wheel_speed"]
    assert [p["action"] for p in phases]==["FOCUS","COMPARE"]
    assert phases[1]["depends_on_phases"]==["P1"]

def test_one_residual_stage_uses_single_stage_schema(monkeypatch):
    calls=mock(monkeypatch,{"choice":"H1"})
    out=b.plan(payload("First investigate wheel_speed settling, then compare panel_temp linear response and context-dependent response."))
    assert out["generation_calls"]==len(calls)==1
    assert "panel_temp" not in calls[0][0][1]["content"]
    assert [p["action"] for p in out["review_plan"]["phases"]]==["FOCUS","COMPARE"]
    assert out["decision"]["model_stage_ids"]==["G1"]
    assert out["receipt_sha256"]==b.planner.digest(out["receipt"])

def test_multiple_residuals_batched_once_and_parallel(monkeypatch):
    calls=mock(monkeypatch,{"G1":"H1","G2":"COMPARE"})
    out=b.plan(payload("Investigate wheel_speed settling and independently compare panel_temp changing with different modes and proportional response."))
    assert len(calls)==out["generation_calls"]==1
    assert out["review_plan"]["mode"]=="PARALLEL"
    assert len(out["review_plan"]["phases"])==2
    assert not any(p["depends_on_phases"] for p in out["review_plan"]["phases"])

@pytest.mark.parametrize("raw",[{"G1":"H1"},{"G1":"G1","G2":"COMPARE"},{"G1":"COMPARE","G2":"COMPARE"},{"G1":"H1","G2":"NONE"}])
def test_no_partial_plan_on_invalid_batch(monkeypatch,raw):
    calls=mock(monkeypatch,raw)
    out=b.plan(payload("Investigate wheel_speed settling and independently compare panel_temp changing with different modes and proportional response."))
    assert len(calls)==1 and not out["review_plan"]["tasks"]
    assert not out["execution_authorized"]

def test_force_control_bypasses_local_action_not_admission(monkeypatch):
    calls=mock(monkeypatch,{"G1":"COMPARE","G2":"H3"})
    p=payload("先检查 panel_temp 的线性响应，再比较 wheel_speed 的滞后与饱和")
    assert b.plan(p)["generation_calls"]==0
    out=b.plan(p,force_control=True)
    assert out["generation_calls"]==1 and len(out["review_plan"]["phases"])==2
    assert b.plan(payload("Check wheel_speed or panel_temp."),force_control=True)["generation_calls"]==0
