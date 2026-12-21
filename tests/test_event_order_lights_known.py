"""She knows whether the lobby lights are on (owner 26 Nov 2026 ~09:00: "หุ่นต้องรู้ไหมว่าไฟเปิดหรือปิดอยู่ อย่างไฟเปิดอยู่ มิกิบอก
ให้เปิด หุ่นก็ต้องตอบประมาณว่า ไฟเปิดแล้ว").

* Before "Turning off/on the lobby lights now" (s08_l06 / s08_l10, pressed or played by card 2) the switches of its
  moment are READ (event_tour.lights_read: Switch.GetStatus only, at most LIGHTS_READ_CAP_S). Every one already as
  asked = "The lobby lights are off." / "…are on." (the next line, one Khun Miki never asks for) plays INSTEAD, nothing
  is switched, its confirm tick and that line are taken. A switch that differs or did not answer, or no lights set:
  the line as before.
* After switching, every switch read back as asked ("done") and card 2 on: that "…are off/on" line follows by itself
  once her line is over (before, staff pressed it). Not after a red stop, with card 2 off, or when he moved on."""
from __future__ import annotations

import asyncio
import io
import urllib.request

import pytest

from app import ceremony_follow, event_cues, event_order, event_tour
from app.config import settings
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures
from tests.test_event_order_lights import _mark, _press_and_settle, lights  # noqa: F401 -- `lights`: the fixture

KINDS = {"s08_l06": {"kind": "host"}, "s08_l08": {"kind": "manual"}, "s08_l10": {"kind": "host"},
         "s08_l12": {"kind": "manual"}, "s02_l03": {"kind": "host"}}


@pytest.fixture
def known(lights, monkeypatch):
    """`lights` (the scene-8 script, lights_now faked) + lights_read faked (`read` = its state, `reads` its moments),
    the host file's kinds pinned, card 2 off unless a test turns it on."""
    seen = {"read": "not", "reads": []}

    async def lights_read(name, cap=None):
        seen["reads"].append(name)
        return {"state": seen["read"], "moment": name, "read": 3, "of": 3, "switches": []}

    monkeypatch.setattr(event_tour, "lights_read", lights_read)
    monkeypatch.setattr(ceremony_follow, "lines", lambda: KINDS)
    monkeypatch.setitem(ceremony_follow.STATE, "on", False)
    monkeypatch.setitem(ceremony_follow.STATE, "paused", False)
    event_order.LIGHTS_RAN.clear()
    seen["lights"] = lights
    yield seen
    event_order.LIGHTS_RAN.clear()


def _played(calls):
    return [c[1] for c in calls if c[0] == "cue"]


# ---- already as asked: the line that says so, nothing switched ----------------------------------------------------

def test_lights_already_off_she_says_they_are_off(known, calls, call, rows):
    known["read"] = "already"
    out = _press_and_settle(8, 0)
    assert out["ok"] and out["result"]["instead"] == {"cue": "s08_l08", "of": "s08_l06", "why": "already_off"}
    assert _played(calls) == ["s08_l08"]                                    # never "Turning off … now"
    assert known["reads"] == ["lobby_off"] and known["lights"]["asked"] == []   # read, nothing switched
    assert _mark(8, 1) == "done" and _mark(8, 2) == "done"                 # the tick and the line: taken
    assert event_order.lights_ran("s08_l06")                                # "turn them back on" is not too early
    row, = [r for r in rows if r["event"] == "ceremony_lights_read"]
    assert row["read"] == "already" and row["instead"] == "s08_l08"
    assert not [r for r in rows if r["event"] == "ceremony_lights"]          # no switching row: nothing switched


def test_lights_already_on_she_says_they_are_on(known, calls, call, rows):
    known["read"] = "already"
    out = _press_and_settle(8, 3)
    assert out["result"]["instead"]["why"] == "already_on" and _played(calls) == ["s08_l12"]
    assert known["reads"] == ["lobby_on"] and known["lights"]["asked"] == []
    assert _mark(8, 4) == "done" and _mark(8, 5) == "done" and _mark(8, 1) is None


