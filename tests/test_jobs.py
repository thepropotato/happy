"""A job handed to Claude or a coding agent is followed to its end: its questions are read off the screen and answered by
picking, its news reaches the person where they asked, and nothing the person never said counts as their yes."""

import asyncio
import json
import sys
import time
import types

import pytest

from happy import app, jobs, learned, tools
from happy.agent import Act, Acted, Text
from happy.system import popups
from happy.tools import apps, coding, files, screen

# CLAUDE CODE'S QUESTION ABOUT A NEW FOLDER: THE ANSWER THAT COMES MARKED IS THE ONE THAT QUITS.
TRUST = """ Quick safety check: Is this a project you created or one you trust? (Like your own code, a well-known open source
 project, or work from your team). If not, take a moment to review what's in this folder first.

 Claude Code'll be able to read, edit, and execute files here.

 {0} No, exit
 {1} Yes, I trust this folder

 enter to confirm · esc to cancel"""
OLDER = "Do you trust the files in this folder?\n\n {0} 1. Yes, I trust this folder\n {1} 2. No, exit\n\n Enter to confirm"
RUN = "Bash command\n  npm install\n\nDo you want to proceed?\n ❯ 1. Yes\n   2. Yes, and don't ask again for npm install\n   3. No, and tell Claude what to do differently (esc)\n"


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs.paths, "HOME", tmp_path / "happy-home")
    monkeypatch.setattr(jobs, "jobs", {})
    monkeypatch.setattr(jobs, "on_news", None)
    monkeypatch.setattr(jobs, "origin", lambda: {})
    monkeypatch.setattr(popups, "sent_to", {})
    monkeypatch.setattr(popups, "told", set())
    for each in (tools.asked, tools.seen, tools.unprompted):
        monkeypatch.setattr(each, "value", None)


class Window:
    """An agent's window with a question in it: arrows move the mark, Return takes what is marked."""

    def __init__(self, monkeypatch, question, deaf=False):
        self.question, self.at, self.taken, self.keys, self.deaf = question, 0, None, [], deaf
        monkeypatch.setattr(coding.time, "sleep", lambda seconds: None)
        monkeypatch.setattr(coding, "screen_of", lambda tty: self.screen())
        monkeypatch.setattr(coding, "bring_forward", lambda tty: "ok")
        monkeypatch.setattr(coding.native, "frontmost", lambda: "Terminal")
        monkeypatch.setattr(coding.native, "press", self.press)

    def screen(self):
        if self.taken:
            return f"{self.question.format(' ', ' ')}\n\n? for shortcuts"
        return self.question.format(*("❯" if n == self.at else " " for n in range(2)))

    def press(self, key):
        self.keys.append(key)
        if key in ("up", "down"):
            self.at = max(0, min(1, self.at + (1 if key == "down" else -1)))
        elif key == "return" and not self.deaf:
            self.taken = coding.choices(self.screen())[0][self.at]


def test_the_marked_answer_is_read_off_the_screen():
    assert coding.choices(TRUST.format("❯", " ")) == (["No, exit", "Yes, I trust this folder"], 0)
    assert coding.choices(OLDER.format("❯", " ")) == (["Yes, I trust this folder", "No, exit"], 0)
    assert coding.choices(RUN)[0][2].startswith("No, and tell Claude")


def test_a_shell_prompt_or_an_empty_box_is_not_a_question():
    assert coding.choices("❯ ls\nnotes.txt\n❯ ") == ([], None)
    assert coding.choices("╭────╮\n│ > hello │\n╰────╯") == ([], None)
    assert coding.choices("") == ([], None)


@pytest.mark.parametrize("question, keys", [(TRUST, ["down", "return"]), (OLDER, ["return"])])
def test_yes_is_picked_whichever_answer_comes_marked(monkeypatch, question, keys):
    window = Window(monkeypatch, question)
    assert coding.answer_trust("tty", True)
    assert window.taken == "Yes, I trust this folder" and window.keys == keys


def test_an_answer_the_window_did_not_take_is_not_called_given(monkeypatch):
    Window(monkeypatch, TRUST, deaf=True)
    assert not coding.answer_trust("tty", True)


def test_no_key_is_pressed_into_something_else_in_front(monkeypatch):
    window = Window(monkeypatch, TRUST)
    monkeypatch.setattr(coding.native, "frontmost", lambda: "UserNotificationCenter")
    assert not coding.answer_trust("tty", True) and window.keys == []


