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

from settings import CACHE_DIR, LOCAL_LYRICS_DIR, OVERRIDES_DIR
from version import USER_AGENT

API = "https://lrclib.net/api"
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
    r"|official (?:music )?video|official audio|lyric video|lyrics|audio|visualizer|"
    r"official|video|music video|mv|hd|hq|4k|8k|youtube(?: music)?|topic"
    r")$",
    re.IGNORECASE,
)
# YouTube auto-generated channels: "Artist - Topic", "ArtistVEVO",
# "Artist - Official Artist Channel".
_ARTIST_TOPIC = re.compile(r"\s*-\s*topic\s*$", re.IGNORECASE)
_ARTIST_CHANNEL = re.compile(r"\s*-\s*official artist channel\s*$", re.IGNORECASE)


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
    """Strip '(feat. X)' / '- Remastered 2011' / YouTube noise to improve LRCLIB hits."""
    cleaned = _PAREN.sub("", title)
    cleaned = _NOISE_SUFFIX.sub("", cleaned)
    return cleaned.strip() or title.strip()


def clean_artist(artist: str) -> str:
    """Strip YouTube auto-generated channel decorations from a reported artist.

    Browser sessions often report the uploader channel ("Artist - Topic",
    "ArtistVEVO", "Artist - Official Artist Channel") instead of the
    performer that LRCLIB indexes. Returns the original if nothing is left.
    """
    cleaned = (artist or "").strip()
    original = cleaned
    if not cleaned:
        return ""
    cleaned = _PAREN.sub("", cleaned).strip()
    cleaned = _ARTIST_CHANNEL.sub("", cleaned).strip()
    cleaned = _ARTIST_TOPIC.sub("", cleaned).strip()
    if cleaned.lower().endswith("vevo") and len(cleaned) > 4:
        cleaned = cleaned[:-4].strip()
    return cleaned or original


