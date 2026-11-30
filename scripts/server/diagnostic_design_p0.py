"""Zero-code design P0: bounded input audit and immutable chronological data plan.

Reuses the local AAS CSV workspace DB. No fitting, imputation, physical inference,
external model calls, historical telemetry writes or commands to equipment.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import statistics
import uuid
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from scripts.server.csv_format import resolve_csv_format
from scripts.server import v2_user_csv_workspace as workspace

MAX_BYTES = 8_000_000
MAX_ROWS = 50_000
MAX_COLS = 66
MAX_EXPANDED = 32_000_000
MAX_CELL = 2048
MIN_ROLE_ROWS = 20
SCHEMA = 'AAS-DIAGNOSTIC-DESIGN-P0/1'
ROLES = ('train', 'calibration', 'validation', 'final')
ROLE_NAMES = {'train':'训练','calibration':'校准','validation':'开发验证','final':'最终留出'}
MISSING = frozenset(('', 'na', 'n/a', 'null', 'none', 'nan'))
_ID = re.compile(r'^[0-9a-f]{32}$')
# Explicit confirmation is still mandatory: names cannot prove observability.
_RESERVED = re.compile(r'(^|[_.\s-])(label|labels|truth|fault|failure|target|split|role|class|classid|id|seed|severity|event|scenario|time|timestamp|frame|anomaly|injection|health_status|applied_torque|capacity|effective_torque)([_.\s-]|$)', re.I)

def _sha(raw):
    return hashlib.sha256(raw).hexdigest()

def _digest(value):
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8'))

def _filename(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 200 or name != name.strip() or any(c in name for c in ('/', '\\', ':', '\x00')) or any(ord(c)<32 for c in name):
        raise ValueError('文件名无效')
    ext = Path(name).suffix.lower()
    if ext not in ('.csv', '.xlsx'):
        raise ValueError('请选择 CSV 或 Excel .xlsx 文件；旧版 .xls 请先另存为 .xlsx')
    return ext

def _reserved(name):
    compact=re.sub(r'[^a-z0-9]', '', name.casefold())
    return bool(_RESERVED.search(name) or compact in ('faultlabel','groundtruth','truelabel','faultid','eventid','scenarioid','pairseed','faultseverity','failuretime','timestamp','actualappliedtorque') or any(x in name for x in ('故障标签','异常标签','真值','注入参数','数据角色','未来值','实际施加力矩')))

def _header(cells):
    h = [str(x).strip() if x is not None else '' for x in cells]
    if not 2 <= len(h) <= MAX_COLS or any(not x or len(x)>128 or any(ord(c)<32 for c in x) for x in h) or len({x.casefold() for x in h})!=len(h):
        raise ValueError('表头须为 2～66 个非空、唯一的参量名称')
    return h

def _cell(value):
    if value is None:
        return ''
    if isinstance(value, datetime):
        value=value.isoformat()
    if isinstance(value, bool):
        value='true' if value else 'false'
    s=str(value).strip()
    if len(s)>MAX_CELL or '\x00' in s:
        raise ValueError('存在超长或无效单元格')
    return s

def _rows(iterator):
    try:
        header=_header(next(iterator))
    except StopIteration as exc:
        raise ValueError('文件缺少表头') from exc
    result=[]; total=0
    for i,row in enumerate(iterator,2):
        if len(result)>=MAX_ROWS:
            raise ValueError('超过 50000 行，请使用较短的连续历史时段')
        if len(row)!=len(header):
            raise ValueError('第 {} 行列数不一致，请核对源文件'.format(i))
        values=[_cell(v) for v in row]
        total+=sum(len(v.encode('utf-8'))+1 for v in values)
        if total>MAX_EXPANDED:
            raise ValueError('展开后的遥测文本超过 32 MB，请缩小数据文件')
        result.append(values)
    if len(result)<2:
        raise ValueError('至少需要两行遥测')
    return header,result

def _excel(raw,sheet):
    # Check archive before handing it to the read-only spreadsheet parser.
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members=archive.infolist()
            if len(members)>2048 or sum(m.file_size for m in members)>MAX_EXPANDED:
                raise ValueError('Excel 解压体积超限，请缩小工作簿')
            names=set()
            for m in members:
                name=m.filename.replace('\\','/')
                if name in names or name.startswith('/') or '..' in name.split('/') or m.flag_bits&1 or m.file_size>MAX_EXPANDED or (m.file_size>1_000_000 and m.file_size>max(m.compress_size,1)*1000):
                    raise ValueError('Excel 包结构不安全或压缩比过高')
                if 'vbaproject' in name.lower() or 'externallinks/' in name.lower():
                    raise ValueError('不接受宏或外部工作簿引用')
                names.add(name)
        # Optional dependency for old offline seed; always fail closed when absent.
        import defusedxml
        import openpyxl
        from openpyxl.xml import DEFUSEDXML
        if not DEFUSEDXML:
            raise ValueError('Excel 安全解析依赖未启用，请使用 CSV')
        book=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    except ImportError as exc:
        raise ValueError('当前安装缺少 Excel 安全解析依赖，请使用 CSV 或新版依赖包') from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('Excel 工作簿无法读取，请另存为普通 .xlsx') from exc
    try:
        sheets=list(book.sheetnames)
        if not sheets or len(sheets)>64:
            raise ValueError('Excel 工作表数量不符合要求')
        if not sheet and len(sheets)>1:
            return None,None,{'format':'xlsx','sheets':sheets,'sheet':None}
        chosen=sheet or sheets[0]
        if chosen not in sheets:
            raise ValueError('请选择存在的工作表')
        ws=book[chosen]
        ws.reset_dimensions()
        def records():
            for row in ws.iter_rows():
                if len(row)>MAX_COLS:
                    raise ValueError('Excel 列数超过 66')
                if any(c.data_type in ('f','e') for c in row):
                    raise ValueError('Excel 包含公式或错误单元格，请先复制为数值后再导入')
                yield [c.value for c in row]
        h,r=_rows(iter(records()))
        return h,r,{'format':'xlsx','sheets':sheets,'sheet':chosen}
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('Excel 表格结构无法读取') from exc
    finally:
        book.close()

def _load(raw,filename,options):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:
        raise ValueError('文件必须在 1 字节至 8 MB 以内')
    if not isinstance(options,dict):
        raise ValueError('文件解析设置无效')
    ext=_filename(filename)
    if ext=='.xlsx':
        h,r,fmt=_excel(raw,options.get('sheet'))
    else:
        text,enc,delim=resolve_csv_format(raw,options.get('encoding','auto'),options.get('delimiter','auto'),max_output_bytes=MAX_BYTES)
        try:
            h,r=_rows(csv.reader(io.StringIO(text,newline=''),delimiter=delim,strict=True))
        except csv.Error as exc:
            raise ValueError('CSV 引号或字段格式无效') from exc
        fmt={'format':'csv','encoding':enc,'delimiter':delim}
    return h,r,fmt

def _missing(value):
    return value.casefold() in MISSING

def _number(value):
    try:
        return math.isfinite(float(value))
    except (TypeError,ValueError,OverflowError):
        return False

def _stats(header,rows):
    result=[]
    for i,name in enumerate(header):
        missing=valid=invalid=0
        for row in rows:
            v=row[i]
            if _missing(v):missing+=1
            elif _number(v):valid+=1
            else:invalid+=1
        result.append({'name':name,'finite':valid,'missing':missing,'non_numeric':invalid,
            'suggested_observation':valid>0 and invalid==0 and not _reserved(name)})
    return result

def inspect(raw,filename,options):
    h,r,fmt=_load(raw,filename,options)
    out={'source_sha256':_sha(raw),'size_bytes':len(raw),'filename':filename,'format':fmt}
    if h is None:
        return {**out,'status':'SELECT_SHEET'}
    cols=_stats(h,r)
    time_names={'time_s','time_ms','timestamp','time','utc','时间','时间戳','时间(s)','时间（s）','采样时间'}
    return {**out,'status':'INSPECTED','rows':len(r),'columns':cols,
        'time_candidates':[x for x in h if x.casefold() in time_names],
        'label_candidates':[x for x in h if x.casefold() in ('label','fault_label','anomaly','异常标签','故障标签')],
        'preview':[dict(zip(h,row)) for row in r[:5]]}

def _offset(value):
    if value=='UTC':
        return timezone.utc
    if not isinstance(value,str) or not re.fullmatch(r'[+-](0\d|1[0-4]):[0-5]\d',value):
        raise ValueError('无时区的日期时间必须明确选择 UTC 或 ±HH:MM 时区')
    h,m=int(value[1:3]),int(value[4:])
    if h==14 and m:
        raise ValueError('时区偏移无效')
    return timezone(timedelta(minutes=(h*60+m)*(1 if value[0]=='+' else -1)))

def _clock(values,mode,offset):
    ts=[]
    for idx,v in enumerate(values,1):
        try:
            if mode in ('seconds','milliseconds'):
                a=float(v)/(1000 if mode=='milliseconds' else 1)
            elif mode=='iso8601':
                # Require a date and a time; do not accept date-only midnight.
                if not re.match(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}',v):
                    raise ValueError('日期时间格式无效')
                d=datetime.fromisoformat(v.replace('Z','+00:00'))
                if d.tzinfo is None:
                    d=d.replace(tzinfo=_offset(offset))
                a=d.timestamp()
            else:
                raise ValueError('请选择时间单位')
            if not math.isfinite(a) or abs(a)>1e12:
                raise ValueError('时间值无效')
        except (ValueError,OverflowError,OSError) as exc:
            raise ValueError('第 {} 个采样时间无效：{}'.format(idx,str(exc))) from exc
        ts.append(a)
    if any(a>=b for a,b in zip(ts,ts[1:])):
        raise ValueError('时间必须严格递增：发现重复、乱序或精度不足；系统不会自动排序')
    return ts

def _bounded_text(config,key,limit):
    v=config.get(key)
    if not isinstance(v,str) or not v.strip() or len(v)>limit:
        raise ValueError('请填写 {}'.format({'equipment':'设备标识','goal':'检测需求','mechanism':'机理说明'}[key]))
    return v.strip()

def _label(v):
    if _missing(v) or v in ('unknown','UNKNOWN','未知'):
        return None
    if v in ('0','0.0'):
        return 0
    if v in ('1','1.0'):
        return 1
    raise ValueError('标签列只接受 0（正常）、1（异常）或空白/未知')

def _confirmed_relation(value,features):
    if value is None:return None
    if not isinstance(value,dict) or set(value)!={'kind','response','driver','confirmed'} or value['confirmed'] is not True:
        raise ValueError('请明确确认设备机理关系')
    units={f['name']:f['unit'].strip() for f in features}
    kind,y,x=value['kind'],value['response'],value['driver']
    if not isinstance(y,str) or not isinstance(x,str) or kind not in ('tracking_difference','affine_response') or y==x or y not in units or x not in units:
        raise ValueError('机理关系必须使用两个已选且不同的实际可观测参量')
    if any(units[k].casefold() in ('未知','unknown','unverified','未确认') for k in (x,y)):
        raise ValueError('请确认机理关系的工程单位')
    if kind=='tracking_difference' and units[y]!=units[x]:
        raise ValueError('跟踪误差要求相同工程单位，请先统一单位')
    return {'kind':kind,'response':y,'driver':x,'response_unit':units[y],'driver_unit':units[x],'confirmed':True}

def audit(raw,filename,request,root=None):
    if not isinstance(request,dict) or not isinstance(request.get('config'),dict):
        raise ValueError('请先确认数据列、机理及时间设置')
    config=request['config']
    if request.get('source_sha256')!=_sha(raw):
        raise ValueError('文件与检查时不一致，请重新上传检查')
    h,r,fmt=_load(raw,filename,request.get('format',{}))
    if h is None:raise ValueError('请选择具体工作表')
    equip=_bounded_text(config,'equipment',120)
    goal=_bounded_text(config,'goal',1200)
    mechanism=_bounded_text(config,'mechanism',2400)
    tcol=config.get('time_column');mode=config.get('time_mode');offset=config.get('timezone','')
    if not isinstance(offset,str) or len(offset)>6:
        raise ValueError('时区设置无效')
    label=config.get('label_column') or None
    context=config.get('context_column') or None
    if tcol not in h or mode not in ('seconds','milliseconds','iso8601'):
        raise ValueError('请选择真实时间列及单位')
    if any(x is not None and x not in h for x in (label,context)) or len({x for x in (tcol,label,context) if x is not None})!=sum(x is not None for x in (tcol,label,context)):
        raise ValueError('时间、标签和工况列不得冲突')
    features=config.get('observations')
    if not isinstance(features,list) or not 1<=len(features)<=64 or any(not isinstance(x,dict) or set(x)!={'name','unit'} or not isinstance(x['name'],str) or not isinstance(x['unit'],str) or not x['unit'].strip() or len(x['unit'])>40 for x in features):
        raise ValueError('请至少确认一个可观测参量及单位（不清楚可填未知）')
    names=[x['name'] for x in features]
    if len(set(names))!=len(names) or any(n not in h or n in (tcol,label,context) or _reserved(n) for n in names):
        raise ValueError('观测列包含重复、标签、工况、时间或保留真值字段')
    relation=_confirmed_relation(config.get('relation'),features)
    from scripts.server import diagnostic_mechanism_planner as planner
    provenance=planner.bind_approval(config,relation)
    # User explicitly confirms all selected signals are available at decision time.
    if config.get('observable_confirmed') is not True:
        raise ValueError('请确认所选参量均为检测时实际可获取的遥测，不含未来信息或仿真真值')
    gap=config.get('embargo_seconds')
    if type(gap) not in (int,float) or not math.isfinite(gap) or not 0<gap<=31*86400:
        raise ValueError('请输入正的时间隔离间隔（秒）')
    ix=h.index(tcol);time_values=[x[ix] for x in r];ts=_clock(time_values,mode,offset)
    step=[b-a for a,b in zip(ts,ts[1:])];median=statistics.median(step)
    cols={x['name']:x for x in _stats(h,r)}
    blockers=[]; warnings=[]
    for name in names:
        q=cols[name]
        if q['missing'] or q['non_numeric']:
            blockers.append('{}：缺测 {}，非数值/非有限 {}。请先处理或取消选用。'.format(name,q['missing'],q['non_numeric']))
    if any(x['unit'].strip()=='未知' for x in features):
        warnings.append('存在未确认单位，不能据此认证物理量关系或物理残差。')
    if max(step)>3*median:
        warnings.append('存在较长采样间隔；后续时序模型须另行审查，不能假定等间隔采样。')
    labels=[_label(row[h.index(label)]) for row in r] if label else [None]*len(r)
    n=len(r);bounds=[0,n*50//100,n*70//100,n*85//100,n]
    ranges=[];prev_end=None;removed=0;ctx_seen=set()
    for i,role in enumerate(ROLES):
        a,b=bounds[i],bounds[i+1]
        initial=a
        if prev_end is not None:
            while a<b and ts[a]-prev_end<=gap:
                a+=1
        removed+=a-initial
        count=b-a; lab=labels[a:b]
        item={'role':role,'row_start':a+1 if count else None,'row_end':b if count else None,
              'rows':count,'start_time':time_values[a] if count else None,'end_time':time_values[b-1] if count else None,
              'normal':lab.count(0),'abnormal':lab.count(1),'unknown':lab.count(None),'embargo_excluded':a-initial}
        if count<MIN_ROLE_ROWS:
            blockers.append('{}：隔离后仅 {} 行，至少需要 {} 行（仅为初步数据检查，不代表独立样本数）。'.format(ROLE_NAMES[role],count,MIN_ROLE_ROWS))
        if role in ('train','calibration') and label and (item['abnormal'] or item['unknown']):
            blockers.append('{}含异常或未知标签，正常学习/校准数据不合格。请准备可信正常的早期时段。'.format(ROLE_NAMES[role]))
        if context and count:
            vals={row[h.index(context)] for row in r[a:b]}
            item['context_count']=len(vals)
            if role=='train':ctx_seen=vals
            else:
                item['unseen_context_count']=len(vals-ctx_seen)
                if vals-ctx_seen:warnings.append('{}出现训练未覆盖工况，后续需限制适用范围。'.format(ROLE_NAMES[role]))
        if count:prev_end=ts[b-1]
        ranges.append(item)
    if not label:
        warnings.append('无真值标签。需人工确认训练和校准时段可信正常；后续只能评价正常参考和无标签推理，不能报告实测漏诊率。')
    elif any(x['unknown'] for x in ranges[2:]):
        warnings.append('验证或最终留出含未知标签，不能将其当作正常或计算完整漏诊率。')
    if label:
        for item in ranges[2:]:
            title=ROLE_NAMES[item['role']]
            if item['normal']==0:
                warnings.append(title+'缺少已标注正常样本，不能验证该时段的误报率。')
            if item['abnormal']==0:
                warnings.append(title+'缺少已标注异常样本，不能验证该时段的漏报率或异常召回。')
    clean_config={'equipment':equip,'goal':goal,'mechanism':mechanism,'time_column':tcol,'time_mode':mode,
        'timezone':offset if mode=='iso8601' else '', 'label_column':label,'context_column':context,
        'observations':[{'name':x['name'],'unit':x['unit'].strip()} for x in features],
        'embargo_seconds':float(gap),'observable_confirmed':True}
    if provenance is not None:
        clean_config['planner_provenance']=provenance
    if relation is not None:
        clean_config['relation']=relation
        warnings.append('已确认同时刻参量关系；只在训练数据上拟合经验响应参数，不据此认证物理定律。')
    plan={'schema':SCHEMA,'task':'ANOMALY_DETECTION','source':{'filename':filename,'sha256':_sha(raw),'size_bytes':len(raw),'format':fmt},
        'config':clean_config,'scope':'same_equipment_future_chronological','data_origin':'USER_DECLARED_UNVERIFIED',
        'source_rows':n,'role_rows':ranges,'excluded_embargo_rows':removed,
        'sampling_interval_s':{'median':median,'min':min(step),'max':max(step)},
        'quality':[cols[name] for name in names],'blockers':blockers,'warnings':warnings,
        'mechanism_status':'OPERATOR_CONFIRMED_RELATION' if relation else 'USER_TEXT_NOT_COMPILED','label_policy':'binary_0_1_unknown',
        'training_started':False,'model_qualified':False,'final_not_scored':True,
        'historical_database_touched':False}
    if 'workbench_project' in request:
        from scripts.server.diagnostic_workbench_detection import bind_inputs
        if root is None:
            raise ValueError('无法核对机理项目来源')
        plan['workbench_project'] = bind_inputs(root, request['workbench_project'], clean_config)
    return {'status':'BLOCKED' if blockers else 'REVIEW_REQUIRED','plan':plan,'plan_sha256':_digest(plan)}

def _db(root,create=False):
    path=workspace.initialize(root) if create else workspace.database_path(root)
    if not path.is_file():
        return None
    conn=sqlite3.connect(path,timeout=30)
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    if create:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS diagnostic_design_sources(
            sha256 TEXT PRIMARY KEY, raw_bytes BLOB NOT NULL, size_bytes INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS diagnostic_design_projects(
            id TEXT PRIMARY KEY, plan_sha256 TEXT UNIQUE NOT NULL,
            source_sha256 TEXT NOT NULL REFERENCES diagnostic_design_sources(sha256) ON DELETE RESTRICT,
            plan_json TEXT NOT NULL, created_utc TEXT NOT NULL);
        ''')
    elif not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='diagnostic_design_projects'").fetchone():
        conn.close();return None
    return conn

def freeze(root,raw,filename,request):
    result=audit(raw,filename,request,root=root)
    if result['status']=='BLOCKED':
        raise ValueError('数据审查未通过，不能冻结')
    if request.get('plan_sha256')!=result['plan_sha256']:
        raise ValueError('配置或数据已变化，请重新审查')
    if request.get('normal_confirmed') is not True:
        raise ValueError('请确认训练和校准时段属于可信正常状态')
    plan={**result['plan'],'normal_confirmed_by_operator':True,'status':'FROZEN_INPUTS_P0'}
    digest=_digest(plan)
    with closing(_db(root,True)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        old=db.execute('SELECT id FROM diagnostic_design_projects WHERE plan_sha256=?',(digest,)).fetchone()
        if old:project_id=old['id']
        else:
            db.execute('INSERT OR IGNORE INTO diagnostic_design_sources VALUES(?,?,?)',(_sha(raw),raw,len(raw)))
            stored=db.execute('SELECT raw_bytes,size_bytes FROM diagnostic_design_sources WHERE sha256=?',(_sha(raw),)).fetchone()
            if stored['size_bytes']!=len(raw) or _sha(stored['raw_bytes'])!=_sha(raw):
                raise ValueError('已保存原始数据的完整性异常')
            project_id=uuid.uuid4().hex
            db.execute('INSERT INTO diagnostic_design_projects VALUES(?,?,?,?,?)',
                       (project_id,digest,_sha(raw),json.dumps(plan,ensure_ascii=False,allow_nan=False),datetime.now(timezone.utc).isoformat()))
    return get_project(root,project_id)

def list_projects(root):
    conn=_db(root)
    if conn is None:return {'projects':[]}
    with closing(conn) as db:
        rows=db.execute('SELECT id,plan_sha256,plan_json,created_utc FROM diagnostic_design_projects ORDER BY created_utc DESC LIMIT 100').fetchall()
    return {'projects':[{'id':r['id'],'plan_sha256':r['plan_sha256'],'created_utc':r['created_utc'],
        'equipment':json.loads(r['plan_json'])['config']['equipment'],'filename':json.loads(r['plan_json'])['source']['filename']} for r in rows]}

def _project_id(project_id):
    if not isinstance(project_id,str) or not _ID.fullmatch(project_id):
        raise ValueError('项目编号无效')

def get_project(root,project_id):
    _project_id(project_id)
    conn=_db(root)
    if conn is None:raise KeyError('项目不存在')
    with closing(conn) as db:
        r=db.execute('''SELECT p.*,s.raw_bytes,s.size_bytes FROM diagnostic_design_projects p JOIN diagnostic_design_sources s ON p.source_sha256=s.sha256 WHERE p.id=?''',(project_id,)).fetchone()
    if r is None:raise KeyError('项目不存在')
    plan=json.loads(r['plan_json'])
    if _digest(plan)!=r['plan_sha256'] or _sha(r['raw_bytes'])!=r['source_sha256'] or plan['source']['sha256']!=r['source_sha256'] or len(r['raw_bytes'])!=r['size_bytes']:
        raise ValueError('项目完整性核验失败，请恢复可信备份')
    return {'id':r['id'],'plan_sha256':r['plan_sha256'],'created_utc':r['created_utc'],'status':'FROZEN_INPUTS_P0','plan':plan}

def delete_project(root,project_id,confirm):
    _project_id(project_id)
    if confirm is not True:raise ValueError('删除必须明确确认')
    conn=_db(root)
    if conn is None:raise KeyError('项目不存在')
    with closing(conn) as db, db:
        db.execute('BEGIN IMMEDIATE')
        r=db.execute('SELECT source_sha256 FROM diagnostic_design_projects WHERE id=?',(project_id,)).fetchone()
        if r is None:raise KeyError('项目不存在')
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='diagnostic_design_runs'").fetchone():
            run=db.execute('SELECT status FROM diagnostic_design_runs WHERE project_id=?',(project_id,)).fetchone()
            if run and run['status'] in ('running','completed'):
                raise ValueError('项目已有进行中或完成的设计实验，暂不允许删除；请保留报告')
            db.execute('DELETE FROM diagnostic_design_runs WHERE project_id=?',(project_id,))
        db.execute('DELETE FROM diagnostic_design_projects WHERE id=?',(project_id,))
        db.execute('DELETE FROM diagnostic_design_sources WHERE sha256=? AND NOT EXISTS (SELECT 1 FROM diagnostic_design_projects WHERE source_sha256=?)',(r['source_sha256'],r['source_sha256']))
    return {'deleted':True,'id':project_id}
