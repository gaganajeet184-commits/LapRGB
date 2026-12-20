"""Effect engine.

The engine renders colours on a background thread and pushes them to the
keyboard through the direct DLL path. No process spawning, no per-beat lag.
"""

from __future__ import annotations

import colorsys
import math
import random
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from .constants import EFFECT_BY_ID, ZONE_EDITION, ZONE_EFFECT_BY_ID
from .keyboard import KeyboardController
from .log import get_logger
from .settings import Settings

log = get_logger("effects")

Color = tuple[int, int, int]

# Standard audio-visualizer palette: bass is warm, mids are green, highs are cool.
AUDIO_PALETTE: list[tuple[float, Color]] = [
    (0.00, (255, 40, 0)),      # bass / kick
    (0.18, (255, 140, 0)),     # low-mid
    (0.36, (220, 255, 0)),     # mid
    (0.54, (0, 255, 120)),     # upper-mid
    (0.72, (0, 160, 255)),     # high
    (0.88, (80, 80, 255)),     # very high
    (1.00, (180, 60, 255)),    # treble / air
]

# Adaptive Audio Sync uses only vivid, readable colours.  No pastel or
# off-white tints: under a desk lamp those become invisible.  The stops map
# bass -> red/orange, mids -> green/cyan, highs -> blue/violet/magenta.
ADAPTIVE_PALETTE: list[tuple[float, Color]] = [
    (0.00, (255, 16, 0)),      # red
    (0.10, (255, 56, 0)),      # red-orange
    (0.20, (255, 110, 0)),     # orange
    (0.30, (255, 150, 0)),     # deep orange (bass only; no yellow base)
    (0.42, (0, 255, 60)),      # green
    (0.52, (0, 255, 150)),     # green-mint
    (0.62, (0, 220, 255)),     # cyan
    (0.72, (0, 120, 255)),     # blue
    (0.82, (70, 70, 255)),     # indigo
    (0.91, (160, 40, 255)),    # violet
    (1.00, (255, 32, 150)),    # magenta-pink
]


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_color(a: Color, b: Color, t: float) -> Color:
    t = clamp(t)
    return (
        int(round(lerp(a[0], b[0], t))),
        int(round(lerp(a[1], b[1], t))),
        int(round(lerp(a[2], b[2], t))),
    )


def scale_color(color: Color, factor: float) -> Color:
    factor = max(0.0, factor)
    return (
        max(0, min(255, int(round(color[0] * factor)))),
        max(0, min(255, int(round(color[1] * factor)))),
        max(0, min(255, int(round(color[2] * factor)))),
    )


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> Color:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, clamp(s), clamp(v))
    return (int(r * 255), int(g * 255), int(b * 255))


def luma709(color: Color) -> float:
    return (0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]) / 255.0


def shade_color(color: Color, amount: float) -> Color:
    """Lighten/deepen the *tone* while keeping the perceived luma stable.

    This is deliberately not a brightness scale.  It reduces saturation and
    then rescales the result back to the same luma, so a blue can move from a
    deep electric blue toward a lighter blue without the keyboard simply
    getting brighter or dimmer.  The saturation floor keeps it out of the
    washed-out pastel/off-white range.
    """
    amount = clamp(amount)
    if amount <= 0.0:
        return color
    r, g, b = (channel / 255.0 for channel in color)
    hue, saturation, _value = colorsys.rgb_to_hsv(r, g, b)
    target_luma = luma709(color)
    saturation = max(0.68, saturation * (1.0 - 0.30 * amount))
    vr, vg, vb = colorsys.hsv_to_rgb(hue, saturation, 1.0)
    full_luma = 0.2126 * vr + 0.7152 * vg + 0.0722 * vb
    scale = target_luma / max(1e-6, full_luma)
    return (
        max(0, min(255, int(round(vr * scale * 255)))),
        max(0, min(255, int(round(vg * scale * 255)))),
        max(0, min(255, int(round(vb * scale * 255)))),
    )


def rgb_to_hue(color: Color) -> float:
    h, _, _ = colorsys.rgb_to_hsv(color[0] / 255, color[1] / 255, color[2] / 255)
    return h


def smoothstep(t: float) -> float:
    t = clamp(t)
    return t * t * (3.0 - 2.0 * t)


def noise(t: float, seed: float = 0.0) -> float:
    """Cheap deterministic 1D noise in [0, 1]."""
    x = math.sin(t * 12.9898 + seed * 78.233) * 43758.5453
    return x - math.floor(x)


def palette(stops: list[tuple[float, Color]], t: float) -> Color:
    t = t % 1.0
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        if p0 <= t <= p1:
            span = max(1e-9, p1 - p0)
            return lerp_color(c0, c1, (t - p0) / span)
    return stops[-1][1]


def breathe_factor(t: float, speed: float = 1.0, low: float = 0.08) -> float:
    period = 4.0 / max(0.05, speed)
    wave = 0.5 + 0.5 * math.sin(2.0 * math.pi * t / period - math.pi / 2)
    return low + (1.0 - low) * smoothstep(wave)


def heartbeat_factor(t: float, speed: float = 1.0) -> float:
    period = 1.05 / max(0.05, speed)
    phase = (t % period) / period
    # Two Gaussian thumps: "lub" then "dub".
    p1 = math.exp(-((phase - 0.08) ** 2) / (2 * 0.035 ** 2))
    p2 = 0.72 * math.exp(-((phase - 0.24) ** 2) / (2 * 0.045 ** 2))
    return clamp(max(p1, p2))


# ---------------------------------------------------------------------------
# Effect functions
# ---------------------------------------------------------------------------

def fx_breathe(t: float, ctx: "RenderContext") -> Color:
    return scale_color(ctx.base, breathe_factor(t, ctx.speed))


def fx_freshbreathe(t: float, ctx: "RenderContext") -> Color:
    tint = lerp_color(ctx.base, (0, 140, 255), 0.35)
    return scale_color(tint, breathe_factor(t, ctx.speed, 0.06))


def fx_colourtransform(t: float, ctx: "RenderContext") -> Color:
    hue = (t * 0.075 * ctx.speed) % 1.0
    return hsv(hue, 1.0, 1.0)


def fx_blink(t: float, ctx: "RenderContext") -> Color:
    period = 1.15 / max(0.05, ctx.speed)
    phase = (t % period) / period
    on = phase < 0.48
    if on:
        edge = min(1.0, min(phase, 0.48 - phase) / 0.04)
        return scale_color(ctx.base, 0.08 + 0.92 * smoothstep(edge))
    return scale_color(ctx.base, 0.04)


