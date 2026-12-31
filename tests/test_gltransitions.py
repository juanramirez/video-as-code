"""`transition: gl` (gltransitions.py): the bundled catalog, its
parameters checked and passed whole, the plugin built and found by melt,
and real renders - which way a wipe goes, and a vec3 parameter arriving."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from video_as_code import gltransitions, probe, reverse, xmlgen, splitrender
from video_as_code.errors import ValidationErrors
from video_as_code.schema import load_and_resolve


@pytest.fixture(scope="session")
def _built_plugin(tmp_path_factory) -> Path:
    """The plugin, built once into a data folder of the tests' own."""
    data = tmp_path_factory.mktemp("xdg_data")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("XDG_DATA_HOME", str(data))
        try:
            gltransitions.install()
        except gltransitions.GlTransitionsError as exc:
            pytest.skip(f"can't build the plugin here: {exc}")
    return data


@pytest.fixture
def plugin(_built_plugin: Path, monkeypatch) -> Path:
    monkeypatch.setenv("XDG_DATA_HOME", str(_built_plugin))
    return gltransitions.install_dir() / gltransitions.PLUGIN


@pytest.fixture
def no_plugin(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "empty"))


def test_catalog_is_whole_and_free():
    catalog = gltransitions.catalog()
    assert len(catalog) == 125
    for name, info in catalog.items():
        assert gltransitions.shader_path(name).is_file(), name
        assert info["license"] in ("MIT", "BSD 2 Clause", "BSD 3 Clause"), name
        for param in info["params"].values():
            assert "default" in param and "type" in param


def _parse(name, params=None):
    errors: list[str] = []
    return gltransitions.parse(name, params, "t", errors), errors


def test_every_parameter_passed_with_the_defaults(plugin):
    service, errors = _parse("fadecolor", {"color": [0, 1, 0]})
    assert errors == []
    props = dict(service.properties)
    assert service.service == "frei0r.gltransition"
    assert props["shader"] == str(gltransitions.shader_path("fadecolor"))
    assert props["progress"] == "0=0;-1=1"
    # no "=" nor ";": MLT would read those as keyframes (gltransition.c)
    assert props["uniforms"] == "color:0,1,0 colorPhase:0.4"


@pytest.mark.parametrize(
    "name, params, expected",
    [
        ("cubee", None, "cube"),
        ("cube", {"perspective": 0.5}, "persp"),
        ("cube", {"persp": 2}, "float 0..1"),
        ("cube", {"persp": "much"}, "float"),
        ("fadecolor", {"color": [1, 0]}, "vec3"),
        ("GridFlip", {"size": [4.5, 4]}, "ivec2"),
        ("BowTieWithParameter", {"reverse": 1}, "bool"),
        ("cube", [0.5], "gl_params"),
    ],
)
def test_wrong_names_and_values_rejected(plugin, name, params, expected):
    service, errors = _parse(name, params)
    assert service is None and len(errors) == 1 and expected in errors[0], errors


def test_without_the_plugin_says_how_to_build_it(no_plugin):
    service, errors = _parse("cube")
    assert service is None and "install-gl-transitions" in errors[0]


def test_installed_only_from_the_current_source(plugin):
    assert gltransitions.installed()
    stamp = plugin.with_name(plugin.name + ".source-sha256")
    good = stamp.read_text()
    try:
        stamp.write_text("an older source\n")
        assert not gltransitions.installed()
    finally:
        stamp.write_text(good)


def test_melt_finds_the_plugin_first(plugin):
    env = probe.melt_env({"FREI0R_PATH": "/theirs"})
    assert env["FREI0R_PATH"] == f"{plugin.parent}:/theirs"


def _scene_project(tmp_path: Path, assets_dir: Path, keys: str) -> Path:
    path = tmp_path / "project.yaml"
    path.write_text(
        f"""
project: {{id: p1, title: T, fps: 25, width: 320, height: 240}}
scenes:
  - scene: s1
    transition: gl
{keys}
    transition_duration: 1.0
    clips:
      - {assets_dir / "photo.png"}
      - {assets_dir / "photo2.png"}
    duration: 4.0
""",
        encoding="utf-8",
    )
    return path


def test_scene_and_import(plugin, tmp_path: Path, assets_dir: Path):
    path = _scene_project(tmp_path, assets_dir, "    gl: cube\n    gl_params: {persp: 0.5}")
    resolved = load_and_resolve(path)
    (t,) = resolved.melt_transitions
    assert t.melt.service == "frei0r.gltransition"

    kdenlive_path = tmp_path / "project.kdenlive"
    xmlgen.write(resolved, kdenlive_path)
    (back,) = reverse.import_kdenlive(kdenlive_path).data["transitions"]
    assert (back["type"], back["gl"], back["gl_params"]) == ("gl", "cube", {"persp": 0.5})


