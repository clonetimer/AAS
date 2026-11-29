"""Evidence-bound static two-sided saturation solver adapter.

The adapter fits y = b + g * clip(u, lower_limit, upper_limit) from
operator-declared normal simulation sweeps. It is deliberately memoryless:
dynamic lag, hysteresis, one-sided saturation and context switching are not
silently absorbed into this model. Validation scenarios never enter fitting
or ISGN observations.
"""
from __future__ import annotations
import hashlib
import json
import math
import random
from statistics import median
from scripts.server import diagnostic_active_discovery as discovery

SCHEMA="AAS-SATURATION-SOLVER-REQUEST/1"
RESULT_SCHEMA="AAS-SATURATION-SOLVER-RESULT/1"
MODEL_ID="STATIC_TWO_SIDED_SATURATION_CLIP/1"
MAX_BYTES=2_000_000
MAX_TRAIN_SEQUENCES=24
MAX_VALIDATION_SEQUENCES=24
MIN_VALIDATION_SEQUENCES=8
MAX_SEQUENCE=512
MAX_EXPERIMENTS=8
BOOTSTRAP_PARTICLES=8
MIN_BOOTSTRAP_PARTICLES=4
SIMULATION_REPLICATES=12
FEATURE_DIM=8
MIN_PLATEAU_FRACTION=0.10
MIN_LINEAR_FRACTION=0.20
MIN_VALIDATION_REGION_FRACTION=0.05
MIN_PRACTICAL_GAIN=0.05
BOOTSTRAP_REPLICATES=2000

def _encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def _sha(value):
    return hashlib.sha256(_encode(value)).hexdigest()

def _id(value):
    if not isinstance(value,str) or not value or len(value)>64 or any(not(c.isalnum() or c in "_.-") for c in value):
        raise ValueError("饱和求解器编号无效")
    return value

def _number(value,name,low=-1e12,high=1e12):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(float(value)) or not low<=float(value)<=high:
        raise ValueError("饱和求解器数值字段无效："+name)
    return float(value)

def _array(value,name,minimum=1,maximum=MAX_SEQUENCE):
    if not isinstance(value,list) or not minimum<=len(value)<=maximum:
        raise ValueError("饱和求解器序列长度无效："+name)
    return [_number(x,name) for x in value]

def _keys(value,required,optional=()):
    if not isinstance(value,dict) or set(value)-set(required)-set(optional) or not set(required).issubset(value):
        raise ValueError("饱和求解器字段合同无效")

def _quantile(values,q):
    ordered=sorted(values)
    if not ordered:raise ValueError("饱和求解器输入样本为空")
    pos=(len(ordered)-1)*q;lo=int(math.floor(pos));hi=int(math.ceil(pos))
    if lo==hi:return float(ordered[lo])
    return float(ordered[lo]+(ordered[hi]-ordered[lo])*(pos-lo))

def _direction(values,declared):
    diffs=[values[i]-values[i-1] for i in range(1,len(values))]
    tol=max(1e-9,max(abs(x) for x in values)*1e-9)
    inc=all(x>=-tol for x in diffs) and any(x>tol for x in diffs)
    dec=all(x<=tol for x in diffs) and any(x<-tol for x in diffs)
    actual="INCREASING" if inc else ("DECREASING" if dec else None)
    if actual is None or declared!=actual:
        raise ValueError("当前静态饱和求解器要求单调升程或降程，且方向声明必须匹配")
    return actual

