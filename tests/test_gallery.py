"""gallery.py: every catalog entry is a valid project, and the page is
built from cached renders - against stand-ins (conftest.py's
openshot_transitions, a small catalog) so it stays quick."""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from video_as_code import cli, gallery, i18n, lumas
from video_as_code.schema import load_and_resolve


@pytest.fixture(scope="module")
def samples(tmp_path_factory, assets_dir: Path) -> dict[str, Path]:
    return gallery._make_samples(tmp_path_factory.mktemp("samples"))


@pytest.mark.parametrize("entry", gallery.CATALOG, ids=[e.name for e in gallery.CATALOG])
def test_every_entry_is_a_valid_project(entry: gallery.Entry, samples: dict[str, Path], tmp_path: Path, melt_new_enough):
    project = entry.project
    if "openshot/" in project and lumas.openshot_dir() is None:
        pytest.skip("uses one of openshot-qt's transitions, and openshot-qt isn't installed here")
    for key, path in samples.items():
        project = project.replace("{" + key + "}", str(path))
    yaml_path = tmp_path / "project.yaml"
    yaml_path.write_text(project, encoding="utf-8")
    load_and_resolve(yaml_path)


def test_page_from_cached_renders(tmp_path: Path, melt, openshot_transitions, monkeypatch):
    broken = gallery._clip("broken", "speed: 1000", source="video")
    by_name = {e.name: e for e in gallery.CATALOG}
    monkeypatch.setattr(gallery, "CATALOG", (by_name["dissolve"], by_name["fade_in / fade_out"], broken))
    monkeypatch.setattr(gallery, "gl_entries", lambda: ())
    monkeypatch.setattr(gallery, "ink_flip_entries", lambda: ())
    monkeypatch.setattr(gallery, "lut_entries", lambda: ())
    monkeypatch.setattr(gallery, "glsl_entries", lambda: ())  # (whether or not this machine built the plugin)
    monkeypatch.setattr(gallery, "openshot_entries", lambda: ())  # (whether or not libopenshot is here)
    monkeypatch.setattr(gallery, "melt_entries", lambda cache=None: ())
    rendered = []
    real_render = gallery._render
    monkeypatch.setattr(gallery, "_render", lambda *a: rendered.append(a[0].name) or real_render(*a))

    page = gallery.build(cache_root=tmp_path / "cache")
    text = page.read_text(encoding="utf-8")
    assert sorted(rendered) == sorted(["dissolve", "fade_in / fade_out", "broken"])
    assert text.count("<video src=") == 2  # the broken one shows its error instead
    assert "speed" in text and "transition: wipe\nluma: openshot/ramp_left" in text
    assert "files/transitions-dissolve-" in text
    # what the page reads the pixels of is in it, not in files beside it
    # (a page opened from a file can't read another file's pixels)
    for src in ('data-src="data:image/jpeg;base64,', 'data-from="data:image/jpeg;base64,', 'data-to="data:image/jpeg;base64,'):
        assert src in text
    files = page.parent / "files"
    assert sum(1 for f in files.iterdir() if f.suffix == ".mp4") == 2

    rendered.clear()
    gallery.build(cache_root=tmp_path / "cache")
    assert rendered == []  # all cached, the failure too


def test_cli_gallery_without_opening(tmp_path: Path, melt, openshot_transitions, monkeypatch, capsys):
    # (openshot_transitions: a cache folder of the test's own, and 2 OpenShot maps, not a real install's 412)
    monkeypatch.setattr(gallery, "CATALOG", (gallery.CATALOG[0],))
    monkeypatch.setattr(gallery, "gl_entries", lambda: ())
    monkeypatch.setattr(gallery, "ink_flip_entries", lambda: ())
    monkeypatch.setattr(gallery, "lut_entries", lambda: ())
    monkeypatch.setattr(gallery, "glsl_entries", lambda: ())
    monkeypatch.setattr(gallery, "openshot_entries", lambda: ())
    monkeypatch.setattr(gallery, "melt_entries", lambda cache=None: ())
    monkeypatch.setattr("webbrowser.open", lambda url: pytest.fail("opened the browser"))
    assert cli.main(["gallery", "--no-open"]) == 0
    assert (tmp_path / "cache" / "video-as-code" / "gallery" / "index.html").exists()


