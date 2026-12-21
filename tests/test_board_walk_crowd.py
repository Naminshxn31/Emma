"""board_walk's glides in a crowd (crowd review 26 Nov 2026, before the 25-26 Nov launch's second day).

On the day the lobby is full of guests. Two ways a glide used to end at once that a guest standing still causes:
* the board's own PATH_OCCUPIED / ROBOT_BLOCKED -- someone in front of a sonar outside the lidar's strip (this board's
  ultra_obstacle_hold_in_front_dist is 0.5) -- was "board event (bumper?)", a stop, card 1 over;
* the base holding itself for what its sonar sees, with the lidar strip clear, was the stall "asked to go and not moving
  (caught on something below the lidar?)", a stop after ~3 s.
With a route's patience (event_walk's) both are stood out now (board_walk GLIDE_HOLD_EVENTS) -- by what the FRONT SONARS
say (review 26 Nov round 6): the board's event = she stands at 0 (no creep) until the sonars and the lidar's strip are
clear; a stall with the strip clear is held and crept out of only while a front sonar reads under 0.5 m. A stall with
the sonars clear or unreadable is the stop at once it was before 26 Nov -- that is what an E-STOP pressed mid-glide looks
like (the board does not report it), and a creep there drove her on by herself when it was let go. The bumper and a
device error stay a stop at once; a route with no patience is as before; the retries never push long against what the
lidar cannot see; a stall that does not go away is still the stop it was. Whether the base says PATH_OCCUPIED in velocity
control at all is NOT known (never seen on the robot): the injected events here are the "if it does" case -- if it never
does, nothing changed. The sonars are the world's (`FloorWorld.front_sonars`, clear unless a test says otherwise).

Walked in the simulated lobby (scripts/floor_sim.py -- not a measurement of the robot).
"""
from __future__ import annotations

import math

import pytest

from app import event_walk
from tests.test_board_walk_glide import _walk, _world
from tests.test_floor_sim import fs, today  # noqa: F401 -- `today` is a fixture, used by name

LINE = [{"glide": [[-9.53, -2.09]], "speed": 0.42, "label": "x"}]
START = (-8.92, -4.24, 106.0)


def _board_says(w, kind: str, frm: float, to: float):
    """The board's events: `kind` every read between `frm` and `to` s into the walk (the bumper of the world kept)."""
    real, t0 = w.events, w.base.t

    def events():
        out = list(real())
        if frm <= w.base.t - t0 < to:
            out.append({"type": kind})
        return out

    w.events = events


def _wheels_held(w, frm: float, to: float):
    """The base does not move between `frm` and `to` s into the walk whatever is asked (the board holding the wheels for
    what its sonar sees, outside the lidar's strip): what was asked is kept in `w.asked` [(t, vx)]."""
    real, t0, b = w.base.step, w.base.t, w.base
    w.asked = []

    def step(vx, om):
        w.asked.append((b.t - t0, vx))
        if frm <= b.t - t0 < to:
            x, y, yaw = b.x, b.y, b.yaw
            real(vx, om)
            b.x, b.y, b.yaw, b.v, b.w = x, y, yaw, 0.0, 0.0
        else:
            real(vx, om)

    w.base.step = step


def _sonar_reads(w, metres, frm: float, to: float, sid: int = 0):
    """Front sonar `sid` reads `metres` between `frm` and `to` s into the walk (None = the read fails), clear otherwise."""
    t0 = w.base.t

    def read():
        out = dict(w.SONARS_CLEAR)
        if frm <= w.base.t - t0 < to:
            if metres is None:
                return None
            out[sid] = metres
        return out

    w.sonar_fn = read


def _holds(events):
    return [e.get("by") for e in events if "held" in e]


def test_the_boards_path_occupied_is_stood_out_and_she_goes_on(today):  # noqa: F811
    """The board's event with a sonar seeing someone: she stands at 0 -- no creep -- until the sonars have read clear
    for GLIDE_SONAR_CLEAR_S (the board stopped saying it at 3 s, the sonar at 7 s), then on at her speed. Said just after
    she set off (0.5 s): she is still where it held her when it lets her go -- a creep's place, were there one."""
    w = _world(today, START)
    _board_says(w, "PATH_OCCUPIED", 0.5, 3.0)
    _sonar_reads(w, 0.30, 0.5, 7.0)
    _wheels_held(w, 1e9, 1e9)                                   # nothing held: what was asked, kept
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "done", (reason, said)
    assert "board" in _holds(events) and any("moving" in e for e in events), events
    assert not any("blocked" in e for e in events)
    x, y, _ = w.base.x, w.base.y, w.base.yaw
    assert math.hypot(x + 9.53, y + 2.09) < 0.35, (x, y)
    assert not [vx for t, vx in w.asked if 0.8 <= t < 7.9 and vx > 0.0], "asked to move while the board held her"
    again = next(t for t, vx in w.asked if t > 0.8 and vx > 0.01)
    assert again >= 8.0 - 0.15, again                           # the sonar clear 1 s first, not the board's 3 s
    # at her speed, not a creep: ramped past the creep's 0.15 m/s within a second (a creep would be held to it
    # until she is 0.15 m out of the hold, ~1 s)
    assert max(vx for t, vx in w.asked if again <= t < again + 0.8) > 0.15 + 0.05


