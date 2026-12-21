"""Card 2's opener stands in for its `instead_of` line (owner 25 Nov ~18:50, "แก้เลย"; app/event_order.opener_stand_in,
app/ceremony_follow._play).

Rehearsal 25 Nov 18:22: card 2 began with the opener ("Allow me to introduce myself once again. I'm Emma..."), her `then`
line (s02_l05) followed it and s02_l03 was marked skipped. Then Khun Miki asked "how can you help us" -- s02_l03's own
question -- and card 2's out-of-order / asked-again path pressed s02_l03: the old greeting "Hello, Khun Miki, and hello,
everyone. I'm Emma..." = her introduction a second time. What these hold down:

* the opener said it -- its flag in this order (`opener_gen` == `gen`: a question DURING the opener counts) or s02_l03
  marked skipped (after a restart) -- a press of s02_l03 is a press of s02_l05 instead, and s02_l03 is marked skipped;
* s02_l05 playing or pressed under OPENER_THEN_JUST_S ago is the answer already: nothing pressed, s02_l03 skipped;
  pressed longer ago it plays again;
* never before the opener (card 2 pressed by hand: s02_l03 plays as it always did), never from an older order's flag,
  never when s02_l03 was said ("done"), never for another cue, never for an `extra` line, never without the event
  file's `card2_open` pair;
* the whole road: his question through card 2's own decision plays s02_l05, never s02_l03.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import ceremony, ceremony_follow as follow, event_cues, event_host, event_order
from tests.test_card_two_after_card_one import THEN_SCENES
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixture (named needs it)
from tests.test_ceremony_name_first import named  # noqa: F401 -- fixture: card 2's decision on the real order

ROOT = Path(__file__).resolve().parents[1]
REAL_EVENT = ROOT / "data" / "events" / "floor1_event.json"

L03, L05, L09 = (2, 0), (2, 1), (2, 2)                     # THEN_SCENES: s02_l03, s02_l05, s02_l09
OPENER = {"file": "data/events/clips/card2_open.wav", "sha256": "0" * 64, "lang": "en",
          "text": "Allow me to introduce myself once again.", "then": "s02_l05", "instead_of": "s02_l03"}
_ABSENT = object()


def key(pair) -> str:
    return event_order._key(*pair)


def flag_up() -> None:
    """What `_card_two_opener` leaves once the opener was played in this order."""
    event_order.STATE["opener_gen"] = event_order.STATE["gen"]


@pytest.fixture
def opener(monkeypatch, tmp_path):
    """THEN_SCENES as the order, an event file with `card2_open` (instead_of s02_l03, then s02_l05), no marks, no flag."""
    event = tmp_path / "event.json"
    monkeypatch.setattr(event_host, "_path", lambda: event)
    monkeypatch.setattr(event_order, "_scenes", lambda: THEN_SCENES)
    marks = {}
    monkeypatch.setitem(event_order.STATE, "marks", marks)
    monkeypatch.setitem(event_order.STATE, "gen", 7)
    monkeypatch.setitem(event_order.STATE, "opener_gen", None)

    def write(card2_open=OPENER):
        doc = {"scenes": []}
        if card2_open is not _ABSENT:
            doc["card2_open"] = card2_open
        event.write_text(json.dumps(doc), encoding="utf-8")

    write()
    return SimpleNamespace(event=event, marks=marks, write=write)


# ---- event_order.opener_stand_in -----------------------------------------------------------

def test_once_the_line_it_stands_for_is_skipped_his_question_for_it_is_the_line_after_the_opener(opener):
    opener.marks[key(L03)] = {"state": "skipped"}
    assert event_order.opener_stand_in("s02_l03") == {"n": 2, "i": 1, "cue": "s02_l05", "state": None, "just": False}
    opener.marks[key(L05)] = {"state": "done"}                      # (the opener's own press of it went; no time on it)
    assert event_order.opener_stand_in("s02_l03") == {"n": 2, "i": 1, "cue": "s02_l05", "state": "done", "just": False}


def test_during_the_opener_its_flag_stands_in_before_any_mark(opener):
    """A question asked while the opener still plays: s02_l03 is not marked yet -- the flag of this order is enough."""
    flag_up()
    assert event_order.opener_stand_in("s02_l03") == {"n": 2, "i": 1, "cue": "s02_l05", "state": None, "just": False}


def test_an_older_orders_flag_stands_in_for_nothing(opener):
    """A reset (or the order expiring) bumps `gen`: the opener of a rehearsal before is not this ceremony's."""
    event_order.STATE["opener_gen"] = event_order.STATE["gen"] - 1
    assert event_order.opener_stand_in("s02_l03") is None
    flag_up()
    event_order.STATE["gen"] += 1                                    # (what reset() does to it)
    assert event_order.opener_stand_in("s02_l03") is None


