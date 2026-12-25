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
    def __init__(
        self,
        leds: int = 9,
        color_mode: int = 1,
        colors_max: int = 1,
        name: str = "",
        serial: str = "",
        device_type: str = "FAN",
    ) -> None:
        self.custom_mode = False
        self.name = name
        self.serial = serial
        self.location = ""
        self.metadata = SimpleNamespace(location="")
        self.type = SimpleNamespace(name=device_type)
        self.zones = []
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


class FailingClient:
    attempts = 0

    def __init__(self, address="127.0.0.1", port=6742, name="LapRGB") -> None:
        FailingClient.attempts += 1

    def connect(self) -> None:
        raise RuntimeError("test server is offline")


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


def test_no_automatic_retry() -> None:
    install_fake_openrgb()
    package = sys.modules["openrgb"]
    original_client = package.OpenRGBClient
    package.OpenRGBClient = FailingClient
    FailingClient.attempts = 0
    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
    )
    sync = bridge.OpenRGBSync(settings)
    sync.start()
    try:
        sync.request_sync((1, 2, 3))
        deadline = time.monotonic() + 3.0
        while FailingClient.attempts < 1 and time.monotonic() < deadline:
            time.sleep(0.03)
        # Wait past several old retry intervals.  The bridge must stay paused
        # instead of hammering a server that is not running.
        time.sleep(1.8)
        if FailingClient.attempts != 1:
            raise AssertionError(
                f"failed bridge retried automatically ({FailingClient.attempts} attempts)"
            )
        if sync.status()["state"] != "error":
            raise AssertionError(f"unexpected failed state: {sync.status()}")
        sync.reconnect()
        deadline = time.monotonic() + 3.0
        while FailingClient.attempts < 2 and time.monotonic() < deadline:
            time.sleep(0.03)
        if FailingClient.attempts != 2:
            raise AssertionError("manual reconnect did not make exactly one new attempt")
    finally:
        sync.stop()
        package.OpenRGBClient = original_client


def test_device_list_and_per_device_pause() -> None:
    install_fake_openrgb()
    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
        openrgb_disabled_devices=[],
    )
    first = FakeDevice(leds=4, name="Corsair Fan", serial="FAN-1", device_type="FAN")
    second = FakeDevice(
        leds=8, name="Corsair Mousepad", serial="MAT-2", device_type="MOUSEMAT"
    )
    client = SimpleNamespace(devices=[first, second])
    sync = bridge.OpenRGBSync(settings)

    if bridge.device_identifier(first, 0) == bridge.device_identifier(second, 1):
        raise AssertionError("twin devices need distinct stable identifiers")
    twin_a = FakeDevice(leds=4, name="Corsair Fan", serial="", device_type="FAN")
    twin_b = FakeDevice(leds=4, name="Corsair Fan", serial="", device_type="FAN")
    if bridge.device_identifier(twin_a, 0) == bridge.device_identifier(twin_b, 1):
        raise AssertionError("unnamed/unserialized twin devices need distinct identifiers")
    sync._device_info = bridge.describe_devices(client, set())
    status = sync.status()
    if len(status["device_list"]) != 2:
        raise AssertionError(f"device list is missing entries: {status}")
    if status["device_list"][0]["type"] != "Fan":
        raise AssertionError(f"OpenRGB type label is wrong: {status['device_list'][0]}")
    if status["device_list"][1]["type"] != "Mouse pad":
        raise AssertionError(f"OpenRGB mousepad label is wrong: {status['device_list'][1]}")
    if not all(item["enabled"] for item in status["device_list"]):
        raise AssertionError("new OpenRGB devices should be enabled")

    sync._send_frame((10, 20, 30), None, client)
    if not first.solid or not second.solid:
        raise AssertionError("initial frame did not reach both devices")
    settings.openrgb_disabled_devices = [
        bridge.device_identifier(first, 0)
    ]
    sync._send_frame((40, 50, 60), None, client)
    if first.solid[-1][0] != (10, 20, 30):
        raise AssertionError("paused OpenRGB device still received a frame")
    if second.solid[-1][0] != (40, 50, 60):
        raise AssertionError("unpaused OpenRGB device did not receive the frame")
    status = sync.status()
    if status["device_list"][0]["enabled"]:
        raise AssertionError("device_list did not reflect the pause setting")
    if not status["device_list"][1]["enabled"]:
        raise AssertionError("unrelated device was marked paused")

    sync._last_sent = ((1, 2, 3), None)
    sync.refresh()
    if sync._last_sent is not None:
        raise AssertionError("refresh did not invalidate the last frame")