def test_cli_gallery_with_a_missing_file(tmp_path: Path, capsys):
    assert cli.main(["gallery", "--with", str(tmp_path / "nope.jpg"), "--no-open"]) == 1


def test_links_to_every_section_folded():
    page = gallery._page([], {}, [], [Path(__file__), Path(__file__)], Path(__file__).parent)
    for section in gallery.SECTIONS:
        assert f'<a href="#{section}" data-tab=' in page and f'<section id="{section}" data-section="{section}" data-tab=' in page
    assert "<details open" not in page
    assert set(gallery.SECTIONS) == {s for sections in gallery.TABS.values() for s in sections}  # each in a tab


def test_the_try_box_is_as_wide_as_the_rest_of_the_page_and_has_room():
    """Regression: the box to try the transitions and effects had no max-width (the header, bar, tabs and sections are 1200 px and
    centred), so it was wider than everything else, and only 8 px of margin above."""
    page = gallery._page([], {}, [], [Path(__file__), Path(__file__)], Path(__file__).parent)
    rule = next(line for line in page.splitlines() if line.startswith("aside.try {"))
    assert "max-width: 1200px" in rule and "margin: 24px auto 32px" in rule and "box-sizing: border-box" in rule
    assert "header, .bar, nav.sections, section { max-width: 1200px; margin: 0 auto; }" in page  # the width it has to match


def test_headings_follow_the_docs_levels(monkeypatch):
    """The page's title is as big as the other docs' (an h1 of 2rem), "Try a transition" is an h2 like theirs, and each tab has one more h2
    - "Transitions list", "Effects list" - with the sections ("Wipe shapes (luma:)"...) one level down, as h3."""
    import re

    monkeypatch.setattr(i18n, "LOCALE", "en")  # the strings below are English whatever the machine's locale
    page = gallery._page([], {}, [], [Path(__file__), Path(__file__)], Path(__file__).parent)
    assert re.search(r"^h1 \{ font-size: 2rem;", page, re.M) and re.search(r"^h2 \{ font-size: 1\.5rem;", page, re.M)
    assert "<h2>Try a transition</h2>" in page and "<h2>Try an effect</h2>" in page
    for tab, title in (("transitions", "Transitions list"), ("effects", "Effects list")):
        heading = f'<h2 class="list" data-tab="{tab}">{title}</h2>'
        assert page.count(heading) == 1
        first = min(page.index(f'<section id="{s}"') for s in gallery.TABS[tab])
        assert page.index(heading) < first  # right over its own sections
    assert "h2.list { max-width: 1200px; margin: 1.5em auto .5em; }" in page  # in the page's column, like everything else
    assert "<summary><h2>" not in page and "<summary><h3>Wipe shapes (luma:)</h3>" in page


def test_the_tab_switch_also_hides_the_list_headings_of_the_other_tab():
    """Regression: "Effects list" showed on the Transitions tab (empty), because the tab switch only toggled the sections, the try-boxes and the
    section links, not the new h2.list headings."""
    page = gallery._page([], {}, [], [Path(__file__), Path(__file__)], Path(__file__).parent)
    assert 'querySelectorAll("nav.sections a[data-tab], h2.list[data-tab], section[data-tab], aside[data-tab]")' in page


def test_the_try_box_does_not_redefine_the_wipe_cards_paint_function():
    """Regression: the wipe-shape cards (luma:) showed nothing. The try box declared its own `function paint(pos)` inside an `if` block; in a
    classic script that declaration also lands on the global scope when the block runs, replacing the cards' `paint(state, pos, from, to)`."""
    page = gallery._page([], {}, [], [Path(__file__), Path(__file__)], Path(__file__).parent)
    assert page.count("function paint(") == 1
    assert "function paint(state, pos, from, to)" in page