def test_a_board_hold_stays_the_boards_while_someone_stands_in_the_strip(today):  # noqa: F811
    """The board's hold ends only with the strip clear too: someone in her way when the sonars clear keeps it the
    BOARD's hold (app/event_tour.py's still-wheels clock runs for it) -- not handed to the lidar's, then on."""
    ahead = math.radians(START[2])
    person = (START[0] + 1.0 * math.cos(ahead), START[1] + 1.0 * math.sin(ahead))
    w = _world(today, START, people=[{"at": person, "from_s": 0.0, "to_s": 8.0}])
    _board_says(w, "PATH_OCCUPIED", 2.0, 3.0)
    _wheels_held(w, 1e9, 1e9)
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "done", (reason, said)
    assert _holds(events) and set(_holds(events)) == {"board"}, events
    again = next(t for t, vx in w.asked if t > 2.3 and vx > 0.01)
    assert again >= 7.0 + 0.9, again                           # the strip clear at 7 s into the walk, then a second


def test_a_board_hold_in_a_look_turn_waits_for_the_turns_sweep_too(today):  # noqa: F811
    turn_mid = math.radians(45.0)
    person = (-9.2 + 0.62 * math.cos(turn_mid), -4.6 + 0.62 * math.sin(turn_mid))
    w = _world(today, (-9.2, -4.6, 90.0), people=[{"at": person, "from_s": 0.0, "to_s": 8.0}])
    _board_says(w, "PATH_OCCUPIED", 0.5, 1.5)
    end, reason, said, events = _walk(w, [{"do": "turn", "face": 0.0, "look": True, "label": "t"}], patience_s=45)
    assert end == "done", (reason, said)
    assert _holds(events) and set(_holds(events)) == {"board"}, events


def test_a_board_hold_with_the_sonars_unreadable_is_the_stop_it_was_before_26_nov(today):  # noqa: F811
    w = _world(today, START)
    _board_says(w, "PATH_OCCUPIED", 2.0, 7.0)
    _sonar_reads(w, None, 0.0, 1e9)
    t0 = w.base.t
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "stop" and "board event (bumper?)" in reason and "could not be read" in reason, (end, reason)
    assert w.base.t - t0 < 4.0, w.base.t - t0                   # at once: not stood out
    assert w.cmd == (0.0, 0.0)


def test_path_occupied_with_no_patience_is_a_stop_at_once_as_before(today):  # noqa: F811
    """Every route but event_walk's has no patience: the board's event is the stop it always was."""
    w = _world(today, START)
    _board_says(w, "PATH_OCCUPIED", 2.0, 3.0)
    end, reason, said, events = _walk(w, LINE, patience_s=0)
    assert end == "stop" and "board event (bumper?)" in reason, (end, reason)
    assert w.cmd == (0.0, 0.0)


def test_the_bumper_is_a_stop_at_once_patience_or_not(today):  # noqa: F811
    for kind in ("BUMPER_TRIGGERED", "DEVICE_ERROR"):
        w = _world(today, START)
        _board_says(w, kind, 2.0, 3.0)
        t0 = w.base.t
        end, reason, said, events = _walk(w, LINE, patience_s=45)
        assert end == "stop" and "board event (bumper?)" in reason, (kind, end, reason)
        assert w.base.t - t0 < 4.0, (kind, w.base.t - t0)        # at once: not stood out
        # with the bumper in the same read as a PATH_OCCUPIED: still the bumper's stop
        w = _world(today, START)
        _board_says(w, "PATH_OCCUPIED", 2.0, 9.0)
        _board_says(w, kind, 4.0, 5.0)
        end, reason, said, events = _walk(w, LINE, patience_s=45)
        assert end == "stop" and "board event (bumper?)" in reason, (kind, end, reason)


