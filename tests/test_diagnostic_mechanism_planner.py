"""P1-C transport/contract tests; synthetic replies are NOT live LLM accuracy."""
from __future__ import annotations
import json
import threading
import copy
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.request import Request,build_opener,HTTPCookieProcessor
from urllib.error import HTTPError
from pathlib import Path
import pytest
from scripts.server import diagnostic_mechanism_planner as p,diagnostic_design_p0 as p0,diagnostic_design_p1 as p1
from tests.test_diagnostic_design_p1b import relation_csv,rel_request
from tests.test_diagnostic_design_p1 import require_runtime,wait
from tests.diagnostic_design_http_fixture import design_http_server

DIGEST="a"*64
MODEL="test-local:fixture"
REL={"kind":"affine_response","driver":"C1","response":"C2","scope":"all","evidence":["S1"]}
REPLY={"relations":[REL],"questions":[]}

def metadata():
    return {"equipment":"合成飞轮","goal":"检查输入响应偏离","mechanism":"本项目所有正常工况，同一时刻 rw_temp 随 rw_speed 近似线性变化。",
        "observations":[{"name":"rw_speed","unit":"rpm"},{"name":"rw_temp","unit":"°C"}],"time_column":"time_s","label_column":"label","context_column":"mode","observable_confirmed":True}

HYPOTHESIS_REPLY={"hypotheses":[
    {"family":"affine_response","driver":"C1","response":"C2","support_status":"TEXT_SUPPORTED","scope":"all",
     "evidence":["S1"],"contradictions":[],"assumption_codes":["normal_only","linear_range"],"signal_codes":["linear_residual"]},
    {"family":"lagged_response","driver":"C1","response":"C2","support_status":"HYPOTHESIS_ONLY","scope":"lagged",
     "evidence":["S1"],"contradictions":[],"assumption_codes":["time_history"],"signal_codes":["lag_response"]},
    {"family":"saturation","driver":"C1","response":"C2","support_status":"HYPOTHESIS_ONLY","scope":"conditional",
     "evidence":["S1"],"contradictions":[],"assumption_codes":["input_range"],"signal_codes":["saturation_plateau"]}
],"questions":["time_alignment_unclear"]}
@contextmanager
def fake_ollama(monkeypatch,reply=None):
    calls=[];response=copy.deepcopy(REPLY if reply is None else reply)
    class Handler(BaseHTTPRequestHandler):
        def send_json(self,body):
            data=json.dumps(body,ensure_ascii=False).encode();self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        def do_GET(self):
            assert self.path=="/api/tags"
            self.send_json({"models":[{"name":MODEL,"digest":DIGEST}]})
        def do_POST(self):
            assert self.path=="/api/chat"
            payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(payload)
            schema=payload.get("format",{})
            if "selected_candidate_ids" in schema.get("properties",{}):
                ids=schema["properties"]["selected_candidate_ids"]["items"]["enum"]
                selected={"decision":"SELECT","selected_candidate_ids":[ids[-1]],"questions":[]}
            elif "hypotheses" in schema.get("properties",{}):
                allowed=schema["properties"]["hypotheses"]["items"]["properties"]["family"]["enum"]
                selected={**HYPOTHESIS_REPLY,"hypotheses":[row for row in HYPOTHESIS_REPLY["hypotheses"] if row["family"] in allowed]}
            else:
                selected=response
            self.send_json({"model":MODEL,"done":True,"done_reason":"stop","message":{"content":json.dumps(selected,ensure_ascii=False)},"prompt_eval_count":713,"eval_count":8 if "choice" in selected else 9 if "selected_candidate_ids" in selected else 90})
        def log_message(self,*a):pass
    srv=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
    monkeypatch.setenv("AAS_PLANNER_STRATEGY","legacy")
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","ollama");monkeypatch.setenv("AAS_PLANNER_MODEL",MODEL);monkeypatch.setenv("AAS_PLANNER_PORT",str(srv.server_port))
    with p._LOCK:p._CACHE.clear()
    try:yield calls
    finally:
        srv.shutdown();t.join(timeout=5);srv.server_close()
        with p._LOCK:p._CACHE.clear()

