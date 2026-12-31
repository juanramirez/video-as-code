"""graph.Effect as a GLSL ES 3.00 shader for the frei0r plugins: the canvas,
the parameters and the duration baked in, so the file says it all and its
name is its content's hash.

A layer is a picture as a function of the frame's position `s` (canvas
pixels, centre origin, y down) and of `p`; colours are premultiplied inside."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Mapping

from .expr import compile_expr
from .graph import Effect, Layer

SHADERS_DIR = ".effects"
HEADER = "// video-as-code effect: "

_HELPERS = """
float fx_in_sine(float t) { return 1.0 - cos(t * pi / 2.0); }
float fx_out_sine(float t) { return sin(t * pi / 2.0); }
float fx_in_out_sine(float t) { return -(cos(pi * t) - 1.0) / 2.0; }
float ease_in_sine(float t) { return fx_in_sine(t); }
float ease_out_sine(float t) { return fx_out_sine(t); }
float ease_in_out_sine(float t) { return fx_in_out_sine(t); }
float ease_in_quad(float t) { return t * t; }
float ease_out_quad(float t) { return 1.0 - (1.0 - t) * (1.0 - t); }
float ease_in_out_quad(float t) { return t < 0.5 ? 2.0 * t * t : 1.0 - 2.0 * (1.0 - t) * (1.0 - t); }
float ease_in_cubic(float t) { return t * t * t; }
float ease_out_cubic(float t) { return 1.0 - (1.0 - t) * (1.0 - t) * (1.0 - t); }
float ease_in_out_cubic(float t) { return t < 0.5 ? 4.0 * t * t * t : 1.0 - 4.0 * (1.0 - t) * (1.0 - t) * (1.0 - t); }
float ease_in_expo(float t) { return t <= 0.0 ? 0.0 : pow(2.0, 10.0 * t - 10.0); }
float ease_out_expo(float t) { return t >= 1.0 ? 1.0 : 1.0 - pow(2.0, -10.0 * t); }
float ease_in_out_expo(float t) {
    return t <= 0.0 ? 0.0 : t >= 1.0 ? 1.0 : t < 0.5 ? pow(2.0, 20.0 * t - 10.0) / 2.0 : (2.0 - pow(2.0, 10.0 - 20.0 * t)) / 2.0;
}
float fx_hash(vec2 p, float seed) { return fract(sin(dot(p, vec2(127.1, 311.7)) + seed * 74.7) * 43758.5453); }
float fx_noise(vec2 p, float seed) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(fx_hash(i, seed), fx_hash(i + vec2(1.0, 0.0), seed), u.x),
               mix(fx_hash(i + vec2(0.0, 1.0), seed), fx_hash(i + vec2(1.0, 1.0), seed), u.x), u.y);
}
bool fx_fine(float v) { return !isnan(v) && !isinf(v); }
// 1 under `edge`, 0 from it on; `soft` blends inwards, so nothing is under 0
float fx_below(float v, float edge, float soft) { return soft > 0.0 ? 1.0 - smoothstep(edge - soft, edge, v) : 1.0 - step(edge, v); }
float fx_luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
vec2 fx_uv(vec2 s) { return vec2(s.x / width + 0.5, 0.5 - s.y / height); }
float fx_inside(vec2 uv) { return step(0.0, uv.x) * step(uv.x, 1.0) * step(0.0, uv.y) * step(uv.y, 1.0); }
vec4 fx_premultiplied(vec4 c) { return vec4(c.rgb * c.a, c.a); }
vec4 fx_straight(vec4 c) { return c.a > 0.0 ? vec4(c.rgb / c.a, c.a) : vec4(0.0); }
vec4 fx_over(vec4 s, vec4 d) { return s + d * (1.0 - s.a); }
vec4 fx_add(vec4 s, vec4 d) { return min(s + d, vec4(1.0)); }
vec4 fx_multiply(vec4 s, vec4 d) { return vec4(s.rgb * (1.0 - d.a) + d.rgb * (1.0 - s.a) + s.rgb * d.rgb, s.a + d.a * (1.0 - s.a)); }
vec4 fx_screen(vec4 s, vec4 d) { return vec4(s.rgb + d.rgb - s.rgb * d.rgb, s.a + d.a * (1.0 - s.a)); }
"""

_GETTERS = {"from": "getFromColor", "to": "getToColor", "clip": "getColor"}


def _float(value: float) -> str:
    return repr(float(value))


_EDGES = {"transparent": "fx_at", "clamp": "clamp(fx_at, 0.0, 1.0)", "repeat": "fract(fx_at)",
          "mirror": "1.0 - abs(mod(fx_at, 2.0) - 1.0)"}
# the camera of yaw/pitch: this far back, as a fraction of the frame's longer side
_CAMERA = 1.5


def images(effect: Effect) -> list[Path]:
    """The image files `effect` reads, in the order of the samplers image0, image1."""
    used = [part.image for layer in effect.layers for part in (layer.displace, layer.mask) if part and part.image]
    return list(dict.fromkeys(used))


class _Compiler:
    def __init__(self, effect: Effect, names: Mapping[str, str], camera: float):
        self.effect, self.names, self.camera = effect, names, camera
        self.images = images(effect)

    def expr(self, value) -> str:
        return compile_expr(value.source, self.names)

    def layer(self, layer: Layer) -> str:
        # every number the layer uses, as a local: one that is no number drops the layer
        values: list[tuple[str, str]] = []

        def let(glsl_expr: str) -> str:
            name = f"fx_v{len(values)}"
            values.append((name, glsl_expr))
            return name

        def get(name: str, default: float) -> str:
            return let(self.expr(layer.transform[name]) if name in layer.transform else _float(default))

        x, y, rotate, scale = get("x", 0), get("y", 0), get("rotate", 0), get("scale", 1)
        sx, sy = get("scale_x", 1), get("scale_y", 1)
        anchor_x, anchor_y = let(self.expr(layer.anchor[0])), let(self.expr(layer.anchor[1]))
        opacity = let(self.expr(layer.opacity))

        body = [f"vec2 fx_anchor = vec2({anchor_x}, {anchor_y});",
                f"float fx_angle = radians({rotate});",
                f"vec2 fx_size = {scale} * vec2({sx}, {sy});",
                f"vec2 fx_place = vec2({x}, {y}) + fx_anchor;",
                "float fx_cover = 1.0;"]
        if {"yaw", "pitch"} & set(layer.transform):
            yaw, pitch = get("yaw", 0), get("pitch", 0)
            # a pinhole camera at z = -D: where its ray through `s` meets the layer's plane
            body += [f"float fx_a = radians({yaw}), fx_b = radians({pitch}), fx_d = {_float(self.camera)};",
                     "vec3 fx_e1 = vec3(cos(fx_a), 0.0, sin(fx_a));",
                     "vec3 fx_e2 = vec3(sin(fx_b) * sin(fx_a), cos(fx_b), -sin(fx_b) * cos(fx_a));",
                     "vec3 fx_n = cross(fx_e1, fx_e2), fx_eye = vec3(0.0, 0.0, -fx_d), fx_ray = vec3(s, fx_d);",
                     "float fx_facing = dot(fx_ray, fx_n);",
                     "float fx_k = dot(vec3(fx_place, 0.0) - fx_eye, fx_n) / fx_facing;",
                     "vec3 fx_hit = fx_eye + fx_k * fx_ray - vec3(fx_place, 0.0);",
                     "vec2 fx_q = vec2(dot(fx_hit, fx_e1), dot(fx_hit, fx_e2));",
                     "if (!(abs(fx_facing) > 1e-3 && fx_k > 0.0)) fx_cover = 0.0;"]
        else:
            body.append("vec2 fx_q = s - fx_place;")
        body.append("fx_q = mat2(cos(fx_angle), -sin(fx_angle), sin(fx_angle), cos(fx_angle)) * fx_q / fx_size + fx_anchor;")

        if layer.displace is not None:
            amount = let(self.expr(layer.displace.amount))
            if layer.displace.kind == "image":
                offset = f"vec2({self.sample(layer.displace.image)})"
            else:
                cells, seed = let(self.expr(layer.displace.scale)), layer.displace.seed
                body.append(f"vec2 fx_cell = s / height * {cells};")
                offset = f"vec2(fx_noise(fx_cell, {_float(seed)}), fx_noise(fx_cell, {_float(seed + 1)}))"
            body.append(f"fx_q += ({offset} - 0.5) * 2.0 * {amount};")

        body.append("vec2 fx_at = fx_uv(fx_q);")
        if layer.edge == "transparent":
            body.append("fx_cover *= fx_inside(fx_at);")
        if layer.source == "color":
            colour = ", ".join(_float(c) for c in layer.color)
            body.append(f"vec4 fx_c = vec4({colour}, 1.0);")
        else:
            body.append(f"vec4 fx_c = {_GETTERS[layer.source]}({_EDGES[layer.edge]});")

        if "brightness" in layer.adjust:
            body.append(f"fx_c.rgb += {let(self.expr(layer.adjust['brightness']))};")
        if "contrast" in layer.adjust:
            body.append(f"fx_c.rgb = (fx_c.rgb - 0.5) * {let(self.expr(layer.adjust['contrast']))} + 0.5;")
        if "saturation" in layer.adjust:
            body.append(f"fx_c.rgb = mix(vec3(fx_luma(fx_c.rgb)), fx_c.rgb, {let(self.expr(layer.adjust['saturation']))});")
        if layer.adjust:
            body.append("fx_c.rgb = clamp(fx_c.rgb, 0.0, 1.0);")
        if layer.mask is not None:
            body += self.mask(layer, let)

        body += [f"fx_c.a *= fx_cover * clamp({opacity}, 0.0, 1.0);",
                 f"fx_out = fx_{layer.blend}(fx_premultiplied(fx_c), fx_out);"]

        declared = "".join(f"        float {name} = {glsl_expr};\n" for name, glsl_expr in values)
        usable = " && ".join([*(f"fx_fine({name})" for name, _ in values), f"{scale} * {sx} != 0.0", f"{scale} * {sy} != 0.0"])
        lines = "".join(f"            {line}\n" for line in body)
        return (f"    // {self.effect.path.name}:{layer.line}\n    {{\n{declared}"
                f"        if ({usable}) {{\n{lines}        }}\n    }}\n")

    def sample(self, image: Path) -> str:
        """The picture's grey at `s`, stretched over the frame (its top row first, as s is)."""
        return f"texture(image{self.images.index(image)}, s / vec2(width, height) + 0.5).r"

    def mask(self, layer: Layer, let) -> list[str]:
        mask = layer.mask
        arg = {name: let(self.expr(value)) for name, value in mask.args.items()}
        soft = let(self.expr(mask.softness))
        if mask.shape == "circle":
            covered = f"fx_below(length(s - vec2({arg['center_x']}, {arg['center_y']})), {arg['radius']}, {soft})"
        elif mask.shape == "rect":
            covered = (f"fx_below(max(abs(s.x - {arg['x']}) - {arg['width']} / 2.0, "
                       f"abs(s.y - {arg['y']}) - {arg['height']} / 2.0), 0.0, {soft})")
        elif mask.shape == "gradient":
            # 0..1 across the frame along the angle (0: left to right, 90: top to bottom)
            direction = f"vec2(cos(radians({arg['angle']})), sin(radians({arg['angle']})))"
            across = f"dot(s, {direction}) / dot(abs({direction}), vec2(width, height)) + 0.5"
            covered = f"fx_below({across}, {arg['position']}, {soft})"
        else:  # luma and image: the dark parts of the layer itself, or of a picture; `below` included
            value = "fx_luma(fx_c.rgb)" if mask.shape == "luma" else self.sample(mask.image)
            covered = f"({soft} > 0.0 ? fx_below({value}, {arg['below']}, {soft}) : step({value}, {arg['below']}))"
        return [f"float fx_m = {covered};", f"fx_c.a *= {'1.0 - fx_m' if mask.invert else 'fx_m'};"]


