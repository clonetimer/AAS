"""P1-C R2.2 goal grounding: no LLM, no inferred relations, explicit abstention."""
from scripts.server import diagnostic_planner_retrieval as r

def _prep(goal):
    return {"block":None,"options":[
        {"id":"R1","kind":"tracking_difference","driver":"C1","response":"C2","evidence":["S1"]},
        {"id":"R2","kind":"affine_response","driver":"C3","response":"C4","evidence":["S2"]}]},{
        "goal":goal,
        "observations":[{"name":"voltage_cmd"},{"name":"voltage_meas"},
                        {"name":"pump_rpm"},{"name":"pressure_out"}]}

def test_explicit_response_selects_only_named_option():
    p,m=_prep("检测 pressure_out 的响应偏离")
    assert r.route(p,m,"adaptive",False)==("LOCAL_GOAL_GROUNDED_PROPOSAL",{"choice":"R2"})
    p,m=_prep("检测 voltage_meas 的跟踪偏离")
    assert r.route(p,m,"adaptive",False)==("LOCAL_GOAL_GROUNDED_PROPOSAL",{"choice":"R1"})

def test_ambiguous_or_negative_target_abstains_without_model():
    goals=("同时关注 voltage_meas 和 pressure_out",
           "检测 pump_rpm",
           "检测 pressure_out 和 voltage_cmd",
           "不是 voltage_meas，检测 pressure_out",
           "评估两个系统的性能")
    for goal in goals:
        p,m=_prep(goal)
        assert r.route(p,m,"adaptive",False)==("LOCAL_MULTI_CLARIFICATION",{"choice":"NONE"})

def test_forced_retrieval_unchanged():
    p,m=_prep("检测 pressure_out 的响应偏离")
    assert r.route(p,m,"retrieval",True)==("LLM_SHORTLIST_SELECTION",None)


def test_same_relation_endpoints_and_unrelated_channel():
    p,m=_prep("评估 pressure_out 对 pump_rpm 的响应")
    assert r.route(p,m,"adaptive",False)==("LOCAL_GOAL_GROUNDED_PROPOSAL",{"choice":"R2"})
    m["observations"].append({"name":"other_sensor"})
    m["goal"]+="，关注 other_sensor"
    assert r.route(p,m,"adaptive",False)==("LOCAL_MULTI_CLARIFICATION",{"choice":"NONE"})

def test_candidate_order_invariance():
    p,m=_prep("检测 pressure_out")
    p["options"].reverse()
    assert r.route(p,m,"adaptive",False)==("LOCAL_GOAL_GROUNDED_PROPOSAL",{"choice":"R2"})


def test_upstream_graph_excludes_disconnected_and_preserves_evidence():
    p,m=_prep("检测 pressure_out")
    p["options"].append({"id":"R3","kind":"affine_response","driver":"C2","response":"C3","evidence":["S3"]})
    sub=r.diagnostic_subgraph(p,m,"pressure_out")
    assert sub["status"]=="REVIEW_REQUIRED"
    assert {e["id"] for e in sub["edges"]}=={"R1","R2","R3"}
    assert {tuple(e["evidence"]) for e in sub["edges"]}=={("S1",),("S2",),("S3",)}
    assert not sub["execution_authorized"] and not sub["semantic_truth_verified"]
    assert {e["id"] for e in r.diagnostic_subgraph(p,m,"voltage_meas")["edges"]}=={"R1"}
    assert r.diagnostic_subgraph(p,m,"unknown")["status"]=="NEEDS_CLARIFICATION"

def test_upstream_cycle_and_block_refused():
    p,m=_prep("检测 pressure_out")
    p["options"].append({"id":"R3","kind":"affine_response","driver":"C4","response":"C3","evidence":["S3"]})
    assert r.diagnostic_subgraph(p,m,"pressure_out")["status"]=="NEEDS_CLARIFICATION"
    p["block"]="scope"
    assert r.mechanism_graph(p,m)=={"nodes":[],"edges":[]}


