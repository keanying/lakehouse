#!/usr/bin/env python3
# [INPUT]: 实施方案 Markdown、HTML 图、原型和双版本数仓字典。
# [OUTPUT]: 实施方案离线索引、UTF-8 原文视图和下载。按需加载本地 Mermaid 渲染流程图。
# [POS]: 连接产品原型、数仓建设方案和双版本字典。用文档路径定位正文。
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
                if os.path.isfile(full[:-3] + '.html'):
                    continue
                items.append({'id': rel, 'label': title_of(full, name), 'file': name, 'kind': 'md'})
            elif name.endswith('.html') and name != 'index.html':
                items.append({'id': rel, 'label': os.path.splitext(name)[0].split('_', 1)[-1], 'file': name, 'kind': 'html'})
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
<!--
[INPUT]: build_index.py 内嵌的方案与本地 mermaid.min.js。
[OUTPUT]: 同名方案优先展示 HTML。支持离线阅读、原文下载和架构图缩放。
[POS]: 实施方案入口。修改生成器后重新构建。
[PROTOCOL]: Update this header on change, then check AGENTS.md
-->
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

.home{max-width:1320px;margin:auto}
.home h1,.home h2,.home p{margin:0}
.home h1{font-size:clamp(22px,2.2vw,30px);letter-spacing:.02em}
.home h2{font-size:17px}
.home p{color:var(--mut);font-size:13px}
.line,.service-title,.go{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.line{justify-content:space-between;margin:8px 0 18px}
.primary{background:var(--blue);color:white;padding:9px 16px;border-radius:8px;font-weight:600}
.primary:hover{background:#194ecb;text-decoration:none}
.services,.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-bottom:28px}
.service,.card{background:white;border:1px solid #dfe6f2;border-radius:14px;box-shadow:0 3px 8px #16376a04}
.service{padding:22px;display:flex;flex-direction:column;gap:16px;--accent:#235ade;--tint:#eaf1ff}
.service:nth-child(2){--accent:#007b70;--tint:#e2f7f2}
.service:nth-child(3){--accent:#7141c7;--tint:#f3ecff}
.service svg{width:46px;height:46px;padding:10px;border-radius:13px;color:var(--accent);background:var(--tint)}
.service-title{line-height:1.4}
.service-title small{font:bold 12px monospace;letter-spacing:.12em;color:var(--accent)}
.service-title h2{font-size:20px}
.service .go{margin-top:auto;gap:9px}
.service a{color:var(--accent);font-size:13px;font-weight:600}
.service .go a{flex:1;text-align:center;padding:8px 2px;border-radius:8px;background:var(--tint)}
.service .go a:last-child{background:var(--accent);color:white}
.service .go a:hover{text-decoration:none;filter:brightness(.94)}
.quick{display:flex;gap:8px 16px;border-top:1px solid var(--line);padding-top:14px;flex-wrap:wrap}
.quick a{font-weight:400;color:#425576}
.cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.card{padding:16px 20px;display:grid;gap:4px}
.card h2{font-size:15px}.card .go{font-size:13px;margin-top:5px}
.warehouse .go a:first-child{background:#edf3ff;padding:5px 10px;border-radius:7px;font-weight:600;color:#1747bd}
.warehouse .go a:not(:first-child){color:#425576}
.home .doc{max-width:none}
.brand b{background:linear-gradient(145deg,#568aff,#1749c5);height:32px;width:32px;border-radius:9px}
nav h3{font-size:12px;color:#495c7a;margin-top:20px}
nav input{height:38px;border-radius:8px;background:#f6f8fc}
nav button.on{box-shadow:inset 3px 0 var(--blue)}
.bar{flex-wrap:wrap}
@media(min-width:801px) and (max-width:1190px),(max-width:760px){
.services{grid-template-columns:1fr}.service{padding:16px;gap:10px}
.service .go{width:100%}
}
@media(max-width:620px){.cards{grid-template-columns:1fr}.line{gap:8px}.services{gap:12px}}
.doc{background:#fff;border:1px solid var(--line);border-radius:10px;padding:24px 32px;max-width:1100px}
.bar{display:flex;justify-content:space-between;align-items:center;gap:10px;margin:0 0 12px;max-width:1100px;font-size:12px;color:var(--mut)}
.doc h1{font-size:22px;margin:0 0 12px}.doc h2{font-size:18px;margin:28px 0 10px;padding-top:10px;border-top:1px solid #eef2f8}.doc h3{font-size:15px;margin:20px 0 8px}.doc h4{font-size:14px;margin:16px 0 6px}
.doc table{border-collapse:separate;border-spacing:0;width:100%;margin:10px 0;font-size:13px;display:block;overflow-x:auto}
.doc th,.doc td{border-bottom:1px solid #eef2f8;padding:7px 10px;text-align:left;vertical-align:top}
.doc th{background:#f7f9fd;color:var(--mut);font-weight:600;white-space:nowrap}
.doc code{background:#f1f4fa;border-radius:4px;padding:1px 5px;font:12px Consolas,monospace}
.doc pre{background:#f7f9fd;border:1px solid #eef2f8;border-radius:8px;padding:12px 14px;overflow-x:auto}
.bar .actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.doc .source{white-space:pre-wrap;overflow-wrap:anywhere;tab-size:4;font:14px/1.8 Consolas,monospace}
.doc pre code{background:none;padding:0;font-size:12px;line-height:1.6}
.diagram{margin:12px 0;border:1px solid var(--line);border-radius:10px;background:white;overflow:hidden}
.diagram-tools{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:8px 12px;background:#f7f9fd}
.diagram-tools button{background:white;border:1px solid #dae3f2;border-radius:6px;padding:4px 10px;color:#2452b0;cursor:pointer;font:inherit}
.diagram-tools button:hover{background:#eef3ff}
.diagram-view{overflow:auto;padding:12px;max-height:78vh}
.diagram-view svg{display:block;height:auto;margin:auto;max-width:none!important}
.diagram:fullscreen{display:flex;flex-direction:column;border:0;border-radius:0}
.diagram:fullscreen .diagram-view{max-height:none;flex:1}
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
  // 每层只消费同缩进、同类型的列表项。
  const marker = line => /^(\s*)([-*]|\d+\.)\s+(.*)$/.exec(line);
  function list() {
    const [, indent, first] = marker(L[i]);
    const ordered = first.endsWith('.');
    const tag = ordered ? 'ol' : 'ul';
    const start = ordered && first !== '1.' ? ' start="' + parseInt(first, 10) + '"' : '';
    let html = '<' + tag + start + '>';
    while (i < L.length) {
      const item = marker(L[i]);
      if (!item || item[1] !== indent || item[2].endsWith('.') !== ordered) break;
      i++;
      html += '<li>' + inline(item[3]);
      while (i < L.length && L[i].trim() && L[i].search(/\S/) > indent.length) {
        html += marker(L[i]) ? list() : ' ' + inline(L[i++].trim());
      }
      html += '</li>';
    }
    return html + '</' + tag + '>';
  }
  while (i < L.length) {
    let l = L[i];
    if (/^```/.test(l)) {
      const diagram = l.slice(3).trim().toLowerCase() === 'mermaid';
      const buf = []; i++;
      while (i < L.length && !/^```/.test(L[i])) buf.push(L[i++]);
      i++;
      out.push('<pre' + (diagram ? ' class="diagram-source"' : '') + '><code>' + esc(buf.join('\n')) + '</code></pre>');
      continue;
    }
    if (/^#{1,4} /.test(l)) { const n = l.match(/^#+/)[0].length; out.push('<h' + n + '>' + inline(l.slice(n + 1)) + '</h' + n + '>'); i++; continue; }
    if (/^---+\s*$/.test(l)) { out.push('<hr>'); i++; continue; }
    if (/^\s*\|/.test(l) && i + 1 < L.length && /^\s*\|?\s*:?-{2,}/.test(L[i + 1])) {
      const row = r => r.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => inline(c.trim().replace(/\\\|/g, '|')));
      const h = row(l); i += 2; const rows = [];
      while (i < L.length && /^\s*\|/.test(L[i])) rows.push(row(L[i++]));
      out.push('<table><thead><tr>' + h.map(c => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(c => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</tbody></table>'); continue;
    }
    if (/^>\s?/.test(l)) { const buf = []; while (i < L.length && /^>\s?/.test(L[i])) buf.push(inline(L[i++].replace(/^>\s?/, ''))); out.push('<blockquote>' + buf.join('<br>') + '</blockquote>'); continue; }
    if (marker(l)) { out.push(list()); continue; }
    if (!l.trim()) { i++; continue; }
    const buf = [inline(L[i++])]; while (i < L.length && L[i].trim() && !/^(#{1,4} |```|>|\s*\||\s*([-*]|\d+\.)\s+|---+\s*$)/.test(L[i])) buf.push(inline(L[i++]));
    out.push('<p>' + buf.join('<br>') + '</p>');
  }
  return out.join('\n');
}
const main = document.getElementById('main');
const services = [
  ['PDT','标签中心','01_PDT标签中心','PdtMetrics','按业务域和数据域查找模型，核对指标口径。','M3 3h10l9 9-10 10-9-9z M9 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0',[['指标目录','PdtMetrics'],['标签目录','PdtTags'],['人群圈选','PdtCrowd']]],
  ['PDD','数据服务','02_PDD数据服务','PddApis','将认证指标发布为 API，配置应用授权。','M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0 M4 6v12a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0',[['数据集','PddDatasets'],['API 管理','PddApis'],['调用统计','PddStats']]],
  ['PDQ','即席自助','03_PDQ即席自助','PdqHome','按维度查询指标，使用 SQL 或自然语言提问。','M4 3v17h17 M9 15V9m5 6V4m5 11v-4',[['指标查询','PdqMetric'],['SQL 查询','PdqSql'],['智能问数','PdqAsk']]]
];
function service([code,name,file,page,desc,path,links]) {
  return `<section class="service">
    <div class="service-title"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg>
    <div><small>${code}</small><h2>${name}</h2></div></div>
    <p>${desc}</p><div class="go"><a href="#" data-link="产品技术方案/${file}.md" aria-label="${name}方案">查看方案</a>
    <a href="__MOCK__#${page}" aria-label="${name}原型">进入原型 →</a></div>
    <div class="quick">${links.map(([label,id])=>`<a href="__MOCK__#${id}">${label}</a>`).join('')}</div></section>`;
}
function home() {
  const count = GROUPS.reduce((sum, group) => sum + group.items.length, 0);
  main.innerHTML = `<div class="home"><div class="line"><div><h1>数据平台实施中心</h1>
    <p>票付通文旅票务数仓 · ${count} 个目录条目 · 24 个原型页面</p></div>
    <a class="primary" href="__MOCK__#Main">打开工作台 →</a></div>
    <div class="services">${services.map(service).join('')}</div>
    <div class="line" id="warehouse"><h2>数仓建设</h2><a href="#" data-link="技术方案/15_双版本指标与查询验收.md">双版本指标与查询验收 →</a></div>
    <div class="cards warehouse">
      ${card('2.0 数仓建设', 'DataWorks 旧链路改造、标准化字典与切换对数', [
        ['数仓字典', '../2.0/dist/index.html'],
        ['离线改造方案', '技术方案/10_2.0离线改造.md', 1],
        ['数据流架构', '02_数据流架构.md', 1]])}
      ${card('3.0 数仓建设', '新系统离线分层、实时计算与 StarRocks 服务层', [
        ['数仓字典', '../3.0/dist/index.html'],
        ['离线数仓', '技术方案/03_3.0离线数仓.md', 1],
        ['实时数仓', '技术方案/04_3.0实时数仓.md', 1],
        ['服务层', '技术方案/05_StarRocks服务层.md', 1]])}
    </div>
    <div class="line"><h2>实施资料</h2><a href="#" data-link="UI页面清单.md">查看页面清单 →</a></div>
    <div class="cards">` +
  card('总体方案', '需求理解、数据流架构、实施架构与流程、技术方案与里程碑、排期', [['需求理解', '01_需求理解与方案框架.md', 1], ['实施架构图', '03_实施架构与流程.html'], ['里程碑', '04_技术方案与里程碑.html'], ['排期', '05_里程碑与排期.html']]) +
  card('技术方案', '00 总览至 15 双版本指标与查询验收', [['总览', '技术方案/00_总览.md', 1], ['财务报表', '技术方案/06_财务报表.md', 1], ['2.0 改造', '技术方案/10_2.0离线改造.md', 1], ['查询验收', '技术方案/15_双版本指标与查询验收.md', 1]]) +
  card('原型与演示', '24 页离线交互原型，使用本机演示数据', [['打开本地原型', 'ui-mock/index.html'], ['页面清单', 'UI页面清单.md', 1], ['源文件', 'ui-mock/README.md', 1]]) +
  card('总体架构', '查看 AI 与数据平台的总体架构图', [['总体架构图', '../architecture/AI＋数据平台_总体架构图.html']]) +
  '</div><div class="doc">' + (DOCS['README.md'] ? md(DOCS['README.md']) : '') + '</div></div>';
  bindLinks();
}
function card(t, p, links) {
  return '<div class="card"><h2>' + t + '</h2><p>' + p + '</p><div class="go">' + links.map(l => l[2] ? '<a href="#" data-link="' + l[1] + '">' + l[0] + '</a>' : '<a href="' + encodeURI(l[1]).replace(/%23/g, '#') + '" target="_blank" rel="noopener">' + l[0] + ' ↗</a>').join('') + '</div></div>';
}
const contents = document.getElementById('contents');
contents.onclick = () => contents.setAttribute('aria-expanded', contents.getAttribute('aria-expanded') !== 'true');
function show(id) {
  if (id && !Object.hasOwn(DOCS, id)) return;
  const hash = id ? '#' + encodeURIComponent(id) : '';
  if (location.hash !== hash) location.hash = hash;
  else render(id);
}
// ---- 离线图表：仅图表页加载脚本，切换文档后丢弃旧结果 ----
let diagramLib, diagramId = 0;
function loadDiagrams() {
  if (!diagramLib) diagramLib = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'mermaid.min.js';
    script.onload = () => resolve(window.mermaid);
    script.onerror = reject;
    document.head.append(script);
  }).then(lib => {
    lib.initialize({startOnLoad:false, securityLevel:'strict', theme:'base',
      themeVariables:{fontFamily:'Microsoft YaHei, sans-serif', primaryColor:'#eef4ff',
        primaryBorderColor:'#779deb', primaryTextColor:'#13294c', lineColor:'#5875a5',
        clusterBkg:'#f8faff', clusterBorder:'#c5d5f0'},
      flowchart:{useMaxWidth:false, nodeSpacing:22, rankSpacing:32, padding:10}});
    return lib;
  });
  return diagramLib;
}
async function renderDiagrams() {
  for (const source of main.querySelectorAll('.diagram-source')) {
    source.hidden = true;
    try {
      const lib = await loadDiagrams();
      if (!source.isConnected) return;
      const {svg} = await lib.render('flow-' + (++diagramId), source.textContent);
      if (!source.isConnected) return;
      const box = document.createElement('figure');
      box.className = 'diagram';
      box.innerHTML = '<div class="diagram-tools"></div><div class="diagram-view" tabindex="0" aria-label="架构图"></div>';
      const view = box.lastElementChild;
      view.innerHTML = svg;
      const graph = view.querySelector('svg');
      let zoom = 100;
      function scale(value) {
        zoom = Math.min(1200, Math.max(50, value));
        graph.style.width = zoom + '%';
        reset.textContent = zoom + '%';
      }
      function button(label, title, action) {
        const b = document.createElement('button');
        b.textContent = label; b.title = title; b.setAttribute('aria-label', title);
        b.onclick = action; box.firstElementChild.append(b);
        return b;
      }
      button('−', '缩小', () => scale(zoom - 25));
      const reset = button('100%', '适应宽度', () => scale(100));
      button('+', '放大', () => scale(zoom + 25));
      button('原始大小', '按原始尺寸显示', () => scale(Math.ceil(graph.viewBox.baseVal.width * 100 / (view.clientWidth - 24))));
      if (document.fullscreenEnabled) {
        const full = button('全屏', '切换全屏', () => document.fullscreenElement ? document.exitFullscreen() : box.requestFullscreen());
        box.onfullscreenchange = () => { full.textContent = document.fullscreenElement ? '退出全屏' : '全屏'; };
      }
      scale(100);
      source.replaceWith(box);
    } catch {
      source.hidden = false;
      source.before('图表未能渲染，以下为原始内容。');
    }
  }
}
// 使用已打包的 UTF-8 文本，避免静态服务器为 .md 猜测字符集。
let downloadUrl;
function render(id, source = false) {
  if (downloadUrl) { URL.revokeObjectURL(downloadUrl); downloadUrl = null; }
  main.dataset.id = id;
  contents.setAttribute('aria-expanded', 'false');
  highlight(id);
  if (!id) { home(); window.scrollTo(0, 0); return; }
  const path = encodeURIComponent(id);
  const actions = source
    ? `<a href="#${path}">返回阅读</a><a class="download">下载 Markdown</a>`
    : `<a href="#source/${path}">查看原文</a><a href="#${path}" target="_blank" rel="noopener">新窗口阅读 ↗</a>`;
  main.innerHTML = `<div class="bar"><span><span class="tag">MD</span> ${esc(id)}</span><span class="actions">${actions}</span></div><div class="doc"></div>`;
  const doc = main.querySelector('.doc');
  if (source) {
    const pre = document.createElement('pre');
    pre.className = 'source';
    pre.textContent = DOCS[id];
    doc.append(pre);
    const link = main.querySelector('.download');
    downloadUrl = URL.createObjectURL(new Blob([DOCS[id]], {type:'text/markdown;charset=utf-8'}));
    link.href = downloadUrl;
    link.download = id.split('/').pop();
    window.scrollTo(0, 0);
    return;
  }
  doc.innerHTML = md(DOCS[id]);
  const entry = services.find(item => id === '产品技术方案/' + item[2] + '.md');
  if (entry) main.querySelector('.actions').insertAdjacentHTML('beforeend', `<a class="primary" href="__MOCK__#${entry[3]}">进入${entry[1]}原型 →</a>`);
  renderDiagrams();
  bindLinks(id); window.scrollTo(0, 0);
}
function bindLinks(from) {
  if (from === 'ui-mock/README.md') {
    main.querySelectorAll('a[href^="index.html"]').forEach(a => a.setAttribute('href', 'ui-mock/' + a.getAttribute('href')));
  }
  main.querySelectorAll('[data-link]').forEach(a => {
    const path = (from || '').split('/').slice(0, -1);
    for (const part of a.dataset.link.split('/')) {
      if (part === '..') path.pop();
      else if (part && part !== '.') path.push(part);
    }
    a.href = '#' + encodeURIComponent(path.join('/'));
  });
}
function highlight(id) {
  document.querySelectorAll('nav [data-id]').forEach(b => b.classList.toggle('on', b.dataset.id === id));
}
function tree(filter) {
  const f = (filter || '').trim().toLowerCase();
  document.getElementById('tree').innerHTML = GROUPS.map(g => {
    const items = g.items.filter(x => !f || (x.label + x.file).toLowerCase().indexOf(f) >= 0);
    if (!items.length) return '';
    return '<h3>' + g.name + '</h3>' + items.map(x => '<button data-id="' + esc(x.id) + '">' + esc(x.label) + (x.kind === 'html' ? '<small>页面 ↗</small>' : '') + '</button>').join('');
  }).join('') + (!f || '总体架构图'.includes(f) ? '<h3>架构</h3><button data-url="../architecture/AI＋数据平台_总体架构图.html">总体架构图<small>↗</small></button>' : '');
  highlight(main.dataset.id || '');
  document.querySelectorAll('nav [data-id], nav [data-url]').forEach(b => b.onclick = () => (b.dataset.url || b.dataset.id.endsWith('.html')) ? window.open(b.dataset.url || b.dataset.id, '_blank', 'noopener') : show(b.dataset.id));
}
document.getElementById('q').oninput = e => tree(e.target.value);
tree();
function route() {
  let id = '';
  try { id = decodeURIComponent(location.hash.slice(1)); } catch { /* 无效锚点回到目录 */ }
  const source = id.startsWith('source/');
  if (source) id = id.slice(7);
  render(Object.hasOwn(DOCS, id) ? id : '', source);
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
