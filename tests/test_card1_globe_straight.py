"""Card 1 straight to Khun Miki at the globe (owner 29-30 Nov 2026).

Owner: "มีการปรับซีนให้เอาลูกโลกเริ่มกัน การ์ด 3 จะไม่มีเดินแล้ว เปลี่ยนเป็นการ์ด 1 เดินออกมา แล้วมาที่ลูกโลกเพื่อเช็คแฮนท์ แล้วกลับไป
จุดการ์ด 2 แล้วระหว่างทางก็ให้หุ่นพูดชื่อทักทายไปเลย" · "ความจิงไม่หมุนก็ตรงได้ยาวๆ หมุนซ้ายแล้วตรงได้เลย" · "หันอีกนิด แล้วก็เข้าไป
อีก" · "รอบนี้โอเค" · "ตรงที่หุ่นยืนก็สามารถเป็นจุดพูดการ์ด 2 ได้นะ". What these hold down:
* app/pole_fix.fit finds the pose the barrier poles say, leaves out a moved pole, refuses too few;
* event_tour.straight_steps: ONE turn to the gate's middle (the poles' heading error added back), straight by the wheels
  with `hold_line` past it, the turn in, the walk in to whoever stands there; never from the box;
* leaving the globe's spot: by the wheels back through the same gate and on to the guests' arc -- no map step;
* board_walk `hold_line` steers a base that veers back onto its own line (without it: omega 0, as ever);
* the event file and the ceremony's order say the owner's new card 1 (no card 3 walk, the globe first).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from app import event_host, event_tour, pole_fix

ROOT = Path(__file__).resolve().parents[1]
POLES = {"R1": (-7.27, -1.29), "L1": (-8.89, 0.08), "L2": (-7.92, 0.82)}
OUT = (-11.43, -6.82)
GATE = (-7.315, 0.27)
BUMP = (-7.85, 0.80)


def _scan(true, poles, extra=()):
    """Lidar returns in the robot frame of `true` (x, y, yaw rad): each pole's near face (a few returns ~2.5 cm before
    its centre), plus `extra` world points."""
    x0, y0, t0 = true
    c, s = math.cos(-t0), math.sin(-t0)
    pts = []
    for wx, wy in list(poles.values()) + list(extra):
        dx, dy = wx - x0, wy - y0
        rx, ry = c * dx - s * dy, s * dx + c * dy
        r = math.hypot(rx, ry)
        for k in (-0.01, 0.0, 0.01):
            # the near face, spread across the pole
            fx, fy = rx * (r - 0.025) / r, ry * (r - 0.025) / r
            pts.append((fx - k * ry / r, fy + k * rx / r))
    return pts


def _real(full: bool = True):
    doc = json.loads((ROOT / "data/events/floor1_event.json").read_text(encoding="utf-8"))
    if full:
        # the whole round (30 Nov 23:24 the file ends card 1 at Khun Miki, `end_at_counter` true -- the round these tests
        # walk is the setting's "false", still reachable: tests/test_card1_end_at_counter.py pins the file's own)
        for sc in doc.get("scenes") or []:
            if isinstance(sc.get("tour"), dict):
                sc["tour"]["end_at_counter"] = False
    out = event_host._normalise(doc, {})
    return out, next(sc for sc in out["scenes"] if sc["id"] == "debut")


def test_the_poles_say_where_she_is_beside_a_board_that_is_off():
    true = (-11.48, -6.82, math.radians(61.3))
    board = (-11.43, -6.82, math.radians(61.7))           # 30 Nov at the box's out point: 5 cm, 0.4 deg off
    got = pole_fix.fit(_scan(true, POLES), POLES, board)
    assert got["why"] is None and sorted(got["seen"]) == ["L1", "L2", "R1"]
    x, y, t = got["pose"]
    assert math.hypot(x - true[0], y - true[1]) < 0.01 and abs(math.degrees(t - true[2])) < 0.2


def test_a_moved_pole_is_left_out_and_one_pole_is_not_a_fix():
    true = (-11.48, -6.82, math.radians(61.3))
    moved = dict(POLES, L1=(-8.60, 0.30))                  # someone moved it 0.36 m: the map still says where it was
    got = pole_fix.fit(_scan(true, moved), POLES, (-11.43, -6.82, math.radians(61.7)))
    assert got["why"] is None and "L1" not in got["seen"] and len(got["seen"]) == 2, got
    x, y, _ = got["pose"]
    assert math.hypot(x - true[0], y - true[1]) < 0.02
    one = {"R1": POLES["R1"]}
    assert pole_fix.fit(_scan(true, one), POLES, (-11.43, -6.82, math.radians(61.7)))["why"] == "too_few"


def test_the_straight_to_khun_miki_is_one_turn_the_wheels_and_the_turn_in():
    doc, _ = _real()
    spot = doc["spots"]["globe_miki"]
    here = (-11.429, -6.819, 61.7)                          # the board
    fix = (-11.479, -6.821, 61.3)                           # the poles: 0.4 deg less
    steps = event_tour.straight_steps(spot, here, fix, event_host.dock_doc(doc))
    want = math.degrees(math.atan2(GATE[1] - fix[1], GATE[0] - fix[0]))
    assert steps[0]["do"] == "turn" and abs(steps[0]["face"] - (want + 0.4)) < 0.11
    fwd = [s for s in steps if "forward" in s]
    assert all(s.get("hold_line") is True for s in fwd)
    # ONE line to the gate and 0.8 m past it (owner 30 Nov "หุ่นเดินช้ามากเหมือนลังเล" / "เดินตรงยาว": no stop on the way,
    # no piece starting on the heading the last ended on), then the walk in -- two forwards in all
    assert len(fwd) == 2 and fwd[0]["speed"] == 0.35
    total = fwd[0]["forward"]
    assert abs(total - (math.hypot(GATE[0] - fix[0], GATE[1] - fix[1]) + 0.8)) < 0.06
    turn_in = [s for s in steps if s.get("do") == "turn"][1]
    assert abs(turn_in["face"] - (steps[0]["face"] - 20.0)) < 0.11  # right 20 deg, toward Khun Miki
    assert fwd[-1].get("meet_m") == 0.45 and fwd[-1]["forward"] <= 1.0
    # the meet on the line only past the gate (review 30 Nov: a photographer crossing at the gate would have had Khun
    # Miki's hand there): from its last 0.8 m on
    assert fwd[0].get("meet_m") == 0.45 and abs(fwd[0]["meet_after_m"] - (total - 0.8)) < 0.02
    assert not any(s.get("to") or s.get("glide") for s in steps)  # no map step: no map gate, no board MoveTo
    # never from the box: a turn in it is its walls
    assert event_tour.straight_steps(spot, (-12.67, -6.51, -16.6), None, {"pose": [-12.668, -6.506, -16.6]}) is None
    # through the whole leg (leg_steps -> straight_steps), as card 1 asks for it
    assert event_tour.leg_steps(spot, here, event_host.dock_doc(doc), fix=fix) == steps


def test_the_straight_is_walked_only_from_on_its_line_and_short_of_its_end():
    """Review 30 Nov: pressed by hand at Khun Miki (at / past the line's end) she turned round and walked in toward the
    bump's pole; from Khun Miki's counter or the entrance the line ignored the bump and the poles; with no pose the
    fixed plan from `from` went 9 m blind. None of those walk now."""
    doc, _ = _real()
    spot, dock = doc["spots"]["globe_miki"], event_host.dock_doc(doc)
    for here in ((-6.91, 0.96, 40.0), (-6.15, 1.61, 40.0), (-6.85, 0.86, 39.0)):      # at the end, past it
        assert event_tour.straight_steps(spot, here, None, dock) is None, here
    for here in ((-8.92, -4.24, 0.0), (-11.0, -1.0, 90.0)):                          # off its line
        assert event_tour.straight_steps(spot, here, None, dock) is None, here
    assert event_tour.leg_steps(spot, None, dock) is None                            # no pose
    assert event_tour.straight_steps(spot, (-9.0, -3.5, 60.0), None, dock)           # held on the line: on from there
    # a walk out of the globe's other spot (card 3's beside_globe, 0.71 m from the line's end) is that spot's own way
    assert event_tour.straight_from(doc["spots"], tuple(event_tour.spot_pose(doc["spots"]["beside_globe"]))) is None


def test_card_1s_leg_after_khun_miki_leaves_by_the_gate_even_beside_card_3s_spot():
    """The robot's run of 30 Nov 00:39: she ended (-6.65, 0.68), 0.34 m from beside_globe -- its `leave_via` (the map's
    glide by the globe) won over the gate. A leg whose walk before it was the straight spot leaves by its gate."""
    doc, debut = _real()
    spots, dock = doc["spots"], event_host.dock_doc(doc)
    walk = next(s for s in event_tour.planned(debut["tour"], spots)["steps"] if s.get("spot") == "greet_1")
    here = (-6.65, 0.68, 41.0)
    steps = event_tour.tour_leg_steps(spots["greet_1"], here, dock, walk, spots=spots, came_from="globe_miki")
    assert steps and not any(s.get("glide") or s.get("to") for s in steps), steps
    assert steps[-1]["face"] == 100.0
    # without the plan's word (a walk by hand from there): beside_globe's own way, as before
    alone = event_tour.leg_steps(spots["greet_1"], here, dock, spots=spots)
    assert any(s.get("glide") for s in alone), alone


def test_the_poles_are_out_of_the_event_file_since_they_were_taken_away():
    """Owner 30 Nov ~02:10 "ตอนนี้เอาเสาออกก็เดินได้เลยนะ": no poles = the board's pose aims (a leg or a bag where a pole
    stood must not be taken for one)."""
    doc, _ = _real()
    assert "poles" not in doc["spots"]["globe_miki"]["straight"]


def test_the_straight_keeps_off_the_floor_bump_and_the_poles():
    doc, _ = _real()
    cfg = doc["spots"]["globe_miki"]["straight"]
    end = event_tour.straight_end(cfg)
    a, b = np.array(OUT), np.array(end)

    def gap(p):
        p = np.array(p)
        t = np.clip(np.dot(p - a, b - a) / np.dot(b - a, b - a), 0, 1)
        return float(np.linalg.norm(a + t * (b - a) - p))

    # her centre: contacts were at 0.35-0.40 m from the bump's point (29 Nov ~23:00); the arms' half-width 0.39
    assert gap(BUMP) >= 0.70
    assert all(gap(p) >= 0.78 for p in POLES.values()) and gap((-6.71, -0.28)) >= 0.78


def test_leaving_khun_miki_is_by_the_wheels_back_through_the_gate_to_the_guests():
    doc, debut = _real()
    spots, dock = doc["spots"], event_host.dock_doc(doc)
    plan = event_tour.planned(debut["tour"], spots)
    walk = next(s for s in plan["steps"] if s["kind"] == "walk" and s["spot"] == "greet_1")
    here = (-6.85, 0.86, 39.0)                              # where round 2 of 30 Nov ended, facing Khun Miki
    steps = event_tour.tour_leg_steps(spots["greet_1"], here, dock, walk, spots=spots)
    assert steps and all(s.get("do") == "turn" or "forward" in s for s in steps), steps
    assert steps[-1] == {"do": "turn", "face": 100.0, "w_spin": 0.3, "label": "หันหาทักแขก 1 (ทางกลับ)"}
    # dead-reckoned along the steps: through the gate's middle within 0.1 m, ends on the guests' spot
    x, y, pts = here[0], here[1], []
    for s in steps:
        if s.get("do") == "turn":
            h = math.radians(s["face"])
        else:
            for k in range(1, 21):
                pts.append((x + s["forward"] * k / 20 * math.cos(h), y + s["forward"] * k / 20 * math.sin(h)))
            x, y = pts[-1]
    assert math.hypot(x + 9.3, y + 1.5) < 0.05
    assert min(math.hypot(px - GATE[0], py - GATE[1]) for px, py in pts) < 0.1
    assert min(math.hypot(px - BUMP[0], py - BUMP[1]) for px, py in pts) >= 0.70
    # from anywhere else: the leg as ever (the arc's own turn on the spot)
    assert event_tour.tour_leg_steps(spots["greet_2"], (-9.3, -1.5, 100.0), dock,
                                     next(s for s in plan["steps"] if s.get("spot") == "greet_2"), spots=spots)[0][
        "look"] is True


def test_the_event_files_card_1_is_the_owners_new_way():
    doc, debut = _real()
    assert debut["wave_at_via"] is False and "via" not in debut["tour"] and debut["wave_face"] == 60
    plan = event_tour.planned(debut["tour"], doc["spots"])
    assert [(s["kind"], s["spot"]) for s in plan["steps"]] == [
        ("walk", "globe_miki"), ("handshake", "globe_miki"), ("walk", "greet_1"), ("handshake", "greet_1"),
        ("walk", "greet_2"), ("handshake", "greet_2"), ("walk", "card2_point")]
    lines = debut["tour"]["lines"]
    assert lines["globe_miki"]["text"].startswith("Hello, Khun Miki! Thank you")
    assert lines["greet_1"]["text"].startswith("Hello, Khun ") and lines["greet_2"]["text"].startswith("Hello, Khun ")
    # the guests on the way back stand off the straight in (the simulator 30 Nov: the 25 Nov arc 0.30 m from it held
    # her 45 s): the spot 0.8 m from it, its guests (0.8 m in front) 1.3 m and more
    a, b = np.array(OUT), np.array(GATE)
    for sid in ("greet_1", "greet_2"):
        x, y, h = event_tour.spot_pose(doc["spots"][sid])
        for p in ((x, y), (x + 0.8 * math.cos(math.radians(h)), y + 0.8 * math.sin(math.radians(h)))):
            d = np.array(p) - a
            u = (b - a) / np.linalg.norm(b - a)
            assert abs(d[0] * u[1] - d[1] * u[0]) >= 0.8, (sid, p)
    # where the robot stood at 00:40 on 30 Nov (owner: "ตรงที่หุ่นยืนก็สามารถเป็นจุดพูดการ์ด 2 ได้นะ")
    assert event_tour.spot_pose(doc["spots"]["card2_point"]) == (-11.43, -6.82, 62.0)
    # the phone's plan of the straight spot (no pose to start from): from its `from` point
    assert event_host.spot_steps(doc["spots"]["globe_miki"])[0] == {"do": "undock"}
    # ... and the file's own since 30 Nov 23:24 (`end_at_counter`): Khun Miki's hand, then card 2 -- the guests by joystick
    own, own_debut = _real(full=False)
    plan = event_tour.planned(own_debut["tour"], own["spots"])
    assert [(s["kind"], s["spot"]) for s in plan["steps"]] == [("walk", "globe_miki"), ("handshake", "globe_miki")]


def test_the_ceremony_starts_with_the_globe_and_has_no_card_3_walk():
    order = json.loads((ROOT / "data/ceremony/floor1_ceremony.json").read_text(encoding="utf-8"))["order"]
    assert [s.get("do") for s in order[0]["steps"]] == ["manual", "globe", "opening", "follow"]
    assert not any(s.get("do") == "walk" and s.get("spot") == "beside_globe" for sc in order for s in sc["steps"])
    assert [s.get("do") for s in order[-1]["steps"]] == ["cue", "handoff"]


# ---- board_walk `hold_line` ------------------------------------------------------------------------------------------

class _Veer:
    """A base that veers left by `veer` rad per metre driven (29 Nov: ~4.5 deg over the straight), turned by omega."""

    def __init__(self, veer=0.03):
        self.x, self.y, self.h = 0.0, 0.0, 0.0
        self.vx = self.w = 0.0
        self.veer = veer
        self.clock = None
        self.omegas: list[float] = []

    def pose(self):
        return (self.x, self.y, self.h)

    def events(self):
        return []

    def quality(self):
        return 60

    def current(self):
        return None

    def power(self):
        return {"dockingStatus": "not_on_dock"}

    def move(self, dt):
        self.h += self.veer * self.vx * dt + self.w * dt
        self.x += self.vx * dt * math.cos(self.h)
        self.y += self.vx * dt * math.sin(self.h)

    def scan(self):
        return np.zeros((0, 2))


def _veer_walk(monkeypatch, hold, *, start_deg=0.0, veer=0.03, odometry=True, forward=3.0, **extra):
    from tests.test_board_walk import _walk
    from tests.test_debut_forward import _Clock

    bw = _walk()
    base = _Veer(veer)
    base.h = math.radians(start_deg)
    clock = _Clock(on_sleep=base.move)
    base.clock = clock
    monkeypatch.setattr(bw, "time", clock)
    import app.slamware_sdk as sw

    class Session:
        def __init__(self, sdk, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            base.vx = base.w = 0.0

        def set(self, vx, w_):
            base.vx, base.w = vx, w_
            base.omegas.append(w_)
            return False

    monkeypatch.setattr(sw, "VelocitySession", Session)
    w = bw.Walker(base, {"dock": {"pose": [5, 5, 0]}}, False, False)
    w.sdk = object()
    monkeypatch.setattr(w, "scan", base.scan)
    monkeypatch.setattr(w, "odo", (lambda: base.pose()) if odometry else (lambda: None))
    step = {"forward": forward, "speed": 0.25, **extra}
    if hold:
        step["hold_line"] = True
    w.step(step, 1)
    return bw, base


def test_hold_line_brings_a_veering_base_back_onto_its_line(monkeypatch):
    _, base = _veer_walk(monkeypatch, hold=True)
    assert abs(base.y) < 0.03 and abs(math.degrees(base.h)) < 2.0, (base.y, math.degrees(base.h))
    assert min(base.omegas) < 0.0                         # it veers left: steered right


def test_without_hold_line_the_forward_sends_no_turn_and_drifts(monkeypatch):
    _, base = _veer_walk(monkeypatch, hold=False)
    assert all(w_ == 0.0 for w_ in base.omegas)
    assert base.y > 0.08                                  # the drift the poles measured on the robot


def test_held_in_the_gate_on_the_box_side_a_retried_leg_does_not_turn_back_to_khun_miki():
    """Review 30 Nov ~02:30 (chat aa): backing out of Khun Miki's spot, held in the gate (within the 1.8 m `came_from`
    radius but on the BOX side of `through`), the leg tried again must not face `through` -- behind her now -- and drive
    past it toward Khun Miki. There the leg is planned as any other; past the gate's globe side, the gate as before."""
    doc, debut = _real()
    spots, dock = doc["spots"], event_host.dock_doc(doc)
    cfg = spots["globe_miki"]["straight"]
    a, b = np.array(cfg["from"], dtype=float), np.array(cfg["through"], dtype=float)
    u = (b - a) / np.linalg.norm(b - a)
    walk = next(s for s in event_tour.planned(debut["tour"], spots)["steps"] if s.get("spot") == "greet_1")
    back = math.degrees(math.atan2(-u[1], -u[0]))        # facing the box, as when backing out by the gate
    held = tuple(b - 0.6 * u) + (back,)                  # 0.6 m past the gate on the box side
    end = event_tour.straight_end(cfg)
    assert math.hypot(held[0] - end[0], held[1] - end[1]) <= 1.5 * event_tour.STRAIGHT_LEAVE_M     # in the old radius
    assert not event_tour.beyond_gate(cfg, held)
    steps = event_tour.tour_leg_steps(spots["greet_1"], held, dock, walk, spots=spots, came_from="globe_miki")
    assert steps, steps
    # no straight forward toward the globe: every `forward` of a gate way out would set off facing `through`
    toward = [s for s in steps if s.get("do") == "turn" and s.get("face") is not None
              and abs(((s["face"] - math.degrees(math.atan2(u[1], u[0]))) + 180.0) % 360.0 - 180.0) < 30.0]
    assert not (toward and any("forward" in s for s in steps)), steps
    # at the line's end (the globe side): the gate's way out, as test_card_1s_leg_after_khun_miki_... says
    assert event_tour.beyond_gate(cfg, (end[0], end[1], 40.0))
    assert event_tour.beyond_gate(cfg, tuple(b - 0.2 * u) + (back,))        # in the gate's middle, within the slack


