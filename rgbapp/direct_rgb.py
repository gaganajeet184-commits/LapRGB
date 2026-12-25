"""Direct RGB output for Sony DualShock 4 controllers.

OpenRGB remains the broad bridge for third-party RGB hardware, but a controller
should not need another app just to light up.  This module talks to the
controller's HID output report over USB or Bluetooth on Windows and mirrors the
current keyboard colour to the lightbar.  It is deliberately small and
best-effort: a missing controller, a disconnected Bluetooth link or a locked
device never blocks the lighting engine.

When DS4Windows is running it exposes a virtual DualShock 4 on ViGEmBus beside
the real pad and forwards the virtual pad's lightbar writes to the physical
controller.  Both collections are therefore kept up to date, and the current
colour is re-asserted periodically.  Without that keepalive, DS4Windows' own
output reports or a game writing to the virtual pad would replace a static
lightbar colour until the next colour change.
"""

from __future__ import annotations

import ctypes
import hashlib
import threading
import time
import zlib
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

from .device_calibration import calibrate_for_device
from .log import get_logger

log = get_logger("direct_rgb")

try:  # Optional at import time so a stripped build still starts.
    import hid as _hid
except Exception as exc:  # pragma: no cover - depends on the installed build
    _hid = None
    _HID_IMPORT_ERROR = str(exc)
else:
    _HID_IMPORT_ERROR = ""

SONY_VENDOR_ID = 0x054C
DUALSHOCK4_MODELS = {
    0x05C4: "DualShock 4",
    0x09CC: "DualShock 4 v2",
}
DS4_BT_REPORT_LENGTH = 78
DS4_USB_REPORT_LENGTH = 32
_SCAN_INTERVAL = 4.0
_WRITE_INTERVAL = 0.045
_KEEPALIVE_INTERVAL = 0.1


@dataclass(frozen=True)
class DirectRGBDevice:
    """One HID controller collection that can accept a lightbar report."""

    key: str
    name: str
    transport: str
    vendor_id: int
    product_id: int
    path: bytes
    virtual: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "transport": self.transport,
            "virtual": self.virtual,
        }


def hid_available() -> bool:
    """Return True when the optional HID enumeration package is present."""
    return _hid is not None


def hid_error() -> str:
    return _HID_IMPORT_ERROR


def _transport(info: dict[str, Any], path: bytes) -> str:
    bus_type = int(info.get("bus_type", 0) or 0)
    if bus_type == 2:
        return "Bluetooth"
    if bus_type == 1:
        return "USB"
    upper = path.upper()
    if b"BTHENUM" in upper or b"00001124" in upper:
        return "Bluetooth"
    return "USB"


_VIGEM_CACHE: dict[str, bool] = {}
_VIGEM_CACHE_LOCK = threading.Lock()
_CFGMGR32 = None
_CFGMGR32_BOUND = False


def _bind_cfgmgr32():
    """Bind the Configuration Manager APIs needed to inspect device parents."""
    global _CFGMGR32, _CFGMGR32_BOUND
    if _CFGMGR32_BOUND:
        return _CFGMGR32
    _CFGMGR32_BOUND = True
    if not hasattr(ctypes, "WinDLL"):
        return None
    try:
        dll = ctypes.WinDLL("cfgmgr32", use_last_error=True)
        dll.CM_Locate_DevNodeW.argtypes = [
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPCWSTR,
            wintypes.ULONG,
        ]
        dll.CM_Locate_DevNodeW.restype = wintypes.ULONG
        dll.CM_Get_Parent.argtypes = [
            ctypes.POINTER(wintypes.DWORD),
            wintypes.DWORD,
            wintypes.ULONG,
        ]
        dll.CM_Get_Parent.restype = wintypes.ULONG
        dll.CM_Get_Device_IDW.argtypes = [
            wintypes.DWORD,
            wintypes.LPWSTR,
            wintypes.ULONG,
            wintypes.ULONG,
        ]
        dll.CM_Get_Device_IDW.restype = wintypes.ULONG
        _CFGMGR32 = dll
    except Exception:
        log.debug("Could not bind Configuration Manager APIs", exc_info=True)
        _CFGMGR32 = None
    return _CFGMGR32


