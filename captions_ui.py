"""Call captions window ("Discord presence"): live subtitles for voice calls.

Shows who is talking ("You", "Alice" or "Friend 1") and what they said. Audio
stays on the PC (loopback of the call + your microphone, transcribed locally
by faster-whisper); nothing is uploaded.
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from call_captions import MODEL_CHOICES, list_microphones


class CaptionsDialog(QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("Call captions (\u201cDiscord presence\u201d) \u2014 Spotify Lyrics Overlay")
        self.setMinimumSize(560, 560)
        self._loading = True
        self._build()
        self._loading = False
        self.refresh_status()
        self.setStyleSheet(
            "QDialog { background: #14161c; color: #e9edf5; }"
            "QWidget { color: #e9edf5; }"
            "QGroupBox { border: 1px solid #2a2e3a; border-radius: 8px; margin-top: 10px; padding: 10px 8px 8px 8px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #9fb4d8; }"
            "QComboBox, QLineEdit { background: #1c2029; border: 1px solid #303647; border-radius: 5px; padding: 4px 6px; }"
            "QPushButton { background: #262c3b; border: 1px solid #39415a; border-radius: 6px; padding: 6px 12px; }"
            "QPushButton:hover { background: #303850; }"
            "QPushButton#accentButton { background: #2b6cb0; border-color: #3d84cf; font-weight: 600; }"
            "QTextEdit { background: #171a22; border: 1px solid #2a2e3a; border-radius: 8px; font-size: 13px; }"
            "QListWidget { background: #171a22; border: 1px solid #2a2e3a; border-radius: 8px; }"
            "QLabel#note { color: #93a0b8; font-size: 11px; }"
            "QLabel#status { font-weight: 600; }"
        )

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        s = self.controller.settings

        top = QGroupBox("Live call captions")
        form = QFormLayout(top)
        self.enable_box = QCheckBox("Show live captions for voice calls in the overlay")
        self.enable_box.setChecked(bool(s.get("call_captions")))
        self.enable_box.toggled.connect(self._on_enable)
        form.addRow(self.enable_box)
        self.status_label = QLabel("Off")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        form.addRow("Status", self.status_label)

        model = QComboBox()
        self.model_combo = model
        for value, label in MODEL_CHOICES:
            model.addItem(label, value)
        index = model.findData(str(s.get("captions_model") or "tiny.en"))
        model.setCurrentIndex(index if index >= 0 else 0)
        model.currentIndexChanged.connect(self._on_model)
        form.addRow("Speech model", model)

        mic_row = QHBoxLayout()
        self.mic_combo = QComboBox()
        self.mic_combo.addItem("Default microphone", "")
        for name in list_microphones():
            self.mic_combo.addItem(name, name)
        index = self.mic_combo.findData(str(s.get("captions_mic") or ""))
        self.mic_combo.setCurrentIndex(index if index >= 0 else 0)
        self.mic_combo.currentIndexChanged.connect(self._on_mic)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh_mics)
        mic_row.addWidget(self.mic_combo, 1)
        mic_row.addWidget(refresh)
        form.addRow("Your microphone (\u201cYou\u201d)", mic_row)
        note = QLabel(
            "Friends are heard from the call's own audio (WASAPI loopback), so captions still work when your "
            "headphones/speakers are broken and you cannot hear them. Your mic is captioned as \u201cYou\u201d. "
            "Audio never leaves the PC; the speech model downloads once (free, no account, no ads).\n"
            "Speakers are named from Discord's active-speaker label when available; otherwise voices are grouped "
            "into Friend 1, Friend 2\u2026 which you can rename below."
        )
        note.setObjectName("note")
        note.setWordWrap(True)
        form.addRow(note)
        layout.addWidget(top)

        names_box = QGroupBox("Speaker names")
        nv = QVBoxLayout(names_box)
        self.names_list = QListWidget()
        self.names_list.setMaximumHeight(110)
        nv.addWidget(self.names_list)
        edit_row = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("New name for the selected speaker (e.g. Alex)")
        save_name = QPushButton("Rename selected")
        save_name.clicked.connect(self._rename_selected)
        edit_row.addWidget(self.name_edit, 1)
        edit_row.addWidget(save_name)
        nv.addLayout(edit_row)
        layout.addWidget(names_box)

        log_box = QGroupBox("What was said")
        lv = QVBoxLayout(log_box)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Captions appear here as people talk. The overlay shows the latest line too.")
        lv.addWidget(self.log, 1)
        clear_row = QHBoxLayout()
        clear = QPushButton("Clear transcript")
        clear.clicked.connect(self.log.clear)
        close = QPushButton("Close")
        close.clicked.connect(self.hide)
        clear_row.addWidget(clear)
        clear_row.addStretch(1)
        clear_row.addWidget(close)
        lv.addLayout(clear_row)
        layout.addWidget(log_box, 1)
        self._populate_names()

    # -- actions ------------------------------------------------------------

    def _on_enable(self, checked: bool) -> None:
        if not self._loading:
            self.controller.set_call_captions(bool(checked))

    def _on_model(self, _index: int) -> None:
        if not self._loading:
            self.controller.apply_setting("captions_model", self.model_combo.currentData())

    def _on_mic(self, _index: int) -> None:
        if not self._loading:
            self.controller.apply_setting("captions_mic", self.mic_combo.currentData() or "")

    def _refresh_mics(self) -> None:
        current = self.controller.settings.get("captions_mic") or ""
        self._loading = True
        self.mic_combo.clear()
        self.mic_combo.addItem("Default microphone", "")
        for name in list_microphones():
            self.mic_combo.addItem(name, name)
        index = self.mic_combo.findData(current)
        self.mic_combo.setCurrentIndex(index if index >= 0 else 0)
        self._loading = False

    # -- names --------------------------------------------------------------

    def _populate_names(self) -> None:
        previous = self.names_list.currentItem()
        current_key = previous.data(Qt.ItemDataRole.UserRole) if previous is not None else None
        self.names_list.clear()
        names = self.controller.settings.get("call_speaker_names") or {}
        keys = list(names.keys())
        for key in self.controller.caption_speakers():
            if key not in keys:
                keys.append(key)
        if "you" not in keys:
            keys.append("you")
        keys = ["you"] + sorted(k for k in keys if k != "you")
        for key in keys:
            label = self.controller.caption_speaker_name(key)
            item = QListWidgetItem(f"{label}   ({key})")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.names_list.addItem(item)
            if key == current_key:
                self.names_list.setCurrentItem(item)
        if self.names_list.count() and self.names_list.currentRow() < 0:
            self.names_list.setCurrentRow(0)

    def _rename_selected(self) -> None:
        item = self.names_list.currentItem()
        name = " ".join(self.name_edit.text().split())[:32]
        if item is None or not name:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        self.controller.rename_caption_speaker(key, name)
        self.name_edit.clear()
        self._populate_names()

    # -- live updates -------------------------------------------------------

    def set_status(self, text: str, *, error: bool = False) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet("color: #ff8a8a;" if error else "color: #8fe3a6;")

    def refresh_status(self) -> None:
        enabled = bool(self.controller.settings.get("call_captions"))
        self._loading = True
        self.enable_box.setChecked(enabled)
        self._loading = False
        if not enabled:
            self.set_status("Off \u2014 tick the box to start listening for calls. The first start downloads the speech model.")
        else:
            text, error = self.controller.caption_status()
            self.set_status(text, error=error)
        self._populate_names()

    def add_caption(self, speaker_name: str, text: str, *, partial: bool = False) -> None:
        if not text:
            return
        stamp = "" if partial else "\u2022 "
        safe_name = html.escape(speaker_name)
        safe_text = html.escape(text)
        self.log.append(f"{stamp}<b>{safe_name}:</b> {safe_text}" + (" \u2026" if partial else ""))
        self.log.moveCursor(QTextCursor.MoveOperation.End)

    def notify_event(self, event: dict) -> None:
        kind = event.get("kind")
        if kind == "caption":
            if event.get("speaker") not in (None, "you"):
                self._populate_names()
            self.add_caption(self.controller.caption_speaker_name(event.get("speaker") or "voice-0"), event.get("text") or "")
        elif kind == "partial":
            self.add_caption(
                self.controller.caption_speaker_name(event.get("speaker") or "you"),
                event.get("text") or "",
                partial=True,
            )
        elif kind in ("status", "error", "listening"):
            self.refresh_status()
        elif kind == "error":
            self.refresh_status()
