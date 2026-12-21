"""Her live reply to the words AFTER one of her recorded lines (rehearsal 26 Nov 2026 01:14:12-01:14:35).

01:14:12 the chained joke ended (recorded lines: the provider's play_recorded tells the reply gate "the server spoke");
01:14:15 a bare "Emma"; 01:14:16 she answered live "Hello, Khun Miki. Would you like to know about the security features
of Embassy World?" -- an offer no line follows -- then "Yes." and "Emma, yes." got nothing. Card 2's rule: her name alone
is a call, no live answer until he asks for something.

The hole: NoiseReplyGate.segment joins a voice that opens before her reply to the "heard" waiting -- and the one waiting
was the recorded line's server turn, which she never answers (the line IS the answer). His "Emma" became part of a
server turn, and every ceremony check of his words (`not h["server"]`) was skipped. 25 Nov 22:53 the same way: a
"Khun Miki" from the staff's Thai after the thank-you got her greeting recited, past `recited_line`.
"""
from __future__ import annotations

import pytest

from app import event_host
from app.config import settings
from app.providers import transcript_filter as tf
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NOISE_HOLD_BYTES, NoiseReplyGate
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixture
from tests.test_ceremony_name_first import named  # noqa: F401 -- fixture
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures

OFFER = "Hello, Khun Miki. Would you like to know about the security features of Embassy World?"


@pytest.fixture
def window(monkeypatch):
    """Card 2's follow window as the robot ran it: answer-all, name first, English only; what follow decided."""
    decided = {"may": False}
    monkeypatch.setattr(event_host, "ceremony_now", lambda: True)
    monkeypatch.setattr(tf, "_ceremony_answers_all", lambda: True)
    monkeypatch.setattr(tf, "_ceremony_name_first", lambda: True)
    monkeypatch.setattr(tf, "_ceremony_may_answer", lambda text: decided["may"])
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    monkeypatch.setattr(settings, "ceremony_answer_named", True)
    gate = NoiseReplyGate(0.06, named_only=lambda: False, cue_only=lambda: False, follow_hold=lambda: None)
    gate.decided = decided
    return gate


def _reply(gate, heard, said):
    gate.segment(0.05)
    gate.heard(heard)
    out = gate.push(ProviderEvent(kind="assistant_transcript", text=said))
    out += gate.push(ProviderEvent(kind="audio", audio=b"\0" * NOISE_HOLD_BYTES))
    return out


def test_a_bare_name_after_her_recorded_line_gets_no_live_reply(window):
    window.text_turn(recorded=True)                       # 01:14:12 the chained joke's last line went out
    assert _reply(window, "Emma", OFFER) == []           # 01:14:15 "Emma" -> 01:14:16 the offer: never heard
    assert window.close()[1]["why"] == "not_named"
    assert _reply(window, "Yes.", "Great! Our project has a security system.") == []
    assert window.close()[1]["why"] == "not_named"


def test_the_same_reply_without_the_line_before_was_already_dropped(window):
    assert _reply(window, "Emma", OFFER) == []
    assert window.close()[1]["why"] == "not_named"


def test_a_question_follow_lets_her_answer_still_passes_after_a_line(window):
    window.text_turn(recorded=True)
    window.decided["may"] = True                          # follow: called + asked, no line answers it
    assert _reply(window, "Emma, what time is it?", "It is evening here in Pattaya.") != []


def test_a_server_turn_she_reads_is_still_hers_and_a_tap_still_owns_a_quiet_sound(window):
    window.text_turn()                                    # a line she READS (send_text): her reply is the line
    first = ProviderEvent(kind="assistant_transcript", text="Of course, Khun Miki.")
    assert window.push(first) == [first]
    window.close()
    window.text_turn(recorded=True)                       # a recorded line, then her turn streams with nothing heard
    assert window.push(first) == [first]                  # (the rest of a turn begun under it: still the server's)


def test_follow_decides_a_bare_name_and_a_bare_yes_as_nothing(named):   # noqa: F811
    """The decision side of the same minute: the call is heard and held, nothing plays, she may not answer."""
    assert named.said("Emma", gap=40) == []
    assert follow_may() is False
    assert named.said("Yes.", gap=11) == []
    assert named.said("Emma, yes.", gap=8) == []
    assert follow_may() is False


def follow_may() -> bool:
    from app import ceremony_follow

    return bool(ceremony_follow.STATE["may_answer"])
