# Anime.js 5.0.1 – API reference

Verified against `src/` (JSDoc types in `src/types/index.js`) of juliangarnier/anime at 5.0.1.

## Defaults (`engine.defaults` / `globals.defaults`)

`duration: 1000`, `delay: 0`, `ease: 'out(2)'`, `loop: 0`, `loopDelay: 0`, `alternate: false`, `reversed: false`,
`autoplay: true`, `playbackRate: 1`, `frameRate: 240` (max), `composition: 'replace'`, `persist: false`.
Change globally with `engine.defaults.ease = 'out(3)'`, or per scope/timeline with `defaults: {...}`.

## Animation / timer parameters

| Param | Type | Notes |
|---|---|---|
| `duration`, `delay` | ms, or function `(target, i, targets) => ms`, or `stagger()` | |
| `ease` | string or function | See easings below |
| `loop` | number or `true` (infinite) | Number of extra iterations |
| `loopDelay` | ms | Pause between loops |
| `alternate` | boolean | Ping-pong on loop |
| `reversed` | boolean | Start reversed |
| `autoplay` | boolean or `onScroll({...})` | `false` to start paused |
| `playbackEase` | ease | Eases the whole playback, not each tween |
| `playbackRate` | number | Same as `.speed` |
| `frameRate` | fps | Cap updates (e.g. 30) |
| `composition` | `'replace'`, `'blend'`, `'none'` | How overlapping animations on the same property combine |
| `modifier` | `v => v` | Transform the computed value before rendering (e.g. `utils.round(0)`) |
| `keyframes` | `[{...}, ...]` or `{ '0%': {...}, '50%': {...} }` | Whole-animation keyframes |
| `onBegin`, `onBeforeUpdate`, `onUpdate`, `onRender`, `onLoop`, `onPause`, `onComplete` | `(self) => void` | |
| `id` | string | Shown by the editor/debug |

Per-property object: `{ to, from, fromTo, duration, delay, ease, modifier, composition }`.

## Instance members (Timer, JSAnimation, Timeline, WAAPIAnimation)

Methods: `play()`, `pause()`, `resume()`, `restart()`, `reverse()`, `alternate()`, `seek(ms, muteCallbacks?)`,
`stretch(newDuration)`, `cancel()`, `revert()`, `complete()`, `refresh()` (re-evaluate function values),
`then(cb?)`. Getters/setters: `currentTime`, `iterationCurrentTime`, `progress`, `iterationProgress`,
`currentIteration`, `speed`, `reversed`, `cancelled`; getters `duration`, `iterationDuration`;
properties `paused`, `began`, `completed`, `targets` (JSAnimation).

Timeline only: `add(targets, params, position?)`, `add(timerParams, position?)`, `set(targets, params, position?)`,
`call(cb, position?)`, `label(name, position?)`, `sync(tickableOrAnimation, position?)`, `remove(targets, prop?)`.

## Easings

Strings: `'linear'`, `'none'`, `'in'`, `'out'`, `'inOut'` (power 1.675 by default; `'out(3)'` etc.),
`'inQuad'`..`'inOutQuint'`, `'inSine'`, `'inCirc'`, `'inExpo'`, `'inBounce'`, `'inBack(1.7)'`,
`'inElastic(1, .3)'` (each with `in`/`out`/`inOut` variants). Functions: `cubicBezier(x1, y1, x2, y2)`,
`steps(n, fromStart?)`, `linear(...points)`, `irregular(steps, randomness)`, `spring({ mass, stiffness, damping,
velocity, bounce, duration })` / `createSpring(...)`. `eases.out(3)` returns the function form.
`waapi.animate` also accepts CSS easing strings (`'ease-out'`, `'cubic-bezier(...)'`, `'steps(6, start)'`).

## stagger(value, params)

`value`: number/unit string (`50`, `'2rem'`) or a range `[start, end]` spread across targets.
Params: `start` (offset added to every value), `from` (`'first'`, `'center'`, `'last'`, `'random'`, index, or
`[x, y]` for grids), `reversed`, `grid` (`[cols, rows]` or `true` to measure layout), `axis` (`'x'`/`'y'` for grids),
`ease` (distribute values along an easing), `modifier`, `total`, `use` (attribute or function for ordering),
`jitter` (random offset, number or `[first, last]`), `seed` (deterministic randomness).

## onScroll(params) → ScrollObserver

`container` (default the document scroller), `target` (default the animation's first target), `axis` (`'y'`/`'x'`),
`enter` (default `'end start'`), `leave` (default `'start end'`): strings are `'<container edge> <target edge>'`
with `top`/`bottom`/`left`/`right`/`start`/`end`/`center`, px/% values and `+=`/`-=` offsets, or
`{ container, target }` objects. `sync`: `true` (progress follows scroll), a number 0..1 (smoothing), an ease,
or method names like `'play pause'` / `'resume alternate'` for enter/leave actions. `repeat`, `debug` (draws
markers), callbacks `onEnter`, `onLeave`, `onEnterForward`, `onLeaveForward`, `onEnterBackward`,
`onLeaveBackward`, `onUpdate`, `onSyncComplete`, `onResize`. Methods: `.link(animation)`, `.refresh()`, `.revert()`.

## createScope({ root, defaults, mediaQueries })

`.add(scope => cleanup?)` runs the constructor now and again whenever a media query flips (after reverting
what it created); `.add('name', fn)` registers `scope.methods.name`; `.addOnce(fn)`; `.keepTime(fn)` keeps
an animation's time across refreshes; `.refresh()`; `.revert()`. `scope.matches.<name>` holds media-query state.
Selectors used inside resolve within `root`.

## Others

- `createTimer({ duration, loop, frameRate, onUpdate, onLoop })` – a clock without targets (counters, game loops).
- `createAnimatable(targets, { prop: duration | { unit, duration, ease, modifier }, ease })` – call
  `anim.prop(value)` every pointer move to glide towards it; `anim.prop()` reads.
- `createDraggable(target, { x, y, container, snap, releaseEase, onDrag, onRelease, ... })`.
- `splitText(target, { lines, words, chars, accessible, includeSpaces })` → `{ lines, words, chars }` arrays,
  `.revert()`; `scrambleText(...)`.
- `svg.createDrawable(sel, start?, end?)` → animate `draw: ['0 0', '0 1']`; `svg.morphTo(otherPath)` as a `d`/`points`
  value; `svg.createMotionPath(path)` → `{ translateX, translateY, rotate }` to spread into params.
- `createLayout(root, params)` → `.update(() => mutateDom(), params)` animates layout changes (FLIP).
- `utils`: `$`, `get`, `set`, `remove`, `cleanInlineStyles`, `sync`, `keepTime`, `random`, `createSeededRandom`,
  `randomPick`, `shuffle`, `clamp`, `round`, `roundPad`, `padStart`, `padEnd`, `snap`, `wrap`, `mapRange`, `lerp`,
  `damp`, `degToRad`, `radToDeg`, `parseColor`.
- `engine`: `timeUnit` (`'ms'`/`'s'`), `speed`, `precision`, `pause()`, `resume()`, `useDefaultMainLoop`
  (set `false` and call `engine.update()` from your own loop), `pauseOnDocumentHidden` (default `true`).
