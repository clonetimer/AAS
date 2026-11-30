"""Joint, evidence-bound model portfolio for lagged and static saturation mechanisms.

The adapters fit on the same scenario split, then their simulation banks are
merged and passed through one pinned ISGN/DOR Active Discovery computation.
The portfolio is a planning aid, not physical mechanism certification.
"""
from __future__ import annotations
import hashlib
import json
import math
import random
from statistics import median
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_lagged_solver as lagged
from scripts.server import diagnostic_saturation_solver as saturation

SCHEMA="AAS-MECHANISM-PORTFOLIO-REQUEST/1"
RESULT_SCHEMA="AAS-MECHANISM-PORTFOLIO-RESULT/1"
MAX_BYTES=2_000_000
PARTICLES_PER_STRUCTURE=4
BOOTSTRAP_REPLICATES=2000
MIN_PRACTICAL_GAIN=.05

def _encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def _sha(value):
    return hashlib.sha256(_encode(value)).hexdigest()

def _keys(value,required,optional=()):
    if not isinstance(value,dict) or set(value)-set(required)-set(optional) or not set(required).issubset(value):
        raise ValueError("联合机理规划字段不符合合同")

def _quantile(values,q):
    ordered=sorted(values)
    if not ordered:raise ValueError("联合机理规划统计样本为空")
    pos=(len(ordered)-1)*q;lo=int(math.floor(pos));hi=int(math.ceil(pos))
    if lo==hi:return float(ordered[lo])
    return float(ordered[lo]+(ordered[hi]-ordered[lo])*(pos-lo))

def _bootstrap_interval(values,seed,alpha=.05):
    if not values:raise ValueError("跨模型配对验证样本为空")
    rng=random.Random(seed);samples=[]
    for _ in range(BOOTSTRAP_REPLICATES):
        draw=[values[rng.randrange(len(values))] for _ in values]
        samples.append(sum(draw)/len(draw))
    return [_quantile(samples,alpha/2),_quantile(samples,1-alpha/2)]

def _validate_top(req):
    _keys(req,("schema","authorized","source","truth_quarantine","source_evidence","hypotheses",
               "training_sequences","validation_sequences","max_delay_samples","experiments","remaining_budget"))
    if req["schema"]!=SCHEMA or req["authorized"] is not True or req["source"]!="OPERATOR_DECLARED_SIMULATION_REPLAY":
        raise ValueError("联合机理规划只接受已授权的离线仿真回放")
    _keys(req["truth_quarantine"],("truth_channels_allowed","held_out_truth_loaded","true_structure_loaded"))
    if any(req["truth_quarantine"][k] is not False for k in req["truth_quarantine"]):
        raise ValueError("联合机理规划禁止读取故障标签、最终留出或隐藏真值")
    if not isinstance(req["hypotheses"],list) or len(req["hypotheses"])!=2:
        raise ValueError("联合规划必须同时提供一个滞后候选和一个静态饱和候选")
    by_family={}
    for h in req["hypotheses"]:
        if not isinstance(h,dict):raise ValueError("机理候选必须为结构化对象")
        family=h.get("family")
        if family not in ("lagged_response","saturation") or family in by_family:
            raise ValueError("联合规划只接受唯一的 lagged_response 与 saturation 候选")
        by_family[family]=h
    if set(by_family)!={"lagged_response","saturation"}:
        raise ValueError("联合规划必须同时包含滞后与饱和候选")
    lag_h=by_family["lagged_response"];sat_h=by_family["saturation"]
    for side in ("driver","response"):
        if not isinstance(lag_h.get(side),dict) or not isinstance(sat_h.get(side),dict):
            raise ValueError("两个候选必须声明相同输入和响应通道")
        if any(lag_h[side].get(k)!=sat_h[side].get(k) for k in ("id","name","unit")):
            raise ValueError("两个候选必须使用完全相同的输入/响应通道及单位，才能公平比较")
    if len(_encode(req))>MAX_BYTES:
        raise ValueError("联合机理规划请求超过 2 MB")
    return by_family

