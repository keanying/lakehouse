---
name: manim
description: Manim Community Edition (manim, ManimCE) is a Python library that renders programmatic animations to MP4/WebM/MOV/GIF/PNG — math and diagram explainer videos built from Scene.construct, Mobjects (shapes, Text, MathTex, Axes, BarChart, Code), play()/wait() and animations such as Create, Write, Transform, FadeIn and .animate, ValueTracker and updaters, and camera moves. Use it for offline explainer clips in Python, such as a data-layering diagram being drawn, a lineage path lighting up, a bar chart growing, a formula being derived, or an SQL snippet being revealed. Triggers include manim, ManimCE, 3Blue1Brown-style, explainer video, math animation, render video, 讲解视频, 数学动画, 动画视频, 公式动画, 图解动画, 数据分层动画, 渲染视频, 导出 GIF. Don't use it for anything that runs inside a web page; for UI motion use Motion or anime.js, for numbers only use Shifty or TweenJS (legacy CreateJS), for canvas scene graphs use Konva, for 3D in HTML use Lume, to play After Effects JSON use Lottie, and to encode GIFs in the browser use gifenc. For React-based, data-driven or templated video rendered at scale, use Remotion. For code-driven TypeScript animation with a live editor timeline, use Motion Canvas. Manim is the pick when the author wants Python and the result is a math or diagram explainer.
---

# Manim (Community Edition)

Source: https://github.com/ManimCommunity/manim · documented version **0.22.1** · license **MIT**.
Docs: https://docs.manim.community/. Not to be confused with 3b1b's `manimgl` package, which has a different API.

## Install and system requirements

- **Python >= 3.11** (`requires-python = ">=3.11"`; classifiers list 3.11–3.14).
- **No system ffmpeg is needed** since v0.19: video is encoded through PyAV (`av>=15`), which bundles its own codecs.
- **Cairo + Pango** come from the `pycairo` and `manimpango` packages. On Linux these may build from source and then need
  `sudo apt install build-essential python3-dev libcairo2-dev libpango1.0-dev` (Fedora: `python3-devel pkg-config cairo-devel pango-devel`).
  On macOS, run `brew install cairo pkg-config`.
- **LaTeX is optional.** You need it only for `Tex`/`MathTex` and anything that uses them by default: `DecimalNumber`, `Integer`,
  axis numbers, `BarChart` labels. A full install is `sudo apt install texlive-full`. A minimal TeX Live needs `dvisvgm`, `standalone`, `preview`,
  `amsmath` and the rest of the list in the docs. For Chinese inside TeX, use `tex_template=TexTemplateLibrary.ctex`.
  Optional `pip install "manim[typst]"` adds a `Typst` mobject that needs no LaTeX.

```bash
# recommended (docs/source/installation/uv.md)
uv init manimations && cd manimations && uv add manim
uv run manim checkhealth          # verifies manim, LaTeX and dvisvgm
# plain pip in a venv
python3 -m venv .venv && . .venv/bin/activate && pip install manim
# Docker image (has LaTeX + ffmpeg): docker run --rm -it -v "$PWD:/manim" manimcommunity/manim manim -qm scene.py MyScene
```

## Core concepts

```python
from manim import *            # exports Scene, mobjects, animations, colors, constants, config, rate_functions

class Demo(Scene):
    def construct(self):        # override; everything happens here
        sq = Square(side_length=2, color=BLUE, fill_opacity=0.3)
        self.play(Create(sq))   # play(*animations, run_time=..., rate_func=..., lag_ratio=...)
        self.play(sq.animate.shift(RIGHT * 2).rotate(PI / 4))   # .animate turns method calls into an animation
        self.wait(1)            # wait(duration=1.0, stop_condition=None)
```

- **Coordinates.** The frame is about 14.2 × 8 units, the origin is at the centre and y points up. Direction constants are `UP DOWN LEFT RIGHT UL UR DL DR ORIGIN`;
  spacing constants are `SMALL_BUFF MED_SMALL_BUFF MED_LARGE_BUFF`.
