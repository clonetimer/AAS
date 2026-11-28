"""Evidence-bound first-order lagged-response solver adapter.

This is a deliberately narrow, deterministic forward-solver adapter. It turns
an explicitly reviewed LLM lagged-response hypothesis plus operator-declared
normal simulation sequences into a bounded ISGN simulation bank. It does not
invent data, equations beyond the declared ARX(1) model, or physical truth.
"""
from __future__ import annotations
import hashlib
import json
import math
import random
import re
from statistics import median
from scripts.server import diagnostic_active_discovery as discovery

SCHEMA="AAS-LAGGED-SOLVER-REQUEST/1"
RESULT_SCHEMA="AAS-LAGGED-SOLVER-RESULT/1"
MODEL_ID="FIRST_ORDER_ARX1_INTEGER_DELAY/1"
MAX_BYTES=2_000_000
MAX_TRAIN_SEQUENCES=24
MAX_SEQUENCE=512
MAX_DELAY=3
MAX_EXPERIMENTS=8
BOOTSTRAP_PARTICLES=4
SIMULATION_REPLICATES=12
FEATURE_DIM=8
ID=re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
SHA=re.compile(r"[0-9a-f]{64}\Z")

def _encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def _sha(value):
    return hashlib.sha256(value).hexdigest()

