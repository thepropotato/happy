"""The settings view's other half: what is true right now, and the changes it asks for, done off the screen's thread."""

import asyncio
import base64
import json
import logging
import os
import subprocess
import sys
import threading
import time
from functools import cache
from pathlib import Path

from happy import paths, uninstall
from happy import persona
from happy import usage
from happy.agent.prompt import owner
from happy.config import SMILE_SIZES, Config, SPEECH_SPEEDS, save_secret, speech_speed
from happy.speech import models

log = logging.getLogger("happy.settings")

KEYS = [("right_option", "Right Option"), ("right_command", "Right Command"), ("right_ctrl", "Right Control"),
        ("right_shift", "Right Shift"), ("fn", "Fn")] if sys.platform == "darwin" else \
       [("right_ctrl", "Right Ctrl"), ("right_alt", "Right Alt"), ("right_shift", "Right Shift")]
PANES = {
    "microphone": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "disk": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
    "folders": "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders",
}
# THE FOLDERS macOS GUARDS THAT HAPPY READS: FINDING FILES, AND THE PROJECTS A CODING HAND-OFF LOOKS THROUGH.
FOLDERS = ("Desktop", "Documents", "Downloads")
# WHAT HAPPY ANSWERED FOR, SINCE macOS NEVER SAYS WHETHER A FOLDER IS ALLOWED WITHOUT ASKING, OR AN APP THAT IS CLOSED.
ALLOWED = paths.HOME / "allowed.json"
CHROME = "/Applications/Google Chrome.app"
CHROME_ID = "com.google.Chrome"
AUTOMATION_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
SERVICE_CHECK = 20
SPONSOR = "https://github.com/sponsors/thepropotato"
# services.connectors GIVES `claude mcp list` THE SAME 45 SECONDS.
CONNECTOR_CHECK = 45
SERVICES_FRESH = 300
SERVICES_SEEN = paths.HOME / "services.json"


