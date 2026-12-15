"""A step macOS stops to ask about is told about at once instead of freezing Happy, carries on once answered, and a
popup a step brought up reaches the model, so a hands-free person never has to find out for themselves."""

import asyncio
import time
import types

import pytest

from happy import app, tools
from happy.system import popups
from happy.tools import coding

ASKING = {"app": "UserNotificationCenter", "text": "“Happy” wants access to control “Google Chrome”.",
          "buttons": ["Don’t Allow", "Allow"], "guarded": True, "id": 77}


@pytest.fixture
def registered(monkeypatch):
    """Tools made for one test, taken away after it."""
    made = []

    def make(fn, **how):
        tools.tool(**how)(fn)
        made.append(fn.__name__)
        return fn

    monkeypatch.setattr(tools, "EVERY", 0.2)
    monkeypatch.setattr(tools, "SETTLE", 0.0)
    monkeypatch.setattr(popups, "snapshot", lambda: set())
    monkeypatch.setattr(popups, "appeared", lambda before: [])
    monkeypatch.setattr(tools, "on_hold", None)
    yield make
    for name in made:
        tools.REGISTRY.pop(name, None)
    tools.waiting.clear()


def test_a_step_stuck_behind_a_prompt_comes_back_at_once_and_says_what_it_asks(registered, monkeypatch):
    def held_up():
        time.sleep(3)
        return "Google Chrome tabs: one"

    registered(held_up)
    monkeypatch.setattr(popups, "prompt", lambda before=None, known=(): ASKING)
    holds = []
    monkeypatch.setattr(tools, "on_hold", lambda name, described, job: holds.append((name, described, job)))

    async def run():
        started = time.monotonic()
        said = await tools.call("held_up", {})
        took = time.monotonic() - started
        finished = await holds[0][2]
        return said, took, finished

    said, took, finished = asyncio.run(run())
    assert took < 1.5
    assert said.startswith("Error: held_up is waiting on a macOS permission prompt")
    assert "control “Google Chrome”" in said and "answer_permission presses their choice" in said
    # THE STEP WAS LEFT RUNNING, AND ITS ANSWER IS THERE FOR CARRYING ON ONCE THE PROMPT IS ANSWERED.
    assert finished == "Google Chrome tabs: one"


def test_a_prompt_left_from_before_the_step_is_not_blamed_on_it(registered, monkeypatch):
    def slow():
        time.sleep(0.7)
        return "fine"

    registered(slow)
    monkeypatch.setattr(popups, "snapshot", lambda: {77})
    monkeypatch.setattr(popups, "windows", lambda: {77: {"owner": "UserNotificationCenter", "box": (0, 0, 400, 200),
                                                         "pid": 1, "level": 0, "title": "", "id": 77}})
    monkeypatch.setattr(popups, "read", lambda window, small=True: {"app": window["owner"], "text": "old", "buttons": []})
    assert asyncio.run(tools.call("slow", {})) == "fine"


def test_a_step_that_never_ends_is_given_up_on(registered, monkeypatch):
    def forever():
        time.sleep(3)

    registered(forever, wait=0.5)
    monkeypatch.setattr(popups, "prompt", lambda before=None, known=(): None)
    said = asyncio.run(tools.call("forever", {}))
    assert said.startswith("Error: forever was still going after 0 seconds")


def test_a_dialog_a_screen_step_brought_up_reaches_the_model(registered, monkeypatch):
    def press():
        return "Pressed cmd+w."

    registered(press, looks=True)
    monkeypatch.setattr(popups, "appeared", lambda before: [
        {"app": "TextEdit", "text": "Do you want to keep this new document?", "buttons": ["Delete", "Cancel", "Save…"],
         "guarded": False, "sheet": True, "id": 5}])
    said = asyncio.run(tools.call("press", {}))
    assert said == ("Pressed cmd+w.\n\nOn screen now: a sheet from TextEdit: “Do you want to keep this new document?” "
                    "(buttons: Delete, Cancel, Save…).")


def test_a_step_that_works_out_of_sight_is_not_looked_after(registered, monkeypatch):
    def weather():
        return "Sunny."

    registered(weather)
    monkeypatch.setattr(popups, "appeared", lambda before: pytest.fail("looked at the screen"))
    assert asyncio.run(tools.call("weather", {})) == "Sunny."


def test_stopping_a_request_stops_its_step(registered, monkeypatch):
    ran = []

    async def sending():
        await asyncio.sleep(2)
        ran.append("sent")

    registered(sending)
    monkeypatch.setattr(popups, "prompt", lambda before=None, known=(): None)

    async def run():
        task = asyncio.create_task(tools.call("sending", {}))
        await asyncio.sleep(0.3)
        task.cancel()
        await asyncio.sleep(2.2)

    asyncio.run(run())
    assert ran == []


def bare_happy():
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), types.SimpleNamespace())
    begun = []
    one.begin = lambda text, how, shown=None, as_is=False: begun.append((text, how, shown, as_is))
    return one, begun


def test_once_the_prompt_is_answered_the_request_carries_on():
    one, begun = bare_happy()

    async def run():
        one.loop = asyncio.get_running_loop()
        one.requests = 3
        one.origin = {"text": "close my youtube tab", "how": "voice", "shown": "close my youtube tab", "asked": None,
                      "n": 3, "at": time.monotonic()}
        job = asyncio.get_running_loop().create_future()
        one.held("browser_tabs", popups.described(ASKING), job)
        job.set_result("Closed 1 tab: YouTube.")
        await asyncio.sleep(0.05)

    asyncio.run(run())
    text, how, shown, as_is = begun[0]
    assert how == "resumed" and as_is and shown == "Carrying on: close my youtube tab"
    assert text.startswith("close my youtube tab\n\n(This request was held up by a macOS permission prompt")
    assert "browser_tabs came back with: Closed 1 tab: YouTube." in text


