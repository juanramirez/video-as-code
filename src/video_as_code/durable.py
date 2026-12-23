"""Files that survive the machine going off halfway: a file is written
under another name and renamed when it's all there, so one with its real
name is always whole."""
from __future__ import annotations

from pathlib import Path


def unfinished(path: Path) -> Path:
    """The name a file is written under until it's whole. The extension
    stays last: ffmpeg and melt pick the output format from it."""
    return path.with_name(f"{path.stem}.part{path.suffix}")