class Settings:
    def __init__(self, emit, first=False, tint=lambda colour: None, changed=lambda what: None):
        self.emit = emit
        self.tint = tint
        self.changed = changed
        self.first = first
        self.notice = ""
        self.felt = False
        self.speech = {"ready": not models.missing(), "progress": None, "text": "", "failed": False}
        self.brains = []
        self.check = None
        self.looked = False
        # WHETHER EACH MODEL ON THIS COMPUTER WILL KEEP UP, BY ITS PLACE AMONG THE BRAINS.
        self.fits = {}
        self.auto = ""
        self.updates = None
        self.leave = lambda: None
        # WHETHER A MENU BAR OR TRAY ICON IS THERE TO BRING THE SMILE BACK; THE FACE SAYS ONCE IT IS UP.
        self.smile_can_hide = lambda: True
        self.whatsapp = {"state": "busy", "text": "Getting WhatsApp ready…"}
        self.services = remembered_services()
        self.qr_polling = False
        self.sync_watching = False
        # WHILE A PHONE IS BEING PAIRED: ITS QR CODE, AND WHEN THE PAIRING STARTED.
        self.pairing = None
        self.checking = False
        self.checked_at = 0.0

    def start(self):
        """Checks what is cheap now; the services are only started when the settings are first opened."""
        for work in (self.prepare_speech, self.find_brains, self.prepare_whatsapp):
            threading.Thread(target=work, daemon=True).start()


    def check_services_later(self):
        if not self.checking:
            self.checking = True
            self.send()
            threading.Thread(target=self.check_services, daemon=True).start()

    def refresh_services(self):
        """Checks the services again when what is shown is old, keeping it on screen meanwhile."""
        if self.services is None or time.monotonic() - self.checked_at > SERVICES_FRESH:
            self.check_services_later()

    def send(self, **extra):
        self.emit({"is": "settings", **self.snapshot(), **extra})

    def snapshot(self):
        cfg = Config()
        return {
            "first": self.first,
            "notice": self.notice,
            "speech": self.speech,
            "model": self.model_state(cfg),
            "brain_kind": cfg.get("brain.kind"),
            "updates": {**self.updates.state, "auto": cfg.get("auto_update") is not False} if self.updates else None,
            "name": cfg.get("name") or "Happy",
            "call_me": cfg.get("call_me") or "",
            "persona": persona.read(),
            "owner": owner(),
            "colour": cfg.get("colour") or "#658761",
            "smile": {"show": cfg.get("face.show") is not False or not self.smile_can_hide(),
                      "size": cfg.get("face.size") if cfg.get("face.size") in SMILE_SIZES else "medium",
                      "sizes": list(SMILE_SIZES), "can_hide": self.smile_can_hide(),
                      "home": "menu bar" if sys.platform == "darwin" else "system tray"},
            "wake": bool(cfg.get("wake_word")),
            "login": cfg.get("start_at_login") is not False,
            "share": cfg.get("share_usage") is True,
            "shared": usage.last(),
            "felt": self.felt,
            "key": cfg.get("push_to_talk"),
            "voice": cfg.get("voice") or "alba",
            "speech_speed": cfg.get("speech_speed"),
            "speech_speeds": SPEECH_SPEEDS,
            "voices": voices(),
            "microphone": cfg.get("input.device") or "",
            "speaker": cfg.get("output.device") or "",
            "microphones": sound_devices("input"),
            "speakers": sound_devices("output"),
            "keys": KEYS,
            "whatsapp": self.whatsapp,
            "voice_replies": cfg.get("whatsapp.voice_replies") is not False,
            "notify": {"phones": len(cfg.get("notify.phones") or []), "qr": (self.pairing or {}).get("qr")},
            "services": self.services,
            "services_checking": self.checking,
            "permissions": self.permissions(),
            "uninstall": uninstall.available(),
        }

    def model_state(self, cfg):
        from happy.agent import health

        options = [{"id": str(i), "label": label, "fit": self.fits.get(i)} for i, (_, label, _) in enumerate(self.brains)]
        chosen = ""
        kind, model, url = cfg.get("brain.kind"), cfg.get("brain.model"), cfg.get("brain.base_url")
        for i, (found, _, settings) in enumerate(self.brains):
            if kind == "claude" and found == "claude" or kind == "openai" and settings.get("model") == model and settings.get("base_url") == url:
                chosen = str(i)
        if not chosen and kind == "openai" and url:
            chosen = "key"
        if kind == "none":
            chosen = "none"
        # NOTHING IS PICKED FOR THE PERSON: THE FIRST TIME, THEY CHOOSE, AND ONLY "auto" FROM AN OLDER HAPPY IS RESOLVED.
        if not chosen and kind == "auto" and not self.first:
            chosen = self.auto
        check = self.check or (health.latest.shown() if health.latest else None)
        return {"options": options, "chosen": chosen, "custom": {"base_url": url or "", "model": model or ""},
                "check": check, "looked": bool(self.brains) or self.looked}

    def prepare_speech(self):
        sizes = {"stt": 482_000_000, "vad": 2_300_000}
        done = {name: 0 for name in models.missing()}

        def progress(name, got, whole):
            done[name] = got
            total = sum(sizes[n] for n in done) or 1
            self.speech = {"ready": False, "failed": False, "progress": 0.9 * sum(done.values()) / total,
                           "text": f"Downloading the speech models ({sum(done.values()) // 1_000_000} MB)"}
            self.send()

        try:
            models.ensure(progress=progress)
            self.speech = {"ready": False, "failed": False, "progress": 0.95, "text": "Getting the voice ready"}
            self.send()
            from happy.speech.speaker import Speaker

            cfg = Config()
            Speaker(cfg.get("voice") or "alba", speed=cfg.get("speech_speed")).warm()
            self.speech = {"ready": True, "failed": False, "progress": None, "text": ""}
        except Exception as error:
            self.speech = {"ready": False, "failed": True, "progress": None,
                           "text": f"Could not get the speech models: {error}. Nothing is lost; trying again picks up from here."}
        self.send()

    def find_brains(self):
        from happy.agent import choose

        try:
            self.brains = choose.options()
        except Exception:
            self.brains = []
        # WHAT "auto", KEPT FROM AN OLDER HAPPY, MEANS ON THIS COMPUTER: CLAUDE WHEN SIGNED IN, ELSE THE FIRST OTHER BRAIN.
        try:
            self.auto = "0" if choose.claude_ready() else next((str(i) for i, (found, _, _) in enumerate(self.brains)
                                                                 if found != "claude"), "")
        except Exception:
            self.auto = ""
        self.looked = True
        self.send()
        from happy.agent import fit

        self.fits = {i: fit.look(settings["base_url"], settings["model"]) for i, (_, _, settings) in enumerate(self.brains)
                     if settings.get("local")}
        if self.fits:
            self.send()

    def prepare_whatsapp(self):
        from happy.integrations import whatsapp

        try:
            whatsapp.adopt(Config())
            whatsapp.install(lambda text: None)
            if not whatsapp.start_bridge():
                self.whatsapp = {"state": "failed", "text": "WhatsApp would not start; the log is in ~/.happy/whatsapp-bridge.log."}
            else:
                self.whatsapp = linked(whatsapp.status() or {})
        except Exception as error:
            self.whatsapp = {"state": "failed", "text": f"WhatsApp could not be set up: {error}"}
        self.send()
        self.later(self.refresh_whatsapp)

    def check_services(self):
        """Every MCP server within SERVICE_CHECK, shown at once; the claude.ai connectors follow within CONNECTOR_CHECK."""
        from happy.integrations import discovered, services
        from happy.integrations.mcp import Hub

        async def check():
            hub = Hub()
            found = discovered.everything()
            for name, (spec, source) in found.items():
                if not spec.get("codex_only"):
                    hub.add(name, spec, source)
            mine = services.removable()

            async def one(name, source):
                server = hub.get(name)
                ok = await server.connect(timeout=12)
                state = "connected" if ok else "needs sign-in" if server.error == "needs sign-in" else "failing"
                return {"name": name, "source": source, "state": state, "removable": name in mine,
                        "detail": f"{len(server.tools)} tools" if ok else (server.error or "did not answer")[:90]}

            jobs = {name: asyncio.create_task(one(name, source)) for name, (spec, source) in found.items()
                    if not spec.get("codex_only")}
            listing = asyncio.create_task(asyncio.to_thread(services.connectors))
            if jobs:
                await asyncio.wait(jobs.values(), timeout=SERVICE_CHECK - 4)
            rows = []
            for name, job in jobs.items():
                if job.done() and not job.exception():
                    rows.append(job.result())
                else:
                    job.cancel()
                    rows.append({"name": name, "source": found[name][1], "state": "failing", "detail": "did not answer in time",
                                 "removable": name in mine})
            for name, (spec, source) in found.items():
                if spec.get("codex_only"):
                    rows.append({"name": name, "source": source, "state": "only works inside Codex",
                                 "detail": "", "removable": name in mine})
            try:
                await asyncio.wait_for(hub.close(), 3)
            except (asyncio.TimeoutError, Exception):
                pass
            # THE CONNECTORS LIST WAITS ON EVERY SERVER'S HEALTH, SO UNTIL IT COMES BACK THE LAST ONES SEEN STAND IN.
            earlier = [row for row in (self.services or remembered_services() or []) if row.get("source") == "claude.ai"]
            if not listing.done():
                self.services = earlier + rows
                self.send()
            try:
                listed = await listing
            except Exception:
                listed = None
            if listed is None:
                log.warning("the claude.ai connectors could not be listed; keeping the last ones seen")
                return earlier + rows
            # A CONNECTOR ON THE CLAUDE ACCOUNT REACHES HAPPY THROUGH CLAUDE CODE, WHICHEVER MODEL IS THINKING.
            return [{"name": name, "source": "claude.ai", "removable": False,
                     "state": "connected" if connected else "sign in on claude.ai",
                     "detail": "through Claude" if connected else ""} for name, connected in listed.items()] + rows

        try:
            self.services = asyncio.run(asyncio.wait_for(check(), SERVICE_CHECK + CONNECTOR_CHECK))
            remember_services(self.services)
        except Exception as error:
            self.services = self.services or []
            self.notice = f"Could not check the services: {error}"
        self.checking = False
        self.checked_at = time.monotonic()
        self.send()

    def later(self, work):
        threading.Thread(target=work, daemon=True).start()

    def order(self, order):
        """One change asked for by the settings view."""
        kind = order.get("do")
        cfg = Config()
        if kind == "settings":
            # THE SERVICES TAKE SECONDS TO CHECK, SO THEY START THE MOMENT THE SETTINGS OPEN, NOT WHEN THEIR CARD DOES.
            self.later(self.refresh_whatsapp)
            self.send()
            self.refresh_services()
        elif kind == "services":
            self.refresh_services()
        elif kind == "feedback" and order.get("rating") in ("up", "down"):
            # ASKED FOR BY THE PERSON THEMSELVES, SO IT GOES EVEN WITH SHARING OFF.
            usage.event(cfg, "feedback", asked=True, rating=order["rating"], installed_days=usage.installed_days())
            self.felt = True
            cfg.set("rated", True)
            cfg.save()
            self.send()
        elif kind == "feedback_no":
            cfg.set("rated", True)
            cfg.save()
        elif kind == "set":
            key, value = order.get("key"), order.get("value")
            if key == "name":
                value = (value or "").strip().title() or "Happy"
            if key == "call_me":
                value = (value or "").strip()
            if key == "face.size" and value not in SMILE_SIZES or key == "face.show" and not isinstance(value, bool):
                return
            if key == "speech_speed":
                try:
                    value = speech_speed(value)
                except (TypeError, ValueError):
                    self.notice = "Speech speed must be a finite number."
                    self.send()
                    return
            cfg.set(key, value)
            cfg.save()
            # WHICH SETTING CHANGED, AND ITS VALUE ONLY WHEN IT IS A SWITCH OR ONE OF A FIXED FEW: NEVER A NAME OR WORDS.
            fixed = isinstance(value, bool) or key in ("voice", "face.size", "push_to_talk", "speech_speed")
            usage.event(cfg, "setting_changed", setting=key if key in usage.SETTINGS else "other", value=value if fixed else None)
            if key == "colour":
                self.tint(value)
            if key == "start_at_login":
                from happy import paths
                from happy.system import native
                from happy.updates import login_command

                native.start_at_login(bool(value), login_command(), paths.REPO)
            self.changed(key)
            self.send()
        elif kind == "persona":
            text = order.get("text", "")
            if len(text.strip()) > persona.TYPED:
                self.notice = "Learning the way of talking from what you pasted…"
                self.send()

                def learn():
                    persona.adopt(text)
                    self.notice = ""
                    self.send()

                self.later(learn)
            else:
                persona.write(text)
                self.send()
        elif kind == "model":
            self.choose_model(order, cfg)
        elif kind == "update_check" and self.updates:
            self.updates.check_now()
        elif kind == "model_check":
            self.later(self.check_brain)
        elif kind == "model_fix":
            self.later(lambda: self.fix_brain(order.get("action") or {}))
        elif kind == "speech_retry":
            self.later(self.prepare_speech)
        elif kind == "whatsapp_link":
            self.later(self.poll_qr)
        elif kind == "whatsapp_unlink":
            self.later(self.unlink_whatsapp)
        elif kind == "notify_pair":
            self.later(self.pair_phone)
        elif kind == "notify_cancel":
            self.pairing = None
            self.send()
        elif kind == "notify_off":
            from happy.integrations import push

            push.forget(cfg)
            self.pairing = None
            self.send()
        elif kind == "service_add":
            self.later(lambda: self.service_change(*self.add_service(order.get("text", ""))))
        elif kind == "service_remove":
            from happy.integrations import services

            self.later(lambda: self.service_change(*services.remove(order.get("name", ""))))
        elif kind == "service_signin":
            self.later(lambda: self.sign_in(order.get("name", "")))
        elif kind == "allow":
            self.allow(order.get("what", ""))
        elif kind == "uninstall" and uninstall.available():
            self.later(lambda: self.uninstall(bool(order.get("everything"))))
        elif kind == "support":
            import webbrowser

            webbrowser.open(SPONSOR)

    def uninstall(self, everything):
        """Takes Happy off this Mac and quits him; his files go once he has quit."""
        trouble = uninstall.uninstall(everything)
        if trouble:
            self.notice = f"Happy was uninstalled, but {trouble}."
            self.send()
            time.sleep(4)
        self.leave()

    def choose_model(self, order, cfg):
        if order.get("id") == "none":
            cfg.set("brain.kind", "none")
        elif order.get("id") == "key":
            url = (order.get("base_url") or "").strip().rstrip("/").removesuffix("/chat/completions")
            if not url or not (order.get("model") or "").strip():
                self.notice = "A service needs its API URL and a model name."
                return self.send()
            cfg.set("brain.kind", "openai")
            cfg.set("brain.base_url", url)
            cfg.set("brain.model", order["model"].strip())
            if (order.get("api_key") or "").strip():
                save_secret("api_key", order["api_key"].strip())
        else:
            found, _, settings = self.brains[int(order.get("id", 0))]
            if found == "claude":
                from happy.agent.health import claude_model

                # A MODEL LEFT FROM ANOTHER KIND OF BRAIN IS NOT ONE CLAUDE KNOWS, SO IT IS NOT CARRIED OVER.
                cfg.set("brain.kind", "claude")
                cfg.set("brain.model", claude_model(cfg.get("brain.model")))
            else:
                cfg.set("brain.kind", "openai")
                cfg.set("brain.base_url", settings["base_url"])
                cfg.set("brain.model", settings["model"])
                if settings.get("key"):
                    save_secret("api_key", settings["key"])
        cfg.save()
        self.changed("brain")
        self.notice = ""
        self.send()
        self.later(self.check_brain)

    def check_brain(self):
        """Asks the chosen brain one tiny question, so a missing login, key or credit shows here, not mid-request."""
        from happy.agent import health

        cfg = Config()
        kind = cfg.get("brain.kind")
        if kind not in ("claude", "openai"):
            self.check = None
            return self.send()
        self.check = health.Verdict("checking", "Checking that it answers…").shown()
        self.send()
        try:
            if kind == "claude":
                verdict = health.check_claude(cfg.get("brain.model"))
            else:
                from happy.config import secrets

                url = cfg.get("brain.base_url") or ""
                verdict = health.check_service(url, cfg.get("brain.model"), secrets().get("api_key") or "",
                                               local="localhost" in url or "127.0.0.1" in url)
        except Exception as error:
            log.exception("could not check the model")
            verdict = health.Verdict("failed", f"Couldn't check the model: {error}")
        health.latest = None if verdict.ok else verdict
        self.check = verdict.shown()
        self.send()

    def fix_brain(self, action):
        """The one button under a problem: install or sign in to Claude Code here, or open the page that fixes it."""
        from happy.agent import health

        what = action.get("do")
        if what == "open" and str(action.get("url", "")).startswith("https://"):
            import webbrowser

            webbrowser.open(action["url"])
            return
        if what == "claude_install":
            self.check = health.Verdict("checking", "Installing Claude Code. This takes a minute…").shown()
            self.send()
            if not health.install_claude():
                self.check = health.Verdict("not_installed", "Claude Code couldn't be installed. Check the internet connection and try again.",
                                            {"label": "Try again", "do": "claude_install"}).shown()
                return self.send()
        elif what == "claude_login":
            self.check = health.Verdict("checking", "Finish signing in to Claude in your browser. Happy carries on by itself after.").shown()
            self.send()
            if not health.login_claude():
                self.check = health.Verdict("signed_out", "The sign-in didn't finish. Try again when you're ready.",
                                            {"label": "Sign in to Claude", "do": "claude_login"}).shown()
                return self.send()
        self.check_brain()
        if self.check and self.check.get("state") == "ready":
            self.changed("brain")

    def add_service(self, text):
        from happy.integrations import services

        ok, message, _ = services.add(text)
        return ok, message

    def service_change(self, ok, message):
        self.notice = message
        self.checking = True
        self.send()
        self.check_services()
        if ok:
            self.changed("services")

    def sign_in(self, name):
        from happy.integrations import discovered, services
        from happy.integrations.mcp import Hub

        if Config().get("brain.kind") == "claude":
            self.notice = services.sign_in_with_claude(name)
            return self.send()
        self.notice = f"Signing in to {name} in your browser…"
        self.send()

        async def go():
            hub = Hub()
            spec, source = discovered.everything()[name]
            hub.add(name, spec, source)
            ok = await hub.get(name).sign_in()
            await hub.close()
            return ok

        try:
            ok = asyncio.run(go())
        except Exception:
            ok = False
        self.service_change(ok, f"Signed in to {name}." if ok else f"Could not sign in to {name}.")

    def refresh_whatsapp(self):
        from happy.integrations import whatsapp

        if self.whatsapp.get("state") not in ("linked", "unlinked"):
            return
        state = whatsapp.status()
        if state is None:
            return
        now = linked(state, whatsapp.sync() if state.get("connected") else None)
        if now != self.whatsapp:
            self.whatsapp = now
            self.send()
        if "progress" in now:
            self.later(self.watch_sync)

    def watch_sync(self):
        """Keeps the WhatsApp row's bar moving while the phone sends its history, which on a new link takes minutes."""
        if self.sync_watching:
            return
        self.sync_watching = True
        try:
            while "progress" in self.whatsapp:
                time.sleep(3)
                from happy.integrations import whatsapp

                state = whatsapp.status()
                if state is None:
                    continue
                now = linked(state, whatsapp.sync() if state.get("connected") else None)
                if now != self.whatsapp:
                    self.whatsapp = now
                    self.send()
        finally:
            self.sync_watching = False

    def unlink_whatsapp(self):
        from happy.integrations import whatsapp

        self.whatsapp = {"state": "busy", "text": "Unlinking…"}
        self.send()
        if whatsapp.unlink():
            self.whatsapp = {"state": "unlinked", "text": "Unlinked. Link it again like WhatsApp Web."}
        else:
            self.whatsapp = linked(whatsapp.status() or {})
            self.notice = "WhatsApp would not unlink; the log is in ~/.happy/whatsapp-bridge.log."
        self.send()

    def pair_phone(self):
        """Shows the code the phone scans, then waits for the phone to send its subscription over WhatsApp."""
        from happy.integrations import push

        if self.pairing:
            return
        link = None
        # JUST AFTER LINKING, WHATSAPP TAKES A MOMENT TO SAY WHICH NUMBER IT IS.
        for _ in range(15):
            link = push.page_link(Config())
            if link:
                break
            time.sleep(2)
        if not link:
            self.notice = "Link WhatsApp first."
            self.send()
            return
        pairing = self.pairing = {"qr": push.qr_image(link), "since": time.time() - 5}
        self.send()
        # TEN MINUTES IS TIME ENOUGH TO ADD THE PAGE TO A HOME SCREEN AND ALLOW NOTIFICATIONS.
        while self.pairing is pairing and time.time() - pairing["since"] < 600:
            time.sleep(3)
            cfg = Config()
            new = push.pair(cfg, pairing["since"])
            if new:
                self.pairing = None
                told = push.tell(cfg, cfg.get("name") or "Happy", "This phone will now hear from me when I answer you on WhatsApp.")
                usage.event(cfg, "phone_paired", first_time=not new["again"], via="settings", test_arrived=bool(told),
                            service=push.service(new["endpoint"]))
                self.notice = "Your phone is set up." if told else "Your phone is paired, but the test notification did not arrive."
                self.send()
                if told:
                    self.confirm_in_group()
                return
            # HAPPY'S OWN WATCH OVER "MESSAGE YOURSELF" MAY HAVE TAKEN IT FIRST, AND TESTED IT ALREADY.
            if any(p.get("added", 0) > pairing["since"] for p in push.phones(cfg)):
                self.pairing = None
                self.notice = "Your phone is set up."
                self.send()
                return
        if self.pairing is pairing:
            self.pairing = None
            self.send()

    def confirm_in_group(self):
        """Says in Happy's group that the phone is set up, where the person talks to him."""
        from happy.integrations.own_chat import Chat

        try:
            chat = Chat(Config())
            if chat.find():
                chat.send("Your phone is set up. I'll notify you there whenever I answer you here.")
        except Exception as error:
            log.warning("could not confirm the phone in the group: %s", error)

    def poll_qr(self):
        """Shows WhatsApp's code in the panel until the phone has scanned it."""
        import time

        from happy.integrations import whatsapp

        if self.qr_polling:
            return
        self.qr_polling = True
        try:
            for _ in range(150):
                code = whatsapp.qr_code()
                if code == "linked":
                    self.whatsapp = linked(whatsapp.status() or {})
                    self.emit({"is": "qr", "linked": True})
                    self.send()
                    # A NEW LINK IS WHEN THE PHONE SENDS ITS WHOLE HISTORY, SO THE BAR IS SHOWN FROM THE START.
                    self.later(self.refresh_whatsapp)
                    # THE NEXT THING TO SEE AFTER LINKING: ANSWERS ON WHATSAPP ARE ONLY USEFUL IF THE PHONE HEARS ABOUT THEM.
                    self.later(self.pair_phone)
                    return
                if code:
                    self.emit({"is": "qr", "image": "data:image/png;base64," + base64.b64encode(code).decode()})
                time.sleep(2)
        finally:
            self.qr_polling = False

    def permissions(self):
        if sys.platform != "darwin":
            return []
        listed = [{"key": key, "title": title, "why": why, "granted": granted(key)} for key, title, why in (
            ("microphone", "Microphone", "To hear you."),
            ("accessibility", "Accessibility", "For the talk key, typing and clicking."),
            ("screen", "Screen Recording", "To look at the screen when you ask."))]
        from happy.system import macos, web_controls

        # ASKED HERE, ONCE, SO NO PROMPT STOPS A REQUEST HALFWAY: HANDS-FREE, NOBODY MAY BE THERE TO CLICK IT.
        listed.append({"key": "folders", "title": "Your folders", "granted": folders_allowed(),
                       "why": "To find and open your files, and the projects a coding hand-off works in: Desktop, Documents "
                              "and Downloads. Full Disk Access covers them all."})
        controlled = controllable()
        denied = [name for name, (_, state) in controlled.items() if state == "denied"]
        listed.append({"key": "automation", "title": "Control other apps", "granted": not any(
                           state != "granted" for _, state in controlled.values()),
                       "why": f"To work {', '.join(controlled)} for you: tabs, the coding agent's window, dark mode." + (
                           f" Turned off for {', '.join(denied)}: turn them on under Happy in Automation." if denied else "")})
        if web_controls.binary() and Path(CHROME).exists():
            # ONLY CHROME CAN TURN THIS ON: THE BUTTON OPENS ITS SWITCH, AND ITS OWN PROMPT FOLLOWS ON FIRST USE. CHROME KEEPS
            # THE ADDRESS IN ITS OWN FOLDER, WHICH MACOS PROTECTS, SO HAPPY ALSO NEEDS FULL DISK ACCESS TO READ IT.
            state = web_controls.debugging()[0]
            why = {"off": "Optional. To click and type inside web pages in Chrome. Opens Chrome's remote debugging page: "
                          "tick “Allow remote debugging”, then allow Chrome's prompt the first time Happy connects.",
                   "blocked": "Chrome's switch is on, but macOS keeps Chrome's files from Happy. Turn on Happy under "
                              "Full Disk Access (add it with + if it isn't listed), then quit and reopen Happy.",
                   "on": "Happy can click and type inside web pages in Chrome."}[state]
            listed.append({"key": "chrome" if state != "blocked" else "disk", "title": "Chrome pages", "optional": True,
                           "granted": state == "on", "why": why, "action": "Open Chrome" if state == "off" else "Allow"})
        return listed

    def ask_control(self):
        """Shows macOS's "allow Happy to control …" prompt for every app Happy works, one after another, opening each
        quietly if it is closed, since only a running app can be asked about, and closing again what it opened.
        Once refused, macOS never asks again, so its switch in System Settings is opened instead."""
        from AppKit import NSRunningApplication

        from happy.system import macos

        refused = False
        for name, (bundle, state) in controllable().items():
            opened = False
            if state == "not running":
                subprocess.run(["open", "-g", "-j", "-b", bundle], capture_output=True)
                opened = True
                for _ in range(20):
                    time.sleep(0.5)
                    state = macos.may_control(bundle)
                    if state != "not running":
                        break
            if state == "unasked":
                state = macos.may_control(bundle, ask=True)
            remember_allowed(bundle, state)
            refused = refused or state == "denied"
            if opened and bundle != "com.apple.systemevents":
                for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle):
                    app.terminate()
            self.send()
        if refused:
            subprocess.Popen(["open", AUTOMATION_PANE])
        self.send()

    def ask_folders(self):
        """Opens each guarded folder once, which is what makes macOS ask; each prompt waits for its answer before the next."""
        if full_disk():
            return self.send()
        refused = False
        for name in FOLDERS:
            try:
                with os.scandir(Path.home() / name) as inside:
                    next(inside, None)
                remember_allowed(name, "granted")
            except PermissionError:
                remember_allowed(name, "denied")
                refused = True
            except OSError:
                pass
            self.send()
        if refused:
            subprocess.Popen(["open", PANES["folders"]])
        self.send()

    def allow_everything(self):
        """Everything still missing, in one sitting: first the prompts that wait for an answer, then the ones that
        send the person to System Settings, so nothing is asked over the top of something else."""
        missing = {each["key"] for each in self.permissions() if not each["granted"] and not each.get("optional")}
        if "microphone" in missing:
            done = threading.Event()
            from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

            if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 0:
                AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, lambda ok: done.set())
                done.wait(300)
        if "folders" in missing:
            self.ask_folders()
        if "automation" in missing:
            self.ask_control()
        for key in ("screen", "accessibility"):
            if key in missing:
                self.allow(key)
                time.sleep(1.5)
        self.send()

    def allow(self, what):
        if what == "disk":
            # READING THE FILE ONCE PUTS HAPPY IN THE FULL DISK ACCESS LIST, SO THERE IS A SWITCH TO TURN ON.
            from happy.system import web_controls

            web_controls.debugging()
        if what in ("automation", "chrome_control"):
            threading.Thread(target=self.ask_control, name="app control", daemon=True).start()
            return
        if what == "folders":
            threading.Thread(target=self.ask_folders, name="folders", daemon=True).start()
            return
        if what == "all":
            threading.Thread(target=self.allow_everything, name="allow everything", daemon=True).start()
            return
        if what == "microphone":
            from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

            if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 0:
                AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, lambda ok: self.send())
                return
        elif what == "accessibility":
            from ApplicationServices import AXIsProcessTrustedWithOptions

            AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True})
        elif what == "screen":
            from Quartz import CGRequestScreenCaptureAccess

            CGRequestScreenCaptureAccess()
        elif what == "chrome":
            from happy.system import Failed, web_controls

            try:
                web_controls.open_inspect()
            except Failed as error:
                self.notice = f"Chrome would not open its remote debugging page: {error}"
            self.send()
        if what in PANES:
            subprocess.Popen(["open", PANES[what]])


