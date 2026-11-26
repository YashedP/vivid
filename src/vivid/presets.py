"""Named option sets. Built-ins are fixed; user presets live in ~/.config/vivid/presets.json."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .pipeline import Options

BUILTIN: dict[str, Options] = {
    "Everyday": Options(strength=75),
    "Indoor": Options(strength=50),
    "Bold": Options(strength=100),
}


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "vivid" / "presets.json"


def load_user() -> dict[str, Options]:
    p = config_path()
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text())
        return {k: Options.from_dict(v) for k, v in raw.items()}
    except (json.JSONDecodeError, TypeError):
        return {}


def all_presets() -> dict[str, Options]:
    return {**BUILTIN, **load_user()}


def save_user(name: str, opts: Options) -> None:
    name = name.strip()
    if not name:
        raise ValueError("preset name is empty")
    if name in BUILTIN:
        raise ValueError(f"'{name}' is a built-in preset; pick another name")
    user = load_user()
    user[name] = opts
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: v.to_dict() for k, v in user.items()}, indent=2))


def delete_user(name: str) -> None:
    user = load_user()
    if user.pop(name, None) is not None:
        config_path().write_text(json.dumps({k: v.to_dict() for k, v in user.items()}, indent=2))
