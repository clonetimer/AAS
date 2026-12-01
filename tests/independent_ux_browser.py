"""Provider-free browser checks for first-use UX and safe relation invalidation."""
from contextlib import contextmanager

from playwright.sync_api import expect, sync_playwright

from tests.diagnostic_design_http_fixture import design_http_server


@contextmanager
def ux_page(tmp_path, route="/index.html#diagnostic-design"):
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        context = browser.new_context()
        credentials = {"username": "ux-tester", "password": "Local-ux-test-123"}
        for action in ("setup", "login"):
            assert context.request.post(url + "/api/auth/" + action, data=credentials).ok
        page = context.new_page()
        page.goto(url + route)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            yield page, page.frame_locator("#workspace"), url
            assert not errors
        finally:
            browser.close()


def test_selected_case_download_help_matches_case(tmp_path):
    with ux_page(tmp_path) as (_, frame, _):
        frame.locator("#detectionCase").select_option("rig")
        expect(frame.locator("#telemetryExampleDownload")).to_have_attribute(
            "href", "examples/uci-hydraulic/cycle-1788.csv"
        )
        expect(frame.locator("#telemetryExampleKind")).to_contain_text("130 bar")
        expect(frame.locator("#telemetryReplayDownload")).to_have_attribute(
            "href", "examples/uci-hydraulic/cycle-1921.csv"
        )
        expect(frame.locator("#telemetryExampleHelp")).to_contain_text("FS1/FS2")
        frame.locator("#detectionCase").select_option("wheel")
        expect(frame.locator("#telemetryExampleDownload")).to_have_attribute(
            "href", "diagnostic-design-example.csv"
        )
        expect(frame.locator("#telemetryReplayDownload")).to_be_hidden()


def test_mechanism_edit_invalidates_old_relation_with_clear_next_step(tmp_path):
    with ux_page(tmp_path) as (_, frame, _):
        frame.locator("#loadFlywheelCase").click()
        expect(frame.locator("#dd-tab-configure")).to_have_attribute("aria-selected", "true", timeout=15000)
        expect(frame.locator("#mechanismAssistant")).to_have_js_property("open", True, timeout=15000)
        expect(frame.locator("#relationKind")).to_be_visible(timeout=15000)
        frame.locator("#relationKind").select_option("affine_response")
        frame.locator("#relationDriver").select_option("rw_speed")
        frame.locator("#relationResponse").select_option("rw_temp")
        frame.locator("#relationConfirmed").check()
        frame.locator("#mechanism").fill(
            "资料只记录了转速和温度，没有说明两者之间的因果关系。"
        )
        expect(frame.locator("#relationKind")).to_have_value("")
        expect(frame.locator("#relationStaleNotice")).to_be_visible()
        frame.locator("#skipStaleRelation").click()
        expect(frame.locator("#relationStaleNotice")).to_be_hidden()
        expect(frame.locator("#relationConfirmed")).not_to_be_checked()
        expect(frame.locator("#plannerStatus")).to_contain_text("纯数据检测")


def test_homepage_exposes_direct_case_shortcuts(tmp_path):
    with ux_page(tmp_path, route="/") as (page, _, _):
        expect(page.get_by_role("link", name="试用飞轮算法比较 →")).to_have_attribute(
            "href", "/index.html#diagnostic-design"
        )
        expect(page.get_by_role("link", name="试用执行器原因排查 →")).to_have_attribute(
            "href", "/index.html#mechanism-workbench"
        )
