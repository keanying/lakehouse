// [INPUT]: preview.py 注入的本地模板和组件。
// [OUTPUT]: 静态预览的路由、绑定和状态刷新。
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
        if (typeof fn === 'function') el.addEventListener(type, e => {
          if (!e.isComposing) fn(e);
        });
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

function draw(component) {
  const selector = 'a,button,input,select,textarea,[tabindex]';
  const prev = document.activeElement;
  const index = [...app.querySelectorAll(selector)].indexOf(prev);
  const tpl = document.createElement('template');
  tpl.innerHTML = component.template;
  bind(tpl.content, component.renderVals());
  app.replaceChildren(tpl.content);
  const next = app.querySelectorAll(selector)[index];
  if (next && next.tagName === prev.tagName && next.type === prev.type) {
    next.focus({preventScroll:true});
    if (prev.selectionStart != null) next.setSelectionRange(prev.selectionStart, prev.selectionEnd);
  }
}

function start() {
  function route() {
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
