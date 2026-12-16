"""Anonymous usage, sent to PostHog so Happy can be made better: how it is used, how often, and where it breaks.

On unless turned off, and only after Happy has said so once. Nothing that could name a person or carry their words ever
leaves: every event is built from fixed kinds, counts and Happy's own names, and every value is checked again by clean()
on the way out. What fails the check is dropped, never sent.
"""

import json
import linecache
import logging
import os
import platform
import re
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

import httpx

from happy import paths

log = logging.getLogger("happy.usage")

# A POSTHOG PROJECT KEY IS MEANT TO SHIP IN CLIENTS: IT CAN ONLY ADD EVENTS, NEVER READ THEM.
KEY = "phc_piobXG4BAFJiHMwUjy4Gvx2ZwGxaCW5z5oLza2QN4UDy"
URL = "https://us.i.posthog.com/i/v0/e/"
ID = paths.HOME / "usage-id"
LAST = paths.HOME / "usage-last.json"
PACKAGE = Path(__file__).resolve().parent
# WHAT HAPPY SAYS ONCE, BEFORE ANYTHING IS SENT.
NOTICE = "I share anonymous usage to get better, never your words or names. Settings › Privacy turns it off."

# THE KINDS OF THING A REQUEST WAS ABOUT, FROM THE TOOLS IT USED: WHAT PEOPLE USE HAPPY FOR, WITHOUT A WORD OF IT.
TOPICS = {
    "messages": ("whatsapp_", "mcp__whatsapp__"),
    "email": ("mcp__claude_ai_Gmail", "Gmail"),
    "calendar": ("mcp__claude_ai_Google_Calendar", "Google_Calendar"),
    "documents": ("mcp__claude_ai_Google_Drive", "mcp__claude_ai_Claude_Docs", "Google_Drive"),
    "web": ("web_search", "open_link", "read_result", "copy_from_page", "read_tab", "browser_tabs", "download", "WebSearch", "WebFetch"),
    "computer": ("look_at_screen", "mouse", "take_screenshot", "use_app", "open_app", "open_apps", "quit_app", "press_keys", "type_text", "computer",
                 "clipboard"),
    "media": ("media", "set_volume"),
    "files": ("find_files", "find_images", "list_folder", "open_file", "read_file", "write_file", "move_to_trash",
              "restore_from_trash", "Read", "Write", "Edit", "Glob", "Grep"),
    "system": ("battery", "power", "wifi", "set_brightness", "set_keyboard_light", "connections"),
    "info": ("weather", "clock", "location", "distance"),
    "reminders": ("reminder", "routine"),
    "coding": ("hand_off_coding", "tell_coding_agent", "ask_claude", "job_status", "Bash"),
    "memory": ("remember", "forget", "personality", "set_speech_speed"),
}
# NAMES THAT ARE CLAUDE'S OWN TOOLS, NOT A SERVICE THE PERSON ADDED, SO THEY MAY BE SENT AS THEY ARE.
BUILT_IN = {"Read", "Write", "Edit", "Glob", "Grep", "Bash", "WebSearch", "WebFetch", "Task", "TodoWrite"}
MODELS = ("claude", "gpt", "llama", "qwen", "gemma", "mistral", "deepseek", "phi", "gemini", "grok")
VOICES = {"alba", "marius", "javert", "jean", "cosette", "anna", "vera", "charles", "paul", "george", "mary", "jane",
          "michael", "eve"}
# SETTINGS WHOSE CHANGES ARE COUNTED BY NAME; ANY OTHER IS JUST "other".
SETTINGS = {"name", "call_me", "persona", "wake_word", "start_at_login", "share_usage", "auto_update", "push_to_talk", "voice",
            "speech_speed", "colour", "face.show", "face.size", "input.device", "output.device", "brain.kind", "brain.model",
            "whatsapp.own_chat", "whatsapp.voice_replies"}
# A PROBLEM REPORTED ONCE AN HOUR AT MOST, AND NOT MORE THAN THIS MANY A RUN, SO A LOOPING FAULT SENDS LITTLE.
PROBLEM_EVERY = 3600
PROBLEMS_PER_RUN = 100

