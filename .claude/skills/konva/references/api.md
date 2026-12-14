# Konva 10.14.0 API reference (condensed)

Verified against the `src/` TypeScript sources of konvajs/konva at v10.14.0.

## Node attributes (`NodeConfig`, every node)

| Attr | Type | Notes |
|---|---|---|
| `x`, `y`, `width`, `height` | number | |
| `visible`, `listening` | boolean | `listening:false` removes the node from hit detection (faster) |
| `id`, `name` | string | `name` may hold several space-separated names; select with `'.name'` |
| `opacity` | 0..1 | |
| `scale` / `scaleX`, `scaleY`, `rotation` (deg), `skewX`, `skewY` | number | |
| `offset` / `offsetX`, `offsetY` | number | Rotation/scale origin |
| `draggable`, `dragDistance`, `dragBoundFunc(pos, evt) → pos` | | `pos` is in absolute (stage) coordinates |
| `globalCompositeOperation` | string | |
| `filters` | `Filter[]` | Requires `node.cache()` |
| `transformsEnabled` | `'all' \| 'position' \| 'none'` | `'position'` skips the rotate/scale matrix math |

## Shape attributes (`ShapeConfig`, a subset)

`fill`, `stroke`, `strokeWidth`, `hitStrokeWidth` (number or `'auto'`; widen it for thin lines so they are easy to click),
`strokeScaleEnabled`, `dash`, `lineCap`, `lineJoin`, `shadowColor`, `shadowBlur`, `shadowOffset`, `shadowOpacity`,
`shadowForStrokeEnabled`, `perfectDrawEnabled` (default true; set false for speed when fill+stroke+opacity),
`fillLinearGradientStartPoint/EndPoint/ColorStops`, `fillRadialGradient*`, `fillPatternImage`, `cornerRadius` (Rect).

Specific shapes:
- `Line`: `points:[x1,y1,x2,y2,…]`, `tension`, `closed`, `bezier`.
- `Arrow`: adds `pointerLength`, `pointerWidth`, `pointerAtBeginning`, `pointerAtEnding`.
- `Path`: `data` (an SVG path string).
- `Text`: `text`, `fontFamily`, `fontSize`, `fontStyle`, `align`, `verticalAlign`, `padding`, `lineHeight`, `letterSpacing`, `wrap` (`'word'|'char'|'none'`), `ellipsis`, `width` (needed for wrapping).
- `Image`: `image` (`CanvasImageSource`), `crop`.

## Layer (`LayerConfig`)

`clearBeforeDraw`, `hitGraphEnabled`, `imageSmoothingEnabled`. Methods: `draw()`, `batchDraw()`, `getCanvas()`,
`getNativeCanvasElement()`, `getHitCanvas()`, `getIntersection(pos)`, `enableHitGraph()`/`disableHitGraph()` (prefer `listening(false)`).

## Stage

`new Konva.Stage({ container, width, height })`. Methods: `getPointerPosition()`, `getIntersection(pos)`, `setContainer(el)`,
`container()`, `size({width,height})`, `destroy()`, `getLayers()`.

## Events

- Mouse: `mousedown`, `mouseup`, `mousemove`, `mouseover`, `mouseout`, `mouseenter`, `mouseleave`, `click`, `dblclick`, `wheel`, `contextmenu`.
- Touch: `touchstart`, `touchmove`, `touchend`, `tap`, `dbltap`.
- Pointer: `pointerdown`, `pointermove`, `pointerup`, `pointerclick`, `pointerdblclick`, `pointerenter`, `pointerleave`, `pointerover`, `pointerout`, `pointercancel`.
- Drag: `dragstart`, `dragmove`, `dragend`. Transformer: `transformstart`, `transform`, `transformend`.
- Attribute change: `<attr>Change`, e.g. `xChange` with `evt.oldVal` / `evt.newVal`.
- Event object: `e.target`, `e.currentTarget`, `e.evt` (native), `e.type`, `e.cancelBubble = true`.
- Namespaces: `on('click.sel', fn)`, `off('.sel')`. Delegation: `container.on('click', '.name' | 'Rect', fn)`.

## Export

| Method | Returns | Config |
|---|---|---|
| `toDataURL(cfg)` | string (sync) | `mimeType`, `quality`, `pixelRatio` (default 1), `x`, `y`, `width`, `height`, `imageSmoothingEnabled`, `callback` |
| `toBlob(cfg)` | `Promise<Blob>` | same; rejects if encoding fails |
| `toImage(cfg)` | `Promise<HTMLImageElement>` | same |
| `toCanvas(cfg)` | `HTMLCanvasElement` | `x`, `y`, `width`, `height`, `pixelRatio` |
| `toJSON()` / `Konva.Node.create(json, container)` | serialize and restore | Images and functions are not serialized |

## Animation

- `node.to({...attrs, duration, easing, onUpdate, onFinish})`
- `new Konva.Tween({ node, duration, easing, yoyo, onFinish, onUpdate, onReset, ...attrs })`
- Easings: `Linear`, `EaseIn`, `EaseOut`, `EaseInOut`, `BackEaseIn/Out/InOut`, `ElasticEaseIn/Out/InOut`, `BounceEaseIn/Out/InOut`, `StrongEaseIn/Out/InOut`.
- `new Konva.Animation(frame => boolean|void, layers)`: `frame = {time, timeDiff, lastTime, frameRate}`; methods `start()`, `stop()`, `isRunning()`.

## Globals (set before creating stages)

| Flag | Default | Notes |
|---|---|---|
| `Konva.pixelRatio` | `devicePixelRatio` | Canvas backing-store ratio |
| `Konva.autoDrawEnabled` | `true` | Redraw automatically on attribute change |
| `Konva.dragDistance` | 3 | Pixels before a drag starts |
| `Konva.dragButtons` | `[0, 1]` | Mouse buttons allowed to drag |
| `Konva.hitOnDragEnabled` | `false` | Hit-test other shapes while dragging |
| `Konva.capturePointerEventsEnabled` | `false` | |
| `Konva.legacyTextRendering` | `false` | v10 aligned text with CSS; set true for the old positions |
| `Konva.beginUpdateBatch()` | → `finish()` | Defers Transformer updates during bulk changes |
