"""Audio capture and analysis.

Primary capture is WASAPI loopback of the active output device. This works for
laptop speakers, wired headphones and Bluetooth A2DP (including KB-33) because
it captures the render stream, not a physical input. Stereo Mix is only a
fallback.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .log import get_logger

log = get_logger("audio")


@dataclass
class AudioDevice:
    id: str
    name: str
    kind: str = "input"       # default | loopback | input
    detail: str = ""


@dataclass
class AudioState:
    level: float = 0.0
    rms: float = 0.0
    peak: float = 0.0
    bass: float = 0.0
    mid: float = 0.0
    high: float = 0.0
    centroid: float = 0.0
    beat: bool = False
    beat_age: float = 99.0
    beat_strength: float = 0.0
    onset: bool = False
    onset_age: float = 99.0
    onset_strength: float = 0.0
    onset_serial: int = 0
    onset_band: str = ""
    novelty: float = 0.0
    silence: bool = True
    silence_seconds: float = 0.0
    device_name: str = ""
    status: str = "stopped"
    source: str = ""
    warning: str = ""
    timestamp: float = 0.0


class AudioEngine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state = AudioState()
        self._running = False
        self._capture_thread: threading.Thread | None = None
        self._analysis_thread: threading.Thread | None = None
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=24)
        self._device_id = "default"
        self._sample_rate = 48000
        self._pyaudio = None
        self._pyaudio_stream = None
        self._current_speaker_id = ""
        self._last_device_check = 0.0
        self._noise_gate = 0.0025
        self._beat_threshold = 60

        # Analysis state
        self._level_smooth = 0.0
        self._peak_env = 0.02
        self._bass_history: list[float] = []
        self._last_beat = 0.0
        self._beat_strength = 0.0
        self._onset_history: list[float] = []
        self._last_onset = 0.0
        self._onset_strength = 0.0
        self._onset_serial = 0
        self._onset_band = ""
        self._prev_bands = (0.0, 0.0, 0.0)
        self._prev_rms = 0.0
        self._prev_centroid = 0.0
        self._silence_start: float | None = None

        # FFT windows and frequency masks are constant for a given sample
        # count/rate.  Rebuilding them 50 times a second was unnecessary CPU
        # churn (and frequent allocations) during every audio frame.
        self._analysis_key: tuple[int, int] | None = None
        self._analysis_window: np.ndarray | None = None
        self._analysis_freqs: np.ndarray | None = None
        self._bass_mask: np.ndarray | None = None
        self._mid_mask: np.ndarray | None = None
        self._high_mask: np.ndarray | None = None

    # ------------------------------------------------------------------
    # Device discovery
    # ------------------------------------------------------------------
    def list_devices(self) -> list[AudioDevice]:
        devices: list[AudioDevice] = [
            AudioDevice(
                "default",
                "System audio (default output)",
                "default",
                "Follows speakers, wired headphones or Bluetooth automatically",
            )
        ]

        try:
            import soundcard as sc

            speakers = sc.all_speakers()
            for speaker in speakers:
                name = speaker.name
                detail = "WASAPI loopback"
                if _looks_bluetooth(name):
                    detail += " - Bluetooth"
                devices.append(
                    AudioDevice(f"loopback:{speaker.id}", f"{name} [Loopback]", "loopback", detail)
                )

            for mic in sc.all_microphones(include_loopback=False):
                devices.append(
                    AudioDevice(f"input:{mic.id}", f"{mic.name} [Input]", "input", "Microphone / Stereo Mix")
                )
        except Exception as exc:
            log.warning("soundcard device enumeration failed: %s", exc)
            devices.extend(self._list_sounddevice_inputs())

        # If soundcard failed entirely, still offer sounddevice inputs.
        if len(devices) == 1:
            devices.extend(self._list_sounddevice_inputs())

        # Deduplicate while preserving order.
        seen: set[str] = set()
        unique: list[AudioDevice] = []
        for dev in devices:
            if dev.id in seen:
                continue
            seen.add(dev.id)
            unique.append(dev)
        return unique

    def _list_sounddevice_inputs(self) -> list[AudioDevice]:
        result: list[AudioDevice] = []
        try:
            import sounddevice as sd

            for index, dev in enumerate(sd.query_devices()):
                if dev.get("max_input_channels", 0) <= 0:
                    continue
                name = dev.get("name", f"Input {index}")
                result.append(
                    AudioDevice(f"sd:{index}", f"{name} [Input]", "input", "sounddevice input")
                )
        except Exception as exc:
            log.warning("sounddevice enumeration failed: %s", exc)
        return result

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self, device_id: str = "default") -> None:
        self.stop()
        with self._lock:
            self._device_id = device_id or "default"
            self._state = AudioState(status="starting", device_name=self._device_id)
            self._running = True
            self._level_smooth = 0.0
            self._peak_env = 0.02
            self._bass_history.clear()
            self._last_beat = 0.0
            self._beat_strength = 0.0
            self._onset_history.clear()
            self._last_onset = 0.0
            self._onset_strength = 0.0
            self._onset_serial = 0
            self._onset_band = ""
            self._prev_bands = (0.0, 0.0, 0.0)
            self._prev_rms = 0.0
            self._prev_centroid = 0.0
            self._silence_start = None
        self._drain_queue()

        self._analysis_thread = threading.Thread(
            target=self._analysis_loop, name="AudioAnalysis", daemon=True
        )
        self._analysis_thread.start()
        self._capture_thread = threading.Thread(
            target=self._capture_loop, name="AudioCapture", daemon=True
        )
        self._capture_thread.start()
        log.info("Audio engine started (%s)", device_id)

    def stop(self) -> None:
        with self._lock:
            self._running = False
        self._close_pyaudio()
        capture = self._capture_thread
        analysis = self._analysis_thread
        if capture and capture.is_alive() and capture is not threading.current_thread():
            capture.join(timeout=2.0)
        if analysis and analysis.is_alive() and analysis is not threading.current_thread():
            analysis.join(timeout=2.0)
        self._capture_thread = None
        self._analysis_thread = None
        with self._lock:
            self._state.status = "stopped"
            self._state.level = 0.0
            self._state.beat = False
        log.info("Audio engine stopped")

    def snapshot(self) -> AudioState:
        with self._lock:
            return AudioState(**self._state.__dict__)

    def set_noise_gate(self, value: int) -> None:
        """Set the RMS floor used to decide that a frame is silence.

        The UI exposes 0-50; map that to 0.0005-0.05 RMS.
        """
        try:
            self._noise_gate = max(0.0005, min(0.05, float(value) / 1000.0))
        except (TypeError, ValueError):
            self._noise_gate = 0.0025

    def set_beat_threshold(self, value: int) -> None:
        """Set how strong a bass hit must be to count as a beat.

        0 is sensitive; 100 only accepts strong, obvious beats.  The default
        of 60 deliberately ignores light taps and quiet bass notes.
        """
        try:
            self._beat_threshold = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            self._beat_threshold = 60

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------
    def _capture_loop(self) -> None:
        log.info("Audio capture thread started (id=%s)", threading.get_ident())
        # Try soundcard loopback first, then PyAudioWPatch, then sounddevice input.
        while self._running:
            try:
                if self._capture_soundcard():
                    continue
            except Exception as exc:
                log.debug("soundcard capture failed: %s", exc)
            if not self._running:
                break
            try:
                if self._capture_pyaudio():
                    continue
            except Exception as exc:
                log.debug("PyAudioWPatch capture failed: %s", exc)
            if not self._running:
                break
            try:
                if self._capture_sounddevice():
                    continue
            except Exception as exc:
                log.debug("sounddevice capture failed: %s", exc)
            if not self._running:
                break
            self._set_status("error: no usable audio capture device")
            time.sleep(2.0)

    def _capture_soundcard(self) -> bool:
        import soundcard as sc

        mic, speaker_name = self._resolve_soundcard_mic(sc)
        if mic is None:
            return False

        channels = 2
        try:
            with mic.recorder(samplerate=self._sample_rate, channels=channels, blocksize=1024) as rec:
                self._set_status(f"capturing: {speaker_name}", source="WASAPI loopback")
                last_check = time.perf_counter()
                while self._running:
                    data = rec.record(numframes=1024)
                    if data is None or len(data) == 0:
                        continue
                    mono = _to_mono(data)
                    self._push(mono)
                    now = time.perf_counter()
                    if self._device_id == "default" and now - last_check > 2.0:
                        last_check = now
                        try:
                            current = sc.default_speaker()
                            if (
                                (self._current_speaker_id and current.id != self._current_speaker_id)
                                or current.name != speaker_name
                            ):
                                log.info("Default output changed to %s; restarting capture", current.name)
                                break
                        except Exception:
                            pass
            return True
        except Exception as exc:
            log.warning("Loopback recorder error: %s", exc)
            self._set_status(f"loopback error: {exc}")
            return False

    def _resolve_soundcard_mic(self, sc: Any) -> tuple[Any | None, str]:
        device_id = self._device_id
        try:
            if device_id == "default":
                speaker = sc.default_speaker()
                if speaker is None:
                    return None, ""
                self._current_speaker_id = speaker.id
                mic = self._get_loopback(sc, speaker)
                return mic, speaker.name

            if device_id.startswith("loopback:"):
                speaker_id = device_id.split(":", 1)[1]
                speaker = None
                for candidate in sc.all_speakers():
                    if candidate.id == speaker_id:
                        speaker = candidate
                        break
                if speaker is None:
                    speaker = sc.default_speaker()
                self._current_speaker_id = speaker.id
                mic = self._get_loopback(sc, speaker)
                return mic, speaker.name

            if device_id.startswith("input:"):
                mic_id = device_id.split(":", 1)[1]
                for mic in sc.all_microphones(include_loopback=True):
                    if mic.id == mic_id:
                        return mic, mic.name
                return None, ""
        except Exception as exc:
            log.warning("Could not resolve soundcard device: %s", exc)
        return None, ""

    @staticmethod
    def _get_loopback(sc: Any, speaker: Any) -> Any | None:
        for key in (speaker.id, speaker.name):
            try:
                mic = sc.get_microphone(key, include_loopback=True)
                if mic is not None:
                    return mic
            except Exception:
                continue
        return None

    def _capture_pyaudio(self) -> bool:
        import pyaudiowpatch as pyaudio

        p = pyaudio.PyAudio()
        stream = None
        try:
            info = self._find_pyaudio_loopback(p)
            if info is None:
                return False
            channels = max(1, min(2, int(info.get("maxInputChannels", 2))))
            rate = int(info.get("defaultSampleRate", 48000))
            self._sample_rate = rate

            def callback(in_data, frame_count, time_info, status):
                if not self._running:
                    return (None, pyaudio.paComplete)
                try:
                    arr = np.frombuffer(in_data, dtype=np.float32)
                    if channels > 1:
                        arr = arr.reshape(-1, channels).mean(axis=1)
                    self._push(arr.astype(np.float32, copy=False))
                except Exception:
                    pass
                return (None, pyaudio.paContinue)

            stream = p.open(
                format=pyaudio.paFloat32,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=int(info["index"]),
                frames_per_buffer=1024,
                stream_callback=callback,
            )
            self._pyaudio = p
            self._pyaudio_stream = stream
            self._set_status(f"capturing: {info.get('name', 'WASAPI loopback')}", source="PyAudioWPatch loopback")
            stream.start_stream()
            while self._running and stream.is_active():
                time.sleep(0.1)
            return True
        finally:
            try:
                if stream is not None:
                    stream.stop_stream()
                    stream.close()
            except Exception:
                pass
            try:
                p.terminate()
            except Exception:
                pass
            self._pyaudio = None
            self._pyaudio_stream = None

    def _find_pyaudio_loopback(self, p: Any) -> dict | None:
        try:
            if self._device_id == "default":
                return p.get_default_wasapi_loopback()
        except Exception:
            pass

        # Match a soundcard speaker name against PyAudio loopback names.
        target = ""
        try:
            import soundcard as sc

            if self._device_id.startswith("loopback:"):
                speaker_id = self._device_id.split(":", 1)[1]
                for speaker in sc.all_speakers():
                    if speaker.id == speaker_id:
                        target = speaker.name
                        break
            else:
                target = sc.default_speaker().name
        except Exception:
            pass

        try:
            loopbacks = list(p.get_loopback_device_info_generator())
        except Exception:
            loopbacks = []
        if not loopbacks:
            return None
        if target:
            for info in loopbacks:
                if target.lower() in info.get("name", "").lower():
                    return info
        return loopbacks[0]

    def _capture_sounddevice(self) -> bool:
        import sounddevice as sd

        device_index = self._resolve_sounddevice_input(sd)
        if device_index is None:
            return False
        info = sd.query_devices(device_index)
        rate = int(info.get("default_samplerate", 48000))
        self._sample_rate = rate
        channels = 1 if info.get("max_input_channels", 1) < 2 else 2

        def callback(indata, frames, time_info, status):
            if not self._running:
                return
            try:
                mono = _to_mono(indata)
                self._push(mono)
            except Exception:
                pass

        with sd.InputStream(
            device=device_index,
            channels=channels,
            samplerate=rate,
            blocksize=1024,
            callback=callback,
        ):
            self._set_status(f"capturing: {info.get('name', 'input')}", source="sounddevice input")
            while self._running:
                time.sleep(0.1)
        return True

    def _resolve_sounddevice_input(self, sd: Any) -> int | None:
        if self._device_id.startswith("sd:"):
            try:
                return int(self._device_id.split(":", 1)[1])
            except ValueError:
                return None
        # Prefer Stereo Mix / What U Hear for system audio.
        best = None
        best_score = -1
        for index, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) <= 0:
                continue
            name = dev.get("name", "").lower()
            score = 0
            if "stereo mix" in name or "what u hear" in name or "wave out" in name:
                score = 100
            elif "loopback" in name:
                score = 90
            elif "microphone" in name:
                score = 10
            if score > best_score:
                best_score = score
                best = index
        return best

    def _push(self, mono: np.ndarray) -> None:
        if mono is None or len(mono) == 0:
            return
        try:
            self._queue.put_nowait(mono.astype(np.float32, copy=False))
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(mono.astype(np.float32, copy=False))
            except queue.Full:
                pass

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------
    def _analysis_loop(self) -> None:
        log.info("Audio analysis thread started (id=%s)", threading.get_ident())
        blocks: list[np.ndarray] = []
        while self._running:
            got = False
            while True:
                try:
                    block = self._queue.get_nowait()
                except queue.Empty:
                    break
                blocks.append(block)
                got = True
                if len(blocks) > 8:
                    blocks.pop(0)
            if got and blocks:
                samples = np.concatenate(blocks[-4:]) if len(blocks) >= 4 else np.concatenate(blocks)
                self._analyse(samples)
            time.sleep(0.02)

    def _analyse(self, samples: np.ndarray) -> None:
        if len(samples) < 256:
            return
        samples = np.asarray(samples, dtype=np.float32)
        samples = samples[-8192:]
        count = len(samples)
        rms = float(np.sqrt(np.mean(np.square(samples)) + 1e-12))
        peak = float(np.max(np.abs(samples)) + 1e-12)

        # Cache the window and band masks for this sample count/rate.  The FFT
        # itself is small; recreating hanning(), rfftfreq() and three boolean
        # masks on every 20 ms analysis was avoidable allocation and CPU.
        key = (count, self._sample_rate)
        if self._analysis_key != key or self._analysis_window is None:
            window = np.hanning(count).astype(np.float32)
            freqs = np.fft.rfftfreq(count, 1.0 / self._sample_rate)
            self._analysis_key = key
            self._analysis_window = window
            self._analysis_freqs = freqs
            self._bass_mask = (freqs >= 20.0) & (freqs < 160.0)
            self._mid_mask = (freqs >= 160.0) & (freqs < 2000.0)
            self._high_mask = (freqs >= 2000.0) & (freqs < 12000.0)

        assert self._analysis_window is not None
        assert self._analysis_freqs is not None
        assert self._bass_mask is not None
        assert self._mid_mask is not None
        assert self._high_mask is not None
        fft = np.fft.rfft(samples * self._analysis_window)
        spectrum = fft.real * fft.real + fft.imag * fft.imag
        total = float(np.sum(spectrum)) + 1e-12

        bass = float(np.clip(np.sum(spectrum[self._bass_mask]) / total * 1.8, 0.0, 1.0))
        mid = float(np.clip(np.sum(spectrum[self._mid_mask]) / total * 1.8, 0.0, 1.0))
        high = float(np.clip(np.sum(spectrum[self._high_mask]) / total * 1.8, 0.0, 1.0))
        centroid_hz = (
            float(np.sum(self._analysis_freqs * spectrum) / total) if total > 0 else 0.0
        )
        centroid = _log_norm(centroid_hz, 80.0, 8000.0)

        # Auto gain: follow the loudest recent RMS, decay slowly.
        self._peak_env = max(rms, self._peak_env * 0.9985, 0.006)
        level = float(np.clip(rms / max(self._peak_env, 0.02), 0.0, 1.0))
        if rms < self._noise_gate:
            level = 0.0

        # Fast attack, slow release.
        if level > self._level_smooth:
            self._level_smooth = 0.55 * level + 0.45 * self._level_smooth
        else:
            self._level_smooth = 0.10 * level + 0.90 * self._level_smooth

        now = time.perf_counter()

        # ------------------------------------------------------------------
        # Accent / onset detection.
        #
        # Bass-only beat detection is reliable on dance music, but it misses
        # acoustic tracks, vocals and mid/high percussion.  Track rises in all
        # three bands plus the overall RMS and centroid, then compare that
        # novelty against its own recent history.  This is what lets the
        # keyboard react in the middle of a song instead of only on obvious
        # bass drops.
        # ------------------------------------------------------------------
        prev_bass, prev_mid, prev_high = self._prev_bands
        bass_rise = max(0.0, bass - prev_bass)
        mid_rise = max(0.0, mid - prev_mid)
        high_rise = max(0.0, high - prev_high)
        band_rise = bass_rise + 0.75 * mid_rise + 0.50 * high_rise
        rms_rise = max(0.0, rms - self._prev_rms) / max(self._peak_env, 0.02)
        centroid_move = abs(centroid - self._prev_centroid)
        novelty = band_rise * 2.2 + rms_rise * 1.6 + centroid_move * 0.8
        self._onset_history.append(novelty)
        if len(self._onset_history) > 43:
            self._onset_history.pop(0)
        onset_now = False
        if len(self._onset_history) >= 10:
            history = np.asarray(self._onset_history[:-1], dtype=np.float32)
            onset_mean = float(np.mean(history))
            onset_std = float(np.std(history))
            onset_threshold = onset_mean + max(onset_std, 0.015)
            if (
                novelty > max(onset_threshold, 0.035)
                and level > 0.035
                and now - self._last_onset > 0.10
            ):
                onset_now = True
                self._last_onset = now
                self._onset_strength = float(
                    np.clip(
                        novelty / max(0.05, onset_threshold * 1.15),
                        0.0,
                        1.5,
                    )
                )
                band_rises = {
                    "bass": bass_rise,
                    "mid": mid_rise * 0.75,
                    "high": high_rise * 0.50,
                }
                strongest_band, strongest_rise = max(
                    band_rises.items(), key=lambda item: item[1]
                )
                self._onset_band = (
                    strongest_band if strongest_rise >= 0.004 else "mixed"
                )
                self._onset_serial += 1

        # Bass beat detection: accept only a sharp low-band kick.  Mid/high
        # note onsets are tracked separately as accents; promoting every onset
        # to a beat made Adaptive flicker on vocals and chords.
        self._bass_history.append(bass)
        if len(self._bass_history) > 43:
            self._bass_history.pop(0)
        beat_now = False
        if len(self._bass_history) >= 20:
            history = np.asarray(self._bass_history[:-1], dtype=np.float32)
            mean = float(np.mean(history))
            std = float(np.std(history))
            previous = float(self._bass_history[-2]) if len(self._bass_history) >= 2 else 0.0
            rise = bass - previous
            threshold_pct = max(0.0, min(1.0, self._beat_threshold / 100.0))
            min_bass = 0.02 + 0.18 * threshold_pct
            ratio_gate = 1.25 + 1.40 * threshold_pct
            rise_gate = 0.018 + 0.040 * threshold_pct
            rms_gate = max(self._noise_gate * 2.0, 0.008 + 0.014 * threshold_pct)
            threshold = mean + max(1.5 * std, mean * 0.30)
            if (
                bass > max(threshold, min_bass)
                and bass > 0.02
                and rise > max(rise_gate, mean * 0.12)
                and bass / (mean + 1e-9) > ratio_gate
                and level > 0.06 + 0.10 * threshold_pct
                and rms > rms_gate
                and now - self._last_beat > 0.30
            ):
                beat_now = True
                self._last_beat = now
                self._beat_strength = float(np.clip(bass / (mean + 1e-9), 0.0, 8.0))

        # Do not promote every mid/high note onset to a beat.  That made the
        # Adaptive style flash on vocals and chords between real kicks.

        beat_age = now - self._last_beat
        beat = beat_age < 0.10
        onset_age = now - self._last_onset
        onset = onset_age < 0.10
        self._prev_bands = (bass, mid, high)
        self._prev_rms = rms
        self._prev_centroid = centroid

        if self._level_smooth < 0.012:
            if self._silence_start is None:
                self._silence_start = now
            silence_seconds = now - self._silence_start
        else:
            self._silence_start = None
            silence_seconds = 0.0
        silence = silence_seconds > 1.0

        with self._lock:
            self._state.level = self._level_smooth
            self._state.rms = rms
            self._state.peak = peak
            self._state.bass = float(np.clip(bass, 0.0, 1.0))
            self._state.mid = float(np.clip(mid, 0.0, 1.0))
            self._state.high = float(np.clip(high, 0.0, 1.0))
            self._state.centroid = centroid
            self._state.beat = beat
            self._state.beat_age = beat_age
            self._state.beat_strength = self._beat_strength
            self._state.onset = onset
            self._state.onset_age = onset_age
            self._state.onset_strength = self._onset_strength
            self._state.onset_serial = self._onset_serial
            self._state.onset_band = self._onset_band
            self._state.novelty = float(novelty)
            self._state.silence = silence
            self._state.silence_seconds = silence_seconds
            self._state.timestamp = time.time()
            if beat_now:
                self._state.beat = True
                self._state.beat_age = 0.0
            if onset_now:
                self._state.onset = True
                self._state.onset_age = 0.0

    def _set_status(self, status: str, source: str = "") -> None:
        with self._lock:
            self._state.status = status
            if source:
                self._state.source = source
            self._state.device_name = status.replace("capturing: ", "")

    def _drain_queue(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _close_pyaudio(self) -> None:
        stream = self._pyaudio_stream
        p = self._pyaudio
        self._pyaudio_stream = None
        self._pyaudio = None
        if stream is not None:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
        if p is not None:
            try:
                p.terminate()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_mono(data: Any) -> np.ndarray:
    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    return arr.reshape(-1)


def _log_norm(value: float, low: float, high: float) -> float:
    if value <= 0:
        return 0.0
    return float(
        np.clip((math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low)), 0.0, 1.0)
    )


def _looks_bluetooth(name: str) -> bool:
    lowered = name.lower()
    return any(
        token in lowered
        for token in ("bluetooth", "hands-free", "handsfree", "a2dp", "headset", "kb-33", "stereo")
    )
