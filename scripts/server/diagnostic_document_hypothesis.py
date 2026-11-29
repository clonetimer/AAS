"""Retrieval-grounded hypothesis expansion over authorized technical documents.

The full document is scanned locally for scope/dynamic caveats. Only bounded,
verbatim BM25 windows plus every mandatory caveat are sent to the model.
The LLM still makes one typed proposal call; no generated summary is treated
as evidence and no source span is silently clipped.
"""
from __future__ import annotations

from collections import OrderedDict
import re
import threading
import time

from scripts.server import diagnostic_document_planner as document_planner
from scripts.server import diagnostic_document_retrieval as retrieval
from scripts.server import diagnostic_hypothesis_expansion as hypothesis
from scripts.server import diagnostic_mechanism_planner as planner

SCHEMA = "AAS-DOCUMENT-HYPOTHESIS-EXPANSION/1"
MAX_WINDOWS = 3
MAX_RETRIEVED_BYTES = 4200
MAX_SCOPE_CLAUSES = 16
MAX_SCOPE_BYTES = 2400
MAX_CONTEXT_BYTES = 6600
MAX_INPUT_BYTES = hypothesis.MAX_INPUT_BYTES
CACHE_TTL = 600
CACHE_SIZE = 32
CACHE = OrderedDict()
LOCK = threading.RLock()
DOCUMENT_SYSTEM = hypothesis.SYSTEM + "\\n注意：m只包含局部检索片段与全篇扫描到的范围条款，不是全文；不得把未检索到的内容视为不存在。证据覆盖不完整时必须保留不确定性并提出核查问题。"

_SCOPE_CLAUSE = re.compile(
    r"仅|只在|仅在|除[^。！？；;\n]{1,100}外|禁止|不适用|不保证|未必|尚未|"
    r"有条件|特定工况|不得|不能|not\b|unless\b|however\b|except\b|"
    r"conditional\b|only\b|does not|not valid|not applicable",
    re.I,
)


def _zero_usage():
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_input_tokens": 0,
        "latency_ms": 0,
    }


def _purge():
    now = time.monotonic()
    for key in list(CACHE):
        if now - CACHE[key]["created"] > CACHE_TTL:
            CACHE.pop(key, None)
    while len(CACHE) > CACHE_SIZE:
        CACHE.popitem(last=False)


def _scope_sha(metadata):
    return planner.digest(metadata)


def _blocked(reason, document_sha256=None, *, evidence=None, retrieval_info=None):
    return {
        "schema": SCHEMA,
        "status": "NEEDS_CLARIFICATION",
        "reason": reason,
        "document_sha256": document_sha256,
        "source_evidence": list(evidence or []),
        "retrieval": dict(retrieval_info or {}),
        "generation_calls": 0,
        "usage": _zero_usage(),
        "current_usage": _zero_usage(),
        "complete_document_coverage": False,
        "complete_scope_verified": False,
        "semantic_truth_verified": False,
        "proposal_is_evidence": False,
        "execution_authorized": False,
    }


def _query_for(meta):
    parts = [meta["goal"]]
    equipment = meta["equipment"]
    if equipment and len(" ".join(parts + [equipment])) <= retrieval.MAX_QUERY_CHARS:
        parts.append(equipment)
    omitted = 0
    for item in meta["observations"]:
        name = item["name"]
        candidate = " ".join(parts + [name])
        if len(candidate) <= retrieval.MAX_QUERY_CHARS:
            parts.append(name)
        else:
            omitted += 1
    return " ".join(parts), omitted


def _document_clauses(document):
    rows = []
    for match in document_planner.CLAUSE.finditer(document):
        text = match.group()
        if text.strip() and _SCOPE_CLAUSE.search(text):
            rows.append({
                "start": match.start(),
                "end": match.end(),
                "text": text,
                "sha256": retrieval._sha(text),
            })
    return rows


