"""/resume: the person's past conversations, those a /clear or /restart left behind, and going back to
one. Each is a transcript Claude Code keeps in the person's own project folder. They can be large (tens
of MB), so only the start of each is read, for its first message, and the end, for when it was last
active. The list is a question of the router's own (kind questions.RESUME), kept with the ids its
buttons stand for; a tap is checked against the folder again before anything is typed (work.Resume)."""
import os
import re
import threading
from collections import defaultdict
from dataclasses import dataclass

from multiclaude import jsonfile, questions, telegram, users
from multiclaude.log import log
from multiclaude.router import usage, work
from multiclaude.router.transcript import parse_lines
from multiclaude.router.turn import written_at

LISTED = 40               # conversations offered at most, the latest
PAGE = 8                  # on one page of the list
HEAD = 2 * 1024 * 1024    # bytes at the start of a transcript searched for the first message
TAIL = 256 * 1024         # and at its end for when it was last active
TITLE_MAX = 90            # characters of the first message shown in the list
LABEL_MAX = 40            # and on its button
NEWER, OLDER = "◀️ Newer", "Older ▶️"
HEADING = "🗂️ **Past conversations**"
INTRO = "Newest first. Tap one to go back to it; the one we're in now is then on this list."
NONE_YET = "🗂️ No past conversations yet. After `/clear` or `/restart`, the one we leave is listed here."
CANT_LIST = "⚠️ I couldn't list your past conversations. The router's log on the VM says why."
FILES_ONLY = "(photos or files)"  # the title of one whose messages hold no words
# One lock per list, so it is redrawn one tap at a time, each time from what is kept.
REDRAW_LOCKS = defaultdict(threading.Lock)

# What the router types before a message (inbound.header, work.mcp_change_note): "[Telegram from Ada · msg 5 · …] …".
HEADER_RE = re.compile(r"\[[^\]\n]* from [^\]\n]*\][^\n]*")
ROUTER_NOTE = "[Router · "
# What isn't the person's words in a typed message: Claude Code's marks around pasted text, the ids
# of messages sent together, and what follows a message (inbound.body).
PASTED_RE = re.compile(r"</?pasted_content[^>]*>")
MSG_ID_RE = re.compile(r"^msg \d+:$", re.M)
AFTER_RE = re.compile(r"^(?:(Attachments:)|Replying to msg \d+).*?(?=^msg \d+:$|\Z)", re.M | re.S)
# How what nobody wrote begins: the router's notes, slash commands with their output, and what a
# background task reports.
NOT_WRITTEN = (ROUTER_NOTE, "<command-", "<local-command-", "<task-notification>")


@dataclass(frozen=True)
class Conversation:
    id: str
    at: float   # when it was last active
    title: str  # the start of the person's first message


def past(session):
    """The session's past conversations, the latest first: not the one it's in, a subagent's, a
    `claude -p` run's, or one nobody wrote in."""
    here = current_id(session)
    found = []
    for path in newest_first(session.tail.files()):
        name = os.path.basename(path).removesuffix(".jsonl")
        if name == here or session.transcript_of(name) is None:
            continue
        try:
            title = first_message(path)
            if title:
                found.append(Conversation(name, last_active(path), title))
        except Exception as e:  # an entry of a shape not known here must not cost the person the rest
            log(f"{session.name}: can't read the conversation {name}: {e!r}")
        if len(found) == LISTED:
            break
    return sorted(found, key=lambda c: c.at, reverse=True)


def newest_first(files):
    dated = []
    for path in files:
        try:
            dated.append((os.path.getmtime(path), path))
        except OSError:
            pass  # gone meanwhile
    return [path for _, path in sorted(dated, reverse=True)]


def current_id(session):
    """The id of the conversation the session is in, as its status line says, or None when it doesn't
    (an isolated person's is kept elsewhere). The newest transcript wouldn't do: after a /restart it is
    the conversation just left, until the new one has a transcript."""
    path = str((usage.snapshot(session) or {}).get("transcript_path") or "")
    return os.path.basename(path).removesuffix(".jsonl") or None


def left_behind(session):
    """The id of the conversation the session is in when /resume will list it once left, or None: nobody
    wrote in it, or it can't be told."""
    here = current_id(session)
    try:
        path = here and session.transcript_of(here)
        return here if path and first_message(path) else None
    except Exception as e:  # only what a reply says hangs on it
        log(f"{session.name}: can't read the conversation {here}: {e!r}")
        return None


def first_message(path):
    """The start of the first message with words a person wrote in a transcript, FILES_ONLY when they sent
    only photos or files, or None: nobody wrote in it, or it isn't a conversation of the assistant's."""
    title = None
    with open(path, "rb") as f:
        while (left := HEAD - f.tell()) > 0 and (line := f.readline(left)):
            if b'"user"' not in line:
                continue
            for entry in parse_lines([line]):
                if not isinstance(entry, dict):
                    continue
                if entry.get("isSidechain") or str(entry.get("entrypoint") or "").startswith("sdk"):
                    return None  # a subagent's, or a `claude -p` run's
                title = message_title(entry) or title
                if title and title != FILES_ONLY:
                    return title
    return title


