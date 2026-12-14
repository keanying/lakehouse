---
name: lottie-web
description: lottie-web (Airbnb) plays After Effects animations exported as Bodymovin or Lottie JSON in the browser. It renders with SVG, Canvas or HTML, offers play, pause, seek, speed, direction, segments and markers, and emits events. Use it when a designer hands you a .json Lottie file, for animated icons, loaders, empty states and onboarding illustrations, or to scrub an animation by scroll or hover. Triggers include Lottie, Bodymovin, After Effects, AE animation, loadAnimation, animationData, playSegments, lottie_light, 动效, AE 动画, Lottie 动画, 动画 JSON, 加载动画, 空状态插画, 图标动效. Don't pick it when you author the motion in code: use motion or anime.js for DOM, shifty or TweenJS for raw tweens, and Konva for an interactive canvas scene. It doesn't do 3D (Lume). It doesn't make GIF files; feed its canvas renderer's frames to gifenc if you need that. For rendering video files, use Remotion (which has @remotion/lottie), Motion Canvas or Manim.
---

# lottie-web

Source: https://github.com/airbnb/lottie-web · documented version **5.13.0** · license **MIT**.

For the full method, event and settings tables, see `references/api.md`.

## Install

```bash
npm install lottie-web
```

```js
import lottie from 'lottie-web';                                   // main → build/player/lottie.js (full)
import lottie from 'lottie-web/build/player/lottie_light';          // SVG-only, no expressions
```

All of these files are produced by `rollup.config.js` and are committed under `build/player/` in the 5.13.0 tag. Each `*.min.js` is UMD and sets `window.lottie`; ESM and CJS copies live in `build/player/esm/` and `build/player/cjs/`.

| File (`build/player/…`) | Renderers | Expressions and AE effects | min | gzip |
|---|---|---|---|---|
| `lottie.min.js` | svg, canvas, html | yes | 306 KB | about 77 KB |
| `lottie_svg.min.js` | svg | yes | 243 KB | about 63 KB |
| `lottie_canvas.min.js` | canvas | yes | 266 KB | about 68 KB |
| `lottie_html.min.js` | html (+ svg internals) | yes | 269 KB | about 68 KB |
| **`lottie_light.min.js`** | **svg** | **no** | **168 KB** | **about 47 KB** |
| `lottie_light_canvas.min.js` | canvas | no | 203 KB | about 55 KB |
| `lottie_light_html.min.js` | html | no | 193 KB | about 52 KB |
| `lottie_worker.min.js`, `lottie_canvas_worker.min.js` | canvas renderer inside a Web Worker (built by `tasks/build_worker.js`; the two files are identical) | — | 316 KB | about 80 KB |

```html
<script src="https://cdn.jsdelivr.net/npm/lottie-web@5.13.0/build/player/lottie_light.min.js"></script>
<!-- or unpkg: https://unpkg.com/lottie-web@5.13.0/build/player/lottie_light.min.js -->
<!-- ESM:      https://cdn.jsdelivr.net/npm/lottie-web@5.13.0/build/player/esm/lottie_light.min.js -->
```

**Which build to choose**
- Start with **`lottie_light`**: SVG only, no expressions and no AE effects. It covers most icon, loader and illustration files, which are shape layers with keyframes.
- If the JSON uses **expressions** (layers with `"x":` expression strings, or `ef` effect arrays such as tint, fill, drop shadow or Gaussian blur) and it renders wrong in light, switch to **`lottie_svg`**. Expressions are evaluated with `eval`, so they don't work under a strict CSP without `unsafe-eval`.
- Use **canvas** (`lottie_light_canvas` or `lottie_canvas`) for many simultaneous instances, big full-screen animations, or when you need pixels (for export, or for gifenc). SVG gives crisp scaling, CSS-addressable nodes and accessible titles.
- Use **`lottie.min.js`** only if you switch renderers at runtime. `html` is a niche renderer, for 3D layers.

## Core concepts

- `lottie.loadAnimation(config)` returns an **AnimationItem**. Each item owns its renderer, its DOM (an `<svg>` or `<canvas>` inside `container`) and its event callbacks.
- Time is in **frames**. `item.totalFrames` and `item.frameRate` come from the JSON. Segments are `[startFrame, endFrame]`, relative to the JSON's in-point. **Markers** are named segments that the designer adds in AE.
- `animationData` (an inline object) and `path` (a URL fetched by XHR) are mutually exclusive. lottie **mutates** `animationData`. Deep-clone it (`structuredClone`) before you load the same object twice, especially if it has repeaters.

