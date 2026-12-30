"""Titles whose letters move into place one after another (`animation:` on a `type: title` bin
entry): `rise`, up from below, standing up; `slide`, in from the right. Drawn with Pillow into a
video with alpha.

Each letter is its own layer at its final place: what drawing one more letter of the line adds to it, so
kerning and joined scripts stay as the font sets them. A frame moves, squashes and fades those layers;
once every letter is in place, the whole lines are drawn instead, exactly as the font sets them.

Needs Pillow (the `title` extra), imported when first used.
"""
from __future__ import annotations

import random
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ORDERS = ("edges", "left", "right", "random")
KINDS = ("rise", "slide")

# Measured on the reference, at 30 fps: each letter takes 8 of the 15 frames
_LETTER_SHARE = 8 / 15
_RISE = 1.2  # how far below it starts, in font sizes
_SQUASH = 0.15  # its height there, of the final one
_SLIDE = 4.0  # how far to the right a sliding letter starts, in font sizes

_GENERIC_FAMILIES = ("sans", "serif", "monospace", "sans-serif")
# fontconfig's weights for Qt's/CSS's 100-900
_FC_WEIGHTS = {100: 0, 200: 40, 300: 50, 400: 80, 500: 100, 600: 180, 700: 200, 800: 205, 900: 210}


class FontError(Exception):
    """The font asked for isn't on this machine (or can't be looked for)."""


@dataclass(frozen=True)
class Style:
    text: str
    font_file: str
    font_size: int
    width: int
    height: int
    font_index: int = 0
    color: tuple = (255, 255, 255, 255)
    background: tuple = (0, 0, 0, 0)
    outline: int = 0
    outline_color: tuple = (0, 0, 0, 255)
    shadow: Optional[tuple] = None  # (color, blur, x, y)


@dataclass
class _Letter:
    box: tuple  # where its two masks go, once in place
    fill: object
    stroke: object


@dataclass
class Layout:
    style: Style
    size: int  # the font size used (smaller than asked if the text didn't fit)
    origins: list  # each line's (left, baseline)
    letters: list
    fill: object  # the whole text's masks
    stroke: object


def find_font(family: str, weight: int, italic: bool) -> tuple[str, int]:
    """(file, face index) of an installed family - never another one in its place."""
    if shutil.which("fc-match") is None:
        raise FontError("fc-match")
    escaped = "".join("\\" + c if c in "\\-:," else c for c in family)
    pattern = f"{escaped}:weight={_FC_WEIGHTS[min(_FC_WEIGHTS, key=lambda w: abs(w - weight))]}:slant={100 if italic else 0}"
    found = subprocess.run(["fc-match", "-f", "%{family}\n%{file}\n%{index}", pattern],
                           capture_output=True, text=True, timeout=60).stdout.split("\n")
    if len(found) < 3 or not found[1]:
        raise FontError(family)
    names = [n.strip().lower() for n in found[0].split(",")]
    if family.lower() not in names and family.lower() not in _GENERIC_FAMILIES:
        raise FontError(family)
    return found[1], int(found[2] or 0)


def _units(line: str) -> list[str]:
    """The line in letters: a combining mark or a joiner stays with what it follows."""
    units: list[str] = []
    for char in line:
        if units and (unicodedata.combining(char) or char in "\u200d\ufe0f" or units[-1].endswith("\u200d")):
            units[-1] += char
        else:
            units.append(char)
    return units


def layout(style: Style) -> Layout:
    from PIL import Image, ImageChops, ImageDraw, ImageFont

    lines = style.text.split("\n")
    size = style.font_size
    room = style.width * 0.9 - 2 * style.outline
    while True:
        font = ImageFont.truetype(style.font_file, size, index=style.font_index)
        widest = max(font.getlength(line) for line in lines)
        if widest <= room or size <= 1:
            break
        size = max(1, min(size - 1, int(size * room / widest)))
    ascent, descent = font.getmetrics()
    top = (style.height - len(lines) * (ascent + descent)) / 2
    canvas = (style.width, style.height)

    def draw(mask, origin, text, stroke: int):
        ImageDraw.Draw(mask).text(origin, text, font=font, fill=255, anchor="ls", stroke_width=stroke, stroke_fill=255)
        return mask

    origins, letters = [], []
    fill, stroke = Image.new("L", canvas, 0), Image.new("L", canvas, 0)
    for number, line in enumerate(lines):
        origin = (round((style.width - font.getlength(line)) / 2), round(top + number * (ascent + descent) + ascent))
        origins.append(origin)
        draw(fill, origin, line, 0)
        draw(stroke, origin, line, style.outline)
        before_fill, before_stroke, prefix = Image.new("L", canvas, 0), Image.new("L", canvas, 0), ""
        # Right to left, one more letter moves the ones before it: the line rises whole
        right_to_left = any(unicodedata.bidirectional(c) in ("R", "AL") for c in line)
        for unit in [line] if right_to_left else _units(line):
            prefix += unit
            with_fill = draw(Image.new("L", canvas, 0), origin, prefix, 0)
            with_stroke = draw(Image.new("L", canvas, 0), origin, prefix, style.outline)
            added_fill = ImageChops.subtract(with_fill, before_fill)
            added_stroke = ImageChops.subtract(with_stroke, before_stroke)
            before_fill, before_stroke = with_fill, with_stroke
            box = added_stroke.getbbox()
            if unit.isspace() or box is None:
                continue
            letters.append(_Letter(box, added_fill.crop(box), added_stroke.crop(box)))
    return Layout(style, size, origins, letters, fill, stroke)


