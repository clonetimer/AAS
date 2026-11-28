"""R2 retrieval gates and live HTTP fixture; independent of real model benchmark."""
from __future__ import annotations
import copy,json
from pathlib import Path
import pytest
from scripts.server import diagnostic_mechanism_planner as p,diagnostic_planner_retrieval as r,diagnostic_design_p0 as p0
from tests.test_diagnostic_mechanism_planner import metadata,fake_ollama
from tests.test_diagnostic_design_p1b import relation_csv,rel_request
from tests.test_diagnostic_design_p1 import require_runtime,wait
from tests.diagnostic_design_http_fixture import design_http_server
from scripts.server import diagnostic_design_p1 as p1

def prepare(m):
    m,e,c,_=p.build_input(m)
    return m,e,c,r.prepare(m,e,c)

def test_frozen_catalog_retrieval_coverage():
    directory=Path(__file__).parent
    cases=json.loads((directory/"p1c_planner_cases.json").read_text(encoding="utf-8"))+json.loads((directory/"p1c_adaptive_cases.json").read_text(encoding="utf-8"))
    for case in cases:
        m,e,c,q=prepare(case["metadata"])
        if case["expected"]:
            assert not q["block"],case["id"]
            assert len(q["options"])<=r.MAX_OPTIONS
            possible=[{"kind":x["kind"],"driver":c[x["driver"]]["name"],"response":c[x["response"]]["name"]} for x in q["options"]]
            assert all(x in possible for x in case["expected"]),case["id"]
        # Never treat a local precheck as an LLM acceptance result.
        if q["block"]:
            a,questions=r.resolve(q,None,m,e,c)
            assert not a and questions and not q["messages"]
        else:
            assert q["schema"]["properties"]["choice"]["enum"]==[x["id"] for x in q["options"]]+["NONE"]
            assert "".join(s for _,s in json.loads(q["messages"][1]["content"])["m"])==m["mechanism"]
            with pytest.raises(ValueError):r.resolve(q,{"choice":"R999"},m,e,c)
            with pytest.raises(ValueError):r.resolve(q,{"choice":"R1","code":"print(1)"},m,e,c)

@pytest.mark.parametrize("case_id",["N05A","N06A","N07A","N08","N09","N11A","N12"])
def test_negative_prechecks_without_provider(case_id,monkeypatch):
    cases=json.loads((Path(__file__).parent/"p1c_adaptive_cases.json").read_text(encoding="utf-8"))
    m=next(c["metadata"] for c in cases if c["id"]==case_id)
    with fake_ollama(monkeypatch,{"choice":"R1"}) as calls:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY","retrieval")
        q=p.plan(m)
        assert q["route"]=="LOCAL_CLARIFICATION" and q["generation_calls"]==0
        assert q["current_usage"]["input_tokens"]==q["current_usage"]["output_tokens"]==0
        assert not q["candidates"] and q["questions"] and not calls

def test_choice_and_cache_with_real_http(monkeypatch):
    with fake_ollama(monkeypatch,{"choice":"R1"}) as calls:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY","retrieval")
        a=p.plan(metadata());b=p.plan(metadata())
        assert a["route"]=="LLM_SHORTLIST_SELECTION" and a["generation_calls"]==1
        assert a["candidates"][0]["relation"]=={"kind":"affine_response","driver":"rw_speed","response":"rw_temp"}
        assert a["semantic_truth_verified"] is False and a["usage"]["output_tokens"]==8
        assert b["cache_hit"] and b["generation_calls"]==0 and len(calls)==1
        assert calls[0]["format"]==p.obj({"choice":p.enum(["R1","NONE"])})
        assert calls[0]["options"]["num_predict"]==64
        payload=json.loads(calls[0]["messages"][1]["content"])
        assert set(payload)=={"g","m","o"} and "label" not in calls[0]["messages"][1]["content"]
        changed={**metadata(),"time_column":"time_ms"}
        c=p.plan(changed);assert len(calls)==2 and c["proposal_id"]!=a["proposal_id"]
    with fake_ollama(monkeypatch,{"choice":"NONE"}) as calls:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY","retrieval")
        a=p.plan(metadata());assert a["generation_calls"]==1 and not a["candidates"] and a["questions"]
    with fake_ollama(monkeypatch,{"choice":"R999"}) as calls:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY","retrieval")
        with pytest.raises(ValueError):p.plan(metadata())
        assert len(calls)==1 and not p._CACHE

