"""A conversation with Claude stays small: past a size it starts afresh, with the last few exchanges handed over in words."""

import asyncio
import time

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from happy import history
from happy.agent import claude


class Client:
    def __init__(self, tokens, asked):
        self.tokens, self.asked = tokens, asked

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def query(self, text):
        self.asked.append((self, text))

    async def receive_response(self):
        yield AssistantMessage(content=[TextBlock("Done.")], model="x", usage={"input_tokens": 2, "cache_read_input_tokens": self.tokens})
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s1")


def brain(monkeypatch, tmp_path, tokens, asked):
    monkeypatch.setattr(claude, "SESSION", tmp_path / "session.json")
    monkeypatch.setattr(claude.Claude, "options", lambda self: None)
    monkeypatch.setattr(claude, "ClaudeSDKClient", lambda options: Client(tokens, asked))
    return claude.Claude({})


def said(request, reply, steps=()):
    history.finish(history.begin(request, "spoken"), reply, list(steps), 1.0)


def test_a_full_conversation_carries_on_in_a_fresh_one(monkeypatch, tmp_path):
    asked = []
    one = brain(monkeypatch, tmp_path, claude.FULL + 1, asked)
    asyncio.run(one.turn("when is the train", lambda event: None))
    said("when is the train", "At 5:40.", [{"label": "Searching for trains", "result": "5:40, platform 2"}])
    asyncio.run(one.turn("send that to Jane", lambda event: None))
    (first, _), (second, text) = asked
    assert first is not second
    assert "They said: when is the train" in text and "platform 2" in text and "You said: At 5:40." in text and "send that to Jane" in text


def test_a_small_one_goes_on_as_it_is(monkeypatch, tmp_path):
    asked = []
    one = brain(monkeypatch, tmp_path, 20_000, asked)
    for request in ("hello", "and now"):
        asyncio.run(one.turn(request, lambda event: None))
    assert asked[0][0] is asked[1][0] and "Earlier in this conversation" not in asked[1][1]
    # A RESTART KNOWS HOW FULL IT WAS.
    assert claude.Claude({}).held == 20_002


def test_old_exchanges_are_not_carried(monkeypatch):
    said("hello", "Hi.")
    later = time.time() + claude.FORGET_AFTER + 1
    monkeypatch.setattr(claude.time, "time", lambda: later)
    assert claude.carried() == ""


def test_connectors_tools_are_loaded_when_needed_and_happys_own_always():
    made = claude.Claude({}).options()
    assert "ToolSearch" in made.tools and made.mcp_servers["happy"]["alwaysLoad"]
