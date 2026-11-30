"""R4.15 competition-preserving review and numerical evidence planning.

Goal relevance is not physical evidence. Optional R4.14-B focus is recorded
without eliminating competitors or changing priors. A separate reviewed
offline replay request binds the exact source/candidates and data bytes to
the existing portfolio solvers and pinned DOR/ISGN. No experiment is executed.
"""
from scripts.server import diagnostic_hypothesis_evidence as evidence
from scripts.server import diagnostic_hypothesis_expansion as hypotheses
from scripts.server import diagnostic_adaptive_selector as adaptive
from scripts.server import diagnostic_mechanism_planner as planner
from scripts.server import diagnostic_model_portfolio as portfolio
from scripts.server import diagnostic_active_discovery as discovery

PLAN_SCHEMA = "AAS-COMPETITION-PLAN-REQUEST/1"
PLAN_RESULT = "AAS-COMPETITION-PLAN/1"
RUN_SCHEMA = "AAS-COMPETITION-EVIDENCE-REQUEST/1"
RUN_RESULT = "AAS-COMPETITION-EVIDENCE-RESULT/1"
FAMILIES = {"lagged_response","saturation"}
REPLAY_FIELDS = {"source","truth_quarantine","driver","response","training_sequences",
                 "validation_sequences","max_delay_samples","experiments","remaining_budget"}
ZERO = {"input_tokens":0,"output_tokens":0,"cached_input_tokens":0,"latency_ms":0}


def _fields(obj, expected):
    if not isinstance(obj,dict) or set(obj)!=set(expected):
        raise ValueError("竞争机理规划请求字段不符合合同")


def _payload(request):
    return {k:request[k] for k in ("document","authorized","metadata")}


def _numerical_supported(options, source):
    if len(options)!=2 or {c["family"] for c in options}!=FAMILIES:
        return False
    if not 1<=len(source)<=24:
        return False
    for c in options:
        expected=hypotheses.CONTRACTS[c["family"]]
        contract=c["simulator_contract"]
        if any(contract.get(k)!=v for k,v in expected.items()):
            return False
        if (contract.get("requires_operator_model_review") is not True
            or contract.get("requires_simulation_bank") is not True
            or contract.get("ready_for_isgn") is not False):
            return False
        if c["family"]=="lagged_response" and c["scope"]!="lagged":
            return False
        if c["family"]=="saturation" and c["scope"] not in ("conditional","all","unknown"):
            return False
    return True


def plan(request):
    _fields(request,{"schema","document","authorized","metadata","model_focus"})
    if request["schema"]!=PLAN_SCHEMA or type(request["model_focus"]) is not bool:
        raise ValueError("竞争机理规划策略无效")
    payload=_payload(request)
    local=evidence.select_grounded_candidates(payload)
    goal=request["metadata"]["goal"]
    intent=adaptive._intent(goal)
    reason,options=adaptive.shortlist(local,goal,request["metadata"]["observations"])
    if intent["negative_or_missing_intent"] or intent["remaining_segment_boundary"]:
        reason="INTENT_REVIEW_REQUIRED"
        options=[]
    if reason!="SAME_PAIR_ADMITTED":
        options=[]
    numerical=_numerical_supported(options,local["source_evidence"])
    review=hypotheses.compile_advisory_plan(options)
    binding={"schema":PLAN_RESULT,"document_sha256":local["document_sha256"],
             "source_receipt_sha256":local.get("receipt_sha256"),
             "source_evidence_sha256":planner.digest(local["source_evidence"]),
             "scope_sha256":local.get("scope_sha256"),"goal_sha256":planner.digest(goal),
             "candidate_pool_sha256":planner.digest(local["candidates"]),
             "competitors_sha256":planner.digest(options),
             "review_plan_sha256":review["plan_sha256"],
             "numerical_adapter_available":numerical}
    focus={"status":"NOT_REQUESTED","candidate_ids":[],"generation_calls":0,
           "usage":dict(ZERO),"selection_receipt_sha256":None}
    if request["model_focus"] and options:
        suggestion=adaptive.select(payload,prompt_variant="r413")
        allowed={c["id"] for c in options}
        if (planner.digest(suggestion["candidates"])!=binding["candidate_pool_sha256"]
            or suggestion.get("receipt_sha256")!=binding["source_receipt_sha256"]
            or not set(suggestion["selected_candidate_ids"]).issubset(allowed)):
            raise ValueError("目标侧重点与已核对竞争候选不一致")
        focus={"status":suggestion["selection_status"],
               "candidate_ids":suggestion["selected_candidate_ids"],
               "generation_calls":suggestion["selection_generation_calls"],
               "usage":suggestion["selection_current_usage"],
               "selection_receipt_sha256":suggestion["selection_receipt_sha256"],
               "model_identity":suggestion["selection_model_identity"]}
    status=("NEEDS_CLARIFICATION" if not options else
            "REVIEW_REQUIRED" if numerical else "REVIEW_REQUIRED_NO_JOINT_SOLVER")
    return {"schema":PLAN_RESULT,"status":status,"reason":reason,"binding":binding,
            "binding_sha256":planner.digest(binding),"intent":intent,
            "competition_candidates":options,"competition_candidate_ids":[c["id"] for c in options],
            "source_evidence":local["source_evidence"],"source_questions":local["questions"],
            "source_rejections":local["rejections"],"review_plan":review,"focus":focus,
            "focus_is_priority_not_evidence":True,"focus_prunes_competitors":False,
            "focus_changes_prior_weights":False,"requires_operator_review":True,
            "numerical_adapter_available":numerical,"hypothesis_space_coverage_complete":False,
            "generation_calls":focus["generation_calls"],
            "input_tokens":focus["usage"]["input_tokens"],"output_tokens":focus["usage"]["output_tokens"],
            "numerical_provider_calls":0,"execution_authorized":False,
            "semantic_truth_verified":False,"physical_truth_verified":False}


