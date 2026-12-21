"""Pytest fixtures shared by the overlay test-suite.

Everything here stays deterministic/offline: a temp data directory is
redirected into every settings module, the Qt platform is offscreen and the
live overlay's settings/logs are never touched.
"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Must be set before PySide6 is imported anywhere.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("SLO_TEST", "1")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    """Redirect every settings/data path at the temp dir (no live writes)."""
    import settings

    data = tmp_path / "data"
    data.mkdir()
    dirs = {
        "DATA_DIR": data,
        "SETTINGS_PATH": data / "settings.json",
        "CACHE_DIR": data / "lyrics-cache",
        "PICTURES_DIR": data / "pictures",
        "LOCAL_LYRICS_DIR": data / "lyrics",
        "ARTWORK_DIR": data / "artwork",
        "TRANSLATION_DIR": data / "translations",
        "LOOKS_DIR": data / "looks",
        "MODELS_DIR": data / "models",
        "OVERRIDES_DIR": data / "lyric-overrides",
    }
    for name, value in dirs.items():
        monkeypatch.setattr(settings, name, value, raising=False)
    return data


@pytest.fixture()
def fake_settings(data_dir, monkeypatch):
    """Make settings.load/save use an in-memory copy inside the temp dir."""
    import settings

    store: dict = {}

    def load() -> dict:
        if not store:
            store.update(copy.deepcopy(settings.DEFAULTS))
        return copy.deepcopy(store)

    def save(data: dict) -> None:
        store.clear()
        store.update(copy.deepcopy(data))

    monkeypatch.setattr(settings, "load", load)
    monkeypatch.setattr(settings, "save", save)
    return store


@pytest.fixture()
def write_json(tmp_path):
    def _write(name: str, payload, *, encoding: str = "utf-8", bom: bool = False) -> Path:
        path = tmp_path / name
        text = payload if isinstance(payload, str) else json.dumps(payload)
        path.write_text(text, encoding=("utf-8-sig" if bom else encoding))
        return path

    return _write
