"""AAS P1 project execution: existing task journal, bounded worker and report.

The trusted AAS server verifies the complete source/plan. It emits three
role-specific observation payloads only; FINAL is never scored or exported.
Truth joins are restricted to DEV and happen after upstream decisions return.
"""
from __future__ import annotations
import json
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from scripts.server import diagnostic_design_p0 as p0
from scripts.server import diagnostic_design_worker as worker
from scripts.server.diagnostic_design_recommendation import recommend

SCHEMA="AAS-DIAGNOSTIC-DESIGN-P1/1"
TIMEOUT=120
MAX_REPORT_BYTES=16_000_000
TERMINAL={"completed","failed","cancelled","interrupted"}
def now():return datetime.now(timezone.utc).isoformat()

def _conn(root):
    db=p0._db(root,True)
    db.execute("""CREATE TABLE IF NOT EXISTS diagnostic_design_runs(
        project_id TEXT PRIMARY KEY REFERENCES diagnostic_design_projects(id) ON DELETE RESTRICT,
        task_id TEXT NOT NULL, status TEXT NOT NULL, report_json TEXT,
        report_sha256 TEXT, updated_utc TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS diagnostic_design_models(
        project_id TEXT NOT NULL REFERENCES diagnostic_design_projects(id) ON DELETE RESTRICT,
        candidate TEXT NOT NULL, model_json TEXT NOT NULL, model_sha256 TEXT NOT NULL,
        PRIMARY KEY(project_id,candidate))""")
    db.commit()
    return db

def runtime(root):
    path=Path(os.environ.get("AAS_DESIGN_PROVIDER_ROOT") or (Path(root)/"runtime/diagnostic_design"))
    interpreter=os.environ.get("AAS_DESIGN_PYTHON") or sys.executable
    if not Path(interpreter).is_file():
        raise ValueError("诊断设计 Python 运行环境未配置")
    if not os.environ.get("AAS_DESIGN_PYTHON") and sys.version_info<(3,11):
        raise ValueError("当前 AAS 为旧版 Python，需配置独立 Python 3.11 诊断运行环境")
    return worker.verify_runtime(path),os.path.abspath(interpreter)

def availability(root):
    try:
        runtime(root)
        return {"configured":True,"message":"诊断组件已就绪，可开始自动设计。"}
    except (ValueError,OSError) as exc:
        return {"configured":False,"message":str(exc)}

def _payloads(root,project_id):
    project=p0.get_project(root,project_id);plan=project["plan"];cfg=plan["config"]
    if not plan.get("normal_confirmed_by_operator") or plan.get("status")!="FROZEN_INPUTS_P0":
        raise ValueError("项目尚未冻结或缺少正常时段确认")
    with closing(p0._db(root)) as db:
        row=db.execute("SELECT raw_bytes FROM diagnostic_design_sources WHERE sha256=?",(plan["source"]["sha256"],)).fetchone()
    if row is None:raise ValueError("源数据不存在")
    raw=row["raw_bytes"]
    if p0._sha(raw)!=plan["source"]["sha256"]:raise ValueError("源数据完整性异常")
    h,rows,_=p0._load(raw,plan["source"]["filename"],plan["source"]["format"])
    if len(rows)!=plan["source_rows"]:raise ValueError("冻结数据行数不一致")
    names=[x["name"] for x in cfg["observations"]];ix=[h.index(n) for n in names]
    ci=h.index(cfg["context_column"]) if cfg["context_column"] else None
    li=h.index(cfg["label_column"]) if cfg["label_column"] else None
    ti=h.index(cfg["time_column"])
    payloads={};truth={};times={};context_names={}
    used=set()
    for spec in plan["role_rows"]:
        role=spec["role"]
        if role=="final":continue # no FINAL payload, label join or scoring
        if role not in ("train","calibration","validation"):raise ValueError("未知数据角色")
        ids=list(range(spec["row_start"],spec["row_end"]+1))
        if len(ids)!=spec["rows"] or used.intersection(ids):raise ValueError("冻结角色重叠")
        used.update(ids)
        out=[]
        for i in ids:
            r=rows[i-1]
            raw_context=r[ci] if ci is not None else "全部工况（未分区）"
            if ci is not None and p0._missing(raw_context):
                key=""
            else:
                key="ctx-"+p0._sha(raw_context.encode("utf-8"))
                context_names[key]=raw_context
            values=[float(r[j]) for j in ix]
            if any(not math.isfinite(v) or abs(v)>1e12 for v in values):raise ValueError("参量值超出诊断运行范围")
            if role in ("train","calibration") and li is not None and p0._label(r[li])!=0:
                raise ValueError("训练/校准数据不再满足可信正常约束")
            out.append({"id":i,"context":key,"values":values})
            if role=="validation":
                truth[i]=p0._label(r[li]) if li is not None else None
                times[i]=r[ti]
        payloads[role]={"schema":"AUTOGEN-NORMAL-ANOMALY/1","role":role.upper(),"features":names,"rows":out}
    if set(payloads)!={"train","calibration","validation"}:raise ValueError("冻结角色不完整")
    if len({r['context'] for r in payloads['train']['rows'] if r['context']})>8:
        raise ValueError('训练数据工况超过八种，请按工况整理数据后重新冻结')
    return project,payloads,truth,times,context_names

