---
name: animejs
description: "Anime.js is a framework-agnostic JavaScript animation engine (v4-style API with named exports — animate, createTimeline, stagger, onScroll, createScope, utils, svg, splitText, createDraggable, createAnimatable, waapi) that animates CSS properties, transforms, CSS variables, SVG attributes and plain JS objects (including canvas/WebGL values). Use it for timeline-driven UI and SVG animation in vanilla JS: staggered grids, sequenced intros, SVG line drawing and morphing, text split effects, scroll-synced animations, draggable elements and cursor-following. Triggers include anime.js, animejs, animate, timeline, stagger, keyframes, SVG line drawing, morph, splitText, onScroll, draggable, 动画, 动效, 补间, 缓动, 时间线, 交错动画, 描边动画, 路径动画, 文字拆分动画, 滚动动画, 拖拽. Don't pick it for React apps that need enter/exit and layout transitions (motion), when you only need number interpolation feeding your own renderer with a tiny footprint (shifty), for legacy CreateJS/EaselJS stages (TweenJS), for canvas scene graphs and hit-testing (Konva), 3D scenes (Lume), designer After Effects files (Lottie), GIF encoding (gifenc), or rendering videos (Motion Canvas, Manim, Remotion)."
---

# Anime.js

Source: https://github.com/juliangarnier/anime · documented version **5.0.1** (npm `animejs`) · license **MIT**.

Version note: npm `animejs@5.0.1` keeps the **v4 API** (named exports, `animate()`, `createTimeline()`,
`ease: 'out(2)'`); the v3 API (`anime({ targets, ... })`, `anime.timeline()`, `easing: 'easeOutQuad'`) is gone.
v5 is built around the Anime.js visual editor (the source has editor hooks and "tweakable" `stagger`/eases/`onScroll`)
and its tests note a changed completion-promise result versus 4.x; read the v5 GitHub release notes before
migrating 4.x code. Option tables: `references/api.md`.

## Install

```bash
npm install animejs
```

```js
import { animate, createTimeline, stagger, utils } from 'animejs'
import { animate } from 'animejs/animation'      // subpath exports also exist (timer, timeline, scope, events, svg, text, waapi, ...)
```

