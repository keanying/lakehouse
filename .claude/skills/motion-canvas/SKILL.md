---
name: motion-canvas
description: Motion Canvas is a TypeScript library plus a Vite-based browser editor for code-driven 2D animation videos. Scenes are generator functions (makeScene2D + function* / yield*) that animate JSX nodes (Rect, Circle, Txt, Line, Layout, Code, Img, Camera) through signals and tweens (all, chain, sequence, delay, waitFor, waitUntil). You preview and scrub them on an editor timeline, then render them to an image sequence or an MP4 through the FFmpeg exporter. Use it for programmatic explainer or code-walkthrough videos when you want TypeScript, live hot reload and a timeline, such as a data pipeline (source → ODS → DWD → DWS → ADS) being drawn, a bar chart growing, SQL code morphing, or a lineage graph with camera moves. Triggers include Motion Canvas, motion-canvas, makeScene2D, yield*, code animation, explainer video, animated video, presentation, 代码动画, 动画视频, 讲解视频, 渲染视频, 时间轴, 数据流动画. Don't use it for UI motion inside a web page; for that use Motion or anime.js, for numbers only use Shifty or TweenJS (legacy CreateJS), for interactive canvas apps use Konva, for 3D in HTML use Lume, to play After Effects JSON use Lottie, and to encode GIFs in the browser use gifenc. For React-based, data-driven or templated video, or server-side batch rendering, use Remotion. For math or diagram explainers written in Python, especially with LaTeX, use Manim.
---

# Motion Canvas

Source: https://github.com/motion-canvas/motion-canvas · documented version **3.17.2** (`@motion-canvas/core`, `2d`, `ui`,
`vite-plugin`, `ffmpeg`, `create`) · license **MIT**. The `@motion-canvas/ffmpeg` exporter package is licensed **GPLv3**.
Docs: https://motion-canvas.io/docs.

## Install and project structure

You need **Node.js >= 16** (per the quickstart) and a modern browser, because rendering happens in the browser editor. You don't need a system ffmpeg: the
FFmpeg exporter installs a static binary through `ffmpeg-ffprobe-static`.

```bash
npm init @motion-canvas@latest     # prompts: name, path, TS/JS, exporters (Image sequence, Video (FFmpeg))
# if npm < 8.15.1 breaks the above: npm exec @motion-canvas/create@latest
cd my-animation && npm install
npm start                          # = vite; editor at http://localhost:9000/
# add the video exporter later:
npm install --save @motion-canvas/ffmpeg
```

The scaffold (`packages/create/template-2d-ts`) looks like this:
```
my-animation/
  package.json        # scripts: start/serve = vite, build = tsc && vite build
  vite.config.ts      # plugins: [motionCanvas(), ffmpeg()]
  tsconfig.json       # extends @motion-canvas/2d/tsconfig.project.json (sets JSX runtime)
  public/             # static assets
  src/project.ts      # makeProject({scenes: [...]})
  src/project.meta    # editor settings (JSON): background, resolution, fps, exporter  — commit it
  src/scenes/example.tsx + example.meta   # scene + its time events/seed
  src/motion-canvas.d.ts
```

```ts
// vite.config.ts
import {defineConfig} from 'vite';
import motionCanvas from '@motion-canvas/vite-plugin';
import ffmpeg from '@motion-canvas/ffmpeg';
export default defineConfig({plugins: [motionCanvas(), ffmpeg()]});
// motionCanvas({project: './src/project.ts' | [...], output: './output'})  — defaults shown

// src/project.ts
import {makeProject} from '@motion-canvas/core';
import pipeline from './scenes/pipeline?scene';     // the ?scene suffix is required
export default makeProject({scenes: [pipeline]});  // also: name, variables, audio, plugins, experimentalFeatures
```

## Core concepts

```tsx
import {Circle, makeScene2D} from '@motion-canvas/2d';
import {all, createRef, waitFor} from '@motion-canvas/core';

export default makeScene2D(function* (view) {        // view = root View2D (a Rect); view.fill('#111') sets the bg
  const c = createRef<Circle>();
  view.add(<Circle ref={c} size={140} x={-300} fill="#e13238" />);
  yield* all(c().position.x(300, 1).to(-300, 1), c().fill('#e6a700', 1).to('#e13238', 1));
  yield* waitFor(0.5);
});
```

