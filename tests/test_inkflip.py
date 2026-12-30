"""`transition: ink_flip` (inkflip.py): its keys, the variant drawn from a
seed, and real renders of the shader."""
from __future__ import annotations

from pathlib import Path

import pytest

from video_as_code import gltransitions, inkflip

from test_gltransitions import _built_plugin, no_plugin, plugin  # noqa: F401  (fixtures)


def _parse(raw=None, pair=("a", "b")):
    errors: list[str] = []
    return inkflip.parse(raw or {}, pair, "t", errors), errors


def _uniforms(service) -> dict[str, str]:
    return dict(item.split(":", 1) for item in dict(service.properties)["uniforms"].split())


def test_defaults(plugin):
    service, errors = _parse()
    assert errors == []
    assert service.service == "frei0r.gltransition"
    props = dict(service.properties)
    assert props["shader"] == str(inkflip.SHADER) and inkflip.SHADER.name == "ink_flip.glsl"
    assert props["progress"] == "0=0;-1=1"
    assert "=" not in props["uniforms"] and ";" not in props["uniforms"]
    uniforms = _uniforms(service)
    assert uniforms["direction"] == "1" and uniforms["ink"] == "1" and uniforms["perspective"] == "0.5"
    assert [float(v) for v in uniforms["background"].split(",")] == pytest.approx([238 / 255] * 3)


@pytest.mark.parametrize("index, name", enumerate(("door", "turn", "pass", "dive", "approach")))
def test_each_variant(plugin, index, name):
    service, errors = _parse({"variant": name})
    assert errors == [] and _uniforms(service)["variant"] == str(index)


def test_left_and_values(plugin):
    service, errors = _parse({"direction": "left", "ink": 0, "perspective": 1, "background": "#102030"})
    assert errors == []
    uniforms = _uniforms(service)
    assert (uniforms["direction"], uniforms["ink"], uniforms["perspective"]) == ("-1", "0", "1")
    assert [float(v) for v in uniforms["background"].split(",")] == pytest.approx([16 / 255, 32 / 255, 48 / 255])


def test_draw_is_stable_and_seeded():
    # (a literal: the same in every process, unlike random or hash())
    assert inkflip.draw(inkflip.VARIANTS, 0, ("a", "b")) == inkflip.draw(inkflip.VARIANTS, 0, ("a", "b"))
    assert [inkflip.draw(inkflip.VARIANTS, s, ("a", "b")) for s in range(4)] == ["approach", "pass", "dive", "approach"]
    assert {inkflip.draw(inkflip.VARIANTS, s, ("a", "b")) for s in range(100)} == set(inkflip.VARIANTS)
    assert {inkflip.draw(("door", "turn"), s, ("a", "b")) for s in range(100)} == {"door", "turn"}


def test_a_list_draws_from_it(plugin):
    for seed in range(20):
        service, errors = _parse({"variant": ["pass", "dive"], "seed": seed})
        assert errors == [] and _uniforms(service)["variant"] in ("2", "3")


def test_time_seed_is_one_per_process(plugin):
    assert inkflip.run_seed() == inkflip.run_seed() and 0 <= inkflip.run_seed() < 2**31
    assert _parse({"seed": "time"})[0] == _parse({"seed": "time"})[0]


@pytest.mark.parametrize(
    "raw, expected",
    [
        ({"variant": "spin"}, "approach"),
        ({"variant": []}, "variant"),
        ({"variant": ["door", "spin"]}, "spin"),
        ({"seed": "now"}, "time"),
        ({"seed": 1.5}, "seed"),
        ({"direction": "up"}, "left"),
        ({"ink": 2}, "ink"),
        ({"ink": True}, "ink"),
        ({"perspective": -1}, "perspective"),
        ({"background": "white"}, "#"),
    ],
)
def test_wrong_values(plugin, raw, expected):
    service, errors = _parse(raw)
    assert service is None and len(errors) == 1 and expected in errors[0], errors


def test_without_the_plugin(no_plugin):
    service, errors = _parse()
    assert service is None and "install-gl-transitions" in errors[0] and "ink_flip" in errors[0]


# --- real renders: 320x240, 25 fps; two pictures of 5 s, the overlap 3 s .. 5 s -----

import shutil  # noqa: E402
import subprocess  # noqa: E402

