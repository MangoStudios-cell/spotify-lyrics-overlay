from __future__ import annotations

import queue

import numpy as np
import pytest

from call_captions import (
    MODEL_CHOICES,
    SAMPLE_RATE,
    DuplicateFilter,
    Segment,
    VoiceCaptioner,
    VoiceClusterer,
    VoiceSignature,
    _frame_pitch,
    _normalize_words,
    emit,
    list_microphones,
    list_outputs,
    probe_runtime,
    rms_level,
    texts_similar,
    to_mono_16k,
    voice_signature,
)


def _tone(freq: float, seconds: float = 1.2, rate: int = SAMPLE_RATE, amp: float = 0.2):
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_to_mono_16k_passthrough_and_downmix():
    mono = np.arange(10, dtype=np.float32) / 10
    assert np.allclose(to_mono_16k(mono, SAMPLE_RATE), mono)
    stereo = np.stack([mono, mono * 0.5], axis=1)
    assert np.allclose(to_mono_16k(stereo, SAMPLE_RATE), (mono + mono * 0.5) / 2)


def test_to_mono_16k_downsampling_integer_factor():
    data = np.ones(48000 * 2, dtype=np.float32)
    out = to_mono_16k(data, 48000)
    assert len(out) == 32000
    assert out.dtype == np.float32


def test_to_mono_16k_generic_resample_and_empty_input():
    data = np.zeros(44100, dtype=np.float32)
    out = to_mono_16k(data, 44100)
    assert abs(len(out) - 16000) <= 1
    assert len(to_mono_16k(np.zeros(0, dtype=np.float32), 44100)) == 0


def test_rms_level():
    assert rms_level(np.zeros(0, dtype=np.float32)) == 0.0
    block = np.array([0.5, -0.5, 0.5, -0.5], dtype=np.float32)
    assert rms_level(block) == pytest.approx(0.5)
    assert rms_level(np.zeros(100, dtype=np.float32)) == 0.0


def test_frame_pitch_estimates_tone():
    frame = _tone(150.0, seconds=0.04)
    f0 = _frame_pitch(frame)
    assert 135.0 <= f0 <= 165.0
    assert _frame_pitch(np.zeros(640, dtype=np.float32)) == 0.0


def test_voice_signature_detects_pitch_and_rejects_short_or_silent():
    low = voice_signature(_tone(120.0, 1.2))
    high = voice_signature(_tone(260.0, 1.2))
    assert low is not None and high is not None
    assert low.f0 < high.f0
    assert low.distance(high) > 0.5
    assert low.distance(low) == pytest.approx(0.0)
    assert voice_signature(_tone(120.0, 0.1)) is None
    assert voice_signature(np.zeros(SAMPLE_RATE * 2, dtype=np.float32)) is None


def test_voice_clusterer_stable_ids_and_max_slots():
    clusterer = VoiceClusterer(max_voices=2, threshold=0.36)
    a = VoiceSignature(120.0, 1000.0, 0.1)
    b = VoiceSignature(240.0, 2200.0, 0.1)
    a2 = VoiceSignature(122.0, 1010.0, 0.1)
    assert clusterer.assign(None) == ("voice-0", False)
    assert clusterer.assign(a) == ("voice-1", True)
    assert clusterer.assign(b) == ("voice-2", True)
    assert clusterer.assign(a2) == ("voice-1", False)
    # All slots full: closest slot rather than a new voice.
    assert clusterer.assign(VoiceSignature(121.0, 990.0, 0.1)) == ("voice-1", False)
    assert clusterer.assign(VoiceSignature(500.0, 3000.0, 0.1))[0] in ("voice-1", "voice-2")


def test_texts_similar_and_normalize():
    assert _normalize_words("Hello, WORLD! it's me?") == ["hello", "world", "it's", "me"]
    assert texts_similar("Hello world", "hello, world!") == 1.0
    assert texts_similar("Hello world", "Hello word") > 0.78
    assert texts_similar("Hello world", "Completely different") < 0.4
    assert texts_similar("", "anything") == 0.0


