"""Browser pilot: no CSV, no model, actual authenticated server and exports."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from tests.diagnostic_design_http_fixture import design_http_server

def test_mechanism_workbench_product_path(tmp_path,monkeypatch):
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","disabled")
    root=tmp_path/"app";root.mkdir()
    evidence=Path(os.environ["AAS_DESIGN_EVIDENCE"])/"mechanism-product";evidence.mkdir(parents=True,exist_ok=True)
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        ctx=browser.new_context(viewport={"width":1440,"height":1000},accept_downloads=True)
        for op in ("setup","login"):
            assert ctx.request.post(url+"/api/auth/"+op,data={"username":"fixture-admin","password":"Fixture-password-123"}).ok
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url+"/index.html#mechanism-workbench",wait_until="domcontentloaded")
        f=page.frame_locator("#workspace")
        expect(f.locator("#example")).to_be_visible(timeout=15000)
        f.locator("#example").click()
        expect(f.locator("#authorized")).not_to_be_checked()
        f.locator("#authorized").check();f.locator("#observable").check()
        f.locator("#analyze").click()
        expect(f.locator("#inputStatus")).to_contain_text("已提取候选机理")
        expect(f.locator("#candidateList")).to_contain_text("动态滞后")
        expect(f.locator("#candidateList")).to_contain_text("静态饱和")
        f.locator("#action").select_option("COMPARE")
        expect(f.locator("#makePlan")).to_be_disabled()
        f.locator("#confirm").check();f.locator("#makePlan").click()
        expect(f.locator("#planPanel")).to_be_visible()
        expect(f.locator("#requirements")).to_contain_text("完整时间序列")
        expect(f.locator("#requirements")).to_contain_text("覆盖上下饱和平台")
        expect(f.locator("#handoff")).to_contain_text("可以规划下一项观测")
        with page.expect_download() as d:f.locator("#downloadJson").click()
        d.value.save_as(str(evidence/"mechanism-review.json"))
        result=json.loads((evidence/"mechanism-review.json").read_text(encoding="utf-8"))
        assert result["binding"]["candidate_ids"]==["H1","H2"] and result["generation_calls"]==0
        assert not result["execution_authorized"] and result["competition_handoff"]
        with page.expect_download() as d:f.locator("#downloadText").click()
        d.value.save_as(str(evidence/"mechanism-review.md"))
        assert "未执行实验" in (evidence/"mechanism-review.md").read_text(encoding="utf-8")
        page.screenshot(path=str(evidence/"review.png"),full_page=True)
        f.locator("#goEvidence").click()
        expect(f.locator("#evidencePanel")).to_be_visible()
        with page.expect_download() as sample_download:f.locator("#downloadReplayExample").click()
        sample_path=evidence/"synthetic-replay-not-measured.csv"
        sample_download.value.save_as(str(sample_path))
        assert sample_path.read_text(encoding="utf-8").startswith("role,scenario_id,experiment_id,")
        with page.expect_download() as template_download:f.locator("#replayTemplate").click()
        template_download.value.save_as(str(evidence/"replay-template.csv"))
        f.locator("#replayFile").set_input_files(str(sample_path))
        expect(f.locator("#replaySource")).to_contain_text("用户声明的离线仿真")
        f.locator("#replayAuthorized").check()
        f.locator("#replayPreview").click()
        expect(f.locator("#replaySummary")).to_contain_text("训练 8 组",timeout=15000)
        expect(f.locator("#replayRun")).to_be_disabled()
        f.locator("#replayDemo").click()
        expect(f.locator("#replayReview")).to_be_hidden()
        expect(f.locator("#replaySource")).to_contain_text("非实测")
        expect(f.locator("#replayPreview")).to_be_disabled()
        f.locator("#replayAuthorized").check();f.locator("#replayPreview").click()
        expect(f.locator("#replaySummary")).to_contain_text("训练 8 组",timeout=15000)
        expect(f.locator("#replayRun")).to_be_disabled()
        f.locator("#replayConfirm").check()
        expect(f.locator("#replayRun")).to_be_enabled()
        f.locator("#replayBudget").fill("1")
        expect(f.locator("#replayReview")).to_be_hidden()
        expect(f.locator("#replayRun")).to_be_disabled()
        f.locator("#replayPreview").click()
        expect(f.locator("#replaySummary")).to_contain_text("预算 1")
        f.locator("#replayConfirm").check();f.locator("#replayRun").click()
        expect(f.locator("#replayStatus")).to_contain_text("已计算下一项观测建议",timeout=90000)
        expect(f.locator("#evidenceSummary")).to_contain_text("类别辨识优先建议")
        expect(f.locator("#evidenceSummary")).to_contain_text("合成示例结果（非实测）")
        expect(f.locator("#evidenceSummary")).to_contain_text("尚不能确定跨机理优胜者")
        expect(f.locator("#evidenceSummary")).to_contain_text("候选机理空间尚不完整")
        expect(f.locator("#evidenceSummary")).to_contain_text("未验证排名稳健性")
        expect(f.locator("#evidenceRows tr")).to_have_count(4)
        with page.expect_download() as d:f.locator("#downloadEvidence").click()
        d.value.save_as(str(evidence/"mechanism-evidence-plan.json"))
        numeric=json.loads((evidence/"mechanism-evidence-plan.json").read_text(encoding="utf-8"))
        assert numeric["provider_calls"]==1 and numeric["input_tokens"]==0 and not numeric["execution_authorized"]
        assert numeric["preview"]["data_mode"]=="SYNTHETIC_DEMO"
        assert numeric["numerical_result"]["family_analysis"]["prior_family_entropy_bits"]>0
        f.locator("#evidenceResult").scroll_into_view_if_needed()
        page.screenshot(path=str(evidence/"evidence-result.png"),full_page=True)
        f.get_by_role("tab", name="设备资料").click()
        f.locator("#goal").fill("新目标")
        expect(f.locator("#planPanel")).to_be_hidden()
        expect(f.locator("#reviewPanel")).to_be_hidden()
        assert not errors
        browser.close()


def test_measurement_inventory_can_save_draft_and_continue_independently(tmp_path):
    """Sensor metadata does not justify inventing a directed physical relation."""
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        ctx = browser.new_context()
        credentials = {"username": "review-local", "password": "Fixture-password-123"}
        for op in ("setup", "login"):
            assert ctx.request.post(url+"/api/auth/"+op, data=credentials).ok
        page = ctx.new_page()
        page.goto(url+"/index.html#mechanism-workbench")
        frame = page.frame_locator("#workspace")
        document = "FS1和FS2是体积流量传感器，单位L/min，采样率10Hz。"
        frame.locator("#equipment").fill("地面液压试验台")
        frame.locator("#goal").fill("核查两个流量测点的变化")
        frame.locator("#documentText").fill(document)
        for i, signal in enumerate(("FS1", "FS2")):
            frame.get_by_label("参量名称", exact=True).nth(i).fill(signal)
            frame.get_by_label("工程单位", exact=True).nth(i).fill("L/min")
        frame.locator("#timeColumn").fill("time_s")
        expect(frame.locator("#labelColumn")).to_have_value("")
        frame.locator("#authorized").check()
        frame.locator("#observable").check()
        frame.locator("#analyze").click()
        expect(frame.locator("#clarifyActions")).to_be_visible()
        expect(frame.locator("#candidateList")).to_contain_text("哪个量是输入")
        assert "DIRECTION_OR_MAPPING_AMBIGUOUS" not in frame.locator("#reviewPanel").inner_text()
        frame.locator("#editMechanismSource").click()
        expect(frame.locator("#documentText")).to_be_focused()
        frame.get_by_role("tab", name="核对原因").click()
        with page.expect_response(lambda r:r.url.endswith("/project-save")) as saved:
            frame.locator("#saveDraftAndDetect").click()
        record = saved.value.json()
        assert record["stage"] == "DRAFT" and record["draft_input"]["document"] == document
        assert record["draft_input"]["metadata"]["label_column"] == ""
        expect(frame.locator("#file")).to_be_enabled()
        expect(frame.locator("#mechanismPrefillPanel")).to_be_hidden()
        expect(frame.locator("#telemetryExampleDownload")).to_have_attribute("href", "diagnostic-design-example.csv")
        browser.close()


def test_bundled_case_runs_and_keeps_edits_local_to_the_draft(tmp_path):
    from tests.workbench_project_browser import open_workbench

    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        errors = []
        ctx, page, frame = open_workbench(browser, url, errors, first=True)
        page.set_viewport_size({"width": 390, "height": 844})
        expect(frame.get_by_role("tab", name="核对原因")).to_be_disabled()
        with page.expect_response(lambda r: r.url.endswith("/mechanism-workbench/analyze")) as analyzed:
            frame.get_by_role("button", name="运行执行器案例").click()
        assert analyzed.value.ok
        result = analyzed.value.json()
        assert len(result["groups"][0]["candidates"]) == 2
        expect(frame.get_by_role("tab", name="核对原因")).to_be_focused()
        expect(frame.get_by_role("tabpanel")).to_have_count(1)
        expect(frame.locator("#candidateList")).to_contain_text("command_u")
        expect(frame.locator("#confirm")).not_to_be_checked()
        page.keyboard.press("Home")
        expect(frame.locator("#equipment")).to_have_value("合成执行器示例（非实测）")
        frame.locator("#goal").fill("我自己的测试目标")
        expect(frame.locator("#authorized")).not_to_be_checked()
        expect(frame.get_by_role("tab", name="核对原因")).to_be_disabled()
        page.once("dialog", lambda dialog: dialog.dismiss())
        frame.get_by_role("button", name="运行执行器案例").click()
        expect(frame.locator("#goal")).to_have_value("我自己的测试目标")
        assert ctx.request.get(url + "/api/v2/diagnostic-design/mechanism-workbench/projects").json()["projects"] == []
        assert not errors, errors
        browser.close()
