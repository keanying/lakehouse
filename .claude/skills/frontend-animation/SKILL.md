---
name: frontend-animation
description: Router for the animation, canvas, 3D and video skills installed in this repo (motion, animejs, shifty, tweenjs, konva, lume, lottie-web, gifenc, motion-canvas, manim, remotion-*, affectui). Use first whenever a task asks for UI animation, transitions, tweening, canvas drawing, drag-and-drop graphics, 3D scenes, After Effects/Lottie playback, GIF export, explainer or data videos, or agent/AI React components — 动画 / 动效 / 过渡 / 补间 / 缓动 / 画布 / 拖拽 / 3D / Lottie / AE 动画 / 导出 GIF / 动图 / 讲解视频 / 数据视频 / 渲染视频 / AI 组件 — and you need to pick which library fits, then load that library's skill.
---

# Frontend animation router

Pick one library per job, then load its skill (Skill tool, by name) and follow it.
Don't stack two animation engines on the same element.

## Pick by job

| Job | Use | Skill | Not this when… |
|---|---|---|---|
| UI transitions in a React app (enter/exit, layout, gestures, scroll) | Motion (`motion/react`) | `motion` | No React and only a few tweens → Motion's vanilla `animate()` or anime.js |
| UI animation in vanilla JS / single HTML file (cards, lists, SVG, stagger, timelines) | Motion vanilla `animate` / anime.js v4 | `motion`, `animejs` | You need a scene graph or hit-testing on canvas → Konva |
| Just interpolate numbers/objects (custom renderer, canvas, WebGL, chart values) | Shifty | `shifty` | You want DOM/CSS handled for you → Motion / anime.js |
| Legacy CreateJS / EaselJS stage, or chained tween API on plain objects | TweenJS | `tweenjs` | New code with no CreateJS → anime.js / Shifty |
| 2D canvas scene graph: shapes, drag, select, transform, export PNG; many nodes | Konva | `konva` | A few DOM elements animate fine without canvas |
| 3D in HTML via custom elements (Three.js under the hood) | Lume (alpha) | `lume` | Production-critical 3D → plain Three.js |
| Play designer-made After Effects animations (Bodymovin JSON) | lottie-web | `lottie-web` | You are authoring the motion in code → Motion / anime.js |
| Encode frames (canvas/ImageData) into a GIF in the browser or Node | gifenc | `gifenc` | Video (mp4/webm) → MediaRecorder, Remotion, Motion Canvas |
| Code-driven animation video with a timeline editor (TypeScript) | Motion Canvas | `motion-canvas` | Data-driven React video, server rendering at scale → Remotion |
| React-based video, data-driven or templated, rendered to mp4 | Remotion | `remotion-best-practices` (router for `remotion-*`) | Math/diagram explainer in Python → Manim |
| Math / diagram explainer video in Python | Manim CE | `manim` | Web-page interactivity → any of the JS libs |
| React components for AI/agent UIs, chats, SaaS dashboards (shadcn registry) | affectUI | `affectui` | Not React (this repo's template is vanilla) |

## This repo

The page is one self-contained file, `3.0/builder/templates/template.html` (vanilla JS, no bundler, re-renders views
via `innerHTML`, opened over `file://`, possibly offline). Consequences for any library:

- Inline the minified UMD/IIFE build into a `<script>` in the template rather than a CDN tag; fetches of JSON/images over
  `file://` fail, so inline data (e.g. Lottie `animationData`).
- The template is shared by the 2.0 and 3.0 builds — rebuild both (`cd 3.0/builder && python3 build.py`,
  `cd 2.0/builder && python3 build.py`) and check both pages for console errors.
- Re-run animations after each view render, cancel/destroy them before the view's DOM is replaced, and honour
  `matchMedia('(prefers-reduced-motion: reduce)')`.
- Video tools (Manim, Motion Canvas, Remotion) are side projects that produce media files; they are not embedded in the page.

Sources, versions and licenses of every skill: see `.claude/skills/SOURCES.md`.
