"""A person's queue: what the router still has to do in their assistant's terminal, in order.
Messages are typed even while the assistant works (Claude Code queues them); everything else
waits until it's idle."""
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass, field

from multiclaude import addons, bot, questions, telegram, users
from multiclaude.channels import TelegramChat
from multiclaude.log import log
from multiclaude.router import approvals, inbound, resume, safeguards, switching
from multiclaude.router.session import DialogOpen

DELIVER_TIMEOUT = 120  # how long work waits for a (re)starting assistant
BOX_HIDDEN_TELL = 60   # how long work waits for a hidden message box before the person hears why
POLL = 0.5
# A comment and the forward it goes with, or an album, reach the router milliseconds apart.
GATHER = 1.0
DELETE_BATCH = 100     # deleteMessages takes up to 100 ids
CLEAR_WAITS = ("🧹 I'll clear once I finish what I'm doing. Tap **Cancel** to keep everything, "
               "or send /stop to stop me and clear now.")
CANCEL = "Cancel"
RESUME_WAITS = ("⏳ I'll go back to that conversation once I finish what I'm doing. Tap **Cancel** to stay in this one, "
                "or send /stop to stop me and go back now.")
RESUME_STARTS = "▶️ Going back to that conversation now."
CLEARED = "🧹 Context cleared. Starting fresh."
RESTARTED = "🔄 Restarted with a new conversation. Starting fresh."
FORCE_RELOAD = "/reload-plugins --force"  # what Claude Code asks for when a reload changes MCP tools
MCP_CHANGES = ("reconnect", "enable", "disable")
SIGN_IN_NEEDED = "Use /mcp to authenticate."


@dataclass
class Work:
    since: float  # when it was queued, or last held back by a turn
    waits_for_idle = True
    needs_assistant = True

    def hold(self, user, now):
        """The assistant is busy; its delivery clock starts once the turn is over."""
        self.since = now

    def run(self, user, now):
        """Do it, leaving the queue when done; False to stop serving the queue for now."""
        raise NotImplementedError


@dataclass
class Deliver(Work):
    header: str = ""
    body: str = ""
    msg_id: str = ""
    sent: inbound.Inbound | None = None  # the person's own message, which goes in with those sent with it
    queued: float = 0.0  # when it was first queued, also by a router since restarted (kept_queue.py)
    waits_for_idle = False

    def __post_init__(self):
        self.queued = self.queued or self.since

    def run(self, user, now):
        """Type it in, together with the person's own messages queued right behind it, once
        GATHER has passed since the last of them, so what they sent together starts one turn."""
        batch = self.sent_with(user.queue)
        if self.sent and now - batch[-1].since < GATHER:
            return False
        header, body = ((self.header, self.body) if len(batch) == 1
                        else inbound.typed_together(user.display, [work.sent for work in batch]))
        try:
            user.type_message(header, body)
            log(f"{user.name}: delivered {header}")
        except DialogOpen:
            return False  # it waits; the worker relays the dialog
        except (subprocess.SubprocessError, OSError) as e:
            log(f"{user.name}: delivery failed: {e}")
            if now - self.since > DELIVER_TIMEOUT:
                del user.queue[:len(batch)]
                user.turn.busy = False
                user.say(f"⚠️ Your message couldn't be typed into {bot.name()}'s terminal, so it "
                         "didn't get it. Send it again in a minute; if it keeps happening, "
                         "run `assistant status` on the VM.")
            return False
        del user.queue[:len(batch)]
        user.keep_queue()  # at once: typed in, they mustn't come again after a restart
        user.turn.delivered(now)
        return True

    def sent_with(self, queue):
        """This delivery (queue's first item) and the person's own messages from the same app queued right behind it."""
        batch = [self]
        for work in queue[1:]:
            if not (self.sent and isinstance(work, Deliver) and work.sent and work.sent.app == self.sent.app):
                break
            batch.append(work)
        return batch


