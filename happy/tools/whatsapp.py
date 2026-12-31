"""WhatsApp for local models: a few plain tools over the WhatsApp MCP server, with the searching done here."""

import json
import re
import time
from typing import Annotated

from happy.integrations.mcp import hub
from happy.tools import Watch, asked, report, said_lately, their_words, tool


def connected():
    return hub.get("whatsapp") is not None


async def ask(name, **args):
    result = await hub.call("whatsapp", name, {k: v for k, v in args.items() if v not in (None, "", [])})
    text = result if isinstance(result, str) else result.note
    try:
        found = json.loads(text)
    except ValueError:
        return text
    # THE SERVER'S WARNING WHILE HISTORY IS STILL COMING; noted SAYS IT ONCE FOR THE WHOLE TOOL INSTEAD.
    if isinstance(found, dict) and found.pop("history_still_loading", None) is not None and set(found) == {"results"}:
        return found["results"]
    return found


def loading():
    """The warning to give while the phone is still sending its history, else ""."""
    from happy.integrations import whatsapp
    from whatsapp_server.history import warning

    synced = whatsapp.sync()
    return warning(synced["percent"]) if synced and not synced["complete"] else ""


def noted(fn):
    """A tool that reads messages, whose answer says so while the history is still coming, since newer ones may not
    have arrived yet."""
    import asyncio
    import functools

    @functools.wraps(fn)
    async def reading(*args, **kwargs):
        answer = await fn(*args, **kwargs)
        note = await asyncio.to_thread(loading)
        return f"{answer}\n\n{note}" if note and isinstance(answer, str) else answer

    return reading


def when(message):
    stamp = message.get("timestamp")
    if not stamp:
        return message.get("time", "")[:16]
    age = time.time() - stamp
    fmt = "%I:%M %p" if age < 86400 else "%a %d %b, %I:%M %p" if age < 86400 * 300 else "%d %b %Y"
    return time.strftime(fmt, time.localtime(stamp)).lstrip("0")


def me():
    from happy.agent.prompt import owner

    return owner()


def line(message, with_chat=True, them="Them"):
    # THEIR OWN MESSAGES GO UNDER THEIR OWN NAME, SINCE "Me" DOES NOT SAY WHO.
    who = me() if message.get("fromMe") else (message.get("from") or "").split(" (")[0] or them
    # A PHOTO NOT DOWNLOADED YET STILL HAS ITS TYPE, WHICH SAYS WHAT THE MESSAGE IS.
    kind = message.get("mediaType") or (message.get("type") if message.get("type") not in (None, "chat", "text") else None)
    body = message.get("body") or ""
    if kind and body != f"[{kind}]":
        body = f"[{kind}] {body}".strip()
    # A STICKER'S FILE NAME IS A HASH, WHICH MEANS NOTHING TO A READER.
    if message.get("filename") and kind != "sticker":
        body += f" (file {message['filename']})"
    where = f" in {message.get('chatName')}" if with_chat and message.get("chatName") else ""
    return f"[{when(message)}{where}] {who}: {body}"


def listing(messages, with_chat=True, them="Them"):
    if isinstance(messages, str):
        return messages
    if isinstance(messages, dict):
        found = messages.get("messages") or messages.get("results")
        if found is None:
            return messages.get("user_message") or messages.get("message") or json.dumps(messages)[:1500]
        messages = found
    if not messages:
        return "No messages found."
    return "\n".join(line(m, with_chat, them) for m in messages)


@tool(say="Checking WhatsApp.", label="Checking WhatsApp", needs=connected)
@noted
async def whatsapp_unread():
    """Who has sent unread WhatsApp messages, and the latest from each."""
    data = await ask("get_unread_messages")
    if not isinstance(data, dict):
        return data
    chats = data.get("unread_chats") or []
    if not chats:
        return "No unread WhatsApp messages."
    chats = [c for c in chats if not c.get("pollVotesOnly")]
    for c in chats:
        saw(c.get("id"))
    rows = [f"{numbered(c['name'], c.get('number'))}: {c['unread']} unread, last from {c.get('lastMessageFrom') or c['name']}: {c.get('lastMessage', '')}"
            for c in chats]
    return f"{data.get('unread_messages', '?')} unread messages in {len(rows)} chats:\n" + "\n".join(rows)


def numbered(name, number):
    """A name as a tool shows it, with the number when somebody else goes by it too; a lookup takes it back as it is."""
    return f"{name} (number {number})" if number else name


# WHOSE MESSAGES WERE PUT IN FRONT OF THEM, BY CHAT: WHEN, AND THE REQUEST IT WAS A GUESS IN, OR None WHEN IT WAS NOT ONE.
lately = {}
# HOW LONG A NAME ON ITS OWN STILL MEANS THE PERSON WHOSE MESSAGES THEY WERE TOLD OF.
LATELY = 600


def saw(jid, guessed=False):
    if jid:
        lately[jid] = time.time(), asked.get() if guessed else None


