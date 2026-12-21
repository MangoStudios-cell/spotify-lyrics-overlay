from __future__ import annotations

import json

import pytest

from presets import (
    LOOK_KEYS,
    LOOK_PREFIX,
    export_look,
    extract_look,
    import_look,
    load_look_file,
    look_to_file_text,
    sanitize_look,
)
import settings


def test_extract_look_only_includes_look_keys():
    data = dict(settings.DEFAULTS)
    data.update(
        x=123,
        y=456,
        offset_ms=250,
        per_app_offsets={"Spotify.exe": 100},
        local_music_folder="C:/Music",
        call_captions=True,
        call_speaker_names={"you": "Me"},
        shape="bar",
        theme="ocean",
        accent="violet",
        bg_opacity=0.7,
    )
    look = extract_look(data)
    assert look["shape"] == "bar"
    assert look["theme"] == "ocean"
    assert look["accent"] == "violet"
    assert look["bg_opacity"] == pytest.approx(0.7)
    for private in ("x", "y", "offset_ms", "per_app_offsets", "local_music_folder", "call_captions", "call_speaker_names"):
        assert private not in look


def test_export_import_roundtrip_and_prefix():
    data = dict(settings.DEFAULTS)
    data.update(
        shape="square",
        theme="custom",
        custom_bg="#112233",
        accent="rose",
        animation="karaoke",
        glow=False,
        aurora=True,
        font_family="Segoe UI",
        text_scale=1.15,
        line_spacing=0.95,
        bg_blur=8,
        bg_dim=0.3,
        bg_fit="contain",
        bg_focus_x=0.25,
        bg_focus_y=0.8,
        artwork_mode="card",
        auto_accent=True,
        audio_reactive=True,
        audio_sensitivity=1.5,
        slideshow_seconds=30,
        bar_width=700,
        bar_height=110,
    )
    code = export_look(data)
    assert code.startswith(LOOK_PREFIX)
    assert " " not in code
    assert len(code) < 1200
    decoded = import_look(code)
    expected = extract_look(data)
    assert decoded == expected
    assert decoded["custom_bg"] == "#112233"
    assert decoded["font_family"] == "Segoe UI"
    assert decoded["bg_blur"] == 8
    assert decoded["slideshow_seconds"] == 30


def test_v12_look_keys_are_subset_of_look_keys():
    for key in ("shape", "theme", "custom_bg", "accent", "bg_opacity", "animation", "glow", "aurora", "layer"):
        assert key in LOOK_KEYS


@pytest.mark.parametrize("bad", ["", "hello", "SLO2-abc", "SLO1-!!!not-base64!!!", "SLO1-eJw"])
def test_import_invalid_codes_raises_value_error(bad):
    with pytest.raises(ValueError):
        import_look(bad)


def test_import_accepts_whitespace_and_lowercase_prefix():
    code = export_look({"shape": "bar", "theme": "ocean"})
    wrapped = "  " + "\n".join(code[i : i + 24] for i in range(0, len(code), 24)) + "\n"
    assert import_look(wrapped)["shape"] == "bar"
    assert import_look(code.replace("SLO1-", "slo1-", 1))["shape"] == "bar"


def test_import_rejects_look_with_no_known_values():
    # Valid envelope but an empty object.
    import base64
    import zlib

    token = base64.urlsafe_b64encode(zlib.compress(b"{}")).decode().rstrip("=")
    with pytest.raises(ValueError):
        import_look(LOOK_PREFIX + token)


def test_sanitize_clamps_and_drops_unknown_or_bad_values():
    raw = {
        "shape": "triangle",
        "theme": "neon-unknown",
        "custom_bg": "red",
        "accent": "sky",
        "bg_opacity": 9.0,
        "text_scale": 99,
        "line_spacing": 0.01,
        "bg_blur": 500,
        "bg_dim": -4,
        "bg_fit": "tile",
        "bg_focus_x": 2.0,
        "artwork_mode": "giant",
        "slideshow_seconds": 999999,
        "bar_width": 5,
        "bar_height": "abc",
        "audio_sensitivity": 0.01,
        "glow": "off",
        "aurora": "yes",
        "unknown": 1,
    }
    look = sanitize_look(raw)
    assert "shape" not in look
    assert "theme" not in look
    assert "custom_bg" not in look
    assert "bg_fit" not in look
    assert "artwork_mode" not in look
    assert "bar_height" not in look
    assert "unknown" not in look
    assert look["bg_opacity"] == pytest.approx(0.98)
    assert look["text_scale"] == pytest.approx(1.4)
    assert look["line_spacing"] == pytest.approx(0.85)
    assert look["bg_blur"] == 16
    assert look["bg_dim"] == pytest.approx(0.0)
    assert look["bg_focus_x"] == pytest.approx(1.0)
    assert look["slideshow_seconds"] == 3600
    assert look["bar_width"] == 320
    assert look["audio_sensitivity"] == pytest.approx(0.25)
    assert look["glow"] is False
    assert look["aurora"] is True


def test_hex_color_validation():
    assert sanitize_look({"custom_bg": " #AABBCC "})["custom_bg"] == "#aabbcc"
    assert "custom_bg" not in sanitize_look({"custom_bg": "#GGGGGG"})
    assert "custom_bg" not in sanitize_look({"custom_bg": "aabbcc"})


def test_look_file_text_roundtrip(tmp_path):
    data = {"shape": "bar", "theme": "ocean", "accent": "violet"}
    path = tmp_path / "my.slo"
    path.write_text(look_to_file_text(data), encoding="utf-8")
    loaded = load_look_file(path)
    assert loaded == extract_look(data)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["format"] == "slo-look"
    assert import_look(raw["code"]) == loaded


def test_load_look_file_plain_code_and_plain_look_json(tmp_path):
    code = export_look({"shape": "bar", "theme": "ocean"})
    code_file = tmp_path / "code.txt"
    code_file.write_text(code, encoding="utf-8")
    assert load_look_file(code_file)["shape"] == "bar"

    plain = tmp_path / "look.json"
    plain.write_text(json.dumps(extract_look({"shape": "bar", "accent": "violet"})), encoding="utf-8")
    loaded = load_look_file(plain)
    assert loaded["shape"] == "bar"
    assert loaded["accent"] == "violet"


def test_load_look_file_missing_raises_value_error(tmp_path):
    with pytest.raises(ValueError):
        load_look_file(tmp_path / "missing.slo")
