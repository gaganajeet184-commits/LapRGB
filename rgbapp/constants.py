"""Application-wide constants, paths, palettes and effect metadata."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# One application, one identity.  ``ZONE_EDITION`` is a runtime switch set by
# main.py after the keyboard is detected (or after the user's saved layout
# preference is read).  UI/effects/tray modules are imported after that switch
# so both layouts can share the same EXE, data folder, startup task and mutex.
ZONE_EDITION = False
APP_NAME = "LapRGB"
APP_VERSION = "2.3.1"
APP_TAGLINE = "One app. Every RGB you own."
SINGLE_INSTANCE_NAME = "LapRGB_SingleInstance"
STARTUP_TASK_NAME = "LapRGB"
LEGACY_STARTUP_TASKS = ("LapRGB 3-Zone",)
TRAY_ICON_ID = "laprgb"

ENGINE_NAME = "CLEVO Keyboard Colour"
ENGINE_VERSION = "1.26.1208"
ENGINE_REPO = "https://github.com/DeviceIoControl/CppKeyboardColour"
ENGINE_RELEASES = ENGINE_REPO + "/releases/latest"

PROTOCOL_REPO = "https://github.com/silent-ram/ClevoLEDKeyboardControl"
# Optional public support page.  Leave empty to use the bundled UPI QR asset
# instead.  The QR is an image; no UPI ID or phone number is written in the UI,
# docs or source code.
#
# ``SUPPORT_ENABLED`` lets a private build share this source tree without showing
# any donation UI.  The public LapRGB build keeps it on.
SUPPORT_ENABLED = True
SUPPORT_URL = ""
SUPPORT_QR_NAME = "assets/support-upi-qr.png"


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
    # The experimental 3-zone build used a separate folder.  Bring those
    # settings across once, without overwriting a real LapRGB folder.
    _legacy_data = Path(_data_root) / "LapRGB3Zone"
    if (
        not (DATA_DIR / "settings.json").exists()
        and (_legacy_data / "settings.json").exists()
    ):
        try:
            shutil.copytree(_legacy_data, DATA_DIR, dirs_exist_ok=True)
        except OSError:
            pass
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

# The tray menu is intentionally smaller than the full Effects page.  These
# defaults are the long-standing quick picks plus Colour Wave, which is a
# favourite and was missing from the old fixed list.
DEFAULT_TRAY_EFFECTS: list[str] = [
    "breathe",
    "colourtransform",
    "heartbeat",
    "colourwave",
    "fire",
    "ocean",
    "aurora",
    "police",
    "party",
]

# Small visual markers for the effect picker and tray menu.  These are kept
# separate from the effect descriptions so the labels stay searchable and the
# protocol/engine code never needs to deal with presentation details.
EFFECT_ICONS: dict[str, str] = {
    "breathe": "🌬️",
    "freshbreathe": "❄️",
    "colourtransform": "🌈",
    "blink": "💡",
    "heartbeat": "💓",
    "colourwave": "🌊",
    "sakuratransform": "🌸",
    "sakurasunset": "🌅",
    "sunsetbreathe": "🌇",
    "pinkbreathe": "🌷",
    "awesome": "✨",
    "fire": "🔥",
    "ocean": "🌊",
    "aurora": "🌌",
    "candle": "🕯️",
    "lightning": "⚡",
    "police": "🚨",
    "party": "🎉",
    "matrix": "🟩",
    "reading": "📖",
    "typing": "⌨️",
    "zone_breathe": "🫧",
    "zone_rainbow": "🌈",
    "zone_wave": "🌊",
    "zone_police": "🚨",
    "zone_aurora": "🌌",
    "zone_sunset": "🌇",
    "zone_ocean": "🐋",
    "zone_sakura": "🌸",
}


def effect_icon(effect_id: str) -> str:
    """Return the display icon for an effect, or an empty string."""
    return EFFECT_ICONS.get(str(effect_id), "")

# Effects that drive the left, middle and right lighting zones independently.
# These are only shown by the 3-zone lighting layout.  The upstream CLEVO engine
# supports three zones, not per-key lighting.
ZONE_EFFECTS: list[dict] = [
    {
        "id": "zone_breathe",
        "label": "3-Zone Breathe",
        "desc": "Each zone breathes on its own colour with a slight phase offset.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_rainbow",
        "label": "3-Zone Rainbow",
        "desc": "A continuous rainbow spread across left, centre and right.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_wave",
        "label": "3-Zone Wave",
        "desc": "A rolling hue wave that travels from left to right.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_police",
        "label": "3-Zone Police",
        "desc": "Red and blue alternate at the edges with a white centre.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_aurora",
        "label": "3-Zone Aurora",
        "desc": "Green, cyan and violet curtains drift across the zones.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_sunset",
        "label": "3-Zone Sunset",
        "desc": "Pink, orange and red zones with a slow breathing pulse.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_ocean",
        "label": "3-Zone Ocean",
        "desc": "Deep blue, cyan and sea-green rolling bands.",
        "category": "3-Zone",
        "dynamic": True,
    },
    {
        "id": "zone_sakura",
        "label": "3-Zone Sakura",
        "desc": "Sakura pink, violet and soft magenta across the keyboard.",
        "category": "3-Zone",
        "dynamic": True,
    },
]

ZONE_EFFECT_BY_ID = {effect["id"]: effect for effect in ZONE_EFFECTS}
ZONE_LABELS = ("Left", "Centre", "Right")
PER_KEY_SUPPORTED = False

AUDIO_STYLES = [
    ("adaptive", "Adaptive (recommended)", "Dominant band chooses red/orange, green/cyan or blue/violet/pink; kicks force red; timbre shifts the shade; rare full-band impacts snap 0→4; strong bass drops step 4→3→2→1→4; a rare high-frequency trigger holds white for as long as the high layer lasts."),
    ("zones", "3-Zone Bands", "Bass drives the left zone, mids the centre and highs the right zone. Each zone keeps its own colour, so a 3-zone layout shows three colours at once."),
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
    ("zones", "Three screen zones", "Samples the left, centre and right thirds of the screen separately and sends each colour to the matching keyboard zone or OpenRGB device. Tiny logos are ignored in each third."),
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
    0xA552: "CLEVO NP70RXX Series (newer revision)",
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
