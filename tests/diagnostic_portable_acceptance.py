"""Actual extracted Windows portable media, production AAS, real browser login.
CI automation is not a human usability study. Host Python only drives the test.
"""
from __future__ import annotations
import json,os,sys,subprocess,socket,time,zipfile,sqlite3,hashlib,csv,io
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

def check_port():
    with socket.socket() as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]

def main():
    archive=Path(sys.argv[1]).resolve();evidence=Path(sys.argv[2]).resolve()
    evidence.mkdir(parents=True,exist_ok=True)
    extract=evidence.parent/"测试 空格 便携版"
    if extract.exists():raise ValueError("acceptance requires clean extract")
    extract.mkdir()
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        z.extractall(extract)
    root=extract/"AAS";exe=root/".python311/python.exe"
    assert exe.is_file() and not (root/"datasets/aas_telemetry_v2.sqlite").exists()
    assert not (root/"configs/.aas_admin.json").exists()
    marker=json.loads((root/"portable-diagnostic.json").read_text(encoding="utf-8"))
    assert marker["scope"]=="DIAGNOSTIC_DESIGN_ONLY"
    port=check_port();url="http://127.0.0.1:"+str(port)
    ps=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    env=dict(os.environ)
    # No system Python or provider override can rescue the extracted runtime.
    env.update(PATH=str(Path(os.environ["SystemRoot"])/"System32")+";"+str(Path(os.environ["SystemRoot"])),
        PYTHONHOME=str(root/"missing"),PYTHONPATH=str(root/"missing"),
        AAS_DESIGN_PROVIDER_ROOT=str(root/"missing"),AAS_DESIGN_PYTHON=str(root/"missing.exe"),
        PIP_NO_INDEX="1",HTTP_PROXY="http://127.0.0.1:9",HTTPS_PROXY="http://127.0.0.1:9",ALL_PROXY="http://127.0.0.1:9",NO_PROXY="127.0.0.1,localhost")
    def powershell(args,log,clean=True):
        r=subprocess.run([str(ps),"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass",*args],
           cwd=root,env=env if clean else os.environ,capture_output=True,timeout=150)
        (evidence/log).write_bytes(r.stdout+b"\n"+r.stderr)
        if r.returncode:raise RuntimeError("PowerShell failed: "+log+" "+r.stdout.decode(errors="replace")[-2000:]+" "+r.stderr.decode(errors="replace")[-2000:])
        return r
    # Targeted outbound rule on the embedded interpreter only; existing network
    # and browser infrastructure remains available. Explicitly probe the denial.
    rule="AAS-Diagnostic-Portable-CI-"+str(os.getpid())
    quote=lambda s:"'"+str(s).replace("'","''")+"'"
    powershell(["-Command",f"$ErrorActionPreference='Stop'; New-NetFirewallRule -DisplayName {quote(rule)} -Direction Outbound -Program {quote(exe)} -Action Block -Profile Any -RemoteAddress 'Internet' | Out-Null; Get-NetFirewallRule -DisplayName {quote(rule)} | Format-List DisplayName,Enabled,Direction,Action,Profile"],"firewall-rule.log",False)
    receipt={"archive_sha256":hashlib.sha256(archive.read_bytes()).hexdigest(),"source_commit":marker["source_commit"],"bundled_python":str(exe),"no_host_python_on_path":True,"synthetic_demo":True,"human_acceptance":False,"hardware_or_flight_qualification":False}
    running=False
    def start():
        nonlocal running
        powershell(["-File",str(root/"Start-AAS.ps1"),"-Port",str(port)],"start.log")
        running=True
    def stop():
        nonlocal running
        powershell(["-File",str(root/"Stop-AAS.ps1")],"stop.log")
        running=False
    try:
        # Probe a numeric public IP, bypassing proxy variables. This verifies a
        # concrete denied outbound socket, not a complete air-gap theorem.
        probe=subprocess.run([str(exe),"-I","-B","-c","import socket,sys\ntry:\n s=socket.create_connection(('1.1.1.1',443),timeout=4);s.close();sys.exit(7)\nexcept OSError as e:\n print(type(e).__name__,str(e));sys.exit(0)"],capture_output=True,timeout=15,env=env)
        (evidence/"outbound-probe.log").write_bytes(probe.stdout+probe.stderr)
        assert probe.returncode==0 and probe.stdout,"bundled interpreter public TCP probe was not denied"
        receipt["public_tcp_probe_denied"]=True
        start()
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            ctx=browser.new_context(viewport={"width":1440,"height":1000},accept_downloads=True)
            external=[]
            def route(r):
                if r.request.url.startswith(url+"/") or r.request.url.startswith(("data:","blob:")):r.continue_()
                else:external.append(r.request.url);r.abort()
            ctx.route("**/*",route)
            page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(url+"/?start=diagnostic-design",wait_until="domcontentloaded")
            expect(page.locator("#accessTitle")).to_contain_text("初始化管理员",timeout=15000)
            page.locator("#loginUser").fill("fixture-admin");page.locator("#loginPassword").fill("Fixture-password-123")
            page.screenshot(path=str(evidence/"01-first-login.png"))
            page.locator("#loginSubmit").click()
            expect(page).to_have_url(url+"/index.html#diagnostic-design",timeout=20000)
            f=page.frame_locator("#workspace")
            expect(f.get_by_role("heading",name="开始使用")).to_be_visible(timeout=15000)
            page.screenshot(path=str(evidence/"02-first-use.png"))
            with page.expect_download() as d:f.get_by_role("link",name="下载示例遥测").click()
            demo=evidence/"example.csv";d.value.save_as(str(demo))
            f.locator("#file").set_input_files(str(demo));f.locator("#inspect").click()
            expect(f.locator("#fileStatus")).to_contain_text("480 行",timeout=15000)
            f.locator("#equipment").fill("便携版合成飞轮")
            f.locator("#goal").fill("检测响应偏离")
            f.locator("#mechanism").fill("正常响应随输入变化；仅合成示例。")
            f.locator("#contextColumn").select_option("mode")
            f.get_by_label("选择 rw_speed",exact=True).check();f.get_by_label("rw_speed 单位",exact=True).fill("rpm")
            f.get_by_label("选择 rw_temp",exact=True).check();f.get_by_label("rw_temp 单位",exact=True).fill("°C")
            f.locator("#relationKind").select_option("affine_response")
            f.locator("#relationDriver").select_option("rw_speed");f.locator("#relationResponse").select_option("rw_temp");f.locator("#relationConfirmed").check()
            f.locator("#observable").check();f.locator("#embargo").fill("2")
            f.locator("#audit").click();expect(f.locator("#auditSummary")).to_contain_text("数据检查通过",timeout=15000)
            f.locator("#normalConfirmed").check();f.locator("#freeze").click()
            expect(f.locator("#designStart")).to_be_enabled(timeout=15000);f.locator("#designStart").click()
            expect(f.locator("#frozenControls")).to_be_visible(timeout=120000)
            expect(f.locator("#frozenAvailability")).to_contain_text("4 个候选已保存")
            candidate=f.locator("#finalCandidate").input_value()
            if not candidate:
                # Explicit exploratory choice if no recommendation, not hidden auto-selection.
                f.locator("#finalCandidate").select_option("pca_residual")
                candidate="pca_residual"
            f.locator("#finalConfirm").check();f.locator("#finalStart").click()
            expect(f.locator("#finalReport")).to_be_visible(timeout=120000)
            f.locator("#finalReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"03-model-ready.png"))
            with page.expect_download() as d:f.locator("#exportFrozenModel").click()
            d.value.save_as(str(evidence/"model.zip"))
            with zipfile.ZipFile(evidence/"model.zip") as z:assert z.testzip() is None
            rows=list(csv.reader(io.StringIO(demo.read_text(encoding="utf-8"))))
            replay=evidence/"replay.csv"
            with replay.open("w",encoding="utf-8",newline="") as h:
                w=csv.writer(h);w.writerow(rows[0])
                for i,row in enumerate(rows[339:349]):
                    if i==9:row[3]="unseen_mode"
                    w.writerow(row)
            f.locator("#replayFile").set_input_files(str(replay));f.locator("#replayConfirm").check()
            f.locator("#replayStart").click();expect(f.locator("#replayReport")).to_be_visible(timeout=120000)
            expect(f.locator("#replaySummary")).to_contain_text("未决 1 行")
            f.locator("#replayReport").scroll_into_view_if_needed();page.screenshot(path=str(evidence/"04-replay.png"))
            with page.expect_download() as d:f.locator("#exportReplay").click()
            d.value.save_as(str(evidence/"replay-decisions.csv"))
            projects=ctx.request.get(url+"/api/v2/diagnostic-design/projects").json()["projects"];pid=projects[0]["id"]
            state=ctx.request.get(url+"/api/v2/diagnostic-design/frozen-status?id="+pid).json()
            report=ctx.request.get(url+"/api/v2/diagnostic-design/run?id="+pid).json()["report"]
            replay_report=ctx.request.get(url+"/api/v2/diagnostic-design/replay-result?id="+pid+"&replay_id="+state["replays"][0]["id"]).json()
            (evidence/"fixture-report.json").write_text(json.dumps({"design":report,"final":state["final"],"replay":replay_report},ensure_ascii=False,indent=2),encoding="utf-8")
            assert state["final"]["report"]["fit_calls"]==0 and replay_report["report"]["fit_calls"]==0
            assert state["final"]["model_sha256"]==replay_report["model_sha256"]
            assert not (root/"datasets/aas_telemetry_v2.sqlite").exists()
            stop()
            # The same extracted installation restarts and reads its saved project.
            start();page.goto(url+"/?start=diagnostic-design",wait_until="domcontentloaded")
            expect(page.locator("#loginUser")).to_be_visible(timeout=15000)
            page.locator("#loginUser").fill("fixture-admin");page.locator("#loginPassword").fill("Fixture-password-123");page.locator("#loginSubmit").click()
            expect(page).to_have_url(url+"/index.html#diagnostic-design",timeout=20000)
            expect(f.locator("#projects")).to_contain_text("便携版合成飞轮",timeout=15000)
            f.get_by_role("button",name="查看",exact=True).click();expect(f.locator("#finalReport")).to_be_visible(timeout=15000)
            f.get_by_role("button",name="查看回放",exact=True).click();expect(f.locator("#replayRows tr")).to_have_count(10)
            page.screenshot(path=str(evidence/"05-reopen.png"))
            assert not errors,errors
            assert not external,external
            browser.close()
            stop()
            with sqlite3.connect(root/"datasets/user_csv_workspaces/user_csv_workspace.sqlite") as db:
                assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
                assert db.execute("SELECT COUNT(*) FROM diagnostic_design_models").fetchone()[0]==4
            receipt.update(status="PASS",model_saved=4,selected_candidate=candidate,final_rows=state["final"]["report"]["metrics"]["rows"],replay_rows=replay_report["report"]["metrics"]["rows"],replay_unresolved=1,restart_verified=True,sqlite_integrity="ok",browser_external_requests=len(external),production_server=True)
    finally:
        if running:
            try:stop()
            except Exception as exc:(evidence/"cleanup-error.txt").write_text(str(exc),encoding="utf-8")
        powershell(["-Command",f"Get-NetFirewallRule -DisplayName {quote(rule)} -ErrorAction SilentlyContinue | Remove-NetFirewallRule"],"firewall-cleanup.log",False)
        (evidence/"portable-acceptance.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf-8")
if __name__=="__main__":main()
