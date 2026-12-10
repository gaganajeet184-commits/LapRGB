# LapRGB

**🎨 The all-in-one RGB control and syncing app for CLEVO / Tongfang laptops.**

LapRGB turns your laptop keyboard into part of your whole RGB setup. Build
patterns and waves, react to your screen or your music, and mirror the keyboard
colour to the RGB devices you already manage in OpenRGB — all from one
lightweight tray app.

**🚀 One app instead of five:** keyboard control, patterns, waves, Screen Sync,
Audio Sync, typing reactions and OpenRGB device matching are built in. No
separate utility for each feature.

**💡 A modern alternative to the OEM RGB app:** the bundled Control Center is
often heavy and limited. LapRGB gives supported CLEVO/Tongfang laptops a fast,
tray-first RGB experience without the bloat.

**Publisher / author:** Gagan ([@gaganajeet184-commits](https://github.com/gaganajeet184-commits))  
**Built with:** AI pair-programming assistance from OpenCode.

> Independent community project. Not affiliated with CLEVO, Acer, Tongfang,
> DeviceIoControl, silent-ram, or OpenRGB.

---

## 🌈 What you can control and sync

| Source | What happens |
|---|---|
| 🎛️ Laptop keyboard | Solid colours, patterns, waves and 3-zone effects |
| 🖥️ Screen | Screen colours follow your keyboard in real time |
| 🎵 Audio | Music and system sound drive colour, brightness and motion |
| ⌨️ Typing | Key presses add a short reaction without interrupting the current mode |
| 🔗 OpenRGB devices | Keyboard colour is mirrored to devices OpenRGB already controls |

LapRGB controls the laptop's built-in RGB keyboard; it does not add per-key RGB
or control arbitrary USB keyboards directly. OpenRGB matching requires OpenRGB
to be running with its SDK server enabled.

---

## 🧩 Two editions

| Edition | Hardware | Status | Download |
|---|---|---|---|
| **LapRGB** | Single-zone RGB | Tested and recommended | `LapRGB.exe` |
| **LapRGB 3-Zone** | Three independent zones | Experimental - physical hardware testing pending | `LapRGB-3Zone.exe` |

Both editions share the same source tree but keep separate settings, logs,
startup tasks and single-instance guards:

| | Single-zone | 3-Zone |
|---|---|---|
| App name | `LapRGB` | `LapRGB 3-Zone` |
| Data folder | `%LOCALAPPDATA%\LapRGB` | `%LOCALAPPDATA%\LapRGB3Zone` |
| Startup task | `LapRGB` | `LapRGB 3-Zone` |
| Mutex | `LapRGB_SingleInstance` | `LapRGB_3Zone_SingleInstance` |

The 3-zone edition is marked experimental because it was developed without a
physical 3-zone laptop available for final hardware validation. Its protocol,
colour packing, zone mapping and fallback paths are covered by offline tests.
Please report your model and result if you can test it.

---

## ⚙️ Built on the CLEVO Keyboard Colour engine

LapRGB is a front-end and hardware integration layer built on the official
engine from:

**[DeviceIoControl / CppKeyboardColour](https://github.com/DeviceIoControl/CppKeyboardColour)**

The keyboard protocol reference is:

**[silent-ram / ClevoLEDKeyboardControl](https://github.com/silent-ram/ClevoLEDKeyboardControl)**

The release bundles engine version **1.26.1208**. LapRGB's in-app update check
follows the official engine releases. New upstream releases often add model IDs
and translations; the maintained compatibility list is in
[COMPATIBILITY.md](COMPATIBILITY.md).

LapRGB is not a fork of either project. It is an independent Windows app that
uses the engine and protocol information.

---

## 💻 Tested and supported hardware

**Tested by the maintainer:**

- **Acer Aspire A715-79G** (CLEVO A715XX, model ID `0xA554`)
- Single-zone RGB keyboard, Windows 11 x64

**3-zone models recognised by LapRGB:**

- CLEVO P650RS-G (`0x6A01` hybrid GPU, `0x6A02` discrete GPU)
- CLEVO P775TXX (`0x7709`)

The bundled engine v1.26.1208 recognises additional CLEVO/Tongfang models,
including NP50RXX, NP50SXX, NH70RXX, NP60SXX, NP70RXX, A715XX and others. See
[COMPATIBILITY.md](COMPATIBILITY.md) for the full model-ID table, prerequisites,
tested status and the engine update procedure. The 3-zone edition needs the
CLEVO WMI interface described below. It does not add per-key RGB.

---

## ✨ Features

### 🎨 Lighting modes

- Solid colour for the whole keyboard
- Independent left / centre / right colours in the 3-zone edition
- Breathe, Fresh Breathe, Colour Transform, Blink, Heartbeat and other effects
- Eight 3-zone effects: Breathe, Rainbow, Wave, Police, Aurora, Sunset,
  Ocean and Sakura
- Smooth transitions between modes
- Tray-only operation with a live colour preview

### 🎵 Adaptive Audio Sync

LapRGB listens to the current Windows playback and reacts to the whole song
instead of only the loudest instant:

- Bass drives warm reds and oranges.
- Mids drive greens and cyans.
- Highs drive blues, violets, magentas and pinks.
- A detected kick forces a clear red/orange accent.
- Quiet hi-hats and backing vocals cannot hijack the whole keyboard colour.
- Rare level jumps, short white clicks and musical transitions are preserved.

The 3-zone edition adds **3-Zone Bands**: bass lights the left zone, mids the
centre, and highs the right. A bright wave front sweeps left → centre → right,
so the keyboard shows motion instead of one averaged colour.

### 🖥️ Screen Sync

- Captures the screen at a configurable frame rate using a reusable GDI bitmap.
- Selects a large, bright, crisp colour instead of averaging the whole image.
- Ignores tiny logos and small highlights.
- Supports normal colour scenes and near-black cinematic scenes.
- **Dark-scene rule:** a nearly all-black frame turns the backlight fully off.
  Black scenes with white text or subtitles use low, literal white levels.
- The 3-zone edition can sample the left, centre and right thirds of the
  screen independently and send each colour to the matching keyboard zone.

Screen Sync works with YouTube, local video, games and normal desktop content.
It does **not** bypass DRM, HDCP or protected video paths. If protected content
appears black, use Audio Sync instead.

### ⌨️ Typing reactions

- **Off** — no keyboard reaction while typing.
- **On** — a short white flash on key presses.
- **Always On** — the default; key presses briefly raise the current mode and
  settle back after roughly 0.8 seconds.

Typing reactions preserve independent zone colours. They never interrupt Audio
Sync or Screen Sync, and they work with the 3-zone effects.

### 🔗 Other RGB devices through OpenRGB

LapRGB can mirror its current keyboard colour to every device that
[OpenRGB](https://openrgb.org/) is already controlling:

- Optional and off by default.
- OpenRGB must be running with its **SDK Server** enabled.
- Default address: `127.0.0.1:6742`.
- The bridge runs on a background thread with a latest-colour queue, so a slow
  or stopped server never stalls the lighting engine.
- Lazy reconnect after OpenRGB starts, stops or restarts.
- The external devices receive the keyboard's overall colour. Per-device zone
  mapping is not assumed because device layouts differ.

In the app: **Settings → Other RGB devices (OpenRGB)**. Turn it on, keep the
server address, and press **Save & test**.

### 🚀 Tray and startup

- Closing the main window keeps LapRGB running in the system tray.
- The tray menu can reopen the window, change modes, or exit cleanly.
- A per-user scheduled task starts the selected edition **elevated, minimized
  and tray-only** at Windows sign-in.
- No UAC prompt is shown at sign-in after the initial setup.

---

## 🧩 3-zone setup (experimental)

The 3-zone edition uses the CLEVO `CLEVO_GET.SetKBLED` WMI method with
`CLEVOMOF.dll`. The app checks for:

1. `C:\Windows\SysWOW64\clevomof.dll`
2. `HKLM\SYSTEM\CurrentControlSet\Services\WmiAcpi\MofImagePath` pointing to
   that DLL
3. The `CLEVO_GET` WMI class in `root\wmi`

Most CLEVO laptops with a 3-zone keyboard already have this from the vendor's
Control Center. LapRGB deliberately does not modify the registry automatically.
If the WMI path is missing, the app falls back to the official
`CLEVO_KeyboardColour.exe` CLI when it is available.

Status is shown in **Settings → Keyboard engine** and **About → Hardware**. If
the WMI path is unavailable, install the CLEVO Control Center for your model or
register the bundled `CLEVOMOF.dll` as described by the upstream engine.

The 3-zone edition also recognises single-zone hardware and averages its three
colours to one, so it can be used as a diagnostic build.

---

## 💛 Support

LapRGB is free and every feature works without donating. There is no first-run
nag, no fake deadline and no blocked feature.

A public support page is **not configured yet**. LapRGB does not publish a
personal UPI ID, payment link or QR code. If a compliant public payment page is
added later, it will be linked here and in the app. See [SUPPORT.md](SUPPORT.md).

---

## 📥 Download and run

1. Open the **Releases** page.
2. Download `LapRGB.exe` for single-zone, or `LapRGB-3Zone.exe` for the
   experimental 3-zone edition.
3. Run it once and approve the administrator prompt.
4. The app creates its per-user startup task and starts in the tray.
5. Right-click the tray icon to open the window or exit.

The release is a self-contained PyInstaller build. Python is not required to
run it. See [CHANGELOG.md](CHANGELOG.md) for release notes.

### 🪟 Windows requirements

- Windows 10 or Windows 11, 64-bit
- Administrator permission for direct keyboard control
- A built-in RGB keyboard supported by the CLEVO engine (see
  [COMPATIBILITY.md](COMPATIBILITY.md))
- OpenRGB (optional) if you want to match other RGB devices

The 3-zone edition additionally requires a 3-zone keyboard and `CLEVOMOF.dll`
registered for WMI. The vendor Control Center usually provides this. LapRGB
does not modify the registry automatically.

---

## 🛠️ Build from source

Python 3.13 is recommended.

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-build.txt
build.bat
build_3zone.bat
```

Outputs:

```text
dist\LapRGB.exe
dist\LapRGB 3-Zone.exe
```

The GitHub release copy is published as `LapRGB-3Zone.exe` so the download name
stays clean and predictable.

`run_debug.bat` starts the single-zone source version without elevation.
`run.vbs` starts the built single-zone app with one UAC prompt.

To run the 3-zone edition from source:

```bat
set LAPRGB_EDITION=3zone
python main_3zone.py
```

### 🧪 Offline tests

No physical keyboard, OpenRGB server or audio device is required:

```bat
python tools\test_screen_mapping.py
python tools\test_adaptive_mapping.py
python tools\test_zone_effects.py
python tools\test_keyboard_zones.py
python tools\test_openrgb_sync.py
```

---

## 📁 Project layout

```text
main.py                    Single-zone entry point and single-instance guard
main_3zone.py              Experimental 3-zone entry point
main.spec                  Single-zone PyInstaller definition
LapRGB-3Zone.spec          3-zone PyInstaller definition
rgbapp/                    UI, effects, keyboard, audio, screen, tray, settings
rgbapp/openrgb_sync.py     Optional OpenRGB SDK bridge
assets/                    Application icon
tools/                     Offline mapping, analysis and test utilities
CLEVO_KeyboardColour.exe   Official upstream hardware engine (1.26.1208)
CLEVOMOF.dll               WMI support library for 3-zone keyboards
InsydeDCHU.dll             Single-zone vendor support library
COMPATIBILITY.md           Requirements, model IDs and engine update policy
```

The app stores settings and logs in:

```text
%LOCALAPPDATA%\LapRGB\
%LOCALAPPDATA%\LapRGB3Zone\
```

Set `LAPRGB_DATA_DIR` to use a portable data folder for testing. Set
`LAPRGB_EDITION=3zone` before importing the package to select the 3-zone
edition in a source run.

---

## 📋 Notes and limitations

- The single-zone edition controls single-zone keyboards.
- The 3-zone edition controls three zones, **not per-key RGB**. The upstream
  protocol has no per-key addressing.
- 3-zone hardware testing was not possible during this release. Treat that
  edition as experimental until it is confirmed on your model.
- The OpenRGB bridge requires an existing OpenRGB installation and SDK server.
  LapRGB does not install, launch or configure OpenRGB.
- The app is designed to stay lightweight: one-threaded numerical libraries, a
  reusable screen capture buffer, cached FFT tables and throttled tray updates.
- The in-app update check reports upstream releases but does not download
  binaries. Bundled engine updates and the model list are maintained in this
  repository; see [COMPATIBILITY.md](COMPATIBILITY.md).
- No DRM bypass or content-protection workaround is included.

---

## 🙌 Credits

- **Gagan** — project author, testing and hardware validation.
- **OpenCode / AI pair-programming** — implementation assistance.
- **[DeviceIoControl](https://github.com/DeviceIoControl/CppKeyboardColour)** —
  official CLEVO Keyboard Colour engine.
- **[silent-ram](https://github.com/silent-ram/ClevoLEDKeyboardControl)** —
  keyboard protocol reference.
- **[jath03 / openrgb-python](https://github.com/jath03/openrgb-python)** —
  optional OpenRGB SDK client library.
- The Python, NumPy, SoundDevice, MSS, Pillow, pystray and Tkinter communities.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled components.

---

## 📄 License

The original LapRGB source code is released under the MIT License. See
[LICENSE](LICENSE).

Third-party binaries and libraries remain subject to their own terms. In
particular, the bundled CLEVO engine was obtained from its upstream project and
is not covered by LapRGB's MIT license.
