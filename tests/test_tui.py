import pytest
from textual.widgets import Button, Input, Select, Switch

from vivid import macos
from vivid.tui import IntensitySlider, LookChip, PresetCard, VividApp


@pytest.mark.asyncio
async def test_tui_pick_options_and_run(photo_dir, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(macos, "pick_files", lambda: sorted(photo_dir.glob("*.jpg")))
    app = VividApp()
    async with app.run_test(size=(150, 44)) as pilot:
        assert str(app.query_one("#run", Button).label) == "Grade photos"
        await pilot.click("#pick")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert len(app.files) == 2
        assert str(app.query_one("#run", Button).label) == "Grade 2 photos"

        await pilot.click("#preset-indoor")
        await pilot.pause()
        assert app.opts.strength == 50
        assert "-selected" in app.query_one("#preset-indoor", PresetCard).classes

        slider = app.query_one("#slider", IntensitySlider)
        slider.focus()
        await pilot.press("right", "right", "shift+right")
        await pilot.pause()
        assert app.opts.strength == 62
        assert not app.query("PresetCard.-selected"), "no preset card matches a custom value"

        await pilot.click("#slider", offset=(slider.size.width - 1, 0))
        await pilot.pause()
        assert app.opts.strength == 100

        app.query_one("#vignette", Switch).value = False
        await pilot.pause()
        assert app.opts.vignette is False

        await pilot.click("#run")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert (photo_dir / "graded" / "IMG_0001.jpg").exists()
        assert app.query_one("#reveal", Button).display is True
        assert len(app.outputs) == 2


@pytest.mark.asyncio
async def test_tui_paste_paths_keys_and_save_preset(photo_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = VividApp()
    async with app.run_test(size=(150, 44)) as pilot:
        inp = app.query_one("#paths", Input)
        inp.value = str(photo_dir).replace(" ", "\\ ")
        inp.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert len(app.files) == 3
        app.set_focus(None)
        await pilot.press("3")
        await pilot.pause()
        assert app.opts.strength == 100
        await pilot.click("#save-preset")
        await pilot.pause()
        await pilot.press(*"Trip", "enter")
        await pilot.pause()
        from vivid.presets import load_user
        assert load_user()["Trip"].strength == 100
        assert app.query_one("#saved", Select).value == "Trip"


@pytest.mark.asyncio
async def test_tui_run_without_photos_warns():
    app = VividApp()
    async with app.run_test(size=(150, 44)) as pilot:
        await pilot.click("#run")
        await pilot.pause()
        assert app.busy is False


class _NoFilenoStderr:
    """Mimics what a TUI does to sys.stderr: fileno() returns an invalid descriptor."""
    def write(self, s):
        return len(s)

    def flush(self):
        pass

    def fileno(self):
        return -1


def test_batch_survives_tui_stderr(photo_dir, monkeypatch):
    import sys

    from vivid.pipeline import Options, collect_images, run_batch
    monkeypatch.setattr(sys, "stderr", _NoFilenoStderr())
    results = run_batch(collect_images([photo_dir]), Options(), jobs=2)
    assert all(err is None for *_, err in results)


@pytest.mark.asyncio
async def test_setting_row_click_toggles_once(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = VividApp()
    async with app.run_test(size=(150, 44)) as pilot:
        assert app.opts.clarity is True
        await pilot.click("#row-clarity", offset=(2, 1))  # on the description text
        await pilot.pause()
        assert app.opts.clarity is False
        await pilot.click("#clarity")  # on the switch itself: toggles once, not twice
        await pilot.pause()
        assert app.opts.clarity is True
        sw = app.query_one("#clarity", Switch)
        assert sw.styles.border_top[0] in ("", "none"), "no focus box around a clicked switch"


@pytest.mark.asyncio
async def test_look_cards_and_presets_keep_the_look(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = VividApp()
    async with app.run_test(size=(150, 44)) as pilot:
        assert app.opts.look == "everyday_vivid"
        assert "-selected" in app.query_one("#look-everyday_vivid", LookChip).classes
        await pilot.click("#look-warm_editorial")
        await pilot.pause()
        assert app.opts.look == "warm_editorial"
        assert "-selected" in app.query_one("#look-warm_editorial", LookChip).classes
        assert "-selected" in app.query_one("#preset-everyday", PresetCard).classes, "strength card still matches"
        await pilot.click("#preset-bold")
        await pilot.pause()
        assert (app.opts.look, app.opts.strength) == ("warm_editorial", 100)
        app.set_focus(None)
        await pilot.press("W")
        await pilot.pause()
        assert app.opts.look == "everyday_vivid"
        await pilot.press("w", "w")
        await pilot.pause()
        assert app.opts.look == "portrait_film"
        assert "Portrait Film" in str(app.query_one("#look-tagline").render())


@pytest.mark.asyncio
async def test_all_looks_button_builds_gallery(photo_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import vivid.compare as c
    calls = []
    monkeypatch.setattr(c, "build_gallery", lambda files, opts: calls.append((len(files), opts.look)) or tmp_path / "x.html")
    monkeypatch.setattr(c, "open_in_browser", lambda page: None)
    app = VividApp()
    async with app.run_test(size=(150, 44)) as pilot:
        app._add_paths([photo_dir])
        await pilot.click("#look-teal_orange")
        await pilot.click("#gallery")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert calls == [(3, "teal_orange")]
        assert app.busy is False
