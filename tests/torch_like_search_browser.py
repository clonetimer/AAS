"""Browse the bundled upstream catalog and open the actual AAS training form."""
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from detectors.registry import get_available_algorithms, get_detector_config_schema
from scripts.server.model_registry_service import ModelRegistryService
from tests.diagnostic_design_http_fixture import design_http_server


def test_offline_catalog_to_training_on_a_new_install(tmp_path):
    with design_http_server(tmp_path) as (url, app), sync_playwright() as playwright:
        app.get_available_algorithms = get_available_algorithms
        app.get_detector_config_schema = get_detector_config_schema
        app.get_models = ModelRegistryService(tmp_path).get_models
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        account = {"username": "catalog-user", "password": "Catalog-fixture-123"}
        assert page.request.post(url + "/api/auth/setup", data=account).ok
        assert page.request.post(url + "/api/auth/login", data=account).ok
        native = {item["name"]: item for item in get_available_algorithms()}
        requests = []
        page.on("request", lambda request: requests.append((request.method, request.url)))
        page.goto(url + "/index.html#plugins")
        frame = page.frame_locator("#workspace")
        search = frame.locator("#torchLikeSearch")
        results = frame.locator("#torchLikeResults")
        expect(search).to_be_visible()
        search.fill("漂移")
        expect(results).to_contain_text("EWMA")
        search.fill("GDN")
        expect(results).to_contain_text("GDN")
        expect(results).to_contain_text("未接入")
        expect(results.locator('a[href*="#runner"]')).to_have_count(0)
        expect(results.locator('a[href^="https://github.com/clonetimer/torch_like/blob/"]')).to_have_count(1)
        search.fill("USAD")
        if not native["torch_like_usad"]["dependencies_status"]["installed"]:
            expect(results).to_contain_text("torch")
            expect(results.locator('a[href*="#runner"]')).to_have_count(0)
        search.fill("no-such-detector-897")
        expect(frame.locator("#torchLikeCount")).to_contain_text("0")
        expect(results.locator("a")).to_have_count(0)
        search.fill("cusum")
        ready = results.locator('a[href$="#runner?algorithm=torch_like_cusum"]')
        expect(ready).to_be_visible()
        assert frame.locator("body").evaluate("el => el.scrollWidth <= window.innerWidth")
        ready.click()
        expect(page).to_have_url(url + "/index.html#runner?algorithm=torch_like_cusum")
        expect(frame.locator("#trainAlgorithm")).to_have_value("torch_like_cusum")
        expect(frame.locator("#trainAlgorithmParams")).to_contain_text("累积报警限")
        assert not [target for method, target in requests if method == "POST"]
        assert all(urlsplit(target).netloc == urlsplit(url).netloc for _, target in requests)
        browser.close()


def test_catalog_stays_searchable_without_registry_and_reports_missing_catalog(tmp_path):
    with design_http_server(tmp_path) as (url, _), sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        account = {"username": "catalog-reader", "password": "Catalog-fixture-123"}
        assert page.request.post(url + "/api/auth/setup", data=account).ok
        assert page.request.post(url + "/api/auth/login", data=account).ok
        page.route("**/api/plugins", lambda route: route.fulfill(status=503, body=""))
        page.goto(url + "/plugins.html")
        search = page.locator("#torchLikeSearch")
        results = page.locator("#torchLikeResults")
        search.fill("CUSUM")
        expect(page.locator("#pluginGrid")).to_contain_text("加载失败")
        expect(results).to_contain_text("本机状态未知")
        expect(results.locator('a[href*="#runner"]')).to_have_count(0)
        search.fill("GDN")
        expect(results).to_contain_text("未接入")
        page.route("**/torch-like-detection-catalog.json", lambda route: route.fulfill(status=404, body=""))
        page.reload()
        expect(page.locator("#torchLikeCount")).to_have_text("目录未加载")
        expect(results).to_contain_text("读取本地算法目录失败")
        browser.close()
