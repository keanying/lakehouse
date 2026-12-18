---
name: konva
description: Konva is an HTML5 2D canvas scene-graph library (Stage → Layer → Group → Shape) with per-shape events, drag and drop, Transformer handles, tweens, filters, caching and PNG/JPEG/Blob export. Use it for interactive canvas graphics such as diagram and graph editors, whiteboards, annotation tools, node-link views with hundreds of shapes, or exporting a drawing to an image. Triggers include canvas, 2D graphics, drag and drop, hit testing, Transformer, toDataURL, export PNG, Konva, react-konva, 画布, 拖拽, 图形编辑器, 节点连线, 血缘图, 白板, 导出图片, 截图, 高清屏. Don't use it for animating ordinary DOM or CSS UI; use motion or anime.js for that. Don't use it just to interpolate numbers (shifty, or TweenJS for legacy CreateJS). It doesn't do 3D (Lume), play After Effects files (Lottie), encode GIFs (gifenc, which can take Konva's canvas output as frames) or render videos (Motion Canvas, Manim, Remotion).
---

# Konva

Source: https://github.com/konvajs/konva · documented version **10.14.0** · license **MIT**.

For the full attribute list, events and global flags, see `references/api.md`.

## Install

```bash
npm install konva          # ESM-only since v10; CommonJS: require('konva').default
```

```js
import Konva from 'konva';                 // full build
import Konva from 'konva/lib/Core';        // core only: Stage/Layer/Group/Shape, DnD, Animation, Tween
import { Rect } from 'konva/lib/shapes/Rect'; // importing a shape registers it on Konva
```

Script tag (UMD, sets `window.Konva`). This is the `konva.min.js` file at the package root, listed in the package.json `files` and built by rollup + terser:

```html
<script src="https://cdn.jsdelivr.net/npm/konva@10.14.0/konva.min.js"></script>
<!-- or https://unpkg.com/konva@10.14.0/konva.min.js -->
```

As an ES module without a bundler, use `https://cdn.jsdelivr.net/npm/konva@10.14.0/lib/index.js`. It loads about 60 small files.
`konva.min.js` is about 197 KB, or about 59 KB gzipped. Node.js also needs `canvas`, `skia-canvas` or `@napi-rs/canvas`, plus `import 'konva/canvas-backend'` (or the skia or napi backend).

## Core concepts

- **Stage** wraps a container `<div>`. Each **Layer** is its own `<canvas>`, plus a hidden hit canvas. Keep to about 3–5 layers.
- **Group** is a transformable container. **Shape** subclasses include `Rect`, `Circle`, `Ellipse`, `Line` (with `points` and `tension`), `Arrow`, `Path` (SVG path `data`), `Text`, `Image`, `Label`/`Tag`, `Star`, `Ring`, `Wedge`, `Arc`, `RegularPolygon`, `Sprite`, `TextPath` and `Transformer`.
- Each attribute has a getter/setter pair: `node.x()` and `node.x(10)`, or `setAttrs({...})`. Changing an attribute schedules a redraw automatically (`Konva.autoDrawEnabled = true`).
- **Hit detection** paints every listening shape in a unique colour on the hit canvas. Shapes with `listening: false` skip it, which is cheaper.
- **Events** bubble from shape to group to layer to stage, as in the DOM. `e.target` is the shape and `e.evt` is the native event. Set `e.cancelBubble = true` to stop bubbling.

## Main API (verified in src/)

