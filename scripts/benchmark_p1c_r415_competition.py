"""R4.15 exact-source AAS document -> joint portfolio -> DOR integration audit.

Uses the existing authorized synthetic replay fixture, not new flight data.
No LLM calls, no truth labels, no execution. The data and source document
binding is generated here explicitly for the synthetic qualification.
"""
import argparse
import json
import os
from pathlib import Path
from scripts.server import diagnostic_competition_planner as c

def run(output):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):
        raise RuntimeError("exact pinned DOR runtime required")
    source=Path("web/visualization/model-portfolio-synthetic-example.json")
    original=json.loads(source.read_text(encoding="utf-8"))
    replay={k:original[k] for k in c.REPLAY_FIELDS if k not in ("driver","response")}
    replay["driver"]=original["hypotheses"][0]["driver"]
    replay["response"]=original["hypotheses"][0]["response"]
    payload={"authorized":True,
        "document":"command_u 到 response_y 的响应存在动态滞后。\n\ncommand_u 到 response_y 的响应存在双侧饱和平台。",
        "metadata":{"equipment":"synthetic actuator","goal":"Investigate response_y after input changes.",
                    "time_column":"time_s","label_column":"fault_label","context_column":"mode",
                    "observable_confirmed":True,"observations":[{"name":"command_u","unit":"V"},{"name":"response_y","unit":"N"}]}}
    review=c.plan({**payload,"schema":c.PLAN_SCHEMA,"model_focus":False})
    assert review["status"]=="REVIEW_REQUIRED" and len(review["competition_candidates"])==2
    result=c.run(Path.cwd(),{**payload,"schema":c.RUN_SCHEMA,"operator_review_confirmed":True,
                 "reviewed_binding_sha256":review["binding_sha256"],
                 "reviewed_replay_sha256":c.planner.digest(replay),"replay":replay})
    assert result["status"]=="ADVISORY_EXPERIMENT_REVIEW"
    assert result["provider_calls"]==1 and result["generation_calls"]==0
    assert result["active_discovery"]["observations_used"]==0
    assert result["ranking_score"]["expected_structure_information_gain_bits"]>0
    assert result["portfolio_receipt"]["merge_report"]["family_prior_mass"]=={"lagged_response":.5,"saturation":.5}
    artifact={"schema":"AAS-P1C-R415-QUALIFICATION/1","scope":"AUTHORED_SYNTHETIC_SOFTWARE_QUALIFICATION",
              "review":review,"result":result}
    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(artifact,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print("R415_SUMMARY",json.dumps({"candidate_ids":result["competition_candidate_ids"],
          "adapters":{k:v["status"] for k,v in result["portfolio_receipt"]["adapter_statuses"].items()},
          "particles":result["portfolio_receipt"]["merge_report"]["particle_count_after_compression"],
          "family_prior_mass":result["portfolio_receipt"]["merge_report"]["family_prior_mass"],
          "excluded_calibration":result["calibration_replays_excluded"],
          "prospective_experiments":len(result["prospective_experiment_ids"]),
          "experiment":result["recommendation"]["experiment_id"],
          "expected_information_gain_bits":result["ranking_score"]["expected_structure_information_gain_bits"],
          "utility_per_cost":result["ranking_score"]["utility_per_cost"],
          "provider_commit":result["active_discovery"]["provider_commit"],"provider_calls":result["provider_calls"],
          "llm_calls":result["generation_calls"],"tokens":result["input_tokens"]+result["output_tokens"],
          "execution_authorized":result["execution_authorized"]}),flush=True)
    return artifact

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True)
    run(p.parse_args().output)
