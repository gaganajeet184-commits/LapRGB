"""Optional OpenRGB SDK bridge.

LapRGB can mirror its current lighting to every device that OpenRGB is already
controlling.  The user must run OpenRGB and enable its SDK server
(``127.0.0.1:6742`` by default); LapRGB does not install, launch or configure
OpenRGB.  The bridge runs on its own thread so a slow or stopped server can
never stall the lighting engine.

In single-zone mode external devices receive one colour.  In 3-zone mode they
can receive a left-to-right blend of the three zone colours across their LEDs;
OpenRGB exposes each device's LED/mode-colour count, so this works for keyboards,
strips, fans and mice without assuming a particular model.

Protocol/library: https://github.com/jath03/openrgb-python (MIT).

Controllers need one extra step: DS4Windows (and games using its virtual pad)
periodically rewrite a DualShock 4 lightbar, and OpenRGB only writes when told
to.  The worker therefore re-sends the latest colour to controller devices
periodically even while the frame itself is unchanged, which keeps the
lightbar in sync during gameplay.  Other RGB devices still only receive a
write when the colour actually changes.
"""

from __future__ import annotations

import importlib.util
import socket
import threading
import time
from functools import lru_cache

from .constants import APP_NAME
from .device_calibration import calibrate_colours_for_device, calibrate_for_device
from .log import get_logger

log = get_logger("openrgb")

Color = tuple[int, int, int]

_CONTROLLER_KEEPALIVE = 0.1
_WORKER_IDLE_WAIT = 0.75

OPENRGB_PACKAGE = "openrgb"
OPENRGB_INSTALL_URL = "https://openrgb.org/"
OPENRGB_SDK_DOCS = "https://openrgb.org/developers.html#sdk"


@lru_cache(maxsize=1)
def package_available() -> bool:
    try:
        return importlib.util.find_spec(OPENRGB_PACKAGE) is not None
    except Exception:
        return False