def test_own_entries_described():
    by_name = {e.name: e for e in gallery.CATALOG}
    entry, out = by_name["chroma_key"], Path(__file__).parent / "files" / "x.mp4"
    page = gallery._page([(entry, out)], {}, [], [Path(__file__), Path(__file__)], Path(__file__).parent)
    assert "Makes a colour transparent" in page
    for e in gallery.CATALOG:  # every one of them has its line
        assert f"gallery.about.{gallery._slug(e.name)}" in gallery.i18n.CATALOGS["es"], e.name


def _catalog(**services) -> dict:
    """A stand-in for melt's catalog: name -> tags."""
    out = {"transition": {}, "filter": {}}
    for name, (kind, tags) in services.items():
        out[kind][name.replace("_", ".", 1)] = {"title": name, "description": f"what {name} does", "tags": tags}
    return out


def test_melt_entries_by_kind(monkeypatch):
    monkeypatch.setattr(gallery, "_melt_catalog", lambda cache=None: _catalog(
        avfilter_negate=("filter", ["Video"]), avfilter_aecho=("filter", ["Audio"]),
        luma_x=("transition", ["Video"]), mix_x=("transition", ["Audio"]),
        frei0r_gltransition=("transition", ["Video"]), avfilter_datascope=("filter", ["Video"]),
        avfilter_scale_cuda=("filter", ["Video"]), movit_blur=("filter", ["Video"]),
    ))
    by_name = {e.name: e for e in gallery.melt_entries()}
    assert "frei0r.gltransition" not in by_name  # (its own section)
    assert by_name["avfilter.negate"].section == "melt_filters"
    assert by_name["avfilter.negate"].snippet == "melt:\n  - avfilter.negate"
    assert by_name["avfilter.aecho"].section == "melt_audio" and by_name["avfilter.aecho"].render
    assert by_name["luma.x"].snippet == "transition: melt/luma.x"
    assert by_name["mix.x"].section == "melt_audio" and not by_name["mix.x"].render
    assert by_name["avfilter.datascope"].section == "melt_analysis"  # (measures; doesn't change the picture)
    assert by_name["avfilter.negate"].source == "video"  # (melt's filters play over the video sample)
    for name in ("avfilter.scale_cuda", "movit.blur"):  # can't work in a plain melt render: listed, greyed
        assert by_name[name].unavailable and not by_name[name].render


