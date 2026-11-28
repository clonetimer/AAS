"""Strict AAS-side validator for DOR ISGN Active Discovery advisory receipts.

Consumes only the published advisory contract. Never runs ISGN, forwards
experiment payloads, or upgrades an advisory into a diagnosis/experiment.
"""
from __future__ import annotations
import math

CONTRACT="DOR-ISGN-ACTIVE-DISCOVERY-ADVISORY/1.0"
OUTPUT_SCHEMA="AAS-DOR-ACTIVE-DISCOVERY-RECEIPT/1"
REQUIRED={"contract","status","candidate_structures","posterior_mass_sum",
          "identifiability_status","evidence_stability_status",
          "hypothesis_space_coverage_complete","remaining_discriminating_experiments",
          "admission_issues","safety","reason"}
OPTIONAL={"next_experiment","predictive_adequacy"}
SAFETY_FALSE=("truth_channels_allowed","diagnostic_claim_allowed",
              "fault_identification_allowed","root_cause_claim_allowed",
              "mechanism_identity_certified","proposal_is_evidence",
              "experiment_execution_allowed","raw_experiment_payload_forwarded")
IDENTIFIABILITY={"UNIQUE_SUPPORTED","ALTERNATIVES","UNIDENTIFIABLE","HYPOTHESIS_CLASS_INADEQUATE",None}
STABILITY={"STABLE","UNSTABLE","INSUFFICIENT",None}

def _number(value,name,*,nullable=False):
    if nullable and value is None:return None
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
        raise ValueError("DOR advisory "+name+" must be finite")
    return float(value)

def _strings(value,name,*,unique=False):
    if not isinstance(value,list) or any(not isinstance(x,str) or not x.strip() for x in value):
        raise ValueError("DOR advisory "+name+" must be a string list")
    if unique and len(set(value))!=len(value):
        raise ValueError("DOR advisory "+name+" contains duplicates")
    return list(value)