def _hid_instance_id(path_text: str) -> str:
    """Turn a Windows HID interface path/location into a device instance ID."""
    upper = path_text.upper()
    index = upper.find("HID#")
    if index < 0:
        return ""
    tail = path_text[index:]
    interface = tail.find("#{")
    if interface >= 0:
        tail = tail[:interface]
    parts = [part for part in tail.split("#") if part]
    if len(parts) < 3:
        return ""
    return "\\".join(parts[:3])


def _is_vigem_instance(instance_id: str) -> bool | None:
    """Return True when a HID device hangs off a root-enumerated virtual bus.

    ``None`` means the device node could not be inspected (for example a
    removed controller that only left a phantom entry behind), so callers do
    not cache it as a definitive answer.
    """
    dll = _bind_cfgmgr32()
    if dll is None or not instance_id:
        return None
    device = wintypes.DWORD(0)
    try:
        if dll.CM_Locate_DevNodeW(ctypes.byref(device), instance_id, 0) != 0:
            return None
        buffer = ctypes.create_unicode_buffer(512)
        for _ in range(8):
            if dll.CM_Get_Device_IDW(device.value, buffer, 512, 0) != 0:
                return None
            identifier = buffer.value.lower()
            if "vigem" in identifier or identifier.startswith("root\\system"):
                return True
            parent = wintypes.DWORD(0)
            if dll.CM_Get_Parent(ctypes.byref(parent), device.value, 0) != 0:
                return False
            if parent.value in (0, device.value):
                return False
            device = parent
    except Exception:
        log.debug("Could not inspect HID device parents", exc_info=True)
        return None
    return False


def is_vigem_virtual_path(path: object) -> bool:
    """Identify a DS4Windows/ViGEm virtual controller by its HID path.

    DS4Windows creates a virtual DualShock 4 on ViGEmBus so games see a native
    controller.  Its HID interface looks like a real USB DualShock 4, so the
    parent chain (``ROOT\\SYSTEM`` / ViGEmBus) is what tells them apart.
    """
    if isinstance(path, (bytes, bytearray)):
        text = bytes(path).decode("utf-8", "ignore")
    else:
        text = str(path or "")
    if not text:
        return False
    if "vigem" in text.lower():
        return True
    instance_id = _hid_instance_id(text)
    if not instance_id:
        return False
    cache_key = instance_id.upper()
    with _VIGEM_CACHE_LOCK:
        cached = _VIGEM_CACHE.get(cache_key)
    if cached is not None:
        return cached
    result = _is_vigem_instance(instance_id)
    if result is None:
        return False
    with _VIGEM_CACHE_LOCK:
        if len(_VIGEM_CACHE) > 64:
            _VIGEM_CACHE.clear()
        _VIGEM_CACHE[cache_key] = result
    return result


def enumerate_devices() -> list[DirectRGBDevice]:
    """Find supported Sony controller output collections.

    A DualShock 4 exposes more than one HID collection.  The gamepad collection
    (usage page 1, usage 5) is the one that accepts the lightbar output report.
    """
    if _hid is None:
        return []
    try:
        raw = _hid.enumerate(SONY_VENDOR_ID)
    except Exception as exc:
        log.debug("HID enumeration failed: %s", exc)
        return []

    devices: list[DirectRGBDevice] = []
    seen_paths: set[bytes] = set()
    for info in raw:
        try:
            product_id = int(info.get("product_id", 0) or 0)
            if product_id not in DUALSHOCK4_MODELS:
                continue
            usage_page = int(info.get("usage_page", 0) or 0)
            usage = int(info.get("usage", 0) or 0)
            if usage_page not in (0, 1) or usage not in (0, 5):
                continue
            path = info.get("path") or b""
            if isinstance(path, str):
                path = path.encode("utf-8", "ignore")
            if not isinstance(path, (bytes, bytearray)) or not path:
                continue
            path = bytes(path)
            if path in seen_paths:
                continue
            seen_paths.add(path)
            transport = _transport(info, path)
            model = DUALSHOCK4_MODELS[product_id]
            virtual = is_vigem_virtual_path(path)
            name = f"{model} (virtual)" if virtual else f"{model} ({transport})"
            key = hashlib.sha1(path).hexdigest()[:12]
            devices.append(
                DirectRGBDevice(
                    key=key,
                    name=name,
                    transport=transport,
                    vendor_id=SONY_VENDOR_ID,
                    product_id=product_id,
                    path=path,
                    virtual=virtual,
                )
            )
        except Exception:
            log.debug("Ignoring malformed HID device: %r", info, exc_info=True)
    return devices


