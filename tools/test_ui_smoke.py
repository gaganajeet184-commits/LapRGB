"""Offline UI construction smoke test for either LapRGB edition.

Run with the desired edition selected:

    python tools\\test_ui_smoke.py
    set LAPRGB_EDITION=3zone && python tools\\test_ui_smoke.py

The test builds the real Tk window with a temporary data folder, visits every
page, checks edition-specific controls, and exits without starting the tray,
hardware polling, audio capture, or screen capture.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_DATA = tempfile.TemporaryDirectory(prefix="laprgb-ui-smoke-")
os.environ["LAPRGB_DATA_DIR"] = _DATA.name

import tkinter as tk  # noqa: E402

from rgbapp.audio import AudioEngine  # noqa: E402
from rgbapp.constants import APP_NAME, ZONE_EDITION  # noqa: E402
from rgbapp.effects import EffectEngine  # noqa: E402
from rgbapp.hooks import Hooks  # noqa: E402
from rgbapp.keyboard import KeyboardController  # noqa: E402
from rgbapp.screen import ScreenEngine  # noqa: E402
from rgbapp.settings import SettingsStore  # noqa: E402
from rgbapp.ui import RGBApp  # noqa: E402


def main() -> int:
    root = tk.Tk()
    root.withdraw()
    store = SettingsStore()
    keyboard = KeyboardController(store.settings)
    audio = AudioEngine()
    screen = ScreenEngine()
    hooks = Hooks()
    effects = EffectEngine(keyboard, store.settings, audio, screen, hooks)

    app = RGBApp(
        root,
        store,
        keyboard,
        effects,
        audio,
        screen,
        hooks,
        elevated=False,
        minimized=True,
        no_elevate=True,
    )
    root.update_idletasks()

    expected = {"solid", "effects", "audio", "screen", "settings", "about"}
    missing = expected - set(app.pages)
    if missing:
        raise AssertionError(f"missing pages: {sorted(missing)}")

    for name in list(app.pages):
        app.show_page(name, save=False)
        root.update_idletasks()

    if ZONE_EDITION:
        if len(app._zone_canvases) != 3:
            raise AssertionError("3-zone UI did not create three zone canvases")
        if "zones" not in app.pages:
            raise AssertionError("3-zone UI is missing the zones page")
    else:
        if "zones" in app.pages:
            raise AssertionError("single-zone UI unexpectedly exposes the zones page")
        if app._zone_canvases:
            raise AssertionError("single-zone UI unexpectedly created zone canvases")

    app._closing = True
    try:
        app._hide_support_toast()
    except Exception:
        pass
    root.destroy()
    print(f"{APP_NAME}: UI smoke test passed ({len(app.pages)} pages)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        _DATA.cleanup()
