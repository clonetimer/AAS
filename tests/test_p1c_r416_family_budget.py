"""R4.16 family-level objective on the exact pinned upstream ISGN bank."""
import copy
import os
import pytest
from scripts.server import diagnostic_active_discovery as d

def bank_request():
    # A/B each have two structures, with unequal particle counts and priors.
    # Intra-family-only probe separates A1/A2 and B1/B2, not A from B.
    parts=[("p1","A1"),("p2","A2"),("p3","A2"),("p4","B1"),("p5","B2"),("p6","B2")]
    priors={"A1":.25,"A2":.25,"B1":.25,"B2":.25}
    experiments=[{"experiment_id":eid,"repeats":1,"unit_cost":cost,"execution_mode":"SIMULATION","safety_eligible":True}
                 for eid,cost in (("within",.25),("between",1.0),("weak",.5))]
    rows=[]
    for pid,sid in parts:
        for e in experiments:
            eid=e["experiment_id"]
            center=(0 if sid.endswith("1") else 6) if eid=="within" else ((0 if sid.startswith("A") else 6) if eid=="between" else 0)
            rows.append({"particle_id":pid,"experiment_id":eid,"repeats":1,"samples":[[center+x] for x in (-.1,-.05,0,.05,.1)]})
    return {"schema":d.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
            "truth_quarantine":dict(d.Q),"particles":[{"particle_id":p,"structure_id":s,"parameters":{}} for p,s in parts],
            "experiments":experiments,"bank":rows,"observations":[],"remaining_budget":1.0,"covariance_floor":[.02],
            "hypothesis_space_coverage_complete":False,"unresolved_candidate_structures":["OTHER"],
            "structure_prior_weights":priors,"family_partition":{s:s[0] for s in priors}}

@pytest.mark.parametrize("change",["missing","one","observed","live","complete","unsafe"])
def test_invalid_partition_and_context_rejected(change):
    req=bank_request()
    if change=="missing":del req["family_partition"]["A1"]
    if change=="one":req["family_partition"]={k:"A" for k in req["family_partition"]}
    if change=="observed":req["observations"]=[{"experiment_id":"within","repeats":1,"values":[0.0]}]
    if change=="live":req["experiments"][0]["execution_mode"]="LIVE"
    if change=="complete":req["hypothesis_space_coverage_complete"]=True;req["unresolved_candidate_structures"]=[]
    if change=="unsafe":req["experiments"][0]["safety_eligible"]=False
    with pytest.raises(ValueError):d.validate_request(req)

def test_actual_group_discrimination_distinguishes_nuisance_information(tmp_path):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):pytest.skip("exact pinned provider runtime required")
    req=bank_request()
    result=d.run_offline(tmp_path,req);a=result["family_analysis"]
    assert result["provider_commit"]==d.DOR_COMMIT and result["generation_calls"]==0
    assert a["family_prior_mass"]==pytest.approx({"A":.5,"B":.5})
    assert a["prior_family_entropy_bits"]==pytest.approx(1.0)
    scores={r["experiment_id"]:r for r in a["ranked_experiments"]}
    assert scores["within"]["expected_family_information_gain_bits"]<1e-6
    assert scores["between"]["expected_family_information_gain_bits"]>.9
    assert a["best_utility_per_cost_experiment_id"]=="between"
    assert [r["budget"] for r in a["one_step_budget_frontier"]]==[0,.25,.5,1.]
    assert a["one_step_budget_frontier"][2]["best_experiment_id"] is None
    assert a["one_step_budget_frontier"][-1]["best_experiment_id"]=="between"
    assert not a["execution_authorized"]
    tampered=copy.deepcopy(result);tampered["family_analysis"]["family_prior_mass"]["A"]=.9
    with pytest.raises(ValueError):d._validate_family_analysis(tampered,req)
