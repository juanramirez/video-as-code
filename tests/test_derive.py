"""`derive:` bin clips (models.DeriveSpec, derive.py)."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from video_as_code import derive
from video_as_code.models import DeriveSpec
from video_as_code.errors import ValidationErrors
from video_as_code.schema import load_and_resolve, load_yaml

ALBUM = "{album: 'https://photos.app.goo.gl/x'}"


def _project(tmp_path: Path, bin_entries: list[str], sources: str = ALBUM, clips: str = "") -> Path:
    bin_lines = "\n".join(f"  - {entry}" for entry in bin_entries)
    path = tmp_path / "project.yaml"
    path.write_text(
        f"""
project: {{id: p1, title: T, fps: 25, width: 320, height: 240, sources: {sources}}}
bin:
{bin_lines}
timeline:
  tracks:
    - type: video
      clips: [{clips}]
""",
        encoding="utf-8",
    )
    return path


def _bin(path: Path) -> dict:
    return {c.id: c for c in load_yaml(path).bin}


# --- parsing ----------------------------------------------------------------


def test_derive_output_goes_to_the_derived_cache(tmp_path: Path):
    clips = _bin(_project(tmp_path, ["{id: cut, derive: {source: VID_1.mp4, trim: [1, 2]}}"]))
    spec, path = clips["cut"].derive, clips["cut"].path
    assert (spec.source, spec.trim) == ("VID_1.mp4", (1.0, 2.0))
    assert path.parent == tmp_path / "assets" / ".derived"
    assert path.name.startswith("cut-") and path.suffix == ".mp4"


@pytest.mark.parametrize(
    "derive, suffix",
    [
        ("{path: a.gif, reverse: true}", ".gif"),
        ("{path: a.jpg, crop: {x: 0, y: 0, w: 10, h: 10}}", ".png"),
        ("{path: a.mp3, volume: 2}", ".m4a"),
        ("{path: a.mov, fps: 30}", ".mp4"),
    ],
)
def test_derive_output_kind_follows_the_input(tmp_path: Path, derive: str, suffix: str):
    assert _bin(_project(tmp_path, [f"{{id: d, derive: {derive}}}"]))["d"].path.suffix == suffix


def test_derive_spec_change_changes_the_output_name(tmp_path: Path):
    first = _bin(_project(tmp_path, ["{id: d, derive: {path: a.mp4, trim: [1, 2]}}"]))["d"].path
    same = _bin(_project(tmp_path, ["{id: d, derive: {path: a.mp4, trim: [1, 2]}}"]))["d"].path
    other = _bin(_project(tmp_path, ["{id: d, derive: {path: a.mp4, trim: [1, 3]}}"]))["d"].path
    assert first == same and first != other


def test_derive_from_another_clip_follows_it(tmp_path: Path):
    entries = [
        "{id: loud, derive: {clip: cut, volume: 2}}",  # declared before its input
        "{id: cut, derive: {path: a.mp4, trim: [1, 2]}}",
    ]
    clips = _bin(_project(tmp_path, entries))
    assert clips["loud"].derive.clip == "cut"
    # editing the upstream derive renames (and so regenerates) the downstream one too
    entries[1] = "{id: cut, derive: {path: a.mp4, trim: [1, 3]}}"
    assert _bin(_project(tmp_path, entries))["loud"].path != clips["loud"].path


@pytest.mark.parametrize(
    "entries, needle",
    [
        (["{id: d, path: a.mp4, derive: {path: a.mp4, fps: 30}}"], "derive"),
        (["{id: d, derive: [a.mp4]}"], "derive"),
        (["{id: d, derive: {path: a.mp4, fps: 30, speed: 2}}"], "speed"),
        (["{id: d, derive: {fps: 30}}"], "exactly one input"),
        (["{id: d, derive: {path: a.mp4, clip: x, fps: 30}}"], "exactly one input"),
        (["{id: d, derive: {path: a.mp4, trim: [3, 2]}}"], "derive.trim"),
        (["{id: d, derive: {path: a.mp4, trim: 3}}"], "derive.trim"),
        (["{id: d, derive: {path: a.mp4, crop: {x: 0, y: 0, w: 0, h: 10}}}"], "derive.crop"),
        (["{id: d, derive: {path: a.mp4, scale: [-1, -1]}}"], "derive.scale"),
        (["{id: d, derive: {path: a.mp4, fps: 0}}"], "derive.fps"),
        (["{id: d, derive: {path: a.mp4, reverse: maybe}}"], "derive.reverse"),
        (["{id: d, derive: {path: a.mp4, intra: 1}}"], "derive.intra"),
        (["{id: d, derive: {path: a.mp4, fps: 30, interpolate: yes please}}"], "derive.interpolate"),
        (["{id: d, derive: {path: a.mp4, trim: [0, 1], interpolate: true}}"], "derive.fps"),
        (["{id: d, derive: {path: a.mp4, volume: -1}}"], "derive.volume"),
        (["{id: d, derive: {path: a.mp4, rotate: 45}}"], "derive.rotate"),
        (["{id: d, derive: {path: a.mp4, rotate: -90}}"], "derive.rotate"),
        (["{id: d, derive: {path: a.mp4, rotate: true}}"], "derive.rotate"),
        (["{id: d, derive: {path: a.mp4, devignette: 1}}"], "derive.devignette"),
        (["{id: d, derive: {path: a.mp4, devignette: 0}}"], "derive.devignette"),
        (["{id: d, derive: {path: a.mp4, devignette: true}}"], "derive.devignette"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [0, 10]}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [16, 9], background: white}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: [16, 9]}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [16, 9], background: black, margin: 2}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [16, 9], margin: 5}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [16, 9], radius: 2.5}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [16, 9], shadow: 1}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, fit: {size: [16, 9], dim: 0.2, lighten: 0.2}}}"], "derive.fit"),
        (["{id: d, derive: {path: a.mp4, vignette: 1}}"], "derive.vignette"),
        (["{id: d, derive: {path: a.mp4, feather: 0}}"], "derive.feather"),
        (["{id: d, derive: {path: a.mp4, feather: 2.5}}"], "derive.feather"),
        (["{id: d, derive: {path: a.mp4, cut: [[2, 1]]}}"], "derive.cut"),
        (["{id: d, derive: {path: a.mp4, cut: [[3, 4], [1, 2]]}}"], "derive.cut"),
        (["{id: d, derive: {path: a.mp4, cut: [1, 2]}}"], "derive.cut"),
        (["{id: d, derive: {path: a.mp4}}"], "no operation"),
        (["{id: d, derive: {clip: nope, fps: 30}}"], "nope"),
        (["{id: t, type: title, text: Hi}", "{id: d, derive: {clip: t, fps: 30}}"], "title"),
        (["{id: a, derive: {clip: b, fps: 30}}", "{id: b, derive: {clip: a, fps: 30}}"], "cycle"),
        (["{id: d, derive: {source: ../x.mp4, fps: 30}}"], "../x.mp4"),
    ],
)
def test_derive_invalid(tmp_path: Path, entries: list[str], needle: str):
    with pytest.raises(ValidationErrors) as exc:
        load_yaml(_project(tmp_path, entries))
    assert needle in str(exc.value)


def test_derive_source_needs_an_album(tmp_path: Path):
    with pytest.raises(ValidationErrors) as exc:
        load_yaml(_project(tmp_path, ["{id: d, derive: {source: VID_1.mp4, fps: 30}}"], sources="{}"))
    assert "sources.album" in str(exc.value)


# --- generation -------------------------------------------------------------


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


def _first_pixel(path: Path) -> tuple[int, int, int]:
    raw = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(path), "-frames:v", "1", "-vf", "scale=1:1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout
    return raw[0], raw[1], raw[2]


@pytest.fixture
def ffmpeg_calls(monkeypatch):
    """Counts derive.generate runs (i.e. real ffmpeg invocations)."""
    calls = []
    real = derive.generate

    def counting(clip_id, *args):
        calls.append(clip_id)
        return real(clip_id, *args)

    monkeypatch.setattr(derive, "generate", counting)
    return calls


def test_derive_trim_keeps_sound_and_is_cached(tmp_path: Path, assets_dir: Path, ffmpeg_calls):
    project = _project(tmp_path, [f"{{id: cut, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0.5, 2.0]}}}}"])
    load_and_resolve(project)
    info = _probe(_bin(project)["cut"].path)
    assert float(info["format"]["duration"]) == pytest.approx(1.5, abs=0.1)
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert ffmpeg_calls == ["cut"]
    load_and_resolve(project)  # unchanged spec and input: nothing regenerated
    assert ffmpeg_calls == ["cut"]


def test_derive_spec_change_regenerates_and_drops_the_old_file(tmp_path: Path, assets_dir: Path, ffmpeg_calls):
    entry = "{{id: cut, derive: {{path: {p}, trim: [0, {end}]}}}}"
    first = _project(tmp_path, [entry.format(p=assets_dir / "av.mp4", end=1)])
    load_and_resolve(first)
    old = _bin(first)["cut"].path
    second = _project(tmp_path, [entry.format(p=assets_dir / "av.mp4", end=2)])
    load_and_resolve(second)
    new = _bin(second)["cut"].path
    assert ffmpeg_calls == ["cut", "cut"]
    assert new.exists() and not old.exists()
    assert float(_probe(new)["format"]["duration"]) == pytest.approx(2.0, abs=0.1)


def test_derive_input_change_regenerates_but_an_identical_copy_doesnt(tmp_path: Path, assets_dir: Path, ffmpeg_calls):
    src = tmp_path / "in.mp4"
    shutil.copy(assets_dir / "av.mp4", src)
    project = _project(tmp_path, ["{id: cut, derive: {path: in.mp4, trim: [0, 1]}}"])
    load_and_resolve(project)
    shutil.copy(assets_dir / "av.mp4", src)  # same bytes, new mtime (like a re-download)
    os.utime(src, ns=(1, 1))
    load_and_resolve(project)
    assert ffmpeg_calls == ["cut"]
    shutil.copy(assets_dir / "moving.mp4", src)  # different content
    load_and_resolve(project)
    assert ffmpeg_calls == ["cut", "cut"]


def test_derive_reverse_gif(tmp_path: Path, assets_dir: Path):
    # held.gif goes red -> blue -> green: reversed, it starts green
    project = _project(tmp_path, [f"{{id: back, derive: {{path: {assets_dir / 'held.gif'}, reverse: true}}}}"])
    load_and_resolve(project)
    out = _bin(project)["back"].path
    assert out.suffix == ".gif"
    r, g, b = _first_pixel(out)
    assert g > 100 and r < 80 and b < 80
    assert _first_pixel(assets_dir / "held.gif")[0] > 150  # (and the original starts red)


def test_derive_cut_removes_a_range_from_picture_and_sound(tmp_path: Path, assets_dir: Path):
    total = float(_probe(assets_dir / "av.mp4")["format"]["duration"])
    project = _project(tmp_path, [f"{{id: short, derive: {{path: {assets_dir / 'av.mp4'}, cut: [[0.5, 1.0]]}}}}"])
    load_and_resolve(project)
    info = _probe(_bin(project)["short"].path)
    assert float(info["format"]["duration"]) == pytest.approx(total - 0.5, abs=0.1)
    for stream in info["streams"]:  # picture and sound shortened alike, still in step
        assert float(stream["duration"]) == pytest.approx(total - 0.5, abs=0.1)


def test_derive_cut_and_trim_both_count_in_the_inputs_seconds(tmp_path: Path, assets_dir: Path):
    project = _project(
        tmp_path, [f"{{id: short, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0.25, 2.0], cut: [[0.5, 1.0]]}}}}"]
    )
    load_and_resolve(project)
    assert float(_probe(_bin(project)["short"].path)["format"]["duration"]) == pytest.approx(1.25, abs=0.1)


def test_derive_crop_scale_fps_on_a_silent_video(tmp_path: Path, assets_dir: Path):
    crop = "{x: 10, y: 10, w: 200, h: 100}"
    project = _project(
        tmp_path,
        [f"{{id: small, derive: {{path: {assets_dir / 'clip.mp4'}, crop: {crop}, scale: [100, -1], fps: 10}}}}"],
    )
    load_and_resolve(project)
    info = _probe(_bin(project)["small"].path)
    (video,) = info["streams"]  # no audio stream invented for a silent input
    assert (video["width"], video["height"]) == (100, 50)
    assert video["r_frame_rate"] == "10/1"


def _frame_steps(path: Path) -> list[float]:
    """How much each frame differs from the one before (mean absolute difference, grey)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    (video,) = [s for s in _probe(path)["streams"] if s["codec_type"] == "video"]
    size = video["width"] * video["height"]
    frames = [raw[i:i + size] for i in range(0, len(raw), size)]
    return [sum(abs(x - y) for x, y in zip(a, b)) / size for a, b in zip(frames, frames[1:])]


