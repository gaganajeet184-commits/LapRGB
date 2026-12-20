"""Screen sampling for screen-sync lighting."""

from __future__ import annotations

import colorsys
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from .constants import PRESETS
from .gdi_capture import GDIScreenCapture
from .log import get_logger

log = get_logger("screen")


@dataclass
class ScreenMonitor:
    index: int
    label: str
    width: int
    height: int


@dataclass
class ScreenState:
    color: tuple[int, int, int] = (0, 0, 0)
    zones: list[tuple[int, int, int]] = field(default_factory=list)
    status: str = "stopped"
    timestamp: float = 0.0
    fps: float = 0.0
    luma: float = 0.0


class ScreenEngine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state = ScreenState()
        self._running = False
        self._thread: threading.Thread | None = None
        self._monitor_index = 1
        self._mode = "dominant"
        self._colour_mode = "nearest"
        self._fps_target = 15
        self._saturation = 1.0
        self._smoothing = 0.0
        self._scale = 1.0
        self._color: tuple[int, int, int] | None = None
        self._zones: list[tuple[int, int, int]] | None = None

    # ------------------------------------------------------------------
    def list_monitors(self) -> list[ScreenMonitor]:
        try:
            import mss

            with mss.mss() as sct:
                monitors = sct.monitors
                result = []
                for index, mon in enumerate(monitors):
                    if index == 0:
                        continue
                    width = int(mon.get("width", 0))
                    height = int(mon.get("height", 0))
                    result.append(
                        ScreenMonitor(index, f"Monitor {index} ({width}x{height})", width, height)
                    )
                return result
        except Exception as exc:
            log.warning("Could not enumerate monitors: %s", exc)
            return [ScreenMonitor(1, "Primary monitor", 0, 0)]

    def start(
        self,
        monitor_index: int = 1,
        mode: str = "dominant",
        colour_mode: str = "nearest",
        fps: int = 15,
        saturation: int = 100,
        smoothing: int = 0,
        scale: int = 100,
    ) -> None:
        self.stop()
        with self._lock:
            self._monitor_index = max(1, int(monitor_index))
            self._mode = mode
            self._colour_mode = colour_mode if colour_mode in {"nearest", "exact"} else "nearest"
            self._fps_target = max(5, min(30, int(fps)))
            self._saturation = max(0.5, min(2.5, saturation / 100.0))
            self._smoothing = max(0.0, min(0.95, smoothing / 100.0))
            # Normal screen colours use levels 3-4.  The dark-scene rule
            # below overrides this with literal levels 0-3.
            self._scale = max(0.75, min(1.0, scale / 100.0))
            self._color = None
            self._zones = None
            self._state = ScreenState(status="starting")
            self._running = True
        self._thread = threading.Thread(target=self._loop, name="ScreenEngine", daemon=True)
        self._thread.start()
        log.info("Screen engine started (monitor=%s mode=%s fps=%s)", monitor_index, mode, fps)

    def update(
        self,
        *,
        monitor_index: int | None = None,
        mode: str | None = None,
        colour_mode: str | None = None,
        fps: int | None = None,
        saturation: int | None = None,
        smoothing: int | None = None,
        scale: int | None = None,
    ) -> None:
        """Apply settings live without restarting the capture thread."""
        with self._lock:
            if monitor_index is not None:
                self._monitor_index = max(1, int(monitor_index))
            if mode is not None:
                self._mode = mode
            if colour_mode in {"nearest", "exact"}:
                self._colour_mode = colour_mode
            if fps is not None:
                self._fps_target = max(5, min(30, int(fps)))
            if saturation is not None:
                self._saturation = max(0.5, min(2.5, int(saturation) / 100.0))
            if smoothing is not None:
                self._smoothing = max(0.0, min(0.95, int(smoothing) / 100.0))
            if scale is not None:
                self._scale = max(0.75, min(1.0, int(scale) / 100.0))

    def stop(self) -> None:
        with self._lock:
            self._running = False
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        with self._lock:
            self._state.status = "stopped"
        log.info("Screen engine stopped")

    def snapshot(self) -> ScreenState:
        with self._lock:
            return ScreenState(
                color=self._state.color,
                zones=list(self._state.zones),
                status=self._state.status,
                timestamp=self._state.timestamp,
                fps=self._state.fps,
                luma=self._state.luma,
            )

    # ------------------------------------------------------------------
    def _loop(self) -> None:
        try:
            import mss
        except Exception as exc:
            self._set_status(f"mss unavailable: {exc}")
            return

        grabber = GDIScreenCapture()
        use_gdi = grabber.available
        if use_gdi:
            log.info("Screen capture using reusable GDI bitmap")
        else:
            log.info("GDI capture unavailable; using mss full-frame fallback")

        try:
            while self._running:
                try:
                    with mss.mss() as sct:
                        monitors = sct.monitors
                        index = self._monitor_index
                        if index >= len(monitors):
                            index = 1
                        monitor = monitors[index]
                        method = "GDI" if use_gdi else "mss"
                        self._set_status(f"capturing monitor {index} ({method})")
                        frame_time = time.perf_counter()
                        frames = 0
                        fps_time = frame_time
                        while self._running:
                            if self._monitor_index != index:
                                index = self._monitor_index
                                if index >= len(monitors):
                                    index = 1
                                monitor = monitors[index]
                                method = "GDI" if use_gdi else "mss"
                                self._set_status(f"capturing monitor {index} ({method})")

                            t0 = time.perf_counter()
                            source_w = int(monitor.get("width", 0))
                            source_h = int(monitor.get("height", 0))
                            target_w, target_h, step = _capture_size(
                                source_w, source_h
                            )
                            frame = None
                            if use_gdi:
                                frame = grabber.grab(monitor, (target_w, target_h))
                                if frame is None:
                                    # Fall back permanently rather than trying
                                    # a failing GDI call every frame.
                                    use_gdi = False
                                    log.warning(
                                        "GDI capture stopped working; using mss fallback"
                                    )
                            if frame is None:
                                shot = sct.grab(monitor)
                                frame = _small_from_bgra(np.asarray(shot), step)

                            color, zones, luma = self._sample(frame)
                            self._apply_smoothing(color, zones, luma)

                            frames += 1
                            now = time.perf_counter()
                            if now - fps_time >= 1.0:
                                fps = frames / (now - fps_time)
                                frames = 0
                                fps_time = now
                                with self._lock:
                                    self._state.fps = fps

                            target = 1.0 / self._fps_target
                            sleep = target - (time.perf_counter() - t0)
                            if sleep > 0:
                                time.sleep(sleep)
                except Exception as exc:
                    log.warning("Screen capture error: %s", exc)
                    self._set_status(f"error: {exc}")
                    time.sleep(1.0)
        finally:
            grabber.close()

    def _sample(self, pixels: np.ndarray) -> tuple[tuple[int, int, int], list[tuple[int, int, int]], float]:
        """Sample an already-small RGB frame.

        The GDI path writes directly into a ~160x90 bitmap, and the mss
        fallback downsamples before calling here.  Keeping this stage at a
        fixed small size is what prevents the screen engine from allocating a
        full 1920x1080 buffer for every frame.
        """
        if pixels.size == 0:
            return (0, 0, 0), [], 0.0

        # A nearly black, colourless scene is handled before the normal
        # prominent-colour path.  Without this, a black frame falls back to
        # dim white and the keyboard stays lit in a dark room.  The rule is
        # deliberately limited to black/white scenes so normal coloured
        # content keeps its existing mapping.
        dark_colour = _dark_monochrome_colour(pixels)
        if dark_colour is not None:
            # Levels are literal keyboard brightness levels.  Do not apply
            # the 75-100% normal-screen scale: level 1 must remain level 1.
            return dark_colour, [], _luma(dark_colour)

        if self._mode == "zones":
            w = pixels.shape[1]
            third = max(1, w // 3)
            zones = [
                self._extract(pixels[:, :third]),
                self._extract(pixels[:, third : 2 * third]),
                self._extract(pixels[:, 2 * third :]),
            ]
            color = _average(zones)
            luma = _luma(color)
            return color, zones, luma

        color = self._extract(pixels)
        luma = _luma(color)
        return color, [], luma

    def _extract(self, pixels: np.ndarray) -> tuple[int, int, int]:
        # One rule for normal and zone modes: use the most prominent vivid
        # colour.  "ambient" is only kept for old settings and is no longer
        # offered in the UI.
        if self._mode == "ambient":
            color = _average_pixels(pixels)
        else:
            color = _dominant_color(pixels)

        # Full RGB can display muddy colours like brown, but the LEDs often
        # make them look wrong.  "nearest" snaps to the closest clean keyboard
        # preset: vivid colours at full brightness, muddy/dark colours at the
        # sampled brightness.  "exact" sends the sampled RGB unchanged.
        if self._colour_mode == "nearest":
            color = _nearest_keyboard_colour(color)

        # Optional saturation boost around the same luma.
        color = _saturate(color, self._saturation)
        # Scale and floor.  The dark-scene rule handles pure black and
        # black/white frames before this path; remaining dark frames retain
        # the visible dim-white fallback instead of looking broken.
        color = tuple(max(0, min(255, int(round(c * self._scale)))) for c in color)
        if max(color) < 4:
            color = (4, 4, 4)
        return color  # type: ignore[return-value]

    def _apply_smoothing(
        self,
        color: tuple[int, int, int],
        zones: list[tuple[int, int, int]],
        luma: float,
    ) -> None:
        alpha = 1.0 - self._smoothing
        with self._lock:
            if self._color is None:
                self._color = color
            else:
                self._color = tuple(
                    int(round(self._color[i] + (color[i] - self._color[i]) * alpha))
                    for i in range(3)
                )
            if zones:
                if self._zones is None:
                    self._zones = zones
                else:
                    self._zones = [
                        tuple(
                            int(round(self._zones[i][j] + (zones[i][j] - self._zones[i][j]) * alpha))
                            for j in range(3)
                        )
                        for i in range(3)
                    ]
            else:
                # A dark frame or a switch back to single-colour mode must not
                # leave stale zone colours in the snapshot.
                self._zones = None
            self._state.color = self._color  # type: ignore[assignment]
            self._state.zones = list(self._zones or [])
            self._state.luma = luma
            self._state.timestamp = time.time()
            self._state.status = "capturing"

    def _set_status(self, status: str) -> None:
        with self._lock:
            self._state.status = status


# ---------------------------------------------------------------------------
# Capture helpers
# ---------------------------------------------------------------------------

def _capture_size(width: int, height: int) -> tuple[int, int, int]:
    """Return destination size and the equivalent mss stride.

    A ~160x90 sample is enough to choose one keyboard colour while keeping the
    same area fraction for tiny-logo rejection.  GDI is asked to produce
    exactly that size, while the fallback uses the returned stride to keep the
    same sampling density.  At 30 FPS this cuts screen-sync CPU roughly in half
    compared with the old ~320x180 sample.
    """
    if width <= 0 or height <= 0:
        return 1, 1, 1
    step = max(1, min(width, height) // 90)
    return max(1, width // step), max(1, height // step), step


def _small_from_bgra(frame: np.ndarray, step: int) -> np.ndarray:
    """Copy a small RGB view out of an mss BGRA frame.

    Only the small result is copied; the full mss frame is left for mss/the
    allocator to recycle.
    """
    step = max(1, int(step))
    return np.ascontiguousarray(frame[::step, ::step, 2::-1])


# ---------------------------------------------------------------------------
# Colour helpers (numpy)
# ---------------------------------------------------------------------------

def _average_pixels(pixels: np.ndarray) -> tuple[int, int, int]:
    """Average the colourful pixels, ignoring white/grey desktop backgrounds.

    A normal desktop has large white chat/document areas.  A plain average turns
    every screen-sync colour into washed-out white.  If there is enough
    colourful content, average only that; otherwise fall back to the full frame.
    """
    flat = pixels.reshape(-1, 3).astype(np.float32)
    if flat.size == 0:
        return (0, 0, 0)
    mx = flat.max(axis=1)
    mn = flat.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    luma = 0.299 * flat[:, 0] + 0.587 * flat[:, 1] + 0.114 * flat[:, 2]

    # First choice: vivid colour.  Second: any muted colour.  Only if there is
    # no colour at all do we use white (bright screen) or dim white (black).
    vivid = (sat > 0.40) & (luma > 20.0) & (luma < 245.0)
    if int(vivid.sum()) >= 4:
        mean = flat[vivid].mean(axis=0)
        return (int(mean[0]), int(mean[1]), int(mean[2]))

    colourful = (sat > 0.25) & (luma > 20.0) & (luma < 245.0)
    if int(colourful.sum()) >= 4:
        mean = flat[colourful].mean(axis=0)
        return (int(mean[0]), int(mean[1]), int(mean[2]))

    if float(luma.mean()) < 30.0:
        return (36, 36, 36)  # dim white for a black / almost-black screen
    return (255, 255, 255)  # white or grey screen with no colour at all


def _average(colors: list[tuple[int, int, int]]) -> tuple[int, int, int]:
    if not colors:
        return (0, 0, 0)
    return (
        sum(c[0] for c in colors) // len(colors),
        sum(c[1] for c in colors) // len(colors),
        sum(c[2] for c in colors) // len(colors),
    )


def _pick_colour_bin(
    rgb: np.ndarray,
    mask: np.ndarray,
    *,
    weighted: bool,
) -> tuple[int, int, int] | None:
    """Return one real pixel from the winning colour bin.

    ``weighted`` is used for the bright-colour tier: hue and saturation/value
    decide which colour is most eye-catching.  The fallback tier uses area
    instead, so a large olive jacket can beat a small skin-tone patch.

    HSV is calculated only for the selected pixels.  The previous version
    built full-frame float hue/saturation arrays even when the winning colour
    covered a small part of the screen.
    """
    pix = rgb[mask]
    if pix.size == 0:
        return None
    p = pix.astype(np.float32)
    mx = p.max(axis=1)
    mn = p.min(axis=1)
    delta = mx - mn
    sat = delta / np.maximum(mx, 1.0)
    value = mx / 255.0

    hue = np.zeros_like(mx)
    nonzero = delta > 0.0
    idx = (mx == p[:, 0]) & nonzero
    hue[idx] = ((p[idx, 1] - p[idx, 2]) / delta[idx]) % 6.0
    idx = (mx == p[:, 1]) & nonzero
    hue[idx] = ((p[idx, 2] - p[idx, 0]) / delta[idx]) + 2.0
    idx = (mx == p[:, 2]) & nonzero
    hue[idx] = ((p[idx, 0] - p[idx, 1]) / delta[idx]) + 4.0
    hue = (hue / 6.0) % 1.0

    if weighted:
        # Group by 24 hue bins (15 degrees) so a textured/shaded region like a
        # forest, jacket or acrylic panel stays together instead of splitting
        # across 16 saturation/value sub-bins.  Use moderate salience weighting
        # (sat * sqrt(value)) so vivid regions beat dull tints without letting
        # tiny neon UI icons hijack a large forest-green or deep-red area.
        hb = np.clip((hue * 24.0).astype(np.int32), 0, 23)
        weights = sat * np.sqrt(np.maximum(value, 0.0))
        scores = np.bincount(hb, weights=weights, minlength=24)
        top = int(np.argmax(scores))
        selected = pix[hb == top]
    else:
        # 24 hue bins (15 degrees) keep one jacket/object from splitting across
        # neighbouring bins.  Count pixels, not salience: in a mostly white
        # frame the large muted object is the meaningful colour.
        hb = np.clip((hue * 24.0).astype(np.int32), 0, 23)
        scores = np.bincount(hb, minlength=24)
        top = int(np.argmax(scores))
        selected = pix[hb == top]

    if selected.size == 0:
        return None

    # Pick a real pixel, not an average, without sorting every selected pixel.
    # A 5-bit RGB histogram is enough to find the dominant shade; the pixel
    # nearest that bin's centre is returned exactly as it appeared on screen.
    # This replaces np.unique(axis=0), which spent significant CPU and memory
    # sorting tens of thousands of rows on every screen frame.
    values = selected.astype(np.uint8, copy=False)
    keys = (
        (values[:, 0].astype(np.int32) >> 3) << 10
        | (values[:, 1].astype(np.int32) >> 3) << 5
        | (values[:, 2].astype(np.int32) >> 3)
    )
    counts = np.bincount(keys, minlength=32 * 32 * 32)
    top = int(np.argmax(counts))
    bin_pixels = values[keys == top]
    centre = np.array(
        (
            ((top >> 10) & 31) * 8 + 4,
            ((top >> 5) & 31) * 8 + 4,
            (top & 31) * 8 + 4,
        ),
        dtype=np.int16,
    )
    diff = bin_pixels.astype(np.int16) - centre
    best = bin_pixels[int(np.argmin(np.sum(diff * diff, axis=1)))]
    return (int(best[0]), int(best[1]), int(best[2]))


def _dark_monochrome_colour(pixels: np.ndarray) -> tuple[int, int, int] | None:
    """Return a keyboard level for a nearly black black/white scene.

    The regular sampler maps a black screen to dim white.  That is useful for
    a mostly dark desktop, but a dark movie scene with white subtitles should
    not light up the whole keyboard at normal brightness.  This rule applies
    only when:

    * at least 90% of the frame is near-black, and
    * less than 0.5% of the frame contains a meaningful chromatic colour.

    A frame with no white pixels is a complete blackout (level 0).  If white
    text or a small highlight is present, brightness is chosen from how much
    white area there is: 1 for tiny highlights/subtitles, up to 3 for the
    largest white areas possible in a 90%-black frame.  The values are literal
    level RGB values, not the normal screen-sync 75-100% scale.
    """
    if pixels.size == 0:
        return None

    flat = pixels.reshape(-1, 3)
    total = int(flat.shape[0])
    if total == 0:
        return None

    mx = flat.max(axis=1)
    mn = flat.min(axis=1)
    delta = mx.astype(np.int16) - mn.astype(np.int16)
    luma = (
        flat[:, 0].astype(np.int32) * 299
        + flat[:, 1].astype(np.int32) * 587
        + flat[:, 2].astype(np.int32) * 114
    )

    # 24/255 is dark enough to include compressed black and near-black backgrounds.
    black_count = int(np.count_nonzero(luma <= 24_000))
    if black_count * 100 < total * 90:
        return None

    # Ignore tiny coloured logos; require the scene to be effectively
    # black/white before changing its brightness.  The thresholds match the
    # normal muted-colour tier so a genuine coloured subject is preserved.
    chromatic = (
        (delta.astype(np.int32) * 100 >= mx.astype(np.int32) * 18)
        & (mx >= 39)
        & (luma > 15_000)
    )
    chromatic_count = int(np.count_nonzero(chromatic))
    if chromatic_count * 1000 > total * 5:
        return None

    # Treat bright neutral (white/grey) pixels as white content.  A low
    # saturation limit keeps a coloured highlight from being counted as white.
    white = (
        (luma >= 120_000)
        & (delta.astype(np.int32) * 100 <= mx.astype(np.int32) * 20)
    )
    white_count = int(np.count_nonzero(white))

    if white_count == 0:
        return (0, 0, 0)
    if white_count * 100 < total * 2:
        level = 1
    elif white_count * 100 < total * 10:
        level = 2
    elif white_count * 100 < total * 25:
        level = 3
    else:
        level = 4

    value = (0, 64, 128, 191, 255)[level]
    return (value, value, value)


def _dominant_color(pixels: np.ndarray) -> tuple[int, int, int]:
    """Pick the most eye-catching colour, with a meaningful fallback.

    Two tiers:

    1. A bright, saturated colour must cover a meaningful area (~0.5% of the
       frame).  This stops a tiny YouTube logo from painting the keyboard
       while the pink wall or orange screen is the obvious colour.
    2. If there is no sufficiently large bright colour, choose the largest
       muted chromatic object (the olive jacket in a white room), ignoring
       near-white walls.  Only a truly colourless frame falls back to white
       or dim white.

    It always returns one exact pixel from the winning colour bin; it never
    averages or blends different screen colours.  The masks use integer
    comparisons on the original uint8 frame, so no full-frame float RGB copy
    is allocated for each captured frame.
    """
    if pixels.size == 0:
        return (0, 0, 0)

    flat = pixels.reshape(-1, 3)
    if flat.size == 0:
        return (0, 0, 0)

    total = int(flat.shape[0])
    mx = flat.max(axis=1)
    mn = flat.min(axis=1)
    delta = mx.astype(np.int16) - mn.astype(np.int16)
    luma = (
        flat[:, 0].astype(np.int32) * 299
        + flat[:, 1].astype(np.int32) * 587
        + flat[:, 2].astype(np.int32) * 114
    )

    # Integer equivalents of the salience thresholds:
    #   saturation >= 0.48 -> delta * 100 >= mx * 48
    #   value      >= 0.28 -> mx >= 72  (keeps forest/matrix green & deep red)
    #   luma > 22 / < 245  -> 22000 / 245000
    vivid = (
        (delta.astype(np.int32) * 100 >= mx.astype(np.int32) * 48)
        & (mx >= 72)
        & (luma > 22_000)
        & (luma < 245_000)
    )
    notable = (
        (delta.astype(np.int32) * 100 >= mx.astype(np.int32) * 18)
        & (mx >= 39)
        & (mx <= 229)
        & (luma > 15_000)
        & (luma < 245_000)
    )
    vivid_count = int(vivid.sum())
    notable_count = int(notable.sum())
    vivid_min = max(64, int(total * 0.015))
    notable_min = max(32, int(total * 0.01))

    # If vivid colours cover only a tiny sliver (< 4% of the screen, such as
    # small desktop/taskbar icons) while a muted colour covers a large area
    # (>= 12% and >= 4x the vivid pixels), prefer the large screen colour.
    prefer_notable = (
        vivid_count < int(total * 0.04)
        and notable_count >= max(int(total * 0.12), vivid_count * 4)
    )
    if not prefer_notable and vivid_count >= vivid_min:
        picked = _pick_colour_bin(flat, vivid, weighted=True)
        if picked is not None:
            return picked

    # Tier 2: no large bright colour.  Choose the largest muted chromatic
    # object, but reject near-white walls and near-black shadows.
    if notable_count >= notable_min:
        picked = _pick_colour_bin(flat, notable, weighted=False)
        if picked is not None:
            return picked

    weighted_luma = float(luma.mean()) / 1000.0
    if weighted_luma < 30.0:
        return (36, 36, 36)  # dim white for a black / almost-black screen
    return (255, 255, 255)  # white or grey screen with no colour at all


# Presets that look clean on the keyboard LEDs.  Pure white is excluded so a
# colourless screen still falls back to white instead of a pale tint.
_KEYBOARD_COLOURS: list[tuple[int, int, int]] = [
    rgb for name, rgb in PRESETS if name != "White"
]
_OLIVE_PRESET: tuple[int, int, int] = (85, 107, 47)


def _colour_saturation(color: tuple[int, int, int]) -> float:
    maximum = max(color)
    minimum = min(color)
    return (maximum - minimum) / maximum if maximum else 0.0


# Saturated presets only.  Warm White and Ice Blue are useful for genuinely
# muted screens, but they must not win the hue match for a yellow coat or a
# wheat field: that was turning gold into beige.
_CHROMATIC_COLOURS: list[tuple[int, int, int]] = [
    rgb for rgb in _KEYBOARD_COLOURS if _colour_saturation(rgb) >= 0.50
]


def _is_muddy_colour(color: tuple[int, int, int]) -> bool:
    """Return True for dark or washed-out colours that LEDs render badly."""
    r, g, b = color
    maximum = max(r, g, b)
    minimum = min(r, g, b)
    if maximum <= 0:
        return True
    saturation = (maximum - minimum) / maximum
    value = maximum / 255.0
    return saturation < 0.45 or value < 0.60


def _nearest_keyboard_colour(color: tuple[int, int, int]) -> tuple[int, int, int]:
    """Snap screen colours to the closest clean keyboard preset.

    Rules:
    * Pink / magenta hues (305-340 degrees) become Hot Pink ``#ff2080``.  The
      Blade Runner wall is sampled much darker than it looks, but it is still
      obviously pink, so it should not turn into dark purple.
    * Orange hues (12-42 degrees) become Orange ``#ff6000``.  A large orange
      wall or video frame must stay orange; it must not be stolen by the gold
      preset just because the sampled pixel is a little yellow.
    * Golden / wheat hues (42-52 degrees) become Gold ``#ffc400``.  This keeps
      a yellow coat crisp instead of snapping it to Warm White.
    * Low-saturation greys and tinted dark scenes (< 32% saturation, e.g.
      stormy grey-blue or foggy warm grey) keep their sampled shade instead of
      being snapped into Olive or a vivid preset.
    * Olive ``#556b2f`` only matches genuine yellow-green olive colours
      (62-108 degrees, >= 34% saturation) so warm browns and slate greys never
      collapse into Olive.
    * Bright colours snap to the nearest saturated preset at full brightness.
      Pastel presets are excluded here so they cannot wash out a vivid colour.
    * Muddy/dark saturated colours keep their sampled brightness, so brown
      becomes a dim orange rather than a bright orange.
    * Pure white, dim white and near-grey colours are left alone.
    """
    r, g, b = color
    if max(r, g, b) - min(r, g, b) < 10:
        return color

    hue, saturation, value = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    hue_deg = hue * 360.0
    if saturation < 0.32:
        return color

    if 305.0 <= hue_deg <= 340.0 and saturation >= 0.55:
        return (255, 32, 128)  # Hot Pink

    # Warm hues need an explicit split.  A broad gold rule used to swallow
    # ordinary orange video frames (the orange wall in Blade Runner sampled
    # around 30 degrees) and paint them yellow.  Keep orange and gold in
    # separate, narrow sectors; the muddy-colour scaling below still turns a
    # dark brown sample into a dim orange.
    forced: tuple[int, int, int] | None = None
    if 12.0 <= hue_deg < 42.0 and saturation >= 0.45:
        forced = (255, 96, 0)  # Orange
    elif 42.0 <= hue_deg <= 52.0 and saturation >= 0.45 and value >= 0.40:
        forced = (255, 196, 0)  # Gold

    if forced is not None:
        best = forced
    else:
        olive_ok = 62.0 <= hue_deg <= 108.0 and saturation >= 0.34
        pool = _CHROMATIC_COLOURS if saturation >= 0.45 else _KEYBOARD_COLOURS
        candidates = [preset for preset in pool if olive_ok or preset != _OLIVE_PRESET]
        best = color
        best_score = 10**9
        # Match by hue first with a light saturation tie-breaker so dark/muted
        # shades are never pulled toward Olive purely because Olive is darker
        # in 3D RGB space than the other presets.
        for preset in candidates:
            pr, pg, pb = preset
            ph, ps, _pv = colorsys.rgb_to_hsv(pr / 255.0, pg / 255.0, pb / 255.0)
            hue_delta = abs(hue - ph)
            hue_delta = min(hue_delta, 1.0 - hue_delta)
            sat_delta = abs(saturation - ps)
            score = hue_delta * hue_delta + 0.015 * sat_delta * sat_delta
            if score < best_score:
                best_score = score
                best = preset

    # Genuine olive objects (e.g. an olive jacket) stay identifiable at Olive's
    # natural dark level rather than dimming away, unless the scene is near-black.
    if best == _OLIVE_PRESET and 0.30 <= value < 0.65:
        return best

    if not _is_muddy_colour(color):
        return best

    # Match the screen colour's brightness so a brown area becomes a dim
    # orange, not a full-power orange.
    target_luma = _luma(color)
    preset_luma = _luma(best)
    factor = target_luma / max(1.0, preset_luma)
    factor = max(0.0, min(1.0, factor))
    return (
        int(round(best[0] * factor)),
        int(round(best[1] * factor)),
        int(round(best[2] * factor)),
    )


def _luma(color: tuple[int, int, int]) -> float:
    return 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]


def _saturate(color: tuple[int, int, int], boost: float) -> tuple[int, int, int]:
    gray = _luma(color)
    return tuple(
        max(0, min(255, int(round(gray + (c - gray) * boost))))
        for c in color
    )  # type: ignore[return-value]
