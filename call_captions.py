"""Live call captions ("Discord presence") — hear the call, caption who spoke.

Two audio streams are captured locally while this mode is on:

  * "others" - WASAPI loopback of the default speakers/headphones: whatever
    Discord / the call app is playing (your friends). Works even when your
    headphones are broken, because Windows still renders the call to the
    output device and loopback records that render stream.
  * "you"    - your microphone, shown as "You".

Speech is transcribed with faster-whisper (tiny.en by default, downloaded on
first use into %LOCALAPPDATA%\\SpotifyLyricsOverlay\\models) and captions are
pushed to a queue for the overlay + Call captions window. Nothing is uploaded:
audio stays in memory, only the speech model is downloaded once.

Speaker names:
  * When Discord exposes the active speaker through Windows UI Automation
    (e.g. "Alice is speaking"), that real name is used.
  * Otherwise each friend's voice is clustered by pitch/brightness and gets a
    stable label (Friend 1, Friend 2, ...) you can rename in the Call captions
    window. Labels are remembered in settings.
  * Your microphone stream is always "You".
"""

from __future__ import annotations

import difflib
import math
import queue
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from settings import MODELS_DIR

SAMPLE_RATE = 16000
CAPTURE_RATE = 48000
BLOCK_SECONDS = 0.1
BLOCK_FRAMES = int(CAPTURE_RATE * BLOCK_SECONDS)  # 4800 @ 48 kHz
BLOCK_SAMPLES = int(round(SAMPLE_RATE * BLOCK_SECONDS))  # 1600 @ 16 kHz
SILENCE_BLOCKS_TO_END = 4  # 0.4 s of quiet closes a phrase
MIN_SPEECH_BLOCKS = 3  # 0.3 s of speech to bother transcribing
MAX_SEGMENT_SECONDS = 8.0
PARTIAL_EVERY_BLOCKS = 11  # ~1.1 s: live preview while still talking
PRE_ROLL_BLOCKS = 3

MODEL_CHOICES = (
    ("tiny.en", "Tiny English (fast, ~75 MB)"),
    ("base.en", "Base English (better, ~145 MB)"),
    ("small.en", "Small English (best, ~480 MB)"),
)

# Common Whisper hallucinations on music/silence; dropped when confidence is low.
_JUNK = {
    "thank you", "thanks", "thanks for watching", "thank you for watching",
    "you", "bye", "bye bye", "please subscribe", "subscribe", "music",
    "applause", "laughter", "silence", "", ".", "...", "so", "hmm", "mm",
    "oh", "uh", "um",
}


def emit(queue_obj: queue.Queue, **event) -> None:
    event.setdefault("ts", time.monotonic())
    queue_obj.put(event)


def probe_runtime() -> tuple[bool, str]:
    """Check that optional caption dependencies are installed."""
    try:
        import faster_whisper  # noqa: F401
    except Exception as exc:  # pragma: no cover - depends on install
        return False, f"Speech model package missing (pip install faster-whisper): {exc}"
    try:
        import soundcard  # noqa: F401
    except Exception as exc:  # pragma: no cover - depends on install
        return False, f"Audio capture package missing (pip install soundcard): {exc}"
    return True, ""


def list_microphones() -> list[str]:
    try:
        import soundcard as sc

        return [str(mic.name) for mic in sc.all_microphones(include_loopback=False)]
    except Exception:
        return []


def list_outputs() -> list[str]:
    try:
        import soundcard as sc

        return [str(spk.name) for spk in sc.all_speakers()]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Audio helpers


