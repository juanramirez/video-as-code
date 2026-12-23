"""A machine that goes off halfway: what's left behind is never taken for
finished, and running the same command again picks up where it can."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from video_as_code import cli, durable, sources_lock, splitrender, upscale
from test_render_stretch import project  # noqa: F401  (a fixture)


@pytest.mark.parametrize("split", [[], ["--split"]])
def test_a_render_cut_while_writing_the_video_leaves_the_one_there_was(project, tmp_path, monkeypatch, split):
    output = tmp_path / "video.mp4"
    output.write_bytes(b"the earlier video")
    real = subprocess.run

    def cut(cmd, *args, **kwargs):
        joining = cmd[0] == "ffmpeg" and "concat" in cmd
        rendering = not split and "-consumer" in cmd
        if joining or rendering:
            target = cmd[-1] if joining else next(a for a in cmd if a.startswith("avformat:"))[len("avformat:"):]
            Path(target).write_bytes(b"half a video")
            raise KeyboardInterrupt  # (the power goes)
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", cut)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["render", str(project), "-o", str(output), *split])

    assert output.read_bytes() == b"the earlier video"


def test_the_sound_is_kept_as_soon_as_it_is_done_not_at_the_end(project, tmp_path, monkeypatch, capsys):
    real = splitrender._run_melt_with_progress
    sound = tmp_path / splitrender.CACHE_DIR
    segments = []

    def cut(*args, **kwargs):
        segments.append(1)
        if len(segments) == 2:  # the sound, which runs alongside, has had time to finish
            deadline = time.monotonic() + 30
            while not list(sound.glob("*audio.key")) and time.monotonic() < deadline:
                time.sleep(0.1)
            raise KeyboardInterrupt
        return real(*args, **kwargs)

    monkeypatch.setattr(splitrender, "_run_melt_with_progress", cut)
    command = ["render", str(project), "-o", str(tmp_path / "video.mp4"), "--split", "--max-mem", "1"]
    with pytest.raises(KeyboardInterrupt):
        cli.main(command)
    assert list(sound.glob("*audio.wav")) and list(sound.glob("*audio.key"))

    monkeypatch.setattr(splitrender, "_run_melt_with_progress", real)
    capsys.readouterr()
    assert cli.main(command) == 0
    assert "Sound: unchanged" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["lock", "segment key"])
def test_a_write_cut_halfway_leaves_the_file_as_it_was(tmp_path, monkeypatch, name):
    path = tmp_path / sources_lock.LOCK_NAME
    if name == "lock":
        def write(value):
            sources_lock.write(tmp_path, {"a.jpg": {"media_id": value}})
    else:
        def write(value):
            durable.write_text(path, value)
    write("first")
    before = path.read_text(encoding="utf-8")

    def cut(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "fsync", cut)  # (the power goes before it's all on disk)
    with pytest.raises(KeyboardInterrupt):
        write("second")

    assert path.read_text(encoding="utf-8") == before
    assert list(tmp_path.iterdir()) == [path]


@pytest.fixture
def esrgan(tmp_path, monkeypatch):
    """A stand-in Real-ESRGAN that copies the frame and notes each one; a
    file `fail` makes its second frame fail, `hang` its first call hang."""
    exe = tmp_path / "esrgan.py"
    exe.write_text(f"""#!{sys.executable}
import shutil, sys, time
from pathlib import Path
here = Path(__file__).parent
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
with (here / "calls").open("a") as log:
    log.write(args["-i"] + "\\n")
calls = len((here / "calls").read_text().splitlines())
if (here / "hang").exists() and calls == 1:
    time.sleep(60)
if (here / "fail").exists() and calls == 2:
    sys.exit("gone")
shutil.copy(args["-i"], args["-o"])
""", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("VIDEO_AS_CODE_REALESRGAN", str(exe))
    gif = tmp_path / "three.gif"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=32x32:rate=3:duration=1", str(gif)],
                   check=True)
    return tmp_path, gif, lambda: len((tmp_path / "calls").read_text().splitlines())


def test_an_upscale_that_stopped_goes_on_from_its_last_frame(esrgan):
    folder, gif, calls = esrgan
    output = folder / "a-0123456789.gif"
    (folder / "fail").touch()
    with pytest.raises(upscale.UpscaleError):
        upscale.upscale("a", gif, output)
    (folder / "fail").unlink()

    upscale.upscale("a", gif, output)

    assert calls() == 4  # one done, one failed, then only the two missing
    assert sorted(p.name for p in folder.iterdir()) == ["a-0123456789.gif", "calls", "esrgan.py", "three.gif"]


def test_a_hung_upscale_is_killed_and_tried_again(esrgan, monkeypatch):
    folder, gif, calls = esrgan
    monkeypatch.setattr(upscale, "_TIMEOUT_PER_FRAME_S", 3)
    (folder / "hang").touch()

    upscale.upscale("a", gif, folder / "a-0123456789.gif")

    assert calls() == 4  # the hung one, and the three


def test_the_temporary_folders_of_a_run_that_was_cut_are_removed(tmp_path):
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait()
    orphan = tmp_path / f"tmp-{ended.pid}-orphan"
    running = tmp_path / f"tmp-{os.getppid()}-running"
    other = tmp_path / "tmpxyz"
    for folder in (orphan, running, other):
        folder.mkdir()

    with durable.scratch_dir(tmp_path) as mine:
        assert mine.is_dir() and mine.parent == tmp_path

    assert sorted(tmp_path.iterdir()) == sorted([running, other])


def test_a_split_render_removes_what_a_cut_one_left(project, tmp_path):
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait()
    orphan = tmp_path / splitrender.CACHE_DIR / f"tmp-{ended.pid}-orphan"
    orphan.mkdir(parents=True)

    assert cli.main(["render", str(project), "-o", str(tmp_path / "video.mp4"), "--split"]) == 0

    assert not orphan.exists()