| Call | Notes |
|---|---|
| `new Konva.Stage({ container, width, height })` | `container` is a div or an id string. `stage.size({width, height})` resizes. |
| `new Konva.Layer({ listening?, clearBeforeDraw?, imageSmoothingEnabled? })` | `layer.batchDraw()` redraws on the next rAF; `layer.draw()` redraws now. |
| `container.add(...nodes)`, `node.remove()`, `node.destroy()`, `container.destroyChildren()` | `remove` detaches the node; `destroy` also frees its listeners and caches. |
| `container.find(selector)`, `findOne(selector)` | Selectors look like `'#id'`, `'.name'`, `'Rect'`, or a function. |
| `node.on('click tap', fn)`, `node.on('click.ns', fn)`, `node.off('.ns')` | Namespaces make cleanup easy. Delegation: `layer.on('click', '.node', fn)`. |
| `node.to({ x, opacity, duration, easing, onFinish })` | One-shot tween; the tween destroys itself when done. |
| `new Konva.Tween({ node, duration, easing, yoyo, onFinish, ...attrs })` | Methods: `.play() .reverse() .seek(t) .pause() .reset() .finish() .destroy()` |
| `new Konva.Animation((frame) => { ... }, layerOrLayers)` | `frame.time`, `frame.timeDiff` and `frame.frameRate`. Return `false` to skip the redraw. Control with `.start()` and `.stop()`. |
| `node.cache({ pixelRatio?, offset?, drawBorder? })`, `node.clearCache()` | Needed for `filters: [Konva.Filters.Blur]` and the like. |
| `node.toDataURL({ mimeType, quality, pixelRatio, x, y, width, height })` | Synchronous; returns a string. |
| `node.toBlob(cfg)` → `Promise<Blob>`, `toImage(cfg)` → `Promise<HTMLImageElement>`, `toCanvas(cfg)` → canvas | Export `pixelRatio` defaults to **1**. |
| `stage.getPointerPosition()`, `node.getRelativePointerPosition()`, `stage.getIntersection(pos)` | Pointer position comes back in stage pixels. |
| `node.getClientRect({ relativeTo?, skipStroke?, skipShadow? })` | Bounding box. |
| `new Konva.Transformer({ nodes: [a, b], rotateEnabled, keepRatio, ... })` | Resize and rotate handles, with `transformstart`, `transform` and `transformend` events. |
| `Konva.Image.fromURL(url, cb, onError)` | Sets `crossOrigin = 'Anonymous'`; see the pitfalls below. |
| `Konva.pixelRatio`, `Konva.dragDistance`, `Konva.hitOnDragEnabled`, `Konva.beginUpdateBatch()` | Global settings; set them before you create the stage. |

## Recipes

### 1. Stage, layer, shapes and events

```js
const stage = new Konva.Stage({ container: 'cv', width: el.clientWidth, height: 400 });
const layer = new Konva.Layer();
stage.add(layer);

const box = new Konva.Rect({ x: 40, y: 40, width: 160, height: 60, fill: '#fff',
  stroke: '#dfe3ea', cornerRadius: 9, name: 'node', id: 'dwd_order' });
const label = new Konva.Text({ x: 52, y: 60, text: 'dwd_order', fontSize: 13, fontFamily: 'monospace',
  listening: false }); // decoration only: no hit-testing
layer.add(box, label);

box.on('mouseenter', () => { stage.container().style.cursor = 'pointer'; box.stroke('#84cc16'); });
box.on('mouseleave', () => { stage.container().style.cursor = ''; box.stroke('#dfe3ea'); });
layer.on('click tap', '.node', (e) => console.log('clicked', e.target.id())); // delegated
```

### 2. Drag with bounds, and drag a group as a unit

```js
const card = new Konva.Group({ x: 100, y: 80, draggable: true,
  dragBoundFunc: (pos) => ({ x: Math.max(0, pos.x), y: Math.max(0, pos.y) }) }); // absolute coords
card.add(new Konva.Rect({ width: 200, height: 50, fill: '#fafbfc', stroke: '#ccc' }));
card.on('dragmove', () => updateEdges(card));           // recompute connected Lines/Paths
card.on('dragend', () => save(card.id(), card.position()));
layer.add(card);
```

### 3. Pan and zoom the whole stage (wheel zoom around the pointer)

```js
stage.draggable(true);
stage.on('wheel', (e) => {
  e.evt.preventDefault();
  const old = stage.scaleX(), p = stage.getPointerPosition();
  const at = { x: (p.x - stage.x()) / old, y: (p.y - stage.y()) / old };
  const k = Math.min(4, Math.max(0.2, old * (e.evt.deltaY > 0 ? 0.9 : 1.1)));
  stage.scale({ x: k, y: k });
  stage.position({ x: p.x - at.x * k, y: p.y - at.y * k });
});
```

### 4. Tween, with reduced motion respected

```js
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
function highlight(node) {
  if (reduce) { node.opacity(1); node.scale({ x: 1, y: 1 }); return; }
  node.to({ opacity: 1, scaleX: 1.05, scaleY: 1.05, duration: 0.25,
            easing: Konva.Easings.EaseInOut, onFinish: () => node.to({ scaleX: 1, scaleY: 1, duration: 0.15 }) });
}
```

