from pathlib import Path
"""An installed Happy finds a newer release, refuses one that does not match its checksum, and installs only when quiet."""

import hashlib

import httpx
import pytest

from happy import updates


def test_versions_compare_by_number_not_by_text():
    assert updates.newer("1.0.10", "1.0.9")
    assert updates.newer("1.1.0", "1.0.0")
    assert not updates.newer("1.0.0", "1.0.0")
    assert not updates.newer("0.9.9", "1.0.0")
    assert updates.newer("v1.2.0".lstrip("v"), "1.1.9")


class Reply:
    def __init__(self, body):
        self.body = body
        self.text = body.decode() if isinstance(body, bytes) else body
        self.headers = {"content-length": str(len(body))}

    def raise_for_status(self):
        pass

    def iter_bytes(self, size):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def serve(monkeypatch, tmp_path, payload, published):
    monkeypatch.setattr(updates, "DOWNLOADS", tmp_path)
    monkeypatch.setattr(httpx, "get", lambda url, **_: Reply(f"{published}  {updates.ASSET}\n"))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **_: Reply(payload))
    return {"version": "9.9.9", "url": "https://example.invalid/file", "sums": "https://example.invalid/sums"}


def test_a_download_matching_its_checksum_is_kept(monkeypatch, tmp_path):
    payload = b"the new happy"
    release = serve(monkeypatch, tmp_path, payload, hashlib.sha256(payload).hexdigest())
    kept = updates.fetch(release)
    assert kept.read_bytes() == payload


def test_a_download_that_does_not_match_is_thrown_away(monkeypatch, tmp_path):
    release = serve(monkeypatch, tmp_path, b"something else", hashlib.sha256(b"the new happy").hexdigest())
    with pytest.raises(ValueError):
        updates.fetch(release)
    assert not list(tmp_path.iterdir())


def test_an_update_waits_until_happy_has_been_quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, "current", lambda: "1.0.0")
    monkeypatch.setattr(updates, "installed_at", lambda: tmp_path)
    monkeypatch.setattr(updates, "remember", lambda state: None)
    monkeypatch.setattr(updates, "recalled", lambda: {})
    monkeypatch.setattr(updates, "latest", lambda: {"version": "1.0.1"})
    monkeypatch.setattr(updates, "fetch", lambda release, progress: tmp_path / "Happy.dmg")
    installed = []
    monkeypatch.setattr(updates, "install", lambda path: installed.append(path) or True)
    quiet = iter([0, 30, 301])
    left = []
    keeper = updates.Keeper(quiet_for=lambda: next(quiet), quit=lambda: left.append(True))
    keeper.wake.wait = lambda seconds=None: False
    keeper.cycle()
    assert installed == [tmp_path / "Happy.dmg"]
    assert left == [True]


def test_with_updates_off_a_new_version_is_only_mentioned(monkeypatch, tmp_path):
    from happy.config import Config

    monkeypatch.setattr(updates, "current", lambda: "1.0.0")
    monkeypatch.setattr(updates, "installed_at", lambda: tmp_path)
    monkeypatch.setattr(updates, "recalled", lambda: {})
    monkeypatch.setattr(updates, "latest", lambda: {"version": "1.0.1"})
    monkeypatch.setattr(Config, "get", lambda self, key, default=None: False if key == "auto_update" else default)
    monkeypatch.setattr(updates, "fetch", lambda *_: pytest.fail("nothing is downloaded with updates off"))
    keeper = updates.Keeper(quiet_for=lambda: 10_000, quit=lambda: pytest.fail("nothing is installed with updates off"))
    keeper.cycle()
    assert keeper.state["state"] == "available"


