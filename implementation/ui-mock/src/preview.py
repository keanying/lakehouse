# [INPUT]: 已生成的画布页、导航和 runtime.js。
# [OUTPUT]: 包含实施方案和方案导航的 ui-mock/index.html。
# [POS]: 仅离线预览加入仓库内的相对链接。画布保留产品导航。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
import json
import re


PLANS = {
    'Pdq': '03_PDQ即席自助.md',
    'Pdt': '01_PDT标签中心.md',
    'Pdd': '02_PDD数据服务.md',
}


def project_links(template, name):
    home = '<a href="../../index.html">项目主页</a>'
    if name == 'Main':
        links = (home + '<a href="../index.html">实施方案</a>'
                 '<a href="../../3.0/dist/index.html">3.0 字典</a>'
                 '<a href="../../2.0/dist/index.html">2.0 字典</a>')
        marker = '<div class="actions">'
        addition = f'<nav class="project-links" aria-label="项目导航">{links}</nav>'
    else:
        plan = PLANS[name[:3]]
        links = home + f'<a href="../index.html">实施方案</a><a href="../index.html#产品技术方案/{plan}">{name[:3].upper()} 方案</a>'
        marker = '<summary>菜单</summary>'
        addition = f'<div class="project-links">{links}</div>'
    if marker not in template:
        raise ValueError(f'{name} 缺少项目导航插入点')
    return template.replace(marker, marker + addition, 1)


def bundle(root, nav):
    out = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           '<style>'
           '.project-links{display:flex;align-items:center;flex-wrap:wrap;gap:4px 12px}'
           '.shell .project-links a{color:#1747bd;text-decoration:none;font-size:13px;padding:7px 2px}'
           '.shell .project-links a:hover{text-decoration:underline}'
           '.nav .project-links{margin:8px 6px;padding-bottom:7px;border-bottom:1px solid #e3eaf4}'
           '.actions .project-links{margin-right:10px}'
           '@media(max-width:560px){'
           '.shell main>header:has(.project-links){display:grid;grid-template-columns:1fr auto;row-gap:4px}'
           '.actions:has(.project-links){display:contents}'
           '.actions .project-links{grid-area:2/1/3/3;justify-content:space-between;gap:2px;margin:0}'
           '.actions .project-links+.btn{grid-area:1/2}}'
           '</style>'
           '<title>票付通 · 交互原型</title><body><div id="app"></div><script>',
           (root / 'src/runtime.js').read_text(encoding='utf-8')]
    for _, group in nav:
        for name, label in group:
            raw = (root / 'pages' / (name + '.dc.html')).read_text(encoding='utf-8')
            template = raw.split('<x-dc>')[1].split('</x-dc>')[0]
            template = project_links(template, name)
            # HTML 表格只允许 template 作为循环容器。
            template = re.sub(r'<sc-(if|for) ', r'<template data-op="\1" ', template)
            template = re.sub(r'</sc-(if|for)>', '</template>', template)
            script = raw.split('<script type="text/x-dc"')[1].split('>', 1)[1].split('</script>')[0]
            data = json.dumps([label, template], ensure_ascii=False).replace('<', r'\u003c')
            out.append(f'views.{name} = [...{data}, {script.strip()}];')
    out.append('start();</script></body></html>')
    (root / 'index.html').write_text('\n'.join(out), encoding='utf-8')
