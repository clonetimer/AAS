"""P2-A offline freeze/final/replay. Server-generated numeric state only.

No model import, arbitrary code or refit. FINAL selection is irrevocably
bound before its observations/labels are extracted; retries keep same
candidate. One chronological cohort is not a blind or independent device trial.
"""
from __future__ import annotations
import csv
import io
import json
import math
import os
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import closing
from pathlib import Path
from scripts.server import diagnostic_design_p0 as p0,diagnostic_design_p1 as p1
from scripts.server import diagnostic_design_worker as worker

MAX_REPLAY_ROWS=5000
MAX_REPORT_BYTES=16_000_000
REPLAY_LIMIT=20
TIMEOUT=120

def _conn(root):
    db=p1._conn(root)
    db.executescript("""
      CREATE TABLE IF NOT EXISTS diagnostic_design_final(
        project_id TEXT PRIMARY KEY REFERENCES diagnostic_design_projects(id) ON DELETE RESTRICT,
        candidate TEXT NOT NULL, model_sha256 TEXT NOT NULL, selection_origin TEXT NOT NULL,
        task_id TEXT NOT NULL, status TEXT NOT NULL, report_json TEXT, report_sha256 TEXT,
        locked_utc TEXT NOT NULL, updated_utc TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS diagnostic_design_replays(
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES diagnostic_design_projects(id) ON DELETE RESTRICT,
        model_sha256 TEXT NOT NULL, source_sha256 TEXT NOT NULL, filename TEXT NOT NULL,
        task_id TEXT NOT NULL, status TEXT NOT NULL, report_json TEXT, report_sha256 TEXT, updated_utc TEXT NOT NULL);
    """)
    return db

def _model(root,project_id,candidate):
    project=p0.get_project(root,project_id)
    run=p1.get_run(root,project_id)
    if run["status"]!="completed":raise ValueError("请先完成开发验证")
    report=run["report"]
    matches=[x for x in report.get("saved_candidates",[]) if x["candidate"]==candidate]
    if len(matches)!=1:raise ValueError("该候选没有已保存且校准有效的模型；旧版报告不能补造模型")
    with closing(_conn(root)) as db:
        row=db.execute("SELECT model_json,model_sha256 FROM diagnostic_design_models WHERE project_id=? AND candidate=?",(project_id,candidate)).fetchone()
    if row is None:raise ValueError("冻结模型缺失")
    state=json.loads(row["model_json"]);digest=p0._digest(state)
    if digest!=row["model_sha256"] or digest!=matches[0]["model_sha256"] or state["candidate"]!=candidate or state["role_sha256"]!=report["role_sha256"] or state["state"]["features"]!=[x["name"] for x in project["plan"]["config"]["observations"]]:
        raise ValueError("冻结模型完整性核验失败")
    if state["providers"]!={"autogen":worker.AUTOGEN_COMMIT,"dor":worker.DOR_COMMIT}:
        raise ValueError("冻结模型需对应版本运行组件")
    return project,report,state,digest

def _record(root,table,key,main=None):
    if table not in ("final","replays"):raise ValueError("invalid table")
    col="project_id" if table=="final" else "id"
    with closing(_conn(root)) as db:
        row=db.execute("SELECT * FROM diagnostic_design_"+table+" WHERE "+col+"=?",(key,)).fetchone()
    if row is None:return {"status":"NOT_STARTED"}
    r=dict(row);raw=r.pop("report_json");digest=r.pop("report_sha256")
    if r["status"]=="completed":
        report=json.loads(raw)
        if p0._digest(report)!=digest or report["model_sha256"]!=r["model_sha256"]:
            raise ValueError("结果完整性核验失败")
        r["report"]=report
    elif r["status"]=="running" and main is not None:
        task=main.get_public_task_status(r["task_id"])
        if not task or task["status"] in p1.TERMINAL:
            status="interrupted" if not task or task["status"]=="completed" else task["status"]
            with closing(_conn(root)) as db,db:
                db.execute("UPDATE diagnostic_design_"+table+" SET status=?,updated_utc=? WHERE "+col+"=? AND task_id=? AND status='running'",(status,p1.now(),key,r["task_id"]))
            r["status"]=status
    return r

