"""What is on screen: the smile in the corner, and the panel it opens down the right edge, both drawn from ui/web."""

import base64
import json
import logging
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget

from happy import history, paths
from happy.config import SMILE_SIZES, Config
from happy.integrations import outbox, phone, push

log = logging.getLogger("happy.ui")
# HOW OFTEN THE PERMISSIONS ARE LOOKED AT, SO A SWITCH TURNED IN SYSTEM SETTINGS SHOWS IN HAPPY AT ONCE.
PERMISSIONS_EVERY = 2.0
# HOW MANY ANSWERS SOMEONE HAS HAD BEFORE HAPPY ASKS, ONCE, HOW HE IS DOING.
RATE_AFTER = 10
WEB = Path(__file__).parent / "web"
ASSETS = Path(__file__).parent / "assets"
SMILE_SIZE = (96, 56)
SMILE_INSET = (27, 21)
CORNER = 30
GAP = 10
MOODS = {"idle": "idle", "asleep": "idle", "listening": "listening", "hearing": "hearing", "thinking": "thinking",
         "working": "thinking", "speaking": "speaking", "error": "idle", "waking": "loading", "setup": "loading",
         "done": "idle", "loading": "loading", "gone": "gone"}
KEY_NAMES = {"right_option": "right Option", "right_command": "right Command", "right_ctrl": "right Control",
             "right_shift": "right Shift", "right_alt": "right Alt", "fn": "Fn"}


def smile_size(cfg):
    """The smile's window in points, at the size chosen in the settings."""
    scale = SMILE_SIZES.get(cfg.get("face.size"), 1.0)
    return round(SMILE_SIZE[0] * scale), round(SMILE_SIZE[1] * scale)


def clear_area(screen):
    """Where the smile sits unhidden: on Windows what the taskbar leaves, wherever it is docked, even while it is
    hidden away; on the Mac the whole screen, as the Dock keeps to the middle of its edge and the corner stays clear."""
    if sys.platform == "darwin":
        return screen.geometry()
    area = screen.availableGeometry()
    if sys.platform != "win32" or screen != QGuiApplication.primaryScreen():
        return area
    try:
        from happy.system import windows

        found = windows.taskbar()
    except Exception:
        found = None
    if not found or not found[2] or area != screen.geometry():
        return area
    # A TASKBAR THAT HIDES ITSELF LEAVES THE WHOLE SCREEN FREE, YET SLIDES UP OVER ITS EDGE, SO ITS ROOM IS KEPT CLEAR.
    edge, thick, _ = found
    thick = round(thick / screen.devicePixelRatio())
    return {"bottom": area.adjusted(0, 0, 0, -thick), "top": area.adjusted(0, thick, 0, 0),
            "left": area.adjusted(thick, 0, 0, 0), "right": area.adjusted(0, 0, -thick, 0)}.get(edge, area)


def native():
    return sys.platform == "darwin" and QGuiApplication.platformName() == "cocoa"


def no_dock_icon():
    """On macOS: run as an accessory, which must happen before any window exists."""
    if native():
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory

        try:
            NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        except Exception:
            log.exception("could not hide the Dock icon")


def see_through(widget):
    """On macOS: a window with nothing of its own to draw, so only the page's rounded panel and shadow show."""
    if not native():
        return
    try:
        import objc
        from AppKit import NSColor

        window = objc.objc_object(c_void_p=int(widget.winId())).window()
        window.setOpaque_(False)
        window.setBackgroundColor_(NSColor.clearColor())
        window.setHasShadow_(False)
    except Exception:
        log.exception("could not clear the window")


def come_forward():
    """On macOS: make Happy the active app, or the first click on any of his windows only activates him."""
    if not native():
        return
    from AppKit import NSApplication

    app = NSApplication.sharedApplication()
    if hasattr(app, "activate"):
        app.activate()
    else:
        app.activateIgnoringOtherApps_(True)


def float_above_everything(widget, over=0):
    """On macOS: show on every Space, over full-screen apps; `over` lifts it that many levels above the others that float."""
    if not native():
        return
    try:
        import objc

        window = objc.objc_object(c_void_p=int(widget.winId())).window()
        window.setLevel_(25 + over)
        window.setCollectionBehavior_(1 | 16 | 64 | 256)
        window.setHidesOnDeactivate_(False)
        if widget.isVisible() and not window.isOnActiveSpace():
            window.orderOut_(None)
            window.orderFrontRegardless()
    except Exception:
        log.exception("could not float the window")


def bring_here(widget, over=0):
    """On macOS: the window, about to be shown, comes to the Space in front, and joins every other Space a moment later.
    macOS works out a window's Spaces afresh only when its behaviour changes between turns of the event loop, so the
    two steps are taken in separate turns."""
    if not native():
        return
    try:
        import objc

        window = objc.objc_object(c_void_p=int(widget.winId())).window()
        window.orderOut_(None)
        window.setLevel_(25 + over)
        window.setCollectionBehavior_(2 | 64 | 256)
        window.setHidesOnDeactivate_(False)
        QTimer.singleShot(50, lambda: float_above_everything(widget, over))
    except Exception:
        log.exception("could not bring the window to this Space")


