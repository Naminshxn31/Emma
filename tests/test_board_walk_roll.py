"""Card 1's walk out of the box ROLLS ON into its glide to the corner -- one motion, no stand at the box's mouth (owner
25 Nov 2026 ~21:35, on the plan's point 1 = the mouth and point 2 = the corner: "ส่วนการเดินทำไมไม่เดินไปจุดที่สองเลยจะเดิน
สองรอบทำไม") -- and the review of that night's board_walk changes.

What these hold down (scripts/floor_sim.py's lobby from the sim world's dock -- a simulation, not the robot -- and
board_walk's own fakes):
* one motion: no stand and no crawl between the box's line and the corner; the walk out's own closing line (what the
  box's latch reads) is at the mouth, before the glide;
* the after-box gate is still asked before anything map-based: Q or the lidar's fit not good on the way out = she stops
  at the mouth and the standing gate decides as before (and ends the walk when it fails there too);
* the corner more than GLIDE_ALIGN_DEG off her heading = no roll: the standing glide turns on the spot first;
* the red stop between the two steps or mid-glide: the walk out's velocity session sends its zero;
* someone ahead on the way out is still stood for;
* review 25 Nov: a glide entered moving goes by the wheels; a gap past the watchdog is driven on from standstill (B /
  the robot's screen still stops) and a long read does not open the pose-jump guard; the glide reads its pose after the
  lidar; the roll's session waits for the board's drop when it ends by a stop; the lidar retry says how many more reads;
  only the walk out of the box goes at 0.25 m/s.
"""
from __future__ import annotations

import asyncio
import json
import math
import types
from pathlib import Path

import pytest

from app import event_host, event_walk
from tests.test_board_walk import _walk as _bw_module
from tests.test_debut_forward import _Base, _forward_walker
from tests.test_floor_sim import _NIGHT_SKIP, fs

ROOT = Path(__file__).resolve().parents[1]
#: The sim world's dock (spots_olddock: the dock moved on the robot 25 Nov; the world's furniture is 16 Nov's).
DOCK = (-7.10, -6.84, 168.0)
CORNER = (-9.37, -6.35)
OUT = {"forward": 1.3, "speed": 0.25, "label": "เดินออกไปข้างหน้า", "short_ok": False}
DOC = {"dock": {"pose": list(DOCK)}, "events": True, "patience_s": 45, "min_quality": 40, "min_fit": 0.2}


def _corner(at=CORNER, face=85.0):
    return {"glide": [[at[0], at[1]]], "face": face, "speed": 0.5, "label": "ไปมุมแล้วหันหาแขก", "after_box": True}


@pytest.fixture(scope="module")
def box_lobby(tmp_path_factory):
    if not (ROOT / "data/robot/waypoints/floor1.json").exists():
        pytest.skip(_NIGHT_SKIP)
    # the sim world's dock given as such: since 29 Nov a re-learnt dock more than 0.30 m from floor1.json's is left
    # out (floor_sim.todays_dock = event_host.dock_doc), and this one is the 25 Nov east box, 5.6 m from today's file
    lay = fs.load_layout(dock=DOCK)
    if lay is None:
        pytest.skip(_NIGHT_SKIP)
    return lay


def _world(lay, start=DOCK, **kw):
    w = fs.FloorWorld(lay, (start[0], start[1], math.radians(start[2])), seed=3, **kw)
    w.trace = []
    w.sleep(1.0)
    return w


def _walk(w, steps, max_s=240.0, **doc):
    return fs._drive(w, dict(DOC, **doc), [dict(s) for s in steps], max_s)


def _along(x, y):
    h = math.radians(DOCK[2])
    return (x - DOCK[0]) * math.cos(h) + (y - DOCK[1]) * math.sin(h)


def _speeds(w):
    """[(t, along the box's line, speed m/s)] of the TRUE base."""
    tr = w.trace
    return [(ta, _along(xa, ya), math.hypot(xb - xa, yb - ya) / max(tb - ta, 1e-6))
            for (ta, xa, ya, _), (tb, xb, yb, _) in zip(tr, tr[1:])]


