"""Application-wide constants, paths, palettes and effect metadata."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "LapRGB"
APP_VERSION = "2.0.0"
APP_TAGLINE = "Single-zone RGB keyboard control for CLEVO / Tongfang laptops"

ENGINE_NAME = "CLEVO Keyboard Colour"
ENGINE_VERSION = "1.26.1126"
ENGINE_REPO = "https://github.com/DeviceIoControl/CppKeyboardColour"
ENGINE_RELEASES = ENGINE_REPO + "/releases/latest"

PROTOCOL_REPO = "https://github.com/silent-ram/ClevoLEDKeyboardControl"
SUPPORT_URL = "https://github.com/sponsors/gaganajeet184-commits"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))

_data_override = os.environ.get("LAPRGB_DATA_DIR")
if _data_override:
    # Test/portable override: use this exact folder for settings and logs.
    DATA_DIR = Path(_data_override)
else:
    _data_root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    DATA_DIR = Path(_data_root) / "LapRGB"
LOG_DIR = DATA_DIR / "logs"
SETTINGS_FILE = DATA_DIR / "settings.json"
DIAGNOSTICS_FILE = DATA_DIR / "diagnostics.txt"
LOG_FILE = LOG_DIR / "app.log"


def resource_path(name: str) -> Path:
    """Find a bundled resource in the PyInstaller temp dir, next to the exe, or cwd."""
    candidates = [RESOURCE_DIR / name, BASE_DIR / name, Path.cwd() / name]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------

BG = "#0d0f13"
BG_ALT = "#11141a"
PANEL = "#151922"
CARD = "#1a1f2a"
CARD_HOVER = "#222938"
BORDER = "#2a3140"
TEXT = "#eef2f8"
MUTED = "#94a0b4"
DIM = "#667085"
ACCENT = "#4da3ff"
ACCENT_HOVER = "#6fb6ff"
SUCCESS = "#3ddc97"
WARNING = "#ffb84d"
DANGER = "#ff5c6c"
OFF = "#2b303b"

PRESETS: list[tuple[str, tuple[int, int, int]]] = [
    ("Red", (255, 0, 0)),
    ("Crimson", (255, 32, 72)),
    ("Orange", (255, 96, 0)),
    ("Amber", (255, 168, 0)),
    ("Gold", (255, 196, 0)),
    ("Yellow", (255, 224, 0)),
    ("Lime", (128, 255, 0)),
    ("Green", (0, 255, 64)),
    ("Mint", (0, 255, 170)),
    ("Cyan", (0, 224, 255)),
    ("Electric Blue", (0, 120, 255)),
    ("Blue", (0, 0, 255)),
    ("Indigo", (96, 0, 255)),
    ("Violet", (168, 0, 255)),
    ("Magenta", (255, 0, 220)),
    ("Sakura Pink", (255, 110, 168)),
    ("Hot Pink", (255, 32, 128)),
    ("White", (255, 255, 255)),
    ("Warm White", (255, 214, 170)),
    ("Ice Blue", (170, 220, 255)),
    ("Sunset", (255, 94, 58)),
    ("Deep Purple", (92, 36, 160)),
    ("Forest", (24, 160, 88)),
    ("Olive", (85, 107, 47)),
]


# ---------------------------------------------------------------------------
# Effects
# ---------------------------------------------------------------------------

EFFECTS: list[dict] = [
    {
        "id": "breathe",
        "label": "Breathe",
        "desc": "Smooth inhale / exhale on the current colour.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "freshbreathe",
        "label": "Fresh Breathe",
        "desc": "Breathing with a cool blue undertone.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "colourtransform",
        "label": "Colour Transform",
        "desc": "Continuous rainbow sweep.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "blink",
        "label": "Blink",
        "desc": "Crisp on / off pulse.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "heartbeat",
        "label": "Heartbeat",
        "desc": "Double-thump heartbeat pulse.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "colourwave",
        "label": "Colour Wave",
        "desc": "Rolling hue wave around the current colour.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "sakuratransform",
        "label": "Sakura Transform",
        "desc": "Pink and violet sweep.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "sakurasunset",
        "label": "Sakura Sunset",
        "desc": "Sakura pink into sunset orange.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "sunsetbreathe",
        "label": "Sunset Breathe",
        "desc": "Warm sunset breathing.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "pinkbreathe",
        "label": "Pink Breathe",
        "desc": "Soft pink breathing.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "awesome",
        "label": "Awesome",
        "desc": "Cycles through several effects automatically.",
        "category": "Classic",
        "dynamic": True,
    },
    {
        "id": "fire",
        "label": "Fire",
        "desc": "Flickering ember / flame palette.",
        "category": "Atmosphere",
        "dynamic": True,
    },
    {
        "id": "ocean",
        "label": "Ocean",
        "desc": "Deep blue to cyan rolling waves.",
        "category": "Atmosphere",
        "dynamic": True,
    },
    {
        "id": "aurora",
        "label": "Aurora",
        "desc": "Green, cyan and violet curtains.",
        "category": "Atmosphere",
        "dynamic": True,
    },
    {
        "id": "candle",
        "label": "Candle",
        "desc": "Warm, irregular candle flicker.",
        "category": "Atmosphere",
        "dynamic": True,
    },
    {
        "id": "lightning",
        "label": "Lightning",
        "desc": "Random electric white flashes.",
        "category": "Dynamic",
        "dynamic": True,
    },
    {
        "id": "police",
        "label": "Police",
        "desc": "Alternating red and blue strobe.",
        "category": "Dynamic",
        "dynamic": True,
    },
    {
        "id": "party",
        "label": "Party",
        "desc": "Random bright colours on every beat.",
        "category": "Dynamic",
        "dynamic": True,
    },
    {
        "id": "matrix",
        "label": "Matrix",
        "desc": "Green digital-rain pulses.",
        "category": "Dynamic",
        "dynamic": True,
    },
    {
        "id": "reading",
        "label": "Reading",
        "desc": "Low, warm white light for late-night work.",
        "category": "Utility",
        "dynamic": False,
    },
    {
        "id": "typing",
        "label": "Typing Pulse",
        "desc": "Flashes on every key press.",
        "category": "Utility",
        "dynamic": True,
    },
]

EFFECT_BY_ID = {effect["id"]: effect for effect in EFFECTS}

AUDIO_STYLES = [
    ("adaptive", "Adaptive (recommended)", "Dominant band chooses red/orange, green/cyan or blue/violet/pink; kicks force red; timbre shifts the shade; rare full-band impacts snap 0→4; strong bass drops step 4→3→2→1→4; a rare high-frequency trigger holds white for as long as the high layer lasts."),
    ("spectrum", "Frequency", "Colour moves smoothly with the music at a steady brightness. Beat pop is optional."),
    ("beat", "Beat Pulse", "Chosen colour jumps to full brightness on strong beats, then settles at level 1. No colour transition."),
    ("both", "Frequency + Beat", "Frequency colours with a beat-driven brightness pulse using all levels 1–4."),
    ("pulse", "Pulse", "Chosen colour brightens and dims with volume."),
    ("vu", "VU Meter", "Volume -> green, yellow, red; brightness follows volume."),
    ("rainbow", "Rainbow", "Hue cycles over time; volume -> brightness."),
    ("classic", "Classic (original)", "Colour transform, bass strobe, silence off -> heartbeat."),
]

SCREEN_MODES = [
    ("dominant", "Prominent colour", "First uses a large bright colour (at least ~0.5% of the frame); if there is none, uses the largest muted object and ignores near-white walls. Tiny logos are ignored. A nearly black black/white scene turns off for full black or uses a low white level for subtitles/highlights."),
]

SINGLE_ZONE_MODELS: dict[int, str] = {
    0xA550: "CLEVO NP50RXX Series",
    0x5015: "CLEVO NH70XX Series",
    0x866D: "CLEVO NKNP50XX Series",
    0x25A1: "CLEVO PC50DXX Series",
    0xA554: "CLEVO A715XX Series (Acer Aspire A715)",
    0xA650: "CLEVO NP50SXX Series",
    0x0157: "CLEVO CV15SXX Series",
    0xA553: "CLEVO NP60SXX Series",
    0x0353: "CLEVO V360EXX Series",
    0x866C: "CLEVO NP50PXX Series",
    0x2566: "CLEVO V175RXX Series",
    0x2564: "CLEVO V265RXX Series",
    0x0156: "CLEVO NP70RXX Series",
    0x8535: "CLEVO W230SXX Series",
    0x0255: "CLEVO V370EXX Series",
    0x015A: "CLEVO V150RXX Series",
    0x8511: "CLEVO NP55HXX Series",
    0x5630: "CLEVO NP50RNX Series",
}

TRIPLE_ZONE_MODELS: dict[int, str] = {
    0x6A01: "CLEVO P650RS-G (Hybrid GPU)",
    0x6A02: "CLEVO P650RS-G (Discrete GPU)",
    0x7709: "CLEVO P775TXX Series",
}

DEBUG_MODEL_ID = 0x12345678