def to_mono_16k(samples, samplerate: int) -> np.ndarray:
    """Convert a captured block to mono float32 at 16 kHz."""
    data = np.asarray(samples, dtype=np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    if data.size == 0:
        return np.zeros(0, dtype=np.float32)
    if samplerate == SAMPLE_RATE:
        return np.ascontiguousarray(data, dtype=np.float32)
    if samplerate % SAMPLE_RATE == 0:
        factor = samplerate // SAMPLE_RATE
        usable = (len(data) // factor) * factor
        if usable <= 0:
            return np.zeros(0, dtype=np.float32)
        return np.ascontiguousarray(data[:usable].reshape(-1, factor).mean(axis=1), dtype=np.float32)
    # Generic linear resample
    count = max(1, int(round(len(data) * SAMPLE_RATE / float(samplerate))))
    x_old = np.linspace(0.0, 1.0, num=len(data), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=count, endpoint=False)
    return np.interp(x_new, x_old, data).astype(np.float32)


def rms_level(block: np.ndarray) -> float:
    if block.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(block, dtype=np.float64))))


# ---------------------------------------------------------------------------
# Speaker features + clustering


def _frame_pitch(frame: np.ndarray, rate: int = SAMPLE_RATE) -> float:
    """Autocorrelation pitch estimate for one 40 ms frame (0 when unvoiced)."""
    frame = frame - float(frame.mean())
    energy = float(np.dot(frame, frame))
    if energy < 1e-6:
        return 0.0
    corr = np.correlate(frame, frame, mode="full")[len(frame) - 1:]
    min_lag = int(rate / 380.0)
    max_lag = min(len(corr) - 1, int(rate / 70.0))
    if max_lag <= min_lag:
        return 0.0
    window = corr[min_lag:max_lag]
    peak_index = int(np.argmax(window))
    peak = float(window[peak_index])
    if peak < 0.32 * float(corr[0]):
        return 0.0
    return rate / float(min_lag + peak_index)


@dataclass
class VoiceSignature:
    f0: float
    centroid: float
    energy: float

    def distance(self, other: "VoiceSignature") -> float:
        # Log-pitch distance is the main cue (male/female/child); centroid
        # (brightness) breaks ties between similar-pitched voices.
        p = abs(math.log2(max(40.0, self.f0) / max(40.0, other.f0)))
        c = abs(math.log2(max(120.0, self.centroid) / max(120.0, other.centroid))) * 0.6
        return p + c


def voice_signature(samples: np.ndarray, rate: int = SAMPLE_RATE) -> VoiceSignature | None:
    """Estimate a compact voice fingerprint from a 16 kHz mono utterance."""
    if samples is None or len(samples) < rate // 2:
        return None
    data = np.asarray(samples, dtype=np.float32)
    frame_len = int(rate * 0.04)  # 640 samples
    hop = frame_len // 2
    pitches: list[float] = []
    for start in range(0, len(data) - frame_len, hop):
        frame = data[start:start + frame_len]
        if rms_level(frame) < 0.004:
            continue
        f0 = _frame_pitch(frame, rate)
        if 65.0 <= f0 <= 380.0:
            pitches.append(f0)
    # Spectral centroid over the louder frames
    centroid_frame = int(rate * 0.05)
    centroids: list[float] = []
    freqs = np.fft.rfftfreq(centroid_frame, 1.0 / rate)
    for start in range(0, len(data) - centroid_frame, centroid_frame):
        frame = data[start:start + centroid_frame]
        if rms_level(frame) < 0.004:
            continue
        spectrum = np.abs(np.fft.rfft(frame * np.hanning(centroid_frame)))
        total = float(spectrum.sum())
        if total <= 1e-6:
            continue
        body = (freqs >= 80.0) & (freqs <= 4000.0)
        if not np.any(body):
            continue
        centroids.append(float((freqs[body] * spectrum[body]).sum() / (spectrum[body].sum() + 1e-6)))
    if not pitches and not centroids:
        return None
    if pitches:
        f0 = float(np.median(pitches))
    else:
        # Fall back to a centroid-derived guess
        f0 = 140.0 if (centroids and np.median(centroids) < 1400.0) else 215.0
    centroid = float(np.median(centroids)) if centroids else 1200.0
    return VoiceSignature(f0=f0, centroid=centroid, energy=rms_level(data))


