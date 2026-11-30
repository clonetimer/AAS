"""Migrate an actual saved project produced by the pinned P3 release checkout."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

from diagnostic_portable_acceptance import (
    DATABASES, PortableApp, browser_session, canonical_hash, login,
    migrate_with_wrapper, progress, reopen, sha256, snapshot,
)


P3 = "dcf2a974b2560a052c3a193fafb95950018262ad"


def produce_p3_project(old, bundled, evidence):
    progress("Previous version: verifying the pinned P3 checkout")
    head = subprocess.check_output(["git", "-C", old, "rev-parse", "HEAD"], text=True).strip()
    assert head == P3, f"expected P3 {P3}, got {head}"
    subprocess.run(["git", "-C", old, "diff", "--quiet", "HEAD", "--"], check=True)
    assert not any((old / rel).parent.exists() for rel in DATABASES), "old checkout already has project data"
    assert not (old / "configs/.aas_admin.json").exists()
    env = {**os.environ, "AAS_DESIGN_EVIDENCE": str(evidence), "AAS_PLANNER_PROVIDER": "disabled",
           "AAS_DESIGN_PYTHON": str(bundled / ".python311/python.exe"),
           "AAS_DESIGN_PROVIDER_ROOT": str(bundled / "runtime/diagnostic_design"),
           "AAS_DISCOVERY_PROVIDER_ROOT": str(bundled / "runtime/diagnostic_discovery"),
           "AAS_WORKBENCH_AUTOGEN_ROOT": str(bundled / "runtime/diagnostic_mechanism_design")}
    # Keep the old server, HTTP handlers and browser test on the exact old source.
    for key in ("PYTHONHOME", "PYTHONPATH", "PYTEST_ADDOPTS"):
        env.pop(key, None)
    test = "tests/workbench_project_browser.py::test_diagnostic_project_resume_and_export"
    with tempfile.TemporaryDirectory(prefix="aas-p3-source-") as tmp:
        tmp_path = Path(tmp).resolve()
        progress("Previous version: running the original P3 project browser test (360s limit)")
        with (evidence / "previous-source-test.log").open("wb") as log:
            subprocess.run([sys.executable, "-m", "pytest", "-q", "--basetemp", tmp_path / "run", test],
                           cwd=old, env=env, check=True, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=360)
        copies = list(tmp_path.glob("run/*/app/" + DATABASES[0]))
        # pytest creates a 'current' symlink/junction to the same directory on some hosts.
        real = {p.resolve() for p in copies}
        assert len(real) == 1, "expected one P3 project database"
        app_root = real.pop().parents[2]
        for rel in DATABASES:
            assert (app_root / rel).is_file() and not (old / rel).parent.exists()
            # The old test has already stopped and joined its independent service processes.
            # Keep both stores including any SQLite sidecars; leave account files with the fixture.
            shutil.copytree((app_root / rel).parent, (old / rel).parent)
    return (evidence / "diagnostic-project/synthetic-diagnostic-project.json").read_bytes()


def original_comparison(old, project):
    attachment = project["detection_report"]
    pid = attachment["detection_project_id"]
    with closing(sqlite3.connect((old / DATABASES[1]).as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT p.plan_sha256,p.plan_json,r.task_id,r.status,r.report_sha256,r.report_json "
            "FROM diagnostic_design_projects p JOIN diagnostic_design_runs r ON r.project_id=p.id "
            "WHERE p.id=?", (pid,),
        ).fetchone()
    assert row and row[3] == "completed"
    plan, report = json.loads(row[1]), json.loads(row[5])
    assert canonical_hash(plan) == row[0] == attachment["plan_sha256"]
    assert canonical_hash(report) == row[4] == attachment["report_sha256"]
    assert report["project_id"] == pid and report["validation_results"]
    return plan, {"task_id": row[2], "status": row[3], "report": report}


def main():
    archive, evidence_root, old = (Path(arg).resolve() for arg in sys.argv[1:])
    evidence = evidence_root / "previous-p3-upgrade"
    evidence.mkdir()  # Distinct, fresh evidence for this upgrade path.
    bundled = evidence_root.parent / "测试 空格 便携版/AAS"
    old_export = produce_p3_project(old, bundled, evidence)
    project = json.loads(old_export)
    old_plan, old_run = original_comparison(old, project)
    target = PortableApp(archive, evidence_root.parent / "升级 P3 到 P4", evidence, "upgrade-target")
    with target.restricted_network():
        migration = migrate_with_wrapper(old, target)
        assert not (target.root / "configs/.aas_admin.json").exists()
        target.verify_full_package("after-p3-upgrade")
        with target.running("from-p3"), sync_playwright() as driver:
            browser = driver.chromium.launch(headless=True)
            try:
                with browser_session(browser, target) as (ctx, page):
                    frame = login(page, target, "p4-upgrade-admin", setup=True)
                    posts = []
                    ctx.on("request", lambda r: posts.append(r.url) if r.method == "POST" and
                           "/api/v2/diagnostic-design/" in r.url else None)
                    reopen(frame, project["project_id"])
                    export, run, frozen = snapshot(ctx, page, frame, target, project, evidence, "upgraded")
                    assert not posts, posts
                    assert export == old_export, "exported project bytes changed across versions"
                    assert json.loads(run) == old_run, "full P3 development report changed"
                    assert json.loads(frozen)["plan"] == old_plan, "original P3 frozen plan changed"
                    frame.locator("#projectDetection").scroll_into_view_if_needed()
                    page.screenshot(path=str(evidence / "upgraded-p3-project.png"))
            finally:
                browser.close()
        target.verify_full_package("after-stop")
    with archive.open("rb") as media:
        archive_hash = hashlib.file_digest(media, "sha256").hexdigest()
    record = {
        "status": "PASS", "archive_sha256": archive_hash, "previous_source_commit": P3, "target_commit": target.marker["source_commit"],
        "target_product_version": target.marker["product_version"], "migration_receipt": migration,
        "project_id": project["project_id"], "revision": project["revision"],
        "previous_project_export_sha256": sha256(old_export), "upgraded_project_export_sha256": sha256(export),
        "full_dev_report_sha256": canonical_hash(old_run["report"]), "frozen_plan_sha256": canonical_hash(old_plan),
        "provider_recomputation_on_open": False, "post_migration_full_integrity": True,
        "synthetic_demo": True, "human_acceptance": False,
    }
    (evidence / "previous-version-acceptance.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
