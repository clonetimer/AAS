"""Paired live local model research; authored cases, not independent validation."""
import argparse
import hashlib
import json
from pathlib import Path
from scripts.server import diagnostic_hypothesis_evidence as e
from scripts.server import diagnostic_adaptive_selector as a
from scripts.server import diagnostic_investigation_intent as i

def run(output,preflight=False):
    raw=Path("tests/p1c_r418_intent_cases.json").read_bytes();corpus=json.loads(raw)
    if corpus["protocol"]!="AAS-P1C-R418-INTENT-AUTHORED/1":raise ValueError("wrong corpus")
    identity=None
    if not preflight:
        cfg=e.planner.config()
        if not cfg["configured"] or cfg["provider"]!="ollama":raise RuntimeError("local model required")
        identity=e.planner._model_identity(cfg)
    rows=[]
    for case in corpus["cases"]:
        p={k:case[k] for k in ("document","metadata")};p["authorized"]=True
        pool=e.analyze(p)["candidates"]
        pool_ok={c["family"] for c in pool}==set(case["gold"]["families"]) and len(pool)==len(case["gold"]["families"])
        row={"id":case["id"],"pool_exact":pool_ok,"gold":case["gold"],"arms":{}}
        if not preflight and pool_ok:
            old=a.select(p,prompt_variant="r413")
            old_focus=old["selected_candidates"]
            old_action="FOCUS" if len(old_focus)==1 else "CLARIFY" if not old_focus else "MULTIPLE_UNCLASSIFIED"
            arms={"r414b":{"action":old_action,"family":old_focus[0]["family"] if len(old_focus)==1 else None,
                           "calls":old["selection_generation_calls"],"usage":old["selection_current_usage"],
                           "model_identity":old["selection_model_identity"],"reason":old["adaptive_decision"]["reason"]}}
            for name,forced in (("adaptive",False),("forced",True)):
                result=i.plan(p,force_control=forced)
                focused=[c for c in result["competition_candidates"] if c["id"] in result["focus_candidate_ids"]]
                assert not result["execution_authorized"] and not result["focus_prunes_competitors"]
                assert all(not t["execution_authorized"] for t in result["review_plan"]["tasks"])
                arms[name]={"action":result["action"],"family":focused[0]["family"] if focused else None,
                            "calls":result["generation_calls"],"usage":result["usage"],"model_identity":result["model_identity"],
                            "reason":result["decision"]["reason"],"receipt":result["receipt"],
                            "competitors":result["competition_candidate_ids"],"contrast":result["contrast_requirements"]}
            for arm,v in arms.items():
                if v["model_identity"] not in (None,identity):raise RuntimeError("model version changed")
                v["correct"]=v["action"]==case["gold"]["action"] and v["family"]==case["gold"]["focus_family"]
            row["arms"]=arms
        rows.append(row)
        print(case["id"],pool_ok,json.dumps({k:{x:v[x] for x in ("action","family","calls","usage","correct","reason")} for k,v in row["arms"].items()}),flush=True)
    summary={}
    for arm in ("r414b","adaptive","forced"):
        scored=[(r["gold"],r["arms"][arm]) for r in rows if arm in r["arms"]]
        if not scored:continue
        summary[arm]={"scored":len(scored),"exact":sum(v["correct"] for _,v in scored),
                      "compare_correct":sum(v["correct"] and g["action"]=="COMPARE" for g,v in scored),
                      "compare_cases":sum(g["action"]=="COMPARE" for g,_ in scored),
                      "focus_correct":sum(v["correct"] and g["action"]=="FOCUS" for g,v in scored),
                      "focus_cases":sum(g["action"]=="FOCUS" for g,_ in scored),
                      "clarify_correct":sum(v["correct"] and g["action"]=="CLARIFY" for g,v in scored),
                      "clarify_cases":sum(g["action"]=="CLARIFY" for g,_ in scored),
                      "wrong_nonclarify":sum(not v["correct"] and v["action"]!="CLARIFY" for _,v in scored),
                      "calls":sum(v["calls"] for _,v in scored),
                      "input_tokens_known":sum(v["usage"].get("input_tokens") or 0 for _,v in scored),
                      "output_tokens_known":sum(v["usage"].get("output_tokens") or 0 for _,v in scored),
                      "unknown_usage_calls":sum(v["calls"] for _,v in scored if v["usage"].get("input_tokens") is None or v["usage"].get("output_tokens") is None)}
    report={"schema":"AAS-P1C-R418-INTENT-EVAL/1","scope":"NEW_AUTHORED_SYNTHETIC_NOT_INDEPENDENT_REVIEW",
            "cohort_sha256":hashlib.sha256(raw).hexdigest(),"model_identity":identity,"cases":len(rows),
            "pool_exact":sum(r["pool_exact"] for r in rows),"summary":summary,"rows":rows}
    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print("R418_INTENT",json.dumps({k:v for k,v in report.items() if k!="rows"}),flush=True)
    if report["pool_exact"]!=report["cases"]:raise SystemExit("preflight pool mismatch")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);p.add_argument("--preflight-only",action="store_true")
    args=p.parse_args();run(args.output,args.preflight_only)
