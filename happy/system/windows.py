"""Windows controls, written to the same shape as the macOS ones; untested on real hardware so far."""

import ctypes
import os
import subprocess
import time
from pathlib import Path


class Failed(RuntimeError):
    pass


def powershell(script, timeout=15):
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                          text=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise Failed(done.stderr.strip() or "PowerShell failed")
    return done.stdout.strip()


def get_brightness():
    import screen_brightness_control as sbc

    return int(sbc.get_brightness(display=0)[0])


def set_brightness(percent):
    import screen_brightness_control as sbc

    sbc.set_brightness(max(0, min(100, int(percent))), display=0)


def get_keyboard_light():
    raise Failed("Windows has no standard way to reach the keyboard backlight")


def set_keyboard_light(percent):
    raise Failed("Windows has no standard way to reach the keyboard backlight")


def endpoint():
    from pycaw.pycaw import AudioUtilities

    return AudioUtilities.GetSpeakers().EndpointVolume


def get_volume():
    volume = endpoint()
    return round(volume.GetMasterVolumeLevelScalar() * 100), bool(volume.GetMute())


def set_volume(percent):
    endpoint().SetMasterVolumeLevelScalar(max(0, min(100, int(percent))) / 100, None)


def set_muted(muted):
    endpoint().SetMute(1 if muted else 0, None)


VK = {
    "toggle": 0xB3, "next": 0xB0, "previous": 0xB1,
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "cmd": 0x11,
    "return": 0x0D, "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
    "escape": 0x1B, "esc": 0x1B, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}


# THE MOUSE GLIDES IN THIS MANY STEPS, THEN RESTS BEFORE IT PRESSES: WHAT ONLY SHOWS UNDER A POINTER NEEDS A MOMENT TO.
GLIDE, ARRIVE, ASIDE = 8, 0.25, 12


def tap(code, up=False):
    ctypes.windll.user32.keybd_event(code, 0, 2 if up else 0, 0)


def media_key(action):
    tap(VK[action])
    tap(VK[action], up=True)


def press(combo):
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    codes = []
    for part in parts:
        if part in VK:
            codes.append(VK[part])
        elif len(part) == 1:
            # PYNPUT, LOADED FOR THE TALK KEY, MAKES THE SHARED VkKeyScanW TAKE A CHARACTER, NOT A NUMBER; A WCHAR IS TAKEN
            # EITHER WAY.
            codes.append(ctypes.windll.user32.VkKeyScanW(ctypes.c_wchar(part)) & 0xFF)
        else:
            raise Failed(f"unknown key {part}")
    for code in codes:
        tap(code)
    for code in reversed(codes):
        tap(code, up=True)
        time.sleep(0.01)


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("hWnd", ctypes.c_void_p), ("uCallbackMessage", ctypes.c_uint32),
                ("uEdge", ctypes.c_uint32), ("rc", ctypes.c_long * 4), ("lParam", ctypes.c_ssize_t)]


EDGES = {0: "left", 1: "top", 2: "right", 3: "bottom"}


def taskbar():
    """The edge the taskbar is docked on, how thick it is in pixels, and whether it hides itself; None if unknown."""
    data = APPBARDATA()
    data.cbSize = ctypes.sizeof(APPBARDATA)
    shell = ctypes.windll.shell32
    shell.SHAppBarMessage.restype = ctypes.c_size_t
    # ABM_GETTASKBARPOS, THEN ABM_GETSTATE, WHOSE FIRST BIT IS "HIDES ITSELF".
    if not shell.SHAppBarMessage(5, ctypes.byref(data)):
        return None
    left, top, right, bottom = data.rc
    edge = EDGES.get(data.uEdge)
    hides = bool(shell.SHAppBarMessage(4, ctypes.byref(data)) & 1)
    return edge, (right - left) if edge in ("left", "right") else (bottom - top), hides


def paste(text):
    subprocess.run(["clip"], input=text.encode("utf-16-le"), check=True)
    press("ctrl+v")


def frontmost():
    user32 = ctypes.windll.user32
    window = user32.GetForegroundWindow()
    buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(window, buffer, 512)
    return buffer.value.rsplit(" - ", 1)[-1]


def front_window_title():
    user32 = ctypes.windll.user32
    buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buffer, 512)
    return buffer.value


def running_apps():
    out = powershell("Get-Process | Where-Object {$_.MainWindowTitle} | Select-Object -ExpandProperty ProcessName")
    return sorted(set(out.splitlines()))


