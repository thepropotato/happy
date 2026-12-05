"""Uninstalling on a Mac: the program goes, the person's data stays unless asked, and nothing is deleted while Happy runs."""

import subprocess
import time

import pytest

from happy import uninstall

PERSONAL = ["config.toml", "secrets.toml", "history.db", "memory.md", "whatsapp/session.db"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / ".happy"
    for name in uninstall.PROGRAM + PERSONAL:
        made = folder / name
        made.parent.mkdir(parents=True, exist_ok=True)
        if "." in made.name:
            made.write_text("x")
        else:
            made.mkdir()
            (made / "inside").write_text("x")
    monkeypatch.setattr(uninstall.paths, "HOME", folder)
    return folder


def forget(everything):
    happy = subprocess.Popen(["sleep", "0.6"])
    uninstall.forget_later(everything, happy.pid)
    return happy


def settled(check, within=5.0):
    ends = time.time() + within
    while time.time() < ends:
        if check():
            return True
        time.sleep(0.1)
    return False


def test_nothing_is_deleted_until_happy_has_quit_and_then_only_the_program(home):
    happy = forget(everything=False)
    time.sleep(0.3)
    assert (home / "app").exists(), "deleted while Happy was still running"
    happy.wait()
    assert settled(lambda: not (home / "app").exists() and not (home / "models").exists())
    assert all((home / name).exists() for name in PERSONAL)


def test_asked_to_the_person_data_goes_too(home):
    forget(everything=True).wait()
    assert settled(lambda: not home.exists())


def test_uninstalling_removes_the_login_item(home, monkeypatch):
    from happy.system import macos
    from happy import updates

    removed = []
    monkeypatch.setattr(macos, "start_at_login", lambda on, command, folder: removed.append(on))
    monkeypatch.setattr(updates, "app_bundle", lambda: None)
    monkeypatch.setattr(uninstall, "forget_later", lambda everything: None)
    assert uninstall.uninstall() == ""
    assert removed == [False]