def in_front(person):
    """Whether they were told of this person's messages lately. A guess counts from their next request, once they have heard who it was."""
    at, guess = lately.get(person["jid"], (0, None))
    # A NAME INSIDE A GROUP'S IS NOT THE GROUP, SO READING ONE NEVER TURNS A PERSON'S NAME INTO IT.
    if person.get("group"):
        return False
    return time.time() - at < LATELY and (guess is None or guess != asked.get())


def lookup(name):
    """What to look a person up by: whoever a nickname is kept for, and the number when one comes with the name."""
    from whatsapp_server import contacts

    kept = contacts.recall(name.strip(), "whatsapp") or name.strip()
    return number_in(kept) or kept


def number_in(who):
    """The digits of a phone number given for a person, alone or after the name as numbered() writes it, else ""."""
    inside = re.search(r"\(number (\d+)\)\s*$", who)
    text = inside[1] if inside else who.strip()
    figures = re.sub(r"\D", "", text)
    return figures if len(figures) >= 7 and re.fullmatch(r"\+?[\d\s().-]+", text) else ""


def gave(number, said, least=7):
    """Whether what was said holds this number, however its digits are spaced and with or without the country code."""
    for run in re.findall(r"\d+(?:[\s().-]{1,3}\d+)*", said):
        groups = re.findall(r"\d+", run)
        for start in range(len(groups)):
            digits = ""
            for group in groups[start:]:
                digits += group
                if len(digits) > 17:
                    break
                # A LEADING ZERO ONLY STANDS IN FOR THE COUNTRY CODE.
                spoken = digits.lstrip("0")
                if len(spoken) >= least and (number.endswith(spoken) or len(number) >= 7 and spoken.endswith(number)):
                    return True
    return False


def meant(people, said, told=False):
    """Of several people a name fits, the one the conversation points to: by the number they gave, or whose messages they were just
    told of. Asked which one, only their answer counts."""
    ways = [lambda p: p["number"] and gave(p["number"], said or "")]
    ways = [lambda p: p["number"] and gave(p["number"], asked.get() or "", least=4)] + ways if told else ways + [in_front]
    for fits in ways:
        narrowed = [person for person in people if fits(person)]
        if len(narrowed) == 1:
            return narrowed
    return people


def labels(people):
    """What to call each of them so they can be told apart: the name, with the number's ending when another goes by it."""
    names = [person["name"].lower() for person in people]
    return [person["name"] if names.count(person["name"].lower()) == 1 else
            f"{person['name']} ending {' '.join(person['number'][-4:])}" if person["number"] else f"{person['name']} with no number shown"
            for person in people]


def about(people):
    """How each of them is passed to a tool and when they last wrote, for matching what the person says about the one they mean."""
    names = [person["name"].lower() for person in people]
    facts = []
    for label, person in zip(labels(people), people):
        parts = [f"is passed as {person['number'] or person['jid']}"] if names.count(person["name"].lower()) > 1 else []
        if person.get("wrote"):
            parts.append(f"last wrote at {when({'timestamp': person['wrote']})}{', still unread' if person.get('unread') else ''}")
        elif not person.get("group"):
            parts.append("has written nothing")
        if parts:
            facts.append(f"{label} {' and '.join(parts)}.")
    return " ".join(facts)


async def whose(chat):
    """Whose chat a name opens: the name to show, what to look the messages up by, and a note when others go by that name."""
    import asyncio

    bare = re.sub(r"\s*\([^()]*\)$", "", chat.strip()) or chat
    looked = lookup(chat)
    people = await asyncio.to_thread(recipients, looked)
    if isinstance(people, str) or not people:
        return bare, chat, ""
    exact = spelled(looked, people)
    chosen = meant(exact, said_lately())
    # WITH NOTHING TO POINT AT ONE OF THEM, READING OPENS THE ONE WHO WROTE LAST AND SAYS SO.
    person = max(chosen, key=lambda p: p.get("wrote") or 0)
    saw(person["jid"], guessed=len(chosen) > 1)
    if len(exact) == 1:
        return (person["name"] if number_in(chat) else bare), person["jid"], ""
    others = [label for label, other in zip(labels(exact), exact) if other is not person]
    return (numbered(person["name"], person["number"]), person["jid"],
            f"'{bare}' also fits {', '.join(others[:6])}, whose chat this is not. Say which one this is.")


def bridge(path, **params):
    """A read straight from the WhatsApp bridge, for what the MCP server has no tool for."""
    import httpx

    from happy.integrations import whatsapp

    try:
        return httpx.get(f"{whatsapp.BASE}{path}", params=params, headers=whatsapp.headers(), timeout=15).json()
    except (httpx.HTTPError, ValueError) as error:
        return f"Could not reach WhatsApp: {error}"


# A DAY IS READ FROM THIS MANY OF THE CHAT'S NEWEST MESSAGES, AND SHOWN IN THIS MANY CHARACTERS, NEWEST KEPT.
DAY_READ = 600
DAY_BUDGET = 3400


