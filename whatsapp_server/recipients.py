"""Everyone a name could mean when sending, so a send never settles on the first match."""

from whatsapp_server import nearing


def looks_saved(contact):
    """Whether the phone book holds them; a name that is not their own profile name was typed by the person."""
    if "saved" in contact:
        return contact["saved"]
    return contact.get("name", "") not in ("", contact.get("number"), contact.get("profile"), contact.get("business"))


def has_written_to(session, jid):
    return any(m.get("fromMe") for store in (session.messages, session.media) for m in store.get(jid, []))


def rank(asked, name, profile):
    """(0 for the saved name or 1 for the profile, 0 for the whole word or 1 for a start of one), or None."""
    for field, text in enumerate((name, profile)):
        how = nearing.alike(asked, text)
        if how is not None:
            return field, how
    return None


def number_of(session, jid):
    """The phone number behind a chat, or "" when WhatsApp gives only its own id for the person, which is no number to say."""
    phone = jid if jid.endswith("@s.whatsapp.net") else session.lid_to_pn.get(jid) or ""
    return phone.split("@")[0].split(":")[0] if phone.endswith("@s.whatsapp.net") else ""


def last_wrote(session, jid):
    """When they last wrote something, or 0."""
    return max((m.get("timestamp") or 0 for store in (session.messages, session.media) for m in store.get(jid, [])
                if not m.get("fromMe") and m.get("type") != "reaction"), default=0)


def entry(session, jid, name, saved, group=False):
    return {"jid": jid, "name": name, "number": "" if group else number_of(session, jid), "saved": saved,
            "talked": group or has_written_to(session, jid), "group": group, "wrote": last_wrote(session, jid),
            "unread": any(c["id"] == jid and (c.get("unreadCount") or 0) > 0 for c in session.chats)}


def joined(one, other):
    """Two entries for one person as one: named as the phone book has them, with the chat that holds the conversation."""
    kept, spare = (other, one) if other["saved"] and not one["saved"] else (one, other)
    chat = max(kept, spare, key=lambda person: (person["wrote"], person["talked"]))
    return {**kept, "jid": chat["jid"], "wrote": chat["wrote"], "talked": one["talked"] or other["talked"], "unread": one["unread"] or other["unread"]}


def one_each(found):
    """One (order, entry) a person: the same someone is often held under a phone number and under a @lid as well."""
    people = {}
    for order, person in found:
        key = person["number"] or person["jid"]
        if key not in people:
            people[key] = order, person
            continue
        before, held = people[key]
        # THE PHONE BOOK'S ENTRY SAYS HOW WELL THE NAME FITS, SINCE THE OTHER ONE GOES BY THE PROFILE NAME.
        best = min(before, order) if held["saved"] == person["saved"] else before if held["saved"] else order
        people[key] = best, joined(held, person)
    numbered = {person["name"].lower() for _, person in people.values() if person["number"]}
    return [(order, person) for order, person in people.values()
            if not (person["jid"].endswith("@lid") and not person["number"] and person["name"].lower() in numbered)]


def shared_names(session):
    """The names, in small letters, that more than one person they know goes by, so a list can say which of them it means."""
    people = {}
    for contact in session.contacts:
        name = (contact.get("name") or "").lower()
        if name:
            people.setdefault(name, {}).setdefault(number_of(session, contact["id"]) or contact["id"], []).append(contact)
    known = lambda contacts: any(looks_saved(c) or has_written_to(session, c["id"]) for c in contacts)
    return {name for name, held in people.items() if len(held) > 1 and sum(map(known, held.values())) > 1}


def matching(session, asked, chat_of, fallback):
    """Everyone asked could mean, closest kind of match only; a stranger counts only when nobody known matches."""
    found = []
    if asked.strip().lower() in ("me", "myself", "self", "my chat", "my own chat", "message yourself", "note to self"):
        try:
            jid = fallback(session, asked)
        except ValueError:
            return []
        return [entry(session, jid, "Me", True)]
    if not asked[:1].isdigit() and not asked.startswith("+") and "@" not in asked:
        for contact in session.contacts:
            order = rank(asked, contact.get("name", ""), contact.get("profile", ""))
            if order is not None:
                person = entry(session, chat_of(session, contact["id"]), contact.get("name", ""), looks_saved(contact))
                found.append(((0 if person["saved"] or person["talked"] else 1, *order), person))
        for group in session.groups:
            how = nearing.alike(asked, group.get("name", ""))
            if how is not None:
                found.append(((0, 0, how), entry(session, group["id"], group["name"], True, group=True)))
    if found:
        found = one_each(found)
        best = min(order for order, _ in found)
        return [person for order, person in found if order == best]
    try:
        jid = fallback(session, asked)
    except ValueError:
        return []
    if jid.endswith("@g.us"):
        name = next((g["name"] for g in session.groups if g["id"] == jid), asked)
        return [entry(session, jid, name, True, group=True)]
    number = number_of(session, jid)
    held = [((0,), entry(session, chat_of(session, c["id"]), c.get("name") or asked, looks_saved(c))) for c in session.contacts
            if c["id"] == jid or chat_of(session, c["id"]) == jid or number and number_of(session, c["id"]) == number]
    return [person for _, person in one_each(held)] or [entry(session, jid, asked, False)]