def test_no_telemetry_payload_and_lossless_clauses():
    m=metadata();m["mechanism"]="。第一条；\n 第二条！最后一条？"
    norm,ev,ch,msg=p.build_input(m)
    assert "".join(ev.values())==norm["mechanism"]
    data=json.loads(msg[1]["content"])
    assert data=={"e":norm["equipment"],"g":norm["goal"],"k":"mode","m":[[i,x] for i,x in ev.items()],"c":[[i,x["name"],x["unit"]] for i,x in ch.items()]}
    assert "time_s" not in msg[1]["content"] and '"label"' not in msg[1]["content"]
    _,e2,c2,v=p.build_input(m,verbose=True);assert ev==e2 and ch==c2
    assert len(msg[1]["content"].encode())<len(v[1]["content"].encode())
    for extra in ("rows","preview","final","data","history"):
        with pytest.raises(ValueError):p.normalize({**m,extra:[1,2]})

@pytest.mark.parametrize("mutation",["reserved","label","duplicate","unconfirmed","too_many","extra_field"])
def test_metadata_firewall(mutation):
    m=metadata()
    if mutation=="reserved":m["observations"][0]["name"]="ground_truth"
    elif mutation=="label":m["observations"][0]["name"]="label"
    elif mutation=="duplicate":m["observations"][1]=m["observations"][0]
    elif mutation=="unconfirmed":m["observable_confirmed"]=False
    elif mutation=="too_many":m["observations"]=[{"name":"sensor"+str(i),"unit":"V"} for i in range(25)]
    else:m["observations"][0]["values"]=[12345]
    with pytest.raises(ValueError):p.normalize(m)

def test_valid_schema_and_provenance():
    m,e,c,_=p.build_input(metadata())
    a,q=p.validate(REPLY,m,e,c)
    assert a[0]["status"]=="REVIEW_REQUIRED" and not q
    assert a[0]["relation"]=={"kind":"affine_response","driver":"rw_speed","response":"rw_temp"}
    assert a[0]["evidence"]==[{"id":"S1","text":m["mechanism"]}]

@pytest.mark.parametrize("change",["fabricated_channel","fabricated_evidence","duplicate_evidence","unsupported_kind","unknown_field","same_channel","duplicate_relation","too_many"])
def test_reject_invalid_model_output(change):
    m,e,c,_=p.build_input(metadata());r=copy.deepcopy(REPLY)
    if change=="fabricated_channel":r["relations"][0]["driver"]="C99"
    elif change=="fabricated_evidence":r["relations"][0]["evidence"]=["S99"]
    elif change=="duplicate_evidence":r["relations"][0]["evidence"]=["S1","S1"]
    elif change=="unsupported_kind":r["relations"][0]["kind"]="run_python"
    elif change=="unknown_field":r["relations"][0]["code"]="print(1)"
    elif change=="same_channel":r["relations"][0]["response"]="C1"
    elif change=="duplicate_relation":r["relations"].append(copy.deepcopy(r["relations"][0]))
    else:r["relations"]*=4
    with pytest.raises(ValueError):p.validate(r,m,e,c)

@pytest.mark.parametrize("scope",["conditional","lagged","unknown"])
def test_noncontemporaneous_or_unknown_not_admitted(scope):
    m,e,c,_=p.build_input(metadata());r=copy.deepcopy(REPLY);r["relations"][0]["scope"]=scope
    a,_=p.validate(r,m,e,c);assert a[0]["status"]=="NEEDS_CLARIFICATION"

def test_unreferenced_limitation_blocks_even_if_model_omits_it():
    m=metadata();m["mechanism"]+="仅在稳态可用，机动期间不适用。"
    m,e,c,_=p.build_input(m)
    a,_=p.validate(REPLY,m,e,c);assert a[0]["status"]=="NEEDS_CLARIFICATION"

def test_tracking_units_missing_channel_and_unknown_unit():
    m=metadata();m,e,c,_=p.build_input(m);r=copy.deepcopy(REPLY);r["relations"][0]["kind"]="tracking_difference"
    a,_=p.validate(r,m,e,c);assert a[0]["status"]=="NEEDS_CLARIFICATION"
    r["relations"][0]["response"]="";a,_=p.validate(r,m,e,c);assert a[0]["relation"] is None and a[0]["blockers"]
    m=metadata();m["observations"][0]["unit"]="未知";m,e,c,_=p.build_input(m)
    a,_=p.validate(REPLY,m,e,c);assert a[0]["status"]=="NEEDS_CLARIFICATION"