def _validate_sequences(rows,role,minimum,maximum,seen_ids,seen_scenarios):
    if not isinstance(rows,list) or not minimum<=len(rows)<=maximum:
        raise ValueError("饱和求解器"+role+"场景数量超出限制")
    directions={"INCREASING":0,"DECREASING":0}
    for row in rows:
        _keys(row,("sequence_id","scenario_id","role","sweep_direction","time_s","input","output"))
        sid=_id(row["sequence_id"]);scenario=_id(row["scenario_id"])
        if sid in seen_ids or scenario in seen_scenarios:
            raise ValueError("训练、验证和校准场景编号必须唯一且完全隔离")
        if row["role"]!=role:raise ValueError("饱和求解器序列角色不符合合同："+role)
        seen_ids.add(sid);seen_scenarios.add(scenario)
        t=_array(row["time_s"],"time_s",32,MAX_SEQUENCE)
        u=_array(row["input"],"input",32,MAX_SEQUENCE)
        y=_array(row["output"],"output",32,MAX_SEQUENCE)
        if not(len(t)==len(u)==len(y)):raise ValueError("时间、输入和响应序列长度必须一致")
        if any(t[i]<=t[i-1] for i in range(1,len(t))):raise ValueError("扫频时间必须严格递增")
        if max(u)-min(u)<1e-6:raise ValueError("扫频输入范围不足")
        direction=_direction(u,row["sweep_direction"])
        directions[direction]+=1
    if min(directions.values())<2:
        raise ValueError("训练与验证均需至少 2 组升程和 2 组降程，检查静态记忆性")
    return directions

