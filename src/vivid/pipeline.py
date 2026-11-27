"""Turning files into graded files: options, look resolution, batch processing.

Everything the TUI and CLI do goes through here, so both behave identically.
"""
from __future__ import annotations

import copy
import sys
from contextlib import contextmanager
import json
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
from PIL import Image

from . import engine

IMAGE_EXTS = {".heic", ".heif", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}
OUTPUT_DIRNAME = "graded"
DEFAULT_LOOK = "everyday_vivid"
LUT_SIZE = 65


@dataclass
class Options:
    """User-facing knobs. strength is 0-100 (%)."""
    strength: int = 75
    auto_exposure: bool = True
    auto_wb: bool = True
    clarity: bool = True
    vignette: bool = True
    look: str = DEFAULT_LOOK

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Options":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


# ---------------------------------------------------------------- looks
# Display order: the default first, then roughly clean -> warm -> cool -> moody -> mono. Unlisted looks go last.
LOOK_ORDER = ["everyday_vivid", "warm_editorial", "portrait_film", "golden_film", "pastel_film", "light_airy",
              "rich_slide", "chrome_doc", "teal_orange", "night_tungsten", "moody_matte", "bw_classic"]


def available_looks() -> list[str]:
    files = resources.files("vivid.looks").iterdir()
    names = [f.name[:-5] for f in files if f.name.endswith(".json")]
    rank = {n: i for i, n in enumerate(LOOK_ORDER)}
    return sorted(names, key=lambda n: (rank.get(n, len(rank)), n))


def look_info(name: str) -> dict:
    """Display metadata: title, tagline (short, fits a TUI row) and description."""
    look = load_look(name)
    title = look.get("title") or name.replace("_", " ").title()
    return {"name": name, "title": title, "tagline": look.get("tagline", ""),
            "description": look.get("description", "")}


def load_look(name: str = DEFAULT_LOOK) -> dict:
    path = resources.files("vivid.looks") / f"{name}.json"
    return json.loads(path.read_text())


def resolve_look(opts: Options) -> dict:
    """Apply the on/off toggles to a look. Strength is applied later as a blend."""
    look = copy.deepcopy(load_look(opts.look))
    auto = look.setdefault("auto", {})
    if not opts.auto_exposure:
        auto["exposure"] = 0
    if not opts.auto_wb:
        auto["wb"] = 0
    drop = set()
    if not opts.clarity:
        drop.add("clarity")
    if not opts.vignette:
        drop.add("vignette")
    look["fx"] = [op for op in look.get("fx", []) if op[0] not in drop]
    return look


# ---------------------------------------------------------------- single image
@lru_cache(maxsize=8)
def _baked(color_ops_json: str) -> np.ndarray:
    return engine.bake_lut(json.loads(color_ops_json), size=LUT_SIZE)


def grade_array(x: np.ndarray, look: dict, strength: int, exact: bool = False) -> np.ndarray:
    """auto-normalize -> look, blended by strength (0 = auto-correction only, 100 = full look).
    Color ops go through a baked 65^3 LUT (much faster, < 0.5/255 difference); exact=True skips it."""
    auto = look.get("auto") or {}
    y, _ = engine.auto_normalize(x, **auto) if any(auto.values()) else (x, {})
    ops = look.get("color", [])
    if exact:
        graded = engine.apply_color(y, ops)
    else:
        graded = engine.apply_lut(y, _baked(json.dumps(ops, sort_keys=True)))
    graded = engine.apply_fx(np.clip(graded, 0, 1), look.get("fx", []))
    s = max(0, min(100, strength)) / 100
    if s != 1:
        graded = y + s * (graded - y)
    return np.clip(graded, 0, 1)


def _exif_bytes(path: Path) -> bytes | None:
    """Original EXIF (capture date etc.) with orientation reset, since pixels are already upright."""
    try:
        with Image.open(path) as im:
            exif = im.getexif()
        if not exif:
            return None
        exif[0x0112] = 1
        return exif.tobytes()
    except Exception:
        return None


def output_path_for(src: Path, out_dir: Path | None = None) -> Path:
    """<photo folder>/graded/<name>.jpg, or <out_dir>/<name>.jpg. Adds the source extension on clashes."""
    folder = Path(out_dir) if out_dir else src.parent / OUTPUT_DIRNAME
    return folder / f"{src.stem}.jpg"