def _normalize(value: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", (value or "").lower()).split())


def cache_key(title: str, artist: str, duration: float) -> str:
    raw = f"{_normalize(title)}|{_normalize(artist)}|{int(round(duration or 0))}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LyricsCandidate:
    """One lyric search result (manual search dialog or CLI-style lookup)."""

    origin: str  # "lrclib" or "local"
    id: str
    title: str
    artist: str
    album: str = ""
    duration: float = 0.0
    raw: str = ""
    synced: bool = False
    filename: str = ""

    @property
    def label(self) -> str:
        minutes, seconds = divmod(int(round(self.duration or 0)), 60)
        length = f"{minutes}:{seconds:02d}" if self.duration else "?"
        if self.origin == "local":
            return f"[Local] {self.title} — {self.artist or 'Unknown'} ({length})  {self.filename}"
        return f"{self.title} — {self.artist or 'Unknown'} · {self.album or '—'} ({length})"

    def to_lyrics(self) -> Lyrics | None:
        if not self.synced or not self.raw:
            return None
        source = f"Local file: {self.filename}" if self.origin == "local" else f"LRCLIB #{self.id}"
        lyrics = parse_lrc(self.raw, source=source)
        return lyrics if lyrics.has_timing else None


def _read_lrc_file(path: Path) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(encoding)
            if text:
                return text
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _lrc_name_variants(title: str, artist: str) -> list[str]:
    """Normalized file-stem candidates for a track, best first."""
    title_clean = clean_title(title)
    names: list[str] = []
    for t in (title, title_clean):
        if artist:
            names.append(_normalize(f"{artist} - {t}"))
            names.append(_normalize(f"{t} - {artist}"))
        names.append(_normalize(t))
    seen: list[str] = []
    for name in names:
        if name and name not in seen:
            seen.append(name)
    return seen


def find_local_lrc(
    title: str,
    artist: str,
    folders: list[Path] | tuple[Path, ...] | None = None,
    duration: float = 0.0,
) -> Lyrics | None:
    """Find a matching synced .lrc file in the local lyrics folders.

    Matches "Artist - Title.lrc", "Title - Artist.lrc" or "Title.lrc"
    (case/punctuation-insensitive). Exact stem matches beat partial ones.
    """
    dirs: list[Path] = []
    for folder in folders or []:
        if folder is None:
            continue
        path = Path(folder)
        if path not in dirs and path.is_dir():
            dirs.append(path)
    if not dirs:
        return None
    wanted = _lrc_name_variants(title, artist)
    if not wanted:
        return None
    title_norm = _normalize(clean_title(title) or title)
    artist_norm = _normalize(artist)
    best_path: Path | None = None
    best_score = 0.0
    for folder in dirs:
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_file() or entry.suffix.lower() != ".lrc":
                continue
            stem = _normalize(entry.stem)
            if not stem:
                continue
            score = 0.0
            if stem in wanted:
                # Earlier variants are more specific ("Artist - Title").
                score = 100.0 - wanted.index(stem)
            elif title_norm and stem == title_norm:
                score = 90.0
            elif title_norm and artist_norm and title_norm in stem and artist_norm in stem:
                score = 70.0
            elif title_norm and len(title_norm) >= 4 and title_norm in stem:
                score = 40.0
            if score > best_score:
                best_score = score
                best_path = entry
    if best_path is None:
        return None
    raw = _read_lrc_file(best_path)
    if not raw:
        return None
    lyrics = parse_lrc(raw, source=f"Local file: {best_path.name}")
    return lyrics if lyrics.has_timing else None


def _split_artist_title(text: str) -> tuple[str, str]:
    for sep in (" - ", " – ", " — ", " | "):
        if sep in text:
            left, right = (part.strip() for part in text.split(sep, 1))
            if left and right:
                return left, right
    return text.strip(), ""


class LyricsClient:
    """Fetches synced lyrics once per track and caches them on disk."""

    def __init__(self, cache_dir: Path = CACHE_DIR, local_dir: Path = LOCAL_LYRICS_DIR,
                 overrides_dir: Path = OVERRIDES_DIR):
        self._dir = Path(cache_dir)
        self._local_dir = Path(local_dir)
        self._overrides_dir = Path(overrides_dir)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._mem: dict[str, Lyrics | None] = {}

    # -- manual picks (saved overrides) -----------------------------------

    def _override_path(self, key: str) -> Path:
        return self._overrides_dir / f"{key}.json"

    def read_override(self, title: str, artist: str, duration: float = 0.0) -> Lyrics | None:
        key = cache_key(title, artist, duration)
        try:
            data = json.loads(self._override_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        raw = data.get("raw") if isinstance(data, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            return None
        source = str(data.get("source") or "Saved lyric pick")
        lyrics = parse_lrc(raw, source=source)
        return lyrics if lyrics.has_timing else None

    def set_override(self, title: str, artist: str, duration: float, raw: str,
                     source: str = "Manual lyric pick") -> Lyrics | None:
        """Pin a chosen synced LRC for a track (persisted across plays)."""
        lyrics = parse_lrc(raw or "", source=source)
        if not lyrics.has_timing:
            return None
        key = cache_key(title, artist, duration)
        try:
            self._overrides_dir.mkdir(parents=True, exist_ok=True)
            self._override_path(key).write_text(
                json.dumps({"title": title, "artist": artist, "duration": duration,
                            "source": source, "raw": raw}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
        self._mem[key] = lyrics
        return lyrics

    def clear_override(self, title: str, artist: str, duration: float) -> None:
        key = cache_key(title, artist, duration)
        self._mem.pop(key, None)
        try:
            self._override_path(key).unlink(missing_ok=True)
        except OSError:
            pass

    def forget(self, key: str) -> None:
        self._mem.pop(key, None)
        try:
            (self._dir / f"{key}.json").unlink(missing_ok=True)
        except OSError:
            pass

    def local_folders(self, extra_dirs: list[Path] | tuple[Path, ...] | None = None) -> list[Path]:
        folders: list[Path] = []
        for folder in [self._local_dir, *(extra_dirs or [])]:
            if folder is None:
                continue
            path = Path(folder)
            if path not in folders:
                folders.append(path)
        return folders

    def get(
        self,
        title: str,
        artist: str,
        album: str = "",
        duration: float = 0.0,
        local_dirs: list[Path] | tuple[Path, ...] | None = None,
    ) -> Lyrics | None:
        title = (title or "").strip()
        artist = (artist or "").strip()
        if not title:
            return None
        # 1. Manual pick: a saved override always wins, even over .lrc files.
        override = self.read_override(title, artist, duration)
        if override is not None:
            return override
        # 2. Local .lrc files always win over LRCLIB (offline + rare/local
        # tracks). Cheap directory scan, not cached so dropping a new .lrc
        # in the folder takes effect on the next play.
        local = find_local_lrc(title, artist, self.local_folders(local_dirs), duration)
        if local is not None:
            return local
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

    # -- manual lyric search ---------------------------------------------

    def search(
        self,
        query: str,
        title: str = "",
        artist: str = "",
        limit: int = 12,
    ) -> list[LyricsCandidate]:
        """Search LRCLIB + the local .lrc folder for synced lyric candidates."""
        query = " ".join((query or "").split())
        title = " ".join((title or "").split())
        artist = " ".join((artist or "").split())
        results: list[LyricsCandidate] = []
        # 1. local files matching the query / fields
        local_terms = [token for token in re.split(r"\s+", f"{query} {title} {artist}".lower()) if token]
        try:
            local_files = sorted(self._local_dir.glob("*.lrc")) if self._local_dir.is_dir() else []
        except OSError:
            local_files = []
        for path in local_files:
            haystack = path.stem.lower()
            if local_terms and not all(token in haystack for token in local_terms):
                continue
            raw = _read_lrc_file(path)
            lyrics = parse_lrc(raw, source=f"Local file: {path.name}")
            if not lyrics.has_timing:
                continue
            guess_title, guess_artist = _split_artist_title(path.stem)
            results.append(
                LyricsCandidate(
                    origin="local",
                    id=str(path),
                    title=guess_title,
                    artist=guess_artist,
                    raw=raw,
                    synced=True,
                    filename=path.name,
                )
            )
            if len(results) >= limit:
                break

        # 2. LRCLIB full-text search (and a structured track/artist search
        #    when the caller supplied those separately)
        attempts: list[dict] = []
        if title:
            params = {"track_name": title}
            if artist:
                params["artist_name"] = artist
            attempts.append(params)
        if query:
            if title or artist:
                attempts.append({"q": f"{title} {artist} {query}".strip()})
            else:
                attempts.append({"q": query})
        seen_ids: set[str] = set()
        for params in attempts:
            if len(results) >= limit:
                break
            for item in self._request("search", params):
                if not isinstance(item, dict):
                    continue
                synced = str(item.get("syncedLyrics") or "")
                if not synced:
                    continue
                item_id = str(item.get("id") or "")
                if item_id and item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                try:
                    item_duration = float(item.get("duration") or 0.0)
                except (TypeError, ValueError):
                    item_duration = 0.0
                results.append(
                    LyricsCandidate(
                        origin="lrclib",
                        id=item_id,
                        title=str(item.get("trackName") or item.get("name") or ""),
                        artist=str(item.get("artistName") or ""),
                        album=str(item.get("albumName") or ""),
                        duration=item_duration,
                        raw=synced,
                        synced=True,
                    )
                )
                if len(results) >= limit:
                    break
        return results

    # -- lookup -----------------------------------------------------------

    def _lookup(self, title: str, artist: str, album: str, duration: float) -> Lyrics | None:
        # Browser / SoundCloud / Apple Music / YouTube sessions are messy:
        # the artist may be a YouTube channel ("Artist - Topic", "ArtistVEVO",
        # "Artist - Official Artist Channel"), be missing entirely, or the
        # title may hold "Artist - Song". Try the reported metadata first,
        # then cleaned and split variants.
        variants: list[tuple[str, str, str]] = [(title, artist, album)]
        if artist:
            cleaned_artist = clean_artist(artist)
            if cleaned_artist and cleaned_artist.lower() != artist.lower():
                variants.append((title, cleaned_artist, album))
        for sep in (" – ", " — ", " - ", " • ", " | ", " · "):
            if sep in title:
                left, right = (part.strip() for part in title.split(sep, 1))
                if left and right:
                    variants.append((right, left, ""))
                    variants.append((left, right, ""))
                    cleaned_left = clean_artist(left)
                    if cleaned_left and cleaned_left != left:
                        variants.append((right, cleaned_left, ""))
                break

        attempts: list[tuple[str, dict, str, str]] = []
        title_only: list[tuple[str, dict, str, str]] = []
        seen: set[tuple] = set()

        def queue(
            target: list[tuple[str, dict, str, str]],
            kind: str,
            params: dict,
            match_title: str,
            match_artist: str,
        ) -> None:
            signature = (kind, tuple(sorted(params.items())))
            if signature in seen:
                return
            seen.add(signature)
            target.append((kind, params, match_title, match_artist))

        for v_title, v_artist, v_album in variants:
            exact: dict = {"track_name": v_title}
            if v_artist:
                exact["artist_name"] = v_artist
            if v_album:
                exact["album_name"] = v_album
            if duration:
                exact["duration"] = str(int(round(duration)))
            queue(attempts, "get", exact, v_title, v_artist)

            search: dict = {"track_name": v_title}
            if v_artist:
                search["artist_name"] = v_artist
            queue(attempts, "search", search, v_title, v_artist)

            clean = clean_title(v_title)
            if clean and clean.lower() != v_title.lower():
                alt: dict = {"track_name": clean}
                if v_artist:
                    alt["artist_name"] = v_artist
                queue(attempts, "search", alt, clean, v_artist)

            if clean:
                queue(attempts, "search", {"q": f"{clean} {v_artist}".strip()}, clean, v_artist)
                if not v_artist:
                    queue(attempts, "search", {"track_name": clean}, clean, "")

        # Last resort for browser/YouTube sessions whose "artist" is an
        # uploader channel, not the performer: search by title only and let
        # _best() score title + duration.
        for candidate in [title, *(clean_title(v[0]) for v in variants)]:
            if candidate:
                queue(title_only, "search", {"track_name": candidate}, candidate, "")

        for kind, params, match_title, match_artist in attempts + title_only:
            items = self._request(kind, params)
            best = self._best(items, match_title, match_artist, duration)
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
        want_titles = {_normalize(title), _normalize(clean_title(title))}
        want_titles.discard("")
        want_artist = _normalize(clean_artist(artist))
        raw_artist = _normalize(artist)
        best: dict | None = None
        best_score = -1.0
        for item in items:
            if not isinstance(item, dict) or not item.get("syncedLyrics"):
                continue
            raw_title = item.get("trackName") or item.get("name") or ""
            got_title = _normalize(raw_title)
            got_clean = _normalize(clean_title(raw_title))
            got_artist = _normalize(item.get("artistName") or "")
            score = 0.0
            if got_title in want_titles or got_clean in want_titles:
                score += 3.0
            elif any(w and (w in got_title or got_title in w) for w in want_titles):
                score += 1.0
            if want_artist and (want_artist in got_artist or got_artist in want_artist):
                score += 2.0
            elif raw_artist and raw_artist in got_artist:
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
