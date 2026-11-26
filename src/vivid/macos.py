"""Small macOS helpers: native Finder pickers and Reveal in Finder (via osascript / open)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_PICK_FILES = """
tell application "System Events"
  activate
  set picked to choose file with prompt "Choose photos for vivid" of type {"public.image"} with multiple selections allowed
end tell
set out to ""
repeat with f in picked
  set out to out & POSIX path of f & linefeed
end repeat
return out
"""

_PICK_FOLDER = """
tell application "System Events"
  activate
  set picked to choose folder with prompt "Choose a folder of photos for vivid"
end tell
return POSIX path of picked
"""


def _osascript(script: str) -> list[str]:
    if sys.platform != "darwin":
        raise RuntimeError("The Finder picker needs macOS. Paste file or folder paths instead.")
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        if "-128" in r.stderr:  # user pressed Cancel
            return []
        raise RuntimeError(r.stderr.strip() or "osascript failed")
    return [line for line in r.stdout.splitlines() if line.strip()]


def pick_files() -> list[Path]:
    return [Path(p) for p in _osascript(_PICK_FILES)]


def pick_folder() -> list[Path]:
    return [Path(p) for p in _osascript(_PICK_FOLDER)]


def reveal(paths: list[Path]) -> None:
    """Select the given files (or open the folder) in Finder."""
    paths = [p for p in paths if p.exists()]
    if not paths:
        return
    if len(paths) == 1 and paths[0].is_dir():
        subprocess.run(["open", str(paths[0])], check=False)
    else:
        subprocess.run(["open", "-R", *map(str, paths[:1])], check=False)
