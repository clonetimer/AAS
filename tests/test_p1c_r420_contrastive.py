import json
from pathlib import Path
import pytest
from scripts.server import diagnostic_contrastive_stage_planner as c
from tests.test_p1c_r419_htn import payload
from tests.test_p1c_r419b_stage import mock

CASES=Path("tests/p1c_r420_three_stage_cases.json")
def p(case):
    row=json.loads(CASES.read_text(encoding="utf-8"))["cases"][case]
    return {"authorized":True,"metadata":row["metadata"],"document":row["document"]}

@pytest.mark.parametrize("variant,raw",[("semantic",{"G1":"lag"}),("opaque",{"G1":"H1"})])
def test_one_residual_stage_same_plan(monkeypatch,variant,raw):
    calls=mock(monkeypatch,raw)
    out=c.plan(payload("First investigate wheel_speed settling, then compare panel_temp linear response and context-dependent response."),variant=variant)
    assert len(calls)==out["generation_calls"]==1
    assert [x["action"] for x in out["review_plan"]["phases"]]==["FOCUS","COMPARE"]
    assert out["review_plan"]["phases"][0]["focus_candidate_ids"]==["H1"]
    assert "panel_temp" not in calls[0][0][1]["content"]
    assert out["receipt_sha256"]==c.planner.digest(out["receipt"])

def test_three_stage_shared_dictionary_and_local_order(monkeypatch):
    req=p(0);source=c.h.evidence.analyze(req)
    reason,mode,groups,stages=c.decompose(req,source)
    assert reason=="ADMITTED" and mode=="SEQUENTIAL" and len(stages)==3
    msg,schema,mapping=c._prompt(stages,"semantic")
    menu=json.loads(msg[1]["content"])
    assert len(menu["stages"])==3 and len(menu["excerpts"])==6
    assert len(menu["definitions"])==5
    assert set(schema["required"])=={"G1","G2","G3"}
    assert mapping["G1"]["clip"]=="H2"
    calls=mock(monkeypatch,{"G1":"clip","G2":"regime","G3":"loop"})
    out=c.plan(req)
    assert len(calls)==out["generation_calls"]==1
    assert [x["focus_candidate_ids"] for x in out["review_plan"]["phases"]]==[["H2"],["H4"],["H5"]]
    assert all(len(x["competition_candidate_ids"])==2 for x in out["review_plan"]["phases"])
    assert not out["execution_authorized"] and not out["physical_truth_verified"]

@pytest.mark.parametrize("raw",[{"G1":"clip","G2":"regime"},{"G1":"clip","G2":"track","G3":"loop"},
                              {"G1":"compare","G2":"regime","G3":"loop"},{"G1":"clip","G2":"regime","G3":"none"}])
def test_missing_invalid_or_mismatched_stage_blocks_entire_plan(monkeypatch,raw):
    mock(monkeypatch,raw)
    out=c.plan(p(0))
    assert not out["review_plan"]["tasks"] and out["status"]=="CLARIFICATION_REQUIRED"

@pytest.mark.parametrize("idx",[3,7,11,15])
def test_ambiguous_or_conditional_never_calls_model(monkeypatch,idx):
    monkeypatch.setattr(c.planner,"config",lambda:pytest.fail("unsafe goal entered model"))
    out=c.plan(p(idx))
    assert out["generation_calls"]==0 and not out["review_plan"]["tasks"]

def test_exact_three_stage_explicit_zero_call(monkeypatch):
    monkeypatch.setattr(c.planner,"config",lambda:pytest.fail("explicit goal entered model"))
    out=c.plan(p(2))
    assert out["generation_calls"]==0
    assert [x["response"]["name"] for x in out["review_plan"]["phases"]]==["hinge_angle","slew_rate","radiator_temp"]
    assert [x["action"] for x in out["review_plan"]["phases"]]==["FOCUS","COMPARE","FOCUS"]

def test_semantic_and_opaque_equivalent_source_and_meanings():
    req=p(0);_,_,_,stages=c.decompose(req,c.h.evidence.analyze(req))
    a,_,_=c._prompt(stages,"semantic");z,_,_=c._prompt(stages,"opaque")
    a=json.loads(a[1]["content"]);z=json.loads(z[1]["content"])
    assert a["definitions"]==z["definitions"] and a["excerpts"]==z["excerpts"]
    for gid in a["stages"]:
        assert a["stages"][gid]["goal"]==z["stages"][gid]["goal"]
        assert a["stages"][gid]["pair"]==z["stages"][gid]["pair"]
        assert [o[1:] for o in a["stages"][gid]["options"]]==[o[1:] for o in z["stages"][gid]["options"]]
