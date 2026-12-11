# 📝 Changelog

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