def test_melt_transitions_move_over_the_transition_instead_of_jumping(monkeypatch):
    """Regression: at their defaults most melt/<service> previews showed the second clip jumping in (about 6 distinct pictures out of 110, so
    "choppy"). The ones with something to animate - a rectangle, an opacity, a progress - are shown animated over the transition."""
    def param(name, kind="float", low=None, high=None):
        return {"name": name, "type": kind, "minimum": low, "maximum": high}
    monkeypatch.setattr(gallery, "_melt_catalog", lambda cache=None: {"filter": {}, "transition": {
        "composite": {"title": "c", "description": "d", "tags": ["Video"], "params": [param("geometry", "rect")]},
        "affine": {"title": "a", "description": "d", "tags": ["Video"], "params": [param("rect", "rect")]},
        "qtblend": {"title": "q", "description": "d", "tags": ["Video"], "params": [param("rect", "rect")]},
        "frei0r.cairoblend": {"title": "b", "description": "d", "tags": ["Video"], "params": [param("opacity", low=0, high=1)]},
        "frei0r.cairoaffineblend": {"title": "ab", "description": "d", "tags": ["Video"], "params": [param("opacity", low=0, high=1)]},
        "frei0r.sleid0r_wipe-circle": {"title": "w", "description": "d", "tags": ["Video"], "params": [param("position", low=0, high=1)]},
        "frei0r.addition": {"title": "add", "description": "d", "tags": ["Video"], "params": []},
        "frei0r.xfade0r": {"title": "x", "description": "d", "tags": ["Video"], "params": [param("fader", low=0, high=1)]},
        "frei0r.euclid_eraser": {"title": "e", "description": "d", "tags": ["Video"], "params": [param("threshold", low=0, high=1)]},
    }})
    by_name = {e.name: e for e in gallery.melt_entries()}
    assert '"geometry": "0=50%/50%:0%x0%;-1=0/0:100%x100%"' in by_name["composite"].snippet
    assert '"rect": "0=50%/50%:0%x0%;-1=0/0:100%x100%"' in by_name["affine"].snippet
    assert '"rect": "0=50%/50%:0%x0%:100;-1=0/0:100%x100%:100"' in by_name["qtblend"].snippet  # (needs the opacity in the value)
    assert '"0": "0=0;-1=1"' in by_name["frei0r.cairoblend"].snippet  # (that one reads its opacity by position)
    assert '"opacity": "0=0;-1=1"' in by_name["frei0r.cairoaffineblend"].snippet
    assert '"position": "0=0;-1=1"' in by_name["frei0r.sleid0r_wipe-circle"].snippet
    for name in ("composite", "affine", "qtblend", "frei0r.cairoblend"):
        assert by_name[name].tweaked == "", name  # (how it is shown, not "shown with other values")
        assert "transition_properties" in by_name[name].project
    assert by_name["frei0r.addition"].snippet == "transition: melt/frei0r.addition"  # (a blend mode: nothing to animate)
    # ...so it is shown over the moving video sample, not over two stills (that is one frozen picture)
    assert '"{video}"' in by_name["frei0r.addition"].project and '"{b}"' not in by_name["frei0r.addition"].project
    assert '"{b}"' in by_name["composite"].project and '"{video}"' not in by_name["composite"].project
    assert '"fader": "0=0;-1=1"' in by_name["frei0r.xfade0r"].snippet  # (a single 0..1 number that mixes the two clips)
    assert by_name["frei0r.euclid_eraser"].snippet == "transition: melt/frei0r.euclid_eraser"  # (moving it shows nothing: left as it is)


def test_melt_section_tells_what_changes_nothing(tmp_path: Path, melt, monkeypatch):
    """At their defaults, brightness and avfilter.hue change nothing,
    avfilter.negate and avfilter.aecho do: rendered and told apart; then
    brightness is shown with another level (melt gives its range), and
    hue, whose properties have none, is marked for setting them."""
    monkeypatch.setattr(gallery, "CATALOG", ())
    monkeypatch.setattr(gallery, "gl_entries", lambda: ())
    monkeypatch.setattr(gallery, "ink_flip_entries", lambda: ())
    monkeypatch.setattr(gallery, "lut_entries", lambda: ())
    monkeypatch.setattr(gallery, "glsl_entries", lambda: ())
    monkeypatch.setattr(gallery, "openshot_entries", lambda: ())
    real = {name: (kind, gallery._describe_service(kind, name)) for kind, name in (
        ("filter", "brightness"), ("filter", "avfilter.hue"), ("filter", "avfilter.negate"), ("filter", "avfilter.aecho"),
    )}
    catalog = {"transition": {}, "filter": {name: meta for name, (_, meta) in real.items()}}
    monkeypatch.setattr(gallery, "_melt_catalog", lambda cache=None: catalog)
    page = gallery.build(cache_root=tmp_path / "cache").read_text(encoding="utf-8")
    cards = {
        name: card.split("</figure>")[0] for card in page.split("<figure")[1:]
        for name in (*real, "original")
        if f"<figcaption>{name}<" in card
    }
    assert set(cards) == {*real, "original"}
    assert "unchanged" in cards["avfilter.hue"] and "need setting" in cards["avfilter.hue"]
    assert "unchanged" not in cards["brightness"] and "shown with" in cards["brightness"]
    assert "brightness: {" in cards["brightness"]  # (its snippet, with the value)
    assert "unchanged" not in cards["avfilter.negate"] and "shown with" not in cards["avfilter.negate"]
    assert "<audio" in cards["avfilter.aecho"] and "unchanged" not in cards["avfilter.aecho"]


