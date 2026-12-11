"""Shortcuts on Windows, with the shared user32 the way pynput leaves it."""

import ctypes
import types

from happy.system import windows


def test_a_letter_shortcut_is_pressed_though_pynput_wants_a_character(monkeypatch):
    # PYNPUT SETS VkKeyScanW TO TAKE A WCHAR, AND CTRL+W ONCE FAILED WITH "UNICODE STRING EXPECTED INSTEAD OF INT".
    def scan(char):
        assert isinstance(char, (str, ctypes.c_wchar)), "unicode string expected instead of int instance"
        return ord(char if isinstance(char, str) else char.value.upper())

    taps = []
    user32 = types.SimpleNamespace(VkKeyScanW=scan, keybd_event=lambda code, scan_code, flags, extra: taps.append((code, flags)))
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=user32), raising=False)
    windows.press("ctrl+w")
    assert taps == [(0x11, 0), (ord("W"), 0), (ord("W"), 2), (0x11, 2)]
