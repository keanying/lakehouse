# [INPUT]: 已生成的画布页、导航和 runtime.js。
# [OUTPUT]: 独立的 ui-mock/index.html。
# [POS]: 复用画布模板和逻辑，双击可预览。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
import json
import re


def bundle(root, nav):
    out = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           '<title>票付通 · 交互原型</title><body><div id="app"></div><script>',
           (root / 'src/runtime.js').read_text(encoding='utf-8')]
    for _, group in nav:
        for name, label in group:
            raw = (root / 'pages' / (name + '.dc.html')).read_text(encoding='utf-8')
            template = raw.split('<x-dc>')[1].split('</x-dc>')[0]
            # HTML 表格只允许 template 作为循环容器。
            template = re.sub(r'<sc-(if|for) ', r'<template data-op="\1" ', template)
            template = re.sub(r'</sc-(if|for)>', '</template>', template)
            script = raw.split('<script type="text/x-dc"')[1].split('>', 1)[1].split('</script>')[0]
            data = json.dumps([label, template], ensure_ascii=False).replace('<', r'\u003c')
            out.append(f'views.{name} = [...{data}, {script.strip()}];')
    out.append('start();</script></body></html>')
    (root / 'index.html').write_text('\n'.join(out), encoding='utf-8')
