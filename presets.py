"""Shareable looks ("theme presets") as short codes or .slo files.

A look captures everything that affects how the widget looks (shape, theme,
accent, animation, effects, typography, background polish, album-art mode and
size), never personal data such as position, offsets or folders.

    SLO1-<base64url(zlib(compact json))>

Import validates every field so a bad or hand-edited code can never break the
app or write arbitrary settings.
"""

from __future__ import annotations

import base64
import json
import zlib
from pathlib import Path

from overlay import ACCENTS, ANIMATIONS, LAYERS, SHAPES, THEMES

LOOK_PREFIX = "SLO1-"
LOOK_FILE_FORMAT = "slo-look"

LOOK_KEYS = (
    "shape",
    "theme",
    "custom_bg",
    "accent",
    "bg_opacity",
    "animation",
    "show_progress",
    "show_title",
    "glow",
    "aurora",
    "layer",
    "font_family",
    "text_scale",
    "line_spacing",
    "bg_blur",
    "bg_dim",
    "bg_fit",
    "bg_focus_x",
    "bg_focus_y",
    "artwork_mode",
    "auto_accent",
    "audio_reactive",
    "audio_sensitivity",
    "slideshow_seconds",
    "bar_width",
    "bar_height",
    "square_width",
    "square_height",
)

ARTWORK_MODES = ("off", "card", "header", "background")
BG_FITS = ("cover", "contain", "stretch")
DEFAULT_FONT = "Arial"


def extract_look(settings: dict) -> dict:
    """Pick only the look-related keys from a settings dict."""
    look: dict = {}
    for key in LOOK_KEYS:
        if key in settings and settings[key] is not None:
            look[key] = settings[key]
    return sanitize_look(look)


