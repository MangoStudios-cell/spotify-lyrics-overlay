from __future__ import annotations

import json

import settings


def test_defaults_include_v13_keys():
    for key in (
        "any_media_app",
        "artwork_mode",
        "auto_accent",
        "bg_blur",
        "bg_dim",
        "bg_fit",
        "bg_focus_x",
        "bg_focus_y",
        "font_family",
        "text_scale",
        "line_spacing",
        "translation_lang",
        "per_app_offsets",
        "call_captions",
        "captions_model",
        "captions_mic",
        "call_speaker_names",
        "audio_reactive",
        "update_check",
        "local_music_folder",
        "slideshow_seconds",
        "hide_fullscreen",
    ):
        assert key in settings.DEFAULTS
    assert settings.DEFAULTS["any_media_app"] is True
    assert settings.DEFAULTS["settings_version"] == 3
    assert settings.DEFAULTS["call_captions"] is False


def test_load_missing_file_returns_independent_defaults(data_dir):
    first = settings.load()
    first["per_app_offsets"]["x"] = 100
    second = settings.load()
    assert second["per_app_offsets"] == {}


def test_v1_settings_upgrade_to_v3_enables_all_media(data_dir):
    settings.SETTINGS_PATH.write_text(
        json.dumps({"shape": "bar", "locked": True, "theme": "ocean"}), encoding="utf-8"
    )
    loaded = settings.load()
    assert loaded["settings_version"] == 3
    assert loaded["any_media_app"] is True
    assert loaded["shape"] == "bar"
    assert loaded["locked"] is True
    # Upgrade persists so an explicit later opt-out sticks.
    stored = json.loads(settings.SETTINGS_PATH.read_text(encoding="utf-8"))
    assert stored["settings_version"] == 3


def test_v2_explicit_spotify_only_is_preserved(data_dir):
    settings.SETTINGS_PATH.write_text(
        json.dumps({"settings_version": 2, "any_media_app": False}), encoding="utf-8"
    )
    loaded = settings.load()
    assert loaded["settings_version"] == 3
    assert loaded["any_media_app"] is False


def test_settings_with_bom_still_load(data_dir):
    settings.SETTINGS_PATH.write_bytes(
        b"\xef\xbb\xbf" + json.dumps({"theme": "ocean", "settings_version": 3}).encode("utf-8")
    )
    loaded = settings.load()
    assert loaded["theme"] == "ocean"


def test_corrupt_json_falls_back_to_defaults(data_dir):
    settings.SETTINGS_PATH.write_text("{not json", encoding="utf-8")
    loaded = settings.load()
    assert loaded["shape"] == settings.DEFAULTS["shape"]


def test_malformed_collection_settings_are_repaired(data_dir):
    settings.SETTINGS_PATH.write_text(
        json.dumps(
            {"settings_version": 3, "per_app_offsets": [1, 2], "call_speaker_names": "nope"}
        ),
        encoding="utf-8",
    )
    loaded = settings.load()
    assert loaded["per_app_offsets"] == {}
    assert loaded["call_speaker_names"] == {}


def test_save_roundtrip_only_known_keys(data_dir):
    data = dict(settings.DEFAULTS)
    data["shape"] = "bar"
    data["per_app_offsets"] = {"Spotify.exe": 200}
    data["unknown_extra"] = "ignored"
    settings.save(data)
    stored = json.loads(settings.SETTINGS_PATH.read_text(encoding="utf-8"))
    assert stored["shape"] == "bar"
    assert stored["per_app_offsets"] == {"Spotify.exe": 200}
    assert "unknown_extra" not in stored
    assert settings.load()["per_app_offsets"] == {"Spotify.exe": 200}
