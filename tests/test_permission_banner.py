"""The banner says what is true now: allow it, restart to use it, or nothing."""

from types import SimpleNamespace

from happy.ui import overlay


def banner(trusted_now, trusted_at_start, monkeypatch):
    monkeypatch.setattr(overlay.Face, "trusted", staticmethod(lambda: trusted_now))
    face = SimpleNamespace(keys=object(), keys_trusted=trusted_at_start, trusted=overlay.Face.trusted)
    return overlay.Face.amiss(face)


def test_not_allowed_asks_for_it(monkeypatch):
    assert banner(False, False, monkeypatch)["fix"] == "allow"


def test_allowed_after_the_talk_key_started_asks_for_a_restart_instead_of_staying_the_same(monkeypatch):
    shown = banner(True, False, monkeypatch)
    assert shown["fix"] == "restart" and "Restart" in shown["amiss"]


def test_allowed_from_the_start_shows_nothing(monkeypatch):
    assert banner(True, True, monkeypatch) == {"amiss": "", "fix": ""}
