"""Reading a chat says whose the last word was, and a name offered back to the person is one a lookup takes."""

import asyncio

import pytest

from happy.tools import whatsapp
from whatsapp_server import nearing

CHAT = [
    {"timestamp": 100, "fromMe": False, "from": "Jane Doe", "body": "See you at six"},
    {"timestamp": 200, "fromMe": True, "body": "Okay"},
]


def read(monkeypatch, chat, count=10):
    async def ask(name, **args):
        found = [m for m in CHAT if not (args.get("received_only") and m["fromMe"])]
        return sorted(found, key=lambda m: -m["timestamp"])[:args["limit"]]

    monkeypatch.setattr(whatsapp, "ask", ask)
    monkeypatch.setattr(whatsapp, "me", lambda: "John")
    return asyncio.run(whatsapp.whatsapp_read(chat=chat, count=count))


def test_their_last_message_is_found_when_the_newest_is_mine(monkeypatch):
    said = read(monkeypatch, "Jane Doe", count=1)
    assert "The newest message is John's own, not Jane Doe's." in said
    assert "The last message from Jane Doe:" in said and "See you at six" in said
    assert "John: Okay" in said


def test_a_name_with_its_note_on_is_shown_bare(monkeypatch):
    said = read(monkeypatch, "Jane Doe (WhatsApp profile name Notjane)")
    assert said.startswith("Chat with Jane Doe, newest last.")


def test_one_person_is_offered_once_under_the_name_a_lookup_takes():
    said = nearing.missed("Jan", [("Jane Doe", "Notjane"), ("Janet", "")])
    assert "'Jane Doe' (WhatsApp profile name Notjane), 'Janet'" in said


def person(name, jid=None, number="919876543210", saved=True, talked=True):
    return {"jid": jid or f"{name}@s.whatsapp.net", "name": name, "number": number, "saved": saved, "talked": talked, "group": False}


class Sends:
    def __init__(self, monkeypatch, said, earlier=(), people=None, waiting=None):
        from happy import history, tools
        from happy.integrations import whatsapp as bridge

        self.sent, self.noted = [], []
        tools.asked.set(said)
        monkeypatch.setattr(history, "recent", lambda limit=200: [{"request": r, "reply": a} for r, a in earlier])

        async def ask(name, **args):
            self.sent.append((name, args))
            return {"success": True}

        async def call(server, name, args):
            self.noted.append(args)

        monkeypatch.setattr(whatsapp, "ask", ask)
        monkeypatch.setattr(whatsapp, "recipients", lambda name: people if people is not None else [person(name)])
        monkeypatch.setattr(whatsapp, "waiting", dict(waiting) if waiting else {"words": None, "jids": set()})
        monkeypatch.setattr(whatsapp.hub, "call", call)
        monkeypatch.setattr("happy.tools.notes.note", lambda fact: self.noted.append(fact))
        monkeypatch.setattr("whatsapp_server.contacts.loaded_facts", lambda: {"sis": {"whatsapp": "Jane Doe"}})


def send(**args):
    return asyncio.run(whatsapp.whatsapp_send(**args))


def test_a_send_to_someone_never_named_is_held(monkeypatch):
    sends = Sends(monkeypatch, "send it here", earlier=[("send it here", ""), ("do i have my resume", "Yes, in Downloads.")])
    said = send(to="Jane Doe", message="Send it here")
    assert said.startswith("Not sent") and sends.sent == []


def test_a_name_from_the_turn_before_or_a_kept_nickname_is_enough(monkeypatch):
    sends = Sends(monkeypatch, "tell her i'm coming", earlier=[("any word from jane?", "Jane Doe said see you at six.")])
    send(to="Jane Doe", message="I'm coming")
    Sends(monkeypatch, "tell my sis hi")
    send(to="Jane Doe", message="hi")
    assert len(sends.sent) == 1


def test_what_is_for_their_own_phone_goes_through_the_app(monkeypatch):
    sends = Sends(monkeypatch, "send me the list")
    for added, way in ((True, "send_to_phone"), (False, "Settings > Phone")):
        monkeypatch.setattr("happy.integrations.phone.paired", lambda: added)
        said = send(to="me", message="milk")
        assert said.startswith("Error") and way in said
    assert sends.sent == []


