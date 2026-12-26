"""When WhatsApp no longer accepts the bridge's neonize, Happy moves to a newer one that it accepts, or keeps what he has."""

import json
import threading
import time

import pytest

from happy.integrations import whatsapp


class Done(Exception):
    pass


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway Happy with neonize 1.0 installed and a linked phone, whose bridge only pretends to run."""
    envs = tmp_path / "envs"
    monkeypatch.setattr(whatsapp, "ENVS", envs)
    monkeypatch.setattr(whatsapp, "ENV", envs / "whatsapp")
    monkeypatch.setattr(whatsapp, "NEWER", envs / "whatsapp-newer.json")
    monkeypatch.setattr(whatsapp, "DATA", tmp_path / "whatsapp")
    monkeypatch.setattr(whatsapp, "running_bridge", lambda: None)
    monkeypatch.setattr(whatsapp, "stop_bridge", lambda: None)
    monkeypatch.setattr(whatsapp, "listening", lambda: False)
    monkeypatch.setattr(whatsapp, "start_bridge", lambda: True)
    environment(envs / "whatsapp", "1.0")
    (tmp_path / "whatsapp" / "default").mkdir(parents=True)
    (tmp_path / "whatsapp" / "default" / "session.db").write_text("linked")
    return tmp_path


def environment(env, version):
    exe = env / ("Scripts/python.exe" if whatsapp.sys.platform == "win32" else "bin/python")
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    (env / "lib" / "site-packages" / f"neonize-{version}.dist-info").mkdir(parents=True)


def offered(monkeypatch, *versions):
    """What each try installs, in order: a version, or None when nothing fits."""
    left = list(versions)

    def fetch(env, lines):
        version = left.pop(0)
        if version:
            environment(env, version)
        return bool(version)

    monkeypatch.setattr(whatsapp, "fetch", fetch)


def test_it_moves_to_a_version_whatsapp_accepts(home, monkeypatch):
    offered(monkeypatch, "2.0")
    monkeypatch.setattr(whatsapp, "accepted", lambda env: True)
    monkeypatch.setattr(whatsapp, "connects", lambda linked: True)
    assert whatsapp.update(linked=True) == "2.0"
    assert whatsapp.version_in(whatsapp.newer()) == "2.0"
    assert whatsapp.installed()


def test_other_packages_give_way_only_when_the_shipped_ones_do_not_do(home, monkeypatch):
    offered(monkeypatch, None, "3.0")
    monkeypatch.setattr(whatsapp, "accepted", lambda env: True)
    monkeypatch.setattr(whatsapp, "connects", lambda linked: True)
    assert whatsapp.update(linked=True) == "3.0"


def test_a_version_whatsapp_refuses_is_never_used(home, monkeypatch):
    offered(monkeypatch, "2.0", "3.0")
    monkeypatch.setattr(whatsapp, "accepted", lambda env: False)
    monkeypatch.setattr(whatsapp, "switch", lambda env, linked: pytest.fail("switched to it"))
    assert whatsapp.update(linked=True) == ""
    assert not list(whatsapp.ENVS.glob("whatsapp-newer-*"))


def test_the_session_and_version_come_back_when_the_phone_does_not_connect(home, monkeypatch):
    offered(monkeypatch, "2.0", None)
    session = home / "whatsapp" / "default" / "session.db"
    monkeypatch.setattr(whatsapp, "accepted", lambda env: True)
    monkeypatch.setattr(whatsapp, "connects", lambda linked: session.write_text("changed") and False)
    assert whatsapp.update(linked=True) == ""
    assert session.read_text() == "linked"
    assert whatsapp.newer() is None
    assert whatsapp.python() == whatsapp.python_in(whatsapp.ENV)


def test_with_no_code_to_link_only_a_refused_version_is_replaced(home, monkeypatch):
    offered(monkeypatch, "2.0")
    monkeypatch.setattr(whatsapp, "accepted", lambda env: True)
    assert whatsapp.update_to_link() == ""
    monkeypatch.setattr(whatsapp, "accepted", lambda env: whatsapp.version_in(env) != "1.0")
    assert whatsapp.update_to_link() == "2.0"


def test_a_happy_with_other_requirements_uses_its_own(home):
    environment(whatsapp.ENVS / "whatsapp-newer-1", "2.0")
    whatsapp.NEWER.write_text(json.dumps({"env": "whatsapp-newer-1", "for": "another Happy"}))
    assert whatsapp.newer() is None
    whatsapp.tidy()
    assert not (whatsapp.ENVS / "whatsapp-newer-1").exists()


def watched(monkeypatch, states, results):
    """What the person is told while the bridge goes through these states and each update comes to these results."""
    told, states, results = [], iter(states), iter(results)

    def status():
        try:
            return next(states)
        except StopIteration:
            raise Done from None

    monkeypatch.setattr(whatsapp, "status", status)
    monkeypatch.setattr(whatsapp, "update", lambda linked: next(results))
    with pytest.raises(Done):
        whatsapp.keep_accepted(told.append, rest=lambda seconds: None)
    return told


OUT = {"linked": True, "connected": False, "problem": "outdated"}


def test_a_bridge_that_is_only_offline_is_left_alone(monkeypatch):
    assert watched(monkeypatch, [{"linked": True, "connected": False, "problem": "network"}, None], []) == []


def test_the_person_is_told_once_while_there_is_none_and_again_when_it_is_back(monkeypatch):
    told = watched(monkeypatch, [OUT, OUT, OUT], ["", "", "2.0"])
    assert len(told) == 2
    assert "no newer one" in told[0] and "connected again" in told[1]


def test_two_starts_at_once_make_one_bridge(monkeypatch):
    up, made = [], []

    def spawn(*args, **kwargs):
        made.append(1)
        time.sleep(0.1)
        up.append(1)
        return type("Bridge", (), {"poll": lambda self: None})()

    monkeypatch.setattr("happy.updates.current", lambda: "1")
    monkeypatch.setattr(whatsapp, "bridge", None)
    monkeypatch.setattr(whatsapp, "listening", lambda: bool(up))
    monkeypatch.setattr(whatsapp, "running_bridge", lambda: {"pid": 1, "version": "1"})
    monkeypatch.setattr(whatsapp, "python", lambda: "python")
    monkeypatch.setattr(whatsapp.subprocess, "Popen", spawn)
    monkeypatch.setattr(whatsapp.atexit, "register", lambda call: None)
    answers = []
    both = [threading.Thread(target=lambda: answers.append(whatsapp.start_bridge())) for _ in range(2)]
    for each in both:
        each.start()
    for each in both:
        each.join()
    assert answers == [True, True] and len(made) == 1
