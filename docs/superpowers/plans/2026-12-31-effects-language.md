# Effect Language Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new transition or clip effect is one YAML file, compiled to a GLSL shader that the project's frei0r plugins run.

**Architecture:** A new package `video_as_code.fx` (expressions, definition loader, immutable graph, GLSL compiler) that knows nothing of MLT, plus a thin adapter returning a `MeltService` for `frei0r.gltransition` / `frei0r.glfilter`. Transition dispatch, today repeated in three files, is unified first.

**Tech Stack:** Python >= 3.9, PyYAML, GLSL ES 3.00, C (the existing plugins), pytest, melt, ffmpeg.

**Spec:** `docs/superpowers/specs/2026-12-31-effects-language-design.md`

## Global Constraints

- No new runtime dependency (PyYAML only); Python >= 3.9.
- Code, YAML keys, identifiers and file names in English. User messages go in `i18n.py`, in both `en` and `es`.
- One commit per change. Every task that changes what a user can write also updates `README.md` / `docs/`.
- Existing transitions and projects render exactly as before.
- `src/video_as_code/project.schema.json` is committed: regenerate it when `yamlschema.py` or `docs/project-yaml.md` change (`tests/test_yamlschema.py::test_the_shipped_schema_is_up_to_date`).
- Expressions are parsed with `ast` against a list and never executed.
- Out of scope: blurs over a neighbourhood, baking, `.osp` support, libopenshot rendering, text, more than two video inputs.
- Tests that render use the `plugin` fixture of `tests/test_gltransitions.py` and compare with tolerance.
- Baseline on this machine: `python3 -m pytest tests/test_inkflip.py tests/test_gltransitions.py tests/test_yamlschema.py` → 107 passed.

## Review Focus

1. A project folder with spaces, accents, `=` or `;`: effects and their images render the same, never black (Tasks 7, 8).
2. An expression that divides by zero or gives NaN (`scale: "p"` at `p=0`): that layer is not drawn, no black or garbage (Task 5).
3. A portrait canvas (1080×1920): shapes and movements stay proportional, circles stay round (Task 6).
4. One effect used twice with different parameters or durations: two shaders, neither overwrites the other (Task 5).
5. A transition of one or two frames: compiles and renders, no division by zero from `frames - 1` (Task 5).

## Files

```
src/video_as_code/transitions.py        new: the one dispatcher of transition kinds
src/video_as_code/fx/__init__.py        new: adapter (name -> MeltService), from_properties
src/video_as_code/fx/expr.py            new: expression -> GLSL
src/video_as_code/fx/graph.py           new: immutable dataclasses
src/video_as_code/fx/definition.py      new: YAML -> graph, errors with lines; lookup by name
src/video_as_code/fx/glsl.py            new: graph -> shader source, written by content hash
src/video_as_code/fx/tools.py           new: preview, frames, check
src/video_as_code/fx_data/*.yaml        new: bundled effects
docs/effects.md                         new: format and primitives
tests/test_transitions.py, tests/test_fx_*.py
```

---

### Task 1: Throwaway prototype (gate)

**Files:** only under the session scratchpad. Nothing is committed.

- [ ] **Step 1:** Write by hand the GLSL that `whip-pan` (with `shutter: 0.6, samples: 12`), `iris-zoom` and `liquid` (the spec's and proposal's YAML) should compile to, as `vec4 transition(vec2 uv)`.
- [ ] **Step 2:** Render each between two photos with `gl`-style `melt/frei0r.gltransition` at 1920×1080, 30 fps. Time them against `dissolve`, with `samples` 1, 8 and 16.
- [ ] **Step 3:** Find out what alpha the plugin receives and what happens to the alpha it returns: a transition and a `frei0r.glfilter` filter over a lower track, with a half-transparent PNG.
- [ ] **Step 4:** Time one of them on the CPU (`LIBGL_ALWAYS_SOFTWARE=1`).
- [ ] **Step 5: Stop.** Show the three videos, the timings, the alpha finding and any change the syntax needs. Wait for the user before Task 2.

