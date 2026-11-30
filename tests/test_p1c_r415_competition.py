"""R4.15 source-bound competition planning and actual provider integration."""
import copy
import json
import os
from pathlib import Path
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError
import pytest

from scripts.server import diagnostic_competition_planner as c
from tests.test_p1c_r413_residual import mock_model
from tests.diagnostic_design_http_fixture import design_http_server


def plan_request(goal="Investigate response_y after input changes.",model_focus=False,document=None):
    return {"schema":c.PLAN_SCHEMA,"authorized":True,"model_focus":model_focus,
            "document":document or ("command_u 到 response_y 的响应存在动态滞后。\n\n"
                        "command_u 到 response_y 的响应存在双侧饱和平台。"),
            "metadata":{"equipment":"synthetic actuator","goal":goal,"time_column":"time_s",
                        "label_column":"fault_label","context_column":"mode","observable_confirmed":True,
                        "observations":[{"name":"command_u","unit":"V"},{"name":"response_y","unit":"N"}]}}


def replay_request():
    path=Path(__file__).resolve().parents[1]/"web/visualization/model-portfolio-synthetic-example.json"
    original=json.loads(path.read_text(encoding="utf-8"))
    replay={k:original[k] for k in c.REPLAY_FIELDS if k not in ("driver","response")}
    replay["driver"]=original["hypotheses"][0]["driver"]
    replay["response"]=original["hypotheses"][0]["response"]
    p=plan_request()
    review=c.plan(p)
    return {**{k:p[k] for k in ("document","authorized","metadata")},
            "schema":c.RUN_SCHEMA,"reviewed_binding_sha256":review["binding_sha256"],
            "reviewed_replay_sha256":c.planner.digest(replay),
            "operator_review_confirmed":True,"replay":replay}


def test_focus_cannot_eliminate_competing_hypotheses(monkeypatch):
    p=plan_request()
    zero=c.plan(p)
    assert zero["status"]=="REVIEW_REQUIRED"
    assert zero["competition_candidate_ids"]==["H1","H2"]
    assert zero["numerical_adapter_available"]
    assert zero["generation_calls"]==0
    assert any(t["kind"]=="review_joint_discrimination" and t["candidate_ids"]==["H1","H2"]
               for t in zero["review_plan"]["tasks"])
    for choice in ("H1","H2","NONE"):
        calls=mock_model(monkeypatch,choice)
        focus=c.plan({**p,"model_focus":True})
        assert len(calls)==focus["generation_calls"]==1
        assert focus["focus"]["candidate_ids"]==([] if choice=="NONE" else [choice])
        assert focus["competition_candidate_ids"]==zero["competition_candidate_ids"]
        assert focus["binding_sha256"]==zero["binding_sha256"]
        assert focus["review_plan"]==zero["review_plan"]
        assert not focus["focus_prunes_competitors"] and not focus["focus_changes_prior_weights"]
        assert not focus["execution_authorized"]


@pytest.mark.parametrize("goal",["Investigate response_y or command_u","Do not investigate response_y",
                                 "Investigate unknown equipment"])
def test_unresolved_target_no_model_and_no_numeric(monkeypatch,goal):
    def forbidden(*args,**kwargs):raise AssertionError("must not configure model")
    monkeypatch.setattr(c.planner,"config",forbidden)
    result=c.plan(plan_request(goal,True))
    assert result["status"]=="NEEDS_CLARIFICATION"
    assert not result["competition_candidates"] and not result["numerical_adapter_available"]


def test_unsupported_competitor_retained_without_joint_solver():
    p=plan_request(document="command_u 到 response_y 的响应存在动态滞后。\n\n"
                           "command_u 到 response_y 的响应存在迟滞回线。")
    result=c.plan(p)
    assert result["status"]=="REVIEW_REQUIRED_NO_JOINT_SOLVER"
    assert {x["family"] for x in result["competition_candidates"]}=={"lagged_response","hysteresis"}
    assert any(t["kind"]=="review_missing_solver" for t in result["review_plan"]["tasks"])
    assert not result["numerical_adapter_available"]


@pytest.mark.parametrize("change",["approval","document","goal","replay_digest","units","truth","live","unsafe","extra_field"])
def test_review_and_replay_binding_rejects_invalid_requests(monkeypatch,tmp_path,change):
    req=replay_request()
    if change=="approval":req["operator_review_confirmed"]=False
    elif change=="document":req["document"]+=" 新增资料。"
    elif change=="goal":req["metadata"]["goal"]="Investigate response_y near input limits."
    elif change=="replay_digest":req["replay"]["remaining_budget"]=0
    elif change=="units":req["replay"]["response"]["unit"]="A"
    elif change=="truth":req["replay"]["truth_quarantine"]["true_structure_loaded"]=True
    elif change=="live":req["replay"]["experiments"][-1]["execution_mode"]="LIVE"
    elif change=="unsafe":req["replay"]["experiments"][-1]["safety_eligible"]=False
    elif change=="extra_field":req["replay"]["hypotheses"]=[]
    if change in ("units","truth","live","unsafe","extra_field"):
        req["reviewed_replay_sha256"]=c.planner.digest(req["replay"])
    def forbidden(*args,**kwargs):raise AssertionError("invalid request reached numerical fitting")
    monkeypatch.setattr(c.portfolio,"build_active_request",forbidden)
    with pytest.raises(ValueError):c.run(tmp_path,req)