def test_derive_interpolate_makes_new_frames_instead_of_repeating_them(tmp_path: Path):
    # a bar sweeping across at 25 fps, re-timed to 30: plain `fps` repeats a
    # frame in every five (a step of 0); `interpolate` moves it every frame
    moving = tmp_path / "moving.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x48:r=25:d=1", "-f", "lavfi", "-i",
         "color=c=white:s=8x48:r=25:d=1", "-filter_complex", "[0][1]overlay=x='t*50':y=0",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(moving)],
        check=True,
    )
    project = _project(tmp_path, [
        f"{{id: plain, derive: {{path: {moving}, fps: 30}}}}",
        f"{{id: smooth, derive: {{path: {moving}, fps: 30, interpolate: true}}}}",
    ])
    load_and_resolve(project)
    clips = _bin(project)
    assert clips["plain"].path != clips["smooth"].path
    assert _probe(clips["smooth"].path)["streams"][0]["r_frame_rate"] == "30/1"
    plain, smooth = _frame_steps(clips["plain"].path), _frame_steps(clips["smooth"].path)
    assert sum(step < 0.5 for step in plain) >= 4
    assert min(smooth[:-1]) > 0.5


def test_derive_scale_to_another_shape_stretches_it(tmp_path: Path, assets_dir: Path):
    # 200x100 scaled to 100x100: square pixels, so it shows square (not 2:1 again through the sample aspect ratio)
    crop = "{x: 10, y: 10, w: 200, h: 100}"
    project = _project(
        tmp_path, [f"{{id: square, derive: {{path: {assets_dir / 'clip.mp4'}, crop: {crop}, scale: [100, 100]}}}}"]
    )
    load_and_resolve(project)
    (video,) = _probe(_bin(project)["square"].path)["streams"]
    assert (video["width"], video["height"]) == (100, 100)
    assert video.get("sample_aspect_ratio", "1:1") == "1:1"


