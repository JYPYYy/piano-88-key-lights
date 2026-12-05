from pathlib import Path
import json
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(device_scale_factor=1)
    errors=[]
    page.on('pageerror', lambda e: errors.append(str(e)))
    out=ROOT/'screenshots'
    out.mkdir(exist_ok=True)
    results=[]
    for name, route, width, height in [('01-library','home',390,844),('02-image-review','scan',390,844),('03-midi-detail','midi',390,844),('04-practice-88','practice',1280,800),('05-ai-edit','edit',1280,800),('06-device','device',390,844),('07-phone-landscape-88','practice',844,390),('08-ai-edit-mobile','edit',390,844)]:
        page.set_viewport_size({'width':width,'height':height})
        page.goto('http://127.0.0.1:8767/index.html#'+route)
        page.wait_for_timeout(250)
        metrics=page.evaluate('''() => ({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,height:innerHeight,scrollHeight:document.documentElement.scrollHeight,keys:document.querySelectorAll('.key').length,white:document.querySelectorAll('.key.white').length,black:document.querySelectorAll('.key.black').length,first:document.querySelector('.key')?.dataset.midi,last:document.querySelector('.key:last-child')?.dataset.midi, keyboard:document.querySelector('.keyboard')?.getBoundingClientRect().toJSON()})''')
        print(name, metrics, errors, flush=True)
        assert metrics['width']==metrics['scrollWidth'],(name,metrics)
        if route=='practice':
            assert (metrics['keys'],metrics['white'],metrics['black'])==(88,52,36)
            assert (metrics['first'],metrics['last'])==('21','108')
            assert metrics['keyboard']['x']==0 and metrics['keyboard']['width']==width
            assert metrics['scrollHeight']==height
            assert page.locator('.stage button').evaluate_all('(els)=>els.every(e=>e.getBoundingClientRect().height>=44)')
        page.screenshot(path=str(out/(name+'.png')),full_page=route=='edit' and width==390)
        if metrics['scrollHeight'] > height:
            page.screenshot(path=str(out/(name+'-full.png')), full_page=True)
        results.append({'scene':name,**metrics})
    page.goto('http://127.0.0.1:8767/index.html#edit')
    page.get_by_role('button',name='确认应用新版本').click()
    assert 'v2' in page.locator('#version').inner_text()
    page.get_by_role('button',name='撤销本次修改').click()
    assert 'v1' in page.locator('#version').inner_text()
    page.goto('http://127.0.0.1:8767/index.html#home')
    page.get_by_role('button',name='截图识谱').click()
    assert page.url.endswith('#scan')
    assert not errors, errors
    print(json.dumps({'scenes':results,'consoleErrors':errors,'applyUndo':'PASS','homeNavigation':'PASS'},ensure_ascii=False,indent=2))
    browser.close()
