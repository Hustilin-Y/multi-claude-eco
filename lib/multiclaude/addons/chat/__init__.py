"""Chat (add-in chat): a chat screen in the Mini App onto the same assistant as the person's
Telegram chat, and the hooks through which other add-ins bring it tabs, models and actions.
addons/chat/README.md describes both, the hooks' contract included; feed.py follows a person's
conversation onto the relay, events.py builds its events, files.py keeps its files."""
import collections
import json
import os
import re
import threading
import time
import urllib.parse

from multiclaude import bot, config, telegram
from multiclaude.addons.chat import events, files
from multiclaude.log import log

APP = "Mini App"
MENU_BUTTON = "Chat"
COPY_OVER, COPY_CUT = 3500, 3000           # a longer message is cut to its start in Telegram's copy
COPY_MORE = "… (full text in the Mini App)"
TEXT_MAX = 16_000                          # characters of a message, as the page allows
SEND_SIGNED_WITHIN = 3600                  # a message's init data was signed at most this before the relay queued it
QUEUED_WITHIN = 24 * 3600                  # and the relay queued it at most this long ago
CLOCK_SKEW = 300
TARGET_RE = re.compile(r"[a-z0-9][a-z0-9-]*:[\w.:-]{1,80}")  # "<add-in>:<its own id>"
ADDON_STATE_MAX = 64 * 1024                # bytes of an add-in's state for its tab
NOT_AVAILABLE = "That model isn't available now."
LANGUAGES = ("en", "ru", "uk")             # the Mini App's (relay/public/app/i18n.js)
FIELD_RE = re.compile(r"\w{1,40}")
MODULE_RE = re.compile(r"[\w-]{1,40}\.js")
REQUEST_HOOKS = {"assist": "chat_assist", "tab_action": "chat_tab_action"}  # message kinds that go to an add-in
REPLY_MAX = 256 * 1024                     # bytes of an assist_result event's JSON, data and all (the relay's, too)
TAB_ACTIONS_MAX = 4                        # tab requests of one person running at once
CANT_NOW = "that add-in can't do it now"
NOT_JSON, TOO_LARGE = "answer not JSON", "answer too large"
_lines = {}                                # name -> their messages being passed on, in order (in_line, under _line_lock)
_line_lock = threading.Lock()
MEMBERS_EVERY = 10 * 60                    # the members list is put again this often, in case the relay lost it
MEMBERS_RETRY = 30
CHAT_COMMAND_RE = re.compile(r"/chat(@\w+)?")
NAME_RE = re.compile(r"[A-Za-z0-9_][\w.-]*")
OFFER = "💬 **Chat**: talk to {bot} in a chat screen, with your model and effort at hand."

_feeds = {}                                 # name -> Feed: only in the router, once that person's page opened
_members = {"ids": None, "next": 0.0, "busy": False}
_posting = threading.local()                # set while the router posts a 💬 copy, which is no notice


def later(fn, *args):
    """Run fn(*args) in the background; a failure is logged."""
    def run():
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001 — a background step of an add-in never takes the router down
            log(f"chat: {getattr(fn, '__name__', fn)} failed: {e!r}")
    threading.Thread(target=run, daemon=True).start()


# --- hooks ---

def relay_envelopes():
    return {"chat": take_message, "chat_open": open_feed, "chat_history": answer_history}


def screen():
    """Whether the chat screen is on: only while config.json says so ("chat": {"screen": true}).
    Without it the add-in still brings other add-ins' tabs to the Mini App, but no chat with the
    assistant: no Chat tab or button, no message from the page reaches anyone, and the feed holds
    nothing of the conversation."""
    settings = config.read().get("chat")
    return isinstance(settings, dict) and settings.get("screen") is True


def help_info(user, app):
    return {"ways": [f"the {MENU_BUTTON} button (a {APP})"]} if screen() else {}