---

### Task 2: One dispatcher for transitions

**Files:**
- Create: `src/video_as_code/transitions.py`, `tests/test_transitions.py`
- Modify: `scenes.py` (`compile_scenes`), `parts.py` (`_transition`), `schema.py` (`_parse_transition`)

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class Keys:  # the names one level uses
    softness: str; reverse: str; properties: str; luma_error: str
SCENE = Keys("luma_softness", "luma_reverse", "transition_properties", "validation.scene_luma_invalid")
LOW_LEVEL = Keys("softness", "reverse", "properties", "validation.transition_luma_invalid")

@dataclass(frozen=True)
class Canvas:
    width: int; height: int; fps: float; base: Path

# (track_a, track_b, start_s, end_s, (clip_a, clip_b)) -> a *TransitionSpec
Maker = Callable[[str, str, float, float, tuple[str, str]], object]

def prepare(kind: str, raw: Mapping, ctx: str, errors: list[str], keys: Keys, canvas: Canvas) -> Optional[Maker]
def default_duration(kind: str, raw: Mapping, canvas: Canvas) -> float   # ink_flip 2.0, others 1.0
def is_two_source(kind: str) -> bool   # wipe, affine, gl, ink_flip, melt/*
```

- [ ] **Step 1:** Write tests: for each of `wipe`, `affine`, `gl`, `ink_flip`, `melt/luma`, the spec a `Maker` returns equals the dataclass built today (same fields and values), with `SCENE` and with `LOW_LEVEL` key names; `prepare("affine", {"style": "spin"}, ...)` returns `None` with one error.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_transitions.py` → fails, no module `transitions`.
- [ ] **Step 3:** Implement and make the three call sites use it. Note: `parts:` today accepts a wrong `style` or a non-boolean `luma_reverse` silently; it now reports them, as `scenes:` does. Add a test for it.
- [ ] **Step 4:** Before changing the call sites and after, save `video-as-code build` of every file in `examples/` to two folders and `diff -r` them → no differences. Full suite passes.
- [ ] **Step 5:** Commit `refactor: one dispatcher for transition kinds`.

---

### Task 3: Expressions

**Files:** Create `fx/__init__.py` (empty for now), `fx/expr.py`, `tests/test_fx_expr.py`.

**Interfaces:**
- Produces: `class ExprError(ValueError)`; `compile_expr(source: str | int | float, names: Collection[str]) -> str` — a GLSL float expression. `ease.in_out_cubic(x)` becomes `ease_in_out_cubic(x)`, `noise(x, y)` becomes `fx_noise(vec2(x, y), 0.0)`, `%` becomes `mod()`, integers gain `.0`.

- [ ] **Step 1:** Write tests:

```python
NAMES = ("p", "width", "softness")
assert compile_expr(3, NAMES) == "3.0"
assert compile_expr("-width * ease.in_out_cubic(p)", NAMES) == "((-width) * ease_in_out_cubic(p))"
assert compile_expr("p % 2", NAMES) == "mod(p, 2.0)"

@pytest.mark.parametrize("bad", ["__import__('os')", "p.real", "p ** 2", "p if p else 1", "p < 1", "[p]", "'a'",
                                 "True", "open(1)", "ease.bounce(p)", "q + 1", "min(p)", "p +", "", "1e999"])
def test_rejected(bad):
    with pytest.raises(ExprError):
        compile_expr(bad, NAMES)
```

- [ ] **Step 2:** Run → fails on import.
- [ ] **Step 3:** Implement with `ast.parse(mode="eval")` and a visitor that allows only the spec's operators and functions, checking argument counts. `diagonal` and `pi` are names the caller passes.
- [ ] **Step 4:** Run → passes.
- [ ] **Step 5:** Commit `fx: expressions compiled to GLSL`.

---

### Task 4: Definitions and graph

