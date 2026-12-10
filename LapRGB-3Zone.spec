# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for LapRGB 3-Zone (experimental).

Build with:
    python -m PyInstaller LapRGB-3Zone.spec --noconfirm --clean
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "assets" / "app.ico"), "assets"),
]
binaries = []
hiddenimports = [
    "pystray._win32",
    "PIL._tkinter_finder",
    "mss.windows",
    "win32com.client",
    "pythoncom",
    "pywintypes",
]

for package in (
    "soundcard",
    "pyaudiowpatch",
    "sounddevice",
    "mss",
    "pystray",
    "openrgb",
):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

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
    [str(ROOT / "main_3zone.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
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
    name="LapRGB 3-Zone",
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
    version=str(ROOT / "version_info_3zone.txt"),
    uac_admin=True,
)
