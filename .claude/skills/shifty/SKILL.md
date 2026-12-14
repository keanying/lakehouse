---
name: shifty
description: Shifty is a tiny (~16 KB minified, ~5 KB gzip), dependency-free TypeScript tweening engine. It interpolates numbers, and numbers inside strings such as colours, "10px" or transform strings, from one state to another over time with easing, and calls your render function each frame. It touches no DOM itself, so you decide what to draw (DOM styles, canvas, SVG, WebGL, chart values, text counters). It has pause/resume/seek, Promise support (await), a per-frame interpolate() for scrubbing, and a Scene for grouping. Use it when you need lightweight, renderer-agnostic number tweening or want to build your own animation layer. Triggers include tween, tweening, interpolate, easing, lerp, animate a number, count up, progress animation, canvas animation, shifty, 补间, 缓动, 插值, 数值动画, 数字滚动, 进度动画, 画布动画, 轻量动画. Don't pick it when you want DOM/CSS handled for you with stagger, timelines, scroll triggers or springs (motion or anime.js), for React enter/exit/layout animation (motion), for legacy CreateJS/EaselJS stages (TweenJS), for canvas scene graphs and hit-testing (Konva), 3D scenes (Lume), designer After Effects files (Lottie), GIF encoding (gifenc), or rendering videos (Motion Canvas, Manim, Remotion).
---

# Shifty

Source: https://github.com/jeremyckahn/shifty · documented version **3.0.9** (npm `shifty`) · license **MIT**.

## Install

```bash
npm install shifty
```

```js
import { tween, Tweenable, interpolate, Scene, setBezierFunction } from 'shifty'
```

- Browser build (webpack UMD, global `shifty`): `https://cdn.jsdelivr.net/npm/shifty@3.0.9/dist/shifty.js`
  (~16 KB minified, ~5 KB gzip). It is the package's `browser` field and the `unpkg`/`default` condition of
  `exports["."]`; Node gets `dist/shifty.node.js` / `dist/shifty.node.mjs`.
- ESM from a CDN: `import { tween } from 'https://cdn.jsdelivr.net/npm/shifty@3.0.9/+esm'` (jsDelivr-generated
  wrapper around the package, not a file in it).

## Core concepts

- A **Tweenable** holds a state object (`{ x: 0, color: '#f00' }`) and tweens it `from` → `to` over `duration`
  **milliseconds** (default 500) with `easing` (default `'linear'`).
- Shifty is **retained-mode**: it calls `render(state, timeElapsed, data)` only when the state changes (not while
  paused, not during `delay` except one call at start). You write the state to wherever it should appear.
- **Strings**: numbers inside strings are tweened (`'translateX(0px)'`, `'rgb(0,0,0)'`, `'#fff'`). Both ends need
  the same format and number count. Hex colours come out as `rgb(...)`.
- **Easing**: a name from `Tweenable.easing`, a function `(t) => t`, a per-property object
  `{ x: 'easeOutQuad', y: 'bounce' }`, a cubic-bezier array `[x1, y1, x2, y2]`, or for a string property a
  space-separated list applied to its numbers in order.
- **Promises**: a Tweenable is thenable; `await tween(...)` resolves `{ state, data, tweenable }` on completion.
- One shared `requestAnimationFrame` loop (falls back to `setTimeout` outside browsers) drives all tweens.

## Main API (verified in `src/tweenable.ts`, `src/types.ts`, `src/interpolate.ts`, `src/scene.ts`)

```ts
tween(config?: TweenableConfig): Tweenable                 // = new Tweenable().tween(config), starts now
new Tweenable(initialState?: TweenState, config?: TweenableConfig)
  .tween(config?)   .setConfig(config)   .pause()   .resume()   .seek(ms)
  .stop(gotoEnd = false)     // stop; resolves the promise / calls `finish`; gotoEnd sets state to `to` (no render)
  .cancel(gotoEnd = false)   // stop and REJECT the promise; `finish` is not called
  .state  .setState(state)  .isPlaying  .hasEnded  .data(newData?)  .dispose()
  .then(onFulfilled?, onRejected?)  .catch(fn)  .finally(fn)

interface TweenableConfig {
  from?: TweenState; to?: TweenState; duration?: number /* ms, 500 */; delay?: number /* ms */
  easing?: string | EasingFunction | Record<string, string | EasingFunction> | [number, number, number, number]
  start?: (state, data) => void
  render?: (state, timeElapsed, data) => void
  finish?: ({ state, data, tweenable }) => void           // replaced by .then() if you call it
  data?: object; promise?: typeof Promise
}

interpolate(from, to, position /* 0..1 */, easing = 'linear', delay = 0): state   // pure, no timing
new Scene(...tweenables)  .add(t) .remove(t) .empty() .tween() .pause() .resume() .stop(gotoEnd) .isPlaying .promises
setBezierFunction(name, x1, y1, x2, y2)                   // registers Tweenable.easing[name]
Tweenable.easing                                          // extend with your own (t) => t functions
Tweenable.setScheduleFunction(fn)                         // swap requestAnimationFrame (tests, custom loops)
shouldScheduleUpdate(false)                               // stop the shared loop (e.g. Jest open handles)
```

