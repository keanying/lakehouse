# [INPUT]: build2.NAV 与已生成的画布页面。
# [OUTPUT]: pages/canvas.json 的看板顺序和坐标。
# [POS]: 画布导出入口，与离线预览共享导航。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
import json, os, sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from build2 import NAV
P=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'pages')
W,H,GX=1440,1080,80
boards={}; order=[]; notes={}
rows=[]  # (title, files)
rows.append((None,[('Main','总览')]))
for g,items in NAV[1:]:
    short=g.split()[0]
    if len(items)>6:
        rows.append((g,items[:6])); rows.append((None,items[6:]))
    else: rows.append((g,items))
y=0; ti=0
for title,items in rows:
    if title:
        y+=300; ti+=1
        notes[f't{ti}']={"x":0,"y":y-300,"text":title,"kind":"title1","maxW":6*(W+GX)-GX}
    hh=H
    for i,(f,label) in enumerate(items):
        fn=f+'.dc.html'
        if not os.path.exists(f'{P}/{fn}'): continue
        grp=title or (rows[rows.index((title,items))-1][0] if title is None and f!='Main' else '')
        svc={'Pdq':'PDQ','Pdt':'PDT','Pdd':'PDD'}.get(f[:3],'')
        boards[fn]={"x":i*(W+GX),"y":y,"w":W,"h":H,"title":(svc+' · '+label) if svc else label,"expand":"fill","is_interactive":True}
        order.append(fn)
    y+=H+120
c={"v":3,"createdOnFiles":{"v":1,"at":"2026-12-20T10:18:12Z"},"title":"PDT PDD PDQ 页面 Mock","launch":{"view":"canvas"},"pages":[],"boards":boards,"order":order,"notes":notes,"designSystems":[]}
json.dump(c,open(f'{P}/canvas.json','w',encoding='utf-8'),ensure_ascii=False,indent=0)
print(len(boards), [ (k,v['x'],v['y']) for k,v in list(boards.items())[:3]], notes)
