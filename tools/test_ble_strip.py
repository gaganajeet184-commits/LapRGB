"""Offline checks for the Bluetooth LED-strip protocol helpers.

No adapter or LED strip is required.  These checks lock down UUID detection and
the byte-for-byte frames documented for the two candidate controllers.
"""

from __future__ import annotations

import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp import ble_strip  # noqa: E402


def test_uuid_helpers() -> None:
    full = "0000fff0-0000-1000-8000-00805f9b34fb"
    if ble_strip.short_uuid(full) != "fff0":
        raise AssertionError("full UUID was not shortened")
    if ble_strip.short_uuid("FFF3") != "fff3":
        raise AssertionError("short UUID was not normalized")
    if ble_strip.full_uuid("ffd5") != "0000ffd5-0000-1000-8000-00805f9b34fb":
        raise AssertionError("short UUID was not expanded")
    if ble_strip.full_uuid(full) != full:
        raise AssertionError("full UUID should pass through")


def test_detection_by_name() -> None:
    cases = {
        "Triones-ABCD": ble_strip.TRIONES,
        "HappyLighting": ble_strip.TRIONES,
        "LEDBLE-1234": ble_strip.TRIONES,
        "Cozylady Smart Strip Light": ble_strip.TRIONES,
        "ELK-BLEDOM": ble_strip.ELK,
        "ELK~BLEDOB": ble_strip.ELK,
        "Lotus Lantern": ble_strip.ELK,
        "LED LIGHT STRIP": ble_strip.ELK,
        "XSL-1234": ble_strip.ELK,
        "My Speaker": ble_strip.UNKNOWN,
    }
    for name, expected in cases.items():
        actual = ble_strip.detect_protocol(name)
        if actual != expected:
            raise AssertionError(f"{name!r}: expected {expected}, got {actual}")


def test_detection_by_gatt() -> None:
    triones = ble_strip.detect_protocol(
        "",
        ["0000ffd5-0000-1000-8000-00805f9b34fb"],
        ["0000ffd9-0000-1000-8000-00805f9b34fb"],
    )
    if triones != ble_strip.TRIONES:
        raise AssertionError(f"FFD5/FFD9 was not detected: {triones}")
    elk = ble_strip.detect_protocol(
        "",
        ["0000fff0-0000-1000-8000-00805f9b34fb"],
        ["0000fff3-0000-1000-8000-00805f9b34fb"],
    )
    if elk != ble_strip.ELK:
        raise AssertionError(f"FFF0/FFF3 was not detected: {elk}")
    if ble_strip.detect_protocol("", ["0000180f-0000-1000-8000-00805f9b34fb"]) != ble_strip.UNKNOWN:
        raise AssertionError("unrelated service should remain unknown")


def test_triones_frames() -> None:
    if ble_strip.triones_color_frame((255, 0, 0)) != bytes.fromhex("56 FF 00 00 00 F0 AA"):
        raise AssertionError("Triones red frame is wrong")
    if ble_strip.triones_color_frame((1, 2, 3)) != bytes.fromhex("56 01 02 03 00 F0 AA"):
        raise AssertionError("Triones RGB frame is wrong")
    if ble_strip.triones_power_frame(True) != bytes.fromhex("CC 23 33"):
        raise AssertionError("Triones power-on frame is wrong")
    if ble_strip.triones_power_frame(False) != bytes.fromhex("CC 24 33"):
        raise AssertionError("Triones power-off frame is wrong")
    if ble_strip.triones_mode_frame(0x25, 0x80) != bytes.fromhex("BB 25 80 44"):
        raise AssertionError("Triones mode frame is wrong")


def test_elk_frames() -> None:
    if ble_strip.elk_color_frame((255, 0, 0)) != bytes.fromhex(
        "7E 07 05 03 FF 00 00 10 EF"
    ):
        raise AssertionError("ELK red frame is wrong")
    if ble_strip.elk_color_frame((1, 2, 3)) != bytes.fromhex(
        "7E 07 05 03 01 02 03 10 EF"
    ):
        raise AssertionError("ELK RGB frame is wrong")
    if ble_strip.elk_power_frame(True) != bytes.fromhex(
        "7E 04 04 01 00 01 FF 00 EF"
    ):
        raise AssertionError("ELK power-on frame is wrong")
    if ble_strip.elk_power_frame(False) != bytes.fromhex(
        "7E 04 04 00 00 00 FF 00 EF"
    ):
        raise AssertionError("ELK power-off frame is wrong")
    if ble_strip.elk_brightness_frame(50) != bytes.fromhex(
        "7E 04 01 32 FF FF FF 00 EF"
    ):
        raise AssertionError("ELK brightness frame is wrong")