def test_a_newer_request_means_the_old_one_does_not_carry_on():
    one, begun = bare_happy()

    async def run():
        one.loop = asyncio.get_running_loop()
        one.requests = 4
        origin = {"text": "close my tab", "how": "voice", "shown": "close my tab", "asked": None, "n": 3, "at": time.monotonic()}
        job = asyncio.get_running_loop().create_future()
        job.set_result("Closed.")
        one.unblocked(origin, "browser_tabs", "a prompt", job)

    asyncio.run(run())
    assert begun == []


def test_a_phone_request_carries_on_as_a_phone_request():
    one, begun = bare_happy()
    asked = {"id": "m1", "text": "close my tab"}

    async def run():
        one.loop = asyncio.get_running_loop()
        one.requests = 1
        origin = {"text": "close my tab" + app.PHONE, "how": "whatsapp", "shown": "close my tab", "asked": asked, "n": 1,
                  "at": time.monotonic()}
        job = asyncio.get_running_loop().create_future()
        job.set_result("Closed.")
        one.unblocked(origin, "browser_tabs", "a prompt", job)

    asyncio.run(run())
    assert begun[0][1] == "whatsapp" and one.asked is asked


def hand_off(monkeypatch, tmp_path, shown, made=True):
    monkeypatch.setattr(coding, "installed", lambda: [("claude", "Claude Code", '{cli} "$(cat {file})"')])
    monkeypatch.setattr(coding, "projects_folder", lambda: tmp_path)
    monkeypatch.setattr(coding, "open_terminal", lambda where, command: "/dev/ttys009")
    monkeypatch.setattr(coding, "session_file", lambda: tmp_path / "session.json")
    monkeypatch.setattr(coding.paths, "HOME", tmp_path)
    monkeypatch.setattr(coding.time, "sleep", lambda seconds: None)
    screens = iter(shown)
    monkeypatch.setattr(coding, "screen_of", lambda tty: next(screens, shown[-1]))
    monkeypatch.setattr(coding, "bring_forward", lambda tty: "ok")
    pressed = []
    monkeypatch.setattr(coding.native, "press", pressed.append)
    if not made:
        (tmp_path / "mine").mkdir()
    return pressed


def test_a_folder_happy_just_made_is_trusted_without_asking(monkeypatch, tmp_path):
    pressed = hand_off(monkeypatch, tmp_path, ["Do you trust the files in this folder?", "esc to interrupt"])
    said = coding.hand_off_coding("make a snake game")
    assert pressed == ["return"]
    assert "was told yes" in said


def test_their_own_folder_is_asked_about_first(monkeypatch, tmp_path):
    pressed = hand_off(monkeypatch, tmp_path, ["Do you trust the files in this folder?"], made=False)
    monkeypatch.setattr("happy.tools.apps.locate", lambda name, folders=False: [str(tmp_path / "mine")])
    said = coding.hand_off_coding("fix the tests", folder="mine")
    assert pressed == []
    assert "Ask them" in said and "tell_coding_agent" in said


def test_a_hand_off_that_starts_straight_away_is_left_alone(monkeypatch, tmp_path):
    pressed = hand_off(monkeypatch, tmp_path, ["╭ Claude Code ? for shortcuts"])
    assert coding.hand_off_coding("make a snake game").startswith("Opened Claude Code")
    assert pressed == []


def test_a_prompt_reads_out_plainly():
    assert popups.described(ASKING) == (
        "a macOS permission prompt: ““Happy” wants access to control “Google Chrome”.” (buttons: Don’t Allow, Allow). "
        "Ask the person whether to allow it; answer_permission presses their choice once they say")
    assert popups.described({**ASKING, "app": "SecurityAgent", "text": "Enter your password"}).endswith(
        "Only the person can answer this one, at the computer")


@pytest.mark.parametrize("words, allow, pressed", [
    ("yes allow it", True, True), ("okay go ahead", True, True), ("no, don't allow that", False, True),
    ("no", True, False), ("what is it asking?", True, False), ("what is it asking?", False, False),
])
def test_a_permission_is_answered_only_as_they_said(words, allow, pressed, monkeypatch):
    from happy.tools import screen

    monkeypatch.setattr(tools.asked, "value", words)
    assert (screen.their_say({"allow": allow}) is None) == pressed


def test_answering_the_prompt_hands_back_what_the_held_step_found(monkeypatch):
    from happy.tools import screen

    monkeypatch.setattr(popups, "answer", lambda allow: {**ASKING, "pressed": "Allow"})

    async def run():
        job = asyncio.get_running_loop().create_future()
        tools.holding[77] = ("browser_tabs", job)
        asyncio.get_running_loop().call_later(0.1, job.set_result, "Closed 1 tab: YouTube.")
        try:
            return await screen.answer_permission(True)
        finally:
            tools.holding.clear()

    said = asyncio.run(run())
    assert said.startswith("Pressed Allow on the prompt: ““Happy” wants access to control “Google Chrome”.”")
    assert "browser_tabs, which was waiting on it, came back with: Closed 1 tab: YouTube." in said
