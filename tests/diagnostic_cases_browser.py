"""Runnable examples use the actual authenticated upload, audit and worker flows."""
from contextlib import contextmanager

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p1 import require_runtime


@contextmanager
def case_page(tmp_path):
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        context = browser.new_context()
        credentials = {"username": "case-tester", "password": "Local-case-test-123"}
        for action in ("setup", "login"):
            assert context.request.post(url + "/api/auth/" + action, data=credentials).ok
        page = context.new_page()
        page.goto(url + "/index.html#diagnostic-design")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            yield page, page.frame_locator("#workspace"), url
            assert not errors
        finally:
            browser.close()


def test_sample_run_and_protect_operator_inputs(tmp_path):
    require_runtime()
    with case_page(tmp_path) as (page, frame, url):
        start = frame.locator("#runFlywheelCase")
        expect(start).to_be_visible()
        page.route("**/diagnostic-design-example.csv", lambda route: route.abort())
        start.click()
        expect(frame.locator("#caseStatus")).to_have_class("dd-error")
        expect(start).to_be_enabled()
        page.unroute("**/diagnostic-design-example.csv")
        start.click()
        expect(frame.locator("#designReport")).to_be_visible(timeout=90000)
        expect(frame.locator("#dd-tab-compare")).to_have_attribute("aria-selected", "true")
        expect(frame.locator("#designMetrics tr")).to_have_count(4)
        api = url + "/api/v2/diagnostic-design/"
        saved = page.request.get(api + "projects").json()["projects"]
        assert len(saved) == 1 and "合成" in saved[0]["equipment"]
        report = page.request.get(api + "run?id=" + saved[0]["id"]).json()["report"]
        assert report["source_receipt"]["fit_calls"] == 3
        assert report["recommendation"]["candidate"] == "pca_residual"
        assert not report["final_scored"]
        frame.get_by_role("tab", name="检测设置").click()
        expect(frame.locator("#equipment")).to_have_value("案例 · 飞轮温度异常（合成）")
        frame.locator("#goal").fill("保留我的目标")
        frame.get_by_role("tab", name="导入遥测").click()
        expect(start).to_be_disabled()
        expect(frame.locator("#caseNewWorkspace")).to_be_visible()
        frame.get_by_role("tab", name="检测设置").click()
        expect(frame.locator("#goal")).to_have_value("保留我的目标")


def test_measured_case_replays_second_cycle(tmp_path):
    require_runtime()
    with case_page(tmp_path) as (_, frame, _):
        frame.locator("#detectionCase").select_option("rig")
        frame.locator("#runFlywheelCase").click()
        expect(frame.locator("#designReport")).to_be_visible(timeout=90000)
        expect(frame.locator("#designRecommendation")).to_contain_text("暂不推荐")
        frame.locator("#finalCandidate").select_option("max_zscore")
        frame.locator("#finalConfirm").check()
        frame.locator("#finalStart").click()
        expect(frame.locator("#loadRigReplay")).to_be_visible(timeout=90000)
        frame.locator("#loadRigReplay").click()
        expect(frame.locator("#caseReplayStatus")).to_contain_text("115 bar")
        expect(frame.locator("#replayConfirm")).not_to_be_checked()
        frame.locator("#replayConfirm").check()
        frame.locator("#replayStart").click()
        expect(frame.locator("#replayReport")).to_be_visible(timeout=90000)
        expect(frame.locator("#replaySummary")).to_contain_text("600 行")
        expect(frame.locator("#replayFirstAlarm")).to_contain_text("首个报警：7.5 秒")
        frame.locator('[data-replay-filter="alarm"]').click()
        expect(frame.locator("#replayRows tr")).to_have_count(43)
        expect(frame.locator("#replayRows tr").first).to_contain_text("7.5")
        frame.locator("#jumpFirstAlarm").click()


def test_load_case_settings_without_running(tmp_path, monkeypatch):
    monkeypatch.setenv("AAS_PLANNER_PROVIDER", "disabled")
    with case_page(tmp_path) as (page, frame, url):
        frame.get_by_role("button", name="用案例试用机理助手").click()
        expect(frame.locator("#equipment")).to_have_value("案例 · 飞轮温度异常（合成）")
        expect(frame.locator("#observable")).not_to_be_checked()
        expect(frame.locator("#dd-tab-configure")).to_have_attribute("aria-selected", "true")
        expect(frame.locator("#mechanism")).to_have_value("本项目所有正常工况，同一时刻 rw_temp 随 rw_speed 近似线性变化。")
        expect(frame.locator("#mechanismAssistant")).to_have_js_property("open", True)
        expect(frame.locator("#observable")).to_be_focused()
        expect(frame.locator("#plannerResults")).to_be_hidden()
        frame.locator("#observable").check()
        frame.locator("#plannerAsk").click()
        expect(frame.locator("#plannerCandidates")).to_contain_text("rw_temp", timeout=15000)
        expect(frame.locator("#relationConfirmed")).not_to_be_checked()
        assert not page.request.get(url + "/api/v2/diagnostic-design/projects").json()["projects"]


