"""HOW FAR THE PHONE HAS GOT WITH SENDING ITS MESSAGE HISTORY, KEPT ON DISK SO A RESTART STILL KNOWS.

A LINK BRINGS THE RECENT CHATS FIRST AND THE FULL HISTORY LATER. ON A REAL LINK THE RECENT CHATS
WERE IN WITHIN 25 SECONDS, THE PHONE THEN SAID NOTHING FOR THREE MINUTES, AND THE FULL HISTORY
TOOK ANOTHER MINUTE: 3,484 MESSAGES BECAME 86,500. THE OLD "DONE" CAME AFTER FIVE QUIET SECONDS,
SO HAPPY CALLED THE SYNC FINISHED AND READ A CHAT'S LAST MESSAGE FROM MONTHS BEFORE.
"""

import time

# WHATSAPP'S OWN KINDS OF BUNDLE.
BOOTSTRAP, FULL, RECENT = 0, 2, 3

# THE PHONE MAY NEVER SEND THE FULL HISTORY, SO THIS LONG WITHOUT A BUNDLE WHILE CONNECTED ENDS THE WAIT.
QUIET = 10 * 60

# THE RECENT CHATS' SHARE OF THE BAR: THEY ARE QUICK, AND MOST OF THE MESSAGES COME WITH THE FULL HISTORY.
RECENT_SHARE = 20


def fresh():
    """A link that has received nothing yet."""
    return {"recent": 0, "full": None, "finished": False, "heard": 0.0}


def remembered(saved, has_messages):
    """The record read back from the cache. A cache from before this record existed held a history that came in long ago."""
    if isinstance(saved, dict) and "finished" in saved:
        return {**fresh(), **saved}
    return {**fresh(), "finished": bool(has_messages)}


def bundle(state, kind, progress, now=None):
    """One bundle of history arrived, with WhatsApp's own percentage for its kind."""
    state["heard"] = now or time.time()
    progress = max(0, min(100, int(progress or 0)))
    if kind in (BOOTSTRAP, RECENT):
        state["recent"] = max(state.get("recent") or 0, progress)
    elif kind == FULL:
        state["full"] = max(state.get("full") or 0, progress)
        if progress >= 100:
            state["finished"] = True


def progress(state, connected_since=None, now=None):
    """(finished, percent, words). connected_since is when this connection came up, None while it is down: a phone that
    cannot reach Happy is not a phone that has nothing more to send."""
    now = now or time.time()
    if not state["finished"] and connected_since and now - max(state.get("heard") or 0, connected_since) > QUIET:
        state["finished"] = True
    if state["finished"]:
        return True, 100, "All your messages are here."
    full, recent = state.get("full"), state.get("recent") or 0
    if full is not None:
        return False, RECENT_SHARE + full * (100 - RECENT_SHARE) // 100, f"Getting older messages from your phone ({full}%)."
    if recent >= 100:
        return False, RECENT_SHARE, "Your recent chats are here. Waiting for your phone to send older messages."
    if not state.get("heard"):
        return False, 0, "Waiting for your phone to send your chats."
    return False, recent * RECENT_SHARE // 100, f"Getting your recent chats ({recent}%)."


def warning(percent):
    """What a reader of messages has to be told while the history is still coming."""
    return (f"WhatsApp is still bringing your message history over from the phone ({percent}% done). Until it finishes, "
            f"chats can be missing messages, even recent ones, so a chat's last message here may not be its real latest. "
            f"Say so when it matters.")
