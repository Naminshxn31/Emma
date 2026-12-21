"""The dock's long reverse goes by the WHEELS (26 Nov 2026, scripts/board_walk.py DOCK_BY_WHEELS, `_DockWheels`).

Owner, 26 Nov ~01:00: "มันยังถอยไม่สุดเลยทำไม". The dock and its prop box had been turned to face ~181 deg; lined up 1.9 m out
on the dock's line (0.00-0.04 m off the point, Q74-78), four of the eight ways home after it stopped on "the board's pose
jumped 0.17-0.19 m / 0-1° while backing -- stopped where it is" 0.5-1.1 m out: in the box (its walls are on no map) the
board relocalizes, the wheels do not jump. What these hold down:
* a jump of the board's pose in the box -- deeper, aside, flipping back and forth -- no longer stops the reverse, in the
  floor simulator's lobby room on the real Walker; with the switch off it stops her, as it did that night;
* every real stop is still one: something behind her (the bumper), the wheels stopped (a stall, by the wheels), the
  wheels' odometry going quiet (DOCK_ODO_RETRIES + 1 missing reads in a row, standing from the first -- since the review
  of 26 Nov a single slow read is stood for and asked again), a person's B, past the dock pose with no contact, and the
  board's pose jumping BEFORE she moves;
* since that review: wheels that turn while the board's pose does not (slipping, something behind giving way) are a
  stall, a step of the wheels she cannot roll is a stop, and the anchor's standing reads must agree;
* the wheels' travel is laid along the dock's LINE (the heading turned by `axis_offset_deg`) and scaled as the glides
  scale it -- laid along the heading she would hold a line 2.3° off for 1.9 m;
* no odometry where she lined up = the board's pose under the jump guard, as before 26 Nov, said.
"""
from __future__ import annotations

import math
import re

import pytest

from tests.test_board_walk import _Clock, _walk
from tests.test_floor_sim import _layout, fs

DOC = {"dock": {"pose": [1.0, 3.0, 0.0], "back_from_m": 1.9, "axis_offset_deg": 2.3}}
STEPS = [{"to": [6.0, 4.5], "speed": 0.3}, {"do": "dock"}]
#: 26 Nov 00:46-00:55: 0.17-0.19 m, 0-1°, 0.5-1.1 m out
JUMP = {"m": 0.18, "deg": 1.0, "within_m": 1.1}


def _home(seed: int, **world) -> dict:
    """The real Walker in the floor simulator's 10 x 6 m room: a leg, then home facing out (the file's way)."""
    return fs.run_walk(_layout(dock=(1.0, 3.0, 0.0)), DOC, STEPS, (5.0, 3.0, 0.0), seed=seed, **world)


def _switch_off(monkeypatch):
    real = fs.ws.load_board_walk

    def load():
        bw = real()
        bw.DOCK_BY_WHEELS = False
        return bw

    monkeypatch.setattr(fs.ws, "load_board_walk", load)


@pytest.mark.parametrize("jump", [JUMP, dict(JUMP, period_s=1.2), dict(JUMP, dir_deg=90.0), dict(JUMP, dir_deg=0.0)],
                         ids=["deeper", "flipping", "aside", "outward"])
def test_the_boards_pose_jumping_in_the_box_no_longer_stops_the_reverse(jump):
    for seed in range(2):
        res = _home(seed, box_jump=jump)
        said = "\n".join(res["said"])
        assert res["end"] == "done" and res["on_dock"], (seed, res["reason"], res["said"][-4:])
        assert abs(res["aside_m"]) <= fs.MAX_DOCK_ASIDE_M and abs(res["crooked_deg"]) <= fs.MAX_DOCK_CROOKED_DEG, res
        assert "backing by the wheels" in said and "a relocalization: on by the wheels" in said, said[-600:]
        assert res["touched"] == []


def test_with_the_switch_off_the_same_jump_stops_her_as_it_did_on_26_nov(monkeypatch):
    _switch_off(monkeypatch)
    for seed in range(2):
        res = _home(seed, box_jump=JUMP)
        assert res["end"] == "stop" and not res["on_dock"], res
        assert "the board's pose jumped" in res["reason"] and "while backing -- stopped where it is" in res["reason"]


