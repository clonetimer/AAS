"""Offline R4.12 evaluation on unchanged R4.11 development cases.

Reports the actual local decisions, costs, errors, source receipt and DAG
scope. No model, cloud, retry, or protected data. Not an independent holdout.
"""
import argparse
import hashlib
import json
from pathlib import Path

from scripts.server import diagnostic_hypothesis_evidence as e


def signatures(rows):
    return {(x["family"], x["driver"]["name"], x["response"]["name"]) for x in rows}


def gold_signatures(rows):
    return {(x["family"], x["driver"], x["response"]) for x in rows}


def run(cases_path, output_path):
    raw = Path(cases_path).read_bytes()
    corpus = json.loads(raw)
    if corpus.get("protocol") != "AAS-P1C-R411-SELECTOR-SYNTHETIC/1":
        raise ValueError("wrong cohort protocol")
    rows = []
    for case in corpus["cases"]:
        result = e.select_grounded_candidates({"document": case["document"],
            "authorized": True, "metadata": case["metadata"]})
        gold = gold_signatures(case["gold"]["selected"])
        actual = signatures(result["selected_candidates"])
        pool_exact = signatures(result["candidates"]) == gold_signatures(case["gold"]["candidates"])
        correct = pool_exact and ((result["selection_status"] == "CLARIFICATION_REQUIRED" and not actual)
                    if case["gold"]["clarify"] else
                    result["selection_status"] == "SELECTED_LOCALLY" and actual == gold)
        tasks = result["advisory_plan"]["tasks"]
        assert not result["execution_authorized"]
        assert all(not t["execution_authorized"] and
                   set(t["candidate_ids"]).issubset(result["selected_candidate_ids"]) for t in tasks)
        assert result["selection_generation_calls"] == 0
        rows.append({"id": case["id"], "candidate_extraction_exact": pool_exact,
            "expected": sorted(gold), "selected": sorted(actual),
            "status": result["selection_status"], "correct": bool(correct),
            "clarification_gold": case["gold"]["clarify"],
            "tp": len(actual & gold), "fp": len(actual - gold), "fn": len(gold - actual),
            "usage": result["selection_current_usage"],
            "grounding": result["goal_grounding"],
            "selection_receipt": result["selection_receipt"],
            "selection_receipt_sha256": result["selection_receipt_sha256"],
            "tasks": tasks})
    summary = {"cases": len(rows), "exact_cases": sum(r["correct"] for r in rows),
               "candidate_pool_exact_cases": sum(r["candidate_extraction_exact"] for r in rows),
               "correct_clarifications": sum(r["correct"] and r["clarification_gold"] for r in rows),
               "clarification_cases": sum(r["clarification_gold"] for r in rows),
               "tp": sum(r["tp"] for r in rows), "fp": sum(r["fp"] for r in rows),
               "fn": sum(r["fn"] for r in rows), "model_calls": 0,
               "input_tokens": sum(r["usage"]["input_tokens"] for r in rows),
               "output_tokens": sum(r["usage"]["output_tokens"] for r in rows)}
    report = {"schema": "AAS-P1C-R412-LOCAL-EVAL/1", "cohort_sha256": hashlib.sha256(raw).hexdigest(),
              "scope": "REUSED_AUTHORED_DEVELOPMENT_CASES_NOT_INDEPENDENT_HOLDOUT",
              "summary": summary, "rows": rows}
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default="tests/p1c_r411_selector_cases.json")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    run(args.cases, args.output)