def menu_button(button):
    """The button by the message box opens the chat, while its screen is on; the control panel is
    its neighbouring tab. With the screen off it stays the panel's."""
    if not screen():
        return None
    return {"text": MENU_BUTTON, "url": chat_address(button["url"])}


def chat_address(url):
    """The Mini App's address, opening on the Chat tab."""
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.urlencode([*urllib.parse.parse_qsl(parts.query), ("tab", "chat")])
    return parts._replace(query=query).geturl()


def on_message(user, msg, now):
    """/chat: a button that opens the chat."""
    if msg.via or not CHAT_COMMAND_RE.fullmatch(msg.text.strip()) or not screen():
        return False
    from multiclaude.router import panel
    url = panel.address()
    if not url:
        telegram.later(user.say, "The chat needs the relay, which isn't set up: run `assistant relay deploy` on the VM.")
        return True
    button = {"inline_keyboard": [[{"text": "💬 Open the chat", "web_app": {"url": chat_address(url)}}]]}
    telegram.later(telegram.send, user.chat_id, OFFER.format(bot=bot.name()), reply_markup=button)
    return True


def tg_sent(sender, chat, record):
    """What an assistant sent with tg goes to its outbox, for the feed, while the chat screen is on.
    Not a job's (ASSISTANT_JOB), nor what `assistant notify`, cron or a script sends (no sender):
    those aren't the conversation."""
    if not sender or os.environ.get("ASSISTANT_JOB") or not NAME_RE.fullmatch(sender) or not screen():
        return
    try:
        files.append_outbox(sender, {"at": time.time(), "chat": str(chat), **record})
    except (OSError, TimeoutError) as e:
        log(f"chat: couldn't keep message {record.get('msg_id')} for {sender}'s Mini App ({e}); it was sent all the same")


def on_tick(desk, now):
    put_members(desk, now)
    for name, user in list(desk.users.items()):
        feed = _feeds.get(name)
        if feed and feed.user is user:
            feed.tick(now, later)


def after_wipe(user, before, keep):
    """/clear or /restart: the outbox and what the relay holds of the old conversation go."""
    try:
        files.empty_outbox(user.name)
    except (OSError, TimeoutError) as e:
        log(f"{user.name}: can't empty the chat's outbox: {e}")
    feed_of(user).cleared(time.time(), later)


def after_resume(user, transcript):
    """/resume: the feed goes on with the conversation the person went back to."""
    feed_of(user).resumed(transcript)


def before_telegram_send(chat_id, method, params):
    """A notice of the router's (plain text, as telegram.send posts it) to someone whose page is
    open also shows there, as a line of its own. Only in the router: elsewhere no feed is open."""
    if not _feeds or method != "sendRichMessage" or getattr(_posting, "on", False) or not screen():
        return None
    blocks = (params.get("rich_message") or {}).get("blocks")
    feed = next((f for f in list(_feeds.values()) if str(f.user.chat_id) == str(chat_id)), None)
    if not blocks or not feed or not feed.watching(time.time()):
        return None
    text = "\n\n".join(plain(block.get("text")) for block in blocks if isinstance(block, dict))
    now = time.time()
    feed.add({"kind": "notice", "key": f"n:{now:.3f}", "ts": events.iso(now), "text": events.preview(text, events.TEXT_MAX)}, now)
    return None


def plain(text):
    if isinstance(text, str):
        return text
    return "".join(t if isinstance(t, str) else f"`{t.get('text', '')}`" for t in text or [] if isinstance(t, (str, dict)))


# --- the feed ---

def feed_of(user):
    from multiclaude.addons.chat.feed import Feed
    feed = _feeds.get(user.name)
    if not feed or feed.user is not user:
        feed = _feeds[user.name] = Feed(user)
    return feed


def person(desk, chat):
    name = desk.by_chat.get(str(chat))
    return desk.users.get(name) if name else None


def open_feed(desk, payload):
    """A "chat_open" envelope: the page read the feed, first ({"backfill": true}) or again."""
    user = person(desk, payload.get("user"))
    if user:
        feed_of(user).open(time.time(), payload.get("backfill") is True, later)