def test_something_behind_her_still_stops_the_reverse():
    """A thing on her line 0.6 m out, behind her (the lidar does not look there): the bumper, no second try, and the
    wheels are not driven on into it."""
    for seed in range(2):
        res = _home(seed, things=[(1.6, 3.03, 0.12)])
        assert res["end"] == "stop" and not res["on_dock"], res
        assert "board event (bumper?)" in res["reason"] and "not tried again" in res["reason"], res["reason"]
        out = res["pose"][0] - 1.0
        assert 0.95 < out < 1.1, res["pose"]                  # the base's back at the thing (0.6 + 0.12 + 0.30)


def test_the_wheels_odometry_going_quiet_stops_her_where_she_is():
    for seed in range(2):
        res = _home(seed, odo_gone_within_m=1.0)
        assert res["end"] == "stop" and not res["on_dock"], res
        assert "odometry stopped answering while backing onto the dock -- stopped where it is" in res["reason"]
        assert 0.9 < res["pose"][0] - 1.0 < 1.0, res["pose"]   # one tick past where it went quiet, no further


def test_no_odometry_where_she_lined_up_is_the_boards_pose_as_before(monkeypatch):
    monkeypatch.setattr(fs, "wheel_odo", lambda w: None)
    res = _home(0)
    said = "\n".join(res["said"])
    assert res["end"] == "done" and res["on_dock"], res["reason"]
    assert "no wheel odometry from the board where it lined up -- backing by its pose" in said
    assert "backing by the wheels" not in said
    res = _home(0, box_jump=JUMP)
    assert res["end"] == "stop" and "pose jumped" in res["reason"], res["reason"]


# ---- `_back_home` on a straight base, the stops one by one --------------------------------------------------------

class _Box:
    """A base backing along -x onto a dock at (0, 0) that faces +x. `board_jump(x)` -> what the BOARD's pose adds at
    true x (the box's relocalizations); its wheels read the true travel in their own frame (another origin, heading
    pi, scale `odo_scale`); `blocked_at`: the base stops there (behind her: no bumper); `body_at`: the dock's body;
    `contacts`: whether the dock ever says on_dock; `odo_quiet_at`: odometry None from there on."""

    def __init__(self, x=1.9, *, board_jump=None, blocked_at=None, body_at=-0.02, contacts=True, odo_quiet_at=None,
                 odo_scale=0.982, y=0.0, h=0.0):
        self.x, self.y, self.h, self.vx, self.om = x, y, h, 0.0, 0.0
        self.board_jump, self.blocked_at, self.body_at = board_jump, blocked_at, body_at
        self.contacts, self.odo_quiet_at, self.odo_scale = contacts, odo_quiet_at, odo_scale
        self.travel, self.quiet = 0.0, False

    def pose(self):
        jx, jy = (0.0, 0.0) if self.board_jump is None else self.board_jump(self.x)
        return (self.x + jx, self.y + jy, self.h)

    def odo(self):
        if self.odo_quiet_at is not None and self.x <= self.odo_quiet_at:
            self.quiet = True
        if self.quiet:
            return None
        d = self.odo_scale * self.travel                  # rolled along the base's own heading (+ = ahead)
        return (10.0 + d * math.cos(math.pi), 5.0 + d * math.sin(math.pi), math.pi)

    def power(self):
        on = self.contacts and self.x <= 0.0
        return {"dockingStatus": "on_dock" if on else "not_on_dock", "isCharging": on}

    def events(self):
        return []

    def quality(self):
        return 70

    def move(self, dt):
        nx = self.x + self.vx * dt * math.cos(self.h)
        if self.blocked_at is not None and nx < self.blocked_at:
            nx = self.x
        if self.body_at is not None and nx < self.body_at:
            nx = self.body_at
        self.travel += (nx - self.x) / math.cos(self.h)
        self.x = nx


def _reverse(monkeypatch, box, *, taken_at=None, gate=None):
    """`_back_home` from 1.9 m out (the gate's pose = where the base stands, the wheels read there). -> (walker,
    (docked, reason, blocked) or the Stop raised, said)."""
    import app.slamware_sdk as sw

    bw = _walk()
    monkeypatch.setattr(bw, "time", _Clock(on_sleep=box.move))

    class Session:
        def __init__(self, sdk, *a, **k):
            self.last_renew = None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            box.vx = 0.0

        def set(self, vx, w_):
            if taken_at is not None and vx < 0 and box.x <= taken_at:
                self.last_renew, box.vx = "taken", 0.0
                return True
            box.vx, box.om = vx, w_
            return False

    monkeypatch.setattr(sw, "VelocitySession", Session)
    w = bw.Walker(box, {"dock": {"pose": [0.0, 0.0, 0.0], "back_from_m": 1.9}}, False, False)
    w.sdk = object()
    said = []
    w.say = said.append
    w._glide_odo = box.odo
    w._reverse_from = (gate or box.pose(), box.odo())
    try:
        got = w._back_home(0.0, 0.0, 0.0, bw.OVERSHOOT_M, 0.0)
    except bw.Stop as e:
        got = e
    assert box.vx == 0.0                                  # whatever ended it, the session's zero went out
    return bw, w, got, said


