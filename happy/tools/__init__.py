"""Every action Happy can take, described once and handed to whichever brain is in charge."""

import asyncio
import contextvars
import inspect
import os
import json
import re
import time
import types
import typing
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Literal, get_args, get_origin


# HOW LONG A TOOL IS WAITED ON BEFORE HAPPY STOPS WAITING AND SAYS SO.
WAIT = 90.0
# HOW OFTEN A RUNNING TOOL IS CHECKED FOR A macOS PROMPT IT MAY BE STUCK BEHIND.
EVERY = 2.0
# A MOMENT FOR A DIALOG TO COME UP AFTER A STEP THAT WORKS THE SCREEN.
SETTLE = 0.6


@dataclass
class Image:
    png: bytes
    note: str = ""

    @property
    def mime(self):
        """What the bytes are, whatever the field is called: a screenshot is a JPEG now, and a picture file can be either."""
        data = self.png
        if data.startswith(b"\xff\xd8"):
            return "image/jpeg"
        if data.startswith(b"GIF8"):
            return "image/gif"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        return "image/png"


@dataclass
class Watch:
    """How a reminder watches a tool, for "tell me when": every so many seconds its answer is read again and compared."""

    every: float
    # (args) -> (name, args): WHAT IS WATCHED, NAMED FOR THE PERSON, AND ARGUMENTS THAT STILL MEAN IT TOMORROW. LookupError SAYS WHY NOT.
    pin: Callable | None = None
    # (event) -> (what is new, state to keep), OR None WHEN IT COULD NOT BE READ. WITHOUT IT THE TOOL'S ANSWER IS COMPARED WITH THE LAST.
    news: Callable | None = None
    # WHETHER WHAT IS NEW IS ONLY A DIFFERENCE IN TEXT, WHICH A MODEL WEIGHS BEFORE THE PERSON IS TOLD.
    weighed: bool = True


@dataclass
class Tool:
    name: str
    fn: Callable
    description: str
    schema: dict
    say: str = ""
    label: str = ""
    local_only: bool = False
    needs: Callable | None = None
    check: Callable | None = None
    looks: bool = False
    sees: bool = False
    front: bool = False
    wait: float = WAIT
    watch: Watch | None = None
    params: dict = field(default_factory=dict)

    def ready(self):
        return self.needs is None or bool(self.needs())

    def refuse(self, args):
        """Why these arguments are turned away before anything is drawn, or None to go ahead."""
        return self.check(args) if self.check else None

    def show(self, args):
        if callable(self.label):
            return self.label(args)
        try:
            return (self.label or self.name.replace("_", " ")).format(**{k: v for k, v in args.items() if v not in (None, "")})
        except (KeyError, IndexError):
            return self.name.replace("_", " ")


REGISTRY: dict[str, Tool] = {}
reporter: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar("reporter", default=None)
# THE TURN'S OWN EVENT SINK, SO A TOOL THAT WORKS THROUGH ANOTHER AGENT SHOWS EACH OF ITS STEPS AS A ROW.
shown: contextvars.ContextVar[Callable | None] = contextvars.ContextVar("shown", default=None)


class ThisTurn:
    """A value for the turn under way, readable from any task: a brain may run its tools on a task of its own,
    where a context variable set before the turn never arrives."""

    def __init__(self):
        self.value = None

    def get(self):
        return self.value

    def set(self, value):
        """Hands back what it held, for reset, as a context variable does."""
        before, self.value = self.value, value
        return before

    def reset(self, before):
        self.value = before


