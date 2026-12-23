"""Jobs left running after Happy has answered: a question Claude works on out of sight, or a coding agent in its window.
Each is subscribed to. When one finishes, fails or stops to ask something, Happy is told, and he tells the person."""

import json
import logging
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field

from happy import paths

log = logging.getLogger("happy.jobs")

# A QUESTION CLAUDE HAS NOT ANSWERED BY THEN IS GIVEN UP ON, AND SAID TO BE.
LONGEST = 20 * 60
# A FOLLOW-UP CARRIES ON FROM THE LAST QUESTION ASKED WITHIN THIS LONG.
SAME_TALK = 6 * 3600
# HOW MUCH OF AN ANSWER IS HANDED TO THE MODEL.
KEPT = 16000
OVER = ("done", "failed", "closed", "stopped")


@dataclass
class Job:
    id: str
    kind: str  # "ask" RUNS OUT OF SIGHT, "window" IS A CODING AGENT IN A TERMINAL WINDOW.
    agent: str
    task: str
    folder: str = ""
    tty: str = ""
    # WHERE IT WAS ASKED FROM, SO THE NEWS GOES BACK THERE: how, THE PHONE MESSAGE, AND THE PERSON'S OWN WORDS.
    origin: dict = field(default_factory=dict)
    state: str = "working"
    session: str = ""
    result: str = ""
    # ONLY A REPLY TO SOMETHING HAPPY SENT IS NEWS: WHAT THE PERSON TYPES INTO THE WINDOW THEMSELVES, THEY ARE WATCHING.
    expecting: bool = True
    # WHETHER IT SAYS BY ITSELF WHEN IT IS DONE; ONE THAT CANNOT HAS ITS WINDOW READ INSTEAD.
    reports: bool = False
    shown: str = ""
    still_since: float = 0.0
    told: set = field(default_factory=set)
    at: float = field(default_factory=time.time)
    proc: object = None


lock = threading.Lock()
jobs: dict[str, Job] = {}
# SET BY THE APP: WHERE THE REQUEST UNDER WAY CAME FROM, AND WHO TO TELL WHEN A JOB HAS NEWS.
origin = lambda: {}
on_news = None
counter = 0


def events():
    return paths.HOME / "handoffs" / "events"


def add(kind, agent, task, **more):
    global counter
    with lock:
        counter += 1
        job = Job(f"{int(time.time())}-{counter}", kind, agent, task, origin=dict(origin() or {}), **more)
        jobs[job.id] = job
        # FINISHED ONES ARE KEPT A WHILE, TO SAY HOW THEY WENT; ONLY THE LATEST FEW.
        for old in [j for j in jobs.values() if j.state in OVER][:-10]:
            jobs.pop(old.id, None)
    return job


def projects():
    """Every folder a coding agent was given work in, the latest last: each a project that can be carried on, any day."""
    try:
        return [str(each) for each in json.loads((paths.HOME / "handoffs" / "projects.json").read_text())]
    except (OSError, ValueError, TypeError):
        return []


def worked_in(folder):
    kept = [each for each in projects() if each != str(folder)] + [str(folder)]
    (paths.HOME / "handoffs").mkdir(parents=True, exist_ok=True)
    (paths.HOME / "handoffs" / "projects.json").write_text(json.dumps(kept[-100:]))


def said_by_jobs():
    """What the jobs kept here last answered, where the folders they worked in are named."""
    with lock:
        return " ".join(job.result for job in jobs.values())


def running():
    with lock:
        return [j for j in jobs.values() if j.state not in OVER]


def news(job, what, text=""):
    """Tells the app once about something that happened to a job: done, failed, asks or closed."""
    log.info("job %s (%s): %s %s", job.id, job.agent, what, text[:200].replace("\n", " | "))
    if on_news:
        on_news(job, what, text)


# --- A QUESTION ANSWERED OUT OF SIGHT ---

def claude():
    return shutil.which("claude")


