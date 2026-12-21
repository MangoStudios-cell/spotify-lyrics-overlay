"""Built-in, ad-free music search + player.

Sources (all free, no account, no API keys, no ads):
  * Audius  - full-length tracks uploaded by independent artists (primary)
  * Deezer  - official 30-second previews
  * Apple iTunes Search - 30-second previews
  * Local files - anything in your Music folder (or a folder you choose)

``search_online`` queries the three web sources concurrently and interleaves
the results; ``scan_local_library`` reads tags (via optional mutagen) from
audio files. ``MusicPlayer`` wraps QMediaPlayer and exposes the same
Playback shape as the Windows SMTC listener, so the overlay's lyrics, karaoke
and translations work for built-in playback without any extra wiring.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

import requests

from settings import ARTWORK_DIR, LOCAL_LYRICS_DIR
from spotify import Playback
from version import USER_AGENT

ITUNES_API = "https://itunes.apple.com/search"
DEEZER_API = "https://api.deezer.com/search"
AUDIUS_API = "https://api.audius.co/v1"
AUDIUS_APP = "SpotifyLyricsOverlay"
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".oga", ".opus", ".wma"}
SOURCES = {
    "audius": "Full tracks (Audius)",
    "deezer": "Deezer previews",
    "itunes": "Apple previews",
    "local": "Local files",
}
SOURCE_LABELS = {
    "audius": "Audius · full",
    "deezer": "Deezer · 30s preview",
    "itunes": "Apple · 30s preview",
    "local": "Local file",
}
PREVIEW_SECONDS = 30.0


def youtube_search_url(title: str, artist: str = "") -> str:
    """Plain YouTube search URL for a song, opened in the user's browser.

    Hands off to the browser only: nothing is downloaded or streamed by the
    overlay, no API key, and the user gets normal YouTube (with its own ads).
    """
    q = " ".join(
        part
        for part in (" ".join((title or "").split()), " ".join((artist or "").split()))
        if part
    )
    return "https://www.youtube.com/results?search_query=" + quote_plus(q)

_HEADERS = {"User-Agent": USER_AGENT}
_ART_MEM: dict[str, bytes] = {}
_ART_LOCK = threading.Lock()


@dataclass(frozen=True)
class TrackResult:
    source: str
    id: str
    title: str
    artist: str
    album: str = ""
    duration: float = 0.0
    stream_url: str = ""
    artwork_url: str = ""
    artwork_file: str = ""
    page_url: str = ""
    is_preview: bool = False
    local_path: str = ""
    lyrics_hint: str = ""  # extra search hint for LRCLIB if the title differs

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"

    @property
    def source_label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source)


# ---------------------------------------------------------------------------
# Cover art fetching (cached in memory + on disk)


def _art_cache_path(url: str) -> Path:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:24]
    return ARTWORK_DIR / f"{digest}.img"


def fetch_artwork_bytes(url: str, timeout: float = 8.0) -> bytes | None:
    """Download cover art bytes with an in-memory cache (blocking)."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    with _ART_LOCK:
        cached = _ART_MEM.get(url)
    if cached is not None:
        return cached
    path = _art_cache_path(url)
    try:
        if path.exists() and path.stat().st_size > 0:
            data = path.read_bytes()
            with _ART_LOCK:
                if len(_ART_MEM) > 256:
                    _ART_MEM.clear()
                _ART_MEM[url] = data
            return data
    except OSError:
        pass
    try:
        response = requests.get(url, headers=_HEADERS, timeout=timeout)
        if not response.ok:
            return None
        data = response.content
        if not data or len(data) > 8 * 1024 * 1024:
            return None
    except requests.RequestException:
        return None
    with _ART_LOCK:
        if len(_ART_MEM) > 256:
            _ART_MEM.clear()
        _ART_MEM[url] = data
    try:
        ARTWORK_DIR.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        pass
    return data


# ---------------------------------------------------------------------------
# Online search


