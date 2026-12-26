"""WhatsApp, shipped with Happy: the bridge that holds the linked phone, and the MCP server beside it."""

import atexit
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from happy import paths

log = logging.getLogger("happy.whatsapp")

PORT = int(os.environ.get("WHATSAPP_BRIDGE_PORT") or 3001)
BASE = f"http://127.0.0.1:{PORT}/default"
SERVER = paths.REPO / "whatsapp_server"
DATA = paths.HOME / "whatsapp"
ENVS = paths.HOME / "envs"
ENV = ENVS / "whatsapp"
# THE ENVIRONMENT IN USE WHEN IT IS NOT THE SHIPPED ONE: ITS NAME, AND THE requirements.txt IT STANDS IN FOR.
NEWER = ENVS / "whatsapp-newer.json"
# THE PROBLEM THE BRIDGE REPORTS WHEN WHATSAPP NO LONGER ACCEPTS ITS neonize.
OUTDATED = "outdated"
LOOK_EVERY, TRY_AGAIN = 60, 6 * 3600
# A RELEASE OUT FOR LESS THAN THIS IS LEFT ALONE, SO A BAD ONE HAS TIME TO BE FOUND AND WITHDRAWN.
SETTLED = timedelta(days=1)
CONNECTS_WITHIN = 90
bridge = None
starting = threading.RLock()


def python_in(env):
    exe = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    return str(exe) if exe.exists() else None


def newer():
    """The environment update() made, while it stands in for this Happy's own requirements; else None."""
    try:
        kept = json.loads(NEWER.read_text(encoding="utf-8"))
        env = ENVS / Path(kept["env"]).name
        return env if kept["for"] == wanted() and python_in(env) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def python():
    return python_in(newer() or ENV)


def wanted():
    return hashlib.sha1((SERVER / "requirements.txt").read_bytes()).hexdigest()[:12]


def installed():
    if newer():
        return True
    marker = ENV / ".happy-requirements"
    return python_in(ENV) is not None and marker.exists() and marker.read_text() == wanted()


def install(progress=lambda text: None):
    """Gives the WhatsApp server its own Python, since it needs other library versions than Happy."""
    with starting:
        return install_shipped(progress)


def find_uv():
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if Path(uv).exists():
        return uv
    log.warning("uv is missing, so WhatsApp cannot be installed")
    return None


def install_shipped(progress):
    if not (bridge and bridge.poll() is None):
        tidy()
    if installed():
        return True
    uv = find_uv()
    if not uv:
        return False
    progress("Installing WhatsApp")
    if not python_in(ENV):
        subprocess.run([uv, "venv", "-q", "--python", "3.12", str(ENV)], check=True, capture_output=True)
    subprocess.run([uv, "pip", "install", "-q", "-r", str(SERVER / "requirements.txt")], check=True,
                   capture_output=True, env={**os.environ, "VIRTUAL_ENV": str(ENV)})
    (ENV / ".happy-requirements").write_text(wanted())
    return True


def adopt(cfg):
    """Moves a phone already linked by the standalone whatsapp-mcp into Happy, once, so it needs no new scan."""
    if (DATA / "default" / "session.db").exists():
        return False
    named = cfg.get("whatsapp.path") or ""
    for folder in ([Path(named).expanduser()] if named else []) + [paths.REPO.parent / "whatsapp-mcp"]:
        old = folder / "data" / "whatsapp"
        if (old / "default" / "session.db").exists() and not old.is_symlink():
            DATA.parent.mkdir(parents=True, exist_ok=True)
            if DATA.exists() and not any(DATA.iterdir()):
                DATA.rmdir()
            shutil.move(str(old), str(DATA))
            old.symlink_to(DATA, target_is_directory=True)
            for kept in ("facts.pkl", "pending.pkl"):
                if (folder / "data" / kept).exists() and not (DATA / kept).exists():
                    shutil.copy2(folder / "data" / kept, DATA / kept)
            log.info("moved the linked WhatsApp from %s", old)
            return True
    return False


def key():
    """The bridge's key, made once and kept with Happy's other secrets, so nothing else on the computer or a web page can use the bridge."""
    from happy import config
    from whatsapp_server import key as bridge_key

    held = config.secrets().get(bridge_key.NAME)
    if not held:
        held = secrets.token_urlsafe(32)
        config.save_secret(bridge_key.NAME, held)
    return held


