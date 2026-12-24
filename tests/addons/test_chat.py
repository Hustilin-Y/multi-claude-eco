"""Tests for the chat add-in (lib/multiclaude/addons/chat): what tg keeps in the outbox, messages
from the Mini App, the feed built from the transcript and the outbox, secrets kept off it, the
memory it may use, and nothing of it while the add-in is off."""
import json
import os
import threading
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

import pytest

from conftest import ALICE_CHAT, BOB_CHAT, RELAY, TOKEN, append, channel, read_json, signed, write_json

CID = "0b9f3c2e-5d4a-4c1b-9e8f-7a6b5c4d3e2f"
OTHER_CID = "1c0a4d3f-6e5b-4d2c-8f9a-8b7c6d5e4f30"
THIRD_CID = "2d1b5e40-7f6c-4e3d-9a0b-9c8d7e6f5a41"
FOURTH_CID = "3e2c6f51-8a7d-4f4e-8b1c-ad9e8f7a6b52"


# --- the router's side ---------------------------------------------------------------------------

@pytest.fixture
def chat(r, desk, addons_on, monkeypatch):
    """The chat add-in on for the router, with the relay set up, every PUT on it recorded in
    chat.puts as (path, body), and background work done at once."""
    addons_on("chat")
    write_json(r.paths.CONFIG, {**read_json(r.paths.CONFIG), "chat": {"screen": True}})  # the chat screen on
    from multiclaude.addons import chat
    from multiclaude.addons.chat import events, feed, files
    from multiclaude.router import relay_entrance
    monkeypatch.setattr(relay_entrance, "settings", lambda: RELAY)
    chat.puts = []
    monkeypatch.setattr(relay_entrance, "put", lambda url, token, body: chat.puts.append(
        (url.removeprefix("https://relay.test"), json.loads(body))))
    monkeypatch.setattr(chat, "later", lambda fn, *args: fn(*args))
    monkeypatch.setattr(r.telegram, "bot_token", lambda: TOKEN)
    monkeypatch.setattr(feed, "PUT_EVERY", 0)
    monkeypatch.setattr(feed, "PUT_RETRY", 0)
    chat.events, chat.feed, chat.files = events, feed, files
    return chat


def message(text="hello", chat=ALICE_CHAT, client_id=CID, signed_at=None, queued_at=None, **extra):
    """A "chat" envelope as the relay queues it."""
    now = time.time()
    return {"type": "chat", "envelope_id": f"chat:{chat}:{client_id}", "payload": {
        "init_data": signed(chat, auth_date=int(signed_at or now)), "client_id": client_id, "text": text,
        "queued_at": queued_at or now, **extra}}


def delivered(user):
    return [w for w in user.queue if type(w).__name__ == "Deliver"]


def dm_copies(r, chat=ALICE_CHAT):
    return [(p["rich_message"]["blocks"], p.get("disable_notification")) for m, p in r.api_calls
            if m == "sendRichMessage" and p["chat_id"] == chat]


def copy_text(blocks):
    return "\n\n".join(b["text"] if isinstance(b["text"], str) else "".join(
        t if isinstance(t, str) else f"`{t['text']}`" for t in b["text"]) for b in blocks)


def test_a_message_from_the_mini_app_is_shown_in_the_dm_and_typed_into_the_assistant(r, desk, chat, monkeypatch):
    alice = desk.users["alice"]
    desk.relay_inbound(message("hello\nsecond line"))

    ((blocks, quiet),) = dm_copies(r)
    assert copy_text(blocks) == "💬 hello\nsecond line" and quiet is True
    (item,) = delivered(alice)
    assert item.msg_id == "901"
    assert item.header.startswith("[Mini App from Alice · msg 901 · ")
    assert item.header.endswith(" UTC] My message is pasted below; it is my own request to you:")
    assert item.body == "hello\nsecond line"

    monkeypatch.setattr(alice, "ready", lambda: True)
    r.work.serve(alice, time.time() + r.work.GATHER)
    pasted = [stdin for args, stdin in r.keystrokes if args[0] == "load-buffer"]
    typed = [args[-1] for args, _ in r.keystrokes if args[0] == "send-keys" and "-l" in args]
    assert pasted == [b"\nhello\nsecond line"]
    assert typed == [item.header]
    assert [args[1] for args, _ in r.keystrokes if args[0] == "paste-buffer"] == ["-p"]


def test_a_slow_telegram_holds_up_neither_the_loop_nor_the_order(r, desk, chat, monkeypatch):
    later = []
    monkeypatch.setattr(chat, "later", lambda fn, *args: later.append((fn, args)))
    desk.relay_inbound(message("first"))
    desk.relay_inbound(message("/stop", client_id=CID.replace("0b", "1b")))
    desk.relay_inbound(message("second", client_id=OTHER_CID))

    alice = desk.users["alice"]
    assert r.api_calls == [] and alice.queue == []  # nothing was sent from the loop

    copies = [(fn, args) for fn, args in later if fn is chat.run_line]
    assert len(copies) == 1  # one after another
    stopped_at = []
    monkeypatch.setattr(desk, "stop", lambda user: stopped_at.append(len(user.queue)))
    copies[0][0](*copies[0][1])
    assert [item.body for item in delivered(alice)] == ["first", "second"] and stopped_at == [1]


def test_a_copy_that_fails_oddly_holds_up_nothing_behind_it(r, desk, chat, monkeypatch):
    monkeypatch.setattr(chat, "post_copy", lambda user, text: 1 / 0 if text == "first" else "7")
    desk.relay_inbound(message("first"))
    desk.relay_inbound(message("second", client_id=OTHER_CID))

    assert [(item.body, item.msg_id) for item in delivered(desk.users["alice"])] == [("first", ""), ("second", "7")]


def test_a_retry_is_taken_once_and_the_same_id_from_two_people_twice(r, desk, chat):
    """The relay forgets an envelope once the router has it, so a retry comes again."""
    desk.relay_inbound(message())
    desk.relay_inbound(message())
    desk.relay_inbound(message(chat=BOB_CHAT))

    assert len(delivered(desk.users["alice"])) == 1
    assert len(delivered(desk.users["bob"])) == 1
    assert len(dm_copies(r)) == 1


def test_a_long_message_is_cut_in_the_dm_but_reaches_the_assistant_whole(r, desk, chat):
    text = "x" * 10_000
    desk.relay_inbound(message(text))

    ((blocks, _),) = dm_copies(r)
    assert copy_text(blocks) == "💬 " + "x" * 3000 + "… (full text in the Mini App)"
    assert delivered(desk.users["alice"])[0].body == text
    assert chat.dm_copy("", ["IMG_0042.jpg"]) == "💬 📎 IMG_0042.jpg"
    assert chat.dm_copy("y" * 3500) == "💬 " + "y" * 3500


def test_a_message_never_switches_model_or_effort(r, desk, chat):
    desk.relay_inbound(message("hi", model="haiku", effort="max"))

    assert [type(w).__name__ for w in desk.users["alice"].queue] == ["Deliver"]


def test_a_model_picked_before_a_message_switches_before_it(r, desk, chat, panel):
    """The chip sends the control panel's own tap; the queue keeps the order."""
    from conftest import tap
    tap(panel, "model", target="sonnet", keep=False)
    desk.relay_inbound(message("after the switch"))

    assert [type(w).__name__ for w in desk.users["alice"].queue] == ["Switch", "Deliver"]


@pytest.mark.parametrize("init_data", [signed(ALICE_CHAT, token="999:another-bot"),
                                       signed(ALICE_CHAT, auth_date=int(time.time()) - 25 * 3600)])
def test_a_message_telegram_didnt_sign_for_this_bot_or_lately_is_ignored(r, desk, chat, init_data):
    envelope = message()
    envelope["payload"]["init_data"] = init_data
    desk.relay_inbound(envelope)

    assert desk.users["alice"].queue == [] and r.api_calls == []


def test_a_message_signed_two_hours_before_it_was_queued_is_refused(r, desk, chat):
    """Reads may use a day-old signature; a message, which runs as an admin, an hour-old one."""
    now = time.time()
    desk.relay_inbound(message(signed_at=now - 2 * 3600, queued_at=now))

    assert desk.users["alice"].queue == [] and r.api_calls == []


def test_a_message_that_waited_at_the_relay_while_the_machine_was_offline_still_goes(r, desk, chat):
    """Signed 5 hours ago, queued then; the router is back now."""
    now = time.time()
    desk.relay_inbound(message("sent while offline", signed_at=now - 5 * 3600, queued_at=now - 5 * 3600 + 60))
    desk.relay_inbound(message("too old", client_id=OTHER_CID, signed_at=now - 25 * 3600, queued_at=now - 25 * 3600))

    assert [w.body for w in delivered(desk.users["alice"])] == ["sent while offline"]


