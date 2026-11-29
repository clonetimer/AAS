"""Evidence-first local mechanism extraction; model is reserved for residual ambiguity.

This module extracts only explicitly named, directionally stated channel pairs
and a small reviewed family vocabulary. Every candidate is bound to verbatim
source offsets and hashes. It is not a general semantic parser or a physics
certificate. No model/provider call is made by this module.
"""
from __future__ import annotations

import re
from scripts.server import diagnostic_document_retrieval as retrieval
from scripts.server import diagnostic_document_planner as document_planner
from scripts.server import diagnostic_mechanism_planner as planner
from scripts.server import diagnostic_hypothesis_expansion as hypothesis

SCHEMA = "AAS-EVIDENCE-FIRST-HYPOTHESIS/1"
MAX_CLAUSES = 512
MAX_CANDIDATES = 6

_SCOPE = re.compile(
    r"仅在|只在|只有|仅适用|仅限|除[^。！？；;\n]{1,100}外|除非|"
    r"不适用|不得|不保证|未必|当[^。！？；;\n]{1,100}时|"
    r"\bonly\b|\bunless\b|\bexcept\b|\bnot applicable\b|\bnot valid\b",
    re.I,
)
_NEGATIVE = re.compile(
    r"不跟踪|不跟随|不响应|不随|并非|不是|无对应|无关联|"
    r"没有[^。！？；;\n]{0,30}(?:关系|映射|对应)|未提供[^。！？；;\n]{0,30}(?:关系|映射|对应)|"
    r"\bdoes not\b|\bnot related\b|\bno mapping\b|\bnot corresponding\b",
    re.I,
)
_UNSUPPORTED = re.compile(
    r"死区|dead[\s-]?zone|backlash|空回|间隙补偿|"
    r"高阶非线性|任意非线性|未建模动态",
    re.I,
)
_ALL_SCOPE = re.compile(
    r"所有(?:正常运行|正常|运行)?工况|全部(?:正常运行|正常|运行)?工况|全工况|"
    r"\ball (?:normal )?(?:operating )?(?:modes|conditions)\b",
    re.I,
)


def _pattern(name):
    if name.isascii():
        return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", re.I)
    return re.compile(re.escape(name))


def _mentions(clause, channels):
    found = {}
    for cid, channel in channels.items():
        match = _pattern(channel["name"]).search(clause)
        if match:
            found[cid] = match.span()
    return found


def _directed_pairs(clause, channels, found):
    """Return only channel pairs with explicit, recognized direction syntax."""
    pairs = set()
    ids = list(found)
    for driver in ids:
        for response in ids:
            if driver == response:
                continue
            d = _pattern(channels[driver]["name"]).pattern
            r = _pattern(channels[response]["name"]).pattern
            patterns = (
                rf"{d}\s*(?:到|->|→|to)\s*{r}",
                rf"{r}\s*(?:不\s*)?(?:随|跟踪|跟随|响应于|tracks?|follows?)\s*{d}",
                rf"{d}.{{0,100}}?(?:为|是|is)\s*(?:输入|驱动|指令|(?:the\s+)?input|driver)"
                rf".{{0,100}}?{r}.{{0,40}}?(?:为|是|is)\s*(?:响应|输出|测量|(?:the\s+)?response|(?:the\s+)?output)",
                rf"{d}.{{0,80}}?(?:增大|增加|上升|变化|increases?|rises?|changes?).{{0,80}}?{r}"
                rf".{{0,30}}?(?:线性|比例|响应|linear|proportional)",
                rf"{d}.{{0,80}}?(?:影响|驱动|决定).{{0,80}}?{r}",
            )
            if any(re.search(pattern, clause, re.I | re.S) for pattern in patterns):
                pairs.add((driver, response))
    return sorted(pairs)


def _families(clause):
    text = clause.casefold()
    found = {
        family for family, cues in hypothesis.FAMILY_CUES.items()
        if any(cue.casefold() in text for cue in cues)
    }
    # Tracking is a more specific interpretation than a generic linear cue.
    if "tracking_difference" in found:
        found.discard("affine_response")
    return tuple(f for f in hypothesis.FAMILIES if f in found and f != "unknown")


def _span(text, start, end, sid):
    value = text[start:end]
    return {
        "id": sid, "start": start, "end": end, "text": value,
        "sha256": retrieval._sha(value),
    }


