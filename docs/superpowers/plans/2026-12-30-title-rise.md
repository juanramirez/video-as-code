# Titles whose letters rise into place - Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native execution, chosen). Steps use checkboxes.

**Goal:** `animation: rise` on a `type: title` bin entry.

**Architecture:** `risetitle.py` draws each letter as a mask with Pillow, moves them per frame and writes a
qtrle video with alpha into `.titles/`; `schema.py` then treats the entry as an ordinary video.

**Tech Stack:** Python, Pillow (new `title` extra), fontconfig (`fc-match`), ffmpeg.

**Spec:** `docs/superpowers/specs/2026-12-30-title-rise-design.md`

## Global Constraints

- Code, keys and file names in English; messages in `i18n.py` in English and Spanish.
- Keys: `animation: rise` or `{type: rise, duration: 0.5, order: edges|left|right|random}`.
- Never replace a missing font silently. Pillow is optional: a clear error without it.
- A still title (no `animation`) is unchanged, byte for byte.

## Review Focus

1. A font with kerning or joined letters: the last frame equals the whole text as the font sets it.
2. Text wider than the frame: shrunk to fit, not cut.
3. Changing text, style, font file, fps or size makes a new video; nothing changed reuses it.
4. Accented letters (`ñ`, combining marks) and spaces: one letter each, spaces take no turn.
5. One letter, or empty lines in a multi-line text: no crash.

## Tasks

### Task 1: the renderer
**Files:** `src/video_as_code/risetitle.py`, `tests/test_risetitle.py`
**Produces:** `Style` (text, font_file, font_index, font_size, color, background, outline, outline_color,
shadow, width, height), `find_font(family, weight, italic) -> (path, index)` raising `FontError`,
`layout(style) -> Layout`, `ranks(n, order, seed_text) -> list[int]`,
`frame(layout, t, duration, order) -> PIL.Image`, `write(style, out, fps, frames, duration, order)`.
- [ ] Tests: ranks per order; frame at 0 empty; frame at `duration` equals the still text; middle letters
  later than the ends with `edges`; letters start below their place; long text fits; combining marks and
  spaces; missing family raises. Watch them fail, implement, watch them pass, commit.

### Task 2: the project key
**Files:** `models.py`, `schema.py`, `i18n.py`, `tests/test_risetitle.py`
**Consumes:** Task 1. **Produces:** `BinClipSpec.animation: Optional[RiseSpec(duration, order)]`; the entry
resolves with `kind == "video"`, its path `.titles/<id>-<hash>.mov`, as long as
`max(default_image_duration, duration)`.
- [ ] Tests: the resolved clip; cache reused and remade; bad type/order/duration/unknown key; a font file
  relative to the project; `font_weight` with a font file rejected; Pillow missing; a melt render where the
  text is absent at the start and present at the end over another clip. Fail, implement, pass, commit.

### Task 3: docs, schema, gallery, doctor
**Files:** `docs/project-yaml.md`, `README.md`, `project.schema.json` (regenerated), `gallery.py`,
`doctor.py`, `i18n.py`, `pyproject.toml`
- [ ] Document the key, add the `title` extra, a gallery sample and a doctor check; full suite; commit.

### Task 4: wb2011
**Files (gitignored):** `projects/white-birthdays/wb2011/gen_yaml.py`
- [ ] Plain first photo plus the animated greeting where the old video has it; render; compare frames.