def test_duplicate_json_keys_rejected():
    with pytest.raises(ValueError):p._strict_json('{"relations":[],"relations":[],"questions":[]}')
    with pytest.raises(ValueError):p._strict_json('{"a":NaN}')

def test_local_real_http_cache_and_no_automatic_retry(monkeypatch):
    with fake_ollama(monkeypatch) as calls:
        m=metadata();r=p.plan(m);s=p.plan(m)
        assert len(calls)==1 and r["generation_calls"]==1 and not r["cache_hit"]
        assert s["generation_calls"]==0 and s["cache_hit"] and s["current_usage"]["input_tokens"]==s["current_usage"]["output_tokens"]==0
        assert r["usage"]["input_tokens"]==713 and s["usage"]==r["usage"]
        assert r["usage"]["cached_input_tokens"] is None
        assert calls[0]["format"]==p.SCHEMA and calls[0]["options"]["num_predict"]==p.MAX_OUTPUT_TOKENS
        assert len(calls[0]["messages"])==2 and "tools" not in calls[0]
        assert "label" not in calls[0]["messages"][1]["content"]
        assert r["proposal_id"]==s["proposal_id"] and r["semantic_truth_verified"] is False
        m["goal"]="新的检测目标";p.plan(m);assert len(calls)==2
    bad=copy.deepcopy(REPLY);bad["relations"][0]["driver"]="C99"
    with fake_ollama(monkeypatch,bad) as calls:
        with pytest.raises(ValueError):p.plan(metadata())
        assert len(calls)==1 and not p._CACHE

def test_disabled_and_cloud_explicit_consent(monkeypatch):
    monkeypatch.setenv("AAS_PLANNER_STRATEGY","legacy")
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","disabled")
    with pytest.raises(ValueError):p.plan(metadata())
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","openai");monkeypatch.setenv("AAS_PLANNER_MODEL","test-cloud-model")
    monkeypatch.setenv("AAS_PLANNER_ALLOW_CLOUD","1");monkeypatch.setenv("OPENAI_API_KEY","fixture-not-a-secret")
    calls=[]
    def fake_http(mode,port,path,body=None,key=None,timeout=75):
        calls.append((mode,port,path,body,key))
        return {"model":"test-cloud-model-v1","choices":[{"finish_reason":"stop","message":{"content":json.dumps(REPLY)}}],
            "usage":{"prompt_tokens":700,"completion_tokens":80,"prompt_tokens_details":{"cached_tokens":128}}}
    monkeypatch.setattr(p,"_http",fake_http)
    with p._LOCK:p._CACHE.clear()
    with pytest.raises(ValueError,match="未授权"):p.plan(metadata(),False)
    assert not calls
    r=p.plan(metadata(),True);assert len(calls)==1
    mode,port,path,body,key=calls[0]
    assert (mode,port,path)==("openai",None,"/v1/chat/completions") and key=="fixture-not-a-secret"
    assert body["store"] is False and body["response_format"]["json_schema"]["strict"] is True and body["max_completion_tokens"]==p.MAX_OUTPUT_TOKENS
    assert "fixture-not-a-secret" not in json.dumps(r) and r["usage"]["cached_input_tokens"]==128
    with pytest.raises(ValueError):p.plan(metadata(),False)
    assert len(calls)==1
    with p._LOCK:p._CACHE.clear()

