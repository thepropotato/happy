"""Taking Happy off a Mac, which has no uninstall list: the login item, his code and models, the app, and, if asked, his data.
Windows uninstalls him from its own apps list instead (packaging/windows/happy.iss does the same there)."""

import logging
import os
import subprocess
import sys
from pathlib import Path

from happy import paths

log = logging.getLogger("happy.uninstall")

# WHAT IS HAPPY HIMSELF: HIS CODE, HIS PYTHON, THE SPEECH MODELS AND CACHES, ABOUT 3 GB, AND OF NO USE WITHOUT HIM.
# EVERYTHING ELSE IN HIS FOLDER IS THE PERSON'S (SETTINGS, KEYS, HISTORY, MEMORY, THE LINKED WHATSAPP) AND IS KEPT UNLESS ASKED.
PROGRAM = ["app", "envs", "models", "search-chrome", "places", "bin", "happy.log", "happy.out", "happy.pid",
           "install.log", "setup-progress.log", "mcp-servers.log", "whatsapp-bridge.log", "services.json"]


def available():
    """Only an installed Happy on a Mac uninstalls himself; on Windows that is the apps list's job."""
    from happy.updates import app_bundle

    return sys.platform == "darwin" and app_bundle() is not None


def uninstall(everything=False):
    """Removes the login item and moves the app to the Trash now, and leaves a script to delete his files once he has
    quit, since he runs from the Python inside them. Returns what could not be done, or ""."""
    from happy.system import macos
    from happy.updates import app_bundle

    trouble = []
    try:
        macos.start_at_login(False, [], paths.HOME)
    except Exception as error:
        trouble.append(f"the login item could not be removed ({error})")
    bundle = app_bundle()
    if bundle is not None:
        try:
            # THE TRASH, NOT A DELETE: DRAGGED BACK OUT, IT STILL WORKS. NO FINDER SCRIPTING, SO NO PERMISSION PROMPT.
            from Foundation import NSURL, NSFileManager

            done, _, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
                NSURL.fileURLWithPath_(str(bundle)), None, None)
            if not done:
                trouble.append(f"{bundle} could not be moved to the Trash ({error})")
        except Exception as error:
            trouble.append(f"{bundle} could not be moved to the Trash ({error})")
    command = Path.home() / ".local" / "bin" / "happy"
    if command.is_symlink() and str(paths.HOME) in os.readlink(command):
        command.unlink(missing_ok=True)
    forget_later(everything)
    log.info("uninstalling%s%s", " with the person's data" if everything else "", f"; {'; '.join(trouble)}" if trouble else "")
    return "; ".join(trouble)


def forget_later(everything, pid=None):
    """A script, outside Happy, that waits for him (pid) to quit and then deletes his files."""
    home = paths.HOME
    gone = [home] if everything else [home / name for name in PROGRAM]
    script = ('while kill -0 "$1" 2>/dev/null; do sleep 0.3; done; shift; rm -rf "$@"; '
              f'rmdir "{home}" 2>/dev/null; exit 0')
    # ITS OWN SESSION, SO IT OUTLIVES HAPPY AND HIS APP, WHICH END TOGETHER.
    subprocess.Popen(["/bin/sh", "-c", script, "happy-uninstall", str(pid or os.getpid()), *map(str, gone)],
                     start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
