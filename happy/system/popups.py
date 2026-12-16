"""What popped up on screen: a macOS permission prompt only the person can click, or a dialog Happy can answer himself.
Read through Accessibility, which gives the exact words and buttons, and by text recognition when an app hides them."""

import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

log = logging.getLogger("happy.popups")

# THE PROCESSES macOS SHOWS ITS PRIVACY AND SECURITY PROMPTS FROM; A STEP THAT SET ONE OFF WAITS UNTIL IT IS ANSWERED.
GUARDED = {"UserNotificationCenter", "universalAccessAuthWarn", "CoreServicesUIAgent", "SecurityAgent", "tccd"}
# THE ONES HAPPY CAN ANSWER FOR THE PERSON, ONCE THEY SAY WHICH: macOS TAKES A PRESS THROUGH ACCESSIBILITY ON THESE. A
# PASSWORD PROMPT OR A DOWNLOADED-APP WARNING STAYS THEIRS.
ANSWERABLE = {"UserNotificationCenter", "universalAccessAuthWarn"}
ALLOWING = ("allow", "ok", "open system settings", "always allow", "allow once", "allow while using app")
REFUSING = ("don’t allow", "don't allow", "deny", "cancel", "not now")
# WINDOWS THAT COME AND GO ON THEIR OWN AND ARE NOT ASKING ANYTHING.
IGNORED = {"Window Server", "Dock", "NotificationCenter", "Control Center", "ControlCenter", "SystemUIServer", "Spotlight",
           "TextInputMenuAgent", "Wallpaper", "WindowManager", "screencaptureui", "Screenshot", "loginwindow"}
# NORMAL, FLOATING AND MODAL PANEL LEVELS; MENUS, TOOLTIPS AND THE MENU BAR SIT HIGHER.
LEVELS = {0, 3, 8}
DIALOG_ROLES = {"AXDialog", "AXSystemDialog", "AXFloatingWindow", "AXSystemFloatingWindow"}
# A NEW WINDOW THIS SMALL WITH BUTTONS IN IT IS ASKING SOMETHING, WHATEVER IT CALLS ITSELF; A NEW APP WINDOW IS BIGGER.
SMALL = (760, 560)


# "“TERMINAL” WOULD LIKE TO ACCESS FILES IN YOUR DOWNLOADS FOLDER." IS THE ONE PERMISSION HAPPY EVER GIVES WITHOUT ASKING,
# AND ONLY WHEN IT SIMPLY FOLLOWS FROM THE JOB. CAMERA, CONTACTS, CONTROL OF AN APP AND EVERYTHING ELSE STAY THE PERSON'S.
FOLDER_ACCESS = re.compile(r"[“\"](.+?)[”\"] would like to access files in your (Desktop|Documents|Downloads) folder", re.I)
# HOW LONG AFTER HAPPY SENT AN APP TO A FOLDER ITS ASKING TO GET IN STILL COUNTS AS PART OF THAT.
FOLLOWS_FOR = 10 * 60
sent_to: dict = {}
# PROMPTS AND DIALOGS ALREADY BROUGHT TO SOMEONE'S NOTICE, BY WINDOW, SO NONE IS TOLD TWICE.
told: set = set()


def standard_folder(path):
    """Desktop, Documents or Downloads when the path is inside one of them, else ""."""
    try:
        inside = Path(path).expanduser().resolve().relative_to(Path.home().resolve()).parts
    except (OSError, ValueError, RuntimeError):
        return ""
    return inside[0].lower() if inside and inside[0].lower() in ("desktop", "documents", "downloads") else ""


def paths_in(text):
    """The full paths written in some text."""
    return re.findall(r"(?:~|/Users/[^/\s'\"]+)/[^\s'\"()<>,]*", text or "")


def working_in(app, *folders):
    """Notes that Happy has just sent an app to work in these places, for what it was asked to do."""
    for folder in filter(None, map(standard_folder, folders)):
        sent_to[(app.lower(), folder)] = time.monotonic()


def follows(asking):
    """Whether a prompt only asks for what Happy himself set off moments ago: that very app, into that very folder."""
    if asking.get("app") not in ANSWERABLE:
        return False
    match = FOLDER_ACCESS.search(" ".join((asking.get("text") or "").split()))
    if not match:
        return False
    at = sent_to.get((match.group(1).lower(), match.group(2).lower()))
    return at is not None and time.monotonic() - at < FOLLOWS_FOR


def settled(asking):
    """Allows a prompt that only follows from what the person asked for, and says whether it is gone."""
    if not follows(asking):
        return False
    try:
        done = answer(True, asking.get("id"))
    except Exception:
        return False
    if not (done and done.get("pressed")):
        return False
    log.info("allowed, since it follows from the request: %s", asking.get("text", "")[:200])
    return True


