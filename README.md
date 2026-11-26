# vivid

One consistent, vibrant color grade for all your photos, with a terminal app to run it.

`vivid` makes scenery richer (greens, yellows, skies) while keeping **skin tones natural** and
**greys neutral**, then saves graded copies next to your photos. Your originals are never changed.

It was tuned on iPhone photos (HEIC/JPEG, Display P3) for everyday and travel shots.

## Install

Needs [uv](https://docs.astral.sh/uv/) and macOS (the Finder picker uses AppleScript; everything else is cross-platform).

```bash
uv tool install git+https://github.com/YashedP/vivid
```

Update later with `uv tool upgrade vivid`.

## Use it

```bash
vivid
```

1. **Choose photos…** (or **Folder…**) opens Finder. You can also drag files into the box and press Enter.
2. Pick a look: **Everyday Vivid** (default) or **Warm Editorial** (`w` switches).
3. Pick a preset card: **Indoor 50**, **Everyday 75** (default) or **Bold 100**, or drag the **Intensity** ruler
   (click it, then ←/→ for ±1, shift+←/→ for ±10).
4. Toggle adjustments: auto exposure, auto white balance, clarity, vignette.
5. **Compare** opens a page in your browser with a drag slider for a few sample photos at 50/75/100%.
6. **Grade N photos** writes everything to a `graded/` folder next to each photo, then **Reveal in Finder**.

Keys: `o` photos · `f` folder · `w` look · `1` `2` `3` presets · `c` compare · `r` grade · `l` activity log · `q` quit.

Save option combinations with **Save as preset…** (stored in `~/.config/vivid/presets.json`).

### Without the app

```bash
vivid run ~/Pictures/trip                     # a folder (one level deep) or individual files
vivid run IMG_*.HEIC --strength 50 --no-vignette
vivid run ~/Pictures/trip --preset Bold --out ~/Desktop/trip-graded
vivid run ~/Pictures/shoot --look warm_editorial
vivid compare ~/Pictures/trip                 # before/after page only
vivid lut --out everyday_vivid.cube           # export the LUT
```

## What it does to each photo

1. **Auto-correction** (per photo): lifts photos that came out dark (never darkens) and softens color casts a little.
2. **The look**, one of:
   - `everyday_vivid` (default): gentle tone curve, richer greens/yellows, deeper blue skies, skin-protected vibrance.
     Made to work on everything.
   - `warm_editorial`: warm creamy highlights, deep shadows, saturated tan skin, leather and wood. Fitted to a
     warm studio-portrait before/after. Best on portraits and beige/neutral scenes; it warms indoor shots a lot
     and makes darker skin quite deep, so use a lower intensity there.
3. **Finish**: clarity on scenery (skin is left smooth) and, for Everyday Vivid, a very light vignette.
4. **Strength** blends between step 1 and the full result.

Output: full-resolution JPEG (quality 95, no chroma subsampling) with the original color profile and EXIF
(capture date, camera) kept. It is ready to post; Instagram downsizes to 1080 px wide on its own.

## The LUT

[`luts/everyday_vivid.cube`](luts/everyday_vivid.cube) and [`luts/warm_editorial.cube`](luts/warm_editorial.cube)
are the color part of each look as a 33-point 3D LUT for
Photoshop (Color Lookup), DaVinci Resolve, Premiere, Final Cut, etc. A LUT can only hold per-pixel color, so it
does **not** include auto-correction, clarity or the vignette. Use `vivid` for the full look.

## Limits

- Tested on daylight, indoor, portrait and product shots. Night, sunsets, snow and food are less tested.
- Auto-correction rescues photos that are clearly off; it won't fully fix a badly exposed or strongly tinted photo.
- RAW/DNG files are not supported yet.

## Development

```bash
uv sync
uv run pytest
uv run vivid
```

See [AGENTS.md](AGENTS.md) for how the code is organized and the rules changes must follow.

## License

MIT