# ---- the plan's line, not the turn's leftover (30 Nov evening, the second show onto the floor bump) -------------------

@pytest.mark.parametrize("odometry", [True, False])
def test_a_line_deg_is_the_line_held_from_where_she_sets_out_not_her_heading(monkeypatch, odometry):
    """The turn before the straight stops within 2 deg (board_walk's turn step); holding her own heading 2 deg off is
    0.21 m aside 6 m on -- at the bump 8 m on, the contacts' distance. `line_deg`: she steers onto the plan's line from
    her start point (by the wheels' odometry or the board's pose, both)."""
    _, base = _veer_walk(monkeypatch, True, start_deg=2.0, odometry=odometry, forward=6.0, line_deg=0.0)
    assert abs(base.y) < 0.05 and abs(math.degrees(base.h)) < 1.0, (base.y, math.degrees(base.h))
    assert min(base.omegas) < 0.0                         # steered right, onto the line
    _, own = _veer_walk(monkeypatch, True, start_deg=2.0, odometry=odometry, forward=6.0)
    assert own.y > 0.15, own.y                           # her own heading's line, as before


def test_a_line_deg_far_off_her_heading_is_not_taken(monkeypatch):
    bw, base = _veer_walk(monkeypatch, True, start_deg=8.0, forward=3.0, line_deg=0.0)
    assert bw.FORWARD_LINE_DEG_MAX == 5.0
    assert base.y > 0.3 and abs(math.degrees(base.h) - 8.0) < 2.0, (base.y, math.degrees(base.h))   # her own, held


def test_the_straight_holds_the_plans_bearing_on_its_line():
    doc, _ = _real()
    spot = doc["spots"]["globe_miki"]
    here = (-11.591, -6.824, 59.9)                        # the second show at the box's mouth (the board)
    steps = event_tour.straight_steps(spot, here, None, event_host.dock_doc(doc))
    want = math.degrees(math.atan2(GATE[1] - here[1], GATE[0] - here[0]))
    assert abs(steps[0]["face"] - want) < 0.06
    fwd = [s for s in steps if "forward" in s]
    assert fwd[0]["line_deg"] == steps[0]["face"]          # the line the turn aimed, whatever the turn left
    assert "line_deg" not in fwd[-1]                      # the walk in after the turn in: her own heading, as before