### 5. Export to PNG at 2x, without blocking

```js
const blob = await stage.toBlob({ pixelRatio: 2 });             // or layer.toBlob / group.toBlob
const a = Object.assign(document.createElement('a'),
  { href: URL.createObjectURL(blob), download: 'graph.png' });
a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
// The sync alternative is stage.toDataURL({ pixelRatio: 2 }). Crop with x/y/width/height from getClientRect().
```

### 6. HiDPI and resize

```js
// Konva.pixelRatio defaults to devicePixelRatio, so text is sharp out of the box.
// For thousands of shapes on a 3x phone, trade sharpness for speed BEFORE creating the stage:
Konva.pixelRatio = Math.min(2, devicePixelRatio);
// or per layer: layer.getCanvas().setPixelRatio(1);
new ResizeObserver(([en]) => stage.size({ width: en.contentRect.width, height: en.contentRect.height }))
  .observe(stage.container());
```

### 7. Many nodes (1k–10k): keep it fast

```js
const bg = new Konva.Layer({ listening: false });   // static edges and grid: no hit graph
const fg = new Konva.Layer();                        // interactive nodes only
for (const n of nodes) {
  fg.add(new Konva.Rect({ ...n, perfectDrawEnabled: false, shadowForStrokeEnabled: false }));
}
const legend = new Konva.Group(); /* ...many children... */ legend.cache(); // draw as one bitmap
// Bulk updates: mutate attrs in a loop. Auto-draw coalesces them; call fg.batchDraw() if autoDraw is off.
// Move a dragged node to a temporary layer during drag, then back on dragend.
```

## Pitfalls

- **Cleanup.** Call `stage.destroy()` before you discard its container, or before an `innerHTML` re-render wipes it. It removes the stage's DOM, listeners and hit canvases. Call `tween.destroy()` on reusable `Konva.Tween`s; `node.to()` tweens destroy themselves. Call `anim.stop()` for each `Konva.Animation`. Remove `window` and `ResizeObserver` listeners yourself.
- **Stale targets.** Since 10.14, events bubble even when a handler removes the target node. Check `e.target.getStage()` before you use the target in stage-level handlers.
- **Tainted canvas.** `toDataURL`, `toBlob` and `getImageData` throw a `SecurityError` if any image was drawn without CORS. `Konva.Image.fromURL` sets `crossOrigin='Anonymous'`, so under `file://`, or from servers without CORS headers, the image fails to load (`onError`). Use `data:` URIs, or build `new Konva.Image({ image: imgEl })` yourself and accept that export is then blocked.
- **HiDPI export.** Export `pixelRatio` defaults to 1 even on retina screens, so pass `pixelRatio: 2` for crisp PNGs. Cached nodes keep their cache resolution, so re-cache at the export ratio if needed.
- **Performance.** Each layer is a full-size canvas, so avoid many layers. Use `listening(false)` on everything that isn't clickable. Set `perfectDrawEnabled: false` on shapes that combine fill, stroke and opacity. Cache complex static groups, but don't cache nodes that change every frame. Very large stages cost memory: at 4000×3000 with a pixel ratio of 2, each canvas is about 190 MB of RGBA. Virtualize, or scale the stage instead.
- **Text.** `Konva.Text` doesn't select, find or copy like DOM text, and offers no accessibility. Keep searchable labels in the DOM as well, or offer a list view. CJK word wrap breaks between characters since 10.10.
- **Reduced motion.** Konva doesn't read `prefers-reduced-motion`. Gate `Tween`, `to()` and `Animation` yourself (recipe 4).
- **file:// and CORS.** `fetch` of JSON or images fails under `file://` in Chrome, so inline the data. A Web Worker works without setup (OffscreenCanvas), but `toDataURL` and image loading throw there.

## 在本仓库使用

页面是单文件 `3.0/builder/templates/template.html`（原生 JS、无框架、无打包器）。`3.0/builder/build.py` 用 `str.replace('__DATA__', …)` 等占位符把数据内联后写出 `3.0/dist/index.html`。`2.0/builder/build.py` 读同一模板，先经 `page_patch.apply`（每个锚点断言只出现一次），再写出 `2.0/dist/index.html`。页面通过 `file://` 双击打开，可能离线。

