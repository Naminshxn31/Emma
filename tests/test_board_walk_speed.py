"""0.6 m/s for the ceremony's glides and 0.6 rad/s for the guests' turns (owner 26 Nov ~01:00: "เพิ่มความไวด้วยมันช้าไปหน่อย").

What these hold down:
* the board holds velocity control to its runtime top speed (base.max_moving_speed, 0.5 on the robot): a glide that asks
  more raises it for that glide only and puts it back however the glide ends; a glide of 0.5 or less never touches it;
  a run that finds it above the board's own top (a run killed in such a glide) puts back the board's own top;
* at 0.6 she still stops short of someone standing on her line, and of someone who steps in (the simulated lobby --
  a gate before the robot, not a measurement of it);
* the guests' turns on the spot (event_tour._turn_only, the round's guest legs only) ask 0.6 rad/s, every other look turn
  -- the meet at Khun Miki's, the staff's spot list, the roam -- stays at GLIDE_W_SPIN; a turn step's own w_spin is held
  inside TURN_W_SPIN_MIN..MAX, and a glide's own turns go at its step's `w_spin` when it asks one;
* the board's top raised for a glide is put back between the glide's zero and the session's wait for the board to drop
  the action (a red stop's SIGKILL comes 3 s after its SIGTERM), a run that finds it left high puts it back before its
  first MoveTo, and a PUT the board refuses is never taken for done;
* the event file asks 0.6 where the owner's tour and card 3 glide, and nowhere else;
* (28 Nov, owner chose "เร่ง/เบรกไวขึ้น (แนะนำ)") a glide brakes at 0.50 (was 0.45), speeds up and tops out as before: the
  braking ~10% under what the base has shown in the logs, a line ends sooner, and no further past its point on the
  simulator's base or on one braking at the worst seen.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from scripts import walk_sim as ws
from tests.test_floor_sim import fs, today  # noqa: F401 -- `today` is a fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
EVENT = ROOT / "data" / "events" / "floor1_event.json"
DOC = {"dock": {"pose": [-7.1, -6.84, 168.0]}, "events": True, "patience_s": 6, "min_quality": 40}
bw = ws.load_board_walk()


class Board:
    """The two REST calls of the board's top speed, recorded."""

    def __init__(self, top="0.5", fail_read=False, fail_set=False):
        self.top, self.fail_read, self.fail_set, self.sets, self.reads = top, fail_read, fail_set, [], 0

    def speed(self):
        self.reads += 1
        if self.fail_read:
            raise RuntimeError("no answer")
        return self.top

    def set_speed(self, v):
        if self.fail_set:
            raise RuntimeError("no answer")
        self.sets.append(str(v))
        self.top = str(v)


def _walker(board):
    w = bw.Walker.__new__(bw.Walker)
    w.b = board
    w.said = []
    w.say = w.said.append
    return w


def test_a_glide_that_asks_more_than_the_boards_top_raises_it_and_puts_it_back():
    board = Board("0.5")
    w = _walker(board)
    was = w._speed_cap_up(0.6, 3)
    assert was == "0.5" and board.sets == ["0.6"]
    w._speed_cap_back(was, 3)
    assert board.sets == ["0.6", "0.5"] and board.top == "0.5"


@pytest.mark.parametrize("asks, top", [(0.5, "0.5"), (0.42, "0.5"), (0.6, "0.6"), (0.6, "0.7")])
def test_the_boards_top_is_not_touched_when_it_already_allows_the_glide(asks, top):
    board = Board(top)
    w = _walker(board)
    assert w._speed_cap_up(asks, 1) is None and board.sets == []
    w._speed_cap_back(None, 1)
    assert board.sets == []
    # a glide at 0.5 or under (every glide before 26 Nov) asks the board nothing at all: no REST call before its wheels
    assert board.reads == (0 if asks <= 0.5 else 1), board.reads