class VoiceClusterer:
    """Online clustering of friend voices -> stable 'voice-N' speaker ids."""

    def __init__(self, max_voices: int = 6, threshold: float = 0.36) -> None:
        self._max = max_voices
        self._threshold = threshold
        self._centroids: list[list[VoiceSignature]] = []

    def assign(self, signature: VoiceSignature | None) -> tuple[str, bool]:
        """Return (speaker_key, is_new_voice)."""
        if signature is None:
            return "voice-0", False
        best_index = -1
        best_distance = 1e9
        for index, members in enumerate(self._centroids):
            mean_f0 = float(np.median([m.f0 for m in members]))
            mean_c = float(np.median([m.centroid for m in members]))
            dist = signature.distance(VoiceSignature(mean_f0, mean_c, 0.0))
            if dist < best_distance:
                best_distance = dist
                best_index = index
        if best_index >= 0 and best_distance <= self._threshold:
            members = self._centroids[best_index]
            members.append(signature)
            if len(members) > 8:
                members.pop(0)
            return f"voice-{best_index + 1}", False
        if len(self._centroids) < self._max:
            self._centroids.append([signature])
            return f"voice-{len(self._centroids)}", True
        # All slots full: attach to the closest existing voice.
        if best_index >= 0:
            self._centroids[best_index].append(signature)
            return f"voice-{best_index + 1}", False
        return "voice-0", False


# ---------------------------------------------------------------------------
# Duplicate filter (loopback echo of your own mic / speaker bleed)


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def texts_similar(a: str, b: str) -> float:
    aw, bw = _normalize_words(a), _normalize_words(b)
    if not aw or not bw:
        return 0.0
    if " ".join(aw) == " ".join(bw):
        return 1.0
    return difflib.SequenceMatcher(None, " ".join(aw), " ".join(bw)).ratio()


class DuplicateFilter:
    """Drops near-identical captions arriving twice (speakers + mic bleed)."""

    def __init__(self, window_seconds: float = 4.5, threshold: float = 0.78) -> None:
        self._window = window_seconds
        self._threshold = threshold
        self._recent: deque[tuple[float, str, str]] = deque()

    def accept(self, stream: str, text: str, now: float) -> bool:
        while self._recent and now - self._recent[0][0] > self._window:
            self._recent.popleft()
        normalized = " ".join(_normalize_words(text))
        if not normalized:
            return False
        for _ts, other_stream, other_text in self._recent:
            if other_stream == stream:
                continue
            if texts_similar(normalized, other_text) >= self._threshold:
                # Same words heard on both streams: treat as one caption
                # (the first one already went through).
                return False
        self._recent.append((now, stream, normalized))
        return True


# ---------------------------------------------------------------------------
# Best-effort real Discord names via Windows UI Automation


