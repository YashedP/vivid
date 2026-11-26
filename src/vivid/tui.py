"""Textual app: pick photos -> set options -> compare -> run -> reveal."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (Button, Footer, Header, Input, Label, ProgressBar, RichLog, Select,
                             Static, Switch)

from . import __version__, macos
from .pipeline import OUTPUT_DIRNAME, Options, collect_images, run_batch
from .presets import BUILTIN, all_presets, save_user

TOGGLES = [
    ("auto_exposure", "Auto exposure", "lift dark photos"),
    ("auto_wb", "Auto white balance", "soften color casts"),
    ("clarity", "Clarity", "crisp scenery, smooth skin"),
    ("vignette", "Vignette", "subtle dark edges"),
]
STRENGTH_BUTTONS = [(50, "Indoor 50"), (75, "Everyday 75"), (100, "Bold 100")]


class PresetNameScreen(ModalScreen[str | None]):
    DEFAULT_CSS = """
    PresetNameScreen { align: center middle; }
    #dialog { width: 50; height: auto; padding: 1 2; border: round $accent; background: $surface; }
    #dialog Horizontal { height: auto; margin-top: 1; }
    #dialog Button { margin-right: 1; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Save current options as a preset")
            yield Input(placeholder="e.g. Travel", id="name")
            with Horizontal():
                yield Button("Save", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed, "#ok")
    @on(Input.Submitted, "#name")
    def _ok(self) -> None:
        self.dismiss(self.query_one("#name", Input).value.strip() or None)

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.dismiss(None)