def day_bounds(day):
    """The start and end of a day they named, in their own time, or None when it is not a day."""
    import datetime

    word = day.strip().lower()
    today = datetime.date.today()
    if word == "today":
        date = today
    elif word == "yesterday":
        date = today - datetime.timedelta(days=1)
    else:
        try:
            date = datetime.date.fromisoformat(word)
        except ValueError:
            return None
    start = time.mktime(date.timetuple())
    return start, time.mktime((date + datetime.timedelta(days=1)).timetuple())


def without_reactions(messages):
    """The messages that say something, and how many reactions were left out: an emoji on a message is not a message."""
    said = [m for m in messages if m.get("type") != "reaction"]
    return said, len(messages) - len(said)


async def whole_day(chat, day, where, others=""):
    bounds = day_bounds(day)
    if bounds is None:
        return "Error: day is 'today', 'yesterday' or a date like 2026-10-26."
    data = await messages_in(where, DAY_READ)
    if not isinstance(data, list) or not data:
        return listing(data, with_chat=False)
    data = sorted(data, key=lambda m: m.get("timestamp") or 0)
    said, reactions = without_reactions([m for m in data if bounds[0] <= (m.get("timestamp") or 0) < bounds[1]])
    if not said:
        return f"Nothing was said in {chat} {day}" + (f", only {reactions} reactions." if reactions else ".")
    lines = [line(m, False, chat) for m in said]
    kept, size = [], 0
    for text in reversed(lines):
        size += len(text) + 1
        if size > DAY_BUDGET:
            break
        kept.insert(0, text)
    notes = [f"Chat with {chat}, {day}, oldest first: {len(said)} messages"
             + (f", and {reactions} reactions left out." if reactions else ".")
             + f" Lines from {me()} are {me()}'s own messages."] + ([others] if others else [])
    if len(data) == DAY_READ and (data[0].get("timestamp") or 0) > bounds[0]:
        notes.append(f"Only the last {len(said)} messages of that day were synced.")
    if len(kept) < len(lines):
        notes.append(f"The {len(lines) - len(kept)} earliest messages of that day are not shown; these are the latest.")
    return "\n".join(notes) + "\n\n" + "\n".join(kept)


# A MESSAGE CAN REACH THIS COMPUTER AFTER A NEWER ONE DID, SO EACH LOOK GOES BACK THIS FAR; THE IDS ALREADY TOLD KEEP IT TO ONCE.
OVERLAP = 600
REMEMBERED = 300
# HOW MANY MESSAGES OF ONE CHAT ARE QUOTED IN A SINGLE NOTE, AND HOW MUCH OF EACH.
QUOTED, LENGTH = 3, 280


async def chat_pinned(args):
    """The one chat a reminder is to watch, by its id; with none named, anyone who writes to them directly."""
    import asyncio

    who = (args.get("chat") or "").strip()
    if not who:
        return "anyone's messages to them on WhatsApp", {}
    looked = lookup(who)
    people = await asyncio.to_thread(recipients, looked)
    if isinstance(people, str):
        raise LookupError(people.replace("not sent: ", ""))
    people = meant(spelled(looked, people), said_lately())
    if not people:
        raise LookupError(f"Nobody called {who} is on their WhatsApp. Ask who they mean.")
    if len(people) > 1:
        raise LookupError(f"'{who}' fits {', '.join(labels(people[:6]))}. Ask which one. {about(people[:6])}".strip())
    return f"messages from {people[0]['name']} on WhatsApp", {"chat": people[0]["name"], "jid": people[0]["jid"]}


async def message_news(event):
    """What was written in the watched chat since the last look, up to when the reminder ends."""
    import asyncio

    from happy.integrations import whatsapp

    state = event["state"] or {"since": int(event["made"]), "told": []}
    received = await asyncio.to_thread(whatsapp.received, state["since"])
    # WITH THE BRIDGE DOWN NOTHING IS SETTLED: WHAT CAME MEANWHILE IS TOLD WHEN IT IS BACK.
    if received is None:
        return None
    jid, told = event["args"].get("jid"), set(state["told"])

    def wanted(message):
        at = message.get("timestamp") or 0
        if message["id"] in told or at < max(state["since"], int(event["made"])) or event["until"] and at > event["until"]:
            return False
        # WITH NOBODY NAMED IT IS PEOPLE WRITING TO THEM: EVERY LINE OF EVERY GROUP WOULD NEVER STOP RINGING.
        return message.get("chatJid") == jid if jid else not message.get("isGroup")

    new = sorted(filter(wanted, received), key=lambda m: m["timestamp"])
    if not new:
        return "", state
    for message in new:
        saw(message.get("chatJid"))
    return quoted(new), {"since": max(state["since"], new[-1]["timestamp"] - OVERLAP), "told": (state["told"] + [m["id"] for m in new])[-REMEMBERED:]}


