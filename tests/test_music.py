from __future__ import annotations

from pathlib import Path

import pytest
import requests

import music
from music import (
    PREVIEW_SECONDS,
    SOURCE_LABELS,
    TrackResult,
    _parse_stem,
    _search_audius,
    _search_deezer,
    _search_itunes,
    default_music_folders,
    fetch_artwork_bytes,
    filter_local_tracks,
    local_lyrics_dir_for,
    resolve_stream_url,
    scan_local_library,
    search_online,
)


@pytest.fixture(autouse=True)
def isolated_artwork(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "ARTWORK_DIR", tmp_path / "artwork")
    music._ART_MEM.clear()


def test_track_result_key_and_label():
    t = TrackResult(source="audius", id="abc", title="Song", artist="Artist")
    assert t.key == "audius:abc"
    assert t.source_label == SOURCE_LABELS["audius"]
    assert music.youtube_search_url("Blinding Lights", "The Weeknd") == (
        "https://www.youtube.com/results?search_query=Blinding+Lights+The+Weeknd"
    )
    assert music.youtube_search_url("  Song  ", "") == "https://www.youtube.com/results?search_query=Song"
    assert music.youtube_search_url("A & B", "C/D") == "https://www.youtube.com/results?search_query=A+%26+B+C%2FD"
    assert TrackResult(source="weird", id="1", title="T", artist="A").source_label == "weird"


def test_parse_stem_variants():
    assert _parse_stem("Artist - Title") == ("Title", "Artist")
    assert _parse_stem("01 - Opening") == ("Opening", "")
    assert _parse_stem("01. Opening") == ("01. Opening", "")
    assert _parse_stem("My_Song_Name") == ("My Song Name", "")
    assert _parse_stem("A - B - C") == ("B - C", "A")


def test_search_audius_maps_and_filters(monkeypatch):
    payload = {
        "data": [
            {
                "id": "t1",
                "title": "Full Track",
                "user": {"name": "Indie"},
                "genre": "Electronic",
                "duration": 215.5,
                "artwork": {"480x480": "https://img/480.jpg"},
            },
            {"id": "t2", "title": "Hidden", "is_streamable": False},
            {"id": "", "title": "No id"},
            {"id": "t3", "title": "Artist field", "artist": "Fallback", "duration": 10},
            "not-a-dict",
        ]
    }
    monkeypatch.setattr(music, "_get_json", lambda url, params, timeout: payload)
    tracks = _search_audius("query", 10, 5.0)
    assert len(tracks) == 2
    first = tracks[0]
    assert first.source == "audius" and first.id == "t1"
    assert first.title == "Full Track" and first.artist == "Indie"
    assert first.album == "Electronic"
    assert first.duration == pytest.approx(215.5)
    assert first.stream_url == "https://api.audius.co/v1/tracks/t1/stream?app_name=SpotifyLyricsOverlay"
    assert first.artwork_url == "https://img/480.jpg"
    assert first.is_preview is False
    assert "/track/t1" in first.page_url
    assert tracks[1].artist == "Fallback"
    assert tracks[1].album == ""


def test_search_deezer_maps_previews_and_skips_missing(monkeypatch):
    payload = {
        "data": [
            {
                "id": 99,
                "title": "Preview Song",
                "preview": "https://cdn/preview.mp3",
                "artist": {"name": "Band"},
                "album": {"title": "Record", "cover_big": "https://img/big.jpg"},
                "link": "https://deezer.com/track/99",
            },
            {"id": 100, "title": "No preview"},
            {"id": 101, "preview": "x", "title": ""},
        ]
    }
    monkeypatch.setattr(music, "_get_json", lambda url, params, timeout: payload)
    tracks = _search_deezer("q", 10, 5.0)
    assert len(tracks) == 1
    t = tracks[0]
    assert t.source == "deezer" and t.id == "99"
    assert t.artist == "Band" and t.album == "Record"
    assert t.duration == PREVIEW_SECONDS and t.is_preview is True
    assert t.artwork_url == "https://img/big.jpg"
    assert t.page_url == "https://deezer.com/track/99"


