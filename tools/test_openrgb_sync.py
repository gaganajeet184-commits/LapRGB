"""Offline checks for the optional OpenRGB bridge.

The test injects a fake ``openrgb`` Python package, so no OpenRGB server or RGB
hardware is required.  It validates colour averaging, queue coalescing,
connection setup, custom-mode selection and colour delivery.
"""

from __future__ import annotations

import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rgbapp.openrgb_sync as bridge  # noqa: E402


class FakeDevice:
    def __init__(self, leds: int = 9, color_mode: int = 1, colors_max: int = 1) -> None:
        self.custom_mode = False
        self.leds = [object() for _ in range(leds)]
        self.modes = [SimpleNamespace(color_mode=color_mode, colors_max=colors_max)]
        self.active_mode = 0
        self.solid = []
        self.colour_sets = []

    def set_custom_mode(self) -> None:
        self.custom_mode = True

    def set_color(self, color, fast=False) -> None:
        self.solid.append((tuple(color), bool(fast)))

    def set_colors(self, colors, fast=False) -> None:
        self.colour_sets.append(([tuple(c) for c in colors], bool(fast)))


class FakeRGBColor:
    def __init__(self, r: int, g: int, b: int) -> None:
        self.r = int(r)
        self.g = int(g)
        self.b = int(b)

    def __iter__(self):
        return iter((self.r, self.g, self.b))


class FakeClient:
    instances = []

    def __init__(self, address="127.0.0.1", port=6742, name="LapRGB") -> None:
        self.address = address
        self.port = port
        self.name = name
        self.devices = [FakeDevice(), FakeDevice()]
        self.sent = []
        self.disconnected = False
        FakeClient.instances.append(self)

    def connect(self) -> None:
        return None

    def set_color(self, color, fast=False) -> None:
        self.sent.append((tuple(color), bool(fast)))

    def disconnect(self) -> None:
        self.disconnected = True


def install_fake_openrgb() -> None:
    package = types.ModuleType("openrgb")
    package.OpenRGBClient = FakeClient
    utils = types.ModuleType("openrgb.utils")
    utils.RGBColor = FakeRGBColor
    utils.ModeColors = SimpleNamespace(PER_LED=1, MODE_SPECIFIC=2)
    package.utils = utils
    package.__spec__ = None
    sys.modules["openrgb"] = package
    sys.modules["openrgb.utils"] = utils
    bridge.package_available = lambda: True  # type: ignore[assignment]


def test_average() -> None:
    if bridge.average_colour((10, 20, 30)) != (10, 20, 30):
        raise AssertionError("single colour should pass through")
    if bridge.average_colour((0, 0, 0), [(255, 0, 0), (0, 255, 0), (0, 0, 255)]) != (
        85,
        85,
        85,
    ):
        raise AssertionError("zone averaging is wrong")


def test_blend() -> None:
    zones = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    if bridge.blend_zones(zones, 0.0) != (255, 0, 0):
        raise AssertionError("left zone blend is wrong")
    if bridge.blend_zones(zones, 0.5) != (0, 255, 0):
        raise AssertionError("centre zone blend is wrong")
    if bridge.blend_zones(zones, 1.0) != (0, 0, 255):
        raise AssertionError("right zone blend is wrong")
    if bridge.blend_zones([(10, 20, 30)], 0.7) != (10, 20, 30):
        raise AssertionError("single-zone blend should pass through")


def test_zone_split_delivery() -> None:
    install_fake_openrgb()
    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
    )
    sync = bridge.OpenRGBSync(settings)
    client = SimpleNamespace(devices=[FakeDevice(leds=9)])
    zones = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    sync._send_frame((85, 85, 85), tuple(zones), client)
    sent = client.devices[0].colour_sets[-1][0]
    if len(sent) != 9 or sent[0] != (255, 0, 0) or sent[4] != (0, 255, 0) or sent[-1] != (0, 0, 255):
        raise AssertionError(f"zone split delivery is wrong: {sent}")

    settings.openrgb_zone_mode = "average"
    sync._send_frame((85, 85, 85), tuple(zones), client)
    if client.devices[0].solid[-1][0] != (85, 85, 85):
        raise AssertionError("average mode should send one colour")


def test_fake_bridge_round_trip() -> None:
    install_fake_openrgb()
    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
    )
    sync = bridge.OpenRGBSync(settings)
    sync.start()
    try:
        deadline = time.monotonic() + 3.0
        while not FakeClient.instances and time.monotonic() < deadline:
            sync.request_sync((12, 34, 56))
            time.sleep(0.03)
        if not FakeClient.instances:
            raise AssertionError("bridge did not connect")
        sync.request_sync((12, 34, 56))
        sync.request_sync((200, 100, 50))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if all(
                device.solid
                and device.solid[-1][0] == (200, 100, 50)
                for device in FakeClient.instances[0].devices
            ):
                break
            time.sleep(0.03)
        for device in FakeClient.instances[0].devices:
            if not device.solid or device.solid[-1] != ((200, 100, 50), True):
                raise AssertionError(f"latest colour was not sent: {device.solid}")
        if not all(device.custom_mode for device in FakeClient.instances[0].devices):
            raise AssertionError("custom mode was not selected on every device")
        status = sync.status()
        if status["state"] != "connected" or status["devices"] != 2:
            raise AssertionError(f"unexpected status: {status}")
    finally:
        sync.stop()
    if not FakeClient.instances[0].disconnected:
        raise AssertionError("bridge did not disconnect on shutdown")


def test_disabled_and_unreachable() -> None:
    settings = SimpleNamespace(
        openrgb_sync=False,
        openrgb_host="127.0.0.1",
        openrgb_port=1,
        openrgb_zone_mode="auto",
    )
    sync = bridge.OpenRGBSync(settings)
    sync.request_sync((1, 2, 3))
    if sync._pending is not None:
        raise AssertionError("disabled bridge should ignore colours")
    ok, _detail = bridge.test_connection("127.0.0.1", 1)
    if ok:
        raise AssertionError("port 1 should not look like an OpenRGB server")


def main() -> int:
    test_average()
    test_blend()
    test_zone_split_delivery()
    test_fake_bridge_round_trip()
    test_disabled_and_unreachable()
    print("OpenRGB bridge checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
