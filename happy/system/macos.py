"""macOS controls, reached through the system frameworks rather than extra installs."""

import ctypes
import ctypes.util
import os
import subprocess
import time
from functools import cache
from pathlib import Path


class Failed(RuntimeError):
    pass


def osascript(script, timeout=15):
    done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise Failed(done.stderr.strip() or "AppleScript failed")
    return done.stdout.strip()


@cache
def display_services():
    cg = ctypes.CDLL(ctypes.util.find_library("CoreGraphics"))
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    ds = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
    ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
    return cg, ds


def get_brightness():
    cg, ds = display_services()
    value = ctypes.c_float()
    if ds.DisplayServicesGetBrightness(cg.CGMainDisplayID(), ctypes.byref(value)) != 0:
        raise Failed("this display does not report its brightness")
    return round(value.value * 100)


def set_brightness(percent):
    cg, ds = display_services()
    if ds.DisplayServicesSetBrightness(cg.CGMainDisplayID(), max(0.0, min(1.0, percent / 100))) != 0:
        raise Failed("this display does not let its brightness be set")


@cache
def keyboard_client():
    import objc
    from Foundation import NSBundle

    NSBundle.bundleWithPath_("/System/Library/PrivateFrameworks/CoreBrightness.framework").load()
    client = objc.lookUpClass("KeyboardBrightnessClient").alloc().init()
    ids = client.copyKeyboardBacklightIDs()
    if not ids:
        raise Failed("this Mac has no keyboard backlight")
    return client, ids[0]


def get_keyboard_light():
    client, kid = keyboard_client()
    return round(client.brightnessForKeyboard_(kid) * 100)


def set_keyboard_light(percent):
    client, kid = keyboard_client()
    level = max(0.0, min(1.0, percent / 100))
    client.enableAutoBrightness_forKeyboard_(False, kid)
    client.setBrightness_fadeSpeed_commit_forKeyboard_(level, 350, True, kid)


def get_volume():
    settings = osascript("get volume settings")
    parts = dict(p.strip().split(":", 1) for p in settings.split(","))
    return int(parts["output volume"]), parts["output muted"].strip() == "true"


def set_volume(percent):
    osascript(f"set volume output volume {max(0, min(100, int(percent)))}")


def set_muted(muted):
    osascript(f"set volume output muted {'true' if muted else 'false'}")


# THE MOUSE GLIDES IN THIS MANY STEPS, THEN RESTS BEFORE IT PRESSES: WHAT ONLY SHOWS UNDER A POINTER NEEDS A MOMENT TO.
GLIDE, ARRIVE, ASIDE = 8, 0.25, 12
MEDIA_KEYS = {"toggle": 16, "next": 17, "previous": 18}


def media_key(action):
    from AppKit import NSEvent
    from Quartz import CGEventPost, kCGHIDEventTap

    key = MEDIA_KEYS[action]
    for state in (0xA, 0xB):
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            14, (0, 0), state << 8, 0, 0, None, 8, (key << 16) | (state << 8), -1
        )
        CGEventPost(kCGHIDEventTap, event.CGEvent())


KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34,
    "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46,
    ".": 47, "`": 50, "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
    "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116,
    "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101,
    "f10": 109, "f11": 103, "f12": 111,
}
MODIFIERS = {"cmd": 1 << 20, "command": 1 << 20, "shift": 1 << 17, "ctrl": 1 << 18, "control": 1 << 18,
             "alt": 1 << 19, "option": 1 << 19, "opt": 1 << 19, "fn": 1 << 23}


def press(combo):
    """Presses a combination like "cmd+shift+t" in whatever app is in front."""
    from Quartz import CGEventCreateKeyboardEvent, CGEventPost, CGEventSetFlags, kCGHIDEventTap

    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    flags = 0
    for part in parts[:-1]:
        if part not in MODIFIERS:
            raise Failed(f"unknown modifier {part}")
        flags |= MODIFIERS[part]
    key = parts[-1]
    if key not in KEYCODES:
        raise Failed(f"unknown key {key}")
    for down in (True, False):
        event = CGEventCreateKeyboardEvent(None, KEYCODES[key], down)
        CGEventSetFlags(event, flags)
        CGEventPost(kCGHIDEventTap, event)
        time.sleep(0.01)