def _validate(req):
    _keys(req,("schema","authorized","source","truth_quarantine","hypothesis","source_evidence",
               "training_sequences","validation_sequences","experiments","remaining_budget"))
    if req["schema"]!=SCHEMA or req["authorized"] is not True or req["source"]!="OPERATOR_DECLARED_SIMULATION_REPLAY":
        raise ValueError("只接受已授权的离线正常仿真扫频数据")
    _keys(req["truth_quarantine"],("truth_channels_allowed","held_out_truth_loaded","true_structure_loaded"))
    if any(req["truth_quarantine"][k] is not False for k in req["truth_quarantine"]):
        raise ValueError("饱和求解器禁止读取故障标签、最终留出或隐藏真值")
    h=req["hypothesis"]
    _keys(h,("id","family","driver","response","support_status","scope","evidence","contradictions","assumption_codes","signal_codes"),
          ("simulator_contract","proposal_is_evidence","execution_authorized"))
    _id(h["id"])
    if h["family"]!="saturation" or h["support_status"] not in ("TEXT_SUPPORTED","HYPOTHESIS_ONLY") or h["scope"] not in ("all","conditional","unknown"):
        raise ValueError("当前求解器只接受待审核的饱和响应机理候选")
    if not isinstance(h["assumption_codes"],list) or len(set(h["assumption_codes"]))!=len(h["assumption_codes"]) or "input_range" not in h["assumption_codes"] or any(x not in ("input_range","normal_only","unknown") for x in h["assumption_codes"]):
        raise ValueError("饱和候选必须以有效列表声明 input_range 假设")
    if not isinstance(h["signal_codes"],list) or len(set(h["signal_codes"]))!=len(h["signal_codes"]) or "saturation_plateau" not in h["signal_codes"] or any(x not in ("saturation_plateau","unknown") for x in h["signal_codes"]):
        raise ValueError("饱和候选必须以有效列表声明 saturation_plateau 信号")
    if h["contradictions"]!=[] or h.get("proposal_is_evidence",False) is not False or h.get("execution_authorized",False) is not False:
        raise ValueError("存在原文冲突的候选不能进入求解器，机理候选也不是证据或执行授权")
    if h.get("simulator_contract") is not None:
        contract=h["simulator_contract"]
        if not isinstance(contract,dict) or contract.get("adapter") not in ("NEW_SOLVER_ADAPTER_REQUIRED",MODEL_ID) or contract.get("ready_for_isgn") is not False:
            raise ValueError("候选求解器合同与当前饱和适配器不匹配")
        if contract.get("adapter")==MODEL_ID and contract.get("model_scope") not in (None,"two_sided_static_memoryless"):
            raise ValueError("饱和候选的模型范围与当前静态求解器不匹配")
    for side in ("driver","response"):
        row=h[side];_keys(row,("id","name","unit"));_id(row["id"])
        if not all(isinstance(row[k],str) and row[k].strip() for k in ("name","unit")):
            raise ValueError("饱和求解器输入与响应参量名称、单位必须明确")
    if h["driver"]["id"]==h["response"]["id"]:raise ValueError("饱和输入与响应参量不能相同")
    evidence=req["source_evidence"]
    if not isinstance(evidence,list) or not 1<=len(evidence)<=24:raise ValueError("饱和机理原文证据数量无效")
    source={}
    for row in evidence:
        _keys(row,("id","text"));sid=_id(row["id"])
        if sid in source or not isinstance(row["text"],str) or not row["text"].strip():raise ValueError("饱和机理证据编号重复或内容为空")
        source[sid]=row["text"]
    cited=h["evidence"]
    if not isinstance(cited,list) or not 1<=len(cited)<=4:raise ValueError("饱和机理必须引用原文证据")
    for row in cited:
        _keys(row,("id","text"))
        if row["id"] not in source or source[row["id"]]!=row["text"]:raise ValueError("饱和机理引用与原文不一致")
    seen_ids=set();seen_scenarios=set()
    train_dir=_validate_sequences(req["training_sequences"],"TRAIN_NORMAL_SIMULATION",6,MAX_TRAIN_SEQUENCES,seen_ids,seen_scenarios)
    val_dir=_validate_sequences(req["validation_sequences"],"VALIDATION_NORMAL_SIMULATION",MIN_VALIDATION_SEQUENCES,MAX_VALIDATION_SEQUENCES,seen_ids,seen_scenarios)
    experiments=req["experiments"]
    if not isinstance(experiments,list) or not 4<=len(experiments)<=MAX_EXPERIMENTS:
        raise ValueError("至少需要 2 组校准回放和 2 组候选仿真实验")
    exp_ids=set();calibration_scenarios=set();calibration_directions=set();simulation_directions=set()
    for e in experiments:
        _keys(e,("experiment_id","input_profile","initial_input","initial_output","sweep_direction","repeats","unit_cost","execution_mode","safety_eligible"),
              ("observed_output","observation_role","scenario_id"))
        eid=_id(e["experiment_id"])
        if eid in exp_ids:raise ValueError("候选实验编号重复")
        exp_ids.add(eid)
        u=_array(e["input_profile"],"input_profile",32,MAX_SEQUENCE)
        _number(e["initial_input"],"initial_input");_number(e["initial_output"],"initial_output")
        direction=_direction(u,e["sweep_direction"])
        if e["execution_mode"] not in ("ADVISORY_ONLY","OFFLINE_REPLAY","SIMULATION") or type(e["safety_eligible"]) is not bool:
            raise ValueError("禁止 LIVE 或未声明安全资格的实验")
        if isinstance(e["repeats"],bool) or not isinstance(e["repeats"],int) or not 1<=e["repeats"]<=8:
            raise ValueError("候选实验重复次数无效")
        _number(e["unit_cost"],"unit_cost",1e-6,1e6)
        if "observed_output" in e:
            y=_array(e["observed_output"],"observed_output",32,MAX_SEQUENCE)
            if len(y)!=len(u) or e.get("observation_role")!="SIMULATION_REPLAY_CALIBRATION":
                raise ValueError("已有观测只允许独立仿真校准回放")
            scenario=_id(e.get("scenario_id"))
            if scenario in seen_scenarios or scenario in calibration_scenarios:raise ValueError("训练、验证和校准场景必须完全隔离")
            calibration_scenarios.add(scenario);calibration_directions.add(direction)
        else:
            if "observation_role" in e or "scenario_id" in e:raise ValueError("无观测实验不得声明校准场景")
            simulation_directions.add(direction)
    if len(calibration_scenarios)<2 or calibration_directions!={"INCREASING","DECREASING"}:
        raise ValueError("需要至少两组不同方向的独立校准回放")
    if simulation_directions!={"INCREASING","DECREASING"}:
        raise ValueError("候选仿真实验必须同时包含升程和降程")
    _number(req["remaining_budget"],"remaining_budget",0,1e6)
    if len(_encode(req))>MAX_BYTES:raise ValueError("饱和求解器请求超过 2 MB")
    return train_dir,val_dir

def _flat(sequences):
    return ([x for row in sequences for x in row["input"]],
            [y for row in sequences for y in row["output"]])

def _ols(x,y):
    n=len(x)
    if n!=len(y) or n<12:raise ValueError("饱和模型有效样本不足")
    mx=sum(x)/n;my=sum(y)/n
    xx=sum((v-mx)*(v-mx) for v in x)
    if xx<1e-10:raise ValueError("输入激励不足，无法估计静态响应增益")
    gain=sum((x[i]-mx)*(y[i]-my) for i in range(n))/xx
    intercept=my-gain*mx
    if not math.isfinite(gain) or abs(gain)<1e-8:raise ValueError("输入输出关系不可辨识")
    return intercept,gain