def status(root,project_id,main=None):
    p0._project_id(project_id);p0.get_project(root,project_id)
    final=_record(root,"final",project_id,main)
    with closing(_conn(root)) as db:
        ids=[r["id"] for r in db.execute("SELECT id FROM diagnostic_design_replays WHERE project_id=? ORDER BY updated_utc DESC",(project_id,))]
    replays=[_record(root,"replays",i,main) for i in ids]
    # Only list metadata; full result fetched separately.
    return {"final":final,"replays":[{k:v for k,v in r.items() if k!="report"} for r in replays]}

def replay_result(root,project_id,replay_id,main=None):
    p0._project_id(project_id);p0._project_id(replay_id)
    row=_record(root,"replays",replay_id,main)
    if row.get("project_id")!=project_id:raise KeyError("回放记录不存在")
    return row

def _extract(project,header,rows,ids,role):
    cfg=project["plan"]["config"]
    names=[x["name"] for x in cfg["observations"]]
    required=names+[cfg["time_column"]]+([cfg["context_column"]] if cfg["context_column"] else [])
    if any(n not in header for n in required):raise ValueError("文件缺少冻结的参量、时间或工况列")
    ix=[header.index(n) for n in names];ti=header.index(cfg["time_column"])
    ci=header.index(cfg["context_column"]) if cfg["context_column"] else None
    # Truth is never extracted for REPLAY, even if a label column is present.
    li=header.index(cfg["label_column"]) if role=="FINAL" and cfg["label_column"] else None
    times={};truth={};out=[]
    for i,row in zip(ids,rows):
        values=[]
        for j in ix:
            try:v=float(row[j])
            except (TypeError,ValueError,OverflowError) as exc:raise ValueError("回放或留出包含缺测/非数值参量，请核对源文件") from exc
            if not math.isfinite(v) or abs(v)>1e12:raise ValueError("观测值非有限或超出范围")
            values.append(v)
        context=row[ci] if ci is not None else "全部工况（未分区）"
        key="" if ci is not None and p0._missing(context) else "ctx-"+p0._sha(context.encode("utf-8"))
        out.append({"id":i,"context":key,"values":values})
        truth[i]=p0._label(row[li]) if li is not None else None
        times[i]=row[ti]
    if not out or len(out)!=len(rows) or len(out)!=len(ids):raise ValueError("数据行不一致")
    p0._clock(list(times.values()),cfg["time_mode"],cfg["timezone"])
    return {"schema":"AUTOGEN-NORMAL-ANOMALY/1","role":role,"features":names,"rows":out},truth,times

def _final_payload(root,project):
    plan=project["plan"]
    with closing(p0._db(root)) as db:
        row=db.execute("SELECT raw_bytes FROM diagnostic_design_sources WHERE sha256=?",(plan["source"]["sha256"],)).fetchone()
    if row is None or p0._sha(row["raw_bytes"])!=plan["source"]["sha256"]:raise ValueError("源文件完整性异常")
    h,r,_=p0._load(row["raw_bytes"],plan["source"]["filename"],plan["source"]["format"])
    spec=next(x for x in plan["role_rows"] if x["role"]=="final")
    ids=list(range(spec["row_start"],spec["row_end"]+1))
    if len(r)!=plan["source_rows"] or len(ids)!=spec["rows"]:raise ValueError("最终留出行不一致")
    return _extract(project,h,r[ids[0]-1:ids[-1]],ids,"FINAL")

def _replay_payload(project,raw,filename,options):
    h,r,fmt=p0._load(raw,filename,options)
    if h is None:raise ValueError("Excel 有多个工作表，请填写工作表名称后再回放")
    if len(r)>MAX_REPLAY_ROWS:raise ValueError("单次回放最多5000行，请分段处理")
    payload,truth,times=_extract(project,h,r,list(range(1,len(r)+1)),"REPLAY")
    return payload,truth,times,fmt