def _subrequests(req,by_family):
    # Each adapter receives the same source clauses, samples, experiment profiles,
    # and split identities. Only fields outside its own strict schema are removed.
    lag_train=[{k:v for k,v in row.items() if k!="sweep_direction"} for row in req["training_sequences"]]
    lag_validation=[{k:v for k,v in row.items() if k!="sweep_direction"} for row in req["validation_sequences"]]
    lag_experiments=[{k:v for k,v in row.items() if k!="sweep_direction"} for row in req["experiments"]]
    common={"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":dict(req["truth_quarantine"]),
        "source_evidence":req["source_evidence"],
        "remaining_budget":req["remaining_budget"]}
    lag_req={**common,"schema":lagged.SCHEMA,"hypothesis":by_family["lagged_response"],
        "training_sequences":lag_train,"validation_sequences":lag_validation,
        "max_delay_samples":req["max_delay_samples"],"experiments":lag_experiments}
    sat_req={**common,"schema":saturation.SCHEMA,"hypothesis":by_family["saturation"],
        "training_sequences":req["training_sequences"],"validation_sequences":req["validation_sequences"],
        "experiments":req["experiments"]}
    return lag_req,sat_req

def _select_representative_particles(active,family):
    grouped={}
    for particle in active["particles"]:
        grouped.setdefault(particle["structure_id"],[]).append(particle)
    selected=[]
    for structure,rows in sorted(grouped.items()):
        if len(rows)<2:raise ValueError("每个候选结构至少需要两个参数粒子")
        keys=sorted(rows[0]["parameters"])
        if any(sorted(row["parameters"])!=keys for row in rows):
            raise ValueError("同一候选结构的粒子参数维度不一致")
        ordered=sorted(rows,key=lambda x:tuple(x["parameters"][k] for k in keys))
        target=min(PARTICLES_PER_STRUCTURE,len(ordered))
        spans={k:max(x["parameters"][k] for x in ordered)-min(x["parameters"][k] for x in ordered) for k in keys}
        spans={k:(v if v>1e-12 else 1.0) for k,v in spans.items()}
        def distance(left,right):
            return math.sqrt(sum(((left["parameters"][k]-right["parameters"][k])/spans[k])**2 for k in keys))
        representatives=[ordered[0]]
        while len(representatives)<target:
            remaining=[x for x in ordered if x not in representatives]
            remaining.sort(key=lambda x:(-min(distance(x,chosen) for chosen in representatives),
                tuple(x["parameters"][k] for k in keys)))
            representatives.append(remaining[0])
        for row in representatives:
            selected.append({"old_particle_id":row["particle_id"],
                "particle_id":family+"__"+row["particle_id"],
                "structure_id":family+"__"+structure,
                "parameters":dict(row["parameters"])})
    return selected

