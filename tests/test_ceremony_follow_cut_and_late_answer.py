"""Two silences of the rehearsal 28 Nov 2026 (robot log, card 2, follow on) -- owner: "แก้ข้อ 2 กับ 3 ใน ceremony_follow ด้วยเลย".

03:00:08 his name alone closed a 15 s segment the valve cut (CEREMONY_MAX_SEGMENT_S; vad_focus_end quiet_ms 20), the next
segment opened 0.85 s later (his voice going on): "Emma" read 4 letters over 13.5 s of voice, `_drop_thin` dropped it, and
his units question 6 s later had no name -- not_called, nothing played, she was silent.

03:03 her line asked him "what kind of view?" (pushed 03:03:13); his answer's segment opened at 03:03:35 (22 s), its caption
landed 03:03:43 (30 s), the decision 03:03:44 (31 s) -- past REPLY_TO_HER_S 30: not_called, silent.

Every time here is the robot's clock (time.monotonic) or the night's offsets from it -- the gate's spans and the
captions share it."""
from __future__ import annotations

import asyncio
import time

import pytest

from app import ceremony_follow as follow, event_cues
from app.config import settings
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_miki_round3 import _at
from tests.test_ceremony_name_first import named  # noqa: F401 -- fixture
from tests.test_ceremony_thin_caption import _gate, on_gate  # noqa: F401 -- fixture
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures

QUESTION = "How many units does our project have in total, and what types of rooms are there?"


