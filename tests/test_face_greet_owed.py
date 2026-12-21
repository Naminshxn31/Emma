"""FACE_GREET_OWED (owner 14 Dec 2026: "ปรับเรื่องการเห็นหน้าแล้วทักหน่อย บางทีมันยังไม่ทักเลย แต่พอเห็นมันก็ขึ้นว่า
ทักไปแล้ว แล้วต้องรอ ซึ่งยังไม่ทักเลย").

Robot log, 14 Dec 10:36:02: the camera named the owner (0.547) on a call he had muted by a tap 22 s before; the
greeter did not greet ("live_session") and the 600 s cooldown `see()` sets at the decision made every later frame
"พีท ทักไปแล้ว". The call idled out at 10:37:45 and nobody greeted him. 16 Nov-14 Dec: 43 named decisions not greeted
against 22 greeted. The owed greeting of the Emma Event app (29 Nov, facewatch `Watcher.owe`) now runs on every call
but the ceremony app's when the switch is on; strangers not greeted are said so, and are not asked about again."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from app import events, faces, facewatch, greeter
from app import session as session_module
from app.config import settings
from tests.test_facewatch import ALICE, FRAME, _at_score, _sees, _unit, _watcher

ROOT = Path(__file__).resolve().parent.parent


class _Call:
    def __init__(self, profile="condo", muted_by_tap=False):
        self.profile = profile
        self._page_muted = muted_by_tap
        self._page_muted_why = "mute_tap" if muted_by_tap else None


@pytest.fixture
def owed_on(monkeypatch):
    monkeypatch.setattr(settings, "face_greet_owed", True)
    monkeypatch.setattr(session_module, "_active", _Call("condo"))


def _known(name="ต้า", owed=False):
    return facewatch.Sighting(kind="known", name=name, score=0.7, meta={"group": "staff"}, owed=owed)


def _look(w, t):
    """Two frames: a remembered face confirms like a new one before its verdict shows."""
    w.see(FRAME, now=t)
    return w.see(FRAME, now=t + 0.5)


def _stranger_seen(monkeypatch, w, vec, now):
    """One confirmed stranger (confirm_frames=1): their Sighting, with the face remembered."""
    _sees(monkeypatch, vec)
    w.see(FRAME, now=now)                                             # (a stranger takes two frames)
    s = w.see(FRAME, now=now + 0.5)
    assert s is not None and s.kind == "stranger" and s.stranger_ref is not None
    return s


# -- the switch ---------------------------------------------------------------------------------------------------

def test_off_by_default_and_the_robot_turns_it_on():
    assert facewatch.Sighting(kind="known", name="x", score=1).stranger_ref is None
    env = (ROOT / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    assert "FACE_GREET_OWED=true" in [ln for ln in env.splitlines() if not ln.startswith("#")]
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "FACE_GREET_OWED=false" in example.splitlines()
    src = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assert '_get_bool("FACE_GREET_OWED", False)' in src


def test_off_the_sales_call_keeps_its_cooldown(monkeypatch):
    monkeypatch.setattr(session_module, "_active", _Call("condo"))
    w = _watcher()
    assert greeter._owe(w, _known()) is False and not w.owes("ต้า")


def test_on_every_call_owes_but_the_ceremony_apps(owed_on, monkeypatch):
    w = _watcher()
    assert greeter._owe(w, _known()) is True and w.owes("ต้า")      # the sales app's call
    w.forget()
    monkeypatch.setattr(session_module, "_active", None)              # no call: the greeting rings one later
    assert greeter._owe(w, _known()) is True
    w.forget()
    monkeypatch.setattr(session_module, "_active", _Call("ceremony"))
    assert greeter._owe(w, _known()) is False and not w.owes("ต้า")


def test_an_owed_greeting_survives_the_sales_call_and_goes_with_the_ceremony_app(owed_on, monkeypatch):
    w = _watcher()
    w.owe("ต้า")
    owed = _known(owed=True)
    assert greeter._owed_still(w, owed) is owed                       # (off, the sales call dropped it: #9)
    monkeypatch.setattr(session_module, "_active", _Call("ceremony"))
    assert greeter._owed_still(w, owed) is None and not w.owes("ต้า")


# -- the owner's morning ------------------------------------------------------------------------------------------

def test_named_on_a_call_muted_by_a_tap_is_owed_then_greeted_when_the_call_ends(owed_on, monkeypatch):
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    muted = _Call("condo", muted_by_tap=True)
    monkeypatch.setattr(session_module, "_active", muted)
    assert greeter._conversation_state(muted) == "exchange"           # no greeting on that call (review 6 Nov)
    assert greeter._muted_by_tap(muted)
    _sees(monkeypatch, ALICE)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    clock = {"t": 1000.0}
    monkeypatch.setattr(facewatch.time, "monotonic", lambda: clock["t"])   # the greeter owes on this clock

    def at(t):
        clock["t"] = 1000.0 + t
        return w.see(FRAME, now=clock["t"])

    first = at(0)
    assert first.name == "ต้า"
    assert greeter._owe(w, first) is True
    assert at(5) is None
    assert "ยังไม่ได้ทัก" in w.status["verdict"] and "ทักไปแล้ว" not in w.status["verdict"]
    again = at(w.OWED_RETRY_S + 1)                                    # still on the muted call
    assert again.owed and greeter._owe(w, again)
    monkeypatch.setattr(session_module, "_active", None)              # the call idled out (10:37:45)
    later = at(103)
    assert later is not None and later.owed is True
    assert greeter._owed_still(w, later) is later                     # rings a call and greets
    text = greeter.greeting_for(later)
    assert "ยืนอยู่หน้าหุ่นมาสักพัก" in text and "เพิ่งเดินเข้ามา" not in text
    assert "ห้ามเรียกชื่ออีก" in text                                   # the sales app: the name for this sentence


def test_not_muted_and_free_is_not_the_muted_wording(monkeypatch):
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    assert not greeter._muted_by_tap(_Call("condo"))
    assert not greeter._muted_by_tap(None)
    waiting = _Call("condo")
    waiting._page_muted, waiting._page_muted_why = True, "hold_waiting"   # the camera's own line: its greeting opens it
    assert not greeter._muted_by_tap(waiting)
    monkeypatch.setattr(settings, "face_greet_lapse_s", 0.0)          # (the old rule never reads the tap)
    assert not greeter._muted_by_tap(_Call("condo", muted_by_tap=True))


def test_a_greeting_that_goes_out_is_paid_and_reads_greeted(owed_on, monkeypatch):
    from app import events

    async def fake_announce(text, **kwargs):
        return True

    monkeypatch.setattr(events, "announce", fake_announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    _sees(monkeypatch, ALICE)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    t0 = time.monotonic()
    s = w.see(FRAME, now=t0)
    greeter._owe(w, s)
    assert w.owes("ต้า")
    asyncio.run(greeter._greet(_known(owed=True), w))
    assert not w.owes("ต้า")
    assert w.see(FRAME, now=t0 + 40) is None and "ทักไปแล้ว" in w.status["verdict"]


# -- strangers ----------------------------------------------------------------------------------------------------

def test_a_stranger_not_greeted_is_not_ทักแล้ว_and_is_not_asked_about_again(owed_on, monkeypatch):
    w = _watcher(confirm_frames=1, cooldown_s=600)
    stranger = _unit(0, 0, 0, 1)
    s = _stranger_seen(monkeypatch, w, stranger, now=0)
    assert greeter._owe(w, s) is False                                # not owed...
    for t in (5, 20, 200):
        assert _look(w, t) is None                                    # ...nor asked about again
        assert "ไม่ได้ทัก" in w.status["verdict"] and "ทักแล้ว" not in w.status["verdict"]


def test_off_a_stranger_not_greeted_reads_as_before(monkeypatch):
    monkeypatch.setattr(session_module, "_active", _Call("condo"))
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    assert greeter._owe(w, s) is False
    assert _look(w, 5) is None and "(ทักแล้ว)" in w.status["verdict"]


def test_off_a_stranger_greeting_that_did_not_go_out_still_reads_greeted(monkeypatch):
    from app import events

    async def fake_announce(text, **kwargs):
        return False

    monkeypatch.setattr(events, "announce", fake_announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(session_module, "_active", _Call("condo"))
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    asyncio.run(greeter._greet(s, w))
    assert "greeting" not in w._strangers[-1]
    assert _look(w, 2) is None and "(ทักแล้ว)" in w.status["verdict"]


def test_the_strangers_greeting_is_told_back_pending_then_sent_or_unsent(owed_on, monkeypatch):
    from app import events

    seen = {}

    async def fake_announce(text, **kwargs):
        _look(w, 1)                                                   # frames while it is being sent
        seen["during"] = w.status["verdict"]
        return seen.get("ok", True)

    monkeypatch.setattr(events, "announce", fake_announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    asyncio.run(greeter._greet(s, w))
    assert "รอจังหวะ" in seen["during"]
    assert _look(w, 2) is None and "(ทักแล้ว)" in w.status["verdict"]
    w2 = _watcher(confirm_frames=1, cooldown_s=600)
    s2 = _stranger_seen(monkeypatch, w2, _unit(0, 0, 0, 1), now=0)
    w = w2
    seen["ok"] = False                                                # the call never came / she began answering
    asyncio.run(greeter._greet(s2, w2))
    assert _look(w2, 2) is None and "ไม่ได้ทัก" in w2.status["verdict"]


def test_a_wait_for_a_quiet_moment_that_ends_in_her_talk_marks_the_stranger_unsent(owed_on, monkeypatch):
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    call = _Call("condo", muted_by_tap=True)                          # "exchange" at the first look
    monkeypatch.setattr(session_module, "_active", call)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    greeter._stranger_greeting(w, s, "pending")
    asyncio.run(greeter._greet_when_quiet(w, s, call))
    assert _look(w, 2) is None and "ไม่ได้ทัก" in w.status["verdict"]


def test_a_wait_the_ceremony_call_takes_over_is_not_left_pending(owed_on, monkeypatch):
    """Review 14 Dec: the wait began on the sales call, the ceremony app's call came up during it (no call owes
    there) -- the answer to "pending" must still land, not "รอจังหวะทัก" on the screen for ever."""
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    call = _Call("condo")
    monkeypatch.setattr(session_module, "_active", call)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    greeter._stranger_greeting(w, s, "pending")
    monkeypatch.setattr(session_module, "_active", _Call("ceremony"))     # the line changed under the wait
    asyncio.run(greeter._greet_when_quiet(w, s, call))
    assert [e.get("greeting") for e in w._strangers] == ["unsent"]
    assert _look(w, 2) is None and "ไม่ได้ทัก" in w.status["verdict"]


def test_a_send_the_ceremony_call_takes_over_is_not_left_pending(owed_on, monkeypatch):
    """(the same in `_greet` itself: the ring brought the ceremony app's call, the text was dropped -- `_owe` marks
    nothing there, the answer to "pending" still lands)"""
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)

    async def announce(text, **kw):
        monkeypatch.setattr(session_module, "_active", _Call("ceremony"))
        return False

    monkeypatch.setattr(events, "announce", announce)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    asyncio.run(greeter._greet(s, w))
    assert [e.get("greeting") for e in w._strangers] == ["unsent"]


def _sees_at(monkeypatch, vec, box):
    from app import faces

    face = faces.Face(tuple(box), 0.9, vec)
    monkeypatch.setattr(faces, "locate", lambda frame, det_size=640: [face])


def test_a_name_read_elsewhere_in_the_frame_while_its_stranger_waits_is_paid_by_that_greeting(owed_on, monkeypatch):
    """(the vector rule records the name too, not only the same-spot rule: the head turned, the box moved)"""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _at_score(0.40), now=0)       # at (0, 0, 200, 200)
    greeter._stranger_greeting(w, s, "pending")
    _sees_at(monkeypatch, _at_score(0.60), (400, 200, 600, 400))      # the same face, elsewhere in the frame
    named = w.see(FRAME, now=5)
    assert named is not None and named.name == "ต้า"
    monkeypatch.setattr(facewatch.time, "monotonic", lambda: 5.0)
    assert greeter._owe(w, named) is True
    greeter._stranger_greeting(w, s, "sent")
    assert not w.owes("ต้า")


def test_the_same_spot_rule_counts_from_the_greeting_not_the_decision(owed_on, monkeypatch):
    """A stranger decided at 0 and greeted at 15 (a wait for a quiet moment): their name read in that spot at 25 is
    the person just greeted -- 10 s after the greeting, not 25 after the decision."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _at_score(0.40), now=0)
    greeter._stranger_greeting(w, s, "pending")
    assert w.stranger_greeting(s.stranger_ref, "sent", now=15) is True
    _sees(monkeypatch, _at_score(0.60, other=9))                      # (no vector match: the spot decides)
    assert w.see(FRAME, now=25) is None and "ยืนจุดที่เพิ่งทักแบบไม่มีชื่อ" in w.status["verdict"]


