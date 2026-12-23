"""Files that survive the machine going off halfway: a file is written
under another name and renamed when it's all there, so one with its real
name is always whole."""
from __future__ import annotations

import os

from pathlib import Path


def unfinished(path: Path) -> Path:
    """The name a file is written under until it's whole. The extension
    stays last: ffmpeg and melt pick the output format from it."""
    return path.with_name(f"{path.stem}.part{path.suffix}")


def write_text(path: Path, text: str) -> None:
    """`path.write_text` that leaves either what was there or all of
    `text`: written aside, on the disk, then renamed."""
    path = path.resolve()  # (a link stays a link)
    part = path.with_name(f".{path.name}.{os.getpid()}.part")
    try:
        with part.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        part.replace(path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
