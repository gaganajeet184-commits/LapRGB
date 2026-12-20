# 📄 Third-party notices

LapRGB includes or depends on the following third-party components. They are
not covered by LapRGB's MIT license.

## 🎹 CLEVO Keyboard Colour engine

- Project: https://github.com/DeviceIoControl/CppKeyboardColour
- Author: DeviceIoControl
- Bundled file: `CLEVO_KeyboardColour.exe`
- Version: 1.26.1208

The engine is used as the hardware control layer for supported CLEVO/Tongfang
keyboards. The upstream repository did not declare an explicit license at the
time this project was published. The engine remains the property of its
original author. If you redistribute this project, review the upstream
project's current terms first.

## 🔌 CLEVO LED keyboard protocol reference

- Project: https://github.com/silent-ram/ClevoLEDKeyboardControl
- Author: silent-ram and contributors

The protocol documentation and reference implementation are credited as the
source of the keyboard command format used by the engine.

## 🧩 Vendor support libraries

- `CLEVOMOF.dll`
- `InsydeDCHU.dll`

`GetProductID64.dll` was retired by the upstream engine in v1.26.0905 and is no
longer bundled by LapRGB.

These files are vendor support components used by the CLEVO engine. They remain
subject to the terms of their original vendor or distributor. They are bundled
only because the official engine expects them at runtime.

## 🔗 Optional OpenRGB SDK bridge

- Project: https://github.com/jath03/openrgb-python
- Author: jath03 and contributors
- Python package: `openrgb-python` 0.3.8

The optional bridge mirrors LapRGB's current colour, or a left-to-right zone
blend, to devices already managed by OpenRGB. OpenRGB itself is a separate
application and is not bundled or installed by LapRGB.

## 🎮 Direct DualShock 4 HID support

- Project: https://github.com/trezor/cython-hidapi
- Python package: `hidapi` 0.16.0
- License: BSD / GPLv3 dual-licensed upstream package

The `hidapi` package is used only to enumerate Sony controller HID collections.
LapRGB writes the DualShock 4 lightbar report itself through the Windows HID
API. No Sony driver, firmware, or game input emulation is included.

## 🔵 Optional Bluetooth LED strip

- Project: https://github.com/hbldh/bleak
- Python package: `bleak` 3.1.0
- Windows runtime packages: `winrt-*` 3.1 or later
- Protocol references:
  - https://github.com/madhead/saberlight
  - https://github.com/user154lt/ELK-BLEDOM-Command-Util
  - https://github.com/bejiihiu/lotus-lantern

`bleak` provides the Windows BLE transport. The protocol references document
the public Triones / Happy Lighting and ELK-BLEDOM / Lotus Lantern wire formats;
LapRGB implements only the small command frames it needs and does not bundle
the reference applications.

## 🐍 Python dependencies

LapRGB uses open-source Python packages, including:

- numpy
- soundcard
- PyAudioWPatch
- sounddevice
- mss
- Pillow
- pystray
- pywin32
- openrgb-python
- hidapi
- bleak
- winrt-runtime and winrt-windows-*

Each package remains subject to its own license. See the package metadata in
your Python environment or the upstream project for details.
