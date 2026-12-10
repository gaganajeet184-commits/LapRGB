"""Offline checks for the CLEVO 3-zone SetKBLED payload encoder."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp.keyboard import WMIKeyboard  # noqa: E402


def check(zone: int, colour: tuple[int, int, int], expected: int) -> None:
    actual = WMIKeyboard._pack(zone, colour)
    if actual != expected:
        raise AssertionError(
            f"zone 0x{zone:02X} {colour}: expected 0x{expected:08X}, "
            f"got 0x{actual:08X}"
        )


def main() -> int:
    # Layout is (zone << 24) | (blue << 16) | (red << 8) | green.
    check(0xF0, (255, 0, 0), 0xF000FF00)
    check(0xF0, (0, 255, 0), 0xF00000FF)
    check(0xF0, (0, 0, 255), 0xF0FF0000)
    check(0xF1, (0x12, 0x34, 0x56), 0xF1561234)
    check(0xF2, (255, 255, 255), 0xF2FFFFFF)
    # Values are clamped, not allowed to wrap into another zone's byte.
    check(0xF0, (300, -1, 260), 0xF0FFFF00)
    if WMIKeyboard.ZONE_CODES != (0xF0, 0xF1, 0xF2):
        raise AssertionError(f"unexpected zone codes: {WMIKeyboard.ZONE_CODES}")
    print("3-zone SetKBLED payload checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