@dataclass
class Cancellable(Work):
    """Leaves the conversation: while the assistant works it waits, and the person can cancel it meanwhile."""
    notice: object = None  # the id of the message offering to cancel it, once sent
    asked_in: object = None  # and the chat it was sent in
    offered: bool = field(default=False, init=False)
    started: bool = field(default=False, init=False)
    cancelled: bool = field(default=False, init=False)
    decided: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    waits, cancel_kind = "", ""  # what the person hears while it waits, and the kind of question that is

    @property
    def waits_for_idle(self):
        return not self.cancelled  # a cancelled one only leaves the queue, holding up nothing behind it

    def hold(self, user, now):
        """Say once that it waits, with a Cancel button."""
        if not self.offered and user.reply_to:
            self.offered = True
            self.asked_in = user.reply_to
            self.notice = self.asked_in.ask(self.waits, [CANCEL], self.cancel_kind)

    def cancel(self):
        """Drop it unless it has started. Whether that was in time."""
        with self.decided:
            self.cancelled = not self.started
            return self.cancelled

    def start(self):
        """Start it unless it was cancelled. Whether it may go ahead."""
        with self.decided:
            self.started = not self.cancelled
            return self.started

    def run(self, user, now):
        if self.start():
            self.leave(user)
        else:
            user.queue.pop(0)
            log(f"{user.name}: dropped the cancelled {type(self).__name__}")
        return True

    def leave(self, user):
        """Do it, and leave the queue."""
        raise NotImplementedError


@dataclass
class Clear(Cancellable):
    """/clear."""
    needs_assistant = False
    waits, cancel_kind = CLEAR_WAITS, questions.CANCEL_CLEAR

    def leave(self, user):
        if user.ready():
            # Plugins updated since the session started load first; forced, as /clear drops the prompt cache anyway.
            run_in_session(user, FORCE_RELOAD)
        ok = user.clear()
        user.queue.pop(0)
        if ok:
            wipe_chats(user, CLEARED)
        else:
            user.say("⚠️ I sent /clear but couldn't confirm it worked. Run `assistant status` on the VM to check.")


@dataclass
class Resume(Cancellable):
    """Going back to a past conversation, picked from the /resume list (router/conversations.py)."""
    conversation: str = ""  # its id
    when: str = ""          # when it was last active, and how it began, as the list said
    title: str = ""
    woken_fresh: bool = field(default=False, init=False)  # woke the assistant with a new conversation
    left: str | None = field(default=None, init=False)  # the id of the one left, when the list has it then
    waits, cancel_kind = RESUME_WAITS, questions.CANCEL_RESUME

    def note_left(self, user):
        """Note the conversation being left, while it's still the one open."""
        from multiclaude.router import conversations  # which imports this module
        self.left = conversations.left_behind(user)

    def leave(self, user):
        if self.notice:
            self.asked_in.close(self.notice, RESUME_STARTS)  # its Cancel would come too late
        if not self.woken_fresh:
            self.note_left(user)
        problem = user.resume(self.conversation)
        user.queue.pop(0)
        if not problem:
            # A request the conversation left behind dropped isn't this one's. Nor when it isn't known
            # which one is open: it may still open late.
            user.pickups.cancel()
        if problem is None:
            addons.call("after_resume", user, user.transcript_of(self.conversation))
            user.say(f"🗂️ We're back in the conversation from {self.when}: “{self.title}”. I remember it, but messages "
                     "deleted from this chat don't come back."
                     + (" `/resume` has the one we just left." if self.left not in (None, self.conversation) else ""))
            return
        reason = f": {problem.rstrip('.')}." if problem else (
            f", or couldn't confirm it: {bot.name()} didn't show that it opened. Run `assistant status` on the VM to check.")
        stay = ("I had been asleep, so we're in a new conversation now"
                + ("; `/resume` has the last one." if self.left else ".") if self.woken_fresh
                else "We're still in the one we were in." if problem else "")
        user.say(f"⚠️ I couldn't go back to the conversation from {self.when}{reason} {stay}".rstrip())


def cancel_waiting(user, notice):
    """A tap on the Cancel under the waiting /clear or /resume whose notice is that message. Whether it was in time."""
    waiting = next((w for w in list(user.queue) if isinstance(w, Cancellable) and str(w.notice) == str(notice)), None)
    if not (waiting and waiting.cancel()):
        return False
    user.wake.set()  # its worker drops it from the queue, letting through what waited behind it
    return True


@dataclass
class Switch(Work):
    setting: str = ""
    target: str = ""
    keep: bool = False   # also save it as the person's default
    quiet: bool = False  # putting a session-only switch back after an update restart

    def run(self, user, now):
        switching.switch(user, self.setting, self.target, self.keep, self.quiet)
        user.queue.pop(0)
        return True


@dataclass
class Reload(Work):
    """/reload-plugins after a plugin or skill change, or when the person sends it. Claude Code holds back
    a reload that changes MCP tools, since it costs the prompt cache, until it comes with --force."""
    force: bool = False

    def run(self, user, now):
        user.queue.pop(0)  # first, so a change made meanwhile queues another reload
        result = run_in_session(user, FORCE_RELOAD if self.force else "/reload-plugins")
        held = bool(result) and FORCE_RELOAD in result
        user.say(f"🔌 {result}" if result else
                 f"⚠️ {bot.name()} didn't confirm that it reloaded its plugins. "
                 "The change applies when it next restarts.", copy=[FORCE_RELOAD] if held else ())
        return True


