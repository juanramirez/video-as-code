# An effect language of our own - design

Status: proposed, 2026-12-31. Size: a project (a definition format, a compiler to GLSL, `transition: fx/<name>` and
`fx:`, authoring tools, docs, gallery, import and tests).

## Intent

video-as-code should own its visual capabilities instead of exposing those of the engine under it, and new effects
should be easy to make - by a person or by an agent copying a visual reference. Both matter; making new effects weighs
a little more.

An effect is a YAML file that says what happens on screen, compiled to a GLSL shader of the project's own and run by
the frei0r plugins it already builds (`gltransition.so`, `glfilter.so`).

## Today

- Only melt renders. libopenshot exports `.osp` projects (`osp.py`) and runs `derive: {openshot}` before a render.
- Effects run three ways: MLT services (`wipe`, `affine`, `melt/`), GLSL through frei0r (`gl`, `ink_flip`, `glsl:`)
  and video generated beforehand (`derive`, `upscale`, animated titles).
- libopenshot 0.5.0 has no effect that runs a shader.
- Transitions are dispatched in three places: `scenes.py`, `parts.py` (`_transition`) and `schema.py`
  (`_parse_transition`).
- `render --split`'s segment key already covers the shader file a filter or transition names.

## Goals

- A new transition or clip effect is one YAML file, with no Python and, within the primitives, no GLSL.
- Definitions say nothing about MLT or any engine.
- Bundled definitions, and the user's own next to the project.
- Tools that make authoring quick: preview, contact sheet, errors that name the line, a primitives reference.
- Existing transitions and projects render exactly as before.

## Non-goals (of this design)

- Blurs over a neighbourhood (gaussian blur, glow, soft shadows): they need several passes in the plugin. Next design.
- Baking effects into video, `.osp` support for them, and rendering with libopenshot. See *Later*.
- Text, particles, frame feedback, tracking, audio reaction, more than two video inputs.
- Replacing `dissolve`, `wipe`, `affine`, `gl` or `ink_flip`.
- A text DSL of its own.

Anti-goal: the language growing loops and statements until it is a worse GLSL.

## Approaches

- **A. Full architecture** (DSL, graph, one compiler per engine). Most independent; every primitive is maintained
  several times and the engines never match exactly.
- **B. GLSL library and a parameter manifest.** Cheapest; every effect is still code.
- **C. Declarative YAML compiled to GLSL.** Chosen: validation and composition without programming, with `shader:`
  as the way out.

## The definition

```yaml
effect: iris-zoom            # the file's name
kind: transition             # transition | filter
description: The next clip opens in a circle while this one grows.
duration: 1.0                # default, seconds (transitions)
params:
  softness: {default: 0.05, min: 0, max: 0.5}
layers:                      # bottom first
  - source: from
    transform: {scale: "1 + 0.15 * p"}
  - source: to
    mask: {circle: {radius: "ease.out_cubic(p) * (diagonal / 2 + softness * height)", softness: "softness * height"}}
```

Top level: `effect`, `kind`, `description`, `duration`, `params` (numbers only), `background` (colour, default black),
`motion_blur` (`{shutter: 0..1, samples: 2..64}`, 32 by default), and either `layers` or `shader` (a `.glsl` file beside it).

A layer:

| Key | Meaning |
|---|---|
| `source` | `from`, `to` (transitions), `clip` (filters) or a colour |
| `transform` | `x`, `y`, `scale`, `scale_x`, `scale_y`, `rotate`, `yaw`, `pitch`, `anchor` |
| `edge` | outside the source: `transparent`, `clamp`, `mirror`, `repeat`; by default `clamp` for a displaced layer, `transparent` otherwise |
| `displace` | `map` (`noise: {scale, seed}` or `image: path`) and `amount` |
| `color` | `brightness`, `contrast`, `saturation` |
| `mask` | `circle`, `rect`, `gradient`, `image` or `luma` (of the layer itself), with `softness` and `invert` |
| `opacity` | 0..1 |
| `blend` | `over` (default), `add`, `multiply`, `screen` |

The order within a layer is fixed, whatever order the keys are written in: displace and transform (where the source
is sampled), then colour, mask, opacity and blend.

### Expressions

Any number may be a string expression. Names: `p`, `width`, `height`, `diagonal`, `pi` and the effect's parameters.
Operators: `+ - * / %` and unary minus. Functions: `min max abs clamp mix smoothstep sin cos sqrt pow floor`,
`noise(x, y)`, and `ease.{in,out,in_out}_{sine,quad,cubic,expo}`. Nothing else: they are parsed with Python's `ast`
against that list and never executed.

## Semantics

- **Time:** `p` goes from 0 to 1, both included. In a transition, the first frame is exactly `from` and the last
  exactly `to`: the compiled shader returns the source there, as `ink_flip` does.
