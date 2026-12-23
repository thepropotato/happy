"""Coding work goes to a real coding agent, opened in a window the person can watch."""

import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Annotated

from happy import jobs, paths
from happy.config import Config
from happy.system import native
from happy import tools
from happy.tools import tool

AGENTS = [
    ("claude", "Claude Code", '{cli} "$(cat {file})"'),
    ("codex", "Codex", '{cli} "$(cat {file})"'),
    ("gemini", "Gemini CLI", '{cli} -i "$(cat {file})"'),
    ("cursor-agent", "Cursor Agent", '{cli} "$(cat {file})"'),
    ("opencode", "opencode", '{cli} --prompt "$(cat {file})"'),
    ("qwen", "Qwen Code", '{cli} -i "$(cat {file})"'),
    ("amp", "Amp", '{cli} "$(cat {file})"'),
]


def installed():
    return [(cli, name, how) for cli, name, how in AGENTS if shutil.which(cli)]


def projects_folder():
    """Where the person keeps their projects, judged by where their git repos live."""
    named = Config().get("projects")
    if named:
        return Path(named).expanduser()
    parents = Counter()
    for base in [Path.home() / d for d in ("Desktop", "Documents", "Developer", "Projects", "projects", "code", "src", "dev")]:
        if not base.exists():
            continue
        for git in list(base.glob("*/.git")) + list(base.glob("*/*/.git")):
            parents[git.parent.parent] += 1
    return parents.most_common(1)[0][0] if parents else Path.home() / "Projects"


def slug(text):
    words = re.findall(r"[a-z0-9]+", text.lower())[:4]
    return "-".join(words) or "new-project"


