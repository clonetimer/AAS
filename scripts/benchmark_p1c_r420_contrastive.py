"""R4.20 paired semantic code/contrastive ablation, old + new cohorts.

Keep source extraction and all gold. Report old and new separately. R4.19-B
unchanged control, matched R4.20 opaque and semantic code arms. New authored
cohort not independent domain review.
"""
import argparse
import hashlib
import json
from pathlib import Path
from scripts.server import diagnostic_stage_residual_planner as b
from scripts.server import diagnostic_contrastive_stage_planner as c
from scripts.benchmark_p1c_r419b_stage import sig,stage_sig

COHORTS=[("development","tests/p1c_r419_multistage_cases.json","AAS-P1C-R419-HTN-AUTHORED/1"),
         ("new_three_stage","tests/p1c_r420_three_stage_cases.json","AAS-P1C-R420-THREE-STAGE-AUTHORED/1")]

def _summary(rows):
    result={}
    for arm in ("r419b","opaque","semantic"):
        scored=[(r["gold"],r["arms"][arm]) for r in rows if arm in r["arms"]]
        if not scored:continue
        result[arm]={"scored":len(scored),"exact":sum(v["exact"] for _,v in scored),
          "seq_exact":sum(v["exact"] and g["mode"]=="SEQUENTIAL" for g,v in scored),
          "parallel_exact":sum(v["exact"] and g["mode"]=="PARALLEL" for g,v in scored),
          "clarify_exact":sum(v["exact"] and g["mode"]=="CLARIFY" for g,v in scored),
          "correct_stages":sum(v["correct_stages"] for _,v in scored),
          "wrong_stages":sum(v["wrong_stages"] for _,v in scored),
          "missing_stages":sum(v["missing_stages"] for _,v in scored),
          "admitted_abstentions":sum(g["mode"]!="CLARIFY" and v["mode"]=="CLARIFY" for g,v in scored),
          "residual_cases":sum(v["calls"]>0 for _,v in scored),
          "residual_exact":sum(v["calls"]>0 and v["exact"] for _,v in scored),
          "calls":sum(v["calls"] for _,v in scored),
          "input_tokens_known":sum(v["usage"].get("input_tokens") or 0 for _,v in scored),
          "output_tokens_known":sum(v["usage"].get("output_tokens") or 0 for _,v in scored),
          "unknown_usage_calls":sum(v["calls"] for _,v in scored if v["usage"].get("input_tokens") is None or v["usage"].get("output_tokens") is None)}
    return result

def run(output,preflight=False):
    identity=None
    if not preflight:
        cfg=c.planner.config()
        if not cfg["configured"] or cfg["provider"]!="ollama":raise RuntimeError("local model required")
        identity=c.planner._model_identity(cfg)
    cohorts={}
    for name,path,protocol in COHORTS:
        raw=Path(path).read_bytes();corpus=json.loads(raw)
        if corpus["protocol"]!=protocol:raise ValueError("wrong cohort")
        rows=[]
        for idx,case in enumerate(corpus["cases"]):
            p={k:case[k] for k in ("metadata","document")};p["authorized"]=True
            source=c.h.evidence.analyze(p);gold=case["gold"]
            pool={sig(x) for x in source["candidates"]}
            expected={(x["driver"],x["response"],x["family"]) for x in gold["candidates"]}
            pool_ok=pool==expected and len(source["candidates"])==len(expected)
            reason,mode,_,_=c.decompose(p,source)
            old_reason,old_mode,_,_=b.decompose(p,source)
            admission_ok=mode==gold["mode"] and (reason=="ADMITTED")==bool(gold["stages"])
            row={"id":case["id"],"gold":gold,"pool_exact":pool_ok,"admission_exact":admission_ok,
                 "admission_reason":reason,"r419b_admission_reason":old_reason,"r419b_mode":old_mode,"arms":{}}
            if not preflight and pool_ok:
                # Rotate arm order to reduce systematic warm-cache advantage.
                order=["r419b","opaque","semantic"];order=order[idx%3:]+order[:idx%3]
                for arm in order:
                    out=b.plan(p) if arm=="r419b" else c.plan(p,variant=arm)
                    if out["model_identity"] not in (None,identity):raise RuntimeError("model identity changed")
                    plan=out["review_plan"]
                    assert not out["execution_authorized"] and not out["focus_prunes_competitors"]
                    assert all(not t["execution_authorized"] for t in plan["tasks"])
                    actual=[stage_sig(s,out["groups"]) for s in plan["phases"]]
                    wanted=[(s["response"],s["action"],s["family"]) for s in gold["stages"]]
                    exact=plan["mode"]==gold["mode"] and (actual==wanted if gold["mode"]=="SEQUENTIAL" else set(actual)==set(wanted))
                    row["arms"][arm]={"exact":exact,"mode":plan["mode"],"stages":actual,
                       "correct_stages":len(set(actual)&set(wanted)),"wrong_stages":len(set(actual)-set(wanted)),
                       "missing_stages":len(set(wanted)-set(actual)),"calls":out["generation_calls"],
                       "usage":out["usage"],"decision":out["decision"],"receipt":out["receipt"],"plan":plan}
            rows.append(row)
            print(name,case["id"],pool_ok,admission_ok,json.dumps({k:{a:v[a] for a in ("exact","mode","stages","calls","usage")} for k,v in row["arms"].items()}),flush=True)
        cohorts[name]={"cases":len(rows),"cohort_sha256":hashlib.sha256(raw).hexdigest(),
            "pool_exact":sum(r["pool_exact"] for r in rows),"admission_exact":sum(r["admission_exact"] for r in rows),
            "summary":_summary(rows),"rows":rows}
    report={"schema":"AAS-P1C-R420-CONTRASTIVE-EVAL/1","scope":"AUTHORED_SYNTHETIC_NOT_INDEPENDENT_REVIEW",
            "model_identity":identity,"cohorts":cohorts}
    p=Path(output);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print("R420_CONTRAST",json.dumps({k:{n:v for n,v in r.items() if n!="rows"} for k,r in cohorts.items()}),flush=True)
    if preflight and any(r["pool_exact"]!=r["cases"] for r in cohorts.values()):raise SystemExit("candidate extraction mismatch")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);p.add_argument("--preflight-only",action="store_true")
    a=p.parse_args();run(a.output,a.preflight_only)
