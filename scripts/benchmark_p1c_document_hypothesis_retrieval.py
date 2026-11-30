"""Provider-reported A/B for full-document vs retrieved hypothesis context.

The same model, output budget and union family schema are used in both arms.
This script makes exactly one call per arm, never retries, and emits no raw
document text. Byte reduction is reported separately from provider token usage.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.server import diagnostic_document_hypothesis as document_hypothesis
from scripts.server import diagnostic_hypothesis_expansion as hypothesis
from scripts.server import diagnostic_mechanism_planner as planner


def _attempt(cfg, identity, messages, schema, meta, evidence, channels, validation_allowed):
    raw, usage, model = planner.generate(
        cfg, messages, schema, hypothesis.MAX_OUTPUT
    )
    if cfg["provider"] == "ollama" and planner._model_identity(cfg) != identity:
        raise ValueError("model identity changed during paired benchmark")
    try:
        candidates, questions = hypothesis._validate(
            raw, meta, evidence, channels, validation_allowed
        )
        valid = True
        error = None
    except (ValueError, TypeError) as exc:
        candidates, questions = [], []
        valid = False
        error = str(exc)
    return {
        "model": model,
        "valid": valid,
        "validation_error": error,
        "candidate_families": [row["family"] for row in candidates],
        "candidate_count": len(candidates),
        "candidate_evidence_sha256": [
            {
                "evidence": [
                    {"id": row["id"], "sha256": __import__("hashlib").sha256(evidence[row["id"]].encode("utf-8")).hexdigest()}
                    for row in candidate["evidence"]
                ],
                "contradictions": [
                    {"id": row["id"], "sha256": __import__("hashlib").sha256(evidence[row["id"]].encode("utf-8")).hexdigest()}
                    for row in candidate["contradictions"]
                ],
            }
            for candidate in candidates
        ],
        "questions": questions,
        "usage": usage,
        "prompt_bytes": len(messages[1]["content"].encode("utf-8")),
        "schema_bytes": len(planner.compact(schema).encode("utf-8")),
    }


def run(input_path, output_path, allow_cloud=False):
    payload = json.loads(Path(input_path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != {"document", "metadata"}:
        raise ValueError("input must contain exactly document and metadata")
    request = {
        "document": payload["document"],
        "metadata": payload["metadata"],
        "authorized": True,
    }
    retrieved = document_hypothesis._prepare_context(request)
    if retrieved["status"] != "READY":
        raise ValueError("retrieval arm refused: " + retrieved["reason"])

    cfg = planner.config()
    if not cfg["configured"]:
        raise RuntimeError(cfg["message"])
    if cfg["provider"] == "openai" and (
        not allow_cloud or __import__("os").environ.get("AAS_PLANNER_ALLOW_CLOUD") != "1"
    ):
        raise RuntimeError("cloud provider requires explicit --allow-cloud and AAS_PLANNER_ALLOW_CLOUD=1")
    identity = planner._model_identity(cfg)

    full_meta, _, full_channels, _ = planner.build_input({
        **payload["metadata"],
        "mechanism": "full-document A/B baseline",
    })
    full_evidence = {}
    for match in document_hypothesis.document_planner.CLAUSE.finditer(payload["document"]):
        clause = match.group()
        if clause.strip():
            full_evidence["F" + str(len(full_evidence) + 1)] = clause
    full_payload = {
        "e": full_meta["equipment"],
        "g": full_meta["goal"],
        "m": [[key, value] for key, value in full_evidence.items()],
        "c": [["C" + str(i + 1), row["name"], row["unit"]]
              for i, row in enumerate(full_meta["observations"])],
    }
    full_content = planner.compact(full_payload)
    full_allowed = hypothesis.route_families(full_evidence)
    if len(full_content.encode("utf-8")) > hypothesis.MAX_INPUT_BYTES:
        full_result = {
            "status": "SKIPPED_INPUT_BUDGET",
            "prompt_bytes": len(full_content.encode("utf-8")),
            "usage": None,
        }
    else:
        full_result = None

    union = set(full_allowed) | set(retrieved["allowed_families"])
    allowed = tuple(f for f in hypothesis.FAMILIES if f in union)
    schema = hypothesis.schema_for_families(allowed)
    retrieved_messages = [
        {"role": "system", "content": document_hypothesis.DOCUMENT_SYSTEM},
        {"role": "user", "content": retrieved["content"]},
    ]

    if full_result is None:
        full_messages = [
            {"role": "system", "content": document_hypothesis.DOCUMENT_SYSTEM},
            {"role": "user", "content": full_content},
        ]
        full_result = {
            "status": "COMPLETED",
            **_attempt(
                cfg, identity, full_messages, schema, full_meta,
                full_evidence, full_channels, full_allowed,
            ),
        }

    retrieved_result = {
        "status": "COMPLETED",
        **_attempt(
            cfg, identity, retrieved_messages, schema,
            retrieved["normalized"], retrieved["evidence_map"],
            retrieved["channels"], retrieved["allowed_families"],
        ),
    }

    full_tokens = (full_result.get("usage") or {}).get("input_tokens")
    retrieved_tokens = (retrieved_result.get("usage") or {}).get("input_tokens")
    token_savings = None
    if type(full_tokens) is int and type(retrieved_tokens) is int and full_tokens > 0:
        token_savings = round(100.0 * (full_tokens - retrieved_tokens) / full_tokens, 2)

    full_bytes = full_result.get("prompt_bytes")
    retrieved_bytes = retrieved_result.get("prompt_bytes")
    byte_savings = None
    if type(full_bytes) is int and full_bytes > 0 and type(retrieved_bytes) is int:
        byte_savings = round(100.0 * (full_bytes - retrieved_bytes) / full_bytes, 2)

    result = {
        "protocol": "AAS-P1C-DOCUMENT-HYPOTHESIS-RETRIEVAL-AB/1",
        "model_identity": identity,
        "provider": cfg["provider"],
        "generation_calls": int(full_result.get("status") == "COMPLETED") + 1,
        "same_schema": True,
        "same_max_output_tokens": hypothesis.MAX_OUTPUT,
        "full_document": full_result,
        "retrieved_context": retrieved_result,
        "input_token_savings_percent": token_savings,
        "prompt_byte_savings_percent": byte_savings,
        "retrieval_context": {
            "document_sha256": retrieved["document_sha256"],
            "document_bytes": retrieved["document_bytes"],
            "context_bytes": retrieved["context_bytes"],
            "context_reduction_percent": round(
                100.0 * (retrieved["document_bytes"] - retrieved["context_bytes"])
                / max(1, retrieved["document_bytes"]), 2
            ),
            "retrieval": retrieved["retrieval"],
            "scope_clause_count": retrieved["scope_clause_count"],
        },
        "interpretation": (
            "Only provider-reported input_tokens support a token-savings claim. "
            "Prompt-byte savings are not token savings. Candidate validity is "
            "a contract check, not a scientific accuracy result."
        ),
    }
    Path(output_path).write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(json.dumps({
        "model_identity": identity,
        "generation_calls": result["generation_calls"],
        "input_token_savings_percent": token_savings,
        "prompt_byte_savings_percent": byte_savings,
    }, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--allow-cloud", action="store_true")
    args = parser.parse_args()
    run(args.input, args.output, args.allow_cloud)
