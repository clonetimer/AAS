"""Browser acceptance: actual HTTP route, file upload, form, frozen local project."""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright, expect
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p0 import csv_data

def test_browser_csv_xlsx_and_frozen_project(tmp_path):
    from openpyxl import Workbook
    evidence=Path(os.environ.get('AAS_DESIGN_EVIDENCE',str(tmp_path/'screenshots')))
    evidence.mkdir(parents=True,exist_ok=True)
    root=tmp_path/'app'
    root.mkdir()
    csv=tmp_path/'telemetry.csv';csv.write_bytes(csv_data())
    excel=tmp_path/'telemetry.xlsx';book=Workbook();sheet=book.active;sheet.title='遥测'
    sheet.append(['time_s','rw_speed','rw_temp','mode','ground_truth','label'])
    for i in range(200):sheet.append([i,i%17,22+i%4,'pointing' if i<150 else 'maneuver',str(i>=150),int(i>=150)])
    book.create_sheet('说明').append(['说明','测试夹具']);book.save(excel)
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        ctx=browser.new_context(viewport={'width':1440,'height':1000})
        page=ctx.new_page()
        auth={'username':'fixture-admin','password':'Fixture-password-123'}
        for action in ('setup','login'):
            response=ctx.request.post(url+'/api/auth/'+action,data=auth)
            assert response.ok,response.text()
        page.goto(url+'/index.html#diagnostic-design',wait_until='domcontentloaded')
        expect(page.locator('[data-key="diagnostic-design"]')).to_have_class('wb-nav-item active')
        f=page.frame_locator('#workspace')
        expect(f.get_by_role('heading',level=1,exact=True,name='遥测异常检测与回放')).to_be_visible(timeout=15000)
        expect(f.locator('#file')).to_be_enabled(timeout=15000)
        f.locator('#file').set_input_files(str(csv))
        f.locator('#inspect').click()
        expect(f.locator('#fileStatus')).to_contain_text('200 行',timeout=15000)
        f.locator('#equipment').fill('卫星A / 飞轮1')
        f.locator('#goal').fill('区分正常机动和异常')
        f.locator('#mechanism').fill('转速受指令力矩影响；热响应具有滞后。')
        f.locator('#contextColumn').select_option('mode')
        f.get_by_label('选择 rw_speed',exact=True).check()
        f.get_by_label('rw_speed 单位',exact=True).fill('rpm')
        f.get_by_label('选择 rw_temp',exact=True).check()
        f.get_by_label('rw_temp 单位',exact=True).fill('°C')
        f.locator('#observable').check()
        f.locator('#embargo').fill('2')
        page.screenshot(path=str(evidence/'01-confirm-inputs.png'),full_page=True)
        f.locator('#audit').click()
        expect(f.locator('#auditSummary')).to_contain_text('数据检查通过',timeout=15000)
        expect(f.locator('#roleRows tr')).to_have_count(4)
        expect(f.locator('#freeze')).to_be_disabled()
        f.locator('#normalConfirmed').check()
        f.locator('#freeze').click()
        expect(f.locator('#freezeStatus')).to_contain_text('已冻结',timeout=15000)
        expect(f.locator('#savedDetail')).to_contain_text('尚未训练')
        page.screenshot(path=str(evidence/'02-frozen-audit.png'),full_page=True)
        page.reload(wait_until='domcontentloaded')
        expect(f.locator('#projects')).to_contain_text('卫星A / 飞轮1',timeout=15000)
        f.locator('#dd-tab-projects').click()
        f.get_by_role('button',name='查看',exact=True).click()
        expect(f.locator('#savedDetail')).to_contain_text('区分正常机动和异常')
        # Actual XLSX upload, explicit sheet selection, then audit.
        f.locator('#dd-tab-import').click()
        f.locator('#file').set_input_files(str(excel));f.locator('#inspect').click()
        expect(f.locator('#fileStatus')).to_contain_text('多个工作表',timeout=15000)
        f.locator('#sheet').select_option('遥测');f.locator('#inspect').click()
        expect(f.locator('#fileStatus')).to_contain_text('200 行',timeout=15000)
        f.locator('#equipment').fill('Excel 测试飞轮')
        f.locator('#goal').fill('检测异常')
        f.locator('#mechanism').fill('转速与指令有关')
        f.get_by_label('选择 rw_speed',exact=True).check()
        f.get_by_label('rw_speed 单位',exact=True).fill('rpm')
        f.locator('#observable').check()
        f.locator('#audit').click()
        expect(f.locator('#auditSummary')).to_contain_text('数据检查通过',timeout=15000)
        f.locator('#normalConfirmed').check()
        f.locator('#freeze').click()
        expect(f.locator('#freezeStatus')).to_contain_text('已冻结',timeout=15000)
        expect(f.locator('#projects')).to_contain_text('Excel 测试飞轮')
        page.screenshot(path=str(evidence/'03-excel-audit.png'),full_page=True)
        browser.close()
