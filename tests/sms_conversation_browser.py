"""Exercise merged inbox actions with isolated per-slot RPC fixtures."""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser')
    parser.add_argument('--resources', type=Path, default=Path(__file__).resolve().parents[1] /
                        'openwrt/luci-app-mu300/htdocs/luci-static/resources')
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.browser)
        for width in (390, 1280):
            page = browser.new_page(viewport={'width': width, 'height': 820})
            page.set_default_timeout(3500)
            page.route('**/*', lambda route: route.fulfill(body='<body></body>',content_type='text/html'))
            page.goto('http://fixture/')
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.evaluate("""async ([common, source]) => {
                const base={extend:x=>x}, L={env:{lang:'zh'}, url:x=>'/'+x,
                    resource:()=> 'data:text/css,',resolveDefault:(p,d)=>p.catch(()=>d)};
                window.removed=[]; window.notes=[]; window.mode='';
                const rpc={declare:spec=>async (...args)=>{
                    if(spec.method==='sim_get') return {slots:mode==='offline'?1:2,actual_sim:0};
                    if(spec.method==='sms_list'){
                        const page=Number(args[0]),slot=args[1];
                        if(mode==='broken' && page===6) throw Error('offline');
                        return {page,pages:6,total:6,msgs:[{peer:[1,6].includes(page)?'123':'other',id:String(page)}]};
                    }
                    if(spec.method==='sms_delete'){
                        removed.push(args);
                        return {ok:mode==='fail' && removed.length===2?0:1};
                    }
                    return {};
                }};
                const M=new Function('rpc','baseclass','L',common)(rpc,base,L);
                M.injectCss=M.localize=M.watchSms=()=>{};
                M.toast=(s)=>notes.push(s);
                const hero=document.createElement('div');
                hero.innerHTML='<div class="mud-hero-meta"></div>';
                document.body.append(hero);M.simSelector(hero,'hero');
                window.E=(tag,attrs,text)=>Object.assign(document.createElement(tag),attrs,{textContent:text||''});
                window.v=new Function('view','poll','M','L',source)(base,{add(){}},M,L);
                v.reload=v.resumeJob=()=>{};
                document.body.append(v.render({slots:2,actual_sim:0}));
            }""", [(args.resources / f).read_text() for f in ('mu300/common.js','view/mu300/sms.js')])
            assert page.locator('.mud-sim-hint a').get_attribute('href') == '/admin/modem/sim'
            button = page.locator('#mud-sms-delete-conversation')
            assert button.is_disabled()
            page.evaluate("v.sel='123';v.convs['123']={msgs:[]};v.conversationButton()")
            def choose(index):
                page.locator(f'.mud-dlg [data-i="{index}"]').click()
            button.click()
            choose(0)
            assert page.evaluate('removed.length') == 0
            button.click()
            choose(2)
            assert 'SIM 2 (2)' in page.locator('.mud-dlg-msg').inner_text()
            choose(1)
            page.wait_for_function('!v._deleting')
            assert page.evaluate('removed') == [['1','0','1'], ['6','0','1']]
            page.evaluate('removed=[]')
            button.click()
            choose(3)
            choose(2)
            page.wait_for_function('!v._deleting')
            assert page.evaluate('removed') == [[i,'1',s] for s in ('0','1') for i in ('1','6')]
            page.evaluate("removed=[];mode='broken'")
            button.click()
            page.wait_for_function('!v._deleting')
            assert page.evaluate('removed.length') == 0
            page.evaluate("mode='offline'")
            button.click()
            choose(2)
            choose(2)
            page.wait_for_function('!v._deleting')
            assert page.evaluate('removed.length') == 0
            page.evaluate("mode='fail'")
            button.click()
            choose(3)
            choose(1)
            page.wait_for_function('!v._deleting')
            assert page.evaluate('removed.length===2 && notes.at(-1).includes("1/4")')
            assert not errors, errors
            page.close()
        browser.close()
    print('PASS merged SMS scope, pagination, cancel, failure, SIM hint on mobile and desktop')

if __name__ == '__main__':
    main()
