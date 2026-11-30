"""R4.19 contract tests: model transport fixtures, not live quality evidence."""
import pytest
from scripts.server import diagnostic_hierarchical_planner as h

def payload(goal="First investigate wheel_speed settling, then compare panel_temp linear response with mode-dependent response."):
    return {"authorized":True,"metadata":{"equipment":"test actuator thermal","goal":goal,
        "time_column":"time_s","label_column":"fault_label","context_column":"mode","observable_confirmed":True,
        "observations":[{"name":"wheel_cmd","unit":"N m"},{"name":"wheel_speed","unit":"rpm"},
                        {"name":"heater_power","unit":"W"},{"name":"panel_temp","unit":"K"}]},
        "document":"wheel_cmd 到 wheel_speed 的响应存在动态滞后。\n\nwheel_cmd 到 wheel_speed 的响应存在双侧饱和平台。\n\nheater_power 到 panel_temp 的响应近似线性变化。\n\nheater_power 到 panel_temp 的响应具有工况依赖。"}

def mock(monkeypatch,actions):
    calls=[]
    monkeypatch.setattr(h.planner,"config",lambda:{"configured":True,"provider":"ollama","model":"fixture"})
    monkeypatch.setattr(h.planner,"_model_identity",lambda cfg:"fixture")
    def generate(cfg,messages,schema,max_tokens):
        calls.append((messages,schema,max_tokens))
        return {"actions":actions},{"input_tokens":300,"output_tokens":10,"cached_input_tokens":0,"latency_ms":1},"fixture"
    monkeypatch.setattr(h.planner,"generate",generate)
    return calls

@pytest.mark.parametrize("variant",["compact","verbose"])
def test_one_call_sequential_plan_retains_competitors_and_dependencies(monkeypatch,variant):
    calls=mock(monkeypatch,["H1","G2"])
    out=h.plan(payload(),variant=variant)
    assert len(calls)==out["generation_calls"]==1
    assert calls[0][2]==48
    phases=out["review_plan"]["phases"]
    assert [p["action"] for p in phases]==["FOCUS","COMPARE"]
    assert [p["competition_candidate_ids"] for p in phases]==[["H1","H2"],["H3","H4"]]
    assert phases[0]["focus_candidate_ids"]==["H1"] and len(phases[1]["contrast_requirements"])==1
    assert phases[1]["depends_on_phases"]==["P1"]
    tasks=out["review_plan"]["tasks"]
    seen=set()
    for task in tasks:
        assert set(task["depends_on"]).issubset(seen)
        assert not task["execution_authorized"]
        seen.add(task["id"])
    assert any(t["phase_id"]=="P2" and any(d.startswith("P1_") for d in t["depends_on"]) for t in tasks)
    assert out["receipt_sha256"]==h.planner.digest(out["receipt"])
    assert not out["focus_prunes_competitors"]

def test_parallel_order_canonical_no_cross_stage_dependencies(monkeypatch):
    mock(monkeypatch,["G2","H1"])
    out=h.plan(payload("Investigate wheel_speed and independently compare panel_temp linear response with mode-dependent response."))
    assert out["review_plan"]["mode"]=="PARALLEL"
    assert [p["group_id"] for p in out["review_plan"]["phases"]]==["G1","G2"]
    assert all(not p["depends_on_phases"] for p in out["review_plan"]["phases"])
    assert all(d.startswith(t["phase_id"]+"_") for t in out["review_plan"]["tasks"] for d in t["depends_on"])

@pytest.mark.parametrize("actions",[["H1"],["H1","H2"],["G1","H99"],["NONE","H1"],["NONE"]])
def test_omitted_repeated_invalid_or_abstained_action_never_compiles_partial_plan(monkeypatch,actions):
    calls=mock(monkeypatch,actions)
    out=h.plan(payload())
    assert len(calls)==out["generation_calls"]==1
    assert out["status"]=="CLARIFICATION_REQUIRED" and not out["review_plan"]["tasks"]
    assert len(out["groups"])==2

@pytest.mark.parametrize("goal",["Check wheel_speed or panel_temp.",
                                 "Do not check wheel_speed, then check panel_temp.",
                                 "Check wheel_speed and panel_temp.",
                                 "First check wheel_speed, then check missing_target."])
def test_unresolved_no_model(monkeypatch,goal):
    def forbidden(*args,**kwargs):raise AssertionError("no model configuration on unresolved target")
    monkeypatch.setattr(h.planner,"config",forbidden)
    out=h.plan(payload(goal))
    assert out["status"]=="CLARIFICATION_REQUIRED" and out["generation_calls"]==0

def test_two_IRs_same_semantic_candidates(monkeypatch):
    p=payload();source=h.evidence.analyze(p)
    reason,mode,groups=h.admission(p,source)
    assert reason=="ADMITTED"
    compact=h._menus(p["metadata"]["goal"],mode,groups,"compact")
    verbose=h._menus(p["metadata"]["goal"],mode,groups,"verbose")
    for g,v in zip(compact["groups"],verbose["groups"]):
        assert g[0]==v["group_id"]
        assert g[1]==[v["driver"]["name"],v["driver"]["unit"]]
        assert g[2]==[v["response"]["name"],v["response"]["unit"]]
        for c,x in zip(g[3],v["candidates"]):
            assert c[:3]==[x["candidate_id"],x["family"],x["scope"]]
            assert compact["definitions"][c[1]]==x["meaning"]
            assert [{"source_id":s,"text":compact["excerpts"][s]} for s in c[3]]==x["evidence"]
    assert len(h.planner.compact(compact).encode())<len(h.planner.compact(verbose).encode())
