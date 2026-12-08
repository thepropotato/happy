"""Happy's own WhatsApp group, against a fake bridge: only the owner's new messages are requests, never Happy's answers."""

import time

import pytest

from happy.integrations import own_chat, whatsapp


class Reply:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class Settings:
    """A config held in memory, so the tests never touch the real one."""

    def __init__(self, **values):
        self.values = {"name": "Happy", "colour": "#658761", **values}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        pass


def chat_for(settings):
    return own_chat.Chat(settings, load=lambda: settings)


@pytest.fixture
def bridge(monkeypatch):
    state = {"groups": [{"id": "1@g.us", "name": "Happy"}], "messages": [], "pushed": [], "sent": [], "made": [],
             "renamed": [], "photos": [], "marks": [], "replies": [], "deleted": [],
             # WHAT THE PHONE SENDS BACK FOR EACH NEW MESSAGE: BY DEFAULT IT GETS EVERYTHING.
             "receipts": ["SENDER"]}

    def get(url, params=None, headers=None, timeout=None):
        if url.endswith("/groups"):
            return Reply(state["groups"])
        if url.endswith("/pushed"):
            return Reply(state["pushed"])
        return Reply(list(reversed(state["messages"])))

    def post(url, json=None, headers=None, timeout=None):
        if url.endswith("/create-group"):
            state["made"].append(json["name"])
            state["groups"].append({"id": "2@g.us", "name": json["name"]})
            return Reply({"id": "2@g.us"})
        if url.endswith("/set-group-name"):
            state["renamed"].append(json["name"])
            next(g for g in state["groups"] if g["id"] == json["group"])["name"] = json["name"]
            return Reply({"id": json["group"]})
        if url.endswith("/set-group-photo"):
            state["photos"].append(json["group"])
            return Reply({"id": json["group"]})
        if url.endswith("/react"):
            # LIKE THE REAL BRIDGE, A REACTION LANDS AMONG THE MESSAGES, FROM THE OWNER, WITH THE EMOJI AS ITS BODY.
            state["marks"].append((json["messageId"], json["emoji"]))
            ident = f"r{len(state['marks'])}"
            state["pushed"].append({"id": ident, "at": time.time(), "receipts": list(state["receipts"])})
            state["messages"].append({"id": ident, "fromMe": True, "type": "reaction",
                                      "body": json["emoji"], "timestamp": time.time()})
            return Reply({"success": True, "messageId": ident})
        if url.endswith("/delete-message"):
            state["deleted"].append(json["messageId"])
            return Reply({"success": True, "messageId": "del"})
        state["sent"].append(json["message"])
        state["replies"].append(json.get("replyTo"))
        ident = f"sent{len(state['sent'])}"
        state["pushed"].append({"id": ident, "at": time.time(), "receipts": list(state["receipts"])})
        state["messages"].append({"id": ident, "fromMe": True, "body": json["message"], "timestamp": time.time()})
        return Reply({"success": True, "messageId": ident})

    monkeypatch.setattr(own_chat.httpx, "get", get)
    monkeypatch.setattr(own_chat.httpx, "post", post)
    monkeypatch.setattr(whatsapp, "listening", lambda: True)
    monkeypatch.setattr("happy.ui.picture.smile_jpeg", lambda colour: b"jpeg")
    return state


def test_only_the_owners_new_messages_are_requests(bridge):
    chat = chat_for(Settings())
    now = time.time()
    bridge["messages"] = [
        {"id": "old", "fromMe": True, "body": "from last week", "timestamp": now - 86400},
        {"id": "a", "fromMe": True, "body": "how much battery is left", "timestamp": now + 1},
        {"id": "b", "fromMe": False, "body": "someone else", "timestamp": now + 2},
        {"id": "c", "fromMe": True, "body": "  ", "timestamp": now + 3},
    ]
    assert [r["text"] for r in chat.requests()] == ["how much battery is left"]
    assert bridge["marks"] == [("a", own_chat.SEEN)]
    assert chat.requests() == []


def test_happys_own_answer_is_never_read_back_as_a_request(bridge):
    chat = chat_for(Settings())
    chat.find()
    assert chat.send("Battery is at 80%.")
    assert chat.requests() == []


def test_the_group_is_made_once_when_there_is_none(bridge):
    bridge["groups"] = []
    settings = Settings()
    chat = chat_for(settings)
    assert chat.find() == "2@g.us"
    assert bridge["made"] == ["Happy"]
    assert bridge["photos"] == ["2@g.us"]
    assert settings.get("whatsapp.own_chat_id") == "2@g.us"
    assert bridge["sent"][0].startswith(f"{own_chat.SIGN} This is my chat.")
    assert chat.requests() == []


