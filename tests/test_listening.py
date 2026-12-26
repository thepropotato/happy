"""Feeds recorded speech through the listening pipeline, mic-free, and checks what comes out."""

import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from happy.speech import listener
from happy.speech.transcriber import Transcriber
from happy.speech.addressing import addressed

CLIPS = Path(__file__).parent / "clips"


def load(name):
    with wave.open(str(CLIPS / name)) as clip:
        return np.frombuffer(clip.readframes(clip.getnframes()), np.int16).astype(np.float32) / 32768


def ears_hearing(audio, **kwargs):
    heard, states = [], []
    ears = listener.Listener("Happy", on_heard=lambda text, how: heard.append((text, how)), on_state=states.append, **kwargs)
    ears.stt = Transcriber()
    ears.fresh_segment()
    worker = threading.Thread(target=ears.run, daemon=True)
    worker.start()
    for start in range(0, len(audio), listener.BLOCK):
        ears.blocks.put(audio[start:start + listener.BLOCK])
    for _ in range(int(1.5 * listener.RATE / listener.BLOCK)):
        ears.blocks.put(np.zeros(listener.BLOCK, np.float32))
    deadline = time.time() + 20
    while ears.blocks.qsize() and time.time() < deadline:
        time.sleep(0.05)
    time.sleep(1.0)
    ears.stopping.set()
    return heard, states


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_name_then_request_is_heard_as_one_request():
    heard, _ = ears_hearing(load("wake.wav"))
    assert heard and heard[0][1] == "wake", heard
    assert "brightness" in heard[0][0].lower() and "happy" not in heard[0][0].lower()


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_name_in_passing_is_ignored():
    heard, states = ears_hearing(load("neg1.wav"))
    assert heard == [] and "listening" not in states


def test_addressed():
    assert addressed("Hey Happy, set the brightness to 20%.", "Happy") == "Hey, set the brightness to 20%."
    assert addressed("Happy. Pause the video.", "Happy") == "Pause the video."
    assert addressed("I was so happy yesterday.", "Happy") is None
    assert addressed("Okay, Happy, what's on my screen?", "Happy") == "Okay, what's on my screen?"
    assert addressed("Happy.", "Happy") == ""


def test_a_greeting_with_the_name_is_answered_whole():
    assert addressed("Hey Happy.", "Happy") == "Hey Happy."
    assert addressed("Hi Happy", "Happy") == "Hi Happy"
    assert addressed("Hello, Happy.", "Happy") == "Hello, Happy."
    assert addressed("Hi Happy, open YouTube.", "Happy") == "Hi, open YouTube."
    assert addressed("Happy, hi.", "Happy") == "hi."


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_name_with_a_pause_after_it_still_wakes():
    heard, _ = ears_hearing(load("wake2.wav"))
    assert heard and "pause" in heard[0][0].lower(), heard


def test_a_name_heard_slightly_wrong_still_counts():
    assert addressed("Hey Damon, pause the video.", "Daemon") == "Hey, pause the video."
    assert addressed("Demon, what is on my screen?", "Daemon") == "what is on my screen?"
    assert addressed("Happi, mute.", "Happy") == "mute."
    assert addressed("Hippie, mute.", "Happy") is None
    assert addressed("Hey Jarvis, lock the screen.", "Happy") is None


def test_a_sentence_that_only_starts_with_the_word_is_not_a_request():
    assert addressed("Happy birthday to you!", "Happy") is None
    assert addressed("Happy new year, everyone.", "Happy") is None
    assert addressed("Happy open chrome", "Happy") == "open chrome"
    assert addressed("Happy", "Happy") == ""