@pytest.mark.parametrize("mark,just", [
    ({"state": "running"}, True),
    ({"state": "done", "at": "now-5"}, True),
    ({"state": "done", "at": "now-45"}, True),        # (26 Nov: 60 s -- Khun Miki's own s02_l03 line after applause)
    ({"state": "done", "at": "now-90"}, False),
    ({"state": "done"}, False),
    ({"state": "failed", "at": "now-5"}, False),
    (None, False)])
def test_the_line_after_the_opener_playing_or_just_pressed_is_the_answer_already(opener, mark, just):
    flag_up()
    if mark is not None:
        if isinstance(mark.get("at"), str):
            mark = {**mark, "at": time.time() - float(mark["at"].split("-")[1])}
        opener.marks[key(L05)] = mark
    got = event_order.opener_stand_in("s02_l03")
    assert got is not None and got["cue"] == "s02_l05" and got["just"] is just
    assert event_order.OPENER_THEN_JUST_S == 60.0


@pytest.mark.parametrize("state", [None, "done", "running", "failed"])
def test_the_line_never_skipped_plays_as_before(opener, state):
    """None = card 2 pressed by hand with no opener (nothing said yet); done = said by hand -- asked again it replays."""
    if state is not None:
        opener.marks[key(L03)] = {"state": state}
    opener.marks[key(L05)] = {"state": "done"}
    assert event_order.opener_stand_in("s02_l03") is None


@pytest.mark.parametrize("cue", ["s02_l05", "s02_l09", "x_fitness_where", None, ""])
def test_any_other_cue_is_itself(opener, cue):
    flag_up()
    opener.marks[key(L03)] = {"state": "skipped"}
    opener.marks[key(L05)] = {"state": "skipped"}
    assert event_order.opener_stand_in(cue) is None


@pytest.mark.parametrize("how", ["no_path", "no_file", "no_card2_open", "card2_open_null", "card2_open_string",
                                 "no_instead_of", "no_then", "instead_of_not_text", "then_is_instead",
                                 "instead_of_not_in_the_order", "then_not_in_the_order"])
def test_without_the_events_pair_nothing_stands_in(opener, monkeypatch, how):
    flag_up()
    opener.marks[key(L03)] = {"state": "skipped"}
    if how == "no_path":
        monkeypatch.setattr(event_host, "_path", lambda: None)
    elif how == "no_file":
        opener.event.unlink()
    elif how == "no_card2_open":
        opener.write(_ABSENT)
    elif how == "card2_open_null":
        opener.write(None)
    elif how == "card2_open_string":
        opener.write("data/events/clips/card2_open.wav")
    elif how == "no_instead_of":
        opener.write({k: v for k, v in OPENER.items() if k != "instead_of"})
    elif how == "no_then":
        opener.write({k: v for k, v in OPENER.items() if k != "then"})
    elif how == "instead_of_not_text":
        opener.write({**OPENER, "instead_of": 3})
    elif how == "then_is_instead":
        opener.write({**OPENER, "then": "s02_l03"})
    elif how == "instead_of_not_in_the_order":
        opener.write({**OPENER, "instead_of": "s99_l03"})
        opener.marks[key(L05)] = {"state": "skipped"}
    else:
        opener.write({**OPENER, "then": "s99_l05"})
    assert event_order.opener_stand_in("s02_l03") is None
    assert event_order.opener_stand_in("s99_l03") is None


