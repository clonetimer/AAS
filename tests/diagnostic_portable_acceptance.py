"""Exercise the real service from two Windows ZIP extractions with bundled Python.

The build host drives Chromium. Application processes run under their extracted
interpreter, without network installation, upstream checkouts, or host providers.
"""
from __future__ import annotations

from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time
import zipfile

from playwright.sync_api import expect, sync_playwright
import psutil

from diagnostic_measured_flow import run_hydraulic_replay
from diagnostic_project_flow import (
    API, project_tools, reopen, run_and_attach_comparison, run_review_evidence_design, save_draft,
)

DATABASES = (
    "datasets/diagnostic_workbench/projects.sqlite3",
    "datasets/user_csv_workspaces/user_csv_workspace.sqlite",
)
STAGES = ["DRAFT", "REVIEWED", "EVIDENCE_READY", "DESIGN_READY", "DETECTION_REPORTED"]
PROVIDERS = {
    "autogen": "99beaaa795a72c9106877cf982f042ee7ab864f1",
    "dor": "604fea653fb9f3f640ac2693496fff24d5dcd097",
    "discovery_dor": "604fea653fb9f3f640ac2693496fff24d5dcd097",
    "mechanism_autogen": "c6dcf31bd99736de9932f4e7ecc354019e8fb03b",
}


def progress(message):
    clock = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    print(f"[{clock}] {message}", flush=True)


def print_log_tail(path):
    if path.is_file():
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 1600))
            tail = stream.read(1600).decode("utf-8", errors="backslashreplace")
        # Some Windows runners use a legacy code page for their console.
        print(f"{path.name}: {ascii(tail)}", flush=True)


