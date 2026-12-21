"""One-click environment/state report for the overlay.

Run `diagnose.bat` (or `.venv\\Scripts\\python.exe diagnose.py`) and it writes
`diagnose.txt` next to this file. It never starts the overlay and never changes
settings; it only reports.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import traceback
from ctypes import wintypes
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
OUT = APP_DIR / "diagnose.txt"
WINDOW_TITLE = "Spotify Lyrics Overlay"

_lines: list[str] = []


def say(message: str = "") -> None:
    _lines.append(str(message))


def section(name: str) -> None:
    say("")
    say(f"=== {name} ===")


def attempt(label: str, func) -> None:
    try:
        say(f"{label}: {func()}")
    except Exception:
        say(f"{label}: ERROR")
        say(traceback.format_exc().rstrip())


# -- window enumeration ----------------------------------------------------


def overlay_windows() -> list[str]:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[str] = []

    prototype = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    def callback(hwnd, _lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if buffer.value != WINDOW_TITLE:
            return True
        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        ex = user32.GetWindowLongPtrW(hwnd, -20)
        found.append(
            f"hwnd={hwnd} visible={bool(user32.IsWindowVisible(hwnd))} "
            f"rect=({rect.left},{rect.top})-({rect.right},{rect.bottom}) "
            f"exstyle=0x{int(ex) & 0xFFFFFFFF:08X}"
        )
        return True

    user32.EnumWindows(prototype(callback), 0)
    return found or ["(no window titled 'Spotify Lyrics Overlay')"]


# -- media session ---------------------------------------------------------


def media_sessions() -> list[str]:
    import winrt.runtime as wr
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as Manager,
    )

    wr.init_apartment(wr.ApartmentType.MULTI_THREADED)
    manager = Manager.request_async().get()
    rows: list[str] = []
    for session in manager.get_sessions():
        app_id = session.source_app_user_model_id or "?"
        info = session.get_playback_info()
        status = int(info.playback_status) if info is not None else "?"
        title = artist = "?"
        try:
            props = session.try_get_media_properties_async().get()
            if props is not None:
                title = props.title or ""
                artist = props.artist or props.album_artist or ""
        except Exception:
            pass
        rows.append(f"{app_id} | status={status} | {title} - {artist}")
    return rows or ["(no media sessions)"]


def main() -> int:
    say(f"report written by diagnose.py")
    section("python")
    say(f"version: {sys.version}")
    say(f"executable: {sys.executable}")
    say(f"frozen: {getattr(sys, 'frozen', False)}")
    say(f"app dir: {APP_DIR}")

    section("files")
    for path in sorted(APP_DIR.iterdir()):
        if path.is_file():
            say(f"{path.name}  ({path.stat().st_size} bytes)")
    venv_python = APP_DIR / ".venv" / "Scripts" / "python.exe"
    say(f"venv python exists: {venv_python.exists()}")

    section("syntax check")
    import py_compile

    for path in sorted(APP_DIR.glob("*.py")):
        try:
            py_compile.compile(str(path), doraise=True)
            say(f"{path.name}: OK")
        except Exception:
            say(f"{path.name}: FAIL")
            say(traceback.format_exc().rstrip())

    section("imports")
    for module in ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets",
                   "requests", "winrt.windows.media.control"):
        try:
            __import__(module)
            say(f"{module}: OK")
        except Exception as exc:
            say(f"{module}: FAIL - {exc}")

    section("settings.json")
    try:
        local = Path(__import__("os").environ.get("LOCALAPPDATA") or Path.home())
        settings_path = local / "SpotifyLyricsOverlay" / "settings.json"
        say(f"path: {settings_path}")
        say(settings_path.read_text(encoding="utf-8").strip() if settings_path.exists() else "(missing)")
    except Exception:
        say(traceback.format_exc().rstrip())

    section("media sessions")
    attempt("sessions", media_sessions)

    section("overlay window")
    attempt("windows", overlay_windows)

    section("processes")
    attempt(
        "tasklist",
        lambda: subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq pythonw.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip() or "(no pythonw.exe)",
    )
    attempt(
        "tasklist python",
        lambda: subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq python.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip() or "(no python.exe)",
    )

    for name in ("run.log", "error.log"):
        section(name)
        path = APP_DIR / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else "(missing)"
            say("\n".join(text.splitlines()[-60:]))
        except Exception:
            say(traceback.format_exc().rstrip())

    text = "\n".join(_lines) + "\n"
    try:
        OUT.write_text(text, encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"could not write {OUT}: {exc}", file=sys.stderr)
    print(text)
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
