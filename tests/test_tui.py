import pytest
from textual.widgets import Button, Input, Switch

from vivid import macos
from vivid.tui import VividApp


@pytest.mark.asyncio
async def test_tui_pick_options_and_run(photo_dir, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(macos, "pick_files", lambda: sorted(photo_dir.glob("*.jpg")))
    app = VividApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.click("#pick")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert len(app.files) == 2

        await pilot.click("#s50")
        assert app.opts.strength == 50
        assert "sel" in app.query_one("#s50", Button).classes

        app.query_one("#vignette", Switch).value = False
        await pilot.pause()
        assert app.opts.vignette is False

        app.query_one("#strength", Input).value = "85"
        await pilot.pause()
        assert app.opts.strength == 85

        await pilot.click("#run")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert (photo_dir / "graded" / "IMG_0001.jpg").exists()
        assert app.query_one("#reveal", Button).disabled is False


@pytest.mark.asyncio
async def test_tui_paste_paths_and_preset(photo_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = VividApp()
    async with app.run_test(size=(140, 45)) as pilot:
        inp = app.query_one("#paths", Input)
        inp.value = str(photo_dir).replace(" ", "\\ ")
        await pilot.click("#paths")
        await pilot.press("enter")
        await pilot.pause()
        assert len(app.files) == 3
        app.query_one("#preset").value = "Bold"
        await pilot.pause()
        assert app.opts.strength == 100


@pytest.mark.asyncio
async def test_tui_run_without_photos_warns():
    app = VividApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.click("#run")
        await pilot.pause()
        assert app.busy is False
