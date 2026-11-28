"""Real local R2 selection; old cases are development, new cases synthetic.
Compare to no-LLM unique retrieved option ablation, never call it a blind trial.
"""
from __future__ import annotations
import argparse,json,time
from pathlib import Path
from scripts.server import diagnostic_mechanism_planner as p,diagnostic_planner_retrieval as r
MODEL_DIGEST="65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"
def ready(cand):
    return [x["relation"] for x in cand if x["status"]=="REVIEW_REQUIRED"]
def eq(a,b):
    return sorted(p.compact(x) for x in a)==sorted(p.compact(x) for x in b)
def run(old,new,output):
    cfg=p.config();assert cfg["provider"]=="ollama" and cfg["configured"]
    identity=p._model_identity(cfg)
    assert identity.removeprefix("sha256:")==MODEL_DIGEST,identity
    groups=[("historical_dev",json.loads(Path(old).read_text(encoding="utf-8"))),("repaired_and_new_synthetic",json.loads(Path(new).read_text(encoding="utf-8")))]
    rows=[]
    for group,cases in groups:
        for case in cases:
            meta,ev,ch,_=p.build_input(case["metadata"]);q=r.prepare(meta,ev,ch)
            expected=case["expected"]
            # Ablation: unique local option, otherwise abstain. No LLM or model-generated relations.
            a0,_=r.resolve(q,None if q["block"] else {"choice":q["options"][0]["id"] if len(q["options"])==1 else "NONE"},meta,ev,ch)
            row={"group":group,"case":case["id"],"expected":expected,"options":q["options"],"local_block":q["block"],"local_only_ready":ready(a0),
                "local_only_exact":eq(ready(a0),expected),"generation_calls":0,"structure_valid":False,"exact_ready_match":False,"unexpected_ready":None}
            route,local_raw=r.route(q,meta,"adaptive",True);row["route"]=route
            started=time.perf_counter()
            try:
                if route!="LLM_SHORTLIST_SELECTION":
                    raw=local_raw;usage={"input_tokens":0,"output_tokens":0,"cached_input_tokens":0,"latency_ms":0}
                else:
                    p._http("ollama",cfg["port"],"/api/generate",{"model":cfg["model"],"keep_alive":0},timeout=30)
                    row["generation_calls"]=1
                    raw,usage,actual=p.generate(cfg,q["messages"],q["schema"],r.OUTPUT_LIMIT)
                    row["actual_model"]=actual
                row.update(raw=raw,usage=usage)
                a,questions=r.resolve(q,raw,meta,ev,ch);chosen=ready(a)
                row.update(structure_valid=True,ready=chosen,exact_ready_match=eq(chosen,expected),
                    unexpected_ready=sum(not any(x==e for e in expected) for x in chosen),
                    questions=questions,candidates=a)
            except (ValueError,TypeError,KeyError,AttributeError) as e:row["error"]=str(e)[:200]
            row["elapsed_ms"]=round((time.perf_counter()-started)*1000)
            rows.append(row);print(group,case["id"],row["local_block"],row["generation_calls"],row["exact_ready_match"],row.get("usage"),flush=True)
            Path(output).write_text(json.dumps({"status":"PARTIAL","rows":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    assert p._model_identity(cfg)==identity
    summary={}
    for group,cases in groups:
        rr=[x for x in rows if x["group"]==group]
        def total(k):
            vs=[x.get("usage",{}).get(k) for x in rr];return sum(vs) if all(type(v) is int for v in vs) else None
        summary[group]={"cases":len(rr),"valid":sum(x["structure_valid"] for x in rr),
            "exact_ready_match":sum(x["exact_ready_match"] for x in rr),"positive_cases":sum(bool(x["expected"]) for x in rr),
            "positive_exact":sum(x["exact_ready_match"] and bool(x["expected"]) for x in rr),
            "negative_cases":sum(not x["expected"] for x in rr),"negative_exact":sum(x["exact_ready_match"] and not x["expected"] for x in rr),
            "unexpected_ready":sum(x["unexpected_ready"] or 0 for x in rr),"unknown_unexpected_count":sum(x["unexpected_ready"] is None for x in rr),
            "local_only_exact":sum(x["local_only_exact"] for x in rr),"local_only_positive_exact":sum(x["local_only_exact"] and bool(x["expected"]) for x in rr),
            "generation_calls":sum(x["generation_calls"] for x in rr),"local_prechecks":sum(bool(x["local_block"]) for x in rr),"local_unique":sum(x["route"]=="LOCAL_UNIQUE_PROPOSAL" for x in rr),"local_multi_clarifications":sum(x["route"]=="LOCAL_MULTI_CLARIFICATION" for x in rr),
            "input_tokens":total("input_tokens"),"output_tokens":total("output_tokens"),"cached_input_tokens":total("cached_input_tokens"),"provider_latency_ms":total("latency_ms")}
    result={"status":"EXPLORATORY_COMPLETE","model_identity":identity,"catalog_sha256":p.digest(r.load_catalog()),
        "case_sha256":{g:p.digest(c) for g,c in groups},"summary":summary,"rows":rows,
        "limitations":"Historical six reused after inspecting errors. Original N cases failed admission before any new-case score; five reserved-name cases renamed with supersedes records without relaxing P0. Added three M cases; all cases frozen at this revision before execution. Synthetic fixture, not independent domain expert review. No semantic/flight qualification. Model only selects ID; local rule ablation records value beyond unique retrieval."}
    Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    if not any(x["generation_calls"] and x.get("usage",{}).get("input_tokens") is not None for x in rows):raise ValueError("no actual model token evidence")
def main():
    a=argparse.ArgumentParser();a.add_argument("--old",required=True);a.add_argument("--new",required=True);a.add_argument("--output",required=True);x=a.parse_args();run(x.old,x.new,x.output)
if __name__=="__main__":main()
