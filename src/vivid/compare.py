"""Before/after comparison page: renders small previews and writes a self-contained HTML viewer."""
from __future__ import annotations

import html
import json
import shutil
import subprocess
import time
from dataclasses import replace
from pathlib import Path

from . import engine
from .pipeline import Options, available_looks, default_jobs, look_info, make_pool, process_file

PREVIEW_EDGE = 1600
CACHE = Path.home() / "Library" / "Caches" / "vivid" / "compare"


def pick_samples(files: list[Path], n: int) -> list[Path]:
    """Evenly spread picks so a 300-photo trip is represented start to end."""
    if len(files) <= n:
        return list(files)
    if n <= 1:
        return [files[len(files) // 2]]
    step = (len(files) - 1) / (n - 1)
    return [files[round(i * step)] for i in range(n)]


def _render_original(src: Path, dst: Path) -> None:
    x, icc = engine.load(src, PREVIEW_EDGE)
    engine.save_jpeg(engine.to_image(x), dst, icc=icc, quality=90)


def build_compare(files: list[Path], opts: Options, samples: int = 6,
                  strengths: tuple[int, ...] = (50, 75, 100), out_root: Path = CACHE) -> Path:
    picks = pick_samples(files, samples)
    levels = sorted(set(strengths) | {opts.strength})
    out = out_root / time.strftime("%Y%m%d-%H%M%S")
    (out / "original").mkdir(parents=True, exist_ok=True)
    jobs = []
    names = []
    for i, src in enumerate(picks):
        name = f"{i:02d}_{src.stem}"
        names.append((name, src.name))
        jobs.append((_render_original, (src, out / "original" / f"{name}.jpg")))
        for s in levels:
            jobs.append((process_file, (src, out / f"s{s}" / f"{name}.jpg", replace(opts, strength=s), PREVIEW_EDGE)))
    with make_pool(max(2, default_jobs())) as pool:
        for f in [pool.submit(fn, *args) for fn, args in jobs]:
            f.result()
    variants = [(f"s{s}", f"{s}%") for s in levels]
    (out / "index.html").write_text(_html(names, variants, f"s{opts.strength}",
                                          f"{look_info(opts.look)['title']} · strength"))
    _prune(out_root, keep=5)
    return out / "index.html"


def build_gallery(files: list[Path], opts: Options, samples: int = 3, looks: list[str] | None = None,
                  out_root: Path | None = None) -> Path:
    """Every look on a few sample photos, at the current strength and adjustments: pick a look by eye."""
    picks = pick_samples(files, samples)
    looks = looks or available_looks()
    out_root = out_root or CACHE
    out = out_root / (time.strftime("%Y%m%d-%H%M%S") + "-looks")
    (out / "original").mkdir(parents=True, exist_ok=True)
    jobs, names = [], []
    for i, src in enumerate(picks):
        name = f"{i:02d}_{src.stem}"
        names.append((name, src.name))
        jobs.append((_render_original, (src, out / "original" / f"{name}.jpg")))
        for look in looks:
            jobs.append((process_file, (src, out / look / f"{name}.jpg", replace(opts, look=look), PREVIEW_EDGE)))
    with make_pool(max(2, default_jobs())) as pool:
        for f in [pool.submit(fn, *args) for fn, args in jobs]:
            f.result()
    variants = [(look, look_info(look)["title"]) for look in looks]
    current = opts.look if opts.look in looks else looks[0]
    (out / "index.html").write_text(_html(names, variants, current, f"all looks · strength {opts.strength}%"))
    _prune(out_root, keep=5)
    return out / "index.html"


def _prune(root: Path, keep: int) -> None:
    runs = sorted(p for p in root.iterdir() if p.is_dir())
    for old in runs[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


def open_in_browser(path: Path) -> None:
    subprocess.run(["open", str(path)], check=False)


def _html(names: list[tuple[str, str]], variants: list[tuple[str, str]], current: str, title: str) -> str:
    """variants: (folder, label) pairs; each folder holds one graded jpg per name."""
    buttons = "".join(f'<button data-v="{html.escape(v)}" class="{"on" if v == current else ""}">'
                      f'{html.escape(label)}</button>' for v, label in variants)
    data = json.dumps([n for n, _ in names])
    labels = json.dumps([html.escape(label) for _, label in names])
    vlist = json.dumps([v for v, _ in variants])
    vlabels = json.dumps({v: label for v, label in variants})
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>vivid · {html.escape(title)}</title>
<style>
:root {{ --bg:#111; --fg:#eee; --muted:#999; --accent:#6cf; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.4 -apple-system,system-ui,sans-serif; }}
header {{ position:sticky; top:0; z-index:5; background:rgba(17,17,17,.92); backdrop-filter:blur(8px);
  padding:12px 16px; display:flex; flex-wrap:wrap; gap:12px; align-items:center; border-bottom:1px solid #222; }}
h1 {{ font-size:16px; margin:0 12px 0 0; }}
.seg {{ display:flex; flex-wrap:wrap; gap:4px; }}
.seg button {{ background:#222; color:var(--fg); border:1px solid #333; border-radius:6px; padding:6px 12px; cursor:pointer; font:inherit; }}
.seg button.on {{ background:var(--accent); color:#000; border-color:var(--accent); }}
.hint {{ color:var(--muted); font-size:13px; }}
main {{ max-width:1200px; margin:0 auto; padding:16px; display:grid; gap:28px; }}
figure {{ margin:0; }}
figcaption {{ color:var(--muted); margin:8px 2px 0; display:flex; justify-content:space-between; gap:8px; overflow-wrap:anywhere; }}
.cmp {{ position:relative; overflow:hidden; border-radius:8px; user-select:none; touch-action:none; cursor:ew-resize; background:#000; }}
.cmp img {{ display:block; width:100%; height:auto; pointer-events:none; }}
.cmp .before {{ position:absolute; inset:0; clip-path:inset(0 calc(100% - var(--x,50%)) 0 0); }}
.cmp .line {{ position:absolute; top:0; bottom:0; left:var(--x,50%); width:2px; background:#fff; transform:translateX(-1px); box-shadow:0 0 6px #000; }}
.cmp .line::after {{ content:"⇆"; position:absolute; top:50%; left:50%; transform:translate(-50%,-50%);
  background:#fff; color:#000; border-radius:50%; width:32px; height:32px; display:grid; place-items:center; }}
.tag {{ position:absolute; top:10px; padding:2px 8px; border-radius:4px; background:rgba(0,0,0,.6); font-size:12px; }}
.tag.l {{ left:10px; }} .tag.r {{ right:10px; }}
</style></head><body>
<header><h1>vivid · {html.escape(title)}</h1><div class="seg" id="seg">{buttons}</div>
<span class="hint">Drag across a photo · left = original, right = graded · ←/→ or number keys switch</span></header>
<main id="main"></main>
<script>
const names = {data}, labels = {labels}, variants = {vlist}, vlabels = {vlabels};
let s = {json.dumps(current)};
const main = document.getElementById("main");
names.forEach((n, i) => main.insertAdjacentHTML("beforeend", `
  <figure><div class="cmp" style="--x:50%">
    <img class="after" data-n="${{n}}" src="${{s}}/${{n}}.jpg" alt="graded">
    <img class="before" src="original/${{n}}.jpg" alt="original"><div class="line"></div>
    <span class="tag l">original</span><span class="tag r">graded</span></div>
  <figcaption><span>${{labels[i]}}</span><span class="cur">${{vlabels[s]}}</span></figcaption></figure>`));
document.querySelectorAll(".cmp").forEach(el => {{
  const move = e => {{ const r = el.getBoundingClientRect();
    el.style.setProperty("--x", Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1) * 100 + "%"); }};
  el.addEventListener("pointerdown", e => {{ el.setPointerCapture(e.pointerId); move(e); }});
  el.addEventListener("pointermove", e => {{ if (e.buttons || e.pointerType === "mouse") move(e); }});
}});
function set(v) {{ s = v;
  document.querySelectorAll("img.after").forEach(i => i.src = `${{v}}/${{i.dataset.n}}.jpg`);
  document.querySelectorAll(".cur").forEach(c => c.textContent = vlabels[v]);
  document.querySelectorAll("#seg button").forEach(b => b.classList.toggle("on", b.dataset.v === v)); }}
document.getElementById("seg").addEventListener("click", e => {{ if (e.target.dataset.v) set(e.target.dataset.v); }});
addEventListener("keydown", e => {{
  const i = variants.indexOf(s);
  if (e.key === "ArrowRight") set(variants[(i + 1) % variants.length]);
  else if (e.key === "ArrowLeft") set(variants[(i - 1 + variants.length) % variants.length]);
  else if (/^[1-9]$/.test(e.key) && variants[+e.key - 1]) set(variants[+e.key - 1]); }});
</script></body></html>
"""
