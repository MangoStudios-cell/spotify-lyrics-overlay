from __future__ import annotations

import queue
import threading
import time

import pytest

from lyrics import Lyrics
from music import TrackResult
from spotify import Playback


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeListener:
    instances: list["FakeListener"] = []

    def __init__(self, any_app=False):
        self.any_app = any_app
        self.started = False
        self.stopped = False
        self.commands = []
        self.any_changes = []
        self.thumb_calls = 0
        self._latest = None
        FakeListener.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def latest(self):
        return self._latest

    def set_any_app(self, value):
        self.any_changes.append(value)

    def command(self, value):
        self.commands.append(value)

    def fetch_thumbnail(self):
        self.thumb_calls += 1
        return None


class FakeClient:
    def __init__(self, *a, **k):
        self.calls = []

    def search(self, query, limit=12):
        self.calls.append(("search", query, limit))
        return []


class FakeWorker:
    def __init__(self, client):
        self.client = client
        self.started = False
        self.requests = []
        self.forgotten = []
        self.acked = []
        self.results: queue.Queue = queue.Queue()

    def start(self):
        self.started = True

    def request(self, playback):
        self.requests.append(playback.key)

    def forget(self, key):
        self.forgotten.append(key)

    def ack(self, key):
        self.acked.append(key)


class FakeHotkeys:
    instances: list["FakeHotkeys"] = []

    def __init__(self, app):
        self.registered = []
        self.transient = []
        self.unregistered = False
        self._next_id = 900

    def register(self, name, modifiers, vk, callback):
        self.registered.append((name, modifiers, vk, callback))
        FakeHotkeys.instances.append(self)
        return True

    def register_transient(self, modifiers, vk, callback):
        self._next_id += 1
        ident = self._next_id
        self.transient.append((ident, modifiers, vk, callback))
        release = lambda: None
        return release

    def unregister_all(self):
        self.unregistered = True


class FakePlayer:
    def __init__(self, app):
        self.track_changed = FakeSignal()
        self.error = FakeSignal()
        self.calls = []
        self._active = False
        self._playback = None
        self._volume = 0.8
        self._duration = 120.0
        self._current = None
        self._queue = []

    def is_active(self):
        return self._active

    def playback(self):
        return self._playback if self._current is not None else None

    def has_track(self):
        return self._current is not None

    @property
    def current(self):
        return self._current

    def play_track(self, track, queue=None, index=None):
        self.calls.append(("play_track", track.key))
        self._current = track
        self._queue = list(queue) if queue else [track]

    def toggle(self):
        self.calls.append("toggle")

    def stop(self):
        self.calls.append("stop")
        self._active = False
        self._current = None
        self._playback = None

    def next(self):
        self.calls.append("next")
        return True

    def previous(self):
        self.calls.append("previous")
        return True

    def seek(self, seconds):
        self.calls.append(("seek", seconds))

    def duration(self):
        return self._duration

    def volume(self):
        return self._volume

    def set_volume(self, value):
        self._volume = float(value)

    def shutdown(self):
        self.calls.append("shutdown")


class FakeTranslator:
    def __init__(self, *a, **k):
        self.requests = []

    def translate_lines(self, *a, **k):
        self.requests.append((a, k))
        return None


class FakeReactive:
    instances: list["FakeReactive"] = []

    def __init__(self):
        self.started = False
        self.stopped = False
        self.error = ""
        FakeReactive.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def snapshot(self):
        return (0.0, 0.0, 0.0)


class FakeCaptioner:
    instances: list["FakeCaptioner"] = []

    def __init__(self, model="tiny.en", mic=""):
        self.model = model
        self.mic = mic
        self.events: queue.Queue = queue.Queue()
        self.started = False
        self.stopped = False
        FakeCaptioner.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