class VividApp(App):
    TITLE = "vivid"
    SUB_TITLE = f"one look for all your photos · v{__version__}"
    CSS = """
    Screen { layout: vertical; }
    #body { height: 1fr; }
    .panel { width: 1fr; height: 1fr; border: round $primary-darken-2; padding: 0 1; margin: 0 1; }
    .panel-title { text-style: bold; color: $accent; margin-bottom: 1; }
    .row { height: auto; margin-bottom: 1; }
    .row Button { margin-right: 1; min-width: 10; }
    #paths { margin-bottom: 1; }
    #photo-summary { text-style: bold; }
    #photo-list { color: $text-muted; height: 1fr; overflow-y: auto; }
    #strength { width: 10; }
    .toggle { height: 3; }
    .toggle Switch { width: 10; }
    .toggle Label { padding-top: 1; }
    .toggle .hint { color: $text-muted; padding-top: 1; padding-left: 1; }
    .sel { background: $accent; color: $background; text-style: bold; }
    #output-note { color: $text-muted; margin-top: 1; }
    #actions { height: auto; padding: 0 1; }
    #actions Button { margin-right: 1; }
    #progress { padding: 0 2; height: 1; display: none; }
    #log { height: 7; border: round $primary-darken-3; margin: 0 1; }
    """
    BINDINGS = [
        Binding("o", "pick_files", "Choose photos"),
        Binding("f", "pick_folder", "Choose folder"),
        Binding("c", "compare", "Compare"),
        Binding("r", "run", "Run"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.files: list[Path] = []
        self.opts = Options()
        self.outputs: list[Path] = []
        self.busy = False

    # ---------------------------------------------------------------- layout
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="body"):
            with Vertical(classes="panel"):
                yield Label("1  Photos", classes="panel-title")
                with Horizontal(classes="row"):
                    yield Button("Choose photos…", variant="primary", id="pick")
                    yield Button("Choose folder…", id="pick-folder")
                    yield Button("Clear", id="clear")
                yield Input(placeholder="…or drag files/folders here, then press Enter", id="paths")
                yield Static("No photos selected yet.", id="photo-summary")
                yield Static("", id="photo-list")
            with Vertical(classes="panel"):
                yield Label("2  Options", classes="panel-title")
                yield Select(self._preset_options(), value="Everyday", allow_blank=False, id="preset",
                             prompt="Preset")
                yield Label("Strength (%)")
                with Horizontal(classes="row"):
                    for value, label in STRENGTH_BUTTONS:
                        yield Button(label, id=f"s{value}")
                    yield Input(str(self.opts.strength), type="integer", id="strength", max_length=3)
                for key, label, hint in TOGGLES:
                    with Horizontal(classes="toggle"):
                        yield Switch(value=getattr(self.opts, key), id=key)
                        yield Label(label)
                        yield Label(f"· {hint}", classes="hint")
                with Horizontal(classes="row"):
                    yield Button("Save as preset…", id="save-preset")
                yield Static(f"Results go to a {OUTPUT_DIRNAME}/ folder next to each photo. "
                             "Originals are never changed.", id="output-note")
        with Horizontal(id="actions"):
            yield Button("Compare before/after", id="compare")
            yield Button("Run", variant="success", id="run")
            yield Button("Reveal in Finder", id="reveal", disabled=True)
        yield ProgressBar(id="progress", show_eta=True)
        yield RichLog(id="log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self._sync_controls()
        self.log_line("Choose photos to start. Tip: [b]Compare[/b] previews a few photos before a big run.")

    # ---------------------------------------------------------------- helpers
    def _preset_options(self) -> list[tuple[str, str]]:
        return [(name, name) for name in all_presets()]

    def log_line(self, text: str) -> None:
        self.query_one("#log", RichLog).write(text)

    def _sync_controls(self) -> None:
        """Push self.opts into the widgets."""
        for key, *_ in TOGGLES:
            sw = self.query_one(f"#{key}", Switch)
            if sw.value != getattr(self.opts, key):
                sw.value = getattr(self.opts, key)
        inp = self.query_one("#strength", Input)
        if inp.value != str(self.opts.strength):
            inp.value = str(self.opts.strength)
        for value, _ in STRENGTH_BUTTONS:
            self.query_one(f"#s{value}", Button).set_class(value == self.opts.strength, "sel")

    def _set_files(self, files: list[Path]) -> None:
        self.files = files
        summary = self.query_one("#photo-summary", Static)
        listing = self.query_one("#photo-list", Static)
        if not files:
            summary.update("No photos selected yet.")
            listing.update("")
            return
        folders = sorted({f.parent.name or str(f.parent) for f in files})
        summary.update(f"{len(files)} photo(s) from {len(folders)} folder(s)")
        names = [f.name for f in files[:200]]
        more = f"\n… and {len(files) - 200} more" if len(files) > 200 else ""
        listing.update("\n".join(names) + more)

    def _add_paths(self, paths: list[Path]) -> None:
        new = collect_images([*self.files, *paths])
        added = len(new) - len(self.files)
        self._set_files(new)
        if paths and added <= 0:
            self.log_line("[yellow]No new photos found there (HEIC, JPG, PNG, TIFF).[/]")
        elif added > 0:
            self.log_line(f"Added {added} photo(s).")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for bid in ("pick", "pick-folder", "clear", "compare", "run", "save-preset"):
            self.query_one(f"#{bid}", Button).disabled = busy

    def _need_files(self) -> bool:
        if not self.files:
            self.log_line("[yellow]Choose some photos first.[/]")
            self.notify("Choose some photos first", severity="warning")
            return False
        return not self.busy

    # ---------------------------------------------------------------- option events
    @on(Select.Changed, "#preset")
    def _preset_changed(self, event: Select.Changed) -> None:
        presets = all_presets()
        if event.value in presets:
            self.opts = replace(presets[event.value])
            self._sync_controls()

    @on(Switch.Changed)
    def _switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id in Options.__dataclass_fields__:
            self.opts = replace(self.opts, **{event.switch.id: event.value})

    @on(Input.Changed, "#strength")
    def _strength_typed(self, event: Input.Changed) -> None:
        try:
            v = int(event.value)
        except ValueError:
            return
        if 0 <= v <= 100 and v != self.opts.strength:
            self.opts = replace(self.opts, strength=v)
            self._sync_controls()

    @on(Button.Pressed, "#s50, #s75, #s100")
    def _strength_button(self, event: Button.Pressed) -> None:
        self.opts = replace(self.opts, strength=int(event.button.id[1:]))
        self._sync_controls()

    @on(Button.Pressed, "#save-preset")
    def _save_preset(self) -> None:
        def done(name: str | None) -> None:
            if not name:
                return
            try:
                save_user(name, self.opts)
            except ValueError as e:
                self.notify(str(e), severity="error")
                return
            sel = self.query_one("#preset", Select)
            sel.set_options(self._preset_options())
            sel.value = name
            self.notify(f"Saved preset '{name}'")
        self.push_screen(PresetNameScreen(), done)

    # ---------------------------------------------------------------- photo events
    @on(Button.Pressed, "#pick")
    def _pick_btn(self) -> None:
        self.action_pick_files()

    @on(Button.Pressed, "#pick-folder")
    def _pick_folder_btn(self) -> None:
        self.action_pick_folder()

    @on(Button.Pressed, "#clear")
    def _clear(self) -> None:
        self._set_files([])
        self.log_line("Cleared selection.")

    @on(Input.Submitted, "#paths")
    def _paths_submitted(self, event: Input.Submitted) -> None:
        import shlex
        try:
            parts = shlex.split(event.value)  # handles drag-and-drop paths with escaped spaces
        except ValueError:
            parts = [event.value]
        self._add_paths([Path(p) for p in parts])
        event.input.value = ""

    def action_pick_files(self) -> None:
        if not self.busy:
            self._run_picker(folder=False)

    def action_pick_folder(self) -> None:
        if not self.busy:
            self._run_picker(folder=True)

    @work(thread=True, exclusive=True, group="picker")
    def _run_picker(self, folder: bool) -> None:
        try:
            paths = macos.pick_folder() if folder else macos.pick_files()
        except RuntimeError as e:
            self.call_from_thread(self.log_line, f"[red]{e}[/]")
            return
        if paths:
            self.call_from_thread(self._add_paths, paths)

    # ---------------------------------------------------------------- compare / run
    @on(Button.Pressed, "#compare")
    def _compare_btn(self) -> None:
        self.action_compare()

    @on(Button.Pressed, "#run")
    def _run_btn(self) -> None:
        self.action_run()

    @on(Button.Pressed, "#reveal")
    def _reveal(self) -> None:
        folders = sorted({p.parent for p in self.outputs})
        for folder in folders[:5]:
            macos.reveal([folder])

    def action_compare(self) -> None:
        if self._need_files():
            self._set_busy(True)
            self.log_line(f"Rendering previews for up to 6 of {len(self.files)} photo(s)…")
            self._compare_worker(list(self.files), replace(self.opts))

    @work(thread=True, exclusive=True, group="job")
    def _compare_worker(self, files: list[Path], opts: Options) -> None:
        from .compare import build_compare, open_in_browser
        try:
            page = build_compare(files, opts)
            open_in_browser(page)
            self.call_from_thread(self.log_line, "Opened the before/after page in your browser.")
        except Exception as e:
            self.call_from_thread(self.log_line, f"[red]Compare failed: {e}[/]")
        finally:
            self.call_from_thread(self._set_busy, False)

    def action_run(self) -> None:
        if self._need_files():
            self._set_busy(True)
            self.query_one("#reveal", Button).disabled = True
            bar = self.query_one("#progress", ProgressBar)
            bar.display = True
            bar.update(total=len(self.files), progress=0)
            o = self.opts
            self.log_line(f"Grading {len(self.files)} photo(s) at {o.strength}%…")
            self._run_worker(list(self.files), replace(o))

    @work(thread=True, exclusive=True, group="job")
    def _run_worker(self, files: list[Path], opts: Options) -> None:
        def progress(done: int, total: int, src: Path, err: str | None) -> None:
            self.call_from_thread(self.query_one("#progress", ProgressBar).update, progress=done)
            if err:
                self.call_from_thread(self.log_line, f"[red]✗ {src.name}: {err}[/]")
        try:
            results = run_batch(files, opts, on_progress=progress)
        except Exception as e:
            self.call_from_thread(self.log_line, f"[red]Run failed: {e}[/]")
            self.call_from_thread(self._set_busy, False)
            return
        self.call_from_thread(self._run_done, results)

    def _run_done(self, results) -> None:
        self.outputs = [dst for _, dst, err in results if dst and not err]
        failed = sum(1 for *_, err in results if err)
        folders = sorted({str(p.parent) for p in self.outputs})
        msg = f"[green]Done:[/] {len(self.outputs)} graded" + (f", [red]{failed} failed[/]" if failed else "")
        self.log_line(msg)
        for f in folders:
            self.log_line(f"  → {f}")
        self.query_one("#reveal", Button).disabled = not self.outputs
        self._set_busy(False)
        self.notify(f"{len(self.outputs)} photo(s) graded", title="vivid")
        self.bell()


def run() -> None:
    VividApp().run()


__all__ = ["VividApp", "BUILTIN"]
