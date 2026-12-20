"""Background RGB device discovery for the Devices page.

Windows does not expose one universal RGB API.  This module therefore combines
the sources that are actually available to the app:

* Windows PnP / WMI: driver-present devices whose product name, manufacturer or
  hardware ID suggests lighting, a keyboard, a mouse or a game controller.
* HID LampArray: the standard Windows 11 lighting collection (usage page 0x59).
* The UI adds devices from the direct Sony, OpenRGB and Bluetooth bridges.

Devices that Windows reports but LapRGB has no direct protocol for are still
shown, with a clear note that OpenRGB or the vendor utility is needed to change
their lighting.  Discovery runs on a daemon thread and never blocks the
lighting engine.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from .log import get_logger

log = get_logger("devices")

try:  # Optional at import time so a stripped build still starts.
    import hid as _hid
except Exception:  # pragma: no cover - depends on the installed build
    _hid = None

_SCAN_INTERVAL = 20.0
_BACKGROUND_SCAN_INTERVAL = 180.0
_HID_LAMP_ARRAY_PAGE = 0x59

_RGB_PATTERN = re.compile(
    r"\b(rgb|argb|led|light|lightbar|light\s*bar|lighting|lamp|"
    r"lamp\s*array|aura|mystic|icue|chroma|glow|dynamic\s*lighting|"
    r"illuminat\w*)\b",
    re.IGNORECASE,
)
_CONTROLLER_HINTS = (
    "game controller",
    "gamepad",
    "game pad",
    "wireless controller",
    "dualshock",
    "dualsense",
    "joy-con",
    "switch pro controller",
    "xbox controller",
    "xbox wireless controller",
    "steam controller",
    "8bitdo",
)
_MOUSE_PAD_HINTS = (
    "mouse pad",
    "mousepad",
    "mouse mat",
    "desk mat",
    "deskmat",
    "firefly",
    "goliathus",
    "strider",
    "mp510",
)
_HEADSET_HINTS = (
    "headset",
    "headphone",
    "blackshark",
    "arctis",
    "virtuoso",
    "cloud alpha",
    "cloud flight",
    "g435",
    "g733",
    "void",
    "kraken",
)
_SPEAKER_HINTS = (
    "speaker",
    "soundbar",
    "sound bar",
    "g560",
    "pebble",
    "nommo",
    "leviathan",
)
_MICROPHONE_HINTS = (
    "microphone",
    "quadcast",
    "seiren",
    "yeti",
    "snowball",
    "wave:3",
    "wave 3",
    "re20",
    "nt-usb",
)
_COOLER_HINTS = (
    "aio",
    "liquid cooler",
    "water cooler",
    "cpu cooler",
    "cpu fan",
    "cooler",
    "radiator",
    "pump",
    "galahad",
    "ryujin",
    "hydro",
    "captain",
)
_FAN_HINTS = ("case fan", "rgb fan", "fan controller", "fan hub", "ll120", "ql120", "ml120", "uni fan")
_MOTHERBOARD_HINTS = ("motherboard", "mainboard", "system board", "chipset")
_MEMORY_HINTS = (
    "memory",
    "dimm",
    "ram ",
    "trident",
    "vengeance",
    "dominator",
    "fury",
    "ripjaws",
    "t-force",
    "delta rgb",
)
_GPU_HINTS = (
    "graphics card",
    "geforce",
    "radeon",
    "gpu",
    "suprim",
)
_STRIP_HINTS = (
    "light strip",
    "lighting strip",
    "led strip",
    "rgb strip",
    "neon strip",
    "addressable strip",
    "ls100",
)
_BRAND_HINTS = (
    "acer",
    "alienware",
    "adata",
    "aorus",
    "arctic",
    "asus",
    "astro",
    "audio-technica",
    "be quiet",
    "beyerdynamic",
    "bitspower",
    "blue microphones",
    "bykski",
    "cooler master",
    "corsair",
    "cougar",
    "creative",
    "crucial",
    "deepcool",
    "dell",
    "ducky",
    "edifier",
    "ekwb",
    "elgato",
    "evga",
    "fractal",
    "g.skill",
    "gamdias",
    "gigabyte",
    "glorious",
    "harman",
    "hyperx",
    "id-cooling",
    "jabra",
    "jbl",
    "kingston",
    "lian li",
    "logitech",
    "maxsun",
    "montech",
    "msi",
    "nzxt",
    "omen",
    "patriot",
    "phanteks",
    "pny",
    "powercolor",
    "predator",
    "razer",
    "redragon",
    "rode",
    "sapphire",
    "sennheiser",
    "sharkoon",
    "shure",
    "sonos",
    "steelseries",
    "system76",
    "thermalright",
    "thermaltake",
    "trust",
    "tuf",
    "turtle beach",
    "wooting",
    "xfx",
    "zotac",
)
_IGNORE_HINTS = (
    "root hub",
    "generic usb hub",
    "host controller",
    "synthetic gamepad",
    "virtual gamepad",
    "remote desktop",
    "bluetooth enumerator",
    "usb xhci",
)
_RELEVANT_CLASSES = {
    "hidclass",
    "usb",
    "usbdevice",
    "keyboard",
    "mouse",
    "bluetooth",
    "media",
    "audioendpoint",
    "sound",
    "system",
    "display",
}
_GENERIC_NAMES = {
    "usb composite device",
    "usb input device",
    "hid-compliant mouse",
    "hid-compliant keyboard",
    "hid keyboard device",
    "hid-compliant consumer control device",
    "hid-compliant system controller",
    "hid-compliant vendor-defined device",
}
_AUDIO_CLASSES = {"media", "audioendpoint", "sound"}


KIND_LABELS: dict[str, str] = {
    "keyboard": "Keyboard",
    "mouse": "Mouse",
    "mousepad": "Mouse pad",
    "headset": "Headset / headphones",
    "speaker": "Speaker",
    "microphone": "Microphone",
    "strip": "RGB strip / light",
    "cooler": "CPU cooler / AIO",
    "fan": "Case fan / fan hub",
    "motherboard": "Motherboard",
    "memory": "Memory / RAM",
    "gpu": "Graphics card",
    "controller": "Controller",
    "lighting": "Lighting device",
    "usb": "USB device",
}

KIND_PRIORITY: dict[str, int] = {
    "controller": 0,
    "keyboard": 1,
    "mouse": 2,
    "mousepad": 3,
    "headset": 4,
    "speaker": 5,
    "microphone": 6,
    "strip": 7,
    "cooler": 8,
    "fan": 9,
    "motherboard": 10,
    "memory": 11,
    "gpu": 12,
    "lighting": 13,
    "usb": 14,
}


@dataclass(frozen=True)
class DiscoveredDevice:
    """One device surfaced by Windows or HID LampArray discovery."""

    key: str
    name: str
    kind: str
    source: str
    status: str
    manufacturer: str = ""
    device_id: str = ""
    detail: str = ""
    control: str = "OpenRGB or vendor app"
    pnp_class: str = ""
    service: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "key": self.key,
            "name": self.name,
            "kind": self.kind,
            "source": self.source,
            "status": self.status,
            "manufacturer": self.manufacturer,
            "device_id": self.device_id,
            "detail": self.detail,
            "control": self.control,
            "pnp_class": self.pnp_class,
            "service": self.service,
        }


def _text(raw: dict[str, Any], *names: str) -> str:
    for name in names:
        if name in raw and raw[name] is not None:
            return str(raw[name]).strip()
    lowered = {str(key).lower(): value for key, value in raw.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value is not None:
            return str(value).strip()
    return ""


def _normalise(value: str) -> str:
    return " ".join(value.lower().split())


def _key(prefix: str, *parts: str) -> str:
    digest = hashlib.sha1(
        "\x1f".join(str(part) for part in parts).encode("utf-8", "ignore")
    ).hexdigest()[:16]
    return f"{prefix}:{digest}"


def _looks_like_sony_ds4(text: str) -> bool:
    low = text.lower()
    return (
        ("054c" in low or "vid&0002054c" in low)
        and ("05c4" in low or "09cc" in low)
    )


def classify_pnp_device(raw: dict[str, Any]) -> DiscoveredDevice | None:
    """Return a displayable device for one ``Win32_PnPEntity`` row.

    The filter is deliberately conservative.  It includes game controllers,
    devices whose names advertise lighting, and named products from known RGB
    brands.  Generic Windows HID collections are not turned into device cards.
    """
    name = _text(raw, "Name", "FriendlyName")
    if not name:
        return None
    device_id = _text(raw, "DeviceID", "InstanceId", "PNPDeviceID")
    manufacturer = _text(raw, "Manufacturer")
    status = _text(raw, "Status") or "OK"
    pnp_class = _text(raw, "PNPClass", "Class")
    service = _text(raw, "Service")
    if status.upper() != "OK":
        return None

    haystack = _normalise(" ".join((name, manufacturer, device_id, pnp_class)))
    if any(hint in haystack for hint in _IGNORE_HINTS):
        return None
    if _looks_like_sony_ds4(device_id) or _looks_like_sony_ds4(name):
        # The direct controller bridge already owns supported DualShock 4s.
        return None

    class_key = pnp_class.lower()
    norm_name = _normalise(name)
    is_controller = any(hint in haystack for hint in _CONTROLLER_HINTS)
    is_rgb = bool(_RGB_PATTERN.search(haystack))
    is_keyboard = class_key == "keyboard" or "keyboard" in norm_name
    is_mouse = class_key == "mouse" or "mouse" in norm_name
    is_audio = class_key in _AUDIO_CLASSES
    is_gpu = any(hint in haystack for hint in _GPU_HINTS)
    brand_match = any(brand in haystack for brand in _BRAND_HINTS)
    generic_name = norm_name in _GENERIC_NAMES
    relevant_class = class_key in _RELEVANT_CLASSES

    include = False
    if is_controller and relevant_class:
        include = True
    elif is_rgb and relevant_class:
        include = True
    elif is_gpu and relevant_class and not generic_name:
        # Discrete GPUs are requested as their own device type.  OpenRGB (or
        # the vendor app) decides whether this particular card exposes RGB.
        include = True
    elif brand_match and relevant_class and not generic_name:
        include = True
    if not include:
        return None

    def has_any(*hints: str) -> bool:
        return any(hint in haystack for hint in hints)

    if is_controller:
        kind = "controller"
    elif has_any(*_MOUSE_PAD_HINTS):
        kind = "mousepad"
    elif "kraken" in haystack and not is_audio:
        kind = "cooler"
    elif has_any(*_HEADSET_HINTS):
        kind = "headset"
    elif has_any(*_SPEAKER_HINTS):
        kind = "speaker"
    elif has_any(*_MICROPHONE_HINTS):
        kind = "microphone"
    elif is_keyboard:
        kind = "keyboard"
    elif is_mouse:
        kind = "mouse"
    elif has_any(*_STRIP_HINTS):
        kind = "strip"
    elif has_any(*_MOTHERBOARD_HINTS):
        kind = "motherboard"
    elif has_any(*_MEMORY_HINTS):
        kind = "memory"
    elif has_any(*_GPU_HINTS):
        kind = "gpu"
    elif has_any(*_COOLER_HINTS):
        kind = "cooler"
    elif has_any(*_FAN_HINTS):
        kind = "fan"
    elif is_rgb:
        kind = "lighting"
    else:
        kind = "usb"
    control = "OpenRGB or vendor app"

    detail_bits: list[str] = []
    if manufacturer and "standard" not in manufacturer.lower():
        detail_bits.append(manufacturer)
    if service:
        detail_bits.append(f"driver: {service}")
    if pnp_class:
        detail_bits.append(pnp_class)
    if not detail_bits:
        detail_bits.append("Detected by Windows")

    return DiscoveredDevice(
        key=_key("pnp", device_id or name),
        name=name,
        kind=kind,
        source="Windows PnP",
        status="Driver present",
        manufacturer=manufacturer,
        device_id=device_id,
        detail="  |  ".join(detail_bits),
        control=control,
        pnp_class=pnp_class,
        service=service,
    )


def _query_pnp() -> list[dict[str, Any]]:
    """Read driver-present PnP devices from WMI.

    The COM objects are created and released inside the discovery thread.  A
    failed WMI query is not fatal: HID LampArray detection still runs.
    """
    try:
        import pythoncom
        import win32com.client
    except Exception as exc:  # pragma: no cover - depends on the installed build
        log.debug("pywin32 is unavailable: %s", exc)
        return []

    initialized = False
    locator = None
    service = None
    rows = None
    item = None
    try:
        pythoncom.CoInitialize()
        initialized = True
        locator = win32com.client.Dispatch("WbemScripting.SWbemLocator")
        service = locator.ConnectServer(".", "root\\cimv2")
        rows = service.ExecQuery(
            "SELECT Name, DeviceID, Manufacturer, Status, PNPClass, Service "
            "FROM Win32_PnPEntity"
        )
        result: list[dict[str, Any]] = []
        for item in rows:
            try:
                status = str(getattr(item, "Status", "") or "")
                if status and status.upper() != "OK":
                    continue
                result.append(
                    {
                        "Name": str(getattr(item, "Name", "") or ""),
                        "DeviceID": str(getattr(item, "DeviceID", "") or ""),
                        "Manufacturer": str(getattr(item, "Manufacturer", "") or ""),
                        "Status": status or "OK",
                        "PNPClass": str(getattr(item, "PNPClass", "") or ""),
                        "Service": str(getattr(item, "Service", "") or ""),
                    }
                )
            except Exception:
                log.debug("Ignoring malformed PnP entity", exc_info=True)
        return result
    except Exception as exc:
        log.debug("WMI PnP discovery failed: %s", exc, exc_info=True)
        return []
    finally:
        item = None
        rows = None
        service = None
        locator = None
        if initialized:
            pythoncom.CoUninitialize()


def _query_lamp_array() -> list[DiscoveredDevice]:
    """Return HID collections that use the standard LampArray usage page."""
    if _hid is None:
        return []
    try:
        rows = _hid.enumerate()
    except Exception as exc:
        log.debug("HID LampArray enumeration failed: %s", exc)
        return []
    found: list[DiscoveredDevice] = []
    seen: set[str] = set()
    for info in rows:
        try:
            usage_page = int(info.get("usage_page", 0) or 0)
            if usage_page != _HID_LAMP_ARRAY_PAGE:
                continue
            path = info.get("path") or b""
            if isinstance(path, str):
                path = path.encode("utf-8", "ignore")
            if not isinstance(path, (bytes, bytearray)) or not path:
                path = repr(info).encode("utf-8", "ignore")
            path_key = hashlib.sha1(bytes(path)).hexdigest()
            if path_key in seen:
                continue
            seen.add(path_key)
            product = str(info.get("product_string") or "").strip()
            manufacturer = str(info.get("manufacturer_string") or "").strip()
            name = product or manufacturer or "HID LampArray device"
            detail = "Standard Windows lighting interface"
            if manufacturer and manufacturer.lower() not in name.lower():
                detail = f"{manufacturer}  |  {detail}"
            found.append(
                DiscoveredDevice(
                    key=f"lamp:{path_key[:16]}",
                    name=name,
                    kind="lighting",
                    source="HID LampArray",
                    status="Standard lighting interface",
                    manufacturer=manufacturer,
                    device_id=bytes(path).decode("utf-8", "ignore"),
                    detail=detail,
                    control="Windows HID LampArray / OpenRGB",
                    pnp_class="HIDClass",
                )
            )
        except Exception:
            log.debug("Ignoring malformed HID LampArray device: %r", info, exc_info=True)
    return found


def discover_devices() -> list[DiscoveredDevice]:
    """Merge PnP and HID LampArray results into a stable device list."""
    devices: list[DiscoveredDevice] = []
    seen_keys: set[str] = set()
    pnp_names: set[str] = set()

    for raw in _query_pnp():
        device = classify_pnp_device(raw)
        if device is None or device.key in seen_keys:
            continue
        seen_keys.add(device.key)
        pnp_names.add(_normalise(device.name))
        devices.append(device)

    for device in _query_lamp_array():
        if device.key in seen_keys or _normalise(device.name) in pnp_names:
            continue
        seen_keys.add(device.key)
        devices.append(device)

    devices.sort(
        key=lambda item: (KIND_PRIORITY.get(item.kind, 99), item.name.lower())
    )
    return devices


class DeviceDiscovery:
    """Threaded, cached Windows device discovery used by the Devices page."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._devices: list[DiscoveredDevice] = []
        self._state = "idle"
        self._detail = "Windows device detection is starting."
        self._last_error = ""
        self._scan_requested = True
        self._last_scan = 0.0
        self._background = False

    def set_background_mode(self, background: bool) -> None:
        """Throttle periodic PnP/HID polling while hidden in the tray."""
        bg = bool(background)
        with self._lock:
            changed = self._background != bg
            self._background = bg
        if changed and not bg:
            self._wake.set()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="DeviceDiscovery", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

    def refresh(self) -> None:
        with self._lock:
            self._scan_requested = True
        self._wake.set()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "detail": self._detail,
                "last_error": self._last_error,
                "devices": [device.as_dict() for device in self._devices],
                "scanning": bool(self._scan_requested),
            }

    def _scan(self) -> None:
        with self._lock:
            self._scan_requested = False
            self._state = "scanning"
            self._detail = "Scanning Windows PnP and HID lighting devices..."
        try:
            devices = discover_devices()
        except Exception as exc:
            with self._lock:
                self._state = "error"
                self._detail = "Windows device detection failed."
                self._last_error = str(exc)
            log.warning("Device discovery failed: %s", exc)
            return
        with self._lock:
            self._devices = devices
            self._state = "ready"
            self._last_error = ""
            self._last_scan = time.monotonic()
            if devices:
                self._detail = (
                    f"Windows reports {len(devices)} lighting-capable "
                    f"device{'s' if len(devices) != 1 else ''}."
                )
            else:
                self._detail = (
                    "No extra lighting devices found. OpenRGB remains the "
                    "broadest path for third-party RGB hardware."
                )
        log.info("Windows device discovery found %s devices", len(devices))

    def _run(self) -> None:
        log.info("Device discovery thread started (id=%s)", threading.get_ident())
        while not self._stop.is_set():
            now = time.monotonic()
            with self._lock:
                interval = (
                    _BACKGROUND_SCAN_INTERVAL if self._background else _SCAN_INTERVAL
                )
                should_scan = self._scan_requested or now - self._last_scan >= interval
            if should_scan:
                self._scan()
                with self._lock:
                    interval = (
                        _BACKGROUND_SCAN_INTERVAL
                        if self._background
                        else _SCAN_INTERVAL
                    )
                wait = interval
            else:
                wait = max(1.0, interval - (now - self._last_scan))
            self._wake.wait(wait)
            self._wake.clear()
        log.info("Device discovery thread stopped")