def test_a_board_that_does_not_answer_is_glided_under_and_said():
    for board in (Board(fail_read=True), Board(fail_set=True)):
        w = _walker(board)
        assert w._speed_cap_up(0.6, 2) is None
        assert any("could not be raised" in s for s in w.said), w.said
    w = _walker(Board("0.5"))
    w.b.fail_set = True
    w._speed_cap_back("0.5", 2)                          # never raises: the run's own end puts it back
    assert any("could not put" in s for s in w.said)


def test_a_simulated_board_with_no_such_call_is_left_alone():
    class NoCall:
        speed = 0.3                                      # floor_sim's board: an attribute, the MoveTo speed

    assert _walker(NoCall())._speed_cap_up(0.6, 1) is None


def test_the_run_puts_back_what_it_found_or_the_boards_own_top_when_that_was_left_high():
    assert bw.speed_to_restore("0.5") == "0.5"
    assert bw.speed_to_restore("0.25") == "0.25"          # a lower one somebody set is theirs
    assert bw.speed_to_restore("0.6") == str(bw.BOARD_TOP_SPEED)   # left by a run killed in a 0.6 glide
    assert bw.speed_to_restore(None) is None and bw.speed_to_restore("") == ""
    assert bw.speed_to_restore("x") == "x"


def test_the_glide_puts_the_top_back_however_it_ends(today, monkeypatch):  # noqa: F811
    """Stopped mid-line (here: the lidar fails): the board's top is put back before the error goes on."""
    calls = []
    monkeypatch.setattr(bw.Walker, "_speed_cap_up", lambda self, speed, i: calls.append(("up", speed)) or "0.5")
    monkeypatch.setattr(bw.Walker, "_speed_cap_back", lambda self, was, i: calls.append(("back", was)))
    monkeypatch.setattr(fs.ws, "load_board_walk", lambda: bw)    # the simulator loads its own copy each walk
    w = fs.FloorWorld(today, (-9.1, -4.6, math.radians(100.0)), seed=3)
    w.sleep(1.0)
    n = {"scans": 0}
    real = w.scan

    def scan(*a, **k):
        n["scans"] += 1
        if n["scans"] > 25:
            raise RuntimeError("no scan")
        return real(*a, **k)

    w.scan = scan
    with pytest.raises(RuntimeError):
        fs._drive(w, DOC, [{"glide": [[-9.5, -2.3]], "speed": 0.6, "label": "x"}], 240.0)
    assert calls == [("up", 0.6), ("back", "0.5")], calls
    assert w.cmd == (0.0, 0.0)


def test_the_glide_speed_is_held_at_the_new_top():
    assert bw.GLIDE_SPEED_MAX == 0.60 and bw.BOARD_TOP_SPEED == 0.50
    # the stop it has to make from it, inside the slow zone in front of something (GLIDE_SLOW_M -> GLIDE_HOLD_M), at the
    # base's worst braking seen (0.4 m/s^2) after the command's lag (DriveLimits.latency 0.25 s)
    v = bw.GLIDE_SPEED_MAX
    need = v * v / (2 * 0.4) + v * 0.25
    assert need < bw.GLIDE_SLOW_M - bw.GLIDE_HOLD_M, (need, bw.GLIDE_SLOW_M - bw.GLIDE_HOLD_M)


def test_at_0_6_she_stops_short_of_someone_on_her_line(today):  # noqa: F811
    w = fs.FloorWorld(today, (-8.92, -4.24, math.radians(106.0)), seed=3,
                      people=[{"at": (-9.6, -1.66), "from_s": 0.0, "to_s": 1e9}])
    w.trace = []
    w.sleep(1.0)
    end, reason, said, events = fs._drive(w, dict(DOC, patience_s=45),
                                          [{"glide": [[-9.53, -2.09]], "speed": 0.6, "face": 116.0, "label": "g1"}], 240.0)
    assert end == "done", (reason, said)
    assert w.min_person_gap > 0.15, w.min_person_gap


