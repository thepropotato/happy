"""The line to Happy's app on a phone: one code pairs one phone, what passes is sealed, an order is done once and only
while it is fresh, and the app is shown exactly what the panel is."""

import asyncio
import base64
import io
import json
import os
import time
import types

import numpy as np
import pytest
import soundfile as sf
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec

from happy import app, jobs
from happy.integrations import outbox, phone, push
from happy.ui import overlay


class Settings:
    def __init__(self):
        self.values = {"name": "Happy", "colour": "#658761"}

    def get(self, key, default=None):
        return self.values.get(key, default)


class Phone:
    """The app's side of the line, as website/app/line.js does it."""

    def __init__(self, line, ident="phone-one"):
        self.line, self.id, self.n = line, ident, 0

    def pair(self, pairing, **told):
        mine = ec.generate_private_key(ec.SECP256R1())
        self.key = phone.shared_key(mine, push.point(pairing.private.public_key()), pairing.secret)
        box = phone.seal(self.key, {"name": "iPhone", **told}, f"pair:{phone.room()}:{self.id}:p1")
        self.line.came({"from": self.id, "id": "p1", "pair": push.b64(push.point(mine.public_key())), "box": box})
        return self

    def says(self, ident=None, **order):
        self.n += 1
        ident = ident or f"order{self.n}"
        box = phone.seal(self.key, {"at": time.time() * 1000, **order}, f"up:{phone.room()}:{self.id}:{ident}")
        self.line.came({"from": self.id, "id": ident, "box": box})
        return ident

    def hears(self):
        """What has come for this phone since it last looked."""
        heard, parts = [], {}
        for text in self.line.out:
            word = json.loads(text)
            if word["to"] != self.id or "box" not in word:
                continue
            held = parts.setdefault(word["id"], {})
            held[word["part"]] = word["box"]
            if len(held) == word["of"]:
                heard.append(phone.unseal(self.key, "".join(held[n] for n in sorted(held)), f"down:{phone.room()}:{self.id}"))
        self.line.out.clear()
        return heard


@pytest.fixture
def line(monkeypatch):
    monkeypatch.setattr(phone.config, "Config", Settings)
    monkeypatch.setattr(phone, "computer_name", lambda: "MacBook")
    monkeypatch.setattr(phone, "RELAY", "wss://relay.example")
    made = phone.Line(lambda which, order: made.done.append((which, order)))
    made.done, made.out, made.socket = [], [], object()
    monkeypatch.setattr(made, "start", lambda: None)
    monkeypatch.setattr(made, "put", made.out.append)
    monkeypatch.setattr(made, "soon", lambda what, *args: what(*args))
    made.loop = types.SimpleNamespace(call_later=lambda seconds, what: types.SimpleNamespace(cancel=lambda: None))
    return made


def paired(line, ident="phone-one", **told):
    return Phone(line, ident).pair(line.open_pairing(), **told)


def waiting(line):
    found = []
    for each in (line.requests, line.looks):
        while not each.empty():
            found.append(each.get()[1])
    return found


def test_a_code_pairs_one_phone_and_is_then_spent(line):
    pairing = line.open_pairing()
    one = Phone(line).pair(pairing)
    assert [w["is"] for w in one.hears()] == ["paired"]
    assert phone.paired() and phone.phones()[0]["name"] == "iPhone"
    Phone(line, "phone-two").pair(pairing)
    assert [p["id"] for p in phone.phones()] == ["phone-one"]


def test_a_code_goes_stale_and_a_wrong_secret_opens_nothing(line):
    pairing = line.open_pairing()
    pairing.since -= phone.PAIRING_SECONDS + 1
    Phone(line).pair(pairing)
    assert not phone.paired()
    seen = types.SimpleNamespace(private=line.open_pairing().private, secret=os.urandom(16))
    Phone(line).pair(seen)
    assert not phone.paired() and line.pairing


def test_the_code_keeps_its_secret_out_of_what_the_website_is_sent(line):
    link = line.open_pairing().link()
    page, rest = link.split("#")
    assert page == phone.PAGE and "s=" in rest and "?" not in page