def test_derive_intra_makes_every_frame_a_keyframe(tmp_path: Path, assets_dir: Path):
    project = _project(tmp_path, [f"{{id: still, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, 1], intra: true}}}}"])
    load_and_resolve(project)
    flags = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "frame=key_frame", "-of", "csv=p=0",
         str(_bin(project)["still"].path)],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    assert len(flags) > 1 and {f.strip(",") for f in flags} == {"1"}


def test_derive_devignette_evens_out_a_baked_in_vignette(tmp_path: Path):
    # a flat grey frame darkened by ffmpeg's own (forward) vignette, corners
    # at 0.81 of the centre: undoing it with the same figure gives back a
    # flat frame
    angle = math.acos(0.81 ** 0.25)
    dark = tmp_path / "dark.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0xa0a0a0:s=160x120",
         "-vf", f"format=rgb24,vignette=angle={angle}:dither=0", "-frames:v", "1", str(dark)],
        check=True,
    )
    project = _project(tmp_path, [f"{{id: flat, derive: {{path: {dark}, devignette: 0.81}}}}"])
    load_and_resolve(project)
    out = _bin(project)["flat"].path
    assert out.suffix == ".png"
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    corner, centre = pixels[0], pixels[60 * 160 + 80]
    assert abs(corner - centre) <= 3


