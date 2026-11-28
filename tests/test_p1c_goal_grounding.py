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
