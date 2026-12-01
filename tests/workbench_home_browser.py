"""Home task selection, project deep links and the compact navigation drawer."""
from playwright.sync_api import expect, sync_playwright

from tests.diagnostic_design_http_fixture import design_http_server


def test_home_routes_login_and_compact_navigation(tmp_path):
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844})
        page = context.new_page()
        page.goto(url + "/")
        first = page.locator('.task-entry[data-module="diagnostic-design"]')
        second = page.locator('.task-entry[data-module="mechanism-workbench"]')
        expect(first).to_contain_text('遥测异常检测与回放')
        expect(second).to_contain_text('机理分析与观测规划')
        for key, label in (("diagnostic-design", "遥测异常检测与回放"), ("mechanism-workbench", "机理分析与观测规划")):
            expect(page.locator(f'.module-card[data-module="{key}"] strong')).to_have_text(label)
        for task in (first, second):
            expect(task).to_be_in_viewport()
        second.click()
        expect(page.locator("#loginUser")).to_be_focused()
        page.reload()
        page.locator("#loginUser").fill("entry-test")
        page.locator("#loginPassword").fill("Local-fixture-123")
        page.locator("#loginSubmit").click()
        expect(page).to_have_url(url + "/index.html#mechanism-workbench")
        frame = page.frame_locator("#workspace")
        expect(page.locator("#crumbCurrent")).to_have_text("机理分析与观测规划")
        expect(frame.get_by_role("heading", level=1, name="机理分析与观测规划", exact=True)).to_be_visible()
        assert page.frame(url=url + "/mechanism-workbench.html").title() == "机理分析与观测规划 · AAS"
        expect(frame.locator("#projectHeading")).to_be_visible()
        expect(page.locator("#wbDbStatus")).to_be_hidden()

        menu = page.locator("#collapseBtn")
        expect(page.locator("#workbenchSidebar")).to_be_hidden()
        menu.click()
        expect(page.locator("#closeNav")).to_be_focused()
        page.keyboard.press("Escape")
        expect(menu).to_be_focused()
        expect(page.locator("#workbenchSidebar")).to_be_hidden()
        menu.click()
        expect(page.locator("#nav").get_by_role("link", name="机理分析与观测规划", exact=True)).to_be_visible()
        page.locator("#nav").get_by_role("link", name="遥测异常检测与回放", exact=True).click()
        expect(page.locator("#crumbCurrent")).to_have_text("遥测异常检测与回放")
        expect(frame.get_by_role("heading", level=1, name="遥测异常检测与回放", exact=True)).to_be_visible()
        assert page.frame(url=url + "/diagnostic-design.html").title() == "遥测异常检测与回放 · AAS"
        expect(frame.locator("#uploadTitle")).to_be_visible()
        expect(page.locator("#workbenchSidebar")).to_be_hidden()
        expect(page.locator("#wbDbStatus")).to_be_hidden()

        page.locator("#wbLogout").click()
        expect(page.locator("#authForm")).to_be_visible()
        page.locator('.task-entry[data-module="diagnostic-design"]').click()
        page.locator("#loginUser").fill("entry-test")
        page.locator("#loginPassword").fill("Local-fixture-123")
        page.locator("#loginSubmit").click()
        expect(page).to_have_url(url + "/index.html#diagnostic-design")
        expect(frame.locator("#uploadTitle")).to_be_visible()
        context.close()
        browser.close()


def test_only_local_project_routes_are_restored(tmp_path):
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page()
        project = "b" * 32
        route = "diagnostic-design?source=" + project + "&revision=2"
        page.goto(url + "/index.html#" + route)
        expect(page.locator("#authForm")).to_be_visible()
        expect(page.locator('#accessDesc')).to_contain_text('遥测异常检测与回放')
        page.locator("#loginUser").fill("route-test")
        page.locator("#loginPassword").fill("Local-fixture-123")
        page.locator("#loginSubmit").click()
        expect(page).to_have_url(url + "/index.html#" + route)
        expect(page.locator("#workspace")).to_have_attribute("src", route.replace("diagnostic-design?", "diagnostic-design.html?"))
        expect(page.locator("#openNew")).to_have_attribute("href", "diagnostic-design.html?source=" + project + "&revision=2")

        page.goto(url + "/?start=https://unexpected.invalid")
        expect(page.locator("#signedPanel")).to_be_visible()
        assert page.url.startswith(url + "/?")
        for invalid in ("//unexpected.invalid", "mechanism-workbench?project=a",
                        "diagnostic-design?source=" + project + "&revision=0"):
            assert page.evaluate("value => window.AASWorkbenchRoutes.parse(value)", invalid) is None
        browser.close()


def test_back_can_keep_then_leave_an_unsaved_project_detection(tmp_path, monkeypatch):
    from tests.diagnostic_project_flow import run_review_evidence_design, save_draft
    from tests.test_diagnostic_design_p1 import require_runtime

    require_runtime()
    monkeypatch.setenv("AAS_PLANNER_PROVIDER", "disabled")
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page()
        account = {"username": "history-test", "password": "Local-history-fixture-123"}
        assert page.request.post(url + "/api/auth/setup", data=account).ok
        assert page.request.post(url + "/api/auth/login", data=account).ok
        page.goto(url + "/index.html#mechanism-workbench")
        frame = page.frame_locator("#workspace")
        draft, _ = save_draft(page, frame)
        plan = run_review_evidence_design(page, frame, draft)
        project_id = plan["project_id"]
        mechanism = "mechanism-workbench?project=" + project_id
        detection = "diagnostic-design?source=" + project_id + "&revision=" + str(plan["revision"])

        frame.locator("#openBaseline").click()
        expect(frame.locator("#mechanismPrefillSummary")).to_contain_text("response_y")
        frame.locator("#file").set_input_files({"name": "unsaved.csv", "mimeType": "text/csv",
                                               "buffer": b"time,command_u,response_y\n0,1,2\n"})
        for keep, route, active in ((True, detection, "遥测异常检测与回放"), (False, mechanism, "机理分析与观测规划")):
            def decide(dialog):
                assert dialog.type == "confirm" and "尚未保存" in dialog.message
                dialog.dismiss() if keep else dialog.accept()

            page.once("dialog", decide)
            with page.expect_event("dialog"):
                page.evaluate("history.back()")
            expect(page).to_have_url(url + "/index.html#" + route)
            expect(page.locator('#nav [aria-current="page"]')).to_have_text(active)
            key, query = route.split("?")
            if keep:
                assert frame.locator("#file").evaluate("input => input.files[0].name") == "unsaved.csv"
            else:
                expect(frame.locator("#equipment")).to_have_value(draft["equipment"])
            assert page.frame(url=url + "/" + key + ".html?" + query) is not None
        browser.close()