def analyze(payload):
    if (not isinstance(payload, dict)
        or set(payload) != {"document", "authorized", "metadata"}
        or payload["authorized"] is not True):
        raise ValueError("请确认资料处理授权，并提供原文及设备/参量元数据")
    document = payload["document"]
    metadata = payload["metadata"]
    if not isinstance(metadata, dict) or set(metadata) != planner.META_KEYS - {"mechanism"}:
        raise ValueError("机理提取只接受设备、目标、时间/标签/工况列和可观测参量元数据")
    normalized, _, channels, _ = planner.build_input({
        **metadata, "mechanism": "evidence-first local extraction",
    })
    if (not isinstance(document, str) or not document.strip()
        or len(document) > retrieval.MAX_DOCUMENT_CHARS or "\x00" in document):
        raise ValueError("请输入非空且不超过 40000 字符的技术资料")
    spans = {}
    for match in document_planner.CLAUSE.finditer(document):
        if not match.group().strip():
            continue
        if len(spans) >= MAX_CLAUSES:
            return _blocked("clause_budget", retrieval._sha(document))
        sid = "S" + str(len(spans) + 1)
        spans[sid] = _span(document, *match.span(), sid)

    positive = []
    negative = []
    unsupported = []
    ambiguous = []
    clauses = list(spans.values())
    contexts = []
    for index, span in enumerate(clauses):
        clause = span["text"]
        # Scope-only clauses are attached to a candidate below; a clause
        # with its own explicit directed relation and family cue remains usable.
        clause_families = _families(clause)
        clause_pairs = _directed_pairs(clause, channels, _mentions(clause, channels))
        if (_SCOPE.search(clause) and not _NEGATIVE.search(clause)
            and not (clause_families and len(clause_pairs) == 1)):
            continue
        contexts.append((clause, [span["id"]]))
        # If a family cue and explicit channel mapping are split by a
        # semicolon/adjacent sentence, combine only the immediate neighbor.
        family_present = bool(_families(clause))
        channel_pair_present = len(_mentions(clause, channels)) >= 2
        if family_present != channel_pair_present:
            for neighbor_index in (index - 1, index + 1):
                if not 0 <= neighbor_index < len(clauses):
                    continue
                neighbor = clauses[neighbor_index]
                if _SCOPE.search(neighbor["text"]) and not _NEGATIVE.search(neighbor["text"]):
                    continue
                combined = neighbor["text"] + " " + clause
                if _families(combined) and len(_mentions(combined, channels)) >= 2:
                    contexts.append((combined, [neighbor["id"], span["id"]]))

    for clause, source_ids in contexts:
        source_ids = list(dict.fromkeys(source_ids))
        found = _mentions(clause, channels)
        families = _families(clause)
        if _UNSUPPORTED.search(clause):
            unsupported.extend({"id": sid, "reason": "UNSUPPORTED_FAMILY"}
                               for sid in source_ids)
        if not families:
            continue
        pairs = _directed_pairs(clause, channels, found)
        if _NEGATIVE.search(clause):
            negative.append({"ids": source_ids, "pairs": pairs,
                             "families": list(families)})
            continue
        if len(pairs) != 1:
            if pairs or len(found) >= 2:
                ambiguous.extend({"id": sid, "reason": "DIRECTION_OR_MAPPING_AMBIGUOUS"}
                                 for sid in source_ids)
            continue
        driver, response = pairs[0]
        for family in families:
            positive.append({
                "family": family, "driver": driver, "response": response,
                "span_ids": source_ids,
            })

    # Attach explicit scope clauses to candidates only when the clause names
    # the same pair, or clearly refers to the immediately preceding relation.
    restrictions = []
    for sid, span in spans.items():
        clause = span["text"]
        if not _SCOPE.search(clause):
            continue
        found = _mentions(clause, channels)
        pairs = _directed_pairs(clause, channels, found)
        restrictions.append({"id": sid, "pairs": pairs, "mentions": set(found)})

    candidates = []
    for row in positive:
        driver, response = row["driver"], row["response"]
        pair = (driver, response)
        support = list(row["span_ids"])
        contradiction = []
        for item in negative:
            if pair in item["pairs"] and (
                row["family"] in item["families"] or not item["families"]
            ):
                contradiction.extend(item["ids"])
        for item in restrictions:
            if item["id"] in row["span_ids"]:
                continue
            if pair in item["pairs"] or (
                not item["pairs"] and item["mentions"] == {driver, response}
            ):
                support.append(item["id"])
        support = list(dict.fromkeys(support))
        contradicted = bool(contradiction)
        family = row["family"]
        if contradicted:
            support_status = "CONTRADICTED"
        else:
            support_status = "TEXT_SUPPORTED"
        scoped = (
            any(_SCOPE.search(spans[sid]["text"]) for sid in row["span_ids"])
            or any(
                item["id"] in support and item["id"] not in row["span_ids"]
                for item in restrictions
            )
        )
        base_span = " ".join(spans[sid]["text"] for sid in row["span_ids"])
        if scoped:
            scope = "conditional"
        elif _ALL_SCOPE.search(base_span):
            scope = "all"
        elif family == "lagged_response":
            scope = "lagged"
        elif family in ("saturation", "hysteresis", "context_dependent"):
            scope = "conditional"
        else:
            scope = "unknown"
        candidate = {
            "id": "H" + str(len(candidates) + 1),
            "family": family,
            "driver": {"id": driver, **channels[driver]},
            "response": {"id": response, **channels[response]},
            "support_status": support_status,
            "scope": scope,
            "evidence": [spans[sid] for sid in support],
            "contradictions": [spans[sid] for sid in contradiction],
            "assumption_codes": list(hypothesis.CONTRACTS[family]["assumptions"]),
            "signal_codes": list(hypothesis.FAMILY_SIGNALS[family]),
            "simulator_contract": {
                **hypothesis.CONTRACTS[family],
                "requires_operator_model_review": True,
                "requires_simulation_bank": True,
                "ready_for_isgn": False,
            },
            "proposal_is_evidence": False,
            "execution_authorized": False,
        }
        candidates.append(candidate)

    # Deduplicate only identical family/direction/scope proposals, merging
    # their evidence. Different families on the same channel pair remain.
    merged = {}
    for candidate in candidates:
        key = (candidate["family"], candidate["driver"]["id"],
               candidate["response"]["id"], candidate["scope"],
               candidate["support_status"])
        if key not in merged:
            merged[key] = candidate
        else:
            current = merged[key]
            current["evidence"] = list({
                row["id"]: row for row in current["evidence"] + candidate["evidence"]
            }.values())
            current["contradictions"] = list({
                row["id"]: row for row in current["contradictions"] + candidate["contradictions"]
            }.values())
    candidates = list(merged.values())
    if len(candidates) > MAX_CANDIDATES:
        return _blocked("candidate_budget", retrieval._sha(document))

    # Re-number after deterministic merging.
    for i, candidate in enumerate(candidates, 1):
        candidate["id"] = "H" + str(i)

    questions = []
    if negative or ambiguous or unsupported or not candidates:
        questions.append("missing_evidence")
    if ambiguous:
        questions.append("context_scope_unclear")
    if unsupported:
        questions.append("solver_adapter_required")
    if any(c["support_status"] == "CONTRADICTED" for c in candidates):
        questions.append("context_scope_unclear")
    questions = list(dict.fromkeys(questions[:3]))

    plan = hypothesis.compile_advisory_plan(candidates)
    body = {
        "schema": SCHEMA,
        "status": "REVIEW_REQUIRED" if candidates else "NEEDS_CLARIFICATION",
        "reason": None if candidates else (
            "unsupported_family" if unsupported else
            "ambiguous_mapping" if ambiguous else
            "negative_or_unresolved_evidence" if negative else "no_supported_relation"
        ),
        "document_sha256": retrieval._sha(document),
        "scope_sha256": planner.digest({
            key: value for key, value in normalized.items() if key != "mechanism"
        }),
        "source_evidence": list(spans.values()),
        "candidates": candidates,
        "questions": questions,
        "rejections": [
            *({"source_id": row["id"], "reason": row["reason"]} for row in unsupported),
            *({"source_id": row["id"], "reason": row["reason"]} for row in ambiguous),
            *({"source_ids": row["ids"], "reason": "EXPLICIT_NEGATION",
               "families": row["families"]} for row in negative),
        ],
        "advisory_plan": plan,
        "candidate_count": len(candidates),
        "generation_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "complete_document_coverage": False,
        "complete_scope_verified": False,
        "semantic_truth_verified": False,
        "execution_authorized": False,
        "requires_operator_review": True,
        "model_required": False,
    }
    receipt = {
        "document_sha256": body["document_sha256"],
        "scope_sha256": body["scope_sha256"],
        "candidate_sha256": planner.digest(candidates),
        "plan_sha256": plan["plan_sha256"],
    }
    return {**body, "receipt_sha256": planner.digest(receipt)}


def _blocked(reason, document_sha256=None):
    return {
        "schema": SCHEMA, "status": "NEEDS_CLARIFICATION", "reason": reason,
        "document_sha256": document_sha256, "source_evidence": [],
        "candidates": [], "questions": ["missing_evidence"],
        "rejections": [], "advisory_plan": hypothesis.compile_advisory_plan([]),
        "candidate_count": 0, "generation_calls": 0,
        "input_tokens": 0, "output_tokens": 0,
        "complete_document_coverage": False, "complete_scope_verified": False,
        "semantic_truth_verified": False, "execution_authorized": False,
        "requires_operator_review": True, "model_required": False,
    }
