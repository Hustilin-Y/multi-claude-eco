"""The messages waiting to be typed into a person's assistant, kept in state/queue/<name>.json, so a restart
of the router (a deploy, a crash) loses none: {"chat": the person's, "messages": [...]}, each message with "at",
when it was queued, and either the Inbound it came as, which is delivered again as if it had just come, or the
header and body to type. What else waits in a queue (a /clear, a restart, the router's own notes) isn't kept."""
import dataclasses
import os

from multiclaude import jsonfile, paths, users
from multiclaude.log import log
from multiclaude.router.inbound import Inbound, Via

FOLDER = paths.STATE / "queue"


def entry(work):
    """How a work.Deliver is kept, or None for one that isn't."""
    came_as = work.sent or getattr(work, "inbound", None)
    if came_as:
        return {"at": work.queued, "inbound": dataclasses.asdict(came_as)}
    if work.msg_id or work.body:
        return {"at": work.queued, "header": work.header, "body": work.body, "msg_id": work.msg_id}
    return None


def save(name, chat, messages):
    """Keep these entries as what waits for name; whether that worked."""
    path = FOLDER / f"{name}.json"
    try:
        if not messages:
            path.unlink(missing_ok=True)
            return True
        FOLDER.mkdir(parents=True, exist_ok=True)
        os.chmod(FOLDER, 0o700)  # people's messages
        jsonfile.write_json(path, {"chat": chat, "messages": messages})
        return True
    except (OSError, TypeError, ValueError) as e:
        log(f"{name}: can't keep the messages waiting for it: {e}")
        return False


def load(name, chat):
    """The entries kept for name, [] when there are none or they were for another chat."""
    kept = jsonfile.read_json(FOLDER / f"{name}.json", {})
    if not isinstance(kept, dict) or kept.get("chat") != chat or not isinstance(kept.get("messages"), list):
        return []
    return [m for m in kept["messages"] if isinstance(m, dict) and isinstance(m.get("at"), (int, float))]


def inbound(kept):
    """The Inbound an entry's "inbound" was."""
    via = kept.get("via")
    return Inbound(**{**kept, "via": Via(**via) if via else None})


def not_taken(chat, times):
    """What a person hears about messages of theirs, sent at these times, that came too late to be typed in."""
    first, last = (users.local_date_time(chat, when) for when in (min(times), max(times)))
    if len(times) == 1:
        return f"⚠️ I was off for a while, and your message from {first} didn't reach me. Send it again if it still matters."
    when = f"from {first}" if first == last else f"sent between {first} and {last}"
    return f"⚠️ I was off for a while, and {len(times)} messages {when} didn't reach me. Send them again if they still matter."