def test_off_the_blur_of_a_name_greeted_still_swallows_it_in_the_same_spot(monkeypatch):
    """(the same-spot rule skips only the blur of a name still owed, as the vector rule does)"""
    w = _watcher(confirm_frames=1, cooldown_s=10)
    _sees(monkeypatch, _at_score(0.60))
    assert w.see(FRAME, now=0).name == "ต้า"
    _sees(monkeypatch, _at_score(0.40))
    w.see(FRAME, now=0.5)
    assert w.see(FRAME, now=1) is None and w._strangers[-1].get("blur")
    w.see(FRAME, now=8)                                               # the blur again: kept in memory
    _sees(monkeypatch, _at_score(0.60, other=9))                      # named past the 10 s cooldown, another vector
    assert w.see(FRAME, now=12) is None and "ยืนจุดที่เพิ่งทักแบบไม่มีชื่อ" in w.status["verdict"]


def test_a_wait_the_walk_up_takes_over_reads_greeted_as_before(owed_on, monkeypatch):
    """("approach": the walk up to them greets them -- a face greeted, not one never greeted)"""
    from app import face_approach

    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(settings, "face_approach", True)
    monkeypatch.setattr(face_approach, "holds_greeting", lambda sighting: True)
    monkeypatch.setattr(greeter, "_conversation_state", lambda *a, **k: None)
    monkeypatch.setattr(greeter, "_still_there", lambda *a, **k: True)
    call = session_module._active
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    greeter._stranger_greeting(w, s, "pending")
    asyncio.run(greeter._greet_when_quiet(w, s, call))
    assert [e.get("greeting") for e in w._strangers] == ["sent"]
    assert _look(w, 2) is None and "(ทักแล้ว)" in w.status["verdict"]


