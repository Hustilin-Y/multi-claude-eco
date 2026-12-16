"""The link in the person's Telegram chat, as a Mini App button: Telegram never fetches the page for
a preview, and the page can stop Telegram's sheet from closing when a drag scrolls the browser. The
message is edited once the take-over or the watch ends. --print-link prints the link instead
(PrintedLink), for trying it out on the machine or passing it on another way."""
from multiclaude.log import log
from multiclaude.telegram import BotApi, ChatHistory, TelegramError, without_highlights

API_TIMEOUT = 30


class TelegramLink:
    def __init__(self, chat, task, minutes, mode):
        """mode: what the link is for (modes.TAKE_OVER, modes.WATCH), which says its words."""
        self.chat, self.task, self.minutes, self.mode = chat, without_highlights(task), minutes, mode
        self.api = BotApi(timeout=API_TIMEOUT)
        self.message_id = None

    def send(self, link):
        """The message with the link. It isn't held when Telegram can't be reached, since the
        link would be dead by the time it went out: TelegramError."""
        text = self.mode.message.format(task=self.task, minutes=self.minutes)
        button = {"text": self.mode.button, "web_app": {"url": link}}
        result = self.api.call("sendRichMessage", chat_id=self.chat, rich_message={"markdown": text},
                               reply_markup={"inline_keyboard": [[button]]})
        self.message_id = result["message_id"]
        ChatHistory(self.chat).remember(self.message_id)

    def close(self, outcome):
        """Say how it ended, in place of the link. The take-over is over either way, so a failure
        is only logged."""
        ending = self.mode.endings[outcome].format(minutes=self.minutes)
        try:
            self.api.call("editMessageText", chat_id=self.chat, message_id=self.message_id,
                          rich_message={"markdown": f"{ending}\n\n{self.task}"})
        except TelegramError as e:
            log(f"takeover: couldn't say how it ended: {e}")


class PrintedLink:
    def send(self, link):
        print(f"link: {link}", flush=True)

    def close(self, outcome):
        pass
