"""The compiler (fx/glsl.py) and the adapter (fx.service): what a definition
draws, through melt and the plugins."""
from __future__ import annotations

import subprocess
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


# --- masks, displacement, colour, perspective, edges ------------------------

def _to(keys: str) -> str:
    """`to` over `from`, the upper layer with `keys`."""
    return f"layers:\n  - source: from\n  - source: to\n    {keys}\n"


@pytest.mark.parametrize("mask, shown, hidden", [
    ("{circle: {radius: 60}}", [(120, 160), (120, 210)], [(10, 10), (120, 230)]),
    ("{circle: {radius: 30, center: [100, 0]}}", [(120, 260)], [(120, 160)]),
    ("{circle: {radius: 60, invert: true}}", [(10, 10)], [(120, 160)]),
    ("{rect: {width: 100, height: 60, x: 50}}", [(120, 210), (145, 255)], [(120, 155), (155, 210), (120, 265)]),
    ("{gradient: {position: 0.25}}", [(120, 40)], [(120, 100), (10, 310)]),
    ("{gradient: {angle: 90, position: 0.25}}", [(30, 300)], [(90, 10)]),
])
def test_masks(plugin, tmp_path: Path, mask, shown, hidden):
    (frame,) = _run(tmp_path, _to(f"mask: {mask}"), (MIDDLE,))
    for at in shown:
        assert _near(frame[at], BLUE), at
    for at in hidden:
        assert _near(frame[at], RED), at


def test_a_soft_mask_blends_inwards(plugin, tmp_path: Path):
    (frame,) = _run(tmp_path, _to("mask: {circle: {radius: 60, softness: 40}}"), (MIDDLE,))
    assert _near(frame[120, 160], BLUE) and _near(frame[120, 225], RED)
    assert 60 < frame[120, 200, 0] < 200 and 60 < frame[120, 200, 2] < 200


@pytest.mark.parametrize("keys", ['mask: {circle: {radius: "sqrt(p - 2)"}}', 'opacity: "sqrt(p - 2)"',
                                  'color: {brightness: "1 / (p - p)"}'])
def test_a_layer_with_a_value_that_is_no_number_is_not_drawn(plugin, tmp_path: Path, keys):
    (frame,) = _run(tmp_path, _to(keys), (MIDDLE,))
    assert _near(frame[120, 160], RED) and _near(frame[10, 10], RED)


def _halves(folder: Path, name: str, first, second, vertical: bool = False) -> Path:
    """Two flat halves: left and right, or (vertical) top and bottom."""
    path = _solid(folder, name, first)
    picture = Image.open(path)
    picture.paste(second, (0, 120, 320, 240) if vertical else (160, 0, 320, 240))
    picture.save(path)
    return path


def test_a_luma_mask_shows_the_dark_parts(plugin, tmp_path: Path):
    clips = [_solid(tmp_path, "red.png", RED), _halves(tmp_path, "h.png", (255, 255, 255), (0, 0, 0), vertical=True)]
    (frame,) = _run(tmp_path, _to("mask: {luma: {below: 0.5}}"), (MIDDLE,), clips=clips)
    assert _near(frame[60, 160], RED) and _near(frame[180, 160], (0, 0, 0))


@pytest.mark.parametrize("keys, rgb", [
    ("color: {saturation: 0}", (76, 76, 76)), ("color: {brightness: 0.5}", (255, 128, 128)),
    ("color: {contrast: 0}", (128, 128, 128)),
])
def test_colour(plugin, tmp_path: Path, keys, rgb):
    (frame,) = _run(tmp_path, f"layers:\n  - source: from\n    {keys}\n", (MIDDLE,))
    assert _near(frame[120, 160], rgb)