def test_a_new_name_renames_the_same_group_and_a_new_colour_repaints_it(bridge):
    settings = Settings()
    chat = chat_for(settings)
    assert chat.find() == "1@g.us"
    assert bridge["photos"] == ["1@g.us"]
    settings.set("name", "Daemon")
    settings.set("colour", "#3b6ea8")
    chat.synced = 0
    assert chat.find() == "1@g.us"
    assert bridge["renamed"] == ["Daemon"]
    assert bridge["photos"] == ["1@g.us", "1@g.us"]
    chat.synced = 0
    chat.find()
    assert bridge["renamed"] == ["Daemon"] and len(bridge["photos"]) == 2


def later(bridge, chat):
    """Moves everything sent so far back past the time the phone has to confirm it."""
    for sent in chat.unconfirmed + bridge["pushed"]:
        sent["at"] = sent.get("at", time.time()) - own_chat.CONFIRM_SECONDS - 1


def ask(bridge, chat, text="what's the weather", ident="q1"):
    bridge["messages"].append({"id": ident, "fromMe": True, "fromJid": "91999@s.whatsapp.net", "body": text, "timestamp": time.time() + 1})
    return chat.requests()[0]


def test_an_answer_is_a_signed_reply_to_the_request_and_marks_it_done(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    assert chat.answer("22 degrees and sunny.", request)
    assert bridge["sent"][-1] == f"{own_chat.SIGN} 22 degrees and sunny."
    assert bridge["replies"][-1] == {"id": "q1", "sender": "91999@s.whatsapp.net", "body": "what's the weather"}
    assert bridge["marks"] == [("q1", own_chat.SEEN), ("q1", own_chat.DONE)]
    # NEITHER THE ANSWER NOR THE MARKS COME BACK AS REQUESTS.
    assert chat.requests() == []


def test_a_failed_request_is_marked_so(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    chat.answer("Something went wrong.", request, failed=True)
    assert bridge["marks"][-1] == ("q1", own_chat.FAILED)


def test_a_signed_message_is_never_a_request_even_after_a_restart(bridge):
    chat = chat_for(Settings())
    chat.find()
    bridge["messages"].append({"id": "old-answer", "fromMe": True, "body": f"{own_chat.SIGN} Done.", "timestamp": time.time() + 1})
    assert chat.requests() == []


def test_what_the_phone_confirmed_is_not_sent_again(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    chat.answer("Done.", request)
    later(bridge, chat)
    chat.confirm()
    assert chat.unconfirmed == [] and bridge["deleted"] == []
    assert len(bridge["sent"]) == 1


def test_an_answer_the_phone_never_got_is_replaced_and_a_mark_sent_again(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    bridge["receipts"] = []
    chat.answer("Done.", request)
    chat.confirm()
    # NOT YET LATE: NOTHING IS SENT AGAIN.
    assert len(bridge["sent"]) == 1
    later(bridge, chat)
    # LATE, BUT NO SIGN THE PHONE IS ONLINE: IT MAY JUST BE OFF, SO NOTHING IS SENT AGAIN.
    chat.phone_at = 0
    chat.confirm()
    assert len(bridge["sent"]) == 1 and bridge["deleted"] == []
    # THEN THE PERSON WRITES AGAIN FROM THE PHONE, SO IT IS ONLINE AND THE ANSWER WAS LOST.
    chat.phone_at = time.time()
    marks_before = len(bridge["marks"])
    chat.confirm()
    assert bridge["deleted"] == ["sent1"]
    assert bridge["sent"] == [f"{own_chat.SIGN} Done."] * 2
    assert bridge["replies"][-1]["id"] == "q1"
    assert bridge["marks"][marks_before:] == [("q1", own_chat.DONE)]
    # IT ARRIVES THIS TIME.
    for pushed in bridge["pushed"]:
        pushed["receipts"] = ["SENDER"]
    chat.confirm()
    assert chat.unconfirmed == []


def test_sending_again_stops_after_a_few_tries(bridge):
    chat = chat_for(Settings())
    chat.find()
    bridge["receipts"] = []
    chat.send("Hello.")
    for _ in range(own_chat.TRIES + 2):
        later(bridge, chat)
        chat.phone_at = time.time()
        chat.confirm()
    assert len(bridge["sent"]) == own_chat.TRIES
    assert chat.unconfirmed == []


def test_what_a_restarted_bridge_has_no_record_of_is_left_be(bridge):
    chat = chat_for(Settings())
    chat.find()
    bridge["receipts"] = []
    chat.send("Hello.")
    bridge["pushed"].clear()
    later(bridge, chat)
    chat.phone_at = time.time()
    chat.confirm()
    assert len(bridge["sent"]) == 1 and chat.unconfirmed == []
