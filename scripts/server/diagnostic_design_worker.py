"""P1 worker: verified upstream source modules; TRAIN fit then CAL/DEV scores.

The worker receives no FINAL payload, label column or mechanism prose. AAS
performs evaluation-only label joins outside this process. This is interface
and file separation, not an OS sandbox. No network, live commands or model
deserialization.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import sys
from pathlib import Path

AUTOGEN_COMMIT="42e202825372511e7cfae3169fcf7456b5dc255e"
DOR_COMMIT="604fea653fb9f3f640ac2693496fff24d5dcd097"
# destination -> repository, source path, immutable Git blob identity
PROVIDERS={
 "normal_anomaly_design.py":("autogen","source_product/src/phm_design/industrial_contracts/normal_anomaly_design.py","8e4547d87f510296e6d427b464bb1182055fe3a8"),
 "dor_arbiter.py":("dor","src/dor/arbiter.py","44b7c40ba7227c9337e1b7772ab6d0b0ce62e8f5"),
 "fec_bridge.py":("dor","engines/fec/fec/extensions/anomaly_score_bridge.py","e0bb042be18bc542a06e97eed9ceeadc6685dae4"),
 "fec/__init__.py":("dor","engines/fec/fec/__init__.py","22d6ced51350a0c63cdc8b507fd6862cf3d56555"),
 "fec/core/__init__.py":("dor","engines/fec/fec/core/__init__.py","68268cdee77663b344c278b970f637946c7b09bd"),
 "fec/core/fec_core.py":("dor","engines/fec/fec/core/fec_core.py","611151ac0803aa531854ca074d86817c7e0c7bed"),
}
ALPHA=.10
MIN_CAL=20
SCHEMA="AAS-P1-ANOMALY-WORKER/1"

def git_blob(raw):
    return hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()

def verify_runtime(root):
    root=Path(root).resolve()
    if not root.is_dir():
        raise ValueError("诊断设计运行组件未安装，请由管理员准备 P1 运行组件")
    for name,(_,_,expected) in PROVIDERS.items():
        p=root/name
        if not p.is_file() or p.is_symlink() or root not in p.resolve().parents or git_blob(p.read_bytes())!=expected:
            raise ValueError("诊断设计运行组件缺失或版本不匹配："+name)
    extra=[p for p in root.rglob("*") if p.is_file() and p.suffix in (".py",".pyc",".pyo") and p.relative_to(root).as_posix() not in PROVIDERS]
    if extra:
        raise ValueError("诊断设计运行组件含未经验证的 Python 源码或缓存")
    return root

def load_exact(name,path):
    # Compile verified source bytes rather than load an external pickle or pyc.
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    exec(compile(path.read_bytes(),str(path),"exec"),module.__dict__)
    return module

def load_providers(root):
    if sys.version_info < (3,11):
        raise ValueError("P1 provider requires Python 3.11+")
    sys.dont_write_bytecode=True
    root=verify_runtime(root)
    # Actual upstream FEC package/core and extension; skip unrelated package
    # extensions by loading the verified bridge as a standalone entry module.
    sys.path.insert(0,str(root))
    import fec.core.fec_core as fec_core
    if Path(fec_core.__file__).resolve()!=root/"fec/core/fec_core.py":
        raise ValueError("FEC provider resolution mismatch")
    return (load_exact("aas_autogen_normal",root/"normal_anomaly_design.py"),
            load_exact("aas_fec_bridge",root/"fec_bridge.py"),
            load_exact("aas_dor_arbiter",root/"dor_arbiter.py"))

def write_csv(p,rows,fields):
    with p.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def read_csv(p):
    with p.open(encoding="utf-8",newline="") as f:return list(csv.DictReader(f))

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def evaluate(root,train_file,cal_file,val_file,output,relation_file=None):
    import numpy, pandas, sklearn
    autogen,fec,dor=load_providers(root)
    output=Path(output);work=output.parent
    train=json.loads(Path(train_file).read_text(encoding="utf-8"))
    # No CAL or DEV data has been read by this worker at this point.
    relation=json.loads(Path(relation_file).read_text(encoding='utf-8')) if relation_file else None
    design=autogen.fit_normal_design(train,normal_confirmed=True,relation=relation)
    source_receipt=design.receipt
    cal=json.loads(Path(cal_file).read_text(encoding="utf-8"))
    val=json.loads(Path(val_file).read_text(encoding="utf-8"))
    c=design.score(cal);v=design.score(val)
    if set(c["ids"])&set(v["ids"]):
        raise ValueError("CAL_DEV_OVERLAP")
    if max(train["rows"][-1]["id"],0)>=min(c["ids"]) or max(c["ids"])>=min(v["ids"]):
        raise ValueError("P1_ROLE_ORDER_REJECTED")
    candidates=[];files=[];frozen={}
    for family,cal_info in c["candidates"].items():
        val_info=v["candidates"][family]
        # AAS hashes context strings before handoff; score files carry only
        # numeric IDs, context token, and score, no truth or raw observations.
        cs=[{"sample_id":i,"context":k,"anomaly_score":s} for i,k,s in zip(c["ids"],c["context"],cal_info["scores"]) if s is not None]
        vs=[{"sample_id":i,"context":k,"anomaly_score":s} for i,k,s in zip(v["ids"],v["context"],val_info["scores"]) if s is not None]
        counts={}
        for row in cs:counts[row["context"]]=counts.get(row["context"],0)+1
        supported={k for k,n in counts.items() if n>=MIN_CAL}
        calibrated={}
        if supported:
            cal_path=work/(family+"-cal.csv");ref=work/(family+"-ref.json")
            write_csv(cal_path,cs,["sample_id","context","anomaly_score"])
            fec.fit_anomaly_score_reference(cal_path,ref,context_columns=["context"],alpha=ALPHA,min_group_size=MIN_CAL,provenance="AAS_OPERATOR_CONFIRMED_NORMAL_CAL")
            state=autogen.freeze_candidate(design,family)
            # Verify JSON roundtrip against the actual original fitted scorer.
            state=json.loads(json.dumps(state,allow_nan=False))
            for payload,original in ((cal,cal_info),(val,val_info)):
                restored=autogen.score_frozen_candidate(state,payload)["candidates"][family]["scores"]
                if restored!=original["scores"]:
                    raise ValueError("P2_FROZEN_SCORE_PARITY_FAILED:"+family)
            reference=json.loads(ref.read_text(encoding="utf-8"))
            frozen[family]={"schema":"AAS-FROZEN-MODEL/1","candidate":family,
                "state":state,"reference":reference,"providers":{"autogen":AUTOGEN_COMMIT,"dor":DOR_COMMIT},
                "provider_blobs":{k:v[2] for k,v in PROVIDERS.items()},
                "versions":{"numpy":numpy.__version__,"pandas":pandas.__version__,"sklearn":sklearn.__version__},
                "role_sha256":{"train":digest(train),"calibration":digest(cal),"validation":digest(val)},
                "parity_rows":len(c["ids"])+len(v["ids"]),"production_qualified":False}
            if vs:
                val_path=work/(family+"-dev.csv");decisions=work/(family+"-fec.csv")
                write_csv(val_path,vs,["sample_id","context","anomaly_score"])
                fec.infer_anomaly_decisions(val_path,ref,decisions)
                calibrated={int(r["sample_id"]):r for r in read_csv(decisions)}
        # Missing TRAIN or CAL support is represented explicitly; do not
        # generate a dummy FEC reference or a fictitious p-value.
        rows=[]
        for i,k,s in zip(v["ids"],v["context"],val_info["scores"]):
            z=calibrated.get(i)
            valid=bool(z and str(z["calibration_supported"]).lower()=="true")
            rows.append({"sample_id":i,"anomaly_score":"" if s is None else s,
                         "p_value":z["p_value"] if valid else "",
                         "calibration_supported":valid,
                         "calibration_n_reference":counts.get(k,0) if s is not None else 0,
                         "decision":z["decision"] if valid else "CONTEXT_UNSUPPORTED"})
        fec_input=work/(family+"-full-fec.csv");dor_output=work/(family+"-dor.csv")
        write_csv(fec_input,rows,list(rows[0]))
        dor.arbitrate_anomaly_csv(fec_input,dor_output)
        dr=read_csv(dor_output)
        if [int(x["sample_id"]) for x in dr]!=v["ids"]:raise ValueError("DOR_ROW_MISMATCH")
        results=[]
        for row,decision in zip(rows,dr):
            results.append({"id":row["sample_id"],"score":None if row["anomaly_score"]=="" else float(row["anomaly_score"]),
                "p":None if row["p_value"]=="" else float(row["p_value"]),
                "calibration_n":row["calibration_n_reference"],"status":decision["diagnosis_status"],"decision":decision["diagnosis"]})
        candidates.append({"candidate":family,"calibration_counts":counts,"calibrated_contexts":sorted(supported),
            "score_seconds":cal_info["score_seconds"]+val_info["score_seconds"],"validation":results})
        files.append(fec_input)
    portfolio=work/"portfolio.csv"
    dor.arbitrate_anomaly_portfolio(files,portfolio,id_column="sample_id")
    rows=read_csv(portfolio)
    if [int(x["sample_id"]) for x in rows]!=v["ids"]:raise ValueError("DOR_PORTFOLIO_ROW_MISMATCH")
    result={"schema":SCHEMA,"provider_commits":{"autogen":AUTOGEN_COMMIT,"dor":DOR_COMMIT},
        "provider_blobs":{k:v[2] for k,v in PROVIDERS.items()},
        "versions":{"numpy":numpy.__version__,"pandas":pandas.__version__,"sklearn":sklearn.__version__},
        "source_receipt":source_receipt,"role_sha256":{"train":digest(train),"calibration":digest(cal),"validation":digest(val)},
        "role_counts":{"train":len(train["rows"]),"calibration":len(c["ids"]),"validation":len(v["ids"])},
        "alpha":ALPHA,"min_calibration_rows":MIN_CAL,"candidates":candidates,
        "portfolio":[{"id":int(r["sample_id"]),"status":r["diagnosis_status"],"decision":r["diagnosis"]} for r in rows],
        "final_payload_received":False,"truth_labels_received":False,"production_qualified":False}
    result["saved_candidates"]=[{"candidate":name,"model_sha256":digest(model),"parity_rows":model["parity_rows"]} for name,model in frozen.items()]
    model_bytes=json.dumps(frozen,ensure_ascii=False,allow_nan=False).encode("utf-8")
    if len(model_bytes)>32_000_000:raise ValueError("P2_FROZEN_MODEL_SIZE_LIMIT")
    (work/"models.json").write_bytes(model_bytes)
    output.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding="utf-8")


def score_saved(root,model_file,input_file,output):
    """Actual frozen candidate + existing FEC reference + DOR; no fitting."""
    import numpy,pandas,sklearn
    autogen,fec,dor=load_providers(root)
    model=json.loads(Path(model_file).read_text(encoding="utf-8"))
    versions={"numpy":numpy.__version__,"pandas":pandas.__version__,"sklearn":sklearn.__version__}
    if model.get("schema")!="AAS-FROZEN-MODEL/1" or model.get("providers")!={"autogen":AUTOGEN_COMMIT,"dor":DOR_COMMIT} or model.get("provider_blobs")!={k:v[2] for k,v in PROVIDERS.items()} or model.get("versions")!=versions or model.get("production_qualified") is not False:
        raise ValueError("P2_FROZEN_PROVIDER_VERSION_MISMATCH")
    data=json.loads(Path(input_file).read_text(encoding="utf-8"))
    if data.get("role") not in ("FINAL","REPLAY"):raise ValueError("P2_FROZEN_ROLE_REQUIRED")
    family=model["candidate"]
    if model["state"]["family"]!=family:raise ValueError("P2_FROZEN_FAMILY_MISMATCH")
    scored=autogen.score_frozen_candidate(model["state"],data)
    scores=scored["candidates"][family]["scores"]
    reference=model["reference"];work=Path(output).parent
    if reference.get("alpha")!=ALPHA or reference.get("min_group_size")!=MIN_CAL or reference.get("context_columns")!=["context"]:
        raise ValueError("P2_CALIBRATION_CONTRACT_MISMATCH")
    ref=work/"reference.json";ref.write_text(json.dumps(reference,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    counts={g["key"][0]:g["n_reference"] for g in reference["groups"]}
    vs=[{"sample_id":i,"context":k,"anomaly_score":s} for i,k,s in zip(scored["ids"],scored["context"],scores) if s is not None]
    calibrated={}
    if vs:
        val_path=work/"scores.csv";decisions=work/"fec.csv"
        write_csv(val_path,vs,["sample_id","context","anomaly_score"])
        fec.infer_anomaly_decisions(val_path,ref,decisions)
        calibrated={int(r["sample_id"]):r for r in read_csv(decisions)}
    rows=[]
    for i,k,s in zip(scored["ids"],scored["context"],scores):
        z=calibrated.get(i);valid=bool(z and str(z["calibration_supported"]).lower()=="true")
        rows.append({"sample_id":i,"anomaly_score":"" if s is None else s,
            "p_value":z["p_value"] if valid else "","calibration_supported":valid,
            "calibration_n_reference":counts.get(k,0) if s is not None else 0,
            "decision":z["decision"] if valid else "CONTEXT_UNSUPPORTED"})
    source=work/"full.csv";dest=work/"dor.csv"
    write_csv(source,rows,list(rows[0]));dor.arbitrate_anomaly_csv(source,dest)
    decisions=read_csv(dest)
    if [int(r["sample_id"]) for r in decisions]!=scored["ids"]:raise ValueError("P2_DOR_ROW_MISMATCH")
    out=[{"id":r["sample_id"],"score":None if r["anomaly_score"]=="" else float(r["anomaly_score"]),
        "p":None if r["p_value"]=="" else float(r["p_value"]),"calibration_n":r["calibration_n_reference"],
        "status":d["diagnosis_status"],"decision":d["diagnosis"]} for r,d in zip(rows,decisions)]
    result={"schema":"AAS-FROZEN-SCORE/1","candidate":family,"model_sha256":digest(model),
        "input_sha256":digest(data),"role":data["role"],"rows":out,"fit_calls":0,"calibration_fit_calls":0,
        "score_seconds":scored["candidates"][family]["score_seconds"],"production_qualified":False}
    Path(output).write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding="utf-8")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--providers",required=True);p.add_argument("--train")
    p.add_argument("--cal");p.add_argument("--validation");p.add_argument("--output",required=True)
    p.add_argument("--relation");p.add_argument("--model");p.add_argument("--input")
    a=p.parse_args()
    if a.model and a.input and not (a.train or a.cal or a.validation or a.relation):
        score_saved(a.providers,a.model,a.input,a.output)
    elif a.train and a.cal and a.validation and not (a.model or a.input):
        evaluate(a.providers,a.train,a.cal,a.validation,a.output,a.relation)
    else:p.error("choose fit or frozen scoring, not both")
if __name__=="__main__":main()