def test_an_answer_never_marks_a_face_nobody_marked_pending(monkeypatch):
    """Off (or a call that owes nothing): "sent"/"unsent" only answer a "pending" -- an unmarked face stays as before."""
    monkeypatch.setattr(session_module, "_active", None)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)
    greeter._stranger_greeting(w, s, "unsent")
    assert "greeting" not in w._strangers[0]
    assert w.stranger_greeting(s.stranger_ref, "unsent", only_if_pending=True) is False
    w._strangers[0]["greeting"] = "pending"
    assert w.stranger_greeting(s.stranger_ref, "unsent", only_if_pending=True) is True
    assert w._strangers[0]["greeting"] == "unsent"


def test_stranger_greeting_needs_a_known_face_and_state():
    w = _watcher()
    assert w.stranger_greeting(None, "sent") is False
    assert w.stranger_greeting(99, "sent") is False
    w._strangers.append({"vec": _unit(0, 0, 0, 1), "at": 0.0, "greeted_at": 0.0, "n": 7})
    assert w.stranger_greeting(7, "bogus") is False
    assert w.stranger_greeting(7, "unsent") is True and w._strangers[0]["greeting"] == "unsent"


# -- a colleague named after an anonymous decision ----------------------------------------------------------------

def test_named_after_a_stranger_decision_never_greeted_is_greeted_by_name(owed_on, monkeypatch):
    """The owner at 10:32:33 and 10:34:10 (0.468, 0.502: "a stranger", not greeted) was named at 10:36:02: the name
    is not swallowed as "the person just greeted anonymously" -- nobody greeted him."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    turned = _at_score(0.40)                                          # him, head turned: under the bar
    s = _stranger_seen(monkeypatch, w, turned, now=0)
    greeter._owe(w, s)                                                # not greeted (she was talking)
    _sees(monkeypatch, _at_score(0.60))                               # facing: named, and close to `turned`
    named = w.see(FRAME, now=5)
    assert named is not None and named.name == "ต้า"
    assert all(e.get("n") != s.stranger_ref for e in w._strangers)    # the anonymous one is forgotten


def test_a_stranger_still_waiting_to_be_greeted_does_not_swallow_the_name(owed_on, monkeypatch):
    """Review 14 Dec (reproduced): a stranger waiting for a quiet moment ("pending") read as "the person just greeted
    anonymously" -- the name was paid by it, the wait then ended unsent, and nobody was greeted while the lens said
    ทักไปแล้ว. The name now decides, the waiting face is kept, and nothing is paid."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _at_score(0.40), now=0)
    greeter._stranger_greeting(w, s, "pending")
    _sees(monkeypatch, _at_score(0.60))
    named = w.see(FRAME, now=5)
    assert named is not None and named.name == "ต้า"
    assert [e.get("greeting") for e in w._strangers] == ["pending"]
    assert "เพิ่งทักแบบไม่มีชื่อ" not in w.status["verdict"]