def _score(y,pred,k):
    residuals=[y[i]-pred[i] for i in range(len(y))]
    rss=sum(x*x for x in residuals)
    n=len(y);rmse=math.sqrt(rss/n)
    bic=n*math.log(max(rss/n,1e-12))+k*math.log(n)
    return {"residuals":residuals,"rss":rss,"rmse":rmse,"bic":bic}

def _fit_affine(sequences):
    x,y=_flat(sequences);intercept,gain=_ols(x,y)
    pred=[intercept+gain*v for v in x]
    score=_score(y,pred,2)
    return {"intercept":intercept,"gain":gain,"lower_limit":-1e8,"upper_limit":1e8,
            "rmse":score["rmse"],"rss":score["rss"],"bic":score["bic"],"residuals":score["residuals"]}

def _coverage(x,lower,upper):
    n=len(x)
    low=sum(v<=lower for v in x)/n
    linear=sum(lower<v<upper for v in x)/n
    high=sum(v>=upper for v in x)/n
    return {"lower_plateau_fraction":low,"linear_region_fraction":linear,"upper_plateau_fraction":high}

def _fit_saturation(sequences):
    x,y=_flat(sequences)
    lower_candidates=sorted(set(_quantile(x,q) for q in (.10,.15,.20,.25,.30,.35,.40)))
    upper_candidates=sorted(set(_quantile(x,q) for q in (.60,.65,.70,.75,.80,.85,.90)))
    best=None
    for lower in lower_candidates:
        for upper in upper_candidates:
            if upper-lower<max(1e-6,(max(x)-min(x))*.15):continue
            coverage=_coverage(x,lower,upper)
            if coverage["lower_plateau_fraction"]<MIN_PLATEAU_FRACTION or coverage["upper_plateau_fraction"]<MIN_PLATEAU_FRACTION or coverage["linear_region_fraction"]<MIN_LINEAR_FRACTION:
                continue
            low_x=[x[i] for i in range(len(x)) if x[i]<=lower]
            low_y=[y[i] for i in range(len(x)) if x[i]<=lower]
            mid_x=[x[i] for i in range(len(x)) if lower<x[i]<upper]
            mid_y=[y[i] for i in range(len(x)) if lower<x[i]<upper]
            high_x=[x[i] for i in range(len(x)) if x[i]>=upper]
            high_y=[y[i] for i in range(len(x)) if x[i]>=upper]
            try:
                low_slope=abs(_ols(low_x,low_y)[1]);mid_slope=abs(_ols(mid_x,mid_y)[1]);high_slope=abs(_ols(high_x,high_y)[1])
            except ValueError:
                continue
            plateau_slope_ratio=max(low_slope,high_slope)/max(mid_slope,1e-9)
            if plateau_slope_ratio>0.35:
                continue
            z=[min(max(v,lower),upper) for v in x]
            intercept,gain=_ols(z,y)
            pred=[intercept+gain*v for v in z]
            score=_score(y,pred,4)
            candidate={"intercept":intercept,"gain":gain,"lower_limit":lower,"upper_limit":upper,
                "rmse":score["rmse"],"rss":score["rss"],"bic":score["bic"],
                "residuals":score["residuals"],"coverage":coverage,
                "plateau_slope_ratio":plateau_slope_ratio}
            if best is None or candidate["bic"]<best["bic"]:best=candidate
    if best is None:
        raise ValueError("训练扫频未同时证明两侧平坦平台与中间线性区；拒绝估计双侧饱和阈值")
    return best

def _predict(params,u,structure):
    if structure=="saturated_candidate":
        u=min(max(u,params["lower_limit"]),params["upper_limit"])
    return params["intercept"]+params["gain"]*u

def _region_coverage(sequences,lower,upper):
    rows=[]
    passed=True
    for row in sequences:
        c=_coverage(row["input"],lower,upper)
        ok=min(c["lower_plateau_fraction"],c["linear_region_fraction"],c["upper_plateau_fraction"])>=MIN_VALIDATION_REGION_FRACTION
        passed=passed and ok
        rows.append({"scenario_id":row["scenario_id"],**c,"coverage_pass":ok})
    return {"passed":passed,"minimum_region_fraction":MIN_VALIDATION_REGION_FRACTION,"episodes":rows}

