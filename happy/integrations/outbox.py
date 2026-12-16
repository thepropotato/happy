"""What the person is told when they are not sitting waiting for it: where it goes, and the notes on their way to their phone.

Happy's app (integrations/phone.py) is how a note gets there; one that cannot go yet is kept and tried again.
"""

import json
import re
import time

from happy import history, jobs

# WHERE THEY ARE TOLD SOMETHING: ON THEIR PHONE, OR OUT LOUD AT THE COMPUTER. A REQUEST FROM THE APP CARRIES PHONE AS HOW IT CAME.
PHONE, COMPUTER = "phone", "computer"

SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    id      INTEGER PRIMARY KEY,
    made    REAL NOT NULL,
    text    TEXT NOT NULL,
    asked   TEXT NOT NULL DEFAULT '',
    until   REAL NOT NULL,
    tries   INTEGER NOT NULL DEFAULT 0,
    next    REAL NOT NULL DEFAULT 0,
    over    INTEGER NOT NULL DEFAULT 0
);
"""
# NEWS OLDER THAN THIS HELPS NOBODY ANY MORE; A QUESTION ABOUT A PROMPT GOES STALE FAR SOONER.
KEPT = 24 * 3600
# HOW LONG TO WAIT BEFORE TRYING THEIR PHONE AGAIN AFTER EACH TIME A NOTE WOULD NOT GO; THE LAST ONE REPEATS.
PAUSES = (5, 15, 60, 300)
# A NOTE THAT GOES OUT LATER THAN THIS SAYS WHEN IT WAS MEANT FOR.
LATE = 120


def plain(text):
    """The words without Markdown's marks, for a line of preview."""
    words = re.sub(r"!?\[([^\]]+)\]\(\S+?\)", r"\1", text or "")
    return re.sub(r"[*_~`#>]", "", re.sub(r"^(\s*)[-*+]\s+", r"\1• ", words, flags=re.M))


def asked_from():
    """Where the request under way was made: on their phone, or at the computer."""
    return PHONE if (jobs.origin() or {}).get("how") == PHONE else COMPUTER


def phone_ready():
    """Whether there is a way to reach their phone; read fresh, since one can be set up while Happy runs."""
    from happy.integrations import phone

    return phone.paired()


def chosen(where):
    """(where to tell them, what is in the way): the place they named, else where they are asking from."""
    place = where or asked_from()
    if place == PHONE and not phone_ready():
        return COMPUTER, "your app is not on their phone yet (Settings > Phone adds it), so it cannot go there"
    return place, ""


def said(place):
    """Where a note will reach them, for a tool to state, so it is never left to be guessed."""
    return "on their phone" if place == PHONE else "out loud at this computer"


def connect():
    db = history.connect()
    db.executescript(SCHEMA)
    return db


def leave(text, asked=None, keep=KEPT, now=None):
    """Puts a note in the outbox for their phone, as a reply to the message it is about when there is one."""
    now = now or time.time()
    with history.lock, connect() as db:
        return db.execute("INSERT INTO outbox (made, text, asked, until) VALUES (?, ?, ?, ?)",
                          (now, text, json.dumps(asked) if asked else "", now + keep)).lastrowid


def waiting(now=None):
    """The notes to try now, oldest first; the ones nobody needs any more are dropped."""
    now = now or time.time()
    with history.lock, connect() as db:
        db.execute("UPDATE outbox SET over = 1 WHERE over = 0 AND until < ?", (now,))
        rows = db.execute("SELECT * FROM outbox WHERE over = 0 AND next <= ? ORDER BY id", (now,)).fetchall()
    return [{**dict(row), "asked": json.loads(row["asked"]) if row["asked"] else None} for row in rows]


def deliver(send, now=None):
    """Gives each waiting note to send(text, asked); one it does not take stays for later."""
    for note in waiting(now):
        at = now or time.time()
        text = note["text"]
        if at - note["made"] > LATE:
            from datetime import datetime

            from happy import timing

            text += f"\n\n(From {timing.spoken(datetime.fromtimestamp(note['made']))}; I couldn't reach your phone until now.)"
        if send(text, note["asked"]):
            with history.lock, connect() as db:
                db.execute("UPDATE outbox SET over = 1 WHERE id = ?", (note["id"],))
            continue
        pause = PAUSES[min(note["tries"], len(PAUSES) - 1)]
        with history.lock, connect() as db:
            db.execute("UPDATE outbox SET tries = tries + 1, next = ? WHERE id = ?", (at + pause, note["id"]))
