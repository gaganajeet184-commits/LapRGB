"""Match the keyboard colour to the Windows wallpaper or theme colour.

The helper is deliberately lightweight.  It reads a few small HKCU registry
values and, only when the wallpaper or accent colour actually changed, samples
a 160x90 thumbnail with Pillow.  A single cached ``ThemeColour`` is reused for
every other call, so the UI poll loop can check it cheaply.
"""

from __future__ import annotations

import colorsys
import os
import threading
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from .log import get_logger
from .screen import _nearest_keyboard_colour

try:  # Windows-only; guarded so the module can still be imported in tests elsewhere.
    import winreg
except ImportError:  # pragma: no cover - non-Windows
    winreg = None  # type: ignore[assignment]

log = get_logger("theme_colour")

_DESKTOP_KEY = r"Control Panel\Desktop"
_WALLPAPERS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Wallpapers"
_DWM_KEY = r"Software\Microsoft\Windows\DWM"
_ACCENT_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent"
_COLOURS_KEY = r"Control Panel\Colors"

#: Resolution used when sampling a wallpaper thumbnail.  Matching Screen Sync's
#: 160x90 sample keeps the area thresholds in ``_dominant_color`` meaningful.
SAMPLE_WIDTH = 160
SAMPLE_HEIGHT = 90

#: How often the UI checks for a new slideshow wallpaper while follow mode is on.
POLL_SECONDS = 15.0

DEFAULT_RGB: tuple[int, int, int] = (0, 120, 255)

SOURCE_WALLPAPER = "wallpaper"
SOURCE_BACKGROUND = "background"
SOURCE_ACCENT = "accent"
SOURCE_DEFAULT = "default"

_SOURCE_LABELS = {
    SOURCE_WALLPAPER: "Wallpaper",
    SOURCE_BACKGROUND: "Desktop background",
    SOURCE_ACCENT: "Windows accent colour",
    SOURCE_DEFAULT: "Default colour",
}


@dataclass(frozen=True)
class ThemeColour:
    """One resolved wallpaper/theme colour."""

    rgb: tuple[int, int, int]
    source: str
    signature: str

    @property
    def label(self) -> str:
        return _SOURCE_LABELS.get(self.source, "Theme colour")

    @property
    def hex(self) -> str:
        return "#{:02X}{:02X}{:02X}".format(*self.rgb)


@dataclass(frozen=True)
class _ThemeInfo:
    paths: tuple[str, ...]
    accent: tuple[int, int, int] | None
    background: tuple[int, int, int] | None
    auto_accent: Any
    signature: str


def _read_registry(key_path: str, name: str) -> Any:
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return value
    except OSError:
        return None


def _write_registry_dword(key_path: str, name: str, value: int) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(value))
        return True
    except OSError as exc:
        log.info("Could not write %s\\%s: %s", key_path, name, exc)
        return False


def _file_stamp(path: str) -> str:
    try:
        info = os.stat(path)
    except OSError:
        return f"{path}|-"
    return f"{path}|{info.st_mtime_ns}|{info.st_size}"


def _parse_accent(value: Any) -> tuple[int, int, int] | None:
    """Turn ``ColorizationColor`` (0xAARRGGBB) into an RGB triple."""
    try:
        dword = int(value) & 0xFFFFFFFF
    except (TypeError, ValueError):
        return None
    rgb = ((dword >> 16) & 0xFF, (dword >> 8) & 0xFF, dword & 0xFF)
    if max(rgb) == 0:
        return None
    return rgb


def _parse_accent_palette(value: Any) -> tuple[int, int, int] | None:
    """Read the base accent colour from Explorer's 32-byte AccentPalette.

    Windows stores eight RGBA entries: Light3, Light2, Light1, **Accent**,
    Dark1, Dark2, Dark3 and one unused slot.  The fourth entry (bytes 12..14)
    is the real system accent shown by Windows controls, whereas DWM's
    `ColorizationColor` can stay on a stale/desaturated title-bar value.
    """
    if not isinstance(value, (bytes, bytearray, list, tuple)):
        return None
    try:
        raw = bytes(value)
    except (TypeError, ValueError):
        return None
    if len(raw) < 15:
        return None
    rgb = (raw[12], raw[13], raw[14])
    if max(rgb) == 0:
        return None
    return rgb


def _parse_triplet(value: Any) -> tuple[int, int, int] | None:
    """Parse the ``Colors\\Background`` value such as ``"25 40 80"``."""
    if not isinstance(value, str):
        return None
    parts = value.replace(",", " ").split()
    if len(parts) != 3:
        return None
    try:
        red, green, blue = (max(0, min(255, int(round(float(p))))) for p in parts)
    except ValueError:
        return None
    return (red, green, blue)


def _is_neutral(rgb: tuple[int, int, int]) -> bool:
    """Return True for greys, near-blacks and washed-out low-chroma tints."""
    maximum = max(rgb)
    minimum = min(rgb)
    if maximum <= 28:
        return True
    return (maximum - minimum) / maximum < 0.34