def test_scene_rejects_an_unknown_one(plugin, tmp_path: Path, assets_dir: Path):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_scene_project(tmp_path, assets_dir, "    gl: nope"))
    assert "nope" in str(exc.value)


def _mean_rgb(path: Path, t: float, crop: str) -> tuple[float, float, float]:
    data = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf", f"crop={crop}",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout
    n = len(data) // 3
    return sum(data[0::3]) / n, sum(data[1::3]) / n, sum(data[2::3]) / n


def _render(path: Path, tmp_path: Path) -> Path:
    melt = probe.find_melt()
    if melt is None or shutil.which("ffmpeg") is None:
        pytest.skip("needs melt and ffmpeg")
    kdenlive_path = tmp_path / "project.kdenlive"
    xmlgen.write(load_and_resolve(path), kdenlive_path)
    out = tmp_path / "out.mp4"
    try:
        result = subprocess.run([melt, str(kdenlive_path), "-consumer", f"avformat:{out}"], env=probe.melt_env(),
                                capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        # (melt with GL has hung for good with the GPU busy: fail, rather than hold up the whole suite)
        pytest.fail("melt didn't finish in 300 s")
    if "no EGL context" in result.stderr:
        pytest.skip("no EGL context with GLES 3 here")
    assert result.returncode == 0, result.stderr[-500:]
    return out


def test_wipes_go_the_shaders_way(plugin, tmp_path: Path, assets_dir: Path):
    """wipeLeft brings the second clip in from the right, wipeUp from the
    bottom (gl-transitions' uv is bottom-up, frei0r's pictures top-down:
    gltransition.c flips both ways)."""
    # red -> blue over [1.5, 2.5)s; at 1.8 a third of the way
    out = _render(_scene_project(tmp_path, assets_dir, "    gl: wipeLeft"), tmp_path)
    left, right = _mean_rgb(out, 1.8, "16:240:0:0"), _mean_rgb(out, 1.8, "16:240:304:0")
    assert left[0] > 200 and right[2] > 200, (left, right)

    up = tmp_path / "up"
    up.mkdir()
    out = _render(_scene_project(up, assets_dir, "    gl: wipeUp"), up)
    top, bottom = _mean_rgb(out, 1.8, "320:16:0:0"), _mean_rgb(out, 1.8, "320:16:0:224")
    assert top[0] > 200 and bottom[2] > 200, (top, bottom)


def test_a_vector_parameter_arrives(plugin, tmp_path: Path, assets_dir: Path):
    """fadecolor through green: halfway, the frame is green - only if the
    vec3 reaches the shader (it once didn't, see gltransition.c)."""
    out = _render(_scene_project(tmp_path, assets_dir, "    gl: fadecolor\n    gl_params: {color: [0, 1, 0]}"), tmp_path)
    r, g, b = _mean_rgb(out, 2.0, "320:240:0:0")
    assert g > 200 and r < 60 and b < 60, (r, g, b)


# --- glsl: on a clip (glfilters.py), built with the same install ------------------

from video_as_code import glfilters  # noqa: E402

INVERT = "vec4 effect(vec2 uv) { vec4 c = getColor(uv); return vec4(vec3(1.0) - c.rgb, 1.0); }\n"


def _glsl(name, base: Path, **kw):
    errors: list[str] = []
    return glfilters.parse(name, "c", base, errors), errors


def test_glsl_bundled_and_own(plugin, tmp_path: Path):
    service, errors = _glsl({"shader": "wave", "params": {"amplitude": 0.03}}, tmp_path)
    assert errors == [] and service.service == "frei0r.glfilter"
    props = dict(service.properties)
    assert props["uniforms"] == "amplitude:0.03 frequency:14 speed:2" and props["shader"].endswith("wave.glsl")
    (tmp_path / "mine.glsl").write_text(INVERT, encoding="utf-8")
    service, errors = _glsl({"shader": "mine.glsl", "params": {"amount": 0.5}}, tmp_path)
    assert errors == [] and dict(service.properties)["shader"] == str((tmp_path / "mine.glsl").resolve())


@pytest.mark.parametrize("raw, expected", [
    ("crtt", "crt"), ({"shader": "crt", "params": {"curve": 1}}, "curvature"),
    ({"shader": "crt", "params": {"curvature": 5}}, "float 0..0.6"), ("nowhere.glsl", "nowhere.glsl"), (3, "glsl"),
])
def test_glsl_rejected(plugin, tmp_path: Path, raw, expected):
    service, errors = _glsl(raw, tmp_path)
    assert service is None and expected in " ".join(errors), errors


def test_glsl_without_the_plugin(no_plugin, tmp_path: Path):
    _, errors = _glsl("crt", tmp_path)
    assert "install-gl-transitions" in errors[0]


def _glsl_project(tmp_path: Path, assets_dir: Path, glsl: str) -> Path:
    path = tmp_path / "project.yaml"
    path.write_text(f"""
project: {{id: p1, title: T, fps: 25, width: 320, height: 240}}
bin:
  - {{id: red, path: {assets_dir / "photo.png"}}}
timeline:
  tracks:
    - type: video
      clips:
        - {{clip: red, start: 0, duration: 1, glsl: {glsl}}}
""", encoding="utf-8")
    return path


def test_glsl_imported_back(plugin, tmp_path: Path, assets_dir: Path):
    out = tmp_path / "p.kdenlive"
    xmlgen.write(load_and_resolve(_glsl_project(tmp_path, assets_dir, "{shader: crt, params: {scanlines: 0.6}}")), out)
    clip = reverse.import_kdenlive(out).data["timeline"]["tracks"][0]["clips"][0]
    assert clip["glsl"] == {"shader": "crt", "params": {"scanlines": 0.6}}


def test_glsl_own_shader_renders(plugin, tmp_path: Path, assets_dir: Path):
    (tmp_path / "invert.glsl").write_text(INVERT, encoding="utf-8")
    out = _render(_glsl_project(tmp_path, assets_dir, "invert.glsl"), tmp_path)
    r, g, b = _mean_rgb(out, 0.5, "320:240:0:0")
    assert r < 60 and g > 200 and b > 200, (r, g, b)  # red, inverted: cyan


@pytest.mark.parametrize("name", sorted(glfilters.catalog()))
def test_glsl_bundled_shaders_compile_and_draw(plugin, tmp_path: Path, assets_dir: Path, name: str):
    """Each bundled shader compiles and draws something (a shader that
    doesn't compile comes out black - see glfilter.c)."""
    out = _render(_glsl_project(tmp_path, assets_dir, name), tmp_path)
    r, g, b = _mean_rgb(out, 0.5, "320:240:0:0")
    assert r + g + b > 60, (name, r, g, b)


@pytest.mark.parametrize("folder", ["a=b", "a=b;c", 'q"uote=x'])
def test_glsl_own_shader_in_a_folder_melt_would_read_as_keyframes(plugin, tmp_path: Path, assets_dir: Path, folder):
    """MLT reads a property holding `=` as keyframes: the plugin got no path
    and the clip came out black, the render succeeding."""
    base = tmp_path / folder
    base.mkdir()
    (base / "invert.glsl").write_text(INVERT, encoding="utf-8")
    project = _glsl_project(base, assets_dir, "invert.glsl")
    out = _render(project, tmp_path)
    r, g, b = _mean_rgb(out, 0.5, "320:240:0:0")
    assert r < 60 and g > 200 and b > 200, (r, g, b)
    kdenlive = tmp_path / "p.kdenlive"
    xmlgen.write(load_and_resolve(project), kdenlive)
    clip = reverse.import_kdenlive(kdenlive).data["timeline"]["tracks"][0]["clips"][0]
    assert clip["glsl"] == str((base / "invert.glsl").resolve())
    root = ET.parse(kdenlive).getroot()
    before = splitrender.segment_key(root, tmp_path, [])
    (base / "invert.glsl").write_text(INVERT + "// changed\n", encoding="utf-8")
    assert splitrender.segment_key(root, tmp_path, []) != before  # the shader is one of the files it reads


@pytest.mark.parametrize("source", ["still", "video, trimmed", "still, as melt:"])
def test_glsl_progress_and_time_run_over_the_clip(plugin, tmp_path: Path, source):
    (tmp_path / "p.glsl").write_text("vec4 effect(vec2 uv) { return vec4(progress, time / 4.0, 0.0, 1.0); }\n", encoding="utf-8")
    still = source.startswith("still")
    clip = tmp_path / ("grey.png" if still else "grey.mp4")
    length = ["-frames:v", "1"] if still else ["-t", "8", "-pix_fmt", "yuv420p"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=gray:s=320x240:r=25", *length, str(clip)], check=True)
    keys = "glsl: p.glsl"
    if source.endswith("melt:"):
        shader = tmp_path / "p.glsl"
        keys = f'melt: [{{frei0r.glfilter: {{shader: "{shader}", progress: "0=0;-1=1", uniforms: ""}}}}]'
    path = tmp_path / "project.yaml"
    path.write_text(f"""project: {{id: p1, title: T, fps: 25, width: 320, height: 240}}
bin:
  - {{id: a, path: "{clip}"}}
timeline:
  tracks:
    - type: video
      clips:
        - {{clip: a, start: 1, duration: 2, {keys}{"" if still else ", in: 3"}}}
""", encoding="utf-8")
    out = _render(path, tmp_path)
    for seconds, progress, time in ((1.0, 0.0, 0.0), (2.0, 0.51, 1.0), (2.96, 1.0, 1.96)):
        r, g, _ = _mean_rgb(out, seconds, "320:240:0:0")
        assert abs(r / 255 - progress) < 0.05 and abs(g / 255 * 4 - time) < 0.15, (seconds, r, g)
