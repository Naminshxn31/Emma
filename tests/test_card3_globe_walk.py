"""Card 3's walk to the globe (scene 10, `beside_globe`).

History: 25 Nov ~21:45 (owner: "เรื่องการเดินไปลูกโลกสามารถเดินตรงแบบไม่ต้องหมุนตัวได้เลย") one glide by the point west of the
cabinet; 26 Nov ~00:40, measured on the robot with the owner: the globe's point is (-6.52, 0.37) (the old (-6.32, 0.33)
was held 0.21 m short by the globe itself, "ตรงนี้ได้"), and there she turns OUT to the lobby, -178 deg ("แล้วหันออก", "ตรงนี้
มาร์กไว้เลย"); 26 Nov ~01:30 (the coordinator, from the simulator): card 1's two guests may still stand where she shook
their hands -- guest 1's place (-8.21, -0.95) is ON the line from Khun Miki's spot to the point west of the cabinet, and
the walk stopped 45 s in front of it (3/3). Since then the way goes round them, west then north of their places, and
threads the gap between the cabinet's corner and the floor bump at y ~ 0 (the gap between guest 1 and the cabinet,
0.54 m, and between the two guests, 0.89 m, are narrower than she is; east of the cabinet is the counter's furniture).
26 Nov ~05:30 the owner: card 1's guests are gone by card 3 ("ไม่ยืนแล้ว ต่อให้ยืนก็เดี๋ยวมีคนไปทำทางให้") -- back by the
corner west of the cabinet, 41 s to the globe in the simulator instead of 59. Someone on that way (guest 1's place lies
on it) = she waits, held, and tries once more; the staff clear the way.

Leaving the globe's spot (home, the roam, any spot) goes back out the same way first (`leave_via`, event_tour.leave_step):
the board's own MoveTo home from there gave up in the simulator; out by the corner she docks.

At the globe the turn out is our own `turn` step (the robot's measured rate there), halved the same way round --
counter-clockwise, as the robot's own turn there went (event_tour.watched_turns follows the glide's end since 26 Nov).
Walked in the simulated lobby (scripts/floor_sim.py): a gate before the robot, not a measurement of it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from app import event_host, event_tour
from tests.test_floor_sim import fs, today  # noqa: F401 -- `today` is a fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
#: read through this name (a mutation run points it at a copy)
EVENT = ROOT / "data" / "events" / "floor1_event.json"
#: the cabinet's stand-in (scripts/floor_sim.py, under SEEN_EMPTY): x0, x1, y0, y1
CABINET = (-7.67, -6.72, -1.97, -0.67)
#: the floor bump by the balloons (the event file's lobby_floor_bump) and the distance its centre line keeps
BUMP, BUMP_KEEP = (-7.85, 0.80), 0.75
#: where the globe's point and heading are, measured on the robot 26 Nov
GLOBE = (-6.52, 0.37, -178.0)
#: Khun Miki's spot at the counter (beside_host): where card 3's meet leaves her
HOST = (-8.92, -4.24, 0.0)
#: card 1's two guests (owner 26 Nov: "แขกคนที่ 3 ไม่ต้องจับแล้ว"), where the simulator puts them: in front of the arc's
#: middle spot along each heading (floor_sim TOUR_FRONT_TO_GUEST_M)
_BACK = fs.FOOT_L / 2 + fs.TOUR_FRONT_TO_GUEST_M + fs.PERSON_R
GUESTS = [(-8.88 + _BACK * math.cos(math.radians(h)), -1.91 + _BACK * math.sin(math.radians(h))) for h in (55.0, 100.0)]
#: a line keeps this from a guest's centre: the glide's strip (board_walk GLIDE_HALF_WIDTH 0.42) and the person (0.22)
GUEST_KEEP = 0.42 + fs.PERSON_R


def _spots() -> dict:
    return event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {})["spots"]


def _bearing(a, b) -> float:
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _crosses_box(a, b, box, n: int = 400) -> bool:
    x0, x1, y0, y1 = box
    return any(x0 <= a[0] + (b[0] - a[0]) * k / n <= x1 and y0 <= a[1] + (b[1] - a[1]) * k / n <= y1 for k in range(n + 1))


def _to_segment(p, a, b) -> float:
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


#: the corner west of the cabinet card 3 goes by (owner 26 Nov ~05:30)
CORNER = (-8.1, -0.25)


def test_card3_goes_by_the_corner_west_of_the_cabinet_and_turns_out_at_the_globe():
    spots = _spots()
    globe = spots["beside_globe"]
    (st,) = globe["steps"]
    assert st["glide"] == [list(CORNER), list(GLOBE[:2])], st["glide"]
    # 28 Nov: the turn out is the glide's own last turn, at the watched rate (Khun Miki behind her)
    assert st["face"] == GLOBE[2] and st["face_w_spin"] == event_tour.TURN_W_SPIN
    assert st["settle"] is False and st["speed"] > 0
    assert globe["pose"] == list(GLOBE) and event_tour.spot_pose(globe) == GLOBE
    lines = list(zip([HOST[:2]] + st["glide"][:-1], st["glide"]))
    for a, b in lines:
        assert not _crosses_box(a, b, CABINET), (a, b)
        assert _to_segment(BUMP, a, b) >= BUMP_KEEP, (a, b, _to_segment(BUMP, a, b))
    # why not straight, from Khun Miki: through the cabinet
    assert _crosses_box(HOST[:2], GLOBE[:2], CABINET)


def test_card3_from_khun_miki_turns_out_once_never_in_halves():
    """Rehearsal 28 Nov 01:27:56-01:28:11 (owner: "ลูกโลกเลยที่หมุนไปมาช้า ... ทำยังไงก็ได้ให้ระบบเดินได้ดีที่สุด ไม่กระตุก"): the
    turn out was two `turn` steps of ~80 deg (event_tour._turns, TURN_SPLIT_DEG) with ~2 s standing between them. Now
    it is the glide's own last turn: no turn step in the walk at all, one turn of ~160 deg counter-clockwise -- the
    shorter way from the line's heading, the robot's measured way -- well short of the ~180 where noise could flip it."""
    spots = _spots()
    for here in (HOST, tuple(spots["screen_end"]["pose"])):        # (the meet taken out: from card 1's end, the same)
        steps = event_tour.leg_steps(spots["beside_globe"], here, None, spots=spots)
        assert [s.get("do") for s in steps] == ["undock", None], steps
        glide = steps[-1]
        assert glide["glide"][-1] == list(GLOBE[:2]) and glide["face"] == GLOBE[2], glide
        turn = _wrap(GLOBE[2] - _bearing(CORNER, GLOBE[:2]))
        assert 150.0 < turn < 170.0, turn
        assert event_tour.rear_turns(steps, here) == []
    on = event_host.after_invitation_steps(event_tour.leg_steps(spots["beside_globe"], HOST, None, spots=spots))
    assert on[-1]["w_spin"] == on[-1]["face_w_spin"] == event_tour.TURN_W_SPIN, on[-1]


def test_the_turn_out_at_the_globe_is_one_motion_that_never_stops_partway(today):  # noqa: F811
    """The same walk on in the simulated lobby (board_walk's real Walker): from the globe's point to the lobby she turns
    once -- never standing still between the line's heading and -178 -- at the watched rate."""
    spots = _spots()
    steps = event_host.after_invitation_steps(event_tour.leg_steps(spots["beside_globe"], HOST, None, spots=spots))
    w, how, reason, said = _walk(today, steps, HOST)
    assert how == "done", (reason, said)
    _at_the_globe_facing_out(w)
    t = w.trace
    # the turn at the point: from the last moment she was moving along (> 2 cm/tick) to the end
    moved = max(k for k, (a, b) in enumerate(zip(t, t[1:])) if math.hypot(b[1] - a[1], b[2] - a[2]) > 0.02)
    turn = t[moved + 1:]
    yaws = [math.degrees(r[3]) for r in turn]
    total = sum(_wrap(b - a) for a, b in zip(yaws, yaws[1:]))
    assert total > 140.0, total                                   # counter-clockwise, the whole ~160 deg here
    # where it turns at all: no stand in the middle of it (the halves stood 0.8 s here, seeds 2-6, ~2 s on the robot;
    # the one turn 0.0)
    rows = list(zip(turn, turn[1:]))
    turning = [k for k, (a, b) in enumerate(rows) if abs(_wrap(math.degrees(b[3] - a[3]))) > 0.05]
    stood = 0.0
    for a, b in rows[turning[0]:turning[-1] + 1]:
        if abs(_wrap(math.degrees(b[3] - a[3]))) <= 0.05:
            stood += b[0] - a[0]
            assert stood <= 0.3, ("stood %.2f s in the middle of the turn" % stood, said)
        else:
            stood = 0.0


def test_walks_from_the_globe_go_back_out_its_way_first():
    spots = _spots()
    out = spots["beside_globe"]["leave_via"]
    assert out == list(reversed(spots["beside_globe"]["steps"][0]["glide"][:-1])), out
    for target in ("dock", "entrance", "beside_host", "lobby_west"):
        steps = event_tour.leg_steps(spots[target], GLOBE, None, spots=spots)
        assert steps[0]["glide"] == out and steps[0]["speed"] > 0, (target, steps[0])
    # only from where she stands at it, and never to itself
    assert "glide" not in event_tour.leg_steps(spots["dock"], (-9.0, -5.2, 90.0), None, spots=spots)[0]
    assert not [s for s in event_tour.leg_steps(spots["beside_globe"], GLOBE, None, spots=spots) if s.get("glide") == out]
    # without the event file's spots (card 1's own legs): as before
    assert "glide" not in event_tour.leg_steps(spots["dock"], GLOBE, None)[0]


def _walk(today, steps, start, people=(), seed=4, max_s=240.0):  # noqa: F811
    w = fs.FloorWorld(today, (start[0], start[1], math.radians(start[2])), seed=seed,
                      people=[{"at": p, "from_s": 0.0, "to_s": 1e9} for p in people])
    w.sleep(2.0)
    w.trace = []
    end, reason, said, _events = fs._drive(w, fs.route_doc(today, event=True), steps, max_s)
    return w, end, reason, said


def _standing_turn_before(w, metres: float) -> float:
    """Degrees she turned standing (under 4 mm a tick) before she was `metres` from where she started."""
    t = w.trace
    x0, y0 = t[0][1], t[0][2]
    turned = 0.0
    for (_t1, x1, y1, a1), (_t2, x2, y2, a2) in zip(t, t[1:]):
        if math.hypot(x2 - x0, y2 - y0) > metres:
            break
        if math.hypot(x2 - x1, y2 - y1) < 0.004:
            turned += abs(_wrap(math.degrees(a2 - a1)))
    return turned


def _cabinet_gap(w) -> float:
    import numpy as np

    xs = [CABINET[0] + 0.02 * k for k in range(int((CABINET[1] - CABINET[0]) / 0.02) + 1)]
    ys = [CABINET[2] + 0.02 * k for k in range(int((CABINET[3] - CABINET[2]) / 0.02) + 1)]
    box = np.array([(a, b) for a in xs for b in ys])
    return min(fs.box_gap(box, (tx, ty, ta), (-0.30, 0.30, -0.39, 0.39)) for _t, tx, ty, ta in w.trace[::2])


def _bump_gap(w) -> float:
    return min(math.hypot(tx - BUMP[0], ty - BUMP[1]) for _t, tx, ty, _ta in w.trace)


def _at_the_globe_facing_out(w) -> None:
    x, y, deg = w.base.x, w.base.y, math.degrees(w.base.yaw)
    # the simulated globe holds her a little short of the point (something ahead): within the glide's own "there"
    assert math.hypot(x - GLOBE[0], y - GLOBE[1]) < 0.35, (x, y)
    assert abs(_wrap(deg - GLOBE[2])) < 10.0, deg


def test_card3_from_khun_miki_reaches_the_globe(today):  # noqa: F811
    spots = _spots()
    steps = event_tour.leg_steps(spots["beside_globe"], HOST, None, spots=spots)
    w, how, reason, said = _walk(today, steps, HOST)
    assert how == "done", (reason, said)
    _at_the_globe_facing_out(w)
    assert _cabinet_gap(w) > 0.10, _cabinet_gap(w)
    assert _bump_gap(w) >= BUMP_KEEP, _bump_gap(w)
    assert w.min_arm_gap > 0.15, w.min_arm_gap


def test_card3_with_someone_on_the_corner_waits_and_does_not_walk_into_them(today):  # noqa: F811
    """What the owner's "เดี๋ยวมีคนไปทำทางให้" leans on: card 1's guests still standing (guest 1's place is on the way) --
    she is held in front of them, she does not touch them; the staff clear the way (or press "บังคับเอง")."""
    spots = _spots()
    steps = event_tour.leg_steps(spots["beside_globe"], HOST, None, spots=spots)
    w, how, reason, said = _walk(today, steps, HOST, GUESTS, max_s=240.0)
    assert w.min_person_gap > 0.10, (w.min_person_gap, how, reason)
    assert w.min_arm_gap > 0.0, w.min_arm_gap


def test_the_corner_crosses_card_1s_first_guests_place():
    """Accepted by the owner (26 Nov ~05:30, "ไม่ยืนแล้ว ต่อให้ยืนก็เดี๋ยวมีคนไปทำทางให้"): her strip ahead meets guest 1's
    place -- the way round them (01:30) cost 18 s for people who are not there."""
    assert _to_segment(GUESTS[0], HOST[:2], CORNER) < GUEST_KEEP - fs.PERSON_R


def test_home_from_the_globe_docks(today):  # noqa: F811
    spots = _spots()
    dock = event_host.dock_doc(event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {}))
    steps = event_tour.leg_steps(spots["dock"], GLOBE, dock, spots=spots)
    assert steps[0]["glide"] == spots["beside_globe"]["leave_via"] == [list(CORNER)]
    w, how, reason, said = _walk(today, steps, GLOBE, max_s=300.0)
    assert how == "done", (reason, said)
    assert w.power().get("dockingStatus") == "on_dock", said[-3:]