def validate_active_discovery_advisory(value):
    """Return a minimized, non-executable receipt or reject unsafe claims."""
    if not isinstance(value,dict) or not REQUIRED.issubset(value) or set(value)-REQUIRED-OPTIONAL:
        raise ValueError("DOR Active Discovery advisory fields do not match contract")
    if value["contract"]!=CONTRACT or value["status"] not in ("ADVISORY_ONLY","BLOCKED"):
        raise ValueError("DOR Active Discovery advisory contract/status invalid")
    if not isinstance(value["reason"],str) or not value["reason"].strip():
        raise ValueError("DOR advisory reason is required")
    ident=value["identifiability_status"];stability=value["evidence_stability_status"]
    if (ident is not None and (not isinstance(ident,str) or ident not in IDENTIFIABILITY)) or (stability is not None and (not isinstance(stability,str) or stability not in STABILITY)):
        raise ValueError("DOR advisory identifiability/stability state invalid")
    if type(value["hypothesis_space_coverage_complete"]) is not bool:
        raise ValueError("DOR advisory coverage flag invalid")
    issues=_strings(value["admission_issues"],"admission_issues")
    experiments=_strings(value["remaining_discriminating_experiments"],"remaining_discriminating_experiments",unique=True)
    rows=value["candidate_structures"]
    if not isinstance(rows,list):raise ValueError("DOR advisory candidate_structures must be a list")
    candidates=[];seen=set();mass=0.0
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"structure_id","posterior_mass"}:
            raise ValueError("DOR advisory candidate structure fields invalid")
        sid=row["structure_id"];m=_number(row["posterior_mass"],"posterior_mass")
        if not isinstance(sid,str) or not sid.strip() or sid in seen or not 0<=m<=1:
            raise ValueError("DOR advisory candidate id/mass invalid")
        seen.add(sid);mass+=m;candidates.append({"structure_id":sid,"posterior_mass":m})
    declared=_number(value["posterior_mass_sum"],"posterior_mass_sum")
    if not 0<=declared<=1.000001 or abs(mass-declared)>1e-6:
        raise ValueError("DOR advisory posterior mass does not match candidate rows")
    safety=value["safety"]
    safety_keys=set(SAFETY_FALSE)|{"truth_quarantine_verified"}
    if not isinstance(safety,dict) or set(safety)!=safety_keys:
        raise ValueError("DOR advisory safety fields invalid")
    if any(safety[k] is not False for k in SAFETY_FALSE) or type(safety["truth_quarantine_verified"]) is not bool:
        raise ValueError("DOR advisory violates truth/diagnosis/execution firewall")
    if value["status"]=="ADVISORY_ONLY":
        if not candidates or issues or abs(declared-1.0)>1e-6 or safety["truth_quarantine_verified"] is not True:
            raise ValueError("DOR advisory-only result lacks posterior or quarantine proof")
        if value["identifiability_status"]=="UNIQUE_SUPPORTED" and (
            value["evidence_stability_status"]!="STABLE" or value["hypothesis_space_coverage_complete"] is not True):
            raise ValueError("DOR unique mechanism lacks stability or complete hypothesis coverage")
    next_experiment=value.get("next_experiment")
    if next_experiment is not None:
        keys={"experiment_id","execution_mode","repeats","cost","safety_eligible","execution_allowed"}
        if not isinstance(next_experiment,dict) or set(next_experiment)!=keys:
            raise ValueError("DOR next_experiment fields invalid")
        if not isinstance(next_experiment["experiment_id"],str) or not next_experiment["experiment_id"].strip():
            raise ValueError("DOR experiment id invalid")
        if next_experiment["execution_mode"] not in ("ADVISORY_ONLY","OFFLINE_REPLAY","SIMULATION"):
            raise ValueError("DOR LIVE/unknown experiment mode is forbidden")
        if type(next_experiment["repeats"]) is not int or next_experiment["repeats"]<0:
            raise ValueError("DOR experiment repeats invalid")
        cost=_number(next_experiment["cost"],"experiment cost",nullable=True)
        if cost is not None and cost<0:raise ValueError("DOR experiment cost cannot be negative")
        if type(next_experiment["safety_eligible"]) is not bool or next_experiment["execution_allowed"] is not False:
            raise ValueError("DOR experiment must remain non-executable")
        next_experiment={k:next_experiment[k] for k in keys}
    adequacy=value.get("predictive_adequacy")
    if adequacy is not None:
        allowed={"status","truth_channels_allowed","min_mahalanobis","threshold","nearest_structure","nearest_particle"}
        if not isinstance(adequacy,dict) or not {"status","truth_channels_allowed"}.issubset(adequacy) or set(adequacy)-allowed:
            raise ValueError("DOR predictive adequacy fields invalid")
        if adequacy["status"] not in ("ADEQUATE","HYPOTHESIS_CLASS_INADEQUATE") or adequacy["truth_channels_allowed"] is not False:
            raise ValueError("DOR predictive adequacy cannot use truth channels")
        for key in ("min_mahalanobis","threshold"):
            if key in adequacy:_number(adequacy[key],key)
        for key in ("nearest_structure","nearest_particle"):
            if key in adequacy and (not isinstance(adequacy[key],str) or not adequacy[key].strip()):
                raise ValueError("DOR predictive adequacy reference invalid")
        adequacy=dict(adequacy)
    return {"schema":OUTPUT_SCHEMA,"source_contract":CONTRACT,"status":value["status"],
            "candidate_structures":candidates,"posterior_mass_sum":declared,
            "identifiability_status":value["identifiability_status"],
            "evidence_stability_status":value["evidence_stability_status"],
            "hypothesis_space_coverage_complete":value["hypothesis_space_coverage_complete"],
            "remaining_discriminating_experiments":experiments,"admission_issues":issues,
            "next_experiment":next_experiment,"predictive_adequacy":adequacy,
            "safety":{k:safety[k] for k in safety_keys},"reason":value["reason"],
            "diagnostic_claim_allowed":False,"mechanism_identity_certified":False,
            "execution_authorized":False,"proposal_is_evidence":False}