def answer_history(desk, payload):
    """A "chat_history" envelope: the page scrolled up; the events before its cursor go back to the
    relay, which holds the page's request for them."""
    request_id, user = str(payload.get("id") or ""), person(desk, payload.get("user"))
    if not re.fullmatch(r"[0-9a-f]{8}", request_id) or not user:
        return
    feed = feed_of(user)

    def answer():
        from multiclaude.addons.chat.feed import older
        from multiclaude.router import relay_entrance
        try:
            found = older(user, payload.get("cursor"), feed.left) if screen() else {"events": [], "cursor": None}
            relay_entrance.answer(f"/chat/history/{request_id}", found)
        except OSError as e:
            log(f"{user.name}: can't put older chat history on the relay: {e}")
    later(answer)


# --- messages from the page ---

def take_message(desk, payload, now=None):
    """A "chat" envelope: {init_data, client_id, text, queued_at}. Checked as the relay checked it,
    against the bot's own token; then posted silently in the person's Telegram chat and given to
    their assistant like a message sent there. Fields it doesn't know (a model, an effort) are
    ignored: a message never switches settings."""
    now = time.time() if now is None else now
    chat = signed_recently(payload, now)
    user = person(desk, chat) if chat else None
    client_id, text = str(payload.get("client_id") or ""), payload.get("text")
    if not user:
        log("chat: a message Telegram didn't sign recently enough for anyone here; dropped")
        return
    if not files.CLIENT_ID_RE.fullmatch(client_id) or not isinstance(text, str) or not text.strip() \
            or len(text) > TEXT_MAX:
        log(f"{user.name}: a chat message that isn't one; dropped")
        return
    target = payload.get("target")
    if target is not None and not TARGET_RE.fullmatch(str(target)):
        log(f"{user.name}: a chat message to {target!r}, which is no target; dropped")
        return
    kind = payload.get("kind")
    if kind is not None and (kind not in REQUEST_HOOKS or not assist_request(payload)):
        log(f"{user.name}: a chat {kind!r} that isn't one; dropped")
        return
    if not files.take_message(user.name, client_id, now):
        log(f"{user.name}: chat message {client_id} came again; it was taken already")
        return
    if kind in REQUEST_HOOKS:
        to_assist(user, payload, client_id, now)
        return
    if not screen():
        log(f"{user.name}: a chat message while the chat screen is off; dropped")
        return
    if target:
        to_target(user, target, text, client_id, now)
        return
    if is_command(text) and user.name not in _lines:
        pass_on(desk, user, client_id, text, now)
    else:
        in_line(user, lambda: pass_on(desk, user, client_id, text, now))


def in_line(user, step):
    """Run step in the background after the person's steps before it: the copy in the Telegram chat waits for
    Telegram, which mustn't hold up the router's loop, and their messages keep their order."""
    with _line_lock:
        line = _lines.setdefault(user.name, collections.deque())
        line.append(step)
        if len(line) > 1:
            return  # run_line is at one before it, and goes on to this
    later(run_line, user.name)


def run_line(name):
    while True:
        try:
            _lines[name][0]()
        except Exception as e:  # noqa: BLE001 — the ones behind it still go
            log(f"{name}: passing on a chat message failed: {e!r}")
        with _line_lock:
            _lines[name].popleft()
            if not _lines[name]:
                del _lines[name]
                return