@dataclass
class SessionCommands(Work):
    """In-session commands for /mcp, such as `/mcp reconnect x`. Claude Code answers them itself and
    starts no turn, so once one changes a server the assistant gets a note (mcp_change_note) and can
    carry on with what waited for it."""
    commands: list = field(default_factory=list)

    def run(self, user, now):
        user.queue.pop(0)
        results, sign_ins, changes = [], [], []
        for command in self.commands:
            result = run_in_session(user, command)
            words = command.split()
            if result and len(words) > 2 and SIGN_IN_NEEDED in result:
                sign_ins.append(f"/mcp login {words[2]}")  # instead of Claude Code's own /mcp screen
                result = result.replace(SIGN_IN_NEEDED, f"Sign in: `{sign_ins[-1]}`")
            elif result and len(words) > 2 and words[0] == "/mcp" and words[1] in MCP_CHANGES:
                changes.append(f"`{command}` ({' '.join(result.split())})")
            if command != "/reload-plugins" or not result:
                results.append(result or f"⚠️ {command}: no answer from {bot.name()}; "
                                         "the change applies when it next restarts.")
        user.say("🔌 " + "\n".join(results), copy=sign_ins)
        if changes:
            user.queue_message(Deliver(now, mcp_change_note(user, changes, now)), now)
        return True


def mcp_change_note(user, changes, now):
    """The line typed into the assistant once /mcp commands changed its servers."""
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now))
    return (f"[Router · {stamp}] For {user.display}, the router ran {' and '.join(changes)} in your terminal. "
            "If anything you were doing waited for that server, carry on with it now and tell them how it went; "
            "otherwise just stop, without a reply.")


@dataclass
class Restart(Work):
    """Restart claude onto a new Claude Code version, then put its session-only switches back.
    Checked again first: the session may have got busy since upgrade.py found it idle."""
    pid: int = 0
    needs_assistant = False

    def run(self, session, now):
        session.queue.pop(0)
        proc = session.claude_proc()
        if not proc or proc[0] != self.pid or not session.can_upgrade(now, proc):
            log(f"{session.name}: busy again; the update restart waits for the next check")
            session.upgrade_tried = None
            return True
        session.restart(self.pid)
        put_switches_back(session, now)
        return True


@dataclass
class Hibernate(Work):
    """Put an idle assistant to sleep (router/hibernate.py). Checked again first, as an update
    restart is: it may have got busy since it was found idle."""
    pid: int = 0
    after: float = 0.0  # how long it must have been idle
    needs_assistant = False

    def run(self, session, now):
        session.queue.pop(0)
        proc = session.claude_proc()
        if proc and proc[0] == self.pid and session.can_hibernate(now, proc, self.after):
            log(f"{session.name}: idle for {(now - session.turn.last_write) / 60:.0f} min; putting it to sleep")
            session.hibernate(self.pid)
        return True


def wake(session):
    """Start a sleeping assistant for the work that came for it, and put its session-only
    switches back before any of that is typed in, so its first reply is on the model its person
    chose. One that doesn't come up is dealt with as any assistant that isn't running (serve).
    To go back to a past conversation it wakes with a new one, rather than loading the last one,
    which may be large, only to leave it."""
    first = session.queue[0]
    fresh = isinstance(first, Resume) and session.transcript_of(first.conversation) is not None
    log(f"{session.name}: asleep; waking it up")
    if fresh:
        first.note_left(session)
        first.woken_fresh = True
    up = session.wake_up(fresh=fresh)
    if fresh:
        # Nothing works in a new conversation, though something else writing in the folder may have made it
        # look so; held for that, the way back would offer a Cancel that can't undo the waking.
        session.turn.reset()
    if not up:
        return
    for setting, target in dict(session.session_switches).items():
        switching.switch(session, setting, target, keep=False, quiet=True, came_back="woke up")


@dataclass
class ResetContext(Work):
    """/clear for the front desk, which only needs to see messages arrive; done(ok) hears how it went."""
    done: object = None
    needs_assistant = False

    def hold(self, session, now):
        pass

    def run(self, session, now):
        ok = session.clear()
        session.queue.pop(0)
        self.done(ok)
        return True


def run_in_session(user, command):
    try:
        result = user.run_command(command)
    except (subprocess.SubprocessError, OSError) as e:
        result = None
        log(f"{user.name}: {command} keystrokes failed: {e}")
    log(f"{user.name}: {command}: {result}")
    return result


