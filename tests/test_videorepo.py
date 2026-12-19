"""`init-video-repo` and `new-video`: videorepo.py and their two subcommands. Real git in a temporary
folder; `gh` is a stub script on PATH."""
from __future__ import annotations

import pytest

from video_as_code import cli, videorepo


def test_skeleton_validates(tmp_path):
    yaml_path = videorepo.create_video(tmp_path / "wc2728")
    assert yaml_path == tmp_path / "wc2728" / "project.yaml"
    assert cli.main(["validate", str(yaml_path)]) == 0


def test_skeleton_title_comes_from_the_folder_name(tmp_path):
    text = videorepo.create_video(tmp_path / "wc2728").read_text(encoding="utf-8")
    assert "title: wc2728" in text


def test_create_video_refuses_an_existing_project_yaml(tmp_path):
    videorepo.create_video(tmp_path / "v")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.create_video(tmp_path / "v")


def test_create_video_refuses_a_file(tmp_path):
    (tmp_path / "v").write_text("x")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.create_video(tmp_path / "v")


def test_repo_root_walks_up_and_sees_git_files(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    assert videorepo.repo_root(tmp_path / "a" / "b") is None
    (tmp_path / "a" / ".git").write_text("gitdir: elsewhere")  # worktrees have a .git file
    assert videorepo.repo_root(tmp_path / "a" / "b") == tmp_path / "a"


def test_gitignore_keeps_media_out_and_code_in():
    text = videorepo.gitignore_text()
    for pattern in ("*.mp4", "*.MP4", "*.jpg", "output/", ".fetch_cache/", "*.kdenlive", "!**/.work/**/*.py"):
        assert pattern in text.splitlines()
    assert "project.yaml" not in text


@pytest.mark.parametrize("lang", ["en", "es", "fr"])
def test_readme_says_to_keep_the_remote_private(lang):
    text = videorepo.readme_text("series", lang)
    assert text.startswith("# series")
    assert ("privado" if lang == "es" else "private") in text.lower()
    if lang == "fr":
        assert text == videorepo.readme_text("series", "en")
