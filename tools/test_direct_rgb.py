"""Offline checks for the direct DualShock 4 lightbar bridge."""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rgbapp import direct_rgb  # noqa: E402
from rgbapp.settings import Settings  # noqa: E402


def test_reports() -> None:
    usb = direct_rgb.ds4_report((12, 34, 56), "USB")
    assert len(usb) == direct_rgb.DS4_USB_REPORT_LENGTH
    assert usb[0] == 0x05
    assert usb[1] == 0x02
    assert usb[6:9] == bytes((12, 34, 56))

    bt = direct_rgb.ds4_report((12, 34, 56), "Bluetooth")
    assert len(bt) == direct_rgb.DS4_BT_REPORT_LENGTH
    assert bt[0] == 0x11
    assert bt[1] == 0xC0
    assert bt[3] == 0x02
    assert bt[8:11] == bytes((12, 34, 56))
    expected = zlib.crc32(b"\xa2" + bt[:74]) & 0xFFFFFFFF
    assert bt[74:78] == expected.to_bytes(4, "little")


def test_average() -> None:
    assert direct_rgb._average_zones((10, 20, 30), None) == (10, 20, 30)
    assert direct_rgb._average_zones(
        (255, 255, 255), [(0, 0, 0), (30, 60, 90), (60, 120, 180)]
    ) == (30, 60, 90)


def test_enumeration_filter() -> None:
    if direct_rgb._hid is None:
        return
    original = direct_rgb._hid.enumerate

    def fake_enumerate(vendor_id: int):
        assert vendor_id == direct_rgb.SONY_VENDOR_ID
        return [
            {
                "product_id": 0x09CC,
                "usage_page": 1,
                "usage": 5,
                "bus_type": 2,
                "path": b"bt-path",
            },
            {
                "product_id": 0x05C4,
                "usage_page": 1,
                "usage": 5,
                "bus_type": 1,
                "path": b"usb-path",
            },
            {
                "product_id": 0x09CC,
                "usage_page": 0x0C,
                "usage": 1,
                "bus_type": 2,
                "path": b"audio-collection",
            },
            {
                "product_id": 0x1234,
                "usage_page": 1,
                "usage": 5,
                "bus_type": 1,
                "path": b"other-device",
            },
        ]

    direct_rgb._hid.enumerate = fake_enumerate
    try:
        devices = direct_rgb.enumerate_devices()
    finally:
        direct_rgb._hid.enumerate = original
    assert [device.transport for device in devices] == ["Bluetooth", "USB"]
    assert len({device.key for device in devices}) == 2


def test_brightness_scaling() -> None:
    assert direct_rgb._scale_brightness((100, 200, 255), 100) == (100, 200, 255)
    assert direct_rgb._scale_brightness((100, 200, 255), 50) == (50, 100, 128)
    assert direct_rgb._scale_brightness((100, 200, 255), 0) == (0, 0, 0)
    assert direct_rgb._scale_brightness((100, 200, 255), 999) == (100, 200, 255)
    assert direct_rgb._scale_brightness((10, 20, 30), "bad") == (10, 20, 30)


def test_settings_defaults() -> None:
    settings = Settings()
    assert "colourwave" in settings.tray_effects
    assert settings.direct_rgb_sync is True
    assert settings.direct_rgb_brightness == 100
    assert settings.schema == 7
    settings.tray_effects = ["colourwave", "not-an-effect", "breathe", "breathe"]
    settings.direct_rgb_brightness = 250
    settings.openrgb_disabled_devices = ["Fan::1", "Fan::1", "  ", "Strip::2"]
    settings.normalise()
    assert settings.tray_effects == ["colourwave", "breathe"]
    assert settings.direct_rgb_brightness == 100
    assert settings.openrgb_disabled_devices == ["Fan::1", "Strip::2"]


def test_status_and_refresh() -> None:
    settings = Settings()
    sync = direct_rgb.DirectRGBSync(settings)
    status = sync.status()
    assert status["brightness"] == 100
    sync._last_sent = (1, 2, 3)
    sync.refresh()
    assert sync._last_sent is None
    assert sync._rescan is True
    sync._last_sent = (4, 5, 6)
    sync._rescan = False
    sync.repaint()
    assert sync._last_sent is None
    assert sync._rescan is False

    settings.direct_rgb_sync = False
    if sync.status()["devices"]:
        raise AssertionError("disabled controller sync must not expose stale devices")


def test_write_status_only_lists_succeeded_writers() -> None:
    settings = Settings()
    sync = direct_rgb.DirectRGBSync(settings)

    class FakeWriter:
        def __init__(self, key: str, name: str, ok: bool, err: str = "") -> None:
            self.device = direct_rgb.DirectRGBDevice(
                key=key,
                name=name,
                transport="USB",
                vendor_id=0x054C,
                product_id=0x05C4,
                path=key.encode("ascii"),
            )
            self._ok = ok
            self.last_error = err

        def write(self, _report: bytes) -> bool:
            return self._ok

    w1 = FakeWriter("ds4-1", "DS4-One", False, "write failed")
    w2 = FakeWriter("ds4-2", "DS4-Two", True, "")
    sync._writers = {"ds4-1": w1, "ds4-2": w2}
    sync._write((10, 20, 30))
    status = sync.status()
    assert status["state"] == "syncing", status
    assert "DS4-Two" in status["detail"] and "DS4-One" not in status["detail"], status
    assert "ds4-1" not in sync._writers and "ds4-2" in sync._writers


def main() -> int:
    test_reports()
    test_average()
    test_enumeration_filter()
    test_brightness_scaling()
    test_settings_defaults()
    test_status_and_refresh()
    test_write_status_only_lists_succeeded_writers()
    print("Direct controller bridge checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
