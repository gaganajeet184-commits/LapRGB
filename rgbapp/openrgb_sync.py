"""Optional OpenRGB SDK bridge.

LapRGB can mirror its current keyboard colour to every device that OpenRGB is
already controlling.  The user must run OpenRGB and enable its SDK server
(``127.0.0.1:6742`` by default); LapRGB does not install, launch or configure
OpenRGB.  The bridge runs on its own thread so a slow or stopped server can
never stall the lighting engine.

Protocol/library: https://github.com/jath03/openrgb-python (MIT).
"""

from __future__ import annotations

import importlib.util
import socket
import threading
import time
from functools import lru_cache
from typing import Callable

from .log import get_logger

log = get_logger("openrgb")

Color = tuple[int, int, int]

OPENRGB_PACKAGE = "openrgb"
OPENRGB_INSTALL_URL = "https://openrgb.org/"
OPENRGB_SDK_DOCS = "https://openrgb.org/developers.html#sdk"


@lru_cache(maxsize=1)
def package_available() -> bool:
    try:
        return importlib.util.find_spec(OPENRGB_PACKAGE) is not None
    except Exception:
        return False


def average_colour(color: Color, zones: list[Color] | None = None) -> Color:
    """OpenRGB devices get one averaged colour; per-device LED mapping is not
    guaranteed to match the laptop's three zones.  An average avoids showing
    only the left zone's colour on the whole desk."""
    if not zones:
        return tuple(max(0, min(255, int(c))) for c in color[:3])  # type: ignore[return-value]
    count = max(1, len(zones))
    return (
        sum(int(z[0]) for z in zones) // count,
        sum(int(z[1]) for z in zones) // count,
        sum(int(z[2]) for z in zones) // count,
    )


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
            name="LapRGB connection test",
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
        self._pending: Color | None = None
        self._thread: threading.Thread | None = None
        self._client = None
        self._last_sent: Color | None = None
        self._force_reconnect = False
        self._state = "disabled"
        self._detail = "OpenRGB sync is off."
        self._devices = 0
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
        """Queue the latest colour.  Safe to call from the effect thread."""
        if not self.enabled:
            return
        rgb = average_colour(color, zones)
        with self._lock:
            if rgb == self._pending and self.enabled:
                return
            self._pending = rgb
        self._wake.set()

    def reconnect(self) -> None:
        """Ask the worker to drop the current server and connect again."""
        self._force_reconnect = True
        self._wake.set()

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self.enabled,
                "available": package_available(),
                "state": self._state,
                "detail": self._detail,
                "devices": self._devices,
                "host": getattr(self.settings, "openrgb_host", "127.0.0.1"),
                "port": getattr(self.settings, "openrgb_port", 6742),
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
                name="LapRGB",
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
                f"OpenRGB is not reachable at {host}:{port}. Start OpenRGB and "
                f"enable its SDK server. ({exc})",
            )
            self._close_client()
            log.warning("OpenRGB connection failed: %s", exc)
            return False

    def _worker(self) -> None:
        log.info("OpenRGB bridge thread started (id=%s)", threading.get_ident())
        retry_at = 0.0
        while not self._stop.is_set():
            self._wake.wait(0.75)
            self._wake.clear()
            if self._stop.is_set():
                break
            if not self.enabled:
                self._close_client()
                self._set_status("disabled", "OpenRGB sync is off.")
                continue
            if self._force_reconnect:
                self._force_reconnect = False
                self._close_client()
                retry_at = 0.0
            with self._lock:
                rgb = self._pending
            if rgb is None:
                continue
            if self._client is None:
                if time.monotonic() < retry_at:
                    continue
                if not self._connect():
                    retry_at = time.monotonic() + 4.0
                    continue
            if self._client is None:
                continue
            if rgb == self._last_sent:
                continue
            try:
                from openrgb.utils import RGBColor

                self._client.set_color(RGBColor(*rgb), fast=True)
                self._last_sent = rgb
                count = len(getattr(self._client, "devices", []) or [])
                self._set_status(
                    "connected",
                    f"OpenRGB connected ({count} device{'s' if count != 1 else ''}).",
                    count,
                )
            except Exception as exc:
                self._last_error = str(exc)
                log.warning("OpenRGB set_color failed: %s", exc)
                self._close_client()
                self._set_status(
                    "error",
                    f"OpenRGB stopped responding. It will reconnect automatically. ({exc})",
                )
                retry_at = time.monotonic() + 4.0
            # Limit the bridge to about 15 updates/s.  The queue always keeps
            # only the newest frame, so a faster effect never builds a backlog.
            self._stop.wait(0.065)
        log.info("OpenRGB bridge thread stopped")