def in_sight(widget):
    """Whether the window is shown where the person is looking: on macOS, on this Space and not covered over."""
    if not widget.isVisible() or not native():
        return widget.isVisible()
    try:
        import objc

        window = objc.objc_object(c_void_p=int(widget.winId())).window()
        return bool(window.isOnActiveSpace() and window.occlusionState() & 2)
    except Exception:
        log.exception("could not tell whether the window is in sight")
        return True


def order_front(widget):
    """On macOS: to the front of its level even while another app is active, and the one that takes the keyboard."""
    if not native():
        return
    try:
        import objc

        window = objc.objc_object(c_void_p=int(widget.winId())).window()
        window.orderFrontRegardless()
        window.makeKeyWindow()
    except Exception:
        log.exception("could not bring the window forward")


class Channel(QObject):
    """What a page and Python say to each other: an event down, an order up, one JSON line each."""

    event = Signal(str)

    def __init__(self, on_order):
        super().__init__()
        self.on_order = on_order

    @Slot(str)
    def order(self, line):
        try:
            self.on_order(json.loads(line))
        except Exception:
            log.exception("could not follow an order from the page")


class Web(QWidget):
    """A frameless window holding one page from ui/web."""

    def __init__(self, page, flags, on_order):
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.connected = False
        self.backlog = []
        self.view = QWebEngineView(self)
        self.view.setAttribute(Qt.WA_TranslucentBackground)
        self.view.setStyleSheet("background: transparent")
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.view.page().setBackgroundColor(Qt.transparent)
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        self.channel = Channel(lambda order: on_order(self, order))
        self.web_channel = QWebChannel(self.view.page())
        self.web_channel.registerObject("core", self.channel)
        self.view.page().setWebChannel(self.web_channel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.view.load(QUrl.fromLocalFile(str(WEB / page)))

    def send(self, word):
        if self.connected:
            self.channel.event.emit(json.dumps(word, default=str))
        else:
            self.backlog.append(word)

    def opened(self):
        self.connected = True
        for word in self.backlog:
            self.channel.event.emit(json.dumps(word, default=str))
        self.backlog = []


class Grip(QWidget):
    """An invisible layer over the corner smile that takes the clicks and drags."""

    def __init__(self, parent, face):
        super().__init__(parent)
        self.face = face
        self.pressed_at = None
        self.dragged = False
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed_at = event.globalPosition().toPoint()
            self.start = self.window().pos()
            self.dragged = False

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pressed_at is not None:
            if self.dragged:
                self.face.remember_place()
            else:
                self.face.toggle_panel()
        self.pressed_at = None

    def contextMenuEvent(self, event):
        # THE SMILE NEVER TAKES FOCUS, SO WITHOUT THIS THE CLICK ON A MENU ITEM IS SPENT ACTIVATING HAPPY.
        come_forward()
        self.face.open_menu(event.globalPos())

    def mouseMoveEvent(self, event):
        self.drag(event)

    def drag(self, event):
        if self.pressed_at is None:
            return
        delta = event.globalPosition().toPoint() - self.pressed_at
        if delta.manhattanLength() > 4:
            self.dragged = True
        if self.dragged:
            self.window().move(self.start + delta)


class MenuPopup(Web):
    """The menu on a right-click of the smile, drawn by the panel's own stylesheet in a small window of its own, so it looks
    like the rest of Happy rather than like Qt. The page is made once and kept.

    Not a Qt popup: Qt closes a popup shown before the app has become active, and Happy becomes active a moment after the
    right-click. This window closes itself when focus leaves it, on Escape, or on a pick."""

    ROOM = 24  # menu.css --room: SPACE ROUND THE SHEET FOR ITS SHADOW.

    def __init__(self, face):
        super().__init__("menu.html", Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint,
                         face.order)
        self.anchor = None
        self.waiting = False
        self.focused = False
        self.resize(300, 420)
        QApplication.instance().applicationStateChanged.connect(self.app_state)
        QGuiApplication.instance().focusWindowChanged.connect(self.focus_moved)

    def changeEvent(self, event):
        # A CLICK ANYWHERE ELSE TAKES FOCUS FROM IT: THAT IS THE SIGN TO GO, ONCE IT HAS HAD FOCUS AT ALL.
        if event.type() == QEvent.ActivationChange:
            if self.isActiveWindow():
                self.focused = True
            elif self.focused and self.isVisible():
                self.hide()
        super().changeEvent(event)

    def focus_moved(self, window):
        """Focus going to any other window, or to none (another app), closes the menu."""
        if self.focused and self.isVisible() and window is not self.windowHandle():
            self.hide()

    def app_state(self, state):
        if state != Qt.ApplicationActive and self.focused and self.isVisible():
            self.hide()

    def hideEvent(self, event):
        self.focused = False
        super().hideEvent(event)

    def open_at(self, point, word):
        """Fills the menu and shows it once the page has said how big it came out, so it never jumps."""
        self.anchor = point
        self.waiting = True
        self.send({"is": "menu", **word, "from": self.corner()})
        # A PAGE THAT HAS NOT ANSWERED IN A MOMENT IS SHOWN AT ITS LAST SIZE RATHER THAN NOT AT ALL.
        QTimer.singleShot(1000, lambda: self.waiting and self.appear())

    def fit(self, size):
        self.resize(int(size.get("width", 244)) + 2 * self.ROOM, int(size.get("height", 300)) + 2 * self.ROOM)
        if self.waiting:
            self.appear()

    def appear(self):
        self.waiting = False
        self.place()
        self.show()
        self.raise_()
        self.activateWindow()
        self.view.setFocus()

    def corner(self):
        """Which way the menu opens from the pointer: away from the screen's edges, as the smile sits in a corner."""
        area = QGuiApplication.screenAt(self.anchor) or QGuiApplication.primaryScreen()
        middle = area.availableGeometry().center()
        return f"{'bottom' if self.anchor.y() > middle.y() else 'top'} {'right' if self.anchor.x() > middle.x() else 'left'}"

    def place(self):
        area = (QGuiApplication.screenAt(self.anchor) or QGuiApplication.primaryScreen()).availableGeometry()
        vertical, horizontal = self.corner().split()
        x = self.anchor.x() - self.width() + self.ROOM if horizontal == "right" else self.anchor.x() - self.ROOM
        y = self.anchor.y() - self.height() + self.ROOM if vertical == "bottom" else self.anchor.y() - self.ROOM
        x = max(area.left() - self.ROOM, min(x, area.right() - self.width() + self.ROOM))
        y = max(area.top() - self.ROOM, min(y, area.bottom() - self.height() + self.ROOM))
        self.move(x, y)


class Panel(Web):
    """The conversation and the settings, down the right edge of the screen."""

    def __init__(self, face):
        super().__init__("index.html", Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool, face.order)
        self.face = face
        self.pinned = False
        self.watching = None
        QApplication.instance().applicationStateChanged.connect(self.app_state)

    def keeps_open(self):
        return self.pinned or self.face.settings_first

    def showEvent(self, event):
        super().showEvent(event)
        see_through(self)
        self.watch_outside()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.stop_watching()

    def watch_outside(self):
        """Closes the panel on a click anywhere outside it, which on macOS only another app ever sees."""
        if not native() or self.watching is not None:
            return
        from AppKit import NSEvent, NSEventMaskLeftMouseDown, NSEventMaskRightMouseDown

        def clicked(event):
            # A CLICK THAT ACTIVATES HAPPY REACHES THIS MONITOR TOO, SO WHERE IT LANDED DECIDES, NOT WHO GOT IT.
            here = QCursor.pos()
            if self.frameGeometry().contains(here) or self.face.mascot.frameGeometry().contains(here):
                return
            if self.isVisible() and not self.keeps_open():
                QTimer.singleShot(0, self.hide)

        self.watching = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown, clicked)

    def stop_watching(self):
        if self.watching is not None:
            from AppKit import NSEvent

            NSEvent.removeMonitor_(self.watching)
            self.watching = None

    def app_state(self, state):
        if state != Qt.ApplicationActive and self.isVisible() and not self.keeps_open() and not native():
            self.hide()

    def place(self):
        screen = (QGuiApplication.screenAt(self.face.mascot.geometry().center()) or QGuiApplication.primaryScreen()).availableGeometry()
        width = max(400, round(screen.width() * 0.25))
        self.setFixedSize(width, screen.height() - GAP * 2)
        self.move(screen.right() - width - GAP + 1, screen.top() + GAP)



