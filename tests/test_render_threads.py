"""`render --threads`: how many frames melt processes at once
(`real_time=-N`) - the same picture, sooner."""
from __future__ import annotations

import dataclasses
import os
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from video_as_code import cli, gallery, probe, splitrender, threads

from test_cli import _write_simple_project


def _xml(*services: str, tag: str = "filter") -> ET.Element:
    root = ET.Element("mlt")
    for service in services:
        ET.SubElement(ET.SubElement(root, tag), "property", {"name": "mlt_service"}).text = service
    return root


def _project(filters=(), transitions=()):
    """The parts of a resolved project `threads.auto` reads."""
    clip = SimpleNamespace(melt_filters=tuple(SimpleNamespace(service=s) for s in filters))
    return SimpleNamespace(
        tracks=[SimpleNamespace(placements=[clip])],
        melt_transitions=[SimpleNamespace(melt=SimpleNamespace(service=s)) for s in transitions],
        bin_clips=[],
    )


@pytest.mark.parametrize("cores, expected", [(1, 1), (2, 2), (4, 4), (8, 4), (21, 4)])
def test_auto_is_the_cores_available_up_to_four(monkeypatch, cores, expected):
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(cores)), raising=False)
    assert threads.auto(_xml("lift_gamma_gain"), _project()) == (expected, None)


def test_a_number_is_taken_as_written(monkeypatch):
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {0, 1}, raising=False)
    assert threads.parse("6") == 6
    assert threads.parse("auto") is None


@pytest.mark.parametrize("service", ["dust", "lines", "oldfilm", "frei0r.delaygrab", "frei0r.3dflippo",
                                     "frei0r.glitch0r", "avfilter.yadif",
                                     "deshake", "freeze", "grain"])
@pytest.mark.parametrize("tag", ["filter", "transition", "link"])
def test_auto_takes_one_thread_with_a_service_not_checked(monkeypatch, service, tag):
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(8)), raising=False)
    assert threads.auto(_xml("volume", service, tag=tag), _project()) == (1, service)


@pytest.mark.parametrize("project, named", [
    (_project(filters=["volume"]), "melt: volume"),
    (_project(transitions=["luma"]), "melt/luma"),
])
def test_auto_takes_one_thread_with_anything_written_as_melt(monkeypatch, project, named):
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(8)), raising=False)
    assert threads.auto(_xml("volume"), project) == (1, named)


def test_a_nested_sequence_counts_too(monkeypatch):
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(8)), raising=False)
    outer = _project()
    outer.bin_clips = [SimpleNamespace(sequence=_project(filters=["volume"]))]
    assert threads.auto(_xml("volume"), outer) == (1, "melt: volume")


def test_the_gpu_effects_and_transitions_of_our_own_take_the_threads(monkeypatch):
    """gl:, fx: and ink_flip: glfilter on a clip, gltransition between two."""
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(8)), raising=False)
    project = _project(filters=["frei0r.glfilter"], transitions=["frei0r.gltransition"])
    assert threads.auto(_xml("frei0r.glfilter", "frei0r.gltransition"), project) == (4, None)


def test_render_says_why_auto_took_one_thread(tmp_path: Path, assets_dir: Path, monkeypatch, capsys):
    monkeypatch.setattr(probe, "find_melt", lambda: "melt")
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(8)), raising=False)
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        Path(cmd[cmd.index("-consumer") + 1].removeprefix("avformat:")).write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    monkeypatch.setattr(threads, "SAFE", frozenset())
    yaml_path = _write_simple_project(tmp_path, assets_dir)

    assert cli.main(["render", str(yaml_path), "-o", str(tmp_path / "out.mp4")]) == 0
    assert not [a for a in seen[-1] if a.startswith("real_time")]
    assert "--threads" in capsys.readouterr().err


def test_one_thread_adds_nothing_to_the_melt_command():
    assert threads.melt_args(1) == []
    assert threads.melt_args(4) == ["real_time=-4"]


@pytest.mark.parametrize("value", ["0", "-2", "best", "1.5"])
def test_a_wrong_value_is_refused(tmp_path: Path, assets_dir: Path, capsys, value):
    yaml_path = _write_simple_project(tmp_path, assets_dir)
    with pytest.raises(SystemExit):
        cli.main(["render", str(yaml_path), f"--threads={value}"])
    assert "auto" in capsys.readouterr().err


@pytest.mark.parametrize("flags, expected", [([], ["real_time=-4"]), (["--threads", "1"], []),
                                             (["--threads", "7"], ["real_time=-7"])])
