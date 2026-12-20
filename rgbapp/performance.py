"""Lightweight Windows CPU priority and memory-trimming helpers.

The lighting app should never steal CPU time or physical RAM from games or
foreground work.  Running at below-normal priority lets Windows schedule active
games first, while trimming the working set after startup and when hiding to
the system tray returns cold import/UI pages to the OS.
"""

from __future__ import annotations

import ctypes
import sys

from .log import get_logger

log = get_logger("perf")

_NORMAL_PRIORITY_CLASS = 0x00000020
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def apply_gaming_priority(enabled: bool = True) -> bool:
    """Set the current process priority to below-normal when enabled."""
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass.restype = ctypes.c_int
        handle = kernel32.GetCurrentProcess()
        priority = _BELOW_NORMAL_PRIORITY_CLASS if enabled else _NORMAL_PRIORITY_CLASS
        ok = bool(kernel32.SetPriorityClass(handle, priority))
        if ok:
            log.info(
                "Process priority set to %s",
                "BELOW_NORMAL (gaming-safe)" if enabled else "NORMAL",
            )
        return ok
    except Exception:
        log.debug("Could not adjust process priority", exc_info=True)
        return False


def trim_working_set() -> bool:
    """Ask Windows to trim unused pages from the process working set."""
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        handle = kernel32.GetCurrentProcess()
        # Passing -1 / -1 instructs Windows to empty unused pages cleanly
        # without imposing a hard cap that could cause thrashing.
        kernel32.SetProcessWorkingSetSizeEx.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.c_uint32,
        ]
        kernel32.SetProcessWorkingSetSizeEx.restype = ctypes.c_int
        if kernel32.SetProcessWorkingSetSizeEx(
            handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1), 0
        ):
            return True
    except Exception:
        pass
    try:
        psapi = ctypes.windll.psapi
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet.restype = ctypes.c_int
        handle = kernel32.GetCurrentProcess()
        return bool(psapi.EmptyWorkingSet(handle))
    except Exception:
        log.debug("Could not trim working set", exc_info=True)
        return False
