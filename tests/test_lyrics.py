from __future__ import annotations

from pathlib import Path

import pytest

from lyrics import (
    Lyrics,
    LyricsCandidate,
    LyricsClient,
    cache_key,
    clean_artist,
    clean_title,
    find_local_lrc,
    parse_lrc,
)

LRC = (
    "[ar:Test Artist]\n"
    "[ti:Test Song]\n"
    "[00:12.50]First line\n"
    "[00:18.00][00:40.00]Repeated chorus\n"
    "[00:25.25]Middle line\n"
)


def test_parse_lrc_timestamps_and_order():
    lyrics = parse_lrc(LRC, source="unit")
    assert lyrics.has_timing
    assert [line for _, line in lyrics.lines] == [
        "First line",
        "Repeated chorus",
        "Middle line",
        "Repeated chorus",
    ]
    assert lyrics.times == pytest.approx([12.5, 18.0, 25.25, 40.0])
    assert lyrics.source == "unit"


def test_parse_lrc_offset_tag_applies_to_all_lines():
    lyrics = parse_lrc("[offset:500]\n[00:10.00]Hello\n[00:12.00]World\n")
    assert lyrics.times == pytest.approx([10.5, 12.5])


def test_parse_lrc_ignores_metadata_and_untimed_lines():
    lyrics = parse_lrc("[ar:Someone]\nplain text\n[00:01.00]\n[00:02.00]Real\n")
    assert [text for _, text in lyrics.lines] == ["Real"]


def test_index_at_handles_intro_gaps_and_beyond_end():
    lyrics = parse_lrc(LRC)
    assert lyrics.index_at(0.0) == -1
    assert lyrics.index_at(12.49) == -1
    assert lyrics.index_at(12.5) == 0
    assert lyrics.index_at(17.99) == 0
    assert lyrics.index_at(18.0) == 1
    assert lyrics.index_at(30.0) == 2
    assert lyrics.index_at(999.0) == 3


def test_has_timing_false_for_plain_lyrics():
    empty = parse_lrc("just some words\nno timestamps")
    assert not empty.has_timing
    assert empty.index_at(10.0) == -1


def test_clean_title_strips_feature_and_suffix_noise():
    assert clean_title("Blinding Lights (feat. Someone)") == "Blinding Lights"
    assert clean_title("Song Name - Remastered 2011") == "Song Name"
    assert clean_title("  Plain Title  ") == "Plain Title"
    assert clean_title("feat") == "feat"


def test_cache_key_is_stable_and_ignores_punctuation():
    a = cache_key("Song!", "The Band", 201.4)
    b = cache_key("song", "the  band", 201.0)
    c = cache_key("other", "the band", 201.0)
    assert a == b
    assert a != c


