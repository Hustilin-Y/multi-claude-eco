"""A person's DM with the Slack bot, where the router answers what they sent there (channels.Chat)."""
from multiclaude.addons.slack import api
from multiclaude.channels import Chat, keep_question
from multiclaude.log import log


class SlackChat(Chat):
    app = "Slack"
    cli = "slack"

    def __init__(self, channel, person):
        super().__init__(channel)
        self.person = person  # their Slack user id

    def send(self, text, copy=(), quiet=False):
        try:
            return api.post(self.id, api.with_code(text, copy))
        except api.SlackError as e:
            log(f"Slack: {e}")
            return None

    def ask(self, question, options, kind, shown=None, **more):
        try:
            ts = api.bot().call("chat.postMessage", channel=self.id, text=question,
                                blocks=api.question_blocks(question, options, shown=shown))["ts"]
        except api.SlackError as e:
            log(f"Slack: {e}")
            return None
        keep_question(self.asks_folder(), ts, question, options, kind, **more)
        return ts

    def redraw(self, ts, question, options, shown=None):
        try:
            api.bot().call("chat.update", channel=self.id, ts=ts, text=question,
                           blocks=api.question_blocks(question, options, shown=shown))
        except api.SlackError as e:
            log(f"Slack: {e}")

    def asks_folder(self):
        return api.asks_folder(self.id)

    def edit(self, ts, text):
        try:
            api.bot().call("chat.update", channel=self.id, ts=ts, text=text, blocks=[{"type": "markdown", "text": text}])
        except api.SlackError as e:
            log(f"Slack: {e}")

    def wipe_note(self, note):
        """The bot can't delete the person's own messages here until they let it, so until they
        have, the note offers the sign-in that does."""
        if api.person_api(self.person):
            return note
        link = api.sign_in_link(self.person)
        return note + (f"\n\nYour own messages here stay: Slack lets me delete them only with your OK. "
                       f"[Sign in with Slack]({link}) once, and /clear deletes them too." if link else "")