# WHAT NO VALUE MAY HOLD: AN ADDRESS, A NUMBER LONG ENOUGH TO BE A PHONE OR AN ACCOUNT, OR A PATH INTO SOMEONE'S HOME.
RISKY = re.compile(r"@|\d{5,}|/Users/|/home/|\\Users\\|~/|https?://|www\.", re.IGNORECASE)


def clean(value):
    """The value with anything that could identify someone taken out; None for a value that fails as a whole."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        # ONLY PLAIN, SHORT ASCII: NOBODY'S WORDS IN ANY SCRIPT, AND NOTHING LONG ENOUGH TO CARRY A MESSAGE.
        if len(value) > 160 or not value.isascii() or RISKY.search(value):
            return None
        return value
    if isinstance(value, (list, tuple)):
        return [kept for kept in (clean(each) for each in value[:40]) if kept is not None]
    if isinstance(value, dict):
        return {key: kept for key, each in value.items() if isinstance(key, str) and (kept := clean(each)) is not None}
    return None


def install_id():
    """A random id for this computer, so counts can be grouped without knowing whose they are."""
    try:
        return ID.read_text().strip()
    except OSError:
        pass
    made = uuid.uuid4().hex
    try:
        ID.parent.mkdir(parents=True, exist_ok=True)
        ID.write_text(made)
    except OSError:
        pass
    return made


def version():
    from importlib.metadata import PackageNotFoundError, version as installed

    try:
        return installed("happy")
    except PackageNotFoundError:
        return "unknown"


def on(cfg):
    """Sharing is on unless the person turned it off, but only once Happy has told them it is."""
    return cfg.get("share_usage") is not False and cfg.get("usage_told") is True


def to_tell(cfg):
    """Whether Happy still has to say that it shares, which it does once, when it is first ready."""
    return cfg.get("share_usage") is not False and cfg.get("usage_told") is not True


def told(cfg):
    cfg.set("usage_told", True)
    cfg.save()


def model_family(name):
    """Only which family a model is from: a name typed for a local server could be anything."""
    said = (name or "").lower()
    return next((family for family in MODELS if family in said), "other" if said else "none")


COUNTRY = re.compile(r"^[A-Z]{2}$")
ZONE = re.compile(r"^[A-Za-z][A-Za-z_ /-]{1,40}$")


def country():
    """The two letters of the country the computer is set to, as its region setting says: never from the address."""
    found = ""
    try:
        if sys.platform == "darwin":
            import subprocess

            said = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=2).stdout.strip()
            # "en_US@rg=inzzzz" IS ENGLISH AS IN THE US, WITH THE REGION SET TO INDIA: THE REGION WINS.
            picked = re.search(r"rg=([a-z]{2})", said)
            bare = said.split("@")[0]
            found = picked.group(1) if picked else bare.split("_")[-1] if "_" in bare else ""
        elif sys.platform == "win32":
            import ctypes

            buffer = ctypes.create_unicode_buffer(8)
            if ctypes.windll.kernel32.GetUserDefaultGeoName(buffer, 8):
                found = buffer.value
        else:
            said = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
            found = said.split(".")[0].split("_")[-1] if "_" in said else ""
    except Exception:
        found = ""
    found = found.upper()
    return found if COUNTRY.match(found) else ""


def time_zone():
    """The computer's time zone, like Asia/Kolkata: a zone millions share, never a town worked out for this person."""
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as key:
                found = winreg.QueryValueEx(key, "TimeZoneKeyName")[0]
        else:
            # A LINK INTO A ZONEINFO FOLDER, WHOSE NAME VARIES (zoneinfo, zoneinfo.default…): THE ZONE IS WHAT FOLLOWS IT.
            link = os.readlink("/etc/localtime") if os.path.islink("/etc/localtime") else os.path.realpath("/etc/localtime")
            found = re.split(r"zoneinfo[^/]*/", link)[-1] if "zoneinfo" in link else ""
    except Exception:
        found = ""
    return found if ZONE.match(found or "") else ""


