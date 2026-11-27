"""Command line. `vivid` alone opens the TUI; subcommands do the same work headlessly."""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from . import __version__
from .pipeline import Options, available_looks, collect_images, export_lut, look_info, run_batch
from .presets import all_presets


def _add_option_flags(p: argparse.ArgumentParser, paths: str = "+") -> None:
    p.add_argument("paths", nargs=paths, help="photos and/or folders (folders: one level deep)")
    p.add_argument("--preset", help="start from a preset (Everyday, Indoor, Bold, or one you saved)")
    p.add_argument("--strength", type=int, help="look intensity 0-100 (default 75)")
    p.add_argument("--look", choices=available_looks(), help="which look (default everyday_vivid)")
    p.add_argument("--no-auto-exposure", action="store_true", help="don't brighten dark photos")
    p.add_argument("--no-auto-wb", action="store_true", help="don't reduce color casts")
    p.add_argument("--no-clarity", action="store_true", help="skip local contrast")
    p.add_argument("--no-vignette", action="store_true", help="skip the light vignette")


def _options(a: argparse.Namespace) -> Options:
    opts = Options()
    if a.preset:
        presets = all_presets()
        if a.preset not in presets:
            sys.exit(f"unknown preset '{a.preset}'. Available: {', '.join(presets)}")
        opts = presets[a.preset]
    if a.strength is not None:
        if not 0 <= a.strength <= 100:
            sys.exit("--strength must be 0-100")
        opts = replace(opts, strength=a.strength)
    if a.look:
        opts = replace(opts, look=a.look)
    if a.no_auto_exposure:
        opts = replace(opts, auto_exposure=False)
    if a.no_auto_wb:
        opts = replace(opts, auto_wb=False)
    if a.no_clarity:
        opts = replace(opts, clarity=False)
    if a.no_vignette:
        opts = replace(opts, vignette=False)
    return opts


def cmd_run(a: argparse.Namespace) -> int:
    files = collect_images(a.paths)
    if not files:
        print("No photos found (HEIC, JPG, PNG, TIFF).", file=sys.stderr)
        return 1
    opts = _options(a)
    print(f"Grading {len(files)} photo(s) · {opts.look} · strength {opts.strength}%")

    def progress(done, total, src, err):
        status = f"FAILED: {err}" if err else "ok"
        print(f"[{done}/{total}] {src.name} {status}", flush=True)

    results = run_batch(files, opts, out_dir=Path(a.out).expanduser() if a.out else None,
                        jobs=a.jobs, on_progress=progress)
    failed = [r for r in results if r[2]]
    folders = sorted({str(r[1].parent) for r in results if r[1]})
    print(f"Done: {len(results) - len(failed)} graded, {len(failed)} failed.")
    for f in folders:
        print(f"  → {f}")
    return 1 if failed else 0


def cmd_compare(a: argparse.Namespace) -> int:
    from .compare import build_compare, open_in_browser
    files = collect_images(a.paths)
    if not files:
        print("No photos found.", file=sys.stderr)
        return 1
    page = build_compare(files, _options(a), samples=a.samples)
    print(page)
    if not a.no_open:
        open_in_browser(page)
    return 0


def cmd_looks(a: argparse.Namespace) -> int:
    if not a.paths:
        for name in available_looks():
            info = look_info(name)
            print(f"{name:16s} {info['title']:16s} {info['tagline']}")
        return 0
    from .compare import build_gallery, open_in_browser
    files = collect_images(a.paths)
    if not files:
        print("No photos found.", file=sys.stderr)
        return 1
    looks = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
    unknown = sorted(set(looks or []) - set(available_looks()))
    if unknown:
        print(f"unknown look(s): {', '.join(unknown)}. Run `vivid looks` for the list.", file=sys.stderr)
        return 2
    page = build_gallery(files, _options(a), samples=a.samples, looks=looks)
    print(page)
    if not a.no_open:
        open_in_browser(page)
    return 0


def cmd_lut(a: argparse.Namespace) -> int:
    path = export_lut(a.out, a.look, a.size)
    print(f"{path}  (color only: auto-correction, clarity and vignette can't live in a LUT)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="vivid", description="Make photos vivid with one consistent look. "
                                "Run with no arguments for the interactive app.")
    p.add_argument("--version", action="version", version=f"vivid {__version__}")
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("run", help="grade photos into a graded/ folder next to them")
    _add_option_flags(r)
    r.add_argument("--out", help="put all results in this folder instead of <photo folder>/graded")
    r.add_argument("--jobs", type=int, help="photos processed in parallel (default: auto)")
    r.set_defaults(fn=cmd_run)

    c = sub.add_parser("compare", help="open a before/after page for a sample of photos")
    _add_option_flags(c)
    c.add_argument("--samples", type=int, default=6, help="how many photos to preview (default 6)")
    c.add_argument("--no-open", action="store_true", help="just print the page path")
    c.set_defaults(fn=cmd_compare)

    g = sub.add_parser("looks", help="list the looks, or open a page showing every look on your photos")
    _add_option_flags(g, paths="*")
    g.add_argument("--samples", type=int, default=3, help="how many photos to preview (default 3)")
    g.add_argument("--only", help="comma-separated looks to render (default: all)")
    g.add_argument("--no-open", action="store_true", help="just print the page path")
    g.set_defaults(fn=cmd_looks)

    lut = sub.add_parser("lut", help="export the look as a .cube LUT")
    lut.add_argument("--out", default="everyday_vivid.cube")
    lut.add_argument("--look", default="everyday_vivid", choices=available_looks())
    lut.add_argument("--size", type=int, default=33)
    lut.set_defaults(fn=cmd_lut)

    a = p.parse_args(argv)
    if a.cmd is None:
        from .tui import VividApp
        VividApp().run()
        return 0
    return a.fn(a)