**Files:** Create `fx/graph.py`, `fx/definition.py`, `tests/test_fx_definition.py`; add messages to `i18n.py`.

**Interfaces:**
- Consumes: `compile_expr` (to check every expression at load time).
- Produces, all frozen dataclasses in `graph.py`:

```python
Value(source: str | float, line: int)
Param(default: float, min: float | None, max: float | None)
Displace(kind: str, amount: Value, scale: Value | None, seed: int, image: Path | None)  # kind: noise | image
Mask(shape: str, args: Mapping[str, Value], softness: Value, invert: bool, image: Path | None)
Layer(source: str, color: tuple[float, float, float] | None, transform: Mapping[str, Value],
      anchor: tuple[Value, Value], edge: str, displace: Displace | None, adjust: Mapping[str, Value],
      mask: Mask | None, opacity: Value, blend: str, line: int)
Effect(name: str, kind: str, description: str, duration: float, params: Mapping[str, Param],
       background: tuple[float, float, float], motion_blur: tuple[float, int] | None,
       layers: tuple[Layer, ...], shader: Path | None, path: Path)
```

- `definition.load(path: Path, errors: list[str]) -> Effect | None`
- `definition.find(name: str, base: Path) -> Path | None` — `base/effects/<name>.yaml`, then `fx_data/<name>.yaml`.
- `definition.bundled() -> tuple[str, ...]`

Mask arguments: `circle {radius, center}`, `rect {x, y, width, height}`, `gradient {angle, position}`, `luma {below}`, `image {file, below}`. `softness` extends inward (a circle of radius 0 shows nothing). `motion_blur`: `shutter` 0..1, `samples` 2..64, default 32. Defaults: `edge: clamp` for a layer with `displace`, else `transparent`; `blend: over`, `opacity: 1`, `background: black`, `duration: 1.0`.

- [ ] **Step 1:** Write tests: the spec's `iris-zoom` loads with 2 layers and `params["softness"].default == 0.05`; each of these gives `None` and one error that contains the file name, `:<line>:` and the key: unknown top-level key, unknown layer key, unknown name in an expression, `source: from` in a `filter`, both `layers` and `shader`, `samples: 65`, parameter default outside its range, `effect:` differing from the file name. `find("../x", base)` and `find("A B", base)` are `None` (names match `[a-z0-9_-]+`); a project file named like a bundled one is an error.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement. Take line numbers from `yaml.compose`'s node marks.
- [ ] **Step 4:** Run → passes.
- [ ] **Step 5:** Commit `fx: effect definitions`.

---

### Task 5: Compiler: layers, transform, blend, motion blur

**Files:** Create `fx/glsl.py`, `tests/test_fx_glsl.py`; add the adapter to `fx/__init__.py`.

**Interfaces:**
- Consumes: `graph.Effect`, `compile_expr`.
- Produces:
  - `glsl.compile(effect, *, width: int, height: int, fps: float, duration: float, params: Mapping[str, float]) -> str`
  - `glsl.write(source: str, base: Path) -> Path` → `base/.effects/<first 16 hex of sha256>.glsl`
  - `fx.service(name, params, *, kind: str, base: Path, width, height, fps, duration, ctx, errors) -> Optional[MeltService]` — properties `shader`, `progress="0=0;-1=1"`, `uniforms=""`; checks the parameters against their ranges and that the plugin is installed (same message as `gl`).

Rules: canvas, parameters and duration are constants baked into the source. The first line is `// video-as-code effect: <name> <params as JSON>`. Each layer's block is preceded by `// <file>:<line>`. A transition returns `getFromColor(uv)` at `progress <= 0` and `getToColor(uv)` at `>= 1`. Screen position `s` is in canvas pixels, centre origin, `y` down; a layer samples at `R(-rotate) * (s - (x, y) - anchor) / (scale * (scale_x, scale_y)) + anchor`. A zero or non-finite scale, opacity or position skips the layer. Colours are premultiplied inside; `over`, `add`, `multiply`, `screen` follow the W3C compositing formulas. Motion blur averages `samples` evaluations at `p + (k/(samples-1) - 0.5) * shutter / max(frames - 1, 1)`, clamped to 0..1, with `frames = round(duration * fps)`.