def paste(text):
    """Types text by pasting it, then puts back whatever was on the clipboard."""
    from AppKit import NSPasteboard, NSPasteboardTypeString

    board = NSPasteboard.generalPasteboard()
    before = board.stringForType_(NSPasteboardTypeString)
    board.clearContents()
    board.setString_forType_(text, NSPasteboardTypeString)
    press("cmd+v")
    time.sleep(0.25)
    if before is not None:
        board.clearContents()
        board.setString_forType_(before, NSPasteboardTypeString)


def front_is_happy():
    from AppKit import NSWorkspace

    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return bool(app) and app.processIdentifier() == os.getpid()


def frontmost():
    from AppKit import NSWorkspace

    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.localizedName() if app else ""


def front_window_title():
    from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

    owner = frontmost()
    for window in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []:
        if window.get("kCGWindowOwnerName") == owner and window.get("kCGWindowLayer") == 0:
            return window.get("kCGWindowName") or ""
    return ""


def running_apps():
    from AppKit import NSWorkspace

    return [a.localizedName() for a in NSWorkspace.sharedWorkspace().runningApplications()
            if a.activationPolicy() == 0 and a.localizedName()]


APP_DIRS = ["/Applications", "/System/Applications", "/System/Applications/Utilities",
            str(Path.home() / "Applications"), "/Applications/Utilities"]


def installed_apps():
    found = {}
    for folder in APP_DIRS:
        root = Path(folder)
        if not root.exists():
            continue
        for app in list(root.glob("*.app")) + list(root.glob("*/*.app")):
            found.setdefault(app.stem, str(app))
    found.setdefault("Finder", "/System/Library/CoreServices/Finder.app")
    return found


def open_app(path_or_name):
    done = subprocess.run(["open", "-a", path_or_name], capture_output=True, text=True)
    if done.returncode != 0:
        raise Failed(done.stderr.strip() or f"could not open {path_or_name}")


def quit_app(name):
    # ASKED DIRECTLY, LIKE CMD+Q, AND NOT BY APPLESCRIPT: THAT PUT UP "ALLOW HAPPY TO CONTROL …?" FOR EVERY APP EVER QUIT.
    from AppKit import NSWorkspace

    apps = [a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.localizedName() == name]
    if not apps:
        raise Failed(f"{name} is not open")
    for app in apps:
        app.terminate()


def open_path(path, app=None, reveal=False):
    args = ["open"] + (["-R"] if reveal else []) + (["-a", app] if app else []) + [str(path)]
    done = subprocess.run(args, capture_output=True, text=True)
    if done.returncode != 0:
        raise Failed(done.stderr.strip() or f"could not open {path}")


def spotlight(query, folders_only=False, limit=12):
    """Finds files by name through Spotlight, most recently used first."""
    kind = ' && kMDItemContentType == "public.folder"' if folders_only else ""
    words = " && ".join(f'kMDItemFSName == "*{w}*"cd' for w in query.split())
    done = subprocess.run(["mdfind", "-onlyin", str(Path.home()), f"({words}){kind}"],
                          capture_output=True, text=True, timeout=10)
    hits = [h for h in done.stdout.splitlines() if h and "/Library/" not in h and "/." not in h
            and "/node_modules/" not in h and "/.venv/" not in h]
    return hits[:200]


def display():
    """Where the display holding the window in front is, as left, top, width and height in points."""
    from AppKit import NSWorkspace
    from Quartz import (CGDisplayBounds, CGGetDisplaysWithPoint, CGMainDisplayID, CGWindowListCopyWindowInfo, kCGNullWindowID,
                        kCGWindowListOptionOnScreenOnly)

    front, held = NSWorkspace.sharedWorkspace().frontmostApplication(), CGMainDisplayID()
    for each in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []:
        if front is not None and each.get("kCGWindowOwnerPID") == front.processIdentifier() and each.get("kCGWindowLayer") == 0:
            box = each["kCGWindowBounds"]
            error, found, _ = CGGetDisplaysWithPoint((box["X"] + box["Width"] / 2, box["Y"] + box["Height"] / 2), 1, None, None)
            held = found[0] if not error and found else held
            break
    bounds = CGDisplayBounds(held)
    return bounds.origin.x, bounds.origin.y, bounds.size.width, bounds.size.height


