"""Offline checks for the direct DualShock 4 lightbar bridge."""

from __future__ import annotations

import sys
import threading
import time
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


def test_hid_instance_id_and_virtual_label() -> None:
    virtual_path = (
        r"\\?\HID#VID_054C&PID_05C4&REV_0100#2&BE03103&2&0000"
        r"#{4d1e55b2-f16f-11cf-88cb-001111000030}"
    )
    expected_id = r"HID\VID_054C&PID_05C4&REV_0100\2&BE03103&2&0000"
    assert direct_rgb._hid_instance_id(virtual_path) == expected_id
    assert direct_rgb._hid_instance_id("HID: " + virtual_path) == expected_id
    assert direct_rgb._hid_instance_id("bt-path") == ""
    assert direct_rgb.is_vigem_virtual_path(b"") is False

    if direct_rgb._hid is None:
        return
    original = direct_rgb._hid.enumerate
    original_check = direct_rgb._is_vigem_instance
    direct_rgb._VIGEM_CACHE.clear()
    direct_rgb._is_vigem_instance = lambda instance_id: (
        "PID_05C4" in instance_id.upper()
        and "REV_0100" in instance_id.upper()
    )

    def fake_enumerate(vendor_id: int):
        assert vendor_id == direct_rgb.SONY_VENDOR_ID
        return [
            {
                "product_id": 0x09CC,
                "usage_page": 1,
                "usage": 5,
                "bus_type": 2,
                "path": (
                    b"\\\\?\\HID#VID_054C&PID_09CC&REV_0100#"
                    b"bt-instance#{4d1e55b2-f16f-11cf-88cb-001111000030}"
                ),
            },
            {
                "product_id": 0x05C4,
                "usage_page": 1,
                "usage": 5,
                "bus_type": 1,
                "path": virtual_path.encode("ascii"),
            },
        ]

    direct_rgb._hid.enumerate = fake_enumerate
    try:
        devices = direct_rgb.enumerate_devices()
    finally:
        direct_rgb._hid.enumerate = original
        direct_rgb._is_vigem_instance = original_check
        direct_rgb._VIGEM_CACHE.clear()
    by_virtual = {device.virtual: device for device in devices}
    assert set(by_virtual) == {False, True}
    assert by_virtual[False].name == "DualShock 4 v2 (Bluetooth)"
    assert by_virtual[True].name == "DualShock 4 (virtual)"
    assert by_virtual[True].as_dict()["virtual"] is True
    assert by_virtual[False].as_dict()["virtual"] is False


def test_virtual_check_is_not_cached_when_device_absent() -> None:
    virtual_path = (
        r"\\?\HID#VID_054C&PID_05C4&REV_0100#2&BE03103&2&0000"
        r"#{4d1e55b2-f16f-11cf-88cb-001111000030}"
    )
    original = direct_rgb._is_vigem_instance
    direct_rgb._VIGEM_CACHE.clear()
    direct_rgb._is_vigem_instance = lambda instance_id: None
    try:
        assert direct_rgb.is_vigem_virtual_path(virtual_path) is False
        assert direct_rgb._VIGEM_CACHE == {}
        direct_rgb._is_vigem_instance = lambda instance_id: True
        assert direct_rgb.is_vigem_virtual_path(virtual_path) is True
        assert direct_rgb._VIGEM_CACHE
    finally:
        direct_rgb._is_vigem_instance = original
        direct_rgb._VIGEM_CACHE.clear()


def test_static_frame_keepalive_decision() -> None:
    sync = direct_rgb.DirectRGBSync(Settings())
    color = (10, 20, 30)
    assert sync._should_write(None, None, 100.0, 0.0) is False
    assert sync._should_write(color, None, 100.0, 99.98) is False
    assert sync._should_write(color, (1, 2, 3), 100.0, 99.9) is True
    # Unchanged frame: no write until the keepalive interval has elapsed.
    assert sync._should_write(color, color, 100.0, 99.95) is False
    assert sync._should_write(color, color, 100.2, 100.0) is True


def test_keepalive_reasserts_static_colour() -> None:
    settings = Settings()
    sync = direct_rgb.DirectRGBSync(settings)

    class RecordingWriter:
        def __init__(self) -> None:
            self.device = direct_rgb.DirectRGBDevice(
                key="ds4-bt",
                name="DualShock 4 v2 (Bluetooth)",
                transport="Bluetooth",
                vendor_id=0x054C,
                product_id=0x09CC,
                path=b"bt",
            )
            self.reports: list[bytes] = []
            self.last_error = ""

        def write(self, report: bytes) -> bool:
            self.reports.append(report)
            return True

        def close(self) -> None:
            pass

    writer = RecordingWriter()
    sync._writers = {writer.device.key: writer}
    sync._devices = [writer.device]
    sync._pending = (10, 20, 30)
    sync._last_sent = (10, 20, 30)
    sync._last_write = time.monotonic() - 1.0
    sync._rescan = False
    sync._scan = lambda: None  # type: ignore[method-assign]
    sync._thread = threading.Thread(target=sync._run, daemon=True)
    sync._thread.start()
    try:
        deadline = time.monotonic() + 2.0
        while len(writer.reports) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        sync.stop()
    assert len(writer.reports) >= 3, "static lightbar colour was not re-asserted"
    expected = direct_rgb.ds4_report((10, 20, 30), "Bluetooth")
    assert all(report == expected for report in writer.reports)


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
    assert settings.schema == 9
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
    test_hid_instance_id_and_virtual_label()
    test_virtual_check_is_not_cached_when_device_absent()
    test_static_frame_keepalive_decision()
    test_keepalive_reasserts_static_colour()
    test_brightness_scaling()
    test_settings_defaults()
    test_status_and_refresh()
    test_write_status_only_lists_succeeded_writers()
    print("Direct controller bridge checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