def _merge_active(adapter_results,failed_families,remaining_budget):
    if not adapter_results:raise ValueError("没有任何候选机理通过求解器合同，不能执行联合规划")
    first=adapter_results[0][1]
    experiments=first["experiments"];observations=first["observations"]
    covariance_floor=first["covariance_floor"]
    merged_particles=[];merged_bank=[];structure_to_family={}
    family_structures={}
    for family,active in adapter_results:
        if active["experiments"]!=experiments or active["observations"]!=observations:
            raise ValueError("两个求解器生成的实验或校准观测不一致，拒绝联合推断")
        if active["remaining_budget"]!=remaining_budget or active["covariance_floor"]!=covariance_floor:
            raise ValueError("两个求解器的预算或观测协方差定义不一致")
        selected=_select_representative_particles(active,family)
        old_to_new={row["old_particle_id"]:row["particle_id"] for row in selected}
        for row in selected:
            merged_particles.append({"particle_id":row["particle_id"],
                "structure_id":row["structure_id"],"parameters":row["parameters"]})
            family_structures.setdefault(family,set()).add(row["structure_id"])
            structure_to_family[row["structure_id"]]=family
        for row in active["bank"]:
            if row["particle_id"] in old_to_new:
                merged_bank.append({"particle_id":old_to_new[row["particle_id"]],
                    "experiment_id":row["experiment_id"],"repeats":row["repeats"],
                    "samples":row["samples"]})
    family_mass=1.0/len(adapter_results)
    priors={}
    for family,structures in family_structures.items():
        per_structure=family_mass/len(structures)
        for structure in structures:priors[structure]=per_structure
    unresolved=set()
    for _,active in adapter_results:
        unresolved.update(active["unresolved_candidate_structures"])
    unresolved.add("combined_lagged_saturation")
    for family in failed_families:
        unresolved.add("unavailable_"+family)
    active={
        "schema":discovery.SCHEMA,"authorized":True,
        "source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":dict(discovery.Q),
        "particles":merged_particles,"experiments":experiments,
        "bank":merged_bank,"observations":observations,
        "remaining_budget":remaining_budget,"covariance_floor":covariance_floor,
        "hypothesis_space_coverage_complete":False,
        "unresolved_candidate_structures":sorted(unresolved),
        "structure_prior_weights":priors
    }
    discovery.validate_request(active)
    selected_counts={}
    for row in merged_particles:selected_counts[row["structure_id"]]=selected_counts.get(row["structure_id"],0)+1
    return active,{"family_structure_counts":{k:len(v) for k,v in family_structures.items()},
        "selected_particles_per_structure":selected_counts,
        "structure_prior_weights":priors,"family_prior_mass":{k:family_mass for k,_ in adapter_results},
        "particle_count_before_compression":sum(len(a["particles"]) for _,a in adapter_results),
        "particle_count_after_compression":len(merged_particles),
        "particle_compression_ratio":round(1-len(merged_particles)/max(1,sum(len(a["particles"]) for _,a in adapter_results)),4),
        "experiment_count":len(experiments),"calibration_observation_count":len(observations),
        "unresolved_candidate_structures":sorted(unresolved)}

