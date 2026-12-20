"""Global Windows keyboard shortcuts using RegisterHotKey.

Why ``RegisterHotKey`` instead of another keystroke hook?
Windows handles ``RegisterHotKey`` inside the kernel window manager and wakes
our dedicated message thread *only* when a configured hotkey combo is pressed.
Idle CPU overhead is 0% and typing/gaming keystrokes are never intercepted.

Note on laptop ``Fn`` keys:
On most Windows laptops (including Acer/CLEVO models), the hardware ``Fn`` key
is handled inside the keyboard's Embedded Controller firmware and never emits a
Windows keycode.  The default shortcuts therefore use ``Ctrl+Alt`` with the same
target keys (``A``, ``S``, ``Space``, ``Z``), and every shortcut can be
rebound to any valid Windows key combination.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes
from typing import Any, Callable

from .log import get_logger

log = get_logger("shortcuts")

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_USER = 0x0400
WM_RELOAD_HOTKEYS = WM_USER + 11

SHORTCUT_ACTIONS: list[tuple[str, str, str]] = [
    ("audio_sync", "Audio Sync (toggle)", "Ctrl+Alt+A"),
    ("screen_sync", "Screen Sync (toggle)", "Ctrl+Alt+S"),
    ("next_solid", "Next Solid Colour (in line)", "Ctrl+Alt+Space"),
    ("next_effect", "Next Pattern / Effect (in line)", "Ctrl+Alt+Z"),
]

DEFAULT_SHORTCUTS: dict[str, str] = {
    action_id: default for action_id, _label, default in SHORTCUT_ACTIONS
}

_MODIFIER_ALIASES: dict[str, tuple[str, int]] = {
    "ctrl": ("Ctrl", MOD_CONTROL),
    "control": ("Ctrl", MOD_CONTROL),
    "alt": ("Alt", MOD_ALT),
    "shift": ("Shift", MOD_SHIFT),
    "win": ("Win", MOD_WIN),
    "windows": ("Win", MOD_WIN),
    "super": ("Win", MOD_WIN),
}

_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Win")

_SPECIAL_VKS: dict[str, tuple[str, int]] = {
    "space": ("Space", 0x20),
    "tab": ("Tab", 0x09),
    "enter": ("Enter", 0x0D),
    "return": ("Enter", 0x0D),
    "backspace": ("Backspace", 0x08),
    "esc": ("Esc", 0x1B),
    "escape": ("Esc", 0x1B),
    "insert": ("Insert", 0x2D),
    "delete": ("Delete", 0x2E),
    "del": ("Delete", 0x2E),
    "home": ("Home", 0x24),
    "end": ("End", 0x23),
    "pageup": ("PageUp", 0x21),
    "prior": ("PageUp", 0x21),
    "pagedown": ("PageDown", 0x22),
    "next": ("PageDown", 0x22),
    "up": ("Up", 0x26),
    "down": ("Down", 0x28),
    "left": ("Left", 0x25),
    "right": ("Right", 0x27),
    "pause": ("Pause", 0x13),
    "minus": ("-", 0xBD),
    "-": ("-", 0xBD),
    "equal": ("=", 0xBB),
    "equals": ("=", 0xBB),
    "plus": ("=", 0xBB),
    "=": ("=", 0xBB),
    "bracketleft": ("[", 0xDB),
    "[": ("[", 0xDB),
    "bracketright": ("]", 0xDD),
    "]": ("]", 0xDD),
    "backslash": ("\\", 0xDC),
    "\\": ("\\", 0xDC),
    "semicolon": (";", 0xBA),
    ";": (";", 0xBA),
    "apostrophe": ("'", 0xDE),
    "'": ("'", 0xDE),
    "comma": (",", 0xBC),
    ",": (",", 0xBC),
    "period": (".", 0xBE),
    ".": (".", 0xBE),
    "slash": ("/", 0xBF),
    "/": ("/", 0xBF),
    "grave": ("`", 0xC0),
    "`": ("`", 0xC0),
    "kp_0": ("Num0", 0x60),
    "kp_1": ("Num1", 0x61),
    "kp_2": ("Num2", 0x62),
    "kp_3": ("Num3", 0x63),
    "kp_4": ("Num4", 0x64),
    "kp_5": ("Num5", 0x65),
    "kp_6": ("Num6", 0x66),
    "kp_7": ("Num7", 0x67),
    "kp_8": ("Num8", 0x68),
    "kp_9": ("Num9", 0x69),
    "num0": ("Num0", 0x60),
    "num1": ("Num1", 0x61),
    "num2": ("Num2", 0x62),
    "num3": ("Num3", 0x63),
    "num4": ("Num4", 0x64),
    "num5": ("Num5", 0x65),
    "num6": ("Num6", 0x66),
    "num7": ("Num7", 0x67),
    "num8": ("Num8", 0x68),
    "num9": ("Num9", 0x69),
    "kp_add": ("Num+", 0x6B),
    "num+": ("Num+", 0x6B),
    "kp_subtract": ("Num-", 0x6D),
    "num-": ("Num-", 0x6D),
    "kp_multiply": ("Num*", 0x6A),
    "num*": ("Num*", 0x6A),
    "kp_divide": ("Num/", 0x6F),
    "num/": ("Num/", 0x6F),
}

for _n in range(1, 25):
    _SPECIAL_VKS[f"f{_n}"] = (f"F{_n}", 0x6F + _n)


def _lookup_key(token: str) -> tuple[str, int] | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if low in _SPECIAL_VKS:
        return _SPECIAL_VKS[low]
    if len(raw) == 1:
        up = raw.upper()
        if "A" <= up <= "Z":
            return (up, ord(up))
        if "0" <= up <= "9":
            return (up, ord(up))
    return None


def parse_shortcut(combo: str) -> tuple[int, int, str] | None:
    """Parse a shortcut like ``Ctrl+Alt+A`` into ``(win_mods, vk, canonical)``.

    Returns ``None`` if the shortcut is empty, invalid, or unsafe (for example
    a bare printable key without ``Ctrl``/``Alt``/``Win``).  Function keys
    ``F1``–``F24`` may be bound with or without modifiers.
    """
    text = str(combo or "").strip()
    if not text:
        return None
    parts = [part.strip() for part in text.split("+") if part.strip()]
    if not parts:
        return None

    mods: dict[str, int] = {}
    key_info: tuple[str, int] | None = None
    for part in parts:
        low = part.lower()
        if low in _MODIFIER_ALIASES:
            name, bit = _MODIFIER_ALIASES[low]
            mods[name] = bit
            continue
        if key_info is not None:
            return None
        key_info = _lookup_key(part)
        if key_info is None:
            return None

    if key_info is None:
        return None

    key_name, vk = key_info
    mod_mask = 0
    ordered_mods: list[str] = []
    for name in _MODIFIER_ORDER:
        if name in mods:
            ordered_mods.append(name)
            mod_mask |= mods[name]

    is_function_key = 0x70 <= vk <= 0x87
    has_primary_modifier = bool(mod_mask & (MOD_CONTROL | MOD_ALT | MOD_WIN))
    if not is_function_key and not has_primary_modifier:
        return None

    canonical = "+".join([*ordered_mods, key_name])
    return mod_mask, vk, canonical


def normalise_shortcut(combo: str) -> str:
    """Return canonical shortcut string or ``""`` if empty/invalid."""
    parsed = parse_shortcut(combo)
    return parsed[2] if parsed is not None else ""


def normalise_shortcuts(
    raw: Any,
    defaults: dict[str, str] | None = None,
) -> dict[str, str]:
    """Validate and fill a ``{action_id: combo}`` mapping.

    Explicitly cleared entries (``""``) stay ``""`` so the user can unbind a
    shortcut permanently; missing keys fall back to ``DEFAULT_SHORTCUTS``.
    """
    base = dict(DEFAULT_SHORTCUTS if defaults is None else defaults)
    if not isinstance(raw, dict):
        return base
    result: dict[str, str] = {}
    for action_id, default_combo in base.items():
        if action_id not in raw:
            result[action_id] = default_combo
            continue
        value = str(raw.get(action_id) or "").strip()
        if not value:
            result[action_id] = ""
            continue
        canonical = normalise_shortcut(value)
        result[action_id] = canonical if canonical else default_combo
    return result


_MODIFIER_KEYSYMS = {
    "Control_L",
    "Control_R",
    "Alt_L",
    "Alt_R",
    "Shift_L",
    "Shift_R",
    "Super_L",
    "Super_R",
    "Win_L",
    "Win_R",
    "Meta_L",
    "Meta_R",
}


def shortcut_from_tk_event(event: Any) -> str | None:
    """Convert a Tkinter ``<KeyPress>`` event into a canonical shortcut string.

    Returns ``None`` for modifier-only presses or unsupported/unsafe combos.
    """
    keysym = str(getattr(event, "keysym", "") or "")
    if not keysym or keysym in _MODIFIER_KEYSYMS:
        return None

    state = int(getattr(event, "state", 0) or 0)
    mods: list[str] = []
    # Tk modifier bitmasks on Windows: Shift=0x0001, Control=0x0004,
    # Alt/Mod1=0x0008 or 0x20000 (Win32 AltGr/Menu), Super/Win=0x0040 or 0x40000.
    if state & 0x0004:
        mods.append("Ctrl")
    if state & (0x0008 | 0x20000):
        mods.append("Alt")
    if state & 0x0001:
        mods.append("Shift")
    if state & (0x0040 | 0x40000):
        mods.append("Win")

    key_name: str | None = None
    key_info = _lookup_key(keysym)
    if key_info is not None:
        key_name = key_info[0]
    else:
        keycode = int(getattr(event, "keycode", 0) or 0)
        if 0x41 <= keycode <= 0x5A or 0x30 <= keycode <= 0x39:
            key_name = chr(keycode)
        elif 0x70 <= keycode <= 0x87:
            key_name = f"F{keycode - 0x6F}"
        elif keycode == 0x20:
            key_name = "Space"

    if not key_name:
        return None

    combo = "+".join([*mods, key_name])
    parsed = parse_shortcut(combo)
    return parsed[2] if parsed is not None else None


class GlobalShortcutManager:
    """Zero-idle-CPU global Windows shortcut listener via ``RegisterHotKey``."""

    def __init__(self, on_trigger: Callable[[str], None]) -> None:
        self._on_trigger = on_trigger
        self._lock = threading.RLock()
        self._bindings: dict[str, str] = dict(DEFAULT_SHORTCUTS)
        self._enabled = True
        self._running = False
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._id_to_action: dict[int, str] = {}
        self._statuses: dict[str, str] = {
            action_id: "idle" for action_id, _, _ in SHORTCUT_ACTIONS
        }
        self._ready = threading.Event()

    def start(self, bindings: dict[str, str], enabled: bool = True) -> None:
        with self._lock:
            self._bindings = normalise_shortcuts(bindings)
            self._enabled = bool(enabled)
            if self._running:
                self._post_reload()
                return
            self._running = True
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._run, name="GlobalShortcuts", daemon=True
            )
            self._thread.start()
        if sys.platform == "win32":
            self._ready.wait(timeout=1.5)

    def update_bindings(self, bindings: dict[str, str], enabled: bool = True) -> None:
        with self._lock:
            self._bindings = normalise_shortcuts(bindings)
            self._enabled = bool(enabled)
            if not self._running:
                for action_id, combo in self._bindings.items():
                    if not self._enabled:
                        self._statuses[action_id] = "disabled"
                    elif not combo:
                        self._statuses[action_id] = "unassigned"
                    else:
                        self._statuses[action_id] = "idle"
                return
            self._post_reload()

    def statuses(self) -> dict[str, str]:
        with self._lock:
            return dict(self._statuses)

    def stop(self) -> None:
        with self._lock:
            self._running = False
            tid = self._thread_id
        if sys.platform == "win32" and tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = 0

    def _post_reload(self) -> None:
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(
                    self._thread_id, WM_RELOAD_HOTKEYS, 0, 0
                )
            except Exception:
                pass

    def _apply_registrations(self, user32: Any) -> None:
        for hotkey_id in list(self._id_to_action):
            try:
                user32.UnregisterHotKey(None, hotkey_id)
            except Exception:
                pass
        self._id_to_action.clear()

        with self._lock:
            bindings = dict(self._bindings)
            enabled = self._enabled

        if not enabled:
            with self._lock:
                for action_id in bindings:
                    self._statuses[action_id] = "disabled"
            return

        used_combos: set[str] = set()
        next_id = 1
        statuses: dict[str, str] = {}
        for action_id, _label, _default in SHORTCUT_ACTIONS:
            combo = bindings.get(action_id, "")
            if not combo:
                statuses[action_id] = "unassigned"
                continue
            parsed = parse_shortcut(combo)
            if parsed is None:
                statuses[action_id] = "invalid"
                continue
            mods, vk, canonical = parsed
            if canonical in used_combos:
                statuses[action_id] = "conflict"
                continue
            ok = bool(user32.RegisterHotKey(None, next_id, mods | MOD_NOREPEAT, vk))
            if ok:
                self._id_to_action[next_id] = action_id
                used_combos.add(canonical)
                statuses[action_id] = "active"
                log.info("Registered global shortcut %s -> %s", canonical, action_id)
                next_id += 1
            else:
                statuses[action_id] = "conflict"
                log.warning(
                    "Shortcut %s (%s) could not be registered (already in use)",
                    canonical,
                    action_id,
                )

        with self._lock:
            self._statuses.update(statuses)

    def _run(self) -> None:
        if sys.platform != "win32":
            self._ready.set()
            return
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = ctypes.c_int

        self._thread_id = int(kernel32.GetCurrentThreadId())
        msg = wintypes.MSG()
        # Force creation of the thread message queue before signalling ready.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._apply_registrations(user32)
        self._ready.set()
        log.info("Global shortcut listener started (tid=%s)", self._thread_id)

        try:
            while self._running:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == WM_RELOAD_HOTKEYS:
                    self._apply_registrations(user32)
                elif msg.message == WM_HOTKEY:
                    action_id = self._id_to_action.get(int(msg.wParam))
                    if action_id:
                        try:
                            self._on_trigger(action_id)
                        except Exception:
                            log.exception("Shortcut callback failed for %s", action_id)
        except Exception:
            log.exception("Global shortcut listener failed")
        finally:
            for hotkey_id in list(self._id_to_action):
                try:
                    user32.UnregisterHotKey(None, hotkey_id)
                except Exception:
                    pass
            self._id_to_action.clear()
            self._running = False
            log.info("Global shortcut listener stopped")