def test_a_greeting_after_the_name_is_a_request():
    assert addressed("Daemon hello", "Daemon") == "hello"
    assert addressed("Daemon, hello.", "Daemon") == "hello."


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_the_name_is_acknowledged_while_the_sentence_is_still_going():
    """The chime comes when the name is heard, before the request has finished."""
    audio = load("wake.wav")
    heard, states = [], []
    ears = listener.Listener("Happy", on_heard=lambda text, how: heard.append(text), on_state=states.append)
    ears.stt = Transcriber()
    ears.fresh_segment()
    fed = 0.0
    woke_at = None
    for start in range(0, len(audio), listener.BLOCK):
        ears.overhear(audio[start:start + listener.BLOCK], ears.mode)
        fed += listener.BLOCK / listener.RATE
        if woke_at is None and "listening" in states:
            woke_at = fed
    speech_ends = len(np.trim_zeros(audio, "b")) / listener.RATE
    assert woke_at is not None and woke_at < speech_ends - 1.0, (woke_at, speech_ends)


def talking_over(audio, echo=lambda text: False, headphones=False, stt=None, wake=True):
    """Feeds audio to a listener that believes Happy is speaking: on headphones, or with echo cancellation on."""
    paused, said = [], []
    ears = listener.Listener("Happy", wake=wake, on_barge=lambda: paused.append(True),
                             on_cut_in=lambda text, leaky: said.append(listener.meaning(text, "Happy", leaky)), echo=echo)
    ears.stt = stt or Transcriber()
    ears.mic = None if headphones else object()
    listener.on_headphones, real = (lambda: headphones), listener.on_headphones
    try:
        ears.deaf.set()
        ears.fresh_segment()
        silence = np.zeros(listener.BLOCK * 15, np.float32)
        for chunk in (audio, silence):
            for start in range(0, len(chunk), listener.BLOCK):
                ears.overhear(chunk[start:start + listener.BLOCK], ears.mode)
    finally:
        listener.on_headphones = real
    return paused, said


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_talking_over_happy_by_name_pauses_him_and_is_a_request():
    paused, said = talking_over(load("wake2.wav"))
    assert paused and said and said[0][0] == "request" and "pause" in said[0][1].lower(), (paused, said)


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_on_headphones_talking_over_happy_needs_no_name():
    paused, said = talking_over(load("neg1.wav"), headphones=True)
    assert paused and said and said[0][0] == "request", (paused, said)


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_through_echo_cancellation_talking_back_needs_no_name():
    # TALKING BACK TO HIM NEEDS NO NAME.
    paused, said = talking_over(load("neg1.wav"))
    assert paused and said and said[0][0] == "request", (paused, said)


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_through_echo_cancellation_stray_fragments_do_not_start_a_turn():
    # WHAT HIS OWN VOICE LEAKING PAST THE ECHO CANCELLATION LOOKS LIKE.
    for fragment in ("I think.", "Cold, cold, cold.", "Ah, click on."):
        paused, said = talking_over(load("wake2.wav"), stt=lambda audio: fragment)
        assert not paused and said == [("carry on", "")], (fragment, paused, said)


def test_his_own_words_misheard_still_count_as_his():
    # LEAKED FRAGMENTS THROUGH A LAPTOP'S SPEAKERS WITH ECHO CANCELLATION ON.
    spoken = ["Shopify's help page says you need another payment method on file, like a card or PayPal, before you can delete the first.",
              "If you want the old card gone, add a replacement first.",
              "Then go to Settings, then Billing, then the billing profile, and delete the old one from its menu."]
    assert listener.echoes("Replacement third.", spoken)
    assert listener.echoes("Then go to settings then billing", spoken)
    for theirs in ("What do you mean?", "Can you say that again?", "I thought you said", "No, I meant the other store", "What about PayPal?", "And I bet that one might speed up."):
        assert not listener.echoes(theirs, spoken), theirs


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_a_sound_with_no_words_in_it_does_not_pause_him():
    # TYPING PASSES THE VOICE DETECTOR, SO ONLY A TRANSCRIPT WITH WORDS MAY PAUSE HIM.
    for headphones in (False, True):
        paused, said = talking_over(load("wake2.wav"), headphones=headphones, stt=lambda audio: "")
        assert not paused and not said, (headphones, paused, said)


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_stray_words_through_echo_cancellation_do_not_pause_him():
    paused, said = talking_over(load("wake2.wav"), stt=lambda audio: "Ah, click on.")
    assert not paused and said == [("carry on", "")], (paused, said)


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_with_the_name_off_nothing_said_in_the_room_reaches_him_while_he_talks():
    for headphones in (False, True):
        assert talking_over(load("wake2.wav"), headphones=headphones, wake=False) == ([], [])


