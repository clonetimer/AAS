"""Open a catalog adapter in the real runner without starting a training job."""
import sqlite3

from playwright.sync_api import expect, sync_playwright

from detectors.registry import get_available_algorithms, get_detector_config_schema
from scripts.rebuild_telemetry_v2 import create_v2
from scripts.server.telemetry_v2_import import import_csv
from tests.diagnostic_design_http_fixture import design_http_server


def test_runner_handoff_and_unavailable_link_preserve_other_preferences(tmp_path):
    db = tmp_path / "datasets" / "aas_telemetry_v2.sqlite"
    db.parent.mkdir()
    with sqlite3.connect(db) as conn:
        create_v2(conn)
    import_csv(db, dict(namespace="bench", model="motor", subsystem="drive", device="shaft",
                        variable="speed", unit="rpm", role="train", time_domain="numeric_unspecified",
                        time_reference="bench_clock", time_unit="s", filename="speed.csv",
                        csv="timestamp,value,label\n0,10,0\n1,12,0\n"), commit=True)
    with design_http_server(tmp_path) as (url, app), sync_playwright() as driver:
        app.get_available_algorithms = get_available_algorithms
        app.get_detector_config_schema = get_detector_config_schema
        app.get_models = lambda **_: []
        app.home_dashboard_snapshot = lambda: {}
        browser = driver.chromium.launch()
        page = browser.new_page()
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        credentials = {"username": "catalog-audit", "password": "Local-catalog-test-123"}
        assert page.request.post(url + "/api/auth/setup", data=credentials).ok
        assert page.request.post(url + "/api/auth/login", data=credentials).ok
        page.goto(url + "/")
        page.evaluate("""() => localStorage.setItem('aas.runner.safe-draft.v1', JSON.stringify({
          version: 1, fields: {trainAlgorithm: 'torch_like_ewma', trainDataSource: 'user_csv'}}))""")
        route = "runner?algorithm=torch_like_cusum"
        assert page.evaluate("raw => window.AASWorkbenchRoutes.parse(raw)?.hash", route) == route
        for invalid in ("runner?algorithm=../x", "runner?algorithm=" + "a" * 65,
                        "runner?algorithm=x&algorithm=y", "runner?algorithm=x&source=y"):
            assert page.evaluate("raw => window.AASWorkbenchRoutes.parse(raw)", invalid) is None
        page.goto(url + "/index.html#" + route)
        runner = page.frame_locator("#workspace")
        expect(runner.locator("#trainAlgorithm")).to_have_value("torch_like_cusum")
        expect(runner.locator("#trainAlgorithmParams")).to_contain_text("容许漂移系数")
        expect(runner.locator("#trainDataSource")).to_have_value("user_csv")

        # Opening the runner normally must restore both the selection and its form.
        expect(runner.locator("#trainAlgorithm")).to_have_attribute("data-draft-bound", "1")
        runner.locator("#trainAlgorithm").select_option("torch_like_ewma")
        page.goto(url + "/runner.html")
        expect(page.locator("#trainAlgorithm")).to_have_value("torch_like_ewma")
        expect(page.locator("#trainAlgorithmParams")).to_contain_text("平滑系数")

        # Simulate a link saved before its adapter was uninstalled.
        page.goto(url + "/runner.html?algorithm=unregistered_adapter")
        expect(page.locator("#trainAlgorithm")).to_have_value("torch_like_ewma")
        expect(page.locator("#trainAlgorithmParams")).to_contain_text("平滑系数")
        expect(page.locator("#trainWorkspaceState")).to_contain_text("不可用")
        # A registered adapter can lose a dependency after the catalog link was created.
        entries = get_available_algorithms()
        next(entry for entry in entries if entry["name"] == "torch_like_usad")["dependencies"] = {
            "installed": False, "missing": ["torch"]}
        app.get_available_algorithms = lambda: entries
        page.goto(url + "/runner.html?algorithm=torch_like_usad")
        expect(page.locator("#trainAlgorithm option[value=torch_like_usad]")).to_have_js_property("disabled", True)
        expect(page.locator("#trainAlgorithm")).to_have_value("torch_like_ewma")
        expect(page.locator("#trainWorkspaceState")).to_contain_text("不可用")
        # A catalog query error on a connected database must remain visible.
        page.route("**/api/v2/run-dataset/catalog", lambda route: route.fulfill(
            status=500, json={"error": "目录查询失败"}))
        page.goto(url + "/runner.html")
        expect(page.locator("#v2Connection")).to_contain_text("目录查询失败")
        expect(page.locator("#runTrain")).to_be_disabled()
        assert not any("/api/v2/training/start" in request for request in requests)
        browser.close()


def test_new_install_can_reach_adapter_and_csv_workspace(tmp_path):
    with design_http_server(tmp_path) as (url, app), sync_playwright() as driver:
        app.get_available_algorithms = get_available_algorithms
        app.get_detector_config_schema = get_detector_config_schema
        app.get_models = lambda **_: []
        app.home_dashboard_snapshot = lambda: {}
        browser = driver.chromium.launch()
        page = browser.new_page()
        credentials = {"username": "catalog-audit", "password": "Local-catalog-test-123"}
        assert page.request.post(url + "/api/auth/setup", data=credentials).ok
        assert page.request.post(url + "/api/auth/login", data=credentials).ok
        page.goto(url + "/runner.html?algorithm=torch_like_cusum")
        expect(page.locator("#trainAlgorithm")).to_have_value("torch_like_cusum")
        expect(page.locator("#trainAlgorithmParams")).to_contain_text("容许漂移系数")
        expect(page.locator("#v2Connection")).to_contain_text("CSV")
        expect(page.locator("#trainDataSource")).to_have_value("user_csv")
        expect(page.locator("#runTrain")).to_be_enabled()
        assert not (tmp_path / "datasets" / "aas_telemetry_v2.sqlite").exists()
        browser.close()
