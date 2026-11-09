'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const repo = path.resolve(__dirname, '../..');
const app = fs.existsSync(path.join(repo, 'devices/e5')) ? 'luci-app-t551m' : 'luci-app-mu300';
const dir = path.join(repo, 'openwrt', app, 'htdocs/luci-static/resources');
String.prototype.format = function(...args) { let i=0; return this.replace(/%[ds]/g,()=>String(args[i++])); };
function el(tag,attrs={},children=[]) {
    const node={tag,attrs,style:{},children:[],disabled:!!attrs.disabled,events:{},
        appendChild(n){this.children.push(n);},
        addEventListener(k,v){this.events[k]=v;},
        querySelectorAll(){return all(this).filter(n=>n.tag==='button'||n.tag==='input');}};
    for (const c of Array.isArray(children)?children:[children]) node.children.push(c);
    return node;
}
function all(n) {return typeof n==='object'&&n ? [n,...n.children.flatMap(all)] : [];}
const lookup=(root,id)=>all(root).find(n=>n.attrs.id===id);
const text=n=>typeof n==='string'?n:n.children.map(text).join(' ');
const commonSource=fs.readFileSync(path.join(dir,'mu300/common.js'),'utf8');
const pageSource=fs.readFileSync(path.join(dir,'view/mu300/ttl.js'),'utf8');
(async()=>{
    for(const lang of ['zh','en','tr']) {
        const options=[];
        const M=new Function('rpc','baseclass','L','document','navigator','sessionStorage',commonSource)(
            {declare:o=>{options.push(o);return ()=>Promise.resolve({});}}, {extend:o=>o},
            {env:{lang}}, {}, {}, {getItem(){return null;},setItem(){}});
        assert(options.find(o=>o.method==='ttl_set').nobatch);
        let writes=[],finish,toast=[];
        Object.assign(M,{injectCss(){},busy(){},toast:(msg,opts)=>toast.push([msg,opts]),
            callTtlGet:()=>Promise.resolve({ok:1,enabled:1,value:64,backend:'nft',offload:0}),
            callTtlSet:v=>{writes.push(v);return new Promise(resolve=>finish=resolve);}});
        const page=new Function('view','dom','M','E',pageSource)({extend:o=>o},
            {content:(n,c)=>{n.children=[c];}}, M, el);
        const root=page.render({ok:1,enabled:0,backend:'none',offload:1});
        assert(text(root).includes(lang==='zh'?'蜂窝网络 TTL':lang==='tr'?'Mobil veri TTL':'Cellular TTL'));
        assert(text(root).includes(lang==='zh'?'可与软件流量卸载同时使用':lang==='tr'?'birlikte çalışır':'works with software flow offloading'));
        page.paint({ok:1,enabled:1,value:65,backend:'nft',mode:'egress',iface:[],offload:1,hw_paused:1});
        assert(text(root).includes(M.translate('等待蜂窝接口，出现后自动应用。')));
        assert(text(root).includes(M.translate('固定 TTL 期间暂停')));
        lookup(root,'mud-ttl-value').value='1; reboot';
        lookup(root,'mud-ttl-custom').events.click();assert.equal(writes.length,0);
        const a=page.set(lookup(root,'mud-ttl-64'),64);
        assert(root.querySelectorAll().every(n=>n.disabled));
        await page.set(lookup(root,'mud-ttl-128'),128);assert.deepEqual(writes,['64']);
        finish({ok:0,error:'无法应用 TTL 设置'});await a;
        assert(toast.at(-1)[1].type==='error');assert(!lookup(root,'mud-ttl-64').disabled);
        const b=page.set(lookup(root,'mud-ttl-65'),65);finish({ok:1});await b;
        assert.deepEqual(writes,['64','65']);assert.equal(lookup(root,'mud-ttl-off').disabled,false);
        page.paint({ok:0,error:'无法读取 TTL 设置'});
        assert(!lookup(root,'mud-ttl-custom'));
    }
    console.log('TTL page zh/en/tr: validation, serialization, errors, save/refresh passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
