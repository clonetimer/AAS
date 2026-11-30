"""R4.21 model-scale and request-factoring comparison on frozen cohorts.

Both arms share R4.20 prompt, schema per stage, local gating and decoder.
Run independently for each configured local model. Gold is never passed to
a planner/provider. Count unresolved/incorrect stages even if no DAG emitted.
"""
import argparse
import hashlib
import json
from pathlib import Path
from scripts.server import diagnostic_factored_stage_planner as f
from scripts.benchmark_p1c_r419b_stage import sig,stage_sig

COHORTS=[("development_three_stage","tests/p1c_r420_three_stage_cases.json","AAS-P1C-R420-THREE-STAGE-AUTHORED/1"),
         ("new_three_stage","tests/p1c_r421_factoring_cases.json","AAS-P1C-R421-FACTORING-AUTHORED/1")]
ARMS=("batch","split")
MODELS=("qwen2.5:1.5b","qwen2.5:3b")

def score(out,gold):
    plan=out["review_plan"]
    wanted=[(s["response"],s["action"],s["family"]) for s in gold["stages"]]
    actual=[stage_sig(s,out["groups"]) for s in plan["phases"]]
    exact=plan["mode"]==gold["mode"] and (actual==wanted if gold["mode"]=="SEQUENTIAL" else set(actual)==set(wanted))
    decision=out["decision"];expected={s[0]:s[1:] for s in wanted};residual=[]
    for g in out["groups"]:
        gid=g["id"]
        if gid not in decision["residual_stage_ids"]:continue
        choice=decision["model_actions"].get(gid)
        meaning=("COMPARE",None) if choice=="COMPARE" else next((("FOCUS",c["family"]) for c in g["candidates"] if c["id"]==choice),None)
        residual.append({"group_id":gid,"response":g["response"]["name"],"choice":choice,
                         "meaning":meaning,"correct":meaning is not None and meaning==expected.get(g["response"]["name"]),
                         "wrong":meaning is not None and meaning!=expected.get(g["response"]["name"])})
    assert not out["execution_authorized"] and not out["focus_prunes_competitors"]
    assert all(not t["execution_authorized"] for t in plan["tasks"])
    calls=decision["call_receipts"]
    assert len(calls)==out["generation_calls"]<=f.MAX_CALLS
    assert sum(r["max_output_tokens"] for r in calls)<=f.MAX_OUTPUT
    assert sum(r["input_bytes"] for r in calls)<=f.MAX_INPUT_BYTES
    known=lambda k:sum(r["usage"][k] for r in calls if type(r["usage"].get(k)) is int)
    unknown=sum(any(type(r["usage"].get(k)) is not int for k in ("input_tokens","output_tokens")) for r in calls)
    return {"exact":exact,"mode":plan["mode"],"actual":actual,"correct_stages":len(set(actual)&set(wanted)),
            "wrong_stages":len(set(actual)-set(wanted)),"missing_stages":len(set(wanted)-set(actual)),
            "residual":residual,"calls":len(calls),"known_input_tokens":known("input_tokens"),
            "known_output_tokens":known("output_tokens"),"known_latency_ms":known("latency_ms"),
            "unknown_usage_calls":unknown,"decision":decision,"plan":plan,"receipt":out["receipt"]}

def _summary(rows):
    result={}
    for arm in ARMS:
        scored=[(r["gold"],r["arms"][arm]) for r in rows if arm in r["arms"]]
        if not scored:continue
        values=[v for _,v in scored];stages=[s for v in values for s in v["residual"]]
        result[arm]={"scored":len(values),"exact":sum(v["exact"] for v in values),
          "seq_exact":sum(v["exact"] and g["mode"]=="SEQUENTIAL" for g,v in scored),
          "parallel_exact":sum(v["exact"] and g["mode"]=="PARALLEL" for g,v in scored),
          "clarify_exact":sum(v["exact"] and g["mode"]=="CLARIFY" for g,v in scored),
          "correct_stages":sum(v["correct_stages"] for v in values),"wrong_stages":sum(v["wrong_stages"] for v in values),
          "missing_stages":sum(v["missing_stages"] for v in values),
          "admitted_abstentions":sum(g["mode"]!="CLARIFY" and v["mode"]=="CLARIFY" for g,v in scored),
          "residual_cases":sum(bool(v["residual"]) for v in values),
          "residual_exact":sum(bool(v["residual"]) and v["exact"] for v in values),
          "residual_stages":len(stages),"residual_stages_correct":sum(s["correct"] for s in stages),
          "residual_stages_wrong":sum(s["wrong"] for s in stages),
          "residual_stages_unresolved":sum(not s["correct"] and not s["wrong"] for s in stages),
          "calls":sum(v["calls"] for v in values),"known_input_tokens":sum(v["known_input_tokens"] for v in values),
          "known_output_tokens":sum(v["known_output_tokens"] for v in values),
          "known_latency_ms":sum(v["known_latency_ms"] for v in values),
          "unknown_usage_calls":sum(v["unknown_usage_calls"] for v in values)}
    return result