def test_a_deeper_flip_of_the_boards_pose_is_ridden_onto_the_contacts(monkeypatch):
    box = _Box(board_jump=lambda x: (-0.18, 0.0) if x < 1.0 else (0.0, 0.0))
    bw, w, got, said = _reverse(monkeypatch, box)
    assert got[0] is True, got
    assert -0.03 <= box.x <= 0.0                          # on the contacts, pressed onto the springs (SEAT_M)
    assert any(re.search(r"jumped 0\.1[89] m", s) and "on by the wheels" in s for s in said), said
    assert type(w.b).__name__ == "_Box"                   # the guard is taken off again


def test_the_wheels_stopped_out_there_is_a_stall_and_not_tried_again(monkeypatch):
    # behind her, no bumper: the wheels stop at 1.2 m out -- while the board's pose keeps jumping about
    box = _Box(blocked_at=1.2, board_jump=lambda x: (0.0, 0.17) if x < 1.4 else (0.0, 0.0))
    bw, w, got, said = _reverse(monkeypatch, box)
    docked, reason, blocked = got
    assert not docked and blocked and "the wheels stopped after" in reason, got
    assert box.x == pytest.approx(1.2, abs=0.01)


def test_odometry_going_quiet_is_a_stop_where_she_is(monkeypatch):
    box = _Box(odo_quiet_at=1.0)
    bw, w, got, said = _reverse(monkeypatch, box)
    assert isinstance(got, bw.Stop) and "odometry stopped answering" in str(got), got
    assert 0.96 <= box.x <= 1.0                           # the tick it went quiet, no further


def test_a_person_taking_the_base_and_no_contact_still_stop_her(monkeypatch):
    bw, w, got, said = _reverse(monkeypatch, _Box(), taken_at=0.8)
    assert got[1] == bw.TAKEN_AWAY and got[2] is True, got
    # a dock with no power, its body further in than the seek goes: past the overshoot, on looking for the contacts by
    # what was ASKED, and no further blind (DOCK_SEEK_M)
    box = _Box(contacts=False, body_at=-1.0)
    bw, w, got, said = _reverse(monkeypatch, box)
    docked, reason, blocked = got
    assert not docked and blocked and "no further blind" in reason, got
    assert -bw.OVERSHOOT_M - bw.DOCK_SEEK_M - 0.05 <= box.x <= -bw.OVERSHOOT_M, box.x


def test_the_boards_pose_jumping_before_she_moves_is_still_a_stop(monkeypatch):
    box = _Box()
    bw, w, got, said = _reverse(monkeypatch, box, gate=(1.9 - 0.20, 0.0, 0.0))     # the gate read it 0.20 m deeper
    assert isinstance(got, bw._Jumped) and "before the reverse" in str(got), got
    assert box.x == pytest.approx(1.9)                    # not a centimetre


def test_the_wheels_travel_is_laid_along_the_docks_line_and_scaled_as_the_glides(monkeypatch):
    """The dock's line is its heading turned by `axis_offset_deg` (the base ROLLS 2.3° off the heading the board reads).
    1.9 m straight back on the wheels from the gate's pose on that line ends ON the dock pose; laid along the heading
    alone it would end 7.6 cm aside. And the wheels read 0.982 of the way (GLIDE_ODO_SCALE): 1.9 m is 1.9 m."""
    import types

    bw = _walk()
    axis = math.radians(2.3)
    start = (1.9 * math.cos(axis), 1.9 * math.sin(axis), 0.0)           # on the line, the dock's heading 0
    clock = iter(range(1000, 2000))
    # 30 s between reads: the 1.9 m between these two is within what she can roll (DOCK_ODO_STEP_SLACK_M, 26 Nov)
    monkeypatch.setattr(bw, "time", types.SimpleNamespace(monotonic=lambda: float(next(clock)) * 30.0))
    reads = iter([(0.0, 0.0, 0.0), (-1.9 * bw.GLIDE_ODO_SCALE, 0.0, 0.0)])  # the odometry's own frame: x ahead
    board = types.SimpleNamespace(pose=lambda: start)
    g = bw._DockWheels(board, 0.08, lambda: next(reads), (start, (0.0, 0.0, 0.0)), axis=axis,
                       scale=(bw.GLIDE_ODO_SCALE, bw.GLIDE_ODO_TURN))
    assert g.pose() == pytest.approx(start)
    x, y, h = g.pose()
    assert math.hypot(x, y) < 0.001 and h == pytest.approx(0.0), (x, y)
    reads = iter([(0.0, 0.0, 0.0), (-1.9, 0.0, 0.0)])
    plain = bw._DockWheels(board, 0.08, lambda: next(reads), (start, (0.0, 0.0, 0.0)))
    plain.pose()
    x, y, _ = plain.pose()
    assert y == pytest.approx(1.9 * math.sin(axis), abs=0.002)          # 7.6 cm aside: what `axis` is there for