def test_selected_relation_freezes_and_runs_real_algorithms(tmp_path,monkeypatch):
    require_runtime()
    raw=relation_csv();q=rel_request(raw);q["config"].update(metadata())
    with fake_ollama(monkeypatch,{"choice":"R1"}) as calls:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY","retrieval")
        proposal=p.plan(metadata())
        q["config"]["relation"]={**proposal["candidates"][0]["relation"],"confirmed":True}
        q["config"]["planner_approval"]={"proposal_id":proposal["proposal_id"],"candidate_index":0}
        a=p0.audit(raw,"flight.csv",q)
        pr=a["plan"]["config"]["planner_provenance"]
        assert pr["strategy"]==r.VERSION and pr["catalog_sha256"]==p.digest(r.load_catalog())
        wrong=copy.deepcopy(q);wrong["config"]["time_column"]="unknown_time"
        with pytest.raises(ValueError):p0.audit(raw,"flight.csv",wrong)
        frozen=p0.freeze(tmp_path,raw,"flight.csv",{**q,"plan_sha256":a["plan_sha256"],"normal_confirmed":True})
        with design_http_server(tmp_path) as (_,app):
            task=p1.start(app,frozen["id"])
            t=wait(app,task["task_id"]);assert t["status"]=="completed",t
            report=p1.get_run(tmp_path,frozen["id"])["report"]
            assert report["planner_provenance"]==pr and report["mechanism_compiled"] and report["source_receipt"]["fit_calls"]==4
            assert report["final_payload_sent"] is False and len(calls)==1


def test_original_invalid_metadata_stays_rejected():
    cases=json.loads((Path(__file__).parent/"p1c_retrieval_cases.json").read_text(encoding="utf-8"))
    for i in ("N01","N05","N06","N07","N11"):
        m=next(c["metadata"] for c in cases if c["id"]==i)
        with pytest.raises(ValueError,match="真值或重复字段"):p.normalize(m)

def test_adaptive_unique_and_no_model_fallback(monkeypatch):
    monkeypatch.setenv("AAS_PLANNER_STRATEGY","adaptive")
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","disabled")
    with p._LOCK:p._CACHE.clear()
    a=p.plan(metadata());b=p.plan(metadata())
    assert a["route"]=="LOCAL_UNIQUE_PROPOSAL" and a["generation_calls"]==0
    assert a["provider"]=="local_catalog" and a["strategy"]==r.ADAPTIVE_VERSION
    assert a["candidates"][0]["relation"]=={"kind":"affine_response","driver":"rw_speed","response":"rw_temp"}
    assert a["semantic_truth_verified"] is False and a["current_usage"]["input_tokens"]==a["current_usage"]["output_tokens"]==0
    assert b["cache_hit"] and b["proposal_id"]==a["proposal_id"]
    cases=json.loads((Path(__file__).parent/"p1c_adaptive_cases.json").read_text(encoding="utf-8"))
    m=next(c["metadata"] for c in cases if c["id"]=="N03")
    a=p.plan(m)
    assert a["route"]=="LOCAL_MULTI_CLARIFICATION" and not a["candidates"] and a["questions"]
    with p._LOCK:p._CACHE.clear()

def test_adaptive_only_multi_invokes_model(monkeypatch):
    cases=json.loads((Path(__file__).parent/"p1c_adaptive_cases.json").read_text(encoding="utf-8"))
    m=next(c["metadata"] for c in cases if c["id"]=="N03")
    with fake_ollama(monkeypatch,{"choice":"R2"}) as calls:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY","adaptive")
        a=p.plan(metadata());assert a["generation_calls"]==0 and not calls
        q=p.plan(m)
        assert q["route"]=="LLM_SHORTLIST_SELECTION" and len(calls)==1
        assert q["candidates"][0]["relation"]=={"kind":"affine_response","driver":"pump_rpm","response":"pressure_out"}
        ambiguous=next(c["metadata"] for c in cases if c["id"]=="M03")
        q=p.plan(ambiguous);assert q["generation_calls"]==0 and not q["candidates"] and len(calls)==1
