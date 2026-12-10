# LapRGB

**A modern, tray-first RGB keyboard controller for single-zone CLEVO / Tongfang laptops.**

LapRGB is a Windows desktop app built around the official **CLEVO Keyboard Colour** engine. It adds a polished Tkinter interface, music-reactive lighting, screen-sync lighting, typing reactions, a tray icon, and elevated sign-in startup without the usual UAC prompt.

**Publisher / author:** Gagan ([@gaganajeet184-commits](https://github.com/gaganajeet184-commits))  
**Built with:** AI pair-programming assistance from OpenCode.

> Independent community project. Not affiliated with CLEVO, Acer, Tongfang, DeviceIoControl, or silent-ram.

---

## Built on the CLEVO Keyboard Colour engine

LapRGB is a front-end and hardware integration layer built on top of the official engine from:

**[DeviceIoControl / CppKeyboardColour](https://github.com/DeviceIoControl/CppKeyboardColour)**

The engine binary is bundled with the release and is used as the hardware control layer. The keyboard protocol reference is:

**[silent-ram / ClevoLEDKeyboardControl](https://github.com/silent-ram/ClevoLEDKeyboardControl)**

The app ships with engine version **1.26.1126**. LapRGB's update check follows the official engine releases. Some newer engine releases only add support for additional laptop models or translations; those changes are not required for the Acer Aspire A715-79G.

LapRGB itself is not a fork of either project. It is an independent Windows app that uses the engine and protocol information.

---

## Tested hardware

- **Acer Aspire A715-79G** (CLEVO/Tongfang single-zone RGB keyboard)
- Windows 11 x64
- Single-zone lighting only

The engine may support other CLEVO/Tongfang models, but LapRGB's presets and screen/audio tuning are primarily tested on the A715-79G.

---

## Features

### Lighting modes

- Solid colour
- Breathe and Fresh Breathe
- Colour Transform
- Blink, Heartbeat, and other classic effects
- Random / ambient effects with a musical character
- Tray-only operation with a live colour preview

### Adaptive Audio Sync

LapRGB listens to the current Windows playback and reacts to the whole song instead of only the loudest instant:

- Bass drives warm reds and oranges.
- Mids drive greens and cyans.
- Highs drive blues, violets, magentas, and pinks.
- A detected kick forces a clear red/orange accent.
- Quiet hi-hats and backing vocals cannot hijack the whole keyboard colour.
- Rare level jumps, short white clicks, and musical transitions are preserved.

### Screen Sync

- Captures the screen at a configurable frame rate using a reusable low-memory GDI bitmap.
- Selects a large, bright, crisp colour from the frame instead of averaging the whole image.
- Ignores tiny logos and small highlights.
- Supports normal colour scenes and near-black cinematic scenes.
- **Dark-scene rule:** a nearly all-black frame turns the backlight fully off. Black scenes with white text or subtitles use low, literal white brightness levels, with tiny text kept at level 1.
- Dark-scene levels are intentionally not reduced by the normal Screen Sync brightness slider.

Screen Sync works with YouTube, local video, games, and normal desktop content. It does **not** bypass DRM, HDCP, or protected video paths; if protected content appears black, use Audio Sync instead.

### Typing reactions

- **Off** — no keyboard reaction while typing.
- **On** — a short white flash on key presses.
- **Always On** — the default; key presses briefly raise the current mode to level 4 and settle back after roughly 0.8 seconds.

Typing reactions never interrupt Audio Sync or Screen Sync.

### Tray and startup

- Closing the main window keeps LapRGB running in the system tray.
- The tray menu can reopen the window, change modes, or exit cleanly.
- A per-user scheduled task starts LapRGB **elevated, minimized, and tray-only** at Windows sign-in.
- No UAC prompt is shown at sign-in after the initial setup.

---

## Support LapRGB

If LapRGB is useful to you, you can buy me a coffee through **GitHub Sponsors**:

**https://github.com/sponsors/gaganajeet184-commits**

GitHub Sponsors is the only donation method used by this project. Payments are handled by GitHub (one-time or monthly), and payouts are made through Stripe. This keeps everything on GitHub without a separate donation site.

The repository's `.github/FUNDING.yml` also enables a Sponsor button on GitHub once the Sponsors profile is active.

The app also has a quiet, non-modal thank-you reminder that can appear after several launches. It never blocks the app, disappears on its own, can be snoozed, and has a permanent **Don't ask again** option. It is not shown on first run.

---

## Download and run

1. Open the **Releases** page and download `LapRGB.exe`.
2. Run it once and approve the administrator prompt.
3. The app creates its per-user startup task and starts in the tray.
4. Right-click the tray icon to open the window or exit.

The release is a self-contained PyInstaller build. Python is not required to run it.

### Windows requirements

- Windows 10 or Windows 11, 64-bit
- Administrator permission for direct keyboard control
- The laptop's built-in keyboard lighting must be supported by the CLEVO engine

---

## Build from source

Python 3.13 is recommended.

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-build.txt
build.bat
```

The output is `dist\LapRGB.exe`.

`run_debug.bat` starts the source version without elevation. `run.vbs` starts the built app with one UAC prompt.

---

## Project layout

```text
main.py              Application entry point and single-instance guard
main.spec            PyInstaller build definition
rgbapp/              UI, effects, audio analysis, screen capture, tray, settings
assets/              Application icon
tools/               Offline mapping and analysis utilities
CLEVO_KeyboardColour.exe   Official upstream hardware engine
CLEVOMOF.dll         Engine support library
GetProductID64.dll   Vendor support library
InsydeDCHU.dll       Vendor support library
```

The app stores settings and logs in:

```text
%LOCALAPPDATA%\LapRGB\
```

Set `LAPRGB_DATA_DIR` to use a portable data folder for testing.

---

## Notes

- LapRGB controls single-zone keyboards only. Per-key and per-zone effects are intentionally out of scope.
- The app is designed to stay lightweight: one-threaded numerical libraries, a reusable screen capture buffer, cached FFT tables, and throttled tray updates.
- The engine update check can show a newer upstream release that only adds support for other models. It is safe to skip on the A715-79G.
- No DRM bypass or content-protection workaround is included.

---

## Credits

- **Gagan** — project author, testing, and hardware validation.
- **OpenCode / AI pair-programming** — implementation assistance.
- **[DeviceIoControl](https://github.com/DeviceIoControl/CppKeyboardColour)** — official CLEVO Keyboard Colour engine.
- **[silent-ram](https://github.com/silent-ram/ClevoLEDKeyboardControl)** — keyboard protocol reference.
- The Python, NumPy, SoundDevice, MSS, Pillow, pystray, and Tkinter communities.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled components.

---

## License

The original LapRGB source code is released under the MIT License. See [LICENSE](LICENSE).

Third-party binaries and libraries remain subject to their own terms. In particular, the bundled CLEVO engine was obtained from its upstream project and is not covered by LapRGB's MIT license.
