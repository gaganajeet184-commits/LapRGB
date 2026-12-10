"""Capture the active Windows output for offline audio analysis.

This is a diagnostic helper, not part of the app.  It waits for real playback,
then records a bounded mono WAV so the exact Spotify mix can be analysed.
"""

from __future__ import annotations

import sys
import time
import wave
from pathlib import Path

import numpy as np
import soundcard as sc


OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("starboy_capture.wav")
MAX_WAIT = 600.0
MAX_RECORD = 260.0
SILENCE_STOP = 8.0
START_RMS = 0.006
SAMPLE_RATE = 48000


def main() -> int:
    speaker = sc.default_speaker()
    if speaker is None:
        print("no default speaker", flush=True)
        return 1
    mic = sc.get_microphone(speaker.id, include_loopback=True)
    if mic is None:
        print("no loopback microphone", flush=True)
        return 1

    print(f"speaker={speaker.name}", flush=True)
    print("waiting for playback...", flush=True)
    started = None
    voiced_s = 0.0
    silent_s = 0.0
    frames = 0
    peak = 0.0
    last_report = 0.0
    pre: list[np.ndarray] = []

    with mic.recorder(samplerate=SAMPLE_RATE, channels=2, blocksize=1024) as rec:
        with wave.open(str(OUT), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            wait_start = time.perf_counter()
            while True:
                data = rec.record(numframes=1024)
                mono = data.mean(axis=1).astype(np.float32)
                rms = float(np.sqrt(np.mean(mono * mono) + 1e-12))
                now = time.perf_counter()
                if started is None:
                    pre.append(mono)
                    pre = pre[-48:]
                    if rms >= START_RMS:
                        voiced_s += len(mono) / SAMPLE_RATE
                        if voiced_s >= 0.35:
                            started = now
                            print(f"recording started at {time.strftime('%H:%M:%S')}", flush=True)
                            for block in pre:
                                pcm = np.clip(block * 32767.0, -32768, 32767).astype(np.int16)
                                wav.writeframes(pcm.tobytes())
                                frames += len(block)
                    elif now - wait_start > MAX_WAIT:
                        print("timed out waiting for playback", flush=True)
                        return 2
                    continue

                pcm = np.clip(mono * 32767.0, -32768, 32767).astype(np.int16)
                wav.writeframes(pcm.tobytes())
                frames += len(mono)
                peak = max(peak, float(np.max(np.abs(mono))))
                if rms >= START_RMS * 0.45:
                    silent_s = 0.0
                    voiced_s += len(mono) / SAMPLE_RATE
                else:
                    silent_s += len(mono) / SAMPLE_RATE
                elapsed = frames / SAMPLE_RATE
                if now - last_report > 5.0:
                    last_report = now
                    print(
                        f"recording {elapsed:6.1f}s  rms={rms:.4f}  peak={peak:.3f}",
                        flush=True,
                    )
                if elapsed >= MAX_RECORD:
                    print("reached max record length", flush=True)
                    break
                if elapsed > 15.0 and silent_s >= SILENCE_STOP:
                    print("stopped after silence", flush=True)
                    break

    print(f"wrote {OUT} ({frames / SAMPLE_RATE:.1f}s, {frames * 2 / 1024 / 1024:.1f} MiB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