def _result(project,model,digest,payload,truth,times,out,source):
    if out.get("schema")!="AAS-FROZEN-SCORE/1" or out.get("candidate")!=model["candidate"] or out.get("model_sha256")!=digest or out.get("input_sha256")!=p0._digest(payload) or out.get("role")!=payload["role"] or out.get("fit_calls")!=0 or out.get("calibration_fit_calls")!=0 or out.get("production_qualified") is not False:
        raise ValueError("冻结评分回执不一致")
    rows=out["rows"]
    metrics=p1._metrics(rows,truth)
    for r in rows:
        v=r["p"]
        if r["status"]=="SUPPORTED":
            if not isinstance(v,(float,int)) or not math.isfinite(v) or not 0<v<=1 or (r["decision"]=="ABNORMAL")!=(v<=worker.ALPHA):raise ValueError("冻结判定与校准值不一致")
        elif v is not None:raise ValueError("未决行不应具有可用参考 p 值")
    result={"schema":"AAS-FROZEN-EVALUATION/1","role":payload["role"],"project_id":project["id"],
        "plan_sha256":project["plan_sha256"],"model_sha256":digest,"candidate":model["candidate"],
        "providers":model["providers"],"source":source,"input_sha256":out["input_sha256"],"metrics":metrics,
        "rows":[{**r,"time":times[r["id"]],"label":truth[r["id"]]} for r in rows],
        "fit_calls":0,"calibration_fit_calls":0,"score_seconds":out["score_seconds"],"production_qualified":False,
        "scope":"SAME_COHORT_CHRONOLOGICAL_FINAL" if payload["role"]=="FINAL" else "OFFLINE_REPLAY_NO_TRUTH_EVALUATION"}
    return result

def _set(root,table,key,task_id,state,report=None):
    col="project_id" if table=="final" else "id"
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False) if report is not None else None
    if raw is not None and len(raw.encode("utf-8"))>MAX_REPORT_BYTES:raise ValueError("评分报告超限")
    with closing(_conn(root)) as db,db:
        cur=db.execute("UPDATE diagnostic_design_"+table+" SET status=?,report_json=?,report_sha256=?,updated_utc=? WHERE "+col+"=? AND task_id=? AND status='running'",
            (state,raw,p0._digest(report) if report is not None else None,p1.now(),key,task_id))
        if cur.rowcount!=1:raise ValueError("评分任务状态已变化")

def _launch(main,table,key,task_id,project,model,digest,produce,source,providers,python):
    root=main.ROOT
    def work():
        proc=None
        try:
            main.bind_task_thread(task_id)
            main.update_task_progress(task_id,10,"核验已冻结模型和数据","data_loading")
            payload,truth,times=produce()
            if main.is_cancel_requested(task_id):
                _set(root,table,key,task_id,"cancelled");main.complete_task(task_id,None,cancelled=True);return
            with tempfile.TemporaryDirectory(prefix="aas-frozen-score-") as tmp:
                tmp=Path(tmp);mf=tmp/"model.json";inp=tmp/"input.json";dest=tmp/"result.json"
                mf.write_text(json.dumps(model,ensure_ascii=False,allow_nan=False),encoding="utf-8")
                inp.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False),encoding="utf-8")
                env=dict(os.environ);env.pop("PYTHONPATH",None);env.pop("PYTHONHOME",None)
                env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
                cmd=[python,"-I","-B",str(Path(worker.__file__).resolve()),"--providers",str(providers),"--model",str(mf),"--input",str(inp),"--output",str(dest)]
                main.update_task_progress(task_id,30,"使用冻结模型评分，不重新训练","algorithm_execution")
                with (tmp/"worker.log").open("wb") as log:
                    proc=subprocess.Popen(cmd,cwd=str(tmp),env=env,stdout=log,stderr=subprocess.STDOUT,shell=False)
                    deadline=time.monotonic()+TIMEOUT
                    while proc.poll() is None:
                        if main.is_cancel_requested(task_id):
                            proc.kill();proc.wait();_set(root,table,key,task_id,"cancelled");main.complete_task(task_id,None,cancelled=True);return
                        if time.monotonic()>=deadline:
                            proc.kill();proc.wait();raise RuntimeError("算法执行超过120秒")
                        time.sleep(.1)
                if proc.returncode!=0 or not dest.is_file() or dest.stat().st_size>MAX_REPORT_BYTES:
                    import logging
                    logging.getLogger(__name__).error("Frozen score worker failed: %s",(tmp/"worker.log").read_text(encoding="utf-8",errors="replace")[-4000:])
                    raise RuntimeError("冻结模型评分失败，请核对运行组件版本")
                report=_result(project,model,digest,payload,truth,times,json.loads(dest.read_text(encoding="utf-8")),source)
            if main.is_cancel_requested(task_id) or not main.set_task_cancellable(task_id,False,"正在归档评分结果"):
                _set(root,table,key,task_id,"cancelled");main.complete_task(task_id,None,cancelled=True);return
            main.update_task_progress(task_id,90,"保存评分报告","report_archive")
            _set(root,table,key,task_id,"completed",report)
            main.complete_task(task_id,{"status":"success","algorithm":model["candidate"],"project_id":project["id"],"metrics":report["metrics"]})
        except Exception as exc:
            if proc is not None and proc.poll() is None:proc.kill();proc.wait()
            try:_set(root,table,key,task_id,"failed")
            except Exception:pass
            main.complete_task(task_id,None,str(exc))
    try:threading.Thread(target=work,daemon=True,name="frozen-score-"+task_id[:8]).start()
    except Exception as exc:
        _set(root,table,key,task_id,"failed");main.complete_task(task_id,None,str(exc));raise
    return {"status":"accepted","task_id":task_id}