def test_at_0_6_she_still_stops_short_of_someone_who_steps_in(today):  # noqa: F811
    w = fs.FloorWorld(today, (-8.23, -1.82, math.radians(-116.0)), seed=3,
                      people=[{"at": (-9.0, -3.5), "from_s": 0.0, "to_s": 1e9, "to": (-9.75, -3.85), "walk_s": 1e9,
                               "cross_when_near_m": 1.4}])
    w.trace = []
    w.sleep(1.0)
    end, reason, said, events = fs._drive(w, dict(DOC, patience_s=45),
                                          [{"glide": [[-10.9, -7.18]], "speed": 0.6, "face": 45.0, "label": "end",
                                            "short_ok": 0.6}], 240.0)
    assert w.min_person_gap > 0.05, (w.min_person_gap, end, reason)


def test_only_the_guests_turns_ask_the_quicker_turn():
    from app import event_host, event_tour

    assert event_tour.TURN_ONLY_W_SPIN == 0.6 and bw.TURN_W_SPIN_MAX >= event_tour.TURN_ONLY_W_SPIN
    assert bw.GLIDE_W_SPIN == 0.5                         # every other glide's turn: as validated
    doc = event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {})
    spots = doc["spots"]
    # (30 Nov: the round's guests are greet_1 / greet_2 on card 1's way back, one place, two faces -- owner's new card 1)
    g2 = spots["greet_2"]
    x, y, _ = event_tour.spot_pose(g2)
    here = (x + 0.06, y - 0.05, 55.0)
    debut = next(sc for sc in doc["scenes"] if sc.get("tour"))
    # the whole round, whose legs reach the guests (30 Nov 23:24 the file ends card 1 at Khun Miki, `end_at_counter`; the
    # guests' legs and their quicker turn are the setting's "false", still reachable)
    plan = [s for s in event_tour.planned({**debut["tour"], "end_at_counter": False}, spots)["steps"] if s["kind"] == "walk"]
    step = next(s for s in plan if s["spot"] == "greet_2")
    # the round's leg to a guest: the plan marks it, and its turn on the spot asks 0.6
    assert step.get("guest") is True and [s["spot"] for s in plan if s.get("guest")] == ["greet_1", "greet_2"], plan
    turn = event_tour.tour_leg_steps(g2, here, None, step)
    assert turn == [{"do": "turn", "face": 145.0, "look": True, "w_spin": 0.6, "label": "หันหาทักแขก 2 (ทางกลับ)"}], turn
    # every other walk to a spot under her feet (review 26 Nov) asks no rate of its own -- board_walk's GLIDE_W_SPIN: the
    # staff's spot list and the roam (walk_steps: leg_steps with the event file's spots), a glide that is not the round's
    plain = [{"do": "turn", "face": 145.0, "look": True, "label": "หันหาทักแขก 2 (ทางกลับ)"}]
    assert event_tour.leg_steps(g2, here, None, spots=spots) == plain
    assert event_tour.leg_steps(g2, here, None, glide=0.6) == plain
    # ... and card 3's meet, pressed while she already stands at Khun Miki's spot
    meet = event_host.meet_of(spots["beside_globe"], spots)
    at_host = event_host.meet_leg(spots["beside_host"], (-8.90, -4.20, 30.0), None, meet, spots=spots)
    assert at_host == [{"do": "turn", "face": 0.0, "look": True, "label": "หันหาข้างคุณมิกิ"}], at_host


def test_a_look_turn_goes_at_its_own_rate_held_inside_the_bounds(monkeypatch):
    seen = []
    monkeypatch.setattr(bw.Walker, "_glide_turn",
                        lambda self, v, i, label, yaw, tol, w_spin=None: seen.append(w_spin))

    class Session:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *e):
            return False

    import app.slamware_sdk as sdk

    monkeypatch.setattr(sdk, "VelocitySession", Session)

    class B:
        def pose(self):
            return (0.0, 0.0, 0.0)

        def events(self):
            return []

    w = _walker(B())
    w._sdk = lambda: None
    w.look_turn({"do": "turn", "face": 90.0, "look": True, "w_spin": 0.6}, 1)
    w.look_turn({"do": "turn", "face": 90.0, "look": True}, 2)
    assert seen == [0.6, None]
    assert bw.glide_w_spin(None) == bw.GLIDE_W_SPIN
    assert bw.glide_w_spin(0.6) == 0.6
    assert bw.glide_w_spin(2.0) == bw.TURN_W_SPIN_MAX and bw.glide_w_spin(0.05) == bw.TURN_W_SPIN_MIN


