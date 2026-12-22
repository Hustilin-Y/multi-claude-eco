"""/resume: the person's past conversations, those a /clear or /restart left behind, and going back to
one. Each is a transcript Claude Code keeps in the person's own project folder. They can be large (tens
of MB), so only the start of each is read, for its first message, and the end, for when it was last
active. The list is a question of the router's own (kind questions.RESUME), kept with the ids its
buttons stand for; a tap is checked against the folder again before anything is typed (work.Resume)."""
import os
import re
from dataclasses import dataclass

from multiclaude import jsonfile, questions, telegram, users
from multiclaude.log import log
from multiclaude.router import usage, work
from multiclaude.router.session import CONVERSATION_ID_RE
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

# What the router types before a message (inbound.header, work.mcp_change_note): "[Telegram from Ada · msg 5 · …] …".
HEADER_RE = re.compile(r"\[[^\]\n]* from [^\]\n]*\][^\n]*")
ROUTER_NOTE = "[Router · "
# What isn't the person's words in a typed message: Claude Code's marks around pasted text, the ids
# of messages sent together, and what follows a message (inbound.body).
PASTED_RE = re.compile(r"</?pasted_content[^>]*>")
MSG_ID_RE = re.compile(r"^msg \d+:$", re.M)
AFTER_RE = re.compile(r"^(Attachments:|Replying to msg \d+).*", re.M | re.S)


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
        if name == here or not CONVERSATION_ID_RE.fullmatch(name):
            continue
        try:
            title = first_message(path)
            if title:
                found.append(Conversation(name, last_active(path), title))
        except OSError as e:
            log(f"{session.name}: can't read the conversation {name}: {e}")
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


def first_message(path):
    """The start of the first message a person wrote in a transcript, or None: nobody did, or it isn't
    a conversation of the assistant's."""
    with open(path, "rb") as f:
        while (left := HEAD - f.tell()) > 0 and (line := f.readline(left)):
            if b'"user"' not in line:
                continue
            for entry in parse_lines([line]):
                if not isinstance(entry, dict):
                    continue
                if entry.get("isSidechain") or str(entry.get("entrypoint") or "").startswith("sdk"):
                    return None  # a subagent's, or a `claude -p` run's
                if title := message_title(entry):
                    return title
    return None


def message_title(entry):
    """The person's words in a transcript entry on one line, cut to TITLE_MAX, or None when it holds none."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        content = "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    text = str(content or "").strip()
    if text.startswith((ROUTER_NOTE, "<command-", "<local-command-")):
        return None  # the router's, or a slash command and its output
    if header := HEADER_RE.match(text):
        text = text[header.end():]
    for noise in (PASTED_RE, MSG_ID_RE, AFTER_RE):
        text = noise.sub("", text)
    return shortened(" ".join(text.replace("`", "'").split()), TITLE_MAX) or None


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
    found = past(session)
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
    text = page_text(kept, page)
    try:
        jsonfile.write_json(path, {**ask, "question": text, "page": page})
    except OSError as e:
        log(f"{user.name}: can't keep the page of the conversations: {e}")
        return
    telegram.later(chat.redraw, msg_id, text, ask["options"], page_buttons(kept, page))


def choose(user, chat, path, ask, msg_id, picked, now):
    try:
        jsonfile.write_json(path, {**ask, "answer": picked["id"]})
    except OSError as e:
        log(f"{user.name}: can't save the answer to question {msg_id}: {e}")
    log(f"{user.name}: going back to the conversation {picked['id']} requested")
    telegram.later(chat.edit, msg_id, f"{HEADING}\n\n👉 {described(picked)}")
    user.enqueue(work.Resume(now, conversation=picked["id"], when=picked["when"], title=picked["title"]))
