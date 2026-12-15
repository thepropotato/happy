"""Says whether a model on this computer will keep up, before anyone waits minutes for it to answer.

Worked out from the model's size and this computer's memory and graphics, so it is an estimate; once the model has
answered here a few times, how long those answers took is what counts.
"""

import functools
import logging
import os
import re
import subprocess
import sys

import httpx

log = logging.getLogger("happy.fit")

GOOD, SLOW, BAD = "good", "wait", "bad"
# WHAT EACH IS CALLED NEXT TO THE MODEL'S NAME IN THE LIST.
SHORT = {GOOD: "should run smoothly", SLOW: "may be slow", BAD: "too heavy for this computer"}
GB = 1e9
# THE MEMORY A MODEL NEEDS BESIDES ITS WEIGHTS AND ITS CONTEXT.
OVERHEAD = 0.7 * GB
# BYTES A SECOND FROM MEMORY, WHICH IS WHAT LIMITS A MODEL'S SPEED: EVERY WORD READS THE WHOLE MODEL ONCE.
CPU_SPEED = 45 * GB
CARD_SPEED = 250 * GB
APPLE_SPEED = (("ultra", 800 * GB), ("max", 400 * GB), ("pro", 200 * GB), ("", 100 * GB))
# HOW MUCH OF THAT IS REACHED, AND THE WORD PIECES A SECOND THAT FEEL QUICK, OR ONLY BEARABLE.
REACHED = 0.7
QUICK, BEARABLE = 25, 8
# SECONDS AN ANSWER TAKES, AND HOW MANY ANSWERS IT TAKES TO KNOW.
FINE, LONG = 20, 45
ENOUGH = 3


def memory():
    """This computer's memory in bytes, or 0 when it cannot be read."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in ("total", "free", "page", "page_free", "virtual", "virtual_free", "extended")]

            status = Status(length=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.total
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except Exception:
        return 0


def card_memory():
    """The biggest graphics card's own memory in bytes, 0 when there is none."""
    found = [0]
    if sys.platform == "win32":
        import winreg

        # EVERY MAKER'S DRIVER WRITES ITS CARD'S MEMORY HERE; THE OLDER WINDOWS FIGURE STOPS AT 4 GB.
        root = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        for number in range(12):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{root}\{number:04d}") as key:
                    found.append(int(winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]))
            except (OSError, TypeError, ValueError):
                continue
    elif sys.platform != "darwin":
        try:
            said = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=5).stdout
            found += [int(line) * 1024 * 1024 for line in said.split()]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return max(found)


@functools.cache
def computer():
    """{"memory", "fast", "fast_speed"}: all its memory, how much of it a model runs quickly in, and how quickly."""
    whole = memory()
    if sys.platform == "darwin":
        chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.lower()
        if "apple" not in chip:
            return {"memory": whole, "fast": 0, "fast_speed": CPU_SPEED}
        # A MAC'S GRAPHICS SHARE ITS MEMORY, AND MACOS LETS THEM HAVE ONLY SO MUCH OF IT.
        return {"memory": whole, "fast": whole * (0.67 if whole <= 36 * 1024 ** 3 else 0.75),
                "fast_speed": next(speed for word, speed in APPLE_SPEED if word in chip)}
    return {"memory": whole, "fast": card_memory(), "fast_speed": CARD_SPEED}


def weigh(size, facts, window):
    """(bytes needed in memory, bytes read for each word) of a model, from its file size and what Ollama says of it."""
    family = facts.get("general.architecture", "")
    get = lambda name: facts.get(f"{family}.{name}") or 0
    heads = get("attention.head_count_kv") or get("attention.head_count")
    heads = max(heads) if isinstance(heads, list) else heads
    each = (get("attention.key_length") + get("attention.value_length")) or (
        2 * get("embedding_length") / get("attention.head_count") if get("attention.head_count") and
        not isinstance(get("attention.head_count"), list) else 0)
    # THE CONTEXT, TWO BYTES A NUMBER; A MODEL THAT DOES NOT SAY IS TAKEN TO NEED A FIFTH OF ITS OWN SIZE.
    context = get("block_count") * heads * each * 2 * min(window, get("context_length") or window) or size * 0.2
    # A MIXTURE OF EXPERTS READS ONLY THE FEW IT USES FOR EACH WORD.
    share = max(0.12, get("expert_used_count") / get("expert_count")) if get("expert_count") else 1
    return size + context + OVERHEAD, size * share


