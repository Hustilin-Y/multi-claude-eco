"""Messages a program on the machine hands a person's assistant with `assistant tell`, such as an
e-mail the person sent to their assistant's address. Each waits as a JSON file in state/told/<name>/
until the router types it in, with a header saying where it comes from; its body is pasted, as a
Telegram message's is."""
import json
import time

from multiclaude import paths
from multiclaude.log import log
from multiclaude.router import work


def take(users, now):
    """Queue each waiting message for its person's assistant, and forget it; one that can't be read,
    or is for nobody here, is dropped and logged."""
    for path in sorted(paths.TOLD.glob("*/*.json")):
        told = read(path)
        path.unlink(missing_ok=True)
        user = users.get(path.parent.name)
        if not (user and told):
            log(f"{path}: {'unreadable' if user else 'for no one here'}, dropped")
            continue
        user.queue_message(work.Deliver(now, header(told), told["body"]), now)
        log(f"{user.name}: a message from {told['from']} queued for delivery")


def read(path):
    try:
        told = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    fields_ok = all(isinstance(told.get(key), str) and told[key].strip() for key in ("from", "intro", "body"))
    return told if fields_ok and isinstance(told.get("at"), (int, float)) else None


def header(told):
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(told["at"]))
    return f"[{told['from']} · {stamp}] {told['intro']}"