def quoted(messages):
    """Who wrote, and their words, chat by chat."""
    def words(message):
        kind = message.get("mediaType") or message.get("type") or "chat"
        body = " ".join((message.get("body") or "").split())
        if kind not in ("chat", "text") and body != f"[{kind}]":
            body = f"[{kind}] {body}".strip()
        return body if len(body) <= LENGTH else body[:LENGTH].rstrip() + "…"

    chats = {}
    for message in messages:
        chats.setdefault(message.get("chatJid"), []).append(message)
    lines = []
    for said in chats.values():
        group, name = said[0].get("isGroup"), said[0].get("chatName") or "Someone"
        shown = [f"{m.get('from') or 'Someone'}: “{words(m)}”" if group else f"“{words(m)}”" for m in said[-QUOTED:]]
        lines.append(f"{f'New in {name}' if group else f'{name} messaged you'}{f' {len(said)} times, the latest' if len(said) > QUOTED else ''}: {' '.join(shown)}")
    return "\n".join(lines)


@tool(say="Opening that chat.", label="Reading the chat with {chat}", needs=connected,
      watch=Watch(3, pin=chat_pinned, news=message_news, weighed=False))
@noted
async def whatsapp_read(
    chat: Annotated[str, "person or group name, a short partial name is fine, or the number a tool showed beside the name; empty for the newest messages from anyone"] = "",
    count: Annotated[int, "how many recent messages"] = 10,
    people_only: Annotated[bool, "with no chat: true to leave groups out"] = False,
    day: Annotated[str, "'today', 'yesterday' or YYYY-MM-DD for all of that day's messages in the chat; empty for the latest few"] = "",
):
    """Read what someone said on WhatsApp, or whether they wrote at all, like 'any word from Jane' or 'has Jane replied': the latest messages in their chat, newest last, and the last thing they wrote. With a day, everything said in the chat that day, for what a chat was about or a summary of it. With no chat, the newest messages received across all chats."""
    if not chat.strip():
        import asyncio

        # TEN IS THE DEFAULT FOR ONE CHAT; ACROSS EVERY CHAT "THE LAST MESSAGE" WANTS ONLY THE NEWEST FEW.
        wanted = 3 if count == 10 else max(1, min(count, 10))
        found = await asyncio.to_thread(bridge, "/latest", limit=wanted, people="1" if people_only else "0")
        if isinstance(found, str) or not found:
            return found or "No messages received yet."
        for m in found:
            saw(m.get("chatJid"))
        return "Newest received, newest first:\n" + "\n".join(
            line({**m, "chatName": numbered(m.get("chatName"), m.get("chatNumber"))}) + (" (group)" if m.get("isGroup") else "") for m in found)
    chat, where, others = await whose(chat)
    if day.strip():
        return await whole_day(chat, day, where, others)
    count = max(1, min(count, 50))
    # REACTIONS ARE FETCHED PAST AND LEFT OUT, SO THE COUNT IS OF MESSAGES THAT SAY SOMETHING.
    data = await messages_in(where, min(count * 3, 150))
    if not isinstance(data, list) or not data:
        return listing(data, with_chat=False)
    data = sorted(data, key=lambda m: m.get("timestamp") or 0)
    data = without_reactions(data)[0][-count:] or data[-1:]
    theirs = [m for m in data if not m.get("fromMe")]
    if not theirs:
        older = await messages_in(where, 1, received_only=True)
        theirs = older if isinstance(older, list) else []
    # WHO SAID THE LAST THING IS STATED, NOT LEFT TO BE WORKED OUT.
    notes = [f"Chat with {chat}, newest last. Lines from {me()} are {me()}'s own messages."] + ([others] if others else [])
    if data[-1].get("fromMe"):
        notes.append(f"The newest message is {me()}'s own, not {chat}'s.")
    notes.append(f"The last message from {chat}: {line(theirs[-1], False, chat)}" if theirs
                 else f"{chat} has sent nothing in the messages synced so far.")
    return "\n".join(notes) + "\n\n" + listing(data, with_chat=False, them=chat)


async def messages_in(chat, count, received_only=False):
    """One chat's newest messages, as a list when the chat was found, or what went wrong."""
    data = await ask("get_messages", contact=[chat], limit=count, received_only=received_only)
    if isinstance(data, dict) and isinstance(data.get(chat), list):
        return data[chat]
    if isinstance(data, dict) and len(data) == 1 and isinstance(next(iter(data.values())), list):
        return next(iter(data.values()))
    return data


@tool(say="Counting up your chats.", label="WhatsApp stats", needs=connected)
@noted
async def whatsapp_stats():
    """Numbers and patterns across all of WhatsApp: how many chats and groups, unread, today's and this week's activity, busiest chats, the biggest groups, and who is waiting on a reply."""
    import asyncio

    data = await asyncio.to_thread(bridge, "/stats")
    if isinstance(data, str):
        return data
    busiest = ", ".join(f"{b['name']}{' (group)' if b['isGroup'] else ''} {b['messages']}" for b in data["busiest_this_week"]) or "none"
    waiting = "; ".join(f"{w['name']} ({when(w)}): {w['said'] or '[' + (w.get('kind') or 'message') + ']'}"
                        for w in data["waiting_on_your_reply"]) or "nobody"
    biggest = ", ".join(f"{g['name']} ({g['members']} members)" for g in data["biggest_groups"]) or "none"
    today = ", ".join(f"{b['name']}{' (group)' if b['isGroup'] else ''} {b['messages']}" for b in data.get("busiest_today", []))
    return (f"{data['chats']} chats: {data['people_chats']} with people and {data['groups']} groups, {data['archived']} archived. "
            f"{data['contacts']} contacts. Unread: {data['unread_messages']} messages in {data['unread_chats']} chats.\n"
            f"Today: {data['today']['received']} received and {data['today']['sent']} sent, across {data['today']['chats']} chats"
            f"{': ' + today if today else ''}. "
            f"This week: {data['this_week']['received']} received, {data['this_week']['sent']} sent.\n"
            f"Busiest this week (messages): {busiest}.\nWaiting on your reply: {waiting}.\nBiggest groups: {biggest}.\n"
            f"Counted from {data['messages_synced']} messages synced since {data['synced_since']}.")