def test_failed_adapter_does_not_rank_one_family(monkeypatch,tmp_path):
    req=replay_request()
    monkeypatch.setattr(c.portfolio,"build_active_request",lambda q:({},{
        "request_sha256":c.planner.digest(q),
        "source_evidence_sha256":c.planner.digest(q["source_evidence"]),
        "adapter_statuses":{"lagged_response":{"status":"READY"},"saturation":{"status":"ABSTAINED"}}}))
    def forbidden(*args,**kwargs):raise AssertionError("partial bank reached DOR")
    monkeypatch.setattr(c.discovery,"run_offline",forbidden)
    result=c.run(tmp_path,req)
    assert result["status"]=="BLOCKED_ADAPTER" and result["provider_calls"]==0
    assert result["competition_candidate_ids"]==["H1","H2"]


def test_real_pinned_solver_uses_both_candidates_without_model(monkeypatch,tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        pytest.skip("exact-source provider runtime not configured")
    req=replay_request()
    def forbidden(*args,**kwargs):raise AssertionError("numerical planning called model")
    monkeypatch.setattr(c.planner,"config",forbidden)
    monkeypatch.setattr(c.planner,"generate",forbidden)
    result=c.run(tmp_path,req)
    assert result["status"]=="ADVISORY_EXPERIMENT_REVIEW"
    assert result["provider_calls"]==1 and result["generation_calls"]==0
    assert result["input_tokens"]==result["output_tokens"]==0
    assert result["active_discovery"]["provider_commit"]==c.discovery.DOR_COMMIT
    assert result["active_discovery"]["observations_used"]==0
    assert result["calibration_replays_excluded"]==2
    assert result["recommendation"]["experiment_id"] in result["prospective_experiment_ids"]
    assert result["ranking_score"]["expected_structure_information_gain_bits"]>0
    family=result["family_analysis"]
    assert family["prior_family_entropy_bits"]==pytest.approx(1.0)
    assert family["family_prior_mass"]==pytest.approx({"lagged_response":.5,"saturation":.5})
    assert family["same_particle_weights"]
    assert family["observations_used"]==0
    assert len(family["ranked_experiments"])==len(result["prospective_experiment_ids"])
    assert all(0<=row["expected_family_information_gain_bits"]<=1.0+1e-8 for row in family["ranked_experiments"])
    assert family["one_step_budget_frontier"][0]["best_experiment_id"] is None
    assert not family["execution_authorized"]
    assert result["portfolio_receipt"]["merge_report"]["family_prior_mass"]=={"lagged_response":.5,"saturation":.5}
    assert result["binding"]["candidate_to_family"]=={"H1":"lagged_response","H2":"saturation"}
    review=c.plan(plan_request())
    assert result["binding"]["source_document_sha256"]==review["binding"]["document_sha256"]
    assert result["binding"]["source_evidence_sha256"]==c.planner.digest(review["source_evidence"])
    assert result["binding"]["solver_source_evidence_sha256"]==result["portfolio_receipt"]["source_evidence_sha256"]
    assert result["ranked_result_sha256"]==c.planner.digest(result["active_discovery"])
    assert not result["execution_authorized"] and not result["physical_truth_verified"]


def test_plan_http_auth_and_review_only(tmp_path):
    with design_http_server(tmp_path) as (url,_):
        client=build_opener(HTTPCookieProcessor())
        def post(path,body):
            raw=json.dumps(body,ensure_ascii=False).encode()
            with client.open(Request(url+path,data=raw,headers={"Content-Type":"application/json"}),timeout=90) as res:
                return json.load(res)
        endpoint="/api/v2/diagnostic-design/competition-plan"
        with pytest.raises(HTTPError) as denied:post(endpoint,plan_request())
        assert denied.value.code==401
        for op in ("setup","login"):
            post("/api/auth/"+op,{"username":"fixture-admin","password":"Fixture-password-123"})
        p=post(endpoint,plan_request())
        assert p["competition_candidate_ids"]==["H1","H2"]
        assert p["numerical_provider_calls"]==p["generation_calls"]==0
        req=replay_request();req["operator_review_confirmed"]=False
        with pytest.raises(HTTPError) as invalid:post("/api/v2/diagnostic-design/competition-evidence",req)
        assert invalid.value.code==400


def test_solver_receipt_mismatch_blocks_provider(monkeypatch,tmp_path):
    req=replay_request()
    monkeypatch.setattr(c.portfolio,"build_active_request",lambda q:({},{
        "request_sha256":c.planner.digest(q),"source_evidence_sha256":"a"*64,
        "adapter_statuses":{f:{"status":"READY"} for f in c.FAMILIES}}))
    def forbidden(*args,**kwargs):raise AssertionError("unbound solver receipt reached provider")
    monkeypatch.setattr(c.discovery,"run_offline",forbidden)
    with pytest.raises(ValueError,match="回执"):c.run(tmp_path,req)