from test_gltransitions import _render  # noqa: E402
from video_as_code.errors import ValidationErrors  # noqa: E402
from video_as_code.i18n import msg  # noqa: E402
from video_as_code.schema import load_and_resolve  # noqa: E402

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
PAPER = np.array([238, 238, 238])


def _picture(path: Path, tint, width: int = 320, mirrored: bool = False) -> Path:
    """A ramp from dark (left) to light (right), tinted, with a darker lower
    half: every tone, and no two sides alike."""
    ramp = np.linspace(0.12, 1.0, width)[None, :, None] * np.ones((240, 1, 1))
    picture = ramp * np.array(tint, dtype=float)[None, None, :]
    picture[120:] *= 0.8
    if mirrored:
        picture = picture[:, ::-1]
    Image.fromarray(picture.astype(np.uint8)).save(path)
    return path


@pytest.fixture
def pictures(tmp_path: Path) -> list[Path]:
    tints = ((255, 215, 205), (205, 220, 255), (210, 255, 210))
    return [_picture(tmp_path / f"p{i}.png", tint) for i, tint in enumerate(tints)]


def _project(folder: Path, clips, keys: str = "", transition: str = "ink_flip", extra: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "project.yaml"
    listed = "".join(f"      - {clip}\n" for clip in clips)
    keys = "".join(f"    {line}\n" for line in keys.splitlines())
    path.write_text(
        f"""
project: {{id: p1, title: T, fps: 25, width: 320, height: 240}}
scenes:
  - scene: s1
    transition: {transition}
{keys}{extra}    clips:
{listed}""",
        encoding="utf-8",
    )
    return path


def _frames(video: Path, *numbers: int) -> list:
    out = []
    for n in numbers:
        data = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select=eq(n\\,{n})", "-frames:v", "1",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True,
        ).stdout
        out.append(np.frombuffer(data, np.uint8).reshape(240, 320, 3).astype(int))
    return out


def _at(progress: float) -> int:
    return round((3 + 2 * progress) * 25)


def _rendered(folder: Path, clips, keys: str = "", **kw) -> Path:
    return _render(_project(folder, clips, keys, **kw), folder)


def _paper(frame) -> float:
    """The share of `frame` that is bare paper."""
    return float((np.abs(frame - PAPER).max(axis=2) < 8).mean())


def test_ends_are_the_clips(plugin, tmp_path: Path, pictures):
    plain = _rendered(tmp_path / "plain", pictures[:2], transition="none")
    inked = _rendered(tmp_path / "inked", pictures[:2], "variant: turn")
    first, second = _frames(plain, 10, len(pictures) * 0 + 100)
    for n, wanted in ((_at(0) - 5, first), (_at(0), first), (_at(1), second), (_at(1) + 5, second)):
        (got,) = _frames(inked, n)
        assert np.abs(got - wanted).mean() < 2, n


@pytest.mark.parametrize("keys, colour", [("variant: turn", PAPER), ("variant: turn\nbackground: \"#102030\"", (16, 32, 48))])
def test_middle_is_on_paper(plugin, tmp_path: Path, pictures, keys, colour):
    (frame,) = _frames(_rendered(tmp_path, pictures[:2], keys), _at(0.25))
    for corner in (frame[:8, :8], frame[:8, -8:]):
        assert np.abs(corner.reshape(-1, 3).mean(axis=0) - colour).max() < 6


def test_light_goes_first(plugin, tmp_path: Path, pictures):
    (inked,) = _frames(_rendered(tmp_path / "ink", pictures[:2], "variant: turn"), _at(0.2))
    (whole,) = _frames(_rendered(tmp_path / "clean", pictures[:2], "variant: turn\nink: 0"), _at(0.2))
    card = np.abs(whole - PAPER).max(axis=2) > 20  # where the card is
    columns = np.flatnonzero(card[120])
    third = len(columns) // 3
    dark, light = columns[:third], columns[-third:]
    assert _paper(inked[80:160, light]) > 2 * _paper(inked[80:160, dark])
    assert _paper(inked[80:160, dark]) < 0.3
    # (ink 0: the whole card, both ends)
    assert _paper(whole[80:160, dark]) < 0.05 and _paper(whole[80:160, light]) < 0.2


