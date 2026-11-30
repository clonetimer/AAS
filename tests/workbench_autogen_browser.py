"""Real browser + source-bound autogen design + existing baseline worker."""
import json,os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p1b import relation_csv
from tests.test_diagnostic_design_p1 import require_runtime

def test_workbench_autogen_baseline_browser(tmp_path,monkeypatch):
    require_runtime()
    monkeypatch.setenv("AAS_PLANNER_PROVIDER","disabled")
    root=tmp_path/"app";root.mkdir()
    evidence=Path(os.environ["AAS_DESIGN_EVIDENCE"])/"mechanism-autogen";evidence.mkdir(parents=True,exist_ok=True)
    wrong=tmp_path/"unmatched.csv";wrong.write_bytes(relation_csv())
    src=tmp_path/"project-telemetry.csv"
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True);ctx=browser.new_context(viewport={"width":1440,"height":1000},accept_downloads=True)
        for op in ("setup","login"):assert ctx.request.post(url+"/api/auth/"+op,data={"username":"fixture-admin","password":"Fixture-password-123"}).ok
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url+"/index.html#mechanism-workbench",wait_until="domcontentloaded")
        f=page.frame_locator("#workspace")
        f.locator("#example").click();expect(f.locator("#labelColumn")).to_have_value("label")
        f.locator("#authorized").check();f.locator("#observable").check();f.locator("#analyze").click()
        expect(f.locator("#reviewControls")).to_be_visible(timeout=15000)
        f.locator("#action").select_option("COMPARE");f.locator("#confirm").check();f.locator("#makePlan").click()
        f.get_by_role("tab", name="特征与数据").click()
        expect(f.locator("#algorithmPanel")).to_be_visible(timeout=15000)
        expect(f.locator("#algorithmCompile")).to_be_disabled()
        f.locator("#algorithmConfirm").check();f.locator("#algorithmCompile").click()
        expect(f.locator("#algorithmStatus")).to_contain_text("已生成检测所需",timeout=30000)
        expect(f.locator("#algorithmRequirements tr")).to_have_count(11)
        expect(f.locator("#algorithmSummary")).to_contain_text("2 个候选")
        with page.expect_download() as d:f.locator("#downloadAlgorithm").click()
        d.value.save_as(str(evidence/"algorithm-design.json"))
        r=json.loads((evidence/"algorithm-design.json").read_text(encoding="utf-8"))
        assert r["provider_calls"]==1 and r["generation_calls"]==0 and not r["training_performed"]
        assert r["manifest"]["competition_candidate_ids"]==["H1","H2"]
        f.locator("#algorithmResult").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"autogen-design.png"))
        # The project has never been saved manually. The handoff must persist the
        # reviewed design and contain only a server-resolved project reference.
        with page.expect_response(lambda res: res.url.endswith("/mechanism-workbench/project-save")) as saved:
            f.locator("#openBaseline").click()
        record=saved.value.json()
        assert saved.value.ok and record["revision"]==1 and record["stage"]=="DESIGN_READY"
        source_url=url+"/index.html#diagnostic-design?source="+record["project_id"]+"&revision=1"
        expect(page).to_have_url(source_url)
        expect(f.locator("#returnToMechanismProject")).to_be_visible()
        page.reload()
        expect(f.locator("#mechanismPrefillPanel")).to_be_visible(timeout=15000)
        expect(f.locator("#applyMechanismPrefill")).to_be_disabled()
        example_loader=f.locator("#loadProjectTelemetry")
        expect(example_loader).to_be_enabled()
        f.locator("#file").set_input_files(str(wrong));f.locator("#inspect").click()
        expect(f.locator("#applyMechanismPrefill")).to_be_enabled(timeout=15000)
        f.locator("#applyMechanismPrefill").click()
        expect(f.locator("#mechanismPrefillStatus")).to_contain_text("未修改表单")
        expect(example_loader).to_be_disabled()
        assert f.locator("#file").evaluate("el => el.files[0].name") == wrong.name
        expect(f.locator("#equipment")).to_have_value("")
        def keep_detection_draft(dialog):
            assert "当前检测方案尚未保存" in dialog.message
            dialog.dismiss()
        page.once("dialog",keep_detection_draft)
        f.locator("#returnToMechanismProject").click()
        expect(page).to_have_url(source_url)
        expect(f.locator("#applyMechanismPrefill")).to_be_enabled()
        with page.expect_download() as sample:
            f.locator("#telemetryExampleDownload").click()
        assert sample.value.suggested_filename=="project-telemetry.csv"
        sample.value.save_as(str(src))
        assert src.read_bytes().splitlines()[0]==b"time_s,command_u,response_y,mode,label"
        # The user explicitly clears the unmatched file before loading the built-in one.
        f.locator("#file").set_input_files([])
        expect(example_loader).to_be_enabled()
        with page.expect_response(lambda res: res.url.endswith("/diagnostic-design/examples/project-telemetry.csv")) as loaded:
            example_loader.click()
        assert loaded.value.ok and loaded.value.body() == src.read_bytes()
        expect(f.locator("#fileStatus")).to_contain_text("480 行")
        assert f.locator("#file").evaluate("el => el.files[0].name") == src.name
        expect(f.locator("#equipment")).to_have_value("")
        expect(f.locator("#applyMechanismPrefill")).to_be_enabled(timeout=15000)
        f.locator("#applyMechanismPrefill").click()
        expect(f.locator("#mechanismPrefillStatus")).to_contain_text("未启动训练")
        expect(f.locator("#equipment")).to_have_value("合成执行器示例（非实测）")
        expect(f.get_by_label("选择 command_u",exact=True)).to_be_checked()
        expect(f.get_by_label("response_y 单位",exact=True)).to_have_value("N")
        expect(f.locator("#labelColumn")).to_have_value("label")
        expect(f.locator("#relationKind")).to_have_value("")
        expect(f.locator("#observable")).not_to_be_checked()
        f.locator("#observable").check();f.locator("#embargo").fill("2")
        f.locator("#audit").click();expect(f.locator("#auditSummary")).to_contain_text("数据检查通过",timeout=15000)
        f.locator("#normalConfirmed").check();f.locator("#freeze").click()
        expect(f.locator("#designStart")).to_be_enabled(timeout=15000);f.locator("#designStart").click()
        expect(f.locator("#designReport")).to_be_visible(timeout=60000)
        expect(f.locator("#mechanismReceipt")).to_contain_text("纯数据驱动候选")
        expect(f.locator("#designMetrics tr")).to_have_count(4)
        assert "无标签" not in f.locator("#designMetrics tr").first.inner_text()
        expect(f.locator("#designProvenance")).to_contain_text("最终留出未评分")
        f.locator("#designReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"baseline-report.png"))
        pid=ctx.request.get(url+"/api/v2/diagnostic-design/projects").json()["projects"][0]["id"]
        report=ctx.request.get(url+"/api/v2/diagnostic-design/run?id="+pid).json()["report"]
        assert report["final_scored"] is False and report["source_receipt"]["fit_calls"]==3
        assert not report["source_receipt"].get("relation")
        (evidence/"baseline-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        # A bookmark must work in a new tab without session data. After report
        # attachment the old link must identify the stale revision explicitly.
        fresh=ctx.new_page()
        fresh.goto(source_url)
        fresh_frame=fresh.frame_locator("#workspace")
        expect(fresh_frame.locator("#mechanismPrefillSummary")).to_contain_text("版本 1")
        expect(fresh_frame.locator("#returnToMechanismProject")).to_be_visible()
        fresh_frame.locator("#discardMechanismPrefill").click()
        expect(fresh).to_have_url(url+"/index.html#diagnostic-design")
        fresh.reload()
        expect(fresh_frame.locator("#file")).to_be_enabled()
        expect(fresh_frame.locator("#mechanismPrefillPanel")).to_be_hidden()
        expect(fresh_frame.locator("#loadProjectTelemetry")).to_be_hidden()
        # The server commits the attachment even if its response is lost. Re-read
        # the committed report before advancing the bookmark to the new revision.
        def lose_attachment_response(route):
            assert route.fetch().ok
            route.abort("failed")
        page.route("**/mechanism-workbench/project-detection",lose_attachment_response)
        f.locator("#attachProjectDetection").click()
        expect(f.locator("#projectDetectionStatus")).to_contain_text("已保存到")
        expect(page).to_have_url(source_url.replace("revision=1","revision=2"))
        page.reload()
        expect(f.locator("#savedSourceReport")).to_be_visible()
        fresh.goto(source_url)
        expect(fresh_frame.locator("#mechanismPrefillStatus")).to_contain_text("已更新")
        expect(fresh_frame.locator("#applyMechanismPrefill")).to_be_disabled()
        expect(fresh_frame.locator("#loadProjectTelemetry")).to_be_hidden()
        fresh_frame.locator("#returnToMechanismProject").click()
        expect(fresh_frame.locator("#projectDetection")).to_be_visible()
        assert not errors,errors
        browser.close()
