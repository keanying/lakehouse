---
name: motion
description: Motion (formerly Framer Motion) is a DOM/UI animation library with a vanilla JS API (animate, scroll, inView, stagger, hover, press, scopeMotion, animateLayout) and a React API (motion.div, AnimatePresence, layout/layoutId, whileInView, useScroll). It runs a hybrid engine (Web Animations API where it can, JS otherwise) with springs, sequences, scroll-linked and enter/exit animations. Use it for UI transitions on HTML/SVG elements, list/card entrance with stagger, scroll-triggered reveals, layout (FLIP) transitions, and almost any animation in a React app. Triggers include animate, transition, spring, stagger, scroll animation, inView, layout animation, enter/exit, AnimatePresence, framer-motion, motion/react, 动画, 动效, 过渡, 入场动画, 退场动画, 弹簧, 交错, 滚动动画, 布局动画, 缓动. Don't pick it when you only need to interpolate numbers for a custom renderer (shifty), when a legacy CreateJS/EaselJS stage is involved (TweenJS), when you need anime.js-specific features such as text splitting, SVG morph/line drawing helpers or a draggable with physics (anime.js), for canvas scene graphs and hit-testing (Konva), 3D scenes (Lume), designer After Effects files (Lottie), GIF encoding (gifenc), or rendering videos (Motion Canvas, Manim, Remotion).
---

# Motion

Source: https://github.com/motiondivision/motion · documented version **15.0.2** (npm `motion`, released 2026-12-08) · license **MIT**.

Longer option tables: `references/api.md`.

## Install

```bash
npm install motion          # vanilla: import from "motion"; React: import from "motion/react"
```

- ESM from a CDN (jsDelivr bundles the package on the fly, so this is a jsDelivr URL, not a file in the package):
  `import { animate, stagger } from "https://cdn.jsdelivr.net/npm/motion@15.0.2/+esm"`
- UMD/IIFE build, global `Motion` (rollup `output.name: "Motion"` in `packages/motion/rollup.config.mjs`):
  `https://cdn.jsdelivr.net/npm/motion@15.0.2/dist/motion.js` (minified, ~207 KB, ~71 KB gzip).
  `dist/motion.dev.js` (~850 KB) is the unminified development build with warnings.
  The UMD bundle contains the whole vanilla API (`Motion.animate`, `Motion.scroll`, `Motion.inView`,
  `Motion.stagger`, `Motion.scopeMotion`, `Motion.animateLayout`, ...), not the React components.
- `framer-motion` is the same code under its old name; for new code import from `motion` / `motion/react`.

## Core concepts

- **Times are in seconds** (`duration: 0.3`, `stagger(0.05)`), unlike anime.js/Shifty/TweenJS (milliseconds).
- **Independent transforms**: `x`, `y`, `scale`, `rotate`, `skewX`... animate separately and are composed into
  one `transform`. Plain CSS properties (`opacity`, `backgroundColor`, `width`) and CSS variables also work.
- **Hybrid engine**: opacity, transform, filter, clip-path run through WAAPI (off the main thread) when possible;
  other values run on Motion's frame loop. Colours, units and `"auto"` are converted for you.
- **Keyframes**: a value or an array (`opacity: [0, 1]`); `null` as the first keyframe means "current value".
- **Default transitions**: physical values (`x`, `scale`...) default to a spring, others to a 0.3 s ease;
  set `type: "spring"` with `stiffness`/`damping`/`mass`, or `visualDuration` + `bounce`.
- **Controls**: in v15 `animate()` returns a `Timeline` with `play()`, `pause()`, `stop()` (freeze at the current
  value), `cancel()` (back to the initial state), `complete()` (jump to the end), `time`, `speed`, `duration`,
  `progress`, `finished`, and it is thenable (`await animate(...)`).
- **Scopes** (`scopeMotion`) collect every animation, scroll/inView listener and gesture started inside them, so one
  `scope.stop()` / `scope.cancel()` cleans up a whole view.

## Main API (vanilla, `import { ... } from "motion"`)

