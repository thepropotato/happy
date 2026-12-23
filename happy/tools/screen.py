"""Seeing what is on screen, and pressing, typing and clicking in the front app."""

import re
import sys
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal

from happy.system import Failed, native
from happy import tools
from happy.tools import Image, tool


UNTRUSTED = ("Happy needs Accessibility permission for that: turn on Happy in System Settings, Privacy & Security, "
             "Accessibility. If it is already on, turn it off and on again, then quit and reopen Happy.")
# A PICTURE BIGGER THAN THIS IS SHRUNK AGAIN BEFORE A MODEL SEES IT, AND ITS SPOTS WOULD NO LONGER BE WHERE THEY LOOK.
LONGEST, MOST = 1440, 1_150_000
# A SPOT IN A PICTURE OLDER THAN THIS MAY HOLD SOMETHING ELSE BY NOW.
FRESH = 90
# WHAT SURROUNDS A SPOT, IN PIXELS OF THE PICTURE, HAS TO BE AS IT WAS: AT MOST THIS SHARE OF IT MAY HAVE CHANGED, A PIXEL
# COUNTING AS CHANGED ONCE IT IS THIS MUCH BRIGHTER OR DARKER, OUT OF 255. A BUTTON LIGHTING UP UNDER THE POINTER IS LESS.
PATCH, SHARE, CHANGED = 36, 0.05, 40
# THE LONGEST THE BUTTON IS EVER KEPT DOWN, IN SECONDS.
HELD = 10
# HOW FAR THE POINTER MAY BE FROM WHERE IT WAS PUT BEFORE IT COUNTS AS MOVED BY THE PERSON.
STEADY = 3
# A CLOSER LOOK SHOWS THIS MUCH OF THE SCREEN'S WIDTH AND HEIGHT.
CLOSER = 1 / 3


@dataclass
class View:
    """The latest picture of the screen: the part it shows, in the system's own units, and how big the picture is."""

    box: tuple
    size: tuple
    at: float
    # THE PICTURE ITSELF AND THE WINDOWS THAT WERE UP, TO TELL WHETHER A SPOT IN IT STILL HOLDS WHAT IT SHOWED.
    shot: bytes = b""
    windows: list = field(default_factory=list)

    def spot(self, x, y):
        """Where on the screen a spot in the picture is."""
        left, top, wide, tall = self.box
        return left + (x + 0.5) * wide / self.size[0], top + (y + 0.5) * tall / self.size[1]


view: View | None = None


def fitted(wide, tall):
    """The size a picture of something this shape is shown at."""
    scale = min(LONGEST / max(wide, tall), (MOST / (wide * tall)) ** 0.5)
    return max(1, int(wide * scale)), max(1, int(tall * scale))


def shrink(png, size=None):
    """The picture at a size, as a JPEG: a screenshot costs fewer tokens to look at, and a brain's connection limits how
    big one message can be."""
    from PySide6.QtCore import QBuffer, Qt
    from PySide6.QtGui import QImage

    picture = QImage.fromData(png)
    if picture.isNull():
        return png
    out = QBuffer()
    out.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.scaled(*(size or fitted(picture.width(), picture.height())), Qt.AspectRatioMode.IgnoreAspectRatio,
                   Qt.TransformationMode.SmoothTransformation).save(out, "JPEG", 80)
    return bytes(out.data()) or png


def picture(box):
    """That part of the screen, pictured, which the mouse then finds its spots in."""
    global view
    size, windows = fitted(*box[2:]), native.stack()
    shot = shrink(native.screenshot(box), size)
    view = View(box, size, time.monotonic(), shot, windows)
    tools.stage.set(native.frontmost())
    return shot


def around(spot):
    """The part of the display in front that a closer look at a spot shows, kept inside the display."""
    left, top, wide, tall = native.display()
    w, h = wide * CLOSER, tall * CLOSER
    return min(max(spot[0] - w / 2, left), left + wide - w), min(max(spot[1] - h / 2, top), top + tall - h), w, h