- **Mobjects.** Use `Circle Square Rectangle(width, height) RoundedRectangle(corner_radius=…) Line(start, end) Arrow(start, end, buff=…) Dot`
  and `Text(text, font_size=48, font="", color=…, t2c={...})` (Pango, no LaTeX). `MarkupText` accepts Pango markup. `MathTex`/`Tex` need LaTeX.
  `Code(code_string=…, language="sql", background="window"|"rectangle")` uses Pygments and needs no LaTeX. Also `Axes`, `NumberPlane`,
  `BarChart(values, bar_names=…, y_range=…)`, `Table`, `SurroundingRectangle(m)`, `Brace`, `ImageMobject`, `SVGMobject`.
- **Grouping and layout.** `VGroup(*mobs)` takes vectorised mobjects (`Group` also takes images). Layout methods are `.arrange(direction=RIGHT, buff=…)`,
  `.arrange_in_grid(rows, cols, buff)`, `.next_to(m, DOWN, buff)`, `.move_to(point_or_mob, aligned_edge=…)`, `.to_edge(UP)`, `.align_to(m, LEFT)`.
  `.get_left()/.get_right()/.get_top()/.get_center()` return points.
- **Animations.** Use `Create`/`Uncreate`, `Write`/`Unwrite` for text, `FadeIn(m, shift=…, scale=…)`/`FadeOut`, `Transform(a, b)`
  (a morphs and stays as `a`) and `ReplacementTransform(a, b)` (b replaces a). `TransformMatchingTex` matches parts of formulas. `GrowFromCenter`,
  `GrowFromEdge(m, DOWN)` and `GrowArrow` grow objects. `Indicate`, `Circumscribe` and `ShowPassingFlash` add emphasis. `MoveAlongPath(m, path)` moves along a path.
  `AnimationGroup(*a, lag_ratio=0)`, `LaggedStart(*a, lag_ratio=0.05)` and `Succession(*a)` combine animations. `Restore(m)` returns to a state saved with `m.save_state()`.
- **Timing.** `run_time` defaults to 1 s and `rate_func` to `smooth`. Others include `linear` and `there_and_back`, plus
  `rate_functions.ease_out_cubic` and the rest of the `ease_*` family, which live under the `rate_functions` namespace.
- **ValueTracker and updaters.** `t = ValueTracker(0)`, `t.get_value()`, `t.set_value(v)`, `self.play(t.animate.set_value(100))`.
  `m.add_updater(lambda m: ...)` (or `lambda m, dt: ...`) runs every frame; remove it with `m.remove_updater(f)` or `m.clear_updaters()`.
  `always_redraw(lambda: Mobject(...))` rebuilds the mobject every frame.
- **Camera.** On 0.22.1, subclass `MovingCameraScene` and animate `self.camera.frame` with `.animate.move_to(m)`,
  `.set(width=…)`, `.scale(0.5)` and `save_state()`/`Restore(self.camera.frame)`. On the current main branch, newer than 0.22.1, every `Scene` camera has this `frame`
  and `MovingCameraScene` is deprecated. The `self.camera.frame` code is the same either way. `ThreeDScene` handles 3D.
- **Sections.** `self.next_section("name")` splits the output. Add `--save_sections` to also write one video per section.

## CLI, output and config

```bash
manim -pql scene.py Pipeline        # -p open result when done, -q l = 854x480 15fps (fast drafts)
manim -qh scene.py Pipeline         # 1920x1080 60fps; -qm 1280x720 30, -qp 2560x1440 60, -qk 3840x2160 60
manim -a scene.py                   # render all scenes in the file
manim -s -ql scene.py Pipeline      # last frame only -> PNG (same as --format=png)
manim -ql --format=gif scene.py Pipeline
manim -qm --format=webm -t scene.py Pipeline   # -t transparent background (needs mov/webm/auto)
manim -qh -o pipeline.mp4 scene.py Pipeline    # -o names the file (one scene only)
manim -r 1080,1080 --fps 30 scene.py Pipeline  # custom resolution "W,H" and frame rate
manim --format=png-sequence -ql scene.py Pipeline
manim cache clear scene.py Pipeline            # replaces old --flush_cache
```

- **Output layout.** Files go under `media/` next to where you run the command (override with `--media_dir`): `media/videos/<file>/<480p15|1080p60…>/<Scene>.mp4`.
  A GIF gets a version suffix (`<Scene>_ManimCE_v0.22.1.gif`) unless you pass `-o`. A PNG goes to `media/images/<file>/`.
  Partial movie files are a cache, so don't commit them.
