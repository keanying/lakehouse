#!/usr/bin/env python3
# [INPUT]: 实施方案 Markdown、HTML 图、原型和双版本数仓字典。
# [OUTPUT]: 实施方案阅读器：首页给出阅读顺序，左侧目录读全部方案；正文首个单行表转信息条、开头引用收进「!」、按节分页（节标签、小节较多时再按小节切换、上一节 / 下一节）、长表折叠；UTF-8 原文视图和下载；按需加载本地 Mermaid。
# [POS]: 项目总入口（../index.html）之下的方案层。服务卡片与数仓入口只放总入口，这里不重复。用文档路径定位正文。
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
    ('开发手册', '开发手册', r'.*'),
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

.home{max-width:1100px;margin:auto}
.home h1,.home h2,.home p{margin:0}
.home h1{font-size:clamp(22px,2.2vw,30px);letter-spacing:.02em}
.home h2{font-size:17px}
.home p{color:var(--mut);font-size:13px}
.line,.go{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.line{justify-content:space-between;margin:8px 0 14px}
.primary{background:var(--blue);color:white;padding:9px 16px;border-radius:8px;font-weight:600}
.primary:hover{background:#194ecb;text-decoration:none}
.steps{list-style:none;margin:0 0 26px;padding:0;display:grid;gap:8px;counter-reset:s}
.steps li{background:#fff;border:1px solid #dfe6f2;border-radius:10px;padding:11px 18px 11px 54px;position:relative;counter-increment:s;display:grid;grid-template-columns:170px 1fr auto;gap:4px 16px;align-items:center}
.steps li p{margin:0}.steps li .go{margin:0!important;justify-content:flex-end}
@media(max-width:900px){.steps li{grid-template-columns:1fr}.steps li .go{justify-content:flex-start}}
.steps li::before{content:counter(s);position:absolute;left:16px;top:calc(50% - 13px);width:26px;height:26px;border-radius:50%;background:#eef3ff;color:var(--blue);font-weight:700;font-size:13px;display:flex;align-items:center;justify-content:center}
.steps h2{font-size:15px}
.steps .go{font-size:13px;gap:4px 16px;margin-top:4px}
.needs{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px;margin:0 0 26px}
.need{background:#fff;border:1px solid #dfe6f2;border-radius:12px;padding:12px 16px}
.need h2{font-size:14.5px}.need p{margin:2px 0 6px}.need .go{font-size:12.5px;gap:4px 12px}
.need .ms{font-size:11px;color:#b25e00;background:#fff4e5;border-radius:4px;padding:0 6px;margin-left:6px;font-weight:400}
.more{display:flex;flex-wrap:wrap;gap:8px}
.more a{background:#fff;border:1px solid #dfe6f2;border-radius:8px;padding:7px 14px;font-size:13px}
.home .doc{max-width:none}
.brand svg{width:32px;height:32px;border-radius:9px;background:linear-gradient(145deg,#568aff,#1749c5);padding:7px;color:#fff;flex:none}
nav h3{font-size:12px;color:#495c7a;margin-top:20px}
nav input{height:38px;border-radius:8px;background:#f6f8fc}
nav button.on{box-shadow:inset 3px 0 var(--blue)}
.bar{flex-wrap:wrap}
@media(max-width:620px){.line{gap:8px}.steps li{padding-left:50px}.steps li::before{left:14px}}
.doc{background:#fff;border:1px solid var(--line);border-radius:10px;padding:28px 36px;max-width:1100px;min-width:0;flex:1}
.reader{display:flex;gap:20px;align-items:flex-start;max-width:1340px}
.toc{position:sticky;top:20px;width:210px;flex:none;max-height:calc(100vh - 40px);overflow:auto;font-size:13px;padding:4px 0}
.toc b{display:block;font-size:12px;color:var(--mut);margin:0 0 6px 12px}
.toc button{display:block;width:100%;text-align:left;border:0;background:none;padding:4px 12px;border-left:2px solid var(--line);color:#4a5b78;cursor:pointer;font:inherit;line-height:1.5}
.toc button.sub{padding-left:24px;font-size:12px;color:var(--mut)}
.toc button:hover{color:var(--blue)}.toc button.on{border-left-color:var(--blue);color:var(--blue);font-weight:600}
.doc .title{display:flex;align-items:center;gap:8px;margin:0 0 10px}.doc .title h1{margin:0}
.tip{width:20px;height:20px;border-radius:50%;border:1.5px solid #9aa8bf;background:#fff;color:#7a879c;font:700 12px/16px sans-serif;cursor:pointer;flex:none;padding:0}
.tip[aria-expanded=true]{border-color:var(--blue);color:var(--blue)}
.tipbox{background:#f7f9fd;border:1px solid var(--line);border-radius:8px;padding:8px 12px;font-size:13px;color:var(--mut);margin:0 0 12px}
.meta{display:flex;flex-wrap:wrap;gap:6px 8px;margin:0 0 8px}
.meta span{background:#f3f6fb;border-radius:6px;padding:3px 10px;font-size:12.5px;color:var(--ink)}
.meta em{font-style:normal;color:var(--mut);margin-right:6px}
.tbl{overflow-x:auto;margin:10px 0}
.secnav{display:flex;flex-wrap:wrap;gap:4px;margin:14px 0 0;padding:0 0 0;border-bottom:1px solid var(--line)}
.secnav button{border:0;background:none;padding:8px 10px;font:inherit;font-size:13.5px;color:var(--mut);cursor:pointer;border-bottom:2px solid transparent;margin-bottom:-1px}
.secnav button:hover{color:var(--blue)}.secnav button.on{color:var(--blue);border-bottom-color:var(--blue);font-weight:600}
.doc .sec{display:none}.doc .sec.on{display:block}
.doc .sec>h2:first-child{border-top:0;margin-top:22px;padding-top:0}
.subnav{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 14px}
.subnav button{border:1px solid var(--line);background:#fff;border-radius:16px;padding:3px 12px;font:inherit;font-size:12.5px;color:#4a5b78;cursor:pointer}
.subnav button.on{background:#eef3ff;border-color:#c9d8fb;color:var(--blue);font-weight:600}
.doc .sub{display:none}.doc .sub.on{display:block}.doc .sub>h3:first-child{margin-top:4px}
.pager{display:flex;justify-content:space-between;gap:10px;margin:28px 0 0;padding-top:14px;border-top:1px solid #eef2f8}
.pager button{border:1px solid var(--line);background:#fff;border-radius:8px;padding:7px 14px;font:inherit;font-size:13px;color:var(--blue);cursor:pointer;max-width:48%;text-align:left}
.pager button:disabled{visibility:hidden}
.more-rows{border:0;background:none;color:var(--blue);cursor:pointer;font:inherit;font-size:13px;padding:4px 10px}
@media(max-width:1279px){.toc{display:none}}
.bar{display:flex;justify-content:space-between;align-items:center;gap:10px;margin:0 0 12px;max-width:1100px;font-size:12px;color:var(--mut)}
.doc h1{font-size:22px;margin:0 0 12px}.doc h2{font-size:18px;margin:36px 0 12px;padding-top:18px;border-top:1px solid #eef2f8;scroll-margin-top:16px}.doc h3{scroll-margin-top:16px}.doc h3{font-size:15px;margin:20px 0 8px}.doc h4{font-size:14px;margin:16px 0 6px}
.doc table{border-collapse:separate;border-spacing:0;width:100%;margin:0;font-size:13px}
.doc tr.fold{display:none}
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
.doc hr{display:none}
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
<div class="brand"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="4" y="10" width="3.4" height="10" rx="1.7"/><rect x="10.3" y="4" width="3.4" height="16" rx="1.7"/><rect x="16.6" y="12" width="3.4" height="8" rx="1.7"/></svg><span>票付通数据平台</span></div>
<div class="project">
<a href="../index.html">项目主页</a>
<button data-id="" class="on">实施方案</button>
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
const PROTOS = {
  '技术方案/07_PDT标签中心.md': ['标签中心', 'PdtMetrics'],
  '技术方案/08_PDD数据服务.md': ['数据服务', 'PddApis'],
  '技术方案/09_PDQ即席自助.md': ['即席自助', 'PdqHome'],
  '开发手册/07_PDT开发手册.md': ['标签中心', 'PdtMetrics'],
  '开发手册/08_PDD开发手册.md': ['数据服务', 'PddApis'],
  '开发手册/09_PDQ开发手册.md': ['即席自助', 'PdqHome']
};
const HANDBOOK = {
  '技术方案/07_PDT标签中心.md': '开发手册/07_PDT开发手册.md',
  '技术方案/08_PDD数据服务.md': '开发手册/08_PDD开发手册.md',
  '技术方案/09_PDQ即席自助.md': '开发手册/09_PDQ开发手册.md'
};
const needs = [
  ['财务报表', 'M2 年前', '5 张报表年前在 3.0 试运行', [['方案', '技术方案/06_财务报表.md', 1]]],
  ['实时计算', 'M3', '订单、核销、资金分钟级可见', [['实时数仓', '技术方案/04_3.0实时数仓.md', 1], ['服务层', '技术方案/05_StarRocks服务层.md', 1]]],
  ['即席分析', 'M3', '业务自己按指标、周期、维度查，或写 SQL', [['PDQ', '技术方案/09_PDQ即席自助.md', 1], ['PDD', '技术方案/08_PDD数据服务.md', 1]]],
  ['自定义指标', 'M6', '一处定义口径，处处一致；业务自组派生指标', [['PDT', '技术方案/07_PDT标签中心.md', 1]]],
  ['开放查询', 'M8', '业务系统经数据服务 API 取数，全程鉴权', [['PDD', '技术方案/08_PDD数据服务.md', 1], ['PDS', '技术方案/11_PDS权限.md', 1]]],
  ['3.0 离线 + 实时 0→1', 'M3', '3.0 全量分层与服务层上线', [['离线', '技术方案/03_3.0离线数仓.md', 1], ['采集', '技术方案/02_数据集成.md', 1]]],
  ['2.0 离线改造', 'M7 · M8', '并行、对数、切换、旧任务下线', [['方案', '技术方案/10_2.0离线改造.md', 1]]],
  ['3.0 数据应用', 'M8', 'BI 与 3.0 产品报表统一从服务层取数', [['方案', '技术方案/12_BI与3.0产品报表.md', 1]]]
];
const steps = [
  ['需求理解与方案框架', '需求拆解、模块边界与待确认事项', [['阅读', '01_需求理解与方案框架.md', 1]]],
  ['数据流架构', '2.0 改造、3.0 离线与实时汇入统一服务层', [['阅读', '02_数据流架构.md', 1]]],
  ['实施架构与流程', '部署、日常运行、研发上线与阶段输出', [['打开图', '03_实施架构与流程.html']]],
  ['数据底座方案', '环境、采集、3.0 离线与实时、服务层、财务报表、2.0 改造', [['总览', '技术方案/00_总览.md', 1], ['3.0 离线', '技术方案/03_3.0离线数仓.md', 1], ['服务层', '技术方案/05_StarRocks服务层.md', 1], ['财务报表', '技术方案/06_财务报表.md', 1], ['2.0 改造', '技术方案/10_2.0离线改造.md', 1]]],
  ['核心服务方案', 'PDT、PDD、PDQ、PDS 的功能、数据模型、接口与上线计划', [['PDT 标签中心', '技术方案/07_PDT标签中心.md', 1], ['PDD 数据服务', '技术方案/08_PDD数据服务.md', 1], ['PDQ 即席自助', '技术方案/09_PDQ即席自助.md', 1], ['PDS 权限', '技术方案/11_PDS权限.md', 1]]],
  ['开发手册', '开工准备、建表、接口、任务卡与测试用例，拿到就能开工', [['PDT', '开发手册/07_PDT开发手册.md', 1], ['PDD', '开发手册/08_PDD开发手册.md', 1], ['PDQ', '开发手册/09_PDQ开发手册.md', 1]]],
  ['里程碑与排期', '里程碑门禁、任务分解、三人容量与关键路径', [['技术方案与里程碑', '04_技术方案与里程碑.html'], ['里程碑与排期', '05_里程碑与排期.html'], ['任务分解', '04_技术方案与里程碑.md', 1], ['审查意见', '06_方案审查意见.md', 1]]],
  ['验收与演示', '双版本指标与查询验收、原型闭环演示路线', [['查询验收', '技术方案/15_双版本指标与查询验收.md', 1], ['页面清单', 'UI页面清单.md', 1], ['打开原型', '__MOCK__#Main']]]
];
function link(l) {
  return l[2] ? '<a href="#" data-link="' + l[1] + '">' + l[0] + '</a>' : '<a href="' + encodeURI(l[1]).replace(/%23/g, '#') + '" target="_blank" rel="noopener">' + l[0] + ' ↗</a>';
}
function home() {
  const count = GROUPS.reduce((sum, group) => sum + group.items.length, 0);
  main.innerHTML = `<div class="home"><div class="line"><div><h1>实施方案</h1>
    <p>票付通文旅票务数仓 · ${count} 篇方案与图表，左侧目录可直接阅读</p></div>
    <a class="primary" href="__MOCK__#Main">打开工作台 →</a></div>
    <div class="line"><h2>需求与方案</h2></div>
    <div class="needs">${needs.map(([t, m, p, links]) => '<div class="need"><h2>' + t + '<span class="ms">' + m + '</span></h2><p>' + p + '</p><div class="go">' + links.map(link).join('') + '</div></div>').join('')}</div>
    <div class="line"><h2>阅读顺序</h2></div>
    <ol class="steps">${steps.map(([t, p, links]) => '<li><h2>' + t + '</h2><p>' + p + '</p><div class="go">' + links.map(link).join('') + '</div></li>').join('')}</ol>
    <div class="line"><h2>字典与架构</h2></div>
    <div class="more">${[['3.0 数仓字典', '../3.0/dist/index.html'], ['2.0 数仓字典', '../2.0/dist/index.html'], ['总体架构图', '../architecture/AI＋数据平台_总体架构图.html']].map(link).join('')}</div></div>`;
  bindLinks();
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
  window.onscroll = null;
  contents.setAttribute('aria-expanded', 'false');
  highlight(id);
  if (!id) { home(); window.scrollTo(0, 0); return; }
  const path = encodeURIComponent(id);
  const actions = source
    ? `<a href="#${path}">返回阅读</a><a class="download">下载 Markdown</a>`
    : `<a href="#source/${path}">查看原文</a><a href="#${path}" target="_blank" rel="noopener">新窗口阅读 ↗</a>`;
  main.innerHTML = `<div class="bar"><span><span class="tag">MD</span> ${esc(id)}</span><span class="actions">${actions}</span></div><div class="reader"><div class="doc"></div></div>`;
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
  polish(doc);
  const entry = PROTOS[id];
  if (HANDBOOK[id]) main.querySelector('.actions').insertAdjacentHTML('beforeend', `<a href="#${encodeURIComponent(HANDBOOK[id])}">开发手册 →</a>`);
  if (entry) main.querySelector('.actions').insertAdjacentHTML('beforeend', `<a class="primary" href="__MOCK__#${entry[1]}">进入${entry[0]}原型 →</a>`);
  renderDiagrams();
  bindLinks(id); window.scrollTo(0, 0);
}
// ---- 阅读排版：信息条、「!」说明、本页目录、长表折叠 ----
function polish(doc) {
  const h1 = doc.querySelector('h1');
  doc.querySelectorAll('hr').forEach(x => x.remove());
  doc.querySelectorAll('table').forEach(t => {
    const box = document.createElement('div'); box.className = 'tbl'; t.before(box); box.append(t);
    const rows = [...t.querySelectorAll('tbody tr')];
    if (rows.length > 12) {
      rows.slice(8).forEach(r => r.classList.add('fold'));
      const b = document.createElement('button'); b.className = 'more-rows';
      const label = open => b.textContent = open ? '收起' : `展开全部 ${rows.length} 行`;
      label(false);
      b.onclick = () => { const open = !rows[8].classList.contains('fold'); rows.slice(8).forEach(r => r.classList.toggle('fold', open)); label(!open); };
      box.after(b);
    }
  });
  if (h1) {
    const head = document.createElement('div'); head.className = 'title'; h1.before(head); head.append(h1);
    let el = head.nextElementSibling;
    const tips = [];
    while (el && el.tagName !== 'H2') {
      const next = el.nextElementSibling;
      const t = el.classList.contains('tbl') && el.querySelector('table');
      if (t && t.tBodies[0] && t.tBodies[0].rows.length === 1 && !doc.querySelector('.meta')) {
        const keys = [...t.tHead.rows[0].cells].map(c => c.innerHTML);
        const vals = [...t.tBodies[0].rows[0].cells].map(c => c.innerHTML);
        const meta = document.createElement('div'); meta.className = 'meta';
        const MAIN = ['负责', '时间', '里程碑'];
        meta.innerHTML = keys.map((k, i) => MAIN.includes(k) && vals[i] && vals[i] !== '—' ? `<span><em>${k}</em>${vals[i]}</span>` : '').join('');
        const rest = keys.map((k, i) => !MAIN.includes(k) && vals[i] && vals[i] !== '—' ? `${k}：${vals[i]}` : '').filter(Boolean);
        if (rest.length) tips.unshift(rest.join(' · '));
        el.replaceWith(meta);
      } else if (el.tagName === 'BLOCKQUOTE') { tips.push(el.innerHTML); el.remove(); }
      el = next;
    }
    if (tips.length) {
      const b = document.createElement('button'); b.className = 'tip'; b.textContent = '!'; b.title = '说明'; b.setAttribute('aria-expanded', 'false');
      const box = document.createElement('div'); box.className = 'tipbox'; box.hidden = true; box.innerHTML = tips.join('<br>');
      b.onclick = () => { box.hidden = !box.hidden; b.setAttribute('aria-expanded', String(!box.hidden)); };
      head.append(b); head.after(box);
    }
  }
  const h2s = [...doc.querySelectorAll(':scope > h2')];
  if (h2s.length < 3 || doc.querySelector('.diagram-source')) return;
  // 一次只显示一节：顶部节标签，右侧本节小标题，底部上一节 / 下一节
  const secs = h2s.map(h => {
    const sec = document.createElement('section'); sec.className = 'sec'; h.before(sec);
    let el = h; while (el && !(el !== h && el.tagName === 'H2')) { const n = el.nextElementSibling; sec.append(el); el = n && n.tagName === 'SECTION' ? null : n; }
    return sec;
  });
  const nav = document.createElement('div'); nav.className = 'secnav';
  secs[0].before(nav);
  const toc = document.createElement('aside');  // 不再显示右侧目录，节与小节都用标签切换
  const tabs = h2s.map((h, i) => { const b = document.createElement('button'); b.textContent = h.textContent.replace(/（.*?）/g, ''); b.onclick = () => open(i, true); nav.append(b); return b; });
  // 小节较多的节再按小节分页，一次只看一个小节
  secs.forEach(sec => {
    const h3s = [...sec.querySelectorAll(':scope > h3')];
    if (h3s.length < 4) return;
    const subs = h3s.map(h => {
      const box = document.createElement('div'); box.className = 'sub'; h.before(box);
      let el = h; while (el && !(el !== h && (el.tagName === 'H3' || el.tagName === 'DIV' && el.classList.contains('sub')))) { const n = el.nextElementSibling; box.append(el); el = n; }
      return box;
    });
    const nav = document.createElement('div'); nav.className = 'subnav'; subs[0].before(nav);
    const pills = h3s.map((h, i) => { const b = document.createElement('button'); b.textContent = h.textContent.replace(/（.*?）/g, ''); b.onclick = () => show(i); nav.append(b); return b; });
    const show = i => { subs.forEach((x, k) => x.classList.toggle('on', k === i)); pills.forEach((x, k) => x.classList.toggle('on', k === i)); };
    show(0);
    sec.dataset.paged = '1';
  });
  secs.forEach((sec, i) => {
    const pg = document.createElement('div'); pg.className = 'pager';
    const prev = document.createElement('button'), next = document.createElement('button');
    prev.textContent = i ? '← ' + h2s[i - 1].textContent : ''; prev.disabled = !i; prev.onclick = () => open(i - 1, true);
    next.textContent = i < secs.length - 1 ? h2s[i + 1].textContent + ' →' : ''; next.disabled = i === secs.length - 1; next.onclick = () => open(i + 1, true);
    pg.append(prev, next); sec.append(pg);
  });
  function open(i, scroll) {
    secs.forEach((x, k) => x.classList.toggle('on', k === i));
    tabs.forEach((x, k) => x.classList.toggle('on', k === i));
    const subs = secs[i].dataset.paged ? [] : [...secs[i].querySelectorAll('h3')];
    toc.innerHTML = subs.length > 1 ? '<b>本节</b>' : '';
    const buttons = subs.length > 1 ? subs.map(h => { const b = document.createElement('button'); b.textContent = h.textContent; b.onclick = () => h.scrollIntoView({behavior: 'smooth'}); toc.append(b); return b; }) : [];
    window.onscroll = buttons.length ? () => { let k = 0; subs.forEach((h, j) => { if (h.getBoundingClientRect().top < 120) k = j; }); buttons.forEach((b, j) => b.classList.toggle('on', j === k)); } : null;
    if (window.onscroll) window.onscroll();
    if (scroll) nav.scrollIntoView({block: 'start'});
  }
  open(0, false);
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