def test_tweaks_from_ranges():
    entry = gallery.Entry("melt_filters", "x", "", "", params=(
        (("default", 1.0), ("maximum", 15.0), ("minimum", 0.0), ("name", "level"), ("type", "float")),
        (("default", 200), ("maximum", 255), ("minimum", 0), ("name", "u"), ("type", "integer")),
        (("default", 0), ("name", "flag"), ("type", "boolean")),
        (("default", "'1'"), ("name", "av.s"), ("type", "string")),
        (("default", 1.0), ("maximum", 15.0), ("minimum", 0.0), ("name", "end (*DEPRECATED*)"), ("type", "float")),
    ))
    # the far end of each range first, then the near ends
    assert gallery._tweaks(entry) == [{"level": 11.25}, {"u": 64}, {"flag": True}, {"level": 3.75}, {"u": 191}]
    assert gallery._tweaks(entry, tries=2) == [{"level": 11.25}, {"u": 64}]


def test_a_transitions_progress_moves_over_it():
    entry = gallery.Entry("melt_transitions", "frei0r.sleid0r_wipe-left", "", "", params=(
        (("default", 0.5), ("maximum", 1.0), ("minimum", 0.0), ("name", "softness"), ("type", "float")),
        (("default", 0), ("maximum", 1), ("minimum", 0), ("name", "position"), ("type", "float")),
    ))
    # still at any one value: from 0 to 1 over the transition, before the rest
    assert gallery._tweaks(entry)[0] == {"position": "0=0;-1=1"}
    assert {"softness": 0.25} in gallery._tweaks(entry)


def test_failures_told_in_a_line():
    assert "crashed" in gallery._failure("melt: filter.c:12: f: Assertion `x' failed.")
    assert "ffmpeg" in gallery._failure("[Parsed_x] Cannot configure the filter graph")
    assert gallery._failure("something else") == i18n.msg("gallery.failed")


def test_audio_analysers_listed_without_a_preview():
    for name in ("avfilter.astats", "audiolevel", "sox.stats", "avfilter.ebur128"):
        assert gallery._AUDIO_ANALYSIS.match(name), name
    assert not gallery._AUDIO_ANALYSIS.match("avfilter.aecho")


def test_clip_keys_that_change_over_time_apart():
    sections = {e.name: e.section for e in gallery.CATALOG}
    assert sections["color_grade_keyframes"] == sections["speed"] == sections["fade_in / fade_out"] == "clip_time"
    assert sections["position / size"] == sections["color_grade"] == sections["lut"] == "clip"


