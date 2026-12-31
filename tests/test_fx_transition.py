"""`transition: fx/<name>` in a project: the bundled effects and one's own,
in scenes:, parts: and transitions:, and back from the .kdenlive."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from video_as_code import fx, gallery, reverse, splitrender, xmlgen
from video_as_code.errors import ValidationErrors
from video_as_code.fx import definition
from video_as_code.schema import load_and_resolve

from test_gltransitions import _built_plugin, _render, no_plugin, plugin  # noqa: F401  (fixtures)
from test_inkflip import _frames, _project, pictures  # noqa: F401

np = pytest.importorskip("numpy")

BUNDLED = ("bloom", "breathe", "drift", "iris-zoom", "liquid", "shadows-first", "tip-away", "veil", "whip-pan")
FILTERS = ("vignette-push",)
MINE = ('effect: mine\nkind: transition\nparams:\n  d: {default: 1, min: 0, max: 2}\n'
        'layers:\n  - source: from\n  - source: to\n    transform: {x: "width * (1 - p) * d"}\n')


def _own(folder: Path, text: str = MINE) -> None:
    (folder / "effects").mkdir(parents=True, exist_ok=True)
    (folder / "effects" / "mine.yaml").write_text(text, encoding="utf-8")


def _build(path: Path, out: Path) -> str:
    xmlgen.write(load_and_resolve(path), out)
    return out.read_text(encoding="utf-8")


def _shaders(xml: str) -> list[str]:
    return [p.text for p in ET.fromstring(xml).iter("property") if p.get("name") == "shader"]


def test_the_bundled_ones_are_there():
    assert definition.bundled() == tuple(sorted(BUNDLED + FILTERS))
    for name in BUNDLED:
        errors: list[str] = []
        effect = definition.load(definition.DATA_DIR / f"{name}.yaml", errors)
        assert errors == [] and effect.kind == "transition" and effect.description


@pytest.mark.parametrize("name", BUNDLED)
def test_a_bundled_effect_starts_and_ends_as_the_clips(plugin, tmp_path: Path, pictures, name):
    # 25 fps, 3 s a picture, 1 s overlap: frames 50..74
    keys = f"transition_duration: 1"
    video = _render(_project(tmp_path / "video", pictures[:2], keys, f"fx/{name}"), tmp_path)
    before, start, early, middle, end, after = _frames(video, 10, 50, 55, 62, 74, 100)
    assert np.abs(start - before).mean() < 2 and np.abs(end - after).mean() < 2
    # (iris-zoom has covered the frame by the middle; liquid has barely started early on)
    for other in (before, after):
        assert max(np.abs(early - other).mean(), np.abs(middle - other).mean()) > 5


@pytest.mark.parametrize("folder", ["mi vídeo ñ", "a=b;c"])
def test_ones_own_effect_from_a_folder_with_an_odd_name(plugin, tmp_path: Path, pictures, folder):
    base = tmp_path / folder
    _own(base)
    video = _render(_project(base, pictures[:2], "transition_duration: 1", "fx/mine"), tmp_path)
    before, middle, after = _frames(video, 10, 62, 100)
    assert np.abs(middle[:, :150] - before[:, :150]).mean() < 4
    assert np.abs(middle[:, 170:] - after[:, 10:160]).mean() < 4


def test_without_a_duration_the_definitions_is_used(plugin, tmp_path: Path, pictures):
    resolved = load_and_resolve(_project(tmp_path, pictures[:2], "", "fx/whip-pan"))
    (melt,) = resolved.melt_transitions
    assert melt.end_frame - melt.start_frame + 1 == 16  # 0.65 s at 25 fps


def test_in_transitions_and_parts(plugin, tmp_path: Path, pictures):
    _own(tmp_path)
    low = tmp_path / "low.yaml"
    low.write_text(f"""project: {{id: p, title: T, fps: 25, width: 320, height: 240}}
bin:
  - {{id: a, path: "{pictures[0]}"}}
  - {{id: b, path: "{pictures[1]}"}}
timeline:
  tracks:
    - {{type: video, name: A, clips: [{{clip: a, start: 0, duration: 2}}]}}
    - {{type: video, name: B, clips: [{{clip: b, start: 1, duration: 2}}]}}
transitions:
  - {{type: fx/mine, track_a: A, track_b: B, start: 1, end: 2, fx_params: {{d: 2}}}}
