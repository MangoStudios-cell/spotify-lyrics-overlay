"""Optional second lyric line: machine translation of the synced lyrics.

Uses the free MyMemory translation API (no account, no API key, no ads) and
caches every translation on disk, so each song/language pair is only fetched
once. Runs in a worker thread; failures are silent and simply leave the
second line off.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
from pathlib import Path

import requests

from settings import TRANSLATION_DIR
from version import USER_AGENT

MYMEMORY_API = "https://api.mymemory.translated.net/get"
TIMEOUT = 14.0
BATCH_CHARS = 440
MAX_LINES = 120
CACHE_TTL = 60 * 24 * 3600  # 60 days

# code -> menu label. Codes are what MyMemory expects in langpair.
LANGUAGES: dict[str, str] = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "nl": "Dutch",
    "sv": "Swedish",
    "no": "Norwegian",
    "da": "Danish",
    "fi": "Finnish",
    "pl": "Polish",
    "cs": "Czech",
    "ro": "Romanian",
    "hu": "Hungarian",
    "el": "Greek",
    "ru": "Russian",
    "uk": "Ukrainian",
    "tr": "Turkish",
    "ar": "Arabic",
    "he": "Hebrew",
    "hi": "Hindi",
    "id": "Indonesian",
    "vi": "Vietnamese",
    "th": "Thai",
    "ja": "Japanese",
    "ko": "Korean",
    "zh-CN": "Chinese (Simplified)",
    "zh-TW": "Chinese (Traditional)",
}

_ALIASES = {
    "zh": "zh-CN",
    "zh-hans": "zh-CN",
    "zh-hant": "zh-TW",
    "nb": "no",
    "nn": "no",
    "pt-br": "pt",
    "en-us": "en",
    "en-gb": "en",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "italian": "it",
    "portuguese": "pt",
    "dutch": "nl",
    "japanese": "ja",
    "korean": "ko",
    "russian": "ru",
    "chinese": "zh-CN",
}


def normalize_lang(code: str | None) -> str:
    """Return a supported language code, or '' when unsupported/empty."""
    if not code:
        return ""
    text = str(code).strip().lower().replace("_", "-")
    if text in LANGUAGES:
        return text
    if text in _ALIASES:
        return _ALIASES[text]
    head = text.split("-", 1)[0]
    if head in _ALIASES:
        return _ALIASES[head]
    if head in LANGUAGES:
        return head
    return ""


def _split_preserving_lines(text: str, expected: int) -> list[str] | None:
    parts = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parts = [part.strip() for part in parts]
    if len(parts) == expected:
        return parts
    # Some responses wrap a long translation onto extra lines: if the joined
    # non-empty text still looks like a single block, only accept an exact
    # line count (safer than mis-aligning every lyric).
    return None


class Translator:
    """Fetches + caches line-by-line translations of a lyric list."""

    def __init__(self, cache_dir: Path = TRANSLATION_DIR):
        self._dir = Path(cache_dir)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT})
        self._mem: dict[str, list[str] | None] = {}

    def _cache_path(self, key: str) -> Path:
        return self._dir / f"{key}.json"

    def _read_cache(self, key: str) -> list[str] | None:
        if key in self._mem:
            return self._mem[key]
        try:
            data = json.loads(self._cache_path(key).read_text(encoding="utf-8"))
            if time.time() - float(data.get("ts") or 0) > CACHE_TTL:
                return None
            lines = data.get("lines")
            if isinstance(lines, list) and all(isinstance(item, str) for item in lines):
                self._mem[key] = lines
                return lines
        except (OSError, ValueError):
            pass
        return None

    def _write_cache(self, key: str, lines: list[str]) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._cache_path(key).write_text(
                json.dumps({"ts": time.time(), "lines": lines}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    def translate_lines(
        self,
        lines: list[str],
        target_lang: str,
        source_lang: str = "",
        title: str = "",
        artist: str = "",
    ) -> list[str] | None:
        """Translate each lyric line, preserving line count/order.

        Returns None when translation is unavailable (offline, rate-limited,
        unsupported language) so callers can simply hide the second line.
        """
        target = normalize_lang(target_lang)
        if not target or not lines:
            return None
        source = normalize_lang(source_lang) or "Autodetect"
        if source == target:
            return None
        clean = [re.sub(r"\s+", " ", (line or "")).strip() for line in lines[:MAX_LINES]]
        if not any(clean):
            return None
        raw_key = f"{source}|{target}|{title.lower()}|{artist.lower()}|" + "\x1f".join(clean)
        key = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()
        cached = self._read_cache(key)
        if cached is not None:
            return cached

        result: list[str] = []
        index = 0
        # Group short lines into one request (MyMemory accepts newline-joined
        # text and translates line by line); long/odd results fall back to
        # one request per line.
        while index < len(clean):
            batch: list[int] = []
            size = 0
            cursor = index
            while cursor < len(clean):
                line = clean[cursor]
                if not line:
                    break
                extra = len(line) + (1 if batch else 0)
                if batch and size + extra > BATCH_CHARS:
                    break
                if not batch and len(line) > BATCH_CHARS:
                    break
                batch.append(cursor)
                size += extra
                cursor += 1
            if not batch:
                # Empty or over-long single line: translate alone (or keep).
                line = clean[index]
                if not line:
                    result.append("")
                    index += 1
                    continue
                translated = self._request(line[:BATCH_CHARS], source, target)
                result.append(translated or line)
                index += 1
                continue
            chunk = "\n".join(clean[i] for i in batch)
            translated = self._request(chunk, source, target)
            parts = _split_preserving_lines(translated, len(batch)) if translated else None
            if parts is None:
                # Fall back to individual lines for this batch.
                for i in batch:
                    one = self._request(clean[i], source, target)
                    result.append(one or clean[i])
            else:
                result.extend(part or clean[i] for part, i in zip(parts, batch))
            index = batch[-1] + 1

        if len(result) != len(clean):
            return None
        self._mem[key] = result
        self._write_cache(key, result)
        return result

    def _request(self, text: str, source: str, target: str) -> str | None:
        params = {"q": text, "langpair": f"{source}|{target}"}
        for attempt in range(2):
            try:
                response = self._session.get(MYMEMORY_API, params=params, timeout=TIMEOUT)
                if response.status_code == 429:
                    time.sleep(0.6 * (attempt + 1))
                    continue
                if not response.ok:
                    return None
                data = response.json()
                status = int(data.get("responseStatus") or 0)
                if status != 200:
                    return None
                translated = str((data.get("responseData") or {}).get("translatedText") or "")
                if not translated or "MYMEMORY WARNING" in translated.upper():
                    return None
                return html.unescape(translated).strip()
            except (requests.RequestException, ValueError, TypeError):
                if attempt == 0:
                    time.sleep(0.4)
        return None
