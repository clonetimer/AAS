"""Actual grouped ISGN EIG on an intentionally discriminating synthetic bank.
This is prospective, one-next-observation expected gain vs cost, not an
empirical missed-detection or cumulative multi-step budget curve."""
import argparse
import json
import os
from pathlib import Path
from scripts.server import diagnostic_active_discovery as d
from tests.test_p1c_r416_family_budget import bank_request

def run(output):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):raise RuntimeError("exact pinned DOR runtime required")
    req=bank_request();result=d.run_offline(Path.cwd(),req)
    a=result["family_analysis"]
    assert a["best_utility_per_cost_experiment_id"]=="between"
    assert result["generation_calls"]==0
    artifact={"schema":"AAS-P1C-R416-FAMILY-BUDGET-QUALIFICATION/1",
              "scope":"AUTHORED_SYNTHETIC_ONE_STEP_PRIOR_PREDICTIVE",
              "provider_calls":1,"request_sha256":result["request_sha256"],"provider_commit":result["provider_commit"],
              "structure_scores":result["ranked_experiments"],"family_analysis":a,
              "llm_calls":0,"tokens":0,"execution_authorized":False}
    p=Path(output);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(artifact,indent=2,allow_nan=False),encoding="utf-8")
    print("R416_BUDGET",json.dumps(artifact),flush=True)
    return artifact

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);run(p.parse_args().output)
