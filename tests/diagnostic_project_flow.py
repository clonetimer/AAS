"""Browser actions shared by source and extracted Windows media acceptance."""
from playwright.sync_api import expect

API = "/api/v2/diagnostic-design/mechanism-workbench/"


def click_save(page, frame):
    with page.expect_response(lambda response: response.url.endswith(API + "project-save")) as saved:
        frame.locator("#saveProject").click()
    assert saved.value.ok, saved.value.text()
    return saved.value.json()


def project_tools(frame):
    if not frame.locator("#projectTools").evaluate("element => element.open"):
        frame.locator("#projectHeading").click()


def reopen(frame, project_id):
    project_tools(frame)
    frame.locator("#projectList").select_option(project_id)
    frame.locator("#openProject").click()


def save_draft(page, frame):
    frame.locator("#example").click()
    expect(frame.locator("#labelColumn")).to_have_value("label")
    frame.locator("#authorized").check()
    document = frame.locator("#documentText").input_value()
    draft = click_save(page, frame)
    assert draft["stage"] == "DRAFT" and draft["review"] is None
    return draft, document


def run_review_evidence_design(page, frame, draft):
    frame.locator("#observable").check()
    frame.locator("#analyze").click()
    frame.locator("#action").select_option("COMPARE")
    frame.locator("#confirm").check()
    frame.locator("#makePlan").click()
    expect(frame.locator("#planPanel")).to_be_visible()
    reviewed = click_save(page, frame)
    assert reviewed["stage"] == "REVIEWED" and reviewed["evidence"] is None
    frame.get_by_role("tab", name="观测建议").click()
    frame.locator("#replayDemo").click()
    frame.locator("#replayAuthorized").check()
    frame.locator("#replayPreview").click()
    frame.locator("#replayConfirm").check()
    frame.locator("#replayRun").click()
    expect(frame.locator("#replayStatus")).to_contain_text("已计算下一项观测建议", timeout=90000)
    evidence = click_save(page, frame)
    assert evidence["stage"] == "EVIDENCE_READY" and evidence["design"] is None
    frame.get_by_role("tab", name="特征与数据").click()
    frame.locator("#algorithmConfirm").check()
    frame.locator("#algorithmCompile").click()
    expect(frame.locator("#algorithmStatus")).to_contain_text("已生成检测所需", timeout=30000)
    plan = click_save(page, frame)
    assert plan["project_id"] == draft["project_id"] and plan["revision"] > draft["revision"]
    assert plan["review"]["binding"]["candidate_ids"] == ["H1", "H2"]
    assert plan["design"]["manifest"]["unique_requirement_count"] == 11
    assert plan["evidence"]["preview"]["data_mode"] == "SYNTHETIC_DEMO"
    assert plan["stage"] == "DESIGN_READY"
    return plan


def run_and_attach_comparison(page, frame, telemetry, download_to=None):
    frame.locator("#openBaseline").click()
    if download_to is not None:
        expect(frame.locator("#mechanismPrefillSummary")).to_contain_text("command_u")
        page.reload()
        expect(frame.locator("#mechanismPrefillSummary")).to_contain_text("response_y")
        with page.expect_download() as downloaded:
            frame.locator("#telemetryExampleDownload").click()
        downloaded.value.save_as(str(download_to))
        assert download_to.read_bytes() == telemetry.read_bytes()
        telemetry = download_to
    frame.locator("#file").set_input_files(str(telemetry))
    frame.locator("#inspect").click()
    frame.locator("#applyMechanismPrefill").click()
    expect(frame.get_by_label("选择 command_u", exact=True)).to_be_checked()
    frame.locator("#observable").check()
    frame.locator("#embargo").fill("2")
    frame.locator("#audit").click()
    expect(frame.locator("#auditSummary")).to_contain_text("数据检查通过")
    frame.locator("#normalConfirmed").check()
    frame.locator("#freeze").click()
    frame.locator("#designStart").click()
    expect(frame.locator("#designReport")).to_be_visible(timeout=60000)
    with page.expect_response(lambda response: response.url.endswith(API + "project-detection")) as attached:
        frame.locator("#attachProjectDetection").click()
    assert attached.value.ok, attached.value.text()
    expect(frame.locator("#projectDetectionStatus")).to_contain_text("已保存到")
    frame.locator("#returnToReportProject").click()
    expect(frame.locator("#projectDetection")).to_be_visible()
    return attached.value.json()
