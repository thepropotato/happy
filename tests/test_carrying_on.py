"""A spoken request is sent the moment they pause, and talking again before Happy has said or done anything carries it on:
the turn stops there, and the whole of what they said becomes one request."""

import asyncio
import types

from happy import app


class Face:
    def __init__(self):
        self.states, self.shown = [], []

    def state(self, name):
        self.states.append(name)

    def user(self, text):
        self.shown.append(text)


class Ears:
    def __init__(self):
        self.carrying = False

    def carry_on(self):
        self.carrying = True

    def stop_carrying(self):
        self.carrying = False


def happy():
    cfg = types.SimpleNamespace(get=lambda key, default=None: default)
    one = app.Happy(cfg, Face())
    one.speaker = types.SimpleNamespace(speaking=False, paused=lambda: False)
    one.listener = Ears()
    one.stopped = 0
    one.interrupt = lambda: setattr(one, "stopped", one.stopped + 1)
    return one


def started(one, text, how="follow", marks=()):
    stages = app.Stages()
    stages.marks.update({mark: 1.0 for mark in marks})
    one.joinable = {"text": text, "how": how, "shown": text, "stages": stages}
    return stages


def asked(one):
    begun = []
    one.begin = lambda text, how, shown=None, heard=None, added=None: begun.append((text, how, added))
    return begun


def test_a_spoken_request_keeps_listening_for_more():
    async def inside():
        one = happy()

        async def turn(*args):
            pass

        one.turn = turn
        one.begin("remind me at", "follow")
        assert one.listener.carrying and one.joinable["text"] == "remind me at"
        one.listener.carrying = False
        one.begin("remind me at", "typed")
        assert not one.listener.carrying and one.joinable is None

    asyncio.run(inside())


def test_talking_again_before_any_answer_joins_the_two():
    one = happy()
    stages = started(one, "remind me at", "wake")
    one.hold_for_more()
    assert one.stopped == 1 and stages.joined and one.face.states[-1] == "listening"
    begun = asked(one)
    one.carried_on("eight fifteen to drink water", None)
    assert begun == [("remind me at eight fifteen to drink water", "wake", "eight fifteen to drink water")]


def test_once_he_has_acted_what_follows_is_a_request_of_its_own():
    one = happy()
    stages = started(one, "remind me at eight fifteen", marks=["first_step"])
    one.hold_for_more()
    assert one.stopped == 0 and not stages.joined
    begun = asked(one)
    one.carried_on("to drink water", None)
    assert begun == [("to drink water", "follow", None)]


def test_once_he_is_talking_nothing_joins():
    one = happy()
    one.speaker.speaking = True
    started(one, "what time is it")
    one.hold_for_more()
    assert one.stopped == 0 and one.joining is None


def test_a_cough_and_no_words_runs_the_request_as_it_was():
    one = happy()
    started(one, "pause the video")
    one.hold_for_more()
    begun = asked(one)
    one.carried_on("", None)
    # SHOWN ONCE ALREADY, SO NOTHING MORE GOES UP.
    assert begun == [("pause the video", "follow", "")]


def test_the_stopped_turn_leaves_no_trace(monkeypatch):
    dropped = []
    monkeypatch.setattr(app.history, "drop", dropped.append)
    one = happy()
    one.stages = started(one, "remind me at")
    one.record = 41
    one.hold_for_more()
    asyncio.run(one.settle())
    assert dropped == [41]