def test_local_lrc_lookup_matches_artist_title(tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Test Artist - Test Song.lrc").write_text(LRC, encoding="utf-8")
    lyrics = find_local_lrc("Test Song", "Test Artist", [folder])
    assert lyrics is not None
    assert lyrics.source.startswith("Local file: ")
    assert lyrics.lines[0][1] == "First line"


def test_local_lrc_lookup_matches_title_only_and_ignores_non_lrc(tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Only Title.lrc").write_text("[00:01.00]Hi\n", encoding="utf-8")
    (folder / "Only Title.txt").write_text("[00:01.00]Ignored\n", encoding="utf-8")
    lyrics = find_local_lrc("Only Title", "", [folder])
    assert lyrics is not None and lyrics.lines[0][1] == "Hi"


def test_local_lrc_lookup_prefers_exact_over_partial(tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "My Song (live).lrc").write_text("[00:01.00]Partial\n", encoding="utf-8")
    (folder / "Band - My Song.lrc").write_text("[00:01.00]Exact\n", encoding="utf-8")
    lyrics = find_local_lrc("My Song", "Band", [folder])
    assert lyrics is not None and lyrics.lines[0][1] == "Exact"


def test_local_lrc_lookup_handles_utf8_bom_and_utf16(tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Artist - Bom.lrc").write_bytes("[00:01.00]Bom line\n".encode("utf-8-sig"))
    (folder / "Artist - Wide.lrc").write_bytes("[00:01.00]Wide line\n".encode("utf-16"))
    bom = find_local_lrc("Bom", "Artist", [folder])
    wide = find_local_lrc("Wide", "Artist", [folder])
    assert bom is not None and bom.lines[0][1] == "Bom line"
    assert wide is not None and wide.lines[0][1] == "Wide line"


def test_local_lrc_lookup_returns_none_without_match(tmp_path):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    (folder / "Unrelated.lrc").write_text("[00:01.00]No\n", encoding="utf-8")
    assert find_local_lrc("Different Song", "Somebody", [folder]) is None
    assert find_local_lrc("Different Song", "Somebody", [tmp_path / "missing"]) is None


def _client(tmp_path: Path) -> LyricsClient:
    return LyricsClient(
        cache_dir=tmp_path / "cache",
        local_dir=tmp_path / "lyrics",
        overrides_dir=tmp_path / "overrides",
    )


def test_overrides_win_over_local_lrc(tmp_path):
    client = _client(tmp_path)
    (tmp_path / "lyrics").mkdir()
    (tmp_path / "lyrics" / "Artist - Song.lrc").write_text("[00:01.00]Local\n", encoding="utf-8")
    chosen = "[00:01.00]Chosen\n[00:03.00]Second\n"
    assert client.set_override("Song", "Artist", 100.0, chosen, "Pick") is not None

    # Fresh client instance reads the persisted override from disk.
    again = _client(tmp_path)
    lyrics = again.get("Song", "Artist", duration=100.0)
    assert lyrics is not None
    assert lyrics.lines[0][1] == "Chosen"
    assert lyrics.source == "Pick"

    again.clear_override("Song", "Artist", 100.0)
    assert _client(tmp_path).get("Song", "Artist", duration=100.0).lines[0][1] == "Local"


def test_set_override_rejects_untimed_text(tmp_path):
    client = _client(tmp_path)
    assert client.set_override("Song", "Artist", 10.0, "no timestamps") is None
    assert client.read_override("Song", "Artist", 10.0) is None


def test_get_uses_local_lrc_before_network(tmp_path, monkeypatch):
    client = _client(tmp_path)
    (tmp_path / "lyrics").mkdir()
    (tmp_path / "lyrics" / "Artist - Song.lrc").write_text("[00:01.00]Local\n", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise AssertionError("network must not be used for a local .lrc hit")

    monkeypatch.setattr(client, "_lookup", boom)
    lyrics = client.get("Song", "Artist", duration=50.0)
    assert lyrics is not None and lyrics.lines[0][1] == "Local"


def test_get_uses_extra_local_dirs(tmp_path, monkeypatch):
    client = _client(tmp_path)
    extra = tmp_path / "album-lrc"
    extra.mkdir()
    (extra / "Artist - Extra.lrc").write_text("[00:02.00]From extra\n", encoding="utf-8")
    monkeypatch.setattr(client, "_lookup", lambda *a, **k: None)
    lyrics = client.get("Extra", "Artist", duration=30.0, local_dirs=[extra])
    assert lyrics is not None and lyrics.lines[0][1] == "From extra"


def test_manual_search_includes_local_and_lrclib(tmp_path, monkeypatch):
    client = _client(tmp_path)
    (tmp_path / "lyrics").mkdir()
    (tmp_path / "lyrics" / "Band - Needle Song.lrc").write_text(
        "[00:01.00]Local result\n", encoding="utf-8"
    )
    remote = [
        {
            "id": 42,
            "trackName": "Needle Song",
            "artistName": "Band",
            "albumName": "Album",
            "duration": 200.5,
            "syncedLyrics": "[00:02.00]Remote result\n",
        },
        {"id": 43, "trackName": "No sync", "syncedLyrics": ""},
    ]

    def fake_request(kind: str, params: dict):
        assert kind == "search"
        return remote

    monkeypatch.setattr(client, "_request", fake_request)
    results = client.search("Needle Song", title="Needle Song", artist="Band")
    origins = [r.origin for r in results]
    assert origins == ["local", "lrclib"]
    assert results[0].filename == "Band - Needle Song.lrc"
    assert "Needle Song" in results[1].label
    assert results[1].to_lyrics() is not None
    assert results[1].to_lyrics().lines[0][1] == "Remote result"
    assert results[1].duration == pytest.approx(200.5)


def test_manual_search_without_hits_returns_empty(tmp_path, monkeypatch):
    client = _client(tmp_path)
    monkeypatch.setattr(client, "_request", lambda *_a, **_k: [])
    assert client.search("nothing here") == []


def test_candidate_to_lyrics_none_when_unsynced():
    cand = LyricsCandidate(origin="lrclib", id="1", title="T", artist="A", raw="[00:01.00]x", synced=False)
    assert cand.to_lyrics() is None


def test_lyrics_model_default_times():
    lyrics = Lyrics([(1.0, "a"), (2.0, "b")])
    assert lyrics.times == [1.0, 2.0]


def test_clean_artist_strips_youtube_channel_decorations():
    assert clean_artist("Daft Punk - Topic") == "Daft Punk"
    assert clean_artist("TaylorSwiftVEVO") == "TaylorSwift"
    assert clean_artist("Laufey - Official Artist Channel") == "Laufey"
    assert clean_artist("Adele") == "Adele"
    assert clean_artist("VEVO") == "VEVO"
    assert clean_artist("") == ""
    assert clean_title("Blinding Lights (Official Video) - Official Video") == "Blinding Lights"


def test_browser_channel_artist_lookup_retries_with_cleaned_artist(tmp_path, monkeypatch):
    client = _client(tmp_path)
    calls: list[tuple[str, dict]] = []
    hit = {
        "id": 7,
        "trackName": "Blinding Lights",
        "artistName": "The Weeknd",
        "duration": 200.0,
        "syncedLyrics": "[00:01.00]I been tryna call\n",
    }

    def fake_request(kind: str, params: dict):
        calls.append((kind, params))
        # Only the cleaned-artist search resolves the hit.
        if params.get("artist_name") == "The Weeknd":
            return [hit]
        return []

    monkeypatch.setattr(client, "_request", fake_request)
    lyrics = client.get("Blinding Lights", "The Weeknd - Topic", duration=200.0)
    assert lyrics is not None and lyrics.lines[0][1] == "I been tryna call"
    assert any(p.get("artist_name") == "The Weeknd" for _, p in calls)


def test_browser_channel_artist_falls_back_to_title_only_search(tmp_path, monkeypatch):
    client = _client(tmp_path)
    calls: list[tuple[str, dict]] = []
    hit = {
        "id": 9,
        "trackName": "From The Start",
        "artistName": "Laufey",
        "duration": 170.0,
        "syncedLyrics": "[00:02.00]Don't you dare\n",
    }

    def fake_request(kind: str, params: dict):
        calls.append((kind, params))
        # A channel uploader name ("Random Uploads") never matches; the
        # title-only search still finds the song and scores title+duration.
        if "artist_name" not in params and params.get("track_name") == "From The Start":
            return [hit]
        return []

    monkeypatch.setattr(client, "_request", fake_request)
    lyrics = client.get("From The Start", "Random Uploads", duration=170.0)
    assert lyrics is not None and lyrics.lines[0][1] == "Don't you dare"
    assert any(kind == "search" and "artist_name" not in p for kind, p in calls)
