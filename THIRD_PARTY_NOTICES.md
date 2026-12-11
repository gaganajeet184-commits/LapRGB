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

Each package remains subject to its own license. See the package metadata in
your Python environment or the upstream project for details.
