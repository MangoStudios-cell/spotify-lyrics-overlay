from __future__ import annotations

import pytest

from music import TrackResult
from search_ui import SearchPlayDialog, track_line


class DummyController:
    def active_playback(self):
        return None

    def get_volume(self):
        return 0.8


def test_open_in_youtube_button_follows_selection(qapp, monkeypatch):
    import search_ui

    dialog = SearchPlayDialog(DummyController())
    try:
        dialog._set_buttons_enabled(True)
        assert dialog.youtube_button.text() == "Open in YouTube"
        assert not dialog.youtube_button.isEnabled()  # nothing selected yet

        track = TrackResult(
            source="deezer",
            id="1",
            title="Blinding Lights",
            artist="The Weeknd",
            page_url="https://www.deezer.com/track/1",
        )
        dialog._results = [track]
        dialog.list.clear()
        from PySide6.QtWidgets import QListWidgetItem

        dialog.list.addItem(QListWidgetItem(track_line(track)))
        dialog.list.setCurrentRow(0)
        dialog._update_buttons()
        assert dialog.youtube_button.isEnabled()

        opened: list[str] = []
        monkeypatch.setattr(search_ui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
        dialog._open_selected_youtube()
        assert opened == ["https://www.youtube.com/results?search_query=Blinding+Lights+The+Weeknd"]
    finally:
        dialog._sync_timer.stop()
        dialog.close()
        dialog.deleteLater()
        qapp.processEvents()