def _check_busy(root,main):
    with closing(_conn(root)) as db:
        d=[r["project_id"] for r in db.execute("SELECT project_id FROM diagnostic_design_runs WHERE status='running'")]
        f=[r["project_id"] for r in db.execute("SELECT project_id FROM diagnostic_design_final WHERE status='running'")]
        r=[x["id"] for x in db.execute("SELECT id FROM diagnostic_design_replays WHERE status='running'")]
    for x in d:p1.get_run(root,x,main)
    for x in f:_record(root,"final",x,main)
    for x in r:_record(root,"replays",x,main)

def _busy(db):
    for table in ("runs","final","replays"):
        if db.execute("SELECT 1 FROM diagnostic_design_"+table+" WHERE status='running'").fetchone():
            raise ValueError("已有诊断任务运行中，请等待结束或取消")

def start_final(main,project_id,candidate,confirm):
    if confirm is not True or not isinstance(candidate,str):raise ValueError("请明确确认唯一候选并锁定留出检验")
    root=main.ROOT;project,dev,model,digest=_model(root,project_id,candidate)
    providers,python=p1.runtime(root)
    _check_busy(root,main)
    prior=_record(root,"final",project_id,main)
    if prior["status"] in ("running","completed"):raise ValueError("最终留出已锁定或已完成，不能再次检验")
    task_id=uuid.uuid4().hex;origin="DEV_RECOMMENDATION" if dev.get("recommendation",{}).get("candidate")==candidate else "OPERATOR_EXPLORATORY_CHOICE"
    with closing(_conn(root)) as db,db:
        db.execute("BEGIN IMMEDIATE");_busy(db)
        old=db.execute("SELECT * FROM diagnostic_design_final WHERE project_id=?",(project_id,)).fetchone()
        if old:
            if old["candidate"]!=candidate or old["model_sha256"]!=digest or old["status"] in ("running","completed"):
                raise ValueError("留出检验的候选已经不可变锁定，不允许更换")
            db.execute("UPDATE diagnostic_design_final SET task_id=?,status='running',updated_utc=? WHERE project_id=?",(task_id,p1.now(),project_id))
        else:
            db.execute("INSERT INTO diagnostic_design_final VALUES(?,?,?,?,?,'running',NULL,NULL,?,?)",(project_id,candidate,digest,origin,task_id,p1.now(),p1.now()))
        main.create_task(task_id,"diagnostic_design",{"algorithm":candidate,"project_id":project_id})
    # FINAL source is extracted only after the immutable selection transaction.
    return _launch(main,"final",project_id,task_id,project,model,digest,lambda:_final_payload(root,project),
        {"sha256":project["plan"]["source"]["sha256"],"filename":project["plan"]["source"]["filename"]},providers,python)

