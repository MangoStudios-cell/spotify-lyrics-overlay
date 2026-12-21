"""Global hotkeys via RegisterHotKey + a Qt native event filter (no extra deps).

Hotkeys are registered against the GUI thread's message queue (hwnd = NULL), so
each key press arrives exactly once. Registering against a window handle makes
Qt deliver the same WM_HOTKEY twice, which would double-toggle actions.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK = {
    "L": 0x4C,
    "M": 0x4D,
    "Q": 0x51,
    "SPACE": 0x20,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "T": 0x54,
    "[": 0xDB,  # VK_OEM_4
    "]": 0xDD,  # VK_OEM_6
}

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint)
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.UnregisterHotKey.restype = wintypes.BOOL


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self) -> None:
        super().__init__()
        self.handlers: dict[int, object] = {}

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            if event_type == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    handler = self.handlers.get(int(msg.wParam))
                    if handler is not None:
                        handler()
        except Exception as exc:  # never break the event loop
            print(f"[hotkeys] {exc}")
        return False


class HotkeyManager:
    """Registers system-wide hotkeys on the current (GUI) thread."""

    def __init__(self, app) -> None:
        self._filter = _HotkeyFilter()
        app.installNativeEventFilter(self._filter)
        self._next_id = 1
        self._registered: list[int] = []
        self._transient: list[int] = []

    def register(self, name: str, modifiers: int, vk: int, callback) -> bool:
        hotkey_id = self._next_id
        self._next_id += 1
        if not _user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, vk):
            print(f"[hotkeys] {name} is unavailable (another app may own that shortcut)")
            return False
        self._filter.handlers[hotkey_id] = callback
        self._registered.append(hotkey_id)
        return True

    def register_transient(self, modifiers: int, vk: int, callback):
        """Register a temporary hotkey; returns a release callable or None."""
        hotkey_id = self._next_id
        self._next_id += 1
        if not _user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, vk):
            return None
        self._filter.handlers[hotkey_id] = callback
        self._transient.append(hotkey_id)

        def release() -> None:
            self._filter.handlers.pop(hotkey_id, None)
            try:
                self._transient.remove(hotkey_id)
            except ValueError:
                pass
            _user32.UnregisterHotKey(None, hotkey_id)

        return release

    def unregister_all(self) -> None:
        for hotkey_id in self._registered + self._transient:
            _user32.UnregisterHotKey(None, hotkey_id)
        self._registered.clear()
        self._transient.clear()
        self._filter.handlers.clear()
