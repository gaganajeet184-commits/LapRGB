# LapRGB

**🌈 One app. Every RGB you own.**

LapRGB brings the RGB you already own into one setup: your laptop keyboard, a
DualShock 4 lightbar, and the devices you manage in OpenRGB. Build patterns and
waves, react to your screen or your music, and keep the lighting matched — all
from one lightweight tray app.

<p align="center">
  <img src="assets/screenshot.png" alt="LapRGB main window with the Effects page open" width="860">
</p>

**✨ One app, every layout:** the same `LapRGB.exe` auto-detects single-zone and
3-zone keyboards. You can switch the lighting layout yourself in **Settings →
Device setup**, even when the hardware supports the other mode.

**🧩 Not five utilities in a trench coat:** keyboard control, patterns, waves,
Screen Sync, Audio Sync, typing reactions, direct DualShock 4 lightbar sync,
custom tray effects and OpenRGB device matching are built in.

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
| 🎮 DualShock 4 lightbar | Detected over USB or Bluetooth and mirrored directly, with no OpenRGB server required |
| 🔗 OpenRGB devices | Keyboard colours are mirrored or split across devices OpenRGB already controls |
| Devices page | One card per keyboard, controller, mouse, headset, strip, cooler, motherboard, RAM, GPU and other detected light |
| 💡 Bluetooth LED strip | An optional Gesto-style BLE strip mirrors the current colour or effect |

LapRGB controls the laptop's built-in RGB keyboard and can drive a Sony
DualShock 4 lightbar directly. It does not add per-key RGB or control arbitrary
USB keyboards directly. Other RGB hardware is reached through OpenRGB, which
requires OpenRGB to be running with its SDK server enabled. The Bluetooth strip
is a separate, optional output and is still being hardware-validated.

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

### 🎨 Wallpaper & theme match

- **Match Wallpaper / Theme** on the Solid Colour page turns on Windows
  **Automatic accent colour** (`AutoColorization = 1`) and matches Windows'
  `AccentPalette` theme colour first (without needing to decode the wallpaper
  image), so the Windows theme, wallpaper and keyboard stay on the same colour
  even as slideshows change.
- If Automatic accent is off or unavailable (or the accent is neutral), it falls
  back to sampling the wallpaper or solid desktop background and cleaning the
  colour up for the keyboard LEDs.
- **Follow wallpaper / theme changes** watches for wallpaper slideshow and theme
  changes and updates the colour automatically. It checks every 15 seconds and
  only while the option is enabled.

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

### ⌨️ Global keyboard shortcuts & gaming-safe overhead

- **Global hotkeys anywhere** (even in tray mode or full-screen games) via Windows `RegisterHotKey` with zero idle CPU usage:
  - `Ctrl+Alt+A` — Toggle Audio Sync
  - `Ctrl+Alt+S` — Toggle Screen Sync
  - `Ctrl+Alt+Space` — Cycle solid colours in order
  - `Ctrl+Alt+Z` — Cycle patterns / effects in order
  - Customisable, clearable, and resettable in **Settings → Keyboard shortcuts** (hardware `Fn` is handled in laptop EC firmware and not sent to Windows, so defaults use `Ctrl+Alt`).
- **Gaming / low-overhead mode** (enabled by default): runs LapRGB at below-normal Windows priority so games keep full CPU scheduling, trims unused working-set RAM in the tray, and backs off idle/background loops so lighting never steals frame time.

### 🔗 Devices page: every light in one place

The **Devices** page is the central hardware view. It merges the laptop
keyboard, direct controllers, OpenRGB devices, an optional Bluetooth strip and
Windows device discovery into one card grid:

- **Automatic Windows detection:** Windows PnP and HID LampArray are scanned in
  the background, then classified as keyboard, mouse, mousepad, headset,
  speaker, microphone, controller, strip, cooler, fan, motherboard, memory, GPU,
  lighting or generic USB/HID. The scan refreshes every 20 seconds and can be
  forced with **Rescan devices**.