def _cross_family_validation(adapter_receipts,adapter_statuses):
    models={};families={};candidate_eligibility={};scenario_sets={}
    lag_receipt=adapter_receipts.get("lagged_response")
    if lag_receipt:
        report=lag_receipt["validation_report"]
        for row in report["comparisons"]:
            delay=row["delay_samples"];model="lagged_response__delay_"+str(delay)
            per={x["scenario_id"]:x["rmse"] for x in row["per_episode_rmse"]}
            models[model]=per;families[model]="lagged_response"
            scenario_sets[model]=set(per)
            if delay>0:
                candidate_eligibility[model]=(not report["distribution_shift"]["drift_suspected"]
                    and row.get("statistical_status",row["status"])=="SUPPORTED_PREDICTIVE_GAIN")
    sat_receipt=adapter_receipts.get("saturation")
    if sat_receipt:
        report=sat_receipt["validation_report"]
        for model,rows in report["per_model_per_episode_rmse"].items():
            name="saturation__"+model
            per={x["scenario_id"]:x["rmse"] for x in rows}
            models[name]=per;families[name]="saturation";scenario_sets[name]=set(per)
            if model=="saturated_candidate":
                candidate_eligibility[name]=(report["selection_status"]=="SUPPORTED_SATURATION_PREDICTIVE_GAIN"
                    and report["validation_coverage"]["passed"]
                    and not report["directional_consistency"]["directional_dependence_suspected"])
    if not models:raise ValueError("联合验证没有可比较的模型")
    scenario_ids=sorted(next(iter(scenario_sets.values())))
    if not scenario_ids or any(scenario_sets[m]!=set(scenario_ids) for m in models):
        raise ValueError("不同机理模型的验证场景 ID 不一致，拒绝跨模型排名")
    candidates=[]
    for model,eligible in sorted(candidate_eligibility.items()):
        values=[models[model][sid] for sid in scenario_ids]
        candidates.append({"model":model,"family":families[model],
            "median_validation_rmse":median(values),
            "mean_validation_rmse":sum(values)/len(values),
            "within_family_gate_passed":eligible,
            "status":"PASSES_WITHIN_FAMILY_GATE" if eligible else "WITHIN_FAMILY_GATE_NOT_MET",
            "per_episode_rmse":[{"scenario_id":sid,"rmse":models[model][sid]} for sid in scenario_ids]})
    eligible_models=sorted(model for model,eligible in candidate_eligibility.items() if eligible)
    pair_count=len(eligible_models)*(len(eligible_models)-1)//2
    ordered_test_count=2*pair_count
    family_alpha=.05/max(1,ordered_test_count)
    pairwise=[];wins={model:0 for model in eligible_models}
    for i,left in enumerate(eligible_models):
        for right in eligible_models[i+1:]:
            left_gain=[(models[right][sid]-models[left][sid])/max(models[right][sid],1e-9) for sid in scenario_ids]
            right_gain=[(models[left][sid]-models[right][sid])/max(models[left][sid],1e-9) for sid in scenario_ids]
            seed=20261130+sum(ord(c) for c in left+"|"+right)
            left_ci=_bootstrap_interval(left_gain,seed,family_alpha)
            right_ci=_bootstrap_interval(right_gain,seed+1,family_alpha)
            left_wins=left_ci[0]>MIN_PRACTICAL_GAIN
            right_wins=right_ci[0]>MIN_PRACTICAL_GAIN
            if left_wins and right_wins:
                raise ValueError("配对比较同时支持两个相反方向的模型优势，数值合同异常")
            if left_wins:wins[left]+=1
            if right_wins:wins[right]+=1
            pairwise.append({"model_a":left,"model_b":right,
                "mean_relative_gain_a_vs_b":sum(left_gain)/len(left_gain),
                "a_vs_b_familywise_interval":left_ci,"a_beats_b":left_wins,
                "mean_relative_gain_b_vs_a":sum(right_gain)/len(right_gain),
                "b_vs_a_familywise_interval":right_ci,"b_beats_a":right_wins,
                "scenario_count":len(scenario_ids)})
    selected=None
    if not eligible_models:
        selection_status="NO_CANDIDATE_PASSES_WITHIN_FAMILY_GATES"
    elif len(eligible_models)==1:
        selection_status="ONLY_ONE_CANDIDATE_PASSES_WITHIN_FAMILY_GATES_NOT_CROSS_FAMILY_IDENTIFIED"
    else:
        dominant=[model for model in eligible_models if wins[model]==len(eligible_models)-1]
        if len(dominant)==1:
            selected=dominant[0];selection_status="CROSS_FAMILY_WINNER_SEPARATED"
        else:
            selection_status="MULTIPLE_CANDIDATES_NOT_DISCRIMINATED"
    for row in candidates:
        if row["within_family_gate_passed"]:
            row["pairwise_wins"]=wins[row["model"]]
            row["pairwise_rivals"]=max(0,len(eligible_models)-1)
            row["status"]="CROSS_FAMILY_WINNER" if row["model"]==selected else (
                "PASSES_WITHIN_FAMILY_ONLY" if len(eligible_models)==1 else "NOT_SEPARATED_FROM_ALL_RIVALS")
        else:
            row["pairwise_wins"]=0;row["pairwise_rivals"]=max(0,len(eligible_models)-1)
    return {"protocol":"PAIRED_SCENARIO_CROSS_FAMILY_MODEL_COMPARISON/2",
        "scenario_ids":scenario_ids,"validation_scenarios":len(scenario_ids),
        "same_scenarios_for_all_models":True,"scenario_independence_verified":False,
        "validation_used_for_fitting":False,"validation_used_as_isgn_observation":False,
        "within_family_baseline_policy":"Each adapter applies its own pre-registered baseline and acceptance gate before cross-family comparison.",
        "cross_family_policy":"Direct paired per-scenario RMSE comparison among candidates that pass their own family gates; no validation-selected oracle baseline.",
        "minimum_practical_relative_gain":MIN_PRACTICAL_GAIN,
        "bootstrap_replicates":BOOTSTRAP_REPLICATES,
        "pairwise_comparison_count":pair_count,
        "ordered_pairwise_test_count":ordered_test_count,
        "familywise_alpha":.05,
        "per_pair_alpha":family_alpha,
        "multiple_comparison_method":"BONFERRONI_OVER_ORDERED_ELIGIBLE_MODEL_PAIRS",
        "eligible_candidate_models":eligible_models,
        "candidate_gate_results":candidates,
        "pairwise_comparisons":pairwise,
        "pairwise_win_counts":wins,
        "selected_model":selected,"selection_status":selection_status,
        "cross_family_identified":selected is not None,
        "adapter_statuses":adapter_statuses,"physical_mechanism_certified":False}


