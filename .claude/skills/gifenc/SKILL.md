---
name: gifenc
description: gifenc is a small (about 9 KB), fast, pure-JavaScript GIF encoder for the browser and Node. It quantizes RGBA pixels to a 256-colour palette (PnnQuant), maps pixels to palette indices, and LZW-encodes frames into an animated or still GIF, with control over per-frame palettes, delay, loop count and 1-bit transparency. Use it to turn canvas frames, a Konva stage, a chart, or any ImageData into a downloadable GIF, possibly split across Web Workers. Triggers include GIF, animated GIF, export GIF, record canvas to GIF, encode frames, quantize palette, gifenc, 动图, GIF 导出, 导出动图, 录制画布, 帧序列, 调色板量化. Don't use it to animate anything; it only encodes frames you already have (pair it with Konva, Canvas2D, or Lottie's canvas renderer). Use motion, anime.js, shifty or TweenJS for animation. Don't use it for video (mp4 or webm); use MediaRecorder, Remotion, Motion Canvas or Manim. Don't use it for photos that need dithering, because it has none. Lume renders 3D and Lottie plays AE animations; neither is an encoder.
---

# gifenc

Source: https://github.com/mattdesl/gifenc · documented version **1.0.3** · license **MIT**. The README marks it "experimental", and it has had no API changes since 1.0.

## Install

```bash
npm install gifenc       # "type":"module"; main = ./src/index.js (ESM source); types = ./types.d.ts
```

Files in the published 1.0.3 tarball (checked against the jsDelivr file listing):

| File | Format | Size | Use |
|---|---|---|---|
| `src/index.js` (+ 7 sibling modules) | ESM, unminified, relative imports | about 31 KB total | `import` from a bundler or `<script type="module">` |
| `dist/gifenc.esm.js` | ESM, single file, minified | 9.1 KB, about 3.9 KB gzipped | CDN `import` |
| `dist/gifenc.js` | **CommonJS** bundle (esbuild `dist:cjs`) | 22.6 KB, about 5.7 KB gzipped | `require`, or inline with a shim (see below) |

There is **no UMD or IIFE build** and no `window.gifenc` global.

```js
import { GIFEncoder, quantize, applyPalette } from 'https://cdn.jsdelivr.net/npm/gifenc@1.0.3/dist/gifenc.esm.js';
// also valid: https://unpkg.com/gifenc@1.0.3/src/index.js  (package "main")
```

For a classic `<script>` with no bundler, wrap the CJS file:

```html
<script>(function(){var exports={};
/* paste the contents of gifenc@1.0.3/dist/gifenc.js here (drop the //# sourceMappingURL line) */
window.gifenc=exports;})();</script>
```

## Core concepts

1. **Quantize.** Reduce the RGBA pixels to at most 256 colours. `quantize(rgba, maxColors, opts)` returns `palette` as `[[r,g,b] | [r,g,b,a], …]`.
2. **Apply the palette.** Map each pixel to its nearest palette index. `applyPalette(rgba, palette, format)` returns a `Uint8Array` with one byte per pixel.
3. **Encode.** `GIFEncoder()` is a growable byte stream. Call `writeFrame(index, w, h, opts)` once per frame, then `finish()`, then `bytes()`.

The first frame's `palette` becomes the global colour table. A later frame with its own `palette` gets a local table. One shared palette gives smaller files and no colour flicker between frames.

## API (from src/index.js, palettize.js and pnnquant2.js; types.d.ts agrees)

