# vivid

One consistent, vibrant color grade for all your photos, with a terminal app to run it, plus a free collection
of 12 looks modeled on the styles people usually pay for in LUT and preset packs.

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
2. Pick a look from the grid (`w` / `W` step through them). **All looks** (`g`) opens a page with every look on
   a few of your photos so you can pick by eye.
3. Pick a preset card: **Indoor 50**, **Everyday 75** (default) or **Bold 100**, or drag the **Intensity** ruler
   (click it, then ←/→ for ±1, shift+←/→ for ±10).
4. Toggle adjustments: auto exposure, auto white balance, clarity, vignette.
5. **Compare** opens a page in your browser with a drag slider for a few sample photos at 50/75/100%.
6. **Grade N photos** writes everything to a `graded/` folder next to each photo, then **Reveal in Finder**.

Keys: `o` photos · `f` folder · `w`/`W` next/previous look · `g` all looks · `1` `2` `3` presets · `c` compare · `r` grade · `l` activity log · `q` quit.

Save option combinations with **Save as preset…** (stored in `~/.config/vivid/presets.json`).

### Without the app

```bash
vivid run ~/Pictures/trip                     # a folder (one level deep) or individual files
vivid run IMG_*.HEIC --strength 50 --no-vignette
vivid run ~/Pictures/trip --preset Bold --out ~/Desktop/trip-graded
vivid run ~/Pictures/shoot --look warm_editorial
vivid compare ~/Pictures/trip                 # before/after page only
vivid looks                                   # list the looks
vivid looks ~/Pictures/trip                   # every look on 3 sample photos, in the browser
vivid lut --look teal_orange --out teal.cube  # export any look as a LUT
```

## What it does to each photo

1. **Auto-correction** (per photo): lifts photos that came out dark (never darkens) and softens color casts a little.
2. **The look** you picked (see [the collection](#the-looks) below).
3. **Finish**: the look's spatial effects, e.g. clarity on scenery (skin is left smooth), vignette, film grain, halation.
4. **Strength** blends between step 1 and the full result.

Output: full-resolution JPEG (quality 95, no chroma subsampling) with the original color profile and EXIF
(capture date, camera) kept. It is ready to post; Instagram downsizes to 1080 px wide on its own.

## The looks

Each look is rebuilt from scratch from how its style is publicly described (tone curve, split toning, HSL moves,
grain), then tuned by eye on real photos. No paid files were downloaded or copied; the names are generic, and the
"style" column only says which well-known look each one is modeled on.

| Look | Style it recreates | Best for |
|---|---|---|
| `everyday_vivid` (default) | Clean vibrant edit: richer greens and skies, natural skin, neutral greys | Everything |
| `warm_editorial` | Warm editorial portrait preset (fitted to a published before/after) | Portraits, beige/neutral scenes |
| `portrait_film` | Warm portrait film (Portra-style): soft contrast, lifted blacks, golden skin, olive greens | People, weddings, golden hour |
| `golden_film` | Consumer gold film (Kodak Gold-style): golden cast, rich yellows, grain | Summer, travel, nostalgia |
| `pastel_film` | Airy pastel film (Fuji 400H-style): low contrast, minty greens, cyan-tinted blacks | Outdoor portraits, greenery |
| `light_airy` | Light & airy wedding preset: bright, soft, clean skin | Bright daylight, weddings |
| `rich_slide` | Slide film (Kodachrome/Velvia-style): strong contrast, deep skies, saturated reds/yellows | Landscapes, travel |
| `chrome_doc` | Muted documentary (Classic Chrome-style): restrained color, firm shadows, cyan skies | Street, architecture |
| `teal_orange` | Blockbuster teal & orange: teal shadows and skies, warm skin | Cinematic city/travel |
| `night_tungsten` | Tungsten cinema film (CineStill 800T-style): cool cast, teal shadows, red halation around lights | Night, neon, indoor light |
| `moody_matte` | Dark & moody preset: faded deep shadows, earthy greens, muted blues | Overcast, forests, interiors |
| `bw_classic` | Classic B&W (Tri-X-style): red-filter mix, punchy contrast, grain | Anything with good light |

Styled looks don't follow every everyday rule: some saturate skin, warm neutrals or tint shadows on purpose.
Lower the intensity (50 is a good start) if one is too much for a photo.

## LUTs

[`luts/`](luts/) has every look's color part as a 33-point 3D `.cube` LUT for Photoshop (Color Lookup),
DaVinci Resolve, Premiere, Final Cut, etc. A LUT can only hold per-pixel color, so it does **not** include
auto-correction, clarity, vignette, grain or halation. Use `vivid` for the full look.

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