- **Changes in 0.22.0.** A single `--format {auto,none,png,png-sequence,gif,mp4,webm,mov}` replaces `--write_to_movie`, `-i/--save_as_gif`,
  `-g/--save_pngs` and `--force_window`. **`-l` now means `--live-preview`**, a live OpenGL window, and is **not** "low quality". Use `-ql`.
  `-pql` still parses as `-p -q l`.
- **Config.** Put `manim.cfg` next to the scene file. It must start with `[CLI]`, and its keys match the CLI flags, e.g. `format = gif`,
  `background_color = WHITE`, `media_dir = …`. You can also set values in code at module top: `config.background_color = "#f3f4ef"`,
  `config.pixel_width = 1080`, `config.pixel_height = 1080`, `config.frame_rate = 30`. For a temporary override, use `with tempconfig({...}):` and create
  the scene inside the block. `manim cfg show` prints the resolved config.
- **Renderer.** `--renderer=cairo` is the default: CPU, deterministic, headless-safe. Use it. `--renderer=opengl` is faster and
  allows interactive live preview with `-l`, but it needs an OpenGL context, so it often fails in headless containers. It has thinner docs, and some
  mobjects behave differently there. Since 0.22.0 it also writes files by default.

## Recipes

All recipes assume `from manim import *`. Each is LaTeX-free unless marked otherwise. They use the default black background.
The layer colours are the ones defined on this repo's page (`--ODS` etc. in the template).

**1. Pipeline being drawn: source → ODS → DWD → DWS → ADS**
```python
LAYERS = [("Source", "#475467"), ("ODS", "#7a5af8"), ("DWD", "#0e9384"), ("DWS", "#3a5bd9"), ("ADS", "#d92d78")]

class Pipeline(Scene):
    def construct(self):
        boxes = VGroup(*[
            VGroup(RoundedRectangle(corner_radius=0.15, width=1.9, height=0.9, color=c, fill_opacity=0.15),
                   Text(name, font_size=30, color=c))
            for name, c in LAYERS
        ]).arrange(RIGHT, buff=0.75)
        arrows = VGroup(*[Arrow(a.get_right(), b.get_left(), buff=0.08, color=GREY)
                          for a, b in zip(boxes[:-1], boxes[1:])])
        self.play(FadeIn(boxes[0], shift=UP * 0.3))
        for arrow, box in zip(arrows, boxes[1:]):
            self.play(GrowArrow(arrow), FadeIn(box, shift=RIGHT * 0.3), run_time=0.6)
        dot = Dot(color="#d92d78").move_to(boxes[0])
        self.play(MoveAlongPath(dot, Line(boxes[0].get_center(), boxes[-1].get_center())),
                  run_time=2, rate_func=linear)
        self.play(Circumscribe(boxes[-1], color="#d92d78"))
        self.wait()
```

**2. Bar chart growing (no LaTeX: Rectangles + Text)**
```python
DATA = {"Q1": 120, "Q2": 180, "Q3": 150, "Q4": 240}
class Bars(Scene):
    def construct(self):
        base = Line(LEFT * 5, RIGHT * 5).shift(DOWN * 2.5)
        top = max(DATA.values())
        bars, names, vals = VGroup(), VGroup(), VGroup()
        for i, (k, v) in enumerate(DATA.items()):
            bar = Rectangle(width=1.2, height=4.5 * v / top, color=BLUE, fill_opacity=0.8, stroke_width=0)
            bar.move_to(base.get_left() + RIGHT * (1.6 + 2.2 * i), aligned_edge=DOWN)
            bars.add(bar); names.add(Text(k, font_size=28).next_to(bar, DOWN))
            vals.add(Text(str(v), font_size=28).next_to(bar, UP))
        self.play(Create(base), FadeIn(names))
        self.play(LaggedStart(*[GrowFromEdge(b, DOWN) for b in bars], lag_ratio=0.2))
        self.play(LaggedStart(*[FadeIn(t, shift=UP * 0.2) for t in vals], lag_ratio=0.2))
```
If LaTeX is installed, the built-in `BarChart(values=[...], bar_names=[...], y_range=[0, 250, 50])` also works.
Animate it with `chart.animate.change_bar_values([...])` and label it with `chart.get_bar_labels()`.