# ---- the simulator's dock area follows TODAY's dock (26 Nov) ---------------------------------------------------------

TODAY_DOCK = (-6.86, -6.79, 174.0)


def _grid_round_the_dock():
    """Cells along today's dock's line and beside it: (out, lat) on its true axis (heading + the base's roll)."""
    a = math.radians(TODAY_DOCK[2] + fs.ws.ROLL_OFF_DEG)
    ux, uy = math.cos(a), math.sin(a)
    at = {}
    for out in (-0.40, -0.20, 0.0, 0.10, 1.0, 2.1, 2.4):
        for lat in (0.0, 0.30, 0.42):
            at[(out, lat)] = (TODAY_DOCK[0] + out * ux - lat * uy, TODAY_DOCK[1] + out * uy + lat * ux)
    far = [(-10.0, -10.0), (-3.0, -3.0)]                   # the grid's corners
    return fs.Grid(fs.ws.explore_blob(list(at.values()) + far)), at


def test_the_base_footprint_on_todays_dock_and_its_way_in_are_taken_out_of_the_truth_and_beside_it_stays():
    """25 Nov 19:35 the dock moved ~0.25 m east of 16 Nov's, and 16 Nov's nook cells came to lie under the base on it
    (0.27-0.34 m aside, inside its 0.35 m half-width) -- every card-1 pre-flight red on "arms -0.04 m". Where the base
    stands and rolls in is empty; beside it (the arms' reach, the box's sides) nobody knows."""
    g, at = _grid_round_the_dock()
    n = fs.clear_dock_way(g, TODAY_DOCK, 1.9)
    left = {k for k, (x, y) in at.items() if g.occ[g.rc(x, y)]}
    assert left == {(-0.40, 0.0), (-0.40, 0.30), (-0.40, 0.42), (2.4, 0.0), (2.4, 0.30), (2.4, 0.42),
                    (-0.20, 0.42), (0.0, 0.42), (0.10, 0.42), (1.0, 0.42), (2.1, 0.42)}, sorted(left)
    assert n == 10


def _beside_the_dock(out0: float, out1: float, lat: float = 0.40) -> list:
    """Cells of the room's dock (1, 3) facing +x, on its TRUE axis (the base rolls 2.3 deg off): `lat` aside, `out0..out1`."""
    a = math.radians(fs.ws.ROLL_OFF_DEG)
    n = int(round((out1 - out0) / 0.05)) + 1
    return [(1.0 + o * math.cos(a) - lat * math.sin(a), 3.0 + o * math.sin(a) + lat * math.cos(a))
            for o in (out0 + k * (out1 - out0) / (n - 1) for k in range(n))]


