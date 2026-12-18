---
name: lume
description: Lume is a set of HTML custom elements (`<lume-scene>`, `<lume-box>`, `<lume-sphere>`, `<lume-point-light>`, `<lume-camera-rig>`, `<lume-gltf-model>` and more) for declarative 3D on top of Three.js, with optional CSS3D so real DOM content can sit in 3D space. It is reactive through Solid.js signals, and property functions provide per-frame animation. Use it for 3D scenes, product or model viewers (glTF, FBX, OBJ), 3D-transformed HTML panels and WebGL backgrounds when you want markup instead of imperative Three.js. Triggers include 3D, WebGL, three.js, custom elements, web components, glTF model viewer, camera rig, lights, shadows, Lume, 3D 场景, 三维, 模型展示, 立体, 3D 卡片, 自定义元素, 光照. It is alpha software (0.3.0-alpha.x), so don't pick it for production-critical work. Don't use it for 2D canvas graphics or diagrams (Konva), DOM or UI animation (motion, anime.js), raw tweening (shifty, TweenJS), designer After Effects files (Lottie), GIF encoding (gifenc) or video rendering (Motion Canvas, Manim, Remotion).
---

# Lume

Source: https://github.com/lume/lume · documented version **0.3.0-alpha.46** · license **MIT**.

**Alpha status.** Pre-1.0, with frequent API churn between alphas. Pin the exact version. Some doc comments disagree with the code: `Box`'s comment says phong-material, but the code sets `initialBehaviors = {geometry: 'box', material: 'physical'}`. Trust the source over the docs.

## Install

```bash
npm install lume three     # three is a peer dependency (>=0.139.0); "type":"module", main = dist/index.js
```

```js
import 'lume'   // importing defines all <lume-*> elements (unless globalThis.$lume = { autoDefineElements: false })
import { Element3D, Scene, Motor, createEffect, createSignal, createRoot } from 'lume'
```

Lume ships **ESM only**: no UMD or global build. `dist/index.js` imports bare specifiers (`three`, `solid-js`, `@lume/element`, `classy-solid`, `element-behaviors`, `lowclass`, `james-bond`, `regexr`, `@lume/eventful`, `@lume/autolayout`, `@lume/three-projected-material`). Without a bundler, use one of these:

```html
<!-- jsDelivr's "+esm" endpoint bundles lume's own code and rewrites the bare imports to pinned CDN URLs
     (for 0.3.0-alpha.46 it resolves solid-js@1.9.7, three@0.177.0, @lume/element@0.16.0, …). Online only. -->
<script type="module">
  import 'https://cdn.jsdelivr.net/npm/lume@0.3.0-alpha.46/+esm'
</script>
```

Alternatively, write an `<script type="importmap">` that maps every bare specifier above to `node_modules/...` or CDN files, then `import 'lume'`. Don't copy `examples/importmap.js` from the repo: it is dev-only and makes network calls. The lume module alone is about 285 KB minified (about 52 KB gzipped). Add three.js and Solid on top, so expect roughly 1 MB of JS before compression.

## Core concepts

- **`<lume-scene>`** is the root. It fills its parent by default (`sizeMode` `proportional proportional`, `size` `1 1`), so give the parent a CSS height. The `webgl` attribute enables Three.js rendering, `enable-css` (default true) keeps the CSS3D layer, and `perspective` defaults to 800. Other scene attributes: `background-color`, `background-opacity`, `background`/`environment` (image URLs), `fog-mode`, `shadow-mode`, `physically-correct-lights`, `camera-near` and `camera-far`.
- **`Element3D`** is the base class of every `<lume-*>` node. Shared attributes:
  - `position`, `rotation` (degrees) and `scale`, each given as `"x y z"`;
  - `size` with `size-mode` (`literal`/`proportional`, or `l`/`p`);
  - `align-point` (anchor in the parent, 0..1) and `mount-point` (own pivot, 0..1);
  - `origin`, `opacity`, `visible` and `debug`.
  The coordinate system is CSS-like: +Y is down, and units are CSS px.
