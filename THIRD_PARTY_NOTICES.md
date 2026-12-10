# Third-party notices

LapRGB includes or depends on the following third-party components. They are
not covered by LapRGB's MIT license.

## CLEVO Keyboard Colour engine

- Project: https://github.com/DeviceIoControl/CppKeyboardColour
- Author: DeviceIoControl
- Bundled file: `CLEVO_KeyboardColour.exe`
- Version: 1.26.1126

The engine is used as the hardware control layer for supported CLEVO/Tongfang
keyboards. The upstream repository did not declare an explicit license at the
time this project was published. The engine remains the property of its
original author. If you redistribute this project, review the upstream
project's current terms first.

## CLEVO LED keyboard protocol reference

- Project: https://github.com/silent-ram/ClevoLEDKeyboardControl
- Author: silent-ram and contributors

The protocol documentation and reference implementation are credited as the
source of the keyboard command format used by the engine.

## Vendor support libraries

- `CLEVOMOF.dll`
- `GetProductID64.dll`
- `InsydeDCHU.dll`

These files are vendor support components used by the CLEVO engine. They remain
subject to the terms of their original vendor or distributor. They are bundled
only because the official engine expects them at runtime.

## Python dependencies

LapRGB uses open-source Python packages, including:

- customtkinter
- numpy
- sounddevice
- mss
- Pillow
- pystray
- pywin32
- comtypes
- pycaw

Each package remains subject to its own license. See the package metadata in
your Python environment or the upstream project for details.
