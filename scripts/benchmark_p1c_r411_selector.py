"""R4.11 real-local-model evaluation of the bounded candidate-ID selector.

Gold stays outside the prompt. The model may only select IDs produced by the
R4.10 evidence-first extractor or abstain. No retries, cloud fallback, or
candidate generation are permitted in this benchmark.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import time

from scripts.server import diagnostic_hypothesis_evidence as evidence_first
from scripts.server import diagnostic_mechanism_planner as planner


def _signature(candidate):
    return (
        candidate["family"],
        candidate["driver"]["name"],
        candidate["response"]["name"],
    )


def _gold_signatures(case, field="selected"):
    return {
        (row["family"], row["driver"], row["response"])
        for row in case["gold"][field]
    }


def _candidate_signatures(candidates):
    return {_signature(row) for row in candidates}


def run(cases_path, output_path, preflight_only=False):
    raw = Path(cases_path).read_bytes()
    corpus = json.loads(raw)
    if corpus.get("protocol") != "AAS-P1C-R411-SELECTOR-SYNTHETIC/1":
        raise ValueError("invalid frozen selector corpus")
    cases = corpus.get("cases")
    if not isinstance(cases, list) or not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("empty or duplicate selector cases")

    cfg = None
    identity = None
    if not preflight_only:
        cfg = planner.config()
        if not cfg["configured"] or cfg["provider"] != "ollama":
            raise RuntimeError("R4.11 requires local Ollama; no cloud fallback")
        identity = planner._model_identity(cfg)

    rows = []
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        payload = {
            "document": case["document"],
            "authorized": True,
            "metadata": case["metadata"],
        }
        extracted = evidence_first.analyze(payload)
        gold_candidates = _gold_signatures(case, "candidates")
        gold_selected = _gold_signatures(case, "selected")
        actual_candidates = _candidate_signatures(extracted["candidates"])
        extraction_exact = actual_candidates == gold_candidates
        row = {
            "id": case["id"],
            "document_sha256": extracted["document_sha256"],
            "candidate_count": len(extracted["candidates"]),
            "actual_candidate_signatures": sorted([list(x) for x in actual_candidates]),
            "candidate_extraction_exact": extraction_exact,
            "attempted": False,
            "selection_status": None,
            "selected_candidate_ids": [],
            "selected_signatures": [],
            "expected_candidate_signatures": sorted([list(x) for x in gold_candidates]),
            "expected_selected_signatures": sorted([list(x) for x in gold_selected]),
            "clarification_gold": bool(case["gold"]["clarify"]),
            "usage": None,
            "wall_ms": None,
            "selection_error": None,
            "correct": False,
        }
        if not extraction_exact:
            row["selection_status"] = "EXTRACTION_MISMATCH"
            rows.append(row)
            continue
        if preflight_only:
            row["selection_status"] = "PREFLIGHT_ONLY"
            rows.append(row)
            continue

        start = time.perf_counter()
        row["attempted"] = True
        selected = evidence_first.select_candidates(payload, use_cache=False)
        row["wall_ms"] = round(1000 * (time.perf_counter() - start))
        if selected.get("selection_model_identity") not in (None, identity):
            raise RuntimeError("local model identity changed during selector benchmark")
        row["selection_status"] = selected["selection_status"]
        row["selected_candidate_ids"] = selected["selected_candidate_ids"]
        selected_signatures = _candidate_signatures(selected["selected_candidates"])
        row["selected_signatures"] = sorted([list(x) for x in selected_signatures])
        tp = len(selected_signatures & gold_selected)
        fp = len(selected_signatures - gold_selected)
        fn = len(gold_selected - selected_signatures)
        row.update(tp=tp, fp=fp, fn=fn)
        row["usage"] = selected["selection_usage"]
        row["selection_generation_calls"] = selected["selection_generation_calls"]
        row["selection_error"] = selected["selection_error"]
        if case["gold"]["clarify"]:
            row["correct"] = (
                selected["selection_status"] == "CLARIFICATION_REQUIRED"
                and not selected["selected_candidate_ids"]
            )
        else:
            row["correct"] = (
                selected["selection_status"] in ("SELECTED_LOCALLY", "SELECTED_BY_MODEL")
                and _candidate_signatures(selected["selected_candidates"]) == gold_selected
            )
        rows.append(row)
        report = _report(corpus, raw, rows, cfg, identity, preflight_only)
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        print(case["id"], row["selection_status"], row["usage"], row["correct"], flush=True)

    report = _report(corpus, raw, rows, cfg, identity, preflight_only)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
                      encoding="utf-8")
    return report


def _report(corpus, raw, rows, cfg, identity, preflight_only):
    attempted = [r for r in rows if r["attempted"]]
    known = [r for r in attempted if r["usage"] and all(
        type(r["usage"].get(k)) is int and r["usage"][k] >= 0
        for k in ("input_tokens", "output_tokens"))]
    wall = [r["wall_ms"] for r in attempted if isinstance(r["wall_ms"], int)]
    calls = sum(r.get("selection_generation_calls", 0) for r in rows)
    correct = sum(bool(r["correct"]) for r in rows)
    clarifications = [r for r in rows if r["clarification_gold"]]
    return {
        "protocol": "AAS-P1C-R411-REAL-LOCAL-SELECTOR/1",
        "mode": "PREFLIGHT_ONLY" if preflight_only else "REAL_LOCAL_OLLAMA",
        "corpus_sha256": hashlib.sha256(raw).hexdigest(),
        "model": cfg["model"] if cfg else None,
        "model_identity": identity,
        "cohort_cases": len(corpus["cases"]),
        "completed_cases": len(rows),
        "max_output_tokens_per_model_call": 64,
        "rows": rows,
        "summary": {
            "candidate_extraction_exact_cases": sum(r["candidate_extraction_exact"] for r in rows),
            "correct_selection_or_abstention_cases": correct,
            "accuracy": correct / len(rows) if rows else None,
            "clarification_cases": len(clarifications),
            "correct_clarifications": sum(r["correct"] for r in clarifications),
            "selected_tp": sum(r.get("tp", 0) for r in rows),
            "selected_fp": sum(r.get("fp", 0) for r in rows),
            "selected_fn": sum(r.get("fn", 0) for r in rows),
            "selection_precision": (
                sum(r.get("tp", 0) for r in rows)
                / max(1, sum(r.get("tp", 0) + r.get("fp", 0) for r in rows))
            ),
            "selection_recall": (
                sum(r.get("tp", 0) for r in rows)
                / max(1, sum(r.get("tp", 0) + r.get("fn", 0) for r in rows))
            ),
            "model_calls": calls,
            "attempted_cases": len(attempted),
            "measured_usage_cases": len(known),
            "input_tokens": sum(r["usage"]["input_tokens"] for r in known) if known else None,
            "output_tokens": sum(r["usage"]["output_tokens"] for r in known) if known else None,
            "total_tokens": sum(r["usage"]["input_tokens"] + r["usage"]["output_tokens"]
                                for r in known) if known else None,
            "median_wall_ms": median(wall) if wall else None,
            "usage_unknown_cases": len(attempted) - len(known),
        } if not preflight_only else None,
        "limits": (
            "Authored synthetic candidate-selection fixtures; not independent domain-expert "
            "adjudication or equipment data. Gold is evaluation-only and not model input. "
            "The model selects only from source-bound candidate IDs. No retry or cloud fallback. "
            "Correct selection is not physical diagnosis."
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="tests/p1c_r411_selector_cases.json")
    parser.add_argument("--output", required=True)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    run(args.cases, args.output, args.preflight_only)