def test_the_event_file_asks_0_6_where_the_owner_glides_and_the_globe_turn_stays_slow():
    raw = json.loads(EVENT.read_text(encoding="utf-8"))
    debut = next(s for s in raw["scenes"] if s.get("tour"))
    assert debut["tour"]["glide"] == 0.6
    globe = raw["spots"]["beside_globe"]
    assert globe["meet"]["glide"] == 0.6 and globe["steps"][0]["speed"] == 0.6
    # the turn out at the globe: Khun Miki follows her there, behind her where the lidar does not see (board_walk
    # TURN_W_SPIN_MAX's note: a guest behind her was touched in the simulator at the quicker rate) -- the robot's measured 0.3
    # (28 Nov: the glide's own last turn, `face_w_spin` -- no separate turn step in halves any more)
    assert globe["steps"][0]["face"] == -178 and globe["steps"][0]["face_w_spin"] == 0.3 and len(globe["steps"]) == 1
    # Khun Miki's spot itself stays the board's MoveTo at its own speed (the by-hand walk, the scenes)
    assert raw["spots"]["beside_host"]["steps"][0]["speed"] == 0.45


# ---- review 26 Nov: when the top goes back, and a refused PUT ---------------------------------------------------------

def _glider(board, monkeypatch, calls):
    """A Walker whose glide drive is the real one up to its first line, and a velocity session that says when it opens
    and when it exits (its exit = its zero and the wait for the board to drop the action, up to 3 s)."""
    import app.slamware_sdk as sdk

    w = _walker(board)
    w._sdk = lambda: None
    w.map_fit = lambda: None
    w.mapping_on = False
    w._drop_events = lambda what: None

    class Session:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            calls.append("open")
            return self

        def __exit__(self, *e):
            calls.append("drain")
            return False

        def set(self, vx, w_):
            if vx == 0.0 and w_ == 0.0:
                calls.append("zero")
            return False

    monkeypatch.setattr(sdk, "VelocitySession", Session)
    return w


def test_a_red_stop_in_a_raised_glide_puts_the_top_back_before_the_session_waits(monkeypatch):
    """The red stop is SIGTERM, then SIGKILL event_walk.KILL_AFTER_S (3 s) later; the session's exit waits up to 3 s for
    the board to drop the action. Put back after that wait, the kill could come first and leave the board at 0.6."""
    calls = []
    board = Board("0.5")
    real = board.set_speed
    board.set_speed = lambda v: (calls.append(("top", str(v))), real(v))
    w = _glider(board, monkeypatch, calls)

    def red_stop(*a, **k):
        raise KeyboardInterrupt("SIGTERM")

    monkeypatch.setattr(bw.Walker, "_glide_to", red_stop)
    with pytest.raises(KeyboardInterrupt):
        w._glide({"glide": [[1.0, 0.0]], "speed": 0.6, "label": "x"}, 3, False)
    assert calls == [("top", "0.6"), "open", "zero", ("top", "0.5"), "drain"], calls
    assert board.top == "0.5" and board.sets == ["0.6", "0.5"]          # once, not again after the drain


def test_a_glides_own_turns_go_at_its_steps_rate(monkeypatch):
    """A glide step's `w_spin` (card 3's walk on after the invitation, 0.3) is its own turns' rate; none = GLIDE_W_SPIN."""
    seen = []

    class Done(Exception):
        pass

    def rate(asked):
        seen.append(asked)
        raise Done

    monkeypatch.setattr(bw, "glide_w_spin", rate)
    monkeypatch.setattr(bw.Walker, "_glide_to",
                        lambda self, v, i, label, to, *a, **k: self._glide_turn(v, i, label, 1.0, 6.0))
    for asked in (0.3, None):
        w = _glider(Board("0.5"), monkeypatch, [])
        step = {"glide": [[1.0, 0.0]], "speed": 0.5, "label": "x", **({"w_spin": asked} if asked else {})}
        with pytest.raises(Done):
            w._glide(step, 1, False)
        assert w._glide_w is None                         # the rate is the glide's: gone with it
    assert seen == [0.3, None], seen