def test_the_name_owed_behind_a_waiting_stranger_is_not_greeted_twice_once_that_greeting_goes_out(owed_on,
                                                                                                    monkeypatch):
    """...and when the waiting greeting did go out ("Hello, I'm Emma" to this very person), the owed name is paid
    there and then (review 14 Dec: its retry was "ยืนอยู่มาสักพัก ยังไม่ได้ทัก" to somebody she had just greeted) --
    not a second hello."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _at_score(0.40), now=0)
    greeter._stranger_greeting(w, s, "pending")
    _sees(monkeypatch, _at_score(0.60))
    named = w.see(FRAME, now=5)
    monkeypatch.setattr(facewatch.time, "monotonic", lambda: 5.0)     # (`owe` reads the clock itself)
    assert greeter._owe(w, named) is True                             # the greeter's "another_waiting"
    greeter._stranger_greeting(w, s, "sent")
    assert not w.owes("ต้า")                                          # paid by the greeting that went out
    retry = w.see(FRAME, now=5 + w.OWED_RETRY_S + 1)
    assert retry is None and "ยังไม่ได้ทัก" not in w.status["verdict"]


def test_the_name_owed_behind_a_waiting_stranger_is_greeted_when_that_greeting_did_not_go_out(owed_on, monkeypatch):
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _at_score(0.40), now=0)
    greeter._stranger_greeting(w, s, "pending")
    _sees(monkeypatch, _at_score(0.60))
    named = w.see(FRAME, now=5)
    monkeypatch.setattr(facewatch.time, "monotonic", lambda: 5.0)     # (`owe` reads the clock itself)
    assert greeter._owe(w, named) is True
    greeter._stranger_greeting(w, s, "unsent")
    retry = w.see(FRAME, now=5 + w.OWED_RETRY_S + 1)
    assert retry is not None and retry.name == "ต้า" and retry.owed is True


def test_named_after_an_anonymous_greeting_that_went_out_is_still_not_greeted_twice(monkeypatch):
    w = _watcher(confirm_frames=1, cooldown_s=600)
    _stranger_seen(monkeypatch, w, _at_score(0.40), now=0)            # greeted (nothing said otherwise)
    _sees(monkeypatch, _at_score(0.60))
    assert w.see(FRAME, now=5) is None and "เพิ่งทักแบบไม่มีชื่อ" in w.status["verdict"]


def test_the_same_spot_rule_skips_a_stranger_never_greeted(owed_on, monkeypatch):
    w = _watcher(confirm_frames=1, cooldown_s=600)
    s = _stranger_seen(monkeypatch, w, _unit(0, 0, 0, 1), now=0)     # garbage: matches nobody
    greeter._owe(w, s)
    _sees(monkeypatch, ALICE)                                         # the same box, 5 s later
    assert w.see(FRAME, now=5).name == "ต้า"
    w2 = _watcher(confirm_frames=1, cooldown_s=600)
    _stranger_seen(monkeypatch, w2, _unit(0, 0, 0, 1), now=0)        # greeted: same arrival, as before
    _sees(monkeypatch, ALICE)
    assert w2.see(FRAME, now=5) is None and "ยืนจุดที่เพิ่งทัก" in w2.status["verdict"]


def test_the_blur_of_an_owed_name_does_not_pay_it(monkeypatch):
    """Named, owed (she was talking), then the same face blurred in the same spot: remembered as their blur. The
    retry 12 s later must not find "an anonymous greeting in the same spot" and pay the debt -- the blur is no
    greeting (the Event app's owed greeting had this hole since 30 Nov)."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    _sees(monkeypatch, ALICE)
    assert w.see(FRAME, now=0).name == "ต้า"
    w.owe("ต้า", now=0)
    _sees(monkeypatch, _unit(0, 0, 0, 1))
    w.see(FRAME, now=0.5)
    assert w.see(FRAME, now=1) is None
    assert "ยังไม่ได้ทัก" in w.status["verdict"] and "เพิ่งทักชื่อ" not in w.status["verdict"]
    w.see(FRAME, now=1.5)
    assert w.see(FRAME, now=2) is None                                # the blur seen again: not "ทักแล้ว" either
    assert "จะทักตอนว่าง" in w.status["verdict"]
    _sees(monkeypatch, ALICE)
    retry = w.see(FRAME, now=w.OWED_RETRY_S + 1)                     # inside the 20 s same-spot window
    assert retry is not None and retry.owed is True and w.owes("ต้า")


def test_a_blur_close_to_the_named_face_does_not_pay_it_either(monkeypatch):
    """The blur's vector under the naming bar against the gallery can still be near the live face's own (0.97 here):
    the vector rule must skip it too, not only the same-spot rule."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    _sees(monkeypatch, _at_score(0.60))
    assert w.see(FRAME, now=0).name == "ต้า"
    w.owe("ต้า", now=0)
    _sees(monkeypatch, _at_score(0.40))                               # a stranger by the gallery, the same box
    w.see(FRAME, now=0.5)
    assert w.see(FRAME, now=1) is None and w._strangers and w._strangers[-1].get("blur")
    _sees(monkeypatch, _at_score(0.60))
    retry = w.see(FRAME, now=w.OWED_RETRY_S + 1)
    assert retry is not None and retry.owed is True and w.owes("ต้า")


def test_the_blur_of_a_name_greeted_still_reads_as_before(monkeypatch):
    w = _watcher(confirm_frames=1, cooldown_s=600)
    _sees(monkeypatch, ALICE)
    assert w.see(FRAME, now=0).name == "ต้า"
    _sees(monkeypatch, _unit(0, 0, 0, 1))
    w.see(FRAME, now=0.5)
    assert w.see(FRAME, now=1) is None and "เพิ่งทักชื่อ" in w.status["verdict"]


def test_off_the_blur_of_a_name_greeted_still_swallows_that_name_later(monkeypatch):
    """Review 14 Dec: the blur rule changed only for a name still owed. Greeted (nothing owed), the blur kept alive by
    its own frames still answers the same face named after the cooldown, as it always did."""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    _sees(monkeypatch, _at_score(0.60))
    assert w.see(FRAME, now=0).name == "ต้า"
    _sees(monkeypatch, _at_score(0.40))
    w.see(FRAME, now=0.5)
    assert w.see(FRAME, now=1) is None and w._strangers[-1].get("blur")
    w.see(FRAME, now=400)                                             # the blur again: its memory refreshed
    _sees(monkeypatch, _at_score(0.60))
    assert w.see(FRAME, now=650) is None and "เพิ่งทักแบบไม่มีชื่อ" in w.status["verdict"]


def test_a_named_person_waiting_for_a_quiet_moment_is_owed_from_the_start(owed_on, monkeypatch):
    """Review 14 Dec: the wait for somebody's sentence to end showed "ทักไปแล้ว" for up to 12 s. A named decision is
    owed when the wait begins (the camera loop's "pending" branch)."""
    from app import camera, events, wake

    owed, waits = [], []

    class _Watcher:
        threshold, cooldown_s, someone_at = 0.45, 600.0, None

        def __init__(self):
            self.n = 0

        def see(self, frame, now=None):
            self.n += 1
            return _known() if self.n == 1 else None

        def owe(self, name, now=None):
            owed.append(name)
            return True

    async def quiet(watcher, sighting, session):
        waits.append(sighting.name)

    async def ring(reason="server"):
        return 0

    async def announce(*a, **k):
        return True

    class _Cap:
        def __init__(self):
            self.frames = [object()] * 3

        def read(self):
            return (True, self.frames.pop(0)) if self.frames else (False, None)

        def release(self):
            pass

    monkeypatch.setattr(facewatch.Watcher, "from_settings", classmethod(lambda cls: _Watcher()))
    monkeypatch.setattr(camera, "open_camera", lambda *a, **k: _Cap())
    monkeypatch.setattr(wake, "summon", ring)
    monkeypatch.setattr(events, "announce", announce)
    monkeypatch.setattr(greeter, "_conversation_state", lambda *a, **k: "pending")
    monkeypatch.setattr(greeter, "_greet_when_quiet", quiet)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(settings, "face_fps", 100.0)
    monkeypatch.setattr(greeter, "MAX_EMPTY_READS", 2)
    asyncio.run(greeter.run())
    assert waits == ["ต้า"] and owed == ["ต้า"]


def test_a_second_face_close_enough_is_not_mistaken_for_the_blur(monkeypatch):
    """(unchanged) somebody in another box is a stranger of their own"""
    w = _watcher(confirm_frames=1, cooldown_s=600)
    _sees(monkeypatch, ALICE)
    assert w.see(FRAME, now=0).name == "ต้า"
    other = faces.Face((400, 0, 600, 200), 0.9, _unit(0, 0, 0, 1))
    monkeypatch.setattr(faces, "locate", lambda frame, det_size=640: [other])
    w.see(FRAME, now=1)
    assert w.see(FRAME, now=2).kind == "stranger"
