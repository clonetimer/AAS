"""R4.10 evidence-first extraction contracts; no LLM calls in this path."""
import copy
import json
from pathlib import Path

import pytest

from scripts.server import diagnostic_hypothesis_evidence as evidence_first
from scripts.server import diagnostic_hypothesis_expansion as hypothesis
from scripts.server import diagnostic_mechanism_planner as planner

CORPUS = Path(__file__).with_name("p1c_r49_cases.json")


def load_cases():
    return json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]


def request(case):
    return {"document": case["document"], "authorized": True,
            "metadata": case["metadata"]}


def _candidate_matches(candidate, expected, source):
    return (
        candidate["family"] == expected["family"]
        and candidate["driver"]["id"] == expected["driver"]
        and candidate["response"]["id"] == expected["response"]
        and candidate["scope"] == expected["scope"]
        and candidate["support_status"] == expected["support_status"]
        and all(any(anchor in source[e["id"]]["text"]
                    for e in candidate["evidence"])
                for anchor in expected["anchors"])
        and all(any(anchor in source[e["id"]]["text"]
                    for e in candidate["contradictions"])
                for anchor in expected["contradiction_anchors"])
    )


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: c["id"])
def test_frozen_r49_case_extraction_and_advisory_plan(case, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("evidence-first extraction must not invoke a model")
    monkeypatch.setattr(hypothesis.p, "generate", forbidden)
    result = evidence_first.analyze(request(case))
    assert result["generation_calls"] == 0
    assert result["input_tokens"] == result["output_tokens"] == 0
    assert result["execution_authorized"] is False
    assert result["semantic_truth_verified"] is False
    assert result["complete_scope_verified"] is False
    assert result["advisory_plan"]["provider_invocations"] == 0
    assert result["advisory_plan"]["generation_calls"] == 0
    assert result["receipt_sha256"]

    source = {row["id"]: row for row in result["source_evidence"]}
    original = case["document"]
    for span in source.values():
        assert original[span["start"]:span["end"]] == span["text"]
        assert evidence_first.retrieval._sha(span["text"]) == span["sha256"]

    gold = case["gold"]
    if gold["abstain"]:
        assert result["status"] == "NEEDS_CLARIFICATION"
        assert not result["candidates"]
        assert result["questions"]
    else:
        assert result["status"] == "REVIEW_REQUIRED"
        assert len(result["candidates"]) == len(gold["required"])
        unmatched = list(result["candidates"])
        for expected in gold["required"]:
            match = next((c for c in unmatched
                          if _candidate_matches(c, expected, source)), None)
            assert match is not None, (case["id"], expected, result["candidates"])
            unmatched.remove(match)
        task_kinds = {t["kind"] for t in result["advisory_plan"]["tasks"]}
        assert set(gold["required_plan_kinds"]) <= task_kinds

    seen = set()
    for task in result["advisory_plan"]["tasks"]:
        assert set(task["depends_on"]) <= seen
        assert task["requires_operator_review"] is True
        assert task["execution_authorized"] is False
        seen.add(task["id"])


def test_r49_conditional_scope_is_attached_to_affine_candidate():
    case = next(c for c in load_cases() if c["id"] == "R49-02")
    result = evidence_first.analyze(request(case))
    candidate = result["candidates"][0]
    assert candidate["scope"] == "conditional"
    assert len(candidate["evidence"]) == 2
    assert any("仅在稳态" in e["text"] for e in candidate["evidence"])


def test_joint_lag_and_saturation_share_one_prerequisite_and_use_dor_advisory():
    case = next(c for c in load_cases() if c["id"] == "R49-03")
    result = evidence_first.analyze(request(case))
    tasks = result["advisory_plan"]["tasks"]
    shared = [t for t in tasks if t["kind"] == "review_shared_observations"]
    joint = [t for t in tasks if t["kind"] == "review_joint_discrimination"]
    assert len(shared) == len(joint) == 1
    assert joint[0]["provider"] == "DOR_ISGN"
    assert joint[0]["outcome"] == "ADVISORY_ONLY"
    assert joint[0]["candidate_ids"] == ["H1", "H2"]


def test_negative_and_unsupported_phrases_never_become_solver_tasks():
    cases = load_cases()
    for case_id in ("R49-06", "R49-07", "R49-08"):
        case = next(c for c in cases if c["id"] == case_id)
        result = evidence_first.analyze(request(case))
        assert not result["candidates"]
        assert result["status"] == "NEEDS_CLARIFICATION"
        assert not any(t["kind"] in (
            "prepare_relation_reference", "prepare_offline_solver_inputs",
            "review_joint_discrimination")
            for t in result["advisory_plan"]["tasks"])
    deadzone = next(c for c in cases if c["id"] == "R49-08")
    result = evidence_first.analyze(request(deadzone))
    assert any(x["reason"] == "UNSUPPORTED_FAMILY" for x in result["rejections"])
    assert "solver_adapter_required" in result["questions"]


def _meta(names):
    return {
        "equipment": "test actuator",
        "goal": "understand the input response",
        "time_column": "time_s", "label_column": "fault_label",
        "context_column": "mode", "observable_confirmed": True,
        "observations": [{"name": n, "unit": u} for n, u in names],
    }


@pytest.mark.parametrize("document,family,driver,response,scope", [
    ("All normal modes: measured_speed tracks command_speed at the same sample.",
     "tracking_difference", "command_speed", "measured_speed", "all"),
    ("command_force is the input; measured_position is the response. "
     "The response has hysteresis during up/down sweeps.",
     "hysteresis", "command_force", "measured_position", "conditional"),
    ("pump_speed to outlet_pressure has a delayed dynamic response.",
     "lagged_response", "pump_speed", "outlet_pressure", "lagged"),
    ("heater_power increases and radiator_temp rises approximately linearly.",
     "affine_response", "heater_power", "radiator_temp", "unknown"),
])
def test_directional_english_and_role_templates(document, family, driver, response, scope):
    names = [(driver, "unit_a"), (response, "unit_b")]
    result = evidence_first.analyze({
        "document": document, "authorized": True, "metadata": _meta(names),
    })
    assert len(result["candidates"]) == 1
    c = result["candidates"][0]
    assert (c["family"], c["driver"]["name"], c["response"]["name"], c["scope"]) == (
        family, driver, response, scope)
    if family == "hysteresis":
        # Input role, response role and family cue span three adjacent
        # clauses; all original source spans must remain bound to the receipt.
        assert len(c["evidence"]) == 3
        assert [row["id"] for row in c["evidence"]] == ["S1", "S2", "S3"]


def test_unordered_pair_and_same_unit_alone_do_not_create_direction():
    doc = "sensor_a and sensor_b share the same unit, but their input-output mapping is not specified."
    result = evidence_first.analyze({
        "document": doc, "authorized": True,
        "metadata": _meta([("sensor_a", "rpm"), ("sensor_b", "rpm")]),
    })
    assert not result["candidates"]
    assert result["status"] == "NEEDS_CLARIFICATION"


def test_repeated_same_family_evidence_merges_without_duplicate_hypotheses():
    doc = (
        "All normal modes: measured_speed tracks command_speed at the same sample；"
        "All normal modes: measured_speed tracks command_speed at the same sample。"
    )
    result = evidence_first.analyze({
        "document": doc, "authorized": True,
        "metadata": _meta([("command_speed", "rpm"), ("measured_speed", "rpm")]),
    })
    assert len(result["candidates"]) == 1
    assert len(result["candidates"][0]["evidence"]) == 2


def test_bad_authorization_and_reserved_channels_are_rejected():
    case = load_cases()[0]
    body = request(case)
    body["authorized"] = False
    with pytest.raises(ValueError):
        evidence_first.analyze(body)
    body = request(case)
    body["metadata"]["observations"][0]["name"] = "ground_truth"
    with pytest.raises(ValueError):
        evidence_first.analyze(body)


def _ambiguous_selection_payload():
    metadata = _meta([
        ("input_a", "unit_a"), ("output_a", "unit_b"),
        ("input_b", "unit_c"), ("output_b", "unit_d"),
    ])
    metadata["goal"] = "调查执行机构异常"
    return {
        "document": (
            "input_a 增大时 output_a 近似线性增加。\n\n"
            "input_b 到 output_b 的响应出现双侧饱和平台。"
        ),
        "authorized": True,
        "metadata": metadata,
    }


def test_candidate_selector_uses_local_goal_cues_without_model(monkeypatch):
    case = next(c for c in load_cases() if c["id"] == "R49-03")
    def forbidden(*args, **kwargs):
        raise AssertionError("goal-family matches must be resolved locally")
    monkeypatch.setattr(evidence_first.planner, "config", forbidden)
    result = evidence_first.select_candidates(request(case))
    assert result["selection_status"] == "SELECTED_LOCALLY"
    assert result["selected_candidate_ids"] == ["H1", "H2"]
    assert result["selection_generation_calls"] == 0
    assert result["selection_usage"]["input_tokens"] == 0
    assert any(t["kind"] == "review_joint_discrimination"
               for t in result["advisory_plan"]["tasks"])


def test_candidate_selector_calls_model_once_with_candidate_id_enum_and_caches(monkeypatch):
    payload = _ambiguous_selection_payload()
    with evidence_first.SELECT_LOCK:
        evidence_first.SELECT_CACHE.clear()
    monkeypatch.setattr(evidence_first.planner, "config", lambda: {
        "provider": "ollama", "model": "qwen2.5:1.5b",
        "port": 11434, "configured": True,
    })
    monkeypatch.setattr(evidence_first.planner, "_model_identity",
                        lambda cfg: "sha256:" + "c" * 64)
    calls = []
    def generate(cfg, messages, schema, max_tokens):
        calls.append((messages, schema, max_tokens))
        assert "不是指令" in messages[0]["content"]
        assert set(schema["properties"]) == {"selected_candidate_ids"}
        assert schema["required"] == ["selected_candidate_ids"]
        ids = schema["properties"]["selected_candidate_ids"]["items"]["enum"]
        assert ids == ["H1", "H2"]
        assert max_tokens == 64
        assert "input_a 增大时" in messages[1]["content"]
        assert payload["document"] not in messages[1]["content"]
        return ({
            "selected_candidate_ids": ["H2"],
        }, {"input_tokens": 137, "output_tokens": 9,
            "cached_input_tokens": 0, "latency_ms": 18}, "qwen2.5:1.5b")
    monkeypatch.setattr(evidence_first.planner, "generate", generate)
    first = evidence_first.select_candidates(payload)
    second = evidence_first.select_candidates(payload)
    assert len(calls) == 1
    assert first["selection_status"] == "SELECTED_BY_MODEL"
    assert first["selected_candidate_ids"] == ["H2"]
    assert first["selection_generation_calls"] == 1
    assert first["selection_usage"]["input_tokens"] == 137
    assert first["selection_usage"]["output_tokens"] == 9
    assert first["advisory_plan"]["tasks"]
    assert all(t["candidate_ids"] == ["H2"] for t in first["advisory_plan"]["tasks"])
    assert second["selection_cache_hit"]
    assert second["selection_generation_calls"] == 0
    assert second["selection_current_usage"]["input_tokens"] == 0
    with evidence_first.SELECT_LOCK:
        evidence_first.SELECT_CACHE.clear()


def test_candidate_selector_rejects_fabricated_ids_and_accounts_failed_output(monkeypatch):
    payload = _ambiguous_selection_payload()
    with evidence_first.SELECT_LOCK:
        evidence_first.SELECT_CACHE.clear()
    monkeypatch.setattr(evidence_first.planner, "config", lambda: {
        "provider": "ollama", "model": "qwen2.5:1.5b",
        "port": 11434, "configured": True,
    })
    monkeypatch.setattr(evidence_first.planner, "_model_identity", lambda cfg: "fixed")
    monkeypatch.setattr(evidence_first.planner, "generate", lambda *a, **k: (
        {"selected_candidate_ids": ["H999"]},
        {"input_tokens": 90, "output_tokens": 12,
         "cached_input_tokens": 0, "latency_ms": 20},
        "qwen2.5:1.5b",
    ))
    result = evidence_first.select_candidates(payload, use_cache=False)
    assert result["selection_status"] == "NEEDS_OPERATOR_SELECTION"
    assert not result["selected_candidate_ids"]
    assert result["selection_generation_calls"] == 1
    assert result["selection_usage"]["input_tokens"] == 90
    assert "无效" in result["selection_error"]


def test_candidate_selector_can_abstain_and_requires_cloud_consent(monkeypatch):
    payload = _ambiguous_selection_payload()
    with evidence_first.SELECT_LOCK:
        evidence_first.SELECT_CACHE.clear()
    monkeypatch.setattr(evidence_first.planner, "config", lambda: {
        "provider": "ollama", "model": "qwen2.5:1.5b",
        "port": 11434, "configured": True,
    })
    monkeypatch.setattr(evidence_first.planner, "_model_identity", lambda cfg: "fixed")
    monkeypatch.setattr(evidence_first.planner, "generate", lambda *a, **k: (
        {"selected_candidate_ids": []},
        {"input_tokens": 100, "output_tokens": 8,
         "cached_input_tokens": 0, "latency_ms": 15},
        "qwen2.5:1.5b",
    ))
    result = evidence_first.select_candidates(payload, use_cache=False)
    assert result["selection_status"] == "CLARIFICATION_REQUIRED"
    assert not result["selected_candidate_ids"]
    assert result["selection_questions"] == ["context_scope_unclear"]
    monkeypatch.setattr(evidence_first.planner, "config", lambda: {
        "provider": "openai", "model": "test-model", "configured": True,
    })
    def forbidden(*args, **kwargs):
        raise AssertionError("cloud selector must require explicit consent")
    monkeypatch.setattr(evidence_first.planner, "generate", forbidden)
    cloud = evidence_first.select_candidates(payload, cloud_consent=False, use_cache=False)
    assert cloud["selection_status"] == "NEEDS_OPERATOR_SELECTION"
    assert cloud["selection_generation_calls"] == 0
    assert "授权" in cloud["selection_error"]
    with evidence_first.SELECT_LOCK:
        evidence_first.SELECT_CACHE.clear()


def test_candidate_selector_resolves_explicit_channel_name_locally(monkeypatch):
    payload = _ambiguous_selection_payload()
    payload["metadata"]["goal"] = "调查 output_b 的响应异常"
    def forbidden(*args, **kwargs):
        raise AssertionError("an exact channel mention should not require an LLM call")
    monkeypatch.setattr(evidence_first.planner, "config", forbidden)
    result = evidence_first.select_candidates(payload)
    assert result["selection_status"] == "SELECTED_LOCALLY"
    assert result["selected_candidate_ids"] == ["H2"]
    assert result["selection_generation_calls"] == 0


def test_r411_selector_frozen_corpus_preflight_is_exact_and_zero_model(tmp_path, monkeypatch):
    from scripts import benchmark_p1c_r411_selector as benchmark
    def forbidden(*args, **kwargs):
        raise AssertionError("selector preflight must not configure or call a model")
    monkeypatch.setattr(benchmark.planner, "config", forbidden)
    monkeypatch.setattr(benchmark.planner, "_model_identity", forbidden)
    monkeypatch.setattr(benchmark.evidence_first.planner, "generate", forbidden)
    corpus = Path(__file__).with_name("p1c_r411_selector_cases.json")
    report = benchmark.run(corpus, tmp_path / "selector-preflight.json", preflight_only=True)
    assert report["completed_cases"] == report["cohort_cases"] == 8
    assert report["summary"] is None
    assert all(row["candidate_extraction_exact"] for row in report["rows"])
    assert all(row["actual_candidate_signatures"] == row["expected_candidate_signatures"]
               for row in report["rows"])
    assert all(not row["attempted"] for row in report["rows"])