def _longest_stand(w, until):
    """The longest she stood (s, under 0.02 m/s) after setting out and before she was within 0.12 m of `until`."""
    tr = w.trace
    x0, y0 = tr[0][1], tr[0][2]
    t_go = next(t for t, x, y, _ in tr if math.hypot(x - x0, y - y0) > 0.02)
    t_end = next(t for t, x, y, _ in tr if math.hypot(x - until[0], y - until[1]) < 0.12)
    longest, s0 = 0.0, None
    for t, _a, v in _speeds(w):
        if not t_go <= t <= t_end:
            continue
        if v < 0.02:
            s0 = t if s0 is None else s0
            longest = max(longest, t - s0 + 0.0)
        else:
            s0 = None
    return longest


def _closing_line(events):
    lines = [k for k, e in enumerate(events) if isinstance(e.get("forward_line"), dict) and e["forward_line"].get("end")]
    assert len(lines) == 1, events
    k = lines[0]
    run = types.SimpleNamespace(forward_line=events[k]["forward_line"], line_lost=False, killed=False)
    return k, event_walk.walked_m(run)


# ---- one motion -------------------------------------------------------------------------------------------------

def test_the_walk_out_rolls_on_to_the_corner_with_no_stand_at_the_mouth(box_lobby):
    w = _world(box_lobby)
    end, reason, said, events = _walk(w, [OUT, _corner()])
    assert end == "done", (reason, said)
    assert any("rolling on into step 2" in s for s in said), said
    assert _longest_stand(w, CORNER) < 0.3, (_longest_stand(w, CORNER), said)
    # through the box's mouth at speed: no crawl there (before: the walk out braked to a stop at 1.3 m)
    mouth = [v for t, a, v in _speeds(w) if 1.15 <= a <= 1.6]
    assert mouth and min(mouth) > 0.15, (min(mouth), said)
    x, y, deg = w.base.x, w.base.y, math.degrees(w.base.yaw)
    assert math.hypot(x - CORNER[0], y - CORNER[1]) < 0.12 and abs((deg - 85.0 + 180) % 360 - 180) < 4.0, (x, y, deg)
    # the box's latch reads the walk out's OWN closing line, at the mouth, said before its step is done (event_box)
    k, walked = _closing_line(events)
    assert walked is not None and walked >= 1.3 - event_host.WALKED_OUT_TOL_M, walked
    assert k < events.index({"step": 1}) < events.index({"step": 2}), events
    assert any("rolled on from the walk out" in s for s in said), said


def test_the_lidar_not_on_the_map_on_the_way_out_stops_her_at_the_mouth(box_lobby):
    """The after-box gate is asked of the walk out's last frames; not passed = no roll, and the run's own gate, standing at
    the mouth, says the same and ends the walk -- nothing map-based was driven."""
    w = _world(box_lobby)
    end, reason, said, events = _walk(w, [OUT, _corner()], min_fit=0.99)
    assert end == "stop" and "after the walk out" in reason, (end, reason)
    assert any("not rolling on" in s and "does not lie on this map" in s for s in said), said
    assert _along(w.base.x, w.base.y) < 1.3 + 0.12, (w.base.x, w.base.y)
    assert w.cmd == (0.0, 0.0)
    _k, walked = _closing_line(events)
    assert walked >= 1.3 - event_host.WALKED_OUT_TOL_M                    # out of the box all the same (corner_short)


def test_a_low_q_on_the_way_out_stops_her_at_the_mouth(box_lobby):
    w = _world(box_lobby)
    w.quality = lambda: 30
    end, reason, said, _ = _walk(w, [OUT, _corner()])
    assert end == "stop" and "localization quality 30 < 40 after the walk out" in reason, (end, reason)
    assert any("not rolling on" in s and "quality 30" in s for s in said), said
    assert _along(w.base.x, w.base.y) < 1.3 + 0.12 and w.cmd == (0.0, 0.0)


def test_a_corner_off_her_heading_is_turned_to_standing_and_by_the_wheels(box_lobby):
    """18 deg off (a box put down crooked): no roll -- the standing glide turns on the spot first, as ever. Review 25 Nov
    (point 1): that glide is entered while the base still brakes from the walk out; it must still go by the wheels."""
    at = (-9.44, -6.02)
    w = _world(box_lobby)
    end, reason, said, _ = _walk(w, [OUT, _corner(at)])
    assert end == "done", (reason, said)
    assert any("not rolling on" in s and "off her heading" in s for s in said), said
    glided = [s for s in said if "glided" in s]
    assert glided and "board_off" in glided[0], said
    assert math.hypot(w.base.x - at[0], w.base.y - at[1]) < 0.12