def test_with_the_name_off_only_the_key_opens_the_microphone():
    ears = listener.Listener("Happy", wake=False)
    ears.listen_now(announce=False)
    assert ears.mode == "idle"
    ears.carry_on()
    assert ears.mode == "idle"
    ears.key_down()
    assert ears.mode == "key"
    ears.wake_enabled = True
    ears.cancel()
    ears.carry_on()
    assert ears.mode == "carrying"


def test_noise_does_not_pause_happy():
    hiss = (np.random.default_rng(1).standard_normal(listener.RATE * 3) * 0.02).astype(np.float32)
    paused, said = talking_over(hiss)
    assert not paused and not said


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_his_own_words_coming_back_only_pause_him():
    paused, said = talking_over(load("wake2.wav"), echo=lambda text: True)
    assert said and said[0][0] == "carry on", (paused, said)


def test_what_words_said_over_happy_ask_of_him():
    assert listener.meaning("Yeah.", "Happy") == ("carry on", "")
    assert listener.meaning("Okay, okay.", "Happy") == ("carry on", "")
    assert listener.meaning("Mm-hmm, right.", "Happy") == ("carry on", "")
    assert listener.meaning("Go on.", "Happy") == ("carry on", "")
    assert listener.meaning("", "Happy") == ("carry on", "")
    assert listener.meaning("Stop.", "Happy") == ("stop", "")
    assert listener.meaning("Okay, stop.", "Happy") == ("stop", "")
    assert listener.meaning("Happy, stop.", "Happy") == ("stop", "")
    assert listener.meaning("Thank you.", "Happy") == ("stop", "")
    assert listener.meaning("Wait.", "Happy") == ("wait", "")
    assert listener.meaning("Hold on.", "Happy") == ("wait", "")
    assert listener.meaning("Happy.", "Happy") == ("wait", "")
    assert listener.meaning("What does crore mean?", "Happy") == ("request", "What does crore mean?")
    assert listener.meaning("Happy, what does crore mean?", "Happy") == ("request", "what does crore mean?")
    assert listener.meaning("Hi.", "Happy") == ("request", "Hi.")
    assert listener.meaning("The.", "Happy") == ("request", "The.")
    assert listener.meaning("Hey Happy.", "Happy") == ("request", "Hey Happy.")
    assert listener.meaning("What does crore mean?", "Happy", leaky=True) == ("request", "What does crore mean?")
    assert listener.meaning("Happy, what does crore mean?", "Happy", leaky=True) == ("request", "what does crore mean?")


def test_a_short_word_after_the_name_is_answered():
    heard, states = [], []
    ears = listener.Listener("Happy", on_heard=lambda text, how: heard.append((text, how)), on_state=states.append)
    for word in ("Hi,", "Ok.", "No.", "The."):
        ears.stt = lambda audio, word=word: word
        ears.finish(np.zeros(10, np.float32), "follow")
    assert heard == [("Hi,", "follow"), ("Ok.", "follow"), ("No.", "follow"), ("The.", "follow")] and "missed" not in states


def test_once_the_chime_has_played_the_sentence_is_a_request():
    heard = []
    ears = listener.Listener("Sam", on_heard=lambda text, how: heard.append((text, how)), on_state=lambda state: None)
    for said in ("Sam sing a rhyme.", "Sam the weather today", "Some, what time is it?"):
        ears.stt = lambda audio, said=said: said
        ears.finish(np.zeros(10, np.float32), "woken")
    assert heard == [("sing a rhyme.", "wake"), ("the weather today", "wake"), ("Some, what time is it?", "wake")]


def test_the_name_in_passing_without_the_chime_is_still_ignored():
    heard = []
    ears = listener.Listener("Sam", on_heard=lambda text, how: heard.append((text, how)), on_state=lambda state: None)
    ears.stt = lambda audio: "Sam said he would come over later."
    ears.finish(np.zeros(10, np.float32), "overheard")
    assert heard == []


