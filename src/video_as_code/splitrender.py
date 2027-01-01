"""`render --split`: rendering a project in pieces, for machines without
the RAM to render it in one melt run.

melt builds every producer in the file when it loads it, and keeps every
still it has decoded cached until it exits, so a long project with many
full-resolution photos needs gigabytes just to start - more than a
laptop can spare. Rendered here instead:

- the PICTURE in segments, each from a copy of the project trimmed to the
  clips that segment touches (everything else becomes a <blank> of the
  same length, so not a frame moves - trim()), rendered with the same
  in=/out= it would have had in the whole project, then concatenated
  without re-encoding;
- the SOUND in ONE run over the whole length, from a copy trimmed to the
  clips that make sound (trim(audio_only=True)), in parallel with the
  picture, muxed in at the end. Every melt run restarts every audio
  filter, so rendering sound in segments made a time-stretched song
  (`preserve_pitch`) click and warble at every seam.

Segment sizes vary with what each stretch of the timeline holds (plan()):
long where few clips play, short where crossfades pile many up. Each
melt start costs seconds (loading the project, opening its files), which
with fixed 10-frame segments was a large part of the whole render on a
real project; a segment's memory, though, grows with every clip it plays
- estimate_mb(), a deliberately cautious model fitted on measured runs.

Segments are aligned power-of-two blocks (MIN_FRAMES * 2^k frames,
starting at a multiple of their own size), split in halves until each
fits the memory budget. A block's size so depends only on what it
contains, so editing one clip changes the segments around it and no
others - and every segment's render is cached under a key of its trimmed
project and the files it uses (segment_key()), so a re-render only
re-renders what changed.

Each melt runs inside a `systemd-run --user --scope` with a memory cap
when available: if the estimate is wrong and it still runs out, only that
melt dies, not the terminal or the desktop session.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import durable, gltransitions, probe
from .errors import KdenliveAsCodeError
from .i18n import msg
from .threads import melt_args as thread_args

# smallest and largest segment, in frames (largest = MIN_FRAMES * 2^7)
MIN_FRAMES = 10
MAX_FRAMES = MIN_FRAMES * 128
# clips this many frames either side of a segment are kept in its trimmed
# copy too (transitions and fades reaching into it)
MARGIN = 60
CACHE_DIR = ".render_cache"
_SEGMENT_PREFIX = "split_"
_ENCODE = ["vcodec=libx264", "acodec=pcm_s16le"]

# --- memory model -------------------------------------------------------------
# Fitted on peak RSS of melt runs on a real project (a 320x180 preview,
# 156 tracks, ~150 clips; 10- and 300-frame segments): a baseline, plus
# per clip PLAYED in the segment (melt opens every producer at load but
# only decodes, and caches, what it actually plays): ~16-20 bytes per
# pixel of a still (decoded, converted and scaled copies, all kept until
# melt exits) and ~40 per pixel of a video frame (decoder and frame
# buffers), plus a few MB per video. Rounded up: an overestimate only
# makes segments shorter, an underestimate gets melt killed.
_BASE_MB = 150
_STILL_BYTES_PER_PX = 20
_VIDEO_BYTES_PER_PX = 45
_VIDEO_MB = 8
_OTHER_MB = 5
# every track composites a frame of the profile's size
_TRACK_BYTES_PER_PX = 4


class SplitRenderError(KdenliveAsCodeError):
    pass


@dataclass(frozen=True)
class Segment:
    first: int  # frames, inclusive
    last: int
    est_mb: int

    @property
    def frames(self) -> int:
        return self.last - self.first + 1


# --- trimming -----------------------------------------------------------------


def _entry_length(entry: ET.Element, by_id: dict[str, ET.Element]) -> int:
    i, o = entry.get("in"), entry.get("out")
    if i is None or o is None:
        producer = by_id[entry.get("producer")]
        i = i if i is not None else producer.get("in", "0")
        o = o if o is not None else producer.get("out")
    return int(o) - int(i) + 1


def _placements(root: ET.Element) -> dict[str, list[tuple[int, int, int]]]:
    """Where each playlist's frames are on the whole timeline: playlist id
    -> [(offset, first, last)] - its local frames first..last play at
    offset + local. One (0, whole) for a plain project; a project in
    several files (parts.py) has its parts' sequences nested, each a
    tractor placed in its parent's track by an entry (in, out at a local
    position), so its playlists count from the part's own start."""
    by_id = {e.get("id"): e for e in root if e.get("id")}
    wrapper = next((t for t in root.findall("tractor")
                    if any(p.get("name") == "kdenlive:projectTractor" for p in t.findall("property"))), None)
    top = wrapper.find("track").get("producer") if wrapper is not None and wrapper.find("track") is not None else None

    def playlists_of(sequence_id: str) -> list[str]:
        out = []
        for track in by_id[sequence_id].findall("track"):
            t = by_id.get(track.get("producer"))
            if t is not None and t.tag == "tractor":
                out += [x.get("producer") for x in t.findall("track")]
        return out

    places: dict[str, list[tuple[int, int, int]]] = {}
    pending = [(top, 0, 0, 1 << 40)] if top in by_id else []
    seen_sequences = set()
    while pending:
        seq, offset, lo, hi = pending.pop()
        seen_sequences.add(seq)
        for pid in playlists_of(seq):
            places.setdefault(pid, []).append((offset, lo, hi))
            pos = 0
            for child in by_id[pid] if pid in by_id else []:
                if child.tag == "blank":
                    pos += int(child.get("length"))
                elif child.tag == "entry":
                    n = _entry_length(child, by_id)
                    nested = by_id.get(child.get("producer"))
                    if nested is not None and nested.tag == "tractor":
                        first_in = int(child.get("in") or nested.get("in") or 0)
                        a, b = max(pos, lo), min(pos + n - 1, hi)
                        if a <= b:  # (the part of it this window sees)
                            pending.append((nested.get("id"), offset + pos - first_in, a - pos + first_in, b - pos + first_in))
                    pos += n
    # any playlist not reached that way (no project tractor: a plain or
    # hand-made file) on the whole timeline, as before
    for playlist in root.findall("playlist"):
        if playlist.get("id") != "main_bin" and playlist.get("id") not in places:
            places[playlist.get("id")] = [(0, 0, 1 << 40)]
    return places


