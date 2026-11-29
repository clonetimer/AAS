"""Prior-predictive joint model-discrimination design with no calibration observations.

This is a synthetic software qualification: the planner must rank a positive
information-gain experiment from the lagged-vs-saturation particle bank before
any observation is supplied. No LLM, live telemetry or actuator execution.
"""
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
    # Adapter contracts consume calibration replays to produce their fit
    # receipts, but these replays are already consumed and must not be offered
    # again as future designs. Remove their observations, candidates and bank
    # entries; this isolates prior-predictive discrimination over new probes.
    calibration_ids={row["experiment_id"] for row in request["experiments"] if "observed_output" in row}
    active["observations"]=[]
    active["experiments"]=[row for row in active["experiments"] if row["experiment_id"] not in calibration_ids]
    active["bank"]=[row for row in active["bank"] if row["experiment_id"] not in calibration_ids]
    if not active["experiments"] or any(row["experiment_id"] in calibration_ids for row in active["experiments"]):
        raise AssertionError("calibration replay leaked into the prospective experiment candidate set")
    discovery.validate_request(active)
    result=discovery.run_offline(Path.cwd(),active)
    ranked=result["ranked_experiments"]
    positive=[x for x in ranked if x.get("utility_per_cost",0.0)>1e-9]
    next_experiment=result["advisory"]["next_experiment"]
    if not positive or not next_experiment:
        raise AssertionError("joint model portfolio failed to propose a positive-EIG prior-predictive experiment")
    if next_experiment["experiment_id"] in calibration_ids or any(
        x["experiment_id"] in calibration_ids for x in ranked):
        raise AssertionError("planner recommended or ranked an already-consumed calibration replay")
    selected_score=next(x for x in ranked if x["experiment_id"]==next_experiment["experiment_id"])
    artifact={
        "protocol":"AAS-PRIOR-PREDICTIVE-MODEL-DISCRIMINATION/1",
        "scope":"SYNTHETIC_SOFTWARE_QUALIFICATION_NOT_DEVICE_EXPERIMENT",
        "observations_used":0,"calibration_replays_excluded_from_candidates":len(calibration_ids),
        "candidate_experiment_ids":[x["experiment_id"] for x in active["experiments"]],"llm_calls":0,"llm_input_tokens":0,"llm_output_tokens":0,
        "active_discovery_calls":1,
        "family_prior_mass":receipt["merge_report"]["family_prior_mass"],
        "particle_count":len(active["particles"]),
        "initial_structure_entropy_bits":result["initial_entropy_bits"],
        "posterior_structure_entropy_bits":result["posterior_entropy_bits"],
        "ranked_experiments":ranked,
        "recommended_experiment":next_experiment,
        "recommended_utility_per_cost":selected_score["utility_per_cost"],
        "expected_structure_information_gain_bits":selected_score["expected_structure_information_gain_bits"],
        "recommendation_is_advisory_only":True,
        "execution_authorized":False,
        "physical_mechanism_certified":False,
        "hypothesis_space_coverage_complete":False
    }
    Path(output).write_text(json.dumps(artifact,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print(json.dumps({"observations_used":0,"llm_calls":0,
        "initial_entropy_bits":result["initial_entropy_bits"],
        "recommended_experiment":next_experiment["experiment_id"],
        "utility_per_cost":selected_score["utility_per_cost"],
        "ranked_count":len(ranked)},ensure_ascii=False),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--request",default="web/visualization/model-portfolio-synthetic-example.json")
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    run(args.request,args.output)