class Cancelled:
    engine = None


def stalled(monkeypatch, asleep=False, allowed=True):
    """Ears on a Mac microphone through echo cancellation, reopened as open_mic would choose, without any sound."""
    monkeypatch.setattr(listener, "STALLED", 0.0)
    monkeypatch.setattr(listener, "screen_asleep", lambda: asleep)
    monkeypatch.setattr(listener, "mic_allowed", lambda: allowed)
    opened = []

    def reopen():
        ears.mic = None if ears.plain_on == ears.opened_on else Cancelled()
        opened.append("plain" if ears.mic is None else "cancelled")

    ears = listener.Listener("Happy", refresh_devices=reopen)
    ears.mic, ears.opened_on = Cancelled(), "MacBook Pro Microphone"
    return ears, opened


def test_a_microphone_that_stops_handing_over_sound_is_reopened(monkeypatch):
    ears, opened = stalled(monkeypatch)
    monkeypatch.setattr(listener, "STALLED", 0.3)
    ears.fresh_segment()
    threading.Thread(target=ears.run, daemon=True).start()
    time.sleep(1.0)
    ears.stopping.set()
    assert opened


def test_echo_cancellation_that_never_worked_on_a_mic_gives_way_to_a_plain_stream(monkeypatch):
    ears, opened = stalled(monkeypatch)
    ears.revive(2)
    assert opened == ["plain"]


def test_echo_cancellation_that_worked_is_kept_when_the_mic_stalls(monkeypatch):
    ears, opened = stalled(monkeypatch)
    ears.cancelled_on.add(ears.opened_on)
    ears.revive(2)
    assert opened == ["cancelled"] and ears.plain_on is None
    # ONLY AFTER SEVERAL REOPENINGS WITHOUT A SOUND IS THE PLAIN STREAM TRIED, AND WHEN THAT IS SILENT TOO, BACK AGAIN.
    for _ in range(4):
        ears.revive(2)
    assert opened == ["cancelled", "cancelled", "cancelled", "plain", "cancelled"]


def test_a_mac_asleep_never_costs_the_mic_its_echo_cancellation(monkeypatch, caplog):
    for state in ({"asleep": True}, {"allowed": False}):
        ears, opened = stalled(monkeypatch, **state)
        for _ in range(5):
            ears.revive(2)
        # ONE REOPENING, THEN A LONG WAIT.
        assert opened == ["cancelled"] and ears.plain_on is None and ears.barren == 0
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_a_silent_mic_is_reopened_less_and_less_often_and_reported_once(monkeypatch, caplog):
    ears, opened = stalled(monkeypatch)
    monkeypatch.setattr(listener, "STALLED", 2.0)
    now = [0.0]
    monkeypatch.setattr(listener.time, "monotonic", lambda: now[0])
    while now[0] < 120:
        ears.revive(now[0])
        now[0] += 1
    assert 5 <= len(opened) <= 10
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1


def test_a_request_that_goes_wrong_does_not_end_the_listening(monkeypatch):
    ears, _ = stalled(monkeypatch)
    monkeypatch.setattr(listener, "STALLED", 60)
    ears.fresh_segment()
    tried = []

    def finish(audio, how):
        tried.append(how)
        raise TypeError("one request gone wrong")

    ears.finish = finish
    worker = threading.Thread(target=ears.run, daemon=True)
    worker.start()
    for _ in range(2):
        with ears.lock:
            ears.mode = "finishing"
        ears.blocks.put(np.zeros(listener.BLOCK, np.float32))
        time.sleep(0.4)
    assert tried == ["key", "key"] and worker.is_alive()
    ears.stopping.set()


def test_a_pause_after_a_hanging_word_is_waited_out():
    assert listener.hanging("Can you search for, um") == listener.THINKING_SILENCE
    assert listener.hanging("Find me a movie that is") == listener.THINKING_SILENCE
    assert listener.hanging("Please call it") == listener.UNSURE_SILENCE
    assert listener.hanging("Close this tab.") == listener.TRAILING_SILENCE


