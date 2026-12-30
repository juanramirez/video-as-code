# `transition: ink_flip` - design

Status: proposed, 2026-12-29. Size: a project (a new shader, a new transition in `scenes:`, its docs, gallery,
import and tests).

## Intent

A photo slideshow transition that a project file picks by name, as `dissolve` or `gl`, for any photos. Its look comes
from a reference video made with another program (kept out of the repository): the outgoing photo turns into ink on
white paper as it moves away in 3D, and the incoming one is inked back in until it is a photograph again.

## Goals

- `transition: ink_flip` in `scenes:`, with no MLT detail in the project file.
- Faithful to the reference: phases, the order in which tones vanish and appear, the movements, their timing.
- Works with any two clips, any size and aspect; no auxiliary pictures, nothing taken from the reference video.
- The clips are untouched outside the transition: frame for frame what they were without it.
- Renders in the same melt pass, and stays an ordinary transition in the `.kdenlive`.

## Non-goals

- Pixel-identical reproduction of the reference: its program's noise and timing are not recoverable.
- The reference's title, music, photo zoom or slideshow timing: only its transitions.
- Sound: like the other picture transitions, it is a picture one.
- The OpenShot export: as `transition: gl`, it has no equivalent there.

## What the reference does

About 30 transitions, 2.0 s each (60 frames at 30 fps), on a `#EEEEEE` background.

**The ink, common to all.** It is made from each photo's own brightness:

1. The photo jumps back to about 85% size, in perspective. White lines appear along its contours of equal brightness
   (rings on faces), widening into stripes.
2. It loses its tones from light to dark: highlights first, shadows last.
3. It comes apart into 2 or 3 layers by brightness, each on a plane with its own angle (parallax).
4. The incoming photo arrives in the same order, lightest tones first and washed out, then midtones, then the darkest.
5. The layers line up, the photo grows to the full frame and is itself again.

A very faint floor shadow lies under the card while it is away from the frame's edges.

**The movements**, five variants:

| `variant` | Outgoing | Incoming |
|---|---|---|
| `door` | Shrinks, swings on a vertical axis that drifts to the middle of the frame, shows its back (mirrored) on one side, swings on to edge-on | Shares an upright edge with the leaving card, like two faces of a box: its middle tones turn round that edge from behind, the light one waits flat, coming in little by little; the dark ones come last on a card of their own, turning into view in the middle; then it drifts right and fills the frame |
| `turn` | Shrinks, turns edge-on on its vertical axis | Turns in from edge-on to face front, then grows |
| `pass` | Recedes to a small card, then tips and leaves past the upper left corner | Sweeps in from the right, steeply angled, and settles |
| `dive` | Recedes to a small card in the middle | A tilted plane crosses in from the upper left, over it, and levels out |
| `approach` | Recedes to a small card in the middle | Comes from behind the camera, huge and face on, and shrinks to the frame |

The reference always turns the same way.

## The interface

```yaml
scenes:
  - transition: ink_flip
    transition_duration: 2.0      # default 2.0
    variant: random               # door | turn | pass | dive | approach | random | a list to draw from
    seed: 0                       # changes the draw; time = a new draw on every run
    direction: right              # right (as the reference) | left: every movement mirrored
    ink: 1.0                      # 0..1: how much the photo turns to ink; 0 = the movement alone
    perspective: 0.5              # 0..1
    background: "#EEEEEE"
    clips: [a.jpg, b.jpg, c.jpg]
```

All keys but `transition` are optional. They work in `presets:` and in `parts:` entries, as the other transition keys
do.

**Random is reproducible.** The draw depends on `seed` and on the two clips of each transition: the same file always
renders the same video (the `render --split` cache and `git diff` stay meaningful), and inserting a clip elsewhere
does not reshuffle the others. Each transition draws on its own, so a variant may come twice in a row.

**`seed: time` draws afresh on every run**, for who wants a different video each time:

- The seed is taken from the clock **once per command**, so all that one command makes agrees with itself: the
  segments of `render --split` must not draw apart and change variant at a seam.
- `build` and `render` print the seed they used; writing that number as `seed:` brings the same video back. A
  `render --split` cut halfway and run again draws anew (and renders its `ink_flip` segments again) unless the number
  is written.
- `watch` keeps one seed for as long as it runs: a save does not reshuffle what is on screen.

A wrong value is a validation error naming what is accepted; an audio-only scene is an error, as with `wipe`. Without
the plugin, the same message `transition: gl` gives.

## Approaches

1. **A GLSL shader of our own, run by the `frei0r.gltransition` plugin the project already builds** - chosen. Full
   control per pixel (tones, layers, perspective, shadow), both clips live, no new C code expected. Needs
   `install-gl-transitions`; without a GPU it runs on the CPU, slower.
2. Native MLT filters (`lumakey`, `threshold`, `affine`) - a track per layer and per clip, fragile XML, and no way
   found to draw the contour stripes.
3. Frames generated in Python into intermediate clips - full control, but derived files and a cache, and no longer a
   transition in the `.kdenlive`.

## Constraints

- The shader follows the plugin's contract: `from`, `to`, `progress`, `ratio` and uniforms.
- It lives apart from `gltransitions_data/glsl3/` (the bundled third party collection, with its licences) and ships in
  the package.
- Code and keys in English; messages in English and Spanish.
- At `progress` 0 the output is exactly `from`, at 1 exactly `to`.
- A transparent area of a clip shows as `background` while the card is in motion. (A portrait photo has none: this project stretches it to the frame.)

## Deliverables

- The shader and the parsing of the keys above, `import` reading it back (with the variant that was drawn), the JSON
  Schema, the gallery, `README.md` and `docs/project-yaml.md`.
- `examples/ink-flip/`: a project that renders a demo, with pictures made for it.
- Tests: parsing and errors, the draw (stable, seeded, one per run with `time`), and rendered frames (ends equal to the clips, every variant
  different from them in the middle, the second overlap of a scene not reversed), skipped without the plugin.

## Validation

Per variant: render with two stills taken from the reference (into a scratch folder, never committed) and compare side
by side with the reference's frames at the same relative times. A variant is done when the phases, the order of the
tones, the geometry and the timing match to the eye, and the differences left are written down.

## Left to the builder

Curves and constants of each movement (measured on the reference), how many tone layers, the example's pictures, module
and file names.

## Differences from the reference, as built

Compared side by side, frame by frame, with the reference's own pictures.

- `turn`: very close. The highlights erode a little faster; the floor shadow differs slightly.
- `door`: very close. The next sheet waits small, left of the middle, and lands in the last few frames, as in the
  reference. The reference's layers come further apart and its far edge is foreshortened more.
  Its next sheet is torn in bigger, smoother pieces than ours.
- `dive`: not in the reference after all. What was taken for it is `approach`; it stays as a movement of its own.
- `approach`: the outgoing sheet's size and the next one's way in were measured on the reference. The next one is
  inked in looser than there, where it arrives almost whole.
- `pass`: the loosest. The reference's lighter layers spread much wider and stay on screen while the card leaves, and the middle of the transition is not as empty as ours.
