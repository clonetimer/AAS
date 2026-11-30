import copy
import json
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError
import pytest
from scripts.server import diagnostic_mechanism_workbench as w
from tests.test_p1c_r415_competition import plan_request
from tests.diagnostic_design_http_fixture import design_http_server

def payload(**kw):
    p=plan_request(**kw)
    return {"schema":w.REQUEST,"authorized":True,"document":p["document"],"metadata":p["metadata"]}

def review_request(p,action="COMPARE",focus=None):
    d=w.analyze(p)
    return {**p,"reviewed_input_sha256":d["input_sha256"],"reviewed_source_sha256":d["source_receipt_sha256"],
            "group_id":"G1","action":action,"focus_candidate_id":focus,"operator_review_confirmed":True}

def test_manual_plan_no_model_and_existing_handoff(monkeypatch):
    monkeypatch.setattr(w.planner,"config",lambda:pytest.fail("model configured without request"))
    p=payload()
    draft=w.analyze(p)
    assert draft["status"]=="READY_FOR_OPERATOR_REVIEW" and draft["generation_calls"]==0
    r=w.review(review_request(p))
    assert r["binding"]["candidate_ids"]==["H1","H2"]
    assert r["competition_handoff"]["competition_result"]["numerical_adapter_available"]
    assert r["competition_handoff"]["source_result"]==r["source"]
    assert r["binding_sha256"]==w.planner.digest(r["binding"])
    assert r["generation_calls"]==0 and not r["execution_authorized"]
    focus=w.review(review_request(p,"FOCUS","H2"))
    assert focus["binding"]["candidate_ids"]==r["binding"]["candidate_ids"]
    assert focus["review_plan"]==r["review_plan"]
    assert not focus["focus_prunes_competitors"]

@pytest.mark.parametrize("change",["document","goal","unit","source_hash","input_hash","review","pair","focus","extra"])
def test_stale_or_invalid_review_refused(change):
    req=review_request(payload())
    if change=="document":req["document"]+=" 新增内容。"
    elif change=="goal":req["metadata"]["goal"]="Investigate response_y differently."
    elif change=="unit":req["metadata"]["observations"][0]["unit"]="A"
    elif change=="source_hash":req["reviewed_source_sha256"]="0"*64
    elif change=="input_hash":req["reviewed_input_sha256"]="0"*64
    elif change=="review":req["operator_review_confirmed"]=False
    elif change=="pair":req["group_id"]="G99"
    elif change=="focus":req["focus_candidate_id"]="H99"
    elif change=="extra":req["telemetry"]=[1,2]
    with pytest.raises(ValueError):w.review(req)

def test_conflict_and_unknown_units_block_review():
    p=payload()
    p["metadata"]["observations"][0]["unit"]="未知"
    d=w.analyze(p)
    assert d["status"]=="NEEDS_CLARIFICATION" and not d["units_confirmed"]
    with pytest.raises(ValueError):w.review(review_request(p))
    p=payload(document="没有提供明确关系。")
    assert w.analyze(p)["status"]=="NEEDS_CLARIFICATION"
    with pytest.raises(ValueError):w.review(review_request(p))

def test_manual_scope_keeps_other_pairs_and_unsupported_family():
    p=payload(document="command_u 到 response_y 的响应存在动态滞后。\n\ncommand_u 到 response_y 的响应存在迟滞回线。\n\nheater_x 到 temp_z 的响应近似线性变化。")
    p["metadata"]["observations"] += [{"name":"heater_x","unit":"W"},{"name":"temp_z","unit":"K"}]
    r=w.review(review_request(p))
    assert len(r["other_groups"])==1
    assert {c["family"] for c in r["group"]["candidates"]}=={"lagged_response","hysteresis"}
    assert any(t["kind"]=="review_missing_solver" for t in r["review_plan"]["tasks"])
    assert not r["complete_goal_coverage_verified"]

def test_authenticated_http_and_strict_json(tmp_path):
    root=tmp_path/"app";root.mkdir()
    with design_http_server(root) as (url,_):
        opener=build_opener(HTTPCookieProcessor())
        def post(path,obj):
            req=Request(url+path,data=json.dumps(obj,ensure_ascii=False).encode("utf-8"),headers={"Content-Type":"application/json","Origin":url})
            with opener.open(req) as res:return json.loads(res.read())
        base="/api/v2/diagnostic-design/mechanism-workbench/"
        with pytest.raises(HTTPError) as exc:post(base+"analyze",payload())
        assert exc.value.code==401
        for op in ("setup","login"):post("/api/auth/"+op,{"username":"fixture-admin","password":"Fixture-password-123"})
        d=post(base+"analyze",payload())
        assert d["status"]=="READY_FOR_OPERATOR_REVIEW"
        assert post(base+"review",review_request(payload()))["execution_authorized"] is False
