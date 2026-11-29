"""Synthetic robustness matrix for the bounded static saturation adapter.

Only cases that pass the solver's excitation/plateau contract are sent through
the exact pinned ISGN/DOR worker. Evaluator-only case labels never enter the
solver request or particle bank.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_saturation_solver as solver
from tests.test_p1c_saturation_solver import fixture

CASES=(
    {"name":"clean_two_sided_saturation","mode":"saturated","noise":.008,"weak":False},
    {"name":"higher_noise","mode":"saturated","noise":.035,"weak":False},
    {"name":"linear_no_plateaus","mode":"linear","noise":.008,"weak":False},
    {"name":"insufficient_input_range","mode":"saturated","noise":.008,"weak":True},
    {"name":"direction_dependent_hysteresis","mode":"hysteresis","noise":.008,"weak":False},
    {"name":"one_sided_saturation","mode":"one_sided","noise":.008,"weak":False}
)

def run(output):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        raise RuntimeError("exact pinned ISGN runtime is required")
    rows=[]
    for spec in CASES:
        request=fixture(mode=spec["mode"],noise=spec["noise"],weak=spec["weak"])
        try:
            active,receipt=solver.build_active_request(request)
        except ValueError as exc:
            rows.append({"case":spec["name"],"solver_status":"ABSTAINED_BEFORE_ISGN",
                "reason":str(exc),"isgn_executed":False,"model_tokens":0})
            continue
        isgn=discovery.run_offline(Path.cwd(),active)
        validation=receipt["validation_report"]
        rows.append({"case":spec["name"],"solver_status":validation["selection_status"],
            "selected_model":validation["selected_model"],
            "lower_limit":receipt["full_data_fit"]["lower_limit"],
            "upper_limit":receipt["full_data_fit"]["upper_limit"],
            "plateau_slope_ratio":receipt["full_data_fit"]["plateau_slope_ratio"],
            "validation_gain":validation["median_relative_rmse_gain"],
            "gain_interval":validation["relative_gain_confidence_interval"],
            "directional_dependence_suspected":validation["directional_consistency"]["directional_dependence_suspected"],
            "isgn_executed":True,
            "isgn_identifiability":isgn["advisory"]["identifiability_status"],
            "evidence_stability":isgn["advisory"]["evidence_stability_status"],
            "predictive_adequacy":(isgn["advisory"].get("predictive_adequacy") or {}).get("status"),
            "next_experiment":isgn["advisory"]["next_experiment"],
            "model_tokens":isgn["input_tokens"]+isgn["output_tokens"],
            "hypothesis_space_coverage_complete":False})
    result={"protocol":"AAS-STATIC-SATURATION-ROBUSTNESS/1",
        "scope":"SYNTHETIC_SOFTWARE_QUALIFICATION_NOT_DEVICE_VALIDATION",
        "cases":len(rows),"llm_calls":0,"training_validation_calibration_disjoint":True,
        "validation_not_used_for_fit_or_isgn":True,"results":rows}
    Path(output).write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print(json.dumps({"cases":len(rows),"results":[{"case":x["case"],"status":x["solver_status"],
        "selected_model":x.get("selected_model"),"directional_dependence":x.get("directional_dependence_suspected"),
        "isgn_identifiability":x.get("isgn_identifiability")} for x in rows]},ensure_ascii=False),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True)
    run(parser.parse_args().output)
