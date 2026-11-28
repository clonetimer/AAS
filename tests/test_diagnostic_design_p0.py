"""P0 data qualification uses only fixture telemetry; no model/flight claims."""
from __future__ import annotations
import base64
import hashlib
import io
import json
import sqlite3
from pathlib import Path
from urllib.request import Request, build_opener, HTTPCookieProcessor
from urllib.error import HTTPError
import pytest
from scripts.server import diagnostic_design_p0 as d
from scripts.server import v2_user_csv_workspace as ws
from tests.diagnostic_design_http_fixture import design_http_server

def csv_data(n=200, label=True, time_fn=str, value_fn=lambda i: str(i%17)):
    header='time_s,rw_speed,rw_temp,mode,ground_truth'+(',label' if label else '')
    rows=[]
    for i in range(n):
        rows.append(','.join([time_fn(i),value_fn(i),str(22+i%4),'pointing' if i<150 else 'maneuver',str(i>=150)]+([str(int(i>=150))] if label else [])))
    return (header+'\n'+'\n'.join(rows)+'\n').encode()

def request(raw,filename='flight.csv',fmt=None,label='label'):
    ins=d.inspect(raw,filename,fmt or {})
    return {'filename':filename,'format':ins['format'],'source_sha256':ins['source_sha256'],
            'config':{'equipment':'卫星A/飞轮1','goal':'区分机动和异常','mechanism':'转速受控制力矩影响；热响应具有滞后。',
            'time_column':'time_s','time_mode':'seconds','timezone':'','label_column':label,'context_column':'mode',
            'observations':[{'name':'rw_speed','unit':'rpm'},{'name':'rw_temp','unit':'°C'}],
            'observable_confirmed':True,'embargo_seconds':2}}

def test_csv_audit_freeze_reopen_delete_and_history_isolation(tmp_path):
    history=tmp_path/'datasets/aas_telemetry_v2.sqlite'
    history.parent.mkdir(parents=True);history.write_bytes(b'protected-history')
    raw=csv_data();req=request(raw)
    result=d.audit(raw,'flight.csv',req)
    assert result['status']=='REVIEW_REQUIRED'
    roles=result['plan']['role_rows']
    assert [r['rows'] for r in roles]==[100,38,28,28]
    assert [r['embargo_excluded'] for r in roles]==[0,2,2,2]
    assert sum(r['rows'] for r in roles)+result['plan']['excluded_embargo_rows']==200
    for a,b in zip(roles,roles[1:]):
        assert float(b['start_time'])-float(a['end_time'])>2
    assert result['plan']['training_started'] is False
    assert result['plan']['model_qualified'] is False
    assert result['plan']['mechanism_status']=='USER_TEXT_NOT_COMPILED'
    assert not ws.database_path(tmp_path).exists()
    with pytest.raises(ValueError,match='可信正常'):
        d.freeze(tmp_path,raw,'flight.csv',{**req,'plan_sha256':result['plan_sha256']})
    req.update(plan_sha256=result['plan_sha256'],normal_confirmed=True)
    p=d.freeze(tmp_path,raw,'flight.csv',req)
    assert p['status']=='FROZEN_INPUTS_P0' and p['plan']['normal_confirmed_by_operator']
    assert d.freeze(tmp_path,raw,'flight.csv',req)['id']==p['id']
    assert d.list_projects(tmp_path)['projects'][0]['id']==p['id']
    assert d.get_project(tmp_path,p['id'])==p
    assert ws.list_datasets(tmp_path)==[]
    with sqlite3.connect(ws.database_path(tmp_path)) as db:
        assert db.execute('SELECT COUNT(*) FROM v2_sources').fetchone()[0]==0
        assert db.execute('SELECT raw_bytes FROM diagnostic_design_sources').fetchone()[0]==raw
    assert history.read_bytes()==b'protected-history'
    with pytest.raises(ValueError):d.delete_project(tmp_path,p['id'],False)
    assert d.delete_project(tmp_path,p['id'],True)['deleted']
    assert not d.list_projects(tmp_path)['projects']
    with sqlite3.connect(ws.database_path(tmp_path)) as db:
        assert db.execute('SELECT COUNT(*) FROM diagnostic_design_sources').fetchone()[0]==0
    assert history.read_bytes()==b'protected-history'

