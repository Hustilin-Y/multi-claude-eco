"""Chat tidy (add-in chat-tidy): Telegram lets a bot delete a message only while it's less than 48
hours old, so whatever a /clear comes too late for stays in the chat for good. With "chat_tidy": true
in a person's users.json entry, the router deletes the messages of their Telegram chat just before
they turn that old. Their kept checklists stay, and so do messages still on their way to the
assistant. When nothing younger is left, a quiet note goes out first, as with /clear: a chat with a
bot that stands empty shows Telegram's big Start button."""
from multiclaude import paths, questions, telegram
from multiclaude.router import work

NAME = "chat-tidy"
FIELD = "chat_tidy"    # in a person's users.json entry: true to tidy their Telegram chat
TIDY_EVERY = 10 * 60
TIDY_AT = 47 * 3600    # leaves a check or two before telegram.DELETABLE_FOR runs out
TIDIED = "🧹 Messages over two days old are tidied away."


def on_tick(desk, now):
    for user in list(desk.users.values()):
        state = user.addon_state.setdefault(NAME, {})
        if wants_tidy(user) and now - state.get("checked_at", 0.0) >= TIDY_EVERY:
            state["checked_at"] = now
            desk.background(f"tidying {user.name}'s chat", tidy, user, now)


def panel_fields():
    return {FIELD: valid_switch}


def valid_switch(value):
    if not isinstance(value, bool):
        raise ValueError("That one is on or off.")
    return value


def wants_tidy(user):
    return bool(user.chat_id) and user.entry.get(FIELD) is True


def tidy(user, now):
    """Delete the person's messages that are about to turn too old to delete."""
    keep = work.telegram_ids(work.on_their_way(user)) | questions.kept_checklists(paths.ASKS / str(user.chat_id))
    taken = telegram.ChatHistory(user.chat_id).take(keep, sent_before=now - TIDY_AT)
    if taken.too_old or (taken.deletable and not taken.left):
        say_tidied(user.chat_id, taken.too_old)
    work.delete_history(user.chat_id, taken.deletable, keep)


def say_tidied(chat, too_old):
    """A quiet note before anything is deleted, so the chat never stands empty; it names the
    messages that were already too old to delete (sent at too_old), if any."""
    note = "\n\n".join(filter(None, (TIDIED, work.stuck_note(chat, too_old))))
    telegram.send(chat, note, disable_notification=True)
