"""LRCLIB client + LRC parsing. No API keys, no login."""

from __future__ import annotations

import hashlib
import json
import re
import time
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

import requests

from settings import CACHE_DIR

API = "https://lrclib.net/api"
USER_AGENT = "SpotifyLyricsOverlay/1.1 (local Windows desktop app)"
TIMEOUT = 8.0
NEGATIVE_TTL = 6 * 3600

_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_OFFSET_TAG = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)
_PAREN = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_NOISE_SUFFIX = re.compile(
    r"\s+-\s+(?:"
    r"(?:\d{4}\s+)?(?:remaster(?:ed)?|live|radio edit|single version|album version|"
    r"explicit|clean|mono|stereo|bonus track)(?:\s+\d{4})?"
    r"|from .*"
    r"|official (?:music )?video|official audio|lyric video|lyrics|audio|visualizer|hd|4k"
    r")$",
    re.IGNORECASE,
)


@dataclass
class Lyrics:
    """Time-ordered lyric lines plus a bisect-friendly timestamp list."""

    lines: list[tuple[float, str]]
    source: str = ""
    raw: str = field(default="", repr=False)
    _times: list[float] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        self._times = [t for t, _ in self.lines]

    def index_at(self, position: float) -> int:
        """Index of the line that should be showing at ``position`` seconds, or -1."""
        if not self._times:
            return -1
        return bisect_right(self._times, position) - 1

    @property
    def has_timing(self) -> bool:
        return bool(self.lines)

    @property
    def times(self) -> list[float]:
        return self._times


def parse_lrc(text: str, source: str = "") -> Lyrics:
    """Parse standard LRC text (multiple timestamps per line supported)."""
    offset = 0.0
    match = _OFFSET_TAG.search(text)
    if match:
        try:
            offset = int(match.group(1)) / 1000.0
        except ValueError:
            offset = 0.0

    entries: list[tuple[float, str]] = []
    for raw_line in text.splitlines():
        stamps = _TIMESTAMP.findall(raw_line)
        if not stamps:
            continue
        body = _TIMESTAMP.sub("", raw_line).strip()
        if not body:
            continue
        for minutes, seconds, fraction in stamps:
            timestamp = int(minutes) * 60 + int(seconds)
            if fraction:
                timestamp += int(fraction) / (10 ** len(fraction))
            entries.append((timestamp + offset, body))

    entries.sort(key=lambda item: item[0])
    lines: list[tuple[float, str]] = []
    for timestamp, body in entries:
        if lines and abs(lines[-1][0] - timestamp) < 0.01:
            lines[-1] = (timestamp, body)
        else:
            lines.append((timestamp, body))
    return Lyrics(lines=lines, source=source, raw=text)


def clean_title(title: str) -> str:
    """Strip '(feat. X)' / '- Remastered 2011' noise to improve LRCLIB hits."""
    cleaned = _PAREN.sub("", title)
    cleaned = _NOISE_SUFFIX.sub("", cleaned)
    return cleaned.strip() or title.strip()


