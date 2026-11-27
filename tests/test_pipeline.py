import hashlib
import json

from PIL import Image

from vivid import presets
from vivid.cli import main
from vivid.pipeline import Options, collect_images, plan_outputs, run_batch


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_batch_writes_graded_folder_and_leaves_originals(photo_dir):
    files = collect_images([photo_dir])
    before = {f: digest(f) for f in files}
    results = run_batch(files, Options(), jobs=1)
    assert all(err is None for *_, err in results)
    assert {f: digest(f) for f in files} == before, "originals must never change"
    outs = sorted(p.name for p in (photo_dir / "graded").iterdir())
    assert outs == ["IMG_0001.jpg", "IMG_0002.jpg", "IMG_0002_png.jpg"]


def test_exif_date_is_kept(photo_dir):
    files = collect_images([photo_dir / "IMG_0001.jpg"])
    run_batch(files, Options(), jobs=1)
    with Image.open(photo_dir / "graded" / "IMG_0001.jpg") as im:
        assert im.getexif().get(0x0132) == "2026:07:18 11:30:00"


def test_collect_skips_graded_and_dedupes(photo_dir):
    run_batch(collect_images([photo_dir]), Options(), jobs=1)
    again = collect_images([photo_dir, photo_dir / "IMG_0001.jpg", photo_dir / "graded" / "IMG_0001.jpg"])
    assert len(again) == 3 and all(p.parent == photo_dir for p in again)


def test_parallel_matches_serial(photo_dir, tmp_path):
    files = collect_images([photo_dir])
    run_batch(files, Options(), out_dir=tmp_path / "a", jobs=1)
    run_batch(files, Options(), out_dir=tmp_path / "b", jobs=2)
    for f in (tmp_path / "a").iterdir():
        assert digest(f) == digest(tmp_path / "b" / f.name)


def test_out_dir_collisions_across_folders(tmp_path, photo_dir):
    pairs = plan_outputs(collect_images([photo_dir]), out_dir=tmp_path / "o")
    assert len({str(d) for _, d in pairs}) == len(pairs)


def test_cli_run_and_lut(photo_dir, tmp_path, capsys):
    assert main(["run", str(photo_dir), "--strength", "50", "--no-vignette", "--jobs", "1"]) == 0
    assert (photo_dir / "graded" / "IMG_0001.jpg").exists()
    assert main(["lut", "--out", str(tmp_path / "x.cube")]) == 0
    assert "LUT_3D_SIZE 33" in (tmp_path / "x.cube").read_text()


def test_compare_page(photo_dir, tmp_path, monkeypatch):
    import vivid.compare as c
    monkeypatch.setattr(c, "CACHE", tmp_path / "cache")
    page = c.build_compare(collect_images([photo_dir]), Options(), samples=2, out_root=tmp_path / "cache")
    html = page.read_text()
    assert "Everyday Vivid" in html
    for level in (50, 75, 100):
        assert len(list((page.parent / f"s{level}").iterdir())) == 2


def test_presets_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    presets.save_user("Travel", Options(strength=90, vignette=False))
    assert presets.all_presets()["Travel"] == Options(strength=90, vignette=False)
    assert json.loads(presets.config_path().read_text())["Travel"]["strength"] == 90
    try:
        presets.save_user("Bold", Options())
        raise AssertionError("built-in names must be protected")
    except ValueError:
        pass


def test_finder_picker_scripts_compile():
    import subprocess
    import sys

    import pytest

    from vivid import macos
    if sys.platform != "darwin":
        pytest.skip("macOS only")
    for script in (macos._PICK_FILES, macos._PICK_FOLDER):
        r = subprocess.run(["osacompile", "-o", "/dev/null", "-e", script], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_gallery_renders_every_look(photo_dir, tmp_path):
    import vivid.compare as c
    from vivid.pipeline import available_looks
    page = c.build_gallery(collect_images([photo_dir]), Options(), samples=1, out_root=tmp_path / "cache")
    html = page.read_text()
    for look in available_looks():
        assert len(list((page.parent / look).iterdir())) == 1
        assert f'data-v="{look}"' in html


def test_every_look_has_display_metadata():
    from vivid.pipeline import available_looks, look_info
    looks = available_looks()
    assert looks[0] == "everyday_vivid" and len(looks) >= 12
    for name in looks:
        info = look_info(name)
        assert info["title"] and info["tagline"] and info["description"], name
        assert len(info["title"]) <= 16, "fits a TUI look chip"


def test_cli_looks_only_renders_the_shortlist(photo_dir, tmp_path, monkeypatch, capsys):
    import vivid.compare as c
    monkeypatch.setattr(c, "CACHE", tmp_path / "cache")
    assert main(["looks", str(photo_dir), "--only", "chrome_doc,bw_classic", "--samples", "1", "--no-open"]) == 0
    from pathlib import Path
    page = Path(capsys.readouterr().out.strip())
    assert sorted(p.name for p in page.parent.iterdir() if p.is_dir()) == ["bw_classic", "chrome_doc", "original"]
    assert main(["looks", str(photo_dir), "--only", "nope", "--no-open"]) == 2
