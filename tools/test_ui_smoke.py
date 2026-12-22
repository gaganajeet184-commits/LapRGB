"""Offline UI construction smoke test for both runtime layouts.

Run with the desired layout selected:

    python tools\\test_ui_smoke.py
    set LAPRGB_TEST_LAYOUT=triple && python tools\\test_ui_smoke.py

The test builds the real Tk window with a temporary data folder, visits every
page, checks layout-specific controls, and exits without starting the tray,
hardware polling, audio capture, or screen capture.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_DATA = tempfile.TemporaryDirectory(prefix="laprgb-ui-smoke-")
os.environ["LAPRGB_DATA_DIR"] = _DATA.name

import tkinter as tk  # noqa: E402

import rgbapp.constants as constants  # noqa: E402
from rgbapp.audio import AudioEngine  # noqa: E402
from rgbapp.ble_strip import BleDeviceInfo  # noqa: E402
from rgbapp.hooks import Hooks  # noqa: E402
from rgbapp.keyboard import KeyboardController  # noqa: E402
from rgbapp.screen import ScreenEngine  # noqa: E402
from rgbapp.settings import SettingsStore  # noqa: E402

constants.ZONE_EDITION = os.environ.get("LAPRGB_TEST_LAYOUT") == "triple"

from rgbapp.constants import APP_NAME  # noqa: E402
from rgbapp.effects import EffectEngine  # noqa: E402
from rgbapp.ui import RGBApp  # noqa: E402


def main() -> int:
    root = tk.Tk()
    root.withdraw()
    store = SettingsStore()
    keyboard = KeyboardController(store.settings)
    audio = AudioEngine()
    screen = ScreenEngine()
    hooks = Hooks()
    effects = EffectEngine(keyboard, store.settings, audio, screen, hooks)

    app = RGBApp(
        root,
        store,
        keyboard,
        effects,
        audio,
        screen,
        hooks,
        elevated=False,
        minimized=True,
        no_elevate=True,
    )
    root.update_idletasks()

    expected = {"solid", "effects", "audio", "screen", "devices", "settings", "about"}
    missing = expected - set(app.pages)
    if missing:
        raise AssertionError(f"missing pages: {sorted(missing)}")

    for name in list(app.pages):
        app.show_page(name, save=False)
        root.update_idletasks()

    if not hasattr(app, "devices_scroll") or not hasattr(app, "device_discovery"):
        raise AssertionError("Devices page or Windows discovery was not created")
    app.show_page("devices", save=False)
    app._refresh_devices_page(force=True)
    root.update_idletasks()
    if len(app.devices_scroll.inner.winfo_children()) < 6:
        raise AssertionError("Devices page sections were not rendered")

    from rgbapp.device_discovery import KIND_LABELS

    icon_canvas = tk.Canvas(app.root, width=64, height=64)
    for kind in KIND_LABELS:
        app._draw_device_icon(icon_canvas, kind, 64)
    icon_canvas.destroy()

    app._open_add_device_dialog()
    root.update_idletasks()
    if app._add_device_window is None:
        raise AssertionError("Add RGB device window did not open")
    app._close_add_device_dialog()
    app._refresh_devices_page(force=True)

    device_samples = [
        {
            "key": "keyboard:test",
            "name": "Test keyboard",
            "kind": "keyboard",
            "type_label": "Laptop keyboard",
            "status": "Connected",
            "status_color": "#3ddc97",
            "detail": "DLL direct",
            "connected": True,
            "adjust_kind": "keyboard",
            "source": "Test",
            "device_id": "test",
        },
        {
            "key": "controller:test",
            "name": "Test controller",
            "kind": "controller",
            "type_label": "Sony DualShock 4 lightbar",
            "status": "Connected",
            "status_color": "#3ddc97",
            "detail": "USB",
            "connected": True,
            "adjust_kind": "controller",
            "source": "Test",
            "device_id": "test",
        },
        {
            "key": "openrgb:test",
            "name": "Test OpenRGB fan",
            "kind": "fan",
            "type_label": "OpenRGB | Fan",
            "status": "Syncing",
            "status_color": "#3ddc97",
            "detail": "8 LEDs",
            "connected": True,
            "adjust_kind": "openrgb",
            "source": "OpenRGB",
            "openrgb_identifier": "Test OpenRGB fan::TEST-1",
            "enabled": True,
        },
        {
            "key": "bluetooth:test",
            "name": "Test Bluetooth strip",
            "kind": "strip",
            "type_label": "Bluetooth LED strip",
            "status": "Connected",
            "status_color": "#3ddc97",
            "detail": "AA:BB:CC:DD:EE:FF",
            "connected": True,
            "adjust_kind": "bluetooth",
            "source": "Bluetooth",
            "device_id": "AA:BB:CC:DD:EE:FF",
        },
        {
            "key": "pnp:test",
            "name": "Test GPU",
            "kind": "gpu",
            "type_label": "Graphics card",
            "status": "Driver present",
            "status_color": "#3ddc97",
            "detail": "Display | driver: nvlddmkm",
            "connected": True,
            "adjust_kind": "generic",
            "source": "Windows PnP",
            "device_id": "PCI\\VEN_10DE&DEV_2704",
            "manufacturer": "NVIDIA",
            "control": "OpenRGB or vendor app",
            "pnp_class": "Display",
            "service": "nvlddmkm",
        },
    ]
    for sample in device_samples:
        app._open_device_adjust(sample)
        root.update_idletasks()
        if sample["key"] not in app._device_dialogs:
            raise AssertionError(f"adjust dialog did not open for {sample['kind']}")
        for window in list(app._device_dialogs.values()):
            window.destroy()
        app._device_dialogs.clear()

    wizard = app._open_calibration_wizard(device_samples[0])
    root.update_idletasks()
    if wizard is None:
        raise AssertionError("guided calibration wizard did not open")
    wizard.destroy()
    app._calibration_wizard_window = None

    if not hasattr(app, "ble_device_combo") or not hasattr(app, "ble_status_label"):
        raise AssertionError("Bluetooth strip controls were not created")
    if not hasattr(app, "ble_sync"):
        raise AssertionError("Bluetooth strip sync bridge was not created")
    if constants.effect_icon("fire") != "🔥" or constants.effect_icon("police") != "🚨":
        raise AssertionError("effect icon glyphs are missing")

    app._ble_scan_done(
        [
            BleDeviceInfo(
                address="AA:BB:CC:DD:EE:01",
                name="ELK-BLEDOM",
                rssi=-40,
                service_uuids=[],
                manufacturer_ids=[],
                protocol="elk",
                protocol_label="ELK-BLEDOM / Lotus Lantern",
                likely_led=True,
            ),
            BleDeviceInfo(
                address="AA:BB:CC:DD:EE:02",
                name="Speaker",
                rssi=-70,
                service_uuids=[],
                manufacturer_ids=[],
                protocol="unknown",
                protocol_label="Unknown protocol",
                likely_led=False,
            ),
        ]
    )
    if app._ble_selected_address() != "AA:BB:CC:DD:EE:01":
        raise AssertionError("Bluetooth scan did not select the likely strip")
    app.ble_device_combo.configure(values=["No devices found"])
    app.ble_device_var.set("No devices found")
    app._ble_scan_done([])
    if app._ble_scanning:
        raise AssertionError("Bluetooth scan flag was not cleared")

    if constants.SUPPORT_ENABLED and (ROOT / "assets" / "support-upi-qr.png").exists():
        app._open_support()
        root.update_idletasks()
        if app._support_window is None:
            raise AssertionError("support QR window did not open")
        app._support_window.destroy()
        app._support_window = None

    if not hasattr(app, "direct_rgb_sync") or not hasattr(
        app, "direct_rgb_status_label"
    ):
        raise AssertionError("direct controller controls were not created")
    if "colourwave" not in store.settings.tray_effects:
        raise AssertionError("Colour Wave is missing from the default tray effects")

    def contains_item(menu, text: str) -> bool:
        for entry in menu.items:
            if isinstance(entry.text, str) and entry.text == text:
                return True
            if entry.submenu is not None and contains_item(entry.submenu, text):
                return True
        return False

    tray_menu = app.tray._build_menu()
    if not contains_item(tray_menu, "🌊  Colour Wave"):
        raise AssertionError("Colour Wave is missing from the tray Effects menu")
    if not contains_item(tray_menu, "Choose tray effects…"):
        raise AssertionError("tray effect chooser is missing from the tray menu")

    app._open_tray_effects_dialog()
    root.update_idletasks()
    if app._tray_effects_window is None:
        raise AssertionError("tray effect chooser window did not open")
    expected_effects = len(constants.EFFECTS) + (
        len(constants.ZONE_EFFECTS) if constants.ZONE_EDITION else 0
    )
    if len(app._tray_effect_vars) != expected_effects:
        raise AssertionError("tray effect chooser did not list every effect")
    app._set_all_tray_effects(False)
    if store.settings.tray_effects:
        raise AssertionError("tray effect chooser could not clear the menu")
    app._reset_tray_effects()
    if "colourwave" not in store.settings.tray_effects:
        raise AssertionError("tray effect reset did not restore Colour Wave")
    app._close_tray_effects_dialog()

    if constants.ZONE_EDITION:
        if len(app._zone_canvases) != 3:
            raise AssertionError("3-zone UI did not create three zone canvases")
        if "zones" not in app.pages:
            raise AssertionError("3-zone UI is missing the zones page")
    else:
        if "zones" in app.pages:
            raise AssertionError("single-zone UI unexpectedly exposes the zones page")
        if app._zone_canvases:
            raise AssertionError("single-zone UI unexpectedly created zone canvases")

    # Wallpaper / theme colour matching: the controls exist and work offline.
    import rgbapp.ui as ui_module

    if not hasattr(app, "wallpaper_follow_var") or not hasattr(
        app, "theme_status_label"
    ):
        raise AssertionError("Solid page is missing the wallpaper/theme controls")
    from rgbapp.theme_colour import ThemeColour

    fake_theme = ThemeColour((12, 200, 90), "wallpaper", "test-signature")
    calls = {"auto": 0, "detect": 0}

    def fake_detect(*, force: bool = False) -> ThemeColour:
        calls["detect"] += 1
        return fake_theme

    def fake_auto_accent() -> bool:
        calls["auto"] += 1
        return True

    previous_apply = app.apply_preset_var.get()
    app.apply_preset_var.set(False)
    try:
        with mock.patch.object(
            ui_module, "detect_theme_colour", side_effect=fake_detect
        ), mock.patch.object(
            ui_module, "enable_auto_accent_colour", side_effect=fake_auto_accent
        ):
            app._match_wallpaper_clicked()
            if tuple(app._solid_rgb) != fake_theme.rgb:
                raise AssertionError("Match Wallpaper / Theme did not set the solid colour")
            if calls["auto"] != 1:
                raise AssertionError("Match Wallpaper / Theme did not enable automatic accent colour")
            if "#0CC85A" not in app.theme_status_label.cget("text"):
                raise AssertionError("Match Wallpaper / Theme did not update the theme status")

            app.wallpaper_follow_var.set(True)
            app._on_wallpaper_follow_toggle()
            if not store.settings.wallpaper_follow:
                raise AssertionError("Follow wallpaper toggle was not saved")
            if calls["auto"] != 2:
                raise AssertionError("Follow toggle did not enable automatic accent colour")
            changed = ThemeColour((0, 120, 255), "accent", "test-signature-2")
            with mock.patch.object(ui_module, "detect_theme_colour", return_value=changed):
                app._check_theme_follow()
            if tuple(app._solid_rgb) != changed.rgb:
                raise AssertionError("Follow mode did not adopt the new wallpaper colour")

            app.wallpaper_follow_var.set(False)
            app._on_wallpaper_follow_toggle()
            if store.settings.wallpaper_follow:
                raise AssertionError("Follow wallpaper toggle did not turn off")
    finally:
        app.apply_preset_var.set(previous_apply)
        app.wallpaper_follow_var.set(False)

    app._closing = True
    try:
        app._hide_support_toast()
    except Exception:
        pass
    root.destroy()
    print(f"{APP_NAME}: UI smoke test passed ({len(app.pages)} pages)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        _DATA.cleanup()