def _gray_pixels(path: Path) -> tuple[int, int, bytes]:
    w, h = (int(v) for v in subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.split()[0].split("x"))
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    return w, h, pixels


@pytest.mark.parametrize("background, side_is_black", [("black", True), ("blur", False)])
def test_derive_fit_fills_around_a_portrait_picture(tmp_path: Path, background: str, side_is_black: bool):
    # a bright 60x120 portrait still fitted into 240x120: the picture keeps
    # its shape in the middle; the sides are black, or - blur - a blurred
    # copy of the (bright) picture
    tall = tmp_path / "tall.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0xc0c0c0:s=60x120", "-frames:v", "1", str(tall)],
        check=True,
    )
    project = _project(
        tmp_path, [f"{{id: wide, derive: {{path: {tall}, fit: {{size: [240, 120], background: {background}}}}}}}"]
    )
    load_and_resolve(project)
    w, h, pixels = _gray_pixels(_bin(project)["wide"].path)
    assert (w, h) == (240, 120)
    centre, side = pixels[60 * w + 120], pixels[60 * w + 5]
    assert centre > 150
    assert (side < 10) if side_is_black else (side > 150)


def test_derive_feather_softens_every_edge(tmp_path: Path):
    flat = tmp_path / "flat.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0xc0c0c0:s=160x120", "-frames:v", "1", str(flat)],
        check=True,
    )
    project = _project(tmp_path, [f"{{id: soft, derive: {{path: {flat}, feather: 20}}}}"])
    load_and_resolve(project)
    w, h, pixels = _gray_pixels(_bin(project)["soft"].path)
    at = lambda x, y: pixels[y * w + x]
    centre = at(80, 60)
    assert centre > 180
    # black at every border, half-way 10 px in, untouched from 20 px in
    assert max(at(0, 60), at(159, 60), at(80, 0), at(80, 119)) < 10
    assert 0.3 * centre < at(10, 60) < 0.7 * centre and 0.3 * centre < at(80, 10) < 0.7 * centre
    assert abs(at(25, 60) - centre) <= 2 and abs(at(80, 25) - centre) <= 2


def test_derive_feather_with_fit_blur_melts_into_the_surround(tmp_path: Path):
    # a bright portrait picture on its blurred copy: with feather, the
    # picture's side edge melts into the copy - no black seam - while the
    # box itself still fades out at its own edges
    tall = tmp_path / "tall.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0xc0c0c0:s=60x120", "-frames:v", "1", str(tall)],
        check=True,
    )
    project = _project(
        tmp_path, [f"{{id: wide, derive: {{path: {tall}, fit: {{size: [240, 120], background: blur}}, feather: 6}}}}"]
    )
    load_and_resolve(project)
    w, h, pixels = _gray_pixels(_bin(project)["wide"].path)
    row = [pixels[60 * w + x] for x in range(80, 100)]  # across the picture's left edge (at x=90)
    assert min(row) > 120
    assert pixels[0] < 10 and pixels[60 * w + 120] > 150