def test_on_todays_layout_the_arms_are_judged_once_she_is_out_of_the_box():
    """TODAY's dock stands in the stage box, which is in no truth (BOX_EXIT_M): 16 Nov's nook cells beside it, at the
    arms' reach, read 0.00..-0.04 on every walk out of it. On today's layout the arms are judged from BOX_EXIT_M out (the
    least gap before that kept apart); on another night's from 0.30, as ever; and beyond the box, as ever."""
    doc = {"dock": {"pose": [1.0, 3.0, 0.0]}}
    steps = [{"do": "undock"}, {"to": [6.0, 3.0], "speed": 0.3}]

    def walk(extra, today):
        lay = _layout(extra=extra, dock=(1.0, 3.0, 0.0))
        if today:
            lay.box_exit_m = fs.BOX_EXIT_M
        return fs.run_walk(lay, doc, steps, (1.0, 3.0, 0.0), seed=0)

    beside = _beside_the_dock(-0.25, 0.05)
    today, night = walk(beside, True), walk(beside, False)
    assert today["end"] == night["end"] == "done", (today["reason"], night["reason"])
    assert today["min_arm_gap"] >= fs.MIN_ARM_GAP_M and today["min_box_arm_gap"] < fs.MIN_ARM_GAP_M, today
    assert night["min_arm_gap"] < fs.MIN_ARM_GAP_M and night["min_box_arm_gap"] == 9.0, night
    further = walk(beside + _beside_the_dock(0.75, 0.95), True)   # out of the box: judged as ever
    assert further["min_arm_gap"] < fs.MIN_ARM_GAP_M, further



# ---- review 26 Nov: what the wheels cannot see by themselves, and a slow read ---------------------------------------

class _Slip(_Box):
    """From `slip_at` out the wheels turn on and the base moves only `give` of it: slipping on the dock's plate, or
    pushing something behind her that gives way. `odo_jump`: (at, metres) -- the odometry jumps that much deeper once.
    `odo_gap`: (at, reads) -- that many reads give no odometry (slower than ODO_TIMEOUT_S), then it answers again."""

    def __init__(self, slip_at=None, give=0.0, odo_jump=None, odo_gap=None, **k):
        super().__init__(**k)
        self.slip_at, self.give, self.odo_jump, self.odo_gap = slip_at, give, odo_jump, odo_gap
        self.jumped, self.gap_reads = False, []

    def move(self, dt):
        if self.slip_at is not None and self.x <= self.slip_at and self.vx < 0:
            d = self.vx * dt
            self.travel += d
            self.x += d * self.give
            return
        super().move(dt)

    def odo(self):
        if self.odo_gap is not None and self.x <= self.odo_gap[0] and len(self.gap_reads) < self.odo_gap[1]:
            self.gap_reads.append((self.x, self.vx))
            return None
        o = super().odo()
        if o is not None and self.odo_jump is not None and self.x <= self.odo_jump[0]:
            self.jumped = True
            return (o[0] + self.odo_jump[1], o[1], o[2])
        return o


@pytest.mark.parametrize("give", [0.0, 0.05], ids=["slipping", "giving_way"])
def test_wheels_that_turn_while_she_does_not_are_a_stall(monkeypatch, give):
    """The stall by the wheels never comes when they keep counting: the board's pose beside them does."""
    box = _Slip(slip_at=1.2, give=give)
    bw, w, got, said = _reverse(monkeypatch, box)
    docked, reason, blocked = got
    assert not docked and blocked and "slipping, or something behind giving way" in reason, got
    assert box.x > 1.1, box.x                             # the base: where it met it, near enough
    assert -box.travel * box.odo_scale < 1.9 - 1.2 + 0.35, box.travel   # the wheels: ~a STALL_NET_S window past it


def test_a_board_that_tracks_her_is_no_slip_even_through_its_jumps(monkeypatch):
    # the box's relocalizations (the 26 Nov night: 0.17-0.19 m, here deeper AND back out) are not her standing still
    box = _Slip(board_jump=lambda x: (-0.18, 0.0) if 0.6 < x < 1.0 else (0.0, 0.0))
    bw, w, got, said = _reverse(monkeypatch, box)
    assert got[0] is True, got


def test_an_odometry_step_she_cannot_roll_is_a_stop_where_she_is(monkeypatch):
    box = _Slip(odo_jump=(1.0, 0.5))
    bw, w, got, said = _reverse(monkeypatch, box)
    assert isinstance(got, bw.Stop) and "odometry jumped" in str(got) and "not the wheels" in str(got), got
    assert 0.95 <= box.x <= 1.0                           # the read it came in, no further


