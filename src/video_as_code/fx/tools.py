"""`video-as-code effect preview|frames|check`: an effect drawn on two
pictures, without a project."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

import yaml

from .. import probe, xmlgen
from ..errors import KdenliveAsCodeError
from ..i18n import msg
from ..schema import load_and_resolve
from . import default_duration, definition, service

WIDTH, HEIGHT, FPS = 1280, 720, 25
SHEET_FRAMES = 9
JUMP = 25  # a frame next to an end this far from it (mean of 0..255) is a jump
# (lavfi sources with something to see moving in every part of the frame)
_SAMPLES = {"from": f"testsrc2=s={WIDTH}x{HEIGHT}", "to": f"smptehdbars=s={WIDTH}x{HEIGHT}"}


class EffectError(KdenliveAsCodeError):
    pass


def _run(command: list[str], env=None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, env=env, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EffectError(msg("effect.failed", what=command[0], problem=str(exc))) from exc


def _ffmpeg(*args: str) -> bytes:
    result = _run(["ffmpeg", "-y", "-v", "error", *args], env=probe.melt_env())
    if result.returncode:
        raise EffectError(msg("effect.failed", what="ffmpeg", problem=result.stderr.decode(errors="replace").strip()[-500:]))
    return result.stdout


def _kind(name: str, base: Path) -> str:
    path = definition.find(name, base)
    effect = None if path is None else definition.load(path, [])
    return "transition" if effect is None else effect.kind  # (service() says what's wrong)


def _render(name: str, params: dict, source: Optional[str], target: Optional[str], work: Path) -> tuple[Path, int]:
    """The effect alone, over `source` and `target`, as `work`/out.mp4; (that, its frames)."""
    base = Path.cwd()
    kind = _kind(name, base)
    pictures = []
    for key, given in (("from", source), ("to", target)):
        if given is None:
            path = work / f"{key}.png"
            _ffmpeg("-f", "lavfi", "-i", _SAMPLES[key], "-frames:v", "1", str(path))
        else:
            path = Path(given).resolve()
            if not path.is_file():
                raise EffectError(msg("effect.no_file", path=given))
        pictures.append(str(path))
    duration = default_duration(name, base)
    errors: list[str] = []
    made = service(name, params, kind=kind, base=base, width=WIDTH, height=HEIGHT, fps=FPS, duration=duration,
                   ctx=name, errors=errors)
    if made is None:
        raise EffectError("\n".join(errors))
    properties = dict(made.properties)
    clip = {"start": 0, "duration": duration}
    project: dict = {
        "project": {"id": "effect", "title": name, "fps": FPS, "width": WIDTH, "height": HEIGHT},
        "bin": [{"id": "a", "path": pictures[0]}, {"id": "b", "path": pictures[1]}],
    }
    if kind == "transition":
        project["timeline"] = {"tracks": [{"type": "video", "name": track, "clips": [{"clip": clip_id, **clip}]}
                                          for track, clip_id in (("A", "a"), ("B", "b"))]}
        project["transitions"] = [{"type": f"melt/{made.service}", "track_a": "A", "track_b": "B", "start": 0,
                                   "end": duration, "properties": properties}]
    else:
        project["timeline"] = {"tracks": [{"type": "video", "clips": [{"clip": "a", **clip, "melt": [{made.service: properties}]}]}]}
    source_path = work / "project.yaml"
    source_path.write_text(yaml.safe_dump(project, allow_unicode=True), encoding="utf-8")
    xml = work / "project.kdenlive"
    resolved = load_and_resolve(source_path)
    xmlgen.write(resolved, xml)
    melt = probe.find_melt()
    if melt is None:
        raise EffectError(msg("effect.failed", what="melt", problem=msg("effect.no_melt")))
    video = work / "out.mp4"
    result = _run([melt, str(xml), "-consumer", f"avformat:{video}", "crf=18"], env=probe.melt_env())
    said = result.stderr.decode(errors="replace")
    # (a plugin that can't draw renders black and says so; melt still "succeeds")
    if result.returncode or not video.is_file() or "frei0r.gl" in said:
        raise EffectError(msg("effect.failed", what="melt", problem=said.strip()[-800:]))
    return video, resolved.fps.seconds_to_frames(duration)


def preview(name: str, params: dict, source: Optional[str], target: Optional[str], output: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="vac-effect-") as folder:
        video, _ = _render(name, params, source, target, Path(folder))
        shutil.move(str(video), str(output))


def frames(name: str, params: dict, source: Optional[str], target: Optional[str], output: Path) -> list[str]:
    """A sheet of SHEET_FRAMES frames, each with its `p`; returns the warnings."""
    with tempfile.TemporaryDirectory(prefix="vac-effect-") as folder:
        work = Path(folder)
        video, count = _render(name, params, source, target, work)
        warnings = []
        width, height = 64, 36
        for p, ends in ((0, (0, 1)), (1, (count - 1, count - 2))):
            if count < 3:
                break
            data = _ffmpeg("-i", str(video), "-vf",
                           f"select='eq(n\\,{ends[0]})+eq(n\\,{ends[1]})',scale={width}:{height}",
                           "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
            size = width * height * 3
            jump = sum(abs(a - b) for a, b in zip(data[:size], data[size:2 * size])) / size
            if jump > JUMP:
                warnings.append(msg("effect.jump", p=p, mean=round(jump)))
        for k in range(SHEET_FRAMES):
            p = k / (SHEET_FRAMES - 1)
            label = f"p={p:g}"
            _ffmpeg("-i", str(video), "-vf",
                    f"select='eq(n\\,{round(p * (count - 1))})',scale=426:240,"
                    f"drawtext=text='{label}':x=8:y=8:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=5",
                    "-frames:v", "1", str(work / f"sheet{k}.png"))
        sheet = work / "sheet.png"
        _ffmpeg("-i", str(work / "sheet%d.png"), "-vf", "tile=3x3:padding=6:color=0x808080", "-frames:v", "1", str(sheet))
        shutil.move(str(sheet), str(output))
    return warnings


def check(path: Path) -> tuple[Optional[str], list[str]]:
    """(the effect's name, []) for a definition that's right, else (None, what's wrong)."""
    errors: list[str] = []
    effect = definition.load(path.resolve(), errors)
    return (None if effect is None else effect.name), errors
