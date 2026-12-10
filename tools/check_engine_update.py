"""Check the bundled CLEVO engine against the latest upstream release.

The checker is read-only. It reports whether the engine in this repository is
current and whether any upstream model IDs are missing from LapRGB's model maps.
It is used by the scheduled GitHub workflow and can be run manually:

    python tools\\check_engine_update.py
    python tools\\check_engine_update.py --json

Exit codes: 0 = current, 1 = update or model map update needed, 2 = error.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rgbapp.constants import (  # noqa: E402
    ENGINE_NAME,
    ENGINE_REPO,
    ENGINE_VERSION,
    SINGLE_ZONE_MODELS,
    TRIPLE_ZONE_MODELS,
)

API_URL = "https://api.github.com/repos/DeviceIoControl/CppKeyboardColour/releases/latest"
ENGINE_FILE = ROOT / "CLEVO_KeyboardColour.exe"


def version_tuple(value: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", value)
    return tuple(int(part) for part in parts)


def normalise_tag(tag: str) -> str:
    return tag.strip().lstrip("vV")


def fetch_latest(timeout: float) -> dict:
    request = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "LapRGB-engine-check",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class VS_FIXEDFILEINFO(ctypes.Structure):
    _fields_ = [
        ("dwSignature", wintypes.DWORD),
        ("dwStrucVersion", wintypes.DWORD),
        ("dwFileVersionMS", wintypes.DWORD),
        ("dwFileVersionLS", wintypes.DWORD),
        ("dwProductVersionMS", wintypes.DWORD),
        ("dwProductVersionLS", wintypes.DWORD),
        ("dwFileFlagsMask", wintypes.DWORD),
        ("dwFileFlags", wintypes.DWORD),
        ("dwFileOS", wintypes.DWORD),
        ("dwFileType", wintypes.DWORD),
        ("dwFileSubtype", wintypes.DWORD),
        ("dwFileDateMS", wintypes.DWORD),
        ("dwFileDateLS", wintypes.DWORD),
    ]


def engine_file_version(path: Path) -> str:
    """Read the Windows file version without third-party packages."""
    if sys.platform != "win32" or not path.exists():
        return ""
    try:
        version = ctypes.windll.version
        size = version.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return ""
        buffer = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(str(path), 0, size, buffer):
            return ""
        pointer = ctypes.c_void_p()
        length = wintypes.UINT()
        if not version.VerQueryValueW(
            buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)
        ):
            return ""
        info = ctypes.cast(pointer, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        major = info.dwFileVersionMS >> 16
        minor = info.dwFileVersionMS & 0xFFFF
        build = info.dwFileVersionLS >> 16
        revision = info.dwFileVersionLS & 0xFFFF
        return f"{major}.{minor}.{build}{revision:02d}"
    except Exception:
        return ""


def model_ids_in_body(body: str) -> set[int]:
    result: set[int] = set()
    for raw in re.findall(r"0x([0-9A-Fa-f]{4,8})", body or ""):
        result.add(int(raw, 16))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()

    known = set(SINGLE_ZONE_MODELS) | set(TRIPLE_ZONE_MODELS)
    engine_hash = ""
    if ENGINE_FILE.exists():
        engine_hash = hashlib.sha256(ENGINE_FILE.read_bytes()).hexdigest().upper()
    binary_version = engine_file_version(ENGINE_FILE)

    try:
        release = fetch_latest(args.timeout)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        message = f"Could not check upstream releases: {exc}"
        if args.json:
            print(json.dumps({"ok": False, "error": message}, indent=2))
        else:
            print(message)
        return 2

    latest_tag = str(release.get("tag_name") or "")
    latest_version = normalise_tag(latest_tag)
    body = str(release.get("body") or "")
    upstream_ids = model_ids_in_body(body)
    missing_ids = sorted(upstream_ids - known)
    extra_ids = sorted(known - upstream_ids)
    asset = (release.get("assets") or [{}])[0] or {}

    outdated = version_tuple(latest_version) > version_tuple(ENGINE_VERSION)
    model_map_outdated = bool(missing_ids)
    binary_mismatch = bool(binary_version) and binary_version != ENGINE_VERSION
    report = {
        "ok": not outdated and not model_map_outdated and not binary_mismatch,
        "engine_name": ENGINE_NAME,
        "bundled_version": ENGINE_VERSION,
        "bundled_binary_version": binary_version or "unknown",
        "latest_version": latest_version,
        "latest_tag": latest_tag,
        "release_url": release.get("html_url"),
        "published_at": release.get("published_at"),
        "outdated": outdated,
        "binary_mismatch": binary_mismatch,
        "model_map_outdated": model_map_outdated,
        "missing_model_ids": [f"0x{model:04X}" for model in missing_ids],
        "legacy_model_ids": [f"0x{model:04X}" for model in extra_ids],
        "upstream_asset": {
            "name": asset.get("name"),
            "size": asset.get("size"),
            "sha256": str(asset.get("digest") or "").removeprefix("sha256:").upper(),
        },
        "bundled_engine_sha256": engine_hash,
    }

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Repository: {ENGINE_REPO}")
        print(f"Bundled:    {ENGINE_VERSION}")
        print(f"Binary:     {binary_version or 'unknown'}")
        print(f"Latest:     {latest_version} ({release.get('published_at', 'unknown date')})")
        print(f"Engine:     {ENGINE_FILE.name}  SHA-256 {engine_hash or 'missing'}")
        if latest_tag:
            print(f"Release:    {release.get('html_url') or latest_tag}")
        if outdated:
            print("\nUPDATE AVAILABLE: replace the bundled engine and update ENGINE_VERSION.")
        elif binary_mismatch:
            print(
                "\nBINARY MISMATCH: CLEVO_KeyboardColour.exe does not match ENGINE_VERSION."
            )
        else:
            print("\nEngine binary version is current.")
        if missing_ids:
            print("\nModel IDs in the upstream release that are missing from LapRGB:")
            for model in missing_ids:
                print(f"  - 0x{model:04X}")
            print("Add them to SINGLE_ZONE_MODELS or TRIPLE_ZONE_MODELS in rgbapp/constants.py.")
        if extra_ids:
            print("\nLapRGB still lists model IDs not in this upstream release (legacy/OK):")
            for model in extra_ids:
                print(f"  - 0x{model:04X}")
        if not outdated and not model_map_outdated and not binary_mismatch:
            print("\nNo engine or model-map update needed.")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