@tool(say="Searching your chats.", label="Searching WhatsApp for {words}", needs=connected)
@noted
async def whatsapp_search(
    words: Annotated[str, "words that appear in the message; empty for any"] = "",
    chat: Annotated[str, "limit to one person or group"] = "",
    sent_by_me: Annotated[bool, "true for only my messages, false for only theirs"] = None,
    kind: Annotated[str, "document, image, video or audio, to find a file"] = "",
    since: Annotated[str, "YYYY-MM-DD"] = "",
    count: int = 10,
):
    """Search WhatsApp messages by words, person, who sent them, file type or date."""
    # A KIND IT DOES NOT KNOW WOULD FILTER EVERY MESSAGE OUT, SO IT IS DROPPED.
    kind = kind if kind.strip().lower() in ("document", "image", "video", "audio") else ""
    data = await ask("query_messages", text=words, contact=chat, from_me=sent_by_me, kind=kind, since=since,
                     limit=max(1, min(count, 40)))
    if chat.strip() and not (data.get("messages") or data.get("results") if isinstance(data, dict) else data):
        # A NAME THAT MATCHES NOBODY IS SAID TO, WITH WHO IT COULD BE, AS A READ SAYS IT, NOT PASSED OFF AS NO MESSAGES.
        probe = await messages_in(chat, 1)
        if isinstance(probe, dict) and probe.get("error"):
            return json.dumps(probe, ensure_ascii=False)
    return listing(data)