def _is_accent_colour(rgb: tuple[int, int, int]) -> bool:
    """Accept a real Windows accent, including intentionally soft accents.

    Wallpaper pixels need stronger chroma to be a useful LED match.  Windows'
    AccentPalette is already the user's/system-selected theme colour, so don't
    reject a muted blue or pastel accent just because it is not vivid.
    """
    return max(rgb) > 28 and max(rgb) - min(rgb) > 16


def _vivid(
    rgb: tuple[int, int, int],
    *,
    min_saturation: float = 0.6,
    min_value: float = 0.68,
    min_source_saturation: float = 0.25,
) -> tuple[int, int, int]:
    """Lift a dull chromatic colour to an LED-friendly saturation/brightness.

    Greys, near-blacks and washed-out tints (under 34% saturation) are
    returned unchanged so a monochrome or pastel wallpaper stays neutral
    instead of inventing a colour that does not match the Windows theme.
    Pass a lower ``min_source_saturation`` when lifting a trusted system
    accent colour (such as Windows' own soft steel-blue AccentPalette).
    """
    if max(rgb) <= 28:
        return rgb
    red, green, blue = (channel / 255.0 for channel in rgb)
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    if saturation < min_source_saturation:
        return rgb
    saturation = max(saturation, min_saturation)
    value = max(value, min_value)
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return (
        int(round(red * 255)),
        int(round(green * 255)),
        int(round(blue * 255)),
    )


def _read_theme_info() -> _ThemeInfo:
    desktop_wallpaper = _read_registry(_DESKTOP_KEY, "WallPaper")
    current_wallpaper = _read_registry(_WALLPAPERS_KEY, "CurrentWallpaperPath")
    paths: list[str] = []
    for value in (current_wallpaper, desktop_wallpaper):
        if not isinstance(value, str):
            continue
        path = os.path.expandvars(value.strip().strip('"'))
        if path and path not in paths:
            paths.append(path)

    accent_palette_value = _read_registry(_ACCENT_KEY, "AccentPalette")
    accent_menu_value = _read_registry(_ACCENT_KEY, "AccentColorMenu")
    colorization_value = _read_registry(_DWM_KEY, "ColorizationColor")
    background_value = _read_registry(_COLOURS_KEY, "Background")
    auto_accent = _read_registry(_DESKTOP_KEY, "AutoColorization")

    # Explorer's AccentPalette is the authoritative system accent.  DWM's
    # ColorizationColor is only a fallback because it can remain on a stale
    # title-bar shade after the user or Windows changes the accent.
    accent = _parse_accent_palette(accent_palette_value)
    if accent is None:
        for value in (accent_menu_value, colorization_value):
            parsed = _parse_accent(value)
            if parsed is None:
                continue
            if accent is None or (not _is_neutral(parsed) and _is_neutral(accent)):
                accent = parsed
            if not _is_neutral(accent):
                break

    stamps = [_file_stamp(path) for path in paths]
    stamps.append(f"accent={accent!r}")
    stamps.append(f"background={background_value!r}")
    stamps.append(f"auto={auto_accent!r}")
    return _ThemeInfo(
        paths=tuple(paths),
        accent=accent,
        background=_parse_triplet(background_value),
        auto_accent=auto_accent,
        signature="||".join(stamps),
    )


def sample_wallpaper_colour(path: str) -> tuple[int, int, int] | None:
    """Return an LED-friendly colour for a wallpaper image, or ``None``."""
    try:
        from PIL import Image
        from .screen import _dominant_color
    except Exception:
        return None
    try:
        with Image.open(path) as image:
            # JPEGs can decode at a reduced DCT scale, which makes thumbnailing
            # a 4K wallpaper almost instant.
            try:
                image.draft("RGB", (SAMPLE_WIDTH * 2, SAMPLE_HEIGHT * 2))
            except Exception:
                pass
            frame = image.convert("RGB").resize(
                (SAMPLE_WIDTH, SAMPLE_HEIGHT), Image.Resampling.BOX
            )
            pixels = np.asarray(frame, dtype=np.uint8)
    except Exception as exc:
        log.debug("Could not read wallpaper %s: %s", path, exc)
        return None
    if pixels.size == 0:
        return None
    # Wallpapers are static, so a dark shaded pixel from the winning hue bin
    # should still become a clean LED colour (the red car must stay Red rather
    # than a dim brick tone).  Screen Sync keeps the sampled brightness because
    # a dark movie scene should stay dim; a wallpaper has no such scene.
    sampled = _dominant_color(pixels)
    colour = _nearest_keyboard_colour(
        _vivid(sampled, min_saturation=0.5, min_value=0.62)
    )
    return tuple(int(max(0, min(255, channel))) for channel in colour)  # type: ignore[return-value]


