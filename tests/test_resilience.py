"""A machine that goes off halfway: what's left behind is never taken for
finished, and running the same command again picks up where it can."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from video_as_code import cli, splitrender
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
