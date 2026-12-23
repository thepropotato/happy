"""A tab is read as the person sees it, signed in; a page fetched from its address says it was read signed out."""

import types

from happy.system import Failed
from happy.tools import browser


def refuse_scripts(monkeypatch, words):
    def osascript(script):
        raise Failed("Executing JavaScript through AppleScript is turned off.")

    monkeypatch.setattr(browser.native, "osascript", osascript)
    fake = types.SimpleNamespace(window=lambda app: object(), page_words=lambda win: words)
    monkeypatch.setattr("happy.system.controls", fake)


def fetched(monkeypatch, body):
    monkeypatch.setattr(browser.httpx, "get", lambda *a, **k: types.SimpleNamespace(content=body))


def test_the_tab_in_front_is_read_off_the_screen_when_scripts_are_off(monkeypatch):
    refuse_scripts(monkeypatch, "From\nIncluded with Prime")
    fetched(monkeypatch, b"<p>Subscribe</p>")
    tab = {"window": 1, "tab": 2, "active": True, "url": "https://www.primevideo.com/detail/x"}
    assert browser.page_text("Google Chrome", tab) == "From\nIncluded with Prime"


def test_a_tab_behind_is_fetched_and_says_it_was_read_signed_out(monkeypatch):
    refuse_scripts(monkeypatch, "From\nIncluded with Prime")
    fetched(monkeypatch, b"<p>Subscribe</p>")
    tab = {"window": 1, "tab": 3, "active": False, "url": "https://www.primevideo.com/detail/x"}
    text = browser.page_text("Google Chrome", tab)
    assert text.startswith(browser.SIGNED_OUT) and text.endswith("Subscribe")