def _project_span(span):
    # The older solver contract accepts only id/text. Projection is lossless
    # for solver text and is separately bound to the original full spans.
    return {"id":span["id"],"text":span["text"]}


def _portfolio_request(review,replay):
    _fields(replay,REPLAY_FIELDS)
    candidates=review["competition_candidates"]
    if (not review["numerical_adapter_available"] or len(candidates)!=2
        or any(c[k]!=replay[k] for c in candidates for k in ("driver","response"))):
        raise ValueError("离线回放必须匹配已审核的两个竞争机理及参量单位")
    if replay["source"]!="OPERATOR_DECLARED_SIMULATION_REPLAY" or replay["truth_quarantine"]!=discovery.Q:
        raise ValueError("仅允许已声明离线仿真回放；禁止隐藏真值")
    if any(replay["truth_quarantine"].get(k) is not False for k in discovery.Q):
        raise ValueError("真值隔离声明无效")
    if not isinstance(replay["experiments"],list):
        raise ValueError("仿真实验列表无效")
    for row in replay["experiments"]:
        if not isinstance(row,dict):
            raise ValueError("仿真实验字段无效")
        expected_mode="OFFLINE_REPLAY" if "observed_output" in row else "SIMULATION"
        if row.get("execution_mode")!=expected_mode or row.get("safety_eligible") is not True:
            raise ValueError("仅接受已声明安全的校准回放与前瞻离线仿真实验")
    projected=[{**c,"evidence":[_project_span(s) for s in c["evidence"]],
                "contradictions":[_project_span(s) for s in c["contradictions"]]}
               for c in candidates]
    request={k:v for k,v in replay.items() if k not in ("driver","response")}
    return {**request,"schema":portfolio.SCHEMA,"authorized":True,
            "source_evidence":[_project_span(s) for s in review["source_evidence"]],
            "hypotheses":projected}


