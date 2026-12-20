# UI Mock（PDQ / PDT / PDD）

在线画布（可交互）：https://claude.ai/artifact/8PR16KJz3uUno8UffzihGL

| 目录 | 内容 |
|---|---|
| `pages/` | 画布上的 24 个页面（`.dc.html`）和画布排布 `canvas.json`。这是设计画布格式，需要画布运行时，不能直接用浏览器打开 |
| `src/parts/` | 每页的源码：页面标题、页面样式、页面内容、交互逻辑 |
| `src/build2.py` | 把 `src/parts/*.html` 套上统一外壳（菜单、样式、共享演示状态、提示条），生成 `pages/*.dc.html` |
| `src/canvas2.py` | 生成 `pages/canvas.json`（按服务分行排布） |

重新生成：

```bash
cd src
python3 build2.py Main PdqHome PdqMetric   # 生成指定页面，或列出全部页面名
python3 canvas2.py
```

页面清单与闭环演示路线见 `../UI页面清单.md`。
