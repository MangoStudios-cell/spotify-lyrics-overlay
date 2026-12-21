"""Visible self-test for the overlay environment.

Shows a red window for 6 seconds. If the red window appears, Qt and this
virtual environment can draw on screen, so any remaining problem is in the
overlay code itself. Prints Python/PySide6 versions and the Spotify media
session either way.
"""

from __future__ import annotations

import sys
import traceback


def check_imports() -> bool:
    print("Python:", sys.version.replace("\n", " "))
    print("Executable:", sys.executable)
    try:
        import PySide6

        print("PySide6:", PySide6.__version__)
    except Exception:
        print("PySide6 import FAILED:")
        traceback.print_exc()
        return False
    try:
        import requests

        print("requests:", requests.__version__)
    except Exception:
        print("requests import FAILED:")
        traceback.print_exc()
        return False
    try:
        import winrt.windows.media.control  # noqa: F401

        print("winrt media control: OK")
    except Exception:
        print("winrt media control import FAILED:")
        traceback.print_exc()
        return False
    return True


def check_media_session() -> None:
    try:
        import winrt.runtime as wr

        wr.init_apartment(wr.ApartmentType.MULTI_THREADED)
    except Exception:
        pass
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
        )

        manager = Manager.request_async().get()
        sessions = list(manager.get_sessions())
        if not sessions:
            print("media sessions: none (is Spotify open?)")
        for session in sessions:
            info = session.get_playback_info()
            status = int(info.playback_status) if info is not None else "?"
            title = artist = ""
            try:
                props = session.try_get_media_properties_async().get()
                if props is not None:
                    title = props.title or ""
                    artist = props.artist or ""
            except Exception:
                pass
            print(
                f"media session: {session.source_app_user_model_id} status={status} "
                f"{title} - {artist}"
            )
    except Exception as exc:
        print("media session check failed:", exc)


def show_test_window() -> None:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

    app = QApplication(sys.argv)
    window = QWidget()
    window.setWindowTitle("SELFTEST - Spotify Lyrics Overlay")
    window.setStyleSheet("background:#c0392b; color:white; font-family:'Segoe UI'; font-size:18px;")
    window.setGeometry(240, 240, 440, 170)
    layout = QVBoxLayout(window)
    label = QLabel("SELF-TEST OK\n\nThis red box should be visible for 6 seconds.")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    layout.addWidget(label)
    window.show()
    QTimer.singleShot(6000, app.quit)
    app.exec()
    print("SELF-TEST OK: the test window was shown")


def main() -> int:
    if not check_imports():
        return 1
    check_media_session()
    show_test_window()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