def build_active_request(req):
    by_family=_validate_top(req)
    lag_req,sat_req=_subrequests(req,by_family)
    adapter_statuses={};adapter_results=[];adapter_receipts={}
    for family,adapter,subrequest in (
        ("lagged_response",lagged,lag_req),("saturation",saturation,sat_req)):
        try:
            active,receipt=adapter.build_active_request(subrequest)
            adapter_results.append((family,active));adapter_receipts[family]=receipt
            adapter_statuses[family]={"status":"READY","model":receipt["model"],
                "particle_count":receipt["particle_count"],
                "validation_status":receipt["validation_report"]["selection_status"]}
        except ValueError as exc:
            adapter_statuses[family]={"status":"ABSTAINED","reason":str(exc)[:180]}
    if not adapter_results:
        raise ValueError("滞后和饱和两个求解器均未通过数据与模型合同，联合规划已拒绝")
    active,merge_report=_merge_active(adapter_results,
        [family for family in by_family if family not in adapter_receipts],req["remaining_budget"])
    cross_report=_cross_family_validation(adapter_receipts,adapter_statuses)
    receipt={"schema":"AAS-MECHANISM-PORTFOLIO-RECEIPT/1",
        "request_sha256":_sha(req),
        "hypothesis_ids":{family:by_family[family]["id"] for family in by_family},
        "source_evidence_sha256":_sha(req["source_evidence"]),
        "training_sequences":len(req["training_sequences"]),
        "validation_sequences":len(req["validation_sequences"]),
        "scenario_ids_disjoint":True,
        "adapter_statuses":adapter_statuses,
        "adapter_receipts":adapter_receipts,
        "merge_report":merge_report,
        "cross_family_validation":cross_report,
        "hypothesis_space_coverage_complete":False,
        "execution_authorized":False,"physical_truth_verified":False,
        "diagnosis_claim_allowed":False,
        "planning_scope_note":"DOR ranks experiments only over structures represented in this bounded particle bank; unresolved candidate structures are not simulated. No positive next experiment means no positive information gain was found within this modeled set, not that no globally useful experiment exists.",
        "llm_generation_calls":0,"llm_input_tokens":0,"llm_output_tokens":0}
    return active,receipt

def run_solver(root,req):
    active,receipt=build_active_request(req)
    result=discovery.run_offline(root,active)
    return {"schema":RESULT_SCHEMA,"portfolio_receipt":receipt,
        "active_discovery":result,"planning_scope_note":receipt["planning_scope_note"],
        "generation_calls":0,"input_tokens":0,"output_tokens":0,
        "execution_authorized":False,"diagnosis_claim_allowed":False,
        "physical_truth_verified":False}
