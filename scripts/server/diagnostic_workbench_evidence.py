"""Product R1/P1: review CSV simulation replays before bounded DOR planning.

The CSV importer preserves row order, explicit scenario identities, units,
initial conditions and user-declared safety/authorization. It does not infer
physical origin, split real data, synthesize missing outputs, or run probes.
Preview performs only structural validation, no fitting or provider calls.
Run recomputes the operator review and exact preview binding before fitting.
"""
import csv
import hashlib
import io
import math
import os
import re
import sys
import threading
from pathlib import Path
from statistics import median
from scripts.server import diagnostic_mechanism_workbench as w
from scripts.server import diagnostic_competition_planner as c
from scripts.server import diagnostic_mechanism_planner as planner
from scripts.server import diagnostic_active_discovery as discovery

SCHEMA="AAS-WORKBENCH-EVIDENCE-REQUEST/1"
PREVIEW="AAS-WORKBENCH-EVIDENCE-PREVIEW/1"
RESULT="AAS-WORKBENCH-EVIDENCE-RESULT/1"
FIELDS={"schema","review_request","reviewed_plan_sha256","data_mode","csv_text",
        "max_delay_samples","remaining_budget","data_authorized"}
COLUMNS=("role","scenario_id","experiment_id","sweep_direction","time_s","input","output",
         "initial_input","initial_output","repeats","unit_cost",
         "driver_name","driver_unit","response_name","response_unit")
MAX_CSV_BYTES=1500000
MAX_ROWS=(24+24+8)*512
DEMO_DOCUMENT="command_u 到 response_y 的响应存在动态滞后。\n\ncommand_u 到 response_y 的响应存在双侧饱和平台。"
DEMO_NAME="合成执行器示例（非实测）"
RUN_LOCK=threading.BoundedSemaphore(1)
ROLES=("TRAIN","VALIDATION","CALIBRATION","PROBE")
ID=re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")