def test_search_itunes_maps_and_upscales_artwork(monkeypatch):
    payload = {
        "results": [
            {
                "trackId": 7,
                "trackName": "Apple Song",
                "previewUrl": "https://apple/preview.m4a",
                "artistName": "Singer",
                "collectionName": "Album",
                "artworkUrl100": "https://img/100x100bb.jpg",
                "trackViewUrl": "https://music.apple.com/song/7",
            },
            {"trackId": 8, "trackName": "No Preview"},
        ]
    }
    monkeypatch.setattr(music, "_get_json", lambda *a, **k: payload)
    tracks = _search_itunes("q", 10, 5.0)
    assert len(tracks) == 1
    t = tracks[0]
    assert t.source == "itunes" and t.id == "7"
    assert t.artwork_url == "https://img/300x300bb.jpg"
    assert t.is_preview is True and t.duration == PREVIEW_SECONDS
    assert t.page_url == "https://music.apple.com/song/7"


def test_search_online_interleaves_and_reports_errors(monkeypatch):
    def fake_audius(query, limit, timeout):
        return [TrackResult("audius", f"a{i}", f"A{i}", "X") for i in range(3)]

    def fake_deezer(query, limit, timeout):
        return [TrackResult("deezer", f"d{i}", f"D{i}", "Y") for i in range(3)]

    def fake_itunes(query, limit, timeout):
        raise RuntimeError("itunes down")

    monkeypatch.setitem(music._SOURCE_FUNCS, "audius", fake_audius)
    monkeypatch.setitem(music._SOURCE_FUNCS, "deezer", fake_deezer)
    monkeypatch.setitem(music._SOURCE_FUNCS, "itunes", fake_itunes)

    tracks, errors = search_online("song", limit=10)
    ids = [t.id for t in tracks]
    assert ids == ["a0", "d0", "a1", "d1", "a2", "d2"]
    assert len(errors) == 1 and "itunes down" in errors[0]


def test_search_online_empty_or_unknown_sources(monkeypatch):
    def must_not_run(*_a):
        raise AssertionError("should not search")

    monkeypatch.setitem(music._SOURCE_FUNCS, "audius", must_not_run)
    assert search_online("   ") == ([], [])
    assert search_online("song", sources=("bogus",)) == ([], [])


def test_search_online_respects_source_filter(monkeypatch):
    monkeypatch.setitem(
        music._SOURCE_FUNCS,
        "deezer",
        lambda q, limit, timeout: [TrackResult("deezer", "d0", "D", "Y")],
    )
    tracks, errors = search_online("song", sources=("deezer",))
    assert [t.id for t in tracks] == ["d0"]
    assert errors == []


def test_resolve_stream_url_follows_redirect(monkeypatch):
    class Resp:
        status_code = 200
        url = "https://cdn.final/track.mp3"

        def close(self):
            self.closed = True

    monkeypatch.setattr(music.requests, "get", lambda *a, **k: Resp())
    t = TrackResult("audius", "1", "T", "A", stream_url="https://api.audius.co/v1/tracks/1/stream")
    assert resolve_stream_url(t) == "https://cdn.final/track.mp3"