def check_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_hash(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8"))


class PortableApp:
    def __init__(self, archive, destination, evidence, label):
        # Never reuse an existing workspace or a previous passing run.
        progress(f"{label}: verifying ZIP CRC and extracting fresh installation")
        destination.mkdir()
        with zipfile.ZipFile(archive) as media:
            assert media.testzip() is None
            media.extractall(destination)
        self.root = destination / "AAS"
        self.exe = self.root / ".python311/python.exe"
        assert self.exe.is_file()
        for rel in (*DATABASES, "datasets/aas_telemetry_v2.sqlite", "configs/.aas_admin.json"):
            assert not (self.root / rel).exists(), rel
        self.marker = json.loads((self.root / "portable-diagnostic.json").read_text(encoding="utf-8"))
        assert self.marker["schema"] == "AAS-DIAGNOSTIC-PORTABLE/2"
        assert self.marker["scope"] == "DIAGNOSTIC_PROJECTS_AND_BASELINE"
        assert self.marker["product_version"] == "P4" and self.marker["provider_commits"] == PROVIDERS
        self.port = check_port()
        self.url = "http://127.0.0.1:" + str(self.port)
        self.evidence = evidence
        self.label = label
        system = Path(os.environ["SystemRoot"])
        self.ps = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
        missing = str(self.root / "absent-provider")
        self.env = {
            **os.environ, "PATH": os.pathsep.join([str(system / "System32"), str(system)]),
            "PYTHONHOME": missing, "PYTHONPATH": missing, "AAS_DESIGN_PYTHON": missing + ".exe",
            "AAS_DESIGN_PROVIDER_ROOT": missing, "AAS_DISCOVERY_PROVIDER_ROOT": missing,
            "AAS_WORKBENCH_AUTOGEN_ROOT": missing, "AAS_PLANNER_PROVIDER": "disabled", "PIP_NO_INDEX": "1",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost",
        }

    def command(self, args, log, env=None):
        name = self.label + "-" + log
        stdout_path = self.evidence / (name + ".log")
        stderr_path = self.evidence / (name + ".stderr.log")
        progress(f"{name}: starting command; output is in {stdout_path.name} and {stderr_path.name}")
        started = time.monotonic()
        # The launcher may leave the server running after it exits. Waiting on
        # pipe EOF can outlive the launcher indefinitely on Windows; wait on
        # its process handle instead. JSON callers read the completed file.
        with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
            child = subprocess.Popen(args, cwd=self.root, env=self.env if env is None else env,
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=err, close_fds=True)
            try:
                result = child.wait(timeout=180)
            except subprocess.TimeoutExpired:
                progress(f"{name}: timed out after 180s; launcher PID {child.pid}")
                child.kill()
                child.wait(timeout=15)
                for path in (stdout_path, stderr_path, self.root / "logs/service.stderr.log"):
                    print_log_tail(path)
                raise
        progress(f"{name}: exit {result} after {time.monotonic() - started:.1f}s")
        if result:
            print_log_tail(stdout_path)
            print_log_tail(stderr_path)
            raise RuntimeError(f"{name} returned {result}. See the acceptance logs.")
        return stdout_path.read_bytes()

    def powershell(self, args, log, env=None):
        return self.command([self.ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args], log, env)

    @contextmanager
    def restricted_network(self):
        rule = f"AAS-Portable-{os.getpid()}-{self.label}"
        program = "'" + str(self.exe).replace("'", "''") + "'"
        try:
            self.powershell(["-Command", f"$ErrorActionPreference='Stop'; New-NetFirewallRule -DisplayName '{rule}' "
                             f"-Direction Outbound -Program {program} -Action Block -Profile Any -RemoteAddress "
                             f"'Internet' | Out-Null; Get-NetFirewallRule -DisplayName '{rule}' | Format-List "
                             "DisplayName,Enabled,Direction,Action,Profile"], "firewall-rule", os.environ)
            probe = ("import socket, sys\ntry:\n s=socket.create_connection(('1.1.1.1',443),timeout=4);"
                     "s.close();sys.exit(7)\nexcept OSError as e:\n print(type(e).__name__,str(e))")
            assert self.command([self.exe, "-I", "-B", "-c", probe], "outbound-probe").strip()
            yield
        finally:
            self.powershell(["-Command", f"$ErrorActionPreference='Stop'; Get-NetFirewallRule -DisplayName '{rule}' "
                             "-ErrorAction SilentlyContinue | Remove-NetFirewallRule"], "firewall-cleanup", os.environ)

    def verify_full_package(self, phase):
        output = self.command([self.exe, "-I", "-B", self.root / "scripts/verify_diagnostic_portable.py"],
                              phase + "-full-integrity")
        result = json.loads(output)
        assert result["status"] == "PASS" and result["runtime_only"] is False
        assert result["provider_commits"] == PROVIDERS

    def shortcut(self, name, args, log):
        # Each relative batch filename is fixed and the cwd may contain spaces
        # or ampersands. PATH is still restricted to the two system directories.
        cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
        command = [cmd, "/D", "/Q", "/V:OFF", "/C", fr".\{name}.cmd", *args]
        # A caller's RC must not leak back through the wrapper's endlocal.
        return self.command(command, log, {**self.env, "RC": "83"})

    @contextmanager
    def running(self, phase):
        desktop_entry = phase == "first"
        service_file = self.root / ".aas-service.json"
        process = None
        try:
            if desktop_entry:
                output = self.shortcut("Start-AAS", ["-Port", str(self.port)], phase + "-start")
                assert self.url.encode("ascii") in output.replace(b"\0", b""), "launcher did not print its local URL"
            else:
                self.powershell(["-File", self.root / "Start-AAS.ps1", "-Port", str(self.port)], phase + "-start")
            record = json.loads(service_file.read_text(encoding="utf-8-sig"))
            assert record["port"] == self.port
            process = psutil.Process(record["pid"])
            assert self.exe.samefile(process.exe()), "unexpected server executable"
            progress(f"{self.label}-{phase}: launcher returned; verified embedded server PID {record['pid']} on port {self.port}")
            yield
        finally:
            if service_file.is_file():
                if desktop_entry:
                    # Common PowerShell switch also selects the unattended command-line error path.
                    self.shortcut("Stop-AAS", ["-Verbose"], phase + "-stop")
                else:
                    self.powershell(["-File", self.root / "Stop-AAS.ps1"], phase + "-stop")
                assert not service_file.exists(), "stop left an active service record"
                assert process is None or not process.is_running(), "stop left the verified server running"


@contextmanager
def browser_session(browser, app):
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
    errors, external = [], []

    def route(req):
        if req.request.url.startswith((app.url + "/", "data:", "blob:")):
            req.continue_()
        else:
            external.append(req.request.url)
            req.abort()

    ctx.route("**/*", route)
    ctx.on("page", lambda page: page.on("pageerror", lambda e: errors.append(str(e))))
    try:
        yield ctx, ctx.new_page()
        assert not errors, errors
        assert not external, external
    finally:
        ctx.close()


def login(page, app, username, setup=False, screenshot=None):
    progress("Browser: choosing mechanism analysis and observation planning on the launcher homepage")
    page.goto(app.url + "/", wait_until="domcontentloaded")
    expect(page.locator('.task-entry[data-module="diagnostic-design"]')).to_contain_text("遥测异常检测与回放")
    mechanism = page.locator('.task-entry[data-module="mechanism-workbench"]')
    expect(mechanism).to_contain_text("机理分析与观测规划")
    mechanism.click()
    if setup:
        expect(page.locator("#accessTitle")).to_contain_text("初始化管理员", timeout=15000)
    page.locator("#loginUser").fill(username)
    page.locator("#loginPassword").fill("Fixture-password-123")
    if screenshot:
        page.screenshot(path=str(screenshot))
    page.locator("#loginSubmit").click()
    expect(page).to_have_url(app.url + "/index.html#mechanism-workbench", timeout=20000)
    frame = page.frame_locator("#workspace")
    expect(frame.locator("#projectHeading")).to_be_visible(timeout=15000)
    return frame


def legacy_baseline(ctx, page, app, evidence):
    # Preserve the original P2-B CSV/affine, real FINAL/model export and replay gates.
    url, root = app.url, app.root
    progress("Browser: testing original CSV, frozen model, FINAL and replay workflow")
    page.goto(url + "/index.html#diagnostic-design")
    f = page.frame_locator("#workspace")
    expect(f.get_by_role("heading",name="开始使用")).to_be_visible(timeout=15000)
    page.screenshot(path=str(evidence/"02-first-use.png"))
    f.locator("#caseFileHelp > summary").click()
    example_link=f.locator("#telemetryExampleDownload")
    expect(example_link).to_have_text("下载飞轮示例遥测")
    with page.expect_download() as d:example_link.click()
    demo=evidence/"example.csv";d.value.save_as(str(demo))
    f.locator("#file").set_input_files(str(demo));f.locator("#inspect").click()
    expect(f.locator("#fileStatus")).to_contain_text("480 行",timeout=15000)
    f.locator("#equipment").fill("便携版合成飞轮")
    f.locator("#goal").fill("检测响应偏离")
    f.locator("#mechanism").fill("正常响应随输入变化；仅合成示例。")
    f.locator("#contextColumn").select_option("mode")
    f.get_by_label("选择 rw_speed",exact=True).check();f.get_by_label("rw_speed 单位",exact=True).fill("rpm")
    f.get_by_label("选择 rw_temp",exact=True).check();f.get_by_label("rw_temp 单位",exact=True).fill("°C")
    f.locator("#relationKind").select_option("affine_response")
    f.locator("#relationDriver").select_option("rw_speed");f.locator("#relationResponse").select_option("rw_temp");f.locator("#relationConfirmed").check()
    f.locator("#observable").check();f.locator("#embargo").fill("2")
    f.locator("#audit").click();expect(f.locator("#auditSummary")).to_contain_text("数据检查通过",timeout=15000)
    f.locator("#normalConfirmed").check();f.locator("#freeze").click()
    expect(f.locator("#designStart")).to_be_enabled(timeout=15000);f.locator("#designStart").click()
    expect(f.locator("#frozenControls")).to_be_visible(timeout=120000)
    expect(f.locator("#frozenAvailability")).to_contain_text("4 个候选已保存")
    candidate=f.locator("#finalCandidate").input_value()
    if not candidate:
        # Explicit exploratory choice if no recommendation, not hidden auto-selection.
        f.locator("#finalCandidate").select_option("pca_residual")
        candidate="pca_residual"
    f.locator("#finalConfirm").check();f.locator("#finalStart").click()
    expect(f.locator("#finalReport")).to_be_visible(timeout=120000)
    f.locator("#finalReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"03-model-ready.png"))
    with page.expect_download() as d:f.locator("#exportFrozenModel").click()
    d.value.save_as(str(evidence/"model.zip"))
    with zipfile.ZipFile(evidence/"model.zip") as z:assert z.testzip() is None
    rows=list(csv.reader(io.StringIO(demo.read_text(encoding="utf-8"))))
    replay=evidence/"replay.csv"
    with replay.open("w",encoding="utf-8",newline="") as h:
        w=csv.writer(h);w.writerow(rows[0])
        for i,row in enumerate(rows[339:349]):
            if i==9:row[3]="unseen_mode"
            w.writerow(row)
    f.locator("#dd-tab-replay").click()
    f.locator("#replayFile").set_input_files(str(replay));f.locator("#replayConfirm").check()
    f.locator("#replayStart").click();expect(f.locator("#replayReport")).to_be_visible(timeout=120000)
    expect(f.locator("#replaySummary")).to_contain_text("未决 1 行")
    expect(f.locator("#replayFirstAlarm")).to_be_visible()
    expect(f.locator("#replayFilterCount")).to_contain_text("显示前 10 行")
    f.locator('[data-replay-filter="unresolved"]').click()
    expect(f.locator("#replayRows tr")).to_have_count(1)
    f.locator('[data-replay-filter="alarm"]').click()
    expect(f.locator("#replayRows tr")).not_to_have_count(0)
    f.locator("#jumpFirstAlarm").click()
    f.locator('[data-replay-filter="all"]').click()
    f.locator("#replayReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"04-replay.png"))
    with page.expect_download() as d:f.locator("#exportReplay").click()
    d.value.save_as(str(evidence/"replay-decisions.csv"))
    projects=ctx.request.get(url+"/api/v2/diagnostic-design/projects").json()["projects"]
    pid=next(row["id"] for row in projects if row["equipment"]=="便携版合成飞轮")
    state=ctx.request.get(url+"/api/v2/diagnostic-design/frozen-status?id="+pid).json()
    report=ctx.request.get(url+"/api/v2/diagnostic-design/run?id="+pid).json()["report"]
    replay_report=ctx.request.get(url+"/api/v2/diagnostic-design/replay-result?id="+pid+"&replay_id="+state["replays"][0]["id"]).json()
    (evidence/"fixture-report.json").write_text(json.dumps({"design":report,"final":state["final"],"replay":replay_report},ensure_ascii=False,indent=2),encoding="utf-8")
    assert state["final"]["report"]["fit_calls"]==0 and replay_report["report"]["fit_calls"]==0
    assert state["final"]["model_sha256"]==replay_report["model_sha256"]
    assert not (root/"datasets/aas_telemetry_v2.sqlite").exists()
    return {
        "id": pid, "model_saved": 4, "selected_candidate": candidate,
        "final_rows": state["final"]["report"]["metrics"]["rows"],
        "replay_rows": replay_report["report"]["metrics"]["rows"],
        "replay_unresolved": replay_report["report"]["metrics"]["unresolved"],
    }


def verify_bundled_case(ctx, app, evidence):
    page = ctx.new_page()
    page.goto(app.url + "/index.html#diagnostic-design")
    frame = page.frame_locator("#workspace")
    frame.get_by_role("button", name="运行案例并查看结果").click()
    expect(frame.locator("#designReport")).to_be_visible(timeout=120000)
    expect(frame.locator("#designRecommendation")).to_contain_text("PCA 残差检测")
    frame.locator("#designMetrics").scroll_into_view_if_needed()
    page.screenshot(path=str(evidence / "09-runnable-case.png"))
    frame.get_by_role("tab", name="检测设置").click()
    frame.get_by_text("机理助手 · 检查参量关系（可选）", exact=True).click()
    frame.get_by_role("button", name="检查参量关系", exact=True).click()
    expect(frame.locator("#plannerCandidates")).to_contain_text("rw_temp")
    expect(frame.locator("#plannerCandidates")).to_contain_text("rw_speed")
    frame.locator("#plannerCandidates").scroll_into_view_if_needed()
    page.screenshot(path=str(evidence / "10-mechanism-assistant.png"))
    page.close()


def legacy_reopen(page, app, evidence):
    page.goto(app.url + "/index.html#diagnostic-design")
    f = page.frame_locator("#workspace")
    f.locator("#dd-tab-projects").click()
    row = f.locator("#projects .dd-project").filter(has_text="便携版合成飞轮")
    row.get_by_role("button", name="查看", exact=True).click()
    f.locator("#dd-tab-replay").click()
    expect(f.locator("#finalReport")).to_be_visible(timeout=15000)
    f.get_by_role("button", name="查看回放", exact=True).click()
    expect(f.locator("#replayRows tr")).to_have_count(10)
    page.screenshot(path=str(evidence / "05-reopen.png"))


def snapshot(ctx, page, frame, app, project, evidence, phase):
    """Read the export and full frozen report via public UI and normal server endpoints."""
    progress(f"Browser: checking exported project and full DEV report ({phase})")
    project_id = project["project_id"]
    expect(frame.locator("#projectDetection")).to_be_visible(timeout=15000)
    expect(frame.locator("#documentText")).to_have_value(project["draft_input"]["document"])
    expect(frame.locator("#evidenceRows tr")).to_have_count(4)
    expect(frame.locator("#algorithmRequirements tr")).to_have_count(11)
    project_tools(frame)
    with page.expect_download() as download:
        frame.locator("#exportProject").click()
    dest = evidence / ("project-" + phase + ".json")
    download.value.save_as(str(dest))
    exported = ctx.request.get(app.url + API + "project-export?id=" + project_id)
    assert exported.ok and dest.read_bytes() == exported.body()
    assert json.loads(exported.body()) == project
    assert project["stage"] == "DETECTION_REPORTED"
    assert [h["stage"] for h in project["history"]] == STAGES
    assert project["evidence"]["provider_calls"] == 1 and project["evidence"]["generation_calls"] == 0
    assert project["evidence"]["numerical_result"]["active_discovery"]["provider_commit"] == PROVIDERS["discovery_dor"]
    assert project["design"]["binding"]["provider_commit"] == PROVIDERS["mechanism_autogen"]
    assert project["design"]["provider_calls"] == 1 and project["design"]["generation_calls"] == 0
    summary = project["detection_report"]
    pid = summary["detection_project_id"]
    with ctx.expect_page() as popup:
        frame.locator("#projectDetection a").click()
    report_page = popup.value
    expect(report_page).to_have_url(app.url + "/diagnostic-design.html?project=" + pid)
    expect(report_page.locator("#projectDetectionStatus")).to_contain_text("已保存", timeout=30000)
    expect(report_page.locator("#designMetrics tr")).to_have_count(4)
    expect(report_page.locator("#designProvenance")).to_contain_text("最终留出未评分")
    response = ctx.request.get(app.url + "/api/v2/diagnostic-design/run?id=" + pid)
    frozen = ctx.request.get(app.url + "/api/v2/diagnostic-design/project?id=" + pid)
    assert response.ok and frozen.ok
    saved = response.json()
    assert saved["status"] == "completed"
    report = saved["report"]
    assert report["project_id"] == pid
    assert report["plan_sha256"] == frozen.json()["plan_sha256"] == summary["plan_sha256"]
    assert frozen.json()["plan"]["workbench_project"] == {
        "project_id": project_id, "revision": summary["source_revision"],
        "design_binding_sha256": project["design"]["binding_sha256"],
    }
    assert project["review"]["generation_calls"] == 0
    for stage in (project["evidence"], project["design"]):
        assert stage["generation_calls"] == stage["input_tokens"] == stage["output_tokens"] == 0
    assert canonical_hash(report) == summary["report_sha256"]
    assert summary["candidate_comparison"] == report["candidate_comparison"]
    assert len(summary["candidate_comparison"]) == 3 and len(report["validation_results"]) == 3
    assert summary["status"] == "DEV_COMPARISON_COMPLETE"
    assert report["providers"] == {key: PROVIDERS[key] for key in ("autogen", "dor")}
    assert report["validation_index"] and report["role_counts"]["validation"] == len(report["validation_index"])
    assert report["final_scored"] is report["final_payload_sent"] is report["mechanism_compiled"] is False
    if phase == "migrated":
        report_page.locator("#designReport").scroll_into_view_if_needed()
        report_page.screenshot(path=str(evidence / "07-migrated-dev-report.png"))
        frame.locator("#projectHistory summary").click()
        expect(frame.locator("#projectVersions li")).to_have_count(5)
        frame.locator("#projectHistory").scroll_into_view_if_needed()
        page.screenshot(path=str(evidence / "08-migrated-project.png"))
    report_page.close()
    return exported.body(), response.body(), frozen.body()


def reopen_and_verify(ctx, page, frame, app, project, evidence, phase, original):
    posts = []
    # Reopening the offline records must not rerun a planner/model or rewrite a revision.
    def record(req):
        if req.method == "POST" and "/api/v2/diagnostic-design/" in req.url:
            posts.append(req.url)
    ctx.on("request", record)
    try:
        reopen(frame, project["project_id"])
        current = snapshot(ctx, page, frame, app, project, evidence, phase)
        assert current == original, f"{phase}: project, full DEV run or frozen plan changed"
        assert not posts, posts
    finally:
        ctx.remove_listener("request", record)


def check_stopped_databases(root, legacy_id):
    for rel in DATABASES:
        path = root / rel
        assert path.is_file()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            if rel == DATABASES[1]:
                assert db.execute("SELECT COUNT(*) FROM diagnostic_design_models WHERE project_id=?",
                                  (legacy_id,)).fetchone()[0] == 4


def migrate_with_wrapper(source_root, target):
    wrapper = target.root / "Migrate-Projects.cmd"
    assert wrapper.is_file()
    cmd_exe = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
    # Give cmd.exe a native command line. Relative wrapper is resolved under
    # target.root. Expansion inside quotes preserves spaces and ampersands.
    cmd = subprocess.list2cmdline([str(cmd_exe), "/D", "/Q", "/V:OFF", "/C", r".\Migrate-Projects.cmd"])
    cmd += ' "%AAS_TEST_MIGRATION_SOURCE%"'
    migrated = target.command(cmd, "migration", {**target.env, "AAS_TEST_MIGRATION_SOURCE": str(source_root)})
    migration = json.loads(migrated.decode("ascii"))
    assert migration["status"] == "MIGRATED" and set(migration["databases"]) == set(DATABASES)
    return migration


def main():
    progress("Starting Windows portable acceptance")
    archive, evidence = (Path(arg).resolve() for arg in sys.argv[1:])
    evidence.mkdir(parents=True, exist_ok=True)
    receipt_path = evidence / "portable-acceptance.json"
    if receipt_path.exists():
        raise ValueError("acceptance requires a fresh evidence directory")
    with archive.open("rb") as media:
        archive_hash = hashlib.file_digest(media, "sha256").hexdigest()
    source = PortableApp(archive, evidence.parent / "测试 空格 便携版", evidence, "source")
    username = "fixture-admin"
    with ExitStack() as stack:
        stack.enter_context(source.restricted_network())
        progress("Browser: starting Playwright and Chromium")
        driver = stack.enter_context(sync_playwright())
        browser = driver.chromium.launch(headless=True)
        stack.callback(browser.close)
        with source.running("first"), browser_session(browser, source) as (ctx, page):
            frame = login(page, source, username, setup=True, screenshot=evidence / "01-first-login.png")
            progress("Browser: saving the P3 draft")
            draft, _ = save_draft(page, frame)
            progress("Browser: running review, evidence and AutoGen design")
            plan = run_review_evidence_design(page, frame, draft)
            telemetry = source.root / "examples/project-telemetry.csv"
            assert telemetry.is_file()
            progress("Browser: training baseline and attaching DEV comparison")
            project = run_and_attach_comparison(page, frame, telemetry, download_to=evidence / "project-example.csv")
            assert project["design"] == plan["design"] and project["evidence"] == plan["evidence"]
            original = snapshot(ctx, page, frame, source, project, evidence, "before")
            frame.locator("#projectDetection").scroll_into_view_if_needed()
            page.screenshot(path=str(evidence / "06-five-stage-project.png"))
            old = legacy_baseline(ctx, page, source, evidence)
            progress("Browser: saving real equipment information and replaying measured hydraulic telemetry")
            run_hydraulic_replay(page, source.url, evidence / "uci-hydraulic")
            verify_bundled_case(ctx, source, evidence)
        with source.running("restart"), browser_session(browser, source) as (ctx, page):
            frame = login(page, source, username)
            reopen_and_verify(ctx, page, frame, source, project, evidence, "restarted", original)
            legacy_reopen(page, source, evidence)
        check_stopped_databases(source.root, old["id"])
        target = PortableApp(archive, evidence.parent / "迁移后 空格 便携版", evidence, "target")
        assert source.root != target.root
        stack.enter_context(target.restricted_network())
        migration = migrate_with_wrapper(source.root, target)
        target.verify_full_package("after-migration")
        assert not (target.root / "configs/.aas_admin.json").exists()
        check_stopped_databases(target.root, old["id"])
        with target.running("migrated"), browser_session(browser, target) as (ctx, page):
            frame = login(page, target, "new-install-admin", setup=True)
            reopen_and_verify(ctx, page, frame, target, project, evidence, "migrated", original)
        check_stopped_databases(target.root, old["id"])
        target.verify_full_package("after-stop")
        assert not (target.root / "datasets/aas_telemetry_v2.sqlite").exists()

    receipt = {
        "status": "PASS", "archive_sha256": archive_hash, "source_commit": source.marker["source_commit"],
        "product_version": source.marker["product_version"], "provider_commits": PROVIDERS,
        "bundled_python": str(source.exe), "migrated_bundled_python": str(target.exe),
        "public_tcp_probe_denied": True, "browser_external_requests": 0, "no_host_python_on_path": True,
        "synthetic_demo": True, "human_acceptance": False, "hardware_or_flight_qualification": False,
        "llm_generation_calls": 0, "llm_tokens": 0, "stage_history": STAGES, "project_id": project["project_id"], "project_revision": project["revision"],
        "detection_project_id": project["detection_report"]["detection_project_id"],
        "project_export_sha256": sha256(original[0]), "full_dev_run_response_sha256": sha256(original[1]),
        "frozen_project_response_sha256": sha256(original[2]), "dev_report_sha256": project["detection_report"]["report_sha256"],
        "restart_verified": True, "migration_verified": True, "databases": list(DATABASES),
        "migration_receipt": migration, "post_migration_full_integrity": True, "sqlite_integrity": "ok", "production_server": True, **old,
    }
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