def test_the_real_event_file_and_the_real_order(real_lines, monkeypatch):  # noqa: F811
    """The event file's own pair (s02_l03 -> s02_l05) on the real ceremony order, at their real (n, i)."""
    raw = json.loads(REAL_EVENT.read_text(encoding="utf-8"))["card2_open"]
    assert (raw["instead_of"], raw["then"]) == ("s02_l03", "s02_l05")
    monkeypatch.setattr(event_host, "_path", lambda: REAL_EVENT)
    marks = {}
    monkeypatch.setitem(event_order.STATE, "marks", marks)
    monkeypatch.setitem(event_order.STATE, "opener_gen", None)
    at = {st.get("cue"): (sc["n"], st["i"]) for sc in event_order._scenes() for st in sc["steps"] if st.get("do") == "cue"}
    assert event_order.opener_stand_in("s02_l03") is None                       # (card 2 by hand: as before)
    marks[key(at["s02_l03"])] = {"state": "skipped"}
    got = event_order.opener_stand_in("s02_l03")
    assert got is not None and (got["cue"], got["n"], got["i"]) == ("s02_l05", *at["s02_l05"])


# ---- event_order._card_two_opener raises the flag ------------------------------------------

@pytest.fixture
def take(opener, monkeypatch, tmp_path):
    """A real take on disk for `card2_open`; play_line faked; the line after it (`_after_opener`) not run."""
    from app.config import settings

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(event_host.RECORDED_RATE)
        w.writeframes(b"\x01\x00" * 2400)
    data = buf.getvalue()
    (tmp_path / "data" / "events" / "clips").mkdir(parents=True)
    (tmp_path / "data" / "events" / "clips" / "card2_open.wav").write_bytes(data)
    monkeypatch.setattr(event_host, "ROOT", tmp_path)
    monkeypatch.setattr(settings, "event_recorded_lines", True)
    out = SimpleNamespace(answer={"ok": True}, played=[], after=[],
                          rec={**OPENER, "sha256": hashlib.sha256(data).hexdigest()})

    async def play_line(line_id, text, pcm, *, lang="en", **kw):
        out.played.append(line_id)
        return out.answer

    async def after_opener(then, instead, stops, seconds):
        out.after.append((then, instead))

    monkeypatch.setattr(event_cues, "play_line", play_line)
    monkeypatch.setattr(event_order, "_after_opener", after_opener)
    return out


def test_the_opener_played_raises_its_flag_for_this_order(opener, take):
    opener.write(take.rec)
    got = asyncio.run(event_order._card_two_opener())
    assert got["ok"] and take.played == ["card2_open"]
    assert event_order.STATE["opener_gen"] == event_order.STATE["gen"]
    assert event_order.opener_stand_in("s02_l03")["cue"] == "s02_l05"          # (no mark yet: the flag alone)


@pytest.mark.parametrize("how", ["not_played", "no_instead_of"])
def test_no_flag_when_the_opener_did_not_play_or_stands_for_nothing(opener, take, how):
    if how == "not_played":
        take.answer = {"ok": False, "error": "still_speaking"}
        opener.write(take.rec)
    else:
        opener.write({k: v for k, v in take.rec.items() if k != "instead_of"})
    asyncio.run(event_order._card_two_opener())
    assert take.played == ["card2_open"] and event_order.STATE["opener_gen"] is None


# ---- ceremony_follow._play -----------------------------------------------------------------

@pytest.fixture
def presses(opener, monkeypatch):
    """_play with the order's press / skip, the extra's play and script_press faked: what it pressed, and its log."""
    got = SimpleNamespace(pressed=[], skipped=[], played=[], logged=[], marks=opener.marks)

    async def press(n, i):
        got.pressed.append((n, i))
        return {"ok": True}

    async def skip(n, i):
        got.skipped.append((n, i))
        return {"ok": True}

    async def play(cue, by=None, show=None):
        got.played.append(cue)
        return {"ok": True}

    @contextlib.asynccontextmanager
    async def script_press(why="script"):
        yield True

    monkeypatch.setattr(event_order, "press", press)
    monkeypatch.setattr(event_order, "skip", skip)
    monkeypatch.setattr(event_cues, "play", play)
    monkeypatch.setattr(ceremony, "script_press", script_press)
    monkeypatch.setitem(event_cues.STATE, "preempt_live_until", 0.0)
    monkeypatch.setattr(follow.turnlog, "record", lambda kind, **kw: got.logged.append((kind, kw)))
    follow.reset()
    yield got
    follow.reset()


