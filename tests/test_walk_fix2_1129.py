"""The walking audit of 29 Nov 2026 (the simulator on the night's lobby, the robot off), its fixes:

A. board_walk `turn_first`: a walk's first turn on the spot (to its glide's first point, or a leading watched turn)
   BEFORE the map's start gates -- at the guests' spot facing them the lidar lay on the board's map 0.11 (the robot) and
   every walk from there was refused; turned to the way out it reads ~0.45 (the simulator). event_tour.turn_first marks
   card 1's legs, card 3's meet and every go_spot walk; event_walk waits for the gates past GATE_WAIT_S then.
B. go_spot (the staff's spot list, the ceremony order's walks, card 3, the map's way home) asks a walk the gates refused
   again, every GATE_AGAIN_GAP_S for GATE_AGAIN_S -- card 1's legs' rule; and the phone says "turn her" for the lidar's
   gate away from the dock, not "push her to the dock".
C. the dock's `leave_lane_m`: the lane ends there at the most (screen_end, 1.9 m out on the line, is not "at the dock").
D. the dock's way out of a `to` walk is our own glide along the lane, not the board's MoveTo.
E. card 3's meet that reached Khun Miki and read Q < 40 on its last step is arrived.
F. the spot list's dock pressed beside the dock off its contacts walks nothing (as "กลับแท่น").
Nothing here moves a robot: the simulated room of scripts/floor_sim.py (synthetic, on every machine), fake walkers.
"""
from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from app import event_host, event_tour, event_walk
from app.config import settings
from tests.test_event_host import _walker, event  # noqa: F401 -- `event` is a fixture, used by name
from tests.test_floor_sim import fs

ROOT = Path(__file__).resolve().parents[1]


# ---- A. board_walk turn_first, in a room whose north the board's map does not have -----------------------------------

def _wall(x0, y0, x1, y1, step=0.025):
    n = int(math.hypot(x1 - x0, y1 - y0) / step) + 1
    return [(x0 + (x1 - x0) * k / (n - 1), y0 + (y1 - y0) * k / (n - 1)) for k in range(n)]


ROOM = _wall(0, 0, 10, 0) + _wall(10, 0, 10, 6) + _wall(10, 6, 0, 6) + _wall(0, 6, 0, 0)
#: the board's map: the room's south only (the lobby's north on the 27 Nov map: nothing) -- and two cells in the north
#: corners so the grid is the same as the truth's
KNOWN = [p for p in ROOM if p[1] < 2.5] + [(0.0, 6.0), (10.0, 6.0)]
START = (5.0, 4.5, 90.0)          # facing the north the board's map does not have: the lidar's fit ~0.01
SOUTH = (5.0, 2.0)                # the way she goes: facing it, the fit ~0.8
DOC = {"dock": {"pose": [1.0, 3.0, 0.0]}, "events": True, "patience_s": 6, "min_quality": 40, "min_fit": 0.20}


@pytest.fixture(scope="module")
def halfroom():
    truth = fs.Grid(fs.ws.explore_blob(ROOM, margin=1.5))
    board = fs.Grid(fs.ws.explore_blob(KNOWN, margin=1.5))
    assert (truth.ox, truth.oy, truth.w, truth.h) == (board.ox, board.oy, board.w, board.h)
    return fs.Layout(truth, board, (1.0, 3.0, 0.0), name="halfroom")


def _drive(lay, steps, start=START, doc=DOC):
    x, y, deg = start
    w = fs.FloorWorld(lay, (x, y, math.radians(deg)), seed=3)
    w.trace = []
    w.sleep(1.0)
    end, reason, said, events = fs._drive(w, dict(doc), [dict(s) for s in steps], 120.0)
    return w, end, reason, said, events


def _glide(**more):
    return dict({"glide": [list(SOUTH)], "speed": 0.3, "label": "x"}, **more)


def test_the_room_is_the_case_facing_north_the_gate_refuses(halfroom):
    # the case itself: the gate as it always was, facing the unmapped north -- refused before a wheel turned
    w, end, reason, said, events = _drive(halfroom, [{"do": "undock"}, _glide()])
    assert end == "stop" and reason.startswith("the lidar does not lie on this map"), (reason, said)
    assert not any(e.get("started") for e in events)
    assert abs(math.degrees(w.base.yaw - w.off) - 90.0) < 3.0              # not turned