DETECTORS = {
    "address": re.compile(
        r"(?i)\b(?:flat|door|house|plot|h\.?\s?no|d\.?\s?no|apartment|apt|floor|block|street|st\b|road|rd\b|lane|nagar|colony|"
        r"layout|sector|cross|main|avenue|ave\b|near|opp|beside|village|mandal|district|dist\b|pin|zip|suite|building|tower|residency|enclave|phase)"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d[\d\s-]{8,}\d)(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "link": re.compile(r"https?://\S+"),
    "location": re.compile(r"(?i)maps\.(?:app\.)?goo|google\.com/maps|location:|\b-?\d{1,3}\.\d{4,},\s*-?\d{1,3}\.\d{4,}"),
    "account": re.compile(r"(?i)\b(?:a/?c|account|ifsc|upi|iban|swift)\b"),
}
SYNONYMS = {"address": ["address", "home", "house", "where i live", "location", "place"],
            "phone": ["phone", "number", "mobile", "contact number"], "email": ["email", "mail id", "e-mail"],
            "link": ["link", "url", "website"], "location": ["location", "pin", "maps"],
            "account": ["account", "bank", "ifsc", "upi"]}


def kind_of(what):
    lowered = what.lower()
    for kind, words in SYNONYMS.items():
        if any(w in lowered for w in words):
            return kind
    return None


def address_score(body):
    hits = len(DETECTORS["address"].findall(body))
    pin = 2 if re.search(r"(?<!\d)\d{6}(?!\d)|(?<!\d)\d{5}(?:-\d{4})?(?!\d)", body) else 0
    numbers = 1 if re.search(r"\d+[-/]\d+|\b\d{1,4}[a-z]?\b", body, re.I) else 0
    commas = min(body.count(",") + body.count("\n"), 4) * 0.5
    sized = 1 if 20 <= len(body) <= 400 else -2
    return hits * 1.5 + pin + numbers + commas + sized


def score(message, kind, words):
    body = message.get("body") or ""
    if not body:
        return 0
    if kind == "address":
        value = address_score(body)
        return value if value >= 4 else 0
    if kind:
        return 3 if DETECTORS[kind].search(body) else 0
    lowered = body.lower()
    return sum(1 for w in words if w in lowered) / max(1, len(words)) * 3


CLUES = {
    "address": ["road", "rd ", "street", "flat", "nagar", "colony", "layout", "apartment", "apt", "floor", "house",
                "door no", "h.no", "d.no", "plot", "sector", "block", "near", "opp", "residency", "enclave", "pin",
                "lane", "cross", "main", "village", "district", "avenue", "suite", "building", "tower", "phase"],
    "phone": ["+91", "+1", "+44", "number", "phone", "mobile", "call me", "contact"],
    "email": ["@gmail", "@yahoo", "@outlook", "@hotmail", "@icloud", ".com", "mail"],
    "link": ["http", "www."],
    "location": ["maps.", "goo.gl", "location", "pin"],
    "account": ["ifsc", "a/c", "account", "upi", "@ok", "@ybl", "@paytm", "bank"],
}


async def gather(clues, person, sent_by_me):
    """Every message a set of word searches turns up, since one search hands back at most 50."""
    import asyncio

    where = {"contact": person} if person else {}
    asks = [ask("query_messages", from_me=sent_by_me, limit=50, **where)]
    asks += [ask("query_messages", text=clue, from_me=sent_by_me, limit=50, **where) for clue in clues]
    seen, found = set(), []
    for batch in await asyncio.gather(*asks):
        for message in batch if isinstance(batch, list) else []:
            key = message.get("id") or (message.get("timestamp"), message.get("body"))
            if key not in seen:
                seen.add(key)
                found.append(message)
    return found


@tool(say="Looking through your chats for that.", label="Searching WhatsApp for {what}", needs=connected)
@noted
async def whatsapp_find(
    what: Annotated[str, "what to find, like 'my address', 'phone number', 'the wifi password' or 'flight details'"],
    people: Annotated[list[str], "people or groups it was sent to or from; empty searches every chat"] = None,
    sent_by_me: Annotated[bool, "true if I sent it, false if they sent it"] = None,
):
    """Find a piece of information anywhere in WhatsApp, like an address, number or link, even when the message never uses that word. Searches every chat when no one is named. Not for what someone said lately: read their chat for that."""
    kind = kind_of(what)
    words = [w for w in re.findall(r"\w+", what.lower()) if len(w) > 2 and w not in (
        "the", "and", "that", "sent", "send", "for", "from", "with", "about", "message", "my", "his", "her", "their")]
    clues = CLUES.get(kind, words)
    pools = []
    for person in people or [""]:
        report(f"Searching {person or 'every chat'}")
        pools.extend(await gather(clues, person, sent_by_me))
    if not pools and people:
        for person in people:
            pools.extend(await gather(clues, "", sent_by_me))
            break
    if not pools:
        return f"Found no messages{' with ' + ', '.join(people) if people else ''} to look through."
    ranked = sorted(((score(m, kind, words), m) for m in pools), key=lambda pair: (-pair[0], -(pair[1].get("timestamp") or 0)))
    best = [m for value, m in ranked if value > 0][:6]
    if not best:
        return f"Looked through {len(pools)} likely messages and found nothing that looks like {what}."
    return f"Best matches out of {len(pools)} likely messages:\n" + "\n".join(line(m) for m in best)


@tool(label="Looking up {name}", needs=connected)
@noted
async def whatsapp_contact(name: Annotated[str, "a name, or a relationship like dad or brother"]):
    """Look up a WhatsApp contact by name or nickname: their saved name, number, and the name on their WhatsApp profile ("profile")."""
    import asyncio

    looked = lookup(name)
    people = await asyncio.to_thread(recipients, looked)
    people = people if isinstance(people, str) else spelled(looked, people)
    if not isinstance(people, str) and len(people) > 1:
        return f"'{name}' fits {len(people)} contacts: {', '.join(labels(people[:6]))}. {about(people[:6])}".strip()
    data = await ask("search_contacts", query=looked)
    return data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)[:2000]


@tool(say="Getting their picture.", label="Showing {name}'s profile picture", needs=connected)
async def whatsapp_picture(name: Annotated[str, "the person, by name or number"]):
    """Show someone's WhatsApp profile picture (DP) on screen."""
    import asyncio

    import httpx

    from happy.integrations import whatsapp
    from happy.system import native

    try:
        reply = await asyncio.to_thread(httpx.get, f"{whatsapp.BASE}/profile-picture", params={"q": name}, headers=whatsapp.headers(), timeout=25)
        data = reply.json()
    except (httpx.HTTPError, ValueError) as error:
        return f"Could not reach WhatsApp: {error}"
    if data.get("error"):
        return data["error"]
    if not data.get("picture"):
        return f"{data.get('name') or name} has {data.get('why') or 'no profile picture'}."
    native.open_path(data["picture"], app="Preview")
    return f"Opened {data.get('name') or name}'s profile picture in Preview."


ME = {"me", "myself", "here", "this chat", "my chat", "your chat"}


def named(person, said):
    """Whether they named the person, by a word of the name as speech spells it, or by a nickname kept for them."""
    import difflib

    from whatsapp_server import nearing

    if (number := number_in(person)) and gave(number, said):
        return True
    heard = [nearing.squeeze(w) for w in nearing.words(said)]
    for part in (nearing.squeeze(w) for w in nearing.words(person)):
        # A SHORT WORD IS MATCHED EXACTLY, SINCE SHORT WORDS ALL SOUND ALIKE.
        if any(part == word or min(len(part), len(word)) >= 4 and difflib.SequenceMatcher(None, part, word).ratio() >= 0.8
               for word in heard):
            return True
    return nicknamed(person, said)


