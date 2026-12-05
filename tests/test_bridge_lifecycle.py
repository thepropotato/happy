"""A WhatsApp bridge is reused only when this version of Happy started it; one left behind by another is replaced."""

from types import SimpleNamespace

from happy.integrations import whatsapp


def started(monkeypatch, about, version="1.1.4"):
    calls = {"stopped": "never called", "spawned": False}
    monkeypatch.setattr("happy.updates.current", lambda: version)
    monkeypatch.setattr(whatsapp, "listening", lambda: True)
    monkeypatch.setattr(whatsapp, "running_bridge", lambda: about)
    monkeypatch.setattr(whatsapp, "stop_leftover", lambda found: calls.update(stopped=found) or False)
    monkeypatch.setattr(whatsapp, "python", lambda: None)
    whatsapp.start_bridge()
    return calls


def test_a_bridge_this_version_started_is_reused(monkeypatch):
    assert started(monkeypatch, {"pid": 10, "version": "1.1.4"})["stopped"] == "never called"


def test_a_bridge_from_another_version_is_stopped(monkeypatch):
    assert started(monkeypatch, {"pid": 10, "version": "1.1.2"})["stopped"] == {"pid": 10, "version": "1.1.2"}


def test_a_bridge_too_old_to_say_its_version_is_stopped(monkeypatch):
    assert started(monkeypatch, None)["stopped"] is None


def test_an_old_bridge_is_found_by_its_command(monkeypatch):
    monkeypatch.setattr(whatsapp, "processes", lambda: [(41, "/x/python -m whatsapp_server.bridge"), (42, "/x/python -m happy run")])
    assert whatsapp.leftover_bridges(None) == [41]
    assert whatsapp.leftover_bridges({"pid": 7, "version": "1.1.2"}) == [7]


def test_the_process_list_is_read_from_the_system():
    import os

    assert any(pid == os.getpid() for pid, _ in whatsapp.processes())