def _prepare_context(payload):
    if (
        not isinstance(payload, dict)
        or set(payload) != {"document", "authorized", "metadata"}
        or payload["authorized"] is not True
    ):
        raise ValueError("请确认资料处理授权，并提供原文及设备/参量元数据")

    document = payload["document"]
    metadata = payload["metadata"]
    if not isinstance(metadata, dict) or set(metadata) != planner.META_KEYS - {"mechanism"}:
        raise ValueError("文档机理扩展只接受设备、目标、时间/标签/工况列和可观测参量元数据")
    # Reuse the existing metadata and protected-channel validation. The
    # sentinel is not evidence and is never sent to the provider.
    normalized, _, channels, _ = planner.build_input({
        **metadata,
        "mechanism": "document-backed hypothesis expansion",
    })

    query, omitted_query_channels = _query_for(normalized)
    try:
        found = retrieval.retrieve({
            "document": document,
            "query": query,
            "authorized": True,
        })
    except (TypeError, ValueError) as exc:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "retrieval_input",
            "message": str(exc),
        }

    if found["oversize_windows_skipped"]:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "oversize_evidence",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
        }
    mandatory = _document_clauses(document)
    if len(mandatory) > MAX_SCOPE_CLAUSES:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "scope_clause_budget",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
            "scope_clause_count": len(mandatory),
        }
    mandatory_bytes = sum(len(row["text"].encode("utf-8")) for row in mandatory)
    if mandatory_bytes > MAX_SCOPE_BYTES:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "scope_byte_budget",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
            "scope_clause_count": len(mandatory),
        }

    windows = found["results"][:MAX_WINDOWS]
    if not windows:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "no_retrieved_evidence",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
        }

    evidence = []
    retrieved_bytes = 0
    omitted_windows = max(0, len(found["results"]) - len(windows))
    for row in windows:
        size = len(row["text"].encode("utf-8"))
        if retrieved_bytes + size > MAX_RETRIEVED_BYTES:
            omitted_windows += 1
            continue
        evidence.append({
            "id": "S" + str(len(evidence) + 1),
            "source_type": "bm25_verbatim_window",
            "start": row["start"],
            "end": row["end"],
            "text": row["text"],
            "sha256": row["sha256"],
            "score": row["score"],
            "paragraph": row["paragraph"],
            "context_paragraphs": row["context_paragraphs"],
        })
        retrieved_bytes += size
    if not evidence:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "retrieved_context_budget",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
        }

    scope_refs = []
    scope_bytes = 0
    for clause in mandatory:
        covering = next((
            span for span in evidence
            if span["start"] <= clause["start"] and span["end"] >= clause["end"]
        ), None)
        if covering is not None:
            scope_refs.append({
                "id": covering["id"],
                "start": clause["start"],
                "end": clause["end"],
                "sha256": clause["sha256"],
                "included_in_window": True,
            })
            continue
        size = len(clause["text"].encode("utf-8"))
        if scope_bytes + size > MAX_SCOPE_BYTES:
            return {
                "status": "NEEDS_CLARIFICATION",
                "reason": "scope_byte_budget",
                "document_sha256": found["document_sha256"],
                "retrieval": found,
                "scope_clause_count": len(mandatory),
            }
        span = {
            "id": "S" + str(len(evidence) + 1),
            "source_type": "mandatory_scope_clause",
            "start": clause["start"],
            "end": clause["end"],
            "text": clause["text"],
            "sha256": clause["sha256"],
        }
        evidence.append(span)
        scope_bytes += size
        scope_refs.append({
            "id": span["id"],
            "start": clause["start"],
            "end": clause["end"],
            "sha256": clause["sha256"],
            "included_in_window": False,
        })

    context_bytes = sum(len(row["text"].encode("utf-8")) for row in evidence)
    if context_bytes > MAX_CONTEXT_BYTES:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "total_context_budget",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
            "scope_clause_count": len(mandatory),
        }

    ev = {row["id"]: row["text"] for row in evidence}
    allowed = hypothesis.route_families(ev)
    schema = hypothesis.schema_for_families(allowed)
    content_payload = {
        "e": normalized["equipment"],
        "g": normalized["goal"],
        "m": [[sid, text] for sid, text in ev.items()],
        "c": [["C" + str(i + 1), row["name"], row["unit"]]
              for i, row in enumerate(normalized["observations"])],
    }
    content = planner.compact(content_payload)
    prompt_bytes = len(content.encode("utf-8"))
    if prompt_bytes > MAX_INPUT_BYTES:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "prompt_budget",
            "document_sha256": found["document_sha256"],
            "retrieval": found,
            "scope_clause_count": len(mandatory),
            "prompt_bytes": prompt_bytes,
        }

    scope_metadata = {key: value for key, value in normalized.items() if key != "mechanism"}
    scope_hash = _scope_sha(scope_metadata)
    input_hash = planner.digest({
        "scope_sha256": scope_hash,
        "document_sha256": found["document_sha256"],
    })
    messages = [
        {"role": "system", "content": DOCUMENT_SYSTEM},
        {"role": "user", "content": content},
    ]
    return {
        "status": "READY",
        "normalized": normalized,
        "channels": channels,
        "evidence": evidence,
        "evidence_map": ev,
        "scope_clause_refs": scope_refs,
        "allowed_families": allowed,
        "schema": schema,
        "messages": messages,
        "content": content,
        "document_sha256": found["document_sha256"],
        "scope_sha256": scope_hash,
        "input_sha256": input_hash,
        "retrieval": {
            "matched_paragraphs": found["matched_paragraphs"],
            "returned_windows": len(found["results"]),
            "used_windows": sum(1 for row in evidence if row["source_type"] == "bm25_verbatim_window"),
            "omitted_windows": omitted_windows,
            "oversize_windows_skipped": found["oversize_windows_skipped"],
            "query_channels_omitted": omitted_query_channels,
            "matching_paragraphs_not_returned": max(0, found["matched_paragraphs"] - len(found["results"])),
        },
        "document_bytes": len(document.encode("utf-8")),
        "context_bytes": context_bytes,
        "prompt_bytes": prompt_bytes,
        "scope_clause_count": len(mandatory),
        "retrieval_incomplete": (omitted_windows > 0 or omitted_query_channels > 0 or found["matched_paragraphs"] > len(found["results"])),
        "retrieval_incomplete": (omitted_windows > 0 or omitted_query_channels > 0 or found["matched_paragraphs"] > len(found["results"])),
        "scope_review_required": bool(mandatory) or omitted_windows > 0 or omitted_query_channels > 0 or found["matched_paragraphs"] > len(found["results"]),
        "all_scope_clauses_included": True,
        "complete_document_coverage": False,
    }


