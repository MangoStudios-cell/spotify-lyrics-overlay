"""Spotify Lyrics Overlay - live synced lyrics in the corner of your screen.

Run:  python main.py [--debug]
Right-click the widget (while unlocked) for shape / theme / animation / media controls.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import queue
import random
import sys
import threading
import time
import traceback
from bisect import bisect_right
from collections import deque
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QActionGroup,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QStyle,
    QSystemTrayIcon,
)

import settings as settings_store
from artwork import dominant_color
from audio_reactive import AudioReactive
from call_captions import VoiceCaptioner
from call_captions import probe_runtime as captions_runtime
from captions_ui import CaptionsDialog
from hotkeys import MOD_ALT, MOD_CONTROL, MOD_SHIFT, VK, HotkeyManager
from lyrics import Lyrics, LyricsClient, LyricsCandidate
from music import (
    MusicPlayer,
    SOURCE_LABELS,
    TrackResult,
    fetch_artwork_bytes,
    scan_local_library,
    youtube_search_url,
)
from overlay import ACCENTS, ANIMATIONS, LAYERS, SHAPES, THEMES, Overlay, foreground_hwnd
from prefs import PreferencesDialog
from presets import (
    export_look,
    extract_look,
    import_look,
    load_look_file,
    look_to_file_text,
    sanitize_look,
)
from search_ui import SearchPlayDialog
from spotify import Playback, SpotifyListener
from translate import LANGUAGES, Translator, normalize_lang
from updater import UpdateError, UpdateInfo, check_for_update, launch_update
from version import APP_VERSION, RELEASES_PAGE

APP_TITLE = "Spotify Lyrics Overlay"
BUILTIN_APP_ID = "builtin:SpotifyLyricsOverlay"
OFFSET_APP_LIMIT_MS = 5000
TRANSLATE_LIMIT = 200
# Test harnesses set SLO_TEST=1 so their Controller runs never append to run.log.
_QUIET_LOGS = os.environ.get("SLO_TEST") == "1"
APP_DIR = Path(__file__).resolve().parent
STARTUP_VBS_NAME = "SpotifyLyricsOverlay.vbs"
TICK_MS = 50
PAUSE_HIDE_GRACE = 2.5
OFFSET_STEP_MS = 100
OFFSET_LIMIT_MS = 5000
TOP_REFRESH_MS = 8000
AGGRESSIVE_TOP_REFRESH_MS = 1000
OPACITY_CHOICES = (40, 55, 70, 85)
SIZE_PRESETS = (("Small", 0.8), ("Medium", 1.0), ("Large", 1.3), ("Extra large", 1.6))
# Image types picked up from the watched picture folder (Qt reads all of these).
PICTURE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".bmp", ".gif"}

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
KEYEVENTF_KEYUP = 0x0002

PLACEHOLDER_LOADING = "Loading lyrics\u2026"
PLACEHOLDER_NONE = "No synced lyrics found"
PLACEHOLDER_INTRO = "\u266a"
PLACEHOLDER_IDLE = "Nothing playing \u2014 play a song"
ERROR_LOG = APP_DIR / "error.log"
RUN_LOG = APP_DIR / "run.log"

_user32 = ctypes.WinDLL("user32", use_last_error=True)


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouse_data", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("time", ctypes.c_uint),
        ("extra_info", ctypes.c_void_p),
    ]


class _KeybdInput(ctypes.Structure):
    _fields_ = [
        ("vk", ctypes.c_ushort),
        ("scan", ctypes.c_ushort),
        ("flags", ctypes.c_uint),
        ("time", ctypes.c_uint),
        ("extra_info", ctypes.c_void_p),
    ]


class _HardwareInput(ctypes.Structure):
    _fields_ = [
        ("msg", ctypes.c_uint),
        ("param_l", ctypes.c_ushort),
        ("param_h", ctypes.c_ushort),
    ]


class _InputUnion(ctypes.Union):
    _fields_ = [("mi", _MouseInput), ("ki", _KeybdInput), ("hi", _HardwareInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint), ("u", _InputUnion)]


_user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(_Input), ctypes.c_int)
_user32.SendInput.restype = ctypes.c_uint


def _send_media_key(vk: int) -> bool:
    """Send a media/volume virtual key via SendInput (keybd_event is deprecated)."""
    events = (_Input * 2)()
    for index, flags in enumerate((0, KEYEVENTF_KEYUP)):
        events[index].type = 1  # INPUT_KEYBOARD
        events[index].u.ki.vk = vk
        events[index].u.ki.scan = 0
        events[index].u.ki.flags = flags
        events[index].u.ki.time = 0
        events[index].u.ki.extra_info = None
    return _user32.SendInput(2, events, ctypes.sizeof(_Input)) == 2


def startup_script_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
        / STARTUP_VBS_NAME
    )


def _launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    pythonw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    return f'"{pythonw}" "{APP_DIR / "main.py"}"'


def set_start_with_windows(enabled: bool) -> bool:
    """Create or remove a tiny silent launcher in the user's Startup folder."""
    path = startup_script_path()
    try:
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            command = _launch_command().replace('"', '""')
            line = f'CreateObject("WScript.Shell").Run "{command}", 0, False\r\n'
            path.write_text(line, encoding="utf-16")
        elif path.exists():
            path.unlink()
        return True
    except OSError as exc:
        print(f"[startup] {exc}")
        return False


