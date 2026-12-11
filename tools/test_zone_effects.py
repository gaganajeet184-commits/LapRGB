"""Offline regression checks for the 3-zone effect engine.

Run:
    python tools/test_zone_effects.py

The test selects the runtime 3-zone layout before importing the UI/effects, so
it does not touch the single-zone data folder or any real keyboard hardware.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

os.environ.setdefault(
    "LAPRGB_DATA_DIR", str(Path(tempfile.gettempdir()) / "laprgb-zone-tests")
)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rgbapp.constants as constants  # noqa: E402

constants.ZONE_EDITION = True

from rgbapp.effects import EffectEngine, ZONE_EFFECT_FUNCS, average_color  # noqa: E402
from rgbapp.screen import ScreenEngine  # noqa: E402
from rgbapp.settings import Settings  # noqa: E402


def assert_rgb(actual, expected, label: str) -> None:
    if tuple(actual) != tuple(expected):
        raise AssertionError(f"{label}: expected {expected}, got {actual}")


def base_engine() -> EffectEngine:
    settings = Settings()
    settings.typing_mode = "off"  # Keep the test deterministic.
    settings.brightness = 100
    settings.speed = 100
    engine = EffectEngine(None, settings, None, None, None)
    return engine


def test_steady_zones() -> None:
    engine = base_engine()
    engine.settings.zone_colors = [[255, 0, 0], [0, 255, 64], [0, 0, 255]]
    engine._mode = "zones"
    color, zones = engine._render(time.perf_counter())
    assert constants.ZONE_EDITION
    if zones is None or len(zones) != 3:
        raise AssertionError(f"expected three zones, got {zones}")
    assert_rgb(zones[0], (255, 0, 0), "left zone")
    assert_rgb(zones[1], (0, 255, 64), "centre zone")
    assert_rgb(zones[2], (0, 0, 255), "right zone")
    assert_rgb(color, average_color(zones), "average preview colour")


def test_zone_effects() -> None:
    engine = base_engine()
    engine._mode = "effect"
    engine._effect_id = "zone_rainbow"
    color, zones = engine._render(time.perf_counter())
    if not zones or len(set(zones)) < 2:
        raise AssertionError(f"zone rainbow should create distinct zones: {zones}")
    assert_rgb(color, average_color(zones), "rainbow average")

    for effect_id in ZONE_EFFECT_FUNCS:
        engine._effect_id = effect_id
        _color, effect_zones = engine._render(time.perf_counter())
        if not effect_zones or len(effect_zones) != 3:
            raise AssertionError(f"{effect_id} did not render three zones")
        for index, zone in enumerate(effect_zones):
            if len(zone) != 3 or any(channel < 0 or channel > 255 for channel in zone):
                raise AssertionError(f"{effect_id} zone {index} is invalid: {zone}")


def test_audio_wave_travels_left_to_right() -> None:
    engine = base_engine()
    audio = SimpleNamespace(
        level=0.6,
        bass=0.5,
        mid=0.5,
        high=0.5,
        centroid=0.5,
        beat_age=99.0,
        silence=False,
        silence_seconds=0.0,
    )
    ctx = SimpleNamespace(brightness=1.0, speed=1.0)
    # Per-band colour is constant in this test; only the travelling wave
    # changes which zone is brightest.
    engine.settings.zone_colors = [[0, 0, 0]] * 3
    _color, zones_left = engine._render_audio_zones(0.30, ctx, audio)
    _color, zones_mid = engine._render_audio_zones(1.20, ctx, audio)
    _color, zones_right = engine._render_audio_zones(2.10, ctx, audio)
    strongest = [
        max(range(3), key=lambda i: sum(zones[i]))
        for zones in (zones_left, zones_mid, zones_right)
    ]
    if strongest != [0, 1, 2]:
        raise AssertionError(f"expected left -> centre -> right wave, got {strongest}")


def test_screen_zone_passthrough() -> None:
    engine = base_engine()
    engine.controller = SimpleNamespace(
        info=SimpleNamespace(keyboard_type="triple"),
        supports_zones=True,
        last_error="",
    )
    engine.screen = SimpleNamespace(
        snapshot=lambda: SimpleNamespace(
            color=(20, 40, 60),
            zones=[(255, 0, 0), (0, 255, 0), (0, 0, 255)],
        )
    )
    engine.settings.screen_mode = "zones"
    engine._mode = "screen"
    _color, zones = engine._render(time.perf_counter())
    if zones != [(255, 0, 0), (0, 255, 0), (0, 0, 255)]:
        raise AssertionError(f"screen zones were not passed through: {zones}")


class FakeKeyboard:
    def __init__(self) -> None:
        self.info = SimpleNamespace(keyboard_type="triple")
        self.supports_zones = True
        self.last_error = ""
        self.zone_calls = []
        self.colour_calls = []
        self.power_calls = []

    def apply_zones(self, zones):
        self.zone_calls.append([tuple(zone) for zone in zones])
        return True

    def apply(self, r, g, b):
        self.colour_calls.append((r, g, b))
        return True

    def power(self, on):
        self.power_calls.append(bool(on))
        return True


def test_push_dedup_and_external_sync() -> None:
    settings = Settings()
    settings.typing_mode = "off"
    keyboard = FakeKeyboard()
    engine = EffectEngine(keyboard, settings, None, None, None)
    external = []
    engine.set_external_sync(lambda color, zones: external.append((color, zones)))
    zones = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    engine._push((85, 85, 85), zones)
    engine._push((85, 85, 85), zones)
    if len(keyboard.zone_calls) != 1:
        raise AssertionError("identical zone frames should be deduplicated")
    if len(external) != 2:
        raise AssertionError("external sync should see every rendered frame")
    engine._push((85, 0, 0), [(255, 0, 0)] * 3)
    if len(keyboard.zone_calls) != 2:
        raise AssertionError("changed zones should be sent")
    if keyboard.colour_calls:
        raise AssertionError("3-zone hardware must not use the averaged single path")


def test_screen_clears_stale_zones() -> None:
    engine = ScreenEngine()
    engine._zones = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    engine._apply_smoothing((0, 0, 0), [], 0.0)
    if engine.snapshot().zones:
        raise AssertionError("a dark or single-zone frame left stale zone colours")


def test_power_off_resets_send_cache() -> None:
    settings = Settings()
    keyboard = FakeKeyboard()
    engine = EffectEngine(keyboard, settings, None, None, None)
    engine._last_sent = (1, 2, 3)
    engine._last_zones = ((1, 2, 3),) * 3
    engine.power_off()
    if engine._last_sent != (-1, -1, -1) or engine._last_zones is not None:
        raise AssertionError("power-off did not invalidate the duplicate-frame cache")
    if not keyboard.power_calls or keyboard.power_calls[-1] is not False:
        raise AssertionError("power-off did not reach the keyboard")


def test_screen_third_mapping() -> None:
    engine = ScreenEngine()
    engine._mode = "zones"
    engine._colour_mode = "exact"
    engine._saturation = 1.0
    engine._scale = 1.0
    pixels = np.zeros((30, 60, 3), dtype=np.uint8)
    pixels[:, :20] = (240, 10, 10)
    pixels[:, 20:40] = (10, 240, 10)
    pixels[:, 40:] = (10, 10, 240)
    color, zones, _luma = engine._sample(pixels)
    if zones != [(240, 10, 10), (10, 240, 10), (10, 10, 240)]:
        raise AssertionError(f"screen thirds mapped incorrectly: {zones}")
    if color != average_color(zones):
        raise AssertionError(f"screen average is wrong: {color}")


def main() -> int:
    test_steady_zones()
    test_zone_effects()
    test_audio_wave_travels_left_to_right()
    test_screen_zone_passthrough()
    test_screen_clears_stale_zones()
    test_screen_third_mapping()
    test_power_off_resets_send_cache()
    test_push_dedup_and_external_sync()
    print("3-zone effect checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