def _timeline_entries(root: ET.Element) -> list[tuple[int, int, str]]:
    """(first frame, last frame, producer id) of every playlist entry, on
    the whole timeline (a part's, where it plays - _placements)."""
    by_id = {e.get("id"): e for e in root if e.get("id")}
    places = _placements(root)
    entries = []
    for playlist in root.findall("playlist"):
        if playlist.get("id") == "main_bin":
            continue
        pos = 0
        for child in playlist:
            if child.tag == "blank":
                pos += int(child.get("length"))
            elif child.tag == "entry":
                n = _entry_length(child, by_id)
                for offset, lo, hi in places.get(playlist.get("id"), []):
                    a, b = max(pos, lo), min(pos + n - 1, hi)
                    if a <= b:
                        entries.append((offset + a, offset + b, child.get("producer")))
                pos += n
    return entries


def trim(root: ET.Element, first: int, last: int, audio_only: bool = False, margin: int = MARGIN) -> ET.Element:
    """A copy of the project keeping only what frames first..last need:
    every playlist entry entirely outside [first - margin, last + margin]
    becomes a <blank> of the same length (so nothing moves and the copy
    renders with the same in=/out=), and producers no longer referenced
    are dropped - from the main_bin playlist too. With `audio_only`, every
    playlist only feeding picture (its track hides audio) is blanked
    whole as well."""
    root = copy.deepcopy(root)
    lo, hi = first - margin, last + margin
    by_id = {e.get("id"): e for e in root if e.get("id")}
    picture_only = (
        {t.get("producer") for tr in root.findall("tractor") for t in tr.findall("track") if t.get("hide") == "audio"}
        if audio_only
        else set()
    )
    places = _placements(root)
    for playlist in root.findall("playlist"):
        if playlist.get("id") == "main_bin":
            continue
        blank_all = playlist.get("id") in picture_only
        pos = 0
        for i, child in enumerate(list(playlist)):
            if child.tag == "blank":
                pos += int(child.get("length"))
            elif child.tag == "entry":
                n = _entry_length(child, by_id)
                # (on the whole timeline: a part's playlist where its part plays)
                touches = any(
                    max(pos, a) <= min(pos + n - 1, b) and offset + max(pos, a) <= hi and offset + min(pos + n - 1, b) >= lo
                    for offset, a, b in places.get(playlist.get("id"), [(0, 0, 1 << 40)])
                )
                if blank_all or not touches:
                    playlist.remove(child)
                    playlist.insert(i, ET.Element("blank", length=str(n)))
                pos += n

    # an id only the main_bin playlist still references counts as unused
    main_bin = by_id.get("main_bin")
    used: set[str] = set()
    for playlist in root.findall("playlist"):
        if playlist is not main_bin:
            used |= {e.get("producer") for e in playlist.findall("entry")}
    for tractor in root.findall("tractor"):
        used |= {t.get("producer") for t in tractor.findall("track")}
    media = {e.get("id") for e in root if e.tag in ("producer", "chain")}
    drop = {m for m in media if m not in used and m != "producer_black"}
    for e in list(root):
        if e.tag in ("producer", "chain") and e.get("id") in drop:
            root.remove(e)
    if main_bin is not None:
        for e in list(main_bin.findall("entry")):
            if e.get("producer") in drop:
                main_bin.remove(e)
    return root


