"""Effects of this project's own: a YAML definition compiled to a GLSL shader.

check(), service() and from_properties() are where this package meets the
project file and MLT."""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any, Optional

from .. import gltransitions, glfilters, probe
from ..i18n import msg
from ..models import MeltService
from ..timecode import resolve_fps
from . import definition, glsl

PREFIX = "fx/"


def _known(base: Path) -> list[str]:
    own = (path.stem for path in (Path(base) / definition.PROJECT_DIR).glob("*.yaml"))
    return sorted({*definition.bundled(), *own})


def _values(effect, params: Any, ctx: str, errors: list[str]) -> Optional[dict[str, float]]:
    if params is None:
        return {}
    if not isinstance(params, dict):
        errors.append(msg("validation.fx_params_invalid", ctx=ctx, value=params))
        return None
    before = len(errors)
    for name, value in params.items():
        spec = effect.params.get(name)
        if spec is None:
            close = difflib.get_close_matches(str(name), effect.params, n=3)
            errors.append(msg("validation.fx_param_unknown", ctx=ctx, name=effect.name, param=name,
                              valid=", ".join(effect.params) or "-", close=", ".join(close) or "-"))
            continue
        low = -math.inf if spec.min is None else spec.min
        high = math.inf if spec.max is None else spec.max
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            errors.append(msg("validation.fx_param_invalid", ctx=ctx, param=name, value=value, low=low, high=high))
    return None if len(errors) > before else dict(params)


def default_duration(name: str, base: Path) -> float:
    """The definition's own `duration`; 1.0 when it can't be read (check() then says why)."""
    path = definition.find(name, base)
    effect = None if path is None else definition.load(path, [])
    return 1.0 if effect is None else effect.duration


def check(name: Any, params: Any, *, kind: str, base: Path, ctx: str, errors: list[str]):
    """(the definition, the parameters written) of effect `name`, ready to
    render as `kind`; None with what's wrong added to `errors`."""
    path = definition.find(name, base)
    if path is None:
        known = _known(base)
        close = difflib.get_close_matches(str(name), known, n=3)
        errors.append(msg("validation.fx_unknown", ctx=ctx, name=name, close=", ".join(close) or "-",
                          known=", ".join(known) or "-"))
        return None
    effect = definition.load(path, errors)
    if effect is None:
        return None
    if effect.kind != kind:
        errors.append(msg("validation.fx_wrong_kind", ctx=ctx, name=name, found=effect.kind, wanted=kind))
        return None
    values = _values(effect, params, ctx, errors)
    if values is None:
        return None
    if not _plugin(kind).installed():
        errors.append(msg("validation.fx_not_installed", ctx=ctx))
        return None
    return effect, values


def _plugin(kind: str):
    return gltransitions if kind == "transition" else glfilters


def service(name: Any, params: Any, *, kind: str, base: Path, width: int, height: int, fps: float, duration: float,
            ctx: str, errors: list[str]) -> Optional[MeltService]:
    """The frei0r transition (or, kind "filter", filter) that draws effect
    `name`, its shader written next to `base`; None with what's wrong added."""
    found = check(name, params, kind=kind, base=base, ctx=ctx, errors=errors)
    if found is None:
        return None
    effect, values = found
    textures = []
    for k, image in enumerate(glsl.images(effect)):
        texture = _texture(image, base, width, height)
        if texture is None:
            errors.append(msg("validation.fx_image_unreadable", ctx=ctx, name=name, file=image.name))
            return None
        textures.append((f"image{k}", gltransitions.literal(str(texture))))
    source = glsl.compile(effect, width=width, height=height, fps=resolve_fps(fps).fps, duration=duration, params=values)
    shader = glsl.write(source, base)
    return MeltService(_plugin(kind).SERVICE, (("shader", gltransitions.literal(str(shader))), ("progress", "0=0;-1=1"),
                                               ("uniforms", ""), *textures))


def _texture(image: Path, base: Path, width: int, height: int) -> Optional[Path]:
    """`image` as the plugins read it, a grey PGM of the canvas's size in
    `base`/.effects/, named by the file's content; None if ffmpeg can't read it."""
    digest = hashlib.sha256(f"{width}x{height}\n".encode() + image.read_bytes()).hexdigest()[:16]
    folder = Path(base).resolve() / glsl.SHADERS_DIR
    path = folder / f"{digest}.pgm"
    if path.is_file():
        return path
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{digest}.{os.getpid()}.part.pgm"
    try:
        result = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(image), "-frames:v", "1",
             "-vf", f"scale={width}:{height},format=gray", str(part)],
            env=probe.melt_env(), capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode or not part.is_file():
        part.unlink(missing_ok=True)
        return None
    part.replace(path)
    return path


def from_properties(props: dict[str, str]) -> Optional[tuple[str, dict]]:
    """(the effect's name, the parameters that differ from its defaults) for
    the properties of a filter or transition service() made (reverse.py), read
    from the shader's header; None for any other."""
    shader = Path(gltransitions.unliteral(props.get("shader", "")))
    if shader.parent.name != glsl.SHADERS_DIR or not shader.is_file():
        return None
    first = shader.read_text(encoding="utf-8").partition("\n")[0]
    if not first.startswith(glsl.HEADER):
        return None
    name, _, text = first[len(glsl.HEADER):].partition(" ")
    path = definition.find(name, shader.parent.parent)
    effect = None if path is None else definition.load(path, [])
    try:
        values = json.loads(text)
    except ValueError:
        return None
    if effect is None or not isinstance(values, dict):
        return None
    return name, {k: v for k, v in values.items() if k in effect.params and v != effect.params[k].default}
