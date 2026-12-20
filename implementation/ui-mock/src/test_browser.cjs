// [INPUT]: 项目主页、方案阅读器、原型、画布顺序、playwright-core 和本机浏览器。
// [OUTPUT]: 验证项目导航、页面宽度、键盘焦点、中文选词和跨页面演示。
// [POS]: 补足 test_mock.cjs 无法观测的真实 DOM 行为。使用隔离的离线上下文。
// [PROTOCOL]: Update this header on change, then check AGENTS.md
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright-core');
const base = pathToFileURL(path.resolve(__dirname, '../index.html')).href;
const routes = require('../pages/canvas.json').order.map(file => file.split('.')[0]);

async function ready(page, id) {
  await page.waitForFunction(key => document.querySelector('nav a[aria-current=page]')?.hash === '#' + key, id);
  await page.evaluate(() => document.fonts.ready);
}

async function visit(page, id) {
  await page.goto(base + '#' + id);
  await ready(page, id);
}

async function checkHelp(page, id) {
  const buttons = await page.locator('main button.tip:visible').all();
  assert.ok(buttons.length, id);
  for (const button of buttons) {
    const label = id + ' ' + await button.getAttribute('aria-label');
    await button.click();
    assert.ok(await button.evaluate(b => {
      const panel = document.getElementById(b.getAttribute('aria-controls'));
      const {x,y,right,bottom} = panel.getBoundingClientRect();
      return panel.matches(':popover-open') && b.getAttribute('aria-expanded') === 'true'
        && panel.innerText.trim().length > 2 && x >= 0 && y >= 0 && right <= innerWidth && bottom <= innerHeight;
    }), label);
    await page.keyboard.press('Escape');
    assert.ok(await button.evaluate(b => b === document.activeElement
      && b.getAttribute('aria-expanded') === 'false' && !document.querySelector(':popover-open')), label + ' Esc');
  }
  return buttons.length;
}

async function layouts(page) {
  for (const width of [1440, 1280, 1024, 820, 390, 320]) {
    await page.setViewportSize({width, height:width > 820 ? 900 : 720});
    let tips = 0;
    for (const id of routes) {
      await visit(page, id);
      await page.evaluate(() => document.querySelectorAll('main details').forEach(d => d.open = true));
      const errors = await page.evaluate(() => {
        // 宽明细表允许在卡片内滚动。默认查询结果和表单须完整可见。
        const selector = 'html, .record-list, .query-results, .query-results div:has(>table), .config, .config .fl, .rg';
        const errors = [...document.querySelectorAll(selector)]
          .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
          .map(el => el.className || el.tagName);
        if (document.querySelector('.nav-menu').open !== (innerWidth > 820)) errors.push('菜单');
        if (document.querySelector('main').getBoundingClientRect().top > 65) errors.push('顶部留白');
        for (const card of document.querySelectorAll('.record-list')) {
          const table = card.querySelector('table');
          if (card.getBoundingClientRect().bottom - table.getBoundingClientRect().bottom > 36) {
            errors.push('列表底部留白');
          }
        }
        return errors;
      });
      assert.deepEqual(errors, [], id + ' ' + width + 'px');
      if (width === 1440 || width === 320) tips += await checkHelp(page, id);
    }
    console.log(width + 'px', routes.length + ' 页通过', tips ? tips + ' 个说明按钮通过' : '');
  }
}

async function projectNavigation(page) {
  const home = new URL('../../index.html',base).href;
  const docs = new URL('../index.html',base).href;
  await visit(page,'Main');
  await page.getByRole('link',{name:'项目主页'}).click();
  await page.waitForURL(home);
  const links = await page.locator('a').evaluateAll(items => items.map(a => a.href));
  assert.ok(links.includes(docs));
  assert.ok(links.includes(base + '#Main'));
  for (const [i,url] of links.entries()) {
    await page.locator('a').nth(i).click();
    await page.waitForURL(u => u.href === url);
    const hash = decodeURIComponent(new URL(url).hash.slice(1));
    if (url.startsWith(docs)) {
      if (hash) assert.ok((await page.locator('.bar').innerText()).includes(hash),hash);
      else await page.locator('.home').waitFor();
    } else if (url.startsWith(base)) {
      await ready(page,hash);
      if (hash !== 'Main') await page.locator('.nav-menu>summary').click();
    }
    // 字典使用左上角标志。其余入口都提供项目主页链接。
    await page.locator('#rail a.lg').or(page.getByRole('link',{name:/项目主页/})).click();
    await page.waitForURL(home);
  }
  await page.getByRole('link',{name:'标签中心方案'}).click();
  await page.locator('#contents').click();
  await page.locator('button[data-id="01_需求理解与方案框架.md"]').click();
  await page.locator('.bar').filter({hasText:'01_需求理解'}).waitFor();
  await page.goBack();
  await page.locator('.bar').filter({hasText:'01_PDT'}).waitFor();
  await page.locator('.project').getByRole('link',{name:'工作台'}).click();
  await ready(page,'Main');
  console.log(links.length + ' 个主页链接往返、文档历史与工作台入口通过');
}

