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
    src=tmp_path/"synthetic-baseline.csv";src.write_bytes(relation_csv().replace(b"rw_speed",b"command_u").replace(b"rw_temp",b"response_y"))
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True);ctx=browser.new_context(viewport={"width":1440,"height":1000},accept_downloads=True)
        for op in ("setup","login"):assert ctx.request.post(url+"/api/auth/"+op,data={"username":"fixture-admin","password":"Fixture-password-123"}).ok
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url+"/index.html#mechanism-workbench",wait_until="domcontentloaded")
        f=page.frame_locator("#workspace")
        f.locator("#example").click();f.locator("#labelColumn").fill("label")
        f.locator("#authorized").check();f.locator("#observable").check();f.locator("#analyze").click()
        expect(f.locator("#reviewControls")).to_be_visible(timeout=15000)
        f.locator("#action").select_option("COMPARE");f.locator("#confirm").check();f.locator("#makePlan").click()
        expect(f.locator("#algorithmPanel")).to_be_visible(timeout=15000)
        expect(f.locator("#algorithmCompile")).to_be_disabled()
        f.locator("#algorithmConfirm").check();f.locator("#algorithmCompile").click()
        expect(f.locator("#algorithmStatus")).to_contain_text("autogen 调用 1 次",timeout=30000)
        expect(f.locator("#algorithmRequirements tr")).to_have_count(11)
        expect(f.locator("#algorithmSummary")).to_contain_text("2 个候选")
        with page.expect_download() as d:f.locator("#downloadAlgorithm").click()
        d.value.save_as(str(evidence/"algorithm-design.json"))
        r=json.loads((evidence/"algorithm-design.json").read_text(encoding="utf-8"))
        assert r["provider_calls"]==1 and r["generation_calls"]==0 and not r["training_performed"]
        assert r["manifest"]["competition_candidate_ids"]==["H1","H2"]
        f.locator("#algorithmResult").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"autogen-design.png"))
        f.locator("#openBaseline").click()
        expect(f.locator("#mechanismPrefillPanel")).to_be_visible(timeout=15000)
        expect(f.locator("#applyMechanismPrefill")).to_be_disabled()
        f.locator("#file").set_input_files(str(wrong));f.locator("#inspect").click()
        expect(f.locator("#applyMechanismPrefill")).to_be_enabled(timeout=15000)
        f.locator("#applyMechanismPrefill").click()
        expect(f.locator("#mechanismPrefillStatus")).to_contain_text("未修改表单")
        expect(f.locator("#equipment")).to_have_value("")
        f.locator("#file").set_input_files(str(src));f.locator("#inspect").click()
        expect(f.locator("#applyMechanismPrefill")).to_be_enabled(timeout=15000)
        f.locator("#applyMechanismPrefill").click()
        expect(f.locator("#mechanismPrefillStatus")).to_contain_text("未启动训练")
        expect(f.locator("#equipment")).to_have_value("合成执行器示例（非实测）")
        expect(f.get_by_label("选择 command_u",exact=True)).to_be_checked()
        expect(f.get_by_label("response_y 单位",exact=True)).to_have_value("N")
        expect(f.locator("#relationKind")).to_have_value("")
        expect(f.locator("#observable")).not_to_be_checked()
        f.locator("#observable").check();f.locator("#embargo").fill("2")
        f.locator("#audit").click();expect(f.locator("#auditSummary")).to_contain_text("数据检查通过",timeout=15000)
        f.locator("#normalConfirmed").check();f.locator("#freeze").click()
        expect(f.locator("#designStart")).to_be_enabled(timeout=15000);f.locator("#designStart").click()
        expect(f.locator("#designReport")).to_be_visible(timeout=60000)
        expect(f.locator("#mechanismReceipt")).to_contain_text("纯数据驱动候选")
        expect(f.locator("#designMetrics tr")).to_have_count(4)
        expect(f.locator("#designProvenance")).to_contain_text("最终留出未评分")
        f.locator("#designReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"baseline-report.png"))
        pid=ctx.request.get(url+"/api/v2/diagnostic-design/projects").json()["projects"][0]["id"]
        report=ctx.request.get(url+"/api/v2/diagnostic-design/run?id="+pid).json()["report"]
        assert report["final_scored"] is False and report["source_receipt"]["fit_calls"]==3
        assert not report["source_receipt"].get("relation")
        (evidence/"baseline-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        assert not errors,errors
        browser.close()