@pytest.mark.parametrize(("op", "tab"), [("freeze", "review"), ("start", "compare"), ("runtime", "projects")])
def test_recoverable_case_failure_stays_actionable(tmp_path, op, tab):
    require_runtime()
    with case_page(tmp_path) as (page, frame, _):
        failing = "**/api/v2/diagnostic-design/" + op
        page.route(failing, lambda route: route.fulfill(status=503, json={"error": "运行组件暂时不可用"}))
        frame.locator("#runFlywheelCase").click()
        expect(frame.locator("#caseStatus")).to_contain_text("运行组件暂时不可用", timeout=15000)
        expect(frame.locator("#caseRecover")).to_be_visible()
        frame.get_by_role("tab", name="导入遥测").click()
        expect(frame.locator("#caseStatus")).to_be_visible()
        page.unroute(failing)
        frame.locator("#caseRecover").click()
        expect(frame.locator("#dd-tab-" + tab)).to_have_attribute("aria-selected", "true")
        if op == "freeze":
            frame.locator("#freeze").click()
        if op == "runtime":
            frame.locator("#projects").get_by_role("button", name="查看", exact=True).click()
        frame.locator("#designStart").click()
        expect(frame.locator("#designReport")).to_be_visible(timeout=90000)
        expect(frame.locator("#caseFeedback")).to_be_hidden()


def test_selected_case_download_help_matches_case(tmp_path):
    with case_page(tmp_path) as (_, frame, _):
        frame.locator("#detectionCase").select_option("rig")
        expect(frame.locator("#telemetryExampleDownload")).to_have_attribute("href", "examples/uci-hydraulic/cycle-1788.csv")
        expect(frame.locator("#telemetryExampleKind")).to_contain_text("130 bar")
        expect(frame.locator("#telemetryReplayDownload")).to_have_attribute("href", "examples/uci-hydraulic/cycle-1921.csv")
        expect(frame.locator("#telemetryExampleHelp")).to_contain_text("FS1/FS2")
        frame.locator("#detectionCase").select_option("wheel")
        expect(frame.locator("#telemetryExampleDownload")).to_have_attribute("href", "diagnostic-design-example.csv")
        expect(frame.locator("#telemetryReplayDownload")).to_be_hidden()


def test_mechanism_edit_invalidates_old_relation_with_clear_next_step(tmp_path, monkeypatch):
    monkeypatch.setenv("AAS_PLANNER_PROVIDER", "disabled")
    with case_page(tmp_path) as (_, frame, _):
        frame.locator("#loadFlywheelCase").click()
        frame.locator("#relationKind").select_option("affine_response")
        frame.locator("#relationDriver").select_option("rw_speed")
        frame.locator("#relationResponse").select_option("rw_temp")
        frame.locator("#relationConfirmed").check()
        frame.locator("#mechanism").fill("资料只记录了转速和温度，没有说明两者之间的因果关系。")
        expect(frame.locator("#relationKind")).to_have_value("")
        expect(frame.locator("#relationStaleNotice")).to_be_visible()
        frame.locator("#skipStaleRelation").click()
        expect(frame.locator("#relationStaleNotice")).to_be_hidden()
        expect(frame.locator("#relationConfirmed")).not_to_be_checked()
        expect(frame.locator("#plannerStatus")).to_contain_text("纯数据检测")


def test_homepage_exposes_direct_case_shortcuts(tmp_path):
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser=driver.chromium.launch()
        context=browser.new_context()
        credentials={"username":"home-case-tester","password":"Local-case-test-123"}
        for action in ("setup","login"):
            assert context.request.post(url+"/api/auth/"+action,data=credentials).ok
        page=context.new_page();page.goto(url+"/")
        expect(page.get_by_role("link",name="试用飞轮算法比较 →")).to_have_attribute("href","/index.html#diagnostic-design")
        expect(page.get_by_role("link",name="试用执行器原因排查 →")).to_have_attribute("href","/index.html#mechanism-workbench")
        browser.close()