def test_resolve_stream_url_falls_back_on_error(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(music.requests, "get", boom)
    t = TrackResult("audius", "1", "T", "A", stream_url="https://orig/stream")
    assert resolve_stream_url(t) == "https://orig/stream"


def test_resolve_stream_url_returns_original_for_direct_preview(monkeypatch):
    t = TrackResult("deezer", "1", "T", "A", stream_url="https://cdn/preview.mp3")
    # Direct CDN preview URLs are returned without a HEAD/GET probe.
    assert resolve_stream_url(t) == "https://cdn/preview.mp3"


def test_fetch_artwork_bytes_caches_memory_and_disk(monkeypatch):
    calls = []

    class Resp:
        ok = True
        content = b"image-bytes"

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        return Resp()

    monkeypatch.setattr(music.requests, "get", fake_get)
    url = "https://img/cover.jpg"
    assert fetch_artwork_bytes(url) == b"image-bytes"
    assert fetch_artwork_bytes(url) == b"image-bytes"
    assert calls == [url]
    files = list((music.ARTWORK_DIR).glob("*.img"))
    assert len(files) == 1 and files[0].read_bytes() == b"image-bytes"

    # New process (clear memory) reads the disk cache.
    music._ART_MEM.clear()
    assert fetch_artwork_bytes(url) == b"image-bytes"
    assert calls == [url]


@pytest.mark.parametrize("url", ["", "file:///c:/x.jpg", "ftp://x/y.jpg"])
def test_fetch_artwork_bytes_rejects_bad_urls(url):
    assert fetch_artwork_bytes(url) is None


def test_fetch_artwork_bytes_handles_failed_or_oversized(monkeypatch):
    class Fail:
        ok = False
        content = b""

    monkeypatch.setattr(music.requests, "get", lambda *a, **k: Fail())
    assert fetch_artwork_bytes("https://img/fail.jpg") is None

    class Huge:
        ok = True
        content = b"x" * (9 * 1024 * 1024)

    monkeypatch.setattr(music.requests, "get", lambda *a, **k: Huge())
    assert fetch_artwork_bytes("https://img/huge.jpg") is None

    def boom(*a, **k):
        raise requests.Timeout("slow")

    monkeypatch.setattr(music.requests, "get", boom)
    assert fetch_artwork_bytes("https://img/timeout.jpg") is None


def test_scan_local_library_falls_back_to_filename(tmp_path):
    folder = tmp_path / "Music"
    (folder / "Album").mkdir(parents=True)
    (folder / "Album" / "Band - Song One.mp3").write_bytes(b"")
    (folder / "02 - Interlude.flac").write_bytes(b"")
    (folder / "notes.txt").write_text("ignore", encoding="utf-8")
    (folder / ".hidden - skipped.mp3").write_bytes(b"")
    tracks = scan_local_library([folder])
    by_title = {t.title: t for t in tracks}
    assert set(by_title) == {"Song One", "Interlude"}
    assert by_title["Song One"].artist == "Band"
    assert by_title["Song One"].source == "local"
    assert by_title["Song One"].local_path.endswith("Band - Song One.mp3")
    assert by_title["Interlude"].artist == "Unknown artist"


def test_scan_local_library_respects_limit_and_missing_folders(tmp_path):
    folder = tmp_path / "M"
    folder.mkdir()
    for i in range(4):
        (folder / f"A - Track {i}.mp3").write_bytes(b"")
    assert len(scan_local_library([folder], limit=2)) == 2
    assert scan_local_library([tmp_path / "missing"]) == []
    assert scan_local_library("") == []


def test_scan_local_library_dedupes_overlapping_folders(tmp_path):
    folder = tmp_path / "M"
    (folder / "Sub").mkdir(parents=True)
    (folder / "Sub" / "A - Song.mp3").write_bytes(b"")
    tracks = scan_local_library([folder, folder / "Sub"])
    assert len(tracks) == 1


def test_filter_local_tracks_matches_all_tokens():
    tracks = [
        TrackResult("local", "1", "Blue Monday", "New Order", album="Substance"),
        TrackResult("local", "2", "Blue Sky", "Someone"),
    ]
    assert [t.id for t in filter_local_tracks(tracks, "blue")] == ["1", "2"]
    assert [t.id for t in filter_local_tracks(tracks, "new order monday")] == ["1"]
    assert filter_local_tracks(tracks, "   ") == tracks
    assert filter_local_tracks(tracks, "zzz") == []


def test_local_lyrics_dir_for():
    assert local_lyrics_dir_for("") is None
    assert local_lyrics_dir_for(r"C:\Music\Band - Song.mp3") == Path(r"C:\Music")


def test_default_music_folders_includes_existing_extra(tmp_path):
    extra = tmp_path / "MyMusic"
    extra.mkdir()
    folders = default_music_folders(str(extra))
    assert extra in folders
    assert all(f.is_dir() for f in folders)
    assert default_music_folders(str(tmp_path / "nope")) == default_music_folders("")
