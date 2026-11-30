"""Save and resume one offline diagnostic investigation across both AAS workspaces."""
from contextlib import contextmanager
import json
import multiprocessing
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p1 import require_runtime
from tests.test_diagnostic_design_p1b import relation_csv

API = "/api/v2/diagnostic-design/mechanism-workbench/"
CREDENTIALS = {"username": "fixture-admin", "password": "Fixture-password-123"}


def serve_in_child(root, pipe):
    with pipe, design_http_server(root) as (url, _):
        pipe.send(url)
        pipe.recv()


@contextmanager
def restarted_server(root):
    # Separate OS processes ensure no in-memory receipt or login cache survives.
    spawn = multiprocessing.get_context("spawn")
    client, server = spawn.Pipe()
    process = spawn.Process(target=serve_in_child, args=(root, server))
    process.start()
    server.close()
    try:
        assert client.poll(30), "diagnostic server did not start"
        yield client.recv()
    finally:
        if process.is_alive():
            try:
                client.send("stop")
            except (BrokenPipeError, EOFError, OSError):
                pass
        client.close()
        process.join(timeout=10)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
    assert process.exitcode == 0


def open_workbench(browser, url, errors, first=False):
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
    if first:
        assert context.request.post(url + "/api/auth/setup", data=CREDENTIALS).ok
    assert context.request.post(url + "/api/auth/login", data=CREDENTIALS).ok
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url + "/index.html#mechanism-workbench", wait_until="domcontentloaded")
    frame = page.frame_locator("#workspace")
    expect(frame.locator("#projectList")).to_be_visible(timeout=15000)
    return context, page, frame


def click_save(page, frame):
    with page.expect_response(lambda response: response.url.endswith(API + "project-save")) as saved:
        frame.locator("#saveProject").click()
    assert saved.value.ok, saved.value.text()
    return saved.value.json()


def reopen(frame, project_id):
    frame.locator("#projectList").select_option(project_id)
    frame.locator("#openProject").click()


def test_diagnostic_project_resume_and_export(tmp_path, monkeypatch):
    require_runtime()
    monkeypatch.setenv("AAS_PLANNER_PROVIDER", "disabled")
    app_root = tmp_path / "app"
    app_root.mkdir()
    artifacts = Path(os.environ["AAS_DESIGN_EVIDENCE"]) / "diagnostic-project"
    artifacts.mkdir(parents=True, exist_ok=True)
    telemetry = tmp_path / "synthetic-baseline.csv"
    telemetry.write_bytes(relation_csv().replace(b"rw_speed", b"command_u").replace(b"rw_temp", b"response_y"))
    errors = []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True)
        with restarted_server(app_root) as url:
            context, page, frame = open_workbench(browser, url, errors, first=True)
            frame.locator("#example").click()
            frame.locator("#labelColumn").fill("label")
            frame.locator("#authorized").check()
            document = frame.locator("#documentText").input_value()
            draft = click_save(page, frame)
            assert draft["stage"] == "DRAFT" and draft["review"] is None
            project_id = draft["project_id"]
            context.close()

        # New server and browser session. The draft must come from the application workspace.
        with restarted_server(app_root) as url:
            context, page, frame = open_workbench(browser, url, errors)
            reopen(frame, project_id)
            expect(frame.locator("#documentText")).to_have_value(document)
            frame.locator("#observable").check()
            frame.locator("#analyze").click()
            frame.locator("#action").select_option("COMPARE")
            frame.locator("#confirm").check()
            frame.locator("#makePlan").click()
            expect(frame.locator("#planPanel")).to_be_visible()
            reviewed = click_save(page, frame)
            assert reviewed["stage"] == "REVIEWED" and reviewed["evidence"] is None
            frame.locator("#replayDemo").click()
            frame.locator("#replayAuthorized").check()
            frame.locator("#replayPreview").click()
            frame.locator("#replayConfirm").check()
            frame.locator("#replayRun").click()
            expect(frame.locator("#replayStatus")).to_contain_text("DOR 调用 1 次", timeout=90000)
            evidence = click_save(page, frame)
            assert evidence["stage"] == "EVIDENCE_READY" and evidence["design"] is None
            frame.locator("#algorithmConfirm").check()
            frame.locator("#algorithmCompile").click()
            expect(frame.locator("#algorithmStatus")).to_contain_text("autogen 调用 1 次", timeout=30000)
            plan = click_save(page, frame)
            assert plan["project_id"] == project_id and plan["revision"] > draft["revision"]
            assert plan["review"]["binding"]["candidate_ids"] == ["H1", "H2"]
            assert plan["design"]["manifest"]["unique_requirement_count"] == 11
            assert plan["evidence"]["preview"]["data_mode"] == "SYNTHETIC_DEMO"

            frame.locator("#openBaseline").click()
            frame.locator("#file").set_input_files(str(telemetry))
            frame.locator("#inspect").click()
            frame.locator("#applyMechanismPrefill").click()
            expect(frame.get_by_label("选择 command_u", exact=True)).to_be_checked()
            frame.locator("#observable").check()
            frame.locator("#embargo").fill("2")
            frame.locator("#audit").click()
            expect(frame.locator("#auditSummary")).to_contain_text("数据检查通过")
            frame.locator("#normalConfirmed").check()
            frame.locator("#freeze").click()
            frame.locator("#designStart").click()
            expect(frame.locator("#designReport")).to_be_visible(timeout=60000)
            with page.expect_response(lambda response: response.url.endswith(API + "project-detection")) as attached:
                frame.locator("#attachProjectDetection").click()
            assert attached.value.ok, attached.value.text()
            expect(frame.locator("#projectDetectionStatus")).to_contain_text("已保存到")
            frame.locator("#returnToReportProject").click()
            expect(frame.locator("#projectDetection")).to_be_visible()
            context.close()

        # Offline reports are still available after restart, with no provider calls on open/export.
        with restarted_server(app_root) as url:
            context, page, frame = open_workbench(browser, url, errors)
            stage_posts = []
            page.on("request", lambda req: stage_posts.append(req.url) if req.method == "POST" and API in req.url else None)
            reopen(frame, project_id)
            expect(frame.locator("#projectDetection")).to_be_visible(timeout=15000)
            expect(frame.locator("#planPanel")).to_be_visible()
            expect(frame.locator("#algorithmRequirements tr")).to_have_count(11)
            expect(frame.locator("#evidenceRows tr")).to_have_count(4)
            expect(frame.locator("#documentText")).to_have_value(document)
            with page.expect_download() as download:
                frame.locator("#exportProject").click()
            export = artifacts / "synthetic-diagnostic-project.json"
            download.value.save_as(str(export))
            original_export = context.request.get(url + API + "project-export?id=" + project_id)
            assert original_export.ok and export.read_bytes() == original_export.body()
            project = json.loads(export.read_text(encoding="utf-8"))
            assert project["project_id"] == project_id and project["stage"] == "DETECTION_REPORTED"
            assert project["review"] == plan["review"]
            assert project["evidence"] == plan["evidence"]
            assert project["design"] == plan["design"] and project["design"]["training_performed"] is False
            assert project["history"][-1]["revision"] == project["revision"]
            assert [event["stage"] for event in project["history"]] == [
                "DRAFT", "REVIEWED", "EVIDENCE_READY", "DESIGN_READY", "DETECTION_REPORTED",
            ]
            result = project["detection_report"]
            assert len(result["candidate_comparison"]) == 3
            assert result["status"] == "DEV_COMPARISON_COMPLETE"
            assert result["mechanism_compiled"] is False and result["final_scored"] is False
            assert result["design_binding_sha256"] == plan["design"]["binding_sha256"]
            assert "validation_index" not in result and "validation_results" not in result
            assert not stage_posts, stage_posts
            frame.locator("#projectHistory summary").click()
            expect(frame.locator("#projectVersions li")).to_have_count(5)
            frame.locator("#projectHistory").scroll_into_view_if_needed()
            page.screenshot(path=str(artifacts / "restored-project.png"))
            assert not errors, errors
            context.close()
        browser.close()