def serve(user, now):
    """Work through the person's queue in order, as far as their assistant allows."""
    while user.queue:
        work = user.queue[0]
        if work.waits_for_idle and user.turn.working:
            work.hold(user, now)
            return
        if work.needs_assistant and not user.ready():
            if now - work.since > DELIVER_TIMEOUT:
                log(f"{user.name}: assistant not ready; dropping {type(work).__name__}")
                user.say(f"⚠️ {bot.name()} isn't running right now, so that didn't reach it. "
                         "Try again in a minute; if it keeps happening, run `assistant status` on the VM.")
                user.queue.pop(0)
                user.turn.busy = False  # nothing is working on it; don't also report it as stuck later
                continue
            user.ensure_started(now)
            return
        if work.needs_assistant and not user.message_box_shown():
            wait_for_box(user, now)
            return
        user.box_hidden_since = None
        if not work.run(user, now):
            return


def wait_for_box(user, now):
    """Something stands where the message box was, and keys typed into it could answer it: an
    approval dialog, which the worker relays, or one the router can't read. After
    BOX_HIDDEN_TELL with no question out, the person hears why their work waits, once."""
    if user.box_hidden_since is None:
        user.box_hidden_since, user.box_hidden_told = now, False
    if user.approval or user.box_hidden_told or now - user.box_hidden_since < BOX_HIDDEN_TELL:
        return
    user.box_hidden_told = True
    log(f"{user.name}: the message box has been hidden for {now - user.box_hidden_since:.0f}s")
    user.save_screen("box-hidden")
    user.say(f"⚠️ Your message is waiting: something on {bot.name()}'s screen is in the way, perhaps a "
             "question that can't be passed on to you. Send `/stop` to clear it, or run `assistant status` "
             "on the VM.")


def stop(session):
    """/stop: Escape in the assistant's terminal. Messages sent meanwhile still come next, as they
    do after Escape at the terminal."""
    if session.stop():
        session.say("⏹️ Stopped.")
    elif not session.turn.busy:
        session.say("It had just finished, so there was nothing to stop.")
    else:
        session.say(f"⚠️ Escape was pressed, but {bot.name()} didn't show that it stopped. "
                    "Run `assistant status` on the VM to check.")


def restart_fresh(session, now):
    """/restart: start the session over with a new conversation, put its session-only switches
    back and empty the chats, as after /clear. A waiting /clear, /resume or update restart goes:
    the new conversation the person asked for since and the newest Claude Code make them pointless."""
    for superseded in [w for w in session.queue if isinstance(w, (Cancellable, Restart))]:
        session.queue.remove(superseded)
    if not session.restart_fresh():
        session.say(f"⚠️ I ended {bot.name()}'s session, but it hasn't come back yet. "
                    "Run `assistant status` on the VM to check.")
        return
    put_switches_back(session, now)
    wipe_chats(session, RESTARTED)


def put_switches_back(session, now):
    """A restart drops the session-only /model and /effort switches; type them in again."""
    for setting, target in session.session_switches.items():
        session.enqueue(Switch(now, setting, target, keep=False, quiet=True))


def wipe_chats(user, note):
    """Empty the person's chats with the bot, Telegram's and those of add-ins' apps (after_wipe),
    since all of them talk to the context /clear (or /restart) just reset, leaving only note.
    The note goes out before anything is deleted: a Telegram chat with a bot that stands empty,
    even for a moment, shows a big Start button, as if they had never talked. Messages sent
    after the /clear, still on their way to the fresh context, stay."""
    waiting = on_their_way(user)
    keep = telegram_ids(waiting)
    before, taken = time.time(), telegram.ChatHistory(user.chat_id).take(keep)
    post_wipe_note(user, note, stuck_note(user.chat_id, taken.too_old))
    delete_history(user.chat_id, taken.deletable, keep)
    addons.call("after_wipe", user, before, waiting)


def on_their_way(user):
    """The ids of the person's messages still queued for their assistant, as their apps give them."""
    return {str(w.msg_id) for w in list(user.queue) if isinstance(w, Deliver)}


def telegram_ids(msg_ids):
    """The ids among msg_ids that are Telegram's: numbers (Slack's are timestamps)."""
    return {int(m) for m in msg_ids if m.isdigit()}


