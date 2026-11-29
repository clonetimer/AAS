"""Optional, bounded offline ISGN computation + DOR advisory firewall.

Only explicitly supplied simulation-bank samples and pre-truth replay
observations are admitted. No dataset/database reads, model calls, live
experiments, command payloads, or automatic changes to an AAS frozen plan.
The separate Python 3.11 worker is interface isolation, not an OS sandbox.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

DOR_COMMIT="604fea653fb9f3f640ac2693496fff24d5dcd097"
SOURCES={
    "isgn_active_discovery.py":("engines/isgn/src/isgn/active_discovery.py","6377f99c3915ac22ca4ec0f0475a6e6646001b74"),
    "dor_active_discovery_bridge.py":("src/dor/isgn_active_discovery_bridge.py","ff1af15e08e36224cbae0cb10d0ba596c19c80e6"),
}
SCHEMA="AAS-OFFLINE-ACTIVE-DISCOVERY/1"
RESULT_SCHEMA="AAS-OFFLINE-ACTIVE-DISCOVERY-RESULT/1"
MAX_BYTES=2_000_000
MAX_RESULT_BYTES=128_000
MAX_PARTICLES=16
MAX_EXPERIMENTS=8
MAX_SAMPLES=64
MAX_DIM=8
TIMEOUT=45
LOCK=threading.BoundedSemaphore(1)
Q={"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False}
ID=re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")

def _sha(raw):
    return hashlib.sha256(raw).hexdigest()

def git_blob(raw):
    return hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()

def encode(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def decode(raw):
    def pairs(items):
        result={}
        for k,v in items:
            if k in result:raise ValueError("重复的 JSON 字段")
            result[k]=v
        return result
    def bad(_):raise ValueError("非有限 JSON 数值")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=bad)

def _keys(value,keys,optional=()):
    if not isinstance(value,dict) or set(value)-set(keys)-set(optional) or not set(keys).issubset(value):
        raise ValueError("离线机理发现字段不符合合同")

def _id(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise ValueError("机理、粒子或实验编号无效")
    return value

def _num(value,low=-1e9,high=1e9):
    if type(value) not in (int,float) or not low<=value<=high or not math.isfinite(value):
        raise ValueError("机理发现数值无效或超限")
    return float(value)

def _int(value,low,high):
    if type(value) is not int or not low<=value<=high:raise ValueError("机理发现整数无效或超限")
    return value

def _list(value,low,high):
    if not isinstance(value,list) or not low<=len(value)<=high:raise ValueError("机理发现列表数量超限")
    return value

def _vector(value,dim):
    return [_num(x) for x in _list(value,dim,dim)]

def validate_request(req):
    _keys(req,("schema","authorized","source","truth_quarantine","particles","experiments",
               "bank","observations","remaining_budget","covariance_floor",
               "hypothesis_space_coverage_complete","unresolved_candidate_structures"),
          ("structure_prior_weights",))
    if req["schema"]!=SCHEMA or req["authorized"] is not True or req["source"]!="OPERATOR_DECLARED_SIMULATION_REPLAY":
        raise ValueError("只接受已授权、声明为离线仿真回放的机理发现请求")
    _keys(req["truth_quarantine"],Q)
    if any(req["truth_quarantine"][k] is not False for k in Q):raise ValueError("禁止输入真值或最终留出数据")
    particles={}
    structures=set()
    for row in _list(req["particles"],2,MAX_PARTICLES):
        _keys(row,("particle_id","structure_id","parameters"))
        pid,sid=_id(row["particle_id"]),_id(row["structure_id"])
        if pid in particles:raise ValueError("粒子编号重复")
        params=row["parameters"]
        if not isinstance(params,dict) or len(params)>8:raise ValueError("粒子参数数量无效")
        for k,v in params.items():_id(k);_num(v)
        particles[pid]=row;structures.add(sid)
    if len(structures)<2:raise ValueError("主动机理发现至少需要两个不同候选结构")
    if "structure_prior_weights" in req:
        priors=req["structure_prior_weights"]
        if not isinstance(priors,dict) or set(priors)!=structures:
            raise ValueError("结构先验权重必须逐一覆盖当前候选结构")
        total=0.0
        for sid,weight in priors.items():
            _id(sid);total+=_num(weight,1e-9,1.0)
        if abs(total-1.0)>1e-6:
            raise ValueError("结构先验权重之和必须为 1")
    experiments={}
    for row in _list(req["experiments"],1,MAX_EXPERIMENTS):
        _keys(row,("experiment_id","repeats","unit_cost","execution_mode","safety_eligible"))
        eid=_id(row["experiment_id"])
        if eid in experiments:raise ValueError("实验编号重复")
        if row["execution_mode"] not in ("ADVISORY_ONLY","OFFLINE_REPLAY","SIMULATION") or type(row["safety_eligible"]) is not bool:
            raise ValueError("禁止 LIVE 或未声明安全状态的实验")
        _int(row["repeats"],1,32);_num(row["unit_cost"],1e-6,1e6)
        experiments[eid]=row
    floor=_list(req["covariance_floor"],1,MAX_DIM)
    dim=len(floor)
    for x in floor:_num(x,1e-6,1e6)
    seen=set()
    for row in _list(req["bank"],1,MAX_PARTICLES*MAX_EXPERIMENTS):
        _keys(row,("particle_id","experiment_id","repeats","samples"))
        pid,eid=_id(row["particle_id"]),_id(row["experiment_id"])
        repeats=_int(row["repeats"],1,32)
        key=(pid,eid,repeats)
        if pid not in particles or eid not in experiments or repeats!=experiments[eid]["repeats"] or key in seen:
            raise ValueError("仿真库粒子、实验或重复次数不匹配")
        seen.add(key)
        for sample in _list(row["samples"],3,MAX_SAMPLES):_vector(sample,dim)
    expected={(p,e,row["repeats"]) for p in particles for e,row in experiments.items()}
    if seen!=expected:raise ValueError("仿真库必须覆盖每个粒子与实验的明确重复次数")
    used=set()
    for row in _list(req["observations"],0,MAX_EXPERIMENTS):
        _keys(row,("experiment_id","repeats","values"))
        eid=_id(row["experiment_id"])
        if eid not in experiments or eid in used or not experiments[eid]["safety_eligible"] or _int(row["repeats"],1,32)!=experiments[eid]["repeats"]:
            raise ValueError("观测须来自不同的已准入实验并匹配重复次数")
        used.add(eid);_vector(row["values"],dim)
    _num(req["remaining_budget"],0,1e6)
    if type(req["hypothesis_space_coverage_complete"]) is not bool:raise ValueError("需显式声明候选空间覆盖状态")
    unresolved=[_id(x) for x in _list(req["unresolved_candidate_structures"],0,16)]
    if len(set(unresolved))!=len(unresolved) or set(unresolved)&structures or (unresolved and req["hypothesis_space_coverage_complete"]):
        raise ValueError("未解析候选与候选空间覆盖声明冲突")
    if len(encode(req))>MAX_BYTES:raise ValueError("仿真库超过输入限制")
    return req

def _source_bytes(root):
    root=Path(root).resolve()
    if not root.is_dir():raise ValueError("主动机理发现组件未安装，请由管理员准备可选运行包")
    contents={}
    for name,(_,expected) in SOURCES.items():
        path=root/name
        if not path.is_file() or path.is_symlink() or path.resolve().parent!=root:
            raise ValueError("主动机理发现运行组件缺失或路径异常")
        raw=path.read_bytes()
        if git_blob(raw)!=expected:raise ValueError("主动机理发现组件版本不匹配")
        contents[name]=raw
    return contents

def prepare(dor_checkout,out):
    """Explicit build step; pinned source blobs only, no network action."""
    out=Path(out)
    if out.exists():raise ValueError("主动机理发现运行目录已存在")
    contents={}
    for name,(path,expected) in SOURCES.items():
        actual=subprocess.check_output(["git","-C",str(dor_checkout),"rev-parse",DOR_COMMIT+":"+path],text=True).strip()
        if actual!=expected:raise ValueError("DOR 上游源码版本不匹配: "+path+" expected="+expected+" actual="+actual)
        raw=subprocess.check_output(["git","-C",str(dor_checkout),"cat-file","blob",expected])
        if git_blob(raw)!=expected:raise ValueError("DOR 上游源码字节不匹配")
        contents[name]=raw
    out.mkdir(parents=True)
    for name,raw in contents.items():(out/name).write_bytes(raw)
    _source_bytes(out)
    return out

def _load(name,raw):
    spec=importlib.util.spec_from_loader(name,loader=None)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    exec(compile(raw,name+".py","exec"),module.__dict__)
    return module

def compute(provider_root,req):
    """Actual upstream numerical execution; called in dedicated worker."""
    req=validate_request(req)
    if sys.version_info<(3,11):raise ValueError("主动机理发现需要 Python 3.11 或更新版本")
    raw=_source_bytes(provider_root)
    import numpy as np
    if np.__version__!="2.2.6":raise ValueError("主动机理发现要求固定 NumPy 2.2.6 运行环境")
    isgn=_load("aas_pinned_isgn_active",raw["isgn_active_discovery.py"])
    dor=_load("aas_pinned_dor_active",raw["dor_active_discovery_bridge.py"])
    particles=[isgn.ParameterParticle(x["particle_id"],x["structure_id"],x["parameters"]) for x in req["particles"]]
    # Equal structure priors by default. A portfolio planner may provide
    # explicit structure priors to preserve equal mass across mechanism families.
    counts={p.structure_id:sum(q.structure_id==p.structure_id for q in particles) for p in particles}
    structure_priors=req.get("structure_prior_weights")
    if structure_priors is None:
        structure_priors={sid:1.0/len(counts) for sid in counts}
    prior=isgn.ParameterParticleSMC(particles,
        weights=[structure_priors[p.structure_id]/counts[p.structure_id] for p in particles],seed=17)
    post=prior.copy()
    experiments=[isgn.ExperimentCandidate(**x) for x in req["experiments"]]
    bank=isgn.ParticleSimulationBank({(x["particle_id"],x["experiment_id"],x["repeats"]):np.asarray(x["samples"],dtype=float) for x in req["bank"]},covariance_floor=req["covariance_floor"])
    history=[];adequacy=None
    for row in req["observations"]:
        y=np.asarray(row["values"],dtype=float)
        eid,repeats=row["experiment_id"],row["repeats"]
        check=isgn.predictive_adequacy(post,bank,eid,y,repeats=repeats)
        if adequacy is None or check["min_mahalanobis"]>adequacy["min_mahalanobis"]:adequacy=check
        # Keep all declared particles for the independent stability replay.
        post.update(bank,eid,y,repeats=repeats,resample_threshold=0.0)
        history.append((eid,y,repeats))
    stability=isgn.assess_evidence_stability(post,prior,bank,history)
    adequacy_status=adequacy["status"] if adequacy else "ADEQUATE"
    used={x[0] for x in history}
    ident=isgn.assess_structure_identifiability(post,bank,experiments,
        remaining_budget=req["remaining_budget"],executed_experiment_ids=used,
        adequacy_status=adequacy_status,evidence_stability_status=stability.status,
        hypothesis_space_coverage_complete=req["hypothesis_space_coverage_complete"],
        unresolved_candidate_structures=req["unresolved_candidate_structures"])
    remaining=[x for x in experiments if x.experiment_id not in used]
    ranked=[]
    if adequacy_status=="ADEQUATE" and ident.status!="UNIQUE_SUPPORTED":
        ranked=isgn.rank_experiments(post,bank,remaining,remaining_budget=req["remaining_budget"])
    # Positive information gain only. A zero-information experiment is not
    # recommended merely because it appears first in a sorted list.
    top=next((x for x in ranked if x.utility_per_cost>1e-9),None)
    proposed=next((x for x in remaining if top and x.experiment_id==top.experiment_id),None)
    advisory=dor.build_active_discovery_advisory({
        "truth_quarantine":dict(Q),"truth_channels_allowed":False,
        "structure_posterior":post.structure_posterior(),
        "identifiability":ident.to_dict(),"evidence_stability":stability.to_dict(),
        "hypothesis_space_coverage_complete":req["hypothesis_space_coverage_complete"],
        "next_experiment":proposed.to_dict() if proposed else None,"predictive_adequacy":adequacy})
    return {"schema":RESULT_SCHEMA,"request_sha256":_sha(encode(req)),
            "provider_commit":DOR_COMMIT,"provider_blobs":{k:v[1] for k,v in SOURCES.items()},
            "source":req["source"],"numpy_version":np.__version__,"observations_used":len(history),
            "initial_entropy_bits":prior.structure_entropy(),"posterior_entropy_bits":post.structure_entropy(),
            "structure_prior_weights":structure_priors,
            "ranked_experiments":[x.to_dict() for x in ranked],
            "identifiability_reason":ident.reason,"advisory":advisory,
            "generation_calls":0,"input_tokens":0,"output_tokens":0,
            "execution_authorized":False,"physical_truth_verified":False,
            "source_attestation":"OPERATOR_DECLARED_NOT_INDEPENDENTLY_VERIFIED"}

def run_offline(root,req):
    """Server-side bounded subprocess, no external data paths in request."""
    validate_request(req)
    path=Path(os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT") or Path(root)/"runtime/diagnostic_discovery")
    _source_bytes(path)
    executable=Path(os.environ.get("AAS_DESIGN_PYTHON") or sys.executable)
    if not executable.is_file() or (not os.environ.get("AAS_DESIGN_PYTHON") and sys.version_info<(3,11)):
        raise ValueError("请配置独立 Python 3.11 数值运行环境")
    if not LOCK.acquire(blocking=False):raise ValueError("已有主动机理发现任务运行")
    try:
        with tempfile.TemporaryDirectory(prefix="aas-active-discovery-") as tmp:
            work=Path(tmp);inp=work/"request.json";out=work/"result.json"
            inp.write_bytes(encode(req))
            env=dict(os.environ)
            for k in ("PYTHONPATH","PYTHONHOME","OPENAI_API_KEY"):env.pop(k,None)
            env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
            try:
                proc=subprocess.run([os.path.abspath(executable),"-I","-B",str(Path(__file__).resolve()),"--providers",str(path.resolve()),"--request",str(inp),"--output",str(out)],cwd=str(work),env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=TIMEOUT,check=False)
            except subprocess.TimeoutExpired as exc:raise ValueError("主动机理发现超过时间预算") from exc
            if proc.returncode or not out.is_file() or out.stat().st_size>MAX_RESULT_BYTES:
                raise ValueError("主动机理发现运行失败或结果超限，请核对仿真库和运行组件")
            result=decode(out.read_bytes())
        if (result.get("schema")!=RESULT_SCHEMA or result.get("request_sha256")!=_sha(encode(req))
            or result.get("provider_commit")!=DOR_COMMIT or result.get("provider_blobs")!={k:v[1] for k,v in SOURCES.items()}
            or result.get("numpy_version")!="2.2.6"
            or any(result.get(k)!=0 for k in ("generation_calls","input_tokens","output_tokens"))
            or result.get("execution_authorized") is not False or result.get("physical_truth_verified") is not False):
            raise ValueError("主动机理发现计算回执不一致")
        from scripts.server.diagnostic_dor_bridge import validate_active_discovery_advisory
        result["advisory"]=validate_active_discovery_advisory(result["advisory"])
        # Never persist a simulation bank or observation vectors in the result.
        return result
    finally:LOCK.release()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-dor");parser.add_argument("--providers",required=True)
    parser.add_argument("--request");parser.add_argument("--output")
    args=parser.parse_args()
    if args.prepare_dor:
        if args.request or args.output:parser.error("prepare is separate from compute")
        prepare(args.prepare_dor,args.providers);return
    if not args.request or not args.output:parser.error("request and output required")
    path=Path(args.request)
    if path.stat().st_size>MAX_BYTES:raise ValueError("仿真库超过输入限制")
    raw=encode(compute(args.providers,decode(path.read_bytes())))
    if len(raw)>MAX_RESULT_BYTES:raise ValueError("主动机理发现结果超过限制")
    Path(args.output).write_bytes(raw)

if __name__=="__main__":main()