def opener(path):
    """The app a file opens in by default, by name, or ""."""
    if sys.platform != "darwin":
        return ""
    try:
        from AppKit import NSWorkspace
        from Foundation import NSURL

        url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.fileURLWithPath_(str(path)))
        return Path(str(url.path())).stem if url else ""
    except Exception:
        return ""


def windows():
    """Every window on screen that is not Happy's own: id -> owner, pid, level, bounds and title."""
    if sys.platform != "darwin":
        return {}
    from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

    mine, found = os.getpid(), {}
    for each in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []:
        pid = int(each.get("kCGWindowOwnerPID", 0))
        if pid == mine:
            continue
        bounds = each.get("kCGWindowBounds") or {}
        found[int(each["kCGWindowNumber"])] = {
            "id": int(each["kCGWindowNumber"]), "owner": str(each.get("kCGWindowOwnerName") or ""), "pid": pid,
            "level": int(each.get("kCGWindowLayer", 0)), "title": str(each.get("kCGWindowName") or ""),
            "box": (float(bounds.get("X", 0)), float(bounds.get("Y", 0)), float(bounds.get("Width", 0)), float(bounds.get("Height", 0))),
        }
    return found


def snapshot():
    """The windows on screen now, to tell later which ones are new."""
    try:
        return set(windows())
    except Exception:
        return set()


def guarded(window):
    return window["owner"] in GUARDED and window["box"][2] > 40 and window["box"][3] > 40


def guarding(spot):
    """The macOS permission or security prompt that covers a spot on screen, read, or None."""
    for wid, window in windows().items():
        x, y, w, h = window["box"]
        if guarded(window) and x <= spot[0] <= x + w and y <= spot[1] <= y + h:
            return {**read(window), "guarded": True, "id": wid}
    return None


def prompt(before=None, known=()):
    """A macOS permission prompt on screen, read, or None. With before, only one that appeared since, or one in known:
    a prompt left from earlier is not taken for what a new step is stuck on, unless it was already holding a step up."""
    try:
        shown = windows()
    except Exception:
        return None
    for wid, window in shown.items():
        if not guarded(window):
            continue
        if before is not None and wid in before and wid not in known:
            continue
        return {**read(window), "guarded": True, "id": wid}
    return None


def appeared(before):
    """Dialogs and prompts that came up since before, read: what each says and its buttons."""
    if sys.platform != "darwin":
        return []
    try:
        shown = windows()
    except Exception:
        return []
    found = []
    for wid, window in shown.items():
        if wid in before or window["owner"] in IGNORED:
            continue
        if guarded(window):
            found.append({**read(window), "guarded": True, "id": wid})
        elif window["level"] in LEVELS and window["box"][2] > 40 and window["box"][3] > 30:
            small = window["box"][2] <= SMALL[0] and window["box"][3] <= SMALL[1]
            seen = read(window, small)
            if seen.get("dialog") or (small and seen["buttons"]):
                found.append({**seen, "guarded": False, "id": wid})
    return found[:3]


def gather(element, budget=400):
    """The words and the button names inside an element, top to bottom."""
    from happy.system.macos_controls import attrs

    texts, buttons, queue, walked = [], [], [element], 0
    while queue and walked < budget:
        node = queue.pop(0)
        walked += 1
        got = attrs(node, ["AXRole", "AXTitle", "AXValue", "AXDescription", "AXChildren"])
        role = got.get("AXRole") or ""
        words = next((str(got[k]).strip() for k in ("AXTitle", "AXValue", "AXDescription")
                      if isinstance(got.get(k), str) and str(got[k]).strip()), "")
        if role == "AXButton" and words:
            buttons.append(words)
        elif role in ("AXStaticText", "AXTextArea", "AXHeading") and words and words not in texts:
            texts.append(words)
        queue.extend(got.get("AXChildren") or [])
    return texts, buttons