def _resolve_theme_colour(info: _ThemeInfo) -> ThemeColour:
    # When Windows is set to an automatic accent, Explorer's AccentPalette is
    # the system's own wallpaper/theme match.  Use that exact theme decision
    # first—without even opening or decoding the wallpaper image—so the
    # keyboard always matches Windows' theme across slideshows with minimal
    # CPU/RAM overhead.
    accent_rgb: tuple[int, int, int] | None = None
    if info.accent is not None:
        if _is_accent_colour(info.accent):
            accent_rgb = tuple(
                _nearest_keyboard_colour(
                    _vivid(
                        info.accent,
                        min_saturation=0.55,
                        min_value=0.72,
                        min_source_saturation=0.14,
                    )
                )
            )  # type: ignore[assignment]
            if int(info.auto_accent or 0) == 1:
                return ThemeColour(accent_rgb, SOURCE_ACCENT, info.signature)
        else:
            accent_rgb = tuple(info.accent)  # type: ignore[assignment]

    neutral_wallpaper: ThemeColour | None = None
    for path in info.paths:
        rgb = sample_wallpaper_colour(path)
        if rgb is None:
            continue
        if not _is_neutral(rgb):
            return ThemeColour(tuple(rgb), SOURCE_WALLPAPER, info.signature)  # type: ignore[arg-type]
        if neutral_wallpaper is None:
            neutral_wallpaper = ThemeColour(tuple(rgb), SOURCE_WALLPAPER, info.signature)  # type: ignore[arg-type]
        # The first readable image is the current wallpaper.  If it is genuinely
        # black/white the other path (the transcoded copy) is the same picture.
        break

    # With automatic accent disabled (or neutral), a chromatic solid desktop
    # background or non-neutral accent colour comes next.
    if info.background is not None and not _is_neutral(info.background):
        return ThemeColour(
            tuple(_nearest_keyboard_colour(_vivid(info.background))),  # type: ignore[arg-type]
            SOURCE_BACKGROUND,
            info.signature,
        )

    if accent_rgb is not None and _is_accent_colour(accent_rgb):
        return ThemeColour(accent_rgb, SOURCE_ACCENT, info.signature)

    if neutral_wallpaper is not None:
        return neutral_wallpaper
    if info.background is not None:
        return ThemeColour(info.background, SOURCE_BACKGROUND, info.signature)
    if accent_rgb is not None:
        return ThemeColour(accent_rgb, SOURCE_ACCENT, info.signature)
    return ThemeColour(DEFAULT_RGB, SOURCE_DEFAULT, info.signature)


_cache_lock = threading.Lock()
_cache: ThemeColour | None = None
_cache_signature = ""


def detect_theme_colour(*, force: bool = False) -> ThemeColour:
    """Return the current wallpaper/theme colour, re-sampling only on change."""
    global _cache, _cache_signature
    info = _read_theme_info()
    with _cache_lock:
        if not force and _cache is not None and info.signature == _cache_signature:
            return _cache
    result = _resolve_theme_colour(info)
    with _cache_lock:
        _cache = result
        _cache_signature = info.signature
    return result


def reset_cache() -> None:
    """Forget the cached colour (used by tests and forced refreshes)."""
    global _cache, _cache_signature
    with _cache_lock:
        _cache = None
        _cache_signature = ""


def _notify_theme_changed() -> None:
    """Ask Windows to reload theme/accent colours after a registry change."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        send = ctypes.windll.user32.SendMessageTimeoutW
        send.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPCWSTR,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        send.restype = ctypes.c_size_t
        result = ctypes.c_size_t()
        send(
            0xFFFF,  # HWND_BROADCAST
            0x001A,  # WM_SETTINGCHANGE
            0,
            "ImmersiveColorSet",
            0x0002,  # SMTO_ABORTIFHUNG
            1000,
            ctypes.byref(result),
        )
    except Exception:
        log.debug("Could not broadcast the Windows theme change", exc_info=True)


def _accent_registry_stamp() -> tuple[Any, Any, Any]:
    """Return raw accent-related registry values so changes can be detected."""
    return (
        _read_registry(_ACCENT_KEY, "AccentPalette"),
        _read_registry(_ACCENT_KEY, "AccentColorMenu"),
        _read_registry(_DWM_KEY, "ColorizationColor"),
    )


def _wait_for_accent_refresh(previous: Any, timeout: float = 0.4) -> None:
    """Give Windows a moment to recalculate the accent palette."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.05)
        if _accent_registry_stamp() != previous:
            return


def enable_auto_accent_colour() -> bool:
    """Turn on Windows' "Accent colour → Automatic" setting.

    Windows stores this per-user as ``AutoColorization = 1`` under
    ``HKCU\\Control Panel\\Desktop``.  Someone who previously picked a fixed
    accent colour would otherwise keep a Windows theme accent that does not
    match their wallpaper (or the keyboard).  Returns ``True`` when automatic
    accent colour is on afterwards.
    """
    current = _read_registry(_DESKTOP_KEY, "AutoColorization")
    try:
        if current is not None and int(current) == 1:
            return True
    except (TypeError, ValueError):
        pass
    if not _write_registry_dword(_DESKTOP_KEY, "AutoColorization", 1):
        return False
    previous_accent = _accent_registry_stamp()
    reset_cache()
    _notify_theme_changed()
    # The accent colour is recalculated asynchronously by DWM.  Waiting very
    # briefly means an immediate accent-colour fallback read is not stale.
    _wait_for_accent_refresh(previous_accent)
    reset_cache()
    return True
