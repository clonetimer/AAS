"""Product P2: actual pinned autogen consumer and explicit baseline handoff."""
import copy
import json
import os
from pathlib import Path
import pytest
from scripts.server import diagnostic_workbench_autogen as a
from scripts.server import diagnostic_mechanism_workbench as w
from tests.test_p1c_mechanism_workbench import payload,review_request

def req(action="COMPARE",focus=None,document=None):
    p=payload(**({"document":document} if document else {}))
    rr=review_request(p,action,focus);review=w.review(rr)
    return {"schema":a.REQUEST,"review_request":rr,"reviewed_plan_sha256":review["binding_sha256"],"operator_design_confirmed":True}

@pytest.mark.parametrize("kind",["approval","stale","single","extra"])
def test_reject_before_worker(monkeypatch,tmp_path,kind):
    q=req()
    if kind=="approval":q["operator_design_confirmed"]=False
    elif kind=="stale":q["reviewed_plan_sha256"]="0"*64
    elif kind=="single":q=req("FOCUS","H1","command_u 到 response_y 的响应存在动态滞后。")
    elif kind=="extra":q["telemetry"]=[]
    monkeypatch.setattr(a,"_run",lambda *x:pytest.fail("invalid plan reached autogen"))
    with pytest.raises(ValueError):a.design(tmp_path,q)

def test_unverified_provider_files_rejected(tmp_path):
    for name in a.BLOBS:(tmp_path/name).write_text("print('not upstream')")
    with pytest.raises(ValueError):a.verify(tmp_path)

def test_actual_autogen_review_and_prefill(tmp_path,monkeypatch):
    if not os.environ.get("AAS_WORKBENCH_AUTOGEN_ROOT"):pytest.skip("exact provider runtime required")
    monkeypatch.setattr(w.planner,"config",lambda:pytest.fail("LLM must not be configured"))
    r=a.design(tmp_path,req());f=a.design(tmp_path,req("FOCUS","H2"))
    assert r["provider_calls"]==1 and r["generation_calls"]==0
    assert r["manifest"]["competition_candidate_ids"]==["H1","H2"]
    assert r["manifest"]["candidate_hints"]==f["manifest"]["candidate_hints"]
    assert r["manifest"]["competition_requirements"]==f["manifest"]["competition_requirements"]
    assert r["manifest"]["unique_requirement_count"]==11
    assert r["binding_sha256"]==a.digest(r["binding"])
    assert r["binding"]["manifest_sha256"]==a.digest(r["manifest"])
    assert not r["mechanism_feature_execution_available"] and not r["training_performed"]
    d=r["baseline_prefill"]
    assert d["design_binding_sha256"]==r["binding_sha256"] and d["baseline_only"]
    assert not d["relation_auto_applied"] and not d["execution_authorized"]
    assert "document" not in d and "source" not in d
    assert d["observations"]==[{"name":"command_u","unit":"V"},{"name":"response_y","unit":"N"}]

def test_actual_unsupported_solver_preserved(tmp_path):
    if not os.environ.get("AAS_WORKBENCH_AUTOGEN_ROOT"):pytest.skip("exact provider runtime required")
    r=a.design(tmp_path,req(document="command_u 到 response_y 的响应存在动态滞后。\n\ncommand_u 到 response_y 的响应存在迟滞回线。"))
    assert {h["family"] for h in r["manifest"]["candidate_hints"]}=={"lagged_response","hysteresis"}
    assert not r["manifest"]["numerical_adapter_available"]
    assert not r["execution_authorized"]