def make_tray_icon() -> QIcon:
    icon_path = APP_DIR / "app.ico"
    if icon_path.exists():
        icon = QIcon(str(icon_path))
        if not icon.isNull():
            return icon
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(QColor(255, 255, 255, 80), 2))
    painter.setBrush(QColor(16, 16, 19, 240))
    painter.drawRoundedRect(3, 3, 58, 58, 16, 16)
    pen = QPen(QColor(255, 255, 255, 240), 4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    for index, width in enumerate((28, 34, 20)):
        y = 23 + index * 9
        painter.drawLine(QPointF(18, y), QPointF(18 + width, y))
    painter.end()
    return QIcon(pixmap)


class LyricsWorker(threading.Thread):
    """Fetches lyrics off the UI thread; one request per track at a time."""

    def __init__(self, client: LyricsClient):
        super().__init__(name="lyrics-worker", daemon=True)
        self._client = client
        self._jobs: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._queued: set[str] = set()
        self.results: queue.Queue = queue.Queue()

    def request(self, playback) -> None:
        with self._lock:
            if playback.key in self._queued:
                return
            self._queued.add(playback.key)
        self._jobs.put(playback)

    def forget(self, key: str) -> None:
        with self._lock:
            self._queued.discard(key)
        self._client.forget(key)

    def ack(self, key: str) -> None:
        with self._lock:
            self._queued.discard(key)

    def run(self) -> None:
        while True:
            playback = self._jobs.get()
            if playback is None:
                return
            local_dirs = [Path(playback.local_path).parent] if getattr(playback, "local_path", "") else None
            try:
                lyrics = self._client.get(
                    playback.title, playback.artist, playback.album, playback.duration,
                    local_dirs=local_dirs,
                )
            except Exception as exc:
                print(f"[lyrics] {exc}")
                lyrics = None
            self.results.put((playback.key, lyrics))


class Controller:
    def __init__(self, app: QApplication, debug: bool = False):
        self.app = app
        self.debug = debug
        self.settings = settings_store.load()

        self.client = LyricsClient()
        self.overlay = Overlay(self.settings)
        self.worker = LyricsWorker(self.client)
        self.worker.start()
        self.listener = SpotifyListener(bool(self.settings.get("any_media_app")))
        self.listener.start()

        self._track_key = ""
        self._lyrics = None
        self._line_index: int | None = None
        self._last_active = 0.0
        self._no_lyrics = False
        self._visible = False
        self._playing: bool | None = None
        self._seen_playback = False
        self._manual_hidden = False  # tray-icon click hides until clicked again
        self._none_since: float | None = None  # first tick with no Spotify session
        self._fg_hwnd = 0  # last foreground window seen (layer re-assert trigger)
        self._fullscreen_warned = False
        self._tray_click_timer: QTimer | None = None
        # Watched picture folder: images dropped in here become the background.
        self._picture_dir = settings_store.PICTURES_DIR
        try:
            self._picture_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        # Snapshot existing files so only images dropped in *later* auto-apply.
        self._picture_state = self._picture_folder_state()
        self._picture_applied: str | None = None
        self._picture_applied_at = 0.0
        self._picture_swap_at = 0.0
        self._picture_unseen: list[str] = []
        self._picture_recent: list[str] = []
        self._picture_slide_index = -1
        self._picture_slide_files: list[tuple[str, float]] = []
        self._slideshow_key: tuple | None = None
        self._picture_check_at = 0.0

        # v1.3 subsystems (lazy; everything self-disables when unused)
        self.player = MusicPlayer(self.app)
        self.player.track_changed.connect(self._on_player_track)
        self.player.error.connect(self._on_player_error)
        self._builtin_focus_until = 0.0
        self._local_scan_thread: threading.Thread | None = None
        self._local_scan_done = False
        self._artwork_key = ""
        self._art_done_key = ""
        self._art_tried_smtc: set[str] = set()
        self._art_failed: dict[str, float] = {}
        self._translator = Translator()
        self._translation_key = ""
        self._translation_lines: list[str] = []
        self._translation_pending: set[str] = set()
        self._translation_cache: dict[str, list[str] | None] = {}
        self._translation_results: queue.Queue = queue.Queue()
        self._trans_reload_at = 0.0
        self._per_app_offsets: dict[str, int] = {
            str(k): int(v)
            for k, v in (self.settings.get("per_app_offsets") or {}).items()
            if isinstance(v, (int, float))
        }
        self._tap_state = "idle"
        self._tap_annotation: float | None = None
        self._tap_last_annotation: float | None = None
        self._reactive: AudioReactive | None = None
        self._reactive_levels = (0.0, 0.0, 0.0)
        self._reactive_poll_at = 0.0
        self._fullscreen_hidden = False
        self._fullscreen_poll_at = 0.0
        self._update_started = False
        self._update_event: queue.Queue = queue.Queue()
        self._update_info: UpdateInfo | None = None
        self._update_checked = False
        self._prefs_dialog: PreferencesDialog | None = None
        self._search_dialog: SearchPlayDialog | None = None
        self._captions_dialog: CaptionsDialog | None = None
        self._call_captioner = None
        self._caption_history: deque[tuple[str, str]] = deque(maxlen=2)
        self._caption_speakers: list[str] = []
        self._caption_clear_at = 0.0
        self._caption_events_at = 0.0
        self._caption_title_mode = False
        self._lyric_search_token = 0
        self._lyric_search_results: queue.Queue = queue.Queue()
        self._lyric_candidates: dict[int, LyricsCandidate] = {}
        self._override_duration = 0.0
        self._last_caption_id = 0
        self._shown_caption_text = ""
        self._force_track_refresh = False
        self._art_queue: queue.Queue = queue.Queue()
        self._art_pending_key = ""
        self._translation_jobs: queue.Queue = queue.Queue()
        self._translation_requested = ""
        self._translation_result_key = ""
        self._translation_result_lines: list[str] = []
        self._translation_thread: threading.Thread | None = None
        self._translation_shown = False
        self._translation_text_shown = ""
        self._tap_armed_at = 0.0
        self._tap_release = None
        self._tap_target_key = ""
        self._tap_preview: tuple[str, int] | None = None
        self._tap_confirm_at = 0.0
        self._cur_title = ""
        self._cur_artist = ""
        self._update_user_initiated = False
        self._caption_last_activity = 0.0
        self._caption_waiting_shown = False
        self._caption_failed = False
        self._caption_status_text = ""
        self._caption_status_error = False
        self._caption_partial: tuple[str, str] | None = None
        self._caption_partial_at = 0.0
        self._caption_error_logged = ""
        self._audio_reactive_error_logged = False
        self._event_log: deque[str] = deque(maxlen=8)
        self._local_library: list[TrackResult] = []
        self._local_library_scanning = False
        self._artwork_tried: set[str] = set()
        self._art_prev_key = ""
        self._art_tried_key = ""
        self._next_slide_at = 0.0
        self._update_auto_at = time.monotonic() + 6.0
        self._picture_applying = False
        self._call_captions_shown = False

        self.overlay.lock_changed.connect(self._on_lock_changed)
        self.overlay.moved.connect(self._on_moved)
        self.overlay.resized.connect(self._on_resized)
        self.overlay.menu_requested.connect(self._show_overlay_menu)

        self.menu: QMenu | None = None
        self.hotkeys: HotkeyManager | None = None
        try:
            self.tray = QSystemTrayIcon(make_tray_icon(), self.app)
            self.tray.setToolTip(APP_TITLE)
            self.tray.activated.connect(self._on_tray_activated)
            self._refresh_tray_menu()
            self.tray.show()
            if self.tray.supportsMessages():
                self.tray.showMessage(
                    APP_TITLE,
                    "Running in the system tray (bottom-right, by the clock).\n"
                    "Left-click its icon to show/hide the lyrics.\n"
                    "Right-click for Playback / Design / Lyrics / App menu.",
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )
        except Exception as exc:  # tray trouble must not hide the widget
            self._log(f"tray unavailable: {exc}")
            try:
                self.tray.hide()
            except Exception:
                pass

        try:
            self._register_hotkeys()
        except Exception as exc:
            self._log(f"hotkeys unavailable: {exc}")

        self.timer = QTimer()
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

        self._tray_click_timer = QTimer(self.app)
        self._tray_click_timer.setSingleShot(True)
        self._tray_click_timer.setInterval(260)
        self._tray_click_timer.timeout.connect(self._single_tray_click)

        self.top_timer = QTimer()
        self.top_timer.setInterval(self._top_refresh_ms())
        self.top_timer.timeout.connect(lambda: self._refresh_layer("timer"))
        self.top_timer.start()

        # Cheap poll of the pictures folder (one scandir ~0.05 ms); no-op
        # when the folder does not exist or nothing changed in it.
        self.picture_timer = QTimer(self.app)
        self.picture_timer.setInterval(1200)
        self.picture_timer.timeout.connect(self._poll_picture_folder)
        self.picture_timer.start()

        self.tooltip_timer = QTimer()
        self.tooltip_timer.setInterval(5000)
        self.tooltip_timer.timeout.connect(self._update_tooltip)
        self.tooltip_timer.start()

        try:
            self._sync_reactive()
        except Exception as exc:
            self._log(f"audio-reactive unavailable: {exc}")

        self._update_tooltip()
        self._log(f"started: shape={self.overlay.shape_id()} locked={self.overlay.is_locked()}")

    # -- setup ------------------------------------------------------------

    def _register_hotkeys(self) -> None:
        self.hotkeys = HotkeyManager(self.app)
        combos = (
            ("Ctrl+Shift+L", MOD_CONTROL | MOD_SHIFT, VK["L"], self.toggle_lock),
            # Second, easier-to-remember unlock shortcut (always unlocks + shows).
            ("Ctrl+Alt+L", MOD_CONTROL | MOD_ALT, VK["L"], self.unlock_overlay),
            ("Ctrl+Alt+Space", MOD_CONTROL | MOD_ALT, VK["SPACE"], lambda: self.media("toggle")),
            ("Ctrl+Alt+Right", MOD_CONTROL | MOD_ALT, VK["RIGHT"], lambda: self.media("next")),
            ("Ctrl+Alt+Left", MOD_CONTROL | MOD_ALT, VK["LEFT"], lambda: self.media("previous")),
            ("Ctrl+Alt+Up", MOD_CONTROL | MOD_ALT, VK["UP"], lambda: self.volume("up")),
            ("Ctrl+Alt+Down", MOD_CONTROL | MOD_ALT, VK["DOWN"], lambda: self.volume("down")),
            ("Ctrl+Alt+M", MOD_CONTROL | MOD_ALT, VK["M"], lambda: self.volume("mute")),
            ("Ctrl+Shift+[", MOD_CONTROL | MOD_SHIFT, VK["["], lambda: self.change_offset(-OFFSET_STEP_MS)),
            ("Ctrl+Shift+]", MOD_CONTROL | MOD_SHIFT, VK["]"], lambda: self.change_offset(OFFSET_STEP_MS)),
            ("Ctrl+Shift+T", MOD_CONTROL | MOD_SHIFT, VK["T"], self.tap_sync_hotkey),
            ("Ctrl+Shift+Q", MOD_CONTROL | MOD_SHIFT, VK["Q"], self.quit),
        )
        for name, modifiers, vk, callback in combos:
            if self.hotkeys.register(name, modifiers, vk, callback):
                self._log(f"hotkey ready: {name}")

    # -- menus ------------------------------------------------------------

    def _opt_icon(self, enum_name: str) -> QIcon:
        """Qt standard icon by enum name, or an empty icon if unavailable."""
        value = getattr(QStyle.StandardPixmap, enum_name, None)
        if value is None:
            return QIcon()
        try:
            return self.app.style().standardIcon(value)
        except Exception:
            return QIcon()

    def _action(self, menu: QMenu, text: str, slot, *, enabled: bool = True,
                checkable: bool = False, checked: bool = False, icon: QIcon | None = None,
                group: QActionGroup | None = None):
        action = menu.addAction(text)
        if icon is not None and not icon.isNull():
            action.setIcon(icon)
        action.setEnabled(enabled)
        if checkable:
            action.setCheckable(True)
            action.setChecked(bool(checked))
            if group is not None:
                group.addAction(action)  # exclusive choice: one checkmark at a time
            action.toggled.connect(lambda state, target=slot: target(bool(state)))
        else:
            action.triggered.connect(lambda _checked=False, target=slot: target())
        return action

    def _build_menu(self) -> QMenu:
        menu = QMenu()
        overlay = self.overlay
        playback = self.active_playback()
        playing = bool(playback is not None and playback.playing)

        if playback is None:
            menu.addAction("No track playing").setEnabled(False)
        else:
            state = "Playing" if playing else "Paused"
            menu.addAction(f"{state}: {playback.title} - {playback.artist}".strip(" -")).setEnabled(False)
        menu.addSeparator()

        # -- category: Playback
        playback_menu = menu.addMenu("Playback")
        playback_menu.setIcon(self._opt_icon("SP_MediaPause" if playing else "SP_MediaPlay"))
        self._action(playback_menu, ("Pause" if playing else "Play") + "\tCtrl+Alt+Space",
                     lambda: self.media("toggle"), enabled=playback is not None,
                     icon=self._opt_icon("SP_MediaPause" if playing else "SP_MediaPlay"))
        self._action(playback_menu, "Next track\tCtrl+Alt+Right", lambda: self.media("next"),
                     enabled=playback is not None, icon=self._opt_icon("SP_MediaSkipForward"))
        self._action(playback_menu, "Previous track\tCtrl+Alt+Left", lambda: self.media("previous"),
                     enabled=playback is not None, icon=self._opt_icon("SP_MediaSkipBackward"))
        self._action(playback_menu, "Stop", lambda: self.media("stop"),
                     enabled=playback is not None, icon=self._opt_icon("SP_MediaStop"))
        playback_menu.addSeparator()
        player = getattr(self, "player", None)
        self._action(playback_menu, "Search & Play songs\u2026 (free, no ads)", self.open_search,
                     icon=self._opt_icon("SP_FileDialogContentsView"))
        self._action(playback_menu, "Open now playing in YouTube (browser)", self.open_current_in_youtube,
                     enabled=playback is not None, icon=self._opt_icon("SP_ComputerIcon"))
        self._action(playback_menu, "Stop built-in player", self.stop_playback,
                     enabled=player is not None and player.has_track())
        playback_menu.addSeparator()
        self._action(playback_menu, "Volume up\tCtrl+Alt+Up", lambda: self.volume("up"),
                     icon=self._opt_icon("SP_MediaVolume"))
        self._action(playback_menu, "Volume down\tCtrl+Alt+Down", lambda: self.volume("down"),
                     icon=self._opt_icon("SP_MediaVolumeDown"))
        self._action(playback_menu, "Mute\tCtrl+Alt+M", lambda: self.volume("mute"),
                     icon=self._opt_icon("SP_MediaVolumeMuted"))

        lock_menu = menu.addMenu("Lock")
        self._action(
            lock_menu,
            "Lock (click-through)\tCtrl+Shift+L",
            lambda locked: overlay.set_locked(locked, emit=True),
            checkable=True,
            checked=overlay.is_locked(),
        )
        self._action(
            lock_menu,
            "Unlock + show controls\tCtrl+Alt+L",
            lambda: self.unlock_overlay(),
            enabled=overlay.is_locked(),
            icon=self._opt_icon("SP_FileDialogDetailedView"),
        )
        lock_menu.addSeparator()
        lock_menu.addAction("Tray icon: click to show/hide, double-click toggles lock").setEnabled(False)
        menu.addSeparator()

        # -- category: Design
        design_menu = menu.addMenu("Design")
        shape_menu = design_menu.addMenu("Shape")
        shape_group = QActionGroup(shape_menu)
        for shape_id, info in SHAPES.items():
            self._action(shape_menu, info["label"], lambda on, sid=shape_id: on and self.set_shape(sid),
                         checkable=True, checked=overlay.shape_id() == shape_id, group=shape_group)

        theme_menu = design_menu.addMenu("Theme")
        theme_group = QActionGroup(theme_menu)
        for theme_id, info in THEMES.items():
            self._action(theme_menu, info[0], lambda on, tid=theme_id: on and self.set_theme(tid),
                         checkable=True, checked=overlay.theme_id() == theme_id, group=theme_group)
        theme_menu.addSeparator()
        self._action(theme_menu, "Custom color (color wheel)\u2026", lambda on: on and self.choose_custom_color(),
                     checkable=True, checked=overlay.theme_id() == "custom", group=theme_group)
        self._action(theme_menu, "Picture folder\u2026 (drag an image in)",
                     lambda on: on and self.choose_picture(),
                     checkable=True, checked=overlay.theme_id() == "picture", group=theme_group)
        theme_menu.addSeparator()
        self._action(theme_menu, "Open picture folder (drag an image in)",
                     lambda: self.open_picture_folder())
        if overlay.theme_id() == "picture":
            if overlay.custom_image():
                self._action(theme_menu, "Use bundled meadow picture",
                             lambda _on: self.set_picture(None))
            else:
                theme_menu.addAction("Using bundled meadow picture").setEnabled(False)
            self._action(theme_menu, "Clear picture (back to Midnight)",
                         lambda _on: self.set_theme("midnight", None))

        size_menu = design_menu.addMenu("Size")
        size_group = QActionGroup(size_menu)
        current_scale = overlay.size_scale()
        for label, factor in SIZE_PRESETS:
            self._action(
                size_menu, f"{label} ({factor:.1f}x)",
                lambda on, f=factor: on and self.set_size_preset(f),
                checkable=True,
                checked=abs(current_scale - factor) <= 0.06,
                group=size_group,
            )
        size_menu.addSeparator()
        size_menu.addAction("Drag the bottom-right corner (when unlocked) to resize freely").setEnabled(False)
        size_menu.addAction("Square keeps 1:1; Bar resizes freely").setEnabled(False)

        effects_menu = design_menu.addMenu("Effects")
        self._action(effects_menu, "Glow text", lambda on: self.set_glow(on),
                     checkable=True, checked=overlay.glow_enabled())
        self._action(effects_menu, "Aurora background", lambda on: self.set_aurora(on),
                     checkable=True, checked=overlay.aurora_enabled())
        effects_menu.addSeparator()
        effects_menu.addAction("Glow halos the current lyric; Aurora drifts while playing").setEnabled(False)

        layer_menu = design_menu.addMenu("Layer")
        layer_group = QActionGroup(layer_menu)
        for layer_id, label in LAYERS.items():
            self._action(layer_menu, label, lambda on, lid=layer_id: on and self.set_layer(lid),
                         checkable=True, checked=overlay.layer_mode() == layer_id, group=layer_group)
        layer_menu.addSeparator()
        layer_menu.addAction("Aggressive re-checks every second + on focus/track/line changes").setEnabled(False)
        layer_menu.addAction("True exclusive-fullscreen games still sit above any overlay").setEnabled(False)

        accent_menu = design_menu.addMenu("Accent")
        accent_group = QActionGroup(accent_menu)
        for accent_id, info in ACCENTS.items():
            self._action(accent_menu, info[0], lambda on, aid=accent_id: on and self.set_accent(aid),
                         checkable=True, checked=(not overlay.auto_accent_enabled() and overlay.accent_id() == accent_id),
                         group=accent_group)
        accent_menu.addSeparator()
        self._action(accent_menu, "Automatic from album art", lambda on: self.set_auto_accent(on),
                     checkable=True, checked=overlay.auto_accent_enabled())

        art_menu = design_menu.addMenu("Album art")
        art_group = QActionGroup(art_menu)
        art_labels = {
            "off": "Off",
            "card": "Tile on the card / bar",
            "header": "Small header icon",
            "background": "As the background",
        }
        for mode in ("off", "card", "header", "background"):
            self._action(art_menu, art_labels[mode], lambda on, m=mode: on and self.set_artwork_mode(m),
                         checkable=True, checked=self.settings.get("artwork_mode", "off") == mode, group=art_group)
        art_menu.addSeparator()
        self._action(art_menu, "Automatic accent from artwork", lambda on: self.set_auto_accent(on),
                     checkable=True, checked=overlay.auto_accent_enabled())
        art_menu.addAction("Album art comes from the playing app or Search & Play").setEnabled(False)

        polish_menu = design_menu.addMenu("Background polish")
        fit_menu = polish_menu.addMenu("Fit")
        fit_group = QActionGroup(fit_menu)
        for fit_id, fit_label in (("cover", "Cover (zoom + crop)"), ("contain", "Contain (letterbox)"),
                                   ("stretch", "Stretch")):
            self._action(fit_menu, fit_label, lambda on, f=fit_id: on and self.set_setting("bg_fit", f),
                         checkable=True, checked=self.settings.get("bg_fit", "cover") == fit_id, group=fit_group)
        for fit_x, fit_y, label in ((0.5, 0.0, "Focus top"), (0.5, 0.5, "Focus centre"),
                                     (0.5, 1.0, "Focus bottom"), (0.0, 0.5, "Focus left"),
                                     (1.0, 0.5, "Focus right")):
            self._action(polish_menu, label, lambda _on, fx=fit_x, fy=fit_y: self.set_bg_focus(fx, fy))
        polish_menu.addSeparator()
        self._action(polish_menu, "Blur background", lambda on: self.set_setting("bg_blur", 9 if on else 0),
                     checkable=True, checked=int(self.settings.get("bg_blur") or 0) > 0)
        self._action(polish_menu, "Darken background", lambda on: self.set_setting("bg_dim", 0.35 if on else 0.0),
                     checkable=True, checked=float(self.settings.get("bg_dim") or 0.0) > 0.01)
        polish_menu.addSeparator()
        slide_menu = polish_menu.addMenu("Picture slideshow")
        for seconds, label in ((0, "Off"), (15, "Every 15 seconds"), (30, "Every 30 seconds"),
                               (60, "Every minute"), (300, "Every 5 minutes")):
            self._action(slide_menu, label, lambda on, s=seconds: on and self.set_setting("slideshow_seconds", s),
                         checkable=True, checked=int(self.settings.get("slideshow_seconds") or 0) == seconds,
                         group=QActionGroup(slide_menu))
        slide_menu.addSeparator()
        self._action(slide_menu, "Next picture now", self.next_picture)

        snap_menu = design_menu.addMenu("Snap position")
        for corner, label in (("top-left", "Top left"), ("top-right", "Top right"),
                              ("bottom-left", "Bottom left"), ("bottom-right", "Bottom right"),
                              ("center", "Centre")):
            self._action(snap_menu, label, lambda _on, c=corner: self.snap_to(corner))
        snap_menu.addSeparator()
        self._action(snap_menu, "Reset position (default corner)", self.reset_position)

        anim_menu = design_menu.addMenu("Animation")
        anim_group = QActionGroup(anim_menu)
        for anim_id, label in ANIMATIONS.items():
            self._action(anim_menu, label, lambda on, an=anim_id: on and self.set_animation(an),
                         checkable=True, checked=overlay.animation() == anim_id, group=anim_group)

        opacity_menu = design_menu.addMenu("Background opacity")
        opacity_group = QActionGroup(opacity_menu)
        current_percent = int(round(overlay.bg_opacity() * 100))
        for percent in OPACITY_CHOICES:
            self._action(opacity_menu, f"{percent}%", lambda on, p=percent: on and self.set_opacity(p / 100.0),
                         checkable=True, checked=abs(percent - current_percent) <= 7, group=opacity_group)

        design_menu.addSeparator()
        self._action(design_menu, "Show progress bar", lambda on: self.set_show_progress(on),
                     checkable=True, checked=overlay.show_progress_enabled())
        self._action(design_menu, "Show song info", lambda on: self.set_show_title(on),
                     checkable=True, checked=overlay.show_title_enabled())
        self._action(design_menu, "Audio-reactive glow & pulse (optional)", lambda on: self.set_setting("audio_reactive", on),
                     checkable=True, checked=bool(self.settings.get("audio_reactive")))
        design_menu.addSeparator()
        self._action(design_menu, "Preferences\u2026 (fonts, background, lyrics\u2026)", self.open_preferences,
                     icon=self._opt_icon("SP_FileDialogDetailedView"))
        look_menu = design_menu.addMenu("Shareable look codes")
        self._action(look_menu, "Copy my look code", self.copy_look_code)
        self._action(look_menu, "Import look code\u2026", self.import_look_code)
        self._action(look_menu, "Save look file\u2026", self.save_look_file)
        self._action(look_menu, "Load look file\u2026", self.load_look_file)
        self._action(design_menu, "Reset position", self.reset_position)

        # -- category: Lyrics
        lyrics_menu = menu.addMenu("Lyrics")
        offset_menu = lyrics_menu.addMenu("Lyrics offset")
        offset_menu.addAction(f"Current: {int(self.settings.get('offset_ms') or 0) / 1000:+.1f} s").setEnabled(False)
        offset_menu.addSeparator()
        offset_menu.addAction("-0.1 s\tCtrl+Shift+[").triggered.connect(lambda: self.change_offset(-OFFSET_STEP_MS))
        offset_menu.addAction("+0.1 s\tCtrl+Shift+]").triggered.connect(lambda: self.change_offset(OFFSET_STEP_MS))
        offset_menu.addAction("Reset offset").triggered.connect(self.reset_offset)

        app_offset_menu = lyrics_menu.addMenu("This app's offset")
        app_id = self._active_app_id()
        app_offset = self._app_offset_ms(app_id) if app_id else 0
        app_offset_menu.addAction(
            f"{self._app_label(app_id) if app_id else 'No media app playing'}: {app_offset / 1000:+.2f} s"
        ).setEnabled(False)
        app_offset_menu.addSeparator()
        app_offset_menu.addAction("-0.1 s for this app").triggered.connect(
            lambda: self.change_app_offset(-OFFSET_STEP_MS))
        app_offset_menu.addAction("+0.1 s for this app").triggered.connect(
            lambda: self.change_app_offset(OFFSET_STEP_MS))
        app_offset_menu.addAction("Reset this app").triggered.connect(self.reset_app_offset)

        lyrics_menu.addSeparator()
        self._action(lyrics_menu, "Tap-to-sync\u2026\tCtrl+Shift+T (tap Space on the beat)",
                     self.start_tap_sync)
        lang_menu = lyrics_menu.addMenu("Translation (dual language)")
        lang_group = QActionGroup(lang_menu)
        current_lang = str(self.settings.get("translation_lang") or "")
        self._action(lang_menu, "Off", lambda on: on and self.set_translation_lang(""),
                     checkable=True, checked=not current_lang, group=lang_group)
        lang_menu.addSeparator()
        for code, name in LANGUAGES.items():
            self._action(lang_menu, name, lambda on, c=code: on and self.set_translation_lang(c),
                         checkable=True, checked=current_lang == code, group=lang_group)
        captions_menu = lyrics_menu.addMenu("Call captions (Discord presence)")
        self._action(captions_menu, "Call captions on/off", lambda on: self.set_call_captions(on),
                     checkable=True, checked=bool(self.settings.get("call_captions")))
        self._action(captions_menu, "Call captions window\u2026", self.open_captions)
        captions_menu.addSeparator()
        captions_menu.addAction("Hears the call + your mic as \u201cYou\u201d; names speakers").setEnabled(False)

        lyrics_menu.addSeparator()
        self._action(lyrics_menu, "Reload lyrics", self.reload_lyrics)
        self._action(lyrics_menu, "Find lyrics\u2026 (manual search)", self.open_find_lyrics,
                     icon=self._opt_icon("SP_FileDialogContentsView"))
        self._action(lyrics_menu, "Open local .lrc lyrics folder", self.open_local_lyrics_folder)
        self._action(lyrics_menu, "Clear saved lyric pick for this track", self.clear_override)

        # -- category: App
        app_menu = menu.addMenu("App")
        self._action(app_menu, "Preferences\u2026", self.open_preferences,
                     icon=self._opt_icon("SP_FileDialogDetailedView"))
        self._action(app_menu, "All media apps (Spotify, Apple Music, SoundCloud, browsers)",
                     self.set_any_app, checkable=True,
                     checked=bool(self.settings.get("any_media_app")))
        self._action(app_menu, "Hide while a game/app is fullscreen", lambda on: self.set_setting("hide_fullscreen", on),
                     checkable=True, checked=bool(self.settings.get("hide_fullscreen")))
        self._action(app_menu, "Start with Windows", self.set_start_with_windows,
                     checkable=True, checked=startup_script_path().exists())
        self._action(app_menu, "Pin tray icon in taskbar\u2026", self.open_tray_settings_help)
        app_menu.addSeparator()
        if self._update_info is not None:
            self._action(
                app_menu,
                f"Install v{self._update_info.version} now (keeps settings)",
                self.install_update,
            )
        update_label = f"Check for updates\u2026 (you have v{APP_VERSION})"
        if self._update_info is not None:
            update_label = f"Update available: v{self._update_info.version}\u2026"
        self._action(app_menu, update_label, self.check_updates_now)
        app_menu.addSeparator()
        self._action(menu, "Preferences\u2026", self.open_preferences)
        self._action(menu, "Quit\tCtrl+Shift+Q", self.quit)
        return menu

    def _refresh_tray_menu(self) -> None:
        # Rebuilt on track/state changes; drop the previous menu so a long
        # session does not accumulate detached QMenus. A menu problem must
        # never take the overlay down with it.
        try:
            previous = self.menu
            self.menu = self._build_menu()
            self.tray.setContextMenu(self.menu)
            if previous is not None:
                previous.deleteLater()
        except Exception as exc:
            self._log(f"menu build failed: {exc}")

    def _show_overlay_menu(self, global_pos) -> None:
        menu = self._build_menu()
        try:
            menu.exec(global_pos)
        finally:
            menu.deleteLater()

    # -- actions ----------------------------------------------------------

    def open_current_in_youtube(self) -> None:
        """Hand the now-playing song to a YouTube search in the default browser.

        Works for every followed app (Spotify, YouTube itself, SoundCloud,
        Apple Music, browsers) because it uses the same active Playback the
        overlay shows. The overlay only opens the browser; it does not
        download or stream YouTube media.
        """
        playback = self.active_playback()
        if playback is None or not (playback.title or "").strip():
            self._balloon("Nothing is playing yet.", 2500)
            return
        url = youtube_search_url(playback.title, playback.artist)
        if QDesktopServices.openUrl(QUrl(url)):
            self._log(f"opened in browser: YouTube search for {playback.title!r} by {playback.artist!r}")
        else:
            self._log("could not open default browser")
            self._balloon("Could not open the default browser.", 3000)

    def media(self, command: str) -> None:
        playback = self.active_playback()
        if playback is not None and self.is_builtin_playing(playback):
            if command == "toggle":
                self.toggle_pause()
                return
            if command == "next":
                if not self.player.next():
                    self._log("builtin next: end of queue")
                return
            if command == "previous":
                if not self.player.previous():
                    self._log("builtin previous: start of queue")
                return
            if command == "stop":
                self.stop_playback()
                return
        self.listener.command(command)
        self._log(f"media {command}")

    def volume(self, action: str) -> None:
        vk = {"up": VK_VOLUME_UP, "down": VK_VOLUME_DOWN, "mute": VK_VOLUME_MUTE}.get(action)
        if vk is None:
            return
        ok = _send_media_key(vk)
        self._log(f"volume {action} sent={ok}")

    def _on_lock_changed(self, locked: bool) -> None:
        self.settings["locked"] = bool(locked)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        if locked:
            self._balloon(
                "Locked \u2014 clicks pass through.\n"
                "Unlock with Ctrl+Alt+L (or Ctrl+Shift+L), or click the tray icon.",
                5000,
            )
        else:
            # Unlocking is a request for the controls: make sure the card is
            # actually on screen, even if a tray click had hidden it.
            self._manual_hidden = False
            self._set_overlay_visible(True)
        self._log(f"locked={locked}")

    def toggle_lock(self) -> None:
        self.overlay.toggle_locked()

    def unlock_overlay(self) -> None:
        """Unlock + show the card, regardless of the previous hidden state."""
        self._manual_hidden = False
        if self.overlay.is_locked():
            self.overlay.set_locked(False, emit=True)
        self._set_overlay_visible(True)
        if self.active_playback() is None and not self.settings.get("call_captions"):
            self.overlay.set_placeholder("", "", PLACEHOLDER_IDLE, animate=False)
        self._log("unlocked via shortcut/menu")

    def _balloon(self, message: str, msec: int = 4000) -> None:
        tray = getattr(self, "tray", None)
        if tray is None:
            return
        try:
            if tray.supportsMessages():
                tray.showMessage(APP_TITLE, message, QSystemTrayIcon.MessageIcon.Information, msec)
        except Exception:
            pass

    def _on_moved(self, x: int, y: int) -> None:
        self.settings["x"] = int(x)
        self.settings["y"] = int(y)
        settings_store.save(self.settings)

    def _on_resized(self, width: int, height: int) -> None:
        shape = self.overlay.shape_id()
        self.settings[f"{shape}_width"] = int(width)
        self.settings[f"{shape}_height"] = int(height)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"size {shape}={width}x{height}")

    def set_shape(self, shape: str) -> None:
        if shape not in SHAPES:
            return
        self.settings["shape"] = shape
        self.overlay.set_shape(shape)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"shape={shape}")

    def set_theme(self, theme_id: str, custom_bg: str | None = None) -> None:
        if theme_id not in THEMES and theme_id != "custom":
            return
        self.settings["theme"] = theme_id
        if custom_bg is not None:
            self.settings["custom_bg"] = custom_bg
        self.overlay.set_theme(theme_id, custom_bg)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"theme={theme_id}")

    def choose_custom_color(self) -> None:
        current = self.settings.get("custom_bg") or "#1d2130"
        color = QColorDialog.getColor(QColor(current), None, "Widget background color")
        if color.isValid():
            self.set_theme("custom", color.name())
        else:
            self._refresh_tray_menu()

    def _picture_folder_state(self) -> dict[str, tuple[int, int]]:
        """Snapshot of image files in the picture folder: path -> (mtime_ns, size)."""
        folder = self._picture_dir
        state: dict[str, tuple[int, int]] = {}
        try:
            if not folder.is_dir():
                return state
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if not entry.is_file():
                            continue
                        if os.path.splitext(entry.name)[1].lower() not in PICTURE_EXTS:
                            continue
                        info = entry.stat()
                        state[entry.path] = (info.st_mtime_ns, info.st_size)
                    except OSError:
                        continue
        except OSError as exc:
            self._log(f"picture folder unreadable: {exc}")
        return state

    def _in_picture_folder(self, path: str) -> bool:
        try:
            return Path(path).resolve().parent == self._picture_dir.resolve()
        except OSError:
            return False

    def open_picture_folder(self) -> bool:
        """Open the picture folder in Explorer (created if missing)."""
        folder = self._picture_dir
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(str(folder))  # noqa: S606 - open our own folder in Explorer
            else:
                import subprocess

                subprocess.Popen(["explorer", str(folder)])
            return True
        except OSError as exc:
            self._log(f"could not open picture folder {folder}: {exc}")
            self._balloon(f"Could not open the picture folder:\n{folder}", 5000)
            return False

    def choose_picture(self) -> None:
        """Open the picture folder; any image dragged into it becomes the background."""
        try:
            self._picture_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._log(f"could not create picture folder: {exc}")
            self._balloon(f"Could not create the picture folder:\n{self._picture_dir}", 5000)
            return
        # Show the bundled meadow right away as feedback; a dropped image
        # replaces it automatically within about a second.
        if self.overlay.theme_id() != "picture":
            self.set_picture(None)
        self._poll_picture_folder()
        if self.open_picture_folder():
            self._balloon(
                "Drag an image into this folder (PNG, JPG, WEBP, BMP or GIF).\n"
                "The overlay uses it as the background automatically.",
                6000,
            )

    def _poll_picture_folder(self) -> None:
        """Apply new/changed images dropped into the picture folder."""
        try:
            state = self._picture_folder_state()
            if state == self._picture_state:
                return
            previous = self._picture_state
            self._picture_state = state

            changed = [p for p, meta in state.items() if previous.get(p) != meta]
            if changed:
                # Most recently modified dropped image first; skip unreadable files.
                changed.sort(key=lambda p: state[p][0], reverse=True)
                for path in changed:
                    if QImage(path).isNull():
                        self._log(f"picture folder: skipping unreadable {os.path.basename(path)}")
                        continue
                    self.set_picture(path)
                    self._log(f"picture folder: applied {os.path.basename(path)}")
                    self._balloon(f"Background picture: {os.path.basename(path)}", 3000)
                    return

            active = self.settings.get("custom_image")
            if active and self._in_picture_folder(active) and active not in state:
                # The image being shown was removed/renamed: use another
                # image in the folder, or the bundled meadow.
                remaining = sorted(state, key=lambda p: state[p][0], reverse=True)
                for path in remaining:
                    if not QImage(path).isNull():
                        self.set_picture(path)
                        self._log(f"picture folder: switched to {os.path.basename(path)}")
                        return
                if self.overlay.theme_id() == "picture":
                    self.set_picture(None)
                    self._log("picture folder: image removed; using bundled meadow")
        except Exception as exc:
            self._log(f"picture folder poll failed: {exc}")

    def set_picture(self, path: str | None) -> None:
        """Picture theme with a user image; None falls back to the meadow."""
        self.settings["theme"] = "picture"
        self.settings["custom_image"] = path
        self.overlay.set_picture(path)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"picture={'bundled meadow' if not path else path}")

    def set_size_preset(self, factor: float) -> None:
        base_w, base_h = SHAPES[self.overlay.shape_id()]["size"]
        self.overlay.set_custom_size(int(round(base_w * factor)), int(round(base_h * factor)))
        self._refresh_tray_menu()

    def set_glow(self, enabled: bool) -> None:
        self.settings["glow"] = bool(enabled)
        self.overlay.set_glow(bool(enabled))
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"glow={bool(enabled)}")

    def set_aurora(self, enabled: bool) -> None:
        self.settings["aurora"] = bool(enabled)
        self.overlay.set_aurora(bool(enabled))
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"aurora={bool(enabled)}")

    def set_layer(self, layer_id: str) -> None:
        if layer_id not in LAYERS:
            return
        self.settings["layer"] = layer_id
        self.overlay.set_layer(layer_id)
        self.top_timer.setInterval(self._top_refresh_ms())
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"layer={layer_id}")

    def _top_refresh_ms(self) -> int:
        return AGGRESSIVE_TOP_REFRESH_MS if self.overlay.layer_mode() == "aggressive" else TOP_REFRESH_MS

    def _refresh_layer(self, reason: str) -> None:
        """Re-assert the z-order band, cheaply and without stealing focus."""
        if not self._visible:
            return
        app = self.app
        try:
            if app.activePopupWidget() is not None or app.activeModalWidget() is not None:
                return
        except Exception:
            pass
        if self.overlay.is_exclusive_fullscreen():
            # A D3D exclusive-fullscreen app owns the display; re-asserting is
            # pointless (and can hitch the game), so skip and warn once.
            if not self._fullscreen_warned:
                self._fullscreen_warned = True
                self._log("layer: exclusive-fullscreen app detected; overlay cannot draw over it")
            return
        self._fullscreen_warned = False
        try:
            self.overlay.keep_on_top(force=self.overlay.layer_mode() != "normal")
        except Exception as exc:
            self._log(f"layer re-assert failed: {exc}")

    def _watch_foreground(self) -> None:
        """Aggressive layer: re-assert when focus moves to another window."""
        if self.overlay.layer_mode() != "aggressive":
            return
        hwnd = foreground_hwnd()
        if hwnd and hwnd != self._fg_hwnd:
            self._fg_hwnd = hwnd
            # Let the new window settle on top, then put the overlay back.
            QTimer.singleShot(250, lambda: self._refresh_layer("foreground"))

    def set_accent(self, accent_id: str) -> None:
        if accent_id not in ACCENTS:
            return
        self.settings["accent"] = accent_id
        self.overlay.set_accent(accent_id)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"accent={accent_id}")

    def set_animation(self, anim_id: str) -> None:
        if anim_id not in ANIMATIONS:
            return
        self.settings["animation"] = anim_id
        self.overlay.set_animation(anim_id)
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"animation={anim_id}")

    def set_opacity(self, value: float) -> None:
        self.settings["bg_opacity"] = float(value)
        self.overlay.set_bg_opacity(value)
        settings_store.save(self.settings)
        self._refresh_tray_menu()

    def set_show_progress(self, enabled: bool) -> None:
        self.settings["show_progress"] = bool(enabled)
        self.overlay.set_show_progress(bool(enabled))
        settings_store.save(self.settings)
        self._log(f"show_progress={bool(enabled)}")

    def set_show_title(self, enabled: bool) -> None:
        self.settings["show_title"] = bool(enabled)
        self.overlay.set_show_title(bool(enabled))
        settings_store.save(self.settings)
        self._log(f"show_title={bool(enabled)}")

    def reset_position(self) -> None:
        self.overlay.reset_position()
        settings_store.save(self.settings)

    def change_offset(self, delta_ms: int) -> None:
        value = int(self.settings.get("offset_ms") or 0) + int(delta_ms)
        value = max(-OFFSET_LIMIT_MS, min(OFFSET_LIMIT_MS, value))
        self.settings["offset_ms"] = value
        settings_store.save(self.settings)
        self._line_index = None
        self._refresh_tray_menu()
        self._log(f"offset={value} ms")

    def reset_offset(self) -> None:
        self.settings["offset_ms"] = 0
        settings_store.save(self.settings)
        self._line_index = None
        self._refresh_tray_menu()
        self._log("offset=0 ms")

    # -- v1.3 settings plumbing -------------------------------------------

    def _refresh_artwork_now(self) -> None:
        playback = self.active_playback()
        if playback is None:
            return
        self._maybe_fetch_artwork(playback, force=True)

    def apply_setting(self, key: str, value) -> None:
        """Apply one preference live (overlay repaint), save + refresh menus."""
        overlay = self.overlay
        if key == "shape":
            if value not in SHAPES:
                return
            self.settings[key] = value
            overlay.set_shape(value)
        elif key == "theme":
            if value not in THEMES and value not in ("custom", "picture"):
                return
            self.settings[key] = value
            overlay.set_theme(value, self.settings.get("custom_bg"))
        elif key == "custom_bg":
            self.settings[key] = value
            if self.settings.get("theme") == "custom":
                overlay.set_theme("custom", value)
            else:
                overlay.update()
        elif key == "accent":
            if value not in ACCENTS:
                return
            self.settings[key] = value
            overlay.set_accent(value)
        elif key == "animation":
            if value not in ANIMATIONS:
                return
            self.settings[key] = value
            overlay.set_animation(value)
        elif key == "layer":
            if value not in LAYERS:
                return
            self.settings[key] = value
            overlay.set_layer(value)
            self._refresh_layer("setting")
            if value != "normal":
                try:
                    overlay.keep_on_top(force=False)
                except Exception:
                    pass
        elif key == "bg_opacity":
            value = max(0.15, min(0.95, float(value)))
            self.settings[key] = value
            overlay.set_bg_opacity(value)
        elif key == "show_progress":
            self.settings[key] = bool(value)
            overlay.set_show_progress(bool(value))
        elif key == "show_title":
            self.settings[key] = bool(value)
            overlay.set_show_title(bool(value))
        elif key == "glow":
            self.settings[key] = bool(value)
            overlay.set_glow(bool(value))
        elif key == "aurora":
            self.settings[key] = bool(value)
            overlay.set_aurora(bool(value))
        elif key in ("font_family", "text_scale", "line_spacing"):
            if key == "font_family":
                value = " ".join(str(value or "").split())[:64]
                if value.startswith("Default ("):
                    value = ""
                self.settings[key] = value
                overlay.set_font_family(value)
            elif key == "text_scale":
                value = max(0.8, min(1.4, float(value)))
                self.settings[key] = round(value, 3)
                overlay.set_text_scale(value)
            else:
                value = max(0.85, min(1.35, float(value)))
                self.settings[key] = round(value, 3)
                overlay.set_line_spacing(value)
        elif key in ("bg_blur", "bg_dim", "bg_fit", "bg_focus_x", "bg_focus_y"):
            if key == "bg_blur":
                value = max(0, min(16, int(round(float(value)))))
            elif key == "bg_dim":
                value = round(max(0.0, min(0.75, float(value))), 3)
            elif key == "bg_focus_x" or key == "bg_focus_y":
                value = round(max(0.0, min(1.0, float(value))), 3)
            elif value not in ("cover", "contain", "stretch"):
                return
            self.settings[key] = value
            overlay.set_background_polish(**{key[3:]: value})
        elif key == "artwork_mode":
            if value not in ("off", "card", "header", "background"):
                return
            self.settings[key] = value
            overlay.set_artwork_mode(value)
            self._maybe_fetch_artwork(self.active_playback(), force=True)
        elif key == "auto_accent":
            self.settings[key] = bool(value)
            overlay.set_auto_accent(bool(value))
            self._maybe_fetch_artwork(self.active_playback(), force=True)
        elif key == "audio_reactive":
            self.settings[key] = bool(value)
            overlay.set_audio_reactive(bool(value), float(self.settings.get("audio_sensitivity") or 1.0))
            self._sync_reactive()
        elif key == "audio_sensitivity":
            value = round(max(0.25, min(3.0, float(value))), 3)
            self.settings[key] = value
            overlay.set_audio_reactive(bool(self.settings.get("audio_reactive")), value)
        elif key == "slideshow_seconds":
            self.settings[key] = max(0, min(3600, int(round(float(value)))))
            self._slideshow_key = None
        elif key == "any_media_app":
            self.set_any_app(bool(value))
            return
        elif key == "offset_ms":
            self.settings[key] = max(-OFFSET_LIMIT_MS, min(OFFSET_LIMIT_MS, int(value)))
            self._line_index = None
        elif key == "per_app_offsets":
            self.settings[key] = dict(self._per_app_offsets)
        elif key == "translation_lang":
            self.set_translation_lang(str(value or ""))
            return
        elif key == "call_captions":
            self.set_call_captions(bool(value))
            return
        elif key == "captions_model" or key == "captions_mic":
            self.settings[key] = str(value or "")
            if self._call_captioner is not None:
                self._stop_call_captions(restart=self._call_captions_wanted())
        elif key == "call_speaker_names":
            self.settings[key] = dict(value or {})
        else:
            self.settings[key] = value
        settings_store.save(self.settings)
        self._refresh_tray_menu()

    def set_setting(self, key: str, value) -> None:
        self.apply_setting(key, value)
        self._log(f"{key}={value}")

    # -- built-in player ----------------------------------------------------

    def active_playback(self):
        """Playback shown in the overlay: built-in player wins while active."""
        focus = bool(self.player.is_active()) or time.monotonic() < self._builtin_focus_until
        if focus:
            pb = self.player.playback()
            if pb is not None:
                return pb
        return self.listener.latest()

    def is_builtin_playing(self, playback) -> bool:
        return playback is not None and str(getattr(playback, "app_id", "")).startswith("builtin:")

    def current_track(self):
        return self.player.current

    def play_track(self, track, queue=None, index=None) -> None:
        self._builtin_focus_until = time.monotonic() + 12.0
        self.player.play_track(track, queue=queue, index=index)
        self._log(f"builtin play: {track.artist} - {track.title} [{track.source}]")

    def _on_player_track(self, track) -> None:
        self._builtin_focus_until = time.monotonic() + 12.0
        self._force_track_refresh = True
        self._refresh_tray_menu()

    def _on_player_error(self, message: str) -> None:
        self._log(f"builtin player error: {message}")
        self._balloon(f"Playback problem: {message}", 4000)

    def toggle_pause(self) -> None:
        self._builtin_focus_until = time.monotonic() + 12.0
        self.player.toggle()
        self._log("builtin toggle")

    def stop_playback(self) -> None:
        self.player.stop()
        self._builtin_focus_until = 0.0
        self._force_track_refresh = True
        self._refresh_tray_menu()
        self._log("builtin stop")

    def prev_track(self) -> None:
        self._builtin_focus_until = time.monotonic() + 12.0
        self.player.previous()

    def next_track(self) -> None:
        self._builtin_focus_until = time.monotonic() + 12.0
        self.player.next()

    def seek_to(self, seconds: float) -> None:
        self._builtin_focus_until = time.monotonic() + 12.0
        self.player.seek(seconds)

    def player_duration(self) -> float:
        return float(self.player.duration())

    def get_volume(self) -> float:
        return float(self.player.volume())

    def set_volume(self, value: float) -> None:
        self.player.set_volume(value)

    def time_now(self) -> float:
        return time.monotonic()

    def _playback_raw_position(self, playback) -> float:
        elapsed = (time.monotonic() - playback.sampled_at) * playback.rate if playback.playing else 0.0
        position = max(0.0, playback.position + elapsed)
        if playback.duration > 0:
            position = min(position, playback.duration)
        return position

    # -- popup windows update hooks ----------------------------------------

    def _choose_local_music_folder(self, parent=None) -> None:
        start = str(self.settings.get("local_music_folder") or Path.home() / "Music")
        folder = QFileDialog.getExistingDirectory(parent or self._prefs_dialog, "Choose a folder of audio files", start)
        if folder:
            self.set_setting("local_music_folder", folder)
            if self._local_library:
                self._local_library = []

    # -- call captions ("Discord presence") --------------------------------

    def _call_captions_wanted(self) -> bool:
        return bool(self.settings.get("call_captions"))

    def set_call_captions(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self.settings["call_captions"] = enabled
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        if enabled:
            self._start_call_captions()
        else:
            self._stop_call_captions()
        if self._captions_dialog is not None:
            self._captions_dialog.refresh_status()
        self._log(f"call_captions={enabled}")

    def _start_call_captions(self) -> None:
        if self._call_captioner is not None:
            return
        ok, message = captions_runtime()
        if not ok:
            self._caption_failed = True
            self._caption_status_text = message
            self._caption_status_error = True
            self._caption_error_logged = ""
            self._balloon(
                "Call captions need the optional speech package:\n"
                "pip install faster-whisper soundcard\n" + message,
                6000,
            )
            self._refresh_tray_menu()
            return
        self._caption_failed = False
        self._caption_status_text = "starting\u2026"
        self._caption_status_error = False
        self._caption_error_logged = ""
        self._caption_waiting_shown = False
        self._caption_partial = None
        self._caption_speakers = []
        self._caption_history.clear()
        self._caption_events_at = time.monotonic()
        self._call_captioner = VoiceCaptioner(
            self.settings.get("captions_model") or "tiny.en",
            self.settings.get("captions_mic") or "",
        )
        self._call_captioner.start()
        self._call_captions_shown = False
        self._log("call captions: starting")
        # Bring the overlay up so captions are visible immediately.
        if not self._manual_hidden and not self._fullscreen_hidden:
            self._set_overlay_visible(True)

    def _stop_call_captions(self, *, restart: bool = False) -> None:
        captioner = self._call_captioner
        self._call_captioner = None
        self._caption_partial = None
        self._caption_waiting_shown = False
        self._caption_history.clear()
        if captioner is not None:
            try:
                captioner.stop()
            except Exception:
                pass
            self._log("call captions: stopped")
        if restart:
            self._start_call_captions()
            return
        if self._caption_mode_shown():
            self.overlay.set_captions("", "", "", "")
            # Let the next tick re-send the current lyric line to the overlay.
            self._line_index = None
        self._refresh_tray_menu()

    def _caption_mode_shown(self) -> bool:
        try:
            return bool(self.overlay._caption_mode)
        except Exception:
            return False

    def caption_status(self) -> tuple[str, bool]:
        if self._call_captioner is None:
            if self._caption_failed:
                return (self._caption_status_text or "Captions unavailable.", True)
            return ("Off", False)
        text = self._caption_status_text or "listening\u2026"
        return (text, bool(self._caption_status_error))

    def caption_speaker_name(self, speaker) -> str:
        key = str(speaker or "voice-0")
        names = self.settings.get("call_speaker_names")
        if isinstance(names, dict):
            custom = names.get(key)
            if isinstance(custom, str) and custom.strip():
                return custom.strip()[:32]
        if key == "you":
            return "You"
        if key == "voice-0":
            return "Friend"
        if key.startswith("voice-"):
            return "Friend " + key.split("-", 1)[1]
        return key[:32]

    def caption_speakers(self) -> list[str]:
        """Speaker ids heard in this call (for the rename list)."""
        return list(self._caption_speakers)

    def rename_caption_speaker(self, key: str, name: str) -> None:
        if not key:
            return
        name = " ".join(str(name or "").split())[:32]
        names = self.settings.get("call_speaker_names")
        if not isinstance(names, dict):
            names = {}
        else:
            names = dict(names)
        if not name or (key == "you" and name.lower() == "you"):
            names.pop(key, None)
        else:
            names[key] = name
        self.set_setting("call_speaker_names", names)
        self._refresh_speaker_names()

    def _refresh_speaker_names(self) -> None:
        dialog = self._captions_dialog
        if dialog is not None:
            try:
                dialog._populate_names()
            except Exception:
                pass

    def _caption_event_for_overlay(self, event: dict) -> None:
        kind = event.get("kind")
        text = str(event.get("text") or "")
        speaker_key = event.get("speaker") or ("you" if event.get("stream") == "you" else "voice-0")
        if kind == "caption" and speaker_key not in self._caption_speakers:
            self._caption_speakers.append(speaker_key)
            self._refresh_speaker_names()
        if kind in ("caption", "partial"):
            now = time.monotonic()
            self._caption_last_activity = now
            self._caption_waiting_shown = False
            if kind == "partial" and event.get("stream") == "you":
                speaker_key = "you"
            name = self.caption_speaker_name(speaker_key)
            if kind == "caption":
                self._caption_history.append((name, text))
                prev = self._caption_history[-2][1] if len(self._caption_history) > 1 else ""
                self.overlay.set_captions(f"{name}: {text}", f"{self._caption_history[-2][0]}: {prev}" if prev else "")
                self._log(f"caption [{name}]: {text}")
                self._refresh_speaker_names_if_needed(speaker_key)
            else:
                prev = self._caption_history[-1][1] if self._caption_history else ""
                self.overlay.set_captions(f"{name}: {text}", prev and f"{self._caption_history[-1][0]}: {prev}" or "")
            dialog = self._captions_dialog
            if dialog is not None:
                try:
                    dialog.add_caption(name, text, partial=(kind == "partial"))
                except Exception:
                    pass
        elif kind == "status":
            text_status = str(event.get("message") or "")
            self._caption_status_text = text_status
            self._caption_status_error = False
            self._caption_events_at = time.monotonic()
            self._caption_waiting_shown = True
            self._log(f"call captions: {text_status}")
            if not self._caption_history:
                self.overlay.set_captions(
                    f"Call captions: {text_status or 'starting\u2026'}",
                    "Friends come from call audio; your mic is \u201cYou\u201d",
                )
            if self._captions_dialog is not None:
                self._captions_dialog.refresh_status()
        elif kind == "listening":
            self._caption_status_text = "listening\u2026"
            self._caption_status_error = False
            self._caption_events_at = time.monotonic()
            self._caption_waiting_shown = True
            self._log("call captions: listening")
            if not self._caption_history:
                self.overlay.set_captions(
                    "Call captions: listening\u2026",
                    "Friends are heard from call audio; you are \u201cYou\u201d",
                )
            if self._captions_dialog is not None:
                self._captions_dialog.refresh_status()
        elif kind == "error":
            message = str(event.get("message") or "caption error")
            self._caption_status_text = message
            self._caption_status_error = True
            self._caption_failed = True
            self._caption_events_at = time.monotonic()
            self._caption_waiting_shown = True
            self._log(f"call captions error: {message}")
            if message not in self._event_log:
                self._event_log.append(message)
                self._balloon(f"Call captions: {message}", 4500)
            if not self._caption_history:
                self.overlay.set_captions("Call captions unavailable", message)
            if self._captions_dialog is not None:
                self._captions_dialog.refresh_status()

    def _refresh_speaker_names_if_needed(self, speaker_key) -> None:
        if str(speaker_key).startswith("voice-") and self._captions_dialog is not None:
            self._refresh_speaker_names()

    def _drain_caption_events(self) -> None:
        captioner = self._call_captioner
        if captioner is None:
            return
        events = getattr(captioner, "events", None)
        if events is None:
            return
        for _ in range(24):
            try:
                event = events.get_nowait()
            except queue.Empty:
                break
            if event is None:
                continue
            self._caption_event_for_overlay(event)
        # Live captions can arrive while the modal "model loading" message is
        # up; clear the placeholder once the first real line lands.

    def _tick_call_captions(self, now: float) -> bool:
        wanted = bool(self.settings.get("call_captions"))
        if not wanted:
            if self._call_captioner is not None:
                self._stop_call_captions()
            return False
        if self._call_captioner is None and not self._caption_failed:
            self._start_call_captions()
        if self._call_captioner is None:
            # Missing optional dependencies: show a clear placeholder.
            self.overlay.set_captions(
                "Call captions unavailable",
                self._caption_status_text or "Install faster-whisper and soundcard",
            )
            return True
        self._drain_caption_events()
        if (
            not self._caption_failed
            and not self._caption_status_error
            and not self._caption_history
            and not self._caption_waiting_shown
            and now - self._caption_events_at > 1.5
        ):
            self._caption_waiting_shown = True
            self.overlay.set_captions(
                "Call captions: listening\u2026",
                "Friends come from call audio (works without working headphones); your mic is \u201cYou\u201d",
            )
        return True

    # -- update check ---------------------------------------------------------

    def check_updates_now(self, _checked: bool = False, *, silent: bool = False) -> None:
        if self._update_started:
            if not silent:
                self._balloon("Already checking for updates\u2026", 2000)
            return
        self._update_started = True
        self._log("update check: started")

        def work() -> None:
            try:
                info = check_for_update(APP_VERSION)
                self._update_event.put(("done", info))
            except UpdateError as exc:
                self._update_event.put(("error", str(exc)))
            except Exception as exc:  # noqa: BLE001
                self._update_event.put(("error", str(exc)))

        threading.Thread(target=work, name="slo-update-check", daemon=True).start()

    def _poll_update_event(self) -> None:
        try:
            kind, payload = self._update_event.get_nowait()
        except queue.Empty:
            return
        self._update_started = False
        if kind == "error":
            message = str(payload or "Could not check for updates.")
            self._log(f"update check failed: {message}")
            self._balloon(f"Update check failed: {message}", 4500)
            return
        info = payload
        if info is None:
            self._update_info = None
            self._log("update check: up to date")
            self._balloon(f"You are on the latest version (v{APP_VERSION}).", 3500)
            return
        self._update_info = info
        self._refresh_tray_menu()
        self._log(f"update available: v{info.version}")
        self._balloon(
            f"Spotify Lyrics Overlay v{info.version} is available.\\n"
            "Open the tray menu \u2192 App to install the update.",
            7000,
        )

    def install_update(self) -> None:
        info = self._update_info
        if info is None:
            self.check_updates_now()
            return
        ok = launch_update(info.installer_url)
        if ok:
            self._log(f"update installer launched for v{info.version}")
            self._balloon(
                f"Installing v{info.version} in a new window. Settings, lyrics cache and pictures are kept.",
                5000,
            )
        else:
            self._balloon("Could not start the updater (PowerShell not available).", 5000)

    def _maybe_auto_update(self, now: float) -> None:
        if self._update_checked or not self.settings.get("update_check"):
            return
        if now < self._update_auto_at:
            return
        self._update_checked = True
        self.check_updates_now(silent=True)

    # -- audio reactive input ---------------------------------------------------

    def _sync_reactive(self) -> None:
        wanted = bool(self.settings.get("audio_reactive"))
        if wanted and self._reactive is None:
            self._reactive = AudioReactive()
            self._reactive.start()
            self._reactive_error_logged = False
            self._log("audio-reactive: started (WASAPI loopback)")
        elif not wanted and self._reactive is not None:
            reactive = self._reactive
            self._reactive = None
            try:
                reactive.stop()
            except Exception:
                pass
            self.overlay.set_audio_level(0.0, 0.0, 0.0)
            self._log("audio-reactive: stopped")

    def _poll_reactive(self) -> None:
        reactive = self._reactive
        if reactive is None:
            return
        error = getattr(reactive, "error", "")
        if error and not self._audio_reactive_error_logged:
            self._audio_reactive_error_logged = True
            self._log(f"audio-reactive unavailable: {error}")
        if self.settings.get("audio_reactive"):
            level, bass, pulse = reactive.snapshot()
            if self._reactive_levels != (level, bass, pulse):
                self._reactive_levels = (level, bass, pulse)
                self.overlay.set_audio_level(level, bass, pulse)

    # -- album artwork worker -------------------------------------------------

    def _drain_artwork(self) -> None:
        while True:
            try:
                key, cache_name, data = self._art_queue.get_nowait()
            except queue.Empty:
                return
            if not data:
                self._artwork_tried.add(key)
                if key == self._artwork_key and self._art_done_key != key:
                    self._art_done_key = key
                    # no art: leave whatever is currently shown unless it is a
                    # stale previous track's artwork
                    pb = self.active_playback()
                    if pb is not None and pb.key == key and self._art_prev_key != key:
                        self.overlay.set_artwork(None, "")
                continue
            image = QImage()
            if not image.loadFromData(bytes(data)):
                self._artwork_tried.add(key)
                continue
            if cache_name:
                try:
                    settings_store.ARTWORK_DIR.mkdir(parents=True, exist_ok=True)
                    (settings_store.ARTWORK_DIR / cache_name).write_bytes(bytes(data))
                except OSError:
                    pass
            self._artwork_tried.add(key)
            pb = self.active_playback()
            if pb is None or pb.key != key:
                continue
            self._art_done_key = key
            self._art_prev_key = key
            self.overlay.set_artwork(image, key)

    def _load_artwork_bytes(self, key: str, playback) -> None:
        if key in self._artwork_tried:
            return
        self._artwork_tried.add(key)
        cache_name = f"track-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:20]}.img"
        cache_path = settings_store.ARTWORK_DIR / cache_name

        def work() -> None:
            data = None
            try:
                if cache_path.is_file():
                    data = cache_path.read_bytes()
            except OSError:
                data = None
            if not data:
                try:
                    local_cover = getattr(playback, "artwork_file", "") or ""
                    if local_cover and Path(local_cover).is_file():
                        data = Path(local_cover).read_bytes()
                    else:
                        url = getattr(playback, "artwork_url", "") or ""
                        if url:
                            data = fetch_artwork_bytes(url)
                        elif not self.is_builtin_playing(playback):
                            data = self.listener.fetch_thumbnail()
                except Exception:
                    data = None
            self._art_queue.put((key, cache_name, data))

        threading.Thread(target=work, name="slo-artwork", daemon=True).start()

    def _maybe_fetch_artwork(self, playback, *, force: bool = False) -> None:
        if playback is None:
            if self._artwork_key or self._art_done_key or getattr(self, "_art_prev_key", ""):
                self._artwork_key = ""
                self._art_done_key = ""
                self._art_prev_key = ""
                self.overlay.set_artwork(None, "")
            return
        key = playback.key
        if key != self._artwork_key:
            self._artwork_key = key
            self._art_done_key = ""
            self._art_prev_key = ""
            self.overlay.set_artwork(None, key)
        if key != self._art_done_key and key not in self._artwork_tried:
            self._load_artwork_bytes(key, playback)
        elif force and key == self._art_done_key:
            # Nothing to fetch; auto accent updates from mode changes.
            pass

    # -- dual-language translation (MyMemory, cached) ------------------------

    def _drain_translation(self) -> None:
        while True:
            try:
                key, lines = self._translation_results.get_nowait()
            except queue.Empty:
                return
            self._translation_pending.discard(key)
            self._translation_cache[key] = lines
            if key == self._translation_key and lines:
                self._translation_lines = lines
                if len(self._translation_cache) > 8:
                    for old in list(self._translation_cache)[:-4]:
                        self._translation_cache.pop(old, None)

    def _ensure_translation(self, playback) -> None:
        lang = normalize_lang(self.settings.get("translation_lang") or "")
        lyrics = self._lyrics
        if not lang or lyrics is None or not lyrics.has_timing or not lyrics.lines:
            if self._translation_key:
                self._translation_key = ""
                self._translation_lines = []
                self.overlay.set_translation("", "")
            return
        key = f"{playback.key}|{lang}|{len(lyrics.lines)}"
        if key != self._translation_key:
            self._translation_key = key
            self._translation_lines = []
            self.overlay.set_translation("", "")
            cached = self._translation_cache.get(key)
            if cached:
                self._translation_lines = cached
        if self._translation_lines or key in self._translation_pending:
            return
        lines = [text for _t, text in lyrics.lines if text]
        if not lines:
            return
        self._translation_pending.add(key)

        def work() -> None:
            result = None
            try:
                result = self._translator.translate_lines(
                    lines, lang, title=getattr(playback, "title", ""), artist=getattr(playback, "artist", "")
                )
            except Exception:
                result = None
            self._translation_results.put((key, result))

        threading.Thread(target=work, name="slo-translate", daemon=True).start()

    def _current_translation(self, index: int) -> str:
        if index < 0 or index >= len(self._translation_lines) or self._lyrics is None:
            return ""
        translated = self._translation_lines[index]
        if not translated:
            return ""
        if index < len(self._lyrics.lines) and translated.strip() == self._lyrics.lines[index][1].strip():
            return ""
        return translated

    def _apply_translation_to_overlay(self, index: int) -> None:
        text = self._current_translation(index)
        if text == self._translation_text_shown:
            return
        self._translation_text_shown = text
        self.overlay.set_translation(text, "")

    # -- fullscreen auto-hide -------------------------------------------------

    def _is_fullscreen_foreground(self) -> bool:
        hwnd = foreground_hwnd()
        if not hwnd:
            return False
        try:
            if hwnd == int(self.overlay.winId()):
                return False
        except Exception:
            pass
        try:
            user32 = ctypes.windll.user32
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return False
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                return False
            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return False
            user32.MonitorFromWindow.restype = ctypes.c_void_p
            user32.MonitorFromWindow.argtypes = (ctypes.c_void_p, wintypes.DWORD)
            monitor = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)
            if not monitor:
                return False

            class _MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            user32.GetMonitorInfoW.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
            if not user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                return False
            mon = info.rcMonitor
            width = mon.right - mon.left
            height = mon.bottom - mon.top
            # A plain maximised window leaves the taskbar uncovered; a
            # fullscreen game/app covers the whole monitor.
            return (
                rect.left <= mon.left + 2
                and rect.top <= mon.top + 2
                and rect.right >= mon.right - 2
                and rect.bottom >= mon.bottom - 2
                and width > 100
                and height > 100
            )
        except Exception:
            return False

    def _poll_fullscreen(self, now: float) -> None:
        enabled = bool(self.settings.get("hide_fullscreen"))
        if not enabled and not self._fullscreen_hidden and not self.overlay.is_exclusive_fullscreen():
            return
        interval = 0.35 if (enabled or self.overlay.is_exclusive_fullscreen()) else 1.5
        if now - self._fullscreen_poll_at < interval:
            return
        self._fullscreen_poll_at = now
        try:
            fs = (enabled and self._is_fullscreen_foreground()) or (
                self._fullscreen_warned and self.overlay.is_exclusive_fullscreen()
            )
        except Exception:
            fs = False
        if fs == self._fullscreen_hidden:
            return
        self._fullscreen_hidden = fs
        if fs:
            self._log("overlay: hidden (fullscreen app)")
            self._set_overlay_visible(False)
        else:
            self._log("overlay: fullscreen ended")
            if not self._manual_hidden:
                self._last_active = now
                if self._playing or not self._seen_playback or self.overlay._caption_mode:
                    self._set_overlay_visible(True)

    # -- picture slideshow -----------------------------------------------------

    @staticmethod
    def _slideshow_files(folder: Path) -> list[str]:
        files: list[str] = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_file() and os.path.splitext(entry.name)[1].lower() in PICTURE_EXTS:
                            files.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            return []
        files.sort()
        return files

    def _tick_slideshow(self, now: float) -> None:
        seconds = int(self.settings.get("slideshow_seconds") or 0)
        if seconds <= 0 or self._manual_hidden or self._fullscreen_hidden:
            return
        if self.overlay.theme_id() != "picture":
            return
        if now < self._next_slide_at:
            return
        files = self._slideshow_files(self._picture_dir)
        if len(files) < 2:
            self._next_slide_at = now + seconds
            return
        state = self._picture_folder_state()
        key = (seconds, tuple(files), tuple(state.get(f, (0, 0)) for f in files))
        if key != self._slideshow_key:
            self._slideshow_key = key
            self._picture_slide_index = 0
        else:
            self._picture_slide_index = (self._picture_slide_index + 1) % len(files)
        current = self.settings.get("custom_image") or ""
        target = files[self._picture_slide_index % len(files)]
        if target != current and QImage(target).isNull():
            self._next_slide_at = now + 2.0
            return
        if target != current:
            self._picture_applying = True
            try:
                self.set_picture(target)
            finally:
                self._picture_applying = False
        self._next_slide_at = now + seconds
        self._log(f"slideshow: {os.path.basename(target)}")

    # -- manual picture tools --------------------------------------------------

    def next_picture(self) -> None:
        files = self._slideshow_files(self._picture_dir)
        if not files:
            self.choose_picture()
            return
        current = self.settings.get("custom_image") or ""
        try:
            index = files.index(current) if current in files else -1
        except ValueError:
            index = -1
        target = files[(index + 1) % len(files)]
        if QImage(target).isNull():
            self._balloon("That picture could not be read.", 3000)
            return
        self.set_picture(target)
        self._log(f"picture: next {os.path.basename(target)}")

    def choose_custom_image(self, parent=None) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            parent or self._prefs_dialog, "Choose a background picture",
            str(self._picture_dir),
            "Images (*.png *.jpg *.jpeg *.jfif *.webp *.bmp *.gif);;All files (*.*)",
        )
        if not path:
            return
        if QImage(path).isNull():
            QMessageBox.warning(parent or self._prefs_dialog, "Background picture", "That image could not be read.")
            return
        try:
            self._picture_dir.mkdir(parents=True, exist_ok=True)
            source = Path(path)
            target = self._picture_dir / source.name
            if target.resolve() != source.resolve():
                data = source.read_bytes()
                if target.exists() and target.read_bytes() != data:
                    target = self._picture_dir / f"{source.stem}-{int(time.time())}{source.suffix}"
                target.write_bytes(data)
            self.set_picture(str(target))
            self._log(f"picture: picked {target.name}")
        except OSError as exc:
            self._balloon(f"Could not use that picture: {exc}", 4000)

    def clear_picture(self) -> None:
        self.set_picture(None)
        self.overlay.set_theme("midnight")
        self.settings["theme"] = "midnight"
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log("picture cleared; theme=midnight")

    def set_artwork_mode(self, mode: str) -> None:
        self.set_setting("artwork_mode", mode)

    def set_auto_accent(self, enabled: bool) -> None:
        self.set_setting("auto_accent", bool(enabled))

    def set_translation_lang(self, code: str) -> None:
        code = normalize_lang(code) if code else ""
        if code != (self.settings.get("translation_lang") or ""):
            self.settings["translation_lang"] = code
            self._line_index = None
            self._translation_key = ""
            self._translation_lines = []
            self._translation_text_shown = ""
            self.overlay.set_translation("", "")
            self._translation_shown = False
            settings_store.save(self.settings)
            self._refresh_tray_menu()
            self._log(f"translation_lang={code or 'off'}")

    def set_bg_focus(self, focus_x: float, focus_y: float) -> None:
        self.settings["bg_focus_x"] = round(float(focus_x), 3)
        self.settings["bg_focus_y"] = round(float(focus_y), 3)
        self.overlay.set_background_polish(focus_x=focus_x, focus_y=focus_y)
        settings_store.save(self.settings)

    def snap_to(self, corner: str) -> None:
        self.overlay.snap_to_corner(corner)
        self._log(f"snap={corner}")

    # -- per-app lyric offsets --------------------------------------------

    def _active_app_id(self) -> str:
        playback = self.active_playback()
        return playback.app_id if playback is not None else ""

    def _app_offset_ms(self, app_id: str) -> int:
        if not app_id:
            return 0
        try:
            return int(self._per_app_offsets.get(app_id, 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _app_label(self, app_id: str) -> str:
        if not app_id:
            return ""
        if app_id == BUILTIN_APP_ID or app_id.startswith("builtin:"):
            return "Built-in player"
        if app_id.startswith("Spotify.exe") or app_id == "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify":
            return "Spotify"
        name = app_id.replace("/", "\\").rsplit("\\", 1)[-1]
        return name[:36]

    def _total_offset_ms(self) -> int:
        return int(self.settings.get("offset_ms") or 0) + self._app_offset_ms(self._active_app_id())

    def change_app_offset(self, delta_ms: int) -> None:
        app_id = self._active_app_id()
        if not app_id:
            return
        value = max(-OFFSET_APP_LIMIT_MS, min(OFFSET_APP_LIMIT_MS, self._app_offset_ms(app_id) + int(delta_ms)))
        if value == 0:
            self._per_app_offsets.pop(app_id, None)
        else:
            self._per_app_offsets[app_id] = value
        self.settings["per_app_offsets"] = dict(self._per_app_offsets)
        self._line_index = None
        settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log(f"app_offset[{self._app_label(app_id)}]={value:+d} ms")

    def reset_app_offset(self) -> None:
        app_id = self._active_app_id()
        if not app_id:
            return
        self.change_app_offset(-self._app_offset_ms(app_id))

    # -- tap-to-sync ------------------------------------------------------

    def tap_sync_hotkey(self) -> None:
        self.start_tap_sync()

    def start_tap_sync(self) -> None:
        if self._tap_release is not None:
            self._cancel_tap_sync("restarted")
        playback = self.active_playback()
        if playback is None or not self._lyrics or not self._lyrics.lines:
            self._balloon("Tap-to-sync needs synced lyrics for the playing song.", 3500)
            return
        if self.hotkeys is None:
            return
        self._tap_release = self.hotkeys.register_transient(
            MOD_CONTROL | MOD_SHIFT, VK["SPACE"], self._on_tap_space
        )
        if self._tap_release is None:
            self._balloon("Could not listen for the Space bar (shortcut already in use).", 3500)
            return
        self._tap_state = "armed"
        self._tap_armed_at = time.monotonic()
        self._tap_annotation = None
        self._tap_last_annotation = None
        self._tap_target_key = self._track_key
        self.overlay.set_captions(
            "Tap-to-sync armed",
            "Start the song from the top, then tap Space on the first word (Esc/tray cancels)",
            playback.title, playback.artist,
        )
        self._manual_hidden = False
        self._set_overlay_visible(True)
        self._log("tap-sync armed (Ctrl+Shift+Space)")

    def _on_tap_space(self) -> None:
        if self._tap_state == "armed":
            self._tap_capture()
        elif self._tap_state == "confirm":
            self._tap_commit()

    def _tap_capture(self) -> None:
        playback = self.active_playback()
        if playback is None or not self._lyrics or not self._lyrics.lines:
            self._cancel_tap_sync("no playback")
            return
        raw = self._playback_raw_position(playback)
        first = self._lyrics.lines[0][0]
        target_ms = int(round((first - raw) * 1000.0))
        target_ms = max(-OFFSET_APP_LIMIT_MS, min(OFFSET_APP_LIMIT_MS, target_ms))
        app_id = playback.app_id
        self._tap_preview = (app_id, target_ms)
        self._tap_annotation = raw
        self._tap_confirm_at = time.monotonic()
        self._tap_state = "confirm"
        self._line_index = None
        self._balloon(
            f"Tap-to-sync: first word at {raw:.2f}s \u2192 offset {target_ms / 1000:+.2f} s for "
            f"{self._app_label(app_id)}. Press Ctrl+Shift+Space to save (auto-saves in 20 s; Ctrl+Shift+T to re-tap).",
            6000,
        )
        self._log(f"tap-sync captured raw={raw:.2f}s first={first:.2f}s -> app offset {target_ms:+d} ms")

    def _cancel_tap_sync(self, reason: str = "") -> None:
        if self._tap_release is not None:
            try:
                self._tap_release()
            except Exception:
                pass
            self._tap_release = None
        if self._tap_state != "idle" and reason:
            self._log(f"tap-sync cancelled ({reason})")
        self._tap_state = "idle"
        self._tap_annotation = None
        self._tap_last_annotation = None
        self._tap_preview = None

    def _tap_commit(self) -> None:
        if self._tap_preview is None:
            self._cancel_tap_sync("no candidate")
            return
        app_id, target_ms = self._tap_preview
        if target_ms == 0:
            self._per_app_offsets.pop(app_id, None)
        else:
            self._per_app_offsets[app_id] = int(target_ms)
        self.settings["offset_ms"] = 0
        self.settings["per_app_offsets"] = dict(self._per_app_offsets)
        settings_store.save(self.settings)
        self._line_index = None
        label = self._app_label(app_id)
        self._cancel_tap_sync()
        self._refresh_tray_menu()
        self._balloon(f"Lyrics offset saved for {label}: {target_ms / 1000:+.2f} s.", 3500)
        self._log(f"tap-sync saved {label}={target_ms:+d} ms")

    def _tap_tick(self, playback, now: float) -> None:
        if self._tap_state == "idle":
            return
        if self._tap_state == "armed" and now - self._tap_armed_at > 180.0:
            self._cancel_tap_sync("timed out")
        elif self._tap_state == "confirm" and now - getattr(self, "_tap_confirm_at", now) > 20.0:
            self._tap_commit()

    def _active_offset_seconds(self, playback) -> float:
        if self._tap_state == "confirm" and self._tap_preview is not None:
            if self._tap_preview[0] == playback.app_id:
                return self._tap_preview[1] / 1000.0
        return (
            int(self.settings.get("offset_ms") or 0) + self._app_offset_ms(playback.app_id)
        ) / 1000.0

    # -- shareable looks --------------------------------------------------

    def copy_look_code(self) -> None:
        try:
            code = export_look(self.settings)
        except Exception as exc:  # noqa: BLE001
            self._balloon(f"Could not build look code: {exc}", 4000)
            return
        clipboard = self.app.clipboard()
        if clipboard is not None:
            clipboard.setText(code)
        self._balloon(f"Look code copied ({len(code)} characters). Paste it to share your design.", 3500)
        self._log(f"look code copied ({len(code)} chars)")

    def import_look_code(self, parent=None) -> None:
        text, ok = QInputDialog.getText(
            parent or self._prefs_dialog, "Import look code",
            "Paste a Spotify Lyrics Overlay look code (starts with SLO1-):", QLineEdit.EchoMode.Normal,
        )
        if not ok or not text.strip():
            return
        try:
            look = import_look(text.strip())
            self._apply_look(look)
        except ValueError as exc:
            QMessageBox.warning(parent or self._prefs_dialog, "Import look code", str(exc))
            return
        self._balloon("Look imported \u2014 the widget, tray menu and Preferences now use it.", 3500)

    def save_look_file(self, parent=None) -> None:
        path, _selected = QFileDialog.getSaveFileName(
            parent or self._prefs_dialog, "Save look file", str(settings_store.LOOKS_DIR / "my-look.slo.json"),
            "Spotify Lyrics Overlay look (*.slo.json *.json);;Look code text (*.txt)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".txt"):
                text = export_look(self.settings) + "\n"
            else:
                text = look_to_file_text(self.settings) + "\n"
            Path(path).write_text(text, encoding="utf-8")
            self._balloon(f"Look saved to {Path(path).name}.", 3000)
        except OSError as exc:
            QMessageBox.warning(parent or self._prefs_dialog, "Save look file", f"Could not save:\n{exc}")

    def load_look_file(self, parent=None, path: str | None = None) -> None:
        if not path:
            path, _selected = QFileDialog.getOpenFileName(
                parent or self._prefs_dialog, "Load look file", str(settings_store.LOOKS_DIR),
                "Spotify Lyrics Overlay look (*.slo.json *.json *.txt);;All files (*.*)",
            )
        if not path:
            return
        try:
            look = load_look_file(path)
            self._apply_look(look)
        except ValueError as exc:
            QMessageBox.warning(parent or self._prefs_dialog, "Load look file", str(exc))
            return
        self._balloon(f"Loaded look from {Path(path).name}.", 3000)

    def _apply_look(self, look: dict, *, save: bool = True) -> None:
        look = sanitize_look(look)
        if not look:
            return
        for key in ("bar_width", "bar_height", "square_width", "square_height"):
            if key in look and isinstance(look[key], int):
                self.settings[key] = look[key]
        for key in (
            "shape", "theme", "custom_bg", "accent", "animation", "layer", "bg_opacity",
            "show_progress", "show_title", "glow", "aurora", "font_family", "text_scale",
            "line_spacing", "bg_blur", "bg_dim", "bg_fit", "bg_focus_x", "bg_focus_y",
            "artwork_mode", "auto_accent", "audio_reactive", "audio_sensitivity", "slideshow_seconds",
        ):
            if key in look:
                self.apply_setting(key, look[key])
        shape = self.settings.get("shape", "square")
        width = self.settings.get(f"{shape}_width")
        height = self.settings.get(f"{shape}_height")
        if isinstance(width, int) and isinstance(height, int) and look.get("shape") == shape:
            self.overlay.resize(width, height)
            try:
                self.overlay._clamp_to_screens()
            except Exception:
                pass
            self.overlay.update()
        if save:
            settings_store.save(self.settings)
        self._refresh_tray_menu()
        self._log("look applied")

    # -- Preferences / Search / Captions windows --------------------------

    def open_preferences(self) -> None:
        if self._prefs_dialog is not None:
            try:
                self._prefs_dialog.refresh_context(self._prefs_context())
            except Exception:
                pass
            self._prefs_dialog.showNormal()
            self._prefs_dialog.raise_()
            self._prefs_dialog.activateWindow()
            return
        app_ctx = self._prefs_context()
        self._prefs_dialog = PreferencesDialog(
            self.settings, self.apply_setting, self._prefs_action, app_context=app_ctx, parent=None
        )
        self._prefs_dialog.finished.connect(self._on_prefs_closed)
        self._prefs_dialog.show()
        self._prefs_dialog.raise_()
        self._prefs_dialog.activateWindow()

    def _on_prefs_closed(self, _result: int) -> None:
        self._prefs_dialog = None

    def _prefs_context(self) -> dict:
        app_id = self._active_app_id()
        return {
            "app_label": self._app_label(app_id),
            "app_offset_ms": self._app_offset_ms(app_id),
        }

    def _refresh_prefs_context(self) -> None:
        dialog = self._prefs_dialog
        if dialog is not None:
            try:
                dialog.refresh_context(self._prefs_context())
            except Exception:
                pass

    def refresh_open_dialogs(self) -> None:
        if self._prefs_dialog is not None:
            self._refresh_prefs_context()
        if self._captions_dialog is not None and self._captions_dialog.isVisible():
            self._captions_dialog.refresh_status()
        if self._search_dialog is not None and self._search_dialog.isVisible():
            self._search_dialog.refresh()

    def _prefs_action(self, name: str, payload=None) -> None:
        dialog = self._prefs_dialog
        if name == "look_copy":
            self.copy_look_code()
        elif name == "look_import":
            self.import_look_code(dialog)
        elif name == "look_save":
            self.save_look_file(dialog)
        elif name == "look_load":
            self.load_look_file(dialog)
        elif name == "choose_picture":
            self.choose_custom_image()
        elif name == "open_picture_folder":
            self.open_picture_folder()
        elif name == "clear_picture":
            self.clear_picture()
        elif name == "app_offset":
            delta = int(payload or 0)
            if delta == 0:
                self.reset_app_offset()
            else:
                self.change_app_offset(delta)
            self._refresh_prefs_context()
        elif name == "tap_sync":
            self.start_tap_sync()
        elif name == "reset_offset":
            self.reset_offset()
            self._refresh_prefs_context()
        elif name == "open_local_lyrics":
            self.open_local_lyrics_folder()
        elif name == "find_lyrics":
            self.open_find_lyrics(parent=dialog)
        elif name == "reload_lyrics":
            self.reload_lyrics()
        elif name == "clear_override":
            self.clear_override()
        elif name == "choose_music_folder":
            self._choose_local_music_folder(dialog)
        elif name == "open_search":
            self.open_search()
        elif name == "check_updates":
            self.check_updates_now()
        elif name == "open_captions":
            self.open_captions()

    def open_search(self) -> None:
        if self._search_dialog is None:
            self._search_dialog = SearchPlayDialog(self, parent=None)
        self._search_dialog.showNormal()
        self._search_dialog.raise_()
        self._search_dialog.activateWindow()
        self._search_dialog.refresh()

    def open_captions(self) -> None:
        if self._captions_dialog is None:
            self._captions_dialog = CaptionsDialog(self, parent=None)
        self._captions_dialog.showNormal()
        self._captions_dialog.raise_()
        self._captions_dialog.activateWindow()
        self._captions_dialog.refresh_status()

    def open_local_lyrics_folder(self) -> None:
        self._open_folder(settings_store.LOCAL_LYRICS_DIR)

    def _open_folder(self, folder: Path) -> bool:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(str(folder))  # noqa: S606 - opening our own folder
            else:
                import subprocess

                subprocess.Popen(["explorer", str(folder)])
            return True
        except OSError as exc:
            self._log(f"could not open folder {folder}: {exc}")
            return False

    def _choose_local_music_folder(self, parent=None) -> None:
        start = str(self.settings.get("local_music_folder") or Path.home() / "Music")
        folder = QFileDialog.getExistingDirectory(parent, "Choose a folder of audio files", start)
        if folder:
            self.set_setting("local_music_folder", folder)

    # -- manual lyric search ("Find lyrics…") ------------------------------

    def open_find_lyrics(self, parent=None, *, title: str = "", artist: str = "") -> None:
        playback = self.active_playback()
        default_title = title or (playback.title if playback is not None else "")
        default_artist = artist or (playback.artist if playback is not None else "")
        query = " ".join(f"{default_title} {default_artist}".split())
        text, ok = QInputDialog.getText(
            parent or self._prefs_dialog, "Find synced lyrics",
            "Search LRCLIB and your local .lrc folder (song, artist or lyrics words):",
            QLineEdit.EchoMode.Normal, query,
        )
        if not ok or not text.strip():
            return
        self._lyric_search_token += 1
        token = self._lyric_search_token
        self.overlay.set_captions(
            "Searching lyrics\u2026", text.strip(), default_title, default_artist
        )
        self._manual_hidden = False
        self._set_overlay_visible(True)

        def work() -> None:
            try:
                results = self.client.search(text.strip(), limit=12)
            except Exception as exc:  # noqa: BLE001
                results = []
                self._log(f"lyric search failed: {exc}")
            self._lyric_search_results.put((token, results, text.strip()))

    def _drain_lyric_search(self) -> None:
        try:
            token, results, query = self._lyric_search_results.get_nowait()
        except queue.Empty:
            return
        if token != self._lyric_search_token:
            return
        if not results:
            self.overlay.set_placeholder(self._cur_title, self._cur_artist, PLACEHOLDER_NONE, animate=False)
            self._balloon(f"No synced lyrics found for \u201c{query}\u201d. Add a .lrc to the local lyrics folder.", 4500)
            return
        labels = []
        self._lyric_candidates.clear()
        for index, candidate in enumerate(results):
            self._lyric_candidates[token * 100 + index] = candidate
            labels.append(f"{index + 1}. {candidate.label}")
        choice, ok = QInputDialog.getItem(
            self._prefs_dialog, "Find synced lyrics",
            f"Pick lyrics for \u201c{query}\u201d:", labels, 0, False,
        )
        if not ok:
            return
        index = labels.index(choice)
        candidate = self._lyric_candidates.get(token * 100 + index)
        if candidate is None:
            return
        lyrics = candidate.to_lyrics()
        if lyrics is None:
            return
        playback = self.active_playback()
        key = self._track_key
        if candidate.origin == "local":
            # Pin the same words for this track even if the file is renamed.
            self.client.set_override(playback.title, playback.artist, playback.duration, candidate.raw, source=f"Local file: {candidate.filename}")
        elif playback is not None:
            self.client.set_override(playback.title, playback.artist, playback.duration, candidate.raw, source=f"LRCLIB #{candidate.id}")
            self._override_duration = playback.duration
        if playback is not None:
            self._apply_lyrics_for(playback, lyrics)
            self._log(f"lyrics picked manually ({candidate.origin}: {candidate.label})")
        elif key:
            self._lyrics = lyrics
            self._line_index = None

    def clear_override(self, parent=None) -> None:
        playback = self.active_playback()
        if playback is None:
            return
        self.client.clear_override(playback.title, playback.artist, playback.duration)
        self._lyrics = None
        self._line_index = None
        self.worker.forget(self._track_key)
        self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_LOADING, animate=False)
        self.worker.request(playback)
        self._balloon("Saved lyric pick cleared \u2014 loading lyrics again.", 2500)

    def _apply_lyrics_for(self, playback, lyrics) -> None:
        self._lyrics = lyrics
        self._no_lyrics = False
        self._line_index = None
        self._translation_key = ""
        self._translation_lines = []
        self._translation_text_shown = ""
        self._translation_shown = False
        self.overlay.set_translation("", "")
        if not playback.playing:
            position = playback.position + self._active_offset_seconds(playback)
            index = lyrics.index_at(position)
            if index >= 0:
                self._line_index = index
                lines = lyrics.lines
                cur = lines[index][1]
                nxt = lines[index + 1][1] if index + 1 < len(lines) else ""
                self.overlay.set_content(cur, nxt, animate=False)
            else:
                self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_INTRO, animate=False)
        self._refresh_tray_menu()

    def set_any_app(self, enabled: bool) -> None:
        self.settings["any_media_app"] = bool(enabled)
        settings_store.save(self.settings)
        self.listener.set_any_app(bool(enabled))
        self._log(f"any_media_app={bool(enabled)}")

    def set_start_with_windows(self, enabled: bool) -> None:
        ok = set_start_with_windows(bool(enabled))
        self._refresh_tray_menu()
        if not ok and getattr(self, "tray", None) is not None:
            self.tray.showMessage(
                APP_TITLE,
                "Could not update the Windows Startup shortcut.",
                QSystemTrayIcon.MessageIcon.Warning,
                4000,
            )
        self._log(f"start_with_windows={bool(enabled)}")

    def open_tray_settings_help(self) -> None:
        """Open Taskbar settings so the icon can be shown next to the clock.

        Windows 11 hides new tray icons in the ^ overflow area by default;
        the user (or this settings page) must allow the icon there. Apps
        cannot force-promote their own icon.
        """
        try:
            os.startfile("ms-settings:taskbar")  # noqa: S606 - fixed Settings URI
        except OSError as exc:
            self._log(f"could not open taskbar settings: {exc}")
            if getattr(self, "tray", None) is not None:
                self.tray.showMessage(
                    APP_TITLE,
                    "Open Settings > Personalization > Taskbar > Other system tray icons "
                    "and turn on Spotify Lyrics Overlay.",
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )

    def reload_lyrics(self) -> None:
        if not self._track_key:
            return
        self.worker.forget(self._track_key)
        self._lyrics = None
        self._line_index = None
        self._translation_key = ""
        self._translation_lines = []
        self._translation_text_shown = ""
        self.overlay.set_translation("", "")
        playback = self.active_playback()
        if playback is not None:
            self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_LOADING, animate=False)
            self.worker.request(playback)
        self._log("reloading lyrics")

    def stop_hotkeys(self) -> None:
        if self.hotkeys is None:
            return
        try:
            self.hotkeys.unregister_all()
        except Exception:
            pass

    def quit(self) -> None:
        self.stop_hotkeys()
        self.listener.stop()
        try:
            self.timer.stop()
        except Exception:
            pass
        if self._call_captioner is not None:
            try:
                self._call_captioner.stop()
            except Exception:
                pass
            self._call_captioner = None
        if self._reactive is not None:
            try:
                self._reactive.stop()
            except Exception:
                pass
            self._reactive = None
        try:
            self.player.shutdown()
        except Exception:
            pass
        try:
            self.tray.hide()
        except Exception:
            pass
        self.app.quit()

    def toggle_manual_visibility(self) -> None:
        """Tray-icon single click: pop the lyrics up, or tuck them away."""
        if self._visible and not self._manual_hidden:
            self._manual_hidden = True
            self._set_overlay_visible(False)
            self._log("overlay: hidden manually (tray click)")
        else:
            self._manual_hidden = False
            self._set_overlay_visible(True)
            if self.active_playback() is None and not self.settings.get("call_captions"):
                self.overlay.set_placeholder("", "", PLACEHOLDER_IDLE, animate=False)
            self._log("overlay: shown manually (tray click)")

    def _on_tray_activated(self, reason) -> None:
        try:
            if reason == QSystemTrayIcon.ActivationReason.Trigger:
                # Windows sends Trigger *then* DoubleClick for a double-click.
                # Defer the single-click action so a double-click can cancel it
                # instead of hiding the card a moment before unlocking it.
                if self._tray_click_timer is not None:
                    self._tray_click_timer.start()
            elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
                if self._tray_click_timer is not None:
                    self._tray_click_timer.stop()
                if self.overlay.is_locked():
                    self.unlock_overlay()
                else:
                    self.overlay.set_locked(True, emit=True)
        except Exception as exc:
            self._log(f"tray activation failed: {exc}")

    def _single_tray_click(self) -> None:
        """A real single click: unlock if locked, otherwise show/hide."""
        try:
            if self.overlay.is_locked():
                self.unlock_overlay()
            else:
                self.toggle_manual_visibility()
        except Exception as exc:
            self._log(f"tray click failed: {exc}")

    def _update_tooltip(self) -> None:
        if getattr(self, "tray", None) is None:
            return
        playback = self.active_playback()
        if self.overlay.is_locked():
            hint = "Locked (click-through) \u00b7 Click to unlock \u00b7 Double-click toggles lock"
        else:
            hint = "Click to show/hide \u00b7 Double-click locks \u00b7 Right-click for menu"
        if playback is None:
            self.tray.setToolTip(f"{APP_TITLE}\nNothing is playing (open Spotify, Apple Music or SoundCloud)\n{hint}")
            return
        if playback.playing:
            text = f"{APP_TITLE}\n{playback.title}\n{playback.artist}"
            if self._no_lyrics:
                text += "\n(no synced lyrics found)"
        else:
            text = f"{APP_TITLE}\nPaused: {playback.title}"
        self.tray.setToolTip(f"{text}\n{hint}")

    # -- main loop --------------------------------------------------------

    def tick(self) -> None:
        now = time.monotonic()
        self._drain_lyrics()
        self._drain_artwork()
        self._drain_translation()
        self._poll_update_event()
        self._poll_fullscreen(now)
        self._tick_slideshow(now)
        self._maybe_auto_update(now)
        self._poll_reactive()
        self._watch_foreground()

        # "Discord presence" call captions take over the overlay while on.
        if self._tick_call_captions(now):
            return

        playback = self.active_playback()
        self._maybe_fetch_artwork(playback)
        if playback is not None:
            self._tap_tick(playback, now)

        playing = playback is not None and playback.playing
        if playing != self._playing:
            self._playing = playing
            self.overlay.set_playing(playing)
            self._refresh_tray_menu()
            self._log("playback: playing" if playing else "playback: paused/closed")

        if playback is not None:
            self._none_since = None

        if playback is None or not playback.playing:
            if self._manual_hidden:
                return
            if playback is None and self._none_since is None:
                self._none_since = now
            if playback is not None:
                # Paused with a known track (e.g. launched while paused):
                # register it, preload lyrics, and freeze on the current
                # line instead of claiming nothing is playing.
                if playback.key != self._track_key:
                    self._track_key = playback.key
                    self._lyrics = None
                    self._line_index = None
                    self._no_lyrics = False
                    self._translation_key = ""
                    self._translation_lines = []
                    self._translation_text_shown = ""
                    self.overlay.set_translation("", "")
                    self.overlay.set_track(playback.title, playback.artist)
                    self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_LOADING, animate=False)
                    self.worker.request(playback)
                    self._refresh_tray_menu()
                    self._update_tooltip()
                    self._log(f"track (paused): {playback.title} - {playback.artist} ({playback.duration:.0f}s)")
                elif self._lyrics is not None and self._lyrics.has_timing:
                    self._ensure_translation(playback)
                    position = self._playback_raw_position(playback) + self._active_offset_seconds(playback)
                    index = self._lyrics.index_at(position)
                    if index >= 0 and index != self._line_index:
                        self._line_index = index
                        lines = self._lyrics.lines
                        upcoming = lines[index + 1][1] if index + 1 < len(lines) else ""
                        self.overlay.set_content(lines[index][1], upcoming, animate=False)
                    elif index < 0 and self._line_index != -1:
                        self._line_index = -1
                        self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_INTRO, animate=False)
                    if index >= 0:
                        self._apply_translation_to_overlay(index)
                        self._update_line_progress(index, position)
                    else:
                        self._apply_translation_to_overlay(-1)
                        self.overlay.set_line_progress(0.0)
                    if playback.duration > 0:
                        self.overlay.set_progress(position / playback.duration)
            elif not self._track_key:
                self.overlay.set_placeholder("", "", PLACEHOLDER_IDLE, animate=False)
            elif self._none_since is not None and now - self._none_since > PAUSE_HIDE_GRACE:
                # Spotify has been gone a while: clear the stale track.
                self._track_key = ""
                self._lyrics = None
                self._line_index = None
                self._no_lyrics = False
                self._translation_key = ""
                self._translation_lines = []
                self._apply_translation_to_overlay(-1)
                self.overlay.set_track("", "")
                self.overlay.set_placeholder("", "", PLACEHOLDER_IDLE, animate=False)
                self._update_tooltip()
            if not self.overlay.is_locked() or not self._seen_playback:
                # Unlocked means "desktop / design mode": keep the card on
                # screen while paused so it can still be seen, dragged and
                # right-clicked. Before the first track ever plays it is shown
                # too, so a fresh launch is never invisible. Locked mode hides
                # on pause once playback has happened.
                self._set_overlay_visible(True)
            elif now - self._last_active > PAUSE_HIDE_GRACE:
                self._set_overlay_visible(False)
            return

        self._last_active = now
        self._seen_playback = True

        if playback.key != self._track_key:
            self._track_key = playback.key
            self._lyrics = None
            self._line_index = None
            self._no_lyrics = False
            self._translation_key = ""
            self._translation_lines = []
            self._translation_text_shown = ""
            self.overlay.set_translation("", "")
            self.overlay.set_progress(0.0)
            self.overlay.set_line_progress(0.0)
            self.overlay.set_track(playback.title, playback.artist)
            self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_LOADING, animate=False)
            self.worker.request(playback)
            self._refresh_tray_menu()
            self._refresh_layer("track")
            app_name = playback.app_id.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] or "?"
            self._log(f"track: {playback.title} - {playback.artist} ({playback.duration:.0f}s) via {app_name}")

        if not self._manual_hidden:
            self._set_overlay_visible(True)

        raw_position = self._playback_raw_position(playback)
        if playback.duration > 0:
            self.overlay.set_progress(raw_position / playback.duration)

        if self._lyrics is None:
            return

        self._ensure_translation(playback)
        position = raw_position + self._active_offset_seconds(playback)
        index = self._lyrics.index_at(position)
        if index < 0:
            # Before the first timestamp (intro, or the song restarted).
            if self._line_index != -1:
                self._line_index = -1
                self._apply_translation_to_overlay(-1)
                self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_INTRO, animate=False)
            self.overlay.set_line_progress(0.0)
            return
        if index != self._line_index:
            self._line_index = index
            lines = self._lyrics.lines
            current = lines[index][1]
            upcoming = lines[index + 1][1] if index + 1 < len(lines) else ""
            self.overlay.restart_line_fill()
            self.overlay.set_content(current, upcoming)
            self._refresh_layer("line")
            self._log(f"line {index:3d} @ {position:6.2f}s  {current[:80]}")
        self._apply_translation_to_overlay(index)
        self._update_line_progress(index, position)

    def _update_line_progress(self, index: int, position: float) -> None:
        """Karaoke sync: fraction of the current lyric line already sung.

        Computed from the real playback position and the LRC timestamps, so
        the fill sweeps across the lyric in time with the song (and freezes
        when paused because the position stops advancing).
        """
        lyrics = self._lyrics
        if lyrics is None or not lyrics.has_timing or not (0 <= index < len(lyrics.lines)):
            self.overlay.set_line_progress(0.0)
            return
        times = getattr(lyrics, "times", None) or [float(t) for t, _ in lyrics.lines]
        start = times[index]
        end = times[index + 1] if index + 1 < len(times) else start + 4.5
        span = end - start
        if span < 0.6:
            span = 0.9  # very fast interjection: readable short sweep
        frac = (position - start) / span
        self.overlay.set_line_progress(frac)

    def _drain_lyrics(self) -> None:
        while True:
            try:
                key, lyrics = self.worker.results.get_nowait()
            except queue.Empty:
                return
            self.worker.ack(key)
            if key != self._track_key:
                continue
            self._lyrics = lyrics
            self._line_index = None
            self._translation_key = ""
            self._translation_lines = []
            self._translation_text_shown = ""
            playback = self.active_playback()
            if lyrics is not None and lyrics.has_timing:
                self._no_lyrics = False
                self._log(f"lyrics: {len(lyrics.lines)} lines ({lyrics.source})")
                if playback is not None:
                    self.overlay.set_track(playback.title, playback.artist)
            else:
                self._no_lyrics = True
                self._log("lyrics: none found")
                if playback is not None:
                    self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_NONE, animate=False)
            self._update_tooltip()

    def _set_overlay_visible(self, visible: bool) -> None:
        if visible and (self._manual_hidden or self._fullscreen_hidden):
            return
        if visible == self._visible:
            return
        self._visible = visible
        self.overlay.set_visible(visible)
        if visible:
            # The fade-in starts at alpha 0, so re-assert after it has landed.
            QTimer.singleShot(260, lambda: self._refresh_layer("show"))
        try:
            state = self.overlay.window_state()
        except Exception as exc:
            state = f"state unavailable: {exc}"
        self._log(("overlay: shown " if visible else "overlay: hidden ") + state)

    def _log(self, message: str) -> None:
        if _QUIET_LOGS:
            return
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        if self.debug:
            print(line, flush=True)
        try:
            with RUN_LOG.open("a", encoding="utf-8", errors="replace") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def single_instance_guard():
    """Return a mutex handle, or None if another copy is already running."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    handle = kernel32.CreateMutexW(None, False, "Local\\SpotifyLyricsOverlay_v1")
    if not handle:
        return object()
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return handle


def _install_excepthook() -> None:
    """Log exceptions raised inside Qt slots; pythonw would otherwise drop them."""
    original = sys.excepthook

    def hook(exc_type, exc, tb) -> None:
        try:
            with ERROR_LOG.open("a", encoding="utf-8", errors="replace") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                traceback.print_exception(exc_type, exc, tb, file=fh)
        except OSError:
            pass
        original(exc_type, exc, tb)

    sys.excepthook = hook


def _report_fatal(exc: BaseException) -> None:
    """Silent (pythonw) launches swallow tracebacks; persist one and tell the user."""
    details = "".join(traceback.format_exception(exc))
    try:
        ERROR_LOG.write_text(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n{details}", encoding="utf-8", errors="replace"
        )
    except OSError:
        pass
    print(details, file=sys.stderr)
    try:
        ctypes.windll.user32.MessageBoxW(
            None,
            f"Spotify Lyrics Overlay failed to start.\n\n{exc}\n\nDetails were written to:\n{ERROR_LOG}",
            APP_TITLE,
            0x10,
        )
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--debug", action="store_true", help="print playback and lyric state to the console")
    args = parser.parse_args()

    if args.debug:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SpotifyLyricsOverlay")
    except Exception:
        pass

    guard = single_instance_guard()
    if guard is None:
        print("Spotify Lyrics Overlay is already running (check the system tray).")
        return 0

    try:
        RUN_LOG.write_text(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n", encoding="utf-8")
    except OSError:
        pass

    _install_excepthook()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setQuitOnLastWindowClosed(False)
    # Menus/dialogs use the application font; Arial keeps them readable even
    # where the default system font has been replaced with a display font.
    app.setFont(QFont("Arial", 10))

    controller = Controller(app, debug=args.debug)
    app.aboutToQuit.connect(controller.stop_hotkeys)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("[tray] system tray unavailable; use Ctrl+Shift+Q to quit")
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - must never fail silently
        _report_fatal(exc)
        raise SystemExit(1)
