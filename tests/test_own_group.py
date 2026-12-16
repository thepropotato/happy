"""Happy's own WhatsApp group is deleted once, when WhatsApp is connected, and never one other people are in."""

import types

import pytest

from happy import config
from happy.integrations import whatsapp


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text('[whatsapp]\nown_chat_id = "1@g.us"\n', encoding="utf-8")
    real = config.Config
    monkeypatch.setattr(config, "Config", lambda: real(path))
    return lambda: real(path)


def ended(monkeypatch, settings, states, replies):
    asked, rests = [], []
    states, replies = iter(states), iter(replies)
    monkeypatch.setattr(whatsapp, "status", lambda: next(states))
    monkeypatch.setattr(whatsapp, "headers", dict)
    monkeypatch.setattr(whatsapp.httpx, "post", lambda url, json, **_: asked.append((url.rsplit("/", 1)[1], json)) or types.SimpleNamespace(json=lambda: next(replies)))
    whatsapp.end_own_group(settings(), rest=rests.append)
    return asked, rests


def test_it_waits_for_whatsapp_then_deletes_the_group_and_forgets_it(monkeypatch, settings):
    up = {"connected": True}
    asked, rests = ended(monkeypatch, settings, [None, {"connected": False}, up, up], [{"error": "busy"}, {"success": True}])
    assert asked == [("delete-group", {"group": "1@g.us"})] * 2 and len(rests) == 3
    assert settings().get("whatsapp.own_chat_id") == ""


def test_a_group_with_other_people_is_left_and_not_tried_again(monkeypatch, settings):
    asked, _ = ended(monkeypatch, settings, [{"connected": True}], [{"error": "other people are in this group", "shared": True}])
    assert len(asked) == 1 and not settings().get("whatsapp.own_chat_id")