def test_left_is_right_mirrored(plugin, tmp_path: Path):
    plain = [_picture(tmp_path / f"a{i}.png", t) for i, t in enumerate(((255, 215, 205), (205, 220, 255)))]
    flipped = [_picture(tmp_path / f"b{i}.png", t, mirrored=True) for i, t in enumerate(((255, 215, 205), (205, 220, 255)))]
    right = _rendered(tmp_path / "right", plain, "variant: turn")
    left = _rendered(tmp_path / "left", flipped, "variant: turn\ndirection: left")
    for r, l in zip(_frames(right, _at(0.25), _at(0.75)), _frames(left, _at(0.25), _at(0.75))):
        assert np.abs(r - l[:, ::-1]).mean() < 4


def test_every_overlap_goes_forward(plugin, tmp_path: Path, pictures):
    video = _rendered(tmp_path, pictures, "variant: turn\nink: 0")
    # p0 0..5, p1 3..10, p2 8..13: the second overlap is 8..10
    (second,), (third,) = _frames(video, 150), _frames(video, 300)
    early, late = _frames(video, round(8.16 * 25), round(9.84 * 25))
    centre = (slice(60, 180), slice(80, 240))
    assert np.abs(early[centre] - second[centre]).mean() < np.abs(early[centre] - third[centre]).mean()
    assert np.abs(late[centre] - third[centre]).mean() < np.abs(late[centre] - second[centre]).mean()


def test_a_transparent_area_shows_the_paper(plugin, tmp_path: Path, pictures):
    holed = tmp_path / "holed.png"
    rgba = np.array(Image.open(pictures[0]).convert("RGBA"))
    rgba[:, :80, 3] = 0
    Image.fromarray(rgba).save(holed)
    video = _rendered(tmp_path, [holed, pictures[1]], "variant: turn")
    before, middle = _frames(video, 25, _at(0.04))
    assert before[:, :60].mean() < 8  # (black under it, as it always was)
    # in motion the card shows no black there, only paper
    assert middle[60:180, 20:60].min() > 200


def test_pacing_is_the_time_a_picture_holds_whole(plugin, tmp_path: Path, pictures):
    resolved = load_and_resolve(_project(tmp_path, pictures, extra="    pacing: energetic\n"))
    assert resolved.total_frames == 38 * 3 + 50 * 2  # (1.5 s is 37.5 frames: whole ones)
    assert len(resolved.melt_transitions) == 2


def test_clip_too_short(plugin, tmp_path: Path, pictures):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_project(tmp_path, pictures, extra="    duration: 4\n"))
    text = str(exc.value)
    assert "p1" in text and "2.67" in text and "ink_flip" in text


def test_not_for_sound(plugin, tmp_path: Path, assets_dir: Path):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_project(tmp_path, [assets_dir / "tone.mp3"] * 2))
    wanted = msg("validation.scene_transition_needs_video", ctx="scenes[0](s1)", transition="ink_flip")
    assert wanted in str(exc.value)


def test_door_shows_its_back_on_one_side(plugin, tmp_path: Path, pictures):
    two = np.zeros((240, 320, 3), np.uint8)
    two[:, :160, 0], two[:, 160:, 2] = 255, 255  # red left, blue right
    sided = tmp_path / "sided.png"
    Image.fromarray(two).save(sided)
    (frame,) = _frames(_rendered(tmp_path, [sided, pictures[1]], "variant: door\nink: 0"), _at(0.45))
    red = (frame[..., 0] > 180) & (frame[..., 1] < 60) & (frame[..., 2] < 60)
    blue = (frame[..., 2] > 180) & (frame[..., 0] < 60) & (frame[..., 1] < 60)
    assert red.sum() > 500 and blue.sum() > 500
    assert np.flatnonzero((red | blue).any(axis=0))[0] > 150  # all of it right of the middle
    assert np.flatnonzero(blue.any(axis=0)).mean() < np.flatnonzero(red.any(axis=0)).mean()


def test_the_five_movements_differ(plugin, tmp_path: Path, pictures):
    shots = {
        name: _frames(_rendered(tmp_path / name, pictures[:2], f"variant: {name}\nink: 0"), _at(0.3), _at(0.55), _at(0.7))
        for name in inkflip.VARIANTS
    }
    for i, a in enumerate(inkflip.VARIANTS):
        for b in inkflip.VARIANTS[i + 1 :]:
            assert max(np.abs(x - y).mean() for x, y in zip(shots[a], shots[b])) > 8, (a, b)