def test_advisory_task_dag_dependency_order_and_no_execution():
    p,m=_prep("检测 pressure_out")
    p["options"].append({"id":"R3","kind":"affine_response","driver":"C2","response":"C3","evidence":["S3"]})
    plan=r.diagnostic_task_plan(p,m,"pressure_out")
    assert plan["status"]=="REVIEW_REQUIRED" and plan["generation_calls"]==0
    assert plan["schema"]=="AAS-ADVISORY-TASK-DAG/2"
    tasks=plan["tasks"]
    assert [t["id"] for t in tasks]==["review:R1","review:R3","review:R2","review:evidence"]
    assert tasks[1]["depends_on"]==["review:R1"]
    assert tasks[2]["depends_on"]==["review:R3"]
    assert tasks[-1]["provider_hint"]=="DOR"
    assert tasks[-1]["automatic_retest"] is False
    assert tasks[-1]["missing_evidence_policy"]=="request_operator_input"
    assert tasks[-1]["active_discovery_gate"]["contract"]=="DOR-ISGN-ACTIVE-DISCOVERY-ADVISORY/1.0"
    assert not tasks[-1]["active_discovery_gate"]["execution_authorized"]
    by_relation={x["relation"]["kind"]:x["checks"] for x in tasks[-1]["requirements"]}
    assert {x["id"] for x in by_relation["tracking_difference"]}=={"unit_consistency","sample_alignment","normal_reference","context_coverage","chronological_validation"}
    assert {x["id"] for x in by_relation["affine_response"]}=={"normal_fit","input_range","context_coverage","residual_review","chronological_validation"}
    assert all(t["requires_operator_confirmation"] and not t["execution_authorized"] for t in tasks)
    assert not plan["execution_authorized"]
    p["options"].reverse()
    assert r.diagnostic_task_plan(p,m,"pressure_out")==plan

def test_advisory_task_dag_refuses_cycle():
    p,m=_prep("检测 pressure_out")
    p["options"].append({"id":"R3","kind":"affine_response","driver":"C4","response":"C3","evidence":["S3"]})
    plan=r.diagnostic_task_plan(p,m,"pressure_out")
    assert plan["status"]=="NEEDS_CLARIFICATION" and not plan["tasks"]


def test_catalog_goal_linking_positive_and_negative():
    p,m=_prep("只评估实际电压跟踪")
    assert r.route(p,m,"adaptive",False)==("LOCAL_CATALOG_GOAL_PROPOSAL",{"choice":"R1"})
    m["goal"]="监测出口压力响应异常"
    assert r.route(p,m,"adaptive",False)==("LOCAL_CATALOG_GOAL_PROPOSAL",{"choice":"R2"})
    for goal in ("监测出口压力跟踪","不检查出口压力响应","评估出口压力和实际电压响应",
                 "评估目标电压跟踪","评估压力响应","检查不存在的出口压力响应",
                 "是否评估出口压力响应","评估出口压力响应，另需分析电压"):
        m["goal"]=goal
        assert r.route(p,m,"adaptive",False)==("LOCAL_MULTI_CLARIFICATION",{"choice":"NONE"})
    m["goal"]="监测出口压力响应异常"
    m["observations"].append({"name":"outlet_pressure"})
    assert r.route(p,m,"adaptive",False)==("LOCAL_MULTI_CLARIFICATION",{"choice":"NONE"})

def test_catalog_goal_linking_on_frozen_m01():
    import json
    from pathlib import Path
    from scripts.server import diagnostic_mechanism_planner as p
    cases=json.loads((Path(__file__).parent/"p1c_adaptive_cases.json").read_text(encoding="utf-8"))
    case=next(x for x in cases if x["id"]=="M01")
    m,e,c,_=p.build_input(case["metadata"])
    prepared=r.prepare(m,e,c)
    route,raw=r.route(prepared,m,"adaptive",False)
    assert route=="LOCAL_CATALOG_GOAL_PROPOSAL"
    candidates,_=r.resolve(prepared,raw,m,e,c)
    assert [x["relation"] for x in candidates if x["status"]=="REVIEW_REQUIRED"]==case["expected"]


def test_advisory_plan_grounded_original_text_and_hash(monkeypatch):
    from scripts.server import diagnostic_mechanism_planner as p
    from tests.test_diagnostic_mechanism_planner import metadata
    monkeypatch.setenv("AAS_PLANNER_STRATEGY","adaptive")
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","disabled")
    m=metadata()
    result=p.plan(m,use_cache=False)
    plan=result["advisory_task_plan"]
    assert result["generation_calls"]==0 and plan["status"]=="REVIEW_REQUIRED"
    assert plan["input_sha256"]==result["input_sha256"]
    ev=p.clauses(p.normalize(m)["mechanism"])
    assert plan["evidence_catalog"]==[{"id":sid,"text":source} for sid,source in ev.items()]
    assert plan["plan_sha256"]==p.digest({k:v for k,v in plan.items() if k!="plan_sha256"})
    assert not plan["execution_authorized"]