def test_the_relay_is_passed_nothing_it_can_read(line):
    one = paired(line)
    line.out.clear()
    line.send(one.id, {"is": "words", "words": [{"is": "piece", "text": "the wifi password"}]})
    assert "wifi" not in "".join(line.out) and set(json.loads(line.out[0])) == {"to", "id", "part", "of", "box"}
    with pytest.raises(InvalidTag):
        phone.unseal(one.key, json.loads(line.out[0])["box"], f"down:{phone.room()}:someone-else")


def test_a_request_is_done_once_however_often_it_arrives(line):
    one = paired(line)
    for _ in range(2):
        one.says("same-one", do="say", text="lock my screen")
    assert [o["text"] for o in waiting(line)] == ["lock my screen"]
    assert phone.known(["same-one", "never-came"]) == ["same-one"]


def test_an_old_request_is_not_done_and_the_app_is_told(line):
    one = paired(line)
    one.hears()
    ident = one.says(do="say", text="email Ravi", at=(time.time() - phone.FRESH_SECONDS - 120) * 1000)
    assert waiting(line) == [] and one.hears() == [{"is": "late", "id": ident}]


def test_a_phone_taken_off_can_ask_for_nothing_more(line):
    one = paired(line)
    line.forget(one.id)
    assert one.hears()[-1] == {"is": "forgotten"}
    one.says(do="say", text="open the door")
    assert waiting(line) == [] and not phone.paired()
    assert json.loads(line.out[-1]) == {"to": one.id, "unknown": True}


def test_a_long_word_travels_in_parts_both_ways(line):
    one = paired(line)
    one.hears()
    line.send(one.id, {"is": "file", "data": os.urandom(900_000).hex()})
    assert len(line.out) > 1 and one.hears()[0]["is"] == "file"
    box = phone.seal(one.key, {"do": "say", "text": "hello", "at": time.time() * 1000}, f"up:{phone.room()}:{one.id}:big")
    for n in (1, 0):
        line.came({"from": one.id, "id": "big", "part": n, "of": 2, "box": (box[:20], box[20:])[n]})
    assert [o["text"] for o in waiting(line)] == ["hello"]


def test_the_app_is_shown_what_the_panel_is_while_it_is_open(line):
    one = paired(line)
    one.hears()
    for word in ({"is": "message", "who": "you", "text": "hi"}, {"is": "level", "level": 0.4}, {"is": "piece", "text": "Hel"},
                 {"is": "piece", "text": "lo."}, {"is": "history", "to": "panel"}, {"is": "done"}):
        line.word(word)
    words = [each for word in one.hears() for each in word["words"]]
    assert words == [{"is": "message", "who": "you", "text": "hi"}, {"is": "piece", "text": "Hello."}, {"is": "done"}]
    one.says(do="away")
    line.word({"is": "done"})
    assert one.hears() == []


def test_an_app_opened_mid_answer_sees_the_turn_once_and_whole(line):
    one = paired(line)
    one.hears()
    old = {"at": time.time() - 60, "message": "earlier", "reply": "yes"}
    line.word({"is": "message", "who": "you", "text": "now"})
    line.word({"is": "piece", "text": "Work"})
    line.word({"is": "piece", "text": "ing"})
    one.hears()
    line.opened(one.id, [old, {"at": time.time() + 1, "message": "now", "reply": ""}], {"is": "ready"}, [])
    words = one.hears()[-1]["words"]
    assert [w for w in words if w["is"] == "history"] == [{"is": "history", "messages": [{"message": "earlier", "reply": "yes"}]}]
    assert {"is": "piece", "text": "Working"} in words


def sub(endpoint):
    key = ec.generate_private_key(ec.SECP256R1())
    return {"endpoint": endpoint, "p256dh": push.b64(push.point(key.public_key())), "auth": push.b64(b"0123456789abcdef"),
            "signer": push.b64(key.private_numbers().private_value.to_bytes(32, "big"))}