@pytest.fixture()
def controller(qapp, data_dir, fake_settings, monkeypatch):
    import main as main_mod
    import settings as settings_store

    data = dict(settings_store.DEFAULTS)
    data["x"], data["y"] = 100, 100
    data["update_check"] = False
    for key, value in data.items():
        fake_settings[key] = value
    # Keep data directories inside tmp_path even when modules bound defaults at import.
    data_dir_attrs = {
        "DATA_DIR": data_dir,
        "SETTINGS_PATH": data_dir / "settings.json",
        "CACHE_DIR": data_dir / "lyrics-cache",
        "PICTURES_DIR": data_dir / "pictures",
        "LOCAL_LYRICS_DIR": data_dir / "lyrics",
        "ARTWORK_DIR": data_dir / "artwork",
        "TRANSLATION_DIR": data_dir / "translations",
        "LOOKS_DIR": data_dir / "looks",
        "MODELS_DIR": data_dir / "models",
        "OVERRIDES_DIR": data_dir / "lyric-overrides",
    }
    for name, value in data_dir_attrs.items():
        monkeypatch.setattr(settings_store, name, value, raising=False)

    FakeListener.instances.clear()
    FakeHotkeys.instances.clear()
    FakeReactive.instances.clear()
    FakeCaptioner.instances.clear()
    fake_captioner = lambda model="tiny.en", mic="": FakeCaptioner(model, mic)

    monkeypatch.setattr(main_mod, "SpotifyListener", FakeListener)
    monkeypatch.setattr(main_mod, "LyricsClient", FakeClient)
    monkeypatch.setattr(main_mod, "LyricsWorker", FakeWorker)
    monkeypatch.setattr(main_mod, "MusicPlayer", FakePlayer)
    monkeypatch.setattr(main_mod, "Translator", FakeTranslator)
    monkeypatch.setattr(main_mod, "AudioReactive", FakeReactive)
    monkeypatch.setattr(main_mod, "HotkeyManager", FakeHotkeys)
    monkeypatch.setattr(main_mod, "VoiceCaptioner", fake_captioner)
    monkeypatch.setattr(main_mod, "captions_runtime", lambda: (True, ""))
    monkeypatch.setattr(main_mod, "check_for_update", lambda *a, **k: None)

    ctl = main_mod.Controller(qapp, debug=False)
    yield ctl

    for timer_name in ("timer", "top_timer", "picture_timer", "tooltip_timer"):
        timer = getattr(ctl, timer_name, None)
        if timer is not None:
            timer.stop()
    try:
        ctl.overlay.hide()
        ctl.overlay.deleteLater()
    except Exception:
        pass
    try:
        ctl.tray.hide()
    except Exception:
        pass
    try:
        ctl.player.shutdown()
    except Exception:
        pass
    if ctl._call_captioner is not None:
        ctl._call_captioner.stop()
        ctl._call_captioner = None
    qapp.processEvents()


def _find_action(menu, text):
    for action in menu.actions():
        if action.text().split("\t")[0] == text:
            return action
    return None


def _tick_for(ctl, seconds: float = 0.0) -> None:
    ctl.tick()
    if seconds:
        time.sleep(seconds)


def _spotify_playback(title="Song", artist="Artist", position=12.0, playing=True, app_id="Spotify.exe"):
    return Playback(
        title=title,
        artist=artist,
        album="Album",
        duration=180.0,
        position=position,
        playing=playing,
        rate=1.0,
        sampled_at=time.monotonic(),
        key=f"{app_id}|{title}|{artist}",
        app_id=app_id,
    )


def test_controller_starts_subsystems(controller):
    assert controller.worker.started is True
    listener = FakeListener.instances[-1]
    assert listener.started is True
    assert listener.any_app is True
    assert controller.overlay.is_locked() is False
    names = [name for name, *_ in FakeHotkeys.instances[-1].registered]
    for expected in ("Ctrl+Shift+L", "Ctrl+Alt+L", "Ctrl+Alt+Space", "Ctrl+Shift+[", "Ctrl+Shift+]", "Ctrl+Shift+T", "Ctrl+Shift+Q"):
        assert expected in names