def test_a_greeting_and_the_name_alone_waits_for_the_request():
    assert listener.greeting_only("Hey Happy.", "Happy")
    assert listener.greeting_only("hi happy", "Happy")
    assert not listener.greeting_only("Hey, open YouTube.", "Happy")


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
@pytest.mark.parametrize("pause", [1.5, 3.0])
def test_the_name_then_a_pause_then_the_request_is_one_request(pause):
    """'Hey Happy', a pause, then the request: the request is what goes through, not the greeting."""
    clip = load("wake.wav")
    # "HEY HAPPY" IS OVER BY 1.8S IN THIS CLIP, AND "SET THE BRIGHTNESS" STARTS JUST AFTER.
    cut = int(1.8 * listener.RATE)
    gap = np.zeros(int(pause * listener.RATE), np.float32)
    heard, _ = ears_hearing(np.concatenate([clip[:cut], gap, clip[cut:]]))
    assert len(heard) == 1 and "brightness" in heard[0][0].lower(), heard


def test_a_nod_and_a_remark_is_not_a_request():
    """Happy's own words coming back through headphones do not cut him off."""
    assert listener.meaning("Yeah, they're talking.", "Happy") == ("carry on", "")
    assert listener.meaning("Yeah, you're right.", "Happy") == ("carry on", "")
    assert listener.meaning("You're right.", "Happy") == ("carry on", "")
    assert listener.meaning("Yeah, open YouTube.", "Happy") == ("request", "Yeah, open YouTube.")
    assert listener.meaning("Okay, what about Tumbbad?", "Happy")[0] == "request"
    assert listener.meaning("Yeah, but I have already watched all of these films.", "Happy")[0] == "request"
    assert listener.meaning("Happy, they're talking.", "Happy")[0] == "request"


def carrying_on(audio):
    heard, states, resumed = [], [], []
    ears = listener.Listener("Happy", on_heard=lambda text, how: heard.append((text, how)), on_state=states.append,
                             on_resumed=lambda: resumed.append(time.monotonic()))
    ears.stt = Transcriber()
    ears.fresh_segment()
    ears.carry_on()
    worker = threading.Thread(target=ears.run, daemon=True)
    worker.start()
    for start in range(0, len(audio), listener.BLOCK):
        ears.blocks.put(audio[start:start + listener.BLOCK])
    deadline = time.time() + 20
    while ears.blocks.qsize() and time.time() < deadline:
        time.sleep(0.05)
    time.sleep(1.0)
    ears.stopping.set()
    return heard, states, resumed, ears


@pytest.mark.skipif(not CLIPS.exists(), reason="no recorded clips")
def test_talking_again_soon_after_a_request_carries_it_on():
    silence = np.zeros(int(0.5 * listener.RATE), np.float32)
    heard, states, resumed, _ = carrying_on(np.concatenate([silence, load("wake.wav"), np.zeros(2 * listener.RATE, np.float32)]))
    assert len(resumed) == 1 and len(heard) == 1 and heard[0][1] == "carried" and "brightness" in heard[0][0].lower(), heard
    # NOTHING ON THE FACE CHANGES WHILE HE WAITS TO SEE IF THEY GO ON.
    assert "idle" not in states and "listening" not in states


def test_silence_after_a_request_leaves_it_as_it_was():
    hush = np.random.default_rng(0).normal(0, 0.001, int((listener.CARRY_ON_FOR + 0.5) * listener.RATE)).astype(np.float32)
    heard, states, resumed, ears = carrying_on(hush)
    assert heard == [] and resumed == [] and states == [] and ears.mode == "idle"


def test_once_he_answers_what_follows_is_not_carried_on():
    ears = listener.Listener("Happy")
    ears.carry_on()
    ears.stop_carrying()
    assert ears.mode == "idle"
    ears.carry_on()
    ears.resumed = True
    ears.stop_carrying()
    assert ears.mode == "carrying"
