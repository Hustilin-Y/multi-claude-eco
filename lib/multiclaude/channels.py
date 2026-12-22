"""Where the router answers a person: the chat their latest message came from. Telegram is the
default, and the only place for what nobody asked for just then (jobs, alerts, update notes). An
add-in that brings another app gives its messages a Chat of its own, so the router's replies and
notices for that request go back there."""
from abc import ABC, abstractmethod

from multiclaude import jsonfile, paths, questions, telegram
from multiclaude.log import log


class Chat(ABC):
    """A person's chat with the bot in one app."""
    app = ""  # the app's name: in message headers and /help, and how add-ins tell apps apart
    cli = ""  # the command the assistant answers there with

    def __init__(self, chat_id):
        self.id = chat_id

    @abstractmethod
    def send(self, text, copy=(), quiet=False):
        """Post text (the router's plain text, with `code`); copy: what the person may paste next."""

    @abstractmethod
    def ask(self, question, options, kind, shown=None, **more):
        """A question of the router's own, with one button per option, or only for the options whose
        numbers are in shown; router/asks.py hears the tap. more: what else to keep with it
        (questions.save). Its message id, or None if it couldn't be sent."""

    @abstractmethod
    def redraw(self, message_id, question, options, shown=None):
        """Replace the text and the buttons of a question asked before."""

    @abstractmethod
    def edit(self, message_id, text):
        """Replace a message's text; its buttons go."""

    @abstractmethod
    def asks_folder(self):
        """Where the questions asked here are kept, <message id>.json each."""

    def close(self, message_id, text):
        """End a question nobody needs to answer any more: text in its place, and a tap still on its way ignored."""
        path = self.asks_folder() / f"{message_id}.json"
        try:
            jsonfile.write_json(path, {**jsonfile.read_json(path, {}), "answer": "closed"})
        except (OSError, TypeError) as e:
            log(f"can't mark question {message_id} as closed: {e}")
        self.edit(message_id, text)

    def wipe_note(self, note):
        """What the person hears here once /clear or /restart emptied their chats: note, which a
        chat may add to."""
        return note


class TelegramChat(Chat):
    app = "Telegram"
    cli = "tg"

    def send(self, text, copy=(), quiet=False):
        return telegram.send(self.id, text, copy, **({"disable_notification": True} if quiet else {}))

    def ask(self, question, options, kind, shown=None, **more):
        result = telegram.api("sendRichMessage", chat_id=self.id, rich_message={"markdown": question},
                              reply_markup=questions.option_buttons(options, shown))
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if message_id:
            telegram.ChatHistory(self.id).remember(message_id)
            keep_question(self.asks_folder(), message_id, question, options, kind, **more)
        return message_id

    def redraw(self, message_id, question, options, shown=None):
        telegram.api("editMessageText", chat_id=self.id, message_id=message_id, rich_message={"markdown": question},
                     reply_markup=questions.option_buttons(options, shown))

    def asks_folder(self):
        return paths.ASKS / str(self.id)

    def edit(self, message_id, text):
        telegram.api("editMessageText", chat_id=self.id, message_id=message_id, rich_message={"markdown": text})


def keep_question(folder, message_id, question, options, kind, **more):
    """Keep a question of the router's own, so a tap on it is understood (questions.save)."""
    try:
        questions.save(folder, message_id, question, options, kind, **more)
    except OSError as e:
        log(f"can't save question {message_id}, so a tap on it won't be understood: {e}")