def test_tray_menu_has_categories_and_v13_items(controller):
    playback = _spotify_playback()
    FakeListener.instances[-1]._latest = playback
    controller._playing = True
    menu = controller._build_menu()
    texts = [a.text() for a in menu.actions()]
    for category in ("Playback", "Lock", "Design", "Lyrics", "App", "Quit"):
        assert any(t.startswith(category) for t in texts), category
    playback_menu = _find_action(menu, "Playback").menu()
    items = [a.text().split("\t")[0] for a in playback_menu.actions()]
    assert "Search & Play songs\u2026 (free, no ads)" in items
    assert "Stop built-in player" in items
    design = _find_action(menu, "Design").menu()
    design_items = [a.text().split("\t")[0] for a in design.actions()]
    for sub in (
        "Shape", "Theme", "Size", "Effects", "Layer", "Accent", "Album art",
        "Background polish", "Snap position", "Animation", "Background opacity",
        "Shareable look codes",
    ):
        assert sub in design_items, sub
    lyrics = _find_action(menu, "Lyrics").menu()
    lyric_items = [a.text().split("\t")[0] for a in lyrics.actions()]
    for label in (
        "Lyrics offset", "This app's offset", "Tap-to-sync\u2026",
        "Translation (dual language)", "Call captions (Discord presence)",
        "Reload lyrics", "Find lyrics\u2026 (manual search)",
        "Open local .lrc lyrics folder", "Clear saved lyric pick for this track",
    ):
        assert any(t.startswith(label) for t in lyric_items), label
    app_menu = _find_action(menu, "App").menu()
    app_items = [a.text().split("\t")[0] for a in app_menu.actions()]
    assert "Start with Windows" in app_items
    assert any(
        t.startswith("All media apps") or t.startswith("Only Spotify")
        for t in app_items
    ), app_items
    assert any(t.startswith("Check for updates") or t.startswith("Up to date") or t.startswith("Update available") for t in app_items)


def test_any_media_toggle_propagates(controller):
    listener = FakeListener.instances[-1]
    controller.set_any_app(False)
    assert controller.settings["any_media_app"] is False
    assert listener.any_changes == [False]
    controller.set_any_app(True)
    assert controller.settings["any_media_app"] is True
    assert listener.any_changes == [False, True]


def test_lock_toggle_and_unlock_hotkey(controller):
    overlay = controller.overlay
    assert overlay.is_locked() is False
    controller.toggle_lock()
    assert overlay.is_locked() is True
    controller.unlock_overlay()
    assert overlay.is_locked() is False
    assert overlay._vis_to == 1.0


def test_per_app_offsets_and_global_offset(controller):
    playback = _spotify_playback(app_id="Spotify.exe")
    FakeListener.instances[-1]._latest = playback
    controller.change_app_offset(300)
    assert controller._app_offset_ms("Spotify.exe") == 300
    assert controller._app_offset_ms("Other.exe") == 0
    assert controller._active_offset_seconds(playback) == pytest.approx(0.3)
    controller.change_app_offset(99999)
    assert controller._app_offset_ms("Spotify.exe") == 5000
    controller.reset_app_offset()
    assert controller._app_offset_ms("Spotify.exe") == 0
    controller.change_offset(200)
    assert controller.settings["offset_ms"] == 200
    assert controller._active_offset_seconds(playback) == pytest.approx(0.2)
    controller.reset_offset()
    assert controller.settings["offset_ms"] == 0