@pytest.mark.parametrize("state", ["not", "unknown", "none"])
def test_otherwise_the_line_goes_and_switches_as_before(known, calls, call, rows, state):
    known["read"] = state
    out = _press_and_settle(8, 0)
    assert out["ok"] and "instead" not in out["result"]
    assert _played(calls) == ["s08_l06"] and known["lights"]["asked"] == ["lobby_off"]


def test_another_line_reads_nothing(known, calls, call, rows):
    known["read"] = "already"
    _press_and_settle(2, 0)
    assert known["reads"] == [] and _played(calls) == ["s02_l03"]


def test_no_line_after_it_that_says_so_reads_nothing(known, calls, call, rows, monkeypatch):
    # the next line is one he asks for (not a "…are off" line): there is nothing to say instead
    monkeypatch.setattr(ceremony_follow, "lines", lambda: {**KINDS, "s08_l08": {"kind": "host"}})
    known["read"] = "already"
    _press_and_settle(8, 0)
    assert known["reads"] == [] and _played(calls) == ["s08_l06"]


def test_a_refused_line_takes_nothing(known, calls, call, rows, monkeypatch):
    async def refused(cue_id, *, by="staff", show=None):
        calls.append(("cue", cue_id, by, show))
        return {"ok": False, "error": "busy", "error_th": "ยุ่งอยู่"}

    monkeypatch.setattr(event_cues, "play", refused)
    known["read"] = "already"
    _press_and_settle(8, 0)
    assert _mark(8, 1) is None and _mark(8, 2) is None and not event_order.lights_ran("s08_l06")


def test_a_fresh_order_during_her_line_takes_nothing(known, calls, call, rows, monkeypatch):
    async def play(cue_id, *, by="staff", show=None):
        event_order.STATE["gen"] += 1                                       # "เริ่มลำดับใหม่" meanwhile
        return {"ok": True, "mode": "read"}

    monkeypatch.setattr(event_cues, "play", play)
    known["read"] = "already"
    _press_and_settle(8, 0)
    assert _mark(8, 1) is None and _mark(8, 2) is None and not event_order.LIGHTS_RAN


# ---- switched and read back: card 2 says so by itself -------------------------------------------------------------

@pytest.fixture
def confirm(known, monkeypatch):
    """Card 2 on, nothing audible, his voice quiet, no waits; ceremony_follow._play recorded (`played`)."""
    monkeypatch.setitem(ceremony_follow.STATE, "on", True)
    monkeypatch.setattr(event_order, "LIGHTS_CONFIRM_SETTLE_S", 0.0)
    monkeypatch.setattr(event_order, "LIGHTS_CONFIRM_PAUSE_S", 0.0)
    monkeypatch.setattr(event_cues, "line_audible", lambda now=None: False)
    monkeypatch.setattr(ceremony_follow, "_host_talking", lambda: False)
    played = []

    async def play(cand, res, by, skipped=None):
        played.append((cand, by))
        return {"ok": True}

    monkeypatch.setattr(ceremony_follow, "_play", play)
    known["played"] = played
    return known


def _press_and_wait(n, i):
    async def go():
        result = await event_order.press(n, i)
        for _ in range(300):
            if not event_order._lights_tasks:
                break
            await asyncio.sleep(0.01)
        return result
    return asyncio.run(go())


def test_switched_and_read_back_she_says_they_are_off(confirm, calls, call, rows):
    _press_and_wait(8, 0)
    assert _played(calls) == ["s08_l06"] and confirm["lights"]["asked"] == ["lobby_off"]
    assert confirm["played"] == [({"n": 8, "i": 2, "cue": "s08_l08"}, "lights_confirm")]
    row, = [r for r in rows if r["event"] == "event_order" and r.get("do") == "lights_confirm"]
    assert row["ok"] and row["after"] == "s08_l06"


