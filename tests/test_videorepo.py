"""`init-video-repo` and `new-video`: videorepo.py and their two subcommands. Real git in a temporary
folder; `gh` is a stub script on PATH."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from video_as_code import cli, i18n, videorepo


@pytest.fixture
def git_identity(monkeypatch, tmp_path):
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tester@example.com")


@pytest.fixture
def no_git_identity(monkeypatch, tmp_path):
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.delenv(f"GIT_{who}_NAME", raising=False)
        monkeypatch.delenv(f"GIT_{who}_EMAIL", raising=False)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")  # git must not guess an identity from the host
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.useConfigOnly")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")


def _git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True).stdout.strip()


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


def test_init_repo_makes_a_committed_main_branch(tmp_path, git_identity):
    folder = tmp_path / "white-christmas"
    result = videorepo.init_repo(folder, None, "en")
    assert result.commit_error is None and result.skipped == []
    assert _git(folder, "branch", "--show-current") == "main"
    assert sorted(_git(folder, "ls-files").splitlines()) == [".gitignore", "README.md"]
    assert _git(folder, "log", "--format=%s") == "Start the video repository"


def test_init_repo_with_a_video(tmp_path, git_identity):
    videorepo.init_repo(tmp_path / "r", "wc2728", "en")
    assert "wc2728/project.yaml" in _git(tmp_path / "r", "ls-files").splitlines()


def test_init_repo_refuses_an_existing_repo_and_a_file(tmp_path, git_identity):
    videorepo.init_repo(tmp_path / "r", None, "en")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.init_repo(tmp_path / "r", None, "en")
    (tmp_path / "f").write_text("x")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.init_repo(tmp_path / "f", None, "en")
    assert not (tmp_path / "f" / ".git").exists()


def test_init_repo_never_overwrites(tmp_path, git_identity):
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "README.md").write_text("mine")
    result = videorepo.init_repo(tmp_path / "r", None, "en")
    assert result.skipped == [tmp_path / "r" / "README.md"]
    assert (tmp_path / "r" / "README.md").read_text() == "mine"


def test_init_repo_refusing_the_video_leaves_no_repo(tmp_path, git_identity):
    (tmp_path / "r" / "v").mkdir(parents=True)
    (tmp_path / "r" / "v" / "project.yaml").write_text("x")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.init_repo(tmp_path / "r", "v", "en")
    assert not (tmp_path / "r" / ".git").exists()


def test_init_repo_without_identity_keeps_the_files(tmp_path, no_git_identity):
    result = videorepo.init_repo(tmp_path / "r", None, "en")
    assert result.commit_error
    assert (tmp_path / "r" / ".gitignore").exists() and (tmp_path / "r" / ".git").exists()


def test_init_repo_in_a_folder_with_a_space_and_an_enye(tmp_path, git_identity):
    result = videorepo.init_repo(tmp_path / "mi vídeo ñ", None, "en")
    assert result.commit_error is None


def test_commit_paths_commits_only_those_paths(tmp_path, git_identity):
    videorepo.init_repo(tmp_path / "r", None, "en")
    (tmp_path / "r" / "a.txt").write_text("a")
    (tmp_path / "r" / "b.txt").write_text("b")
    videorepo.commit_paths(tmp_path / "r", [tmp_path / "r" / "a.txt"], "add a")
    assert _git(tmp_path / "r", "show", "--name-only", "--format=", "HEAD") == "a.txt"


def test_commit_paths_failure_raises(tmp_path, no_git_identity):
    videorepo.init_repo(tmp_path / "r", None, "en")
    (tmp_path / "r" / "a.txt").write_text("a")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.commit_paths(tmp_path / "r", [tmp_path / "r" / "a.txt"], "add a")


def test_init_repo_with_everything_already_there_commits_nothing_and_does_not_fail(tmp_path, git_identity):
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "README.md").write_text("mine")
    (tmp_path / "r" / ".gitignore").write_text("mine")
    result = videorepo.init_repo(tmp_path / "r", None, "en")
    assert result.created == [] and result.commit_error is None


def fake_gh(folder, monkeypatch, auth_ok=True, create_ok=True):
    """A `gh` stub first on PATH; returns the Path of its log (created only when gh runs)."""
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "gh.log"
    script = folder / "gh"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{log}"\n'
        'case "$1 $2" in\n'
        f'  "auth status") exit {0 if auth_ok else 1};;\n'
        f'  "repo create") {"exit 0" if create_ok else "echo \'name already exists\' >&2; exit 1"};;\n'
        "esac\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    return log


def test_gh_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # no gh at all
    assert videorepo.gh_status() == "not-installed"
    fake_gh(tmp_path, monkeypatch, auth_ok=False)
    assert videorepo.gh_status() == "not-signed-in"
    fake_gh(tmp_path, monkeypatch)
    assert videorepo.gh_status() == "ready"


def test_github_create_is_private_and_named_after_the_folder(tmp_path, monkeypatch):
    log = fake_gh(tmp_path / "bin", monkeypatch)
    videorepo.github_create(tmp_path / "series")
    line = log.read_text()
    assert "repo create series --private" in line and "--public" not in line and "--push" in line


def test_github_create_failure_carries_ghs_message(tmp_path, monkeypatch):
    fake_gh(tmp_path / "bin", monkeypatch, create_ok=False)
    with pytest.raises(videorepo.VideoRepoError, match="already exists"):
        videorepo.github_create(tmp_path / "series")


def test_manual_commands_are_quoted(tmp_path):
    lines = videorepo.manual_github_commands(tmp_path / "mi vídeo ñ")
    assert any("'" in line and "mi vídeo ñ" in line for line in lines)
    assert any("--private" in line and "--public" not in line for line in lines)


def test_new_video_outside_a_repo(tmp_path, capsys):
    assert cli.main(["new-video", str(tmp_path / "v")]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "v" / "project.yaml").exists() and "init-video-repo" in out


def test_new_video_in_a_repo_without_a_terminal_prints_the_lines(tmp_path, git_identity, monkeypatch, capsys):
    videorepo.init_repo(tmp_path / "series", None, "en")
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    assert cli.main(["new-video", str(tmp_path / "series" / "wc2728")]) == 0
    assert "git -C" in capsys.readouterr().out
    assert _git(tmp_path / "series", "log", "--format=%s") == "Start the video repository"  # nothing committed


def test_new_video_commits_on_yes_only_that_file(tmp_path, git_identity, monkeypatch):
    videorepo.init_repo(tmp_path / "series", None, "en")
    (tmp_path / "series" / "other.txt").write_text("x")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda question: True)
    assert cli.main(["new-video", str(tmp_path / "series" / "wc2728")]) == 0
    assert _git(tmp_path / "series", "log", "-1", "--format=%s") == "wc2728: start the video"
    assert _git(tmp_path / "series", "show", "--name-only", "--format=", "HEAD") == "wc2728/project.yaml"


def test_new_video_on_no_commits_nothing(tmp_path, git_identity, monkeypatch):
    videorepo.init_repo(tmp_path / "series", None, "en")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda question: False)
    assert cli.main(["new-video", str(tmp_path / "series" / "v")]) == 0
    assert _git(tmp_path / "series", "log", "--format=%s") == "Start the video repository"


def test_new_video_failed_commit_keeps_the_file_and_fails(tmp_path, git_identity, monkeypatch, capsys):
    videorepo.init_repo(tmp_path / "series", None, "en")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda question: True)
    monkeypatch.setattr(videorepo, "commit_paths", lambda *a: (_ for _ in ()).throw(videorepo.VideoRepoError("boom")))
    assert cli.main(["new-video", str(tmp_path / "series" / "v")]) == 1
    assert "boom" in capsys.readouterr().err and (tmp_path / "series" / "v" / "project.yaml").exists()


def test_new_video_refuses_an_existing_project_yaml(tmp_path, capsys):
    cli.main(["new-video", str(tmp_path / "v")])
    assert cli.main(["new-video", str(tmp_path / "v")]) == 1
    assert capsys.readouterr().err


def test_ask_accepts_yes_in_both_languages(monkeypatch):
    for answer, expected in (("y", True), ("YES", True), ("s", True), ("Sí", True), ("si", True), ("", False), ("n", False)):
        monkeypatch.setattr("builtins.input", lambda prompt="", a=answer: a)
        assert cli._ask("?") is expected


def test_init_video_repo_local_only(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series")]) == 0
    assert not log.exists()  # no terminal, no flag: gh never ran
    assert (tmp_path / "series" / ".git").exists()


def test_init_video_repo_github_flag_creates_a_private_repo(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert "--private" in log.read_text() and "--public" not in log.read_text()


def test_init_video_repo_asks_and_no_means_no(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda question: False)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series")]) == 0
    assert not log.exists()


def test_init_video_repo_asks_and_yes_creates(tmp_path, git_identity, monkeypatch):
    asked = []
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda question: asked.append(question) or True)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series")]) == 0
    assert "series" in asked[0] and "repo create series --private" in log.read_text()


def test_init_video_repo_no_github_flag_never_asks(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda question: pytest.fail("asked"))
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--no-github"]) == 0


def test_init_video_repo_without_gh_prints_the_manual_lines(tmp_path, git_identity, monkeypatch, capsys):
    monkeypatch.setattr(videorepo.shutil, "which", lambda name, *a, **k: None)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert "gh repo create" in capsys.readouterr().out


def test_init_video_repo_not_signed_in_prints_the_manual_lines(tmp_path, git_identity, monkeypatch, capsys):
    log = fake_gh(tmp_path / "bin", monkeypatch, auth_ok=False)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert "repo create" not in log.read_text() and "gh repo create" in capsys.readouterr().out


def test_init_video_repo_gh_failure_keeps_the_local_repo(tmp_path, git_identity, monkeypatch, capsys):
    fake_gh(tmp_path / "bin", monkeypatch, create_ok=False)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 1
    assert "already exists" in capsys.readouterr().err and (tmp_path / "series" / ".git").exists()


def test_init_video_repo_without_identity_skips_github(tmp_path, no_git_identity, monkeypatch, capsys):
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert not log.exists() and capsys.readouterr().err


def test_init_video_repo_github_and_no_github_conflict(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["init-video-repo", str(tmp_path / "s"), "--github", "--no-github"])


def test_init_video_repo_with_video_and_refusing_an_existing_repo(tmp_path, git_identity, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    assert cli.main(["init-video-repo", str(tmp_path / "s"), "--with-video", "wc2728"]) == 0
    assert (tmp_path / "s" / "wc2728" / "project.yaml").exists()
    assert cli.main(["init-video-repo", str(tmp_path / "s")]) == 1
    assert capsys.readouterr().err


def test_init_video_repo_writes_the_readme_in_the_chosen_language(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    monkeypatch.setattr(i18n, "LOCALE", "en")  # --lang sets it for the process: monkeypatch puts it back
    assert cli.main(["--lang", "es", "init-video-repo", str(tmp_path / "s")]) == 0
    assert "privado" in (tmp_path / "s" / "README.md").read_text(encoding="utf-8")


def test_init_repo_and_commit_paths_work_with_relative_paths(tmp_path, git_identity, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = videorepo.init_repo(Path("projects/series"), "wc2728", "en")
    assert result.commit_error is None
    assert "wc2728/project.yaml" in _git(tmp_path / "projects" / "series", "ls-files").splitlines()
    new = videorepo.create_video(Path("projects/series/wc2829"))
    videorepo.commit_paths(Path("projects/series"), [new], "add")
    assert _git(tmp_path / "projects" / "series", "show", "--name-only", "--format=", "HEAD") == "wc2829/project.yaml"


def test_refusals_are_spanish_in_spanish(tmp_path, git_identity, monkeypatch, capsys):
    monkeypatch.setattr(i18n, "LOCALE", "es")
    videorepo.init_repo(tmp_path / "r", None, "es")
    assert cli.main(["init-video-repo", str(tmp_path / "r")]) == 1
    assert "ya es un repositorio git" in capsys.readouterr().err
    (tmp_path / "f").write_text("x")
    assert cli.main(["new-video", str(tmp_path / "f")]) == 1
    assert "es un fichero" in capsys.readouterr().err
    videorepo.create_video(tmp_path / "v")
    assert cli.main(["new-video", str(tmp_path / "v")]) == 1
    assert "ya existe" in capsys.readouterr().err
