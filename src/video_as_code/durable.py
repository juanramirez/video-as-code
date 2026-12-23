"""Files that survive the machine going off halfway: a file is written
under another name and renamed when it's all there, so one with its real
name is always whole."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

_SCRATCH = re.compile(r"tmp-(\d+)-")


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


@contextmanager
def scratch_dir(parent: Path) -> Iterator[Path]:
    """A temporary folder in `parent`, removed on the way out - and, when
    the process that made one was cut before that, by the next one here.
    Its name says whose it is: several renders can share `parent`."""
    for old in parent.iterdir():
        made_by = _SCRATCH.match(old.name)
        if made_by and old.is_dir() and not _running(int(made_by.group(1))):
            shutil.rmtree(old, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=f"tmp-{os.getpid()}-") as name:
        yield Path(name)


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass  # (someone else's)
    return True