def installed_apps():
    found = {}
    for root in (Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")), Path(os.environ.get("APPDATA", ""))):
        menu = root / "Microsoft/Windows/Start Menu/Programs"
        for link in menu.rglob("*.lnk"):
            found.setdefault(link.stem, str(link))
    return found


def open_app(path_or_name):
    os.startfile(path_or_name)


def quit_app(name):
    powershell(f"Get-Process | Where-Object {{$_.MainWindowTitle -like '*{name}*' -or $_.ProcessName -like '*{name}*'}} | ForEach-Object {{ $_.CloseMainWindow() | Out-Null }}")


def open_path(path, app=None, reveal=False):
    if reveal:
        subprocess.run(["explorer", "/select,", str(path)])
    elif app:
        subprocess.Popen([app, str(path)], shell=True)
    else:
        os.startfile(str(path))


def spotlight(query, folders_only=False, limit=12):
    words = query.lower().split()
    hits = []
    for base in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "source", "projects"):
        root = Path.home() / base
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if any(part.startswith(".") or part == "node_modules" for part in path.parts):
                continue
            if folders_only and not path.is_dir():
                continue
            if all(w in path.name.lower() for w in words):
                hits.append(str(path))
                if len(hits) >= 200:
                    return hits
    return hits


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("rcMonitor", ctypes.c_long * 4), ("rcWork", ctypes.c_long * 4), ("dwFlags", ctypes.c_uint32)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


def libraries():
    """user32 and gdi32 of Happy's own, whose handles keep all 64 bits, apart from the shared ones other packages set up."""
    user, gdi, handle, whole = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.c_void_p, ctypes.c_int
    for name, back, takes in (("GetForegroundWindow", handle, []), ("MonitorFromWindow", handle, [handle, ctypes.c_uint32]),
                              ("GetMonitorInfoW", whole, [handle, handle]), ("GetDC", handle, [handle]), ("ReleaseDC", whole, [handle, handle])):
        getattr(user, name).restype, getattr(user, name).argtypes = back, takes
    for name, back, takes in (("CreateCompatibleDC", handle, [handle]), ("CreateCompatibleBitmap", handle, [handle, whole, whole]),
                              ("SelectObject", handle, [handle, handle]), ("DeleteObject", whole, [handle]), ("DeleteDC", whole, [handle]),
                              ("BitBlt", whole, [handle, whole, whole, whole, whole, handle, whole, whole, ctypes.c_uint32]),
                              ("GetDIBits", whole, [handle, handle, ctypes.c_uint32, ctypes.c_uint32, handle, handle, ctypes.c_uint32])):
        getattr(gdi, name).restype, getattr(gdi, name).argtypes = back, takes
    return user, gdi


def display():
    """Where the display holding the window in front is, as left, top, width and height in pixels."""
    user, _ = libraries()
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    # MONITOR_DEFAULTTOPRIMARY: WITH NO WINDOW IN FRONT, THE MAIN DISPLAY.
    if not user.GetMonitorInfoW(user.MonitorFromWindow(user.GetForegroundWindow(), 1), ctypes.byref(info)):
        return 0, 0, user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    left, top, right, bottom = info.rcMonitor
    return left, top, right - left, bottom - top


def stack():
    """Every window on screen but Happy's own, front to back: its handle, its box in pixels, and its title."""
    import os

    user, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    def each(window, _):
        window, owner, box, title = ctypes.c_void_p(window), ctypes.c_uint32(), (ctypes.c_long * 4)(), ctypes.create_unicode_buffer(256)
        user.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if user.IsWindowVisible(window) and not user.IsIconic(window) and owner.value != os.getpid():
            user.GetWindowRect(window, ctypes.byref(box))
            user.GetWindowTextW(window, title, 256)
            found.append((window.value, (box[0], box[1], box[2] - box[0], box[3] - box[1]), title.value))
        return 1

    user.EnumWindows(each, None)
    return found


def pointer():
    """Where the mouse is, in pixels."""
    here = (ctypes.c_long * 2)()
    ctypes.WinDLL("user32").GetCursorPos(ctypes.byref(here))
    return here[0], here[1]


def glide(spot, start=None):
    """Moves the mouse to a spot and rests there. It always arrives by moving, from a little aside when it is already there:
    much of what is on a screen shows only under a pointer that moves."""
    user, start = ctypes.WinDLL("user32"), start or pointer()
    if max(abs(a - b) for a, b in zip(start, spot)) < ASIDE:
        start = spot[0] - ASIDE, spot[1] - ASIDE
    for step in range(1, GLIDE + 1):
        user.SetCursorPos(*(round(a + (b - a) * step / GLIDE) for a, b in zip(start, spot)))
        time.sleep(0.02)
    time.sleep(ARRIVE)


def mouse(action, spot, to=None, seconds=0):
    """Works the mouse where it rests: click, double_click, right_click, hold for some seconds, drag to another spot once held for
    them, scroll_up, scroll_down."""
    user = ctypes.WinDLL("user32")
    left, right, wheel = (0x0002, 0x0004), (0x0008, 0x0010), 0x0800

    def send(*flags):
        for flag in flags:
            user.mouse_event(flag, 0, 0, 0, 0)
            time.sleep(0.02)

    if action in ("click", "double_click"):
        send(*left * (2 if action == "double_click" else 1))
    elif action == "right_click":
        send(*right)
    elif action == "hold":
        send(left[0])
        time.sleep(seconds)
        send(left[1])
    elif action == "drag":
        send(left[0])
        time.sleep(max(seconds, ARRIVE))
        glide(to, spot)
        send(left[1])
    elif action in ("scroll_up", "scroll_down"):
        user.mouse_event(wheel, 0, 0, 5 * (120 if action == "scroll_up" else -120), 0)