- [ ] **Step 1:** Write tests. Without rendering: same inputs give the same path; another parameter value or duration gives another and both files remain; `duration=1/30` compiles with no `/0.0` in the source. Rendering through melt (helpers of `tests/test_inkflip.py`, calling the plugin by `transition: melt/frei0r.gltransition` with the written shader): a `to` layer with `transform: {x: "width * (1 - p)"}` shows `to` on the right half and `from` on the left at `p=0.5`; `scale: "p * 0"` leaves only `from`; frames at `p=0` and `p=1` differ from the plain clips by a mean `< 2`; with `motion_blur` the moving edge spans more than 4 intermediate columns, without it at most 2; `blend: add` of two mid-greys is brighter than either; a `source: "#ff0000"` layer under a half-scaled clip shows red around it, and `background` shows where no layer is; a two-frame transition renders.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement. The scene is one function `vec4 scene(float p, vec2 s)` so motion blur only calls it repeatedly.
- [ ] **Step 4:** Run → passes.
- [ ] **Step 5:** Commit `fx: compile effects to GLSL`.

---

### Task 6: Compiler: masks, displacement, colour, perspective, edges

**Files:** Modify `fx/glsl.py`, `tests/test_fx_glsl.py`.

**Interfaces:** unchanged. `noise.scale` is the number of noise cells across the frame's height; displacement is `(noise - 0.5) * 2 * amount` px, x and y from `seed` and `seed + 1`. `brightness` adds (-1..1), `contrast` scales about 0.5, `saturation` scales from grey. `yaw`/`pitch` in degrees with a pinhole camera in which an untransformed layer fills the frame; positive yaw moves the right edge away. `image` masks and maps report an error until Task 8.

- [ ] **Step 1:** One render test per primitive with a probe pixel: circle mask (centre shows `to`, corner `from`), the same on a 240×320 portrait canvas is round (equal radius horizontally and vertically, ±2 px); `rect`; `gradient` at angle 0; `luma`; `invert`; noise displacement changes pixels and is identical between two renders; `saturation: 0` gives r=g=b ±3; `edge: mirror` and `clamp` differ from `transparent` in the uncovered area; `yaw: 45` leaves background in the corners and a taller left side.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run → passes.
- [ ] **Step 5:** Commit `fx: masks, displacement, colour and perspective`.

---

### Task 7: `transition: fx/<name>`

**Files:** Modify `transitions.py`, `scenes.py`, `parts.py`, `schema.py`, `yamlschema.py`, `reverse.py`, `gallery.py`, `videorepo.py` (`.effects/` in its ignore list), `.gitignore`, `pyproject.toml` (`fx_data/*.yaml`), `docs/project-yaml.md`, `README.md`, `project.schema.json`. Create `fx_data/whip-pan.yaml`, `iris-zoom.yaml`, `liquid.yaml`, `tests/test_fx_transition.py`.

**Interfaces:**
- Consumes: `fx.service`, `definition.find/load`, `transitions.prepare`.
- Produces: `fx.from_properties(props: dict[str, str]) -> Optional[tuple[str, dict]]` — from the shader's header line when it is under a `.effects/` folder.
- Keys: `transition: fx/<name>` + `fx_params` (scenes, parts); `type: fx/<name>` + `fx_params` (`transitions:`). Without `transition_duration`, the definition's `duration`.