def ranks(n: int, order: str, seed_text: str) -> list[int]:
    """Each letter's turn (letters of the same turn move together)."""
    if order == "left":
        return list(range(n))
    if order == "right":
        return list(range(n - 1, -1, -1))
    if order == "edges":
        return [min(i, n - 1 - i) for i in range(n)]
    turns = list(range(n))
    random.Random(seed_text).shuffle(turns)
    return turns


def _progress(layout: Layout, t: float, duration: float, order: str) -> list[float]:
    turns = ranks(len(layout.letters), order, layout.style.text)
    last = max(turns, default=0) or 1
    each = duration * _LETTER_SHARE
    return [min(1.0, max(0.0, (t - turn / last * (duration - each)) / each)) for turn in turns]


def _masks(layout: Layout, t: float, duration: float, order: str, kind: str):
    from PIL import Image, ImageChops

    progress = _progress(layout, t, duration, order)
    if t >= duration - 1e-9:
        return layout.fill, layout.stroke
    canvas = layout.fill.size
    fill, stroke = Image.new("L", canvas, 0), Image.new("L", canvas, 0)
    for letter, p in zip(layout.letters, progress):
        if p <= 0:
            continue
        eased = 1 - (1 - p) ** 3
        x0, y0, x1, y1 = letter.box
        if kind == "slide":
            shift = round((1 - eased) * _SLIDE * layout.size)
            region = (x0 + shift, y0, x1 + shift, y1)
            for target, mask in ((fill, letter.fill), (stroke, letter.stroke)):
                faded = mask.point(lambda v: round(v * eased))
                target.paste(ImageChops.add(target.crop(region), faded), region[:2])
            continue
        height = max(1, round(letter.fill.height * (_SQUASH + (1 - _SQUASH) * eased)))
        bottom = y1 + round((1 - eased) * _RISE * layout.size)
        region = (x0, bottom - height, x1, bottom)
        for target, mask in ((fill, letter.fill), (stroke, letter.stroke)):
            moved = mask.resize((x1 - x0, height), Image.BILINEAR).point(lambda v: round(v * eased))
            target.paste(ImageChops.add(target.crop(region), moved), region[:2])
    return fill, stroke


def frame(layout: Layout, t: float, duration: float, order: str, kind: str = "rise"):
    """The RGBA picture `t` seconds in."""
    from PIL import Image, ImageFilter

    style = layout.style
    canvas = layout.fill.size
    fill, stroke = _masks(layout, t, duration, order, kind)

    def painted(mask, color):
        layer = Image.new("RGBA", canvas, tuple(color[:3]) + (0,))
        layer.putalpha(mask if color[3] == 255 else mask.point(lambda v: round(v * color[3] / 255)))
        return layer

    picture = Image.new("RGBA", canvas, tuple(style.background))
    if style.shadow is not None:
        color, blur, dx, dy = style.shadow
        moved = Image.new("L", canvas, 0)
        moved.paste(stroke, (dx, dy))
        if blur:
            moved = moved.filter(ImageFilter.GaussianBlur(blur / 2))
        picture.alpha_composite(painted(moved, color))
    if style.outline:
        picture.alpha_composite(painted(stroke, style.outline_color))
    picture.alpha_composite(painted(fill, style.color))
    return picture


def write(style: Style, out: Path, fps_num: int, fps_den: int, frames: int, duration: float, order: str,
          kind: str = "rise") -> None:
    """The animation as a lossless video with alpha, `frames` long."""
    drawn = layout(style)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.stem + ".part" + out.suffix)
    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{style.width}x{style.height}",
         "-r", f"{fps_num}/{fps_den}", "-i", "-", "-c:v", "qtrle", str(part)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    still = None
    try:
        for number in range(frames):
            t = number * fps_den / fps_num
            if t < duration - 1e-9:
                data = frame(drawn, t, duration, order, kind).tobytes()
            else:
                still = still or frame(drawn, duration, duration, order, kind).tobytes()
                data = still
            encoder.stdin.write(data)
        encoder.stdin.close()
    except BrokenPipeError:
        pass  # ffmpeg said why
    errors = encoder.stderr.read().decode(errors="replace")
    if encoder.wait() != 0:
        part.unlink(missing_ok=True)
        raise OSError(errors.strip()[-500:])
    part.replace(out)