def test_turn_first_turns_to_the_way_out_then_the_gates_pass_and_she_walks(halfroom):
    w, end, reason, said, events = _drive(halfroom, [{"do": "undock"}, _glide(turn_first=True)])
    assert end == "done", (reason, said)
    order = [k for e in events for k in e if k in ("turn_first", "started")]
    assert order == ["turn_first", "started"], events                      # the turn BEFORE the gates
    assert math.hypot(w.base.x - SOUTH[0], w.base.y - SOUTH[1]) < 0.15
    assert any("(turn first)" in s for s in said), said                    # the look turn, named


def test_turn_first_facing_the_way_already_is_the_gates_as_ever(halfroom):
    # within GLIDE_ALIGN_DEG of the first point: nothing turned, nothing said -- and from where the fit is good, a walk
    w, end, reason, said, events = _drive(halfroom, [{"do": "undock"}, _glide(turn_first=True)], start=(5.0, 4.5, -88.0))
    assert end == "done", (reason, said)
    assert not any("turn_first" in e for e in events)


def test_a_refusal_after_the_turn_is_the_refusal_it_was_nothing_driven(halfroom):
    # both ways unmapped: the turn, then the same Stop, no `started`, and she stands where she turned
    lay = fs.Layout(halfroom.truth, fs.Grid(fs.ws.explore_blob([(0.0, 0.0), (10.0, 6.0)], margin=1.5)), (1.0, 3.0, 0.0))
    w, end, reason, said, events = _drive(lay, [{"do": "undock"}, _glide(turn_first=True)])
    assert end == "stop" and reason.startswith("the lidar does not lie on this map"), reason
    assert any("turn_first" in e for e in events) and not any(e.get("started") for e in events)
    assert math.hypot(w.base.x - START[0], w.base.y - START[1]) < 0.05    # turned on the spot only
    assert abs(((math.degrees(w.base.yaw - w.off) + 90.0) + 180.0) % 360.0 - 180.0) < 8.0


def test_a_leading_watched_turn_marked_so_is_made_before_the_gates_and_not_twice(halfroom):
    # a MoveTo walk (go_spot's): event_tour.watched_turns' slow turn first, then the board's MoveTo
    steps = [{"do": "undock"}, {"do": "turn", "face": -90.0, "w_spin": 0.3, "label": "หมุน", "turn_first": True},
             {"to": list(SOUTH), "speed": 0.3, "label": "y"}]
    w, end, reason, said, events = _drive(halfroom, steps)
    assert end == "done", (reason, said)
    assert [k for e in events for k in e if k in ("turn_first", "started")] == ["turn_first", "started"]
    assert [e["step"] for e in events if "step" in e] == [2, 1, 3]         # the turn's line before the walk's own
    assert sum("หมุน" in s and "facing" in s for s in said) == 1, said      # made once


def test_no_turn_first_on_the_dock_with_the_board_busy_or_with_wait_go(halfroom):
    bw = fs.ws.load_board_walk()
    w = fs.FloorWorld(halfroom, (START[0], START[1], math.radians(START[2])), seed=3)
    walker = bw.Walker(w, dict(DOC), False, False)
    walker.event = lambda **f: (_ for _ in ()).throw(AssertionError("no event: %s" % f))
    steps = [{"do": "undock"}, _glide(turn_first=True)]
    w.power = lambda: {"dockingStatus": "on_dock"}
    assert walker._turn_first(steps, 1) == set()
    w.power = lambda: {"dockingStatus": "not_on_dock"}
    w.current = lambda: {"action_id": 1}
    assert walker._turn_first(steps, 1) == set()
    w.current = lambda: None
    walker.go_line = object()
    assert walker._turn_first(steps, 1) == set()
    walker.go_line = None
    walker.mapping_on = True
    assert walker._turn_first(steps, 1) == set()


def test_a_stop_in_the_turn_first_ends_the_walk_with_its_reason_and_no_start(halfroom, monkeypatch):
    # the look turn's own stops (B / the robot's screen, no room, the bumper) are the walk's end, before any gate
    bw = fs.ws.load_board_walk()

    def taken(self, step, i):
        raise bw.Stop("step %d x turn: the board's velocity action was taken away (B / the robot's screen) -- stopped" % i)

    monkeypatch.setattr(fs.ws, "load_board_walk", lambda: bw)
    monkeypatch.setattr(bw.Walker, "look_turn", taken)
    w, end, reason, said, events = _drive(halfroom, [{"do": "undock"}, _glide(turn_first=True)])
    assert end == "stop" and "taken away" in reason and not any(e.get("started") for e in events)