def screenshot(box=None):
    """The main display as a PNG, or the part of the screen in a box given in pixels."""
    from PySide6.QtCore import QBuffer
    from PySide6.QtGui import QImage

    user, gdi = libraries()
    left, top, wide, tall = (round(v) for v in box or (0, 0, user.GetSystemMetrics(0), user.GetSystemMetrics(1)))
    screen = user.GetDC(None)
    memory, bitmap = gdi.CreateCompatibleDC(screen), gdi.CreateCompatibleBitmap(screen, wide, tall)
    before = gdi.SelectObject(memory, bitmap)
    try:
        copied = gdi.BitBlt(memory, 0, 0, wide, tall, screen, left, top, 0x00CC0020)
        gdi.SelectObject(memory, before)
        # A NEGATIVE HEIGHT ASKS FOR THE ROWS FROM THE TOP DOWN.
        head = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=wide, biHeight=-tall, biPlanes=1, biBitCount=32)
        held = ctypes.create_string_buffer(wide * tall * 4)
        if not copied or not gdi.GetDIBits(memory, bitmap, 0, tall, held, ctypes.byref(head), 0):
            raise Failed("Windows gave no picture of the screen; it may be locked")
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(None, screen)
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    QImage(held.raw, wide, tall, wide * 4, QImage.Format.Format_RGB32).save(buffer, "PNG")
    return bytes(buffer.data())


def selected_text():
    return ""


def trusted():
    return True


def battery():
    out = powershell("$b = Get-CimInstance Win32_Battery; if ($b) { \"$($b.EstimatedChargeRemaining) $($b.BatteryStatus) $($b.EstimatedRunTime)\" }")
    if not out:
        return None
    percent, status, minutes = (out.split() + ["", ""])[:3]
    left = int(minutes) if minutes.isdigit() and int(minutes) < 10000 else 0
    return int(percent), status in ("2", "6", "7", "8", "9"), f"{left // 60}:{left % 60:02d}" if left else ""


def wifi():
    out = powershell("netsh wlan show interfaces")
    state = next((line.split(":", 1)[1].strip() for line in out.splitlines() if line.strip().startswith("State")), "")
    name = next((line.split(":", 1)[1].strip() for line in out.splitlines() if line.strip().startswith("SSID")), "")
    if not state:
        raise Failed("this PC has no Wi-Fi")
    return state != "disconnected" or bool(name), name


def set_wifi(on):
    try:
        powershell(f'netsh interface set interface name="Wi-Fi" admin={"enabled" if on else "disabled"}')
    except Failed as error:
        raise Failed(f"Windows needs administrator rights to switch the Wi-Fi ({error})") from None


def get_clipboard():
    return powershell("Get-Clipboard -Raw")


def set_clipboard(text):
    subprocess.run(["clip"], input=text.encode("utf-16-le"), check=True)


def power(action):
    if action == "sleep":
        subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    else:
        subprocess.run(["shutdown", "/r" if action == "restart" else "/s", "/t", "0"])


def stay_awake():
    """Keeps the computer from sleeping on its own while Happy runs; the screen still sleeps, and closing the lid still does."""
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def trash(path):
    """Sends a file to the Recycle Bin; the bin keeps where it came from, so that is what is returned."""
    from ctypes import wintypes

    class Operation(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", ctypes.c_uint), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    # FO_DELETE WITH FOF_ALLOWUNDO, NO CONFIRMATION AND NO PROGRESS WINDOW.
    operation = Operation(None, 3, str(path) + "\0", None, 0x40 | 0x10 | 0x400 | 0x4, False, None, None)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation)) != 0:
        raise Failed("the Recycle Bin refused it")
    return str(path)


def untrash(held, original):
    found = powershell(
        "$bin = (New-Object -ComObject Shell.Application).NameSpace(10); "
        f"$item = $bin.Items() | Where-Object {{ (Join-Path $bin.GetDetailsOf($_, 1) $_.Name) -eq '{original}' }} | Select-Object -First 1; "
        "if ($item) { $item.InvokeVerb('undelete'); 'ok' }")
    if found != "ok":
        raise Failed("it is no longer in the Recycle Bin; it may have been emptied")


STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Happy.vbs"


def start_at_login(on, command, folder):
    """A script in the Startup folder that starts Happy with no console window when the person logs in."""
    if not on:
        STARTUP.unlink(missing_ok=True)
        return
    # UTF-8 MODE, AS cli.main GIVES EVERY OTHER START, SINCE WINDOWS WOULD READ HAPPY'S FILES AS CP1252.
    windowless = [command[0].replace("python.exe", "pythonw.exe"), "-X", "utf8"] + command[1:] \
        if command[0].lower().endswith("python.exe") else command
    line = " ".join(f'""{part}""' for part in windowless)
    script = f'Set shell = CreateObject("WScript.Shell")\nshell.CurrentDirectory = "{folder}"\nshell.Run "{line}", 0\n'
    if STARTUP.exists() and STARTUP.read_text() == script:
        return
    STARTUP.parent.mkdir(parents=True, exist_ok=True)
    STARTUP.write_text(script)