def test_card3s_meet_walks_in_to_khun_miki_head_on(today):  # noqa: F811
    """Part 1 of card 3 (tests/test_card3_meet.py): from card 1's end spot, card 1's counter leg -- a metre back from the
    table first, then straight in, glided -- in the simulated lobby."""
    spots = _spots()
    end = tuple(spots["screen_end"]["pose"])
    meet = event_host.meet_of(spots["beside_globe"], spots)
    w, how, reason, said = _walk(today, event_host.meet_leg(spots["beside_host"], end, None, meet), end)
    assert how == "done", (reason, said)
    assert math.hypot(w.base.x - HOST[0], w.base.y - HOST[1]) < 0.10, (w.base.x, w.base.y)
    assert abs(_wrap(math.degrees(w.base.yaw) - HOST[2])) < 6.0
    assert w.min_arm_gap > 0.15, w.min_arm_gap


def test_a_glide_marked_steer_in_steers_into_a_line_close_to_her_heading(today):  # noqa: F811
    """board_walk's `steer_in` (25 Nov): a first line up to 25 deg off her heading is steered into moving, not turned to
    standing -- and a glide that does not ask turns to it standing, as every other glide. (Card 3's own first line lies
    further off, ~78 deg from Khun Miki's spot: the feature is checked here on the 25 Nov line, 23 deg off.)"""
    end = (-10.9, -7.18, 45.0)
    line = {"glide": [[-8.1, -0.25]], "steer_in": True, "speed": 0.5, "settle": False, "label": "x"}
    w, how, reason, said = _walk(today, [line], end)
    assert how == "done", (reason, said)
    assert _standing_turn_before(w, 0.3) < 3.0, _standing_turn_before(w, 0.3)
    plain = dict(line)
    plain.pop("steer_in")
    w, how, reason, said = _walk(today, [plain], end)
    assert how == "done", (reason, said)
    assert _standing_turn_before(w, 0.3) > 15.0, _standing_turn_before(w, 0.3)