def pass_on(desk, user, client_id, text, now):
    """Copy a message to the person's Telegram chat, then give it to the router like one sent there."""
    from multiclaude.channels import TelegramChat
    from multiclaude.router import inbound
    user.reply_to = TelegramChat(user.chat_id)
    feed = feed_of(user)
    feed.message_came(now)
    msg_id = ""
    if not is_command(text):
        try:
            msg_id = post_copy(user, text)
        except Exception as e:  # noqa: BLE001 — the message matters more than its copy
            log(f"{user.name}: can't copy a chat message to Telegram: {e!r}")
        files.note_message_id(user.name, client_id, msg_id)
        feed.add({"kind": "user_message", "key": events.user_key(msg_id) if msg_id else f"u:c{client_id}",
                  "ts": events.iso(now), "client_id": client_id, "msg_id": msg_id, "text": text,
                  "source": "miniapp", "state": "queued"}, now)
    log(f"{user.name}: chat message {client_id} ({len(text)} characters)")
    msg = inbound.Inbound(user.chat_id, user.chat_id, msg_id, text, {"ts": events.iso(now)}, app=APP)
    desk.dispatch(user, msg, now)


def to_target(user, target, text, client_id, now):
    """A message to a target its add-in offers user: to that add-in, never to the assistant: no copy
    in the Telegram chat, no Inbound, nothing woken. Stop goes to chat_stop instead."""
    feed = feed_of(user)
    feed.message_came(now, wake=False)
    if not offers_model(user, target):
        log(f"{user.name}: chat message {client_id} for {target}, which isn't offered to them; dropped")
        not_available(feed, client_id, now)
        return
    name = target.split(":", 1)[0]
    if text.strip() == "/stop":
        log(f"{user.name}: stop for {target}")
        offer(name, "chat_stop", user, target)
        return
    if not is_command(text):
        feed.add({"kind": "user_message", "key": f"u:c{client_id}", "ts": events.iso(now), "client_id": client_id,
                  "text": text, "source": "miniapp", "target": target, "state": "delivered"}, now)
    log(f"{user.name}: chat message {client_id} for {target} ({len(text)} characters)")
    if not offer(name, "chat_message", user, target, text, client_id):
        not_available(feed, client_id, now)


def not_available(feed, client_id, now):
    feed.add({"kind": "notice", "key": f"n:{client_id}", "ts": events.iso(now), "text": NOT_AVAILABLE}, now)


def assist_request(payload):
    """Whether an "assist" (or "tab_action") envelope names an action, a field (an assist's) and the values as
    the relay checks them."""
    values = payload.get("values")
    field_ok = payload.get("kind") != "assist" or isinstance(payload.get("field"), str) and FIELD_RE.fullmatch(payload["field"])
    return (isinstance(payload.get("action"), str) and TARGET_RE.fullmatch(payload["action"]) and field_ok
            and isinstance(values, dict) and len(values) <= 20
            and all(FIELD_RE.fullmatch(str(k)) and isinstance(v, (str, bool)) for k, v in values.items()))


class Limiter:
    """At most `most` requests of one person running at once; past that, `busy` is their answer."""

    def __init__(self, most, busy):
        self.most, self.busy = most, busy
        self.running = {}  # name -> requests running
        self.lock = threading.Lock()

    def take(self, name):
        """Count one more request of name's; False when they already run `most`."""
        with self.lock:
            if self.running.get(name, 0) >= self.most:
                return False
            self.running[name] = self.running.get(name, 0) + 1
            return True

    def free(self, name):
        with self.lock:
            self.running[name] = self.running.get(name, 1) - 1


_assisting = Limiter(1, "one at a time: the last one is still being improved")
_tab_actions = Limiter(TAB_ACTIONS_MAX, "too many requests")


def to_assist(user, payload, client_id, now):
    """A form's request to improve one of its fields, or a tab's request: to the add-in that offers
    user that form or tab, in the background, its answer back as an assist_result event. Never to
    the assistant."""
    feed = feed_of(user)
    feed.message_came(now, wake=False)

    def answer(result):
        event = assist_event(payload, client_id, result)
        if event.get("error") in (NOT_JSON, TOO_LARGE):
            log(f"{user.name}: {payload['action']}'s answer left out: {event['error']}")
        feed.add(event)

    limiter = _tab_actions if payload["kind"] == "tab_action" else _assisting
    if not offers_request(user, payload):
        log(f"{user.name}: a chat {payload['kind']} for {payload['action']}, which isn't offered to them; dropped")
        answer({"error": CANT_NOW})
    elif not limiter.take(user.name):
        answer({"error": limiter.busy})
    else:
        later(run_request, user, payload, answer, limiter)


