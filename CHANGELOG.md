# 📝 Changelog

## 2.4.2 - 25 December 2026

### Fixed

- **Controller lightbar stays in sync during gameplay:** direct DualShock 4 sync now re-asserts the current colour about 10 times a second even when the lighting frame has not changed, instead of writing only on colour changes. DS4Windows and games can no longer leave the lightbar on a stale colour while the controller is being used.
- **OpenRGB controller keepalive:** while a frame is static, the OpenRGB bridge re-sends it only to controller/gamepad devices so their lightbars stay in sync; keyboards, fans, strips and other hardware are still written only when the colour changes. A failed controller keepalive now drops the connection and reconnects automatically instead of pausing the bridge.
- **DS4Windows virtual DualShock 4 labelling:** the ViGEmBus virtual controller is identified by its device parent chain and labelled `(virtual)` / `(DS4Windows virtual)` in the Devices page, while LapRGB keeps writing to both the physical controller and the virtual pad (whose lightbar output DS4Windows forwards to the real controller).

## 2.4.1 - 22 December 2026

### 🐛 Fixed

- **Windows Automatic accent & slideshow matching:** read Windows Explorer's active `AccentPalette` (instead of stale DWM `ColorizationColor`) *before* decoding the wallpaper whenever **Automatic accent colour** (`AutoColorization = 1`) is enabled, so the keyboard and LED strips stay in sync with Windows' Quick Settings / taskbar accent across slideshows with lower CPU/RAM overhead.
- **Soft theme accent lifting & startup follow:** lift low-chroma system theme accents (e.g. steel blue `#6A748F`) cleanly onto vivid LEDs while keeping washed-out wallpaper pixels muted, ensure `AutoColorization = 1` is enabled once on startup when follow mode is already active, and preserve manual solid colour picks until the wallpaper or theme signature actually changes.

## 2.4.0 - 22 December 2026

### ✨ Added

- **Per-device colour calibration** in **Devices → Adjust**: each keyboard, Bluetooth strip, controller and OpenRGB device can have its own colour profile (red/green/blue gain, gamma, hue shift and saturation) layered on top of the global calibration. Profiles are stored by stable device key, so a second mouse or strip never inherits another device's correction.
- **Guided calibration wizard** ("What colour do you see?"): four steps (White, Yellow, Forest Green, Indigo/Violet) with a live keyboard preview, Subtle / Normal / Strong strength, and cancel that restores the previous profile.
- **Wallpaper & theme colour match** on the Solid Colour page:
  - **Match Wallpaper / Theme** samples the current Windows wallpaper, picks its dominant colour and cleans it up for the keyboard LEDs. A black-and-white picture falls back to the Windows accent colour or solid desktop background.
  - **Follow wallpaper / theme changes** watches for wallpaper slideshow and theme changes and updates the solid colour automatically (checked every 15 seconds, and only while enabled).
  - Matching also turns on Windows **Automatic accent colour** so the Windows theme, wallpaper and keyboard share one colour.
- Offline tests for the new features: `tools/test_device_calibration.py`, `tools/test_theme_colour.py` and the UI smoke test.

### 🔄 Changed

- Settings schema is now `9` (adds `wallpaper_follow` and per-device calibration storage; older settings files load without changes).

## 2.3.1 - 20 December 2026

### 🐛 Fixed

- **Screen Sync green/dominant accuracy:** lowered the vivid brightness floor (`mx >= 72`), grouped vivid hue scoring into 24 whole-hue bins with balanced `sat * sqrt(value)` weights, and prevented tiny `<4%` bright UI/taskbar icons (such as Edge/Word/PowerShell icons) from hijacking a large forest-green or matrix-green UI/scene into blue.

## 2.3.0 - 20 December 2026

### ✨ Added

- **Global keyboard shortcuts** in **Settings → Keyboard shortcuts** (`RegisterHotKey` with 0% idle CPU and no keystroke hooking):
  - `Ctrl+Alt+A` — Toggle Audio Sync
  - `Ctrl+Alt+S` — Toggle Screen Sync
  - `Ctrl+Alt+Space` — Cycle solid preset colours in order
  - `Ctrl+Alt+Z` — Cycle patterns / effects in order
  - Every shortcut can be rebound, cleared, or reset to defaults (note: Windows does not expose the laptop hardware `Fn` key to apps, so defaults use `Ctrl+Alt`).
- **Gaming / low-overhead mode** (on by default in **Settings → Startup & window**): sets `BELOW_NORMAL` process priority so games always get CPU first, trims unused working-set RAM after startup and when hiding to the tray, throttles static-colour loop wakeups to 2 Hz, and backs off background PnP/HID device scans to 180 seconds while hidden in the tray.
- **Devices page** for the laptop keyboard and every reachable RGB/peripheral
  type: auto-detected Windows PnP/HID LampArray devices, direct controllers,
  OpenRGB hardware and the optional Bluetooth strip in one card grid. Includes
  large drawn icons, right-click actions, per-device Adjust dialogs, an
  Add RGB device catalog, 20-second background detection and per-device
  OpenRGB pause / controller brightness controls.

- Optional **Bluetooth LED strip** bridge for compatible whole-strip BLE
  controllers. Includes scan, protocol auto-detection, test colour, and
  effect/screen/audio mirroring.
- Effect glyphs in the picker and tray menu (for example 🔥 Fire and 🚨 Police).
- **Direct DualShock 4 lightbar sync** over USB and Bluetooth. It is detected
  automatically, needs no OpenRGB server, has Test red / Rescan controls, and
  averages 3-zone frames for the single lightbar.
