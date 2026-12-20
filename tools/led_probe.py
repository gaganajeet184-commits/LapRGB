"""Identify and test a cheap Bluetooth LED strip from Windows.

Examples:
    python tools/led_probe.py scan
    python tools/led_probe.py inspect AA:BB:CC:DD:EE:FF
    python tools/led_probe.py test AA:BB:CC:DD:EE:FF --protocol auto --color FF0000 --yes
    python tools/led_probe.py wifi

A scan is read-only.  The test command refuses to write unless ``--yes`` is
present, and it only writes after the GATT profile matches a supported
Triones or ELK/Lotus controller.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rgbapp import ble_strip  # noqa: E402


def _print_scan(devices: list[ble_strip.BleDeviceInfo], *, as_json: bool) -> None:
    if as_json:
        print(ble_strip.report_json([device.to_dict() for device in devices]))
        return

    print(f"Found {len(devices)} BLE device{'s' if len(devices) != 1 else ''}.")
    if not devices:
        print()
        print("No Bluetooth devices were found.")
        print("Make sure the strip is powered on and within range.")
        print("If it still does not appear, it may be a Wi-Fi/Smart Life controller;")
        print("run: python tools/led_probe.py wifi")
        return

    for index, device in enumerate(devices, 1):
        marker = "  <-- likely LED strip" if device.likely_led else ""
        name = device.name or "(no advertised name)"
        print(f"[{index}] {name}{marker}")
        print(f"    address : {device.address}")
        print(f"    RSSI    : {device.rssi} dBm")
        print(f"    protocol: {device.protocol_label}")
        if device.service_uuids:
            print(f"    services: {', '.join(device.service_uuids)}")
        if device.manufacturer_ids:
            print(f"    manufacturer IDs: {device.manufacturer_ids}")

    likely = [device for device in devices if device.likely_led]
    if likely:
        print()
        print("Next: inspect the likely device without writing to it:")
        print(f"  python tools/led_probe.py inspect {likely[0].address}")
    else:
        print()
        print("No advertised name matched a known strip protocol.")
        print("If you know which device is the strip, inspect it:")
        print("  python tools/led_probe.py inspect <address>")
        print("The GATT services will identify Triones (FFD5) or ELK/Lotus (FFF0).")
        print("If no BLE device appears at all, check the Wi-Fi/Smart Life possibility:")
        print("  python tools/led_probe.py wifi")


def _print_inspect(result: dict) -> None:
    print(f"Device: {result['address']}")
    print(f"Detected protocol: {result['protocol_label']}")
    if result.get("write_uuid"):
        print(f"Write characteristic: {result['write_uuid']}")
    print()
    for service in result.get("services", []):
        print(f"Service {service['uuid']}  [{service['short_uuid']}]")
        for characteristic in service.get("characteristics", []):
            properties = ", ".join(characteristic.get("properties", [])) or "none"
            print(
                f"  Characteristic {characteristic['uuid']}  "
                f"[{characteristic['short_uuid']}]  {properties}"
            )
    print()
    if result["protocol"] in (ble_strip.TRIONES, ble_strip.ELK):
        print("This profile is supported. Test one colour with:")
        print(
            f"  python tools/led_probe.py test {result['address']} "
            f"--protocol {result['protocol']} --color FF0000 --yes"
        )
    else:
        print("This is not a known Triones or ELK/Lotus profile.")
        print("Do not write arbitrary packets. Save this output for review.")


def _print_test_plan(protocol: str, color: str) -> None:
    rgb = ble_strip.parse_color(color)
    print(f"Test colour: {rgb}")
    if protocol == "auto":
        print("Auto mode needs a live GATT inspection before it can choose frames.")
        print("The command will resolve the protocol after connecting.")
        print("Dry-run frames for both supported profiles:")
        for key, label in ((ble_strip.TRIONES, "Triones"), (ble_strip.ELK, "ELK/Lotus")):
            print(f"  {label}:")
            for frame in ble_strip.frames_for_color(key, rgb):
                print(f"    {frame.hex(' ').upper()}")
        return
    print(f"Protocol: {ble_strip.protocol_label(protocol)}")
    for frame in ble_strip.frames_for_color(protocol, rgb):
        print(f"  {frame.hex(' ').upper()}")


def _cmd_scan(args: argparse.Namespace) -> int:
    if not ble_strip.bleak_available():
        print("bleak is not installed.")
        print("Install the probe dependency with:")
        print("  python -m pip install -r requirements.txt")
        return 2
    try:
        devices = asyncio.run(ble_strip.scan_ble(args.timeout))
    except Exception as exc:
        print(f"Bluetooth scan failed: {exc}")
        print("Check that Bluetooth is enabled and that Windows allows the app to use it.")
        return 2
    _print_scan(devices, as_json=args.json)
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    if not ble_strip.bleak_available():
        print("bleak is not installed. Run: python -m pip install -r requirements.txt")
        return 2
    try:
        result = asyncio.run(ble_strip.inspect_ble(args.address))
    except Exception as exc:
        print(f"Could not inspect {args.address}: {exc}")
        print("Make sure the strip is on, nearby, and not connected to a phone app.")
        return 2
    if args.json:
        print(ble_strip.report_json(result))
    else:
        _print_inspect(result)
    return 0


def _cmd_test(args: argparse.Namespace) -> int:
    try:
        rgb = ble_strip.parse_color(args.color)
    except ValueError as exc:
        print(f"Invalid colour: {exc}")
        return 2

    if not args.yes:
        print("DRY RUN - no Bluetooth writes will be sent.")
        _print_test_plan(args.protocol, args.color)
        print()
        print("To actually send it, add --yes after checking the device address.")
        return 0

    if not ble_strip.bleak_available():
        print("bleak is not installed. Run: python -m pip install -r requirements.txt")
        return 2
    try:
        result = asyncio.run(
            ble_strip.send_test_color(
                args.address,
                protocol=args.protocol,
                color=rgb,
                cycle=args.cycle,
            )
        )
    except Exception as exc:
        print(f"Test failed: {exc}")
        return 2
    print(f"Connected to {result['address']}")
    print(f"Protocol: {result['protocol_label']}")
    print(f"Write characteristic: {result['write_uuid']}")
    for line in result["sent"]:
        print(f"  {line}")
    print("If the strip changed colour, PC control is working.")
    return 0


def _cmd_wifi(_args: argparse.Namespace) -> int:
    print("Checking visible Wi-Fi networks for a likely LED pairing AP...")
    names = ble_strip.visible_wifi_hint()
    if names:
        print("Possible LED/Wi-Fi controller networks:")
        for name in names:
            print(f"  {name}")
        print()
        print("This would indicate a Wi-Fi/Smart Life-style controller, not BLE.")
        print("Do not pair from Windows; use the phone app first and note the app name.")
    else:
        print("No obvious LED/Tuya SSID was found in the current Wi-Fi scan.")
        print()
    print("How to tell which radio the controller uses:")
    print("  1. Power the strip and scan BLE: python tools/led_probe.py scan")
    print("  2. Look at the controller label and QR code.")
    print("  3. In the phone app, check whether setup asks for a 2.4 GHz Wi-Fi")
    print("     network/password (Wi-Fi) or just Bluetooth pairing (BLE).")
    print("  4. If the app is Smart Life/Tuya, stop here; that needs a different")
    print("     local-key/Tuya path, not the BLE frames in this probe.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Identify and test a Bluetooth LED strip from Windows.",
    )
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="scan for nearby BLE devices (read-only)")
    scan.add_argument("--timeout", type=float, default=6.0, help="scan duration in seconds")
    scan.add_argument("--json", action="store_true", help="print machine-readable JSON")
    scan.set_defaults(func=_cmd_scan)

    inspect = sub.add_parser("inspect", help="connect and dump GATT services (read-only)")
    inspect.add_argument("address", help="BLE address shown by scan")
    inspect.add_argument("--json", action="store_true", help="print machine-readable JSON")
    inspect.set_defaults(func=_cmd_inspect)

    test = sub.add_parser("test", help="send a short colour test")
    test.add_argument("address", help="BLE address shown by scan")
    test.add_argument(
        "--protocol",
        choices=("auto", ble_strip.TRIONES, ble_strip.ELK),
        default="auto",
        help="protocol override; auto uses the GATT profile",
    )
    test.add_argument("--color", default="FF0000", help="RRGGBB or R,G,B (default: FF0000)")
    test.add_argument("--cycle", action="store_true", help="also flash red, green and blue")
    test.add_argument(
        "--yes",
        action="store_true",
        help="actually write; without this the command is a dry run",
    )
    test.set_defaults(func=_cmd_test)

    wifi = sub.add_parser("wifi", help="check for a Wi-Fi/Smart Life pairing network")
    wifi.set_defaults(func=_cmd_wifi)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        args = parser.parse_args(["scan", *(argv or [])])
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
