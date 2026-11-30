"""P1-B integration: actual upstream fit, DOR/FEC and DEV decision gates."""
from __future__ import annotations
import csv,io,math,json
import pytest
from scripts.server import diagnostic_design_p0 as p0,diagnostic_design_p1 as p1
from scripts.server.diagnostic_design_recommendation import recommend
from tests.test_diagnostic_design_p0 import request
from tests.test_diagnostic_design_p1 import require_runtime,wait
from tests.diagnostic_design_http_fixture import design_http_server

def relation_csv(final_shift=0,weak=False):
    out=io.StringIO();w=csv.writer(out,lineterminator='\n')
    w.writerow(['time_s','rw_speed','rw_temp','mode','ground_truth','label'])
    for i in range(480):
        # Deliberate synthetic input-response fixture, NOT actual flight data.
        x=math.sin(i*.17)
        y=(math.cos(i*.47) if weak else 25+2*x+.025*math.cos(i*.61))
        abnormal=int(i>=372)
        # Small bias within marginal variation, strong residual departure.
        if abnormal:y+=.32
        if i>=408:y+=final_shift
        w.writerow([i,x,y,'pointing',str(abnormal),abnormal])
    return out.getvalue().encode()

def rel_request(raw,kind='affine_response'):
    q=request(raw)
    q['config']['relation']={'kind':kind,'driver':'rw_speed','response':'rw_temp','confirmed':True}
    return q
def freeze_relation(root,raw):
    q=rel_request(raw);a=p0.audit(raw,'flight.csv',q)
    assert a['status']=='REVIEW_REQUIRED',a
    return p0.freeze(root,raw,'flight.csv',{**q,'plan_sha256':a['plan_sha256'],'normal_confirmed':True})

def test_relation_validation_and_hash_binding(tmp_path):
    raw=relation_csv();q=rel_request(raw);a=p0.audit(raw,'flight.csv',q)
    assert a['plan']['mechanism_status']=='OPERATOR_CONFIRMED_RELATION'
    r=a['plan']['config']['relation']
    assert r=={'kind':'affine_response','driver':'rw_speed','response':'rw_temp','confirmed':True,'response_unit':'°C','driver_unit':'rpm'}
    original=p0.freeze(tmp_path,raw,'flight.csv',{**q,'plan_sha256':a['plan_sha256'],'normal_confirmed':True})
    q['config']['relation']['confirmed']=False
    with pytest.raises(ValueError,match='确认'):p0.audit(raw,'flight.csv',q)
    q['config']['relation']['confirmed']=True;q['config']['relation']['response']='label'
    with pytest.raises(ValueError,match='可观测'):p0.audit(raw,'flight.csv',q)
    q=rel_request(raw,'tracking_difference')
    with pytest.raises(ValueError,match='相同工程单位'):p0.audit(raw,'flight.csv',q)
    q['config']['observations'][1]['unit']='rpm'
    b=p0.audit(raw,'flight.csv',q)
    assert b['plan_sha256']!=a['plan_sha256']
    with pytest.raises(ValueError,match='重新审查'):p0.freeze(tmp_path,raw,'flight.csv',{**q,'plan_sha256':a['plan_sha256'],'normal_confirmed':True})
    assert p0.get_project(tmp_path,original['id'])==original

def make_candidates(errors,truth,unsupported=None):
    ans=[]
    for name,(fp,fn) in errors.items():
        normal=[i for i,y in truth.items() if y==0];abnormal=[i for i,y in truth.items() if y==1]
        wrong=set(normal[:fp]+abnormal[:fn]);u=set((unsupported or {}).get(name,[]))
        ans.append({'candidate':name,'validation':[{'id':i,'status':'ABSTAIN' if i in u else 'SUPPORTED','decision':'UNRESOLVED' if i in u else ('ABNORMAL' if (y==1)^(i in wrong) else 'NORMAL')} for i,y in truth.items()]})
    return ans
