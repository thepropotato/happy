"""Runs the voice against a fake sound card: sentences queue, play, report levels and can be cut off."""

import threading
import time

import numpy as np
import pytest

from happy.speech import speaker as voice


class FakeCard:
    """Pulls audio from the callback in real time, like a sound card would."""

    played = []

    def __init__(self, samplerate, channels, dtype, blocksize, callback, device=None):
        self.rate, self.block, self.callback = samplerate, blocksize, callback
        self.running = False

    def start(self):
        self.running = True
        threading.Thread(target=self.pump, daemon=True).start()

    def pump(self):
        out = np.zeros((self.block, 1), np.float32)
        while self.running:
            self.callback(out, self.block, None, None)
            FakeCard.played.append(float(np.abs(out).max()))
            time.sleep(self.block / self.rate)

    def stop(self):
        self.running = False

    def close(self):
        pass


@pytest.fixture(scope="module")
def spoken():
    voice.sd.OutputStream = FakeCard
    levels, talking = [], []
    speaker = voice.Speaker("alba", on_level=levels.append, on_speaking=talking.append)
    speaker.start()
    return speaker, levels, talking


def test_speaks_then_goes_quiet(spoken):
    speaker, levels, talking = spoken
    FakeCard.played.clear()
    started = time.monotonic()
    speaker.say("Brightness at twenty.")
    while max(FakeCard.played or [0]) < 0.01 and time.monotonic() - started < 5:
        time.sleep(0.01)
    first_sound = time.monotonic() - started
    speaker.wait(10)
    time.sleep(0.4)
    assert first_sound < 1.0, first_sound
    assert max(levels) > 0.01
    assert talking[:1] == [True] and talking[-1] is False


def test_stop_cuts_it_off_and_hands_back_what_was_not_heard(spoken):
    speaker, _, _ = spoken
    speaker.say("This is a long sentence that should never be heard to the end because someone talks over it.")
    speaker.say("And this one should never start.")
    time.sleep(0.5)
    unheard = speaker.stop()
    time.sleep(0.3)
    assert speaker.idle()
    assert unheard == ["This is a long sentence that should never be heard to the end because someone talks over it.",
                       "And this one should never start."]


def wait_for_sound(speaker, seconds=5):
    ends = time.monotonic() + seconds
    while max(FakeCard.played[-3:] or [0]) < 0.01 and time.monotonic() < ends:
        time.sleep(0.01)


def test_a_pause_keeps_the_place_and_resumes(spoken):
    speaker, _, _ = spoken
    speaker.stop()
    FakeCard.played.clear()
    speaker.say("One sentence that is long enough to pause somewhere in the middle of it, comfortably.")
    wait_for_sound(speaker)
    speaker.pause()
    time.sleep(0.3)
    FakeCard.played.clear()
    time.sleep(0.4)
    assert speaker.paused() and max(FakeCard.played) == 0.0 and not speaker.idle()
    speaker.resume()
    wait_for_sound(speaker)
    assert not speaker.paused() and max(FakeCard.played[-3:]) > 0.01
    speaker.wait(20)
    assert speaker.idle() and speaker.stop() == []


def test_a_long_pause_goes_back_to_the_start_of_the_sentence(spoken, monkeypatch):
    speaker, _, _ = spoken
    speaker.stop()
    monkeypatch.setattr(voice, "REWIND_AFTER", 0.2)
    speaker.say("A sentence that will be said again from its very first word after the pause.")
    wait_for_sound(speaker)
    time.sleep(0.6)
    speaker.pause()
    time.sleep(0.4)
    with speaker.audio_lock:
        left = sum(len(chunk) for line, chunk in speaker.audio if chunk is not None)
        whole = sum(len(chunk) for chunk in speaker.made[speaker.playing])
    speaker.resume()
    with speaker.audio_lock:
        again = sum(len(chunk) for line, chunk in speaker.audio if chunk is not None)
    assert left < whole and again >= whole, (left, whole, again)
    speaker.stop()


def test_a_finished_sentence_is_not_handed_back(spoken):
    speaker, _, _ = spoken
    speaker.stop()
    speaker.say("Short one.")
    speaker.wait(10)
    speaker.say("A second sentence, long enough to still be playing when it is stopped right now.")
    wait_for_sound(speaker)
    assert speaker.stop() == ["A second sentence, long enough to still be playing when it is stopped right now."]


def test_nothing_unspeakable_is_queued(spoken):
    speaker, _, _ = spoken
    assert speaker.say("https://example.com/a/b") == "the link on screen"
    speaker.stop()
    assert speaker.say("**") == ""


def test_a_wake_up_before_the_voice_has_loaded_is_silent():
    speaker = voice.Speaker("alba")
    speaker.blip()
    assert not speaker.audio


def test_the_wake_chime_is_not_happy_talking(spoken):
    speaker, _, talking = spoken
    speaker.stop()
    time.sleep(0.4)
    talking.clear()
    speaker.blip()
    time.sleep(0.8)
    assert True not in talking, talking


class SlowCard(FakeCard):
    """A sound card that takes a moment to start, as Windows' did when the speaker had gone quiet."""

    def start(self):
        self.running = True
        threading.Thread(target=lambda: (time.sleep(0.6), self.pump()), daemon=True).start()