- **Meshes**: `lume-box`, `lume-sphere`, `lume-plane`, `lume-torus`, `lume-rounded-rectangle`, `lume-shape`, `lume-line`, `lume-points`, `lume-instanced-mesh` and `lume-mixed-plane` (DOM content plus WebGL). Geometry and material come from **behaviors**: `has="sphere-geometry phong-material"`. Material attributes sit on the element: `color`, `wireframe`, `sidedness`, `material-opacity`, `cast-shadow`, `receive-shadow`, plus maps per material.
- **Lights**: `lume-ambient-light`, `lume-directional-light`, `lume-point-light` and `lume-spot-light`, with `color`, `intensity`, `cast-shadow`, `shadow-map-width`/`-height`, `distance`, `decay`, `angle` and `penumbra`.
- **Cameras**: `<lume-perspective-camera active fov near far zoom>`, or `<lume-camera-rig active distance min-distance max-distance interactive>` (orbit, drag and scroll-dolly). Children can use `slot="camera-child"`.
- **Models**: `lume-gltf-model` (`src`, `center-geometry`, DRACO), `lume-fbx-model`, `lume-obj-model`, `lume-collada-model` and `lume-3ds-model`. They emit `MODEL_LOAD`, `MODEL_ERROR` and `PROGRESS` via `el.on(name, cb)`.
- **Escape hatch**: `el.three` is the underlying `THREE.Object3D` and `el.threeCSS` is the CSS3D object; `scene.three` is the `THREE.Scene`.

## Reactivity and animation (verified in src/core/PropertyAnimator.ts, Motor.ts, xyz-values/XYZValues.ts)

- The `x`, `y` and `z` of each `position`/`rotation`/`scale`/`size` are **Solid signals**, and attributes map to properties. Reading `el.position.x` inside `createEffect` makes the effect track it.
- **Property functions** run once per frame until they return `false`:
  - XYZ properties: `el.rotation = (x, y, z, time, dt) => [x, y + dt * 0.05, z]`.
  - Single values: `el.opacity = (value, time) => number | false`.
  - Setting a plain value removes the function.
- **`Motor.addRenderTask((time, dt) => { ... })`** registers a frame loop. Return `false` to stop it, or call `Motor.removeRenderTask(fn)`. `Motor.once(fn)` runs once. Lume renders on demand, only when something changed or a task is running.

## Recipes

### 1. Minimal WebGL scene with a camera, lights and a box

```html
<div style="height: 400px">
  <lume-scene webgl shadow-mode="pcfsoft" background-color="#f3f4ef" background-opacity="1">
    <lume-ambient-light intensity="0.4"></lume-ambient-light>
    <lume-point-light position="300 -300 400" intensity="1" cast-shadow></lume-point-light>
    <lume-perspective-camera active position="0 0 900"
      align-point="0.5 0.5" fov="50"></lume-perspective-camera>
    <lume-box id="box" size="150 150 150" align-point="0.5 0.5" mount-point="0.5 0.5 0.5"
      rotation="30 30 0" color="#0e9384"></lume-box>
    <lume-plane size="800 800" rotation="90 0 0" position="0 120 0"
      align-point="0.5 0.5" mount-point="0.5 0.5" color="#e3e6ec" receive-shadow></lume-plane>
  </lume-scene>
</div>
<script type="module">import 'https://cdn.jsdelivr.net/npm/lume@0.3.0-alpha.46/+esm'</script>
```

### 2. Orbit camera instead of a fixed camera

```html
<lume-camera-rig active align-point="0.5 0.5" distance="900" min-distance="300" max-distance="2000"></lume-camera-rig>
```

### 3. Per-frame rotation that respects reduced motion

```js
const box = document.getElementById('box')
const reduce = matchMedia('(prefers-reduced-motion: reduce)')
const spin = (x, y, z, t, dt) => [x, y + dt * 0.03, z]
const apply = () => { box.rotation = reduce.matches ? [30, 30, 0] : spin } // plain value cancels the function
apply(); reduce.addEventListener('change', apply)
```

### 4. Signals drive the scene

```js
import { createRoot, createSignal, createEffect } from 'lume'
const dispose = createRoot(dispose => {
  const [layer, setLayer] = createSignal(0)
  createEffect(() => { box.position.y = -layer() * 120 })       // re-runs when layer() changes
  createEffect(() => console.log('box x is now', box.position.x)) // XYZ components are signals too
  window.setLayer = setLayer
  return dispose
})
// later: dispose() stops the effects
```

### 5. Build elements from JavaScript