def run_request(user, payload, answer, limiter):
    """Ask the add-in a request names (chat_assist or chat_tab_action) and answer with what it gives."""
    name, action = payload["action"].split(":", 1)
    try:
        if payload["kind"] == "assist":
            log(f"{user.name}: improving {payload['field']} of {payload['action']}")
            given = offer(name, "chat_assist", user, action, payload["field"], payload["values"])
        else:
            log(f"{user.name}: {payload['action']} from its tab")
            given = offer(name, "chat_tab_action", user, action, payload["values"])
        answer(given or {"error": CANT_NOW})
    finally:
        limiter.free(user.name)


def assist_event(payload, client_id, result):
    """The assist_result event for an add-in's answer to a request: its text, and its data when that
    goes whole, else why not."""
    event = {"kind": "assist_result", "client_id": client_id, "action": payload["action"],
             "field": payload.get("field"), **answer_of(result)}
    problem = "data" in event and unfit(event)
    if not problem:
        return event
    return {**{k: v for k, v in event.items() if k not in ("text", "data")}, "error": problem}


def answer_of(result):
    """What an add-in's answer says: {"text"}, with "data" when it sent some, or {"error"}."""
    result = result if isinstance(result, dict) else {}
    text = result.get("text")
    has_text = isinstance(text, str) and text.strip()
    if not (has_text or "data" in result and not result.get("error")):
        return {"error": str(result.get("error") or "nothing came back")}
    said = {"text": text if has_text else "ok"}
    return {**said, "data": result["data"]} if "data" in result else said


def unfit(event):
    """Why an answer with data can't go whole (NOT_JSON or TOO_LARGE), or None."""
    try:
        # allow_nan=False: NaN and Infinity aren't JSON, the relay's JSON.parse would refuse the whole PUT
        size = len(json.dumps(event, ensure_ascii=False, allow_nan=False).encode())
    except (TypeError, ValueError, RecursionError):  # a set, a cycle, NaN or Infinity, nesting too deep
        return NOT_JSON
    return TOO_LARGE if size > REPLY_MAX else None


# --- what other add-ins bring to the chat ---

def addon_name(module):
    return module.__name__.rsplit(".", 1)[-1].replace("_", "-")


def offered(hook, *args, only=None):
    """(add-in, what it gave) for each add-in that's on and offers hook (only the one called only,
    when given); one that fails is logged."""
    from multiclaude import addons
    found = []
    for module in addons.active():
        fn = getattr(module, hook, None)
        if fn is None or only is not None and addon_name(module) != only:
            continue
        try:
            found.append((addon_name(module), fn(*args)))
        except Exception as e:  # noqa: BLE001 — an add-in never breaks the chat
            log(f"chat: {addon_name(module)}'s {hook} failed: {e!r}")
    return found


def offer(name, hook, *args):
    """What the add-in called name gives for hook, if it's on and offers it; else None. Only that
    add-in's hook runs: another one offering the same hook never hears of it."""
    return next((given for _, given in offered(hook, *args, only=name)), None)


def listed(hook, user, only=None):
    """(add-in, item) for each item with an id that the add-ins that are on (only the one called
    only, when given) offer user through hook: chat_tabs, chat_models or chat_actions."""
    return [(name, item) for name, items in offered(hook, user, only=only) for item in items or []
            if isinstance(item, dict) and item.get("id")]


