"""Offline regression checks for generic per-device colour calibration."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp.ble_strip import BleStripSync  # noqa: E402
from rgbapp.device_calibration import (  # noqa: E402
    CALIBRATION_WIZARD_STEPS,
    DeviceCalibration,
    apply_device_calibration,
    apply_wizard_answer,
    calibrate_colours_for_device,
    calibrate_for_device,
    get_device_calibration,
    is_device_calibration_active,
    set_device_calibration,
)
from rgbapp.direct_rgb import DirectRGBSync, _scale_brightness  # noqa: E402
from rgbapp.keyboard import KeyboardController  # noqa: E402
from rgbapp.openrgb_sync import OpenRGBSync  # noqa: E402
from rgbapp.settings import Settings  # noqa: E402


def test_profile_math_and_identity() -> None:
    neutral = DeviceCalibration()
    assert neutral.is_neutral()
    assert neutral.is_identity()
    assert apply_device_calibration((24, 160, 88), neutral) == (24, 160, 88)

    disabled = DeviceCalibration(enabled=False, red_gain=40, green_gain=50)
    assert disabled.is_identity()
    assert apply_device_calibration((200, 100, 50), disabled) == (200, 100, 50)

    warm = DeviceCalibration(red_gain=100, green_gain=60, blue_gain=50)
    assert apply_device_calibration((200, 200, 200), warm) == (200, 120, 100)

    dark_gamma = DeviceCalibration(gamma=200)
    r, g, b = apply_device_calibration((128, 128, 128), dark_gamma)
    assert 60 <= r <= 68 and r == g == b, (r, g, b)


def test_settings_persistence_and_pruning() -> None:
    settings = Settings()
    assert settings.schema == 9
    assert settings.device_calibrations == {}

    set_device_calibration(
        settings,
        "bluetooth:aa:bb:cc:dd:ee:ff",
        DeviceCalibration(red_gain=100, green_gain=70, blue_gain=60, gamma=120),
    )
    assert is_device_calibration_active(settings, "bluetooth:aa:bb:cc:dd:ee:ff")
    assert not is_device_calibration_active(settings, "keyboard:built-in")

    round_trip = Settings.from_dict(settings.to_dict())
    prof = get_device_calibration(round_trip, "bluetooth:aa:bb:cc:dd:ee:ff")
    assert prof.green_gain == 70 and prof.blue_gain == 60 and prof.gamma == 120

    # Resetting back to neutral prunes the entry from settings.
    set_device_calibration(settings, "bluetooth:aa:bb:cc:dd:ee:ff", DeviceCalibration())
    assert "bluetooth:aa:bb:cc:dd:ee:ff" not in settings.device_calibrations


def test_per_device_isolation_across_outputs() -> None:
    settings = Settings(
        ble_strip_sync=True,
        ble_strip_address="AA:BB:CC:DD:EE:FF",
    )
    if hasattr(settings, "keyboard_color_calibration"):
        settings.keyboard_color_calibration = False
    if hasattr(settings, "ble_strip_color_calibration"):
        settings.ble_strip_color_calibration = False

    # Configure different calibrations for keyboard, DS4, OpenRGB device, and BLE strip.
    set_device_calibration(
        settings,
        "keyboard:built-in",
        DeviceCalibration(red_gain=80, green_gain=100, blue_gain=90),
    )
    set_device_calibration(
        settings,
        "bluetooth:aa:bb:cc:dd:ee:ff",
        DeviceCalibration(red_gain=100, green_gain=50, blue_gain=40),
    )
    set_device_calibration(
        settings,
        "openrgb:gpu:0",
        DeviceCalibration(red_gain=100, green_gain=100, blue_gain=50),
    )
    set_device_calibration(
        settings,
        "controller:ds4-1",
        DeviceCalibration(red_gain=100, green_gain=75, blue_gain=100),
    )

    kb_calls: list[tuple[int, int, int]] = []

    class FakeWMI:
        available = True
        detail = ""

        def set_colour(self, r: int, g: int, b: int) -> bool:
            kb_calls.append((r, g, b))
            return True

    controller = KeyboardController.__new__(KeyboardController)
    controller.settings = settings
    controller._lock = threading.RLock()
    controller._mode = "wmi"
    controller.wmi = FakeWMI()
    controller.direct = None
    controller.cli = type("FakeCLI", (), {"available": False})()
    controller.info = type("FakeInfo", (), {"keyboard_type": "single"})()
    controller._last_rgb = None
    controller._last_error = ""
    controller._test_color = None
    controller._test_until = 0.0

    assert controller.apply(200, 200, 200)
    assert kb_calls[-1] == (160, 200, 180)

    strip = BleStripSync(settings)
    strip.request_sync((200, 200, 200))
    assert strip._pending == (200, 100, 80)

    # OpenRGB calibration per device identifier
    assert calibrate_for_device((200, 200, 200), settings, "openrgb:gpu:0") == (200, 200, 100)
    assert calibrate_for_device((200, 200, 200), settings, "openrgb:ram:1") == (200, 200, 200)
    assert calibrate_colours_for_device(
        [(200, 200, 200), (100, 100, 100)], settings, "openrgb:gpu:0"
    ) == [(200, 200, 100), (100, 100, 50)]

    # DS4 direct calibration
    ds4_cal = calibrate_for_device((200, 200, 200), settings, "controller:ds4-1")
    assert ds4_cal == (200, 150, 200)
    assert _scale_brightness(ds4_cal, 100) == (200, 150, 200)

    # OpenRGB flash_device smoke check (queueing without server)
    rgb_sync = OpenRGBSync(settings)
    rgb_sync.flash_device("gpu:0", (200, 200, 200), seconds=2.0)
    assert rgb_sync._test_frame is not None and rgb_sync._test_frame[0] == "gpu:0"
    rgb_sync.clear_flash()
    assert rgb_sync._test_frame is None

    # DirectRGBSync clear_flash smoke check
    direct_sync = DirectRGBSync(settings)
    direct_sync.flash((0, 255, 64), seconds=2.0)
    assert direct_sync._test_color == (0, 255, 64)
    direct_sync.clear_flash()
    assert direct_sync._test_color is None


def test_guided_wizard_steps() -> None:
    assert len(CALIBRATION_WIZARD_STEPS) == 4
    base = DeviceCalibration()

    # Step 1: White looks blueish -> blue & green curbed
    p1 = apply_wizard_answer(base, "white", "blueish", strength=1.0)
    assert p1.blue_gain < p1.green_gain < p1.red_gain == 100, p1

    # Step 2: Yellow still looks green -> green curbed further
    p2 = apply_wizard_answer(p1, "yellow", "green", strength=1.0)
    assert p2.green_gain < p1.green_gain, (p1, p2)

    # Step 3: Forest green looks teal -> blue lowered and hue shifted warmer
    p3 = apply_wizard_answer(p2, "forest", "teal", strength=1.0)
    assert p3.blue_gain < p2.blue_gain and p3.hue_shift < 0, (p2, p3)

    # Step 4: Violet looks pink -> red lowered and hue shifted toward blue
    p4 = apply_wizard_answer(p3, "violet", "pink", strength=1.0)
    assert p4.red_gain < p3.red_gain and p4.hue_shift < p3.hue_shift, (p3, p4)

    # Subtle vs Strong strength ordering
    subtle = apply_wizard_answer(base, "white", "blueish", strength=0.65)
    strong = apply_wizard_answer(base, "white", "blueish", strength=1.35)
    assert strong.blue_gain < p1.blue_gain < subtle.blue_gain, (subtle, p1, strong)


def main() -> int:
    test_profile_math_and_identity()
    test_settings_persistence_and_pruning()
    test_per_device_isolation_across_outputs()
    test_guided_wizard_steps()
    print("Per-device calibration checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