def prepare_document_context(payload):
    """Return a safe, no-model preview of the selected evidence context."""
    prepared = _prepare_context(payload)
    if prepared["status"] != "READY":
        return _blocked(
            prepared["reason"],
            prepared.get("document_sha256"),
            retrieval_info=prepared.get("retrieval"),
        )
    document_bytes = prepared["document_bytes"]
    context_bytes = prepared["context_bytes"]
    return {
        "schema": SCHEMA,
        "status": "READY",
        "document_sha256": prepared["document_sha256"],
        "source_evidence": prepared["evidence"],
        "scope_clause_refs": prepared["scope_clause_refs"],
        "allowed_families": list(prepared["allowed_families"]),
        "retrieval": prepared["retrieval"],
        "document_bytes": document_bytes,
        "context_bytes": context_bytes,
        "prompt_bytes": prepared["prompt_bytes"],
        "context_reduction_bytes": document_bytes - context_bytes,
        "context_reduction_percent": round(
            100.0 * (document_bytes - context_bytes) / max(1, document_bytes), 2
        ),
        "scope_clause_count": prepared["scope_clause_count"],
        "scope_review_required": prepared["scope_review_required"],
        "retrieval_incomplete": prepared["retrieval_incomplete"],
        "all_scope_clauses_included": prepared["all_scope_clauses_included"],
        "complete_document_coverage": False,
        "complete_scope_verified": False,
        "generation_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "execution_authorized": False,
        "semantic_truth_verified": False,
    }