def test_a_card_per_users_lut(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    folder = tmp_path / "video-as-code" / "luts"
    folder.mkdir(parents=True)
    (folder / "teal.cube").write_text("LUT_3D_SIZE 2\n" + "0 0 0\n" * 8, encoding="utf-8")
    (entry,) = gallery.lut_entries()
    assert entry.snippet == "lut: teal" and entry.section == "clip" and "teal.cube" in entry.description


def test_a_card_per_bundled_glsl_shader(monkeypatch):
    monkeypatch.setattr(gallery.glfilters, "installed", lambda: True)
    entries = {e.name: e for e in gallery.glsl_entries()}
    assert entries["glsl: crt"].section == "clip" and entries["glsl: wave"].section == "clip_time"
    assert entries["glsl: vhs"].snippet == "glsl: vhs" and entries["glsl: vhs"].source == "video"


def test_openshot_effects_a_card_each(monkeypatch):
    """Over the video sample, a sound one over the sample sound, the
    libopenshot version in the project (a new one renders them anew)."""
    from video_as_code import openshot_effects
    monkeypatch.setattr(openshot_effects, "catalog", lambda: {
        "Wave": {"props": {}, "description": "Waves.", "audio": False},
        "ChromaKey": {"props": {}, "description": "", "audio": False},
        "Echo": {"props": {}, "description": "", "audio": True},
        "Caption": {"props": {}, "description": "", "audio": False},
    })
    monkeypatch.setattr(openshot_effects, "version", lambda: "9.9")
    cards = {e.name: e for e in gallery.openshot_entries()}
    assert {e.section for e in cards.values()} == {"openshot"}
    assert cards["Wave"].source == "video" and "trim: [0, 3]" in cards["Wave"].project
    assert cards["ChromaKey"].source == "green" and 'color: "#00ff00"' in cards["ChromaKey"].snippet
    assert cards["Echo"].source == "sound" and "type: audio" in cards["Echo"].project and gallery._audible(cards["Echo"])
    assert not cards["Caption"].render and "type: title" in cards["Caption"].unavailable  # (grey, saying why)
    assert "libopenshot: 9.9" in cards["Wave"].project and cards["Wave"].description == "Waves."


def test_public_samples_without_the_photos():
    recipes = " ".join(" ".join(args) for args in gallery._recipes(photos=False).values())
    assert "/usr/share/backgrounds" not in recipes and "mandelbrot" not in recipes


def test_public_samples_are_the_packages_own_drawings():
    recipes = {name: " ".join(args) for name, args in gallery._recipes(photos=False).items()}
    for name, drawing in (("a.png", "sunset"), ("b.png", "city"), ("portrait.png", "city"), ("video.mp4", "forest")):
        assert f"gallery_data/{drawing}.jpg" in recipes[name]
    assert all((gallery.DRAWINGS_DIR / f"{d}.jpg").is_file() for d in ("sunset", "city", "forest"))


def test_the_public_video_moves_across_its_drawing(tmp_path: Path):
    video = gallery._make_samples(tmp_path, photos=False)["video"]
    first, last = (
        subprocess.run(["ffmpeg", "-v", "error", "-ss", at, "-i", str(video), "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        for at in ("0", "9.5"))
    assert first and first != last


def test_a_render_that_hangs_is_killed_with_what_it_started(tmp_path: Path):
    """A timed-out render takes its melt with it (it once didn't: a melt
    that hung went on for hours)."""
    import subprocess
    import time

    pid_file = tmp_path / "child.pid"
    with pytest.raises(subprocess.TimeoutExpired):
        gallery._run(["sh", "-c", f"sleep 60 & echo $! > {pid_file}; wait"], tmp_path, 5)  # (time to start, even on a busy machine)
    child = int(pid_file.read_text())

    def alive() -> bool:
        try:
            return Path(f"/proc/{child}/stat").read_text().split()[2] != "Z"  # (a zombie is dead)
        except (FileNotFoundError, ProcessLookupError):
            return False

    deadline = time.monotonic() + 3  # (a SIGKILL lands soon, not at once)
    while alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not alive()


# --- part of the docs (docs.py): each card linked to its key ------------------

def test_a_card_knows_its_key():
    known = {"transition", "luma", "openshot", "derive", "melt", "gl"}
    card = lambda snippet: gallery.Entry("x", "x", snippet, "")  # noqa: E731
    assert gallery.doc_key(card("transition: wipe\nluma: heart"), known) == "luma"
    assert gallery.doc_key(card("derive:\n  openshot:\n    - {effect: Wave}"), known) == "openshot"
    assert gallery.doc_key(card("melt:\n  - brightness: {level: 2}"), known) == "melt"
    assert gallery.doc_key(card("transition: gl\ngl: cube\ngl_params: {persp: 1}"), known) == "gl"
    assert gallery.doc_key(card("transition: dissolve"), known) == "transition"
    known |= {"type", "text", "shadow", "overlay_text", "overlay_font_size"}
    assert gallery.doc_key(card("type: title\ntext: Hello\nshadow: true"), known) == "text"
    assert gallery.doc_key(card("overlay_text: Hi\noverlay_font_size: 40"), known) == "overlay_text"
    assert gallery.doc_key(card("speed: 2"), known) is None


def test_the_gallery_links_each_card_to_its_key(tmp_path: Path):
    entry = gallery.Entry("clip", "fade", "fade_in: 1", "", render=False)
    pictures = [tmp_path / "a.png", tmp_path / "b.png"]
    for path in pictures:
        path.write_bytes(b"png")
    page = gallery._page([(entry, None)], {}, [], pictures, tmp_path, {}, {"fade_in": "../docs/project-yaml.html#key-fade_in"},
                         "../docs/index.html")
    assert '<figure id="card-clip-fade"' in page
    assert 'class="to-doc" href="../docs/project-yaml.html#key-fade_in"' in page
    assert 'class="docs" href="../docs/index.html"' in page


def test_inside_the_docs_the_gallery_wears_their_bar(tmp_path: Path):
    entry = gallery.Entry("clip", "fade", "fade_in: 1", "", render=False)
    pictures = [tmp_path / "a.png", tmp_path / "b.png"]
    for path in pictures:
        path.write_bytes(b"png")
    bar = '<nav class="site"><a href="../docs/index.html">video-as-code</a></nav>'
    page = gallery._page([(entry, None)], {}, [], pictures, tmp_path, {}, {}, "../docs/index.html", "", bar)
    assert bar in page and 'class="hide-unchanged in-site"' in page
    assert 'class="docs"' not in page  # (the bar links the docs already)
    assert "@view-transition" in page and '<nav class="sections">' in page
    themed = gallery._page([(entry, None)], {}, [], pictures, tmp_path, {}, {}, "../docs/index.html", "", bar, ":root{--bg:sepia}")
    assert themed.index("<style>:root{--bg:sepia}</style>") > themed.index("@view-transition")  # (over theirs)


def test_a_card_per_ink_flip_movement(monkeypatch):
    monkeypatch.setattr(gallery.gltransitions, "installed", lambda *a: True)
    cards = gallery.ink_flip_entries()
    assert [c.name for c in cards] == [f"ink_flip: {v}" for v in ("door", "turn", "pass", "dive", "approach")]
    assert all(c.section == "gl" and "transition_duration: 2" in c.project for c in cards)
    monkeypatch.setattr(gallery.gltransitions, "installed", lambda *a: False)
    assert gallery.ink_flip_entries() == ()


@pytest.mark.parametrize("name, seconds", [("avfilter.nlmeans", 900), ("avfilter.owdenoise", 900), ("avfilter.hue", 180)])
def test_the_two_very_slow_filters_get_longer(tmp_path: Path, monkeypatch, name, seconds):
    """nlmeans and owdenoise take 3 to 6 minutes a preview; the rest are
    given up on at 3 (some of melt's hang)."""
    limits = []

    def run(cmd, cwd, timeout):
        limits.append(timeout)
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(gallery, "_run", run)
    entry = replace(gallery._clip("crop", "crop: {left: 2}"), name=name)
    error = gallery._render(entry, {}, tmp_path, tmp_path / "out.mp4")
    assert limits == [seconds] and str(seconds) in error


def _public_sample_names(folder: Path) -> set[str]:
    return {p.name for key, p in gallery._make_samples(folder, photos=False).items() if key in ("a", "b", "portrait", "video")}


def test_public_samples_are_named_by_their_drawings_not_where_they_are(tmp_path: Path, monkeypatch):
    """Another checkout of the package reuses the previews cached; a
    drawing changed makes its samples again."""
    names = _public_sample_names(tmp_path / "one")
    moved = tmp_path / "moved"
    shutil.copytree(gallery.DRAWINGS_DIR, moved)
    monkeypatch.setattr(gallery, "DRAWINGS_DIR", moved)
    assert _public_sample_names(tmp_path / "two") == names

    shutil.copy(moved / "forest.jpg", moved / "sunset.jpg")
    changed = _public_sample_names(tmp_path / "three")
    assert {n.split("-")[0] for n in names - changed} == {"a"}
