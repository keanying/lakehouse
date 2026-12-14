# Motion 15.0.2 – API reference (vanilla + React)

Verified against `packages/framer-motion/src` and `packages/motion-dom/src` of motiondivision/motion at v15.0.2.

## Transition options (`animate(subject, keyframes, options)`, React `transition`)

| Option | Type / values | Notes |
|---|---|---|
| `duration` | seconds | Default 0.3 for non-physical values; 0.8 when there are >2 keyframes |
| `delay` | seconds, or `stagger(...)` | `stagger` gives each element `(index, total) => delay` |
| `ease` | `"linear"`, `"easeIn"`, `"easeOut"`, `"easeInOut"`, `"circIn"`, `"circOut"`, `"circInOut"`, `"backIn"`, `"backOut"`, `"backInOut"`, `"anticipate"`, `[x1,y1,x2,y2]`, `(t) => t`, or an array (one per segment) | |
| `times` | `number[]` 0..1 | Position of each keyframe |
| `type` | `"tween"`, `"spring"`, `"inertia"`, `false` (instant) | Physical values (`x`, `y`, `rotate`...) default to a spring when no transition is given; `scale` to a critically damped spring |
| `stiffness`, `damping`, `mass` | numbers | Spring physics |
| `visualDuration`, `bounce` | seconds, 0..1 | Spring by perceived duration; overrides stiffness/damping |
| `repeat` | number, `Infinity` | |
| `repeatType` | `"loop"`, `"reverse"`, `"mirror"` | |
| `repeatDelay` | seconds | |
| `onUpdate` | `(latest) => void` | For number/string subjects this is how you read the value |
| `onComplete` | `() => void` | |
| `reduceMotion` | boolean | `true`: transform/position values are instant; `undefined`: device preference where the renderer supports it |
| per-value | `{ opacity: { duration: 0.2 }, default: {...} }` | Override per property |

Sequence-only: `at` per segment (`number`, `"<"`, `"+0.2"`, `"-0.2"`, label name); sequence options `duration`,
`delay`, `defaultTransition`, `repeat`, `repeatType`, `repeatDelay`, `onComplete`.

## `Timeline` returned by `animate()` (v15)

`play()`, `pause()`, `stop()`, `cancel()`, `complete()`, `reverse()`, `seek(position)`, `playTo(position)`,
`then(onResolve, onReject)`, `finished` (Promise), getters/setters `time`, `speed`, `progress`;
getters `duration`, `iterationDuration`, `state`, `startTime`.
Editing: `add(item, at?)`, `call(cb, at?)`, `addPause(at?, cb?)`, `move(item, at)`, `remove(item)`, `clear()`,
`getLabelTime(name)`. `attachTimeline(scrollTimeline)` is what `scroll(animation)` uses.

## Scroll

`scroll(onScroll | animation, { container = document.scrollingElement, target, axis = "y", offset })`
- `onScroll(progress, info)`, `info.y = { current, offset, progress, scrollLength, velocity, targetLength, containerLength }`.
- `offset`: array of intersections, e.g. `["start end", "end start"]` (target start meets container end → target end
  meets container start). Edges: `"start"`, `"center"`, `"end"`, numbers 0..1, `"100px"`, `"10%"`, `"10vh"`.
- Returns a cancel function. With no `target`/`offset` it can use the browser's native `ScrollTimeline`;
  otherwise it falls back to JS scroll measurement.

## inView

`inView(elOrSelector, onStart(element, entry) => void | onEnd(entry), { root, margin: "0px 0px -20% 0px", amount: "some" | "all" | 0..1 })`
- Without a returned `onEnd`, each element is unobserved after its first entry (fires once).
- Returns a function that disconnects the observer.

## Gestures

- `hover(el, (element, event) => onEnd?, { passive = true, once })` – ignores touch pointers and active drags.
- `press(el, (element, event) => onEnd | { onHold, onComplete }?, { hold })` – keyboard accessible (Enter on focus).
- `resize(cb)` for the window, `resize(el, cb)` for elements (`ResizeObserver`).

## scopeMotion

```ts
scopeMotion(setup?, options?): MotionScope
scopeMotion(root, setup?, options?): MotionScope
options = { transition?: AnimationOptions /* default for animate() inside */, matchMedia?: string | Record<string, string> }
```
`MotionScope`: `state` (`"active" | "stopped" | "cancelled"`), `media` (named matches), `run(fn)`, `bind(fn)`,
`ignore(fn)`, `stop()`, `cancel()` (also restores original `style` attributes), `refresh()`.
`matchMedia` shorthands: `reducedMotion`, `motion`, `dark`, `light`, `hover`, `touch`, `portrait`, `landscape`,
width comparisons (`">=800"`, `"<1200px"`), `!` to negate, space to AND. A full media query passes through.

## animateLayout (vanilla FLIP)

```js
import { animateLayout } from "motion"
// elements carry data-layout (or data-layout-id for shared transitions)
await animateLayout(container, () => { container.classList.toggle("grid") }, { duration: 0.3 })
```
Returns a builder that is thenable; `.shared(id, transition)` sets a transition for a `data-layout-id`.

## Other exports useful in vanilla code

`stagger`, `spring`, `cubicBezier`, `steps`, `mix`, `transform` (map ranges), `wrap`, `clamp`, `frame` /
`cancelFrame` (read/update/render batching), `delay(cb, seconds)`, `motionValue`, `styleEffect`, `svgEffect`,
`animateView` (View Transitions API helper), `animateMini` (WAAPI-only, smaller).

## React (`motion/react`)

| Export | Use |
|---|---|
| `motion.div`, `motion.svg`, `motion.create(Component)` | Animated elements |
| `AnimatePresence` | Exit animations; `mode`, `initial`, `custom`, `onExitComplete`, `propagate`, `root` |
| `LayoutGroup` | Coordinate `layout` animations across siblings |
| `MotionConfig` | `transition`, `reducedMotion: "user" | "always" | "never"` (default `"never"`), `skipAnimations`, `nonce` |
| `LazyMotion` + `m`, `domAnimation`, `domMax` | Smaller bundles |
| `Reorder.Group`, `Reorder.Item` | Drag to reorder lists |
| `useAnimate` | `[scope, animate]`, scoped selectors, cleanup on unmount |
| `useInView(ref, { root, margin, amount, once, initial })` | Boolean |
| `useScroll({ container, target, offset, axis })` | `scrollX/Y`, `scrollXProgress/scrollYProgress` motion values |
| `useTransform`, `useSpring`, `useMotionValue`, `useMotionTemplate`, `useVelocity`, `useMotionValueEvent` | Motion values |
| `useReducedMotion()` | `boolean | null` |
| `usePresence`, `useIsPresent`, `usePresenceData` | Inside `AnimatePresence` children |