# WHETHER THIS TURN WAS STARTED BY A JOB'S NEWS OR A TIMER, NOT BY THE PERSON: NOTHING IN IT CAN COUNT AS THEIR YES.
unprompted = ThisTurn()
# WHAT THE PERSON SAID THIS TURN, FOR A TOOL THAT MUST NOT GO BEYOND IT; None OUTSIDE A TURN. SET BY THE APP BEFORE ANY BRAIN
# RUNS, SO EVERY BRAIN'S TOOLS ARE HELD TO THE SAME WORDS.
asked = ThisTurn()
# WHAT EVERY TOOL HANDED BACK THIS TURN, SO A NAME A TOOL SHOWED COUNTS AS KNOWN.
seen = ThisTurn()
# WHAT TOOLS PUT IN FRONT OF THE PERSON WORD FOR WORD THIS TURN: IT GOES UNDER THE ANSWER AS IT IS, AND IS NOT READ ALOUD.
handed = ThisTurn()
# THE APP IN FRONT WHEN HAPPY LAST SAW OR WORKED THE SCREEN THIS TURN; None WHEN A STEP MAY HAVE BROUGHT ANOTHER FORWARD.
stage = ThisTurn()
GENERIC = {"the", "a", "an", "my", "this", "that", "file", "folder", "document", "doc", "of", "in", "on", "for", "and",
           "pdf", "txt", "docx", "xlsx", "pptx", "png", "jpg", "jpeg", "md", "csv", "zip", "json"}


def said_lately():
    """What the person said this turn and the exchange just before it, or None when the backend cannot say."""
    from happy import history

    words = asked.get()
    if words is None:
        return None
    # THIS TURN'S REQUEST AND THE ONE BEFORE, SO "YES" TO "SEND IT TO JANE?" OR "TELL HER" STILL NAMES HER.
    return " ".join([words] + [f"{turn['request']} {turn['reply']}" for turn in history.recent(limit=2)]).lower()


def their_words():
    """What the person said this turn and in the two requests before, without Happy's replies, or None when the backend cannot say."""
    from happy import history

    words = asked.get()
    if words is None:
        return None
    return " ".join([words] + [turn["request"] for turn in history.recent(limit=2)]).lower()


def named_file(args):
    """A file name nobody gave: not in what they said lately, not a real path, and not in anything a tool showed this turn."""
    from pathlib import Path

    what = (args.get("what") or "").strip().strip('"')
    said = said_lately()
    if said is None or not what or Path(what).expanduser().exists():
        return None
    known = said + " " + " ".join(seen.get() or []).lower()
    words = [w for w in re.split(r"[^\w']+", what.lower()) if w and w not in GENERIC]
    if all(w in known for w in words):
        return None
    # A NAME NOBODY GAVE IS A GUESS, AND A SEARCH FOR IT WOULD ONLY LEAD AWAY FROM WHAT THE TOOLS ALREADY SHOWED.
    return (f"Error: no file was looked for: nobody named a file called {what}, and no tool showed one. "
            "Do not guess at files. Answer from what your tools already gave you, or ask which file they mean.")


def report(text):
    """Lets a long-running tool tell the person how it is getting on."""
    hook = reporter.get()
    if hook:
        hook(text)


def json_type(hint):
    origin = get_origin(hint)
    if origin is Annotated:
        base, *meta = get_args(hint)
        out = json_type(base)
        notes = [m for m in meta if isinstance(m, str)]
        if notes:
            out["description"] = notes[0]
        return out
    if origin is Literal:
        return {"type": "string", "enum": list(get_args(hint))}
    if origin in (typing.Union, types.UnionType):
        options = [a for a in get_args(hint) if a is not type(None)]
        return json_type(options[0])
    if origin in (list, tuple):
        inner = get_args(hint)
        return {"type": "array", "items": json_type(inner[0]) if inner else {"type": "string"}}
    return {
        str: {"type": "string"},
        int: {"type": "integer"},
        float: {"type": "number"},
        bool: {"type": "boolean"},
        dict: {"type": "object"},
    }.get(hint, {"type": "string"})


def schema_of(fn):
    hints = typing.get_type_hints(fn, include_extras=True)
    props, required = {}, []
    for name, param in inspect.signature(fn).parameters.items():
        props[name] = json_type(hints.get(name, str))
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "object", "properties": props, "required": required}