def stand_ins(got) -> list:
    return [kw for kind, kw in got.logged if kind == "ceremony_follow" and kw.get("action") == "opener_stand_in"]


CAND_L03 = {"n": 2, "i": 0, "cue": "s02_l03", "state": "skipped", "behind": True}


def test_a_press_of_the_skipped_line_presses_the_line_after_the_opener(presses):
    presses.marks[key(L03)] = {"state": "skipped"}
    presses.marks[key(L05)] = {"state": "done"}
    res = asyncio.run(follow._play(dict(CAND_L03), {"cover": 1.0}, "host"))
    assert res["ok"] and presses.pressed == [L05] and presses.played == [] and presses.skipped == [L03]
    assert follow.STATE["last_fire"]["cue"] == "s02_l05" and follow.STATE["last_fire"]["n"] == 2
    assert stand_ins(presses) == [{"action": "opener_stand_in", "cue": "s02_l03", "instead": "s02_l05", "by": "host",
                                   "just": False}]


def test_during_the_opener_a_press_of_its_line_presses_the_line_after_it_and_skips_its_own(presses):
    """The flag path: the opener played, s02_l03 not marked yet (pointer still at it), s02_l05 not pressed yet."""
    flag_up()
    res = asyncio.run(follow._play({"n": 2, "i": 0, "cue": "s02_l03", "state": None, "behind": False}, {"cover": 1.0},
                                   "host", skipped=[]))
    assert res["ok"] and not res.get("already") and presses.pressed == [L05] and presses.skipped == [L03]


@pytest.mark.parametrize("l05", [{"state": "running"}, {"state": "done", "at": "now-5"}])
def test_the_line_after_the_opener_just_said_answers_it_nothing_is_pressed(presses, l05):
    flag_up()
    if "at" in l05:
        l05 = {**l05, "at": time.time() - 5}
    presses.marks[key(L05)] = l05
    res = asyncio.run(follow._play(dict(CAND_L03), {"cover": 1.0}, "host", skipped=[{"n": 1, "i": 2}]))
    assert res == {"ok": True, "already": True, "cue": "s02_l05"}
    assert presses.pressed == [] and presses.played == [] and presses.skipped == [(1, 2), L03]
    assert stand_ins(presses)[0]["just"] is True


def test_the_line_after_the_opener_said_a_minute_ago_is_pressed_again(presses):
    presses.marks[key(L03)] = {"state": "skipped"}
    presses.marks[key(L05)] = {"state": "done", "at": time.time() - 60}
    res = asyncio.run(follow._play(dict(CAND_L03), {"cover": 1.0}, "host"))
    assert res["ok"] and not res.get("already") and presses.pressed == [L05] and presses.skipped == [L03]


@pytest.mark.parametrize("state", [None, "done"])
def test_the_same_press_without_the_opener_presses_the_line_itself(presses, state):
    if state is not None:
        presses.marks[key(L03)] = {"state": state}
    event_order.STATE["opener_gen"] = event_order.STATE["gen"] - 1        # (a rehearsal's opener, before a reset)
    res = asyncio.run(follow._play({**CAND_L03, "state": state}, {"cover": 1.0}, "host"))
    assert res["ok"] and presses.pressed == [L03] and presses.skipped == [] and stand_ins(presses) == []
    assert follow.STATE["last_fire"]["cue"] == "s02_l03"


def test_an_extra_line_is_never_stood_in_for(presses):
    """(an extra's id is never a step's: the guard is held down with one that names s02_l03 all the same)"""
    flag_up()
    presses.marks[key(L03)] = {"state": "skipped"}
    res = asyncio.run(follow._play({"n": None, "i": None, "cue": "s02_l03", "extra": True}, {"cover": 1.0}, "host"))
    assert res["ok"] and presses.played == ["s02_l03"] and presses.pressed == [] and stand_ins(presses) == []
    assert presses.skipped == []


