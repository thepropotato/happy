"""Setting, listing, moving, dropping and snoozing reminders by voice, for a time or for when something happens."""

from typing import Annotated, Literal

from happy import reminders, timing
from happy.integrations import own_chat
from happy.tools import tool

When = Annotated[str, "the time in their own words, like 'at four', 'in ten minutes', 'tomorrow at nine', 'every weekday at 8'"]
Where = Annotated[Literal["", "phone", "computer"], "where to tell them: empty for wherever they are asking from, which is right unless they name the other one"]


def which(words):
    """The one reminder the words mean, or a sentence saying why not."""
    found = reminders.matching(words)
    if not found:
        return None, (f"No reminder about {words} is set." if words else "No reminders are set.")
    if len(found) > 1 and words:
        exact = [r for r in found if r["what"].lower() == words.lower()]
        if len(exact) != 1:
            return None, "More than one matches; which? " + "; ".join(reminders.described(r) for r in found[:5])
        found = exact
    return found[0], ""


async def on_event(what, on, args, only_if, every, until, routine, where):
    """Sets a reminder off by something happening in what a tool looks up."""
    try:
        end = timing.when(until)[0] if until else None
        event, stands = await reminders.subscribe(on, args or {}, only_if, every, end)
    except (timing.Unclear, LookupError) as problem:
        return f"Not set: {str(problem).rstrip('.')}."
    place, missing = own_chat.chosen(where)
    made = reminders.add(what, end or timing.datetime.now(), None, routine, place, event)
    return (f"Reminder set: {reminders.described(made)}. It will reach them {own_chat.said(place)}."
            + (f" Say so, because {missing}." if missing else "")
            + (f"\nAs it stands now, which is not news; if it already is what they want, tell them:\n{stands[:1500]}" if stands else ""))


def labelled(args):
    return " ".join(["Reminder:", args.get("action") or "", args.get("what") or args.get("only_if") or args.get("on") or ""]).strip()


@tool(label=labelled, wait=180)
async def reminder(
    action: Literal["set", "list", "change", "forget", "snooze"],
    what: Annotated[str, "set: the thing itself in few words ('call the dentist'), empty when the news itself is all they want; change, forget, snooze: words from the one meant"] = "",
    when: When = "",
    new_what: Annotated[str, "change: new words for it, only when they reword it"] = "",
    routine: Annotated[str, "set: the name of a saved routine to run at that time instead of only saying it; never needed just to reach their phone"] = "",
    where: Where = "",
    on: Annotated[str, "set, for when something happens instead of a time: the tool to watch, any that says a reminder can watch it, or a connected service's reading tool as server.tool"] = "",
    on_args: Annotated[dict, "with on: that tool's own arguments, such as {\"chat\": \"Jane\"} or {\"address\": \"https://…\"}"] = None,
    only_if: Annotated[str, "with on: what has to happen, in their words ('the price is under 500', 'she says she landed'); empty for anything new"] = "",
    every: Annotated[bool, "with on: true for every time ('whenever'), false for the next time only"] = False,
    until: Annotated[str, "with on: when to stop, in their words ('in an hour', 'tonight at 9'); empty when they gave no end"] = "",
):
    """Reminders. "set" with what and when ("every hour" and "every weekday at 8" repeat). "list" says what is coming up. "change" moves one to a new when or rewords it. "forget" drops one for good: "stop reminding me to drink water" and "cancel the dentist reminder" are forget. "snooze" puts off the one that just went off ("again in ten minutes"; when defaults to ten minutes). One set from their phone reaches them on their phone by itself. Something happening can set one off too: "tell me when Jane messages", "let me know if that page changes", "when the price drops", "once the file is in Downloads" are set with on. It is watched in the background and they are told by itself, so there is nothing to check later."""
    if action == "list":
        coming = reminders.upcoming()
        if not coming:
            return "No reminders are set."
        return "Coming up:\n" + "\n".join(reminders.described(r) for r in coming[:15])
    if action == "set":
        if not what.strip() and not routine and not on:
            return "Say what the reminder is for."
        if routine:
            from happy import routines

            if not routines.named(routine):
                return f"There is no saved routine called {routine}."
        if on:
            return await on_event(what.strip(), on, on_args, only_if.strip(), every, until.strip(), routine, where)
        try:
            moment, rule = timing.when(when)
        except timing.Unclear as problem:
            return f"Not set: {problem}."
        place, problem = own_chat.chosen(where)
        made = reminders.add(what.strip() or f"run {routine}", moment, rule, routine, place)
        # THE TIME SAID BACK IN FULL IS THE WHOLE SAFETY NET, SO A WRONG GUESS IS HEARD AND CORRECTED.
        return (f"Reminder set: {reminders.described(made)}. It will reach them {own_chat.said(place)}."
                + (f" Say so, because {problem}." if problem else ""))
    if action == "snooze":
        row = reminders.last_fired() if not what else which(what)[0]
        if not row:
            return "Nothing has gone off to snooze."
        try:
            moment, _ = timing.when(when or "in ten minutes")
        except timing.Unclear as problem:
            return f"Not snoozed: {problem}."
        if row["event"]:
            made = reminders.add(row["what"] or f"news in {row['event']['name']}", moment, None, row["routine"], row["place"])
            return f"I'll remind you of it again {timing.spoken(made['at'])}."
        if row["rule"]:
            made = reminders.add(row["what"], moment, None, row["routine"], row["place"])
            return f"I'll remind you again at {timing.spoken(made['at'])}; the repeating one carries on as well."
        reminders.update(row["id"], due=moment, done=0)
        return f"I'll remind you again {timing.spoken(moment)}."
    row, problem = which(what)
    if not row:
        return problem
    if action == "forget":
        reminders.update(row["id"], done=1)
        return f"Forgot the reminder: {reminders.described(row)}." if row["event"] else f"Forgot the reminder to {row['what']}."
    fields = {}
    if where:
        fields["place"], problem = own_chat.chosen(where)
        if problem:
            return f"Not changed: {problem}."
    if new_what.strip():
        fields["what"] = new_what.strip()
    if row["event"]:
        try:
            end = timing.when(until or when)[0].timestamp() if (until or when).strip() else row["event"]["until"]
        except timing.Unclear as problem:
            return f"Not changed: {problem}."
        fields["event"] = {**row["event"], "until": end, "wants": only_if.strip() or row["event"]["wants"]}
    elif when.strip():
        try:
            moment, rule = timing.when(when)
        except timing.Unclear as problem:
            return f"Not changed: {problem}."
        if not rule and row["rule"] and "days" in row["rule"] and timing.clock(when.lower()):
            # "MAKE IT FIVE" FOR AN EVERY-DAY ONE MOVES THE HOUR IT REPEATS AT, NOT INTO A ONE-OFF.
            rule = {**row["rule"], "at": moment.strftime("%H:%M")}
            moment = timing.following(rule, timing.datetime.now())
        fields.update(due=moment, rule=rule)
    if not fields:
        return "Say the new time, the new words for it, or where to tell them."
    changed = reminders.update(row["id"], **fields)
    return f"Changed: {reminders.described(changed)}. It will reach them {own_chat.said(changed['place'])}."