class Face(QObject):
    """Thread-safe: every method can be called from any thread; drawing happens on the main one."""

    posted = Signal(object)
    retuned = Signal(str)
    leave = Signal()

    # WHETHER HAPPY HAS ASKED HOW HE IS DOING SINCE HE STARTED.
    rating_asked = False

    def __init__(self, app, cfg):
        super().__init__()
        no_dock_icon()
        self.app = app
        self.cfg = cfg
        self.happy = None
        self.keys = None
        self.restart = False
        self.settings = None
        self.settings_first = False
        self.menu_popup = None
        self.tray = None
        self.calls = {}
        self.level_at = 0.0
        self.mood = "loading"
        # WHAT THE PANEL IS SHOWN, HAPPY'S APP ON THEIR PHONES IS SHOWN TOO.
        # WHILE A PHONE WATCHES THE SCREEN, THE SMILE SAYS SO.
        self.phone = phone.line = phone.Line(self.from_phone, self.phones_changed,
                                             lambda on: self.posted.emit({"is": "watched", "on": on}))
        self.posted.connect(self.deliver, Qt.QueuedConnection)
        self.retuned.connect(self.retune, Qt.QueuedConnection)
        self.mascot = Web("mascot.html", Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus,
                          self.order)
        self.mascot.setAttribute(Qt.WA_ShowWithoutActivating)
        self.mascot.setFixedSize(*smile_size(cfg))
        self.grip = Grip(self.mascot, self)
        self.grip.setGeometry(0, 0, *smile_size(cfg))
        self.grip.raise_()
        self.panel = Panel(self)
        # MADE NOW, SO ITS PAGE HAS LOADED BY THE FIRST RIGHT-CLICK AND THE MENU OPENS AT ONCE.
        self.menu_popup = MenuPopup(self)
        self.tray = self.make_tray()
        self.place_mascot()
        self.clear_areas = [clear_area(screen) for screen in QGuiApplication.screens()]
        if sys.platform != "darwin":
            # WINDOWS LETS THE TASKBAR SIT ON ANY EDGE AT ANY SIZE, AND IT COVERED THE SMILE IN THE CORNER.
            self.taskbar = QTimer(self)
            self.taskbar.timeout.connect(self.watch_taskbar)
            self.taskbar.start(1500)
        self.hovering = False
        self.pointer = QTimer(self)
        self.pointer.timeout.connect(self.watch_pointer)
        self.pointer.start(70)
        if native():
            from happy.system import macos

            macos.cursor_from_background()

    def watch_pointer(self):
        """Hover, found by looking: macOS sends no enter or leave to an app that is not in front."""
        here = QCursor.pos()
        inside = (self.mascot.isVisible() and self.mascot.frameGeometry().contains(here)
                  and not (self.panel.frameGeometry().contains(here) and in_sight(self.panel)))
        if inside == self.hovering:
            if inside and native():
                from AppKit import NSCursor

                NSCursor.pointingHandCursor().set()
            return
        self.hovering = inside
        self.mascot.send({"is": "hover", "on": inside})
        if native():
            from AppKit import NSCursor

            (NSCursor.pointingHandCursor() if inside else NSCursor.arrowCursor()).set()

    # ── windows ──

    def make_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        icon = QIcon(str(ASSETS / "trayTemplate.png"))
        icon.setIsMask(sys.platform == "darwin")
        tray = QSystemTrayIcon(icon)
        tray.setToolTip("Happy")
        self.tray_menu = self.menu()
        if sys.platform == "darwin":
            # WITH A MENU SET, MACOS OPENS IT ON A LEFT CLICK TOO, SO THE MENU IS SHOWN HERE, ON A RIGHT CLICK ONLY.
            tray.activated.connect(lambda reason: self.tray_clicked(tray, reason))
        else:
            tray.setContextMenu(self.tray_menu)
            tray.activated.connect(lambda reason: reason == QSystemTrayIcon.Trigger and self.toggle_panel())
        tray.show()
        return tray

    def tray_clicked(self, tray, reason):
        """A left click opens or closes the panel; a right click, or a Control-click, opens the menu and nothing else."""
        control = QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.ControlModifier
        if reason == QSystemTrayIcon.Context or reason == QSystemTrayIcon.Trigger and control:
            spot = tray.geometry()
            self.tray_menu.popup(spot.bottomLeft() if spot.isValid() else QCursor.pos())
        elif reason == QSystemTrayIcon.Trigger:
            self.toggle_panel()

    def menu(self):
        """The menu bar icon's menu: macOS's own, as every menu bar app's is. It is filled each time it opens."""
        menu = QMenu()
        menu.aboutToShow.connect(lambda: self.fill_menu(menu))
        self.fill_menu(menu)
        return menu

    def fill_menu(self, menu):
        from happy.updates import current

        cfg = Config()
        name = cfg.get("name") or "Happy"
        wake = bool(cfg.get("wake_word"))
        menu.clear()
        menu.addAction(f"{name} {current()}").setEnabled(False)
        menu.addAction(self.status_line(cfg, name)).setEnabled(False)
        menu.addSeparator()
        menu.addAction(f"Open {name}", self.show_panel)
        menu.addAction("Settings…", self.open_settings)
        menu.addSeparator()
        listen = menu.addAction("Hands-Free", lambda: self.set_wake(not wake))
        listen.setCheckable(True)
        listen.setChecked(wake)
        # WITH THE SMILE PUT AWAY, THIS IS WHERE IT COMES BACK FROM.
        smile = menu.addAction("Show the Smile", lambda: self.set_smile(not self.smile_wanted()))
        smile.setCheckable(True)
        smile.setChecked(self.smile_wanted())
        menu.addSeparator()
        menu.addAction("Check for Updates…", self.check_updates)
        menu.addAction(f"Restart {name}", self.do_restart)
        menu.addAction(f"Quit {name}", self.app.quit)

    def menu_word(self):
        """What the smile's menu says when it opens."""
        from happy.updates import current

        cfg = Config()
        name = cfg.get("name") or "Happy"
        status, hint = self.status_parts(cfg, name)
        return {"name": name, "version": current(), "status": status, "hint": hint,
                "ready": bool(self.happy and self.happy.ready.is_set()), "wake": bool(cfg.get("wake_word")),
                "can_hide": self.can_hide()}

    def open_menu(self, point):
        self.menu_popup.open_at(point, self.menu_word())

    def menu_chose(self, choice):
        """What was picked in the smile's menu. The switch keeps the menu open and shows what was saved."""
        if choice == "wake":
            self.set_wake(not bool(Config().get("wake_word")))
            self.menu_popup.send({"is": "menu_update", **self.menu_word()})
            return
        self.menu_popup.hide()
        actions = {"open": self.show_panel, "settings": self.open_settings, "updates": self.check_updates,
                   "restart": self.do_restart, "quit": self.app.quit, "hide": lambda: self.set_smile(False)}
        if choice in actions:
            actions[choice]()

    def status_parts(self, cfg, name):
        """What Happy is doing now, and how else to reach him, as two short lines."""
        if not self.happy or not self.happy.ready.is_set():
            return "Starting…", ""
        key = KEY_NAMES.get(cfg.get("push_to_talk"))
        hold = f"Hold {key} to talk" if key and self.trusted() else ""
        if cfg.get("wake_word"):
            return f"Listening for “{name}”", hold
        return (hold, "Or type in the panel") if hold else ("Type in the panel to ask", "")

    def status_line(self, cfg, name):
        """The same, on one line, for the menu bar's own menu."""
        status, hint = self.status_parts(cfg, name)
        return f"{status} · {hint[0].lower()}{hint[1:]}" if hint else status

    def open_settings(self):
        self.show_panel()
        self.send_panel({"is": "open_settings"})

    def set_wake(self, on):
        """Hands-free, switched from the menu as from the settings."""
        cfg = Config()
        cfg.set("wake_word", on)
        cfg.save()
        self.settings_changed("wake_word")
        if self.settings:
            self.settings.send()

    def can_hide(self):
        """The smile can be put away only where the menu bar or tray icon is left to bring it back."""
        return self.tray is not None

    def smile_wanted(self):
        return Config().get("face.show") is not False or not self.can_hide()

    def set_smile(self, on):
        """The smile shown or put away, from either menu as from the settings."""
        cfg = Config()
        cfg.set("face.show", bool(on))
        cfg.save()
        self.settings_changed("face.show")
        if self.settings:
            self.settings.send()

    def fit_smile(self):
        """The smile at its chosen size, staying centred where it was so it does not jump away from where it was put."""
        wide, tall = smile_size(Config())
        if (wide, tall) == (self.mascot.width(), self.mascot.height()):
            return
        middle = self.mascot.geometry().center()
        self.mascot.setFixedSize(wide, tall)
        self.grip.setGeometry(0, 0, wide, tall)
        if Config().get("face.x") is None:
            self.place_mascot()
            return
        screen = clear_area(QGuiApplication.screenAt(middle) or QGuiApplication.primaryScreen())
        x = min(max(middle.x() - wide // 2, screen.left()), screen.right() - wide)
        y = min(max(middle.y() - tall // 2, screen.top()), screen.bottom() - tall)
        self.mascot.move(x, y)
        self.remember_place()

    def check_updates(self):
        """Checks now and opens the settings, where Updates says what was found."""
        if getattr(self, "updates", None):
            self.updates.check_now()
        self.open_settings()

    def place_mascot(self, cfg=None):
        cfg = cfg or self.cfg
        x, y = cfg.get("face.x"), cfg.get("face.y")
        whole = QGuiApplication.primaryScreen().geometry()
        if x is None or y is None or not whole.adjusted(-40, -40, 40, 40).contains(QPoint(int(x), int(y))):
            # THE SAME GAP TO THE SMILE ITSELF FROM THE RIGHT EDGE AND THE BOTTOM; THE CORNER IS CLEAR OF THE DOCK.
            area = clear_area(QGuiApplication.primaryScreen())
            wide, tall = self.mascot.width(), self.mascot.height()
            scale = wide / SMILE_SIZE[0]
            x = area.x() + area.width() - CORNER - (wide - round(SMILE_INSET[0] * scale))
            y = area.y() + area.height() - CORNER - (tall - round(SMILE_INSET[1] * scale))
        self.mascot.move(int(x), int(y))
        self.keep_clear()

    def keep_clear(self):
        """Moves the smile out from under the taskbar, by as little as it takes. Where it was put is kept, so it goes
        back there when the taskbar moves away again."""
        if sys.platform == "darwin":
            return
        frame = self.mascot.geometry()
        screen = QGuiApplication.screenAt(frame.center()) or QGuiApplication.primaryScreen()
        area = clear_area(screen)
        scale = frame.width() / SMILE_SIZE[0]
        side, low = round(SMILE_INSET[0] * scale), round(SMILE_INSET[1] * scale)
        seen = frame.adjusted(side, low, -side, -low)
        dx = max(area.left() - seen.left(), 0) or min(area.right() - seen.right(), 0)
        dy = max(area.top() - seen.top(), 0) or min(area.bottom() - seen.bottom(), 0)
        if dx or dy:
            self.mascot.move(frame.x() + dx, frame.y() + dy)

    def watch_taskbar(self):
        """The taskbar moved, grew, or was set to hide: the smile is placed again for where the screen is now clear."""
        now = [clear_area(screen) for screen in QGuiApplication.screens()]
        if now == self.clear_areas:
            return
        self.clear_areas = now
        # FROM WHERE IT WAS PUT, NOT WHERE IT WAS NUDGED TO, SO IT GOES BACK WHEN THE TASKBAR DOES.
        self.place_mascot(Config())

    def remember_place(self):
        cfg = Config()
        cfg.set("face.x", self.mascot.x())
        cfg.set("face.y", self.mascot.y())
        cfg.save()
        self.keep_clear()

    def show(self):
        if not self.smile_wanted():
            self.mascot.hide()
            return
        self.mascot.winId()
        see_through(self.mascot)
        float_above_everything(self.mascot)
        self.mascot.show()
        float_above_everything(self.mascot)
        if self.panel.isVisible():
            self.panel.raise_()

    def show_panel(self):
        self.panel.place()
        self.panel.winId()
        # THE PANEL RUNS DOWN TO THE CORNER THE SMILE SITS IN, AND COVERS IT THERE: THE SEND BUTTON IS IN THAT CORNER.
        bring_here(self.panel, over=1)
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()
        come_forward()
        # macOS MAY TURN DOWN THE REQUEST TO COME FORWARD, AS IT DOES OVER A FULL-SCREEN APP, SO THE PANEL IS ORDERED
        # FRONT WHETHER OR NOT HAPPY IS THE ACTIVE APP.
        order_front(self.panel)
        self.send_panel({"is": "shown"})

    def toggle_panel(self):
        """A click on the smile closes the panel only where it can be seen; one Happy has open out of sight is brought here."""
        if in_sight(self.panel):
            self.panel.hide()
        else:
            self.show_panel()

    # ── to the pages ──

    def emit(self, word):
        self.posted.emit(word)
        self.phone.word(word)

    def deliver(self, word):
        if word.get("to") == "panel":
            self.panel.send({k: v for k, v in word.items() if k != "to"})
            return
        self.panel.send(word)
        if word.get("is") in ("state", "level", "hush", "step", "trouble", "tint", "watched"):
            self.mascot.send(word)

    def send_panel(self, word):
        self.emit({**word, "to": "panel"})

    # ── from the pages ──

    def order(self, page, order):
        kind, value = order.get("kind"), order.get("value")
        if kind == "connected":
            page.opened()
            page.send({"is": "tint", "colour": Config().get("colour") or "#658761"})
        elif kind == "ask":
            self.asked(value or {})
        elif kind == "hide":
            self.panel.hide()
        elif kind == "show":
            self.show_panel()
        elif kind == "pin":
            self.panel.pinned = bool(value)
        elif kind == "open" and str(value).startswith(("http://", "https://")):
            webbrowser.open(value)
        elif kind == "allow" and self.settings:
            self.settings.allow(value or "accessibility")
        elif kind == "restart":
            self.do_restart()
        elif kind == "quit":
            self.app.quit()
        elif kind == "menu" and self.menu_popup:
            self.menu_chose(value)
        elif kind == "menu-size" and self.menu_popup:
            self.menu_popup.fit(value or {})

    def asked(self, order):
        kind = order.get("do")
        if kind == "hello":
            self.hello()
        elif kind == "say" and self.happy:
            self.happy.typed(order.get("text", ""))
        elif kind == "stop" and self.happy:
            self.happy.key_down()
            self.happy.key_cancel()
        elif kind == "begin":
            self.begin()
        elif kind == "restart":
            self.do_restart()
        elif self.settings:
            if kind == "settings" and self.settings.services is None:
                pass
            self.settings.order(order)

    def hello(self):
        cfg = Config()
        from happy.agent.prompt import owner

        self.send_panel({"is": "history", "messages": past()})
        if self.happy and self.happy.ready.is_set():
            self.send_panel(self.ready_word(cfg, owner()))
        if self.settings:
            self.settings.send()

    def from_phone(self, which, order):
        """What the app on a phone asks for, already known to come from one that was paired."""
        kind = order.get("do")
        if kind == "hello":
            from happy.agent.prompt import owner

            cfg = Config()
            ready = {"is": "ready", "name": (cfg.get("call_me") or "").strip() or owner(), "called": cfg.get("name") or "Happy", "key": "", "amiss": ""}
            pending = order.get("pending")
            self.phone.opened(which, past(), ready, pending if isinstance(pending, list) else [])
        elif kind == "look":
            latest = past(1)
            self.phone.send(which, {"is": "look", **self.phone.card(),
                                    "last": push.preview(outbox.plain(latest[0]["reply"] or latest[0]["message"])) if latest else ""})
        elif kind == "say" and self.happy and str(order.get("text") or "").strip():
            self.happy.wrote({"id": order["id"], "phone": which, "text": str(order["text"]).strip()})
        elif kind == "voice" and self.happy:
            self.happy.wrote({"id": order["id"], "phone": which, "sound": base64.b64decode(order.get("data") or "")})
        elif kind == "stop" and self.happy:
            self.happy.halt()

    def phones_changed(self, new=None):
        if self.settings:
            self.settings.phone_paired(new)

    def ready_word(self, cfg, name):
        return {"is": "ready", "name": (cfg.get("call_me") or "").strip() or name, "called": cfg.get("name") or "Happy", "key": KEY_NAMES.get(cfg.get("push_to_talk"), "the talk key"),
                **self.amiss()}

    def amiss(self):
        """The banner: the permission Happy still needs, or that a restart will put one just allowed to work."""
        if not self.trusted():
            return {"amiss": "Allow Accessibility so the talk key works anywhere.", "fix": "allow"}
        if self.keys is not None and not getattr(self, "keys_trusted", True):
            return {"amiss": "Accessibility is allowed. Restart Happy so the talk key can use it.", "fix": "restart"}
        return {"amiss": "", "fix": ""}

    def watch_permissions(self):
        """macOS says nothing when a switch in Privacy & Security changes, so Happy looks every two seconds and shows a
        change at once: the banner, the Privacy rows, and a microphone that was handing over silence is reopened."""
        from happy.ui.settings import granted

        seen = None
        while True:
            try:
                rows = tuple(each["granted"] for each in self.settings.permissions()) if self.settings else ()
                now = (tuple(self.amiss().items()), rows, granted("microphone"))
            except Exception:
                log.exception("could not read the permissions")
                time.sleep(PERMISSIONS_EVERY)
                continue
            if seen is not None and now != seen:
                log.info("a permission changed")
                self.send_panel({"is": "amiss", **self.amiss()})
                if self.settings:
                    self.settings.send()
                if now[2] and not seen[2] and self.happy and self.happy.listener:
                    threading.Thread(target=self.happy.reload_sound, name="microphone", daemon=True).start()
            seen = now
            time.sleep(PERMISSIONS_EVERY)

    @staticmethod
    def trusted():
        if sys.platform != "darwin":
            return True
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())

    def begin(self):
        if self.settings and not self.settings.speech.get("ready"):
            return
        cfg = Config()
        # THE FIRST START NEEDS A MODEL THE PERSON CHOSE, OR THEIR CHOICE OF NONE; NOTHING IS PICKED FOR THEM.
        check = self.settings.check if self.settings else None
        if self.settings and self.settings.first and (cfg.get("brain.kind") not in ("claude", "openai", "none") or
                                                      cfg.get("brain.kind") != "none" and (check or {}).get("state") != "ready"):
            return
        cfg.set("ready", True)
        cfg.save()
        self.cfg = cfg
        self.settings_first = False
        if self.settings:
            self.settings.first = False
            self.settings.send(started=True)
        self.start_happy()

    def settings_changed(self, what):
        self.retuned.emit(what)

    def retune(self, what):
        """A saved setting goes to work at once; the key is listened for here, on the main thread, since macOS wants it there."""
        self.cfg = Config()
        if what == "face.size":
            self.fit_smile()
        if what == "face.show":
            self.show()
        if not self.happy or what.startswith("face."):
            return
        if what == "services":
            self.happy.services_changed()
            return
        if what == "push_to_talk" and self.keys:
            from happy.ui.hotkey import PushToTalk

            self.keys.stop()
            self.keys = PushToTalk(self.cfg.get("push_to_talk"), self.happy.key_down, self.happy.key_up, self.note,
                                   self.happy.key_cancel)
            self.keys.start()
        self.happy.retune()
        if what == "speech_speed":
            self.speed(self.cfg.get("speech_speed"))
        if what in ("call_me", "push_to_talk") and self.happy.ready.is_set():
            from happy.agent.prompt import owner

            self.send_panel(self.ready_word(self.cfg, owner()))

    def do_restart(self):
        self.restart = True
        self.app.quit()

    def start_happy(self):
        from happy.app import Happy
        from happy.ui.hotkey import PushToTalk

        self.happy = Happy(self.cfg, self)
        self.happy.phone = self.phone
        self.phone.start()
        self.keys = PushToTalk(self.cfg.get("push_to_talk"), self.happy.key_down, self.happy.key_up, self.note,
                               self.happy.key_cancel)
        # THE TALK KEY LISTENS THROUGH ACCESSIBILITY AS IT WAS WHEN IT STARTED; ALLOWED LATER, IT NEEDS A RESTART.
        self.keys_trusted = self.trusted()
        self.keys.start()
        threading.Thread(target=self.watch_permissions, name="permissions", daemon=True).start()
        threading.Thread(target=self.happy.run, name="happy", daemon=True).start()

    # ── what the core reports, in the words the pages understand ──

    def speed(self, value):
        self.send_panel({"is": "speech_speed", "speech_speed": value})

    def state(self, name):
        mood = MOODS.get(name, "idle")
        if name == "idle" and self.happy and self.happy.ready.is_set() and self.mood == "loading":
            from happy.agent.prompt import owner

            self.send_panel(self.ready_word(Config(), owner()))
        self.mood = mood
        self.emit({"is": "state", "state": mood})

    def progress(self, text, fraction=None):
        self.mood = "loading"
        self.emit({"is": "state", "state": "loading"})
        self.send_panel({"is": "hint", "text": text})

    def user(self, text):
        self.emit({"is": "message", "who": "you", "text": text})

    def notice(self, text, about=None):
        """What a turn Happy starts himself is about, shown apart from what the person says: one line that opens to the rest."""
        self.emit({"is": "message", "who": "notice", "text": text, "about": about or {}})

    def reply(self, text):
        if text:
            self.emit({"is": "message", "who": "happy", "text": text})

    def reply_add(self, delta):
        self.emit({"is": "piece", "text": delta})

    def unsaid(self, sentence):
        """The answer was cut off in this sentence; from here on it was never heard."""
        self.emit({"is": "unsaid", "text": sentence})

    def announce(self, text):
        """Something Happy says unasked, like a reminder, shown as its own message."""
        self.emit({"is": "message", "who": "happy", "text": text, "unprompted": True})

    def began(self, call, tool, label, args):
        self.calls[call] = time.monotonic()
        self.emit({"is": "began", "id": call, "name": tool, "why": label, "args": args})

    def ended(self, call, tool, label, args, result, ok):
        seconds = time.monotonic() - self.calls.pop(call, time.monotonic())
        self.emit({"is": "step", "id": call, "name": tool, "why": label, "args": args, "result": result,
                   "failed": not ok, "seconds": seconds})

    def note(self, text):
        self.emit({"is": "working", "text": text})

    def trouble(self, text):
        self.emit({"is": "trouble", "text": text})

    def ready(self, text):
        """Ready: the greeting names the talk key, so this line is only for the log."""
        log.info(text)

    def done(self):
        self.emit({"is": "done"})
        self.ask_rating()

    def ask_rating(self):
        """Asks once how Happy is going, under an answer, after enough of them to say: one tap, or the cross, and never again."""
        from happy import history

        if self.rating_asked:
            return
        try:
            if Config().get("rated"):
                self.rating_asked = True
            elif history.answered() >= RATE_AFTER:
                self.rating_asked = True
                self.send_panel({"is": "rate"})
        except Exception:
            log.exception("could not ask how Happy is doing")

    def mouth(self, level):
        self.level(level)

    def ear(self, level):
        self.level(level)

    def level(self, value):
        now = time.monotonic()
        if now - self.level_at > 0.05:
            self.level_at = now
            self.emit({"is": "level", "level": round(float(value), 4)})


def past(limit=40):
    """The conversation so far, oldest first, as the panel reads it back."""
    rows = []
    for turn in reversed(history.recent(limit=limit)):
        rows.append({
            "at": turn["at"], "message": turn["request"], "unasked": bool(turn["unasked"]), "about": turn["about"],
            "reply": turn["reply"], "seconds": turn["seconds"], "unsaid": turn.get("unsaid") or "",
            "tools": [{"name": step.get("tool"), "why": step.get("label"), "args": step.get("args"),
                       "result": step.get("result"), "failed": step.get("ok") is False} for step in turn["steps"]],
        })
    return rows


def quiet_qt():
    """Sends Qt's own warnings to the log instead of the terminal."""
    from PySide6.QtCore import qInstallMessageHandler

    qt_log = logging.getLogger("happy.qt")
    qInstallMessageHandler(lambda kind, context, message: qt_log.debug("%s", message))


def launch(cfg, settings_first=False):
    """Runs Happy with its smile and panel; the first time, the panel opens on the settings."""
    import signal

    from happy.ui.settings import Settings

    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-features=TranslateUI")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Happy")
    quiet_qt()
    face = Face(app, cfg)
    first = not cfg.get("ready")
    face.settings_first = first
    face.settings = Settings(face.send_panel, first=first, tint=lambda colour: face.emit({"is": "tint", "colour": colour}),
                             changed=face.settings_changed)
    face.settings.phone = face.phone
    face.settings.start()
    # UPDATES INSTALL ONLY ONCE HAPPY IS RUNNING AND HAS BEEN QUIET; THE FIRST-RUN SETTINGS NEVER COUNT AS QUIET.
    from happy import updates

    face.leave.connect(app.quit, Qt.QueuedConnection)
    face.updates = updates.Keeper(quiet_for=lambda: face.happy.quiet_for() if face.happy else 0,
                                  quit=face.leave.emit, changed=lambda state: face.settings.send())
    face.settings.updates = face.updates
    face.settings.leave = face.leave.emit
    face.settings.smile_can_hide = face.can_hide
    face.updates.start()
    face.show()
    if first or settings_first:
        face.show_panel()
        if not first:
            face.send_panel({"is": "open_settings"})
    if not first:
        face.start_happy()
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    beat = QTimer()
    beat.timeout.connect(lambda: None)
    beat.start(300)
    code = app.exec()
    from happy.integrations import whatsapp

    # THE BRIDGE FIRST, AND EACH STEP ON ITS OWN, SO NOTHING THAT FAILS HERE LEAVES THE BRIDGE RUNNING UNDER THE NEXT
    # VERSION.
    log.info("quitting")
    for step in (whatsapp.stop_bridge, face.phone.stop, face.happy and face.happy.stop, face.keys and face.keys.stop):
        if not step:
            continue
        try:
            step()
        except Exception:
            log.exception("could not stop cleanly: %s", getattr(step, "__qualname__", step))
    if face.restart:
        os.execv(sys.executable, [sys.executable, "-m", "happy", "run"] + (["--quiet"] if "--quiet" in sys.argv else []))
    return code