- ESM bundle (CDN): `https://cdn.jsdelivr.net/npm/animejs@5.0.1/dist/bundles/anime.esm.min.js`
- UMD bundle, global `anime`: `https://cdn.jsdelivr.net/npm/animejs@5.0.1/dist/bundles/anime.umd.min.js`
  (the package's `unpkg`/`jsdelivr` fields point here; ~131 KB minified, ~46 KB gzip).
  `const { animate, stagger, utils } = anime`.

## Core concepts

- **Times are in milliseconds** (default `duration: 1000`, `ease: 'out(2)'`). `engine.timeUnit = 's'` switches
  everything to seconds.
- **Targets**: CSS selector, Element, NodeList, array, or any JS object (its numeric properties are tweened).
- **Property kinds** are detected per target: transforms (`x`, `y`, `translateX`, `scale`, `rotate`, `skew`...,
  composed into `transform`), CSS properties (camelCase), CSS variables (`'--size'`), SVG attributes, and plain
  object/DOM properties (`innerHTML`, `scrollTop`, `value`).
- **Values**: `100`, `'2rem'`, `'+=20'` / `'-=20'` / `'*=2'`, `[from, to]`, `{ from, to, duration, delay, ease,
  modifier, composition }`, function `(target, index, targets) => value`, or a keyframe array
  `[{ to: 10 }, { to: 0, duration: 200 }]`.
- **Composition**: a new animation on the same target/property `'replace'`s the running one by default;
  `'blend'` adds them, `'none'` lets both write.
- Everything is a **Timer** underneath: `animate()` → `JSAnimation`, `createTimeline()` → `Timeline`; they share
  `play/pause/resume/restart/reverse/alternate/seek/stretch/cancel/revert/complete`, `currentTime`,
  `progress`, `speed`, callbacks and `then()`.

## Main API (verified in `src/`)

```ts
animate(targets, params): JSAnimation
createTimeline(params?): Timeline   // .add(targets, params, position?) | .add(timerParams, position?)
                                    // .set(targets, params, position?) .call(cb, position?) .label(name, position?)
                                    // .sync(animation, position?) .remove(targets, prop?)
stagger(value | [start, end], { start, from: 'first'|'center'|'last'|'random'|index, reversed, grid: [cols, rows] | true,
        axis: 'x'|'y', ease, modifier, jitter, seed }): StaggerFunction
onScroll({ container, target, axis, enter = 'end start', leave = 'start end', sync, repeat, debug,
           onEnter, onLeave, onUpdate, ... }): ScrollObserver        // use as autoplay: onScroll(...) or .link(anim)
createScope({ root, defaults, mediaQueries }): Scope                  // .add(scope => cleanup?) .revert() .matches
createTimer({ duration, loop, frameRate, onUpdate, ... }): Timer
createAnimatable(targets, { x: 500, y: { duration: 300 }, ease }): AnimatableObject   // .x(value) per frame
createDraggable(target, params?): Draggable
splitText(target, { lines, words, chars, accessible }): TextSplitter  // .lines .words .chars arrays; .revert()
waapi.animate(targets, params): WAAPIAnimation                        // native WAAPI, same param style, smaller CPU cost
svg.createDrawable(selector, start?, end?)   svg.morphTo(path, precision?)   svg.createMotionPath(path, offset?)
utils.set(targets, props)  utils.get(target, prop, unit?)  utils.remove(targets, animation?, prop?)
utils.cleanInlineStyles(animation)  utils.$(selector)  utils.random/clamp/round/mapRange/lerp/snap/wrap/shuffle
engine.timeUnit = 'ms' | 's'; engine.speed; engine.pause(); engine.resume(); engine.pauseOnDocumentHidden
```

Timeline positions: `500` (absolute ms), `'+=100'`, `'-=100'`, `'<'` (end of previous), `'<<'` (start of
previous), `'<<+=250'`, a label name, or `stagger(...)` to offset each target.

## Recipes

### 1. Staggered entrance

```js
animate('.card', { opacity: [0, 1], y: [12, 0], duration: 400, ease: 'out(3)', delay: stagger(40) })
```

### 2. Grid ripple from the center

```js
animate('.dot', { scale: [{ to: 1.4 }, { to: 1 }], delay: stagger(60, { grid: [10, 10], from: 'center' }) })
```

### 3. Sequenced timeline

```js
const tl = createTimeline({ defaults: { duration: 350, ease: 'out(3)' } })
  .add('.title', { opacity: [0, 1], y: [-10, 0] })
  .add('.item',  { opacity: [0, 1], x: [-16, 0], delay: stagger(50) }, '-=150')   // overlap previous by 150 ms
  .call(() => console.log('done'))
await tl            // resolves on completion (callback form: tl.then(cb))
```

### 4. Count up a number

```js
animate('#total', { innerHTML: { from: 0 }, duration: 800, modifier: v => utils.round(v, 0).toLocaleString() })
```

### 5. SVG line drawing

```js
animate(svg.createDrawable('path.line'), { draw: ['0 0', '0 1'], duration: 1200, ease: 'inOut(2)' })
```

### 6. Scroll-synced animation inside a scrolling container

```js
animate('.bar', {
  scaleX: [0, 1],
  // thresholds are '<container edge> <target edge>'; defaults enter: 'end start', leave: 'start end'
  autoplay: onScroll({ container: '#view', target: '.section', sync: true }),   // sync: progress follows scroll
})
```

### 7. Responsive + reduced motion with a scope

```js
const scope = createScope({ root: '#panel', mediaQueries: { reduce: '(prefers-reduced-motion: reduce)' } })
  .add(self => {
    if (self.matches.reduce) return              // re-runs automatically when the media query changes
    animate('li', { opacity: [0, 1], delay: stagger(30) })   // selectors resolve inside #panel
  })
// teardown: scope.revert()  (reverts every animation created inside and removes listeners)
```

## Pitfalls

- **ms, not seconds** (opposite of Motion). Don't mix the two libraries' numbers.
- **Prefer transforms and opacity** (`x`, `y`, `scale`, `rotate`, `opacity`); `width`/`height`/`top`/`left`
  trigger layout every frame. `waapi.animate()` moves eligible properties off the main thread.
- **Inline styles persist** after completion (`transform`, `opacity`). They override stylesheet rules such as
  `:hover { transform }`. Use `onComplete: self => utils.cleanInlineStyles(self)` when the end state equals the CSS.
- **CSS `transition: all`** on the target makes every frame's write re-transition (laggy); disable it while animating.
- **Cleanup**: keep the returned object and call `.cancel()` (stop, leave values), `.revert()` (stop and restore
  the original inline styles) or `utils.remove(targets)`. Animations on elements removed by `innerHTML` keep
  ticking until done; scroll observers keep listening until reverted. `createScope().revert()` does it all.
- **Reduced motion**: anime.js has no built-in switch. Gate on `matchMedia('(prefers-reduced-motion: reduce)')`
  or `createScope({ mediaQueries })`, and render the final state directly (or `utils.set`).
- **`then()` and cancel**: cancelled/reverted animations never resolve their promise; don't `await` an animation
  you might cancel without a fallback.
- **v3 snippets don't work**: `anime({ targets })`, `easing:`, `anime.timeline()`, `direction: 'alternate'` are v3;
  use `animate(targets, {...})`, `ease:`, `createTimeline()`, `alternate: true`.
- **SSR**: importing is safe (it checks `typeof window`), but only create animations in the browser.
- **Bundle size**: the UMD bundle includes everything (~131 KB min). With a bundler, import from `animejs` and let
  tree-shaking drop unused modules, or use subpath imports.

## 在本仓库使用

前端是单文件 `3.0/builder/templates/template.html`：原生 JS、无打包；`route()` 按 hash 调 `vOverview`、`vReview`
等函数，用 `v.innerHTML=...` 重绘 `#view`；`3.0/builder/build.py` 与 `2.0/builder/build.py` 用 `str.replace`
替换 `__DATA__` 等占位符，分别写出 `3.0/dist/index.html` 和 `2.0/dist/index.html`，`file://` 打开、可能离线。

**先看是否需要库。** 模板已有原生 WAAPI 小工具（搜 `const RMO=matchMedia`）：`RMO`（减少动态查询）、
`anim(el,keyframes,opts)`、`growIn`/`growOut`。简单淡入位移用它即可。需要时间线编排、复杂 `stagger`（网格、
从中心扩散）、SVG 描边/路径/变形、文字拆分、数值滚动时再引入 anime.js。

**引入方式（推荐内联）：**

1. 取 `animejs@5.0.1/dist/bundles/anime.umd.min.js`（约 131 KB，gzip 约 46 KB；也是 package.json 里
   `unpkg`/`jsdelivr` 字段指向的文件）：`curl -fsSLo /tmp/anime.js https://cdn.jsdelivr.net/npm/animejs@5.0.1/dist/bundles/anime.umd.min.js`。
2. 在数据 `<script>`（`const RAW=__DATA__...`）之后、主 `<script>` 之前插入
   `<script>…anime.umd.min.js 原文（自带 MIT 版权头）…</script>`，全局变量为 `anime`。
3. 内联前检查：`grep -c '</script' /tmp/anime.js` 为 0，`grep -oE '__(DATA|SRC|HOL|META|ADS|ETL|FIN|ORIG|CHECKS|LEGACY)__' /tmp/anime.js`
   无输出（构建对整个模板做字符串替换）。5.0.1 已核对两项都为 0。
4. 3.0、2.0 两个 `build.py` 都读这个模板，改完两边都重建并打开检查控制台；`2.0/builder/page_patch.py`
   对 `vLegacy` 中几行做精确匹配，不要改那几行。

CDN `<script src="…/anime.umd.min.js">` 只在确定联网时用；离线时 `window.anime` 不存在，代码需判断后跳过。

**接入示例：** 放在主脚本 `anim`/`growIn` 定义之后，在 `route()` 末尾 `paintRTM();` 后追加 `viewAnime(v,k);`。

```js
/* 视图入场（anime.js）：每次 route() 重绘后调用；减少动态或缺库时直接跳过 */
let VA=null;
function viewAnime(v,k){
  if(VA){VA.cancel();VA=null}                     // 旧视图的 DOM 已被 innerHTML 换掉，停掉旧动画
  if(RMO.matches||!window.anime)return;
  const {animate,stagger,utils}=anime;
  const sel={overview:'.grid5 .lc',review:'.rv-head .rv-k'}[k];
  const cs=sel?[...v.querySelectorAll(sel)]:[];
  if(!cs.length)return;
  cs.forEach(c=>c.style.transition='none');      // .lc 有 transition:.15s（all），逐帧写样式时会拖影
  VA=animate(cs,{opacity:[0,1],y:[8,0],duration:280,ease:'out(3)',delay:stagger(40),
    onComplete:self=>{utils.cleanInlineStyles(self);cs.forEach(c=>c.style.transition='')}});  // 交还给 .lc:hover
}
```

要点：时长单位是毫秒；`cleanInlineStyles` 去掉动画写入的内联 `transform/opacity`，`.lc:hover` 的上浮才能生效；
`vFin` 已用原生 `anim` 做入场，同一元素不要再叠 anime.js；视图内局部重绘（如 `$('#fbody').innerHTML=body()`）
不经过 `route()`，需要时在那里单独调用。
