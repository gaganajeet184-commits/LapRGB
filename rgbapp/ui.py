"""Tkinter user interface for the RGB app."""

from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import colorchooser, messagebox, ttk

from .admin import is_admin, relaunch_as_admin
from .audio import AudioEngine
from .ble_strip import (
    BleDeviceInfo,
    BleStripSync,
    ELK as BLE_ELK,
    TRIONES as BLE_TRIONES,
    bleak_available as ble_available,
    protocol_label as ble_protocol_label,
    scan_ble,
    send_test_color as ble_send_test_color,
)
from .constants import (
    ACCENT,
    ACCENT_HOVER,
    APP_NAME,
    APP_TAGLINE,
    APP_VERSION,
    AUDIO_STYLES,
    BG,
    BG_ALT,
    BORDER,
    CARD,
    CARD_HOVER,
    DANGER,
    DATA_DIR,
    DEFAULT_TRAY_EFFECTS,
    DIAGNOSTICS_FILE,
    DIM,
    EFFECTS,
    EFFECT_BY_ID,
    ENGINE_NAME,
    ENGINE_RELEASES,
    ENGINE_REPO,
    ENGINE_VERSION,
    MUTED,
    PER_KEY_SUPPORTED,
    SUPPORT_QR_NAME,
    SUPPORT_URL,
    OFF,
    PRESETS,
    SCREEN_MODES,
    SUCCESS,
    SUPPORT_ENABLED,
    effect_icon,
    resource_path,
    TEXT,
    WARNING,
    ZONE_EDITION,
    ZONE_EFFECTS,
    ZONE_EFFECT_BY_ID,
    ZONE_LABELS,
)
from .device_calibration import (
    CALIBRATION_PRESETS,
    CALIBRATION_WIZARD_STEPS,
    GAMMA_MAX,
    GAMMA_MIN,
    GAIN_MAX,
    GAIN_MIN,
    HUE_SHIFT_MAX,
    HUE_SHIFT_MIN,
    SATURATION_MAX,
    SATURATION_MIN,
    WIZARD_STRENGTHS,
    DeviceCalibration,
    apply_device_calibration,
    apply_wizard_answer,
    get_device_calibration,
    is_device_calibration_active,
    set_device_calibration,
)
from .device_discovery import KIND_LABELS as DEVICE_KIND_LABELS
from .device_discovery import DeviceDiscovery
from .direct_rgb import DirectRGBSync
from .effects import EffectEngine
from .hooks import Hooks
from .keyboard import KeyboardController
from .log import get_logger, log_path
from .openrgb_sync import (
    OPENRGB_INSTALL_URL,
    OpenRGBSync,
    package_available as openrgb_package_available,
    test_connection as test_openrgb_connection,
)
from .performance import apply_gaming_priority, trim_working_set
from .screen import ScreenEngine
from .settings import SettingsStore
from .shortcuts import (
    DEFAULT_SHORTCUTS,
    SHORTCUT_ACTIONS,
    GlobalShortcutManager,
    normalise_shortcut,
    shortcut_from_tk_event,
)
from .startup import apply_startup, sync_existing_startup
from .theme_colour import (
    POLL_SECONDS as THEME_POLL_SECONDS,
    ThemeColour,
    detect_theme_colour,
    enable_auto_accent_colour,
)
from .tray import TrayIcon

log = get_logger("ui")

FONT = "Segoe UI"
FONT_SEMI = "Segoe UI Semibold"
FONT_MONO = "Consolas"

# Give the app time to prove useful before asking for support.  The prompt is
# non-modal, disappears by itself, can be snoozed, and has a permanent opt-out.
SUPPORT_PROMPT_MIN_LAUNCHES = 6
SUPPORT_PROMPT_COOLDOWN = 30 * 24 * 60 * 60
SUPPORT_PROMPT_SNOOZE = 14 * 24 * 60 * 60

_THEME_HINT = (
    "Matches the current desktop wallpaper, or the Windows accent colour "
    "when there is no picture. Matching also turns on Automatic accent "
    "colour in Windows."
)

# Large device-card icon palette.  Colours identify a device family at a
# glance; the shapes are drawn directly on a Tk canvas so no icon files are
# needed inside the one-file EXE.
DEVICE_ICON_ACCENT = {
    "keyboard": "#4da3ff",
    "mouse": "#7dd3fc",
    "mousepad": "#38bdf8",
    "headset": "#f472b6",
    "speaker": "#fbbf24",
    "microphone": "#fb7185",
    "strip": "#22d3ee",
    "cooler": "#60a5fa",
    "fan": "#818cf8",
    "motherboard": "#34d399",
    "memory": "#c084fc",
    "gpu": "#f59e0b",
    "controller": "#3ddc97",
    "lighting": "#ffb84d",
    "usb": "#94a0b4",
    "openrgb": "#b794f4",
    "bluetooth": "#67e8f9",
}
DEVICE_ICON_TINT = {
    "keyboard": "#15283d",
    "mouse": "#142a38",
    "mousepad": "#132b3b",
    "headset": "#311a2a",
    "speaker": "#302615",
    "microphone": "#301b23",
    "strip": "#0f2d34",
    "cooler": "#17263c",
    "fan": "#1b1e38",
    "motherboard": "#132d27",
    "memory": "#261a38",
    "gpu": "#332510",
    "controller": "#123027",
    "lighting": "#332814",
    "usb": "#202531",
    "openrgb": "#241c38",
    "bluetooth": "#123038",
}


def _visible_audio_styles() -> list[tuple[str, str, str]]:
    return [item for item in AUDIO_STYLES if ZONE_EDITION or item[0] != "zones"]


def _visible_screen_modes() -> list[tuple[str, str, str]]:
    return [item for item in SCREEN_MODES if ZONE_EDITION or item[0] != "zones"]


def _support_qr_path() -> Path:
    return resource_path(SUPPORT_QR_NAME)