def process_file(src: str | Path, dst: str | Path, opts: Options, long_edge: int | None = None) -> str:
    src, dst = Path(src), Path(dst)
    if src.resolve() == dst.resolve():
        raise ValueError(f"refusing to overwrite the original: {src}")
    look = resolve_look(opts)
    x, icc = engine.load(src, long_edge)
    out = engine.to_image(grade_array(x, look, opts.strength))
    dst.parent.mkdir(parents=True, exist_ok=True)
    engine.save_jpeg(out, dst, icc=icc, exif=None if long_edge else _exif_bytes(src))
    return str(dst)


# ---------------------------------------------------------------- many images
def collect_images(paths: Iterable[str | Path]) -> list[Path]:
    """Expand files/folders into a sorted, de-duplicated list of images.
    Folders are scanned one level deep and their graded/ subfolder is skipped."""
    found: dict[str, Path] = {}
    for p in paths:
        p = Path(str(p).strip().strip("'\"")).expanduser()
        if p.is_dir():
            for f in sorted(p.iterdir()):
                if f.is_file() and f.suffix.lower() in IMAGE_EXTS and not f.name.startswith("."):
                    found[str(f.resolve())] = f
        elif p.is_file() and p.suffix.lower() in IMAGE_EXTS and p.parent.name != OUTPUT_DIRNAME:
            found[str(p.resolve())] = p
    return list(found.values())


def plan_outputs(files: list[Path], out_dir: Path | None = None) -> list[tuple[Path, Path]]:
    """Pair each source with a destination; IMG_1.HEIC and IMG_1.JPG in one folder get distinct names."""
    used: set[str] = set()
    pairs = []
    for f in files:
        dst = output_path_for(f, out_dir)
        if str(dst) in used:
            dst = dst.with_name(f"{f.stem}_{f.suffix.lstrip('.').lower()}.jpg")
        used.add(str(dst))
        pairs.append((f, dst))
    return pairs


@contextmanager
def real_stdio():
    """Temporarily restore the process's real stdout/stderr.

    TUIs (Textual) replace sys.stderr with an object whose fileno() is invalid, and multiprocessing's
    resource tracker passes sys.stderr.fileno() to its child -> "bad value(s) in fds_to_keep".
    """
    saved = sys.stdout, sys.stderr
    try:
        if sys.__stdout__ is not None:
            sys.stdout = sys.__stdout__
        if sys.__stderr__ is not None:
            sys.stderr = sys.__stderr__
        yield
    finally:
        sys.stdout, sys.stderr = saved


def make_pool(workers: int) -> ProcessPoolExecutor:
    with real_stdio():
        pool = ProcessPoolExecutor(max_workers=workers)
        pool.submit(int).result()  # start workers (and the resource tracker) while stdio is real
    return pool


def default_jobs() -> int:
    # Full-res iPhone photos use ~1-2 GB of RAM each while grading; keep parallelism modest.
    return max(1, min(3, (os.cpu_count() or 2) // 2))


def run_batch(
    files: list[Path],
    opts: Options,
    out_dir: Path | None = None,
    jobs: int | None = None,
    on_progress: Callable[[int, int, Path, str | None], None] | None = None,
) -> list[tuple[Path, Path | None, str | None]]:
    """Grade files in parallel. on_progress(done, total, src, error) is called after each photo.
    Returns [(src, dst or None, error or None)]."""
    pairs = plan_outputs(files, out_dir)
    total = len(pairs)
    results = []
    jobs = jobs or default_jobs()
    if jobs == 1:
        for i, (src, dst) in enumerate(pairs, 1):
            try:
                process_file(src, dst, opts)
                results.append((src, dst, None))
            except Exception as e:  # keep going; report at the end
                results.append((src, None, f"{type(e).__name__}: {e}"))
            if on_progress:
                on_progress(i, total, src, results[-1][2])
        return results
    with make_pool(jobs) as pool:
        futs = {pool.submit(process_file, src, dst, opts): (src, dst) for src, dst in pairs}
        for i, fut in enumerate(as_completed(futs), 1):
            src, dst = futs[fut]
            try:
                fut.result()
                results.append((src, dst, None))
            except Exception as e:
                results.append((src, None, f"{type(e).__name__}: {e}"))
            if on_progress:
                on_progress(i, total, src, results[-1][2])
    return results


def export_lut(path: str | Path, look_name: str = DEFAULT_LOOK, size: int = 33) -> Path:
    """Bake the look's per-pixel color ops into a .cube LUT (no auto-correction, clarity or vignette)."""
    look = load_look(look_name)
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine.write_cube(path, look.get("color", []), size=size, title=look_name)
    return path