Built-in easing names: `linear`, `easeIn/Out/InOutQuad`, `...Cubic`, `...Quart`, `...Quint`, `...Sine`,
`...Expo`, `...Circ`, `easeOutBounce`, `easeInBack`, `easeOutBack`, `easeInOutBack`, `elastic`, `swingFromTo`,
`swingFrom`, `swingTo`, `bounce`, `bouncePast`, `easeFromTo`, `easeFrom`, `easeTo`.

## Recipes

### 1. Move an element with transforms

```js
const el = document.querySelector('#box')
tween({
  from: { x: 0, s: 1 }, to: { x: 200, s: 1.2 }, duration: 400, easing: 'easeOutCubic',
  render: ({ x, s }) => { el.style.transform = `translateX(${x}px) scale(${s})` },
})
```

### 2. Count up a number (formatted)

```js
tween({ from: { n: 0 }, to: { n: 1234 }, duration: 800, easing: 'easeOutQuad',
  render: ({ n }) => { el.textContent = Math.round(n).toLocaleString() } })
```

### 3. Chain with await, reuse one Tweenable

```js
const t = new Tweenable({ x: 0 }, { duration: 300, easing: 'easeInOutSine', render: ({ x }) => draw(x) })
await t.tween({ to: { x: 100 } })
await t.tween({ to: { x: 0 } })      // from defaults to the current state
t.dispose()
```

### 4. Canvas: tween values, draw every render

```js
const ctx = canvas.getContext('2d')
tween({ from: { r: 0, c: '#2f3a12' }, to: { r: 60, c: '#c6ef4e' }, duration: 600, easing: 'easeOutBack',
  render: ({ r, c }) => { ctx.clearRect(0, 0, canvas.width, canvas.height); ctx.fillStyle = c
    ctx.beginPath(); ctx.arc(80, 80, r, 0, Math.PI * 2); ctx.fill() } })
```

### 5. Scrub by scroll or a slider with interpolate()

```js
const from = { x: 0, o: 0 }, to = { x: 300, o: 1 }
slider.oninput = () => { const { x, o } = interpolate(from, to, slider.value / 100, 'easeInOutQuad')
  el.style.transform = `translateX(${x}px)`; el.style.opacity = o }
```

### 6. Custom curve and per-property easing

```js
setBezierFunction('snappy', 0.2, 0.8, 0.2, 1)
tween({ from: { x: 0, y: 0 }, to: { x: 100, y: 50 }, easing: { x: 'snappy', y: 'easeOutBounce' }, render: s => draw(s) })
```

## Pitfalls

- **ms, not seconds.** Default duration is 500 ms, default easing `linear` (not an ease-out).
- **You own rendering**: write `transform`/`opacity` for DOM, not `top`/`left`/`width`; never read layout
  (`offsetWidth`, `getBoundingClientRect`) inside `render`.
- **Promises**: `cancel()` rejects; an `await`ed tween that gets cancelled throws, so wrap it in `try/catch` or
  use `stop()` (resolves). Each `.then()` call makes a new promise and replaces the previous resolver, so attach
  one `then` per tween run. `.then()` also replaces `finish`.
- **render is retained-mode**: nothing is drawn while paused or during the delay (except one initial render),
  so canvas apps that clear every frame must redraw themselves while a tween is paused.
- **String tweens** need matching structure on both ends (`'translate(0px, 0px)'` → `'translate(10px, 20px)'`);
  they are slower than raw numbers. Prefer numbers and build the string in `render`.
- **Cleanup**: keep the Tweenable and call `stop()`/`cancel()` when its DOM goes away; `dispose()` long-lived
  instances. `Scene` does not auto-remove finished tweenables.
