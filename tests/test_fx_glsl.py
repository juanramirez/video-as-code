"""The compiler (fx/glsl.py) and the adapter (fx.service): what a definition
draws, through melt and the plugins."""
from __future__ import annotations

from pathlib import Path

import pytest

from video_as_code import fx, gltransitions
from video_as_code.fx import definition, glsl

from test_gltransitions import _built_plugin, _render, no_plugin, plugin  # noqa: F401  (fixtures)
from test_inkflip import _frames, _project, pictures  # noqa: F401

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

# 25 fps, 3 s a picture, 1 s overlap: frames 50..74
FIRST, MIDDLE, LAST = 50, 62, 74


def _effect(folder: Path, body: str, name: str = "t", kind: str = "transition"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.yaml"
    path.write_text(f"effect: {name}\nkind: {kind}\n{body}", encoding="utf-8")
    errors: list[str] = []
    effect = definition.load(path, errors)
    assert errors == []
    return effect


def _compile(effect, duration: float = 1.0, **params) -> str:
    return glsl.compile(effect, width=320, height=240, fps=25, duration=duration, params=params)


def _solid(folder: Path, name: str, rgb) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    Image.new("RGB", (320, 240), rgb).save(path)
    return path


def _run(tmp_path: Path, body: str, frames, clips=None, duration: float = 1.0) -> list:
    """The transition `body` defines, between a red and a blue picture."""
    clips = clips or [_solid(tmp_path, "red.png", (255, 0, 0)), _solid(tmp_path, "blue.png", (0, 0, 255))]
    shader = glsl.write(_compile(_effect(tmp_path, body), duration), tmp_path)
    keys = (f'transition_duration: {duration}\ntransition_properties: '
            f'{{shader: "{shader}", progress: "0=0;-1=1", uniforms: ""}}')
    video = _render(_project(tmp_path / "video", clips, keys, "melt/frei0r.gltransition"), tmp_path)
    return _frames(video, *frames)


def _near(pixel, rgb, within: int = 12) -> bool:
    return np.abs(np.asarray(pixel) - rgb).max() <= within


SLIDE = 'layers:\n  - source: from\n  - source: to\n    transform: {x: "width * (1 - p)"}\n'
RED, BLUE = (255, 0, 0), (0, 0, 255)


def test_the_same_inputs_give_the_same_file(tmp_path: Path):
    effect = _effect(tmp_path, "params:\n  d: {default: 1}\n" + SLIDE)
    first = glsl.write(_compile(effect), tmp_path)
    assert glsl.write(_compile(effect), tmp_path) == first and first.parent == tmp_path / ".effects"
    other = glsl.write(_compile(effect, d=2), tmp_path)
    assert other != first and other.is_file() and first.is_file()
    # the duration is only in the shader when it changes a picture: with motion blur
    assert glsl.write(_compile(effect, duration=2.0), tmp_path) == first
    blurred = _effect(tmp_path, "motion_blur: {shutter: 1}\n" + SLIDE, "b")
    assert glsl.write(_compile(blurred), tmp_path) != glsl.write(_compile(blurred, duration=2.0), tmp_path)
    assert first.read_text().startswith('// video-as-code effect: t {"d": 1.0}\n')


def test_one_frame_divides_by_nothing(tmp_path: Path):
    effect = _effect(tmp_path, "motion_blur: {shutter: 1}\n" + SLIDE)
    assert "/ 0.0" not in _compile(effect, duration=1 / 25)


def test_a_transform_moves_the_layer(plugin, tmp_path: Path):
    start, middle, end = _run(tmp_path, SLIDE, (FIRST, MIDDLE, LAST))
    assert _near(middle[120, 80], RED) and _near(middle[120, 240], BLUE)
    assert _near(start[120, 300], RED) and _near(end[120, 20], BLUE)


def test_the_ends_are_the_clips(plugin, tmp_path: Path, pictures):
    body = 'layers:\n  - source: from\n    transform: {scale: "2 + p"}\n  - source: to\n    opacity: 0.5\n'
    before, start, end, after = _run(tmp_path, body, (10, FIRST, LAST, 100), clips=pictures[:2])
    assert np.abs(start - before).mean() < 2 and np.abs(end - after).mean() < 2


@pytest.mark.parametrize("scale", ["p * 0", "sqrt(p - 2)", "1 / (p - p)"])
def test_a_layer_with_no_size_is_not_drawn(plugin, tmp_path: Path, scale):
    body = f'layers:\n  - source: from\n  - source: to\n    transform: {{scale: "{scale}"}}\n'
    (middle,) = _run(tmp_path, body, (MIDDLE,))
    assert _near(middle[120, 160], RED) and _near(middle[10, 10], RED)


def test_rotate_is_clockwise(plugin, tmp_path: Path):
    top = _solid(tmp_path, "top.png", (0, 0, 0))
    picture = Image.open(top)
    picture.paste((255, 255, 255), (0, 0, 320, 80))  # a white band along the top
    picture.save(top)
    body = "layers:\n  - source: from\n    transform: {rotate: 90}\n"
    (middle,) = _run(tmp_path, body, (MIDDLE,), clips=[top, top])
    assert _near(middle[120, 250], (255, 255, 255)) and _near(middle[120, 70], (0, 0, 0))


def _edge_columns(frame) -> int:
    red = frame[120, :, 0]
    return int(((red > 40) & (red < 215)).sum())


def test_motion_blur_spreads_the_moving_edge(plugin, tmp_path: Path):
    (sharp,) = _run(tmp_path / "a", SLIDE, (MIDDLE,))
    (blurred,) = _run(tmp_path / "b", "motion_blur: {shutter: 1}\n" + SLIDE, (MIDDLE,))
    assert _edge_columns(sharp) <= 2 and _edge_columns(blurred) > 4


def test_add_is_brighter(plugin, tmp_path: Path):
    grey = _solid(tmp_path, "grey.png", (100, 100, 100))
    body = "layers:\n  - source: from\n  - source: to\n    blend: add\n"
    (middle,) = _run(tmp_path, body, (MIDDLE,), clips=[grey, grey])
    assert _near(middle[120, 160], (200, 200, 200))


@pytest.mark.parametrize("blend, rgb", [("multiply", (39, 39, 39)), ("screen", (161, 161, 161))])
def test_multiply_and_screen(plugin, tmp_path: Path, blend, rgb):
    grey = _solid(tmp_path, "grey.png", (100, 100, 100))
    body = f"layers:\n  - source: from\n  - source: to\n    blend: {blend}\n"
    (middle,) = _run(tmp_path, body, (MIDDLE,), clips=[grey, grey])
    assert _near(middle[120, 160], rgb)


def test_a_colour_layer_and_the_background(plugin, tmp_path: Path):
    half = 'transform: {scale: 0.5}'
    (under,) = _run(tmp_path / "a", f'layers:\n  - source: "#00ff00"\n  - source: to\n    {half}\n', (MIDDLE,))
    assert _near(under[120, 160], BLUE) and _near(under[10, 10], (0, 255, 0))
    (plain,) = _run(tmp_path / "b", f'background: "#00ff00"\nlayers:\n  - source: to\n    {half}\n', (MIDDLE,))
    assert _near(plain[120, 160], BLUE) and _near(plain[10, 10], (0, 255, 0))


def test_two_frames(plugin, tmp_path: Path):
    # 3 s a picture, 0.08 s overlap: frames 73 and 74
    first, second = _run(tmp_path, SLIDE, (73, 74), duration=0.08)
    assert _near(first[120, 160], RED) and _near(second[120, 160], BLUE)


# --- the adapter --------------------------------------------------------------

def _service(base: Path, name: str, params=None, kind: str = "transition"):
    errors: list[str] = []
    service = fx.service(name, params, kind=kind, base=base, width=320, height=240, fps=25, duration=1.0, ctx="t", errors=errors)
    return service, errors


def test_service(plugin, tmp_path: Path):
    _effect(tmp_path / "effects", "params:\n  d: {default: 1, min: 0, max: 2}\n" + SLIDE, "mine")
    service, errors = _service(tmp_path, "mine", {"d": 2})
    assert errors == [] and service.service == "frei0r.gltransition"
    props = dict(service.properties)
    assert Path(props["shader"]).parent == tmp_path / ".effects" and props["progress"] == "0=0;-1=1"
    assert props["uniforms"] == "" and '{"d": 2.0}' in Path(props["shader"]).read_text()
    base = tmp_path / "a=b"
    _effect(base / "effects", SLIDE, "mine")
    service, errors = _service(base, "mine")
    assert dict(service.properties)["shader"].startswith('0="')


@pytest.mark.parametrize("name, params, kind, expected", [
    ("min", None, "transition", "mine"),
    ("mine", {"e": 1}, "transition", "'e'"),
    ("mine", {"d": 3}, "transition", "from 0.0 to 2.0"),
    ("mine", {"d": "x"}, "transition", "from 0.0 to 2.0"),
    ("mine", [1], "transition", "fx_params"),
    ("mine", None, "filter", "filter"),
    (7, None, "transition", "7"),
])
def test_service_rejects(plugin, tmp_path: Path, name, params, kind, expected):
    _effect(tmp_path / "effects", "params:\n  d: {default: 1, min: 0, max: 2}\n" + SLIDE, "mine")
    service, errors = _service(tmp_path, name, params, kind)
    assert service is None and len(errors) == 1 and expected in errors[0], errors


def test_without_the_plugin(no_plugin, tmp_path: Path):
    _effect(tmp_path / "effects", SLIDE, "mine")
    service, errors = _service(tmp_path, "mine")
    assert service is None and "install-gl-transitions" in errors[0]


def test_a_shader_of_ones_own(plugin, tmp_path: Path):
    folder = tmp_path / "effects"
    folder.mkdir()
    (folder / "mine.glsl").write_text(
        "vec4 transition(vec2 uv) { return uv.x < level ? getToColor(uv) : getFromColor(uv); }\n", encoding="utf-8")
    (folder / "mine.yaml").write_text("effect: mine\nkind: transition\nshader: mine.glsl\nparams:\n  level: {default: 0.5}\n",
                                      encoding="utf-8")
    service, errors = _service(tmp_path, "mine")
    assert errors == []
    keys = f"transition_duration: 1\ntransition_properties: {{shader: \"{dict(service.properties)['shader']}\", " \
           'progress: "0=0;-1=1", uniforms: ""}'
    clips = [_solid(tmp_path, "red.png", RED), _solid(tmp_path, "blue.png", BLUE)]
    video = _render(_project(tmp_path / "video", clips, keys, "melt/frei0r.gltransition"), tmp_path)
    (middle,) = _frames(video, MIDDLE)
    assert _near(middle[120, 80], BLUE) and _near(middle[120, 240], RED)