def test_only_a_relationship_they_said_is_remembered(monkeypatch):
    sends = Sends(monkeypatch, "message jane doe hi")
    send(to="Jane Doe", message="hi", relation="brother")
    assert sends.noted == []
    sends = Sends(monkeypatch, "tell my brother jane doe hi")
    send(to="Jane Doe", message="hi", relation="brother")
    assert sends.noted


def test_a_relationship_they_said_names_the_contact_it_was_looked_up_as(monkeypatch):
    sends = Sends(monkeypatch, "tell my brother to come fast")
    send(to="John Doe", message="Come fast", relation="brother")
    assert len(sends.sent) == 1


def read_group(monkeypatch, messages, **args):
    async def ask(name, **asked):
        return sorted(messages, key=lambda m: -m["timestamp"])[:asked["limit"]]

    monkeypatch.setattr(whatsapp, "ask", ask)
    monkeypatch.setattr(whatsapp, "me", lambda: "John")
    return asyncio.run(whatsapp.whatsapp_read(chat="Office", **args))


def test_reactions_do_not_use_up_a_read(monkeypatch):
    group = [{"timestamp": 100 + i, "fromMe": False, "from": "Jane Doe", "body": f"line {i}"} for i in range(3)]
    group += [{"timestamp": 200 + i, "fromMe": False, "from": "Jane Doe", "type": "reaction", "body": "😂"} for i in range(5)]
    said = read_group(monkeypatch, group, count=3)
    assert "😂" not in said and all(f"line {i}" in said for i in range(3))


def test_a_day_is_read_whole_oldest_first_without_reactions(monkeypatch):
    start, _ = whatsapp.day_bounds("today")
    group = [{"timestamp": start - 60, "fromMe": False, "from": "Jane Doe", "body": "yesterday's"},
             {"timestamp": start + 60, "fromMe": False, "from": "Jane Doe", "body": "first today"},
             {"timestamp": start + 120, "fromMe": False, "from": "Jane Doe", "type": "reaction", "body": "😂"},
             {"timestamp": start + 180, "fromMe": True, "body": "second today"}]
    said = read_group(monkeypatch, group, day="today")
    assert said.startswith("Chat with Office, today, oldest first: 2 messages, and 1 reactions left out.")
    assert "yesterday's" not in said and "😂" not in said
    assert said.index("first today") < said.index("second today")


def test_a_sticker_is_not_shown_as_a_file():
    assert whatsapp.line({"timestamp": 0, "from": "Jane Doe", "type": "sticker", "body": "", "filename": "3A5B749E.webp"}) \
        .endswith("Jane Doe: [sticker]")


def test_stats_say_which_chats_were_busy_today(monkeypatch):
    stats = {"chats": 2, "people_chats": 1, "groups": 1, "archived": 0, "contacts": 3, "unread_messages": 0, "unread_chats": 0,
             "today": {"received": 4, "sent": 0, "chats": 2}, "this_week": {"received": 4, "sent": 0},
             "busiest_today": [{"name": "Office", "isGroup": True, "messages": 3}, {"name": "Jane Doe", "isGroup": False, "messages": 1}],
             "busiest_this_week": [], "waiting_on_your_reply": [], "biggest_groups": [], "messages_synced": 4, "synced_since": "1 Oct 2026"}
    monkeypatch.setattr(whatsapp, "bridge", lambda path, **params: stats)
    said = asyncio.run(whatsapp.whatsapp_stats())
    assert "across 2 chats: Office (group) 3, Jane Doe 1." in said


FLAT = {"to": "Jane Doe", "message": "hi", "file": "", "relation": ""}
PARAMS = {name: {} for name in FLAT}


@pytest.mark.parametrize("sent", [
    {"called": True, "called_with": FLAT},
    {"called": "whatsapp_send", "arguments": FLAT},
    {"called_by": "assistant", "name": "whatsapp_send", "arguments": FLAT},
    {"called_with": {"arguments": FLAT, "called": "whatsapp_send"}},
])
def test_buried_arguments_are_dug_out(sent):
    from happy.agent.openai_compatible import unwrapped

    assert unwrapped(sent, PARAMS) == FLAT