def _get_json(url: str, params: dict, timeout: float) -> dict:
    response = requests.get(url, params=params, headers=_HEADERS, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("unexpected response")
    return data


def _search_audius(query: str, limit: int, timeout: float) -> list[TrackResult]:
    data = _get_json(
        f"{AUDIUS_API}/tracks/search",
        {"query": query, "limit": limit, "app_name": AUDIUS_APP},
        timeout,
    )
    results: list[TrackResult] = []
    for item in data.get("data") or []:
        if not isinstance(item, dict):
            continue
        track_id = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        if not track_id or not title or item.get("is_streamable") is False:
            continue
        user = item.get("user") if isinstance(item.get("user"), dict) else {}
        artist = str(user.get("name") or item.get("artist") or "Unknown artist").strip()
        art = item.get("artwork") if isinstance(item.get("artwork"), dict) else {}
        artwork = str(art.get("480x480") or art.get("1000x1000") or art.get("150x150") or "")
        duration = float(item.get("duration") or 0.0)
        stream = f"{AUDIUS_API}/tracks/{track_id}/stream?app_name={AUDIUS_APP}"
        results.append(
            TrackResult(
                source="audius",
                id=track_id,
                title=title,
                artist=artist,
                album=str(item.get("genre") or ""),
                duration=duration,
                stream_url=stream,
                artwork_url=artwork,
                page_url=f"https://audius.co/track/{track_id}",
                is_preview=False,
            )
        )
        if len(results) >= limit:
            break
    return results


def _search_deezer(query: str, limit: int, timeout: float) -> list[TrackResult]:
    data = _get_json(DEEZER_API, {"q": query, "limit": limit}, timeout)
    results: list[TrackResult] = []
    for item in data.get("data") or []:
        if not isinstance(item, dict):
            continue
        preview = str(item.get("preview") or "")
        title = str(item.get("title") or "").strip()
        if not preview or not title:
            continue
        artist_info = item.get("artist") if isinstance(item.get("artist"), dict) else {}
        album_info = item.get("album") if isinstance(item.get("album"), dict) else {}
        results.append(
            TrackResult(
                source="deezer",
                id=str(item.get("id") or title),
                title=title,
                artist=str(artist_info.get("name") or "Unknown artist"),
                album=str(album_info.get("title") or ""),
                duration=PREVIEW_SECONDS,
                stream_url=preview,
                artwork_url=str(album_info.get("cover_big") or album_info.get("cover_medium") or ""),
                page_url=str(item.get("link") or ""),
                is_preview=True,
            )
        )
        if len(results) >= limit:
            break
    return results


def _search_itunes(query: str, limit: int, timeout: float) -> list[TrackResult]:
    data = _get_json(
        ITUNES_API,
        {"term": query, "media": "music", "entity": "song", "limit": limit},
        timeout,
    )
    results: list[TrackResult] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        preview = str(item.get("previewUrl") or "")
        title = str(item.get("trackName") or "").strip()
        if not preview or not title:
            continue
        artwork = str(item.get("artworkUrl100") or "")
        artwork = re.sub(r"/\d+x\d+bb\.", "/300x300bb.", artwork)
        results.append(
            TrackResult(
                source="itunes",
                id=str(item.get("trackId") or title),
                title=title,
                artist=str(item.get("artistName") or "Unknown artist"),
                album=str(item.get("collectionName") or ""),
                duration=PREVIEW_SECONDS,
                stream_url=preview,
                artwork_url=artwork,
                page_url=str(item.get("trackViewUrl") or ""),
                is_preview=True,
            )
        )
        if len(results) >= limit:
            break
    return results


_SOURCE_FUNCS = {
    "audius": _search_audius,
    "deezer": _search_deezer,
    "itunes": _search_itunes,
}


def search_online(
    query: str,
    limit: int = 8,
    sources: tuple[str, ...] = ("audius", "deezer", "itunes"),
    timeout: float = 9.0,
) -> tuple[list[TrackResult], list[str]]:
    """Search the web sources concurrently; returns (interleaved tracks, errors)."""
    query = " ".join((query or "").split())
    if not query:
        return [], []
    wanted = [source for source in sources if source in _SOURCE_FUNCS]
    if not wanted:
        return [], []
    collected: dict[str, list[TrackResult]] = {}
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=len(wanted), thread_name_prefix="slo-search") as pool:
        futures = {
            pool.submit(_SOURCE_FUNCS[source], query, limit, timeout): source
            for source in wanted
        }
        for future in as_completed(futures):
            source = futures[future]
            try:
                collected[source] = future.result()
            except Exception as exc:  # noqa: BLE001 - one source failing is fine
                collected[source] = []
                detail = str(exc).strip() or exc.__class__.__name__
                errors.append(f"{source}: {detail[:160]}")
    merged: list[TrackResult] = []
    # Round-robin keeps every source visible near the top instead of 8 Audius
    # remixes burying the official previews.
    for rank in range(limit):
        for source in wanted:
            items = collected.get(source) or []
            if rank < len(items):
                merged.append(items[rank])
    return merged, errors


