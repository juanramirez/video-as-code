"""`video-as-code init-video-repo` and `new-video`: a git repository for video work, and a video's folder
with a `project.yaml` that validates.

A repository holds one video or several (a series); this module does not decide that. It writes the
files (a `.gitignore` that keeps raw media and renders out, a README, the skeleton YAML), runs `git`
and, when asked, `gh` - always for a *private* GitHub repository: a project's YAML names shared albums
and links. Nothing here asks questions or prints: that is cli.py's. Failures are `VideoRepoError`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .errors import KdenliveAsCodeError


class VideoRepoError(KdenliveAsCodeError):
    """What went wrong making a repository or a video folder (the message says what)."""


_MEDIA = ("mp4", "mov", "mkv", "wav", "mp3", "m4a", "webm", "opus", "gif", "jpeg", "jpg", "png")

_GITIGNORE_TAIL = """\
# Build artifacts: regenerated deterministically with `video-as-code build`.
*.kdenlive
.titles/
__pycache__/

# Render caches and logs, all regenerated on demand
.boomerang_cache/
.render_cache/
.render_split.*/
.proxies/
melt_split*.log

# video-as-code fetch/derive: album file names already looked up, and clips generated with ffmpeg
.fetch_cache/
.derived/

# Renders and comparison sheets
output/

# Local tooling and scratch
.tools/
*.tmp

# Each video's working data (.work/) is not versioned - only the scripts that make it and the small JSON.
**/.work/**
!**/.work/**/
!**/.work/**/*.py
!**/.work/**/*.sh
!**/.work/**/*.js
!**/.work/segments.json
!**/.work/cuts.json
!**/.work/stills.json

# Google Takeout exports (GBs of personal photos)
*.zip
**/takeout/
"""


def gitignore_text() -> str:
    media = "\n".join(f"*.{e}" for e in _MEDIA)
    capitals = "\n".join(f"*.{e.upper()}" for e in _MEDIA)
    return (
        "# Raw footage: large binary source media, not versioned.\n" + media + "\n*.part\n"
        "# the same in capitals (cameras name files IMG_0055.JPG)\n" + capitals + "\n\n" + _GITIGNORE_TAIL
    )


_README = {
    "en": """\
# {name}

Videos made with [video-as-code](https://github.com/juanramirez/video-as-code): each folder with a
`project.yaml` is one video.

**Keep this repository's remote private.** A project's YAML names shared albums and links, and they
must stay out of public view.

```sh
video-as-code fetch FOLDER/project.yaml      # download the album items and links the video uses
video-as-code validate FOLDER/project.yaml   # check it without rendering
video-as-code render FOLDER/project.yaml     # render it
```

Only the video's "code" is versioned - the YAML, `sources.lock.yaml`, scripts and logs. The `.gitignore`
leaves out raw footage (video, audio, pictures), renders (`output/`), caches and working data
(`.work/`, except its scripts).
""",
    "es": """\
# {name}

Vídeos hechos con [video-as-code](https://github.com/juanramirez/video-as-code): cada carpeta con un
`project.yaml` es un vídeo.

**Mantén privado el remoto de este repositorio.** El YAML de un proyecto nombra álbumes y enlaces
compartidos, y no deben quedar a la vista de todos.

```sh
video-as-code fetch CARPETA/project.yaml      # descarga los elementos del álbum y los enlaces que usa el vídeo
video-as-code validate CARPETA/project.yaml   # lo comprueba sin renderizar
video-as-code render CARPETA/project.yaml     # lo renderiza
```

Solo se versiona el «código» del vídeo: el YAML, `sources.lock.yaml`, los scripts y los registros. El
`.gitignore` deja fuera el material en bruto (vídeo, audio, imágenes), los renders (`output/`), las cachés
y los datos de trabajo (`.work/`, salvo sus scripts).
""",
}


def readme_text(name: str, lang: str) -> str:
    return _README.get(lang, _README["en"]).format(name=name)


def project_skeleton(title: str) -> str:
    return f"""\
# A new video. Next to this file: its clips (or `source:` names of a Google Photos album), its music.
project:
  id: video
  title: {title}
  fps: 30
  width: 1920
  height: 1080
  # sources:
  #   album: <the shared album with this video's photos and clips>   # keep it out of anything public

# What the video uses, by name: {{id: photo, path: photo.jpg}}, {{id: song, url: https://...}}
bin: []

# What plays when: tracks of clips, {{clip: photo, start: 0, duration: 3}}
timeline:
  tracks: []
"""


def repo_root(path: Path) -> Optional[Path]:
    """The nearest folder, `path` itself included and going up, that has a `.git` (a folder, or the file a
    worktree has); None if there is none."""
    path = path.resolve()
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder
    return None


def create_video(folder: Path) -> Path:
    if folder.exists() and not folder.is_dir():
        raise VideoRepoError(f"'{folder}' is a file, not a folder")
    target = folder / "project.yaml"
    if target.exists():
        raise VideoRepoError(f"'{target}' already exists")
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text(project_skeleton(folder.resolve().name), encoding="utf-8")
    return target
