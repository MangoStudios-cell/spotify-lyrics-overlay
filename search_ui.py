"""Search & Play window: find songs (free sources + local files) and play them.

The built-in player feeds the same Playback shape as the Windows media session,
so lyrics, karaoke, translations, album art, offsets etc. all keep working for
tracks played here. No ads, no accounts, no key-required services.
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from music import (
    SOURCE_LABELS,
    TrackResult,
    fetch_artwork_bytes,
    filter_local_tracks,
    scan_local_library,
    search_online,
    youtube_search_url,
)

ONLINE_SOURCES = ("audius", "deezer", "itunes")


def format_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def track_line(track: TrackResult) -> str:
    bits = [track.title]
    if track.artist:
        bits.append(track.artist)
    label = SOURCE_LABELS.get(track.source, track.source)
    if track.source == "local":
        label = f"{label} \u00b7 {Path(track.local_path).suffix.lstrip('.').upper() or 'audio'}"
    line = f"{bits[0]} \u2014 {bits[1]}" if len(bits) > 1 else bits[0]
    length = f" \u00b7 {format_time(track.duration)}" if track.duration else ""
    return f"{line}  [{label}{length}]"


class _Bridge(QObject):
    search_done = Signal(object, object, object)  # (tracks, errors, query)
    art_done = Signal(str, object)  # (url, bytes|None)


class SearchPlayDialog(QDialog):
    """Ad-free song search + transport, wired to the controller's player."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("Search & Play \u2014 Spotify Lyrics Overlay")
        self.setMinimumSize(640, 520)
        self._bridge = _Bridge(self)
        self._bridge.search_done.connect(self._on_search_done)
        self._bridge.art_done.connect(self._on_art_done)
        self._results: list[TrackResult] = []
        self._local_cache: list[TrackResult] | None = None
        self._search_token = 0
        self._art_url = ""
        self._seek_dragging = False
        self._loading_art: set[str] = set()
        self._build()
        self.setStyleSheet(
            "QDialog { background: #14161c; color: #e9edf5; }"
            "QWidget { color: #e9edf5; }"
            "QLineEdit { background: #1c2029; border: 1px solid #303647; border-radius: 6px; padding: 7px 9px; font-size: 13px; }"
            "QPushButton { background: #262c3b; border: 1px solid #39415a; border-radius: 6px; padding: 6px 12px; }"
            "QPushButton:hover { background: #303850; }"
            "QPushButton#accentButton { background: #2b6cb0; border-color: #3d84cf; font-weight: 600; }"
            "QListWidget { background: #171a22; border: 1px solid #2a2e3a; border-radius: 8px; padding: 4px; }"
            "QListWidget::item { padding: 6px 5px; border-radius: 4px; }"
            "QListWidget::item:selected { background: #2c3e5c; }"
            "QLabel#note { color: #93a0b8; font-size: 11px; }"
            "QLabel#nowTitle { font-size: 14px; font-weight: 600; }"
            "QLabel#nowArtist { color: #a9b6cc; }"
        )
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(250)
        self._sync_timer.timeout.connect(self.refresh)
        self._sync_timer.start()

    # -- layout ------------------------------------------------------------

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        search_row = QHBoxLayout()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("Search a song or artist\u2026  (e.g. Blinding Lights)")
        self.query_edit.returnPressed.connect(self.start_search)
        self.search_button = QPushButton("Search")
        self.search_button.setObjectName("accentButton")
        self.search_button.clicked.connect(self.start_search)
        search_row.addWidget(self.query_edit, 1)
        search_row.addWidget(self.search_button)
        layout.addLayout(search_row)

        sources_row = QHBoxLayout()
        self.source_boxes: dict[str, QCheckBox] = {}
        for source, label in (
            ("audius", "Audius (full tracks)"),
            ("deezer", "Deezer (30s previews)"),
            ("itunes", "Apple (30s previews)"),
            ("local", "Local files"),
        ):
            box = QCheckBox(label)
            box.setChecked(True)
            box.toggled.connect(lambda _on: self._rerun_from_cache())
            self.source_boxes[source] = box
            sources_row.addWidget(box)
        sources_row.addStretch(1)
        layout.addLayout(sources_row)

        self.status = QLabel("Type a song name and press Search. Results come from free, ad-free sources; nothing is pirated or downloaded.")
        self.status.setObjectName("note")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.list = QListWidget()
        self.list.setAlternatingRowColors(False)
        self.list.itemDoubleClicked.connect(lambda _item: self.play_selected())
        self.list.currentRowChanged.connect(lambda _row: self._update_buttons())
        layout.addWidget(self.list, 1)

        actions = QHBoxLayout()
        self.play_button = QPushButton("Play selected")
        self.play_button.setObjectName("accentButton")
        self.play_button.clicked.connect(self.play_selected)
        self.queue_button = QPushButton("Play from here (queue below)")
        self.queue_button.clicked.connect(self.play_from_here)
        self.open_button = QPushButton("Open source page")
        self.open_button.clicked.connect(self._open_selected_page)
        self.youtube_button = QPushButton("Open in YouTube")
        self.youtube_button.setToolTip("Opens a YouTube search for the selected song in your default browser (no download or stream here).")
        self.youtube_button.clicked.connect(self._open_selected_youtube)
        actions.addWidget(self.play_button)
        actions.addWidget(self.queue_button)
        actions.addWidget(self.open_button)
        actions.addWidget(self.youtube_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        layout.addWidget(self._build_now_playing())

        footer = QHBoxLayout()
        note = QLabel(
            "No ads, no accounts, no keys. Audius = full independent tracks; Deezer / Apple = official promo previews; "
            "Local = audio files already on this PC (Music folder)."
        )
        note.setObjectName("note")
        note.setWordWrap(True)
        footer.addWidget(note, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.hide)
        footer.addWidget(close)
        layout.addLayout(footer)
        self._update_buttons()

    def _build_now_playing(self) -> QWidget:
        box = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 8, 0, 0)

        top = QHBoxLayout()
        self.art_label = QLabel()
        self.art_label.setFixedSize(56, 56)
        self.art_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art_label.setStyleSheet("background: #1c2029; border: 1px solid #2a2e3a; border-radius: 8px; color: #7f8ba3;")
        self.art_label.setText("\u266a")
        top.addWidget(self.art_label)
        text_col = QVBoxLayout()
        self.now_title = QLabel("Nothing playing")
        self.now_title.setObjectName("nowTitle")
        self.now_title.setWordWrap(True)
        self.now_artist = QLabel("Pick a song above and press Play.")
        self.now_artist.setObjectName("nowArtist")
        self.now_artist.setWordWrap(True)
        text_col.addWidget(self.now_title)
        text_col.addWidget(self.now_artist)
        top.addLayout(text_col, 1)
        outer.addLayout(top)

        transport = QHBoxLayout()
        self.prev_button = QPushButton("\u23ee Prev")
        self.toggle_button = QPushButton("\u25b6 Play")
        self.toggle_button.setObjectName("accentButton")
        self.next_button = QPushButton("Next \u23ed")
        self.stop_button = QPushButton("\u25a0 Stop")
        self.prev_button.clicked.connect(lambda: self.controller.prev_track())
        self.toggle_button.clicked.connect(lambda: self.controller.toggle_pause())
        self.next_button.clicked.connect(lambda: self.controller.next_track())
        self.stop_button.clicked.connect(lambda: self.controller.stop_playback())
        for button in (self.prev_button, self.toggle_button, self.next_button, self.stop_button):
            transport.addWidget(button)
        transport.addSpacing(10)
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setStyleSheet("font-family: Consolas, monospace; color: #b9c5d8;")
        transport.addWidget(self.time_label)
        outer.addLayout(transport)

        progress_row = QHBoxLayout()
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderPressed.connect(self._seek_pressed)
        self.seek_slider.sliderReleased.connect(self._seek_released)
        self.seek_slider.sliderMoved.connect(self._seek_moved)
        progress_row.addWidget(self.seek_slider, 1)
        progress_row.addWidget(QLabel("Volume"))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(110)
        self.volume_slider.setValue(int(round(self.controller.get_volume() * 100)))
        self.volume_slider.valueChanged.connect(lambda v: self.controller.set_volume(v / 100.0))
        progress_row.addWidget(self.volume_slider)
        outer.addLayout(progress_row)
        return box

    # -- search ------------------------------------------------------------

    def _sources(self) -> tuple[tuple[str, ...], bool]:
        online = tuple(s for s in ONLINE_SOURCES if self.source_boxes[s].isChecked())
        local = self.source_boxes["local"].isChecked()
        return online, local

    def start_search(self) -> None:
        query = " ".join(self.query_edit.text().split())
        online, local = self._sources()
        if not query:
            if local:
                self._rerun_from_cache()
            else:
                self.status.setText("Type a song or artist first.")
            return
        self._search_token += 1
        token = self._search_token
        self.search_button.setEnabled(False)
        self.status.setText(f"Searching for \u201c{query}\u201d\u2026")
        local_cached = self._local_cache

        def work() -> None:
            errors: list[str] = []
            tracks: list[TrackResult] = []
            if online:
                try:
                    tracks, errors = search_online(query, limit=10, sources=online)
                except Exception as exc:  # noqa: BLE001
                    errors = [f"online search failed: {exc}"]
            if local:
                items = local_cached
                if items is None:
                    try:
                        items = scan_local_library(limit=800)
                    except Exception as exc:  # noqa: BLE001
                        items = []
                        errors.append(f"local scan failed: {exc}")
                local_matches = filter_local_tracks(items, query)
                # Local files first: they are full-length and instant.
                tracks = local_matches + tracks
            self._bridge.search_done.emit((tracks, token), errors, query)

        threading.Thread(target=work, name="slo-search-ui", daemon=True).start()

    def _rerun_from_cache(self) -> None:
        query = " ".join(self.query_edit.text().split())
        online, local = self._sources()
        if not query:
            if local and self._local_cache is not None:
                self._present(list(self._local_cache), [], query)
            return
        self.start_search()

    def _on_search_done(self, payload, errors, query) -> None:
        tracks, token = payload
        if token != self._search_token:
            return
        self.search_button.setEnabled(True)
        self._local_cache = None  # pick up newly added local files next time
        if self.source_boxes["local"].isChecked():
            # Re-scan lazily only when local results were included; keep the
            # non-online portion cached for filter toggles.
            pass
        self._present(tracks, errors, query)

    def _present(self, tracks: list[TrackResult], errors: list[str], query: str) -> None:
        self._results = list(tracks)
        self.list.clear()
        for track in self._results:
            item = QListWidgetItem(track_line(track))
            item.setData(Qt.ItemDataRole.UserRole, track)
            item.setToolTip(
                f"{track.title}\n{track.artist}\n{track.album or ''}\nSource: {track.source_label}"
                + ("\n(30-second official preview)" if track.is_preview else "")
            )
            self.list.addItem(item)
        if self._results:
            self.list.setCurrentRow(0)
            note = f"{len(self._results)} result(s). Double-click to play; use \u201cPlay from here\u201d to queue everything below."
            if errors:
                note += "  Some sources were unavailable (" + "; ".join(errors) + ")."
            self.status.setText(note)
        else:
            message = f"No songs found for \u201c{query}\u201d."
            if errors:
                message += "  " + "; ".join(errors)
            self.status.setText(message)
        self._update_buttons()

    def _selected(self) -> tuple[TrackResult | None, int]:
        row = self.list.currentRow()
        if 0 <= row < len(self._results):
            return self._results[row], row
        return None, -1

    def _update_buttons(self) -> None:
        has = self._selected()[0] is not None
        self.play_button.setEnabled(has)
        self.queue_button.setEnabled(has)
        self.open_button.setEnabled(bool(has and self._selected()[0].page_url))
        self.youtube_button.setEnabled(has)

    def play_selected(self) -> None:
        track, row = self._selected()
        if track is None:
            return
        queue = self._results[row:] + self._results[:row]
        self.controller.play_track(track, queue=queue, index=0)

    def play_from_here(self) -> None:
        self.play_selected()

    def _open_selected_page(self) -> None:
        track, _row = self._selected()
        if track is not None and track.page_url:
            QDesktopServices.openUrl(QUrl(track.page_url))

    def _open_selected_youtube(self) -> None:
        track, _row = self._selected()
        if track is not None:
            QDesktopServices.openUrl(QUrl(youtube_search_url(track.title, track.artist)))

    # -- transport sync ----------------------------------------------------

    def _seek_pressed(self) -> None:
        self._seek_dragging = True

    def _seek_moved(self, value: int) -> None:
        duration = self.controller.player_duration()
        self.time_label.setText(f"{format_time(duration * value / 1000.0)} / {format_time(duration)}")

    def _seek_released(self) -> None:
        self._seek_dragging = False
        duration = self.controller.player_duration()
        if duration > 0:
            self.controller.seek_to(duration * self.seek_slider.value() / 1000.0)

    def _on_art_done(self, url: str, data) -> None:
        if url != self._art_url:
            return
        if data:
            pixmap = QPixmap()
            if pixmap.loadFromData(bytes(data)):
                self.art_label.setText("")
                self.art_label.setPixmap(
                    pixmap.scaled(
                        56, 56, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
                    )
                )
                return
        self.art_label.setPixmap(QPixmap())
        self.art_label.setText("\u266a")

    def refresh(self) -> None:
        """Called by the controller tick + a local timer while visible."""
        if not self.isVisible():
            return
        playback = self.controller.active_playback()
        builtin = self.controller.is_builtin_playing(playback)
        if playback is None:
            self.now_title.setText("Nothing playing")
            self.now_artist.setText("Pick a song above and press Play.")
            self.toggle_button.setText("\u25b6 Play")
            self.time_label.setText("0:00 / 0:00")
            if not self._seek_dragging:
                self.seek_slider.setValue(0)
            self._set_buttons_enabled(False)
            return
        self._set_buttons_enabled(True)
        self.now_title.setText(playback.title or "Unknown title")
        origin = "Built-in player" if builtin else "Playing in another app (the built-in player takes over when you press Play)"
        self.now_artist.setText(f"{playback.artist or 'Unknown artist'}  \u00b7  {origin}")
        self.toggle_button.setText("\u23f8 Pause" if playback.playing else "\u25b6 Play")
        elapsed = 0.0
        if playback.playing:
            elapsed = (self.controller.time_now() - playback.sampled_at) * playback.rate
        position = min(max(0.0, playback.position + elapsed), playback.duration) if playback.duration > 0 else 0.0
        if not self._seek_dragging:
            self.time_label.setText(f"{format_time(position)} / {format_time(playback.duration)}")
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(int(round(1000.0 * position / playback.duration)) if playback.duration > 0 else 0)
            self.seek_slider.blockSignals(False)
        # Built-in cover art (search result thumbnail / local folder cover).
        url = ""
        track = self.controller.current_track()
        if builtin and track is not None:
            url = track.artwork_url
            if track.artwork_file and Path(track.artwork_file).is_file() and not url:
                url = ""
                if self._art_url != f"file:{track.artwork_file}":
                    self._art_url = f"file:{track.artwork_file}"
                    try:
                        data = Path(track.artwork_file).read_bytes()
                    except OSError:
                        data = None
                    self._on_art_done(self._art_url, data)
                return
        if url != self._art_url:
            self._art_url = url
            self.art_label.setPixmap(QPixmap())
            self.art_label.setText("\u266a")
            if url and url not in self._loading_art:
                self._loading_art.add(url)

                def load_art(target: str) -> None:
                    data = fetch_artwork_bytes(target)
                    self._loading_art.discard(target)
                    self._bridge.art_done.emit(target, data)

                threading.Thread(target=load_art, args=(url,), name="slo-art", daemon=True).start()

    def _set_buttons_enabled(self, enabled: bool) -> None:
        for button in (self.prev_button, self.toggle_button, self.next_button, self.stop_button):
            button.setEnabled(enabled)
