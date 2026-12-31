# Writing effects

An effect is a YAML file that says how layers of pictures are moved, masked and
blended over time. It's compiled to a shader and drawn on the GPU, so writing
one needs no GLSL. This page is all that's needed to write one.

A project's own effects are `effects/<name>.yaml`, next to its YAML, and are
used as `transition: fx/<name>` (see `docs/project-yaml.md`). `whip-pan`,
`iris-zoom`, `liquid` and the filter `vignette-push` come with video-as-code; a
project's file may not take a bundled name. The plugins are built once with
`video-as-code install-gl-transitions`.

## The work loop

1. Write `effects/<name>.yaml`.
2. `video-as-code effect check effects/<name>.yaml` - mistakes, with their line.
3. `video-as-code effect frames <name> --from a.jpg --to b.jpg` - a sheet,
   `<name>.png`, of 9 frames at `p` = 0, 0.125, ... 1. Look at it. It warns when
   the picture jumps at either end.
4. `video-as-code effect preview <name> --from a.jpg --to b.jpg` - the
   transition alone, `<name>.mp4`.

Run `frames` and `preview` from the folder that has `effects/`. Both take
`--param softness=0.2` (repeatable) and `-o`; without `--from`/`--to` they use
two generated pictures.

When copying an effect from a video, compare its frames with the sheet at the
same `p`: first where each picture's edges are, then how fast they move (the
easing), then softness, blur and colour.

## A transition

```yaml
effect: push-up            # the file's name: a-z, 0-9, _ and -
kind: transition
description: The next clip pushes this one up.
duration: 0.8              # seconds, unless the project says otherwise
layers:                    # bottom first
  - source: from
    transform: {y: "-height * ease.in_out_cubic(p)"}
  - source: to
    transform: {y: "height * (1 - ease.in_out_cubic(p))"}
```

In a transition, `p` goes from 0 to 1 over it. The first and last frames are always
exactly the clip leaving and the one arriving, so the layers should reach those
pictures by themselves, or the video jumps.

