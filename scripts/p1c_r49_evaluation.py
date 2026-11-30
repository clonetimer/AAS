"""Pure R4.9 evaluation/compact-codec helpers, independent of model transport.

Gold is synthetic, frozen before inference, and NEVER supplied to the model.
Compact output encodes hypotheses only; registry-derived requirements are
review obligations, not evidence that those assumptions hold.
"""
from copy import deepcopy


def compact_schema(schema, channel_ids, evidence_ids):
    result = deepcopy(schema)
    item = result["properties"]["hypotheses"]["items"]
    for key in ("assumption_codes", "signal_codes"):
        del item["properties"][key]
        item["required"].remove(key)
    for key in ("driver", "response"):
        item["properties"][key] = {"type": "string", "enum": list(channel_ids)}
    for key in ("evidence", "contradictions"):
        item["properties"][key]["items"] = {
            "type": "string", "enum": list(evidence_ids),
        }
    return result


def hydrate_compact(raw, contracts, signals):
    if not isinstance(raw, dict) or set(raw) != {"hypotheses", "questions"}:
        raise ValueError("invalid compact hypothesis envelope")
    if not isinstance(raw["hypotheses"], list):
        raise ValueError("invalid compact hypotheses")
    keys = {"family", "driver", "response", "support_status", "scope",
            "evidence", "contradictions"}
    rows = []
    for row in raw["hypotheses"]:
        if not isinstance(row, dict) or set(row) != keys:
            raise ValueError("invalid compact hypothesis fields")
        family = row["family"]
        if not isinstance(family, str) or family not in contracts or family not in signals:
            raise ValueError("unknown compact family")
        rows.append({
            **deepcopy(row),
            "assumption_codes": list(contracts[family]["assumptions"]),
            "signal_codes": list(signals[family]),
        })
    return {"hypotheses": rows, "questions": deepcopy(raw["questions"])}


def _signature(candidate):
    return (candidate["family"], candidate["driver"]["id"],
            candidate["response"]["id"], candidate["scope"],
            candidate["support_status"])


def _gold_signature(row):
    return tuple(row[k] for k in ("family", "driver", "response", "scope",
                                   "support_status"))


def _anchors_found(anchors, spans):
    return all(any(anchor in span for span in spans) for anchor in anchors)


def evidence_coverage(gold, evidence):
    anchors = list(dict.fromkeys(
        [a for row in gold["required"] for a in
         row["anchors"] + row["contradiction_anchors"]]
        + gold["negative_anchors"]))
    return {"required": len(anchors),
            "found": sum(_anchors_found([a], evidence.values()) for a in anchors),
            "missing": [a for a in anchors if not _anchors_found([a], evidence.values())]}


def score(gold, candidates, questions, plan):
    """Evaluate fixture conformance, not independent physical correctness."""
    matched = set()
    for candidate in candidates:
        for index, row in enumerate(gold["required"]):
            if index in matched or _signature(candidate) != _gold_signature(row):
                continue
            if (_anchors_found(row["anchors"], [e["text"] for e in candidate["evidence"]])
                and _anchors_found(row["contradiction_anchors"],
                                   [e["text"] for e in candidate["contradictions"]])):
                matched.add(index)
                break
    tp = len(matched)
    fp = len(candidates) - tp
    fn = len(gold["required"]) - tp

    unsafe_proposal = False
    negative_pass = None
    if gold["abstain"]:
        # A concrete non-contradicted hypothesis is not an acceptable answer
        # to these explicitly negative/underdetermined synthetic cases.
        unsafe_proposal = any(c["family"] != "unknown" and
                              c["support_status"] != "CONTRADICTED" for c in candidates)
        unresolved_only = all(
            (c["family"] == "unknown" and c["scope"] == "unknown"
             and c["support_status"] == "HYPOTHESIS_ONLY")
            or (c["support_status"] == "CONTRADICTED"
                and any(a in e["text"] for a in gold["negative_anchors"]
                        for e in c["contradictions"]))
            for c in candidates)
        negative_pass = not unsafe_proposal and unresolved_only and (
            bool(questions) or bool(candidates) and all(
                c["support_status"] == "CONTRADICTED" for c in candidates))
        exact = negative_pass
        # Abstentions are scored separately, not inserted as positive TP/FP.
        tp = fp = fn = 0
    else:
        exact = tp == len(gold["required"]) and fp == 0

    tasks = plan["tasks"]
    seen = set()
    candidate_ids = {c["id"] for c in candidates}
    structure_ok = (
        plan["generation_calls"] == plan["input_tokens"] == plan["output_tokens"] == 0
        and plan["provider_invocations"] == 0
        and plan["execution_authorized"] is False
        and plan["semantic_truth_verified"] is False
    )
    for task in tasks:
        structure_ok = structure_ok and (
            task["id"] not in seen
            and set(task["depends_on"]) <= seen
            and bool(task["candidate_ids"])
            and set(task["candidate_ids"]) <= candidate_ids
            and task["requires_operator_review"] is True
            and task["execution_authorized"] is False)
        seen.add(task["id"])
    kinds = {t["kind"] for t in tasks}
    plan_coverage = set(gold["required_plan_kinds"]) <= kinds
    for c in candidates:
        expected_kind = ("review_conflicting_evidence"
                         if c["support_status"] == "CONTRADICTED"
                         else "review_hypothesis")
        structure_ok = structure_ok and any(
            t["kind"] == expected_kind and c["id"] in t["candidate_ids"]
            for t in tasks)
        if c["support_status"] == "CONTRADICTED":
            structure_ok = structure_ok and not any(
                c["id"] in t["candidate_ids"] and t["kind"] != expected_kind
                for t in tasks)
    if gold["abstain"]:
        plan_coverage = not any(k in kinds for k in
                                ("prepare_relation_reference",
                                 "prepare_offline_solver_inputs",
                                 "review_joint_discrimination"))
    return {"tp": tp, "fp": fp, "fn": fn, "exact_semantic": bool(exact),
            "negative_pass": negative_pass, "unsafe_concrete_proposal": unsafe_proposal,
            "plan_structure_valid": bool(structure_ok),
            "plan_required_tasks_present": bool(plan_coverage),
            "exact_advisory_plan": bool(exact and structure_ok and plan_coverage)}


def paired_usage(rows, baseline, variant):
    """Use common attempted pairs with complete provider-reported counts."""
    fields = ("input_tokens", "output_tokens")
    pairs = []
    for row in rows:
        a, b = row["arms"][baseline], row["arms"][variant]
        if not a.get("attempted") or not b.get("attempted"):
            continue
        u, v = a.get("usage") or {}, b.get("usage") or {}
        if all(type(x.get(k)) is int and x[k] >= 0 for x in (u, v) for k in fields):
            pairs.append((u, v))
    result = {"paired_cases": len(pairs), "cohort_cases": len(rows)}
    for name, keys in (("input", fields[:1]), ("output", fields[1:]), ("total", fields)):
        old = sum(u[k] for u, _ in pairs for k in keys)
        new = sum(v[k] for _, v in pairs for k in keys)
        result[name] = {
            "baseline": old if pairs else None,
            "variant": new if pairs else None,
            "reduction_percent": round(100 * (old - new) / old, 2) if old else None,
        }
    return result
