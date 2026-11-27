"""Textual app: pick photos -> tune the look -> compare -> grade -> reveal.

Design notes (references: Not Boring Camera's style card + intensity, Halide's tick-mark ruler,
Arcade's preset cards and settings rows, Obvious' count-in-the-button primary action):
- one focal control (Intensity) with a big amber value,
- presets as cards, adjustments as title/description rows with a switch on the right,
- a single action bar whose primary button says exactly what will happen ("Grade 5 photos").
"""
from __future__ import annotations

import shlex
import time
from dataclasses import replace
from pathlib import Path

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import (Button, ContentSwitcher, DataTable, Footer, Input, Label, ProgressBar,
                             RichLog, Select, Static, Switch)

from . import __version__, macos
from .pipeline import OUTPUT_DIRNAME, Options, available_looks, collect_images, look_info, run_batch
from .presets import BUILTIN, all_presets, load_user, save_user

AMBER = "#F5B83D"

VIVID_THEME = Theme(
    name="vivid",
    primary=AMBER,
    secondary="#8AA4FF",
    accent=AMBER,
    warning="#F5B83D",
    error="#FF6B6B",
    success="#5BD08A",
    foreground="#ECECEC",
    background="#0E0E10",
    surface="#151518",
    panel="#1C1C21",
    dark=True,
)

TOGGLES = [
    ("auto_exposure", "Auto exposure", "Lifts photos that came out dark. Never darkens."),
    ("auto_wb", "Auto white balance", "Softens color casts from indoor light."),
    ("clarity", "Clarity", "Crisper texture in scenery. Skin stays smooth."),
    ("vignette", "Vignette", "A barely-there darkening at the edges."),
]

LOOKS = [look_info(name) for name in available_looks()]
LOOK_NAMES = {info["name"]: info["title"] for info in LOOKS}

PRESET_CARDS = [
    ("Indoor", 50, "Gentle"),
    ("Everyday", 75, "Balanced"),
    ("Bold", 100, "Punchy"),
]


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def short_path(p: str | Path, limit: int = 56) -> str:
    s = str(p)
    home = str(Path.home())
    if s.startswith(home):
        s = "~" + s[len(home):]
    if len(s) > limit:
        parts = Path(s).parts
        s = str(Path("…", *parts[-3:])) if len(parts) > 3 else "…" + s[-limit:]
        if parts[0] == "~":
            s = "~/" + s
    return s