def test_duplicate_filter_drops_cross_stream_echo_but_keeps_same_stream_repeats():
    df = DuplicateFilter(window_seconds=4.5, threshold=0.78)
    assert df.accept("you", "hello everyone how are you", 100.0) is True
    # Same words arriving from the other stream within the window: echo.
    assert df.accept("others", "Hello everyone, how are you?", 101.0) is False
    # Same stream may legitimately repeat.
    assert df.accept("you", "hello everyone how are you", 102.0) is True
    assert df.accept("others", "a completely different sentence", 103.0) is True
    # Window expiry lets the phrase through again.
    assert df.accept("others", "hello everyone how are you", 200.0) is True
    assert df.accept("you", "", 200.0) is False


def test_looks_like_junk():
    junk_check = VoiceCaptioner._looks_like_junk
    for junk in ("Thank you.", "  ... ", "you", "music", "mm", "Oh", ""):
        assert junk_check(junk) is True, junk
    for good in ("Hello everyone", "Thank you for joining the call", "this is a real sentence"):
        assert junk_check(good) is False, good


def test_model_choices_and_emit_helpers():
    assert dict(MODEL_CHOICES)["tiny.en"].startswith("Tiny")
    q: queue.Queue = queue.Queue()
    emit(q, kind="caption", text="hi")
    event = q.get_nowait()
    assert event["kind"] == "caption" and event["text"] == "hi"
    assert isinstance(event["ts"], float)


def test_probe_runtime_and_device_lists_are_graceful():
    ok, message = probe_runtime()
    assert isinstance(ok, bool) and isinstance(message, str)
    assert isinstance(list_microphones(), list)
    assert isinstance(list_outputs(), list)


class _Piece:
    def __init__(self, text, no_speech_prob=0.05, avg_logprob=-0.2):
        self.text = text
        self.no_speech_prob = no_speech_prob
        self.avg_logprob = avg_logprob


class _FakeModel:
    def __init__(self, pieces):
        self._pieces = pieces

    def transcribe(self, samples, **kwargs):
        return list(self._pieces), object()


def _drain(q: queue.Queue) -> list[dict]:
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


def _captioner(pieces) -> VoiceCaptioner:
    cap = VoiceCaptioner("tiny.en", "")
    cap._model = _FakeModel(pieces)
    return cap


def test_handle_segment_emits_caption_with_transcript():
    cap = _captioner([_Piece("Hello friends")])
    audio = _tone(140.0, 1.0)
    cap._handle_segment(Segment(id=1, stream="others", samples=audio, signature=voice_signature(audio)))
    events = _drain(cap.events)
    assert [e["kind"] for e in events] == ["caption"]
    assert events[0]["text"] == "Hello friends"
    assert events[0]["stream"] == "others"
    assert events[0]["speaker"] == "voice-1"


def test_handle_segment_marks_mic_stream_as_you():
    cap = _captioner([_Piece("my own words")])
    cap._handle_segment(Segment(id=1, stream="you", samples=_tone(200.0, 1.0)))
    events = _drain(cap.events)
    assert len(events) == 1
    assert events[0]["kind"] == "caption"
    assert events[0]["stream"] == "you"
    assert events[0]["speaker"] == "you"
    assert events[0]["text"] == "my own words"


def test_handle_segment_uses_discord_hint_name():
    cap = _captioner([_Piece("named speaker")])
    cap._handle_segment(Segment(id=5, stream="others", samples=_tone(150.0, 1.0), hint="Alice"))
    events = _drain(cap.events)
    assert events[0]["speaker"] == "Alice"
    assert events[0]["text"] == "named speaker"