# --- cache keys ---------------------------------------------------------------


def _resource_path(text: str, base: Path) -> Path:
    # timewarp resources are "<speed>:<path>"
    if not os.path.isabs(text) and ":" in text:
        text = text.split(":", 1)[1]
    return Path(text) if os.path.isabs(text) else base / text


def _renumbered(root: ET.Element) -> ET.Element:
    """Every id renamed in document order: the generator numbers filters
    and producers globally, so adding a fade at the end renumbers the
    music's filters in every segment without changing a frame."""
    root = copy.deepcopy(root)
    ids: dict[str, str] = {}
    for e in root.iter():
        if e.get("id") is not None and e.get("id") not in ids:
            ids[e.get("id")] = f"id{len(ids)}"
    for e in root.iter():
        for attr in ("id", "producer"):
            if e.get(attr) in ids:
                e.set(attr, ids[e.get(attr)])
        if e.tag == "property" and e.text in ids:
            e.text = ids[e.text]
    return root


def _sound_items(root: ET.Element) -> list[bytes]:
    """One canonical string per sounding entry: absolute start, entry and
    producer, without ids or kdenlive:* bookkeeping properties."""
    by_id = {e.get("id"): e for e in root if e.get("id")}

    def canon(element: ET.Element) -> bytes:
        element = copy.deepcopy(element)
        for x in element.iter():
            x.attrib.pop("id", None)
            x.attrib.pop("producer", None)  # the producer itself is hashed right after its entry
            for c in [c for c in x if c.tag == "property" and (c.get("name") or "").startswith("kdenlive:")]:
                x.remove(c)
        return ET.tostring(element)

    items = []
    for playlist in root.findall("playlist"):
        if playlist.get("id") == "main_bin":
            continue
        pos = 0
        for child in playlist:
            if child.tag == "blank":
                pos += int(child.get("length"))
            elif child.tag == "entry":
                producer = by_id[child.get("producer")]
                n = _entry_length(child, by_id) if producer.tag != "tractor" else (
                    int(child.get("out", producer.get("out"))) - int(child.get("in", producer.get("in", "0"))) + 1
                )
                if producer.tag != "tractor":
                    items.append(b"%d\0" % pos + canon(child) + b"\0" + canon(producer))
                pos += n
    return sorted(items)  # track order doesn't matter for the summed sound