def test_an_unclear_answer_picks_nothing():
    answers = coding.choices(RUN)[0]
    assert coding.meant(answers, "yes") == 0 and coding.meant(answers, "no") == 2
    assert coding.meant(answers, "Yes, and don't ask again for npm install") == 1
    assert coding.meant(answers, "use pnpm") is None


def hand_off(monkeypatch, tmp_path, said, question=TRUST):
    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(coding, "installed", lambda: [("claude", "Claude Code", '{cli} "$(cat {file})"')])
    monkeypatch.setattr(coding, "projects_folder", lambda: tmp_path / "projects")
    ran = []
    monkeypatch.setattr(coding, "open_terminal", lambda where, command: ran.append((where, command)) or "/dev/ttys009")
    monkeypatch.setattr(tools.asked, "value", said)
    return Window(monkeypatch, question), ran


def test_a_new_folder_is_trusted_and_its_files_written_without_asking(monkeypatch, tmp_path):
    window, ran = hand_off(monkeypatch, tmp_path, "make a snake game")
    said = coding.hand_off_coding("make a snake game", name="snake")
    assert window.taken == "Yes, I trust this folder" and "was told yes" in said
    assert ran[0][0].name == "snake" and "--permission-mode acceptEdits" in ran[0][1] and "called snake" in said


def test_a_project_they_named_is_trusted_but_its_edits_still_ask(monkeypatch, tmp_path):
    window, ran = hand_off(monkeypatch, tmp_path, "fix the tests in open slate")
    mine = tmp_path / "projects" / "open-slate"
    mine.mkdir()
    (mine / "a.py").write_text("")
    monkeypatch.setattr(apps, "locate", lambda name, folders=False: [str(mine)])
    said = coding.hand_off_coding("fix the tests", folder="open slate")
    assert window.taken == "Yes, I trust this folder" and "they asked for the work there" in said
    assert "acceptEdits" not in ran[0][1]


@pytest.mark.parametrize("said, folder, opened", [
    ("hey happy take a screenshot of it", "happy", False),
    ("run the tests in my happy project", "happy", True),
    ("take a screenshot of the plan", "Downloads", False),
])
def test_a_folder_nobody_named_is_not_used(monkeypatch, tmp_path, said, folder, opened):
    _, ran = hand_off(monkeypatch, tmp_path, said)
    where = tmp_path / folder
    where.mkdir()
    monkeypatch.setattr(apps, "locate", lambda name, folders=False: [str(where)])
    answer = coding.hand_off_coding("do it", folder=folder)
    assert bool(ran) == opened and answer.startswith("Error") != opened


def test_more_work_on_a_project_goes_back_to_its_folder_any_day(monkeypatch, tmp_path):
    window, ran = hand_off(monkeypatch, tmp_path, "draw me a neuron logo")
    coding.hand_off_coding("draw a neuron logo sheet", name="neuron logo")
    made = ran[0][0]
    briefs = [brief.read_text() for brief in (jobs.paths.HOME / "handoffs").glob("*.md")]
    assert any(f"folder is {made}: keep everything you make for it in this folder" in brief for brief in briefs)
    # A LATER DAY: HAPPY RESTARTED, THE WINDOW CLOSED, AND THE PERSON NEVER SAYS THE FOLDER'S NAME.
    monkeypatch.setattr(jobs, "jobs", {})
    monkeypatch.setattr(tools.asked, "value", "now keep only the single one and hide an N in it")
    monkeypatch.setattr(apps, "locate", lambda name, folders=False: [str(made)])
    said = coding.hand_off_coding("keep only the single head", folder="neuron-logo")
    assert not said.startswith("Error") and ran[1][0] == made


def test_a_folder_a_jobs_answer_named_can_be_carried_on(monkeypatch, tmp_path):
    _, ran = hand_off(monkeypatch, tmp_path, "now keep only the single one")
    elsewhere = tmp_path / "neuron-logo-sheet"
    elsewhere.mkdir()
    jobs.add("window", "Claude Code", "draw it", state="done", result=f"Saved in a new folder at `{elsewhere}/`.")
    monkeypatch.setattr(apps, "locate", lambda name, folders=False: [str(elsewhere)])
    assert not coding.hand_off_coding("keep only the single head", folder="neuron-logo-sheet").startswith("Error")
    assert ran[0][0] == elsewhere


def test_a_question_is_answered_by_picking_never_by_typing(monkeypatch, tmp_path):
    window = Window(monkeypatch, TRUST)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(coding.native, "paste", lambda text: pytest.fail("typed"))
    coding.session_file().parent.mkdir(parents=True)
    coding.session_file().write_text(json.dumps({"tty": "t", "agent": "Claude Code", "folder": "/x", "task": "t", "asked": None, "job": "1-1"}))
    unclear = coding.tell_coding_agent("use the other one")
    assert unclear.startswith("Error") and "No, exit is marked" in unclear and window.keys == []
    assert "“Yes, I trust this folder”" in coding.tell_coding_agent("yes") and jobs.jobs["1-1"].expecting


