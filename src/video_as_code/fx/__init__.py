"""Effects of this project's own: a YAML definition compiled to a GLSL shader.

service() is the one place this package meets MLT."""
from __future__ import annotations

import difflib
import math
from pathlib import Path
from typing import Any, Optional

from .. import gltransitions, glfilters
from ..i18n import msg
from ..models import MeltService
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


def service(name: Any, params: Any, *, kind: str, base: Path, width: int, height: int, fps: float, duration: float,
            ctx: str, errors: list[str]) -> Optional[MeltService]:
    """The frei0r transition (or, kind "filter", filter) that draws effect
    `name`, its shader written next to `base`; None with what's wrong added."""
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
    plugin = gltransitions if kind == "transition" else glfilters
    if not plugin.installed():
        errors.append(msg("validation.fx_not_installed", ctx=ctx))
        return None
    try:
        source = glsl.compile(effect, width=width, height=height, fps=fps, duration=duration, params=values)
    except NotImplementedError:
        errors.append(msg("validation.fx_no_images", ctx=ctx, name=name))
        return None
    shader = glsl.write(source, base)
    return MeltService(plugin.SERVICE, (("shader", gltransitions.literal(str(shader))), ("progress", "0=0;-1=1"),
                                        ("uniforms", "")))