def test_noise_displaces_the_same_way_every_time(plugin, tmp_path: Path, pictures):
    body = "layers:\n  - source: from\n    displace: {map: {noise: {scale: 4, seed: 3}}, amount: 30}\n"
    (first,) = _run(tmp_path / "a", body, (MIDDLE,), clips=pictures[:2])
    (again,) = _run(tmp_path / "b", body, (MIDDLE,), clips=pictures[:2])
    (still,) = _run(tmp_path / "c", "layers:\n  - source: from\n", (MIDDLE,), clips=pictures[:2])
    assert (first == again).all() and np.abs(first - still).mean() > 3
    # a displaced layer clamps at its edges: no black border
    assert first[:4].mean() > 20 and first[-4:].mean() > 20


@pytest.mark.parametrize("edge, rgb", [("transparent", (0, 0, 0)), ("clamp", (255, 255, 255)),
                                       ("mirror", (90, 90, 90)), ("repeat", (90, 90, 90))])
def test_edges(plugin, tmp_path: Path, edge, rgb):
    half = _halves(tmp_path, "h.png", (255, 255, 255), (90, 90, 90))
    body = f"layers:\n  - source: from\n    transform: {{scale: 0.25}}\n    edge: {edge}\n"
    (frame,) = _run(tmp_path, body, (MIDDLE,), clips=[half, half])
    assert _near(frame[120, 10], rgb), frame[120, 10]


def _height(frame, column: int) -> int:
    return int((frame[:, column, 2] > 128).sum())


def test_yaw_moves_the_right_edge_away(plugin, tmp_path: Path):
    (frame,) = _run(tmp_path, "layers:\n  - source: to\n    transform: {yaw: 45}\n", (MIDDLE,))
    assert _near(frame[5, 5], (0, 0, 0)) and _near(frame[5, 314], (0, 0, 0)) and _near(frame[120, 160], BLUE)
    assert _height(frame, 40) > _height(frame, 240) + 30


def test_pitch_moves_the_top_edge_away(plugin, tmp_path: Path):
    (frame,) = _run(tmp_path, "layers:\n  - source: to\n    transform: {pitch: 45}\n", (MIDDLE,))
    top, bottom = (frame[60, :, 2] > 128).sum(), (frame[180, :, 2] > 128).sum()
    assert bottom > top + 30


def test_a_circle_is_round_on_a_portrait_canvas(plugin, tmp_path: Path):
    clips = [tmp_path / "a.png", tmp_path / "b.png"]
    for path, rgb in zip(clips, (RED, BLUE)):
        Image.new("RGB", (240, 320), rgb).save(path)
    effect = _effect(tmp_path, _to("mask: {circle: {radius: 60}}"))
    shader = glsl.write(glsl.compile(effect, width=240, height=320, fps=25, duration=1.0, params={}), tmp_path)
    keys = f'transition_duration: 1\ntransition_properties: {{shader: "{shader}", progress: "0=0;-1=1", uniforms: ""}}'
    project = _project(tmp_path / "video", clips, keys, "melt/frei0r.gltransition")
    project.write_text(project.read_text().replace("width: 320, height: 240", "width: 240, height: 320"))
    video = _render(project, tmp_path)
    data = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select=eq(n\\,{MIDDLE})", "-frames:v", "1",
                           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    frame = np.frombuffer(data, np.uint8).reshape(320, 240, 3).astype(int)
    across, down = (frame[160, :, 2] > 128).sum(), (frame[:, 120, 2] > 128).sum()
    assert abs(across - 120) <= 3 and abs(down - 120) <= 3 and abs(across - down) <= 2


# --- masks and displacement maps made from images ----------------------------

def _ramp(folder: Path) -> None:
    """Black on the left to white on the right, at a size that isn't the canvas's."""
    folder.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.tile(np.linspace(0, 255, 101).astype(np.uint8), (30, 1))).save(folder / "ramp map.png")