def test_actual_approval_freeze_and_existing_autogen_path(tmp_path,monkeypatch):
    require_runtime()
    raw=relation_csv();q=rel_request(raw)
    q["config"].update(metadata())
    with fake_ollama(monkeypatch) as calls:
        r=p.plan(metadata())
        q["config"]["relation"]={**r["candidates"][0]["relation"],"confirmed":True}
        q["config"]["planner_approval"]={"proposal_id":r["proposal_id"],"candidate_index":0}
        a=p0.audit(raw,"flight.csv",q);assert a["status"]=="REVIEW_REQUIRED"
        assert a["plan"]["config"]["planner_provenance"]["operator_confirmed"]
        stale=copy.deepcopy(q);stale["config"]["mechanism"]+="补充文本。"
        with pytest.raises(ValueError,match="已变化"):p0.audit(raw,"flight.csv",stale)
        wrong=copy.deepcopy(q);wrong["config"]["relation"]["driver"]="rw_temp";wrong["config"]["relation"]["response"]="rw_speed"
        with pytest.raises(ValueError,match="不一致"):p0.audit(raw,"flight.csv",wrong)
        frozen=p0.freeze(tmp_path,raw,"flight.csv",{**q,"plan_sha256":a["plan_sha256"],"normal_confirmed":True})
        assert len(calls)==1
        with design_http_server(tmp_path) as (_,app):
            task=p1.start(app,frozen["id"])
            result=wait(app,task["task_id"]);assert result["status"]=="completed",result
            report=p1.get_run(tmp_path,frozen["id"])["report"]
            assert report["mechanism_compiled"] and report["source_receipt"]["fit_calls"]==4
            assert report["planner_provenance"]==frozen["plan"]["config"]["planner_provenance"]
            assert report["final_payload_sent"] is False
    assert p0.get_project(tmp_path,frozen["id"])==frozen
    with pytest.raises(ValueError,match="过期"):p0.audit(raw,"flight.csv",q)

def test_real_authenticated_planner_route(tmp_path,monkeypatch):
    with fake_ollama(monkeypatch) as calls,design_http_server(tmp_path) as (url,_):
        client=build_opener(HTTPCookieProcessor())
        def call(path,body=None,headers=None):
            b=json.dumps(body,ensure_ascii=False).encode() if body is not None else None
            h={"Content-Type":"application/json"} if b is not None else {}
            h.update(headers or {})
            with client.open(Request(url+path,data=b,headers=h),timeout=15) as r:return json.load(r)
        endpoint="/api/v2/diagnostic-design/planner"
        payload={"metadata":metadata(),"cloud_consent":False}
        with pytest.raises(HTTPError) as e:call(endpoint,payload)
        assert e.value.code==401
        for op in ("setup","login"):call("/api/auth/"+op,{"username":"fixture-admin","password":"Fixture-password-123"})
        with pytest.raises(HTTPError) as e:call(endpoint,payload,{"Origin":"https://untrusted.invalid"})
        assert e.value.code==403
        assert call("/api/v2/diagnostic-design/planner-status")["configured"]
        with pytest.raises(HTTPError):call(endpoint,{"metadata":{**metadata(),"rows":[123]},"cloud_consent":False})
        assert not calls
        r=call(endpoint,payload);s=call(endpoint,payload)
        assert len(calls)==1 and s["cache_hit"] and r["proposal_id"]==s["proposal_id"]


def test_hypothesis_expansion_one_call_and_deterministic_solver_contract(monkeypatch):
    from scripts.server import diagnostic_hypothesis_expansion as h
    with h.LOCK:h.CACHE.clear()
    meta=metadata()
    meta["mechanism"]+="，并需排查动态滞后响应"
    with fake_ollama(monkeypatch) as calls:
        result=h.expand(meta)
        assert result["generation_calls"]==1 and result["usage"]["input_tokens"]==713
        assert len(calls)==1 and calls[0]["options"]["num_predict"]==512
        content=json.loads(calls[0]["messages"][1]["content"])
        assert set(content)=={"e","g","m","c"}
        assert "time_s" not in calls[0]["messages"][1]["content"]
        assert "label" not in calls[0]["messages"][1]["content"]
        assert len(result["candidates"])==2
        assert result["candidates"][0]["simulator_contract"]["adapter"]=="EXISTING_AAS_RELATION_FAMILY"
        assert result["candidates"][1]["simulator_contract"]["adapter"]=="FIRST_ORDER_ARX1_INTEGER_DELAY/1"
        assert result["candidates"][1]["simulator_contract"]["ready_for_isgn"] is False
        assert result["proposal_is_evidence"] is False and result["execution_authorized"] is False
        assert "lagged_response" in result["allowed_families"]
        assert result["schema_bytes"]<result["full_schema_bytes"]
        assert result["schema_reduction_percent"]>0
        cached=h.expand(meta)
        assert cached["cache_hit"] and cached["generation_calls"]==0 and cached["current_usage"]["input_tokens"]==0 and cached["current_usage"]["output_tokens"]==0 and len(calls)==1

