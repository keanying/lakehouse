// [INPUT]: preview.py 注入的本地模板和组件。
// [OUTPUT]: 本地路由、折叠菜单、模板绑定、输入法提交、帮助浮层和焦点恢复。
// [POS]: 仅解释页面用到的指令，数据通过文本节点输出。
// [PROTOCOL]: Update this header on change, then check AGENTS.md
const views = Object.create(null);
const app = document.querySelector('#app');
let active;
class DCLogic {
  state = {};
  setState(patch) {
    Object.assign(this.state, patch);
    if (this.queued) return;
    this.queued = true;
    queueMicrotask(() => {
      this.queued = false;
      if (this === active) draw(this);
    });
  }
}

function bind(root, ctx) {
  const get = key => key.trim().split('.').reduce((o, k) => o?.[k], ctx);
  const fill = s => s.replace(/{{\s*([\w.]+)\s*}}/g, (_, k) => get(k) ?? '');
  for (const el of [...root.childNodes]) {
    if (el.nodeType === 3) {
      el.textContent = fill(el.textContent);
      continue;
    }
    if (el.nodeType !== 1) continue;
    if (el.tagName === 'TEMPLATE') {
      const loop = el.dataset.op === 'for';
      const key = el.getAttribute(loop ? 'list' : 'value').slice(2, -2);
      const items = loop ? get(key) || [] : get(key) ? [ctx] : [];
      for (const item of items) {
        const fragment = el.content.cloneNode(true);
        bind(fragment, loop ? {...ctx, [el.getAttribute('as')]:item} : ctx);
        el.before(fragment);
      }
      el.remove();
      continue;
    }
    bind(el, ctx);
    for (const {name, value} of [...el.attributes]) {
      if (name.startsWith('on')) {
        el.removeAttribute(name);
        const fn = get(value.slice(2, -2));
        const type = name === 'onclick' ? 'click' :
          el.matches('textarea,input:not([type=checkbox]):not([type=radio])') ? 'input' : 'change';
        if (typeof fn === 'function') {
          el.addEventListener(type, e => {
            if (!e.isComposing) fn(e);
          });
          // 中文选词结束时，浏览器不一定再派发一次普通 input。
          if (type === 'input') el.addEventListener('compositionend', fn);
        }
      } else if (name === 'href') {
        const url = fill(value);
        const m = /^(\w+)\.dc\.html$/.exec(url);
        if (m && views[m[1]]) el.setAttribute(name, '#' + m[1]);
        else if (value.includes('{{')) el.removeAttribute(name);
      } else if (value.includes('{{')) {
        if (['checked', 'disabled', 'selected'].includes(name)) {
          el.removeAttribute(name);
          el[name] = Boolean(get(value.slice(2, -2)));
        } else if (name === 'value') el.value = fill(value);
        else el.setAttribute(name, fill(value));
      }
    }
  }
}

// 说明使用原生顶层弹出框。无此能力的环境保留同一组键盘操作。
let help;
function dismissHelp(restore = false) {
  if (!help) return;
  const {button, panel} = help;
  help = null;
  button.setAttribute('aria-expanded','false');
  panel.removeAttribute('data-shown');
  if (panel.hidePopover && panel.matches(':popover-open')) panel.hidePopover();
  if (restore) button.focus({preventScroll:true});
}
function positionHelp() {
  if (!help) return;
  const {button,panel} = help;
  const r = button.getBoundingClientRect();
  if (r.bottom <= 0 || r.top >= innerHeight || r.right <= 0 || r.left >= innerWidth) {
    dismissHelp();
    return;
  }
  const {width,height} = panel.getBoundingClientRect();
  const x = Math.min(innerWidth-width-12, r.left + r.width/2 - width/2);
  // 标题下方通常是数据或表单。上方空间足够时，把说明放在标题上方。
  const above = r.top >= height + 20 && (button.closest('h2') || r.bottom + height + 20 > innerHeight);
  const y = above ? r.top - height - 7 : Math.min(r.bottom + 7, innerHeight - height - 12);
  panel.style.setProperty('--hx', Math.max(12,x)+'px');
  panel.style.setProperty('--hy', Math.max(12,y)+'px');
}
document.addEventListener('click', e => {
  const button = e.target.closest('button.tip');
  if (!button || !app.contains(button)) {
    if (help && !help.panel.contains(e.target)) dismissHelp();
    return;
  }
  e.preventDefault();
  e.stopPropagation();
  const same = help?.button === button;
  dismissHelp();
  if (same) return;
  const panel = document.getElementById(button.getAttribute('aria-controls'));
  help = {button,panel};
  panel.setAttribute('data-shown','');
  button.setAttribute('aria-expanded','true');
  if (panel.showPopover) {
    panel.showPopover();
    panel.ontoggle = () => {
      if (help?.panel === panel && !panel.matches(':popover-open')) dismissHelp();
    };
  }
  positionHelp();
}, true);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') dismissHelp(true);
  if (e.key === 'Tab') dismissHelp();
});
window.addEventListener('resize', positionHelp);
document.addEventListener('scroll',positionHelp,true);

// 进入页面或切换宽度时重置菜单。输入和筛选时保留展开状态。
const narrow = window.matchMedia('(max-width:820px)');
function syncMenu() {
  const menu = app.querySelector('.nav-menu');
  if (menu) menu.open = !narrow.matches;
}
narrow.addEventListener('change', syncMenu);

function draw(component) {
  dismissHelp();
  const expanded = [...app.querySelectorAll('details')].map(el=>el.open);
  const navTop = app.querySelector('.nav')?.scrollTop || 0;
  const selector = 'a,button,input,select,textarea,summary,[tabindex]';
  const prev = document.activeElement;
  const index = [...app.querySelectorAll(selector)].indexOf(prev);
  const tpl = document.createElement('template');
  tpl.innerHTML = component.template;
  bind(tpl.content, component.renderVals());
  // 同一问题模板可出现多次。每个说明按钮只控制自己紧随的面板。
  tpl.content.querySelectorAll('button.tip').forEach((button, i)=>{
    const panel=button.nextElementSibling;
    panel.id='pft-help-'+i;
    button.setAttribute('aria-controls',panel.id);
    button.setAttribute('popovertarget',panel.id);
  });
  app.replaceChildren(tpl.content);
  app.querySelectorAll('details').forEach((el,i)=>{
    if (i<expanded.length) el.open=expanded[i];
  });
  if (!expanded.length) syncMenu();
  const nav = app.querySelector('.nav');
  if (nav) nav.scrollTop=navTop;
  const next = app.querySelectorAll(selector)[index];
  if (next && next.tagName === prev.tagName && next.type === prev.type) {
    next.focus({preventScroll:true});
    if (prev.selectionStart != null) next.setSelectionRange(prev.selectionStart, prev.selectionEnd);
  }
}

function start() {
  function route() {
    dismissHelp();
    active?.componentWillUnmount();
    const [label, template, Page] = views[location.hash.slice(1)] || views.Main;
    active = new Page();
    active.template = template;
    document.title = label + ' · 票付通原型';
    app.replaceChildren();
    active.componentDidMount();
    window.scrollTo(0, 0);
  }
  window.addEventListener('hashchange', route);
  route();
}