def resolve_stream_url(track: TrackResult, timeout: float = 12.0) -> str:
    """Resolve an Audius /stream redirect to the final direct audio URL."""
    if track.source != "audius" or "/stream" not in track.stream_url:
        return track.stream_url
    try:
        response = requests.get(
            track.stream_url, headers=_HEADERS, timeout=timeout, stream=True, allow_redirects=True
        )
        try:
            if response.status_code < 400 and response.url:
                return response.url
        finally:
            response.close()
    except requests.RequestException:
        pass
    return track.stream_url


# ---------------------------------------------------------------------------
# Local library


def _read_cover_bytes(audio) -> bytes | None:
    """Extract embedded cover art from a mutagen file object."""
    try:
        tags = audio.tags
        if tags is None:
            return None
        # ID3 (MP3/WAV/AIFF): APIC frames
        if hasattr(tags, "getall"):
            frames = tags.getall("APIC")
            if frames:
                return bytes(frames[0].data)
        # MP4/M4A: covr atom
        if "covr" in tags:
            covers = tags["covr"]
            if covers:
                return bytes(covers[0])
        # FLAC / Ogg Vorbis pictures
        pictures = getattr(audio, "pictures", None)
        if pictures:
            return bytes(pictures[0].data)
        if hasattr(tags, "get"):
            pics = tags.get("metadata_block_picture")
            if pics:
                import base64

                from mutagen.flac import Picture

                return bytes(Picture(base64.b64decode(pics[0])).data)
    except Exception:
        return None
    return None


def _local_cover_file(path: Path, audio) -> str:
    data = _read_cover_bytes(audio)
    if not data:
        return ""
    digest = hashlib.sha1(str(path).encode("utf-8", errors="ignore")).hexdigest()[:20]
    target = ARTWORK_DIR / f"local-{digest}.img"
    try:
        if not target.exists() or target.stat().st_size != len(data):
            ARTWORK_DIR.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return str(target)
    except OSError:
        return ""


def _parse_stem(stem: str) -> tuple[str, str]:
    """'Artist - Title' -> (title, artist); otherwise (stem, '')."""
    text = stem.replace("_", " ").strip()
    if " - " in text:
        left, right = text.split(" - ", 1)
        if left.strip() and right.strip():
            # Most files are "Artist - Title"; some are "01 - Title".
            if re.fullmatch(r"\d{1,3}[.)]?", left.strip()):
                return right.strip(), ""
            return right.strip(), left.strip()
    return text, ""


def _scan_local(folder: Path, limit: int) -> list[TrackResult]:
    tracks: list[TrackResult] = []
    try:
        walker = os.walk(folder)
    except OSError:
        return tracks
    for root, dirs, files in walker:
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "node_modules")]
        for name in sorted(files):
            if name.startswith("."):
                continue
            suffix = Path(name).suffix.lower()
            if suffix not in AUDIO_EXTS:
                continue
            path = Path(root) / name
            title, artist = _parse_stem(path.stem)
            album = ""
            duration = 0.0
            cover = ""
            try:
                import mutagen  # type: ignore

                audio = mutagen.File(str(path))
                if audio is not None:
                    info = getattr(audio, "info", None)
                    duration = float(getattr(info, "length", 0.0) or 0.0)
                    easy = mutagen.File(str(path), easy=True)
                    if easy is not None and easy.tags:
                        title = str((easy.tags.get("title") or [title])[0] or title).strip() or title
                        artist = str((easy.tags.get("artist") or [artist])[0] or artist).strip() or artist
                        album = str((easy.tags.get("album") or [""])[0] or "").strip()
                    cover = _local_cover_file(path, audio)
            except Exception:
                pass
            digest = hashlib.sha1(str(path).encode("utf-8", errors="ignore")).hexdigest()[:20]
            tracks.append(
                TrackResult(
                    source="local",
                    id=digest,
                    title=title or path.stem,
                    artist=artist or "Unknown artist",
                    album=album,
                    duration=duration,
                    stream_url=str(path),
                    artwork_file=cover,
                    local_path=str(path),
                    is_preview=False,
                )
            )
            if len(tracks) >= limit:
                return tracks
    return tracks