def test_a_board_hold_that_never_ends_is_a_stop_after_the_patience_with_its_kind(today):  # noqa: F811
    w = _world(today, START)
    _board_says(w, "PATH_OCCUPIED", 2.0, 1e9)
    t0 = w.base.t
    end, reason, said, events = _walk(w, LINE, patience_s=12)
    assert end == "stop" and "board event" in reason and "PATH_OCCUPIED" in reason, (end, reason)
    assert 12.0 <= w.base.t - t0 <= 20.0, w.base.t - t0
    assert {"blocked": 1, "by": "board"} in events, events
    # the phone: someone or something in the way, 'เดินต่อ' -- not "an unknown stop"
    assert event_walk.kind_of(reason) == "blocked"
    assert w.cmd == (0.0, 0.0)


def test_the_base_holding_with_the_strip_clear_is_stood_out_then_a_creep(today):  # noqa: F811
    """A stall with nothing in the lidar's strip and a front sonar seeing someone below / beside it (the base's sonar
    hold, ~5 s): stood, then on again no faster than a creep until she is clear of where it held her -- and on to the
    point."""
    w = _world(today, START)
    _wheels_held(w, 3.0, 8.0)
    _sonar_reads(w, 0.42, 3.0, 8.0, sid=5)
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "done", (reason, said)
    assert "stall" in _holds(events) and any("moving" in e for e in events), events
    # the stand (asked 0 once the stall was seen, ~3 s after the wheels were held), then the first second asked again
    stood = next(t for t, vx in w.asked if t > 3.0 and vx == 0.0)
    again = next(t for t, vx in w.asked if t > stood and vx > 0.01)
    assert again - stood >= 2.5, (stood, again)                 # stood out GLIDE_BOARD_HOLD_S, not on at once
    after = [vx for t, vx in w.asked if again <= t < again + 1.0]
    assert after and max(after) <= 0.15 + 1e-9, (again, after)  # the creep out of it


def test_a_stall_that_stays_is_still_a_stop_and_never_a_long_push(today):  # noqa: F811
    """Held for good with a sonar seeing something near her: GLIDE_STALL_TRIES creeps, then the stop it always was --
    pushed ~3 s a try, never the whole patience."""
    w = _world(today, START)
    _wheels_held(w, 3.0, 1e9)
    _sonar_reads(w, 0.30, 3.0, 1e9)
    t0 = w.base.t
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "stop" and "asked to go and not moving" in reason, (end, reason)
    assert w.base.t - t0 < 25.0, w.base.t - t0                  # not the 45 s patience
    pushed = sum(0.1 for t, vx in w.asked if t >= 3.0 and vx > 0.01)
    assert pushed < 12.0, pushed                                # ~3 tries of ~3 s
    fast = [vx for t, vx in w.asked if t >= 7.0 and vx > 0.01]  # after the first hold: creeps only
    assert fast and max(fast) <= 0.15 + 1e-9, max(fast)
    assert "stall" in _holds(events) and not any("blocked" in e for e in events), events
    assert w.cmd == (0.0, 0.0)


@pytest.mark.parametrize("release", [6.0, 10.0, 14.0, 20.0, 1e9])
def test_an_e_stop_mid_glide_is_a_stop_and_she_never_drives_on_by_herself(today, release):  # noqa: F811
    """Review 26 Nov round 6: the board does not report the E-stop -- pressed mid-glide the wheels hold whatever is asked,
    the strip clear, the sonars clear. That is the stop ~3 s after the press it was before 26 Nov: no hold, no creep, and
    nothing asked of the wheels after it, however soon the E-stop is let go (a creep there drove her on by herself)."""
    w = _world(today, START)
    _wheels_held(w, 3.0, release)
    t0 = w.base.t
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "stop" and "asked to go and not moving" in reason and "read clear" in reason, (end, reason)
    assert "tries" not in reason, reason
    assert w.base.t - t0 < 3.0 + 3.5, w.base.t - t0              # ~3 s after the press, as before
    assert _holds(events) == [] and not any("blocked" in e for e in events), events
    stopped = w.base.t - t0
    assert not [vx for t, vx in w.asked if t >= stopped - 0.05 and vx > 0.0], "asked to move after the stop"
    assert w.cmd == (0.0, 0.0)