def test_someone_ahead_on_the_way_out_is_still_stood_for(box_lobby):
    h = math.radians(DOCK[2])
    person = (DOCK[0] + 2.05 * math.cos(h), DOCK[1] + 2.05 * math.sin(h))
    w = _world(box_lobby, people=[{"at": person, "from_s": 0.0, "to_s": 1e9, "leave_after_seen_s": 6.0}])
    end, reason, said, events = _walk(w, [OUT, _corner()])
    assert end == "done", (reason, said)
    assert w.min_person_gap > 0.1, (w.min_person_gap, said)
    assert _longest_stand(w, CORNER) >= 1.0, said       # she stood for them (the guest steps aside in the sim)


# ---- the red stop -------------------------------------------------------------------------------------------------

def _patched(monkeypatch, patch):
    load = fs.ws.load_board_walk

    def loaded():                                        # each run loads board_walk afresh: patch that one
        mod = load()
        patch(mod)
        return mod

    monkeypatch.setattr(fs.ws, "load_board_walk", loaded)


def test_a_bumper_at_the_boxs_mouth_stops_the_rolled_glide(box_lobby, monkeypatch):
    """The board's events are read every tick of the walk out; one that comes between its last read and the glide's first
    is about this same drive -- not read off as "before this drive" the way a standing glide's start reads them."""
    world = {}

    def patch(mod):
        orig = mod.Walker.forward

        def forward(self, step, i, roll_into=None):
            orig(self, step, i, roll_into)
            world["w"].bumped = True
        mod.Walker.forward = forward

    _patched(monkeypatch, patch)
    w = world["w"] = _world(box_lobby)
    end, reason, said, _ = _walk(w, [OUT, _corner()])
    assert end == "stop" and "board event" in reason, (end, reason, said)
    assert any("rolling on" in s for s in said) and w.cmd == (0.0, 0.0)


def test_the_red_stop_between_the_walk_out_and_its_glide_zeroes_the_wheels(box_lobby, monkeypatch):
    def patch(mod):
        def glide(self, step, i):
            raise KeyboardInterrupt("SIGTERM")           # before the glide took the walk out's session up
        mod.Walker.glide = glide

    _patched(monkeypatch, patch)
    w = _world(box_lobby)
    with pytest.raises(KeyboardInterrupt):
        _walk(w, [OUT, _corner()])
    assert w.cmd == (0.0, 0.0)


def test_the_red_stop_mid_glide_zeroes_the_walk_outs_session(box_lobby, monkeypatch):
    def patch(mod):
        orig = mod.Walker._glide_set

        def glide_set(self, v, vx, w_, what):
            if vx > 0.1 and _along(self.b.raw()[0], self.b.raw()[1]) > 1.7:
                raise KeyboardInterrupt("SIGTERM")
            return orig(self, v, vx, w_, what)
        mod.Walker._glide_set = glide_set

    _patched(monkeypatch, patch)
    w = _world(box_lobby)
    with pytest.raises(KeyboardInterrupt):
        _walk(w, [OUT, _corner()])
    assert w.cmd == (0.0, 0.0)


# ---- roll_anchor ----------------------------------------------------------------------------------------------------

def _fr(x, fit, wheels=True):
    return (x, 0.0, 0.0), ((x + 10.0, 5.0, 0.0) if wheels else None), fit