def test_flat_arguments_and_empty_envelopes_are_left_alone():
    from happy.agent.openai_compatible import unwrapped

    assert unwrapped(FLAT, PARAMS) == FLAT
    empty = {"called": "whatsapp_send", "called_with": {}, "error": "Missing required fields"}
    assert unwrapped(empty, PARAMS) == empty


def test_an_empty_send_does_not_demand_exact_words():
    refusal = whatsapp.wordless({"to": "Jane Doe", "message": ""})
    assert "write it in message" in refusal and "exact words" not in refusal


SCHOOL, COLLEGE = person("Jane School", number="911111111111"), person("Jane College", number="912222222222")


def test_a_name_fitting_two_contacts_asks_and_sends_nothing(monkeypatch):
    sends = Sends(monkeypatch, "tell jane hi", people=[SCHOOL, COLLEGE])
    said = send(to="jane", message="hi")
    assert "Which jane do you mean, Jane School or Jane College?" in said and sends.sent == []


def test_the_model_cannot_answer_its_own_question(monkeypatch):
    sends = Sends(monkeypatch, "tell jane hi", people=[SCHOOL, COLLEGE])
    send(to="jane", message="hi")
    monkeypatch.setattr(whatsapp, "recipients", lambda name: [SCHOOL])
    assert send(to="Jane School", message="hi").startswith("Not sent") and sends.sent == []


def test_their_choice_goes_to_the_one_chosen(monkeypatch):
    waited = {"words": "tell jane hi", "jids": {SCHOOL["jid"], COLLEGE["jid"]}}
    sends = Sends(monkeypatch, "the college one", earlier=[("tell jane hi", "Which jane?")], people=[COLLEGE], waiting=waited)
    send(to="Jane College", message="hi")
    assert sends.sent == [("send_message", {"recipients": [COLLEGE["jid"]], "message": "hi"})]


def test_two_people_with_the_very_same_name_are_told_apart_by_number(monkeypatch):
    one, two = person("John", "1@s.whatsapp.net", "911111111111"), person("John", "2@s.whatsapp.net", "912222222222")
    sends = Sends(monkeypatch, "tell john hi", people=[one, two])
    said = send(to="john", message="hi")
    assert "John ending 1 1 1 1 or John ending 2 2 2 2" in said and sends.sent == []


def test_an_exact_name_settles_it_once_they_have_been_asked(monkeypatch):
    exact, longer = person("Jane"), SCHOOL
    waited = {"words": "tell jane hi", "jids": {exact["jid"], longer["jid"]}}
    sends = Sends(monkeypatch, "just jane", earlier=[("tell jane hi", "Which jane?")], people=[exact, longer], waiting=waited)
    send(to="Jane", message="hi")
    assert sends.sent[0][1]["recipients"] == [exact["jid"]]


STRANGER = person("Jane", number="919876543210", saved=False, talked=False)


def test_a_stranger_never_written_to_needs_a_yes(monkeypatch):
    sends = Sends(monkeypatch, "tell jane hi", people=[STRANGER])
    said = send(to="Jane", message="hi")
    assert "isn't saved" in said and "3 2 1 0" in said and sends.sent == []


def test_their_yes_on_the_next_turn_sends_it(monkeypatch):
    waited = {"words": "tell jane hi", "jids": {STRANGER["jid"]}}
    sends = Sends(monkeypatch, "yes", earlier=[("tell jane hi", "Should I send it?")], people=[STRANGER], waiting=waited)
    send(to="Jane", message="hi")
    assert len(sends.sent) == 1


def test_a_yes_does_not_carry_past_the_very_next_turn(monkeypatch):
    waited = {"words": "tell jane hi", "jids": {STRANGER["jid"]}}
    sends = Sends(monkeypatch, "tell jane bye", earlier=[("what time is it", "Nine."), ("tell jane hi", "Should I send it?")], people=[STRANGER], waiting=waited)
    assert "isn't saved" in send(to="Jane", message="bye") and sends.sent == []