- **Generators.** `yield` ends the current frame. `yield* task` plays the task to completion. A tween that is created but not yielded does nothing.
- **Coordinates.** Pixels, origin at the centre, **y points down**. The default size is 1920×1080. Preview runs at 30 fps and rendering at 60 fps (set in `project.meta`).
- **Signals.** Every node property is a signal. `node.prop()` reads it, `node.prop(v)` sets it, and `node.prop(v, seconds, timing?, interp?)` returns a tween.
  You can chain `.to(v, s)`, and `DEFAULT` resets a property. `createSignal(initial)` makes your own signal, and `createSignal(() => a() * 2)` (or
  `createComputed`) makes a derived one. Pass a function as a prop, as in `height={() => v() * 3}`, to bind it reactively, then tween the source signal.
  Complex types have their own signal factories, for example `Vector2.createSignal`.
- **Refs.** `createRef<T>()` is read with `ref()`. `createRefArray<T>()` is an array that is also a ref: pass the same ref to many nodes. `makeRef(obj, key)` stores into an object field.
- **Flow** (from `@motion-canvas/core`): `all(...tasks)` runs in parallel and `any(...)` finishes with the first task. `chain(...tasks|callbacks)` runs tasks in series.
  `sequence(delaySec, ...tasks)` staggers starts and `delay(sec, task)` delays one. `waitFor(sec)` pauses, and `waitUntil('event')` creates a **time event** you can drag
  on the editor timeline (stored in `scene.meta`). `loop(n, i => task)` repeats, `run(function* () {...})` runs a generator, and `beginSlide('name')` adds presentation mode.
- **Tweening.** `tween(seconds, value => {...})` gives you a raw 0→1 progress. `map(from, to, t)` maps a range, and `Color.lerp` and `Vector2.lerp`/`arcLerp` interpolate.
  Property tweens default to `easeInOutCubic`. Other timings include `linear`, the `easeIn|Out|InOut` × `Sine|Quad|Cubic|Quart|Quint|Expo|Circ|Back|Elastic|Bounce`
  family, and `spring(PlopSpring, from, to, v => node.x(v))`.
- **Nodes** (from `@motion-canvas/2d`):
  - `Node` is a plain group with position, rotation, scale, opacity and zIndex. `Layout` adds flexbox: set `layout` on the root, then `direction`, `gap`, `padding`, `alignItems`,
    `justifyContent`. Layout nodes also expose cardinal signals `top/bottom/left/right/middle/topLeft…` in parent space, and an `offset` origin, where
    `[0, 1]` is the bottom edge.
  - `Rect` (`radius`, `smoothCorners`), `Circle` (`startAngle/endAngle`), `Line` (`points`, `radius`) and `Spline`/`Path`/`Polygon`/`Ray` are all
    curves with `start`/`end` (0–1, for drawing on), `startOffset`/`endOffset`, `startArrow`/`endArrow` and `arrowSize`. Every shape has `fill`, `stroke`, `lineWidth`, `lineDash`.
  - `Txt` (`text` or children, `fontSize`, `fontFamily`, `fontWeight`, `fill`; tweening `text` types it out), `Img` (`src`; import the file or use `/public` paths),
    `Video`, `SVG`, `Latex` (`tex`), `Code` and `Camera` (`centerOn(node|pos, s)`, `zoom`, `reset(s)`, `followCurve`).
  - Node methods: `add`, `insert`, `remove`, `findFirst/findAll(is(Rect))`, `moveToTop`, `reparent`, `save()/restore(s)`, `clone()`.
- **Code.** `<Code code={...} />`. Animate it with `code().code('new', s)`, the `code().code.append(s)\`…\`` / `.prepend` / `.replace(range, 'x', s)` / `.insert` / `.remove` methods,
  and `code().selection(code().findFirstRange('x'), s)`. For syntax colours, set `Code.defaultHighlighter = new LezerHighlighter(parser)` in `project.ts`
  (`npm i @lezer/javascript`, `@lezer/python`, …).

