"""R4.21 research-only factoring of residual-stage reasoning.

The two arms share the R4.20 semantic prompt, evidence, decoder, local
routing and compiler. Change only the grouping of residual stage requests.
At most three calls, no retries, same aggregate output cap (48 tokens)
and same aggregate serialized-input byte cap. Input token costs are measured,
not assumed equal. No partial review plan or physical execution.
"""
from scripts.server import diagnostic_contrastive_stage_planner as c
from scripts.server import diagnostic_mechanism_planner as planner
from scripts.server import diagnostic_residual_selector as prior

VERSION="AAS-P1C-R421-FACTORING/1"
MAX_OUTPUT=48
MAX_INPUT_BYTES=10000
MAX_CALLS=3


def prepare(payload):
    source=c.h.evidence.analyze(payload)
    reason,mode,groups,segments=c.decompose(payload,source)
    selected={};residual=[]
    for stage in segments:
        action=c.b._local(stage)
        if action is None:residual.append(stage)
        else:selected[stage["group"]["id"]]=action
    return source,reason,mode,groups,segments,selected,residual


def _requests(residual,strategy):
    if strategy not in ("batch","split"):raise ValueError("unknown factoring strategy")
    if not residual:return []
    partitions=[residual] if strategy=="batch" else [[s] for s in residual]
    if len(partitions)>MAX_CALLS:raise ValueError("too many residual stages")
    caps=[MAX_OUTPUT//len(partitions)]*len(partitions)
    caps[-1]+=MAX_OUTPUT-sum(caps)
    requests=[]
    for stages,cap in zip(partitions,caps):
        messages,schema,mapping=c._prompt(stages,"semantic")
        requests.append({"stages":stages,"messages":messages,"schema":schema,"mapping":mapping,
                         "cap":cap,"bytes":len(planner.compact({"messages":messages,"schema":schema}).encode("utf-8")),
                         "sha256":planner.digest({"messages":messages,"schema":schema})})
    return requests


def _aggregate(rows):
    totals={}
    for key in ("input_tokens","output_tokens","cached_input_tokens","latency_ms"):
        values=[r["usage"].get(key) for r in rows]
        totals[key]=sum(values) if all(type(v) is int and v>=0 for v in values) else None
    return totals


def plan(payload,*,strategy="batch"):
    source,reason,mode,groups,segments,selected,residual=prepare(payload)
    local_actions=dict(selected)
    model_actions={};compiled=[];calls=[];identity=model=error=None
    requests=_requests(residual,strategy)
    context_bytes=sum(r["bytes"] for r in requests)
    if reason=="ADMITTED":
        if not requests:reason="LOCAL_STAGE_ACTIONS"
        elif context_bytes>MAX_INPUT_BYTES:reason="AGGREGATE_PROMPT_BUDGET"
        else:
            try:
                cfg=planner.config()
                if not cfg["configured"] or cfg["provider"]!="ollama":
                    reason="LOCAL_MODEL_UNAVAILABLE"
                elif not planner._IN_FLIGHT.acquire(blocking=False):
                    reason="MODEL_BUSY"
                else:
                    try:
                        identity=planner._model_identity(cfg);model=cfg["model"]
                        for req in requests:
                            if planner._model_identity(cfg)!=identity:
                                raise RuntimeError("model identity changed before call")
                            row={"stage_ids":[s["group"]["id"] for s in req["stages"]],
                                 "prompt_sha256":req["sha256"],"input_bytes":req["bytes"],"max_output_tokens":req["cap"],
                                 "usage":dict(prior.UNKNOWN_USAGE),"raw_choice":None,"validated_actions":{},"error":None}
                            calls.append(row)
                            try:
                                raw,usage,actual_model=planner.generate(cfg,req["messages"],req["schema"],req["cap"])
                                row["usage"]=usage;row["raw_choice"]=raw
                                if planner._model_identity(cfg)!=identity or actual_model!=model:
                                    raise RuntimeError("model identity changed during call")
                                # Retain known usage even when a valid JSON response
                                # fails the semantic/allowlist contract.
                                if type(usage.get("output_tokens")) is int and usage["output_tokens"]>req["cap"]:
                                    raise ValueError("output budget exceeded")
                                decoded=c._decode(raw,req["stages"],req["mapping"])
                                row["validated_actions"]=decoded
                                model_actions.update(decoded)
                            except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,OverflowError) as exc:
                                row["error"]=type(exc).__name__
                                # Independent stages are not retries. Continue
                                # only if the configured model identity is intact.
                                if planner._model_identity(cfg)!=identity:
                                    raise RuntimeError("model identity changed")
                        selected.update(model_actions)
                        reason="RESIDUAL_PROPOSAL" if all(r["error"] is None for r in calls) else "MODEL_RESULT_REJECTED"
                    finally:planner._IN_FLIGHT.release()
            except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,OverflowError) as exc:
                reason="MODEL_RESULT_REJECTED";error=type(exc).__name__
        if (len(selected)==len(segments) and "NONE" not in selected.values()
            and reason in ("RESIDUAL_PROPOSAL","LOCAL_STAGE_ACTIONS")):
            compiled=[(s["group"],"COMPARE" if selected[s["group"]["id"]]=="COMPARE" else "FOCUS",
                       [] if selected[s["group"]["id"]]=="COMPARE" else [selected[s["group"]["id"]]]) for s in segments]
            if mode=="PARALLEL":compiled.sort(key=lambda x:x[0]["id"])
    review=c.h._compile(compiled,mode)
    usage=_aggregate(calls)
    decision={"version":VERSION,"strategy":strategy,"reason":reason,"requested_mode":mode,
              "stage_spans":[{"group_id":s["group"]["id"],"start":s["start"],"end":s["end"],"text":s["goal"]} for s in segments],
              "local_actions":local_actions,"model_actions":model_actions,"actions":selected,
              "residual_stage_ids":[s["group"]["id"] for s in residual],
              "call_receipts":calls,"planned_call_count":len(requests),"input_bytes":context_bytes,
              "aggregate_output_cap":MAX_OUTPUT,"aggregate_input_byte_cap":MAX_INPUT_BYTES,
              "model_identity":identity,"model":model,"error":error}
    receipt={"schema":VERSION,"source_receipt_sha256":source.get("receipt_sha256"),
             "candidate_pool_sha256":planner.digest(source["candidates"]),"groups_sha256":planner.digest(groups),
             "goal_sha256":planner.digest(payload["metadata"]["goal"]),"decision_sha256":planner.digest(decision),
             "review_plan_sha256":review["plan_sha256"]}
    return {"schema":VERSION,"status":"REVIEW_REQUIRED" if compiled else "CLARIFICATION_REQUIRED",
            "groups":groups,"source_evidence":source["source_evidence"],"source_questions":source["questions"],
            "source_rejections":source["rejections"],"decision":decision,"review_plan":review,
            "receipt":receipt,"receipt_sha256":planner.digest(receipt),"generation_calls":len(calls),
            "usage":usage,"model_identity":identity,"requires_operator_review":True,"focus_prunes_competitors":False,
            "semantic_truth_verified":False,"physical_truth_verified":False,"execution_authorized":False}