def test_hypothesis_expansion_rejects_fabricated_or_unsupported_evidence(monkeypatch):
    from scripts.server import diagnostic_hypothesis_expansion as h
    bad=copy.deepcopy(HYPOTHESIS_REPLY)
    bad["hypotheses"][0]["evidence"]=["S99"]
    monkeypatch.setattr(h.p,"config",lambda:{"provider":"ollama","configured":True,"model":MODEL,"port":11434})
    monkeypatch.setattr(h.p,"_model_identity",lambda cfg:"fixed")
    monkeypatch.setattr(h.p,"generate",lambda *a,**k:(bad,{"input_tokens":1,"output_tokens":1,"cached_input_tokens":0,"latency_ms":1},MODEL))
    with pytest.raises(ValueError,match="原文证据引用无效"):h.expand(metadata(),use_cache=False)

def test_hypothesis_expansion_requires_cloud_consent(monkeypatch):
    from scripts.server import diagnostic_hypothesis_expansion as h
    monkeypatch.setattr(h.p,"config",lambda:{"provider":"openai","configured":True,"model":"test"})
    monkeypatch.setattr(h.p,"_model_identity",lambda cfg:"test")
    with pytest.raises(ValueError,match="未授权"):h.expand(metadata(),False,use_cache=False)


@pytest.mark.parametrize("field,value",[
    ("driver",{}),("evidence",[{}]),("contradictions",[[]]),
    ("assumption_codes",[{}]),("signal_codes",[[]]),("support_status",{}),
])
def test_hypothesis_expansion_rejects_malformed_nested_types(monkeypatch,field,value):
    from scripts.server import diagnostic_hypothesis_expansion as h
    bad=copy.deepcopy(HYPOTHESIS_REPLY)
    bad["hypotheses"][0][field]=value
    monkeypatch.setattr(h.p,"config",lambda:{"provider":"ollama","configured":True,"model":MODEL,"port":11434})
    monkeypatch.setattr(h.p,"_model_identity",lambda cfg:"fixed")
    monkeypatch.setattr(h.p,"generate",lambda *a,**k:(bad,{"input_tokens":1,"output_tokens":1,"cached_input_tokens":0,"latency_ms":1},MODEL))
    with pytest.raises((ValueError,TypeError)):h.expand(metadata(),use_cache=False)


def test_dynamic_hypothesis_schema_routes_each_family_and_keeps_unknown():
    from scripts.server import diagnostic_hypothesis_expansion as h
    examples={
        "tracking_difference":"指令与测量之间存在跟踪误差",
        "affine_response":"响应与输入近似线性变化",
        "lagged_response":"响应存在动态滞后和时间延迟",
        "saturation":"输出出现饱和限幅平台",
        "hysteresis":"上升和下降过程存在滞回回线",
        "context_dependent":"响应随工况模式和温度变化"
    }
    for family,evidence in examples.items():
        allowed=h.route_families({"S1":evidence})
        assert family in allowed and "unknown" in allowed
        schema=h.schema_for_families(allowed)
        assert family in schema["properties"]["hypotheses"]["items"]["properties"]["family"]["enum"]
    full=len(h.p.compact(h.SCHEMA).encode("utf-8"))
    small=len(h.p.compact(h.schema_for_families(("affine_response","unknown"))).encode("utf-8"))
    assert small<full

def test_dynamic_schema_rejects_family_not_supported_by_retrieved_evidence():
    from scripts.server import diagnostic_hypothesis_expansion as h
    meta=metadata()
    normalized,ev,ch,_=h.p.build_input(meta)
    allowed=h.route_families(ev)
    with pytest.raises(ValueError,match="候选机理引用"):
        h._validate(HYPOTHESIS_REPLY,normalized,ev,ch,allowed)


