"""Browser plumbing uses a labelled synthetic LLM response, actual autogen/DOR."""
from pathlib import Path
import json,os
import pytest
from playwright.sync_api import sync_playwright,expect
from tests.test_diagnostic_mechanism_planner import fake_ollama,metadata
from tests.test_diagnostic_design_p1b import relation_csv
from tests.test_diagnostic_design_p1 import require_runtime
from tests.diagnostic_design_http_fixture import design_http_server


def set_details_open(details, opened):
    """Set a disclosure panel to a known state instead of blindly toggling it."""
    if details.evaluate("(node) => node.open") != opened:
        details.locator(":scope > summary").click()
    assert details.evaluate("(node) => node.open") is opened

@pytest.mark.parametrize('strategy',['legacy','retrieval'])
def test_p1c_planner_browser(tmp_path,monkeypatch,strategy):
    require_runtime()
    evidence=Path(os.environ["AAS_DESIGN_EVIDENCE"])/("p1c-"+strategy);evidence.mkdir(parents=True,exist_ok=True)
    root=tmp_path/"app";root.mkdir();src=tmp_path/"synthetic.csv";src.write_bytes(relation_csv())
    with fake_ollama(monkeypatch,{"choice":"R1"} if strategy=="retrieval" else None) as calls,design_http_server(root) as (url,_),sync_playwright() as p:
        monkeypatch.setenv("AAS_PLANNER_STRATEGY",strategy)
        browser=p.chromium.launch(headless=True);ctx=browser.new_context(viewport={"width":1440,"height":1000})
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        for op in ("setup","login"):
            assert ctx.request.post(url+"/api/auth/"+op,data={"username":"fixture-admin","password":"Fixture-password-123"}).ok
        page.goto(url+"/index.html#diagnostic-design",wait_until="domcontentloaded");f=page.frame_locator("#workspace")
        expect(f.locator("#file")).to_be_visible(timeout=15000)
        expect(f.locator("#file")).to_be_enabled(timeout=15000)
        f.locator("#file").set_input_files(str(src));f.locator("#inspect").click()
        expect(f.locator("#fileStatus")).to_contain_text("480 行",timeout=15000)
        m=metadata()
        assistant=f.locator("#mechanismAssistant")
        expect(assistant).to_be_visible()
        expect(f.locator("#plannerAsk")).to_be_hidden()
        set_details_open(assistant, True)
        expect(f.locator("#laggedSolver")).to_be_hidden()
        expect(f.locator("#plannerAvailability")).to_be_hidden()
        for field in ("equipment","goal","mechanism"):f.locator("#"+field).fill(m[field])
        if strategy=="retrieval":
            set_details_open(f.locator("#documentRetrieval"), True)
            source="设备介绍。\n\nrw_temp 随 rw_speed 近似线性变化。\n\n仅在正常工况适用。"
            f.locator("#documentText").fill(source)
            f.locator("#goal").fill("rw_temp rw_speed")
            f.locator("#documentAuthorized").check()
            f.locator("#documentSearch").click()
            expect(f.locator("#documentStatus")).to_contain_text("本次模型 Token 0")
            expect(f.locator("#documentResults")).to_contain_text("仅在正常工况适用")
            expect(f.locator("#mechanism")).to_have_value(m["mechanism"])
            assert not calls
            f.locator("#goal").fill(m["goal"])
            expect(f.locator("#documentResults")).to_be_empty()
            set_details_open(f.locator("#documentRetrieval"), False)
        f.locator("#contextColumn").select_option("mode")
        f.get_by_label("选择 rw_speed",exact=True).check();f.get_by_label("rw_speed 单位",exact=True).fill("rpm")
        f.get_by_label("选择 rw_temp",exact=True).check();f.get_by_label("rw_temp 单位",exact=True).fill("°C")
        f.locator("#observable").check();f.locator("#embargo").fill("2")
        if strategy=="retrieval":
            set_details_open(f.locator("#assistantSimulationTools"), True)
            set_details_open(f.locator("#activeDiscovery"), True)
            example=Path(__file__).resolve().parents[1]/"web/visualization/active-discovery-synthetic-example.json"
            f.locator("#activeDiscoveryFile").set_input_files(str(example))
            f.locator("#activeDiscoveryAuthorized").check()
            f.locator("#activeDiscoveryRun").click()
            expect(f.locator("#activeDiscoveryStatus")).to_contain_text("离线数值分析完成",timeout=60000)
            expect(f.locator("#activeDiscoveryResults")).to_contain_text("strong")
            expect(f.locator("#activeDiscoveryStatus")).to_contain_text("本次模型 Token 0")
            assert not calls
            set_details_open(f.locator("#activeDiscovery"), False)
            set_details_open(f.locator("#laggedSolver"), True)
            lagged=Path(__file__).resolve().parents[1]/"web/visualization/lagged-solver-synthetic-example.json"
            f.locator("#laggedSolverFile").set_input_files(str(lagged))
            f.locator("#laggedSolverAuthorized").check()
            f.locator("#laggedSolverRun").click()
            expect(f.locator("#laggedSolverStatus")).to_contain_text("求解器与 ISGN 离线计算完成",timeout=60000)
            expect(f.locator("#laggedSolverResults")).to_contain_text("FIRST_ORDER_ARX1_INTEGER_DELAY/1")
            expect(f.locator("#laggedSolverResults")).to_contain_text("delay_2")
            expect(f.locator("#laggedSolverResults")).to_contain_text("不同场景 ID 验证：4 组")
            expect(f.locator("#laggedSolverResults")).to_contain_text("PROVISIONAL_PREDICTIVE_GAIN_SMALL_N")
            expect(f.locator("#laggedSolverStatus")).to_contain_text("本次模型 Token 0")
            assert not calls
            set_details_open(f.locator("#laggedSolver"), False)
            set_details_open(f.locator("#saturationSolver"), True)
            saturation=Path(__file__).resolve().parents[1]/"web/visualization/saturation-solver-synthetic-example.json"
            f.locator("#saturationSolverFile").set_input_files(str(saturation))
            f.locator("#saturationSolverAuthorized").check()
            f.locator("#saturationSolverRun").click()
            expect(f.locator("#saturationSolverStatus")).to_contain_text("饱和求解器与 ISGN 离线计算完成",timeout=60000)
            expect(f.locator("#saturationSolverResults")).to_contain_text("STATIC_TWO_SIDED_SATURATION_CLIP/1")
            expect(f.locator("#saturationSolverResults")).to_contain_text("SUPPORTED_SATURATION_PREDICTIVE_GAIN")
            expect(f.locator("#saturationSolverStatus")).to_contain_text("本次模型 Token 0")
            assert not calls
            set_details_open(f.locator("#saturationSolver"), False)
            set_details_open(f.locator("#modelPortfolio"), True)
            portfolio_file=Path(__file__).resolve().parents[1]/"web/visualization/model-portfolio-synthetic-example.json"
            f.locator("#modelPortfolioFile").set_input_files(str(portfolio_file))
            f.locator("#modelPortfolioAuthorized").check()
            calls_before_portfolio=len(calls)
            f.locator("#modelPortfolioRun").click()
            expect(f.locator("#modelPortfolioStatus")).to_contain_text("联合机理规划完成",timeout=90000)
            expect(f.locator("#modelPortfolioResults")).to_contain_text("lagged_response")
            expect(f.locator("#modelPortfolioResults")).to_contain_text("saturation")
            expect(f.locator("#modelPortfolioResults")).to_contain_text("同一批验证场景")
            expect(f.locator("#modelPortfolioResults")).to_contain_text("Bonferroni 校正")
            expect(f.locator("#modelPortfolioResults")).to_contain_text("目前没有足够证据确认跨机理优胜者")
            expect(f.locator("#modelPortfolioResults")).to_contain_text("not that no globally useful experiment exists")
            expect(f.locator("#modelPortfolioStatus")).to_contain_text("模型 Token 0")
            assert len(calls)==calls_before_portfolio
            set_details_open(f.locator("#modelPortfolio"), False)
            set_details_open(f.locator("#assistantSimulationTools"), False)
        if strategy=="retrieval":
            set_details_open(f.locator("#documentRetrieval"), True)
            f.locator("#documentText").fill("背景资料。\n\n"+m["mechanism"]+"\n\n附录说明。")
            f.locator("#documentAuthorized").check()
            f.locator("#documentPlan").click()
            expect(f.locator("#documentStatus")).to_contain_text("已提取 1 条待审核关系")
            expect(f.locator("#documentResults")).to_contain_text("rw_speed → rw_temp")
            assert not calls
            expect(f.locator("#mechanism")).to_have_value(m["mechanism"])
            f.locator("#mechanism").fill("")
            f.get_by_role("button",name="将此原文填入机理说明（仍需审核）").click()
            expect(f.locator("#mechanism")).to_have_value(m["mechanism"])
            f.locator("#documentText").fill(m["mechanism"]+"\n\n附录：该关系仅在稳态适用。")
            f.locator("#documentPlan").click()
            expect(f.locator("#documentStatus")).to_contain_text("全文含限制")
            expect(f.locator("#documentResults")).to_contain_text("仅在稳态适用")
            expect(f.get_by_role("button",name="将此原文填入机理说明（仍需审核）")).to_have_count(0)
            source="背景资料。\n\n"+m["mechanism"]+"\n\n附录说明。"
            f.locator("#documentText").fill(source)
            f.locator("#documentPlan").click()
            expect(f.locator("#documentStatus")).to_contain_text("已提取 1 条待审核关系")
            f.locator("#mechanism").fill("")
            f.get_by_role("button",name="将此原文填入机理说明（仍需审核）").click()
            set_details_open(f.locator("#documentRetrieval"), False)
            assert not calls
        expect(f.locator("#plannerAsk")).to_be_enabled(timeout=15000)
        f.locator("#plannerAsk").click();expect(f.locator("#plannerResults")).to_be_visible(timeout=15000)
        expect(f.locator("#plannerUsage")).to_contain_text("输入 Token 713")
        if strategy=="retrieval":expect(f.locator("#plannerCandidates")).to_contain_text("来源文档已绑定")
        if strategy=="retrieval":
            panel=f.locator("#plannerTaskPlan")
            expect(panel).to_be_visible()
            set_details_open(panel, True)
            expect(panel).to_contain_text("rw_speed → rw_temp")
            expect(panel).to_contain_text("原文依据")
            expect(panel).to_contain_text("不会自动复测")
            expect(panel).to_contain_text("禁止外推")
            expect(panel).to_contain_text("可信正常训练")
            expect(panel).to_contain_text("DOR-ISGN-ACTIVE-DISCOVERY-ADVISORY/1.0")
            expect(panel.locator("ol > li")).to_have_count(2)
        else:
            expect(f.locator("#plannerTaskPlan")).to_have_count(0)
        f.locator("#plannerPanel").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"01-proposed-relation-fixture.png"))
        if strategy=="retrieval":
            f.locator("#mechanism").fill(m["mechanism"]+"；输入增大后，输出在上下限附近呈现饱和平台")
            set_details_open(f.locator("#documentRetrieval"), True)
            f.locator("#hypothesisExpand").click()
            expect(f.locator("#hypothesisResults")).to_be_visible(timeout=15000)
            expect(f.locator("#hypothesisResults")).to_contain_text("affine_response")
            expect(f.locator("#hypothesisResults")).to_contain_text("saturation")
            expect(f.locator("#hypothesisResults")).to_contain_text("现有关系族可作为起点")
            expect(f.locator("#hypothesisResults")).to_contain_text("已有静态双侧饱和求解器")
            expect(f.locator("#hypothesisResults")).to_contain_text("输入 713 Token")
            expect(f.locator("#hypothesisResults")).to_contain_text("Schema 字节裁剪")
            expect(f.locator("#hypothesisResults")).to_contain_text("下一步诊断任务（本机规划，新增模型 Token 0）")
            assert len(calls)==2
            f.locator("#documentHypothesisExpand").click()
            expect(f.locator("#hypothesisResults")).to_contain_text("本机证据优先抽取",timeout=15000)
            expect(f.locator("#hypothesisResults")).to_contain_text("affine_response")
            expect(f.locator("#hypothesisResults")).to_contain_text("下一步诊断任务（本机规划，新增模型 Token 0）")
            expect(f.locator("#hypothesisResults")).to_contain_text("本次输入 0 Token")
            assert len(calls)==2
            set_details_open(f.locator("#documentRetrieval"), True)
            ambiguous_doc="rw_speed 增大时 rw_temp 近似线性增加。\\n\\nrw_speed 到 rw_temp 的响应存在双侧饱和平台。"
            f.locator("#documentText").fill(ambiguous_doc)
            f.locator("#goal").fill("调查设备异常")
            f.locator("#documentHypothesisExpand").click()
            expect(f.locator("#hypothesisResults")).to_contain_text("saturation")
            f.get_by_role("button",name="按检测目标筛选候选（本机 0 Token）").click()
            expect(f.locator("#hypothesisResults")).to_contain_text("证据不足，需要澄清",timeout=15000)
            expect(f.locator("#hypothesisResults")).to_contain_text("筛选模型调用 0 次；输入 0 Token；输出 0 Token")
            expect(f.locator("#hypothesisResults")).to_contain_text("请明确检测哪个响应参量或哪种机理")
            assert len(calls)==2
            f.get_by_role("button",name="实验：模型筛选（最多 1 次调用）").click()
            expect(f.locator("#hypothesisResults")).to_contain_text("模型仅从已有候选编号中完成筛选",timeout=15000)
            expect(f.locator("#hypothesisResults")).to_contain_text("选中候选：H2")
            expect(f.locator("#hypothesisResults")).to_contain_text("输出 9 Token")
            assert len(calls)==3
            f.locator("#documentText").fill("rw_speed 到 rw_temp 的响应存在动态滞后。\n\nrw_speed 到 rw_temp 的响应存在双侧饱和平台。")
            f.locator("#goal").fill("调查 rw_temp 异常")
            f.locator("#documentHypothesisExpand").click()
            expect(f.locator("#hypothesisResults")).to_contain_text("lagged_response")
            f.get_by_role("button",name="规划竞争机理辨识（本机，不执行）").click()
            expect(f.locator("#hypothesisResults")).to_contain_text("保留竞争机理：H1、H2",timeout=15000)
            expect(f.locator("#hypothesisResults")).to_contain_text("数值辨识需人工审核")
            expect(f.locator("#hypothesisResults")).to_contain_text("本次模型调用 0 次，新增 Token 0；未执行实验。")
            assert len(calls)==3
            # Keep the disclosure open: the following planner comparison
            # replaces the document text again before the final close.
            f.locator("#goal").fill(m["goal"])
            f.locator("#documentText").fill(source)
            f.locator("#mechanism").fill(m["mechanism"])
        f.locator("#plannerAsk").click()
        expect(f.locator("#plannerUsage")).to_contain_text("本次模型生成1次" if strategy=="retrieval" else "本次新生成0次")
        assert len(calls)==(4 if strategy=="retrieval" else 1)
        f.get_by_role("button",name="采用此建议（仍需确认）").click()
        expect(f.locator("#relationKind")).to_have_value("affine_response")
        expect(f.locator("#relationDriver")).to_have_value("rw_speed")
        expect(f.locator("#relationResponse")).to_have_value("rw_temp")
        expect(f.locator("#relationConfirmed")).not_to_be_checked()
        expect(f.locator("#relationConfirmed")).to_be_focused()
        f.locator("#relationConfirmed").check()
        # A change to a factual input invalidates the previous approved proof.
        f.locator("#goal").fill("另一个检测目标");expect(f.locator("#relationConfirmed")).not_to_be_checked()
        expect(f.locator("#plannerTaskPlan")).to_have_count(0)
        f.locator("#goal").fill(m["goal"])
        if strategy=="retrieval":
            set_details_open(f.locator("#documentRetrieval"), True)
            f.locator("#documentText").fill(source)
            f.locator("#documentPlan").click()
            expect(f.locator("#documentStatus")).to_contain_text("已提取 1 条待审核关系")
            f.locator("#mechanism").fill("")
            f.get_by_role("button",name="将此原文填入机理说明（仍需审核）").click()
            set_details_open(f.locator("#documentRetrieval"), False)
        f.locator("#plannerAsk").click();expect(f.locator("#plannerUsage")).to_contain_text("本次新生成0次")
        f.get_by_role("button",name="采用此建议（仍需确认）").click()
        f.locator("#relationConfirmed").check()
        f.locator("#relationFields").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"02-operator-confirmation.png"))
        f.locator("#audit").click();expect(f.locator("#auditSummary")).to_contain_text("数据检查通过",timeout=15000)
        f.locator("#normalConfirmed").check();f.locator("#freeze").click()
        expect(f.locator("#freezeStatus")).to_contain_text("已冻结",timeout=15000)
        expect(f.locator("#savedDetail")).to_contain_text("机理来源：ollama / test-local:fixture")
        expect(f.locator("#designStart")).to_be_enabled(timeout=15000);f.locator("#designStart").click()
        expect(f.locator("#designReport")).to_be_visible(timeout=60000)
        expect(f.locator("#mechanismReceipt")).to_contain_text("训练拟合 R²")
        f.locator("#designReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"03-actual-design-from-fixture-plan.png"))
        pid=ctx.request.get(url+"/api/v2/diagnostic-design/projects").json()["projects"][0]["id"]
        project=ctx.request.get(url+"/api/v2/diagnostic-design/project?id="+pid).json()
        report=ctx.request.get(url+"/api/v2/diagnostic-design/run?id="+pid).json()["report"]
        assert report["planner_provenance"]==project["plan"]["config"]["planner_provenance"]
        # Replacing the source changes its SHA-bound provenance, so the
        # planner must not reuse the prior document-context cache entry.
        assert report["mechanism_compiled"] and report["final_payload_sent"] is False and len(calls)==(4 if strategy=="retrieval" else 1)
        assert report["planner_provenance"]["strategy"]==("AAS-RETRIEVAL-PLANNER/1" if strategy=="retrieval" else "legacy")
        if strategy=="retrieval":
            import hashlib
            provenance=project["plan"]["config"]["planner_provenance"]["document_provenance"]
            assert provenance["document_sha256"]==hashlib.sha256(source.encode("utf-8")).hexdigest()
            assert provenance["evidence_spans"] and provenance["semantic_truth_verified"] is False
        (evidence/"integration-report.json").write_text(json.dumps({"llm_transport":"SYNTHETIC_FIXTURE","project":project,"report":report,"generation_requests":len(calls)},indent=2,ensure_ascii=False),encoding="utf-8")
        assert not errors,errors
        browser.close()


def test_clarify_mechanism_in_place_without_a_model(tmp_path, monkeypatch):
    """A clarification should preserve the source and require an explicit second check."""
    monkeypatch.setenv("AAS_PLANNER_PROVIDER", "disabled")
    monkeypatch.setenv("AAS_PLANNER_STRATEGY", "adaptive")
    with design_http_server(tmp_path) as (url, _), sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        credentials = {"username": "assistant-tester", "password": "Fixture-password-123"}
        for action in ("setup", "login"):
            assert page.request.post(url + "/api/auth/" + action, data=credentials).ok
        page.goto(url + "/index.html#diagnostic-design")
        f = page.frame_locator("#workspace")
        f.locator("#file").set_input_files({
            "name": "flywheel.csv", "mimeType": "text/csv", "buffer": relation_csv(),
        })
        f.locator("#inspect").click()
        source = "合成飞轮有两个测点，分别记录转速和温度。"
        m = metadata()
        for name in ("equipment", "goal"):
            f.locator("#" + name).fill(m[name])
        f.locator("#mechanism").fill(source)
        for channel in m["observations"]:
            name = channel["name"]
            f.get_by_label("选择 " + name, exact=True).check()
            f.get_by_label(name + " 单位", exact=True).fill(channel["unit"])
        f.locator("#observable").check()
        set_details_open(f.locator("#mechanismAssistant"), True)
        f.locator("#plannerAsk").click()
        expect(f.locator("#plannerAnswer")).to_be_visible()
        expect(f.locator("#plannerQuestions")).to_contain_text("同一采样时刻")
        expect(f.locator("#plannerUsage")).to_be_hidden()
        expect(f.locator("#plannerQuestions blockquote").first).to_be_hidden()
        f.locator("#plannerQuestions summary").first.click()
        expect(f.locator("#plannerQuestions blockquote").first).to_contain_text(source)
        f.locator("#plannerAnswer").fill(m["mechanism"])
        f.get_by_role("button", name="补入机理说明").click()
        expect(f.locator("#mechanism")).to_have_value(source + "\n" + m["mechanism"])
        expect(f.locator("#plannerResults")).to_be_hidden()
        expect(f.locator("#plannerAsk")).to_be_focused()
        f.locator("#plannerAsk").click()
        expect(f.get_by_role("button", name="采用此建议（仍需确认）")).to_be_visible()
        expect(f.locator("#plannerUsage")).to_contain_text("输入 Token 0")
        expect(f.locator("#relationConfirmed")).not_to_be_checked()
        browser.close()