def test_derive_vignette_darkens_the_corners(tmp_path: Path):
    flat = tmp_path / "flat.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0xa0a0a0:s=160x120", "-frames:v", "1", str(flat)],
        check=True,
    )
    project = _project(tmp_path, [f"{{id: dark, derive: {{path: {flat}, vignette: 0.5}}}}"])
    load_and_resolve(project)
    w, _, pixels = _gray_pixels(_bin(project)["dark"].path)
    corner, centre = pixels[0], pixels[60 * w + 80]
    assert corner / centre == pytest.approx(0.5, abs=0.08)


def test_derive_volume_on_audio(tmp_path: Path, assets_dir: Path):
    project = _project(tmp_path, [f"{{id: quiet, derive: {{path: {assets_dir / 'tone.mp3'}, volume: 0.5}}}}"])
    load_and_resolve(project)
    out = _bin(project)["quiet"].path
    assert out.suffix == ".m4a"
    assert float(_probe(out)["format"]["duration"]) == pytest.approx(5.0, abs=0.1)


def test_derive_chain_generates_inputs_first(tmp_path: Path, assets_dir: Path, ffmpeg_calls):
    project = _project(
        tmp_path,
        [
            "{id: loud, derive: {clip: cut, volume: 2}}",
            f"{{id: cut, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, 1]}}}}",
        ],
    )
    load_and_resolve(project)
    assert ffmpeg_calls == ["cut", "loud"]
    assert float(_probe(_bin(project)["loud"].path)["format"]["duration"]) == pytest.approx(1.0, abs=0.1)


def test_derive_source_not_fetched_points_at_fetch(tmp_path: Path):
    project = _project(tmp_path, ["{id: cut, derive: {source: VID_1.mp4, trim: [0, 1]}}"])
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(project)
    assert "fetch" in str(exc.value)


def test_derive_missing_local_input(tmp_path: Path):
    project = _project(tmp_path, ["{id: cut, derive: {path: nope.mp4, trim: [0, 1]}}"])
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(project)
    assert "nope.mp4" in str(exc.value)


def test_derived_clip_is_usable_on_the_timeline(tmp_path: Path, assets_dir: Path):
    project = _project(
        tmp_path,
        [f"{{id: cut, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, 2]}}}}"],
        clips="{clip: cut, start: 0}",
    )
    (placement,) = load_and_resolve(project).tracks[0].placements
    assert placement.out_frame - placement.in_frame + 1 == pytest.approx(50, abs=1)  # 2s at 25fps


def _motion_photo(path: Path, video: Path, with_xmp: bool) -> Path:
    """A JPEG with `video` appended, as a phone's motion photo is - with
    or without the XMP that says where the video starts."""
    import io
    import struct

    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 20, 30)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    tail = video.read_bytes()
    if with_xmp:
        xmp = (
            b'http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta><rdf:li><Container:Item Item:Mime="video/mp4"'
            b' Item:Semantic="MotionPhoto" Item:Length="' + str(len(tail)).encode() + b'"/></rdf:li></x:xmpmeta>'
        )
        jpeg = jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(xmp) + 2) + xmp + jpeg[2:]
    path.write_bytes(jpeg + tail)
    return path


@pytest.mark.parametrize("with_xmp", [True, False])
def test_derive_motion_takes_a_motion_photos_video(tmp_path: Path, assets_dir: Path, with_xmp: bool):
    photo = _motion_photo(tmp_path / "PXL_1.MP.jpg", assets_dir / "av.mp4", with_xmp)
    project = _project(tmp_path, [f"{{id: moving, derive: {{path: {photo}, motion: true, fps: 10}}}}"])
    load_and_resolve(project)
    clip = _bin(project)["moving"]
    assert clip.path.suffix == ".mp4"
    info = _probe(clip.path)
    assert float(info["format"]["duration"]) == pytest.approx(float(_probe(assets_dir / "av.mp4")["format"]["duration"]), abs=0.15)
    assert any(s["codec_type"] == "video" and s["r_frame_rate"] == "10/1" for s in info["streams"])


def test_derive_motion_on_a_plain_photo_says_so(tmp_path: Path):
    Image = pytest.importorskip("PIL.Image")
    photo = tmp_path / "plain.jpg"
    Image.new("RGB", (32, 24)).save(photo)
    with pytest.raises(ValidationErrors, match="motion photo"):
        load_and_resolve(_project(tmp_path, [f"{{id: moving, derive: {{path: {photo}, motion: true}}}}"]))


def test_derive_scaling_an_untagged_hd_video_down_converts_its_colours(tmp_path: Path):
    # MLT guesses an untagged video's matrix by height (BT.709 from 720 lines up, BT.601 below): a
    # small copy of an untagged HD video gets its colours converted, so it plays as the original did
    hd = tmp_path / "hd.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=1",
         "-pix_fmt", "yuv420p", str(hd)],
        check=True,
    )
    assert derive.video_info(hd) == (1280, 720, False)
    small = derive.build_command(DeriveSpec(path=hd, scale=(480, 270)), hd, tmp_path / "s.mp4", False, (1280, 720, False))
    assert "scale=in_color_matrix=bt709:out_color_matrix=bt601" in small[small.index("-vf") + 1]
    same = derive.build_command(DeriveSpec(path=hd, scale=(1920, 1080)), hd, tmp_path / "b.mp4", False, (1280, 720, False))
    assert "color_matrix" not in same[same.index("-vf") + 1]
    tagged = derive.build_command(DeriveSpec(path=hd, scale=(480, 270)), hd, tmp_path / "t.mp4", False, (1280, 720, True))
    assert "color_matrix" not in tagged[tagged.index("-vf") + 1]  # a tagged one keeps its tags instead