def test_apply_setting_updates_overlay_and_settings(controller):
    overlay = controller.overlay
    controller.apply_setting("font_family", "Segoe UI")
    assert overlay.font_family() == "Segoe UI"
    controller.apply_setting("text_scale", 1.2)
    assert overlay.text_scale() == pytest.approx(1.2)
    controller.apply_setting("line_spacing", 1.1)
    assert overlay.line_spacing() == pytest.approx(1.1)
    controller.apply_setting("bg_blur", 6)
    controller.apply_setting("bg_dim", 0.25)
    controller.apply_setting("bg_fit", "contain")
    controller.apply_setting("bg_focus_x", 0.2)
    controller.apply_setting("bg_focus_y", 0.8)
    assert overlay.background_polish() == {
        "blur": 6,
        "dim": pytest.approx(0.25),
        "fit": "contain",
        "focus_x": pytest.approx(0.2),
        "focus_y": pytest.approx(0.8),
    }
    controller.apply_setting("artwork_mode", "card")
    assert overlay._artwork_mode == "card"
    controller.apply_setting("auto_accent", True)
    assert overlay.auto_accent_enabled() is True
    controller.apply_setting("slideshow_seconds", 45)
    assert controller.settings["slideshow_seconds"] == 45
    controller.apply_setting("hide_fullscreen", True)
    assert controller.settings["hide_fullscreen"] is True

    controller.apply_setting("audio_reactive", True)
    reactive = controller._reactive
    assert isinstance(reactive, FakeReactive) and reactive.started is True
    controller.apply_setting("audio_sensitivity", 2.0)
    assert overlay._audio_sensitivity == pytest.approx(2.0)
    controller.apply_setting("audio_reactive", False)
    assert reactive.stopped is True and controller._reactive is None

    # Invalid values are rejected without changing state.
    controller.apply_setting("shape", "bogus")
    assert overlay.shape_id() == "square"
    controller.apply_setting("theme", "bogus")
    assert overlay.theme_id() == "midnight"
    controller.apply_setting("artwork_mode", "giant")
    assert overlay._artwork_mode == "card"
    controller.apply_setting("bg_fit", "tile")
    assert overlay.background_polish()["fit"] == "contain"


def test_tick_requests_lyrics_and_shows_current_line(controller):
    listener = FakeListener.instances[-1]
    listener._latest = _spotify_playback(position=12.0)
    controller.tick()
    worker = controller.worker
    assert worker.requests == [listener._latest.key]
    assert controller.overlay._track_title == "Song"
    lyrics = Lyrics([(5.0, "First line"), (11.0, "Second line"), (20.0, "Third line")])
    worker.results.put((listener._latest.key, lyrics))
    controller.tick()
    assert controller._lyrics is lyrics
    assert worker.acked == [listener._latest.key]
    assert controller.overlay._cur_text == "Second line"
    assert controller.overlay._next_text == "Third line"


def test_tick_switches_track_and_clears_old_lyrics(controller):
    listener = FakeListener.instances[-1]
    first = _spotify_playback(title="One", position=5.0)
    listener._latest = first
    controller.tick()
    controller.worker.results.put((first.key, Lyrics([(1.0, "Old lyric")])))
    controller.tick()
    assert controller.overlay._cur_text == "Old lyric"
    second = _spotify_playback(title="Two", position=1.0)
    listener._latest = second
    controller.tick()
    assert controller.worker.requests[-1] == second.key
    assert controller._lyrics is None
    assert controller.overlay._track_title == "Two"


def test_builtin_player_wins_over_smtc_while_active(controller):
    listener = FakeListener.instances[-1]
    smtc = _spotify_playback(title="Spotify song", position=3.0)
    listener._latest = smtc
    player = controller.player
    track = TrackResult(source="audius", id="a1", title="Built-in song", artist="Indie", duration=100.0)
    builtin = _spotify_playback(title="Built-in song", artist="Indie", position=10.0, app_id="builtin:SpotifyLyricsOverlay")
    player._active = True
    player._current = track
    player._playback = builtin
    assert controller.active_playback() is builtin
    assert controller.is_builtin_playing(builtin) is True
    player._active = False
    assert controller.active_playback() is smtc
    controller.play_track(track, queue=[track], index=0)
    assert player.calls[-1] == ("play_track", "audius:a1")
    assert controller.active_playback() is builtin  # recent-focus window keeps it visible