def test_xlsx_selected_sheet_and_formula_rejected(tmp_path):
    from openpyxl import Workbook
    book=Workbook();sheet=book.active;sheet.title='飞轮历史'
    sheet.append(['time_s','rw_speed','rw_temp','mode','ground_truth','label'])
    for i in range(200):sheet.append([i,i%17,22+i%4,'pointing' if i<150 else 'maneuver',str(i>=150),int(i>=150)])
    book.create_sheet('备注').append(['说明','值'])
    buf=io.BytesIO();book.save(buf);raw=buf.getvalue()
    assert d.inspect(raw,'flight.xlsx',{})['status']=='SELECT_SHEET'
    fmt={'sheet':'飞轮历史'}
    req=request(raw,'flight.xlsx',fmt)
    a=d.audit(raw,'flight.xlsx',req)
    assert a['status']=='REVIEW_REQUIRED'
    assert a['plan']['source_rows']==200
    frozen=d.freeze(tmp_path,raw,'flight.xlsx',{**req,'plan_sha256':a['plan_sha256'],'normal_confirmed':True})
    assert frozen['plan']['source']['format']['sheet']=='飞轮历史'
    sheet['B2']='=1+1';buf=io.BytesIO();book.save(buf)
    with pytest.raises(ValueError,match='公式'):d.inspect(buf.getvalue(),'flight.xlsx',fmt)

def test_no_label_preserved_and_confirmed_normal_not_fabricated():
    raw=csv_data(label=False);req=request(raw,label='')
    a=d.audit(raw,'flight.csv',req)
    assert a['status']=='REVIEW_REQUIRED'
    assert all(r['unknown']==r['rows'] and r['normal']==0 for r in a['plan']['role_rows'])
    assert any('不能报告实测漏诊率' in v for v in a['plan']['warnings'])

@pytest.mark.parametrize('bad', [lambda i:str(i if i!=3 else 2),lambda i:str(i if i!=3 else 1),lambda i:'nan' if i==3 else str(i)])
def test_bad_time_rejected(bad):
    raw=csv_data(time_fn=bad)
    with pytest.raises(ValueError,match='时间'):d.audit(raw,'flight.csv',request(raw))

def test_time_unit_and_timezone_explicit():
    raw=csv_data(time_fn=lambda i:str(i*1000));req=request(raw)
    req['config']['time_mode']='milliseconds'
    assert d.audit(raw,'flight.csv',req)['plan']['sampling_interval_s']['median']==1
    from datetime import datetime,timedelta
    raw=csv_data(time_fn=lambda i:(datetime(2026,1,1)+timedelta(seconds=i)).isoformat());req=request(raw)
    req['config']['time_mode']='iso8601'
    with pytest.raises(ValueError,match='时区'):d.audit(raw,'flight.csv',req)
    req['config']['timezone']='+08:00'
    assert d.audit(raw,'flight.csv',req)['status']=='REVIEW_REQUIRED'

def test_invalid_measurements_labels_and_small_roles_block():
    raw=csv_data(value_fn=lambda i:'' if i==3 else str(i))
    a=d.audit(raw,'flight.csv',request(raw))
    assert a['status']=='BLOCKED' and any('缺测 1' in b for b in a['plan']['blockers'])
    raw=csv_data(90)
    a=d.audit(raw,'flight.csv',request(raw))
    assert a['status']=='BLOCKED'
    raw=csv_data().replace(b'0,0,22,pointing,False,0',b'0,0,22,pointing,False,1')
    assert d.audit(raw,'flight.csv',request(raw))['status']=='BLOCKED'

