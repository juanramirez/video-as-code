"""An effect's YAML read into graph.Effect, every mistake named as
`file.yaml:line: ...`; and where a name's file is."""
from __future__ import annotations

import math
import re
from pathlib import Path
from types import MappingProxyType
from typing import Any, Optional

import yaml

from ..i18n import msg
from .expr import FUNCTIONS, ExprError, compile_expr
from .graph import Displace, Effect, Layer, Mask, Param, Value

DATA_DIR = Path(__file__).parent.parent / "fx_data"
PROJECT_DIR = "effects"
NAMES = ("p", "width", "height", "diagonal", "pi")

_EFFECT_NAME = re.compile(r"[a-z0-9_-]+")
_PARAM_NAME = re.compile(r"[a-z][a-z0-9_]*")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
# what a parameter may not be called: the expressions' own names, and GLSL's
_RESERVED = frozenset(NAMES) | frozenset(FUNCTIONS) | frozenset(
    "ease mod uv from to time progress ratio resolution transition effect in out inout const uniform float int uint bool "
    "void vec2 vec3 vec4 mat2 mat3 mat4 if else for while do break continue return discard struct true false "
    "precision highp mediump lowp sampler2d layout switch case default flat smooth invariant".split())

_TOP = ("effect", "kind", "description", "duration", "params", "background", "motion_blur", "layers", "shader")
_LAYER = ("source", "transform", "edge", "displace", "color", "mask", "opacity", "blend")
_TRANSFORM = ("x", "y", "scale", "scale_x", "scale_y", "rotate", "yaw", "pitch", "anchor")
_ADJUST = ("brightness", "contrast", "saturation")
# shape -> (required, optional with their defaults)
_MASKS = {
    "circle": (("radius",), {"center": (0.0, 0.0)}),
    "rect": (("width", "height"), {"x": 0.0, "y": 0.0}),
    "gradient": (("position",), {"angle": 0.0}),
    "luma": (("below",), {}),
    "image": (("file", "below"), {}),
}
EDGES = ("transparent", "clamp", "mirror", "repeat")
BLENDS = ("over", "add", "multiply", "screen")
KINDS = ("transition", "filter")
DEFAULT_SAMPLES = 32


def bundled() -> tuple[str, ...]:
    return tuple(sorted(path.stem for path in DATA_DIR.glob("*.yaml")))


def find(name: Any, base: Path) -> Optional[Path]:
    """The file of effect `name`: the project's `effects/` first, then ours."""
    if not isinstance(name, str) or not _EFFECT_NAME.fullmatch(name):
        return None
    for path in (Path(base) / PROJECT_DIR / f"{name}.yaml", DATA_DIR / f"{name}.yaml"):
        if path.is_file():
            return path
    return None


class _Reader:
    """Reads yaml.compose's nodes, keeping their lines for the messages."""

    def __init__(self, path: Path, errors: list[str]):
        self.path, self.errors = path, errors
        self._loader = yaml.SafeLoader("")

    def at(self, node) -> str:
        return f"{self.path.name}:{node.start_mark.line + 1 if node is not None else 1}"

    def value(self, node) -> Any:
        return self._loader.construct_object(node, deep=True)

    def wrong(self, node, key: str, expected: str) -> None:
        self.errors.append(msg("validation.fx_invalid", at=self.at(node), field=key, value=self.value(node), expected=expected))

    def missing(self, node, key: str) -> None:
        self.errors.append(msg("validation.fx_missing", at=self.at(node), field=key))

    def mapping(self, node, key: str, valid: tuple[str, ...] | None) -> Optional[dict]:
        """key -> (its key's node, its value's node), the unknown and repeated ones reported."""
        if not isinstance(node, yaml.MappingNode):
            self.wrong(node, key, "a map")
            return None
        found: dict = {}
        for key_node, value_node in node.value:
            name = str(self.value(key_node))
            if name in found or (valid is not None and name not in valid):
                self.errors.append(msg("validation.fx_unknown_key", at=self.at(key_node), field=name,
                                       valid=", ".join(valid or ()) or "-"))
                continue
            found[name] = (key_node, value_node)
        return found

    def number(self, node, key: str, low: float = -math.inf, high: float = math.inf, expected: str = "a number") -> Optional[float]:
        value = self.value(node)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            self.wrong(node, key, expected)
            return None
        return float(value)

    def choice(self, node, key: str, choices: tuple[str, ...]) -> Optional[str]:
        value = self.value(node)
        if value not in choices:
            self.wrong(node, key, " | ".join(choices))
            return None
        return value

    def colour(self, node, key: str) -> Optional[tuple[float, float, float]]:
        value = self.value(node)
        if not isinstance(value, str) or not _COLOUR.fullmatch(value):
            self.wrong(node, key, '"#rrggbb"')
            return None
        return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def expr(self, node, key: str, names: tuple[str, ...]) -> Value:
        line = node.start_mark.line + 1
        value = self.value(node)
        try:
            compile_expr(value, names)
        except ExprError as exc:
            self.errors.append(msg("validation.fx_expression", at=self.at(node), field=key, problem=str(exc)))
            return Value(0.0, line)
        return Value(value if isinstance(value, str) else float(value), line)

    def file(self, node, key: str) -> Optional[Path]:
        value = self.value(node)
        path = self.path.parent / value if isinstance(value, str) else None
        if path is None or not path.is_file():
            self.errors.append(msg("validation.fx_file_missing", at=self.at(node), field=key, value=value))
            return None
        return path