def test_derive_fit_lighten_lifts_a_dark_pictures_blurred_surround(tmp_path: Path):
    # a dark portrait: its blurred copy is as dark, unless `lighten`
    # brightens the surround (x3 here) - the picture itself stays dark
    dark = tmp_path / "dark.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x202020:s=60x120", "-frames:v", "1", str(dark)],
        check=True,
    )
    sides = {}
    for lighten in ("", ", lighten: 0.4"):
        project = _project(
            tmp_path, [f"{{id: wide, derive: {{path: {dark}, fit: {{size: [240, 120], background: blur{lighten}}}}}}}"]
        )
        load_and_resolve(project)
        w, h, pixels = _gray_pixels(_bin(project)["wide"].path)
        sides[lighten] = pixels[60 * w + 5]
        assert pixels[60 * w + 120] < 45  # the picture: untouched
    assert sides[""] < 45 and sides[", lighten: 0.4"] > 80


@pytest.mark.parametrize("fit", ["{size: [240, 120], background: black, lighten: 0.3}", "{size: [240, 120], lighten: 1.5}",
                                 "{size: [240, 120], lighten: true}"])
def test_derive_fit_lighten_invalid(tmp_path: Path, fit: str):
    project = _project(tmp_path, [f"{{id: d, derive: {{path: a.mp4, fit: {fit}}}}}"])
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(project)
    assert "derive.fit" in str(exc.value)


def test_derive_fit_lighten_keeps_the_surrounds_hue(tmp_path: Path):
    # a dark brown picture: its lightened surround is a lighter BROWN (red > green > blue
    # in the same proportions), not grey
    brown = tmp_path / "brown.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30200f:s=60x120", "-frames:v", "1", str(brown)], check=True
    )
    project = _project(tmp_path, [f"{{id: wide, derive: {{path: {brown}, fit: {{size: [240, 120], background: blur, lighten: 0.3}}}}}}"])
    load_and_resolve(project)
    out = _bin(project)["wide"].path
    rgb = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "crop=1:1:5:60", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    r, g, b = rgb[0], rgb[1], rgb[2]
    assert r > 90 and r > g > b and b < 0.6 * r  # light brown: brighter, and still clearly brown


def test_derive_rotate_turns_the_picture_clockwise_before_cropping(tmp_path: Path):
    # 160x120: the left half white, the right half black
    src = tmp_path / "half.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x120", "-vf",
         "drawbox=x=0:y=0:w=80:h=120:color=white:t=fill", "-frames:v", "1", str(src)],
        check=True,
    )
    project = _project(tmp_path, [
        f"{{id: r180, derive: {{path: {src}, rotate: 180}}}}",
        f"{{id: r90, derive: {{path: {src}, rotate: 90}}}}",
        # turned first, then cropped: the crop's top-left corner is in the turned picture
        f"{{id: r90crop, derive: {{path: {src}, rotate: 90, crop: {{x: 0, y: 0, w: 120, h: 40}}}}}}",
    ])
    load_and_resolve(project)
    bins = _bin(project)
    w, h, px = _gray_pixels(bins["r180"].path)
    assert (w, h) == (160, 120) and px[60 * w + 10] < 30 and px[60 * w + 150] > 225  # now black left, white right
    w, h, px = _gray_pixels(bins["r90"].path)
    assert (w, h) == (120, 160) and px[10 * w + 60] > 225 and px[150 * w + 60] < 30  # clockwise: white on top
    w, h, px = _gray_pixels(bins["r90crop"].path)
    assert (w, h) == (120, 40) and min(px) > 225  # the top band of the turned picture: all white


def test_derive_fit_card_rounds_shades_and_dims(tmp_path: Path):
    # a white 100x100 picture as a card on a 300x200 frame: 20 px margin, corners rounded to 30 px, a shadow, the
    # blurred copy around it (white too) dimmed to half
    white = tmp_path / "white.png"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=100x100", "-frames:v", "1", str(white)], check=True)
    fit = "{size: [300, 200], background: blur, margin: 20, radius: 30, edge: 2, shadow: 0.5, dim: 0.5}"
    project = _project(tmp_path, [f"{{id: card, derive: {{path: {white}, fit: {fit}}}}}"])
    load_and_resolve(project)
    w, h, px = _gray_pixels(_bin(project)["card"].path)
    assert (w, h) == (300, 200)
    # the card is 160x160 (200 less 2 x 20), centred: x 70-229, y 20-179
    assert px[100 * w + 150] > 240                      # its middle: the picture itself
    assert px[22 * w + 72] < 200                        # inside its bounding box, but outside the rounded corner
    assert 100 < px[100 * w + 3] < 160                  # far from it: the copy, dimmed to about half
    assert px[100 * w + 68] < px[100 * w + 3] - 5       # just beside it (its blur is ~3 px at this width): the shadow