def test_stale_window_cannot_overwrite_project(tmp_path):
    errors = []
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True)
        editor, page, frame = open_workbench(browser, url, errors, first=True)
        frame.locator("#equipment").fill("并行保存示例")
        frame.locator("#goal").fill("初始研究目标")
        # The server finishes the first save, but the browser loses its reply.
        committed = []
        def lose_first_reply(route):
            response = route.fetch()
            assert response.ok
            committed.append(response.json())
            route.abort("failed")
        page.route("**/mechanism-workbench/project-save", lose_first_reply)
        frame.locator("#saveProject").click()
        expect(frame.locator("#projectStatus")).to_contain_text("保存失败")
        page.unroute("**/mechanism-workbench/project-save", lose_first_reply)
        original = click_save(page, frame)
        assert committed == [original] and original["revision"] == 1
        assert len(editor.request.get(url + API + "projects").json()["projects"]) == 1
        second, stale_page, stale_frame = open_workbench(browser, url, errors)
        reopen(stale_frame, original["project_id"])
        expect(stale_frame.locator("#goal")).to_have_value("初始研究目标")
        frame.locator("#goal").fill("第一个窗口已保存的目标")
        latest = click_save(page, frame)
        stale_frame.locator("#goal").fill("旧窗口的编辑")
        with stale_page.expect_response(lambda r: r.url.endswith(API + "project-save")) as conflict:
            stale_frame.locator("#saveProject").click()
        assert conflict.value.status == 409
        expect(stale_frame.locator("#projectStatus")).to_contain_text("已有更新")
        expect(stale_frame.locator("#goal")).to_have_value("旧窗口的编辑")
        with stale_page.expect_download() as download:
            stale_frame.locator("#exportProject").click()
        saved_file = tmp_path / "after-conflict.json"
        download.value.save_as(str(saved_file))
        assert json.loads(saved_file.read_text(encoding="utf-8")) == latest
        stale_page.once("dialog", lambda dialog: dialog.accept())
        reopen(stale_frame, original["project_id"])
        expect(stale_frame.locator("#goal")).to_have_value("第一个窗口已保存的目标")
        assert not errors, errors
        second.close()
        editor.close()
        browser.close()