def test_the_anchor_is_the_frame_the_lidar_fits_best_and_the_gate_is_the_standing_gates():
    bw = _bw_module()
    frames = [_fr(1.00, 0.3), _fr(1.05, 0.9), _fr(1.10, 0.5), _fr(1.15, 0.6)]
    (pose, odo, fit), why = bw.roll_anchor(frames, 60, 40, 0.2, (3.0, 0.0))
    assert pose == (1.05, 0.0, 0.0) and odo == (11.05, 5.0, 0.0) and fit == 0.6 and why == ""   # median of the last 3
    assert bw.roll_anchor(frames, 60, 40, 0.7, (3.0, 0.0))[0] is None                         # the median under it
    assert "quality 30" in bw.roll_anchor(frames, 30, 40, 0.2, (3.0, 0.0))[1]
    (pose, _o, fit), _w = bw.roll_anchor(frames, None, 40, None, (3.0, 0.0))                   # no gate (mapping on)
    assert pose == (1.15, 0.0, 0.0) and fit is None
    assert bw.roll_anchor([_fr(1.0, 0.9), _fr(1.1, 0.9, False), _fr(1.2, 0.9)], 60, 40, 0.2, (3.0, 0.0))[0] is None
    assert bw.roll_anchor(frames, 60, 40, 0.2, (1.4, 0.0))[0] is None                           # under GLIDE_BEHIND_M
    assert "off her heading" in bw.roll_anchor(frames, 60, 40, 0.2, (3.0, 0.8))[1]             # ~24 deg
    assert bw.roll_anchor(frames, 60, 40, 0.2, (3.0, 0.15))[0] is not None                     # ~5 deg: rolls
    assert "no map" in bw.roll_anchor(frames[:-1] + [_fr(1.15, None)], 60, 40, 0.2, (3.0, 0.0))[1]


# ---- review 25 Nov ----------------------------------------------------------------------------------------------------

class _Watchdog:
    """A velocity session whose action the board drops after more than a second with no command: the next `set` takes
    it up again with a zero and answers True, `last_renew` = `kind` ("gap"; "taken" = B / the robot's screen)."""
    kind = "gap"

    def __init__(self, base, clock):
        self.base, self.clock, self.last, self.last_renew = base, clock, None, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.base.vx = 0.0

    def set(self, vx, w_):
        if self.last is not None and self.clock.t - self.last > 1.0:
            self.last, self.last_renew, self.base.vx = self.clock.t, self.kind, 0.0
            return True
        self.last, self.base.vx = self.clock.t, vx
        return False


def _stalling(monkeypatch, base, clock, w, jump=0.0, kind="gap"):
    """The 8th lidar read is answered after 6 s (`_laser`'s retry): the base drives its last command ~1 s (the board's
    watchdog), then stands -- and the board's pose moves `jump` m meanwhile (a relocalization)."""
    import app.slamware_sdk as sw

    reads = {"n": 0}

    def scan():
        reads["n"] += 1
        if reads["n"] == 8:
            base.move(1.0)
            base.vx = 0.0
            clock.t += 6.0
            base.x += jump
        return base.scan()

    monkeypatch.setattr(w, "scan", scan)
    monkeypatch.setattr(sw, "VelocitySession", lambda sdk, *a, **k: type("S", (_Watchdog,), {"kind": kind})(base, clock))


def test_a_gap_past_the_watchdog_is_driven_on_and_not_read_as_a_person(monkeypatch, capsys):
    base = _Base()
    bw, w, clock = _forward_walker(monkeypatch, base)
    _stalling(monkeypatch, base, clock, w)
    w.step({"forward": 1.0, "speed": 0.15}, 1)
    out = capsys.readouterr().out
    assert "forward 1.00 m: done" in out and "slow read" in out and "taken away" not in out, out
    assert 0.99 <= base.travelled(1.0, 2.0) <= 1.05
    # ... and B / the robot's screen taking the action is still a person's stop
    base = _Base()
    bw, w, clock = _forward_walker(monkeypatch, base)
    _stalling(monkeypatch, base, clock, w, kind="taken")
    with pytest.raises(bw.Stop, match="taken away"):
        w.step({"forward": 1.0, "speed": 0.15}, 1)
    assert base.vx == 0.0


def test_a_long_read_does_not_open_the_pose_jump_guard(monkeypatch):
    """Driven on after a 6 s read, the next pose read's allowance was 0.15 + 0.15 x 6 m: a 0.6 m relocalization in it
    counted as walked. The base cannot have gone further than the watchdog lets it (FORWARD_COAST_S)."""
    base = _Base()
    bw, w, clock = _forward_walker(monkeypatch, base)
    _stalling(monkeypatch, base, clock, w, jump=0.6)
    with pytest.raises(bw.Stop, match="jumped"):
        w.step({"forward": 1.0, "speed": 0.15}, 1)