def read(window, small=True):
    """What a window says and which buttons it has: through Accessibility first, then by reading its picture.
    A big window is read only when it calls itself a dialog: a new app window holds thousands of things and asks nothing."""
    seen = {"app": window["owner"], "text": window["title"], "buttons": [], "dialog": False}
    try:
        from ApplicationServices import AXUIElementCreateApplication

        from happy.system.macos_controls import attr, attrs, frame

        root = AXUIElementCreateApplication(window["pid"])
        x, y, w, h = window["box"]
        # A SHEET LIKE "REPLACE THE FILE?" IS A WINDOW OF ITS OWN ON SCREEN, BUT A CHILD OF ITS WINDOW TO ACCESSIBILITY.
        tops = attr(root, "AXWindows") or []
        candidates = list(tops) + [c for t in tops for c in (attr(t, "AXChildren") or []) if attr(c, "AXRole") == "AXSheet"]
        for element in candidates:
            got = attrs(element, ["AXRole", "AXPosition", "AXSize", "AXSubrole", "AXTitle"])
            box = frame(got.get("AXPosition"), got.get("AXSize"))
            # THE WINDOW LIST COUNTS A PROMPT'S SHADOW, 75 POINTS ON EVERY SIDE, SO WINDOWS ARE MATCHED BY THEIR MIDDLES.
            if box and abs(box[0] + box[2] / 2 - x - w / 2) < 4 and abs(box[1] + box[3] / 2 - y - h / 2) < 4 \
                    and box[2] <= w + 1 and box[3] <= h + 1:
                sheet = got.get("AXRole") == "AXSheet"
                if not (small or sheet or got.get("AXSubrole") in DIALOG_ROLES):
                    return seen
                texts, buttons = gather(element)
                title = str(got.get("AXTitle") or "")
                seen.update(text=" ".join(([title] if title and title not in texts else []) + texts)[:600] or seen["text"],
                            buttons=buttons[:6], dialog=sheet or got.get("AXSubrole") in DIALOG_ROLES, sheet=sheet)
                break
    except Exception:
        pass
    if small and not seen["buttons"] and (not seen["text"] or window["owner"] in GUARDED):
        seen["text"] = recognised(window["id"])[:600] or seen["text"]
    return seen


def recognised(window_id):
    """The words in one window's picture, read on this Mac by Apple's text recognition; "" when it cannot be seen."""
    try:
        from Quartz import CGPreflightScreenCaptureAccess

        # WITHOUT SCREEN RECORDING, TAKING THE PICTURE WOULD ITSELF PUT UP A PROMPT, THE VERY THING BEING WATCHED FOR.
        if not CGPreflightScreenCaptureAccess():
            return ""
        import Vision
        from Foundation import NSURL

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "window.png"
            subprocess.run(["screencapture", "-x", "-o", "-l", str(window_id), str(path)], capture_output=True, timeout=5)
            if not path.exists() or not path.stat().st_size:
                return ""
            handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(str(path)), None)
            request = Vision.VNRecognizeTextRequest.alloc().init()
            request.setUsesLanguageCorrection_(True)
            ok, _ = handler.performRequests_error_([request], None)
            if not ok:
                return ""
            lines = []
            for observation in request.results() or []:
                best = observation.topCandidates_(1)
                if best:
                    lines.append(str(best[0].string()))
            return " ".join(lines)
    except Exception:
        return ""


def answer(allow, only=None):
    """Presses Allow, or Don't Allow, on the permission prompt on screen, or on the one named by only: what it asked and
    the button pressed, or None."""
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementPerformAction

    from happy.system.macos_controls import attr, attrs

    for wid, window in windows().items():
        if window["owner"] not in ANSWERABLE or not guarded(window) or only is not None and wid != only:
            continue
        asked = read(window)
        wanted = ALLOWING if allow else REFUSING
        queue = list(attr(AXUIElementCreateApplication(window["pid"]), "AXWindows") or [])
        while queue:
            node = queue.pop(0)
            got = attrs(node, ["AXRole", "AXTitle", "AXChildren"])
            title = str(got.get("AXTitle") or "").strip()
            if got.get("AXRole") == "AXButton" and title.lower() in wanted:
                AXUIElementPerformAction(node, "AXPress")
                # A LATER macOS MAY REFUSE A PRESS FROM SOFTWARE HERE; THE PROMPT STILL UP IS THE ONLY SURE SIGN.
                time.sleep(0.8)
                return {**asked, "id": wid, "pressed": title if wid not in windows() else None}
            queue.extend(got.get("AXChildren") or [])
        return {**asked, "id": wid, "pressed": None}
    return None


def described(found, bare=False):
    """One popup in words the model reads; bare leaves out what to do about it."""
    text = " ".join((found.get("text") or "").split())
    buttons = ", ".join(found.get("buttons") or [])
    said = f"“{text}”" if text else "(its words could not be read)"
    if found.get("guarded") and bare:
        return f"a macOS permission prompt: {said}"
    if found.get("guarded"):
        if found.get("app") in ANSWERABLE:
            return (f"a macOS permission prompt: {said}{f' (buttons: {buttons})' if buttons else ''}. Ask the person whether "
                    "to allow it; answer_permission presses their choice once they say")
        return (f"a macOS security prompt: {said}{f' (buttons: {buttons})' if buttons else ''}. Only the person can answer "
                "this one, at the computer")
    where = "a sheet" if found.get("sheet") else "a dialog"
    return f"{where} from {found.get('app') or 'an app'}: {said}{f' (buttons: {buttons})' if buttons else ''}"
