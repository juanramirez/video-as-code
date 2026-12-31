"""The one dispatcher of transition kinds (transitions.py), used by `scenes:`,
`parts:` and `transitions:`."""
from __future__ import annotations

from pathlib import Path

import pytest

from video_as_code import inkflip, transitions
from video_as_code.models import AffineTransitionSpec, MeltTransitionSpec, WipeTransitionSpec

from test_gltransitions import _built_plugin, plugin  # noqa: F401  (fixtures)

CANVAS = transitions.Canvas(320, 240, 25.0, Path("."))
AT = ("A", "B", 1.0, 2.0, ("a", "b"))


def _make(kind, raw, keys=transitions.SCENE):
    errors: list[str] = []
    maker = transitions.prepare(kind, raw, "t", errors, keys, CANVAS)
    return (None if maker is None else maker(*AT)), errors


@pytest.mark.parametrize("keys, raw", [
    (transitions.SCENE, {"luma": "radial", "luma_softness": 0.5, "luma_reverse": True}),
    (transitions.LOW_LEVEL, {"luma": "radial", "softness": 0.5, "reverse": True}),
])
def test_wipe_in_each_levels_names(keys, raw):
    assert _make("wipe", raw, keys) == (WipeTransitionSpec("A", "B", 1.0, 2.0, "radial", 0.5, True), [])


def test_wipe_and_affine_defaults():
    assert _make("wipe", {}) == (WipeTransitionSpec("A", "B", 1.0, 2.0, "linear_x", 0.0, False), [])
    assert _make("affine", {}) == (AffineTransitionSpec("A", "B", 1.0, 2.0, "zoom"), [])


@pytest.mark.parametrize("kind, raw", [("affine", {"style": "spin"}), ("wipe", {"luma_reverse": "yes"}),
                                       ("wipe", {"luma": "nope"}), ("wipe", {"luma_softness": 3})])
def test_wrong_keys(kind, raw):
    spec, errors = _make(kind, raw)
    assert spec is None and len(errors) == 1, errors


def test_gl_and_ink_flip(plugin):
    spec, errors = _make("gl", {"gl": "cube"})
    assert errors == [] and isinstance(spec, MeltTransitionSpec) and (spec.start, spec.end) == (1.0, 2.0)
    assert dict(spec.melt.properties)["shader"].endswith("cube.glsl")
    spec, errors = _make("ink_flip", {})
    assert errors == [] and spec.melt == inkflip.parse({}, ("a", "b"), "t", [])


def test_melt_takes_the_levels_name_for_its_properties():
    for keys in (transitions.SCENE, transitions.LOW_LEVEL):
        spec, errors = _make("melt/luma", {keys.properties: {"softness": 0.5}}, keys)
        assert errors == [] and spec.melt.service == "luma" and spec.melt.properties == (("softness", "0.5"),)


def test_kinds():
    for kind in ("wipe", "affine", "gl", "ink_flip", "melt/luma"):
        assert transitions.is_two_source(kind), kind
    for kind in ("none", "dissolve", "iris", "flip", "glitch", None):
        assert not transitions.is_two_source(kind), kind
    assert transitions.default_duration("ink_flip", {}, CANVAS) == 2.0
    assert transitions.default_duration("wipe", {}, CANVAS) == 1.0


@pytest.mark.parametrize("entry", ["{file: b.yaml, transition: affine, style: spin}",
                                   "{file: b.yaml, transition: wipe, luma_reverse: yes-please}"])
def test_parts_report_what_scenes_do(tmp_path: Path, assets_dir: Path, entry):
    from video_as_code.errors import ValidationErrors
    from video_as_code.parts import resolve

    for name in ("a", "b"):
        (tmp_path / f"{name}.yaml").write_text(
            f"timeline:\n  tracks:\n    - type: video\n      clips:\n        - {{clip: red, start: 0, duration: 2}}\n"
            f"bin:\n  - {{id: red, path: {assets_dir / 'photo.png'}}}\n", encoding="utf-8")
    (tmp_path / "project.yaml").write_text(
        f"project: {{id: p, title: T, fps: 25, width: 320, height: 240}}\nparts:\n  - a.yaml\n  - {entry}\n", encoding="utf-8")
    with pytest.raises(ValidationErrors):
        resolve(tmp_path / "project.yaml")