def _support_available() -> bool:
    """True only in builds that intentionally expose the donation UI."""
    return bool(SUPPORT_ENABLED) and (
        bool(SUPPORT_URL) or _support_qr_path().exists()
    )


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def hexc(rgb: tuple[int, int, int] | list[int]) -> str:
    r, g, b = (max(0, min(255, int(v))) for v in rgb[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def parse_hex(text: str) -> tuple[int, int, int] | None:
    value = text.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return None
    try:
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
    except ValueError:
        return None


def blend(a: tuple[int, int, int], b: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    amount = max(0.0, min(1.0, amount))
    return tuple(int(round(a[i] + (b[i] - a[i]) * amount)) for i in range(3))  # type: ignore[return-value]


def lighten(color: tuple[int, int, int], amount: float = 0.25) -> tuple[int, int, int]:
    return tuple(min(255, int(c + (255 - c) * amount)) for c in color)  # type: ignore[return-value]


def darken(color: tuple[int, int, int], amount: float = 0.25) -> tuple[int, int, int]:
    return tuple(max(0, int(c * (1.0 - amount))) for c in color)  # type: ignore[return-value]


def _version_tuple(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", tag))


class Tooltip:
    """Tiny hover tooltip."""

    _all: list["Tooltip"] = []

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self.tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Unmap>", self._hide, add="+")
        Tooltip._all.append(self)

    @classmethod
    def hide_all(cls) -> None:
        for tooltip in list(cls._all):
            tooltip._hide()

    def _show(self, _event=None) -> None:
        if self.tip is not None or not self.text:
            return
        try:
            x = self.widget.winfo_rootx() + 8
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
            self.tip = tk.Toplevel(self.widget)
            self.tip.wm_overrideredirect(True)
            self.tip.wm_geometry(f"+{x}+{y}")
            tk.Label(
                self.tip,
                text=self.text,
                bg=CARD_HOVER,
                fg=TEXT,
                padx=7,
                pady=3,
                font=(FONT, 9),
                relief="solid",
                bd=1,
            ).pack()
        except Exception:
            self.tip = None

    def _hide(self, _event=None) -> None:
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


class ScrollFrame(tk.Frame):
    """Vertically scrollable frame with a dark scrollbar."""

    def __init__(self, parent: tk.Widget, bg: str = BG) -> None:
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self._wheel_bound = False

    def _on_inner(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _bind_wheel(self, _event=None) -> None:
        if not self._wheel_bound:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
            self._wheel_bound = True

    def _unbind_wheel(self, _event=None) -> None:
        if self._wheel_bound:
            self.canvas.unbind_all("<MouseWheel>")
            self._wheel_bound = False

    def _on_wheel(self, event) -> None:
        try:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except Exception:
            pass


class ToggleCheck(tk.Frame):
    """Custom dark checkbox so the theme does not fall back to white boxes."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        bg: str = CARD,
        fg: str = TEXT,
        wraplength: int = 0,
    ) -> None:
        super().__init__(parent, bg=bg)
        self.variable = variable
        self._command = command
        self._bg = bg
        self.box = tk.Canvas(
            self, width=18, height=18, bg=bg, highlightthickness=0, bd=0, cursor="hand2"
        )
        self.box.pack(side="left", padx=(0, 7), anchor="n")
        self.label = tk.Label(
            self,
            text=text,
            bg=bg,
            fg=fg,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            cursor="hand2",
            wraplength=wraplength,
        )
        self.label.pack(side="left", fill="x", expand=True)
        for widget in (self, self.box, self.label):
            widget.bind("<Button-1>", self._toggle)
        self.variable.trace_add("write", lambda *_args: self._draw())
        self._draw()

    def _draw(self) -> None:
        self.box.delete("all")
        enabled = bool(self.variable.get())
        fill = ACCENT if enabled else BG_ALT
        outline = ACCENT if enabled else BORDER
        self.box.create_rectangle(1, 1, 17, 17, fill=fill, outline=outline, width=1)
        if enabled:
            self.box.create_line(
                4, 9, 7, 13, 14, 4, fill="#07131f", width=2,
                capstyle="round", joinstyle="round",
            )

    def _toggle(self, _event=None) -> None:
        self.variable.set(not bool(self.variable.get()))
        if self._command is not None:
            self._command()

    def get(self) -> bool:
        return bool(self.variable.get())


class LabeledSlider(tk.Frame):
    """Dark horizontal slider with a label and live value."""

    def __init__(
        self,
        parent: tk.Widget,
        label: str,
        from_: int,
        to: int,
        value: int,
        command: Callable[[int], None] | None = None,
        suffix: str = "",
        label_width: int = 14,
    ) -> None:
        super().__init__(parent, bg=CARD)
        self._command = command
        self._suffix = suffix
        self._guard = False
        self.var = tk.IntVar(value=int(value))
        self.label = tk.Label(
            self, text=label, bg=CARD, fg=MUTED, font=(FONT, 9), width=label_width, anchor="w"
        )
        self.scale = tk.Scale(
            self,
            from_=from_,
            to=to,
            orient="horizontal",
            showvalue=0,
            resolution=1,
            variable=self.var,
            command=self._on_change,
            bg=CARD,
            fg=TEXT,
            troughcolor=BORDER,
            highlightthickness=0,
            bd=0,
            sliderrelief="flat",
            activebackground=ACCENT,
            sliderlength=16,
            width=10,
        )
        self.value_label = tk.Label(
            self, text=f"{int(value)}{suffix}", bg=CARD, fg=TEXT, font=(FONT, 9), width=7, anchor="e"
        )
        self.label.grid(row=0, column=0, sticky="w")
        self.scale.grid(row=0, column=1, sticky="ew", padx=(4, 6))
        self.value_label.grid(row=0, column=2, sticky="e")
        self.grid_columnconfigure(1, weight=1)

    def _on_change(self, raw: str) -> None:
        try:
            value = int(float(raw))
        except (TypeError, ValueError):
            return
        self.value_label.configure(text=f"{value}{self._suffix}")
        if not self._guard and self._command is not None:
            self._command(value)

    def set(self, value: int) -> None:
        self._guard = True
        try:
            self.var.set(int(value))
            self.value_label.configure(text=f"{int(value)}{self._suffix}")
        finally:
            self._guard = False

    def get(self) -> int:
        try:
            return int(self.var.get())
        except Exception:
            return 0


class BarMeter(tk.Frame):
    """Labelled horizontal level bar."""

    def __init__(self, parent: tk.Widget, label: str, color: str, width: int = 250) -> None:
        super().__init__(parent, bg=CARD)
        self._color = color
        self._value = 0.0
        self.label = tk.Label(
            self, text=label, bg=CARD, fg=MUTED, font=(FONT, 9), width=7, anchor="w"
        )
        self.canvas = tk.Canvas(
            self, height=10, width=width, bg=BORDER, highlightthickness=0, bd=0
        )
        self._fill = self.canvas.create_rectangle(0, 0, 0, 10, fill=color, outline="")
        self.label.pack(side="left")
        self.canvas.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.canvas.bind("<Configure>", self._resize)

    def _resize(self, _event=None) -> None:
        self._redraw()

    def _redraw(self) -> None:
        width = max(1, self.canvas.winfo_width())
        self.canvas.coords(self._fill, 0, 0, int(width * max(0.0, min(1.0, self._value))), 10)

    def set(self, value: float) -> None:
        self._value = max(0.0, min(1.0, float(value)))
        self._redraw()


# ---------------------------------------------------------------------------
# Main application window
# ---------------------------------------------------------------------------

class RGBApp:
    def __init__(
        self,
        root: tk.Tk,
        store: SettingsStore,
        keyboard: KeyboardController,
        effects: EffectEngine,
        audio: AudioEngine,
        screen: ScreenEngine,
        hooks: Hooks,
        elevated: bool = False,
        minimized: bool = False,
        no_elevate: bool = False,
    ) -> None:
        self.root = root
        self.store = store
        self.settings = store.settings
        self.keyboard = keyboard
        self.effects = effects
        self.audio = audio
        self.screen = screen
        self.hooks = hooks
        self.elevated = elevated
        self.minimized = minimized
        self.no_elevate = no_elevate

        self.pages: dict[str, tk.Frame] = {}
        self.nav_buttons: dict[str, tk.Button] = {}
        self.effect_buttons: dict[str, tk.Button] = {}
        self.typing_mode_var = tk.StringVar(value=self.settings.typing_mode)
        self._typing_mode_buttons: dict[str, list[tk.Button]] = {}

        self._closing = False
        self._starting = False
        self._current_page = ""
        self._devices_signature_cache: tuple[Any, ...] | None = None
        self._add_device_window: tk.Toplevel | None = None
        self._device_dialogs: dict[str, tk.Toplevel] = {}
        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._save_job = None
        self._poll_job = None
        self._syncing_brightness = False
        self._syncing_rgb = False
        self._last_status_mode = ""
        self._last_status_color = ""
        self._last_tray_title = ""
        self._warned_no_keyboard = False
        self._active_effect_ui: str | None = None
        self._last_now_color: tuple[int, int, int] | None = None
        self._diagnostics_running = False
        self._update_check_running = False
        self._support_toast: tk.Frame | None = None
        self._support_toast_job: str | None = None
        self._about_qr_photo: Any = None
        self._support_qr_photo: Any = None
        self._support_window: tk.Toplevel | None = None

        self._solid_rgb = list(self.settings.solid_color)
        # Wallpaper/theme colour matching state.
        self._theme_signature = ""
        self._theme_follow_due = 0.0
        self._theme_last_result: ThemeColour | None = None
        self._zone_rgb = [list(colour) for colour in self.settings.zone_colors]
        self._zone_canvases: list[tk.Canvas] = []
        self._zone_hex_vars: list[tk.StringVar] = []
        self._zone_hex_entries: list[tk.Entry] = []
        self._zone_apply_var = tk.BooleanVar(value=True)
        self.rgb_sync = OpenRGBSync(self.settings)
        self.ble_sync = BleStripSync(self.settings)
        self.direct_rgb_sync = DirectRGBSync(self.settings)
        self.device_discovery = DeviceDiscovery()
        self.shortcuts = GlobalShortcutManager(self._on_global_shortcut)
        self._shortcut_capture_action: str | None = None
        self._shortcut_capture_window: tk.Toplevel | None = None
        self._shortcut_value_labels: dict[str, tk.Label] = {}
        self._shortcut_status_labels: dict[str, tk.Label] = {}
        self.effects.set_external_sync(self._external_sync)
        self._tray_effect_vars: dict[str, tk.BooleanVar] = {}
        self._tray_effects_window: tk.Toplevel | None = None
        self._ble_devices: list[BleDeviceInfo] = []
        self._ble_device_map: dict[str, str] = {}
        self._ble_device_names: dict[str, str] = {}
        self._ble_scanning = False
        self._ble_testing = False
        self._audio_devices = []
        self._audio_device_labels: list[str] = []
        self._audio_device_map: dict[str, str] = {}
        self._monitors = []
        self._monitor_labels: list[str] = []
        self._monitor_map: dict[str, int] = {}
        self._audio_style_map: dict[str, str] = {}
        self._screen_mode_map: dict[str, str] = {}
        self._engine_map: dict[str, str] = {}

        self._setup_window()
        self._setup_style()
        self._build_layout()
        self._build_header()
        self._build_sidebar()
        self._build_pages()
        self._build_footer()

        self.tray = TrayIcon(self._tray_dispatch, self._tray_effect_ids)
        self._refresh_audio_devices(initial=True)
        self._refresh_monitors(initial=True)
        self._update_kb_info()
        self._set_status("Ready", SUCCESS)
        self.show_page(
            self.settings.last_page if self.settings.last_page in self.pages else "solid",
            save=False,
        )

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.report_callback_exception = self._report_callback_exception
        self.root.after(60, self._post_start)
        self.root.after(250, self._ensure_window_fits)

    def _external_sync(self, color: tuple[int, int, int], zones: list[tuple[int, int, int]] | None) -> None:
        """Forward one rendered frame to every optional external bridge."""
        self.rgb_sync.request_sync(color, zones)
        self.ble_sync.request_sync(color, zones)
        self.direct_rgb_sync.request_sync(color, zones)

    # ------------------------------------------------------------------
    # Window / theme
    # ------------------------------------------------------------------
    def _setup_window(self) -> None:
        self.root.title(APP_NAME)
        self.root.configure(bg=BG)
        self.root.minsize(980, 680)
        geometry = self.settings.window_geometry.strip()
        if re.match(r"^\d+x\d+([+-]\d+[+-]\d+)?$", geometry):
            try:
                self.root.geometry(geometry)
            except Exception:
                self.root.geometry("1080x760")
        else:
            self.root.geometry("1080x760")

        # Taskbar / title bar icon.
        try:
            from PIL import ImageTk

            from .tray import make_icon

            self._icon_photo = ImageTk.PhotoImage(make_icon((0, 120, 255), 64))
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        try:
            ico = resource_path("assets/app.ico")
            if ico.exists():
                self.root.iconbitmap(default=str(ico))
        except Exception:
            pass

    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=CARD,
            background=CARD,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=5,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", CARD), ("disabled", BG_ALT)],
            foreground=[("readonly", TEXT), ("disabled", DIM)],
            selectbackground=[("readonly", CARD)],
            selectforeground=[("readonly", TEXT)],
            bordercolor=[("focus", ACCENT)],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=BORDER,
            troughcolor=BG,
            arrowcolor=MUTED,
            bordercolor=BG,
            lightcolor=BORDER,
            darkcolor=BORDER,
            width=10,
        )
        style.map("Vertical.TScrollbar", background=[("active", CARD_HOVER)])
        style.configure("TSeparator", background=BORDER)

    def _build_layout(self) -> None:
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        self.header = tk.Frame(self.root, bg=BG_ALT, height=74)
        self.header.grid(row=0, column=0, sticky="ew")
        self.header.grid_propagate(False)
        self.header.grid_columnconfigure(0, weight=1)

        self.body = tk.Frame(self.root, bg=BG)
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(1, weight=1)

        self.content = tk.Frame(self.body, bg=BG)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.footer_line = tk.Frame(self.root, bg=BORDER, height=1)
        self.footer_line.grid(row=2, column=0, sticky="ew")

        self.footer = tk.Frame(self.root, bg=BG_ALT, height=32)
        self.footer.grid(row=3, column=0, sticky="ew")
        self.footer.grid_propagate(False)

    def _build_header(self) -> None:
        inner = tk.Frame(self.header, bg=BG_ALT)
        inner.pack(fill="both", expand=True, padx=20, pady=10)

        left = tk.Frame(inner, bg=BG_ALT)
        left.pack(side="left", fill="y")
        logo = tk.Canvas(left, width=36, height=36, bg=BG_ALT, highlightthickness=0)
        logo.create_rectangle(2, 2, 34, 34, fill=CARD, outline=BORDER)
        logo.create_text(
            18, 18, text=APP_NAME[:1].upper(), fill=ACCENT, font=(FONT_SEMI, 17, "bold")
        )
        logo.pack(side="left", padx=(0, 11))
        titles = tk.Frame(left, bg=BG_ALT)
        titles.pack(side="left")
        tk.Label(
            titles, text=APP_NAME, bg=BG_ALT, fg=TEXT, font=(FONT_SEMI, 17)
        ).pack(anchor="w")
        tk.Label(
            titles,
            text=(
                "3-zone lighting layout  ·  one app for every device"
                if ZONE_EDITION
                else "Single-zone lighting layout  ·  one app for every device"
            ),
            bg=BG_ALT,
            fg=MUTED,
            font=(FONT, 9),
        ).pack(anchor="w", pady=(1, 0))

        right = tk.Frame(inner, bg=BG_ALT)
        right.pack(side="right", fill="y")
        self.header_status = tk.Label(
            right,
            text="●  Ready",
            bg=CARD,
            fg=SUCCESS,
            font=(FONT_SEMI, 9),
            padx=12,
            pady=6,
        )
        self.header_status.pack(side="left", padx=(0, 8))
        self.admin_pill = tk.Label(
            right,
            text="Administrator" if self.elevated else "Limited mode",
            bg=CARD,
            fg=SUCCESS if self.elevated else WARNING,
            font=(FONT_SEMI, 9),
            padx=12,
            pady=6,
            cursor="hand2",
        )
        self.admin_pill.pack(side="left", padx=(0, 8))
        self.admin_pill.bind("<Button-1>", lambda _e: self._admin_clicked())

        self.hide_button = tk.Button(
            right,
            text="Hide to tray",
            command=self._hide_to_tray,
            bg=BG_ALT,
            fg=MUTED,
            activebackground=CARD,
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT, 9),
            cursor="hand2",
        )
        self.hide_button.pack(side="left")

    def _build_sidebar(self) -> None:
        self.sidebar = tk.Frame(self.body, bg=BG_ALT, width=212)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)

        inner = tk.Frame(self.sidebar, bg=BG_ALT)
        inner.pack(fill="both", expand=True, padx=12, pady=14)

        def section(text: str) -> None:
            tk.Label(
                inner,
                text=text,
                bg=BG_ALT,
                fg=DIM,
                font=(FONT_SEMI, 8),
                anchor="w",
            ).pack(fill="x", padx=10, pady=(10, 3))

        section("CONTROL")
        nav = [
            ("solid", "All Zones"),
            ("zones", "3-Zone Colours"),
        ] if ZONE_EDITION else [
            ("solid", "Solid Colour"),
        ]
        nav += [
            ("effects", "Effects"),
            ("audio", "Audio Sync"),
            ("screen", "Screen Sync"),
            ("devices", "Devices"),
        ]
        for name, label in nav:
            button = tk.Button(
                inner,
                text=f"   {label}",
                anchor="w",
                bg=BG_ALT,
                fg=MUTED,
                activebackground=CARD,
                activeforeground=TEXT,
                relief="flat",
                bd=0,
                padx=10,
                pady=9,
                font=(FONT, 10),
                cursor="hand2",
                command=lambda n=name: self.show_page(n),
            )
            button.pack(fill="x", pady=1)
            self.nav_buttons[name] = button

        section("APP")
        for name, label in [("settings", "Settings"), ("about", "About")]:
            button = tk.Button(
                inner,
                text=f"   {label}",
                anchor="w",
                bg=BG_ALT,
                fg=MUTED,
                activebackground=CARD,
                activeforeground=TEXT,
                relief="flat",
                bd=0,
                padx=10,
                pady=9,
                font=(FONT, 10),
                cursor="hand2",
                command=lambda n=name: self.show_page(n),
            )
            button.pack(fill="x", pady=1)
            self.nav_buttons[name] = button

        bottom = tk.Frame(inner, bg=BG_ALT)
        bottom.pack(side="bottom", fill="x", pady=(12, 0))

        tk.Frame(bottom, bg=BORDER, height=1).pack(fill="x", pady=(0, 10))

        stop_button = tk.Button(
            bottom,
            text="■   STOP ALL",
            command=self._stop_all,
            bg="#2a1a20",
            fg=DANGER,
            activebackground="#3a222a",
            activeforeground="#ff8a95",
            relief="flat",
            bd=0,
            padx=10,
            pady=9,
            font=(FONT_SEMI, 10),
            cursor="hand2",
        )
        stop_button.pack(fill="x", pady=(0, 5))

        power_row = tk.Frame(bottom, bg=BG_ALT)
        power_row.pack(fill="x", pady=(0, 10))
        tk.Button(
            power_row,
            text="Power On",
            command=self._power_on,
            bg=CARD,
            fg=TEXT,
            activebackground=CARD_HOVER,
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            font=(FONT, 9),
            cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(
            power_row,
            text="Power Off",
            command=self._power_off,
            bg=CARD,
            fg=MUTED,
            activebackground=CARD_HOVER,
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            font=(FONT, 9),
            cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=(3, 0))

        tk.Label(
            bottom,
            text="KEYBOARD",
            bg=BG_ALT,
            fg=DIM,
            font=(FONT_SEMI, 8),
            anchor="w",
        ).pack(fill="x", padx=2)
        self.kb_sidebar_name = tk.Label(
            bottom,
            text="Detecting…",
            bg=BG_ALT,
            fg=TEXT,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=180,
        )
        self.kb_sidebar_name.pack(fill="x", padx=2, pady=(3, 1))
        self.kb_sidebar_detail = tk.Label(
            bottom,
            text="",
            bg=BG_ALT,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=180,
        )
        self.kb_sidebar_detail.pack(fill="x", padx=2)

    def _build_footer(self) -> None:
        inner = tk.Frame(self.footer, bg=BG_ALT)
        inner.pack(fill="both", expand=True, padx=16)

        left = tk.Frame(inner, bg=BG_ALT)
        left.pack(side="left", fill="y")
        self.footer_dot = tk.Canvas(
            left, width=12, height=12, bg=BG_ALT, highlightthickness=0
        )
        self.footer_dot_oval = self.footer_dot.create_oval(2, 2, 10, 10, fill=SUCCESS, outline="")
        self.footer_dot.pack(side="left", pady=10)
        self.footer_mode_label = tk.Label(
            left, text="Ready", bg=BG_ALT, fg=MUTED, font=(FONT, 9)
        )
        self.footer_mode_label.pack(side="left", padx=(7, 14), pady=6)
        self.footer_kb_label = tk.Label(
            left, text="Keyboard: detecting…", bg=BG_ALT, fg=DIM, font=(FONT, 8)
        )
        self.footer_kb_label.pack(side="left", pady=6)

        right = tk.Frame(inner, bg=BG_ALT)
        right.pack(side="right", fill="y")
        self.footer_support = tk.Button(
            right,
            text="☕ Support",
            command=self._open_support,
            bg=BG_ALT,
            fg=MUTED,
            activebackground=CARD,
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=6,
            pady=2,
            font=(FONT, 8),
            cursor="hand2",
        )
        if _support_available():
            self.footer_support.pack(side="right", padx=(14, 0), pady=2)
        self.footer_engine_label = tk.Label(
            right, text="Engine: —", bg=BG_ALT, fg=DIM, font=(FONT, 8)
        )
        self.footer_engine_label.pack(side="right", padx=(14, 0), pady=6)
        self.footer_fps_label = tk.Label(
            right, text="0 FPS", bg=BG_ALT, fg=DIM, font=(FONT, 8)
        )
        self.footer_fps_label.pack(side="right", pady=6)

    # ------------------------------------------------------------------
    # Pages
    # ------------------------------------------------------------------
    def _build_pages(self) -> None:
        self._build_solid_page()
        if ZONE_EDITION:
            self._build_zones_page()
        self._build_effects_page()
        self._build_audio_page()
        self._build_screen_page()
        self._build_devices_page()
        self._build_settings_page()
        self._build_about_page()

    def _new_page(self, name: str) -> tk.Frame:
        page = tk.Frame(self.content, bg=BG)
        page.grid(row=0, column=0, sticky="nsew")
        self.pages[name] = page
        return page

    def _page_header(self, page: tk.Frame, title: str, subtitle: str) -> tk.Frame:
        frame = tk.Frame(page, bg=BG)
        frame.pack(fill="x", padx=22, pady=(16, 10))
        tk.Label(frame, text=title, bg=BG, fg=TEXT, font=(FONT_SEMI, 18)).pack(anchor="w")
        tk.Label(
            frame, text=subtitle, bg=BG, fg=MUTED, font=(FONT, 9), justify="left"
        ).pack(anchor="w", pady=(2, 0))
        return frame

    def _card(self, parent: tk.Widget, **pack_kw: Any) -> tuple[tk.Frame, tk.Frame]:
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="both", expand=True, padx=15, pady=13)
        if pack_kw:
            outer.pack(**pack_kw)
        return outer, inner

    def _card_grid(
        self, parent: tk.Widget, row: int, column: int, **grid_kw: Any
    ) -> tuple[tk.Frame, tk.Frame]:
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="both", expand=True, padx=15, pady=13)
        outer.grid(row=row, column=column, **grid_kw)
        return outer, inner

    def _card_title(self, parent: tk.Widget, title: str, subtitle: str = "") -> None:
        tk.Label(parent, text=title, bg=CARD, fg=TEXT, font=(FONT_SEMI, 12)).pack(anchor="w")
        if subtitle:
            tk.Label(
                parent,
                text=subtitle,
                bg=CARD,
                fg=MUTED,
                font=(FONT, 9),
                justify="left",
                wraplength=640,
            ).pack(anchor="w", pady=(2, 8))

    def _button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        kind: str = "secondary",
        **pack_kw: Any,
    ) -> tk.Button:
        palette = {
            "primary": (ACCENT, "#07131f", ACCENT_HOVER, "#07131f"),
            "secondary": (CARD_HOVER, TEXT, BORDER, TEXT),
            "ghost": (BG_ALT, MUTED, CARD, TEXT),
            "danger": ("#3a1e26", DANGER, "#4a2630", "#ff8a95"),
        }
        bg, fg, active_bg, active_fg = palette.get(kind, palette["secondary"])
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=active_bg,
            activeforeground=active_fg,
            relief="flat",
            bd=0,
            padx=14,
            pady=8,
            font=(FONT_SEMI, 9),
            cursor="hand2",
        )
        if pack_kw:
            button.pack(**pack_kw)
        return button

    def _check(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
    ) -> ToggleCheck:
        return ToggleCheck(parent, text, variable, command)

    def _combo(
        self,
        parent: tk.Widget,
        values: list[str],
        variable: tk.StringVar,
        command: Callable[[], None] | None = None,
        width: int = 44,
    ) -> ttk.Combobox:
        combo = ttk.Combobox(
            parent,
            values=values,
            textvariable=variable,
            state="readonly",
            width=width,
            font=(FONT, 9),
        )
        if command is not None:
            combo.bind("<<ComboboxSelected>>", lambda _e: command())
        return combo

    def show_page(self, name: str, save: bool = True) -> None:
        page = self.pages.get(name)
        if page is None:
            return
        Tooltip.hide_all()
        page.tkraise()
        self._current_page = name
        for key, button in self.nav_buttons.items():
            if key == name:
                button.configure(bg=CARD, fg=TEXT, font=(FONT_SEMI, 10))
            else:
                button.configure(bg=BG_ALT, fg=MUTED, font=(FONT, 10))
        if name == "devices" and hasattr(self, "devices_scroll"):
            self._refresh_devices_page()
        if save:
            self.settings.last_page = name
            self._schedule_save()

    def _set_status(self, text: str, color: str = MUTED) -> None:
        if text == self._last_status_mode and color == self._last_status_color:
            return
        self._last_status_mode = text
        self._last_status_color = color
        try:
            self.header_status.configure(text=f"●  {text}", fg=color)
            self.footer_mode_label.configure(text=text)
            self.footer_dot.itemconfigure(self.footer_dot_oval, fill=color)
        except Exception:
            pass
        if getattr(self, "tray", None) is not None:
            title = f"{APP_NAME} — {text}"
            if title != self._last_tray_title:
                self._last_tray_title = title
                self.tray.set_title(title)

    def _report_callback_exception(self, exc, value, tb) -> None:
        log.error("Tk callback exception", exc_info=(exc, value, tb))
        self._set_status("Error - see log", DANGER)

    # ------------------------------------------------------------------
    # Solid colour page
    # ------------------------------------------------------------------
    def _build_solid_page(self) -> None:
        page = self._new_page("solid")
        self._page_header(
            page,
            "All Zones" if ZONE_EDITION else "Solid Colour",
            (
                "Set all three zones to the same colour. Use 3-Zone Colours for independent left, centre and right lighting."
                if ZONE_EDITION
                else "Pick any colour and send it to the keyboard. Single-zone hardware lights every key the same colour."
            ),
        )
        scroll = ScrollFrame(page, bg=BG)
        scroll.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        self.solid_scroll = scroll
        body = tk.Frame(scroll.inner, bg=BG)
        body.pack(fill="both", expand=True)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        preview_outer, preview = self._card(left, fill="x")
        self.solid_canvas = tk.Canvas(
            preview, width=420, height=195, bg=CARD, highlightthickness=0, bd=0
        )
        self.solid_canvas.pack(fill="x", pady=(0, 8))
        self._draw_solid_preview()

        button_row = tk.Frame(preview, bg=CARD)
        button_row.pack(fill="x")
        self._button(
            button_row, "Colour Picker…", self._pick_colour, "secondary"
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._button(
            button_row, "Power Off", self._power_off, "danger"
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._button(
            preview, "Apply to Keyboard", self._apply_solid, "primary", fill="x", pady=(7, 0)
        )

        tune_outer, tune = self._card(left, fill="x", pady=(10, 0))
        self._card_title(tune, "Fine tune")
        self.r_slider = LabeledSlider(
            tune, "Red", 0, 255, self._solid_rgb[0], self._on_rgb_slider, label_width=8
        )
        self.r_slider.pack(fill="x", pady=1)
        self.g_slider = LabeledSlider(
            tune, "Green", 0, 255, self._solid_rgb[1], self._on_rgb_slider, label_width=8
        )
        self.g_slider.pack(fill="x", pady=1)
        self.b_slider = LabeledSlider(
            tune, "Blue", 0, 255, self._solid_rgb[2], self._on_rgb_slider, label_width=8
        )
        self.b_slider.pack(fill="x", pady=1)

        hex_row = tk.Frame(tune, bg=CARD)
        hex_row.pack(fill="x", pady=(7, 0))
        tk.Label(
            hex_row, text="Hex", bg=CARD, fg=MUTED, font=(FONT, 9), width=8, anchor="w"
        ).pack(side="left")
        self.hex_var = tk.StringVar(value=hexc(self._solid_rgb))
        self.hex_entry = tk.Entry(
            hex_row,
            textvariable=self.hex_var,
            width=10,
            bg=BG_ALT,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT_MONO, 11),
        )
        self.hex_entry.pack(side="left", ipady=4, padx=(4, 6))
        self.hex_entry.bind("<Return>", lambda _e: self._hex_apply())
        self._button(hex_row, "Set", self._hex_apply, "secondary").pack(side="left")
        self.hex_error = tk.Label(
            tune, text="", bg=CARD, fg=DANGER, font=(FONT, 8), anchor="w"
        )
        self.hex_error.pack(fill="x")

        self.solid_brightness = LabeledSlider(
            tune,
            "Brightness",
            0,
            100,
            self.settings.brightness,
            self._on_brightness,
            suffix="%",
            label_width=8,
        )
        self.solid_brightness.pack(fill="x", pady=(2, 0))

        presets_outer, presets = self._card(right, fill="x")
        self._card_title(presets, "Presets")
        self.apply_preset_var = tk.BooleanVar(value=True)
        self._check(
            presets,
            "Apply immediately when clicked",
            self.apply_preset_var,
        ).pack(fill="x", pady=(0, 6))

        grid = tk.Frame(presets, bg=CARD)
        grid.pack(fill="x")
        for col in range(6):
            grid.grid_columnconfigure(col, weight=1)
        for index, (name, rgb) in enumerate(PRESETS):
            swatch = tk.Button(
                grid,
                bg=hexc(rgb),
                activebackground=hexc(rgb),
                relief="flat",
                bd=0,
                width=5,
                height=2,
                highlightthickness=1,
                highlightbackground=BORDER,
                cursor="hand2",
                command=lambda c=rgb: self._preset_clicked(c),
            )
            swatch.grid(
                row=index // 6, column=index % 6, sticky="nsew", padx=3, pady=3
            )
            Tooltip(swatch, name)

        theme_outer, theme = self._card(right, fill="x", pady=(12, 0))
        self._card_title(theme, "Wallpaper & theme")
        self._button(
            theme,
            "Match Wallpaper / Theme",
            self._match_wallpaper_clicked,
            "secondary",
            fill="x",
        )
        self.wallpaper_follow_var = tk.BooleanVar(
            value=bool(getattr(self.settings, "wallpaper_follow", False))
        )
        self._check(
            theme,
            "Follow wallpaper / theme changes (slideshows too)",
            self.wallpaper_follow_var,
            self._on_wallpaper_follow_toggle,
        ).pack(fill="x", pady=(7, 0))
        self.theme_status_label = tk.Label(
            theme,
            text=(
                f"Following the wallpaper (checks every {int(THEME_POLL_SECONDS)} s)."
                if self.wallpaper_follow_var.get()
                else _THEME_HINT
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=270,
        )
        self.theme_status_label.pack(fill="x", pady=(5, 0))

        info_outer, info = self._card(right, fill="x", pady=(12, 0))
        self._card_title(info, "Your keyboard")
        self.solid_kb_info = tk.Label(
            info,
            text="Detecting…",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 9),
            justify="left",
            anchor="w",
            wraplength=270,
        )
        self.solid_kb_info.pack(fill="x")
        self.solid_engine_info = tk.Label(
            info,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=270,
        )
        self.solid_engine_info.pack(fill="x", pady=(5, 0))

        note_outer, note = self._card(right, fill="x", pady=(12, 0))
        tk.Label(
            note,
            text="WHY THREE ZONES?" if ZONE_EDITION else "WHY SINGLE-ZONE?",
            bg=CARD,
            fg=DIM,
            font=(FONT_SEMI, 8),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            note,
            text=(
                "Supported CLEVO 3-zone keyboards have three independent lighting "
                "zones: left, centre and right. They are not per-key keyboards. "
                "Use the 3-Zone Colours page or the 3-Zone effects to show a "
                "gradient across the keyboard."
                if ZONE_EDITION
                else "This Acer Aspire A715 uses a CLEVO keyboard with one lighting zone. "
                "Every key shares the same colour, so per-key effects are not possible "
                "in hardware. The app still gives you smooth fades, audio sync and screen sync."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            wraplength=270,
        ).pack(fill="x", pady=(4, 0))

    def _draw_solid_preview(self) -> None:
        canvas = getattr(self, "solid_canvas", None)
        if canvas is None:
            return
        rgb = tuple(self._solid_rgb)  # type: ignore[assignment]
        brightness = self.settings.brightness / 100.0
        shown = tuple(int(c * brightness) for c in rgb)
        hex_text = hexc(rgb).upper()
        canvas.delete("all")
        canvas.configure(bg=CARD)
        # Soft glow behind the colour orb.
        canvas.create_oval(
            24, 20, 148, 144, fill=hexc(blend(shown, (26, 31, 42), 0.72)), outline=""
        )
        canvas.create_oval(
            46, 42, 126, 122, fill=hexc(shown), outline=hexc(lighten(shown, 0.35)), width=2
        )
        canvas.create_text(
            166, 40, text=hex_text, anchor="w", fill=TEXT, font=(FONT_SEMI, 22)
        )
        canvas.create_text(
            166, 72,
            text="SOLID COLOUR",
            anchor="w",
            fill=ACCENT,
            font=(FONT_SEMI, 9),
        )
        canvas.create_text(
            166, 92,
            text=(
                f"Brightness {self.settings.brightness}%  ·  3 zones"
                if ZONE_EDITION
                else f"Brightness {self.settings.brightness}%  ·  single zone"
            ),
            anchor="w",
            fill=MUTED,
            font=(FONT, 9),
        )
        # Keyboard illustration.
        key_w, key_h, gap = 20, 13, 4
        start_x, start_y = 28, 145
        for row in range(2):
            for col in range(13):
                x = start_x + col * (key_w + gap)
                y = start_y + row * (key_h + gap)
                canvas.create_rectangle(
                    x, y, x + key_w, y + key_h,
                    fill=hexc(shown), outline=hexc(darken(shown, 0.35)),
                )
        canvas.create_rectangle(
            100, 181, 320, 192,
            fill=hexc(shown), outline=hexc(darken(shown, 0.35)),
        )

    def _set_solid_rgb(self, rgb: tuple[int, int, int] | list[int]) -> None:
        self._solid_rgb = [max(0, min(255, int(v))) for v in rgb[:3]]
        self._syncing_rgb = True
        try:
            self.r_slider.set(self._solid_rgb[0])
            self.g_slider.set(self._solid_rgb[1])
            self.b_slider.set(self._solid_rgb[2])
        finally:
            self._syncing_rgb = False
        self.hex_var.set(hexc(self._solid_rgb))
        self.hex_error.configure(text="")
        self._draw_solid_preview()

    def _refresh_solid_ui(self) -> None:
        self._syncing_rgb = True
        try:
            self.r_slider.set(self._solid_rgb[0])
            self.g_slider.set(self._solid_rgb[1])
            self.b_slider.set(self._solid_rgb[2])
        finally:
            self._syncing_rgb = False
        self.hex_var.set(hexc(self._solid_rgb))
        self._draw_solid_preview()

    def _on_rgb_slider(self, _value: int) -> None:
        if self._syncing_rgb:
            return
        self._solid_rgb = [self.r_slider.get(), self.g_slider.get(), self.b_slider.get()]
        self.hex_var.set(hexc(self._solid_rgb))
        self.hex_error.configure(text="")
        self._draw_solid_preview()

    def _hex_apply(self) -> None:
        rgb = parse_hex(self.hex_var.get())
        if rgb is None:
            self.hex_error.configure(text="Enter a hex colour like #00A8FF")
            return
        self.hex_error.configure(text="")
        self._set_solid_rgb(rgb)
        if self.apply_preset_var.get():
            self._apply_solid()

    def _preset_clicked(self, rgb: tuple[int, int, int]) -> None:
        self._set_solid_rgb(rgb)
        if self.apply_preset_var.get():
            self._apply_solid()

    # ------------------------------------------------------------------
    # Wallpaper / theme colour match
    # ------------------------------------------------------------------
    def _describe_theme(self, result: ThemeColour, following: bool) -> str:
        prefix = "Following" if following else "Matched"
        return f"{prefix} · {result.label} · {result.hex}"

    def _set_theme_status(self, text: str, color: str = MUTED) -> None:
        label = getattr(self, "theme_status_label", None)
        if label is None:
            return
        try:
            label.configure(text=text, fg=color)
        except tk.TclError:
            pass

    def _match_wallpaper_clicked(self) -> None:
        # Automatic accent colour keeps the Windows theme in step with the
        # wallpaper, so the theme, wallpaper and keyboard all share a colour.
        auto_accent = enable_auto_accent_colour()
        result = detect_theme_colour(force=True)
        self._theme_signature = result.signature
        self._theme_last_result = result
        self._set_solid_rgb(result.rgb)
        following = bool(self.wallpaper_follow_var.get())
        if self.apply_preset_var.get():
            self._apply_solid()
        self._set_theme_status(self._describe_theme(result, following), SUCCESS)
        self._set_status(
            f"Solid · {result.label} {result.hex}", SUCCESS
        )
        if not auto_accent:
            log.info("Automatic accent colour could not be enabled; matched %s", result.hex)
        self._schedule_save()

    def _on_wallpaper_follow_toggle(self) -> None:
        enabled = bool(self.wallpaper_follow_var.get())
        self.settings.wallpaper_follow = enabled
        self._schedule_save()
        if enabled:
            enable_auto_accent_colour()
            self._theme_signature = ""
            self._check_theme_follow(force=True)
            if self._theme_last_result is not None:
                self._set_theme_status(
                    self._describe_theme(self._theme_last_result, True), SUCCESS
                )
            self._set_status("Following wallpaper / theme changes", ACCENT)
        else:
            if self._theme_last_result is not None:
                self._set_theme_status(
                    self._describe_theme(self._theme_last_result, False), MUTED
                )
            else:
                self._set_theme_status(_THEME_HINT, MUTED)
            self._set_status("Stopped following wallpaper / theme changes", MUTED)

    def _check_theme_follow(self, *, force: bool = False) -> None:
        """Apply the current wallpaper colour while follow mode is enabled."""
        if self._closing or not getattr(self.settings, "wallpaper_follow", False):
            return
        if not force and not self._theme_signature:
            enable_auto_accent_colour()
        try:
            result = detect_theme_colour(force=force)
        except Exception:
            log.debug("Could not read the wallpaper/theme colour", exc_info=True)
            return
        self._theme_last_result = result
        signature_changed = result.signature != self._theme_signature
        self._theme_signature = result.signature
        changed = tuple(result.rgb) != tuple(self._solid_rgb)
        if (force or signature_changed) and changed:
            self.settings.set_rgb(result.rgb)
            self._set_solid_rgb(result.rgb)
            mode = str(self.effects.snapshot().get("mode", ""))
            if mode == "solid":
                self._start_solid(result.rgb, announce=False)
            else:
                self._schedule_save()
            log.info(
                "Wallpaper/theme colour changed: %s %s", result.label, result.hex
            )
        if changed or signature_changed:
            self._set_theme_status(
                self._describe_theme(result, True), SUCCESS if changed else MUTED
            )

    def _pick_colour(self) -> None:
        result = colorchooser.askcolor(
            color=hexc(self._solid_rgb), parent=self.root, title="Pick a keyboard colour"
        )
        if result and result[0]:
            rgb = tuple(int(c) for c in result[0])
            self._set_solid_rgb(rgb)
            self._apply_solid()

    def _on_brightness(self, value: int) -> None:
        if self._syncing_brightness:
            return
        self._syncing_brightness = True
        try:
            if hasattr(self, "solid_brightness"):
                self.solid_brightness.set(value)
            if hasattr(self, "effects_brightness"):
                self.effects_brightness.set(value)
        finally:
            self._syncing_brightness = False
        self.settings.brightness = max(0, min(100, int(value)))
        self.effects.set_brightness(value)
        self._draw_solid_preview()
        self._schedule_save()

    def _on_speed(self, value: int) -> None:
        self.settings.speed = max(10, min(300, int(value)))
        self.effects.set_speed(value)
        self._schedule_save()

    def _random_colour(self) -> None:
        import random

        _name, rgb = random.choice(PRESETS)
        self._set_solid_rgb(rgb)
        self.settings.set_rgb(rgb)
        self.effects.refresh()
        self._schedule_save()

    # ------------------------------------------------------------------
    # 3-zone colour page
    # ------------------------------------------------------------------
    def _build_zones_page(self) -> None:
        page = self._new_page("zones")
        self._page_header(
            page,
            "3-Zone Colours",
            "Set the left, centre and right lighting zones independently. "
            "Supported CLEVO keyboards have three zones, not per-key RGB.",
        )
        scroll = ScrollFrame(page, bg=BG)
        scroll.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        inner = scroll.inner

        note_outer, note = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            note,
            "How this works",
            "Each zone is controlled by a separate CLEVO SetKBLED command. "
            "The three colours are sent as one short sequence per frame, so "
            "audio, screen and animated effects stay smooth.",
        )
        self.zones_hw_note = tk.Label(
            note,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        )
        self.zones_hw_note.pack(fill="x", pady=(0, 2))

        self._check(
            note,
            "Apply immediately when a colour changes",
            self._zone_apply_var,
        ).pack(fill="x", pady=(4, 0))

        cards = tk.Frame(inner, bg=BG)
        cards.pack(fill="x")
        for index, label in enumerate(ZONE_LABELS):
            cards.grid_columnconfigure(index, weight=1)
            outer, card = self._card_grid(cards, 0, index, sticky="nsew", padx=4)
            self._card_title(card, f"{label} zone")
            canvas = tk.Canvas(
                card,
                width=210,
                height=92,
                bg=CARD,
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            )
            canvas.pack(fill="x", pady=(0, 7))
            canvas.bind("<Button-1>", lambda _e, i=index: self._pick_zone_colour(i))
            self._zone_canvases.append(canvas)

            self._button(
                card,
                "Pick colour…",
                lambda i=index: self._pick_zone_colour(i),
                "secondary",
                fill="x",
            )

            hex_row = tk.Frame(card, bg=CARD)
            hex_row.pack(fill="x", pady=(7, 0))
            variable = tk.StringVar(value=hexc(self._zone_rgb[index]))
            self._zone_hex_vars.append(variable)
            entry = tk.Entry(
                hex_row,
                textvariable=variable,
                width=10,
                bg=BG_ALT,
                fg=TEXT,
                insertbackground=TEXT,
                relief="flat",
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=ACCENT,
                font=(FONT_MONO, 10),
            )
            entry.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 4))
            entry.bind("<Return>", lambda _e, i=index: self._zone_hex_apply(i))
            self._zone_hex_entries.append(entry)
            self._button(
                hex_row,
                "Set",
                lambda i=index: self._zone_hex_apply(i),
                "ghost",
            ).pack(side="left")

            presets = tk.Frame(card, bg=CARD)
            presets.pack(fill="x", pady=(8, 0))
            for col in range(6):
                presets.grid_columnconfigure(col, weight=1)
            quick = [
                ("Red", (255, 0, 0)),
                ("Orange", (255, 96, 0)),
                ("Gold", (255, 196, 0)),
                ("Green", (0, 255, 64)),
                ("Cyan", (0, 224, 255)),
                ("Blue", (0, 0, 255)),
                ("Violet", (168, 0, 255)),
                ("Sakura", (255, 110, 168)),
                ("White", (255, 255, 255)),
                ("Warm white", (255, 214, 170)),
                ("Forest", (24, 160, 88)),
                ("Off", (0, 0, 0)),
            ]
            for preset_index, (name, rgb) in enumerate(quick):
                swatch = tk.Button(
                    presets,
                    bg=hexc(rgb),
                    activebackground=hexc(rgb),
                    relief="flat",
                    bd=0,
                    height=1,
                    highlightthickness=1,
                    highlightbackground=BORDER,
                    cursor="hand2",
                    command=lambda i=index, c=rgb: self._set_zone_rgb(i, c, apply=True),
                )
                swatch.grid(
                    row=preset_index // 6,
                    column=preset_index % 6,
                    sticky="nsew",
                    padx=2,
                    pady=2,
                )
                Tooltip(swatch, name)

        actions = tk.Frame(inner, bg=BG)
        actions.pack(fill="x", pady=(12, 0))
        self._button(
            actions, "Apply 3-Zone Colours", self._apply_zones, "primary"
        ).pack(side="left")
        self._button(
            actions, "Try 3-Zone Rainbow", lambda: self._start_effect("zone_rainbow"), "secondary"
        ).pack(side="left", padx=(7, 0))
        self._button(
            actions,
            "Reset to red / green / blue",
            self._reset_zones,
            "ghost",
        ).pack(side="right")

        self._draw_zone_previews()

    def _draw_zone_previews(self) -> None:
        for index, canvas in enumerate(self._zone_canvases):
            if index >= len(self._zone_rgb):
                continue
            colour = tuple(self._zone_rgb[index])
            canvas.delete("all")
            canvas.create_rectangle(0, 0, 220, 100, fill=hexc(colour), outline="")
            # A small dark footer keeps the zone name readable even on white.
            canvas.create_rectangle(0, 66, 220, 100, fill="#10141b", outline="")
            canvas.create_text(
                9,
                82,
                text=ZONE_LABELS[index].upper(),
                fill=hexc(colour),
                anchor="w",
                font=(FONT_SEMI, 9),
            )

    def _set_zone_rgb(
        self,
        index: int,
        rgb: tuple[int, int, int] | list[int],
        apply: bool = False,
    ) -> None:
        if not 0 <= index < 3:
            return
        self._zone_rgb[index] = [
            max(0, min(255, int(channel))) for channel in rgb[:3]
        ]
        if index < len(self._zone_hex_vars):
            self._zone_hex_vars[index].set(hexc(self._zone_rgb[index]))
        self.settings.set_zones(self._zone_rgb)
        self._draw_zone_previews()
        self._schedule_save()
        if apply and self._zone_apply_var.get():
            self._apply_zones()

    def _zone_hex_apply(self, index: int) -> None:
        if not 0 <= index < len(self._zone_hex_vars):
            return
        rgb = parse_hex(self._zone_hex_vars[index].get())
        if rgb is None:
            messagebox.showwarning(
                "Hex colour",
                "Enter a colour as RRGGBB or #RRGGBB.",
                parent=self.root,
            )
            self._zone_hex_vars[index].set(hexc(self._zone_rgb[index]))
            return
        self._set_zone_rgb(index, rgb, apply=True)

    def _pick_zone_colour(self, index: int) -> None:
        rgb = colorchooser.askcolor(
            color=hexc(self._zone_rgb[index]),
            parent=self.root,
            title=f"Pick the {ZONE_LABELS[index].lower()} zone colour",
        )
        if rgb and rgb[0]:
            self._set_zone_rgb(
                index, tuple(int(channel) for channel in rgb[0]), apply=True
            )

    def _reset_zones(self) -> None:
        defaults = [(255, 0, 0), (0, 255, 64), (0, 0, 255)]
        for index, rgb in enumerate(defaults):
            self._set_zone_rgb(index, rgb)
        self._apply_zones()

    def _apply_zones(self) -> None:
        self._start_zones(self._zone_rgb, announce=True)

    # ------------------------------------------------------------------
    # Effects page
    # ------------------------------------------------------------------
    def _build_effects_page(self) -> None:
        page = self._new_page("effects")
        self._page_header(
            page,
            "Effects",
            (
                "Smooth effects rendered in Python. The 3-Zone section drives left, "
                "centre and right independently; other effects use one colour."
                if ZONE_EDITION
                else "Smooth, hardware-driven effects rendered in Python. The base colour is used by most effects."
            ),
        )
        scroll = ScrollFrame(page, bg=BG)
        scroll.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        inner = scroll.inner

        now_outer, now = self._card(inner, fill="x", pady=(0, 10))
        row = tk.Frame(now, bg=CARD)
        row.pack(fill="x")
        self.now_canvas = tk.Canvas(
            row, width=90, height=54, bg=CARD, highlightthickness=0, bd=0
        )
        self.now_rect = self.now_canvas.create_rectangle(
            1, 1, 89, 53, fill="#000000", outline=BORDER
        )
        self.now_canvas.pack(side="left")
        now_text = tk.Frame(row, bg=CARD)
        now_text.pack(side="left", padx=12)
        self.now_title = tk.Label(
            now_text, text="Nothing running", bg=CARD, fg=TEXT, font=(FONT_SEMI, 12), anchor="w"
        )
        self.now_title.pack(anchor="w")
        self.now_sub = tk.Label(
            now_text,
            text="Pick an effect below to start.",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        )
        self.now_sub.pack(anchor="w", pady=(2, 0))
        self._button(row, "Stop", self._stop_all, "secondary").pack(side="right", padx=(8, 0))

        grouped: dict[str, list[dict]] = {}
        catalogue = list(EFFECTS)
        if ZONE_EDITION:
            catalogue += ZONE_EFFECTS
        for effect in catalogue:
            grouped.setdefault(effect["category"], []).append(effect)
        for category, items in grouped.items():
            tk.Label(
                inner,
                text=category.upper(),
                bg=BG,
                fg=DIM,
                font=(FONT_SEMI, 8),
                anchor="w",
            ).pack(fill="x", pady=(8, 3))
            grid = tk.Frame(inner, bg=BG)
            grid.pack(fill="x")
            for col in range(4):
                grid.grid_columnconfigure(col, weight=1)
            for index, effect in enumerate(items):
                icon = effect_icon(effect["id"])
                label = f"{icon}  {effect['label']}" if icon else effect["label"]
                desc = effect["desc"]
                button = tk.Button(
                    grid,
                    text=f"{label}\n{desc}",
                    anchor="w",
                    justify="left",
                    wraplength=165,
                    bg=CARD,
                    fg=TEXT,
                    activebackground=CARD_HOVER,
                    activeforeground=TEXT,
                    relief="flat",
                    bd=0,
                    padx=9,
                    pady=7,
                    font=(FONT, 9),
                    highlightthickness=1,
                    highlightbackground=BORDER,
                    cursor="hand2",
                    command=lambda eid=effect["id"]: self._start_effect(eid),
                )
                button.grid(
                    row=index // 4, column=index % 4, sticky="nsew", padx=3, pady=3
                )
                self.effect_buttons[effect["id"]] = button
                Tooltip(button, desc)

        settings_outer, settings_inner = self._card(inner, fill="x", pady=(12, 0))
        self._card_title(
            settings_inner,
            "Effect settings",
            "Speed and brightness apply live to every effect.",
        )
        self.effects_speed = LabeledSlider(
            settings_inner,
            "Speed",
            10,
            300,
            self.settings.speed,
            self._on_speed,
        )
        self.effects_speed.pack(fill="x", pady=1)
        self.effects_brightness = LabeledSlider(
            settings_inner,
            "Brightness",
            0,
            100,
            self.settings.brightness,
            self._on_brightness,
            suffix="%",
        )
        self.effects_brightness.pack(fill="x", pady=1)
        tk.Label(
            settings_inner,
            text="Typing reaction",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        ).pack(fill="x", pady=(8, 3))
        self._typing_mode_controls(settings_inner)
        row = tk.Frame(settings_inner, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        self._button(
            row, "Random base colour", self._random_colour, "secondary"
        ).pack(side="left")
        self._button(row, "Stop", self._stop_all, "danger").pack(side="right")

    def _highlight_effect(self, effect_id: str | None) -> None:
        if effect_id == self._active_effect_ui:
            return
        if self._active_effect_ui:
            previous = self.effect_buttons.get(self._active_effect_ui)
            if previous is not None:
                previous.configure(highlightbackground=BORDER, highlightthickness=1)
        self._active_effect_ui = effect_id
        if effect_id:
            current = self.effect_buttons.get(effect_id)
            if current is not None:
                current.configure(highlightbackground=ACCENT, highlightthickness=2)

    # ------------------------------------------------------------------
    # Audio sync page
    # ------------------------------------------------------------------
    def _build_audio_page(self) -> None:
        page = self._new_page("audio")
        self._page_header(
            page,
            "Audio Sync",
            "WASAPI loopback captures the active output, so it works with laptop speakers, wired headphones and Bluetooth A2DP.",
        )
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=2)
        body.grid_columnconfigure(1, weight=3)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        source_outer, source = self._card(left, fill="x")
        self._card_title(
            source,
            "Audio source",
            "Pick the output device you want the keyboard to follow.",
        )
        tk.Label(
            source, text="Output device", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w"
        ).pack(fill="x")
        self.audio_device_var = tk.StringVar()
        self.audio_combo = self._combo(
            source, [], self.audio_device_var, self._on_audio_device_changed, width=38
        )
        self.audio_combo.pack(fill="x", pady=(4, 4))
        self.audio_device_detail = tk.Label(
            source,
            text="",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=290,
        )
        self.audio_device_detail.pack(fill="x", pady=(0, 8))

        row = tk.Frame(source, bg=CARD)
        row.pack(fill="x")
        self._button(row, "Start audio sync", self._start_audio, "primary").pack(
            side="left", fill="x", expand=True, padx=(0, 4)
        )
        self._button(row, "Stop", self._stop_all, "secondary").pack(
            side="left", fill="x", expand=True, padx=(4, 0)
        )
        self._button(
            source, "Refresh device list", lambda: self._refresh_audio_devices(), "ghost",
            fill="x", pady=(6, 0)
        )

        self.audio_status_label = tk.Label(
            source,
            text="Stopped",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=290,
        )
        self.audio_status_label.pack(fill="x", pady=(8, 0))
        self.audio_warning_label = tk.Label(
            source,
            text="",
            bg=CARD,
            fg=WARNING,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=290,
        )
        self.audio_warning_label.pack(fill="x", pady=(3, 0))

        note_outer, note = self._card(left, fill="x", pady=(12, 0))
        tk.Label(
            note,
            text="HOW IT WORKS",
            bg=CARD,
            fg=DIM,
            font=(FONT_SEMI, 8),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            note,
            text=(
                "WASAPI loopback records what Windows is playing, not a microphone. "
                "No Stereo Mix or VB-Cable is needed. For Bluetooth headphones, keep "
                "them in Stereo (A2DP) mode; Hands-Free mode has low quality and can "
                "add delay. Capture follows the default output automatically when "
                "“System audio (default output)” is selected."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            wraplength=290,
        ).pack(fill="x", pady=(4, 0))

        analysis_outer, analysis = self._card(right, fill="both", expand=True)
        self._card_title(
            analysis,
            "Style & analysis",
            "Adaptive maps bass, mids and highs to colour families, shifts the colour shade "
            "with timbre, and reserves 0→4, 4→3→2→1→4 and white clicks for rare accents.",
        )
        tk.Label(
            analysis, text="Style", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w"
        ).pack(fill="x")
        self.audio_style_var = tk.StringVar()
        styles = _visible_audio_styles()
        self._audio_style_map = {label: key for key, label, _desc in styles}
        self.audio_style_combo = self._combo(
            analysis,
            [label for _key, label, _desc in styles],
            self.audio_style_var,
            self._on_audio_style_changed,
            width=38,
        )
        self.audio_style_combo.pack(fill="x", pady=(4, 4))
        self.audio_style_desc = tk.Label(
            analysis,
            text="",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=400,
        )
        self.audio_style_desc.pack(fill="x", pady=(0, 8))

        self.audio_sensitivity = LabeledSlider(
            analysis,
            "Sensitivity",
            10,
            300,
            self.settings.audio_sensitivity,
            self._on_audio_sensitivity,
        )
        self.audio_sensitivity.pack(fill="x", pady=1)
        self.audio_gate = LabeledSlider(
            analysis,
            "Noise gate",
            0,
            50,
            self.settings.audio_noise_gate,
            self._on_noise_gate,
        )
        self.audio_gate.pack(fill="x", pady=1)
        self.audio_beat_threshold = LabeledSlider(
            analysis,
            "Beat threshold",
            0,
            100,
            self.settings.audio_beat_threshold,
            self._on_beat_threshold,
            suffix="%",
        )
        self.audio_beat_threshold.pack(fill="x", pady=1)

        checks = tk.Frame(analysis, bg=CARD)
        checks.pack(fill="x", pady=(7, 0))
        self.beat_flash_var = tk.BooleanVar(value=self.settings.audio_beat_flash)
        self.silence_off_var = tk.BooleanVar(value=self.settings.audio_silence_off)
        self.silence_heartbeat_var = tk.BooleanVar(value=self.settings.audio_silence_heartbeat)
        self._check(
            checks, "Beat pop (combine with style)", self.beat_flash_var, self._audio_checks_changed
        ).pack(fill="x")
        self._check(
            checks, "Turn off when the music is silent", self.silence_off_var,
            self._audio_checks_changed
        ).pack(fill="x")
        self._check(
            checks, "Heartbeat after 5 s of silence", self.silence_heartbeat_var,
            self._audio_checks_changed
        ).pack(fill="x")

        tk.Frame(analysis, bg=BORDER, height=1).pack(fill="x", pady=(9, 8))
        tk.Label(
            analysis, text="LIVE ANALYSIS", bg=CARD, fg=DIM, font=(FONT_SEMI, 8), anchor="w"
        ).pack(fill="x", pady=(0, 3))
        self.level_meter = BarMeter(analysis, "Level", ACCENT)
        self.level_meter.pack(fill="x", pady=1)
        self.bass_meter = BarMeter(analysis, "Bass", "#ff7a59")
        self.bass_meter.pack(fill="x", pady=1)
        self.mid_meter = BarMeter(analysis, "Mid", "#ffd166")
        self.mid_meter.pack(fill="x", pady=1)
        self.high_meter = BarMeter(analysis, "High", "#6fe3ff")
        self.high_meter.pack(fill="x", pady=1)

        beat_row = tk.Frame(analysis, bg=CARD)
        beat_row.pack(fill="x", pady=(8, 0))
        tk.Label(
            beat_row, text="Beat", bg=CARD, fg=MUTED, font=(FONT, 9), width=7, anchor="w"
        ).pack(side="left")
        self.beat_dot = tk.Label(
            beat_row, text="●", bg=CARD, fg=DIM, font=(FONT, 14)
        )
        self.beat_dot.pack(side="left", padx=(4, 8))
        self.audio_level_text = tk.Label(
            beat_row, text="Level 0%", bg=CARD, fg=MUTED, font=(FONT, 8)
        )
        self.audio_level_text.pack(side="left")
        self.audio_capture_status = tk.Label(
            analysis,
            text="Audio capture stopped",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=400,
        )
        self.audio_capture_status.pack(fill="x", pady=(5, 0))

        # Restore the saved style label.
        for key, label, desc in _visible_audio_styles():
            if key == self.settings.audio_style:
                self.audio_style_var.set(label)
                self.audio_style_desc.configure(text=desc)
                break
        else:
            first = AUDIO_STYLES[0]
            self.audio_style_var.set(first[1])
            self.audio_style_desc.configure(text=first[2])

    def _refresh_audio_devices(self, initial: bool = False) -> None:
        previous = ""
        try:
            previous = self.audio_device_var.get()
        except Exception:
            pass
        try:
            devices = self.audio.list_devices()
        except Exception as exc:
            log.warning("Could not list audio devices: %s", exc)
            devices = []
        labels: list[str] = []
        mapping: dict[str, str] = {}
        for index, device in enumerate(devices):
            label = device.name
            if label in mapping:
                label = f"{label} ({index + 1})"
            labels.append(label)
            mapping[label] = device.id
        self._audio_devices = devices
        self._audio_device_labels = labels
        self._audio_device_map = mapping
        if hasattr(self, "audio_combo"):
            self.audio_combo.configure(values=labels)
        selected = ""
        for label, device_id in mapping.items():
            if device_id == self.settings.audio_device:
                selected = label
                break
        if not selected and previous in mapping:
            selected = previous
        if not selected and labels:
            selected = labels[0]
            self.settings.audio_device = mapping[selected]
        if hasattr(self, "audio_device_var"):
            self.audio_device_var.set(selected)
        self._update_audio_device_detail()

    def _update_audio_device_detail(self) -> None:
        label = ""
        try:
            label = self.audio_device_var.get()
        except Exception:
            pass
        device_id = self._audio_device_map.get(label, "")
        detail = ""
        for device in self._audio_devices:
            if device.id == device_id:
                detail = device.detail
                break
        if device_id == "default":
            detail = "Follows the default output automatically — speakers, headphones or Bluetooth."
        if hasattr(self, "audio_device_detail"):
            self.audio_device_detail.configure(text=detail)

    def _on_audio_device_changed(self) -> None:
        label = self.audio_device_var.get()
        device_id = self._audio_device_map.get(label)
        if not device_id:
            return
        self.settings.audio_device = device_id
        self._update_audio_device_detail()
        self._schedule_save()
        try:
            running = self.effects.snapshot().get("mode") == "audio"
        except Exception:
            running = False
        if running:
            self._start_audio(announce=False)

    def _on_audio_style_changed(self) -> None:
        label = self.audio_style_var.get()
        style = self._audio_style_map.get(label)
        if not style:
            return
        self.settings.audio_style = style
        for key, _label, desc in _visible_audio_styles():
            if key == style:
                self.audio_style_desc.configure(text=desc)
                break
        self._schedule_save()

    def _on_audio_sensitivity(self, value: int) -> None:
        self.settings.audio_sensitivity = max(10, min(300, int(value)))
        self._schedule_save()

    def _on_noise_gate(self, value: int) -> None:
        self.settings.audio_noise_gate = max(0, min(50, int(value)))
        self.audio.set_noise_gate(value)
        self._schedule_save()

    def _on_beat_threshold(self, value: int) -> None:
        self.settings.audio_beat_threshold = max(0, min(100, int(value)))
        self.audio.set_beat_threshold(value)
        self._schedule_save()

    def _audio_checks_changed(self) -> None:
        self.settings.audio_beat_flash = bool(self.beat_flash_var.get())
        self.settings.audio_silence_off = bool(self.silence_off_var.get())
        self.settings.audio_silence_heartbeat = bool(self.silence_heartbeat_var.get())
        self._schedule_save()

    # ------------------------------------------------------------------
    # Screen sync page
    # ------------------------------------------------------------------
    def _build_screen_page(self) -> None:
        page = self._new_page("screen")
        self._page_header(
            page,
            "Screen Sync",
            "Match the keyboard to the most eye-catching colour on screen. A large "
            "bright colour wins; if there is none, the largest muted object is used "
            "(for example an olive jacket in a white room). Tiny logos are ignored. "
            "No averaging or colour blending. A nearly black, black/white scene "
            "uses the dark-scene rule: complete black turns the LEDs off, and tiny "
            "white text uses level 1.",
        )
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=2)
        body.grid_columnconfigure(1, weight=3)

        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        settings_outer, settings_inner = self._card(left, fill="x")
        self._card_title(
            settings_inner,
            "Screen capture",
            "Choose a monitor and how its colours are sampled.",
        )
        tk.Label(
            settings_inner, text="Monitor", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w"
        ).pack(fill="x")
        self.monitor_var = tk.StringVar()
        self.monitor_combo = self._combo(
            settings_inner, [], self.monitor_var, self._on_monitor_changed, width=34
        )
        self.monitor_combo.pack(fill="x", pady=(4, 7))
        tk.Label(
            settings_inner, text="Mode", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w"
        ).pack(fill="x")
        modes = _visible_screen_modes()
        self._screen_mode_map = {label: key for key, label, _desc in modes}
        self.screen_mode_var = tk.StringVar()
        self.screen_mode_combo = self._combo(
            settings_inner,
            [label for _key, label, _desc in modes],
            self.screen_mode_var,
            self._on_screen_mode_changed,
            width=34,
        )
        self.screen_mode_combo.pack(fill="x", pady=(4, 4))
        self.screen_mode_desc = tk.Label(
            settings_inner,
            text="",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=290,
        )
        self.screen_mode_desc.pack(fill="x", pady=(0, 5))

        self.screen_nearest_var = tk.BooleanVar(
            value=self.settings.screen_colour_mode == "nearest"
        )
        self._check(
            settings_inner,
            "Closest keyboard colour (recommended)",
            self.screen_nearest_var,
            self._on_screen_colour_mode,
        ).pack(fill="x")
        tk.Label(
            settings_inner,
            text="Pink/magenta becomes Hot Pink #ff2080; muted clothing colours "
                 "become a clean preset (olive); muddy/dark colours keep sampled "
                 "brightness. Uncheck to send exact sampled RGB.",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=290,
        ).pack(fill="x", pady=(1, 6))

        self.screen_fps = LabeledSlider(
            settings_inner, "FPS", 5, 30, self.settings.screen_fps,
            self._on_screen_slider
        )
        self.screen_fps.pack(fill="x", pady=1)
        self.screen_saturation = LabeledSlider(
            settings_inner, "Saturation", 50, 250, self.settings.screen_saturation,
            self._on_screen_slider, suffix="%"
        )
        self.screen_saturation.pack(fill="x", pady=1)
        self.screen_smoothing = LabeledSlider(
            settings_inner, "Transition (0 = exact)", 0, 95, self.settings.screen_smoothing,
            self._on_screen_slider, suffix="%"
        )
        self.screen_smoothing.pack(fill="x", pady=1)
        self.screen_scale = LabeledSlider(
            settings_inner, "Brightness (normal 3–4)", 75, 100, self.settings.screen_scale,
            self._on_screen_slider, suffix="%"
        )
        self.screen_scale.pack(fill="x", pady=1)
        tk.Label(
            settings_inner,
            text="Nearly black, black/white scenes use levels 0–3 automatically; "
                 "complete black is level 0.",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=290,
        ).pack(fill="x", pady=(1, 6))

        row = tk.Frame(settings_inner, bg=CARD)
        row.pack(fill="x", pady=(9, 0))
        self._button(row, "Start screen sync", self._start_screen, "primary").pack(
            side="left", fill="x", expand=True, padx=(0, 4)
        )
        self._button(row, "Stop", self._stop_all, "secondary").pack(
            side="left", fill="x", expand=True, padx=(4, 0)
        )
        self._button(
            settings_inner, "Refresh monitor list", lambda: self._refresh_monitors(), "ghost",
            fill="x", pady=(6, 0)
        )
        self.screen_status_label = tk.Label(
            settings_inner,
            text="Stopped",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=290,
        )
        self.screen_status_label.pack(fill="x", pady=(8, 0))

        preview_outer, preview = self._card(right, fill="both", expand=True)
        self._card_title(
            preview,
            "Live preview",
            "The preview updates with the sampled screen colour.",
        )
        self.screen_canvas = tk.Canvas(
            preview, width=420, height=250, bg=CARD, highlightthickness=0, bd=0
        )
        self.screen_canvas.pack(fill="x", pady=(4, 8))
        self.screen_rect = self.screen_canvas.create_rectangle(
            40, 30, 380, 200, fill="#000000", outline=BORDER, width=2
        )
        self.screen_canvas.create_rectangle(180, 200, 240, 216, fill=BORDER, outline="")
        self.screen_canvas.create_rectangle(150, 216, 270, 224, fill=BORDER, outline="")
        self.screen_canvas.create_text(
            210, 235, text="SAMPLED COLOUR", fill=DIM, font=(FONT_SEMI, 8)
        )
        self.screen_status_big = tk.Label(
            preview,
            text="Screen sync is stopped.",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 10),
            anchor="w",
        )
        self.screen_status_big.pack(fill="x")
        self.screen_detail_label = tk.Label(
            preview,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=420,
        )
        self.screen_detail_label.pack(fill="x", pady=(3, 0))
        tk.Label(
            preview,
            text=(
                "Three screen zones uses the left, centre and right thirds of the "
                "screen independently. The other modes use the most prominent vivid "
                "colour and never blend two screen colours."
                if ZONE_EDITION
                else "This keyboard is single-zone. Screen sync uses the most prominent "
                "vivid colour and never blends two screen colours."
            ),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            wraplength=420,
        ).pack(fill="x", pady=(10, 0))

        for key, label, desc in _visible_screen_modes():
            if key == self.settings.screen_mode:
                self.screen_mode_var.set(label)
                self.screen_mode_desc.configure(text=desc)
                break
        else:
            first = SCREEN_MODES[0]
            self.screen_mode_var.set(first[1])
            self.screen_mode_desc.configure(text=first[2])

    def _refresh_monitors(self, initial: bool = False) -> None:
        previous = ""
        try:
            previous = self.monitor_var.get()
        except Exception:
            pass
        try:
            monitors = self.screen.list_monitors()
        except Exception as exc:
            log.warning("Could not list monitors: %s", exc)
            monitors = []
        labels = [monitor.label for monitor in monitors]
        mapping = {monitor.label: monitor.index for monitor in monitors}
        self._monitors = monitors
        self._monitor_labels = labels
        self._monitor_map = mapping
        if hasattr(self, "monitor_combo"):
            self.monitor_combo.configure(values=labels)
        selected = ""
        for label, index in mapping.items():
            if index == self.settings.screen_monitor:
                selected = label
                break
        if not selected and previous in mapping:
            selected = previous
        if not selected and labels:
            selected = labels[0]
            self.settings.screen_monitor = mapping[selected]
        if hasattr(self, "monitor_var"):
            self.monitor_var.set(selected)

    def _on_monitor_changed(self) -> None:
        index = self._monitor_map.get(self.monitor_var.get())
        if index is None:
            return
        self.settings.screen_monitor = index
        self.screen.update(monitor_index=index)
        self._schedule_save()

    def _on_screen_mode_changed(self) -> None:
        label = self.screen_mode_var.get()
        mode = self._screen_mode_map.get(label)
        if not mode:
            return
        self.settings.screen_mode = mode
        for key, _label, desc in _visible_screen_modes():
            if key == mode:
                self.screen_mode_desc.configure(text=desc)
                break
        self.screen.update(mode=mode)
        self._schedule_save()

    def _on_screen_colour_mode(self) -> None:
        mode = "nearest" if self.screen_nearest_var.get() else "exact"
        self.settings.screen_colour_mode = mode
        self.screen.update(colour_mode=mode)
        self._schedule_save()

    def _on_screen_slider(self, _value: int) -> None:
        self.settings.screen_fps = self.screen_fps.get()
        self.settings.screen_saturation = self.screen_saturation.get()
        self.settings.screen_smoothing = self.screen_smoothing.get()
        self.settings.screen_scale = self.screen_scale.get()
        self.screen.update(
            fps=self.settings.screen_fps,
            saturation=self.settings.screen_saturation,
            smoothing=self.settings.screen_smoothing,
            scale=self.settings.screen_scale,
        )
        self._schedule_save()

    # ------------------------------------------------------------------
    # Devices page
    # ------------------------------------------------------------------
    def _build_devices_page(self) -> None:
        page = self._new_page("devices")
        self._page_header(
            page,
            "Devices",
            "Keyboards, controllers, OpenRGB parts, strips and driver-present "
            "peripherals in one place. Right-click any card to adjust it.",
        )
        toolbar = tk.Frame(page, bg=BG)
        toolbar.pack(fill="x", padx=22, pady=(0, 10))
        self._button(
            toolbar, "+  Add RGB device", self._open_add_device_dialog, "primary"
        ).pack(side="left")
        self._button(
            toolbar, "Rescan devices", self._rescan_devices, "secondary"
        ).pack(side="left", padx=(7, 0))
        self.devices_summary_label = tk.Label(
            toolbar,
            text="",
            bg=BG,
            fg=MUTED,
            font=(FONT, 8),
            anchor="e",
            justify="right",
        )
        self.devices_summary_label.pack(side="right", fill="x", expand=True)

        self.devices_scroll = ScrollFrame(page, bg=BG)
        self.devices_scroll.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        self._refresh_devices_page(force=True)

    def _device_signature(self) -> tuple[Any, ...]:
        info = self.keyboard.info
        direct = self.direct_rgb_sync.status()
        rgb = self.rgb_sync.status()
        ble = self.ble_sync.status()
        discovery = self.device_discovery.status()
        return (
            info.model_name,
            info.keyboard_type,
            info.channel,
            self.keyboard.status().get("mode", "none"),
            bool(self.settings.direct_rgb_sync),
            direct.get("state"),
            direct.get("detail"),
            tuple(device.get("key", "") for device in direct.get("devices", [])),
            int(getattr(self.settings, "direct_rgb_brightness", 100)),
            bool(self.settings.openrgb_sync),
            rgb.get("state"),
            rgb.get("detail"),
            tuple(
                (
                    device.get("identifier", ""),
                    device.get("name", ""),
                    device.get("type", ""),
                    device.get("leds", 0),
                    device.get("zones", 0),
                    bool(device.get("enabled", True)),
                )
                for device in rgb.get("device_list", [])
            ),
            bool(self.settings.ble_strip_sync),
            ble.get("state"),
            ble.get("detail"),
            self.settings.ble_strip_address,
            self.settings.ble_strip_name,
            discovery.get("state"),
            discovery.get("detail"),
            tuple(
                (
                    device.get("key", ""),
                    device.get("name", ""),
                    device.get("kind", ""),
                    device.get("detail", ""),
                )
                for device in discovery.get("devices", [])
            ),
            tuple(self.settings.openrgb_disabled_devices),
            tuple(
                sorted(
                    (key, tuple(sorted(val.items())))
                    for key, val in (
                        getattr(self.settings, "device_calibrations", {}) or {}
                    ).items()
                )
            ),
        )

    def _refresh_devices_page(self, force: bool = False) -> None:
        if self._closing or not hasattr(self, "devices_scroll"):
            return
        try:
            signature = self._device_signature()
        except Exception:
            log.exception("Could not collect device-page state")
            return
        if not force and signature == self._devices_signature_cache:
            return
        self._devices_signature_cache = signature
        scroll = self.devices_scroll
        try:
            position = scroll.canvas.yview()[0]
        except Exception:
            position = 0.0

        for child in scroll.inner.winfo_children():
            child.destroy()

        sections = self._collect_device_sections()
        total = sum(len(section["cards"]) for section in sections)
        detected = sum(
            1
            for section in sections
            for device in section["cards"]
            if device.get("connected")
        )
        if hasattr(self, "devices_summary_label"):
            self.devices_summary_label.configure(
                text=(
                    f"{detected} connected  |  {total} shown  |  "
                    "Windows auto-detect on"
                )
            )

        intro = tk.Frame(scroll.inner, bg=BG)
        intro.pack(fill="x", pady=(0, 4))
        tk.Label(
            intro,
            text=(
                "Device cards are grouped by type and tagged by source. Cards "
                "marked Windows PnP or HID LampArray are detected automatically; "
                "use OpenRGB or the vendor app to change lighting on devices "
                f"without a direct {APP_NAME} protocol."
            ),
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=820,
        ).pack(fill="x")

        self._render_device_connections(scroll.inner)
        for section in sections:
            self._render_device_section(scroll.inner, section)

        try:
            scroll.inner.update_idletasks()
            scroll.canvas.configure(scrollregion=scroll.canvas.bbox("all"))
            scroll.canvas.yview_moveto(position)
        except Exception:
            pass

    def _collect_device_sections(self) -> list[dict[str, Any]]:
        direct = self.direct_rgb_sync.status()
        direct_devices = list(direct.get("devices", []))
        controllers: list[dict[str, Any]] = []
        for device in direct_devices:
            transport = str(device.get("transport", "USB"))
            virtual = bool(device.get("virtual"))
            state = str(direct.get("state", "idle"))
            syncing = state == "syncing"
            controllers.append(
                {
                    "key": f"controller:{device.get('key', device.get('name', ''))}",
                    "name": str(device.get("name", "Sony controller")),
                    "kind": "controller",
                    "type_label": (
                        "Sony DualShock 4 lightbar (virtual)"
                        if virtual
                        else "Sony DualShock 4 lightbar"
                    ),
                    "status": "Syncing lightbar" if syncing else "Connected",
                    "status_color": SUCCESS if syncing else WARNING,
                    "detail": (
                        f"{transport}  |  "
                        + (
                            "Virtual controller via DS4Windows  |  "
                            if virtual
                            else ""
                        )
                        + f"{int(getattr(self.settings, 'direct_rgb_brightness', 100))}% "
                        "brightness"
                    ),
                    "connected": True,
                    "adjust_kind": "controller",
                    "source": "Direct HID",
                    "device_id": str(device.get("key", "")),
                }
            )
        controller_empty = None
        if not controllers:
            state = str(direct.get("state", "idle"))
            detail = str(direct.get("detail", "Looking for a controller..."))
            if not direct.get("enabled"):
                title = "Controller sync is off"
                detail = (
                    "Turn on direct controller sync to mirror the current "
                    "colour to a DualShock 4 lightbar."
                )
                button = "Turn on controller sync"
                action = lambda: self._set_controller_sync(True)
            elif state == "error":
                title = "Controller detected, but unavailable"
                button = "Rescan controllers"
                action = self._rescan_devices
            elif state == "no_device":
                title = "No controller detected"
                detail = (
                    "Connect a DualShock 4 over USB or Bluetooth, then rescan. "
                    "Other controllers can still be routed through OpenRGB."
                )
                button = "Find controllers"
                action = self._rescan_devices
            else:
                title = "Looking for a controller..."
                button = "Rescan controllers"
                action = self._rescan_devices
            controller_empty = {
                "title": title,
                "detail": detail,
                "button": button,
                "action": action,
                "kind": "controller",
            }

        rgb = self.rgb_sync.status()
        openrgb_cards: list[dict[str, Any]] = []
        for device in rgb.get("device_list", []):
            type_label = str(device.get("type", "RGB device"))
            enabled = bool(device.get("enabled", True))
            detail = (
                f"{int(device.get('leds', 0))} LEDs  |  "
                f"{int(device.get('zones', 0))} zones  |  "
                f"{rgb.get('host')}:{rgb.get('port')}"
            )
            if device.get("virtual"):
                detail += "  |  Virtual controller via DS4Windows"
            openrgb_cards.append(
                {
                    "key": "openrgb:" + str(device.get("identifier", device.get("name", ""))),
                    "name": str(device.get("name", "OpenRGB device")),
                    "kind": self._openrgb_icon_kind(type_label),
                    "type_label": f"OpenRGB  |  {type_label}",
                    "status": "Syncing" if enabled else "Paused for this device",
                    "status_color": SUCCESS if enabled else WARNING,
                    "detail": detail,
                    "connected": bool(enabled),
                    "adjust_kind": "openrgb",
                    "source": "OpenRGB SDK",
                    "openrgb_identifier": str(device.get("identifier", "")),
                    "enabled": enabled,
                }
            )

        ble = self.ble_sync.status()
        bluetooth_cards: list[dict[str, Any]] = []
        if self.settings.ble_strip_address.strip():
            state = str(ble.get("state", "disabled"))
            enabled = bool(ble.get("enabled"))
            if not enabled:
                status_text, status_color = "Sync off", MUTED
            elif state == "connected":
                status_text, status_color = "Syncing strip", SUCCESS
            elif state in {"error", "unavailable", "needs_device"}:
                status_text, status_color = "Not connected", DANGER
            else:
                status_text, status_color = "Connecting...", WARNING
            bluetooth_cards.append(
                {
                    "key": "bluetooth:" + self.settings.ble_strip_address.lower(),
                    "name": self.settings.ble_strip_name.strip()
                    or "Bluetooth LED strip",
                    "kind": "strip",
                    "type_label": "Bluetooth LED strip",
                    "status": status_text,
                    "status_color": status_color,
                    "detail": (
                        f"{self.settings.ble_strip_address}  |  "
                        f"{ble_protocol_label(self.settings.ble_strip_protocol)}"
                    ),
                    "connected": enabled and state == "connected",
                    "adjust_kind": "bluetooth",
                    "source": "Bluetooth LE",
                    "device_id": self.settings.ble_strip_address,
                }
            )

        discovery = self.device_discovery.status()
        known_names = {
            " ".join(str(device.get("name", "")).lower().split())
            for device in list(rgb.get("device_list", []))
            + list(direct_devices)
            + list(bluetooth_cards)
        }
        generic_cards: list[dict[str, Any]] = []
        for device in discovery.get("devices", []):
            name = str(device.get("name", "Detected device"))
            norm = " ".join(name.lower().split())
            if norm in known_names:
                continue
            # Windows exposes the DS4 gamepad collection separately from the
            # Bluetooth parent.  The direct card already represents it.
            if (
                str(device.get("kind")) == "controller"
                and direct_devices
                and norm == "wireless controller"
            ):
                continue
            kind = str(device.get("kind", "usb"))
            generic_cards.append(
                {
                    "key": str(device.get("key", "pnp:" + norm)),
                    "name": name,
                    "kind": kind,
                    "type_label": DEVICE_KIND_LABELS.get(
                        kind, kind.replace("_", " ").title()
                    ),
                    "status": str(device.get("status", "Driver present")),
                    "status_color": SUCCESS,
                    "detail": str(device.get("detail", "Detected by Windows")),
                    "connected": True,
                    "adjust_kind": "generic",
                    "source": str(device.get("source", "Windows PnP")),
                    "device_id": str(device.get("device_id", "")),
                    "manufacturer": str(device.get("manufacturer", "")),
                    "control": str(device.get("control", "OpenRGB or vendor app")),
                    "pnp_class": str(device.get("pnp_class", "")),
                    "service": str(device.get("service", "")),
                }
            )

        all_cards = (
            [self._keyboard_device_card()]
            + controllers
            + openrgb_cards
            + bluetooth_cards
            + generic_cards
        )
        grouped: dict[str, list[dict[str, Any]]] = {
            "keyboard": [],
            "controller": [],
            "mice": [],
            "audio": [],
            "lighting": [],
            "internal": [],
            "other": [],
        }
        for card in all_cards:
            kind = str(card.get("kind", "usb"))
            adjust_kind = str(card.get("adjust_kind", ""))
            if adjust_kind == "keyboard" or kind == "keyboard":
                group = "keyboard"
            elif adjust_kind == "controller" or kind == "controller":
                group = "controller"
            elif kind in {"mouse", "mousepad"}:
                group = "mice"
            elif kind in {"headset", "speaker", "microphone"}:
                group = "audio"
            elif kind in {"strip", "lighting"}:
                group = "lighting"
            elif kind in {"cooler", "fan", "motherboard", "memory", "gpu"}:
                group = "internal"
            else:
                group = "other"
            grouped[group].append(card)

        discovery_detail = str(
            discovery.get("detail", "Scanning Windows for lighting devices...")
        )
        if not discovery_detail or discovery_detail.startswith("No extra lighting"):
            discovery_detail = (
                "Windows did not report another driver-present lighting "
                "peripheral. Internal parts usually appear through OpenRGB."
            )
        return [
            {
                "title": "Keyboard",
                "subtitle": "Built-in laptop lighting and detected external keyboards",
                "action_text": "Keyboard setup",
                "action": lambda: self._focus_main_page("settings"),
                "cards": grouped["keyboard"],
                "empty": None,
            },
            {
                "title": "Controllers",
                "subtitle": "Sony lightbars and other Windows-detected game controllers",
                "action_text": "Add controller",
                "action": self._open_add_device_dialog,
                "cards": grouped["controller"],
                "empty": controller_empty,
            },
            {
                "title": "Mice & mousepads",
                "subtitle": "Pointer lighting and RGB desk mats",
                "action_text": "Add device",
                "action": self._open_add_device_dialog,
                "cards": grouped["mice"],
                "empty": {
                    "title": "No mice or mousepads detected",
                    "detail": (
                        "Connect the USB receiver or cable. OpenRGB usually "
                        "exposes lighting controls for supported mice and mats; "
                        "Windows may report the device without an RGB protocol."
                    ),
                    "button": "Add mouse or mousepad",
                    "action": self._open_add_device_dialog,
                    "kind": "mousepad",
                },
            },
            {
                "title": "Audio",
                "subtitle": "Headsets, headphones, speakers and microphones",
                "action_text": "Add device",
                "action": self._open_add_device_dialog,
                "cards": grouped["audio"],
                "empty": {
                    "title": "No audio lighting devices detected",
                    "detail": (
                        "USB and wireless headsets, speakers and microphones "
                        "appear once their driver is present. Use OpenRGB or the "
                        "vendor app to change their lighting."
                    ),
                    "button": "Add audio device",
                    "action": self._open_add_device_dialog,
                    "kind": "headset",
                },
            },
            {
                "title": "Lighting strips & lights",
                "subtitle": "Bluetooth strips, USB light bars, neon and case lights",
                "action_text": "Add device",
                "action": self._open_add_device_dialog,
                "cards": grouped["lighting"],
                "empty": {
                    "title": "No RGB strip or light detected",
                    "detail": (
                        "Scan for a whole-strip Bluetooth controller here, or "
                        "connect a USB strip and let OpenRGB expose its lighting "
                        "zones."
                    ),
                    "button": "Add Bluetooth strip",
                    "action": self._open_ble_setup,
                    "kind": "strip",
                },
            },
            {
                "title": "Cooling & internal components",
                "subtitle": "AIO pumps, CPU fans, case fans, motherboards, RAM and GPUs",
                "action_text": "Add device",
                "action": self._open_add_device_dialog,
                "cards": grouped["internal"],
                "empty": {
                    "title": "No internal RGB detected",
                    "detail": (
                        "AIO pumps, fan hubs, motherboard, RAM and GPU lighting "
                        "are normally exposed through OpenRGB or the vendor "
                        "utility, not a vendor-neutral Windows API."
                    ),
                    "button": "Add internal RGB",
                    "action": self._open_openrgb_setup,
                    "kind": "motherboard",
                },
            },
            {
                "title": "Other USB / HID lighting",
                "subtitle": f"Driver-present peripherals without a direct {APP_NAME} protocol",
                "action_text": "Rescan Windows",
                "action": self._rescan_devices,
                "cards": grouped["other"],
                "empty": {
                    "title": "No other lighting devices",
                    "detail": discovery_detail,
                    "button": "Rescan Windows devices",
                    "action": self._rescan_devices,
                    "kind": "lighting",
                },
            },
        ]

    def _render_device_connections(self, parent: tk.Widget) -> None:
        rgb = self.rgb_sync.status()
        ble = self.ble_sync.status()
        discovery = self.device_discovery.status()

        rgb_state = str(rgb.get("state", "disabled"))
        if not rgb.get("enabled"):
            rgb_text, rgb_color = "Off", MUTED
        elif rgb_state == "connected":
            rgb_text, rgb_color = str(rgb.get("detail", "Connected")), SUCCESS
        elif rgb_state in {"error", "unavailable"}:
            rgb_text, rgb_color = str(rgb.get("detail", "Not connected")), DANGER
        else:
            rgb_text, rgb_color = str(rgb.get("detail", "Waiting")), WARNING

        ble_state = str(ble.get("state", "disabled"))
        if not self.settings.ble_strip_address.strip():
            ble_text, ble_color = "No strip added", MUTED
        elif not ble.get("enabled"):
            ble_text, ble_color = "Sync off", MUTED
        elif ble_state == "connected":
            ble_text, ble_color = str(ble.get("detail", "Connected")), SUCCESS
        elif ble_state in {"error", "unavailable", "needs_device"}:
            ble_text, ble_color = str(ble.get("detail", "Not connected")), DANGER
        else:
            ble_text, ble_color = str(ble.get("detail", "Connecting")), WARNING

        discovered = discovery.get("devices", [])
        disc_state = str(discovery.get("state", "idle"))
        if disc_state == "error":
            disc_text, disc_color = str(discovery.get("detail", "Scan failed")), DANGER
        elif disc_state == "scanning":
            disc_text, disc_color = "Scanning Windows...", WARNING
        else:
            disc_text = (
                f"{len(discovered)} driver-present device"
                f"{'s' if len(discovered) != 1 else ''}"
            )
            disc_color = SUCCESS if discovered else MUTED

        cards = [
            (
                "OpenRGB",
                rgb_text,
                rgb_color,
                "Setup",
                self._open_openrgb_setup,
            ),
            (
                "Bluetooth strip",
                ble_text,
                ble_color,
                "Setup",
                self._open_ble_setup,
            ),
            (
                "Windows detection",
                disc_text,
                disc_color,
                "Rescan",
                self._rescan_devices,
            ),
        ]
        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x", pady=(8, 1))
        for column in range(3):
            grid.grid_columnconfigure(column, weight=1, uniform="device-connection")
        for index, (title, detail, color, button, action) in enumerate(cards):
            card = tk.Frame(
                grid,
                bg=BG_ALT,
                highlightbackground=BORDER,
                highlightthickness=1,
            )
            card.grid(
                row=0,
                column=index,
                sticky="nsew",
                padx=(0, 8) if index < 2 else (0, 0),
            )
            inner = tk.Frame(card, bg=BG_ALT)
            inner.pack(fill="both", expand=True, padx=10, pady=7)
            title_row = tk.Frame(inner, bg=BG_ALT)
            title_row.pack(fill="x")
            dot = tk.Canvas(
                title_row, width=10, height=10, bg=BG_ALT, highlightthickness=0
            )
            dot.create_oval(1, 1, 9, 9, fill=color, outline="")
            dot.pack(side="left", padx=(0, 5))
            tk.Label(
                title_row,
                text=title,
                bg=BG_ALT,
                fg=TEXT,
                font=(FONT_SEMI, 9),
                anchor="w",
            ).pack(side="left")
            tk.Button(
                title_row,
                text=button,
                command=action,
                bg=BG_ALT,
                fg=ACCENT,
                activebackground=CARD,
                activeforeground=ACCENT_HOVER,
                relief="flat",
                bd=0,
                padx=3,
                pady=0,
                font=(FONT, 8),
                cursor="hand2",
            ).pack(side="right")
            tk.Label(
                inner,
                text=detail,
                bg=BG_ALT,
                fg=MUTED,
                font=(FONT, 8),
                anchor="w",
                justify="left",
                wraplength=290,
            ).pack(fill="x", pady=(2, 0))

    def _keyboard_device_card(self) -> dict[str, Any]:
        info = self.keyboard.info
        status = self.keyboard.status()
        available = self.keyboard.available
        mode = str(status.get("mode", "none"))
        mode_label = {
            "direct": "DLL direct",
            "wmi": "3-zone WMI",
            "cli": "Official CLI",
            "none": "Engine unavailable",
        }.get(mode, mode)
        active_layout = "3-zone" if ZONE_EDITION else "single-zone"
        name = info.model_name or "Laptop keyboard"
        return {
            "key": "keyboard:built-in",
            "name": name,
            "kind": "keyboard",
            "type_label": f"{info.type_label}  |  {active_layout} layout",
            "status": "Connected" if available else "Keyboard engine unavailable",
            "status_color": SUCCESS if available else DANGER,
            "detail": (
                f"{mode_label}  |  {info.channel} channel  |  "
                f"{info.model_id_hex}"
            ),
            "connected": available,
            "adjust_kind": "keyboard",
            "source": "Laptop hardware",
            "device_id": info.model_id_hex,
        }

    def _openrgb_icon_kind(self, type_label: str) -> str:
        low = type_label.lower()
        for token, kind in (
            ("mousemat", "mousepad"),
            ("mouse pad", "mousepad"),
            ("keyboard", "keyboard"),
            ("keypad", "keyboard"),
            ("mouse", "mouse"),
            ("headset", "headset"),
            ("speaker", "speaker"),
            ("microphone", "microphone"),
            ("motherboard", "motherboard"),
            ("dram", "memory"),
            ("memory", "memory"),
            ("gpu", "gpu"),
            ("graphics", "gpu"),
            ("cooler", "cooler"),
            ("fan", "fan"),
            ("strip", "strip"),
            ("led", "strip"),
            ("light", "lighting"),
            ("controller", "controller"),
            ("gamepad", "controller"),
            ("case", "cooler"),
        ):
            if token in low:
                return kind
        return "openrgb"

    def _render_device_section(
        self, parent: tk.Widget, section: dict[str, Any]
    ) -> None:
        head = tk.Frame(parent, bg=BG)
        head.pack(fill="x", pady=(12, 6))
        title_row = tk.Frame(head, bg=BG)
        title_row.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_row,
            text=section["title"],
            bg=BG,
            fg=TEXT,
            font=(FONT_SEMI, 12),
            anchor="w",
        ).pack(side="left")
        cards = list(section.get("cards", []))
        tk.Label(
            title_row,
            text=str(len(cards)),
            bg=CARD,
            fg=MUTED,
            font=(FONT_SEMI, 8),
            padx=6,
            pady=1,
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            title_row,
            text=section.get("subtitle", ""),
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
        ).pack(side="left", padx=(10, 0))
        action = section.get("action")
        if action is not None and section.get("action_text"):
            tk.Button(
                head,
                text=str(section["action_text"]),
                command=action,
                bg=BG,
                fg=ACCENT,
                activebackground=CARD,
                activeforeground=ACCENT_HOVER,
                relief="flat",
                bd=0,
                padx=4,
                pady=2,
                font=(FONT, 8),
                cursor="hand2",
            ).pack(side="right")

        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="device-card")
        grid.grid_columnconfigure(1, weight=1, uniform="device-card")
        if cards:
            if len(cards) == 1:
                self._make_device_card(
                    grid, cards[0], 0, 0, columnspan=2, wide=True
                )
            else:
                for index, device in enumerate(cards):
                    self._make_device_card(grid, device, index // 2, index % 2)
        elif section.get("empty"):
            empty = section["empty"]
            self._make_empty_device_card(
                grid,
                title=str(empty.get("title", "No device")),
                detail=str(empty.get("detail", "")),
                button=str(empty.get("button", "")),
                action=empty.get("action"),
                kind=str(empty.get("kind", "lighting")),
            )

    def _make_device_card(
        self,
        parent: tk.Widget,
        device: dict[str, Any],
        row: int,
        column: int,
        columnspan: int = 1,
        wide: bool = False,
    ) -> None:
        outer = tk.Frame(
            parent,
            bg=CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        outer.grid(
            row=row,
            column=column,
            columnspan=columnspan,
            sticky="nsew",
            padx=(0, 10),
            pady=(0, 10),
        )
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="both", expand=True, padx=13, pady=11)
        top = tk.Frame(inner, bg=CARD)
        top.pack(fill="x")
        icon = tk.Canvas(
            top, width=72, height=72, bg=CARD, highlightthickness=0, bd=0
        )
        icon.pack(side="left", padx=(0, 11))
        self._draw_device_icon(icon, str(device.get("kind", "usb")), 72)
        text = tk.Frame(top, bg=CARD)
        text.pack(side="left", fill="both", expand=True)
        name_label = tk.Label(
            text,
            text=str(device.get("name", "RGB device")),
            bg=CARD,
            fg=TEXT,
            font=(FONT_SEMI, 10),
            anchor="w",
            justify="left",
            wraplength=620 if wide else 245,
        )
        name_label.pack(fill="x")
        tk.Label(
            text,
            text=str(device.get("type_label", "RGB device")),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=620 if wide else 245,
        ).pack(fill="x", pady=(1, 3))
        status_row = tk.Frame(text, bg=CARD)
        status_row.pack(fill="x")
        dot = tk.Canvas(status_row, width=10, height=10, bg=CARD, highlightthickness=0)
        dot.create_oval(
            1,
            1,
            9,
            9,
            fill=str(device.get("status_color", MUTED)),
            outline="",
        )
        dot.pack(side="left", padx=(0, 5))
        tk.Label(
            status_row,
            text=str(device.get("status", "")),
            bg=CARD,
            fg=str(device.get("status_color", MUTED)),
            font=(FONT, 8),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        detail_text = str(device.get("detail", ""))
        device_key = str(device.get("key", ""))
        if device.get("adjust_kind") in {"keyboard", "controller", "openrgb", "bluetooth"} and is_device_calibration_active(
            self.settings, device_key
        ):
            detail_text = (
                f"{detail_text}  |  Calibrated" if detail_text else "Calibrated"
            )
        tk.Label(
            inner,
            text=detail_text,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=650 if wide else 285,
        ).pack(fill="x", pady=(6, 4))
        actions = tk.Frame(inner, bg=CARD)
        actions.pack(fill="x", pady=(2, 0))
        self._button(
            actions,
            "Adjust...",
            lambda d=device: self._open_device_adjust(d),
            "secondary",
        ).pack(side="left")
        if device.get("adjust_kind") in {"keyboard", "controller", "openrgb", "bluetooth"}:
            self._button(
                actions,
                "Calibrate...",
                lambda d=device: self._open_device_adjust(d),
                "ghost",
            ).pack(side="left", padx=(6, 0))
        menu_button = tk.Button(
            actions,
            text="...",
            command=lambda: self._popup_device_menu(
                device,
                menu_button.winfo_rootx(),
                menu_button.winfo_rooty() + menu_button.winfo_height(),
            ),
            bg=BG_ALT,
            fg=MUTED,
            activebackground=CARD_HOVER,
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=9,
            pady=7,
            font=(FONT_SEMI, 9),
            cursor="hand2",
        )
        menu_button.pack(side="left", padx=(6, 0))
        self._bind_device_context(outer, device)

    def _make_empty_device_card(
        self,
        parent: tk.Widget,
        title: str,
        detail: str,
        button: str,
        action: Callable[[], None] | None,
        kind: str,
    ) -> None:
        outer = tk.Frame(
            parent,
            bg=BG_ALT,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        outer.grid(
            row=0,
            column=0,
            columnspan=2,
            sticky="nsew",
            padx=(0, 10),
            pady=(0, 10),
        )
        inner = tk.Frame(outer, bg=BG_ALT)
        inner.pack(fill="x", padx=13, pady=11)
        top = tk.Frame(inner, bg=BG_ALT)
        top.pack(fill="x")
        icon = tk.Canvas(
            top, width=58, height=58, bg=BG_ALT, highlightthickness=0, bd=0
        )
        icon.pack(side="left", padx=(0, 11))
        self._draw_device_icon(icon, kind, 58, muted=True)
        text = tk.Frame(top, bg=BG_ALT)
        text.pack(side="left", fill="both", expand=True)
        tk.Label(
            text,
            text=title,
            bg=BG_ALT,
            fg=TEXT,
            font=(FONT_SEMI, 10),
            anchor="w",
            justify="left",
            wraplength=610,
        ).pack(fill="x")
        tk.Label(
            text,
            text=detail,
            bg=BG_ALT,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=610,
        ).pack(fill="x", pady=(2, 4))
        if button and action is not None:
            self._button(text, button, action, "ghost").pack(anchor="w", pady=(3, 0))

    def _bind_device_context(self, widget: tk.Widget, device: dict[str, Any]) -> None:
        widget.bind(
            "<Button-3>",
            lambda event, d=device: self._popup_device_menu(
                d, event.x_root, event.y_root
            ),
        )
        for child in widget.winfo_children():
            self._bind_device_context(child, device)

    def _draw_device_icon(
        self, canvas: tk.Canvas, kind: str, size: int = 72, muted: bool = False
    ) -> None:
        canvas.delete("all")
        accent = DIM if muted else DEVICE_ICON_ACCENT.get(kind, MUTED)
        tint = CARD if muted else DEVICE_ICON_TINT.get(kind, CARD_HOVER)
        dark = BG if not muted else BG_ALT
        s = float(size)
        canvas.create_oval(1, 1, s - 1, s - 1, fill=tint, outline="")

        def rect(x1: float, y1: float, x2: float, y2: float, fill: str = accent) -> None:
            canvas.create_rectangle(
                int(s * x1), int(s * y1), int(s * x2), int(s * y2),
                fill=fill, outline="",
            )

        def oval(x1: float, y1: float, x2: float, y2: float, fill: str = accent) -> None:
            canvas.create_oval(
                int(s * x1), int(s * y1), int(s * x2), int(s * y2),
                fill=fill, outline="",
            )

        if kind == "keyboard":
            rect(0.13, 0.30, 0.87, 0.67)
            for row in range(2):
                for col in range(6):
                    x = 0.18 + col * 0.115
                    y = 0.35 + row * 0.12
                    rect(x, y, x + 0.075, y + 0.07, dark)
            rect(0.33, 0.56, 0.67, 0.63, dark)
        elif kind == "mouse":
            oval(0.28, 0.15, 0.72, 0.85)
            rect(0.485, 0.17, 0.515, 0.43, dark)
            rect(0.47, 0.29, 0.53, 0.36, dark)
        elif kind == "mousepad":
            rect(0.12, 0.22, 0.88, 0.78)
            rect(0.17, 0.28, 0.83, 0.72, dark)
            oval(0.38, 0.33, 0.62, 0.66, accent)
            rect(0.49, 0.35, 0.51, 0.48, dark)
        elif kind == "headset":
            canvas.create_arc(
                int(s * 0.18), int(s * 0.17), int(s * 0.82), int(s * 0.83),
                start=0, extent=180, style="arc", outline=accent, width=max(2, size // 18),
            )
            rect(0.17, 0.46, 0.29, 0.70)
            rect(0.71, 0.46, 0.83, 0.70)
            oval(0.19, 0.50, 0.27, 0.66, dark)
            oval(0.73, 0.50, 0.81, 0.66, dark)
        elif kind == "speaker":
            rect(0.30, 0.16, 0.70, 0.84)
            oval(0.38, 0.21, 0.62, 0.42, dark)
            oval(0.36, 0.49, 0.64, 0.77, dark)
            oval(0.45, 0.56, 0.55, 0.70, accent)
        elif kind == "microphone":
            oval(0.37, 0.14, 0.63, 0.55)
            canvas.create_arc(
                int(s * 0.27), int(s * 0.31), int(s * 0.73), int(s * 0.68),
                start=180, extent=180, style="arc", outline=accent, width=max(2, size // 20),
            )
            rect(0.48, 0.66, 0.52, 0.82)
            rect(0.37, 0.82, 0.63, 0.86)
        elif kind == "strip":
            oval(0.08, 0.40, 0.20, 0.60)
            oval(0.80, 0.40, 0.92, 0.60)
            rect(0.12, 0.42, 0.88, 0.58)
            for index, colour in enumerate(("#ff5c6c", "#ffb84d", "#3ddc97", "#4da3ff", "#c084fc")):
                oval(0.20 + index * 0.13, 0.47, 0.27 + index * 0.13, 0.54, colour)
        elif kind in {"cooler", "fan"}:
            canvas.create_oval(
                int(s * 0.13), int(s * 0.13), int(s * 0.87), int(s * 0.87),
                outline=accent, width=max(2, size // 20),
            )
            oval(0.37, 0.37, 0.63, 0.63)
            for start in (30, 150, 270):
                canvas.create_arc(
                    int(s * 0.22), int(s * 0.22), int(s * 0.78), int(s * 0.78),
                    start=start, extent=55, style="arc", outline=dark,
                    width=max(2, size // 18),
                )
            oval(0.46, 0.46, 0.54, 0.54, dark)
        elif kind == "motherboard":
            rect(0.13, 0.18, 0.87, 0.82)
            rect(0.21, 0.27, 0.45, 0.45, dark)
            rect(0.53, 0.26, 0.79, 0.33, dark)
            rect(0.53, 0.38, 0.79, 0.45, dark)
            for row in range(2):
                for col in range(3):
                    oval(0.25 + col * 0.07, 0.55 + row * 0.10, 0.30 + col * 0.07, 0.60 + row * 0.10, dark)
            rect(0.72, 0.60, 0.80, 0.76, dark)
        elif kind == "memory":
            for x in (0.23, 0.52):
                rect(x, 0.20, x + 0.25, 0.78)
                for row in range(3):
                    rect(x + 0.04, 0.27 + row * 0.15, x + 0.21, 0.33 + row * 0.15, dark)
                rect(x + 0.03, 0.16, x + 0.22, 0.22, ("#ff5c6c" if x < 0.4 else "#4da3ff"))
        elif kind == "gpu":
            rect(0.12, 0.32, 0.88, 0.68)
            oval(0.20, 0.38, 0.46, 0.62, dark)
            oval(0.54, 0.38, 0.80, 0.62, dark)
            oval(0.29, 0.46, 0.37, 0.54, accent)
            oval(0.63, 0.46, 0.71, 0.54, accent)
            rect(0.10, 0.26, 0.16, 0.74, DIM)
        elif kind == "controller":
            oval(0.08, 0.27, 0.34, 0.72)
            oval(0.66, 0.27, 0.92, 0.72)
            rect(0.20, 0.23, 0.80, 0.57)
            rect(0.25, 0.35, 0.39, 0.40, dark)
            rect(0.30, 0.30, 0.34, 0.45, dark)
            oval(0.66, 0.32, 0.72, 0.38, dark)
            oval(0.75, 0.40, 0.81, 0.46, dark)
        elif kind == "lighting":
            oval(0.32, 0.15, 0.68, 0.52)
            rect(0.43, 0.48, 0.57, 0.68)
            rect(0.39, 0.68, 0.61, 0.76)
            for angle in ((0.5, 0.05, 0.5, 0.13), (0.18, 0.22, 0.25, 0.29), (0.82, 0.22, 0.75, 0.29), (0.13, 0.48, 0.21, 0.52), (0.87, 0.48, 0.79, 0.52)):
                canvas.create_line(
                    int(s * angle[0]), int(s * angle[1]),
                    int(s * angle[2]), int(s * angle[3]),
                    fill=accent, width=max(1, size // 24),
                )
        elif kind == "openrgb":
            colours = ("#ff5c6c", "#ffb84d", "#3ddc97", "#4da3ff", "#c084fc")
            for row in range(3):
                for col in range(3):
                    oval(
                        0.21 + col * 0.21,
                        0.21 + row * 0.21,
                        0.33 + col * 0.21,
                        0.33 + row * 0.21,
                        colours[(row * 3 + col) % len(colours)],
                    )
        elif kind == "bluetooth":
            points = (
                int(s * 0.50), int(s * 0.12),
                int(s * 0.74), int(s * 0.32),
                int(s * 0.26), int(s * 0.70),
                int(s * 0.26), int(s * 0.30),
                int(s * 0.74), int(s * 0.68),
                int(s * 0.50), int(s * 0.88),
            )
            canvas.create_line(*points, fill=accent, width=max(2, size // 16), joinstyle="miter")
        else:
            rect(0.16, 0.40, 0.84, 0.62)
            rect(0.84, 0.45, 0.92, 0.57, accent)
            rect(0.22, 0.45, 0.72, 0.57, dark)
            oval(0.26, 0.49, 0.34, 0.53, accent)

    def _popup_device_menu(
        self, device: dict[str, Any], x: int, y: int
    ) -> None:
        menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=CARD,
            fg=TEXT,
            activebackground=ACCENT,
            activeforeground="#07131f",
            bd=0,
            font=(FONT, 9),
        )
        menu.add_command(
            label="Adjust...",
            command=lambda d=device: self._open_device_adjust(d),
        )
        adjust_kind = str(device.get("adjust_kind", "generic"))
        if adjust_kind in {"keyboard", "controller", "openrgb", "bluetooth"}:
            menu.add_command(
                label="Calibrate colours...",
                command=lambda d=device: self._open_device_adjust(d),
            )
        if adjust_kind == "keyboard":
            menu.add_separator()
            menu.add_command(
                label="Open Effects",
                command=lambda: self._focus_main_page("effects"),
            )
            menu.add_command(
                label="Keyboard setup",
                command=lambda: self._focus_main_page("settings"),
            )
        elif adjust_kind == "controller":
            menu.add_separator()
            menu.add_command(label="Test red", command=self._test_direct_rgb)
            menu.add_command(label="Rescan controllers", command=self._rescan_devices)
            menu.add_command(
                label=(
                    "Turn lightbar sync off"
                    if self.settings.direct_rgb_sync
                    else "Turn lightbar sync on"
                ),
                command=lambda: self._set_controller_sync(
                    not self.settings.direct_rgb_sync
                ),
            )
        elif adjust_kind == "openrgb":
            menu.add_separator()
            menu.add_command(
                label=(
                    "Pause this device"
                    if device.get("enabled", True)
                    else "Resume this device"
                ),
                command=lambda d=device: self._toggle_openrgb_device(d),
            )
            menu.add_command(
                label="Test OpenRGB server",
                command=lambda: self._test_openrgb_async(
                    self.settings.openrgb_host, self.settings.openrgb_port
                ),
            )
            menu.add_command(
                label="Open OpenRGB setup", command=self._open_openrgb_setup
            )
        elif adjust_kind == "bluetooth":
            menu.add_separator()
            menu.add_command(label="Test red", command=self._test_ble_colour)
            menu.add_command(
                label="Bluetooth setup", command=self._open_ble_setup
            )
        else:
            menu.add_separator()
            menu.add_command(
                label="Open OpenRGB setup", command=self._open_openrgb_setup
            )
            menu.add_command(
                label="Copy hardware ID",
                command=lambda d=device: self._copy_device_id(d),
            )
            menu.add_command(
                label="Open Device Manager", command=self._open_device_manager
            )
        menu.add_separator()
        menu.add_command(label="Refresh device list", command=self._rescan_devices)
        try:
            menu.tk_popup(int(x), int(y))
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
            try:
                menu.destroy()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Add-device and per-device dialogs
    # ------------------------------------------------------------------
    def _open_add_device_dialog(self) -> None:
        if self._add_device_window is not None:
            try:
                self._add_device_window.deiconify()
                self._add_device_window.lift()
                self._add_device_window.focus_force()
            except Exception:
                pass
            return
        window = tk.Toplevel(self.root)
        self._add_device_window = window
        window.title(f"{APP_NAME} - Add RGB device")
        window.configure(bg=BG)
        window.transient(self.root)
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=18)
        tk.Label(
            body,
            text="Add an RGB device",
            bg=BG,
            fg=TEXT,
            font=(FONT_SEMI, 17),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            body,
            text=(
                f"{APP_NAME} automatically shows the laptop keyboard and every "
                "lighting device it can reach, including keyboards, mice, "
                "mousepads, headsets, speakers, microphones, controllers, "
                "strips, AIOs, fans, motherboards, RAM, GPUs and other HID "
                "lighting. Choose a type below to connect or configure it."
            ),
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
            anchor="w",
            wraplength=760,
        ).pack(fill="x", pady=(2, 14))

        direct_status = self.direct_rgb_sync.status()
        discovery = self.device_discovery.status()
        rgb_status = self.rgb_sync.status()
        options = [
            {
                "kind": "keyboard",
                "title": "Laptop keyboard",
                "desc": (
                    "Detected automatically. Open its card to jump to effects "
                    "and engine settings."
                ),
                "button": "Show keyboard",
                "action": lambda: self._focus_main_page("devices"),
            },
            {
                "kind": "keyboard",
                "title": "External keyboard",
                "desc": (
                    "USB, wireless and RGB keyboards are detected by Windows "
                    "or exposed through OpenRGB."
                ),
                "button": "Add keyboard",
                "action": self._open_openrgb_setup,
            },
            {
                "kind": "mousepad",
                "title": "Mouse or mousepad",
                "desc": (
                    "Pointer lighting and RGB desk mats. OpenRGB handles most "
                    "supported models; Windows reports the USB receiver."
                ),
                "button": "Add mouse",
                "action": self._open_openrgb_setup,
            },
            {
                "kind": "headset",
                "title": "Headset, speaker or microphone",
                "desc": (
                    "USB and wireless audio lighting. Use OpenRGB or the "
                    "vendor app after the Windows audio driver is present."
                ),
                "button": "Add audio device",
                "action": self._open_openrgb_setup,
            },
            {
                "kind": "controller",
                "title": "Sony controller",
                "desc": (
                    "DualShock 4 lightbar over USB or Bluetooth. "
                    f"{len(direct_status.get('devices', []))} detected now."
                ),
                "button": "Find controller",
                "action": self._add_controller_device,
            },
            {
                "kind": "strip",
                "title": "RGB strip or light",
                "desc": (
                    "Whole-strip Bluetooth controllers such as ELK-BLEDOM, "
                    "Lotus Lantern and Triones, or a USB strip via OpenRGB."
                ),
                "button": "Add strip",
                "action": self._open_ble_setup,
            },
            {
                "kind": "motherboard",
                "title": "Cooling & internal components",
                "desc": (
                    "AIO pumps, CPU/case fans, motherboards, RAM and GPUs. "
                    f"OpenRGB reports {int(rgb_status.get('devices', 0))} "
                    "device(s) now."
                ),
                "button": "Open OpenRGB setup",
                "action": self._open_openrgb_setup,
            },
            {
                "kind": "lighting",
                "title": "Other Windows lighting",
                "desc": (
                    "Windows PnP, HID LampArray and other driver-present "
                    "USB/HID lighting. "
                    f"{len(discovery.get('devices', []))} found now."
                ),
                "button": "Rescan Windows",
                "action": self._rescan_devices,
            },
        ]
        grid = tk.Frame(body, bg=BG)
        grid.pack(fill="both", expand=True)
        for column in range(2):
            grid.grid_columnconfigure(column, weight=1, uniform="add-device")
        for index, option in enumerate(options):
            card = tk.Frame(
                grid,
                bg=CARD,
                highlightbackground=BORDER,
                highlightthickness=1,
            )
            card.grid(
                row=index // 2,
                column=index % 2,
                sticky="nsew",
                padx=(0, 10) if index % 2 == 0 else (0, 0),
                pady=(0, 10),
            )
            inner = tk.Frame(card, bg=CARD)
            inner.pack(fill="both", expand=True, padx=13, pady=11)
            icon = tk.Canvas(
                inner, width=58, height=58, bg=CARD, highlightthickness=0
            )
            icon.pack(side="left", padx=(0, 10))
            self._draw_device_icon(icon, str(option["kind"]), 58)
            text = tk.Frame(inner, bg=CARD)
            text.pack(side="left", fill="both", expand=True)
            tk.Label(
                text,
                text=str(option["title"]),
                bg=CARD,
                fg=TEXT,
                font=(FONT_SEMI, 10),
                anchor="w",
            ).pack(fill="x")
            tk.Label(
                text,
                text=str(option["desc"]),
                bg=CARD,
                fg=MUTED,
                font=(FONT, 8),
                anchor="w",
                justify="left",
                wraplength=330,
            ).pack(fill="x", pady=(2, 5))
            self._button(
                text,
                str(option["button"]),
                lambda action=option["action"]: self._run_add_action(action),
                "secondary",
            ).pack(anchor="w")

        footer = tk.Frame(body, bg=BG)
        footer.pack(fill="x", pady=(2, 0))
        tk.Label(
            footer,
            text=(
                "Internal parts such as AIO pumps, case fans and RAM usually "
                "appear through OpenRGB. A Windows driver alone does not mean "
                f"{APP_NAME} has a direct lighting protocol; the card explains "
                "where to adjust it."
            ),
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=600,
        ).pack(side="left", fill="x", expand=True)
        self._button(footer, "Close", self._close_add_device_dialog, "primary").pack(
            side="right", padx=(8, 0)
        )

        window.protocol("WM_DELETE_WINDOW", self._close_add_device_dialog)
        window.update_idletasks()
        width = max(780, min(940, window.winfo_reqwidth()))
        height = max(520, min(720, window.winfo_reqheight()))
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - width) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - height) // 2)
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.focus_force()

    def _run_add_action(self, action: Callable[[], None]) -> None:
        self._close_add_device_dialog()
        action()

    def _close_add_device_dialog(self) -> None:
        window = self._add_device_window
        self._add_device_window = None
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass

    def _add_controller_device(self) -> None:
        self._focus_main_page("devices")
        self._set_controller_sync(True)
        self._set_status("Looking for a controller...", WARNING)

    def _open_device_adjust(self, device: dict[str, Any]) -> None:
        key = str(device.get("key", device.get("name", "device")))
        existing = self._device_dialogs.get(key)
        if existing is not None:
            try:
                existing.deiconify()
                existing.lift()
                existing.focus_force()
            except Exception:
                pass
            return
        window = tk.Toplevel(self.root)
        self._device_dialogs[key] = window
        window.title(f"{APP_NAME} - {device.get('name', 'Device')}")
        window.configure(bg=BG)
        window.transient(self.root)
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=18)
        head = tk.Frame(body, bg=BG)
        head.pack(fill="x")
        icon = tk.Canvas(head, width=82, height=82, bg=BG, highlightthickness=0)
        icon.pack(side="left", padx=(0, 13))
        self._draw_device_icon(icon, str(device.get("kind", "usb")), 82)
        title = tk.Frame(head, bg=BG)
        title.pack(side="left", fill="both", expand=True)
        tk.Label(
            title,
            text=str(device.get("name", "RGB device")),
            bg=BG,
            fg=TEXT,
            font=(FONT_SEMI, 16),
            anchor="w",
            justify="left",
            wraplength=500,
        ).pack(fill="x")
        tk.Label(
            title,
            text=str(device.get("type_label", "RGB device")),
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, 6))
        tk.Label(
            title,
            text=str(device.get("status", "")),
            bg=BG,
            fg=str(device.get("status_color", MUTED)),
            font=(FONT_SEMI, 9),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            body,
            text=str(device.get("detail", "")),
            bg=BG,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=620,
        ).pack(fill="x", pady=(10, 12))

        content_scroll = ScrollFrame(body, bg=BG)
        content_scroll.pack(fill="both", expand=True)
        content = content_scroll.inner
        on_close_hooks: list[Callable[[], None]] = []
        adjust_kind = str(device.get("adjust_kind", "generic"))
        if adjust_kind == "keyboard":
            self._device_keyboard_adjust(content)
            self._build_device_calibration_card(content, device, on_close_hooks)
        elif adjust_kind == "controller":
            self._device_controller_adjust(content, device)
            self._build_device_calibration_card(content, device, on_close_hooks)
        elif adjust_kind == "openrgb":
            self._device_openrgb_adjust(content, device)
            self._build_device_calibration_card(content, device, on_close_hooks)
        elif adjust_kind == "bluetooth":
            self._device_bluetooth_adjust(content, device)
            self._build_device_calibration_card(content, device, on_close_hooks)
        else:
            self._device_generic_adjust(content, device)

        footer = tk.Frame(body, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        self._button(footer, "Refresh list", self._rescan_devices, "ghost").pack(
            side="left"
        )

        def close() -> None:
            for cb in on_close_hooks:
                try:
                    cb()
                except Exception:
                    pass
            self._device_dialogs.pop(key, None)
            try:
                window.destroy()
            except Exception:
                pass
            self._refresh_devices_page(force=True)

        self._button(footer, "Close", close, "primary").pack(side="right")
        window.protocol("WM_DELETE_WINDOW", close)
        window.update_idletasks()
        content_scroll.canvas.configure(scrollregion=content_scroll.canvas.bbox("all"))
        req_w = content.winfo_reqwidth() + 70
        req_h = content.winfo_reqheight() + 210
        width = max(640, min(780, req_w))
        height = max(460, min(780, req_h))
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - width) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - height) // 2)
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.focus_force()

    def _preview_device_calibration(
        self,
        device: dict[str, Any],
        color: tuple[int, int, int],
        seconds: float = 4.0,
    ) -> None:
        adjust_kind = str(device.get("adjust_kind", "generic"))
        if adjust_kind == "keyboard":
            self.keyboard.flash(color, seconds=seconds)
            self.effects.refresh()
        elif adjust_kind == "controller":
            self.direct_rgb_sync.flash(color, seconds=seconds)
        elif adjust_kind == "bluetooth":
            self.ble_sync.flash(color, seconds=seconds)
        elif adjust_kind == "openrgb":
            identifier = str(device.get("openrgb_identifier", ""))
            if identifier:
                self.rgb_sync.flash_device(identifier, color, seconds=seconds)

    def _clear_device_calibration_preview(self, device: dict[str, Any]) -> None:
        adjust_kind = str(device.get("adjust_kind", "generic"))
        if adjust_kind == "keyboard":
            self.keyboard.clear_flash()
            self.effects.refresh()
        elif adjust_kind == "controller":
            self.direct_rgb_sync.clear_flash()
        elif adjust_kind == "bluetooth":
            self.ble_sync.clear_flash()
        elif adjust_kind == "openrgb":
            self.rgb_sync.clear_flash()

    def _refresh_device_calibration_output(self, device: dict[str, Any]) -> None:
        adjust_kind = str(device.get("adjust_kind", "generic"))
        if adjust_kind == "keyboard":
            self.keyboard.repaint()
            self.effects.refresh()
        elif adjust_kind == "controller":
            self.direct_rgb_sync.repaint()
        elif adjust_kind == "bluetooth":
            self.ble_sync._last_sent = None
            self.effects.refresh()
        elif adjust_kind == "openrgb":
            self.rgb_sync.refresh()

    def _build_device_calibration_card(
        self,
        parent: tk.Widget,
        device: dict[str, Any],
        on_close_hooks: list[Callable[[], None]] | None = None,
    ) -> None:
        device_key = str(device.get("key", "")).strip()
        if not device_key:
            return
        outer, card = self._card(parent, fill="x", pady=(0, 10))
        self._card_title(
            card,
            "Colour calibration",
            "Tune this device's RGB balance, hue, saturation and gamma without "
            "affecting other devices or changing colours in the app UI.",
        )

        profile = get_device_calibration(self.settings, device_key)
        enabled_var = tk.BooleanVar(value=profile.enabled)
        preview_color: list[tuple[int, int, int]] = [(255, 255, 255)]
        preview_active: list[bool] = [False]

        swatch_row = tk.Frame(card, bg=CARD)
        swatch_row.pack(fill="x", pady=(0, 8))
        preview_badge = tk.Label(
            swatch_row,
            text="Live preview",
            bg=CARD_HOVER,
            fg=MUTED,
            font=(FONT, 8),
            padx=8,
            pady=4,
        )
        preview_badge.pack(side="right")

        in_swatch = tk.Canvas(
            swatch_row, width=28, height=18, bg=CARD, highlightthickness=1, highlightbackground=BORDER
        )
        in_swatch.pack(side="left")
        tk.Label(
            swatch_row, text="->", bg=CARD, fg=MUTED, font=(FONT_SEMI, 9)
        ).pack(side="left", padx=5)
        out_swatch = tk.Canvas(
            swatch_row, width=28, height=18, bg=CARD, highlightthickness=1, highlightbackground=BORDER
        )
        out_swatch.pack(side="left")
        mapping_label = tk.Label(
            swatch_row, text="", bg=CARD, fg=MUTED, font=(FONT, 8), anchor="w"
        )
        mapping_label.pack(side="left", padx=(8, 0), fill="x", expand=True)

        sliders: dict[str, LabeledSlider] = {}

        def current_profile() -> DeviceCalibration:
            return DeviceCalibration(
                enabled=bool(enabled_var.get()),
                red_gain=sliders["red_gain"].get(),
                green_gain=sliders["green_gain"].get(),
                blue_gain=sliders["blue_gain"].get(),
                hue_shift=sliders["hue_shift"].get(),
                saturation=sliders["saturation"].get(),
                gamma=sliders["gamma"].get(),
            )

        def update_preview_visuals(prof: DeviceCalibration) -> None:
            raw = preview_color[0]
            cal = apply_device_calibration(raw, prof)
            in_swatch.configure(bg=hexc(raw))
            out_swatch.configure(bg=hexc(cal))
            mapping_label.configure(
                text=f"Input {raw}  ->  Device {cal}"
                if not prof.is_identity()
                else f"Neutral pass-through {raw}"
            )

        def commit(retest: bool = True) -> None:
            prof = current_profile()
            set_device_calibration(self.settings, device_key, prof)
            self._schedule_save()
            update_preview_visuals(prof)
            if retest and preview_active[0]:
                self._preview_device_calibration(device, preview_color[0], seconds=6.0)
            else:
                self._refresh_device_calibration_output(device)
            self._devices_signature_cache = None

        self._check(
            card,
            "Enable custom calibration for this device",
            enabled_var,
            lambda: commit(),
        ).pack(fill="x", pady=(0, 6))

        specs = [
            ("red_gain", "Red gain", GAIN_MIN, GAIN_MAX, profile.red_gain, "%"),
            ("green_gain", "Green gain", GAIN_MIN, GAIN_MAX, profile.green_gain, "%"),
            ("blue_gain", "Blue gain", GAIN_MIN, GAIN_MAX, profile.blue_gain, "%"),
            ("hue_shift", "Hue shift", HUE_SHIFT_MIN, HUE_SHIFT_MAX, profile.hue_shift, " deg"),
            ("saturation", "Saturation", SATURATION_MIN, SATURATION_MAX, profile.saturation, "%"),
            ("gamma", "Gamma", GAMMA_MIN, GAMMA_MAX, profile.gamma, "%"),
        ]
        for field_key, label, lo, hi, val, suffix in specs:
            slider = LabeledSlider(
                card,
                label,
                lo,
                hi,
                val,
                lambda _v: commit(),
                suffix=suffix,
                label_width=11,
            )
            slider.pack(fill="x", pady=1)
            sliders[field_key] = slider

        preset_row = tk.Frame(card, bg=CARD)
        preset_row.pack(fill="x", pady=(8, 4))
        tk.Label(
            preset_row, text="Presets:", bg=CARD, fg=MUTED, font=(FONT, 8)
        ).pack(side="left", padx=(0, 6))

        def apply_preset(values: dict[str, Any]) -> None:
            prof = DeviceCalibration.from_dict(values)
            enabled_var.set(prof.enabled)
            for field_name in ("red_gain", "green_gain", "blue_gain", "hue_shift", "saturation", "gamma"):
                sliders[field_name].set(int(getattr(prof, field_name)))
            commit()

        for preset_name, preset_vals in CALIBRATION_PRESETS:
            self._button(
                preset_row,
                preset_name,
                lambda v=preset_vals: apply_preset(v),
                "ghost",
            ).pack(side="left", padx=(0, 4))

        test_row = tk.Frame(card, bg=CARD)
        test_row.pack(fill="x", pady=(4, 0))
        tk.Label(
            test_row, text="Test on device:", bg=CARD, fg=MUTED, font=(FONT, 8)
        ).pack(side="left", padx=(0, 6))

        def trigger_test(label: str, rgb: tuple[int, int, int]) -> None:
            preview_color[0] = rgb
            preview_active[0] = True
            preview_badge.configure(text=f"Testing {label}", fg=SUCCESS)
            update_preview_visuals(current_profile())
            self._preview_device_calibration(device, rgb, seconds=8.0)

        def resume_live() -> None:
            preview_active[0] = False
            preview_badge.configure(text="Live preview", fg=MUTED)
            self._clear_device_calibration_preview(device)

        test_swatches = [
            ("White", (255, 255, 255)),
            ("Red", (255, 0, 0)),
            ("Green", (0, 255, 64)),
            ("Forest", (24, 160, 88)),
            ("Yellow", (255, 224, 0)),
            ("Blue", (0, 0, 255)),
            ("Violet", (140, 0, 255)),
        ]
        for sw_name, sw_rgb in test_swatches:
            btn = tk.Button(
                test_row,
                text=" ",
                bg=hexc(sw_rgb),
                activebackground=hexc(sw_rgb),
                relief="flat",
                bd=1,
                width=2,
                cursor="hand2",
                command=lambda n=sw_name, c=sw_rgb: trigger_test(n, c),
            )
            btn.pack(side="left", padx=(0, 3))
            Tooltip(btn, f"Send {sw_name} {sw_rgb} to this device")

        self._button(test_row, "Resume live", resume_live, "ghost").pack(
            side="right"
        )

        guide_row = tk.Frame(card, bg=CARD)
        guide_row.pack(fill="x", pady=(8, 0))
        self._button(
            guide_row,
            "Guided: What colour do you see?",
            lambda: self._open_calibration_wizard(
                device,
                on_apply=lambda values: apply_preset(values),
                parent_window=card.winfo_toplevel(),
            ),
            "secondary",
        ).pack(side="left")
        tk.Label(
            guide_row,
            text="Step-by-step visual wizard",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
        ).pack(side="left", padx=(8, 0))

        if on_close_hooks is not None:
            on_close_hooks.append(resume_live)

        update_preview_visuals(profile)

    def _open_calibration_wizard(
        self,
        device: dict[str, Any],
        on_apply: Callable[[dict[str, Any]], None] | None = None,
        parent_window: tk.Misc | None = None,
    ) -> tk.Toplevel | None:
        device_key = str(device.get("key", "")).strip()
        if not device_key:
            return None
        owner = parent_window if parent_window is not None else self.root
        window = tk.Toplevel(owner)
        self._calibration_wizard_window = window
        window.title(f"{APP_NAME} - Guided calibration")
        window.configure(bg=BG)
        window.resizable(False, False)
        if getattr(self, "_icon_photo", None) is not None:
            try:
                window.iconphoto(False, self._icon_photo)
            except Exception:
                pass
        try:
            window.transient(owner)
        except Exception:
            pass

        original_profile = get_device_calibration(self.settings, device_key)
        step_index = [0]
        step_bases: list[DeviceCalibration] = [DeviceCalibration()]
        selected_answers: list[str] = ["ok"] * len(CALIBRATION_WIZARD_STEPS)
        strength_var = tk.DoubleVar(value=1.0)
        working_profile: list[DeviceCalibration] = [DeviceCalibration()]
        finished = [False]

        body = tk.Frame(window, bg=BG, padx=20, pady=18)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=str(device.get("name", "RGB device")),
            bg=BG,
            fg=ACCENT,
            font=(FONT_SEMI, 9),
            anchor="w",
        ).pack(fill="x")
        step_title_label = tk.Label(
            body,
            text="",
            bg=BG,
            fg=TEXT,
            font=(FONT_SEMI, 14),
            anchor="w",
        )
        step_title_label.pack(fill="x", pady=(2, 4))
        prompt_label = tk.Label(
            body,
            text="",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=520,
        )
        prompt_label.pack(fill="x", pady=(0, 10))

        preview_outer, preview_card = self._card(body, fill="x", pady=(0, 10))
        swatch_row = tk.Frame(preview_card, bg=CARD)
        swatch_row.pack(fill="x")
        target_swatch = tk.Canvas(
            swatch_row, width=42, height=26, bg=CARD, highlightthickness=1, highlightbackground=BORDER
        )
        target_swatch.pack(side="left")
        tk.Label(
            swatch_row, text="->", bg=CARD, fg=MUTED, font=(FONT_SEMI, 10)
        ).pack(side="left", padx=6)
        output_swatch = tk.Canvas(
            swatch_row, width=42, height=26, bg=CARD, highlightthickness=1, highlightbackground=BORDER
        )
        output_swatch.pack(side="left")
        info_col = tk.Frame(swatch_row, bg=CARD)
        info_col.pack(side="left", padx=(10, 0), fill="x", expand=True)
        target_detail_label = tk.Label(
            info_col, text="", bg=CARD, fg=TEXT, font=(FONT_SEMI, 9), anchor="w"
        )
        target_detail_label.pack(fill="x")
        profile_summary_label = tk.Label(
            info_col, text="", bg=CARD, fg=MUTED, font=(FONT, 8), anchor="w"
        )
        profile_summary_label.pack(fill="x")

        strength_row = tk.Frame(body, bg=BG)
        strength_row.pack(fill="x", pady=(0, 8))
        tk.Label(
            strength_row,
            text="Adjustment strength:",
            bg=BG,
            fg=MUTED,
            font=(FONT, 8),
        ).pack(side="left", padx=(0, 8))

        choices_frame = tk.Frame(body, bg=BG)
        choices_frame.pack(fill="both", expand=True)

        status_label = tk.Label(
            body,
            text="Pick the option that best matches what your eyes see on the device.",
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
            wraplength=520,
        )
        status_label.pack(fill="x", pady=(8, 10))

        footer = tk.Frame(body, bg=BG)
        footer.pack(fill="x")
        back_btn = self._button(footer, "Back", lambda: go_back(), "ghost")
        back_btn.pack(side="left")
        self._button(footer, "Cancel", lambda: cancel(), "ghost").pack(
            side="left", padx=(6, 0)
        )
        next_btn = self._button(footer, "Next ->", lambda: go_next(), "primary")
        next_btn.pack(side="right")

        choice_buttons: dict[str, tk.Button] = {}

        def preview_current() -> None:
            step = CALIBRATION_WIZARD_STEPS[step_index[0]]
            target_rgb = tuple(step["target_rgb"])
            prof = working_profile[0]
            set_device_calibration(self.settings, device_key, prof)
            self._preview_device_calibration(device, target_rgb, seconds=30.0)
            cal_rgb = apply_device_calibration(target_rgb, prof)
            target_swatch.configure(bg=hexc(target_rgb))
            output_swatch.configure(bg=hexc(cal_rgb))
            target_detail_label.configure(
                text=f"Sending {step['target_name']} {target_rgb}  ->  Device drive {cal_rgb}"
            )
            profile_summary_label.configure(
                text=(
                    f"R {prof.red_gain}%  G {prof.green_gain}%  B {prof.blue_gain}%  |  "
                    f"Hue {prof.hue_shift:+d} deg  Sat {prof.saturation}%  Gamma {prof.gamma}%"
                )
            )

        def select_answer(answer_id: str) -> None:
            idx = step_index[0]
            step = CALIBRATION_WIZARD_STEPS[idx]
            selected_answers[idx] = answer_id
            working_profile[0] = apply_wizard_answer(
                step_bases[idx],
                str(step["id"]),
                answer_id,
                float(strength_var.get()),
            )
            for cid, btn in choice_buttons.items():
                is_sel = cid == answer_id
                btn.configure(
                    bg=CARD_HOVER if is_sel else CARD,
                    highlightbackground=ACCENT if is_sel else BORDER,
                )
            preview_current()
            if answer_id == "ok":
                status_label.configure(
                    text=f"Keeping current balance for {step['target_name']}. Click Next to continue.",
                    fg=SUCCESS,
                )
            else:
                status_label.configure(
                    text=f"Live fix applied on device — check if it looks closer to {step['target_name']}, or adjust Strength.",
                    fg=SUCCESS,
                )

        def render_step() -> None:
            idx = step_index[0]
            step = CALIBRATION_WIZARD_STEPS[idx]
            step_title_label.configure(text=str(step["title"]))
            prompt_label.configure(text=str(step["prompt"]))
            for child in choices_frame.winfo_children():
                child.destroy()
            choice_buttons.clear()

            chosen = selected_answers[idx]
            working_profile[0] = apply_wizard_answer(
                step_bases[idx],
                str(step["id"]),
                chosen,
                float(strength_var.get()),
            )

            for cid, label_text, desc_text in step["choices"]:
                is_sel = cid == chosen
                btn = tk.Button(
                    choices_frame,
                    text=f"{label_text}  —  {desc_text}",
                    command=lambda c=cid: select_answer(c),
                    bg=CARD_HOVER if is_sel else CARD,
                    fg=TEXT,
                    activebackground=CARD_HOVER,
                    activeforeground=TEXT,
                    relief="flat",
                    bd=0,
                    highlightthickness=1,
                    highlightbackground=ACCENT if is_sel else BORDER,
                    anchor="w",
                    justify="left",
                    padx=12,
                    pady=8,
                    font=(FONT, 9),
                    cursor="hand2",
                )
                btn.pack(fill="x", pady=3)
                choice_buttons[cid] = btn

            back_btn.configure(state="normal" if idx > 0 else "disabled")
            next_btn.configure(
                text="Apply & Finish" if idx == len(CALIBRATION_WIZARD_STEPS) - 1 else "Next ->"
            )
            status_label.configure(
                text="Look at your device now and click the colour you actually see.",
                fg=DIM,
            )
            preview_current()

        def on_strength_change() -> None:
            select_answer(selected_answers[step_index[0]])

        for s_label, s_val in WIZARD_STRENGTHS:
            tk.Radiobutton(
                strength_row,
                text=s_label,
                variable=strength_var,
                value=s_val,
                command=on_strength_change,
                bg=BG,
                fg=TEXT,
                selectcolor=CARD,
                activebackground=BG,
                activeforeground=TEXT,
                font=(FONT, 8),
                highlightthickness=0,
            ).pack(side="left", padx=(0, 8))

        def go_back() -> None:
            if step_index[0] > 0:
                step_index[0] -= 1
                render_step()

        def go_next() -> None:
            idx = step_index[0]
            if idx + 1 < len(CALIBRATION_WIZARD_STEPS):
                next_base = working_profile[0]
                if len(step_bases) <= idx + 1:
                    step_bases.append(next_base)
                else:
                    step_bases[idx + 1] = next_base
                step_index[0] = idx + 1
                render_step()
            else:
                finished[0] = True
                final_prof = working_profile[0]
                set_device_calibration(self.settings, device_key, final_prof)
                self._schedule_save()
                self._clear_device_calibration_preview(device)
                if on_apply is not None:
                    try:
                        on_apply(final_prof.to_dict())
                    except Exception:
                        pass
                self._calibration_wizard_window = None
                try:
                    window.destroy()
                except Exception:
                    pass
                self._set_status("Guided colour calibration applied", SUCCESS)

        def cancel() -> None:
            if not finished[0]:
                set_device_calibration(self.settings, device_key, original_profile)
                self._schedule_save()
                self._clear_device_calibration_preview(device)
                if on_apply is not None:
                    try:
                        on_apply(original_profile.to_dict())
                    except Exception:
                        pass
            self._calibration_wizard_window = None
            try:
                window.destroy()
            except Exception:
                pass

        window.protocol("WM_DELETE_WINDOW", cancel)
        render_step()
        window.update_idletasks()
        width = max(560, min(660, window.winfo_reqwidth()))
        height = max(480, min(720, window.winfo_reqheight()))
        x = owner.winfo_rootx() + max(0, (owner.winfo_width() - width) // 2)
        y = owner.winfo_rooty() + max(0, (owner.winfo_height() - height) // 2)
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.focus_force()
        return window

    def _device_info_row(
        self, parent: tk.Widget, label: str, value: str
    ) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=1)
        tk.Label(
            row,
            text=label,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            width=15,
            anchor="w",
        ).pack(side="left")
        tk.Label(
            row,
            text=value,
            bg=CARD,
            fg=TEXT,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=480,
        ).pack(side="left", fill="x", expand=True)

    def _device_keyboard_adjust(self, parent: tk.Widget) -> None:
        info = self.keyboard.info
        status = self.keyboard.status()
        outer, card = self._card(parent, fill="x", pady=(0, 10))
        self._card_title(card, "Keyboard details")
        self._device_info_row(card, "Model", info.model_name or "Unknown")
        self._device_info_row(card, "Layout", info.type_label)
        self._device_info_row(card, "Channel", info.channel)
        self._device_info_row(card, "Engine", str(status.get("mode", "none")))
        self._device_info_row(card, "Model ID", info.model_id_hex)
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(9, 0))
        self._button(
            row,
            "Open Effects",
            lambda: self._focus_main_page("effects"),
            "primary",
        ).pack(side="left")
        self._button(
            row,
            "Keyboard setup",
            lambda: self._focus_main_page("settings"),
            "secondary",
        ).pack(side="left", padx=(6, 0))

    def _device_controller_adjust(
        self, parent: tk.Widget, device: dict[str, Any]
    ) -> None:
        outer, card = self._card(parent, fill="x", pady=(0, 10))
        self._card_title(
            card,
            "Controller adjustment",
            "The lightbar follows the current frame. 3-zone effects are averaged "
            "to one colour for the single bar.",
        )
        variable = tk.BooleanVar(value=bool(self.settings.direct_rgb_sync))
        self._check(
            card,
            "Sync the current colour to this controller",
            variable,
            lambda: self._set_controller_sync(bool(variable.get())),
        ).pack(fill="x")
        tk.Label(
            card,
            text="Per-controller brightness",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
        ).pack(anchor="w", pady=(10, 0))
        slider = LabeledSlider(
            card,
            "Brightness",
            0,
            100,
            int(getattr(self.settings, "direct_rgb_brightness", 100)),
            self._on_controller_brightness,
            suffix="%",
            label_width=10,
        )
        slider.pack(fill="x", pady=(1, 6))
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(2, 0))
        self._button(row, "Test red", self._test_direct_rgb, "secondary").pack(
            side="left"
        )
        self._button(row, "Rescan", self._rescan_devices, "ghost").pack(
            side="left", padx=(6, 0)
        )
        tk.Label(
            card,
            text=(
                "Brightness is applied only to this output path. Games may also "
                "write to the lightbar; the last app to send a colour wins."
            ),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=560,
        ).pack(fill="x", pady=(8, 0))

    def _device_openrgb_adjust(
        self, parent: tk.Widget, device: dict[str, Any]
    ) -> None:
        outer, card = self._card(parent, fill="x", pady=(0, 10))
        self._card_title(
            card,
            "OpenRGB device adjustment",
            "Each OpenRGB device can be paused independently. The OpenRGB server "
            "is shared by every device in this section.",
        )
        variable = tk.BooleanVar(value=bool(device.get("enabled", True)))
        self._check(
            card,
            f"Send {APP_NAME} colours to this device",
            variable,
            lambda: self._set_openrgb_device_enabled(device, bool(variable.get())),
        ).pack(fill="x")
        status = self.rgb_sync.status()
        self._device_info_row(card, "Server", f"{status.get('host')}:{status.get('port')}")
        self._device_info_row(card, "State", str(status.get("detail", "")))
        self._device_info_row(
            card, "Device ID", str(device.get("openrgb_identifier", ""))
        )
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(9, 0))
        self._button(
            row,
            "Test OpenRGB server",
            lambda: self._test_openrgb_async(
                self.settings.openrgb_host, self.settings.openrgb_port
            ),
            "secondary",
        ).pack(side="left")
        self._button(
            row, "Open OpenRGB setup", self._open_openrgb_setup, "ghost"
        ).pack(side="left", padx=(6, 0))

    def _device_bluetooth_adjust(
        self, parent: tk.Widget, device: dict[str, Any]
    ) -> None:
        outer, card = self._card(parent, fill="x", pady=(0, 10))
        self._card_title(
            card,
            "Bluetooth strip adjustment",
            "The strip is whole-strip RGB, so a three-zone frame is averaged "
            "before it is sent.",
        )
        variable = tk.BooleanVar(value=bool(self.settings.ble_strip_sync))
        self._check(
            card,
            "Sync the current colour to this strip",
            variable,
            lambda: self._set_ble_sync(bool(variable.get())),
        ).pack(fill="x")
        self._device_info_row(card, "Address", self.settings.ble_strip_address or "-")
        self._device_info_row(
            card,
            "Protocol",
            ble_protocol_label(self.settings.ble_strip_protocol),
        )
        status = self.ble_sync.status()
        self._device_info_row(card, "State", str(status.get("detail", "")))
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(9, 0))
        self._button(row, "Test red", self._test_ble_colour, "secondary").pack(
            side="left"
        )
        self._button(row, "Change strip", self._open_ble_setup, "ghost").pack(
            side="left", padx=(6, 0)
        )

    def _device_generic_adjust(
        self, parent: tk.Widget, device: dict[str, Any]
    ) -> None:
        outer, card = self._card(parent, fill="x", pady=(0, 10))
        self._card_title(
            card,
            "Windows-detected device",
            f"Windows reports this device and its driver, but {APP_NAME} does "
            "not have a direct lighting protocol for it. OpenRGB or the vendor "
            "app is the control path.",
        )
        self._device_info_row(card, "Type", str(device.get("type_label", "")))
        self._device_info_row(card, "Source", str(device.get("source", "")))
        self._device_info_row(
            card, "Manufacturer", str(device.get("manufacturer", "")) or "-"
        )
        self._device_info_row(
            card, "Hardware ID", str(device.get("device_id", "")) or "-"
        )
        self._device_info_row(
            card, "Driver", str(device.get("service", "")) or "-"
        )
        self._device_info_row(
            card, "Control", str(device.get("control", "OpenRGB or vendor app"))
        )
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(9, 0))
        self._button(
            row, "Open OpenRGB setup", self._open_openrgb_setup, "secondary"
        ).pack(side="left")
        self._button(
            row,
            "Copy hardware ID",
            lambda d=device: self._copy_device_id(d),
            "ghost",
        ).pack(side="left", padx=(6, 0))
        self._button(
            row, "Open Device Manager", self._open_device_manager, "ghost"
        ).pack(side="left", padx=(6, 0))

    # ------------------------------------------------------------------
    # Device actions
    # ------------------------------------------------------------------
    def _focus_main_page(self, name: str) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass
        self.show_page(name)

    def _rescan_devices(self) -> None:
        self.device_discovery.refresh()
        self.direct_rgb_sync.refresh()
        if self.settings.openrgb_sync:
            rgb = self.rgb_sync.status()
            if str(rgb.get("state")) in {"error", "unavailable"}:
                self.rgb_sync.reconnect()
        self._devices_signature_cache = None
        self._refresh_devices_page(force=True)
        self._set_status("Rescanning Windows and RGB devices...", WARNING)
        self.root.after(1200, lambda: self._refresh_devices_page(force=True))

    def _set_controller_sync(self, enabled: bool) -> None:
        try:
            self.direct_rgb_var.set(bool(enabled))
        except Exception:
            self.settings.direct_rgb_sync = bool(enabled)
        self._on_direct_rgb_toggle()
        self._devices_signature_cache = None
        self._refresh_devices_page(force=True)

    def _on_controller_brightness(self, value: int) -> None:
        self.settings.direct_rgb_brightness = max(0, min(100, int(value)))
        self.direct_rgb_sync.repaint()
        self._schedule_save()

    def _set_openrgb_device_enabled(
        self, device: dict[str, Any], enabled: bool
    ) -> None:
        identifier = str(device.get("openrgb_identifier", ""))
        if not identifier:
            return
        disabled = list(self.settings.openrgb_disabled_devices)
        if enabled:
            disabled = [item for item in disabled if item != identifier]
        elif identifier not in disabled:
            disabled.append(identifier)
        self.settings.openrgb_disabled_devices = disabled
        self.settings.normalise()
        self.rgb_sync.refresh()
        self._schedule_save()
        self._devices_signature_cache = None
        self._refresh_devices_page(force=True)

    def _toggle_openrgb_device(self, device: dict[str, Any]) -> None:
        self._set_openrgb_device_enabled(
            device, not bool(device.get("enabled", True))
        )

    def _set_ble_sync(self, enabled: bool) -> None:
        try:
            self.ble_strip_var.set(bool(enabled))
        except Exception:
            self.settings.ble_strip_sync = bool(enabled)
        self._on_ble_toggle()
        self._devices_signature_cache = None
        self._refresh_devices_page(force=True)

    def _scroll_settings_to(self, widget: tk.Widget | None) -> None:
        self._focus_main_page("settings")

        def scroll() -> None:
            if widget is None or not hasattr(self, "settings_scroll"):
                return
            try:
                canvas = self.settings_scroll.canvas
                inner = self.settings_scroll.inner
                canvas.update_idletasks()
                total = max(1, inner.winfo_height())
                target = max(0, widget.winfo_y() - 18)
                canvas.yview_moveto(max(0.0, min(1.0, target / total)))
            except Exception:
                log.debug("Could not scroll to the settings card", exc_info=True)

        self.root.after(80, scroll)

    def _open_openrgb_setup(self) -> None:
        self._scroll_settings_to(getattr(self, "openrgb_settings_card", None))
        self._set_status("OpenRGB setup is in Settings", ACCENT)

    def _open_ble_setup(self) -> None:
        self._scroll_settings_to(getattr(self, "ble_settings_card", None))
        self.root.after(350, self._scan_ble_devices)

    def _copy_device_id(self, device: dict[str, Any]) -> None:
        value = str(device.get("device_id", ""))
        if not value:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self._set_status("Hardware ID copied", SUCCESS)
        except Exception:
            log.debug("Could not copy hardware ID", exc_info=True)

    def _open_device_manager(self) -> None:
        try:
            subprocess.Popen(["mmc.exe", "devmgmt.msc"])
        except Exception as exc:
            messagebox.showwarning(
                "Device Manager",
                f"Could not open Device Manager:\n\n{exc}",
                parent=self.root,
            )

    # ------------------------------------------------------------------
    # Settings page
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> None:
        page = self._new_page("settings")
        self._page_header(
            page,
            "Settings",
            "Changes save automatically. Most settings take effect immediately.",
        )
        scroll = ScrollFrame(page, bg=BG)
        scroll.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        self.settings_scroll = scroll
        inner = scroll.inner

        startup_outer, startup = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(startup, "Startup & window")
        self.startup_var = tk.BooleanVar(value=self.settings.start_with_windows)
        self._check(
            startup,
            "Start with Windows (tray only, elevated, no UAC prompt)",
            self.startup_var,
            self._on_startup_toggle,
        ).pack(fill="x")
        tk.Label(
            startup,
            text="The close button always hides the app to the tray. Use Exit in the tray menu to quit.",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x", pady=(2, 4))
        self.start_minimized_var = tk.BooleanVar(value=self.settings.start_minimized)
        self._check(
            startup, "Start minimized in the tray",
            self.start_minimized_var, self._on_behavior_check
        ).pack(fill="x")
        self.restore_mode_var = tk.BooleanVar(value=self.settings.restore_last_mode)
        self._check(
            startup, "Restore the last mode when the app starts",
            self.restore_mode_var, self._on_behavior_check
        ).pack(fill="x")
        self.power_exit_var = tk.BooleanVar(value=self.settings.power_off_on_exit)
        self._check(
            startup, "Turn the keyboard backlight off when the app exits",
            self.power_exit_var, self._on_behavior_check
        ).pack(fill="x")
        self.low_overhead_var = tk.BooleanVar(
            value=bool(getattr(self.settings, "low_overhead_mode", True))
        )
        self._check(
            startup,
            "Gaming / low-overhead mode (below-normal CPU priority & RAM trim in tray)",
            self.low_overhead_var,
            self._on_low_overhead_toggle,
        ).pack(fill="x")

        shortcuts_outer, shortcuts_card = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            shortcuts_card,
            "Keyboard shortcuts",
            "Global shortcuts work anytime while the app is open, even in tray mode or games. "
            "Windows does not expose the laptop hardware Fn key to apps, so the defaults use "
            "Ctrl+Alt with A, S, Space and Z — click Change to bind any shortcut you like.",
        )
        self.shortcuts_enabled_var = tk.BooleanVar(
            value=bool(getattr(self.settings, "shortcuts_enabled", True))
        )
        self._check(
            shortcuts_card,
            "Enable global keyboard shortcuts",
            self.shortcuts_enabled_var,
            self._on_shortcuts_toggle,
        ).pack(fill="x", pady=(0, 6))
        self._shortcut_value_labels = {}
        self._shortcut_status_labels = {}
        for action_id, action_label, _default_combo in SHORTCUT_ACTIONS:
            srow = tk.Frame(shortcuts_card, bg=CARD)
            srow.pack(fill="x", pady=3)
            tk.Label(
                srow,
                text=action_label,
                bg=CARD,
                fg=TEXT,
                font=(FONT, 9),
                width=30,
                anchor="w",
            ).pack(side="left")
            combo_lbl = tk.Label(
                srow,
                text=self.settings.shortcuts.get(action_id) or "Not set",
                bg=BG_ALT,
                fg=ACCENT,
                font=(FONT_MONO, 9),
                width=16,
                padx=8,
                pady=3,
                anchor="center",
                highlightthickness=1,
                highlightbackground=BORDER,
            )
            combo_lbl.pack(side="left", padx=(4, 6))
            self._shortcut_value_labels[action_id] = combo_lbl
            self._button(
                srow,
                "Change",
                lambda a=action_id: self._open_shortcut_capture(a),
                "secondary",
            ).pack(side="left")
            self._button(
                srow,
                "Clear",
                lambda a=action_id: self._clear_shortcut(a),
                "ghost",
            ).pack(side="left", padx=(4, 0))
            st_lbl = tk.Label(
                srow,
                text="",
                bg=CARD,
                fg=MUTED,
                font=(FONT, 8),
                anchor="w",
            )
            st_lbl.pack(side="left", padx=(8, 0), fill="x", expand=True)
            self._shortcut_status_labels[action_id] = st_lbl

        shortcuts_btn_row = tk.Frame(shortcuts_card, bg=CARD)
        shortcuts_btn_row.pack(fill="x", pady=(8, 0))
        self._button(
            shortcuts_btn_row,
            "Reset default shortcuts",
            self._reset_shortcuts,
            "secondary",
        ).pack(side="left")
        tk.Label(
            shortcuts_btn_row,
            text="Defaults: Ctrl+Alt+A (Audio), Ctrl+Alt+S (Screen), Ctrl+Alt+Space (Next colour), Ctrl+Alt+Z (Next pattern).",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
        ).pack(side="left", padx=(10, 0), fill="x", expand=True)
        self._refresh_shortcut_rows()

        layout_outer, layout_card = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            layout_card,
            "Device setup",
            f"{APP_NAME} detects the laptop keyboard automatically. You can override the "
            "lighting layout if you want a different look or want 3-zone colours on "
            "OpenRGB devices.",
        )
        self._layout_map = {
            "Auto-detect (recommended)": "auto",
            "Single-zone": "single",
            "3-zone (experimental)": "triple",
        }
        self.layout_var = tk.StringVar()
        for label, key in self._layout_map.items():
            if key == self.settings.keyboard_layout:
                self.layout_var.set(label)
                break
        else:
            self.layout_var.set("Auto-detect (recommended)")
        layout_row = tk.Frame(layout_card, bg=CARD)
        layout_row.pack(fill="x")
        self.layout_combo = self._combo(
            layout_row,
            list(self._layout_map.keys()),
            self.layout_var,
            None,
            width=30,
        )
        self.layout_combo.pack(side="left", fill="x", expand=True)
        self._button(
            layout_row, "Save layout", self._save_layout, "secondary"
        ).pack(side="left", padx=(6, 0))
        self.layout_detected_label = tk.Label(
            layout_card,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        )
        self.layout_detected_label.pack(fill="x", pady=(6, 0))
        tk.Label(
            layout_card,
            text=(
                f"Restart {APP_NAME} after changing this setting. A single-zone laptop "
                "can still use the 3-zone layout: the keyboard shows the averaged "
                "colour, while OpenRGB devices can receive the separate zone colours."
            ),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x", pady=(3, 0))

        typing_outer, typing = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            typing,
            "Typing & idle",
            "The typing reaction uses a global low-level keyboard hook. It does not record what you type.",
        )
        self.typing_mode_desc = tk.StringVar()
        self._typing_mode_controls(typing)
        tk.Label(
            typing,
            textvariable=self.typing_mode_desc,
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x", pady=(2, 0))
        self._refresh_typing_mode()
        idle_row = tk.Frame(typing, bg=CARD)
        idle_row.pack(fill="x", pady=(5, 0))
        self.idle_dim_var = tk.BooleanVar(value=self.settings.idle_dim_enabled)
        self._check(
            idle_row, "Dim after", self.idle_dim_var, self._on_idle_check
        ).pack(side="left")
        self.idle_dim_minutes_var = tk.StringVar(value=str(self.settings.idle_dim_minutes))
        self._spinbox(
            idle_row, self.idle_dim_minutes_var, 1, 240, self._on_idle_minutes
        ).pack(side="left", padx=(6, 5))
        tk.Label(idle_row, text="minutes idle", bg=CARD, fg=MUTED, font=(FONT, 9)).pack(
            side="left"
        )
        idle_row2 = tk.Frame(typing, bg=CARD)
        idle_row2.pack(fill="x", pady=(3, 0))
        self.idle_off_var = tk.BooleanVar(value=self.settings.idle_off_enabled)
        self._check(
            idle_row2, "Turn off after", self.idle_off_var, self._on_idle_check
        ).pack(side="left")
        self.idle_off_minutes_var = tk.StringVar(value=str(self.settings.idle_off_minutes))
        self._spinbox(
            idle_row2, self.idle_off_minutes_var, 1, 480, self._on_idle_minutes
        ).pack(side="left", padx=(6, 5))
        tk.Label(idle_row2, text="minutes idle", bg=CARD, fg=MUTED, font=(FONT, 9)).pack(
            side="left"
        )

        engine_outer, engine = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            engine,
            "Keyboard engine",
            (
                "Auto uses the 3-zone WMI path when CLEVOMOF.dll is registered, "
                "then falls back to the DLL or the official CLI."
                if ZONE_EDITION
                else "Direct DLL is the fast path used by audio and screen sync. The official CLI is a fallback."
            ),
        )
        self._engine_map = {
            "Auto (recommended)": "auto",
            "Direct DLL (fastest)": "direct",
            "Official CLI (fallback)": "cli",
        }
        if ZONE_EDITION:
            self._engine_map["3-zone WMI (CLEVO)"] = "wmi"
        self.engine_var = tk.StringVar()
        for label, key in self._engine_map.items():
            if key == self.settings.color_engine:
                self.engine_var.set(label)
                break
        else:
            self.engine_var.set("Auto (recommended)")
        engine_row = tk.Frame(engine, bg=CARD)
        engine_row.pack(fill="x")
        self.engine_combo = self._combo(
            engine_row,
            list(self._engine_map.keys()),
            self.engine_var,
            None,
            width=28,
        )
        self.engine_combo.pack(side="left", fill="x", expand=True)
        self._button(
            engine_row, "Apply engine", self._apply_engine, "secondary"
        ).pack(side="left", padx=(6, 0))
        self.engine_info_label = tk.Label(
            engine,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=640,
        )
        self.engine_info_label.pack(fill="x", pady=(7, 0))
        self._button(
            engine, "Open engine folder", self._open_engine_folder, "ghost",
            fill="x", pady=(6, 0)
        )

        sync_outer, sync = self._card(inner, fill="x", pady=(0, 10))
        self.openrgb_settings_card = sync_outer
        self._card_title(
            sync,
            "Other RGB devices (OpenRGB)",
            "Mirror the keyboard's current colour to every device that OpenRGB "
            "is controlling. OpenRGB must be running with its SDK server enabled.",
        )
        self.openrgb_var = tk.BooleanVar(value=self.settings.openrgb_sync)
        self._check(
            sync,
            "Sync colour to OpenRGB devices",
            self.openrgb_var,
            self._on_openrgb_toggle,
        ).pack(fill="x")
        sync_row = tk.Frame(sync, bg=CARD)
        sync_row.pack(fill="x", pady=(6, 0))
        tk.Label(
            sync_row, text="Server", bg=CARD, fg=MUTED, font=(FONT, 9)
        ).pack(side="left")
        self.openrgb_host_var = tk.StringVar(value=self.settings.openrgb_host)
        self.openrgb_port_var = tk.StringVar(value=str(self.settings.openrgb_port))
        host_entry = tk.Entry(
            sync_row,
            textvariable=self.openrgb_host_var,
            width=18,
            bg=BG_ALT,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT_MONO, 9),
        )
        host_entry.pack(side="left", padx=(7, 4), ipady=3)
        host_entry.bind("<Return>", lambda _e: self._apply_openrgb_settings())
        self._spinbox(
            sync_row,
            self.openrgb_port_var,
            1,
            65535,
            self._apply_openrgb_settings,
        ).pack(side="left", padx=(0, 6))
        self._button(
            sync_row,
            "Save & test",
            self._apply_openrgb_settings,
            "secondary",
        ).pack(side="left")
        self._button(
            sync_row,
            "Open OpenRGB",
            lambda: webbrowser.open(OPENRGB_INSTALL_URL),
            "ghost",
        ).pack(side="left", padx=(6, 0))
        mode_row = tk.Frame(sync, bg=CARD)
        mode_row.pack(fill="x", pady=(6, 0))
        tk.Label(
            mode_row, text="Colour layout", bg=CARD, fg=MUTED, font=(FONT, 9)
        ).pack(side="left")
        self._openrgb_zone_map = {
            "Auto (split when 3-zone)": "auto",
            "Single colour": "average",
            "Split left → right": "split",
        }
        self.openrgb_zone_var = tk.StringVar()
        for label, key in self._openrgb_zone_map.items():
            if key == self.settings.openrgb_zone_mode:
                self.openrgb_zone_var.set(label)
                break
        else:
            self.openrgb_zone_var.set("Auto (split when 3-zone)")
        self.openrgb_zone_combo = self._combo(
            mode_row,
            list(self._openrgb_zone_map.keys()),
            self.openrgb_zone_var,
            self._on_openrgb_zone_mode,
            width=28,
        )
        self.openrgb_zone_combo.pack(side="left", fill="x", expand=True, padx=(7, 0))
        self.openrgb_status_label = tk.Label(
            sync,
            text=(
                "OpenRGB sync is off."
                if not self.settings.openrgb_sync
                else "Waiting for the OpenRGB bridge…"
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        )
        self.openrgb_status_label.pack(fill="x", pady=(7, 0))
        tk.Label(
            sync,
            text=(
                "Setup: install OpenRGB, enable Settings → SDK Server in OpenRGB, "
                "then turn this on. Auto mirrors one colour in single-zone layout "
                "and splits the current left/centre/right colours across each "
                "OpenRGB device in 3-zone layout. Use Single colour if a device "
                "looks wrong; LED order varies between models. A failed connection "
                "is not retried automatically; use Save & test after starting "
                "OpenRGB. It never blocks lighting."
            ),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x", pady=(4, 0))

        direct_outer, direct = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            direct,
            "Controller lightbar (direct)",
            "Detect a Sony DualShock 4 over USB or Bluetooth and mirror the "
            "keyboard's current colour to its lightbar directly. This path does "
            "not need OpenRGB or the OpenRGB SDK server.",
        )
        self.direct_rgb_var = tk.BooleanVar(value=self.settings.direct_rgb_sync)
        self._check(
            direct,
            "Sync the controller lightbar with the keyboard",
            self.direct_rgb_var,
            self._on_direct_rgb_toggle,
        ).pack(fill="x")
        direct_row = tk.Frame(direct, bg=CARD)
        direct_row.pack(fill="x", pady=(6, 0))
        self._button(
            direct_row, "Test red", self._test_direct_rgb, "secondary"
        ).pack(side="left")
        self._button(
            direct_row, "Rescan", self._rescan_direct_rgb, "ghost"
        ).pack(side="left", padx=(6, 0))
        self.direct_rgb_status_label = tk.Label(
            direct,
            text=(
                "Looking for a DualShock 4 controller…"
                if self.settings.direct_rgb_sync
                else "Controller lightbar sync is off."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        )
        self.direct_rgb_status_label.pack(fill="x", pady=(7, 0))
        tk.Label(
            direct,
            text=(
                "DualShock 4 is supported directly today over both USB and "
                "Bluetooth. Other controllers and RGB devices are still handled "
                "through OpenRGB above. 3-zone effects are averaged for the "
                "single lightbar. Games may also write to the lightbar; the last "
                "app to send a colour wins."
            ),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x", pady=(4, 0))

        tray_outer, tray_card = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            tray_card,
            "System tray menu",
            "Choose which effects appear when you right-click the tray icon. "
            "The tray stays compact while the full Effects page keeps every effect.",
        )
        self.tray_effects_summary = tk.Label(
            tray_card,
            text="",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        )
        self.tray_effects_summary.pack(fill="x", pady=(0, 6))
        self._button(
            tray_card,
            "Choose tray effects…",
            self._open_tray_effects_dialog,
            "secondary",
        ).pack(anchor="w")
        self._refresh_tray_effects_summary()

        ble_outer, ble = self._card(inner, fill="x", pady=(0, 10))
        self.ble_settings_card = ble_outer
        self._card_title(
            ble,
            "Bluetooth LED strip",
            "Mirror the keyboard's current colour to a whole-strip Bluetooth "
            "controller. Scan, choose the device, then turn sync on.",
        )
        self.ble_strip_var = tk.BooleanVar(value=self.settings.ble_strip_sync)
        self._check(
            ble,
            "Sync colour to a Bluetooth LED strip",
            self.ble_strip_var,
            self._on_ble_toggle,
        ).pack(fill="x")

        saved_address = self.settings.ble_strip_address.strip()
        saved_name = self.settings.ble_strip_name.strip() or "Saved strip"
        saved_label = (
            f"{saved_name} — {saved_address} (saved)" if saved_address else ""
        )
        if saved_address:
            self._ble_device_map[saved_label] = saved_address
            self._ble_device_names[saved_address] = self.settings.ble_strip_name.strip()
        scan_row = tk.Frame(ble, bg=CARD)
        scan_row.pack(fill="x", pady=(6, 0))
        self._button(
            scan_row, "Scan", self._scan_ble_devices, "secondary"
        ).pack(side="left")
        self.ble_device_var = tk.StringVar(
            value=saved_label or "Scan for a nearby Bluetooth strip"
        )
        self.ble_device_combo = self._combo(
            scan_row,
            [saved_label] if saved_label else ["Scan for a nearby Bluetooth strip"],
            self.ble_device_var,
            self._on_ble_device_selected,
            width=36,
        )
        self.ble_device_combo.pack(side="left", fill="x", expand=True, padx=(7, 0))

        ble_mode_row = tk.Frame(ble, bg=CARD)
        ble_mode_row.pack(fill="x", pady=(6, 0))
        tk.Label(
            ble_mode_row, text="Protocol", bg=CARD, fg=MUTED, font=(FONT, 9)
        ).pack(side="left")
        self._ble_protocol_map = {
            "Auto detect": "auto",
            "Triones / Happy Lighting": BLE_TRIONES,
            "ELK-BLEDOM / Lotus Lantern": BLE_ELK,
        }
        self.ble_protocol_var = tk.StringVar()
        for label, key in self._ble_protocol_map.items():
            if key == self.settings.ble_strip_protocol:
                self.ble_protocol_var.set(label)
                break
        else:
            self.ble_protocol_var.set("Auto detect")
        self._combo(
            ble_mode_row,
            list(self._ble_protocol_map.keys()),
            self.ble_protocol_var,
            self._on_ble_protocol_changed,
            width=24,
        ).pack(side="left", fill="x", expand=True, padx=(7, 0))
        self._button(
            ble_mode_row, "Save & connect", self._apply_ble_settings, "secondary"
        ).pack(side="left", padx=(6, 0))
        self._button(
            ble_mode_row, "Test red", self._test_ble_colour, "ghost"
        ).pack(side="left", padx=(6, 0))

        self.ble_status_label = tk.Label(
            ble,
            text=(
                "Bluetooth strip sync is off."
                if not self.settings.ble_strip_sync
                else "Waiting for the Bluetooth strip…"
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        )
        self.ble_status_label.pack(fill="x", pady=(7, 0))
        tk.Label(
            ble,
            text=(
                "Scan while the phone app is disconnected. Auto detect uses the "
                "GATT profile (FFD5 = Triones, FFF0 = ELK/Lotus). The strip is "
                "one colour zone, so 3-zone effects are averaged before sending. "
                "If no Bluetooth device appears, the controller may be a Wi-Fi / "
                "Smart Life model instead; in that case this card cannot control it."
            ),
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x", pady=(4, 0))

        diag_outer, diag = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            diag,
            "Diagnostics",
            "Create a report with hardware, audio, screen and log details.",
        )
        diag_row = tk.Frame(diag, bg=CARD)
        diag_row.pack(fill="x")
        self._button(
            diag_row, "Run diagnostics", self._run_diagnostics, "primary"
        ).pack(side="left", padx=(0, 6))
        self._button(
            diag_row, "Open report", lambda: self._open_path(DIAGNOSTICS_FILE), "secondary"
        ).pack(side="left", padx=(0, 6))
        self._button(
            diag_row, "Open log", lambda: self._open_path(log_path()), "secondary"
        ).pack(side="left", padx=(0, 6))
        self._button(
            diag_row, "Open data folder", lambda: self._open_path(DATA_DIR), "secondary"
        ).pack(side="left")
        self.diag_status = tk.Label(
            diag,
            text="",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
            wraplength=640,
        )
        self.diag_status.pack(fill="x", pady=(6, 0))

        about_outer, about = self._card(inner, fill="x")
        self._card_title(about, "About")
        tk.Label(
            about,
            text=f"{APP_NAME} {APP_VERSION}  ·  engine {ENGINE_VERSION}",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        ).pack(fill="x")
        self._button(
            about, "Open the About page", lambda: self.show_page("about"), "ghost",
            fill="x", pady=(7, 0)
        )

        tk.Label(
            inner,
            text=f"Settings file: {self.store.path}",
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
        ).pack(fill="x", padx=2, pady=(4, 10))

    def _spinbox(
        self,
        parent: tk.Widget,
        variable: tk.StringVar,
        from_: int,
        to: int,
        command: Callable[[], None],
    ) -> tk.Spinbox:
        return tk.Spinbox(
            parent,
            from_=from_,
            to=to,
            textvariable=variable,
            width=5,
            command=command,
            bg=BG_ALT,
            fg=TEXT,
            buttonbackground=CARD_HOVER,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT, 9),
        )

    def _on_startup_toggle(self) -> None:
        self._apply_startup_setting(bool(self.startup_var.get()))

    def _typing_mode_controls(self, parent: tk.Widget) -> tk.Frame:
        """Build the shared Off / On / Always On buttons.

        The same controls appear on the Effects page and the Settings page, so
        they are easy to find and stay in sync.
        """
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 3))
        for value, label in (("off", "Off"), ("on", "On"), ("always", "Always On")):
            button = tk.Button(
                row,
                text=label,
                command=lambda v=value: self._set_typing_mode(v),
                bg=CARD_HOVER,
                fg=TEXT,
                activebackground=ACCENT_HOVER,
                activeforeground="#07131f",
                relief="flat",
                bd=0,
                padx=14,
                pady=6,
                font=(FONT_SEMI, 9),
                cursor="hand2",
            )
            button.pack(side="left", padx=(0, 6))
            self._typing_mode_buttons.setdefault(value, []).append(button)
        self._refresh_typing_mode()
        return row

    def _set_typing_mode(self, mode: str) -> None:
        if mode not in {"off", "on", "always"}:
            mode = "always"
        self.typing_mode_var.set(mode)
        self.settings.typing_mode = mode
        self.settings.typing_pulse = mode != "off"
        if mode != "off" and not self.hooks.keyboard.available:
            self.hooks.keyboard.start()
        self._refresh_typing_mode()
        self._schedule_save()

    def _refresh_typing_mode(self) -> None:
        mode = self.typing_mode_var.get()
        for value, buttons in self._typing_mode_buttons.items():
            for button in buttons:
                if value == mode:
                    button.configure(
                        bg=ACCENT,
                        fg="#07131f",
                        activebackground=ACCENT_HOVER,
                        activeforeground="#07131f",
                    )
                else:
                    button.configure(
                        bg=CARD_HOVER,
                        fg=TEXT,
                        activebackground=BORDER,
                        activeforeground=TEXT,
                    )
        descriptions = {
            "off": "Typing reaction is off. The keyboard keeps the current colour/effect.",
            "on": "Classic white flash: after two quick key presses the keyboard flashes "
                  "white at brightness level 2–4, then returns to the current effect. "
                  "Audio Sync and Screen Sync are not interrupted.",
            "always": "Always On: idle at brightness level 2; each key press brightens the "
                      "current colour/effect to level 4. It stays bright while you type and "
                      "returns to level 2 after 0.8 s. No white flash. Audio Sync and Screen "
                      "Sync are not interrupted.",
        }
        if hasattr(self, "typing_mode_desc"):
            self.typing_mode_desc.set(descriptions.get(mode, descriptions["always"]))

    def _on_behavior_check(self) -> None:
        self.settings.start_minimized = bool(self.start_minimized_var.get())
        self.settings.restore_last_mode = bool(self.restore_mode_var.get())
        self.settings.power_off_on_exit = bool(self.power_exit_var.get())
        self._schedule_save()

    def _on_low_overhead_toggle(self) -> None:
        enabled = bool(self.low_overhead_var.get())
        self.settings.low_overhead_mode = enabled
        apply_gaming_priority(enabled)
        if enabled:
            trim_working_set()
        self._schedule_save()
        self._set_status(
            "Gaming / low-overhead mode on" if enabled else "Normal CPU priority",
            SUCCESS if enabled else MUTED,
        )

    # ------------------------------------------------------------------
    # Global keyboard shortcuts
    # ------------------------------------------------------------------
    def _on_shortcuts_toggle(self) -> None:
        enabled = bool(self.shortcuts_enabled_var.get())
        self.settings.shortcuts_enabled = enabled
        self.shortcuts.update_bindings(self.settings.shortcuts, enabled=enabled)
        self._schedule_save()
        self.root.after(80, self._refresh_shortcut_rows)
        self._set_status(
            "Global shortcuts enabled" if enabled else "Global shortcuts disabled",
            ACCENT if enabled else MUTED,
        )

    def _refresh_shortcut_rows(self) -> None:
        statuses = self.shortcuts.statuses()
        enabled = bool(getattr(self.settings, "shortcuts_enabled", True))
        for action_id, _label, _default in SHORTCUT_ACTIONS:
            combo = self.settings.shortcuts.get(action_id, "")
            val_lbl = self._shortcut_value_labels.get(action_id)
            if val_lbl is not None:
                val_lbl.configure(
                    text=combo or "Not set",
                    fg=ACCENT if (combo and enabled) else DIM,
                )
            st_lbl = self._shortcut_status_labels.get(action_id)
            if st_lbl is None:
                continue
            state = statuses.get(action_id, "idle")
            if not enabled:
                st_lbl.configure(text="Disabled", fg=DIM)
            elif not combo:
                st_lbl.configure(text="Unassigned", fg=DIM)
            elif state == "active":
                st_lbl.configure(text="Active", fg=SUCCESS)
            elif state == "conflict":
                st_lbl.configure(text="In use by another app / duplicate", fg=WARNING)
            elif state == "invalid":
                st_lbl.configure(text="Invalid shortcut", fg=DANGER)
            else:
                st_lbl.configure(text="Ready", fg=MUTED)

    def _open_shortcut_capture(self, action_id: str) -> None:
        if self._shortcut_capture_window is not None:
            try:
                self._shortcut_capture_window.destroy()
            except Exception:
                pass
            self._shortcut_capture_window = None
        action_label = next(
            (label for aid, label, _d in SHORTCUT_ACTIONS if aid == action_id),
            action_id,
        )
        win = tk.Toplevel(self.root)
        self._shortcut_capture_window = win
        win.title("Set keyboard shortcut")
        win.configure(bg=CARD)
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        frame = tk.Frame(win, bg=CARD, padx=22, pady=18)
        frame.pack(fill="both", expand=True)
        tk.Label(
            frame,
            text=action_label,
            bg=CARD,
            fg=TEXT,
            font=(FONT_SEMI, 12),
        ).pack(anchor="w")
        tk.Label(
            frame,
            text=(
                "Press the new shortcut combination now (for example Ctrl+Alt+A or F9).\n"
                "Must include Ctrl, Alt, Win, or a function key (F1–F24).\n"
                "Press Esc alone to cancel."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
        ).pack(anchor="w", pady=(6, 10))
        feedback = tk.Label(
            frame,
            text="Waiting for key press…",
            bg=BG_ALT,
            fg=ACCENT,
            font=(FONT_MONO, 10),
            padx=12,
            pady=8,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        feedback.pack(fill="x")

        def close_capture() -> None:
            self._shortcut_capture_window = None
            try:
                win.grab_release()
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass

        def on_key(event: Any) -> str:
            keysym = str(getattr(event, "keysym", "") or "")
            state = int(getattr(event, "state", 0) or 0)
            if keysym == "Escape" and not (state & (0x0004 | 0x0008 | 0x20000 | 0x0040 | 0x40000)):
                close_capture()
                return "break"
            combo = shortcut_from_tk_event(event)
            if combo is None:
                feedback.configure(
                    text="Include Ctrl, Alt, Win, or use F1–F24.",
                    fg=WARNING,
                )
                return "break"
            self._apply_shortcut_binding(action_id, combo)
            close_capture()
            return "break"

        win.bind("<KeyPress>", on_key)
        win.protocol("WM_DELETE_WINDOW", close_capture)
        self._button(frame, "Cancel", close_capture, "ghost").pack(
            anchor="e", pady=(10, 0)
        )
        win.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - win.winfo_width()) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - win.winfo_height()) // 2)
        win.geometry(f"+{x}+{y}")
        win.focus_force()

    def _apply_shortcut_binding(self, action_id: str, combo: str) -> None:
        canonical = normalise_shortcut(combo)
        if not canonical:
            return
        for other_id, existing in list(self.settings.shortcuts.items()):
            if other_id != action_id and existing == canonical:
                self.settings.shortcuts[other_id] = ""
        self.settings.shortcuts[action_id] = canonical
        self.shortcuts.update_bindings(
            self.settings.shortcuts, enabled=self.settings.shortcuts_enabled
        )
        self._schedule_save()
        self.root.after(80, self._refresh_shortcut_rows)
        self._set_status(f"Shortcut set: {canonical}", ACCENT)

    def _clear_shortcut(self, action_id: str) -> None:
        self.settings.shortcuts[action_id] = ""
        self.shortcuts.update_bindings(
            self.settings.shortcuts, enabled=self.settings.shortcuts_enabled
        )
        self._schedule_save()
        self.root.after(80, self._refresh_shortcut_rows)

    def _reset_shortcuts(self) -> None:
        self.settings.shortcuts = dict(DEFAULT_SHORTCUTS)
        self.shortcuts.update_bindings(
            self.settings.shortcuts, enabled=self.settings.shortcuts_enabled
        )
        self._schedule_save()
        self.root.after(80, self._refresh_shortcut_rows)
        self._set_status("Default shortcuts restored", ACCENT)

    def _on_global_shortcut(self, action_id: str) -> None:
        if self._closing:
            return
        self._ui_queue.put(lambda aid=action_id: self._handle_shortcut(aid))

    def _handle_shortcut(self, action_id: str) -> None:
        if self._closing:
            return
        snap = self.effects.snapshot()
        current_mode = str(snap.get("mode", self.settings.last_mode))
        if action_id == "audio_sync":
            if current_mode == "audio":
                self._start_solid(announce=False)
            else:
                self._start_audio(announce=False)
            return
        if action_id == "screen_sync":
            if current_mode == "screen":
                self._start_solid(announce=False)
            else:
                self._start_screen(announce=False)
            return
        if action_id == "next_solid":
            palette = [rgb for _name, rgb in PRESETS]
            current = tuple(self._solid_rgb)
            if current_mode == "solid" and current in palette:
                idx = (palette.index(current) + 1) % len(palette)
            else:
                idx = 0
            next_name, next_rgb = PRESETS[idx]
            self._start_solid(next_rgb, announce=False)
            self._set_status(f"Solid · {next_name}", SUCCESS)
            return
        if action_id == "next_effect":
            catalog = list(EFFECTS)
            if ZONE_EDITION:
                catalog += list(ZONE_EFFECTS)
            effect_ids = [str(item["id"]) for item in catalog]
            if not effect_ids:
                return
            current_fx = str(snap.get("effect_id") or self.settings.last_effect or "")
            if current_mode == "effect" and current_fx in effect_ids:
                idx = (effect_ids.index(current_fx) + 1) % len(effect_ids)
            else:
                idx = 0
            self._start_effect(effect_ids[idx], announce=False)

    def _on_idle_check(self) -> None:
        self.settings.idle_dim_enabled = bool(self.idle_dim_var.get())
        self.settings.idle_off_enabled = bool(self.idle_off_var.get())
        self._on_idle_minutes()

    def _on_idle_minutes(self) -> None:
        try:
            self.settings.idle_dim_minutes = max(
                1, min(240, int(self.idle_dim_minutes_var.get()))
            )
        except (TypeError, ValueError):
            self.settings.idle_dim_minutes = 5
            self.idle_dim_minutes_var.set("5")
        try:
            self.settings.idle_off_minutes = max(
                1, min(480, int(self.idle_off_minutes_var.get()))
            )
        except (TypeError, ValueError):
            self.settings.idle_off_minutes = 15
            self.idle_off_minutes_var.set("15")
        self._schedule_save()

    def _apply_startup_setting(self, enabled: bool) -> None:
        try:
            apply_startup(enabled)
            self.settings.start_with_windows = enabled
            self._schedule_save()
            self._set_status(
                "Start with Windows enabled (tray)" if enabled else "Start with Windows disabled",
                SUCCESS,
            )
        except Exception as exc:
            log.exception("Could not update startup task")
            self.startup_var.set(not enabled)
            messagebox.showerror(
                "Startup setting",
                "Windows did not accept the elevated startup task.\n\n"
                f"{exc}\n\nThe app is still running; you can try again from Settings.",
                parent=self.root,
            )

    def _save_layout(self) -> None:
        layout = self._layout_map.get(self.layout_var.get(), "auto")
        old = self.settings.keyboard_layout
        self.settings.keyboard_layout = layout
        self._save_now()
        self._update_kb_info()
        if layout == old:
            self._set_status("Keyboard layout unchanged", MUTED)
            return
        active = "3-zone" if ZONE_EDITION else "single-zone"
        detected = self.keyboard.info.type_label
        messagebox.showinfo(
            "Keyboard layout saved",
            f"{APP_NAME} will use this layout after it restarts.\n\n"
            f"Saved preference: {self.layout_var.get()}\n"
            f"Current layout: {active}\n"
            f"Detected keyboard: {detected}\n\n"
            f"Close {APP_NAME} from the tray and open it again to apply the change.",
            parent=self.root,
        )
        self._set_status("Layout saved — restart to apply", WARNING)

    def _apply_engine(self) -> None:
        label = self.engine_var.get()
        mode = self._engine_map.get(label, "auto")
        self.settings.color_engine = mode
        self._save_now()
        try:
            old = self.keyboard
            new = KeyboardController(self.settings, force_mode=mode)
            self.effects.controller = new
            self.keyboard = new
            old.stop()
        except Exception as exc:
            log.exception("Could not switch keyboard engine")
            messagebox.showerror(
                "Keyboard engine", f"Could not switch engine:\n\n{exc}", parent=self.root
            )
            return
        self.effects.refresh()
        self._update_kb_info()
        self._set_status("Engine applied", SUCCESS)

    def _open_engine_folder(self) -> None:
        from .constants import BASE_DIR

        self._open_path(BASE_DIR)

    def _on_openrgb_toggle(self) -> None:
        enabled = bool(self.openrgb_var.get())
        if enabled and not openrgb_package_available():
            self.openrgb_var.set(False)
            self.settings.openrgb_sync = False
            self._schedule_save()
            try:
                self.openrgb_status_label.configure(
                    text=(
                        "OpenRGB support is not included in this build. "
                        "Install openrgb-python to use it."
                    ),
                    fg=DANGER,
                )
            except Exception:
                pass
            messagebox.showwarning(
                "OpenRGB not available",
                "This build does not include the OpenRGB client library, so "
                "sync cannot be enabled.\n\nInstall openrgb-python and restart.",
                parent=self.root,
            )
            return
        self.settings.openrgb_sync = enabled
        self._schedule_save()
        if enabled:
            self.rgb_sync.start()
            self.rgb_sync.reconnect()
            self.effects.refresh()
            self._set_status("OpenRGB sync on", ACCENT)
            # Make one explicit connection test.  On failure the checkbox is
            # turned back off, so a missing OpenRGB install cannot produce a
            # reconnect loop in the background.
            self._test_openrgb_async(
                self.settings.openrgb_host,
                self.settings.openrgb_port,
                disable_on_failure=True,
            )
        else:
            self._set_status("OpenRGB sync off", MUTED)
        try:
            if enabled:
                self.openrgb_status_label.configure(
                    text="Testing the OpenRGB connection…", fg=WARNING
                )
            else:
                self.openrgb_status_label.configure(
                    text="OpenRGB sync is off.", fg=MUTED
                )
        except Exception:
            pass

    def _on_openrgb_zone_mode(self) -> None:
        mode = self._openrgb_zone_map.get(self.openrgb_zone_var.get(), "auto")
        self.settings.openrgb_zone_mode = mode
        self._schedule_save()
        self.effects.refresh()
        # This is a saved preference, not an OpenRGB/library update.  Do not
        # put a transient blue message in the header for it.

    # ------------------------------------------------------------------
    # Direct controller lightbar
    # ------------------------------------------------------------------
    def _on_direct_rgb_toggle(self) -> None:
        enabled = bool(self.direct_rgb_var.get())
        status = self.direct_rgb_sync.status()
        if enabled and not status.get("available"):
            self.direct_rgb_var.set(False)
            self.settings.direct_rgb_sync = False
            self._schedule_save()
            self._set_direct_status(
                "Direct controller support is not included in this build.", DANGER
            )
            messagebox.showwarning(
                "Controller support",
                "This build does not include the HID controller library, so the "
                "lightbar cannot be controlled directly.",
                parent=self.root,
            )
            return
        self.settings.direct_rgb_sync = enabled
        self._schedule_save()
        if enabled:
            self.direct_rgb_sync.start()
            self.direct_rgb_sync.refresh()
            self._set_direct_status("Looking for a DualShock 4 controller…", WARNING)
        else:
            self.direct_rgb_sync.stop()
            self._set_direct_status("Controller lightbar sync is off.", MUTED)

    def _set_direct_status(self, text: str, color: str = MUTED) -> None:
        try:
            self.direct_rgb_status_label.configure(text=text, fg=color)
        except Exception:
            pass

    def _update_direct_status(self) -> None:
        try:
            sync = self.direct_rgb_sync.status()
            state = str(sync.get("state", "idle"))
            detail = str(sync.get("detail", "Waiting for a controller…"))
            if not sync.get("enabled"):
                self._set_direct_status("Controller lightbar sync is off.", MUTED)
            elif state == "syncing":
                self._set_direct_status(detail, SUCCESS)
            elif state in {"error", "unavailable"}:
                self._set_direct_status(detail, DANGER)
            elif state == "no_device":
                self._set_direct_status(detail, MUTED)
            else:
                self._set_direct_status(detail, WARNING)
        except Exception:
            pass

    def _test_direct_rgb(self) -> None:
        if not self.settings.direct_rgb_sync:
            self._set_direct_status(
                "Turn on controller lightbar sync before testing.", WARNING
            )
            return
        if self.direct_rgb_sync.flash((255, 0, 0), 1.5):
            self._set_direct_status("Sending red to the controller lightbar…", SUCCESS)
        else:
            self.direct_rgb_sync.refresh()
            self._set_direct_status(
                "No compatible controller detected yet. Connect a DualShock 4 "
                "over USB or Bluetooth, then press Rescan.",
                WARNING,
            )

    def _rescan_direct_rgb(self) -> None:
        if not self.settings.direct_rgb_sync:
            self._set_direct_status("Controller lightbar sync is off.", MUTED)
            return
        self.direct_rgb_sync.refresh()
        self._set_direct_status("Scanning for a compatible Sony controller…", WARNING)

    # ------------------------------------------------------------------
    # Tray effect chooser
    # ------------------------------------------------------------------
    def _tray_effect_ids(self) -> list[str]:
        return list(self.settings.tray_effects)

    def _all_tray_effects(self) -> list[dict]:
        effects = list(EFFECTS)
        if ZONE_EDITION:
            effects += list(ZONE_EFFECTS)
        return effects

    def _refresh_tray_effects_summary(self) -> None:
        try:
            chosen = [
                effect
                for effect in self._all_tray_effects()
                if effect["id"] in self.settings.tray_effects
            ]
            if not chosen:
                text = (
                    "No effect shortcuts selected. The tray Effects submenu will "
                    "show a disabled placeholder."
                )
            else:
                labels = [str(effect.get("label", effect["id"])) for effect in chosen]
                preview = ", ".join(labels[:5])
                if len(labels) > 5:
                    preview += f" +{len(labels) - 5} more"
                text = f"{len(chosen)} shortcuts: {preview}"
            self.tray_effects_summary.configure(text=text)
        except Exception:
            pass

    def _open_tray_effects_dialog(self) -> None:
        if self._tray_effects_window is not None:
            try:
                self._tray_effects_window.deiconify()
                self._tray_effects_window.lift()
                self._tray_effects_window.focus_force()
            except Exception:
                pass
            return
        window = tk.Toplevel(self.root)
        self._tray_effects_window = window
        window.title(f"{APP_NAME} — Tray effects")
        window.configure(bg=BG)
        window.resizable(True, True)
        window.transient(self.root)
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=16)
        tk.Label(
            body,
            text="Tray effects",
            bg=BG,
            fg=TEXT,
            font=(FONT_SEMI, 16),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            body,
            text=(
                "Pick the quick effects shown in the tray icon's right-click "
                "menu. Changes apply immediately. Your full Effects page is not "
                "changed."
            ),
            bg=BG,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
            anchor="w",
            wraplength=680,
        ).pack(fill="x", pady=(2, 12))

        grid = tk.Frame(body, bg=BG)
        grid.pack(fill="both", expand=True)
        effects = self._all_tray_effects()
        rows = max(1, (len(effects) + 2) // 3)
        for column in range(3):
            grid.grid_columnconfigure(column, weight=1)
        self._tray_effect_vars = {}
        for index, effect in enumerate(effects):
            effect_id = str(effect["id"])
            variable = tk.BooleanVar(value=effect_id in self.settings.tray_effects)
            self._tray_effect_vars[effect_id] = variable
            label = f"{effect_icon(effect_id)}  {effect.get('label', effect_id)}".strip()
            check = ToggleCheck(
                grid,
                label,
                variable,
                command=lambda: self._commit_tray_effects(),
                bg=BG,
                fg=TEXT,
            )
            check.grid(
                row=index % rows,
                column=index // rows,
                sticky="w",
                padx=(0, 18),
                pady=2,
            )

        buttons = tk.Frame(body, bg=BG)
        buttons.pack(fill="x", pady=(14, 0))
        self._button(
            buttons, "Select all", lambda: self._set_all_tray_effects(True), "secondary"
        ).pack(side="left")
        self._button(
            buttons, "Reset defaults", self._reset_tray_effects, "secondary"
        ).pack(side="left", padx=(6, 0))
        self._button(buttons, "Close", lambda: self._close_tray_effects_dialog(), "primary").pack(
            side="right"
        )

        def close() -> None:
            self._close_tray_effects_dialog()

        window.protocol("WM_DELETE_WINDOW", close)
        window.update_idletasks()
        width = max(700, min(820, window.winfo_reqwidth()))
        height = max(420, min(650, window.winfo_reqheight()))
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - width) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - height) // 2)
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.focus_force()

    def _close_tray_effects_dialog(self) -> None:
        window = self._tray_effects_window
        self._tray_effects_window = None
        self._tray_effect_vars = {}
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass
        self._refresh_tray_effects_summary()
        try:
            self.tray.refresh_menu()
        except Exception:
            pass

    def _set_all_tray_effects(self, selected: bool) -> None:
        for variable in self._tray_effect_vars.values():
            variable.set(selected)
        self._commit_tray_effects()

    def _reset_tray_effects(self) -> None:
        defaults = set(DEFAULT_TRAY_EFFECTS)
        for effect_id, variable in self._tray_effect_vars.items():
            variable.set(effect_id in defaults)
        self._commit_tray_effects()

    def _commit_tray_effects(self) -> None:
        visible = {str(effect["id"]) for effect in self._all_tray_effects()}
        selected: list[str] = []
        for effect in list(EFFECTS) + list(ZONE_EFFECTS):
            effect_id = str(effect["id"])
            if effect_id in visible:
                variable = self._tray_effect_vars.get(effect_id)
                if variable is not None and bool(variable.get()):
                    selected.append(effect_id)
            elif effect_id in self.settings.tray_effects:
                # Preserve hidden 3-zone choices while a single-zone layout is active.
                selected.append(effect_id)
        self.settings.tray_effects = selected
        self._schedule_save()
        self._refresh_tray_effects_summary()
        try:
            self.tray.refresh_menu()
        except Exception:
            pass

    def _test_openrgb_async(
        self,
        host: str,
        port: int,
        *,
        disable_on_failure: bool = False,
    ) -> None:
        if getattr(self, "_openrgb_testing", False):
            return
        self._openrgb_testing = True

        def work() -> None:
            ok, detail = test_openrgb_connection(host, port)
            self._ui_queue.put(
                lambda: self._openrgb_test_done(
                    ok, detail, host, port, disable_on_failure
                )
            )

        threading.Thread(target=work, name="OpenRGB-Test", daemon=True).start()

    def _apply_openrgb_settings(self) -> None:
        host = self.openrgb_host_var.get().strip() or "127.0.0.1"
        try:
            port = int(self.openrgb_port_var.get())
        except (TypeError, ValueError):
            port = 0
        if not 1 <= port <= 65535:
            messagebox.showwarning(
                "OpenRGB server",
                "Enter a port between 1 and 65535 (the OpenRGB default is 6742).",
                parent=self.root,
            )
            self.openrgb_port_var.set("6742")
            return
        self.settings.openrgb_host = host
        self.settings.openrgb_port = port
        self._schedule_save()
        self.rgb_sync.start()
        self.rgb_sync.reconnect()
        self.openrgb_status_label.configure(
            text=f"Testing {host}:{port}…", fg=WARNING
        )
        self._test_openrgb_async(host, port)

    def _openrgb_test_done(
        self,
        ok: bool,
        detail: str,
        host: str,
        port: int,
        disable_on_failure: bool = False,
    ) -> None:
        self._openrgb_testing = False
        disable = bool(disable_on_failure and not ok and self.settings.openrgb_sync)
        if disable:
            self.openrgb_var.set(False)
            self.settings.openrgb_sync = False
            self._schedule_save()
        try:
            self.openrgb_status_label.configure(
                text=detail, fg=SUCCESS if ok else (DANGER if disable else WARNING)
            )
        except Exception:
            pass
        if ok and self.settings.openrgb_sync:
            self.rgb_sync.reconnect()
            self.effects.refresh()
        elif disable:
            self._set_status("OpenRGB not available", WARNING)
            try:
                if not self._closing:
                    messagebox.showwarning(
                        "OpenRGB not available",
                        f"{detail}\n\nOpenRGB sync has been turned off and will "
                        "not retry in the background. Start OpenRGB, enable its "
                        "SDK server, then turn sync on again.",
                        parent=self.root,
                    )
            except Exception:
                pass
        log.info("OpenRGB test %s:%s -> %s (%s)", host, port, ok, detail)

    # ------------------------------------------------------------------
    # Bluetooth LED strip
    # ------------------------------------------------------------------
    def _ble_selected_address(self) -> str:
        label = self.ble_device_var.get().strip()
        return self._ble_device_map.get(label, "").strip()

    def _ble_selected_protocol(self) -> str:
        return self._ble_protocol_map.get(self.ble_protocol_var.get(), "auto")

    def _on_ble_toggle(self) -> None:
        enabled = bool(self.ble_strip_var.get())
        self.settings.ble_strip_sync = enabled
        self._schedule_save()
        self.ble_sync.start()
        try:
            if enabled:
                if not self.settings.ble_strip_address:
                    self.ble_status_label.configure(
                        text="Scan and choose a Bluetooth strip first.", fg=WARNING
                    )
                else:
                    self.ble_sync.reconnect()
                    self.ble_status_label.configure(
                        text="Connecting to the Bluetooth strip…", fg=WARNING
                    )
                self.effects.refresh()
                self._set_status("Bluetooth strip sync on", ACCENT)
            else:
                self.ble_status_label.configure(
                    text="Bluetooth strip sync is off.", fg=MUTED
                )
                self._set_status("Bluetooth strip sync off", MUTED)
        except Exception:
            log.exception("Could not update Bluetooth strip toggle")

    def _on_ble_device_selected(self) -> None:
        if not self._ble_selected_address():
            return
        protocol = self._ble_selected_protocol()
        detail = (
            "Auto detect will identify the protocol after connecting."
            if protocol == "auto"
            else f"Protocol set to {ble_protocol_label(protocol)}."
        )
        try:
            self.ble_status_label.configure(
                text=f"{self.ble_device_var.get()}. {detail} Click Save & connect.",
                fg=MUTED,
            )
        except Exception:
            pass

    def _on_ble_protocol_changed(self) -> None:
        try:
            self.ble_status_label.configure(
                text="Click Save & connect to apply the protocol change.", fg=MUTED
            )
        except Exception:
            pass

    def _apply_ble_settings(self) -> None:
        address = self._ble_selected_address()
        if not address:
            messagebox.showwarning(
                "Bluetooth LED strip",
                "Scan for a strip and choose it from the list first.",
                parent=self.root,
            )
            return
        protocol = self._ble_selected_protocol()
        name = self._ble_device_names.get(address, "").strip()
        self.settings.ble_strip_address = address
        self.settings.ble_strip_name = name
        self.settings.ble_strip_protocol = protocol
        # Clicking Save & connect is an explicit request to start syncing.
        self.settings.ble_strip_sync = True
        self.ble_strip_var.set(True)
        self._schedule_save()
        self.ble_sync.start()
        self.ble_sync.reconnect()
        self.effects.refresh()
        try:
            self.ble_status_label.configure(
                text=f"Connecting to {name or address}…", fg=WARNING
            )
        except Exception:
            pass
        self._set_status("Bluetooth strip connecting", ACCENT)
        log.info(
            "Bluetooth strip settings: address=%s protocol=%s name=%s",
            address,
            protocol,
            name,
        )

    def _scan_ble_devices(self) -> None:
        if self._ble_scanning:
            return
        if not ble_available():
            messagebox.showwarning(
                "Bluetooth support",
                "The BLE library is not included in this build.\n\n"
                "Install it with:\n"
                "python -m pip install -r requirements.txt",
                parent=self.root,
            )
            return
        self._ble_scanning = True
        try:
            self.ble_status_label.configure(
                text="Scanning for Bluetooth devices (8 seconds)…", fg=WARNING
            )
        except Exception:
            pass

        def work() -> None:
            try:
                devices = asyncio.run(scan_ble(8.0))
            except Exception as exc:
                self._ui_queue.put(lambda e=exc: self._ble_scan_done([], e))
            else:
                self._ui_queue.put(lambda d=devices: self._ble_scan_done(d))

        threading.Thread(target=work, name="BLE-Scan", daemon=True).start()

    def _ble_scan_done(
        self, devices: list[BleDeviceInfo], error: Exception | None = None
    ) -> None:
        self._ble_scanning = False
        if error is not None:
            try:
                self.ble_status_label.configure(
                    text=f"Bluetooth scan failed: {error}", fg=DANGER
                )
            except Exception:
                pass
            log.warning("Bluetooth scan failed: %s", error)
            return
        self._ble_devices = list(devices)
        self._ble_device_map = {}
        self._ble_device_names = {}
        labels: list[str] = []
        for device in devices:
            label = (
                f"{device.name or 'Unknown device'} — {device.address} "
                f"({device.protocol_label})"
            )
            labels.append(label)
            self._ble_device_map[label] = device.address
            self._ble_device_names[device.address] = device.name or ""
        if not labels:
            try:
                self.ble_device_combo.configure(values=["No devices found"])
                self.ble_device_var.set("No devices found")
                self.ble_status_label.configure(
                    text=(
                        "No Bluetooth devices found. Power the strip on, disconnect "
                        "the phone app, then scan again. If it never appears, the "
                        "controller may be Wi-Fi / Smart Life instead."
                    ),
                    fg=WARNING,
                )
            except Exception:
                pass
            return

        chosen = ""
        saved = self.settings.ble_strip_address.strip().lower()
        if saved:
            for label, address in self._ble_device_map.items():
                if address.lower() == saved:
                    chosen = label
                    break
        if not chosen:
            likely = [device for device in devices if device.likely_led]
            if likely:
                target = likely[0].address
                chosen = next(
                    (
                        label
                        for label, address in self._ble_device_map.items()
                        if address == target
                    ),
                    labels[0],
                )
            else:
                chosen = labels[0]
        try:
            self.ble_device_combo.configure(values=labels)
            self.ble_device_var.set(chosen)
            self.ble_status_label.configure(
                text=f"Found {len(devices)} devices. Selected {chosen}. "
                "Click Save & connect.",
                fg=SUCCESS if any(device.likely_led for device in devices) else MUTED,
            )
        except Exception:
            pass
        log.info("Bluetooth scan found %s devices", len(devices))

    def _test_ble_colour(self) -> None:
        address = self._ble_selected_address() or self.settings.ble_strip_address.strip()
        if not address:
            messagebox.showwarning(
                "Bluetooth LED strip",
                "Scan for a strip and choose it first.",
                parent=self.root,
            )
            return
        if self._ble_testing:
            return
        if (
            self.settings.ble_strip_sync
            and address.lower() == self.settings.ble_strip_address.strip().lower()
        ):
            self.ble_sync.request_sync((255, 0, 0))
            try:
                self.ble_status_label.configure(
                    text="Test red queued through the running Bluetooth bridge.",
                    fg=SUCCESS,
                )
            except Exception:
                pass
            return
        self._ble_testing = True
        protocol = self._ble_selected_protocol()
        try:
            self.ble_status_label.configure(text="Testing red…", fg=WARNING)
        except Exception:
            pass

        def work() -> None:
            try:
                result = asyncio.run(
                    ble_send_test_color(address, protocol=protocol, color=(255, 0, 0))
                )
            except Exception as exc:
                self._ui_queue.put(lambda e=exc: self._ble_test_done(False, str(e)))
            else:
                self._ui_queue.put(
                    lambda r=result: self._ble_test_done(
                        True,
                        f"Connected ({r['protocol_label']}); "
                        f"{len(r['sent'])} frames sent.",
                    )
                )

        threading.Thread(target=work, name="BLE-Test", daemon=True).start()

    def _ble_test_done(self, ok: bool, detail: str) -> None:
        self._ble_testing = False
        try:
            self.ble_status_label.configure(
                text=detail, fg=SUCCESS if ok else DANGER
            )
        except Exception:
            pass
        log.info("Bluetooth strip test -> %s (%s)", ok, detail)

    # ------------------------------------------------------------------
    # About page
    # ------------------------------------------------------------------
    def _build_about_page(self) -> None:
        page = self._new_page("about")
        self._page_header(
            page,
            "About",
            (
                "One app for single-zone and 3-zone CLEVO / Tongfang keyboards. "
                "Auto-detects the keyboard; change the lighting layout in Settings."
            ),
        )
        scroll = ScrollFrame(page, bg=BG)
        scroll.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        inner = scroll.inner

        hero_outer, hero = self._card(inner, fill="x", pady=(0, 10))
        tk.Label(
            hero, text=APP_NAME, bg=CARD, fg=TEXT, font=(FONT_SEMI, 22), anchor="w"
        ).pack(fill="x")
        tk.Label(
            hero,
            text=f"Version {APP_VERSION}  ·  {APP_TAGLINE}",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, 2))
        tk.Label(
            hero,
            text="Publisher: Gagan  ·  Built with AI pair-programming assistance from OpenCode",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        tk.Label(
            hero,
            text=(
                "An all-in-one RGB control and syncing app for CLEVO/Tongfang laptops. "
                "This lighting layout drives independent left, centre and right zones "
                "through the CLEVO WMI path, with DLL/CLI fallback, three-zone screen "
                "sync, audio sync and OpenRGB device matching in one tray app."
                if ZONE_EDITION
                else "An all-in-one RGB control and syncing app for CLEVO/Tongfang laptops. "
                "This lighting layout uses the InsydeDCHU direct path, keeps the UI "
                "responsive, and combines patterns, screen sync, audio sync, typing "
                "reactions and OpenRGB device matching in one tray app."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
            wraplength=720,
            anchor="w",
        ).pack(fill="x")
        row = tk.Frame(hero, bg=CARD)
        row.pack(fill="x", pady=(10, 0))
        self._button(
            row, "Check for engine updates", lambda: self._check_updates(silent=False), "primary"
        ).pack(side="left", padx=(0, 6))
        self._button(
            row, "Open engine on GitHub", lambda: webbrowser.open(ENGINE_REPO), "secondary"
        ).pack(side="left")
        if _support_available():
            self._button(
                row, f"☕ Support {APP_NAME}", self._open_support, "secondary"
            ).pack(side="left", padx=(6, 0))

        hardware_outer, hardware = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(hardware, "Hardware")
        self.about_model = self._info_row(hardware, "Model")
        self.about_type = self._info_row(hardware, "Keyboard")
        self.about_layout = self._info_row(hardware, "Lighting layout")
        self.about_channel = self._info_row(hardware, "Channel")
        self.about_mode = self._info_row(hardware, "Engine mode")
        self.about_dll = self._info_row(hardware, "DLL")
        self.about_wmi = self._info_row(hardware, "3-zone WMI")
        self.about_cli = self._info_row(hardware, "CLI fallback")

        engine_outer, engine = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(engine, "Under the hood")
        tk.Label(
            engine,
            text=(
                f"Official engine: {ENGINE_NAME} {ENGINE_VERSION}\n"
                "Keyboard: Insyde DCHU direct path, plus CLEVO 3-zone WMI and CLI fallback\n"
                "Audio: WASAPI loopback via soundcard, with PyAudioWPatch and "
                "sounddevice fallbacks\n"
                "Screen: mss capture with salience-weighted vivid-colour sampling\n"
                "Other RGB: optional OpenRGB SDK bridge and Bluetooth LED strip, "
                "each on a background thread\n"
                "Effects: rendered on a background thread at up to 30 FPS"
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x")
        self._link(
            engine, f"Engine releases  ·  {ENGINE_RELEASES}", ENGINE_RELEASES
        ).pack(fill="x", pady=(7, 0))
        self._link(
            engine, "CLEVO protocol reference  ·  silent-ram/ClevoLEDKeyboardControl",
            "https://github.com/silent-ram/ClevoLEDKeyboardControl",
        ).pack(fill="x", pady=(2, 0))

        credits_outer, credits = self._card(inner, fill="x")
        self._card_title(credits, "Credits")
        tk.Label(
            credits,
            text=(
                f"{APP_NAME} by Gagan, built with AI pair-programming assistance from OpenCode.\n"
                "DeviceIoControl/CppKeyboardColour for the official engine and reverse-engineering notes.\n"
                "silent-ram/ClevoLEDKeyboardControl for the DCHU protocol reference.\n"
                "jath03/openrgb-python for the optional OpenRGB SDK bridge.\n"
                "madhead/saberlight, user154lt/ELK-BLEDOM-Command-Util and "
                "bejiihiu/lotus-lantern for Bluetooth LED protocol references.\n"
                "soundcard, PyAudioWPatch, mss, Pillow and pystray for the supporting libraries."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
            anchor="w",
            wraplength=720,
        ).pack(fill="x")

        support_qr = _support_qr_path()
        if _support_available():
            support_outer, support = self._card(inner, fill="x", pady=(10, 0))
            self._card_title(support, f"☕ Support {APP_NAME}")
            tk.Label(
                support,
                text=(
                    f"{APP_NAME} is free and made in my spare time. If it has made "
                    "your keyboard setup better, you can buy me a coffee ☕. No "
                    "pressure — nothing is blocked."
                ),
                bg=CARD,
                fg=MUTED,
                font=(FONT, 9),
                justify="left",
                anchor="w",
                wraplength=720,
            ).pack(fill="x")
            if support_qr.exists():
                try:
                    from PIL import Image, ImageTk

                    image = Image.open(support_qr).convert("RGB")
                    image.thumbnail((190, 190), Image.Resampling.LANCZOS)
                    self._about_qr_photo = ImageTk.PhotoImage(image)
                    tk.Label(
                        support,
                        image=self._about_qr_photo,
                        bg=CARD,
                        bd=0,
                        highlightthickness=0,
                    ).pack(anchor="w", pady=(10, 4))
                except Exception:
                    log.debug("Could not load the support QR image", exc_info=True)
                tk.Label(
                    support,
                    text=(
                        "Scan with GPay, PhonePe, Paytm or any UPI app. "
                        "UPI payments are India-only; cards are not accepted here."
                    ),
                    bg=CARD,
                    fg=MUTED,
                    font=(FONT, 8),
                    justify="left",
                    anchor="w",
                    wraplength=720,
                ).pack(fill="x")
            if SUPPORT_URL:
                support_row = tk.Frame(support, bg=CARD)
                support_row.pack(anchor="w", pady=(9, 0))
                self._button(
                    support_row, "Open support page", self._open_support, "primary"
                ).pack(side="left")

    def _info_row(self, parent: tk.Widget, label: str) -> tk.Label:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=1)
        tk.Label(
            row, text=label, bg=CARD, fg=DIM, font=(FONT, 9), width=15, anchor="w"
        ).pack(side="left")
        value = tk.Label(
            row, text="—", bg=CARD, fg=TEXT, font=(FONT, 9), anchor="w", justify="left"
        )
        value.pack(side="left", fill="x", expand=True)
        return value

    def _link(self, parent: tk.Widget, text: str, url: str) -> tk.Label:
        link = tk.Label(
            parent,
            text=text,
            bg=CARD,
            fg=ACCENT,
            font=(FONT, 9, "underline"),
            anchor="w",
            cursor="hand2",
            justify="left",
        )
        link.bind("<Button-1>", lambda _e: webbrowser.open(url))
        return link

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _ensure_window_fits(self) -> None:
        """Maximize when Windows/DPI shrinks the window below the layout size."""
        if self._closing or self.minimized or self.settings.start_minimized:
            return
        try:
            if self.root.state() in {"iconic", "withdrawn"}:
                return
            if self.root.winfo_width() < 980 or self.root.winfo_height() < 680:
                log.info("Window is smaller than the layout; maximizing")
                self.root.state("zoomed")
        except Exception:
            log.debug("Could not check window size", exc_info=True)

    def _post_start(self) -> None:
        if self._closing:
            return
        tray_ok = self.tray.start()
        if not tray_ok:
            self.hide_button.configure(text="Minimize")
        self.hooks.start(typing_hook=True)
        self.shortcuts.start(
            self.settings.shortcuts,
            enabled=bool(getattr(self.settings, "shortcuts_enabled", True)),
        )
        self.root.after(150, self._refresh_shortcut_rows)
        self.audio.set_noise_gate(self.settings.audio_noise_gate)
        self.audio.set_beat_threshold(self.settings.audio_beat_threshold)
        if self.settings.start_with_windows and getattr(sys, "frozen", False):
            # Keep the installed task aligned with this build (tray-only and
            # elevated).  Do not do this from a source run: that would replace
            # the installed EXE with pythonw.exe.  The task is registered by
            # the elevated app, so this does not produce a UAC prompt.
            threading.Thread(target=sync_existing_startup, daemon=True).start()
        # The hardware has four brightness levels; run it at full and let the
        # software brightness slider do the smooth dimming.
        self.keyboard.set_brightness(4)
        if _support_available():
            self.settings.support_prompt_launches = min(
                1_000_000, self.settings.support_prompt_launches + 1
            )
        self.rgb_sync.start()
        self.ble_sync.start()
        self.direct_rgb_sync.start()
        self.device_discovery.start()
        self._schedule_save()
        self._poll()
        if _support_available():
            self.root.after(12000, self._maybe_show_support_prompt)

        if self.settings.restore_last_mode and not getattr(self.store, "corrupt", False):
            self._starting = True
            try:
                mode = self.settings.last_mode
                if mode == "solid":
                    self._start_solid(announce=False)
                elif mode == "zones" and ZONE_EDITION:
                    self._start_zones(self.settings.zone_colors, announce=False)
                elif mode == "effect":
                    self._start_effect(self.settings.last_effect, announce=False)
                elif mode == "audio":
                    self._start_audio(announce=False)
                elif mode == "screen":
                    self._start_screen(announce=False)
                elif mode == "off":
                    self._power_off()
            except Exception:
                log.exception("Could not restore the last mode")
            finally:
                self._starting = False

        if self.minimized or self.settings.start_minimized:
            if tray_ok:
                self._save_geometry()
                self.root.withdraw()
                self.device_discovery.set_background_mode(True)
                if getattr(self.settings, "low_overhead_mode", True):
                    self.root.after(1500, trim_working_set)
            else:
                self.root.deiconify()
                self.root.iconify()
        elif getattr(self.settings, "low_overhead_mode", True):
            self.root.after(2000, trim_working_set)

        if self.settings.check_updates:
            self.root.after(3000, lambda: self._check_updates(silent=True))

    def _apply_solid(self) -> None:
        self._start_solid(tuple(self._solid_rgb), announce=True)

    def _start_solid(
        self, color: tuple[int, int, int] | None = None, announce: bool = True
    ) -> None:
        if color is not None:
            self._set_solid_rgb(color)
        rgb = tuple(self._solid_rgb)  # type: ignore[assignment]
        self.settings.set_rgb(rgb)
        try:
            self.audio.stop()
            self.screen.stop()
        except Exception:
            log.exception("Could not stop audio/screen engines")
        self.effects.start_solid(rgb)
        self._highlight_effect(None)
        self._set_status("Solid colour", SUCCESS)
        self._schedule_save()
        if announce and not self.keyboard.available and not self._warned_no_keyboard:
            self._warned_no_keyboard = True
            messagebox.showwarning(
                "Keyboard engine",
                "No keyboard engine is available.\n\n"
                "Make sure InsydeDCHU.dll is next to the app (or next to main.py when "
                "running from source). The official CLEVO_KeyboardColour.exe can also "
                "be used as a fallback from Settings → Keyboard engine.",
                parent=self.root,
            )

    def _start_zones(
        self,
        colours: list[list[int]] | list[tuple[int, int, int]] | None = None,
        announce: bool = True,
    ) -> None:
        if not ZONE_EDITION:
            return
        if colours is not None:
            self.settings.set_zones(colours)
            self._zone_rgb = [list(colour) for colour in self.settings.zone_colors]
            for index, variable in enumerate(self._zone_hex_vars):
                variable.set(hexc(self._zone_rgb[index]))
            self._draw_zone_previews()
        try:
            self.audio.stop()
            self.screen.stop()
        except Exception:
            log.exception("Could not stop audio/screen engines")
        self.effects.start_zones(self.settings.zone_colors)
        self._highlight_effect(None)
        self._set_status("3-zone colours", SUCCESS)
        self._schedule_save()
        if (
            announce
            and not self.keyboard.available
            and not self._warned_no_keyboard
        ):
            self._warned_no_keyboard = True
            messagebox.showwarning(
                "Keyboard engine",
                "No keyboard engine is available.\n\n"
                "For 3-zone hardware, install the CLEVO Control Center or register "
                "CLEVOMOF.dll for WMI (see Settings and the README). The official "
                "CLEVO_KeyboardColour.exe can also be used as a fallback.",
                parent=self.root,
            )

    def _start_effect(self, effect_id: str, announce: bool = True) -> None:
        catalog = dict(EFFECT_BY_ID)
        if ZONE_EDITION:
            catalog.update(ZONE_EFFECT_BY_ID)
        if effect_id not in catalog:
            log.warning("Unknown effect selected: %s", effect_id)
            return
        try:
            self.audio.stop()
            self.screen.stop()
        except Exception:
            log.exception("Could not stop audio/screen engines")
        self.effects.start_effect(effect_id)
        self._highlight_effect(effect_id)
        label = catalog[effect_id]["label"]
        self._set_status(f"Effect · {label}", ACCENT)
        if effect_id == "typing" and not self.hooks.keyboard.available:
            if announce:
                messagebox.showwarning(
                    "Typing Pulse",
                    "The global keyboard hook is not available, so Typing Pulse cannot "
                    "react to key presses. Run the app as administrator or check the log.",
                    parent=self.root,
                )
        if announce and not self.keyboard.available and not self._warned_no_keyboard:
            self._warned_no_keyboard = True
            messagebox.showwarning(
                "Keyboard engine",
                "No keyboard engine is available. Check the DLL path in Settings → "
                "Keyboard engine.",
                parent=self.root,
            )
        self._schedule_save()

    def _start_audio(self, announce: bool = True) -> None:
        label = ""
        try:
            label = self.audio_device_var.get()
        except Exception:
            pass
        device_id = self._audio_device_map.get(label) or self.settings.audio_device or "default"
        self.settings.audio_device = device_id
        try:
            self.screen.stop()
        except Exception:
            log.exception("Could not stop screen engine")
        self.effects.start_audio()
        self.audio.start(device_id)
        self._highlight_effect(None)
        self._set_status("Audio sync", ACCENT)
        self._schedule_save()
        if announce and not self.keyboard.available and not self._warned_no_keyboard:
            self._warned_no_keyboard = True
            messagebox.showwarning(
                "Keyboard engine",
                "Audio sync is running, but no keyboard engine is available. "
                "Check the DLL path in Settings → Keyboard engine.",
                parent=self.root,
            )
        if announce:
            self.root.after(1800, lambda: self._audio_start_check(announce))

    def _audio_start_check(self, announce: bool) -> None:
        if self._closing or not announce:
            return
        state = self.audio.snapshot()
        if state.status.startswith("error"):
            messagebox.showwarning(
                "Audio sync",
                f"Could not capture audio:\n\n{state.status}\n\n"
                "Try “System audio (default output)” or pick another output device.",
                parent=self.root,
            )

    def _start_screen(self, announce: bool = True) -> None:
        self.settings.screen_monitor = self._monitor_map.get(
            self.monitor_var.get(), self.settings.screen_monitor
        )
        mode = self._screen_mode_map.get(self.screen_mode_var.get(), self.settings.screen_mode)
        self.settings.screen_mode = mode
        self.settings.screen_fps = self.screen_fps.get()
        self.settings.screen_saturation = self.screen_saturation.get()
        self.settings.screen_smoothing = self.screen_smoothing.get()
        self.settings.screen_scale = self.screen_scale.get()
        colour_mode = "nearest" if self.screen_nearest_var.get() else "exact"
        self.settings.screen_colour_mode = colour_mode
        try:
            self.audio.stop()
        except Exception:
            log.exception("Could not stop audio engine")
        self.effects.start_screen()
        self.screen.start(
            monitor_index=self.settings.screen_monitor,
            mode=mode,
            colour_mode=colour_mode,
            fps=self.settings.screen_fps,
            saturation=self.settings.screen_saturation,
            smoothing=self.settings.screen_smoothing,
            scale=self.settings.screen_scale,
        )
        self._highlight_effect(None)
        self._set_status("Screen sync", ACCENT)
        self._schedule_save()
        if announce and not self.keyboard.available and not self._warned_no_keyboard:
            self._warned_no_keyboard = True
            messagebox.showwarning(
                "Keyboard engine",
                "Screen sync is running, but no keyboard engine is available. "
                "Check the DLL path in Settings → Keyboard engine.",
                parent=self.root,
            )

    def _stop_all(self) -> None:
        try:
            snapshot = self.effects.snapshot()
            zones = snapshot.get("zones") or []
            if zones:
                self.settings.set_zones(zones)
                self._zone_rgb = [list(zone) for zone in zones]
            color = tuple(snapshot.get("color", (0, 0, 0)))
            if sum(color) > 0:
                self.settings.set_rgb(color)
                self._set_solid_rgb(color)
        except Exception:
            pass
        try:
            self.audio.stop()
        except Exception:
            log.exception("Could not stop audio engine")
        try:
            self.screen.stop()
        except Exception:
            log.exception("Could not stop screen engine")
        try:
            self.effects.stop(keep_color=True)
        except Exception:
            log.exception("Could not stop effect engine")
        self.settings.last_mode = "solid"
        self._highlight_effect(None)
        self._set_status("Stopped", MUTED)
        self._schedule_save()

    def _power_off(self) -> None:
        try:
            self.audio.stop()
            self.screen.stop()
        except Exception:
            pass
        self.effects.power_off()
        self.settings.last_mode = "off"
        self._highlight_effect(None)
        self._set_status("Backlight off", DIM)
        self._schedule_save()

    def _power_on(self) -> None:
        color = tuple(self.settings.solid_color)  # type: ignore[assignment]
        self.effects.power_on()
        self.keyboard.set_brightness(4)
        self.settings.last_mode = "solid"
        self._set_solid_rgb(color)
        self._highlight_effect(None)
        self._set_status("Solid colour", SUCCESS)
        self._schedule_save()

    # ------------------------------------------------------------------
    # Window / tray lifecycle
    # ------------------------------------------------------------------
    def _save_geometry(self) -> None:
        try:
            if self.root.state() == "normal":
                geometry = self.root.geometry()
                if re.match(r"^\d+x\d+([+-]\d+[+-]\d+)?$", geometry):
                    self.settings.window_geometry = geometry
        except Exception:
            pass

    def _hide_to_tray(self) -> None:
        if self.tray.available and self.tray.start():
            self._save_geometry()
            self._save_now()
            self.root.withdraw()
            self.device_discovery.set_background_mode(True)
            if getattr(self.settings, "low_overhead_mode", True):
                trim_working_set()
            self._set_status("Running in tray", SUCCESS)
        else:
            self.root.iconify()

    def _on_close(self) -> None:
        # Closing the window is not Exit.  Keep the effect running and leave
        # the icon in the tray; the tray menu has the real Exit command.
        if self.tray.available and self.tray.start():
            self._save_geometry()
            self._save_now()
            self.root.withdraw()
            self.device_discovery.set_background_mode(True)
            if getattr(self.settings, "low_overhead_mode", True):
                trim_working_set()
            self._set_status("Running in tray", SUCCESS)
            return
        # If the tray is unavailable, keep the process alive and minimize so
        # the user can reopen it from the taskbar instead of losing the app.
        self.root.iconify()

    def _exit_app(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._save_geometry()
        self._save_now()
        for job in (self._poll_job, self._save_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
        self._poll_job = None
        self._save_job = None
        try:
            self.effects.stop(keep_color=not self.settings.power_off_on_exit)
        except Exception:
            log.exception("Error stopping effects")
        try:
            self.audio.stop()
        except Exception:
            log.exception("Error stopping audio")
        try:
            self.screen.stop()
        except Exception:
            log.exception("Error stopping screen")
        try:
            self.rgb_sync.stop()
        except Exception:
            log.exception("Error stopping OpenRGB bridge")
        try:
            self.ble_sync.stop()
        except Exception:
            log.exception("Error stopping Bluetooth strip bridge")
        try:
            self.direct_rgb_sync.stop()
        except Exception:
            log.exception("Error stopping direct controller bridge")
        try:
            self.device_discovery.stop()
        except Exception:
            log.exception("Error stopping Windows device discovery")
        self._close_add_device_dialog()
        for window in list(self._device_dialogs.values()):
            try:
                window.destroy()
            except Exception:
                pass
        self._device_dialogs.clear()
        try:
            self.hooks.stop()
        except Exception:
            log.exception("Error stopping hooks")
        try:
            self.shortcuts.stop()
        except Exception:
            log.exception("Error stopping global shortcuts")
        try:
            self.tray.stop()
        except Exception:
            log.exception("Error stopping tray")
        try:
            self.keyboard.stop()
        except Exception:
            log.exception("Error stopping keyboard")
        log.info("Application exit")
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _admin_clicked(self) -> None:
        if self.elevated:
            messagebox.showinfo(
                "Administrator",
                "The app is already running with administrator privileges.",
                parent=self.root,
            )
            return
        if not messagebox.askyesno(
            "Restart as administrator",
            "Restart with administrator privileges?\n\n"
            "Windows will show one UAC prompt. The app reopens in a moment.",
            parent=self.root,
        ):
            return
        if relaunch_as_admin():
            self._exit_app()
        else:
            messagebox.showerror(
                "Administrator",
                "The elevated copy could not be started. UAC may have been cancelled.",
                parent=self.root,
            )

    def _tray_dispatch(self, action: str, payload: object) -> None:
        self._ui_queue.put(lambda a=action, p=payload: self._handle_tray(a, p))

    def _handle_tray(self, action: str, payload: object) -> None:
        if self._closing:
            return
        if action == "show":
            self.device_discovery.set_background_mode(False)
            self.root.deiconify()
            self.root.lift()
            try:
                self.root.focus_force()
            except Exception:
                pass
            self.root.after(1500, self._maybe_show_support_prompt)
        elif action == "solid":
            if isinstance(payload, (tuple, list)) and len(payload) == 3:
                self._set_solid_rgb(payload)
            self.show_page("solid", save=False)
            self._start_solid()
        elif action == "zones" and ZONE_EDITION:
            self.show_page("zones", save=False)
            self._start_zones(self.settings.zone_colors)
        elif action == "effect" and isinstance(payload, str):
            self.show_page("effects", save=False)
            self._start_effect(payload)
        elif action == "audio":
            self.show_page("audio", save=False)
            self._start_audio()
        elif action == "screen":
            self.show_page("screen", save=False)
            self._start_screen()
        elif action == "stop":
            self._stop_all()
        elif action == "power_off":
            self._power_off()
        elif action == "tray_effects":
            self.device_discovery.set_background_mode(False)
            self.root.deiconify()
            self.root.lift()
            try:
                self.root.focus_force()
            except Exception:
                pass
            self.show_page("settings", save=False)
            self._open_tray_effects_dialog()
        elif action == "support":
            self._open_support()
        elif action == "exit":
            self._exit_app()

    # ------------------------------------------------------------------
    # Support prompt
    # ------------------------------------------------------------------
    def _open_support(self) -> None:
        if not _support_available():
            return
        qr = _support_qr_path()
        if qr.exists():
            self._show_support_qr(qr)
            return
        if not SUPPORT_URL:
            return
        try:
            webbrowser.open(SUPPORT_URL)
        except Exception:
            log.debug("Could not open the support page", exc_info=True)

    def _show_support_qr(self, path: Path) -> None:
        if self._support_window is not None:
            try:
                self._support_window.lift()
                self._support_window.focus_force()
            except Exception:
                pass
            return
        try:
            from PIL import Image, ImageTk

            window = tk.Toplevel(self.root)
            self._support_window = window
            window.title(f"☕ Support {APP_NAME}")
            window.configure(bg=BG)
            window.resizable(False, False)
            window.transient(self.root)
            window.attributes("-topmost", True)
            frame = tk.Frame(window, bg=CARD, padx=22, pady=18)
            frame.pack(fill="both", expand=True, padx=12, pady=12)
            tk.Label(
                frame,
                text=f"☕ Support {APP_NAME}",
                bg=CARD,
                fg=TEXT,
                font=(FONT_SEMI, 15),
            ).pack(anchor="w")
            tk.Label(
                frame,
                text=(
                    "Scan this QR code with GPay, PhonePe, Paytm or any UPI app. "
                    "UPI payments are India-only. Thank you!"
                ),
                bg=CARD,
                fg=MUTED,
                font=(FONT, 9),
                justify="left",
                anchor="w",
                wraplength=300,
            ).pack(anchor="w", pady=(4, 10))
            image = Image.open(path).convert("RGB")
            image.thumbnail((260, 260), Image.Resampling.LANCZOS)
            self._support_qr_photo = ImageTk.PhotoImage(image)
            tk.Label(
                frame,
                image=self._support_qr_photo,
                bg=CARD,
                bd=0,
                highlightthickness=0,
            ).pack(anchor="center", pady=(0, 10))

            def close() -> None:
                self._support_window = None
                window.destroy()

            self._button(frame, "Close", close, "secondary").pack(anchor="center")
            window.protocol("WM_DELETE_WINDOW", close)
            window.update_idletasks()
            x = self.root.winfo_rootx() + max(
                0, (self.root.winfo_width() - window.winfo_width()) // 2
            )
            y = self.root.winfo_rooty() + max(
                0, (self.root.winfo_height() - window.winfo_height()) // 2
            )
            window.geometry(f"+{x}+{y}")
            window.focus_force()
        except Exception:
            log.debug("Could not show the support QR window", exc_info=True)
            self._support_window = None

    def _maybe_show_support_prompt(self) -> None:
        if not _support_available():
            return
        if self._closing or self._support_toast is not None:
            return
        if self.settings.support_prompt_disabled:
            return
        if self.settings.support_prompt_launches < SUPPORT_PROMPT_MIN_LAUNCHES:
            return
        if self.settings.support_prompt_next_at > time.time():
            return
        try:
            if self.root.state() in {"withdrawn", "iconic"}:
                return
        except Exception:
            pass
        self._show_support_toast()

    def _show_support_toast(self) -> None:
        self.settings.support_prompt_next_at = time.time() + SUPPORT_PROMPT_COOLDOWN
        self._schedule_save()
        toast = tk.Frame(
            self.root,
            bg=CARD,
            highlightbackground=ACCENT,
            highlightthickness=1,
        )
        toast.place(relx=1.0, rely=1.0, x=-20, y=-44, anchor="se")
        self._support_toast = toast

        inner = tk.Frame(toast, bg=CARD)
        inner.pack(padx=16, pady=12)
        tk.Label(
            inner,
            text=f"☕ Thanks for using {APP_NAME}",
            bg=CARD,
            fg=TEXT,
            font=(FONT_SEMI, 11),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            inner,
            text=(
                f"{APP_NAME} is free and made in my spare time. If it has made your "
                "keyboard setup better, you can buy me a coffee ☕ with the QR in "
                "the About page. No pressure - nothing is blocked."
            ),
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
            justify="left",
            wraplength=430,
            anchor="w",
        ).pack(fill="x", pady=(4, 9))

        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x")
        self._button(row, f"☕ Support {APP_NAME}", self._open_support, "primary").pack(
            side="left"
        )
        self._button(row, "Maybe later", self._snooze_support, "ghost").pack(
            side="left", padx=(6, 0)
        )
        self._button(row, "Don't ask again", self._disable_support, "ghost").pack(
            side="left", padx=(6, 0)
        )

        self._support_toast_job = self.root.after(30000, self._hide_support_toast)

    def _snooze_support(self) -> None:
        self.settings.support_prompt_next_at = time.time() + SUPPORT_PROMPT_SNOOZE
        self._schedule_save()
        self._hide_support_toast()

    def _disable_support(self) -> None:
        self.settings.support_prompt_disabled = True
        self._schedule_save()
        self._hide_support_toast()

    def _hide_support_toast(self) -> None:
        if self._support_toast_job is not None:
            try:
                self.root.after_cancel(self._support_toast_job)
            except Exception:
                pass
            self._support_toast_job = None
        if self._support_toast is not None:
            self._support_toast.destroy()
            self._support_toast = None

    # ------------------------------------------------------------------
    # Polling / live status
    # ------------------------------------------------------------------
    def _poll(self) -> None:
        if self._closing:
            return
        interval = 180
        try:
            self._drain_ui_queue()
            # Wallpaper/theme follow mode: only read the registry and (when the
            # signature changed) the image thumbnail every 15 seconds.
            if getattr(self.settings, "wallpaper_follow", False):
                now = time.monotonic()
                if now >= self._theme_follow_due:
                    self._theme_follow_due = now + THEME_POLL_SECONDS
                    self._check_theme_follow()
            else:
                self._theme_follow_due = 0.0
            # Tray-only mode is the normal state.  Updating dozens of hidden
            # Tk labels, canvases and meters every 180 ms wasted CPU.  Only the
            # small tray icon needs to follow the effect while withdrawn; the
            # full UI is refreshed as soon as the window is shown again.
            try:
                hidden = self.root.state() in ("withdrawn", "iconic")
            except Exception:
                hidden = False
            if hidden:
                snap = self.effects.snapshot()
                self.tray.set_color(tuple(snap.get("color", (0, 0, 0))))  # type: ignore[arg-type]
                interval = 500
            else:
                self._update_live_state()
        except Exception:
            if not self._closing:
                log.exception("UI poll failed")
        if not self._closing:
            self._poll_job = self.root.after(interval, self._poll)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:
                log.exception("Deferred UI action failed")

    def _update_live_state(self) -> None:
        if self._closing:
            return
        snap = self.effects.snapshot()
        mode = str(snap.get("mode", "off"))
        color = tuple(snap.get("color", (0, 0, 0)))
        try:
            self.footer_fps_label.configure(text=f"{float(snap.get('fps', 0.0)):.0f} FPS")
        except Exception:
            pass

        if mode == "effect":
            effect_id = str(snap.get("effect_id", ""))
            self._highlight_effect(effect_id)
            effect = EFFECT_BY_ID.get(effect_id, {})
            if not effect:
                effect = ZONE_EFFECT_BY_ID.get(effect_id, {})
            icon = effect_icon(effect_id)
            title = effect.get("label", "Effect")
            self.now_title.configure(text=f"{icon}  {title}" if icon else title)
            self.now_sub.configure(text=effect.get("desc", ""))
        elif mode == "zones":
            self._highlight_effect(None)
            self.now_title.configure(text="3-Zone Colours")
            self.now_sub.configure(text="Holding independent left, centre and right colours.")
        elif mode == "audio":
            self._highlight_effect(None)
            self.now_title.configure(text="Audio Sync")
            self.now_sub.configure(text="Following the selected output in real time.")
        elif mode == "screen":
            self._highlight_effect(None)
            self.now_title.configure(text="Screen Sync")
            self.now_sub.configure(text="Matching the sampled colour on screen.")
        elif mode == "solid":
            self._highlight_effect(None)
            self.now_title.configure(text="Solid Colour")
            self.now_sub.configure(text="Holding a steady colour.")
        else:
            self._highlight_effect(None)
            self.now_title.configure(text="Nothing running")
            self.now_sub.configure(text="Pick an effect below to start.")

        if color != self._last_now_color:
            try:
                self.now_canvas.itemconfigure(self.now_rect, fill=hexc(color))
            except Exception:
                pass
            self._last_now_color = color
        self.tray.set_color(color)  # type: ignore[arg-type]

        audio_state = self.audio.snapshot()
        self.level_meter.set(audio_state.level)
        self.bass_meter.set(audio_state.bass)
        self.mid_meter.set(audio_state.mid)
        self.high_meter.set(audio_state.high)
        self.audio_level_text.configure(
            text=f"Level {int(audio_state.level * 100)}% · accent {int(audio_state.onset_strength * 100)}%"
        )
        self.beat_dot.configure(
            fg=SUCCESS if (audio_state.beat or audio_state.onset) else DIM
        )
        if audio_state.status.startswith("capturing"):
            status_text = f"Capturing · {audio_state.source}\n{audio_state.device_name}"
        else:
            status_text = audio_state.status
        self.audio_status_label.configure(text=status_text)
        self.audio_capture_status.configure(text=status_text)
        self.audio_warning_label.configure(text=audio_state.warning)
        if mode == "audio" and audio_state.status.startswith("error"):
            self._set_status("Audio capture error", DANGER)

        screen_state = self.screen.snapshot()
        try:
            self.screen_canvas.itemconfigure(self.screen_rect, fill=hexc(screen_state.color))
        except Exception:
            pass
        if screen_state.status.startswith("capturing"):
            self.screen_status_big.configure(
                text=f"Screen sync running · {screen_state.fps:.0f} FPS"
            )
            self.screen_status_label.configure(
                text=f"Capturing · {screen_state.fps:.0f} FPS"
            )
            self.screen_detail_label.configure(
                text=f"Colour {hexc(screen_state.color).upper()}  ·  luma {screen_state.luma:.0f}"
            )
        elif screen_state.status.startswith("error"):
            self.screen_status_big.configure(text="Screen capture error")
            self.screen_status_label.configure(text=screen_state.status)
            self.screen_detail_label.configure(text="Try another monitor or a lower FPS.")
        else:
            self.screen_status_big.configure(text="Screen sync is stopped.")
            self.screen_status_label.configure(text="Stopped")
            self.screen_detail_label.configure(text="")
        if mode == "screen" and screen_state.status.startswith("error"):
            self._set_status("Screen capture error", DANGER)

        status = self.keyboard.status()
        engine_mode = status.get("mode", "none")
        engine_label = {
            "direct": "DLL direct",
            "wmi": "3-zone WMI",
            "cli": "Official CLI",
            "none": "Not available",
        }.get(engine_mode, str(engine_mode))
        if self.keyboard.last_error:
            self.footer_engine_label.configure(
                text=f"Engine: {self.keyboard.last_error}", fg=DANGER
            )
        else:
            self.footer_engine_label.configure(
                text=f"Engine: {engine_label}",
                fg=DANGER if engine_mode == "none" else DIM,
            )

        try:
            sync = self.rgb_sync.status()
            state = str(sync.get("state", "disabled"))
            if not sync.get("enabled"):
                text = "OpenRGB sync is off."
                colour = MUTED
            elif state == "connected":
                text = str(sync.get("detail", "OpenRGB connected."))
                colour = SUCCESS
            elif state in {"error", "unavailable"}:
                text = str(sync.get("detail", "OpenRGB error."))
                colour = DANGER
            else:
                text = str(sync.get("detail", "Waiting for OpenRGB…"))
                colour = WARNING
            self.openrgb_status_label.configure(text=text, fg=colour)
        except Exception:
            pass

        try:
            sync = self.ble_sync.status()
            state = str(sync.get("state", "disabled"))
            if not sync.get("enabled"):
                text = "Bluetooth strip sync is off."
                colour = MUTED
            elif state == "connected":
                text = str(sync.get("detail", "Bluetooth strip connected."))
                colour = SUCCESS
            elif state in {"error", "unavailable"}:
                text = str(sync.get("detail", "Bluetooth strip error."))
                colour = DANGER
            elif state == "needs_device":
                text = str(sync.get("detail", "Choose a Bluetooth strip."))
                colour = WARNING
            else:
                text = str(sync.get("detail", "Waiting for the Bluetooth strip…"))
                colour = WARNING
            self.ble_status_label.configure(text=text, fg=colour)
        except Exception:
            pass

        self._update_direct_status()
        if self._current_page == "devices" and hasattr(self, "devices_scroll"):
            try:
                self._refresh_devices_page()
            except Exception:
                log.debug("Could not refresh the Devices page", exc_info=True)

    # ------------------------------------------------------------------
    # Settings persistence / info
    # ------------------------------------------------------------------
    def _schedule_save(self) -> None:
        if self._closing:
            return
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(600, self._save_now)

    def _save_now(self) -> None:
        self._save_job = None
        try:
            self.settings.normalise()
            self.store.save()
        except Exception:
            log.exception("Could not save settings")

    def _update_kb_info(self) -> None:
        status = self.keyboard.status()
        info = self.keyboard.info
        try:
            self.kb_sidebar_name.configure(text=info.model_name)
            self.kb_sidebar_detail.configure(
                text=f"{info.type_label}\n{status.get('mode', 'none').upper()}"
            )
            active_layout = "3-zone" if ZONE_EDITION else "single-zone"
            self.footer_kb_label.configure(
                text=f"{info.model_name}  ·  {info.type_label}  ·  {active_layout} layout"
            )
            self.solid_kb_info.configure(
                text=(
                    f"{info.laptop or info.model_name}\n"
                    f"{info.type_label}  ·  {info.channel} channel\n"
                    f"Model {info.model_id_hex}"
                )
            )
            available = self.keyboard.available
            missing_hint = (
                "check CLEVOMOF.dll / WMI registration or InsydeDCHU.dll"
                if ZONE_EDITION
                else "check InsydeDCHU.dll"
            )
            self.solid_engine_info.configure(
                text=(
                    f"Engine: {status.get('mode', 'none')}  ·  v{ENGINE_VERSION}"
                    if available
                    else f"Engine not available — {missing_hint}"
                ),
                fg=MUTED if available else DANGER,
            )
            wmi_detail = str(status.get("wmi_detail") or "not detected")
            self.engine_info_label.configure(
                text=(
                    f"Active: {status.get('mode', 'none')}  ·  "
                    f"Direct DLL {'available' if status.get('direct') else 'missing'}  ·  "
                    f"3-zone WMI {'available' if status.get('wmi') else 'missing'}  ·  "
                    f"CLI {'available' if status.get('cli') else 'missing'}\n"
                    f"DLL: {status.get('dll_path') or '—'}\n"
                    f"3-zone: {wmi_detail}\n"
                    f"CLI: {status.get('cli_path') or '—'}"
                )
            )
            if hasattr(self, "layout_detected_label"):
                preference = self._layout_map.get(self.layout_var.get(), "auto")
                self.layout_detected_label.configure(
                    text=(
                        f"Detected keyboard: {info.type_label}  ·  "
                        f"active layout: {active_layout}  ·  "
                        f"saved preference: {preference}"
                    )
                )
            self.about_model.configure(text=f"{info.model_name}  ({info.model_id_hex})")
            self.about_type.configure(text=info.type_label)
            self.about_layout.configure(
                text=(
                    f"{active_layout} lighting"
                    + (
                        "  ·  keyboard panels average to one colour"
                        if ZONE_EDITION and not self.keyboard.supports_zones
                        else ""
                    )
                )
            )
            self.about_channel.configure(text=info.channel)
            self.about_mode.configure(text=str(status.get("mode", "none")))
            self.about_dll.configure(text=status.get("dll_path") or "not found")
            self.about_wmi.configure(text=wmi_detail)
            self.about_cli.configure(text=status.get("cli_path") or "not found")
            if hasattr(self, "zones_hw_note"):
                if info.keyboard_type == "triple" and status.get("wmi"):
                    note = (
                        "3-zone keyboard detected and the WMI path is ready. The "
                        "three colour pickers below control the keyboard's left, "
                        "centre and right zones."
                    )
                elif info.keyboard_type == "triple":
                    note = (
                        "3-zone keyboard detected, but the WMI path is not ready. "
                        "Install the CLEVO Control Center or register CLEVOMOF.dll; "
                        "the app will fall back to the official CLI if present."
                    )
                elif info.keyboard_type == "single":
                    note = (
                        "3-zone layout is active, but this laptop reports a "
                        "single-zone keyboard. The keyboard shows the averaged "
                        "colour; OpenRGB devices can still receive the three "
                        "separate zone colours. Choose Single-zone in Settings if "
                        "you do not need the extra controls."
                    )
                else:
                    note = (
                        "The model was not recognised and the CLEVO WMI path is not "
                        "ready. Install the CLEVO Control Center or register "
                        "CLEVOMOF.dll; the app will fall back to the DLL/CLI path."
                    )
                self.zones_hw_note.configure(text=note)
        except Exception:
            log.exception("Could not update keyboard info labels")

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    def _open_path(self, path: Path | str) -> None:
        try:
            target = Path(path)
            if not target.exists():
                messagebox.showwarning(
                    "Not found",
                    f"This file does not exist yet:\n\n{target}",
                    parent=self.root,
                )
                return
            os.startfile(str(target))
        except Exception as exc:
            log.exception("Could not open path")
            messagebox.showerror(
                "Open", f"Could not open:\n\n{exc}", parent=self.root
            )

    def _run_diagnostics(self) -> None:
        if self._diagnostics_running:
            return
        self._diagnostics_running = True
        try:
            self.diag_status.configure(text="Running diagnostics…")
        except Exception:
            pass

        def work() -> None:
            try:
                from .diagnostics import run_diagnostics

                path = run_diagnostics(self.keyboard, self.audio, self.screen, self.settings)
                self._ui_queue.put(lambda: self._diagnostics_done(path, None))
            except Exception as exc:
                self._ui_queue.put(lambda e=exc: self._diagnostics_done(None, e))

        threading.Thread(target=work, name="Diagnostics", daemon=True).start()

    def _diagnostics_done(self, path: Path | None, error: Exception | None) -> None:
        self._diagnostics_running = False
        if error is not None:
            log.exception("Diagnostics failed", exc_info=error)
            try:
                self.diag_status.configure(text=f"Diagnostics failed: {error}", fg=DANGER)
            except Exception:
                pass
            messagebox.showerror(
                "Diagnostics", f"Diagnostics failed:\n\n{error}", parent=self.root
            )
            return
        try:
            self.diag_status.configure(text=f"Report saved to {path}", fg=MUTED)
        except Exception:
            pass
        messagebox.showinfo(
            "Diagnostics",
            f"Diagnostics saved to:\n\n{path}\n\nUse “Open report” to read it.",
            parent=self.root,
        )

    def _check_updates(self, silent: bool = False) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True

        def work() -> None:
            try:
                request = urllib.request.Request(
                    "https://api.github.com/repos/DeviceIoControl/CppKeyboardColour/releases/latest",
                    headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                )
                with urllib.request.urlopen(request, timeout=10) as response:
                    data = json.loads(response.read(262_144).decode("utf-8"))
                tag = str(data.get("tag_name", "")).strip()
                raw_url = str(data.get("html_url") or "")
                parsed = urllib.parse.urlsplit(raw_url)
                url = (
                    raw_url
                    if parsed.scheme == "https"
                    and parsed.netloc.lower() == "github.com"
                    and parsed.path.startswith("/DeviceIoControl/CppKeyboardColour/releases")
                    else ENGINE_RELEASES
                )
                self._ui_queue.put(
                    lambda: self._update_check_done(tag, url, None, silent)
                )
            except Exception as exc:
                self._ui_queue.put(
                    lambda e=exc: self._update_check_done("", "", e, silent)
                )

        threading.Thread(target=work, name="UpdateCheck", daemon=True).start()

    def _update_check_done(
        self, tag: str, url: str, error: Exception | None, silent: bool
    ) -> None:
        self._update_check_running = False
        if error is not None:
            log.info("Update check failed: %s", error)
            if not silent:
                messagebox.showerror(
                    "Update check",
                    f"Could not reach GitHub:\n\n{error}\n\n"
                    "Check your internet connection and try again.",
                    parent=self.root,
                )
            return
        if not tag:
            if not silent:
                messagebox.showinfo(
                    "Update check", "GitHub returned no release information.", parent=self.root
                )
            return
        latest = _version_tuple(tag)
        current = _version_tuple(ENGINE_VERSION)
        if latest > current:
            open_page = messagebox.askyesno(
                "Engine update available",
                f"A newer official engine is available.\n\n"
                f"Installed: {ENGINE_VERSION}\nLatest: {tag}\n\n"
                "Open the release page?",
                parent=self.root,
            )
            if open_page:
                webbrowser.open(url)
        elif not silent:
            messagebox.showinfo(
                "Update check",
                f"You are up to date.\n\nInstalled engine: {ENGINE_VERSION}\nLatest: {tag}",
                parent=self.root,
            )