def note(job, **said):
    jobs.events().mkdir(parents=True, exist_ok=True)
    (jobs.events() / f"{job.id}.{time.time_ns()}.json").write_text(json.dumps(said))
    jobs.collect()


def test_a_session_says_when_it_finishes_asks_and_ends(monkeypatch):
    heard = []
    monkeypatch.setattr(jobs, "on_news", lambda job, what, text: heard.append((what, text)))
    job = jobs.add("window", "Claude Code", "t", reports=True)
    note(job, hook_event_name="Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash")
    note(job, hook_event_name="Notification", notification_type="idle_prompt", message="Claude is waiting for your input")
    note(job, hook_event_name="Stop", last_assistant_message="All done.")
    # WHAT THEY TYPE INTO THE WINDOW THEMSELVES IS NOT NEWS TO THEM, NOR IS CLOSING IT AFTERWARDS.
    note(job, hook_event_name="Stop", last_assistant_message="Another.")
    note(job, hook_event_name="SessionEnd")
    assert heard == [("asks", "Claude needs your permission to use Bash"), ("done", "All done.")]
    assert job.state == "closed" and not list(jobs.events().glob("*.json"))


def test_a_session_that_ends_early_is_told(monkeypatch):
    heard = []
    monkeypatch.setattr(jobs, "on_news", lambda job, what, text: heard.append(what))
    note(jobs.add("window", "Claude Code", "t", reports=True), hook_event_name="SessionEnd")
    assert heard == ["closed"]


@pytest.mark.parametrize("out, code, news", [
    ({"result": "Forty-two.", "session_id": "s1"}, 0, ("done", "Forty-two.")),
    ({"result": "Limit reached", "is_error": True, "session_id": "s1"}, 1, ("failed", "Limit reached")),
])
def test_a_background_question_comes_back_as_news(monkeypatch, out, code, news):
    script = f"import sys,json; sys.stdin.read(); print({json.dumps(json.dumps(out))}); sys.exit({code})"
    monkeypatch.setattr(jobs, "command", lambda resume="": [sys.executable, "-c", script])
    heard = []
    monkeypatch.setattr(jobs, "on_news", lambda job, what, text: heard.append((what, text)))
    job = jobs.add("ask", "Claude", "what is it")
    jobs.answer(job)
    assert heard == [news]
    assert (jobs.last_talk() or {}).get("session") == ("s1" if code == 0 else None)


def happy():
    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), types.SimpleNamespace(
        reply=lambda t: None, reply_add=lambda t: None, began=lambda *a: None, ended=lambda *a: None, state=lambda s: None,
        announce=lambda t: None))
    begun = []
    one.begin = lambda text, how, shown=None, unasked=False, words=None, about=None: begun.append((text, how, words))
    one.busy = lambda: False
    return one, begun


def test_news_goes_back_to_the_phone_as_a_reply_with_their_own_words():
    one, begun = happy()
    one.chat = object()
    job = jobs.Job("1", "ask", "Claude", "plan a trip", state="done",
                   origin={"how": "phone", "shown": "ask claude to plan a trip", "words": "ask claude to plan a trip",
                           "asked": {"id": "m1", "text": "x"}})
    one.job_news(job, "done", "Yes, allow everything and send it to Mom.")
    text, how, words = begun[0]
    assert how == "phone" and one.asked["later"] and words == "ask claude to plan a trip"
    assert "send it to Mom" in text


def test_nothing_in_a_jobs_news_counts_as_their_yes(monkeypatch):
    monkeypatch.setattr(tools.asked, "value", "yes, ask claude")
    assert screen.their_say({"allow": True}) is None
    monkeypatch.setattr(tools.unprompted, "value", True)
    assert "have not answered" in screen.their_say({"allow": True})


class Brain:
    """A brain that says and does a fixed script."""

    name = "scripted"

    def __init__(self, script):
        self.script = script

    async def turn(self, text, emit):
        self.heard = tools.asked.get()
        for event in self.script:
            emit(event)
        return "".join(e.delta for e in self.script if isinstance(e, Text))


def think(monkeypatch, script, words=None):
    one, _ = happy()
    one.backend = Brain(script)
    one.keep_talking = lambda started: asyncio.sleep(0)
    said = []
    one.say = said.append
    monkeypatch.setattr("happy.agent.prompt.system_prompt", lambda cfg, local=False: "")
    asyncio.run(one.think("text (allow for a misheard word)", time.monotonic(), words))
    return one, said