def _params(r: _Reader, node) -> dict[str, Param]:
    params: dict[str, Param] = {}
    for name, (key_node, value_node) in (r.mapping(node, "params", None) or {}).items():
        if not _PARAM_NAME.fullmatch(name) or name in _RESERVED:
            r.errors.append(msg("validation.fx_param_name", at=r.at(key_node), field=name))
            continue
        spec = r.mapping(value_node, name, ("default", "min", "max"))
        if spec is None:
            continue
        limits = {k: r.number(v, k) for k, (_, v) in spec.items() if k != "default"}
        if "default" not in spec:
            r.missing(value_node, f"{name}.default")
            continue
        low, high = limits.get("min"), limits.get("max")
        default = r.number(spec["default"][1], name, -math.inf if low is None else low, math.inf if high is None else high,
                           f"a number from {low} to {high}")
        params[name] = Param(0.0 if default is None else default, low, high)
    return params


def _displace(r: _Reader, node, names) -> Optional[Displace]:
    keys = r.mapping(node, "displace", ("map", "amount"))
    if keys is None:
        return None
    for required in ("map", "amount"):
        if required not in keys:
            r.missing(node, f"displace.{required}")
            return None
    amount = r.expr(keys["amount"][1], "amount", names)
    maps = r.mapping(keys["map"][1], "map", ("noise", "image"))
    if maps is None or len(maps) != 1:
        if maps is not None:
            r.wrong(keys["map"][1], "map", "noise or image")
        return None
    (kind, (_, value_node)), = maps.items()
    if kind == "image":
        return Displace("image", amount, image=r.file(value_node, "image"))
    noise = r.mapping(value_node, "noise", ("scale", "seed"))
    if noise is None:
        return None
    scale = r.expr(noise["scale"][1], "scale", names) if "scale" in noise else Value(4.0, value_node.start_mark.line + 1)
    seed = r.number(noise["seed"][1], "seed", 0, 1_000_000, "a whole number from 0") if "seed" in noise else 0
    return Displace("noise", amount, scale=scale, seed=int(seed or 0))


def _mask(r: _Reader, node, names) -> Optional[Mask]:
    shapes = r.mapping(node, "mask", tuple(_MASKS))
    if shapes is None or len(shapes) != 1:
        if shapes is not None:
            r.wrong(node, "mask", "one of " + " | ".join(_MASKS))
        return None
    (shape, (_, body)), = shapes.items()
    required, optional = _MASKS[shape]
    keys = r.mapping(body, shape, (*required, *optional, "softness", "invert"))
    if keys is None:
        return None
    line = body.start_mark.line + 1
    args: dict[str, Value] = {}
    image = None
    for name in required:
        if name not in keys:
            r.missing(body, f"{shape}.{name}")
        elif name == "file":
            image = r.file(keys[name][1], "file")
        else:
            args[name] = r.expr(keys[name][1], name, names)
    for name, default in optional.items():
        if name == "center":
            pair = _pair(r, keys[name][1], name, names) if name in keys else (Value(0.0, line), Value(0.0, line))
            args["center_x"], args["center_y"] = pair
        else:
            args[name] = r.expr(keys[name][1], name, names) if name in keys else Value(default, line)
    softness = r.expr(keys["softness"][1], "softness", names) if "softness" in keys else Value(0.0, line)
    invert = r.value(keys["invert"][1]) if "invert" in keys else False
    if not isinstance(invert, bool):
        r.wrong(keys["invert"][1], "invert", "true | false")
    return Mask(shape, MappingProxyType(args), softness, bool(invert), image)


def _pair(r: _Reader, node, key: str, names) -> tuple[Value, Value]:
    if not isinstance(node, yaml.SequenceNode) or len(node.value) != 2:
        r.wrong(node, key, "[x, y]")
        zero = Value(0.0, node.start_mark.line + 1)
        return zero, zero
    return r.expr(node.value[0], key, names), r.expr(node.value[1], key, names)


