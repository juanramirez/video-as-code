"""Effect definitions (fx/definition.py): what a YAML becomes, and every
mistake named with its file, line and key."""
from __future__ import annotations

from pathlib import Path

import pytest

from video_as_code.fx import definition

IRIS = """effect: iris-zoom
kind: transition
description: The next clip opens in a circle while this one grows.
duration: 1.0
params:
  softness: {default: 0.05, min: 0, max: 0.5}
layers:
  - source: from
    transform: {scale: "1 + 0.15 * p"}
  - source: to
    mask: {circle: {radius: "ease.out_cubic(p) * (diagonal / 2 + softness * height)", softness: "softness * height"}}
"""


@pytest.fixture(autouse=True)
def no_bundled(tmp_path: Path, monkeypatch):
    """The tests' own iris-zoom.yaml isn't taken for a copy of the bundled one."""
    monkeypatch.setattr(definition, "DATA_DIR", tmp_path / "none")


def _load(folder: Path, text: str, name: str = "iris-zoom"):
    path = folder / f"{name}.yaml"
    path.write_text(text, encoding="utf-8")
    errors: list[str] = []
    return definition.load(path, errors), errors


def test_loads(tmp_path: Path):
    effect, errors = _load(tmp_path, IRIS)
    assert errors == []
    assert (effect.name, effect.kind, effect.duration, effect.motion_blur) == ("iris-zoom", "transition", 1.0, None)
    assert effect.params["softness"].default == 0.05 and len(effect.layers) == 2
    first, second = effect.layers
    assert (first.source, first.edge, first.blend, first.opacity.source) == ("from", "transparent", "over", 1.0)
    assert first.transform["scale"].source == "1 + 0.15 * p" and first.transform["scale"].line == 9
    assert second.mask.shape == "circle" and second.mask.softness.source == "softness * height"
    assert effect.background == (0.0, 0.0, 0.0)


def test_every_key(tmp_path: Path):
    (tmp_path / "ramp.png").write_bytes(b"x")
    effect, errors = _load(tmp_path, """effect: all
kind: filter
background: "#ff8000"
motion_blur: {shutter: 0.5}
layers:
  - source: "#102030"
  - source: clip
    transform: {x: 1, y: 2, scale: 1, scale_x: 1, scale_y: 1, rotate: 3, yaw: 4, pitch: 5, anchor: [1, "height / 2"]}
    displace: {map: {noise: {scale: 4, seed: 7}}, amount: 3}
    color: {brightness: 0.1, contrast: 1.1, saturation: 0}
    mask: {image: {file: ramp.png, below: "p", invert: true}}
    opacity: p
    blend: screen
  - source: clip
    displace: {map: {image: ramp.png}, amount: 3}
    mask: {rect: {width: 10, height: 10}}
  - source: clip
    edge: mirror
    mask: {gradient: {angle: 90, position: p, softness: 0.1}}
  - source: clip
    mask: {luma: {below: p}}
""", "all")
    assert errors == []
    assert effect.motion_blur == (0.5, 32) and effect.background == pytest.approx((1.0, 128 / 255, 0.0))
    colour, clip, image, *_ = effect.layers
    assert colour.source == "color" and colour.color == pytest.approx((16 / 255, 32 / 255, 48 / 255))
    assert clip.edge == "clamp" and clip.displace.seed == 7 and clip.anchor[1].source == "height / 2"
    assert clip.mask.invert and clip.mask.image == tmp_path / "ramp.png" and clip.adjust["saturation"].source == 0.0
    assert image.displace.kind == "image" and image.displace.image == tmp_path / "ramp.png"


def test_a_shader_instead_of_layers(tmp_path: Path):
    (tmp_path / "mine.glsl").write_text("vec4 transition(vec2 uv) { return getToColor(uv); }", encoding="utf-8")
    effect, errors = _load(tmp_path, "effect: mine\nkind: transition\nshader: mine.glsl\n", "mine")
    assert errors == [] and effect.shader == tmp_path / "mine.glsl" and effect.layers == ()


@pytest.mark.parametrize("old, new, line, key", [
    ("duration: 1.0", "durations: 1.0", 4, "durations"),
    ("    transform:", "    transfrom:", 9, "transfrom"),
    ('"1 + 0.15 * p"', '"1 + 0.15 * q"', 9, "scale"),
    ("source: from", "source: clip", 8, "source"),
    ("layers:", "shader: x.glsl\nlayers:", 7, "shader"),
    ("layers:", "motion_blur: {shutter: 0.5, samples: 65}\nlayers:", 7, "samples"),
    ("default: 0.05", "default: 0.9", 6, "softness"),
    ("effect: iris-zoom", "effect: iris", 1, "effect"),
    ("  softness: {", "  width: {", 6, "width"),
    ("source: from", "source: from\n    opacity: 1\n    opacity: 0", 10, "opacity"),
    ("kind: transition", "kind: fade", 2, "kind"),
    ("duration: 1.0", "duration: 0", 4, "duration"),
    ("mask: {circle: {radius:", "mask: {circle: {radio:", 11, "radio"),
])
def test_a_mistake_is_named_with_its_line(tmp_path: Path, old, new, line, key):
    assert old in IRIS
    effect, errors = _load(tmp_path, IRIS.replace(old, new, 1))
    assert effect is None
    wanted = [e for e in errors if f"iris-zoom.yaml:{line}:" in e and key in e]
    assert wanted, errors
    if key not in ("radio", "width"):  # (what a misspelt name stood for is then missing too)
        assert len(errors) == 1, errors


@pytest.mark.parametrize("text", ["", "- a\n", "effect: [", "effect: iris-zoom\n"])
def test_not_a_definition(tmp_path: Path, text):
    effect, errors = _load(tmp_path, text)
    assert effect is None and errors and all("iris-zoom.yaml" in e for e in errors), errors


def test_find(tmp_path: Path, monkeypatch):
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    (bundled / "iris-zoom.yaml").write_text(IRIS, encoding="utf-8")
    monkeypatch.setattr(definition, "DATA_DIR", bundled)
    project = tmp_path / "project"
    (project / "effects").mkdir(parents=True)
    (project / "effects" / "mine.yaml").write_text("x", encoding="utf-8")
    assert definition.bundled() == ("iris-zoom",)
    assert definition.find("mine", project) == project / "effects" / "mine.yaml"
    assert definition.find("iris-zoom", project) == bundled / "iris-zoom.yaml"
    for name in ("nope", "../x", "A B", "", 3):
        assert definition.find(name, project) is None, name
    # a project's file may not take a bundled name
    (project / "effects" / "iris-zoom.yaml").write_text(IRIS, encoding="utf-8")
    errors: list[str] = []
    assert definition.load(definition.find("iris-zoom", project), errors) is None
    assert len(errors) == 1 and "iris-zoom" in errors[0]
