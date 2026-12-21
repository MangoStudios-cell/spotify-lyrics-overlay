from __future__ import annotations

import json

import pytest

from translate import (
    LANGUAGES,
    Translator,
    _split_preserving_lines,
    normalize_lang,
)


def test_normalize_lang_handles_names_aliases_and_region_codes():
    assert normalize_lang("ES") == "es"
    assert normalize_lang("es-MX") == "es"
    assert normalize_lang("en_us") == "en"
    assert normalize_lang("Spanish") == "es"
    assert normalize_lang("zh-CN") == "zh-CN"
    assert normalize_lang("") == ""
    assert normalize_lang("klingon") == ""
    assert normalize_lang(None) == ""


def test_languages_table_includes_common_choices():
    for code in ("en", "es", "fr", "de", "it", "pt", "ja", "ko", "zh-CN"):
        assert code in LANGUAGES


def test_split_preserving_lines_exact_and_trimmed():
    assert _split_preserving_lines("Hola\nMundo", 2) == ["Hola", "Mundo"]
    assert _split_preserving_lines(" Hola \nMundo ", 2) == ["Hola", "Mundo"]


def test_split_preserving_lines_handles_blank_original_line():
    assert _split_preserving_lines("uno\n\ntres", 3) == ["uno", "", "tres"]


def test_split_preserving_lines_wrong_count_returns_none():
    assert _split_preserving_lines("solo una", 2) is None


def _translator(tmp_path, monkeypatch):
    t = Translator(cache_dir=tmp_path / "tr")
    calls = []

    def fake_request(text: str, source: str, target: str):
        calls.append((text, source, target))
        return "\n".join(f"[{target}] {part}" for part in text.split("\n"))

    monkeypatch.setattr(t, "_request", fake_request)
    return t, calls


def test_translate_lines_batches_and_caches(tmp_path, monkeypatch):
    t, calls = _translator(tmp_path, monkeypatch)
    lines = ["Hello world", "How are you?", ""]
    result = t.translate_lines(lines, "es", title="Song", artist="Artist")
    assert result == ["[es] Hello world", "[es] How are you?", ""]
    assert len(calls) == 1  # short lines batched; blank is passed through
    assert calls[0][0] == "Hello world\nHow are you?"

    # Second call served from the in-memory cache.
    assert t.translate_lines(lines, "es", title="Song", artist="Artist") == result
    assert len(calls) == 1

    # Fresh translator reads the disk cache.
    t2, calls2 = _translator(tmp_path, monkeypatch)
    assert t2.translate_lines(lines, "es", title="Song", artist="Artist") == result
    assert calls2 == []


def test_translate_lines_falls_back_per_line_when_batch_mismatches(tmp_path, monkeypatch):
    t = Translator(cache_dir=tmp_path / "tr")

    def flaky(text: str, source: str, target: str):
        if "\n" in text:
            return "single merged answer"
        return f"T:{text}"

    monkeypatch.setattr(t, "_request", flaky)
    result = t.translate_lines(["One", "Two"], "fr")
    assert result == ["T:One", "T:Two"]


def test_translate_lines_keeps_original_when_request_fails(tmp_path, monkeypatch):
    t = Translator(cache_dir=tmp_path / "tr")
    monkeypatch.setattr(t, "_request", lambda *a: None)
    assert t.translate_lines(["Keep me", "And me"], "de") == ["Keep me", "And me"]


def test_translate_lines_returns_none_for_unsupported_or_same_language(tmp_path, monkeypatch):
    t, calls = _translator(tmp_path, monkeypatch)
    assert t.translate_lines(["Hi"], "klingon") is None
    assert t.translate_lines(["Hi"], "es", source_lang="es") is None
    assert t.translate_lines([], "es") is None
    assert t.translate_lines(["", "   "], "es") is None
    assert calls == []


def test_translate_lines_long_batch_splits_on_budget(tmp_path, monkeypatch):
    t = Translator(cache_dir=tmp_path / "tr")
    seen: list[str] = []

    def fake(text: str, source: str, target: str):
        seen.append(text)
        return "\n".join("x" for _ in text.split("\n"))

    monkeypatch.setattr(t, "_request", fake)
    lines = ["a" * 200, "b" * 200, "c" * 200]
    assert t.translate_lines(lines, "es") == ["x", "x", "x"]
    assert [len(chunk.split("\n")) for chunk in seen] == [2, 1]


def test_translate_lines_long_single_line(tmp_path, monkeypatch):
    t = Translator(cache_dir=tmp_path / "tr")
    seen: list[str] = []

    def fake(text: str, source: str, target: str):
        seen.append(text)
        return "short"

    monkeypatch.setattr(t, "_request", fake)
    long_line = "word " * 150
    result = t.translate_lines([long_line], "es")
    assert result == ["short"]
    assert len(seen[0]) <= 440


def test_translate_lines_cache_survives_corrupt_file(tmp_path, monkeypatch):
    t, _calls = _translator(tmp_path, monkeypatch)
    lines = ["Fresh line"]
    result = t.translate_lines(lines, "it")
    assert result == ["[it] Fresh line"]
    cache_file = next((tmp_path / "tr").glob("*.json"))
    cache_file.write_text("{broken", encoding="utf-8")
    t2, calls2 = _translator(tmp_path, monkeypatch)
    assert t2.translate_lines(lines, "it") == result
    assert len(calls2) == 1


def test_translate_request_parses_html_entities_and_rejects_markers(tmp_path, monkeypatch):
    t = Translator(cache_dir=tmp_path / "tr")

    class FakeResponse:
        def __init__(self, status_code=200, data=None):
            self.status_code = status_code
            self.ok = 200 <= status_code < 300
            self._data = data
            self._text = json.dumps(data or {})

        def json(self):
            return self._data

    responses = [
        FakeResponse(429, {}),
        FakeResponse(200, {"responseStatus": 200, "responseData": {"translatedText": "Caf&#39;e &amp; tea"}}),
    ]
    calls = []

    class FakeSession:
        def get(self, url, params=None, timeout=None):
            calls.append(params)
            return responses[min(len(calls) - 1, len(responses) - 1)]

    t._session = FakeSession()
    monkeypatch.setattr("translate.time.sleep", lambda _s: None)
    assert t._request("Caf\u00e9 & tea", "Autodetect", "en") == "Caf'e & tea"
    assert calls[0]["langpair"] == "Autodetect|en"
    assert len(calls) == 2


def test_translate_request_rejects_quota_warning(tmp_path):
    t = Translator(cache_dir=tmp_path / "tr")

    class FakeResponse:
        status_code = 200
        ok = True

        def json(self):
            return {
                "responseStatus": 200,
                "responseData": {"translatedText": "MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS"},
            }

    class FakeSession:
        def get(self, *a, **k):
            return FakeResponse()

    t._session = FakeSession()
    assert t._request("Hello", "en", "es") is None
