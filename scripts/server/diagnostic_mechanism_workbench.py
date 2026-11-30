"""P1-C product pilot: source -> explicit operator review -> advisory plan.

No telemetry input, no persistent project, no automatic model or solver call.
The optional local model only proposes a research direction. An explicit
operator choice of one directed pair and focus/compare action is required.
Source and scope are recomputed on every review; all same-pair candidates
remain visible. Hashes bind bytes/content, not identity or physical truth.
"""
from scripts.server import diagnostic_hypothesis_evidence as extraction
from scripts.server import diagnostic_hypothesis_expansion as hypotheses
from scripts.server import diagnostic_mechanism_planner as planner
from scripts.server import diagnostic_competition_planner as competition
from scripts.server import diagnostic_investigation_intent as intent

REQUEST="AAS-MECHANISM-WORKBENCH-REQUEST/1"
DRAFT="AAS-MECHANISM-WORKBENCH-DRAFT/1"
REVIEW="AAS-MECHANISM-WORKBENCH-REVIEW/1"
SUGGESTION="AAS-MECHANISM-WORKBENCH-SUGGESTION/1"
BASE={"schema","document","metadata","authorized"}
REVIEW_FIELDS={"reviewed_input_sha256","reviewed_source_sha256"}
ZERO={"input_tokens":0,"output_tokens":0,"cached_input_tokens":0,"latency_ms":0}


def _payload(request,extra=()):
    if not isinstance(request,dict) or set(request)!=BASE|set(extra) or request["schema"]!=REQUEST or request["authorized"] is not True:
        raise ValueError("请确认资料处理授权，并提供完整机理规划输入")
    return {k:request[k] for k in ("document","metadata","authorized")}


def _group(source):
    groups={}
    for c in source["candidates"]:
        key=(c["driver"]["id"],c["response"]["id"])
        if key not in groups:
            groups[key]={"id":"G"+str(len(groups)+1),"driver":c["driver"],"response":c["response"],"candidates":[]}
        groups[key]["candidates"].append(c)
    return list(groups.values())


def _prepare(payload):
    source=extraction.analyze(payload)
    groups=_group(source)
    ready=bool(groups) and not source["questions"] and not source["rejections"] and all(
        c["support_status"]=="TEXT_SUPPORTED" and not c["contradictions"] for c in source["candidates"])
    # Unknown units are useful for extraction but not ready for reviewed
    # engineering planning. Do not invent units or label truth channels.
    units_ok=all(c["unit"].casefold() not in ("unknown","unverified","未知","未确认")
                 for c in payload["metadata"]["observations"])
    ready=ready and units_ok
    return source,groups,ready,units_ok


def analyze(request):
    payload=_payload(request)
    source,groups,ready,units_ok=_prepare(payload)
    return {"schema":DRAFT,"status":"READY_FOR_OPERATOR_REVIEW" if ready else "NEEDS_CLARIFICATION",
            "input_sha256":planner.digest(payload),"source_receipt_sha256":source.get("receipt_sha256"),
            "source":source,"groups":groups,"units_confirmed":units_ok,
            "generation_calls":0,"usage":dict(ZERO),"execution_authorized":False,
            "physical_truth_verified":False}


def _recheck(payload,request):
    source,groups,ready,units_ok=_prepare(payload)
    if (not ready or not source.get("receipt_sha256")
        or request["reviewed_input_sha256"]!=planner.digest(payload)
        or request["reviewed_source_sha256"]!=source["receipt_sha256"]):
        raise ValueError("原文、参量或审核依据已变化，或证据不足；请重新提取和审核")
    return source,groups


