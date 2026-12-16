"""Whether an assistant is working, read from the entries Claude Code writes to its transcript."""
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime

from multiclaude import bot
from multiclaude.log import log
from multiclaude.router.transcript import INTERRUPTED_MARKER

STALE_AFTER = 15 * 60  # a turn that hasn't written anything this long has died (crash, interrupt)
# Claude Code starts the turn for a queued item within a second of the last one ending.
QUEUED_TURN_GRACE = 30
REPLY_RE = re.compile(r"\btg\s+send\b|\bassistant\s+notify\b")
ERROR_TEXT_MAX = 300
# Claude Code's kinds of API error that trying again unchanged won't fix: a login, billing or
# plan limit problem, or a request the API refuses.
LASTING_ERRORS = {"authentication_failed", "billing_error", "invalid_request", "rate_limit"}
# The tools that schedule something inside Claude Code (CronCreate, and /loop's own wake-ups),
# which only that claude process carries out.
SCHEDULING_TOOLS = ("CronCreate", "ScheduleWakeup")
# Calls to them from code, as Code Mode makes them inside its REPL tool (tools.CronCreate({...})).
SCHEDULING_CALL_RE = re.compile(rf"\b(?:{'|'.join(SCHEDULING_TOOLS)})\s*\(")


@dataclass
class Failure:
    """A turn that ended on an API error, after Claude Code's own retries."""
    text: str        # the first line of Claude Code's error message
    retryable: bool  # whether the same request may work later: the API couldn't be reached or failed on its side


def retryable(entry):
    """Whether an API error entry is one that may pass: no answer from the API at all (the
    network), or a failure on its side (5xx, overloaded) rather than a refusal."""
    status = entry.get("apiErrorStatus")
    return entry.get("error") not in LASTING_ERRORS and (status is None or status >= 500 or status == 408)


def interrupted(entry):
    """Whether a user entry is Claude Code's note that Escape stopped the turn."""
    content = (entry.get("message") or {}).get("content")
    blocks = content if isinstance(content, list) else [{"text": content}]
    return any(isinstance(b, dict) and str(b.get("text") or "").startswith(INTERRUPTED_MARKER) for b in blocks)