def headers():
    return {"X-Bridge-Key": key()}


def environment():
    # THE PATH TO THE SECRETS, NEVER THE KEY ITSELF: THIS ENVIRONMENT IS HANDED TO CLAUDE CODE ON A COMMAND LINE ANYONE CAN LIST.
    key()
    return {"HAPPY_WHATSAPP": str(DATA), "HAPPY_SECRETS": str(paths.SECRETS), "PYTHONPATH": str(paths.REPO)}


def listening():
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", PORT)) == 0


def running_bridge():
    """The bridge answering on the port: {"pid", "version"}, or None when it is one too old to say."""
    try:
        reply = httpx.get(f"http://127.0.0.1:{PORT}/about", headers=headers(), timeout=3)
        return reply.json() if reply.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def leftover_bridges(about):
    """The processes of a bridge left behind: by the pid it gave, or, from a bridge too old to give one, by its command."""
    if about and about.get("pid"):
        return [int(about["pid"])]
    return [pid for pid, command in processes() if "whatsapp_server.bridge" in command and pid != os.getpid()]


def processes():
    """(pid, command line) for this account's processes, from the system's own list."""
    try:
        if sys.platform == "win32":
            script = ("Get-CimInstance Win32_Process -Filter \"CommandLine like '%whatsapp_server.bridge%'\" | "
                      "ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }")
            out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                                 timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        else:
            out = subprocess.run(["ps", "-xo", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit():
            found.append((int(pid), command))
    return found


def stop_leftover(about):
    """Stops a bridge another Happy started, so the one about to start runs this version's code. It writes its sessions
    out when told to stop, so the linked phone stays linked."""
    import signal

    pids = leftover_bridges(about)
    log.info("stopping a WhatsApp bridge left running by %s (pid %s)",
             f"Happy {about['version']}" if about and about.get("version") else "an older Happy", ", ".join(map(str, pids)) or "?")
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(40):
        if not listening():
            return True
        time.sleep(0.25)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
        except OSError:
            pass
    time.sleep(0.5)
    return not listening()


def start_bridge():
    """Starts the bridge, reusing one already answering only when this Happy's version started it. The settings and the
    start of Happy both ask for it, so one asks at a time and the second finds it answering."""
    with starting:
        return start_one()


def start_one():
    global bridge
    from happy.updates import current

    if listening():
        about = running_bridge()
        if about and about.get("version") == current():
            return True
        if not stop_leftover(about):
            log.warning("a WhatsApp bridge left running would not stop; using it as it is")
            return True
    if not python():
        return False
    log_file = open(paths.HOME / "whatsapp-bridge.log", "a")
    # WHO STARTED IT AND WHICH VERSION: IT GOES DOWN WITH THIS HAPPY, AND A LATER ONE CAN TELL IT IS NOT HIS.
    started_by = {"HAPPY_PARENT": str(os.getpid()), "HAPPY_VERSION": current()}
    bridge = subprocess.Popen([python(), "-m", "whatsapp_server.bridge"], cwd=str(paths.REPO),
                              env={**os.environ, **environment(), **started_by}, stdout=log_file, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    atexit.register(stop_bridge)
    for _ in range(60):
        if listening():
            return True
        if bridge.poll() is not None:
            return listening()
        time.sleep(0.5)
    return listening()


def stop_bridge():
    if bridge and bridge.poll() is None:
        bridge.terminate()
        try:
            bridge.wait(5)
        except subprocess.TimeoutExpired:
            bridge.kill()


def requirements(since, loose):
    """What to install for a neonize newer than `since`: the rest as shipped, or, loosely, up to its next major version."""
    lines = []
    for line in (SERVER / "requirements.txt").read_text().split():
        name, _, version = line.partition("==")
        if name == "neonize":
            lines.append(f"neonize>{since}")
        else:
            lines.append(f"{name}>={version},<{int(version.split('.')[0]) + 1}" if loose else line)
    return lines


def version_in(env):
    found = [re.match(r"neonize-(.+)\.dist-info$", each.name) for each in env.glob("**/site-packages/neonize-*.dist-info")]
    return found[0].group(1) if found and found[0] else ""


def fetch(env, lines):
    """Makes an environment with these requirements, from ready-built packages only; False when there is none to be had."""
    uv = find_uv()
    if not uv:
        return False
    shutil.rmtree(env, ignore_errors=True)
    settled = (datetime.now(timezone.utc) - SETTLED).strftime("%Y-%m-%dT%H:%M:%SZ")
    quiet = {"capture_output": True, "text": True, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    try:
        subprocess.run([uv, "venv", "-q", "--python", "3.12", str(env)], check=True, timeout=300, **quiet)
        subprocess.run([uv, "pip", "install", "-q", "--only-binary", ":all:", "--exclude-newer", settled, *lines], check=True,
                       timeout=900, env={**os.environ, "VIRTUAL_ENV": str(env)}, **quiet)
        return True
    except (OSError, subprocess.SubprocessError) as error:
        log.info("no newer neonize could be installed: %s", (getattr(error, "stderr", "") or str(error)).strip()[:300])
        return False


def accepted(env):
    """Whether WhatsApp accepts this environment's neonize and the bridge works with it, asked with a client that has no account."""
    try:
        ran = subprocess.run([python_in(env), "-m", "whatsapp_server.accepted"], cwd=str(paths.REPO), capture_output=True,
                             env={**os.environ, **environment()}, stdin=subprocess.DEVNULL, timeout=90,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return ran.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def tidy():
    """Removes the environments update() made that are not in use. Done before anything runs from them."""
    using = newer()
    for env in ENVS.glob("whatsapp-newer-*"):
        if env != using:
            shutil.rmtree(env, ignore_errors=True)


def session_files(folder):
    return [folder / f"session.db{end}" for end in ("", "-wal", "-shm")]


def copy_session(come_from, to):
    """Puts one folder's session in the other's place, while no bridge has it open."""
    to.mkdir(parents=True, exist_ok=True)
    for old, new in zip(session_files(come_from), session_files(to)):
        new.unlink(missing_ok=True)
        if old.exists():
            shutil.copy2(old, new)


def connects(linked, rest=time.sleep):
    """Whether the bridge just started gets on: a linked phone has to connect; with none, answering is all there is to do."""
    if not linked:
        return True
    for _ in range(CONNECTS_WITHIN):
        state = status() or {}
        if state.get("connected"):
            return True
        if state.get("problem") == OUTDATED:
            return False
        rest(1)
    return False


def switch(env, linked):
    """Runs the bridge from this environment. When the phone does not connect with it, the session and the environment
    before it are put back as they were."""
    before = NEWER.read_text(encoding="utf-8") if NEWER.exists() else None
    kept = DATA / "before-update"
    with starting:
        about = running_bridge()
        stop_bridge()
        if listening() and not stop_leftover(about):
            return False
        copy_session(DATA / "default", kept)
        NEWER.write_text(json.dumps({"env": env.name, "for": wanted()}), encoding="utf-8")
        good = start_bridge() and connects(linked)
        if not good:
            stop_bridge()
            copy_session(kept, DATA / "default")
            if before is None:
                NEWER.unlink(missing_ok=True)
            else:
                NEWER.write_text(before, encoding="utf-8")
            start_bridge()
        shutil.rmtree(kept, ignore_errors=True)
    return good


def update(linked):
    """Moves the bridge to a newer neonize that WhatsApp accepts, and returns its version, or "" when there is none yet.
    The running bridge is left alone until one has been found."""
    since = version_in(newer() or ENV)
    if not since:
        return ""
    for loose in (False, True):
        env = ENVS / f"whatsapp-newer-{int(time.time())}{'-loose' if loose else ''}"
        if fetch(env, requirements(since, loose)) and accepted(env) and switch(env, linked):
            found = version_in(env)
            log.info("WhatsApp runs on neonize %s now; it no longer accepted %s", found, since)
            return found
        shutil.rmtree(env, ignore_errors=True)
    return ""


def update_to_link():
    """For when no pairing code comes: WhatsApp gives no reason to a client with no account, so whether it accepts the
    version in use is asked first, and only a refused one is replaced."""
    if accepted(newer() or ENV):
        return ""
    return update(linked=False)


def keep_accepted(tell, rest=time.sleep):
    """Watches for WhatsApp no longer accepting the bridge, and updates it. The person is told when it is back, or, once,
    that no version works yet."""
    said = False
    while True:
        rest(LOOK_EVERY)
        state = status() or {}
        if state.get("problem") != OUTDATED:
            said = said and not state.get("connected")
            continue
        try:
            done = update(state.get("linked"))
        except Exception:
            log.exception("the WhatsApp bridge could not be updated")
            done = ""
            start_bridge()
        if done:
            said = False
            if state.get("linked"):
                tell("WhatsApp stopped accepting the version I was using, so I updated it. It is connected again.")
            continue
        if not said and state.get("linked"):
            said = True
            tell("WhatsApp no longer accepts the version I use, and there is no newer one that works yet. New messages won't "
                 "reach me until there is. I'll keep looking and tell you when it is back.")
        rest(TRY_AGAIN)


def status():
    """{'linked', 'connected', 'name', 'phone'} from the running bridge, or None when it is not up."""
    try:
        data = httpx.get(f"{BASE}/status", headers=headers(), timeout=3).json()
    except (httpx.HTTPError, ValueError):
        return None
    return {"linked": bool(data.get("authenticated")), "connected": bool(data.get("connected")),
            "name": data.get("name") or "", "phone": data.get("phone") or "", "problem": data.get("problem") or ""}


def end_own_group(cfg, rest=time.sleep):
    """Deletes the WhatsApp group Happy made for himself, once WhatsApp is connected, and forgets it: he is reached in his app."""
    from happy.config import Config

    group, tries = cfg.get("whatsapp.own_chat_id"), 0
    while group:
        if (status() or {}).get("connected"):
            try:
                done = httpx.post(f"{BASE}/delete-group", json={"group": group}, headers=headers(), timeout=60).json()
            except (httpx.HTTPError, ValueError) as error:
                done = {"error": type(error).__name__}
            if done.get("success") or done.get("shared"):
                log.info("Happy's own WhatsApp group: %s", "left as it is, with other people in it" if done.get("shared") else "deleted")
                fresh = Config()
                for each in (fresh, cfg):
                    each.set("whatsapp.own_chat_id", "")
                fresh.save()
                return
            tries += 1
            log.warning("could not delete Happy's own WhatsApp group: %s", done.get("error"))
        rest(min(30 * 2 ** tries, 3600))


def sync():
    """How far the phone has got sending its history: {'complete', 'percent', 'text'}, or None when the bridge is not up."""
    try:
        data = httpx.get(f"{BASE}/sync-status", headers=headers(), timeout=3).json()
    except (httpx.HTTPError, ValueError):
        return None
    # A BRIDGE OLDER THAN 1.3.4 HAS NO history_complete, SO IT CANNOT SAY.
    if "history_complete" not in data:
        return None
    return {"complete": bool(data["history_complete"]), "percent": int(data.get("percent") or 0), "text": data.get("message") or ""}


def qr_code():
    """The QR to scan as PNG bytes, 'linked' once a phone is linked, or None while it is still coming."""
    try:
        httpx.post(f"{BASE}/start", headers=headers(), timeout=5)
        data = httpx.get(f"{BASE}/qr", headers=headers(), timeout=5).json()
    except (httpx.HTTPError, ValueError):
        return None
    if data.get("status") == "connected":
        return "linked"
    image = data.get("qr") or ""
    return base64.b64decode(image.split(",", 1)[1]) if image.startswith("data:image") else None


def unlink():
    """Logs the phone out and forgets its session, so linking again needs a new scan."""
    try:
        return bool(httpx.post(f"{BASE}/disconnect", headers=headers(), timeout=15).json().get("success"))
    except (httpx.HTTPError, ValueError):
        return False


def received(since):
    """What other people wrote in any chat since a moment, or None when the bridge cannot say."""
    try:
        found = httpx.get(f"{BASE}/received", params={"since": since}, headers=headers(), timeout=10).raise_for_status().json()
    except (httpx.HTTPError, ValueError):
        return None
    return found if isinstance(found, list) else None


def spec():
    """How to launch the WhatsApp MCP server, or None until it is installed."""
    if not installed():
        return None
    return {"command": python(), "args": ["-m", "whatsapp_server.server"], "cwd": str(paths.REPO), "env": environment()}
