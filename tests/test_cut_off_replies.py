"""A reply cut off midway, as when they talk on or over Happy, still has its end on the way from Claude. The next request
reads past that end first, so it is answered with its own reply and never with the one before it."""

import asyncio

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from happy.agent import claude


def done(subtype="success"):
    return ResultMessage(subtype=subtype, duration_ms=1, duration_api_ms=1, is_error=subtype != "success", num_turns=1, session_id="s1")


class Client:
    """One stream of messages for the whole conversation, as Claude Code's is: a reply's end stays in it until read."""

    def __init__(self, replies, silent=False):
        self.stream, self.replies, self.silent, self.asked = asyncio.Queue(), list(replies), silent, []

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def interrupt(self):
        # CLAUDE CODE ENDS AN INTERRUPTED REPLY WITH A RESULT OF ITS OWN, WHICH COMES DOWN THE SAME STREAM.
        if not self.silent:
            await self.stream.put(done("error_during_execution"))

    async def query(self, text):
        self.asked.append(text)
        reply = self.replies.pop(0)
        await self.stream.put(AssistantMessage(content=[TextBlock(reply)], model="x"))
        if reply != "(cut off)":
            await self.stream.put(done())

    async def receive_response(self):
        while True:
            message = await self.stream.get()
            yield message
            if isinstance(message, ResultMessage):
                return


def brain(monkeypatch, tmp_path, made):
    monkeypatch.setattr(claude, "SESSION", tmp_path / "session.json")
    monkeypatch.setattr(claude.Claude, "options", lambda self: None)
    monkeypatch.setattr(claude, "ClaudeSDKClient", lambda options: made.pop(0))
    return claude.Claude({})


async def cut_off(one, client):
    """A turn stopped once its request is out and the first words are back, as talking on or over Happy does."""
    heard = []
    cut = asyncio.ensure_future(one.turn("yeah", heard.append))
    while not heard:
        await asyncio.sleep(0.001)
    cut.cancel()
    try:
        await cut
    except asyncio.CancelledError:
        pass
    await one.interrupt()


def test_the_next_request_gets_its_own_reply_after_one_was_cut_off(monkeypatch, tmp_path):
    client = Client(["(cut off)", "It's 10:20."])
    one = brain(monkeypatch, tmp_path, [client])

    async def inside():
        await cut_off(one, client)
        return await one.turn("what time is it", lambda event: None)

    assert asyncio.run(inside()) == "It's 10:20."


def test_an_end_that_never_comes_opens_the_conversation_afresh(monkeypatch, tmp_path):
    monkeypatch.setattr(claude, "LEFTOVER_WAIT", 0.05)
    stuck, fresh = Client(["(cut off)"], silent=True), Client(["It's 10:20."])
    one = brain(monkeypatch, tmp_path, [stuck, fresh])

    async def inside():
        await cut_off(one, stuck)
        return await one.turn("what time is it", lambda event: None)

    assert asyncio.run(inside()) == "It's 10:20." and fresh.asked