def linked(state, synced=None):
    """What the WhatsApp row says, from the bridge's status and, while the phone is still sending its history, how far it has got."""
    if not state.get("linked"):
        return {"state": "unlinked", "text": "Optional. Link it like WhatsApp Web."}
    who = state.get("name") or state.get("phone") or "your phone"
    shown = {"state": "linked", "text": f"Linked as {who}" if state.get("connected") else f"Linked as {who}, connecting…"}
    if synced and not synced["complete"]:
        shown.update(progress=synced["percent"] / 100,
                     syncing=f"{synced['text']} Until it finishes, Happy can miss messages, even recent ones.")
    return shown


def remembered_services():
    """The last check's rows, shown at once while a new check runs; None before there has ever been one."""
    try:
        return json.loads(SERVICES_SEEN.read_text())
    except (OSError, ValueError):
        return None


def remember_services(rows):
    try:
        SERVICES_SEEN.write_text(json.dumps(rows))
    except OSError:
        pass


def sound_devices(kind):
    """The microphones or speakers connected right now, by name."""
    try:
        if sys.platform == "darwin":
            from happy.system import macos

            return macos.sound_devices("inpt" if kind == "input" else "outp")
        import sounddevice as sd

        names = [d["name"] for d in sd.query_devices() if d[f"max_{kind}_channels"] > 0]
        return list(dict.fromkeys(names))
    except Exception:
        return []


