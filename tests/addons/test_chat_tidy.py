"""Tests for the chat-tidy add-in (lib/multiclaude/addons/chat_tidy.py)."""
import os
import time

import pytest

from conftest import ALICE_CHAT, BOB_CHAT, last_snapshot, read_json, sent, tap, write_json

HOUR = 3600


@pytest.fixture
def tidy(addons_on):
    addons_on("chat-tidy")
    from multiclaude.addons import chat_tidy
    return chat_tidy


@pytest.fixture
def deleted(r, monkeypatch):
    """The (chat, ids, keep) of each delete_history call."""
    calls = []
    monkeypatch.setattr(r.work, "delete_history", lambda chat, ids, keep: calls.append((chat, ids, keep)))
    return calls


def tidy_chat(r, desk, name="alice"):
    """Turn chat_tidy on in their users.json entry."""
    people = read_json(r.paths.USERS)
    people[name]["chat_tidy"] = True
    write_json(r.paths.USERS, people)
    os.utime(r.paths.USERS, (time.time() + 5, time.time() + 5))
    desk.load_users()


def record(r, chat, *messages):
    """Record (message id, hours ago) in the chat's history."""
    now = int(time.time())
    r.telegram.MESSAGES.mkdir(parents=True, exist_ok=True)
    (r.telegram.MESSAGES / chat).write_text("".join(f"{m} {now - int(hours * HOUR)}\n" for m, hours in messages))


def recorded(r, chat):
    return [int(line.split()[0]) for line in (r.telegram.MESSAGES / chat).read_text().splitlines()]


def test_tidy_deletes_the_messages_about_to_turn_too_old_and_keeps_the_rest(r, desk, tidy, deleted):
    from multiclaude import questions
    alice = desk.users["alice"]
    record(r, ALICE_CHAT, (10, 47.5), (11, 47.4), (12, 47.3), (13, 1))
    questions.save(r.paths.ASKS / ALICE_CHAT, 11, "Packing", ["Passport"], kind=questions.CHECKLIST, ticked=[])
    alice.queue = [r.work.Deliver(time.time(), "h", "body", "12")]

    tidy.tidy(alice, time.time())

    assert deleted == [(ALICE_CHAT, [10], {11, 12})]
    assert recorded(r, ALICE_CHAT) == [11, 12, 13]
    assert sent(r) == []  # younger messages stay, so the chat doesn't stand empty


def test_a_quiet_note_goes_first_when_the_tidy_would_empty_the_chat(r, desk, tidy, deleted):
    record(r, ALICE_CHAT, (10, 47.5))

    tidy.tidy(desk.users["alice"], time.time())

    ((_, params),) = r.api_calls
    assert sent(r, ALICE_CHAT) == [tidy.TIDIED] and params["disable_notification"] is True
    assert deleted == [(ALICE_CHAT, [10], set())]
    assert recorded(r, ALICE_CHAT) == [901]  # the note, for the next tidy


def test_the_note_names_the_messages_already_too_old_to_delete(r, desk, tidy, deleted):
    record(r, ALICE_CHAT, (9, 60), (10, 47.5), (13, 1))

    tidy.tidy(desk.users["alice"], time.time())

    (note,) = sent(r, ALICE_CHAT)
    assert note.startswith(f"{tidy.TIDIED}\n\n⚠️ 1 older message from ") and "stayed in this chat" in note
    assert deleted == [(ALICE_CHAT, [10], set())]


def test_only_the_chats_of_those_who_want_it_are_tidied_every_few_minutes(r, desk, tidy, deleted):
    tidy_chat(r, desk, "alice")
    record(r, ALICE_CHAT, (10, 47.5), (13, 1))
    record(r, BOB_CHAT, (20, 47.5), (23, 1))
    now = time.time()

    tidy.on_tick(desk, now)
    record(r, ALICE_CHAT, (11, 47.5), (13, 1))
    tidy.on_tick(desk, now + tidy.TIDY_EVERY - 1)

    assert deleted == [(ALICE_CHAT, [10], set())]
    tidy.on_tick(desk, now + tidy.TIDY_EVERY)
    assert deleted[1:] == [(ALICE_CHAT, [11], set())]


def test_no_chat_is_tidied_while_it_is_off(r, desk, addons_on, deleted):
    from multiclaude import addons
    addons_on()
    tidy_chat(r, desk, "alice")
    record(r, ALICE_CHAT, (10, 47.5))

    addons.call("on_tick", desk, time.time())

    assert deleted == [] and recorded(r, ALICE_CHAT) == [10]


def test_the_panel_shows_and_sets_chat_tidy_and_refuses_what_isnt_on_or_off(r, panel, tidy):
    tap(panel, "setting", field="chat_tidy", value=True)
    assert read_json(r.paths.USERS)["alice"]["chat_tidy"] is True
    assert last_snapshot(r)["person"]["chat_tidy"] is True

    tap(panel, "setting", field="chat_tidy", value="yes")
    assert last_snapshot(r)["answer"] == {"id": "t-setting", "ok": False, "text": "That one is on or off."}