def tool(say="", label="", local_only=False, needs=None, check=None, looks=False, sees=False, front=False, wait=WAIT, watch=None):
    """Registers a function as a tool; its docstring is what the model reads. looks: it works the screen or another
    app, so what pops up after it is checked and told. sees: it is of use only to a brain that can see pictures. front: it acts on whatever app is in
    front, and keeps track of which one that is. wait: how long it may take before Happy stops waiting for it.
    watch: how a reminder can watch it."""

    def wrap(fn):
        doc = inspect.cleandoc(fn.__doc__ or fn.__name__) + (" A reminder can watch this." if watch else "")
        schema = schema_of(fn)
        REGISTRY[fn.__name__] = Tool(
            name=fn.__name__, fn=fn, description=doc, schema=schema, say=say, label=label,
            local_only=local_only, needs=needs, check=check, looks=looks, sees=sees, front=front, wait=wait, watch=watch, params=schema["properties"],
        )
        return fn

    return wrap


def coerce(value, spec):
    """Turns what a small model wrote into what the function expects."""
    kind = spec.get("type")
    if value is None:
        return None
    if kind == "integer":
        if isinstance(value, str):
            value = value.strip().rstrip("%").strip()
        return int(round(float(value)))
    if kind == "number":
        return float(str(value).rstrip("%"))
    if kind == "boolean":
        if isinstance(value, str):
            return value.strip().lower() in ("true", "yes", "1", "on")
        return bool(value)
    if kind == "array":
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                value = parsed if isinstance(parsed, list) else [parsed]
            except json.JSONDecodeError:
                value = [part.strip() for part in value.split(",") if part.strip()]
        return [coerce(v, spec.get("items", {})) for v in value]
    if kind == "string":
        if isinstance(value, (dict, list)):
            return json.dumps(value)
        value = str(value)
        if "enum" in spec and value not in spec["enum"]:
            lowered = {e.lower(): e for e in spec["enum"]}
            if value.lower() not in lowered:
                raise ValueError(f"must be one of {spec['enum']}")
            value = lowered[value.lower()]
        return value
    return value


def prepare(tool_, args):
    args = dict(args or {})
    clean = {}
    for name, spec in tool_.params.items():
        if name in args and args[name] not in (None, ""):
            try:
                clean[name] = coerce(args[name], spec)
            except (TypeError, ValueError) as error:
                raise ValueError(f"{name}: {error}") from None
    missing = [n for n in tool_.schema["required"] if n not in clean]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    return clean


def plainly(error):
    """What went wrong in a few words: a script that failed or hung is not quoted back, since it could end up spoken."""
    import subprocess

    if isinstance(error, subprocess.TimeoutExpired):
        program = os.path.basename(str(error.cmd[0] if isinstance(error.cmd, (list, tuple)) else error.cmd).split()[0])
        about = "the app" if program == "osascript" else program
        return f"{about} did not answer within {error.timeout:.0f} seconds; it may be showing a dialog or be busy."
    if isinstance(error, subprocess.CalledProcessError):
        said = (error.stderr or error.output or "")
        said = said.decode(errors="replace") if isinstance(said, bytes) else str(said)
        return said.strip().splitlines()[-1][:300] if said.strip() else f"it stopped with code {error.returncode}."
    return str(error)[:500]


