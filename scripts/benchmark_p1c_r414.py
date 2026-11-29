"""R4.14 paired call-policy ablation, local model only, no retries.

Report development and newly authored stress cohorts separately. Force every
structurally admitted same-pair case with the SAME prompt/schema as adaptive;
do not bypass source/observable gates or expose control as product behavior.
"""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
from scripts.server import diagnostic_hypothesis_evidence as e
from scripts.server import diagnostic_residual_selector as r413
from scripts.server import diagnostic_adaptive_selector as r414
from scripts.benchmark_p1c_r413 import sig, gold

COHORTS=[
    ("development","tests/p1c_r413_new_cases.json","AAS-P1C-R413-AUTHORED-NEW-COHORT/1"),
    ("new_stress","tests/p1c_r414_stress_cases.json","AAS-P1C-R414-AUTHORED-STRESS/1"),
]

def _score(result,expected,clarify,pool_ok,identity):
    actual=sig(result["selected_candidates"])
    status=result["selection_status"]
    usage=result["selection_current_usage"]
    calls=result["selection_generation_calls"]
    if result.get("selection_model_identity") not in (None,identity):
        raise RuntimeError("model identity changed")
    assert not result["execution_authorized"]
    assert all(not t["execution_authorized"] and set(t["candidate_ids"]).issubset(result["selected_candidate_ids"])
               for t in result["advisory_plan"]["tasks"])
    correct=pool_ok and actual==expected and (status=="CLARIFICATION_REQUIRED" if clarify else
             status in ("SELECTED_LOCALLY","SELECTED_BY_MODEL"))
    return {"correct":bool(correct),"status":status,"selected":sorted(actual),
            "tp":len(actual&expected),"fp":len(actual-expected),"fn":len(expected-actual),
            "calls":calls,"usage":usage,"decision":result.get("adaptive_decision",result.get("residual_decision")),
            "receipt":result.get("selection_receipt"),"tasks":result["advisory_plan"]["tasks"]}

def _summary(rows):
    summary={}
    for arm in ("local","r413","adaptive","forced"):
        values=[(row,row["arms"][arm]) for row in rows if arm in row["arms"]]
        if not values:continue
        known=lambda v: all(type(v["usage"].get(k)) is int for k in ("input_tokens","output_tokens"))
        actual=[v for _,v in values if v["calls"]]
        latencies=[v["usage"]["latency_ms"] for v in actual if type(v["usage"].get("latency_ms")) is int]
        summary[arm]={"exact":sum(v["correct"] for _,v in values),"cases":len(rows),"scored":len(values),
            "clarify_correct":sum(v["correct"] and row["clarify_gold"] for row,v in values),
            "clarify_cases":sum(row["clarify_gold"] for row in rows),
            "tp":sum(v["tp"] for _,v in values),"fp":sum(v["fp"] for _,v in values),"fn":sum(v["fn"] for _,v in values),
            "calls":sum(v["calls"] for _,v in values),"input_tokens_known":sum(v["usage"].get("input_tokens") or 0 for _,v in values),
            "output_tokens_known":sum(v["usage"].get("output_tokens") or 0 for _,v in values),
            "unknown_usage_calls":sum(v["calls"] for _,v in values if not known(v)),
            "median_model_latency_ms":median(latencies) if latencies else None}
    return summary

def run(output,preflight=False,prompt_variant="r414"):
    identity=None
    if not preflight:
        cfg=e.planner.config()
        if not cfg["configured"] or cfg["provider"]!="ollama":raise RuntimeError("local Ollama required")
        identity=e.planner._model_identity(cfg)
    reports={}
    for name,path,protocol in COHORTS:
        raw=Path(path).read_bytes();cohort=json.loads(raw)
        if cohort["protocol"]!=protocol:raise ValueError("wrong corpus")
        rows=[]
        for case in cohort["cases"]:
            payload={k:case[k] for k in ("metadata","document")};payload["authorized"]=True
            expected=gold(case["gold"]["selected"]); pool=sig(e.analyze(payload)["candidates"])
            pool_ok=pool==gold(case["gold"]["candidates"])
            local=e.select_grounded_candidates(payload)
            admission,options=r414.shortlist(local,payload["metadata"]["goal"],payload["metadata"]["observations"])
            arms={"local":local}
            if not preflight and pool_ok:
                arms["r413"]=r413.select(payload)
                # Alternate order to avoid a systematic warm-cache ordering bias.
                order=(("adaptive",False),("forced",True)) if len(rows)%2==0 else (("forced",True),("adaptive",False))
                for arm,forced in order:arms[arm]=r414.select(payload,force_control=forced,prompt_variant=prompt_variant)
                a=arms["adaptive"]["adaptive_decision"];f=arms["forced"]["adaptive_decision"]
                if a["calls"] and f["calls"] and a["prompt_sha256"]!=f["prompt_sha256"]:
                    raise RuntimeError("unpaired prompt/schema")
            row={"id":case["id"],"group":case["group"],"kind":case["kind"],"pool_exact":pool_ok,
                 "expected":sorted(expected),"pool":sorted(pool),"expected_pool":sorted(gold(case["gold"]["candidates"])),
                 "clarify_gold":case["gold"]["clarify"],"same_pair_admission":admission,
                 "arms":{k:_score(v,expected,case["gold"]["clarify"],pool_ok,identity) for k,v in arms.items()}}
            rows.append(row)
            print(name,case["id"],admission,json.dumps({k:{"correct":v["correct"],"status":v["status"],
                    "calls":v["calls"],"usage":v["usage"],"reason":(v["decision"] or {}).get("reason")} for k,v in row["arms"].items()}),flush=True)
        reports[name]={"sha256":hashlib.sha256(raw).hexdigest(),"cases":len(rows),
            "pool_exact":sum(r["pool_exact"] for r in rows),"same_pair_admitted":sum(r["same_pair_admission"]=="SAME_PAIR_ADMITTED" for r in rows),
            "summary":_summary(rows),"rows":rows}
    report={"schema":"AAS-P1C-R414-PAIRED/1","scope":"AUTHORED_SYNTHETIC_NOT_INDEPENDENT_EXPERT_HOLDOUT",
            "identity":identity,"prompt_variant":prompt_variant,"cohorts":reports}
    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("R414_SUMMARY",json.dumps({k:{n:v for n,v in r.items() if n!="rows"} for k,r in reports.items()}),flush=True)
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",required=True)
    p.add_argument("--preflight-only",action="store_true")
    p.add_argument("--prompt-variant",choices=["r414","r413"],default="r414")
    args=p.parse_args();report=run(args.output,args.preflight_only,args.prompt_variant)
    if args.preflight_only and any(r["pool_exact"]!=r["cases"] or r["same_pair_admitted"]!=r["cases"] for r in report["cohorts"].values()):
        raise SystemExit("preflight extraction/admission mismatch; do not spend model tokens")
