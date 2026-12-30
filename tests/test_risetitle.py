"""`animation: rise`: titles whose letters come up from below (risetitle.py)."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import ImageChops  # noqa: E402

from video_as_code import risetitle  # noqa: E402


@pytest.fixture(scope="module")
def font() -> tuple[str, int]:
    try:
        return risetitle.find_font("Sans", 400, False)
    except risetitle.FontError:
        pytest.skip("no fontconfig fonts on this machine")


def _style(font, text="Hello you", **kw):
    values = dict(text=text, font_file=font[0], font_index=font[1], font_size=40, width=480, height=270)
    values.update(kw)
    return risetitle.Style(**values)


def _box(image):
    return image.getchannel("A").getbbox()


def test_ranks():
    assert risetitle.ranks(5, "left", "x") == [0, 1, 2, 3, 4]
    assert risetitle.ranks(5, "right", "x") == [4, 3, 2, 1, 0]
    assert risetitle.ranks(5, "edges", "x") == [0, 1, 2, 1, 0]
    assert risetitle.ranks(1, "edges", "x") == [0]
    shuffled = risetitle.ranks(8, "random", "abc")
    assert sorted(shuffled) == list(range(8)) and shuffled == risetitle.ranks(8, "random", "abc")


def test_empty_at_the_start_and_whole_at_the_end(font):
    layout = risetitle.layout(_style(font, "AVATAR To"))
    assert _box(risetitle.frame(layout, 0.0, 0.5, "edges")) is None
    end = risetitle.frame(layout, 0.5, 0.5, "edges")
    # the same as the font sets the whole line, kerning included
    from PIL import Image, ImageDraw, ImageFont

    whole = Image.new("L", (480, 270), 0)
    face = ImageFont.truetype(font[0], 40, index=font[1])
    ImageDraw.Draw(whole).text(layout.origins[0], "AVATAR To", font=face, fill=255, anchor="ls")
    assert ImageChops.difference(end.getchannel("A"), whole).getbbox() is None


def test_letters_start_below_and_ends_come_first(font):
    layout = risetitle.layout(_style(font, "IIIII"))
    final = _box(risetitle.frame(layout, 1.0, 1.0, "edges"))
    early = risetitle.frame(layout, 0.2, 1.0, "edges")
    box = _box(early)
    assert box[3] > final[3]  # lower than where they end
    middle = (final[0] + final[2]) // 2
    half = (final[2] - final[0]) // 10
    assert early.getchannel("A").crop((middle - half, 0, middle + half, 270)).getbbox() is None


def test_spaces_and_combining_marks(font):
    assert len(risetitle.layout(_style(font, "a b")).letters) == 2
    assert len(risetitle.layout(_style(font, "an\u0303o")).letters) == 3
    assert len(risetitle.layout(_style(font, "a\n\nb")).letters) == 2


def test_long_text_fits(font):
    box = _box(risetitle.frame(risetitle.layout(_style(font, "W" * 60)), 1.0, 0.5, "left"))
    assert box[0] >= 0 and box[2] <= 480 and box[2] - box[0] > 300


def test_outline_shadow_background(font):
    layout = risetitle.layout(_style(font, "Hi", outline=3, outline_color=(255, 0, 0, 255),
                                     shadow=((0, 0, 0, 200), 2, 6, 6), background=(0, 0, 255, 255)))
    assert risetitle.frame(layout, 0.0, 0.5, "left").getpixel((0, 0)) == (0, 0, 255, 255)
    colors = {c for _, c in risetitle.frame(layout, 0.5, 0.5, "left").getcolors(100000)}
    assert (255, 0, 0, 255) in colors and (255, 255, 255, 255) in colors


def test_a_family_that_is_not_installed():
    with pytest.raises(risetitle.FontError):
        risetitle.find_font("No Such Family 123", 400, False)


# --- in a project -------------------------------------------------------------

from video_as_code import xmlgen  # noqa: E402
from video_as_code.errors import ValidationErrors  # noqa: E402
from video_as_code.schema import load_and_resolve  # noqa: E402

from test_melt_validation import _assert_no_fatal_load_error, _mean_rgb, _run_melt  # noqa: E402


def _project(tmp_path: Path, keys: str, under: str = "") -> Path:
    path = tmp_path / "project.yaml"
    tracks = ""
    if under:
        tracks = f"    - type: video\n      clips:\n        - {{clip: under, start: 0, duration: 2}}\n"
    path.write_text(
        f"""