def test_a_chime_played_late_is_still_not_happy_talking(monkeypatch):
    # ON WINDOWS THE CHIME CAME OUT LATE AND COUNTED AS TALKING, WHICH DEAFENED THE MICROPHONE MID-REQUEST.
    monkeypatch.setattr(voice.sd, "OutputStream", SlowCard)
    talking = []
    speaker = voice.Speaker("alba", on_speaking=talking.append)
    speaker.rate = 24000
    threading.Thread(target=speaker.housekeep, daemon=True).start()
    speaker.blip()
    time.sleep(1.4)
    assert not speaker.audio and speaker.last_sound > 0
    assert True not in talking, talking


class DeadCard(FakeCard):
    """The first card opened goes silent at once, as a stream did when the sound devices were reloaded under it."""

    opened = 0

    def start(self):
        DeadCard.opened += 1
        if DeadCard.opened > 1:
            super().start()


def test_a_speaker_that_stops_asking_for_sound_is_opened_again(monkeypatch):
    monkeypatch.setattr(voice.sd, "OutputStream", DeadCard)
    talking = []
    speaker = voice.Speaker("alba", on_speaking=talking.append)
    speaker.rate = 24000
    threading.Thread(target=speaker.housekeep, daemon=True).start()
    speaker.blip()
    deadline = time.monotonic() + 4
    while speaker.audio and time.monotonic() < deadline:
        time.sleep(0.05)
    assert DeadCard.opened == 2 and not speaker.audio
    assert True not in talking, talking


def test_quote_marks_and_stretched_letters_are_not_handed_to_the_voice():
    from happy.speech.spoken_text import speakable

    assert speakable("It says, “Okiee okie.”") == "It says, Okiee okie."
    assert speakable('She said "Bruuu, sooo good"') == "She said Bru, so good"
    assert speakable("World War III, don't") == "World War III, don't"


@pytest.mark.parametrize(("text", "expected"), [
    ("Read https://example.com/a", "Read the link on screen"),
    ("Read https://a.com, https://b.org and https://c.net", "Read the links on screen"),
    ("Visit google.com and docs.python.org", "Visit Google and Python"),
    ("See [Google](https://google.com)", "See Google"),
    ("Answer.\n\nSources:\n- https://a.com\n- https://b.org", "Answer."),
    ("Answer.\nReferences:\n- google.com", "Answer."),
    ("Answer.\nLinks:\n- https://a.com", "Answer."),
    ("Answer.\nRead more:\n- https://a.com", "Answer."),
    ("Here: https://example.com", ""),
    ("[1] [2] [1,2] ^1", ""),
    ("2026-12-08", "eight December twenty twenty six"),
    ("Use 3-5 or 10-20 items", "Use three to five or ten to twenty items"),
    ("$5.", "five dollars."),
    ("₹7, thanks", "seven rupees, thanks"),
    ("€8.", "eight euros."),
    ("£9, thanks", "nine pounds, thanks"),
    ("~10 min", "about ten minutes"),
    ("+91 98765 43210", "plus nine one, nine eight seven six five, four three two one zero"),
    ("98765-43210", "nine eight seven six five, four three two one zero"),
    ("32°F", "thirty two degrees Fahrenheit"),
    ("5 km, 2 kg, 3 cm, 4 mm, 1 m, 2 g", "five kilometers, two kilograms, three centimeters, four millimeters, one meter, two grams"),
    ("200 ml, 1 l, 4 GB, 5 MB", "two hundred milliliters, one liter, four gigabytes, five megabytes"),
    ("1 min, 2 hr, 3 hrs, 4 sec", "one minute, two hours, three hours, four seconds"),
    ("1.5x", "one point five times"),
    ("24/7 and and/or", "twenty four seven and and or"),
    ("1/2, 1/4, 3/4", "half, a quarter, three quarters"),
    ("@name and @all", "name and everyone"),
    ("Before\n---\nAfter", "Before After"),
    ("| A | B |\n|---|---|\n| x | y |", "(the table is on screen)"),
    ("`git pull`", "git pull"),
    ("`git pull --rebase`", "the command on screen"),
    ("`one two three four five`", "the command on screen"),
    ("happy/speech/speaker.py and config.toml", "speaker P Y and config TOML"),
    ("v1.1.6", "version one point one point six"),
    ("a1b2c3d", "a commit"),
    ("a1b2c3d4e5f6789012345678901234567890abcd", "a commit"),
    ("abcDEFg12345678901234", "the key on screen"),
    ("sk-test1234 ghp_test1234 xox-test1234", "the key on screen the key on screen the key on screen"),
])
def test_speakable_makes_reply_natural_without_reading_markup(text, expected):
    from happy.speech.spoken_text import speakable

    assert speakable(text) == expected


def test_a_long_run_without_a_break_is_said_in_pieces_the_voice_can_manage():
    run_on = " ".join(["word"] * 70)
    parts = voice.pieces(run_on)
    assert len(parts) == 3 and all(len(p.split()) <= voice.LONGEST_PIECE for p in parts)
    assert " ".join(parts) == run_on
    assert voice.pieces("Hello there. How are you?") == ["Hello there.", "How are you?"]


def test_a_tool_that_hung_is_not_quoted_back():
    import subprocess

    from happy.tools import plainly

    hung = subprocess.TimeoutExpired(["osascript", "-e", 'tell application "Google Chrome"\n set out to ""\nend tell'], 15)
    said = plainly(hung)
    assert "tell application" not in said and "15 seconds" in said
