"""Product R1/P2: consume a reviewed AAS bundle with the real pinned AutoGen bridge.

The separate stdlib-only worker imports exact verified upstream source bytes.
No raw telemetry, labels, FINAL data, model training, LLM or solver execution.
Provider output is a design requirement manifest, not implemented features.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types

AUTOGEN_COMMIT="c6dcf31bd99736de9932f4e7ecc354019e8fb03b"
UPSTREAM="source_product/src/phm_design/industrial_contracts/"
BLOBS={"contracts.py":"7ce5ff8484d9ba525451031463dc027428d396a4",
       "aas_mechanism_bridge.py":"817fd11d98b0da72e3e9afd2383107a63df42e2f",
       "aas_workbench_bridge.py":"4197e1012015a2e97d2277bc94eec0e0b57ec3be"}
REQUEST="AAS-WORKBENCH-DESIGN-REQUEST/1"
RESULT="AAS-WORKBENCH-DESIGN-RESULT/1"
WORKER="AAS-WORKBENCH-AUTOGEN-WORKER/1"
TRANSFER="AAS-WORKBENCH-BASELINE-PREFILL/1"
MAX_BYTES=2_000_000
MAX_RESULT=256_000
LOCK=threading.BoundedSemaphore(1)


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def blob(raw):
    return hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()


def decode(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError("重复 JSON 字段")
            out[k]=v
        return out
    def bad(_):raise ValueError("非有限 JSON 数值")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=bad)


def synthetic_project_telemetry(static_dir):
    """Use the existing synthetic exercise with the reviewed actuator column names."""
    raw = (Path(static_dir) / "diagnostic-design-example.csv").read_bytes()
    header, newline, records = raw.partition(b"\n")
    if header.rstrip(b"\r") != b"time_s,rw_speed,rw_temp,mode,label" or not records:
        raise ValueError("unexpected synthetic telemetry example header or missing records")
    return header.replace(b"rw_speed,rw_temp", b"command_u,response_y") + newline + records


def verify(root):
    root=Path(root).resolve()
    for name,expected in BLOBS.items():
        p=root/name
        if not p.is_file() or p.is_symlink() or p.resolve().parent!=root or blob(p.read_bytes())!=expected:
            raise ValueError("autogen 机理设计组件缺失或版本不匹配："+name)
    # The worker never imports from this directory via sys.path.
    return root


def prepare(checkout,out):
    out=Path(out)
    if out.exists():raise ValueError("输出目录已存在")
    data={}
    for name,expected in BLOBS.items():
        raw=subprocess.check_output(["git","-C",str(checkout),"cat-file","blob",AUTOGEN_COMMIT+":"+UPSTREAM+name])
        if blob(raw)!=expected:raise ValueError("autogen 上游源码哈希不一致："+name)
        data[name]=raw
    out.mkdir(parents=True)
    for name,raw in data.items():(out/name).write_bytes(raw)
    (out/"PROVENANCE.json").write_bytes(encode({"commit":AUTOGEN_COMMIT,"blobs":BLOBS}))
    return verify(out)


def compute(root,bundle):
    root=verify(root)
    package="aas_pinned_autogen_mechanism"
    pkg=types.ModuleType(package);pkg.__path__=[]
    sys.modules[package]=pkg
    modules={}
    for name,expected in BLOBS.items():
        raw=(root/name).read_bytes()
        if blob(raw)!=expected:raise ValueError("autogen 源码字节改变")
        modname=package+"."+name[:-3]
        mod=types.ModuleType(modname);mod.__package__=package;mod.__file__=str(root/name)
        sys.modules[modname]=mod
        exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
        modules[name]=mod
    manifest=modules["aas_workbench_bridge.py"].compile_aas_workbench_review(bundle)
    return {"schema":WORKER,"provider_commit":AUTOGEN_COMMIT,"provider_blobs":BLOBS,
            "review_sha256":digest(bundle),"manifest":manifest,
            "generation_calls":0,"input_tokens":0,"output_tokens":0,
            "training_performed":False,"execution_authorized":False}


def runtime(root):
    path=verify(Path(os.environ.get("AAS_WORKBENCH_AUTOGEN_ROOT") or Path(root)/"runtime/diagnostic_mechanism_design"))
    python=Path(os.environ.get("AAS_DESIGN_PYTHON") or sys.executable)
    if not python.is_file() or (not os.environ.get("AAS_DESIGN_PYTHON") and sys.version_info<(3,11)):
        raise ValueError("请配置 Python 3.11 诊断设计运行组件")
    return path,python.resolve()


def _validate(out,bundle):
    if (not isinstance(out,dict) or out.get("schema")!=WORKER
        or out.get("provider_commit")!=AUTOGEN_COMMIT or out.get("provider_blobs")!=BLOBS
        or out.get("review_sha256")!=digest(bundle)
        or any(type(out.get(k)) is not int or out[k]!=0 for k in ("generation_calls","input_tokens","output_tokens"))
        or out.get("training_performed") is not False or out.get("execution_authorized") is not False):
        raise ValueError("autogen 设计回执与审核包不一致")
    m=out.get("manifest")
    if not isinstance(m,dict):raise ValueError("autogen 未返回有效设计需求")
    ids=bundle["binding"]["candidate_ids"];policy=m.get("pipeline_policy",{})
    if (m.get("schema")!="phm.autogen.aas-competition-hints.v1"
        or m.get("status")!="OPERATOR_REVIEW_REQUIRED"
        or m.get("source_workbench_binding_sha256")!=bundle["binding_sha256"]
        or m.get("source_competition_binding_sha256")!=bundle["competition_handoff"]["competition_result"]["binding_sha256"]
        or m.get("source_receipt_sha256")!=bundle["source"]["receipt_sha256"]
        or m.get("competition_candidate_ids")!=ids
        or m.get("operator_research_action")!=bundle["binding"]["action"]
        or m.get("operator_focus_candidate_id")!=bundle["binding"]["focus_candidate_id"]
        or m.get("operator_focus_is_priority_only") is not True
        or policy.get("source_role_allowed")!="TRAIN_ONLY"
        or any(policy.get(k) is not False for k in ("validation_access_allowed","calibration_access_allowed",
                       "final_access_allowed","hypotheses_are_training_labels","model_family_filter_applied"))
        or policy.get("candidate_families_unchanged") is not True or policy.get("candidate_families")!=[]
        or any(m.get(k) is not False for k in ("execution_authorized","physical_truth_verified","production_qualified"))
        or any(type(m.get(k)) is not int or m[k]!=0 for k in ("additional_llm_calls","additional_llm_tokens"))):
        raise ValueError("autogen 设计需求超出审核范围")
    hints=m.get("candidate_hints",[])
    candidates=bundle["group"]["candidates"]
    if not isinstance(hints,list) or [h.get("hypothesis_id") for h in hints]!=ids:
        raise ValueError("autogen 未完整保留竞争候选")
    expected={}
    count=0
    for h,c in zip(hints,candidates):
        if (h.get("family")!=c["family"] or h.get("driver_channel")!=c["driver"] or h.get("response_channel")!=c["response"]
            or h.get("autogen_feature_execution")!="PLAN_ONLY_ADAPTER_NOT_IMPLEMENTED" or h.get("execution_authorized") is not False):
            raise ValueError("autogen 特征需求不符合已审核候选")
        for kind in ("feature_requirements","data_requirements"):
            codes=h.get(kind)
            if not isinstance(codes,list) or any(type(x) is not str or not x for x in codes):
                raise ValueError("autogen 需求代码无效")
            count+=len(codes)
            for key in codes:expected.setdefault((kind,key),set()).add(c["id"])
    merged=m.get("competition_requirements",[])
    actual={}
    if not isinstance(merged,list):raise ValueError("autogen 共享需求无效")
    for row in merged:
        key=(row["kind"],row["code"])
        if key in actual or row.get("execution_authorized") is not False:
            raise ValueError("autogen 共享需求重复或含执行授权")
        actual[key]=set(row["candidate_ids"])
    if actual!=expected or m.get("unique_requirement_count")!=len(expected) or m.get("per_candidate_requirement_count")!=count:
        raise ValueError("autogen 共享需求覆盖不一致")
    return m


def _run(root,bundle):
    path,python=runtime(root)
    if not LOCK.acquire(blocking=False):raise ValueError("已有机理设计需求编译任务")
    try:
        with tempfile.TemporaryDirectory(prefix="aas-workbench-autogen-") as work:
            p=Path(work);inp=p/"review.json";out=p/"result.json"
            raw=encode(bundle)
            if len(raw)>MAX_BYTES:raise ValueError("审核包超过大小限制")
            inp.write_bytes(raw)
            env=dict(os.environ)
            for k in ("PYTHONPATH","PYTHONHOME","OPENAI_API_KEY"):env.pop(k,None)
            try:
                proc=subprocess.run([str(python),"-I","-B",str(Path(__file__).resolve()),
                    "--providers",str(path),"--request",str(inp),"--output",str(out)],
                    cwd=work,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20,check=False)
            except subprocess.TimeoutExpired as exc:
                raise ValueError("autogen 设计需求编译超时") from exc
            if proc.returncode or not out.is_file() or out.stat().st_size>MAX_RESULT:
                raise ValueError("autogen 无法编译该审核包，请检查组件版本与机理范围")
            result=decode(out.read_bytes())
        return _validate(result,bundle)
    finally:LOCK.release()


def design(root,request):
    from scripts.server import diagnostic_mechanism_workbench as w
    if (not isinstance(request,dict) or set(request)!={"schema","review_request","reviewed_plan_sha256","operator_design_confirmed"}
        or request["schema"]!=REQUEST or request["operator_design_confirmed"] is not True):
        raise ValueError("请先确认机理审核计划及算法设计范围")
    bundle=w.review(request["review_request"])
    if bundle["binding_sha256"]!=request["reviewed_plan_sha256"]:
        raise ValueError("审核计划已经变化，请重新审核")
    if not bundle["competition_handoff"]:raise ValueError("此审核计划暂无受支持的竞争机理算法设计接口")
    manifest=_run(root,bundle)
    group=bundle["group"];meta=bundle["metadata"]
    binding={"schema":RESULT,"reviewed_plan_sha256":bundle["binding_sha256"],
             "manifest_sha256":digest(manifest),"provider_commit":AUTOGEN_COMMIT,"provider_blobs":BLOBS}
    binding_sha=digest(binding)
    # Minimal editable prefill for the existing normal-only anomaly design.
    # Not a frozen project provenance contract; the operator must re-confirm
    # units and independent data roles in that workflow. No source text or
    # source hypotheses as labels; do not map a physics family to estimator.
    transfer={"schema":TRANSFER,"design_binding_sha256":binding_sha,
              "reviewed_plan_sha256":bundle["binding_sha256"],"equipment":meta["equipment"],"goal":meta["goal"],
              "time_column":meta["time_column"],"label_column":meta["label_column"] or "",
              "context_column":meta["context_column"] or "",
              "observations":[{"name":group[k]["name"],"unit":group[k]["unit"]} for k in ("driver","response")],
              "mechanism_note":"机理审核回执："+bundle["binding_sha256"]+"；autogen 需求回执："+binding_sha+
                   "。已审核候选仅用于需求规划；此检测设计先运行数据驱动基线，尚未实现本次机理专用检测特征。",
              "baseline_only":True,"relation_auto_applied":False,"execution_authorized":False}
    return {"schema":RESULT,"status":"DESIGN_REQUIREMENTS_READY","binding":binding,"binding_sha256":binding_sha,
            "manifest":manifest,"baseline_prefill":transfer,"provider_calls":1,"generation_calls":0,
            "input_tokens":0,"output_tokens":0,"training_performed":False,"execution_authorized":False,
            "physical_truth_verified":False,"mechanism_feature_execution_available":False,
            "production_qualified":False}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--prepare-autogen");p.add_argument("--providers",required=True)
    p.add_argument("--request");p.add_argument("--output")
    a=p.parse_args()
    if a.prepare_autogen:
        if a.request or a.output:raise ValueError("prepare only")
        print(prepare(a.prepare_autogen,a.providers));return
    if not a.request or not a.output:raise ValueError("request/output required")
    inp=Path(a.request)
    if inp.stat().st_size>MAX_BYTES:raise ValueError("request too large")
    Path(a.output).write_bytes(encode(compute(a.providers,decode(inp.read_bytes()))))


if __name__=="__main__":main()