project: {{id: p1, title: T, fps: 25, width: 320, height: 240, default_image_duration: 2}}
bin:
  - {{id: card, type: title, text: "HELLO", font_size: 60, {keys}}}
{under}
timeline:
  tracks:
{tracks}    - type: video
      clips:
        - {{clip: card, start: 0, duration: 2}}
""",
        encoding="utf-8",
    )
    return path


def _card(resolved):
    (clip,) = [c for c in resolved.bin_clips if c.id == "card"]
    return clip


def test_sliding_letters_come_from_the_right(font):
    layout = risetitle.layout(_style(font, "IIIII"))
    final = _box(risetitle.frame(layout, 1.0, 1.0, "left", "slide"))
    early = _box(risetitle.frame(layout, 0.2, 1.0, "left", "slide"))
    assert early[0] > final[0]  # to the right of where they end
    assert (early[1], early[3]) == (final[1], final[3])  # at their own height, unsquashed


def test_a_sliding_title_is_another_video(tmp_path: Path, font):
    rise = _card(load_and_resolve(_project(tmp_path, "animation: rise"))).path
    slide = _card(load_and_resolve(_project(tmp_path, "animation: slide"))).path
    assert slide != rise and slide.exists()
    # the letters of a sliding title arrive in reading order unless told otherwise
    assert _card(load_and_resolve(_project(tmp_path, "animation: {type: slide, order: left}"))).path == slide


def test_an_animated_title_is_a_video(tmp_path: Path, font):
    clip = _card(load_and_resolve(_project(tmp_path, "animation: rise")))
    assert clip.kind == "video" and clip.duration_frames == 50
    assert clip.path.parent == tmp_path / ".titles" and clip.path.suffix == ".mov"
    made = clip.path.stat().st_mtime_ns
    assert _card(load_and_resolve(_project(tmp_path, "animation: rise"))).path == clip.path
    assert clip.path.stat().st_mtime_ns == made  # nothing changed: not drawn again
    other = _card(load_and_resolve(_project(tmp_path, "animation: {type: rise, order: left}")))
    assert other.path != clip.path and other.path.exists()


@pytest.mark.parametrize("keys, expected", [
    ("animation: fall", "animation"),
    ("animation: {type: rise, order: up}", "animation"),
    ("animation: {type: rise, duration: 0}", "animation"),
    ("animation: {type: rise, speed: 2}", "animation"),
    ("animation: {duration: 1}", "animation"),
    ('animation: rise, font: "No Such Family 123"', "No Such Family 123"),
    ("animation: rise, font: missing.ttf", "missing.ttf"),
])
def test_rejected(tmp_path: Path, keys: str, expected: str):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_project(tmp_path, keys))
    assert expected in str(exc.value)


def test_a_font_file_next_to_the_project(tmp_path: Path, font):
    (tmp_path / "mine.ttf").write_bytes(Path(font[0]).read_bytes())
    assert _card(load_and_resolve(_project(tmp_path, "animation: rise, font: mine.ttf"))).path.exists()
    with pytest.raises(ValidationErrors, match="font_weight"):
        load_and_resolve(_project(tmp_path, "animation: rise, font: mine.ttf, font_weight: bold"))


def test_without_pillow(tmp_path: Path, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "PIL", None)
    with pytest.raises(ValidationErrors, match="Pillow"):
        load_and_resolve(_project(tmp_path, "animation: rise"))


def test_the_letters_come_up_over_the_clip_below(tmp_path: Path, assets_dir: Path, melt_with_qtblend, font):
    under = f'  - {{id: under, path: "{assets_dir / "photo.png"}"}}'
    resolved = load_and_resolve(_project(tmp_path, "animation: {type: rise, duration: 1}", under))
    kdenlive = tmp_path / "p.kdenlive"
    xmlgen.write(resolved, kdenlive)
    out = tmp_path / "p.mp4"
    _assert_no_fatal_load_error(_run_melt(melt_with_qtblend, [str(kdenlive), "-consumer", f"avformat:{out}"]))
    start, end = _mean_rgb(out, timestamp=0.0), _mean_rgb(out, timestamp=1.6)
    assert start[1] < 15 and start[0] > 230, f"the red photo alone at first: {start}"
    assert end[1] > start[1] + 4, f"white letters over it at the end: {end}"


# --- from the branch's review -------------------------------------------------


def test_a_preview_keeps_the_transparency(tmp_path: Path, font):
    from video_as_code import proxies

    resolved = load_and_resolve(_project(tmp_path, "animation: rise"))
    assert not proxies._proxyable(_card(resolved))


def test_as_long_as_it_is_placed_for(tmp_path: Path, font):
    path = _project(tmp_path, "animation: rise")
    path.write_text(path.read_text().replace("clip: card, start: 0, duration: 2", "clip: card, start: 0, in: 1, duration: 6"))
    assert _card(load_and_resolve(path)).duration_frames == 7 * 25


@pytest.mark.parametrize("keys, expected", [
    ("animation: rise, color: [255, 0, 0]", "color"),
    ('animation: rise, color: "#ff0000"', "color"),
    ("animation: rise, background: red", "background"),
    ("animation: {type: rise, duration: .inf}", "animation"),
    ("animation: {type: rise, duration: 500}", "animation"),
])
def test_rejected_without_crashing(tmp_path: Path, font, keys: str, expected: str):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_project(tmp_path, keys))
    assert expected in str(exc.value)


def test_an_updated_installed_font_is_drawn_again(tmp_path: Path, font, monkeypatch):
    import os

    copy = tmp_path / "installed.ttf"
    copy.write_bytes(Path(font[0]).read_bytes())
    monkeypatch.setattr(risetitle, "find_font", lambda *a: (str(copy), font[1]))
    first = _card(load_and_resolve(_project(tmp_path, "animation: rise"))).path
    os.utime(copy, ns=(1, 1))
    assert _card(load_and_resolve(_project(tmp_path, "animation: rise"))).path != first


def test_right_to_left_lines_move_whole(font):
    assert len(risetitle.layout(_style(font, "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd\nab")).letters) == 3


# --- a still title with a font file -------------------------------------------

def test_a_still_title_with_a_font_file(tmp_path: Path, font):
    from PIL import Image

    (tmp_path / "mine.ttf").write_bytes(Path(font[0]).read_bytes())
    clip = _card(load_and_resolve(_project(tmp_path, "font: mine.ttf")))
    assert clip.kind == "image" and clip.path.suffix == ".png" and clip.duration_frames == 50
    style = _style(font, "HELLO", font_size=60, width=320, height=240, font_file=str(tmp_path / "mine.ttf"))
    drawn = risetitle.frame(risetitle.layout(style), 1.0, 0.5, "edges")
    assert ImageChops.difference(Image.open(clip.path).convert("RGBA"), drawn).getbbox() is None


@pytest.mark.parametrize("keys, expected", [
    ("font: missing.ttf", "missing.ttf"),
    ("font: missing.ttf, color: red", "color"),
])
def test_a_still_title_never_takes_another_font_for_the_file(tmp_path: Path, font, keys: str, expected: str):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_project(tmp_path, keys))
    assert expected in str(exc.value)