def stack():
    """Every window on screen but Happy's own, front to back: its number, its box in points, and its title."""
    import os

    from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

    found = []
    for each in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []:
        # THE POINTER ITSELF IS A WINDOW OF THE WINDOW SERVER'S.
        if each.get("kCGWindowOwnerPID") != os.getpid() and each.get("kCGWindowOwnerName") != "Window Server":
            box = each["kCGWindowBounds"]
            found.append((int(each["kCGWindowNumber"]), (box["X"], box["Y"], box["Width"], box["Height"]), str(each.get("kCGWindowName") or "")))
    return found


def pointer():
    """Where the mouse is, in points."""
    from Quartz import CGEventCreate, CGEventGetLocation

    here = CGEventGetLocation(CGEventCreate(None))
    return here.x, here.y


def mouse_event(kind, at, right=False, clicks=0):
    from Quartz import (CGEventCreateMouseEvent, CGEventPost, CGEventSetIntegerValueField, kCGHIDEventTap, kCGMouseButtonLeft,
                        kCGMouseButtonRight, kCGMouseEventClickState)

    event = CGEventCreateMouseEvent(None, kind, at, kCGMouseButtonRight if right else kCGMouseButtonLeft)
    if clicks:
        CGEventSetIntegerValueField(event, kCGMouseEventClickState, clicks)
    CGEventPost(kCGHIDEventTap, event)
    time.sleep(0.02)


def glide(spot, start=None, kind=None):
    """Moves the mouse to a spot and rests there. It always arrives by moving, from a little aside when it is already there:
    much of what is on a screen shows only under a pointer that moves."""
    from Quartz import kCGEventMouseMoved

    start = start or pointer()
    if max(abs(a - b) for a, b in zip(start, spot)) < ASIDE:
        start = spot[0] - ASIDE, spot[1] - ASIDE
    for step in range(1, GLIDE + 1):
        mouse_event(kind or kCGEventMouseMoved, tuple(a + (b - a) * step / GLIDE for a, b in zip(start, spot)))
    time.sleep(ARRIVE)


def mouse(action, spot, to=None, seconds=0):
    """Works the mouse where it rests: click, double_click, right_click, hold for some seconds, drag to another spot once held for
    them, scroll_up, scroll_down."""
    from Quartz import (CGEventCreateScrollWheelEvent, CGEventPost, kCGEventLeftMouseDown, kCGEventLeftMouseDragged, kCGEventLeftMouseUp,
                        kCGEventRightMouseDown, kCGEventRightMouseUp, kCGHIDEventTap, kCGScrollEventUnitPixel)

    if action in ("click", "double_click"):
        for clicks in range(1, 3 if action == "double_click" else 2):
            mouse_event(kCGEventLeftMouseDown, spot, clicks=clicks)
            mouse_event(kCGEventLeftMouseUp, spot, clicks=clicks)
    elif action == "right_click":
        mouse_event(kCGEventRightMouseDown, spot, right=True, clicks=1)
        mouse_event(kCGEventRightMouseUp, spot, right=True, clicks=1)
    elif action == "hold":
        mouse_event(kCGEventLeftMouseDown, spot, clicks=1)
        time.sleep(seconds)
        mouse_event(kCGEventLeftMouseUp, spot, clicks=1)
    elif action == "drag":
        mouse_event(kCGEventLeftMouseDown, spot, clicks=1)
        time.sleep(max(seconds, ARRIVE))
        glide(to, spot, kCGEventLeftMouseDragged)
        mouse_event(kCGEventLeftMouseUp, to, clicks=1)
    elif action in ("scroll_up", "scroll_down"):
        CGEventPost(kCGHIDEventTap, CGEventCreateScrollWheelEvent(None, kCGScrollEventUnitPixel, 1, 600 if action == "scroll_up" else -600))


