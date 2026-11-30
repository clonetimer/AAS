import json
from pathlib import Path
import pytest
from scripts.server import diagnostic_factored_stage_planner as f

CASES=Path("tests/p1c_r420_three_stage_cases.json")
def payload(idx):
    r=json.loads(CASES.read_text(encoding="utf-8"))["cases"][idx]
    return {"metadata":r["metadata"],"document":r["document"],"authorized":True}

def fixture(monkeypatch,choices):
    calls=[];replies=iter(choices)
    monkeypatch.setattr(f.planner,"config",lambda:{"configured":True,"provider":"ollama","model":"fixture"})
    monkeypatch.setattr(f.planner,"_model_identity",lambda cfg:"fixture-digest")
    def generate(cfg,messages,schema,cap):
        calls.append((messages,schema,cap))
        value=next(replies)
        if isinstance(value,Exception):raise value
        return value,{"input_tokens":200,"output_tokens":8,"cached_input_tokens":0,"latency_ms":2},"fixture"
    monkeypatch.setattr(f.planner,"generate",generate)
    return calls

def test_identical_evidence_per_stage_and_shared_output_cap():
    *_,stages=f.prepare(payload(0))
    assert len(stages)==3
    batch=f._requests(stages,"batch");split=f._requests(stages,"split")
    assert len(batch)==1 and len(split)==3
    assert sum(r["cap"] for r in batch)==sum(r["cap"] for r in split)==48
    bm=json.loads(batch[0]["messages"][1]["content"])
    for req in split:
        sm=json.loads(req["messages"][1]["content"]);gid=req["stages"][0]["group"]["id"]
        assert sm["stages"][gid]==bm["stages"][gid]
        assert all(bm["definitions"][k]==v for k,v in sm["definitions"].items())
        assert all(bm["excerpts"][k]==v for k,v in sm["excerpts"].items())
        assert req["schema"]["properties"][gid]==batch[0]["schema"]["properties"][gid]

@pytest.mark.parametrize("strategy,choices,count",[("batch",[{"G1":"clip","G2":"regime","G3":"loop"}],1),
    ("split",[{"G1":"clip"},{"G2":"regime"},{"G3":"loop"}],3)])
def test_same_complete_review_plan_and_actual_accounting(monkeypatch,strategy,choices,count):
    calls=fixture(monkeypatch,choices);out=f.plan(payload(0),strategy=strategy)
    assert out["generation_calls"]==len(calls)==count
    assert out["usage"]["input_tokens"]==200*count
    assert sum(x[2] for x in calls)==48
    assert [p["focus_candidate_ids"] for p in out["review_plan"]["phases"]]==[["H2"],["H4"],["H5"]]
    assert out["receipt_sha256"]==f.planner.digest(out["receipt"])
    assert all(len(p["competition_candidate_ids"])==2 for p in out["review_plan"]["phases"])
    assert not out["execution_authorized"]

def test_split_invalid_or_none_never_compiles_partial_plan(monkeypatch):
    calls=fixture(monkeypatch,[{"G1":"clip"},{"G2":"none"},{"G3":"loop"}])
    out=f.plan(payload(0),strategy="split")
    assert len(calls)==3 and out["status"]=="CLARIFICATION_REQUIRED"
    assert not out["review_plan"]["tasks"]
    assert out["decision"]["model_actions"]=={"G1":"H2","G2":"NONE","G3":"H5"}

def test_unknown_usage_is_not_zero_and_other_stages_are_audited(monkeypatch):
    calls=fixture(monkeypatch,[{"G1":"clip"},ValueError("transport invalid"),{"G3":"loop"}])
    out=f.plan(payload(0),strategy="split")
    assert len(calls)==3 and not out["review_plan"]["tasks"]
    assert out["usage"]["input_tokens"] is None
    assert out["decision"]["call_receipts"][1]["error"]=="ValueError"
    assert out["decision"]["call_receipts"][0]["usage"]["input_tokens"]==200

@pytest.mark.parametrize("idx",[2,3,7,11,15])
def test_local_or_unresolved_no_call(monkeypatch,idx):
    monkeypatch.setattr(f.planner,"config",lambda:pytest.fail("unexpected LLM call"))
    a=f.plan(payload(idx),strategy="batch");b=f.plan(payload(idx),strategy="split")
    assert a["generation_calls"]==b["generation_calls"]==0
    assert a["review_plan"]==b["review_plan"]

def test_total_input_byte_limit_before_calls(monkeypatch):
    monkeypatch.setattr(f,"MAX_INPUT_BYTES",1)
    monkeypatch.setattr(f.planner,"config",lambda:pytest.fail("input budget bypass"))
    out=f.plan(payload(0),strategy="split")
    assert out["generation_calls"]==0 and out["decision"]["reason"]=="AGGREGATE_PROMPT_BUDGET"