```ts
animate(elementOrSelector, keyframes, options?): Timeline     // DOM / SVG
animate(object | object[], keyframes, options?): Timeline     // plain JS objects (three.js via motion/three)
animate(from: number | string, to, { onUpdate, ...options }): Timeline  // a single value
animate(sequence: Segment[], options?): Timeline               // [[el, kf, { at }], ...]
stagger(each = 0.1, { startDelay, from: "first"|"last"|"center"|"edges"|"random"|index, ease, grid: [cols, rows] })
inView(elOrSelector, (element, entry) => void | onLeave, { root, margin, amount: "some"|"all"|0..1 }): () => void
scroll(onScroll: (progress, info) => void | animation, { container, target, axis: "x"|"y", offset }): () => void
hover(elOrSelector, (element, event) => void | onHoverEnd, options?): () => void
press(elOrSelector, (element, event) => void | onPressEnd, options?): () => void
resize(callback) / resize(elOrSelector, callback): () => void
scopeMotion(root?, setup?: (scope) => void | cleanup, { transition, matchMedia }): MotionScope
animateLayout(scopeOrUpdateDom, updateDom?, options?)   // FLIP for elements with data-layout / data-layout-id
```

Options (`animate` third argument): `duration`, `delay` (number or `stagger()`), `ease` (`"linear"`,
`"easeIn"`, `"easeOut"`, `"easeInOut"`, `"circIn"`..., `"backOut"`, `"anticipate"`, `[x1,y1,x2,y2]`, or a function),
`type` (`"tween"`/`"spring"`/`"inertia"`), `repeat`, `repeatType` (`"loop"`/`"reverse"`/`"mirror"`),
`repeatDelay`, `times`, `onUpdate`, `onComplete`, `reduceMotion`, plus per-value overrides
(`{ opacity: { duration: 0.2 } }`). Sequence segments accept `at`: a time, `"<"` (with previous),
`"+0.2"`/`"-0.2"` (relative to previous end) or a label.