def test_a_run_that_finds_the_top_left_high_puts_it_back_before_it_walks(tmp_path, monkeypatch):
    route = tmp_path / "walk.json"
    route.write_text(json.dumps({"dock": {"pose": [0, 0, 0]}, "paths": {"p": {"steps": [{"to": [1.0, 0.0]}]}}}),
                     encoding="utf-8")
    calls = []

    class B:
        top = "0.6"

        def __init__(self, *a, **k):
            pass

        def speed(self):
            return B.top

        def set_speed(self, v):
            calls.append(("top", str(v)))
            B.top = str(v)

        def quality(self):
            return 70

        def power(self):
            return {"dockingStatus": "not_on_dock"}

        def current(self):
            return None

        def pose(self):
            return (0.0, 0.0, 0.0)

    monkeypatch.setattr(bw, "Board", B)
    monkeypatch.setattr(bw, "stop_on_signals", lambda: None)
    monkeypatch.setattr(bw.Walker, "run", lambda self, steps, first: calls.append("run"))
    assert bw.main([str(route), "p"]) == 0
    assert calls == [("top", "0.5"), "run", ("top", "0.5")], calls      # back BEFORE the walk, and at its end as ever
    calls.clear()
    B.top = "0.5"
    assert bw.main([str(route), "p"]) == 0
    assert calls == ["run", ("top", "0.5")], calls                       # found as it should be: no call before it


def test_a_put_the_board_refuses_is_not_taken_for_done():
    import types

    class Client:
        def __init__(self, code):
            self.code = code

        def get(self, path, params=None):
            return types.SimpleNamespace(status_code=200, json=lambda: "0.5")

        def put(self, path, json=None):
            return types.SimpleNamespace(status_code=self.code, text="refused")

    board = bw.Board.__new__(bw.Board)
    board.c = Client(400)
    with pytest.raises(RuntimeError, match="refused"):
        board.set_speed(0.6)
    w = _walker(board)
    assert w._speed_cap_up(0.6, 4) is None                # nothing raised = nothing to put back
    assert any("could not be raised" in s and "refused" in s for s in w.said), w.said
    assert not any("->" in s for s in w.said), w.said
    board.c = Client(200)
    assert _walker(board)._speed_cap_up(0.6, 4) == "0.5"


# ---- 28 Nov: the glide's braking (owner chose "เร่ง/เบรกไวขึ้น (แนะนำ)", the top speed as it was) --------------------
#
# What the base has DONE, from drive_route's 10 Hz velocity lanes (data/robot/runs, 6-20 Oct; board_walk's note above
# GLIDE_ACCEL): it kept up with every ramp asked, so these are floors of what it can, not its ceiling.
BASE_BRAKE_SEEN = 0.56        # m/s^2, its braking where 0.5-0.6 was asked (median; robot_lanes.DriveLimits' note)
BASE_BRAKE_WORST = 0.40       # the worst seen there
#: the ramps before 28 Nov
OLD_ACCEL, OLD_DECEL = 0.45, 0.45


def _old_limits(speed):
    from dataclasses import replace

    return replace(bw.glide_limits(speed), accel=OLD_ACCEL, decel=OLD_DECEL)


