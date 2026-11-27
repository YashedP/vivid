# AGENTS.md

Guidance for AI agents (and humans) working on **vivid**: a personal photo color-grading tool with a
Textual terminal app, a CLI, and a `.cube` LUT export.

## Commands

```bash
uv sync                 # install deps into .venv
uv run pytest           # full test suite (~5 s); must pass before any commit
uv run vivid            # open the TUI
uv run vivid run PATHS  # headless grading (same code path as the TUI)
uv run vivid looks                                # list looks (order = pipeline.LOOK_ORDER)
uv run vivid looks PATHS                          # every look on a few photos, in the browser
uv run vivid lut --look <name> --out luts/<name>.cube   # regenerate a committed LUT after changing a look
```

Python 3.13+, managed by uv. Dependencies: numpy, pillow, pillow-heif, textual.

## Layout

| File | Role |
|---|---|
| `src/vivid/engine.py` | Pure NumPy image math. No I/O beyond load/save helpers, no UI. |
| `src/vivid/looks/*.json` | Look definitions (data, not code). `everyday_vivid.json` is the default; the rest are opt-in styles (see README "The looks"). Each has `title` (≤16 chars), `tagline`, `description`. |
| `src/vivid/pipeline.py` | `Options`, look resolution, `grade_array`, file naming, parallel `run_batch`, LUT export. |
| `src/vivid/compare.py` | Renders small previews and writes the before/after HTML page (`build_compare`: strengths) and the all-looks page (`build_gallery`) (cached in `~/Library/Caches/vivid/compare`, last 5 kept). |
| `src/vivid/macos.py` | Finder pickers via AppleScript (`osascript`) and Reveal in Finder. |
| `src/vivid/presets.py` | Built-in presets (Everyday 75, Indoor 50, Bold 100) + user presets in `~/.config/vivid/presets.json`. |
| `src/vivid/cli.py` | argparse CLI. No subcommand → TUI. |
| `src/vivid/tui.py` | Textual app. UI only; all real work is delegated to `pipeline` / `compare` in worker threads. Custom widgets: `IntensitySlider` (tick ruler), `LookChip` (look grid, built from `available_looks()`), `PresetCard`, `SettingRow`; custom `vivid` theme (amber accent). |
| `luts/*.cube` | Committed LUTs, one per look, generated from the look JSON. |
| `tests/` | Engine, pipeline/CLI, and TUI (Textual `run_test` pilot) tests on synthetic images. |

## How grading works

Images are float32 arrays `(H, W, 3)` in `0..1`, in the photo's own color space (iPhone = Display P3).
The embedded ICC profile is carried through untouched; there is no color-space conversion.

Pipeline for every photo, always in this order (`pipeline.grade_array`):

1. `engine.auto_normalize(x, **look["auto"])`: per-photo exposure lift and partial gray-world white balance.
   Statistics are measured on a downsampled copy. It **never darkens** (`max_down=0`) because bright skies
   and backdrops fool the meter.
2. `look["color"]`: per-pixel ops (`engine.COLOR_OPS`). For speed these are baked once into a 65³ LUT
   (`engine.bake_lut`) and applied with Pillow's C `Color3DLUT`. `grade_array(..., exact=True)` runs the raw
   math instead; the two must stay within ~1/255 on average (see `test_fast_lut_path_matches_exact_math`).
3. `look["fx"]`: spatial ops (`engine.FX_OPS`: clarity, vignette, grain, glow, halation, dodge). These cannot
   live in a LUT. Grain amplitude drops on images smaller than `WORK_LONG_EDGE` so previews match full-res.
4. Strength blend: `y + s * (graded - y)`, where `y` is the auto-corrected image and `s = strength / 100`.

A look is JSON:

```json
{
  "name": "everyday_vivid",
  "auto":  {"exposure": 0.5, "wb": 0.25},
  "color": [["curve", {"points": [[0,0],[1,1]], "channel": "luma"}], ["vibrance", {"amount": 0.4, "protect_skin": 1.0}]],
  "fx":    [["clarity", {"amount": 0.2, "radius": 40}], ["vignette", {"strength": 0.06}]]
}
```