def _directional_consistency(sequences,lower,upper,noise_sigma):
    all_u=[v for row in sequences for v in row["input"]]
    all_y=[v for row in sequences for v in row["output"]]
    lo=min(all_u);hi=max(all_u);span=max(hi-lo,1e-9)
    bins=8;groups={"INCREASING":[[] for _ in range(bins)],"DECREASING":[[] for _ in range(bins)]}
    for row in sequences:
        for u,y in zip(row["input"],row["output"]):
            index=min(bins-1,max(0,int((u-lo)/span*bins)))
            groups[row["sweep_direction"]][index].append(y)
    differences=[]
    for index in range(bins):
        inc=groups["INCREASING"][index];dec=groups["DECREASING"][index]
        if len(inc)>=2 and len(dec)>=2:
            differences.append(abs(sum(inc)/len(inc)-sum(dec)/len(dec)))
    output_span=max(all_y)-min(all_y)
    threshold=max(.05*max(output_span,1e-6),3*noise_sigma)
    difference=median(differences) if differences else 0.0
    return {"comparable_input_bins":len(differences),"median_directional_output_difference":difference,
        "threshold":threshold,"directional_dependence_suspected":len(differences)<4 or difference>threshold,
        "interpretation":"STATIC_MEMORYLESS_ASSUMPTION_CHECK_NOT_CAUSAL"}

def _validate_models(particles,validation,fit_records):
    grouped={}
    for particle in particles:grouped.setdefault(particle["structure_id"],[]).append(particle["parameters"])
    by_model={}
    for record in fit_records:
        structure=record["structure_id"];models=grouped[structure];rows=[]
        for sequence in validation:
            forecasts=[[_predict(p,u,structure) for u in sequence["input"]] for p in models]
            ensemble=[median([forecast[i] for forecast in forecasts]) for i in range(len(sequence["input"]))]
            errors=[ensemble[i]-sequence["output"][i] for i in range(len(ensemble))]
            rmse=math.sqrt(sum(x*x for x in errors)/len(errors))
            rows.append({"episode":len(rows)+1,"scenario_id":sequence["scenario_id"],"sweep_direction":sequence["sweep_direction"],"rmse":rmse})
        by_model[structure]=rows
    sat_record=next(x for x in fit_records if x["structure_id"]=="saturated_candidate")
    lower=sat_record["median_lower_limit"];upper=sat_record["median_upper_limit"]
    coverage=_region_coverage(validation,lower,upper)
    noise_sigma=sat_record["median_train_rmse"]
    directional=_directional_consistency(validation,lower,upper,noise_sigma)
    baseline={row["episode"]:row["rmse"] for row in by_model["affine_reference"]}
    gains=[]
    for row in by_model["saturated_candidate"]:
        gains.append((baseline[row["episode"]]-row["rmse"])/max(baseline[row["episode"]],1e-9))
    rng=random.Random(20261129);boot=[]
    for _ in range(BOOTSTRAP_REPLICATES):
        sample=[gains[rng.randrange(len(gains))] for _ in gains]
        boot.append(sum(sample)/len(sample))
    lower_ci=_quantile(boot,.025);upper_ci=_quantile(boot,.975)
    if not coverage["passed"]:
        status="VALIDATION_RANGE_INCOMPLETE"
    elif directional["directional_dependence_suspected"]:
        status="HYSTERESIS_OR_DIRECTION_DEPENDENCE_REVIEW_REQUIRED"
    elif lower_ci>MIN_PRACTICAL_GAIN:
        status="SUPPORTED_SATURATION_PREDICTIVE_GAIN"
    elif upper_ci<=MIN_PRACTICAL_GAIN:
        status="NO_PRACTICAL_SATURATION_GAIN"
    else:
        status="INCONCLUSIVE"
    selected="saturated_candidate" if status=="SUPPORTED_SATURATION_PREDICTIVE_GAIN" else ("affine_reference" if status=="NO_PRACTICAL_SATURATION_GAIN" else "NONE_REVIEW_REQUIRED")
    return {"protocol":"SCENARIO_DISJOINT_STATIC_SWEEP_VALIDATION/1",
        "validation_sequences":len(validation),"scenario_ids_disjoint":True,"scenario_independence_verified":False,
        "validation_used_for_fitting":False,"validation_used_as_isgn_observation":False,
        "prediction_mode":"POINTWISE_MEMORYLESS_STATIC_RESPONSE",
        "baseline_model":"affine_reference","candidate_model":"saturated_candidate",
        "minimum_practical_relative_gain":MIN_PRACTICAL_GAIN,"bootstrap_replicates":BOOTSTRAP_REPLICATES,
        "familywise_alpha":.05,"multiple_comparison_method":"SINGLE_SATURATION_VS_AFFINE_BASELINE",
        "validation_coverage":coverage,"directional_consistency":directional,
        "median_relative_rmse_gain":sum(gains)/len(gains),
        "relative_gain_confidence_interval":[lower_ci,upper_ci],
        "median_affine_validation_rmse":median(x["rmse"] for x in by_model["affine_reference"]),
        "median_saturation_validation_rmse":median(x["rmse"] for x in by_model["saturated_candidate"]),
        "per_model_per_episode_rmse":by_model,
        "selection_status":status,"selected_model":selected,
        "physical_mechanism_certified":False}

