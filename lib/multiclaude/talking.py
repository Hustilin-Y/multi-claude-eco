"""Whether a person is in the middle of a conversation with their assistant, so a scheduled job's
message waits for a pause rather than landing between a question and its answer. The router marks
each message a person sends (desk.deliver), and tg each one their live assistant sends them; a
job's tg waits until the chat has been quiet for PAUSE, LONGEST_WAIT at most, then sends. A file per
chat in state/talking/, its modification time the last moment they talked."""
import time

from multiclaude import paths

LIVE, JOB, SCRIPT = "live", "job", "script"  # who sends: the person's assistant, a scheduled job, a script
PAUSE = 3 * 60          # seconds without a message either way that make a pause
LONGEST_WAIT = 15 * 60  # a job's message goes anyway once it has waited this long
CHECK_EVERY = 10        # seconds between looks while waiting


def speaker(environ):
    """Who sends, from tg's environment: a scheduled job (ASSISTANT_JOB, which `assistant job`
    sets), the live assistant (ASSISTANT_USER), else a script or an alert (`assistant notify`)."""
    if environ.get("ASSISTANT_JOB"):
        return JOB
    return LIVE if environ.get("ASSISTANT_USER") else SCRIPT


def cant_wait(environ):
    """A job run with `assistant job --now`, all of whose messages go at once."""
    return environ.get("ASSISTANT_JOB") == "now"


def mark(chat):
    """The person in chat and their assistant are talking now. Never fails: a mark lost only lets
    a job's message in sooner."""
    path = paths.TALKING / str(chat)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError:
        pass


def quiet_for(chat, now):
    """Seconds since they last talked in chat; infinity if they never did here."""
    try:
        return now - (paths.TALKING / str(chat)).stat().st_mtime
    except OSError:
        return float("inf")


def wait_for_pause(chat, clock=time.time, sleep=time.sleep):
    """Block until chat has been quiet for PAUSE, or LONGEST_WAIT has passed; the seconds waited."""
    started = clock()
    while True:
        now = clock()
        waited, quiet = now - started, quiet_for(chat, now)
        if quiet >= PAUSE or waited >= LONGEST_WAIT:
            return waited
        sleep(min(CHECK_EVERY, PAUSE - quiet, LONGEST_WAIT - waited))