def test_someone_already_written_to_needs_no_yes(monkeypatch):
    sends = Sends(monkeypatch, "tell jane hi", people=[person("Jane", saved=False, talked=True)])
    send(to="Jane", message="hi")
    assert len(sends.sent) == 1


def test_a_saved_contact_never_written_to_needs_no_yes(monkeypatch):
    sends = Sends(monkeypatch, "tell jane hi", people=[person("Jane", saved=True, talked=False)])
    send(to="Jane", message="hi")
    assert len(sends.sent) == 1


def test_a_spelled_answer_settles_names_that_sound_alike(monkeypatch):
    first, second = person("Jon", "1@s.whatsapp.net"), person("John K", "2@s.whatsapp.net")
    waited = {"words": "tell jon hi", "jids": {first["jid"], second["jid"]}}
    sends = Sends(monkeypatch, "john", earlier=[("tell jon hi", "Which jon?")], people=[first, second], waiting=waited)
    send(to="John", message="hi")
    assert sends.sent[0][1]["recipients"] == [second["jid"]]


# TWO PEOPLE SAVED UNDER ONE NAME, WHICH ONLY THE NUMBER TELLS APART.
ONE = person("Jane", "1@s.whatsapp.net", "15550101111")
TWO = {**person("jane", "2@s.whatsapp.net", "15550102222"), "wrote": 1_790_000_000, "unread": True}


def twins(monkeypatch, said, **more):
    sends = Sends(monkeypatch, said, **more)
    by_number = {p["number"]: [p] for p in (ONE, TWO)}
    monkeypatch.setattr(whatsapp, "recipients", lambda name: by_number.get(name, [ONE, TWO]))
    return sends


def went_to(sends):
    return [args["recipients"][0] for _, args in sends.sent]


def unread(monkeypatch, *chats):
    async def ask(name, **args):
        return {"unread_messages": len(chats), "unread_chats": list(chats)}

    with monkeypatch.context() as patch:
        patch.setattr(whatsapp, "ask", ask)
        return asyncio.run(whatsapp.whatsapp_unread())


JANE_UNREAD = {"name": "Jane", "id": TWO["jid"], "number": TWO["number"], "unread": 1, "lastMessage": "Are you up?"}


def test_names_that_differ_only_in_capitals_are_told_apart_by_number(monkeypatch):
    sends = twins(monkeypatch, "tell jane hi")
    said = send(to="Jane", message="hi")
    assert "Jane ending 1 1 1 1 or jane ending 2 2 2 2?" in said and sends.sent == []
    assert "is passed as 15550102222 and last wrote at" in said and "still unread" in said
    assert "Jane ending 1 1 1 1 is passed as 15550101111 and has written nothing." in said


def test_a_reply_goes_to_the_one_whose_message_they_were_told_of(monkeypatch):
    sends = twins(monkeypatch, "reply to jane", earlier=[("any unread?", "Jane asks if you are up.")])
    assert "Jane (number 15550102222): 1 unread" in unread(monkeypatch, JANE_UNREAD)
    said = send(to="Jane", message="Yes")
    assert went_to(sends) == [TWO["jid"]] and "number ending 2 2 2 2" in said


@pytest.mark.parametrize("to", ["15550101111", "Jane (number 15550101111)"])
def test_a_number_the_model_picks_is_not_sent_to_over_the_one_who_wrote(monkeypatch, to):
    sends = twins(monkeypatch, "reply to jane")
    unread(monkeypatch, JANE_UNREAD)
    assert "Which Jane do you mean" in send(to=to, message="Yes") and sends.sent == []


def test_a_number_the_model_picks_settles_nothing_on_its_own(monkeypatch):
    sends = twins(monkeypatch, "tell jane hi")
    assert send(to=TWO["number"], message="hi").startswith("Not sent") and sends.sent == []