Each op is `[name, kwargs]`, where `name` is a key of `COLOR_OPS` / `FX_OPS` and kwargs match the function signature.
Spatial radii are defined at a 2400 px long edge (`WORK_LONG_EDGE`) and scale with image size, so previews and
full-res renders match.

## Invariants (do not break these)

- **Never modify or overwrite an original.** Outputs go to `<photo folder>/graded/` (or `--out`).
  `process_file` refuses `src == dst`. `test_batch_writes_graded_folder_and_leaves_originals` checks hashes.
- **Skin stays natural.** Saturation/vibrance/hue ops in the default look use `protect_skin=1.0`; skin is
  detected by `engine.skin_weight` (orange hues ~18°, moderate saturation; very saturated oranges like red rock
  are excluded). Clarity skips skin. Keep `test_skin_is_protected` passing.
- **Greys stay grey.** `vibrance(protect_neutrals=...)` and `hue_pull(min_sat=...)` stop faint casts in walls
  and concrete from being amplified. Keep `test_neutrals_stay_neutral` passing.
- **Look must be universal.** No scene-specific hue shifts (e.g. pushing yellow-greens to green turns yellow
  walls and autumn leaves green) and no position-dependent effects (`dodge` assumes a face location) in the
  default look.
- **LUT = color ops only.** If you change a look's `color`, regenerate its `luts/<look>.cube`.
- **Universal rules are for the default look.** The other looks are deliberate styles: they may saturate skin,
  warm neutrals or tint shadows (teal & orange, tungsten). Every look must still keep a grey ramp monotone with
  no strong shadow cast (`test_every_look_keeps_grey_ramp_monotone_and_shadows_clean`) and have display
  metadata (`test_every_look_has_display_metadata`).
- **TUI and CLI share one code path** (`pipeline.run_batch`). Don't put grading logic in `tui.py` or `cli.py`.
- **Keep EXIF and ICC.** Outputs keep capture date/camera EXIF (orientation reset to 1, since pixels are
  already upright) and the original ICC profile.
- **Process pools go through `pipeline.make_pool`.** Textual replaces `sys.stderr` with an object whose
  `fileno()` is invalid, and multiprocessing's resource tracker then fails with "bad value(s) in fds_to_keep".
  `make_pool` starts workers with the real stdio. `test_batch_survives_tui_stderr` guards this.
- **Check UI changes visually.** Render the TUI headlessly (`app.run_test()` + `app.export_screenshot()` → SVG)
  at ~150×44 and look at it; text that is too long gets clipped, not wrapped, in fixed-width rows.
- **Never commit photos.** This repo is public. `.gitignore` blocks image files; tests generate synthetic
  images. Don't add sample photos of people.

## Adding or tuning a look

1. Copy a look in `src/vivid/looks/` to a new name and edit the ops. Building blocks (`engine.COLOR_OPS`):
   `curve`, `fade` (matte blacks / tinted lift), `split_tone`, `white_balance`, `hue_pull` (per-hue HSL move),
   `saturation`, `vibrance`, `skin`, `mixer` (channel mixer / calibration), `mono`, `lgg`, `levels`.
2. It appears automatically in `--look`, `vivid looks`, the TUI grid and the gallery page. Add it to
   `pipeline.LOOK_ORDER` to place it; the TUI grid is 3 columns, so keep `title` short.
3. Check it visually on varied photos (people, greenery, sky, indoor tungsten, product):
   `uv run vivid looks <photos>` or `uv run vivid compare <photos> --look <name>`.
4. Run `uv run pytest` and export its LUT to `luts/<name>.cube`.
5. Recreating a paid style: build it from public descriptions and published before/afters, never from the
   vendor's files, and give it a generic name (no brand names in look keys or titles).

## Performance notes

- A full-res 18 MP iPhone photo takes ~2 s; `run_batch` uses up to 3 worker processes (`default_jobs`) because
  each photo needs ~1-2 GB of RAM while grading.
- Large Gaussian blurs run on a downsampled copy (`engine.gaussian_blur`); skin masks for clarity are computed
  at reduced resolution. Both are smooth by design, so this doesn't change the look.
