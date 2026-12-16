"""Voice notes: read at the rate the speech model hears, and long ones heard in stretches."""

import io

import numpy as np
import soundfile as sf

from happy.speech import transcriber, voice_note


def tone(rate, seconds, hz=440):
    return (0.3 * np.sin(2 * np.pi * hz * np.arange(int(rate * seconds)) / rate)).astype(np.float32)


def test_a_voice_note_is_read_at_the_rate_asked():
    made = io.BytesIO()
    sf.write(made, tone(48000, 2), 48000, format="OGG", subtype="OPUS")
    heard = voice_note.read(made.getvalue(), 16000)
    assert abs(len(heard) / 16000 - 2) < 0.05
    assert np.abs(heard).max() > 0.1


def test_a_long_note_is_cut_where_it_is_quiet_and_nothing_is_lost():
    rate = transcriber.RATE
    sound = tone(rate, 60)
    # A PAUSE 22 SECONDS IN, INSIDE THE LAST FIVE SECONDS OF THE FIRST STRETCH.
    sound[22 * rate:int(22.5 * rate)] = 0
    pieces = list(transcriber.stretches(sound))
    assert sum(len(p) for p in pieces) == len(sound)
    assert all(len(p) <= transcriber.STRETCH_SECONDS * rate for p in pieces)
    assert 22 * rate <= len(pieces[0]) <= 22.5 * rate


def test_a_short_note_is_heard_whole():
    assert len(list(transcriber.stretches(tone(transcriber.RATE, 10)))) == 1