def _metrics(rows,truth):
    if [x["id"] for x in rows]!=list(truth):raise ValueError("验证结果与冻结行号不一致")
    n=len(rows);known_normal=known_abnormal=unknown=fp=fn=tn=tp=unresolved_normal=unresolved_abnormal=unresolved_unknown=covered=alarms=0
    for r in rows:
        y=truth[r["id"]];status=r["status"];d=r["decision"]
        if status=="SUPPORTED" and d in ("NORMAL","ABNORMAL"):
            covered+=1;alarms+=int(d=="ABNORMAL")
            if y==0:fp+=int(d=="ABNORMAL");tn+=int(d=="NORMAL")
            elif y==1:fn+=int(d=="NORMAL");tp+=int(d=="ABNORMAL")
        elif status in ("ABSTAIN","ALTERNATIVES") and d=="UNRESOLVED":
            if y==0:unresolved_normal+=1
            elif y==1:unresolved_abnormal+=1
            else:unresolved_unknown+=1
        else:raise ValueError("诊断状态不合法")
        known_normal+=int(y==0);known_abnormal+=int(y==1);unknown+=int(y is None)
    return {"rows":n,"supported":covered,"coverage":covered/n,"alarm_rows":alarms,"known_normal":known_normal,
        "known_abnormal":known_abnormal,"unknown":unknown,"false_alarms":fp if known_normal else None,
        "misses":fn if known_abnormal else None,"true_normal":tn if known_normal else None,"true_abnormal":tp if known_abnormal else None,
        "unresolved_normal":unresolved_normal,"unresolved_abnormal":unresolved_abnormal,"unresolved_unknown":unresolved_unknown,
        "false_alarm_rate_supported":fp/(fp+tn) if fp+tn else None,
        "miss_rate_supported":fn/(fn+tp) if fn+tp else None,
        "unresolved":n-covered,"metric_unit":"validation_rows_not_independent_events"}