def _line(length, limits, base_rate=None, dt=0.05):
    """One straight glide line by robot_lanes.lane_command (the glide's own controller) against the simulator's base
    (walk_sim.SimBase: commands land 0.3 s late, ~0.9 of the speed asked, speed changed no faster than ACCEL -- or
    `base_rate` both ways). (seconds to the point, metres past it once the base has stood)."""
    import numpy as np

    from app import robot_lanes as rl

    was = ws.ACCEL
    if base_rate is not None:
        ws.ACCEL = base_rate
    try:
        b = ws.SimBase((0.0, 0.0, 0.0), np.zeros((0, 2)), dt=dt, noise_m=0.0)
        prev, t, done = (0.0, 0.0), 0.0, None
        while t < 30.0:
            cmd = rl.lane_command(b.pose, (0.0, 0.0), (length, 0.0), prev, dt, None, limits)
            vx, w = (0.0, 0.0) if cmd.done else (cmd.vx, cmd.omega)
            if cmd.done and done is None:
                done = t
            prev = (vx, w)
            b.step(vx, w)
            t += dt
            if done is not None and abs(b.v) < 1e-5 and t - done > 1.0:
                break
        assert done is not None, "the line never ended"
        return done, b.x - length
    finally:
        ws.ACCEL = was


def test_the_glide_brakes_quicker_and_speeds_up_and_tops_out_as_before():
    assert (bw.GLIDE_ACCEL, bw.GLIDE_DECEL) == (0.45, 0.50)
    # speeding up NOT raised: in the pre-flight's late base (0.8 s) on card 3's glide to the globe, 0.55 deepened a
    # touch that is there at 0.45 already (board_walk's note) -- the pre-flight turned it NEW
    assert bw.BOARD_TOP_SPEED == 0.50 and bw.GLIDE_SPEED_MAX == 0.60          # the owner's choice: the ramps only
    lim = bw.glide_limits(0.6)                                               # ... and they are what a glide drives by
    assert (lim.accel, lim.decel, lim.v_max, lim.front_v) == (0.45, 0.50, 0.6, 0.6)


def test_the_planned_braking_stays_under_what_the_base_has_shown():
    # braking planned past what the base does = she rolls past the point (a guest, a table): ~10% under its median
    assert bw.GLIDE_DECEL <= 0.9 * BASE_BRAKE_SEEN + 1e-9, bw.GLIDE_DECEL


@pytest.mark.parametrize("speed", [0.5, 0.6])
def test_a_glide_line_ends_sooner_with_the_quicker_braking(speed):
    for length in (1.0, 1.4):
        new, _ = _line(length, bw.glide_limits(speed))
        old, _ = _line(length, _old_limits(speed))
        assert new <= old - 0.05 + 1e-6, (length, speed, new, old)


def test_a_glide_line_does_not_roll_past_its_point_even_on_the_worst_braking_seen():
    worst_sim = worst_slow = 0.0
    for speed in (0.35, 0.5, 0.6):
        for length in (0.5, 0.7, 1.0, 1.4, 2.2):
            lim = bw.glide_limits(speed)
            worst_sim = max(worst_sim, _line(length, lim)[1])                           # the simulator's base (0.5)
            worst_slow = max(worst_slow, _line(length, lim, base_rate=BASE_BRAKE_WORST)[1])
    assert worst_sim <= 0.01, worst_sim               # 0.6 cm at 0.50 (0.4 at 0.45)
    assert worst_slow <= 0.02, worst_slow             # 1.8 cm at 0.50 (0.5 at 0.45; braking planned at 0.55: 4.2)


def test_a_glide_drives_by_those_limits(monkeypatch):
    """`_glide` takes its line's limits from glide_limits -- the ramps the tests above hold are the ones she drives by."""
    seen = []

    class Done(Exception):
        pass

    def lines(self, step, i, wheels, v, vx0, label, pts, short_ok, limits, note, session, back=None):
        seen.append(limits)
        raise Done

    monkeypatch.setattr(bw.Walker, "_glide_lines", lines)
    w = _glider(Board("0.5"), monkeypatch, [])
    with pytest.raises(Done):
        w._glide({"glide": [[1.0, 0.0]], "speed": 0.6, "label": "x"}, 1, False)
    assert seen == [bw.glide_limits(0.6)], seen
    assert (seen[0].accel, seen[0].decel) == (bw.GLIDE_ACCEL, bw.GLIDE_DECEL)