def last_talk():
    try:
        kept = json.loads((paths.HOME / "asks" / "last.json").read_text())
        return kept if time.time() - kept["at"] < SAME_TALK else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clean_environment():
    """Without what marks this as running inside another Claude Code, which a nested one refuses or misreads."""
    return {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")}


def command(resume=""):
    # ONLY THE WEB: IT CANNOT TOUCH A FILE OR RUN ANYTHING, SO THERE IS NOTHING FOR IT TO ASK PERMISSION FOR.
    order = [claude(), "-p", "--output-format", "json", "--strict-mcp-config",
             "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch"]
    return order + (["--resume", resume] if resume else [])


def ask(question, follow_up=False):
    """Puts a question to Claude out of sight and comes back at once; the answer arrives as news."""
    talk = last_talk() if follow_up else None
    job = add("ask", "Claude", question, reports=True)
    threading.Thread(target=answer, args=(job, talk["session"] if talk else ""), name=f"ask {job.id}", daemon=True).start()
    return job, bool(talk)


def answer(job, resume=""):
    home = paths.HOME / "asks"
    try:
        home.mkdir(parents=True, exist_ok=True)
        job.proc = subprocess.Popen(command(resume), cwd=home, env=clean_environment(), stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            out, err = job.proc.communicate(job.task, timeout=LONGEST)
        except subprocess.TimeoutExpired:
            job.proc.kill()
            job.proc.communicate()
            out, err = "", f"it had not answered after {LONGEST // 60} minutes, so it was stopped"
        if job.state == "stopped":
            return
        try:
            found = json.loads(out)
        except ValueError:
            found = {}
        text = str(found.get("result") or "").strip()
        if found.get("session_id"):
            job.session = found["session_id"]
        if job.proc.returncode or found.get("is_error") or not text:
            job.state, job.result = "failed", text or (err or "").strip()[-600:] or "it gave no answer"
        else:
            job.state, job.result = "done", text
            (home / "last.json").write_text(json.dumps({"session": job.session, "at": time.time()}))
    except Exception as error:
        log.exception("a background question failed")
        job.state, job.result = "failed", str(error)[:300]
    news(job, job.state, job.result[:KEPT])


# --- A CODING AGENT IN A WINDOW ---

def shell_quoted(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def hooks(job_id):
    """A Claude Code settings file that makes the session itself say when it finishes a reply or needs an answer."""
    events().mkdir(parents=True, exist_ok=True)
    stem = shell_quoted(events() / job_id)
    # WRITTEN UNDER ANOTHER NAME AND THEN RENAMED, SO A HALF-WRITTEN ONE IS NEVER READ.
    note = [{"hooks": [{"type": "command", "command": f'f={stem}.$(date +%s).$$; cat > "$f.part" && mv "$f.part" "$f.json"'}]}]
    path = paths.HOME / "handoffs" / f"{job_id}.settings.json"
    path.write_text(json.dumps({"hooks": {"Stop": note, "Notification": note, "SessionEnd": note}}))
    return path


def adopt(kept):
    """The job of a window opened before Happy was restarted, followed again from here on."""
    job = Job(kept.get("job") or f"{int(time.time())}-0", "window", kept.get("agent") or "The coding agent", kept.get("task") or "",
              folder=kept.get("folder") or "", tty=kept.get("tty") or "", origin=dict(origin() or {}), state="waiting", expecting=False,
              reports=(paths.HOME / "handoffs" / f"{kept.get('job')}.settings.json").exists())
    with lock:
        jobs[job.id] = job
    return job


def window_job():
    """The coding agent window still open that was handed work last, or None."""
    open_now = [j for j in running() if j.kind == "window"]
    return open_now[-1] if open_now else None


def collect():
    """What the sessions have said since last time, oldest first: each is read once and deleted."""
    folder = events()
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            said = json.loads(path.read_text())
        except (OSError, ValueError):
            said = {}
        path.unlink(missing_ok=True)
        job = jobs.get(path.name.split(".")[0])
        if job and job.state not in OVER:
            take(job, said)


def take(job, said):
    what = said.get("hook_event_name")
    if said.get("session_id"):
        job.session = said["session_id"]
    if what == "Stop":
        job.result = str(said.get("last_assistant_message") or "").strip()
        job.state = "waiting"
        if job.expecting:
            job.expecting = False
            news(job, "done", job.result[:KEPT])
    elif what == "Notification":
        # THE "STILL WAITING FOR YOUR INPUT" ONE ONLY REPEATS WHAT ITS FINISHING ALREADY SAID.
        if "permission" in f"{said.get('notification_type') or ''} {said.get('message') or ''}".lower():
            job.state = "asking"
            news(job, "asks", str(said.get("message") or ""))
    elif what == "SessionEnd":
        closed(job)


def closed(job):
    """The agent in the window has exited. It is news only when something was still expected of it."""
    if job.state in OVER:
        return
    job.state = "closed"
    if job.expecting:
        job.expecting = False
        news(job, "closed")


def stop(job):
    """Ends a job; its own ending is then not news."""
    job.state, job.expecting = "stopped", False
    if job.proc is not None and job.proc.poll() is None:
        job.proc.terminate()


def described(job):
    ago = max(0, int((time.time() - job.at) / 60))
    state = {"working": "still working", "waiting": "finished its last reply and is open for more", "asking": "waiting on an answer",
             "done": "finished", "failed": "failed", "closed": "its window was closed or it exited", "stopped": "stopped"}[job.state]
    where = f" in {job.folder}" if job.folder else " in the background"
    line = f"{job.agent}{where}, started {ago} min ago: {state}. Task: {job.task[:160]}"
    return line + (f"\nIts last answer: {job.result[:3000]}" if job.result and job.state != "working" else "")