def test_the_roll_waits_for_the_boards_drop_when_it_ends_by_a_stop(monkeypatch):
    import app.slamware_sdk as sw

    exits = []

    def walker(base):
        bw, w, clock = _forward_walker(monkeypatch, base)

        class Session:
            def __init__(self, sdk, *a, **k):
                self.wait_idle_s, self.last_renew = k.get("wait_idle_s", 3.0), None

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                exits.append(self.wait_idle_s)
                base.vx = 0.0

            def set(self, vx, w_):
                base.vx = vx
                return False

        monkeypatch.setattr(sw, "VelocitySession", Session)
        return bw, w

    corner = {"glide": [[9.0, 9.0]], "after_box": True}
    base = _Base()
    bw, w = walker(base)
    reads = {"n": 0}
    real = base.events

    def events():
        reads["n"] += 1
        return [{"type": "BUMPER_TRIGGERED"}] if reads["n"] == 6 else real()

    base.events = events
    with pytest.raises(bw.Stop, match="board event"):
        w.forward(dict(OUT), 1, roll_into=corner)
    assert exits == [3.0]
    # a normal end that does not roll on (no wheels' reading here): no wait -- the glide's own session takes it up
    bw, w = walker(_Base())
    w.forward(dict(OUT), 1, roll_into=corner)
    assert exits[-1] == 0.0 and w._roll is None


def test_the_lidar_retry_says_how_many_more_reads(monkeypatch):
    import app.slamware_sdk as sw
    from tests.test_board_walk_sdk_retry import _bw, _walker

    bw = _bw()
    frame = {"laser_points": [], "pose": {}}
    w, _m, said, _c = _walker(bw, monkeypatch, [sw.SdkError("no answer to 'getlaserscan' within 3.0 s"), frame])
    assert w._laser() is frame and "up to twice more" in said[0], said
    w, _m, said, _c = _walker(bw, monkeypatch, [sw.SdkError("refused"), frame])
    assert w._laser() is frame and "once more" in said[0] and "twice" not in said[0], said


def test_the_glide_reads_its_pose_after_a_stalled_lidar_frame(box_lobby):
    """Review 25 Nov: a lidar read answered after 6 s near the end of a line -- the base drove its last command ~1 s
    (the watchdog), then stood. Steered by the pose from before the frame she ended 0.37 m from the point."""
    w = _world(box_lobby, start=(-8.92, -4.24, 0.0))
    real, t0, done = w.scan, w.base.t, {"n": 0}

    def scan():
        if not done["n"] and w.base.t - t0 >= 14.5 and abs(w.cmd[0]) > 0.05:
            done["n"] = 1
            w.sleep(1.0)
            w.cmd = (0.0, 0.0)
            w.sleep(5.0)
        return real()

    w.scan = scan
    end, reason, said, _ = fs._drive(w, {"dock": {"pose": list(DOCK)}, "events": True, "patience_s": 6, "min_quality": 40},
                                     [{"glide": [[-9.53, -2.09]], "speed": 0.30, "face": 116.0, "label": "guest 1"}], 240.0)
    assert done["n"] and end == "done", (end, reason)
    assert math.hypot(w.base.x + 9.53, w.base.y + 2.09) < 0.30, (w.base.x, w.base.y, said)


def test_only_the_walk_out_of_the_box_goes_at_its_own_speed():
    box = asyncio.run(event_host.ahead_steps({"forward_m": 1.3, "walk_out_of_box": True}, {}))
    pageant = asyncio.run(event_host.ahead_steps({"forward_m": 1.0, "pageant": True}, {}))
    plain = asyncio.run(event_host.ahead_steps({"forward_m": 1.0}, {}))
    assert box[0]["speed"] == event_host.BOX_FORWARD_SPEED == 0.15   # back from 0.25 on 26 Nov ~00:00 (3/6 walks out slipped)
    assert pageant[0]["speed"] == plain[0]["speed"] == event_host.FORWARD_SPEED == 0.15
    assert fs.debut_steps({"forward_m": 1.3, "walk_out_of_box": True})[0]["speed"] == event_host.BOX_FORWARD_SPEED