# ---- A. the server's side: who asks it, and the wait for its gates -----------------------------------------------------

def test_turn_first_marks_the_leading_glide_or_turns_before_a_map_step_only():
    glide = {"glide": [[1.0, 0.0]], "speed": 0.6}
    assert event_tour.turn_first([{"do": "undock"}, dict(glide)])[1]["turn_first"] is True
    turned = event_tour.turn_first([{"do": "undock"}, {"do": "turn", "face": 90.0}, {"to": [1.0, 2.0]}])
    assert turned[1]["turn_first"] is True and "turn_first" not in turned[2]
    # a walk of turns alone has no gates to put after it; a walk ahead first, a glide out of the box: as they were
    assert event_tour.turn_first([{"do": "turn", "face": 90.0, "look": True}]) == [{"do": "turn", "face": 90.0, "look": True}]
    ahead = [{"forward": 1.3}, {"glide": [[1.0, 0.0]], "after_box": True}]
    assert event_tour.turn_first([dict(s) for s in ahead]) == ahead
    assert event_tour.turn_first(None) is None and event_tour.turn_first([]) == []
    src = [{"do": "undock"}, dict(glide)]
    event_tour.turn_first(src)
    assert "turn_first" not in src[1]                                       # pure: a copy


DOCK_29 = {"pose": [-12.70, -6.58, -17.7], "approach": [-9.89, -7.45], "back_from_m": 1.9, "axis_offset_deg": 2.3,
           "leave_by_approach": True}
SPOTS = json.loads((ROOT / "data/events/floor1_event.json").read_text(encoding="utf-8"))["spots"]


def test_card_ones_end_leg_from_the_guests_and_card_threes_meet_turn_first():
    end = event_tour.tour_leg_steps(SPOTS["screen_end"], (-8.88, -1.91, 100.0), DOCK_29,
                                    {"kind": "walk", "spot": "screen_end", "back": True, "glide": 0.6})
    g = next(s for s in end if s.get("glide"))
    assert g["turn_first"] is True and g["glide"][-1] == [-10.87, -7.08]
    meet = {"spot": "beside_host", "gesture": "raise_left_arm", "hold_s": 2.5, "glide": 0.6}
    steps = event_host.meet_leg(SPOTS["beside_host"], (-8.88, -1.91, 100.0), DOCK_29, meet, spots=SPOTS)
    assert next(s for s in steps if s.get("glide"))["turn_first"] is True


def test_a_turning_walker_is_waited_for_past_the_gate_wait(event, monkeypatch):
    script = ("import json, sys, time; print('@@ ' + json.dumps({'turn_first': 2}), flush=True); time.sleep(0.6); "
              "print('[ 0.7] STOP: the lidar does not lie on this map at the board\\'s pose (fit 0.12 < 0.20, Q44): "
              "the wrong map, or a stale pose -- set the pose first', flush=True); sys.exit(2)")
    _walker(monkeypatch, script)
    monkeypatch.setattr(event_walk, "GATE_WAIT_S", 0.15)
    monkeypatch.setattr(event_walk, "TURN_FIRST_WAIT_S", 5.0)

    async def go():
        return await event_walk.start("screen_end", "x", [{"do": "undock"}, {"glide": [[0.0, 0.0]], "turn_first": True}],
                                      dock=None, beat=False)

    out = asyncio.run(go())
    assert out["ok"] is False and out["error"] == "gate", out              # not "she is walking"
    assert event_walk.current().turning_first is True


def test_a_walker_that_says_nothing_of_turning_is_walking_after_the_gate_wait_as_before(event, monkeypatch):
    _walker(monkeypatch, "import time; print('[ 0.1] step 1', flush=True); time.sleep(3)")
    monkeypatch.setattr(event_walk, "GATE_WAIT_S", 0.15)
    monkeypatch.setattr(event_walk, "TURN_FIRST_WAIT_S", 5.0)

    async def go():
        out = await event_walk.start("screen_end", "x", [{"do": "undock"}, {"glide": [[0.0, 0.0]]}], dock=None, beat=False)
        await event_walk.stop("staff")
        return out

    assert asyncio.run(go())["ok"] is True


