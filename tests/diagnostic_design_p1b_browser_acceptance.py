"""Real browser confirmation, fit, recommendation receipt; synthetic fixture."""
from pathlib import Path
import json,os
from playwright.sync_api import sync_playwright,expect
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_diagnostic_design_p1 import require_runtime
from tests.test_diagnostic_design_p1b import relation_csv

def test_p1b_confirmed_relation_browser(tmp_path):
    require_runtime()
    evidence=Path(os.environ['AAS_DESIGN_EVIDENCE'])/'p1b';evidence.mkdir(parents=True,exist_ok=True)
    root=tmp_path/'app';root.mkdir();src=tmp_path/'response.csv';src.write_bytes(relation_csv())
    with design_http_server(root) as (url,_),sync_playwright() as p:
        browser=p.chromium.launch(headless=True);ctx=browser.new_context(viewport={'width':1440,'height':1000})
        page=ctx.new_page();errors=[];page.on('pageerror',lambda exc:errors.append(str(exc)))
        for op in ('setup','login'):
            assert ctx.request.post(url+'/api/auth/'+op,data={'username':'fixture-admin','password':'Fixture-password-123'}).ok
        page.goto(url+'/index.html#diagnostic-design',wait_until='domcontentloaded')
        f=page.frame_locator('#workspace')
        expect(f.locator('#file')).to_be_visible(timeout=15000)
        f.locator('#file').set_input_files(str(src));f.locator('#inspect').click()
        expect(f.locator('#fileStatus')).to_contain_text('480 行',timeout=15000)
        f.locator('#equipment').fill('卫星 A / 机理验证夹具')
        f.locator('#goal').fill('监测响应偏离正常输入关系')
        f.locator('#mechanism').fill('正常工况下响应随输入变化。本夹具验证经验响应残差。')
        f.locator('#contextColumn').select_option('mode')
        f.get_by_label('选择 rw_speed',exact=True).check();f.get_by_label('rw_speed 单位',exact=True).fill('rpm')
        f.get_by_label('选择 rw_temp',exact=True).check();f.get_by_label('rw_temp 单位',exact=True).fill('°C')
        f.locator('#relationKind').select_option('affine_response')
        f.locator('#relationDriver').select_option('rw_speed')
        f.locator('#relationResponse').select_option('rw_temp')
        f.locator('#relationConfirmed').check();f.locator('#observable').check();f.locator('#embargo').fill('2')
        f.locator('#relationFields').scroll_into_view_if_needed()
        page.screenshot(path=str(evidence/'01-confirm-relation.png'))
        f.locator('#audit').click();expect(f.locator('#auditSummary')).to_contain_text('数据检查通过',timeout=15000)
        f.locator('#normalConfirmed').check();f.locator('#freeze').click();expect(f.locator('#freezeStatus')).to_contain_text('已冻结',timeout=15000)
        expect(f.locator('#designStart')).to_be_enabled(timeout=15000)
        f.locator('#designStart').click();expect(f.locator('#designReport')).to_be_visible(timeout=60000)
        expect(f.locator('#designMetrics tr')).to_have_count(5)
        expect(f.locator('#mechanismReceipt')).to_contain_text('训练拟合 R²')
        expect(f.locator('#designRecommendation')).not_to_be_empty()
        f.locator('#designReport').scroll_into_view_if_needed();page.screenshot(path=str(evidence/'02-mechanism-comparison.png'))
        f.locator('#designTraceChoice').select_option('mechanism_residual');f.locator('#designTrace').scroll_into_view_if_needed();page.screenshot(path=str(evidence/'03-residual-reference.png'))
        pid=ctx.request.get(url+'/api/v2/diagnostic-design/projects').json()['projects'][0]['id']
        r=ctx.request.get(url+'/api/v2/diagnostic-design/run?id='+pid).json()['report']
        (evidence/'fixture-report.json').write_text(json.dumps(r,indent=2,ensure_ascii=False),encoding='utf-8')
        assert r['mechanism_compiled'] and not r['final_scored']
        page.reload(wait_until='domcontentloaded')
        expect(f.locator('#projects')).to_contain_text('机理验证夹具',timeout=15000)
        f.locator('#dd-tab-projects').click()
        f.get_by_role('button',name='查看',exact=True).click()
        expect(f.locator('#mechanismReceipt')).to_contain_text('训练拟合 R²',timeout=15000)
        assert not errors,errors
        browser.close()