def test_dynamic_schema_validator_rejects_unrouted_assumption_and_signal_codes():
    from scripts.server import diagnostic_hypothesis_expansion as h
    meta=metadata();normalized,ev,ch,_=h.p.build_input(meta);allowed=h.route_families(ev)
    raw=copy.deepcopy(HYPOTHESIS_REPLY)
    raw["hypotheses"]=raw["hypotheses"][:1]
    raw["hypotheses"][0]["assumption_codes"].append("time_history")
    with pytest.raises(ValueError,match="候选假设代码无效"):
        h._validate(raw,normalized,ev,ch,allowed)
    raw=copy.deepcopy(HYPOTHESIS_REPLY);raw["hypotheses"]=raw["hypotheses"][:1]
    raw["hypotheses"][0]["signal_codes"].append("lag_response")
    with pytest.raises(ValueError,match="候选可区分信号代码无效"):
        h._validate(raw,normalized,ev,ch,allowed)


def test_saturation_hypothesis_routes_to_available_static_solver_contract():
    from scripts.server import diagnostic_hypothesis_expansion as h
    allowed=h.route_families({"S1":"输入增大后，输出在上下限附近出现饱和平台"})
    assert "saturation" in allowed and "unknown" in allowed
    contract=h.CONTRACTS["saturation"]
    assert contract["adapter"]=="STATIC_TWO_SIDED_SATURATION_CLIP/1"
    assert contract["model_scope"]=="two_sided_static_memoryless"
    assert "hysteresis" in contract["not_supported"]


def test_advisory_plan_deduplicates_shared_observations_and_routes_joint_solver(monkeypatch):
    from scripts.server import diagnostic_hypothesis_expansion as h
    meta=metadata()
    meta["mechanism"] += "；动态滞后和饱和平台需要分别核查。"
    normalized,ev,ch,_=h.p.build_input(meta)
    candidates,_=h._validate(copy.deepcopy(HYPOTHESIS_REPLY),normalized,ev,ch,h.FAMILIES)
    def forbidden(*args,**kwargs):
        raise AssertionError("deterministic advisory compilation must not invoke a model")
    monkeypatch.setattr(h.p,"generate",forbidden)
    plan=h.compile_advisory_plan(candidates)
    assert plan["generation_calls"]==plan["input_tokens"]==plan["output_tokens"]==0
    assert plan["provider_invocations"]==0 and not plan["execution_authorized"]
    assert plan["hypothesis_space_coverage_complete"] is False
    shared=[task for task in plan["tasks"] if task["kind"]=="review_shared_observations"]
    assert len(shared)==1 and shared[0]["candidate_ids"]==["H1","H2","H3"]
    joint=[task for task in plan["tasks"] if task["kind"]=="review_joint_discrimination"]
    assert len(joint)==1 and joint[0]["candidate_ids"]==["H2","H3"]
    assert joint[0]["provider"]=="DOR_ISGN" and joint[0]["outcome"]=="ADVISORY_ONLY"
    seen=set()
    for task in plan["tasks"]:
        assert set(task["depends_on"]).issubset(seen)
        assert task["requires_operator_review"] and not task["execution_authorized"]
        seen.add(task["id"])
    assert plan==h.compile_advisory_plan(candidates)
    assert plan["plan_sha256"]==p.digest({k:v for k,v in plan.items() if k!="plan_sha256"})


def test_advisory_plan_retains_conflicts_and_unknown_without_solver_claim():
    from scripts.server import diagnostic_hypothesis_expansion as h
    normalized,ev,ch,_=h.p.build_input(metadata())
    raw=copy.deepcopy(HYPOTHESIS_REPLY)
    raw["hypotheses"][1]["support_status"]="CONTRADICTED"
    raw["hypotheses"][1]["contradictions"]=["S1"]
    raw["hypotheses"][2].update(family="unknown",scope="unknown",
                               assumption_codes=["unknown"],signal_codes=["unknown"])
    candidates,_=h._validate(raw,normalized,ev,ch,h.FAMILIES)
    plan=h.compile_advisory_plan(candidates)
    assert {r["candidate_id"] for r in plan["unresolved"]}=={"H2","H3"}
    assert any(t["kind"]=="review_conflicting_evidence" and t["candidate_ids"]==["H2"] for t in plan["tasks"])
    assert any(t["kind"]=="review_missing_solver" and t["candidate_ids"]==["H3"] for t in plan["tasks"])
    assert not any(t["kind"]=="review_joint_discrimination" for t in plan["tasks"])


