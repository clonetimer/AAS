"""Exploratory real-model paired prompt test, fixed synthetic cases, no fitting."""
from __future__ import annotations
import argparse,json,os,statistics,time,subprocess
from pathlib import Path
from scripts.server import diagnostic_mechanism_planner as p

def run(cases_path,output):
    cases=json.loads(Path(cases_path).read_text(encoding="utf-8"))
    cfg=p.config()
    if not cfg["configured"] or cfg["provider"]!="ollama":raise ValueError("local Ollama required")
    identity=p._model_identity(cfg)
    if not identity.removeprefix("sha256:").startswith("65ec06548149"):
        raise ValueError("unexpected model digest for frozen qwen2.5:1.5b comparison")
    rows=[]
    for i,case in enumerate(cases):
        for mode in (("expanded","compact") if i%2==0 else ("compact","expanded")):
            meta,ev,ch,messages=p.build_input(case["metadata"],verbose=mode=="expanded")
            # Force model unload to avoid carrying the other prompt's KV state.
            # Empty /generate is the runtime unload operation, not a planning call.
            p._http("ollama",cfg["port"],"/api/generate",{"model":cfg["model"],"keep_alive":0},timeout=30)
            row={"case":case["id"],"mode":mode,"input_bytes":len(messages[1]["content"].encode("utf-8")),"expected":case["expected"],"generation_calls":1,
                "structure_valid":False,"exact_ready_match":False,"evidence_match":False,"accepted_unexpected":None}
            try:
                raw,usage,model=p.generate(cfg,messages)
                row.update(raw=raw,usage=usage,actual_model=model)
                cand,questions=p.validate(raw,meta,ev,ch)
                ready=[c["relation"] for c in cand if c["status"]=="REVIEW_REQUIRED"]
                expected=case["expected"]
                canonical=lambda a:sorted(p.compact(x) for x in a)
                row.update(structure_valid=True,exact_ready_match=canonical(ready)==canonical(expected),
                    evidence_match=all(set(e["id"] for e in c["evidence"]).issuperset(case["evidence"]) for c in cand if c["status"]=="REVIEW_REQUIRED") and bool(ready)==bool(expected),
                    accepted_unexpected=sum(p.compact(x) not in canonical(expected) for x in ready),
                    candidates=cand,questions=questions)
            except (ValueError,TypeError,KeyError,AttributeError) as e:
                row["error"]=str(e)[:200]
            rows.append(row)
            print(case["id"],mode,row["structure_valid"],row["exact_ready_match"],row.get("usage"),flush=True)
            Path(output).write_text(json.dumps({"status":"PARTIAL","model_identity":identity,"rows":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    if p._model_identity(cfg)!=identity:raise ValueError("model digest changed")
    summary={}
    for mode in ("expanded","compact"):
        rr=[r for r in rows if r["mode"]==mode]
        sums={}
        for metric in ("input_tokens","output_tokens","cached_input_tokens","latency_ms"):
            vals=[r.get("usage",{}).get(metric) for r in rr]
            sums[metric]=sum(vals) if all(type(v) is int for v in vals) else None
        summary[mode]={"cases":len(rr),"valid":sum(r["structure_valid"] for r in rr),
            "exact_ready_match":sum(r["exact_ready_match"] for r in rr),"evidence_match":sum(r["evidence_match"] for r in rr),
            "unexpected_ready":sum(r.get("accepted_unexpected") or 0 for r in rr),
            "input_bytes":sum(r["input_bytes"] for r in rr),"usage_totals":sums}
    Path(output).write_text(json.dumps({"status":"EXPLORATORY_COMPLETE","model_identity":identity,
        "model":cfg["model"],"cases_sha256":p.digest(cases),"provider":"ollama","cases":len(cases),
        "protocol":"Same model/schema/system instruction, metadata named objects vs tuples, alternating order, unload before each generation, no retries. Synthetic tests only; exact ready-set gate is not expert semantic accuracy. Actual provider counters; null when unavailable.",
        "summary":summary,"rows":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    if not any(r.get("usage",{}).get("input_tokens") is not None for r in rows):raise ValueError("no actual token counters returned")
def main():
    a=argparse.ArgumentParser();a.add_argument("--cases",required=True);a.add_argument("--output",required=True);x=a.parse_args();run(x.cases,x.output)
if __name__=="__main__":main()
