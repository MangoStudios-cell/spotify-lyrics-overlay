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
    "settings_version": 2,
    "bar_width": None,
    "bar_height": None,
    "square_width": None,
    "square_height": None,
    "custom_image": None,
    "glow": True,
    "aurora": False,
    "layer": "topmost",
}


def load() -> dict:
    data = dict(DEFAULTS)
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
        # v1 settings only knew Spotify; upgrade existing installs once to
        # multi-app mode so SoundCloud, Apple Music, browsers etc. work
        # without hunting for the toggle.
        if int(raw.get("settings_version") or 1) < 2:
            data["any_media_app"] = True
            data["settings_version"] = 2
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