def test_color_helpers() -> None:
    if ble_strip.clamp_color((-5, 300, "x")) != (0, 255, 0):
        raise AssertionError("colour clamping is wrong")
    if ble_strip.average_colour(
        (0, 0, 0), [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    ) != (85, 85, 85):
        raise AssertionError("zone averaging is wrong")
    if ble_strip.parse_color("#00FF80") != (0, 255, 128):
        raise AssertionError("hex colour parsing is wrong")
    if ble_strip.parse_color("12, 34, 56") != (12, 34, 56):
        raise AssertionError("decimal colour parsing is wrong")
    if ble_strip.frame_hex(ble_strip.frames_for_color(ble_strip.TRIONES, (255, 0, 0))) != [
        "CC 23 33",
        "56 FF 00 00 00 F0 AA",
    ]:
        raise AssertionError("frame hex output is wrong")


def test_write_characteristic_lookup() -> None:
    services = [
        {
            "uuid": "0000fff0-0000-1000-8000-00805f9b34fb",
            "short_uuid": "fff0",
            "characteristics": [
                {
                    "uuid": "0000fff3-0000-1000-8000-00805f9b34fb",
                    "short_uuid": "fff3",
                    "properties": ["read", "write"],
                    "handle": 1,
                }
            ],
        }
    ]
    found = ble_strip._write_characteristic(services, ble_strip.ELK)
    if found != "0000fff3-0000-1000-8000-00805f9b34fb":
        raise AssertionError(f"ELK write characteristic not found: {found}")
    if ble_strip._write_characteristic(services, ble_strip.TRIONES) is not None:
        raise AssertionError("Triones should not match an ELK-only GATT dump")


def test_fake_service_objects() -> None:
    class FakeCharacteristic:
        def __init__(self, uuid: str, properties: list[str]) -> None:
            self.uuid = uuid
            self.properties = properties
            self.handle = 3

    class FakeService:
        def __init__(self) -> None:
            self.uuid = "0000ffd5-0000-1000-8000-00805f9b34fb"
            self.characteristics = [
                FakeCharacteristic(
                    "0000ffd9-0000-1000-8000-00805f9b34fb",
                    ["write", "write-without-response"],
                )
            ]

    client = SimpleNamespace(services=[FakeService()])
    dump = ble_strip._iter_gatt(client)
    if dump[0]["short_uuid"] != "ffd5":
        raise AssertionError("GATT dump did not preserve the service UUID")
    found = ble_strip._write_characteristic(dump, ble_strip.TRIONES)
    if found != "0000ffd9-0000-1000-8000-00805f9b34fb":
        raise AssertionError("GATT dump write characteristic lookup failed")


class FakeCharacteristic:
    def __init__(self, uuid: str, properties: list[str]) -> None:
        self.uuid = uuid
        self.properties = properties
        self.handle = 5


class FakeService:
    def __init__(self, uuid: str, characteristics: list[FakeCharacteristic]) -> None:
        self.uuid = uuid
        self.characteristics = characteristics


class FakeBleakClient:
    instances: list["FakeBleakClient"] = []

    def __init__(self, address: str, timeout: float = 15.0, **kwargs) -> None:
        self.address = address
        self.timeout = timeout
        self.writes: list[tuple[str, bytes, bool | None]] = []
        self.connected = False
        self.disconnected = False
        self.services = [
            FakeService(
                "0000ffd5-0000-1000-8000-00805f9b34fb",
                [
                    FakeCharacteristic(
                        "0000ffd9-0000-1000-8000-00805f9b34fb",
                        ["write", "write-without-response"],
                    )
                ],
            )
        ]
        FakeBleakClient.instances.append(self)

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.disconnected = True

    async def write_gatt_char(self, uuid: str, data: bytes, response=None) -> None:
        self.writes.append((str(uuid), bytes(data), response))


def install_fake_bleak() -> None:
    package = types.ModuleType("bleak")
    package.BleakClient = FakeBleakClient
    package.BleakScanner = object
    sys.modules["bleak"] = package
    ble_strip.bleak_available = lambda: True  # type: ignore[assignment]


def test_settings_normalise() -> None:
    from rgbapp.settings import Settings

    settings = Settings(
        ble_strip_sync=1,
        ble_strip_address="  AA:BB:CC:DD:EE:FF  ",
        ble_strip_name="  Strip  ",
        ble_strip_protocol="bogus",
    )
    if not settings.ble_strip_sync:
        raise AssertionError("BLE sync flag was not normalized")
    if settings.ble_strip_address != "AA:BB:CC:DD:EE:FF":
        raise AssertionError("BLE address was not trimmed")
    if settings.ble_strip_name != "Strip":
        raise AssertionError("BLE name was not trimmed")
    if settings.ble_strip_protocol != "auto":
        raise AssertionError("invalid BLE protocol was not corrected")


def test_sync_round_trip() -> None:
    install_fake_bleak()
    FakeBleakClient.instances.clear()
    settings = SimpleNamespace(
        ble_strip_sync=True,
        ble_strip_address="AA:BB:CC:DD:EE:FF",
        ble_strip_name="Test Strip",
        ble_strip_protocol="auto",
    )
    sync = ble_strip.BleStripSync(settings)
    sync.start()
    try:
        deadline = time.monotonic() + 4.0
        while not FakeBleakClient.instances and time.monotonic() < deadline:
            sync.request_sync((10, 20, 30))
            time.sleep(0.03)
        if not FakeBleakClient.instances:
            raise AssertionError("BLE worker did not connect")
        sync.request_sync((200, 100, 50))
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            client = FakeBleakClient.instances[0]
            if any(data == ble_strip.triones_color_frame((200, 100, 50)) for _, data, _ in client.writes):
                break
            time.sleep(0.03)
        client = FakeBleakClient.instances[0]
        if not any(data == ble_strip.triones_power_frame(True) for _, data, _ in client.writes):
            raise AssertionError(f"power-on frame was not sent: {client.writes}")
        if not any(
            data == ble_strip.triones_color_frame((200, 100, 50))
            for _, data, _ in client.writes
        ):
            raise AssertionError(f"latest colour was not sent: {client.writes}")
        status = sync.status()
        if status["state"] != "connected" or status["protocol"] != ble_strip.TRIONES:
            raise AssertionError(f"unexpected status: {status}")
    finally:
        sync.stop()
    if not FakeBleakClient.instances[0].disconnected:
        raise AssertionError("BLE worker did not disconnect on shutdown")


def test_sync_disabled() -> None:
    install_fake_bleak()
    FakeBleakClient.instances.clear()
    settings = SimpleNamespace(
        ble_strip_sync=False,
        ble_strip_address="AA:BB:CC:DD:EE:FF",
        ble_strip_name="Test Strip",
        ble_strip_protocol="auto",
    )
    sync = ble_strip.BleStripSync(settings)
    sync.request_sync((1, 2, 3))
    if sync._pending is not None:
        raise AssertionError("disabled sync should ignore colours")


def test_sync_zone_average() -> None:
    settings = SimpleNamespace(
        ble_strip_sync=True,
        ble_strip_address="AA:BB:CC:DD:EE:FF",
        ble_strip_name="Test Strip",
        ble_strip_protocol="auto",
    )
    sync = ble_strip.BleStripSync(settings)
    sync.request_sync((0, 0, 0), [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
    if sync._pending != (85, 85, 85):
        raise AssertionError(f"zone average was not queued: {sync._pending}")


def main() -> int:
    test_uuid_helpers()
    test_detection_by_name()
    test_detection_by_gatt()
    test_triones_frames()
    test_elk_frames()
    test_color_helpers()
    test_write_characteristic_lookup()
    test_fake_service_objects()
    test_settings_normalise()
    test_sync_round_trip()
    test_sync_disabled()
    test_sync_zone_average()
    print("Bluetooth LED-strip protocol checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