def _through_the_adapter(base: Path, body: str, clips):
    effects = base / "effects"
    _ramp(effects)
    (effects / "mine.yaml").write_text(f"effect: mine\nkind: transition\n{body}", encoding="utf-8")
    service, errors = _service(base, "mine")
    assert errors == []
    props = "".join(f"{k}: '{v}', " for k, v in service.properties)
    keys = f"transition_duration: 1\ntransition_properties: {{{props}}}"
    out = base.parent / "render"  # (melt takes an argument with `=` for a property)
    out.mkdir(exist_ok=True)
    video = _render(_project(base / "video", clips, keys, "melt/frei0r.gltransition"), out)
    (middle,) = _frames(video, MIDDLE)
    return service, middle


@pytest.mark.parametrize("folder", ["plain", "with spaces and a=b"])
def test_an_image_mask(plugin, tmp_path: Path, folder):
    clips = [_solid(tmp_path, "red.png", RED), _solid(tmp_path, "blue.png", BLUE)]
    service, frame = _through_the_adapter(tmp_path / folder, _to('mask: {image: {file: "ramp map.png", below: 0.5}}'), clips)
    assert _near(frame[120, 40], BLUE) and _near(frame[120, 280], RED)
    pgm = gltransitions.unliteral(dict(service.properties)["image0"])
    assert Path(pgm).parent == tmp_path / folder / ".effects" and pgm.endswith(".pgm")


def test_an_image_displacement_map(plugin, tmp_path: Path):
    # white up to x=80; the map is grey 0..255 across, so x is sampled at x + (x / 320 - 0.5) * 100:
    # the step, at 80 unmoved, shows where that is 80 - at x=99
    clip = _solid(tmp_path, "step.png", (90, 90, 90))
    picture = Image.open(clip)
    picture.paste((255, 255, 255), (0, 0, 80, 240))
    picture.save(clip)
    body = 'layers:\n  - source: from\n    displace: {map: {image: "ramp map.png"}, amount: 50}\n'
    _, frame = _through_the_adapter(tmp_path / "a", body, [clip, clip])
    edge = int(np.argmax(frame[120, :, 0] < 170))
    assert 94 <= edge <= 104, edge


def test_a_file_that_is_no_image(plugin, tmp_path: Path):
    (tmp_path / "effects").mkdir()
    (tmp_path / "effects" / "bad.png").write_text("not a picture")
    (tmp_path / "effects" / "mine.yaml").write_text(
        "effect: mine\nkind: transition\nlayers:\n  - source: from\n    mask: {image: {file: bad.png, below: 1}}\n")
    service, errors = _service(tmp_path, "mine")
    assert service is None and len(errors) == 1 and "bad.png" in errors[0]


def test_a_third_image_is_refused(tmp_path: Path):
    for n in "abc":
        (tmp_path / f"{n}.png").write_bytes(b"x")
    layers = "".join(f"  - source: from\n    mask: {{image: {{file: {n}.png, below: 1}}}}\n" for n in "abac")
    (tmp_path / "t.yaml").write_text("effect: t\nkind: transition\nlayers:\n" + layers)
    errors: list[str] = []
    assert definition.load(tmp_path / "t.yaml", errors) is None
    assert len(errors) == 1 and "t.yaml:10" in errors[0] and "c.png" in errors[0], errors


def test_two_minuses_still_draw(plugin, tmp_path: Path):
    (middle,) = _run(tmp_path, 'layers:\n  - source: from\n    transform: {x: "- -0"}\n', (MIDDLE,))
    assert _near(middle[120, 160], RED)


@pytest.mark.parametrize("folder", ["100% real", "a%d b%s"])
def test_an_image_mask_from_a_folder_with_a_percent_sign(plugin, tmp_path: Path, folder):
    clips = [_solid(tmp_path, "red.png", RED), _solid(tmp_path, "blue.png", BLUE)]
    _, frame = _through_the_adapter(tmp_path / folder, _to('mask: {image: {file: "ramp map.png", below: 0.5}}'), clips)
    assert _near(frame[120, 40], BLUE) and _near(frame[120, 280], RED)