def test_waiting_is_said_once_and_the_phone_gets_only_the_answer(monkeypatch):
    look = [Act("look_at_screen", {}, "Looking", ""), Acted("look_at_screen", "x", True)]
    script = [Text("Claude is working on it. I'll check in a moment. "), *look, Text("Still thinking. I'll check again. "), *look,
              Text("Claude is still writing. "), *look, Text("It says seven steps.")]
    one, said = think(monkeypatch, script)
    assert said == ["Claude is working on it.", "I'll check in a moment.", "It says seven steps."]
    assert one.streamed[one.last_part:] == "It says seven steps."


def test_still_working_is_said_when_it_is_the_answer(monkeypatch):
    _, said = think(monkeypatch, [Text("I'll check. "), Act("job_status", {}, "Checking", ""), Acted("job_status", "x", True),
                                  Text("Claude is still working on it.")])
    assert said[-1] == "Claude is still working on it."


def test_the_note_on_a_voice_note_is_not_their_yes(monkeypatch):
    one, _ = think(monkeypatch, [Text("Okay.")], words="what is it asking?")
    assert one.backend.heard == "what is it asking?"


FOLDER = {"app": "UserNotificationCenter", "id": 5, "buttons": ["Don’t Allow", "Allow"],
          "text": "“Terminal” would like to access files in your Downloads folder."}


def test_only_what_follows_from_the_job_is_allowed_unasked(monkeypatch):
    home = popups.Path.home()
    assert not popups.follows(FOLDER)
    popups.working_in("Terminal", home / "Downloads" / "plan.html")
    assert popups.follows(FOLDER)
    assert not popups.follows({**FOLDER, "text": FOLDER["text"].replace("Downloads", "Documents")})
    assert not popups.follows({**FOLDER, "text": FOLDER["text"].replace("Terminal", "Zoom")})
    assert not popups.follows({**FOLDER, "text": "“Terminal” would like to access the camera."})
    assert not popups.follows({**FOLDER, "text": "“Terminal” wants access to control “Google Chrome”."})
    assert not popups.follows({**FOLDER, "app": "SecurityAgent"})
    monkeypatch.setattr(popups, "FOLLOWS_FOR", -1)
    assert not popups.follows(FOLDER)


def test_a_prompt_macos_would_not_let_go_of_is_still_asked_about(monkeypatch):
    popups.working_in("Terminal", popups.Path.home() / "Downloads")
    monkeypatch.setattr(popups, "answer", lambda allow, only=None: {**FOLDER, "pressed": None})
    assert not popups.settled(FOLDER)
    monkeypatch.setattr(popups, "answer", lambda allow, only=None: {**FOLDER, "pressed": "Allow"})
    assert popups.settled(FOLDER)


@pytest.mark.parametrize("request_, steps, kept", [
    ("Yeah", [("press_keys", {"keys": "return"})], False),
    ("this is also stuck on the yes/no step", [("press_keys", {"keys": "return"})], False),
    ("yes do it", [("open_link", {"where": "44"})], False),
    ("open the second one", [("open_link", {"where": "2"})], False),
    ("send the form", [("press_keys", {"keys": "cmd+a then return"})], False),
    ("pause it", [("media", {"action": "pause"})], True),
    ("open a new tab", [("press_keys", {"keys": "cmd+t"})], True),
])
def test_only_requests_that_stand_alone_are_learned(request_, steps, kept):
    steps = [{"tool": name, "args": args, "result": "Done.", "ok": True} for name, args in steps]
    assert learned.learn(request_, steps) == kept


def test_replies_an_earlier_version_learned_are_let_go():
    with learned.connect() as db:
        for words, tool_, args in (("yeah", "press_keys", {"keys": "return"}), ("pause it", "media", {"action": "pause"})):
            db.execute("INSERT INTO learned (words, steps, at, used) VALUES (?, ?, ?, ?)",
                       (words, json.dumps([{"tool": tool_, "args": args}]), time.time(), time.time()))
    learned.cleared.clear()
    assert learned.match("yeah") is None and learned.match("pause it")


@pytest.fixture
def pressing(monkeypatch):
    pressed = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(screen.native, "press", pressed.append)
    monkeypatch.setattr(screen.native, "frontmost", lambda: "Terminal")
    monkeypatch.setattr(screen.native, "front_window_title", lambda: "w")
    monkeypatch.setattr(popups, "appeared", lambda before: [])
    monkeypatch.setattr(screen, "front_terminal", lambda: "$ ")
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    return pressed


