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
import winreg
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
from .device_calibration import (
    calibrate_colours_for_device,
    calibrate_for_device,
    clamp_rgb,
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


def resolve_zone_count(
    requested: str,
    keyboard_type: str,
    wmi_available: bool,
) -> int:
    """Resolve the lighting layout from the user's choice and the hardware.

    ``requested`` is ``auto``, ``single`` or ``triple``.  Auto trusts a
    recognised single/3-zone model first, then uses a live WMI interface for
    otherwise-unknown CLEVO hardware.  A user override always wins, even when
    the physical keyboard only has one zone; the controller then averages the
    three requested colours for the laptop panel.
    """
    requested = (requested or "auto").strip().lower()
    if requested == "triple":
        return 3
    if requested == "single":
        return 1
    if keyboard_type == "triple":
        return 3
    if keyboard_type == "single":
        return 1
    return 3 if wmi_available else 1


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


class WMIKeyboard:
    """Direct CLEVO WMI path for 3-zone keyboards.

    The upstream engine sends a ``Data`` value to the ``SetKBLED`` method on
    the ``CLEVO_GET`` WMI class.  Each zone is addressed separately:

        (zone << 24) | (blue << 16) | (red << 8) | green

    Zone values are 0xF0 (left), 0xF1 (middle), 0xF2 (right).  This is the
    same protocol used by the official engine's ``colours`` command.

    The 3-zone WMI interface depends on CLEVOMOF.dll being registered in
    ``HKLM\\SYSTEM\\CurrentControlSet\\Services\\WmiAcpi``.  We deliberately do
    not modify that registry key automatically; the app explains the
    prerequisite instead.  Many laptops already have it from the vendor's
    Control Center installation.
    """

    WMI_NAMESPACE = r"root\wmi"
    WMI_CLASS = "CLEVO_GET"
    WMI_METHOD = "SetKBLED"
    MOF_REG_KEY = r"SYSTEM\CurrentControlSet\Services\WmiAcpi"
    MOF_REG_VALUE = "MofImagePath"
    ZONE_CODES = (ZONE_LEFT, ZONE_MID, ZONE_RIGHT)

    def __init__(self) -> None:
        self.available = False
        self.path: Path | None = None
        self.detail = "pywin32 is not installed"
        self._object = None
        self._method = None
        self._in_params = None
        self._data_property = None
        self._thread_id: int | None = None
        self._lock = threading.RLock()
        self._last_zones: tuple[tuple[int, int, int], ...] | None = None
        self._last_send = 0.0
        self._load()

    @classmethod
    def mof_path(cls) -> Path:
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        return system_root / "SysWOW64" / "clevomof.dll"

    @classmethod
    def registered_mof_path(cls) -> str:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, cls.MOF_REG_KEY) as key:
                value, _kind = winreg.QueryValueEx(key, cls.MOF_REG_VALUE)
                return str(value or "")
        except OSError:
            return ""

    @classmethod
    def prerequisite_status(cls) -> tuple[bool, str]:
        """Return (ready, explanation) without sending any hardware command."""
        try:
            import win32com.client  # noqa: F401
        except Exception:
            return False, "pywin32 is not installed"

        registered = cls.registered_mof_path()
        expected = cls.mof_path()
        if not registered:
            return (
                False,
                "CLEVOMOF.dll is not registered. Install the CLEVO Control Center "
                "or register the bundled CLEVOMOF.dll for WMI (see README).",
            )
        normalised = registered.replace("/", "\\").lower()
        if "syswow64\\clevomof.dll" not in normalised:
            return (
                False,
                f"WmiAcpi MofImagePath points to {registered!r}; it must point to "
                r"C:\Windows\SysWOW64\clevomof.dll.",
            )
        if not expected.exists():
            return (
                False,
                f"{expected} is missing. Install the CLEVO Control Center or copy "
                "the bundled CLEVOMOF.dll there as an administrator.",
            )
        return True, registered

    def _load(self) -> None:
        ready, detail = self.prerequisite_status()
        if not ready:
            self.detail = detail
            log.info("3-zone WMI unavailable: %s", detail)
            return
        if self._connect():
            self.path = self.mof_path()
            self.available = True
            self.detail = detail
            log.info("3-zone WMI available (MOF=%s)", detail)
        else:
            self.detail = "CLEVO_GET WMI class is not available"

    def _connect(self) -> bool:
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            locator = win32com.client.Dispatch("WbemScripting.SWbemLocator")
            service = locator.ConnectServer(".", self.WMI_NAMESPACE)
            obj = service.Get(self.WMI_CLASS)
            method = obj.Methods_(self.WMI_METHOD)
            in_params = method.InParameters.SpawnInstance_()
            self._object = obj
            self._method = method
            self._in_params = in_params
            self._data_property = in_params.Properties_.Item("Data")
            self._thread_id = threading.get_ident()
            return True
        except Exception as exc:
            self._object = None
            self._method = None
            self._in_params = None
            self._data_property = None
            self._thread_id = None
            log.warning("Could not access %s WMI class: %s", self.WMI_CLASS, exc)
            return False

    def _ensure_object(self) -> bool:
        with self._lock:
            if self._object is not None and self._thread_id == threading.get_ident():
                return True
            # COM objects are apartment/thread-affine.  The effect thread is
            # the normal caller, but a reconnect from the UI thread must build
            # its own object rather than reusing one from another thread.
            return self._connect()

    def send_raw(self, code: int) -> bool:
        """Send one raw 32-bit SetKBLED value."""
        with self._lock:
            if not self.available or not self._ensure_object():
                return False
            try:
                self._data_property.Value = int(code) & 0xFFFFFFFF
                self._object.ExecMethod_(self.WMI_METHOD, self._in_params)
                return True
            except Exception as exc:
                self.detail = f"SetKBLED failed: {exc}"
                log.warning("SetKBLED failed: %s", exc)
                self._object = None
                self._method = None
                self._in_params = None
                self._data_property = None
                self._thread_id = None
                return False

    @staticmethod
    def _pack(zone: int, colour: tuple[int, int, int]) -> int:
        r, g, b = (max(0, min(255, int(channel))) for channel in colour[:3])
        # The upstream engine calls this layout B8R8G8.
        return ((zone & 0xFF) << 24) | (b << 16) | (r << 8) | g

    def set_colours(
        self, colours: Iterable[tuple[int, int, int]], force: bool = False
    ) -> bool:
        values = [tuple(int(c) for c in colour[:3]) for colour in colours]  # type: ignore[index]
        if len(values) != 3:
            return False
        now = time.perf_counter()
        key = tuple(values)  # type: ignore[assignment]
        with self._lock:
            if not force and key == self._last_zones and now - self._last_send < 0.5:
                return True
        ok = True
        for zone, colour in zip(self.ZONE_CODES, values):
            if not self.send_raw(self._pack(zone, colour)):
                ok = False
                break
        if ok:
            with self._lock:
                self._last_zones = key  # type: ignore[assignment]
                self._last_send = time.perf_counter()
        return ok

    def set_colour(self, r: int, g: int, b: int, force: bool = False) -> bool:
        return self.set_colours([(r, g, b)] * 3, force=force)

    def set_power(self, on: bool) -> bool:
        # There is no separate power method in the protocol.  Black is the
        # portable way to switch a 3-zone keyboard off.
        return self.set_colours([(0, 0, 0)] * 3, force=True) if not on else True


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

    def __init__(
        self,
        settings: Settings,
        force_mode: str | None = None,
        layout_override: str | None = None,
    ) -> None:
        self.settings = settings
        self.info = detect_keyboard_info(settings)
        self.direct = DCHUKeyboard()
        requested = (layout_override or settings.keyboard_layout or "auto").strip().lower()
        if requested not in {"auto", "single", "triple"}:
            requested = "auto"
        self.requested_layout = requested
        # Probe WMI for recognised 3-zone hardware, an explicit 3-zone layout,
        # unknown models, or a manual engine override.  Some supported CLEVO
        # models share subsystem IDs with other machines, so auto mode needs
        # the live WMI check when the model table does not identify the panel.
        self.wmi = (
            WMIKeyboard()
            if (
                self.info.keyboard_type != "single"
                or requested == "triple"
                or force_mode == "wmi"
            )
            else None
        )
        self.cli = CLIKeyboard()
        self._lock = threading.RLock()
        self._last_rgb: tuple[int, int, int] | None = None
        self._last_error = ""
        self._test_color: tuple[int, int, int] | None = None
        self._test_until = 0.0
        self._mode = self._choose_mode(force_mode or settings.color_engine)
        self.active_zones = self.resolve_zone_count(requested)
        log.info(
            "Keyboard controller mode=%s layout=%s active_zones=%s direct=%s wmi=%s cli=%s",
            self._mode,
            requested,
            self.active_zones,
            self.direct.available,
            bool(self.wmi and self.wmi.available),
            self.cli.available,
        )

    def _choose_mode(self, preferred: str) -> str:
        if preferred == "cli":
            return "cli" if self.cli.available else "none"
        if preferred == "direct":
            if self.direct.available:
                return "direct"
            if self.wmi is not None and self.wmi.available:
                return "wmi"
            return "cli" if self.cli.available else "none"
        if preferred == "wmi":
            if self.wmi is not None and self.wmi.available:
                return "wmi"
            if self.direct.available:
                return "direct"
            return "cli" if self.cli.available else "none"
        # auto: use the protocol that matches the detected keyboard first.
        if self.info.channel == "wmi" and self.wmi is not None and self.wmi.available:
            return "wmi"
        if (
            self.requested_layout == "triple"
            and self.wmi is not None
            and self.wmi.available
        ):
            return "wmi"
        if self.direct.available:
            return "direct"
        if self.wmi is not None and self.wmi.available:
            return "wmi"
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
    def supports_zones(self) -> bool:
        """True when per-zone colours can be sent on the active path."""
        if self.info.keyboard_type == "triple":
            return True
        return bool(
            self._mode == "wmi"
            and self.wmi is not None
            and self.wmi.available
        )

    def resolve_zone_count(self, requested: str | None = None) -> int:
        """Resolve the active lighting layout for the current hardware."""
        return resolve_zone_count(
            requested or self.requested_layout,
            self.info.keyboard_type,
            bool(self.wmi is not None and self.wmi.available),
        )

    def set_active_zones(self, count: int) -> None:
        self.active_zones = 3 if int(count) == 3 else 1

    @property
    def layout_label(self) -> str:
        return "3-zone" if self.active_zones == 3 else "single-zone"

    @property
    def last_error(self) -> str:
        return self._last_error

    def _wire_color(self, raw_rgb: tuple[int, int, int]) -> tuple[int, int, int]:
        return calibrate_for_device(
            clamp_rgb(raw_rgb), getattr(self, "settings", None), "keyboard:built-in"
        )

    def _wire_zones(
        self, zones: list[tuple[int, int, int]]
    ) -> list[tuple[int, int, int]]:
        return calibrate_colours_for_device(
            zones, getattr(self, "settings", None), "keyboard:built-in"
        )

    def flash(self, color: tuple[int, int, int] = (255, 0, 0), seconds: float = 3.0) -> bool:
        """Temporarily show ``color`` on the keyboard alone for calibration testing."""
        rgb = clamp_rgb(color)
        with self._lock:
            self._test_color = rgb
            self._test_until = time.monotonic() + max(0.2, float(seconds))
            self._last_rgb = None
        return self.apply(*rgb, force=True)

    def clear_flash(self) -> None:
        with self._lock:
            self._test_color = None
            self._test_until = 0.0
            self._last_rgb = None

    def repaint(self) -> None:
        with self._lock:
            test_color = getattr(self, "_test_color", None)
            test_until = getattr(self, "_test_until", 0.0)
            self._last_rgb = None
        if test_color is not None and time.monotonic() < test_until:
            self.apply(*test_color, force=True)

    def apply(self, r: int, g: int, b: int, force: bool = False) -> bool:
        raw_rgb = clamp_rgb((r, g, b))
        test_color = getattr(self, "_test_color", None)
        if test_color is not None:
            if time.monotonic() < getattr(self, "_test_until", 0.0):
                raw_rgb = test_color
            else:
                self._test_color = None
                self._test_until = 0.0
                force = True
        rgb = self._wire_color(raw_rgb)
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

            if self._mode == "wmi":
                ok = bool(self.wmi and self.wmi.set_colour(*rgb))
                if ok:
                    self._last_rgb = rgb
                    return True
                self._last_error = (
                    self.wmi.detail if self.wmi is not None else "3-zone WMI failed"
                )
                log.warning("3-zone WMI colour failed: %s", self._last_error)
                if self.cli.available:
                    self._mode = "cli"
                else:
                    self._mode = "none"
                # Fall through to the CLI path below if available.
                if self._mode == "cli":
                    ok = self.cli.set_colour(*rgb)
                    if ok:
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
        test_color = getattr(self, "_test_color", None)
        if test_color is not None:
            if time.monotonic() < getattr(self, "_test_until", 0.0):
                zones = [test_color] * len(zones)
            else:
                self._test_color = None
                self._test_until = 0.0
        with self._lock:
            if self._mode == "wmi" and self.wmi is not None and self.wmi.available:
                ok = self.wmi.set_colours(self._wire_zones(zones))
                if ok:
                    self._last_rgb = None
                    return True
                self._last_error = self.wmi.detail
                log.warning("3-zone WMI failed: %s", self._last_error)
                if self.cli.available:
                    self._mode = "cli"
                else:
                    self._mode = "none"
                    return False
            if self._mode == "cli" and self.info.keyboard_type == "triple":
                ok = self.cli.set_colours(self._wire_zones(zones))
                if ok:
                    self._last_rgb = None
                else:
                    self._last_error = "3-zone CLI colour command failed"
                return ok
            # Single-zone hardware, an unknown fallback or a mode that only has the
            # averaged path: average the requested zones so the app still produces
            # sensible light.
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
            if self._mode == "wmi":
                if self.wmi is not None and self.wmi.available:
                    if not on:
                        ok = self.wmi.set_power(False)
                        if ok:
                            self._last_rgb = (0, 0, 0)
                        return ok
                    return True
                return False
            if self._mode == "cli":
                ok = self.cli.power(on)
                if ok and not on:
                    self._last_rgb = (0, 0, 0)
                return ok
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
            "wmi": bool(self.wmi and self.wmi.available),
            "wmi_detail": self.wmi.detail if self.wmi is not None else "",
            "cli": self.cli.available,
            "model_id": self.info.model_id_hex,
            "model_name": self.info.model_name,
            "keyboard_type": self.info.keyboard_type,
            "type_label": self.info.type_label,
            "requested_layout": self.requested_layout,
            "active_zones": self.active_zones,
            "layout_label": self.layout_label,
            "channel": self.info.channel,
            "laptop": self.info.laptop,
            "last_error": self._last_error,
            "engine": f"{ENGINE_NAME} {ENGINE_VERSION}",
            "dll_path": str(self.direct.path) if self.direct.path else "",
            "cli_path": str(self.cli.path) if self.cli.path else "",
        }