## Rendering and export

- Open the editor, then go to **Video Settings** in the sidebar, where you can set background, range, resolution, fps, scale, colour space and exporter. Click **RENDER**.
- **Image sequence** is the built-in exporter. It writes PNG/JPEG/WebP frames to `output/<projectName>/000000.png` and supports `groupByScene`. The project name is
  the project file's name (`project`) unless you set `name` in `makeProject`. The camera icon saves a single still under `output/still/…`.
- **Video (FFmpeg)** (`@motion-canvas/ffmpeg`) writes `output/<projectName>.mp4` (H.264 yuv420p, optional fast start and audio).
  It produces MP4 only. For GIF or WebM, convert the MP4 or the PNG sequence with a system ffmpeg:
  `ffmpeg -framerate 30 -i output/project/%06d.png -vf "fps=15,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" out.gif`
  or `ffmpeg -i output/project.mp4 -c:v libvpx-vp9 -b:v 0 -crf 34 out.webm`.
- **There is no CLI renderer.** Rendering happens inside the browser page. To render headless, do what the repo's e2e test (`packages/e2e`) does:
  start Vite, open the editor in a Playwright browser, click `#render` and wait for `#render:not([data-rendering="true"])`.
  The exporter, fps and resolution come from `src/project.meta`. Video Settings is the default sidebar tab.
  ```js
  // render.mjs — npm i -D playwright && npx playwright install chromium (not part of the scaffold)
  import {chromium} from 'playwright'; import {createServer} from 'vite';
  const server = await (await createServer({configFile: './vite.config.ts'})).listen();
  const page = await (await chromium.launch()).newPage();
  await page.goto(`http://localhost:${server.config.server.port}/`);
  await page.click('#render');
  await page.waitForSelector('#render[data-rendering="true"]');
  await page.waitForSelector('#render:not([data-rendering="true"])', {timeout: 0});
  process.exit(0);
  ```

## Recipes

These use the scene template above. Imports: nodes come from `@motion-canvas/2d`, and flow/signals/easing from `@motion-canvas/core`.

**1. Pipeline being drawn: source → ODS → DWD → DWS → ADS**
```tsx
const LAYERS = [['Source', '#475467'], ['ODS', '#7a5af8'], ['DWD', '#0e9384'], ['DWS', '#3a5bd9'], ['ADS', '#d92d78']];
export default makeScene2D(function* (view) {
  view.fill('#f3f4ef');
  const boxes = createRefArray<Rect>();
  const links = createRefArray<Line>();
  const GAP = 360, X0 = -((LAYERS.length - 1) * GAP) / 2;
  view.add(LAYERS.map(([name, c], i) => (
    <Rect ref={boxes} x={X0 + i * GAP} width={250} height={110} radius={16} opacity={0}
          fill={c + '22'} stroke={c} lineWidth={4}>
      <Txt text={name} fill={c} fontSize={44} fontWeight={700} />
    </Rect>
  )));
  view.add(LAYERS.slice(1).map((_, i) => (
    <Line ref={links} points={[() => boxes[i].right(), () => boxes[i + 1].left()]}
          stroke="#1b2233" lineWidth={5} endArrow arrowSize={14} startOffset={8} endOffset={8} end={0} />
  )));
  yield* boxes[0].opacity(1, 0.4);
  for (let i = 0; i < links.length; i++) {
    yield* links[i].end(1, 0.5);
    yield* boxes[i + 1].opacity(1, 0.3);
  }
  yield* sequence(0.1, ...boxes.map(b => b.scale(1.1, 0.2).to(1, 0.2)));
});
```

**2. Bar chart growing, with live value labels**
```tsx
const DATA = [['Q1', 120], ['Q2', 180], ['Q3', 150], ['Q4', 240]] as const;
export default makeScene2D(function* (view) {
  const BASE = 300, SCALE = 2;
  const vals = DATA.map(() => createSignal(0));
  view.add(<Line points={[[-640, BASE], [640, BASE]]} stroke="#888" lineWidth={3} />);
  view.add(DATA.map(([label], i) => {
    const x = -450 + i * 300;
    return (
      <Node>
        <Rect x={x} y={BASE} offset={[0, 1]} width={160} height={() => vals[i]() * SCALE} fill="#3a5bd9" radius={8} />
        <Txt x={x} y={() => BASE - vals[i]() * SCALE - 36} text={() => vals[i]().toFixed(0)} fill="#ddd" fontSize={36} />
        <Txt x={x} y={BASE + 44} text={label} fill="#aaa" fontSize={32} />
      </Node>
    );
  }));
  yield* sequence(0.15, ...DATA.map(([, v], i) => vals[i](v, 0.8, easeOutCubic)));
  yield* waitFor(1);
});
```

**3. Derived signal: a total that follows the bars.** Add `const total = createSignal(() => vals.reduce((s, v) => s + v(), 0));`
and `<Txt y={-420} text={() => 'Total ' + total().toFixed(0)} fill="#fff" fontSize={56} />`. It updates every frame without any tween of its own.

**4. SQL code morphing**
```tsx
export default makeScene2D(function* (view) {
  const code = createRef<Code>();
  view.add(<Code ref={code} fontSize={40} fill="#e2e8f0" fontFamily="JetBrains Mono, monospace"
                 code={'SELECT id, amt\nFROM ods_order'} />);
  yield* waitFor(0.5);
  yield* code().code.prepend(0.6)`INSERT INTO dwd_order\n`;
  yield* code().code.append(0.6)`\nWHERE dt = '2026-12-01'`;
  yield* code().code.replace(code().findFirstRange('ods_order'), 'ods_order_di', 0.6);
  yield* code().selection(code().findFirstRange('dwd_order'), 0.6);
  yield* code().selection(DEFAULT, 0.6);
});
```

**5. Camera: zoom into one lineage node**
```tsx
export default makeScene2D(function* (view) {
  const cam = createRef<Camera>();
  const nodes = createRefArray<Circle>();
  view.add(
    <Camera ref={cam}>
      {range(6).map(i => <Circle ref={nodes} size={90} x={-400 + (i % 3) * 400} y={i < 3 ? -150 : 150} fill="#0e9384" />)}
    </Camera>,
  );
  yield* all(cam().centerOn(nodes[4], 1), cam().zoom(2.5, 1));
  yield* nodes[4].fill('#d92d78', 0.4);
  yield* cam().reset(1);
});
```

**6. A dot flowing along a link, with a time event**
```tsx
const link = createRef<Line>();
const t = createSignal(0);
view.add(<Line ref={link} points={[[-600, 0], [0, -200], [600, 0]]} radius={80} stroke="#7a5af8" lineWidth={6} />);
view.add(<Circle size={36} fill="#d92d78" position={() => link().getPointAtPercentage(t()).position} />);
yield* waitUntil('flow');                   // drag this marker on the timeline to re-time
yield* t(1, 2, linear);
```

**7. Flexbox layout instead of manual x/y**
```tsx
view.add(
  <Layout layout direction="row" gap={60} alignItems="center">
    {['ODS', 'DWD', 'DWS'].map(n => <Rect padding={30} radius={12} fill="#3a5bd9"><Txt text={n} fill="#fff" /></Rect>)}
  </Layout>,
);
```
Children of a layout are positioned by flexbox, so tween `width`, `padding` or `opacity` on them, not `x` or `y`.

## Pitfalls

- If you forget `yield*`, nothing animates. If you write `yield` without `*` before a generator, it runs in the background (fire-and-forget), so you then need `waitFor`.
- Leaving out the `?scene` suffix in the `project.ts` import breaks the editor and hot reload.
- `lineWidth` defaults to `0` and there is no default fill, so a `Line` without `lineWidth`/`stroke` is invisible. Always set `fill` on `Txt`.
- The project background defaults to transparent (`background: null`). Set it in Video Settings, in `project.meta` (`shared.background`), or with `view.fill(...)`.
- Rendering is browser-only, with no Node CLI. Previewing at a lower fps or scale doesn't change the render settings, which are separate and live in `project.meta`.
- Fonts come from the browser. Load web or local fonts through a CSS file imported in `project.ts` (see `docs/advanced/custom-font`). In a headless
  container, CJK text needs a CJK font installed (`fc-list :lang=zh`), or `Txt` renders tofu.
- `Code` has no highlighting until you set `Code.defaultHighlighter`. SQL is not in the docs' grammar list.
- Keep every `@motion-canvas/*` package on the same version. The scaffolder writes `@motion-canvas/ffmpeg: ^1.1.0` while the other packages are at `^3.17.2`.
  If the exporter misbehaves, run `npm i @motion-canvas/ffmpeg@^3.17.2`.
- Changing the resolution doesn't rescale your scene: positions are in pixels. Use the Scale setting instead, or design for the final resolution.
- Don't tween `x`/`y` of children inside a layout. Cardinal signals (`right()`) are in parent space, so connect nodes that share a parent.

## 在本仓库使用

本仓库（`/home/user/lakehouse`）是数仓字典项目。前端只有一个自包含 HTML：`3.0/builder/templates/template.html`，由 Python 的 `3.0/builder/build.py`、`2.0/builder/build.py` 内联数据后生成 `3.0/dist/index.html`、`2.0/dist/index.html`（`file://` 打开，可能离线，没有 Node/Vite 构建链）。**Motion Canvas 不嵌入页面**：它的运行时依赖 Vite 和编辑器，只适合作为独立的旁路项目产出视频。

**适合做什么**
- 分层讲解：Source → ODS → DWD → DWS → ADS 逐段连线（配方 1，颜色取自模板 `:root` 的 `--SRC --ODS --DWD --DIM --DWS --ADS`，背景 `--bg:#f3f4ef`）。
- 血缘讲解：字段沿血缘线流动，镜头推近到某张表（配方 5、6）。
- 财报/指标流程：季度柱状图生长、合计联动（配方 2、3），以及 ODS→DWD 加工 SQL 的逐步变化（配方 4）。
- 需要边看边调节奏时（拖动 `waitUntil` 时间点、配旁白音频），选 Motion Canvas 比 Manim 更顺手。

**建议目录**（独立 npm 项目，不进入 Python build）
```
media/motion-canvas/            # npm init @motion-canvas@latest 生成于此
  src/scenes/layers.tsx  lineage.tsx  report.tsx
  output/                       # 渲染产物，加入 .gitignore；只把挑选后的 mp4/webm/gif 拷到 media/ 下
```
`node_modules/` 和 `output/` 不要提交；`src/project.meta`、`*.meta` 要提交（里面存分辨率、帧率和时间点）。

**产物放哪 / 怎么链接**
- 首选：在 README 或文档里用相对路径链接 `media/layers.mp4`；Markdown 预览不支持视频时再给一个转好的 GIF。
- 如果确实要放进字典页面：只能在 `template.html` 里加 `<video autoplay muted loop playsinline src="data:video/webm;base64,...">`，并且只在文件很小（建议 < 300 KB：短、720p 以下、webm）时这样做。否则会让两个 dist 页面一起变大。外链文件在离线 `file://` 场景下可能找不到。改模板后要重建 2.0 和 3.0 两个页面。

**云端容器检查**（容器可能没有浏览器、ffmpeg 或中文字体）
```bash
node -v && npm -v                    # 需要 Node >= 16
ffmpeg -version | head -1            # FFmpeg 导出器自带静态 ffmpeg；这里只用于转 GIF/WebM
npx playwright --version             # 无头渲染需要（见上文 render.mjs），装浏览器：npx playwright install chromium
fc-list :lang=zh | head -3           # Txt 里写中文需要
```
没有浏览器时，Motion Canvas 无法渲染，只能写代码，交给本地机器去渲染。纯 Python 环境里做讲解视频，优先考虑 `manim` skill。
