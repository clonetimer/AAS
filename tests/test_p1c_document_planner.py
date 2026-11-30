import pytest
from scripts.server import diagnostic_document_planner as dp
from scripts.server import diagnostic_document_retrieval as d
from scripts.server import diagnostic_mechanism_planner as p

def metadata(goal="检测 signal_z 响应"):
    return {"equipment":"合成设备","goal":goal,"time_column":"time_s","label_column":"fault_label","context_column":"mode",
            "observable_confirmed":True,"observations":[{"name":"signal_x","unit":"A"},{"name":"signal_y","unit":"V"},{"name":"signal_z","unit":"MPa"}]}

FIRST="所有正常工况，同一时刻 signal_y 随 signal_x 近似线性变化。"
SECOND="所有正常工况，同一时刻 signal_z 随 signal_y 近似线性变化。"

def advise(text,meta=None):
    return dp.advise({"document":text,"authorized":True,"metadata":metadata() if meta is None else meta})

def test_full_document_multirelation_advisory_and_source_offsets(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError("document advisory must not call a model")
    monkeypatch.setattr(p,"generate",forbidden)
    monkeypatch.setattr(p,"_http",forbidden)
    text=("设备背景介绍。\r\n\r\n"*50)+FIRST+"\r\n\r\n"+SECOND+"\r\n\r\n附录。"
    result=advise(text)
    assert result["status"]=="REVIEW_REQUIRED"
    assert result["schema"]=="AAS-DOCUMENT-MECHANISM-ADVISORY/2"
    assert result["document_sha256"]==d._sha(text)
    assert len(result["candidates"])==2
    assert result["generation_calls"]==result["input_tokens"]==result["output_tokens"]==0
    assert not result["execution_authorized"] and not result["complete_scope_verified"]
    selected=next(c for c in result["candidates"] if c["id"]==result["suggested_id"])
    assert selected["relation"]["response"]=="signal_z"
    for c in result["candidates"]:
        for e in c["evidence"]:
            assert e["text"]==text[e["start"]:e["end"]]
            assert e["sha256"]==d._sha(e["text"])
    plan=result["advisory_task_plan"]
    assert len(plan["tasks"])==3
    assert plan["tasks"][1]["depends_on"]==[plan["tasks"][0]["id"]]
    assert plan["plan_sha256"]==p.digest({k:v for k,v in plan.items() if k!="plan_sha256"})

@pytest.mark.parametrize("restriction",["仅在稳态有效。","机动期间不适用。","However, this relation is not guaranteed.","该关系除高温工况外适用。"])
def test_distant_constraint_outside_retrieval_window_blocks(restriction):
    text=FIRST+"\n\n"+SECOND+("\n\n背景资料。"*25)+"\n\n"+restriction
    result=advise(text)
    assert result["status"]=="NEEDS_CLARIFICATION" and result["reason"]=="scope"
    assert not result["candidates"] and result["advisory_task_plan"] is None
    assert any(restriction in x["text"] for x in result["restrictions"])

def test_unrelated_goal_does_not_select_and_units_firewall():
    result=advise(FIRST,metadata("检测其他设备"))
    assert result["status"]=="REVIEW_REQUIRED" and result["suggested_id"] is None
    assert result["advisory_task_plan"] is None
    m=metadata();m["observations"][0]["unit"]="未知"
    assert advise(FIRST,m)["reason"]=="unit"
    m=metadata();m["observations"][0]["name"]="fault_label"
    with pytest.raises(ValueError):advise(FIRST,m)

def test_document_receipt_binds_planner_and_operator_approval(monkeypatch):
    meta=metadata("检测 signal_y 响应")
    result=advise(FIRST,meta)
    candidate=result["candidates"][0]
    excerpt="\n".join(e["text"] for e in candidate["evidence"]).strip()
    plan_meta={**meta,"mechanism":excerpt}
    monkeypatch.setenv("AAS_PLANNER_STRATEGY","adaptive")
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","disabled")
    with p._LOCK:p._CACHE.clear()
    proposal=p.plan(plan_meta,document_receipt_id=candidate["document_receipt_id"],use_cache=True)
    assert proposal["generation_calls"]==0
    again=advise(FIRST,meta)["candidates"][0]
    assert again["document_receipt_id"]!=candidate["document_receipt_id"]
    cached=p.plan(plan_meta,document_receipt_id=again["document_receipt_id"])
    assert cached["cache_hit"] and cached["proposal_id"]==proposal["proposal_id"] and cached["generation_calls"]==0
    assert proposal["document_provenance"]["document_sha256"]==result["document_sha256"]
    relation=proposal["candidates"][0]["relation"]
    config={**plan_meta,"relation":{**relation,"confirmed":True},
            "planner_approval":{"proposal_id":proposal["proposal_id"],"candidate_index":0}}
    bound=p.bind_approval(config,relation)
    assert bound["document_provenance"]==proposal["document_provenance"]
    changed={**plan_meta,"mechanism":excerpt+"改动"}
    with pytest.raises(ValueError,match="不一致"):
        p.plan(changed,document_receipt_id=candidate["document_receipt_id"],use_cache=False)
    with p._LOCK:p._CACHE.clear()

def test_document_request_and_budget():
    with pytest.raises(ValueError):dp.advise({"document":FIRST,"metadata":metadata(),"authorized":False})
    with pytest.raises(ValueError):dp.advise({"document":FIRST,"metadata":{**metadata(),"rows":[1]},"authorized":True})
    result=advise("背景。"*513+FIRST)
    assert result["reason"]=="budget" and not result["candidates"]