class DiscordSpeakerWatcher(threading.Thread):
    """Polls Discord's accessibility tree for an active speaker name.

    Discord builds vary; when nothing is found this simply returns "". The
    watcher never interacts with Discord — it only reads control names.
    """

    def __init__(self, interval: float = 0.8) -> None:
        super().__init__(name="slo-call-watcher", daemon=True)
        self._interval = interval
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._current = ""
        self._available = False

    def stop(self) -> None:
        self._stop_event.set()

    def current(self) -> str:
        with self._lock:
            return self._current

    @property
    def available(self) -> bool:
        with self._lock:
            return self._available

    def run(self) -> None:
        try:
            import uiautomation as auto  # type: ignore
        except Exception:
            return
        with self._lock:
            self._available = True
        while not self._stop_event.is_set():
            name = self._scan(auto)
            with self._lock:
                self._current = name
            self._stop_event.wait(self._interval)

    @staticmethod
    def _speaker_from_label(label: str) -> str:
        text = " ".join((label or "").split())
        if not text:
            return ""
        low = text.lower()
        patterns = (
            r"^(.+?)\s+is\s+(?:speaking|talking)$",
            r"^(.+?)\s*[-–—:,]\s*(?:speaking|talking)$",
            r"^(?:speaking|talking|voice\s+activity)\s*[:,-]\s*(.+)$",
            r"^(.+?)\s+(?:speaking|talking)$",
        )
        for pattern in patterns:
            match = re.match(pattern, text, re.IGNORECASE)
            if match:
                candidate = match.group(1).strip(" ,-–—:[]()")
                if candidate and candidate.lower() not in (
                    "speaking", "talking", "voice", "active speaker", "speaking indicator"
                ):
                    return candidate[:40]
        return ""

    def _scan(self, auto) -> str:
        try:
            root = auto.GetRootControl()
            for window in root.GetChildren():
                try:
                    name = (window.Name or "").strip()
                    cls = (window.ClassName or "").lower()
                except Exception:
                    continue
                blob = f"{name} {cls}".lower()
                if "discord" not in blob:
                    continue
                queue_ = deque([window])
                visited = 0
                while queue_ and visited < 450 and not self._stop_event.is_set():
                    control = queue_.popleft()
                    visited += 1
                    try:
                        cname = control.Name or ""
                        help_text = getattr(control, "HelpText", "") or ""
                    except Exception:
                        continue
                    for label in (cname, help_text):
                        candidate = self._speaker_from_label(label)
                        if candidate:
                            return candidate
                    try:
                        children = control.GetChildren()
                    except Exception:
                        continue
                    if children:
                        queue_.extend(children[:30])
        except Exception:
            return ""
        return ""


# ---------------------------------------------------------------------------
# Segment package


@dataclass
class Segment:
    id: int
    stream: str  # "you" | "others"
    samples: np.ndarray
    partial: bool = False
    hint: str = ""
    signature: VoiceSignature | None = None
    energy: float = 0.0
    t0: float = 0.0


# ---------------------------------------------------------------------------
# Main captioner


