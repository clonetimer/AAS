"""Follow the independent telemetry path when a real rig description gives no direction."""
import csv
import json
from collections import Counter

from playwright.sync_api import expect


def run_hydraulic_replay(page, url, evidence):
    evidence.mkdir()
    equipment = "UCI 447 液压试验台"
    goal = "检查 FS1 和 FS2 两个流量测点相对正常参照的偏离。"
    description = ("主工作回路和次级冷却过滤回路通过油箱连接。试验台以60秒为一个周期重复运行，"
                   "记录压力、流量和温度。FS1和FS2是体积流量测点，均为10 Hz，单位L/min。")
    page.goto(url + "/index.html#mechanism-workbench")
    frame = page.frame_locator("#workspace")
    frame.locator("#equipment").fill(equipment)
    frame.locator("#goal").fill(goal)
    frame.locator("#documentText").fill(description)
    frame.locator("#timeColumn").fill("time_s")
    for index, name in enumerate(("FS1", "FS2")):
        frame.get_by_label("参量名称", exact=True).nth(index).fill(name)
        frame.get_by_label("工程单位", exact=True).nth(index).fill("L/min")
    frame.locator("#authorized").check()
    frame.locator("#observable").check()
    with page.expect_response(lambda r: r.url.endswith("/mechanism-workbench/analyze")) as response:
        frame.locator("#analyze").click()
    analysis = response.value.json()
    assert analysis["status"] == "NEEDS_CLARIFICATION" and not analysis["groups"]
    fallback = frame.locator("#saveDraftAndDetect")
    expect(fallback).to_be_visible()
    fallback.scroll_into_view_if_needed()
    page.screenshot(path=str(evidence / "equipment-information.png"))
    with page.expect_response(lambda r: r.url.endswith("/mechanism-workbench/project-save")) as saved:
        fallback.click()
    draft = saved.value.json()
    assert draft["stage"] == "DRAFT" and draft["review"] is None
    expect(frame.locator("#file")).to_be_enabled()
    expect(frame.locator("#mechanismPrefillPanel")).to_be_hidden()
    frame.locator("#measuredExample summary").click()
    paths = []
    for name, label in (("cycle-1788.csv", "下载正常参照 CSV"), ("cycle-1921.csv", "下载降压回放 CSV")):
        with page.expect_download() as downloaded:
            frame.get_by_role("link", name=label).click()
        path = evidence / name
        downloaded.value.save_as(str(path))
        with path.open(encoding="ascii", newline="") as stream:
            reader = csv.DictReader(stream)
            assert reader.fieldnames == ["time_s", "FS1", "FS2", "state_label"]
            assert sum(1 for _ in reader) == 600
        paths.append(path)
    frame.locator("#file").set_input_files(str(paths[0]))
    frame.locator("#inspect").click()
    expect(frame.locator("#fileStatus")).to_contain_text("600 行")
    frame.locator("#equipment").fill(equipment)
    frame.locator("#goal").fill(goal)
    frame.locator("#mechanism").fill(description + "参考周期的蓄能器压力为130 bar，正常运行。")
    frame.locator("#timeColumn").select_option("time_s")
    frame.locator("#labelColumn").select_option("state_label")
    for name in ("FS1", "FS2"):
        frame.get_by_label("选择 " + name, exact=True).check()
        frame.get_by_label(name + " 单位", exact=True).fill("L/min")
    frame.locator("#observable").check()
    frame.locator("#embargo").fill("1")
    frame.locator("#audit").click()
    expect(frame.locator("#auditSummary")).to_contain_text("数据检查通过")
    frame.locator("#normalConfirmed").check()
    frame.locator("#freeze").click()
    frame.locator("#designStart").click()
    expect(frame.locator("#frozenControls")).to_be_visible(timeout=120000)
    expect(frame.locator("#designMetrics tr").first).to_contain_text("无已知异常样本")
    frame.locator("#designMetrics").scroll_into_view_if_needed()
    page.screenshot(path=str(evidence / "measured-comparison.png"))
    frame.locator("#finalCandidate").select_option("max_zscore")
    frame.locator("#finalConfirm").check()
    frame.locator("#finalStart").click()
    expect(frame.locator("#finalReport")).to_be_visible(timeout=120000)
    expect(frame.locator("#finalSummary")).to_contain_text("无已知异常样本")
    frame.locator("#dd-tab-replay").click()
    frame.locator("#replayFile").set_input_files(str(paths[1]))
    frame.locator("#replayConfirm").check()
    frame.locator("#replayStart").click()
    expect(frame.locator("#replaySummary")).to_contain_text("600 行", timeout=120000)
    expect(frame.locator("#replaySummary")).to_contain_text("回放仅统计报警和未判定行数")
    frame.locator("#replaySummary").scroll_into_view_if_needed()
    page.screenshot(path=str(evidence / "measured-replay.png"))
    with page.expect_download() as downloaded:
        frame.locator("#exportReplay").click()
    results = evidence / "replay-decisions.csv"
    downloaded.value.save_as(str(results))
    with results.open(encoding="utf-8-sig", newline="") as stream:
        counts = Counter(row["decision"] for row in csv.DictReader(stream))
    assert sum(counts.values()) == 600 and set(counts) <= {"NORMAL", "ABNORMAL", "UNRESOLVED"}
    expect(frame.locator("#replaySummary")).to_contain_text(f"异常报警 {counts['ABNORMAL']} 行")
    record = {"dataset": "10.24432/C5CW21", "reference_cycle": 1788, "replay_cycle": 1921,
              "mechanism_status": analysis["status"], "saved_draft_id": draft["project_id"],
              "replay_rows": 600, "alarms": counts["ABNORMAL"], "unresolved": counts["UNRESOLVED"],
              "model": "max_zscore", "dev": frame.locator("#designMetrics").inner_text(),
              "final": frame.locator("#finalReport").inner_text(), "replay": frame.locator("#replaySummary").inner_text()}
    (evidence / "measured-receipt.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