**引入方式（推荐内联）**
- 内联 `konva.min.js`（UMD，约 197 KB，gzip 约 59 KB）：在模板里 `const RAW=__DATA__…` 那个 `<script>` **之前**另起一个 `<script>`，原样粘贴文件内容，之后直接用全局 `Konva`。已检查 10.14.0 的 `konva.min.js`：不含 `__DATA__`、`__META__` 这类占位符，也不含 `</script`，不会被 build 的字符串替换误伤。粘贴后要跑一遍 2.0 的 build，确认 `page_patch` 的锚点断言仍然通过。
- CDN（`<script src="https://cdn.jsdelivr.net/npm/konva@10.14.0/konva.min.js">`）只适合在线演示。离线打开会直接失败，不推荐。
- 代价：两个 dist 页面各增加约 200 KB（相对现有 7–13 MB 的数据可以忽略），模板本身从约 180 KB 涨到约 380 KB，编辑模板会变得不方便。可以考虑把库放在 `3.0/builder/templates/vendor/` 下、由 build.py 读入后替换一个新占位符。这要改两处 build 脚本，需要先和维护者确认。

**模板现状（与 Konva 相关的部分）**
- 顶部 `:root` 定义了颜色变量：`--bg --panel --line --text --muted --brand --brand-soft`，以及分层色 `--SRC --ODS --DWD --DIM --DWS --ADS`。在 Konva 里用 `getComputedStyle(document.documentElement).getPropertyValue('--DWD').trim()` 取色，与 CSS 保持一致。
- 血缘图是 **DOM 实现**：常量 `LG={W:264,HD:50,RH:22,MAXR:8,GX:120,…}`。`linLayout(t)` 算出 `L.N`（节点 `x/y/h/col/rows`）与 `L.E`（边）。`linGraph(L)` 生成 `.gn` 卡片（`.gh` 表头，`.gl` 是可滚动的字段列表，`.gr` 是字段行），连线是 `<svg>` 里由 `lgRoute()`/`lgSeg()` 生成的三次贝塞尔 `path d`。`linBind()` 处理平移缩放（对 `.lg-in` 做 CSS transform）、拖动卡片、悬停高亮和字段级血缘。每次 `box.innerHTML=linGraph(L)` 都会整块重建。

**可能的用途（坦白评估）**
1. **整张图迁到 Konva：不建议。** 现有节点规模（展开后几十张表）用 DOM 完全够用。DOM 版有原生滚动的字段列表、`title` 悬停提示、文字可选可复制、浏览器内查找、CSS 动画（`.gn.nw`、`.gn.pulse`），这些在 canvas 里都得重写，收益只是节点上千时的性能。
2. **「导出血缘 PNG」：合适，改动小。** 复用 `linLayout(t)` 的结果，在一个隐藏 `<div>` 里建离屏 Stage：每个 `n.real` 节点画 `Konva.Rect`（`x:n.x, y:n.y, width:LG.W, height:n.h, cornerRadius:9`）加 `Konva.Text`；每条边把 `linPaths` / `lgRoute` 产出的 `d` 字符串直接交给 `new Konva.Path({ data: d, stroke: '#b8c1d1' })`（Konva.Path 接受 SVG path 数据）。然后 `await stage.toBlob({ pixelRatio: 2 })`，仿照模板里已有的 CSV 下载（`#g-csv`，`URL.createObjectURL` + `<a download>`）保存，最后调用 `stage.destroy()`。图标要用模板里已有的 `data:` URI（`FOLD`、`DRILL`），否则画布被污染后无法导出。
3. 和 gifenc 配合做「血缘逐跳动图」：用同一个离屏 Stage 每步高亮一跳，取 `stage.toCanvas()` 的像素交给 gifenc。参见 `gifenc` skill。

**注意**：视图切换会通过 `innerHTML` 清空容器，切换前必须 `stage.destroy()`，否则会泄漏监听和 canvas 内存。动画要判断 `matchMedia('(prefers-reduced-motion: reduce)')`。改完模板后要重建 2.0 和 3.0 两个页面，并检查控制台。
