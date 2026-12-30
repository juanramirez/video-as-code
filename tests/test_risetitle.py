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