# ---- B. go_spot asks again; the phone's words -------------------------------------------------------------------------

FIT_STOP = ("the lidar does not lie on this map at the board's pose (fit 0.13 < 0.20, Q44): the wrong map, or a stale "
            "pose -- set the pose first")


def _starts(monkeypatch, answers):
    """event_walk.start faked: each call takes the next answer ("gate" = refused by the lidar's gate, "ok")."""
    calls = []

    async def start(spot, name, steps, **kw):
        calls.append([dict(s) for s in steps or []])
        how = answers[min(len(calls) - 1, len(answers) - 1)]
        run = event_walk.Run(spot, name)
        run.steps = list(steps or [])
        event_walk.STATE["run"] = run
        if how in ("gate", "gate+stop"):
            run.state, run.reason = "failed", FIT_STOP
            if how == "gate+stop":
                event_walk.STATE["stops"] = int(event_walk.STATE.get("stops") or 0) + 1   # a person's stop meanwhile
            return {"ok": False, "error": "gate", "error_th": "x", "run": {"id": run.id}}
        if how == "staff":
            run.state, run.reason = "failed", "staff"
            return {"ok": False, "error": "gate", "error_th": "x", "run": {"id": run.id}}
        run.state = "walking"
        return {"ok": True, "run": {"id": run.id}}

    monkeypatch.setattr(event_walk, "start", start)
    monkeypatch.setattr(event_tour, "GATE_AGAIN_GAP_S", 0.01)
    return calls


#: the guests' spot facing them: the walk to lobby_east (the test event file's) begins with a watched turn of ~170 deg
AT_GUESTS = (-8.88, -1.91, 100.0)


def test_go_spot_asks_a_walk_the_lidars_gate_refused_again(event, monkeypatch):
    calls = _starts(monkeypatch, ["gate", "gate", "ok"])
    _chassis(monkeypatch, AT_GUESTS)
    out = asyncio.run(event_host.go_spot("lobby_east"))
    assert out["ok"] is True and len(calls) == 3, (out, calls)
    assert all(any(s.get("turn_first") for s in c) for c in calls)        # each try turns first


def test_go_spot_gives_up_after_gate_again_s_and_never_after_a_persons_stop(event, monkeypatch):
    calls = _starts(monkeypatch, ["gate"])
    _chassis(monkeypatch, AT_GUESTS)
    monkeypatch.setattr(event_tour, "GATE_AGAIN_S", 0.05)
    out = asyncio.run(event_host.go_spot("lobby_east"))
    assert out["ok"] is False and out["error"] == "gate" and 1 < len(calls) < 20
    calls = _starts(monkeypatch, ["gate+stop"])
    monkeypatch.setattr(event_tour, "GATE_AGAIN_S", 15.0)
    out = asyncio.run(event_host.go_spot("lobby_east"))
    assert out["ok"] is False and len(calls) == 1


def test_go_spot_asks_nothing_again_for_any_other_refusal(event, monkeypatch):
    _chassis(monkeypatch, AT_GUESTS)
    calls = _starts(monkeypatch, ["staff"])
    out = asyncio.run(event_host.go_spot("lobby_east"))
    assert out["ok"] is False and len(calls) == 1


def test_the_phone_says_turn_her_for_the_lidars_gate_away_from_the_dock_only():
    def run(reason, at, dock=DOCK_29):
        r = event_walk.Run("screen_end", "x")
        r.state, r.reason, r.last_at, r.dock = "failed", reason, at, dock
        r.steps = [{"glide": [[0.0, 0.0]]}]
        return r.view()["next_th"]

    assert run(FIT_STOP, [-8.88, -1.91]) == event_walk.FIT_AWAY_TH          # the guests' spot, 5 m from the dock
    assert "บังคับเอง" in event_walk.FIT_AWAY_TH and "เข็น" not in event_walk.FIT_AWAY_TH
    assert run(FIT_STOP, [-12.4, -6.66]) == event_walk._NEXT_TH["lost"][1]  # by the dock: a stale pose, as before
    assert run(FIT_STOP, None) == event_walk._NEXT_TH["lost"][1]           # where she stood not known
    assert run("localization quality 30 < 40 -- set the pose first", [-8.88, -1.91]) == event_walk._NEXT_TH["lost"][1]


# ---- C. the dock's leave_lane_m ------------------------------------------------------------------------------------