@cache
def voices():
    try:
        from pocket_tts.utils.utils import _ORIGINS_OF_PREDEFINED_VOICES

        return sorted(_ORIGINS_OF_PREDEFINED_VOICES)
    except Exception:
        return ["alba"]


def remembered():
    try:
        return json.loads(ALLOWED.read_text())
    except (OSError, ValueError):
        return {}


def remember_allowed(what, state):
    if state not in ("granted", "denied"):
        return
    try:
        ALLOWED.write_text(json.dumps({**remembered(), what: state}))
    except OSError:
        pass


def full_disk():
    """Whether Happy has Full Disk Access, read off a file only it unlocks; asking this never shows a prompt."""
    try:
        with open(Path.home() / "Library/Application Support/com.apple.TCC/TCC.db", "rb") as held:
            held.read(16)
        return True
    except OSError:
        return False


def folders_allowed():
    # A FOLDER IS NEVER OPENED HERE TO FIND OUT: THAT IS EXACTLY WHAT PUTS UP THE PROMPT.
    kept = remembered()
    return full_disk() or all(kept.get(name) == "granted" for name in FOLDERS)


def controllable():
    """The apps Happy works by AppleScript that are on this Mac: name -> (bundle id, "granted", "denied", "unasked")."""
    from happy.system import macos
    from happy.tools import browser

    apps = {"Terminal": "com.apple.Terminal", "System Events": "com.apple.systemevents"}
    for name, bundle in browser.IDS.items():
        if Path(f"/Applications/{name}.app").exists() or name == "Safari":
            apps[name] = bundle
    kept, out = remembered(), {}
    for name, bundle in apps.items():
        try:
            state = macos.may_control(bundle)
        except Exception:
            state = "unasked"
        if state in ("granted", "denied") and kept.get(bundle) != state:
            remember_allowed(bundle, state)
        # A CLOSED APP CANNOT BE ASKED ABOUT, SO WHAT IT WAS LAST ANSWERED STANDS FOR IT.
        out[name] = (bundle, kept.get(bundle, "not running") if state == "not running" else state)
    return out


def granted(key):
    try:
        if key == "chrome":
            from happy.system import web_controls

            return web_controls.allowed()
        if key == "microphone":
            from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

            return AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 3
        if key == "accessibility":
            from ApplicationServices import AXIsProcessTrusted

            return bool(AXIsProcessTrusted())
        from Quartz import CGPreflightScreenCaptureAccess

        return bool(CGPreflightScreenCaptureAccess())
    except Exception:
        return False