_place = None


def place():
    """Country and time zone, read once: they come from the computer's own settings, so nothing is looked up."""
    global _place
    if _place is None:
        _place = {"country": country(), "time_zone": time_zone()}
    return _place


def base():
    return {
        "os": sys.platform,
        "os_version": platform.release(),
        "version": version(),
        **place(),
        # ANONYMOUS EVENTS: NO PERSON PROFILE, AND NO LOCATION WORKED OUT FROM THE ADDRESS: ONLY THE COUNTRY
        # AND TIME ZONE THE COMPUTER IS SET TO, WHICH SAY WHERE HAPPY IS USED WITHOUT NARROWING IT TO A TOWN.
        "$process_person_profile": False,
        "$geoip_disable": True,
    }


def event(cfg, name, wait=False, asked=False, **props):
    """Sends one event when sharing is on, or when the person asked for this one themselves: in the background, or
    within a couple of seconds when Happy is quitting."""
    try:
        if not (on(cfg) or asked):
            return
        properties = clean({**base(), **props})
        body = {"api_key": KEY, "event": name, "distinct_id": install_id(), "properties": properties}
        LAST.write_text(json.dumps({"event": name, **{k: v for k, v in properties.items() if not k.startswith("$")}}, indent=2))
    except Exception:
        log.debug("could not describe the %s event", name, exc_info=True)
        return
    if wait:
        send(body, timeout=2)
    else:
        threading.Thread(target=send, args=(body,), name="usage", daemon=True).start()


def send(body, timeout=5):
    try:
        httpx.post(URL, json=body, timeout=timeout)
    except httpx.HTTPError as error:
        log.debug("usage not sent: %s", error)


def last():
    """What was last sent, for the settings to show; None before anything has been."""
    try:
        return json.loads(LAST.read_text())
    except (OSError, ValueError):
        return None


def tool_name(name):
    """A tool's name when it is one of Happy's or Claude's own; a service the person added is just "mcp"."""
    from happy.tools import REGISTRY

    name = str(name or "")
    if name in REGISTRY or name in BUILT_IN or name.startswith("whatsapp_"):
        return name
    if name.startswith("mcp__whatsapp__"):
        return "whatsapp:" + name.rsplit("__", 1)[-1]
    return "mcp"


def topics(steps):
    found = []
    for step in steps:
        name = str(step.get("tool") or "")
        for topic, starts in TOPICS.items():
            if any(name == start or name.startswith(start) for start in starts) and topic not in found:
                found.append(topic)
    return found or ["chat"]


def facts(how, path, steps, seconds, failed, silent, model):
    """What a turn is reduced to: how it was asked, what it was about, which tools ran and how it ended; nothing anyone said."""
    tools = [(tool_name(step.get("tool")), step.get("ok") is not False) for step in steps]
    about = topics(steps)
    return {
        "how": how,
        "path": path,
        "topic": about[0],
        "topics": about,
        "seconds": round(seconds or 0.0, 1),
        "failed": bool(failed),
        "silent": bool(silent),
        "corrected": how == "correction",
        "tools": [name for name, _ in tools],
        "tool_count": len(tools),
        "tools_failed": sum(1 for _, ok in tools if not ok),
        "model": model_family(model),
    }


def turn(cfg, **given):
    """One finished request."""
    try:
        props = facts(**given)
    except Exception:
        log.debug("could not describe the turn", exc_info=True)
        return
    event(cfg, "turn", **props)


