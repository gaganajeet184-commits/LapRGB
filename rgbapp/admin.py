"""Administrator detection and one-prompt self-elevation on Windows."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

from .log import get_logger

log = get_logger("admin")

_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SW_SHOWNORMAL = 1


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _pythonw_path() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def _elevation_command() -> tuple[str, str, str]:
    """Return (executable, parameters, working directory) for the elevated copy."""
    args = [a for a in sys.argv[1:] if a not in {"--elevated", "--no-elevate"}]
    args.append("--elevated")

    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = subprocess.list2cmdline(args)
        cwd = str(Path(exe).resolve().parent)
        return exe, params, cwd

    exe = _pythonw_path()
    script = str(Path(sys.argv[0]).resolve())
    params = subprocess.list2cmdline([script, *args])
    cwd = str(Path(script).parent)
    return exe, params, cwd


def relaunch_as_admin() -> bool:
    """Launch an elevated copy of the app. Returns True if the new process started."""
    exe, params, cwd = _elevation_command()
    log.info("Requesting elevation: %s %s", exe, params)

    try:
        shell32 = ctypes.windll.shell32
        shell32.ShellExecuteW.restype = ctypes.c_void_p
        shell32.ShellExecuteW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_int,
        ]
        result = shell32.ShellExecuteW(
            None, "runas", exe, params, cwd, _SW_SHOWNORMAL
        )
        # ShellExecuteW returns a value > 32 on success.
        if result and int(result) > 32:
            log.info("Elevated process started (result=%s)", result)
            return True
        log.warning("Elevation was cancelled or failed (result=%s)", result)
        return False
    except Exception as exc:
        log.exception("Failed to request elevation: %s", exc)
        return False


def ensure_admin(no_elevate: bool = False) -> bool:
    """Return True when running elevated.

    If not elevated and allowed, launch an elevated copy and return False so the
    caller can exit the unelevated instance.
    """
    if is_admin():
        log.info("Running with administrator privileges")
        return True

    if no_elevate:
        log.warning("Not elevated (--no-elevate). Direct DLL control will be attempted.")
        return False

    log.info("Not elevated; relaunching with UAC prompt")
    relaunch_as_admin()
    return False