def segment_key(root: ET.Element, base: Path, extras: list[str], audio: bool = False) -> str:
    """Cache key of a trimmed segment: its XML (ids renumbered), the size
    and mtime of every file it reads (replacing a file under the same name
    invalidates it) and `extras` (frame range, encoder settings).

    For the one-pass sound (`audio`), the XML isn't hashed whole - picture
    edits change it (the lengths of the blanks left on picture tracks)
    without changing a sample - but every sounding entry (_sound_items)."""
    h = hashlib.sha256()
    if audio:
        # (on the original ids: _sound_items leaves them out anyway, and
        # needs to tell the main_bin playlist apart)
        profile = root.find("profile")
        if profile is not None:
            h.update(ET.tostring(profile))
        for item in _sound_items(root):
            h.update(b"\0" + item)
    else:
        h.update(ET.tostring(_renumbered(root)))
    for extra in extras:
        h.update(b"\0" + extra.encode())
    files = set()
    for prop in root.iter("property"):
        # (a shader: an upgraded one draws differently)
        if prop.get("name") in ("resource", "shader") and prop.text:
            path = _resource_path(gltransitions.unliteral(prop.text) if prop.get("name") == "shader" else prop.text, base)
            if path.is_file():
                files.add(path)
    for path in sorted(files):
        st = path.stat()
        h.update(f"\0{path}\0{st.st_size}\0{st.st_mtime_ns}".encode())
    return h.hexdigest()


# --- planning -----------------------------------------------------------------


def _frame_pixels(path: Path) -> int:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, timeout=60,
    ).stdout.strip().split(",")
    try:
        return int(out[0]) * int(out[1])
    except (ValueError, IndexError):
        return 1920 * 1080  # unknown: assume a full-HD frame


def producer_costs(root: ET.Element, base: Path) -> dict[str, float]:
    """Estimated MB each producer adds once melt plays it."""
    costs: dict[str, float] = {}
    pixels: dict[Path, int] = {}
    for e in root:
        if e.tag not in ("producer", "chain"):
            continue
        props = {p.get("name"): p.text for p in e.findall("property")}
        service = props.get("mlt_service") or ""
        resource = props.get("resource")
        if service in ("qimage", "pixbuf", "avformat", "avformat-novalidate", "timewarp") and resource:
            path = _resource_path(resource, base)
            if path not in pixels:
                pixels[path] = _frame_pixels(path) if path.is_file() else 0
            px = pixels[path]
            if service in ("qimage", "pixbuf"):
                costs[e.get("id")] = px * _STILL_BYTES_PER_PX / 1e6
            else:
                costs[e.get("id")] = _VIDEO_MB + px * _VIDEO_BYTES_PER_PX / 1e6
        else:
            costs[e.get("id")] = _OTHER_MB
    return costs


def frame_rate(root: ET.Element) -> tuple[int, int]:
    """The profile's frame rate as (num, den) - 30/1 if it says nothing."""
    profile = root.find("profile")
    if profile is None:
        return 30, 1
    return int(profile.get("frame_rate_num", 30)), int(profile.get("frame_rate_den", 1)) or 1


def concat_list(parts: list[Path], segments: list["Segment"], fps: tuple[int, int]) -> str:
    """The concat demuxer's list, each segment with its exact length
    (frames / fps). Without it the demuxer takes each file's own duration,
    which Matroska stores in milliseconds: a 10-frame segment at 30 fps is
    0.333 s instead of 0.3333..., so every join pulls the rest of the
    picture earlier - on a 567-segment render, 0.19 s against the sound by
    the end (2026-11-04)."""
    num, den = fps
    return "".join(f"file '{p.resolve()}'\nduration {seg.frames * den / num:.9f}\n" for p, seg in zip(parts, segments))


def baseline_mb(root: ET.Element) -> float:
    profile = root.find("profile")
    px = int(profile.get("width", 1920)) * int(profile.get("height", 1080)) if profile is not None else 1920 * 1080
    tracks = sum(len(t.findall("track")) for t in root.findall("tractor"))
    return _BASE_MB + tracks * px * _TRACK_BYTES_PER_PX / 1e6


