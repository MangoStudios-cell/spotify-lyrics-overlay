"""Preferences window: every v1.3 look, lyric, playback and captions setting.

All controls apply live through ``on_change(key, value)`` on the controller
(which saves settings + repaints the overlay), so the widget behind the dialog
is a real live preview of every tweak.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from call_captions import MODEL_CHOICES, list_microphones
from overlay import ACCENTS, ANIMATIONS, LAYERS, SHAPES, THEMES
from presets import ARTWORK_MODES, BG_FITS
from settings import LOCAL_LYRICS_DIR, PICTURES_DIR
from translate import LANGUAGES
from version import APP_VERSION

ARTWORK_LABELS = {
    "off": "Off",
    "card": "Album art tile (card + header)",
    "header": "Small header icon",
    "background": "Album art as background",
}
FIT_LABELS = {"cover": "Cover (zoom + crop)", "contain": "Contain (letterbox)", "stretch": "Stretch"}
ANIMATION_LABELS = {
    "karaoke": "Karaoke fill + line transition",
    "fade": "Cross-fade",
    "signature": "Signature slide",
    "slide": "Slide",
    "none": "Instant (no transition)",
}


def _slider(low: int, high: int, value: int, step: int = 1) -> QSlider:
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(low, high)
    slider.setSingleStep(step)
    slider.setPageStep(step)
    slider.setValue(int(value))
    return slider


def _combo(items: list[tuple[str, str]], current: str) -> QComboBox:
    box = QComboBox()
    for label, value in items:
        box.addItem(label, value)
    index = box.findData(current)
    box.setCurrentIndex(index if index >= 0 else 0)
    return box


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("note")
    return label


class PreferencesDialog(QDialog):
    def __init__(self, settings: dict, on_change, on_action, *, app_context: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Spotify Lyrics Overlay \u2014 Preferences (v{APP_VERSION})")
        self.setMinimumSize(640, 560)
        self.settings = settings
        self._on_change = on_change
        self._on_action = on_action
        self._ctx = app_context or {}
        self._loading = True
        self._build()
        self._loading = False
        self.setStyleSheet(
            "QDialog { background: #14161c; color: #e9edf5; }"
            "QWidget { color: #e9edf5; }"
            "QGroupBox { border: 1px solid #2a2e3a; border-radius: 8px; margin-top: 10px; padding: 10px 8px 8px 8px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #9fb4d8; }"
            "QTabWidget::pane { border: 1px solid #2a2e3a; border-radius: 8px; }"
            "QTabBar::tab { background: #1c2029; padding: 7px 14px; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }"
            "QTabBar::tab:selected { background: #2c3448; }"
            "QComboBox, QLineEdit, QSpinBox { background: #1c2029; border: 1px solid #303647; border-radius: 5px; padding: 4px 6px; }"
            "QPushButton { background: #262c3b; border: 1px solid #39415a; border-radius: 6px; padding: 6px 12px; }"
            "QPushButton:hover { background: #303850; }"
            "QLabel#note { color: #93a0b8; font-size: 11px; }"
            "QScrollArea { border: none; }"
        )

    # -- helpers -----------------------------------------------------------

    def _change(self, key: str, value) -> None:
        if self._loading:
            return
        self.settings[key] = value
        self._on_change(key, value)

    def _action(self, name: str, payload=None) -> None:
        self._on_action(name, payload)

    def refresh_context(self, app_context: dict | None = None) -> None:
        """Update live values (current app / offsets) without rebuilding tabs."""
        if app_context:
            self._ctx.update(app_context)
        label = getattr(self, "_app_label", None)
        if label is not None:
            app_name = str(self._ctx.get("app_label") or "No media app playing")
            app_offset = int(self._ctx.get("app_offset_ms") or 0)
            label.setText(f"{app_name}  ({app_offset:+d} ms)")
        spin = getattr(self, "_offset_spin", None)
        if spin is not None:
            value = int(self.settings.get("offset_ms") or 0)
            if spin.value() != value:
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)

    def _check(self, text: str, key: str) -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(bool(self.settings.get(key)))
        box.toggled.connect(lambda state, k=key: self._change(k, bool(state)))
        return box

    def _percent_row(self, low: int, high: int, value: float, fmt) -> tuple[QWidget, QSlider, QLabel]:
        slider = _slider(low, high, int(round(value)))
        label = QLabel(fmt(value))
        label.setMinimumWidth(52)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slider.valueChanged.connect(lambda v: label.setText(fmt(v)))
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(slider, 1)
        layout.addWidget(label)
        return row, slider, label

    def _scroll_tab(self, inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        return area

    def _reload(self, label: str, slot) -> QPushButton:
        button = QPushButton(label)
        button.clicked.connect(slot)
        return button

    # -- layout ------------------------------------------------------------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._scroll_tab(self._look_tab()), "Look")
        tabs.addTab(self._scroll_tab(self._background_tab()), "Background")
        tabs.addTab(self._scroll_tab(self._lyrics_tab()), "Lyrics")
        tabs.addTab(self._scroll_tab(self._playback_tab()), "Playback")
        tabs.addTab(self._scroll_tab(self._captions_tab()), "Call captions")
        outer.addWidget(tabs, 1)
        footer = QHBoxLayout()
        footer.addWidget(_note("Changes apply live to the overlay."))
        footer.addStretch(1)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        close.accepted.connect(self.accept)
        footer.addWidget(close)
        outer.addLayout(footer)

    def _look_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        s = self.settings

        base = QGroupBox("Shape, theme & colour")
        form = QFormLayout(base)
        shape = _combo([(info["label"], sid) for sid, info in SHAPES.items()], s.get("shape", "square"))
        shape.currentIndexChanged.connect(lambda _i, b=shape: self._change("shape", b.currentData()))
        form.addRow("Shape", shape)

        theme_items = [(info[0], tid) for tid, info in THEMES.items()]
        theme_items += [("Custom colour (pick in menu)", "custom"), ("Picture background", "picture")]
        theme = _combo(theme_items, s.get("theme", "midnight"))
        theme.currentIndexChanged.connect(lambda _i, b=theme: self._change("theme", b.currentData()))
        form.addRow("Theme", theme)

        accent_items = [(info[0], aid) for aid, info in ACCENTS.items()]
        accent = _combo(accent_items, s.get("accent", "sky"))
        accent.currentIndexChanged.connect(lambda _i, b=accent: self._change("accent", b.currentData()))
        form.addRow("Accent colour", accent)
        form.addRow("", self._check("Automatic accent from album art", "auto_accent"))

        anim_items = [(ANIMATION_LABELS.get(aid, aid), aid) for aid in ANIMATIONS]
        anim = _combo(anim_items, s.get("animation", "karaoke"))
        anim.currentIndexChanged.connect(lambda _i, b=anim: self._change("animation", b.currentData()))
        form.addRow("Line animation", anim)

        layer_items = [(label, lid) for lid, label in LAYERS.items()]
        layer = _combo(layer_items, s.get("layer", "topmost"))
        layer.currentIndexChanged.connect(lambda _i, b=layer: self._change("layer", b.currentData()))
        form.addRow("Window layer", layer)
        layout.addWidget(base)

        typo = QGroupBox("Typography")
        tform = QFormLayout(typo)
        families = ["Default (Inter / Arial)"] + sorted(
            f for f in QFontDatabase.families() if not f.startswith("@")
        )
        font = QComboBox()
        font.setEditable(True)
        font.addItems(families)
        current_family = str(s.get("font_family") or "")
        font.setCurrentText(current_family or families[0])
        font.currentTextChanged.connect(self._on_font)
        tform.addRow("Font", font)
        row, slider, label = self._percent_row(80, 140, float(s.get("text_scale") or 1.0) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("text_scale", v / 100.0))
        tform.addRow("Text size", row)
        row, slider, label = self._percent_row(85, 135, float(s.get("line_spacing") or 1.0) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("line_spacing", v / 100.0))
        tform.addRow("Line spacing", row)
        layout.addWidget(typo)

        fx = QGroupBox("Effects & content")
        fform = QFormLayout(fx)
        row, slider, label = self._percent_row(15, 95, float(s.get("bg_opacity") or 0.58) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("bg_opacity", v / 100.0))
        fform.addRow("Background opacity", row)
        fform.addRow(self._check("Glow text", "glow"))
        fform.addRow(self._check("Aurora background", "aurora"))
        fform.addRow(self._check("Show song info header", "show_title"))
        fform.addRow(self._check("Show progress bar", "show_progress"))
        fform.addRow(self._check("Audio-reactive glow & pulse (WASAPI loopback, optional)", "audio_reactive"))
        row, slider, label = self._percent_row(25, 300, float(s.get("audio_sensitivity") or 1.0) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("audio_sensitivity", v / 100.0))
        fform.addRow("Audio sensitivity", row)
        layout.addWidget(fx)

        art = QGroupBox("Album art")
        aform = QFormLayout(art)
        artwork = _combo([(ARTWORK_LABELS.get(mode, mode), mode) for mode in ARTWORK_MODES], s.get("artwork_mode", "off"))
        artwork.currentIndexChanged.connect(lambda _i, b=artwork: self._change("artwork_mode", b.currentData()))
        aform.addRow("Show album art", artwork)
        aform.addRow(_note("Album art comes from the playing app (Windows media session) or from built-in Search & Play."))
        layout.addWidget(art)

        presets = QGroupBox("Shareable look presets")
        pgrid = QGridLayout(presets)
        pgrid.addWidget(self._reload("Copy look code", lambda: self._action("look_copy")), 0, 0)
        pgrid.addWidget(self._reload("Import look code\u2026", lambda: self._action("look_import")), 0, 1)
        pgrid.addWidget(self._reload("Save look file\u2026", lambda: self._action("look_save")), 1, 0)
        pgrid.addWidget(self._reload("Load look file\u2026", lambda: self._action("look_load")), 1, 1)
        pgrid.addWidget(_note("Codes start with SLO1- and carry only the look (never position, offsets or folders)."), 2, 0, 1, 2)
        layout.addWidget(presets)
        layout.addStretch(1)
        return page

    def _on_font(self, text: str) -> None:
        family = "" if text.startswith("Default (") else text.strip()
        self._change("font_family", family)

    def _background_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        s = self.settings

        pic = QGroupBox("Picture background")
        grid = QGridLayout(pic)
        grid.addWidget(_note(
            "The overlay watches the picture folder: drop any PNG / JPG / WEBP / GIF / BMP into it and "
            "it becomes the background straight away."
        ), 0, 0, 1, 3)
        grid.addWidget(self._reload("Use picture folder\u2026", lambda: self._action("choose_picture")), 1, 0)
        grid.addWidget(self._reload("Open picture folder", lambda: self._action("open_picture_folder")), 1, 1)
        grid.addWidget(self._reload("Clear picture (Midnight)", lambda: self._action("clear_picture")), 1, 2)
        grid.addWidget(_note(f"Folder: {PICTURES_DIR}"), 2, 0, 1, 3)
        layout.addWidget(pic)

        polish = QGroupBox("Polish")
        form = QFormLayout(polish)
        fit = _combo([(FIT_LABELS.get(f, f), f) for f in BG_FITS], s.get("bg_fit", "cover"))
        fit.currentIndexChanged.connect(lambda _i, b=fit: self._change("bg_fit", b.currentData()))
        form.addRow("Fit", fit)
        row, slider, label = self._percent_row(0, 100, float(s.get("bg_focus_x") if s.get("bg_focus_x") is not None else 0.5) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("bg_focus_x", v / 100.0))
        form.addRow("Crop focus (horizontal)", row)
        row, slider, label = self._percent_row(0, 100, float(s.get("bg_focus_y") if s.get("bg_focus_y") is not None else 0.5) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("bg_focus_y", v / 100.0))
        form.addRow("Crop focus (vertical)", row)
        row, slider, label = self._percent_row(0, 16, float(s.get("bg_blur") or 0), lambda v: f"{v} px")
        slider.valueChanged.connect(lambda v: self._change("bg_blur", v))
        form.addRow("Blur", row)
        row, slider, label = self._percent_row(0, 75, float(s.get("bg_dim") or 0.0) * 100, lambda v: f"{v}%")
        slider.valueChanged.connect(lambda v: self._change("bg_dim", v / 100.0))
        form.addRow("Darken", row)
        slideshow = QSpinBox()
        slideshow.setRange(0, 3600)
        slideshow.setSingleStep(10)
        slideshow.setSuffix(" s")
        slideshow.setSpecialValueText("Off")
        slideshow.setValue(int(s.get("slideshow_seconds") or 0))
        slideshow.valueChanged.connect(lambda v: self._change("slideshow_seconds", int(v)))
        form.addRow("Picture slideshow", slideshow)
        form.addRow(_note("0 = slideshow off. Otherwise the overlay cycles through the images in your picture folder every N seconds."))
        form.addRow(_note("Blur, darken, fit and focus also apply to Album art as background and to the bundled meadow."))
        layout.addWidget(polish)
        layout.addStretch(1)
        return page

    def _lyrics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        s = self.settings

        timing = QGroupBox("Timing")
        form = QFormLayout(timing)
        offset = QSpinBox()
        offset.setRange(-5000, 5000)
        offset.setSingleStep(100)
        offset.setSuffix(" ms")
        offset.setValue(int(s.get("offset_ms") or 0))
        offset.valueChanged.connect(lambda v: self._change("offset_ms", int(v)))
        self._offset_spin = offset
        form.addRow("Global lyrics offset", offset)
        app_name = str(self._ctx.get("app_label") or "No media app playing")
        app_offset = int(self._ctx.get("app_offset_ms") or 0)
        self._app_label = QLabel(f"{app_name}  ({app_offset:+d} ms)")
        form.addRow("Current app", self._app_label)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self._reload("\u22120.1 s app", lambda: self._action("app_offset", -100)))
        rl.addWidget(self._reload("+0.1 s app", lambda: self._action("app_offset", 100)))
        rl.addWidget(self._reload("Reset app", lambda: self._action("app_offset", 0)))
        form.addRow("Per-app offset", row)
        buttons = QWidget()
        bl = QHBoxLayout(buttons)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self._reload("Tap-to-sync\u2026 (Ctrl+Shift+T)", lambda: self._action("tap_sync")))
        bl.addWidget(self._reload("Reset global", lambda: self._action("reset_offset")))
        form.addRow(buttons)
        layout.addWidget(timing)

        dual = QGroupBox("Dual-language lyrics")
        dform = QFormLayout(dual)
        lang_items = [("Off", "")] + [(f"{name} ({code})", code) for code, name in LANGUAGES.items()]
        lang = _combo(lang_items, str(s.get("translation_lang") or ""))
        lang.currentIndexChanged.connect(lambda _i, b=lang: self._change("translation_lang", b.currentData()))
        dform.addRow("Show translation in", lang)
        dform.addRow(_note(
            "The original lyric stays the current line; the translation appears tinted in the next-line slot "
            "and is cached per song (free MyMemory API, no account or key)."
        ))
        layout.addWidget(dual)

        local = QGroupBox("Local .lrc files & manual search")
        lgrid = QGridLayout(local)
        lgrid.addWidget(_note(
            "Drop synced .lrc files into the local lyrics folder. Name them \"Artist - Title.lrc\" or "
            "\"Title.lrc\"; they are used before LRCLIB is asked (works offline and for rare tracks). "
            "A track's own folder is searched too for local files from Search & Play."
        ), 0, 0, 1, 2)
        lgrid.addWidget(self._reload("Open local .lrc folder", lambda: self._action("open_local_lyrics")), 1, 0)
        lgrid.addWidget(self._reload("Find lyrics\u2026", lambda: self._action("find_lyrics")), 1, 1)
        lgrid.addWidget(self._reload("Reload lyrics", lambda: self._action("reload_lyrics")), 2, 0)
        lgrid.addWidget(self._reload("Clear saved manual pick", lambda: self._action("clear_override")), 2, 1)
        lgrid.addWidget(_note(f"Folder: {LOCAL_LYRICS_DIR}"), 3, 0, 1, 2)
        layout.addWidget(local)
        layout.addStretch(1)
        return page

    def _playback_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        s = self.settings

        media = QGroupBox("Media sources")
        form = QFormLayout(media)
        form.addRow(self._check("All media apps (Spotify, Apple Music, SoundCloud, browsers\u2026)", "any_media_app"))
        folder = QLineEdit(str(s.get("local_music_folder") or ""))
        folder.setPlaceholderText("Optional: add a folder of audio files to Search & Play")
        folder.editingFinished.connect(lambda: self._change("local_music_folder", folder.text().strip()))
        brow = QPushButton("Browse\u2026")
        brow.clicked.connect(lambda: self._action("choose_music_folder"))
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self._change("local_music_folder", ""))
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(folder, 1)
        rl.addWidget(brow)
        rl.addWidget(clear)
        form.addRow("Local music folder", row)
        form.addRow(self._reload("Open Search & Play\u2026", lambda: self._action("open_search")))
        form.addRow(_note(
            "Search & Play uses free, keyless, ad-free sources: full tracks from Audius (independent artists) "
            "plus official 30-second previews from Deezer and Apple iTunes, and your own audio files. "
            "No ads, no accounts, no downloads to pirate sites."
        ))
        layout.addWidget(media)

        app = QGroupBox("Windows & updates")
        aform = QFormLayout(app)
        aform.addRow(self._check("Start with Windows", "start_with_windows"))
        aform.addRow(self._check("Check for updates at startup", "update_check"))
        aform.addRow("Version", QLabel(f"v{APP_VERSION}"))
        aform.addRow(self._reload("Check for updates now\u2026", lambda: self._action("check_updates")))
        aform.addRow(_note("Updates download the same one-line installer and keep your settings, lyrics cache and pictures."))
        layout.addWidget(app)
        layout.addStretch(1)
        return page

    def _captions_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        s = self.settings

        box = QGroupBox("Call captions (\u201cDiscord presence\u201d)")
        form = QFormLayout(box)
        form.addRow(self._check("Show live captions for voice calls", "call_captions"))
        form.addRow(_note(
            "Hears the call through WASAPI loopback (your friends, even if your headphones are broken and you "
            "cannot hear them) and your microphone as \u201cYou\u201d. While captions are on, the overlay shows who is "
            "talking and what they said instead of song lyrics."
        ))
        model = _combo(list(MODEL_CHOICES), str(s.get("captions_model") or "tiny.en"))
        model.currentIndexChanged.connect(lambda _i, b=model: self._change("captions_model", b.currentData()))
        form.addRow("Speech model", model)
        mic = QComboBox()
        mic.addItem("Default microphone", "")
        for name in list_microphones():
            mic.addItem(name, name)
        index = mic.findData(str(s.get("captions_mic") or ""))
        mic.setCurrentIndex(index if index >= 0 else 0)
        mic.currentIndexChanged.connect(lambda _i, b=mic: self._change("captions_mic", b.currentData()))
        form.addRow("Your microphone (\u201cYou\u201d)", mic)
        form.addRow(_note(
            "The speech model downloads once (no account, no key, no ads) the first time captions start. "
            "Audio is processed in memory and never uploaded."
        ))
        form.addRow(self._reload("Open Call captions window\u2026", lambda: self._action("open_captions")))
        layout.addWidget(box)
        layout.addStretch(1)
        return page