def expand_document(payload, cloud_consent=False, *, use_cache=True):
    """Expand up to three hypotheses from retrieved, source-bound document spans."""
    prepared = _prepare_context(payload)
    if prepared["status"] != "READY":
        return _blocked(
            prepared["reason"],
            prepared.get("document_sha256"),
            retrieval_info=prepared.get("retrieval"),
        )

    cfg = planner.config()
    if not cfg["configured"]:
        raise ValueError(cfg["message"])
    if cfg["provider"] == "openai" and cloud_consent is not True:
        raise ValueError("未授权将选中的机理证据片段和参量元数据发送云端")

    identity = planner._model_identity(cfg)
    key = planner.digest({
        "schema": SCHEMA,
        "model_identity": identity,
        "document_sha256": prepared["document_sha256"],
        "scope_sha256": prepared["scope_sha256"],
        "input_sha256": prepared["input_sha256"],
        "messages": prepared["messages"],
        "schema_sha256": planner.digest(prepared["schema"]),
    })
    zero = _zero_usage()
    with LOCK:
        _purge()
        cached = CACHE.get(key) if use_cache else None
        if cached:
            CACHE.move_to_end(key)
            return {
                **cached["result"],
                "cache_hit": True,
                "generation_calls": 0,
                "current_usage": zero,
            }

    if not planner._IN_FLIGHT.acquire(blocking=False):
        raise ValueError("已有机理规划请求运行，请稍后重试")
    try:
        raw, usage, actual_model = planner.generate(
            cfg,
            prepared["messages"],
            prepared["schema"],
            hypothesis.MAX_OUTPUT,
        )
        if cfg["provider"] == "ollama" and planner._model_identity(cfg) != identity:
            raise ValueError("规划期间本地模型版本发生变化，未采用建议")
        candidates, questions = hypothesis._validate(
            raw,
            prepared["normalized"],
            prepared["evidence_map"],
            prepared["channels"],
            prepared["allowed_families"],
        )
        spans = {row["id"]: row for row in prepared["evidence"]}
        for candidate in candidates:
            for field in ("evidence", "contradictions"):
                candidate[field] = [dict(spans[row["id"]]) for row in candidate[field]]

        schema_bytes = len(planner.compact(prepared["schema"]).encode("utf-8"))
        full_schema_bytes = len(planner.compact(hypothesis.SCHEMA).encode("utf-8"))
        receipt_body = {
            "schema": "AAS-DOCUMENT-HYPOTHESIS-RECEIPT/1",
            "document_sha256": prepared["document_sha256"],
            "scope_sha256": prepared["scope_sha256"],
            "input_sha256": prepared["input_sha256"],
            "evidence": [
                {key: row[key] for key in ("id", "start", "end", "sha256")}
                for row in prepared["evidence"]
            ],
            "hypotheses_sha256": planner.digest(candidates),
        }
        result = {
            "schema": SCHEMA,
            "status": "REVIEW_REQUIRED" if candidates else "NEEDS_CLARIFICATION",
            "provider": cfg["provider"],
            "model": actual_model,
            "model_identity": identity,
            "document_sha256": prepared["document_sha256"],
            "scope_sha256": prepared["scope_sha256"],
            "input_sha256": prepared["input_sha256"],
            "prompt_sha256": key,
            "receipt_sha256": planner.digest(receipt_body),
            "source_evidence": prepared["evidence"],
            "scope_clause_refs": prepared["scope_clause_refs"],
            "retrieval": prepared["retrieval"],
            "candidates": candidates,
            "questions": questions,
            "allowed_families": list(prepared["allowed_families"]),
            "document_bytes": prepared["document_bytes"],
            "context_bytes": prepared["context_bytes"],
            "context_reduction_bytes": prepared["document_bytes"] - prepared["context_bytes"],
            "context_reduction_percent": round(
                100.0 * (prepared["document_bytes"] - prepared["context_bytes"])
                / max(1, prepared["document_bytes"]), 2
            ),
            "prompt_bytes": prepared["prompt_bytes"],
            "schema_bytes": schema_bytes,
            "full_schema_bytes": full_schema_bytes,
            "schema_reduction_percent": round(
                100.0 * (1.0 - schema_bytes / max(1, full_schema_bytes)), 2
            ),
            "scope_clause_count": prepared["scope_clause_count"],
            "scope_review_required": prepared["scope_review_required"],
            "retrieval_incomplete": prepared["retrieval_incomplete"],
            "all_scope_clauses_included": prepared["all_scope_clauses_included"],
            "complete_document_coverage": False,
            "complete_scope_verified": False,
            "usage": usage,
            "current_usage": usage,
            "generation_calls": 1,
            "cache_hit": False,
            "max_output_tokens": hypothesis.MAX_OUTPUT,
            "proposal_is_evidence": False,
            "semantic_truth_verified": False,
            "execution_authorized": False,
            "requires_operator_review": True,
        }
        if use_cache:
            with LOCK:
                CACHE[key] = {"created": time.monotonic(), "result": result}
                CACHE.move_to_end(key)
                _purge()
        return result
    finally:
        planner._IN_FLIGHT.release()
