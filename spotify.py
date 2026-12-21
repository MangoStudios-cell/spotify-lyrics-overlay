"""Reads the live Spotify playback state through Windows SMTC (no API keys)."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class Playback:
    title: str
    artist: str
    album: str
    duration: float
    position: float
    playing: bool
    rate: float
    sampled_at: float
    key: str
    app_id: str = ""
    # Built-in player only: local audio path (for sidecar .lrc lookup) and
    # cover art URLs/files already known from the search result.
    local_path: str = ""
    artwork_url: str = ""
    artwork_file: str = ""


class SpotifyListener(threading.Thread):
    """Polls the Windows media session in the background.

    ``Playback.position`` is the position at ``Playback.sampled_at``
    (``time.monotonic()``), so the UI can extrapolate smoothly between polls.
    """

    POLL_SECONDS = 0.5

    def __init__(self, any_app: bool = False):
        super().__init__(name="spotify-listener", daemon=True)
        self._any_app = bool(any_app)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest: Playback | None = None
        self._manager = None
        self._manager_retry_at = 0.0
        self._commands: queue.Queue[str] = queue.Queue()

    def latest(self) -> Playback | None:
        with self._lock:
            return self._latest

    def command(self, name: str) -> None:
        """Queue a media command: toggle, play, pause, stop, next, previous."""
        self._commands.put(name)

    def set_any_app(self, value: bool) -> None:
        self._any_app = bool(value)

    def stop(self) -> None:
        self._stop.set()

    def fetch_thumbnail(self, max_bytes: int = 8 * 1024 * 1024) -> bytes | None:
        """Read the current SMTC session's album art as image bytes.

        Blocking; call from a worker thread. Returns None when the session has
        no thumbnail or the WinRT stream API is unavailable.
        """
        try:
            import winrt.runtime as wr

            wr.init_apartment(wr.ApartmentType.MULTI_THREADED)
        except Exception:
            pass
        stream = None
        reader = None
        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
            )
            from winrt.windows.storage.streams import DataReader

            manager = self._manager
            if manager is None:
                manager = Manager.request_async().get()
                self._manager = manager
            session = self._pick_session(manager, Status)
            if session is None:
                return None
            props = session.try_get_media_properties_async().get()
            if props is None:
                return None
            ref = props.thumbnail
            if ref is None:
                return None
            stream = ref.open_read_async().get()
            if stream is None:
                return None
            size = int(stream.size)
            if size <= 0 or size > max_bytes:
                return None
            reader = DataReader(stream.get_input_stream_at(0))
            reader.load_async(size).get()
            buffer = bytearray(size)
            reader.read_bytes(buffer)
            return bytes(buffer)
        except Exception:
            return None
        finally:
            for obj in (reader, stream):
                if obj is not None:
                    try:
                        obj.close()
                    except Exception:
                        pass

    def _publish(self, playback: Playback | None) -> None:
        with self._lock:
            self._latest = playback

    def run(self) -> None:
        try:
            import winrt.runtime as wr

            wr.init_apartment(wr.ApartmentType.MULTI_THREADED)
        except Exception:
            pass  # apartment already initialised

        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
            )
        except Exception as exc:  # pragma: no cover - depends on Windows version
            print(f"[spotify] Windows media session API unavailable: {exc}")
            return

        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self._publish(self._sample(Manager, Status))
            except Exception as exc:
                print(f"[spotify] poll failed: {exc}")
                self._manager = None
                self._manager_retry_at = time.monotonic() + 5.0
                self._publish(None)
            elapsed = time.monotonic() - started
            timeout = max(0.05, self.POLL_SECONDS - elapsed)
            try:
                cmd = self._commands.get(timeout=timeout)
            except queue.Empty:
                continue
            self._run_command(cmd, Status)
            try:
                while True:
                    self._run_command(self._commands.get_nowait(), Status)
            except queue.Empty:
                pass

    # -- media commands ---------------------------------------------------

    def _run_command(self, name: str, Status) -> bool:
        try:
            manager = self._manager
            if manager is None:
                manager = Manager.request_async().get()
                self._manager = manager
            session = self._pick_session(manager, Status)
            if session is None:
                return False
            operations = {
                "toggle": session.try_toggle_play_pause_async,
                "play": session.try_play_async,
                "pause": session.try_pause_async,
                "stop": session.try_stop_async,
                "next": session.try_skip_next_async,
                "previous": session.try_skip_previous_async,
            }
            operation = operations.get(name)
            if operation is None:
                return False
            return bool(operation().get())
        except Exception as exc:
            print(f"[spotify] command '{name}' failed: {exc}")
            return False

    # -- internals --------------------------------------------------------

    def _sample(self, Manager, Status) -> Playback | None:
        manager = self._manager
        if manager is None:
            if time.monotonic() < self._manager_retry_at:
                return None
            manager = Manager.request_async().get()
            self._manager = manager

        session = self._pick_session(manager, Status)
        if session is None:
            return None

        info = session.get_playback_info()
        if info is None:
            return None
        status = info.playback_status
        if status == Status.CLOSED:
            return None
        # CHANGING (next/previous track handover) counts as active so the
        # widget never blinks out between songs.
        playing = status in (Status.PLAYING, Status.CHANGING)

        props = session.try_get_media_properties_async().get()
        if props is None:
            return None
        title = (props.title or "").strip()
        artist = (props.artist or props.album_artist or "").strip()
        album = (props.album_title or "").strip()
        if not title:
            return None

        timeline = session.get_timeline_properties()
        duration = max(0.0, timeline.end_time.total_seconds() - timeline.start_time.total_seconds())
        position = timeline.position.total_seconds()
        rate = info.playback_rate or 1.0
        if rate <= 0:
            rate = 1.0
        if playing:
            updated = timeline.last_updated_time
            if updated is not None:
                drift = (datetime.now(timezone.utc) - updated).total_seconds()
                if 0.0 <= drift <= 30.0:
                    position += drift * rate
        if duration > 0:
            position = min(max(position, 0.0), duration)
        else:
            position = max(position, 0.0)

        key = f"{title.lower()}|{artist.lower()}|{int(round(duration))}"
        return Playback(
            title=title,
            artist=artist,
            album=album,
            duration=duration,
            position=position,
            playing=playing,
            rate=rate,
            sampled_at=time.monotonic(),
            key=key,
            app_id=session.source_app_user_model_id or "",
        )

    def _pick_session(self, manager, Status):
        """Choose the media session to follow.

        In "all media apps" mode every Windows SMTC session is considered
        (Spotify, Apple Music, SoundCloud/YouTube/etc. in a browser, ...):
        the actively playing one wins, preferring the system's current
        session when several are playing at once. Spotify-only mode keeps
        the old Spotify-only filter.
        """
        try:
            sessions = list(manager.get_sessions())
        except Exception:
            sessions = []
        try:
            current = manager.get_current_session()
        except Exception:
            current = None

        if self._any_app:
            candidates = [
                s for s in sessions if (s.source_app_user_model_id or "").strip()
            ] or sessions
            if not candidates and current is not None:
                candidates = [current]
            preferred = []
            if current is not None:
                try:
                    cur_id = current.source_app_user_model_id or ""
                except Exception:
                    cur_id = ""
            else:
                cur_id = ""
            # Current session first, then the rest.
            for session in candidates:
                try:
                    if current is not None and (
                        session is current
                        or (cur_id and (session.source_app_user_model_id or "") == cur_id)
                    ):
                        preferred.append(session)
                except Exception:
                    continue
            ordered = preferred + [s for s in candidates if s not in preferred]
        else:
            candidates = [
                s for s in sessions if "spotify" in (s.source_app_user_model_id or "").lower()
            ]
            if not candidates and current is not None:
                try:
                    if "spotify" in (current.source_app_user_model_id or "").lower():
                        candidates = [current]
                except Exception:
                    candidates = []
            ordered = candidates
        if not ordered:
            return None

        changing = None
        paused = None
        for session in ordered:
            try:
                info = session.get_playback_info()
            except Exception:
                continue
            if info is None:
                continue
            status = info.playback_status
            if status == Status.CLOSED:
                continue
            if status == Status.PLAYING:
                return session
            if self._any_app:
                # Stale sessions (e.g. a browser tab that was closed) can
                # stay listed as paused with no title; skip those.
                try:
                    props = session.try_get_media_properties_async().get()
                    title = (props.title or "").strip() if props is not None else ""
                except Exception:
                    title = ""
                if not title:
                    continue
            if status == Status.CHANGING and changing is None:
                changing = session
            if paused is None:
                paused = session
        if changing is not None:
            return changing
        if paused is not None:
            return paused
        return None
