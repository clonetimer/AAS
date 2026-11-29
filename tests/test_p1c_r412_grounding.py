"""Authored software stress cases, not an independently held-out evaluation."""
import json
from pathlib import Path

import pytest

from scripts.server import diagnostic_goal_grounding as g
from scripts.server import diagnostic_hypothesis_evidence as e
from scripts.server import diagnostic_planner_retrieval as r


def candidate(cid, family, driver, response, status="TEXT_SUPPORTED"):
    return {"id": cid, "family": family, "driver": {"name": driver},
            "response": {"name": response}, "support_status": status}


POOL = [
    candidate("H1", "affine_response", "compressor_power", "cabin_pressure"),
    candidate("H2", "lagged_response", "heater_power", "housing_temp"),
    candidate("H3", "hysteresis", "motor_torque", "joint_pos"),
]
OBS = [{"name": n} for n in sorted({c[k]["name"] for c in POOL for k in ("driver", "response")})]


@pytest.mark.parametrize("goal,ids", [
    ("Monitor cabin_pressure", ["H1"]),
    ("监测压力异常", ["H1"]),
    ("Check housing temperature", ["H2"]),
    ("关注关节异常", []),
    ("Detect joint position", ["H3"]),
    ("检查迟滞", ["H3"]),
    ("Investigate pressure and temperature anomalies", ["H1", "H2"]),
    ("检查滞后与迟滞", ["H2", "H3"]),
    ("检查压力，另一个未说明的目标", []),
    ("Check pressure or temperature", []),
    ("Do not monitor pressure", []),
    ("不是压力，关注温度", []),
    ("检查 power", []),
    ("Check housing_temp2", []),
    ("Assess pressure saturation", []),
    ("Compare pressure and vibration", []),
])
def test_goal_stress_cases(goal, ids):
    result = g.resolve(goal, OBS, POOL, r.load_catalog())
    assert result["selected_candidate_ids"] == ids
    assert result["requires_operator_review"] and not result["execution_authorized"]
    assert not result["semantic_truth_verified"]
    assert g.resolve(goal, list(reversed(OBS)), list(reversed(POOL)), r.load_catalog())["selected_candidate_ids"] == ids
    for segment in result["segments"]:
        for hit in segment["channel_hits"] + segment["family_hits"]:
            assert goal[hit["start"]:hit["end"]] == hit["text"]


def test_alias_collision_and_same_pair_competing_mechanisms():
    extra = OBS + [{"name": "tank_pressure"}]
    assert not g.resolve("Monitor pressure", extra, POOL, r.load_catalog())["selected_candidate_ids"]
    assert g.resolve("Monitor cabin pressure", extra, POOL, r.load_catalog())["selected_candidate_ids"] == ["H1"]
    competing = POOL + [candidate("H4", "saturation", "compressor_power", "cabin_pressure")]
    assert not g.resolve("Monitor pressure", OBS, competing, r.load_catalog())["selected_candidate_ids"]
    assert g.resolve("Monitor pressure saturation", OBS, competing, r.load_catalog())["selected_candidate_ids"] == ["H4"]
    assert g.resolve("监测压力饱和", OBS, competing, r.load_catalog())["selected_candidate_ids"] == ["H4"]
    conflicted = [dict(POOL[0], support_status="CONTRADICTED")] + POOL[1:]
    assert not g.resolve("Monitor pressure", OBS, conflicted, r.load_catalog())["selected_candidate_ids"]


def test_catalog_alias_is_specific_not_a_physical_assertion():
    candidates = [candidate("H1", "affine_response", "pump_speed", "outlet_pressure"),
                  candidate("H2", "affine_response", "compressor_power", "tank_pressure")]
    observations = [{"name": n} for c in candidates for n in (c["driver"]["name"],c["response"]["name"])]
    assert g.resolve("监测出口压力", observations, candidates, r.load_catalog())["selected_candidate_ids"] == ["H1"]
    assert not g.resolve("监测压力", observations, candidates, r.load_catalog())["selected_candidate_ids"]


def test_frozen_r411_development_cohort_and_receipt(monkeypatch):
    def forbidden(*a, **kw):
        raise AssertionError("local R4.12 must not configure or invoke a model")
    monkeypatch.setattr(e.planner, "config", forbidden)
    monkeypatch.setattr(e.planner, "generate", forbidden)
    data = json.loads((Path(__file__).parent / "p1c_r411_selector_cases.json").read_text(encoding="utf-8"))
    # S04 reversal alone is deliberately not a hysteresis inference.
    for case in data["cases"]:
        payload = {"document": case["document"], "authorized": True, "metadata": case["metadata"]}
        result = e.select_grounded_candidates(payload)
        assert result["selection_generation_calls"] == 0
        assert result["selection_current_usage"]["input_tokens"] == result["selection_current_usage"]["output_tokens"] == 0
        sig = lambda rows: {(x["family"], x["driver"], x["response"]) for x in rows}
        actual = {(c["family"],c["driver"]["name"],c["response"]["name"]) for c in result["selected_candidates"]}
        expected = set() if case["id"] == "S04" else sig(case["gold"]["selected"])
        assert actual == expected, case["id"]
        assert result["selection_receipt_sha256"] == e.planner.digest(result["selection_receipt"])
        assert result["selection_receipt"]["selected_plan_sha256"] == result["advisory_plan"]["plan_sha256"]
        assert not result["execution_authorized"]
        for task in result["advisory_plan"]["tasks"]:
            assert set(task["candidate_ids"]).issubset(result["selected_candidate_ids"])
            assert not task["execution_authorized"]