def test_signal_code_must_match_candidate_family_even_if_both_routed():
    from scripts.server import diagnostic_hypothesis_expansion as h
    normalized,ev,ch,_=h.p.build_input(metadata())
    raw={"hypotheses":[copy.deepcopy(HYPOTHESIS_REPLY["hypotheses"][0])],"questions":[]}
    raw["hypotheses"][0]["signal_codes"]=["lag_response"]
    with pytest.raises(ValueError,match="结构族匹配"):
        h._validate(raw,normalized,ev,ch,("affine_response","lagged_response","unknown"))


def test_document_hypothesis_authenticated_route_and_zero_token_plan(tmp_path,monkeypatch):
    from scripts.server import diagnostic_document_hypothesis as dh
    with dh.LOCK:dh.CACHE.clear()
    with fake_ollama(monkeypatch) as calls,design_http_server(tmp_path) as (url,_):
        client=build_opener(HTTPCookieProcessor())
        endpoint="/api/v2/diagnostic-design/document-hypothesis-expansion"
        def call(path,body,headers=None):
            h={"Content-Type":"application/json"}
            h.update(headers or {})
            with client.open(Request(url+path,data=json.dumps(body,ensure_ascii=False).encode(),headers=h),timeout=15) as r:
                return json.load(r)
        meta=metadata();source=meta.pop("mechanism")
        document=("设备文档编号及软件版本说明。\n\n"*20)+source+"\n\n附录：仅在已确认的正常工况使用。"
        body={"document":document,"authorized":True,"metadata":meta,"cloud_consent":False}
        with pytest.raises(HTTPError) as e:call(endpoint,body)
        assert e.value.code==401
        for op in ("setup","login"):call("/api/auth/"+op,{"username":"fixture-admin","password":"Fixture-password-123"})
        with pytest.raises(HTTPError) as e:call(endpoint,body,{"Origin":"https://untrusted.invalid"})
        assert e.value.code==403
        with pytest.raises(HTTPError):call(endpoint,{**body,"authorized":False})
        with pytest.raises(HTTPError):call(endpoint,{**body,"metadata":{**meta,"rows":[1]}})
        assert not calls
        result=call(endpoint,body)
        assert result["schema"]=="AAS-DOCUMENT-HYPOTHESIS-EXPANSION/2"
        assert result["generation_calls"]==1 and len(calls)==1
        assert result["candidates"]
        assert result["advisory_plan"]["generation_calls"]==0
        assert not result["execution_authorized"]
        cached=call(endpoint,body)
        assert cached["cache_hit"] and cached["generation_calls"]==0 and len(calls)==1
        changed={**body,"document":document+"\n\n版本修订说明。"}
        assert call(endpoint,changed)["generation_calls"]==1 and len(calls)==2
    with dh.LOCK:dh.CACHE.clear()


@pytest.mark.parametrize("family",["saturation","hysteresis"])
def test_static_saturation_and_hysteresis_cannot_claim_all_scope(monkeypatch,family):
    from scripts.server import diagnostic_hypothesis_expansion as h
    meta=metadata()
    meta["mechanism"] = (
        "输入增大后输出在上下限出现双侧饱和平台"
        if family=="saturation"
        else "输入与响应在升程和降程存在方向相关滞回"
    )
    normalized,ev,ch,_=h.p.build_input(meta)
    allowed=h.route_families(ev)
    raw={"hypotheses":[{
        "family":family,"driver":"C1","response":"C2",
        "support_status":"HYPOTHESIS_ONLY","scope":"all",
        "evidence":["S1"],"contradictions":[],
        "assumption_codes":list(h.CONTRACTS[family]["assumptions"]),
        "signal_codes":list(h.FAMILY_SIGNALS[family]),
    }],"questions":[]}
    with pytest.raises(ValueError,match="全工况"):
        h._validate(raw,normalized,ev,ch,allowed)