def test_the_servers_walks_from_the_globe_leave_by_its_way(monkeypatch):
    """event_host.walk_steps (every walk the server starts to a spot: home, the roam, the cards' walks) hands the event
    file's spots to the leg builder: from the globe's spot, out by its `leave_via` first."""
    import asyncio

    doc = event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {})

    async def where():
        return GLOBE

    monkeypatch.setattr(event_tour, "_where", where)
    monkeypatch.setattr(event_host, "dock_doc", lambda d: None)
    steps = asyncio.run(event_host.walk_steps(doc["spots"]["dock"], doc))
    assert steps[0]["glide"] == doc["spots"]["beside_globe"]["leave_via"] and steps[-1] == {"do": "dock"}, steps


# ---- card 3 pressed again while she stands at the globe (review 26 Nov) -----------------------------------------------
# event_host.meet_leg used to plan without the event file's spots: from the globe, ONE glide at 0.6 m/s to Khun Miki's
# head-on point, its centre line through the cabinet's box next to card 1's guests' places -- where the lidar may not see
# it. The meet now leaves by the globe's `leave_via`, as every other walk from there (walk_steps).

def test_the_meet_from_the_globe_leaves_by_its_way_not_through_the_cabinet():
    spots = _spots()
    meet = event_host.meet_of(spots["beside_globe"], spots)
    for here in (GLOBE, (-6.59, 0.33, -163.0)):
        steps = event_host.meet_leg(spots["beside_host"], here, None, meet, spots=spots)
        glides = [s for s in steps if s.get("glide")]
        assert glides[0]["glide"] == spots["beside_globe"]["leave_via"], steps
        pts = [tuple(here[:2])] + [tuple(p) for s in glides for p in s["glide"]]
        for a, b in zip(pts, pts[1:]):
            assert not _crosses_box(a, b, CABINET), (here, a, b)
        # and still card 1's way in to Khun Miki: the head-on point, then straight in facing the table
        assert glides[-1]["glide"] == [[-9.92, -4.24], [-8.92, -4.24]] and glides[-1]["face"] == 0.0, glides[-1]
    # what it was without the event file's spots: from the globe straight through the cabinet
    bare = next(s for s in event_host.meet_leg(spots["beside_host"], GLOBE, None, meet) if s.get("glide"))
    assert _crosses_box(GLOBE[:2], tuple(bare["glide"][0]), CABINET), bare


def test_the_meet_from_the_globe_walks_out_its_way_to_khun_miki(today):  # noqa: F811
    spots = _spots()
    meet = event_host.meet_of(spots["beside_globe"], spots)
    steps = event_host.meet_leg(spots["beside_host"], GLOBE, None, meet, spots=spots)
    w, how, reason, said = _walk(today, steps, GLOBE, max_s=300.0)
    assert how == "done", (reason, said)
    # 0.12-0.14 m past the point toward the table, seeds 2-7: the simulated board's pose north of the guests is ~0.15 m
    # off (Q59-61), the glides' settle goes on from it there and at Khun Miki's spot (said: "puts her 0.17 m from the
    # wheels -- on from it"); the same leg from card 1's end spot arrives within 1 cm. The arms keep > 0.15 m all the same.
    assert math.hypot(w.base.x - HOST[0], w.base.y - HOST[1]) < 0.20, (w.base.x, w.base.y)
    assert abs(_wrap(math.degrees(w.base.yaw) - HOST[2])) < 6.0
    assert _cabinet_gap(w) > 0.10, _cabinet_gap(w)
    assert w.min_arm_gap > 0.15, w.min_arm_gap