def judge(need, active, machine):
    """(level, why) for a model that needs this much memory and reads this much for each word."""
    whole, fast = machine["memory"], machine["fast"]
    gigabytes = f"{need / GB:.0f} GB"
    has = f"{whole / 1024 ** 3:.0f} GB"
    # A CARD'S OWN MEMORY COMES ON TOP OF THE COMPUTER'S; A MAC'S IS PART OF IT.
    room = whole * 0.85 + (0 if sys.platform == "darwin" else fast)
    if need > room:
        short = f"more than the {has} this computer has" if need > whole else f"nearly all of this computer's {has}"
        return BAD, f"It needs about {gigabytes} of memory, {short}, so answers could take minutes."
    share = min(1, fast / need)
    speed = REACHED / (active * share / machine["fast_speed"] + active * (1 - share) / CPU_SPEED)
    if share < 0.5:
        # WITHOUT GRAPHICS TO RUN ON, READING THE REQUEST ALONE TAKES LONGER THAN ANSWERING IT.
        why = "This computer has no graphics card with room for it, so it runs on the processor"
        if speed < QUICK:
            return BAD, f"{why}. Answers could take minutes."
        return SLOW, f"{why}. Expect to wait for answers."
    if speed < BEARABLE:
        return BAD, "It's big for this computer, so answers could take minutes."
    if share < 1:
        return SLOW, f"It needs about {gigabytes} of memory, a little more than this computer's graphics can use, so expect some waiting."
    if speed < QUICK:
        return SLOW, "It fits, but it's big for this computer, so expect some waiting."
    return GOOD, f"It needs about {gigabytes} of memory, which this computer has to spare."


def measured(seconds):
    """(level, why) from how long this model's last answers took here, or None before there are enough of them."""
    if len(seconds) < ENOUGH:
        return None
    usual = sorted(seconds)[len(seconds) // 2]
    took = f"{usual:.0f} seconds" if usual < 90 else f"{usual / 60:.0f} minutes"
    return (GOOD if usual <= FINE else SLOW if usual <= LONG else BAD), f"Its last answers here usually took about {took}."


def from_name(name):
    """(file size, facts) guessed from a name like "qwen3-30b-a3b", for a server that does not say; None without a size in it."""
    found = re.search(r"(?<![a-z\d.])(\d+(?:\.\d+)?)b(?![a-z])", name.lower())
    if not found:
        return None
    billions = float(found.group(1))
    few = re.search(r"-a(\d+(?:\.\d+)?)b", name.lower())
    facts = {"general.architecture": "x", "x.expert_count": billions, "x.expert_used_count": float(few.group(1))} if few else {}
    return billions * 0.6 * GB, facts


def look(base_url, model):
    """{"level", "short", "why"} for a model served on this computer, or None when nothing can be said."""
    from happy import history
    from happy.agent.openai_compatible import WINDOW

    try:
        known = measured(history.took(model))
        if not known:
            size, facts = 0, {}
            if ":11434" in base_url:
                native = base_url.rstrip("/").removesuffix("/v1")
                listed = httpx.get(f"{native}/api/tags", timeout=3).json().get("models", [])
                size = next((each.get("size", 0) for each in listed if each.get("name") == model), 0)
                facts = httpx.post(f"{native}/api/show", json={"model": model}, timeout=5).json().get("model_info") or {}
            if not size:
                size, facts = from_name(model) or (0, {})
            machine = computer()
            if not size or not machine["memory"]:
                return None
            known = judge(*weigh(size, facts, WINDOW), machine)
    except Exception:
        log.warning("could not work out whether a model fits this computer", exc_info=True)
        return None
    level, why = known
    return {"level": level, "short": SHORT[level], "why": why}
