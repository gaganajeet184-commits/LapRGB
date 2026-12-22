"""Offline checks for wallpaper/theme colour matching."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rgbapp.theme_colour as theme  # noqa: E402
from rgbapp.settings import Settings  # noqa: E402
from rgbapp.theme_colour import (  # noqa: E402
    DEFAULT_RGB,
    SOURCE_ACCENT,
    SOURCE_BACKGROUND,
    SOURCE_DEFAULT,
    SOURCE_WALLPAPER,
    detect_theme_colour,
    enable_auto_accent_colour,
    reset_cache,
    sample_wallpaper_colour,
)


def _info(
    *,
    paths: tuple[str, ...] = (),
    accent: tuple[int, int, int] | None = None,
    background: tuple[int, int, int] | None = None,
    signature: str = "sig",
    auto: int = 1,
) -> theme._ThemeInfo:
    return theme._ThemeInfo(
        paths=paths,
        accent=accent,
        background=background,
        auto_accent=auto,
        signature=signature,
    )


def test_parse_registry_values() -> None:
    assert theme._parse_accent(0xC4D3434D) == (211, 67, 77)
    assert theme._parse_accent(0) is None
    assert theme._parse_accent("bad") is None
    assert theme._parse_triplet("25 40 80") == (25, 40, 80)
    assert theme._parse_triplet("1, 2, 3") == (1, 2, 3)
    assert theme._parse_triplet("nope") is None
    assert theme._is_neutral((255, 255, 255))
    assert theme._is_neutral((10, 10, 12))
    assert not theme._is_neutral((255, 0, 0))
    # Grey stays grey; a dark accent is lifted so it is visible on LEDs.
    assert theme._vivid((128, 128, 128)) == (128, 128, 128)
    assert max(theme._vivid((25, 40, 80))) >= 120


def test_wallpaper_sampling_prefers_colour() -> None:
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="theme-test-") as folder:
        path = Path(folder) / "wallpaper.png"
        image = Image.new("RGB", (320, 180), (200, 24, 24))
        for x in range(300, 320):
            for y in range(0, 20):
                image.putpixel((x, y), (0, 0, 255))
        image.save(path)
        assert sample_wallpaper_colour(str(path)) == (255, 0, 0)

        green = Image.new("RGB", (320, 180), (250, 250, 250))
        for x in range(0, 160):
            for y in range(180):
                green.putpixel((x, y), (20, 180, 70))
        green.save(path)
        assert sample_wallpaper_colour(str(path)) == (0, 255, 64)

        assert sample_wallpaper_colour(str(Path(folder) / "missing.png")) is None


def test_resolution_priority() -> None:
    with mock.patch.object(
        theme, "sample_wallpaper_colour", side_effect=lambda path: (255, 0, 0)
    ):
        result = theme._resolve_theme_colour(
            _info(paths=("wp",), accent=(20, 40, 200), background=(25, 40, 80))
        )
    assert result.source == SOURCE_WALLPAPER
    assert result.rgb == (255, 0, 0)

    # A black-and-white wallpaper is neutral: the Windows accent supplies the
    # colour instead, and is cleaned up for the LEDs.
    with mock.patch.object(theme, "sample_wallpaper_colour", return_value=(255, 255, 255)):
        result = theme._resolve_theme_colour(
            _info(paths=("wp",), accent=(211, 67, 77), background=(0, 0, 0))
        )
    assert result.source == SOURCE_ACCENT
    assert result.rgb == (255, 32, 72)

    # With no readable picture, a chromatic solid desktop background wins.
    with mock.patch.object(theme, "sample_wallpaper_colour", return_value=None):
        result = theme._resolve_theme_colour(
            _info(paths=("missing",), accent=(211, 67, 77), background=(20, 40, 200))
        )
    assert result.source == SOURCE_BACKGROUND
    assert result.rgb == (0, 0, 255)

    # Nothing readable at all: neutral wallpaper, then accent, then default.
    with mock.patch.object(theme, "sample_wallpaper_colour", return_value=None):
        neutral = theme._resolve_theme_colour(_info(accent=(120, 120, 120)))
        assert neutral.source == SOURCE_ACCENT
        assert neutral.rgb == (120, 120, 120)
        fallback = theme._resolve_theme_colour(_info())
        assert fallback.source == SOURCE_DEFAULT
        assert fallback.rgb == DEFAULT_RGB


def test_detect_cache_and_signature_change() -> None:
    reset_cache()
    calls: list[str] = []

    def fake_sample(path: str) -> tuple[int, int, int]:
        calls.append(path)
        return (0, 255, 64) if path == "wp1" else (0, 0, 255)

    infos = [
        _info(paths=("wp1",), signature="one"),
        _info(paths=("wp2",), signature="two"),
    ]
    try:
        with mock.patch.object(
            theme, "_read_theme_info", side_effect=lambda: infos[0]
        ), mock.patch.object(theme, "sample_wallpaper_colour", side_effect=fake_sample):
            first = detect_theme_colour()
            second = detect_theme_colour()
            assert first is second
            assert calls == ["wp1"]

        with mock.patch.object(
            theme, "_read_theme_info", side_effect=lambda: infos[1]
        ), mock.patch.object(theme, "sample_wallpaper_colour", side_effect=fake_sample):
            third = detect_theme_colour()
            assert third.rgb == (0, 0, 255)
            assert calls == ["wp1", "wp2"]
            detect_theme_colour(force=True)
            assert calls == ["wp1", "wp2", "wp2"]
    finally:
        reset_cache()


def test_enable_auto_accent_colour() -> None:
    writes: list[tuple[str, str, int]] = []
    notices: list[bool] = []
    waits: list[bool] = []

    def fake_write(key: str, name: str, value: int) -> bool:
        writes.append((key, name, value))
        return True

    def fake_wait(previous, timeout: float = 0.4) -> None:
        waits.append(True)

    with mock.patch.object(
        theme, "_read_registry", return_value=0
    ), mock.patch.object(
        theme, "_write_registry_dword", side_effect=fake_write
    ), mock.patch.object(
        theme, "_notify_theme_changed", side_effect=lambda: notices.append(True)
    ), mock.patch.object(theme, "_wait_for_accent_refresh", side_effect=fake_wait):
        assert enable_auto_accent_colour() is True
    assert writes == [(r"Control Panel\Desktop", "AutoColorization", 1)]
    assert notices == [True] and waits == [True]

    # Already automatic: nothing to write, broadcast or wait for.
    writes.clear()
    notices.clear()
    waits.clear()
    with mock.patch.object(
        theme, "_read_registry", return_value=1
    ), mock.patch.object(
        theme, "_write_registry_dword", side_effect=fake_write
    ), mock.patch.object(
        theme, "_notify_theme_changed", side_effect=lambda: notices.append(True)
    ), mock.patch.object(theme, "_wait_for_accent_refresh", side_effect=fake_wait):
        assert enable_auto_accent_colour() is True
    assert writes == [] and notices == [] and waits == []

    # A failed write is reported instead of pretending it worked.
    with mock.patch.object(
        theme, "_read_registry", return_value=0
    ), mock.patch.object(theme, "_write_registry_dword", return_value=False):
        assert enable_auto_accent_colour() is False


def test_settings_wallpaper_follow() -> None:
    settings = Settings()
    assert settings.schema == 9
    assert settings.wallpaper_follow is False

    round_trip = Settings.from_dict({**settings.to_dict(), "wallpaper_follow": True})
    assert round_trip.wallpaper_follow is True

    legacy = Settings.from_dict({"solid_color": [10, 20, 30]})
    assert legacy.wallpaper_follow is False
    assert legacy.solid_color == [10, 20, 30]
    assert Settings(wallpaper_follow="yes").wallpaper_follow is True


def main() -> int:
    test_parse_registry_values()
    test_wallpaper_sampling_prefers_colour()
    test_resolution_priority()
    test_detect_cache_and_signature_change()
    test_enable_auto_accent_colour()
    test_settings_wallpaper_follow()
    print("Wallpaper/theme colour checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
