"""`render --threads`: melt processing several frames at once
(`real_time=-N`, negative so none is dropped). With a filter or transition
of its own to run, a render takes up to half as long: melt alone does it on
one thread, and any frei0r plugin slows that to a crawl.

Not every filter gives the same picture that way (deinterlacers and others
that look at the frame before come out different, a few fail), so `auto`
takes several only when everything in the render is in SAFE."""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from typing import Optional

from . import glfilters, gltransitions

# past 4, a render is no faster (measured 2026-12-31 on 8 cores) and the
# memory is only spent
AUTO_MAX = 4

# the filters and transitions video-as-code writes itself that gave the same
# frames with 4 threads as with 1 in every one of 40 or more renders
# (2027-01-01; gl:'s bounce differed slightly once in 115). Left out, as they
# didn't: dust and lines (film_dust, film_scratches), oldfilm, grain
# (film_grain), deshake (stabilize), freeze (freeze_at), frei0r.delaygrab,
# frei0r.3dflippo (flip) and frei0r.glitch0r - and anything not listed here
SAFE = frozenset({
    glfilters.SERVICE, gltransitions.SERVICE,
    "affine", "avfilter.lut3d", "audiolevel", "brightness", "crop", "dynamictext",
    "frei0r.alphaspot", "frei0r.bluescreen0r", "frei0r.cairogradient",
    "lift_gamma_gain", "luma", "mix", "panner", "pillar_echo", "qtblend", "timeremap", "volume",
})


def _cores() -> int:
    """The cores this process may use: fewer than the machine's in a container."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def parse(value: str) -> Optional[int]:
    """A whole number from 1, or None for `auto`; ValueError otherwise."""
    if value == "auto":
        return None
    count = int(value)
    if count < 1:
        raise ValueError(value)
    return count


def _written_as_melt(project) -> Optional[str]:
    """The first filter or transition of `project` (and of its parts') the
    user wrote by its melt name: none of those is taken as checked, even
    under a service of SAFE's - its properties are the user's."""
    for track in project.tracks:
        for placement in track.placements:
            for f in placement.melt_filters:  # (gl:, fx: and ink_flip are these too)
                if f.service != glfilters.SERVICE:
                    return f"melt: {f.service}"
    for t in project.melt_transitions:
        if t.melt.service != gltransitions.SERVICE:
            return f"melt/{t.melt.service}"
    for clip in project.bin_clips:
        if clip.sequence is not None:
            found = _written_as_melt(clip.sequence)
            if found:
                return found
    return None


def auto(root: ET.Element, project) -> tuple[int, Optional[str]]:
    """The threads `auto` means for the MLT document `root`, built from
    `project`: the cores available, up to AUTO_MAX - or 1, with the name of
    what keeps it at one."""
    count = min(_cores(), AUTO_MAX)
    if count < 2:
        return count, None
    found = _written_as_melt(project)
    if found is None:
        for element in root.iter():
            if element.tag not in ("filter", "transition", "link"):
                continue
            service = element.get("mlt_service") or element.findtext("property[@name='mlt_service']")
            if service is not None and service not in SAFE:
                found = service
                break
    return (1, found) if found else (count, None)


def melt_args(count: int) -> list[str]:
    """What the melt command needs for `count` threads: nothing for one."""
    return [f"real_time=-{count}"] if count > 1 else []