def run(output,preflight=False):
    model=identity=None
    if not preflight:
        cfg=f.planner.config()
        if not cfg["configured"] or cfg["provider"]!="ollama" or cfg["model"] not in MODELS:
            raise RuntimeError("registered local model required")
        model=cfg["model"];identity=f.planner._model_identity(cfg)
        if model==MODELS[0] and identity!="65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b":
            raise RuntimeError("1.5B control model digest differs from R4.20")
    cohorts={}
    for name,path,protocol in COHORTS:
        raw=Path(path).read_bytes();corpus=json.loads(raw)
        if corpus["protocol"]!=protocol:raise ValueError("wrong corpus")
        rows=[]
        for idx,case in enumerate(corpus["cases"]):
            p={k:case[k] for k in ("metadata","document")};p["authorized"]=True
            source,reason,mode,groups,segments,local,residual=f.prepare(p);gold=case["gold"]
            pool={sig(x) for x in source["candidates"]}
            expected={(x["driver"],x["response"],x["family"]) for x in gold["candidates"]}
            pool_ok=pool==expected and len(source["candidates"])==len(expected)
            admission_ok=mode==gold["mode"] and (reason=="ADMITTED")==bool(gold["stages"])
            row={"id":case["id"],"gold":gold,"pool_exact":pool_ok,"admission_exact":admission_ok,
                 "admission_reason":reason,"residual_stage_ids":[s["group"]["id"] for s in residual],"arms":{}}
            if not preflight and pool_ok:
                order=ARMS if idx%2==0 else ARMS[::-1]
                for arm in order:
                    out=f.plan(p,strategy=arm)
                    if out["model_identity"] not in (None,identity):raise RuntimeError("model identity changed")
                    row["arms"][arm]=score(out,gold)
                # Same local plan and identical residual-stage set, independent
                # of whether the provider produced a valid answer.
                a,b=row["arms"]["batch"]["decision"],row["arms"]["split"]["decision"]
                assert a["local_actions"]==b["local_actions"] and a["residual_stage_ids"]==b["residual_stage_ids"]
            rows.append(row)
            print(name,case["id"],pool_ok,admission_ok,json.dumps({k:{a:v[a] for a in ("exact","mode","calls","known_input_tokens","known_output_tokens","residual")} for k,v in row["arms"].items()}),flush=True)
        cohorts[name]={"cases":len(rows),"cohort_sha256":hashlib.sha256(raw).hexdigest(),
            "pool_exact":sum(r["pool_exact"] for r in rows),"admission_exact":sum(r["admission_exact"] for r in rows),
            "summary":_summary(rows),"rows":rows}
    report={"schema":"AAS-P1C-R421-FACTORING-EVAL/1","scope":"AUTHORED_SYNTHETIC_NOT_INDEPENDENT_REVIEW",
            "model":model,"model_identity":identity,"aggregate_output_cap":f.MAX_OUTPUT,
            "aggregate_input_byte_cap":f.MAX_INPUT_BYTES,"max_calls":f.MAX_CALLS,"cohorts":cohorts}
    p=Path(output);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print("R421_FACTOR",json.dumps({"model":model,"model_identity":identity,"cohorts":{k:{n:v for n,v in r.items() if n!="rows"} for k,r in cohorts.items()}}),flush=True)
    if preflight and any(r["pool_exact"]!=r["cases"] for r in cohorts.values()):
        raise SystemExit("candidate extraction mismatch; preserve failure before LLM calls")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);p.add_argument("--preflight-only",action="store_true")
    a=p.parse_args();run(a.output,a.preflight_only)