`MotionScope`: `run(fn)`, `bind(fn)`, `ignore(fn)`, `stop()` (stop all, keep styles), `cancel()` (stop all and
restore each element's original inline `style`), `refresh()`, `state`, `media`. `matchMedia` accepts a media query
or shorthands such as `"motion"` (no reduced-motion preference), `"reducedMotion"`, `">=800"`, `"dark"`, `"!touch"`.

## Recipes

### 1. Staggered entrance

```js
import { animate, stagger } from "motion"
animate(".card", { opacity: [0, 1], y: [12, 0] }, { duration: 0.35, ease: "easeOut", delay: stagger(0.05) })
```

### 2. Reveal on scroll, once

```js
import { animate, inView } from "motion"
inView(".section", (el) => {
  animate(el, { opacity: [0, 1], y: [24, 0] }, { duration: 0.5 })
}, { amount: 0.3 })            // return a function from the callback to also run on leave
```

### 3. Scroll-linked progress bar inside a scrolling container

```js
import { animate, scroll } from "motion"
const stop = scroll(animate("#bar", { scaleX: [0, 1] }, { ease: "linear" }), { container: document.querySelector("#view") })
// later: stop()
```

### 4. Count up a number

```js
animate(0, 1234, { duration: 0.8, ease: "easeOut", onUpdate: v => { el.textContent = Math.round(v).toLocaleString() } })
```

### 5. Sequence

```js
const tl = animate([
  ["#title", { opacity: [0, 1] }, { duration: 0.3 }],
  ["li", { x: [-16, 0], opacity: [0, 1] }, { delay: stagger(0.04), at: "-0.1" }],
])
await tl            // or tl.pause(), tl.time = 0.2, tl.cancel()
```

### 6. One scope per view, reduced motion respected, one-call cleanup

```js
import { scopeMotion, animate, inView, stagger } from "motion"
const scope = scopeMotion("#panel", () => {
  animate("li", { opacity: [0, 1] }, { delay: stagger(0.03) })   // "li" resolves inside #panel
  inView(".lazy", el => { animate(el, { opacity: [0, 1] }) })
}, { matchMedia: "motion" })      // setup only runs without prefers-reduced-motion
// when the panel is removed: scope.stop()  (or scope.cancel() to restore inline styles)
```

### 7. Hover/press micro-interaction

```js
import { animate, hover, press } from "motion"
hover(".btn", el => { animate(el, { scale: 1.04 }); return () => animate(el, { scale: 1 }) })
press(".btn", el => { animate(el, { scale: 0.96 }); return () => animate(el, { scale: 1 }) })
```

## React API (`import { ... } from "motion/react"`)

For React projects only (not for this repo's template).

```tsx
import { motion, AnimatePresence, MotionConfig } from "motion/react"

<MotionConfig reducedMotion="user">               {/* default is "never": opt in to the OS setting */}
  <AnimatePresence mode="popLayout" initial={false}>
    {items.map(item => (
      <motion.li key={item.id} layout
        initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.95 }}
        transition={{ type: "spring", visualDuration: 0.3, bounce: 0.2 }} />
    ))}
  </AnimatePresence>
</MotionConfig>
```

- `motion.<tag>` props: `initial`, `animate`, `exit`, `transition`, `variants` (+ `custom`), `whileHover`,
  `whileTap`, `whileFocus`, `whileDrag`, `whileInView` + `viewport={{ once, amount, margin, root }}`, `drag`,
  `layout` (`true | "position" | "size"`), `layoutId` (shared-element transition), `onAnimationComplete`.
- `AnimatePresence` props: `mode` (`"sync" | "wait" | "popLayout"`), `initial`, `custom`, `onExitComplete`,
  `propagate`. Direct children need a stable, unique `key`; exiting elements get `inert` in v15.
- `LayoutGroup` groups `layout` siblings that affect each other; `Reorder.Group`/`Reorder.Item` for drag-to-reorder.
- Hooks: `useAnimate()` → `[scopeRef, animate]` (animations cleaned up on unmount), `useInView(ref, opts)`,
  `useScroll({ container, target, offset })` → `scrollYProgress`, `useTransform`, `useSpring`, `useMotionValue`,
  `useMotionValueEvent`, `useReducedMotion()`.
- Bundle size: `motion` components fetch their layout and drag code on first use (v15). For the smallest bundle use
  `m` + `<LazyMotion features={domAnimation}>` (or `domMax` for layout/drag).
- Server components (Next.js App Router): `motion/react` is a client module; import `motion` from
  `"motion/react-client"` in a server component, or put the animated part in a `"use client"` file.

## Pitfalls

- **Units**: seconds, not ms. `duration: 300` is five minutes.
- **Animate transforms and opacity**, not `top`/`left`/`width`/`height`/`margin`: those trigger layout each frame.
  For size/position changes use `animateLayout` (vanilla) or `layout` (React), which animate via transforms.
- **Inline styles stay** after an animation. A finished `y` leaves `transform` inline and overrides a
  stylesheet `:hover { transform: ... }`; remove it in `.then()` if the CSS needs it back.
- **CSS `transition: all`** on the same element fights a JS-driven animation (each frame re-transitions);
  set `style.transition = "none"` while animating or animate a child.
- **Cleanup**: `animate`, `inView`, `scroll`, `hover`, `press` all return something to stop (`.stop()`/`.cancel()`
  or a function). Elements replaced via `innerHTML` keep their observers and animations alive until stopped; a
  `scopeMotion` per view makes this one call.
- **Reduced motion**: vanilla `animate()` does not reliably skip animation for you. Check
  `matchMedia("(prefers-reduced-motion: reduce)")`, pass `reduceMotion: true` (makes transform/layout values instant),
  or use `scopeMotion(..., { matchMedia: "motion" })`. In React set `<MotionConfig reducedMotion="user">`.
- **Flash of final state**: if the element can paint before the animation starts, give explicit start keyframes
  (`[0, 1]`) or render it hidden first.
- **SSR**: vanilla functions touch `window`/`document`; call them only in the browser (e.g. `useEffect`). In React,
  `initial` is rendered into the server HTML; `initial={false}` starts at `animate` values.
- **Many elements**: pass one selector/NodeList to a single `inView`/`animate` call rather than one call per
  element; thousands of JS-driven (non-WAAPI) values per frame will drop frames. Prefer opacity/transform so they
  stay on the compositor.

## 在本仓库使用

前端是单文件 `3.0/builder/templates/template.html`：原生 JS、无框架无打包，`route()` 按 hash 调
`vOverview`/`vFin`/`vTables`... 等函数，用 `v.innerHTML=...` 整块重绘 `#view`；`3.0/builder/build.py` 用
`str.replace` 替换 `__DATA__`、`__META__` 等占位符后写出 `3.0/dist/index.html`，`2.0/builder/build.py`
读同一个模板（经 `page_patch.py` 打补丁）写出 `2.0/dist/index.html`；页面走 `file://`、可能离线。

**先看是否需要库。** 模板里已有一套原生 WAAPI 小工具（搜 `const RMO=matchMedia`）：`RMO` 是
`prefers-reduced-motion` 查询，`anim(el,keyframes,opts)` 在减少动态时直接返回 `null`，`growIn`/`growOut`
做展开收起，`vFin` 的分段入场就是这么做的。简单淡入、位移用它即可，零体积。需要弹簧、`stagger`、
序列/时间线、`inView`/`scroll` 联动、数值滚动、FLIP 布局动画时再引入 Motion。

**引入方式（推荐内联，离线可用）：**

1. 取 UMD 压缩包 `motion@15.0.2/dist/motion.js`（约 207 KB，gzip 约 71 KB；`dist/index.html` 本身 7.8 MB / 12.7 MB，
   增量可接受）：`curl -fsSLo /tmp/motion.js https://cdn.jsdelivr.net/npm/motion@15.0.2/dist/motion.js`，
   或 `npm pack motion@15.0.2` 后取 `package/dist/motion.js`。
2. 放进模板：在 `const RAW=__DATA__...` 那个数据 `<script>` 之后、主 `<script>` 之前，新增
   `<script>/*! motion 15.0.2 | MIT | github.com/motiondivision/motion */ …文件内容… </script>`，全局变量是 `Motion`。
3. 内联前检查：`grep -c '</script' /tmp/motion.js` 必须为 0；`grep -oE '__(DATA|SRC|HOL|META|ADS|ETL|FIN|ORIG|CHECKS|LEGACY)__' /tmp/motion.js`
   必须无输出（构建对整个模板做字符串替换，库里若含占位符会被数据替换掉）。15.0.2 两项都已核对为 0。
4. 模板被 3.0 和 2.0 共用：两边都重建（`cd 3.0/builder && python3 build.py`，`cd 2.0/builder && python3 build.py`），
   两个页面都打开看控制台。`2.0/builder/page_patch.py` 对 `vLegacy` 里几行做精确匹配并 `assert`，不要改那几行。

CDN 方式（`<script src="https://cdn.jsdelivr.net/npm/motion@15.0.2/dist/motion.js"></script>`）只适合确定联网的场景；
离线打开时 `Motion` 不存在，代码要写成 `if(!window.Motion)return` 自动降级。

**接入示例（贴合现有代码风格）：** 放在主脚本里 `anim`/`growIn` 定义之后；在 `route()` 末尾
`...[k](v,a,b);paintRTM();` 后追加 `viewFx(v,k);`。

```js
/* 视图入场动效（Motion）：每次 route() 重绘后调用；减少动态 / 离线缺库时直接跳过 */
let VFX=null;
function viewFx(v,k){
  if(VFX){VFX.stop();VFX=null}                 // 上一视图的动画、inView 监听一次性停掉
  if(RMO.matches||!window.Motion)return;
  const {scopeMotion,animate,inView,stagger}=Motion;
  const sel={overview:'.grid5 .lc',review:'.rv-head .rv-k'}[k];
  if(!sel)return;
  VFX=scopeMotion(v,()=>{
    const cs=[...v.querySelectorAll(sel)];
    cs.forEach(c=>c.style.transition='none');  // .lc 有 transition:.15s（all），动画期间先关掉
    animate(cs,{opacity:[0,1],y:[8,0]},{duration:.28,ease:'easeOut',delay:stagger(.04)})
      .then(()=>cs.forEach(c=>{c.style.transition='';c.style.removeProperty('transform')}));  // 交还给 .lc:hover
    // #view.scroll 自己滚动：长列表按需入场，root 用 v
    inView(v.querySelectorAll('.card.sec'),el=>{animate(el,{opacity:[0,1]},{duration:.25})},{root:v,amount:.2});
  });
}
```

要点：时长单位是秒；`.lc:hover` 用 `transform` 上浮，所以结束后移除内联 `transform`；`vFin` 已用原生 `anim`
做入场，不要对同一元素再叠 Motion；视图内部局部重绘（如 `$('#fbody').innerHTML=body()`）不经过 `route()`，
需要时在那里单独调用。