def plan(
    total_frames: int,
    entries: list[tuple[int, int, str]],
    costs: dict[str, float],
    base_mb: float,
    budget_mb: float,
    max_frames: int = MAX_FRAMES,
) -> list[Segment]:
    """Segments covering frames 0..total_frames-1: aligned blocks of
    `max_frames` (MIN_FRAMES * 2^k), each halved (recursively) until its
    estimate - base_mb plus the cost of every producer played in it -
    fits budget_mb, or it is MIN_FRAMES long (rendered anyway, the best
    that can be done)."""

    def estimate(first: int, last: int) -> float:
        played = {pid for start, end, pid in entries if start <= last and end >= first}
        return base_mb + sum(costs.get(pid, 0.0) for pid in played)

    segments: list[Segment] = []

    def split(first: int, size: int) -> None:
        last = min(first + size - 1, total_frames - 1)
        if first > last:
            return
        est = estimate(first, last)
        if est <= budget_mb or size <= MIN_FRAMES:
            segments.append(Segment(first, last, round(est)))
            return
        split(first, size // 2)
        split(first + size // 2, size // 2)

    for start in range(0, total_frames, max_frames):
        split(start, max_frames)
    return segments


def default_budget_mb() -> int:
    """60% of the memory available right now (minus room for the sound
    pass running alongside), at least 600 MB; 2 GB where unknown."""
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            info = {line.split(":")[0]: line.split()[1] for line in fh}
        available_mb = int(info["MemAvailable"]) / 1024
    except (OSError, KeyError, ValueError):
        return 2048
    return max(600, int(available_mb * 0.6) - 200)


# --- running melt -------------------------------------------------------------


def _scope_available() -> bool:
    if os.environ.get("VIDEO_AS_CODE_NO_SCOPE") or not shutil.which("systemd-run"):
        return False
    try:
        return (
            subprocess.run(
                ["systemd-run", "--user", "--scope", "-q", "true"], capture_output=True, timeout=30
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


# the memory one more melt thread takes (measured: up to ~230 MB at 1080p)
THREAD_MB = 250


def _melt_command(melt: str, args: list[str], cap_mb: Optional[int]) -> list[str]:
    command = [melt, *args]
    if cap_mb is not None:
        command = ["systemd-run", "--user", "--scope", "-q", "-p", f"MemoryMax={cap_mb}M", "--", *command]
    return command


# Where a running render publishes how far it got, for anything that wants
# to show it (a progress bar in another window, say): one JSON file per
# user, the latest render's - {output, total, done, segment, segments,
# phase (render/audio/join/done/failed), started, updated (epoch seconds),
# pid, utc_offset (seconds)}. Written at most once a second, atomically.
PROGRESS_FILE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "video-as-code" / "render-progress.json"
_CURRENT_FRAME = re.compile(rb"Current Frame:\s*(\d+)")


class Progress:
    def __init__(self, output: Path, total_frames: int, path: Optional[Path] = None) -> None:
        self.path = path or PROGRESS_FILE
        self.state = {"output": str(Path(output).resolve()), "total": total_frames, "done": 0, "segment": 0,
                      "segments": 0, "phase": "render", "started": time.time(), "pid": os.getpid(),
                      # so a reader can show clock times in the renderer's own time zone
                      "utc_offset": time.localtime().tm_gmtoff}
        self._last_write = 0.0
        self._write(force=True)

    def update(self, done: int, segment: int, segments: int) -> None:
        self.state.update(done=done, segment=segment, segments=segments)
        self._write()

    def phase(self, name: str) -> None:
        self.state["phase"] = name
        self._write(force=True)

    def finish(self, phase: str = "done") -> None:
        if phase == "done":
            self.state["done"] = self.state["total"]
        self.phase(phase)

    def _write(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_write < 1:
            return
        self._last_write = now
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps({**self.state, "updated": now}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # showing progress is a nicety: never fail a render over it


# A melt that reports nothing for this long (seconds) is taken as hung and killed: a segment can take hours, but
# melt writes its progress all the time. VIDEO_AS_CODE_MELT_STALL_S overrides it.
MELT_STALL_S = 900.0


def _stall_seconds() -> float:
    try:
        return float(os.environ.get("VIDEO_AS_CODE_MELT_STALL_S", MELT_STALL_S))
    except ValueError:
        return MELT_STALL_S


def _kill_when_idle(proc: subprocess.Popen, stall_s: float, last_activity: Callable[[], float],
                    stalled: threading.Event) -> threading.Thread:
    """Starts a thread that kills `proc` once `last_activity()` (a time.monotonic() value) is `stall_s` old."""
    def watch() -> None:
        while proc.poll() is None:
            if time.monotonic() - last_activity() > stall_s:
                stalled.set()
                proc.kill()
                return
            time.sleep(min(1.0, stall_s / 4))
    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    return thread


def _run_melt_with_progress(cmd: list[str], env: dict[str, str], on_frame: Callable[[int], None],
                            stall_s: Optional[float] = None) -> tuple[int, str]:
    """Runs melt, passing each frame it reports ("Current Frame: N", on
    stderr, \r-separated) to `on_frame`; returns (exit code, stderr's tail).
    A melt silent for `stall_s` seconds (default MELT_STALL_S) is killed:
    it comes back with a non-zero code and a tail saying so."""
    stall_s = _stall_seconds() if stall_s is None else stall_s
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    tail = b""
    assert proc.stderr is not None
    seen = [time.monotonic()]
    stalled = threading.Event()
    _kill_when_idle(proc, stall_s, lambda: seen[0], stalled)
    while chunk := proc.stderr.read1(65536):
        seen[0] = time.monotonic()
        tail = (tail + chunk)[-8192:]
        frames = _CURRENT_FRAME.findall(chunk)
        if frames:
            on_frame(int(frames[-1]))
    code = proc.wait()
    text = tail.decode(errors="replace")
    if stalled.is_set():
        text += f"\nmelt printed nothing for {stall_s:g} s: killed as hung"
    return code, text


def _wait_for_audio(proc: subprocess.Popen, watched: list[Path], stall_s: Optional[float] = None) -> int:
    """Waits for the sound's melt; one that neither exits nor grows any of `watched` (its log, its wav) for
    `stall_s` seconds is killed, and comes back with its non-zero code."""
    stall_s = _stall_seconds() if stall_s is None else stall_s

    def size() -> int:
        return sum(p.stat().st_size for p in watched if p.exists())

    last, moved = size(), time.monotonic()
    while True:
        try:
            return proc.wait(timeout=min(5.0, stall_s))
        except subprocess.TimeoutExpired:
            now_size = size()
            if now_size != last:
                last, moved = now_size, time.monotonic()
            elif time.monotonic() - moved > stall_s:
                proc.kill()
                return proc.wait()


def render(
    kdenlive_path: Path,
    output: Path,
    total_frames: int,
    melt: str,
    cache_dir: Path,
    budget_mb: Optional[int] = None,
    report: Callable[[str], None] = lambda text: None,
    memory_cap: Optional[bool] = None,
    env: Optional[dict[str, str]] = None,
    max_frames: int = MAX_FRAMES,
    rendered: Optional[list[Segment]] = None,
    report_cached: bool = True,
    stretch: Optional[tuple[int, int]] = None,
    threads: int = 1,
) -> list[Segment]:
    """Renders `kdenlive_path` to `output` in segments (see the module
    docstring); returns the plan used, and adds to `rendered` the
    segments that weren't in the cache. Raises SplitRenderError.

    With `stretch` (first, last frame), only those frames: the whole
    project's segments that touch it, the two at its ends cut to it - so
    the ones inside are the same as a whole render's, cached for it."""
    root = ET.parse(kdenlive_path).getroot()
    base = Path(root.get("root") or kdenlive_path.parent)
    budget = budget_mb or default_budget_mb()
    segments = plan(total_frames, _timeline_entries(root), producer_costs(root, base), baseline_mb(root), budget, max_frames)
    first_frame, last_frame = stretch or (0, total_frames - 1)
    if stretch:
        segments = [Segment(max(s.first, first_frame), min(s.last, last_frame), s.est_mb)
                    for s in segments if s.last >= first_frame and s.first <= last_frame]
    frames = last_frame - first_frame + 1
    over = [s for s in segments if s.est_mb > budget]
    if over:
        report(msg("split.over_budget", n=len(over), budget=budget))
    report(msg("split.plan", n=len(segments), frames=frames, budget=budget))
    use_scope = _scope_available() if memory_cap is None else memory_cap
    # the cap leaves room for the estimate being low; it's there so that
    # running out kills melt, not the session
    # (each thread past the first holds frames of its own)
    extra = THREAD_MB * (threads - 1)
    cap = (lambda est: max(int(est * 1.5), est + 512)) if use_scope else (lambda est: None)
    cap_video = (lambda est: cap(est) + extra) if use_scope else (lambda est: None)
    env = env or probe.melt_env()
    cache_dir.mkdir(parents=True, exist_ok=True)
    progress = Progress(output, frames)

    with durable.scratch_dir(cache_dir) as tmp:
        # sound: one run over the whole length, alongside the picture
        audio_root = trim(root, first_frame, last_frame, audio_only=True)
        audio = cache_dir / (f"{_SEGMENT_PREFIX}audio_{first_frame:06d}_{last_frame:06d}.wav" if stretch
                             else f"{_SEGMENT_PREFIX}audio.wav")
        audio_key = segment_key(audio_root, base, [f"{first_frame}-{last_frame}", "audio pcm_s16le"], audio=True)
        audio_proc = keeper = None
        # (a whole one: the join's -shortest would cut the picture to a short sound)
        num, den = frame_rate(root)
        wanted_s = (frames - 0.5) * den / num  # (half a frame's leeway for the audio's own rounding)
        if audio.exists() and _read(audio.with_suffix(".key")) == audio_key:
            report(msg("split.audio_cached"))
        else:
            report(msg("split.audio_start"))
            audio_xml = tmp / "audio.kdenlive"
            ET.ElementTree(audio_root).write(audio_xml, encoding="utf-8", xml_declaration=True)
            audio_log = (tmp / "audio.log").open("wb")
            audio_cmd = _melt_command(
                melt,
                [str(audio_xml), "-consumer", f"avformat:{tmp / 'audio.wav'}", "vn=1", "acodec=pcm_s16le",
                 f"in={first_frame}", f"out={last_frame}"],
                cap(1024),
            )
            audio.with_suffix(".key").unlink(missing_ok=True)
            audio_proc = subprocess.Popen(audio_cmd, stdout=audio_log, stderr=subprocess.STDOUT, env=env)

            measured: list[Optional[float]] = []  # its length, once

            def keep_sound() -> None:
                # as soon as it's done, not after the picture: a render cut in between keeps it
                if audio_proc.wait() != 0 or not (tmp / "audio.wav").exists():
                    return
                measured.append(audio_seconds(tmp / "audio.wav"))
                if measured[0] is None or measured[0] >= wanted_s:
                    shutil.move(str(tmp / "audio.wav"), audio)
                    durable.write_text(audio.with_suffix(".key"), audio_key)

            keeper = threading.Thread(target=keep_sound, daemon=True)
            keeper.start()

        parts = []
        try:
            for n, seg in enumerate(segments, start=1):
                part = cache_dir / f"{_SEGMENT_PREFIX}{seg.first:06d}_{seg.last:06d}.mkv"
                seg_root = trim(root, seg.first, seg.last)
                key = segment_key(seg_root, base, [f"{seg.first}-{seg.last}", " ".join(_ENCODE)])
                parts.append(part)
                done_before = sum(s.frames for s in segments[:n - 1])
                # (a segment cached short - before lengths were checked - is rendered again)
                if part.exists() and _read(part.with_suffix(".key")) == key and not _short(video_frames(part), seg.frames):
                    if report_cached:
                        report(msg("split.segment_cached", n=n, total=len(segments), first=seg.first, last=seg.last))
                    progress.update(done_before + seg.frames, n, len(segments))
                    continue
                progress.update(done_before, n, len(segments))
                report(msg("split.segment", n=n, total=len(segments), first=seg.first, last=seg.last, mb=seg.est_mb))
                seg_xml = tmp / "segment.kdenlive"
                ET.ElementTree(seg_root).write(seg_xml, encoding="utf-8", xml_declaration=True)
                rendered_part = tmp / part.name
                # a segment that comes out short (frames lost with the machine overloaded) is rendered
                # once more; still short, the render stops rather than join a video with frames missing
                for attempt in (1, 2):
                    returncode, stderr = _run_melt_with_progress(
                        _melt_command(
                            melt,
                            [str(seg_xml), "-consumer", f"avformat:{rendered_part}", *_ENCODE, f"in={seg.first}", f"out={seg.last}",
                             *thread_args(threads)],
                            cap_video(seg.est_mb),
                        ),
                        env,
                        lambda frame: progress.update(done_before + max(0, min(frame - seg.first, seg.frames)), n, len(segments)),
                    )
                    if returncode != 0 or not rendered_part.exists():
                        detail = (stderr.strip().splitlines() or [f"exit {returncode}"])[-1]
                        raise SplitRenderError(msg("split.segment_failed", first=seg.first, last=seg.last, detail=detail))
                    got = video_frames(rendered_part)
                    if not _short(got, seg.frames):
                        break
                    if attempt == 2:
                        raise SplitRenderError(msg("split.segment_short", first=seg.first, last=seg.last, got=got, want=seg.frames))
                    report(msg("split.segment_retry", first=seg.first, last=seg.last, got=got, want=seg.frames))
                # only a finished segment enters the cache
                shutil.move(str(rendered_part), part)
                durable.write_text(part.with_suffix(".key"), key)
                if rendered is not None:
                    rendered.append(seg)
        except BaseException:
            if audio_proc is not None:
                audio_proc.kill()
                keeper.join()
            progress.finish("failed")
            raise

        if audio_proc is not None:
            progress.phase("audio")
            report(msg("split.audio_wait"))
            failed = _wait_for_audio(audio_proc, [tmp / "audio.log", tmp / "audio.wav", audio]) != 0
            keeper.join()
            if not failed and _read(audio.with_suffix(".key")) != audio_key:  # not kept: missing, or short
                if not (tmp / "audio.wav").exists():
                    failed = True
                else:  # rendered once more, then an error
                    report(msg("split.audio_retry", got=round(measured[0], 3), want=round(frames * den / num, 3)))
                    with (tmp / "audio.log").open("wb") as again:
                        subprocess.run(audio_cmd, stdout=again, stderr=subprocess.STDOUT, env=env)
                    got_s = audio_seconds(tmp / "audio.wav")
                    if got_s is None or got_s < wanted_s:
                        progress.finish("failed")
                        raise SplitRenderError(msg("split.audio_short", got=got_s, want=round(frames * den / num, 3)))
                    shutil.move(str(tmp / "audio.wav"), audio)
                    durable.write_text(audio.with_suffix(".key"), audio_key)
            if failed:
                detail = (tmp / "audio.log").read_text(errors="replace").strip()[-300:]
                progress.finish("failed")
                raise SplitRenderError(msg("split.audio_failed", detail=detail))

        # segments of an earlier plan (the project changed, or the budget) -
        # not after a stretch: the whole render's others are still good
        wanted = {p.name for p in parts} | {p.with_suffix(".key").name for p in parts} | {audio.name, audio.with_suffix(".key").name}
        for old in [] if stretch else cache_dir.glob(f"{_SEGMENT_PREFIX}*"):
            if old.name not in wanted and old.is_file():
                old.unlink()

        progress.phase("join")
        report(msg("split.concat"))
        list_path = tmp / "concat.txt"
        # absolute paths: the concat demuxer resolves relative ones against the list's own directory;
        # each with its exact length (see concat_list)
        list_path.write_text(concat_list(parts, segments, frame_rate(root)), encoding="utf-8")
        # picture from the segments (their own sound ignored), sound from the one-pass render
        run = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(list_path), "-i", str(audio),
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
             "-movflags", "+faststart", str(durable.unfinished(output))],
            capture_output=True, text=True,
        )
        if run.returncode != 0:
            progress.finish("failed")
            raise SplitRenderError(msg("split.concat_failed", detail=run.stderr.strip()[-300:]))
        durable.unfinished(output).replace(output)
    progress.finish()
    return segments


def video_frames(path: Path) -> Optional[int]:
    """How many frames `path`'s picture has (ffprobe, counting packets);
    None if it can't tell."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
             "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=120,
        ).stdout.strip()
        return int(out)
    except (ValueError, subprocess.SubprocessError, OSError):
        return None


def audio_seconds(path: Path) -> Optional[float]:
    """How long `path`'s sound lasts (ffprobe); None if it can't tell."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=120,
        ).stdout.strip()
        return float(out)
    except (ValueError, subprocess.SubprocessError, OSError):
        return None


def _short(frames: Optional[int], wanted: int) -> bool:
    # (only short is wrong: a longer segment is cut to its length when joined - concat_list)
    return frames is not None and frames < wanted


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
