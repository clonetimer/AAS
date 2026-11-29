"""Run the shared-split lagged-vs-saturation portfolio through pinned ISGN/DOR."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_model_portfolio as portfolio

def run(request_path,output):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        raise RuntimeError("exact pinned ISGN/DOR runtime is required")
    request=json.loads(Path(request_path).read_text(encoding="utf-8"))
    active,receipt=portfolio.build_active_request(request)
    result=discovery.run_offline(Path.cwd(),active)
    artifact={
        "protocol":"AAS-JOINT-MECHANISM-PORTFOLIO/1",
        "scope":"SYNTHETIC_SOFTWARE_QUALIFICATION_NOT_DEVICE_VALIDATION",
        "llm_calls":0,"llm_input_tokens":0,"llm_output_tokens":0,
        "active_discovery_calls":1,
        "portfolio_receipt":receipt,
        "planning_scope_note":receipt["planning_scope_note"],
        "active_discovery":{
            "initial_entropy_bits":result["initial_entropy_bits"],
            "posterior_entropy_bits":result["posterior_entropy_bits"],
            "structure_prior_weights":result["structure_prior_weights"],
            "identifiability_status":result["advisory"]["identifiability_status"],
            "evidence_stability_status":result["advisory"]["evidence_stability_status"],
            "predictive_adequacy":(result["advisory"].get("predictive_adequacy") or {}).get("status"),
            "next_experiment":result["advisory"]["next_experiment"],
            "ranked_experiments":result["ranked_experiments"],
            "physical_truth_verified":result["physical_truth_verified"]
        }
    }
    Path(output).write_text(json.dumps(artifact,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print(json.dumps({
        "active_discovery_calls":1,
        "llm_calls":0,
        "adapter_statuses":{k:v["status"] for k,v in receipt["adapter_statuses"].items()},
        "particle_count_before":receipt["merge_report"]["particle_count_before_compression"],
        "particle_count_after":receipt["merge_report"]["particle_count_after_compression"],
        "cross_family_selection":receipt["cross_family_validation"]["selection_status"],
        "selected_model":receipt["cross_family_validation"]["selected_model"],
        "candidate_statuses":{x["model"]:x["status"] for x in receipt["cross_family_validation"]["candidate_gate_results"]},
        "pairwise_comparisons":receipt["cross_family_validation"]["pairwise_comparison_count"],
        "prior_entropy_bits":result["initial_entropy_bits"],
        "posterior_entropy_bits":result["posterior_entropy_bits"],
        "identifiability":result["advisory"]["identifiability_status"],
        "next_experiment":(result["advisory"]["next_experiment"] or {}).get("experiment_id")
    },ensure_ascii=False),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--request",default="web/visualization/model-portfolio-synthetic-example.json")
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    run(args.request,args.output)
