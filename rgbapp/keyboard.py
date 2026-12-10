"""Keyboard control.

Primary path: call InsydeDCHU.dll directly via ctypes. This is the same
protocol used by CLEVO_KeyboardColour.exe, but it avoids spawning a process for
every frame. That is what makes smooth audio/screen sync possible.

Fallback path: the official CLEVO_KeyboardColour.exe CLI.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .constants import (
    BASE_DIR,
    DEBUG_MODEL_ID,
    ENGINE_NAME,
    ENGINE_VERSION,
    SINGLE_ZONE_MODELS,
    TRIPLE_ZONE_MODELS,
    resource_path,
)
from .log import get_logger
from .settings import Settings

log = get_logger("keyboard")

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
DCHU_COMMAND = 0x67
DCHU_OK = 0x67
ZONE_ALL = 0xF0
ZONE_LEFT = 0xF0
ZONE_MID = 0xF1
ZONE_RIGHT = 0xF2


@dataclass
class KeyboardInfo:
    model_id: int = 0
    model_name: str = "Unknown"
    laptop: str = ""
    keyboard_type: str = "unknown"   # single | triple | unknown
    channel: str = "unknown"         # insyde | wmi | unknown
    source: str = "none"

    @property
    def zone_count(self) -> int:
        return 3 if self.keyboard_type == "triple" else 1

    @property
    def type_label(self) -> str:
        return {
            "single": "Single-zone RGB",
            "triple": "3-zone RGB",
            "unknown": "Unknown RGB",
        }.get(self.keyboard_type, "Unknown RGB")

    @property
    def model_id_hex(self) -> str:
        return f"0x{self.model_id:08X}" if self.model_id else "unknown"


def _run_powershell(script: str, timeout: float = 8.0) -> str:
    try:
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return (completed.stdout or "").strip()
    except Exception as exc:
        log.debug("PowerShell query failed: %s", exc)
        return ""


def detect_keyboard_info(settings: Settings | None = None) -> KeyboardInfo:
    """Read the PCI subsystem ID used by the official engine to identify the model."""
    info = KeyboardInfo()

    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$pnp = Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.PNPDeviceID -match 'SUBSYS_[0-9A-Fa-f]{4}1558' } | "
        "Select-Object -First 1 -ExpandProperty PNPDeviceID;"
        "$cs = Get-CimInstance Win32_ComputerSystem;"
        'Write-Output ("{0}|{1}|{2}" -f $pnp, $cs.Manufacturer, $cs.Model)'
    )
    raw = _run_powershell(script)
    pnp = ""
    if raw:
        parts = raw.split("|")
        pnp = parts[0].strip()
        if len(parts) >= 3:
            info.laptop = f"{parts[1].strip()} {parts[2].strip()}".strip()

    match = re.search(r"SUBSYS_([0-9A-Fa-f]{4})1558", pnp or "")
    if match:
        info.model_id = int(match.group(1), 16)
        info.source = "wmi"

    if not info.model_id and settings and settings.cached_model_id:
        try:
            info.model_id = int(settings.cached_model_id, 0)
            info.source = "cache"
        except ValueError:
            pass

    if info.model_id in SINGLE_ZONE_MODELS:
        info.model_name = SINGLE_ZONE_MODELS[info.model_id]
        info.keyboard_type = "single"
        info.channel = "insyde"
    elif info.model_id in TRIPLE_ZONE_MODELS:
        info.model_name = TRIPLE_ZONE_MODELS[info.model_id]
        info.keyboard_type = "triple"
        info.channel = "wmi"
    elif info.model_id == DEBUG_MODEL_ID:
        info.model_name = "CLEVO debug model"
        info.keyboard_type = "triple"
        info.channel = "debug"
    else:
        info.keyboard_type = "unknown"
        info.channel = "unknown"

    if info.model_name == "Unknown" and info.laptop:
        info.model_name = info.laptop

    if settings is not None:
        settings.cached_model_id = f"0x{info.model_id:08X}" if info.model_id else ""
        settings.cached_model_name = info.model_name
        settings.cached_keyboard_type = info.keyboard_type

    log.info(
        "Keyboard detection: model=%s name=%s type=%s channel=%s laptop=%s source=%s",
        info.model_id_hex,
        info.model_name,
        info.keyboard_type,
        info.channel,
        info.laptop or "?",
        info.source,
    )
    return info


class DCHUKeyboard:
    """Direct InsydeDCHU.dll interface."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.available = False
        self._dll: ctypes.WinDLL | None = None
        self._fn = None
        self._load()

    def _load(self) -> None:
        path = resource_path("InsydeDCHU.dll")
        if not path.exists():
            log.warning("InsydeDCHU.dll not found")
            return
        try:
            self._dll = ctypes.WinDLL(str(path))
            self._fn = self._dll.SetDCHU_Data
            self._fn.argtypes = [
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ubyte),
                ctypes.c_ulong,
            ]
            self._fn.restype = ctypes.c_ulong
            self.path = path
            self.available = True
            log.info("Loaded InsydeDCHU.dll: %s", path)
        except Exception as exc:
            log.exception("Failed to load InsydeDCHU.dll: %s", exc)
            self.available = False

    def send_raw(self, args: int) -> int | None:
        if not self.available or self._fn is None:
            return None
        try:
            buf = (ctypes.c_ubyte * 4)(*(int(args) & 0xFFFFFFFF).to_bytes(4, "little"))
            result = int(self._fn(DCHU_COMMAND, buf, 4))
            return result
        except Exception as exc:
            log.exception("SetDCHU_Data failed: %s", exc)
            self.available = False
            return None

    def set_rgb(self, r: int, g: int, b: int) -> bool:
        """24-bit colour path used by the official engine's `colour` command.

        Payload layout is B8R8G8 with the 0xF0 prefix (single-zone / all zones).
        """
        r = max(0, min(255, int(r)))
        g = max(0, min(255, int(g)))
        b = max(0, min(255, int(b)))
        args = (ZONE_ALL << 24) | (b << 16) | (r << 8) | g
        result = self.send_raw(args)
        return result == DCHU_OK

    def set_rgb_9bit(self, r: int, g: int, b: int) -> bool:
        """Direct static-colour path: 9-bit compact colour (512 colours)."""
        r3 = (max(0, min(255, int(r))) >> 5) & 0x07
        g3 = (max(0, min(255, int(g))) >> 5) & 0x07
        b3 = (max(0, min(255, int(b))) >> 5) & 0x07
        args = r3 | (g3 << 3) | (b3 << 6)
        return self.send_raw(args) == DCHU_OK

    def set_power(self, on: bool) -> bool:
        # Hardware power sub-command (Local7=4): 0x0D = on, 0x0E = off.
        args = (0x4 << 28) | (0x0D if on else 0x0E)
        return self.send_raw(args) == DCHU_OK

    def set_brightness_hw(self, level: int) -> bool:
        """Hardware brightness (Local7=0xD).

        The Acer A715 / CLEVO A715XX exposes four levels, 0..4 (the native
        Acer panel also shows four). Values above 4 are not valid and can be
        masked to a lower level by the firmware.
        """
        level = max(0, min(4, int(level)))
        args = (0xD << 28) | (level << 12)
        return self.send_raw(args) == DCHU_OK


