"""P1 actual pinned-provider execution and label/role firewall tests."""
from __future__ import annotations
import csv
import io
import json
import math
import os
import shutil
import sqlite3
import time
from pathlib import Path
from urllib.request import Request,build_opener,HTTPCookieProcessor
from urllib.error import HTTPError
import pytest
from scripts.server import diagnostic_design_p0 as p0,diagnostic_design_p1 as p1,diagnostic_design_worker as worker
from scripts.server import v2_user_csv_workspace as ws
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p0 import request

def fixture_csv(label=True,final_shift=0,unseen_cal=False):
    out=io.StringIO();w=csv.writer(out,lineterminator='\n')
    w.writerow(['time_s','rw_speed','rw_temp','mode','ground_truth']+(['label'] if label else []))
    for i in range(400):
        abnormal=int(i>=310)
        new_context=(325<=i<340) or (unseen_cal and 200<=i<280)
        shift=8*abnormal+(final_shift if i>=340 else 0)
        w.writerow([i,math.sin(i/7)+shift,25+math.cos(i/11)+shift,'maneuver' if new_context else 'pointing',str(abnormal)]+([abnormal] if label else []))
    return out.getvalue().encode()

def freeze(root,raw,label=True):
    q=request(raw,label='label' if label else '')
    a=p0.audit(raw,'flight.csv',q)
    assert a['status']=='REVIEW_REQUIRED',a
    return p0.freeze(root,raw,'flight.csv',{**q,'plan_sha256':a['plan_sha256'],'normal_confirmed':True})

def require_runtime():
    assert os.environ.get("AAS_DESIGN_PROVIDER_ROOT"),"actual provider bundle required for P1 CI"
    assert os.environ.get("AAS_DESIGN_PYTHON"),"actual independent interpreter required"
    worker.verify_runtime(Path(os.environ["AAS_DESIGN_PROVIDER_ROOT"]))

def wait(app,task,timeout=45):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        s=app.get_public_task_status(task)
        if s and s['status'] in ('completed','failed','cancelled','interrupted'):return s
        time.sleep(.1)
    raise AssertionError('task did not complete within fixture budget')

def test_payloads_omit_final_and_truth_and_ignore_final_values(tmp_path):
    a=freeze(tmp_path,fixture_csv());b=freeze(tmp_path,fixture_csv(final_shift=1000))
    _,x,y,_,_=p1._payloads(tmp_path,a['id']);_,z,yy,_,_=p1._payloads(tmp_path,b['id'])
    assert set(x)=={'train','calibration','validation'}
    assert x==z and y==yy
    assert [len(x[r]['rows']) for r in ('train','calibration','validation')]==[200,78,58]
    assert len(set(r['id'] for v in x.values() for r in v['rows']))==336
    assert all(set(r)=={'id','context','values'} for v in x.values() for r in v['rows'])
    assert all(v['features']==['rw_speed','rw_temp'] for v in x.values())
    assert max(y)==340
    assert min(y)==283

def test_runtime_missing_and_tampered_fail_closed(tmp_path,monkeypatch):
    require_runtime()
    original=Path(os.environ['AAS_DESIGN_PROVIDER_ROOT'])
    monkeypatch.setenv('AAS_DESIGN_PROVIDER_ROOT',str(tmp_path/'missing'))
    assert not p1.availability(tmp_path)['configured']
    dst=tmp_path/'tampered';shutil.copytree(original,dst)
    (dst/'dor_arbiter.py').write_bytes(b'# tampered\n')
    monkeypatch.setenv('AAS_DESIGN_PROVIDER_ROOT',str(dst))
    assert not p1.availability(tmp_path)['configured']