def test_controller_keepalive_and_virtual_label() -> None:
    install_fake_openrgb()
    from rgbapp import direct_rgb

    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
        openrgb_disabled_devices=[],
    )
    real = FakeDevice(
        leds=1, name="Sony DualShock 4", serial="bt-serial", device_type="GAMEPAD"
    )
    # openrgb-python exposes OpenRGB's ControllerData.metadata.location, not
    # a top-level device.location attribute.
    real.metadata.location = (
        r"HID: \\?\HID#VID_054C&PID_09CC&REV_0100#bt-instance"
        r"#{4d1e55b2-f16f-11cf-88cb-001111000030}"
    )
    virtual = FakeDevice(
        leds=1, name="Sony DualShock 4", serial="", device_type="GAMEPAD"
    )
    virtual.metadata.location = (
        r"HID: \\?\HID#VID_054C&PID_05C4&REV_0100#2&BE03103&2&0000"
        r"#{4d1e55b2-f16f-11cf-88cb-001111000030}"
    )
    fan = FakeDevice(leds=4, name="Corsair Fan", serial="FAN-1", device_type="FAN")
    client = SimpleNamespace(devices=[real, virtual, fan])

    original_check = direct_rgb._is_vigem_instance
    direct_rgb._VIGEM_CACHE.clear()
    direct_rgb._is_vigem_instance = lambda instance_id: (
        "PID_05C4" in instance_id.upper()
        and "REV_0100" in instance_id.upper()
    )
    try:
        info = bridge.describe_devices(client, set())
        sync = bridge.OpenRGBSync(settings)
        if not bridge.is_controller_device(real):
            raise AssertionError("real controller was not recognised")
        if not bridge.is_controller_device(virtual):
            raise AssertionError("virtual controller was not recognised")
        if bridge.is_controller_device(fan):
            raise AssertionError("fan was misclassified as a controller")
        if info[0]["virtual"] or info[0]["name"] != "Sony DualShock 4":
            raise AssertionError(f"real controller label is wrong: {info[0]}")
        if not info[1]["virtual"] or info[1]["name"] != (
            "Sony DualShock 4 (DS4Windows virtual)"
        ):
            raise AssertionError(f"virtual controller label is wrong: {info[1]}")
        if info[0]["identifier"] == info[1]["identifier"]:
            raise AssertionError("real and virtual controllers need distinct keys")
        sync._send_frame((10, 20, 30), None, client, controllers_only=True)
        if real.solid[-1][0] != (10, 20, 30) or virtual.solid[-1][0] != (10, 20, 30):
            raise AssertionError("controller keepalive skipped a controller")
        if fan.solid:
            raise AssertionError("controller keepalive rewrote a non-controller device")
        sync._send_frame((40, 50, 60), None, client)
        if fan.solid[-1][0] != (40, 50, 60):
            raise AssertionError("normal frame did not reach non-controller device")
    finally:
        direct_rgb._is_vigem_instance = original_check
        direct_rgb._VIGEM_CACHE.clear()