class VoiceCaptioner(threading.Thread):
    """Captures call audio + mic, transcribes it and emits caption events."""

    def __init__(self, model_name: str = "tiny.en", mic_name: str = "") -> None:
        super().__init__(name="slo-call-captions", daemon=True)
        self.model_name = model_name if model_name in dict(MODEL_CHOICES) else "tiny.en"
        self.mic_name = mic_name or ""
        self.events: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._segments: queue.Queue = queue.Queue()
        self._segment_id = 0
        self._id_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._watcher: DiscordSpeakerWatcher | None = None
        self._model = None
        self._clusterer = VoiceClusterer()
        self._dedupe = DuplicateFilter()
        self._capture_errors: list[str] = []
        self._error_lock = threading.Lock()

    # -- control -----------------------------------------------------------

    def stop(self) -> None:
        self._stop_event.set()
        if self._watcher is not None:
            self._watcher.stop()

    def _next_id(self) -> int:
        with self._id_lock:
            self._segment_id += 1
            return self._segment_id

    def _record_capture_error(self, message: str) -> None:
        with self._error_lock:
            if message in self._capture_errors:
                return
            self._capture_errors.append(message)
        emit(self.events, kind="error", message=message)

    # -- lifecycle ---------------------------------------------------------

    def run(self) -> None:
        ok, message = probe_runtime()
        if not ok:
            emit(self.events, kind="error", message=message)
            return
        emit(self.events, kind="status", message="loading speech model\u2026")
        self._watcher = DiscordSpeakerWatcher()
        self._watcher.start()
        transcriber = threading.Thread(
            target=self._transcribe_loop, name="slo-call-transcriber", daemon=True
        )
        transcriber.start()
        self._threads.append(transcriber)
        for stream in ("others", "you"):
            worker = threading.Thread(
                target=self._capture_stream,
                args=(stream,),
                name=f"slo-call-capture-{stream}",
                daemon=True,
            )
            worker.start()
            self._threads.append(worker)
        emit(self.events, kind="listening")
        while not self._stop_event.is_set():
            self._stop_event.wait(0.2)
        for worker in self._threads:
            worker.join(timeout=1.5)

    # -- capture -----------------------------------------------------------

    def _open_device(self, stream: str):
        import soundcard as sc  # type: ignore

        if stream == "others":
            speaker = sc.default_speaker()
            if speaker is None:
                raise RuntimeError("no speakers/headphones output device found")
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            if mic is None:
                raise RuntimeError("no loopback device found for the default speakers")
            return mic.recorder(samplerate=CAPTURE_RATE, channels=2, blocksize=BLOCK_FRAMES), 2
        # Microphone
        if self.mic_name:
            mic = sc.get_microphone(id=self.mic_name)
            if mic is None:
                mic = sc.get_microphone(id=self.mic_name, include_loopback=False)
        else:
            mic = sc.default_microphone()
        if mic is None:
            raise RuntimeError("no microphone found (captions will still show other people)")
        return mic.recorder(samplerate=CAPTURE_RATE, channels=1, blocksize=BLOCK_FRAMES), 1

    def _capture_stream(self, stream: str) -> None:
        try:
            recorder, _channels = self._open_device(stream)
        except Exception as exc:  # noqa: BLE001
            self._record_capture_error(f"{stream}: {exc}")
            return
        noise_floor = 0.0025
        active = False
        pre_roll: deque[np.ndarray] = deque(maxlen=PRE_ROLL_BLOCKS)
        buffer: list[np.ndarray] = []
        speech_blocks = 0
        silence_run = 0
        last_partial_len = 0
        segment_start = 0.0
        try:
            with recorder:
                while not self._stop_event.is_set():
                    try:
                        data = recorder.record(numframes=BLOCK_FRAMES)
                    except Exception as exc:  # noqa: BLE001
                        self._record_capture_error(f"{stream}: recording stopped ({exc})")
                        return
                    if data is None or len(data) == 0:
                        continue
                    mono = to_mono_16k(data, CAPTURE_RATE)
                    level = rms_level(mono)
                    threshold = max(0.0075, noise_floor * 3.0)
                    if not active:
                        # Track the quiet floor while nobody is talking.
                        if level < threshold:
                            noise_floor = noise_floor * 0.96 + level * 0.04
                        pre_roll.append(mono)
                        if level >= threshold:
                            active = True
                            buffer = list(pre_roll)
                            pre_roll.clear()
                            speech_blocks = 1 if level >= threshold else 0
                            silence_run = 0
                            last_partial_len = 0
                            segment_start = time.monotonic()
                        continue
                    buffer.append(mono)
                    if level >= threshold * 0.62:
                        speech_blocks += 1
                        silence_run = 0
                    else:
                        silence_run += 1
                    total_blocks = len(buffer)
                    speech_seconds = total_blocks * BLOCK_SECONDS
                    # Live partial while a long phrase is still being spoken.
                    if (
                        silence_run == 0
                        and total_blocks >= PARTIAL_EVERY_BLOCKS
                        and total_blocks - last_partial_len >= 6
                        and speech_blocks >= MIN_SPEECH_BLOCKS
                    ):
                        last_partial_len = total_blocks
                        partial_samples = np.concatenate(buffer).astype(np.float32)
                        self._segments.put(
                            Segment(
                                id=self._next_id(),
                                stream=stream,
                                samples=partial_samples,
                                partial=True,
                                t0=segment_start,
                            )
                        )
                    if silence_run >= SILENCE_BLOCKS_TO_END or speech_seconds >= MAX_SEGMENT_SECONDS:
                        quiet_end = silence_run >= SILENCE_BLOCKS_TO_END
                        if speech_blocks >= MIN_SPEECH_BLOCKS:
                            samples = np.concatenate(buffer).astype(np.float32)
                            if quiet_end and len(buffer) > silence_run:
                                # Trim excessive trailing silence but keep a
                                # little padding so word endings stay intact.
                                keep_from_end = 2
                                if silence_run > keep_from_end:
                                    samples = samples[: len(samples) - (silence_run - keep_from_end) * BLOCK_SAMPLES]
                            hint = self._watcher.current() if self._watcher is not None else ""
                            sig = voice_signature(samples) if stream == "others" else None
                            self._segments.put(
                                Segment(
                                    id=self._next_id(),
                                    stream=stream,
                                    samples=samples,
                                    partial=False,
                                    hint=hint,
                                    signature=sig,
                                    energy=rms_level(samples),
                                    t0=segment_start,
                                )
                            )
                        active = False
                        buffer = []
                        speech_blocks = 0
                        silence_run = 0
                        last_partial_len = 0
                        pre_roll.clear()
        except Exception as exc:  # noqa: BLE001
            self._record_capture_error(f"{stream}: {exc}")

    # -- transcription -----------------------------------------------------

    def _load_model(self) -> bool:
        if self._model is not None:
            return True
        try:
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            from faster_whisper import WhisperModel  # type: ignore

            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type="int8",
                download_root=str(MODELS_DIR),
            )
            emit(self.events, kind="status", message="listening\u2026")
            return True
        except Exception as exc:  # noqa: BLE001
            emit(
                self.events,
                kind="error",
                message=f"Could not load speech model '{self.model_name}': {exc}",
            )
            return False

    def _transcribe_loop(self) -> None:
        if not self._load_model():
            # Without a model the capture threads would only burn CPU.
            self._stop_event.set()
            return
        while not self._stop_event.is_set():
            try:
                segment: Segment = self._segments.get(timeout=0.2)
            except queue.Empty:
                continue
            if self._stop_event.is_set():
                return
            self._handle_segment(segment)

    @staticmethod
    def _looks_like_junk(text: str) -> bool:
        cleaned = re.sub(r"[^a-z0-9' ]+", "", (text or "").lower()).strip()
        if cleaned in _JUNK:
            return True
        # A lone repeated word ("you you", "Thank you.") carries no content.
        words = cleaned.split()
        if not words or (len(words) == 1 and len(words[0]) <= 3 and words[0] in _JUNK):
            return True
        return False

    def _handle_segment(self, segment: Segment) -> None:
        model = self._model
        if model is None:
            return
        try:
            segments, _info = model.transcribe(
                segment.samples,
                language="en",
                beam_size=1,
                best_of=1,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=False,
                without_timestamps=True,
            )
            pieces: list[str] = []
            no_speech: list[float] = []
            logprobs: list[float] = []
            for piece in segments:
                text = (piece.text or "").strip()
                if text:
                    pieces.append(text)
                no_speech.append(float(getattr(piece, "no_speech_prob", 0.0) or 0.0))
                logprobs.append(float(getattr(piece, "avg_logprob", 0.0) or 0.0))
        except Exception:  # noqa: BLE001 - skip a bad segment, keep listening
            return
        text = " ".join(" ".join(pieces).split()).strip()
        if not text:
            return
        avg_no_speech = sum(no_speech) / len(no_speech) if no_speech else 0.0
        avg_logprob = sum(logprobs) / len(logprobs) if logprobs else 0.0
        if avg_no_speech > 0.72 or avg_logprob < -1.25:
            return
        if self._looks_like_junk(text):
            return
        if segment.partial:
            emit(
                self.events,
                kind="partial",
                id=segment.id,
                stream=segment.stream,
                speaker="you" if segment.stream == "you" else "",
                text=text,
            )
            return
        # Resolve a speaker for the final caption.
        if segment.stream == "you":
            speaker = "you"
        elif segment.hint:
            speaker = segment.hint
            if segment.signature is not None:
                self._clusterer.assign(segment.signature)  # keep clusters warm
        elif segment.signature is not None:
            speaker, _is_new = self._clusterer.assign(segment.signature)
        else:
            speaker = "voice-0"
        now = time.monotonic()
        if not self._dedupe.accept(segment.stream, text, now):
            return
        emit(
            self.events,
            kind="caption",
            id=segment.id,
            stream=segment.stream,
            speaker=speaker,
            text=text,
        )