def test_both_having_written_or_an_old_message_still_asks(monkeypatch):
    sends = twins(monkeypatch, "reply to jane")
    unread(monkeypatch, JANE_UNREAD, {**JANE_UNREAD, "id": ONE["jid"], "number": ONE["number"]})
    assert "Which" in send(to="Jane", message="Yes")
    sends = twins(monkeypatch, "reply to jane")
    monkeypatch.setattr(whatsapp, "lately", {TWO["jid"]: (0, None)})
    assert "Which" in send(to="Jane", message="Yes") and sends.sent == []


ASKED = {"words": "tell jane hi", "jids": {ONE["jid"], TWO["jid"]}, "again": None}
QUESTION = [("tell jane hi", "Which Jane do you mean, Jane ending 1 1 1 1 or jane ending 2 2 2 2?")]


def test_an_answer_in_their_own_words_is_matched_by_the_number_passed(monkeypatch):
    sends = twins(monkeypatch, "the one who sent the unread message", earlier=QUESTION, waiting=ASKED)
    said = send(to="Jane", message="hi")
    assert said.startswith("Not sent") and "send again now" in said and "15550102222" in said
    send(to=TWO["number"], message="hi")
    assert went_to(sends) == [TWO["jid"]]


def test_a_second_answer_still_settles_the_same_question(monkeypatch):
    twins(monkeypatch, "the tall one", earlier=QUESTION, waiting=ASKED)
    send(to="Jane", message="hi")
    kept = whatsapp.waiting
    sends = twins(monkeypatch, "2222", earlier=[("the tall one", "Which one?")] + QUESTION, waiting=kept)
    send(to="Jane", message="hi")
    assert went_to(sends) == [TWO["jid"]]


@pytest.mark.parametrize("answer", ["the one ending 2222", "ending 2 2 2 2", "+1 555 010 2222"])
def test_an_ending_they_say_decides(monkeypatch, answer):
    sends = twins(monkeypatch, answer, earlier=QUESTION, waiting=ASKED)
    assert "their answer means jane ending 2 2 2 2" in send(to=ONE["number"], message="hi") and sends.sent == []
    send(to="Jane", message="hi")
    assert went_to(sends) == [TWO["jid"]]


def test_a_chat_opened_by_guess_does_not_settle_a_send_until_they_have_heard_whose_it_is(monkeypatch):
    sends = twins(monkeypatch, "reply to jane")
    said = read(monkeypatch, "Jane")
    assert said.startswith("Chat with jane (number 15550102222)") and "also fits Jane ending 1 1 1 1" in said
    monkeypatch.setattr(whatsapp, "ask", None)
    assert "Which" in send(to="Jane", message="Yes")
    sends = twins(monkeypatch, "tell her yes", earlier=[("what did jane say", "Jane, ending 2222, asks if you are up.")])
    send(to="Jane", message="Yes")
    assert went_to(sends) == [TWO["jid"]]


def test_reading_a_shared_name_opens_the_chat_they_were_told_of(monkeypatch):
    twins(monkeypatch, "read it")
    unread(monkeypatch, {**JANE_UNREAD, "id": ONE["jid"], "number": ONE["number"]})
    assert read(monkeypatch, "Jane").startswith("Chat with Jane (number 15550101111)")


def test_reading_a_group_does_not_turn_a_name_in_it_into_the_group(monkeypatch):
    group = {**person("Jane Party", "g@g.us", ""), "group": True}
    sends = Sends(monkeypatch, "tell jane hi", people=[SCHOOL, group])
    whatsapp.saw("g@g.us")
    assert "Which" in send(to="Jane", message="hi") and sends.sent == []


def test_looking_up_a_shared_name_shows_everyone_it_fits(monkeypatch):
    twins(monkeypatch, "what is jane's number")
    said = asyncio.run(whatsapp.whatsapp_contact(name="Jane"))
    assert "15550101111" in said and "15550102222" in said and "fits 2 contacts" in said