def _on_line(out):
    a = math.radians(-17.7)
    return (-12.70 + out * math.cos(a), -6.58 + out * math.sin(a))


def test_leave_lane_m_ends_the_lane_there_and_absent_is_as_before():
    lane = dict(DOCK_29, leave_lane_m=1.2)
    for out in (0.0, 0.5, 1.0, 1.19):
        assert event_host.at_the_dock(_on_line(out), lane), out
    for out in (1.21, 1.9):
        assert not event_host.at_the_dock(_on_line(out), lane), out
    # screen_end (1.9 m out on the line): at the dock without the key, as it was
    assert event_host.at_the_dock((-10.87, -7.08), DOCK_29) and not event_host.at_the_dock((-10.87, -7.08), lane)
    for bad in (None, 0, -1.0, "1.2", True):
        assert event_host.at_the_dock(_on_line(1.9), dict(DOCK_29, leave_lane_m=bad)), bad
    # never shorter than the box's mouth, never longer than the approach's own rule
    assert event_host.at_the_dock(_on_line(0.25), dict(DOCK_29, leave_lane_m=0.05))
    assert not event_host.at_the_dock(_on_line(2.8), dict(DOCK_29, leave_lane_m=9.0))


def test_card_threes_meet_from_screen_end_goes_straight_with_the_key():
    meet = {"spot": "beside_host", "gesture": "raise_left_arm", "hold_s": 2.5, "glide": 0.6}
    via = event_host.meet_leg(SPOTS["beside_host"], (-10.87, -7.08, 45.0), DOCK_29, meet, spots=SPOTS)
    straight = event_host.meet_leg(SPOTS["beside_host"], (-10.87, -7.08, 45.0), dict(DOCK_29, leave_lane_m=1.2), meet,
                                   spots=SPOTS)
    g1, g2 = next(s for s in via if s.get("glide")), next(s for s in straight if s.get("glide"))
    assert g1["glide"][0] == [-9.89, -7.45] and g2["glide"][0] != [-9.89, -7.45]
    assert g1["glide"][1:] == g2["glide"]


# ---- D. the way out of the lane is our own glide -------------------------------------------------------------------------

def test_a_by_hand_walk_from_the_lane_glides_to_the_approach_then_walks_as_before():
    here = (_on_line(1.3)[0], _on_line(1.3)[1], -17.7)
    steps = event_tour.leg_steps(SPOTS["beside_host"], here, DOCK_29, head_on=True, spots=SPOTS)
    lane = steps[1]
    assert steps[0] == {"do": "undock"} and lane["glide"] == [[-9.89, -7.45]] and lane.get("lane") is True
    assert not any(s.get("to") == [-9.89, -7.45] for s in steps)           # no MoveTo to the approach any more
    rest = [s for s in steps[2:] if s.get("to")]
    assert [s["to"] for s in rest] == [[-9.92, -4.24], [-8.92, -4.24]]     # the head-on point, the spot: as before
    turn = next(s for s in steps[2:] if s.get("do") == "turn")             # the slow turn after the lane, as before
    assert 85.0 < turn["face"] < 95.0


def test_a_glided_walk_from_the_lane_is_one_glide_as_before():
    # card 3's meet from screen_end (no key): the approach the glide's first point, the rest after it -- one walker
    meet = {"spot": "beside_host", "gesture": "raise_left_arm", "hold_s": 2.5, "glide": 0.6}
    steps = event_host.meet_leg(SPOTS["beside_host"], (-10.87, -7.08, 45.0), DOCK_29, meet, spots=SPOTS)
    glides = [s for s in steps if s.get("glide")]
    assert len(glides) == 1 and glides[0]["glide"] == [[-9.89, -7.45], [-9.92, -4.24], [-8.92, -4.24]]
    assert not glides[0].get("lane") and not any(s.get("to") for s in steps)


def test_the_hazard_check_measures_on_from_where_the_lane_glide_ends(monkeypatch):
    seen = []

    def hazard(x0, y0, x1, y1):
        seen.append((round(x0, 2), round(y0, 2)))
        return None

    monkeypatch.setattr(event_host, "hazard_on_line", hazard)
    steps = event_host.route_from([{"do": "undock"}, {"to": [-8.92, -4.24]}], _on_line(1.3), DOCK_29)
    assert steps[1].get("lane") and (-9.89, -7.45) in seen               # the next leg from the approach, not the start


