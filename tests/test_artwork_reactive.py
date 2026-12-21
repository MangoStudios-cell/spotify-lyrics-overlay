from __future__ import annotations

import time

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage

from artwork import dominant_color, rgb_hex
from audio_reactive import AudioReactive


def _solid(color: QColor, size: int = 32) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(color)
    return img


def test_dominant_color_none_or_null_returns_fallback():
    fallback = (1, 2, 3)
    assert dominant_color(None, fallback) == fallback
    assert dominant_color(QImage(), fallback) == fallback


def test_dominant_color_grey_white_black_fall_back():
    fallback = (80, 180, 255)
    for color in (QColor(128, 128, 128), QColor(255, 255, 255), QColor(0, 0, 0)):
        assert dominant_color(_solid(color), fallback) == fallback


def test_dominant_color_extracts_vivid_hue():
    red = dominant_color(_solid(QColor(220, 30, 30)))
    blue = dominant_color(_solid(QColor(30, 60, 220)))
    green = dominant_color(_solid(QColor(30, 200, 60)))
    # Hue family preserved (r/g/b ordering) and lifted for readability.
    assert red[0] > red[1] + 60 and red[0] > red[2] + 60
    assert blue[2] > blue[0] + 60 and blue[2] > blue[1] + 30
    assert green[1] > green[0] + 40 and green[1] > green[2] + 40
    assert all(0 <= channel <= 255 for channel in red + blue + green)


def test_dominant_color_ignores_transparent_pixels():
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    fallback = (9, 9, 9)
    assert dominant_color(img, fallback) == fallback

    # Half transparent green, half opaque red -> red wins (green skipped).
    for y in range(16):
        for x in range(8):
            img.setPixelColor(x, y, QColor(30, 200, 40, 0))
        for x in range(8, 16):
            img.setPixelColor(x, y, QColor(220, 30, 30, 255))
    rgb = dominant_color(img, fallback)
    assert rgb[0] > rgb[1] and rgb[0] > rgb[2]


def test_dominant_color_majority_hue_beats_sliver():
    img = QImage(48, 48, QImage.Format.Format_ARGB32)
    img.fill(QColor(30, 60, 220))
    for y in range(48):
        for x in range(3):
            img.setPixelColor(x, y, QColor(220, 30, 30))
    rgb = dominant_color(img)
    assert rgb[2] > rgb[0]


def test_rgb_hex():
    assert rgb_hex((0, 0, 0)) == "#000000"
    assert rgb_hex((255, 128, 1)) == "#ff8001"


class _FakeRecorder:
    def __init__(self, blocks):
        self._blocks = list(blocks)
        self.calls = 0
        self.on_empty = None

    def record(self, numframes: int):
        self.calls += 1
        if self._blocks:
            return self._blocks.pop(0)
        if self.on_empty is not None:
            self.on_empty()
        return np.zeros((numframes, 2), dtype=np.float32)


def _block(amp: float = 0.4, freq: float = 80.0) -> np.ndarray:
    t = np.arange(1024, dtype=np.float32) / 48000.0
    wave = np.stack(
        [amp * np.sin(2 * np.pi * freq * t), amp * np.sin(2 * np.pi * freq * t)], axis=1
    ).astype(np.float32)
    return wave


def test_capture_loop_updates_level_bass_pulse_and_releases_on_silence():
    reactive = AudioReactive()
    silent = np.zeros((1024, 2), dtype=np.float32)
    rec = _FakeRecorder([_block(0.5), _block(0.5)] + [silent] * 16)
    rec.on_empty = reactive._stop_event.set
    reactive._capture_loop(rec, np)
    level, bass, pulse = reactive.snapshot()
    assert 0.0 <= level < 0.2  # release pulled it back toward silence
    assert 0.0 <= bass < 0.2
    assert 0.0 <= pulse <= 1.0
    assert rec.calls >= 18


def test_capture_loop_publishes_strong_level_on_loud_audio():
    reactive = AudioReactive()
    loud = [_block(0.9, 80.0) for _ in range(8)]

    def stop_it():
        raise _Done()

    rec = _FakeRecorder(loud)
    rec.on_empty = stop_it
    with pytest.raises(_Done):
        reactive._capture_loop(rec, np)
    level, bass, _pulse = reactive.snapshot()
    assert level > 0.4
    assert bass > 0.05


class _Done(Exception):
    pass


def test_capture_loop_handles_empty_blocks_and_bad_fft(monkeypatch):
    reactive = AudioReactive()
    empty = np.zeros((0, 2), dtype=np.float32)
    rec = _FakeRecorder([empty, None, _block(0.5)])
    # Break FFT while keeping rfftfreq working for setup.
    rec.on_empty = reactive._stop_event.set
    real_fft = np.fft

    class _BadFFT:
        def __getattr__(self, name):
            return getattr(real_fft, name)

        def rfft(self, *a, **k):
            raise RuntimeError("fft broke")

    monkeypatch.setattr(np, "fft", _BadFFT())
    reactive._capture_loop(rec, np)
    level, bass, _pulse = reactive.snapshot()
    assert level >= 0.0
    assert bass == pytest.approx(level) or bass >= 0.0


def test_snapshot_defaults_and_pulse_decay():
    reactive = AudioReactive()
    assert reactive.available is False
    assert reactive.error == ""
    assert reactive.snapshot() == (0.0, 0.0, 0.0)
    reactive._pulse_at = time.monotonic() - 10.0
    assert reactive.snapshot()[2] == 0.0
    reactive._pulse_at = time.monotonic()
    assert reactive.snapshot()[2] > 0.9


def test_set_error_resets_state():
    reactive = AudioReactive()
    reactive._level = 0.8
    reactive._bass = 0.5
    reactive._available = True
    reactive._set_error("no device")
    assert reactive.available is False
    assert reactive.error == "no device"
    assert reactive._level == 0.0 and reactive._bass == 0.0


def test_stop_sets_event():
    reactive = AudioReactive()
    reactive.stop()
    assert reactive._stop_event.is_set()