```ts
quantize(rgba: Uint8Array|Uint8ClampedArray, maxColors: number, opts?: {
  format?: 'rgb565'|'rgb444'|'rgba4444';   // default 'rgb565' (quality); 'rgb444' is faster; 'rgba4444' keeps alpha
  oneBitAlpha?: boolean|number;            // snap alpha to 0/255 (threshold 127 or the given number)
  clearAlpha?: boolean; clearAlphaThreshold?: number; clearAlphaColor?: number; // defaults true / 0 / 0x00
}): number[][]
applyPalette(rgba, palette, format = 'rgb565'): Uint8Array   // use the same format as quantize
GIFEncoder({ auto = true, initialCapacity = 4096 } = {}): {
  writeFrame(index: Uint8Array, width: number, height: number, opts?: {
    palette?: number[][];   // required on the first frame
    delay?: number;         // ms, stored in 1/100 s units (Math.round(delay/10))
    repeat?: number;        // first frame only: 0 = loop forever (default), -1 = play once, n = n extra loops
    transparent?: boolean; transparentIndex?: number; // 1-bit transparency (forces dispose = 2 unless overridden)
    dispose?: number;       // -1 = default
    first?: boolean;        // only with auto:false
  }): void;
  finish(): void;           // writes the trailer byte; required
  bytes(): Uint8Array;      // copy
  bytesView(): Uint8Array;  // no copy (view on the internal buffer)
  writeHeader(): void;      // only with auto:false
  reset(): void; buffer: ArrayBuffer; stream: {...};
}
nearestColorIndex(palette, [r,g,b(,a)]): number
nearestColorIndexWithDistance(palette, pixel): [index, distanceSquared]
// Also exported but not in types.d.ts: prequantize(rgba, {roundRGB=5, roundAlpha=10, oneBitAlpha}) (mutates rgba in place),
// nearestColor(palette, pixel), snapColorsToPalette(palette, knownColors, threshold=5) (mutates palette)
```

## Recipes

### 1. Encode one canvas as a still GIF

```js
const { width: w, height: h } = canvas;
const { data } = canvas.getContext('2d').getImageData(0, 0, w, h);
const palette = quantize(data, 256);
const gif = GIFEncoder();
gif.writeFrame(applyPalette(data, palette), w, h, { palette });
gif.finish();
const blob = new Blob([gif.bytes()], { type: 'image/gif' });
```

### 2. Animated GIF from a canvas you redraw per step (shared palette)

```js
async function recordGif(canvas, steps, drawStep, { delay = 500 } = {}) {
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  const { width: w, height: h } = canvas;
  const frames = [];
  for (let i = 0; i < steps; i++) {
    await drawStep(i);                                  // render state i onto the canvas
    frames.push(ctx.getImageData(0, 0, w, h).data);     // own buffer per frame
    await new Promise(r => setTimeout(r));              // keep the UI responsive
  }
  // Build one global palette from a frame that shows most colours (or sample several)
  const palette = quantize(frames[frames.length - 1], 256);
  const gif = GIFEncoder();
  frames.forEach((data, i) => {
    gif.writeFrame(applyPalette(data, palette), w, h,
      { palette: i === 0 ? palette : undefined, delay: i === steps - 1 ? delay * 4 : delay });
  });
  gif.finish();
  return new Blob([gif.bytes()], { type: 'image/gif' });
}
```

### 3. Per-frame palettes (for frames whose colours change a lot)

```js
frames.forEach((data, i) => {
  const palette = quantize(data, 256, { format: 'rgb444' }); // faster quantizer
  gif.writeFrame(applyPalette(data, palette, 'rgb444'), w, h, { palette, delay: 80 });
});
```

### 4. Transparent background

```js
const palette = quantize(data, 256, { format: 'rgba4444', oneBitAlpha: true });
const index = applyPalette(data, palette, 'rgba4444');
const ti = palette.findIndex(c => c[3] === 0);
gif.writeFrame(index, w, h, { palette, transparent: ti >= 0, transparentIndex: Math.max(0, ti) });
```

### 5. Download

```js
const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: 'walk.gif' });
a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
```

### 6. Workers (multi-core, for long or large GIFs)

Each worker quantizes and encodes one frame as a headerless chunk. The main thread concatenates the chunks:

```js
// worker body
import { GIFEncoder, quantize, applyPalette } from 'gifenc';
onmessage = ({ data: { rgba, w, h, i, delay } }) => {
  const palette = quantize(rgba, 256);
  const gif = GIFEncoder({ auto: false });
  gif.writeFrame(applyPalette(rgba, palette), w, h, { palette, first: i === 0, delay, repeat: 0 });
  const out = gif.bytesView();
  postMessage({ i, out }, [out.buffer]);
};
// main thread, once every chunk i has arrived (in order):
const gif = GIFEncoder({ auto: false });
gif.writeHeader();
chunks.forEach(c => gif.stream.writeBytesView(c)); // fast typed-array copy (stream.js)
gif.finish();
```

Transfer the frame buffers (`postMessage(msg, [rgba.buffer])`) to avoid copies. Under `file://`, `new Worker('w.js')` is blocked. Build the worker from a Blob instead: concatenate the CJS shim source and the handler, then `new Worker(URL.createObjectURL(new Blob([src], { type: 'text/javascript' })))`. Test this in your target browsers.