def test_call_captions_mode_takes_over_and_restores_lyrics(controller):
    listener = FakeListener.instances[-1]
    listener._latest = _spotify_playback(position=12.0)
    controller.tick()
    controller.worker.results.put((listener._latest.key, Lyrics([(5.0, "First line"), (11.0, "Second line")])))
    controller.tick()
    assert controller.overlay._cur_text == "Second line"

    controller.set_call_captions(True)
    captioner = controller._call_captioner
    assert isinstance(captioner, FakeCaptioner) and captioner.started is True
    assert captioner.model == "tiny.en"
    captioner.events.put({"kind": "status", "message": "loading speech model\u2026"})
    captioner.events.put({"kind": "listening"})
    controller.tick()
    assert controller.overlay._caption_mode is True
    assert "Call captions" in controller.overlay._cur_text and "listening" in controller.overlay._cur_text

    captioner.events.put({"kind": "caption", "id": 1, "stream": "others", "speaker": "voice-1", "text": "Hello everyone"})
    controller.tick()
    assert controller.overlay._caption_mode is True
    assert controller.overlay._cur_text == "Friend 1: Hello everyone"
    assert controller.caption_speakers() == ["voice-1"]

    controller.rename_caption_speaker("voice-1", "Alice")
    assert controller.caption_speaker_name("voice-1") == "Alice"
    assert controller.caption_speaker_name("you") == "You"
    captioner.events.put({"kind": "caption", "id": 2, "stream": "others", "speaker": "voice-1", "text": "Hi there"})
    captioner.events.put({"kind": "caption", "id": 3, "stream": "you", "speaker": "you", "text": "Hey Alice"})
    controller.tick()
    assert controller.overlay._cur_text == "You: Hey Alice"
    assert controller.overlay._next_text == "Alice: Hi there"
    assert controller.caption_status() == ("listening\u2026", False)

    # Partial captions (while a phrase is being spoken) update the live line;
    # an unidentified "others" voice falls back to the generic Friend label.
    captioner.events.put({"kind": "partial", "id": 4, "stream": "others", "speaker": "", "text": "and then we"})
    controller.tick()
    assert controller.overlay._cur_text == "Friend: and then we"
    assert controller.overlay._secondary_text() == "You: Hey Alice"

    controller.set_call_captions(False)
    assert captioner.stopped is True
    assert controller._call_captioner is None
    assert controller.overlay._caption_mode is False
    assert controller.caption_status() == ("Off", False)
    controller.tick()
    assert controller.overlay._cur_text == "Second line"


def test_call_captions_unavailable_placeholder(controller, monkeypatch):
    import main as main_mod

    monkeypatch.setattr(main_mod, "captions_runtime", lambda: (False, "Install faster-whisper and soundcard"))
    controller.settings["call_captions"] = True
    controller.tick()
    assert controller._call_captioner is None
    assert controller.overlay._caption_mode is True
    assert controller.overlay._cur_text == "Call captions unavailable"
    assert "faster-whisper" in controller.overlay._next_text
    controller.settings["call_captions"] = False
    controller.tick()
    assert controller.overlay._caption_mode is False


def test_call_captions_error_event_marks_failure(controller):
    controller.set_call_captions(True)
    captioner = controller._call_captioner
    captioner.events.put({"kind": "error", "message": "No microphone found."})
    controller.tick()
    assert controller.caption_status() == ("No microphone found.", True)
    assert controller._caption_failed is True
    assert controller.overlay._caption_mode is True
    assert controller.overlay._cur_text == "Call captions unavailable"
    assert "No microphone found." in controller.overlay._next_text