## Main API (verified in index.d.ts and player/js/animation/AnimationItem.js)

```ts
lottie.loadAnimation({ container, renderer?: 'svg'|'canvas'|'html', loop?: boolean|number, autoplay?: boolean,
  name?, animationData? | path?, initialSegment?: [number, number], assetsPath?, rendererSettings? }): AnimationItem
// loop: true (default) | false | n (number of loops); autoplay defaults to true
item.play() / pause() / stop() / togglePause()
item.goToAndStop(value, isFrame = false)   // value in seconds unless isFrame; a string = marker name
item.goToAndPlay(value, isFrame = false)
item.playSegments(segments: [a,b] | [a,b][], forceFlag?)  // forceFlag=true: jump now; false: queue after current
item.setSegment(a, b); item.resetSegments(forceFlag)
item.setSpeed(n); item.setDirection(1 | -1); item.setLoop(bool); item.setSubframe(bool)
item.getDuration(inFrames?: boolean)       // seconds, or frames if true
item.resize(); item.hide(); item.show(); item.destroy()
item.addEventListener(name, cb) → unsubscribe fn; item.removeEventListener(name, cb?)
// events: DOMLoaded, data_ready, data_failed, config_ready, loaded_images, enterFrame, drawnFrame,
//         loopComplete, complete, segmentStart, destroy, error
lottie.destroy(name?) ; lottie.setQuality('high'|'medium'|'low'|n) ; lottie.freeze()/unfreeze()
lottie.setLocationHref(href)               // fixes Safari mask/gradient url(#id) issues with <base>
```

## Recipes

### 1. Inline data, SVG, with reduced motion respected

```js
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const anim = lottie.loadAnimation({
  container: document.getElementById('empty-ill'),
  renderer: 'svg', loop: !reduce, autoplay: !reduce,
  animationData: structuredClone(EMPTY_JSON),             // inlined object, not path
  rendererSettings: { preserveAspectRatio: 'xMidYMid meet', title: 'No results', progressiveLoad: true },
});
if (reduce) anim.addEventListener('DOMLoaded', () => anim.goToAndStop(anim.totalFrames - 1, true)); // static end pose
```

### 2. Hover to play forward, leave to play reverse (an icon)

```js
const icon = lottie.loadAnimation({ container: btn, renderer: 'svg', loop: false, autoplay: false, animationData: ICON });
btn.addEventListener('mouseenter', () => { icon.setDirection(1); icon.play(); });
btn.addEventListener('mouseleave', () => { icon.setDirection(-1); icon.play(); });
```

### 3. Segments and markers: an intro, then loop the middle

```js
anim.playSegments([[0, 30], [30, 90]], true);   // 0–30 once, then 30–90; with loop:true the last queued segment repeats
// using AE markers named "intro" and "idle":
anim.goToAndPlay('intro');                        // a string means a marker name (plays the marker's duration as a segment)
anim.addEventListener('complete', () => anim.playSegments([60, 120], true));
```

### 4. Scrub by scroll or progress (no autoplay)

```js
const a = lottie.loadAnimation({ container: el, renderer: 'svg', loop: false, autoplay: false, animationData: D });
const onScroll = () => { const p = Math.min(1, Math.max(0, scrollY / 800)); a.goToAndStop(p * (a.totalFrames - 1), true); };
addEventListener('scroll', onScroll, { passive: true });
```

### 5. Canvas renderer at device pixel ratio, and grabbing frames

```js
const cv = lottie.loadAnimation({ container: box, renderer: 'canvas', autoplay: false, loop: false,
  animationData: D, rendererSettings: { dpr: devicePixelRatio, clearCanvas: true } });
cv.addEventListener('DOMLoaded', () => {
  const canvas = box.querySelector('canvas');
  for (let f = 0; f < cv.totalFrames; f += 2) { cv.goToAndStop(f, true); /* read canvas pixels → gifenc */ }
});
```

### 6. Teardown when the view is re-rendered

```js
const off = anim.addEventListener('complete', onDone); // keep the unsubscribe function
// before container.innerHTML = '...' or route change:
off(); anim.destroy();          // removes the svg/canvas, clears callbacks, stops the rAF ticking
```

## Pitfalls

