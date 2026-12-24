"""Moving the bot onto the files a system update replaced, once that cuts nobody short. After
unattended-upgrades, needrestart restarts every service still running a replaced library, and so it
restarted the bot in the middle of people's work. system/needrestart.conf has it leave the bot's
services alone, and the router restarts them here instead, once every session is idle. It needs no root
to tell: the bot's processes are its own user's, so it sees for itself which run a file since replaced.
Where sudo lets it run needrestart, what that finds counts too (another Linux user's processes, say)."""
import os
import subprocess
import threading

from multiclaude import paths, telegram
from multiclaude.log import log
from multiclaude.router.usage import fmt_duration

CHECK_EVERY = 60
PACKAGES = "/var/lib/dpkg/status"  # rewritten whenever a package is installed or upgraded
SERVICES = {"assistant.service", "assistant-watcher.service"}
LISTED = "NEEDRESTART-SVC:"
REPLACED = " (deleted)"  # after the path in /proc/<pid>/maps, once a package upgrade put a new file in its place
SYSTEM_FILES = ("/usr/", "/lib")  # a package's; Claude Code replaces its own program, which upgrade.py is about
NEEDRESTART_TIMEOUT = 300
RESTART_TIMEOUT = 30
REPORT_AFTER = 24 * 3600  # tell the owner once when the bot has waited this long for everyone to be idle


def packages_changed_at():
    try:
        return os.stat(PACKAGES).st_mtime
    except OSError:
        return 0.0


def stale_services():
    """The bot's services that run files a system update replaced."""
    return running_replaced_files() | needrestart_finds()


def running_replaced_files():
    """The bot's services with a process that runs a program or library since replaced, as far as the
    router's user may read their processes."""
    found = set()
    for folder in paths.PROC.glob("[0-9]*"):
        try:
            services = SERVICES & set((folder / "cgroup").read_text().strip().split("/"))
            if services - found and any(replaced(line) for line in (folder / "maps").read_text().splitlines()):
                found |= services
        except OSError:
            continue  # it ended, or is another user's
    return found


def replaced(mapping):
    """Whether a line of /proc/<pid>/maps ("7f00-7f10 r-xp 00000000 08:02 1234   /usr/lib/libc.so.6") is code
    from a system file that isn't there any more."""
    fields = mapping.split(None, 5)
    return len(fields) == 6 and "x" in fields[1] and fields[5].startswith(SYSTEM_FILES) and fields[5].endswith(REPLACED)


def needrestart_finds():
    """The bot's services that needrestart finds running replaced files. Its batch mode lists them
    whatever its config lets it restart. Empty when it can't say, isn't installed or sudo refuses it."""
    try:
        out = subprocess.run(["sudo", "-n", "needrestart", "-b", "-r", "l"], capture_output=True, text=True,
                             timeout=NEEDRESTART_TIMEOUT)
    except (subprocess.SubprocessError, OSError) as e:
        log(f"needrestart failed: {e!r}")
        return set()
    return listed_services(out.stdout) & SERVICES


def listed_services(batch_output):
    return {line.removeprefix(LISTED).strip() for line in batch_output.splitlines() if line.startswith(LISTED)}


def restart_services(services):
    """Restart assistant.service, which takes the router with it (PartOf), or the router alone. Written as
    `assistant` runs it, so a sudo rule for just that command covers this. The router may stop before
    systemctl says how it went: systemd carries on by itself."""
    unit = "assistant" if "assistant.service" in services else "assistant-watcher"
    try:
        out = subprocess.run(["sudo", "-n", "systemctl", "restart", unit],
                             capture_output=True, text=True, timeout=RESTART_TIMEOUT)
    except (subprocess.SubprocessError, OSError) as e:
        log(f"restarting failed: {e!r}")
        return
    if out.returncode:
        log(f"restarting failed (exit {out.returncode}): {out.stderr.strip()}")


def cuts_nothing_short(session, now):
    """Idle as for a Claude Code update (Session.can_upgrade), with no sign-in or approval waiting
    on the person. A session that is asleep or down has nothing to cut short."""
    proc = None if session.asleep() else session.claude_proc()
    if proc is None:
        return True
    return session.can_upgrade(now, proc) and not (session.pending_login or session.approval)


class SystemUpdates:
    def __init__(self):
        self.packages_seen = None  # dpkg's status as of the last look; None before the first one
        self.checker = None        # the background needrestart run
        self.stale = set()         # the bot's services still running replaced files
        self.stale_since = 0.0
        self.told = False
        self.last_check = 0.0

    def tick(self, now, sessions, owner):
        """sessions: the front desk and every assistant; owner: who hears when it waits a day, or None."""
        if now - self.last_check < CHECK_EVERY or (self.checker and self.checker.is_alive()):
            return
        self.last_check = now
        changed = packages_changed_at()
        if changed != self.packages_seen:
            self.packages_seen = changed
            self.checker = threading.Thread(target=self.look, args=(now,), daemon=True)
            self.checker.start()
            return
        if not self.stale:
            return
        busy = [session.display for session in sessions if not cuts_nothing_short(session, now)]
        if not busy:
            self.restart()
        elif now - self.stale_since >= REPORT_AFTER and not self.told:
            self.tell(owner, busy, now)

    def look(self, now):
        stale = stale_services()
        if stale and not self.stale:
            log(f"a system update replaced files {', '.join(sorted(stale))} run; restarting once every session is idle")
            self.stale_since, self.told = now, False
        self.stale = stale

    def restart(self):
        """Restarting assistant.service takes the router (PartOf) and every session with it, and each
        resumes its conversation."""
        log(f"restarting {', '.join(sorted(self.stale))} onto the updated files")
        restart_services(self.stale)
        self.stale = set()

    def tell(self, owner, busy, now):
        self.told = True
        log(f"still waiting to restart onto the updated files; busy: {', '.join(busy)}")
        if owner:
            telegram.later(telegram.send, owner.chat_id,
                           f"⏳ A system update {fmt_duration(now - self.stale_since)} ago replaced files the bot runs, "
                           f"and it hasn't restarted onto them yet: {', '.join(busy)} busy each time it looked. "
                           "It restarts once they're idle, or `assistant restart` on the VM does it now.")
