"""Reminders reach the person where they asked, set off by a time or by something happening, and are kept until WhatsApp takes them."""

import asyncio
import time
import types
from datetime import datetime, timedelta

import pytest

from happy import app, history, jobs, reminders, tools
from happy.integrations import own_chat, push, whatsapp


tools.load()


@pytest.fixture(autouse=True)
def phone(monkeypatch):
    monkeypatch.setattr(own_chat, "phone_ready", lambda: True)
    monkeypatch.setattr(jobs, "origin", lambda: {"how": "whatsapp"})


class Face:
    def __init__(self):
        self.announced = []

    def announce(self, text):
        self.announced.append(text)


class Speaker:
    def __init__(self):
        self.said = []

    def blip(self):
        pass

    def say(self, text):
        self.said.append(text)


def happy():
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), Face())
    one.speaker = Speaker()
    return one


def message(ident="m1", chat="jane@s.whatsapp.net", body="Are you home?", **more):
    return {"id": ident, "chatJid": chat, "chatName": "Jane", "from": "Jane", "body": body, "type": "chat",
            "timestamp": time.time(), "isGroup": chat.endswith("@g.us"), **more}


def set_one(**more):
    from happy.tools.reminders import reminder

    return asyncio.run(reminder(action="set", what="It's 7:50 PM", when="in two minutes", **more))


def test_a_reminder_set_from_the_phone_goes_to_the_phone():
    assert "on their phone" in set_one()
    one = happy()
    one.remind(reminders.due(datetime.now() + timedelta(minutes=2, seconds=5)))
    assert [note["text"] for note in own_chat.waiting()] == ["Reminder: It's 7:50 PM."]
    assert one.speaker.said == []


def test_a_reminder_set_at_the_computer_is_spoken_there(monkeypatch):
    monkeypatch.setattr(jobs, "origin", lambda: {"how": "spoken"})
    assert "at this computer" in set_one()
    one = happy()
    one.remind(reminders.due(datetime.now() + timedelta(minutes=2, seconds=5)))
    assert one.speaker.said == ["Reminder: It's 7:50 PM."] and own_chat.waiting() == []


def test_the_phone_can_be_named_from_the_computer_and_says_when_it_cannot(monkeypatch):
    monkeypatch.setattr(jobs, "origin", lambda: {"how": "spoken"})
    assert "on their phone" in set_one(where="phone")
    monkeypatch.setattr(own_chat, "phone_ready", lambda: False)
    said = set_one(where="phone")
    assert "at this computer" in said and "not on their phone yet" in said


def test_reminders_from_before_there_was_a_place_stay_at_the_computer():
    with history.connect() as db:
        db.executescript(reminders.SCHEMA.split(",\n    place")[0] + ");")
        db.execute("INSERT INTO reminders (what, due, made) VALUES ('tea', ?, ?)", (time.time() - 1, time.time()))
    assert [r["place"] for r in reminders.due()] == ["computer"]


def test_a_note_whatsapp_would_not_take_is_kept_and_says_it_is_late():
    start = time.time()
    own_chat.leave("Reminder: tea.", now=start)
    own_chat.deliver(lambda text, to: False, start)
    assert own_chat.waiting(start + 1) == []
    sent = []
    own_chat.deliver(lambda text, to: sent.append(text) or True, start + 600)
    assert len(sent) == 1 and sent[0].startswith("Reminder: tea.") and "couldn't reach your phone" in sent[0]
    own_chat.deliver(lambda text, to: sent.append(text) or True, start + 700)
    assert len(sent) == 1


def test_a_question_nobody_can_answer_any_more_is_not_sent():
    start = time.time()
    own_chat.leave("Should I allow it?", keep=600, now=start)
    assert own_chat.waiting(start + 601) == []


def listen(messages):
    """What the WhatsApp bridge would say had come in."""
    return lambda since: [m for m in messages if m["timestamp"] >= since - 1]


JANE = {"jid": "jane@s.whatsapp.net", "name": "Jane Doe", "number": "15550100"}


@pytest.fixture
def inbox(monkeypatch):
    from happy.tools import whatsapp as tool

    came = []
    monkeypatch.setattr(whatsapp, "received", listen(came))
    monkeypatch.setattr(tool, "recipients", lambda name: [JANE])
    monkeypatch.setattr(tools.REGISTRY["whatsapp_read"], "needs", None)
    return came