```js
const scene = document.querySelector('lume-scene')
for (const [i, color] of ['#475467', '#7a5af8', '#0e9384', '#3a5bd9'].entries()) {
  const s = document.createElement('lume-sphere')
  s.size = [60, 60, 60]; s.mountPoint = [0.5, 0.5, 0.5]; s.alignPoint = [0.5, 0.5]
  s.position = [(i - 1.5) * 140, 0, 0]; s.setAttribute('color', color)
  scene.append(s)
}
```

### 6. Load a glTF model, then tweak it in Three.js

```js
model.on('MODEL_LOAD', () => model.three.traverse(o => { if (o.isMesh) o.castShadow = o.receiveShadow = true }))
model.on('MODEL_ERROR', err => console.error(err))
```

## Pitfalls

- **Cleanup.** Removing an element from the DOM runs `disconnectedCallback`, which stops its effects and disposes its Three.js objects (`disposeObject`). Remove the `<lume-scene>` element itself rather than clearing its children piecemeal. Remove your own `Motor` tasks and `createRoot` disposers yourself. Each scene holds a WebGL context, and browsers cap them (often around 16), so don't create scenes per re-render.
- **Sizing.** A zero-height parent gives an invisible scene. Remember that +Y points down, so a light at `y = -300` sits above the scene.
- **HiDPI.** The WebGL renderer calls `setPixelRatio(devicePixelRatio)`. A full-screen scene at a ratio of 3 is costly; limit scene size, or set `el.scene.three` and renderer options yourself via the escape hatch.
- **file:// and CORS.** ES module scripts (`<script type="module" src>` and `import` of relative files) don't load from `file://` in Chrome. Textures and models (`src`, `background`, `environment`) need http(s) with CORS, or `data:`/`blob:` URLs. Offline single-file use needs a prebundled IIFE, which requires a bundler such as esbuild.
- **Performance.** Every Element3D is also a DOM element with CSS3D transforms. For hundreds of objects, use `<lume-instanced-mesh>` and set `enable-css="false"` on the scene when you only render WebGL. Shadows (`cast-shadow`, large `shadow-map-width`) are expensive.
- **Reduced motion.** Lume doesn't read `prefers-reduced-motion`. Gate property functions, Motor tasks and `lume-camera-rig` momentum (`interactive`, `dynamic-dolly`, `dynamic-rotation`) yourself.
- **Alpha.** Expect renamed attributes between alphas: `shadowmapType` is already an alias of `shadowMode`, and `initialPolarAngle` an alias of `verticalAngle`. Pin the version and read the source of the version you ship.

## 在本仓库使用

前端是单文件 `3.0/builder/templates/template.html`：原生 JS、经典 `<script>`、无打包器、无 import map；build 用字符串替换内联数据后写出 `3.0/dist/index.html` 与 `2.0/dist/index.html`，通过 `file://` 打开，可能离线。

**结论：不适合，不建议引入。**
- **无法离线内联**：Lume 只有 ESM，依赖 three、solid-js、@lume/element 等十余个包，没有 UMD/IIFE 产物。`file://` 下 `<script type="module" src>` 和相对路径 `import` 都会被 Chrome 拦截。要做到单文件离线，必须先用 esbuild 之类把 `lume`+`three` 打成一个 IIFE（未压缩约 1 MB 以上），再内联进模板，而本仓库刻意没有前端构建链。CDN 方式（`import 'https://cdn.jsdelivr.net/npm/lume@0.3.0-alpha.46/+esm'`）只在联网时可用，还要拉几十个模块。
- **没有需求**：页面是数仓字典、表清单、字段、DDL、指标口径和血缘图（DOM 实现，常量 `LG`，函数 `linLayout`/`linGraph`/`linBind`）。这些都是读文字、查表、看二维依赖。3D 会降低可读性：遮挡、需要转视角，中文表名和字段名在 3D 中也不清晰。
- 一个想得到的「玩具」用法：总览页的分层示意（`--SRC --ODS --DWD --DIM --DWS --ADS` 六种颜色各一块板叠成楼层）。这完全可以用 CSS 3D transform 实现，零依赖，不值得为此引入 three.js。
- 如果将来真的要做 3D 演示，应放在单独的 http 托管页面（有打包），不要放进这个离线单文件模板；同时注意 alpha 版本要锁定精确版本号。