def default_music_folders(extra: str = "") -> list[Path]:
    folders: list[Path] = []
    if extra:
        folders.append(Path(extra).expanduser())
    music = Path.home() / "Music"
    if music.exists():
        folders.append(music)
    # OneDrive-backed Music folders on Windows
    for base in (os.environ.get("OneDrive") or "", os.environ.get("OneDriveConsumer") or ""):
        if base:
            candidate = Path(base) / "Music"
            if candidate.exists():
                folders.append(candidate)
    unique: list[Path] = []
    seen: set[str] = set()
    for folder in folders:
        key = str(folder).lower()
        if key not in seen and folder.is_dir():
            seen.add(key)
            unique.append(folder)
    return unique


def scan_local_library(folders: list[Path] | str | None = None, limit: int = 1500) -> list[TrackResult]:
    if folders is None:
        paths = default_music_folders()
    elif isinstance(folders, (str, Path)):
        paths = [Path(folders)] if str(folders) else []
    else:
        paths = list(folders)
    results: list[TrackResult] = []
    seen: set[str] = set()
    for folder in paths:
        for track in _scan_local(Path(folder), limit - len(results)):
            key = track.local_path.lower()
            if key not in seen:
                seen.add(key)
                results.append(track)
            if len(results) >= limit:
                return results
    return results


def filter_local_tracks(tracks: list[TrackResult], query: str) -> list[TrackResult]:
    tokens = [token for token in re.split(r"\s+", (query or "").lower().strip()) if token]
    if not tokens:
        return list(tracks)
    matches: list[TrackResult] = []
    for track in tracks:
        haystack = f"{track.title} {track.artist} {track.album} {track.local_path}".lower()
        if all(token in haystack for token in tokens):
            matches.append(track)
    return matches


def local_lyrics_dir_for(path: str) -> Path | None:
    """Folder that may hold a sidecar .lrc next to a local audio file."""
    if not path:
        return None
    return Path(path).parent


# ---------------------------------------------------------------------------
# Player


try:  # PySide6-Addons; kept optional so headless tests can import music.py
    from PySide6.QtCore import QObject, QUrl, Signal
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

    QT_MULTIMEDIA_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only without Addons
    QObject = object  # type: ignore[assignment,misc]
    QUrl = None  # type: ignore[assignment]
    Signal = None  # type: ignore[assignment]
    QAudioOutput = None  # type: ignore[assignment]
    QMediaPlayer = None  # type: ignore[assignment]
    QT_MULTIMEDIA_AVAILABLE = False


