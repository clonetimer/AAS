"""R4.19 paired multi-goal intent/order benchmark, authored synthetic cases."""
import argparse
import hashlib
import json
from pathlib import Path
from scripts.server import diagnostic_hierarchical_planner as h
from scripts.server import diagnostic_stage_residual_planner as b

def sig(c):return (c["driver"]["name"],c["response"]["name"],c["family"])
def stage_sig(p,groups):
    family=None
    if p["action"]=="FOCUS":
        family=next(c["family"] for g in groups for c in g["candidates"] if c["id"]==p["focus_candidate_ids"][0])
    return (p["response"]["name"],p["action"],family)

def run(output,preflight=False):
    raw=Path("tests/p1c_r419_multistage_cases.json").read_bytes()
    corpus=json.loads(raw)
    if corpus["protocol"]!="AAS-P1C-R419-HTN-AUTHORED/1":raise ValueError("wrong corpus")
    identity=None
    if not preflight:
        cfg=h.planner.config()
        if not cfg["configured"] or cfg["provider"]!="ollama":raise RuntimeError("local model required")
        identity=h.planner._model_identity(cfg)
    rows=[]
    for idx,case in enumerate(corpus["cases"]):
        p={k:case[k] for k in ("metadata","document")};p["authorized"]=True
        source=h.evidence.analyze(p)
        pool={sig(c) for c in source["candidates"]}
        gold=case["gold"];expected={(x["driver"],x["response"],x["family"]) for x in gold["candidates"]}
        pool_ok=pool==expected and len(source["candidates"])==len(expected)
        reason,mode,groups,segments=b.decompose(p,source)
        admission_ok=(mode==gold["mode"] and (reason=="ADMITTED")==bool(gold["stages"]))
        row={"id":case["id"],"gold":gold,"pool_exact":pool_ok,"admission_exact":admission_ok,"admission_reason":reason,"arms":{}}
        if not preflight and pool_ok:
            order=("adaptive","forced") if idx%2==0 else ("forced","adaptive")
            for arm in order:
                result=b.plan(p,force_control=arm=="forced");plan=result["review_plan"]
                if result["model_identity"] not in (None,identity):raise RuntimeError("model identity changed")
                assert not result["execution_authorized"] and not result["focus_prunes_competitors"]
                assert all(not t["execution_authorized"] for t in plan["tasks"])
                actual=[stage_sig(s,result["groups"]) for s in plan["phases"]]
                wanted=[(s["response"],s["action"],s["family"]) for s in gold["stages"]]
                exact=plan["mode"]==gold["mode"] and (actual==wanted if gold["mode"]=="SEQUENTIAL" else set(actual)==set(wanted))
                row["arms"][arm]={"exact":exact,"mode":plan["mode"],"stages":actual,
                    "correct_stage_count":len(set(actual)&set(wanted)),
                    "wrong_stage_count":len(set(actual)-set(wanted)),
                    "all_requested_pairs_covered":{x[0] for x in actual}=={x[0] for x in wanted},
                    "calls":result["generation_calls"],"usage":result["usage"],"decision":result["decision"],
                    "receipt":result["receipt"],"plan":plan}
        rows.append(row)
        print(case["id"],pool_ok,admission_ok,json.dumps({k:{a:v[a] for a in ("exact","mode","stages","calls","usage")} for k,v in row["arms"].items()}),flush=True)
    summary={}
    for arm in ("adaptive","forced"):
        scored=[(r["gold"],r["arms"][arm]) for r in rows if arm in r["arms"]]
        if not scored:continue
        summary[arm]={"cases":len(scored),"exact":sum(v["exact"] for _,v in scored),
            "sequential_correct":sum(v["exact"] and g["mode"]=="SEQUENTIAL" for g,v in scored),
            "sequential_cases":sum(g["mode"]=="SEQUENTIAL" for g,_ in scored),
            "parallel_correct":sum(v["exact"] and g["mode"]=="PARALLEL" for g,v in scored),
            "parallel_cases":sum(g["mode"]=="PARALLEL" for g,_ in scored),
            "clarify_correct":sum(v["exact"] and g["mode"]=="CLARIFY" for g,v in scored),
            "clarify_cases":sum(g["mode"]=="CLARIFY" for g,_ in scored),
            "correct_stages":sum(v["correct_stage_count"] for _,v in scored),
            "wrong_stages":sum(v["wrong_stage_count"] for _,v in scored),
            "calls":sum(v["calls"] for _,v in scored),
            "input_tokens_known":sum(v["usage"].get("input_tokens") or 0 for _,v in scored),
            "output_tokens_known":sum(v["usage"].get("output_tokens") or 0 for _,v in scored),
            "unknown_usage_calls":sum(v["calls"] for _,v in scored if v["usage"].get("input_tokens") is None or v["usage"].get("output_tokens") is None)}
    report={"schema":"AAS-P1C-R419B-STAGE-EVAL/1","scope":"POSTHOC_DEVELOPMENT_ABLATION_ON_EXPOSED_COHORT",
            "cohort_sha256":hashlib.sha256(raw).hexdigest(),"model_identity":identity,
            "cases":len(rows),"pool_exact":sum(r["pool_exact"] for r in rows),
            "admission_exact":sum(r["admission_exact"] for r in rows),"summary":summary,"rows":rows}
    p=Path(output);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print("R419B_STAGE",json.dumps({k:v for k,v in report.items() if k!="rows"}),flush=True)
    if report["pool_exact"]!=report["cases"]:raise SystemExit("candidate extraction mismatch")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);p.add_argument("--preflight-only",action="store_true")
    a=p.parse_args();run(a.output,a.preflight_only)
