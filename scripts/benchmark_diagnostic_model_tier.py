"""Frozen multi-candidate model tier comparison, separate from product branch.
No prompt tuning, no evaluation-set changes, no automatic escalation.
"""
from __future__ import annotations
import argparse,json,time
from pathlib import Path
from scripts.server import diagnostic_mechanism_planner as p,diagnostic_planner_retrieval as r
CASES=("N03","M01","M02","N10","M03")
PREFIX={"qwen2.5:3b":"357c53fb659c","qwen2.5:7b":"845dbda0ea48"}
def ready(c):
    return [v["relation"] for v in c if v["status"]=="REVIEW_REQUIRED"]
def run(cases_path,out):
    cfg=p.config()
    assert cfg["provider"]=="ollama" and cfg["configured"] and cfg["model"] in PREFIX
    identity=p._model_identity(cfg)
    assert identity.removeprefix("sha256:").startswith(PREFIX[cfg["model"]])
    rawcases=json.loads(Path(cases_path).read_text(encoding="utf-8"))
    cases=[next(x for x in rawcases if x["id"]==i) for i in CASES]
    rows=[]
    for i,case in enumerate(cases):
        meta,ev,ch,_=p.build_input(case["metadata"])
        q=r.prepare(meta,ev,ch)
        assert not q["block"] and len(q["options"])>=2,case["id"]
        # Negative stress cases normally stay local. Force LLM only in this
        # study to check that a stronger model does not blindly choose.
        orders=("original","reversed") if case["expected"] else ("original",)
        if i%2:orders=tuple(reversed(orders))
        for order in orders:
            messages=[dict(x) for x in q["messages"]]
            payload=json.loads(messages[1]["content"])
            if order=="reversed":payload["o"].reverse()
            messages[1]["content"]=p.compact(payload)
            row={"case":case["id"],"order":order,"expected":case["expected"],"options":q["options"],
                "normally_llm_routed":bool(case["expected"]),"generation_calls":1,"valid":False,"exact":False}
            try:
                p._http("ollama",cfg["port"],"/api/generate",{"model":cfg["model"],"keep_alive":0},timeout=30)
                x,usage,model=p.generate(cfg,messages,q["schema"],r.OUTPUT_LIMIT)
                row.update(raw=x,usage=usage,actual_model=model)
                c,questions=r.resolve(q,x,meta,ev,ch)
                chosen=ready(c)
                row.update(valid=True,ready=chosen,questions=questions,
                    exact=sorted(p.compact(v) for v in chosen)==sorted(p.compact(v) for v in case["expected"]),
                    unexpected_ready=sum(v not in case["expected"] for v in chosen))
            except (ValueError,TypeError,KeyError,AttributeError) as exc:
                row["error"]=str(exc)[:200]
            rows.append(row)
            print(cfg["model"],case["id"],order,row["exact"],row.get("usage"),flush=True)
            Path(out).write_text(json.dumps({"status":"PARTIAL","model":cfg["model"],"identity":identity,"rows":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    assert p._model_identity(cfg)==identity
    totals={}
    for k in ("input_tokens","output_tokens","cached_input_tokens","latency_ms"):
        vals=[x.get("usage",{}).get(k) for x in rows]
        totals[k]=sum(vals) if all(type(v) is int for v in vals) else None
    pos=[x for x in rows if x["normally_llm_routed"]];neg=[x for x in rows if not x["normally_llm_routed"]]
    result={"status":"EXPLORATORY_COMPLETE","model":cfg["model"],"identity":identity,"catalog_sha256":p.digest(r.load_catalog()),
        "case_sha256":p.digest(cases),"protocol":"Existing frozen multi cases only; same system prompt, schema and cap64. Positive original/reversed prompt order, negative ambiguity stress only original. Cold load per call, no repair/retry. Not independent validation.",
        "summary":{"calls":len(rows),"valid":sum(x["valid"] for x in rows),"positive_original_exact":sum(x["exact"] and x["order"]=="original" for x in pos),
            "positive_both_orders_exact":sum(all(x["exact"] for x in pos if x["case"]==i) for i in CASES[:3]),
            "negative_stress_exact":sum(x["exact"] for x in neg),"unexpected_ready":sum(x.get("unexpected_ready",0) for x in rows),
            "unknown_unexpected":sum(not x["valid"] for x in rows),"usage_totals":totals},"rows":rows}
    Path(out).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    if not any(x.get("usage",{}).get("input_tokens") is not None for x in rows):raise ValueError("no provider token evidence")
def main():
    a=argparse.ArgumentParser();a.add_argument("--cases",required=True);a.add_argument("--out",required=True);v=a.parse_args();run(v.cases,v.out)
if __name__=="__main__":main()
