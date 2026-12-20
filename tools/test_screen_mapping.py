"""Offline regression checks for Screen Sync colour selection."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp.screen import (
    ScreenEngine,
    _dark_monochrome_colour,
    _dominant_color,
    _nearest_keyboard_colour,
)


def assert_rgb(actual: tuple[int, int, int], expected: tuple[int, int, int], label: str) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected}, got {actual}")


def main() -> int:
    # The exact class of orange frame that used to become yellow.
    assert_rgb(_nearest_keyboard_colour((232, 119, 0)), (255, 96, 0), "orange frame")
    assert_rgb(_nearest_keyboard_colour((255, 140, 0)), (255, 96, 0), "orange #ff8c00")
    assert_rgb(_nearest_keyboard_colour((255, 96, 0)), (255, 96, 0), "orange preset")
    assert_rgb(_nearest_keyboard_colour((255, 168, 0)), (255, 96, 0), "amber-orange")
    assert_rgb(_nearest_keyboard_colour((255, 196, 0)), (255, 196, 0), "wheat/gold")
    assert_rgb(_nearest_keyboard_colour((255, 200, 0)), (255, 196, 0), "gold highlight")
    assert_rgb(_nearest_keyboard_colour((255, 224, 0)), (255, 224, 0), "yellow")
    assert_rgb(_nearest_keyboard_colour((85, 107, 47)), (85, 107, 47), "olive")
    assert_rgb(_nearest_keyboard_colour((255, 32, 128)), (255, 32, 128), "hot pink")
    assert_rgb(_nearest_keyboard_colour((255, 255, 255)), (255, 255, 255), "white")
    assert_rgb(_nearest_keyboard_colour((36, 36, 36)), (36, 36, 36), "dim white")

    brown = _nearest_keyboard_colour((139, 69, 19))
    if brown == (255, 96, 0):
        raise AssertionError(f"brown became full orange: {brown}")
    if not (brown[0] > brown[1] > brown[2] and brown[1] < 90):
        raise AssertionError(f"brown is not a dim orange: {brown}")

    # A full orange frame must choose orange, not gold.
    frame = np.full((120, 160, 3), (232, 119, 0), dtype=np.uint8)
    dominant = _dominant_color(frame)
    assert_rgb(dominant, (232, 119, 0), "orange dominant")
    assert_rgb(_nearest_keyboard_colour(dominant), (255, 96, 0), "orange screen result")

    # A tiny logo must not beat a colourless/white frame.
    tiny = np.full((120, 160, 3), 245, dtype=np.uint8)
    tiny[0:4, 0:4] = (255, 32, 128)
    tiny_result = _dominant_color(tiny)
    assert_rgb(tiny_result, (255, 255, 255), "tiny logo rejection")

    # The live capture is roughly 160x90.  A real orange area must still win
    # while a small pink logo is ignored at that sampling density.
    scene = np.full((90, 160, 3), 245, dtype=np.uint8)
    scene[28:62, 44:118] = (232, 119, 0)
    scene[0:4, 0:4] = (255, 32, 128)
    assert_rgb(_dominant_color(scene), (232, 119, 0), "160x90 orange scene")

    # Dark-scene rule: a completely black frame turns the LEDs off instead of
    # the old dim-white fallback.  The sample path must bypass the normal
    # 75-100% scale and the old <4 floor.
    engine = ScreenEngine()
    black = np.zeros((90, 160, 3), dtype=np.uint8)
    assert_rgb(_dark_monochrome_colour(black), (0, 0, 0), "black monochrome helper")
    assert_rgb(engine._sample(black)[0], (0, 0, 0), "complete blackout")

    # A mostly black frame with tiny white subtitles is a level-1 white scene,
    # matching the Mr Robot screenshot.
    subtitle = black.copy()
    subtitle[70:72, 20:130] = 255
    assert_rgb(_dark_monochrome_colour(subtitle), (64, 64, 64), "subtitle helper")
    assert_rgb(engine._sample(subtitle)[0], (64, 64, 64), "subtitle level 1")

    # More white area raises the white level, but a 5% white patch in a 95%
    # black frame is still level 2.
    white_patch = black.copy()
    white_patch[40:49, 20:100] = 255
    assert_rgb(engine._sample(white_patch)[0], (128, 128, 128), "white level 2")

    # A real coloured subject in an otherwise black frame is not monochrome
    # and must keep the normal prominent-colour path.
    coloured = black.copy()
    coloured[40:49, 20:100] = (232, 119, 0)
    if _dark_monochrome_colour(coloured) is not None:
        raise AssertionError("coloured subject was treated as black/white")
    assert_rgb(engine._sample(coloured)[0], (255, 96, 0), "coloured dark scene")

    # Dark stormy ship / grey-blue and warm-brown scenes must never collapse
    # into Olive (85, 107, 47).
    olive = (85, 107, 47)
    for label, rgb in (
        ("stormy grey-blue", (58, 72, 82)),
        ("dark teal-grey", (50, 70, 68)),
        ("foggy warm-grey", (105, 98, 84)),
        ("misty sepia", (110, 92, 68)),
        ("sunlit ochre", (120, 105, 70)),
        ("muted grey-green", (75, 98, 70)),
    ):
        snapped = _nearest_keyboard_colour(rgb)
        if snapped == olive:
            raise AssertionError(f"{label} {rgb} falsely mapped to Olive")

    storm = np.full((90, 160, 3), (48, 58, 66), dtype=np.uint8)
    storm[:45, :] = (78, 86, 92)
    storm[50:80, 50:110] = (34, 40, 44)
    storm_result = engine._sample(storm)[0]
    if storm_result == olive:
        raise AssertionError(f"stormy ship frame falsely mapped to Olive: {storm_result}")
    if storm_result[2] <= storm_result[0]:
        raise AssertionError(f"stormy ship frame lost cool blue tint: {storm_result}")

    sepia = np.full((90, 160, 3), (108, 92, 68), dtype=np.uint8)
    sepia[:35, :] = (165, 148, 120)
    sepia[60:, :] = (72, 60, 44)
    sepia_result = engine._sample(sepia)[0]
    if sepia_result == olive:
        raise AssertionError(f"warm-brown frame falsely mapped to Olive: {sepia_result}")
    if not (sepia_result[0] >= sepia_result[1] > sepia_result[2]):
        raise AssertionError(f"warm-brown frame lost warm balance: {sepia_result}")

    # A genuine olive subject in a bright room must still select Olive.
    jacket = np.full((90, 160, 3), 240, dtype=np.uint8)
    jacket[25:80, 50:110] = (88, 104, 52)
    assert_rgb(engine._sample(jacket)[0], olive, "genuine olive jacket")

    # Forest / matrix green desktop UI (e.g. Windows Start Menu + browser bar)
    # on a white page with small bright blue app/taskbar icons must stay
    # green instead of letting the small blue icons hijack Screen Sync.
    rng = np.random.default_rng(7)
    green_ui = np.full((90, 160, 3), (255, 255, 255), dtype=np.uint8)
    green_ui[0:8, :] = (26, 52, 36)
    green_ui[1:4, 48:78] = (46, 175, 118)
    noise = rng.integers(-6, 7, size=(74, 64, 3))
    green_ui[8:82, 48:112] = np.clip(
        np.array((30, 110, 62), dtype=np.int16) + noise, 0, 255
    ).astype(np.uint8)
    green_ui[22:26, 54:58] = (0, 130, 235)
    green_ui[22:26, 64:68] = (24, 90, 210)
    green_ui[36:40, 74:78] = (0, 120, 215)
    green_ui[84:88, 58:62] = (0, 165, 255)
    green_ui[84:88, 70:74] = (20, 150, 245)
    green_result = engine._sample(green_ui)[0]
    if not (green_result[1] > green_result[2] and green_result[1] > green_result[0]):
        raise AssertionError(f"forest-green UI falsely mapped away from green: {green_result}")

    # Muted forest green (~12%+ of screen) with <2% bright blue icons must
    # also stay green.
    muted_ui = green_ui.copy()
    muted_ui[8:82, 48:112] = (46, 92, 66)
    muted_result = engine._sample(muted_ui)[0]
    if not (muted_result[1] > muted_result[2] and muted_result[1] > muted_result[0]):
        raise AssertionError(f"muted-green UI falsely mapped away from green: {muted_result}")

    print("screen mapping checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