def ds4_report(color: tuple[int, int, int], transport: str) -> bytes:
    """Build a DualShock 4 lightbar-only output report.

    The Bluetooth report carries a CRC over a synthetic report ID (0xA2).  USB
    uses report 0x05.  Only the lightbar valid flag is set, so rumble and audio
    settings belonging to the game are left alone.
    """
    r = max(0, min(255, int(color[0])))
    g = max(0, min(255, int(color[1])))
    b = max(0, min(255, int(color[2])))
    if transport == "Bluetooth":
        report = bytearray(DS4_BT_REPORT_LENGTH)
        report[0] = 0x11
        report[1] = 0xC0
        report[3] = 0x02
        report[6] = 0x00
        report[8] = r
        report[9] = g
        report[10] = b
        crc = zlib.crc32(b"\xa2" + bytes(report[:74])) & 0xFFFFFFFF
        report[74:78] = crc.to_bytes(4, "little")
        return bytes(report)

    report = bytearray(DS4_USB_REPORT_LENGTH)
    report[0] = 0x05
    report[1] = 0x02
    report[6] = r
    report[7] = g
    report[8] = b
    return bytes(report)


class _HidOutput:
    """A Windows HID output handle opened with CreateFileW.

    hidapi's normal write path can silently drop Bluetooth output reports on
    some adapters.  HidD_SetOutputReport uses the control pipe and is the
    reliable path for the DS4 lightbar.
    """

    _kernel32 = None
    _hid_dll = None
    _bound = False

    def __init__(self, device: DirectRGBDevice) -> None:
        self.device = device
        self._handle: Any = None
        self._last_error = ""

    @classmethod
    def _bind(cls) -> None:
        if cls._bound:
            return
        cls._bound = True
        if not hasattr(ctypes, "WinDLL"):
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            hid_dll = ctypes.WinDLL("hid", use_last_error=True)
            kernel32.CreateFileW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.HANDLE,
            ]
            kernel32.CreateFileW.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            hid_dll.HidD_SetOutputReport.argtypes = [
                wintypes.HANDLE,
                ctypes.c_void_p,
                wintypes.ULONG,
            ]
            hid_dll.HidD_SetOutputReport.restype = wintypes.BOOLEAN
            cls._kernel32 = kernel32
            cls._hid_dll = hid_dll
        except Exception:
            log.debug("Could not bind Windows HID output APIs", exc_info=True)

    @property
    def last_error(self) -> str:
        return self._last_error

    def open(self) -> bool:
        self.close()
        self._bind()
        if self._kernel32 is None or self._hid_dll is None:
            self._last_error = "Windows HID output APIs are unavailable."
            return False
        path = self.device.path.decode("utf-8", "ignore")
        handle = self._kernel32.CreateFileW(
            path,
            0x80000000 | 0x40000000,  # GENERIC_READ | GENERIC_WRITE
            1 | 2,                      # FILE_SHARE_READ | FILE_SHARE_WRITE
            None,
            3,                          # OPEN_EXISTING
            0,
            None,
        )
        invalid = ctypes.c_void_p(-1).value
        if not handle or handle == invalid:
            err = ctypes.get_last_error()
            self._last_error = f"Could not open {self.device.name}: {err}"
            return False
        self._handle = handle
        self._last_error = ""
        return True

    def write(self, report: bytes) -> bool:
        if self._handle is None and not self.open():
            return False
        assert self._hid_dll is not None
        buffer = (ctypes.c_ubyte * len(report))(*report)
        ok = self._hid_dll.HidD_SetOutputReport(
            self._handle, ctypes.cast(buffer, ctypes.c_void_p), len(report)
        )
        if not ok:
            err = ctypes.get_last_error()
            self._last_error = f"Could not write to {self.device.name}: {err}"
            self.close()
            return False
        return True

    def close(self) -> None:
        handle = self._handle
        self._handle = None
        if handle and self._kernel32 is not None:
            try:
                self._kernel32.CloseHandle(handle)
            except Exception:
                pass


