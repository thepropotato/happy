"""Whether WhatsApp accepts the neonize installed beside this: exits 0 once a client with no account is offered a pairing code.

The bridge and the MCP server are imported first, so a neonize they cannot work with fails here too. No linked phone is involved."""

import os
import sys
import tempfile
import threading

WAIT = 40


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ["HAPPY_WHATSAPP"] = folder
        from whatsapp_server import bridge, server  # noqa: F401

        client = bridge.NewClient(os.path.join(folder, "nobody.db"), props=bridge.LINKED_AS)
        offered = threading.Event()
        client.qr(lambda c, code: offered.set())
        threading.Thread(target=client.connect, daemon=True).start()
        accepted = offered.wait(WAIT)
    print("accepted" if accepted else "not accepted", flush=True)
    sys.stdout.flush()
    # NEONIZE'S WORKER IS NOT A DAEMON THREAD, SO sys.exit WOULD WAIT FOR IT.
    os._exit(0 if accepted else 1)


if __name__ == "__main__":
    main()
