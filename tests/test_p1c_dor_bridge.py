import copy
import pytest
from scripts.server.diagnostic_dor_bridge import validate_active_discovery_advisory

def good():
    return {
        "contract":"DOR-ISGN-ACTIVE-DISCOVERY-ADVISORY/1.0",
        "status":"ADVISORY_ONLY",
        "candidate_structures":[{"structure_id":"S1","posterior_mass":0.7},{"structure_id":"S2","posterior_mass":0.3}],
        "posterior_mass_sum":1.0,
        "identifiability_status":"ALTERNATIVES",
        "evidence_stability_status":"INSUFFICIENT",
        "hypothesis_space_coverage_complete":False,
        "remaining_discriminating_experiments":["E1"],
        "admission_issues":[],
        "safety":{"truth_channels_allowed":False,"truth_quarantine_verified":True,
                  "diagnostic_claim_allowed":False,"fault_identification_allowed":False,
                  "root_cause_claim_allowed":False,"mechanism_identity_certified":False,
                  "proposal_is_evidence":False,"experiment_execution_allowed":False,
                  "raw_experiment_payload_forwarded":False},
        "reason":"multiple structures remain",
        "next_experiment":{"experiment_id":"E1","execution_mode":"SIMULATION","repeats":2,
                           "cost":1.0,"safety_eligible":True,"execution_allowed":False},
        "predictive_adequacy":{"status":"ADEQUATE","truth_channels_allowed":False}
    }

def test_advisory_alternatives_are_sanitized_not_certified():
    result=validate_active_discovery_advisory(good())
    assert result["status"]=="ADVISORY_ONLY"
    assert result["identifiability_status"]=="ALTERNATIVES"
    assert result["diagnostic_claim_allowed"] is False
    assert result["mechanism_identity_certified"] is False
    assert result["execution_authorized"] is False
    assert result["next_experiment"]["execution_mode"]=="SIMULATION"

def test_unique_requires_stability_and_complete_coverage():
    value=good();value["identifiability_status"]="UNIQUE_SUPPORTED"
    with pytest.raises(ValueError,match="stability or complete"):
        validate_active_discovery_advisory(value)
    value["evidence_stability_status"]="STABLE"
    value["hypothesis_space_coverage_complete"]=True
    assert validate_active_discovery_advisory(value)["identifiability_status"]=="UNIQUE_SUPPORTED"

@pytest.mark.parametrize("mutate",[
    lambda x:x.update(posterior_mass_sum=0.8),
    lambda x:x["safety"].update(truth_channels_allowed=True),
    lambda x:x["safety"].update(raw_experiment_payload_forwarded=True),
    lambda x:x["safety"].update(diagnostic_claim_allowed=True),
    lambda x:x["next_experiment"].update(execution_mode="LIVE"),
    lambda x:x["next_experiment"].update(execution_allowed=True),
    lambda x:x.update(extra_untrusted_payload={"command":"fire"}),
])
def test_unsafe_or_inconsistent_advisory_rejected(mutate):
    value=good();mutate(value)
    with pytest.raises(ValueError):validate_active_discovery_advisory(value)

def test_blocked_result_remains_blocked_and_no_claim():
    value=good();value["status"]="BLOCKED";value["admission_issues"]=["insufficient evidence"]
    value["safety"]["truth_quarantine_verified"]=False
    result=validate_active_discovery_advisory(value)
    assert result["status"]=="BLOCKED"
    assert not result["execution_authorized"] and not result["diagnostic_claim_allowed"]


def test_malformed_types_and_negative_cost_refused():
    value=good();value["identifiability_status"]={"state":"UNIQUE_SUPPORTED"}
    with pytest.raises(ValueError):validate_active_discovery_advisory(value)
    value=good();value["next_experiment"]["cost"]=-1
    with pytest.raises(ValueError):validate_active_discovery_advisory(value)
    value=good();value["safety"]["truth_quarantine_verified"]=1
    with pytest.raises(ValueError):validate_active_discovery_advisory(value)