def wait_for(**more):
    from happy.tools.reminders import reminder

    return asyncio.run(reminder(action="set", **more))


def looked(says="NO", now=None):
    """What is told after one look at everything being waited for, with a model that always says this."""
    asked = []

    async def weigh(instructions, text):
        asked.append(text)
        return says

    told = [asyncio.run(reminders.look(row, weigh, now)) for row in reminders.upcoming() if row["event"]]
    return [text for text in told if text], asked


def test_the_next_message_sets_it_off_once(inbox):
    said = wait_for(on="whatsapp_read", on_args={"chat": "Jane"}, until="in five minutes")
    assert "the next time there is news in messages from Jane Doe on WhatsApp, until" in said and "on their phone" in said
    inbox += [message(), message("m2", chat="joe@s.whatsapp.net")]
    assert looked() == (["Jane messaged you: “Are you home?”"], [])
    assert reminders.upcoming() == []


def test_every_message_is_told_each_once(inbox):
    wait_for(on="whatsapp_read", on_args={"chat": "Jane"}, every=True)
    inbox.append(message())
    assert len(looked()[0]) == 1 and looked()[0] == []
    inbox.append(message("m2", body="[image]", type="image", timestamp=time.time() + 5))
    assert looked()[0] == ["Jane messaged you: “[image]”"]


def test_it_ends_on_time_but_tells_what_came_before_the_end(inbox):
    start = time.time()
    wait_for(on="whatsapp_read", on_args={"chat": "Jane"}, every=True, until="in five minutes")
    # HAPPY WAS OFF WHEN IT CAME, AND ONLY LOOKS AN HOUR LATER.
    inbox += [message(timestamp=start + 200), message("late", body="late", timestamp=start + 900)]
    assert looked(now=start + 3600)[0] == ["Jane messaged you: “Are you home?”"] and reminders.upcoming() == []


def test_anyone_means_people_and_not_every_group(inbox):
    wait_for(on="whatsapp_read")
    inbox.append(message(chat="family@g.us"))
    assert looked()[0] == []
    inbox.append(message("m2"))
    assert len(looked()[0]) == 1


def test_a_name_that_fits_two_people_is_asked_about(inbox, monkeypatch):
    from happy.tools import whatsapp as tool

    monkeypatch.setattr(tool, "recipients", lambda name: [JANE, {**JANE, "jid": "b", "name": "Jane Roe"}])
    assert "Ask which one" in wait_for(on="whatsapp_read", on_args={"chat": "Jane"}) and reminders.upcoming() == []


def test_what_they_asked_for_is_weighed_before_they_are_told(inbox):
    wait_for(what="switch the oven on", on="whatsapp_read", on_args={"chat": "Jane"}, only_if="she says she has left work")
    inbox.append(message(body="long day"))
    told, asked = looked("NO")
    assert told == [] and "she has left work" in asked[0] and "long day" in asked[0]
    inbox.append(message("m2", body="leaving now"))
    assert looked("YES: Jane has left work.")[0] == ["Reminder: switch the oven on. Jane has left work."]


@pytest.fixture
def shop(monkeypatch):
    from happy.tools import web

    page = {"price": "600", "text": "The Lamp\nIn stock"}

    def read(result):
        if page["text"] is None:
            raise web.Unread("down")
        return {"title": "The Lamp", "page": result["href"], **page}

    monkeypatch.setattr(web, "read", read)
    return page


LAMP = {"on": "read_result", "on_args": {"address": "https://example.com/lamp"}, "only_if": "the price is under 500"}


def test_a_page_is_watched_for_what_they_want_and_nothing_is_asked_while_it_stays_the_same(shop):
    assert "Price: 600" in wait_for(**LAMP)
    assert looked() == ([], [])
    shop["price"] = "450"
    told, asked = looked("YES: The lamp is down to 450.")
    assert told == ["The lamp is down to 450.\n\nhttps://example.com/lamp"] and "-Price: 600" in asked[0] and "+Price: 450" in asked[0]


def test_a_change_no_model_could_weigh_is_still_news_next_time(shop):
    wait_for(**LAMP)
    shop["price"] = "450"
    assert looked("")[0] == [] and len(looked("YES: It is 450.")[0]) == 1


