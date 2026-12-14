"""When Claude Code resumes a conversation that is old and large (`--continue`, after a wake from sleep, an
update restart or a crash), it may first ask whether to resume it from a summary or in full, since the full
conversation costs much of the usage limits once the prompt cache has gone cold. Nobody watches the terminal:
the question takes the message box's place, and the message that woke the assistant would wait behind it
until the person heard "something on the screen is in the way". The router answers it with the owner's
choice, "resume_old_session" in config.json: "summary" unless it says "full"."""
import subprocess

from multiclaude import config
from multiclaude.log import log
from multiclaude.router import claude_ui

ANSWERS = {"summary": claude_ui.RESUME_SUMMARY, "full": claude_ui.RESUME_FULL}


def check(session):
    """Answer the question if it is on screen. Whether it was answered. Runs in the session's worker thread,
    from the worker's step and while a sleeping session wakes (Session.wake_up)."""
    try:
        dialog = claude_ui.resume_dialog(session.pane.screen())
    except (subprocess.SubprocessError, OSError):
        return False  # no pane: not up yet, or asleep
    if dialog is None:
        return False
    answer = ANSWERS[config.resume_old_session()]
    try:
        problem = claude_ui.choose(session.pane, dialog, answer, read=claude_ui.resume_dialog)
    except (subprocess.SubprocessError, OSError) as e:
        problem = f"keystrokes failed: {e}"
    if problem:  # tried again on the worker's next step, and in the meantime the person's work waits
        log(f"{session.name}: Claude Code asked how to resume the conversation, and answering {answer} failed: {problem}")
        return False
    log(f"{session.name}: Claude Code asked how to resume the conversation ({dialog.text}); answered {answer}")
    return True
