"""Actual browser + authenticated P0 upload + actual P1 provider worker."""
from pathlib import Path
import json,os
from playwright.sync_api import sync_playwright,expect
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p1 import fixture_csv,require_runtime

def test_p1_browser_end_to_end(tmp_path):
    require_runtime()
    evidence=Path(os.environ['AAS_DESIGN_EVIDENCE']);evidence.mkdir(parents=True,exist_ok=True)
    root=tmp_path/'app';root.mkdir()
    src=tmp_path/'wheel.csv';src.write_bytes(fixture_csv())
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        ctx=browser.new_context(viewport={'width':1440,'height':1000})
        page=ctx.new_page();page_errors=[]
        page.on('pageerror',lambda exc:page_errors.append(str(exc)))
        for action in ('setup','login'):
            r=ctx.request.post(url+'/api/auth/'+action,data={'username':'fixture-admin','password':'Fixture-password-123'})
            assert r.ok,r.text()
        page.goto(url+'/index.html#diagnostic-design',wait_until='domcontentloaded')
        f=page.frame_locator('#workspace')
        expect(f.get_by_role('heading',level=1,exact=True,name='遥测异常检测与回放')).to_be_visible(timeout=15000)
        f.locator('#file').set_input_files(str(src));f.locator('#inspect').click()
        expect(f.locator('#fileStatus')).to_contain_text('400 行',timeout=15000)
        f.locator('#equipment').fill('卫星 A / 飞轮1')
        f.locator('#goal').fill('区分正常机动和异常')
        f.locator('#mechanism').fill('飞轮转速随指令力矩变化，温度存在热惯性。')
        f.locator('#contextColumn').select_option('mode')
        f.get_by_label('选择 rw_speed',exact=True).check()
        f.get_by_label('rw_speed 单位',exact=True).fill('rpm')
        f.get_by_label('选择 rw_temp',exact=True).check()
        f.get_by_label('rw_temp 单位',exact=True).fill('°C')
        f.locator('#observable').check();f.locator('#embargo').fill('2')
        f.locator('#audit').click();expect(f.locator('#auditSummary')).to_contain_text('数据检查通过',timeout=15000)
        f.locator('#normalConfirmed').check();f.locator('#freeze').click()
        expect(f.locator('#freezeStatus')).to_contain_text('已冻结',timeout=15000)
        expect(f.locator('#designStart')).to_be_enabled(timeout=15000)
        f.locator('#designRunPanel').scroll_into_view_if_needed()
        page.screenshot(path=str(evidence/'01-ready-to-design.png'))
        f.locator('#designStart').click()
        expect(f.locator('#designReport')).to_be_visible(timeout=60000)
        expect(f.locator('#designMetrics tr')).to_have_count(4)
        expect(f.locator('#designProgress')).to_contain_text('已完成开发验证')
        expect(f.locator('#designProvenance')).to_contain_text('最终留出未评分')
        expect(f.locator('#designTrace path')).to_have_count(1)
        f.locator('#designTraceChoice').select_option('isolation_forest')
        f.locator('#designReport').scroll_into_view_if_needed()
        page.screenshot(path=str(evidence/'02-comparison.png'))
        f.locator('#designTrace').scroll_into_view_if_needed()
        page.screenshot(path=str(evidence/'03-reference-curve.png'))
        projects=ctx.request.get(url+'/api/v2/diagnostic-design/projects').json()
        pid=projects['projects'][0]['id']
        report=ctx.request.get(url+'/api/v2/diagnostic-design/run?id='+pid).json()['report']
        (evidence/'fixture-report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
        assert report['final_scored'] is False and report['source_receipt']['fit_calls']==3
        page.reload(wait_until='domcontentloaded')
        expect(f.locator('#projects')).to_contain_text('卫星 A / 飞轮1',timeout=15000)
        f.locator('#dd-tab-projects').click()
        f.get_by_role('button',name='查看',exact=True).click()
        expect(f.locator('#designReport')).to_be_visible(timeout=15000)
        expect(f.locator('#designStart')).to_be_disabled()
        assert not page_errors,page_errors
        browser.close()