def test_a_page_that_stays_down_is_said_once(shop):
    wait_for(**LAMP)
    shop["text"], start = None, time.time()
    assert looked(now=start)[0] == []
    assert "haven't been able to check The Lamp" in looked(now=start + 7 * 3600)[0][0]
    assert looked(now=start + 8 * 3600)[0] == [] and len(reminders.upcoming()) == 1


def test_any_tool_joins_in_where_it_is_defined(monkeypatch):
    level = ["Tank is at 80%."]

    @tools.tool(label="Checking the tank", watch=tools.Watch(60))
    def tank():
        """How full the tank is."""
        return level[0]

    try:
        assert "can watch this" in tools.REGISTRY["tank"].description
        wait_for(on="tank", only_if="it is nearly empty")
        level[0] = "Tank is at 5%."
        assert looked("YES: The tank is nearly empty.")[0] == ["The tank is nearly empty."]
    finally:
        del tools.REGISTRY["tank"]


def test_a_connected_service_is_watched_only_through_what_cannot_change_anything(monkeypatch):
    from happy.integrations.mcp import hub

    def offered(name, reads):
        return types.SimpleNamespace(name=name, annotations=types.SimpleNamespace(read_only_hint=reads))

    async def connect():
        return True

    async def call(server, tool, args):
        return "Issue 12 is open"

    monkeypatch.setitem(hub.servers, "tracker", types.SimpleNamespace(connect=connect, source="x", tools=[offered("get_issue", True), offered("close_issue", False)]))
    monkeypatch.setattr(hub, "call", call)
    assert wait_for(on="tracker.get_issue", on_args={"id": 12}).startswith("Reminder set")
    assert wait_for(on="mcp__tracker__close_issue").startswith("Not set") and wait_for(on="whatsapp_send").startswith("Not set")


def test_one_for_something_happening_is_listed_changed_and_forgotten_like_any_other(shop):
    from happy.tools.reminders import reminder

    wait_for(**LAMP)
    assert "The Lamp" in asyncio.run(reminder(action="list")) and reminders.due(datetime.now() + timedelta(days=9)) == []
    assert "under 400" in asyncio.run(reminder(action="change", what="lamp", only_if="the price is under 400"))
    assert asyncio.run(reminder(action="forget", what="lamp")).startswith("Forgot") and reminders.upcoming() == []


def test_a_message_to_their_own_chat_rings_unless_an_answer_is_about_to(monkeypatch):
    from happy.tools import whatsapp as tool

    rung = []
    monkeypatch.setattr(own_chat, "group", lambda: "1@g.us")
    monkeypatch.setattr(tool, "post", lambda path, body: {"success": True})
    monkeypatch.setattr(own_chat, "ring", lambda cfg, text, link="": rung.append(text))
    asyncio.run(tool.whatsapp_send("me", "The list"))
    assert rung == []
    monkeypatch.setattr(jobs, "origin", lambda: {"how": "routine"})
    asyncio.run(tool.whatsapp_send("me", "The list"))
    assert rung == ["The list"]


def test_what_was_copied_goes_under_the_answer_and_is_not_read_aloud():
    one = happy()
    one.face.reply_add = lambda text: None
    before = tools.handed.set({"https://example.com/a": "line one\nline two\n\nhttps://example.com/a"})
    try:
        one.reply = "Here it is."
        one.hand_over()
    finally:
        tools.handed.reset(before)
    assert one.reply.startswith("Here it is.\n\nline one\nline two") and one.reply[:one.unread] == "Here it is."


def test_a_running_happy_tells_them_by_itself(monkeypatch, inbox):
    wait_for(on="whatsapp_read", on_args={"chat": "Jane"})
    inbox.append(message())
    monkeypatch.setattr(app, "EVENTS_EVERY", 0.01)
    one = happy()

    async def run():
        # THE FIRST LOOK IS DUE ONE INTERVAL AFTER IT WAS SET.
        row = reminders.upcoming()[0]
        reminders.update(row["id"], event={**row["event"], "next": 0})
        watching = asyncio.create_task(one.keep_events())
        for _ in range(200):
            await asyncio.sleep(0.01)
            if own_chat.waiting():
                break
        watching.cancel()

    asyncio.run(run())
    assert [note["text"] for note in own_chat.waiting()] == ["Jane messaged you: “Are you home?”"]
