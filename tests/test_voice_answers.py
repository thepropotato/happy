"""A voice note from their phone is heard before it is acted on, and answered with a voice note when that is wanted."""

import asyncio
import threading
import types

import numpy as np

from happy import app, config
from happy.speech import voice_note


class Chat:
    def __init__(self, voice_replies=None, path="note.ogg"):
        self.settings = {} if voice_replies is None else {"whatsapp.voice_replies": voice_replies}
        self.path, self.answers, self.spoken = path, [], []
        self.said = threading.Event()

    def sound(self, request):
        return self.path

    def answer(self, text, to=None, failed=False):
        self.answers.append((text, to and to["id"], failed))
        return True

    def speak(self, samples, rate, to=None):
        self.spoken.append((len(samples), rate, to["id"]))
        self.said.set()
        return True


class Voice:
    def render(self, text):
        self.text = text
        return np.zeros(24000, np.float32), 24000


def happy(chat, heard="what's the weather"):
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), types.SimpleNamespace())
    one.chat, one.speaker = chat, Voice()
    one.listener = types.SimpleNamespace(stt=lambda samples: heard)
    return one


def test_a_voice_note_is_heard_into_words(monkeypatch):
    monkeypatch.setattr(voice_note, "read", lambda path: np.zeros(16000 * 3, np.float32))
    chat = Chat()
    one = happy(chat)
    request = {"id": "v1", "voice": True, "text": ""}
    assert one.voice_note_heard(request)
    assert request["text"] == "what's the weather" and request["seconds"] == 3
    assert chat.answers == []


def test_a_voice_note_with_no_words_in_it_is_said_so_and_not_acted_on(monkeypatch):
    monkeypatch.setattr(voice_note, "read", lambda path: np.zeros(16000, np.float32))
    chat = Chat()
    assert not happy(chat, heard="").voice_note_heard({"id": "v1", "voice": True, "text": ""})
    assert chat.answers[0][1:] == ("v1", True) and "couldn't make out" in chat.answers[0][0]


def test_a_voice_note_that_could_not_be_fetched_is_said_so():
    chat = Chat(path=None)
    assert not happy(chat).voice_note_heard({"id": "v1", "voice": True, "text": ""})
    assert "couldn't get that voice note" in chat.answers[0][0]


def answered(monkeypatch, chat, request, failed=False):
    monkeypatch.setattr(config, "Config", lambda: types.SimpleNamespace(get=lambda key, default=None: chat.settings.get(key, default)))
    one = happy(chat)
    one.asked = request
    asyncio.run(one.answer_phone("It's 22 degrees.", "whatsapp", failed))
    return one


def test_a_voice_note_is_answered_in_writing_then_by_voice(monkeypatch):
    chat = Chat()
    one = answered(monkeypatch, chat, {"id": "v1", "voice": True, "text": "weather"})
    assert chat.said.wait(5)
    assert chat.answers == [("It's 22 degrees.", "v1", False)]
    assert chat.spoken == [(24000, 24000, "v1")] and one.speaker.text == "It's 22 degrees."


def test_no_voice_back_when_it_is_turned_off_for_typed_words_or_a_failure(monkeypatch):
    for chat, request, failed in ((Chat(voice_replies=False), {"id": "v1", "voice": True, "text": "x"}, False),
                                  (Chat(), {"id": "q1", "text": "x"}, False),
                                  (Chat(), {"id": "v1", "voice": True, "text": "x"}, True)):
        answered(monkeypatch, chat, request, failed)
        assert not chat.said.wait(0.3) and len(chat.answers) == 1


def test_a_long_answer_is_spoken_only_up_to_a_sentence_end():
    chat = Chat()
    one = happy(chat)
    long = " ".join(f"Sentence number {n} is here." for n in range(100))
    one.speak_back(long, {"id": "v1"}, chat)
    assert len(one.speaker.text.split()) <= app.VOICE_NOTE_WORDS and one.speaker.text.endswith(".")