def test_a_relationship_with_a_shared_name_is_kept_with_the_number_and_settles_it(monkeypatch):
    sends = twins(monkeypatch, "tell my sister jane hi", earlier=[("any unread?", "Jane wrote.")])
    whatsapp.saw(TWO["jid"])
    send(to="Jane", message="hi", relation="sister")
    kept = "Jane (number 15550102222)"
    assert {"said": "sister", "means": kept} in sends.noted
    sends = twins(monkeypatch, "tell my sister bye")
    monkeypatch.setattr(whatsapp, "lately", {})
    monkeypatch.setattr("whatsapp_server.contacts.loaded_facts", lambda: {"sister": {"whatsapp": kept}})
    send(to=kept, message="bye")
    assert went_to(sends) == [TWO["jid"]]


@pytest.mark.parametrize("said, given", [
    ("send it to 15550102222", True), ("send it to +1 555-010-2222", True), ("send it to 5 5 5 0 1 0 2 2 2 2", True),
    ("send it to 0555 010 2222", True), ("send 3 to (555) 010 2222", True), ("send it to 555 010 2223", False),
    ("send it to that number", False), ("the one from 2222", False),
])
def test_a_number_is_known_however_its_digits_are_spaced(said, given):
    assert whatsapp.gave("15550102222", said) is given


@pytest.mark.parametrize("who, number", [("+1 (555) 010-2222", "15550102222"), ("Jane (number 15550102222)", "15550102222"),
                                         ("Jane", ""), ("Batch 20252026", ""), ("Class of 1999", "")])
def test_only_a_phone_number_is_taken_for_one(who, number):
    assert whatsapp.number_in(who) == number


def test_a_number_they_say_is_sent_to(monkeypatch):
    sends = twins(monkeypatch, "send hi to 555 010 1111")
    send(to=ONE["number"], message="hi")
    assert went_to(sends) == [ONE["jid"]]


def account(**more):
    from types import SimpleNamespace

    held = dict(contacts=[
        {"id": "77001@lid", "name": "jane", "number": "77001", "profile": "jane", "saved": False},
        {"id": "15550101111@s.whatsapp.net", "name": "Jane", "number": "15550101111", "saved": True},
        {"id": "15550102222@s.whatsapp.net", "name": "Jane", "number": "15550102222", "profile": "jane", "saved": True},
        {"id": "15550103333@s.whatsapp.net", "name": "John", "number": "15550103333", "saved": True},
    ], groups=[], chats=[{"id": "15550102222@s.whatsapp.net", "unreadCount": 1}], media={},
        messages={"15550102222@s.whatsapp.net": [{"timestamp": 50, "fromMe": True}, {"timestamp": 90, "fromMe": False, "body": "Are you up?"}]},
        lid_to_pn={"77001@lid": "15550102222@s.whatsapp.net"})
    return SimpleNamespace(**{**held, **more})


def everyone(asked, held=None):
    from whatsapp_server import recipients

    held = held or account()
    chat_of = lambda session, jid: jid if session.messages.get(jid) else session.lid_to_pn.get(jid) or jid
    return recipients.matching(held, asked, chat_of, lambda session, number: f"{number}@s.whatsapp.net")


def test_someone_held_twice_is_one_person_with_their_saved_name_and_real_number():
    one, two = sorted(everyone("jane"), key=lambda p: p["number"])
    assert (one["name"], one["number"], one["wrote"], one["unread"]) == ("Jane", "15550101111", 0, False)
    assert (two["name"], two["number"], two["wrote"], two["unread"], two["saved"]) == ("Jane", "15550102222", 90, True, True)


def test_a_conversation_kept_under_whatsapps_own_id_is_still_theirs():
    held = account(messages={"77001@lid": [{"timestamp": 90, "fromMe": False}]})
    two = next(p for p in everyone("jane", held) if p["number"] == "15550102222")
    assert two["jid"] == "77001@lid" and two["wrote"] == 90
    assert [p["name"] for p in everyone("15550102222", held)] == ["Jane"]


def test_an_id_with_no_number_behind_it_is_not_given_as_one():
    held = account(lid_to_pn={}, contacts=[{"id": "77001@lid", "name": "Joan", "number": "77001", "saved": False}])
    assert everyone("joan", held)[0]["number"] == ""


def test_only_a_name_two_known_people_go_by_is_shared():
    from whatsapp_server import recipients

    assert recipients.shared_names(account()) == {"jane"}