def _report(project,payloads,truth,times,contexts,out):
    if out.get("schema")!=worker.SCHEMA or out.get("provider_commits")!={"autogen":worker.AUTOGEN_COMMIT,"dor":worker.DOR_COMMIT} or out.get("provider_blobs")!={k:v[2] for k,v in worker.PROVIDERS.items()} or out.get("final_payload_received") is not False or out.get("truth_labels_received") is not False:
        raise ValueError("诊断运行来源或角色回执不一致")
    hashes={k:p0._digest(v) for k,v in payloads.items()}
    if out["role_sha256"]!=hashes or out["source_receipt"]["train_sha256"]!=hashes["train"]:
        raise ValueError("诊断角色数据哈希不一致")
    relation=project["plan"]["config"].get("relation")
    if out["source_receipt"].get("relation")!=relation or out["source_receipt"].get("relation_sha256")!=(p0._digest(relation) if relation else None):
        raise ValueError("机理关系回执与冻结方案不一致")
    by_family={x["candidate"]:x for x in out["source_receipt"]["candidates"]}
    summaries=[]
    for x in out["candidates"]:
        rows=x["validation"];metrics=_metrics(rows,truth)
        for r in rows:
            p=r["p"]
            if p is not None and (not isinstance(p,(int,float)) or not math.isfinite(p) or not 0<=p<=1):
                raise ValueError("异常参考 p 值无效")
        summaries.append({"candidate":x["candidate"],"fit_seconds":by_family[x["candidate"]]["fit_seconds"],"score_seconds":x["score_seconds"],
            "fitted_context_count":len(by_family[x["candidate"]]["fitted_contexts"]),"calibrated_context_count":len(x["calibrated_contexts"]),
            "metrics":metrics})
    portfolio=_metrics(out["portfolio"],truth)
    # A recommendation is post-fit DEV-only; never rank using TRAIN fault labels.
    # Preserve every candidate and the conservative DOR portfolio.
    recommendation=recommend(out["candidates"],truth)
    compiled=out["source_receipt"]["mechanism_compiled"]
    relation_warning=("已执行人工确认关系的残差候选；经验拟合不等于认证物理定律。" if compiled else
                      "机理关系未执行或训练证据不足；不声称已加入有效物理残差。")
    report={"schema":SCHEMA,"status":"DEV_COMPARISON_COMPLETE" if any(x["metrics"]["supported"] for x in summaries) else "DEV_EVIDENCE_INSUFFICIENT","project_id":project["id"],"plan_sha256":project["plan_sha256"],
        "providers":out["provider_commits"],"versions":out["versions"],"provider_blobs":out["provider_blobs"],"role_sha256":hashes,
        "role_counts":out["role_counts"],"source_receipt":out["source_receipt"],"alpha":out["alpha"],
        "candidate_comparison":summaries,"portfolio_metrics":portfolio,"validation_results":out["candidates"],
        "portfolio_results":out["portfolio"],"validation_index":[{"id":i,"time":times[i],"label":truth[i]} for i in truth],
        "context_names":contexts,"selection_status":"DEV_RECOMMENDATION_ONLY" if recommendation["status"]=="DEV_RECOMMENDED" else "PORTFOLIO_ONLY_NO_QUALIFIED_WINNER","recommendation":recommendation,"final_scored":False,
        "final_payload_sent":False,"training_started":True,"mechanism_compiled":compiled,"model_exported":False,"production_qualified":False,
        "warnings":["仅开发验证：未访问最终留出进行模型评分。","正常学习不能证明未知故障召回或独立设备泛化。","经验 p 值不是故障概率；时序相关性下不承诺覆盖率。","误报与漏报仅统计有标签且已判定的数据行，未决单独列出。",relation_warning,"推荐仅针对本次开发验证；未用最终留出检验，不是上线资格。"]}
    if project["plan"]["config"].get("planner_provenance"):
        report["planner_provenance"]=project["plan"]["config"]["planner_provenance"]
    return report

def get_run(root,project_id,main=None):
    p0._project_id(project_id);p0.get_project(root,project_id)
    with closing(_conn(root)) as db:
        row=db.execute("SELECT * FROM diagnostic_design_runs WHERE project_id=?",(project_id,)).fetchone()
    if row is None:return {"status":"NOT_STARTED"}
    if row["status"]=="completed":
        report=json.loads(row["report_json"])
        if p0._digest(report)!=row["report_sha256"]:raise ValueError("设计报告完整性核验失败")
        return {"status":"completed","task_id":row["task_id"],"report":report}
    status=row["status"]
    if status=="running" and main is not None:
        task=main.get_public_task_status(row["task_id"])
        if task is None or task["status"] in TERMINAL:
            status="interrupted" if not task or task["status"]=="completed" else task["status"]
            with closing(_conn(root)) as db,db:
                db.execute("UPDATE diagnostic_design_runs SET status=?,updated_utc=? WHERE project_id=? AND task_id=? AND status='running'",(status,now(),project_id,row["task_id"]))
    return {"status":status,"task_id":row["task_id"]}