@pytest.fixture(autouse=True)
def _the_robots_valve(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_max_segment_s", 15.0)          # robot.env CEREMONY_MAX_SEGMENT_S


def _caption(at: float, text: str) -> None:
    follow.STATE["utt"][at] = text
    follow.STATE["dropped"] = False
    follow._note_call(at, text, at + 0.5)
    asyncio.run(follow._decide_inner())


# ---- 03:00: her name at the valve's cut -----------------------------------------------------------------------

def _the_cut(named, on_gate, *, reopen_after: float = 0.85, quiet: float = 0.02, name: str = "Emma",
             length: float = 15.0):
    """The night's 03:00:08: a 15 s segment cut by the valve, her name its caption 0.9 s later, the next segment open
    `reopen_after` s after the cut; then his question closing that next segment on a pause."""
    _at(named, "s04_l03")
    end = time.monotonic() - 10.0
    cut = (end - length - 0.2, end - length, end, quiet)
    nxt_open = end + reopen_after
    n1 = end + 0.9
    if reopen_after <= 0.9:
        on_gate(_gate([cut], in_speech=True, opened=nxt_open, t0=nxt_open - 0.25))
    else:
        on_gate(_gate([cut]))
    _caption(n1, name)
    first = list(named.pressed)
    n2 = end + 6.5
    on_gate(_gate([cut, (nxt_open - 0.25, nxt_open, n2, 1.78)]))
    _caption(n2, QUESTION)
    return first, named.pressed[len(first):], n1


def test_her_name_at_the_valves_cut_calls_her_for_the_question_in_the_next_segment(named, on_gate):
    first, then, n1 = _the_cut(named, on_gate)
    assert first == []                                   # (her name alone: the call opens, it waits for his question)
    assert then == ["s04_l03"]


def test_without_the_rescue_the_nights_words_played_nothing(named, on_gate, monkeypatch):
    # the night, replayed: the name dropped as thin, the question not called
    monkeypatch.setattr(follow, "_name_ran_on", lambda *a, **k: False)
    first, then, _n1 = _the_cut(named, on_gate)
    assert first == [] and then == []
    assert follow.STATE["last_eval"]["verdict"] == "not_called"


def test_a_segment_that_ended_on_a_pause_is_no_cut_the_made_up_name_is_still_dropped(named, on_gate):
    # (the room's Thai captioned "Emma", 25 Nov 22:57: its segment closed on a quiet -- thin, as before)
    first, then, n1 = _the_cut(named, on_gate, quiet=1.5)
    assert first == [] and then == [] and n1 not in follow.STATE["hist"]


def test_a_cut_with_no_voice_after_it_is_no_call(named, on_gate):
    # the valve cut, but nothing opened for 5 s after it: not his voice going on
    first, then, n1 = _the_cut(named, on_gate, reopen_after=5.0)
    assert then == [] and n1 not in follow.STATE["hist"]


def test_no_quiet_but_short_of_the_valve_is_no_cut(named, on_gate):
    # review 28 Nov: a 6.5 s segment ended by loud non-speech (music, applause) reads no quiet too -- the room's "Emma"
    # in it stayed a call and "What can you do?" played s02_l03 (the 25 Nov 22:57 incident)
    first, then, n1 = _the_cut(named, on_gate, length=6.5, quiet=0.0)
    assert then == [] and n1 not in follow.STATE["hist"]


def test_the_decision_before_the_next_segment_opened_keeps_the_name(named, on_gate):
    # review 28 Nov: caption 0.3 s after the cut, decision at 1.2 s, the next segment open only at 1.5 s
    _at(named, "s04_l03")
    end = time.monotonic() - 1.2
    cut = (end - 15.2, end - 15.0, end, 0.02)
    on_gate(_gate([cut]))
    n1 = end + 0.3
    _caption(n1, "Emma")
    assert n1 in follow.STATE["hist"] and named.pressed == []
    on_gate(_gate([cut, (end + 1.25, end + 1.5, end + 7.0, 1.78)]))
    _caption(end + 7.0, QUESTION)
    assert named.pressed == ["s04_l03"]


def test_only_her_name_is_kept_at_a_cut(named, on_gate):
    # any other thin caption at a cut is still the room's
    first, then, n1 = _the_cut(named, on_gate, name="Okay.")
    assert then == []


def test_the_kept_call_survives_being_pushed_out_of_his_words(named, on_gate):
    _at(named, "s04_l03")
    end = time.monotonic() - 10.0
    cut, nxt_open = (end - 15.2, end - 15.0, end, 0.02), end + 0.85
    on_gate(_gate([cut], in_speech=True, opened=nxt_open, t0=nxt_open - 0.25))
    n1 = end + 0.9
    _caption(n1, "Emma")
    assert follow.STATE["hist"][n1].get("ran_on") is True
    follow.STATE["utt"].pop(n1)                          # (the buffer keeps 3: his next words pushed it out)
    on_gate(_gate([cut, (nxt_open - 0.25, nxt_open, end + 6.5, 1.78)]))
    follow._drop_thin(time.monotonic())
    assert n1 in follow.STATE["hist"]


def test_on_arrival_the_cut_name_waits_for_the_next_segment(on_gate, monkeypatch):
    # its caption may land before the next segment opened: kept provisionally while it still can (RAN_ON_S)
    now = time.monotonic()
    end = now - 0.5
    on_gate(_gate([(end - 15.2, end - 15.0, end, 0.02)]))
    assert follow._ran_on(end + 0.4, now, provisional=True) is True
    assert follow._ran_on(end + 0.4, now) is False       # (the decision asks again, for real)
    assert follow._ran_on(end + 0.4, end + follow.RAN_ON_S + 0.5, provisional=True) is False


# ---- 03:03: his answer to her question, begun inside the window -------------------------------------------------

def _her_question(named, ago: float) -> None:
    assert named.said("Emma, I am a customer looking for a room for my family. How would you help?") == ["s05_l03"]
    event_cues.STATE["said_log"] = [{"id": "s05_l03", "at": time.monotonic() - ago}]


def test_his_answer_begun_inside_her_window_is_her_answer_though_its_caption_lands_late(named, on_gate):
    _her_question(named, 31.0)                           # her question pushed 31 s before the decision (03:03:13 -> :44)
    at = time.monotonic() - 1.0                          # his caption landed 1 s before it (03:03:43)
    on_gate(_gate([(at - 8.3, at - 8.0, at, 1.5)]))      # his segment opened 8 s before the caption (03:03:35)
    _caption(at, "I would like a room with a sea view.")
    assert named.pressed[-1:] == ["s05_l06"]


def test_the_nights_clock_missed_it(named, on_gate, monkeypatch):
    monkeypatch.setattr(follow, "_lead", lambda at: 0.0)
    _her_question(named, 31.0)
    at = time.monotonic() - 1.0
    on_gate(_gate([(at - 8.3, at - 8.0, at, 1.5)]))
    _caption(at, "I would like a room with a sea view.")
    assert named.pressed[-1:] == ["s05_l03"]             # (nothing more: not_called)
    assert follow.STATE["last_eval"]["verdict"] == "not_called"


def test_an_answer_begun_after_the_window_still_needs_her_name(named, on_gate):
    _her_question(named, 40.0)
    at = time.monotonic() - 1.0
    on_gate(_gate([(at - 6.3, at - 6.0, at, 1.5)]))      # began 33 s after her line
    _caption(at, "I would like a room with a sea view.")
    assert named.pressed[-1:] == ["s05_l03"]


def test_his_answer_begun_in_time_but_decided_late_is_still_her_answer(named, on_gate):
    # review 28 Nov: he began 27 s after her question, the caption 1 s later, the decision 6 s after that -- measured to
    # the decision it read 33 s
    _her_question(named, 34.0)
    at = time.monotonic() - 6.0
    on_gate(_gate([(at - 1.3, at - 1.0, at, 1.5)]))
    _caption(at, "I would like a room with a sea view.")
    assert named.pressed[-1:] == ["s05_l06"]


def _babble_yes(named, on_gate):
    """Review 28 Nov: her "shall I prepare a quotation?" 44 s ago; then a 15 s segment of the room's babble, cut at the
    valve, captioned "Yes."."""
    _at(named, "s05_l11")
    event_cues.STATE["said_log"] = [{"id": "s05_l08", "at": time.monotonic() - 44.0}]
    at = time.monotonic() - 0.5
    on_gate(_gate([(at - 15.3, at - 15.0, at - 0.1, 0.02)], in_speech=True, opened=at + 0.5, t0=at + 0.3))
    _caption(at, "Yes.")
    return named.pressed


def test_a_yes_out_of_the_rooms_babble_long_after_her_question_prints_nothing(named, on_gate):
    assert _babble_yes(named, on_gate) == []


def test_without_the_bound_of_his_own_words_the_babble_printed_the_quotation(named, on_gate, monkeypatch):
    monkeypatch.setattr(follow, "LEAD_CPS", 0.001)
    assert _babble_yes(named, on_gate) == ["s05_l11"]


@pytest.mark.parametrize("spans,in_speech,opened,text,lead", [
    ([(91.7, 92.0, 100.0, 1.5)], False, 0.0, "x" * 60, 8.0),               # the segment it closed
    ([(40.0, 40.2, 99.0, 1.5)], False, 0.0, "x" * 60, follow.LEAD_MAX_S),  # a 59 s segment: never more than the valve
    ([(91.7, 92.0, 100.0, 1.5)], False, 0.0, "Yes.", 4 / follow.LEAD_CPS),  # never more than his words could take
    ([(91.7, 92.0, 98.0, 1.5)], True, 99.5, "x" * 60, 0.5),                # two it may be from: the later one
    ([(50.0, 50.2, 60.0, 1.5)], False, 0.0, "x" * 60, 0.0),                # closed long before: none known
])
def test_the_lead_back_to_his_segment(on_gate, spans, in_speech, opened, text, lead):
    on_gate(_gate(spans, in_speech=in_speech, opened=opened))
    assert follow._lead(100.0, text) == pytest.approx(lead)


def test_no_gate_is_the_old_window(monkeypatch):
    monkeypatch.setitem(follow.STATE, "session", None)
    assert follow._lead(100.0) == 0.0 and follow._ran_on(100.0) is False
