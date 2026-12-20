"""LapRGB – application entry point.

Run with pythonw to avoid a console window:

    pythonw main.py

The app requests administrator permission once at launch (UAC). The direct
InsydeDCHU.dll path also works unelevated, so ``--no-elevate`` is available for
testing.
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import messagebox

# Make sure the package is importable when main.py is launched directly.
PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import rgbapp.constants as constants
from rgbapp.admin import is_admin, relaunch_as_admin
from rgbapp.audio import AudioEngine
from rgbapp.constants import (
    ACCENT,
    APP_NAME,
    APP_VERSION,
    BG,
    DIM,
    LOG_FILE,
    MUTED,
    SINGLE_INSTANCE_NAME,
    TEXT,
)
from rgbapp.hooks import Hooks
from rgbapp.keyboard import KeyboardController
from rgbapp.log import get_logger, install_excepthooks, setup_logging
from rgbapp.performance import apply_gaming_priority, trim_working_set
from rgbapp.screen import ScreenEngine
from rgbapp.settings import SettingsStore

log = get_logger("main")

_MUTEX_HANDLE = None


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def acquire_single_instance() -> bool:
    """Return True if this is the only running copy."""
    global _MUTEX_HANDLE
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_NAME)
        if not handle:
            return True
        _MUTEX_HANDLE = handle
        # ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == 183:
            return False
        return True
    except Exception:
        return True


def release_single_instance() -> None:
    global _MUTEX_HANDLE
    if _MUTEX_HANDLE:
        try:
            ctypes.windll.kernel32.CloseHandle(_MUTEX_HANDLE)
        except Exception:
            pass
        _MUTEX_HANDLE = None


def _simple_message(title: str, text: str, warning: bool = False) -> None:
    root = tk.Tk()
    root.withdraw()
    try:
        if warning:
            messagebox.showwarning(title, text, parent=root)
        else:
            messagebox.showinfo(title, text, parent=root)
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def _make_splash(root: tk.Tk) -> tk.Toplevel:
    splash = tk.Toplevel(root)
    splash.overrideredirect(True)
    splash.configure(bg=BG)
    width, height = 440, 164
    screen_w = splash.winfo_screenwidth()
    screen_h = splash.winfo_screenheight()
    x = max(0, (screen_w - width) // 2)
    y = max(0, (screen_h - height) // 2)
    splash.geometry(f"{width}x{height}+{x}+{y}")
    splash.attributes("-topmost", True)

    frame = tk.Frame(splash, bg=BG, highlightbackground=ACCENT, highlightthickness=1)
    frame.pack(fill="both", expand=True)
    tk.Label(
        frame, text=APP_NAME, bg=BG, fg=TEXT, font=("Segoe UI Semibold", 19)
    ).pack(pady=(30, 4))
    tk.Label(
        frame,
        text="Detecting the keyboard and starting the engine…",
        bg=BG,
        fg=MUTED,
        font=("Segoe UI", 9),
    ).pack()
    tk.Label(
        frame,
        text="First launch can take a few seconds.",
        bg=BG,
        fg=DIM,
        font=("Segoe UI", 8),
    ).pack(pady=(4, 0))
    splash.update_idletasks()
    splash.update()
    return splash


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, add_help=True)
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    parser.add_argument("--no-elevate", action="store_true", help="do not request UAC")
    parser.add_argument("--elevated", action="store_true", help="internal: already elevated")
    parser.add_argument("--minimized", action="store_true", help="start in the tray")
    parser.add_argument(
        "--engine",
        choices=["auto", "direct", "wmi", "cli"],
        default=None,
        help="override the keyboard engine for this run",
    )
    parser.add_argument(
        "--layout",
        choices=["auto", "single", "triple"],
        default=None,
        help="override the lighting layout for this run",
    )
    args, unknown = parser.parse_known_args(argv)
    if unknown:
        log.warning("Ignoring unknown arguments: %s", unknown)
    return args


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    setup_logging(debug=args.debug)
    install_excepthooks()
    log.info("Starting %s %s", APP_NAME, APP_VERSION)
    log.info("Arguments: %s", vars(args))
    log.info("Main/UI thread id=%s", threading.get_ident())

    enable_dpi_awareness()

    admin = is_admin()
    if not admin and not args.no_elevate and not args.elevated:
        log.info("Not elevated; requesting UAC once")
        if relaunch_as_admin():
            return 0
        _simple_message(
            "Administrator permission",
            "Windows administrator permission is required for the full keyboard "
            "engine.\n\nUAC was cancelled. Launch the app again, or run it with "
            "--no-elevate to use the limited direct-DLL path.",
            warning=True,
        )
        return 1
    if args.elevated and not admin:
        log.warning("--elevated was passed but the process is not elevated; continuing limited")

    if not acquire_single_instance():
        log.info("Another instance is already running")
        _simple_message(
            APP_NAME,
            f"{APP_NAME} is already running.\n\n"
            "Look for the keyboard icon in the system tray.",
        )
        release_single_instance()
        return 0

    try:
        # A hidden root hosts the splash while the keyboard is detected. The
        # same root becomes the main window, so there is only one Tk instance.
        root = tk.Tk()
        root.withdraw()
        # A login launch must go straight to the tray, not flash a splash or
        # window.  Manual launches still get the normal splash.
        splash = None if args.minimized else _make_splash(root)
        try:
            store = SettingsStore()
            apply_gaming_priority(bool(getattr(store.settings, "low_overhead_mode", True)))
            keyboard = KeyboardController(
                store.settings,
                force_mode=args.engine,
                layout_override=args.layout,
            )
            active_zones = keyboard.resolve_zone_count(args.layout)
            constants.ZONE_EDITION = active_zones == 3
            keyboard.set_active_zones(active_zones)
            log.info(
                "Lighting layout: %s (detected %s, requested %s)",
                keyboard.layout_label,
                keyboard.info.type_label,
                keyboard.requested_layout,
            )
            # A saved single-zone layout should not restore 3-zone-only modes
            # that the single-zone UI cannot show.
            if not constants.ZONE_EDITION:
                changed = False
                if store.settings.last_mode == "zones":
                    store.settings.last_mode = "solid"
                    changed = True
                if store.settings.audio_style == "zones":
                    store.settings.audio_style = "adaptive"
                    changed = True
                if store.settings.screen_mode == "zones":
                    store.settings.screen_mode = "dominant"
                    changed = True
                if store.settings.last_effect in constants.ZONE_EFFECT_BY_ID:
                    store.settings.last_effect = "breathe"
                    changed = True
                if changed:
                    store.save()

            # Import these only after the runtime layout is known: both modules
            # read constants.ZONE_EDITION while building their catalogues.
            from rgbapp.effects import EffectEngine
            from rgbapp.ui import RGBApp

            audio = AudioEngine()
            screen = ScreenEngine()
            hooks = Hooks()
            effects = EffectEngine(keyboard, store.settings, audio, screen, hooks)
        finally:
            if splash is not None:
                try:
                    splash.destroy()
                except Exception:
                    pass

        app = RGBApp(
            root,
            store,
            keyboard,
            effects,
            audio,
            screen,
            hooks,
            elevated=admin,
            minimized=args.minimized,
            no_elevate=args.no_elevate,
        )
        if not (args.minimized or store.settings.start_minimized):
            root.deiconify()
        log.info("Startup finished in %.2f s", time.perf_counter() - started)
        root.mainloop()
        return 0
    except Exception:
        log.exception("Fatal startup error")
        message = (
            "The app could not start. See the log for details:\n\n"
            f"{LOG_FILE}"
        )
        try:
            if "root" in locals():
                messagebox.showerror(APP_NAME, message, parent=root)
            else:
                _simple_message(APP_NAME, message, warning=True)
        except Exception:
            pass
        return 1
    finally:
        release_single_instance()


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    raise SystemExit(main())