**3. Counter + bar driven by a ValueTracker**
```python
class Kpi(Scene):
    def construct(self):
        t = ValueTracker(0)
        bar = always_redraw(lambda: Rectangle(width=1.5, height=max(t.get_value() / 100 * 4, 1e-3),
                            color=TEAL, fill_opacity=0.8, stroke_width=0).move_to(DOWN * 2.5, aligned_edge=DOWN))
        label = always_redraw(lambda: Text(f"{t.get_value():.0f}%", font_size=40).next_to(bar, UP))
        self.add(bar, label)
        self.play(t.animate.set_value(87), run_time=3, rate_func=rate_functions.ease_out_cubic)
        self.wait()
```
Use `Text`, not `DecimalNumber`, when there is no LaTeX. `DecimalNumber` renders its digits with `MathTex`.

**4. Zoom into one node of a lineage graph**
```python
class Zoom(MovingCameraScene):          # plain Scene on manim main (> 0.22.1)
    def construct(self):
        nodes = VGroup(*[Circle(radius=0.35, color=BLUE, fill_opacity=0.3) for _ in range(6)]).arrange_in_grid(2, 3, buff=1.5)
        edges = VGroup(*[Line(nodes[i].get_center(), nodes[i + 3].get_center()) for i in range(3)])
        self.add(edges, nodes)
        self.camera.frame.save_state()
        self.play(self.camera.frame.animate.move_to(nodes[4]).set(width=4))
        self.play(Indicate(nodes[4]))
        self.play(Restore(self.camera.frame))
```

**5. SQL snippet revealed (Code uses Pygments, no LaTeX)**
```python
class Sql(Scene):
    def construct(self):
        code = Code(code_string="INSERT INTO dwd_order\nSELECT id, amt\nFROM ods_order\nWHERE dt = '2026-12-01';",
                    language="sql", background="window", add_line_numbers=False)
        self.play(FadeIn(code, shift=UP * 0.3))
        self.play(Circumscribe(code, color=YELLOW))
```

**6. Formula derivation (needs LaTeX)**
```python
class Yoy(Scene):
    def construct(self):
        a = MathTex(r"\text{YoY}", "=", r"\frac{x_t - x_{t-1}}{x_{t-1}}")
        b = MathTex(r"\text{YoY}", "=", r"\frac{x_t}{x_{t-1}}", "-", "1")
        self.play(Write(a)); self.wait(0.5)
        self.play(TransformMatchingTex(a, b)); self.wait()
```

**7. Transform one shape into another, and a GIF for docs**
```python
class Morph(Scene):
    def construct(self):
        s = Square(color=BLUE, fill_opacity=0.4)
        self.play(Create(s))
        self.play(Transform(s, Circle(color=GREEN, fill_opacity=0.4)))   # s now looks like the circle
        self.play(FadeOut(s))
```
Render it with `manim -ql --format=gif -o morph scene.py Morph`, which writes `media/videos/scene/480p15/morph.gif`.

## Pitfalls

- `-l` alone is live preview, not low quality, in 0.22+. Old tutorials using `-i`, `-g`, `--save_as_gif` or `--write_to_movie` fail on 0.22.
- `Tex`, `MathTex`, `DecimalNumber`, `Integer`, axes with `include_numbers=True` and `BarChart` all need LaTeX, and they fail with a `latex` not-found error
  when it is missing. Use `Text` and hand-built charts on LaTeX-less machines.
- `Text` with Chinese needs a CJK font that Pango can see. Pass `font="Noto Sans CJK SC"` or `"WenQuanYi Zen Hei"`, and check what is
  available with `fc-list :lang=zh` or `python3 -c "import manimpango; print(manimpango.list_fonts())"`. A missing font only logs a warning and renders tofu boxes.
- `Transform(a, b)` keeps `a` on screen, so later animate `a`, not `b`. Use `ReplacementTransform` if you want to keep working with `b`.
- Don't animate the same mobject twice in one `play()`; only the last `.animate` wins. This also applies to `.animate` on a group plus one of its children.
- `play()` needs at least one animation. Mobjects created but never `add`ed or animated don't appear. A scene with no `play`/`wait`
  calls cannot produce an explicitly requested video format.