def _features(values,initial_output,input_scale):
    if len(values)<FEATURE_DIM:raise ValueError("仿真响应序列过短")
    scale=max(1e-6,input_scale)
    return [(values[round(i*(len(values)-1)/(FEATURE_DIM-1))]-initial_output)/scale for i in range(FEATURE_DIM)]

def _simulate(params,structure,experiment,residuals,rng):
    u=experiment["input_profile"];output=[]
    for value in u:
        noise=residuals[rng.randrange(len(residuals))]
        current=_predict(params,value,structure)+noise
        if not math.isfinite(current):raise ValueError("饱和前向求解器产生非有限响应")
        output.append(current)
    scale=max(abs(x-experiment["initial_input"]) for x in u)
    return _features(output,experiment["initial_output"],scale)

def build_active_request(req):
    train_dir,val_dir=_validate(req)
    train=req["training_sequences"];validation=req["validation_sequences"]
    affine_full=_fit_affine(train);sat_full=_fit_saturation(train)
    rng=random.Random(20261129);particles=[];fit_records=[];residual_map={}
    fits_by_model={"affine_reference":[],"saturated_candidate":[]}
    for structure in ("affine_reference","saturated_candidate"):
        attempts=0
        while len(fits_by_model[structure])<BOOTSTRAP_PARTICLES and attempts<40:
            attempts+=1
            subset=[train[rng.randrange(len(train))] for _ in train]
            try:
                fitted=_fit_affine(subset) if structure=="affine_reference" else _fit_saturation(subset)
                fits_by_model[structure].append(fitted)
            except ValueError:
                continue
        if len(fits_by_model[structure])<MIN_BOOTSTRAP_PARTICLES:
            raise ValueError("训练场景 Bootstrap 不稳定，无法生成足够的饱和/线性参数粒子")
    for structure,rows in fits_by_model.items():
        pid_prefix="affine" if structure=="affine_reference" else "sat"
        for i,fitted in enumerate(rows):
            pid=pid_prefix+"_p"+str(i+1)
            params={k:float(fitted[k]) for k in ("intercept","gain","lower_limit","upper_limit")}
            particles.append({"particle_id":pid,"structure_id":structure,"parameters":params})
            residual_map[pid]=fitted["residuals"]
        record={"structure_id":structure,"particle_count":len(rows),
            "median_train_rmse":median(x["rmse"] for x in rows),"median_bic":median(x["bic"] for x in rows)}
        if structure=="saturated_candidate":
            median_lower=median(x["lower_limit"] for x in rows)
            median_upper=median(x["upper_limit"] for x in rows)
            record.update({"median_lower_limit":median_lower,
                "median_upper_limit":median_upper,
                "median_plateau_slope_ratio":median(x["plateau_slope_ratio"] for x in rows),
                "lower_limit_range":[min(x["lower_limit"] for x in rows),max(x["lower_limit"] for x in rows)],
                "upper_limit_range":[min(x["upper_limit"] for x in rows),max(x["upper_limit"] for x in rows)],
                "training_region_coverage":_coverage([v for row in train for v in row["input"]],median_lower,median_upper)})
        fit_records.append(record)
    sat_record=next(x for x in fit_records if x["structure_id"]=="saturated_candidate")
    validation_report=_validate_models(particles,validation,fit_records)
    experiments=[];bank=[];observations=[]
    for e in req["experiments"]:
        experiments.append({k:e[k] for k in ("experiment_id","repeats","unit_cost","execution_mode","safety_eligible")})
        if "observed_output" in e:
            scale=max(abs(x-e["initial_input"]) for x in e["input_profile"])
            observations.append({"experiment_id":e["experiment_id"],"repeats":e["repeats"],
                "values":_features(e["observed_output"],e["initial_output"],scale)})
        for particle in particles:
            seed=int(hashlib.sha256((particle["particle_id"]+"|"+e["experiment_id"]).encode()).hexdigest()[:8],16)
            sim_rng=random.Random(seed);structure=particle["structure_id"]
            samples=[_simulate(particle["parameters"],structure,e,residual_map[particle["particle_id"]],sim_rng) for _ in range(SIMULATION_REPLICATES)]
            bank.append({"particle_id":particle["particle_id"],"experiment_id":e["experiment_id"],
                "repeats":e["repeats"],"samples":samples})
    active={"schema":discovery.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False},
        "particles":particles,"experiments":experiments,"bank":bank,"observations":observations,
        "remaining_budget":req["remaining_budget"],"covariance_floor":[.02]*FEATURE_DIM,
        "hypothesis_space_coverage_complete":False,
        "unresolved_candidate_structures":["one_sided_saturation","dynamic_lagged_response","hysteresis","context_dependent_saturation"]}
    discovery.validate_request(active)
    receipt={"schema":"AAS-SATURATION-SOLVER-RECEIPT/1","model":MODEL_ID,
        "hypothesis_id":req["hypothesis"]["id"],"hypothesis_family":"saturation",
        "hypothesis_bundle_sha256":_sha({"hypothesis":req["hypothesis"],"source_evidence":req["source_evidence"]}),
        "source_evidence_sha256":_sha(req["source_evidence"]),"solver_request_sha256":_sha(req),
        "training_sequences":len(train),"training_direction_counts":train_dir,
        "validation_direction_counts":val_dir,"validation_report":validation_report,
        "fit_models":fit_records,"particle_count":len(particles),
        "experiment_count":len(experiments),"simulation_replicates_per_particle_experiment":SIMULATION_REPLICATES,
        "feature_definition":"8 evenly spaced response samples normalized by input excursion",
        "bic_delta_saturation_minus_affine":sat_full["bic"]-affine_full["bic"],
        "full_data_fit":{"affine_rmse":affine_full["rmse"],"saturation_rmse":sat_full["rmse"],
            "lower_limit":sat_full["lower_limit"],"upper_limit":sat_full["upper_limit"],
            "plateau_slope_ratio":sat_full["plateau_slope_ratio"]},
        "hypothesis_space_coverage_complete":False,
        "unresolved_candidate_structures":active["unresolved_candidate_structures"],
        "model_assumptions":["scalar input/output","static memoryless response","monotonic input sweeps","two-sided hard saturation with one linear interior","normal simulation sweeps only"],
        "not_supported":["one-sided saturation","dead-zone","hysteresis","dynamic lag","rate-dependent saturation","context switching","non-monotonic multivalued response"],
        "source_attestation":"OPERATOR_DECLARED_NOT_INDEPENDENTLY_VERIFIED",
        "execution_authorized":False,"physical_truth_verified":False}
    return active,receipt

def run_solver(root,req):
    active,receipt=build_active_request(req)
    result=discovery.run_offline(root,active)
    return {"schema":RESULT_SCHEMA,"solver_receipt":receipt,"active_discovery":result,
        "generation_calls":0,"input_tokens":0,"output_tokens":0,
        "execution_authorized":False,"diagnosis_claim_allowed":False,"physical_truth_verified":False}
