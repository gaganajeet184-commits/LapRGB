# 📜 Changelog

## 2.1.0 - 10 December 2026

### ✨ Added

- Experimental **LapRGB 3-Zone** edition with independent left, centre and right
  zones, zone effects, three-zone Screen Sync and three-zone Audio Sync bands.
- Optional **OpenRGB SDK bridge** in both editions. LapRGB can mirror its current
  keyboard colour to devices already managed by OpenRGB.
- Left-to-right travelling audio wave for the 3-zone edition.
- Full compatibility and prerequisites reference in `COMPATIBILITY.md`.
- Offline engine update checker and a weekly GitHub Actions check for new
  upstream engine releases or model IDs.
- README now presents LapRGB as an all-in-one RGB control and syncing app for
  CLEVO/Tongfang laptops.

### 🔧 Changed

- Bundled CLEVO Keyboard Colour engine updated to **1.26.1208**, including the
  new CLEVO NP70RXX model ID `0xA552`.
- README, third-party notices and hardware documentation now list the current
  engine version and the maintained model-ID table.
- Both editions keep separate settings, logs, startup tasks and single-instance
  guards.
- 3-zone hardware control uses the CLEVO `CLEVO_GET.SetKBLED` WMI method when
  available, with DLL/CLI fallback.
- The retired `GetProductID64.dll` is no longer bundled.
- Removed the previous donation links. No public payment page is configured, and
  no personal payment details are published.

### 🐛 Fixed

- Screen-zone averaging could crash on some frames.
- Stale screen-zone colours could remain after stopping Screen Sync.
- Power-off state could be defeated by a stale colour send cache.
- WMI power colour caching and OpenRGB package lookup were tightened.

## 🎉 2.0.0 - 10 December 2026

- First public release.
- Single-zone RGB control, effects, Adaptive Audio Sync, Screen Sync, typing
  reactions, tray operation and elevated minimized startup.
- Tested on the Acer Aspire A715-79G.
