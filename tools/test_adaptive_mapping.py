"""Offline checks that Adaptive maps band dominance to the right colour family."""

from __future__ import annotations

import colorsys
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp.effects import EffectEngine
from rgbapp.settings import Settings


def hue_of(color: tuple[int, int, int]) -> float:
    h, _s, _v = colorsys.rgb_to_hsv(*(channel / 255.0 for channel in color))
    return h * 360.0


def render(
    engine: EffectEngine,
    bass: float,
    mid: float,
    high: float,
    centroid: float,
    beat_age: float = 99.0,
) -> tuple[int, int, int]:
    fake = SimpleNamespace(
        level=0.7,
        bass=bass,
        mid=mid,
        high=high,
        centroid=centroid,
        onset_strength=0.0,
        onset_serial=0,
        onset_band="",
        beat_age=beat_age,
        beat_strength=2.0 if beat_age < 0.12 else 0.0,
    )
    ctx = SimpleNamespace(base=(0, 0, 0), speed=1.0)
    color = (0, 0, 0)
    for index in range(120):
        color = engine._render_adaptive(index / 30.0, ctx, fake, 0.7, bass, mid, high, centroid)
    return color


def white_hold_check() -> None:
    """White must stay alive for the high-frequency passage, not a fixed click."""
    settings = Settings()
    engine = EffectEngine(None, settings, None, None, None)
    ctx = SimpleNamespace(base=(0, 0, 0), speed=1.0)
    fake = SimpleNamespace(
        level=0.8,
        bass=0.20,
        mid=0.10,
        high=0.80,
        centroid=0.80,
        onset_strength=1.2,
        onset_serial=1,
        onset_band="high",
        onset_age=0.0,
        beat_age=99.0,
        beat_strength=0.0,
    )
    first = engine._render_adaptive(0.0, ctx, fake, 0.8, 0.20, 0.10, 0.80, 0.80)
    held = engine._render_adaptive(0.20, ctx, fake, 0.8, 0.20, 0.10, 0.80, 0.80)
    if first != (255, 255, 255) or held != (255, 255, 255):
        raise AssertionError(f"white did not persist through the high passage: {first}, {held}")

    # High-frequency content has stopped; the white effect must release.
    fake.high = 0.02
    fake.onset_age = 99.0
    after = engine._render_adaptive(0.60, ctx, fake, 0.8, 0.80, 0.10, 0.02, 0.30)
    if after == (255, 255, 255):
        raise AssertionError("white stayed on after the high-frequency passage ended")
    print("white hold checks passed")


def main() -> int:
    settings = Settings()
    engine = EffectEngine(None, settings, None, None, None)

    bass_colour = render(engine, 0.92, 0.10, 0.02, 0.20)
    mid_colour = render(engine, 0.10, 0.90, 0.05, 0.50)
    high_colour = render(engine, 0.05, 0.10, 0.90, 0.80)
    high_mid_colour = render(engine, 0.10, 0.30, 0.55, 0.50)
    kick_colour = render(engine, 0.10, 0.20, 0.90, 0.70, beat_age=0.0)

    print("bass-dominant :", bass_colour, "hue", round(hue_of(bass_colour), 1))
    print("mid-dominant  :", mid_colour, "hue", round(hue_of(mid_colour), 1))
    print("high-dominant :", high_colour, "hue", round(hue_of(high_colour), 1))
    print("high-mid      :", high_mid_colour, "hue", round(hue_of(high_mid_colour), 1))
    print("kick accent   :", kick_colour, "hue", round(hue_of(kick_colour), 1))

    if not hue_of(bass_colour) < 40.0:
        raise AssertionError("bass should be red/orange")
    if not 70.0 <= hue_of(mid_colour) <= 170.0:
        raise AssertionError("mids should be green/cyan")
    if not 190.0 <= hue_of(high_colour) <= 340.0:
        raise AssertionError("strong highs should be blue/violet/pink")
    if not 190.0 <= hue_of(high_mid_colour) <= 290.0:
        raise AssertionError("moderate highs should be blue/violet")
    if not hue_of(kick_colour) < 30.0:
        raise AssertionError("a detected kick should force red/orange")

    white_hold_check()
    print("adaptive colour mapping checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