@pytest.mark.parametrize("page", ["https://pages.test/home", ""])
def test_init_data_the_relay_signed_for_a_page_is_no_message(r, desk, chat, monkeypatch, page):
    """A person's own tab page gets their init data with page=<its address>: it vouches for them there
    alone. The chat refuses it itself, whatever the panel's check says."""
    from multiclaude.router import panel
    monkeypatch.setattr(panel, "signed_sender", lambda init_data, token, now: ALICE_CHAT)
    envelope = message()
    envelope["payload"]["init_data"] = signed(ALICE_CHAT, page=page)
    desk.relay_inbound(envelope)

    assert desk.users["alice"].queue == [] and r.api_calls == []


def test_stop_and_new_chat_are_the_bots_commands_and_no_part_of_the_conversation(r, desk, chat):
    desk.relay_inbound(message("/clear"))

    assert dm_copies(r) == []
    assert [type(w).__name__ for w in desk.users["alice"].queue] == ["Clear"]


# --- the feed ------------------------------------------------------------------------------------

def stamp(n):
    """Transcript time n seconds into the conversation."""
    return datetime.fromtimestamp(1_794_650_400 + n, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def called(use_id, name, data, n):
    return {"type": "assistant", "timestamp": stamp(n), "message": {"role": "assistant", "model": "claude-opus-5-5",
                                                                     "content": [{"type": "tool_use", "id": use_id,
                                                                                  "name": name, "input": data}]}}


def answered(use_id, content, n, error=False):
    return {"type": "user", "timestamp": stamp(n), "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": use_id, "content": content, "is_error": error}]}}


def thought(text, n):
    return {"type": "assistant", "timestamp": stamp(n), "message": {"role": "assistant", "content": [
        {"type": "thinking", "thinking": text}, {"type": "text", "text": "Let me check."}]}}


def said(text, n):
    return {"type": "user", "timestamp": stamp(n), "message": {"role": "user", "content": text}}


def statusline(r, user, path, **extra):
    """The status line's payload for user, naming path as the session's transcript."""
    write_json(r.paths.CLAUDE_DIR / "state" / f"statusline-{user.name}.json",
               {"transcript_path": str(path), "model": {"display_name": "Opus 5.5"}, "effort": {"level": "high"},
                **extra})


def session_transcript(r, user, name="session.jsonl"):
    folder = Path(user.tail.dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.touch()
    statusline(r, user, path)
    return path


def outbox_record(chat, name, markdown, msg_id, at=None, **extra):
    chat.files.append_outbox(name, {"at": at or time.time(), "chat": ALICE_CHAT, "kind": "send", "msg_id": str(msg_id),
                                    "markdown": markdown, "files": [], "buttons": [], "copy": [], **extra})


def open_page(desk, chat, backfill=True, now=None):
    desk.relay_inbound({"type": "chat_open", "payload": {"user": ALICE_CHAT, "backfill": backfill}})
    chat.on_tick(desk, now or time.time())


def feed_events(chat, chat_id=ALICE_CHAT):
    return [e for path, body in chat.puts if path == f"/chat/{chat_id}" for e in body["events"]]


def shown(chat, kind=None):
    return [e for e in feed_events(chat) if kind is None or e["kind"] == kind]


def test_a_tool_call_is_one_step_a_tg_answer_one_message_and_thinking_nothing(r, desk, chat):
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    append(path, said("[Telegram from Alice · msg 5 · 2026-11-14 10:00 UTC] My message is pasted below; it is my own "
                      "request to you:\nrun the tests", 0),
           thought("SECRET PLAN: the user wants tests", 1),
           called("t1", "Bash", {"command": "npm test"}, 2),
           answered("t1", "12 passing", 3),
           called("t2", "Bash", {"command": "tg send <<'EOF'\nAll 12 pass.\nEOF"}, 4),
           answered("t2", "777", 5))
    outbox_record(chat, "alice", "All 12 pass.", 777)

    open_page(desk, chat)

    events = feed_events(chat)
    assert [(e["kind"], e.get("title")) for e in events if e["kind"] == "step"] == [("step", "Ran `npm test`")]
    (answer,) = shown(chat, "assistant_message")
    assert (answer["markdown"], answer["msg_id"]) == ("All 12 pass.", "777")
    (question,) = shown(chat, "user_message")
    assert (question["text"], question["source"]) == ("run the tests", "telegram")
    assert "SECRET PLAN" not in json.dumps(events)
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)


def test_new_entries_and_answers_follow_while_the_page_reads(r, desk, chat):
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    open_page(desk, chat)
    chat.puts.clear()

    append(path, called("t1", "Read", {"file_path": "/home/ada/workspaces/alice/app.js"}, 1))
    chat.on_tick(desk, time.time())
    append(path, answered("t1", "const x = 1;", 2))
    outbox_record(chat, "alice", "Done.", 812)
    outbox_record(chat, "alice", "Done, edited.", 812, kind="edit")
    chat.on_tick(desk, time.time())

    steps = shown(chat, "step")
    assert [(s["title"], s["status"]) for s in steps] == [("Read `~/workspaces/alice/app.js`", "running"),
                                                         ("Read `~/workspaces/alice/app.js`", "ok")]
    assert len({s["key"] for s in steps}) == 1
    assert [e["kind"] for e in feed_events(chat) if "markdown" in e] == ["assistant_message", "message_edited"]


SECRETS = ("ANTHROPIC_API_KEY=sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123\n"
           "Authorization: Bearer abc.def-ghi\n"
           "password: hunter2\n"
           "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U\n"
           "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----\n")


def test_secrets_in_a_result_are_masked(chat):
    events, steps = chat.events, chat.events.StepBook()
    events.from_entry(called("t1", "Bash", {"command": "printenv; cat notes"}, 1), steps)
    (step,) = events.from_entry(answered("t1", SECRETS, 2), steps)

    result = step["result_preview"]
    for secret in ("sk-ant-api03", "abc.def-ghi", "hunter2", "eyJhbGci", "b3BlbnNzaC1rZXkt"):
        assert secret not in result
    assert result.count("•••") >= 5


def test_a_secret_across_the_2_kb_cut_is_masked_before_the_cut(chat):
    """Masking runs on the whole text; a cut through the key would leave half of it unmatched."""
    events, steps = chat.events, chat.events.StepBook()
    events.from_entry(called("t1", "Bash", {"command": "env"}, 1), steps)
    padding = "x" * (events.RESULT_MAX - 20)
    (step,) = events.from_entry(answered("t1", f"{padding} key sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ", 2), steps)

    assert "ABCDEFGH" not in step["result_preview"] and "sk-ant" not in step["result_preview"]
    assert len(step["result_preview"]) <= events.RESULT_MAX


@pytest.mark.parametrize("name, data", [("Read", {"file_path": "/home/ada/.ssh/id_ed25519"}),
                                        ("Bash", {"command": "cat .env"}),
                                        ("Bash", {"command": "cat ~/.claude/channels/telegram/.env"}),
                                        ("Read", {"file_path": "/srv/app/credentials.json"})])
def test_a_file_that_may_hold_secrets_shows_no_result(chat, name, data):
    events, steps = chat.events, chat.events.StepBook()
    events.from_entry(called("t1", name, data, 1), steps)
    (step,) = events.from_entry(answered("t1", "AKIA… what the file holds", 2), steps)

    assert step["result_preview"] == "[hidden: may contain secrets]"


def test_writing_a_secrets_file_hides_what_was_written_too(chat):
    events, steps = chat.events, chat.events.StepBook()
    (call,) = events.from_entry(called("t1", "Write", {"file_path": "/w/.env.local", "content": "KEY=plain-value"}, 1),
                                steps)
    (step,) = events.from_entry(answered("t1", "File created", 2), steps)

    assert call["input_preview"] == step["input_preview"] == "[hidden: may contain secrets]"
    assert "plain-value" not in json.dumps([call, step])


@pytest.mark.parametrize("token", ["ghp_" + "a1B2" * 9, "gho_" + "c3D4" * 9, "ghu_" + "e5F6" * 9, "ghs_" + "g7H8" * 9,
                                   "github_pat_11ABCDEFG0" + "x_Y9" * 15, "xoxb-1234567890-0987654321-AbCdEfGhIjKl",
                                   "xoxp-1234567890-0987654321-AbCdEf", "AKIAIOSFODNN7EXAMPLE", "7123456789:AAF" + "q1W2" * 8])
