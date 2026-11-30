import copy
import os
from pathlib import Path
import pytest
from scripts.server import diagnostic_active_discovery as a
from tests.diagnostic_design_http_fixture import design_http_server
from urllib.request import build_opener,HTTPCookieProcessor,Request
from urllib.error import HTTPError
import json

def fixture(shift=0.0):
    """Declared synthetic bank; never contains evaluator truth labels."""
    particles=[{"particle_id":"pA","structure_id":"A","parameters":{}},{"particle_id":"pB","structure_id":"B","parameters":{}}]
    experiments=[{"experiment_id":e,"repeats":1,"unit_cost":1.0,"execution_mode":"OFFLINE_REPLAY","safety_eligible":True}
                 for e in ("weak","strong")]
    bank=[]
    for p in particles:
        for e in experiments:
            center=shift+(4.0 if p["structure_id"]=="B" and e["experiment_id"]=="strong" else 0.0)
            bank.append({"particle_id":p["particle_id"],"experiment_id":e["experiment_id"],"repeats":1,
                         "samples":[[center+x] for x in (-.3,-.2,-.1,0,.1,.2,.3,.1,-.1,0)]})
    return {"schema":a.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
            "truth_quarantine":dict(a.Q),"particles":particles,"experiments":experiments,"bank":bank,
            "observations":[],"remaining_budget":1.0,"covariance_floor":[.2],
            "hypothesis_space_coverage_complete":False,"unresolved_candidate_structures":["C"]}

def test_actual_upstream_information_gain_and_refusal(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):pytest.skip("optional exact-source runtime not prepared")
    req=fixture()
    result=a.run_offline(tmp_path,req)
    assert result["provider_commit"]==a.DOR_COMMIT
    assert result["numpy_version"]=="2.2.6"
    assert result["advisory"]["next_experiment"]["experiment_id"]=="strong"
    assert result["ranked_experiments"][0]["expected_structure_information_gain_bits"]>0.5
    assert result["advisory"]["identifiability_status"]=="HYPOTHESIS_CLASS_INADEQUATE"
    assert result["advisory"]["execution_authorized"] is False
    assert result["generation_calls"]==result["input_tokens"]==result["output_tokens"]==0
    req["observations"]=[{"experiment_id":"strong","repeats":1,"values":[4.0]}]
    req["remaining_budget"]=0
    after=a.run_offline(tmp_path,req)
    assert after["posterior_entropy_bits"]<result["posterior_entropy_bits"]
    assert after["advisory"]["candidate_structures"][0]["structure_id"]=="B"
    assert after["advisory"]["identifiability_status"]!="UNIQUE_SUPPORTED"
    assert after["advisory"]["next_experiment"] is None

@pytest.mark.parametrize("mutate",[
    lambda q:q.update(authorized=False),
    lambda q:q.update(final=[1]),
    lambda q:q["truth_quarantine"].update(held_out_truth_loaded=True),
    lambda q:q["experiments"][0].update(execution_mode="LIVE"),
    lambda q:q["experiments"][0].update(command="run"),
    lambda q:q["bank"].pop(),
    lambda q:q["bank"][0].update(repeats=2),
    lambda q:q["bank"][0]["samples"].append([float("nan")]),
    lambda q:q.update(hypothesis_space_coverage_complete=True),
    lambda q:q.update(observations=[{"experiment_id":"weak","repeats":1,"values":[0]},
                                   {"experiment_id":"weak","repeats":1,"values":[0]}]),
])
def test_invalid_request_refused(mutate):
    req=fixture();mutate(req)
    with pytest.raises(ValueError):a.validate_request(req)

def test_source_tamper_refused(tmp_path):
    for name in a.SOURCES:(tmp_path/name).write_text("raise AssertionError('not pinned')",encoding="utf-8")
    with pytest.raises(ValueError,match="版本不匹配"):a._source_bytes(tmp_path)

def test_authenticated_endpoint_actual_runtime(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):pytest.skip("optional exact-source runtime not prepared")
    with design_http_server(tmp_path) as (url,_):
        endpoint=url+"/api/v2/diagnostic-design/active-discovery"
        client=build_opener(HTTPCookieProcessor())
        def post(path,payload):
            raw=json.dumps(payload,ensure_ascii=False).encode("utf-8")
            with client.open(Request(path,data=raw,headers={"Content-Type":"application/json"}),timeout=60) as res:
                return json.load(res)
        with pytest.raises(HTTPError) as denied:post(endpoint,fixture())
        assert denied.value.code==401
        for op in ("setup","login"):post(url+"/api/auth/"+op,{"username":"fixture-admin","password":"Fixture-password-123"})
        result=post(endpoint,fixture())
        assert result["advisory"]["next_experiment"]["experiment_id"]=="strong"
        assert not result["execution_authorized"]
        with pytest.raises(HTTPError) as bad:post(endpoint,{**fixture(),"final":[1]})
        assert bad.value.code==400


def test_structure_prior_weights_must_cover_all_structures_and_sum_to_one():
    req=fixture()
    req["structure_prior_weights"]={"A":.75,"B":.25}
    assert a.validate_request(req)["structure_prior_weights"]=={"A":.75,"B":.25}
    req["structure_prior_weights"]={"A":.75}
    with pytest.raises(ValueError,match="逐一覆盖"):
        a.validate_request(req)
    req["structure_prior_weights"]={"A":.75,"B":.5}
    with pytest.raises(ValueError,match="之和必须为 1"):
        a.validate_request(req)

def test_explicit_structure_priors_are_reflected_in_actual_isgn_prior(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        pytest.skip("optional exact-source runtime not prepared")
    req=fixture()
    req["structure_prior_weights"]={"A":.9,"B":.1}
    result=a.run_offline(tmp_path,req)
    assert result["structure_prior_weights"]=={"A":.9,"B":.1}
    assert result["initial_entropy_bits"]<.5