async function interactions(page) {
  const click = name => page.getByRole('button', {name,exact:true}).click();
  const shown = async t => assert.ok((await page.locator('main').innerText()).includes(t), t + ' 未显示');
  const follow = async (name,id) => {
    await page.locator('main').getByRole('link', {name,exact:true}).click();
    await ready(page,id);
  };
  await visit(page,'Main');
  await page.getByText('菜单',{exact:true}).click();
  await page.getByRole('link',{name:'指标查询',exact:true}).click();
  await ready(page,'PdqMetric');
  assert.equal(await page.locator('.nav-menu').getAttribute('open'),null);
  await page.setViewportSize({width:1440,height:900});
  await page.locator('.nav a.on').waitFor({state:'visible'});
  await click('合计规则');
  const hint = await page.locator(':popover-open').boundingBox();
  const stats = await page.locator('.query-stats').boundingBox();
  assert.ok(hint.y + hint.height <= stats.y, '合计说明遮挡查询结果');
  await click('合计规则');
  assert.equal(await page.locator(':popover-open').count(),0);

  const search = page.getByLabel('搜索指标');
  await search.focus();
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Input.imeSetComposition',{text:'支付',selectionStart:2,selectionEnd:2});
  await cdp.send('Input.insertText',{text:'支付'});
  assert.equal(await page.locator('.metric-option').count(),3);
  await cdp.detach();
  await search.clear();
  await page.getByText('含今日实时').click();
  await shown('需要跨日去重');
  await click('支付买家数');
  await shown('实时 10:42');
  await click('渠道类型');
  await click('＋ 仅小程序');
  await click('图表');
  await shown('小程序');
  await click('表格');
  assert.equal(await page.locator('tbody tr').count(),2);
  await click('保存查询');
  await follow('预览分享','PdqMine');
  await shown('本机预览 · 未发送');

  await visit(page,'PdqSql');
  await click('运行');
  await shown('行 · 演示结果');
  await page.getByLabel('SQL 编辑器').fill('SELECT * FROM example');
  await click('运行');
  await shown('当前只能运行原始示例');
  await page.getByRole('button',{name:/春节-五一/}).click();
  await click('运行');
  await click('提交为指标');
  await visit(page,'PdtReview');
  await shown('S0003');

  await visit(page,'PdtMetrics');
  await search.pressSequentially('A008');
  assert.equal(await page.locator('tbody tr').count(),1);
  await search.fill('不存在');
  await shown('没有匹配的指标');
  await search.clear();
  await follow('创建 API','PddPublish');
  await page.getByText('高级配置',{exact:true}).click();
  const limit = page.getByLabel('限流（QPS）');
  await limit.fill('135');
  assert.equal(await limit.inputValue(),'135');
  await click('提交审核');
  await shown('配置已锁定');
  assert.equal(await page.locator('fieldset :is(input,select,button):enabled:not(.tip)').count(),0);
  await follow('去 API 管理','PddApis');
  await click('通过');
  await click('上线');
  await click('模拟发送');
  await shown('越权拒绝');
  await page.getByText('响应详情',{exact:true}).click();
  await shown('40302');
  await visit(page,'PddApps');
  await click('修改授权');
  await page.getByRole('checkbox',{name:/merchant\/trade-verify/}).check();
  await click('完成');
  await visit(page,'PddApis');
  await click('模拟发送');
  await shown('已返回 1 行');
  await visit(page,'PddAudit');
  await shown('越权拒绝');
  await shown('成功');
}

async function run() {
  const channel = process.argv[2] || 'chrome';
  const browser = await chromium.launch({channel,headless:true,chromiumSandbox:true});
  try {
    console.log(channel,browser.version());
    const page = await browser.newPage({locale:'zh-CN',offline:true});
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.setDefaultTimeout(6000);
    await layouts(page);
    await projectNavigation(page);
    await interactions(page);
    assert.deepEqual(errors,[]);
    console.log('通过 · 窄屏导航、中文选词、实时降级、分享、SQL 评审、发布、授权和审计');
  } finally {
    await browser.close();
  }
}
run().catch(e => {console.error(e); process.exitCode = 1;});
