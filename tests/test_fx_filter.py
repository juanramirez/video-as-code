"""`fx:` on a clip: an effect of kind `filter` (fx_data/vignette-push.yaml
and one's own)."""
from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from video_as_code import cli, gallery, osp, reverse, xmlgen
from video_as_code.errors import ValidationErrors
from video_as_code.schema import load_and_resolve

from test_gltransitions import _built_plugin, _render, no_plugin, plugin  # noqa: F401  (fixtures)
from test_inkflip import _frames

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

# the left half turns blue as p goes: says how far through the clip it is
WIPE = ('effect: mine\nkind: filter\nparams:\n  d: {default: 1, min: 0, max: 1}\nlayers:\n  - source: clip\n'
        '  - source: "#0000ff"\n    opacity: "p * d"\n')


def _picture(folder: Path, rgb=(200, 200, 200)) -> Path:
    path = folder / "flat.png"
    Image.new("RGB", (320, 240), rgb).save(path)
    return path


def _project(folder: Path, fx: str, start: float = 1, duration: float = 2) -> Path:
    path = folder / "project.yaml"
    path.write_text(f"""project: {{id: p, title: T, fps: 25, width: 320, height: 240}}
bin:
  - {{id: a, path: "{_picture(folder)}"}}
timeline:
  tracks:
    - type: video
      clips:
        - {{clip: a, start: {start}, duration: {duration}, fx: {fx}}}
""", encoding="utf-8")
    return path


def _own(folder: Path, text: str = WIPE) -> None:
    (folder / "effects").mkdir(parents=True, exist_ok=True)
    (folder / "effects" / "mine.yaml").write_text(text, encoding="utf-8")


def _filters(path: Path, out: Path) -> list[dict]:
    xmlgen.write(load_and_resolve(path), out)
    found = [{p.get("name"): p.text for p in f.findall("property")} for f in ET.parse(out).getroot().iter("filter")]
    return [f for f in found if f.get("mlt_service") == "frei0r.glfilter"]


def test_vignette_push_darkens_the_corners(plugin, tmp_path: Path):
    video = _render(_project(tmp_path, "vignette-push", start=0), tmp_path)
    (middle,) = _frames(video, 25)
    assert abs(middle[120, 160] - 200).max() < 8
    assert middle[3, 3].max() < 100 and middle[236, 316].max() < 100


def test_p_runs_over_the_clip(plugin, tmp_path: Path):
    _own(tmp_path)
    video = _render(_project(tmp_path, "mine", start=1, duration=2), tmp_path)
    first, middle, last = _frames(video, 25, 50, 74)
    assert abs(first[120, 160] - 200).max() < 10
    assert abs(middle[120, 160] - (100, 100, 228)).max() < 14
    assert abs(last[120, 160] - (0, 0, 255)).max() < 14


def test_with_parameters_and_on_a_scenes_clip(plugin, tmp_path: Path):
    _own(tmp_path)
    (shader,) = [f["shader"] for f in _filters(_project(tmp_path, "{effect: mine, params: {d: 0.5}}"), tmp_path / "a.kdenlive")]
    assert '{"d": 0.5}' in Path(shader).read_text()
    scenes = tmp_path / "scenes.yaml"
    scenes.write_text(f"""project: {{id: p, title: T, fps: 25, width: 320, height: 240}}
scenes:
  - scene: s
    duration: 2
    clips: [{{path: "{_picture(tmp_path)}", fx: mine}}]
""", encoding="utf-8")
    assert len(_filters(scenes, tmp_path / "b.kdenlive")) == 1


@pytest.mark.parametrize("fx, expected", [
    ("whip-pan", "not a filter"), ("vignette-pus", "vignette-push"), ("{effect: mine, params: {e: 1}}", "'e'"),
    ("{params: {d: 1}}", "effect"), ("{effect: mine, speed: 2}", "speed"), ("[1]", "effect"),
])
def test_mistakes(plugin, tmp_path: Path, fx, expected):
    _own(tmp_path)
    with pytest.raises(ValidationErrors) as failed:
        load_and_resolve(_project(tmp_path, fx))
    (error,) = failed.value.messages
    assert expected in error, error


def test_a_filter_is_no_transition(plugin, tmp_path: Path):
    path = tmp_path / "project.yaml"
    path.write_text(f"""project: {{id: p, title: T, fps: 25, width: 320, height: 240}}
scenes:
  - scene: s
    transition: fx/vignette-push
    clips: ["{_picture(tmp_path)}", "{_picture(tmp_path)}"]
""", encoding="utf-8")
    with pytest.raises(ValidationErrors) as failed:
        load_and_resolve(path)
    assert "vignette-push" in failed.value.messages[0]


def test_without_the_plugin(no_plugin, tmp_path: Path):
    with pytest.raises(ValidationErrors) as failed:
        load_and_resolve(_project(tmp_path, "vignette-push"))
    assert "install-gl-transitions" in failed.value.messages[0]


@pytest.mark.parametrize("fx", ["vignette-push", "{effect: mine, params: {d: 0.5}}"])
def test_back_from_the_kdenlive(plugin, tmp_path: Path, fx):
    _own(tmp_path)
    (first,) = _filters(_project(tmp_path, fx), tmp_path / "first.kdenlive")
    data = reverse.import_kdenlive(tmp_path / "first.kdenlive").data
    (clip,) = [c for track in data["timeline"]["tracks"] for c in track["clips"]]
    assert clip["fx"] == yaml.safe_load(fx)
    again = tmp_path / "again.yaml"
    again.write_text(yaml.safe_dump(data), encoding="utf-8")
    (second,) = _filters(again, tmp_path / "again.kdenlive")
    assert second["shader"] == first["shader"]


def test_openshot_says_it_leaves_it_out(plugin, tmp_path: Path):
    resolved = load_and_resolve(_project(tmp_path, "vignette-push"))
    assert osp._unsupported(resolved.tracks[0].placements[0]) == ["fx"]


def test_preview_of_a_filter(plugin, tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _own(tmp_path)
    clip = _picture(tmp_path)
    assert cli.main(["effect", "preview", "mine", "--from", str(clip)]) == 0
    first, last = (np.frombuffer(subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(tmp_path / "mine.mp4"), "-vf", f"select=eq(n\\,{n})", "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout, np.uint8).reshape(720, 1280, 3).astype(int)
        for n in (0, 24))
    assert abs(first[3, 3] - 200).max() < 14 and abs(last[3, 3] - (0, 0, 255)).max() < 14


def test_the_gallery_card(plugin):
    (card,) = [e for e in gallery.fx_entries() if e.name == "fx: vignette-push"]
    assert "fx: vignette-push" in card.project
