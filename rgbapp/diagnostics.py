"""Local diagnostics report used by the Settings page."""

from __future__ import annotations

import importlib.metadata
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

from .admin import is_admin
from .constants import (
    APP_NAME,
    APP_VERSION,
    BASE_DIR,
    DIAGNOSTICS_FILE,
    ENGINE_NAME,
    ENGINE_VERSION,
    LOG_FILE,
)
from .log import get_logger

log = get_logger("diagnostics")


def _version(package: str) -> str:
    try:
        return importlib.metadata.version(package)
    except Exception:
        return "not installed"


def _tail(path: Path, lines: int = 120) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            content = handle.readlines()
        return "".join(content[-lines:])
    except Exception as exc:
        return f"(could not read {path}: {exc})"


def run_diagnostics(keyboard, audio, screen, settings) -> Path:
    """Collect a plain-text report and return the path written."""
    lines: list[str] = []
    add = lines.append

    add("=" * 78)
    add(f"{APP_NAME} {APP_VERSION} — diagnostics")
    add(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    add("=" * 78)
    add("")
    add("SYSTEM")
    add(f"  Python:        {sys.version.split()[0]} ({sys.executable})")
    add(f"  Platform:      {platform.platform()}")
    add(f"  Frozen EXE:    {bool(getattr(sys, 'frozen', False))}")
    add(f"  Elevated:      {is_admin()}")
    add(f"  Base dir:      {BASE_DIR}")
    add(f"  Working dir:   {Path.cwd()}")
    add("")

    add("KEYBOARD")
    try:
        status = keyboard.status()
        for key in (
            "mode",
            "available",
            "direct",
            "cli",
            "model_id",
            "model_name",
            "keyboard_type",
            "type_label",
            "channel",
            "laptop",
            "last_error",
            "engine",
            "dll_path",
            "cli_path",
        ):
            add(f"  {key:15s} {status.get(key)}")
    except Exception as exc:
        add(f"  ERROR: {exc}")
    add("")

    add("AUDIO DEVICES")
    try:
        devices = audio.list_devices()
        for device in devices:
            add(f"  [{device.kind:8s}] {device.name}")
            add(f"             id={device.id}")
            if device.detail:
                add(f"             {device.detail}")
    except Exception as exc:
        add(f"  ERROR: {exc}")
    add("")

    add("AUDIO STATE")
    try:
        state = audio.snapshot()
        for key, value in state.__dict__.items():
            add(f"  {key:18s} {value}")
    except Exception as exc:
        add(f"  ERROR: {exc}")
    add("")

    add("MONITORS")
    try:
        for monitor in screen.list_monitors():
            add(f"  {monitor.index}: {monitor.label} ({monitor.width}x{monitor.height})")
    except Exception as exc:
        add(f"  ERROR: {exc}")
    add("")

    add("SCREEN STATE")
    try:
        state = screen.snapshot()
        add(f"  status:   {state.status}")
        add(f"  color:    {state.color}")
        add(f"  zones:    {state.zones}")
        add(f"  fps:      {state.fps:.1f}")
        add(f"  luma:     {state.luma:.1f}")
    except Exception as exc:
        add(f"  ERROR: {exc}")
    add("")

    add("SETTINGS")
    try:
        add(json.dumps(settings.to_dict(), indent=2, ensure_ascii=False))
    except Exception as exc:
        add(f"  ERROR: {exc}")
    add("")

    add("PACKAGES")
    for package in (
        "numpy",
        "soundcard",
        "PyAudioWPatch",
        "sounddevice",
        "mss",
        "Pillow",
        "pystray",
        "comtypes",
        "cffi",
        "pyinstaller",
    ):
        add(f"  {package:15s} {_version(package)}")
    add("")

    add("ENGINE")
    add(f"  {ENGINE_NAME} {ENGINE_VERSION}")
    add("")

    add("LOG TAIL")
    add(_tail(LOG_FILE))
    add("")

    DIAGNOSTICS_FILE.parent.mkdir(parents=True, exist_ok=True)
    DIAGNOSTICS_FILE.write_text("\n".join(lines), encoding="utf-8")
    log.info("Diagnostics written to %s", DIAGNOSTICS_FILE)
    return DIAGNOSTICS_FILE
