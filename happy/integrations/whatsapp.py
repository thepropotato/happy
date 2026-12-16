"""WhatsApp, shipped with Happy: the bridge that holds the linked phone, and the MCP server beside it."""

import atexit
import base64
import hashlib
import logging
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from happy import paths

log = logging.getLogger("happy.whatsapp")

PORT = int(os.environ.get("WHATSAPP_BRIDGE_PORT") or 3001)
BASE = f"http://127.0.0.1:{PORT}/default"
SERVER = paths.REPO / "whatsapp_server"
DATA = paths.HOME / "whatsapp"
ENV = paths.HOME / "envs" / "whatsapp"
bridge = None


def python():
    exe = ENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    return str(exe) if exe.exists() else None


def wanted():
    return hashlib.sha1((SERVER / "requirements.txt").read_bytes()).hexdigest()[:12]


def installed():
    marker = ENV / ".happy-requirements"
    return python() is not None and marker.exists() and marker.read_text() == wanted()


def install(progress=lambda text: None):
    """Gives the WhatsApp server its own Python, since it needs other library versions than Happy."""
    if installed():
        return True
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if not Path(uv).exists():
        log.warning("uv is missing, so WhatsApp cannot be installed")
        return False
    progress("Installing WhatsApp")
    if not python():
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
    """Starts the bridge, reusing one already answering only when this Happy's version started it."""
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
            return False
        time.sleep(0.5)
    return listening()


def stop_bridge():
    if bridge and bridge.poll() is None:
        bridge.terminate()
        try:
            bridge.wait(5)
        except subprocess.TimeoutExpired:
            bridge.kill()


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
