"""`video-as-code effect preview|frames|check`, and docs/effects.md."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from video_as_code import cli
from video_as_code.fx import definition, expr

from test_gltransitions import _built_plugin, no_plugin, plugin  # noqa: F401  (fixtures)

DOC = Path(__file__).resolve().parents[1] / "docs" / "effects.md"

JUMP = ('effect: jumpy\nkind: transition\nduration: 0.4\nlayers:\n  - source: from\n  - source: to\n    opacity: "0"\n')


@pytest.fixture
def here(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "a=b proyecto"
    (folder / "effects").mkdir(parents=True)
    (folder / "effects" / "jumpy.yaml").write_text(JUMP, encoding="utf-8")
    monkeypatch.chdir(folder)
    return folder


def _probe(video: Path) -> str:
    return subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                           "stream=width,height,nb_read_frames", "-of", "csv=p=0", str(video)],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_preview(plugin, here: Path, capsys):
    assert cli.main(["effect", "preview", "whip-pan"]) == 0
    assert _probe(here / "whip-pan.mp4") == "1280,720,16"  # 0.65 s at 25 fps
    assert cli.main(["effect", "preview", "iris-zoom", "--param", "softness=0.2", "-o", "out=1.mp4"]) == 0
    assert _probe(here / "out=1.mp4") == "1280,720,25"


def test_frames_warns_of_a_jump(plugin, here: Path, capsys):
    assert cli.main(["effect", "frames", "iris-zoom"]) == 0
    assert (here / "iris-zoom.png").read_bytes()[:4] == b"\x89PNG"
    assert capsys.readouterr().err == ""
    assert cli.main(["effect", "frames", "jumpy", "-o", "sheet.png"]) == 0
    err = capsys.readouterr().err
    assert (here / "sheet.png").is_file() and "p=1" in err and "p=0:" not in err


def test_frames_of_ones_own_pictures(plugin, here: Path, tmp_path: Path):
    for name, colour in (("red", "red"), ("blue", "blue")):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color={colour}:s=64x48", "-frames:v", "1",
                        str(tmp_path / f"{name}.png")], check=True)
    assert cli.main(["effect", "frames", "liquid", "--from", str(tmp_path / "red.png"), "--to", str(tmp_path / "blue.png")]) == 0
    assert (here / "liquid.png").is_file()


@pytest.mark.parametrize("args, expected", [
    (["nope"], "whip-pan"), (["iris-zoom", "--param", "softness=9"], "softness"),
    (["iris-zoom", "--param", "softness"], "K=V"), (["iris-zoom", "--from", "gone.png"], "gone.png"),
])
def test_preview_mistakes(plugin, here: Path, capsys, args, expected):
    assert cli.main(["effect", "preview", *args]) == 1
    assert expected in capsys.readouterr().err and not list(here.glob("*.mp4"))


def test_preview_without_the_plugin(no_plugin, here: Path, capsys):
    assert cli.main(["effect", "preview", "liquid"]) == 1
    assert "install-gl-transitions" in capsys.readouterr().err


def test_check(here: Path, capsys):
    assert cli.main(["effect", "check", "effects/jumpy.yaml"]) == 0
    assert "jumpy" in capsys.readouterr().out
    (here / "effects" / "jumpy.yaml").write_text(JUMP.replace("opacity", "opacty"), encoding="utf-8")
    assert cli.main(["effect", "check", "effects/jumpy.yaml"]) == 1
    assert "jumpy.yaml:7" in capsys.readouterr().err
    assert cli.main(["effect", "check", "effects/gone.yaml"]) == 1
    assert "gone.yaml" in capsys.readouterr().err


def test_the_guide_names_everything():
    text = DOC.read_text(encoding="utf-8")
    words = [*definition._TOP, *definition._LAYER, *definition._TRANSFORM, *definition._ADJUST, *definition.EDGES,
             *definition.BLENDS, *definition.KINDS, *definition._MASKS, *expr.FUNCTIONS, "in_out", "expo", "quad",
             "noise", "seed", "softness", "invert", "amount", "shutter", "samples", "diagonal"]
    for shape, (required, optional) in definition._MASKS.items():
        words += [*required, *optional]
    missing = [w for w in words if not re.search(rf"(?<![a-z_]){w}(?![a-z])", text)]
    assert missing == []


def test_the_guides_yaml_loads(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(definition, "DATA_DIR", tmp_path / "none")
    blocks = re.findall(r"^```yaml\n(.*?)^```", DOC.read_text(encoding="utf-8"), re.M | re.S)
    definitions = [b for b in blocks if b.startswith("effect:")]
    assert len(definitions) >= 3
    for block in blocks:
        data = yaml.safe_load(block)
        if block not in definitions:
            continue
        for name in re.findall(r"[\w-]+\.(?:png|glsl)", block):
            (tmp_path / name).write_text("x")
        path = tmp_path / f"{data['effect']}.yaml"
        path.write_text(block, encoding="utf-8")
        errors: list[str] = []
        assert definition.load(path, errors) is not None, errors
