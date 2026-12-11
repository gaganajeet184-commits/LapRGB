"""System tray icon and menu."""

from __future__ import annotations

import threading
import time
from typing import Callable

from PIL import Image, ImageDraw

from .constants import APP_NAME, SUPPORT_QR_NAME, SUPPORT_URL, TRAY_ICON_ID, ZONE_EDITION, resource_path
from .log import get_logger

log = get_logger("tray")


def _support_available() -> bool:
    return bool(SUPPORT_URL) or resource_path(SUPPORT_QR_NAME).exists()

try:
    import pystray
    from pystray import Menu, MenuItem

    PYSTRAY_AVAILABLE = True
except Exception as exc:  # pragma: no cover - optional dependency
    pystray = None
    Menu = MenuItem = None
    PYSTRAY_AVAILABLE = False
    log.warning("pystray unavailable: %s", exc)


def make_icon(color: tuple[int, int, int] = (0, 120, 255), size: int = 64) -> Image.Image:
    """Draw a small keyboard icon with the current accent colour."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    r, g, b = color
    # Rounded dark panel.
    draw.rounded_rectangle((3, 12, size - 3, size - 12), radius=10, fill=(18, 22, 30, 255))
    draw.rounded_rectangle((3, 12, size - 3, size - 12), radius=10, outline=(60, 70, 90, 255), width=2)
    # Key grid.
    key_w, key_h = 7, 7
    gap = 2
    start_x = 10
    start_y = 20
    for row in range(3):
        for col in range(5):
            x = start_x + col * (key_w + gap)
            y = start_y + row * (key_h + gap)
            if x + key_w > size - 8:
                continue
            shade = (r, g, b) if row == 1 and col == 2 else (max(30, r // 3), max(34, g // 3), max(44, b // 3))
            draw.rounded_rectangle((x, y, x + key_w, y + key_h), radius=2, fill=(*shade, 255))
    # Space bar.
    draw.rounded_rectangle((14, 48, size - 14, 52), radius=2, fill=(r, g, b, 255))
    return img


class TrayIcon:
    def __init__(self, dispatch: Callable[[str, object], None]) -> None:
        self._dispatch = dispatch
        self._icon = None
        self._thread: threading.Thread | None = None
        self._last_icon_update = 0.0
        self._last_color = (0, 120, 255)
        self._last_icon_color = self._last_color
        self._title = APP_NAME

    @property
    def available(self) -> bool:
        return PYSTRAY_AVAILABLE

    def start(self) -> bool:
        if not PYSTRAY_AVAILABLE:
            return False
        if self._icon is not None:
            return True
        try:
            self._icon = pystray.Icon(
                TRAY_ICON_ID,
                make_icon(self._last_color, 32),
                APP_NAME,
                menu=self._build_menu(),
            )
            self._thread = threading.Thread(target=self._run, name="TrayIcon", daemon=True)
            self._thread.start()
            return True
        except Exception:
            log.exception("Failed to start tray icon")
            self._icon = None
            return False

    def _run(self) -> None:
        log.info("Tray thread started (id=%s)", threading.get_ident())
        try:
            self._icon.run()
        except Exception:
            log.exception("Tray icon crashed")

    def stop(self) -> None:
        icon = self._icon
        self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None

    def set_color(self, color: tuple[int, int, int], force: bool = False) -> None:
        if not self._icon:
            return
        now = time.perf_counter()
        # The tray icon is a status hint, not a 30 FPS preview.  Replacing a
        # pystray icon creates a new HICON and a new 32x32 image; doing that
        # twice a second for hours was pointless allocation churn.  Quantising
        # the colour plus a two-second throttle keeps the icon useful without
        # leaking GDI/Pillow objects or stealing CPU from the lighting engine.
        quantised = tuple(
            max(0, min(255, (int(channel) // 32) * 32 + 16)) for channel in color
        )
        if not force and quantised == self._last_icon_color:
            return
        if not force and now - self._last_icon_update < 2.0:
            return
        self._last_color = color
        self._last_icon_color = quantised
        self._last_icon_update = now
        try:
            self._icon.icon = make_icon(quantised, 32)
        except Exception:
            pass

    def set_title(self, text: str) -> None:
        self._title = text
        if self._icon:
            try:
                self._icon.title = text[:120]
            except Exception:
                pass

    # ------------------------------------------------------------------
    def _build_menu(self):
        def item(label, action, payload=None, default=False):
            def callback(icon, menu_item):
                try:
                    self._dispatch(action, payload)
                except Exception:
                    log.exception("Tray action failed: %s", action)

            return MenuItem(label, callback, default=default)

        def solid(label, rgb):
            return item(label, "solid", rgb)

        effect_items = [
            item("Breathe", "effect", "breathe"),
            item("Colour Transform", "effect", "colourtransform"),
            item("Heartbeat", "effect", "heartbeat"),
            item("Fire", "effect", "fire"),
            item("Ocean", "effect", "ocean"),
            item("Aurora", "effect", "aurora"),
            item("Police", "effect", "police"),
            item("Party", "effect", "party"),
        ]
        if ZONE_EDITION:
            effect_items += [
                Menu.SEPARATOR,
                item("3-Zone Rainbow", "effect", "zone_rainbow"),
                item("3-Zone Wave", "effect", "zone_wave"),
                item("3-Zone Aurora", "effect", "zone_aurora"),
                item("3-Zone Ocean", "effect", "zone_ocean"),
            ]
        effects = Menu(*effect_items)
        colours = Menu(
            solid("Red", (255, 0, 0)),
            solid("Green", (0, 255, 64)),
            solid("Blue", (0, 0, 255)),
            solid("White", (255, 255, 255)),
            solid("Sakura Pink", (255, 110, 168)),
            solid("Warm White", (255, 214, 170)),
            solid("Electric Blue", (0, 120, 255)),
        )
        control_items = [MenuItem("Solid Colour", colours)]
        if ZONE_EDITION:
            control_items.append(item("3-Zone Colours", "zones"))
        control_items += [
            MenuItem("Effects", effects),
            item("Audio Sync", "audio"),
            item("Screen Sync", "screen"),
        ]
        tail_items = [
            item("Stop (keep colour)", "stop"),
            item("Power Off", "power_off"),
            Menu.SEPARATOR,
        ]
        if _support_available():
            tail_items.append(item("Support LapRGB", "support"))
        tail_items.append(item("Exit", "exit"))
        return Menu(
            item(f"Open {APP_NAME}", "show", None, default=True),
            Menu.SEPARATOR,
            *control_items,
            Menu.SEPARATOR,
            *tail_items,
        )
