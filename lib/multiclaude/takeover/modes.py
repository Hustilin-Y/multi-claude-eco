"""What a link to an assistant's browser is for, and the words that go with it: a take-over, the
person's turn in the browser until they tap Done; or a watch, the person seeing the assistant work
in it, live, without reaching it."""
from dataclasses import dataclass

DONE, GAVE_UP, EXPIRED, CLOSED, STOPPED = "done", "gave-up", "expired", "closed", "stopped"
ENDINGS = {DONE: "✅ **Done**, thank you. I'm carrying on.",
           GAVE_UP: "🚫 **Not done:** you tapped I can't do it.",
           EXPIRED: "⌛ **The link expired** after {minutes} minutes.",
           CLOSED: "⚠️ **The link stopped working:** the browser closed.",
           STOPPED: "⏹️ **I stopped the take-over**, so the link no longer works."}
RESULTS = {DONE: "done: they tapped Done; carry on in the browser",
           GAVE_UP: "gave up: they tapped I can't do it",
           EXPIRED: "expired: no Done within {minutes} minutes",
           CLOSED: "closed: the browser closed during the take-over",
           STOPPED: "stopped: the take-over was stopped before they tapped Done"}


@dataclass(frozen=True)
class Mode:
    name: str        # the page's data-mode
    in_hand: bool    # the person's taps and keys reach the browser, fitted to their screen
    title: str       # the page's title
    default_task: str
    message: str     # the Telegram message with the link, Markdown with {task} and {minutes}
    button: str
    endings: dict    # the message once it ended, by outcome, in place of the link
    results: dict    # the command's line on stdout, by outcome


TAKE_OVER = Mode(
    name="take-over", in_hand=True, title="Your turn",
    default_task="Please do what this page needs from you, then tap Done.",
    message=("🖐️ **Your turn in the browser**\n\n{task}\n\n"
             "Tap **Open the browser**, do it there, then tap **Done** on that page. "
             "The link works for {minutes} minutes and is yours alone: whoever has it sees and "
             "controls this browser, so don't forward it."),
    button="🖐️ Open the browser", endings=ENDINGS, results=RESULTS)

WATCH = Mode(
    name="watch", in_hand=False, title="Watching",
    default_task="Watch me work in my browser, live.",
    message=("👀 **Watch my browser**\n\n{task}\n\n"
             "Tap **Watch the browser** to see it live while I work. Nothing you do there reaches it. "
             "The link works for {minutes} minutes and is yours alone: whoever has it sees this "
             "browser, so don't forward it."),
    button="👀 Watch the browser",
    endings={**ENDINGS, DONE: "👀 **You stopped watching.**", STOPPED: "⏹️ **I closed the link**, so it no longer works."},
    results={**RESULTS, DONE: "done: they stopped watching", EXPIRED: "expired: the link ran out after {minutes} minutes",
             CLOSED: "closed: the browser closed while they watched", STOPPED: "stopped: the link was closed"})