# ---------------------------------------------------------------- widgets
class IntensitySlider(Widget, can_focus=True):
    """Halide-style tick ruler. Click/drag with the mouse; ←/→ (±1), shift+←/→ (±10), home/end."""

    DEFAULT_CSS = """
    IntensitySlider { height: 2; width: 1fr; }
    IntensitySlider:focus { background: $boost; }
    """
    BINDINGS = [
        Binding("left", "nudge(-1)", "−1", show=False),
        Binding("right", "nudge(1)", "+1", show=False),
        Binding("shift+left", "nudge(-10)", "−10", show=False),
        Binding("shift+right", "nudge(10)", "+10", show=False),
        Binding("home", "set(0)", show=False),
        Binding("end", "set(100)", show=False),
    ]

    value: reactive[int] = reactive(75)

    class Changed(Message):
        def __init__(self, slider: "IntensitySlider", value: int) -> None:
            super().__init__()
            self.slider = slider
            self.value = value

    def __init__(self, value: int = 75, **kw) -> None:
        super().__init__(**kw)
        self.set_reactive(IntensitySlider.value, value)
        self._dragging = False

    def watch_value(self, value: int) -> None:
        self.post_message(self.Changed(self, value))

    def _set(self, v: int) -> None:
        self.value = max(0, min(100, int(round(v))))

    def action_nudge(self, delta: int) -> None:
        self._set(self.value + delta)

    def action_set(self, v: int) -> None:
        self._set(v)

    def _value_at(self, x: int) -> int:
        width = max(2, self.size.width)
        return round(x / (width - 1) * 100)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self._dragging = True
        self.capture_mouse()
        self.focus()
        self._set(self._value_at(event.x))

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._dragging:
            self._set(self._value_at(event.x))

    def on_mouse_up(self, event: events.MouseUp) -> None:
        self._dragging = False
        self.release_mouse()

    def render(self) -> Text:
        width = max(10, self.size.width)
        knob = round(self.value / 100 * (width - 1))
        ticks = Text()
        labels = Text()
        for i in range(width):
            pct = i / (width - 1) * 100
            major = any(abs(pct - m) < 100 / (width - 1) / 2 + 1e-9 for m in (0, 25, 50, 75, 100))
            if i == knob:
                ticks.append("┃", style=f"bold {AMBER}")
            elif i < knob:
                ticks.append("│" if major else "╷", style=AMBER)
            else:
                ticks.append("│" if major else "╷", style="#4A4A52")
        marks = {0: "0", 25: "25", 50: "50", 75: "75", 100: "100"}
        row = [" "] * width
        for m, s in marks.items():
            i = round(m / 100 * (width - 1))
            start = max(0, min(width - len(s), i - len(s) // 2))
            for j, ch in enumerate(s):
                row[start + j] = ch
        labels.append("".join(row), style="#6B6B75")
        return Text("\n").join([ticks, labels])


class PresetCard(Static, can_focus=True):
    """Selectable card: name + strength + short description (Arcade-style export presets)."""

    DEFAULT_CSS = """
    PresetCard { width: 1fr; height: 4; border: round $panel-lighten-2; padding: 0 1; margin-right: 1;
                 background: $surface; }
    PresetCard:hover { border: round $foreground 40%; }
    PresetCard:focus { border: round $foreground 60%; }
    PresetCard.-selected { border: round $primary; }
    """

    class Picked(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    def __init__(self, name: str, strength: int, desc: str, **kw) -> None:
        self.preset_name, self.strength, self.desc = name, strength, desc
        super().__init__(self._content(), **kw)

    def _content(self) -> Text:
        t = Text()
        t.append(self.preset_name, style="bold")
        t.append(f"  {self.strength}", style=f"bold {AMBER}")
        t.append(f"\n{self.desc}", style="#8A8A94")
        return t

    def on_click(self) -> None:
        self.post_message(self.Picked(self.preset_name))

    def key_enter(self) -> None:
        self.post_message(self.Picked(self.preset_name))

    def key_space(self) -> None:
        self.post_message(self.Picked(self.preset_name))


class LookChip(Static, can_focus=True):
    """One look in the picker grid: a radio dot + title. Compact so a dozen looks fit in four rows."""

    DEFAULT_CSS = """
    LookChip { width: 1fr; height: 1; padding: 0 1 0 0; color: $text-muted; pointer: pointer; }
    LookChip:hover { color: $foreground; }
    LookChip:focus { color: $foreground; background: $boost; }
    LookChip.-selected { color: $primary; text-style: bold; }
    """

    class Picked(Message):
        def __init__(self, look: str) -> None:
            super().__init__()
            self.look = look

    def __init__(self, look: str, title: str, **kw) -> None:
        self.look, self.title = look, title
        super().__init__(**kw)

    def render(self) -> str:
        return ("● " if self.has_class("-selected") else "○ ") + self.title

    def on_click(self) -> None:
        self.post_message(self.Picked(self.look))

    def key_enter(self) -> None:
        self.post_message(self.Picked(self.look))

    def key_space(self) -> None:
        self.post_message(self.Picked(self.look))


class SettingRow(Horizontal):
    """Title + description on the left, a switch on the right. Clicking anywhere on the row toggles it."""

    DEFAULT_CSS = """
    SettingRow { height: 3; margin-bottom: 0; pointer: pointer; }
    SettingRow > Vertical { width: 1fr; height: 3; }
    SettingRow .title { text-style: bold; }
    SettingRow .desc { color: $text-muted; }
    SettingRow:hover .title { color: $primary; }
    /* No focus box: Textual's default grows a bordered highlight around a clicked switch. */
    SettingRow Switch, SettingRow Switch:focus, SettingRow Switch:hover {
        width: auto; border: none; padding: 0 1; background-tint: transparent;
    }
    """

    def on_click(self, event: events.Click) -> None:
        # Clicks on the switch itself are handled (and stopped) by the Switch.
        self.query_one(Switch).toggle()

    def __init__(self, key: str, title: str, desc: str, value: bool) -> None:
        super().__init__(id=f"row-{key}")
        self.key, self.title_text, self.desc_text, self.initial = key, title, desc, value

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title_text, classes="title")
            yield Label(self.desc_text, classes="desc")
        yield Switch(value=self.initial, id=self.key)


class PresetNameScreen(ModalScreen[str | None]):
    DEFAULT_CSS = """
    PresetNameScreen { align: center middle; background: $background 70%; }
    #dialog { width: 56; height: auto; padding: 1 2; border: round $primary; background: $surface; }
    #dialog .title { text-style: bold; margin-bottom: 1; }
    #dialog .desc { color: $text-muted; margin-bottom: 1; }
    #dialog Horizontal { height: auto; margin-top: 1; align-horizontal: right; }
    #dialog Button { margin-left: 1; }
    """
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, summary: str) -> None:
        super().__init__()
        self.summary = summary

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Save as preset", classes="title")
            yield Label(self.summary, classes="desc")
            yield Input(placeholder="Name, e.g. Travel", id="name")
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button("Save", variant="primary", id="ok")

    @on(Button.Pressed, "#ok")
    @on(Input.Submitted, "#name")
    def _ok(self) -> None:
        self.dismiss(self.query_one("#name", Input).value.strip() or None)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- app
class VividApp(App):
    TITLE = "vivid"
    CSS = """
    Screen { layout: vertical; background: $background; }

    #topbar { height: 1; padding: 0 2; background: $surface; }
    #brand { width: auto; }
    #topbar-right { width: 1fr; text-align: right; color: $text-muted; }

    #main { height: 1fr; padding: 1 1 0 1; }
    .panel { height: 1fr; border: round $panel-lighten-1; padding: 0 2; background: $surface; }
    .panel:focus-within { border: round $primary 60%; }
    #photos { width: 1fr; margin-right: 1; }
    #look { width: 64; }
    .eyebrow { color: $text-muted; text-style: bold; margin-top: 1; }
    .panel-head { height: 1; margin-top: 1; }
    .panel-head .eyebrow { margin-top: 0; width: 1fr; }
    #photo-count { width: auto; color: $text-muted; }

    #photo-buttons { height: 3; margin-top: 1; }
    #photo-buttons Button { margin-right: 1; min-width: 12; }
    #photo-view { height: 1fr; margin-top: 1; }
    #empty { height: 1fr; border: dashed $panel-lighten-2; content-align: center middle; text-align: center;
             color: $text-muted; }
    #table { height: 1fr; background: $surface; }
    #paths { margin: 1 0 1 0; border: tall $panel; background: $background; }
    #paths:focus { border: tall $primary 60%; }

    #looks { height: auto; grid-size: 3; grid-gutter: 0 1; margin-top: 0; }
    #look-tagline { color: $text-muted; margin-top: 0; height: 1; }
    #cards { height: 4; margin-top: 1; }
    #intensity-head { height: 1; margin-top: 0; }
    #intensity-head Label { width: 1fr; text-style: bold; }
    #intensity-value { width: auto; color: $primary; text-style: bold; }
    #slider { margin-top: 0; }
    #saved-row { height: 3; margin-top: 1; }
    #saved { width: 1fr; margin-right: 1; }

    #actionbar { height: 5; padding: 1 2 0 2; background: $surface; border-top: solid $panel-lighten-1; }
    #status-wrap { width: 1fr; height: 3; }
    #status { height: 1; }
    #substatus { height: 1; color: $text-muted; }
    #progress { height: 1; display: none; }
    #progress Bar { width: 1fr; }
    #progress Bar > .bar--bar, #progress Bar > .bar--complete { color: $primary; }
    #actionbar Button { margin-left: 1; }
    #reveal { display: none; }
    #run { min-width: 22; }

    #activity { height: 8; display: none; border-top: solid $panel-lighten-1; background: $background;
                padding: 0 2; }
    """
    BINDINGS = [
        Binding("o", "pick_files", "Photos"),
        Binding("f", "pick_folder", "Folder"),
        Binding("w", "toggle_look", "Next look"),
        Binding("W", "prev_look", "Previous look", show=False),
        Binding("g", "gallery", "All looks"),
        Binding("1", "preset('Indoor')", "Indoor", show=False),
        Binding("2", "preset('Everyday')", "Everyday", show=False),
        Binding("3", "preset('Bold')", "Bold", show=False),
        Binding("c", "compare", "Compare"),
        Binding("r", "run", "Grade"),
        Binding("l", "toggle_activity", "Activity"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.files: list[Path] = []
        self.opts = Options()
        self.outputs: list[Path] = []
        self.busy = False
        self._run_started = 0.0
        self.preset_name: str | None = "Everyday"

    # ---------------------------------------------------------------- layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(Text.assemble(("◐ vivid", f"bold {AMBER}"), ("  one look for all your photos", "#8A8A94")),
                         id="brand")
            yield Static(f"v{__version__}", id="topbar-right")
        with Horizontal(id="main"):
            with Vertical(id="photos", classes="panel"):
                with Horizontal(classes="panel-head"):
                    yield Label("PHOTOS", classes="eyebrow")
                    yield Static("", id="photo-count")
                with Horizontal(id="photo-buttons"):
                    yield Button("Choose photos…", variant="primary", id="pick")
                    yield Button("Folder…", id="pick-folder")
                    yield Button("Clear", id="clear", disabled=True)
                with ContentSwitcher(initial="empty", id="photo-view"):
                    yield Static(Text.assemble(
                        ("No photos yet\n\n", "bold #ECECEC"),
                        ("Press ", "#8A8A94"), ("o", f"bold {AMBER}"), (" to choose photos in Finder,\n", "#8A8A94"),
                        ("f", f"bold {AMBER}"), (" for a whole folder, or drag files below.\n\n", "#8A8A94"),
                        ("HEIC · JPG · PNG · TIFF", "#5A5A63")), id="empty")
                    yield DataTable(id="table", cursor_type="row", zebra_stripes=True, show_cursor=False)
                yield Input(placeholder="Drag or paste files / folders here, then press Enter", id="paths")
            with VerticalScroll(id="look", classes="panel"):
                yield Label("LOOK", classes="eyebrow")
                with Grid(id="looks"):
                    for info in LOOKS:
                        yield LookChip(info["name"], info["title"], id=f"look-{info['name']}")
                yield Static("", id="look-tagline")
                with Horizontal(id="cards"):
                    for name, strength, desc in PRESET_CARDS:
                        yield PresetCard(name, strength, desc, id=f"preset-{name.lower()}")
                with Horizontal(id="intensity-head"):
                    yield Label(Text.assemble("Intensity", ("   blend over the original · ←/→", "not bold #5A5A63")))
                    yield Static(str(self.opts.strength), id="intensity-value")
                yield IntensitySlider(self.opts.strength, id="slider")
                yield Label("ADJUSTMENTS", classes="eyebrow")
                for key, title, desc in TOGGLES:
                    yield SettingRow(key, title, desc, getattr(self.opts, key))
                with Horizontal(id="saved-row"):
                    yield Select([], prompt="Saved presets", id="saved", allow_blank=True)
                    yield Button("Save preset…", id="save-preset")
        with Horizontal(id="actionbar"):
            with Vertical(id="status-wrap"):
                yield Static("", id="status")
                yield ProgressBar(id="progress", show_eta=True, show_percentage=True)
                yield Static("", id="substatus")
            yield Button("All looks", id="gallery")
            yield Button("Compare", id="compare")
            yield Button("Reveal in Finder", variant="success", id="reveal")
            yield Button("Grade photos", variant="primary", id="run")
        yield RichLog(id="activity", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(VIVID_THEME)
        self.theme = "vivid"
        table = self.query_one("#table", DataTable)
        table.add_column("Name", key="name")
        table.add_column("Folder", key="folder")
        table.add_column("Size", key="size")
        self._refresh_saved()
        self._sync_controls()
        self._refresh_files()
        self._idle_status()
        self.log_line("Ready.")

    # ---------------------------------------------------------------- state -> widgets
    def log_line(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.query_one("#activity", RichLog).write(f"[#5A5A63]{stamp}[/]  {text}")

    def _matching_preset(self) -> str | None:
        """The preset the user picked last, if the options still equal it; else any equal built-in."""
        presets = all_presets()
        if self.preset_name in presets and self._same(presets[self.preset_name], self.preset_name):
            return self.preset_name
        for name, opts in BUILTIN.items():
            if self._same(opts, name):
                return name
        return None

    def _same(self, preset: Options, name: str | None) -> bool:
        """Built-in presets are strengths that apply to whichever look is selected."""
        if name in BUILTIN:
            preset = replace(preset, look=self.opts.look)
        return preset == self.opts

    def _sync_controls(self) -> None:
        for key, *_ in TOGGLES:
            sw = self.query_one(f"#{key}", Switch)
            if sw.value != getattr(self.opts, key):
                sw.value = getattr(self.opts, key)
        slider = self.query_one("#slider", IntensitySlider)
        if slider.value != self.opts.strength:
            slider.value = self.opts.strength
        self.query_one("#intensity-value", Static).update(str(self.opts.strength))
        match = self._matching_preset()
        for name, *_ in PRESET_CARDS:
            card_on = self._same(BUILTIN[name], name)
            self.query_one(f"#preset-{name.lower()}", PresetCard).set_class(card_on, "-selected")
        for info in LOOKS:
            chip = self.query_one(f"#look-{info['name']}", LookChip)
            if chip.has_class("-selected") != (self.opts.look == info["name"]):
                chip.set_class(self.opts.look == info["name"], "-selected")
                chip.refresh()
        current = next((i for i in LOOKS if i["name"] == self.opts.look), None)
        self.query_one("#look-tagline", Static).update(
            Text.assemble((current["title"], f"bold {AMBER}"), ("  ·  " + current["tagline"], "#8A8A94"))
            if current else self.opts.look)
        saved = self.query_one("#saved", Select)
        user = load_user()
        target = match if match in user else Select.NULL
        if saved.value != target:
            with saved.prevent(Select.Changed):
                saved.value = target

    def _refresh_saved(self) -> None:
        user = load_user()
        sel = self.query_one("#saved", Select)
        with sel.prevent(Select.Changed):
            sel.set_options([(name, name) for name in user])
        sel.disabled = not user
        sel.prompt = "Saved presets" if user else "No saved presets yet"

    def _refresh_files(self) -> None:
        table = self.query_one("#table", DataTable)
        table.clear()
        total = 0
        for f in self.files:
            try:
                size = f.stat().st_size
            except OSError:
                size = 0
            total += size
            table.add_row(f.name, f.parent.name or str(f.parent), human_size(size))
        self.query_one("#photo-view", ContentSwitcher).current = "table" if self.files else "empty"
        n = len(self.files)
        folders = len({f.parent for f in self.files})
        self.query_one("#photo-count", Static).update(
            f"{n} photo{'s' * (n != 1)} · {folders} folder{'s' * (folders != 1)} · {human_size(total)}" if n else "")
        self.query_one("#clear", Button).disabled = not n or self.busy
        run = self.query_one("#run", Button)
        run.label = f"Grade {n} photo{'s' * (n != 1)}" if n else "Grade photos"
        if not self.busy:
            self._idle_status()

    def _idle_status(self) -> None:
        self.query_one("#run", Button).variant = "primary"
        status = self.query_one("#status", Static)
        sub = self.query_one("#substatus", Static)
        if not self.files:
            status.update(Text("Choose some photos to get started", style="bold"))
            sub.update(f"Results go to a {OUTPUT_DIRNAME}/ folder next to each photo · originals are never changed")
        else:
            s = self.opts.strength
            status.update(Text.assemble(("Ready", "bold"), (f"  ·  {LOOK_NAMES.get(self.opts.look, self.opts.look)} at ", "#8A8A94"),
                                        (f"{s}", f"bold {AMBER}")))
            sub.update(f"Saves to {OUTPUT_DIRNAME}/ next to each photo · originals never change")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for bid in ("pick", "pick-folder", "gallery", "compare", "run", "save-preset"):
            self.query_one(f"#{bid}", Button).disabled = busy
        self.query_one("#clear", Button).disabled = busy or not self.files

    def _need_files(self) -> bool:
        if self.busy:
            return False
        if not self.files:
            self.notify("Choose some photos first", severity="warning")
            return False
        return True

    def _add_paths(self, paths: list[Path]) -> None:
        before = len(self.files)
        self.files = collect_images([*self.files, *paths])
        added = len(self.files) - before
        self._refresh_files()
        if paths and added <= 0:
            self.notify("No new photos there (HEIC, JPG, PNG, TIFF)", severity="warning")
        elif added > 0:
            self.log_line(f"Added {added} photo(s).")
            self.notify(f"Added {added} photo{'s' * (added != 1)}")
        self.query_one("#reveal", Button).display = False

    # ---------------------------------------------------------------- option events
    def action_preset(self, name: str) -> None:
        if self.busy:
            return
        presets = all_presets()
        if name in presets:
            self.preset_name = name
            # Built-ins only set strength + adjustments; saved presets also remember their look.
            self.opts = replace(presets[name], look=self.opts.look) if name in BUILTIN else replace(presets[name])
            self._sync_controls()
            self._idle_status()

    def action_toggle_look(self) -> None:
        self._step_look(+1)

    def action_prev_look(self) -> None:
        self._step_look(-1)

    def _step_look(self, step: int) -> None:
        keys = [i["name"] for i in LOOKS]
        nxt = keys[(keys.index(self.opts.look) + step) % len(keys)] if self.opts.look in keys else keys[0]
        self._set_look(nxt)

    def _set_look(self, look: str) -> None:
        if self.busy or look == self.opts.look:
            return
        self.opts = replace(self.opts, look=look)
        self._sync_controls()
        self._idle_status()

    @on(LookChip.Picked)
    def _look_picked(self, event: LookChip.Picked) -> None:
        self._set_look(event.look)

    @on(PresetCard.Picked)
    def _card_picked(self, event: PresetCard.Picked) -> None:
        self.action_preset(event.name)

    @on(Select.Changed, "#saved")
    def _saved_picked(self, event: Select.Changed) -> None:
        if event.value is not Select.NULL:
            self.action_preset(str(event.value))

    @on(IntensitySlider.Changed)
    def _slider_changed(self, event: IntensitySlider.Changed) -> None:
        if event.value != self.opts.strength:
            self.opts = replace(self.opts, strength=event.value)
            self._sync_controls()
            self._idle_status()

    @on(Switch.Changed)
    def _switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id in Options.__dataclass_fields__ and getattr(self.opts, event.switch.id) != event.value:
            self.opts = replace(self.opts, **{event.switch.id: event.value})
            self._sync_controls()

    @on(Button.Pressed, "#save-preset")
    def _save_preset(self) -> None:
        o = self.opts
        on_ = [t for k, t, _ in TOGGLES if getattr(o, k)]
        summary = f"{LOOK_NAMES.get(o.look, o.look)} · intensity {o.strength} · " + (", ".join(on_) if on_ else "no adjustments")

        def done(name: str | None) -> None:
            if not name:
                return
            try:
                save_user(name, self.opts)
            except ValueError as e:
                self.notify(str(e), severity="error")
                return
            self.preset_name = name
            self._refresh_saved()
            self._sync_controls()
            self.notify(f"Saved preset “{name}”")
        self.push_screen(PresetNameScreen(summary), done)

    # ---------------------------------------------------------------- photo events
    @on(Button.Pressed, "#pick")
    def _pick_btn(self) -> None:
        self.action_pick_files()

    @on(Button.Pressed, "#pick-folder")
    def _pick_folder_btn(self) -> None:
        self.action_pick_folder()

    @on(Button.Pressed, "#clear")
    def _clear(self) -> None:
        self.files = []
        self._refresh_files()
        self.query_one("#reveal", Button).display = False
        self.log_line("Cleared selection.")

    @on(Input.Submitted, "#paths")
    def _paths_submitted(self, event: Input.Submitted) -> None:
        try:
            parts = shlex.split(event.value)  # drag-and-drop gives escaped paths
        except ValueError:
            parts = [event.value]
        if parts:
            self._add_paths([Path(p) for p in parts])
        event.input.value = ""

    def action_pick_files(self) -> None:
        if not self.busy:
            self.query_one("#status", Static).update(Text("Waiting for Finder…", style="bold"))
            self._run_picker(folder=False)

    def action_pick_folder(self) -> None:
        if not self.busy:
            self.query_one("#status", Static).update(Text("Waiting for Finder…", style="bold"))
            self._run_picker(folder=True)

    @work(thread=True, exclusive=True, group="picker")
    def _run_picker(self, folder: bool) -> None:
        try:
            paths = macos.pick_folder() if folder else macos.pick_files()
        except RuntimeError as e:
            self.call_from_thread(self.notify, str(e), severity="error")
            paths = []
        self.call_from_thread(self._picked, paths)

    def _picked(self, paths: list[Path]) -> None:
        if paths:
            self._add_paths(paths)
        else:
            self._idle_status()

    def action_toggle_activity(self) -> None:
        log = self.query_one("#activity", RichLog)
        log.display = not log.display

    # ---------------------------------------------------------------- compare / run
    @on(Button.Pressed, "#compare")
    def _compare_btn(self) -> None:
        self.action_compare()

    @on(Button.Pressed, "#run")
    def _run_btn(self) -> None:
        self.action_run()

    @on(Button.Pressed, "#reveal")
    def _reveal(self) -> None:
        for folder in sorted({p.parent for p in self.outputs})[:5]:
            macos.reveal([folder])

    @on(Button.Pressed, "#gallery")
    def _gallery_btn(self) -> None:
        self.action_gallery()

    def action_compare(self) -> None:
        self._start_preview(gallery=False)

    def action_gallery(self) -> None:
        self._start_preview(gallery=True)

    def _start_preview(self, gallery: bool) -> None:
        if self.busy or not self._need_files():
            return
        self._set_busy(True)
        n = min(3 if gallery else 6, len(self.files))
        what = f"all {len(LOOKS)} looks on {n} photo{'s' * (n != 1)}" if gallery else \
            f"previews for {n} photo{'s' * (n != 1)}"
        self.query_one("#status", Static).update(Text(f"Rendering {what}…", style="bold"))
        self.query_one("#substatus", Static).update("Opens in your browser · drag across a photo · ←/→ switches")
        self._compare_worker(list(self.files), replace(self.opts), gallery)

    @work(thread=True, exclusive=True, group="job")
    def _compare_worker(self, files: list[Path], opts: Options, gallery: bool = False) -> None:
        from .compare import build_compare, build_gallery, open_in_browser
        try:
            page = build_gallery(files, opts) if gallery else build_compare(files, opts)
            open_in_browser(page)
            self.call_from_thread(self.notify, "Before/after page opened in your browser")
            self.call_from_thread(self.log_line, f"Compare page: {page}")
        except Exception as e:
            self.call_from_thread(self.log_line, f"[red]Compare failed: {type(e).__name__}: {e}[/]")
            self.call_from_thread(self.notify, f"Compare failed: {e}", severity="error")
        finally:
            self.call_from_thread(self._set_busy, False)
            self.call_from_thread(self._idle_status)

    def action_run(self) -> None:
        if not self._need_files():
            return
        self._set_busy(True)
        self.query_one("#reveal", Button).display = False
        bar = self.query_one("#progress", ProgressBar)
        bar.update(total=len(self.files), progress=0)
        bar.display = True
        self.query_one("#substatus", Static).display = False
        self._run_started = time.monotonic()
        n = len(self.files)
        self.query_one("#status", Static).update(Text(f"Grading 0 of {n}…", style="bold"))
        self.log_line(f"Grading {n} photo(s) · {LOOK_NAMES.get(self.opts.look, self.opts.look)}"
                      f" at intensity {self.opts.strength}.")
        self._run_worker(list(self.files), replace(self.opts))

    @work(thread=True, exclusive=True, group="job")
    def _run_worker(self, files: list[Path], opts: Options) -> None:
        def progress(done: int, total: int, src: Path, err: str | None) -> None:
            self.call_from_thread(self._progress, done, total, src, err)
        try:
            results = run_batch(files, opts, on_progress=progress)
        except Exception as e:
            self.call_from_thread(self.log_line, f"[red]Grading failed: {type(e).__name__}: {e}[/]")
            self.call_from_thread(self.notify, f"Grading failed: {e}", severity="error")
            self.call_from_thread(self._run_finished, [])
            return
        self.call_from_thread(self._run_finished, results)

    def _progress(self, done: int, total: int, src: Path, err: str | None) -> None:
        self.query_one("#progress", ProgressBar).update(progress=done)
        self.query_one("#status", Static).update(
            Text.assemble((f"Grading {done} of {total}", "bold"), (f"  ·  {src.name}", "#8A8A94")))
        if err:
            self.log_line(f"[red]✗ {src.name}: {err}[/]")

    def _run_finished(self, results) -> None:
        self.outputs = [dst for _, dst, err in results if dst and not err]
        failed = [src for src, _, err in results if err]
        elapsed = time.monotonic() - self._run_started
        self.query_one("#progress", ProgressBar).display = False
        sub = self.query_one("#substatus", Static)
        sub.display = True
        status = self.query_one("#status", Static)
        n = len(self.outputs)
        if n:
            status.update(Text.assemble(("✓ ", "bold #5BD08A"),
                                        (f"{n} photo{'s' * (n != 1)} graded", "bold"),
                                        (f" in {elapsed:.0f}s", "#8A8A94"),
                                        (f"  ·  {len(failed)} failed (press l)" if failed else "", "#FF6B6B")))
            folders = sorted({str(p.parent) for p in self.outputs})
            sub.update(short_path(folders[0]) if len(folders) == 1 else f"{len(folders)} {OUTPUT_DIRNAME}/ folders")
            self.query_one("#reveal", Button).display = True
            self.query_one("#run", Button).variant = "default"  # Reveal is the next step now
            for f in folders:
                self.log_line(f"[#5BD08A]→[/] {f}")
            self.notify(f"{n} photo{'s' * (n != 1)} graded", title="vivid")
            self.bell()
        else:
            status.update(Text("Nothing was graded", style="bold #FF6B6B"))
            sub.update("Press l to see what went wrong")
        self._set_busy(False)


def run() -> None:
    VividApp().run()


__all__ = ["VividApp", "BUILTIN"]