- **Custom tray effect shortcuts.** Right-click the tray icon → Effects →
  Choose tray effects. Colour Wave is included by default, and every effect can
  be selected or removed without changing the full Effects page.
- A main-window screenshot and ☕ coffee wording in the public README.
- "One app. Every RGB you own." marketing copy and controller documentation.

### 🔄 Changed

- Device discovery now merges Windows PnP, HID LampArray, direct controller,
  OpenRGB and BLE sources, classifies them by type, and hides the Windows DS4
  duplicate when a direct controller card is present.

- OpenRGB now makes one connection attempt and then pauses. It no longer retries
  forever when OpenRGB is missing or its SDK server is stopped. Press
  **Save & test** to try again.
- Turning OpenRGB sync on with no reachable server now shows a clear warning and
  turns the option back off.
- Changing the OpenRGB colour layout no longer puts an "updated" status message
  in the header; it is just a saved preference.

### 🐛 Fixed

- Screen Sync no longer snaps stormy grey-blue, foggy grey, or warm brown
  scenes into dark olive green; low-saturation shades keep their sampled tone
  and Olive matching is restricted to genuine yellow-green hues.
- The tray Effects menu now includes Colour Wave instead of a fixed list that
  stopped at eight effects.
- The app logo letter follows the app identity instead of always showing `L`.

### 🧪 Verification pending

- The BLE strip adapters are included as a preview until the retail controller
  is physically inspected. The Gesto listing may also describe a Wi-Fi/Smart Life
  variant; only BLE controllers are supported by this bridge.

- Generic Windows PnP classification is covered by synthetic rows; no physical
  external keyboard, mousepad, headset, AIO, motherboard, RAM or GPU with RGB
  was available for full end-to-end validation. OpenRGB remains the control
  path for those devices.

## 2.2.0 - 11 December 2026

### ✨ Added

- **One unified download:** `LapRGB.exe` now contains both the single-zone and
  3-zone lighting layouts.
- **Runtime auto-detection** for single-zone and 3-zone keyboards, with a
  per-device override in **Settings → Device setup**.
- **3-zone lighting on single-zone laptops:** the keyboard shows the averaged
  colour while OpenRGB devices can receive the separate left/centre/right
  colours.
- **OpenRGB zone splitting:** external devices can mirror a left-to-right blend
  of the keyboard zones, with a **Single colour** fallback for unusual LED
  layouts. The bridge uses per-LED `set_colors` when available.
- Optional **UPI QR support** asset for Indian payers. The QR is shown in the
  app's About page and in `README.md` / `SUPPORT.md`; no phone number, balance,
  screenshot, or UPI ID text is published.
- `--layout auto|single|triple` command-line override for testing.
- Legacy `%LOCALAPPDATA%\LapRGB3Zone` settings are copied into the main
  `%LOCALAPPDATA%\LapRGB` folder once, if the main folder is empty.

### 🔄 Changed

- The app, data folder, startup task, mutex, tray ID, installer, and release
  asset are now a single **LapRGB** identity.
- The 3-zone UI, effects, Audio Sync bands, and Screen Sync zones are selected
  at runtime instead of by a compile-time edition flag.
- `main.py` is the only entry point; `main_3zone.py`, `LapRGB-3Zone.spec`,
  `build_3zone.bat`, and `version_info_3zone.txt` were retired.
- Release assets now contain one EXE, not a separate 3-zone build.
- Documentation presents LapRGB as one all-in-one app with two lighting
  layouts, not two editions.
- OpenRGB help text now explains Auto / Single colour / Split left → right.

### 🐛 Fixed

- The support QR window can be closed and reopened without leaving a stale
  window reference.
- Saved single-zone layouts no longer restore 3-zone-only modes that the UI
  cannot display.
- OpenRGB solid-colour fallback no longer stops the bridge when one device
  rejects per-LED colours.

## 2.1.0 - 10 December 2026

### ✨ Added

- Experimental 3-zone build with independent left, centre, and right zones,
  zone effects, three-zone Screen Sync, and three-zone Audio Sync bands.
- Optional **OpenRGB SDK bridge**. LapRGB can mirror its current keyboard colour
  to devices already managed by OpenRGB.
- Left-to-right travelling audio wave for the 3-zone path.
- Full compatibility and prerequisites reference in `COMPATIBILITY.md`.
- Offline engine update checker and a weekly GitHub Actions check for new
  upstream engine releases or model IDs.

### 🔄 Changed

- Bundled CLEVO Keyboard Colour engine updated to **1.26.1208**, including the
  new CLEVO NP70RXX model ID `0xA552`.
- 3-zone hardware control uses the CLEVO `CLEVO_GET.SetKBLED` WMI method when
  available, with DLL/CLI fallback.
- The retired `GetProductID64.dll` is no longer bundled.

### 🐛 Fixed

- Screen-zone averaging could crash on some frames.
- Stale screen-zone colours could remain after stopping Screen Sync.
- Power-off state could be defeated by a stale colour send cache.
- WMI power colour caching and OpenRGB package lookup were tightened.

## 2.0.0 - 10 December 2026

- First public release.
- Single-zone RGB control, effects, Adaptive Audio Sync, Screen Sync, typing
  reactions, tray operation, and elevated minimized startup.
- Tested on the Acer Aspire A715-79G.