def test_the_openers_own_press_of_the_line_after_it_is_untouched(presses):
    """event_order._after_opener: s02_l05 with s02_l03 to skip -- pressed as it is, the skip after it."""
    flag_up()
    res = asyncio.run(follow._play({"n": 2, "i": 1, "cue": "s02_l05"}, None, "card2_open", skipped=[{"n": 2, "i": 0}]))
    assert res["ok"] and presses.pressed == [L05] and presses.skipped == [L03] and stand_ins(presses) == []
    presses.marks[key(L03)] = {"state": "skipped"}                  # (pressed again by staff later: still itself)
    asyncio.run(follow._play({"n": 2, "i": 1, "cue": "s02_l05"}, None, "staff"))
    assert presses.pressed == [L05, L05] and stand_ins(presses) == []


# ---- the whole road: his question through card 2's own decision ----------------------------

@pytest.fixture
def unfaked_play():
    """follow._play as it is before `named` replaces it with its recorder (requested first: see `road`)."""
    return follow._play


@pytest.fixture
def road(unfaked_play, named, monkeypatch):                        # noqa: F811
    """`named` (the real order and host lines, her name first, the gates clear) with the real _play put back: only the
    order's press and skip are faked. The real event file's `card2_open`."""
    monkeypatch.setattr(follow, "_play", unfaked_play)
    monkeypatch.setattr(event_host, "_path", lambda: REAL_EVENT)
    monkeypatch.setitem(event_order.STATE, "opener_gen", None)
    at = {st.get("cue"): (sc["n"], st["i"]) for sc in event_order._scenes() for st in sc["steps"] if st.get("do") == "cue"}
    cue_at = {v: k for k, v in at.items()}
    pressed = []

    async def press(n, i):
        pressed.append((n, i))
        named.marks[event_order._key(n, i)] = {"state": "done", "at": time.time()}
        flat = event_order._flat(event_order._scenes())
        if flat.index((n, i)) > flat.index(tuple(event_order.STATE["last"])):
            event_order.STATE["last"] = (n, i)
        event_cues.STATE["said_log"] = [{"id": cue_at[(n, i)], "at": time.monotonic()}]
        return {"ok": True}

    async def skip(n, i):
        named.marks[event_order._key(n, i)] = {"state": "skipped"}
        return {"ok": True}

    @contextlib.asynccontextmanager
    async def script_press(why="script"):
        yield True

    monkeypatch.setattr(event_order, "press", press)
    monkeypatch.setattr(event_order, "skip", skip)
    monkeypatch.setattr(ceremony, "script_press", script_press)
    monkeypatch.setitem(event_cues.STATE, "preempt_live_until", 0.0)

    def said(*parts, gap=3.0):
        before = len(pressed)
        named.said(*parts, gap=gap)
        return pressed[before:]

    def l05_said_long_ago():
        named.marks[key(at["s02_l05"])] = {"state": "done", "at": time.time() - 60}

    return SimpleNamespace(said=said, at=at, marks=named.marks, pressed=pressed, l05_said_long_ago=l05_said_long_ago)


def test_after_the_opener_his_question_for_her_greeting_plays_the_line_after_it_never_the_greeting(road):
    """The rehearsal 25 Nov 18:22 road: the opener went, s02_l05 followed it, s02_l03 skipped; then "how can you help us"
    (and s02_l03's other questions), out of order and asked again: s02_l05, s02_l03 never."""
    l03, l05 = road.at["s02_l03"], road.at["s02_l05"]
    road.marks[key(l03)] = {"state": "skipped"}
    road.l05_said_long_ago()
    event_order.STATE["last"] = l05
    for text in ("Emma, how can you help us?", "Emma, please introduce yourself."):
        road.l05_said_long_ago()
        assert road.said(text, gap=40) == [l05], text
    assert road.said("Emma, how can you help us?", gap=40) == []                 # (s02_l05 just said: that answered it)
    assert l03 not in road.pressed and road.marks[key(l03)]["state"] == "skipped"
    # the script goes on from there as it did
    assert road.said("Emma, what's make our project difference?", gap=40) == [road.at["s02_l09"]]


