"""Each turn notes when its parts happened, counted from the moment they stopped talking, so the wait they feel can be
taken apart: the silence waited out, the transcribing, the model's first word and step, and the first sound heard."""

import time

from happy import app, history
from happy.speech.speaker import Speaker


def test_a_spoken_turn_counts_from_when_they_stopped_talking():
    ended = time.monotonic() - 0.8
    stages = app.Stages({"ended": ended, "waited": 0.5, "transcribed": 0.2})
    stages.mark("first_word", ended + 1.5)
    stages.mark("first_word", ended + 3.0)
    assert stages.marks["silence"] == 0.5 and stages.marks["transcribing"] == 0.2
    assert 0.7 <= stages.marks["arrived"] < 1.0 and stages.marks["first_word"] == 1.5
    assert "first_word 1.50s" in str(stages)


def test_a_written_turn_counts_from_when_it_arrived():
    stages = app.Stages()
    assert stages.marks == {"arrived": 0.0}


def test_the_first_sound_is_the_first_speech_after_the_request():
    voice = Speaker.__new__(Speaker)
    voice.speech_starts = [1.0, 5.0, 9.0]
    assert voice.started_since(4.0) == 5.0 and voice.started_since(10.0) is None


def test_the_stages_are_kept_with_the_turn():
    turn = history.begin("what time is it", "typed")
    history.timed(turn, {"arrived": 0.0, "first_word": 1.2})
    assert history.recent(limit=1)[0]["stages"] == '{"arrived": 0.0, "first_word": 1.2}'
