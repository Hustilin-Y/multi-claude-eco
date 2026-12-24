"""A scheduled job's messages wait for a pause in a person's talk with their assistant (talking.py)."""
import os

import pytest


@pytest.fixture
def talking(lib):
    from multiclaude import talking
    return talking


class Clock:
    """time.time and time.sleep for wait_for_pause, which only move when it sleeps; each sleep
    can stand for the person going on talking meanwhile (then)."""

    def __init__(self, now, then=None):
        self.now, self.then, self.slept = now, then, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        if self.then:
            self.then(self.now)


def talked_at(talking, chat, moment):
    talking.mark(chat)
    os.utime(talking.paths.TALKING / chat, (moment, moment))


@pytest.mark.parametrize("environ, who", [({"ASSISTANT_JOB": "1", "ASSISTANT_USER": "alice"}, "job"),
                                          ({"ASSISTANT_JOB": "1", "ASSISTANT_USER": ""}, "job"),
                                          ({"ASSISTANT_USER": "alice"}, "live"),
                                          ({"ASSISTANT_USER": ""}, "script"), ({}, "script")])
def test_who_sends_comes_from_the_environment(talking, environ, who):
    assert talking.speaker(environ) == who


@pytest.mark.parametrize("mark, urgent", [("now", True), ("1", False), (None, False)])
def test_only_a_job_run_now_cant_wait(talking, mark, urgent):
    assert talking.cant_wait({"ASSISTANT_JOB": mark} if mark else {}) is urgent


def test_a_chat_where_nobody_talked_is_quiet_and_a_message_waits_for_nothing(talking):
    clock = Clock(1_000_000.0)

    assert talking.wait_for_pause("42", clock=clock, sleep=clock.sleep) == 0 and clock.slept == []


def test_a_message_waits_until_the_talk_has_paused(talking):
    talked_at(talking, "42", 1_000_000.0)
    clock = Clock(1_000_000.0 + 60)

    waited = talking.wait_for_pause("42", clock=clock, sleep=clock.sleep)

    assert waited == talking.PAUSE - 60 and max(clock.slept) <= talking.CHECK_EVERY


def test_a_talk_that_goes_on_holds_a_message_back_only_so_long(talking):
    talked_at(talking, "42", 1_000_000.0)
    clock = Clock(1_000_000.0, then=lambda now: talked_at(talking, "42", now))

    assert talking.wait_for_pause("42", clock=clock, sleep=clock.sleep) == talking.LONGEST_WAIT
