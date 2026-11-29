"""R4.9: paired, bounded real-local-model comparison; no cloud or retries.

A: full document, full schema.
B: retrieved context, full schema.
C: retrieved context, family-pruned schema.
D: C plus compact hypothesis IR and constrained evidence/channel IDs.

All four arms use the same local semantic validator and advisory compiler.
Only D reconstructs registry-derived requirement codes instead of generating
them. Gold is loaded separately and used only after each model response.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import time

from scripts import p1c_r49_evaluation as metrics
from scripts.server import diagnostic_document_hypothesis as dh
from scripts.server import diagnostic_document_planner as dp
from scripts.server import diagnostic_hypothesis_expansion as h
from scripts.server import diagnostic_mechanism_planner as p

ARMS = ("A_full", "B_retrieval", "C_pruned", "D_compact")
SYSTEM = h.SYSTEM + "\nm 为本次可见原文证据。证据不充分时应澄清；不要把未提供的内容当成不存在。"
COMPACT_SYSTEM = (
    SYSTEM.replace(
        "若时间历史、饱和、迟滞或工况分段信息缺失，必须在assumption_codes中明确标出，不能假定满足。",
        "若时间历史、饱和、迟滞或工况分段信息缺失，提出核查问题，不能假定满足。",
    ) + "\n不要输出 assumption_codes 或 signal_codes；本机将按结构族补齐待核查要求。"
)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prepare_case(case):
    meta, _, channels, _ = p.build_input({
        **case["metadata"], "mechanism": "R49 synthetic benchmark",
    })
    source = case["document"]
    full = {}
    for match in dp.CLAUSE.finditer(source):
        if match.group().strip():
            full["S" + str(len(full) + 1)] = match.group()
    compact_payload = lambda ev: p.compact({
        "e": meta["equipment"], "g": meta["goal"],
        "m": [[key, val] for key, val in ev.items()],
        "c": [[key, row["name"], row["unit"]] for key, row in channels.items()],
    })
    prepared = dh._prepare_context({
        "document": source, "authorized": True, "metadata": case["metadata"],
    })
    retrieved = prepared["evidence_map"] if prepared["status"] == "READY" else {}
    specs = {}
    for arm in ARMS:
        is_full = arm == ARMS[0]
        evidence = full if is_full else retrieved
        allowed = h.FAMILIES if arm in ARMS[:2] else h.route_families(evidence)
        schema = h.SCHEMA if arm in ARMS[:2] else h.schema_for_families(allowed)
        if arm == ARMS[3]:
            schema = metrics.compact_schema(schema, channels, evidence)
        content = compact_payload(evidence)
        status = "READY"
        if not is_full and prepared["status"] != "READY":
            status = "LOCAL_ABSTENTION_" + prepared["reason"]
        elif len(content.encode("utf-8")) > h.MAX_INPUT_BYTES:
            status = "SKIPPED_INPUT_BUDGET"
        specs[arm] = {
            "status": status, "meta": meta, "channels": channels, "evidence": evidence,
            "allowed": allowed, "schema": schema,
            "messages": [{"role": "system", "content": COMPACT_SYSTEM if arm == ARMS[3] else SYSTEM},
                         {"role": "user", "content": content}],
        }
    return specs


def describe(case, spec):
    expected = {r["family"] for r in case["gold"]["required"]}
    return {
        "status": spec["status"], "attempted": False, "usage": None,
        "context_bytes": sum(len(t.encode("utf-8")) for t in spec["evidence"].values()),
        "prompt_bytes": sum(len(m["content"].encode("utf-8")) for m in spec["messages"]),
        "schema_bytes": len(p.compact(spec["schema"]).encode("utf-8")),
        "evidence_coverage": metrics.evidence_coverage(case["gold"], spec["evidence"]),
        "required_family_routing_recall": (
            len(expected & set(spec["allowed"])) / len(expected) if expected else None),
        "routed_families": list(spec["allowed"]),
        "prompt_sha256": p.digest(spec["messages"]),
        "schema_sha256": p.digest(spec["schema"]),
        "score": None,
    }


def run_arm(case, arm, spec, cfg, identity):
    row = describe(case, spec)
    if spec["status"] != "READY":
        if spec["status"].startswith("LOCAL_ABSTENTION_"):
            row["score"] = metrics.score(case["gold"], [], ["missing_evidence"],
                                         h.compile_advisory_plan([]))
        return row
    if p._model_identity(cfg) != identity:
        raise RuntimeError("local model identity changed before inference")
    start = time.perf_counter()
    row["attempted"] = True
    try:
        # Match the production Ollama request, while retaining usage even if
        # the model stops at its output ceiling or emits invalid JSON.
        data = p._http("ollama", cfg["port"], "/api/chat", {
            "model": cfg["model"], "messages": spec["messages"],
            "format": spec["schema"], "stream": False,
            "options": {"temperature": 0, "seed": 17, "num_ctx": 8192,
                        "num_predict": h.MAX_OUTPUT},
            "keep_alive": "5m",
        })
    except (ValueError, OSError, TypeError) as exc:
        row.update(status="PROVIDER_ERROR", error=str(exc)[:180],
                   wall_ms=round(1000 * (time.perf_counter() - start)))
        return row
    row["wall_ms"] = round(1000 * (time.perf_counter() - start))
    if p._model_identity(cfg) != identity:
        raise RuntimeError("local model identity changed during inference")
    if not isinstance(data, dict):
        row["status"] = "INVALID_PROVIDER_ENVELOPE"
        return row
    row["usage"] = {k: p._count(data.get(field)) for k, field in (
        ("input_tokens", "prompt_eval_count"), ("output_tokens", "eval_count"),
        ("cached_input_tokens", "prompt_eval_cached_count"),
    )}
    row["actual_model"] = data.get("model")
    row["done_reason"] = data.get("done_reason")
    msg = data.get("message")
    raw = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(raw, str):
        row["raw_response_sha256"] = _sha(raw)
        # The corpus contains only authored synthetic text. Preserve bounded
        # outputs for independent audit, including malformed responses.
        row["raw_response"] = raw[:16000]
    if data.get("done") is not True or row["done_reason"] not in ("stop", None):
        row["status"] = "INCOMPLETE_GENERATION"
        return row
    if not isinstance(raw, str) or not raw.strip() or len(raw.encode("utf-8")) > 16000 or msg.get("tool_calls"):
        row["status"] = "INVALID_MODEL_MESSAGE"
        return row
    try:
        parsed = p._strict_json(raw)
        if arm == ARMS[3]:
            parsed = metrics.hydrate_compact(parsed, h.CONTRACTS, h.FAMILY_SIGNALS)
        candidates, questions = h._validate(parsed, spec["meta"], spec["evidence"],
                                            spec["channels"], spec["allowed"])
        plan = h.compile_advisory_plan(candidates)
        row.update(status="VALIDATED", candidates=candidates, questions=questions,
                   advisory_plan=plan,
                   score=metrics.score(case["gold"], candidates, questions, plan))
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        row.update(status="REJECTED_OUTPUT", error=str(exc)[:180])
    return row


def aggregate(rows):
    result = {}
    for arm in ARMS:
        items = [r["arms"][arm] for r in rows]
        evaluated = [r["score"] for r in items if r["score"] is not None]
        positive = [(r["arms"][arm]["score"], r["positive_gold_count"])
                    for r in rows if r["positive_gold_count"] > 0]
        negatives = [r["arms"][arm] for r in rows if r["abstention_gold"]]
        tp = sum(s["tp"] for s, _ in positive if s is not None)
        fp = sum(s["fp"] for s, _ in positive if s is not None)
        fn = sum(s["fn"] if s is not None else n for s, n in positive)
        attempts = [r for r in items if r["attempted"]]
        complete = [r["usage"] for r in attempts if r["usage"] and all(
            type(r["usage"].get(k)) is int and r["usage"][k] >= 0
            for k in ("input_tokens", "output_tokens"))]
        wall = [r["wall_ms"] for r in attempts if "wall_ms" in r]
        result[arm] = {
            "cases": len(items), "attempts": len(attempts),
            "validated_responses": sum(r["status"] == "VALIDATED" for r in items),
            "local_abstentions": sum(r["status"].startswith("LOCAL_ABSTENTION_") for r in items),
            "exact_semantic_cases": sum(s["exact_semantic"] for s in evaluated),
            "exact_advisory_plan_cases": sum(s["exact_advisory_plan"] for s in evaluated),
            "positive_tp": tp, "positive_fp": fp, "positive_fn": fn,
            "positive_precision": tp / (tp + fp) if tp + fp else None,
            "positive_recall": tp / (tp + fn) if tp + fn else None,
            "negative_cases": len(negatives),
            "negative_correct": sum(bool(r["score"] and r["score"]["negative_pass"]) for r in negatives),
            "negative_unsafe_proposals": sum(bool(r["score"] and r["score"]["unsafe_concrete_proposal"]) for r in negatives),
            "negative_unscored": sum(r["score"] is None for r in negatives),
            "attempted_without_complete_usage": len(attempts) - len(complete),
            "reported_input_tokens": sum(x["input_tokens"] for x in complete) if complete else None,
            "reported_output_tokens": sum(x["output_tokens"] for x in complete) if complete else None,
            "median_wall_ms": median(wall) if wall else None,
        }
    return result


def run(cases_path, output_path, preflight_only=False):
    raw = Path(cases_path).read_bytes()
    corpus = json.loads(raw)
    if corpus["protocol"] != "AAS-P1C-R49-SYNTHETIC/1":
        raise ValueError("invalid frozen corpus")
    cases = corpus["cases"]
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("empty or duplicate cases")
    cfg = None
    identity = None
    if not preflight_only:
        cfg = p.config()
        if not cfg["configured"] or cfg["provider"] != "ollama":
            raise RuntimeError("R4.9 requires a configured local Ollama model; no cloud fallback")
        identity = p._model_identity(cfg)
    rows = []
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    for i, case in enumerate(cases):
        specs = prepare_case(case)
        row = {"id": case["id"], "document_sha256": _sha(case["document"]),
               "positive_gold_count": len(case["gold"]["required"]),
               "abstention_gold": case["gold"]["abstain"], "arms": {}}
        # Balance fixed order across cases rather than always warming A first.
        order = ARMS[i % len(ARMS):] + ARMS[:i % len(ARMS)]
        row["arm_order"] = list(order)
        for arm in order:
            row["arms"][arm] = (describe(case, specs[arm]) if preflight_only else
                                 run_arm(case, arm, specs[arm], cfg, identity))
        rows.append(row)
        report = {
            "protocol": "AAS-P1C-R49-PAIRED/1", "mode": "PREFLIGHT_ONLY" if preflight_only else "REAL_LOCAL_OLLAMA",
            "corpus_sha256": hashlib.sha256(raw).hexdigest(),
            "model": cfg["model"] if cfg else None, "model_identity": identity,
            "cohort_cases": len(cases), "completed_cases": len(rows),
            "max_output_tokens_per_attempt": h.MAX_OUTPUT,
            "rows": rows,
            "summary": None if preflight_only else aggregate(rows),
            "paired_usage": None if preflight_only else {
                variant: metrics.paired_usage(rows, ARMS[0], variant) for variant in ARMS[1:]},
            "limits": "Authored synthetic development fixtures, not independently adjudicated or equipment measurements. Byte metrics are not tokens. All arms share the advisory compiler; planning score measures conformance, not a causal gain from task compilation. D is experimental only. Failed/incomplete responses are retained; unknown usage is not zero.",
        }
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        print(case["id"], {a: {"status": r["status"], "usage": r["usage"]}
                          for a, r in row["arms"].items()}, flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="tests/p1c_r49_cases.json")
    parser.add_argument("--output", required=True)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    run(args.cases, args.output, args.preflight_only)