def _set(root,project_id,task_id,status,report=None,models=None):
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False) if report is not None else None
    if raw is not None and len(raw.encode("utf-8"))>MAX_REPORT_BYTES:
        raise ValueError("诊断结果超出本阶段保存上限")
    with closing(_conn(root)) as db,db:
        cur=db.execute("UPDATE diagnostic_design_runs SET status=?,report_json=?,report_sha256=?,updated_utc=? WHERE project_id=? AND task_id=? AND status='running'",
                      (status,raw,p0._digest(report) if report is not None else None,now(),project_id,task_id))
        if cur.rowcount!=1:raise ValueError("设计任务状态已变化")
        if status=="completed" and models is not None:
            for name,model in models.items():
                db.execute("INSERT INTO diagnostic_design_models VALUES(?,?,?,?)",
                    (project_id,name,json.dumps(model,ensure_ascii=False,allow_nan=False),p0._digest(model)))

def start(main,project_id):
    root=main.ROOT;p0._project_id(project_id);p0.get_project(root,project_id)
    providers,python=runtime(root)
    # Reconcile interrupted prior tasks using the existing durable task runtime.
    # Reconcile all stale running design reservations after server recovery.
    with closing(_conn(root)) as db:
        active=[x['project_id'] for x in db.execute("SELECT project_id FROM diagnostic_design_runs WHERE status='running'")]
    for pid in active:get_run(root,pid,main)
    from scripts.server import diagnostic_design_p2 as frozen
    frozen._check_busy(root,main)
    prior=get_run(root,project_id,main)
    if prior["status"]=="completed":raise ValueError("本冻结项目已有实验结果；请查看报告")
    if prior["status"]=="running":raise ValueError("本项目正在设计，请查看任务进度")
    task_id=uuid.uuid4().hex
    with closing(_conn(root)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        frozen._busy(db)
        db.execute("INSERT INTO diagnostic_design_runs VALUES(?,?, 'running',NULL,NULL,?) ON CONFLICT(project_id) DO UPDATE SET task_id=excluded.task_id,status='running',report_json=NULL,report_sha256=NULL,updated_utc=excluded.updated_utc WHERE diagnostic_design_runs.status NOT IN ('running','completed')",(project_id,task_id,now()))
        row=db.execute("SELECT task_id FROM diagnostic_design_runs WHERE project_id=?",(project_id,)).fetchone()
        if row["task_id"]!=task_id:raise ValueError("该项目已有设计记录")
        main.create_task(task_id,"diagnostic_design",{"algorithm":"autogen_normal_portfolio","project_id":project_id})
    def work():
        proc=None
        try:
            main.bind_task_thread(task_id)
            main.update_task_progress(task_id,10,"核验冻结数据与角色","data_loading")
            project,payloads,truth,times,contexts=_payloads(root,project_id)
            if main.is_cancel_requested(task_id):
                _set(root,project_id,task_id,"cancelled");main.complete_task(task_id,None,cancelled=True);return
            with tempfile.TemporaryDirectory(prefix="aas-diagnostic-design-") as tmp:
                tmp=Path(tmp)
                for role,data in payloads.items():(tmp/(role+".json")).write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding="utf-8")
                env=dict(os.environ)
                env.pop("PYTHONPATH",None);env.pop("PYTHONHOME",None)
                env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
                cmd=[python,"-I","-B",str(Path(worker.__file__).resolve()),"--providers",str(providers),"--train",str(tmp/"train.json"),"--cal",str(tmp/"calibration.json"),"--validation",str(tmp/"validation.json"),"--output",str(tmp/"result.json")]
                relation=project["plan"]["config"].get("relation")
                if relation is not None:
                    path=tmp/"relation.json";path.write_text(json.dumps(relation,ensure_ascii=False,allow_nan=False),encoding="utf-8");cmd.extend(["--relation",str(path)])
                main.update_task_progress(task_id,30,"正在执行候选模型与 DOR 校准（最多120秒）","algorithm_execution")
                with (tmp/"worker.log").open("wb") as log:
                    proc=subprocess.Popen(cmd,cwd=str(tmp),env=env,stdout=log,stderr=subprocess.STDOUT,shell=False)
                    deadline=time.monotonic()+TIMEOUT
                    while proc.poll() is None:
                        if main.is_cancel_requested(task_id):
                            proc.kill();proc.wait();_set(root,project_id,task_id,"cancelled");main.complete_task(task_id,None,cancelled=True);return
                        if time.monotonic()>=deadline:
                            proc.kill();proc.wait();raise RuntimeError("算法执行超过120秒")
                        time.sleep(.1)
                if proc.returncode!=0 or not (tmp/"result.json").is_file():
                    # Keep diagnostics on the local server, never in the browser response.
                    import logging
                    logging.getLogger(__name__).error("P1 worker exit=%s: %s",proc.returncode,(tmp/"worker.log").read_text(encoding="utf-8",errors="replace")[-4000:])
                    raise RuntimeError("算法工作进程失败；请检查 Python 3.11、诊断组件及依赖")
                if (tmp/"result.json").stat().st_size>MAX_REPORT_BYTES:raise ValueError("工作进程结果超限")
                out=json.loads((tmp/"result.json").read_text(encoding="utf-8"))
                report=_report(project,payloads,truth,times,contexts,out)
                mf=tmp/"models.json"
                if not mf.is_file() or mf.stat().st_size>32_000_000:raise ValueError("冻结模型包缺失或超限")
                models=json.loads(mf.read_text(encoding="utf-8"))
                advertised=out["saved_candidates"]
                if not isinstance(models,dict) or set(models)!={x["candidate"] for x in advertised}:raise ValueError("冻结模型清单不一致")
                for item in advertised:
                    model=models[item["candidate"]]
                    if p0._digest(model)!=item["model_sha256"] or model["candidate"]!=item["candidate"] or model["role_sha256"]!=report["role_sha256"] or model["parity_rows"]!=report["role_counts"]["calibration"]+report["role_counts"]["validation"]:
                        raise ValueError("冻结模型与本次设计回执不一致")
                report["saved_candidates"]=advertised
                report["model_saved"]=bool(models)
            if main.is_cancel_requested(task_id) or not main.set_task_cancellable(task_id,False,"正在保存设计报告"):
                _set(root,project_id,task_id,"cancelled");main.complete_task(task_id,None,cancelled=True);return
            main.update_task_progress(task_id,90,"核验并保存开发验证报告","report_archive")
            _set(root,project_id,task_id,"completed",report,models)
            main.complete_task(task_id,{"status":"success" if report["status"]=="DEV_COMPARISON_COMPLETE" else "insufficient_evidence","algorithm":"autogen_normal_portfolio","project_id":project_id,"metrics":report["portfolio_metrics"]})
        except Exception as exc:
            if proc is not None and proc.poll() is None:proc.kill();proc.wait()
            try:_set(root,project_id,task_id,"failed")
            except Exception:pass
            main.complete_task(task_id,None,str(exc))
    try:
        threading.Thread(target=work,daemon=True,name="diagnostic-design-"+task_id[:8]).start()
    except Exception as exc:
        _set(root,project_id,task_id,"failed");main.complete_task(task_id,None,str(exc));raise
    return {"status":"accepted","task_id":task_id}