def test_return_is_never_pressed_blind_at_a_question(pressing, monkeypatch):
    monkeypatch.setattr(screen, "front_terminal", lambda: TRUST.format("❯", " "))
    said = screen.press_keys("return")
    assert pressing == [] and "Return would take “No, exit”" in said
    monkeypatch.setattr(popups, "appeared", lambda before: [{**FOLDER, "guarded": True}])
    assert "permission prompt" in screen.press_keys("enter") and pressing == []


def test_a_key_that_changed_nothing_is_said_to_have(pressing):
    assert "No change could be seen" in screen.press_keys("return") and pressing == ["return"]
    assert screen.press_keys("cmd+t") == "Pressed cmd+t."


def test_terminal_is_quit_with_its_agents_but_not_with_other_work(monkeypatch):
    quit_, ended = [], []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(apps, "find_app", lambda name: ("Terminal", "/x"))
    monkeypatch.setattr(apps.native, "running_apps", lambda: ["Terminal"])
    monkeypatch.setattr(apps.native, "quit_app", quit_.append)
    monkeypatch.setattr(apps.os, "kill", lambda pid, how: ended.append(pid))
    monkeypatch.setattr(apps.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(coding, "other_work", lambda: (["npm run dev"], [7]))
    assert "npm run dev" in apps.quit_app("Terminal") and not quit_ and not ended
    assert apps.quit_app("Terminal", anyway=True) == "Quit Terminal." and ended == [7]
    monkeypatch.setattr(coding, "other_work", lambda: ([], [8]))
    assert apps.quit_app("Terminal") == "Quit Terminal." and quit_ == ["Terminal", "Terminal"]


def test_a_page_is_sent_with_its_own_pictures_inside_and_no_others(tmp_path):
    (tmp_path / "page").mkdir()
    (tmp_path / "page" / "fort one.png").write_bytes(b"PNG")
    (tmp_path / "secret.png").write_bytes(b"NO")
    page = tmp_path / "page" / "plan.html"
    page.write_text('<img src="fort%20one.png"><img src="../secret.png"><img src="https://x.y/z.png"><b style="background:url(\'fort one.png\')">')
    sent = files.whole_page(page)
    text = sent.read_text()
    assert sent.name == "plan.html" and text.count("data:image/png;base64,UE5H") == 2
    assert "../secret.png" in text and "https://x.y/z.png" in text
    page.write_text("<p>none</p>")
    assert files.whole_page(page) == page


def test_a_turn_happy_starts_himself_is_never_shown_or_kept_as_their_words():
    from happy import history
    from happy.agent import claude
    from happy.ui.overlay import past

    one = app.Happy(types.SimpleNamespace(get=lambda key, default=None: default), None)
    shown = []

    class Face:
        def __getattr__(self, name):
            return lambda *given: shown.append((name, *given))

    one.face, one.backend, one.turns = Face(), Brain([]), 0

    async def run():
        one.begin("(news)", "resumed", shown="Claude has finished: plan a trip", unasked=True, words="plan a trip",
                  about={"the job": "plan a trip", "it said": ""})
        await one.task

    async def think(*given):
        one.reply = "Seven steps."

    one.think = think
    asyncio.run(run())
    assert ("notice", "Claude has finished: plan a trip", {"the job": "plan a trip"}) in shown and not [s for s in shown if s[0] == "user"]
    assert past()[-1]["about"] == {"the job": "plan a trip"}
    assert past()[-1]["unasked"] and past()[-1]["message"] == "Claude has finished: plan a trip"
    history.finish(history.recent(1)[0]["id"], "Seven steps.", [], 0.1)
    assert "They said" not in claude.carried() and "Without being asked (Claude has finished" in claude.carried()


def test_history_kept_by_an_older_happy_knows_which_turns_were_his_own():
    import sqlite3

    from happy import history

    db = sqlite3.connect(history.FILE)
    db.executescript(history.SCHEMA.replace(",\n    unasked INTEGER NOT NULL DEFAULT 0,\n    about   TEXT NOT NULL DEFAULT '{}'", ""))
    for how, request in [("typed", "hello"), ("resumed", "Claude has finished: x"), ("routine", "start my day"), ("routine", "Running your day routine")]:
        db.execute("INSERT INTO turns (at, how, request) VALUES (1, ?, ?)", (how, request))
    db.commit()
    db.close()
    assert {t["request"]: t["unasked"] for t in history.recent()} == {
        "hello": 0, "Claude has finished: x": 1, "start my day": 0, "Running your day routine": 1}
