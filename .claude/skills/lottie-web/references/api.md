# lottie-web 5.13.0 API reference (condensed)

Verified against `index.d.ts`, `player/js/modules/main.js`, `player/js/animation/AnimationItem.js`,
`player/js/renderers/{SVGRenderer,CanvasRenderer}.js` and `player/js/utils/BaseEvent.js`.

## `lottie.loadAnimation(params)`

| Param | Type / default | Notes |
|---|---|---|
| `container` (alias `wrapper`) | Element | The renderer appends an `<svg>`/`<canvas>`/`<div>` here |
| `renderer` (alias `animType`) | `'svg'` (default) \| `'canvas'` \| `'html'` | The renderer must exist in the chosen build |
| `animationData` | object | Inline JSON. It is **mutated**, so clone it to reuse |
| `path` | string | URL of the JSON, fetched with XHR; needs http(s) and CORS |
| `loop` | `true` (default) \| `false` \| number | A number is the loop count |
| `autoplay` | `true` (default) | |
| `name` | string | Lets the global `lottie.play(name)` etc. target this item |
| `initialSegment` | `[start, end]` | Frames |
| `assetsPath` | string | Base URL for non-embedded images |
| `autoloadSegments` | boolean, default true | For split-segment exports |
| `rendererSettings` | object | See below |
| `audioFactory` | fn | Custom audio for audio layers |

### `rendererSettings`

| Key | svg | canvas | html | Default |
|---|---|---|---|---|
| `preserveAspectRatio` | ✓ | ✓ | | `'xMidYMid meet'` |
| `imagePreserveAspectRatio` | ✓ | ✓ | ✓ | `'xMidYMid slice'` |
| `className` | ✓ | ✓ | ✓ | `''` |
| `id` | ✓ | ✓ | | `''` |
| `title`, `description` | ✓ | | | Adds `<title>` and `<desc>` for accessibility |
| `progressiveLoad` | ✓ | ✓ | | false |
| `hideOnTransparent` | ✓ | | ✓ | true |
| `viewBoxOnly`, `viewBoxSize`, `focusable` | ✓ | | | |
| `filterSize` | ✓ | | ✓ | Filter region for effects |
| `context` | | ✓ | | Draw into an existing 2D context; you clear it yourself |
| `clearCanvas` | | ✓ | | true |
| `dpr` | | ✓ | | `devicePixelRatio` when a container is given, else 1 |
| `runExpressions` | ✓ | ✓ | ✓ | true (full builds only) |
| `contentVisibility` | ✓ | ✓ | | `'visible'` |

## AnimationItem

| Member | Notes |
|---|---|
| `play()`, `pause()`, `stop()`, `togglePause()` | `stop` goes back to frame 0 |
| `goToAndStop(v, isFrame=false)` / `goToAndPlay(v, isFrame=false)` | `v` is in seconds by default. A non-numeric `v` is a marker name; `goToAndPlay(marker)` plays the marker's duration as a segment |
| `playSegments(seg \| seg[], forceFlag)` | `forceFlag:true` drops the queue and jumps now |
| `setSegment(a, b)`, `resetSegments(force)` | |
| `setSpeed(n)`, `setDirection(1\|-1)`, `setLoop(bool)`, `setSubframe(bool)` | Subframe defaults to true (interpolates between AE frames on every rAF) |
| `getDuration(inFrames?)` | |
| `resize(w?, h?)`, `hide()`, `show()`, `destroy()` | |
| `setVolume(v)`, `mute()`, `unmute()` | Audio layers |
| `updateDocumentData(path, data, index)` | Change text layer content at runtime |
| `addEventListener(name, cb)` → `() => void` | Returns an unsubscribe function |
| `removeEventListener(name, cb?)` | With no `cb`, removes all listeners for `name` |
| Props | `totalFrames`, `currentFrame`, `currentRawFrame`, `frameRate`, `firstFrame`, `isPaused`, `isLoaded`, `playDirection`, `playSpeed`, `loop`, `name`, `renderer` |

Legacy callback props: `onComplete`, `onLoopComplete`, `onEnterFrame`, `onSegmentStart`, `onDestroy`.

## Events

| Event | Payload |
|---|---|
| `config_ready` | Renderer configured |
| `data_ready` | All parts loaded |
| `data_failed` | `path` or segment load failed |
| `loaded_images` | All image loads settled |
| `DOMLoaded` | Elements are in the DOM (safe to query the svg or canvas) |
| `enterFrame` / `drawnFrame` | `{ currentTime, totalTime, direction }` |
| `loopComplete` | `{ currentLoop, totalLoops, direction }` |
| `complete` | `{ direction }` |
| `segmentStart` | `{ firstFrame, totalFrames }` |
| `destroy` | |
| `error` | Render or config error (e.g. an expression threw) |

## Global `lottie`

`play(name?)`, `pause(name?)`, `stop(name?)`, `togglePause(name?)`, `setSpeed(v, name?)`, `setDirection(d, name?)`,
`goToAndStop(v, isFrame, name?)`, `destroy(name?)` (**all** items when `name` is omitted), `resize()`,
`searchAnimations()` (auto-loads `.lottie` / `.bodymovin` elements with `data-animation-path`), `registerAnimation(el, data?)`,
`getRegisteredAnimations()`, `setQuality('high'|'medium'|'low'|n)`, `freeze()`, `unfreeze()`, `setLocationHref(href)`,
`setIDPrefix(prefix)`, `setSubframeRendering(bool)`, `useWebWorker(bool)` (off by default; when on, JSON post-processing runs
in a Blob worker), `installPlugin('expressions', plugin)`, `inBrowser()`, `version`.