# --- parts:, transitions:, presets: and import --------------------------------------

import re  # noqa: E402
import xml.etree.ElementTree as ET  # noqa: E402

import yaml  # noqa: E402

from video_as_code import reverse, xmlgen  # noqa: E402


def test_import_back(plugin, tmp_path: Path, pictures):
    resolved = load_and_resolve(_project(tmp_path, pictures[:2], "variant: dive\ndirection: left\nink: 0.5"))
    kdenlive = tmp_path / "p.kdenlive"
    xmlgen.write(resolved, kdenlive)
    (back,) = reverse.import_kdenlive(kdenlive).data["transitions"]
    assert {k: v for k, v in back.items() if k not in ("track_a", "track_b", "start", "end")} == {
        "type": "ink_flip", "variant": "dive", "direction": "left", "ink": 0.5}
    again = inkflip.parse(back, ("x", "y"), "t", [])
    assert again == resolved.melt_transitions[0].melt


def test_import_back_keeps_a_drawn_variant_and_a_background(plugin, tmp_path: Path, pictures):
    resolved = load_and_resolve(_project(tmp_path, pictures[:2], 'background: "#102030"'))
    kdenlive = tmp_path / "p.kdenlive"
    xmlgen.write(resolved, kdenlive)
    (back,) = reverse.import_kdenlive(kdenlive).data["transitions"]
    assert back["variant"] in inkflip.VARIANTS and back["background"] == "#102030"
    assert inkflip.parse(back, ("x", "y"), "t", []) == resolved.melt_transitions[0].melt


def _parts(tmp_path: Path, pictures, entry: str) -> Path:
    head = "project: {id: trip, title: Trip, fps: 25, width: 320, height: 240}\n"
    for name, picture in zip(("a", "b"), pictures):
        (tmp_path / f"{name}.yaml").write_text(f"scenes:\n  - duration: 4\n    clips: [{picture}]\n", encoding="utf-8")
    main = tmp_path / "trip.yaml"
    main.write_text(f"{head}parts:\n  - a.yaml\n  - {entry}\n", encoding="utf-8")
    return main


def test_between_parts(plugin, tmp_path: Path, pictures):
    resolved = load_and_resolve(_parts(tmp_path, pictures, "{file: b.yaml, transition: ink_flip, variant: dive}"))
    (t,) = resolved.melt_transitions
    assert t.end_frame - t.start_frame + 1 == pytest.approx(50, abs=1)
    assert "variant:3" in dict(t.melt.properties)["uniforms"]
    kdenlive = tmp_path / "trip.kdenlive"
    xmlgen.write(resolved, kdenlive)
    entries = reverse.import_kdenlive(kdenlive).data["parts"]
    assert (entries[1]["transition"], entries[1]["variant"]) == ("ink_flip", "dive")


def test_in_presets(plugin, tmp_path: Path, pictures):
    path = _project(tmp_path, pictures[:2], transition="none")
    text = path.read_text().replace("    transition: none\n", "    use: page\n")
    path.write_text("presets:\n  page: {transition: ink_flip, variant: approach}\n" + text, encoding="utf-8")
    (t,) = load_and_resolve(path).melt_transitions
    assert "variant:4" in dict(t.melt.properties)["uniforms"]


def test_an_imported_project_keeps_its_long_stills(plugin, tmp_path: Path, pictures):
    first = load_and_resolve(_project(tmp_path, pictures, "variant: turn"))
    kdenlive = tmp_path / "p.kdenlive"
    xmlgen.write(first, kdenlive)
    again = tmp_path / "again.yaml"
    again.write_text(yaml.safe_dump(reverse.import_kdenlive(kdenlive).data), encoding="utf-8")
    rebuilt = tmp_path / "again.kdenlive"
    xmlgen.write(load_and_resolve(again), rebuilt)

    def cut(path):  # entries longer than their producer: what MLT would shorten
        root = ET.parse(path).getroot()
        lengths = {e.get("id"): int(e.findtext("property[@name='length']") or 0) for e in root if e.tag in ("chain", "producer")}
        return [(e.get("producer"), e.get("out")) for p in root.findall("playlist") if p.get("id") != "main_bin"
                for e in p.findall("entry") if 0 < lengths.get(e.get("producer"), 0) <= int(e.get("out"))]

    assert cut(kdenlive) == [] and cut(rebuilt) == []