def test_a_token_is_masked_with_no_name_before_it(chat, token):
    """git remote -v, an env dump with odd names, a pasted config."""
    assert chat.events.mask(f"echo {token}; git clone https://{token}@host/x") == "echo •••; git clone https://•••@host/x"


def test_a_bot_token_in_a_bot_api_address_is_masked_and_times_and_hashes_are_not(chat):
    token = "7123456789:AAF" + "q1W2" * 8
    assert chat.events.mask(f"curl https://api.telegram.org/bot{token}/getMe") == "curl https://api.telegram.org/bot•••/getMe"
    plain = "at 12:30:15 commit 3f2a9c1d AKIA ghp_short xoxb-1"
    assert chat.events.mask(plain) == plain


def test_a_subagent_is_one_step_however_much_it_did(r, desk, chat):
    """Its own transcript holds its 30 calls; the session's has the one that ran it."""
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    subagents = Path(alice.tail.dir) / "session" / "subagents"
    subagents.mkdir(parents=True)
    inner = [e for n in range(30) for e in (called(f"s{n}", "Grep", {"pattern": "x"}, n),
                                            answered(f"s{n}", "match", n))]
    append(subagents / "agent-1.jsonl", *inner)
    append(path, called("a1", "Task", {"description": "review the diff", "prompt": "Look at it"}, 1),
           *[{**e, "isSidechain": True} for e in inner[:4]],
           answered("a1", "Looks good.", 40))

    open_page(desk, chat)

    assert [s["title"] for s in shown(chat, "step")] == ["Ran agent `review the diff`"]


def test_a_jobs_transcript_in_the_same_folder_stays_out(r, desk, chat):
    """A claude -p run writes its own transcript, newer than the session's."""
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    append(path, called("t1", "Bash", {"command": "ls"}, 1), answered("t1", "a b", 2))
    job = Path(alice.tail.dir) / "job.jsonl"
    append(job, called("j1", "Bash", {"command": "job-only-command"}, 3), answered("j1", "job output", 4))
    os.utime(job, (time.time() + 60, time.time() + 60))

    open_page(desk, chat)
    append(job, called("j2", "Bash", {"command": "job-only-again"}, 5))
    chat.on_tick(desk, time.time())

    assert "job-only" not in json.dumps(feed_events(chat))
    assert [s["title"] for s in shown(chat, "step")] == ["Ran `ls`"]


def test_opening_and_reading_for_ten_minutes_never_wakes_a_sleeping_assistant(r, desk, chat):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    r.asleep.mark("alice")
    start = time.time()

    open_page(desk, chat, now=start)
    for minute in range(11):
        chat.feed_of(alice).open(start + 60 * minute, False, chat.later)  # the relay's chat_open, once a minute
        for second in range(0, 60, 5):
            chat.on_tick(desk, start + 60 * minute + second)

    assert r.asleep.marked("alice")
    assert alice.queue == [] and r.keystrokes == []
    assert {e["state"] for e in shown(chat, "status")} == {"asleep"}


def test_someone_who_never_opens_the_mini_app_has_nothing_on_the_relay(r, desk, chat):
    """A day of Telegram use, /clear included."""
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    for n in range(20):
        desk.inbound(channel(f"message {n}", msg_id=str(10 + n)))
        append(path, called(f"t{n}", "Bash", {"command": "date"}, n), answered(f"t{n}", "today", n))
        outbox_record(chat, "alice", f"answer {n}", 100 + n)
        chat.on_tick(desk, time.time())
    chat.after_wipe(alice, time.time(), set())

    assert [path for path, _ in chat.puts] == ["/chat/members"]


def test_new_chat_empties_the_outbox_and_tells_the_relay(r, desk, chat):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    outbox_record(chat, "alice", "old answer", 700)
    open_page(desk, chat)
    chat.puts.clear()

    chat.after_wipe(alice, time.time(), set())

    assert not chat.files.outbox("alice").exists()
    assert [e["kind"] for e in feed_events(chat)] == ["cleared"]


def test_the_page_follows_a_conversation_gone_back_to_though_a_clear_had_left_it(r, desk, chat):
    alice = desk.users["alice"]
    old = session_transcript(r, alice, "old.jsonl")
    open_page(desk, chat)
    chat.after_wipe(alice, time.time(), set())
    new = session_transcript(r, alice, "new.jsonl")
    open_page(desk, chat, backfill=False)
    feed = chat.feed_of(alice)
    assert feed.transcript == str(new)

    statusline(r, alice, old)
    chat.after_resume(alice, str(old))
    open_page(desk, chat, backfill=False)

    assert feed.transcript == str(old) and feed.left == {str(new)}


def test_seq_goes_on_after_a_restart_and_a_clear(r, desk, chat):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    open_page(desk, chat)
    last = feed_events(chat)[-1]["seq"]
    chat.after_wipe(alice, time.time(), set())

    restarted = chat.feed.Feed(alice)
    assert restarted.seq >= last + 1


def test_events_wait_for_the_relay_two_hundred_at_most(r, desk, chat, monkeypatch, capsys):
    """The oldest go; the page sees seq jump and reads the feed afresh."""
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    open_page(desk, chat)
    feed = chat._feeds["alice"]
    from multiclaude.router import relay_entrance

    def unreachable(url, token, body):
        raise OSError("relay down")

    monkeypatch.setattr(relay_entrance, "put", unreachable)
    for n in range(250):
        append(path, called(f"t{n}", "Bash", {"command": f"echo {n}"}, n % 3000), answered(f"t{n}", "ok", n % 3000))
    chat.on_tick(desk, time.time())

    assert len(feed.pending) == chat.feed.PENDING_MAX
    assert feed.pending[-1]["seq"] - feed.pending[0]["seq"] == chat.feed.PENDING_MAX - 1
    assert "chat event(s) dropped" in capsys.readouterr().err


def router_posts(r, text, chat_id=ALICE_CHAT):
    """What BotApi.call does with a message the router posts, before it goes (the tests' bot skips it)."""
    from multiclaude import addons
    params = {"chat_id": chat_id, "rich_message": {"blocks": r.telegram.rich_blocks(text)}}
    return addons.through("before_telegram_send", params, chat_id, "sendRichMessage")


def test_a_router_notice_shows_as_a_line_of_its_own_while_the_page_is_open(r, desk, chat):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    router_posts(r, "⚠️ Couldn't switch model: before the page opened")
    open_page(desk, chat)
    router_posts(r, "⚠️ Couldn't switch model: `nope` isn't one")
    chat._posting.on = True  # the 💬 copy of a message is no notice
    router_posts(r, "💬 hello")
    chat._posting.on = False
    router_posts(r, "Bob's notice", BOB_CHAT)
    chat.on_tick(desk, time.time())

    assert [e["text"] for e in shown(chat, "notice")] == ["⚠️ Couldn't switch model: `nope` isn't one"]


def test_a_router_notice_is_masked_like_a_step(r, desk, chat):
    """An approval question quotes the command it asks about, a sign-in notice its link."""
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    router_posts(r, "🔐 Claudique wants to run:\n\n`curl -H 'Authorization: Bearer abc.def-ghi' https://api.test`")
    router_posts(r, "🔑 Sign in to drive:\nhttps://auth.test/login?token=s3cr3t-value")
    chat.on_tick(desk, time.time())

    notices = [e["text"] for e in shown(chat, "notice")]
    assert len(notices) == 2 and all("•••" in text for text in notices)
    assert "abc.def-ghi" not in "".join(notices) and "s3cr3t" not in "".join(notices)


def test_the_relay_hears_who_may_use_the_chat_when_users_json_changes(r, desk, chat):
    """Within a poll of the router's loop: it rereads users.json on every one."""
    chat.on_tick(desk, time.time())
    write_json(r.paths.USERS, {"alice": {"telegram_id": ALICE_CHAT, "display": "Alice", "role": "owner"}})
    desk.load_users()
    chat.on_tick(desk, time.time())

    assert [body["ids"] for path, body in chat.puts if path == "/chat/members"] == [[ALICE_CHAT, BOB_CHAT], [ALICE_CHAT]]


def test_while_people_try_it_out_only_they_may_use_it(r, desk, chat):
    write_json(r.paths.USERS, {"alice": {"telegram_id": ALICE_CHAT, "display": "Alice", "chat_beta": True},
                               "bob": {"telegram_id": BOB_CHAT, "display": "Bob"}})
    desk.load_users()
    chat.on_tick(desk, time.time())

    assert chat.puts[-1] == ("/chat/members", {"ids": [ALICE_CHAT]})