def screenshot(box=None):
    """The main display as a PNG, or the part of the screen in a box given in points, which leaves the pointer out."""
    import tempfile

    from Quartz import CGPreflightScreenCaptureAccess

    part = ["-R", ",".join(f"{v:.0f}" for v in box)] if box else ["-C"]
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as file:
        path = file.name
    done = subprocess.run(["screencapture", "-x", *part, "-t", "png", path], capture_output=True)
    data = Path(path).read_bytes() if done.returncode == 0 and Path(path).exists() else b""
    Path(path).unlink(missing_ok=True)
    # WITHOUT THE PERMISSION macOS MAY STILL HAND OVER A PICTURE, OF THE BARE DESKTOP.
    if not data or not CGPreflightScreenCaptureAccess():
        raise Failed("the screen could not be pictured: Happy needs Screen Recording, in System Settings under Privacy & Security")
    return data


def selected_text():
    """The text selected in the front app, read through Accessibility."""
    from ApplicationServices import (AXUIElementCopyAttributeValue, AXUIElementCreateSystemWide,
                                     kAXFocusedUIElementAttribute, kAXSelectedTextAttribute)

    # ASKING HAPPY'S OWN WINDOW RUNS ITS WEB VIEW ON THIS THREAD, AND CHROMIUM KILLS THE APP FOR IT.
    if front_is_happy():
        return ""
    system = AXUIElementCreateSystemWide()
    err, focused = AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute, None)
    if err or focused is None:
        return ""
    err, text = AXUIElementCopyAttributeValue(focused, kAXSelectedTextAttribute, None)
    return "" if err or not text else str(text)


# WHAT macOS SAYS TO "MAY HAPPY SEND THIS APP APPLE EVENTS?", ASKED WITHOUT SHOWING ITS PROMPT UNLESS ask IS TRUE.
AUTOMATION = {0: "granted", -1743: "denied", -1744: "unasked", -600: "not running"}


def may_control(bundle_id, ask=False):
    """Whether Happy may control an app by AppleScript: "granted", "denied", "unasked" or "not running".
    With ask, macOS shows its prompt if it has not been answered, and this waits for the answer."""
    import ctypes

    class AEDesc(ctypes.Structure):
        _fields_ = [("descriptorType", ctypes.c_uint32), ("dataHandle", ctypes.c_void_p)]

    def code(text):
        return int.from_bytes(text.encode(), "big")

    services = ctypes.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
    services.AEDeterminePermissionToAutomateTarget.restype = ctypes.c_int32
    services.AEDeterminePermissionToAutomateTarget.argtypes = [ctypes.POINTER(AEDesc), ctypes.c_uint32, ctypes.c_uint32, ctypes.c_ubyte]
    target, name = AEDesc(), bundle_id.encode()
    if services.AECreateDesc(code("bund"), name, len(name), ctypes.byref(target)) != 0:
        return "unasked"
    try:
        status = services.AEDeterminePermissionToAutomateTarget(ctypes.byref(target), code("****"), code("****"), 1 if ask else 0)
    finally:
        services.AEDisposeDesc(ctypes.byref(target))
    return AUTOMATION.get(status, "unasked")


def trusted():
    from ApplicationServices import AXIsProcessTrusted

    return bool(AXIsProcessTrusted())


def output_device():
    """The sound output macOS is using right now, by name, read fresh from CoreAudio."""
    return audio_name(audio_read(1, "dOut"))


def input_device():
    """The microphone macOS is using right now, by name, read fresh from CoreAudio."""
    return audio_name(audio_read(1, "dIn "))


def screen_asleep():
    """Whether no screen is on: the Mac is asleep, waking only for its own upkeep, or its lid is down."""
    from Quartz import CGGetActiveDisplayList

    failed, _, awake = CGGetActiveDisplayList(16, None, None)
    return not failed and awake == 0


def headphones():
    """Whether macOS is playing into something worn, which its microphone cannot hear: the headphone jack, or a Bluetooth headset."""
    device = audio_read(1, "dOut")
    if not device:
        return False
    if audio_read(device, "ssrc", scope="outp") == fourcc("hdpn"):
        return True
    bluetooth = (fourcc("blue"), fourcc("blea"))
    if audio_read(device, "tran") not in bluetooth:
        return False
    # AIRPODS SHOW UP AS TWO DEVICES OF ONE NAME, THE MICROPHONE APART FROM THE SPEAKERS, SO THE MATCH IS BY NAME.
    name = audio_name(device)
    return audio_has(device, "inpt") or any(audio_has(d, "inpt") and audio_read(d, "tran") in bluetooth and audio_name(d) == name
                                            for d in audio_devices())