- **Destroy.** Call `destroy()` on every item before its container leaves the DOM. The global animation manager runs one rAF loop while any registered item is playing, so a detached but undestroyed item keeps burning frames and holds its JSON and DOM. `lottie.destroy()` with no name destroys **all** animations.
- **`path` loading** uses `XMLHttpRequest`, which fails under `file://` in Chrome and needs CORS cross-origin. Image assets (`assetsPath` + `u`/`p` in the JSON) load the same way. Prefer exporting with images embedded as base64 (`"e":1`) and pass `animationData`.
- **Mutation.** `animationData` is mutated during load. Reusing one object for two instances can break repeaters and masks, so pass `structuredClone(data)`.
- **HiDPI.** SVG is resolution-independent. Canvas uses `rendererSettings.dpr`, which defaults to `devicePixelRatio` when a container is given. Size the container in CSS; the renderer fills it with `preserveAspectRatio` (default `'xMidYMid meet'`). SVG scales with its container through its viewBox. lottie never listens for resize itself, so call `item.resize()` (or `lottie.resize()`) after the container changes size when you use canvas.
- **Performance.** Hundreds of SVG nodes per animation get expensive. Many instances should use canvas or the light builds. `setQuality('low')` or a number of 2 or more reduces curve segments. `lottie.freeze()` pauses everything, for example when the tab is hidden. Masks, mattes and Gaussian blur are the slow features; ask the designer to avoid large masked areas.
- **Reduced motion.** lottie-web doesn't read `prefers-reduced-motion`. Gate `autoplay` and `loop` yourself (recipe 1), and give looping loaders a static fallback.
- **Expressions.** These need a full build (not `_light`) and run through `eval`. If an expression throws, the `error` event fires. `rendererSettings.runExpressions: false` disables them in full builds.
- **Fonts.** Text layers use glyphs or fonts declared in the JSON. Under `file://` or offline, remote font URLs fail. Ask for text converted to shapes.
- **Safari masks.** With a `<base>` tag, call `lottie.setLocationHref(location.href)` before loading. `rendererSettings.className`/`id` and `lottie.setIDPrefix()` avoid id collisions between instances.

## 在本仓库使用

前端是单文件 `3.0/builder/templates/template.html`（原生 JS、无打包；`build.py` 用字符串替换内联数据，写出 `3.0/dist/index.html` 与 `2.0/dist/index.html`），通过 `file://` 打开，可能离线。

**引入方式**
- 内联 `build/player/lottie_light.min.js`（UMD，约 168 KB，gzip 约 47 KB，全局 `lottie`），放在模板主 `<script>`（`const RAW=__DATA__…` 那一行）之前的独立 `<script>` 里。已检查 5.13.0 的 `lottie_light.min.js` 和 `lottie_svg.min.js`：不含 `</script`，也不含 `__DATA__` 等 build 占位符。文件里有 `__[STANDALONE]__` 这类 lottie 自己的标记，和 build 的占位符不冲突。只有动画用到表达式或 AE 效果时才换成 `lottie_svg.min.js`（243 KB）。
- **Lottie JSON 必须内联为 `animationData`，不能用 `path`**：`path` 走 XHR，`file://` 下会失败。做法是把 JSON 压成一行，写成 `const LOTTIE_EMPTY={…};`；如果 JSON 来自 build，就像 `__DATA__` 一样新增一个占位符，用 build.py 里现成的 `js()`（它会把 `</` 转义成 `<\/`）注入。图片资源要导出成内嵌 base64。
- 不推荐用 CDN：离线时会白屏。

**能帮上什么（坦白评估：大多不需要）**
- 这是数据字典和血缘工具：视图由 `innerHTML` 整块重绘（`#view`、`#dbd` 抽屉、表详情），动效已经用 CSS 做了，比如血缘卡片的 `@keyframes lgnw` 新增闪烁和 `lgps` 选中脉冲，以及 `.lg-in` 的 transition。lottie 无法替代血缘图，也不适合表格。
- 唯一合理的场景是**设计师交付了 Lottie 文件**时：空状态插画（例如「← 从左侧选择一张表」那类 `.empty` 提示、搜索无结果）、首页总览的品牌动效、导出 Excel 等较慢操作的加载动画。即便如此，每张页面要多带约 170 KB 的库和 JSON（2.0 和 3.0 两个 dist 各一份）。如果只是简单图标动效，优先用 CSS 或现有方案。
- 使用约束：每次渲染视图后再 `loadAnimation`。在下一次 `v.innerHTML=…` 之前先 `anim.destroy()`（可以在路由函数清空 `#view` 处统一销毁），否则全局管理器会继续空转。要尊重 `prefers-reduced-motion`。配色要和 `:root` 的 `--brand`（`#2f3a12`）、`--brand-soft` 以及高亮绿 `#c6ef4e` 协调，这只能在 AE 里改，或者在 JSON 里改颜色数组。
