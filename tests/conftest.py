import pytest


@pytest.fixture(autouse=True)
def throwaway_history(tmp_path, monkeypatch):
    """Every test gets its own history and secrets files, so nothing reaches the person's real ones."""
    from happy import history, paths

    monkeypatch.setattr(history, "FILE", tmp_path / "history.db")
    monkeypatch.setattr(paths, "SECRETS", tmp_path / "secrets.toml")


@pytest.fixture(autouse=True)
def nothing_shared(tmp_path, monkeypatch):
    """No test ever sends usage to PostHog or writes the person's own record of what was sent."""
    from happy import usage

    monkeypatch.setattr(usage, "LAST", tmp_path / "usage-last.json")
    monkeypatch.setattr(usage, "ID", tmp_path / "usage-id")
    monkeypatch.setattr(usage, "send", lambda body, timeout=5: None)


@pytest.fixture(autouse=True)
def no_running_bridge(monkeypatch):
    """No test asks the person's own WhatsApp bridge how far its sync has got or who a name is, or keeps whose messages another test showed."""
    from happy.integrations import whatsapp
    from happy.tools import whatsapp as tool

    monkeypatch.setattr(whatsapp, "sync", lambda: None)
    monkeypatch.setattr(tool, "recipients", lambda name: [])
    monkeypatch.setattr(tool, "lately", {})