- **Reduced motion**: no built-in handling. Check `matchMedia('(prefers-reduced-motion: reduce)')` and render
  the final state directly (or `tween({ ..., duration: 0 })`).
- **SSR/Node**: works in Node (`setTimeout` loop); only touch the DOM inside `render` on the client. In Jest,
  call `shouldScheduleUpdate(false)` after tests to avoid open-handle warnings.

## 在本仓库使用

前端是单文件 `3.0/builder/templates/template.html`：原生 JS、无打包；`route()` 按 hash 调 `vOverview`、`vReview`
等，用 `v.innerHTML=...` 重绘 `#view`；`3.0/builder/build.py`、`2.0/builder/build.py` 用 `str.replace` 替换
`__DATA__` 等占位符后分别写出 `3.0/dist/index.html`、`2.0/dist/index.html`，`file://` 打开、可能离线。

**定位。** 模板已有原生 WAAPI 小工具（搜 `const RMO=matchMedia`：`RMO`、`anim()`、`growIn`/`growOut`），
DOM 淡入位移优先用它。Shifty 体积最小（约 16 KB），适合「只要数值」的场景：总览/核对页大数字滚动、
自绘 SVG/画布（如血缘图连线、条形）里的数值过渡、按滚动或滑块 `interpolate()` 取中间值。

**引入方式（推荐内联）：**

1. 取 `shifty@3.0.9/dist/shifty.js`：`curl -fsSLo /tmp/shifty.js https://cdn.jsdelivr.net/npm/shifty@3.0.9/dist/shifty.js`。
2. 删掉文件末尾的 `//# sourceMappingURL=shifty.js.map` 一行（离线时 DevTools 会去找不存在的 map），
   在数据 `<script>`（`const RAW=__DATA__...`）之后、主 `<script>` 之前插入
   `<script>/*! Shifty 3.0.9 | MIT | github.com/jeremyckahn/shifty */ …</script>`，全局变量 `shifty`。
3. 检查：`grep -c '</script' /tmp/shifty.js` 为 0，`grep -oE '__(DATA|SRC|HOL|META|ADS|ETL|FIN|ORIG|CHECKS|LEGACY)__' /tmp/shifty.js`
   无输出（构建对整个模板做字符串替换）。3.0.9 已核对两项都为 0。
4. 模板被 3.0/2.0 两个 `build.py` 共用，两边都重建并检查控制台；`2.0/builder/page_patch.py` 精确匹配
   `vLegacy` 里的几行，不要改那几行。CDN `<script src>` 只在确定联网时用，离线时 `window.shifty` 不存在要跳过。

**接入示例（数字滚动 + 卡片入场）：** 放在主脚本 `anim` 定义之后，在 `route()` 末尾 `paintRTM();` 后追加
`viewShifty(v,k);`。

```js
/* 视图动效（Shifty）：每次 route() 重绘后调用；减少动态或缺库时直接跳过 */
let VS=[];
function viewShifty(v,k){
  VS.forEach(t=>t.stop());VS=[];                       // 旧 DOM 已被 innerHTML 换掉，停掉旧补间
  if(RMO.matches||!window.shifty)return;
  const {tween}=shifty;
  // 1) 核对页 .rv-k 里的大数字从 0 滚到目标值（<b> 只含数字）
  v.querySelectorAll('.rv-head .rv-k b').forEach(b=>{const n=+b.textContent;if(!(n>0))return;
    VS.push(tween({from:{n:0},to:{n},duration:600,easing:'easeOutCubic',render:({n})=>{b.textContent=Math.round(n)}}))});
  // 2) 总览分层卡片交错入场
  if(k!=='overview')return;
  v.querySelectorAll('.grid5 .lc').forEach((c,i)=>{
    c.style.transition='none';c.style.opacity=0;          // .lc 有 transition:.15s（all），逐帧写样式前先关掉
    VS.push(tween({from:{o:0,y:8},to:{o:1,y:0},delay:i*40,duration:280,easing:'easeOutCubic',
      render:({o,y})=>{c.style.opacity=o;c.style.transform=`translateY(${y}px)`},
      finish:()=>{c.style.opacity='';c.style.transform='';c.style.transition=''}}));  // 交还给 .lc:hover
  });
}
```

要点：时长单位是毫秒；Shifty 不碰 DOM，样式全由 `render` 写，结束时在 `finish` 里清掉内联样式；
`vFin` 已用原生 `anim`，同一元素不要再叠；减少动态时直接显示最终值（这里就是不做任何事）。