# --- seed: time, said -------------------------------------------------------------------

from video_as_code import cli  # noqa: E402


def _build(path: Path, capsys, monkeypatch) -> tuple[str, str]:
    """(what `build` said, the uniforms it wrote), in a process of its own."""
    monkeypatch.setattr(inkflip, "_time_seed_taken", False)
    inkflip.run_seed.cache_clear()
    assert cli.main(["build", str(path)]) == 0
    out = capsys.readouterr()
    root = ET.parse(path.with_suffix(".kdenlive")).getroot()
    return out.out + out.err, " | ".join(p.text for p in root.iter("property") if p.get("name") == "uniforms")


def test_build_says_the_seed(plugin, tmp_path: Path, pictures, capsys, monkeypatch):
    path = _project(tmp_path, pictures, "seed: time")
    said, drawn = _build(path, capsys, monkeypatch)
    seed = re.search(r"seed: (\d+)", said).group(1)
    path.write_text(path.read_text().replace("seed: time", f"seed: {seed}"), encoding="utf-8")
    said, again = _build(path, capsys, monkeypatch)
    assert again == drawn and "seed:" not in said


def test_the_example(plugin):
    resolved = load_and_resolve(Path(__file__).resolve().parent.parent / "examples" / "ink-flip" / "project.yaml")
    drawn = [_uniforms(t.melt)["variant"] for t in resolved.melt_transitions]
    assert drawn == ["0", "1", "2", "3", "4"]  # one of each movement


def test_one_scene_after_another(plugin, tmp_path: Path, pictures):
    path = _project(tmp_path, pictures, "variant: turn")
    text = path.read_text(encoding="utf-8")
    path.write_text(text + text[text.index("scenes:\n") + len("scenes:\n"):], encoding="utf-8")
    resolved = load_and_resolve(path)  # (the second starts where the first ends)
    assert len(resolved.melt_transitions) == 4


@pytest.mark.parametrize("fps", [25, 29.97, 23.976])
@pytest.mark.parametrize("timing", ["pacing: energetic", "pacing: normal", "duration: 2.8\n    transition_duration: 0.7"])
def test_lengths_that_fall_between_frames_do_not_collide(plugin, tmp_path: Path, pictures, fps, timing):
    names = ", ".join(str(p) for p in pictures)
    scene = f"  - transition: ink_flip\n    {timing}\n    clips: [{names}]\n"
    path = tmp_path / "p.yaml"
    path.write_text(f"project: {{id: p, title: T, fps: {fps}, width: 320, height: 240}}\nscenes:\n{scene * 6}", encoding="utf-8")
    xmlgen.write(load_and_resolve(path), tmp_path / "p.kdenlive")


def test_door_lands_at_the_last_moment(plugin, tmp_path: Path, pictures):
    """As in the reference: the next sheet waits small, left of the middle,
    and only fills the frame in the last few frames."""
    video = _rendered(tmp_path, pictures[:2], "variant: door\nink: 0")
    for progress, tall, middle in ((0.8, 0.52, -0.43), (0.9, 0.52, -0.34), (0.95, 0.58, -0.24)):
        # (the frame at or just before it: the landing moves fast)
        (frame,) = _frames(video, 75 + int(progress * 49))
        sheet = np.abs(frame - PAPER).max(axis=2) > 20
        rows, columns = np.flatnonzero(sheet.sum(axis=1) > 3), np.flatnonzero(sheet.sum(axis=0) > 3)
        # (the height as a share of the frame's; the middle, -1 to 1 across it)
        assert abs((rows[-1] - rows[0]) / 240 - tall) < 0.08, progress
        assert abs((columns[0] + columns[-1]) / 320 - 1 - middle) < 0.1, progress


