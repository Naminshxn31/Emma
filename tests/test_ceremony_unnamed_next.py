"""Card 2, owner 28 Nov 2026 afternoon (Khun Miki's script test on the robot).

* CEREMONY_UNNAMED_NEXT -- "พูดชื่ออยู่นะตอนถาม What makes our project different?" then "ลองทำมา": the recogniser's caption
  at 15:03:16 had no "Emma" and card 2 stayed silent (`not_called`). With her name first, the VERY NEXT script line plays
  on a question that matches it on its own words, her name in the caption or not -- only that line, only a question,
  never a generic / real (`act`) / told (`tell`) line, never with her name heard but not calling her.
  Offline over the real order (scratchpad eval, every pointer position): the lines' own paraphrases with her name taken
  out 72 / 1,240 played the right line; the lines' negatives, every other line's paraphrases and the off-script sets
  51,913 played nothing. (A looser variant through the `means` rules: 340 right, 13 WRONG -- not taken.)
* CEREMONY_FAST_DECIDE -- "แล้วทำให้มันตอบไวกว่านี้ได้ไหม": card 2 waited QUIET_S (0.9 s) after his last caption on top of the
  VAD's own 0.9 s of silence. With his segment closed the decision comes FAST_QUIET_S after the caption.
Both off by default: card 2 exactly as before.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import ceremony_follow as follow
from app.config import settings
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_name_first import named  # noqa: F401 -- fixtures
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures


def _at(named, cue):
    """The pointer standing at `cue`: the lines before it played (said with her name, as he did)."""
    first = {"s02_l03": [], "s02_l09": ["Emma, how can you help us?"],
             "s03_l03": ["Emma, how can you help us?", "Emma, what makes our project different?"]}[cue]
    for text in first:
        assert named.said(text, gap=40.0), text


# ---- off = as it was -------------------------------------------------------------------------

def test_off_by_default_a_question_without_her_name_still_plays_nothing(named):
    assert settings.ceremony_unnamed_next is False                     # conftest pins the default (robot.env: true)
    _at(named, "s02_l09")
    assert named.said("What makes our project different?", gap=40.0) == []
    assert follow.STATE["last_eval"]["verdict"] == "not_called"


# ---- on ------------------------------------------------------------------------------------

@pytest.fixture
def unnamed(named, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_unnamed_next", True)
    return named


def test_the_robots_own_caption_plays_the_next_line(unnamed):
    # robot 28 Nov 15:03:16: he said her name, the caption came without it
    _at(unnamed, "s02_l09")
    assert unnamed.said("What makes our project different?", gap=40.0) == ["s02_l09"]
    assert follow.STATE["last_eval"]["verdict"] == "match"
    assert follow.STATE["last_eval"]["why_th"] == follow.UNNAMED_TH


def test_only_the_very_next_line_never_one_further_on_or_one_said_already(unnamed):
    _at(unnamed, "s02_l09")
    assert unnamed.said("Where is our project located?", gap=40.0) == []          # s03_l03: two lines on
    assert unnamed.said("How can you help us?", gap=40.0) == []                   # s02_l03: said already
    assert follow.STATE["last_eval"]["verdict"] == "not_called"
    assert unnamed.said("What makes our project different?", gap=40.0) == ["s02_l09"]
    assert unnamed.said("Where is our project located?", gap=40.0) == ["s03_l03"]  # now it IS the next one


def test_his_talk_to_the_guests_still_plays_nothing(unnamed):
    _at(unnamed, "s02_l09")
    for text in ("Our project is different from the others.",            # a statement, not a question
                 # ...that matches the line on its own words (cover 0.75): he tells the guests
                 "Before we go into the details, I will tell everyone what makes our project different from the others.",
                 "Emma is different from other robots, what do you think?",  # her name, not calling her
                 "Do you know what makes our project different? Emma knows.",  # ...and the line's own question (ask 1.0)
                 "What time is it now?", "How much is a unit?",          # off the script
                 "What are the room types?", "Hi."):                     # the robot's own captions today
        assert unnamed.said(text, gap=40.0) == [], text
    assert follow.STATE["last_eval"]["verdict"] == "not_called"


def _ptr_at(cue):
    """The pointer as card 2 reads it at `cue`: that host line first, the host lines in front behind it."""
    rows = follow.lines()
    host = [d["cue"] for d in follow._all_host_cues() if (rows.get(d["cue"]) or {}).get("kind") == "host"]
    k = host.index(cue)
    return {"kind": "host", "cands": [{"n": 0, "i": j, "cue": c} for j, c in enumerate(host[k:k + follow.SCRIPT_LOOKAHEAD])]}


@pytest.mark.parametrize("cue,said", [
    # review 28 Nov: he stopped mid-question -- the named path waits for the rest ("listening"); this one played the line
    ("s04_l06", "What facilities are"), ("s04_l06", "What facilities do we have near the"),
    ("s03_l03", "Where is our project located near the")])
def test_a_question_left_hanging_is_not_played_on_the_fragment(real_lines, monkeypatch, cue, said):   # noqa: F811
    monkeypatch.setattr(settings, "ceremony_unnamed_next", True)
    assert follow._unnamed_next([said], _ptr_at(cue)) is None
    assert follow._unnamed_next([said.rsplit(" ", 1)[0] + " beach?" if said.endswith(" the") else said + " nearby?"],
                                _ptr_at(cue)) is not None             # ...the whole question still plays


def test_her_name_in_thai_letters_is_a_trace_of_her_name(real_lines, monkeypatch):     # noqa: F811
    monkeypatch.setattr(settings, "ceremony_unnamed_next", True)
    assert follow._unnamed_next(["What makes our project different?"], _ptr_at("s02_l09")) is not None
    for said in ("เอ็มม่า what makes our project different?", "What makes our project different เอมม่า?"):
        assert follow._unnamed_next([said], _ptr_at("s02_l09")) is None, said


@pytest.mark.parametrize("cue", ["s04_l09", "s05_l11", "s07_l02", "s08_l06", "s08_l14", "s09_l02"])
def test_never_a_generic_a_real_or_a_told_line(real_lines, monkeypatch, cue):           # noqa: F811
    monkeypatch.setattr(settings, "ceremony_unnamed_next", True)
    row = follow.lines()[cue]
    assert row.get("act") or row.get("tell") or cue in follow.generic_cues("any"), cue
    ptr = {"kind": "host", "cands": [{"n": 0, "i": 0, "cue": cue}]}
    assert follow._unnamed_next([row["host_en"].replace("Emma, ", "").replace(", Emma", "") + "?"], ptr) is None


def test_a_line_running_or_a_joke_waiting_is_not_skipped(real_lines, monkeypatch):     # noqa: F811
    monkeypatch.setattr(settings, "ceremony_unnamed_next", True)
    for kind in ("running", "chain", "gate", "end"):
        ptr = {"kind": kind, "cands": [{"n": 2, "i": 2, "cue": "s02_l09"}]}
        assert follow._unnamed_next(["What makes our project different?"], ptr) is None, kind


# ---- faster decision --------------------------------------------------------------------------

def _session(in_speech):
    gate = SimpleNamespace(in_speech=in_speech)
    return SimpleNamespace(provider=SimpleNamespace(_vad_gate=gate)), gate


def _name_first(monkeypatch, on=True):
    for key in ("ceremony_name_first", "ceremony_script_show_only"):
        monkeypatch.setattr(settings, key, on)
    monkeypatch.setattr(settings, "ceremony_follow_cues", True)          # (live first off: the robot's mode)


def test_fast_decide_off_or_without_a_vad_gate_waits_as_before(monkeypatch):
    session, _gate = _session(False)
    monkeypatch.setitem(follow.STATE, "session", session)
    _name_first(monkeypatch)
    assert settings.ceremony_fast_decide is False
    assert follow._quiet_delay() == follow.QUIET_S
    monkeypatch.setattr(settings, "ceremony_fast_decide", True)
    assert follow._quiet_delay() == follow.FAST_QUIET_S < follow.QUIET_S
    monkeypatch.setitem(follow.STATE, "session", SimpleNamespace(provider=SimpleNamespace(_vad_gate=None)))
    assert follow._quiet_delay() == follow.QUIET_S                        # no gate: "closed" cannot be told from unknown
    monkeypatch.setitem(follow.STATE, "session", session)
    _name_first(monkeypatch, on=False)
    assert follow._quiet_delay() == follow.QUIET_S                        # live first keeps its timing (review 28 Nov)


def test_fast_decide_waits_for_his_voice_as_long_after_his_caption_as_before(monkeypatch):
    # (review 28 Nov: `_press` gives his voice HOST_TALK_MAX_S - talk_waited -- the caption's shorter wait is not taken
    # out of it)
    session, gate = _session(True)
    monkeypatch.setitem(follow.STATE, "session", session)
    monkeypatch.setattr(settings, "ceremony_fast_decide", True)
    _name_first(monkeypatch)
    clock = [100.0]
    monkeypatch.setattr(follow.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(follow, "_spawn", lambda coro: coro.close())

    class Loop:
        def call_later(self, delay, fn):
            return SimpleNamespace(cancel=lambda: None)

    monkeypatch.setattr(follow.asyncio, "get_running_loop", lambda: Loop())
    monkeypatch.setitem(follow.STATE, "talk_since", None)
    follow._quiet()                                                       # caption + 0.35 s: his voice on
    clock[0] += 1.0
    gate.in_speech = False
    follow._quiet()                                                       # caption + 1.35 s: stopped
    assert follow.STATE["talk_waited"] == pytest.approx(1.0 - (follow.QUIET_S - follow.FAST_QUIET_S))
    # a segment that never closes: given up at the same time after his caption as before (0.9 + HOST_TALK_MAX_S)
    decided = []
    monkeypatch.setattr(follow, "_spawn", lambda coro: (coro.close(), decided.append(clock[0])))
    gate.in_speech = True
    start = clock[0] = 200.0                                              # = caption + FAST_QUIET_S
    follow._quiet()
    while not decided and clock[0] < start + 10:
        clock[0] += 0.05
        follow._quiet()
    assert decided and decided[0] - (start - follow.FAST_QUIET_S) == pytest.approx(
        follow.QUIET_S + follow.HOST_TALK_MAX_S, abs=0.06)


def test_fast_decide_still_waits_for_his_open_segment(monkeypatch):
    session, gate = _session(True)
    monkeypatch.setitem(follow.STATE, "session", session)
    monkeypatch.setattr(settings, "ceremony_fast_decide", True)
    _name_first(monkeypatch)
    decided, later = [], []
    monkeypatch.setattr(follow, "_spawn", lambda coro: (coro.close(), decided.append(1)))

    class Loop:
        def call_later(self, delay, fn):
            later.append((delay, fn))
            return SimpleNamespace(cancel=lambda: None)

    monkeypatch.setattr(follow.asyncio, "get_running_loop", lambda: Loop())
    monkeypatch.setitem(follow.STATE, "talk_since", None)
    follow._quiet()
    assert decided == [] and later and later[-1][0] == follow.POLL_S     # his voice is on: polled, nothing decided
    gate.in_speech = False
    follow._quiet()
    assert decided == [1]                                                # closed: decided at once
