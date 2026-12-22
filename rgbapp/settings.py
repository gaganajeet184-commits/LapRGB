"""Persistent settings stored as JSON in LapRGB's per-user data folder."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .constants import (
    DATA_DIR,
    DEFAULT_TRAY_EFFECTS,
    EFFECT_BY_ID,
    SETTINGS_FILE,
    ZONE_EFFECT_BY_ID,
)
from .device_calibration import normalise_device_calibrations
from .log import get_logger
from .shortcuts import DEFAULT_SHORTCUTS, normalise_shortcuts

log = get_logger("settings")


@dataclass
class Settings:
    # Appearance / current state
    solid_color: list[int] = field(default_factory=lambda: [0, 120, 255])
    # Keep the solid colour in step with the Windows wallpaper/theme colour.
    wallpaper_follow: bool = False
    # Three-zone layout colours.  Kept even in single-zone mode so switching
    # layouts never loses the selected zone palette.
    zone_colors: list[list[int]] = field(
        default_factory=lambda: [[255, 0, 0], [0, 255, 64], [0, 0, 255]]
    )
    brightness: int = 100
    speed: int = 100
    last_mode: str = "solid"          # solid | zones | effect | audio | screen | off
    last_effect: str = "breathe"
    last_page: str = "solid"
    window_geometry: str = ""

    # Audio
    audio_device: str = "default"     # "default" = follow the default output device
    audio_style: str = "adaptive"
    audio_sensitivity: int = 100
    audio_beat_flash: bool = False
    audio_beat_threshold: int = 60
    audio_silence_off: bool = True
    audio_silence_heartbeat: bool = True
    audio_noise_gate: int = 8

    # Screen
    screen_monitor: int = 1
    screen_mode: str = "dominant"
    screen_colour_mode: str = "nearest"  # nearest | exact
    screen_fps: int = 15
    screen_saturation: int = 100      # percent
    screen_smoothing: int = 0         # percent; 0 = exact, higher = crossfade
    screen_scale: int = 100

    # Behaviour
    close_to_tray: bool = True
    start_minimized: bool = False
    start_with_windows: bool = False
    restore_last_mode: bool = True
    power_off_on_exit: bool = False
    typing_pulse: bool = True
    typing_mode: str = ""              # off | on | always (empty = migrate)

    # System tray effect shortcuts.  Empty is valid: the Effects submenu then
    # simply shows a disabled "No effects selected" item.
    tray_effects: list[str] = field(
        default_factory=lambda: list(DEFAULT_TRAY_EFFECTS)
    )

    # Idle
    idle_dim_enabled: bool = False
    idle_dim_minutes: int = 5
    idle_off_enabled: bool = False
    idle_off_minutes: int = 15

    # Engine
    keyboard_layout: str = "auto"     # auto | single | triple
    color_engine: str = "auto"        # auto | direct | wmi | cli
    check_updates: bool = True
    cached_model_id: str = ""
    cached_model_name: str = ""
    cached_keyboard_type: str = ""

    # Optional OpenRGB SDK bridge.  The user must run OpenRGB and enable its
    # SDK server; LapRGB does not install or control OpenRGB itself.
    openrgb_sync: bool = False
    openrgb_host: str = "127.0.0.1"
    openrgb_port: int = 6742
    openrgb_zone_mode: str = "auto"   # auto | average | split
    # Per-device pause list for the Devices page.  Stable OpenRGB identifiers
    # are stored so a named device can be silenced without stopping the whole
    # bridge.
    openrgb_disabled_devices: list[str] = field(default_factory=list)

    # Direct controller lightbar sync.  This does not use OpenRGB: supported
    # Sony controllers are detected over USB/Bluetooth and mirrored directly.
    direct_rgb_sync: bool = True
    direct_rgb_brightness: int = 100

    # Optional Bluetooth LED strip.  The strip is whole-strip RGB, so a
    # three-zone frame is averaged before it is sent.  The address is the
    # Windows BLE address shown by the in-app scan.
    ble_strip_sync: bool = False
    ble_strip_address: str = ""
    ble_strip_name: str = ""
    ble_strip_protocol: str = "auto"   # auto | triones | elk

    # Per-device colour calibration profiles (keyed by stable device key)
    device_calibrations: dict[str, dict[str, Any]] = field(default_factory=dict)

    # Global keyboard shortcuts
    shortcuts_enabled: bool = True
    shortcuts: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_SHORTCUTS)
    )

    # Gaming / low-overhead mode
    low_overhead_mode: bool = True

    # Support prompt.  Kept deliberately quiet: no first-run popup, no
    # repeated nagging, and a permanent opt-out.
    support_prompt_launches: int = 0
    support_prompt_next_at: float = 0.0
    support_prompt_disabled: bool = False

    # Internal
    schema: int = 9

    def __post_init__(self) -> None:
        self.normalise()

    def normalise(self) -> None:
        self.schema = 9
        self.solid_color = _clamp_rgb(self.solid_color)
        self.wallpaper_follow = bool(getattr(self, "wallpaper_follow", False))
        self.zone_colors = _clamp_zone_colors(self.zone_colors)
        self.brightness = _clamp_int(self.brightness, 0, 100, 100)
        self.speed = _clamp_int(self.speed, 10, 300, 100)
        self.audio_sensitivity = _clamp_int(self.audio_sensitivity, 10, 300, 100)
        self.audio_noise_gate = _clamp_int(self.audio_noise_gate, 0, 50, 8)
        self.audio_beat_threshold = _clamp_int(self.audio_beat_threshold, 0, 100, 60)
        self.screen_monitor = _clamp_int(self.screen_monitor, 1, 64, 1)
        self.screen_fps = _clamp_int(self.screen_fps, 5, 30, 15)
        self.screen_saturation = _clamp_int(self.screen_saturation, 50, 250, 100)
        # 0 = send each sampled colour immediately.  Raise it only if you
        # want a deliberate crossfade between screen colours.
        self.screen_smoothing = _clamp_int(self.screen_smoothing, 0, 95, 0)
        # Normal screen colours use the top two levels (3 and 4).  The
        # dark-scene rule uses literal levels 0-3 and bypasses this scale.
        self.screen_scale = _clamp_int(self.screen_scale, 75, 100, 100)
        self.idle_dim_minutes = _clamp_int(self.idle_dim_minutes, 1, 240, 5)
        self.idle_off_minutes = _clamp_int(self.idle_off_minutes, 1, 480, 15)
        self.support_prompt_launches = _clamp_int(
            self.support_prompt_launches, 0, 1_000_000, 0
        )
        try:
            self.support_prompt_next_at = max(0.0, float(self.support_prompt_next_at))
        except (TypeError, ValueError):
            self.support_prompt_next_at = 0.0
        self.support_prompt_disabled = bool(self.support_prompt_disabled)
        audio_styles = {
            "adaptive",
            "zones",
            "spectrum",
            "beat",
            "both",
            "pulse",
            "vu",
            "rainbow",
            "classic",
        }
        if self.audio_style not in audio_styles:
            self.audio_style = "adaptive"
        # Both layouts are valid in the shared settings schema.  main.py
        # clamps zone-only choices when the user has selected a single-zone
        # layout, so switching back to 3-zone does not erase them permanently.
        if self.screen_mode not in {"dominant", "zones"}:
            self.screen_mode = "dominant"
        if self.screen_colour_mode not in {"nearest", "exact"}:
            self.screen_colour_mode = "nearest"
        if self.keyboard_layout not in {"auto", "single", "triple"}:
            self.keyboard_layout = "auto"
        if self.color_engine not in {"auto", "direct", "wmi", "cli"}:
            self.color_engine = "auto"
        self.openrgb_sync = bool(self.openrgb_sync)
        self.openrgb_host = str(self.openrgb_host or "127.0.0.1").strip()
        if not self.openrgb_host:
            self.openrgb_host = "127.0.0.1"
        self.openrgb_port = _clamp_int(self.openrgb_port, 1, 65535, 6742)
        if self.openrgb_zone_mode not in {"auto", "average", "split"}:
            self.openrgb_zone_mode = "auto"
        raw_disabled = getattr(self, "openrgb_disabled_devices", [])
        if not isinstance(raw_disabled, (list, tuple)):
            raw_disabled = []
        disabled: list[str] = []
        for identifier in raw_disabled:
            identifier = str(identifier or "").strip()
            if identifier and identifier not in disabled:
                disabled.append(identifier)
        self.openrgb_disabled_devices = disabled
        self.direct_rgb_sync = bool(self.direct_rgb_sync)
        self.direct_rgb_brightness = _clamp_int(
            self.direct_rgb_brightness, 0, 100, 100
        )
        valid_effects = set(EFFECT_BY_ID) | set(ZONE_EFFECT_BY_ID)
        raw_tray_effects = getattr(self, "tray_effects", DEFAULT_TRAY_EFFECTS)
        if not isinstance(raw_tray_effects, (list, tuple)):
            raw_tray_effects = DEFAULT_TRAY_EFFECTS
        cleaned: list[str] = []
        for effect_id in raw_tray_effects:
            effect_id = str(effect_id)
            if effect_id in valid_effects and effect_id not in cleaned:
                cleaned.append(effect_id)
        self.tray_effects = cleaned
        self.ble_strip_sync = bool(self.ble_strip_sync)
        self.ble_strip_address = str(self.ble_strip_address or "").strip()
        self.ble_strip_name = str(self.ble_strip_name or "").strip()
        if self.ble_strip_protocol not in {"auto", "triones", "elk"}:
            self.ble_strip_protocol = "auto"
        self.device_calibrations = normalise_device_calibrations(
            getattr(self, "device_calibrations", None)
        )
        self.shortcuts_enabled = bool(getattr(self, "shortcuts_enabled", True))
        self.shortcuts = normalise_shortcuts(getattr(self, "shortcuts", None))
        self.low_overhead_mode = bool(getattr(self, "low_overhead_mode", True))
        allowed_modes = {"solid", "effect", "audio", "screen", "off", "zones"}
        if self.last_mode not in allowed_modes:
            self.last_mode = "solid"
        if self.last_effect not in EFFECT_BY_ID and self.last_effect not in ZONE_EFFECT_BY_ID:
            self.last_effect = "breathe"
        # Migrate the old on/off typing flag.  "always" is the same-colour
        # brightness mode; "on" is the classic white flash.
        if self.typing_mode not in {"off", "on", "always"}:
            self.typing_mode = "always" if self.typing_pulse else "off"
        self.typing_pulse = self.typing_mode != "off"

    @property
    def rgb(self) -> tuple[int, int, int]:
        return tuple(self.solid_color)  # type: ignore[return-value]

    def set_rgb(self, rgb: tuple[int, int, int] | list[int]) -> None:
        self.solid_color = _clamp_rgb(rgb)

    def set_zones(self, colours: list[list[int]] | list[tuple[int, int, int]]) -> None:
        self.zone_colors = _clamp_zone_colors(colours)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        allowed = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in allowed}
        try:
            return cls(**clean)
        except (TypeError, ValueError):
            return cls()


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _clamp_rgb(value: Any) -> list[int]:
    try:
        r, g, b = (int(v) for v in value[:3])
        return [max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))]
    except (TypeError, ValueError, IndexError):
        return [0, 120, 255]


def _clamp_zone_colors(value: Any) -> list[list[int]]:
    defaults = [[255, 0, 0], [0, 255, 64], [0, 0, 255]]
    try:
        colours = [_clamp_rgb(colour) for colour in value[:3]]
    except (TypeError, ValueError, IndexError):
        return defaults
    while len(colours) < 3:
        colours.append(defaults[len(colours)])
    return colours


class SettingsStore:
    """Thread-safe settings store with atomic writes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or SETTINGS_FILE
        self._lock = threading.RLock()
        self.corrupt = False
        self.settings = self.load()

    def load(self) -> Settings:
        with self._lock:
            self.corrupt = False
            try:
                if self.path.exists():
                    # utf-8-sig tolerates a BOM written by PowerShell or Notepad.
                    raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                    if isinstance(raw, dict):
                        return Settings.from_dict(raw)
                    raise ValueError("settings root is not an object")
            except Exception as exc:
                # Corrupt settings should never prevent the app from starting,
                # but do not silently restore a mode the user did not choose.
                self.corrupt = True
                log.warning("Could not read settings %s: %s", self.path, exc)
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except OSError:
                    pass
            return Settings()

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(self.settings.to_dict(), indent=2, ensure_ascii=False)
            fd, tmp_name = tempfile.mkstemp(
                prefix="settings.", suffix=".tmp", dir=str(self.path.parent)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, self.path)
            finally:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def update(self, **kwargs: Any) -> None:
        with self._lock:
            for key, value in kwargs.items():
                if hasattr(self.settings, key):
                    setattr(self.settings, key, value)
            self.settings.normalise()
            self.save()


DATA_DIR.mkdir(parents=True, exist_ok=True)
