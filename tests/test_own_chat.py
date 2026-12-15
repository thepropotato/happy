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
             "renamed": [], "photos": [], "marks": [], "replies": [], "deleted": [], "edits": [], "resets": [], "voices": [],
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
        if url.endswith("/edit-message"):
            state["edits"].append((json["messageId"], json["message"]))
            ident = f"e{len(state['edits'])}"
            state["pushed"].append({"id": ident, "at": time.time(), "receipts": list(state["receipts"])})
            return Reply({"success": True, "messageId": ident})
        if url.endswith("/reset-group-key"):
            state["resets"].append(json["group"])
            return Reply({"success": True, "forgot": 1})
        if url.endswith("/delete-message"):
            state["deleted"].append(json["messageId"])
            return Reply({"success": True, "messageId": "del"})
        if url.endswith("/download-media"):
            return Reply({"success": True, "local_path": f"/notes/{json['messageId']}.ogg"})
        if url.endswith("/send-voice"):
            state["voices"].append(json)
            ident = f"voice{len(state['voices'])}"
            state["pushed"].append({"id": ident, "at": time.time(), "receipts": list(state["receipts"])})
            state["messages"].append({"id": ident, "fromMe": True, "type": "audio", "body": "[voice message]", "timestamp": time.time()})
            return Reply({"success": True, "messageId": ident})
        state["sent"].append(json["message"])
        state["replies"].append(json.get("replyTo"))
        ident = f"sent{len(state['sent'])}"
        state["pushed"].append({"id": ident, "at": time.time(), "receipts": list(state["receipts"])})
        state["messages"].append({"id": ident, "fromMe": True, "body": json["message"], "timestamp": time.time()})
        return Reply({"success": True, "messageId": ident})

    monkeypatch.setattr(own_chat.httpx, "get", get)
    monkeypatch.setattr(own_chat.httpx, "post", post)
    monkeypatch.setattr(whatsapp, "listening", lambda: True)
    monkeypatch.setattr(whatsapp, "status", lambda: {"linked": True, "connected": True})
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


def test_no_group_is_made_or_complained_about_until_a_phone_is_linked(bridge, monkeypatch, caplog):
    bridge["groups"] = []
    chat = chat_for(Settings())
    for state in (None, {"linked": False, "connected": False}):
        monkeypatch.setattr(whatsapp, "status", lambda state=state: state)
        assert chat.find() is None
    assert not bridge["made"] and not caplog.records
    # LINKED NOW: IT IS MADE AT ONCE, NOT TEN MINUTES LATER.
    monkeypatch.setattr(whatsapp, "status", lambda: {"linked": True, "connected": True})
    assert chat.find() == "2@g.us"


def test_the_group_is_made_once_when_there_is_none(bridge):
    bridge["groups"] = []
    settings = Settings()
    chat = chat_for(settings)
    assert chat.find() == "2@g.us"
    assert bridge["made"] == ["Happy"]
    assert bridge["photos"] == ["2@g.us"]
    assert settings.get("whatsapp.own_chat_id") == "2@g.us"
    assert bridge["sent"][0].startswith("> This is my chat.") and bridge["sent"][0].endswith(own_chat.SIGN)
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


def ask(bridge, chat, text="what's the weather", ident="q1", kind="chat", at=None):
    bridge["messages"].append({"id": ident, "fromMe": True, "fromJid": "91999@s.whatsapp.net", "body": text, "type": kind,
                               "timestamp": at or time.time() + 1})
    if at:
        chat.since = at - 1
    return chat.requests()[0]