def test_render_hands_melt_the_threads(tmp_path: Path, assets_dir: Path, monkeypatch, flags, expected):
    monkeypatch.setattr(probe, "find_melt", lambda: "melt")
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(8)), raising=False)
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        Path(cmd[cmd.index("-consumer") + 1].removeprefix("avformat:")).write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    yaml_path = _write_simple_project(tmp_path, assets_dir)

    assert cli.main(["render", str(yaml_path), "-o", str(tmp_path / "out.mp4"), *flags]) == 0
    assert [a for a in seen[-1] if a.startswith("real_time")] == expected


def _frame_hashes(video: Path) -> str:
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v", "-f", "framemd5", "-"],
                          capture_output=True, text=True, check=True).stdout


def _split(yaml_path: Path, out: Path, count: str) -> int:
    return cli.main(["render", str(yaml_path), "-o", str(out), "--split", "--max-mem", "1", "--threads", count])


def test_the_picture_is_the_same_and_the_segments_are_reused(tmp_path: Path, assets_dir: Path, melt, monkeypatch, capsys):
    exe, extra_env = melt
    monkeypatch.setattr(probe, "find_melt", lambda: exe)
    for k, v in extra_env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(splitrender, "PROGRESS_FILE", tmp_path / "progress.json")
    yaml_path = _write_simple_project(tmp_path, assets_dir)

    for count in ("1", "4"):
        assert cli.main(["render", str(yaml_path), "-o", str(tmp_path / f"t{count}.mp4"), "--threads", count]) == 0
    assert _frame_hashes(tmp_path / "t1.mp4") == _frame_hashes(tmp_path / "t4.mp4")

    assert _split(yaml_path, tmp_path / "s4.mp4", "4") == 0
    capsys.readouterr()
    cache = tmp_path / splitrender.CACHE_DIR
    before = {p.name: p.stat().st_mtime_ns for p in cache.glob("*.mkv")}
    assert _split(yaml_path, tmp_path / "s1.mp4", "1") == 0
    assert before and {p.name: p.stat().st_mtime_ns for p in cache.glob("*.mkv")} == before


def test_split_segments_get_the_threads_and_room_for_them(tmp_path: Path, assets_dir: Path, monkeypatch):
    seen = []
    monkeypatch.setattr(probe, "find_melt", lambda: "melt")
    monkeypatch.setattr(splitrender, "PROGRESS_FILE", tmp_path / "progress.json")
    monkeypatch.setattr(splitrender, "_scope_available", lambda: True)
    real_popen = subprocess.Popen

    def popen(cmd, *args, **kwargs):
        if "-consumer" not in cmd:  # (ffprobe and the like run as ever)
            return real_popen(cmd, *args, **kwargs)
        seen.append(cmd)
        return _Done()

    monkeypatch.setattr(splitrender.subprocess, "Popen", popen)
    monkeypatch.setattr(splitrender, "_run_melt_with_progress", lambda cmd, env, on_frame: (seen.append(cmd), (1, "stop"))[1])
    yaml_path = _write_simple_project(tmp_path, assets_dir)

    caps = {}
    for count in ("1", "4"):
        seen.clear()
        assert _split(yaml_path, tmp_path / "out.mp4", count) == 1
        audio, segment = seen
        assert not [a for a in audio if a.startswith("real_time")]
        assert [a for a in segment if a.startswith("real_time")] == ([] if count == "1" else ["real_time=-4"])
        caps[count] = int(next(a for a in segment if a.startswith("MemoryMax=")).removeprefix("MemoryMax=").rstrip("M"))
    assert caps["4"] - caps["1"] == 3 * splitrender.THREAD_MB


def _entry_fields() -> dict:
    """An Entry with only what _render reads filled in."""
    return {f.name: "" for f in dataclasses.fields(gallery.Entry)
            if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING} | {"project": "p"}


def test_a_gallery_preview_takes_one_thread(tmp_path: Path, monkeypatch):
    """The gallery renders several previews at once already."""
    seen = []
    monkeypatch.setattr(gallery, "_run", lambda cmd, cwd, timeout: (seen.append(cmd), subprocess.CompletedProcess(cmd, 1, "", "x"))[1])
    gallery._render(gallery.Entry(**_entry_fields()), {}, tmp_path, tmp_path / "out.mp4")
    assert seen[0][seen[0].index("--threads") + 1] == "1"


class _Done:
    def wait(self, timeout=None):
        return 1

    def kill(self):
        pass

    def poll(self):
        return 1