- Updaters keep running. Call `clear_updaters()` before transforming an `always_redraw` mobject, and use a height of at least `1e-3` instead of 0 for rectangles.
- `MovingCameraScene` vs `Scene`: `self.camera.frame` exists on every scene only on main after 0.22.1. On 0.22.1, subclass `MovingCameraScene`.
- `-o` is rejected with `-a` or with several scenes. `-o x.mov --format=mp4` produces `x.mov.mp4`.
- Transparent output (`-t`) needs `--format=mov`, `webm` or `auto`. Transparent MP4 is rejected.
- Default mobject colour is `WHITE`. With a light `background_color`, give every `Text` and `Line` an explicit `color`.
- The OpenGL renderer needs a display or GL context. In CI or a container, stay on Cairo.

## 在本仓库使用

本仓库（`/home/user/lakehouse`）是数仓字典项目。前端只有一个自包含 HTML：`3.0/builder/templates/template.html`，由 `3.0/builder/build.py` 和 `2.0/builder/build.py` 内联数据后生成 `3.0/dist/index.html`、`2.0/dist/index.html`（约 7.5 MB，`file://` 打开，可能离线）。**Manim 不嵌入页面**，只作为旁路项目产出视频/GIF。

**适合做什么**
- 数据分层讲解：Source → ODS → DWD → DWS → ADS 逐层出现（配方 1，颜色直接用模板 `:root` 里的 `--SRC --ODS --DWD --DIM --DWS --ADS`）。
- 血缘讲解：一条字段从 ODS 表一路流到 ADS 指标，镜头跟随放大（配方 4 + `MoveAlongPath`）。
- 财报/指标口径流程：明细 → 汇总 → 指标公式（配方 2、3、6），或者展示一段建表/加工 SQL（配方 5）。

**建议目录**（新建，不影响 build）
```
media/manim/
  scenes.py        # 各 Scene
  manim.cfg        # [CLI] media_dir = out
  out/             # 渲染产物，加入 .gitignore（partial_movie_files 体积大）
```
要和页面浅色背景一致，就在 `scenes.py` 顶部写 `config.background_color = "#f3f4ef"`，并给每个 `Text` 显式设置 `color="#1b2233"`，因为默认是白字。
渲染：`cd media/manim && manim -qm scenes.py Pipeline`。草稿用 `-ql`，定稿用 `-qh`。要 GIF 就加 `--format=gif`，要网页友好的小文件就用 `--format=webm`。

**产物放哪 / 怎么链接**
- 首选：把 mp4/webm/gif 放在 `media/` 或 README/文档里用相对链接引用，例如 `[分层讲解视频](media/manim/out/videos/scenes/720p30/Pipeline.mp4)`。
- 如果确实要放进字典页面：只能在 `template.html` 里加一个 `<video autoplay muted loop playsinline src="data:video/webm;base64,...">`，并且只在文件很小（建议 < 300 KB，720p 以下、几秒、webm）时这样做。否则会让两个 dist 页面一起膨胀；页面离线打开时外链 URL 也可能失效。改模板后必须重建 2.0 和 3.0 两个页面。
- GIF 体积通常比 webm 大得多，只在 Markdown 渲染器不支持 `<video>` 时使用。

**云端容器检查**（容器里可能缺 LaTeX、CJK 字体、cairo/pango 开发头）
```bash
python3 --version                     # 需要 >= 3.11
python3 -c "import manim; print(manim.__version__)"
manim checkhealth                     # 一次检查 manim / latex / dvisvgm
which latex dvisvgm || echo "无 LaTeX：只用 Text/Code/手工图表，别用 MathTex/BarChart/DecimalNumber"
fc-list :lang=zh | head -3            # 中文字体（容器里常见的是 WenQuanYi Zen Hei）
ffmpeg -version | head -1             # Manim 本身不需要；只有转码/压缩 GIF 时才用
```
不要为了这个改动仓库的 Python 依赖或 build 脚本；Manim 放在独立的 venv 或 `uv` 项目里。