## Pitfalls

- **Whole-buffer reads.** `quantize` and `applyPalette` read `new Uint32Array(rgba.buffer)`, which covers the **whole underlying buffer**. Pass an array that owns its buffer, such as `ImageData.data` or `.slice()`. Never pass a `subarray()` view or a pooled Node `Buffer`.
- **Tainted canvas.** `getImageData` throws `SecurityError` if the canvas drew a cross-origin image. Under `file://`, even a local `<img src="x.png">` taints it. Use `data:` URIs.
- **No dithering**, and the quantizer suits flat UI and vector art. Gradients and photos band. 256 colours is the maximum; fewer colours give smaller files.
- **Delay granularity** is 10 ms. Many browsers clamp delays below 20 ms to about 100 ms, so use 20 ms or more. `repeat` only counts on the first frame.
- **Memory.** Each frame's RGBA is `w*h*4` bytes, so 60 frames at 1200×800 is about 230 MB. Encode as you go: keep the palette, and call `applyPalette` plus `writeFrame` per frame instead of storing all the frames. Also downscale the canvas (`pixelRatio: 1`).
- **Main-thread time.** Quantizing a 1024² frame takes tens of ms. Yield between frames (`setTimeout`) or use workers, and show progress.
- `bytesView()` is a view that later writes or `reset()` overwrite. Use `bytes()` when you keep the result.
- **Reduced motion.** A GIF loops forever by default (`repeat: 0`). If `prefers-reduced-motion` is set, prefer `repeat: -1`, or show a still first frame with a play button.

## 在本仓库使用

页面是单文件 `3.0/builder/templates/template.html`（原生 JS、无打包、经 build 内联数据后写出 `3.0/dist/index.html` 与 `2.0/dist/index.html`），通过 `file://` 离线打开。

**引入方式**：gifenc 没有 UMD 包，推荐内联 `gifenc@1.0.3/dist/gifenc.js`（CJS，22.6 KB，gzip 约 5.7 KB），用上面的 `var exports={}; … window.gifenc=exports;` 包一层，放进模板主 `<script>` 之前的独立 `<script>`。已检查该文件：不含 `__DATA__` 这类占位符，也不含 `</script`。也可以把 `dist/gifenc.esm.js`（9 KB）的末尾 `export{…}` 手工改成 `window.gifenc={…}`，体积更小，但需要手改，不推荐。不要用 CDN：页面要离线可用，而 `file://` 页面下 `import` 外部模块还取决于网络。

**能帮上什么（坦白评估）**
- gifenc 只做编码，**需要像素帧**。模板的血缘图是 DOM 实现（`.gn` 卡片加 `<svg>` 连线，布局常量是 `LG`，布局函数是 `linLayout(t)`），没法直接拿到像素。浏览器不能可靠地把任意 DOM 转成 canvas：SVG `foreignObject` 方案常会污染画布或丢样式。
- **可行做法**：「导出血缘逐跳 GIF」。用 `linLayout(t)` 的节点坐标（`L.N` 的 `x/y/h`）和 `linPaths`/`lgRoute` 生成的 path `d` 字符串，在离屏 canvas 上重画一份静态血缘图。可以用 Konva（见 `konva` skill，`stage.toCanvas()` 取帧），也可以用原生 Canvas2D 的 `new Path2D(d)`。按 BFS 跳数逐帧高亮：从当前表开始，每帧多点亮一层上游或下游，颜色取 `:root` 的 `--DWD` 等变量和现有高亮色 `#65a30d`/`#84cc16`。再用配方 2（共享调色板，最后一帧停留更久）编码，用配方 5 下载，文件名用表名。UI 上在 `.lg-bar` 加一个按钮即可，和已有的「重排」「收起」并列。
- 帧数控制在 10–30 帧，宽度 ≤ 1600 px，主线程编码即可（每帧几十毫秒），不需要 worker。卡片背景是纯色，量化效果好。
- 别的视图（表格、DDL、指标页）是静态内容，没有动图需求。所以 gifenc 只有在做上面这个「分享血缘动图」功能时才值得引入，否则不要加。
- 图标用模板里现成的 `data:` URI（`FOLD`、`DRILL`），这样画布不会被污染。
