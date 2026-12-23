"""On macOS the voice plays through the echo-cancelled microphone's own engine: a second sound stream beside it stops that
engine dead, and with it the echo cancelling that lets someone talk over Happy on the laptop's own speakers."""

import sys
import threading
import time

import numpy as np
import pytest

from happy.speech import microphone
from happy.speech import speaker as voice


class Card:
    """The sound library's stream, which must not be opened while an echo-cancelled engine runs."""

    opened = []

    def __init__(self, samplerate, channels, dtype, blocksize, callback, device=None):
        Card.opened.append(self)
        self.stopped = False

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def close(self):
        pass


class Engine:
    """The echo-cancelled microphone, as far as the speaker sees it."""

    def __init__(self):
        self.scheduled = []
        self.up = True
        self.revived = 0

    def running(self):
        return self.up

    def revive(self):
        self.revived += 1
        self.up = True

    def player(self, rate):
        return Node(self), object()


class Node:
    def __init__(self, engine):
        self.engine = engine

    def scheduleBuffer_completionHandler_(self, block, done):
        self.engine.scheduled.append(block)
        threading.Timer(0.01, done).start()


@pytest.fixture
def speaker(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(voice.sd, "OutputStream", Card)
    monkeypatch.setattr(microphone, "current", None)
    monkeypatch.setattr(microphone, "watchers", [])
    Card.opened.clear()
    made = voice.Speaker("alba")
    made.rate = 24000
    monkeypatch.setattr(made, "follow_output", lambda: None)
    yield made
    made.drop_stream()


@pytest.fixture
def blocks(monkeypatch):
    """The buffers the engine is handed, without AVFoundation: each is the samples the speaker filled."""
    import types

    fake = types.SimpleNamespace(AVAudioPCMBuffer=types.SimpleNamespace(alloc=lambda: Buffer()))
    monkeypatch.setitem(sys.modules, "AVFoundation", fake)


class Buffer:
    def initWithPCMFormat_frameCapacity_(self, shape, frames):
        self.samples = np.zeros(frames, np.float32)
        return self

    def setFrameLength_(self, frames):
        pass

    def floatChannelData(self):
        return [Samples(self.samples)]


class Samples:
    def __init__(self, samples):
        self.samples = samples

    def as_buffer(self, count):
        return memoryview(self.samples)


def test_with_an_echo_cancelled_microphone_the_voice_plays_through_its_engine(speaker, blocks):
    engine = Engine()
    microphone.announce(engine)
    speaker.play(np.full(2400, 0.5, np.float32), line=None)
    deadline = time.monotonic() + 2
    while not any(b.samples.any() for b in engine.scheduled) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert Card.opened == [] and isinstance(speaker.stream, microphone.EngineOutput)
    assert any(np.allclose(b.samples[b.samples != 0], 0.5) for b in engine.scheduled if b.samples.any())


def test_without_one_the_voice_plays_through_the_speaker_as_before(speaker):
    speaker.play(np.full(2400, 0.5, np.float32), line=None)
    assert len(Card.opened) == 1 and speaker.stream is Card.opened[0]


def test_an_echo_cancelled_microphone_starting_takes_the_voice_off_the_speaker(speaker):
    speaker.play(np.full(2400, 0.5, np.float32), line=None)
    card = speaker.stream
    microphone.announce(Engine())
    assert card.stopped and speaker.stream is None


def test_the_engine_closing_moves_the_voice_back(speaker, blocks):
    microphone.announce(Engine())
    speaker.play(np.full(2400, 0.5, np.float32), line=None)
    assert isinstance(speaker.stream, microphone.EngineOutput)
    microphone.announce(None)
    assert speaker.stream is None


def test_an_engine_the_system_stopped_is_started_again_before_more_is_played(speaker, blocks):
    engine = Engine()
    engine.up = False
    microphone.announce(engine)
    speaker.play(np.full(2400, 0.5, np.float32), line=None)
    deadline = time.monotonic() + 2
    while not engine.scheduled and time.monotonic() < deadline:
        time.sleep(0.01)
    assert engine.revived >= 1 and engine.scheduled


@pytest.mark.skipif(sys.platform != "darwin", reason="reads macOS's output device")
def test_a_speaker_picked_in_settings_that_is_not_the_system_output_keeps_its_own_stream(speaker, monkeypatch):
    from happy.system import macos

    monkeypatch.setattr(macos, "output_device", lambda: "MacBook Pro Speakers")
    speaker.device = "Studio Display"
    microphone.announce(Engine())
    assert speaker.echo_cancelled() is None
    speaker.device = "macbook pro speakers"
    assert speaker.echo_cancelled() is microphone.current


def test_an_engine_the_system_stopped_starts_again_with_its_voice_ready_to_play():
    import threading

    class Node:
        playing = 0

        def play(self):
            Node.playing += 1

    class Stopped:
        running = False

        def isRunning(self):
            return self.running

        def startAndReturnError_(self, error):
            self.running = True
            return True, None

    mic = microphone.EchoCancelled.__new__(microphone.EchoCancelled)
    mic.lock, mic.engine, mic.players = threading.Lock(), Stopped(), {24000: (Node(), "format")}
    mic.revive()
    assert mic.engine.running and Node.playing == 1