def _clamp_channel(value: object) -> int:
    try:
        return max(0, min(255, int(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def average_colour(color: Color, zones: list[Color] | None = None) -> Color:
    """Return a single colour for devices that cannot show a gradient."""
    if not zones:
        return (
            _clamp_channel(color[0]),
            _clamp_channel(color[1]),
            _clamp_channel(color[2]),
        )
    count = max(1, len(zones))
    return (
        sum(_clamp_channel(z[0]) for z in zones) // count,
        sum(_clamp_channel(z[1]) for z in zones) // count,
        sum(_clamp_channel(z[2]) for z in zones) // count,
    )


def blend_zones(zones: list[Color] | tuple[Color, ...], position: float) -> Color:
    """Blend left/centre/right colours at ``position`` in the range 0..1."""
    if not zones:
        return (0, 0, 0)
    points = [
        (
            _clamp_channel(z[0]),
            _clamp_channel(z[1]),
            _clamp_channel(z[2]),
        )
        for z in zones
    ]
    if len(points) == 1:
        return points[0]
    position = max(0.0, min(1.0, float(position)))
    scaled = position * (len(points) - 1)
    index = min(int(scaled), len(points) - 2)
    fraction = scaled - index
    left, right = points[index], points[index + 1]
    return (
        round(left[0] + (right[0] - left[0]) * fraction),
        round(left[1] + (right[1] - left[1]) * fraction),
        round(left[2] + (right[2] - left[2]) * fraction),
    )


def zone_sequence(
    zones: list[Color] | tuple[Color, ...], count: int
) -> list[Color]:
    """Return ``count`` colours spread from the left zone to the right zone."""
    count = max(1, int(count))
    if count == 1:
        return [average_colour((0, 0, 0), list(zones))]
    return [blend_zones(zones, i / (count - 1)) for i in range(count)]


def _safe_text(value: object) -> str:
    if value is None:
        return ""
    try:
        return str(value).strip()
    except Exception:
        return ""


def device_identifier(device: object, index: int = 0) -> str:
    """Return a stable per-device key for the Devices page.

    OpenRGB device names are unique in most setups, but two identical fans or
    strips can share one.  A serial number or location is used when the SDK
    exposes it so pausing one does not silently pause its twin; otherwise the
    device index disambiguates identical unnamed twins.
    """
    name = _safe_text(getattr(device, "name", "")) or f"Device {index + 1}"
    serial = _safe_text(getattr(device, "serial", ""))
    location = _safe_text(getattr(device, "location", ""))
    suffix = serial or location or f"idx-{index}"
    return f"{name}::{suffix}"


_DEVICE_TYPE_LABELS = {
    "MOTHERBOARD": "Motherboard",
    "DRAM": "Memory / RAM",
    "GPU": "Graphics card",
    "COOLER": "Cooler / AIO",
    "LEDSTRIP": "LED strip",
    "KEYBOARD": "Keyboard",
    "MOUSE": "Mouse",
    "MOUSEMAT": "Mouse pad",
    "HEADSET": "Headset",
    "HEADSET_STAND": "Headset stand",
    "GAMEPAD": "Controller",
    "LIGHT": "Light",
    "SPEAKER": "Speaker",
    "VIRTUAL": "Virtual device",
    "STORAGE": "Storage",
    "CASE": "Case lighting",
    "MICROPHONE": "Microphone",
    "ACCESSORY": "Accessory",
    "KEYPAD": "Keypad",
    "UNKNOWN": "RGB device",
}


def device_type_label(device: object) -> str:
    """Turn the OpenRGB DeviceType enum into a short human label."""
    raw = getattr(device, "type", None)
    if raw is None:
        return "RGB device"
    name = _safe_text(getattr(raw, "name", ""))
    if not name and isinstance(raw, str):
        name = raw
    if not name:
        name = str(raw)
    name = name.replace("DeviceType.", "").strip(" ._").upper()
    if not name:
        return "RGB device"
    if name in _DEVICE_TYPE_LABELS:
        return _DEVICE_TYPE_LABELS[name]
    return name.replace("_", " ").title()


def is_controller_device(device: object) -> bool:
    """Return True for game controllers exposed by OpenRGB."""
    label = device_type_label(device).lower()
    if label in {"controller", "gamepad", "game pad"}:
        return True
    raw = getattr(device, "type", None)
    type_name = _safe_text(getattr(raw, "name", "")) or _safe_text(raw)
    if type_name.replace("DeviceType.", "").strip(" ._").upper() == "GAMEPAD":
        return True
    name = _safe_text(getattr(device, "name", "")).lower()
    return any(
        hint in name
        for hint in (
            "dualshock",
            "dualsense",
            "dual shock",
            "dual sense",
            "gamepad",
            "game pad",
        )
    )


def _device_location_texts(device: object) -> list[str]:
    """Collect the SDK location strings openrgb-python exposes for a device.

    OpenRGB sends the HID path in ``metadata.location``; newer or mocked
    clients may also expose it directly as ``location`` or ``path``.
    """
    texts: list[str] = []
    for attribute in ("location", "path"):
        value = _safe_text(getattr(device, attribute, ""))
        if value:
            texts.append(value)
    for holder_name in ("metadata", "data"):
        holder = getattr(device, holder_name, None)
        if holder is None:
            continue
        metadata = getattr(holder, "metadata", holder)
        value = _safe_text(getattr(metadata, "location", ""))
        if value:
            texts.append(value)
    return texts


def is_virtual_controller_device(device: object) -> bool:
    """Return True for a DS4Windows/ViGEm virtual controller in OpenRGB."""
    if not is_controller_device(device):
        return False
    try:
        from .direct_rgb import is_vigem_virtual_path
    except Exception:
        return False
    return any(
        is_vigem_virtual_path(value)
        for value in _device_location_texts(device)
    )


def describe_devices(client: object, disabled: set[str]) -> list[dict]:
    """Return JSON-friendly device details for the Devices page."""
    devices: list[dict] = []
    for index, device in enumerate(getattr(client, "devices", []) or []):
        try:
            identifier = device_identifier(device, index)
            name = _safe_text(getattr(device, "name", "")) or f"Device {index + 1}"
            virtual = is_virtual_controller_device(device)
            if virtual and "virtual" not in name.lower():
                name = f"{name} (DS4Windows virtual)"
            leds = len(getattr(device, "leds", []) or [])
            zones = len(getattr(device, "zones", []) or [])
            devices.append(
                {
                    "identifier": identifier,
                    "name": name,
                    "type": device_type_label(device),
                    "leds": leds,
                    "zones": zones,
                    "enabled": identifier not in disabled,
                    "virtual": virtual,
                }
            )
        except Exception:
            log.debug("Could not describe OpenRGB device", exc_info=True)
    return devices


def test_connection(host: str, port: int) -> tuple[bool, str]:
    """Open a short-lived SDK connection and report the device count."""
    host = (host or "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 6742
    if not package_available():
        return False, "openrgb-python is not installed in this build."
    try:
        with socket.create_connection((host, port), timeout=2.0):
            pass
    except OSError as exc:
        return (
            False,
            f"Nothing is listening on {host}:{port}. Start OpenRGB and enable "
            f"its SDK server ({exc}).",
        )
    client = None
    try:
        from openrgb import OpenRGBClient

        client = OpenRGBClient(
            address=host,
            port=port,
            name=f"{APP_NAME} connection test",
        )
        client.connect()
        count = len(getattr(client, "devices", []) or [])
        if count == 0:
            return True, "Connected, but OpenRGB reports no devices."
        return True, f"Connected to {count} OpenRGB device{'s' if count != 1 else ''}."
    except Exception as exc:
        return False, f"OpenRGB connection failed: {exc}"
    finally:
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass


class OpenRGBSync:
    def __init__(self, settings) -> None:
        self.settings = settings
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._pending: tuple[Color, tuple[Color, ...] | None] | None = None
        self._thread: threading.Thread | None = None
        self._client = None
        self._last_sent: tuple[Color, tuple[Color, ...] | None] | None = None
        self._last_send_time = 0.0
        self._test_frame: tuple[str, Color, float] | None = None
        self._force_reconnect = False
        # A failed connect is not retried in a loop.  The user can press
        # Save & test (or toggle sync off/on) to make one fresh attempt.
        self._connect_paused = False
        self._state = "disabled"
        self._detail = "OpenRGB sync is off."
        self._devices = 0
        self._device_info: list[dict] = []
        self._last_error = ""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(getattr(self.settings, "openrgb_sync", False))

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._worker, name="OpenRGBSync", daemon=True
        )
        self._thread.start()
        log.info("OpenRGB bridge worker started")

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        self._close_client()

    def request_sync(
        self, color: Color, zones: list[Color] | None = None
    ) -> None:
        """Queue the latest colour and optional three-zone palette."""
        if not self.enabled:
            return
        rgb = average_colour(color, zones)
        zone_tuple = (
            tuple(
                (
                    _clamp_channel(z[0]),
                    _clamp_channel(z[1]),
                    _clamp_channel(z[2]),
                )
                for z in zones
            )
            if zones
            else None
        )
        frame = (rgb, zone_tuple)
        with self._lock:
            if frame == self._pending and self.enabled:
                return
            self._pending = frame
        self._wake.set()

    def reconnect(self) -> None:
        """Ask the worker to drop the current server and try one fresh connection."""
        self._connect_paused = False
        self._force_reconnect = True
        self._wake.set()

    def refresh(self) -> None:
        """Re-send the current frame after a per-device setting changes."""
        with self._lock:
            self._last_sent = None
        self._wake.set()

    def flash_device(
        self, identifier: str, color: Color = (255, 0, 0), seconds: float = 3.0
    ) -> None:
        """Temporarily send a calibrated test colour to one OpenRGB device."""
        with self._lock:
            self._test_frame = (
                str(identifier),
                (
                    _clamp_channel(color[0]),
                    _clamp_channel(color[1]),
                    _clamp_channel(color[2]),
                ),
                time.monotonic() + max(0.2, float(seconds)),
            )
            self._last_sent = None
        self._wake.set()

    def clear_flash(self) -> None:
        with self._lock:
            self._test_frame = None
            self._last_sent = None
        self._wake.set()

    def status(self) -> dict:
        with self._lock:
            disabled = {
                str(item)
                for item in (
                    getattr(self.settings, "openrgb_disabled_devices", []) or []
                )
            }
            device_list = []
            for device in self._device_info:
                item = dict(device)
                item["enabled"] = item.get("identifier", "") not in disabled
                device_list.append(item)
            return {
                "enabled": self.enabled,
                "available": package_available(),
                "state": self._state,
                "detail": self._detail,
                "devices": self._devices,
                "device_list": device_list,
                "host": getattr(self.settings, "openrgb_host", "127.0.0.1"),
                "port": getattr(self.settings, "openrgb_port", 6742),
                "zone_mode": getattr(self.settings, "openrgb_zone_mode", "auto"),
                "last_error": self._last_error,
            }

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------
    def _set_status(self, state: str, detail: str, devices: int = 0) -> None:
        with self._lock:
            self._state = state
            self._detail = detail
            self._devices = devices

    def _close_client(self) -> None:
        client = self._client
        self._client = None
        self._last_sent = None
        with self._lock:
            self._device_info = []
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass

    def _connect(self) -> bool:
        host = str(getattr(self.settings, "openrgb_host", "127.0.0.1")).strip()
        try:
            port = int(getattr(self.settings, "openrgb_port", 6742))
        except (TypeError, ValueError):
            port = 6742
        if not package_available():
            self._set_status(
                "unavailable",
                "openrgb-python is not included in this build. Install it with "
                "pip install openrgb-python.",
            )
            return False
        try:
            self._set_status("connecting", f"Connecting to {host}:{port}…")
            from openrgb import OpenRGBClient

            client = OpenRGBClient(
                address=host,
                port=port,
                name=APP_NAME,
            )
            client.connect()
            # Ask each device for its most granular mode.  Some devices do not
            # support this; leave those in their current mode rather than
            # aborting the whole bridge.
            for device in getattr(client, "devices", []) or []:
                try:
                    device.set_custom_mode()
                except Exception:
                    log.debug("OpenRGB device kept its existing mode", exc_info=True)
            self._client = client
            disabled = {
                str(item)
                for item in (getattr(self.settings, "openrgb_disabled_devices", []) or [])
            }
            with self._lock:
                self._device_info = describe_devices(client, disabled)
            count = len(getattr(client, "devices", []) or [])
            self._set_status(
                "connected",
                f"OpenRGB connected ({count} device{'s' if count != 1 else ''}).",
                count,
            )
            self._last_error = ""
            log.info("OpenRGB connected to %s:%s with %s devices", host, port, count)
            return True
        except Exception as exc:
            self._last_error = str(exc)
            self._set_status(
                "error",
                f"OpenRGB is not reachable at {host}:{port}. Start OpenRGB, "
                f"enable its SDK server, then press Save & test. Automatic "
                f"retry is off. ({exc})",
            )
            self._close_client()
            log.warning("OpenRGB connection failed: %s", exc)
            return False

    def _split_enabled(self, zones: tuple[Color, ...] | None) -> bool:
        if not zones:
            return False
        mode = str(
            getattr(self.settings, "openrgb_zone_mode", "auto") or "auto"
        ).strip().lower()
        return mode != "average"

    def _send_frame(
        self,
        rgb: Color,
        zones: tuple[Color, ...] | None,
        client,
        controllers_only: bool = False,
    ) -> None:
        """Send one colour, or a left-to-right blend, to every OpenRGB device.

        ``controllers_only`` is used by the periodic controller keepalive so
        non-controller hardware is not rewritten while a frame is static.
        """
        from openrgb.utils import ModeColors, RGBColor

        split = self._split_enabled(zones)
        devices = list(getattr(client, "devices", []) or [])
        if controllers_only:
            devices = [
                device for device in devices if is_controller_device(device)
            ]
            if not devices:
                return
        if not devices:
            client.set_color(RGBColor(*rgb), fast=True)
            return
        disabled = {
            str(item)
            for item in (
                getattr(self.settings, "openrgb_disabled_devices", []) or []
            )
        }
        failures: list[Exception] = []
        successes = 0
        test_override: tuple[str, Color] | None = None
        with self._lock:
            if self._test_frame is not None:
                test_id, test_rgb, test_until = self._test_frame
                if time.monotonic() < test_until:
                    test_override = (test_id, test_rgb)
                else:
                    self._test_frame = None
        for index, device in enumerate(devices):
            identifier = device_identifier(device, index)
            if identifier in disabled and (test_override is None or test_override[0] != identifier):
                continue
            cal_key = f"openrgb:{identifier}"
            if test_override is not None and test_override[0] == identifier:
                dev_rgb = calibrate_for_device(test_override[1], self.settings, cal_key)
                device_zones: tuple[Color, ...] | None = None
            else:
                dev_rgb = calibrate_for_device(rgb, self.settings, cal_key)
                device_zones = zones
            try:
                sent = False
                if split and device_zones:
                    count = 0
                    try:
                        mode = device.modes[device.active_mode]
                        if mode.color_mode == ModeColors.PER_LED:
                            count = len(getattr(device, "leds", []) or [])
                        elif mode.color_mode == ModeColors.MODE_SPECIFIC:
                            count = int(getattr(mode, "colors_max", 0) or 0)
                    except Exception:
                        count = 0
                    if count > 1:
                        colours = calibrate_colours_for_device(
                            zone_sequence(device_zones, count), self.settings, cal_key
                        )
                        device.set_colors(
                            [RGBColor(*colour) for colour in colours],
                            fast=True,
                        )
                        sent = True
                    elif count == 1:
                        single = calibrate_for_device(
                            average_colour(rgb, list(device_zones)),
                            self.settings,
                            cal_key,
                        )
                        device.set_color(RGBColor(*single), fast=True)
                        sent = True
                if not sent:
                    device.set_color(RGBColor(*dev_rgb), fast=True)
                successes += 1
            except Exception as exc:
                failures.append(exc)
                # A device may reject per-LED colours but still accept a solid
                # colour.  Do not let one unusual device stop the whole bridge.
                try:
                    device.set_color(RGBColor(*dev_rgb), fast=True)
                    successes += 1
                except Exception:
                    log.debug("OpenRGB device rejected solid colour", exc_info=True)
        if failures and successes == 0:
            raise failures[-1]

    def _client_has_controllers(self) -> bool:
        client = self._client
        if client is None:
            return False
        try:
            devices = list(getattr(client, "devices", []) or [])
        except Exception:
            return False
        return any(is_controller_device(device) for device in devices)

    def _idle_wait(self) -> float:
        """Sleep until the next frame, or sooner when a controller needs a keepalive."""
        with self._lock:
            frame = self._pending
            last_sent = self._last_sent
            has_test = self._test_frame is not None
        if (
            self._client is None
            or frame is None
            or has_test
            or frame != last_sent
            or not self._client_has_controllers()
        ):
            return _WORKER_IDLE_WAIT
        remaining = _CONTROLLER_KEEPALIVE - (
            time.monotonic() - self._last_send_time
        )
        return max(0.02, min(_WORKER_IDLE_WAIT, remaining))

    def _controller_keepalive_due(
        self, frame: tuple[Color, tuple[Color, ...] | None] | None
    ) -> bool:
        if (
            frame is None
            or self._client is None
            or frame != self._last_sent
            or not self._client_has_controllers()
        ):
            return False
        return (
            time.monotonic() - self._last_send_time >= _CONTROLLER_KEEPALIVE
        )

    def _worker(self) -> None:
        log.info("OpenRGB bridge thread started (id=%s)", threading.get_ident())
        while not self._stop.is_set():
            self._wake.wait(self._idle_wait())
            self._wake.clear()
            if self._stop.is_set():
                break
            if not self.enabled:
                self._close_client()
                self._connect_paused = False
                self._set_status("disabled", "OpenRGB sync is off.")
                continue
            if self._force_reconnect:
                self._force_reconnect = False
                self._connect_paused = False
                self._close_client()
            with self._lock:
                frame = self._pending
                has_test = self._test_frame is not None
                if has_test and time.monotonic() >= self._test_frame[2]:
                    self._test_frame = None
                    self._last_sent = None
                    has_test = False
            if frame is None and not has_test:
                continue
            if self._client is None:
                if self._connect_paused:
                    continue
                if not self._connect():
                    self._connect_paused = True
                    continue
            if self._client is None:
                continue
            keepalive = False
            if frame == self._last_sent and not has_test:
                if not self._controller_keepalive_due(frame):
                    continue
                keepalive = True
            rgb, zones = frame if frame is not None else ((0, 0, 0), None)
            try:
                if keepalive:
                    self._send_frame(
                        rgb, zones, self._client, controllers_only=True
                    )
                else:
                    self._send_frame(rgb, zones, self._client)
                self._last_send_time = time.monotonic()
                if not keepalive:
                    self._last_sent = frame
                    count = len(getattr(self._client, "devices", []) or [])
                    self._set_status(
                        "connected",
                        f"OpenRGB connected ({count} device{'s' if count != 1 else ''}).",
                        count,
                    )
            except Exception as exc:
                self._last_error = str(exc)
                if keepalive:
                    # A controller may have been unplugged since the last
                    # frame.  Drop the connection and let the worker reconnect
                    # automatically instead of permanently pausing the bridge.
                    log.warning(
                        "OpenRGB controller keepalive failed; reconnecting: %s",
                        exc,
                    )
                    self._close_client()
                    self._set_status(
                        "error",
                        f"OpenRGB controller keepalive failed; reconnecting... ({exc})",
                    )
                else:
                    log.warning("OpenRGB set_color failed: %s", exc)
                    self._close_client()
                    self._connect_paused = True
                    self._set_status(
                        "error",
                        f"OpenRGB stopped responding. Automatic retry is off; "
                        f"press Save & test to reconnect. ({exc})",
                    )
            # Limit the bridge to about 15 updates/s.  The queue always keeps
            # only the newest frame, so a faster effect never builds a backlog.
            self._stop.wait(0.065)
        log.info("OpenRGB bridge thread stopped")