@pytest.mark.parametrize('name',['ground_truth','label','mode','time_s','faultLabel','故障标签'])
def test_truth_and_context_never_feature(name):
    raw=csv_data();req=request(raw);req['config']['observations']=[{'name':name,'unit':'未知'}]
    with pytest.raises(ValueError,match='观测列'):d.audit(raw,'flight.csv',req)

def test_source_and_plan_identity_fail_closed(tmp_path):
    raw=csv_data();req=request(raw)
    a=d.audit(raw,'flight.csv',req)
    with pytest.raises(ValueError,match='文件与检查'):
        d.audit(raw+b'\n','flight.csv',req)
    req.update(plan_sha256=a['plan_sha256'],normal_confirmed=True)
    req['config']['mechanism']='changed'
    with pytest.raises(ValueError,match='重新审查'):
        d.freeze(tmp_path,raw,'flight.csv',req)
    assert not ws.database_path(tmp_path).exists()

def test_persisted_source_corruption_detected(tmp_path):
    raw=csv_data();req=request(raw);a=d.audit(raw,'flight.csv',req)
    p=d.freeze(tmp_path,raw,'flight.csv',{**req,'plan_sha256':a['plan_sha256'],'normal_confirmed':True})
    with sqlite3.connect(ws.database_path(tmp_path)) as db:
        db.execute('UPDATE diagnostic_design_sources SET raw_bytes=?',(b'tampered',))
    with pytest.raises(ValueError,match='完整性'):
        d.get_project(tmp_path,p['id'])

def test_real_http_auth_origin_audit_freeze(tmp_path):
    raw=csv_data();req=request(raw)
    headers={'Content-Type':'application/octet-stream','X-AAS-Design-Metadata':base64.b64encode(json.dumps(req,ensure_ascii=False).encode()).decode()}
    with design_http_server(tmp_path) as (url,_):
        client=build_opener(HTTPCookieProcessor())
        def call(path,body=None,head=None):
            response=client.open(Request(url+path,data=body,headers=head or {}),timeout=20)
            with response:return json.load(response)
        with pytest.raises(HTTPError) as e:call('/api/v2/diagnostic-design/projects')
        assert e.value.code==401
        data=json.dumps({'username':'fixture-admin','password':'Fixture-password-123'}).encode()
        for action in ('setup','login'):
            assert call('/api/auth/'+action,data,{'Content-Type':'application/json'})['ok']
        with pytest.raises(HTTPError) as e:
            call('/api/v2/diagnostic-design/audit',raw,{**headers,'Origin':'https://untrusted.invalid'})
        assert e.value.code==403
        a=call('/api/v2/diagnostic-design/audit',raw,headers)
        assert a['status']=='REVIEW_REQUIRED'
        freeze={**req,'normal_confirmed':True,'plan_sha256':a['plan_sha256']}
        h={**headers,'X-AAS-Design-Metadata':base64.b64encode(json.dumps(freeze,ensure_ascii=False).encode()).decode()}
        p=call('/api/v2/diagnostic-design/freeze',raw,h)
        assert call('/api/v2/diagnostic-design/project?id='+p['id'])==p
        assert call('/api/v2/diagnostic-design/projects')['projects'][0]['id']==p['id']
        with pytest.raises(HTTPError) as e:call('/api/v2/diagnostic-design/project?id=../secret')
        assert e.value.code==400


def test_each_heldout_role_requires_class_support_for_rates():
    raw=csv_data();a=d.audit(raw,'flight.csv',request(raw))
    assert any('最终留出缺少已标注正常样本' in x for x in a['plan']['warnings'])
    assert any('开发验证出现训练未覆盖工况' in x for x in a['plan']['warnings'])
    raw=csv_data().replace(b',1\n',b',0\n');a=d.audit(raw,'flight.csv',request(raw))
    assert any('开发验证缺少已标注异常样本' in x for x in a['plan']['warnings'])
    assert any('最终留出缺少已标注异常样本' in x for x in a['plan']['warnings'])
