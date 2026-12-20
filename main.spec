# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for LapRGB.

Build with:
    python -m PyInstaller main.spec --noconfirm --clean

The app is a single windowed EXE that requests administrator permission once
through its embedded manifest.  The official CLEVO engine, the Insyde DLL and
the supporting capture libraries are bundled inside the one-file EXE.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "assets" / "app.ico"), "assets"),
    (str(ROOT / "assets" / "support-upi-qr.png"), "assets"),
]
binaries = []
hiddenimports = [
    "pystray._win32",
    "PIL._tkinter_finder",
    "hid",
    "mss.windows",
    "win32com.client",
    "pythoncom",
    "pywintypes",
]

# These packages use ctypes/extension modules or load data files at runtime.
# collect_all keeps their binaries and submodules together in the one-file EXE.
for package in (
    "soundcard",
    "pyaudiowpatch",
    "sounddevice",
    "mss",
    "pystray",
    "openrgb",
    "bleak",
    "winrt",
):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Keyboard control files.  They are extracted next to the app at runtime.
for name in (
    "InsydeDCHU.dll",
    "CLEVOMOF.dll",
    "CLEVO_KeyboardColour.exe",
):
    path = ROOT / name
    if path.exists():
        binaries.append((str(path), "."))
    else:
        print(f"WARNING: optional keyboard file not found: {path}")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    # Runs before main.py so NumPy's OpenBLAS never reserves its large
    # default worker-pool commit (~400 MB on a 12-core machine).
    runtime_hooks=[str(ROOT / "runtime_hook.py")],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LapRGB",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "app.ico"),
    version=str(ROOT / "version_info.txt"),
    uac_admin=True,
)
