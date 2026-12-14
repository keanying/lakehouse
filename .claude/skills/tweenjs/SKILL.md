---
name: tweenjs
description: TweenJS (CreateJS suite, gskinner) is a small (~27 KB minified, ~9 KB gzip) chainable tweening library for numeric properties of any JavaScript object — Tween.get(obj).wait(200).to({x:300}, 400, Ease.quadOut).call(fn) — with Timeline grouping, labels, loop/bounce/reverse, timeScale, a shared Ticker and plugins (MotionGuidePlugin included; CSSPlugin and others are separate source files). It was built for EaselJS/Adobe Animate canvas content but works with plain objects. Use it when maintaining or extending CreateJS/EaselJS/Adobe Animate HTML5 Canvas output, or when you want a dependency-free, ES5, chain-style tween of plain object properties in a classic script. Triggers include TweenJS, CreateJS, EaselJS, Adobe Animate canvas, createjs.Tween, Tween.get, Ticker, Ease.quadOut, motion guide, 补间, 缓动, 链式补间, 时间轴, 舞台动画, 画布动画. Don't pick it for new DOM/CSS UI animation (motion or anime.js handle styles, transforms, stagger and scroll), for React (motion), when you just need a modern tiny promise-based number tween (shifty), for canvas scene graphs without CreateJS (Konva), 3D scenes (Lume), designer After Effects files (Lottie), GIF encoding (gifenc), or rendering videos (Motion Canvas, Manim, Remotion).
---

# TweenJS

Source: https://github.com/CreateJS/TweenJS · documented version **1.0.2** (npm `tweenjs`, published 2017-09-18;
the bundled file reports `createjs.TweenJS.version === "1.0.0"`) · license **MIT**.

The project is in maintenance: the GitHub default branch was last changed in 2021, and `@createjs/tweenjs`
2.0.0-beta.4 (ES modules) is a never-finished beta. This skill documents the 1.0 global-script API.

## Install

```bash
npm install tweenjs     # ships lib/tweenjs.js and lib/tweenjs.min.js only (no ESM, no plugins folder)
```