def _main(effect: Effect, frames: int) -> str:
    entry = "transition" if effect.kind == "transition" else "effect"
    lines = [f"vec4 {entry}(vec2 uv) {{"]
    if effect.kind == "transition":
        lines += ["    if (progress <= 0.0) return getFromColor(uv);",
                  "    if (progress >= 1.0) return getToColor(uv);"]
    lines.append("    vec2 s = vec2((uv.x - 0.5) * width, (0.5 - uv.y) * height);")
    if effect.motion_blur is None:
        lines.append("    return fx_straight(fx_scene(progress, s));")
    else:
        shutter, samples = effect.motion_blur
        step = shutter / max(frames - 1, 1)
        lines += ["    vec4 fx_sum = vec4(0.0);",
                  f"    for (int k = 0; k < {samples}; k++) {{",
                  f"        float fx_t = clamp(progress + (float(k) / {_float(samples - 1)} - 0.5) * {_float(step)}, 0.0, 1.0);",
                  "        fx_sum += fx_scene(fx_t, s);",
                  "    }",
                  f"    return fx_straight(fx_sum / {_float(samples)});"]
    return "\n".join([*lines, "}"]) + "\n"


def compile(effect: Effect, *, width: int, height: int, fps: float, duration: float,
            params: Mapping[str, float]) -> str:
    """The shader of `effect` on a `width`x`height` canvas, `duration` seconds
    long, with `params` over its defaults."""
    values = {name: float(params.get(name, spec.default)) for name, spec in effect.params.items()}
    header = f"{HEADER}{effect.name} {json.dumps(values, sort_keys=True)}\n"
    if effect.shader is not None:
        constants = "".join(f"const float {name} = {_float(value)};\n" for name, value in values.items())
        return header + constants + effect.shader.read_text(encoding="utf-8")
    # each name is replaced by its value, so none can clash with the shader's own
    names = {name: f"({_float(value)})" if value < 0 else _float(value) for name, value in values.items()}
    names.update(p="p", width="width", height="height", diagonal="diagonal", pi="pi")
    compiler = _Compiler(effect, names, _CAMERA * max(width, height))
    constants = (f"const float width = {_float(width)}, height = {_float(height)};\n"
                 f"const float diagonal = {_float(math.hypot(width, height))}, pi = 3.14159265;")
    if effect.background is None:
        background = "vec4(0.0)"
    else:
        background = f"vec4({', '.join(_float(c) for c in effect.background)}, 1.0)"
    layers = "".join(compiler.layer(layer) for layer in effect.layers)
    scene = f"vec4 fx_scene(float p, vec2 s) {{\n    vec4 fx_out = {background};\n{layers}    return fx_out;\n}}\n"
    return header + constants + _HELPERS + scene + _main(effect, round(duration * fps))


def write(source: str, base: Path) -> Path:
    """`source` in `base`/.effects/, named by its content."""
    folder = Path(base).resolve() / SHADERS_DIR
    path = folder / f"{hashlib.sha256(source.encode()).hexdigest()[:16]}.glsl"
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.{os.getpid()}.part")
        part.write_text(source, encoding="utf-8")
        part.replace(path)
    return path
