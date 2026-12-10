"""Notifying the phone: the sealing matches RFC 8291's own example, pairing reads only the person's own message, and a gone phone is forgotten."""

import json
import time

import pytest

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from happy.integrations import push, whatsapp
from tests.test_own_chat import Reply, Settings, bridge, chat_for  # noqa: F401


def test_sealing_matches_the_rfc_example():
    # RFC 8291, SECTION 5.
    mine = ec.derive_private_key(int.from_bytes(push.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    phone = {"p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
             "auth": "BTBZMqHH6r4Tts7J_aSIgg"}
    sealed = push.encrypt(phone, b"When I grow up, I want to be a watermelon", mine, push.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push.b64(sealed) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8w"
                                "EqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_the_signature_checks_out_against_the_public_key():
    key = ec.generate_private_key(ec.SECP256R1())
    header = push.vapid(key, "https://fcm.googleapis.com/fcm/send/abc")
    token = header.split("t=")[1].split(",")[0]
    head, body, signature = token.split(".")
    raw = push.unb64(signature)
    key.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                            f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
    assert json.loads(push.unb64(body))["aud"] == "https://fcm.googleapis.com"
    assert header.endswith(push.b64(push.point(key.public_key())))


def sent_by_phone(endpoint="https://web.push.apple.com/x"):
    given = push.b64(json.dumps({"e": endpoint, "p": "BCVx", "a": "BTBZ"}).encode())
    return f"{push.MARK} {given}"


def test_pairing_takes_only_the_persons_own_new_message(monkeypatch):
    since = time.time()
    found = [
        {"fromMe": False, "body": sent_by_phone("https://evil.example/1"), "timestamp": since + 1},
        {"fromMe": True, "body": sent_by_phone("https://web.push.apple.com/old"), "timestamp": since - 60},
        {"fromMe": True, "body": "Happy notifications: not-json", "timestamp": since + 2},
        {"id": "pairing", "fromMe": True, "body": "Connecting my phone to Happy.\n\n" + sent_by_phone(), "timestamp": since + 3},
    ]
    deleted = []

    class Reply:
        def json(self):
            return found

    monkeypatch.setattr(whatsapp, "status", lambda: {"phone": "919876543210"})
    monkeypatch.setattr(push.httpx, "get", lambda url, **_: Reply())
    monkeypatch.setattr(push.httpx, "post", lambda url, json=None, **_: deleted.append((url.rsplit("/", 1)[1], json)) or Pushed(200))
    settings = Settings()
    new = push.pair(settings, since)
    assert new["endpoint"] == "https://web.push.apple.com/x"
    assert [p["endpoint"] for p in push.phones(settings)] == ["https://web.push.apple.com/x"]
    # THE CODE IS DELETED FROM THEIR OWN CHAT ONCE READ.
    assert deleted == [("delete-message", {"chat": "919876543210@s.whatsapp.net", "messageId": "pairing"})]
    push.pair(settings, since)
    assert len(push.phones(settings)) == 1


class Pushed:
    def __init__(self, status):
        self.status_code, self.is_success, self.text = status, 200 <= status < 300, ""

    def json(self):
        return {"success": self.is_success}


def phone(endpoint):
    key = ec.generate_private_key(ec.SECP256R1())
    return {"endpoint": endpoint, "p256dh": push.b64(push.point(key.public_key())), "auth": push.b64(b"0123456789abcdef")}


def test_a_phone_that_unsubscribed_is_forgotten(monkeypatch):
    monkeypatch.setattr(push, "keys", lambda cfg: ec.generate_private_key(ec.SECP256R1()))
    answers = {"https://push.example/kept": 201, "https://push.example/gone": 410}
    monkeypatch.setattr(push.httpx, "post", lambda url, **_: Pushed(answers[url]))
    settings = Settings(**{"notify.phones": [phone("https://push.example/kept"), phone("https://push.example/gone")]})
    assert push.tell(settings, "Happy", "Battery is at 80%.") == 1
    assert [p["endpoint"] for p in push.phones(settings)] == ["https://push.example/kept"]


def test_an_answer_in_the_group_notifies_the_phone_with_a_link_to_the_group(monkeypatch, bridge):  # noqa: F811
    told = []
    monkeypatch.setattr(push, "tell", lambda cfg, title, text, link="": told.append((title, text, link)) or 1)
    settings = Settings(**{"notify.phones": [phone("https://push.example/kept")],
                           "whatsapp.own_chat_link": "1@g.us|https://chat.whatsapp.com/abc"})
    chat = chat_for(settings)
    chat.find()
    assert chat.answer("Done, I'll remind you at 4.")
    assert told == [("Happy", "Done, I'll remind you at 4.", "https://chat.whatsapp.com/abc")]


def test_nothing_is_sent_without_a_paired_phone(monkeypatch, bridge):  # noqa: F811
    monkeypatch.setattr(push, "tell", lambda *a, **k: (_ for _ in ()).throw(AssertionError("notified")))
    chat = chat_for(Settings())
    chat.find()
    assert chat.answer("Done.")


def test_a_phone_that_went_away_is_reported_in_the_group(monkeypatch, bridge):  # noqa: F811
    settings = Settings(**{"notify.phones": [phone("https://push.example/gone")],
                           "whatsapp.own_chat_link": "1@g.us|https://chat.whatsapp.com/abc"})

    def gone(cfg, title, text, link=""):
        cfg.set("notify.phones", [])
        return 0

    monkeypatch.setattr(push, "tell", gone)
    chat = chat_for(settings)
    chat.find()
    chat.answer("Done.")
    assert "stopped getting my notifications" in bridge["sent"][-1]


@pytest.fixture(autouse=True)
def nothing_taken():
    push.taken.clear()


def test_a_phone_sending_itself_again_is_taken_once_and_known(monkeypatch):
    since = time.time()
    found = [{"id": "again", "fromMe": True, "body": sent_by_phone(), "timestamp": since + 1}]
    deleted = []

    monkeypatch.setattr(whatsapp, "status", lambda: {"phone": "919876543210"})
    monkeypatch.setattr(push.httpx, "get", lambda url, **_: Reply(found))
    monkeypatch.setattr(push.httpx, "post", lambda url, json=None, **_: deleted.append(json["messageId"]) or Pushed(200))
    settings = Settings(**{"notify.phones": [{"endpoint": "https://web.push.apple.com/x", "p256dh": "o", "auth": "o"}]})
    assert push.pair(settings, since)["again"]
    assert deleted == ["again"]
    # A DELETE THAT HAS NOT LANDED YET LEAVES THE MESSAGE THERE; IT IS NOT TAKEN TWICE.
    assert push.pair(settings, since) is None
    assert len(push.phones(settings)) == 1


@pytest.mark.parametrize("again, said", [(False, True), (True, False)])
def test_happy_takes_a_phone_whenever_it_sends_itself(monkeypatch, bridge, again, said):  # noqa: F811
    told = []
    monkeypatch.setattr(push, "pair", lambda cfg, since: {"endpoint": "https://web.push.apple.com/x", "again": again})
    monkeypatch.setattr(push, "tell", lambda cfg, title, text, link="": told.append(text) or 1)
    chat = chat_for(Settings())
    chat.pairs()
    # THE PAGE PROMISES A TEST NOTIFICATION EITHER WAY; THE GROUP HEARS OF A PHONE ONLY THE FIRST TIME.
    assert told == ["This phone will now hear from me when I answer you on WhatsApp."]
    assert any("Your phone is set up" in sent for sent in bridge["sent"]) == said
    # LOOKED AT EVERY FEW SECONDS, NOT ON EVERY TURN OF THE LOOP.
    chat.pairs()
    assert len(told) == 1


def test_a_deleted_pairing_message_found_after_a_restart_is_not_taken_again(monkeypatch):
    since = time.time() - 3600
    sent_at = time.time() - 600
    found = [{"id": "kept-by-bridge", "fromMe": True, "body": sent_by_phone(), "timestamp": sent_at}]
    deleted = []

    monkeypatch.setattr(whatsapp, "status", lambda: {"phone": "919876543210"})
    monkeypatch.setattr(push.httpx, "get", lambda url, **_: Reply(found))
    monkeypatch.setattr(push.httpx, "post", lambda url, json=None, **_: deleted.append(json["messageId"]) or Pushed(200))
    settings = Settings()
    assert push.pair(settings, since)["message"] == "kept-by-bridge"
    # HAPPY RESTARTS: WHAT IT HAD TAKEN IS FORGOTTEN, BUT THE BRIDGE STILL HANDS BACK THE DELETED MESSAGE.
    push.taken.clear()
    assert push.pair(settings, since) is None
    # A PHONE PAIRED BEFORE MESSAGES WERE REMEMBERED: ITS PAIRING CAME AFTER THE MESSAGE, SO THAT IS OLD TOO.
    push.taken.clear()
    settings = Settings(**{"notify.phones": [{"endpoint": "https://web.push.apple.com/x", "p256dh": "o", "auth": "o", "added": sent_at + 5}]})
    assert push.pair(settings, since) is None
    assert deleted == ["kept-by-bridge"]