def test_door_inks_the_next_sheet_until_the_end(plugin, tmp_path: Path, pictures):
    """As in the reference: still torn late on, the dark tones more than the rest."""
    video = _rendered(tmp_path, pictures[:2], "variant: door")

    def bare(progress: float, columns: slice) -> float:
        (frame,) = _frames(video, 75 + int(progress * 49))
        # (well inside the sheet, which at 0.9 is left of the middle)
        return _paper(frame[62:168, columns])

    assert bare(0.8, slice(35, 165)) > 0.45
    assert 0.12 < bare(0.9, slice(35, 180)) < 0.5
    # the picture's left is its dark side
    assert bare(0.9, slice(35, 90)) > bare(0.9, slice(120, 175)) + 0.08
    assert bare(0.95, slice(35, 90)) > 0.15


def test_door_brings_the_next_sheet_round_the_same_edge(plugin, tmp_path: Path):
    """As in the reference: the two pictures are neighbouring faces of one box -
    they meet on an edge in the middle of the frame, both receding from it, and
    the next one comes round from behind."""
    paths = []
    for name, colour in (("red", (255, 0, 0)), ("blue", (0, 0, 255))):
        paths.append(tmp_path / f"{name}.png")
        Image.new("RGB", (320, 240), colour).save(paths[-1])
    (frame,) = _frames(_rendered(tmp_path, paths, "variant: door\nink: 0"), _at(0.7))
    red = (frame[..., 0] > 180) & (frame[..., 2] < 60)
    blue = (frame[..., 2] > 180) & (frame[..., 0] < 60)
    assert red.sum() > 500 and blue.sum() > 1000
    red_columns, blue_columns = np.flatnonzero(red.any(axis=0)), np.flatnonzero(blue.any(axis=0))
    edge = blue_columns[-1]
    assert abs(red_columns[0] - edge) <= 4 and abs(edge - 160) < 10
    far, near = blue[:, blue_columns[0] + 8], blue[:, edge - 8]
    assert far.sum() < 0.95 * near.sum() and np.flatnonzero(far)[0] < np.flatnonzero(near)[0]


def test_door_brings_the_dark_tones_last(plugin, tmp_path: Path):
    """As in the reference: the dark tones are not on the sheet that turns with
    the box. They come late, on their own, turning into view in the middle of
    the frame and growing until they fit."""
    paths = []
    for name, colour in (("tan", (200, 130, 90)), ("black", (0, 0, 0))):
        paths.append(tmp_path / f"{name}.png")
        Image.new("RGB", (320, 240), colour).save(paths[-1])
    video = _rendered(tmp_path, paths, "variant: door")

    def dark(progress: float):
        (frame,) = _frames(video, _at(progress))
        return np.flatnonzero((frame.max(axis=2) < 60).sum(axis=0) > 5)

    assert len(dark(0.72)) == 0
    early, late = dark(0.87), dark(0.95)
    assert 30 < len(early) < 140 and abs((early[0] + early[-1]) / 2 - 160) < 20
    assert len(late) > len(early) + 40


def test_door_does_not_show_the_next_sheet_early(plugin, tmp_path: Path, pictures):
    """As in the reference: left of the middle there is nothing of the next
    picture while the card still swings, and it then comes in little by little."""
    video = _rendered(tmp_path, pictures[:2], "variant: door")

    def inked(progress: float) -> float:
        (frame,) = _frames(video, _at(progress))
        return 1 - _paper(frame[:170, :150])

    assert inked(0.52) < 0.01 and inked(0.56) < 0.01
    assert inked(0.74) > 0.05


def test_the_next_sheet_comes_from_the_front(plugin, tmp_path: Path):
    """As in the reference: the sheet that backed off is passed by the next one,
    huge at first - covering it all - and settling into the frame."""
    paths = []
    for name, colour in (("red", (255, 0, 0)), ("blue", (0, 0, 255))):
        paths.append(tmp_path / f"{name}.png")
        Image.new("RGB", (320, 240), colour).save(paths[-1])
    video = _rendered(tmp_path, paths, "variant: approach\nink: 0")

    def blue(progress: float) -> float:
        (frame,) = _frames(video, 75 + round(progress * 49))
        return float(((frame[..., 2] > 180) & (frame[..., 0] < 60)).mean())

    for progress in (0.6, 0.7, 0.8):
        assert blue(progress) > 0.9, progress
    # it isn't there before the middle of the transition
    assert blue(0.47) < 0.02
