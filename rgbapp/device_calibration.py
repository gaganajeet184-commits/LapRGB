"""Generic per-device RGB colour calibration profiles.

Each controllable device (laptop keyboard, Sony DualShock 4 controller, each
OpenRGB device, and the Bluetooth LED strip) can store its own independent
colour-balance, hue, saturation, and gamma adjustments in ``Settings`` under
``device_calibrations[device_key]``.

When a device's profile is disabled or at neutral defaults (100% RGB gains,
0 deg hue shift, 100% saturation, 100% gamma), ``calibrate_for_device`` takes an
identity fast path with zero floating-point work so gaming / low-overhead mode
pays no extra CPU cost.
"""

from __future__ import annotations

import colorsys
from dataclasses import asdict, dataclass
from typing import Any, Iterable

Color = tuple[int, int, int]

GAIN_MIN = 0
GAIN_MAX = 150
HUE_SHIFT_MIN = -30
HUE_SHIFT_MAX = 30
SATURATION_MIN = 50
SATURATION_MAX = 150
GAMMA_MIN = 60
GAMMA_MAX = 240

DEFAULT_PROFILE_DICT: dict[str, Any] = {
    "enabled": True,
    "red_gain": 100,
    "green_gain": 100,
    "blue_gain": 100,
    "hue_shift": 0,
    "saturation": 100,
    "gamma": 100,
}

CALIBRATION_PRESETS: list[tuple[str, dict[str, Any]]] = [
    (
        "Neutral",
        {
            "enabled": True,
            "red_gain": 100,
            "green_gain": 100,
            "blue_gain": 100,
            "hue_shift": 0,
            "saturation": 100,
            "gamma": 100,
        },
    ),
    (
        "Warm / Red boost",
        {
            "enabled": True,
            "red_gain": 100,
            "green_gain": 62,
            "blue_gain": 55,
            "hue_shift": 0,
            "saturation": 105,
            "gamma": 115,
        },
    ),
    (
        "Curb green",
        {
            "enabled": True,
            "red_gain": 100,
            "green_gain": 75,
            "blue_gain": 95,
            "hue_shift": 0,
            "saturation": 100,
            "gamma": 110,
        },
    ),
    (
        "Deep gamma",
        {
            "enabled": True,
            "red_gain": 100,
            "green_gain": 100,
            "blue_gain": 100,
            "hue_shift": 0,
            "saturation": 105,
            "gamma": 150,
        },
    ),
]


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        parsed = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def clamp_rgb(rgb: Iterable[int]) -> Color:
    values = list(rgb)
    while len(values) < 3:
        values.append(0)
    return (
        max(0, min(255, int(values[0]))),
        max(0, min(255, int(values[1]))),
        max(0, min(255, int(values[2]))),
    )