def _average_zones(
    color: tuple[int, int, int], zones: list[tuple[int, int, int]] | None
) -> tuple[int, int, int]:
    if not zones:
        return color
    count = max(1, len(zones))
    return (
        sum(max(0, min(255, int(c[0]))) for c in zones) // count,
        sum(max(0, min(255, int(c[1]))) for c in zones) // count,
        sum(max(0, min(255, int(c[2]))) for c in zones) // count,
    )


def _scale_brightness(
    color: tuple[int, int, int], brightness: object = 100
) -> tuple[int, int, int]:
    """Apply a per-device brightness multiplier to one output colour."""
    try:
        factor = max(0, min(100, int(brightness))) / 100.0
    except (TypeError, ValueError):
        factor = 1.0
    return (
        max(0, min(255, round(int(color[0]) * factor))),
        max(0, min(255, round(int(color[1]) * factor))),
        max(0, min(255, round(int(color[2]) * factor))),
    )


class DirectRGBSync:
    """Background bridge that mirrors one colour to detected controller bars."""

    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._writers: dict[str, _HidOutput] = {}
        self._devices: list[DirectRGBDevice] = []
        self._pending: tuple[int, int, int] | None = None
        self._last_sent: tuple[int, int, int] | None = None
        self._last_write = 0.0
        self._test_color: tuple[int, int, int] | None = None
        self._test_until = 0.0
        self._rescan = True
        self._state = (
            "idle" if bool(getattr(settings, "direct_rgb_sync", True)) else "disabled"
        )
        self._detail = (
            "Looking for a compatible controller…"
            if self._state == "idle"
            else "Controller lightbar sync is off."
        )
        self._last_error = ""
        if _hid is None:
            self._state = "unavailable"
            self._detail = "Direct controller support is not included in this build."

    # ------------------------------------------------------------------
    def start(self) -> None:
        if _hid is None:
            self._set_state(
                "unavailable",
                "Direct controller support is not included in this build.",
            )
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="DirectRGBSync", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        with self._lock:
            writers = list(self._writers.values())
            self._writers.clear()
        for writer in writers:
            writer.close()

    def request_sync(
        self,
        color: tuple[int, int, int],
        zones: list[tuple[int, int, int]] | None = None,
    ) -> None:
        if not bool(getattr(self.settings, "direct_rgb_sync", True)):
            return
        rgb = _average_zones(color, zones)
        with self._lock:
            self._pending = rgb
        self._wake.set()

    def flash(self, color: tuple[int, int, int] = (255, 0, 0), seconds: float = 1.5) -> bool:
        """Send a temporary colour, then restore the current frame."""
        with self._lock:
            has_devices = bool(self._devices)
            self._test_color = color
            self._test_until = time.monotonic() + max(0.2, float(seconds))
            self._last_sent = None
        self._wake.set()
        return has_devices

    def clear_flash(self) -> None:
        with self._lock:
            self._test_color = None
            self._test_until = 0.0
            self._last_sent = None
        self._wake.set()

    def repaint(self) -> None:
        """Re-send the current frame without reopening the HID devices."""
        with self._lock:
            self._last_sent = None
        self._wake.set()

    def refresh(self) -> None:
        with self._lock:
            self._rescan = True
            # A brightness change should repaint even when the effect frame is
            # unchanged, so forget the last delivered colour.
            self._last_sent = None
        self._wake.set()

    def status(self) -> dict[str, Any]:
        with self._lock:
            enabled = bool(getattr(self.settings, "direct_rgb_sync", True))
            return {
                "enabled": enabled,
                "available": _hid is not None,
                "state": self._state,
                "detail": self._detail,
                "devices": (
                    [device.as_dict() for device in self._devices]
                    if enabled
                    else []
                ),
                "brightness": getattr(self.settings, "direct_rgb_brightness", 100),
                "last_error": self._last_error,
            }

    # ------------------------------------------------------------------
    def _set_state(self, state: str, detail: str, error: str = "") -> None:
        with self._lock:
            self._state = state
            self._detail = detail
            self._last_error = error

    def _scan(self) -> None:
        try:
            devices = enumerate_devices()
        except Exception as exc:
            log.debug("Direct RGB scan failed", exc_info=True)
            self._set_state("error", "Could not scan for controllers.", str(exc))
            return

        current = {device.key: device for device in devices}
        open_errors: list[str] = []
        with self._lock:
            old = self._writers
            new_writer = False
            for key in list(old):
                if key not in current:
                    old.pop(key).close()
            for key, device in current.items():
                if key not in old:
                    writer = _HidOutput(device)
                    if writer.open():
                        old[key] = writer
                        new_writer = True
                        log.info("Direct controller ready: %s", device.name)
                    else:
                        log.info("Controller connected but unavailable: %s", device.name)
                        open_errors.append(writer.last_error or device.name)
            if new_writer or set(old) != set(current):
                # A newly opened controller needs the current colour even if the
                # effect frame itself has not changed.
                self._last_sent = None
            self._devices = devices

        if not devices:
            self._set_state(
                "no_device",
                "No compatible Sony controller found. Connect a DualShock 4 by USB or Bluetooth.",
            )
            return
        names = ", ".join(device.name for device in devices[:2])
        if len(devices) > 2:
            names += f" +{len(devices) - 2} more"
        if open_errors:
            self._set_state(
                "error",
                f"Detected {names}, but Windows would not open its lightbar output.",
                open_errors[0],
            )
        else:
            self._set_state("ready", f"Detected {names}. Waiting for the next colour frame.")

    def _write(self, color: tuple[int, int, int]) -> None:
        with self._lock:
            writers = list(self._writers.values())
        if not writers:
            return
        brightness = getattr(self.settings, "direct_rgb_brightness", 100)
        success_names: list[str] = []
        errors: list[str] = []
        for writer in writers:
            calibrated = calibrate_for_device(
                color, self.settings, f"controller:{writer.device.key}"
            )
            scaled = _scale_brightness(calibrated, brightness)
            report = ds4_report(scaled, writer.device.transport)
            if writer.write(report):
                success_names.append(writer.device.name)
            elif writer.last_error:
                errors.append(writer.last_error)
                with self._lock:
                    self._writers.pop(writer.device.key, None)
        if success_names:
            self._last_sent = color
            names = ", ".join(success_names[:2])
            self._set_state(
                "syncing",
                f"Lightbar synced to {names}.",
                errors[0] if errors else "",
            )
        else:
            self._last_sent = None
            self._set_state(
                "error",
                "Controller detected, but the lightbar write failed.",
                errors[0] if errors else "Windows rejected the HID output report.",
            )
            self._rescan = True

    def _should_write(
        self,
        color: tuple[int, int, int] | None,
        last_sent: tuple[int, int, int] | None,
        now: float,
        last_write: float,
    ) -> bool:
        """Decide whether the current frame needs to be written now."""
        if color is None or now - last_write < _WRITE_INTERVAL:
            return False
        # A static colour still needs periodic re-assertion: DS4Windows and
        # games writing to its virtual pad regularly overwrite the lightbar,
        # while effects/OpenRGB only emit a frame when the colour changes.
        return color != last_sent or now - last_write >= _KEEPALIVE_INTERVAL

    def _run(self) -> None:
        next_scan = 0.0
        while not self._stop.is_set():
            if not bool(getattr(self.settings, "direct_rgb_sync", True)):
                with self._lock:
                    writers = list(self._writers.values())
                    self._writers.clear()
                for writer in writers:
                    writer.close()
                self._set_state("disabled", "Controller lightbar sync is off.")
                self._wake.wait(0.25)
                self._wake.clear()
                continue

            now = time.monotonic()
            with self._lock:
                need_scan = self._rescan or now >= next_scan or not self._writers
                if need_scan:
                    self._rescan = False
            if need_scan:
                self._scan()
                next_scan = now + _SCAN_INTERVAL

            now = time.monotonic()
            with self._lock:
                if self._test_color is not None and now < self._test_until:
                    color = self._test_color
                else:
                    if self._test_color is not None:
                        self._test_color = None
                        self._last_sent = None
                    color = self._pending
                last_sent = self._last_sent
                last_write = self._last_write
                has_writers = bool(self._writers)
            if color is not None and has_writers:
                if self._should_write(color, last_sent, now, last_write):
                    self._write(color)
                    self._last_write = now

            self._wake.wait(0.05)
            self._wake.clear()

        with self._lock:
            writers = list(self._writers.values())
            self._writers.clear()
        for writer in writers:
            writer.close()