class CLIKeyboard:
    """Fallback using the official CLEVO_KeyboardColour.exe."""

    def __init__(self) -> None:
        self.path = resource_path("CLEVO_KeyboardColour.exe")
        self.available = self.path.exists()
        self._proc: subprocess.Popen | None = None
        self._last_solid = 0.0
        self._lock = threading.RLock()
        if self.available:
            log.info("CLI engine available: %s", self.path)
        else:
            log.warning("CLEVO_KeyboardColour.exe not found")

    def _run(self, args: list[str], timeout: float = 6.0) -> subprocess.CompletedProcess | None:
        if not self.available:
            return None
        try:
            return subprocess.run(
                [str(self.path), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            # WinError 740 means the caller is not elevated.
            log.warning("CLI command failed (%s): %s", " ".join(args), exc)
            return None
        except subprocess.TimeoutExpired:
            log.warning("CLI command timed out: %s", " ".join(args))
            return None

    def set_colour(self, r: int, g: int, b: int) -> bool:
        with self._lock:
            now = time.perf_counter()
            if now - self._last_solid < 0.09:
                return True
            self._last_solid = now
        colour = f"0x{r:02X}{g:02X}{b:02X}"
        result = self._run(["colour", colour], timeout=4.0)
        return bool(result and result.returncode == 0)

    def set_colours(self, colours: Iterable[tuple[int, int, int]]) -> bool:
        values = list(colours)
        if len(values) != 3:
            return False
        args = ["colours", *[f"0x{r:02X}{g:02X}{b:02X}" for r, g, b in values]]
        result = self._run(args, timeout=4.0)
        return bool(result and result.returncode == 0)

    def power(self, on: bool) -> bool:
        result = self._run(["backlight", "on" if on else "off"], timeout=4.0)
        return bool(result and result.returncode == 0)

    def theme(self, name: str, speed: int | None = None) -> bool:
        self.kill()
        args = ["theme", name]
        if speed:
            args += ["--speed", str(max(1, min(250, int(speed))))]
        try:
            self._proc = subprocess.Popen(
                [str(self.path), *args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
            return True
        except OSError as exc:
            log.warning("CLI theme failed: %s", exc)
            return False

    def model(self) -> str:
        result = self._run(["--model"], timeout=8.0)
        if result and result.stdout:
            return result.stdout.strip()
        return ""

    def kill(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


class KeyboardController:
    """High-level facade used by the effects engine and the UI."""

    def __init__(self, settings: Settings, force_mode: str | None = None) -> None:
        self.settings = settings
        self.info = detect_keyboard_info(settings)
        self.direct = DCHUKeyboard()
        self.cli = CLIKeyboard()
        self._lock = threading.RLock()
        self._last_rgb: tuple[int, int, int] | None = None
        self._last_error = ""
        self._mode = self._choose_mode(force_mode or settings.color_engine)
        log.info(
            "Keyboard controller mode=%s direct=%s cli=%s",
            self._mode,
            self.direct.available,
            self.cli.available,
        )

    def _choose_mode(self, preferred: str) -> str:
        if preferred == "cli":
            return "cli" if self.cli.available else "none"
        if preferred == "direct":
            return "direct" if self.direct.available else ("cli" if self.cli.available else "none")
        # auto
        if self.info.channel == "wmi":
            return "cli" if self.cli.available else "none"
        if self.direct.available:
            return "direct"
        return "cli" if self.cli.available else "none"

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def available(self) -> bool:
        return self._mode != "none"

    @property
    def is_direct(self) -> bool:
        return self._mode == "direct"

    @property
    def last_error(self) -> str:
        return self._last_error

    def apply(self, r: int, g: int, b: int, force: bool = False) -> bool:
        rgb = (int(r), int(g), int(b))
        if not force and self._last_rgb == rgb:
            return True

        with self._lock:
            if self._mode == "direct":
                ok = self.direct.set_rgb(*rgb)
                if not ok:
                    self._last_error = "Direct DLL call failed"
                    log.warning("Direct DLL call failed; falling back to CLI if possible")
                    if self.cli.available:
                        self._mode = "cli"
                    else:
                        self._mode = "none"
                        return False
                else:
                    self._last_rgb = rgb
                    return True

            if self._mode == "cli":
                ok = self.cli.set_colour(*rgb)
                if ok:
                    self._last_rgb = rgb
                    return True
                self._last_error = "CLI colour command failed (is the app elevated?)"
                return False

        return False

    def apply_zones(self, zones: list[tuple[int, int, int]]) -> bool:
        if not zones:
            return False
        if self.info.keyboard_type == "triple" and self._mode == "cli":
            return self.cli.set_colours(zones)
        # Single-zone hardware: average the requested zones.
        r = sum(z[0] for z in zones) // len(zones)
        g = sum(z[1] for z in zones) // len(zones)
        b = sum(z[2] for z in zones) // len(zones)
        return self.apply(r, g, b)

    def set_brightness(self, level: int) -> bool:
        """Set the hardware brightness level (0..4) when using the direct DLL."""
        if self._mode == "direct":
            return self.direct.set_brightness_hw(level)
        return False

    def power(self, on: bool) -> bool:
        with self._lock:
            if self._mode == "direct":
                if self.direct.set_power(on):
                    if not on:
                        self._last_rgb = (0, 0, 0)
                    return True
                # Fall back to black / blue if the power sub-command is rejected.
                if not on:
                    ok = self.direct.set_rgb(0, 0, 0)
                    if ok:
                        self._last_rgb = (0, 0, 0)
                    return ok
                return self.direct.set_rgb(0, 0, 255)
            if self._mode == "cli":
                return self.cli.power(on)
        return False

    def set_theme(self, name: str, speed: int | None = None) -> bool:
        """Only for the CLI fallback. Direct mode implements themes in Python."""
        if self.cli.available:
            self._mode = "cli"
            return self.cli.theme(name, speed)
        return False

    def stop(self) -> None:
        with self._lock:
            self.cli.kill()

    def status(self) -> dict:
        return {
            "mode": self._mode,
            "available": self.available,
            "direct": self.direct.available,
            "cli": self.cli.available,
            "model_id": self.info.model_id_hex,
            "model_name": self.info.model_name,
            "keyboard_type": self.info.keyboard_type,
            "type_label": self.info.type_label,
            "channel": self.info.channel,
            "laptop": self.info.laptop,
            "last_error": self._last_error,
            "engine": f"{ENGINE_NAME} {ENGINE_VERSION}",
            "dll_path": str(self.direct.path) if self.direct.path else "",
            "cli_path": str(self.cli.path) if self.cli.path else "",
        }
