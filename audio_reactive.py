"""Optional audio-reactive input: measures what is playing through the speakers.

Uses WASAPI loopback (via the optional ``soundcard`` package) so no microphone
is needed and no audio is recorded or stored: only a smoothed loudness / bass
level is published for the overlay's glow, aurora and accent pulse. If the
package or an output device is missing the feature quietly stays off.
"""

from __future__ import annotations

import math
import threading
import time


class AudioReactive(threading.Thread):
    """Background loopback meter publishing a smoothed 0..1 level."""

    SAMPLE_RATE = 48000
    BLOCK = 1024

    def __init__(self) -> None:
        super().__init__(name="slo-audio-reactive", daemon=True)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._level = 0.0
        self._bass = 0.0
        self._pulse_at = 0.0
        self._available = False
        self._error = ""
        self._rms_floor = -46.0
        self._rms_ceiling = -10.0

    # -- public API -------------------------------------------------------

    @property
    def available(self) -> bool:
        with self._lock:
            return self._available

    @property
    def error(self) -> str:
        with self._lock:
            return self._error

    def stop(self) -> None:
        self._stop_event.set()

    def snapshot(self) -> tuple[float, float, bool]:
        """Return (level, bass, beat_pulse) where beat_pulse is 0..1 decaying."""
        with self._lock:
            level = self._level
            bass = self._bass
            if self._pulse_at <= 0.0:
                pulse = 0.0
            else:
                age = time.monotonic() - self._pulse_at
                pulse = max(0.0, 1.0 - age / 0.22)
            return level, bass, pulse

    # -- capture loop -----------------------------------------------------

    def _set_error(self, message: str) -> None:
        with self._lock:
            self._error = message
            self._available = False
            self._level = 0.0
            self._bass = 0.0

    def run(self) -> None:
        try:
            import numpy as np  # type: ignore
            import soundcard as sc  # type: ignore
        except Exception as exc:  # optional dependency missing
            self._set_error(f"audio capture package unavailable ({exc})")
            return
        while not self._stop_event.is_set():
            try:
                speaker = sc.default_speaker()
                if speaker is None:
                    self._set_error("no output device found")
                    return
                mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
                if mic is None:
                    self._set_error("no loopback device found")
                    return
                with mic.recorder(
                    samplerate=self.SAMPLE_RATE, channels=2, blocksize=self.BLOCK
                ) as recorder:
                    with self._lock:
                        self._available = True
                        self._error = ""
                    self._capture_loop(recorder, np)
            except Exception as exc:  # device unplugged / busy / driver quirk
                self._set_error(str(exc) or exc.__class__.__name__)
                if self._stop_event.wait(2.0):
                    return

    def _capture_loop(self, recorder, np) -> None:
        rms_history: list[float] = []
        window = np.hanning(self.BLOCK) if hasattr(np, "hanning") else None
        freqs = np.fft.rfftfreq(self.BLOCK, 1.0 / self.SAMPLE_RATE)
        bass_mask = (freqs >= 35.0) & (freqs <= 180.0)
        while not self._stop_event.is_set():
            data = recorder.record(numframes=self.BLOCK)
            if data is None or len(data) == 0:
                continue
            mono = np.asarray(data, dtype=np.float32).mean(axis=1)
            if mono.size == 0:
                continue
            rms = float(np.sqrt(np.mean(np.square(mono))) + 1e-9)
            db = 20.0 * math.log10(rms)
            raw = (db - self._rms_floor) / (self._rms_ceiling - self._rms_floor)
            raw = max(0.0, min(1.0, raw))
            # Gentle noise gate so quiet hiss does not make the card glow.
            if raw < 0.06:
                raw = 0.0
            with self._lock:
                prev = self._level
                # Fast attack, slower release -> feels like a VU meter.
                alpha = 0.55 if raw > prev else 0.16
                level = prev + (raw - prev) * alpha
                self._level = max(0.0, min(1.0, level))

                bass = 0.0
                try:
                    spectrum = np.abs(np.fft.rfft(mono * window if window is not None else mono))
                    band = spectrum[bass_mask]
                    if band.size:
                        bass = float(np.mean(band)) / (self.BLOCK * 0.25)
                        bass = max(0.0, min(1.0, bass))
                except Exception:
                    bass = level
                prev_bass = self._bass
                b_alpha = 0.6 if bass > prev_bass else 0.18
                self._bass = max(0.0, min(1.0, prev_bass + (bass - prev_bass) * b_alpha))

                rms_history.append(level)
                if len(rms_history) > 45:
                    rms_history.pop(0)
                now = time.monotonic()
                baseline = sum(rms_history) / len(rms_history)
                if (
                    level > 0.42
                    and level > baseline * 1.28
                    and now - self._pulse_at > 0.24
                ):
                    self._pulse_at = now