- Script tag (the package's `jsdelivr` field): `https://cdn.jsdelivr.net/npm/tweenjs@1.0.2/lib/tweenjs.min.js`
  (~27 KB minified, ~9 KB gzip). Same file as `https://code.createjs.com/1.0.0/tweenjs.min.js`.
- It is a classic script, not UMD/ESM: every file starts with `this.createjs = this.createjs || {}` and then uses
  the global `createjs`. Load it with a normal `<script>` (not `type="module"`, where top-level `this` is undefined).
  Bundlers treat it as CommonJS where `this` is `module.exports`, so `createjs` is not defined; either keep it as a
  global script or shim `this` to `window`.
- The bundle contains `Event`, `EventDispatcher`, `Ticker`, `Tween`, `Timeline`, `Ease` and `MotionGuidePlugin`.
  `CSSPlugin`, `ColorPlugin`, `RelativePlugin`, `RotationPlugin` live only in the repo under `src/tweenjs/plugins/`
  (e.g. `https://cdn.jsdelivr.net/gh/CreateJS/TweenJS@1.0.2/src/tweenjs/plugins/CSSPlugin.js`); load them after
  the bundle and call `createjs.CSSPlugin.install()`.
- If EaselJS is also on the page (or you use the combined `createjs.min.js`), don't load a second Ticker/TweenJS.

## Core concepts

- A **Tween** targets one object and is a list of **steps** (`to`, `wait`; have duration; deterministic) and
  **actions** (`call`, `set`, `play`, `pause`; run between steps). Chaining builds the list; the tween starts
  playing on the next tick.
- **Durations are milliseconds** (or ticks with `useTicks: true`). Eases take one argument, the ratio 0..1.
- The global **Ticker** drives all tweens. Default: `setTimeout` at 50 ms (20 fps). Set
  `createjs.Ticker.timingMode = createjs.Ticker.RAF` for smooth 60 fps.
- Without a plugin, TweenJS only writes **plain properties** on the target (`obj.x = 12`). Tweening a DOM element's
  `left` sets `el.left`, not `el.style.left`. For DOM, tween a proxy object and write styles in `change`, or use
  CSSPlugin.
- **Timeline** synchronises several tweens, adds labels, and loops/plays them as one.

## Main API (verified in `src/tweenjs/*.js`)

```js
createjs.Tween.get(target, { loop: 0 | n | -1, reversed, bounce, timeScale: 1, paused, position, useTicks,
                             ignoreGlobalPause, override, onChange, onComplete, pluginData }) → Tween
tween.to(props, duration = 0, ease = Ease.linear)   tween.wait(duration, passive?)   tween.set(props, target?)
tween.call(fn, params?, scope?)   tween.label(name)   tween.play(otherTween?)   tween.pause(otherTween?)  // sequenced actions!
tween.paused = true | false        // immediate pause/resume (removes from / adds to the ticker)
tween.setPosition(ms, ignoreActions?, jump?)   tween.gotoAndPlay(msOrLabel)   tween.gotoAndStop(msOrLabel)
tween.position  tween.duration  tween.rawPosition  tween.loop  tween.reversed  tween.bounce  tween.timeScale
tween.addEventListener("change" | "complete", handler)   tween.target
createjs.Tween.removeTweens(target)   createjs.Tween.removeAllTweens()   createjs.Tween.hasActiveTweens(target?)
new createjs.Timeline({ tweens: [...], labels: { name: ms }, loop, paused, ... })
  .addTween(t)  .removeTween(t)  .gotoAndPlay(label)  .setPosition(ms)  .tweens
createjs.Ease.linear | quadIn/Out/InOut | cubic.. | quart.. | quint.. | sineIn.. | backIn.. | circIn.. | bounceIn..
            | elasticIn.. ; factories Ease.get(-1..1), Ease.getPowIn/Out/InOut(pow), Ease.getBackIn(amount),
            Ease.getElasticOut(amplitude, period)
createjs.Ticker.timingMode = Ticker.RAF | Ticker.RAF_SYNCHED | Ticker.TIMEOUT;  Ticker.framerate;  Ticker.paused
createjs.MotionGuidePlugin.install();  tween.to({ guide: { path: [x0,y0, cx,cy,x1,y1, ...], orient: "auto" } }, ms)
```

## Recipes

### 1. Chain on a plain object, render yourself

```js
createjs.Ticker.timingMode = createjs.Ticker.RAF
const s = { x: 0, a: 1 }
createjs.Tween.get(s, { onChange: () => { el.style.transform = `translateX(${s.x}px)`; el.style.opacity = s.a } })
  .to({ x: 300 }, 400, createjs.Ease.quadOut)
  .wait(300)
  .to({ a: 0 }, 250)
  .call(() => el.remove())
```

### 2. Restart cleanly on the same target

```js
createjs.Tween.get(s, { override: true }).to({ x: 0 }, 200)   // removes earlier tweens of s
```

### 3. Loop, ping-pong, speed

```js
const t = createjs.Tween.get(dot, { loop: -1, bounce: true, timeScale: 0.5 }).to({ y: 80 }, 600, createjs.Ease.sineInOut)
// later: t.paused = true   (not t.pause(), which only queues a pause action at the end of the chain)
```

### 4. Timeline with labels

```js
const tl = new createjs.Timeline({
  tweens: [createjs.Tween.get(a).to({ x: 100 }, 300), createjs.Tween.get(b).wait(150).to({ x: 100 }, 300)],
  labels: { start: 0, mid: 300 }, paused: true,
})
tl.gotoAndPlay('start')
```

### 5. Count up a number

```js
const c = { n: 0 }
createjs.Tween.get(c, { onChange: () => { el.textContent = Math.round(c.n).toLocaleString() } })
  .to({ n: 1234 }, 800, createjs.Ease.cubicOut)
```

### 6. DOM styles with CSSPlugin (extra file)

```js
createjs.CSSPlugin.install()                 // after loading src/tweenjs/plugins/CSSPlugin.js
el.style.top = '10px'                        // needs an inline start value to know the unit
createjs.Tween.get(el).to({ top: 120 }, 500, createjs.Ease.backOut)
```

### 7. EaselJS display object

```js
createjs.Ticker.addEventListener('tick', stage)   // stage redraws every tick
createjs.Tween.get(shape).to({ x: 400, alpha: 0.5, rotation: 90 }, 1000, createjs.Ease.elasticOut)
```

## Pitfalls

- **`tween.pause()` / `tween.play()` are queued actions**, not controls. Use the `paused` property to stop now.
- **20 fps by default**: set `Ticker.timingMode = Ticker.RAF` (or `RAF_SYNCHED` + `framerate`).
- **Ticker never stops** once the first tween registers it; idle cost is one rAF/timeout per frame. Don't call
  `Ticker.reset()` to stop it (tweens would no longer be ticked).
- **Stacked tweens**: a new `Tween.get(obj)` runs alongside existing ones on the same property; pass
  `override: true` or call `Tween.removeTweens(obj)` first.
- **DOM**: without CSSPlugin nothing is styled. Write `transform`/`opacity` in `change`; avoid `top`/`left`/
  `width` (layout each frame). Accessing missing properties on DOM elements is slow, another reason to use proxies.
- **Cleanup**: when the view is destroyed, set `paused = true` (or `Tween.removeTweens(target)`) so callbacks don't
  run against detached elements; `Tween.removeAllTweens()` clears everything.
- **Reduced motion**: no built-in handling. Check `matchMedia('(prefers-reduced-motion: reduce)')` and set final
  values directly (or `tween.setPosition(tween.duration)`).
- **README is partly outdated**: `css: true` and `loop: true` are 0.x options; 1.0 uses CSSPlugin and `loop: -1`.
- **SSR**: needs `window`; load and run it only in the browser.

## 在本仓库使用

前端是单文件 `3.0/builder/templates/template.html`：原生 JS、无打包；`route()` 按 hash 调 `vOverview`、`vReview`
等，用 `v.innerHTML=...` 重绘 `#view`；`3.0/builder/build.py`、`2.0/builder/build.py` 用 `str.replace` 替换
`__DATA__` 等占位符后分别写出 `3.0/dist/index.html`、`2.0/dist/index.html`，`file://` 打开、可能离线。

**定位。** 本仓库没有 CreateJS/EaselJS，新加动效一般不选 TweenJS：DOM 淡入位移用模板里现成的原生 WAAPI
工具（搜 `const RMO=matchMedia`：`RMO`、`anim()`、`growIn`/`growOut`），要编排/交错用 motion 或 anime.js，
只要数值用 shifty。只有在已有 CreateJS 代码、或偏好 ES5 链式写法时才用它。

**引入方式（推荐内联）：**

1. 取 `tweenjs@1.0.2/lib/tweenjs.min.js`（约 27 KB，gzip 约 9 KB）：
   `curl -fsSLo /tmp/tweenjs.js https://cdn.jsdelivr.net/npm/tweenjs@1.0.2/lib/tweenjs.min.js`。
2. 在数据 `<script>`（`const RAW=__DATA__...`）之后、主 `<script>` 之前插入普通 `<script>…</script>`
   （不能是 `type="module"`），全局变量 `createjs`。文件自带 MIT 版权头，保留即可。
3. 检查：`grep -c '</script' /tmp/tweenjs.js` 为 0，`grep -oE '__(DATA|SRC|HOL|META|ADS|ETL|FIN|ORIG|CHECKS|LEGACY)__' /tmp/tweenjs.js`
   无输出（构建对整个模板做字符串替换）。1.0.2 已核对两项都为 0。CSSPlugin 不在这个文件里，下面的例子也不需要它。
4. 3.0/2.0 两个 `build.py` 共用模板，两边都重建并检查控制台；`2.0/builder/page_patch.py` 精确匹配 `vLegacy`
   里的几行，不要改那几行。CDN 只在确定联网时用，离线时 `window.createjs` 不存在要跳过。

**接入示例（代理对象 + change 写样式）：** 放在主脚本 `anim` 定义之后，在 `route()` 末尾 `paintRTM();` 后追加
`viewTween(v,k);`。

```js
/* 视图入场（TweenJS）：每次 route() 重绘后调用；减少动态或缺库时直接跳过 */
if(window.createjs)createjs.Ticker.timingMode=createjs.Ticker.RAF;   // 默认 setTimeout 20fps
let VT=[];
function viewTween(v,k){
  VT.forEach(t=>t.paused=true);VT=[];                // 立即停（t.pause() 只是排队动作）
  if(RMO.matches||!window.createjs||k!=='overview')return;
  const {Tween,Ease}=createjs;
  v.querySelectorAll('.grid5 .lc').forEach((c,i)=>{
    const s={o:0,y:8};
    c.style.transition='none';c.style.opacity=0;      // .lc 有 transition:.15s（all），逐帧写样式前先关掉
    VT.push(Tween.get(s,{
      onChange:()=>{c.style.opacity=s.o;c.style.transform=`translateY(${s.y}px)`},
      onComplete:()=>{c.style.opacity='';c.style.transform='';c.style.transition=''}  // 交还给 .lc:hover
    }).wait(i*40).to({o:1,y:0},280,Ease.cubicOut));
  });
}
```

要点：时长单位是毫秒；TweenJS 不懂 CSS，靠 `onChange` 写 `opacity`/`transform`；结束后清掉内联样式；
`vFin` 已用原生 `anim`，同一元素不要再叠。
