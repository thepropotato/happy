"""Once an answer is over, the face stays idle: the speaker saying it went quiet a moment later must not put it back to "on it"."""

import asyncio
import types

from happy import app


class Face:
    def __init__(self):
        self.states = []

    def state(self, name):
        self.states.append(name)

    def done(self):
        pass


class Voice:
    def wait(self):
        pass

    def started_since(self, moment):
        return None


def test_quiet_after_the_answer_does_not_bring_back_on_it(monkeypatch):
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), Face())
    one.speaker = Voice()
    one.listener = types.SimpleNamespace(mute_wake=lambda talking: None, listen_now=lambda **kw: None, stop_carrying=lambda: None)
    one.answered = True
    # A SONG IS PLAYING, SO NO FOLLOW-UP COMES TO TAKE "ON IT" OFF AGAIN.
    monkeypatch.setattr(one, "others_playing", lambda: ["Google Chrome"])

    async def turn():
        one.face.state("thinking")
        await one.settle()
        # THE SPEAKER'S REPORT, A MOMENT AFTER IT WENT QUIET, WHILE THE TURN IS STILL ITS OWN TASK.
        one.speaking(False)

    async def inside():
        one.task = asyncio.create_task(turn())
        await one.task

    asyncio.run(inside())
    assert one.face.states[-1] == "idle"


def test_a_turn_still_working_keeps_on_it():
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), Face())
    one.listener = types.SimpleNamespace(mute_wake=lambda talking: None)
    one.answered, one.activity = True, ""

    async def inside():
        one.task = asyncio.create_task(asyncio.sleep(0.2))
        one.speaking(False)
        await one.task

    asyncio.run(inside())
    assert one.face.states[-1] == "thinking"