def test_real_http_task_provider_and_persistence(tmp_path):
    require_runtime()
    history=tmp_path/'datasets/aas_telemetry_v2.sqlite';history.parent.mkdir(parents=True);history.write_bytes(b'protected-history')
    proj=freeze(tmp_path,fixture_csv())
    with design_http_server(tmp_path) as (url,app):
        client=build_opener(HTTPCookieProcessor())
        def call(path,body=None):
            b=json.dumps(body).encode() if body is not None else None
            with client.open(Request(url+path,data=b,headers={'Content-Type':'application/json'} if b is not None else {}),timeout=15) as r:
                return json.load(r)
        with pytest.raises(HTTPError) as e:call('/api/v2/diagnostic-design/start',{'id':proj['id']})
        assert e.value.code==401
        for action in ('setup','login'):
            call('/api/auth/'+action,{'username':'fixture-admin','password':'Fixture-password-123'})
        assert call('/api/v2/diagnostic-design/runtime')['configured']
        with pytest.raises(HTTPError):call('/api/v2/diagnostic-design/start',{'id':proj['id'],'algorithm':'anything'})
        accepted=call('/api/v2/diagnostic-design/start',{'id':proj['id']})
        task=wait(app,accepted['task_id'])
        assert task['status']=='completed',task
        rec=call('/api/v2/diagnostic-design/run?id='+proj['id']);r=rec['report']
        assert r['status']=='DEV_COMPARISON_COMPLETE'
        assert r['providers']=={'autogen':worker.AUTOGEN_COMMIT,'dor':worker.DOR_COMMIT}
        assert r['role_counts']=={'train':200,'calibration':78,'validation':58}
        assert r['source_receipt']['fit_calls']==3
        assert r['source_receipt']['calibration_validation_final_read_during_fit'] is False
        assert r['source_receipt']['fault_performance_ranked'] is False
        assert r['final_scored'] is False and r['final_payload_sent'] is False
        assert r['production_qualified'] is False and r['model_exported'] is False
        assert len(r['candidate_comparison'])==3
        assert r['selection_status']=='PORTFOLIO_ONLY_NO_QUALIFIED_WINNER'
        y={z['id']:z['label'] for z in r['validation_index']}
        for x,s in zip(r['validation_results'],r['candidate_comparison']):
            assert [q['id'] for q in x['validation']]==list(y)
            m=s['metrics'];assert m==p1._metrics(x['validation'],y)
            assert m['known_normal']==28 and m['known_abnormal']==30
            assert m['unresolved_abnormal']>=15
            for q in x['validation']:
                if q['id']>=326:
                    assert q['p'] is None and q['status']=='ABSTAIN'
                else:
                    assert q['p'] is not None and abs(q['p']*79-round(q['p']*79))<1e-8
        assert r['portfolio_metrics']==p1._metrics(r['portfolio_results'],y)
        assert all(q['status']=='ABSTAIN' for q in r['portfolio_results'] if q['id']>=326)
        assert p1.get_run(tmp_path,proj['id'])['report']==r
        with pytest.raises(HTTPError):call('/api/v2/diagnostic-design/start',{'id':proj['id']})
        with pytest.raises(ValueError,match='保留报告'):p0.delete_project(tmp_path,proj['id'],True)
    assert history.read_bytes()==b'protected-history'
    assert ws.list_datasets(tmp_path)==[]
    # No label values or protected feature columns appear in worker inputs.
    assert r['role_sha256']['train']==r['source_receipt']['train_sha256']

def test_unlabeled_and_missing_calibration_never_fabricate_metrics(tmp_path):
    require_runtime()
    proj=freeze(tmp_path,fixture_csv(label=False,unseen_cal=True),label=False)
    with design_http_server(tmp_path) as (_,app):
        task=p1.start(app,proj['id'])
        s=wait(app,task['task_id']);assert s['status']=='completed',s
        r=p1.get_run(tmp_path,proj['id'])['report']
        assert r['status']=='DEV_EVIDENCE_INSUFFICIENT'
        for x in r['candidate_comparison']:
            m=x['metrics'];assert m['coverage']==0 and m['unresolved']==58
            assert m['unknown']==58 and m['false_alarms'] is None and m['misses'] is None
        assert all(x['decision']=='UNRESOLVED' for x in r['portfolio_results'])

def test_real_task_cancellation_no_report(tmp_path):
    require_runtime()
    proj=freeze(tmp_path,fixture_csv())
    with design_http_server(tmp_path) as (_,app):
        task=p1.start(app,proj['id'])
        cancel=app.request_cancel_task(task['task_id'])
        assert cancel['accepted']
        s=wait(app,task['task_id']);assert s['status']=='cancelled',s
        assert p1.get_run(tmp_path,proj['id'])['status']=='cancelled'
        assert p0.delete_project(tmp_path,proj['id'],True)['deleted']
