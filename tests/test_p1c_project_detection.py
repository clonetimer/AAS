"""The comparison receipt can only come from its saved workbench project."""
import copy
import os

import pytest

from scripts.server import diagnostic_design_p0 as p0
from scripts.server import diagnostic_design_p1 as p1
from scripts.server import diagnostic_mechanism_workbench as workbench
from scripts.server import diagnostic_workbench_autogen as autogen
from scripts.server import diagnostic_workbench_detection as detection
from scripts.server import diagnostic_workbench_projects as projects
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p0 import csv_data, request
from tests.test_diagnostic_design_p1 import fixture_csv, require_runtime, wait
from tests.test_p1c_workbench_autogen import req


def test_unknown_workbench_binding_cannot_freeze_independent_plan(tmp_path):
    raw = csv_data()
    body = request(raw)
    audit = p0.audit(raw, "flight.csv", body)
    assert audit["status"] == "REVIEW_REQUIRED"
    body.update(plan_sha256=audit["plan_sha256"], normal_confirmed=True)
    ordinary = p0.freeze(tmp_path, raw, "flight.csv", body)
    assert "workbench_project" not in ordinary["plan"]
    body["workbench_project"] = {
        "project_id": "f" * 32, "revision": 1, "design_binding_sha256": "a" * 64,
    }
    with pytest.raises((KeyError, ValueError)):
        p0.freeze(tmp_path, raw, "flight.csv", body)
    assert len(p0.list_projects(tmp_path)["projects"]) == 1


@pytest.fixture
def saved_design(tmp_path):
    if not os.environ.get("AAS_WORKBENCH_AUTOGEN_ROOT"):
        pytest.skip("exact autogen workbench runtime required")
    design_request = req()
    output = autogen.design(tmp_path, design_request)
    projects.remember_receipt(tmp_path, output)
    rr = design_request["review_request"]
    save = {
        "schema": projects.SAVE, "project_id": None, "expected_revision": 0,
        "draft_input": {k: rr[k] for k in workbench.BASE}, "review_request": rr,
        "reviewed_plan_sha256": design_request["reviewed_plan_sha256"],
        "evidence_binding_sha256": None, "design_binding_sha256": output["binding_sha256"],
    }
    source = projects.save_project(tmp_path, save)
    raw = fixture_csv().replace(b"rw_speed", b"command_u").replace(b"rw_temp", b"response_y")
    raw = raw.replace(b",label\n", b",fault_label\n")
    body = request(raw)
    prefill = output["baseline_prefill"]
    for field in ("equipment", "goal", "time_column", "label_column", "context_column", "observations"):
        body["config"][field] = prefill[field]
    body["config"]["mechanism"] = prefill["mechanism_note"]
    body["workbench_project"] = {
        "project_id": source["project_id"], "revision": source["revision"],
        "design_binding_sha256": output["binding_sha256"],
    }
    return save, raw, body


def freeze(root, raw, body):
    audited = p0.audit(raw, "flight.csv", body, root=root)
    assert audited["status"] == "REVIEW_REQUIRED"
    return p0.freeze(root, raw, "flight.csv", {
        **body, "plan_sha256": audited["plan_sha256"], "normal_confirmed": True,
    })


def test_bound_freeze_rechecks_metadata_and_source_revision(tmp_path, saved_design):
    save, raw, body = saved_design
    for changes in ({"unit": "kV"}, {"name": "rw_speed"}):
        bad = copy.deepcopy(body)
        bad["config"]["observations"][0].update(changes)
        with pytest.raises(ValueError):
            freeze(tmp_path, raw, bad)
    for key, value in (("equipment", "different device"), ("goal", "new goal"), ("label_column", ""),
                       ("context_column", ""), ("mechanism", "different scope"),
                       ("relation", {"kind": "affine_response", "driver": "command_u",
                                     "response": "response_y", "confirmed": True})):
        bad = copy.deepcopy(body)
        bad["config"][key] = value
        with pytest.raises(ValueError, match="基线需求"):
            freeze(tmp_path, raw, bad)
    # CSV column order can differ from the order of the reviewed driver/response.
    body["config"]["observations"].reverse()
    assert freeze(tmp_path, raw, body)["plan"]["workbench_project"] == body["workbench_project"]
    projects.save_project(tmp_path, {**save, "project_id": body["workbench_project"]["project_id"],
                                     "expected_revision": 1})
    with pytest.raises(ValueError, match="版本"):
        freeze(tmp_path, raw, body)


def test_substituting_a_twin_project_after_audit_invalidates_hash(tmp_path, saved_design):
    save, raw, body = saved_design
    audit = p0.audit(raw, "flight.csv", body, root=tmp_path)
    twin = projects.save_project(tmp_path, save)
    swapped = {**body["workbench_project"], "project_id": twin["project_id"]}
    with pytest.raises(ValueError, match="重新审查"):
        p0.freeze(tmp_path, raw, "flight.csv", {
            **body, "workbench_project": swapped, "plan_sha256": audit["plan_sha256"], "normal_confirmed": True,
        })


def test_only_frozen_project_actual_dev_comparison_can_be_attached(tmp_path, saved_design):
    require_runtime()
    save, raw, body = saved_design
    binding = body["workbench_project"]
    source = freeze(tmp_path, raw, body)
    independent = freeze(tmp_path, raw, {k: v for k, v in body.items() if k != "workbench_project"})
    assert source["id"] != independent["id"]
    twin = projects.save_project(tmp_path, save)  # identical channel names, units and design digest
    attach = {
        "project_id": binding["project_id"], "expected_revision": 1,
        "design_binding_sha256": binding["design_binding_sha256"], "detection_project_id": source["id"],
    }
    for invalid in ({**attach, "detection_project_id": independent["id"]}, {**attach, "expected_revision": 2},
                    {**attach, "project_id": twin["project_id"]}, {**attach, "design_binding_sha256": "a"*64}):
        with pytest.raises(ValueError, match="不属于"):
            detection.attach(tmp_path, invalid)
    with pytest.raises(ValueError, match="完成"):
        detection.attach(tmp_path, attach)
    with design_http_server(tmp_path) as (_, app):
        task = p1.start(app, source["id"])
        completed = wait(app, task["task_id"])
        assert completed["status"] == "completed", completed
    with pytest.raises(ValueError):
        detection.attach(tmp_path, {**attach, "metrics": [{"coverage": 1}]})
    updated = detection.attach(tmp_path, attach)
    summary = updated["detection_report"]
    dev = p1.get_run(tmp_path, source["id"])["report"]
    assert summary["report_sha256"] == p0._digest(dev)
    assert summary["candidate_comparison"] == dev["candidate_comparison"]
    assert summary["portfolio_metrics"] == dev["portfolio_metrics"]
    assert summary["recommendation"] == dev["recommendation"]
    assert summary["role_counts"] == {"train": 200, "calibration": 78, "validation": 58}
    assert summary["source_revision"] == 1 and updated["revision"] == 2
    assert summary["mechanism_compiled"] is summary["production_qualified"] is summary["final_scored"] is False
    assert "validation_results" not in summary and "validation_index" not in summary
    assert projects.get_project(tmp_path, binding["project_id"])["detection_report"] == summary
    assert projects.get_project(tmp_path, twin["project_id"])["detection_report"] is None
    with pytest.raises(projects.StaleRevision):
        detection.attach(tmp_path, attach)