- **Device-type sections:** Keyboard, Controllers, Mice & mousepads, Audio,
  Lighting strips & lights, Cooling & internal components, and Other USB/HID
  lighting. Empty sections explain the normal connection path instead of
  disappearing.
- **Large drawn icons, right-click actions and Adjust dialogs:** every card has
  a context menu for rescanning, pausing, testing or opening the relevant setup
  page. **Add RGB device** lists every supported type with the right next step.
- **Honest status:** a device whose Windows driver is present is shown as
  *Driver present*, not as directly controllable. LapRGB explains that OpenRGB
  or the vendor app is the control path unless a direct protocol exists.
- **Per-device controls:** OpenRGB devices can be paused individually without
  stopping the whole bridge; the DualShock 4 has its own brightness slider.
- **No fake RGB support:** detection only means Windows can see the hardware.
  OpenRGB remains the broad path for internal motherboards, RAM, GPUs, AIO
  pumps, fans and third-party peripherals.

### 🔗 Other RGB devices through OpenRGB

LapRGB can mirror its current lighting to every device that
[OpenRGB](https://openrgb.org/) is already controlling:

- Optional and off by default.
- OpenRGB must be running with its **SDK Server** enabled.
- Default address: `127.0.0.1:6742`.
- The bridge runs on a background thread with a latest-colour queue, so a slow
  or stopped server never stalls the lighting engine.
- Controller devices receive the current frame about 10 times a second even
  when the colour is static, keeping their lightbars in sync during gameplay;
  all other OpenRGB hardware is still written only when the colour changes.
  If a controller keepalive fails, the bridge drops the connection and
  reconnects automatically.
- A DS4Windows virtual DualShock 4 reported by OpenRGB is marked
  **(DS4Windows virtual)** on the Devices page so the physical and virtual
  entries are easy to tell apart.
- A failed initial connection is tried once, then paused. LapRGB does not poll
  or retry in the background; start OpenRGB and press **Save & test** to
  reconnect.
- **Colour layout: Auto** splits the current left/centre/right colours across
  each OpenRGB device's LEDs in 3-zone mode. On a single-zone laptop, this lets
  a keyboard, strip, fan, or mouse show the full multi-colour effect.
- Choose **Single colour** if a device's LED order makes the split look wrong.
- Device colours are applied with `set_colors` when per-LED control is
  available, with a safe solid-colour fallback.

In the app: **Settings → Other RGB devices (OpenRGB)**. Turn it on, keep the
server address, choose a colour layout, and press **Save & test**.

### 🎮 Direct controller lightbar (DualShock 4)

A controller should not need a second app just to change colour. LapRGB detects
a Sony DualShock 4 over USB or Bluetooth and writes its lightbar directly over
Windows HID:

- Turn it on in **Settings → Controller lightbar (direct)**. It is enabled by
  default when a supported controller is present.
- **Test red** sends one safe colour and then restores the current frame.
- **Rescan** looks again after reconnecting the controller.
- 3-zone effects are averaged for the single lightbar.
- The current lightbar colour is re-asserted about 10 times a second even while
  the frame is static, so DS4Windows or a game rewriting the lightbar during
  play cannot leave it on a stale colour.
- When DS4Windows is running, its virtual DualShock 4 on ViGEmBus is shown as
  **DualShock 4 (virtual)** and written alongside the real controller.
  DS4Windows forwards those lightbar writes to the physical pad, which keeps
  its own rumble/output reports carrying LapRGB's colour.
- A disconnected controller, a locked HID handle, or a game writing to the
  lightbar never blocks keyboard lighting.
- DualShock 4 is the verified direct path today. Other controllers and RGB
  devices remain available through OpenRGB.

### 💡 Bluetooth LED strip (optional preview)

LapRGB can also mirror the keyboard's current colour or effect to a compatible
whole-strip Bluetooth LED controller, such as the Gesto 5 V USB strip family:

- Scan from **Settings → Bluetooth LED strip**, choose the device, and press
  **Save & connect**.
- **Auto protocol** first tries the common Triones / Happy Lighting service
  (`FFD5` / `FFD9`) and then the ELK-BLEDOM / Lotus Lantern service (`FFF0` /
  `FFF3`). You can also select a protocol manually.
- The strip is treated as one lighting zone. A 3-zone keyboard frame is
  averaged before it is sent, so the strip follows the overall look rather than
  trying to reproduce a three-zone gradient.
- **Test red** sends one harmless solid-colour frame so you can confirm the
  controller responds before enabling sync.
- The sync worker runs at about 18 updates per second, keeps only the newest
  colour, and reconnects after a drop without blocking the keyboard engine.
- Bluetooth is optional. A missing BLE adapter, a controller that only supports
  Wi-Fi/Smart Life, or a vendor-specific protocol will show a clear status
  message instead of affecting keyboard control.

> **Hardware note:** the Gesto listing mixes Bluetooth and Wi-Fi/Smart Life
> marketing images. This feature supports BLE controllers only. If the supplied
> controller is Wi-Fi/Tuya-based, use its own app; LapRGB will not pretend a BLE
> device was found. The BLE adapters are included as a preview until the exact
> retail unit is physically verified.

### 🖥️ Tray and startup

- Closing the main window keeps LapRGB running in the system tray.
- The tray menu can reopen the window, change modes, or exit cleanly.
- **Colour Wave is in the tray Effects menu by default.** Right-click the tray
  icon → **Effects → Choose tray effects…** to pick exactly which effects are
  shown. The full Effects page is unchanged.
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

## ☕ Support

LapRGB is free and every feature works without donating. There is no first-run
nag, no fake deadline, and no blocked feature.

If LapRGB has made your setup better, you can buy me a coffee ☕ by scanning the
QR below with GPay, PhonePe, Paytm, or any UPI app:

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
- A Sony DualShock 4 (optional) for direct lightbar sync; no extra driver or app
  is needed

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
python tools\test_device_discovery.py
python tools\test_openrgb_sync.py
python tools\test_direct_rgb.py
python tools\test_ble_strip.py
python tools\test_device_calibration.py
python tools\test_shortcuts.py
python tools\test_theme_colour.py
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
rgbapp/device_discovery.py Windows PnP, HID LampArray and device classification
rgbapp/direct_rgb.py       Direct DualShock 4 lightbar bridge over USB/Bluetooth
rgbapp/ble_strip.py        Optional Bluetooth LED-strip bridge and protocol adapters
assets/                    Icon, app screenshot, and support QR
tools/                     Offline mapping, analysis, probe, and test utilities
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
  LapRGB does not install, launch, or configure OpenRGB. If the server is not
  reachable, sync turns itself off instead of retrying forever.
- Direct controller sync currently supports the Sony DualShock 4 over USB and
  Bluetooth. It does not create a virtual controller, read game input, or change
  rumble settings; it only writes the lightbar colour. If DS4Windows' virtual
  DualShock 4 is already present, LapRGB writes to it as well so DS4Windows
  keeps forwarding the same colour.
- The Bluetooth strip bridge is BLE-only and remains a preview until the retail
  controller is physically verified.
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
- **[trezor / cython-hidapi](https://github.com/trezor/cython-hidapi)** — HID
  enumeration for direct controller support.
- The Python, NumPy, SoundDevice, MSS, Pillow, pystray, hidapi, and Tkinter
  communities.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled components.

---

## 📄 License

The original LapRGB source code is released under the MIT License. See
[LICENSE](LICENSE).

Third-party binaries and libraries remain subject to their own terms. In
particular, the bundled CLEVO engine was obtained from its upstream project and
is not covered by LapRGB's MIT license.