def test_a_copy_run_from_source_never_replaces_itself(monkeypatch):
    monkeypatch.setattr(updates, "current", lambda: "1.0.0")
    monkeypatch.setattr(updates, "installed_at", lambda: None)
    monkeypatch.setattr(updates, "recalled", lambda: {})
    monkeypatch.setattr(updates, "latest", lambda: {"version": "1.0.1"})
    keeper = updates.Keeper(quiet_for=lambda: 10_000, quit=lambda: pytest.fail("a source copy never quits to update"))
    keeper.cycle()
    assert keeper.state["state"] == "available"
    assert "git pull" in keeper.state["text"]


def test_login_starts_happy_through_his_app_even_when_not_told_where_it_is(monkeypatch, tmp_path):
    """However Happy was started, the login item it writes opens the app, so macOS asks for permissions in Happy's name, and it
    goes when the app does."""
    from happy import updates

    app = tmp_path / "Applications/Happy.app"
    app.mkdir(parents=True)
    monkeypatch.setattr(updates.sys, "platform", "darwin")
    monkeypatch.delenv("HAPPY_BUNDLE", raising=False)
    monkeypatch.setattr(updates.Path, "home", lambda: tmp_path)
    command = updates.login_command()
    # /Applications IS LOOKED IN FIRST, SO ON A MAC WITH HAPPY INSTALLED THAT IS THE ONE FOUND.
    assert command[0] == "/bin/sh" and "open -a" in command[2] and "rm -f" in command[2]
    assert command[4].endswith("Happy.app") and Path(command[4]).is_dir()


def keeper_after(monkeypatch, tmp_path, state, installs):
    monkeypatch.setattr(updates.paths, "HOME", tmp_path)
    monkeypatch.setattr(updates, "current", lambda: "1.0.0")
    monkeypatch.setattr(updates, "latest", lambda: {"version": "1.1.0"})
    monkeypatch.setattr(updates, "installed_at", lambda: tmp_path)
    monkeypatch.setattr(updates, "fetch", lambda release, progress: tmp_path / "file")
    monkeypatch.setattr(updates, "install", lambda file: installs.append(file) or True)
    monkeypatch.setattr("happy.config.Config", lambda: {"auto_update": True})
    updates.remember(state)
    return updates.Keeper(quiet_for=lambda: 10_000, quit=lambda: None)


def test_an_update_that_did_not_take_says_so_and_is_tried_once_more(monkeypatch, tmp_path, caplog):
    installs = []
    keeper = keeper_after(monkeypatch, tmp_path, {"from": "1.0.0", "to": "1.1.0", "tries": 1}, installs)
    assert keeper.state["state"] == "failed" and "1.1.0" in keeper.state["text"] and caplog.records
    keeper.cycle()
    assert len(installs) == 1 and updates.recalled()["tries"] == 2


def test_an_update_that_keeps_failing_stops_quitting_happy_until_asked(monkeypatch, tmp_path):
    installs = []
    keeper = keeper_after(monkeypatch, tmp_path, {"from": "1.0.0", "to": "1.1.0", "tries": 2}, installs)
    keeper.cycle()
    assert not installs and keeper.state["state"] == "failed" and "website" in keeper.state["text"]
    keeper.check_now()
    keeper.cycle()
    assert len(installs) == 1


def test_the_windows_installer_is_started_with_a_hidden_console_never_detached(monkeypatch, tmp_path):
    for name, value in {"CREATE_NO_WINDOW": 0x08000000, "CREATE_NEW_PROCESS_GROUP": 0x200, "DETACHED_PROCESS": 8}.items():
        monkeypatch.setattr(updates.subprocess, name, value, raising=False)
    monkeypatch.setattr(updates.sys, "platform", "win32")
    started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda command, **how: started.append((command, how)))
    updates.install_windows(tmp_path / "O'Brien" / "setup.exe", tmp_path)
    (command, how), = started
    assert how["creationflags"] & 0x08000000 and not how["creationflags"] & 8
    script = command[-1]
    assert f"Wait-Process -Id {updates.os.getpid()}" in script and "O''Brien" in script
    assert script.index("Wait-Process") < script.index("Start-Process") < script.index("launch.ps1")