def test_derive_fit_card_on_a_video_keeps_its_shape_on_every_frame(tmp_path: Path):
    # the card's rounded mask and shadow are computed on the first frame and reused: a white 1 s video at 10 fps as the
    # card above must look the same on its last frame as on its first
    white = tmp_path / "white.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=100x100:r=10:d=1",
                    "-pix_fmt", "yuv420p", str(white)], check=True)
    fit = "{size: [300, 200], background: blur, margin: 20, radius: 30, edge: 2, shadow: 0.5, dim: 0.5}"
    project = _project(tmp_path, [f"{{id: card, derive: {{path: {white}, fit: {fit}}}}}"])
    load_and_resolve(project)
    w, h, px = _gray_pixels(_bin(project)["card"].path)
    frames = len(px) // (w * h)
    assert (w, h, frames) == (300, 200, 10)
    for f in (0, frames - 1):
        o = f * w * h
        assert px[o + 100 * w + 150] > 240                       # the picture
        assert px[o + 22 * w + 72] < 200                         # outside the rounded corner
        assert 100 < px[o + 100 * w + 3] < 160                   # the dimmed copy
        assert px[o + 100 * w + 68] < px[o + 100 * w + 3] - 5    # the shadow (ffmpeg 5.1's a little lighter: 7 below)


class _Overlap:
    """A stand-in for derive.generate that takes a while and notes how many
    ran at once, and in what order each started and finished."""

    def __init__(self, seconds: float = 0.2):
        import threading

        self.seconds, self.lock = seconds, threading.Lock()
        self.running = self.most = 0
        self.events: list[str] = []

    def __call__(self, clip_id, spec, input_path, output, on_progress=None, owner=None):
        import time

        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
            self.events.append(f"start {clip_id}")
        time.sleep(self.seconds)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"x")
        with self.lock:
            self.running -= 1
            self.events.append(f"end {clip_id}")


def _cuts(tmp_path: Path, assets_dir: Path, n: int, extra: str = "") -> list:
    entries = [f"{{id: c{i}, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, {i + 1}]{extra}}}}}" for i in range(n)]
    return load_yaml(_project(tmp_path, entries)).bin


def test_ensure_all_generates_several_at_once(tmp_path: Path, assets_dir: Path, monkeypatch):
    fake = _Overlap()
    monkeypatch.setattr(derive, "generate", fake)
    errors: list[str] = []
    assert derive.ensure_all(_cuts(tmp_path, assets_dir, 4), tmp_path, errors, jobs=4) == ["c0", "c1", "c2", "c3"]
    assert not errors and fake.most == 4


def test_ensure_all_one_job_goes_one_at_a_time(tmp_path: Path, assets_dir: Path, monkeypatch):
    fake = _Overlap(0.05)
    monkeypatch.setattr(derive, "generate", fake)
    derive.ensure_all(_cuts(tmp_path, assets_dir, 3), tmp_path, [], jobs=1)
    assert fake.most == 1


def test_ensure_all_a_clip_waits_for_its_derived_input(tmp_path: Path, assets_dir: Path, monkeypatch):
    fake = _Overlap()
    monkeypatch.setattr(derive, "generate", fake)
    project = _project(
        tmp_path,
        [
            "{id: loud, derive: {clip: cut, volume: 2}}",
            f"{{id: cut, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, 1]}}}}",
            f"{{id: other, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, 2]}}}}",
        ],
    )
    assert derive.ensure_all(load_yaml(project).bin, tmp_path, [], jobs=4) == ["cut", "loud", "other"]
    assert fake.events.index("start loud") > fake.events.index("end cut")
    assert fake.most == 2  # "other" alongside, not waiting


def test_ensure_all_upscales_one_at_a_time(tmp_path: Path, assets_dir: Path, monkeypatch):
    fake = _Overlap(0.05)
    monkeypatch.setattr(derive, "generate", fake)
    project = _project(
        tmp_path, [f"{{id: u{i}, derive: {{path: {assets_dir / 'photo.png'}, upscale: 4}}}}" for i in range(3)]
    )
    derive.ensure_all(load_yaml(project).bin, tmp_path, [], jobs=4)
    assert fake.most == 1