def _normalize(value: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", (value or "").lower()).split())


def cache_key(title: str, artist: str, duration: float) -> str:
    raw = f"{_normalize(title)}|{_normalize(artist)}|{int(round(duration or 0))}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class LyricsClient:
    """Fetches synced lyrics once per track and caches them on disk."""

    def __init__(self, cache_dir: Path = CACHE_DIR):
        self._dir = Path(cache_dir)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._mem: dict[str, Lyrics | None] = {}

    def forget(self, key: str) -> None:
        self._mem.pop(key, None)
        try:
            (self._dir / f"{key}.json").unlink(missing_ok=True)
        except OSError:
            pass

    def get(self, title: str, artist: str, album: str = "", duration: float = 0.0) -> Lyrics | None:
        title = (title or "").strip()
        artist = (artist or "").strip()
        if not title:
            return None
        key = cache_key(title, artist, duration)
        if key in self._mem:
            return self._mem[key]
        found, cached = self._read_disk(key)
        if found:
            self._mem[key] = cached
            return cached
        lyrics = self._lookup(title, artist, album, duration)
        self._mem[key] = lyrics
        self._write_disk(key, lyrics)
        return lyrics

    # -- lookup -----------------------------------------------------------

    def _lookup(self, title: str, artist: str, album: str, duration: float) -> Lyrics | None:
        # Browser / SoundCloud / Apple Music sessions sometimes omit the
        # artist and put "Artist - Song" (or "Song - Artist") in the title.
        # Try the metadata as-is first, then both split interpretations.
        variants: list[tuple[str, str, str]] = [(title, artist, album)]
        if not artist:
            for sep in (" – ", " — ", " - ", " • ", " | "):
                if sep in title:
                    left, right = (part.strip() for part in title.split(sep, 1))
                    if left and right:
                        variants.append((right, left, ""))
                        variants.append((left, right, ""))
                    break

        seen: set[tuple] = set()
        for v_title, v_artist, v_album in variants:
            attempts: list[tuple[str, dict]] = []

            exact = {"track_name": v_title}
            if v_artist:
                exact["artist_name"] = v_artist
            if v_album:
                exact["album_name"] = v_album
            if duration:
                exact["duration"] = str(int(round(duration)))
            attempts.append(("get", exact))

            search = {"track_name": v_title}
            if v_artist:
                search["artist_name"] = v_artist
            attempts.append(("search", dict(search)))

            clean = clean_title(v_title)
            if clean and clean.lower() != v_title.lower():
                alt = {"track_name": clean}
                if v_artist:
                    alt["artist_name"] = v_artist
                attempts.append(("search", alt))

            if clean:
                attempts.append(("search", {"q": f"{clean} {v_artist}".strip()}))
                if not v_artist:
                    attempts.append(("search", {"track_name": clean}))

            for kind, params in attempts:
                signature = (kind, tuple(sorted(params.items())))
                if signature in seen:
                    continue
                seen.add(signature)
                items = self._request(kind, params)
                best = self._best(items, v_title, v_artist, duration)
                if best is None:
                    continue
                lyrics = parse_lrc(best.get("syncedLyrics") or "", source=f"LRCLIB #{best.get('id', '?')}")
                if lyrics.has_timing:
                    return lyrics
        return None

    def _request(self, kind: str, params: dict) -> list[dict]:
        try:
            response = self._session.get(f"{API}/{kind}", params=params, timeout=TIMEOUT)
        except requests.RequestException as exc:
            print(f"[lyrics] request failed: {exc}")
            return []
        if response.status_code == 404:
            return []
        if response.status_code == 429:
            print("[lyrics] rate limited by LRCLIB; cached results will be used")
            return []
        if not response.ok:
            return []
        try:
            data = response.json()
        except ValueError:
            return []
        if isinstance(data, dict):
            return [data]
        return data if isinstance(data, list) else []

    @staticmethod
    def _best(items: list[dict], title: str, artist: str, duration: float) -> dict | None:
        want_title = _normalize(title)
        want_artist = _normalize(artist)
        best: dict | None = None
        best_score = -1.0
        for item in items:
            if not isinstance(item, dict) or not item.get("syncedLyrics"):
                continue
            got_title = _normalize(item.get("trackName") or item.get("name") or "")
            got_artist = _normalize(item.get("artistName") or "")
            score = 0.0
            if got_title == want_title:
                score += 3.0
            elif want_title and (want_title in got_title or got_title in want_title):
                score += 1.0
            if want_artist and want_artist in got_artist:
                score += 2.0
            if duration:
                try:
                    delta = abs(float(item.get("duration") or 0) - duration)
                except (TypeError, ValueError):
                    delta = 30.0
                score += max(0.0, 3.0 - delta / 4.0)
            if score > best_score:
                best, best_score = item, score
        return best

    # -- disk cache -------------------------------------------------------

    def _read_disk(self, key: str) -> tuple[bool, Lyrics | None]:
        """Return (cache_hit, lyrics). A hit with ``None`` means "no lyrics"."""
        path = self._dir / f"{key}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, None
        try:
            stamp = float(data.get("ts") or 0)
        except (TypeError, ValueError):
            stamp = 0.0
        synced = data.get("synced") or ""
        if not synced:
            if time.time() - stamp <= NEGATIVE_TTL:
                return True, None
            return False, None
        return True, parse_lrc(synced, source=str(data.get("source") or "cache"))

    def _write_disk(self, key: str, lyrics: Lyrics | None) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "ts": time.time(),
                "synced": lyrics.raw if lyrics else "",
                "source": lyrics.source if lyrics else "",
            }
            (self._dir / f"{key}.json").write_text(json.dumps(payload), encoding="utf-8")
        except OSError:
            pass