def _id(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise ValueError("滞后求解器编号无效")
    return value

def _number(value,name,low=-1e12,high=1e12):
    if type(value) not in (int,float) or not math.isfinite(value) or not low<=value<=high:
        raise ValueError("滞后求解器"+name+"必须是有限且在范围内的数值")
    return float(value)

def _array(value,name,minimum=1,maximum=MAX_SEQUENCE):
    if not isinstance(value,list) or not minimum<=len(value)<=maximum:
        raise ValueError("滞后求解器"+name+"长度超出限制")
    return [_number(x,name) for x in value]

def _keys(value,required,optional=()):
    if not isinstance(value,dict) or not set(required).issubset(value) or set(value)-set(required)-set(optional):
        raise ValueError("滞后求解器请求字段不符合合同")

def _validate(req):
    _keys(req,("schema","authorized","source","truth_quarantine",
               "hypothesis","source_evidence","training_sequences","max_delay_samples",
               "experiments","remaining_budget"))
    if req["schema"]!=SCHEMA or req["authorized"] is not True or req["source"]!="OPERATOR_DECLARED_SIMULATION_REPLAY":
        raise ValueError("只接受已授权的离线仿真回放求解请求")
    _keys(req["truth_quarantine"],("truth_channels_allowed","held_out_truth_loaded","true_structure_loaded"))
    if any(req["truth_quarantine"][k] is not False for k in req["truth_quarantine"]):
        raise ValueError("滞后求解器禁止读取真值、最终留出或隐藏机理")
    h=req["hypothesis"]
    _keys(h,("id","family","driver","response","support_status","scope","evidence","contradictions","assumption_codes","signal_codes"),("simulator_contract","proposal_is_evidence","execution_authorized"))
    _id(h["id"])
    if h["family"]!="lagged_response" or h["support_status"] not in ("TEXT_SUPPORTED","HYPOTHESIS_ONLY") or h["scope"]!="lagged":
        raise ValueError("当前求解器仅接受待审核的滞后响应机理假设")
    if not isinstance(h["assumption_codes"],list) or "time_history" not in h["assumption_codes"]:
        raise ValueError("滞后响应假设必须显式声明 time_history")
    if not isinstance(h["signal_codes"],list) or "lag_response" not in h["signal_codes"]:
        raise ValueError("滞后响应假设必须显式声明 lag_response 区分信号")
    if h.get("proposal_is_evidence",False) is not False or h.get("execution_authorized",False) is not False:
        raise ValueError("机理候选不能作为证据或执行授权")
    contract=h.get("simulator_contract")
    if contract is not None:
        if not isinstance(contract,dict) or contract.get("adapter")!="NEW_SOLVER_ADAPTER_REQUIRED" or contract.get("ready_for_isgn") is not False:
            raise ValueError("候选求解器合同与当前适配器不匹配")
    if h["contradictions"]!=[]:
        raise ValueError("存在原文冲突的机理假设不能进入求解器")
    for side in ("driver","response"):
        row=h[side]
        _keys(row,("id","name","unit"))
        _id(row["id"])
        if not all(isinstance(row[k],str) and row[k].strip() for k in ("name","unit")):
            raise ValueError("滞后求解器通道名称和单位必须明确")
    if h["driver"]["id"]==h["response"]["id"]:
        raise ValueError("输入与响应参量不能相同")
    evidence=req["source_evidence"]
    if not isinstance(evidence,list) or not 1<=len(evidence)<=24:
        raise ValueError("机理原文证据数量无效")
    source={}
    for row in evidence:
        _keys(row,("id","text"))
        sid=_id(row["id"])
        if sid in source or not isinstance(row["text"],str) or not row["text"].strip():
            raise ValueError("机理原文证据编号重复或内容为空")
        source[sid]=row["text"]
    cited=h["evidence"]
    if not isinstance(cited,list) or not 1<=len(cited)<=4:
        raise ValueError("滞后机理必须引用原文证据")
    for row in cited:
        _keys(row,("id","text"))
        if row["id"] not in source or source[row["id"]]!=row["text"]:
            raise ValueError("滞后机理引用与原始证据不一致")
    delay=_int(req["max_delay_samples"],1,MAX_DELAY)
    train=req["training_sequences"]
    if not isinstance(train,list) or not 3<=len(train)<=MAX_TRAIN_SEQUENCES:
        raise ValueError("需要至少 3 组独立正常仿真训练序列")
    seen=set();dt=None
    for row in train:
        _keys(row,("sequence_id","role","time_s","input","output"))
        sid=_id(row["sequence_id"])
        if sid in seen or row["role"]!="TRAIN_NORMAL_SIMULATION":
            raise ValueError("训练序列编号重复或并非声明的正常仿真数据")
        seen.add(sid)
        t=_array(row["time_s"],"time_s",16,MAX_SEQUENCE)
        u=_array(row["input"],"input",16,MAX_SEQUENCE)
        y=_array(row["output"],"output",16,MAX_SEQUENCE)
        if not (len(t)==len(u)==len(y)):
            raise ValueError("训练时间、输入和响应序列长度必须一致")
        steps=[t[i]-t[i-1] for i in range(1,len(t))]
        if any(x<=0 for x in steps):raise ValueError("训练时间必须严格递增")
        step=median(steps)
        if any(abs(x-step)>max(1e-9,abs(step)*1e-4) for x in steps):
            raise ValueError("当前求解器要求均匀采样时间")
        if dt is None:dt=step
        elif abs(step-dt)>max(1e-9,abs(dt)*1e-4):raise ValueError("训练序列采样间隔必须一致")
        if max(u)-min(u)<1e-8:raise ValueError("训练输入缺少激励，无法辨识响应参数")
    experiments=req["experiments"]
    if not isinstance(experiments,list) or not 2<=len(experiments)<=MAX_EXPERIMENTS:
        raise ValueError("至少需要 2 个候选离线仿真实验")
    exp_ids=set()
    for e in experiments:
        _keys(e,("experiment_id","input_profile","initial_input","initial_output","repeats","unit_cost","execution_mode","safety_eligible"),
              ("observed_output","observation_role"))
        eid=_id(e["experiment_id"])
        if eid in exp_ids:raise ValueError("候选实验编号重复")
        exp_ids.add(eid)
        u=_array(e["input_profile"],"input_profile",16,MAX_SEQUENCE)
        _number(e["initial_input"],"initial_input");_number(e["initial_output"],"initial_output")
        _int(e["repeats"],1,8);_number(e["unit_cost"],"unit_cost",1e-6,1e6)
        if e["execution_mode"] not in ("ADVISORY_ONLY","OFFLINE_REPLAY","SIMULATION") or type(e["safety_eligible"]) is not bool:
            raise ValueError("禁止 LIVE 或未声明安全资格的实验")
        if "observed_output" in e:
            y=_array(e["observed_output"],"observed_output",16,MAX_SEQUENCE)
            if len(y)!=len(u) or e.get("observation_role")!="SIMULATION_REPLAY_CALIBRATION":
                raise ValueError("已有观测只允许同长度的独立仿真校准回放，不接受最终留出")
        elif "observation_role" in e:
            raise ValueError("缺少观测响应时不能声明 observation_role")
    _number(req["remaining_budget"],"remaining_budget",0,1e6)
    if len(_encode(req))>MAX_BYTES:raise ValueError("滞后求解器请求超过 2 MB")
    return dt

def _int(value,low,high):
    if type(value) is not int or not low<=value<=high:raise ValueError("滞后求解器整数参数无效")
    return value

def _solve3(matrix,vector):
    a=[list(map(float,row))+[float(vector[i])] for i,row in enumerate(matrix)]
    for col in range(3):
        pivot=max(range(col,3),key=lambda r:abs(a[r][col]))
        if abs(a[pivot][col])<1e-12:return None
        a[col],a[pivot]=a[pivot],a[col]
        scale=a[col][col]
        for j in range(col,4):a[col][j]/=scale
        for row in range(3):
            if row==col:continue
            factor=a[row][col]
            for j in range(col,4):a[row][j]-=factor*a[col][j]
    return [a[i][3] for i in range(3)]

def _fit(sequences,delay):
    xtx=[[0.0]*3 for _ in range(3)];xty=[0.0]*3;rows=[]
    for seq in sequences:
        u=seq["input"];y=seq["output"]
        for t in range(max(1,delay),len(y)):
            x=[1.0,y[t-1],u[t-delay]]
            target=y[t];rows.append((x,target))
            for i in range(3):
                xty[i]+=x[i]*target
                for j in range(3):xtx[i][j]+=x[i]*x[j]
    if len(rows)<12:return None
    coef=_solve3(xtx,xty)
    if coef is None:return None
    intercept,pole,gain=coef
    if not all(math.isfinite(x) for x in coef) or not 0.0<=pole<0.999 or abs(gain)<1e-8:return None
    residuals=[target-(intercept+pole*x[1]+gain*x[2]) for x,target in rows]
    if len(residuals)<8:return None
    rmse=math.sqrt(sum(x*x for x in residuals)/len(residuals))
    return {"intercept":intercept,"pole":pole,"gain":gain,"delay_samples":delay,"residuals":residuals,"rmse":rmse}

def _trajectory_features(values,initial_output,input_scale):
    n=len(values)
    if n<FEATURE_DIM:raise ValueError("仿真响应序列过短")
    scale=max(1e-6,input_scale)
    return [(values[round(i*(n-1)/(FEATURE_DIM-1))]-initial_output)/scale for i in range(FEATURE_DIM)]

def _simulate(params,experiment,residuals,rng):
    u=experiment["input_profile"];delay=int(params["delay_samples"])
    if delay<0 or delay>MAX_DELAY:raise ValueError("前向求解器延迟参数超出声明范围")
    previous=experiment["initial_output"];output=[]
    for t in range(len(u)):
        delayed=u[t-delay] if t>=delay else experiment["initial_input"]
        noise=residuals[rng.randrange(len(residuals))]
        current=params["intercept"]+params["pole"]*previous+params["gain"]*delayed+noise
        if not math.isfinite(current):raise ValueError("前向求解器产生非有限响应")
        output.append(current);previous=current
    scale=max(abs(x-experiment["initial_input"]) for x in u)
    return _trajectory_features(output,experiment["initial_output"],scale)

def build_active_request(req):
    dt=_validate(req)
    train=req["training_sequences"];rng=random.Random(20261128)
    particles=[];fit_records=[];residual_map={}
    for delay in range(req["max_delay_samples"]+1):
        fits=[]
        for attempt in range(32):
            subset=[train[rng.randrange(len(train))] for _ in train]
            fitted=_fit(subset,delay)
            if fitted is not None:fits.append(fitted)
            if len(fits)>=BOOTSTRAP_PARTICLES:break
        if len(fits)<2:continue
        sid="delay_"+str(delay)
        fit_records.append({"structure_id":sid,"delay_samples":delay,"particle_count":len(fits),
                            "median_train_rmse":median(x["rmse"] for x in fits),
                            "pole_range":[min(x["pole"] for x in fits),max(x["pole"] for x in fits)],
                            "gain_range":[min(x["gain"] for x in fits),max(x["gain"] for x in fits)]})
        for i,fitted in enumerate(fits):
            pid=sid+"_p"+str(i+1)
            particles.append({"particle_id":pid,"structure_id":sid,
                "parameters":{"intercept":fitted["intercept"],"pole":fitted["pole"],
                              "gain":fitted["gain"],"delay_samples":float(delay)}})
            residual_map[pid]=fitted["residuals"]
    if len(fit_records)<2 or len(particles)>16:
        raise ValueError("正常训练数据不足以稳定拟合至少两个滞后结构；请检查激励、采样和模型假设")
    experiments=[];bank=[];observations=[]
    for e in req["experiments"]:
        experiments.append({k:e[k] for k in ("experiment_id","repeats","unit_cost","execution_mode","safety_eligible")})
        if "observed_output" in e:
            scale=max(abs(x-e["initial_input"]) for x in e["input_profile"])
            observations.append({"experiment_id":e["experiment_id"],"repeats":e["repeats"],
                "values":_trajectory_features(e["observed_output"],e["initial_output"],scale)})
        for particle in particles:
            seed=int(hashlib.sha256((particle["particle_id"]+"|"+e["experiment_id"]).encode()).hexdigest()[:8],16)
            sim_rng=random.Random(seed)
            params=particle["parameters"]
            samples=[_simulate(params,e,residual_map[particle["particle_id"]],sim_rng) for _ in range(SIMULATION_REPLICATES)]
            bank.append({"particle_id":particle["particle_id"],"experiment_id":e["experiment_id"],
                         "repeats":e["repeats"],"samples":samples})
    active={
        "schema":discovery.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False},
        "particles":particles,"experiments":experiments,"bank":bank,"observations":observations,
        "remaining_budget":req["remaining_budget"],"covariance_floor":[0.02]*FEATURE_DIM,
        # The adapter only represents first-order scalar ARX models over a finite
        # delay grid. It cannot certify that the physical hypothesis space is closed.
        "hypothesis_space_coverage_complete":False,
        "unresolved_candidate_structures":["higher_order_dynamic","nonlinear_response","context_dependent_response"]
    }
    discovery.validate_request(active)
    receipt={"schema":"AAS-LAGGED-SOLVER-RECEIPT/1","model":MODEL_ID,
        "hypothesis_id":req["hypothesis"]["id"],"hypothesis_family":"lagged_response",
        "hypothesis_bundle_sha256":_sha(_encode({"hypothesis":req["hypothesis"],"source_evidence":req["source_evidence"]})),
        "source_evidence_sha256":_sha(_encode(req["source_evidence"])),
        "solver_request_sha256":_sha(_encode(req)),
        "training_sequences":len(train),"sample_interval_s":dt,
        "delay_structures":fit_records,"particle_count":len(particles),
        "experiment_count":len(experiments),"simulation_replicates_per_particle_experiment":SIMULATION_REPLICATES,
        "feature_definition":"8 evenly spaced response samples, normalized by input excursion",
        "covariance_floor":[0.02]*FEATURE_DIM,
        "hypothesis_space_coverage_complete":False,
        "unresolved_candidate_structures":active["unresolved_candidate_structures"],
        "model_assumptions":["scalar input/output","uniform sampling","first-order stable ARX","integer sample delay","normal simulation training only"],
        "not_supported":["higher-order dynamics","nonlinear saturation","hysteresis","context switching","continuous-time parameter certification"],
        "source_attestation":"OPERATOR_DECLARED_NOT_INDEPENDENTLY_VERIFIED",
        "execution_authorized":False,"physical_truth_verified":False}
    return active,receipt

def run_solver(root,req):
    active,receipt=build_active_request(req)
    result=discovery.run_offline(root,active)
    return {"schema":RESULT_SCHEMA,"solver_receipt":receipt,"active_discovery":result,
            "generation_calls":0,"input_tokens":0,"output_tokens":0,
            "execution_authorized":False,"diagnosis_claim_allowed":False,
            "physical_truth_verified":False}