def test_one_sentence_per_press_the_read_back_line_is_marked_not_said(confirm, calls, call, rows, monkeypatch):
    """Owner 28 Nov (rehearsal): "หุ่นพูด 2 ประโยค มันเลยทำให้คนสับสน" -- CEREMONY_LIGHTS_CONFIRM_LINE off: her lights line
    alone; the read-back line is marked done (the order moves on) and never played."""
    from app.config import settings

    monkeypatch.setattr(settings, "ceremony_lights_confirm_line", False)
    _press_and_wait(8, 0)
    assert _played(calls) == ["s08_l06"] and confirm["played"] == []
    assert event_order.STATE["marks"][event_order._key(8, 2)]["state"] == "done"
    row, = [r for r in rows if r["event"] == "event_order" and r.get("do") == "lights_confirm"]
    assert row["ok"] and row["quiet"] is True and row["cue"] == "s08_l08"


def test_and_they_are_on(confirm, calls, call, rows):
    _press_and_wait(8, 3)
    assert confirm["played"] == [({"n": 8, "i": 5, "cue": "s08_l12"}, "lights_confirm")]


@pytest.mark.parametrize("state", ["partial", "failed", "none"])
def test_not_every_switch_read_back_says_nothing(confirm, calls, call, rows, state):
    confirm["lights"]["answer"] = {"state": state, "done": 1, "of": 3}
    _press_and_wait(8, 0)
    assert confirm["played"] == []


def test_card_two_off_leaves_it_to_staff(confirm, calls, call, rows, monkeypatch):
    monkeypatch.setitem(ceremony_follow.STATE, "on", False)
    _press_and_wait(8, 0)
    assert confirm["played"] == []
    row, = [r for r in rows if r.get("do") == "lights_confirm"]
    assert row["error"] == "follow_off"


def test_card_two_paused_says_nothing(confirm, calls, call, rows, monkeypatch):
    monkeypatch.setitem(ceremony_follow.STATE, "paused", True)
    _press_and_wait(8, 0)
    assert confirm["played"] == []


def _during_the_switching(confirm, monkeypatch, what):
    async def lights_now(name, cap=None):
        confirm["lights"]["asked"].append(name)
        what()
        return {"state": "done", "done": 3, "of": 3, "moment": name}

    monkeypatch.setattr(event_tour, "lights_now", lights_now)


def test_a_red_stop_says_nothing(confirm, calls, call, rows, monkeypatch):
    _during_the_switching(confirm, monkeypatch, event_order.staff_stopped)
    _press_and_wait(8, 0)
    assert confirm["played"] == []
    assert [r["error"] for r in rows if r.get("do") == "lights_confirm"] == ["stopped"]


def test_he_moved_on_says_nothing(confirm, calls, call, rows, monkeypatch):
    def asked_back_on():
        import time as _time

        event_order.STATE["marks"][event_order._key(8, 3)] = {"state": "running", "at": 0, "since": _time.monotonic(),
                                                             "at_step": (8, 3), "cue": "s08_l10", "pending": True}
    _during_the_switching(confirm, monkeypatch, asked_back_on)
    _press_and_wait(8, 0)
    assert confirm["played"] == []
    assert [r["error"] for r in rows if r.get("do") == "lights_confirm"] == ["taken"]


def test_a_step_pressed_before_her_line_is_not_moving_on(confirm, calls, call, rows):
    """Rehearsal 26 Nov 22:31: the globe step, pressed as a test before card 2 even began, sat "done" further down the
    order -- read as "he moved on", and "The lobby lights are off." never came. Only a step taken AFTER her lights line
    was pressed is moving on."""
    import time as _time

    event_order.STATE["marks"][event_order._key(8, 3)] = {"state": "done", "at": 0, "since": _time.monotonic() - 60,
                                                         "at_step": (8, 3)}
    _press_and_wait(8, 0)
    assert confirm["played"] == [({"n": 8, "i": 2, "cue": "s08_l08"}, "lights_confirm")]


def test_already_said_by_staff_says_nothing(confirm, calls, call, rows, monkeypatch):
    def staff_pressed_it():
        import time as _time

        event_order.STATE["marks"][event_order._key(8, 2)] = {"state": "done", "at": 0, "since": _time.monotonic(),
                                                             "at_step": (8, 2)}
    _during_the_switching(confirm, monkeypatch, staff_pressed_it)
    _press_and_wait(8, 0)
    assert confirm["played"] == []