def run(root,request):
    """Separate offline numerical request; never configure or call an LLM."""
    _fields(request,{"schema","document","authorized","metadata","reviewed_binding_sha256",
                     "reviewed_replay_sha256","operator_review_confirmed","replay"})
    if request["schema"]!=RUN_SCHEMA or request["operator_review_confirmed"] is not True:
        raise ValueError("请明确审核竞争机理、适用范围、离线回放及实验预算")
    if len(discovery.encode(request))>discovery.MAX_BYTES:
        raise ValueError("竞争机理离线请求超过 2 MB")
    review=plan({**_payload(request),"schema":PLAN_SCHEMA,"model_focus":False})
    if review["status"]!="REVIEW_REQUIRED" or review["binding_sha256"]!=request["reviewed_binding_sha256"]:
        raise ValueError("原文、目标或竞争机理规划已改变；请重新审核")
    replay=request["replay"]
    replay_sha=planner.digest(replay)
    if replay_sha!=request["reviewed_replay_sha256"]:
        raise ValueError("离线回放已改变；请重新审核数据和预算")
    numerical_request=_portfolio_request(review,replay)
    active,receipt=portfolio.build_active_request(numerical_request)
    projected_sha=planner.digest(numerical_request["source_evidence"])
    if (receipt.get("request_sha256")!=planner.digest(numerical_request)
        or receipt.get("source_evidence_sha256")!=projected_sha):
        raise ValueError("数值求解回执与审核请求或原文证据不一致")
    bound={"schema":RUN_RESULT,"review_binding_sha256":review["binding_sha256"],
           "replay_sha256":replay_sha,"solver_request_sha256":receipt["request_sha256"],
           "source_document_sha256":review["binding"]["document_sha256"],
           "source_evidence_sha256":review["binding"]["source_evidence_sha256"],
           "solver_source_evidence_sha256":projected_sha,
           "competition_candidate_ids":review["competition_candidate_ids"],
           "candidate_to_family":{c["id"]:c["family"] for c in review["competition_candidates"]}}
    ready=all(receipt["adapter_statuses"].get(f,{}).get("status")=="READY" for f in FAMILIES)
    result={"schema":RUN_RESULT,"binding":bound,"binding_sha256":planner.digest(bound),
            "status":"BLOCKED_ADAPTER","portfolio_receipt":receipt,
            "competition_candidate_ids":review["competition_candidate_ids"],
            "review_plan_sha256":review["review_plan"]["plan_sha256"],
            "planning_mode":"PRIOR_PREDICTIVE_OFFLINE",
            "active_discovery":None,"recommendation":None,"provider_calls":0,
            "generation_calls":0,"input_tokens":0,"output_tokens":0,
            "requires_operator_review":True,"execution_authorized":False,
            "diagnosis_claim_allowed":False,"physical_truth_verified":False,
            "hypothesis_space_coverage_complete":False}
    if not ready:
        # Never rank a one-family bank as though it compared two competitors.
        return result
    calibration={x["experiment_id"] for x in replay["experiments"] if "observed_output" in x}
    active["observations"]=[]
    active["experiments"]=[x for x in active["experiments"] if x["experiment_id"] not in calibration]
    active["bank"]=[x for x in active["bank"] if x["experiment_id"] not in calibration]
    # Structure-level information gain includes delay-grid/affine submodels.
    # The same provider call also evaluates the actual family partition.
    families=receipt["merge_report"]["family_prior_mass"]
    partition={}
    for particle in active["particles"]:
        sid=particle["structure_id"]
        family=sid.split("__",1)[0]
        if family not in families:raise ValueError("数值粒子结构未绑定到审核机理类别")
        partition[sid]=family
    active["family_partition"]=partition
    discovery.validate_request(active)
    actual=discovery.run_offline(root,active)
    recommended=actual["advisory"]["next_experiment"]
    if actual["observations_used"]!=0 or actual["execution_authorized"] is not False:
        raise ValueError("前瞻规划回执不符合离线合同")
    score=None
    if recommended:
        allowed={x["experiment_id"] for x in active["experiments"]}
        if (recommended["experiment_id"] not in allowed or recommended["execution_allowed"] is not False
            or recommended["execution_mode"]!="SIMULATION" or recommended["safety_eligible"] is not True
            or recommended["cost"]>active["remaining_budget"]+1e-9):
            raise ValueError("DOR 建议超出审核实验集合或预算")
        score=next((x for x in actual["ranked_experiments"]
                    if x["experiment_id"]==recommended["experiment_id"]),None)
        if not score or score["utility_per_cost"]<=1e-9:
            raise ValueError("DOR 建议缺少正信息价值")
    result.update(status="ADVISORY_EXPERIMENT_REVIEW" if recommended else "NO_POSITIVE_DESIGN",
                  active_discovery=actual,recommendation=recommended,provider_calls=1,
                  prospective_experiment_ids=[x["experiment_id"] for x in active["experiments"]],
                  calibration_replays_excluded=len(calibration),ranking_score=score,
                  family_analysis=actual["family_analysis"],
                  ranked_request_sha256=actual["request_sha256"],
                  ranked_result_sha256=planner.digest(actual))
    return result