def test_rename_speaker_clears_default_and_handles_partial_input(controller):
    controller.rename_caption_speaker("you", "You")
    assert "you" not in (controller.settings.get("call_speaker_names") or {})
    controller.rename_caption_speaker("you", "  John   Doe ")
    assert controller.caption_speaker_name("you") == "John Doe"
    controller.rename_caption_speaker("you", "   ")
    assert controller.caption_speaker_name("you") == "You"
    assert controller.caption_speaker_name("voice-2") == "Friend 2"
    assert controller.caption_speaker_name("voice-0") == "Friend"


def test_translation_setting_enables_second_line_via_worker(controller, monkeypatch):
    import main as main_mod

    class _Translating:
        def __init__(self, *a, **k):
            self.calls = []

        def translate_lines(self, lines, target_lang, **kwargs):
            self.calls.append((list(lines), target_lang, kwargs))
            return [f"[{target_lang}] {line}" for line in lines]

    translator = _Translating()
    monkeypatch.setattr(controller, "_translator", translator)

    listener = FakeListener.instances[-1]
    listener._latest = _spotify_playback(position=12.0)
    controller.tick()
    controller.worker.results.put((listener._latest.key, Lyrics([(5.0, "First line"), (11.0, "Second line"), (20.0, "Third line")])))
    controller.tick()
    controller.set_translation_lang("es")
    assert controller.settings["translation_lang"] == "es"
    # Trigger translation scheduling on the next tick and let the worker thread
    # finish; tick() drains the queue and shows the translated second line.
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not controller.overlay.translation_active():
        controller.tick()
        time.sleep(0.02)
    assert translator.calls
    assert translator.calls[0][0] == ["First line", "Second line", "Third line"]
    assert translator.calls[0][1] == "es"
    assert controller.overlay.translation_active() is True
    assert controller.overlay._trans_cur == "[es] Second line"
    controller.set_translation_lang("")
    assert controller.overlay.translation_active() is False


def test_tray_menu_has_open_in_youtube(controller):
    playback = _spotify_playback()
    FakeListener.instances[-1]._latest = playback
    controller._playing = True
    menu = controller._build_menu()
    playback_menu = _find_action(menu, "Playback").menu()
    items = [a.text().split("\t")[0] for a in playback_menu.actions()]
    assert "Open now playing in YouTube (browser)" in items


def test_open_current_in_youtube_uses_active_browser_playback(controller, monkeypatch):
    import main as main_mod

    opened: list[str] = []

    def fake_open(url):
        opened.append(url.toString())
        return True

    monkeypatch.setattr(main_mod.QDesktopServices, "openUrl", fake_open)
    browser = _spotify_playback(title="Blender", artist="Laufey - Topic", app_id="MSEdge")
    FakeListener.instances[-1]._latest = browser
    controller.open_current_in_youtube()
    assert len(opened) == 1
    assert opened[0].startswith("https://www.youtube.com/results?search_query=")
    assert "Blender" in opened[0] and "Laufey" in opened[0]

    FakeListener.instances[-1]._latest = None
    controller.open_current_in_youtube()
    assert len(opened) == 1


def test_tick_follows_browser_session_with_shared_timer(controller):
    from overlay import FRAME_MS

    listener = FakeListener.instances[-1]
    browser = _spotify_playback(title="Blender", artist="Laufey - Topic", position=5.0, app_id="MSEdge")
    listener._latest = browser
    controller.tick()
    assert controller.worker.requests == [browser.key]
    lyrics = Lyrics([(1.0, "Line one"), (4.0, "Line two"), (12.0, "Line three")])
    controller.worker.results.put((browser.key, lyrics))
    controller.tick()
    overlay = controller.overlay
    assert overlay._cur_text == "Line two"
    overlay._vis_alpha = 1.0
    overlay._vis_start = None
    overlay._line_shown = 0.25
    overlay._line_progress = 0.5
    overlay._karaoke_last = time.monotonic()
    overlay._tick()
    assert overlay._timer.isActive() and overlay._timer.interval() == FRAME_MS
    assert controller._active_app_id() == "MSEdge"
    assert controller._app_label("MSEdge") == "MSEdge"