def test_his_question_during_the_opener_plays_the_line_after_it_and_skips_the_greeting(road):
    """The flag path: the opener is playing / just over (s02_l03 still the next line, nothing marked) and he asks."""
    l03, l05 = road.at["s02_l03"], road.at["s02_l05"]
    flag_up()
    assert road.said("Emma, how can you help us?") == [l05]
    assert road.marks[key(l03)]["state"] == "skipped" and l03 not in road.pressed
    assert road.said("Emma, how can you help us?", gap=40) == []                 # (asked again at once: answered)


def test_without_the_opener_his_question_plays_her_greeting_as_before(road):
    """Card 2 pressed by hand (card 1 stopped short: no opener) -- s02_l03 is never skipped: it plays, and again."""
    l03 = road.at["s02_l03"]
    assert road.said("Emma, how can you help us?") == [l03]
    assert road.said("Emma, how can you help us?", gap=40) == [l03]


# ---- the opener's hold on card 2's live window (owner 30 Nov, the rehearsal at 00:40) -----------------------------
# "บทของการ์ดสอง อันแรกที่จะพูดต่อกัน ... ยังมีเสียงให้พูดได้ ทำให้มิกิสับสนได้": the window opened 0.6 s before her `then`
# line. Review 30 Nov ~02:30: the hold must be up BEFORE the clip is read off disk (a keeper tick in that gap opened the
# window, and an open window is not closed by the hold).

def test_the_opener_holds_the_window_from_before_its_clip_is_read(opener, take, monkeypatch):
    opener.write(take.rec)
    monkeypatch.setitem(event_order.STATE, "opener_hold_until", 0.0)
    real = event_host.recorded_pcm
    seen = []

    def recorded_pcm(scene):
        seen.append(event_order.opener_holds())
        return real(scene)

    monkeypatch.setattr(event_host, "recorded_pcm", recorded_pcm)
    got = asyncio.run(event_order._card_two_opener())
    assert got["ok"] and seen == [True]
    assert event_order.opener_holds()                    # still held: `then` not pressed yet (`_after_opener` faked)


@pytest.mark.parametrize("how", ["no_clip", "not_played"])
def test_no_hold_when_the_opener_did_not_play(opener, take, monkeypatch, how):
    opener.write(take.rec)
    monkeypatch.setitem(event_order.STATE, "opener_hold_until", 0.0)
    if how == "no_clip":
        monkeypatch.setattr(event_host, "recorded_pcm", lambda scene: (None, "missing"))
    else:
        take.answer = {"ok": False, "error": "still_speaking"}
    asyncio.run(event_order._card_two_opener())
    assert not event_order.opener_holds()                # card 2 listens at once


def test_no_hold_without_a_then_line(opener, take, monkeypatch):
    opener.write({k: v for k, v in take.rec.items() if k != "then"})
    monkeypatch.setitem(event_order.STATE, "opener_hold_until", 0.0)
    asyncio.run(event_order._card_two_opener())
    assert not event_order.opener_holds()


def test_the_keeper_does_not_reopen_the_window_while_the_opener_holds(monkeypatch):
    opened = []
    monkeypatch.setattr(ceremony, "_adhoc_live", lambda now: None)
    monkeypatch.setattr(ceremony, "adhoc_open", lambda **kw: opened.append(kw) or {"ok": True})
    monkeypatch.setitem(follow.STATE, "on", True)
    monkeypatch.setitem(follow.STATE, "paused", False)
    monkeypatch.setitem(follow.STATE, "reopens", 0)
    monkeypatch.setitem(event_order.STATE, "opener_hold_until", time.monotonic() + 30.0)
    follow._reopen_window()
    assert opened == []
    event_order.STATE["opener_hold_until"] = 0.0
    follow._reopen_window()
    assert len(opened) == 1