def test_the_debuts_walk_out_and_a_glide_out_of_the_box_are_as_they_were():
    on = (-12.70, -6.58)
    out = [{"forward": 1.3, "speed": 0.15}, {"glide": [[-9.9, -7.47]], "face": 80.0, "after_box": True}]
    assert event_host.leave_the_dock([dict(s) for s in out], on, DOCK_29) == out
    globe = {"glide": [[-8.1, -0.25], [-6.52, 0.37]], "speed": 0.6}
    got = event_host.leave_the_dock([{"do": "undock"}, dict(globe)], on, DOCK_29)
    assert got[1]["glide"] == [[-9.89, -7.45], [-8.1, -0.25], [-6.52, 0.37]] and not got[1].get("lane")


# ---- E. card 3's meet: Q < 40 on its last step is there ---------------------------------------------------------------

def _meet_world(monkeypatch, reason, started=True):
    gestures = []

    async def start(spot, name, steps, **kw):
        run = event_walk.Run(spot, name)
        run.steps = [dict(s) for s in steps or []]
        run.saw_started = started
        run.state, run.reason = ("stopped", reason(len(run.steps))) if reason else ("arrived", None)
        event_walk.STATE["run"] = run
        return {"ok": True, "run": {"id": run.id}}

    async def gesture(spot_id, meet, still, line=None, seen=None):
        gestures.append(spot_id)
        return {"state": "done"}

    async def where():
        return (-10.87, -7.08, 45.0)

    monkeypatch.setattr(event_walk, "start", start)
    monkeypatch.setattr(event_host, "_meet_gesture", gesture)
    monkeypatch.setattr(event_tour, "_where", where)
    return gestures


@pytest.mark.parametrize("reason, started, on", [
    (lambda n: "step %d: localization quality 35" % n, True, True),         # at Khun Miki's: on to the invitation
    (lambda n: "step %d: localization quality 35" % (n - 1), True, False),  # an earlier step: not there
    (lambda n: "step %d: localization quality 35" % n, False, False),       # never set out
    (lambda n: "staff", True, False)])
def test_card_threes_meet_with_q_under_40_at_khun_miki_is_arrived(event, monkeypatch, reason, started, on):
    gestures = _meet_world(monkeypatch, reason, started)
    doc = event_host.load()
    meet = {"spot": "beside_host", "gesture": "raise_left_arm", "hold_s": 2.5, "glide": 0.6}
    seq = event_host.STATE["seq"]
    out = asyncio.run(event_host._meet("beside_globe", meet, doc, seq, event_walk.stops()))
    assert bool(out.get("ok")) is on and (gestures == ["beside_globe"]) is on, out


# ---- F. the spot list's dock beside the dock, off its contacts ------------------------------------------------------

def _chassis(monkeypatch, pose, docking="not_on_dock"):
    from app import robot_chassis

    async def read_pose():
        return {"x": pose[0], "y": pose[1], "yaw": math.radians(pose[2])}

    async def power():
        return {"dockingStatus": docking, "isCharging": docking == "on_dock", "batteryPercentage": 80}

    monkeypatch.setattr(robot_chassis, "configured", lambda: True)
    monkeypatch.setattr(robot_chassis, "pose", read_pose)
    monkeypatch.setattr(robot_chassis, "power", power)


def test_the_spot_lists_dock_off_the_contacts_beside_it_walks_nothing(event, monkeypatch):
    calls = _starts(monkeypatch, ["ok"])
    _chassis(monkeypatch, (-7.25, -6.21, 168.8))                          # 5 cm out of the fixture's dock (-7.3, -6.2)
    out = asyncio.run(event_host.go_spot("dock"))
    assert out == {"ok": False, "error": "at_dock", "error_th": event_host.AT_DOCK_TH} and calls == []
    # go_home asked it already: not twice (and its own answer, as the walking review's test holds)
    out = asyncio.run(event_host.go_spot("dock", dock_checked=True))
    assert out["ok"] is True and len(calls) == 1
    # on the contacts / further out: the dock walk as ever
    _chassis(monkeypatch, (-7.25, -6.21, 168.8), docking="on_dock")
    assert asyncio.run(event_host.go_spot("dock"))["ok"] is True
    _chassis(monkeypatch, (-8.0, -6.06, 168.8))
    assert asyncio.run(event_host.go_spot("dock"))["ok"] is True