@pytest.mark.parametrize("slow", [0.20, 0.35, 0.40, 0.45])
def test_a_slow_answer_right_after_a_fast_one_is_no_jump_of_the_wheels(monkeypatch, slow):
    """Review 26 Nov round 6: the step cap counted from when each read was ASKED, but the answer comes from later -- a
    0.4 s answer right after a 0.02 s one (both under ODO_TIMEOUT_S: answers, not misses) read as more than she can roll
    and stopped the reverse. The base backs at exactly BACK_FAST_SPEED here: no jump, no slip -- no stop. (An odometry
    step she cannot roll is still one: the test above.)"""
    import types

    bw = _walk()
    clock = {"t": 1000.0}
    monkeypatch.setattr(bw, "time", types.SimpleNamespace(monotonic=lambda: clock["t"]))
    v, x0 = bw.BACK_FAST_SPEED, 2.0

    def pos():
        return x0 - v * (clock["t"] - 1000.0)                   # backing along -x from where she lined up

    board = types.SimpleNamespace(pose=lambda: (pos(), 0.0, 0.0))
    reads = {"n": 0}

    def odo():
        reads["n"] += 1
        clock["t"] += 0.02 if reads["n"] % 2 else slow           # the answer comes this long after the ask
        return (pos() - x0, 0.0, 0.0)                            # the odometry's own frame: 0 where she lined up

    g = bw._DockWheels(board, v, odo, ((x0, 0.0, 0.0), (0.0, 0.0, 0.0)))
    for _ in range(40):
        q = g.pose()
        assert q[0] == pytest.approx(pos(), abs=1e-9)
        clock["t"] += 0.1                                        # the reverse's tick


def test_a_slow_read_of_the_wheels_is_stood_for_and_asked_again(monkeypatch):
    box = _Slip(odo_gap=(1.0, 2))
    bw, w, got, said = _reverse(monkeypatch, box)
    assert got[0] is True, got                             # on, and onto the contacts
    assert len(box.gap_reads) == 2 and len({round(x, 4) for x, _vx in box.gap_reads}) == 1, box.gap_reads
    assert box.gap_reads[-1][1] == 0.0                    # the zero went out at the first: she stood for the second
    assert sum("asking again" in s for s in said) == 2, said
    # past DOCK_ODO_RETRIES in a row: the stop where she is, as before
    box = _Slip(odo_gap=(1.0, 99))
    bw, w, got, said = _reverse(monkeypatch, box)
    assert isinstance(got, bw.Stop) and "odometry stopped answering" in str(got), got
    assert len(box.gap_reads) == bw.DOCK_ODO_RETRIES + 1 and 0.96 <= box.x <= 1.0


def _gate(monkeypatch, reads):
    """`_ready_to_reverse` on the dock (0, 0) facing +x, 1.9 m out: the board's pose reads, in order."""
    bw = _walk()
    monkeypatch.setattr(bw, "time", _Clock())
    left = list(reads)

    class B:
        def pose(self):
            return left.pop(0) if len(left) > 1 else left[0]

        def quality(self):
            return 70

    w = bw.Walker(B(), {"dock": {"pose": [0.0, 0.0, 0.0], "back_from_m": 1.9}}, False, False)
    said = []
    w.say = said.append
    w._glide_odo = lambda: (0.0, 0.0, 0.0)
    try:
        w._ready_to_reverse(0.0, 0.0, 0.0, 0.0, 1.9)
    except bw.Stop as e:
        return bw, w, e, said
    return bw, w, None, said


def test_the_anchor_reads_must_agree_and_their_median_pass_the_gate(monkeypatch):
    on = (1.90, 0.00, 0.0)
    # steady: the median, nothing said
    bw, w, stop, said = _gate(monkeypatch, [on, (1.90, 0.005, 0.0), (1.91, 0.0, 0.0), (1.90, -0.005, 0.0), (1.89, 0.0, 0.0)])
    assert stop is None and w._reverse_from[0] == pytest.approx((1.90, 0.0, 0.0)) and said == [], (stop, said)
    # one read 5 cm off: all read again, the second batch's median
    bw, w, stop, said = _gate(monkeypatch, [on, on, (1.90, 0.05, 0.0), on, on] + [(1.88, 0.01, 0.0)] * 5)
    assert stop is None and w._reverse_from[0] == pytest.approx((1.88, 0.01, 0.0)), stop
    assert any("read again" in s for s in said), said
    # never still: no reverse
    shaky = [on, on, (1.90, 0.05, 0.0), on, on]
    bw, w, stop, said = _gate(monkeypatch, shaky + shaky)
    assert stop is not None and "would not hold still" in str(stop) and w._reverse_from is None, stop
    # the gate passed one read on the line; the others agree 7 cm aside: the median through the same gate
    aside = (1.90, 0.07, 0.0)
    bw, w, stop, said = _gate(monkeypatch, [on, aside, aside, aside, aside] + [aside] * 5)
    assert stop is not None and "by the median of the standing reads" in str(stop) and w._reverse_from is None, stop