@dataclass(frozen=True)
class DeviceCalibration:
    """User-tunable per-device RGB calibration parameters."""

    enabled: bool = True
    red_gain: int = 100
    green_gain: int = 100
    blue_gain: int = 100
    hue_shift: int = 0
    saturation: int = 100
    gamma: int = 100

    @classmethod
    def from_dict(cls, raw: Any) -> "DeviceCalibration":
        if isinstance(raw, DeviceCalibration):
            return raw
        if not isinstance(raw, dict):
            return cls()
        return cls(
            enabled=bool(raw.get("enabled", True)),
            red_gain=_clamp_int(raw.get("red_gain"), GAIN_MIN, GAIN_MAX, 100),
            green_gain=_clamp_int(raw.get("green_gain"), GAIN_MIN, GAIN_MAX, 100),
            blue_gain=_clamp_int(raw.get("blue_gain"), GAIN_MIN, GAIN_MAX, 100),
            hue_shift=_clamp_int(
                raw.get("hue_shift"), HUE_SHIFT_MIN, HUE_SHIFT_MAX, 0
            ),
            saturation=_clamp_int(
                raw.get("saturation"), SATURATION_MIN, SATURATION_MAX, 100
            ),
            gamma=_clamp_int(raw.get("gamma"), GAMMA_MIN, GAMMA_MAX, 100),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def is_neutral(self) -> bool:
        return (
            self.red_gain == 100
            and self.green_gain == 100
            and self.blue_gain == 100
            and self.hue_shift == 0
            and self.saturation == 100
            and self.gamma == 100
        )

    def is_identity(self) -> bool:
        return (not self.enabled) or self.is_neutral()


def normalise_device_calibrations(raw: Any) -> dict[str, dict[str, Any]]:
    """Return a clean ``device_key -> profile dict`` mapping for Settings."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, dict[str, Any]] = {}
    for key, value in raw.items():
        device_key = str(key or "").strip()
        if not device_key:
            continue
        profile = DeviceCalibration.from_dict(value)
        if profile.is_neutral() and profile.enabled:
            continue
        cleaned[device_key] = profile.to_dict()
    return cleaned


def get_device_calibration(settings: Any, device_key: str) -> DeviceCalibration:
    """Read the calibration profile for ``device_key`` (neutral if unset)."""
    key = str(device_key or "").strip()
    if not key or settings is None:
        return DeviceCalibration()
    table = getattr(settings, "device_calibrations", None)
    if not isinstance(table, dict):
        return DeviceCalibration()
    entry = table.get(key)
    if entry is None:
        return DeviceCalibration()
    return DeviceCalibration.from_dict(entry)


def set_device_calibration(
    settings: Any, device_key: str, profile: DeviceCalibration | dict[str, Any]
) -> DeviceCalibration:
    """Store (or prune if default) a device's calibration profile in ``settings``."""
    key = str(device_key or "").strip()
    parsed = DeviceCalibration.from_dict(profile)
    if not key or settings is None:
        return parsed
    table = getattr(settings, "device_calibrations", None)
    if not isinstance(table, dict):
        table = {}
        settings.device_calibrations = table
    if parsed.is_neutral() and parsed.enabled:
        table.pop(key, None)
    else:
        table[key] = parsed.to_dict()
    return parsed


def is_device_calibration_active(settings: Any, device_key: str) -> bool:
    """Return True if ``device_key`` has a non-neutral enabled calibration."""
    return not get_device_calibration(settings, device_key).is_identity()


def apply_device_calibration(rgb: Color, profile: DeviceCalibration) -> Color:
    """Apply ``profile`` to one canonical RGB colour."""
    r_in, g_in, b_in = clamp_rgb(rgb)
    if profile.is_identity():
        return (r_in, g_in, b_in)
    if r_in == 0 and g_in == 0 and b_in == 0:
        return (0, 0, 0)

    r = r_in / 255.0
    g = g_in / 255.0
    b = b_in / 255.0

    if profile.hue_shift != 0 or profile.saturation != 100:
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        if s > 0.0:
            if profile.hue_shift != 0:
                h = (h + profile.hue_shift / 360.0) % 1.0
            if profile.saturation != 100:
                s = max(0.0, min(1.0, s * (profile.saturation / 100.0)))
            r, g, b = colorsys.hsv_to_rgb(h, s, v)

    if profile.gamma != 100:
        exponent = profile.gamma / 100.0
        r = r ** exponent
        g = g ** exponent
        b = b ** exponent

    if profile.red_gain != 100:
        r = min(1.0, max(0.0, r * (profile.red_gain / 100.0)))
    if profile.green_gain != 100:
        g = min(1.0, max(0.0, g * (profile.green_gain / 100.0)))
    if profile.blue_gain != 100:
        b = min(1.0, max(0.0, b * (profile.blue_gain / 100.0)))

    return (
        max(0, min(255, int(round(r * 255.0)))),
        max(0, min(255, int(round(g * 255.0)))),
        max(0, min(255, int(round(b * 255.0)))),
    )


def calibrate_for_device(rgb: Color, settings: Any, device_key: str) -> Color:
    """Apply the saved calibration for ``device_key`` if active."""
    profile = get_device_calibration(settings, device_key)
    if profile.is_identity():
        return clamp_rgb(rgb)
    return apply_device_calibration(rgb, profile)


def calibrate_colours_for_device(
    colours: Iterable[Color], settings: Any, device_key: str
) -> list[Color]:
    """Calibrate a list/sequence of colours for ``device_key`` in one lookup."""
    profile = get_device_calibration(settings, device_key)
    if profile.is_identity():
        return [clamp_rgb(c) for c in colours]
    return [apply_device_calibration(c, profile) for c in colours]


# ---------------------------------------------------------------------------
# Guided "What colour do you see?" calibration wizard
# ---------------------------------------------------------------------------

WIZARD_STRENGTHS: tuple[tuple[str, float], ...] = (
    ("Subtle", 0.65),
    ("Normal", 1.00),
    ("Strong", 1.35),
)

CALIBRATION_WIZARD_STEPS: tuple[dict[str, Any], ...] = (
    {
        "id": "white",
        "title": "Step 1 of 4 — Check pure White",
        "target_name": "White",
        "target_rgb": (255, 255, 255),
        "prompt": "The app is sending pure White to this device. What colour do you actually see?",
        "choices": (
            ("ok", "Clean White (looks right)", "Keep current white balance"),
            ("blueish", "Blueish / Cool / Swimming-pool blue", "Curbs overpowering Blue and Green LEDs"),
            ("cyan", "Cyan / Aqua tint", "Curbs Green and Blue equally"),
            ("greenish", "Greenish tint", "Curbs overpowering Green LEDs"),
            ("yellowish", "Yellowish / Warm tint", "Curbs Red and Green slightly"),
            ("pinkish", "Pinkish / Magenta tint", "Curbs Red and Blue"),
            ("reddish", "Reddish / Orange tint", "Curbs overpowering Red LEDs"),
        ),
    },
    {
        "id": "yellow",
        "title": "Step 2 of 4 — Check Yellow",
        "target_name": "Yellow",
        "target_rgb": (255, 224, 0),
        "prompt": "Now the app is sending Yellow. What colour do you actually see on the device?",
        "choices": (
            ("ok", "Clean Yellow (looks right)", "Keep current Red/Green balance"),
            ("green", "Green / Lime-green (too much green)", "Lowers Green gain so Red and Yellow appear cleanly"),
            ("orange", "Orange / Too red (too much red)", "Lowers Red gain slightly so Yellow stays yellow"),
            ("pale", "Pale / Washed-out yellow", "Boosts saturation and gamma"),
        ),
    },
    {
        "id": "forest",
        "title": "Step 3 of 4 — Check Forest Green",
        "target_name": "Forest Green",
        "target_rgb": (24, 160, 88),
        "prompt": "Now the app is sending Forest Green. What colour do you actually see on the device?",
        "choices": (
            ("ok", "Rich Forest Green (looks right)", "Keep current green/teal and gamma balance"),
            ("teal", "Teal / Cyan (too much blue)", "Curbs Blue gain and shifts hue slightly away from cyan"),
            ("neon", "Neon / Matrix green (too bright or yellow)", "Softens Green gain and deepens gamma"),
            ("pale", "Washed out / Too pale", "Deepens gamma and lifts saturation for rich mid-tones"),
            ("dark", "Too dark / Dim", "Lowers gamma so dark greens remain visible"),
        ),
    },
    {
        "id": "violet",
        "title": "Step 4 of 4 — Check Indigo / Violet",
        "target_name": "Indigo / Violet",
        "target_rgb": (105, 0, 255),
        "prompt": "Finally, the app is sending Indigo / Violet. What colour do you actually see?",
        "choices": (
            ("ok", "Deep Indigo / Violet (looks right)", "Keep current Red/Blue violet balance"),
            ("pink", "Pink / Magenta (too much red)", "Curbs Red gain and shifts hue toward blue-violet"),
            ("blue", "Pure Blue (not enough purple)", "Boosts Red gain and shifts hue toward violet"),
            ("pale", "Pale Lavender / Washed out", "Deepens gamma and boosts saturation"),
        ),
    },
)


def _scale_gain(gain: int, factor: float, strength: float) -> int:
    effective = max(0.25, min(1.65, 1.0 + (factor - 1.0) * strength))
    return _clamp_int(gain * effective, GAIN_MIN, GAIN_MAX, gain)


def apply_wizard_answer(
    base_profile: DeviceCalibration,
    step_id: str,
    answer_id: str,
    strength: float = 1.0,
) -> DeviceCalibration:
    """Return an updated ``DeviceCalibration`` given a wizard diagnosis answer."""
    strength = max(0.3, min(1.8, float(strength)))
    red = base_profile.red_gain
    green = base_profile.green_gain
    blue = base_profile.blue_gain
    hue = base_profile.hue_shift
    sat = base_profile.saturation
    gamma = base_profile.gamma

    if answer_id == "ok":
        return DeviceCalibration(
            enabled=True,
            red_gain=red,
            green_gain=green,
            blue_gain=blue,
            hue_shift=hue,
            saturation=sat,
            gamma=gamma,
        )

    if step_id == "white":
        if answer_id == "blueish":
            green = _scale_gain(green, 0.68, strength)
            blue = _scale_gain(blue, 0.50, strength)
        elif answer_id == "cyan":
            green = _scale_gain(green, 0.72, strength)
            blue = _scale_gain(blue, 0.72, strength)
        elif answer_id == "greenish":
            green = _scale_gain(green, 0.66, strength)
            blue = _scale_gain(blue, 0.92, strength)
        elif answer_id == "yellowish":
            red = _scale_gain(red, 0.82, strength)
            green = _scale_gain(green, 0.85, strength)
        elif answer_id == "pinkish":
            red = _scale_gain(red, 0.80, strength)
            blue = _scale_gain(blue, 0.80, strength)
        elif answer_id == "reddish":
            red = _scale_gain(red, 0.70, strength)
            green = _scale_gain(green, 0.92, strength)

    elif step_id == "yellow":
        if answer_id == "green":
            green = _scale_gain(green, 0.62, strength)
            if red < 100:
                red = _scale_gain(red, 1.15, strength)
        elif answer_id == "orange":
            red = _scale_gain(red, 0.78, strength)
            if green < 110:
                green = _scale_gain(green, 1.10, strength)
        elif answer_id == "pale":
            sat = _clamp_int(sat + 15 * strength, SATURATION_MIN, SATURATION_MAX, sat)
            gamma = _clamp_int(gamma + 15 * strength, GAMMA_MIN, GAMMA_MAX, gamma)
            blue = _scale_gain(blue, 0.85, strength)

    elif step_id == "forest":
        if answer_id == "teal":
            blue = _scale_gain(blue, 0.70, strength)
            hue = _clamp_int(hue - 6 * strength, HUE_SHIFT_MIN, HUE_SHIFT_MAX, hue)
        elif answer_id == "neon":
            green = _scale_gain(green, 0.85, strength)
            gamma = _clamp_int(gamma + 20 * strength, GAMMA_MIN, GAMMA_MAX, gamma)
            hue = _clamp_int(hue + 4 * strength, HUE_SHIFT_MIN, HUE_SHIFT_MAX, hue)
        elif answer_id == "pale":
            gamma = _clamp_int(gamma + 28 * strength, GAMMA_MIN, GAMMA_MAX, gamma)
            sat = _clamp_int(sat + 12 * strength, SATURATION_MIN, SATURATION_MAX, sat)
        elif answer_id == "dark":
            gamma = _clamp_int(gamma - 22 * strength, GAMMA_MIN, GAMMA_MAX, gamma)

    elif step_id == "violet":
        if answer_id == "pink":
            red = _scale_gain(red, 0.68, strength)
            hue = _clamp_int(hue - 6 * strength, HUE_SHIFT_MIN, HUE_SHIFT_MAX, hue)
        elif answer_id == "blue":
            red = _scale_gain(red, 1.28, strength)
            hue = _clamp_int(hue + 6 * strength, HUE_SHIFT_MIN, HUE_SHIFT_MAX, hue)
        elif answer_id == "pale":
            gamma = _clamp_int(gamma + 18 * strength, GAMMA_MIN, GAMMA_MAX, gamma)
            sat = _clamp_int(sat + 10 * strength, SATURATION_MIN, SATURATION_MAX, sat)

    return DeviceCalibration(
        enabled=True,
        red_gain=red,
        green_gain=green,
        blue_gain=blue,
        hue_shift=hue,
        saturation=sat,
        gamma=gamma,
    )

