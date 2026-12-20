"""Offline checks for the CLEVO 3-zone SetKBLED payload encoder."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp.effects import EffectEngine  # noqa: E402
from rgbapp.hooks import IdleMonitor, _LASTINPUTINFO  # noqa: E402
from rgbapp.keyboard import KeyboardController, WMIKeyboard, resolve_zone_count  # noqa: E402
from rgbapp.settings import Settings  # noqa: E402


def check(zone: int, colour: tuple[int, int, int], expected: int) -> None:
    actual = WMIKeyboard._pack(zone, colour)
    if actual != expected:
        raise AssertionError(
            f"zone 0x{zone:02X} {colour}: expected 0x{expected:08X}, "
            f"got 0x{actual:08X}"
        )


def check_layout(requested: str, hardware: str, wmi: bool, expected: int) -> None:
    actual = resolve_zone_count(requested, hardware, wmi)
    if actual != expected:
        raise AssertionError(
            f"layout {requested}/{hardware}/wmi={wmi}: expected {expected}, got {actual}"
        )


def check_regressions() -> None:
    # 1. apply() -> apply_zones() -> apply(same_rgb) must not skip sending solid.
    calls: list[tuple[str, object]] = []

    class FakeWMI:
        available = True
        detail = ""

        def set_colour(self, r: int, g: int, b: int) -> bool:
            calls.append(("solid", (r, g, b)))
            return True

        def set_colours(self, colours) -> bool:
            calls.append(("zones", [tuple(c) for c in colours]))
            return True

    controller = KeyboardController.__new__(KeyboardController)
    import threading
    controller._lock = threading.RLock()
    controller._mode = "wmi"
    controller.wmi = FakeWMI()
    controller.direct = None
    controller.cli = type("FakeCLI", (), {"available": False})()
    controller.info = type("FakeInfo", (), {"keyboard_type": "triple"})()
    controller._last_rgb = None
    controller._last_error = ""

    assert controller.apply(255, 0, 0)
    assert controller.apply_zones([(255, 0, 0), (0, 255, 0), (0, 0, 255)])
    assert controller.apply(255, 0, 0)
    assert [c[0] for c in calls] == ["solid", "zones", "solid"], f"stale cache skipped write: {calls}"

    # 2. EffectEngine._push() must not skip solid frame equal to prior zone average.
    settings = Settings()
    engine = EffectEngine(controller, settings, None, None, None)
    engine._push((85, 85, 85), [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
    before = len(calls)
    engine._push((85, 85, 85), None)
    assert len(calls) == before + 1 and calls[-1] == ("solid", (85, 85, 85)), (
        f"EffectEngine skipped zone->solid transition: {calls}"
    )

    # 3. Malformed screen_monitor must not discard sibling settings.
    loaded = Settings.from_dict({"screen_monitor": "invalid", "brightness": 42})
    assert loaded.screen_monitor == 1 and loaded.brightness == 42, loaded

    # 4. IdleMonitor handles >24.9 day signed DWORD and 49.7 day rollover.
    import ctypes
    mon = IdleMonitor.__new__(IdleMonitor)
    mon._last = _LASTINPUTINFO()
    mon._last.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    mon._last.dwTime = 0xFFFFFF00
    mon._user32 = type("U32", (), {"GetLastInputInfo": lambda _self, _ptr: 1})()
    mon._kernel32 = type("K32", (), {"GetTickCount": lambda _self: 0x00000100})()
    assert abs(mon.idle_seconds() - 0.512) < 1e-6, mon.idle_seconds()
    mon._last.dwTime = 0x90000000
    mon._kernel32 = type("K32", (), {"GetTickCount": lambda _self: 0x90000200})()
    assert abs(mon.idle_seconds() - 0.512) < 1e-6, mon.idle_seconds()


def main() -> int:
    check_layout("auto", "single", False, 1)
    check_layout("auto", "single", True, 1)
    check_layout("auto", "triple", False, 3)
    check_layout("auto", "unknown", False, 1)
    check_layout("auto", "unknown", True, 3)
    check_layout("single", "triple", True, 1)
    check_layout("triple", "single", False, 3)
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
    check_regressions()
    print("3-zone SetKBLED payload checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