def installed_days():
    """How long Happy has been on this computer, from when its folder was made."""
    try:
        made = os.stat(paths.HOME)
        return int((time.time() - getattr(made, "st_birthtime", made.st_ctime)) // 86400)
    except OSError:
        return None


def started(cfg, whatsapp_linked, services, model=""):
    """Happy has started: which features this person has set up, so it shows what is used and what is not."""
    event(cfg, "app_started",
          installed_days=installed_days(),
          brain=cfg.get("brain.kind") or "auto",
          model=model_family(model),
          whatsapp=bool(whatsapp_linked),
          whatsapp_group=cfg.get("whatsapp.own_chat", True) is not False,
          phone_notifications=len(cfg.get("notify.phones") or []),
          wake_word=bool(cfg.get("wake_word")),
          push_to_talk=cfg.get("push_to_talk") or "",
          voice=cfg.get("voice") if cfg.get("voice") in VOICES else "other",
          speech_speed=cfg.get("speech_speed"),
          face=cfg.get("face.show") is not False,
          face_size=cfg.get("face.size") or "medium",
          start_at_login=cfg.get("start_at_login") is not False,
          auto_update=cfg.get("auto_update") is not False,
          persona=bool(cfg.get("persona")),
          services=services)


# --- PROBLEMS: WARNINGS, ERRORS AND CRASHES, AS HAPPY'S OWN FIXED WORDING ONLY ---


def where(path):
    """A source file as its place in Happy, or just the library it belongs to: never a folder on someone's computer."""
    try:
        return "happy/" + Path(path).resolve().relative_to(PACKAGE).as_posix()
    except (ValueError, OSError):
        pass
    parts = Path(path).parts
    if "site-packages" in parts:
        return parts[parts.index("site-packages") + 1].split(".")[0] if parts.index("site-packages") + 1 < len(parts) else "lib"
    return "python"


def frames(tb):
    """The last few places an exception passed through: file, function and line, never any value."""
    return [f"{where(f.filename)}:{f.name}:{f.lineno}" for f in traceback.extract_tb(tb)[-8:]]


def template(record):
    """The log line's fixed wording, only when it stands as it is in Happy's source: proof no detail was put into it.
    The details a line is filled with, like a name or a message, are left behind; an f-string, which has them baked in,
    never matches its source, so it is never sent."""
    msg = record.msg
    if not isinstance(msg, str) or not msg.strip():
        return None
    try:
        Path(record.pathname).resolve().relative_to(PACKAGE)
    except (ValueError, OSError):
        return None
    lines = linecache.getlines(record.pathname)
    near = "".join(lines[max(0, record.lineno - 4):record.lineno + 4])
    if msg in near or msg.encode("unicode_escape").decode("ascii") in near:
        return msg
    return None


class Reporter(logging.Handler):
    """Reports Happy's own warnings, errors and crashes, as fixed wording and code places only."""

    def __init__(self, load):
        super().__init__(logging.WARNING)
        self.load = load
        self.sent = {}
        self.count = 0
        self.inside = threading.local()

    def emit(self, record):
        if getattr(self.inside, "busy", False) or not (record.name == "happy" or record.name.startswith("happy.")):
            return
        self.inside.busy = True
        try:
            exc = record.exc_info[1] if record.exc_info else None
            wording = template(record)
            key = (wording, record.pathname, record.lineno, type(exc).__name__ if exc else "")
            now = time.monotonic()
            if self.count >= PROBLEMS_PER_RUN or now - self.sent.get(key, -PROBLEM_EVERY) < PROBLEM_EVERY:
                return
            self.sent[key] = now
            self.count += 1
            event(self.load(), "problem",
                  level=record.levelname.lower(),
                  logger=record.name,
                  at=f"{where(record.pathname)}:{record.funcName}:{record.lineno}",
                  message=wording or "-",
                  exception=type(exc).__name__ if exc else "",
                  frames=frames(record.exc_info[2]) if record.exc_info and record.exc_info[2] else [])
        except Exception:
            pass
        finally:
            self.inside.busy = False


def watch_problems(load):
    """Reports Happy's problems from now on, and crashes too, which would otherwise leave nothing behind."""
    logging.getLogger("happy").addHandler(Reporter(load))
    crashes = logging.getLogger("happy.crash")
    before, threads_before = sys.excepthook, threading.excepthook

    def crashed(kind, error, tb):
        crashes.critical("crashed", exc_info=(kind, error, tb))
        before(kind, error, tb)

    def thread_crashed(args):
        crashes.critical("a thread crashed", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        threads_before(args)

    sys.excepthook = crashed
    threading.excepthook = thread_crashed