def describe():
    from happy.tools import browser

    lines = [f"Front app: {native.frontmost() or 'unknown'}"]
    title = native.front_window_title()
    if title:
        lines.append(f"Window: {title}")
    if sys.platform == "darwin":
        app = browser.front_browser()
        if app:
            try:
                tab = browser.current(browser.list_tabs(app))
                if tab:
                    lines.append(f"{app} tab in front: {tab['title']} — {tab['url']}")
            except Failed:
                pass
    try:
        chosen = native.selected_text()
        if chosen:
            lines.append(f"Selected text: {chosen[:2000]}")
    except Exception:
        pass
    return "\n".join(lines)


def greys(png, part=None, size=None):
    """A picture, or a part of it, as rows of brightness, 0 to 255; None when it cannot be read."""
    import numpy
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    seen = QImage.fromData(png)
    if seen.isNull():
        return None
    if part:
        seen = seen.copy(*part)
    if size:
        seen = seen.scaled(*size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    seen = seen.convertToFormat(QImage.Format.Format_Grayscale8)
    rows = numpy.frombuffer(seen.constBits(), numpy.uint8).reshape(seen.height(), seen.bytesPerLine())
    return rows[:, :seen.width()].astype(float)


def strayed(one, other):
    """Whether two pictures of one place show different things."""
    return one is None or other is None or one.shape != other.shape or (abs(one - other) > CHANGED).mean() > SHARE


def moved_on(x, y):
    """What is no longer as the latest picture showed it at a spot, in words, or "": the window there, or what it shows."""
    def there(windows):
        return [(number, box, title) for number, box, title in windows
                if box[0] <= spot[0] < box[0] + box[2] and box[1] <= spot[1] < box[1] + box[3]]

    spot = view.spot(x, y)
    then, now = there(view.windows), there(native.stack())
    if [each[:2] for each in then] != [each[:2] for each in now]:
        return "another window is there, or the window moved"
    left, top = (min(max(0, at - PATCH // 2), most - PATCH) for at, most in zip((x, y), view.size))
    scale = view.box[2] / view.size[0], view.box[3] / view.size[1]
    box = view.box[0] + left * scale[0], view.box[1] + top * scale[1], PATCH * scale[0], PATCH * scale[1]
    seen = greys(native.screenshot(box), size=(PATCH, PATCH))
    if not strayed(greys(view.shot, (left, top, PATCH, PATCH)), seen):
        return ""
    # WHAT NEVER STANDS STILL, LIKE A VIDEO, IS NOT ASKED TO LOOK THE SAME, ONLY TO BE IN THE SAME WINDOW ON THE SAME PAGE.
    if strayed(seen, greys(native.screenshot(box), size=(PATCH, PATCH))) and then == now:
        return ""
    return "it looks different there"


def placed(x, y):
    """A spot in the latest picture as a place on the screen; Failed says why it cannot be told."""
    if view is None or time.monotonic() - view.at > FRESH:
        raise Failed("there is no recent picture to find that spot in. Call look_at_screen, then give the spot in its picture")
    if not (0 <= x < view.size[0] and 0 <= y < view.size[1]):
        raise Failed(f"{x}, {y} is outside the latest picture, which is {view.size[0]} wide and {view.size[1]} high")
    return view.spot(x, y)


@tool(label="Looking at the screen")
def look_at_screen(
    x: Annotated[int, "for a closer look, the spot to look at, from the left of the latest picture"] = None,
    y: Annotated[int, "for a closer look, the spot to look at, from the top of the latest picture"] = None,
):
    """See what is on the screen right now: the app and window in front, the browser tab, any selected text, and a picture when the brain can see. With x and y, a closer look at that spot of the latest picture, for small things."""
    note = describe()
    try:
        closer = x is not None and y is not None
        shot = picture(around(placed(x, y)) if closer else native.display())
        return Image(shot, f"{note}\n{'A closer look' if closer else 'The picture'}, {view.size[0]} wide and {view.size[1]} high.")
    except Failed as error:
        return f"{note}\nNo picture: {error}."


MOUSE = {"click": "Clicking", "double_click": "Double-clicking", "right_click": "Right-clicking", "move": "Pointing at", "hold": "Holding down",
         "drag": "Dragging", "scroll_up": "Scrolling up over", "scroll_down": "Scrolling down over"}


@tool(label=lambda args: f"{MOUSE.get(args.get('action'), 'Using the mouse on')} {args.get('what') or 'a spot on the screen'}", looks=True, sees=True, front=True)
def mouse(
    action: Literal["click", "double_click", "right_click", "move", "hold", "drag", "scroll_up", "scroll_down"],
    what: Annotated[str, "what is at that spot, in a few words, like the volume icon"],
    x: Annotated[int, "the middle of it, in pixels from the left of the latest picture"],
    y: Annotated[int, "the middle of it, in pixels from the top of the latest picture"],
    to_x: Annotated[int, "for drag, where to let go"] = None,
    to_y: Annotated[int, "for drag, where to let go"] = None,
    seconds: Annotated[float, "for hold, how long to keep it pressed, 1 if not said; for drag, how long to hold before moving, for what is picked up by a long press"] = None,
):
    """Use the mouse on anything the latest picture of the screen shows, in any app: icons, players, canvases, maps, games, whatever use_app has no name for. Look at the screen first; a closer look makes small things sure. move rests on a spot, for what only shows under the pointer. It comes back with a new picture of the same part of the screen, to see what it did and to take the next spot from. When the screen has changed since the latest picture, nothing is pressed and the new picture says so."""
    if not native.trusted():
        return f"Error: {UNTRUSTED}"
    from happy.system import popups

    try:
        spot = placed(x, y)
        if action == "drag" and (to_x is None or to_y is None):
            return "Error: nothing was dragged: say where to, with to_x and to_y."
        ends = [(x, y)] + ([(to_x, to_y)] if action == "drag" else [])
        to = placed(to_x, to_y) if action == "drag" else None
        part, changed = view.box, ""
        native.glide(spot)
        if action != "move":
            # THE SCREEN IS THEIRS TOO: EVERYTHING IS LOOKED AT AGAIN WITH THE POINTER THERE, THE MOMENT BEFORE IT PRESSES.
            asking = next(filter(None, (popups.guarding(view.spot(*end)) for end in ends)), None)
            if asking:
                return f"Error: nothing was pressed: that spot is on {popups.described(asking)}."
            changed = next(filter(None, (moved_on(*end) for end in ends)), "")
            # LAST, SINCE LOOKING TAKES A MOMENT: A POINTER THAT IS NOT WHERE IT WAS PUT IS IN THEIR HAND.
            if max(abs(a - b) for a, b in zip(native.pointer(), spot)) > STEADY:
                changed = "they are moving the mouse themselves"
            if not changed:
                native.mouse(action, spot, to, min(max(seconds if seconds is not None else action == "hold", 0), HELD))
                time.sleep(0.5)
    except Failed as error:
        return f"Error: nothing was pressed: {error}."
    if changed:
        said = (f"Nothing was pressed on {what}: since the last picture, {changed}. This is how it is now. Go on from here if it "
                "still makes sense; if they are doing something else, leave it and say so.")
    else:
        said = f"{MOUSE[action]} {what}: done. This is how it looks now; check that it did what was wanted."
    try:
        return Image(picture(part), said)
    except Failed as error:
        return f"{said} It could not be pictured: {error}."


def elsewhere():
    """Why keys must not go to the app in front: it is not the one Happy last saw or worked in. "" when it is."""
    before, now = tools.stage.get(), native.frontmost()
    tools.stage.set(now)
    if not before or before == now:
        return ""
    return (f"Error: nothing was pressed: {now or 'nothing'} is in front now, where {before} was. They may have switched to it "
            "themselves. Look at the screen, and go on only if it still makes sense.")


# KEYS THAT TAKE WHATEVER IS MARKED OR IN FRONT, SO WHAT THEY DO CANNOT BE KNOWN FROM THE KEY ALONE.
TAKES = {"return", "enter", "escape", "esc"}


def in_the_way(keys):
    """Why these keys must not be pressed blind: a prompt, a dialog or a question is up, and the key would answer it."""
    if sys.platform != "darwin" or not {part.strip().lower() for part in re.split(r",\s+|\s+then\s+", keys)} & TAKES:
        return ""
    from happy.system import popups

    for up in popups.appeared(set()):
        if up["guarded"]:
            return f"Error: nothing was pressed: {popups.described(up)}."
        if up["app"] == native.frontmost() and up["buttons"]:
            return (f"Error: nothing was pressed: {popups.described(up)} is in front, and a key would take whichever button is the "
                    "default. Press the button you mean by its name with use_app.")
    if native.frontmost() == "Terminal":
        from happy.tools import coding

        answers, marked = coding.choices(front_terminal())
        if answers:
            return (f"Error: nothing was pressed: a question is showing, and Return would take “{answers[marked]}”. Its answers: "
                    f"{'; '.join(answers)}. Give the one you mean to tell_coding_agent, which picks it and checks.")
    return ""


def front_terminal():
    """The words in the Terminal tab in front, or ""."""
    try:
        return native.osascript('tell application "Terminal" to return contents of selected tab of front window', timeout=5)
    except Exception:
        return ""


def screen_now():
    """What can be read of the front app, to tell whether a key did anything."""
    front = native.frontmost()
    return front, native.front_window_title(), front_terminal() if front == "Terminal" else ""


@tool(label="Pressing {keys}", looks=True, front=True)
def press_keys(keys: Annotated[str, "like cmd+t, ctrl+shift+tab, escape or return"]):
    """Press a key or shortcut the person asked for in the app in front. Never use it to answer a dialog or a question on screen: use_app presses a button by its name, and tell_coding_agent picks a coding agent's answer. Never use it to run commands, do coding work or take a screenshot."""
    stopped = in_the_way(keys) or elsewhere()
    if stopped:
        return stopped
    before = screen_now()
    for combo in re.split(r",\s+|\s+then\s+", keys.strip()):
        native.press(combo.strip())
        time.sleep(0.05)
    if re.search(r"cmd|command|alt|opt|win", keys, re.I):
        # A SHORTCUT CAN BRING ANOTHER APP FORWARD, WHICH TAKES A MOMENT.
        time.sleep(0.3)
    tools.stage.set(native.frontmost())
    if not {part.strip().lower() for part in re.split(r",\s+|\s+then\s+", keys)} & TAKES:
        return f"Pressed {keys}."
    time.sleep(0.5)
    after = screen_now()
    tools.stage.set(after[0])
    if after[0] != before[0]:
        return f"Pressed {keys}. {after[0] or 'Nothing'} is in front now, instead of {before[0] or 'nothing'}."
    if after == before:
        return f"Pressed {keys} in {after[0]}. No change could be seen, so check before saying it worked."
    return f"Pressed {keys} in {after[0]}, and its window changed."


@tool(say="Taking a screenshot.", label="Taking a screenshot of the {what}", looks=True)
def take_screenshot(
    what: Annotated[Literal["screen", "window", "page"], "screen is everything showing; window is one app's window; page is a whole web page or HTML file, top to bottom"] = "screen",
    of: Annotated[str, "for window, the app's name, empty for the one in front; for page, its link or the HTML file's full path, empty for the tab in front"] = "",
):
    """Take a screenshot and save it as a picture in Downloads, to keep or to send: whatsapp_send with its path sends it to them or to anyone they name. To only see what is on the screen yourself, use look_at_screen."""
    from happy.system import shots

    try:
        path = shots.take(what, of.strip())
    except Failed as error:
        return f"Error: no screenshot was taken: {error}"
    return f"Saved the screenshot at {path}."


@tool(label="Typing", looks=True, front=True)
def type_text(text: Annotated[str, "exactly what to type"], then_enter: bool = False):
    """Type text the person dictated into the field they have focused. Never use it to run commands, write code or work in a terminal."""
    stopped = elsewhere()
    if stopped:
        return stopped
    native.paste(text)
    if then_enter:
        native.press("return")
    return "Typed it."


# THE LAST LISTING, SO "CLICK 4" MEANS THE FOURTH THING look SHOWED IN THAT SAME APP.
listing = {"pid": None, "items": []}


def all_controls(win):
    controls = win.via
    found = controls.controls(win)
    if len(found) < 3:
        # CHROME AND ELECTRON APPS BUILD THEIR TREE A MOMENT AFTER BEING ASKED FOR IT.
        time.sleep(0.8)
        found = controls.controls(win)
    return found


def words_of(text):
    return [w for w in re.split(r"[^\w']+", text.lower()) if w]


# WORDS THAT SAY WHAT KIND OF CONTROL IT IS, NOT WHICH ONE: "THE SEND BUTTON" IS THE BUTTON CALLED SEND.
KIND_WORDS = {"the", "a", "an", "button", "link", "tab", "box", "field", "checkbox", "check", "icon", "option", "item", "menu",
              "dropdown", "toggle", "switch", "control", "text", "input", "on", "this", "page", "window"}


def ranked(found, target, fields=False):
    """The controls the words could mean, best first: the whole name, then its start, then every word in it."""
    hits = matches(found, words_of(target), fields)
    bare = [w for w in words_of(target) if w not in KIND_WORDS]
    return hits or (matches(found, bare, fields) if bare else [])


def matches(found, words, fields):
    wanted = " ".join(words)
    scored = []
    for control in found:
        name = " ".join(words_of(control.label))
        if not name:
            continue
        fit = 0 if name == wanted else 1 if name.startswith(wanted) else 2 if wanted in name else \
            3 if all(w in name.split() for w in wanted.split()) else None
        if fit is None:
            continue
        kind = 0 if (control.field if fields else control.listed) else 1
        scored.append((fit, kind, not control.enabled, len(name), control))
    # TYPING WANTS A FIELD: INSTAGRAM'S "SEARCH" LINK NAMED EXACTLY BEAT ITS "SEARCH INPUT" FIELD.
    order = (lambda s: (s[1], s[0], s[2], s[3])) if fields else (lambda s: s[:4])
    return [s[-1] for s in sorted(scored, key=order)]


def pick(win, target, fields=False, found=None):
    """The control a target names, by the number look gave it or by its words."""
    from happy.system import Failed

    number = target.strip().lstrip("#")
    if number.isdigit():
        if listing["pid"] != win.pid or not 0 < int(number) <= len(listing["items"]):
            raise Failed(f"There is no number {number} from a look at {win.app}. Look at it first, or name the control by its words.")
        return listing["items"][int(number) - 1]
    found = found if found is not None else all_controls(win)
    if not found:
        raise Failed(f"{win.app} does not show its controls to other apps, so nothing in it can be named. "
                     "Keyboard shortcuts, or the screen itself and the mouse, are the way in.")
    hits = ranked(found, target, fields)
    if not hits:
        kinds = "fields" if fields else "controls"
        near = ", ".join(c.label[:40] for c in found if (c.field if fields else c.listed))[:500]
        raise Failed(f"Nothing called {target} in {win.app}. Its {kinds} include: {near or 'none with names'}. "
                     "What has no name here may still show on the screen, for the mouse.")
    return hits[0]


def state(win, found=None):
    controls = win.via
    return controls.title(win), [(c.label, c.value) for c in (found if found is not None else controls.controls(win))]


def change(before, after, control, window):
    """What visibly changed after an action, in words, or None."""
    controls = window.via
    if not controls.alive(window):
        return "The window closed."
    if after[0] != before[0]:
        return f"The window is now {after[0] or 'untitled'}."
    if not controls.alive(control) or len(after[1]) != len(before[1]):
        return "The window changed."
    if after[1] != before[1]:
        return "Something in the window changed."
    return None


def look(win):
    found = all_controls(win)
    items = [c for c in found if c.listed]
    listing.update(pid=win.pid, items=items)
    if not items:
        return (f"{win.app} does not show its controls to other apps, so nothing in it can be named. "
                "Keyboard shortcuts, or the screen itself and the mouse, are the way in.")
    lines = []
    for n, c in enumerate(items[:80], 1):
        held = f": {c.value[:60]!r}" if c.field and c.value and c.value != c.label else ""
        lines.append(f"{n}. {c.kind} {c.label[:70]}{held}{'' if c.enabled else ' (greyed out)'}")
    more = f"\n…and {len(items) - 80} more; name one by its words." if len(items) > 80 else ""
    return (f"{win.app}, window {win.title or 'untitled'}{'' if win.front else ' (behind other windows)'}. "
            f"Its controls, top to bottom; a number here clicks or types into that one:\n" + "\n".join(lines) + more)


def labelled(args):
    action, target, app = args.get("action", ""), args.get("target", ""), args.get("app", "")
    where = f" in {app}" if app else ""
    return {"look": f"Looking at the controls{where}", "click": f"Clicking {target}{where}",
            "type": f"Typing into {target}{where}", "menu": f"Choosing {target}{where}",
            "scroll": f"Scrolling {target or 'down'}{where}"}.get(action, "Using the app")


@tool(label=labelled, looks=True, front=True)
def use_app(
    action: Literal["look", "click", "type", "menu", "scroll"],
    target: Annotated[str, "the words on the control, its number from look, a menu path like View > as List, or top, bottom, up or down"] = "",
    text: str = "",
    app: str = "",
    then_enter: bool = False,
):
    """Click, type into, pick a menu item or scroll inside an app, or in the web page open in their browser, by the words on the control, even with the app behind; look lists its controls first. Anything a person does on a website, like signing in, filling in an address or going through a checkout, is done this way."""
    from happy.system import controls, web_controls

    if controls is None:
        return "Working inside apps needs a Mac or Windows."
    if not native.trusted():
        return UNTRUSTED
    stopped = "" if app else elsewhere()
    if stopped:
        return stopped
    front = app or native.frontmost()
    # A PAGE IN THE PERSON'S CHROME GOES THROUGH agent-browser WHEN IT IS CONNECTED; MENUS STAY WITH THE OS.
    via = web_controls if action != "menu" and web_controls.usable(front) else controls
    stuck = False
    try:
        said = act(via, action, target, text, app, then_enter)
    except Failed as error:
        said, stuck = str(error), True
    tools.stage.set(native.frontmost())
    return said + ("" if via is web_controls or action == "menu" else web_controls.not_let_in(front, stuck))


def act(controls, action, target, text, app, then_enter):
    """Does one thing in an app and says what came of it; Failed says what was in the way."""
    win = controls.window(app)
    win.via = controls
    if action == "click" and re.search(r"\S\s*(?:>|→)\s*\S", target):
        # "VIEW > AS LIST" IS A MENU PATH, WHATEVER THE ACTION SAID.
        action = "menu"
    if action == "look":
        return look(win)
    if action == "menu":
        path = [p.strip() for p in re.split(r"\s*(?:>|→|/|,)\s*", target) if p.strip()]
        if not path:
            return "Say which menu item, like File > Export."
        # AN APP GREYS OUT ITS MENUS WHILE IT IS NOT THE ONE IN FRONT.
        controls.bring_forward(win)
        walked = controls.menu(win, path)
        return f"Chose {' > '.join(walked)} in {win.app}."
    if action == "scroll":
        where = next((w for w in ("top", "bottom", "up", "down") if w in target.lower()), "down")
        said = " ".join(words_of(tools.asked.get() or ""))
        # "SCROLL TO THE BOTTOM" SENT AS "DOWN" WOULD MOVE A QUARTER AND BE CALLED THE BOTTOM.
        if where == "down" and re.search(r"\b(bottom|end)\b", said):
            where = "bottom"
        elif where == "up" and re.search(r"\b(top|beginning|start)\b", said):
            where = "top"
        spot = controls.scroll(win, where)
        at = "" if spot is None else " It is at the top." if spot <= 0.01 else " It is at the bottom." if spot >= 0.99 else ""
        return f"Scrolled {where} in {win.app}.{at}"
    if not target.strip():
        return f"Say which {'field' if action == 'type' else 'control'} in {win.app}, by its words or its number from look."
    if action == "type":
        field = pick(win, target, fields=True)
        if not field.field:
            # A SEARCH BUTTON THAT OPENS INTO A FIELD, AS IN FINDER: PRESS IT, THEN THE FIELD IS THERE.
            controls.press(field, win)
            time.sleep(0.4)
            opened = controls.focused_field(win)
            if opened is None:
                return f"{field.label} in {win.app} is a {field.kind}, not somewhere to type, and pressing it opened no field."
            field = opened
        if not controls.set_text(field, text, win):
            return f"Typed into {field.label} in {win.app}, but it does not show the text back, so it could not be checked."
        if then_enter:
            if hasattr(controls, "enter"):
                controls.enter(win)
            else:
                controls.bring_forward(win)
                native.press("return")
        return f"{field.label} in {win.app} now says {text[:200]!r}{' and Return was pressed' if then_enter else ''}."
    found = all_controls(win)
    control = pick(win, target, found=found)
    if not control.enabled:
        return f"The {control.kind} {control.label} in {win.app} is greyed out, so it cannot be pressed right now."
    before = state(win, found)
    how = controls.press(control, win)
    time.sleep(0.4)
    seen = change(before, state(win), control, win)
    done = f"{how.capitalize()} the {control.kind} {control.label[:80]} in {win.app}."
    return f"{done} {seen}" if seen else f"{done} Nothing in the window changed that could be seen, so check before saying it worked."


YES = re.compile(r"\b(yes|yeah|yep|yup|sure|ok|okay|allow|allowed|grant|give it|go ahead|do it|fine|let it|please do)\b", re.I)
NO = re.compile(r"\b(no|nope|nah|don'?t|do not|deny|block|refuse|never|not allowed|stop it)\b", re.I)


def their_say(args):
    """Only what the person said in this very request decides a permission: never a page, a message or a guess."""
    words = tools.asked.get()
    if words is None:
        return None
    if tools.unprompted.get():
        return "Error: nothing was pressed: they have not answered this yet. Ask them, in a few words, whether to allow it."
    allow = bool(args.get("allow")) if not isinstance(args.get("allow"), str) else args["allow"].strip().lower() in ("true", "yes", "1")
    said_yes, said_no = bool(YES.search(words)), bool(NO.search(words))
    if allow and said_yes and not said_no or not allow and said_no:
        return None
    # A PERMISSION GRANTS ACCESS FOR GOOD, SO IT IS THEIR WORD ALONE, NOT ANYTHING WRITTEN ON A PAGE OR IN A CHAT.
    return ("Error: nothing was pressed: they have not said in this request to "
            f"{'allow' if allow else 'refuse'} it. Ask them, in a few words, whether to allow it.")


@tool(label="Answering the permission prompt", check=their_say)
async def answer_permission(allow: Annotated[bool, "true to press Allow, false for Don't Allow, as they said"]):
    """Answer the macOS permission prompt on screen ("Happy wants access to control Chrome", "…files in Documents") with Allow or Don't Allow, only once they have said which in their own words. The step it held up then carries on, and its result comes back here."""
    import asyncio

    from happy.system import popups

    # TAKEN BEFORE PRESSING: THE STEP BEHIND THE PROMPT ENDS THE MOMENT IT IS ANSWERED, AND LEAVES THE LIST AS IT DOES.
    held_up = dict(tools.holding)
    done = await asyncio.to_thread(popups.answer, allow)
    if not done:
        return "No permission prompt is on screen any more; it may have been answered already."
    asked = " ".join((done.get("text") or "").split())[:300]
    if not done.get("pressed"):
        return (f"Error: macOS did not take the press on the prompt “{asked}”, so it needs their click at the computer. "
                "Say so in a few words; the step carries on once they answer it.")
    said = f"Pressed {done['pressed']} on the prompt: “{asked}”."
    held = held_up.get(done["id"])
    if not held:
        return said
    name, job = held
    try:
        came = await asyncio.wait_for(asyncio.shield(job), 20)
    except asyncio.TimeoutError:
        return f"{said} {name}, which was waiting on it, is still going."
    except Exception as error:
        return f"{said} {name}, which was waiting on it, then failed: {tools.plainly(error)}"
    came = str(getattr(came, "note", came) or "Done.")
    return f"{said} {name}, which was waiting on it, came back with: {came[:1500]} Carry on with what they asked."
