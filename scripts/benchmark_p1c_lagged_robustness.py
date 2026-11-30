"""Robustness matrix for the bounded ARX(1) lagged solver and actual ISGN.

All cases are synthetic. Evaluator-only true delays and drift flags never enter
the solver request or ISGN particle bank. Requires the pinned DOR/ISGN runtime.
"""
from __future__ import annotations
import argparse
import json
import os
import random
from pathlib import Path
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_lagged_solver as solver

CASES=(
    {"name":"clean_dt_0p1","dt":0.1,"delay":1,"amplitude":1.0,"noise":0.002,"drift":False},
    {"name":"fast_sample_dt_0p05","dt":0.05,"delay":2,"amplitude":1.0,"noise":0.002,"drift":False},
    {"name":"high_noise","dt":0.1,"delay":1,"amplitude":1.0,"noise":0.03,"drift":False},
    {"name":"weak_excitation_high_noise","dt":0.1,"delay":1,"amplitude":0.05,"noise":0.03,"drift":False},
    {"name":"within_episode_parameter_drift","dt":0.1,"delay":1,"amplitude":1.0,"noise":0.002,"drift":True}
)

def _profile(seed,amplitude,n=96):
    rng=random.Random(seed)
    blocks=[rng.choice((-1.0,-0.5,0.5,1.0)) for _ in range((n+3)//4)]
    return [amplitude*blocks[min(i//4,len(blocks)-1)] for i in range(n)]

def _sequence(seed,delay,dt,amplitude,noise,*,drift=False,pole=0.76,gain=0.21,n=96):
    rng=random.Random(20261128+seed*7919)
    u=_profile(31000+seed,amplitude,n)
    y=[];previous=0.0
    for t in range(n):
        current_pole,current_gain=pole,gain
        if drift and t>=n//2:
            current_pole,current_gain=0.42,0.36
        delayed=u[t-delay] if t>=delay else 0.0
        previous=0.1*amplitude+current_pole*previous+current_gain*delayed+rng.gauss(0.0,noise)
        y.append(previous)
    return {"time_s":[round(i*dt,9) for i in range(n)],"input":u,"output":y}

def build_case(spec):
    dt=spec["dt"];delay=spec["delay"];amp=spec["amplitude"];noise=spec["noise"]
    train=[]
    for i in range(8):
        row=_sequence(i,delay,dt,amp,noise)
        train.append({"sequence_id":"train_"+str(i),"scenario_id":"train_scenario_"+str(i),
            "role":"TRAIN_NORMAL_SIMULATION",**row})
    validation=[]
    for i in range(8):
        row=_sequence(20+i,delay,dt,amp,noise,drift=spec["drift"])
        validation.append({"sequence_id":"validation_"+str(i),"scenario_id":"validation_scenario_"+str(i),
            "role":"VALIDATION_NORMAL_SIMULATION",**row})
    calibrations=[_sequence(50+i,delay,dt,amp,noise) for i in range(2)]
    probe=_profile(31052,amp)
    req={
        "schema":solver.SCHEMA,"authorized":True,"source":"OPERATOR_DECLARED_SIMULATION_REPLAY",
        "truth_quarantine":{"truth_channels_allowed":False,"held_out_truth_loaded":False,"true_structure_loaded":False},
        "hypothesis":{"id":"H_lag","family":"lagged_response",
            "driver":{"id":"C1","name":"input_u","unit":"V"},
            "response":{"id":"C2","name":"output_y","unit":"degC"},
            "support_status":"HYPOTHESIS_ONLY","scope":"lagged",
            "evidence":[{"id":"S1","text":"响应相对于输入存在可观察的时间滞后。"}],
            "contradictions":[],"assumption_codes":["time_history"],"signal_codes":["lag_response"],
            "simulator_contract":{"adapter":"NEW_SOLVER_ADAPTER_REQUIRED","ready_for_isgn":False},
            "proposal_is_evidence":False,"execution_authorized":False},
        "source_evidence":[{"id":"S1","text":"响应相对于输入存在可观察的时间滞后。"}],
        "training_sequences":train,"validation_sequences":validation,"max_delay_samples":3,
        "experiments":[
            *[{"experiment_id":"calibration_replay_"+str(i),"input_profile":row["input"],
               "initial_input":0.0,"initial_output":0.0,"repeats":1,"unit_cost":0.2,
               "execution_mode":"OFFLINE_REPLAY","safety_eligible":True,
               "observed_output":row["output"],"observation_role":"SIMULATION_REPLAY_CALIBRATION",
               "scenario_id":"calibration_scenario_"+str(i)} for i,row in enumerate(calibrations)],
            {"experiment_id":"probe","input_profile":probe,"initial_input":0.0,"initial_output":0.0,
             "repeats":1,"unit_cost":1.0,"execution_mode":"SIMULATION","safety_eligible":True}
        ],
        "remaining_budget":1.0
    }
    return req,{"name":spec["name"],"true_delay_samples":delay,"sample_interval_s":dt,
        "input_amplitude":amp,"noise_std":noise,"parameter_drift_in_validation":spec["drift"]}

def run(output):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        raise RuntimeError("exact pinned ISGN runtime is required")
    rows=[]
    for spec in CASES:
        request,evaluator=build_case(spec)
        active,receipt=solver.build_active_request(request)
        # True delay/drift metadata is kept outside the solver request.
        isgn=discovery.run_offline(Path.cwd(),active)
        validation=receipt["validation_report"]
        rows.append({"case":evaluator,"validation":validation,
            "training_fit_rmse_by_delay":{str(x["delay_samples"]):x["median_train_rmse"] for x in receipt["delay_structures"]},
            "isgn":{"posterior_entropy_bits":isgn["posterior_entropy_bits"],
                "identifiability_status":isgn["advisory"]["identifiability_status"],
                "evidence_stability_status":isgn["advisory"]["evidence_stability_status"],
                "predictive_adequacy":isgn["advisory"].get("predictive_adequacy"),
                "advisory_reason":isgn["advisory"]["reason"],
                "candidate_structures":isgn["advisory"]["candidate_structures"],
                "next_experiment":isgn["advisory"]["next_experiment"],
                "model_tokens":isgn["input_tokens"]+isgn["output_tokens"]}})
    summary={
        "scope":"SYNTHETIC_ROBUSTNESS_MATRIX_NOT_DEVICE_QUALIFICATION",
        "protocol":"AAS-LAGGED-ROBUSTNESS/1",
        "cases":len(rows),
        "training_validation_calibration_scenario_ids_disjoint":True,
        "validation_not_used_for_fit_or_isgn":True,
        "all_llm_calls":0,
        "results":rows
    }
    Path(output).write_text(json.dumps(summary,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print(json.dumps({"cases":len(rows),"results":[{"name":x["case"]["name"],
        "selected_delay":x["validation"]["selected_delay_samples"],
        "selection_status":x["validation"]["selection_status"],
        "drift_suspected":x["validation"]["distribution_shift"]["drift_suspected"],
        "isgn_identifiability":x["isgn"]["identifiability_status"],
        "evidence_stability":x["isgn"]["evidence_stability_status"],
        "predictive_adequacy":(x["isgn"]["predictive_adequacy"] or {}).get("status"),
        "advisory_reason":x["isgn"]["advisory_reason"]} for x in rows]},ensure_ascii=False),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True)
    run(parser.parse_args().output)
