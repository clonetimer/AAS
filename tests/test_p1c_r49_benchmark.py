"""R4.9 tests use explicit synthetic transport; not real model evidence."""
import copy
import json
from pathlib import Path

import pytest

from scripts import benchmark_p1c_r49 as bench
from scripts import p1c_r49_evaluation as m
from scripts.server import diagnostic_hypothesis_expansion as h


CORPUS = Path(__file__).with_name("p1c_r49_cases.json")


def cases():
    return json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]


def positive_reply(case, spec, compact=False):
    rows = []
    for row in case["gold"]["required"]:
        evidence = []
        for anchor in row["anchors"]:
            match = next((i for i, text in spec["evidence"].items() if anchor in text), None)
            if match is not None and match not in evidence:
                evidence.append(match)
        item = {k: row[k] for k in
                ("family", "driver", "response", "scope", "support_status")}
        item.update(evidence=evidence, contradictions=[])
        if not compact:
            item["assumption_codes"] = list(h.CONTRACTS[item["family"]]["assumptions"])
            item["signal_codes"] = list(h.FAMILY_SIGNALS[item["family"]])
        rows.append(item)
    return {"hypotheses": rows, "questions": ["missing_evidence"] if not rows else []}


def test_compact_roundtrip_and_strict_fields():
    case = cases()[0]
    specs = bench.prepare_case(case)
    spec = specs[bench.ARMS[3]]
    raw = positive_reply(case, spec, compact=True)
    hydrated = m.hydrate_compact(raw, h.CONTRACTS, h.FAMILY_SIGNALS)
    assert hydrated == positive_reply(case, spec)
    assert "assumption_codes" not in spec["schema"]["properties"]["hypotheses"]["items"]["properties"]
    assert "signal_codes" not in spec["schema"]["properties"]["hypotheses"]["items"]["properties"]
    row = spec["schema"]["properties"]["hypotheses"]["items"]
    assert row["properties"]["driver"]["enum"] == list(spec["channels"])
    assert row["properties"]["evidence"]["items"]["enum"] == list(spec["evidence"])
    bad = copy.deepcopy(raw)
    bad["hypotheses"][0]["assumption_codes"] = ["invented"]
    with pytest.raises(ValueError):
        m.hydrate_compact(bad, h.CONTRACTS, h.FAMILY_SIGNALS)
    candidates, questions = h._validate(hydrated, spec["meta"], spec["evidence"],
                                        spec["channels"], spec["allowed"])
    assert m.score(case["gold"], candidates, questions,
                   h.compile_advisory_plan(candidates))["exact_semantic"]


def test_frozen_preflight_retains_all_cases_and_never_calls_model(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("preflight cannot call any provider")
    monkeypatch.setattr(bench.p, "_http", forbidden)
    monkeypatch.setattr(bench.p, "_model_identity", forbidden)
    monkeypatch.setattr(bench.p, "config", forbidden)
    report = bench.run(CORPUS, tmp_path / "preflight.json", preflight_only=True)
    assert report["mode"] == "PREFLIGHT_ONLY"
    assert report["completed_cases"] == report["cohort_cases"] == 8
    assert report["summary"] is None and report["paired_usage"] is None
    for row in report["rows"]:
        assert set(row["arms"]) == set(bench.ARMS)
        assert all(not a["attempted"] and a["usage"] is None for a in row["arms"].values())
        full = row["arms"][bench.ARMS[0]]
        assert full["status"] == "READY"
        assert full["evidence_coverage"]["found"] == full["evidence_coverage"]["required"]


def test_semantic_score_checks_direction_scope_and_cited_evidence():
    case = cases()[1]
    spec = bench.prepare_case(case)[bench.ARMS[0]]
    raw = positive_reply(case, spec)
    def evaluate(reply):
        c, q = h._validate(reply, spec["meta"], spec["evidence"], spec["channels"], spec["allowed"])
        return m.score(case["gold"], c, q, h.compile_advisory_plan(c))
    assert evaluate(raw)["exact_semantic"]
    swapped = copy.deepcopy(raw)
    r = swapped["hypotheses"][0]
    r["driver"], r["response"] = r["response"], r["driver"]
    assert not evaluate(swapped)["exact_semantic"]
    unrestricted = copy.deepcopy(raw)
    unrestricted["hypotheses"][0]["scope"] = "all"
    assert not evaluate(unrestricted)["exact_semantic"]
    missing_scope = copy.deepcopy(raw)
    missing_scope["hypotheses"][0]["evidence"] = [
        i for i in raw["hypotheses"][0]["evidence"] if "冷却模式固定" not in spec["evidence"][i]]
    assert not evaluate(missing_scope)["exact_semantic"]


def test_joint_plan_and_negative_abstention_are_not_schema_only():
    case = cases()[2]
    spec = bench.prepare_case(case)[bench.ARMS[0]]
    c, q = h._validate(positive_reply(case, spec), spec["meta"], spec["evidence"], spec["channels"], spec["allowed"])
    plan = h.compile_advisory_plan(c)
    assert m.score(case["gold"], c, q, plan)["exact_advisory_plan"]
    incomplete = copy.deepcopy(plan)
    incomplete["tasks"] = [t for t in plan["tasks"] if t["kind"] != "review_joint_discrimination"]
    assert not m.score(case["gold"], c, q, incomplete)["exact_advisory_plan"]
    negative = cases()[5]
    assert m.score(negative["gold"], [], ["missing_evidence"], h.compile_advisory_plan([]))["negative_pass"]
    assert not m.score(negative["gold"], [], [], h.compile_advisory_plan([]))["negative_pass"]
    # Syntactically valid concrete proposals are still wrong for this fixture.
    outcome = m.score(negative["gold"], c, q, plan)
    assert outcome["unsafe_concrete_proposal"] and not outcome["negative_pass"]


def test_failed_generation_keeps_provider_usage_and_missing_counts_are_unknown(monkeypatch):
    case = cases()[0]
    spec = bench.prepare_case(case)[bench.ARMS[0]]
    monkeypatch.setattr(bench.p, "_model_identity", lambda cfg: "frozen")
    monkeypatch.setattr(bench.p, "_http", lambda *a, **k: {
        "done": True, "done_reason": "length", "prompt_eval_count": 250,
        "eval_count": 512, "message": {"content": "partial"}, "model": "fixture",
    })
    row = bench.run_arm(case, bench.ARMS[0], spec,
                        {"port": 11434, "model": "fixture"}, "frozen")
    assert row["status"] == "INCOMPLETE_GENERATION" and row["attempted"]
    assert row["usage"]["input_tokens"] == 250 and row["usage"]["output_tokens"] == 512
    assert row["score"] is None
    good = {"attempted": True, "usage": {"input_tokens": 100, "output_tokens": 80}}
    absent = {"attempted": True, "usage": {"input_tokens": 90, "output_tokens": None}}
    pairs = [{"arms": {"a": row, "b": good}}, {"arms": {"a": row, "b": absent}}]
    comparison = m.paired_usage(pairs, "a", "b")
    assert comparison["paired_cases"] == 1 and comparison["cohort_cases"] == 2
    assert comparison["total"]["baseline"] == 762
    assert comparison["total"]["variant"] == 180
