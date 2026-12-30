# `type: title` with `animation: rise` - design

Status: proposed, 2026-12-30. Size: a small project (a renderer, a key on titles, its docs, gallery and tests).

## Intent

A title whose letters come up one by one from below and stand up into place, as in a reference video made
with another program (kept out of the repository). Any text, any font, in any video made with the tool.

## Goals

- `animation: rise` on a `type: title` bin entry; nothing else to learn to get the reference's look.
- Any installed font (by family name) or any font file (`.ttf`/`.otf` path).
- The title stays an ordinary clip: it goes on a track, is placed with `position`/`size`, fades and
  transitions like any other, in melt and in kdenlive.

## Non-goals

- The reference's typeface (unknown) and pixel-identical motion.
- Other animations (the key leaves room for them), leaving animations, per-word animation.
- Editing the animated text inside kdenlive: there it is a video clip.

## Approaches

1. Lift the caption from the reference's frames: identical, but one text in one video. Rejected.
2. **The tool draws the letters itself (Pillow) into a video with alpha.** Any font, exact control of the
   motion, works wherever a video clip works. Chosen.
3. Animate with the editor's own means (one clip per letter, keyframed): no perspective, a track per
   letter, unreadable project files. Rejected.

## What the reference does (measured, 30 fps)

- Each letter starts lower (about 1.2 times the text's height), squashed vertically and transparent, and
  in about 8 frames rises, stands up and turns opaque, easing out.
- They start staggered, from both ends towards the middle; all are in place after 15 frames (0.5 s).
- Then the text stays still.

## Project file

```yaml
bin:
  - {id: greeting, type: title, text: "Happy birthday!", font: "Impact", font_size: 90, animation: rise}
  - id: other
    type: title
    text: "Day one"
    font: fonts/Some.ttf
    animation: {type: rise, duration: 1.0, order: left}
```

| Key | Default | Meaning |
|---|---|---|
| `type` | *(required in the map)* | `rise`, the only one. |
| `duration` | `0.5` | Seconds until the last letter is in place. |
| `order` | `edges` | `edges` (ends towards the middle), `left`, `right`, `random` (fixed by the text). |

The animation starts where the clip starts. The clip can be as long as a title can
(`default_image_duration`); after `duration` the picture is still.

## How it works

- A new module renders each letter as its own layer at its final place (by the difference between
  successive prefixes of the line, so kerning and joined scripts stay as the font sets them), then draws
  each frame by moving, squashing and fading those layers. Multi-line text is one sequence of letters.
- The result is a lossless video with alpha in the derived files directory, made again only when the text,
  style or animation changes. Validation knows it as a video of that length.
- The text's look keys (`color`, `background`, `outline`, `outline_color`, `shadow`, `font_weight`,
  `italic`, shrink-to-fit) mean what they mean on a still title.
- A family that isn't installed is an error that names it; it is never silently replaced by another font.
- Needs Pillow (a new `title` extra); without it, validation says what to install. `doctor` reports it.

## Constraints and limits

- Still titles keep being drawn by Qt; an animated one is drawn by Pillow, so the same text may differ by
  a few pixels between the two. Documented.
- OpenShot export: it is a video file, so it goes through as one.

## Tests

Letter layers add up to the whole text; first frame empty, last frame equal to the still text; the order
of arrival for each `order`; unknown keys, font and type rejected; a render through melt where the text is
absent at the start and present after `duration`.

## Then, on wb2011

The first photo goes back to its plain version with the animated greeting on a track above it, placed where
the old video has it. Font: Impact unless a closer one is given as a file.