def test_ensure_all_reports_errors_in_bin_order(tmp_path: Path, assets_dir: Path, monkeypatch):
    def failing(clip_id, *args, **kwargs):
        raise derive.DeriveError(f"broke {clip_id}")

    monkeypatch.setattr(derive, "generate", failing)
    errors: list[str] = []
    assert derive.ensure_all(_cuts(tmp_path, assets_dir, 3), tmp_path, errors, jobs=3) == []
    assert errors == ["broke c0", "broke c1", "broke c2"]


def test_default_jobs_fit_in_the_memory_available(monkeypatch):
    monkeypatch.setattr(derive.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(derive, "_available_memory", lambda: 100 * derive.JOB_MEMORY)
    assert derive.default_jobs() == derive.JOBS  # no more than JOBS
    monkeypatch.setattr(derive, "_available_memory", lambda: int(2.5 * derive.JOB_MEMORY))
    assert derive.default_jobs() == 2
    monkeypatch.setattr(derive, "_available_memory", lambda: derive.JOB_MEMORY // 2)
    assert derive.default_jobs() == 1  # always one, however little there is
    monkeypatch.setattr(derive, "_available_memory", lambda: None)
    monkeypatch.setattr(derive.os, "cpu_count", lambda: 2)
    assert derive.default_jobs() == 2  # nor more than the cores


def test_available_memory_reads_meminfo():
    free = derive._available_memory()
    assert free is None or free > 0


def _variant(tmp_path: Path, name: str, assets_dir: Path, end: float) -> Path:
    """A project file `name` in tmp_path - the same sources folder as the others - with a clip "cut"."""
    path = tmp_path / name
    path.write_text(
        f"""
project: {{id: {path.stem}, title: T, fps: 25, width: 320, height: 240, sources: {ALBUM}}}
bin:
  - {{id: cut, derive: {{path: {assets_dir / 'av.mp4'}, trim: [0, {end}]}}}}
timeline:
  tracks:
    - type: video
      clips: []
""",
        encoding="utf-8",
    )
    return path


def test_variants_sharing_a_clip_id_keep_each_their_derived_file(tmp_path: Path, assets_dir: Path):
    a, b = _variant(tmp_path, "a.yaml", assets_dir, 1.0), _variant(tmp_path, "b.yaml", assets_dir, 2.0)
    load_and_resolve(a)
    load_and_resolve(b)
    a_cut, b_cut = _bin(a)["cut"].path, _bin(b)["cut"].path
    assert a_cut != b_cut and a_cut.exists() and b_cut.exists()  # b didn't delete a's
    assert json.loads(derive._sidecar(a_cut).read_text())["project"] == str(a.resolve())

    _variant(tmp_path, "a.yaml", assets_dir, 1.5)  # a's spec changes: its old generation goes, b's stays
    load_and_resolve(a)
    assert not a_cut.exists() and _bin(a)["cut"].path.exists() and b_cut.exists()


def test_a_generation_with_no_owner_is_replaced_as_before(tmp_path: Path, assets_dir: Path):
    a = _variant(tmp_path, "a.yaml", assets_dir, 1.0)
    load_and_resolve(a)
    old = _bin(a)["cut"].path
    sidecar = derive._sidecar(old)
    record = json.loads(sidecar.read_text())
    del record["project"]  # as made before owners were recorded
    sidecar.write_text(json.dumps(record))
    _variant(tmp_path, "b.yaml", assets_dir, 2.0)
    load_and_resolve(tmp_path / "b.yaml")
    assert not old.exists()


def test_derive_mirror_flips_left_to_right_after_rotating_and_before_cropping(tmp_path: Path):
    # 160x120: the left half white, the right half black
    src = tmp_path / "half.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x120", "-vf",
         "drawbox=x=0:y=0:w=80:h=120:color=white:t=fill", "-frames:v", "1", str(src)],
        check=True,
    )
    project = _project(tmp_path, [
        f"{{id: m, derive: {{path: {src}, mirror: true}}}}",
        # turned first (white on top), then mirrored: still white on top
        f"{{id: m90, derive: {{path: {src}, rotate: 90, mirror: true}}}}",
        # the crop's corner is in the mirrored picture
        f"{{id: mcrop, derive: {{path: {src}, mirror: true, crop: {{x: 0, y: 0, w: 40, h: 120}}}}}}",
    ])
    load_and_resolve(project)
    bins = _bin(project)
    w, h, px = _gray_pixels(bins["m"].path)
    assert (w, h) == (160, 120) and px[60 * w + 10] < 30 and px[60 * w + 150] > 225
    w, h, px = _gray_pixels(bins["m90"].path)
    assert (w, h) == (120, 160) and px[10 * w + 60] > 225 and px[150 * w + 60] < 30
    w, h, px = _gray_pixels(bins["mcrop"].path)
    assert (w, h) == (40, 120) and max(px) < 30


def test_derive_mirror_must_be_true_or_false(tmp_path: Path):
    project = _project(tmp_path, ["{id: a, derive: {path: a.png, mirror: horizontal}}"])
    with pytest.raises(Exception, match="derive.mirror"):
        load_and_resolve(project)
