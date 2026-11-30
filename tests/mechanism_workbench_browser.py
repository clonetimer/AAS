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
        expect(f.locator("#inputStatus")).to_contain_text("模型调用 0 次")
        expect(f.locator("#candidateList")).to_contain_text("动态滞后")
        expect(f.locator("#candidateList")).to_contain_text("静态饱和")
        f.locator("#action").select_option("COMPARE")
        expect(f.locator("#makePlan")).to_be_disabled()
        f.locator("#confirm").check();f.locator("#makePlan").click()
        expect(f.locator("#planPanel")).to_be_visible()
        expect(f.locator("#requirements")).to_contain_text("完整时间序列")
        expect(f.locator("#requirements")).to_contain_text("覆盖上下饱和平台")
        expect(f.locator("#handoff")).to_contain_text("联合离线数值求解器合同")
        with page.expect_download() as d:f.locator("#downloadJson").click()
        d.value.save_as(str(evidence/"mechanism-review.json"))
        result=json.loads((evidence/"mechanism-review.json").read_text(encoding="utf-8"))
        assert result["binding"]["candidate_ids"]==["H1","H2"] and result["generation_calls"]==0
        assert not result["execution_authorized"] and result["competition_handoff"]
        with page.expect_download() as d:f.locator("#downloadText").click()
        d.value.save_as(str(evidence/"mechanism-review.md"))
        assert "未执行实验" in (evidence/"mechanism-review.md").read_text(encoding="utf-8")
        page.screenshot(path=str(evidence/"review.png"),full_page=True)
        f.locator("#goal").fill("新目标")
        expect(f.locator("#planPanel")).to_be_hidden()
        expect(f.locator("#reviewPanel")).to_be_hidden()
        assert not errors
        browser.close()
