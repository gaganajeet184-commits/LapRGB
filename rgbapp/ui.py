"""Tkinter user interface for LapRGB."""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import colorchooser, messagebox, ttk

from .admin import is_admin, relaunch_as_admin
from .audio import AudioEngine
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
    resource_path,
    TEXT,
    WARNING,
    ZONE_EDITION,
    ZONE_EFFECTS,
    ZONE_EFFECT_BY_ID,
    ZONE_LABELS,
)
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
from .screen import ScreenEngine
from .settings import SettingsStore
from .startup import apply_startup, sync_existing_startup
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


def _visible_audio_styles() -> list[tuple[str, str, str]]:
    return [item for item in AUDIO_STYLES if ZONE_EDITION or item[0] != "zones"]


def _visible_screen_modes() -> list[tuple[str, str, str]]:
    return [item for item in SCREEN_MODES if ZONE_EDITION or item[0] != "zones"]


def _support_qr_path() -> Path:
    return resource_path(SUPPORT_QR_NAME)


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
        self._support_qr_photo: Any = None
        self._support_window: tk.Toplevel | None = None

        self._solid_rgb = list(self.settings.solid_color)
        self._zone_rgb = [list(colour) for colour in self.settings.zone_colors]
        self._zone_canvases: list[tk.Canvas] = []
        self._zone_hex_vars: list[tk.StringVar] = []
        self._zone_hex_entries: list[tk.Entry] = []
        self._zone_apply_var = tk.BooleanVar(value=True)
        self.rgb_sync = OpenRGBSync(self.settings)
        self.effects.set_external_sync(self.rgb_sync.request_sync)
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

        self.tray = TrayIcon(self._tray_dispatch)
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
        logo.create_text(18, 18, text="L", fill=ACCENT, font=(FONT_SEMI, 17, "bold"))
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
            text="♡ Support",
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
        if SUPPORT_URL or _support_qr_path().exists():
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
        for key, button in self.nav_buttons.items():
            if key == name:
                button.configure(bg=CARD, fg=TEXT, font=(FONT_SEMI, 10))
            else:
                button.configure(bg=BG_ALT, fg=MUTED, font=(FONT, 10))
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
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=(0, 16))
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
                label = effect["label"]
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

        layout_outer, layout_card = self._card(inner, fill="x", pady=(0, 10))
        self._card_title(
            layout_card,
            "Device setup",
            "LapRGB detects the laptop keyboard automatically. You can override the "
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
                "Restart LapRGB after changing this setting. A single-zone laptop "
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
                "looks wrong; LED order varies between models. It reconnects "
                "automatically and never blocks lighting."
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
            "LapRGB will use this layout after it restarts.\n\n"
            f"Saved preference: {self.layout_var.get()}\n"
            f"Current layout: {active}\n"
            f"Detected keyboard: {detected}\n\n"
            "Close LapRGB from the tray and open it again to apply the change.",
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
        self.settings.openrgb_sync = enabled
        self._schedule_save()
        if enabled:
            self.rgb_sync.start()
            self.rgb_sync.reconnect()
            self.effects.refresh()
            self._set_status("OpenRGB sync on", ACCENT)
        else:
            self._set_status("OpenRGB sync off", MUTED)
        try:
            if enabled:
                self.openrgb_status_label.configure(
                    text="Waiting for the OpenRGB bridge…", fg=WARNING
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
        self._set_status("OpenRGB colour layout updated", ACCENT)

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
        if getattr(self, "_openrgb_testing", False):
            return
        self._openrgb_testing = True

        def work() -> None:
            ok, detail = test_openrgb_connection(host, port)
            self._ui_queue.put(
                lambda: self._openrgb_test_done(ok, detail, host, port)
            )

        threading.Thread(target=work, name="OpenRGB-Test", daemon=True).start()

    def _openrgb_test_done(
        self, ok: bool, detail: str, host: str, port: int
    ) -> None:
        self._openrgb_testing = False
        try:
            self.openrgb_status_label.configure(
                text=detail, fg=SUCCESS if ok else WARNING
            )
        except Exception:
            pass
        if ok and self.settings.openrgb_sync:
            self.rgb_sync.reconnect()
            self.effects.refresh()
        log.info("OpenRGB test %s:%s -> %s (%s)", host, port, ok, detail)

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
        if SUPPORT_URL or _support_qr_path().exists():
            self._button(
                row, "Support LapRGB", self._open_support, "secondary"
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
                "Other RGB: optional OpenRGB SDK bridge on a background thread\n"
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
                "LapRGB by Gagan, built with AI pair-programming assistance from OpenCode.\n"
                "DeviceIoControl/CppKeyboardColour for the official engine and reverse-engineering notes.\n"
                "silent-ram/ClevoLEDKeyboardControl for the DCHU protocol reference.\n"
                "jath03/openrgb-python for the optional OpenRGB SDK bridge.\n"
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
        if SUPPORT_URL or support_qr.exists():
            support_outer, support = self._card(inner, fill="x", pady=(10, 0))
            self._card_title(support, "Support LapRGB")
            tk.Label(
                support,
                text=(
                    "LapRGB is free and made in my spare time. If it has made your "
                    "keyboard setup better, you can buy me a coffee. No pressure — "
                    "nothing is blocked."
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
                    self._support_qr_photo = ImageTk.PhotoImage(image)
                    tk.Label(
                        support,
                        image=self._support_qr_photo,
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
        self.settings.support_prompt_launches = min(
            1_000_000, self.settings.support_prompt_launches + 1
        )
        self.rgb_sync.start()
        self._schedule_save()
        self._poll()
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
            else:
                self.root.deiconify()
                self.root.iconify()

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
            self.hooks.stop()
        except Exception:
            log.exception("Error stopping hooks")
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
        elif action == "support":
            self._open_support()
        elif action == "exit":
            self._exit_app()

    # ------------------------------------------------------------------
    # Support prompt
    # ------------------------------------------------------------------
    def _open_support(self) -> None:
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
            window.title(f"Support {APP_NAME}")
            window.configure(bg=BG)
            window.resizable(False, False)
            window.transient(self.root)
            window.attributes("-topmost", True)
            frame = tk.Frame(window, bg=CARD, padx=22, pady=18)
            frame.pack(fill="both", expand=True, padx=12, pady=12)
            tk.Label(
                frame,
                text="Support LapRGB",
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
        if not (SUPPORT_URL or _support_qr_path().exists()):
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
            text="Thanks for using LapRGB",
            bg=CARD,
            fg=TEXT,
            font=(FONT_SEMI, 11),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            inner,
            text=(
                "LapRGB is free and made in my spare time. If it has made your "
                "keyboard setup better, you can scan the support QR in the About "
                "page. No pressure — nothing is blocked."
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
        self._button(row, "Support LapRGB", self._open_support, "primary").pack(side="left")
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
            self.now_title.configure(text=effect.get("label", "Effect"))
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
                    headers={"User-Agent": f"LapRGB/{APP_VERSION}"},
                )
                with urllib.request.urlopen(request, timeout=10) as response:
                    data = json.loads(response.read().decode("utf-8"))
                tag = str(data.get("tag_name", "")).strip()
                url = str(data.get("html_url") or ENGINE_RELEASES)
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