- [ ] **Step 1:** Tests: each bundled effect renders between `pictures[:2]` with ends equal to the clips; a project's own `effects/mine.yaml` works, also from folders named `mi vídeo ñ` and `a=b;c`; in `parts:` and in `transitions:`; wrong parameter, unknown name (with the closest match) and audio-only scene are validation errors; build → import → build gives the same XML; `transition_duration` omitted uses `0.65` for `whip-pan`; editing the YAML changes `splitrender.segment_key`; without the plugin the error names `install-gl-transitions`.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement. Gallery: one card per bundled effect, as `gl_entries`.
- [ ] **Step 4:** Run the full suite → passes. Regenerate the schema.
- [ ] **Step 5:** Commit `transition: fx/<name>, effects defined in YAML`, with its three effects and docs.

---

### Task 8: Image textures for masks and displacement maps

**Files:** Modify `gltransitions_data/gltransition.c`, `glfilter.c`, `fx/glsl.py`, `fx/__init__.py`, `tests/test_fx_glsl.py`.

**Interfaces:** the plugins take `image0` and `image1` (string parameters, paths of binary PGM files), bound as `uniform sampler2D image0, image1`; separate properties, so paths may hold spaces. The adapter converts the definition's image with ffmpeg to `.effects/<hash>.pgm`. A third image in one effect is a validation error.

- [ ] **Step 1:** Tests: an `image` mask and an `image` displacement map from a generated left-to-right ramp, also with spaces in the folder's name; a missing file is an error with the line; `gl` and `ink_flip` tests still pass.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement. The plugin source hash changes, so `install-gl-transitions` has to be run again: say so in `README.md`.
- [ ] **Step 4:** Run → passes.
- [ ] **Step 5:** Commit `fx: image masks and displacement maps`.

---

### Task 9: Authoring tools

**Files:** Create `fx/tools.py`, `docs/effects.md`, `tests/test_fx_tools.py`; modify `cli.py`, `README.md`, `i18n.py`.

**Interfaces:**
- `video-as-code effect preview NAME [--from FILE --to FILE] [--param K=V]... [-o out.mp4]`
- `video-as-code effect frames NAME [same options] [-o sheet.png]` — 9 frames, `p` = 0, 0.125, …, 1, labelled; warns when the frame next to an end differs from that end by a mean above 25.
- `video-as-code effect check FILE`
- `NAME` is looked up from the current folder. Without pictures, two are generated with ffmpeg. For a filter, `--from` is the clip.

- [ ] **Step 1:** Tests: `preview` writes a video of `duration * fps` frames; `frames` writes a PNG; an effect with a jump at the end (`opacity: "0"` on `to`) prints the warning; `check` exits 1 naming file and line; every key in `graph.py`'s vocabulary appears in `docs/effects.md`, and every YAML block there loads.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement; write `docs/effects.md` so an agent can author from it: format, expressions, each primitive with an example, and the work loop (write, `check`, `frames`, compare).
- [ ] **Step 4:** Run → passes.
- [ ] **Step 5:** Commit `effect preview, frames and check`.

---

### Task 10: `fx:` on a clip

**Files:** Modify `models.py`, `schema.py`, `scenes.py`, `xmlgen.py`, `reverse.py`, `yamlschema.py`, `gallery.py`, `docs/project-yaml.md`, `docs/effects.md`, `project.schema.json`; create `fx_data/vignette-push.yaml`, `tests/test_fx_filter.py`.

**Interfaces:**
- `fx: <name>` or `fx: {effect: <name>, params: {...}}` → `ClipPlacementSpec.fx`, resolved to `ResolvedPlacement.fx_filter: Optional[MeltService]` (`frei0r.glfilter`), emitted where `glsl_filter` is. `duration` for the compiler is the placement's length.
- A filter's shader is `vec4 effect(vec2 uv)` reading `getColor`.

- [ ] **Step 1:** Tests: `vignette-push` (slow zoom with a circle mask) darkens the corners and leaves the centre; `p` runs over the clip; works on a `scenes:` clip; a `transition` effect used as `fx:` is an error and vice versa; import round trip; `.osp` export names `fx` in its omission warning.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Full suite passes; regenerate the schema.
- [ ] **Step 5:** Commit `fx: on clips`.
