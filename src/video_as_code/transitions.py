"""The transitions that are something between two clips of two tracks (`wipe`,
`affine`, `gl`, `ink_flip`, `melt/<service>`): their keys checked and their
spec made in one place for `scenes:`, `parts:` and `transitions:`.

`dissolve`, `iris`, `flip` and the bursts are fades or filters on a clip, and
each level places them itself."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional

from . import fx, gltransitions, inkflip, lumas, meltpass
from .i18n import msg
from .models import AFFINE_STYLES, AffineTransitionSpec, MeltTransitionSpec, WipeTransitionSpec

DEFAULT_DURATION = 1.0
DEFAULT_LUMA = "linear_x"
DEFAULT_AFFINE_STYLE = "zoom"


@dataclass(frozen=True)
class Keys:
    """The names one level of the project file gives the keys, and its own
    messages."""
    softness: str
    reverse: str
    properties: str
    luma_error: str
    style_error: str


SCENE = Keys("luma_softness", "luma_reverse", "transition_properties",
             "validation.scene_luma_invalid", "validation.scene_style_invalid")
LOW_LEVEL = Keys("softness", "reverse", "properties",
                 "validation.transition_luma_invalid", "validation.transition_style_invalid")


@dataclass(frozen=True)
class Canvas:
    width: int
    height: int
    fps: float
    base: Path  # the folder of the file that names the transition


# (track_a, track_b, start, end, (the clip leaving, the clip coming in)) -> a *TransitionSpec
Maker = Callable[[str, str, float, float, "tuple[str, str]"], object]


def is_two_source(kind: object) -> bool:
    return isinstance(kind, str) and (kind in ("wipe", "affine", "gl", inkflip.NAME) or kind.startswith((meltpass.PREFIX, fx.PREFIX)))


def default_duration(kind: object, raw: Mapping, canvas: Canvas) -> float:
    if isinstance(kind, str) and kind.startswith(fx.PREFIX):
        return fx.default_duration(kind[len(fx.PREFIX):], canvas.base)
    return inkflip.DEFAULT_DURATION if kind == inkflip.NAME else DEFAULT_DURATION


def _melt(service) -> Maker:
    return lambda a, b, start, end, pair: MeltTransitionSpec(a, b, start, end, service)


def prepare(kind: str, raw: Mapping, ctx: str, errors: list[str], keys: Keys, canvas: Canvas) -> Optional[Maker]:
    """What makes `kind`'s spec for each overlap, with the keys `raw` has -
    or None, the errors added."""
    before = len(errors)
    if kind == "wipe":
        luma = raw.get("luma", DEFAULT_LUMA)
        problem = lumas.luma_problem(ctx, luma, keys.luma_error)
        if problem:
            errors.append(problem)
            return None
        softness = lumas.wipe_softness(raw.get(keys.softness, 0), ctx, keys.softness, errors)
        reverse = raw.get(keys.reverse, False)
        if not isinstance(reverse, bool):
            errors.append(msg("validation.wipe_reverse_invalid", ctx=ctx, field=keys.reverse, value=reverse))
        if len(errors) > before:
            return None
        return lambda a, b, start, end, pair: WipeTransitionSpec(a, b, start, end, luma, softness, reverse)
    if kind == "affine":
        style = raw.get("style", DEFAULT_AFFINE_STYLE)
        if style not in AFFINE_STYLES:
            errors.append(msg(keys.style_error, ctx=ctx, style=style, valid=list(AFFINE_STYLES)))
            return None
        return lambda a, b, start, end, pair: AffineTransitionSpec(a, b, start, end, style)
    if kind == "gl":
        service = gltransitions.parse(raw.get("gl"), raw.get("gl_params"), ctx, errors)
        return None if service is None else _melt(service)
    if kind == inkflip.NAME:
        # checked once here; the service is made per overlap (the variant is drawn from the two clips)
        if inkflip.parse(raw, ("", ""), ctx, errors) is None:
            return None
        return lambda a, b, start, end, pair: MeltTransitionSpec(a, b, start, end, inkflip.parse(raw, pair, ctx, []))
    if kind.startswith(fx.PREFIX):
        return _fx(kind[len(fx.PREFIX):], raw.get("fx_params"), ctx, errors, canvas)
    service = meltpass.parse_service("transition", kind[len(meltpass.PREFIX):], raw.get(keys.properties), ctx, errors)
    return None if service is None else _melt(service)


def _fx(name: str, params: object, ctx: str, errors: list[str], canvas: Canvas) -> Optional[Maker]:
    if fx.check(name, params, kind="transition", base=canvas.base, ctx=ctx, errors=errors) is None:
        return None

    def make(a, b, start, end, pair):
        # (the shader is made per overlap: its motion blur depends on how long it lasts)
        service = fx.service(name, params, kind="transition", base=canvas.base, width=canvas.width, height=canvas.height,
                             fps=canvas.fps, duration=end - start, ctx=ctx, errors=errors)
        return None if service is None else MeltTransitionSpec(a, b, start, end, service)

    return make
