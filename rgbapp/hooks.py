"""Windows idle detection and a low-level keyboard hook for typing effects."""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from .log import get_logger

log = get_logger("hooks")

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x00000010


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class IdleMonitor:
    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
        self._user32.GetLastInputInfo.restype = wintypes.BOOL
        self._kernel32.GetTickCount.restype = wintypes.DWORD
        self._last = _LASTINPUTINFO()
        self._last.cbSize = ctypes.sizeof(_LASTINPUTINFO)

    def idle_seconds(self) -> float:
        try:
            if not self._user32.GetLastInputInfo(ctypes.byref(self._last)):
                return 0.0
            tick = int(self._kernel32.GetTickCount())
            elapsed_ms = (tick - int(self._last.dwTime)) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
        except Exception:
            return 0.0


class KeyboardHook:
    """Global WH_KEYBOARD_LL hook used for the typing-pulse effect."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._hook = None
        self._callback = None
        self._last_key = 0.0
        self._key_count = 0
        self._recent_keys: list[float] = []
        self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> bool:
        if self._running:
            return self._available
        self._running = True
        self._thread = threading.Thread(target=self._run, name="KeyboardHook", daemon=True)
        self._thread.start()
        # Give the hook a moment to install.
        for _ in range(20):
            if self._available or not self._running:
                break
            time.sleep(0.01)
        return self._available

    def stop(self) -> None:
        self._running = False
        if self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        self._available = False

    def typing_age(self) -> float:
        with self._lock:
            if not self._last_key:
                return 99.0
            return time.perf_counter() - self._last_key

    def typing_active(self, window: float = 2.0, min_keys: int = 2) -> bool:
        """Return True when the recent key count looks like real typing.

        A single accidental key press should not trigger the global typing
        overlay.  Two or more key-downs inside the last two seconds, with the
        last one less than 0.7 s ago, count as typing.  The overlay itself still
        fades out immediately after the last key.
        """
        now = time.perf_counter()
        with self._lock:
            if not self._last_key or now - self._last_key > 0.70:
                return False
            cutoff = now - max(0.2, float(window))
            recent = sum(1 for stamp in self._recent_keys if stamp >= cutoff)
            return recent >= max(1, int(min_keys))

    @property
    def key_count(self) -> int:
        with self._lock:
            return self._key_count

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        proc_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t
        )
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            proc_type,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.CallNextHookEx.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        ]
        user32.UnhookWindowsHookEx.restype = ctypes.c_int
        user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        user32.GetMessageW.restype = ctypes.c_int

        def low_level_handler(n_code, w_param, l_param):
            if n_code == 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                try:
                    info = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                    if not (info.flags & LLKHF_INJECTED):
                        now = time.perf_counter()
                        with self._lock:
                            self._last_key = now
                            self._key_count += 1
                            self._recent_keys.append(now)
                            cutoff = now - 2.0
                            while self._recent_keys and self._recent_keys[0] < cutoff:
                                self._recent_keys.pop(0)
                except Exception:
                    pass
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        self._callback = proc_type(low_level_handler)
        try:
            # For WH_KEYBOARD_LL with a callback in this process, hMod must be
            # NULL. Passing the EXE module handle causes error 126 on some
            # Windows builds.
            self._hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._callback, None, 0
            )
            if not self._hook:
                error = kernel32.GetLastError()
                log.warning("SetWindowsHookEx failed (error=%s); typing pulse disabled", error)
                self._available = False
                self._running = False
                return
            self._available = True
            log.info("Keyboard hook installed")
            msg = wintypes.MSG()
            while self._running:
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            log.exception("Keyboard hook failed")
            self._available = False
        finally:
            if self._hook:
                try:
                    user32.UnhookWindowsHookEx(self._hook)
                except Exception:
                    pass
            self._hook = None
            self._available = False
            log.info("Keyboard hook removed")


class Hooks:
    def __init__(self) -> None:
        self.idle = IdleMonitor()
        self.keyboard = KeyboardHook()

    def idle_seconds(self) -> float:
        return self.idle.idle_seconds()

    def typing_age(self) -> float:
        return self.keyboard.typing_age()

    def typing_active(self) -> bool:
        return self.keyboard.typing_active()

    def start(self, typing_hook: bool = True) -> None:
        if typing_hook:
            self.keyboard.start()

    def stop(self) -> None:
        self.keyboard.stop()
