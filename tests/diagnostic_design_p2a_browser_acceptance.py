"""P2 actual browser, download ZIP, historical replay and persistent report."""
from pathlib import Path
import json,os,zipfile
from playwright.sync_api import sync_playwright,expect
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p1 import require_runtime
from tests.test_diagnostic_design_p1b import relation_csv
from tests.test_diagnostic_design_p2a import replay_bytes

def test_p2a_frozen_browser(tmp_path):
    require_runtime()
    evidence=Path(os.environ["AAS_DESIGN_EVIDENCE"])/"p2a";evidence.mkdir(parents=True,exist_ok=True)
    root=tmp_path/"app";root.mkdir()
    src=tmp_path/"telemetry.csv";src.write_bytes(relation_csv())
    new=tmp_path/"replay.csv";new.write_bytes(replay_bytes())
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True);ctx=browser.new_context(viewport={"width":1440,"height":1000},accept_downloads=True)
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        for op in ("setup","login"):
            assert ctx.request.post(url+"/api/auth/"+op,data={"username":"fixture-admin","password":"Fixture-password-123"}).ok
        page.goto(url+"/index.html#diagnostic-design",wait_until="domcontentloaded");f=page.frame_locator("#workspace")
        expect(f.locator("#file")).to_be_visible(timeout=15000)
        f.locator("#file").set_input_files(str(src));f.locator("#inspect").click()
        expect(f.locator("#fileStatus")).to_contain_text("480 行",timeout=15000)
        f.locator("#equipment").fill("飞轮回放夹具")
        f.locator("#goal").fill("检测响应异常并重复使用算法")
        f.locator("#mechanism").fill("正常响应随输入变化；仅合成数据夹具。")
        f.locator("#contextColumn").select_option("mode")
        f.get_by_label("选择 rw_speed",exact=True).check();f.get_by_label("rw_speed 单位",exact=True).fill("rpm")
        f.get_by_label("选择 rw_temp",exact=True).check();f.get_by_label("rw_temp 单位",exact=True).fill("°C")
        f.locator("#relationKind").select_option("affine_response");f.locator("#relationDriver").select_option("rw_speed");f.locator("#relationResponse").select_option("rw_temp");f.locator("#relationConfirmed").check()
        f.locator("#observable").check();f.locator("#embargo").fill("2");f.locator("#audit").click()
        expect(f.locator("#auditSummary")).to_contain_text("数据检查通过",timeout=15000)
        f.locator("#normalConfirmed").check();f.locator("#freeze").click()
        expect(f.locator("#designStart")).to_be_enabled(timeout=15000);f.locator("#designStart").click()
        expect(f.locator("#frozenControls")).to_be_visible(timeout=60000)
        expect(f.locator("#finalCandidate")).to_have_value("pca_residual")
        expect(f.locator("#frozenAvailability")).to_contain_text("4 个候选已保存")
        f.locator("#finalConfirm").check();expect(f.locator("#finalStart")).to_be_enabled()
        f.locator("#frozenPanel").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"01-lock-model.png"))
        f.locator("#finalStart").click();expect(f.locator("#finalReport")).to_be_visible(timeout=60000)
        expect(f.locator("#finalCandidate")).to_be_disabled();expect(f.locator("#finalStart")).to_be_disabled()
        expect(f.locator("#finalSummary")).to_contain_text("70 行")
        f.locator("#finalReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"02-final-report.png"))
        with page.expect_download() as d:f.locator("#exportFrozenModel").click()
        d.value.save_as(str(evidence/"model.zip"))
        with zipfile.ZipFile(evidence/"model.zip") as z:assert z.testzip() is None
        f.locator("#dd-tab-replay").click()
        f.locator("#replayFile").set_input_files(str(new));f.locator("#replayConfirm").check()
        expect(f.locator("#replayStart")).to_be_enabled();f.locator("#replayStart").click()
        expect(f.locator("#replayReport")).to_be_visible(timeout=60000)
        expect(f.locator("#replaySummary")).to_contain_text("未决 1 行")
        expect(f.locator("#replayRows tr")).to_have_count(10)
        expect(f.locator("#replayRows tr").last).to_contain_text("未决")
        f.locator("#replayReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"03-replay-report.png"))
        with page.expect_download() as d:f.locator("#exportReplay").click()
        d.value.save_as(str(evidence/"replay-decisions.csv"))
        pid=ctx.request.get(url+"/api/v2/diagnostic-design/projects").json()["projects"][0]["id"]
        state=ctx.request.get(url+"/api/v2/diagnostic-design/frozen-status?id="+pid).json()
        rep=ctx.request.get(url+"/api/v2/diagnostic-design/replay-result?id="+pid+"&replay_id="+state["replays"][0]["id"]).json()
        (evidence/"fixture-final.json").write_text(json.dumps(state["final"],indent=2,ensure_ascii=False),encoding="utf-8")
        (evidence/"fixture-replay.json").write_text(json.dumps(rep,indent=2,ensure_ascii=False),encoding="utf-8")
        page.reload(wait_until="domcontentloaded");expect(f.locator("#projects")).to_contain_text("飞轮回放夹具",timeout=15000)
        f.locator("#dd-tab-projects").click()
        f.get_by_role("button",name="查看",exact=True).click()
        f.locator("#dd-tab-replay").click()
        expect(f.locator("#finalReport")).to_be_visible(timeout=15000)
        f.get_by_role("button",name="查看回放",exact=True).click();expect(f.locator("#replayRows tr")).to_have_count(10)
        assert not errors,errors
        browser.close()
