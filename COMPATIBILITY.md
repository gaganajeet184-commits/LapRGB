# 🧩 Compatibility and requirements

Last updated: 11 December 2026<br>
Bundled engine: **CLEVO Keyboard Colour 1.26.1208**<br>
Upstream release: [v1.26.1208](https://github.com/DeviceIoControl/CppKeyboardColour/releases/tag/v1.26.1208)

LapRGB is a front-end for the upstream **CLEVO Keyboard Colour** engine. Hardware
support comes from that engine and the laptop's own keyboard controller. LapRGB
does not add per-key RGB, and it does not replace a missing vendor WMI/ACPI
interface.

---

## 📋 Requirements

| Requirement | LapRGB |
|---|---|
| Operating system | Windows 10 or 11, 64-bit |
| Permissions | Administrator/UAC |
| Laptop | CLEVO/Tongfang-based with a supported RGB keyboard |
| Single-zone path | `InsydeDCHU.dll` (bundled) |
| 3-zone path | `CLEVOMOF.dll` registered for WMI (bundled copy included) |
| Keyboard layout | Auto-detected; user can override single-zone or 3-zone |
| Per-key RGB | Not supported |

Additional notes:

- The keyboard must be the laptop's built-in RGB keyboard. The engine controls
  the embedded controller, not a USB gaming keyboard.
- The 3-zone path needs the `CLEVO_GET` WMI class and `CLEVOMOF.dll`. Many
  laptops get this from the vendor's Control Center. LapRGB does **not** modify
  the registry automatically. If WMI is unavailable, the app falls back to the
  official command-line engine when it can.
- A single-zone laptop can still use the 3-zone lighting layout. The keyboard
  shows the averaged colour; OpenRGB devices can receive the separate zone
  colours.
- OpenRGB device matching is optional. It requires OpenRGB to be running with
  its SDK server enabled. OpenRGB is not bundled.
- Audio Sync needs a working Windows playback device. Screen Sync needs a
  desktop session and normal (non-protected) content.

---

## ✅ Verified hardware

| Device | Model ID | Keyboard | Status |
|---|---|---|---|
| Acer Aspire A715-79G | `0xA554` | Single-zone RGB | Tested by the maintainer on Windows 11 x64 |
| CLEVO P650RS-G | `0x6A01`, `0x6A02` | 3-zone RGB | Engine-supported; 3-zone layout awaiting physical validation |
| CLEVO P775TXX | `0x7709` | 3-zone RGB | Engine-supported; 3-zone layout awaiting physical validation |

Community test reports are welcome. Include the laptop model, model ID from
`CLEVO_KeyboardColour.exe --model`, Windows version, active lighting layout, and
whether the WMI path or CLI fallback was active.

---

## 🖥️ Models supported by the bundled engine

The following model IDs are listed by upstream release v1.26.1208. They are
recognised by the bundled engine; lighting layout and zone count still depend on
the exact laptop configuration.

| Model family | Model ID(s) | LapRGB notes |
|---|---|---|
| CLEVO P650RS-G | `0x6A01`, `0x6A02` | Treated as 3-zone |
| CLEVO NP50RXX | `0xA550` | Treated as single-zone |
| CLEVO NP50SXX | `0xA650` | Treated as single-zone |
| CLEVO NH70RXX | `0x5015` | Treated as single-zone |
| CLEVO NKNP50XX | `0x866D` | Treated as single-zone |
| CLEVO PC50DXX | `0x25A1` | Treated as single-zone |
| Acer/CLEVO A715XX | `0xA554` | Treated as single-zone; maintainer-tested |
| CLEVO CV15SX | `0x0157` | Treated as single-zone |
| CLEVO NP60SXX | `0xA553` | Treated as single-zone |
| CLEVO V360ENXX | `0x0353` | Treated as single-zone |
| CLEVO NP50PXX | `0x866C` | Treated as single-zone |
| CLEVO P775TXX | `0x7709` | Treated as 3-zone |
| CLEVO V175RXX | `0x2566` | Treated as single-zone |
| CLEVO V265RXX | `0x2564` | Treated as single-zone |
| CLEVO NP70RXX | `0x0156`, `0xA552` | Treated as single-zone |
| CLEVO W230SXX | `0x8535` | Treated as single-zone |
| CLEVO V370EXX | `0x0255` | Treated as single-zone |
| CLEVO V150RXX | `0x015A` | Treated as single-zone |
| CLEVO NP55HXX | `0x8511` | Treated as single-zone |
| CLEVO NP50RNX | `0x5630` | Treated as single-zone |

If your laptop reports a 3-zone keyboard but LapRGB labels it single-zone, first
choose **Settings → Device setup → 3-zone (experimental)** and restart. If that
does not work, open an issue with the model ID and WMI status. The zone
classification is kept in `rgbapp/constants.py`.

---

## 🔎 Check your model ID

Run the bundled engine as administrator:

```bat
CLEVO_KeyboardColour.exe --model
```

Compare the reported ID with the table above. `0x00000000` usually means the
machine is not a supported CLEVO/Tongfang design or Windows updates/WMI are not
working. A model ID of `0x00000000` cannot be added by LapRGB.

---

## 🔄 Keeping the engine and this list current

LapRGB bundles the official engine executable, not a fork. The compatibility
list and the in-app engine version are updated when upstream adds models or
fixes hardware handling.

1. Run the update checker:

   ```bat
   python tools\check_engine_update.py
   ```

2. If a newer release exists, download `CLEVO_KeyboardColour.zip` from the
   upstream release and verify its SHA-256 against the GitHub release metadata.
3. Replace `CLEVO_KeyboardColour.exe` and, when changed, the vendor DLLs.
4. Add any new model IDs to `SINGLE_ZONE_MODELS` or `TRIPLE_ZONE_MODELS` in
   `rgbapp/constants.py`.
5. Update `ENGINE_VERSION`, this file, `README.md`, and
   `THIRD_PARTY_NOTICES.md`.
6. Run the offline tests, both UI layout smoke tests, and rebuild `LapRGB.exe`.

The scheduled **Check upstream engine** workflow runs the same checker weekly
and opens a GitHub issue when a new upstream release is available. The in-app
**Check for engine updates** button reports the latest upstream release but does
not download or replace binaries automatically.

### 🔐 Bundled engine integrity

- Engine file: `CLEVO_KeyboardColour.exe`
- File version: `1.26.12.8`
- SHA-256: `8255D3DD0A29609B808D333821278C89AB5A31F139071F2CDB5BE0B4BB4D52C0`
- Upstream release ZIP SHA-256:
  `43BEBC8DE860BF5F6EC386E15252A113F8C884420C2BC4E953608F2C7E71714B`
