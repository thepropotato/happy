"""WhatsApp is called synced only once the phone has sent its whole history, and until then Happy and the settings say so."""

import asyncio

from happy.tools import whatsapp as tools
from happy.ui.settings import linked
from whatsapp_server import history

LINKED = 1_000_000.0


def replayed(bundles):
    """The bundles of a real link, as (seconds after linking, kind, percent)."""
    state = history.fresh()
    for after, kind, percent in bundles:
        history.bundle(state, kind, percent, now=LINKED + after)
    return state


def test_the_recent_chats_alone_are_not_a_finished_sync():
    # THE DEC 5 LINK: RECENT CHATS BY 23 SECONDS, THEN THREE MINUTES OF NOTHING BEFORE THE FULL HISTORY.
    state = replayed([(3, history.RECENT, 25), (18, history.RECENT, 52), (22, history.RECENT, 92), (23, history.RECENT, 100)])
    done, percent, words = history.progress(state, LINKED, now=LINKED + 200)
    assert not done and percent == history.RECENT_SHARE and "older messages" in words


def test_the_full_history_moves_the_bar_and_its_end_finishes_the_sync():
    state = replayed([(23, history.RECENT, 100), (204, history.FULL, 4), (240, history.FULL, 53)])
    done, percent, words = history.progress(state, LINKED, now=LINKED + 241)
    assert not done and history.RECENT_SHARE < percent < 100 and "53%" in words
    history.bundle(state, history.FULL, 100, now=LINKED + 271)
    assert history.progress(state, LINKED, now=LINKED + 272)[:2] == (True, 100)


def test_a_phone_that_never_sends_the_full_history_is_not_waited_for_forever():
    state = replayed([(7, history.BOOTSTRAP, 100)])
    assert not history.progress(state, LINKED, now=LINKED + history.QUIET)[0]
    assert history.progress(state, LINKED, now=LINKED + history.QUIET + 10)[0]


def test_time_spent_disconnected_does_not_count_as_the_phone_being_done():
    state = replayed([(7, history.RECENT, 100)])
    assert not history.progress(state, None, now=LINKED + 10 * history.QUIET)[0]


def test_a_cache_from_before_the_record_existed_counts_as_complete_only_with_messages():
    assert history.remembered(None, has_messages=True)["finished"]
    assert not history.remembered(None, has_messages=False)["finished"]
    assert history.remembered({"recent": 100, "full": 40, "finished": False, "heard": 5.0}, True)["full"] == 40


def test_the_settings_row_shows_the_bar_only_while_syncing():
    state = {"linked": True, "connected": True, "name": "Sam"}
    shown = linked(state, {"complete": False, "percent": 37, "text": "Getting older messages from your phone (21%)."})
    assert shown["progress"] == 0.37 and "miss messages" in shown["syncing"]
    assert "progress" not in linked(state, {"complete": True, "percent": 100, "text": ""})
    assert "progress" not in linked(state, None)


def test_reading_messages_while_syncing_says_they_may_be_incomplete(monkeypatch):
    async def ask(name, **args):
        return [{"timestamp": 100, "fromMe": False, "from": "Jane Doe", "body": "Happy new year"}]

    monkeypatch.setattr(tools, "ask", ask)
    monkeypatch.setattr(tools, "me", lambda: "John")
    monkeypatch.setattr(tools, "loading", lambda: history.warning(37))
    said = asyncio.run(tools.whatsapp_read(chat="Jane Doe", count=1))
    assert "Happy new year" in said and "37% done" in said and "may not be its real latest" in said

    monkeypatch.setattr(tools, "loading", lambda: "")
    assert "history" not in asyncio.run(tools.whatsapp_read(chat="Jane Doe", count=1))


def test_the_server_s_warning_is_taken_off_a_list_it_wrapped(monkeypatch):
    class Hub:
        async def call(self, server, name, args):
            return '{"results": [{"body": "hi"}], "history_still_loading": "still coming"}'

    monkeypatch.setattr(tools, "hub", Hub())
    assert asyncio.run(tools.ask("get_messages")) == [{"body": "hi"}]