if QT_MULTIMEDIA_AVAILABLE:

    class MusicPlayer(QObject):
        """QMediaPlayer wrapper with queue, stream resolution and lyrics state."""

        track_changed = Signal(object)
        state_changed = Signal(str)
        position_changed = Signal()
        queue_changed = Signal()
        error = Signal(str)
        _stream_ready = Signal(object, str, int)

        def __init__(self, parent=None):
            super().__init__(parent)
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._audio.setVolume(0.8)
            self._player.setAudioOutput(self._audio)
            self._player.playbackStateChanged.connect(self._on_playback_state)
            self._player.positionChanged.connect(self._on_position)
            self._player.durationChanged.connect(self._on_duration)
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.errorOccurred.connect(self._on_error)
            self._stream_ready.connect(self._on_stream_ready)
            self._track: TrackResult | None = None
            self._queue: list[TrackResult] = []
            self._index = -1
            self._state = "stopped"
            self._pos_ms = 0
            self._pos_at = time.monotonic()
            self._duration = 0.0
            self._token = 0
            self._pending_source = False

        # -- state --------------------------------------------------------
        @property
        def current(self) -> TrackResult | None:
            return self._track

        @property
        def state(self) -> str:
            return self._state

        @property
        def queue(self) -> list[TrackResult]:
            return list(self._queue)

        @property
        def queue_index(self) -> int:
            return self._index

        def has_track(self) -> bool:
            return self._track is not None

        def is_playing(self) -> bool:
            return self._state in ("playing", "loading", "buffering")

        def is_active(self) -> bool:
            return self._track is not None and self._state in (
                "playing", "paused", "loading", "buffering", "error"
            )

        def _set_state(self, state: str) -> None:
            if state != self._state:
                self._state = state
                self.state_changed.emit(state)

        def _on_playback_state(self, state) -> None:
            if state == QMediaPlayer.PlaybackState.PlayingState:
                self._set_state("playing")
                self._pos_ms = int(self._player.position())
                self._pos_at = time.monotonic()
            elif state == QMediaPlayer.PlaybackState.PausedState:
                self._pos_ms = int(self._player.position())
                self._pos_at = time.monotonic()
                self._set_state("paused")
            elif not self._pending_source:
                self._set_state("stopped")

        def _on_position(self, pos: int) -> None:
            self._pos_ms = int(pos)
            self._pos_at = time.monotonic()
            self.position_changed.emit()

        def _on_duration(self, duration: int) -> None:
            if duration > 0:
                self._duration = duration / 1000.0

        def _on_media_status(self, status) -> None:
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                if self._queue and self._index + 1 < len(self._queue):
                    self.next()
                else:
                    self._pending_source = False
                    self._set_state("stopped")
            elif status == QMediaPlayer.MediaStatus.InvalidMedia:
                self.error.emit("This track could not be played.")
                self._pending_source = False
                self._set_state("error")
            elif status in (
                QMediaPlayer.MediaStatus.LoadingMedia,
                QMediaPlayer.MediaStatus.BufferingMedia,
            ) and self._state in ("loading", "playing"):
                if self._state == "loading":
                    self._set_state("buffering")

        def _on_error(self, _error, error_string: str) -> None:
            self._pending_source = False
            self.error.emit(error_string or "Playback failed.")
            self._set_state("error")

        # -- playback API -------------------------------------------------
        def set_volume(self, value: float) -> None:
            self._audio.setVolume(max(0.0, min(1.0, float(value))))

        def volume(self) -> float:
            return float(self._audio.volume())

        def play_track(
            self,
            track: TrackResult,
            queue: list[TrackResult] | None = None,
            index: int | None = None,
        ) -> None:
            if queue is not None:
                self._queue = list(queue)
                self._index = int(index) if index is not None else self._queue.index(track) if track in self._queue else -1
                self.queue_changed.emit()
            elif track in self._queue:
                self._index = self._queue.index(track)
            else:
                self._queue = [track]
                self._index = 0
                self.queue_changed.emit()
            self._track = track
            self._duration = float(track.duration or 0.0)
            self._pos_ms = 0
            self._pos_at = time.monotonic()
            self._token += 1
            token = self._token
            self._pending_source = True
            self._set_state("loading")
            self.track_changed.emit(track)
            if track.source == "audius" and "/stream" in track.stream_url:
                threading.Thread(
                    target=self._resolve_worker, args=(track, token), name="slo-resolve", daemon=True
                ).start()
            else:
                self._start_url(track, track.stream_url)

        def _resolve_worker(self, track: TrackResult, token: int) -> None:
            url = resolve_stream_url(track)
            self._stream_ready.emit(track, url, token)

        def _on_stream_ready(self, track: TrackResult, url: str, token: int) -> None:
            if token != self._token or self._track is not track:
                return
            self._start_url(track, url)

        def _start_url(self, track: TrackResult, url: str) -> None:
            self._pending_source = True
            if track.local_path or track.source == "local":
                qurl = QUrl.fromLocalFile(track.local_path or url)
            else:
                qurl = QUrl(url)
            self._player.setSource(qurl)
            self._player.play()

        def toggle(self) -> None:
            if self._track is None:
                return
            if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._player.pause()
            elif self._player.playbackState() == QMediaPlayer.PlaybackState.PausedState:
                self._player.play()
            elif self._track is not None:
                self.play_track(self._track)

        def pause(self) -> None:
            self._player.pause()

        def play(self) -> None:
            if self._player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                if self._player.source().isEmpty() and self._track is not None:
                    self.play_track(self._track)
                else:
                    self._player.play()

        def stop(self) -> None:
            self._token += 1
            self._pending_source = False
            self._player.stop()
            self._pos_ms = 0
            self._pos_at = time.monotonic()
            self._set_state("stopped")

        def next(self) -> bool:
            if not self._queue or self._index + 1 >= len(self._queue):
                return False
            target = self._queue[self._index + 1]
            self.play_track(target, queue=self._queue, index=self._index + 1)
            return True

        def previous(self) -> bool:
            if not self._queue or self._index <= 0:
                return False
            if self.position() > 3.0 and self._track is not None:
                self.seek(0.0)
                return True
            target = self._queue[self._index - 1]
            self.play_track(target, queue=self._queue, index=self._index - 1)
            return True

        def seek(self, seconds: float) -> None:
            target = max(0.0, float(seconds))
            if self._duration > 0:
                target = min(self._duration, target)
            self._player.setPosition(int(target * 1000))
            self._pos_ms = int(target * 1000)
            self._pos_at = time.monotonic()
            self.position_changed.emit()

        def position(self) -> float:
            if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                pos = self._pos_ms / 1000.0 + (time.monotonic() - self._pos_at)
            else:
                pos = self._pos_ms / 1000.0
            if self._duration > 0:
                pos = min(self._duration, pos)
            return max(0.0, pos)

        def duration(self) -> float:
            if self._duration > 0:
                return self._duration
            if self._track is not None:
                return float(self._track.duration or 0.0)
            return 0.0

        def playback(self) -> Playback | None:
            """Expose the built-in player in the same shape as SMTC playback."""
            track = self._track
            if track is None or self._state == "stopped":
                return None
            now = time.monotonic()
            duration = self.duration()
            position = self.position()
            if duration > 0:
                position = min(position, duration)
            playing = self._state in ("playing", "loading", "buffering")
            key = f"builtin|{track.title.lower()}|{track.artist.lower()}|{int(round(duration))}"
            return Playback(
                title=track.title,
                artist=track.artist,
                album=track.album,
                duration=duration,
                position=position,
                playing=playing,
                rate=1.0,
                sampled_at=now,
                key=key,
                app_id="builtin:SpotifyLyricsOverlay",
                local_path=track.local_path,
                artwork_url=track.artwork_url,
                artwork_file=track.artwork_file,
            )

        def shutdown(self) -> None:
            self._token += 1
            self._pending_source = False
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except Exception:
                pass

else:

    class MusicPlayer:  # type: ignore[no-redef]
        """Fallback stub when PySide6-Addons (QtMultimedia) is unavailable."""

        def __init__(self, parent=None):
            self.current = None
            self.state = "unavailable"
            self.queue: list[TrackResult] = []
            self.queue_index = -1
            self._last_error = "QtMultimedia is not installed (pip install PySide6-Addons)."

        def has_track(self) -> bool:
            return False

        def is_playing(self) -> bool:
            return False

        def is_active(self) -> bool:
            return False

        def play_track(self, *args, **kwargs) -> None:
            pass

        def toggle(self) -> None:
            pass

        def play(self) -> None:
            pass

        def pause(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def next(self) -> bool:
            return False

        def previous(self) -> bool:
            return False

        def seek(self, seconds: float) -> None:
            pass

        def position(self) -> float:
            return 0.0

        def duration(self) -> float:
            return 0.0

        def set_volume(self, value: float) -> None:
            pass

        def volume(self) -> float:
            return 0.0

        def playback(self):
            return None

        def shutdown(self) -> None:
            pass
