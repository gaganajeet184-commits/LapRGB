"""Offline tests for shortcut parsing, validation, cycling, and low-overhead helpers."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("LAPRGB_DATA_DIR", tempfile.mkdtemp(prefix="laprgb_shortcuts_"))

from rgbapp.constants import EFFECTS, PRESETS
from rgbapp.performance import apply_gaming_priority, trim_working_set
from rgbapp.settings import Settings
from rgbapp.shortcuts import (
    DEFAULT_SHORTCUTS,
    SHORTCUT_ACTIONS,
    normalise_shortcut,
    normalise_shortcuts,
    parse_shortcut,
    shortcut_from_tk_event,
)


def main() -> int:
    assert set(DEFAULT_SHORTCUTS) == {"audio_sync", "screen_sync", "next_solid", "next_effect"}
    assert DEFAULT_SHORTCUTS["audio_sync"] == "Ctrl+Alt+A"
    assert DEFAULT_SHORTCUTS["screen_sync"] == "Ctrl+Alt+S"
    assert DEFAULT_SHORTCUTS["next_solid"] == "Ctrl+Alt+Space"
    assert DEFAULT_SHORTCUTS["next_effect"] == "Ctrl+Alt+Z"
    assert len(SHORTCUT_ACTIONS) == 4

    # Parsing and canonical ordering
    parsed = parse_shortcut("alt + ctrl + space")
    assert parsed is not None
    assert parsed[2] == "Ctrl+Alt+Space"
    assert normalise_shortcut("shift+ctrl+z") == "Ctrl+Shift+Z"
    assert normalise_shortcut("f9") == "F9"

    # Unsafe / invalid combos rejected (bare letters or Shift+letter steal typing)
    assert parse_shortcut("") is None
    assert parse_shortcut("A") is None
    assert parse_shortcut("Shift+A") is None
    assert parse_shortcut("Ctrl+") is None
    assert parse_shortcut("Ctrl+Alt+A+B") is None

    # Settings normalisation keeps explicit empty strings and restores missing defaults
    norm = normalise_shortcuts({"audio_sync": "alt+win+f5", "screen_sync": ""})
    assert norm["audio_sync"] == "Alt+Win+F5"
    assert norm["screen_sync"] == ""
    assert norm["next_solid"] == "Ctrl+Alt+Space"
    assert norm["next_effect"] == "Ctrl+Alt+Z"

    s = Settings(shortcuts={"audio_sync": "ctrl+shift+f8", "next_solid": ""})
    assert s.schema == 9
    assert s.shortcuts_enabled is True
    assert s.low_overhead_mode is True
    assert s.shortcuts["audio_sync"] == "Ctrl+Shift+F8"
    assert s.shortcuts["next_solid"] == ""
    assert s.shortcuts["screen_sync"] == "Ctrl+Alt+S"

    # Tk KeyPress event conversion
    ev = SimpleNamespace(keysym="a", state=0x0004 | 0x0008, keycode=65)
    assert shortcut_from_tk_event(ev) == "Ctrl+Alt+A"
    ev_space = SimpleNamespace(keysym="space", state=0x0004 | 0x0008, keycode=32)
    assert shortcut_from_tk_event(ev_space) == "Ctrl+Alt+Space"
    ev_mod_only = SimpleNamespace(keysym="Control_L", state=0x0004, keycode=17)
    assert shortcut_from_tk_event(ev_mod_only) is None
    ev_bare = SimpleNamespace(keysym="a", state=0, keycode=65)
    assert shortcut_from_tk_event(ev_bare) is None

    # Preset and effect catalogs are non-empty for in-line cycling
    assert len(PRESETS) >= 18
    assert len(EFFECTS) >= 10

    # Performance helpers succeed without crashing and restore normal state cleanly
    if sys.platform == "win32":
        assert apply_gaming_priority(True)
        assert trim_working_set()
        assert apply_gaming_priority(False)

    print("Global shortcuts & low-overhead checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