async def call(name, args):
    """Runs a tool and always comes back with something the model can read."""
    tool_ = REGISTRY.get(name)
    if tool_ is None:
        return f"Error: there is no tool called {name}."
    refused = tool_.refuse(args)
    if refused:
        return refused
    try:
        clean = prepare(tool_, args)
    except ValueError as error:
        return f"Error: bad arguments for {name} ({error}). Call it again with fixed arguments."
    from happy.system import popups

    before = await asyncio.to_thread(popups.snapshot)
    if tool_.looks and not tool_.front:
        stage.set(None)
    job = asyncio.ensure_future(tool_.fn(**clean) if inspect.iscoroutinefunction(tool_.fn) else asyncio.to_thread(tool_.fn, **clean))
    started = time.monotonic()
    while not job.done():
        try:
            await asyncio.wait({job}, timeout=EVERY)
        except asyncio.CancelledError:
            # TALKED OVER OR TOLD TO STOP: THE STEP STOPS TOO.
            job.cancel()
            raise
        if job.done():
            break
        # A STEP macOS STOPPED TO ASK ABOUT WAITS FOR A CLICK THAT MAY NEVER COME; HAPPY SAYS SO INSTEAD OF FREEZING.
        asking = await asyncio.to_thread(popups.prompt, before, waiting)
        if asking and await asyncio.to_thread(popups.settled, asking):
            # IT ONLY ASKED FOR WHAT THE PERSON HAD ALREADY ASKED FOR, SO THE STEP SIMPLY GOES ON.
            continue
        if asking:
            return stuck(name, asking, job)
        if time.monotonic() - started > tool_.wait:
            job.add_done_callback(lambda done: done.cancelled() or done.exception())
            note = await look_after(before)
            return (f"Error: {name} was still going after {tool_.wait:.0f} seconds, so it was left running and not waited "
                    f"for. Say it is taking too long; don't say it worked.{note}")
    try:
        result = job.result()
    except Exception as error:
        result = f"Error: {name} failed: {plainly(error)}"
    if tool_.looks:
        await asyncio.sleep(SETTLE)
        note = await look_after(before)
        if note:
            if isinstance(result, Image):
                result.note = (result.note or "") + note
            else:
                result = ("Done." if result is None else str(result)) + note
    shown = seen.get()
    if shown is not None:
        shown.append(str(getattr(result, "note", result)))
    return "Done." if result is None else result


# PROMPTS THAT HAVE A STEP WAITING BEHIND THEM, SO A LATER STEP STUCK ON THE SAME ONE IS TOLD AT ONCE.
waiting: set = set()
# THE STEP EACH OF THOSE PROMPTS HOLDS UP, BY THE PROMPT'S WINDOW, SO ANSWERING IT CAN HAND BACK WHAT THE STEP FOUND.
holding: dict = {}
# SET BY THE APP: CALLED WITH THE TOOL, THE PROMPT AND THE STILL-RUNNING STEP, SO IT CAN CARRY ON ONCE THE PROMPT IS ANSWERED.
on_hold: Callable | None = None


def stuck(name, asking, job):
    """A step held up by a macOS prompt: it is left running, and the model is told what the person has to answer."""
    from happy.system import popups

    waiting.add(asking["id"])
    popups.told.add(asking["id"])
    holding[asking["id"]] = (name, job)
    job.add_done_callback(lambda done: waiting.discard(asking["id"]))
    job.add_done_callback(lambda done: holding.pop(asking["id"], None))
    job.add_done_callback(lambda done: done.cancelled() or done.exception())
    if on_hold:
        try:
            on_hold(name, popups.described(asking, bare=True), job)
        except Exception:
            pass
    if asking.get("app") in popups.ANSWERABLE:
        return (f"Error: {name} is waiting on {popups.described(asking)}. Ask them in a few words, naming what it is for. "
                "The step carries on once it is answered. Don't try other ways meanwhile.")
    return (f"Error: {name} is waiting on {popups.described(asking)}. Tell them in a few words what it asks; you carry "
            "on by yourself once they answer it. Don't try other ways meanwhile.")


async def look_after(before):
    """What came up on screen since before, as a note for the model, or ""."""
    from happy.system import popups

    found = await asyncio.to_thread(popups.appeared, before)
    left = []
    for each in found:
        if not await asyncio.to_thread(popups.settled, each):
            left.append(each)
    popups.told.update(each["id"] for each in left if "id" in each)
    if not left:
        return ""
    found = left
    return "\n\nOn screen now: " + "; ".join(popups.described(each) for each in found) + "."


def changed(before, now):
    """The lines that went and the lines that came between two readings of the same thing, or "" when it says the same."""
    import difflib

    old, new = ([" ".join(each.split()) for each in text.splitlines() if each.strip()] for text in (before, now))
    return "\n".join(each for each in difflib.unified_diff(old, new, lineterm="", n=1) if not each.startswith(("---", "+++", "@@")))


def available(local=True):
    """The tools that can run right now, for the given kind of brain."""
    load()
    return [t for t in REGISTRY.values() if t.ready() and not (t.sees if local else t.local_only)]


def load():
    from happy.tools import apps, browser, coding, controls, downloads, files, location, notes, other_mcps, reminders, routines, screen, status, weather, web, whatsapp  # noqa: F401