def extras(user):
    """The tabs, models and actions the add-ins that are on bring to user's chat."""
    return {"tabs": [{"id": f"{name}:{t['id']}", "title": tab_title(t), "addon": name,
                      "module": f"addons/{name}/{module_of(t)}"} for name, t in listed("chat_tabs", user)],
            "models": [{"target": f"{name}:{m['id']}", "label": str(m.get("label") or m["id"]),
                        "hint": m.get("hint") or "", "group": m.get("group") or name, "badge": m.get("badge") or ""}
                       for name, m in listed("chat_models", user)],
            "actions": [{**a, "id": f"{name}:{a['id']}", "addon": name} for name, a in listed("chat_actions", user)],
            "assist": assisters()}


def offers_model(user, target):
    """Whether target ("<add-in>:<id>") is one of the models its add-in offers user now."""
    name, model = target.split(":", 1)
    return any(str(m["id"]) == model for _, m in listed("chat_models", user, only=name))


def offers_request(user, payload):
    """Whether the add-in a request names offers user what the request is for: one of its tabs for a
    tab's request; for an assist, the action, with the field among its form's fields that ask for assist."""
    name, action = payload["action"].split(":", 1)
    if payload["kind"] == "tab_action":
        return bool(listed("chat_tabs", user, only=name))
    return any(str(a["id"]) == action and payload["field"] in assisted_fields(a)
               for _, a in listed("chat_actions", user, only=name))


def assisted_fields(action):
    """The names of an action's form fields that ask for assist."""
    form = action.get("form")
    return {f.get("name") for f in form if isinstance(f, dict) and f.get("assist")} if isinstance(form, list) else set()


def tab_title(tab):
    """A tab's title: text, or {language: text} for the page to pick from in its own language."""
    title = tab.get("title")
    if isinstance(title, dict):
        titles = {code: text for code, text in title.items() if code in LANGUAGES and isinstance(text, str) and text}
        if titles:
            return titles
    return str(title if isinstance(title, str) and title else tab["id"])


def module_of(tab):
    """The tab's module file in its add-in's relay-public/ folder: what it names, if it's a plain file name, else tab.js."""
    named = str(tab.get("module") or "")
    return named if MODULE_RE.fullmatch(named) else "tab.js"


def assisters():
    """The add-ins that are on and can improve a form field (chat_assist): only their fields get the button."""
    from multiclaude import addons
    return [addon_name(m) for m in addons.active() if callable(getattr(m, "chat_assist", None))]


def backfilled(user):
    """The add-ins' own events for a page that opens (chat_backfill)."""
    return [event for _, given in offered("chat_backfill", user) for event in given or [] if isinstance(event, dict)]


FILE_MAX = 8 * 1024 * 1024  # bytes the relay takes in one PUT
FILE_TYPES = ("image/jpeg", "image/png", "application/octet-stream")
FILE_ADDON_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def put_file(user, addon, path, content_type):
    """For other add-ins: put the file at path on the relay for user's page alone, kept a day there.
    The key the page asks for it with (api.file in a tab), or None when there's no relay, the file
    is missing, over 8 MB or of a type the relay doesn't take, or the relay refused it. Streamed."""
    import secrets
    from multiclaude.router import relay_entrance
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    if size > FILE_MAX or content_type not in FILE_TYPES or not FILE_ADDON_RE.fullmatch(addon or ""):
        log(f"chat: {addon}'s file for {user.name} refused before sending ({size} bytes, {content_type})")
        return None
    key = secrets.token_urlsafe(24)  # 32 characters
    url, token = relay_entrance.address(f"/chat/files/{addon}/{key}"), relay_entrance.token()
    if not url or not token:
        return None
    try:
        relay_entrance.put_file(f"{url}?reader={user.chat_id}", token, path, content_type)
    except OSError as e:
        log(f"chat: can't put {addon}'s file on the relay: {e}")
        return None
    return key


def is_open(user):
    """For other add-ins: whether user's page reads the feed now, so there's someone to build for."""
    feed = _feeds.get(user.name)
    return bool(feed and feed.user is user and feed.watching(time.time()))