def test_only_a_phone_not_looking_is_notified_and_a_dead_address_is_dropped(line, monkeypatch):
    told, status = [], {"https://push.example/a": 201, "https://push.example/b": 410}
    monkeypatch.setattr(push, "post", lambda to, key, payload: told.append((to["endpoint"], payload)) or status[to["endpoint"]])
    one = paired(line, push=sub("https://push.example/a"))
    two = paired(line, "phone-two", push=sub("https://push.example/b"))
    assert line.answer("Done.") and told == []
    one.says(do="away")
    two.says(do="away")
    assert line.answer("Done.")
    assert told[0][1] == {"title": "Happy · MacBook", "body": "Done.", "room": phone.room()}
    assert [bool(p.get("push")) for p in phone.phones()] == [True, False]
    status["https://push.example/a"] = 503
    assert not line.answer("Done.")


def test_the_app_can_fetch_only_what_it_was_given(line, tmp_path):
    from happy.tools.files import send_to_phone

    one = paired(line)
    one.hears()
    (tmp_path / "plan.txt").write_text("the plan")
    (tmp_path / "secret.txt").write_text("no")
    assert "Sent plan.txt" in asyncio.run(send_to_phone(file=str(tmp_path / "plan.txt")))
    line.hand(one.id, str(tmp_path / "secret.txt"))
    line.hand(one.id, str(tmp_path / "plan.txt"))
    refused, sent = one.hears()
    assert "data" not in refused and sent["name"] == "plan.txt" and sent["data"]


def happy(line):
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), types.SimpleNamespace(announce=lambda text: None))
    one.phone, one.loop = line, types.SimpleNamespace(call_soon_threadsafe=lambda what, *args: what(*args))
    one.ready.set()
    one.begun = []
    one.begin = lambda text, how, shown=None, **more: one.begun.append((how, shown, text))
    return one


def test_what_the_app_asks_is_a_request_from_the_phone(line):
    one = happy(line)
    one.wrote({"id": "a", "phone": "phone-one", "text": "what's playing"})
    how, shown, text = one.begun[0]
    assert (how, shown) == ("phone", "what's playing") and "send_to_phone" in text
    assert one.corrected("what's playing now", "phone") == ("what's playing now", "phone")


def test_a_voice_note_from_the_app_is_heard_into_words(line):
    one = happy(line)
    one.listener = types.SimpleNamespace(stt=lambda samples: "what's the weather")
    made = io.BytesIO()
    sf.write(made, np.zeros(16000, np.float32), 16000, format="OGG", subtype="OPUS")
    one.wrote({"id": "a", "phone": "phone-one", "sound": made.getvalue()})
    assert one.begun[0][1] == "what's the weather" and one.asked["voice"]


def test_the_phone_is_reached_through_the_app_once_it_has_it(line, monkeypatch):
    assert not outbox.phone_ready()
    paired(line)
    assert outbox.phone_ready()
    monkeypatch.setattr(jobs, "origin", lambda: {"how": "phone"})
    assert outbox.asked_from() == outbox.PHONE


def test_a_turn_from_the_phone_reads_back_like_any_other():
    from happy import history

    history.finish(history.begin("what's playing", "phone"), "Nothing.", [], 1.0)
    row = overlay.past()[0]
    assert row["message"] == "what's playing" and row["reply"] == "Nothing." and row["at"]


# ── THE SCREEN, WATCHED FROM THE PHONE ──


class Unstarted:
    """A thread that waits to be run by hand, so a test can step through the pictures."""

    def __init__(self, target, **_):
        self.target = target

    def start(self):
        pass


@pytest.fixture
def screen(line, monkeypatch):
    shots = {"now": b"screen one", "taken": 0}

    def shot():
        shots["taken"] += 1
        if isinstance(shots["now"], Exception):
            raise shots["now"]
        return shots["now"]

    monkeypatch.setattr(phone, "screen_shot", shot)
    monkeypatch.setattr(phone, "frame", lambda data: (b"jpeg:" + data, 1100, 700))
    monkeypatch.setattr(phone.threading, "Thread", Unstarted)
    line.seen = []
    line.viewed = line.seen.append
    return shots