def test_recommendation_unique_pareto_and_no_timing_tiebreak():
    y={i:int(i>=31) for i in range(1,61)}
    c=make_candidates({'a':(3,9),'b':(2,6),'mechanism_residual':(2,3)},y)
    r=recommend(c,y)
    assert r['status']=='DEV_RECOMMENDED' and r['candidate']=='mechanism_residual'
    assert r['rule']['scope']=='DEV_ONLY_NOT_DEPLOYMENT'
    assert r['rule']['independent_event_count_verified'] is False
def test_recommendation_tie_tradeoff_unknown_support():
    y={i:int(i>=31) for i in range(1,61)}
    for err in ({'a':(1,1),'b':(1,1)},{'a':(0,5),'b':(2,1)}):
        assert recommend(make_candidates(err,y),y)['status']=='NO_UNIQUE_RECOMMENDATION'
    c=make_candidates({'a':(0,0),'b':(1,1)},y,{'a':[1]})
    assert recommend(c,y)['status']=='UNEQUAL_SUPPORT'
    y[1]=None
    assert recommend(c,y)['status']=='INSUFFICIENT_EVIDENCE'
    z={i:int(i>=11) for i in range(1,21)}
    assert recommend(make_candidates({'a':(0,0),'b':(1,1)},z),z)['status']=='INSUFFICIENT_EVIDENCE'

def test_actual_mechanism_provider_and_final_firewall(tmp_path):
    require_runtime()
    raw=relation_csv();a=freeze_relation(tmp_path,raw);b=freeze_relation(tmp_path,relation_csv(final_shift=100))
    _,p,y,_,_=p1._payloads(tmp_path,a['id']);_,q,yy,_,_=p1._payloads(tmp_path,b['id'])
    assert p==q and y==yy
    assert set(p)=={'train','calibration','validation'}
    with design_http_server(tmp_path) as (_,app):
        accepted=p1.start(app,a['id']);s=wait(app,accepted['task_id'])
        assert s['status']=='completed',s
        report=p1.get_run(tmp_path,a['id'])['report']
        assert report['mechanism_compiled'] and report['source_receipt']['fit_calls']==4
        assert report['source_receipt']['relation']==a['plan']['config']['relation']
        assert report['source_receipt']['features']==['rw_speed','rw_temp']
        assert report['source_receipt']['relation_sha256']==p0._digest(a['plan']['config']['relation'])
        param=report['source_receipt']['candidates'][-1]['fitted_contexts'][0]['parameters']
        assert abs(param['slope']-2)<.02 and param['r2']>.99
        assert report['role_counts']=={'train':240,'calibration':94,'validation':70}
        assert not report['final_scored'] and not report['final_payload_sent'] and not report['production_qualified']
        assert len(report['candidate_comparison'])==4
        summaries={x['candidate']:x['metrics'] for x in report['candidate_comparison']}
        assert summaries['mechanism_residual']['true_abnormal']>=30
        assert summaries['mechanism_residual']['misses']<summaries['max_zscore']['misses']
        assert report['recommendation']==recommend(report['validation_results'],{x['id']:x['label'] for x in report['validation_index']})
        assert p1.get_run(tmp_path,a['id'])['report']==report

def test_actual_weak_relation_preserved_as_unsupported(tmp_path):
    require_runtime();a=freeze_relation(tmp_path,relation_csv(weak=True))
    with design_http_server(tmp_path) as (_,app):
        job=p1.start(app,a['id']);s=wait(app,job['task_id']);assert s['status']=='completed',s
        r=p1.get_run(tmp_path,a['id'])['report']
        assert not r['mechanism_compiled']
        m=r['candidate_comparison'][-1]
        assert m['candidate']=='mechanism_residual' and m['metrics']['coverage']==0
        assert r['source_receipt']['candidates'][-1]['skipped_contexts'][0]['reason']=='AFFINE_SOURCE_R2_LT_0_5'
        assert r['recommendation']['status']=='INSUFFICIENT_EVIDENCE'
