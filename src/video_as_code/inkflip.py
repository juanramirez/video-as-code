"""`transition: ink_flip`: the outgoing clip turns into ink on paper as it
moves away in 3D, and the incoming one is inked back in - five movements
(`variant:`), one of them named or drawn.

The whole look is one GLSL shader of this project's own
(gltransitions_data/own/ink_flip.glsl), run by the frei0r.gltransition
plugin `transition: gl` uses (gltransitions.py): an ordinary MLT
transition, in the same melt pass as everything else.

The draw is made from `seed` and the two clips of the transition, so the
same project always renders the same video and a clip added elsewhere
reshuffles nothing. `seed: time` takes the clock instead, once per process:
everything one command makes agrees with itself, and `watch` doesn't
reshuffle on every save.
"""
from __future__ import annotations

import functools
import hashlib
import re
import time
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from . import gltransitions
from .i18n import msg
from .models import MeltService

NAME = "ink_flip"
VARIANTS = ("door", "turn", "pass", "dive", "approach")
DIRECTIONS = ("right", "left")
DEFAULT_DURATION = 2.0
DEFAULT_BACKGROUND = "#EEEEEE"
KEYS = ("variant", "seed", "direction", "ink", "perspective", "background")
SHADER = gltransitions.DATA_DIR / "own" / "ink_flip.glsl"

_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


@functools.lru_cache(maxsize=None)
def run_seed() -> int:
    """`seed: time`'s seed: the clock, read once per process."""
    return time.time_ns() % 2**31


_time_seed_taken = False


def time_seed_used() -> Optional[int]:
    """run_seed(), if a transition of this process was drawn with it - what
    `build` and `render` say, to write as `seed:` and get it again."""
    return run_seed() if _time_seed_taken else None


def draw(choices: Sequence[str], seed: int, pair: tuple[str, str]) -> str:
    """One of `choices` for this seed and these two clips - the same in
    every process (unlike hash())."""
    digest = hashlib.sha256(f"{seed}\0{pair[0]}\0{pair[1]}".encode()).digest()
    return choices[int.from_bytes(digest[:8], "big") % len(choices)]


def _variant(raw: Any) -> Optional[Sequence[str]]:
    """The variants `variant:` allows, or None if it's wrong."""
    if raw == "random":
        return VARIANTS
    names = [raw] if isinstance(raw, str) else raw
    if isinstance(names, list) and names and all(name in VARIANTS for name in names):
        return names
    return None


def parse(raw: Mapping, pair: tuple[str, str], ctx: str, errors: list[str]) -> Optional[MeltService]:
    """The `frei0r.gltransition` for the `ink_flip` keys in `raw`, between
    the two clips `pair` names."""
    before = len(errors)

    def wrong(key: str, value: Any, expected: str) -> None:
        errors.append(msg("validation.ink_flip_invalid", ctx=ctx, field=key, value=value, expected=expected))

    variant = raw.get("variant", "random")
    choices = _variant(variant)
    if choices is None:
        wrong("variant", variant, " | ".join((*VARIANTS, "random")) + " | [...]")
    seed = raw.get("seed", 0)
    if seed != "time" and (isinstance(seed, bool) or not isinstance(seed, int)):
        wrong("seed", seed, "int | time")
    direction = raw.get("direction", "right")
    if direction not in DIRECTIONS:
        wrong("direction", direction, " | ".join(DIRECTIONS))
    ink = raw.get("ink", 1.0)
    perspective = raw.get("perspective", 0.5)
    for key, value in (("ink", ink), ("perspective", perspective)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            wrong(key, value, "0..1")
    background = raw.get("background", DEFAULT_BACKGROUND)
    if not isinstance(background, str) or not _COLOR.fullmatch(background):
        wrong("background", background, "#RRGGBB")
    if not gltransitions.installed():
        errors.append(msg("validation.gl_not_installed", ctx=ctx, what=NAME))
    if len(errors) > before:
        return None

    if seed == "time":
        global _time_seed_taken
        _time_seed_taken = True
        seed = run_seed()
    name = draw(choices, seed, pair)
    rgb = ",".join(format(int(background[i : i + 2], 16) / 255, ".10g") for i in (1, 3, 5))
    uniforms = (
        f"variant:{VARIANTS.index(name)} direction:{1 if direction == 'right' else -1} "
        f"ink:{ink:.10g} perspective:{perspective:.10g} background:{rgb}"
    )
    return MeltService(gltransitions.SERVICE, (("shader", gltransitions.literal(str(SHADER))), ("progress", "0=0;-1=1"), ("uniforms", uniforms)))


def from_properties(props: dict[str, str]) -> Optional[dict]:
    """The keys, for the properties of a frei0r.gltransition running this
    shader (reverse.py): `variant` (the drawn one) and what differs from
    the defaults. None for any other shader."""
    shader = Path(gltransitions.unliteral(props.get("shader", "")))
    if (shader.name, shader.parent.name, shader.parent.parent.name) != (SHADER.name, "own", gltransitions.DATA_DIR.name):
        return None
    values = dict(item.split(":", 1) for item in props.get("uniforms", "").split() if ":" in item)
    try:
        keys: dict[str, Any] = {"variant": VARIANTS[int(values["variant"])]}
        if values["direction"] == "-1":
            keys["direction"] = "left"
        for key, default in (("ink", 1.0), ("perspective", 0.5)):
            if float(values[key]) != default:
                keys[key] = float(values[key])
        color = "#" + "".join(f"{round(float(v) * 255):02X}" for v in values["background"].split(","))
    except (KeyError, ValueError, IndexError):
        return None
    if color != DEFAULT_BACKGROUND:
        keys["background"] = color
    return keys
