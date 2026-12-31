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


class _Compiler:
    def __init__(self, effect: Effect, names: Mapping[str, str]):
        self.effect, self.names = effect, names

    def expr(self, value) -> str:
        return compile_expr(value.source, self.names)

    def layer(self, layer: Layer) -> str:
        if layer.displace or layer.mask or layer.adjust or {"yaw", "pitch"} & set(layer.transform) or (
                layer.edge != "transparent"):
            raise NotImplementedError(f"{self.effect.path.name}:{layer.line}")

        def get(name: str, default: float) -> str:
            return self.expr(layer.transform[name]) if name in layer.transform else _float(default)

        scale = get("scale", 1)
        if layer.source == "color":
            colour = ", ".join(_float(c) for c in layer.color)
            sample = f"vec4({colour}, 1.0) * fx_inside(fx_at)"
        else:
            sample = f"fx_premultiplied({_GETTERS[layer.source]}(fx_at)) * fx_inside(fx_at)"
        return f"""    // {self.effect.path.name}:{layer.line}
    {{
        float fx_x = {get("x", 0)}, fx_y = {get("y", 0)}, fx_angle = radians({get("rotate", 0)});
        float fx_sx = {scale} * {get("scale_x", 1)}, fx_sy = {scale} * {get("scale_y", 1)};
        float fx_opacity = {self.expr(layer.opacity)};
        if (fx_fine(fx_x) && fx_fine(fx_y) && fx_fine(fx_angle) && fx_fine(fx_sx) && fx_fine(fx_sy) && fx_fine(fx_opacity)
                && fx_sx != 0.0 && fx_sy != 0.0) {{
            vec2 fx_anchor = vec2({self.expr(layer.anchor[0])}, {self.expr(layer.anchor[1])});
            vec2 fx_q = s - vec2(fx_x, fx_y) - fx_anchor;
            fx_q = mat2(cos(fx_angle), -sin(fx_angle), sin(fx_angle), cos(fx_angle)) * fx_q / vec2(fx_sx, fx_sy) + fx_anchor;
            vec2 fx_at = fx_uv(fx_q);
            vec4 fx_c = {sample};
            fx_out = fx_{layer.blend}(fx_c * clamp(fx_opacity, 0.0, 1.0), fx_out);
        }}
    }}
"""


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
    compiler = _Compiler(effect, names)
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
