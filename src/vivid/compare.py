"""Before/after comparison page: renders small previews and writes a self-contained HTML viewer."""
from __future__ import annotations

import html
import json
import shutil
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from . import engine
from .pipeline import Options, default_jobs, process_file

PREVIEW_EDGE = 1600
CACHE = Path.home() / "Library" / "Caches" / "vivid" / "compare"


def pick_samples(files: list[Path], n: int) -> list[Path]:
    """Evenly spread picks so a 300-photo trip is represented start to end."""
    if len(files) <= n:
        return list(files)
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
    with ProcessPoolExecutor(max_workers=max(2, default_jobs())) as pool:
        for f in [pool.submit(fn, *args) for fn, args in jobs]:
            f.result()
    (out / "index.html").write_text(_html(names, levels, opts.strength))
    _prune(out_root, keep=5)
    return out / "index.html"


def _prune(root: Path, keep: int) -> None:
    runs = sorted(p for p in root.iterdir() if p.is_dir())
    for old in runs[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


def open_in_browser(path: Path) -> None:
    subprocess.run(["open", str(path)], check=False)


def _html(names: list[tuple[str, str]], levels: list[int], current: int) -> str:
    buttons = "".join(
        f'<button data-s="{s}" class="{"on" if s == current else ""}">{s}%</button>' for s in levels)
    keys = {str(i + 1): s for i, s in enumerate(levels)}
    data = json.dumps([n for n, _ in names])
    labels = json.dumps([html.escape(label) for _, label in names])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>vivid · before / after</title>
<style>
:root {{ --bg:#111; --fg:#eee; --muted:#999; --accent:#6cf; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.4 -apple-system,system-ui,sans-serif; }}
header {{ position:sticky; top:0; z-index:5; background:rgba(17,17,17,.92); backdrop-filter:blur(8px);
  padding:12px 16px; display:flex; flex-wrap:wrap; gap:12px; align-items:center; border-bottom:1px solid #222; }}
h1 {{ font-size:16px; margin:0 12px 0 0; }}
.seg button {{ background:#222; color:var(--fg); border:1px solid #333; padding:6px 14px; cursor:pointer; font:inherit; }}
.seg button:first-child {{ border-radius:6px 0 0 6px; }} .seg button:last-child {{ border-radius:0 6px 6px 0; }}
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
<header><h1>vivid · before / after</h1><div class="seg" id="seg">{buttons}</div>
<span class="hint">Drag across a photo · left = original, right = graded · number keys switch strength</span></header>
<main id="main"></main>
<script>
const names = {data}, labels = {labels}, keys = {json.dumps(keys)};
let s = {current};
const main = document.getElementById("main");
names.forEach((n, i) => main.insertAdjacentHTML("beforeend", `
  <figure><div class="cmp" style="--x:50%">
    <img class="after" data-n="${{n}}" src="s${{s}}/${{n}}.jpg" alt="graded">
    <img class="before" src="original/${{n}}.jpg" alt="original"><div class="line"></div>
    <span class="tag l">original</span><span class="tag r">graded</span></div>
  <figcaption><span>${{labels[i]}}</span><span class="cur">${{s}}%</span></figcaption></figure>`));
document.querySelectorAll(".cmp").forEach(el => {{
  const move = e => {{ const r = el.getBoundingClientRect();
    el.style.setProperty("--x", Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1) * 100 + "%"); }};
  el.addEventListener("pointerdown", e => {{ el.setPointerCapture(e.pointerId); move(e); }});
  el.addEventListener("pointermove", e => {{ if (e.buttons || e.pointerType === "mouse") move(e); }});
}});
function set(v) {{ s = v;
  document.querySelectorAll("img.after").forEach(i => i.src = `s${{v}}/${{i.dataset.n}}.jpg`);
  document.querySelectorAll(".cur").forEach(c => c.textContent = v + "%");
  document.querySelectorAll("#seg button").forEach(b => b.classList.toggle("on", +b.dataset.s === v)); }}
document.getElementById("seg").addEventListener("click", e => {{ if (e.target.dataset.s) set(+e.target.dataset.s); }});
addEventListener("keydown", e => {{ if (keys[e.key]) set(keys[e.key]); }});
</script></body></html>
"""