def suggest(request):
    payload=_payload(request,REVIEW_FIELDS)
    source,groups=_recheck(payload,request)
    # Existing R4.18 stage-intent proposal; no cloud and no auto-application.
    # Restrict the pilot to a single explicitly grounded pair.
    if len(groups)!=1 or not 2<=len(groups[0]["candidates"])<=3:
        raise ValueError("本机模型建议仅适用于一个明确参量对的竞争机理；请人工审核")
    result=intent.plan(payload)
    expected=[c["id"] for c in groups[0]["candidates"]]
    if result["competition_candidate_ids"] not in ([],expected):
        raise ValueError("模型建议未绑定到已审核候选")
    return {"schema":SUGGESTION,"input_sha256":planner.digest(payload),
            "source_receipt_sha256":source["receipt_sha256"],"suggestion":result,
            "automatically_applied":False,"execution_authorized":False,
            "physical_truth_verified":False}


def review(request):
    payload=_payload(request,REVIEW_FIELDS|{"group_id","action","focus_candidate_id","operator_review_confirmed"})
    source,groups=_recheck(payload,request)
    if request["operator_review_confirmed"] is not True:
        raise ValueError("请人工确认原文、参量、单位、适用范围与研究目标")
    group=next((g for g in groups if g["id"]==request["group_id"]),None)
    if group is None:raise ValueError("请选择已提取的输入响应参量对")
    candidates=group["candidates"]
    ids=[c["id"] for c in candidates]
    action=request["action"];focus=request["focus_candidate_id"]
    if action=="FOCUS":
        if type(focus) is not str or focus not in ids:raise ValueError("请选择当前参量对内的重点研究机理")
    elif action=="COMPARE":
        if len(ids)<2 or len({c["family"] for c in candidates})!=len(ids) or focus is not None:
            raise ValueError("比较需要两个以上不同机理，且不预先选择唯一机理")
    else:raise ValueError("请选择重点研究或竞争机理比较")
    review_plan=hypotheses.compile_advisory_plan(candidates)
    contrast=intent._contrast_rows(candidates) if action=="COMPARE" else []
    scope=planner.normalize({**payload["metadata"],"mechanism":"evidence-first local extraction"})
    del scope["mechanism"]
    # Handoff only if the existing automatic competition contract independently
    # admits the same complete pair. Never synthesize a numerical receipt
    # or reinterpret the user's manual focus as a physical diagnosis.
    handoff=None
    if len(candidates)>=2:
        cp=competition.plan({**payload,"schema":competition.PLAN_SCHEMA,"model_focus":False})
        if cp["competition_candidate_ids"]==ids and cp["status"] in ("REVIEW_REQUIRED","REVIEW_REQUIRED_NO_JOINT_SOLVER"):
            handoff={"source_result":source,"competition_result":cp,
                     "document":payload["document"],"goal":payload["metadata"]["goal"],"scope_metadata":scope}
    binding={"schema":REVIEW,"input_sha256":planner.digest(payload),
             "source_receipt_sha256":source["receipt_sha256"],"group_id":group["id"],
             "candidate_ids":ids,"action":action,"focus_candidate_id":focus,
             "review_plan_sha256":review_plan["plan_sha256"],"contrast_sha256":planner.digest(contrast),
             "scope_sha256":planner.digest(scope),
             "competition_handoff_sha256":planner.digest(handoff) if handoff else None}
    return {"schema":REVIEW,"status":"OPERATOR_REVIEW_DECLARED","binding":binding,
            "binding_sha256":planner.digest(binding),"document":payload["document"],"metadata":scope,
            "group":group,"other_groups":[g for g in groups if g["id"]!=group["id"]],
            "source":source,"review_plan":review_plan,"contrast_requirements":contrast,
            "competition_handoff":handoff,"operator_review_declared":True,
            "all_same_pair_candidates_retained":True,"focus_prunes_competitors":False,
            "complete_goal_coverage_verified":False,"hypothesis_space_coverage_complete":False,
            "generation_calls":0,"usage":dict(ZERO),"execution_authorized":False,
            "semantic_truth_verified":False,"physical_truth_verified":False,
            "production_qualified":False}