def fx_heartbeat(t: float, ctx: "RenderContext") -> Color:
    factor = heartbeat_factor(t, ctx.speed)
    red = lerp_color(ctx.base, (255, 0, 0), 0.55)
    return scale_color(red, 0.05 + 0.95 * factor)


def fx_colourwave(t: float, ctx: "RenderContext") -> Color:
    base_hue = rgb_to_hue(ctx.base)
    hue = base_hue + 0.18 * math.sin(2.0 * math.pi * t * 0.18 * ctx.speed)
    value = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(2.0 * math.pi * t * 0.25 * ctx.speed))
    return hsv(hue, 1.0, value)


def fx_sakuratransform(t: float, ctx: "RenderContext") -> Color:
    stops = [
        (0.0, (255, 110, 168)),
        (0.25, (255, 72, 190)),
        (0.5, (190, 80, 255)),
        (0.75, (120, 90, 255)),
        (1.0, (255, 110, 168)),
    ]
    return palette(stops, t * 0.045 * ctx.speed)


def fx_sakurasunset(t: float, ctx: "RenderContext") -> Color:
    stops = [
        (0.0, (255, 110, 168)),
        (0.33, (255, 140, 110)),
        (0.66, (255, 94, 58)),
        (1.0, (255, 110, 168)),
    ]
    return palette(stops, t * 0.05 * ctx.speed)


def fx_sunsetbreathe(t: float, ctx: "RenderContext") -> Color:
    stops = [
        (0.0, (255, 94, 58)),
        (0.5, (255, 140, 80)),
        (1.0, (255, 60, 110)),
    ]
    color = palette(stops, t * 0.03 * ctx.speed)
    return scale_color(color, breathe_factor(t, ctx.speed, 0.08))


def fx_pinkbreathe(t: float, ctx: "RenderContext") -> Color:
    pink = (255, 90, 170)
    return scale_color(pink, breathe_factor(t, ctx.speed, 0.06))


def fx_fire(t: float, ctx: "RenderContext") -> Color:
    flicker = 0.5 + 0.5 * noise(t * 3.0, 1.0) + 0.15 * math.sin(t * 11.0)
    stops = [
        (0.0, (20, 0, 0)),
        (0.25, (180, 20, 0)),
        (0.55, (255, 90, 0)),
        (0.8, (255, 190, 30)),
        (1.0, (255, 245, 180)),
    ]
    color = palette(stops, clamp(flicker))
    return scale_color(color, 0.35 + 0.65 * clamp(flicker))


def fx_ocean(t: float, ctx: "RenderContext") -> Color:
    wave = 0.5 + 0.5 * math.sin(t * 0.9 * ctx.speed + math.sin(t * 0.31) * 1.5)
    stops = [
        (0.0, (0, 30, 110)),
        (0.35, (0, 110, 220)),
        (0.7, (0, 220, 255)),
        (1.0, (190, 250, 255)),
    ]
    return palette(stops, wave)


def fx_aurora(t: float, ctx: "RenderContext") -> Color:
    a = 0.5 + 0.5 * math.sin(t * 0.7 * ctx.speed)
    b = 0.5 + 0.5 * math.sin(t * 0.43 * ctx.speed + 2.1)
    stops = [
        (0.0, (0, 255, 140)),
        (0.35, (0, 220, 255)),
        (0.7, (110, 90, 255)),
        (1.0, (255, 80, 220)),
    ]
    color = palette(stops, 0.55 * a + 0.45 * b)
    return scale_color(color, 0.45 + 0.55 * (0.5 + 0.5 * math.sin(t * 1.3)))


def fx_candle(t: float, ctx: "RenderContext") -> Color:
    flicker = 0.65 + 0.2 * math.sin(t * 8.0) + 0.15 * noise(t * 5.0, 3.0)
    stops = [
        (0.0, (120, 30, 0)),
        (0.5, (255, 120, 20)),
        (1.0, (255, 220, 130)),
    ]
    return scale_color(palette(stops, clamp(flicker)), 0.35 + 0.65 * clamp(flicker))


def fx_lightning(t: float, ctx: "RenderContext") -> Color:
    # A deterministic flash schedule with a short afterglow.
    slot = int(t * 2.2 * ctx.speed)
    rng = random.Random(slot * 7919)
    flash = rng.random() < 0.22
    if flash:
        return (235, 240, 255)
    age = (t * 2.2 * ctx.speed) % 1.0
    glow = max(0.0, 1.0 - age * 4.0)
    return lerp_color((10, 15, 40), (120, 160, 255), glow * 0.35)


def fx_police(t: float, ctx: "RenderContext") -> Color:
    phase = int(t * 4.0 * ctx.speed) % 4
    if phase in (0, 1):
        return (255, 0, 0) if phase == 0 else (255, 60, 60)
    return (0, 40, 255) if phase == 2 else (60, 120, 255)


def fx_party(t: float, ctx: "RenderContext") -> Color:
    slot = int(t * 5.0 * ctx.speed)
    rng = random.Random(slot * 104729)
    return hsv(rng.random(), 1.0, 1.0)


def fx_matrix(t: float, ctx: "RenderContext") -> Color:
    slot = int(t * 7.0 * ctx.speed)
    rng = random.Random(slot * 31337)
    level = 0.25 + 0.75 * rng.random()
    if rng.random() < 0.15:
        level = 1.0
    return scale_color((0, 255, 70), level)


def fx_reading(t: float, ctx: "RenderContext") -> Color:
    return (255, 214, 170)


def fx_typing(t: float, ctx: "RenderContext") -> Color:
    return ctx.base


def fx_awesome(t: float, ctx: "RenderContext") -> Color:
    sequence = [
        "breathe",
        "colourtransform",
        "heartbeat",
        "colourwave",
        "sakuratransform",
        "ocean",
        "aurora",
        "fire",
        "police",
        "party",
    ]
    segment = 10.0
    index = int(t / segment) % len(sequence)
    local_t = t % segment
    fn = EFFECT_FUNCS.get(sequence[index], fx_breathe)
    return fn(local_t, ctx)


def average_color(colours: list[Color]) -> Color:
    if not colours:
        return (0, 0, 0)
    return (
        sum(colour[0] for colour in colours) // len(colours),
        sum(colour[1] for colour in colours) // len(colours),
        sum(colour[2] for colour in colours) // len(colours),
    )


# ---------------------------------------------------------------------------
# 3-zone effect functions
# ---------------------------------------------------------------------------

ZoneColors = list[Color]


def zone_scale(colours: ZoneColors, factor: float) -> ZoneColors:
    return [scale_color(colour, factor) for colour in colours]