def run_for(line, monkeypatch, pictures, then=lambda: None):
    """Runs the sharing loop for so many pictures, then does then() and lets it stop."""
    count = {"n": 0}

    def sleep(_):
        count["n"] += 1
        if count["n"] == pictures:
            then()
            line.viewers.clear()

    monkeypatch.setattr(phone.time, "sleep", sleep)
    line.share()


def frames(one):
    return [w for w in one.hears() if w.get("is") == "screen"]


def test_the_screen_goes_to_the_phone_only_while_it_watches(line, screen, monkeypatch):
    one = paired(line)
    one.hears()
    one.says(do="watch")
    assert line.seen == [True] and line.sharing is not None
    run_for(line, monkeypatch, 1)
    sent = frames(one)
    assert len(sent) == 1 and base64.b64decode(sent[0]["data"]) == b"jpeg:screen one" and sent[0]["w"] == 1100
    assert line.seen == [True, False] and line.sharing is None
    assert waiting(line) == []


def test_a_still_screen_is_not_sent_again_until_it_is_due(line, screen, monkeypatch):
    one = paired(line)
    one.hears()
    one.says(do="watch")
    run_for(line, monkeypatch, 3)
    assert len(frames(one)) == 1 and screen["taken"] == 3


def test_a_changed_screen_is_sent(line, screen, monkeypatch):
    one = paired(line)
    one.hears()
    one.says(do="watch")
    run_for(line, monkeypatch, 2, then=lambda: None)
    screen["now"] = b"screen two"
    one.says(do="watch")
    run_for(line, monkeypatch, 1)
    assert [base64.b64decode(f["data"]) for f in frames(one)] == [b"jpeg:screen one", b"jpeg:screen two"]


def test_the_relay_cannot_see_the_screen(line, screen, monkeypatch):
    one = paired(line)
    one.hears()
    one.says(do="watch")
    screen["now"] = b"bank balance 4,200"
    line.out.clear()
    run_for(line, monkeypatch, 1)
    sent = "".join(line.out)
    assert sent and "bank" not in sent and base64.b64encode(b"jpeg:bank balance 4,200").decode() not in sent


def test_closing_the_viewer_or_the_app_stops_the_pictures(line, screen):
    one = paired(line)
    one.says(do="watch")
    one.says(do="unwatch")
    assert line.viewers == {} and line.seen == [True, False]
    one.says(do="watch")
    one.says(do="away")
    assert line.viewers == {}
    one.says(do="watch")
    line.came({"left": one.id})
    assert line.viewers == {}


def test_a_viewer_that_stops_saying_so_is_let_go(line, screen):
    one = paired(line)
    one.says(do="watch")
    line.viewers[one.id] -= phone.VIEWING_SECONDS + 1
    assert line.viewing_now() == []


def test_a_screen_that_cannot_be_pictured_is_explained_and_not_tried_again(line, screen, monkeypatch):
    one = paired(line)
    one.hears()
    one.says(do="watch")
    screen["now"] = RuntimeError("Happy needs Screen Recording")
    run_for(line, monkeypatch, 5)
    sent = frames(one)
    assert sent == [{"is": "screen", "error": "Happy needs Screen Recording"}] and screen["taken"] == 1
    assert line.viewers == {} and line.seen[-1] is False


def test_watching_is_not_a_request(line, screen):
    one = paired(line)
    one.says(do="watch")
    assert waiting(line) == [] and line.done == []


def test_a_picture_of_the_screen_is_small_enough_for_a_phone():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QBuffer
    from PySide6.QtGui import QColor, QImage

    big = QImage(2880, 1800, QImage.Format.Format_RGB32)
    big.fill(QColor("#658761"))
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    big.save(buffer, "PNG")
    picture, wide, tall = phone.frame(bytes(buffer.data()))
    assert picture[:2] == b"\xff\xd8" and wide == phone.FRAME_WIDE and abs(tall - 1800 * phone.FRAME_WIDE / 2880) <= 1