def message_title(entry):
    """The person's words in a transcript entry on one line, cut to TITLE_MAX; FILES_ONLY when it
    has none but brings files, None when it isn't a person's."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    if (entry.get("origin") or {}).get("kind") == "task-notification":
        return None  # a background task's report
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        content = "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    text = str(content or "").strip()
    if text.startswith(NOT_WRITTEN):
        return None
    if header := HEADER_RE.match(text):
        text = text[header.end():]
    text = PASTED_RE.sub("", text)
    files = any(m[1] for m in AFTER_RE.finditer(text))
    text = MSG_ID_RE.sub("", AFTER_RE.sub("", text))
    return shortened(" ".join(text.replace("`", "'").split()), TITLE_MAX) or (FILES_ONLY if files else None)


def shortened(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def last_active(path):
    """When something was last said in a transcript. Not when the file changed: Claude Code also writes
    to it as a conversation is opened or left."""
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - TAIL))
        lines = f.read().splitlines()
    for entry in parse_lines(reversed(lines)):
        if isinstance(entry, dict) and entry.get("type") in ("user", "assistant") and entry.get("timestamp"):
            return written_at(entry)
    return os.path.getmtime(path)


# --- the list, and taps on it ---

def offer(session, chat):
    """/resume: send the list to chat, or say there is none. Reads files, so it runs in the background."""
    try:
        found = past(session)
    except Exception:
        chat.send(CANT_LIST)
        raise  # logged there (Desk.background)
    log(f"{session.name}: {len(found)} past conversations")
    if not found:
        chat.send(NONE_YET)
        return
    whens = [users.local_date_time(session.chat_id, c.at) for c in found]
    kept = [{"id": c.id, "when": when, "title": c.title} for c, when in zip(found, whens)]
    labels = [shortened(f"{n}. {c.title}", LABEL_MAX) for n, c in enumerate(found, 1)] + [NEWER, OLDER]
    chat.ask(page_text(kept, 0), labels, questions.RESUME, shown=page_buttons(kept, 0), conversations=kept, page=0)


def pages(kept):
    return (len(kept) + PAGE - 1) // PAGE


def page_text(kept, page):
    lines = [f"{n + 1}. {described(kept[n])}" for n in on_page(kept, page)]
    foot = [f"Page {page + 1} of {pages(kept)}"] if pages(kept) > 1 else []
    return "\n\n".join([HEADING, INTRO, "\n".join(lines), *foot])


def described(conversation):
    return f"**{conversation['when']}** · {telegram.markdown_literal(conversation['title'])}"


def on_page(kept, page):
    return range(page * PAGE, min(len(kept), (page + 1) * PAGE))


def page_buttons(kept, page):
    """Which of the question's options a page shows. A button's number stays its conversation's on every
    page, so a tap on a page redrawn meanwhile still means what its label said."""
    newer, older = len(kept), len(kept) + 1
    return [*on_page(kept, page), *([newer] if page > 0 else []), *([older] if page + 1 < pages(kept) else [])]


def tapped(user, chat, path, ask, msg_id, n, now):
    """A tap on button n of the list: turn the page, or go back to that conversation once the assistant
    is idle. The ids come from the kept question, never from the tap."""
    kept = ask.get("conversations") or []
    if n is None or not kept or n >= len(kept) + 2:
        log(f"{user.name}: a tap on the list of conversations {msg_id} matches no button; ignored")
    elif n >= len(kept):
        turn_page(user, chat, path, ask, msg_id, 1 if n > len(kept) else -1)
    else:
        choose(user, chat, path, ask, msg_id, kept[n], now)


def turn_page(user, chat, path, ask, msg_id, step):
    kept = ask["conversations"]
    page = min(max(0, int(ask.get("page") or 0) + step), pages(kept) - 1)
    try:
        jsonfile.write_json(path, {**ask, "question": page_text(kept, page), "page": page})
    except OSError as e:
        log(f"{user.name}: can't keep the page of the conversations: {e}")
        return
    telegram.later(redraw, chat, path, msg_id)


def redraw(chat, path, msg_id):
    """Show the list as it is kept: its page, or the conversation picked. Under its lock, so of quick taps
    the last redraw shows them all."""
    with REDRAW_LOCKS[str(path)]:
        ask = jsonfile.read_json(path, {})
        kept = ask.get("conversations") or [] if isinstance(ask, dict) else []
        if picked := next((c for c in kept if c["id"] == ask.get("answer")), None):
            chat.edit(msg_id, f"{HEADING}\n\n👉 {described(picked)}")
        elif kept:
            chat.redraw(msg_id, ask["question"], ask["options"], page_buttons(kept, ask["page"]))


def choose(user, chat, path, ask, msg_id, picked, now):
    try:
        jsonfile.write_json(path, {**ask, "answer": picked["id"]})
    except OSError as e:
        log(f"{user.name}: can't save the answer to question {msg_id}: {e}")
    log(f"{user.name}: going back to the conversation {picked['id']} requested")
    telegram.later(redraw, chat, path, msg_id)
    user.enqueue(work.Resume(now, conversation=picked["id"], when=picked["when"], title=picked["title"]))