def start_replay(main,project_id,raw,filename,options,confirm):
    if confirm is not True:raise ValueError("请确认同一设备、相同参量、单位、时间与工况含义")
    root=main.ROOT;p0._project_id(project_id)
    final=_record(root,"final",project_id,main)
    if final["status"]!="completed":raise ValueError("须先锁定并完成最终留出检验")
    project,_,model,digest=_model(root,project_id,final["candidate"])
    if digest!=final["model_sha256"]:raise ValueError("留出模型绑定不一致")
    providers,python=p1.runtime(root);_check_busy(root,main)
    payload,truth,times,fmt=_replay_payload(project,raw,filename,options)
    source={"sha256":p0._sha(raw),"filename":filename,"format":fmt,"operator_schema_confirmed":True}
    rid=uuid.uuid4().hex;task_id=uuid.uuid4().hex
    with closing(_conn(root)) as db,db:
        db.execute("BEGIN IMMEDIATE");_busy(db)
        if db.execute("SELECT COUNT(*) FROM diagnostic_design_replays WHERE project_id=?",(project_id,)).fetchone()[0]>=REPLAY_LIMIT:
            raise ValueError("本阶段每个项目最多保存20次回放，请保留历史报告")
        db.execute("INSERT INTO diagnostic_design_replays VALUES(?,?,?,?,?,?,'running',NULL,NULL,?)",
            (rid,project_id,digest,source["sha256"],filename,task_id,p1.now()))
        main.create_task(task_id,"diagnostic_design",{"algorithm":model["candidate"],"project_id":project_id})
    result=_launch(main,"replays",rid,task_id,project,model,digest,lambda:(payload,truth,times),source,providers,python)
    return {**result,"replay_id":rid}

def export_model(root,project_id):
    p0._project_id(project_id);final=_record(root,"final",project_id)
    if final["status"]!="completed":raise ValueError("须先完成最终留出检验")
    project,dev,model,digest=_model(root,project_id,final["candidate"])
    if digest!=final["model_sha256"]:raise ValueError("冻结模型绑定不一致")
    cfg=project["plan"]["config"]
    summary={"schema":"AAS-OFFLINE-MODEL-EXPORT/1","project_id":project_id,"plan_sha256":project["plan_sha256"],
        "candidate":model["candidate"],"model_sha256":digest,"providers":model["providers"],"versions":model["versions"],
        "observations":cfg["observations"],"time_column":cfg["time_column"],"time_mode":cfg["time_mode"],"timezone":cfg["timezone"],
        "context_column":cfg["context_column"],"equipment":cfg["equipment"],"relation":cfg.get("relation"),
        "selection_origin":final["selection_origin"],"final_metrics":final["report"]["metrics"],"production_qualified":False,
        "source_sha256":project["plan"]["source"]["sha256"],"final_scope":"same_cohort_chronological_not_blind"}
    entries={"model.json":json.dumps(model,ensure_ascii=False,allow_nan=False,indent=2).encode("utf-8"),
        "model-card.json":json.dumps(summary,ensure_ascii=False,allow_nan=False,indent=2).encode("utf-8"),
        "README.txt":("AAS offline numeric model archive. No executable/pickle. Use the exact pinned AAS/autogen/DOR runtime. This phase does not import external model archives. No raw input telemetry or labels in this ZIP; fitted parameters and calibration scores may contain sensitive derived information. Keep private. Same-cohort final evaluation is not deployment qualification.\n").encode()}
    entries["SHA256SUMS.txt"]="".join(p0._sha(v)+"  "+k+"\n" for k,v in entries.items()).encode()
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        for k,v in entries.items():z.writestr(k,v)
    return out.getvalue()

def export_replay(root,project_id,replay_id):
    record=replay_result(root,project_id,replay_id)
    if record["status"]!="completed":raise ValueError("回放尚未完成")
    out=io.StringIO(newline="")
    w=csv.writer(out);w.writerow(["time","anomaly_score","p_value","status","decision","calibration_n"])
    for r in record["report"]["rows"]:
        # Protect spreadsheet consumers from formula-like time strings.
        t=r["time"]
        if t.startswith(("=","+","-","@","\t","\r")):t="'"+t
        w.writerow([t,r["score"],r["p"],r["status"],r["decision"],r["calibration_n"]])
    return ("\ufeff"+out.getvalue()).encode("utf-8")