""", encoding="utf-8")
    (shader,) = _shaders(_build(low, tmp_path / "low.kdenlive"))
    assert '{"d": 2.0}' in Path(shader).read_text()
    for i in (0, 1):
        (tmp_path / f"part{i}.yaml").write_text(
            f"scenes:\n  - scene: s\n    duration: 2\n    clips: [\"{pictures[i]}\"]\n", encoding="utf-8")
    main = tmp_path / "main.yaml"
    main.write_text("""project: {id: p, title: T, fps: 25, width: 320, height: 240}
parts:
  - part0.yaml
  - {file: part1.yaml, transition: fx/mine, transition_duration: 0.4, fx_params: {d: 0.5}}
""", encoding="utf-8")
    (shader,) = _shaders(_build(main, tmp_path / "main.kdenlive"))
    assert '{"d": 0.5}' in Path(shader).read_text() and Path(shader).parent == tmp_path / ".effects"


def test_back_from_the_kdenlive(plugin, tmp_path: Path, pictures):
    base = tmp_path / "a=b"
    _own(base)
    for name, params, expected in (("mine", "\nfx_params: {d: 2}", {"d": 2.0}), ("liquid", "", None)):
        path = _project(base, pictures[:2], "transition_duration: 1" + params, f"fx/{name}")
        first = _build(path, base / "first.kdenlive")
        data = reverse.import_kdenlive(base / "first.kdenlive").data
        (back,) = data["transitions"]
        assert back["type"] == f"fx/{name}" and back.get("fx_params") == expected
        again = base / "again.yaml"
        again.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        assert _shaders(_build(again, base / "again.kdenlive")) == _shaders(first)


def test_from_properties_leaves_others_alone(tmp_path: Path):
    assert fx.from_properties({"shader": "/x/own.glsl"}) is None
    (tmp_path / ".effects").mkdir()
    gone = tmp_path / ".effects" / "0.glsl"
    assert fx.from_properties({"shader": str(gone)}) is None
    for text in ("vec4 x;\n", "// video-as-code effect: nope {}\n", "// video-as-code effect: whip-pan [1\n", ""):
        gone.write_text(text, encoding="utf-8")
        assert fx.from_properties({"shader": str(gone)}) is None, text


def test_editing_the_effect_renders_anew(plugin, tmp_path: Path, pictures):
    keys = []
    for edit in ("", " * p"):
        _own(tmp_path, MINE.replace("* d", "* d" + edit))
        path = _project(tmp_path, pictures[:2], "transition_duration: 1", "fx/mine")
        root = ET.fromstring(_build(path, tmp_path / "x.kdenlive"))
        keys.append(splitrender.segment_key(root, tmp_path, []))
    assert keys[0] != keys[1]


@pytest.mark.parametrize("transition, keys, clips, expected", [
    ("fx/whip-pam", "", None, "whip-pan"),
    ("fx/whip-pan", "fx_params: {speed: 2}", None, "'speed'"),
    ("fx/iris-zoom", "fx_params: {softness: 9}", None, "softness"),
    ("fx/whip-pan", "", "audio", "audio-only"),
])
def test_mistakes(plugin, tmp_path: Path, pictures, assets_dir, transition, keys, clips, expected):
    clips = [assets_dir / "sample_audio.wav"] * 2 if clips else pictures[:2]
    with pytest.raises(ValidationErrors) as failed:
        load_and_resolve(_project(tmp_path, clips, keys, transition))
    (error,) = failed.value.messages
    assert expected in error


def test_without_the_plugin(no_plugin, tmp_path: Path, pictures):
    with pytest.raises(ValidationErrors) as failed:
        load_and_resolve(_project(tmp_path, pictures[:2], "", "fx/liquid"))
    assert "install-gl-transitions" in failed.value.messages[0]


@pytest.mark.parametrize("page", ["effects.md", "project-yaml.md"])
def test_the_bundled_ones_are_documented(page):
    text = (Path(__file__).parent.parent / "docs" / page).read_text(encoding="utf-8")
    assert [name for name in BUNDLED + FILTERS if f"`{name}`" not in text] == []


def test_the_gallery_has_a_card_each(plugin):
    entries = gallery.fx_entries()
    assert [e.name for e in entries] == [f"fx/{name}" for name in BUNDLED[:-1]] + ["fx: vignette-push", "fx/whip-pan"]
    assert all(e.description for e in entries)


def test_the_gallery_has_none_without_the_plugin(no_plugin):
    assert gallery.fx_entries() == ()