def nicknamed(person, said):
    """Whether they used a nickname kept for this very person."""
    from whatsapp_server import contacts

    def same(kept):
        return kept.lower() == person.strip().lower() or bool(number_in(kept)) and number_in(kept) == number_in(person)

    return any(re.search(rf"\b{re.escape(nickname)}\b", said) for nickname, where in contacts.loaded_facts().items()
               if same(str(where.get("whatsapp", ""))))


def wordless(args):
    """A send with nothing in it is the model guessing at a reply they have not given yet."""
    if (args.get("message") or "").strip() or (args.get("file") or "").strip():
        return None
    return ("Error: not sent: the message was empty. If they gave what to send, like a link or what to ask, write it in "
            "message and send again. If they have not said what to send, ask them what to say.")


# WHO A SEND IS WAITING ON THEIR ANSWER ABOUT, AND THE REQUEST THAT RAISED THE QUESTION, SINCE THE ANSWER COMES ON THE NEXT TURN.
# again IS A LATER REQUEST WHOSE ANSWER STILL LEFT IT OPEN, SO THE NEXT ONE CAN SETTLE IT.
waiting = {"words": None, "jids": set(), "again": None}


def recipients(name):
    """Everyone the name could mean, or the reason nobody could be looked up."""
    import httpx

    from happy.integrations import whatsapp

    try:
        return httpx.get(f"{whatsapp.BASE}/recipients", params={"q": name}, headers=whatsapp.headers(), timeout=30).raise_for_status().json()
    except (httpx.HTTPError, ValueError) as error:
        return f"Error: not sent: could not check who that is on WhatsApp: {error}"


def answering():
    """Whether this turn comes straight after the one that put a question to them."""
    from happy import history

    words = asked.get()
    if waiting["words"] is None or words == waiting["words"]:
        return False
    # A REMINDER OR A MESSAGE TOLD OF IN BETWEEN IS KEPT AS A TURN WITH NO REQUEST; IT IS NOT WHAT THEY SAID LAST.
    before = [turn["request"] for turn in history.recent(limit=6) if turn["request"] not in (words, "")]
    return bool(before) and before[0] in (waiting["words"], waiting.get("again"))


def spelled(said, people):
    """Once asked, their answer as written decides, since matching two names that sound alike by sound would only ask again."""
    from whatsapp_server import nearing

    exact = [person for person in people if person["name"].lower() == said.lower()]
    words = set(nearing.words(said))
    literal = [person for person in people if words <= set(nearing.words(person["name"]))]
    return next((narrowed for narrowed in (exact, literal) if len(narrowed) == 1), people)


def hold(people):
    waiting.update(words=asked.get(), jids={person["jid"] for person in people}, again=None)


def which_one(said, people):
    """The question to put when a name fits several people, spelled out, because told only the rule a small model does not ask it."""
    people = people[:6]
    shown = labels(people)
    return (f"Not sent: '{said}' fits {len(people)} contacts. Ask them exactly: \"Which {said} do you mean, {', '.join(shown[:-1])} or {shown[-1]}?\" "
            f"When they say which, by name, by number or by what that person wrote, send again with to set to the one they mean. {about(people)}").strip()


def first_contact(person):
    ending = f", number ending {' '.join(person['number'][-4:])}," if person["number"] else ""
    return (f"Not sent: {person['name']} is not a saved contact and has never been messaged from this account. Ask them exactly: "
            f"\"{person['name']}{ending} isn't saved and you've never messaged them. Should I send it?\" "
            f"Send it only if they say yes.")