def test_controller_keepalive_during_static_frame() -> None:
    install_fake_openrgb()
    package = sys.modules["openrgb"]

    class ControllerFakeClient(FakeClient):
        def __init__(self, address="127.0.0.1", port=6742, name="LapRGB") -> None:
            super().__init__(address, port, name)
            self.devices = [
                FakeDevice(
                    leds=1,
                    name="Sony DualShock 4",
                    serial="controller-1",
                    device_type="GAMEPAD",
                )
            ]

    original_client = package.OpenRGBClient
    original_keepalive = bridge._CONTROLLER_KEEPALIVE
    package.OpenRGBClient = ControllerFakeClient
    FakeClient.instances.clear()
    bridge._CONTROLLER_KEEPALIVE = 0.08
    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
        openrgb_disabled_devices=[],
    )
    sync = bridge.OpenRGBSync(settings)
    try:
        sync.start()
        sync.request_sync((12, 34, 56))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if FakeClient.instances:
                device = FakeClient.instances[0].devices[0]
                if len(device.solid) >= 3:
                    break
            time.sleep(0.02)
        if not FakeClient.instances:
            raise AssertionError("bridge did not connect")
        device = FakeClient.instances[0].devices[0]
        if len(device.solid) < 3:
            raise AssertionError(
                f"static controller colour was not re-sent: {device.solid}"
            )
        if not all(send == ((12, 34, 56), True) for send in device.solid):
            raise AssertionError(f"unexpected keepalive payload: {device.solid}")
        if sync.status()["state"] != "connected":
            raise AssertionError(f"bridge status changed: {sync.status()}")
    finally:
        sync.stop()
        package.OpenRGBClient = original_client
        bridge._CONTROLLER_KEEPALIVE = original_keepalive


def test_keepalive_failure_reconnects_automatically() -> None:
    install_fake_openrgb()
    package = sys.modules["openrgb"]

    class FlakyControllerDevice(FakeDevice):
        def __init__(self, fail_after=None) -> None:
            super().__init__(
                leds=1,
                name="Sony DualShock 4",
                serial="controller-1",
                device_type="GAMEPAD",
            )
            self.fail_after = fail_after
            self.calls = 0

        def set_color(self, color, fast=False) -> None:
            self.calls += 1
            if self.fail_after is not None and self.calls > self.fail_after:
                raise RuntimeError("controller disconnected")
            super().set_color(color, fast)

    class ReconnectingControllerClient(FakeClient):
        attempts = 0

        def __init__(self, address="127.0.0.1", port=6742, name="LapRGB") -> None:
            super().__init__(address, port, name)
            ReconnectingControllerClient.attempts += 1
            fail_after = 1 if ReconnectingControllerClient.attempts == 1 else None
            self.devices = [FlakyControllerDevice(fail_after=fail_after)]

    original_client = package.OpenRGBClient
    original_keepalive = bridge._CONTROLLER_KEEPALIVE
    package.OpenRGBClient = ReconnectingControllerClient
    FakeClient.instances.clear()
    ReconnectingControllerClient.attempts = 0
    bridge._CONTROLLER_KEEPALIVE = 0.08
    settings = SimpleNamespace(
        openrgb_sync=True,
        openrgb_host="127.0.0.1",
        openrgb_port=6742,
        openrgb_zone_mode="auto",
        openrgb_disabled_devices=[],
    )
    sync = bridge.OpenRGBSync(settings)
    try:
        sync.start()
        sync.request_sync((12, 34, 56))
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if (
                ReconnectingControllerClient.attempts >= 2
                and FakeClient.instances[1].devices[0].solid
                and sync.status()["state"] == "connected"
            ):
                break
            time.sleep(0.03)
        if ReconnectingControllerClient.attempts < 2:
            raise AssertionError(
                "keepalive failure permanently paused the OpenRGB bridge"
            )
        first = FakeClient.instances[0]
        second = FakeClient.instances[1]
        if not first.disconnected:
            raise AssertionError("failed keepalive did not drop the old client")
        if not second.devices[0].solid or second.devices[0].solid[0] != (
            (12, 34, 56),
            True,
        ):
            raise AssertionError(
                f"reconnected client did not receive the current frame: "
                f"{second.devices[0].solid}"
            )
        if sync.status()["state"] != "connected":
            raise AssertionError(f"bridge did not recover: {sync.status()}")
    finally:
        sync.stop()
        package.OpenRGBClient = original_client
        bridge._CONTROLLER_KEEPALIVE = original_keepalive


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
    test_no_automatic_retry()
    test_device_list_and_per_device_pause()
    test_controller_keepalive_and_virtual_label()
    test_controller_keepalive_during_static_frame()
    test_keepalive_failure_reconnects_automatically()
    test_disabled_and_unreachable()
    print("OpenRGB bridge checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
