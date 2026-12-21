"""Spotify Lyrics Overlay - live synced lyrics in the corner of your screen.

Run:  python main.py [--debug]
Right-click the widget (while unlocked) for shape / theme / animation / media controls.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QActionGroup, QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QColorDialog, QMenu, QStyle, QSystemTrayIcon

import settings as settings_store
from hotkeys import MOD_ALT, MOD_CONTROL, MOD_SHIFT, VK, HotkeyManager
from lyrics import LyricsClient
from overlay import ACCENTS, ANIMATIONS, LAYERS, SHAPES, THEMES, Overlay, foreground_hwnd
from spotify import SpotifyListener

APP_TITLE = "Spotify Lyrics Overlay"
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
            try:
                lyrics = self._client.get(
                    playback.title, playback.artist, playback.album, playback.duration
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
        playback = self.listener.latest()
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
                         checkable=True, checked=overlay.accent_id() == accent_id, group=accent_group)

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
        self._action(design_menu, "Reset position", self.reset_position)

        # -- category: Lyrics
        lyrics_menu = menu.addMenu("Lyrics")
        offset_menu = lyrics_menu.addMenu("Lyrics offset")
        offset_menu.addAction(f"Current: {int(self.settings.get('offset_ms') or 0) / 1000:+.1f} s").setEnabled(False)
        offset_menu.addSeparator()
        offset_menu.addAction("-0.1 s\tCtrl+Shift+[").triggered.connect(lambda: self.change_offset(-OFFSET_STEP_MS))
        offset_menu.addAction("+0.1 s\tCtrl+Shift+]").triggered.connect(lambda: self.change_offset(OFFSET_STEP_MS))
        offset_menu.addAction("Reset offset").triggered.connect(self.reset_offset)

        lyrics_menu.addSeparator()
        self._action(lyrics_menu, "Reload lyrics", self.reload_lyrics)

        # -- category: App
        app_menu = menu.addMenu("App")
        self._action(app_menu, "All media apps (Spotify, Apple Music, SoundCloud, browsers)",
                     self.set_any_app, checkable=True,
                     checked=bool(self.settings.get("any_media_app")))
        self._action(app_menu, "Start with Windows", self.set_start_with_windows,
                     checkable=True, checked=startup_script_path().exists())
        self._action(app_menu, "Pin tray icon in taskbar\u2026", self.open_tray_settings_help)
        menu.addSeparator()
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

    def media(self, command: str) -> None:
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
        if self.listener.latest() is None:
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
        playback = self.listener.latest()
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
            if self.listener.latest() is None:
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
        playback = self.listener.latest()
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
        self._watch_foreground()
        playback = self.listener.latest()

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
                    self.overlay.set_track(playback.title, playback.artist)
                    self.overlay.set_placeholder(playback.title, playback.artist, PLACEHOLDER_LOADING, animate=False)
                    self.worker.request(playback)
                    self._refresh_tray_menu()
                    self._update_tooltip()
                    self._log(f"track (paused): {playback.title} - {playback.artist} ({playback.duration:.0f}s)")
                elif self._lyrics is not None and self._lyrics.has_timing:
                    position = playback.position + int(self.settings.get("offset_ms") or 0) / 1000.0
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
                        self._update_line_progress(index, position)
                    else:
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

        elapsed = (now - playback.sampled_at) * playback.rate
        if playback.duration > 0:
            self.overlay.set_progress((playback.position + elapsed) / playback.duration)

        if self._lyrics is None:
            return

        position = playback.position + elapsed + int(self.settings.get("offset_ms") or 0) / 1000.0
        index = self._lyrics.index_at(position)
        if index < 0:
            # Before the first timestamp (intro, or the song restarted).
            if self._line_index != -1:
                self._line_index = -1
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
            playback = self.listener.latest()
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