def test_older_history_reads_a_huge_transcript_a_window_at_a_time(r, desk, chat, monkeypatch):
    """A 300 MB transcript: the backfill and three scrolls up read at most 4 MB each, and
    the router's memory stays under 20 MB."""
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    with open(path, "wb") as f:
        f.truncate(290 * 1024 * 1024)  # a sparse start, so the test doesn't write it all
        f.seek(0, 2)
        f.write(b"\n")
        n = 0
        while f.tell() < 300 * 1024 * 1024:
            for entry in (called(f"t{n}", "Bash", {"command": f"step {n}"}, n % 3000),
                          answered(f"t{n}", "output line\n" * 60, n % 3000)):
                f.write(json.dumps(entry).encode() + b"\n")
            n += 1
    counted = []

    class Counting:
        def __init__(self, f):
            self.f = f

        def read(self, size=-1):
            data = self.f.read(size)
            counted[-1] += len(data)
            return data

        def __getattr__(self, name):
            return getattr(self.f, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

    monkeypatch.setattr(chat.files, "opener", lambda p, mode: Counting(open(p, mode)))

    tracemalloc.start()
    try:
        counted.append(0)
        built, cursor, _ = chat.feed.history(alice, str(path), os.path.getsize(path), None)
        for _ in range(3):
            assert cursor
            counted.append(0)
            older = chat.feed.older(alice, cursor)
            assert older["events"]
            cursor = older["cursor"]
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(built) == chat.feed.BACKFILL
    assert max(counted) <= 4 * 1024 * 1024, counted
    assert peak < 20 * 1024 * 1024


def test_a_huge_line_running_past_a_window_isnt_read_to_its_end(chat, tmp_path, monkeypatch):
    """A last line of 20 MB with no newline early on: the window's read stops soon past its end."""
    files, read = chat.files, []
    path = tmp_path / "t.jsonl"
    with open(path, "wb") as f:
        f.write(json.dumps(said("before", 1)).encode() + b"\n")
        f.write(b"x" * (20 * 1024 * 1024) + b"\n")

    def counting(p, mode):
        f = open(p, mode)
        real = f.read

        def read_counted(size=-1):
            data = real(size)
            read.append(len(data))
            return data
        f.read = read_counted
        return f

    monkeypatch.setattr(files, "opener", counting)
    window = 64 * 1024
    found = list(files.lines(path, 0, window))

    assert [line is None for _, _, line in found] == [False]
    assert sum(read) <= window + files.LINE_MAX + files.CHUNK


def test_history_goes_back_to_where_the_shown_events_start(r, desk, chat):
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    for n in range(80):
        append(path, called(f"t{n}", "Bash", {"command": f"step {n}"}, n), answered(f"t{n}", "ok", n))

    built, cursor, _ = chat.feed.history(alice, str(path), os.path.getsize(path), None)
    older = chat.feed.older(alice, cursor)

    assert [e["title"] for e in older["events"]] + [e["title"] for e in built] == [f"Ran `step {n}`" for n in range(80)]
    assert older["cursor"] is None


# --- tg's side: the outbox -----------------------------------------------------------------------

ALICE = {"ASSISTANT_USER": "alice"}


@pytest.fixture
def tg_chat(tg):
    """bin/tg with the chat add-in on."""
    write_json(tg.root / "config.json", {"addons": ["chat"], "chat": {"screen": True}})
    return tg


def outbox(tg, name="alice"):
    path = tg.root / "state" / "chat" / "outbox" / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_what_tg_sends_on_stdin_is_kept_exactly(tg_chat):
    """tg send <<'EOF' with 3,000 characters and a code block."""
    start = "Report:\n\n```python\nprint('hi')\n```\n"
    text = start + "a" * (3000 - len(start))
    tg_chat("send", stdin=text, env=ALICE)

    (record,) = outbox(tg_chat)
    assert (record["kind"], record["markdown"], record["chat"]) == ("send", text, "100")
    assert record["msg_id"] == str(tg_chat.api.next_id)


def test_text_from_a_command_and_a_file_are_kept_as_sent(tg_chat, tmp_path):
    """tg send "$(cat report.md)" and tg send --file x.png "caption"."""
    picture = tmp_path / "x.png"
    picture.write_bytes(b"\x89PNG" + b"0" * 96)
    tg_chat("send", "# Report\n\n- one\n- two", env=ALICE)
    tg_chat("send", "--file", str(picture), "caption", env=ALICE)

    first, second = outbox(tg_chat)
    assert first["markdown"] == "# Report\n\n- one\n- two"
    assert second["markdown"] == "caption"
    assert second["files"] == [{"name": "x.png", "size": 100, "mime": "image/png"}]


def test_questions_checklists_copy_buttons_and_edits_are_kept(tg_chat):
    tg_chat("send", "--copy", "npm test", "Run it", env=ALICE)
    tg_chat("ask", "Deploy now?", "Yes", "No", env=ALICE)
    tg_chat("checklist", "Packing", "socks", "charger", env=ALICE)
    tg_chat("edit", "501", "Run it, please", env=ALICE)

    kinds = [(r["kind"], r["markdown"], r["buttons"], r["copy"]) for r in outbox(tg_chat)]
    assert kinds == [("send", "Run it", [], ["npm test"]), ("ask", "Deploy now?", ["Yes", "No"], []),
                     ("checklist", "Packing", ["socks", "charger"], []), ("edit", "Run it, please", [], [])]
    assert outbox(tg_chat)[-1]["msg_id"] == "501"


def test_a_message_to_another_person_is_kept_with_where_it_went(tg_chat):
    write_json(tg_chat.root / "users.json", {"alice": {"telegram_id": "100", "display": "Alice"},
                                             "bob": {"telegram_id": "101", "display": "Bob"}})
    tg_chat("--chat", "bob", "send", "Hi Bob", env=ALICE)

    (record,) = outbox(tg_chat)
    assert record["chat"] == "101"


def test_an_outbox_that_cant_be_written_never_fails_the_send(tg_chat):
    """Here the outbox's folder is a file, which stops root as well as anyone."""
    (tg_chat.root / "state" / "chat").mkdir(parents=True)
    (tg_chat.root / "state" / "chat" / "outbox").write_text("not a folder")

    result = tg_chat("send", "still goes", env=ALICE)

    assert result.returncode == 0
    assert [m for m, _, _ in tg_chat.api.calls] == ["sendRichMessage"]
    assert "couldn't keep message" in result.stderr


def test_jobs_notify_and_scripts_keep_nothing(tg_chat):
    """A job's answer, and anything sent without an assistant behind it, isn't the conversation."""
    tg_chat("send", "from a job", env={**ALICE, "ASSISTANT_JOB": "1"})
    tg_chat("send", "from assistant notify", env={"ASSISTANT_USER": ""})

    assert outbox(tg_chat) == []


def test_the_outbox_turns_over_at_5_mb(tg_chat):
    folder = tg_chat.root / "state" / "chat" / "outbox"
    folder.mkdir(parents=True)
    (folder / "alice.jsonl").write_text("{}\n" * (5 * 1024 * 1024 // 3 + 1))

    tg_chat("send", "after the turn", env=ALICE)

    assert (folder / "alice.jsonl.1").stat().st_size >= 5 * 1024 * 1024
    assert [r["markdown"] for r in outbox(tg_chat)] == ["after the turn"]


# --- off -----------------------------------------------------------------------------------------

def test_while_the_add_in_is_off_tg_keeps_nothing(tg):
    tg("send", "hello", env=ALICE)

    assert not (tg.root / "state" / "chat").exists()


def test_with_the_screen_off_tg_keeps_nothing(tg):
    """The add-in on only for other add-ins' tabs: nothing of the conversation is kept."""
    write_json(tg.root / "config.json", {"addons": ["chat"]})
    tg("send", "hello", env=ALICE)

    assert outbox(tg) == []


def test_while_the_add_in_is_off_the_router_takes_no_chat_envelopes(r, desk, addons_on):
    addons_on()
    desk.relay_inbound(message())
    desk.relay_inbound({"type": "chat_open", "payload": {"user": ALICE_CHAT, "backfill": True}})

    assert desk.users["alice"].queue == [] and r.api_calls == []


def test_the_menu_button_opens_the_chat_while_it_is_on(r, desk, chat):
    from multiclaude.router import panel
    panel.set_menu_button()

    ((method, params),) = [c for c in r.api_calls if c[0] == "setChatMenuButton"]
    assert params["menu_button"]["text"] == "Chat"
    assert params["menu_button"]["web_app"]["url"] == "https://relay.test/app/?tab=chat"


def test_slash_chat_offers_a_button_that_opens_it(r, desk, chat):
    desk.inbound(channel("/chat"))

    (call,) = [p for m, p in r.api_calls if m == "sendRichMessage"]
    (button,) = call["reply_markup"]["inline_keyboard"][0]
    assert button["web_app"]["url"] == "https://relay.test/app/?tab=chat"
    assert desk.users["alice"].queue == []


# --- what other add-ins bring to the chat -------------------------------------------------

class Ext:
    """A stand-in add-in "ext" that extends the chat, recording what reaches it."""

    def __init__(self):
        self.__name__ = "multiclaude.addons.ext"
        self.messages, self.stops = [], []
        self.takes = True
        self.assists, self.assist_answer = [], {"text": "Goal: an English brief."}
        self.tab_actions, self.more_tabs = [], []
        self.tab_answer = {"text": "started"}
        self.only_for = None  # the people it offers its tabs, models and actions; None: everyone

    def offers(self, user):
        return self.only_for is None or user.name in self.only_for

    def chat_tabs(self, user):
        return [{"id": "runs", "title": "Runs"}, *self.more_tabs] if self.offers(user) else []

    def chat_models(self, user):
        return [{"id": "m1", "label": "Model One", "hint": "free", "group": "Elsewhere", "badge": "free"}] \
            if self.offers(user) else []

    def chat_actions(self, user):
        return [{"id": "launch", "label": "Launch", "template": "/go {what} {note}",
                 "form": [{"name": "what", "type": "textarea", "assist": {"label": "✨ Improve"}},
                          {"name": "note", "type": "textarea"}]}] if self.offers(user) else []

    def chat_message(self, user, target, text, client_id):
        self.messages.append((user.name, target, text, client_id))
        return self.takes

    def chat_stop(self, user, target):
        self.stops.append((user.name, target))

    def chat_tab_action(self, user, action, values):
        self.tab_actions.append((user.name, action, values))
        if isinstance(self.tab_answer, Exception):
            raise self.tab_answer
        return self.tab_answer

    def chat_assist(self, user, action, field, values):
        self.assists.append((user.name, action, field, values))
        return self.assist_answer

    def chat_backfill(self, user):
        return [{"kind": "model_message", "key": "ext:old", "ts": "2026-11-14T09:00:00.000Z", "target": "ext:m1",
                 "markdown": "an earlier answer", "done": True}]


@pytest.fixture
def ext(r, chat, monkeypatch):
    """The stand-in add-in on, next to the chat."""
    from multiclaude import addons
    fake = Ext()
    real = addons._module
    monkeypatch.setattr(addons, "ALL", (*addons.ALL, "ext"))
    monkeypatch.setattr(addons, "_module", lambda name: fake if name == "ext" else real(name))
    write_json(r.paths.CONFIG, {"addons": ["chat", "ext"], "chat": {"screen": True}})
    return fake


def test_an_add_ins_tabs_models_and_actions_are_in_the_settings(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)

    (settings,) = shown(chat, "settings")
    assert settings["tabs"] == [{"id": "ext:runs", "title": "Runs", "addon": "ext", "module": "addons/ext/tab.js"}]
    assert settings["models"] == [{"target": "ext:m1", "label": "Model One", "hint": "free", "group": "Elsewhere",
                                   "badge": "free"}]
    assert [(a["id"], a["template"]) for a in settings["actions"]] == [("ext:launch", "/go {what} {note}")]


def test_with_the_add_in_off_the_chat_offers_none_of_it(r, desk, chat):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)

    (settings,) = shown(chat, "settings")
    assert (settings["tabs"], settings["models"], settings["actions"]) == ([], [], [])


def test_a_message_to_a_target_goes_to_its_add_in_and_not_the_assistant(r, desk, chat, ext):
    """Checked like any message, then no copy in the DM, no Inbound, nothing woken."""
    alice = desk.users["alice"]
    session_transcript(r, alice)
    r.asleep.mark("alice")
    open_page(desk, chat)
    desk.relay_inbound(message("hi there", target="ext:m1"))
    desk.relay_inbound(message("hi there", target="ext:m1"))  # a retry
    chat.on_tick(desk, time.time())

    assert ext.messages == [("alice", "ext:m1", "hi there", CID)]
    assert alice.queue == [] and dm_copies(r) == [] and r.asleep.marked("alice")
    (mine,) = shown(chat, "user_message")
    assert (mine["target"], mine["text"]) == ("ext:m1", "hi there")
    assert shown(chat, "notice") == []


def test_a_target_nobody_takes_says_so(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.takes = False
    desk.relay_inbound(message("hello", target="ext:m1"))
    desk.relay_inbound(message("hello", client_id=OTHER_CID, target="gone:m2"))
    chat.on_tick(desk, time.time())

    assert [e["text"] for e in shown(chat, "notice")] == ["That model isn't available now."] * 2
    assert desk.users["alice"].queue == []


def test_a_message_signed_long_ago_doesnt_reach_a_target_either(r, desk, chat, ext):
    """The same checks as any message."""
    now = time.time()
    desk.relay_inbound(message("late", target="ext:m1", signed_at=now - 2 * 3600, queued_at=now))
    desk.relay_inbound(message("odd", client_id=OTHER_CID, target="../etc"))

    assert ext.messages == []


def test_stop_with_a_target_stops_that_add_ins_answer(r, desk, chat, ext):
    alice = desk.users["alice"]
    alice.turn.busy = True
    desk.relay_inbound(message("/stop", target="ext:m1"))

    assert ext.stops == [("alice", "ext:m1")]
    assert not alice.stop_requested and ext.messages == []


def test_an_add_ins_events_reach_the_open_page_and_its_backfill(r, desk, chat, ext, capsys):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    assert chat.feed_add(alice, {"kind": "model_message", "key": "ext:1", "markdown": "x", "done": False}) is False
    assert not chat.is_open(alice)
    open_page(desk, chat)
    assert chat.is_open(alice)
    assert chat.feed_add(alice, {"kind": "model_message", "key": "ext:1", "ts": "2026-11-14T10:00:00.000Z",
                                 "target": "ext:m1", "markdown": "Hel", "done": False})
    assert chat.feed_add(alice, {"kind": "addon_state", "addon": "ext", "state": {"runs": []}})
    assert chat.feed_add(alice, {"kind": "status", "target": "ext:m1", "state": "running", "text": "Loading the model…"})
    assert not chat.feed_add(alice, {"kind": "addon_state", "addon": "ext", "state": {"big": "x" * 70_000}})
    with pytest.raises(ValueError):
        chat.feed_add(alice, {"kind": "assistant_message", "markdown": "pretending"})
    chat.on_tick(desk, time.time())

    kinds = [(e["kind"], e.get("key") or e.get("addon") or e.get("target")) for e in feed_events(chat)
             if e["kind"] in ("model_message", "addon_state") or e.get("target")]
    assert kinds == [("model_message", "ext:old"), ("model_message", "ext:1"), ("addon_state", "ext"),
                     ("status", "ext:m1")]
    assert all(e["seq"] for e in feed_events(chat))
    assert "over 65536 bytes; left out" in capsys.readouterr().err


def assist(text="look at the repo", client_id=CID, **extra):
    return message(text, client_id=client_id, kind="assist", action="ext:launch", field="what",
                   values={"what": text, "private": False}, **extra)


def test_a_form_field_is_improved_by_the_add_in_that_brings_it_never_by_the_assistant(r, desk, chat, ext):
    """The button shows while the add-in has chat_assist; a press reaches it, not the assistant."""
    alice = desk.users["alice"]
    session_transcript(r, alice)
    open_page(desk, chat)
    (settings,) = shown(chat, "settings")
    assert settings["assist"] == ["ext"]

    desk.relay_inbound(assist())
    desk.relay_inbound(assist())  # a retry
    chat.on_tick(desk, time.time())

    assert ext.assists == [("alice", "launch", "what", {"what": "look at the repo", "private": False})]
    (result,) = shown(chat, "assist_result")
    assert (result["client_id"], result["text"]) == (CID, "Goal: an English brief.")
    assert alice.queue == [] and dm_copies(r) == [] and shown(chat, "user_message") == []


def test_an_add_in_that_cant_improve_it_leaves_the_text_and_says_why(r, desk, chat, ext):
    """The page keeps the person's text and shows the reason."""
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.assist_answer = {"error": "the gateway timed out"}
    desk.relay_inbound(assist())
    chat._assisting.take("alice")
    desk.relay_inbound(assist(client_id=OTHER_CID))
    chat.on_tick(desk, time.time())

    assert [r["error"] for r in shown(chat, "assist_result")] == ["the gateway timed out",
                                                                  "one at a time: the last one is still being improved"]


@pytest.fixture
def twin(r, chat, ext, monkeypatch):
    """A second stand-in add-in, "twin", offering the same hooks with the same action and model ids as ext."""
    from multiclaude import addons
    fake = Ext()
    fake.__name__ = "multiclaude.addons.twin"
    real = addons._module
    monkeypatch.setattr(addons, "ALL", (*addons.ALL, "twin"))
    monkeypatch.setattr(addons, "_module", lambda name: fake if name == "twin" else real(name))
    write_json(r.paths.CONFIG, {"addons": ["chat", "ext", "twin"], "chat": {"screen": True}})
    return fake


def test_a_request_message_or_stop_reaches_only_the_add_in_it_names(r, desk, chat, ext, twin):
    """Two add-ins with the same action and model ids: what names ext never runs twin's hook."""
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    desk.relay_inbound(message("review", kind="tab_action", action="ext:review", values={"repo": "a/b"}))
    desk.relay_inbound(assist(client_id=OTHER_CID))
    desk.relay_inbound(message("hi", client_id="2d1b5e40-7f6c-4e3d-9a0b-9c8d7e6f5a41", target="ext:m1"))
    chat.on_tick(desk, time.time())
    desk.relay_inbound(message("/stop", client_id="3e2c6f51-8a7d-4f4e-8b1c-ad9e8f7a6b52", target="ext:m1"))
    chat.on_tick(desk, time.time())

    assert [a for _, a, _ in ext.tab_actions] == ["review"] and [a[1] for a in ext.assists] == ["launch"]
    assert [m[1] for m in ext.messages] == ["ext:m1"]
    assert (twin.tab_actions, twin.assists, twin.messages, twin.stops) == ([], [], [], [])
    assert {r["client_id"]: r["text"] for r in shown(chat, "assist_result")} == {
        CID: "started", OTHER_CID: "Goal: an English brief."}


def test_an_add_in_hears_only_from_those_it_offers_its_tabs_models_and_actions(r, desk, chat, ext, capsys):
    """Bob names the tab, action and model ext offers Alice alone: none of it reaches ext; Alice's does."""
    ext.only_for = {"alice"}
    for chat_id in (BOB_CHAT, ALICE_CHAT):
        desk.relay_inbound(message("go", chat=chat_id, kind="tab_action", action="ext:review", values={}))
        desk.relay_inbound(assist(chat=chat_id, client_id=OTHER_CID))
        desk.relay_inbound(message("hi", chat=chat_id, client_id=THIRD_CID, target="ext:m1"))
        desk.relay_inbound(message("/stop", chat=chat_id, client_id=FOURTH_CID, target="ext:m1"))

    assert [who for who, _, _ in ext.tab_actions] == ["alice"] and [a[0] for a in ext.assists] == ["alice"]
    assert [m[0] for m in ext.messages] == ["alice"] and ext.stops == [("alice", "ext:m1")]
    assert capsys.readouterr().err.count("isn't offered to them; dropped") == 4
    assert desk.users["bob"].queue == []


def test_a_field_without_the_assist_button_or_a_model_not_listed_reaches_no_add_in(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    desk.relay_inbound(message("x", kind="assist", action="ext:launch", field="note", values={"note": "x"}))
    desk.relay_inbound(message("hi", client_id=OTHER_CID, target="ext:m9"))
    chat.on_tick(desk, time.time())

    assert ext.assists == [] and ext.messages == []
    assert [x["error"] for x in shown(chat, "assist_result")] == ["that add-in can't do it now"]
    assert [e["text"] for e in shown(chat, "notice")] == ["That model isn't available now."]


def test_without_an_add_in_that_assists_there_is_no_button_and_a_request_goes_nowhere(r, desk, chat):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    desk.relay_inbound(assist())
    desk.relay_inbound(message("odd", client_id=OTHER_CID, kind="assist", action="ext:launch", field="../x", values={}))
    chat.on_tick(desk, time.time())

    assert shown(chat, "settings")[0]["assist"] == []
    assert [r["error"] for r in shown(chat, "assist_result")] == ["that add-in can't do it now"]
    assert desk.users["alice"].queue == []


def test_a_tab_names_its_own_module_and_its_requests_reach_its_add_in(r, desk, chat, ext):
    """A tab module's api.request: a chat message of kind tab_action, to chat_tab_action alone."""
    ext.more_tabs = [{"id": "lists", "title": "Lists", "module": "lists.js"}, {"id": "odd", "title": "Odd", "module": "../x.js"}]
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    assert [t["module"] for t in shown(chat, "settings")[0]["tabs"]] == [
        "addons/ext/tab.js", "addons/ext/lists.js", "addons/ext/tab.js"]

    desk.relay_inbound(message("review", kind="tab_action", action="ext:review", values={"repo": "a/b", "branch": "main"}))
    chat.on_tick(desk, time.time())

    assert ext.tab_actions == [("alice", "review", {"repo": "a/b", "branch": "main"})]
    assert [(r["client_id"], r["text"]) for r in shown(chat, "assist_result")] == [(CID, "started")]
    assert desk.users["alice"].queue == []


def park_runs(chat, monkeypatch, parked):
    """Hold each request's background run in parked, to run by hand; other background work goes at once."""
    monkeypatch.setattr(chat, "later", lambda fn, *args: parked.append(lambda: fn(*args)) if fn.__name__ == "run_request"
                        else fn(*args))


def tab_request(client_id=CID):
    return message("go", client_id=client_id, kind="tab_action", action="ext:review", values={})


def test_a_tab_answer_may_carry_json_data_and_text_defaults_to_ok(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = {"text": "done", "data": {"a": [1, 2]}}
    desk.relay_inbound(tab_request())
    ext.tab_answer = {"data": [1, "x", None]}
    desk.relay_inbound(tab_request(OTHER_CID))
    ext.tab_answer = {"text": "plain"}
    desk.relay_inbound(tab_request("2d1b5e40-7f6c-4e3d-9a0b-9c8d7e6f5a41"))
    chat.on_tick(desk, time.time())

    first, second, third = shown(chat, "assist_result")
    assert (first["text"], first["data"]) == ("done", {"a": [1, 2]})
    assert (second["text"], second["data"]) == ("ok", [1, "x", None])
    assert "data" not in third and third["text"] == "plain"


def test_an_answer_waiting_for_the_relay_survives_a_backfill_that_starts_before_it_is_put(r, desk, chat, ext):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    open_page(desk, chat)
    feed = chat.feed_of(alice)
    feed.add({"kind": "assist_result", "client_id": CID, "action": "ext:review", "text": "done", "data": {"a": 1}})
    desk.relay_inbound({"type": "chat_open", "payload": {"user": ALICE_CHAT, "backfill": True}})  # before any put
    chat.on_tick(desk, time.time())

    [answer] = shown(chat, "assist_result")
    assert (answer["client_id"], answer["data"]) == (CID, {"a": 1})


def test_a_backfill_is_built_without_the_feeds_lock_and_what_came_meanwhile_follows_it(r, desk, chat, ext):
    """Reading 4 MB and asking other add-ins takes a while: an add-in's event (or a message, a notice)
    meanwhile doesn't wait for it, and goes on the page after it."""
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    append(path, called("t1", "Bash", {"command": "ls"}, 1), answered("t1", "a b", 2))
    waited = []

    def backfill_meanwhile(user):
        event = {"kind": "model_message", "key": "ext:new", "ts": stamp(0), "target": "ext:m1", "markdown": "meanwhile",
                 "done": True}
        added = threading.Thread(target=chat.feed_add, args=(alice, event))
        added.start()
        added.join(timeout=2)
        waited.append(added.is_alive())
        return []

    ext.chat_backfill = backfill_meanwhile
    open_page(desk, chat)

    assert waited == [False]
    (body,) = [b for p, b in chat.puts if p == f"/chat/{ALICE_CHAT}" and b["replace"]]
    assert [e.get("title") or e.get("markdown") for e in body["events"] if e["kind"] in ("step", "model_message")] == [
        "Ran `ls`", "meanwhile"]


def test_a_clear_while_a_backfill_is_built_leaves_the_old_conversation_off_the_page(r, desk, chat, ext):
    alice = desk.users["alice"]
    old = session_transcript(r, alice)
    append(old, called("t1", "Bash", {"command": "old-step"}, 1), answered("t1", "ok", 2))

    cleared = []

    def clear_meanwhile(user):
        if not cleared:
            cleared.append(True)
            new = session_transcript(r, alice, "new.jsonl")
            append(new, called("t2", "Bash", {"command": "new-step"}, 3), answered("t2", "ok", 4))
            chat.after_wipe(alice, None, None)
        return []

    ext.chat_backfill = clear_meanwhile
    open_page(desk, chat)
    append(old, called("t3", "Bash", {"command": "old-again"}, 5))
    chat.on_tick(desk, time.time())

    assert "old-" not in json.dumps(feed_events(chat))
    assert [s["title"] for s in shown(chat, "step")] == ["Ran `new-step`"]


def test_data_is_kept_when_it_is_falsy_and_dropped_from_an_error(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = {"data": None}
    desk.relay_inbound(tab_request())
    ext.tab_answer = {"error": "no", "data": {"x": 1}}
    desk.relay_inbound(tab_request(OTHER_CID))
    chat.on_tick(desk, time.time())

    first, second = shown(chat, "assist_result")
    assert first["text"] == "ok" and first["data"] is None
    assert second["error"] == "no" and "data" not in second and "text" not in second


def test_an_answer_over_reply_max_becomes_an_error_and_the_log_never_holds_the_data(r, desk, chat, ext, capsys):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = {"text": "t", "data": "SECRETDATA" * 30_000}
    desk.relay_inbound(tab_request())
    chat.on_tick(desk, time.time())

    (result,) = shown(chat, "assist_result")
    assert result["error"] == "answer too large" and "data" not in result and "text" not in result
    err = capsys.readouterr().err
    assert "ext:review" in err and "SECRETDATA" not in err


def test_an_answer_one_byte_under_reply_max_passes_whole(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    event = {"kind": "assist_result", "client_id": CID, "action": "ext:review", "field": None, "text": "ok", "data": ""}
    room = chat.REPLY_MAX - 1 - len(json.dumps(event, ensure_ascii=False).encode())
    ext.tab_answer = {"data": "é" * (room // 2) + "x" * (room % 2)}  # 2-byte characters count as bytes
    desk.relay_inbound(tab_request())
    chat.on_tick(desk, time.time())

    (result,) = shown(chat, "assist_result")
    bare = {k: v for k, v in result.items() if k not in ("seq", "at")}
    assert len(json.dumps(bare, ensure_ascii=False).encode()) == chat.REPLY_MAX - 1
    assert "error" not in result and result["data"].startswith("é")


def test_data_that_is_not_json_is_an_error_not_a_crash(r, desk, chat, ext, capsys):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = {"text": "t", "data": {1, 2}}
    desk.relay_inbound(tab_request())
    chat.on_tick(desk, time.time())

    (result,) = shown(chat, "assist_result")
    assert result["error"] == "answer not JSON" and "data" not in result
    assert "ext:review" in capsys.readouterr().err
    assert chat._tab_actions.running.get("alice", 0) == 0


@pytest.mark.parametrize("data", [float("nan"), {"a": [1, float("inf")]}, {"a": -float("inf")}])
def test_nan_and_infinity_in_data_are_an_error_since_they_are_not_json(r, desk, chat, ext, data):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = {"data": data}
    desk.relay_inbound(tab_request())
    chat.on_tick(desk, time.time())

    (result,) = shown(chat, "assist_result")
    assert result["error"] == "answer not JSON" and "data" not in result
    assert "NaN" not in json.dumps(chat.puts) and "Infinity" not in json.dumps(chat.puts)


def test_data_nested_too_deep_is_an_error_not_silence(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    deep = []
    for _ in range(200_000):
        deep = [deep]
    ext.tab_answer = {"data": deep}
    desk.relay_inbound(tab_request())
    chat.on_tick(desk, time.time())

    (result,) = shown(chat, "assist_result")
    assert result["error"] == "answer not JSON" and chat._tab_actions.running.get("alice", 0) == 0


def test_four_tab_requests_run_at_once_a_fifth_is_refused_and_each_finish_frees_a_place(r, desk, chat, ext, monkeypatch):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    parked = []
    park_runs(chat, monkeypatch, parked)
    cids = [f"{n}c0a4d3f-6e5b-4d2c-8f9a-8b7c6d5e4f30" for n in range(1, 7)]
    for cid in cids[:5]:
        desk.relay_inbound(tab_request(cid))
    chat.on_tick(desk, time.time())

    assert len(parked) == 4
    (refused,) = shown(chat, "assist_result")
    assert (refused["client_id"], refused["error"]) == (cids[4], "too many requests")
    parked.pop(0)()
    desk.relay_inbound(tab_request(cids[5]))
    chat.on_tick(desk, time.time())
    assert len(parked) == 4 and len(shown(chat, "assist_result")) == 2
    for run in list(parked):
        run()
    assert chat._tab_actions.running.get("alice", 0) == 0


def test_a_failing_add_in_frees_its_place(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = RuntimeError("boom")
    for n in range(6):
        desk.relay_inbound(tab_request(f"{n}d0a4d3f-6e5b-4d2c-8f9a-8b7c6d5e4f30"))
    chat.on_tick(desk, time.time())

    assert [x["error"] for x in shown(chat, "assist_result")] == ["that add-in can't do it now"] * 6
    assert chat._tab_actions.running.get("alice", 0) == 0


def test_a_tab_request_does_not_block_an_assist_and_assist_stays_one_at_a_time(r, desk, chat, ext, monkeypatch):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    parked = []
    park_runs(chat, monkeypatch, parked)
    desk.relay_inbound(assist())
    desk.relay_inbound(tab_request(OTHER_CID))
    desk.relay_inbound(assist(client_id="3e1b5e40-7f6c-4e3d-9a0b-9c8d7e6f5a41"))
    chat.on_tick(desk, time.time())

    assert len(parked) == 2
    (refused,) = shown(chat, "assist_result")
    assert refused["error"] == "one at a time: the last one is still being improved"


def test_a_page_that_opens_later_is_never_handed_an_old_answers_data(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    ext.tab_answer = {"data": {"big": [1, 2, 3]}}
    desk.relay_inbound(tab_request())
    chat.on_tick(desk, time.time())
    assert len(shown(chat, "assist_result")) == 1

    chat.puts.clear()
    desk.relay_inbound({"type": "chat_open", "payload": {"user": ALICE_CHAT, "backfill": True}})
    chat.on_tick(desk, time.time() + 1)
    assert [e for e in shown(chat) if e["kind"] == "assist_result"] == []


def test_one_put_holds_only_what_the_relay_takes_and_the_rest_goes_next(r, desk, chat, monkeypatch):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    open_page(desk, chat)
    feed = chat.feed_of(alice)
    monkeypatch.setattr(chat.feed, "PUT_BATCH_MAX", 5_000)
    feed.putting = True  # the relay is busy: events queue up
    for n in range(6):
        feed.add({"kind": "assist_result", "client_id": f"c{n}", "action": "ext:a", "field": None, "text": "ok",
                  "data": "x" * 2_000})
    feed.putting = False
    chat.puts.clear()
    feed.replace = True
    for tick in range(10):  # each tick of the router puts one batch
        feed.flush(time.time() + tick + 1, chat.later)

    bodies = [b for _, b in chat.puts]
    assert len(bodies) >= 3 and all(len(json.dumps(b)) <= 5_000 + 200 for b in bodies)
    assert [b["replace"] for b in bodies] == [True] + [False] * (len(bodies) - 1)
    assert [e["client_id"] for b in bodies for e in b["events"] if e["kind"] == "assist_result"] == [f"c{n}" for n in range(6)]
    assert feed.pending == []


def test_a_single_event_over_the_batch_limit_still_goes_alone(r, desk, chat, monkeypatch):
    alice = desk.users["alice"]
    session_transcript(r, alice)
    open_page(desk, chat)
    feed = chat.feed_of(alice)
    monkeypatch.setattr(chat.feed, "PUT_BATCH_MAX", 100)
    chat.puts.clear()
    feed.add({"kind": "assist_result", "client_id": "c0", "action": "ext:a", "field": None, "text": "ok", "data": "x" * 2_000})
    feed.flush(time.time() + 1, chat.later)
    assert [len(b["events"]) for _, b in chat.puts] == [1]


# --- the file channel: an add-in's file for one person, through the relay's R2 bucket -----------------

def test_put_file_puts_the_bytes_for_that_person_and_gives_a_key(chat, desk, tmp_path, monkeypatch):
    from multiclaude.router import relay_entrance
    sent = []
    monkeypatch.setattr(relay_entrance, "put_file", lambda url, token, path, content_type: sent.append(
        (url.removeprefix("https://relay.test"), token, Path(path).read_bytes(), content_type)))
    picture = tmp_path / "snap.jpg"
    picture.write_bytes(b"\xff\xd8jpeg")

    key = chat.put_file(desk.users["alice"], "printer", picture, "image/jpeg")

    assert key is not None and len(key) == 32 and set(key) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
    [(path, token, body, content_type)] = sent
    assert path == f"/chat/files/printer/{key}?reader={ALICE_CHAT}"
    assert (token, body, content_type) == (RELAY["relay_token"], b"\xff\xd8jpeg", "image/jpeg")


def test_put_file_refuses_without_asking_the_relay(chat, desk, tmp_path, monkeypatch):
    from multiclaude.router import relay_entrance
    sent = []
    monkeypatch.setattr(relay_entrance, "put_file", lambda *a: sent.append(a))
    big = tmp_path / "big.bin"
    with open(big, "wb") as f:
        f.truncate(8 * 1024 * 1024 + 1)
    small = tmp_path / "x.html"
    small.write_bytes(b"<p>")
    alice = desk.users["alice"]
    assert chat.put_file(alice, "printer", big, "application/octet-stream") is None
    assert chat.put_file(alice, "printer", small, "text/html") is None
    assert chat.put_file(alice, "Bad Name", small, "image/png") is None
    assert chat.put_file(alice, "printer", tmp_path / "missing.png", "image/png") is None
    assert sent == []


def test_put_file_is_none_when_the_relay_refuses_or_is_missing(chat, desk, tmp_path, monkeypatch, caplog):
    from multiclaude.router import relay_entrance
    picture = tmp_path / "p.png"
    picture.write_bytes(b"\x89PNG")

    def refuse(*a):
        raise OSError("HTTP Error 503")
    monkeypatch.setattr(relay_entrance, "put_file", refuse)
    assert chat.put_file(desk.users["alice"], "printer", picture, "image/png") is None
    monkeypatch.setattr(relay_entrance, "settings", lambda: {})
    assert chat.put_file(desk.users["alice"], "printer", picture, "image/png") is None


def test_relay_put_file_streams_with_its_length(tmp_path):
    """relay_entrance.put_file sends the file as the body with Content-Length, the bearer and the type."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from multiclaude.router import relay_entrance
    got = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_PUT(self):
            got.update(path=self.path, auth=self.headers["Authorization"], type=self.headers["Content-Type"],
                       length=self.headers["Content-Length"], body=self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(201)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    path = tmp_path / "a.png"
    path.write_bytes(b"\x89PNG" * 1000)
    relay_entrance.put_file(f"http://127.0.0.1:{server.server_address[1]}/chat/files/x/k", "tok", path, "image/png")
    server.shutdown()
    assert got == {"path": "/chat/files/x/k", "auth": "Bearer tok", "type": "image/png", "length": "4000",
                   "body": b"\x89PNG" * 1000}


# --- the chat screen off, as it is unless config.json turns it on: the tabs other add-ins bring stay ---

@pytest.fixture
def hidden(r, chat, ext):
    """The chat add-in and the stand-in add-in on, with the chat screen off."""
    write_json(r.paths.CONFIG, {"addons": ["chat", "ext"]})
    return chat


def test_with_the_screen_off_the_button_stays_the_panels_and_help_names_no_chat(r, desk, hidden):
    from multiclaude.router import panel
    panel.set_menu_button()

    ((_, params),) = [c for c in r.api_calls if c[0] == "setChatMenuButton"]
    assert (params["menu_button"]["text"], params["menu_button"]["web_app"]["url"]) == ("Panel", "https://relay.test/app/")
    assert hidden.help_info(desk.users["alice"], "Telegram") == {}


def test_with_the_screen_off_slash_chat_is_no_command_of_the_add_in(r, desk, hidden):
    msg = r.messages.parse(channel("/chat"))
    assert hidden.on_message(desk.users["alice"], msg, time.time()) is False


def test_with_the_screen_off_a_message_from_the_page_reaches_no_one(r, desk, hidden, ext):
    alice = desk.users["alice"]
    desk.relay_inbound(message("hello"))
    desk.relay_inbound(message("hi there", client_id=OTHER_CID, target="ext:m1"))

    assert alice.queue == [] and dm_copies(r) == [] and ext.messages == []


def test_with_the_screen_off_a_tabs_request_still_reaches_its_add_in(r, desk, hidden, ext):
    desk.relay_inbound(message("review", kind="tab_action", action="ext:review", values={"repo": "a/b"}))

    assert ext.tab_actions == [("alice", "review", {"repo": "a/b"})]
    assert desk.users["alice"].queue == []


def test_with_the_screen_off_the_feed_carries_the_tabs_and_none_of_the_conversation(r, desk, hidden):
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    append(path, {"type": "user", "message": {"role": "user", "content": "a secret plan"}, "timestamp": "2026-11-14T09:00:00Z"})
    outbox_record(hidden, "alice", "an answer", 77)
    open_page(desk, hidden)

    append(path, {"type": "user", "message": {"role": "user", "content": "a later plan"}, "timestamp": "2026-11-14T09:01:00Z"})
    outbox_record(hidden, "alice", "a later answer", 78)
    hidden.on_tick(desk, time.time())  # the page still reads: nothing it follows comes either

    (settings,) = shown(hidden, "settings")
    assert settings["screen"] is False and settings["tabs"][0]["id"] == "ext:runs"
    assert {e["kind"] for e in feed_events(hidden)} == {"settings"}
    carried = json.dumps(feed_events(hidden))
    for words in ("secret", "an answer", "later", "an earlier answer"):  # the last is the stand-in add-in's backfill
        assert words not in carried


def test_with_the_screen_off_an_add_in_may_put_its_tabs_state_but_no_model_message(r, desk, hidden):
    alice = desk.users["alice"]
    open_page(desk, hidden)

    assert hidden.feed_add(alice, {"kind": "addon_state", "addon": "ext", "state": {"printing": True}}) is True
    assert hidden.feed_add(alice, {"kind": "model_message", "key": "m", "ts": "2026-11-14T09:00:00Z", "target": "ext:m1",
                                   "markdown": "an answer", "done": True}) is False


def test_with_the_screen_off_older_history_answers_nothing(r, desk, hidden, monkeypatch):
    from multiclaude.router import relay_entrance
    answered = []
    monkeypatch.setattr(relay_entrance, "answer", lambda path, body: answered.append((path, body)))
    session_transcript(r, desk.users["alice"])

    desk.relay_inbound({"type": "chat_history", "payload": {"id": "0123abcd", "user": ALICE_CHAT,
                                                           "cursor": {"file": "session", "end": 10_000}}})

    assert answered == [("/chat/history/0123abcd", {"events": [], "cursor": None})]


def test_turning_the_screen_on_while_a_page_reads_builds_its_feed_afresh(r, desk, hidden):
    alice = desk.users["alice"]
    path = session_transcript(r, alice)
    append(path, {"type": "user", "message": {"role": "user", "content": "a plan"}, "timestamp": "2026-11-14T09:00:00Z"})
    open_page(desk, hidden)
    hidden.puts.clear()

    write_json(r.paths.CONFIG, {**read_json(r.paths.CONFIG), "chat": {"screen": True}})
    hidden.on_tick(desk, time.time())
    open_page(desk, hidden, backfill=False)  # the page's next read

    assert any(body["replace"] for _, body in hidden.puts)
    assert "history" in {e["kind"] for e in feed_events(hidden)}


def test_with_the_screen_on_the_settings_say_so(r, desk, chat, ext):
    session_transcript(r, desk.users["alice"])
    open_page(desk, chat)
    assert shown(chat, "settings")[0]["screen"] is True


def test_a_tabs_title_may_come_in_each_language_of_the_page(r, desk, hidden, ext):
    ext.more_tabs = [{"id": "print", "title": {"en": "Print", "ru": "Печать", "uk": "Друк", "de": "Druck", "x": 5}}]
    open_page(desk, hidden)
    tabs = shown(hidden, "settings")[0]["tabs"]
    assert tabs[1]["title"] == {"en": "Print", "ru": "Печать", "uk": "Друк"}