def sound_devices(scope):
    """The names of every device with sound going "inpt" (microphones) or "outp" (speakers), read fresh from CoreAudio."""
    return [name for device in audio_devices() if audio_has(device, scope) and (name := audio_name(device))]


class AudioAddress(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


def fourcc(text):
    import struct

    return struct.unpack(">I", text.encode())[0]


@cache
def core_audio():
    return ctypes.CDLL(ctypes.util.find_library("CoreAudio"))


def audio_read(owner, selector, kind=ctypes.c_uint32, scope="glob"):
    """One CoreAudio property of a device, or of the whole system when the owner is 1; None when it has none."""
    value = kind()
    size = ctypes.c_uint32(ctypes.sizeof(value))
    where = AudioAddress(fourcc(selector), fourcc(scope), 0)
    failed = core_audio().AudioObjectGetPropertyData(ctypes.c_uint32(owner), ctypes.byref(where), 0, None, ctypes.byref(size), ctypes.byref(value))
    return None if failed else value.value


def audio_has(device, scope):
    size = ctypes.c_uint32(0)
    where = AudioAddress(fourcc("stm#"), fourcc(scope), 0)
    core_audio().AudioObjectGetPropertyDataSize(ctypes.c_uint32(device), ctypes.byref(where), 0, None, ctypes.byref(size))
    return size.value > 0


def audio_devices():
    size = ctypes.c_uint32(0)
    where = AudioAddress(fourcc("dev#"), fourcc("glob"), 0)
    if core_audio().AudioObjectGetPropertyDataSize(ctypes.c_uint32(1), ctypes.byref(where), 0, None, ctypes.byref(size)):
        return []
    ids = (ctypes.c_uint32 * (size.value // 4))()
    core_audio().AudioObjectGetPropertyData(ctypes.c_uint32(1), ctypes.byref(where), 0, None, ctypes.byref(size), ids)
    return list(ids)


def audio_name(device):
    if not device:
        return ""
    name = audio_read(device, "lnam", ctypes.c_void_p)
    if not name:
        return ""
    foundation = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    foundation.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    text = ctypes.create_string_buffer(256)
    foundation.CFStringGetCString(name, text, 256, 0x08000100)
    foundation.CFRelease(ctypes.c_void_p(name))
    return text.value.decode()


def cursor_from_background():
    """Lets this app set the cursor while another app is in front, which is all Happy ever is."""
    try:
        services = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        foundation = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        services._CGSDefaultConnection.restype = ctypes.c_int
        foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
        foundation.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        connection = services._CGSDefaultConnection()
        key = foundation.CFStringCreateWithCString(None, b"SetsCursorInBackground", 0x08000100)
        true = ctypes.c_void_p.in_dll(foundation, "kCFBooleanTrue")
        services.CGSSetConnectionProperty.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        services.CGSSetConnectionProperty(connection, connection, key, true)
        return True
    except Exception:
        return False


def battery():
    """(percent, charging, time left) from pmset, or None on a Mac without a battery."""
    import re

    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    match = re.search(r"(\d+)%; ([\w ]+);(?: (\d+:\d+) remaining)?", out)
    if not match:
        return None
    state = match.group(2).strip()
    return int(match.group(1)), state in ("charging", "charged", "finishing charge") or "AC Power" in out, match.group(3) or ""


def wifi_device():
    import re

    out = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True).stdout
    match = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\nDevice: (\w+)", out)
    if not match:
        raise Failed("this Mac has no Wi-Fi")
    return match.group(1)


def wifi():
    """(on, network name) for the Wi-Fi."""
    device = wifi_device()
    power = subprocess.run(["networksetup", "-getairportpower", device], capture_output=True, text=True).stdout
    if not power.strip().endswith("On"):
        return False, ""
    route = subprocess.run(["ipconfig", "getsummary", device], capture_output=True, text=True).stdout
    name = next((line.split(" : ", 1)[1].strip() for line in route.splitlines() if line.strip().startswith("SSID :")), "")
    # RECENT MACOS HIDES THE NETWORK'S NAME FROM ANY APP WITHOUT LOCATION ACCESS.
    return True, "" if name == "<redacted>" else name


def set_wifi(on):
    subprocess.run(["networksetup", "-setairportpower", wifi_device(), "on" if on else "off"], check=True)


def get_clipboard():
    return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout


def set_clipboard(text):
    subprocess.run(["pbcopy"], input=text, text=True, check=True)


def power(action):
    """Sleep, restart or shut down the way the menu does, so apps still ask about unsaved work."""
    if action == "sleep":
        subprocess.run(["pmset", "sleepnow"], capture_output=True)
        return
    osascript(f'tell application "System Events" to {"restart" if action == "restart" else "shut down"}')


def stay_awake():
    """Keeps the Mac awake while Happy runs, the screen left free to sleep. On the charger that holds even with the
    lid closed and no display, so a Mac that slept on battery stays up once the charger is back; on battery the lid
    still puts it to sleep."""
    subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def trash(path):
    """Moves a file to the Trash the way Finder does, and returns where it ended up."""
    from Foundation import NSFileManager, NSURL

    moved, landed, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        NSURL.fileURLWithPath_(str(path)), None, None)
    if not moved:
        raise Failed(str(error.localizedDescription()) if error else "the Trash refused it")
    return landed.path()


def untrash(held, original):
    import shutil

    if not Path(held).exists():
        raise Failed("it is no longer in the Trash; it may have been emptied")
    Path(original).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(held, original)


AGENT = Path.home() / "Library" / "LaunchAgents" / "com.happy.agent.plist"


def start_at_login(on, command, folder):
    """A LaunchAgent that starts Happy when the person logs in, carrying this PATH so it finds the same tools."""
    import os
    import plistlib

    if not on:
        AGENT.unlink(missing_ok=True)
        return
    wanted = {"Label": "com.happy.agent", "ProgramArguments": command, "WorkingDirectory": str(folder),
              "RunAtLoad": True, "ProcessType": "Interactive",
              "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
              "StandardOutPath": str(Path.home() / ".happy" / "happy.out"),
              "StandardErrorPath": str(Path.home() / ".happy" / "happy.out")}
    if AGENT.exists() and plistlib.loads(AGENT.read_bytes()) == wanted:
        return
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    AGENT.write_bytes(plistlib.dumps(wanted))


LOCATE = Path(__file__).with_name("locate")


def locator():
    """The Location Services helper, built once as a small app, since macOS shows the location prompt only for a program inside one."""
    import shutil

    from happy import paths

    bundle = paths.HOME / "bin" / "Happy.app"
    built = bundle / "Contents" / "MacOS" / "locate"
    source = LOCATE / "main.swift"
    if built.exists() and built.stat().st_mtime >= max(source.stat().st_mtime, (LOCATE / "Info.plist").stat().st_mtime):
        return built
    (paths.HOME / "bin" / "locate").unlink(missing_ok=True)
    built.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(LOCATE / "Info.plist", bundle / "Contents" / "Info.plist")
    try:
        subprocess.run(["swiftc", "-O", str(source), "-o", str(built)], capture_output=True, check=True, timeout=180)
        subprocess.run(["codesign", "-s", "-", "-f", str(bundle)], capture_output=True, check=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        raise Failed(f"could not build the location helper ({error}); the Xcode command line tools provide swiftc")
    return built


def locate():
    """(latitude, longitude, metres accurate) from Location Services."""
    import json

    try:
        out = subprocess.run([str(locator())], capture_output=True, text=True, timeout=25).stdout
        answer = json.loads(out.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as error:
        raise Failed(f"Location Services did not answer ({error})")
    if answer.get("error") == "denied":
        raise Failed("Location Services is off for Happy; turn on Happy in System Settings, Privacy & Security, Location Services")
    if "error" in answer:
        raise Failed(f"Location Services could not find this Mac ({answer['error']})")
    return answer["lat"], answer["lon"], answer["accuracy"]
