"""Frameless, always-on-top, click-through lyric widget.

Two shapes:
  * square - 300x300 rounded now-playing card (default)
  * bar    - 460x76 rounded strip

Design (shape, theme, accent, animation, opacity, progress/header toggles)
can be changed live from the right-click menu or the tray menu.
"""

from __future__ import annotations

import ctypes
import math
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from artwork import dominant_color

SHAPES = {
    "bar": {"label": "Bar (wide strip)", "size": (460, 76), "radius": 16},
    "square": {"label": "Square (rounded card)", "size": (300, 300), "radius": 34},
}

# Free-resize limits per shape: ((min_w, min_h), (max_w, max_h))
SIZE_RANGES = {
    "bar": ((320, 64), (920, 150)),
    "square": ((240, 240), (640, 640)),
}
RESIZE_HANDLE = 20  # px from the bottom-right corner that starts a resize

# Z-order "layer" modes (see Design/Layer menu). There is no band above
# topmost; aggressive simply re-asserts more often and on focus/track events.
LAYERS = {
    "normal": "Normal (other windows can cover)",
    "topmost": "Always on top",
    "aggressive": "Always on top (aggressive)",
}
DEFAULT_PICTURE = Path(__file__).resolve().parent / "assets" / "meadow.png"

# id: (label, top gradient color, bottom gradient color)
THEMES = {
    "midnight": ("Midnight", (9, 10, 13), (24, 25, 31)),
    "graphite": ("Graphite", (26, 27, 32), (46, 48, 56)),
    "forest": ("Spotify Green", (6, 20, 13), (12, 42, 25)),
    "ocean": ("Ocean", (5, 18, 28), (12, 40, 62)),
    "plum": ("Plum", (22, 10, 28), (46, 19, 54)),
    "ember": ("Ember", (28, 14, 8), (58, 27, 12)),
    "meadow": ("Meadow (grass)", (7, 24, 10), (22, 54, 20)),
}

# id: (label, rgb)
ACCENTS = {
    "sky": ("Sky", (143, 208, 255)),
    "green": ("Spotify Green", (30, 215, 96)),
    "pink": ("Pink", (255, 126, 182)),
    "amber": ("Amber", (255, 198, 109)),
    "violet": ("Violet", (181, 156, 255)),
    "white": ("White", (255, 255, 255)),
}

ANIMATIONS = {
    "karaoke": "Karaoke (live word fill)",
    "signature": "Slide + shimmer",
    "fade": "Fade",
    "off": "Off (instant)",
}

MARGIN = 24
SIGNATURE_SECONDS = 0.50
KARAOKE_SECONDS = 0.62
KARAOKE_DONE_SECONDS = 0.48
LINE_FADE_SECONDS = 0.24
VIS_FADE_SECONDS = 0.20
NEXT_ALPHA = 0.55

# Frame cadence. One PreciseTimer drives every continuous motion (karaoke
# sweep, line changes, aurora, equalizer, audio reactivity), so repaints land on
# a single regular beat instead of two timers drifting against each other. A
# CoarseTimer 50 ms interval rounds up to the 15.6 ms Windows tick (62.5 ms,
# i.e. 16 fps), which made the sweep look visibly stepped.
FRAME_MS = 33
FADE_FRAME_MS = 16
# Slow ambient motion only (aurora drift, square equalizer bars) does not need
# 30 fps; it shares the same timer at a lower rate instead of starting a second.
AMBIENT_FRAME_MS = 66

# bar layout
BAR_PAD_X = 18.0
BAR_ROW0_CY = 23.0
BAR_ROW1_CY = 45.0
BAR_CUR_PX = 16
BAR_NEXT_PX = 13

# square layout
SQ_PAD = 22.0
SQ_CUR_PX = 22
SQ_NEXT_PX = 14
SQ_CUR_LINE_H = 29.0
SQ_NEXT_LINE_H = 19.0
SQ_GAP = 12.0
SQ_HEADER_CY = 33.0

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
WS_EX_TOPMOST = 0x00000008
DWMWA_CLOAKED = 14
QUNS_RUNNING_D3D_FULL_SCREEN = 3

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.GetWindowLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int)
_user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t)
_user32.SetWindowPos.restype = ctypes.c_bool
_user32.SetWindowPos.argtypes = (
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_uint,
)
_user32.GetForegroundWindow.restype = ctypes.c_void_p
_user32.GetForegroundWindow.argtypes = ()
_user32.IsIconic.restype = ctypes.c_bool
_user32.IsIconic.argtypes = (ctypes.c_void_p,)
_user32.IsWindowVisible.restype = ctypes.c_bool
_user32.IsWindowVisible.argtypes = (ctypes.c_void_p,)

_dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
_dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
_dwmapi.DwmGetWindowAttribute.argtypes = (
    ctypes.c_void_p,
    ctypes.c_uint,
    ctypes.c_void_p,
    ctypes.c_uint,
)

_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_shell32.SHQueryUserNotificationState.restype = ctypes.c_long
_shell32.SHQueryUserNotificationState.argtypes = (ctypes.POINTER(ctypes.c_int),)


