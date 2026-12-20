// [INPUT]: 生成的 24 份画布页和内存存储。
// [OUTPUT]: 双域归类、帮助按钮契约、查询状态和跨页面回归用例。
// [POS]: 覆盖模拟交互，不访问网络或真实存储。
// [PROTOCOL]: Update this header on change, then check AGENTS.md
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const directory=path.resolve(__dirname,'../pages');
const pages=JSON.parse(fs.readFileSync(path.join(directory,'canvas.json'),'utf8')).order
  .map(Name=>({Name,Content:fs.readFileSync(path.join(directory,Name),'utf8')}));
const mock=(initial={})=>{
let db=JSON.stringify(initial), notices=[],timers=[]
const localStorage={getItem(){return db},setItem(k,v){db=v},removeItem(){db='{}'}}
class FakeDC{constructor(){this.state={}}setState(s){Object.assign(this.state,s)}}
function openPage(name){let p=pages.find(x=>x.Name===name+'.dc.html');const cls=p.Content.match(/<script type="text\/x-dc".*?>\r?\n([\s\S]+?)<\/script>/)[1];const factory=new Function('DCLogic','window','localStorage','setTimeout','clearTimeout',cls+';return new Component()'); const c=factory(FakeDC,{addEventListener(){},removeEventListener(){}},localStorage,(cb,t)=>timers.push([cb,t]),()=>{});c.componentDidMount();c.mToast=(v)=>notices.push(v);return {c,v:()=>c.renderVals(),refresh:()=>c._h(),set:s=>c.setState(s)}}
return {openPage,db:()=>JSON.parse(db),notices,flush:()=>{while(timers.length)timers.shift()[0]()}}
};
const input=value=>({target:{value}});
const q=mock(), open=q.openPage;
assert.equal(pages.length,24);
for (const p of pages) {
  assert.ok(open(p.Name.split('.')[0]).v());
  const tips=[...p.Content.matchAll(/<button type="button" class="tip" aria-label="([^"]+)" aria-expanded="false" aria-controls="([^"]+)" popovertarget="\2"><span aria-hidden="true">!<\/span><\/button>/g)];
  assert.ok(tips.length,p.Name);
  assert.equal(tips.length,new Set(tips.map(m=>m[2])).size,p.Name);
  for (const [,label,id] of tips) {
    assert.ok(p.Content.includes('<span id="'+id+'" class="hint" popover="auto" role="note"><strong>'+label+'</strong>'),p.Name);
  }
  assert.doesNotMatch(p.Content,/交互演示 · 3.0 字典|动态配置参考|闭环演示路线/);
}
assert.equal(open('Main').v().pending,open('PdtReview').v().nP);
// --- 模型归类与标签检索 ---
const isolated=mock();
const metrics=isolated.openPage('PdtMetrics');
const choose=(page,key,label)=>page.v()[key].find(x=>x.label===label).go();
choose(metrics,'models','交易概览');
const codes=metrics.v().rows.map(m=>m.code);
assert.ok(codes.length>1);
metrics.v().edit();
metrics.v().setBusiness(input('票务运营'));
metrics.v().setData(input('结算域'));
metrics.v().saveModel();
const restored=isolated.openPage('PdtMetrics');
choose(restored,'themes','票务运营');
assert.deepEqual(restored.v().rows.map(m=>m.code),codes);
choose(restored,'axes','数据域');
choose(restored,'themes','结算域');
restored.v().onQ(input('核销'));
assert.equal(restored.v().count,0);
restored.v().reset();
restored.v().onQ(input('ads_ord_tenant_trade_overview_di'));
assert.deepEqual(restored.v().rows.map(m=>m.code),codes);
const tags=isolated.openPage('PdtTags');
tags.v().onQ(input('t0101'));
assert.equal(tags.v().cur.obj,'商户');
const catalog=open('PdtMetrics');
catalog.v().onQ(input('A008'));
assert.equal(catalog.v().cur.code,'A008');
assert.doesNotMatch(catalog.v().scope,/渠道/);
catalog.v().onQ(input('无匹配记录'));
assert.equal(catalog.v().hasRows,false);