- **No state:** a frame depends only on its inputs, `p`, the parameters and seeds, so `--split`, `--from/--to` and
  `watch` work.
- **Coordinates:** origin at the frame's centre, `y` down, in pixels of the project's canvas. `rotate` in degrees,
  clockwise. `yaw`/`pitch` use a fixed camera in which an untransformed layer fills the frame. Masks are in frame
  coordinates and don't move with the layer's transform.
- **Colour and alpha:** 8-bit sRGB, as the plugins work today; premultiplied inside the compiled shader, converted at
  its edges. MLT hands the plugin straight (not premultiplied) alpha and reads what it returns the same way (measured in the prototype).
- **Motion blur** is a shutter, not a radius: the graph is evaluated at `samples` instants within `shutter` of a
  frame and averaged. It blurs the movement the effect adds, not what moves inside the video, and costs that many
  times more.

## Using one

```yaml
scenes:
  - transition: fx/iris-zoom
    transition_duration: 1.0
    fx_params: {softness: 0.1}
    clips: [a.jpg, b.jpg]
timeline:
  tracks:
    - type: video
      clips:
        - {clip: beach, start: 0, duration: 4, fx: my-effect}        # or {effect: my-effect, params: {...}}
```

`parts:` entries take the same keys, and `transitions:` takes `type: fx/<name>` with `fx_params`. Without
`transition_duration`, the definition's `duration` is used (1.0 if it has none). A filter's `p` runs over the clip.

A name is looked up in the project's `effects/<name>.yaml`, then among the bundled ones. A project's file may not
take a bundled name.

A path with `=` or `;` must still reach the plugin: MLT reads such a property as keyframes, and the render comes
out black without failing.

## Parts

- **Definition loader** (`fx/definition.py`): YAML to a checked definition; knows nothing of GLSL or MLT.
- **Expressions** (`fx/expr.py`): parse, check names, emit GLSL.
- **Graph** (`fx/graph.py`): immutable dataclasses - the intermediate representation. Each node is a picture as a
  function of position and time.
- **Compiler** (`fx/glsl.py`): graph, canvas, frame rate, duration and parameter values to one shader, written to
  `.effects/<content hash>.glsl` next to the YAML. A header comment records the effect and parameters, which
  `reverse.py` reads to give `fx/<name>` back.
- **MLT adapter:** a `MeltService` for `frei0r.gltransition` or `frei0r.glfilter`, as `gl` and `glsl:` make today.

Without the plugins built, validation says to run `install-gl-transitions`, as for `gl`.

## Authoring tools

- `video-as-code effect preview <name> [--from a.jpg --to b.jpg] [--param k=v]`: a short video of the effect alone,
  with bundled sample pictures by default.
- `video-as-code effect frames <name>`: a contact sheet of frames with their `p`, to compare with a reference. It also
  reports a visible jump next to either end.
- `video-as-code effect check <file>`: validation alone; every error names the file, line and key.
- `docs/effects.md`: the format and every primitive with an example, written so an agent can work from it.
- The gallery plays every bundled effect.

A primitive is added only when a concrete effect needs it.

## Order of work

1. Throwaway prototype: `whip-pan`, `iris-zoom` and `liquid` written by hand as GLSL from their YAML, to settle the
   syntax and measure `motion_blur`. Findings are brought back before going on.
2. One dispatcher for transitions in place of the three, changing no output.
3. Loader, expressions, graph and compiler; `transition: fx/<name>` with validation, schema, import and gallery.
4. The authoring tools and `docs/effects.md`.
5. `fx:` on clips.

## Tests

Expressions: what is accepted, and that everything else is rejected. Definitions: each error with its line. Compiler:
the same input gives the same file, a changed parameter another. Renders through melt, skipped without the plugin:
first and last frame equal the sources, and one probe pixel per primitive, compared with tolerance (GPU drivers
differ). Import round trip. Existing transition tests unchanged after step 2.

## Risks

- `ink_flip`-like effects (3D cards, tone layers, occlusion) stay hand-written GLSL: not every reference will be
  expressible.
- Debugging generated code: the compiler comments each block with the YAML line it came from.
- kdenlive keeps the effect, but its parameters can't be edited there.
- `.kdenlive` files point at `.effects/`: deleting it breaks them until the next build.

## Later

Each with its own design, in this order: several passes (blur, glow); **baking**, computing an effect beforehand into
a lossless video that any engine can just play (without melt: ffmpeg for the frames and the same plugin, if it can be
driven from Python - unverified), and with it `.osp` support; then rendering with libopenshot, which also means
covering what the `.osp` export leaves out today.

## Left to the builder

Module boundaries inside `fx/`, the shader's internal layout, the sample pictures, message texts (in `i18n.py`, both
languages) and how `.effects/` is handled by `clean` and `autoprune`.
