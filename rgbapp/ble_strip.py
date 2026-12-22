"""Bluetooth LED-strip protocol helpers and diagnostics.

This module is deliberately independent of the main UI.  It gives LapRGB a
small, testable layer for the two common cheap-Bluetooth-strip protocols that
fit the current product listing:

* Triones / Happy Lighting (service ``FFD5``, write ``FFD9``)
* ELK-BLEDOM / ELK-BLEDOB / Lotus Lantern (service ``FFF0``, write ``FFF3``)

The listing for the Gesto strip is inconsistent: the title says Bluetooth,
while some marketing images mention Wi-Fi / Smart Life.  The module therefore
also provides BLE scan and GATT inspection helpers so the actual controller can
be identified before any command is written.  It never changes the strip during
a scan.

Protocol references:
* https://github.com/madhead/saberlight (Triones notes)
* https://github.com/user154lt/ELK-BLEDOM-Command-Util (ELK/Lotus frames)
* https://github.com/bejiihiu/lotus-lantern/blob/main/docs/PROTOCOL.md

No third-party code is copied here; only the publicly documented wire format
is implemented.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Sequence

from .device_calibration import calibrate_for_device
from .log import get_logger

log = get_logger("ble_strip")

Color = tuple[int, int, int]

BLUETOOTH_BASE_SUFFIX = "-0000-1000-8000-00805f9b34fb"
TRIONES = "triones"
ELK = "elk"
UNKNOWN = "unknown"

_TRIONES_NAME_HINTS = (
    "triones",
    "happy",
    "happylighting",
    "happy lighting",
    "ledble",
    "led ble",
    "cozylady",
    "cozyled",
    "qhm",
    "zengge",
)
_ELK_NAME_HINTS = (
    "elk-bledom",
    "elk-bledob",
    "elk-bleddm",
    "elk~",
    "elk-",
    "lotus",
    "led light strip",
    "xsl-",
)


@dataclass(frozen=True)
class ProtocolInfo:
    key: str
    label: str
    service_short: str
    write_short: str
    notify_short: str

    @property
    def service_uuid(self) -> str:
        return full_uuid(self.service_short)

    @property
    def write_uuid(self) -> str:
        return full_uuid(self.write_short)

    @property
    def notify_uuid(self) -> str:
        return full_uuid(self.notify_short)


PROTOCOLS: dict[str, ProtocolInfo] = {
    TRIONES: ProtocolInfo(
        key=TRIONES,
        label="Triones / Happy Lighting",
        service_short="ffd5",
        write_short="ffd9",
        notify_short="ffd4",
    ),
    ELK: ProtocolInfo(
        key=ELK,
        label="ELK-BLEDOM / Lotus Lantern",
        service_short="fff0",
        write_short="fff3",
        notify_short="fff4",
    ),
}


@dataclass
class BleDeviceInfo:
    address: str
    name: str
    rssi: int
    service_uuids: list[str]
    manufacturer_ids: list[int]
    protocol: str
    protocol_label: str
    likely_led: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def clamp_channel(value: object) -> int:
    try:
        return max(0, min(255, int(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def clamp_color(rgb: Sequence[object]) -> Color:
    try:
        return (
            clamp_channel(rgb[0]),
            clamp_channel(rgb[1]),
            clamp_channel(rgb[2]),
        )
    except (IndexError, TypeError):
        return (0, 0, 0)


def average_colour(color: Color, zones: list[Color] | None = None) -> Color:
    """Return one colour for a strip that is not individually addressable."""
    if not zones:
        return clamp_color(color)
    count = max(1, len(zones))
    return (
        sum(clamp_channel(zone[0]) for zone in zones) // count,
        sum(clamp_channel(zone[1]) for zone in zones) // count,
        sum(clamp_channel(zone[2]) for zone in zones) // count,
    )


def short_uuid(value: object) -> str:
    """Return the 16-bit form of a standard Bluetooth UUID when possible."""
    text = str(value or "").strip().lower()
    if text.endswith(BLUETOOTH_BASE_SUFFIX):
        head = text[: -len(BLUETOOTH_BASE_SUFFIX)]
        if len(head) == 8 and head.startswith("0000"):
            return head[4:8]
        if len(head) == 4:
            return head
    if len(text) == 4:
        return text
    return text


def full_uuid(short: str) -> str:
    text = short_uuid(short)
    if len(text) == 4:
        return f"0000{text}{BLUETOOTH_BASE_SUFFIX}"
    return text


def _normalise_services(values: Iterable[object] | None) -> set[str]:
    return {short_uuid(value) for value in (values or ())}


def detect_protocol(
    name: str | None = None,
    service_uuids: Iterable[object] | None = None,
    characteristic_uuids: Iterable[object] | None = None,
) -> str:
    """Guess a supported protocol from advertisements or a GATT dump.

    Service/characteristic UUIDs are stronger evidence than the advertised
    name.  If the evidence is ambiguous or absent, ``UNKNOWN`` is returned so
    the caller can inspect the device instead of writing a guessed packet.
    """
    services = _normalise_services(service_uuids)
    characteristics = _normalise_services(characteristic_uuids)
    scores = {TRIONES: 0, ELK: 0}

    if "ffd5" in services:
        scores[TRIONES] += 8
    if "ffd9" in characteristics:
        scores[TRIONES] += 8
    if "fff0" in services:
        scores[ELK] += 8
    if "fff3" in characteristics:
        scores[ELK] += 8

    lowered = (name or "").strip().lower()
    if any(hint in lowered for hint in _TRIONES_NAME_HINTS):
        scores[TRIONES] += 3
    if any(hint in lowered for hint in _ELK_NAME_HINTS):
        scores[ELK] += 3

    if scores[TRIONES] == scores[ELK]:
        return UNKNOWN
    return TRIONES if scores[TRIONES] > scores[ELK] else ELK


def protocol_info(key: str) -> ProtocolInfo:
    return PROTOCOLS.get(key, PROTOCOLS[TRIONES])


def protocol_label(key: str) -> str:
    if key in PROTOCOLS:
        return PROTOCOLS[key].label
    return "Unknown protocol"


# ---------------------------------------------------------------------------
# Frame builders.  All builders accept ordinary 0..255 RGB values and return
# bytes, which makes them easy to verify offline before touching hardware.
# ---------------------------------------------------------------------------


def triones_color_frame(rgb: Sequence[object]) -> bytes:
    """Static-colour frame for Triones / Happy Lighting controllers."""
    r, g, b = clamp_color(rgb)
    return bytes((0x56, r, g, b, 0x00, 0xF0, 0xAA))


def triones_power_frame(on: bool) -> bytes:
    return bytes((0xCC, 0x23 if on else 0x24, 0x33))


def triones_mode_frame(mode: int, speed: int = 0x80) -> bytes:
    """Select a built-in mode; kept for future effect mirroring."""
    return bytes((0xBB, max(0, min(255, int(mode))), max(0, min(255, int(speed))), 0x44))


def elk_color_frame(rgb: Sequence[object]) -> bytes:
    """Static-colour frame for ELK-BLEDOM / Lotus Lantern controllers."""
    r, g, b = clamp_color(rgb)
    return bytes((0x7E, 0x07, 0x05, 0x03, r, g, b, 0x10, 0xEF))


def elk_power_frame(on: bool) -> bytes:
    flag = 0x01 if on else 0x00
    return bytes((0x7E, 0x04, 0x04, flag, 0x00, flag, 0xFF, 0x00, 0xEF))


def elk_brightness_frame(percent: int) -> bytes:
    value = max(0, min(100, int(percent)))
    return bytes((0x7E, 0x04, 0x01, value, 0xFF, 0xFF, 0xFF, 0x00, 0xEF))


def color_frame(protocol: str, rgb: Sequence[object]) -> bytes:
    if protocol == ELK:
        return elk_color_frame(rgb)
    if protocol == TRIONES:
        return triones_color_frame(rgb)
    raise ValueError(f"Unknown LED-strip protocol: {protocol!r}")


def power_frame(protocol: str, on: bool) -> bytes:
    if protocol == ELK:
        return elk_power_frame(on)
    if protocol == TRIONES:
        return triones_power_frame(on)
    raise ValueError(f"Unknown LED-strip protocol: {protocol!r}")


def frames_for_color(protocol: str, rgb: Sequence[object]) -> list[bytes]:
    """Power-on followed by a colour, in the order both known apps use."""
    return [power_frame(protocol, True), color_frame(protocol, rgb)]


def frame_hex(frames: Iterable[bytes]) -> list[str]:
    return [frame.hex(" ").upper() for frame in frames]


# ---------------------------------------------------------------------------
# Optional BLE runtime.  bleak is imported lazily so the main app can still be
# imported in a build/environment where the optional dependency is absent.
# ---------------------------------------------------------------------------


def bleak_available() -> bool:
    try:
        return importlib.util.find_spec("bleak") is not None
    except Exception:
        return False


def _require_bleak() -> None:
    if not bleak_available():
        raise RuntimeError(
            "bleak is not installed. Install it with "
            "`python -m pip install -r requirements.txt`."
        )


async def scan_ble(timeout: float = 6.0) -> list[BleDeviceInfo]:
    """Scan for nearby BLE devices and mark likely LED controllers."""
    _require_bleak()
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=max(1.0, float(timeout)), return_adv=True)
    devices: list[BleDeviceInfo] = []
    for address, pair in found.items():
        device, advertisement = pair
        name = (
            getattr(advertisement, "local_name", None)
            or getattr(device, "name", None)
            or ""
        ).strip()
        service_uuids = [str(value) for value in (advertisement.service_uuids or [])]
        manufacturer_ids = sorted(
            int(key) for key in (advertisement.manufacturer_data or {}).keys()
        )
        protocol = detect_protocol(name, service_uuids)
        likely_led = protocol != UNKNOWN or any(
            hint in name.lower() for hint in (*_TRIONES_NAME_HINTS, *_ELK_NAME_HINTS)
        )
        devices.append(
            BleDeviceInfo(
                address=address,
                name=name,
                rssi=int(advertisement.rssi or -999),
                service_uuids=service_uuids,
                manufacturer_ids=manufacturer_ids,
                protocol=protocol,
                protocol_label=protocol_label(protocol),
                likely_led=likely_led,
            )
        )
    devices.sort(
        key=lambda item: (
            not item.likely_led,
            not bool(item.name),
            -item.rssi,
            item.address,
        )
    )
    return devices


def _iter_gatt(client) -> list[dict[str, Any]]:
    services: list[dict[str, Any]] = []
    for service in client.services:
        characteristics: list[dict[str, Any]] = []
        for characteristic in service.characteristics:
            characteristics.append(
                {
                    "uuid": str(characteristic.uuid),
                    "short_uuid": short_uuid(characteristic.uuid),
                    "properties": list(characteristic.properties),
                    "handle": int(getattr(characteristic, "handle", 0) or 0),
                }
            )
        services.append(
            {
                "uuid": str(service.uuid),
                "short_uuid": short_uuid(service.uuid),
                "characteristics": characteristics,
            }
        )
    return services


def _write_characteristic(
    services: list[dict[str, Any]], protocol: str
) -> str | None:
    """Find the expected writable characteristic, then a safe fallback."""
    wanted = protocol_info(protocol).write_short if protocol in PROTOCOLS else ""
    expected_service = (
        protocol_info(protocol).service_short if protocol in PROTOCOLS else ""
    )
    for service in services:
        for characteristic in service["characteristics"]:
            properties = characteristic["properties"]
            if characteristic["short_uuid"] == wanted and (
                "write" in properties or "write-without-response" in properties
            ):
                return characteristic["uuid"]
    # Some clones expose the write characteristic without a service UUID in
    # the advertisement.  Only fall back within the expected service.
    for service in services:
        if service["short_uuid"] != expected_service:
            continue
        for characteristic in service["characteristics"]:
            properties = characteristic["properties"]
            if "write" in properties or "write-without-response" in properties:
                return characteristic["uuid"]
    return None


async def inspect_ble(address: str) -> dict[str, Any]:
    """Connect and return a read-only GATT dump plus a protocol guess."""
    _require_bleak()
    from bleak import BleakClient

    client = BleakClient(address, timeout=15.0)
    try:
        await client.connect()
        services = _iter_gatt(client)
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass

    service_uuids = [service["uuid"] for service in services]
    characteristic_uuids = [
        characteristic["uuid"]
        for service in services
        for characteristic in service["characteristics"]
    ]
    protocol = detect_protocol("", service_uuids, characteristic_uuids)
    write_uuid = _write_characteristic(services, protocol) if protocol in PROTOCOLS else None
    return {
        "address": address,
        "protocol": protocol,
        "protocol_label": protocol_label(protocol),
        "write_uuid": write_uuid,
        "services": services,
    }


def _find_write_uuid(services: list[dict[str, Any]], protocol: str) -> str:
    write_uuid = _write_characteristic(services, protocol)
    if not write_uuid:
        expected = protocol_info(protocol).write_uuid
        raise RuntimeError(
            f"{protocol_label(protocol)} was detected, but its write characteristic "
            f"({expected}) was not found. Run inspect and send the output for review."
        )
    return write_uuid


async def _write(client, uuid: str, data: bytes) -> None:
    """Write without response, falling back to an acknowledged write."""
    try:
        await client.write_gatt_char(uuid, data, response=False)
    except Exception:
        await client.write_gatt_char(uuid, data, response=True)


async def send_test_color(
    address: str,
    protocol: str = "auto",
    color: Color = (255, 0, 0),
    *,
    cycle: bool = False,
) -> dict[str, Any]:
    """Connect, identify the controller and send a short colour test.

    This is intentionally an explicit operation.  A scan never writes to a
    device.  Callers must opt in to this function (the CLI requires ``--yes``).
    """
    _require_bleak()
    from bleak import BleakClient

    if protocol not in {TRIONES, ELK, "auto"}:
        raise ValueError(f"Unknown protocol: {protocol!r}")

    client = BleakClient(address, timeout=15.0)
    sent: list[str] = []
    try:
        await client.connect()
        services = _iter_gatt(client)
        characteristic_uuids = [
            characteristic["uuid"]
            for service in services
            for characteristic in service["characteristics"]
        ]
        service_uuids = [service["uuid"] for service in services]
        resolved = protocol
        if resolved == "auto":
            resolved = detect_protocol("", service_uuids, characteristic_uuids)
        if resolved not in PROTOCOLS:
            raise RuntimeError(
                "This device does not match the Triones/FFD5 or ELK/FFF0 "
                "profiles. Nothing was written. Run inspect and save the GATT dump."
            )
        write_uuid = _find_write_uuid(services, resolved)

        await _write(client, write_uuid, power_frame(resolved, True))
        sent.append(f"power-on: {power_frame(resolved, True).hex(' ').upper()}")
        await asyncio.sleep(0.12)

        colors: list[Color] = [clamp_color(color)]
        if cycle:
            colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), clamp_color(color)]
        for index, rgb in enumerate(colors):
            frame = color_frame(resolved, rgb)
            await _write(client, write_uuid, frame)
            sent.append(f"colour {rgb}: {frame.hex(' ').upper()}")
            if index < len(colors) - 1:
                await asyncio.sleep(0.45)
        return {
            "ok": True,
            "address": address,
            "protocol": resolved,
            "protocol_label": protocol_label(resolved),
            "write_uuid": write_uuid,
            "sent": sent,
        }
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


def parse_color(value: str) -> Color:
    """Parse ``RRGGBB`` or ``R,G,B`` for the command-line probe."""
    text = (value or "").strip().lstrip("#")
    if "," in text:
        parts = [part.strip() for part in text.split(",")]
        if len(parts) != 3:
            raise ValueError("Use RRGGBB or R,G,B")
        return clamp_color(tuple(int(part) for part in parts))
    if len(text) != 6:
        raise ValueError("Use six hex digits, for example FF0000")
    return (
        int(text[0:2], 16),
        int(text[2:4], 16),
        int(text[4:6], 16),
    )


def visible_wifi_hint() -> list[str]:
    """Return likely pairing SSIDs from the Windows Wi-Fi scan, if available."""
    try:
        result = subprocess.run(
            ["netsh", "wlan", "show", "networks", "mode=bssid"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        if result.returncode != 0:
            return []
        text = result.stdout or ""
    except Exception:
        return []
    hints = ("smartlife", "tuya", "cozy", "gesto", "led", "happy", "lotus", "rgb")
    names: list[str] = []
    for line in text.splitlines():
        if "SSID" not in line.upper() or ":" not in line:
            continue
        candidate = line.split(":", 1)[1].strip()
        if not candidate:
            continue
        if any(hint in candidate.lower() for hint in hints):
            if candidate not in names:
                names.append(candidate)
    return names


def report_json(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


class BleStripSync:
    """Mirror LapRGB's current colour to one BLE strip on a worker thread.

    The strip is whole-strip RGB, so three-zone frames are averaged first.
    The worker keeps only the newest colour, reconnects after a failure, and
    never blocks the keyboard lighting loop.
    """

    FRAME_INTERVAL = 1.0 / 18.0
    RETRY_DELAY = 5.0
    UNSUPPORTED_RETRY = 30.0

    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._pending: Color | None = None
        self._last_sent: Color | None = None
        self._test_color: Color | None = None
        self._test_until = 0.0
        self._thread: threading.Thread | None = None
        self._client = None
        self._write_uuid: str | None = None
        self._protocol = UNKNOWN
        self._state = "disabled"
        self._detail = "Bluetooth LED strip sync is off."
        self._last_error = ""
        self._force_reconnect = False
        self._unsupported = False

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.settings, "ble_strip_sync", False))

    @property
    def address(self) -> str:
        return str(getattr(self.settings, "ble_strip_address", "") or "").strip()

    @property
    def protocol_preference(self) -> str:
        value = str(
            getattr(self.settings, "ble_strip_protocol", "auto") or "auto"
        ).strip().lower()
        return value if value in {TRIONES, ELK} else "auto"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if not bleak_available():
            self._set_status(
                "unavailable",
                "Bluetooth support is not included in this build (bleak missing).",
            )
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._worker, name="BleStripSync", daemon=True
        )
        self._thread.start()
        log.info("Bluetooth strip worker started")

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3.0)
        self._thread = None
        log.info("Bluetooth strip worker stopped")

    def reconnect(self) -> None:
        self._unsupported = False
        self._force_reconnect = True

    def _calibrate_output(self, rgb: Color) -> Color:
        address = self.address.lower()
        if address:
            return calibrate_for_device(rgb, self.settings, f"bluetooth:{address}")
        return clamp_color(rgb)

    def flash(self, color: Color = (255, 0, 0), seconds: float = 3.0) -> None:
        """Temporarily show ``color`` on the strip alone for calibration testing."""
        calibrated = self._calibrate_output(clamp_color(color))
        with self._lock:
            self._test_color = calibrated
            self._test_until = time.monotonic() + max(0.2, float(seconds))
            self._last_sent = None

    def clear_flash(self) -> None:
        with self._lock:
            self._test_color = None
            self._test_until = 0.0
            self._last_sent = None

    def request_sync(self, color: Color, zones: list[Color] | None = None) -> None:
        if not self.enabled or not self.address:
            return
        rgb = self._calibrate_output(average_colour(color, zones))
        with self._lock:
            if rgb == self._pending:
                return
            self._pending = rgb

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "available": bleak_available(),
                "state": self._state,
                "detail": self._detail,
                "address": self.address,
                "name": str(getattr(self.settings, "ble_strip_name", "") or ""),
                "protocol": self._protocol,
                "protocol_label": protocol_label(self._protocol),
                "last_error": self._last_error,
            }

    def _set_status(self, state: str, detail: str) -> None:
        with self._lock:
            self._state = state
            self._detail = detail

    async def _disconnect(self) -> None:
        client = self._client
        self._client = None
        self._write_uuid = None
        self._last_sent = None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _connect(self) -> bool:
        if not bleak_available():
            self._set_status(
                "unavailable",
                "Bluetooth support is not included in this build (bleak missing).",
            )
            return False
        address = self.address
        if not address:
            self._set_status(
                "needs_device", "Choose a Bluetooth LED strip in Settings."
            )
            return False
        from bleak import BleakClient

        client = BleakClient(address, timeout=12.0)
        try:
            self._set_status("connecting", f"Connecting to {address}…")
            await client.connect()
            services = _iter_gatt(client)
            service_uuids = [service["uuid"] for service in services]
            characteristic_uuids = [
                characteristic["uuid"]
                for service in services
                for characteristic in service["characteristics"]
            ]
            preference = self.protocol_preference
            resolved = (
                preference
                if preference in PROTOCOLS
                else detect_protocol("", service_uuids, characteristic_uuids)
            )
            if resolved not in PROTOCOLS:
                self._unsupported = True
                raise RuntimeError(
                    "The device does not expose Triones (FFD5/FFD9) or "
                    "ELK/Lotus (FFF0/FFF3). It may be a Wi-Fi controller."
                )
            write_uuid = _find_write_uuid(services, resolved)
            await _write(client, write_uuid, power_frame(resolved, True))
            self._client = client
            self._protocol = resolved
            self._write_uuid = write_uuid
            self._last_sent = None
            self._unsupported = False
            name = str(getattr(self.settings, "ble_strip_name", "") or address)
            self._last_error = ""
            self._set_status(
                "connected",
                f"Connected to {name} ({protocol_label(resolved)}).",
            )
            log.info("Bluetooth strip connected: %s (%s)", address, resolved)
            return True
        except Exception as exc:
            self._last_error = str(exc)
            self._set_status(
                "error",
                f"Could not use the Bluetooth strip: {exc}",
            )
            try:
                await client.disconnect()
            except Exception:
                pass
            log.warning("Bluetooth strip connection failed: %s", exc)
            return False

    async def _send(self, rgb: Color) -> None:
        if self._client is None or not self._write_uuid:
            raise RuntimeError("Bluetooth strip is not connected")
        await _write(
            self._client,
            self._write_uuid,
            color_frame(self._protocol, rgb),
        )

    async def _worker_async(self) -> None:
        retry_at = 0.0
        while not self._stop.is_set():
            if not self.enabled or not self.address:
                if self._client is not None:
                    await self._disconnect()
                if not self.enabled:
                    self._set_status("disabled", "Bluetooth LED strip sync is off.")
                else:
                    self._set_status(
                        "needs_device", "Choose a Bluetooth LED strip in Settings."
                    )
                await asyncio.sleep(1.0)
                continue
            if self._force_reconnect:
                self._force_reconnect = False
                await self._disconnect()
                retry_at = 0.0
            if self._client is None:
                if time.monotonic() < retry_at:
                    await asyncio.sleep(0.15)
                    continue
                if not await self._connect():
                    retry_at = time.monotonic() + (
                        self.UNSUPPORTED_RETRY
                        if self._unsupported
                        else self.RETRY_DELAY
                    )
                    await asyncio.sleep(0.25)
                    continue
            with self._lock:
                if self._test_color is not None and time.monotonic() < self._test_until:
                    frame = self._test_color
                else:
                    if self._test_color is not None:
                        self._test_color = None
                        self._last_sent = None
                    frame = self._pending
            if frame is None or frame == self._last_sent:
                await asyncio.sleep(0.04)
                continue
            try:
                await self._send(frame)
                self._last_sent = frame
                address = self.address
                name = str(getattr(self.settings, "ble_strip_name", "") or address)
                self._set_status(
                    "connected",
                    f"Connected to {name} ({protocol_label(self._protocol)}).",
                )
            except Exception as exc:
                self._last_error = str(exc)
                self._set_status(
                    "error",
                    f"The Bluetooth strip stopped responding. Reconnecting… ({exc})",
                )
                log.warning("Bluetooth strip write failed: %s", exc)
                await self._disconnect()
                retry_at = time.monotonic() + self.RETRY_DELAY
            await asyncio.sleep(self.FRAME_INTERVAL)
        await self._disconnect()

    def _worker(self) -> None:
        try:
            asyncio.run(self._worker_async())
        except Exception as exc:
            log.exception("Bluetooth strip worker crashed")
            self._last_error = str(exc)
            self._set_status("error", f"Bluetooth strip worker failed: {exc}")