def test_already_as_asked_has_no_second_confirm(confirm, calls, call, rows):
    confirm["read"] = "already"
    _press_and_wait(8, 0)
    assert _played(calls) == ["s08_l08"] and confirm["played"] == []       # said once, by the swap


# ---- the read itself: read-only, every switch, a cap -----------------------------------------------------------------

LOBBY = "lobby_off:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;lobby_on:on:192.168.79.61/0"


@pytest.mark.parametrize("states, want", [
    ({("192.168.79.61", 0): "off", ("192.168.79.61", 1): "off", ("192.168.79.62", 0): "off"}, "already"),
    ({("192.168.79.61", 0): "on", ("192.168.79.61", 1): "off", ("192.168.79.62", 0): "off"}, "not"),
    ({("192.168.79.61", 0): "off", ("192.168.79.61", 1): None, ("192.168.79.62", 0): "off"}, "unknown"),
    ({("192.168.79.61", 0): "on", ("192.168.79.61", 1): None, ("192.168.79.62", 0): "off"}, "not"),
])
def test_lights_read_states(monkeypatch, states, want):
    monkeypatch.setattr(settings, "ceremony_lights", LOBBY)
    monkeypatch.setattr(event_tour, "_read_switch", lambda ip, ch: states[(ip, ch)])
    out = asyncio.run(event_tour.lights_read("lobby_off"))
    assert out["state"] == want and out["of"] == 3


def test_lights_read_none_without_lights(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", "")
    assert asyncio.run(event_tour.lights_read("lobby_off"))["state"] == "none"
    monkeypatch.setattr(settings, "ceremony_lights", LOBBY)
    assert asyncio.run(event_tour.lights_read("card1"))["state"] == "none"


def test_lights_read_is_capped(monkeypatch):
    import time

    monkeypatch.setattr(settings, "ceremony_lights", LOBBY)

    def slow(ip, ch):
        time.sleep(0.4)
        return "on"

    monkeypatch.setattr(event_tour, "_read_switch", slow)
    began = time.monotonic()
    out = asyncio.run(event_tour.lights_read("lobby_on", cap=0.05))
    assert out["state"] == "unknown"
    assert time.monotonic() - began < 1.0                                  # (asyncio.run waits the thread out)


@pytest.mark.parametrize("body, want", [
    (b'{"id":0,"output":false}', "off"), (b'{"id":0,"output":true}', "on"),
    (b'<html>router</html>', None), (b'{"output":"on"}', None), (b'[1]', None),
])
def test_read_switch_reads_only_a_shelly_status(monkeypatch, body, want):
    urls = []

    def urlopen(url, timeout=None):
        urls.append(url)
        return io.BytesIO(body)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert event_tour._read_switch("192.168.79.61", 1) == want
    assert urls == ["http://192.168.79.61/rpc/Switch.GetStatus?id=1"]     # never Switch.Set


def test_read_switch_that_does_not_answer(monkeypatch):
    def urlopen(url, timeout=None):
        raise OSError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert event_tour._read_switch("192.168.79.61", 0) is None


# ---- the cards page is told which lines she says herself ------------------------------------------------------------

def _flagged(snap):
    return [(sc["n"], st["i"]) for sc in snap["scenes"] for st in sc["steps"] if st.get("after_lights")]


def test_the_snapshot_flags_the_lines_said_after_the_lights(known, calls, call, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", LOBBY + ";lobby_on:on:192.168.79.62/0")
    assert _flagged(asyncio.run(event_order.snapshot())) == [(8, 2), (8, 5)]


def test_no_lights_set_no_flags(known, calls, call, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", "")
    assert _flagged(asyncio.run(event_order.snapshot())) == []
    monkeypatch.setattr(settings, "ceremony_lights", "lobby_off:off:192.168.79.61/0")   # only the off moment
    assert _flagged(asyncio.run(event_order.snapshot())) == [(8, 2)]
