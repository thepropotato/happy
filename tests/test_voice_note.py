"""Voice notes: WhatsApp's Ogg/Opus read back at the rate the speech model hears, and long ones heard in stretches."""

import numpy as np

from happy.speech import transcriber, voice_note


def tone(rate, seconds, hz=440):
    return (0.3 * np.sin(2 * np.pi * hz * np.arange(int(rate * seconds)) / rate)).astype(np.float32)


def test_happys_voice_comes_back_from_a_voice_note_at_the_rate_asked():
    made = voice_note.ogg(tone(24000, 2), 24000)
    assert made[:4] == b"OggS"
    heard = voice_note.read(made, 16000)
    assert abs(len(heard) / 16000 - 2) < 0.05
    assert np.abs(heard).max() > 0.1


def test_a_rate_opus_cannot_take_is_brought_up_to_one_it_can():
    heard = voice_note.read(voice_note.ogg(tone(22050, 1), 22050), 16000)
    assert abs(len(heard) / 16000 - 1) < 0.05


def test_the_bars_follow_how_loud_the_note_is():
    quiet_then_loud = np.concatenate([np.full(1000, 0.01), np.full(1000, 0.5)]).astype(np.float32)
    bars = voice_note.waveform(quiet_then_loud)
    assert len(bars) == voice_note.BARS and bars[0] < 5 and bars[-1] == 100
    assert voice_note.waveform(np.zeros(0, np.float32)) == bytes(voice_note.BARS)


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
