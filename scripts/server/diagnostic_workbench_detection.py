"""Bind a frozen baseline and its persisted DEV comparison to a reviewed project."""
from __future__ import annotations

from scripts.server import diagnostic_design_p0 as inputs
from scripts.server import diagnostic_design_p1 as runs
from scripts.server import diagnostic_workbench_projects as projects


def bind_inputs(root, binding, config):
    if (not isinstance(binding, dict)
            or set(binding) != {"project_id", "revision", "design_binding_sha256"}
            or type(binding["revision"]) is not int or binding["revision"] < 1):
        raise ValueError("机理项目交接信息无效，请从已保存项目重新打开")
    project = projects.get_project(root, binding["project_id"])
    design = project.get("design")
    if (project["revision"] != binding["revision"] or not design
            or binding["design_binding_sha256"] != design["binding_sha256"]):
        raise ValueError("机理项目版本或算法需求已变化，请重新打开项目")
    prefill = design["baseline_prefill"]
    fields = ("equipment", "goal", "time_column", "context_column", "label_column")
    expected = {row["name"]: row["unit"] for row in prefill["observations"]}
    actual = {row["name"]: row["unit"] for row in config["observations"]}
    if (any((config.get(key) or "") != prefill[key] for key in fields)
            or config["mechanism"] != prefill["mechanism_note"]
            or expected != actual or config.get("relation") or config.get("planner_provenance")):
        raise ValueError("设备、目标、参量、单位或机理关系与已保存的基线需求不一致，请核对后重新审查")
    return {
        "project_id": project["project_id"], "revision": project["revision"],
        "design_binding_sha256": design["binding_sha256"],
    }


def attach(root, request):
    fields = {"project_id", "expected_revision", "design_binding_sha256", "detection_project_id"}
    if (not isinstance(request, dict) or set(request) != fields
            or type(request["expected_revision"]) is not int or request["expected_revision"] < 1):
        raise ValueError("请指定已保存机理项目、版本、算法需求和冻结检测方案")
    frozen = inputs.get_project(root, request["detection_project_id"])
    binding = frozen["plan"].get("workbench_project")
    if binding != {"project_id": request["project_id"], "revision": request["expected_revision"],
                   "design_binding_sha256": request["design_binding_sha256"]}:
        raise ValueError("冻结检测方案不属于此机理项目、版本或算法需求")

    # Load the digest-checked DEV report by ID. Client-supplied metrics and
    # the separate FINAL/replay tables are never consulted.
    run = runs.get_run(root, frozen["id"])
    if run["status"] != "completed":
        raise ValueError("请先完成此冻结方案的开发验证比较")
    report = run["report"]
    if (report.get("schema") != runs.SCHEMA or report.get("project_id") != frozen["id"]
            or report.get("plan_sha256") != frozen["plan_sha256"]
            or report.get("status") not in ("DEV_COMPARISON_COMPLETE", "DEV_EVIDENCE_INSUFFICIENT")
            or report.get("mechanism_compiled") is not False
            or report.get("final_scored") is not False or report.get("final_payload_sent") is not False
            or report.get("production_qualified") is not False
            or set(report.get("role_counts", {})) != {"train", "calibration", "validation"}
            or len(report.get("candidate_comparison", [])) < 2):
        raise ValueError("开发验证报告与已冻结的基线方案不一致")
    summary = {
        "schema": "AAS-WORKBENCH-DETECTION-REPORT/1",
        "detection_project_id": frozen["id"], "filename": frozen["plan"]["source"]["filename"],
        "plan_sha256": frozen["plan_sha256"], "report_sha256": inputs._digest(report),
        "design_binding_sha256": binding["design_binding_sha256"],
        "source_revision": binding["revision"],
        **{key: report[key] for key in ("status", "providers", "role_counts", "candidate_comparison",
            "portfolio_metrics", "recommendation", "mechanism_compiled", "final_scored", "production_qualified")},
    }
    return projects.update_detection(root, binding["project_id"], binding["revision"],
                                     binding["design_binding_sha256"], summary)