def test_a_stall_with_the_sonars_unreadable_is_the_stop_at_once(today):  # noqa: F811
    w = _world(today, START)
    _wheels_held(w, 3.0, 1e9)
    _sonar_reads(w, None, 0.0, 1e9)
    t0 = w.base.t
    end, reason, said, events = _walk(w, LINE, patience_s=45)
    assert end == "stop" and "not moving" in reason and "could not be read" in reason, (end, reason)
    assert w.base.t - t0 < 3.0 + 3.5 and _holds(events) == [], (w.base.t - t0, events)


def test_a_board_hold_ends_only_with_the_sonars_clear_a_second_and_the_strip_clear(monkeypatch):
    """`_board_held` itself (the glide's strip / the turn's sweep is `room`): clear sonars with the strip taken keep her
    held; the strip clear with a sonar near too; both clear = over after GLIDE_SONAR_CLEAR_S, not before."""
    from tests.test_board_walk import _Clock, _walk as _fresh

    bw = _fresh()
    clock = _Clock()
    monkeypatch.setattr(bw, "time", clock)
    w = bw.Walker(object(), {"dock": {"pose": [0, 0, 0]}, "patience_s": 45}, False, False)
    w.say = lambda s: None
    w.event = lambda **f: None
    reads = {"near": None}
    w.front_sonars = lambda: {0: 5.2, 5: 5.1, 6: 5.11} if reads["near"] is None else {0: reads["near"], 5: 5.1, 6: 5.11}
    held: dict = {}
    w._board_hold(held, (0.0, 0.0, 0.0, 0.0), {"PATH_OCCUPIED"})

    def ticks(seconds, room):
        out = []
        for _ in range(int(round(seconds / 0.1))):
            out.append(w._board_held(held, 1, (0.0, 0.0, 0.0), "step 1 x", room))
            if not out[-1]:
                break                                           # over: the glide asks no more
            clock.t += 0.1
        return out

    assert all(ticks(3.0, room=False))                          # the sonars clear, someone in the strip: held
    reads["near"] = 0.40
    assert all(ticks(3.0, room=True))                           # the strip clear, a sonar near: held
    reads["near"] = None
    got = ticks(1.5, room=True)
    assert got[-1] is False and all(got[:-1]) and 10 <= len(got) - 1 <= 11, got   # both clear: over at 1 s, not before
    assert held["board"] is None and held["hold_mark"] is not None   # its clock runs on till she is out of it


def test_a_stall_with_no_patience_is_the_stop_it_was(today):  # noqa: F811
    w = _world(today, START)
    _wheels_held(w, 3.0, 1e9)
    t0 = w.base.t
    end, reason, said, events = _walk(w, LINE, patience_s=0)
    assert end == "stop" and "not moving" in reason and "tries" not in reason, (end, reason)
    assert w.base.t - t0 < 8.0, w.base.t - t0


def test_someone_the_lidar_sees_holds_her_by_the_lidar_and_says_so_on_the_stop(today):  # noqa: F811
    """app/event_tour.py pauses its still-wheels clock and walks a leg again only for THIS kind of hold."""
    w = _world(today, (-9.1, -4.8, 100.0), people=[{"at": (-9.28, -3.3), "from_s": 0.0, "to_s": 1e9}])
    end, reason, said, events = _walk(w, [{"glide": [[-9.5, -2.0]], "speed": 0.42, "label": "x"}], patience_s=10)
    assert end == "stop" and "ahead" in reason, (end, reason)
    assert _holds(events) and set(_holds(events)) == {"lidar"}, events
    assert {"blocked": 1, "by": "lidar"} in events, events


def test_path_occupied_in_a_look_turn_is_stood_out(today):  # noqa: F811
    """The guests' arc: a turn on the spot beside guests (look_turn) -- the board's event is a hold there too."""
    w = _world(today, (-9.2, -4.6, 90.0))
    _board_says(w, "PATH_OCCUPIED", 0.5, 4.0)
    end, reason, said, events = _walk(w, [{"do": "turn", "face": 0.0, "look": True, "label": "t"}], patience_s=45)
    assert end == "done", (reason, said)
    assert abs(((math.degrees(w.base.yaw) + 180.0) % 360.0) - 180.0) < 5.0, math.degrees(w.base.yaw)
    assert "board" in _holds(events), events
    # no patience: the stop at once, as before
    w = _world(today, (-9.2, -4.6, 90.0))
    _board_says(w, "PATH_OCCUPIED", 0.5, 4.0)
    end, reason, said, events = _walk(w, [{"do": "turn", "face": 0.0, "look": True, "label": "t"}], patience_s=0)
    assert end == "stop" and "board event (bumper?)" in reason, (end, reason)