const query=open('PdqMetric');
query.v().togRt();
assert.equal(query.v().delayed,true);
assert.match(query.v().warning,/去重/);
assert.match(query.v().asof,/12-19/);
query.v().dims[1].go();
assert.equal(query.v().dimName,'商户');
query.v().tree.find(x=>x.code==='A008').tog();
assert.match(query.v().asof,/12-20/);
query.v().dims[1].go();
query.v().addF();
const v=query.v();
assert.equal(v.rows.length,2);
assert.equal(v.rows[0].n,'小程序');
assert.equal(v.bars[0].v,v.rows[0].cells[0].v);
assert.equal(v.kpis[0].v,v.rows.at(-1).cells[0].v);
v.run();
open('PdqMine').v().rows[0].go();
assert.equal(open('PdqMetric').v().rows[0].n,'小程序');
v.share();
const mine=open('PdqMine');
assert.equal(mine.v().rows[0].cells[2],'本机预览 · 未发送');
mine.v().rows[0].go();
assert.equal(open('PdqMetric').v().rows[0].n,'小程序');
const dataset=open('PdqDataset');
dataset.set({page:dataset.v().pages});
assert.equal(dataset.v().rows.length, (Number(dataset.v().total.replaceAll(',',''))-1)%5+1);

const sql=open('PdqSql');
sql.v().onSql(input('SELECT * FROM unknown'));
sql.v().run();
assert.equal(sql.v().ran,false);
sql.v().qs[0].go();
sql.v().onTopn(input('1'));
sql.v().run();
assert.equal(sql.v().rr.length,1);
assert.equal(sql.v().ran,true);
assert.ok(!open('PdtReview').v().items.some(i=>i.code==='S0003'));
sql.v().qs[1].go();
sql.v().run();
sql.v().promote();
assert.ok(open('PdtReview').v().items.some(i=>i.code==='S0003'));
const ask=open('PdqAsk');
ask.c.ask('上周景区流水多少');
assert.ok(ask.v().msgs[0].isClar);
ask.v().msgs[0].down();
const feedback=open('PdtFeedback');
feedback.v().rows[0].syn();
feedback.v().onTarget(input('A021 核销金额'));
feedback.v().doSyn();
ask.c.ask('上周景区流水多少');
assert.match(ask.v().msgs[1].slots[0],/A021/);
ask.c.ask('没有匹配口径');
assert.ok(ask.v().msgs[2].isClar);

const edit=open('PdtEdit');
edit.v().atoms[3].go();
edit.v().submit();
assert.match(q.db().newMetrics[0].formula,/A025/);
assert.notEqual(open('PdtEdit').v().code,q.db().newMetrics[0].code);
const tag=open('PdtTagEdit');
tag.v().tiers[0].onLo(input('4'));
tag.v().submit();
assert.equal(q.db().tag,undefined);
tag.v().tiers[0].onLo(input('5'));
tag.v().submit();
assert.equal(q.db().tag.tiers.length,4);
const review=open('PdtReview');
review.v().items.find(i=>i.code==='T0041').pick();
review.v().approve();
assert.equal(open('PdtTags').v().rows.find(i=>i.code==='T0041').status,'已认证');
const crowd=open('PdtCrowd');
const before=crowd.v().est;
crowd.set({conds:[2,0,1]});
assert.equal(crowd.v().est,before);
crowd.v().saveCrowd();
open('PdtCrowdPkg').v().edit();
assert.equal(open('PdtCrowd').v().est,before);

const pub=open('PddPublish');
pub.v().toS();
pub.v().onPath(input('/new-report'));
pub.v().saveDraft();
assert.equal(open('PddPublish').v().isS,true);
pub.v().submit();
pub.v().saveDraft();
assert.equal(q.db().apis['merchant/new-report'].status,'审核中');
assert.equal(q.db().apis['merchant/new-report'].src,'SQL');
const apis=open('PddApis');
assert.equal(apis.v().cur.path,'merchant/new-report');
apis.v().acts[0].go();
apis.v().acts[0].go();
apis.v().send();
assert.equal(JSON.parse(apis.v().resp).code,40302);
const apps=open('PddApps');
apps.v().online.find(r=>r.path==='merchant/new-report').tog();
apis.v().send();
const data=JSON.parse(apis.v().resp).data;
assert.equal(data.rows.length,1);
assert.equal(data.rows[0].seller_tenant_id,1001);
apps.v().togStop();
apis.v().send();
assert.equal(open('PddAudit').v().rows[0].res,'越权拒绝');
const ds=open('PddDatasets');
ds.v().list[3].pick();
assert.equal(ds.v().cur.status,'查询受限');
assert.doesNotMatch(ds.v().cur.sql,/FROM —/);
assert.match(ds.v().cur.sql,/拒绝/);
console.log('通过 · 24 页渲染、聚合、授权、发布、回流、评审、圈选、查询重放');