def post_wipe_note(user, note, stuck=""):
    """Say note in the chat the person wrote from, and quietly in their Telegram chat too when
    that was another app's: the Telegram chat is emptied as well, and must not stand empty.
    stuck: what stayed in the Telegram chat, said there only."""
    in_telegram = "\n\n".join(filter(None, (note, stuck)))
    from_telegram = isinstance(user.reply_to, TelegramChat)
    if user.reply_to:
        user.say(user.reply_to.wipe_note(in_telegram if from_telegram else note))
    if user.chat_id and not from_telegram:
        TelegramChat(user.chat_id).send(in_telegram, quiet=True)


def stuck_note(chat, sent_times):
    """What to tell the person of the messages that stay in their Telegram chat, too old for a bot
    to delete, sent at sent_times; "" when there are none."""
    if not sent_times:
        return ""
    first, last = (users.local_day_and_time(chat, when) for when in (min(sent_times), max(sent_times)))
    what = "1 older message" if len(sent_times) == 1 else f"{len(sent_times)} older messages"
    when = f"from {first}" if first == last else f"from {first} to {last}"
    return (f"⚠️ {what} {when} stayed in this chat: Telegram lets a bot delete only messages less than "
            "48 hours old. To delete them yourself, long-press one, tap Select, mark the rest and tap Delete.")


def delete_history(chat, recorded, keep):
    """Delete a chat's recorded messages in the background, and sweep the ids between them that
    were never recorded, except the ids in keep."""
    if recorded:
        unrecorded = unrecorded_between(recorded, keep)
        threading.Thread(target=lambda: (delete_messages(chat, recorded), sweep(chat, unrecorded)),
                         daemon=True).start()


def unrecorded_between(recorded, keep):
    """The ids from the oldest recorded message to the newest that are neither recorded nor
    kept: messages the plugin doesn't pass on, such as a contact or a poll, so the router never
    saw them."""
    known = set(recorded) | set(keep)
    return [m for m in range(min(recorded), max(recorded)) if m not in known]


def delete_messages(chat, ids):
    failed = 0
    for batch in batches(ids):
        if telegram.api("deleteMessages", chat_id=chat, message_ids=batch) is None:
            # Retry one by one, so one message that can't go doesn't keep the rest.
            failed += sum(telegram.api("deleteMessage", chat_id=chat, message_id=m) is None for m in batch)
    log(f"chat {chat}: deleted {len(ids) - failed} of {len(ids)} messages")


def sweep(chat, ids):
    """Delete whatever of ids is in the chat. deleteMessages skips the ids it can't find there,
    which are mostly the messages of the bot's other chats, since they share one id sequence."""
    for batch in batches(ids):
        telegram.api("deleteMessages", chat_id=chat, message_ids=batch)
    if ids:
        log(f"chat {chat}: swept {len(ids)} unrecorded ids")


def batches(ids):
    return [ids[i:i + DELETE_BATCH] for i in range(0, len(ids), DELETE_BATCH)]


class Worker:
    """Works through one session's queue in its own thread. A slow /clear, /model or restart in
    one terminal then never holds up routing or anyone else, and each terminal gets its
    keystrokes from this one thread only."""

    def __init__(self, session):
        self.session = session
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True, name=f"queue-{session.name}")
        self.watches_approvals = session.chat_id is not None  # the front desk has no one to ask
        self.last_check = 0.0

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.session.wake.set()

    def loop(self):
        while not self.stopped.is_set():
            self.session.wake.wait(POLL)
            self.session.wake.clear()
            if not self.stopped.is_set():
                try:
                    self.step(time.time())
                except Exception:
                    log(f"{self.session.name}'s queue failed:\n{traceback.format_exc().rstrip()}")

    def step(self, now):
        """Act on /stop and /restart, watch for an approval dialog while the assistant works, then
        work through the queue, which waits while a dialog is open, and keep what still waits."""
        try:
            self.act(now)
        finally:
            self.session.keep_queue()

    def act(self, now):
        session = self.session
        if session.stop_requested:
            session.stop_requested = False
            stop(session)
        if session.restart_requested:
            session.restart_requested = False
            restart_fresh(session, now)
        # Asleep, it has no pane to read a dialog off. Its turn can still look busy (something else wrote a
        # transcript in its folder), and reading the missing pane would fail every pass before the wake below.
        if (self.watches_approvals and not session.asleep()
                and (session.turn.busy or session.turn.stalled or session.approval or session.queue)
                and (session.approval and session.approval.answer or now - self.last_check >= approvals.CHECK_EVERY)):
            self.last_check = now
            if not (safeguards.check(session) or resume.check(session)):
                approvals.check(session)
        if session.queue and not session.approval:
            if session.asleep():
                wake(session)
            serve(session, now)
