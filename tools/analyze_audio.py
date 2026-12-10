"""Analyse a WAV file with the same audio/adaptive engine used by the app.

This is an offline diagnostic helper.  It never touches the keyboard and does
not need administrator privileges.

Example:
    python tools/analyze_audio.py path/to/song.wav --sensitivity 134
"""

from __future__ import annotations

import argparse
import colorsys
import csv
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rgbapp.audio as audio_module
from rgbapp.audio import AudioEngine
from rgbapp.effects import EffectEngine
from rgbapp.settings import Settings


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def perf_counter(self) -> float:
        return self.t

    def time(self) -> float:
        return self.t


def load_wav(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as wav:
        rate = wav.getframerate()
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        if width != 2:
            raise ValueError(f"expected 16-bit PCM, got {width * 8}-bit")
        raw = wav.readframes(wav.getnframes())
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return rate, data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("wav", type=Path)
    parser.add_argument("--sensitivity", type=int, default=134)
    parser.add_argument("--csv", type=Path, default=None)
    parser.add_argument("--step", type=float, default=0.021)
    args = parser.parse_args()

    rate, data = load_wav(args.wav)
    clock = FakeClock()
    original_time = audio_module.time
    audio_module.time = clock  # type: ignore[assignment]
    try:
        engine = AudioEngine()
        engine._sample_rate = rate
        engine._noise_gate = 0.0005
        settings = Settings()
        settings.audio_sensitivity = args.sensitivity
        settings.audio_style = "adaptive"
        effects = EffectEngine(None, settings, None, None, None)
        ctx = SimpleNamespace(base=(0, 0, 0), speed=1.0)

        block = 1024
        step_frames = max(block, int(round(args.step * rate)))
        rows: list[dict] = []
        last_onset_serial = 0
        onset_events = 0
        bands: dict[str, int] = {}
        beat_events = 0
        last_beat_frame = -10

        for start in range(0, len(data) - block, step_frames):
            clock.t += step_frames / rate
            engine._analyse(data[start : start + block])
            state = engine.snapshot()
            color = effects._render_audio(clock.t, ctx, state)
            hue, sat, val = colorsys.rgb_to_hsv(*(c / 255.0 for c in color))
            luma = (0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]) / 255.0
            if state.onset_serial > last_onset_serial:
                added = state.onset_serial - last_onset_serial
                onset_events += added
                bands[state.onset_band] = bands.get(state.onset_band, 0) + added
                last_onset_serial = state.onset_serial
            if state.beat and clock.t - last_beat_frame > 0.5:
                beat_events += 1
                last_beat_frame = clock.t
            rows.append(
                {
                    "t": round(clock.t, 3),
                    "level": round(state.level, 4),
                    "bass": round(state.bass, 4),
                    "mid": round(state.mid, 4),
                    "high": round(state.high, 4),
                    "centroid": round(state.centroid, 4),
                    "beat": int(state.beat),
                    "beat_age": round(state.beat_age, 4),
                    "onset_strength": round(state.onset_strength, 4),
                    "onset_serial": state.onset_serial,
                    "onset_band": state.onset_band,
                    "hue": round(hue * 360.0, 1),
                    "sat": round(sat, 4),
                    "val": round(val, 4),
                    "luma": round(luma, 4),
                    "colour": color,
                    "pattern": getattr(effects, "_adaptive_pattern", ""),
                    "shade": round(getattr(effects, "_adaptive_shade", 0.0), 4),
                    "pos": round(getattr(effects, "_adaptive_pos", 0.0), 4),
                }
            )
    finally:
        audio_module.time = original_time  # type: ignore[assignment]

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    duration = len(data) / rate
    print(f"file={args.wav.name} duration={duration:.1f}s rate={rate}")
    print(
        f"onsets={onset_events} bands={bands} beat_events={beat_events} "
        f"white_frames={sum(r['colour'] == (255, 255, 255) for r in rows)} "
        f"black_frames={sum(r['colour'] == (0, 0, 0) for r in rows)}"
    )
    print("  time   level  bass  mid  high  hue  luma  onsets  whites  blacks")
    window = 5.0
    for index in range(0, len(rows), max(1, int(round(window / args.step)))):
        chunk = rows[index : index + max(1, int(round(window / args.step)))]
        if not chunk:
            break
        print(
            f"{chunk[0]['t']:6.1f}s "
            f"{np.mean([r['level'] for r in chunk]):5.2f} "
            f"{np.mean([r['bass'] for r in chunk]):5.2f} "
            f"{np.mean([r['mid'] for r in chunk]):4.2f} "
            f"{np.mean([r['high'] for r in chunk]):4.2f} "
            f"{np.mean([r['hue'] for r in chunk if r['sat'] > 0.35] or [0]):4.0f} "
            f"{np.mean([r['luma'] for r in chunk]):4.2f} "
            f"{chunk[-1]['onset_serial'] - chunk[0]['onset_serial']:6d} "
            f"{sum(r['colour'] == (255, 255, 255) for r in chunk):6d} "
            f"{sum(r['colour'] == (0, 0, 0) for r in chunk):6d}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