def _number(value, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(low, min(high, number))


def _int_or_none(value, low: int, high: int):
    if value is None:
        return None
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(low, min(high, number))


def _bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def _hex_or_none(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
        except ValueError:
            return None
        return text.lower()
    return None


def sanitize_look(raw: dict) -> dict:
    """Validate + normalize a look dict; unknown keys are dropped."""
    if not isinstance(raw, dict):
        raise ValueError("A look must be a JSON object.")
    look: dict = {}
    if "shape" in raw and raw["shape"] in SHAPES:
        look["shape"] = raw["shape"]
    if "theme" in raw:
        theme = raw["theme"]
        if theme in THEMES or theme in ("custom", "picture"):
            look["theme"] = theme
    if "custom_bg" in raw:
        hex_color = _hex_or_none(raw["custom_bg"])
        if hex_color:
            look["custom_bg"] = hex_color
    if "accent" in raw and raw["accent"] in ACCENTS:
        look["accent"] = raw["accent"]
    if "bg_opacity" in raw:
        look["bg_opacity"] = round(_number(raw["bg_opacity"], 0.15, 0.98, 0.58), 3)
    if "animation" in raw and raw["animation"] in ANIMATIONS:
        look["animation"] = raw["animation"]
    if "show_progress" in raw:
        look["show_progress"] = _bool(raw["show_progress"], True)
    if "show_title" in raw:
        look["show_title"] = _bool(raw["show_title"], True)
    if "glow" in raw:
        look["glow"] = _bool(raw["glow"], True)
    if "aurora" in raw:
        look["aurora"] = _bool(raw["aurora"], False)
    if "layer" in raw and raw["layer"] in LAYERS:
        look["layer"] = raw["layer"]
    if "font_family" in raw:
        family = raw["font_family"]
        if isinstance(family, str):
            family = " ".join(family.split())[:64]
            look["font_family"] = family
    if "text_scale" in raw:
        look["text_scale"] = round(_number(raw["text_scale"], 0.8, 1.4, 1.0), 3)
    if "line_spacing" in raw:
        look["line_spacing"] = round(_number(raw["line_spacing"], 0.85, 1.35, 1.0), 3)
    if "bg_blur" in raw:
        look["bg_blur"] = int(round(_number(raw["bg_blur"], 0, 16, 0)))
    if "bg_dim" in raw:
        look["bg_dim"] = round(_number(raw["bg_dim"], 0, 0.75, 0.0), 3)
    if "bg_fit" in raw and raw["bg_fit"] in BG_FITS:
        look["bg_fit"] = raw["bg_fit"]
    if "bg_focus_x" in raw:
        look["bg_focus_x"] = round(_number(raw["bg_focus_x"], 0.0, 1.0, 0.5), 3)
    if "bg_focus_y" in raw:
        look["bg_focus_y"] = round(_number(raw["bg_focus_y"], 0.0, 1.0, 0.5), 3)
    if "artwork_mode" in raw and raw["artwork_mode"] in ARTWORK_MODES:
        look["artwork_mode"] = raw["artwork_mode"]
    if "auto_accent" in raw:
        look["auto_accent"] = _bool(raw["auto_accent"], False)
    if "audio_reactive" in raw:
        look["audio_reactive"] = _bool(raw["audio_reactive"], False)
    if "audio_sensitivity" in raw:
        look["audio_sensitivity"] = round(_number(raw["audio_sensitivity"], 0.25, 3.0, 1.0), 3)
    if "slideshow_seconds" in raw:
        look["slideshow_seconds"] = int(round(_number(raw["slideshow_seconds"], 0, 3600, 0)))
    for key, low, high in (
        ("bar_width", 320, 920),
        ("bar_height", 64, 150),
        ("square_width", 240, 640),
        ("square_height", 240, 640),
    ):
        if key in raw:
            value = _int_or_none(raw[key], low, high)
            if value is not None:
                look[key] = value
    return look


def export_look(settings: dict) -> str:
    """Encode a settings dict as a short shareable code."""
    payload = json.dumps(extract_look(settings), separators=(",", ":"), sort_keys=True)
    packed = zlib.compress(payload.encode("utf-8"), 9)
    token = base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")
    return LOOK_PREFIX + token


def import_look(code: str) -> dict:
    """Decode + validate a shareable look code. Raises ValueError."""
    if not isinstance(code, str):
        raise ValueError("Paste a look code that starts with SLO1-.")
    text = "".join(code.split())
    if not text:
        raise ValueError("Paste a look code that starts with SLO1-.")
    if not text.upper().startswith(LOOK_PREFIX):
        raise ValueError("That is not a Spotify Lyrics Overlay look code (expected SLO1-...).")
    token = text[len(LOOK_PREFIX):]
    if len(token) > 8192:
        raise ValueError("That look code is too long.")
    padding = "=" * (-len(token) % 4)
    try:
        packed = base64.urlsafe_b64decode(token + padding)
        payload = zlib.decompress(packed).decode("utf-8")
        raw = json.loads(payload)
    except Exception as exc:  # noqa: BLE001 - any decode error means invalid code
        raise ValueError("That look code is damaged or incomplete.") from exc
    look = sanitize_look(raw)
    if not look:
        raise ValueError("That look code does not contain any design settings.")
    return look


def look_to_file_text(settings: dict) -> str:
    return json.dumps(
        {
            "format": LOOK_FILE_FORMAT,
            "version": 1,
            "look": extract_look(settings),
            "code": export_look(settings),
        },
        indent=2,
    )


def load_look_file(path: str | Path) -> dict:
    """Read a .slo/.json look file; falls back to a code pasted inside it."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValueError(f"Could not read the look file: {exc}") from exc
    try:
        raw = json.loads(text)
    except ValueError:
        raw = None
    if isinstance(raw, dict):
        if isinstance(raw.get("look"), dict):
            return sanitize_look(raw["look"])
        if isinstance(raw.get("code"), str):
            return import_look(raw["code"])
        return sanitize_look(raw)
    # Plain text file containing just the SLO1-... code
    return import_look(text)
