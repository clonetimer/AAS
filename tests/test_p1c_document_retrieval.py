import pytest
from scripts.server import diagnostic_document_retrieval as r

def request(text,query):
    return r.retrieve({"document":text,"query":query,"authorized":True})

def test_verbatim_context_and_zero_model_calls():
    text="无关背景。\r\n\r\n设备说明。\r\n\r\nrw_temp 随 rw_speed 变化。\r\n\r\n仅在稳态成立。\r\n\r\n其他信息。"
    q=request(text,"rw_temp rw_speed")
    assert q["results"][0]["paragraph"]==3
    hit=q["results"][0]
    assert hit["text"]==text[hit["start"]:hit["end"]]
    assert "仅在稳态成立" in hit["text"]
    assert q["document_sha256"]==r._sha(text)
    assert hit["sha256"]==r._sha(hit["text"])
    assert q["generation_calls"]==q["input_tokens"]==q["output_tokens"]==0
    assert not q["execution_authorized"] and not q["complete_scope_verified"]

def test_chinese_relevance_and_no_match():
    result=request("电池充放电管理。\n\n出口压力与流量。\n\n泵出口压力异常。\n\n总线通信。","出口压力")
    assert result["results"][0]["paragraph"] in (2,3)
    assert not request("rw_speed measured","voltage")["results"]

def test_scope_budget_does_not_truncate():
    result=request("x "*1500+"\n\nrw_temp\n\n仅在稳态适用","rw_temp")
    assert not result["results"] and result["oversize_windows_skipped"]==1
    with pytest.raises(ValueError):request("a"*40001,"a")
    with pytest.raises(ValueError):request("a\n\n"*257,"a")
    with pytest.raises(ValueError):request("a","a"*1201)

@pytest.mark.parametrize("payload",[{},{"document":"abc","query":"abc","authorized":False},
    {"document":"abc","query":"abc","authorized":1},
    {"document":"abc","query":"abc","authorized":True,"path":"/tmp/x"},
    {"document":"abc\u0000","query":"abc","authorized":True}])
def test_strict_authorization_and_payload(payload):
    with pytest.raises(ValueError):r.retrieve(payload)
