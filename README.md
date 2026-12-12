# LapRGB

**🌈 One app. Every RGB you own.**

LapRGB brings the keyboard, screen, music, and the RGB devices you already
manage in OpenRGB into one lightweight tray app. Build patterns and waves, react
to your screen or your music, and keep the lighting matched without juggling
utilities.

<p align="center">
  <img src="assets/screenshot.png" alt="LapRGB main window with the Effects page open" width="860">
</p>

**✨ One app, every layout:** the same `LapRGB.exe` auto-detects single-zone and
3-zone keyboards. You can switch the lighting layout yourself in **Settings →
Device setup**, even when the hardware supports the other mode.

**🧩 Not five utilities in a trench coat:** keyboard control, patterns, waves,
Screen Sync, Audio Sync, typing reactions and OpenRGB device matching are built
in.

**🚀 A modern alternative to the OEM RGB app:** the bundled Control Center is
often heavy and limited. LapRGB gives supported CLEVO/Tongfang laptops a fast,
tray-first RGB experience without the bloat.

**Publisher / author:** Gagan ([@gaganajeet184-commits](https://github.com/gaganajeet184-commits))  
**Built with:** AI pair-programming assistance from OpenCode.

> Independent community project. Not affiliated with CLEVO, Acer, Tongfang,
> DeviceIoControl, silent-ram, or OpenRGB.

---

## 🎛️ What you can control and sync

| Source | What happens |
|---|---|
| ⌨️ Laptop keyboard | Solid colours, patterns, waves, and 3-zone effects |
| 🖥️ Screen | Screen colours follow your keyboard in real time |
| 🎵 Audio | Music and system sound drive colour, brightness, and motion |
| ⌨️ Typing | Key presses add a short reaction without interrupting the current mode |
| 🔗 OpenRGB devices | Keyboard colours are mirrored or split across devices OpenRGB already controls |

LapRGB controls the laptop's built-in RGB keyboard; it does not add per-key RGB
or control arbitrary USB keyboards directly. OpenRGB matching requires OpenRGB
to be running with its SDK server enabled.

---

## 💡 One download, two layouts

| Layout | What it means |
|---|---|
| **Auto-detect** | LapRGB reads the model and WMI availability, then picks single-zone or 3-zone automatically. |
| **Single-zone** | One colour across the laptop keyboard. Other OpenRGB devices can still receive one matched colour. |
| **3-zone** | Independent left, centre, and right lighting. On a single-zone laptop the keyboard shows the averaged colour; OpenRGB devices can still receive the three separate colours. |

The 3-zone path is marked **experimental** because it was developed without a
physical 3-zone laptop available for final hardware validation. Its protocol,
colour packing, zone mapping, and fallback paths are covered by offline tests.
Please report your model and result if you can test it.

### One identity, one set of files

| Item | Value |
|---|---|
| App name | `LapRGB` |
| Data folder | `%LOCALAPPDATA%\LapRGB` |
| Startup task | `LapRGB` |
| Mutex | `LapRGB_SingleInstance` |
| Release asset | `LapRGB.exe` |

Existing experimental 3-zone settings in `%LOCALAPPDATA%\LapRGB3Zone` are copied
into the main folder once, when the main folder has no settings file yet.

---

## 🧠 Built on the CLEVO Keyboard Colour engine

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

## 🖥️ Tested and supported hardware

**Tested by the maintainer:**

- **Acer Aspire A715-79G** (CLEVO A715XX, model ID `0xA554`)
- Single-zone RGB keyboard, Windows 11 x64

**3-zone models recognised by LapRGB:**

- CLEVO P650RS-G (`0x6A01` hybrid GPU, `0x6A02` discrete GPU)
- CLEVO P775TXX (`0x7709`)

The bundled engine v1.26.1208 recognises additional CLEVO/Tongfang models,
including NP50RXX, NP50SXX, NH70RXX, NP60SXX, NP70RXX, A715XX and others. See
[COMPATIBILITY.md](COMPATIBILITY.md) for the full model-ID table, prerequisites,
tested status, and the engine update procedure. The 3-zone layout needs the
CLEVO WMI interface described below. It does not add per-key RGB.

---

## ✨ Features

### 🌈 Lighting modes

- Solid colour for the whole keyboard
- Independent left / centre / right colours in the 3-zone layout
- Breathe, Fresh Breathe, Colour Transform, Blink, Heartbeat, and other effects
- Eight 3-zone effects: Breathe, Rainbow, Wave, Police, Aurora, Sunset,
  Ocean, and Sakura
- Smooth transitions between modes
- Tray-only operation with a live colour preview

### 🎵 Adaptive Audio Sync

LapRGB listens to the current Windows playback and reacts to the whole song
instead of only the loudest instant:

- Bass drives warm reds and oranges.
- Mids drive greens and cyans.
- Highs drive blues, violets, magentas, and pinks.
- A detected kick forces a clear red/orange accent.
- Quiet hi-hats and backing vocals cannot hijack the whole keyboard colour.
- Rare level jumps, short white clicks, and musical transitions are preserved.

The 3-zone layout adds **3-Zone Bands**: bass lights the left zone, mids the
centre, and highs the right. A bright wave front sweeps left → centre → right,
so the keyboard shows motion instead of one averaged colour.

### 🖥️ Screen Sync

- Captures the screen at a configurable frame rate using a reusable GDI bitmap.
- Selects a large, bright, crisp colour instead of averaging the whole image.
- Ignores tiny logos and small highlights.
- Supports normal colour scenes and near-black cinematic scenes.
- **Dark-scene rule:** a nearly all-black frame turns the backlight fully off.
  Black scenes with white text or subtitles use low, literal white levels.
- The 3-zone layout can sample the left, centre, and right thirds of the screen
  independently and send each colour to the matching keyboard zone or OpenRGB
  device.

Screen Sync works with YouTube, local video, games, and normal desktop content.
It does **not** bypass DRM, HDCP, or protected video paths. If protected content
appears black, use Audio Sync instead.

### ⌨️ Typing reactions

- **Off** — no keyboard reaction while typing.
- **On** — a short white flash on key presses.
- **Always On** — the default; key presses briefly raise the current mode and
  settle back after roughly 0.8 seconds.

Typing reactions preserve independent zone colours. They never interrupt Audio
Sync or Screen Sync, and they work with the 3-zone effects.

### 🔗 Other RGB devices through OpenRGB

LapRGB can mirror its current lighting to every device that
[OpenRGB](https://openrgb.org/) is already controlling:

- Optional and off by default.
- OpenRGB must be running with its **SDK Server** enabled.
- Default address: `127.0.0.1:6742`.
- The bridge runs on a background thread with a latest-colour queue, so a slow
  or stopped server never stalls the lighting engine.
- Lazy reconnect after OpenRGB starts, stops, or restarts.
- **Colour layout: Auto** splits the current left/centre/right colours across
  each OpenRGB device's LEDs in 3-zone mode. On a single-zone laptop, this lets
  a keyboard, strip, fan, or mouse show the full multi-colour effect.
- Choose **Single colour** if a device's LED order makes the split look wrong.
- Device colours are applied with `set_colors` when per-LED control is
  available, with a safe solid-colour fallback.

In the app: **Settings → Other RGB devices (OpenRGB)**. Turn it on, keep the
server address, choose a colour layout, and press **Save & test**.

### 🖥️ Tray and startup

- Closing the main window keeps LapRGB running in the system tray.
- The tray menu can reopen the window, change modes, or exit cleanly.
- A per-user scheduled task starts LapRGB **elevated, minimized, and tray-only**
  at Windows sign-in.
- No UAC prompt is shown at sign-in after the initial setup.

---

## 🧩 3-zone setup (experimental)

The 3-zone layout uses the CLEVO `CLEVO_GET.SetKBLED` WMI method with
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

You can force the 3-zone layout on a single-zone laptop. The laptop keyboard
then shows the average of the three colours, while OpenRGB devices can receive
the separate zone colours. Choose **Single-zone** in Settings if you do not need
the extra controls.

To try the 3-zone layout without changing your saved setting:

```bat
python main.py --layout triple
```

---

## 💛 Support

LapRGB is free and every feature works without donating. There is no first-run
nag, no fake deadline, and no blocked feature.

If LapRGB has made your setup better, you can scan the QR below with GPay,
PhonePe, Paytm, or any UPI app:

<p align="center">
  <img src="assets/support-upi-qr.png" alt="Scan to support LapRGB via UPI" width="220">
</p>

**UPI payments are India-only.** International cards are not accepted. The QR
uses a UPI handle; it does not publish a phone number, balance, or payment
screenshot. You can also read [SUPPORT.md](SUPPORT.md).

---

## 📥 Download and run

1. Open the **Releases** page.
2. Download **`LapRGB.exe`**. There is only one build for both layouts.
3. Run it once and approve the administrator prompt.
4. LapRGB detects the keyboard layout automatically. Change it later in
   **Settings → Device setup** if needed.
5. The app creates its per-user startup task and starts in the tray.
6. Right-click the tray icon to open the window or exit.

The release is a self-contained PyInstaller build. Python is not required to
run it. See [CHANGELOG.md](CHANGELOG.md) for release notes.

### Windows requirements

- Windows 10 or Windows 11, 64-bit
- Administrator permission for direct keyboard control
- A built-in RGB keyboard supported by the CLEVO engine (see
  [COMPATIBILITY.md](COMPATIBILITY.md))
- OpenRGB (optional) if you want to match other RGB devices

The 3-zone layout additionally requires a 3-zone keyboard and `CLEVOMOF.dll`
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
```

Output:

```text
dist\LapRGB.exe
```

`run_debug.bat` starts the source version without elevation. `run.vbs` starts
the built app with one UAC prompt.

### 🧪 Offline tests

No physical keyboard, OpenRGB server, or audio device is required:

```bat
python tools\test_screen_mapping.py
python tools\test_adaptive_mapping.py
python tools\test_zone_effects.py
python tools\test_keyboard_zones.py
python tools\test_openrgb_sync.py
python tools\test_ui_smoke.py
set LAPRGB_TEST_LAYOUT=triple && python tools\test_ui_smoke.py
```

---

## 🗂️ Project layout

```text
main.py                    Entry point, auto-detection, runtime layout
main.spec                  The one PyInstaller definition
rgbapp/                    UI, effects, keyboard, audio, screen, tray, settings
rgbapp/openrgb_sync.py     Optional OpenRGB SDK bridge with zone splitting
assets/                    Application icon and support QR
tools/                     Offline mapping, analysis, and test utilities
CLEVO_KeyboardColour.exe   Official upstream hardware engine (1.26.1208)
CLEVOMOF.dll               WMI support library for 3-zone keyboards
InsydeDCHU.dll             Single-zone vendor support library
COMPATIBILITY.md           Requirements, model IDs, and engine update policy
```

The app stores settings and logs in:

```text
%LOCALAPPDATA%\LapRGB\
```

Set `LAPRGB_DATA_DIR` to use a portable data folder for testing.

---

## 📌 Notes and limitations

- One app supports single-zone and 3-zone layouts; the keyboard itself decides
  whether three physical zones are available.
- The 3-zone layout controls three zones, **not per-key RGB**. The upstream
  protocol has no per-key addressing.
- 3-zone hardware testing was not possible during this release. Treat that path
  as experimental until it is confirmed on your model.
- The OpenRGB bridge requires an existing OpenRGB installation and SDK server.
  LapRGB does not install, launch, or configure OpenRGB.
- LED order varies between devices. Use **Single colour** for OpenRGB devices
  whose split layout looks wrong.
- The app is designed to stay lightweight: one-threaded numerical libraries, a
  reusable screen capture buffer, cached FFT tables, and throttled tray updates.
- The in-app update check reports upstream releases but does not download
  binaries. Bundled engine updates and the model list are maintained in this
  repository; see [COMPATIBILITY.md](COMPATIBILITY.md).
- No DRM bypass or content-protection workaround is included.

---

## 🏆 Credits

- **Gagan** — project author, testing, and hardware validation.
- **OpenCode / AI pair-programming** — implementation assistance.
- **[DeviceIoControl](https://github.com/DeviceIoControl/CppKeyboardColour)** —
  official CLEVO Keyboard Colour engine.
- **[silent-ram](https://github.com/silent-ram/ClevoLEDKeyboardControl)** —
  keyboard protocol reference.
- **[jath03 / openrgb-python](https://github.com/jath03/openrgb-python)** —
  optional OpenRGB SDK client library.
- The Python, NumPy, SoundDevice, MSS, Pillow, pystray, and Tkinter communities.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled components.

---

## 📄 License

The original LapRGB source code is released under the MIT License. See
[LICENSE](LICENSE).

Third-party binaries and libraries remain subject to their own terms. In
particular, the bundled CLEVO engine was obtained from its upstream project and
is not covered by LapRGB's MIT license.