def test_handle_segment_partial_emits_partial_event():
    cap = _captioner([_Piece("building up the sentence")])
    cap._handle_segment(Segment(id=9, stream="others", samples=_tone(150.0, 1.0), partial=True))
    events = _drain(cap.events)
    assert events[0]["kind"] == "partial"
    assert events[0]["speaker"] == ""
    assert events[0]["text"] == "building up the sentence"
    assert events[0]["id"] == 9


def test_handle_segment_partial_from_mic_marks_you():
    cap = _captioner([_Piece("preview from mic")])
    cap._handle_segment(Segment(id=10, stream="you", samples=_tone(150.0, 1.0), partial=True))
    assert _drain(cap.events)[0]["speaker"] == "you"


@pytest.mark.parametrize(
    "pieces",
    [
        [],
        [_Piece("")],
        [_Piece("maybe noise", no_speech_prob=0.9)],
        [_Piece("garbled", avg_logprob=-2.0)],
        [_Piece("Thank you.")],
    ],
)
def test_handle_segment_drops_empty_low_confidence_and_junk(pieces):
    cap = _captioner(pieces)
    cap._handle_segment(Segment(id=1, stream="others", samples=_tone(150.0, 1.0)))
    assert _drain(cap.events) == []


def test_handle_segment_without_model_or_on_model_error_is_silent():
    cap = VoiceCaptioner("tiny.en", "")
    cap._handle_segment(Segment(id=1, stream="others", samples=_tone(150.0, 1.0)))
    assert _drain(cap.events) == []

    class Boom:
        def transcribe(self, *a, **k):
            raise RuntimeError("decode failed")

    cap._model = Boom()
    cap._handle_segment(Segment(id=2, stream="others", samples=_tone(150.0, 1.0)))
    assert _drain(cap.events) == []


def test_handle_segment_dedupes_mic_echo_of_loopback_words():
    cap = _captioner([_Piece("this is a duplicated sentence")])
    audio = _tone(180.0, 1.0)
    cap._handle_segment(Segment(id=1, stream="others", samples=audio, signature=voice_signature(audio)))
    cap._handle_segment(Segment(id=2, stream="you", samples=audio))
    events = _drain(cap.events)
    assert [e["stream"] for e in events] == ["others"]


def test_captioner_invalid_model_falls_back_to_tiny():
    assert VoiceCaptioner("gigantic", "").model_name == "tiny.en"
    assert VoiceCaptioner("base.en", "").model_name == "base.en"


def test_captioner_stop_before_start_is_safe():
    cap = VoiceCaptioner("tiny.en", "")
    cap.stop()
    assert cap._stop_event.is_set()


def test_capture_stream_trims_trailing_silence_and_emits_segment():
    class _FakeRecorder:
        def __init__(self, cap, blocks):
            self.cap = cap
            self.blocks = list(blocks)
            self.index = 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def record(self, numframes):
            if self.index >= len(self.blocks):
                self.cap._stop_event.set()
                return np.zeros((numframes, 2), dtype=np.float32)
            block = self.blocks[self.index]
            self.index += 1
            return block

    def _block(amp: float):
        mono = _tone(200.0, seconds=0.1, rate=48000, amp=amp)
        return np.stack([mono, mono], axis=1).astype(np.float32)

    # 3 quiet pre-roll blocks, 4 loud speech blocks and 5 quiet blocks: the
    # first four quiet blocks end the phrase and trim 2 excess silent blocks.
    blocks = [_block(0.0)] * 3 + [_block(0.2)] * 4 + [_block(0.0)] * 5
    cap = VoiceCaptioner("tiny.en", "")
    cap._open_device = lambda stream: (_FakeRecorder(cap, blocks), 2)
    cap._capture_stream("others")
    assert _drain(cap.events) == []
    segment = cap._segments.get_nowait()
    assert segment.stream == "others" and segment.partial is False
    # 2 quiet pre-roll blocks + 4 loud speech + 2 kept quiet tail = 8 blocks.
    assert len(segment.samples) == 8 * 1600
    assert segment.energy > 0.01
    assert cap._segments.empty()