def _layer(r: _Reader, node, kind: str, names) -> Optional[Layer]:
    keys = r.mapping(node, "layers", _LAYER)
    if keys is None:
        return None
    line = node.start_mark.line + 1
    zero, one = Value(0.0, line), Value(1.0, line)
    if "source" not in keys:
        r.missing(node, "source")
        return None
    source_node = keys["source"][1]
    source, colour = r.value(source_node), None
    sources = ("from", "to") if kind == "transition" else ("clip",)
    if isinstance(source, str) and source.startswith("#"):
        source, colour = "color", r.colour(source_node, "source")
    elif source not in sources:
        r.wrong(source_node, "source", " | ".join((*sources, '"#rrggbb"')))

    transform, anchor = {}, (zero, zero)
    if "transform" in keys:
        for name, (_, value_node) in (r.mapping(keys["transform"][1], "transform", _TRANSFORM) or {}).items():
            if name == "anchor":
                anchor = _pair(r, value_node, name, names)
            else:
                transform[name] = r.expr(value_node, name, names)
    adjust = {}
    if "color" in keys:
        for name, (_, value_node) in (r.mapping(keys["color"][1], "color", _ADJUST) or {}).items():
            adjust[name] = r.expr(value_node, name, names)
    displace = _displace(r, keys["displace"][1], names) if "displace" in keys else None
    mask = _mask(r, keys["mask"][1], names) if "mask" in keys else None
    edge = r.choice(keys["edge"][1], "edge", EDGES) if "edge" in keys else ("clamp" if "displace" in keys else "transparent")
    blend = r.choice(keys["blend"][1], "blend", BLENDS) if "blend" in keys else "over"
    opacity = r.expr(keys["opacity"][1], "opacity", names) if "opacity" in keys else one
    return Layer(source, colour, MappingProxyType(transform), anchor, edge or "transparent", displace,
                 MappingProxyType(adjust), mask, opacity, blend or "over", line)


def load(path: Path, errors: list[str]) -> Optional[Effect]:
    """The effect in `path`, or None with what's wrong added to `errors`."""
    path = Path(path)
    before = len(errors)
    r = _Reader(path, errors)
    try:
        root = yaml.compose(path.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)
        if root is not None:
            r.value(root)  # what only fails when built: an unknown tag...
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        errors.append(msg("validation.fx_yaml", file=path.name, problem=" ".join(str(exc).split())))
        return None
    if not isinstance(root, yaml.MappingNode):
        errors.append(msg("validation.fx_yaml", file=path.name, problem="a map is expected"))
        return None
    keys = r.mapping(root, "effect", _TOP)
    if path.parent != DATA_DIR and path.stem in bundled():
        errors.append(msg("validation.fx_name_taken", file=path.name, name=path.stem))
        return None
    for required in ("effect", "kind"):
        if required not in keys:
            r.missing(root, required)
    if len(errors) > before and ("effect" not in keys or "kind" not in keys):
        return None
    if r.value(keys["effect"][1]) != path.stem or not _EFFECT_NAME.fullmatch(path.stem):
        r.wrong(keys["effect"][1], "effect", f"the file's name, {path.stem!r}, of a-z 0-9 _ -")
    kind = r.choice(keys["kind"][1], "kind", KINDS)
    if kind is None:
        return None
    description = r.value(keys["description"][1]) if "description" in keys else ""
    if not isinstance(description, str):
        r.wrong(keys["description"][1], "description", "text")
    duration = 1.0
    if "duration" in keys:
        duration = r.number(keys["duration"][1], "duration", 1e-3, 3600, "seconds, above 0") or 1.0
    params = _params(r, keys["params"][1]) if "params" in keys else {}
    names = (*NAMES, *params)

    background = (0.0, 0.0, 0.0) if kind == "transition" else None
    motion_blur = None
    layers: list[Layer] = []
    shader = None
    if ("layers" in keys) == ("shader" in keys):
        node = keys["shader"][0] if "shader" in keys else root
        errors.append(msg("validation.fx_layers_or_shader", at=r.at(node)))
    elif "shader" in keys:
        shader = r.file(keys["shader"][1], "shader")
        for unused in ("background", "motion_blur"):
            if unused in keys:
                errors.append(msg("validation.fx_unknown_key", at=r.at(keys[unused][0]), field=unused, valid="-"))
    else:
        node = keys["layers"][1]
        if not isinstance(node, yaml.SequenceNode) or not node.value:
            r.wrong(node, "layers", "a list of layers")
        else:
            layers = [layer for layer in (_layer(r, item, kind, names) for item in node.value) if layer]
        if "background" in keys:
            background = r.colour(keys["background"][1], "background") or background
        if "motion_blur" in keys:
            blur = r.mapping(keys["motion_blur"][1], "motion_blur", ("shutter", "samples"))
            if blur is not None and "shutter" not in blur:
                r.missing(keys["motion_blur"][1], "motion_blur.shutter")
            elif blur is not None:
                shutter = r.number(blur["shutter"][1], "shutter", 0, 1, "0..1")
                samples = r.number(blur["samples"][1], "samples", 2, 64, "2..64") if "samples" in blur else DEFAULT_SAMPLES
                if shutter is not None and samples is not None:
                    motion_blur = (shutter, int(samples))
    seen: list[Path] = []
    for layer in layers:
        for part in (layer.displace, layer.mask):
            if part is not None and part.image is not None and part.image not in seen:
                seen.append(part.image)
                if len(seen) == 3:
                    errors.append(msg("validation.fx_images", at=f"{path.name}:{layer.line}", file=part.image.name))
    if len(errors) > before:
        return None
    return Effect(path.stem, kind, description, duration, MappingProxyType(params), background, motion_blur,
                  tuple(layers), shader, path)
