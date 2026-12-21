from __future__ import annotations

import time

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage

import settings as settings_store
from overlay import (
    ACCENTS,
    AMBIENT_FRAME_MS,
    ANIMATIONS,
    FADE_FRAME_MS,
    FRAME_MS,
    SHAPES,
    THEMES,
    Overlay,
)


@pytest.fixture()
def overlay(qapp, fake_settings):
    data = dict(settings_store.DEFAULTS)
    data["x"], data["y"] = 100, 100
    ov = Overlay(data)
    ov.show()
    qapp.processEvents()
    # Skip the fade-in timer for deterministic offscreen rendering.
    ov._vis_alpha = 1.0
    ov._vis_start = None
    yield ov
    ov.hide()
    ov.deleteLater()
    qapp.processEvents()


def _render(ov: Overlay) -> QImage:
    img = QImage(ov.size(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    ov.render(img)
    return img


def _opaque_pixels(img: QImage) -> int:
    count = 0
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            if (img.pixel(x, y) >> 24) & 0xFF > 10:
                count += 1
    return count


def test_overlay_starts_with_default_properties(overlay):
    assert overlay.shape_id() == "square"
    assert overlay.theme_id() == "midnight"
    assert overlay.animation() == "karaoke"
    assert overlay.is_locked() is False
    assert overlay.font_family() == ""
    assert overlay.text_scale() == pytest.approx(1.0)
    assert overlay.line_spacing() == pytest.approx(1.0)
    assert overlay.background_polish() == {
        "blur": 0,
        "dim": 0.0,
        "fit": "cover",
        "focus_x": 0.5,
        "focus_y": 0.5,
    }


def test_render_square_and_bar_after_showing_lyrics(qapp, overlay):
    overlay.set_track("Title", "Artist")
    overlay.set_content("First line of the song", "Next line here")
    overlay.set_progress(0.4)
    img = _render(overlay)
    assert _opaque_pixels(img) > 200

    overlay.set_shape("bar")
    qapp.processEvents()
    overlay.set_content("Bar line of the song", "Another line")
    img = _render(overlay)
    assert _opaque_pixels(img) > 100


def test_all_themes_and_accents_render_without_error(qapp, overlay):
    overlay.set_content("Testing theme rendering", "Second line")
    for theme in THEMES:
        overlay.set_theme(theme)
        assert overlay.theme_id() == theme
        assert _opaque_pixels(_render(overlay)) > 100
    overlay.set_theme("custom", "#203040")
    assert overlay.theme_id() == "custom"
    assert overlay.custom_bg() == "#203040"
    assert _opaque_pixels(_render(overlay)) > 100
    for accent in ACCENTS:
        overlay.set_accent(accent)
        assert overlay.accent_id() == accent
    overlay.set_theme("unknown")
    # Unknown theme ids are ignored, previous valid one remains.
    assert overlay.theme_id() == "custom"


def test_theme_picture_with_custom_image_and_broken_path(qapp, overlay, tmp_path):
    img_path = tmp_path / "bg.png"
    img = QImage(80, 60, QImage.Format.Format_ARGB32)
    img.fill(QColor(200, 40, 90, 255))
    img.save(str(img_path))
    overlay.set_theme("picture", custom_image=str(img_path))
    assert overlay.theme_id() == "picture"
    overlay.set_content("Over a picture", "Next")
    assert _opaque_pixels(_render(overlay)) > 100
    overlay.set_picture(str(tmp_path / "missing.png"))
    # A missing picture still paints the card (fallback background) instead of crashing.
    assert _opaque_pixels(_render(overlay)) > 100


def test_translation_shown_and_cleared(overlay):
    overlay.set_content("Original line", "Upcoming line")
    overlay.set_translation("Translated line")
    assert overlay.translation_active() is True
    assert overlay._trans_cur == "Translated line"
    overlay.set_translation("Translated line")
    overlay.set_translation("")
    assert overlay.translation_active() is False


def test_artwork_mode_and_auto_accent(overlay):
    art = QImage(64, 64, QImage.Format.Format_ARGB32)
    art.fill(QColor(30, 70, 220))
    overlay.set_artwork_mode("card")
    overlay.set_artwork(art, "track-key")
    overlay.set_auto_accent(True)
    assert overlay.auto_accent_enabled() is True
    accent = overlay._accent()
    assert accent[2] > accent[0] and accent[2] > accent[1]
    # Disabled auto accent falls back to the chosen static accent.
    overlay.set_accent("amber")
    overlay.set_auto_accent(False)
    assert overlay._accent() == ACCENTS["amber"][1]
    overlay.set_artwork(None, "")
    assert overlay._artwork_origin is None
    # Invalid mode ignored.
    overlay.set_artwork_mode("giant")
    assert overlay._artwork_mode == "card"


def test_captions_override_then_clear_restores_lyrics(overlay):
    overlay.set_content("Lyric before captions", "Upcoming lyric")
    overlay.set_captions("You: hello there", "Alice: hi!")
    assert overlay._cur_text == "You: hello there"
    assert overlay._next_text == "Alice: hi!"
    assert overlay._caption_mode is True
    overlay.set_line_progress(0.5)  # ignored while captions are showing
    assert overlay._line_progress == 0.0
    # Clearing captions drops caption mode; next lyric content takes over.
    overlay.set_captions("")
    assert overlay._caption_mode is False
    overlay.set_content("Lyric after captions", "Next lyric")
    assert overlay._cur_text == "Lyric after captions"
    assert overlay._secondary_text() == "Next lyric"


def test_captions_with_both_fields_and_title(overlay):
    overlay.set_captions("Alice: something", "Bob: else", title="Call", artist="Discord")
    assert overlay._caption_mode is True
    assert overlay._track_title == "Call"
    assert overlay._track_artist == "Discord"
    overlay.set_captions("", "", "", "")
    assert overlay._caption_mode is False


def test_background_polish_clamps(overlay):
    overlay.set_background_polish(blur=99, dim=4.0, fit="contain", focus_x=-2, focus_y=3)
    polish = overlay.background_polish()
    assert polish == {"blur": 16, "dim": 0.75, "fit": "contain", "focus_x": 0.0, "focus_y": 1.0}
    overlay.set_background_polish(fit="tile", blur=-5)
    polish = overlay.background_polish()
    assert polish["fit"] == "contain" and polish["blur"] == 0


def test_typography_setters_clamp_and_cache(overlay):
    overlay.set_font_family("  Segoe   UI ")
    assert overlay.font_family() == "Segoe UI"
    overlay.set_text_scale(2.0)
    assert overlay.text_scale() == pytest.approx(1.4)
    overlay.set_text_scale(0.1)
    assert overlay.text_scale() == pytest.approx(0.8)
    overlay.set_text_scale(float("nan"))
    assert overlay.text_scale() == pytest.approx(1.0)
    overlay.set_line_spacing(5.0)
    assert overlay.line_spacing() == pytest.approx(1.35)
    overlay.set_line_spacing(2.0)
    assert overlay.line_spacing() == pytest.approx(1.35)


def test_animation_and_progress_setters(overlay):
    for name in ANIMATIONS:
        overlay.set_animation(name)
        assert overlay.animation() == name
    overlay.set_animation("nope")
    assert overlay.animation() == "off"
    overlay.set_progress(1.5)
    assert overlay._progress == pytest.approx(1.0)
    overlay.set_progress(-1.0)
    assert overlay._progress == pytest.approx(0.0)
    overlay.set_show_progress(False)
    overlay.set_show_title(False)
    assert overlay.show_progress_enabled() is False
    assert overlay.show_title_enabled() is False


def test_audio_reactive_levels_ignore_when_disabled(overlay):
    overlay.set_audio_level(0.8, 0.5, 0.9)
    assert overlay._audio_level == 0.0
    overlay.set_audio_reactive(True, sensitivity=2.0)
    overlay.set_audio_level(0.4, 0.3, 0.5)
    assert overlay._audio_level == pytest.approx(0.8)
    assert overlay._audio_bass == pytest.approx(0.6)
    assert overlay._audio_pulse == pytest.approx(0.5)
    overlay.set_audio_level(0.4, 0.3, 0.5)  # unchanged: cheap early out
    overlay.set_audio_reactive(False)
    assert overlay._audio_level == 0.0 and overlay._audio_bass == 0.0


def test_snap_to_corner_and_reset_position(overlay, qapp):
    moves = []
    overlay.moved.connect(lambda x, y: moves.append((x, y)))
    for corner in ("top-left", "top-right", "bottom-left", "bottom-right", "center"):
        overlay.snap_to_corner(corner)
        assert moves, corner
    overlay.snap_to_corner("diagonal")
    count = len(moves)
    overlay.snap_to_corner("diagonal")
    assert len(moves) == count
    overlay.reset_position()
    assert len(moves) == count + 1


def test_set_custom_size_clamps_and_switches_shape(overlay, qapp):
    overlay.set_custom_size(10, 10)
    (min_w, min_h), (max_w, max_h) = __import__("overlay").SIZE_RANGES["square"]
    assert (overlay.width(), overlay.height()) == (min_w, min_h)
    overlay.set_custom_size(99999, 99999)
    assert (overlay.width(), overlay.height()) == (max_w, max_h)
    # Square stays square even when only one side is large.
    overlay.set_custom_size(300, 500)
    assert overlay.width() == overlay.height() == 500
    overlay.set_shape("bar")
    assert overlay.shape_id() == "bar"
    (bar_min_w, bar_min_h), (bar_max_w, bar_max_h) = __import__("overlay").SIZE_RANGES["bar"]
    overlay.set_custom_size(1, 1)
    assert (overlay.width(), overlay.height()) == (bar_min_w, bar_min_h)
    overlay.set_shape("bogus")
    assert overlay.shape_id() == "bar"


def test_locked_toggle_and_visibility(overlay):
    events = []
    overlay.lock_changed.connect(events.append)
    overlay.set_locked(True)
    assert overlay.is_locked() is True and events == [True]
    overlay.set_locked(True)
    assert events == [True]
    assert overlay.toggle_locked() is False
    assert events == [True, False]
    overlay.set_visible(False)
    assert overlay._vis_to == 0.0
    overlay.set_visible(True)
    assert overlay._vis_to == 1.0


def test_set_track_and_placeholder_modes(overlay):
    overlay.set_track("Song", "Artist")
    assert overlay._track_title == "Song" and overlay._track_artist == "Artist"
    overlay.set_placeholder("Song", "Artist", "No lyrics found")
    assert overlay._placeholder_active is True
    img = _render(overlay)
    assert _opaque_pixels(img) > 100
    overlay.set_content("Real lyric", "Next")
    assert overlay._placeholder_active is False


def test_single_frame_timer_drives_aurora_and_karaoke(overlay):
    assert overlay._timer.timerType() == Qt.TimerType.PreciseTimer
    # There is no second repaint timer drifting against the frame timer.
    assert not hasattr(overlay, "_eq_timer")
    overlay.set_shape("bar")
    overlay.set_aurora(True)
    overlay.set_content("First line", "Second line", animate=False)
    overlay.set_playing(True)
    overlay.set_line_progress(0.4)
    overlay._tick()
    assert overlay._timer.isActive()
    assert overlay._timer.interval() == FRAME_MS

    phase = overlay._fx_phase
    overlay._fx_last_tick = time.monotonic() - 0.05
    overlay._tick()
    assert overlay._fx_phase > phase

    # Pausing freezes the aurora and lets the shared timer stop once settled.
    overlay.set_playing(False)
    overlay._tick()
    assert not overlay._timer.isActive()
    frozen = overlay._fx_phase
    overlay._fx_last_tick = time.monotonic() - 0.05
    overlay._tick()
    assert overlay._fx_phase == frozen


def test_aurora_alone_keeps_one_steady_timer(overlay):
    overlay.set_shape("bar")
    overlay.set_animation("fade")
    overlay.set_aurora(True)
    overlay.set_content("Line", "Next", animate=False)
    overlay.set_playing(True)
    overlay._tick()
    # Aurora drifts on the ambient tier of the same timer, never a second timer.
    assert overlay._timer.isActive() and overlay._timer.interval() == AMBIENT_FRAME_MS
    overlay.set_aurora(False)
    overlay._tick()
    assert not overlay._timer.isActive()


def test_fade_in_runs_faster_then_settles(overlay):
    overlay.set_shape("bar")
    overlay.set_aurora(True)
    overlay.set_playing(True)
    overlay._vis_alpha = 0.0
    overlay.set_visible(True)
    overlay._tick()
    assert overlay._timer.isActive() and overlay._timer.interval() == FADE_FRAME_MS
    overlay._vis_start = time.monotonic() - 1.0
    overlay._tick()
    assert overlay._vis_start is None and overlay._vis_alpha == pytest.approx(1.0)
    assert overlay._timer.interval() == AMBIENT_FRAME_MS
    overlay.set_playing(False)
    overlay._tick()
    assert not overlay._timer.isActive()


def test_elide_cache_reuses_and_invalidates(overlay):
    font = overlay._font(16, QFont.Weight.DemiBold)
    first = overlay._elide("A very long lyric line that will not fit", font, 60.0)
    assert first.endswith("\u2026") or first.endswith("...")
    assert len(overlay._elide_cache) == 1
    assert overlay._elide("A very long lyric line that will not fit", font, 60.0) == first
    assert len(overlay._elide_cache) == 1
    overlay.set_text_scale(1.2)
    assert overlay._elide_cache == {}
