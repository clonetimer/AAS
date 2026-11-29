"""Frozen newly authored cohort: local-only, R4.11 and R4.13 paired comparison.

No gold in model inputs, no cache/retry/cloud fallback. All attempted calls,
including malformed/failed responses, are charged if usage is known.
"""
import argparse
import hashlib
import json
from pathlib import Path

from scripts.server import diagnostic_hypothesis_evidence as e
from scripts.server import diagnostic_residual_selector as residual

def sig(rows):
    return {(c["family"],c["driver"]["name"],c["response"]["name"]) for c in rows}
def gold(rows):
    return {(c["family"],c["driver"],c["response"]) for c in rows}

def run(cases_path,output_path,preflight=False):
    raw=Path(cases_path).read_bytes()
    cohort=json.loads(raw)
    if cohort["protocol"]!="AAS-P1C-R413-AUTHORED-NEW-COHORT/1":
        raise ValueError("wrong cohort")
    rows=[]
    if not preflight:
        cfg=e.planner.config()
        if not cfg["configured"] or cfg["provider"]!="ollama":
            raise RuntimeError("local Ollama required")
        identity=e.planner._model_identity(cfg)
    else:
        identity=None
    for case in cohort["cases"]:
        p={k:case[k] for k in ("metadata","document")}
        p["authorized"]=True
        expected=gold(case["gold"]["selected"])
        pool=sig(e.analyze(p)["candidates"])
        pool_ok=pool==gold(case["gold"]["candidates"])
        arms={"local":e.select_grounded_candidates(p)}
        if not preflight and pool_ok:
            arms["r411"]=e.select_candidates(p,use_cache=False)
            arms["r413"]=residual.select(p)
        row={"id":case["id"],"kind":case["kind"],"group":case["group"],
             "candidate_pool_exact":pool_ok,"expected":sorted(expected),
             "actual_pool":sorted(pool),"expected_pool":sorted(gold(case["gold"]["candidates"])),
             "clarify_gold":case["gold"]["clarify"],"arms":{}}
        for arm,result in arms.items():
            actual=sig(result["selected_candidates"])
            status=result["selection_status"]
            usage=result["selection_current_usage"]
            calls=result["selection_generation_calls"]
            if result.get("selection_model_identity") not in (None,identity):
                raise RuntimeError("model identity changed")
            assert not result["execution_authorized"]
            assert all(not t["execution_authorized"] and
                       set(t["candidate_ids"]).issubset(result["selected_candidate_ids"])
                       for t in result["advisory_plan"]["tasks"])
            correct=pool_ok and actual==expected and (status=="CLARIFICATION_REQUIRED"
                    if case["gold"]["clarify"] else status in ("SELECTED_LOCALLY","SELECTED_BY_MODEL"))
            row["arms"][arm]={"status":status,"correct":bool(correct),"selected":sorted(actual),
                "tp":len(actual&expected),"fp":len(actual-expected),"fn":len(expected-actual),
                "calls":calls,"usage":usage,"reason":result.get("residual_decision",{}).get("reason"),
                "error":result.get("selection_error"),"receipt":result.get("selection_receipt"),
                "tasks":result["advisory_plan"]["tasks"]}
        rows.append(row)
        print(case["id"],json.dumps({a:{"correct":v["correct"],"calls":v["calls"],
              "status":v["status"],"usage":v["usage"],"reason":v["reason"]}
              for a,v in row["arms"].items()},ensure_ascii=False),flush=True)
    summary={}
    for arm in ("local","r411","r413"):
        values=[(row,row["arms"][arm]) for row in rows if arm in row["arms"]]
        if not values:continue
        known=lambda v: all(type(v["usage"].get(k)) is int for k in ("input_tokens","output_tokens"))
        summary[arm]={"exact_cases":sum(v["correct"] for _,v in values),"cohort_cases":len(rows),
            "scored_cases":len(values),"correct_clarifications":sum(v["correct"] and row["clarify_gold"] for row,v in values),
            "clarification_cases":sum(row["clarify_gold"] for row in rows),
            "tp":sum(v["tp"] for _,v in values),"fp":sum(v["fp"] for _,v in values),"fn":sum(v["fn"] for _,v in values),
            "calls":sum(v["calls"] for _,v in values),
            "known_input_tokens":sum(v["usage"].get("input_tokens") or 0 for _,v in values),
            "known_output_tokens":sum(v["usage"].get("output_tokens") or 0 for _,v in values),
            "unknown_usage_calls":sum(v["calls"] for _,v in values if not known(v))}
    report={"schema":"AAS-P1C-R413-PAIRED/1","cohort_sha256":hashlib.sha256(raw).hexdigest(),
            "scope":"NEW_AUTHORED_SYNTHETIC_COHORT_NOT_INDEPENDENT_HOLDOUT","identity":identity,
            "candidate_pool_exact_cases":sum(row["candidate_pool_exact"] for row in rows),
            "cohort_cases":len(rows),"summary":summary,"rows":rows}
    path=Path(output_path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("R413_SUMMARY",json.dumps({"candidate_pool_exact_cases":report["candidate_pool_exact_cases"],"cohort_cases":len(rows),"summary":summary}),flush=True)
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--cases",default="tests/p1c_r413_new_cases.json")
    p.add_argument("--output",required=True)
    p.add_argument("--preflight-only",action="store_true")
    args=p.parse_args()
    report=run(args.cases,args.output,args.preflight_only)
    if args.preflight_only and report["candidate_pool_exact_cases"]!=report["cohort_cases"]:
        raise SystemExit("candidate pool mismatch; do not spend model tokens")