def _id(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise ValueError("场景或实验编号只允许1～64位字母、数字、点、横线或下划线")
    return value


def _num(value,name,low=-1e12,high=1e12):
    try:
        if isinstance(value,bool) or value is None or (isinstance(value,str) and not value.strip()):
            raise ValueError
        x=float(value)
        if not math.isfinite(x) or not low<=x<=high:raise ValueError
        return x
    except (ValueError,TypeError,OverflowError):
        raise ValueError("CSV 数值无效或超限："+name)


def _int(value,name,lo,hi):
    v=_num(value,name,lo,hi)
    if v!=int(v):raise ValueError("必须为整数："+name)
    return int(v)


def _same_dt(t,dt):
    if len(t)<32 or len(t)>512:raise ValueError("每组仿真场景或候选曲线需要32～512个采样点")
    steps=[b-a for a,b in zip(t,t[1:])]
    if any(s<=0 for s in steps):raise ValueError("同组时间必须严格递增，系统不会自动排序")
    step=median(steps)
    if any(abs(s-step)>max(1e-9,abs(step)*1e-4) for s in steps):
        raise ValueError("所有场景必须均匀采样")
    if dt is not None and abs(step-dt)>max(1e-9,abs(dt)*1e-4):
        raise ValueError("训练、验证、校准和候选曲线采样间隔必须一致")
    return step if dt is None else dt


def parse_csv(raw,driver,response,delay,budget):
    if not isinstance(raw,str) or not raw.strip() or len(raw.encode("utf-8"))>MAX_CSV_BYTES or "\x00" in raw:
        raise ValueError("请选择非空且不超过1.5 MB的UTF-8 CSV回放")
    rows=csv.reader(io.StringIO(raw.lstrip("\ufeff"),newline=""),strict=True)
    try:
        if tuple(next(rows,[]))!=COLUMNS:
            raise ValueError("CSV 表头不符合模板；不得包含标签、真值或其他额外列")
        groups={};seen_scenarios=set();seen_experiments=set()
        expected=(driver["name"],driver["unit"],response["name"],response["unit"])
        for index,cells in enumerate(rows,2):
            if index>MAX_ROWS+1:raise ValueError("CSV 采样点数量超限")
            if len(cells)!=len(COLUMNS):raise ValueError("CSV 第"+str(index)+"行字段数不符")
            row=dict(zip(COLUMNS,[v.strip() for v in cells]))
            if tuple(row[k] for k in COLUMNS[-4:])!=expected:
                raise ValueError("CSV 参量名称、方向或单位与已审核参量对不一致")
            role=row["role"];sid=row["scenario_id"];eid=row["experiment_id"]
            if role not in ROLES or row["sweep_direction"] not in ("INCREASING","DECREASING"):
                raise ValueError("CSV 角色或升降程声明无效")
            if role in ("TRAIN","VALIDATION"):
                _id(sid)
                if eid or any(row[k] for k in ("initial_input","initial_output","repeats","unit_cost")):
                    raise ValueError("训练/验证行不应填写实验编号、初始状态或实验成本")
                key=(role,sid)
            else:
                _id(eid)
                if role=="CALIBRATION":_id(sid)
                elif sid or row["output"]:raise ValueError("前瞻候选不得填写已观测输出或校准场景编号")
                key=(role,eid)
            fields=tuple(row[k] for k in ("scenario_id","experiment_id","sweep_direction","initial_input","initial_output","repeats","unit_cost"))
            if key not in groups:
                if sid:
                    if sid in seen_scenarios:raise ValueError("训练、验证、校准场景编号必须完全隔离")
                    seen_scenarios.add(sid)
                if eid:
                    if eid in seen_experiments:raise ValueError("校准与候选实验编号必须唯一")
                    seen_experiments.add(eid)
                groups[key]={"role":role,"fields":fields,"time":[],"input":[],"output":[]}
            g=groups[key]
            if g["fields"]!=fields:raise ValueError("同组场景方向、初始状态及成本必须一致")
            if len(g["time"])>=512:raise ValueError("单个场景采样点超过512")
            g["time"].append(_num(row["time_s"],"time_s"))
            g["input"].append(_num(row["input"],"input"))
            if role!="PROBE":g["output"].append(_num(row["output"],"output"))
    except csv.Error as exc:
        raise ValueError("CSV 结构不完整，请另存为UTF-8 CSV") from exc
    train=[];validation=[];experiments=[];dt=None;summary=[]
    for g in groups.values():
        role=g["role"];sid,eid,direction,iu,iy,repeats,cost=g["fields"]
        dt=_same_dt(g["time"],dt)
        if role in ("TRAIN","VALIDATION"):
            seq={"sequence_id":sid,"scenario_id":sid,
                 "role":"TRAIN_NORMAL_SIMULATION" if role=="TRAIN" else "VALIDATION_NORMAL_SIMULATION",
                 "sweep_direction":direction,"time_s":g["time"],"input":g["input"],"output":g["output"]}
            (train if role=="TRAIN" else validation).append(seq)
        else:
            exp={"experiment_id":eid,"input_profile":g["input"],"sweep_direction":direction,
                 "initial_input":_num(iu,"initial_input"),"initial_output":_num(iy,"initial_output"),
                 "repeats":_int(repeats,"repeats",1,8),"unit_cost":_num(cost,"unit_cost",1e-6,1e6),
                 "execution_mode":"OFFLINE_REPLAY" if role=="CALIBRATION" else "SIMULATION",
                 "safety_eligible":True}
            if role=="CALIBRATION":
                exp.update(observed_output=g["output"],scenario_id=sid,observation_role="SIMULATION_REPLAY_CALIBRATION")
            experiments.append(exp)
        summary.append({"role":role,"id":eid or sid,"scenario_id":sid or None,"direction":direction,
                        "samples":len(g["time"]),"input_min":min(g["input"]),"input_max":max(g["input"]),
                        "output_min":min(g["output"]) if g["output"] else None,
                        "output_max":max(g["output"]) if g["output"] else None,
                        "cost":experiments[-1]["repeats"]*experiments[-1]["unit_cost"] if eid else None})
    replay={"source":"OPERATOR_DECLARED_SIMULATION_REPLAY","truth_quarantine":dict(discovery.Q),
            "driver":driver,"response":response,"training_sequences":train,"validation_sequences":validation,
            "experiments":experiments,"max_delay_samples":delay,"remaining_budget":budget}
    return replay,summary,dt


def demo_csv():
    path=Path(__file__).resolve().parents[2]/"web/visualization/model-portfolio-synthetic-example.json"
    original=discovery.decode(path.read_bytes())
    out=io.StringIO(newline="");writer=csv.writer(out,lineterminator="\n")
    writer.writerow(COLUMNS)
    pair=("command_u","V","response_y","N")
    for key,role in (("training_sequences","TRAIN"),("validation_sequences","VALIDATION")):
        for seq in original[key]:
            for t,u,y in zip(seq["time_s"],seq["input"],seq["output"]):
                writer.writerow((role,seq["scenario_id"],"",seq["sweep_direction"],t,u,y,"","","","",*pair))
    dt=original["training_sequences"][0]["time_s"][1]-original["training_sequences"][0]["time_s"][0]
    for exp in original["experiments"]:
        role="CALIBRATION" if "observed_output" in exp else "PROBE"
        for i,u in enumerate(exp["input_profile"]):
            y=exp["observed_output"][i] if role=="CALIBRATION" else ""
            writer.writerow((role,exp.get("scenario_id",""),exp["experiment_id"],exp["sweep_direction"],
                             i*dt,u,y,exp["initial_input"],exp["initial_output"],exp["repeats"],exp["unit_cost"],*pair))
    return out.getvalue()


def sample_file(request):
    if (not isinstance(request,dict) or set(request)!={"schema"}
        or request["schema"]!="AAS-WORKBENCH-SYNTHETIC-CSV-REQUEST/1"):
        raise ValueError("合成示例下载请求无效")
    raw=demo_csv()
    return {"schema":"AAS-WORKBENCH-SYNTHETIC-CSV/1","data_mode":"SYNTHETIC_DEMO",
            "filename":"synthetic-replay-not-measured.csv","csv_text":raw,
            "csv_sha256":hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "source_independently_verified":False,"physical_truth_verified":False,
            "generation_calls":0,"provider_calls":0,"execution_authorized":False}


def _provider_available(root):
    path=Path(os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT") or Path(root)/"runtime/diagnostic_discovery")
    executable=Path(os.environ.get("AAS_DESIGN_PYTHON") or sys.executable)
    try:
        discovery._source_bytes(path)
        return executable.is_file() and (bool(os.environ.get("AAS_DESIGN_PYTHON")) or sys.version_info>=(3,11))
    except (ValueError,OSError,KeyError,TypeError):
        return False


def _prepare(root,request):
    if not isinstance(request,dict) or set(request)!=FIELDS or request["schema"]!=SCHEMA or request["data_authorized"] is not True:
        raise ValueError("请确认回放资料使用授权、独立场景与安全候选声明")
    if type(request["max_delay_samples"]) is not int or not 1<=request["max_delay_samples"]<=3:
        raise ValueError("最大整数时延只能为1～3个采样间隔")
    if type(request["remaining_budget"]) not in (int,float):
        raise ValueError("请输入非负数值预算")
    budget=_num(request["remaining_budget"],"remaining_budget",0,1e6)
    rr=request["review_request"]
    reviewed=w.review(rr)
    if reviewed["binding_sha256"]!=request["reviewed_plan_sha256"] or reviewed["binding"]["action"]!="COMPARE":
        raise ValueError("请先审核并选择竞争机理比较；规划已经变化时必须重新审核")
    handoff=reviewed["competition_handoff"]
    if not handoff or handoff["competition_result"]["status"]!="REVIEW_REQUIRED" or not handoff["competition_result"]["numerical_adapter_available"]:
        raise ValueError("当前仅支持同一参量对的一阶动态滞后与静态双侧饱和联合规划")
    cp=handoff["competition_result"]
    driver=reviewed["group"]["driver"];response=reviewed["group"]["response"]
    mode=request["data_mode"]
    if mode=="SYNTHETIC_DEMO":
        if request["csv_text"]!="" or rr["metadata"]["equipment"]!=DEMO_NAME or rr["document"]!=DEMO_DOCUMENT or (
            driver["name"],driver["unit"],response["name"],response["unit"])!=("command_u","V","response_y","N"):
            raise ValueError("合成回放只能用于原始合成执行器示例，不可作为实际设备证据")
        raw=demo_csv()
    elif mode=="USER_DECLARED_SIMULATION":
        raw=request["csv_text"]
    else:raise ValueError("请选择仿真回放来源")
    replay,scenes,dt=parse_csv(raw,driver,response,request["max_delay_samples"],budget)
    numerical=c._portfolio_request(cp,replay)
    by_family=c.portfolio._validate_top(numerical)
    lag_req,sat_req=c.portfolio._subrequests(numerical,by_family)
    c.portfolio.lagged._validate(lag_req);c.portfolio.saturation._validate(sat_req)
    binding={"schema":PREVIEW,"reviewed_plan_sha256":reviewed["binding_sha256"],
             "competition_binding_sha256":cp["binding_sha256"],"data_mode":mode,
             "csv_sha256":hashlib.sha256(raw.encode("utf-8")).hexdigest(),"replay_sha256":planner.digest(replay)}
    counts={role:sum(s["role"]==role for s in scenes) for role in ROLES}
    ready=_provider_available(root)
    preview={"schema":PREVIEW,"status":"READY_FOR_OPERATOR_REVIEW","binding":binding,
             "binding_sha256":planner.digest(binding),"counts":counts,"sampling_interval_s":dt,
             "driver":driver,"response":response,"max_delay_samples":request["max_delay_samples"],
             "remaining_budget":budget,"scenes":scenes,
             "budget_eligible_probes":sum(s["role"]=="PROBE" and s["cost"]<=budget for s in scenes),
             "runtime_files_available":ready,
             "data_mode":mode,"source_independently_verified":False,"fit_performed":False,
             "provider_calls":0,"generation_calls":0,"execution_authorized":False,"physical_truth_verified":False}
    return preview,replay,reviewed,cp


def preview(root,request):
    return _prepare(root,request)[0]


def run(root,request):
    if not isinstance(request,dict) or set(request)!=FIELDS|{"reviewed_preview_sha256","operator_review_confirmed"} or request["operator_review_confirmed"] is not True:
        raise ValueError("请先确认回放预检、数据来源、候选曲线及预算")
    body={k:request[k] for k in FIELDS}
    pre,replay,reviewed,cp=_prepare(root,body)
    if request["reviewed_preview_sha256"]!=pre["binding_sha256"]:
        raise ValueError("回放内容、来源、参量或预算已经改变；请重新预检审核")
    if not pre["runtime_files_available"]:
        raise ValueError("缺少已校验的DOR/ISGN离线数值组件或Python 3.11运行环境")
    if not RUN_LOCK.acquire(blocking=False):raise ValueError("已有离线证据规划任务正在计算")
    try:
        rr=body["review_request"]
        result=c.run(root,{"schema":c.RUN_SCHEMA,"document":rr["document"],"authorized":True,"metadata":rr["metadata"],
                          "operator_review_confirmed":True,"reviewed_binding_sha256":cp["binding_sha256"],
                          "reviewed_replay_sha256":pre["binding"]["replay_sha256"],"replay":replay})
    finally:RUN_LOCK.release()
    if (result.get("execution_authorized") is not False or result.get("generation_calls")!=0
        or result.get("binding",{}).get("replay_sha256")!=pre["binding"]["replay_sha256"]):
        raise ValueError("数值规划返回回执与审核不一致")
    binding={"schema":RESULT,"reviewed_plan_sha256":reviewed["binding_sha256"],
             "reviewed_preview_sha256":pre["binding_sha256"],"numerical_result_sha256":planner.digest(result),
             "data_mode":pre["data_mode"]}
    return {"schema":RESULT,"status":result["status"],"binding":binding,"binding_sha256":planner.digest(binding),
            "preview":pre,"numerical_result":result,"provider_calls":result["provider_calls"],
            "generation_calls":0,"input_tokens":0,"output_tokens":0,"execution_authorized":False,
            "physical_truth_verified":False,"source_independently_verified":False,
            "diagnosis_claim_allowed":False,"production_qualified":False}