def test_an_answer_is_written_under_the_question_in_one_bubble_with_a_bar(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    assert chat.answer("**22 degrees** and sunny.\n\n* No rain", request)
    assert bridge["edits"] == [("q1", f"*_what's the weather_*\n\n> *22 degrees* and sunny. {own_chat.SIGN}\n> {own_chat.BLANK}\n> • No rain")]
    assert bridge["sent"] == []
    # 👀 WHILE IT WORKED, TAKEN OFF ONCE ANSWERED.
    assert bridge["marks"] == [("q1", own_chat.SEEN), ("q1", own_chat.DONE)]
    # NEITHER THE ANSWER NOR THE MARKS COME BACK AS REQUESTS.
    assert chat.requests() == []


def test_an_old_request_or_a_voice_note_gets_a_reply_instead(bridge):
    chat = chat_for(Settings())
    chat.find()
    old = ask(bridge, chat, at=time.time() - own_chat.EDIT_SECONDS - 60)
    chat.answer("Done.", old)
    voice = ask(bridge, chat, "[voice message]", "q2", kind="audio")
    chat.answer("Done too.", voice)
    assert bridge["edits"] == []
    assert bridge["sent"] == [f"> Done. {own_chat.SIGN}", f"> Done too. {own_chat.SIGN}"]
    assert [r["id"] for r in bridge["replies"]] == ["q1", "q2"]


def test_a_failed_request_is_marked_so(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    chat.answer("Something went wrong.", request, failed=True)
    assert bridge["marks"][-1] == ("q1", own_chat.FAILED)


def test_a_message_carrying_happys_sign_is_never_a_request(bridge):
    chat = chat_for(Settings())
    chat.find()
    bridge["messages"].append({"id": "old-answer", "fromMe": True, "body": f"> Done. {own_chat.SIGN}", "timestamp": time.time() + 1})
    bridge["messages"].append({"id": "edited", "fromMe": True, "body": f"hi\n\n> Hello. {own_chat.SIGN}", "timestamp": time.time() + 1})
    assert chat.requests() == []


def test_markdown_becomes_whatsapps_own_marks():
    assert own_chat.formatted("# Plan\n**bold** *it* ~~no~~ `**kept**`\n* one\n[site](https://x.y)") == (
        "*Plan*\n*bold* _it_ ~no~ `**kept**`\n• one\nsite (https://x.y)")
    assert own_chat.plain("**No** meetings, *really*.") == "No meetings, really."


def test_the_question_stands_apart_in_bold_italics():
    assert own_chat.asked("call mum\n\n  at 5 ") == "*_call mum_*\n\n*_at 5_*"
    # ITS OWN MARKS WOULD TANGLE WITH THESE, SO SUCH A LINE IS LEFT AS WRITTEN.
    assert own_chat.asked("rename my_file") == "rename my_file"


def test_what_a_quote_block_cannot_hold_is_written_so_it_can():
    nb = "\u00a0"
    assert own_chat.barred("- one\n  - two\n\n> said\n\n```\nx = 1\n```") == (
        f"> • one {own_chat.SIGN}\n> {own_chat.BLANK}{nb * 2}• two\n> {own_chat.BLANK}\n> _said_\n> {own_chat.BLANK}\n> `x = 1`")


def test_what_the_phone_confirmed_is_not_sent_again(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    chat.answer("Done.", request)
    later(bridge, chat)
    chat.confirm()
    assert chat.unconfirmed == [] and bridge["deleted"] == []
    assert len(bridge["edits"]) == 1


def test_an_answer_the_phone_never_got_is_written_again_and_a_mark_sent_again(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    bridge["receipts"] = []
    chat.answer("Done.", request)
    chat.confirm()
    # NOT YET LATE: NOTHING IS SENT AGAIN.
    assert len(bridge["edits"]) == 1
    later(bridge, chat)
    # LATE, BUT NO SIGN THE PHONE IS ONLINE: IT MAY JUST BE OFF, SO NOTHING IS SENT AGAIN.
    chat.phone_at = 0
    chat.confirm()
    assert len(bridge["edits"]) == 1
    # THEN THE PERSON WRITES AGAIN FROM THE PHONE, SO IT IS ONLINE AND THE ANSWER WAS LOST.
    chat.phone_at = time.time()
    marks_before = len(bridge["marks"])
    chat.confirm()
    # AN EDIT REPLACES THE TEXT, SO IT IS SIMPLY MADE AGAIN; NOTHING IS DELETED.
    assert bridge["deleted"] == []
    assert len(bridge["edits"]) == 2 and bridge["edits"][0] == bridge["edits"][1]
    assert bridge["marks"][marks_before:] == [("q1", own_chat.DONE)]
    for pushed in bridge["pushed"]:
        pushed["receipts"] = ["SENDER"]
    chat.confirm()
    assert chat.unconfirmed == []


def test_a_mark_already_replaced_is_not_sent_again(bridge):
    chat = chat_for(Settings())
    chat.find()
    # THE PHONE NEVER CONFIRMS THE 👀, BUT GETS THE ANSWER AND THE CLEARED MARK AFTER IT.
    bridge["receipts"] = []
    request = ask(bridge, chat)
    bridge["receipts"] = ["SENDER"]
    chat.answer("Done.", request)
    later(bridge, chat)
    chat.phone_at = time.time()
    chat.confirm()
    # SENDING THE 👀 AGAIN WOULD PUT IT BACK ON A QUESTION ALREADY ANSWERED.
    assert bridge["marks"] == [("q1", own_chat.SEEN), ("q1", own_chat.DONE)]
    assert chat.unconfirmed == []


def test_a_message_the_phone_never_got_is_replaced(bridge):
    chat = chat_for(Settings())
    chat.find()
    bridge["receipts"] = []
    chat.send("Hello.")
    later(bridge, chat)
    chat.phone_at = time.time()
    chat.confirm()
    assert bridge["deleted"] == ["sent1"]
    assert bridge["sent"] == [f"> Hello. {own_chat.SIGN}"] * 2


def test_the_group_key_is_renewed_once_before_sending_again(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat)
    bridge["receipts"] = []
    chat.send("Hello.")
    chat.answer("Done.", request)
    later(bridge, chat)
    # WAITING ON A PHONE THAT MAY BE OFF RENEWS NOTHING.
    chat.phone_at = 0
    chat.confirm()
    assert bridge["resets"] == []
    # ONLINE YET MISSING SEVERAL THINGS: ONE FRESH KEY COVERS THEM ALL.
    chat.phone_at = time.time()
    chat.confirm()
    assert bridge["resets"] == ["1@g.us"]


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


def test_a_voice_note_is_a_request_whose_words_are_still_to_be_heard(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat, "[voice message]", "v1", kind="audio")
    assert request["voice"] and request["text"] == ""
    assert bridge["marks"] == [("v1", own_chat.SEEN)]
    assert chat.sound(request) == "/notes/v1.ogg"


def test_a_voice_note_is_answered_with_what_was_heard_first_quoting_the_voice_note(bridge):
    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat, "[voice message]", "v1", kind="audio")
    request.update(text="what's the weather", seconds=4)
    assert chat.answer("22 degrees.", request)
    assert bridge["edits"] == []
    assert bridge["sent"] == [f"> _Heard: \u201cwhat's the weather\u201d_ {own_chat.SIGN}\n> {own_chat.BLANK}\n> 22 degrees."]
    assert bridge["replies"] == [{"id": "v1", "sender": "91999@s.whatsapp.net", "body": "what's the weather", "voice": 4}]


def test_happys_voice_note_answers_the_request_and_is_never_read_back(bridge):
    import base64

    import numpy as np

    chat = chat_for(Settings())
    chat.find()
    request = ask(bridge, chat, "[voice message]", "v1", kind="audio")
    request.update(text="hi", seconds=2)
    rate = 24000
    assert chat.speak(0.2 * np.sin(np.arange(rate * 2) / 10).astype(np.float32), rate, request)
    sent = bridge["voices"][0]
    assert base64.b64decode(sent["audio"])[:4] == b"OggS"
    assert sent["seconds"] == 2 and len(base64.b64decode(sent["waveform"])) == 64
    assert sent["replyTo"]["id"] == "v1" and sent["replyTo"]["voice"] == 2
    assert chat.requests() == []


def test_a_voice_note_the_phone_never_got_is_replaced_not_doubled(bridge):
    import numpy as np

    chat = chat_for(Settings())
    chat.find()
    bridge["receipts"] = []
    chat.phone_at = time.time() + 60
    chat.speak(np.full(24000, 0.1, np.float32), 24000)
    later(bridge, chat)
    chat.confirm()
    assert bridge["deleted"] == ["voice1"] and len(bridge["voices"]) == 2
