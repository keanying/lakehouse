# UI Mock（PDQ / PDT / PDD）

[打开本版原型](index.html) · 双击即可使用，数据仅保存在当前浏览器。工作台可重置。原在线画布未同步本次修改。

直接打开 [指标查询](index.html#PdqMetric)、[API 编辑](index.html#PddPublish) 或 [人群圈选](index.html#PdtCrowd)。浏览器禁用本地存储时，用本机静态服务器打开。

| 目录 | 内容 |
|---|---|
| `pages/` | 画布上的 24 个页面（`.dc.html`）和画布排布 `canvas.json`。这是设计画布格式，需要画布运行时，不能直接用浏览器打开 |
| `src/parts/` | 每页的源码：页面标题、页面样式、页面内容、交互逻辑 |
| `src/build2.py` | 把 `src/parts/*.html` 套上统一外壳（菜单、样式、共享演示状态、提示条），生成 `pages/*.dc.html` |
| `src/canvas2.py` | 生成 `pages/canvas.json`（按服务分行排布） |

重新生成：

```bash
cd src
python3 build2.py   # 全部页面和本地 index.html
python3 canvas2.py
node test_mock.cjs
```

可选的浏览器回归测试使用 Node.js 22、`playwright-core@1.56.1` 和本机浏览器。在 `src/` 下运行。测试使用独立的离线上下文，覆盖 24 页、6 种宽度、说明浮层、中文选词和跨页操作。

```bash
npm install --no-save --package-lock=false playwright-core@1.56.1
node test_browser.cjs chrome
node test_browser.cjs msedge
```

演示只执行固定样本，SQL 编辑不会连接数据库。应用授权、审计和导出仅模拟流程。

「!」用于查看口径和操作说明。再次点击、按 Esc 或点空白处关闭。查询条件变化后，结果立即更新。数据受限和降级原因保留在主界面。

窗口宽度不超过 820 像素时，点右上角「菜单」切换页面。窄列中的指标目录、API 列表和请求参数分行显示。字段较多的明细表在表格内横向滚动。

页面清单与闭环演示路线见 `../UI页面清单.md`。