def written_at(entry):
    """When Claude Code wrote an entry (its "timestamp"); now when it doesn't say."""
    try:
        return datetime.fromisoformat(str(entry.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return time.time()


def turn_event(entry):
    """What an entry tells Turn.handle about a turn, or None. Starting up, a session's transcript is read
    back to the latest entry that tells something (Tail.recent)."""
    kind = entry.get("type")
    if kind == "queue-operation":
        return "queued"
    if kind == "assistant":
        return "reply"
    if kind == "system" and entry.get("subtype") == "turn_duration":
        return "ended"
    if kind == "user" and interrupted(entry):
        return "interrupted"
    if kind == "user" and entry.get("queueTranscriptOnly"):
        return "noted"
    return None


class Turn:
    """One session's work: busy from a queued message until the turn that handles it ends."""

    def __init__(self, name):
        self.name = name
        self.busy = False
        self.only_queued = False  # busy only with messages still in the router's queue
        self.pending = 0         # queued messages no turn has picked up yet
        self.in_turn = False     # it started working on something and hasn't finished
        self.last_write = 0.0    # when its transcript last grew
        self.last_reply = 0.0    # when it last ran `tg send` or `assistant notify`
        self.notice = None       # a problem to tell the person about; the desk sends it
        self.failed = None       # a Failure the desk hasn't dealt with yet (recovery.py)
        self.model = None        # the model of its latest reply (the model-fallback add-in reads it)
        self.stalled = False     # judged stuck, and nothing written since: a dialog may still open
        self.waits_for_queued = False  # no turn runs, yet items still count as queued (settle)
        self.scheduled = 0.0     # when it last scheduled something inside Claude Code (SCHEDULING_TOOLS)

    def end(self):
        self.busy = self.in_turn = self.only_queued = False

    def reset(self):
        """End the turn and forget the messages queued in it: claude restarted or its context was cleared."""
        self.end()
        self.pending = 0

    def expect(self, now):
        """A message is queued: show "typing…" right away, and start the stuck-turn clock
        now rather than at the last transcript write, which may be hours old."""
        if not self.busy:
            self.only_queued = True
        self.busy, self.last_write = True, now

    def delivered(self, now):
        """A message was typed in: Claude Code works on it until its turn ends."""
        self.busy, self.only_queued, self.last_write = True, False, now

    @property
    def working(self):
        """Busy with something Claude Code has. Messages still in the router's queue don't count, or
        work ahead of them that waits for an idle assistant would wait for them, and they for it."""
        return self.busy and not self.only_queued

    def handle(self, entry):
        self.stalled = False
        kind = entry.get("type")
        if kind == "assistant" or (kind == "user" and not entry.get("queueTranscriptOnly")):
            self.waits_for_queued = False
        event = turn_event(entry)
        if event == "queued":
            self.busy, self.only_queued = True, False
            self.pending = self.pending + 1 if entry.get("operation") == "enqueue" else max(0, self.pending - 1)
        elif event == "reply":
            self.handle_reply(entry)
        elif event == "interrupted" and self.pending == 0:
            self.end()  # Escape (or /stop) ends a turn without the usual turn_duration entry
        elif event == "noted" and not self.in_turn:
            self.end_unless_queued()  # a queued item Claude Code only wrote down, starting no turn
        elif event == "ended":
            self.end_unless_queued()

    def end_unless_queued(self):
        """End the turn, or with items still counted as queued, wait for the turn Claude Code starts for them."""
        if self.pending == 0:
            self.end()
        else:
            self.waits_for_queued = True

    def handle_reply(self, entry):
        content = (entry.get("message") or {}).get("content") or []
        if entry.get("isApiErrorMessage"):
            # Claude Code gave up on the API (after its own retries), which ends the turn.
            text = content if isinstance(content, str) else "".join(
                b.get("text", "") for b in content if isinstance(b, dict))
            text = (text.strip().splitlines() or [""])[0][:ERROR_TEXT_MAX]
            log(f"{self.name}: turn ended with an API error: {text}")
            if self.pending == 0:
                self.end()
            self.failed = Failure(text, retryable(entry))
            return
        self.busy = self.in_turn = True
        self.only_queued = False
        model = (entry.get("message") or {}).get("model") or ""
        if model.startswith("claude-"):  # not Claude Code's own "<synthetic>" notes
            self.model = model
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            tool_input = json.dumps(block.get("input") or {})
            if REPLY_RE.search(tool_input):
                self.last_reply = time.time()
            if block.get("name") in SCHEDULING_TOOLS or SCHEDULING_CALL_RE.search(tool_input):
                self.scheduled = written_at(entry)

    def settle(self, now):
        """End a turn whose queued items never started one: the count was off, and the turn would wait
        for the stuck check. Code Mode's poll results don't always pair an enqueue with a dequeue, and an
        item a claude process queued just before it was ended goes with it, never dequeued."""
        if self.waits_for_queued and now - self.last_write > QUEUED_TURN_GRACE:
            log(f"{self.name}: no turn started for the {self.pending} items counted as queued; idle")
            self.waits_for_queued = False
            self.reset()

    def postpone_stuck(self, now):
        """Judge it stuck no sooner than STALE_AFTER from now. While the VM is offline a turn is
        held up through no fault of its own: it may be waiting out Claude Code's retries."""
        self.last_write = max(self.last_write, now)

    def stuck(self, now, latest_subagent_write):
        """End a turn that has written nothing for STALE_AFTER, subagents included. Whether it did."""
        if not self.busy or now - self.last_write <= STALE_AFTER:
            return False
        self.last_write = max(self.last_write, latest_subagent_write())
        if now - self.last_write <= STALE_AFTER:
            return False
        log(f"{self.name}: turn looks stuck; stopping typing")
        self.end()
        self.stalled = True
        self.notice = (f"⚠️ {bot.name()} has shown no progress on your request for {STALE_AFTER // 60} minutes, "
                       "so it may be stuck. If you don't hear back soon, send `/clear` or run "
                       "`assistant status` on the VM.")
        return True
