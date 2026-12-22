"""`project.cover:` - a picture as the video's first frame."""
from __future__ import annotations

from pathlib import Path

import pytest

from video_as_code.errors import ValidationErrors
from video_as_code.schema import load_and_resolve, load_yaml


def _project(tmp_path: Path, assets_dir: Path, cover: str, extra: str = "") -> Path:
    path = tmp_path / "project.yaml"
    path.write_text(
        f"""
project:
  id: p1
  title: T
  fps: 25
  width: 320
  height: 240
{extra}  cover: {cover}
bin:
  - id: photo
    path: {assets_dir / "photo.png"}
timeline:
  tracks:
    - type: video
      clips:
        - {{clip: photo, start: 0, duration: 2}}
""",
        encoding="utf-8",
    )
    return path


def test_the_cover_is_the_first_frame_on_top_of_everything(tmp_path: Path, assets_dir: Path):
    resolved = load_and_resolve(_project(tmp_path, assets_dir, str(assets_dir / "photo.png")))

    top = [t for t in resolved.tracks if t.kind == "video"][-1]
    [placement] = top.placements
    assert (placement.start_frame, placement.in_frame, placement.out_frame) == (0, 0, 0)
    assert placement.bin_clip.path == assets_dir / "photo.png"


def test_the_cover_does_not_change_the_length(tmp_path: Path, assets_dir: Path):
    resolved = load_and_resolve(_project(tmp_path, assets_dir, str(assets_dir / "photo.png")))

    assert resolved.total_frames == 50


def test_a_cover_from_the_album_is_a_clip_for_fetch(tmp_path: Path, assets_dir: Path):
    path = _project(
        tmp_path, assets_dir, "{source: front.jpg}", extra="  sources: {album: 'https://photos.app.goo.gl/x'}\n"
    )

    [cover] = [c for c in load_yaml(path).bin if c.source == "front.jpg"]
    assert cover.path.parent == tmp_path / "assets"


def test_a_cover_that_is_not_there_is_reported(tmp_path: Path, assets_dir: Path):
    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(_project(tmp_path, assets_dir, "nowhere.jpg"))
    assert "nowhere.jpg" in str(exc.value)


@pytest.mark.parametrize("cover", ["12", "{}", "{source: a.jpg, path: b.jpg}", "{wrong: a.jpg}"])
def test_a_cover_that_says_no_picture_is_refused(tmp_path: Path, assets_dir: Path, cover: str):
    with pytest.raises(ValidationErrors) as exc:
        load_yaml(_project(tmp_path, assets_dir, cover))
    assert "cover" in str(exc.value)


def test_a_project_in_parts_refuses_a_cover(tmp_path: Path, assets_dir: Path):
    part = _project(tmp_path, assets_dir, "x.jpg").read_text(encoding="utf-8")
    (tmp_path / "one.yaml").write_text(part[part.index("bin:"):], encoding="utf-8")
    main = tmp_path / "main.yaml"
    main.write_text(
        "project: {id: p1, title: T, fps: 25, width: 320, height: 240, cover: x.jpg}\nparts: [one.yaml]\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationErrors) as exc:
        load_and_resolve(main)
    assert "cover" in str(exc.value)