@tool(say="Sending it.", label="Sending to {to} on WhatsApp", needs=connected, check=wordless, wait=240)
async def whatsapp_send(
    to: Annotated[str, "the person or group, by name, or the number a tool showed for them when several people go by that name"],
    message: Annotated[str, "the whole message written out: their words, any link, and what they asked you to ask or tell; with a file, a caption or empty"] = "",
    file: Annotated[str, "full path of a file on this computer to send, like a document or photo; empty for only words"] = "",
    relation: Annotated[str, "the relationship word they used for the person, like 'brother', 'mom' or 'boss', never the name; empty if they only gave a name"] = "",
):
    """Send a WhatsApp message, or a file on this computer like a document or photo."""
    import asyncio
    from pathlib import Path

    file = file.strip()
    if file and not Path(file).expanduser().is_file():
        return f"Error: there is no file at {file}. Find it first, then send it with its full path."
    if file and Path(file).suffix.lower() in (".html", ".htm"):
        from happy.tools.files import whole_page

        file = str(await asyncio.to_thread(whole_page, Path(file).expanduser()))
    said = said_lately()
    if to.strip().lower() in ME:
        from happy.integrations import phone

        return ("Error: what goes to their own phone goes there with send_to_phone." if phone.paired() else
                "Error: your app is not on their phone yet, so there is nowhere to send it. Settings > Phone adds it.")
    number = number_in(to)
    looked = lookup(to)
    people = await asyncio.to_thread(recipients, looked)
    if isinstance(people, str):
        return people
    told, others = answering(), False
    who = people[0]["name"] if number and len(people) == 1 else to.strip()
    if len(people) > 1 and told:
        people = spelled(looked, people)
    person = people[0] if len(people) == 1 else None
    answered = told and person is not None and person["jid"] in waiting["jids"]
    if answered and number:
        # AN ENDING THEY SAID DECIDES, WHATEVER WAS MADE OF IT.
        namesakes = await asyncio.to_thread(recipients, who)
        chosen = [] if isinstance(namesakes, str) else meant(namesakes, "", told)
        if len(chosen) == 1 and chosen[0]["jid"] != person["jid"]:
            return f"Not sent: their answer means {labels(namesakes)[namesakes.index(chosen[0])]}. {about(namesakes[:6])} Send again with to set to that one."
    if number and person and not answered and said is not None and not gave(number, their_words()) \
            and not number_in(who) and not nicknamed(to, said):
        # A NUMBER THEY DID NOT GIVE STANDS FOR THE NAME, AND SETTLES NOTHING THE NAME WOULD NOT.
        namesakes = await asyncio.to_thread(recipients, who)
        if isinstance(namesakes, str):
            return namesakes
        people = namesakes if any(p["jid"] == person["jid"] for p in namesakes) else [person]
        others = len(people) > 1
        if [p["jid"] for p in meant(people, said, told)] == [person["jid"]]:
            people = [person]
    # A SEND CANNOT BE TAKEN BACK, SO IT GOES ONLY TO SOMEONE THEY NAMED.
    others = others or len(people) > 1 or bool(number)
    word = relation.strip().lower().removeprefix("my ").strip()
    # "TELL MY BROTHER" NAMES HIM AS SURELY AS HIS NAME DOES, ONCE THE CONTACT IT MEANS WAS LOOKED UP.
    if not answered and said is not None and not named(to, said) and not named(who, said) and not (word and re.search(rf"\b{re.escape(word)}\b", said)):
        return (f"Not sent: they never named {who}. Ask them who it should go to, or whether they meant you, "
                f"and send it only once they say.")
    if len(people) > 1 and not (number and person):
        people = meant(people, said, told)
        person = people[0] if len(people) == 1 else None
    if len(people) > 1:
        # THEIR ANSWER MAY SAY WHICH IN WORDS ONLY THE MODEL CAN MATCH, SO THE QUESTION STAYS OPEN FOR THE NUMBER IT PICKS BY THEM.
        if told and {p["jid"] for p in people} <= waiting["jids"]:
            waiting["again"] = asked.get()
            return (f"Not sent: '{who}' still fits {len(people)} contacts. {about(people[:6])} If what they just said tells which, "
                    f"send again now with to set to what that one is passed as. If not, ask them again: {' or '.join(labels(people[:6]))}?")
        hold(people)
        return which_one(who, people)
    # NO PICKING FOR THEM: THE ANSWER HAS TO COME FROM THEIR NEXT WORDS, NOT THE SAME TURN THAT RAISED THE QUESTION.
    if person and asked.get() == waiting["words"] and person["jid"] in waiting["jids"]:
        return f"Not sent: they have not answered yet. Ask them first, and do not send to {person['name']} until they do."
    if person and not (person["saved"] or person["talked"] or answered):
        hold(people)
        return first_contact(person)
    target = person["jid"] if person else to
    if file:
        data = await ask("send_media_message", recipients=[target], source=str(Path(file).expanduser().resolve()), caption=message)
    else:
        data = await ask("send_message", recipients=[target], message=message)
    failed = (isinstance(data, str) and data.lower().startswith("error")) or (isinstance(data, dict) and (data.get("error") or data.get("success") is False))
    if person and not failed:
        saw(person["jid"])
    # ONLY A WORD THEY ACTUALLY SAID IS KEPT, NEVER ONE THE MODEL SUPPLIED.
    if word and word != to.strip().lower() and not failed and said is not None and re.search(rf"\b{re.escape(word)}\b", said):
        from happy.tools.notes import note

        # KEPT, SO "MY BROTHER" NEEDS NO EXPLAINING THE NEXT TIME.
        means = numbered(who, person["number"]) if person and others else to.strip()
        note(f"'{word}' means {means} (their name in WhatsApp)")
        await hub.call("whatsapp", "remember_contact", {"said": word, "means": means})
    result = data if isinstance(data, str) else json.dumps(data)[:800]
    if person and others and person["number"] and not failed:
        result += f"\nIt went to {person['name']}, number ending {' '.join(person['number'][-4:])}. Tell them that ending along with the name."
    return result


@tool(label="Remembering {said}", needs=connected)
async def whatsapp_remember(
    said: Annotated[str, "what they call the person, like dad"],
    means: Annotated[str, "the contact's name in WhatsApp"],
):
    """Remember who someone means by a nickname or relationship, for next time."""
    from happy.tools.notes import note

    result = await hub.call("whatsapp", "remember_contact", {"said": said, "means": means})
    # KEPT IN THE NOTES AS WELL, SO "MY BROTHER" IS KNOWN TO EVERY TOOL AND NOT ONLY TO WHATSAPP.
    note(f"'{said}' means {means} (their name in WhatsApp)")
    return result
