import json

import pytest

from scripts.server import diagnostic_document_hypothesis as document_hypothesis
from scripts.server import diagnostic_hypothesis_expansion as hypothesis


def metadata():
    return {
        "equipment": "姿态执行机构",
        "goal": "理解输入到输出的动态响应",
        "time_column": "time_s",
        "label_column": "fault_label",
        "context_column": "mode",
        "observable_confirmed": True,
        "observations": [
            {"name": "torque_cmd", "unit": "N m"},
            {"name": "wheel_speed", "unit": "rpm"},
        ],
    }


def document():
    unrelated = [
        "历史背景资料段落 %02d：本段介绍测量校准、软件版本和文件格式。" % i
        for i in range(24)
    ]
    relevant = (
        "正常工况下，输入 torque_cmd 变化后，wheel_speed 响应存在动态滞后，"
        "需要结合时间历史和采样间隔分析。"
    )
    unrelated_after = "本章附录列出软件版本和文档编号。"
    distant_scope = "该关系仅在稳态附近且 mode 已确认时适用。"
    return "\n\n".join(unrelated + [relevant, unrelated_after] + unrelated[:8] + [distant_scope])


def payload(doc=None):
    return {
        "document": document() if doc is None else doc,
        "authorized": True,
        "metadata": metadata(),
    }


def test_retrieval_context_is_bounded_verbatim_and_keeps_distant_scope_clause():
    request = payload()
    prepared = document_hypothesis._prepare_context(request)
    assert prepared["status"] == "READY"
    assert prepared["document_bytes"] > prepared["context_bytes"]
    assert prepared["context_bytes"] <= document_hypothesis.MAX_CONTEXT_BYTES
    assert prepared["prompt_bytes"] <= document_hypothesis.MAX_INPUT_BYTES
    assert "lagged_response" in prepared["allowed_families"]
    assert prepared["scope_review_required"] is True
    assert prepared["all_scope_clauses_included"] is True
    assert prepared["complete_document_coverage"] is False

    source = request["document"]
    for span in prepared["evidence"]:
        assert source[span["start"]:span["end"]] == span["text"]
        assert document_hypothesis.retrieval._sha(span["text"]) == span["sha256"]
    scope_texts = [
        source[row["start"]:row["end"]]
        for row in prepared["scope_clause_refs"]
    ]
    assert any("仅在稳态附近" in text for text in scope_texts)

    prompt = json.loads(prepared["content"])
    assert "历史背景资料段落 00" not in prompt["m"][0][1]


def test_scope_clause_overflow_abstains_before_model_call(monkeypatch):
    text = "\n\n".join(
        ["正常工况下，输入 torque_cmd 变化后，wheel_speed 存在动态滞后。"]
        + ["该关系仅在第 %d 种已确认工况下适用。" % i
           for i in range(document_hypothesis.MAX_SCOPE_CLAUSES + 1)]
    )
    called = []
    monkeypatch.setattr(
        document_hypothesis.planner,
        "generate",
        lambda *args, **kwargs: called.append(True),
    )
    result = document_hypothesis.expand_document(payload(text))
    assert result["status"] == "NEEDS_CLARIFICATION"
    assert result["reason"] == "scope_clause_budget"
    assert result["generation_calls"] == 0
    assert not called


def test_document_expansion_uses_one_bounded_call_and_caches(monkeypatch):
    request = payload()
    prepared = document_hypothesis._prepare_context(request)
    assert prepared["status"] == "READY"
    source_ids = [row["id"] for row in prepared["evidence"]]
    scope_ids = [row["id"] for row in prepared["scope_clause_refs"]]
    positive_id = next(x for x in source_ids if x not in scope_ids)
    negative_id = scope_ids[0]

    monkeypatch.setattr(
        document_hypothesis.planner,
        "config",
        lambda: {
            "provider": "ollama",
            "model": "qwen2.5:1.5b",
            "port": 11434,
            "configured": True,
        },
    )
    monkeypatch.setattr(
        document_hypothesis.planner,
        "_model_identity",
        lambda cfg: "sha256:" + ("a" * 64),
    )
    calls = []

    def fake_generate(cfg, messages, schema, max_tokens):
        calls.append((messages, schema, max_tokens))
        return (
            {
                "hypotheses": [{
                    "family": "lagged_response",
                    "driver": "C1",
                    "response": "C2",
                    "support_status": "CONTRADICTED",
                    "scope": "lagged",
                    "evidence": [positive_id],
                    "contradictions": [negative_id],
                    "assumption_codes": ["time_history"],
                    "signal_codes": ["lag_response"],
                }],
                "questions": [],
            },
            {
                "input_tokens": 173,
                "output_tokens": 61,
                "cached_input_tokens": 0,
                "latency_ms": 23,
            },
            "qwen2.5:1.5b",
        )

    monkeypatch.setattr(document_hypothesis.planner, "generate", fake_generate)
    first = document_hypothesis.expand_document(request, use_cache=True)
    second = document_hypothesis.expand_document(request, use_cache=True)

    assert len(calls) == 1
    assert calls[0][2] == hypothesis.MAX_OUTPUT == 512
    assert first["generation_calls"] == 1
    assert first["usage"]["input_tokens"] == 173
    assert first["usage"]["output_tokens"] == 61
    assert first["candidates"][0]["evidence"][0]["sha256"]
    assert first["candidates"][0]["contradictions"][0]["source_type"]
    assert first["receipt_sha256"]
    assert first["advisory_plan"]["generation_calls"] == 0
    assert first["advisory_plan"]["unresolved"][0]["reason"] == "CONFLICT_REVIEW_REQUIRED"
    assert not any(task["kind"] == "prepare_offline_solver_inputs" for task in first["advisory_plan"]["tasks"])
    assert first["proposal_is_evidence"] is False
    assert first["semantic_truth_verified"] is False
    assert first["execution_authorized"] is False
    assert second["cache_hit"] is True
    assert second["generation_calls"] == 0
    assert second["current_usage"]["input_tokens"] == 0


def test_unknown_evidence_reference_is_rejected(monkeypatch):
    request = payload()
    monkeypatch.setattr(
        document_hypothesis.planner,
        "config",
        lambda: {
            "provider": "ollama",
            "model": "qwen2.5:1.5b",
            "port": 11434,
            "configured": True,
        },
    )
    monkeypatch.setattr(
        document_hypothesis.planner,
        "_model_identity",
        lambda cfg: "sha256:" + ("b" * 64),
    )
    monkeypatch.setattr(
        document_hypothesis.planner,
        "generate",
        lambda *args, **kwargs: (
            {
                "hypotheses": [{
                    "family": "lagged_response",
                    "driver": "C1",
                    "response": "C2",
                    "support_status": "TEXT_SUPPORTED",
                    "scope": "lagged",
                    "evidence": ["S999"],
                    "contradictions": [],
                    "assumption_codes": ["time_history"],
                    "signal_codes": ["lag_response"],
                }],
                "questions": [],
            },
            {"input_tokens": 100, "output_tokens": 40,
             "cached_input_tokens": 0, "latency_ms": 10},
            "qwen2.5:1.5b",
        ),
    )
    with pytest.raises(ValueError, match="原文证据引用无效"):
        document_hypothesis.expand_document(request, use_cache=False)


def test_unauthorized_or_malformed_document_request_is_rejected():
    request = payload()
    request["authorized"] = False
    with pytest.raises(ValueError):
        document_hypothesis.prepare_document_context(request)
    request = payload()
    request["metadata"]["unexpected"] = "must-not-pass"
    with pytest.raises(ValueError):
        document_hypothesis.prepare_document_context(request)
