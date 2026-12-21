"""Small JSON settings/cache store in %LOCALAPPDATA%\\SpotifyLyricsOverlay."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

APP_NAME = "SpotifyLyricsOverlay"
DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME
SETTINGS_PATH = DATA_DIR / "settings.json"
CACHE_DIR = DATA_DIR / "lyrics-cache"
# "Picture folder": the overlay watches this folder, so dragging an image
# into it (Explorer/starter) immediately applies that image as the background.
PICTURES_DIR = DATA_DIR / "pictures"
# Local .lrc files: any "Artist - Title.lrc" or "Title.lrc" dropped in here
# is used before LRCLIB is asked (works offline and for rare/local tracks).
LOCAL_LYRICS_DIR = DATA_DIR / "lyrics"
# Downloaded album art (SMTC thumbnails, music search covers) cached by track.
ARTWORK_DIR = DATA_DIR / "artwork"
# Machine-translation cache for the optional second lyric line.
TRANSLATION_DIR = DATA_DIR / "translations"
# User-exported/shared look files.
LOOKS_DIR = DATA_DIR / "looks"
# Optional speech-to-text models for call captions (downloaded on first use).
MODELS_DIR = DATA_DIR / "models"
# Saved manual lyric picks per track (chosen in Find lyrics…).
OVERRIDES_DIR = DATA_DIR / "lyric-overrides"

DEFAULTS = {
    "x": None,
    "y": None,
    # Unlocked on first launch so the card can be seen, dragged and
    # right-clicked. Press Ctrl+Shift+L once happy to make it click-through.
    "locked": False,
    "shape": "square",
    "theme": "midnight",
    "custom_bg": None,
    "accent": "sky",
    "bg_opacity": 0.58,
    "animation": "karaoke",
    "show_progress": True,
    "show_title": True,
    "offset_ms": 0,
    # Watch every Windows media session (Spotify, Apple Music, SoundCloud /
    # YouTube Music in a browser, ...), not just Spotify. On by default.
    "any_media_app": True,
    "settings_version": 3,
    "bar_width": None,
    "bar_height": None,
    "square_width": None,
    "square_height": None,
    "custom_image": None,
    "glow": True,
    "aurora": False,
    "layer": "topmost",
    # v1.3 typography + background polish
    "font_family": "",
    "text_scale": 1.0,
    "line_spacing": 1.0,
    "bg_blur": 0,
    "bg_dim": 0.0,
    "bg_fit": "cover",
    "bg_focus_x": 0.5,
    "bg_focus_y": 0.5,
    "slideshow_seconds": 0,
    # v1.3 album art + automatic accent
    "artwork_mode": "off",
    "auto_accent": False,
    # v1.3 dual-language lyrics (empty = off)
    "translation_lang": "",
    # v1.3 per-source-app lyric timing offsets: {"app_id": ms}
    "per_app_offsets": {},
    # v1.3 behaviour
    "hide_fullscreen": False,
    "audio_reactive": False,
    "audio_sensitivity": 1.0,
    "local_music_folder": "",
    "update_check": True,
    # v1.3 call captions ("Discord presence"): live subtitles for a voice call
    # using loopback audio for other people + your microphone as "You".
    "call_captions": False,
    "captions_model": "tiny.en",
    "captions_mic": "",
    "call_speaker_names": {},
}


def load() -> dict:
    data = json.loads(json.dumps(DEFAULTS))  # deep copy (dict defaults stay per-instance)
    try:
        # utf-8-sig tolerates a BOM (Notepad / PowerShell Set-Content) without
        # discarding the user's settings as unreadable JSON.
        raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return data
    except (OSError, ValueError) as exc:
        print(f"[settings] could not read {SETTINGS_PATH}: {exc}")
        return data
    if isinstance(raw, dict):
        for key in DEFAULTS:
            if key in raw:
                data[key] = raw[key]
        changed = False
        # v1 settings only knew Spotify; upgrade existing installs once to
        # multi-app mode so SoundCloud, Apple Music, browsers etc. work
        # without hunting for the toggle.
        if int(raw.get("settings_version") or 1) < 2:
            data["any_media_app"] = True
            data["settings_version"] = 2
            changed = True
        if int(raw.get("settings_version") or 1) < 3:
            # v3 adds typography, artwork, translation, audio-reactive, etc.
            # All new defaults are opt-in; existing look stays exactly as-is.
            data["settings_version"] = 3
            changed = True
        if not isinstance(data.get("per_app_offsets"), dict):
            data["per_app_offsets"] = {}
        if not isinstance(data.get("call_speaker_names"), dict):
            data["call_speaker_names"] = {}
        if changed:
            save(data)  # persist the upgrade so a later opt-out sticks
    return data


def save(data: dict) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DATA_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({k: data.get(k) for k in DEFAULTS}, fh, indent=2)
        os.replace(tmp, SETTINGS_PATH)
    except OSError as exc:
        print(f"[settings] could not save {SETTINGS_PATH}: {exc}")
