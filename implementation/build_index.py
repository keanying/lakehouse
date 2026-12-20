#!/usr/bin/env python3
# [INPUT]: 实施方案 Markdown、HTML 图和原型入口。
# [OUTPUT]: 实施方案离线索引。
# [POS]: 连接项目主页、方案目录与工作台。用文档路径定位正文。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
"""生成 implementation/index.html：项目实施文档主入口。

用法：在 implementation 目录下运行  python3 build_index.py
文档有增删或修改后重新运行即可；MD 内容会打包进 index.html，双击即可离线阅读。
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MOCK_URL = 'ui-mock/index.html'

GROUPS = [
    ('总体方案', '', r'^0\d_.*'),
    ('技术方案', '技术方案', r'.*'),
    ('产品技术方案', '产品技术方案', r'.*'),
    ('UI', '', r'^UI页面清单\.md$'),
]


def title_of(path, name):
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                if line.startswith('# '):
                    return line[2:].strip()
    except OSError:
        pass
    return os.path.splitext(name)[0]


def collect():
    docs, groups = {}, []
    for gname, sub, pat in GROUPS:
        folder = os.path.join(HERE, sub)
        items = []
        for name in sorted(os.listdir(folder)):
            full = os.path.join(folder, name)
            if name == 'AGENTS.md' or not os.path.isfile(full) or not re.match(pat, name):
                continue
            rel = (sub + '/' if sub else '') + name
            if name.endswith('.md'):
                with open(full, encoding='utf-8') as f:
                    docs[rel] = f.read()
                items.append({'id': rel, 'label': title_of(full, name), 'file': name, 'kind': 'md'})
            elif name.endswith('.html') and name != 'index.html':
                items.append({'id': rel, 'label': os.path.splitext(name)[0].split('_', 1)[-1] + '（页面）', 'file': name, 'kind': 'html'})
        if gname == 'UI':
            items.append({'id': 'ui-mock/README.md', 'label': 'UI Mock 源文件说明', 'file': 'ui-mock/README.md', 'kind': 'md'})
            p = os.path.join(HERE, 'ui-mock', 'README.md')
            if os.path.exists(p):
                with open(p, encoding='utf-8') as f:
                    docs['ui-mock/README.md'] = f.read()
        groups.append({'name': gname, 'items': items})
    readme = os.path.join(HERE, 'README.md')
    if os.path.exists(readme):
        with open(readme, encoding='utf-8') as f:
            docs['README.md'] = f.read()
    return groups, docs


HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>票付通数据平台 · 实施文档</title>
<style>
:root{--blue:#2c65f5;--ink:#243450;--mut:#5b6b85;--line:#e5ebf5;--bg:#f5f7fb}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.7 'PingFang SC','Microsoft YaHei','Noto Sans SC',system-ui,sans-serif}
a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}
.wrap{display:flex;min-height:100vh}
nav{width:270px;flex:none;background:#fff;border-right:1px solid var(--line);padding:16px 10px;position:sticky;top:0;height:100vh;overflow:auto}
.brand{display:flex;align-items:center;gap:8px;padding:4px 10px 12px}
.brand b{width:26px;height:26px;border-radius:7px;background:var(--blue);color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:14px}
.brand span{font-weight:700;font-size:15px}
.project{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 12px}
.project a,.project button{color:#1747bd;padding:6px 8px;font-size:13px}
.project button{width:auto;justify-content:center}
#contents{display:none}
.doc{overflow-wrap:anywhere}
nav input{width:100%;height:32px;border:1px solid #dce4f3;border-radius:6px;padding:0 10px;font:inherit;font-size:13px;margin:0 0 6px}
nav h3{margin:14px 10px 4px;font-size:11px;font-weight:600;color:var(--mut)}
nav button{display:flex;justify-content:space-between;align-items:center;gap:6px;width:100%;border:0;background:none;padding:6px 10px;border-radius:6px;font:inherit;font-size:13px;color:#435370;text-align:left;cursor:pointer}
nav button:hover{background:#f1f4fa}nav button.on{background:#eef2ff;color:var(--blue);font-weight:600}
nav button small{font-size:11px;color:var(--mut);font-weight:400;flex:none}
main{flex:1;min-width:0;padding:24px 32px 60px}
.home h1{margin:0 0 4px;font-size:22px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;margin:18px 0}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px;display:flex;flex-direction:column;gap:6px}
.card h2{margin:0;font-size:15px}.card p{margin:0;color:var(--mut);font-size:13px}
.card .go{margin-top:auto;display:flex;gap:10px;flex-wrap:wrap;font-size:13px}
.doc{background:#fff;border:1px solid var(--line);border-radius:10px;padding:24px 32px;max-width:1100px}
.bar{display:flex;justify-content:space-between;align-items:center;gap:10px;margin:0 0 12px;max-width:1100px;font-size:12px;color:var(--mut)}
.doc h1{font-size:22px;margin:0 0 12px}.doc h2{font-size:18px;margin:28px 0 10px;padding-top:10px;border-top:1px solid #eef2f8}.doc h3{font-size:15px;margin:20px 0 8px}.doc h4{font-size:14px;margin:16px 0 6px}
.doc table{border-collapse:separate;border-spacing:0;width:100%;margin:10px 0;font-size:13px;display:block;overflow-x:auto}
.doc th,.doc td{border-bottom:1px solid #eef2f8;padding:7px 10px;text-align:left;vertical-align:top}
.doc th{background:#f7f9fd;color:var(--mut);font-weight:600;white-space:nowrap}
.doc code{background:#f1f4fa;border-radius:4px;padding:1px 5px;font:12px Consolas,monospace}
.doc pre{background:#f7f9fd;border:1px solid #eef2f8;border-radius:8px;padding:12px 14px;overflow-x:auto}
.doc pre code{background:none;padding:0;font-size:12px;line-height:1.6}
.doc blockquote{margin:10px 0;padding:6px 14px;border-left:3px solid #dce4f3;color:var(--mut);background:#fafbfe}
.doc hr{border:0;border-top:1px solid var(--line);margin:20px 0}
.doc ul,.doc ol{padding-left:22px}
.tag{display:inline-block;padding:0 8px;border-radius:4px;font-size:12px;line-height:20px;background:#eef2ff;color:var(--blue)}
@media(max-width:800px){
.wrap{flex-direction:column}nav{width:auto;height:auto;position:static;padding:10px;border:0;border-bottom:1px solid var(--line)}
.brand{padding:0 6px 8px}.project{margin:0;gap:2px}.project a,.project button{padding:7px 5px}
#contents{display:flex;margin-left:auto;background:#f1f5ff}
nav:has(#contents[aria-expanded=false]) #catalog{display:none}
#catalog{margin-top:8px}
main{padding:12px}.doc{padding:14px}.doc h1{font-size:19px}.bar{overflow-wrap:anywhere}.bar a{flex:none}
}
</style>
</head>
<body>
<div class="wrap">
<nav aria-label="文档目录">
<div class="brand"><b>P</b><span>票付通数据平台</span></div>
<div class="project">
<a href="../index.html">项目主页</a>
<button data-id="" class="on">方案目录</button>
<a href="__MOCK__#Main">工作台</a>
<button id="contents" aria-expanded="false" aria-controls="catalog">章节</button>
</div>
<div id="catalog">
<input type="search" id="q" placeholder="搜索文档标题" aria-label="搜索文档标题">
<div id="tree"></div>
</div>
</nav>
<main id="main"></main>
</div>
<script>
const GROUPS = __GROUPS__;
const DOCS = __DOCS__;
const esc = s => s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function inline(s) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (m, c) => { codes.push(c); return '\u0000' + (codes.length - 1) + '\u0000'; });
  s = esc(s);
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/~~([^~]+)~~/g, '<del>$1</del>');
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, h) => {
    const md = h.replace(/^\.\//, '');
    return /\.md$/.test(md) ? '<a href="#" data-link="' + esc(md) + '">' + t + '</a>' : '<a href="' + h + '" target="_blank" rel="noopener">' + t + '</a>';
  });
  return s.replace(/\u0000(\d+)\u0000/g, (m, i) => '<code>' + esc(codes[+i]) + '</code>');
}
function md(src) {
  const L = src.replace(/\r/g, '').split('\n'); let out = [], i = 0;
  while (i < L.length) {
    let l = L[i];
    if (/^```/.test(l)) { const buf = []; i++; while (i < L.length && !/^```/.test(L[i])) buf.push(L[i++]); i++; out.push('<pre><code>' + esc(buf.join('\n')) + '</code></pre>'); continue; }
    if (/^#{1,4} /.test(l)) { const n = l.match(/^#+/)[0].length; out.push('<h' + n + '>' + inline(l.slice(n + 1)) + '</h' + n + '>'); i++; continue; }
    if (/^---+\s*$/.test(l)) { out.push('<hr>'); i++; continue; }
    if (/^\s*\|/.test(l) && i + 1 < L.length && /^\s*\|?\s*:?-{2,}/.test(L[i + 1])) {
      const row = r => r.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => inline(c.trim().replace(/\\\|/g, '|')));
      const h = row(l); i += 2; const rows = [];
      while (i < L.length && /^\s*\|/.test(L[i])) rows.push(row(L[i++]));
      out.push('<table><thead><tr>' + h.map(c => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(c => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</tbody></table>'); continue;
    }
    if (/^>\s?/.test(l)) { const buf = []; while (i < L.length && /^>\s?/.test(L[i])) buf.push(inline(L[i++].replace(/^>\s?/, ''))); out.push('<blockquote>' + buf.join('<br>') + '</blockquote>'); continue; }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) {
      const ordered = /^\s*\d+\./.test(l); const buf = [];
      while (i < L.length && /^\s*([-*]|\d+\.)\s+/.test(L[i])) { let item = L[i++].replace(/^\s*([-*]|\d+\.)\s+/, ''); while (i < L.length && /^\s{2,}\S/.test(L[i]) && !/^\s*([-*]|\d+\.)\s+/.test(L[i])) item += ' ' + L[i++].trim(); buf.push('<li>' + inline(item) + '</li>'); }
      out.push((ordered ? '<ol>' : '<ul>') + buf.join('') + (ordered ? '</ol>' : '</ul>')); continue;
    }
    if (!l.trim()) { i++; continue; }
    const buf = [inline(L[i++])]; while (i < L.length && L[i].trim() && !/^(#{1,4} |```|>|\s*\||\s*([-*]|\d+\.)\s+|---+\s*$)/.test(L[i])) buf.push(inline(L[i++]));
    out.push('<p>' + buf.join('<br>') + '</p>');
  }
  return out.join('\n');
}
const main = document.getElementById('main');
function home() {
  const count = Object.keys(DOCS).length;
  main.innerHTML = '<div class="home"><h1>实施文档</h1><div style="color:var(--mut)">PFT 票付通文旅票务数仓 · 2.0 离线改造、3.0 离线与实时、PDT / PDD / PDQ 三个核心服务 · 共 ' + count + ' 篇文档</div>' +
  '<div class="cards">' +
  card('总体方案', '需求理解、数据流架构、实施架构与流程、技术方案与里程碑、排期', [['需求理解', '01_需求理解与方案框架.md', 1], ['实施架构图', '03_实施架构与流程.html'], ['里程碑', '04_技术方案与里程碑.html'], ['排期', '05_里程碑与排期.html']]) +
  card('产品技术方案', 'PDT 标签中心、PDD 数据服务、PDQ 即席自助的最细方案', [['PDT', '产品技术方案/01_PDT标签中心.md', 1], ['PDD', '产品技术方案/02_PDD数据服务.md', 1], ['PDQ', '产品技术方案/03_PDQ即席自助.md', 1]]) +
  card('技术方案', '00 总览至 15 双版本指标与查询验收', [['总览', '技术方案/00_总览.md', 1], ['财务报表', '技术方案/06_财务报表.md', 1], ['2.0 改造', '技术方案/10_2.0离线改造.md', 1], ['查询验收', '技术方案/15_双版本指标与查询验收.md', 1]]) +
  card('UI Mock', '24 页离线交互原型，使用本机演示数据', [['打开本地原型', 'ui-mock/index.html'], ['页面清单', 'UI页面清单.md', 1], ['源文件', 'ui-mock/README.md', 1]]) +
  card('架构', '项目原有的 AI + 数据平台总体架构图', [['总体架构图', '../architecture/AI＋数据平台_总体架构图.html']]) +
  '</div><div class="doc">' + (DOCS['README.md'] ? md(DOCS['README.md']) : '') + '</div></div>';
  bindLinks();
}
function card(t, p, links) {
  return '<div class="card"><h2>' + t + '</h2><p>' + p + '</p><div class="go">' + links.map(l => l[2] ? '<a href="#" data-link="' + l[1] + '">' + l[0] + '</a>' : '<a href="' + encodeURI(l[1]).replace(/%23/g, '#') + '" target="_blank" rel="noopener">' + l[0] + ' ↗</a>').join('') + '</div></div>';
}
const contents = document.getElementById('contents');
contents.onclick = () => contents.setAttribute('aria-expanded', contents.getAttribute('aria-expanded') !== 'true');
function show(id) {
  if (id && !Object.hasOwn(DOCS, id)) { window.open(encodeURI(id), '_blank', 'noopener'); return; }
  const hash = id ? '#' + encodeURIComponent(id) : '';
  if (location.hash !== hash) location.hash = hash;
  else render(id);
}
function render(id) {
  contents.setAttribute('aria-expanded', 'false');
  document.querySelectorAll('nav [data-id]').forEach(b => b.classList.toggle('on', b.dataset.id === id));
  if (!id) { home(); window.scrollTo(0, 0); return; }
  main.innerHTML = '<div class="bar"><span><span class="tag">MD</span> ' + esc(id) + '</span><a href="' + encodeURI(id) + '" target="_blank" rel="noopener">打开原文件 ↗</a></div><div class="doc">' + md(DOCS[id]) + '</div>';
  bindLinks(id); window.scrollTo(0, 0);
}
function bindLinks(from) {
  if (from === 'ui-mock/README.md') {
    main.querySelectorAll('a[href^="index.html"]').forEach(a => a.setAttribute('href', 'ui-mock/' + a.getAttribute('href')));
  }
  main.querySelectorAll('[data-link]').forEach(a => a.onclick = e => {
    e.preventDefault(); let t = a.dataset.link;
    if (from && from.indexOf('/') > 0 && !(t in DOCS)) { const base = from.slice(0, from.lastIndexOf('/') + 1); const parts = (base + t).split('/'); const st = []; parts.forEach(p => p === '..' ? st.pop() : st.push(p)); t = st.join('/'); }
    show(t);
  });
}
function tree(filter) {
  const f = (filter || '').trim();
  document.getElementById('tree').innerHTML = GROUPS.map(g => {
    const items = g.items.filter(x => !f || (x.label + x.file).indexOf(f) >= 0);
    if (!items.length) return '';
    return '<h3>' + g.name + '</h3>' + items.map(x => '<button data-id="' + esc(x.id) + '">' + esc(x.label) + (x.kind === 'html' ? '<small>页面 ↗</small>' : '') + '</button>').join('');
  }).join('') + '<h3>架构</h3><button data-url="../architecture/AI＋数据平台_总体架构图.html">总体架构图<small>↗</small></button>';
  document.querySelectorAll('nav [data-id], nav [data-url]').forEach(b => b.onclick = () => b.dataset.url ? window.open(b.dataset.url, '_blank') : show(b.dataset.id));
}
document.getElementById('q').oninput = e => tree(e.target.value);
tree();
function route() {
  let id = '';
  try { id = decodeURIComponent(location.hash.slice(1)); } catch { /* 无效锚点回到目录 */ }
  render(Object.hasOwn(DOCS, id) ? id : '');
}
window.addEventListener('hashchange', route);
route();
</script>
</body>
</html>
'''


def main():
    groups, docs = collect()
    html = (HTML.replace('__GROUPS__', json.dumps(groups, ensure_ascii=False))
                .replace('__DOCS__', json.dumps(docs, ensure_ascii=False).replace('</', '<\\/'))
                .replace('__MOCK__', MOCK_URL))
    out = os.path.join(HERE, 'index.html')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(html)
    n = sum(len(g['items']) for g in groups)
    print(f'index.html 已生成：{n} 个条目，{len(docs)} 篇 MD 打包')


if __name__ == '__main__':
    main()