def foreground_hwnd() -> int:
    try:
        return int(_user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _clamp01(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


def _clamp_range(value, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    if number != number:  # NaN
        return float(default)
    return max(float(low), min(float(high), number))


def _ease_out_cubic(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def _ease_out_back(t: float, overshoot: float = 1.4) -> float:
    t -= 1.0
    return 1.0 + (overshoot + 1.0) * t ** 3 + overshoot * t ** 2


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return tuple(int(round(x + (y - x) * amount)) for x, y in zip(a, b))


def _parse_hex(value: str | None) -> tuple[int, int, int] | None:
    if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
        return None
    try:
        return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))
    except ValueError:
        return None


def _blur_image(image: QImage, radius: int) -> QImage:
    """Fast approximate Gaussian blur (downscale + smooth upscale, twice).

    Good enough for a soft-focus background, keeps the source cached and costs
    a fraction of a real convolution per resize.
    """
    if radius <= 0 or image.isNull():
        return image
    w, h = image.width(), image.height()
    factor = max(2.0, 1.0 + radius * 0.9)
    small_w = max(1, int(round(w / factor)))
    small_h = max(1, int(round(h / factor)))
    small = image.scaled(
        small_w, small_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    if radius >= 6:
        small = small.scaled(
            max(1, small_w // 2), max(1, small_h // 2),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
    return small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


class Overlay(QWidget):
    lock_changed = Signal(bool)
    moved = Signal(int, int)
    resized = Signal(int, int)
    menu_requested = Signal(QPoint)

    def __init__(self, settings: dict):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("Spotify Lyrics Overlay")

        self._settings = settings
        self._locked = bool(settings.get("locked", False))
        self._shape = settings.get("shape") if settings.get("shape") in SHAPES else "square"
        self._theme_id = settings.get("theme") if isinstance(settings.get("theme"), str) else "midnight"
        self._custom_bg = settings.get("custom_bg")
        self._accent_id = settings.get("accent") if settings.get("accent") in ACCENTS else "sky"
        self._animation = settings.get("animation") if settings.get("animation") in ANIMATIONS else "signature"
        self._show_progress = bool(settings.get("show_progress", True))
        self._show_title = bool(settings.get("show_title", True))
        self._bg_opacity = float(settings.get("bg_opacity") or 0.58)
        self._custom_image = settings.get("custom_image") if isinstance(settings.get("custom_image"), str) else None
        self._glow = bool(settings.get("glow", True))
        self._aurora = bool(settings.get("aurora", False))
        self._layer = settings.get("layer") if settings.get("layer") in LAYERS else "topmost"
        self._bg_pixmap: QPixmap | None = None
        self._bg_pixmap_key: tuple | None = None
        self._bg_source_image: QImage | None = None
        self._bg_source_key: tuple | None = None

        # v1.3: typography, background polish, album art, auto accent,
        # translation line and audio-reactive levels.
        self._font_family = str(settings.get("font_family") or "").strip()
        self._text_scale = _clamp_range(settings.get("text_scale"), 0.8, 1.4, 1.0)
        self._line_spacing = _clamp_range(settings.get("line_spacing"), 0.85, 1.35, 1.0)
        self._bg_blur = int(round(_clamp_range(settings.get("bg_blur"), 0, 16, 0)))
        self._bg_dim = _clamp_range(settings.get("bg_dim"), 0.0, 0.75, 0.0)
        self._bg_fit = settings.get("bg_fit") if settings.get("bg_fit") in ("cover", "contain", "stretch") else "cover"
        self._bg_focus_x = _clamp_range(settings.get("bg_focus_x"), 0.0, 1.0, 0.5)
        self._bg_focus_y = _clamp_range(settings.get("bg_focus_y"), 0.0, 1.0, 0.5)
        self._artwork_mode = (
            settings.get("artwork_mode")
            if settings.get("artwork_mode") in ("off", "card", "header", "background")
            else "off"
        )
        self._artwork_image: QImage | None = None
        self._artwork_origin: QImage | None = None
        self._artwork_key: str = ""
        self._artwork_bg_cache: QPixmap | None = None
        self._artwork_bg_key: tuple | None = None
        self._thumb_cache: dict[tuple, QPixmap] = {}
        self._auto_accent = bool(settings.get("auto_accent", False))
        self._auto_accent_rgb: tuple[int, int, int] | None = None
        self._audio_reactive = bool(settings.get("audio_reactive", False))
        self._audio_sensitivity = _clamp_range(settings.get("audio_sensitivity"), 0.25, 3.0, 1.0)
        self._audio_level = 0.0
        self._audio_bass = 0.0
        self._audio_pulse = 0.0
        self._trans_cur = ""
        self._trans_next = ""
        self._prev_trans = ""
        # True while showing live call captions (plain, no lyric animation).
        self._caption_mode = False

        (min_w, min_h), (max_w, max_h) = SIZE_RANGES[self._shape]
        self.setMinimumSize(min_w, min_h)
        self.setMaximumSize(max_w, max_h)
        base_w, base_h = SHAPES[self._shape]["size"]
        width, height = base_w, base_h
        saved_w = settings.get(f"{self._shape}_width")
        saved_h = settings.get(f"{self._shape}_height")
        if isinstance(saved_w, int) and isinstance(saved_h, int):
            width = min(max_w, max(min_w, saved_w))
            height = min(max_h, max(min_h, saved_h))
        self.resize(width, height)

        # lyric state
        self._cur_text = ""
        self._next_text = ""
        self._prev_text = ""
        self._track_title = ""
        self._track_artist = ""
        self._placeholder: tuple[str, str, str] | None = None
        self._placeholder_active = False
        self._playing = False
        self._progress = 0.0
        self._progress_px = -1

        # animation state
        self._anim_start: float | None = None
        self._vis_alpha = 0.0
        self._vis_from = 0.0
        self._vis_to = 0.0
        self._vis_start: float | None = None
        # Karaoke fill: target fraction of the line that is sung (from the
        # controller, synced to real playback position) and the smoothed
        # fraction actually painted (eased at display rate in _tick).
        self._line_progress = 0.0
        self._line_shown = 0.0
        self._karaoke_last = time.monotonic()
        # Timestamp when the karaoke fill settled on a finished line, so the
        # paint code can run a short completion shimmer instead of freezing.
        self._line_done_at: float | None = None

        self._drag_origin: QPoint | None = None
        self._resize_origin: QPoint | None = None
        self._resize_start_size: tuple[int, int] | None = None
        self._fonts: dict[tuple[int, QFont.Weight], QFont] = {}
        # Paint caches: wrapping and text shaping are the expensive parts of a
        # frame, so the static card background and shaped lyric layers are
        # reused instead of being re-rendered at animation frame rate.
        self._wrap_cache: dict[tuple, list[str]] = {}
        self._elide_cache: dict[tuple, str] = {}
        self._karaoke_cache: dict[tuple, tuple[QPixmap, QPixmap, float, float]] = {}
        self._chrome_pixmap: QPixmap | None = None
        self._chrome_key: tuple | None = None
        self._picture_stat: tuple[str, float, float] | None = None

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

        self._fx_phase = 0.0
        self._fx_last_tick: float | None = None

        self._restore_position()
        self.setCursor(Qt.CursorShape.ArrowCursor if self._locked else Qt.CursorShape.OpenHandCursor)

        # Create the native window up front so hotkeys and extended styles can
        # attach before the first show().
        int(self.winId())
        self._apply_ex_styles()

    # -- properties -------------------------------------------------------

    def shape_id(self) -> str:
        # (not "shape": QWidget already defines shape() -> QRegion)
        return self._shape

    def animation(self) -> str:
        return self._animation

    def theme_id(self) -> str:
        return self._theme_id

    def custom_bg(self) -> str | None:
        return self._custom_bg

    def accent_id(self) -> str:
        return self._accent_id

    def is_locked(self) -> bool:
        return self._locked

    def layer_mode(self) -> str:
        return self._layer

    def show_progress_enabled(self) -> bool:
        return self._show_progress

    def show_title_enabled(self) -> bool:
        return self._show_title

    def bg_opacity(self) -> float:
        return self._bg_opacity

    def custom_image(self) -> str | None:
        return self._custom_image

    def glow_enabled(self) -> bool:
        return self._glow

    def aurora_enabled(self) -> bool:
        return self._aurora

    def size_scale(self) -> float:
        base_w, _ = SHAPES[self._shape]["size"]
        return self.width() / float(base_w) if base_w else 1.0

    # -- content API ------------------------------------------------------

    def set_content(self, current: str, upcoming: str, animate: bool = True) -> None:
        self._placeholder_active = False
        self._caption_mode = False
        current = " ".join((current or "").split())
        upcoming = " ".join((upcoming or "").split())
        if current == self._cur_text and upcoming == self._next_text:
            return
        changed = current != self._cur_text
        self._next_text = upcoming
        if changed:
            # New line: the karaoke fill restarts from the line's first word.
            self._line_progress = 0.0
            self._line_shown = 0.0
            self._karaoke_last = time.monotonic()
            self._line_done_at = None
        if changed and animate and self._cur_text and self.isVisible() and self._animation != "off":
            self._prev_text = self._cur_text
            self._cur_text = current
            self._anim_start = time.monotonic()
            self._kick_timer(FRAME_MS)
        else:
            self._prev_text = ""
            self._cur_text = current
            self._anim_start = None
            if changed and animate and self.isVisible() and self._animation == "karaoke":
                # First lyric line (no previous text to slide out): karaoke
                # still gets its spring-rise entrance.
                self._anim_start = time.monotonic()
                self._kick_timer(FRAME_MS)
            self.update()

    def set_line_progress(self, progress: float) -> None:
        """Karaoke sync: fraction (0..1) of the current line already sung.

        Sent from the controller on every position tick; cheap no-op unless
        the Karaoke animation is selected and the value actually moved.
        """
        p = _clamp01(progress)
        if self._caption_mode:
            return
        if abs(p - self._line_progress) < 0.0005:
            return
        self._line_progress = p
        if p < 0.98:
            self._line_done_at = None
        if self._animation != "karaoke" or self._placeholder_active:
            return
        if not self._playing or not self.isVisible():
            # Paused / hidden: freeze exactly on the synced position (seeks
            # while paused jump straight to the new fill point).
            self._line_shown = p
            if self._timer.isActive():
                self.update()
            return
        if not self._timer.isActive():
            self._karaoke_last = time.monotonic()
            self._kick_timer(FRAME_MS)

    def restart_line_fill(self) -> None:
        """Restart the karaoke sweep at 0 for a new line, even if the text
        happens to repeat the previous line exactly."""
        self._line_progress = 0.0
        self._line_shown = 0.0
        self._karaoke_last = time.monotonic()
        self._line_done_at = None

    def set_track(self, title: str, artist: str) -> None:
        self._track_title = title or ""
        self._track_artist = artist or ""
        if self._placeholder_active and self._placeholder is not None:
            self._placeholder = (self._track_title, self._track_artist, self._placeholder[2])
            self._apply_placeholder(animate=False)
        else:
            self.update()

    def set_placeholder(self, title: str, artist: str, note: str, animate: bool = False) -> None:
        """Show title/artist/note instead of lyric lines (loading, intro, none)."""
        self._track_title = title or self._track_title
        self._track_artist = artist or self._track_artist
        self._placeholder = (title or "", artist or "", note or "")
        self._apply_placeholder(animate=animate)

    def _apply_placeholder(self, animate: bool) -> None:
        assert self._placeholder is not None
        title, artist, note = self._placeholder
        if self._shape == "square":
            self.set_content(note, "", animate=animate)
        else:
            self.set_content(title, artist, animate=animate)
        self._placeholder_active = True

    def set_playing(self, playing: bool) -> None:
        playing = bool(playing)
        if playing == self._playing:
            return
        self._playing = playing
        if playing and self._animation == "karaoke" and self.isVisible() and not self._placeholder_active:
            # Resume the smooth fill sweep from where it froze.
            self._karaoke_last = time.monotonic()
            self._kick_timer(FRAME_MS)
        elif not playing:
            self._line_shown = self._line_progress
            self._line_done_at = None
        self._sync_eq_timer()
        self.update()

    def set_progress(self, value: float) -> None:
        self._progress = _clamp01(float(value))
        if not self._show_progress:
            return
        track_w = self.width() - 2.0 * self._pad_x()
        pixels = int(round(self._progress * track_w))
        if pixels != self._progress_px:
            self._progress_px = pixels
            # While the karaoke timer is repainting anyway, just bank the new
            # bar length; don't schedule an extra repaint.
            if not self._timer.isActive():
                self.update()

    # -- design API -------------------------------------------------------

    def set_visible(self, visible: bool) -> None:
        if visible:
            if not self.isVisible():
                self._vis_alpha = 0.0
                self.show()
            self._fade_to(1.0)
        elif self.isVisible():
            self._fade_to(0.0)
        self._sync_eq_timer()

    def set_locked(self, locked: bool, emit: bool = True) -> None:
        locked = bool(locked)
        if locked == self._locked:
            return
        self._locked = locked
        # Locking mid-drag would strand the drag state (locked windows are
        # click-through and may never receive the release event).
        self._drag_origin = None
        self._resize_origin = None
        self._resize_start_size = None
        self._apply_ex_styles()
        self.setCursor(Qt.CursorShape.ArrowCursor if locked else Qt.CursorShape.OpenHandCursor)
        self.update()
        if emit:
            self.lock_changed.emit(locked)

    def toggle_locked(self) -> bool:
        self.set_locked(not self._locked)
        return self._locked

    def set_shape(self, shape: str) -> None:
        if shape not in SHAPES or shape == self._shape:
            return
        right, bottom = self.x() + self.width(), self.y() + self.height()
        self._shape = shape
        (min_w, min_h), (max_w, max_h) = SIZE_RANGES[shape]
        self.setMinimumSize(min_w, min_h)
        self.setMaximumSize(max_w, max_h)
        width, height = SHAPES[shape]["size"]
        saved_w = self._settings.get(f"{shape}_width")
        saved_h = self._settings.get(f"{shape}_height")
        if isinstance(saved_w, int) and isinstance(saved_h, int):
            width = min(max_w, max(min_w, saved_w))
            height = min(max_h, max(min_h, saved_h))
        self.resize(width, height)
        self.move(right - width, bottom - height)
        self._clamp_to_screens()
        self._progress_px = -1
        self.set_progress(self._progress)
        if self._placeholder_active and self._placeholder is not None:
            self._apply_placeholder(animate=False)
        self._sync_eq_timer()
        self.update()
        self.moved.emit(self.x(), self.y())

    def set_theme(self, theme_id: str, custom_bg: str | None = None, custom_image: str | None = None) -> None:
        if theme_id not in THEMES and theme_id not in ("custom", "picture"):
            return
        self._theme_id = theme_id
        if custom_bg is not None:
            self._custom_bg = custom_bg
        if custom_image is not None:
            self._custom_image = custom_image
        self._bg_pixmap_key = None
        self.update()

    def set_picture(self, path: str | None) -> None:
        """Picture theme background: a user image, or None for bundled meadow."""
        self._theme_id = "picture"
        self._custom_image = path if isinstance(path, str) and path else None
        self._bg_pixmap_key = None
        self._bg_source_key = None
        self._picture_stat = None
        self.update()

    def set_custom_size(self, width: int, height: int) -> None:
        """Resize keeping the bottom-right anchor; emits resized/moved."""
        (min_w, min_h), (max_w, max_h) = SIZE_RANGES[self._shape]
        width = min(max_w, max(min_w, int(width)))
        height = min(max_h, max(min_h, int(height)))
        if self._shape == "square":
            side = min(max_w, max(min_w, max(width, height)))
            width = height = side
        right, bottom = self.x() + self.width(), self.y() + self.height()
        self.resize(width, height)
        self.move(right - width, bottom - height)
        self._clamp_to_screens()
        self._progress_px = -1
        self.set_progress(self._progress)
        self.update()
        self.resized.emit(self.width(), self.height())
        self.moved.emit(self.x(), self.y())

    def set_glow(self, enabled: bool) -> None:
        self._glow = bool(enabled)
        self.update()

    def set_aurora(self, enabled: bool) -> None:
        self._aurora = bool(enabled)
        self._sync_eq_timer()
        self.update()

    def set_accent(self, accent_id: str) -> None:
        if accent_id in ACCENTS:
            self._accent_id = accent_id
            self.update()

    def set_animation(self, animation: str) -> None:
        if animation not in ANIMATIONS:
            return
        self._animation = animation
        if animation == "off":
            self._prev_text = ""
            self._anim_start = None
        if animation != "karaoke":
            self._line_done_at = None
        if animation == "karaoke":
            # Jump straight to the synced fill instead of easing from 0.
            self._line_shown = self._line_progress
            self._karaoke_last = time.monotonic()
            if self.isVisible() and self._playing and self._line_progress > 0.0:
                self._kick_timer(FRAME_MS)
        self._sync_eq_timer()
        self.update()

    def set_show_progress(self, enabled: bool) -> None:
        self._show_progress = bool(enabled)
        self._progress_px = -1
        self.set_progress(self._progress)
        self.update()

    def set_show_title(self, enabled: bool) -> None:
        self._show_title = bool(enabled)
        self._sync_eq_timer()
        self.update()

    def set_artwork_mode(self, mode: str) -> None:
        if mode not in ("off", "card", "header", "background"):
            return
        self._artwork_mode = mode
        self._chrome_key = None
        self._thumb_cache.clear()
        self._artwork_bg_key = None
        self.update()

    def set_artwork(self, image: QImage | None, key: str = "") -> None:
        """Album art for the current track (None clears it)."""
        if image is not None and image.isNull():
            image = None
        self._artwork_key = key or ""
        self._artwork_origin = image
        self._auto_accent_rgb = dominant_color(image) if image is not None else None
        self._thumb_cache.clear()
        self._artwork_bg_key = None
        self._artwork_bg_cache = None
        self._chrome_key = None
        self.update()

    def auto_accent_enabled(self) -> bool:
        return bool(self._auto_accent)

    def set_auto_accent(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._auto_accent:
            return
        self._auto_accent = enabled
        self._chrome_key = None
        self.update()

    def set_translation(self, current: str, upcoming: str = "") -> None:
        """Second-language line(s) shown under the active lyric ("" hides it)."""
        current = " ".join((current or "").split())
        upcoming = " ".join((upcoming or "").split())
        if current == self._trans_cur and upcoming == self._trans_next:
            return
        self._trans_cur = current
        self._trans_next = upcoming
        self.update()

    def translation_active(self) -> bool:
        return bool(self._trans_cur)

    def _secondary_text(self) -> str:
        if self._caption_mode:
            return self._next_text
        return self._trans_cur or self._next_text

    def set_captions(self, current: str, previous: str = "", title: str = "", artist: str = "") -> None:
        """Show live call captions: bright current phrase, dim previous one."""
        current = " ".join((current or "").split())
        previous = " ".join((previous or "").split())
        self._caption_mode = bool(current or previous)
        if title or artist:
            self._track_title = title or self._track_title
            self._track_artist = artist or self._track_artist
        if current == self._cur_text and previous == self._next_text and self._anim_start is None:
            self.update()
            return
        self._prev_text = ""
        self._cur_text = current
        self._next_text = previous
        self._anim_start = None
        self._line_done_at = None
        self._line_progress = 0.0
        self._line_shown = 0.0
        self._progress_px = -1
        self.update()

    def set_audio_reactive(self, enabled: bool, sensitivity: float | None = None) -> None:
        self._audio_reactive = bool(enabled)
        if sensitivity is not None:
            self._audio_sensitivity = _clamp_range(sensitivity, 0.25, 3.0, 1.0)
        if not self._audio_reactive:
            self._audio_level = 0.0
            self._audio_bass = 0.0
            self._audio_pulse = 0.0
        self.update()

    def set_audio_level(self, level: float, bass: float = 0.0, pulse: float = 0.0) -> None:
        """Levels from the optional WASAPI loopback meter (0..1 each)."""
        if not self._audio_reactive:
            return
        s = self._audio_sensitivity
        level = _clamp01(level * s)
        bass = _clamp01(bass * s)
        pulse = _clamp01(pulse)
        changed = (
            abs(level - self._audio_level) > 0.015
            or abs(bass - self._audio_bass) > 0.015
            or abs(pulse - self._audio_pulse) > 0.02
            or (pulse <= 0.0001 and self._audio_pulse > 0.0001)
            or (level <= 0.0001 and self._audio_level > 0.0001)
        )
        if not changed:
            return
        self._audio_level = level
        self._audio_bass = bass
        self._audio_pulse = pulse
        if self._playing and self.isVisible():
            self._kick_timer(FRAME_MS)
            self.update()

    def set_font_family(self, family: str) -> None:
        family = " ".join((family or "").split())[:64]
        if family == self._font_family:
            return
        self._font_family = family
        self._fonts.clear()
        self._wrap_cache.clear()
        self._elide_cache.clear()
        self._karaoke_cache.clear()
        self.update()

    def font_family(self) -> str:
        return self._font_family

    def set_text_scale(self, scale: float) -> None:
        scale = _clamp_range(scale, 0.8, 1.4, 1.0)
        if abs(scale - self._text_scale) < 0.001:
            return
        self._text_scale = scale
        self._fonts.clear()
        self._wrap_cache.clear()
        self._elide_cache.clear()
        self._karaoke_cache.clear()
        self.update()

    def text_scale(self) -> float:
        return self._text_scale

    def set_line_spacing(self, value: float) -> None:
        value = _clamp_range(value, 0.85, 1.35, 1.0)
        if abs(value - self._line_spacing) < 0.001:
            return
        self._line_spacing = value
        self._wrap_cache.clear()
        self._elide_cache.clear()
        self._karaoke_cache.clear()
        self.update()

    def line_spacing(self) -> float:
        return self._line_spacing

    def background_polish(self) -> dict:
        return {
            "blur": self._bg_blur,
            "dim": self._bg_dim,
            "fit": self._bg_fit,
            "focus_x": self._bg_focus_x,
            "focus_y": self._bg_focus_y,
        }

    def set_background_polish(
        self,
        *,
        blur: int | None = None,
        dim: float | None = None,
        fit: str | None = None,
        focus_x: float | None = None,
        focus_y: float | None = None,
    ) -> None:
        changed = False
        if blur is not None:
            value = int(round(_clamp_range(blur, 0, 16, 0)))
            if value != self._bg_blur:
                self._bg_blur = value
                changed = True
        if dim is not None:
            value = round(_clamp_range(dim, 0.0, 0.75, 0.0), 3)
            if abs(value - self._bg_dim) > 0.0005:
                self._bg_dim = value
                changed = True
        if fit is not None and fit in ("cover", "contain", "stretch") and fit != self._bg_fit:
            self._bg_fit = fit
            changed = True
        if focus_x is not None:
            value = round(_clamp_range(focus_x, 0.0, 1.0, 0.5), 3)
            if abs(value - self._bg_focus_x) > 0.0005:
                self._bg_focus_x = value
                changed = True
        if focus_y is not None:
            value = round(_clamp_range(focus_y, 0.0, 1.0, 0.5), 3)
            if abs(value - self._bg_focus_y) > 0.0005:
                self._bg_focus_y = value
                changed = True
        if changed:
            self._bg_pixmap_key = None
            self._artwork_bg_key = None
            self._chrome_key = None
            self.update()

    def snap_to_corner(self, corner: str = "bottom-right") -> None:
        """Snap the card to a screen corner with the standard margin."""
        if corner not in ("top-left", "top-right", "bottom-left", "bottom-right", "center"):
            return
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if corner == "center":
            x = area.left() + (area.width() - self.width()) // 2
            y = area.top() + (area.height() - self.height()) // 2
        else:
            left = area.left() + MARGIN
            right = area.right() - self.width() - MARGIN + 1
            top = area.top() + MARGIN
            bottom = area.bottom() - self.height() - MARGIN + 1
            x = left if corner.endswith("left") else right
            y = top if corner.startswith("top") else bottom
        self.move(x, y)
        self.moved.emit(self.x(), self.y())

    def set_bg_opacity(self, value: float) -> None:
        self._bg_opacity = min(0.95, max(0.15, float(value)))
        self.update()

    def reset_position(self) -> None:
        self._move_to_default()
        self.moved.emit(self.x(), self.y())

    def is_animating(self) -> bool:
        return self._anim_start is not None

    def window_state(self) -> str:
        """Compact window/opacity summary for the log file."""
        geo = self.frameGeometry()
        return (
            f"hwnd={int(self.winId())} visible={self.isVisible()} locked={self._locked} "
            f"shape={self._shape} geo=({geo.x()},{geo.y()},{geo.width()}x{geo.height()}) "
            f"alpha={self._vis_alpha:.2f} layer={self._layer} "
            f"topmost={bool(_user32.GetWindowLongPtrW(int(self.winId()), GWL_EXSTYLE) & WS_EX_TOPMOST)} "
            f"cloaked={self._is_cloaked()} exclusive_fs={self.is_exclusive_fullscreen()}"
        )

    def set_layer(self, mode: str) -> None:
        if mode not in LAYERS:
            return
        self._layer = mode
        self.keep_on_top(force=True)

    def _is_cloaked(self) -> bool:
        hwnd = int(self.winId())
        if not hwnd:
            return False
        value = ctypes.c_uint(0)
        try:
            hr = _dwmapi.DwmGetWindowAttribute(
                hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)
            )
        except Exception:
            return False
        return hr == 0 and value.value != 0

    def is_exclusive_fullscreen(self) -> bool:
        """True if a D3D exclusive-fullscreen app is running somewhere."""
        state = ctypes.c_int(0)
        try:
            hr = _shell32.SHQueryUserNotificationState(ctypes.byref(state))
        except Exception:
            return False
        return hr == 0 and state.value == QUNS_RUNNING_D3D_FULL_SCREEN

    def keep_on_top(self, *, force: bool = False) -> bool:
        """Re-assert this window's z-order band without activating it."""
        hwnd = int(self.winId())
        if not hwnd or not self.isVisible() or self._vis_alpha <= 0.01:
            return False
        try:
            if _user32.IsIconic(hwnd) or self._is_cloaked():
                return False
        except Exception:
            pass
        if self._layer == "normal":
            if not force:
                try:
                    if not (_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST):
                        return False
                except Exception:
                    return False
            insert_after = HWND_NOTOPMOST
        else:
            insert_after = HWND_TOPMOST
        return bool(
            _user32.SetWindowPos(
                hwnd,
                insert_after,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        )

    def _fx_live(self) -> bool:
        """True while the aurora or the square equalizer needs a live repaint."""
        if not (self.isVisible() and self._playing and self._animation != "off"):
            return False
        return bool(self._aurora or (self._shape == "square" and self._show_title))

    def _sync_eq_timer(self) -> None:
        """Start the shared frame timer if aurora/equalizer motion just became live."""
        if self._fx_live() and not self._timer.isActive():
            self._kick_timer(AMBIENT_FRAME_MS)

    # -- window styling ---------------------------------------------------

    def _apply_ex_styles(self) -> None:
        hwnd = int(self.winId())
        if not hwnd:
            return
        style = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self._locked:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
        _user32.SetWindowPos(
            hwnd,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self._apply_ex_styles()
        self.keep_on_top(force=True)
        self._sync_eq_timer()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._progress_px = -1
        self.set_progress(self._progress)

    # -- geometry ---------------------------------------------------------

    def _restore_position(self) -> None:
        x = self._settings.get("x")
        y = self._settings.get("y")
        if isinstance(x, int) and isinstance(y, int):
            rect = QRect(x, y, self.width(), self.height())
            if any(screen.availableGeometry().intersects(rect) for screen in QGuiApplication.screens()):
                self.move(x, y)
                return
        self._move_to_default()

    def _move_to_default(self) -> None:
        # Predictable anchor: bottom-right of the primary screen. Dragging to
        # another monitor is remembered in settings (x/y).
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        self.move(area.right() - self.width() - MARGIN + 1, area.bottom() - self.height() - MARGIN + 1)

    def _clamp_to_screens(self) -> None:
        x, y = self.x(), self.y()
        w, h = self.width(), self.height()
        for screen in QGuiApplication.screens():
            area = screen.availableGeometry()
            overlap_x = min(x + w, area.right() + 1) - max(x, area.left())
            overlap_y = min(y + h, area.bottom() + 1) - max(y, area.top())
            if overlap_x >= 80 and overlap_y >= 40:
                return
        self._move_to_default()

    # -- mouse: drag, right-click menu, click-through ----------------------

    def _in_resize_handle(self, local_pos: QPoint) -> bool:
        return (
            local_pos.x() >= self.width() - RESIZE_HANDLE
            and local_pos.y() >= self.height() - RESIZE_HANDLE
        )

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._locked or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        if self._in_resize_handle(event.position().toPoint()):
            self._resize_origin = event.globalPosition().toPoint()
            self._resize_start_size = (self.width(), self.height())
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            event.accept()
            return
        self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._resize_origin is not None and self._resize_start_size is not None:
            delta = event.globalPosition().toPoint() - self._resize_origin
            (min_w, min_h), (max_w, max_h) = SIZE_RANGES[self._shape]
            new_w = min(max_w, max(min_w, self._resize_start_size[0] + delta.x()))
            new_h = min(max_h, max(min_h, self._resize_start_size[1] + delta.y()))
            if self._shape == "square":
                side = min(max_w, max(min_w, max(new_w, new_h)))
                new_w = new_h = side
            if (new_w, new_h) != (self.width(), self.height()):
                self.resize(new_w, new_h)
                self._progress_px = -1
                self.set_progress(self._progress)
                self.update()
            event.accept()
            return
        if self._drag_origin is not None:
            self.move(event.globalPosition().toPoint() - self._drag_origin)
            event.accept()
            return
        if not self._locked:
            self.setCursor(
                Qt.CursorShape.SizeFDiagCursor
                if self._in_resize_handle(event.position().toPoint())
                else Qt.CursorShape.OpenHandCursor
            )

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._resize_origin is not None:
            self._resize_origin = None
            self._resize_start_size = None
            self.setCursor(Qt.CursorShape.OpenHandCursor if not self._locked else Qt.CursorShape.ArrowCursor)
            self._clamp_to_screens()
            self.resized.emit(self.width(), self.height())
            self.moved.emit(self.x(), self.y())
            event.accept()
            return
        if self._drag_origin is None:
            return
        self._drag_origin = None
        self.setCursor(Qt.CursorShape.OpenHandCursor if not self._locked else Qt.CursorShape.ArrowCursor)
        self._clamp_to_screens()
        self.moved.emit(self.x(), self.y())
        event.accept()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        # While locked the window is click-through, so right-clicks only reach
        # us (and this fires) after unlocking with Ctrl+Shift+L or the tray.
        if not self._locked:
            self.menu_requested.emit(event.globalPos())
            event.accept()

    # -- animation tick ---------------------------------------------------

    def _anim_duration(self) -> float:
        if self._animation == "fade":
            return LINE_FADE_SECONDS
        if self._animation == "karaoke":
            return KARAOKE_SECONDS
        return SIGNATURE_SECONDS

    def _kick_timer(self, interval: int) -> None:
        """Start (or retarget) the shared frame timer.

        Everything that moves shares one timer so frames are evenly spaced;
        it stops as soon as nothing is animating, so idle CPU stays at zero.
        """
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)
        if not self._timer.isActive():
            # Restart the aurora clock from now so it resumes where it froze.
            self._fx_last_tick = None
            self._timer.start()

    def _advance_fx(self, now: float) -> None:
        """Advance the aurora phase while playing (freezes on pause/hide)."""
        if (
            self._fx_last_tick is not None
            and self._playing
            and self._aurora
            and self._animation != "off"
        ):
            self._fx_phase += min(0.25, max(0.0, now - self._fx_last_tick))
        self._fx_last_tick = now

    def _fade_to(self, target: float) -> None:
        if self._vis_start is None and abs(self._vis_alpha - target) < 0.005:
            return
        if self._vis_start is not None and abs(self._vis_to - target) < 0.001:
            return
        self._vis_from = self._vis_alpha
        self._vis_to = target
        self._vis_start = time.monotonic()
        self._kick_timer(FADE_FRAME_MS)

    def _tick(self) -> None:
        now = time.monotonic()
        self._advance_fx(now)
        if self._anim_start is not None and now - self._anim_start >= self._anim_duration():
            self._anim_start = None
            self._prev_text = ""

        # Karaoke fill: ease toward the synced fraction so the synced position
        # updates read as one smooth sweep. The target stops moving when
        # paused, so the fill freezes with it.
        karaoke_live = (
            self._animation == "karaoke"
            and self.isVisible()
            and not self._placeholder_active
            and self._playing
        )
        if karaoke_live:
            dt = min(0.12, max(0.0, now - self._karaoke_last))
            self._karaoke_last = now
            diff = self._line_progress - self._line_shown
            if abs(diff) > 0.0004:
                step = diff * (1.0 - math.exp(-dt * 14.0))
                self._line_shown = _clamp01(self._line_shown + step)
            else:
                self._line_shown = self._line_progress
            if self._line_progress >= 0.999 and abs(self._line_progress - self._line_shown) <= 0.001:
                if self._line_done_at is None:
                    self._line_done_at = now
            elif self._line_progress < 0.999:
                self._line_done_at = None
        else:
            # Paused / hidden / placeholder: the fill is frozen on the
            # synced position, never left lagging behind the target.
            self._line_shown = self._line_progress
            self._karaoke_last = now
            if self._line_progress < 0.5 or not self.isVisible() or not self._playing:
                self._line_done_at = None

        done_active = False
        if self._line_done_at is not None:
            if now - self._line_done_at >= KARAOKE_DONE_SECONDS:
                self._line_done_at = None
            else:
                done_active = True

        if self._vis_start is not None:
            progress = (now - self._vis_start) / VIS_FADE_SECONDS
            if progress >= 1.0:
                self._vis_alpha = self._vis_to
                self._vis_start = None
                if self._vis_to <= 0.0:
                    self.hide()
            else:
                eased = progress * progress * (3.0 - 2.0 * progress)
                self._vis_alpha = self._vis_from + (self._vis_to - self._vis_from) * eased

        reactive_live = (
            self._audio_reactive
            and self._playing
            and self.isVisible()
            and (self._audio_level > 0.004 or self._audio_pulse > 0.004)
        )
        self.update()
        transitioning = self._anim_start is not None or self._vis_start is not None
        karaoke_animating = (
            karaoke_live and abs(self._line_progress - self._line_shown) > 0.0004
        )
        # One driver for every continuous motion: karaoke sweep, line-change
        # entrance/shimmer, visibility fades, aurora, equalizer and audio
        # reactivity all repaint on the same timer, at a rate that matches what
        # is actually moving: ~60 fps during a short show/hide fade, 30 fps
        # while lyrics move, and a slower ambient beat for aurora/equalizer.
        moving = (
            self._anim_start is not None
            or karaoke_animating
            or done_active
            or reactive_live
        )
        continuous = transitioning or moving or self._fx_live()
        if not continuous or not self.isVisible():
            self._timer.stop()
        else:
            if self._vis_start is not None:
                want = FADE_FRAME_MS
            elif moving:
                want = FRAME_MS
            else:
                want = AMBIENT_FRAME_MS
            if self._timer.interval() != want:
                self._timer.setInterval(want)
            if not self._timer.isActive():
                self._timer.start()

    def _line_done_progress(self) -> float | None:
        """Progress 0..1 of the post-line completion shimmer, or None."""
        if self._line_done_at is None:
            return None
        progress = (time.monotonic() - self._line_done_at) / KARAOKE_DONE_SECONDS
        if progress <= 0.0 or progress >= 1.0:
            return None
        return progress

    # -- colors / fonts ---------------------------------------------------

    def _theme_colors(self) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
        if self._theme_id == "custom":
            custom = _parse_hex(self._custom_bg)
            if custom is not None:
                return tuple(int(v * 0.68) for v in custom), custom  # type: ignore[return-value]
        entry = THEMES.get(self._theme_id, THEMES["midnight"])
        return entry[1], entry[2]

    def _gradient(self, alpha_top: int, alpha_bottom: int) -> QLinearGradient:
        """Card background gradient; aurora slowly rotates/mixes it."""
        top, bottom = self._theme_colors()
        if not self._aurora:
            gradient = QLinearGradient(0.0, 0.0, 0.0, float(self.height()))
            stops = [(0.0, top), (1.0, bottom)]
        else:
            t = self._fx_phase
            accent = self._accent()
            highlight = self._highlight()
            angle = math.radians(-115.0 + 35.0 * math.sin(t * 0.21))
            radius = 0.55 * math.hypot(self.width(), self.height())
            cx, cy = self.width() / 2.0, self.height() / 2.0
            dx, dy = radius * math.cos(angle), radius * math.sin(angle)
            gradient = QLinearGradient(cx - dx, cy - dy, cx + dx, cy + dy)
            mix_top = 0.20 + 0.10 * math.sin(t * 0.17 + 1.3)
            mix_bottom = 0.10 + 0.06 * math.sin(t * 0.13 + 3.1)
            stops = [
                (0.0, _mix(top, accent, mix_top)),
                (0.55, _mix(bottom, accent, mix_bottom)),
                (1.0, _mix(bottom, highlight, mix_bottom * 0.7)),
            ]
        for position, rgb in stops:
            alpha = int(round(alpha_top + (alpha_bottom - alpha_top) * position))
            gradient.setColorAt(position, QColor(rgb[0], rgb[1], rgb[2], alpha))
        return gradient

    def _compose_background(
        self,
        image: QImage | None,
        target_w: int,
        target_h: int,
        *,
        fit: str,
        focus_x: float,
        focus_y: float,
        blur: int,
        dim: float,
    ) -> QImage | None:
        """Fit + focus-crop + blur + dim an image to the card's pixel size."""
        if image is None or image.isNull() or target_w <= 0 or target_h <= 0:
            return None
        fit = fit if fit in ("cover", "contain", "stretch") else "cover"
        if fit == "stretch":
            canvas = image.scaled(
                target_w, target_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
            ).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        elif fit == "contain":
            scale = min(target_w / image.width(), target_h / image.height())
            scaled_w = max(1, int(round(image.width() * scale)))
            scaled_h = max(1, int(round(image.height() * scale)))
            scaled = image.scaled(
                scaled_w, scaled_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            top_rgb, bottom_rgb = self._theme_colors()
            base = _mix(top_rgb, bottom_rgb, 0.5)
            canvas = QImage(target_w, target_h, QImage.Format.Format_ARGB32_Premultiplied)
            canvas.fill(QColor(base[0], base[1], base[2], 255))
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            px = (target_w - scaled_w) // 2
            py = (target_h - scaled_h) // 2
            painter.drawImage(QRectF(px, py, scaled_w, scaled_h), scaled, QRectF(scaled.rect()))
            painter.end()
        else:
            scale = max(target_w / image.width(), target_h / image.height())
            scaled_w = max(target_w, int(round(image.width() * scale)))
            scaled_h = max(target_h, int(round(image.height() * scale)))
            scaled = image.scaled(
                scaled_w, scaled_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            offset_x = int(round((scaled_w - target_w) * _clamp01(focus_x)))
            offset_y = int(round((scaled_h - target_h) * _clamp01(focus_y)))
            canvas = scaled.copy(offset_x, offset_y, target_w, target_h).convertToFormat(
                QImage.Format.Format_ARGB32_Premultiplied
            )
        if blur > 0:
            canvas = _blur_image(canvas, blur)
        if dim > 0.001:
            painter = QPainter(canvas)
            painter.fillRect(0, 0, target_w, target_h, QColor(0, 0, 0, int(round(dim * 255))))
            painter.end()
        return canvas

    def _picture_mtime(self, path: Path) -> float | None:
        """mtime of a picture file, re-stat'ed at most once a second.

        paintEvent calls _background_pixmap() every frame; a filesystem stat
        per frame is pure overhead when the file almost never changes.
        """
        now = time.monotonic()
        cached = self._picture_stat
        if cached is not None and cached[0] == str(path) and now - cached[1] < 1.0:
            return cached[2]
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        self._picture_stat = (str(path), now, mtime)
        return mtime

    def _background_pixmap(self) -> QPixmap | None:
        """User picture (or bundled meadow) fitted/zoomed to the card size."""
        path = Path(self._custom_image) if self._custom_image else DEFAULT_PICTURE
        mtime = self._picture_mtime(path)
        if mtime is None:
            return None
        dpr = self.devicePixelRatioF() or 1.0
        target_w = max(1, int(round(self.width() * dpr)))
        target_h = max(1, int(round(self.height() * dpr)))
        key = (
            str(path),
            mtime,
            target_w,
            target_h,
            self._bg_fit,
            round(self._bg_focus_x, 3),
            round(self._bg_focus_y, 3),
            self._bg_blur,
            round(self._bg_dim, 3),
        )
        if self._bg_pixmap_key == key:
            return self._bg_pixmap
        # Load + downscale the source once (huge photos would otherwise be
        # rescaled from full resolution on every resize-drag frame).
        source_key = (str(path), mtime)
        if self._bg_source_key != source_key:
            loaded = QImage(str(path))
            if loaded.isNull():
                self._bg_source_image = None
            else:
                if loaded.width() > 1600 or loaded.height() > 1600:
                    if loaded.width() >= loaded.height():
                        loaded = loaded.scaledToWidth(1600, Qt.TransformationMode.SmoothTransformation)
                    else:
                        loaded = loaded.scaledToHeight(1600, Qt.TransformationMode.SmoothTransformation)
                self._bg_source_image = loaded
            self._bg_source_key = source_key
        image = self._bg_source_image
        if image is None:
            self._bg_pixmap = None
            self._bg_pixmap_key = key
            return None
        composed = self._compose_background(
            image,
            target_w,
            target_h,
            fit=self._bg_fit,
            focus_x=self._bg_focus_x,
            focus_y=self._bg_focus_y,
            blur=self._bg_blur,
            dim=self._bg_dim,
        )
        if composed is None:
            self._bg_pixmap = None
            self._bg_pixmap_key = key
            return None
        pixmap = QPixmap.fromImage(composed)
        pixmap.setDevicePixelRatio(dpr)
        self._bg_pixmap = pixmap
        self._bg_pixmap_key = key
        return pixmap

    def _artwork_background_pixmap(self) -> QPixmap | None:
        """Album art as a soft full-bleed card background (artwork_mode=background)."""
        image = self._artwork_origin
        if image is None or image.isNull():
            return None
        dpr = self.devicePixelRatioF() or 1.0
        target_w = max(1, int(round(self.width() * dpr)))
        target_h = max(1, int(round(self.height() * dpr)))
        key = (
            self._artwork_key,
            id(image),
            target_w,
            target_h,
            self._bg_fit,
            round(self._bg_focus_x, 3),
            round(self._bg_focus_y, 3),
            self._bg_blur,
            round(self._bg_dim, 3),
            self._theme_id,
            self._custom_bg,
        )
        if self._artwork_bg_key == key:
            return self._artwork_bg_cache
        composed = self._compose_background(
            image,
            target_w,
            target_h,
            fit=self._bg_fit,
            focus_x=self._bg_focus_x,
            focus_y=self._bg_focus_y,
            blur=self._bg_blur,
            dim=self._bg_dim,
        )
        pixmap = None
        if composed is not None:
            pixmap = QPixmap.fromImage(composed)
            pixmap.setDevicePixelRatio(dpr)
        self._artwork_bg_cache = pixmap
        self._artwork_bg_key = key
        return pixmap

    def _art_pixmap(self, size_px: int, radius_ratio: float = 0.18) -> QPixmap | None:
        """Square, rounded, cover-cropped thumbnail of the current album art."""
        image = self._artwork_origin
        if image is None or image.isNull() or size_px <= 0:
            return None
        dpr = round(float(self.devicePixelRatioF() or 1.0), 2)
        key = (self._artwork_key, id(image), size_px, dpr, round(radius_ratio, 2))
        cached = self._thumb_cache.get(key)
        if cached is not None:
            return cached
        if len(self._thumb_cache) > 24:
            self._thumb_cache.clear()
        target_w = max(1, int(round(size_px)))
        target_h = target_w
        canvas = QImage(target_w, target_h, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        path = QPainterPath()
        radius = target_w * radius_ratio
        path.addRoundedRect(QRectF(0.0, 0.0, target_w, target_h), radius, radius)
        painter.setClipPath(path)
        # Cover-crop into the square tile.
        scale = max(target_w / image.width(), target_h / image.height())
        sw = max(target_w, int(round(image.width() * scale)))
        sh = max(target_h, int(round(image.height() * scale)))
        scaled = image.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawImage(
            QRectF(0.0, 0.0, target_w, target_h),
            scaled,
            QRectF((sw - target_w) / 2.0, (sh - target_h) / 2.0, target_w, target_h),
        )
        painter.end()
        pixmap = QPixmap.fromImage(canvas)
        pixmap.setDevicePixelRatio(dpr)
        self._thumb_cache[key] = pixmap
        return pixmap

    def _draw_art_tile(self, painter: QPainter, x: float, y: float, size: float, *, shadow: bool = True) -> None:
        size_px = max(1, int(round(size * (self.devicePixelRatioF() or 1.0))))
        pixmap = self._art_pixmap(size_px)
        if pixmap is None:
            return
        rect = QRectF(x, y, size, size)
        if shadow:
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 70))
            painter.drawRoundedRect(rect.translated(0.0, 2.0).adjusted(-1.0, -1.0, 1.0, 1.0), size * 0.2, size * 0.2)
            painter.restore()
        painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        painter.save()
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), size * 0.18, size * 0.18)
        painter.restore()

    def _draw_glow(self, painter: QPainter, rect: QRectF, flags: int, text: str, alpha: float) -> None:
        """Soft accent halo behind the current line (stroked glyph path)."""
        if not self._glow or alpha <= 0.8:
            return
        font = painter.font()
        metrics = QFontMetricsF(font)
        baseline = rect.center().y() + (metrics.ascent() - metrics.descent()) / 2.0
        glyphs = QPainterPath()
        glyphs.addText(rect.x(), baseline, font, text)
        px = float(font.pixelSize() or 16)
        color = self._highlight() if self._accent() == (255, 255, 255) else self._accent()
        r, g, b = color
        boost = 1.0 + (0.55 * self._audio_level if self._audio_reactive else 0.0)
        for width, alpha255 in ((px * 0.30, 46), (px * 0.14, 85)):
            pen = QPen(QColor(r, g, b, int(min(255, alpha255 * alpha * boost))), max(1.0, width))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.strokePath(glyphs, pen)

    def _accent(self) -> tuple[int, int, int]:
        if self._auto_accent and self._auto_accent_rgb is not None:
            return self._auto_accent_rgb
        return ACCENTS.get(self._accent_id, ACCENTS["sky"])[1]

    def _highlight(self) -> tuple[int, int, int]:
        accent = self._accent()
        if accent == (255, 255, 255):
            return (186, 224, 255)
        return _mix(accent, (255, 255, 255), 0.35)

    def _sq_scale(self) -> float:
        return min(1.6, max(0.75, min(self.width(), self.height()) / 300.0))

    def _pad_x(self) -> float:
        if self._shape == "bar":
            return BAR_PAD_X
        return SQ_PAD * self._sq_scale()

    def _font(self, size: int, weight: QFont.Weight) -> QFont:
        key = (size, weight)
        font = self._fonts.get(key)
        if font is None:
            font = QFont()
            # Arial first: stays crisp even on machines where the Segoe UI
            # system font has been replaced with a pixel/display font.
            if self._font_family:
                font.setFamilies([self._font_family, "Inter", "Arial", "Segoe UI Variable", "Segoe UI"])
            else:
                font.setFamilies(["Inter", "Arial", "Segoe UI Variable", "Segoe UI"])
            font.setPixelSize(max(8, int(round(size * self._text_scale))))
            font.setWeight(weight)
            font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            self._fonts[key] = font
        return font

    def _elide(self, text: str, font: QFont, max_w: float) -> str:
        """Cached elidedText: the same line is re-elided on every frame."""
        key = (text, font.pixelSize(), int(font.weight()), round(float(max_w), 1))
        cached = self._elide_cache.get(key)
        if cached is not None:
            return cached
        result = QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, max_w)
        if len(self._elide_cache) > 64:
            self._elide_cache.clear()
        self._elide_cache[key] = result
        return result

    def _wrap(self, text: str, font: QFont, max_width: float, max_lines: int = 2) -> list[str]:
        key = (text, font.pixelSize(), int(font.weight()), round(float(max_width), 1), max_lines)
        cached = self._wrap_cache.get(key)
        if cached is not None:
            return cached
        words = text.split()
        if not words:
            return []
        metrics = QFontMetricsF(font)
        lines: list[str] = []
        current = ""
        for word in words:
            trial = word if not current else f"{current} {word}"
            if current and metrics.horizontalAdvance(trial) > max_width:
                lines.append(current)
                current = word
            else:
                current = trial
        if current:
            lines.append(current)
        if len(lines) > max_lines:
            extra = " ".join(lines[max_lines - 1:])
            lines = lines[:max_lines - 1] + [metrics.elidedText(extra, Qt.TextElideMode.ElideRight, max_width)]
        result = []
        for line in lines:
            if metrics.horizontalAdvance(line) > max_width:
                line = metrics.elidedText(line, Qt.TextElideMode.ElideRight, max_width)
            result.append(line)
        if len(self._wrap_cache) > 128:
            self._wrap_cache.clear()
        self._wrap_cache[key] = result
        return result

    # -- painting: shared -------------------------------------------------

    def _card_path(self) -> QPainterPath:
        radius = min(
            float(SHAPES[self._shape]["radius"]),
            self.width() / 2.0,
            self.height() / 2.0,
        )
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        return path

    def _paint_chrome(self, painter: QPainter, pixmap: QPixmap | None = None) -> None:
        """Static card layer: background, border and lock/resize affordance."""
        path = self._card_path()
        if pixmap is not None:
            painter.save()
            painter.setClipPath(path)
            # 3-arg overload: source rect in pixmap pixels -> logical target rect
            # (there is no drawPixmap(QRectF, QPixmap) overload in Qt).
            painter.drawPixmap(QRectF(self.rect()), pixmap, QRectF(pixmap.rect()))
            scrim = min(0.85, max(0.35, 1.15 - self._bg_opacity))
            painter.fillRect(self.rect(), self._gradient(int(255 * min(1.0, scrim + 0.12)), int(255 * scrim)))
            painter.restore()
        else:
            alpha = int(255 * self._bg_opacity)
            painter.fillPath(path, self._gradient(alpha, alpha))

        if self._locked:
            painter.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
        else:
            r, g, b = self._accent()
            painter.setPen(QPen(QColor(r, g, b, 150), 1.4))
        painter.drawPath(path)

        if not self._locked:
            # Resize handle hint in the bottom-right corner (unlocked only).
            r, g, b = self._accent()
            handle_pen = QPen(QColor(r, g, b, 150), 1.5)
            handle_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(handle_pen)
            w_f, h_f = float(self.width()), float(self.height())
            for off in (9.0, 14.0, 19.0):
                painter.drawLine(QPointF(w_f - off, h_f - 5.0), QPointF(w_f - 5.0, h_f - off))
        else:
            # Locked: clicks pass through, so show a padlock affordance.
            # (Unlock via Ctrl+Shift+L / Ctrl+Alt+L, tray icon, or tray menu.)
            r, g, b = self._accent()
            painter.setPen(QPen(QColor(255, 255, 255, 190), 1.6))
            painter.setBrush(QColor(r, g, b, 215))
            lock_x = float(self.width()) - 28.0
            lock_y = float(self.height()) - 34.0
            painter.drawArc(QRectF(lock_x + 2.0, lock_y, 8.0, 10.0), 180 * 16, 180 * 16)
            painter.drawRoundedRect(QRectF(lock_x, lock_y + 5.0, 12.0, 10.0), 2.0, 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(12, 12, 14, 230))
            painter.drawEllipse(QRectF(lock_x + 5.0, lock_y + 8.5, 2.4, 3.4))

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._vis_alpha <= 0.01:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setOpacity(self._vis_alpha)

        pixmap = self._artwork_background_pixmap() if self._artwork_mode == "background" else None
        if pixmap is None and self._theme_id == "picture":
            pixmap = self._background_pixmap()
        if self._aurora or (self._audio_reactive and self._playing and self._audio_level > 0.01):
            # Aurora's gradient moves every frame; paint the background live.
            self._paint_chrome(painter, pixmap)
        else:
            dpr = round(float(self.devicePixelRatioF()), 2)
            key = (
                self.width(),
                self.height(),
                dpr,
                self._shape,
                self._theme_id,
                self._custom_bg,
                self._bg_opacity,
                self._accent_id,
                self._locked,
                self._bg_pixmap_key if pixmap is not None else None,
                self._auto_accent_rgb if self._auto_accent else None,
            )
            if key != self._chrome_key or self._chrome_pixmap is None:
                cw, ch = max(1, self.width()), max(1, self.height())
                pm = QPixmap(max(1, int(round(cw * dpr))), max(1, int(round(ch * dpr))))
                pm.setDevicePixelRatio(dpr)
                pm.fill(Qt.GlobalColor.transparent)
                cp = QPainter(pm)
                cp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                self._paint_chrome(cp, pixmap)
                cp.end()
                self._chrome_pixmap = pm
                self._chrome_key = key
            painter.drawPixmap(0, 0, self._chrome_pixmap)

        if self._audio_reactive and (self._audio_pulse > 0.01 or self._audio_level > 0.01):
            r, g, b = self._accent()
            glow = max(self._audio_pulse, self._audio_level * 0.65)
            ring = QPen(QColor(r, g, b, int(200 * glow)), 1.4 + 3.2 * glow)
            painter.save()
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self._card_path())
            painter.restore()

        path = self._card_path()
        painter.setClipPath(path)
        if self._shape == "bar":
            self._paint_bar(painter)
            self._draw_bar_art(painter)
        else:
            self._paint_square(painter)

    def _draw_accent(self, painter: QPainter, x: float, center_y: float, pill_h: float, alpha: float) -> None:
        """Small accent pill to the left of the active line (pulses on change)."""
        if alpha <= 0.01 or pill_h <= 0.5:
            return
        r, g, b = self._accent()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(r, g, b, int(255 * min(1.0, alpha))))
        painter.drawRoundedRect(QRectF(x, center_y - pill_h / 2.0, 3.0, pill_h), 1.5, 1.5)

    def _draw_progress(self, painter: QPainter, pad: float) -> None:
        if not self._show_progress:
            return
        track_w = self.width() - 2.0 * pad
        y = self.height() - 10.5
        r, g, b = self._accent()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 26))
        painter.drawRoundedRect(QRectF(pad, y, track_w, 3.0), 1.5, 1.5)
        if self._progress_px > 0:
            if self._glow:
                boost = self._audio_bass if self._audio_reactive else 0.0
                painter.setBrush(QColor(r, g, b, int(55 + 90 * boost)))
                painter.drawRoundedRect(
                    QRectF(pad, y - 2.0 - 1.5 * boost, max(3.0, float(self._progress_px)), 7.0 + 3.0 * boost), 3.5, 3.5
                )
            painter.setBrush(QColor(r, g, b, 220))
            painter.drawRoundedRect(QRectF(pad, y, max(3.0, float(self._progress_px)), 3.0), 1.5, 1.5)

    def _draw_glyph_sweep(
        self,
        painter: QPainter,
        items: list[tuple[QRectF, str, QFont]],
        alpha: float,
        progress: float,
        span_x: float,
        span_w: float,
    ) -> None:
        """Bright karaoke shimmer sweeping across already-drawn glyphs.

        Used for the post-line completion flourish and while an incoming line
        rises into place, so neither the end of a line nor the line change
        ever looks like a frozen frame. Only runs for ~0.4 s per line.
        """
        t = _clamp01(progress)
        if t <= 0.0 or t >= 1.0 or alpha <= 0.01 or span_w <= 1.0:
            return
        glyphs = QPainterPath()
        for rect, text, font in items:
            if not text:
                continue
            metrics = QFontMetricsF(font)
            baseline = rect.center().y() + (metrics.ascent() - metrics.descent()) / 2.0
            glyphs.addText(rect.x(), baseline, font, text)
        if glyphs.isEmpty():
            return
        band = max(44.0, span_w * 0.30)
        smooth = t * t * (3.0 - 2.0 * t)
        cx = span_x - band + (span_w + band * 2.0) * smooth
        hr, hg, hb = self._highlight()
        grad = QLinearGradient(cx - band, 0.0, cx + band, 0.0)
        grad.setColorAt(0.0, QColor(hr, hg, hb, 0))
        grad.setColorAt(0.34, QColor(hr, hg, hb, int(70 * alpha)))
        grad.setColorAt(0.50, QColor(255, 255, 255, int(205 * alpha)))
        grad.setColorAt(0.66, QColor(hr, hg, hb, int(70 * alpha)))
        grad.setColorAt(1.0, QColor(hr, hg, hb, 0))
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillPath(glyphs, grad)
        painter.restore()

    # -- painting: bar shape ------------------------------------------------

    def _draw_bar_line(
        self,
        painter: QPainter,
        text: str,
        x: float,
        max_w: float,
        center_y: float,
        px: int,
        weight: QFont.Weight,
        alpha: float,
        scale: float = 1.0,
        sweep_x: float | None = None,
        fill: float | None = None,
        rise: float = 0.0,
        shine: float | None = None,
        tint: bool = False,
    ) -> None:
        if not text or alpha <= 0.01:
            return
        alpha = min(1.0, alpha)
        font = self._font(px, weight)
        metrics = QFontMetricsF(font)
        elided = self._elide(text, font, max_w)
        if not elided:
            return
        rect = QRectF(x, center_y - 18.0, max_w, 36.0)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        painter.save()
        if abs(scale - 1.0) > 0.002:
            painter.translate(x, center_y)
            painter.scale(scale, scale)
            painter.translate(-x, -center_y)
        if abs(rise) > 0.01:
            painter.translate(0.0, rise)
        painter.setFont(font)
        if fill is not None:
            # Karaoke: time-synced gradient fill over the dimmed line.
            self._draw_karaoke_line(painter, rect, flags, elided, font, fill, alpha)
            if shine is not None:
                text_w = min(max_w, metrics.horizontalAdvance(elided))
                self._draw_glyph_sweep(painter, [(rect, elided, font)], alpha, shine, x, text_w)
            painter.restore()
            return
        if sweep_x is None:
            self._draw_glow(painter, rect, flags, elided, alpha)
        painter.setPen(QColor(0, 0, 0, int(140 * alpha)))
        painter.drawText(rect.translated(0.0, 1.0), flags, elided)
        if sweep_x is None:
            painter.setPen(QColor(255, 255, 255, int(255 * alpha)))
            if tint:
                tr, tg, tb = self._highlight()
                painter.setPen(QColor(tr, tg, tb, int(255 * alpha)))
            painter.drawText(rect, flags, elided)
        else:
            painter.setPen(QColor(255, 255, 255, int(255 * alpha * 0.82)))
            painter.drawText(rect, flags, elided)
            metrics = QFontMetricsF(font)
            baseline = center_y + (metrics.ascent() - metrics.descent()) / 2.0
            glyphs = QPainterPath()
            glyphs.addText(x, baseline, font, elided)
            hr, hg, hb = self._highlight()
            band = QRectF(sweep_x - 55.0, center_y - 26.0, 110.0, 52.0)
            sweep = QLinearGradient(band.left(), 0.0, band.right(), 0.0)
            sweep.setColorAt(0.0, QColor(hr, hg, hb, 0))
            sweep.setColorAt(0.5, QColor(hr, hg, hb, int(255 * alpha)))
            sweep.setColorAt(1.0, QColor(hr, hg, hb, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.fillPath(glyphs, sweep)
        painter.restore()

    def _paint_bar(self, painter: QPainter) -> None:
        # Scaled local metrics shadow the module constants for this paint.
        _bar_scale = min(1.5, max(0.8, self.height() / 76.0))
        BAR_CUR_PX = max(11, int(round(16 * _bar_scale)))
        BAR_NEXT_PX = max(9, int(round(13 * _bar_scale)))
        pad = BAR_PAD_X
        max_w = self.width() - 2.0 * pad
        art_reserve = self._bar_art_size()
        if art_reserve > 0.0:
            max_w = max(40.0, max_w - art_reserve - 12.0)
        _spacing = (BAR_ROW1_CY - BAR_ROW0_CY) * _bar_scale
        y0 = self.height() / 2.0 - _spacing / 2.0 - 4.0 * _bar_scale
        y1 = y0 + _spacing
        u = 1.0
        if self._anim_start is not None:
            u = min(1.0, (time.monotonic() - self._anim_start) / self._anim_duration())
        animating = self._anim_start is not None and u < 1.0
        next_text = self._secondary_text()
        tint = bool(self._trans_cur) and not self._caption_mode

        if self._caption_mode:
            if self._cur_text:
                self._draw_bar_line(painter, self._cur_text, pad, max_w, y0, BAR_CUR_PX, QFont.Weight.DemiBold, 1.0)
                self._draw_accent(painter, pad - 9.0, y0, 14.0, 0.85)
            if next_text:
                self._draw_bar_line(
                    painter, next_text, pad, max_w, y1, BAR_NEXT_PX, QFont.Weight.Normal, NEXT_ALPHA
                )
            return

        if self._animation == "karaoke":
            self._paint_bar_karaoke(painter, pad, max_w, y0, y1, BAR_CUR_PX, BAR_NEXT_PX, _bar_scale, u, animating)
            return

        if not animating:
            if self._cur_text:
                self._draw_bar_line(painter, self._cur_text, pad, max_w, y0, BAR_CUR_PX, QFont.Weight.DemiBold, 1.0)
                self._draw_accent(painter, pad - 9.0, y0, 14.0, 0.85)
            if next_text:
                self._draw_bar_line(painter, next_text, pad, max_w, y1, BAR_NEXT_PX, QFont.Weight.Normal, NEXT_ALPHA, tint=tint)
            self._draw_progress(painter, pad)
            return

        if self._animation == "fade":
            fade = _ease_out_cubic(u)
            self._draw_bar_line(painter, self._prev_text, pad, max_w, y0, BAR_CUR_PX, QFont.Weight.DemiBold, 1.0 - fade)
            self._draw_bar_line(painter, self._cur_text, pad, max_w, y0, BAR_CUR_PX, QFont.Weight.DemiBold, fade)
            self._draw_accent(painter, pad - 9.0, y0, 14.0, 0.85 * fade)
            self._draw_bar_line(painter, self._cur_text, pad, max_w, y1, BAR_NEXT_PX, QFont.Weight.Normal, NEXT_ALPHA * (1.0 - fade))
            if next_text:
                self._draw_bar_line(painter, next_text, pad, max_w, y1, BAR_NEXT_PX, QFont.Weight.Normal, NEXT_ALPHA * fade, tint=tint)
            self._draw_progress(painter, pad)
            return

        # signature: outgoing line clears upward, the new line rises from the
        # next slot with a spring pop, accent pulse and glyph-shaped shimmer.
        out_p = _clamp01(u / 0.36)
        out_e = _ease_out_cubic(out_p)
        self._draw_bar_line(
            painter, self._prev_text, pad, max_w, y0 - 22.0 * out_e, BAR_CUR_PX, QFont.Weight.DemiBold,
            1.0 - out_p, scale=1.0 - 0.05 * out_e,
        )
        if u < 0.22:
            self._draw_accent(painter, pad - 9.0, y0, 14.0, 0.85 * (1.0 - u / 0.22))

        in_p = _clamp01((u - 0.22) / 0.68)
        ratio = BAR_NEXT_PX / BAR_CUR_PX
        if in_p > 0.0:
            in_pos = _ease_out_cubic(in_p)
            center = y1 + (y0 - y1) * in_pos
            scale = ratio + (1.0 - ratio) * _ease_out_back(in_p)
            alpha = 0.72 + 0.28 * _ease_out_cubic(_clamp01(in_p / 0.6))
            sweep_p = _clamp01((u - 0.44) / 0.50)
            sweep_x = None
            if 0.02 < sweep_p < 0.98 and in_p > 0.3:
                sweep_x = -40.0 + (max_w + 80.0) * _ease_out_cubic(sweep_p)
            self._draw_bar_line(
                painter, self._cur_text, pad, max_w, center, BAR_CUR_PX, QFont.Weight.DemiBold,
                alpha, scale=scale, sweep_x=sweep_x,
            )
            self._draw_accent(painter, pad - 9.0, center, 6.0 + 8.0 * min(1.0, in_pos), 0.85 * _ease_out_cubic(in_p))

        next_p = _clamp01((u - 0.42) / 0.58)
        if next_p > 0.0 and next_text:
            next_e = _ease_out_cubic(next_p)
            self._draw_bar_line(
                painter, next_text, pad, max_w, y1 + 14.0 * (1.0 - next_e), BAR_NEXT_PX,
                QFont.Weight.Normal, NEXT_ALPHA * next_e, tint=tint,
            )
        self._draw_progress(painter, pad)

    def _paint_bar_karaoke(
        self,
        painter: QPainter,
        pad: float,
        max_w: float,
        y0: float,
        y1: float,
        cur_px: int,
        next_px: int,
        bar_scale: float,
        u: float,
        animating: bool,
    ) -> None:
        """Bar strip: karaoke word fill + flip-up lyric change."""

        def _fit(text: str, px: int, weight: QFont.Weight) -> str:
            if not text:
                return ""
            return self._elide(text, self._font(px, weight), max_w)

        cur_text = _fit(self._cur_text, cur_px, QFont.Weight.DemiBold)
        next_text = _fit(self._secondary_text(), next_px, QFont.Weight.Normal)
        old_text = _fit(self._prev_text, cur_px, QFont.Weight.DemiBold) if (animating and self._prev_text) else ""
        done_p = self._line_done_progress()

        # 1. outgoing line glides up and dissolves (cross-fading with the
        #    incoming line instead of wiping out in place).
        if old_text:
            out_p = _clamp01(u / 0.28)
            out_e = _ease_out_cubic(out_p)
            self._draw_bar_line(
                painter, old_text, pad, max_w, y0 - 14.0 * bar_scale * out_e, cur_px, QFont.Weight.DemiBold,
                1.0 - out_p, scale=1.0 - 0.05 * out_e,
            )
            if u < 0.24:
                self._draw_accent(
                    painter, pad - 9.0, y0 - 14.0 * bar_scale * out_e,
                    14.0 * bar_scale * (1.0 - 0.35 * out_e), 0.85 * (1.0 - u / 0.24)
                )

        # 2. current line: when it is the old next line it rises from the
        #    second row into the first with a spring pop, keeping the karaoke
        #    fill running; when it just finished it gets a completion shimmer.
        if cur_text:
            rise = 0.0
            scale = 1.0
            alpha = 1.0
            accent = 0.85
            shine: float | None = None
            if animating:
                if old_text:
                    in_p = _clamp01((u - 0.10) / 0.80)
                    spring = _ease_out_back(in_p, 1.2)
                    ratio = next_px / float(cur_px)
                    rise = (y1 - y0 + 10.0 * bar_scale) * (1.0 - spring)
                    scale = ratio + (1.0 - ratio) * _clamp01(in_p * 1.2)
                    alpha = _clamp01(in_p * 2.8)
                    accent = 0.85 * _clamp01(in_p * 1.8)
                    shine_p = _clamp01((in_p - 0.30) / 0.70)
                    if 0.0 < shine_p < 1.0:
                        shine = shine_p
                else:
                    in_p = _clamp01(u / 0.7)
                    in_e = _ease_out_back(in_p, 1.2)
                    rise = 14.0 * bar_scale * (1.0 - in_e)
                    alpha = _clamp01(in_p * 2.2)
                    accent = 0.85 * _clamp01(in_p * 1.4)
                    shine_p = _clamp01((in_p - 0.25) / 0.75)
                    if 0.0 < shine_p < 1.0:
                        shine = shine_p
            elif done_p is not None:
                shine = done_p
            self._draw_bar_line(
                painter, cur_text, pad, max_w, y0, cur_px, QFont.Weight.DemiBold, alpha,
                scale=scale, rise=rise, fill=self._line_shown, shine=shine,
            )
            pill_h = 14.0 * bar_scale
            if done_p is not None:
                pill_h *= 1.0 + 0.35 * math.sin(done_p * math.pi)
                accent = min(1.0, accent + 0.15 * math.sin(done_p * math.pi))
            self._draw_accent(painter, pad - 9.0, y0, pill_h, accent)

        # 3. new next line slides up into the second row and fades in.
        if next_text:
            rise = 0.0
            alpha = NEXT_ALPHA
            if animating and old_text:
                next_p = _clamp01((u - 0.40) / 0.60)
                next_e = _ease_out_cubic(next_p)
                rise = 12.0 * bar_scale * (1.0 - next_e)
                alpha = NEXT_ALPHA * next_e
            elif animating:
                fold_p = _clamp01(u / 0.45)
                rise = 10.0 * bar_scale * (1.0 - _ease_out_cubic(fold_p))
                alpha = NEXT_ALPHA * fold_p
            self._draw_bar_line(
                painter, next_text, pad, max_w, y1, next_px, QFont.Weight.Normal, alpha, rise=rise,
                tint=bool(self._trans_cur),
            )

        self._draw_progress(painter, pad)

    # -- painting: square shape ---------------------------------------------

    def _bar_art_size(self) -> float:
        if self._artwork_origin is None or self._artwork_mode not in ("card", "header"):
            return 0.0
        max_size = max(0.0, float(self.height()) - 22.0)
        if self._artwork_mode == "card":
            return min(max_size, 52.0 * min(1.35, max(0.85, self.height() / 76.0)))
        return min(max_size, 30.0)

    def _draw_bar_art(self, painter: QPainter) -> None:
        size = self._bar_art_size()
        if size <= 0.0:
            return
        pad = BAR_PAD_X
        x = float(self.width()) - pad - size
        y = (float(self.height()) - size) / 2.0 - 2.0
        self._draw_art_tile(painter, x, y, size, shadow=self._artwork_mode == "card")

    def _paint_header(self, painter: QPainter) -> None:
        _sq = self._sq_scale()
        eq_x = self._pad_x()
        text_x, text_w = self._header_text_metrics()
        cy = SQ_HEADER_CY * _sq

        # Tiny equalizer: animates only while playing and animations are on.
        animated = self._playing and self._animation != "off"
        now = time.monotonic()
        if animated:
            heights = [
                5.0 + 11.0 * (0.5 + 0.5 * math.sin(now * speed + phase))
                for speed, phase in ((6.3, 0.0), (8.2, 1.7), (5.1, 3.1), (7.4, 4.6))
            ]
        else:
            heights = [6.0, 11.0, 8.0, 5.0]
        r, g, b = self._accent()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(r, g, b, 230))
        for index, h in enumerate(heights):
            bar_x = eq_x + index * 5.6
            painter.drawRoundedRect(QRectF(bar_x, cy - h / 2.0 + 1.0, 3.2, h), 1.6, 1.6)

        if self._artwork_origin is not None:
            if self._artwork_mode == "header":
                art_size = max(18.0, 24.0 * _sq)
                self._draw_art_tile(painter, eq_x + 21.0 + 6.0, cy - art_size / 2.0, art_size, shadow=False)
            elif self._artwork_mode == "card":
                art_size = max(28.0, 40.0 * _sq)
                self._draw_art_tile(painter, float(self.width()) - self._pad_x() - art_size, cy - art_size / 2.0, art_size)

        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        title_font = self._font(max(10, int(round(12 * _sq))), QFont.Weight.DemiBold)
        painter.setFont(title_font)
        title = self._elide(self._track_title, title_font, text_w)
        painter.setPen(QColor(255, 255, 255, int(255 * 0.76)))
        painter.drawText(QRectF(text_x, cy - 14.0, text_w, 16.0), flags, title)

        artist_font = self._font(max(9, int(round(11 * _sq))), QFont.Weight.Normal)
        painter.setFont(artist_font)
        artist = self._elide(self._track_artist, artist_font, text_w)
        painter.setPen(QColor(255, 255, 255, int(255 * 0.44)))
        painter.drawText(QRectF(text_x, cy + 1.0, text_w, 14.0), flags, artist)

        # hairline under the header
        painter.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
        pad = self._pad_x()
        painter.drawLine(QPointF(pad, cy + 21.0 * _sq), QPointF(self.width() - pad, cy + 21.0 * _sq))

    def _header_text_metrics(self) -> tuple[float, float]:
        """(text_x, text_width) for the square header."""
        pad = self._pad_x()
        sq = self._sq_scale()
        text_x = pad + 21.0 + 9.0
        right = float(self.width()) - pad
        if self._artwork_origin is not None:
            if self._artwork_mode == "header":
                art_size = max(18.0, 24.0 * sq)
                text_x = pad + 21.0 + 6.0 + art_size + 8.0
            elif self._artwork_mode == "card":
                art_size = max(28.0, 40.0 * sq)
                right -= art_size + 8.0
        return text_x, max(12.0, right - text_x)

    def _square_lyric_area(self) -> tuple[float, float]:
        scale = self._sq_scale()
        top = 72.0 * scale if self._show_title else 18.0 * scale
        bottom = float(self.height()) - 30.0 * scale
        return top, bottom

    def _square_layout(self, cur_lines: list[str], next_lines: list[str],
                       cur_lh: float | None = None, nxt_lh: float | None = None,
                       gap_unit: float | None = None) -> tuple[float, float, float]:
        cur_lh = SQ_CUR_LINE_H if cur_lh is None else cur_lh
        nxt_lh = SQ_NEXT_LINE_H if nxt_lh is None else nxt_lh
        gap_unit = SQ_GAP if gap_unit is None else gap_unit
        cur_h = len(cur_lines) * cur_lh
        next_h = len(next_lines) * nxt_lh
        gap = gap_unit if (cur_lines and next_lines) else 0.0
        top, bottom = self._square_lyric_area()
        y = top + max(0.0, (bottom - top - (cur_h + gap + next_h)) / 2.0)
        return y, cur_h, gap

    def _draw_block(
        self,
        painter: QPainter,
        lines: list[str],
        font: QFont,
        x: float,
        width: float,
        top: float,
        line_h: float,
        alpha: float,
        clip_band: QRectF | None = None,
        color: tuple[int, int, int] = (255, 255, 255),
    ) -> None:
        """Draw wrapped lyric lines; optional clip band + colour for the shimmer."""
        if not lines or alpha <= 0.01:
            return
        alpha = min(1.0, alpha)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        painter.save()
        if clip_band is not None:
            painter.setClipRect(clip_band, Qt.ClipOperation.IntersectClip)
        painter.setFont(font)
        for index, line in enumerate(lines):
            rect = QRectF(x, top + index * line_h, width, line_h)
            if clip_band is None:
                self._draw_glow(painter, rect, flags, line, alpha)
                painter.setPen(QColor(0, 0, 0, int(140 * alpha)))
                painter.drawText(rect.translated(0.0, 1.0), flags, line)
            painter.setPen(QColor(color[0], color[1], color[2], int(255 * alpha)))
            painter.drawText(rect, flags, line)
        painter.restore()

    # -- karaoke animation -------------------------------------------------

    def _draw_karaoke_block(
        self,
        painter: QPainter,
        lines: list[str],
        font: QFont,
        x: float,
        width: float,
        top: float,
        line_h: float,
        progress: float,
        rise: float = 0.0,
        alpha: float = 1.0,
        shine: float | None = None,
    ) -> None:
        """Karaoke lyric block: the sung prefix lights up word by word.

        Unsung text sits dimmed; the sung part is painted with a bright
        gradient clipped to the exact glyphs before the leading edge, with an
        accent halo, a glowing edge and a small pulsing karaoke spark.
        `rise` (pixels) draws the whole block offset for the line-change
        spring (scale + slight tilt), and `alpha` fades it in.
        """
        if not lines or alpha <= 0.01:
            return
        alpha = min(1.0, alpha)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        painter.save()
        painter.setFont(font)
        if abs(rise) > 0.01:
            # Spring entrance: slide + tiny scale/tilt around the block centre.
            k = rise / 26.0
            cy = top + len(lines) * line_h / 2.0
            painter.translate(width / 2.0 + x, cy)
            painter.rotate(-1.6 * k)
            painter.scale(1.0 + 0.03 * k, 1.0 + 0.03 * k)
            painter.translate(-(width / 2.0 + x), -cy)

        lengths = [sum(1 for ch in line if not ch.isspace()) or 1 for line in lines]
        need = _clamp01(progress) * float(sum(lengths))
        consumed = 0.0
        for index, line in enumerate(lines):
            rect = QRectF(x, top + index * line_h, width, line_h)
            count = lengths[index]
            frac = _clamp01((need - consumed) / float(count))
            consumed += count
            self._draw_karaoke_line(painter, rect, flags, line, font, frac, alpha)
        if shine is not None:
            items = [
                (QRectF(x, top + index * line_h, width, line_h), line, font)
                for index, line in enumerate(lines)
            ]
            self._draw_glyph_sweep(painter, items, alpha, shine, x, width)
        painter.restore()

    def _karaoke_layers(
        self, text: str, font: QFont, box_w: float, box_h: float, flags: int
    ) -> tuple[QPixmap, QPixmap, float, float, float, float]:
        """Cached shaped text layers for one karaoke row.

        Returns ``(dim_pixmap, bright_pixmap, text_w, margin, metrics_height,
        dpr)``. Both pixmaps are painted once per (text, font, size, accent,
        glow) and then only blitted + clipped per frame, which avoids shaping
        the glyphs and stroking the glow path 30 times per second.
        """
        dpr = max(1.0, round(float(self.devicePixelRatioF()), 2))
        key = (
            text,
            font.pixelSize(),
            int(font.weight()),
            round(box_w, 1),
            round(box_h, 1),
            flags,
            self._accent_id,
            bool(self._glow),
            dpr,
        )
        cached = self._karaoke_cache.get(key)
        if cached is not None:
            return cached

        margin = 8.0
        lw, lh = max(1.0, box_w) + margin * 2.0, max(1.0, box_h) + margin * 2.0
        local = QRectF(margin, margin, max(1.0, box_w), max(1.0, box_h))
        metrics = QFontMetricsF(font)
        text_w = max(1.0, metrics.horizontalAdvance(text))

        def new_pixmap() -> QPixmap:
            pm = QPixmap(max(1, int(round(lw * dpr))), max(1, int(round(lh * dpr))))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            return pm

        # 1. dim layer: drop shadow + unsung lyric
        dim = new_pixmap()
        dp = QPainter(dim)
        dp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dp.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        dp.setFont(font)
        dp.setPen(QColor(0, 0, 0, 120))
        dp.drawText(local.translated(0.0, 1.0), flags, text)
        dp.setPen(QColor(224, 228, 238, 126))
        dp.drawText(local, flags, text)
        dp.end()

        # 2. bright layer: accent halo (if glow) + full-line bright gradient
        bright = new_pixmap()
        bp = QPainter(bright)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        bp.setFont(font)
        hr, hg, hb = self._highlight()
        bright_low = _mix((hr, hg, hb), (255, 255, 255), 0.16)
        edge = _mix((hr, hg, hb), (255, 255, 255), 0.62)
        if self._glow:
            glyphs = QPainterPath()
            baseline = local.center().y() + (metrics.ascent() - metrics.descent()) / 2.0
            glyphs.addText(local.x(), baseline, font, text)
            if not glyphs.isEmpty():
                bp.setBrush(Qt.BrushStyle.NoBrush)
                halo = QColor(hr, hg, hb, 58)
                for pen_w in (max(1.6, local.height() * 0.11), max(0.8, local.height() * 0.055)):
                    pen = QPen(halo, pen_w)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    bp.setPen(pen)
                    bp.drawPath(glyphs)
        grad = QLinearGradient(local.x(), 0.0, local.x() + text_w, 0.0)
        grad.setColorAt(0.0, QColor(bright_low[0], bright_low[1], bright_low[2], 255))
        grad.setColorAt(0.60, QColor(int(hr), int(hg), int(hb), 255))
        grad.setColorAt(1.0, QColor(edge[0], edge[1], edge[2], 255))
        bp.setPen(QPen(QBrush(grad), 1.0))
        bp.drawText(local, flags, text)
        bp.end()

        result = (dim, bright, text_w, margin, metrics.height(), dpr)
        if len(self._karaoke_cache) >= 8:
            self._karaoke_cache.clear()
        self._karaoke_cache[key] = result
        return result

    def _draw_karaoke_line(
        self,
        painter: QPainter,
        rect: QRectF,
        flags: int,
        text: str,
        font: QFont,
        frac: float,
        alpha: float,
    ) -> None:
        """One karaoke lyric row: cached shadow + dim text, cached bright sung
        layer clipped at the leading edge, accent halo when glow is on, and a
        glowing leading edge + pulsing spark mid-line."""
        dim, bright, text_w, margin, m_height, _dpr = self._karaoke_layers(
            text, font, rect.width(), rect.height(), flags
        )
        frac = _clamp01(frac)
        hr, hg, hb = self._highlight()
        origin = QPointF(rect.x() - margin, rect.y() - margin)
        base_opacity = painter.opacity()
        painter.save()
        if alpha < 0.999:
            painter.setOpacity(base_opacity * alpha)
        painter.drawPixmap(origin, dim)
        if frac > 0.0005:
            # Clip the cached bright layer at the exact glyph fraction; the
            # pixmap is drawn in widget coordinates so this is one rectangle.
            painter.save()
            painter.setClipRect(
                QRectF(
                    rect.x() - margin,
                    rect.y() - margin,
                    text_w * frac + margin + 2.0,
                    rect.height() + margin * 2.0,
                )
            )
            painter.drawPixmap(origin, bright)
            painter.restore()
            if frac < 0.999:
                painter.setOpacity(base_opacity)
                sx = rect.x() + text_w * frac
                cy = rect.center().y()
                half = min(rect.height() * 0.42, m_height * 0.55)
                pulse = 0.72 + 0.28 * math.sin(time.monotonic() * 9.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(int(hr), int(hg), int(hb), int(64 * pulse * alpha)))
                painter.drawRoundedRect(QRectF(sx - 5.0, cy - half, 9.0, half * 2.0), 4.5, 4.5)
                painter.setBrush(QColor(255, 255, 255, int(225 * alpha)))
                painter.drawRoundedRect(QRectF(sx - 1.0, cy - half * 0.74, 2.0, half * 1.48), 1.0, 1.0)
        painter.restore()

    def _paint_square_karaoke(
        self,
        painter: QPainter,
        sq: float,
        pad: float,
        inner: float,
        cur_font: QFont,
        nxt_font: QFont,
    ) -> None:
        """Square card: karaoke fill + line-change kinetic entrance."""
        _ls = self._line_spacing
        CUR_LH = SQ_CUR_LINE_H * sq * _ls
        NXT_LH = SQ_NEXT_LINE_H * sq * _ls
        cur_lines = self._wrap(self._cur_text, cur_font, inner)
        nxt_lines = self._wrap(self._secondary_text(), nxt_font, inner)
        nxt_color = self._highlight() if self._trans_cur else (255, 255, 255)
        y, cur_h, gap = self._square_layout(
            cur_lines, nxt_lines, CUR_LH, NXT_LH, SQ_GAP * sq
        )
        u = 1.0
        if self._anim_start is not None:
            u = min(1.0, (time.monotonic() - self._anim_start) / self._anim_duration())
        animating = self._anim_start is not None and u < 1.0
        old_lines = self._wrap(self._prev_text, cur_font, inner) if (animating and self._prev_text) else []
        done_p = self._line_done_progress()

        # 1. outgoing lyric glides up and dissolves through a clip band
        if old_lines:
            old_h = len(old_lines) * CUR_LH
            out_p = _clamp01(u / 0.20)
            out_e = _ease_out_cubic(out_p)
            old_y = y - 16.0 * sq * out_e
            self._draw_block(
                painter, old_lines, cur_font, pad, inner, old_y, CUR_LH,
                1.0 - out_p,
                clip_band=QRectF(-4.0, old_y - 2.0, float(self.width()) + 8.0, old_h + 6.0 * sq),
            )
            if done_p is not None and out_p < 0.6:
                self._draw_glyph_sweep(
                    painter,
                    [
                        (QRectF(pad, old_y + index * CUR_LH, inner, CUR_LH), line, cur_font)
                        for index, line in enumerate(old_lines)
                    ],
                    1.0 - out_p, done_p, pad, inner,
                )

        if cur_lines:
            rise = 0.0
            alpha = 1.0
            accent = 0.85
            shine: float | None = None
            if animating:
                if self._prev_text:
                    in_p = _clamp01((u - 0.12) / 0.78)
                    in_e = _ease_out_back(in_p, 1.35)
                    rise = 34.0 * sq * (1.0 - in_e)
                    alpha = _clamp01(in_p * 2.6)
                    accent = 0.85 * _clamp01(in_p * 1.6)
                    shine_p = _clamp01((in_p - 0.30) / 0.70)
                    if 0.0 < shine_p < 1.0:
                        shine = shine_p
                else:
                    in_p = _clamp01(u / 0.7)
                    in_e = _ease_out_back(in_p, 1.25)
                    rise = 18.0 * sq * (1.0 - in_e)
                    alpha = _clamp01(in_p * 2.2)
                    accent = 0.85 * _clamp01(in_p * 1.4)
                    shine_p = _clamp01((in_p - 0.25) / 0.75)
                    if 0.0 < shine_p < 1.0:
                        shine = shine_p
            elif done_p is not None:
                shine = done_p
            self._draw_karaoke_block(
                painter, cur_lines, cur_font, pad, inner, y, CUR_LH,
                self._line_shown, rise=rise, alpha=alpha, shine=shine,
            )
            pill_h = min(cur_h, 18.0 * sq)
            if done_p is not None:
                pulse = math.sin(done_p * math.pi)
                pill_h *= 1.0 + 0.35 * pulse
                accent = min(1.0, accent + 0.15 * pulse)
            self._draw_accent(painter, pad - 9.0 * sq, y + cur_h / 2.0, pill_h, accent)

        # 2. next lyric eases into its resting slot
        if nxt_lines:
            if animating and self._prev_text:
                next_p = _clamp01((u - 0.40) / 0.60)
                next_e = _ease_out_cubic(next_p)
                nxt_y = y + cur_h + gap + 16.0 * sq * (1.0 - next_e)
                self._draw_block(
                    painter, nxt_lines, nxt_font, pad, inner, nxt_y, NXT_LH, NEXT_ALPHA * next_e, color=nxt_color
                )
            elif animating:
                na = _clamp01(u / 0.45)
                self._draw_block(
                    painter, nxt_lines, nxt_font, pad, inner, y + cur_h + gap, NXT_LH, NEXT_ALPHA * na, color=nxt_color
                )
            else:
                self._draw_block(
                    painter, nxt_lines, nxt_font, pad, inner, y + cur_h + gap, NXT_LH, NEXT_ALPHA, color=nxt_color
                )

        self._draw_progress(painter, pad)

    def _paint_square(self, painter: QPainter) -> None:
        if self._show_title:
            self._paint_header(painter)
        # Scaled local metrics shadow the module constants for this paint.
        _sq = self._sq_scale()
        _ls = self._line_spacing
        SQ_CUR_LINE_H = 29.0 * _sq * _ls
        SQ_NEXT_LINE_H = 19.0 * _sq * _ls
        pad = self._pad_x()
        inner = self.width() - 2.0 * pad
        cur_font = self._font(max(14, int(round(SQ_CUR_PX * _sq))), QFont.Weight.DemiBold)
        nxt_font = self._font(max(10, int(round(SQ_NEXT_PX * _sq))), QFont.Weight.Normal)
        secondary = self._secondary_text()
        nxt_color = self._highlight() if (self._trans_cur and not self._caption_mode) else (255, 255, 255)

        if self._caption_mode:
            cur_lines = self._wrap(self._cur_text, cur_font, inner)
            nxt_lines = self._wrap(secondary, nxt_font, inner)
            y, cur_h, gap = self._square_layout(cur_lines, nxt_lines, SQ_CUR_LINE_H, SQ_NEXT_LINE_H, SQ_GAP * _sq)
            if cur_lines:
                self._draw_block(painter, cur_lines, cur_font, pad, inner, y, SQ_CUR_LINE_H, 1.0)
                self._draw_accent(painter, pad - 9.0, y + cur_h / 2.0, min(cur_h, 18.0), 0.85)
            if nxt_lines:
                self._draw_block(painter, nxt_lines, nxt_font, pad, inner, y + cur_h + gap, SQ_NEXT_LINE_H, NEXT_ALPHA)
            return

        u = 1.0
        if self._anim_start is not None:
            u = min(1.0, (time.monotonic() - self._anim_start) / self._anim_duration())
        animating = self._anim_start is not None and u < 1.0
        if self._animation == "karaoke":
            self._paint_square_karaoke(painter, _sq, pad, inner, cur_font, nxt_font)
            return
        if not animating or self._animation == "fade":
            cur_lines = self._wrap(self._cur_text, cur_font, inner)
            nxt_lines = self._wrap(secondary, nxt_font, inner)
            y, cur_h, gap = self._square_layout(cur_lines, nxt_lines, SQ_CUR_LINE_H, SQ_NEXT_LINE_H, SQ_GAP * _sq)
            if not animating:
                if cur_lines:
                    self._draw_block(painter, cur_lines, cur_font, pad, inner, y, SQ_CUR_LINE_H, 1.0)
                    self._draw_accent(painter, pad - 9.0, y + cur_h / 2.0, min(cur_h, 18.0), 0.85)
                if nxt_lines:
                    self._draw_block(painter, nxt_lines, nxt_font, pad, inner, y + cur_h + gap, SQ_NEXT_LINE_H, NEXT_ALPHA, color=nxt_color)
            else:
                fade = _ease_out_cubic(u)
                old_cur = self._wrap(self._prev_text, cur_font, inner)
                old_nxt = self._wrap(self._cur_text, nxt_font, inner)
                oy, och, ogap = self._square_layout(old_cur, old_nxt, SQ_CUR_LINE_H, SQ_NEXT_LINE_H, SQ_GAP * _sq)
                self._draw_block(painter, old_cur, cur_font, pad, inner, oy, SQ_CUR_LINE_H, 1.0 - fade)
                self._draw_block(painter, old_nxt, nxt_font, pad, inner, oy + och + ogap, SQ_NEXT_LINE_H, NEXT_ALPHA * (1.0 - fade))
                self._draw_block(painter, cur_lines, cur_font, pad, inner, y, SQ_CUR_LINE_H, fade)
                if cur_lines:
                    self._draw_accent(painter, pad - 9.0, y + cur_h / 2.0, min(cur_h, 18.0), 0.85 * fade)
                self._draw_block(painter, nxt_lines, nxt_font, pad, inner, y + cur_h + gap, SQ_NEXT_LINE_H, NEXT_ALPHA * fade, color=nxt_color)
            self._draw_progress(painter, pad)
            return

        # ---- signature transition ----
        cur_lines = self._wrap(self._cur_text, cur_font, inner)
        nxt_lines = self._wrap(secondary, nxt_font, inner)
        old_lines = self._wrap(self._prev_text, cur_font, inner)
        y, cur_h, gap = self._square_layout(cur_lines, nxt_lines, SQ_CUR_LINE_H, SQ_NEXT_LINE_H, SQ_GAP * _sq)
        old_h = len(old_lines) * SQ_CUR_LINE_H

        # 1. outgoing block glides up and fades out
        out_p = _clamp01(u / 0.38)
        out_e = _ease_out_cubic(out_p)
        if old_lines:
            self._draw_block(painter, old_lines, cur_font, pad, inner, y - 26.0 * out_e, SQ_CUR_LINE_H, 1.0 - out_p)
            self._draw_accent(painter, pad - 9.0, y - 26.0 * out_e + old_h / 2.0, min(old_h, 18.0), 0.85 * (1.0 - out_p))

        # 2. incoming block rises from the next-line slot with a spring pop
        in_p = _clamp01((u - 0.20) / 0.72)
        cur_y = y
        if cur_lines and in_p > 0.0:
            in_pos = _ease_out_cubic(in_p)
            start_y = y + cur_h + gap
            cur_y = start_y + (y - start_y) * in_pos
            in_alpha = 0.35 + 0.65 * _clamp01(in_p / 0.55)
            self._draw_block(painter, cur_lines, cur_font, pad, inner, cur_y, SQ_CUR_LINE_H, in_alpha)

            sweep_p = _clamp01((u - 0.40) / 0.52)
            if 0.0 < sweep_p < 1.0 and in_p > 0.3:
                band_x = pad - 34.0 + (inner + 68.0) * _ease_out_cubic(sweep_p)
                outer = QRectF(band_x - 52.0, cur_y - 4.0, 104.0, cur_h + 10.0)
                inner_band = QRectF(band_x - 24.0, cur_y - 4.0, 48.0, cur_h + 10.0)
                self._draw_block(painter, cur_lines, cur_font, pad, inner, cur_y, SQ_CUR_LINE_H, 0.55,
                                 clip_band=outer, color=self._highlight())
                self._draw_block(painter, cur_lines, cur_font, pad, inner, cur_y, SQ_CUR_LINE_H, 0.95,
                                 clip_band=inner_band, color=(255, 255, 255))

            self._draw_accent(painter, pad - 9.0, cur_y + cur_h / 2.0, min(cur_h, 18.0), 0.85 * _ease_out_cubic(in_p))

        # 3. new next block slides into its resting slot
        next_p = _clamp01((u - 0.42) / 0.58)
        if nxt_lines and next_p > 0.0:
            next_e = _ease_out_cubic(next_p)
            nxt_y = y + cur_h + gap + 16.0 * (1.0 - next_e)
            self._draw_block(painter, nxt_lines, nxt_font, pad, inner, nxt_y, SQ_NEXT_LINE_H, NEXT_ALPHA * next_e, color=nxt_color)

        self._draw_progress(painter, pad)