def shell_quote(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def applescript_text(text):
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def open_terminal(folder, command):
    """Runs the command in a new Terminal window; on macOS returns the tab's tty, which names it later."""
    if sys.platform == "darwin":
        line = applescript_text(f"cd {shell_quote(folder)} && {command}")
        return native.osascript(f'tell application "Terminal"\nset opened to do script {line}\nactivate\nreturn tty of opened\nend tell')
    if sys.platform == "win32":
        subprocess.Popen(["cmd", "/c", "start", "Happy hand-off", "cmd", "/k", f'cd /d "{folder}" && {command}'])
    else:
        subprocess.Popen(["x-terminal-emulator", "-e", "bash", "-lc", f"cd {shell_quote(folder)} && {command}; exec bash"])
    return ""


def session_file():
    return paths.HOME / "handoffs" / "session.json"


def bring_forward(tty):
    """Brings the Terminal tab on this tty to the front: "ok", "idle" when the agent in it has exited, or "gone"."""
    return native.osascript(f'''tell application "Terminal"
repeat with w in windows
repeat with t in tabs of w
if tty of t is {applescript_text(tty)} then
if not busy of t then return "idle"
set selected of t to true
set index of w to 1
activate
return "ok"
end if
end repeat
end repeat
return "gone"
end tell''')


# A CODING AGENT OPENED IN A FOLDER IT HAS NOT SEEN ASKS FIRST WHETHER TO TRUST IT, AND DOES NOTHING UNTIL ANSWERED.
TRUSTING = re.compile(r"trust (?:the files in )?this (?:folder|directory)|yes,? i trust|do you trust", re.I)
# SIGNS THE AGENT IS PAST ANY QUESTION AND WORKING, SO THERE IS NO NEED TO KEEP READING ITS WINDOW.
STARTED = re.compile(r"esc to interrupt|for shortcuts|auto-accept|accept edits on", re.I)
YES = re.compile(r"^\W*(?:y|yes|yeah|yep|sure|ok|okay|trust|go ahead|allow|do it|proceed)\b", re.I)
NO = re.compile(r"^\W*(?:n|no|nope|nah|don'?t|do not|deny|exit|quit|cancel|reject|stop)\b", re.I)
# THE MARK AN AGENT PUTS BESIDE THE ANSWER RETURN WOULD TAKE.
MARKED = re.compile(r"^[\s│|]*[❯›▶►➤][ \t]*(.*?)[\s│|]*$")
NUMBER = re.compile(r"^\d+[.)]\s*")


def screen_of(tty):
    """The words showing in the Terminal tab on this tty, or ""."""
    try:
        # BY INDEX, NOT "repeat with t in tabs": A LOOP'S t IS A REFERENCE, AND "contents of t" GIVES THE TAB ITSELF, NOT
        # WHAT IS WRITTEN IN IT.
        return native.osascript(f'''tell application "Terminal"
repeat with i from 1 to count windows
try
repeat with j from 1 to count tabs of window i
if tty of tab j of window i is {applescript_text(tty)} then return contents of tab j of window i
end repeat
end try
end repeat
return ""
end tell''', timeout=5)
    except Exception:
        return ""


def choices(shown):
    """The answers a question on an agent's screen offers, and which one is marked: ([answers], marked), or ([], None).
    The mark is read off the screen, since which answer comes marked has changed between versions of the same agent."""
    lines = shown.splitlines()
    for at in range(len(lines) - 1, -1, -1):
        mark = MARKED.match(lines[at])
        if not mark:
            continue
        # THE ANSWERS ARE THE LINES TOUCHING THE MARKED ONE; A BLANK LINE OR A BOX'S EDGE ENDS THEM.
        first, last = at, at
        numbered = bool(NUMBER.match(answer_line(lines[at])))

        def one(line):
            # THE QUESTION ITSELF CAN SIT RIGHT ON TOP OF ITS ANSWERS; IT HAS NO NUMBER, OR ENDS IN A QUESTION MARK.
            text = answer_line(line)
            return bool(text) and (bool(NUMBER.match(text)) if numbered else not text.endswith(("?", ":")))

        while first > 0 and one(lines[first - 1]):
            first -= 1
        while last + 1 < len(lines) and one(lines[last + 1]):
            last += 1
        found = [NUMBER.sub("", answer_line(line)) for line in lines[first:last + 1]]
        # A SHELL'S OWN PROMPT OR A BOX TO TYPE IN CAN CARRY THE SAME MARK; A QUESTION HAS A YES OR A NO AMONG ITS ANSWERS.
        if len(found) > 1 and any(YES.match(each) or NO.match(each) for each in found):
            return found, at - first
        return [], None
    return [], None


def answer_line(line):
    mark = MARKED.match(line)
    text = (mark.group(1) if mark else line.strip(" \t│|")).strip()
    return text if re.search(r"\w", text) and not re.match(r"^(?:enter|esc|tab|↑)\b", text, re.I) else ""


def meant(answers, wanted):
    """Which of the answers is the one wanted: its words, else the first that says yes or no as it does; None when unclear."""
    plain = [" ".join(re.findall(r"[\w']+", each.lower())) for each in answers]
    said = " ".join(re.findall(r"[\w']+", NUMBER.sub("", wanted.strip()).lower()))
    if said in plain:
        return plain.index(said)
    starting = [n for n, each in enumerate(plain) if said and each.startswith(said)]
    if len(starting) == 1:
        return starting[0]
    for kind in (NO, YES):
        if kind.match(wanted):
            return next((n for n, each in enumerate(answers) if kind.match(each)), None)
    return None


def choose(tty, wanted):
    """Gives a question on an agent's screen the answer wanted: moves the mark to it, reads the screen to see it is there,
    and only then presses Return. Comes back with the answer taken, or "" when it could not be made sure of."""
    if bring_forward(tty) != "ok":
        return ""
    time.sleep(0.4)
    for _ in range(12):
        answers, marked = choices(screen_of(tty))
        to = meant(answers, wanted) if answers else None
        if to is None:
            return ""
        # A POPUP OVER THE WINDOW WOULD TAKE THE KEY INSTEAD.
        if native.frontmost() != "Terminal":
            return ""
        if marked == to:
            before = screen_of(tty)
            native.press("return")
            for _ in range(8):
                time.sleep(0.4)
                now = screen_of(tty)
                if now != before and choices(now)[0] != answers:
                    return answers[to]
            return ""
        native.press("down" if to > marked else "up")
        time.sleep(0.25)
    return ""


def asks_trust(tty, seconds=10.0):
    """Whether the agent in this tab stopped to ask if it may trust the folder, read off its window as it starts."""
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        time.sleep(0.7)
        shown = screen_of(tty)
        if trusting(shown):
            return True
        if STARTED.search(shown):
            return False
    return False


def trusting(shown):
    """Whether the question showing now, not one answered further up, is whether to trust the folder."""
    return bool(TRUSTING.search(shown)) and any(TRUSTING.search(each) or YES.match(each) for each in choices(shown)[0])


def answer_trust(tty, yes):
    """Picks the agent's answer to its trust question, whichever one comes marked."""
    return bool(choose(tty, "yes" if yes else "no"))


def claude_desktop(task):
    """Pastes the task into the Claude app when no command-line agent is installed."""
    from happy.tools.apps import find_app

    found, path = find_app("Claude")
    if not found:
        return None
    native.open_app(path)
    time.sleep(2.5)
    native.press("cmd+n")
    time.sleep(0.8)
    native.paste(task)
    native.press("return")
    return "Opened the Claude app and gave it the task."


def spoke_of(folder):
    """Whether the person means this folder: they named it, a tool or a job's answer showed it, or work was handed off in it
    before, which makes it a project to carry on. That the agent already trusts a folder does not make it the one they mean."""
    words = tools.their_words()
    if words is None:
        return True
    name = " ".join(re.findall(r"\w+", Path(folder).name.lower()))
    known = " ".join(re.findall(r"\w+", " ".join([words, *(tools.seen.get() or []), jobs.said_by_jobs()]).lower()))
    if name == (Config().get("name") or "Happy").lower():
        # HIS OWN NAME IS IN HALF OF WHAT IS SAID TO HIM; THE PROJECT OF THE SAME NAME HAS TO BE SAID AS ONE.
        return bool(re.search(rf"\b{re.escape(name)}(?: s)? (?:project|folder|repo|repository|code|codebase|app)\b", known))
    return str(Path(folder)) in jobs.projects() or f" {name} " in f" {known} "


def empty(folder):
    try:
        return not any(each.name != ".DS_Store" for each in Path(folder).iterdir())
    except OSError:
        return False


HEAR = ("You will be told by yourself when it finishes or needs something: say once, in a few words, that it is on it, and end "
        "your turn. Do not look at the screen to check on it.")


@tool(say="Asking Claude.", label="Asking Claude: {question}", needs=jobs.claude)
def ask_claude(
    question: Annotated[str, "the whole question, in the person's words plus any detail they gave"],
    follow_up: Annotated[bool, "true when it carries on from the last thing asked of Claude this way"] = False,
):
    """Ask Claude something that needs only an answer: a question, a plan, advice, research, ideas, a comparison. It works out of sight with the web, opens no window and asks for no permissions, and its answer comes back here by itself. Asking Claude, or being the go-between with Claude, means this unless files, code or a project are to be changed: those go to hand_off_coding."""
    _, carried = jobs.ask(question, follow_up)
    return f"Claude has the question{' and the conversation so far' if carried else ''} and is working on it in the background. {HEAR}"


@tool(label="Checking on the jobs")
def job_status(stop: Annotated[bool, "true only when they asked to stop or cancel what is running"] = False):
    """How the jobs given to Claude or a coding agent are getting on: whether each is working, finished, failed or waiting on an answer, and what it last said. With stop, ends the ones running in the background. Use this for 'what's happening', 'is it done', never a look at the screen."""
    from happy.jobs import OVER, jobs as known

    listed = list(known.values())[-5:]
    if not listed:
        return "No job has been handed to Claude or a coding agent since Happy started."
    if stop:
        ended = [job for job in listed if job.kind == "ask" and job.state not in OVER]
        for job in ended:
            jobs.stop(job)
        left = jobs.window_job()
        return (f"Stopped {len(ended)} background job{'s' if len(ended) != 1 else ''}."
                + (f" {left.agent} is also open in a Terminal window; quit_app Terminal closes it." if left else ""))
    lines = []
    for job in listed:
        line = jobs.described(job)
        if job.kind == "window" and job.state not in OVER and job.tty:
            answers, _ = choices(screen_of(job.tty))
            if answers:
                line += f"\nOn its screen now, a question with the answers: {'; '.join(answers)}"
        lines.append(line)
    return "\n\n".join(lines)


@tool(say="Handing that to a coding agent.", label="Handing off: {task}", looks=True)
def hand_off_coding(
    task: Annotated[str, "the full task for the coding agent, in the person's words plus any detail they gave, with the full path of any file it needs; where to save is left out, as what it makes stays in the project's folder"],
    folder: Annotated[str, "the project folder they named, or the one earlier work was handed off in when this carries that work on; empty only for something new"] = "",
    name: Annotated[str, "for a new project, a short fitting name of one to three words, like 'telugu tts'"] = "",
):
    """Give any software task to a coding agent opened on screen: writing, fixing or running code and tests, building, debugging, new or in an existing project, installing or setting up software and servers, terminal commands. Any job no other tool can do means this too: hand it off rather than telling the person to do it. A question that only needs an answer goes to ask_claude. Pass the project's name as said; this finds the folder itself. One project keeps one folder: more work on something handed off before goes back to its folder, never a new one. More on a job whose window is still open goes to tell_coding_agent."""
    from happy.system import popups
    from happy.tools.apps import locate
    from happy.tools.files import PLACES

    agents = installed()
    if folder:
        hits = locate(folder, folders=True)
        if not hits:
            return f"I couldn't find a folder called {folder}."
        where = Path(hits[0])
        if where in PLACES.values() or where == Path.home() or not spoke_of(where):
            # AN AGENT IN DOWNLOADS OR THE HOME FOLDER WOULD BE TRUSTED WITH EVERYTHING EVER PUT THERE.
            return (f"Error: nothing was opened: {where.name} is not a project they named, nor one work was handed off in. To carry on "
                    "earlier work, pass the folder that work was in; leave folder empty only for something new; or ask them which project they mean.")
    else:
        where = projects_folder() / slug(name or task)
    made = not where.exists()
    where.mkdir(parents=True, exist_ok=True)
    # NOTHING OF THEIRS IS IN A FOLDER HAPPY MADE, OR AN EMPTY ONE, AND THE ONE THEY NAMED IS WHERE THEY ASKED FOR THE WORK.
    bare = made or empty(where)
    if not agents:
        pasted = claude_desktop(task)
        if pasted:
            return pasted
        return "No coding agent is installed, so I can't do that. Installing Claude Code, Codex or Gemini CLI would let me hand it off."
    cli, agent_name, how = agents[0]
    preferred = Config().get("coding_agent")
    for agent in agents:
        if preferred and agent[0] == preferred:
            cli, agent_name, how = agent
    briefs = paths.HOME / "handoffs"
    briefs.mkdir(parents=True, exist_ok=True)
    brief = briefs / f"{time.strftime('%Y%m%d-%H%M%S')}.md"
    # THE NEXT ASK ABOUT THIS PROJECT COMES BACK TO THIS FOLDER, SO WHAT IS MADE FOR IT HAS TO BE IN IT.
    brief.write_text(f"{task}\n\nThis project's folder is {where}: keep everything you make for it in this folder.")
    job = jobs.add("window", agent_name, task, folder=str(where))
    jobs.worked_in(where)
    if cli == "claude" and sys.platform == "darwin":
        job.reports = True
        # IN A FOLDER THAT HELD NOTHING, WRITING FILES IS THE JOB ITSELF; ASKING ABOUT EACH ONE WOULD ONLY HOLD IT UP.
        free = " --permission-mode acceptEdits" if bare else ""
        how = f'{{cli}} --settings {shell_quote(jobs.hooks(job.id))}{free} "$(cat {{file}})"'
    popups.working_in("Terminal", where, *popups.paths_in(task))
    tty = open_terminal(where, how.format(cli=cli, file=shell_quote(brief)))
    if tty:
        job.tty = tty
        session_file().write_text(json.dumps({"tty": tty, "agent": agent_name, "folder": str(where), "task": task, "at": time.time(),
                                              "asked": tools.asked.get(), "job": job.id}))
    else:
        # NO WINDOW TO READ AND NOTHING TO REPORT BACK, SO IT IS NOT FOLLOWED.
        jobs.stop(job)
    fresh = (f" The folder is new and called {where.name}: tell them its name, and that they can have it renamed." if made else "")
    opened = f"Opened {agent_name} in a Terminal window in {where} with the task.{fresh}"
    if not tty:
        return opened
    if not asks_trust(tty):
        return f"{opened} {HEAR}"
    if answer_trust(tty, True):
        return f"{opened} It asked whether to trust the folder, and was told yes, since {'nothing else is in it' if bare else 'they asked for the work there'}. {HEAR}"
    return (f"{opened} It is asking whether to trust the folder and the answer could not be given, so it has not started. "
            "Say so; tell_coding_agent with 'yes' tries again.")


@tool(say="Telling the coding agent.", label="Telling the coding agent: {message}", looks=True)
def tell_coding_agent(
    message: Annotated[str, "what to type to the agent, in the person's words plus any detail they gave; for a question with answers to pick from, the answer"],
):
    """Type a message into the coding agent session hand_off_coding opened, in its window on screen: follow-ups, corrections, answers to its questions, anything the person wants to tell or ask it about that job. Choose this or a new hand-off by whether it is the same job, unless they say which. More for ask_claude goes to ask_claude."""
    if sys.platform != "darwin":
        return "I can only type into the coding agent's window on a Mac."
    try:
        session = json.loads(session_file().read_text())
    except (OSError, ValueError):
        return "No coding agent session is open. hand_off_coding starts one."
    job = jobs.jobs.get(session.get("job") or "") or jobs.adopt(session)
    answers, marked = choices(screen_of(session["tty"]))
    if answers:
        # A QUESTION WITH ANSWERS TO PICK FROM IS ANSWERED BY PICKING: TYPED WORDS AND A RETURN WOULD TAKE WHICHEVER IS MARKED.
        taken = choose(session["tty"], message)
        if not taken:
            return (f"Error: {session['agent']} is asking something and the answer was not given, so it is still waiting. Its answers: "
                    f"{'; '.join(answers)} ({answers[marked]} is marked). Call this again with exactly one of them, as they want.")
        following(job)
        return f"Answered {session['agent']} with “{taken}”, and its question is gone from the screen. {HEAR}"
    # THE TURN THAT HANDED THE JOB OFF ALREADY GAVE THE AGENT EVERYTHING IT SAID.
    if session.get("asked") and session["asked"] == tools.asked.get():
        return f"{session['agent']} already has the whole task from this request and is working on it; there is nothing to add."
    where = bring_forward(session["tty"])
    if where != "ok":
        return f"The {session['agent']} session for \"{session['task'][:80]}\" has ended. hand_off_coding starts a new one; say what it was working on."
    time.sleep(0.5)
    if native.frontmost() != "Terminal":
        return f"Error: nothing was typed: {native.frontmost() or 'something else'} is in front of the {session['agent']} window. Look at the screen to see what it is."
    before = screen_of(session["tty"])
    following(job)
    native.paste(message)
    time.sleep(0.3)
    native.press("return")
    time.sleep(0.8)
    if screen_of(session["tty"]) == before:
        return f"Error: the {session['agent']} window shows no change after typing into it, so it may not have taken the message. Say so."
    return f"Typed it into the {session['agent']} window in {session['folder']}. {HEAR}"


def following(job):
    """What comes back next is an answer to Happy, so it is news again."""
    if job.state not in jobs.OVER:
        # THE NEWS GOES TO WHEREVER THIS WAS ASKED FROM, WHICH MAY NOT BE WHERE THE JOB WAS STARTED.
        job.origin = dict(jobs.origin() or {}) or job.origin
        job.state, job.expecting, job.still_since = "working", True, 0.0
        job.told.clear()


# A WINDOW WITH NOTHING NEW IN IT FOR THIS LONG, AND NO SIGN OF WORK, HAS FINISHED OR IS WAITING.
STILL = 25.0


def follow(job):
    """Reads one open agent window for what its session does not report itself: a question, an end, or for an agent that
    reports nothing, that it has gone quiet."""
    where = native.osascript(f'''tell application "Terminal"
repeat with i from 1 to count windows
try
repeat with j from 1 to count tabs of window i
if tty of tab j of window i is {applescript_text(job.tty)} then
if busy of tab j of window i then return "busy"
return "idle"
end if
end repeat
end try
end repeat
return "gone"
end tell''', timeout=8) if "Terminal" in native.running_apps() else "gone"
    if where != "busy":
        # THE SHELL SHOWS IDLE FOR A MOMENT BEFORE THE AGENT IN IT STARTS.
        if time.time() - job.at > 15:
            jobs.closed(job)
        return
    shown = screen_of(job.tty)
    if not shown:
        return
    answers, _ = choices(shown)
    if answers and not trusting(shown):
        key = "|".join(answers)
        if job.reports or key in job.told:
            return
        job.told.add(key)
        job.state = "asking"
        jobs.news(job, "asks", question_on(shown))
        return
    if job.reports or not job.expecting:
        return
    if shown != job.shown or re.search(r"esc to interrupt|esc to cancel", shown, re.I):
        job.shown, job.still_since = shown, time.monotonic()
    elif job.still_since and time.monotonic() - job.still_since > STILL:
        job.expecting, job.state, job.result = False, "waiting", shown[-3000:]
        jobs.news(job, "quiet", job.result)


def question_on(shown):
    """The end of the window, where its question is."""
    return "\n".join(line.rstrip() for line in shown.strip().splitlines()[-22:] if line.strip())


def other_work():
    """What is running in Terminal besides coding agents and idle shells, and the agents' processes: (names, pids)."""
    listed = subprocess.run(["ps", "-axo", "pid=,ppid=,tty=,command="], capture_output=True, text=True).stdout
    rows = {}
    for line in listed.splitlines():
        pid, ppid, tty, command = line.split(None, 3)
        rows[int(pid)] = (int(ppid), command)
    terminals = {pid for pid, (_, command) in rows.items() if command.endswith("/Terminal.app/Contents/MacOS/Terminal")}
    logins = {pid for pid, (parent, _) in rows.items() if parent in terminals}
    shells = {pid for pid, (parent, _) in rows.items() if parent in logins}
    others, agents, known = [], [], {cli for cli, _, _ in AGENTS}
    for pid, (parent, command) in rows.items():
        if parent not in shells:
            continue
        words = [Path(word).name for word in command.split()[:2]]
        if known & set(words):
            agents.append(pid)
        else:
            others.append(command[:80])
    return others, agents
