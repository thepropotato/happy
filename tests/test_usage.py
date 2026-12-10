"""Sharing starts only once Happy has said so, stops when turned off, and nothing sent can hold anyone's words or names."""

import json
import logging
import types
from pathlib import Path

from happy import config, usage

SECRET = "tell Mom the code is 4417 and send resume.pdf"
STEPS = [
    {"tool": "whatsapp_send", "label": "Message to Mom", "args": {"to": "Mom", "text": SECRET}, "result": "Sent to Mom", "ok": True},
    {"tool": "Gmail__search_threads", "label": "Searching Gmail", "args": {"query": "bank"}, "result": "2 threads", "ok": False},
]
LEAKS = ("Mom", "4417", "resume", "bank", "Gmail", "Sent to", "Priya", "919876543210", "priya@example.com", "/Users/someone")


def settings(share=None, told=True):
    values = {"share_usage": share, "usage_told": told}
    return types.SimpleNamespace(get=lambda key, default=None: values.get(key, default) if values.get(key) is not None else default)


def caught(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(usage, "LAST", tmp_path / "last.json")
    monkeypatch.setattr(usage, "ID", tmp_path / "id")
    monkeypatch.setattr(usage, "send", lambda body, timeout=5: sent.append(body))
    monkeypatch.setattr(usage.threading, "Thread", lambda target, args, **_: types.SimpleNamespace(start=lambda: target(*args)))
    return sent


def no_leak(sent):
    flat = json.dumps(sent)
    for leak in LEAKS:
        assert leak not in flat, leak


def turn(cfg):
    usage.turn(cfg, how="wake", path="model", steps=STEPS, seconds=3.24, failed=False, silent=True, model="gpt-oss:20b")


def test_sharing_is_on_by_default_but_only_once_happy_has_said_so(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    assert config.DEFAULTS["share_usage"] is True
    turn(settings(told=None))
    assert sent == []
    assert usage.to_tell(settings(told=None))
    turn(settings())
    assert len(sent) == 1


def test_sharing_turned_off_sends_nothing_and_is_never_announced(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    turn(settings(share=False))
    usage.event(settings(share=False), "app_started")
    assert sent == [] and not (tmp_path / "last.json").exists()
    assert not usage.to_tell(settings(share=False, told=None))


def test_a_shared_turn_holds_no_words_args_or_names(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    turn(settings())
    props = sent[0]["properties"]
    assert props["tools"] == ["whatsapp_send", "mcp"]
    assert props["topics"] == ["messages", "email"] and props["topic"] == "messages"
    assert (props["tool_count"], props["tools_failed"], props["seconds"], props["silent"]) == (2, 1, 3.2, True)
    assert props["model"] == "gpt" and props["$process_person_profile"] is False
    no_leak(sent)


def test_a_model_is_only_its_family():
    assert usage.model_family("Claude (sonnet)") == "claude"
    assert usage.model_family("priyas-private-finetune") == "other"


def test_anything_that_could_name_someone_is_dropped():
    assert usage.clean({"a": "ok", "b": "Venu’s AirPods", "c": "919876543210", "d": "x@y.com", "e": "https://a.b",
                        "f": "/Users/me/x", "g": "x" * 200, "h": ["fine", "నమస్తే"], "i": 3}) == {"a": "ok", "h": ["fine"], "i": 3}


def test_a_problem_is_sent_as_happys_own_wording_without_the_details(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    # THIS FILE STANDS IN FOR HAPPY'S OWN SOURCE.
    monkeypatch.setattr(usage, "PACKAGE", Path(__file__).resolve().parent)
    log = logging.getLogger("happy.test_usage")
    log.propagate = False
    reporter = usage.Reporter(lambda: settings())
    log.addHandler(reporter)
    try:
        # THE SAME PROBLEM AGAIN SOON AFTER IS NOT SENT TWICE.
        for name, number in (("Priya", "919876543210"), ("Mom", "1")):
            log.warning("could not message %s at %s", name, number)
        # AN F-STRING HAS THE DETAILS BAKED IN, SO ITS WORDING NEVER MATCHES THE SOURCE AND IS NOT SENT.
        log.warning(f"could not message {name}")
        try:
            raise ValueError(f"no chat with {name}")
        except ValueError:
            log.exception("sending failed")
    finally:
        log.removeHandler(reporter)
    messages = [body["properties"]["message"] for body in sent]
    assert messages == ["could not message %s at %s", "-", "sending failed"]
    crash = sent[2]["properties"]
    assert crash["exception"] == "ValueError"
    assert crash["at"].startswith("happy/test_usage.py:") and crash["frames"][0].startswith("happy/test_usage.py:")
    no_leak(sent)


def test_only_happys_own_loggers_are_reported(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    reporter = usage.Reporter(lambda: settings())
    reporter.handle(logging.LogRecord("httpx", logging.WARNING, __file__, 1, "Priya", (), None))
    assert sent == []


def test_feedback_the_person_gives_goes_even_with_sharing_off(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    usage.event(settings(share=False), "feedback", asked=True, rating="up")
    assert sent[0]["event"] == "feedback" and sent[0]["properties"]["rating"] == "up"


def test_the_id_is_random_and_kept(monkeypatch, tmp_path):
    caught(monkeypatch, tmp_path)
    first = usage.install_id()
    assert len(first) == 32 and usage.install_id() == first


def test_country_comes_from_the_region_setting_and_the_region_wins(monkeypatch):
    import subprocess

    monkeypatch.setattr(usage.sys, "platform", "darwin")
    for said, want in (("en_IN", "IN"), ("en_US@rg=inzzzz", "IN"), ("de", ""), ("en_419", "")):
        monkeypatch.setattr(subprocess, "run", lambda *a, said=said, **k: types.SimpleNamespace(stdout=said + "\n"))
        assert usage.country() == want


def test_a_time_zone_is_only_a_zone_name(monkeypatch):
    monkeypatch.setattr(usage.sys, "platform", "darwin")
    monkeypatch.setattr(usage.os.path, "islink", lambda path: True)
    for link, want in (("/var/db/timezone/zoneinfo/Asia/Kolkata", "Asia/Kolkata"),
                       ("/usr/share/zoneinfo.default/America/Argentina/Buenos_Aires", "America/Argentina/Buenos_Aires"),
                       ("/usr/share/zoneinfo/Etc/GMT+5", ""), ("/Users/someone/localtime", "")):
        monkeypatch.setattr(usage.os, "readlink", lambda path, link=link: link)
        assert usage.time_zone() == want


def test_every_event_says_where_without_the_address(monkeypatch, tmp_path):
    sent = caught(monkeypatch, tmp_path)
    monkeypatch.setattr(usage, "_place", {"country": "IN", "time_zone": "Asia/Kolkata"})
    usage.event(settings(), "app_active", turns=3)
    properties = sent[0]["properties"]
    assert (properties["country"], properties["time_zone"], properties["$geoip_disable"]) == ("IN", "Asia/Kolkata", True)