def zfx_breathe(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    return [
        scale_color(base[index], breathe_factor(t + index * 0.22, ctx.speed, 0.10))
        for index in range(3)
    ]


def zfx_rainbow(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    hue = (t * 0.055 * ctx.speed) % 1.0
    return [hsv(hue + index / 3.0, 1.0, 1.0) for index in range(3)]


def zfx_wave(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    phase = 2.0 * math.pi * t * 0.16 * ctx.speed
    base_hues = [rgb_to_hue(colour) for colour in base]
    result: ZoneColors = []
    for index in range(3):
        hue = base_hues[index] + 0.13 * math.sin(phase - index * 1.15)
        value = 0.58 + 0.42 * (0.5 + 0.5 * math.sin(phase - index * 1.15))
        result.append(hsv(hue, 1.0, value))
    return result


def zfx_police(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    phase = int(t * 2.7 * ctx.speed) % 2
    red = (255, 0, 0)
    blue = (0, 40, 255)
    white = (210, 220, 255)
    return [red, white, blue] if phase == 0 else [blue, white, red]


def zfx_aurora(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    stops = [
        (0.0, (0, 255, 90)),
        (0.40, (0, 210, 255)),
        (0.72, (32, 120, 255)),
        (1.0, (160, 48, 255)),
    ]
    offset = t * 0.045 * ctx.speed
    return [palette(stops, offset + index * 0.20) for index in range(3)]


def zfx_sunset(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    stops = [
        (0.0, (255, 70, 130)),
        (0.38, (255, 120, 70)),
        (0.70, (255, 170, 35)),
        (1.0, (255, 60, 60)),
    ]
    offset = t * 0.035 * ctx.speed
    factor = breathe_factor(t, ctx.speed, 0.12)
    return [
        scale_color(palette(stops, offset + index * 0.16), factor)
        for index in range(3)
    ]


def zfx_ocean(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    stops = [
        (0.0, (0, 64, 255)),
        (0.38, (0, 150, 255)),
        (0.70, (0, 220, 240)),
        (1.0, (0, 255, 150)),
    ]
    offset = t * 0.04 * ctx.speed
    return [palette(stops, offset + index * 0.18) for index in range(3)]


def zfx_sakura(t: float, ctx: "RenderContext", base: ZoneColors) -> ZoneColors:
    stops = [
        (0.0, (255, 110, 168)),
        (0.40, (255, 72, 190)),
        (0.72, (190, 80, 255)),
        (1.0, (120, 90, 255)),
    ]
    offset = t * 0.04 * ctx.speed
    return [palette(stops, offset + index * 0.17) for index in range(3)]


ZONE_EFFECT_FUNCS: dict[
    str, Callable[[float, "RenderContext", ZoneColors], ZoneColors]
] = {
    "zone_breathe": zfx_breathe,
    "zone_rainbow": zfx_rainbow,
    "zone_wave": zfx_wave,
    "zone_police": zfx_police,
    "zone_aurora": zfx_aurora,
    "zone_sunset": zfx_sunset,
    "zone_ocean": zfx_ocean,
    "zone_sakura": zfx_sakura,
}


EFFECT_FUNCS: dict[str, Callable[[float, "RenderContext"], Color]] = {
    "breathe": fx_breathe,
    "freshbreathe": fx_freshbreathe,
    "colourtransform": fx_colourtransform,
    "blink": fx_blink,
    "heartbeat": fx_heartbeat,
    "colourwave": fx_colourwave,
    "sakuratransform": fx_sakuratransform,
    "sakurasunset": fx_sakurasunset,
    "sunsetbreathe": fx_sunsetbreathe,
    "pinkbreathe": fx_pinkbreathe,
    "awesome": fx_awesome,
    "fire": fx_fire,
    "ocean": fx_ocean,
    "aurora": fx_aurora,
    "candle": fx_candle,
    "lightning": fx_lightning,
    "police": fx_police,
    "party": fx_party,
    "matrix": fx_matrix,
    "reading": fx_reading,
    "typing": fx_typing,
}


@dataclass
class RenderContext:
    base: Color
    speed: float
    brightness: float
    audio: Any
    screen: Any
    idle_seconds: float
    typing_age: float


class EffectEngine:
    def __init__(
        self,
        controller: KeyboardController,
        settings: Settings,
        audio: Any,
        screen: Any,
        hooks: Any,
    ) -> None:
        self.controller = controller
        self.settings = settings
        self.audio = audio
        self.screen = screen
        self.hooks = hooks

        self._lock = threading.RLock()
        self._running = False
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._mode = "off"              # solid | effect | audio | screen | off
        self._effect_id = "breathe"
        self._start_time = time.perf_counter()
        self._current_color: Color = (0, 0, 0)
        self._current_zones: ZoneColors | None = None
        self._last_sent: Color = (-1, -1, -1)
        self._last_zones: tuple[Color, ...] | None = None
        self._last_send_time = 0.0
        self.external_sync: Callable[[Color, ZoneColors | None], None] | None = None
        self._frames = 0
        self._fps = 0.0
        self._fps_time = time.perf_counter()
        self._fps_frames = 0
        self._transition_from: Color | None = None
        self._transition_from_zones: ZoneColors | None = None
        self._transition_start = 0.0
        self._transition_duration = 0.22

        # State used by beat/classic effects.
        self._beat_color: Color = (255, 0, 0)
        self._beat_time = 0.0
        self._classic_strobe = False
        self._classic_last = 0.0

        # Smoothed state for the Frequency style.  Raw FFT centroids jump
        # around; without this the keyboard flickers through colours too fast.
        self._spectrum_centroid = 0.5
        self._spectrum_pos = 0.5
        self._spectrum_level = 0.0

        # Adaptive Audio Sync state.
        self._adaptive_pos = 0.30
        self._adaptive_brightness = 0.25
        self._adaptive_last_onset_serial = 0
        self._adaptive_blink_until = 0.0
        self._adaptive_white_until = 0.0
        self._adaptive_white_active = False
        self._adaptive_white_started = -1.0
        self._adaptive_last_white = -10.0
        self._adaptive_last_blink = -10.0
        self._adaptive_kick_until = 0.0
        self._adaptive_mid_until = 0.0
        self._adaptive_shade = 0.0
        self._adaptive_family = "bass"
        self._adaptive_bass_accent_until = 0.0
        self._adaptive_pattern = ""
        self._adaptive_pattern_start = 0.0
        self._adaptive_pattern_until = 0.0
        self._adaptive_last_zero = -20.0
        self._adaptive_last_step = -20.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def start_effect(self, effect_id: str, **params: Any) -> None:
        if effect_id not in EFFECT_FUNCS and not (
            ZONE_EDITION and effect_id in ZONE_EFFECT_FUNCS
        ):
            log.warning("Unknown effect: %s", effect_id)
            return
        with self._lock:
            self._mode = "effect"
            self._effect_id = effect_id
            self._start_time = time.perf_counter()
            self._begin_transition()
        self.settings.last_mode = "effect"
        self.settings.last_effect = effect_id
        self._ensure_thread()
        log.info("Effect started: %s", effect_id)

    def start_solid(self, color: Color | None = None) -> None:
        if color is not None:
            self.settings.set_rgb(color)
        with self._lock:
            self._mode = "solid"
            self._start_time = time.perf_counter()
            self._begin_transition()
        self.settings.last_mode = "solid"
        self._ensure_thread()
        log.info("Solid colour: %s", self.settings.solid_color)

    def start_zones(self, colours: ZoneColors | None = None) -> None:
        """Start a steady three-zone scene in the active 3-zone layout."""
        if colours is not None:
            self.settings.set_zones(colours)
        with self._lock:
            self._mode = "zones"
            self._start_time = time.perf_counter()
            self._begin_transition()
        self.settings.last_mode = "zones"
        self._ensure_thread()
        log.info("3-zone colours: %s", self.settings.zone_colors)

    def set_external_sync(
        self, callback: Callable[[Color, ZoneColors | None], None] | None
    ) -> None:
        """Set the optional OpenRGB callback (called from the effect thread)."""
        self.external_sync = callback

    def start_audio(self) -> None:
        with self._lock:
            self._mode = "audio"
            self._start_time = time.perf_counter()
            self._adaptive_pos = 0.30
            self._adaptive_brightness = 0.25
            self._adaptive_last_onset_serial = 0
            self._adaptive_blink_until = 0.0
            self._adaptive_white_until = 0.0
            self._adaptive_white_active = False
            self._adaptive_white_started = -1.0
            self._adaptive_last_white = -10.0
            self._adaptive_last_blink = -10.0
            self._adaptive_kick_until = 0.0
            self._adaptive_mid_until = 0.0
            self._adaptive_shade = 0.0
            self._adaptive_family = "bass"
            self._adaptive_bass_accent_until = 0.0
            self._adaptive_pattern = ""
            self._adaptive_pattern_start = 0.0
            self._adaptive_pattern_until = 0.0
            self._adaptive_last_zero = -20.0
            self._adaptive_last_step = -20.0
            self._begin_transition()
        self.settings.last_mode = "audio"
        self._ensure_thread()
        log.info("Audio sync started")

    def start_screen(self) -> None:
        with self._lock:
            self._mode = "screen"
            self._start_time = time.perf_counter()
            self._begin_transition()
        self.settings.last_mode = "screen"
        self._ensure_thread()
        log.info("Screen sync started")

    def stop(self, keep_color: bool = True) -> None:
        with self._lock:
            was_running = self._running
            self._running = False
            self._mode = "off"
        self._wake.set()
        if was_running:
            log.info("Effect engine stopped")
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        if not keep_color:
            self.controller.power(False)
            self.refresh()

    def power_off(self) -> None:
        self.stop(keep_color=True)
        self.controller.power(False)
        self._current_color = (0, 0, 0)
        self._current_zones = None
        # The keyboard is now black, so the next frame must not be mistaken for
        # a duplicate of the colour that was showing before power-off.
        self.refresh()

    def power_on(self) -> None:
        color = tuple(self.settings.solid_color)
        self.controller.power(True)
        self.refresh()
        self.start_solid(color)  # type: ignore[arg-type]

    def refresh(self) -> None:
        """Re-apply the current frame (used after a brightness/colour change)."""
        self._last_sent = (-1, -1, -1)
        self._last_zones = None
        self._wake.set()

    def set_brightness(self, value: int) -> None:
        self.settings.brightness = max(0, min(100, int(value)))
        self.refresh()

    def set_speed(self, value: int) -> None:
        self.settings.speed = max(10, min(300, int(value)))
        self.refresh()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _begin_transition(self) -> None:
        self._transition_from = self._current_color
        self._transition_from_zones = (
            list(self._current_zones) if self._current_zones else None
        )
        self._transition_start = time.perf_counter()

    def _ensure_thread(self) -> None:
        if self._thread and self._thread.is_alive():
            self._running = True
            self._wake.set()
            return
        self._running = True
        self._wake.clear()
        self._thread = threading.Thread(target=self._loop, name="EffectEngine", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        log.info("Effect thread started (id=%s)", threading.get_ident())
        next_tick = time.perf_counter()
        while self._running:
            now = time.perf_counter()
            try:
                color, zones = self._render(now)
                self._push(color, zones)
            except Exception:
                log.exception("Effect render failed")
                self._wake.wait(0.25)
                self._wake.clear()

            self._fps_frames += 1
            if now - self._fps_time >= 1.0:
                self._fps = self._fps_frames / (now - self._fps_time)
                self._fps_frames = 0
                self._fps_time = now

            transitioning = (now - self._transition_start) < (self._transition_duration + 0.05)
            dynamic = self._mode in {"effect", "audio", "screen"} or transitioning
            if dynamic:
                target_fps = 30.0
            elif self.settings.typing_mode != "off" and (
                self.hooks is not None and self.hooks.typing_age() <= 2.0
            ):
                target_fps = 5.0
            else:
                target_fps = 2.0
            next_tick += 1.0 / target_fps
            sleep = next_tick - time.perf_counter()
            if sleep > 0:
                if self._wake.wait(sleep):
                    self._wake.clear()
                    next_tick = time.perf_counter()
            elif sleep < -0.5:
                next_tick = time.perf_counter()
        log.info("Effect thread stopped")

    def _render(self, now: float) -> tuple[Color, list[Color] | None]:
        with self._lock:
            mode = self._mode
            effect_id = self._effect_id
            start = self._start_time

        t = now - start
        base = tuple(self.settings.solid_color)  # type: ignore[assignment]
        audio_state = self.audio.snapshot() if self.audio else None
        screen_state = self.screen.snapshot() if self.screen else None
        idle = self.hooks.idle_seconds() if self.hooks else 0.0
        typing_age = self.hooks.typing_age() if self.hooks else 99.0
        typing_active = self.hooks.typing_active() if self.hooks else False

        ctx = RenderContext(
            base=base,  # type: ignore[arg-type]
            speed=max(0.05, self.settings.speed / 100.0),
            brightness=max(0.0, self.settings.brightness / 100.0),
            audio=audio_state,
            screen=screen_state,
            idle_seconds=idle,
            typing_age=typing_age,
        )

        zones: list[Color] | None = None
        zone_base: ZoneColors = [
            tuple(colour) for colour in self.settings.zone_colors  # type: ignore[misc]
        ]
        if mode == "solid":
            color = base  # type: ignore[assignment]
        elif mode == "zones" and ZONE_EDITION:
            zones = zone_base
            color = average_color(zones)
        elif mode == "effect":
            if ZONE_EDITION and effect_id in ZONE_EFFECT_FUNCS:
                zones = ZONE_EFFECT_FUNCS[effect_id](t, ctx, zone_base)
                color = average_color(zones)
            else:
                fn = EFFECT_FUNCS.get(effect_id, fx_breathe)
                color = fn(t, ctx)
        elif mode == "audio":
            if ZONE_EDITION and self.settings.audio_style == "zones":
                color, zones = self._render_audio_zones(t, ctx, audio_state)
            else:
                color = self._render_audio(t, ctx, audio_state)
        elif mode == "screen":
            color, zones = self._render_screen(t, ctx, screen_state)
        else:
            color = (0, 0, 0)

        # Idle dim / off.
        if self.settings.idle_off_enabled and idle >= self.settings.idle_off_minutes * 60:
            color = (0, 0, 0)
            zones = None
        elif self.settings.idle_dim_enabled and idle >= self.settings.idle_dim_minutes * 60:
            color = scale_color(color, 0.25)
            if zones:
                zones = [scale_color(z, 0.25) for z in zones]

        # Typing reaction.  "always" keeps the current colour/effect and uses
        # brightness only: level 2 while idle, level 4 while a key is recent.
        # "on" is the classic white flash.  "off" leaves the effect untouched.
        # Audio and Screen sync are deliberately excluded.
        typing_mode = getattr(self.settings, "typing_mode", "always")
        typing_capable = mode in {"solid", "zones", "effect"} and not (
            mode == "effect" and effect_id == "typing"
        )
        if typing_mode == "always" and typing_capable:
            typing_factor = 1.0 if typing_age < 0.8 else 0.5
            color = scale_color(color, typing_factor)
            if zones:
                zones = zone_scale(zones, typing_factor)
        elif typing_mode == "on" and typing_capable and typing_active:
            if typing_age < 0.30:
                # Keep the flash at level 2 or brighter.  It fades only in the
                # last 80 ms and never drops to a dim level-1 tail.
                if typing_age <= 0.22:
                    boost = 0.80
                else:
                    boost = max(0.50, 0.80 * (1.0 - (typing_age - 0.22) / 0.08))
                color = lerp_color(color, (255, 255, 255), boost)
                if zones:
                    zones = [lerp_color(zone, (255, 255, 255), boost) for zone in zones]

        # The dedicated Typing Pulse effect keeps its classic white flash even
        # when the global typing reaction is Off or Always On.
        if mode == "effect" and effect_id == "typing" and typing_age < 0.30:
            if typing_age <= 0.22:
                boost = 0.80
            else:
                boost = max(0.50, 0.80 * (1.0 - (typing_age - 0.22) / 0.08))
            color = lerp_color(color, (255, 255, 255), boost)
            zones = None

        # Master brightness.
        factor = (self.settings.brightness / 100.0) ** 1.25
        color = scale_color(color, factor)
        if zones:
            zones = [scale_color(z, factor) for z in zones]

        # Smooth transition between modes.
        with self._lock:
            if self._transition_from is not None:
                alpha = smoothstep((now - self._transition_start) / self._transition_duration)
                if alpha >= 1.0:
                    self._transition_from = None
                    self._transition_from_zones = None
                else:
                    color = lerp_color(self._transition_from, color, alpha)
                    if zones:
                        if self._transition_from_zones and len(self._transition_from_zones) == 3:
                            zones = [
                                lerp_color(self._transition_from_zones[index], zone, alpha)
                                for index, zone in enumerate(zones)
                            ]
                        else:
                            zones = [
                                lerp_color(self._transition_from, zone, alpha)
                                for zone in zones
                            ]

        return color, zones

    def _push(self, color: Color, zones: list[Color] | None) -> None:
        self._current_color = color
        self._current_zones = list(zones) if zones else None
        now = time.perf_counter()
        # Let the optional OpenRGB bridge follow every rendered frame.  The
        # bridge coalesces frames in its own worker, so this never blocks the
        # lighting loop when OpenRGB is slow or not running.
        if self.external_sync is not None:
            try:
                self.external_sync(color, zones)
            except Exception:
                log.debug("External RGB sync failed", exc_info=True)

        triple = (
            self.controller is not None
            and bool(getattr(self.controller, "supports_zones", False))
        )
        if zones and triple:
            zone_key = tuple(zones)  # type: ignore[assignment]
            if zone_key == self._last_zones and (now - self._last_send_time) < 0.5:
                return
            ok = self.controller.apply_zones(zones)
            if ok:
                self._last_zones = zone_key
                self._last_sent = color
                self._last_send_time = now
                self._frames += 1
            return

        # Skip duplicate frames (the DLL call is cheap but not free).
        if self._last_zones is None and color == self._last_sent and (now - self._last_send_time) < 0.5:
            return
        ok = self.controller.apply(*color) if self.controller is not None else False
        if ok:
            self._last_sent = color
            self._last_zones = None
            self._last_send_time = now
            self._frames += 1

    # ------------------------------------------------------------------
    # Audio
    # ------------------------------------------------------------------
    def _beat_pop(self, color: Color, beat_age: float) -> Color:
        """Optional white/brightness pop layered on top of a style."""
        if not self.settings.audio_beat_flash or beat_age >= 0.14:
            return color
        pop = math.exp(-beat_age * 7.0)
        color = lerp_color(color, (255, 255, 255), 0.45 * pop)
        return scale_color(color, 1.0 + 0.30 * pop)

    def _sensitivity_level(self, value: float) -> float:
        """Apply Sensitivity as a safe curve, not a gain that clips at 100%.

        Multiplying by 3 at the current 300% setting made quiet and loud
        passages both look like full brightness.  A power curve preserves the
        difference while still lifting quiet music.
        """
        sensitivity = clamp(self.settings.audio_sensitivity / 100.0, 0.10, 3.0)
        return clamp(value) ** (1.0 / sensitivity)

    def _render_adaptive(
        self,
        t: float,
        ctx: RenderContext,
        a: Any,
        level: float,
        bass: float,
        mid: float,
        high: float,
        centroid: float,
    ) -> Color:
        """Multi-feature Audio Sync.

        The five keyboard aspects are driven by separate musical features:

        * colour choice: dominant band (bass warm, mids green/cyan, highs cool)
        * colour shade: timbre/centroid changes the tone at constant luma
        * 0 -> 4: a rare full-band impact snaps black then full brightness
        * 4 -> 3 -> 2 -> 1 -> 4: a rare strong bass drop steps down and slams
        * white hold: a strong high-frequency accent; the rare trigger stays
          white while the high layer remains audible, matching its duration

        The base brightness still follows perceived loudness, with short kick
        and mid lifts.  The two dramatic patterns are deliberately rare and
        are not the normal beat response.
        """
        self._spectrum_centroid = lerp(self._spectrum_centroid, centroid, 0.12)
        self._spectrum_level = lerp(self._spectrum_level, level, 0.22)

        band_total = max(1e-6, bass + mid + high)
        mid_share = mid / band_total
        high_share = high / band_total

        onset_strength = clamp(float(getattr(a, "onset_strength", 0.0)), 0.0, 1.5)
        onset_age = max(0.0, float(getattr(a, "onset_age", 99.0)))
        onset_band = str(getattr(a, "onset_band", ""))
        beat_age = max(0.0, float(getattr(a, "beat_age", 99.0)))

        # Colour choice follows the *dominant band*, not a continuous average
        # of all three bands.  Averaging made an equal bass/mid mix sit in
        # yellow forever.  A band family is chosen, then varied only inside
        # that family (red/orange, green/cyan, or blue/violet/pink).
        scores = {
            "bass": bass ** 1.55,
            "mid": mid ** 1.55,
            "high": high ** 1.55,
        }
        best_family = max(scores, key=scores.get)
        if scores.get(self._adaptive_family, 0.0) >= scores[best_family] * 0.82:
            best_family = self._adaptive_family

        # Transient accents add colour without letting a quiet hi-hat or
        # backing vocal hijack a bass-heavy passage.  A band can only accent
        # when it is a meaningful fraction of the dominant band; a real kick
        # always gets the warm family.
        accent_family = ""
        if (
            onset_age < 0.10
            and onset_strength >= 0.70
            and onset_band in scores
            and scores[onset_band] >= scores[best_family] * 0.20
        ):
            accent_family = onset_band
        if beat_age < 0.12:
            accent_family = "bass"
            # Hold the kick colour long enough to actually reach red/orange
            # before returning to the sustained family.
            self._adaptive_bass_accent_until = t + 0.18
        bass_accent = t < self._adaptive_bass_accent_until
        family = best_family
        accented = False
        if bass_accent:
            family = "bass"
            accented = True
        elif accent_family:
            family = accent_family
            accented = True

        if family == "bass":
            strength = clamp((bass - 0.12) / 0.88)
            if bass_accent:
                # A detected kick is the one unambiguous "red" cue.
                target_pos = 0.04
            else:
                # A lighter bass body sits in orange; strong bass is red.
                target_pos = 0.04 + 0.18 * (1.0 - strength)
        elif family == "mid":
            high_tint = clamp((high - 0.05) / 0.55)
            target_pos = 0.44 + 0.16 * high_tint
        else:
            strength = clamp((high - 0.12) / 0.88)
            target_pos = 0.74 + 0.26 * clamp(
                strength + 0.20 * self._spectrum_centroid
            )
        # The shared palette helper wraps at 1.0 for the animated effects; the
        # Adaptive endpoint must stay just below it or the top magenta stop
        # would wrap back to red.
        target_pos = min(clamp(target_pos), 0.999)

        family_changed = family != self._adaptive_family
        self._adaptive_family = family
        if accented:
            # Accents are meant to be seen immediately, including the frames
            # after the initial family switch.
            transition = 0.30
        elif family_changed:
            # Sustained family changes get a softer crossfade so a verse does
            # not strobe.
            transition = 0.12
        else:
            transition = 0.07 + 0.16 * self._spectrum_level
        self._adaptive_pos = lerp(self._adaptive_pos, target_pos, transition)
        color = palette(ADAPTIVE_PALETTE, self._adaptive_pos)

        # Colour-shade aspect: keep luma stable and vary the saturation/tone
        # of the chosen colour.  This is not a brightness fade.
        shade_target = clamp((self._spectrum_centroid - 0.25) / 0.65)
        self._adaptive_shade = lerp(self._adaptive_shade, shade_target, 0.08)
        color = shade_color(color, self._adaptive_shade)

        onset_serial = int(getattr(a, "onset_serial", 0))
        if onset_serial != self._adaptive_last_onset_serial:
            self._adaptive_last_onset_serial = onset_serial

            # White hold: a high-frequency accent, not a beat flash.  The
            # initial trigger is extended below while the high layer lasts.
            if (
                (onset_band == "high" or high_share >= 0.30)
                and onset_strength >= 0.80
                and t - self._adaptive_last_white > 8.0
            ):
                # Start the white aspect, then let the high-frequency
                # presence below extend it.  A fixed 50 ms click was much
                # shorter than the cymbal/air/sibilance passage that caused it.
                self._adaptive_white_until = t + 0.080
                self._adaptive_white_active = True
                self._adaptive_white_started = t
                self._adaptive_last_white = t

            # 0 -> 4: rare full-band impact.  Black for one frame, then full
            # brightness for a moment.  This is the sudden "slam" aspect.
            pattern_free = t >= self._adaptive_pattern_until
            if (
                pattern_free
                and t > 6.0
                and onset_band == "mixed"
                and onset_strength >= 1.25
                and level >= 0.40
                and t - self._adaptive_last_zero > 22.0
            ):
                self._adaptive_pattern = "zero_four"
                self._adaptive_pattern_start = t
                self._adaptive_pattern_until = t + 0.22
                self._adaptive_last_zero = t
                self._adaptive_white_until = 0.0
                self._adaptive_white_active = False
            # 4 -> 3 -> 2 -> 1 -> 4: rare strong bass drop.  Each step lasts
            # about three frames at 30 fps, then the colour slams back to 4.
            elif (
                pattern_free
                and onset_band == "bass"
                and onset_strength >= 1.20
                and bass >= 0.82
                and level >= 0.52
                and t - self._adaptive_last_step > 32.0
            ):
                self._adaptive_pattern = "step_down"
                self._adaptive_pattern_start = t
                self._adaptive_pattern_until = t + 0.58
                self._adaptive_last_step = t
                self._adaptive_white_until = 0.0
                self._adaptive_white_active = False

            # A strong low-band onset gets a short upward accent even when it
            # is not a textbook kick.  This is a lift, never a hard off.
            if onset_band == "bass" and bass >= 0.45 and onset_strength >= 0.30:
                self._adaptive_kick_until = max(self._adaptive_kick_until, t + 0.10)
            elif onset_band == "mid" and onset_strength >= 0.45:
                self._adaptive_mid_until = max(self._adaptive_mid_until, t + 0.08)

        # Deliberate brightness patterns.  They are short and rare; normal
        # frames never hard-switch between 4 and 1.
        if self._adaptive_pattern and t < self._adaptive_pattern_until:
            age = t - self._adaptive_pattern_start
            if self._adaptive_pattern == "zero_four":
                if age < 0.045:
                    return (0, 0, 0)
                if age < 0.22:
                    return scale_color(color, 1.0)
            else:
                if age < 0.09:
                    factor = 1.0
                elif age < 0.18:
                    factor = 0.72
                elif age < 0.27:
                    factor = 0.45
                elif age < 0.36:
                    factor = 0.22
                else:
                    factor = 1.0
                return scale_color(color, factor)
        elif self._adaptive_pattern:
            self._adaptive_pattern = ""

        # White is the high-frequency layer, so it should last for the layer's
        # duration instead of a fixed click.  Once an accent has armed it, each
        # frame with meaningful high-band presence extends it; when the highs
        # stop, the short release below lets it disappear naturally.  The
        # 8-second trigger above still keeps white an occasional accent rather
        # than a permanent overlay.
        high_aspect = high >= 0.085 and high_share >= 0.10
        if self._adaptive_white_active:
            if high_aspect:
                # Refresh the release timer while the high layer is audible.
                self._adaptive_white_until = max(
                    self._adaptive_white_until, t + 0.120
                )
            elif t >= self._adaptive_white_until:
                self._adaptive_white_active = False

        base = 0.25 + 0.75 * (self._spectrum_level ** 0.80)
        beat_age = max(0.0, float(getattr(a, "beat_age", 99.0)))
        kick = 0.0
        if beat_age < 0.35:
            strength = clamp(float(getattr(a, "beat_strength", 0.0)) / 2.0, 0.0, 1.0)
            # A short upward accent on real low-band kicks.  It decays back to
            # the continuous level; there is no hard 4 -> 1 switching.
            kick = math.exp(-beat_age * 9.0) * (0.10 + 0.32 * strength)
        if t < self._adaptive_kick_until:
            kick = min(0.42, kick + 0.12)
        if t < self._adaptive_mid_until:
            kick = min(0.42, kick + 0.07)
        target_brightness = clamp(base + (1.0 - base) * kick)
        # Fast attack, slower release keeps the pulse crisp without flicker.
        rate = 0.55 if target_brightness > self._adaptive_brightness else 0.20
        self._adaptive_brightness = lerp(
            self._adaptive_brightness, target_brightness, rate
        )
        brightness = self._adaptive_brightness

        if t < self._adaptive_white_until:
            return (255, 255, 255)

        return scale_color(color, brightness)

    def _frequency_colour(
        self,
        level: float,
        centroid: float,
        bass: float,
        high: float,
        full_brightness: bool = False,
    ) -> Color:
        """Turn the audio spectrum into a colour with steady perceived brightness."""
        self._spectrum_centroid = lerp(self._spectrum_centroid, centroid, 0.15)
        pos = self._spectrum_centroid
        if bass > 0.45:
            bass_weight = smoothstep((bass - 0.45) / 0.55)
            pos = lerp(pos, 0.02, bass_weight * 0.85)
        if high > 0.45:
            high_weight = smoothstep((high - 0.45) / 0.55)
            pos = lerp(pos, 0.98, high_weight * 0.85)
        self._spectrum_pos = lerp(self._spectrum_pos, pos, 0.12)
        self._spectrum_level = lerp(self._spectrum_level, level, 0.18)
        color = palette(AUDIO_PALETTE, self._spectrum_pos)
        # Keep perceived brightness steady while the hue changes.  Scaling RGB
        # directly made red/blue look much dimmer than green/yellow.  Here the
        # hue is kept, then the colour is lifted toward white (dark hues) or
        # scaled down (bright hues) until its Rec.709 luma matches the target.
        r, g, b = (channel / 255.0 for channel in color)
        hue, _old_saturation, _old_value = colorsys.rgb_to_hsv(r, g, b)
        vr, vg, vb = colorsys.hsv_to_rgb(hue, 1.0, 1.0)
        sat_luma = 0.2126 * vr + 0.7152 * vg + 0.0722 * vb
        # Level 1 is 25% and level 4 is 100%; never fade below the lowest
        # hardware brightness step in Frequency mode.
        target_luma = 1.0 if full_brightness else 0.25 + 0.75 * self._spectrum_level
        if sat_luma < target_luma:
            mix = min(0.65, (target_luma - sat_luma) / max(1e-6, 1.0 - sat_luma))
            rr = vr + (1.0 - vr) * mix
            gg = vg + (1.0 - vg) * mix
            bb = vb + (1.0 - vb) * mix
        else:
            scale = target_luma / max(1e-6, sat_luma)
            rr, gg, bb = vr * scale, vg * scale, vb * scale
        return (
            int(round(rr * 255)),
            int(round(gg * 255)),
            int(round(bb * 255)),
        )

    def _render_audio_zones(
        self, t: float, ctx: RenderContext, a: Any
    ) -> tuple[Color, ZoneColors | None]:
        """3-zone audio visualizer with a left-to-right travelling wave.

        Bass lights the left third, mids the centre and highs the right.  A
        bright wave front continuously sweeps left -> centre -> right, while
        each band still controls its own zone's brightness.  This gives the
        three-zone keyboard motion that a single averaged colour cannot show.
        """
        if a is None:
            colours = [
                scale_color(tuple(c), ctx.brightness)  # type: ignore[arg-type]
                for c in self.settings.zone_colors
            ]
            return average_color(colours), colours

        level = self._sensitivity_level(getattr(a, "level", 0.0))
        bass = clamp(getattr(a, "bass", 0.0))
        mid = clamp(getattr(a, "mid", 0.0))
        high = clamp(getattr(a, "high", 0.0))
        centroid = clamp(getattr(a, "centroid", 0.0))
        beat_age = float(getattr(a, "beat_age", 99.0))
        silence = bool(getattr(a, "silence", True))
        silence_seconds = float(getattr(a, "silence_seconds", 0.0))

        if silence:
            if self.settings.audio_silence_heartbeat and silence_seconds > 5.0:
                factor = heartbeat_factor(t, max(0.3, ctx.speed))
                red = scale_color((255, 0, 0), 0.05 + 0.95 * factor)
                return average_color([red] * 3), [red] * 3
            if self.settings.audio_silence_off:
                black = (0, 0, 0)
                return black, [black, black, black]
            colours = [scale_color(tuple(c), 0.05) for c in self.settings.zone_colors]  # type: ignore[arg-type]
            return average_color(colours), colours

        # Warm bass, green/cyan mids, cool highs.
        positions = (
            0.03 + 0.15 * bass,
            0.42 + 0.16 * mid + 0.04 * centroid,
            0.86 - 0.10 * high + 0.08 * centroid,
        )
        bands = (bass, mid, high)
        # A continuous wave front moves left -> right.  The exponent makes a
        # narrow, readable highlight rather than washing out all three zones.
        phase = (t * 0.42 * max(0.15, ctx.speed)) % 1.0
        front = -0.55 + 3.1 * phase
        colours = []
        for index, band in enumerate(bands):
            colour = palette(AUDIO_PALETTE, positions[index])
            # Each band owns its zone, with the overall level as a gentle
            # floor so quiet tracks still show all three colours.
            band_level = self._sensitivity_level(max(band, level * 0.55))
            value = 0.30 + 0.70 * band_level
            wave_distance = (index - front) / 0.62
            wave = math.exp(-(wave_distance * wave_distance)) * 0.45
            if beat_age < 0.28:
                wave += math.exp(-beat_age * 9.0) * 0.22
            colour = scale_color(colour, min(1.25, value + wave))
            colours.append(colour)
        return average_color(colours), colours

    def _render_audio(self, t: float, ctx: RenderContext, a: Any) -> Color:
        if a is None:
            return ctx.base
        style = self.settings.audio_style
        level = self._sensitivity_level(getattr(a, "level", 0.0))
        # Bands stay unboosted so the colour balance still represents the
        # actual timbre.  Sensitivity only lifts the overall level.
        bass = clamp(getattr(a, "bass", 0.0))
        mid = clamp(getattr(a, "mid", 0.0))
        high = clamp(getattr(a, "high", 0.0))
        centroid = clamp(getattr(a, "centroid", 0.0))
        beat = bool(getattr(a, "beat", False))
        beat_age = float(getattr(a, "beat_age", 99.0))
        silence = bool(getattr(a, "silence", True))
        silence_seconds = float(getattr(a, "silence_seconds", 0.0))

        if silence:
            if self.settings.audio_silence_heartbeat and silence_seconds > 5.0:
                factor = heartbeat_factor(t, max(0.3, ctx.speed))
                return scale_color((255, 0, 0), 0.05 + 0.95 * factor)
            if self.settings.audio_silence_off:
                return (0, 0, 0)
            return scale_color(ctx.base, 0.05)

        if style == "adaptive":
            return self._render_adaptive(t, ctx, a, level, bass, mid, high, centroid)

        if style == "classic":
            # Original behaviour: colour transform by default, bass strobe.
            if bass > 0.55 and beat:
                if t - self._classic_last > 0.12:
                    self._classic_strobe = not self._classic_strobe
                    self._classic_last = t
                if self._classic_strobe:
                    return hsv((t * 0.075) % 1.0, 1.0, 1.0)
                return (0, 0, 0)
            return hsv((t * 0.075) % 1.0, 1.0, 1.0)

        if style == "vu":
            if level < 0.55:
                color = lerp_color((0, 255, 60), (255, 220, 0), level / 0.55)
            else:
                color = lerp_color((255, 220, 0), (255, 20, 0), (level - 0.55) / 0.45)
            return self._beat_pop(scale_color(color, 0.15 + 0.85 * level), beat_age)

        if style == "pulse":
            # Brightness follows volume; the chosen colour stays the same.
            color = scale_color(ctx.base, 0.10 + 0.90 * level)
            return self._beat_pop(color, beat_age)

        if style == "beat":
            # Beat Pulse: jump to full brightness on each detected beat, then
            # settle at level 1 instead of fading almost to off.  Use beat_age
            # so the envelope starts at the real beat, not every frame the beat
            # flag stays true.
            age = max(0.0, beat_age)
            decay = math.exp(-age * 4.2)
            value = 0.25 + 0.75 * decay
            color = scale_color(ctx.base, value)
            if age < 0.075:
                # A short white leading edge makes the thump obvious.
                color = lerp_color(color, (255, 255, 255), 0.25 * (1.0 - age / 0.075))
            return color

        if style == "both":
            # Frequency + Beat: Frequency chooses the colour; the beat envelope
            # uses brightness levels 1-4.  Level 4 on the beat, level 1 after.
            color = self._frequency_colour(
                level, centroid, bass, high, full_brightness=True
            )
            age = max(0.0, beat_age)
            decay = math.exp(-age * 4.2)
            return scale_color(color, 0.25 + 0.75 * decay)

        if style == "rainbow":
            # Colour rotates over time; brightness follows volume.
            hue = (t * 0.06 + level * 0.35 + centroid * 0.15) % 1.0
            color = hsv(hue, 1.0, 0.12 + 0.88 * level)
            return self._beat_pop(color, beat_age)

        # Frequency (default): the spectrum chooses the colour, the volume
        # chooses the brightness.  Strong bass pulls the palette warm; strong
        # treble pulls it cool.  This is the classic RGB audio-visualizer look.
        color = self._frequency_colour(level, centroid, bass, high)
        # Optional Beat pop; leave it off for pure frequency-only colour.
        return self._beat_pop(color, beat_age)

    # ------------------------------------------------------------------
    # Screen
    # ------------------------------------------------------------------
    def _render_screen(self, t: float, ctx: RenderContext, s: Any) -> tuple[Color, list[Color] | None]:
        if s is None:
            return ctx.base, None
        color = tuple(getattr(s, "color", (0, 0, 0)))
        zones = getattr(s, "zones", None)
        if self.settings.screen_mode == "zones" and zones:
            return color, [tuple(z) for z in zones]  # type: ignore[return-value]
        # Screen sync follows the screen colour only; no white beat overlay.
        return color, None  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            return {
                "mode": self._mode,
                "effect_id": self._effect_id,
                "color": self._current_color,
                "zones": list(self._current_zones or []),
                "fps": self._fps,
                "running": self._running,
                "frames": self._frames,
                "last_error": (
                    self.controller.last_error if self.controller is not None else ""
                ),
            }

    @property
    def current_color(self) -> Color:
        return self._current_color