def feed_add(user, event):
    """For other add-ins: put event on user's page while it's open (see above). Whether it went."""
    kind = event.get("kind")
    if kind not in ("model_message", "addon_state", "status") or kind == "status" and not event.get("target"):
        raise ValueError(f"chat: an add-in may add model_message, addon_state or a target's status, not {kind}")
    if kind == "addon_state" and len(json.dumps(event, ensure_ascii=False).encode()) > ADDON_STATE_MAX:
        log(f"{user.name}: {event.get('addon')}'s state for the chat is over {ADDON_STATE_MAX} bytes; left out")
        return False
    if not is_open(user) or kind != "addon_state" and not screen():
        return False  # with the chat screen off its page shows the add-ins' tabs alone
    _feeds[user.name].add(event)
    return True


def signed_recently(payload, now):
    """The Telegram id whose init data the message carries, when Telegram signed it at most
    SEND_SIGNED_WITHIN before the relay queued it, and the relay queued it at most QUEUED_WITHIN
    ago: a message that waited at the relay while the machine was offline still goes. Else None."""
    from multiclaude.router import panel
    init_data = str(payload.get("init_data") or "")
    fields = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    if "page" in fields:
        return None  # the relay signed it for one of the person's own pages, to vouch for them there alone
    try:
        queued_at = float(payload.get("queued_at"))
        signed_at = int(fields.get("auth_date", ""))
    except (TypeError, ValueError):
        return None
    if not now - QUEUED_WITHIN <= queued_at <= now + CLOCK_SKEW:
        return None
    if not queued_at - SEND_SIGNED_WITHIN <= signed_at <= queued_at + CLOCK_SKEW:
        return None
    return panel.signed_sender(init_data, telegram.bot_token() or "", queued_at)


def is_command(text):
    """Whether text is one of the bot's commands (/stop, /clear …), which the router carries out
    rather than the assistant, and which isn't part of the conversation."""
    from multiclaude.router import inbound
    text = inbound.in_latin_layout(text.strip())
    return any(p.fullmatch(text) for p in (*inbound.DESK_COMMAND_RES, inbound.MCP_LOGIN_RE))


def dm_copy(text, attachments=()):
    """What Telegram's chat shows of a Mini App message: its text, cut when Telegram couldn't hold
    it, or the names of the files it carries."""
    if not text.strip() and attachments:
        return "💬 📎 " + ", ".join(attachments)
    shown = text if len(text) <= COPY_OVER else text[:COPY_CUT] + COPY_MORE
    return f"💬 {shown}"


def post_copy(user, text):
    """Post the message silently in the person's Telegram chat; its message id, "" if it couldn't go."""
    _posting.on = True
    try:
        record = telegram.send(user.chat_id, dm_copy(text), disable_notification=True) or {}
    finally:
        _posting.on = False
    return str(record.get("message_id") or "")


# --- who may use the chat ---

def members(users):
    """The Telegram ids the relay lets in: everyone's, or while anyone has "chat_beta": true in
    users.json, only theirs (to try it out first)."""
    trying = [u for u in users.values() if u.entry.get("chat_beta") is True]
    return sorted(str(u.chat_id) for u in (trying or users.values()) if u.chat_id)


def put_members(desk, now):
    """Put the members list on the relay when it changed, and every MEMBERS_EVERY (MEMBERS_RETRY
    after a failure)."""
    ids = members(desk.users)
    if _members["busy"] or (ids == _members["ids"] and now < _members["next"]):
        return
    _members.update(ids=ids, busy=True)

    def put():
        from multiclaude.router import relay_entrance
        ok = False
        try:
            url, token = relay_entrance.address("/chat/members"), relay_entrance.token()
            if url and token:
                relay_entrance.put(url, token, json.dumps({"ids": ids}).encode())
                ok = True
        except OSError as e:
            log(f"chat: can't put the members list on the relay: {e}")
        finally:
            _members.update(busy=False, next=time.time() + (MEMBERS_EVERY if ok else MEMBERS_RETRY))
    later(put)