| Top-level key | Default | Meaning |
|---|---|---|
| `effect` | *(required)* | The name: the file's. |
| `kind` | *(required)* | `transition` (between two clips) or `filter` (on one). |
| `description` | - | One line, shown in the gallery. |
| `duration` | `1.0` | Seconds. |
| `params` | - | Numbers the project may change: `{<name>: {default, min, max}}`. |
| `background` | `"#000000"` | Under the layers (a filter's is transparent unless written). |
| `motion_blur` | - | `{shutter: 0..1, samples: 2..64}` (32 samples): blurs what moves. |
| `layers` | | The pictures drawn, bottom first. Either this or `shader`. |
| `shader` | | Your own GLSL instead (below). |

## A filter

On one clip, as `fx: <name>` on it. Its only picture is `source: clip`, `p`
goes over the clip's length, and nothing is under the layers unless
`background` says so.

```yaml
effect: fade-to-blue
kind: filter
layers:
  - source: clip
    color: {saturation: "1 - p"}
  - source: "#0000ff"
    opacity: "0.4 * p"
```

`--from` gives `effect frames` and `preview` the clip to try it on.

## Numbers and expressions

Every number below may be an expression in quotes, computed for each frame:

| Name | |
|---|---|
| `p` | progress, 0 to 1 |
| `width`, `height`, `diagonal` | of the frame, in pixels |
| `pi` | |
| a parameter's name | its value |

Operators `+ - * / %` and unary minus. Functions: `min`, `max`, `abs`,
`clamp(x, low, high)`, `mix(a, b, t)`, `smoothstep(edge0, edge1, x)`, `sin`,
`cos`, `sqrt`, `pow`, `floor`, `noise(x, y)` and the easings `ease.in_X(t)`,
`ease.out_X(t)`, `ease.in_out_X(t)`, with X one of `sine`, `quad`, `cubic`,
`expo`. There is no `**`.

Sizes relative to `height` or `width` look the same at every resolution. A
value that is no number (`sqrt(-1)`, `1 / 0`) drops that layer for the frame.

## Layers

| Key | Meaning |
|---|---|
| `source` | `from` (the clip leaving), `to` (the one arriving), `clip` (a filter's) or a colour, `"#rrggbb"`. |
| `transform` | Where it is. |
| `edge` | What's outside the picture. |
| `displace` | Moves its pixels one by one. |
| `color` | Its brightness, contrast, saturation. |
| `mask` | What of it shows. |
| `opacity` | 0 to 1. |
| `blend` | `over`, `add`, `multiply` or `screen`. |

Whatever order they're written in: the picture is sampled (displace and
transform), then colour, mask, opacity and blend.

### transform and edge

Positions are in pixels from the frame's centre, `x` right and `y` down.

| Key | Default | Meaning |
|---|---|---|
| `x`, `y` | `0` | Moves it. |
| `scale`, `scale_x`, `scale_y` | `1` | Sizes it; 0 hides it. |
| `rotate` | `0` | Degrees, clockwise. |
| `yaw`, `pitch` | `0` | Degrees, turned in perspective around its vertical or horizontal axis; positive `yaw` moves the right edge away, positive `pitch` the top. |
| `anchor` | `[0, 0]` | The point it scales and turns around. |

`edge` is `transparent`, `clamp` (the border's pixels go on), `mirror` or
`repeat`; `clamp` for a displaced layer and `transparent` otherwise.

```yaml
effect: flip-away
kind: transition
layers:
  - source: to
  - source: from
    transform: {yaw: "90 * ease.in_sine(p)", anchor: ["-width / 2", 0]}
```

### displace

`{map: {noise: {scale, seed}}, amount}` moves each pixel up to `amount` pixels;
`scale` is the number of noise cells across the frame's height (4 unless said),
and `seed` picks another pattern.

`{map: {image: map.png}, amount}` takes the movement from a picture stretched
over the frame: mid grey leaves a pixel where it is, white and black move it
`amount` pixels each way (in both x and y).

### color

`brightness` is added (-1 to 1), `contrast` scales around grey (1: as it is),
`saturation` from grey (0) through itself (1).

### mask

One of these, each also with `softness` (pixels of soft edge, inwards; for
`luma`, `image` and `gradient` it is in their own 0..1) and `invert: true`:

| Mask | Shows |
|---|---|
| `circle: {radius, center: [x, y]}` | inside the circle |
| `rect: {width, height, x, y}` | inside the rectangle |
| `gradient: {angle, position}` | up to `position` (0..1) along `angle` (0: left to right, 90: top to bottom) |
| `luma: {below}` | the layer's own parts as dark as `below` (0..1) |
| `image: {file, below}` | where the picture `file`, stretched over the frame, is as dark as `below` |

```yaml
effect: ink-wipe
kind: transition
params:
  softness: {default: 0.1, min: 0, max: 1}
layers:
  - source: from
  - source: to
    mask: {image: {file: map.png, below: "p * (1 + softness)", softness: softness}}
```

An effect reads two images at most. Paths are relative to the effect's YAML.

## Motion blur

`motion_blur: {shutter: 0.6}` averages `samples` positions across `shutter`
(0 to 1) of a frame's time. It costs: leave it out of what doesn't move fast.

## Your own shader

When layers aren't enough, `shader: name.glsl` (a file beside the YAML) replaces
them, with a gl-transitions function:

```yaml
effect: my-shader
kind: transition
duration: 1.2
shader: my-shader.glsl
params:
  turns: {default: 2}
```

```glsl
vec4 transition(vec2 uv) {
    return mix(getFromColor(uv), getToColor(uv), step(fract(uv.x * turns), progress));
}
```

It has `getFromColor(uv)`, `getToColor(uv)` (uv from the bottom left),
`progress` and `ratio`, and each parameter as a `const float`. It must return
the clips themselves at `progress` 0 and 1. For a `filter`: `vec4 effect(vec2
uv)`, with `getColor(uv)`, `progress`, `time`, `ratio` and `resolution`.

## The ones that come with it

Use them as they are, or copy one's YAML (`src/video_as_code/fx_data/<name>.yaml`)
into `effects/` under another name and change it.

| Effect | Kind | What it does | Parameters | Seconds | Read it for |
|---|---|---|---|---|---|
| `whip-pan` | transition | The camera whips to the right. | - | 0.65 | `motion_blur` |
| `iris-zoom` | transition | The next clip opens in a circle while this one grows. | `softness` | 1.0 | a `circle` mask |
| `liquid` | transition | This clip melts into the next, both rippling. | `amount` | 1.0 | `displace` with noise |
| `breathe` | transition | This clip swells gently as it fades, and the next one settles into place. | `amount` | 0.9 | two layers scaled against each other |
| `bloom` | transition | A dissolve through a soft glow. | `glow` | 1.0 | `color: {brightness}` |
| `shadows-first` | transition | The next clip surfaces through its shadows first, then its lights. | `softness` | 1.2 | a `luma` mask |
| `drift` | transition | Both clips glide a little to the left while one turns into the other. | `distance` | 0.9 | `edge: mirror` |
| `veil` | transition | A wide, soft diagonal veil uncovers the next clip. | `angle`, `softness` | 1.1 | a `gradient` mask |
| `tip-away` | transition | This clip leans back and lies down, uncovering the next one as it brightens. | `shade` | 1.1 | `pitch` around an `anchor` |
| `vignette-push` | filter | A slow push in, the borders darkened. | `zoom`, `dark` | the clip's | an inverted mask over a colour |
