"""Offline checks for Windows device classification.

The real discovery path reads WMI and HID.  These tests inject representative
``Win32_PnPEntity`` rows so every category, the Sony-DS4 exclusion and the
host-controller filter can be checked without RGB hardware.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rgbapp import device_discovery  # noqa: E402


def row(
    name: str,
    manufacturer: str,
    pnp_class: str,
    device_id: str,
    service: str = "",
    status: str = "OK",
) -> dict[str, str]:
    return {
        "Name": name,
        "Manufacturer": manufacturer,
        "PNPClass": pnp_class,
        "DeviceID": device_id,
        "Service": service,
        "Status": status,
    }


def classify(raw: dict[str, str]) -> device_discovery.DiscoveredDevice | None:
    return device_discovery.classify_pnp_device(raw)


def test_categories() -> None:
    cases = [
        (
            row(
                "Razer BlackWidow V4 Pro",
                "Razer Inc.",
                "Keyboard",
                "HID\\VID_1532&PID_028F&MI_01",
            ),
            "keyboard",
            "Windows PnP",
        ),
        (
            row(
                "Logitech G502 HERO Gaming Mouse",
                "Logitech",
                "Mouse",
                "HID\\VID_046D&PID_C08B",
            ),
            "mouse",
            "Windows PnP",
        ),
        (
            row(
                "Razer Firefly V2",
                "Razer Inc.",
                "HIDClass",
                "HID\\VID_1532&PID_0C04",
            ),
            "mousepad",
            "Windows PnP",
        ),
        (
            row(
                "Razer Kraken V3",
                "Razer Inc.",
                "AudioEndpoint",
                "SWD\\MMDEVAPI\\{0.0.0.00000000}.{1234}",
            ),
            "headset",
            "Windows PnP",
        ),
        (
            row(
                "Logitech G560 Gaming Speaker",
                "Logitech",
                "AudioEndpoint",
                "SWD\\MMDEVAPI\\{0.0.0.00000000}.{2345}",
            ),
            "speaker",
            "Windows PnP",
        ),
        (
            row(
                "Razer Seiren V3 Chroma",
                "Razer Inc.",
                "AudioEndpoint",
                "SWD\\MMDEVAPI\\{0.0.0.00000000}.{3456}",
            ),
            "microphone",
            "Windows PnP",
        ),
        (
            row(
                "Xbox Wireless Controller",
                "Microsoft",
                "HIDClass",
                "HID\\VID_045E&PID_0B13",
            ),
            "controller",
            "Windows PnP",
        ),
        (
            row(
                "Corsair LS100 Smart Lighting Strip",
                "Corsair",
                "HIDClass",
                "HID\\VID_1B1C&PID_0C1F",
            ),
            "strip",
            "Windows PnP",
        ),
        (
            row(
                "NZXT Kraken X73",
                "NZXT",
                "HIDClass",
                "HID\\VID_1E71&PID_1715",
            ),
            "cooler",
            "Windows PnP",
        ),
        (
            row(
                "Corsair LL120 RGB Fan",
                "Corsair",
                "HIDClass",
                "HID\\VID_1B1C&PID_0C1D",
            ),
            "fan",
            "Windows PnP",
        ),
        (
            row(
                "System board",
                "ASUSTeK COMPUTER INC.",
                "System",
                "ACPI\\PNP0A08\\0",
            ),
            "motherboard",
            "Windows PnP",
        ),
        (
            row(
                "Corsair Dominator Platinum RGB",
                "Corsair",
                "System",
                "USB\\VID_1B1C&PID_0C1A",
            ),
            "memory",
            "Windows PnP",
        ),
        (
            row(
                "NVIDIA GeForce RTX 4080",
                "NVIDIA",
                "Display",
                "PCI\\VEN_10DE&DEV_2704",
            ),
            "gpu",
            "Windows PnP",
        ),
        (
            row(
                "Elgato Key Light Air",
                "Elgato",
                "USB",
                "USB\\VID_0FD9&PID_0070",
            ),
            "lighting",
            "Windows PnP",
        ),
        (
            row(
                "Corsair Commander Pro",
                "Corsair",
                "USB",
                "USB\\VID_1B1C&PID_0C10",
            ),
            "usb",
            "Windows PnP",
        ),
    ]
    for raw, expected_kind, expected_source in cases:
        device = classify(raw)
        if device is None:
            raise AssertionError(f"category was not detected: {raw['Name']}")
        if device.kind != expected_kind:
            raise AssertionError(
                f"{raw['Name']}: expected {expected_kind}, got {device.kind}"
            )
        if device.source != expected_source:
            raise AssertionError(
                f"{raw['Name']}: expected source {expected_source}, got {device.source}"
            )
        if not device.key.startswith("pnp:"):
            raise AssertionError(f"unstable key for {raw['Name']}: {device.key}")


def test_stable_key() -> None:
    raw = row(
        "Razer BlackWidow V4 Pro",
        "Razer Inc.",
        "Keyboard",
        "HID\\VID_1532&PID_028F&MI_01",
    )
    first = classify(raw)
    second = classify(dict(raw))
    assert first is not None and second is not None
    if first.key != second.key:
        raise AssertionError("PnP keys should be stable across scans")


def test_sony_ds4_excluded() -> None:
    for device_id in (
        "USB\\VID_054C&PID_05C4\\7&12345678&0&1",
        "BTHENUM\\{00001124-0000-1000-8000-00805f9b34fb}_VID&0002054C_PID&09CC",
    ):
        raw = row(
            "Wireless Controller",
            "Sony Interactive Entertainment",
            "HIDClass",
            device_id,
        )
        if classify(raw) is not None:
            raise AssertionError(f"DS4 should be left to the direct bridge: {device_id}")


def test_noise_filtered() -> None:
    ignored = [
        row("USB Root Hub (USB 3.0)", "Microsoft", "USB", "USB\\ROOT_HUB30\\4&1234"),
        row(
            "Razer Virtual Gamepad",
            "Razer Inc.",
            "HIDClass",
            "ROOT\\RZVIRTUALGAMEPAD\\0000",
        ),
        row(
            "Remote Desktop Keyboard Device",
            "Microsoft",
            "Keyboard",
            "ROOT\\RDP_KBD\\0000",
        ),
        row(
            "USB Composite Device",
            "Microsoft",
            "USB",
            "USB\\VID_1234&PID_5678",
        ),
        row(
            "HID-compliant mouse",
            "Microsoft",
            "Mouse",
            "HID\\VID_046D&PID_C077",
        ),
        row(
            "Disabled RGB Keyboard",
            "Razer Inc.",
            "Keyboard",
            "HID\\VID_1532&PID_0000",
            status="Error",
        ),
    ]
    for raw in ignored:
        if classify(raw) is not None:
            raise AssertionError(f"noise should be ignored: {raw['Name']}")


def test_kind_labels() -> None:
    expected = {
        "keyboard",
        "mouse",
        "mousepad",
        "headset",
        "speaker",
        "microphone",
        "controller",
        "strip",
        "cooler",
        "fan",
        "motherboard",
        "memory",
        "gpu",
        "lighting",
        "usb",
    }
    if set(device_discovery.KIND_LABELS) != expected:
        raise AssertionError(
            f"KIND_LABELS is incomplete: {sorted(device_discovery.KIND_LABELS)}"
        )


def test_query_pnp_balanced_com() -> None:
    import types

    calls: list[str] = []
    fake_pythoncom = types.SimpleNamespace(
        CoInitialize=lambda: calls.append("init"),
        CoUninitialize=lambda: calls.append("uninit"),
    )

    class BoomLocator:
        def ConnectServer(self, *_args):
            raise RuntimeError("boom")

    fake_win32com = types.SimpleNamespace(
        client=types.SimpleNamespace(Dispatch=lambda _name: BoomLocator())
    )
    orig_pythoncom = sys.modules.get("pythoncom")
    orig_win32com = sys.modules.get("win32com")
    orig_win32com_client = sys.modules.get("win32com.client")
    sys.modules["pythoncom"] = fake_pythoncom
    sys.modules["win32com"] = fake_win32com
    sys.modules["win32com.client"] = fake_win32com.client
    try:
        rows = device_discovery._query_pnp()
    finally:
        for mod_name, orig in (
            ("pythoncom", orig_pythoncom),
            ("win32com", orig_win32com),
            ("win32com.client", orig_win32com_client),
        ):
            if orig is None:
                sys.modules.pop(mod_name, None)
            else:
                sys.modules[mod_name] = orig
    assert rows == []
    assert calls == ["init", "uninit"], f"unbalanced COM lifecycle: {calls}"


def main() -> int:
    test_categories()
    test_stable_key()
    test_sony_ds4_excluded()
    test_noise_filtered()
    test_kind_labels()
    test_query_pnp_balanced_com()
    print("Device discovery checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
