"""scripts/floor_sim.py `ceremony` (26 Nov 2026, owner: prove the walks in the simulator so that on the day everything
runs by itself): the ceremony's walking rehearsed in ONE simulated lobby -- card 1 (out of the box rolling into the
corner glide, Khun Miki, the guests, the end spot), card 3 (the meet at Khun Miki, the globe) and home -- per leg against
its budget.

What these hold down:
* the rehearsal walks what the SERVER sends: card 1 pressed through the real ceremony order (event_tour._ceremony_run,
  `stage` of tests/test_ceremony_opening.py), card 3 through event_host.go_spot and home through event_host.go_home --
  every route they hand to event_walk.start is the simulator's leg, built from the same pose, step for step, and the dock
  they walk to is the simulator's (a peer found the old card-1 sequence of floor_sim built the walk out + corner and the
  counter leg differently from the server: tour_sequences predates `wave_at_via` and the one walker);
* the rehearsal itself (needs today's night under .tmp/ -- 29 Nov's since the dock moved to the SW box: skipped, saying
  what is unchecked, without it): every leg
  arrives, nothing is touched, the seconds are reported against the budgets, an over-budget leg is a WARN and not a
  failure, a leg that does not arrive is a failure (exit 1);
* the card-1 guests standing through card 3 and home are in the world only when asked, and only from card 3 on.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from app import event_host, event_tour, event_walk, robot_body
from app.config import settings
from tests.test_ceremony_opening import LINE, STARTED, _run, stage  # noqa: F401 -- `stage` is a fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
#: read through these names (a mutation run points them at copies). 30 Nov: the event file and the ceremony order as they
#: stood on 29 Nov (card 1 by the corner to Khun Miki at the counter, card 3's meet and globe) -- the rehearsal's
#: mechanisms these tests pin are still the code's; the owner's new card 1 (straight to Khun Miki at the globe, no card 3)
#: is tests/test_card1_globe_straight.py's
REAL = ROOT / "tests" / "data" / "floor1_event_1129.json"
REAL_ORDER = ROOT / "tests" / "data" / "floor1_ceremony_1129.json"


@pytest.fixture(autouse=True)
def _files_of_29_nov(monkeypatch):
    """scripts/floor_sim.py reads the event file and the ceremony order of 29 Nov here (REAL, REAL_ORDER)."""
    monkeypatch.setattr(fs, "EVENT_FILE", REAL)
    monkeypatch.setattr(fs, "CEREMONY_FILE", REAL_ORDER)
#: The robot's spots file as pulled 26 Nov 01:02 (scratchpad robot_spots_now.json): the arrivals and the dock re-learnt
#: at 00:57 -- no position of a spot (every spot is the event file's).
SPOTS_NOW = {"spots": {"beside_host": {"arrivals": 18}, "guest_1": {"arrivals": 14}, "guest_2": {"arrivals": 14},
                       "screen_end": {"arrivals": 12}, "beside_globe": {"arrivals": 8}},
             "dock": {"pose": [-6.856, -6.788, 173.9], "recorded_at": "2026-11-26 00:57",
                      "by": "lidar find on the dock, fit 0.87"}}
#: The walk out as board_walk walks it for the real file's forward_m (1.3 m): its line before a wheel turns, all of it.
OUT_13 = (STARTED + LINE(0.0, end=False) + "import time; time.sleep(0.1); " + LINE(1.3)
          + "print('[ 0.1] step 2 done', flush=True)")


def _starts() -> dict[str, tuple]:
    """Where each leg of the ceremony sets out from with nobody in the way: the box (the dock re-learnt), the corner
    facing the guests, then each spot's own pose -- from the event file, not typed here."""
    doc = event_host._normalise(json.loads(REAL.read_text(encoding="utf-8")), SPOTS_NOW)
    spots = doc["spots"]
    debut = next(s for s in doc["scenes"] if s.get("walk_out_of_box") and s.get("tour"))
    # the box = the dock the server walks by (event_host.dock_doc): SPOTS_NOW's re-learn is the east box of 26 Nov, 5.8 m
    # from floor1.json's dock of 29 Nov -- since the walking review of 29 Nov a re-learn that far is left out (RELEARNT_MAX_M)
    # and the file's pose is the dock; a re-learn near the file's is that pose, as before
    box = tuple(event_host.dock_doc(doc)["pose"])
    # the corner as the walk out leaves her there: squared onto her line out of the box when it lies that near it
    # (event_tour.corner_onto_line, CORNER_ONTO_LINE_M 0.20 since 26 Nov ~03:00) -- today's 0.17 m aside is moved now
    cx, cy = event_tour.corner_onto_line(debut["tour"]["via"][0], box)[:2]
    return {"box": box, "corner": (cx, cy, float(debut["wave_face"])),
            "host": event_tour.spot_pose(spots["beside_host"]), "guest_1": event_tour.spot_pose(spots["guest_1"]),
            "guest_2": event_tour.spot_pose(spots["guest_2"]), "end": event_tour.spot_pose(spots["screen_end"]),
            "globe": event_tour.spot_pose(spots["beside_globe"])}


@pytest.fixture
def real_stage(stage, monkeypatch):  # noqa: F811
    """`stage` (the ceremony order, the screen, the arm and the walkers faked) on the REAL event file and the robot's
    spots file of 26 Nov: `_where` answers where each leg sets out from (`_starts`), by the number of walks so far."""
    Path(settings.event_file).write_text(REAL.read_text(encoding="utf-8"), encoding="utf-8")
    event_host.spots_path().write_text(json.dumps(SPOTS_NOW), encoding="utf-8")
    event_host.reset()
    at = _starts()
    order = [at["box"], at["corner"], at["host"], at["guest_1"], at["guest_2"], at["end"]]

    async def where():
        n = len([e for e in stage["log"] if e[0] == "walk"])
        return order[min(n, len(order) - 1)]

    monkeypatch.setattr(event_tour, "_where", where)
    stage["walkers"][1] = OUT_13
    stage["starts"] = order
    return stage


def server_card1(box) -> list[list[dict]]:
    """Card 1 pressed through the ceremony order: every route the server handed to board_walk, in order."""
    _run(box, timeout=30.0)
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    return [list(r) for r in box["routes"]]


class _Run:
    def __init__(self, spot: str, rid: str):
        self.id, self.spot, self.state, self.reason = rid, spot, "walking", None

    def view(self) -> dict:
        return {"id": self.id, "spot": self.spot, "state": self.state, "reason_th": None}


@pytest.fixture
def card3(tmp_path, monkeypatch):
    """Card 3 (event_host.go_spot of the ceremony's walk step) and home (event_host.go_home) on the REAL event file and
    the robot's spots file of 26 Nov, the real dock (floor1.json + the re-learnt pose): every walk recorded with its
    steps and dock, each arrives a tick later; `_where` answers where each walk sets out from; the meet's gesture is
    answered by a fake app (its hold cut to 0.05 s in the test's copy -- not part of any step)."""
    from app import event_roam, face_mirror, turnlog

    raw = json.loads(REAL.read_text(encoding="utf-8"))
    raw["spots"]["beside_globe"]["meet"]["hold_s"] = 0.05
    target = tmp_path / "floor1_event.json"
    target.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(settings, "event_file", str(target))
    event_host.spots_path().write_text(json.dumps(SPOTS_NOW), encoding="utf-8")
    monkeypatch.setattr(event_walk, "RUN_DIR", tmp_path / ".run")       # no way back along a line from this machine
    event_host.reset()
    at = _starts()
    order = [at["end"], at["host"], at["globe"]]
    sent: list[tuple] = []

    async def nothing(*a, **k):
        return None

    async def start(spot_id, name, steps, *, dock=None, on_end=None, stops_seen=None, beat=True, **k):
        sent.append((spot_id, [dict(s) for s in steps or []], dock))
        run = _Run(spot_id, "run-%d" % len(sent))
        event_walk.STATE["run"] = run

        async def go():
            await asyncio.sleep(0.05)
            run.state = "arrived"
        asyncio.get_running_loop().create_task(go())
        return {"ok": True, "run": run.view()}

    async def where():
        return order[min(len(sent), len(order) - 1)]

    async def gesture(action, **k):
        async def rows():
            await asyncio.sleep(0.02)
            robot_body.STATE.update(last_action=action, state="started", reason=None, at=time.time())
            await asyncio.sleep(0.05)
            robot_body.STATE.update(last_action=action, state="done", reason=None, at=time.time())
        asyncio.get_running_loop().create_task(rows())
        return {"ok": True}

    async def walk_line(spot_id, rec, seen):
        return None

    monkeypatch.setattr(event_host, "_gesture", gesture)
    monkeypatch.setattr(event_host, "_robot_settling", lambda: False)
    monkeypatch.setattr(event_host, "_walk_line", walk_line)
    monkeypatch.setattr(event_host, "MEET_TICK_S", 0.01)
    monkeypatch.setattr(event_host.event_pageant, "end", nothing)
    monkeypatch.setattr(event_roam, "stop", nothing)
    monkeypatch.setattr(event_walk, "stop", nothing)
    monkeypatch.setattr(event_walk, "start", start)
    monkeypatch.setattr(event_tour, "_where", where)
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: False)
    monkeypatch.setattr(face_mirror, "motion", lambda *a, **k: None)
    monkeypatch.setattr(turnlog, "record", lambda event, **f: None)
    robot_body.reset_state()
    event_walk.STATE.update(run=None, stops=0, last_stop=None)
    yield {"sent": sent, "starts": order}
    event_walk.STATE.update(run=None, stops=0, last_stop=None)
    event_host.reset()


def server_card3_and_home(walks) -> list[tuple]:
    """Card 3's walk step (the ceremony order's go_spot of its spot) then "กลับแท่น": [(spot, steps, dock)] in order."""
    spot = _card3_spot()

    async def go():
        out = await event_host.go_spot(spot)
        assert out.get("ok"), out
        home = await event_host.go_home()
        assert home.get("ok") and home.get("way") == "map", home
    asyncio.run(go())
    return list(walks["sent"])


def _card3_spot() -> str:
    cer = json.loads(REAL_ORDER.read_text(encoding="utf-8"))
    return next(st["spot"] for part in cer["order"] for st in part.get("steps") or [] if st.get("do") == "walk")


# ---- the rehearsal walks what the server sends ---------------------------------------------------------------------
from tests.test_floor_sim import _block, _layout, fs, today  # noqa: E402,F401 -- `today` is a fixture, used by name


@pytest.fixture(autouse=True)
def _card3_meets(monkeypatch):
    """These hold down card 3's MEET (to Khun Miki, the raised left arm, on to the globe) as the simulator and the
    server walk it: the robot's CARD3_MEET is off since 29 Nov (owner "ไปลูกโลกตรงเลย" -- straight to the globe, held
    down by tests/test_card3_straight.py) and the simulator reads the robot's switch; here it is on, as the server's
    default (conftest) is."""
    real = fs._robot_env
    monkeypatch.setattr(fs, "_robot_env", lambda key: "true" if key == "CARD3_MEET" else real(key))


def _norm(steps) -> list:
    return json.loads(json.dumps(steps))                 # as the route file carries them to board_walk


@pytest.mark.timeout(120)                                # a whole card 1 (~9 s alone; its own _run waits up to 30 s)
def test_card_1_rehearsed_is_what_the_server_sends(real_stage, monkeypatch):
    """Card 1 pressed through the ceremony order on the real event file: the walk out rolling into the corner (ONE
    walker), Khun Miki straight from the corner, the two guests (the second a turn on the spot), the end spot -- each
    route the rehearsal's leg built from the same pose, and the same dock."""
    docks = []
    real_route_file = event_walk._route_file

    def route_file(steps, dock):
        docks.append(dock)
        return real_route_file(steps, dock)

    monkeypatch.setattr(event_walk, "_route_file", route_file)
    routes = server_card1(real_stage)
    plan = fs.ceremony_plan(event_host.spots_path())
    card1 = [leg for leg in plan["legs"] if leg["role"] in ("out", "counter", "guest", "end")]
    assert [leg["role"] for leg in card1] == ["out", "counter", "guest", "guest", "end"], plan["faults"]
    assert len(routes) == len(card1), routes
    for leg, route, start in zip(card1, routes, real_stage["starts"]):
        assert _norm(leg["build"](start)) == route, (leg["what"], route)
        assert tuple(leg["from"]) == pytest.approx(start), leg["what"]    # where the plan says each sets out
    # the peer's finding (26 Nov ~01:00): one walker out and on to the corner, and the next leg has no corner again
    assert "forward" in routes[0][0] and routes[0][1]["after_box"] is True and len(routes[0]) == 2, routes[0]
    assert not [s for s in routes[1] if s.get("glide") and len(s["glide"]) > 1], routes[1]
    assert docks and all(d == plan["dock"] for d in docks), docks
    assert plan["faults"] == []


def test_card_3_and_home_rehearsed_are_what_the_server_sends(card3):
    """Card 3 (the order's walk step to the globe: the meet at Khun Miki, then the globe by its way round) and home
    ("กลับแท่น": out by the globe's leave_via, the dock) -- each the rehearsal's leg from the same pose, same dock."""
    sent = server_card3_and_home(card3)
    plan = fs.ceremony_plan(event_host.spots_path())
    later = [leg for leg in plan["legs"] if leg["role"] in ("meet", "globe", "home")]
    assert [leg["role"] for leg in later] == ["meet", "globe", "home"]
    assert [s[0] for s in sent] == [leg["spot"] for leg in later], [s[0] for s in sent]
    for leg, (spot, steps, dock), start in zip(later, sent, card3["starts"]):
        assert _norm(leg["build"](start)) == _norm(steps), (leg["what"], steps)
        assert tuple(leg["from"]) == pytest.approx(start), leg["what"]
        assert dock == plan["dock"], spot
    assert sent[2][1][0]["glide"] == plan["doc"]["spots"]["beside_globe"]["leave_via"]


def test_card_3s_meet_from_card_1s_end_goes_straight_not_by_the_approach(tmp_path):
    """floor1.json's dock `leave_lane_m` 1.2 (walking audit 29 Nov): card 1's end (screen_end) lies on the dock's line
    1.9 m out -- past the lane, so card 3's meet from there is not walked out by the dock's approach first
    (event_host.at_the_dock / leave_the_dock; the simulator: the meet 34 s -> ~23 s). As the rehearsal builds it."""
    if not (ROOT / "data" / "robot" / "waypoints" / "floor1.json").exists():
        pytest.skip("data/robot/waypoints/floor1.json is not on this machine (gitignored): its dock's leave_lane_m is NOT "
                    "checked here")
    spots = tmp_path / "robot_spots.json"
    spots.write_text(json.dumps(SPOTS_NOW), encoding="utf-8")
    plan = fs.ceremony_plan(spots)
    assert plan["dock"].get("leave_lane_m") == 1.2, plan["dock"]
    end = _starts()["end"]
    assert not event_host.at_the_dock(end, plan["dock"])
    meet = next(leg for leg in plan["legs"] if leg["role"] == "meet")
    steps = meet["build"](end)
    points = [tuple(p) for s in steps for p in (s.get("glide") or ([s["to"]] if s.get("to") else []))]
    assert tuple(plan["dock"]["approach"]) not in points and points[-1] == (-8.92, -4.24), steps


def test_the_preflights_card_3_and_home_are_the_rehearsals(tmp_path, monkeypatch):
    """The pre-flight's own walks of the ceremony order (event_plan) are what go_spot / go_home send -- the rehearsal's
    legs, which the test above holds to the server: the walk on from Khun Miki to the globe (after the meet every turn
    slow, `after_invitation_steps`; then `turn_first`, 29 Nov) and home from the globe (`turn_first`)."""
    if not (ROOT / "data" / "robot" / "waypoints" / "floor1.json").exists():
        pytest.skip("data/robot/waypoints/floor1.json is not on this machine (gitignored): the pre-flight's ceremony "
                    "walks are NOT checked here")
    spots = tmp_path / "robot_spots.json"
    spots.write_text(json.dumps(SPOTS_NOW), encoding="utf-8")
    monkeypatch.setattr(event_host, "spots_path", lambda: spots)      # both plans read the same robot file
    plan = fs.ceremony_plan(spots)
    role = {leg["role"]: leg for leg in plan["legs"]}
    walks = fs.event_plan(_layout())["walks"]
    on = "%s -> %s" % (role["meet"]["spot"], role["globe"]["spot"])
    name = next(n for n in walks if n.startswith("ceremony ") and n.endswith(on))
    for walk, leg in ((name, role["globe"]), ("ceremony end: %s -> dock" % role["globe"]["spot"], role["home"])):
        steps, start = walks[walk]
        assert _norm(steps) == _norm(leg["build"](start)), (walk, steps)
        assert any(s.get("turn_first") for s in steps), (walk, steps)
    assert any(s.get("w_spin") for s in walks[name][0] if s.get("glide")), walks[name][0]


# ---- the map's gates refused a leg: asked again as the server asks (walking audit 29 Nov) ---------------------------
#: board_walk's Stop at its start gate (event_tour._GATE_STOP), as at the guests' place facing them that night
GATE_STOP = ("the lidar does not lie on this map at the board's pose (fit 0.11 < 0.20, Q42): the wrong map, or a stale "
             "pose -- set the pose first")
DONE = (0.5, "done", "", [{"started": True}])


def _scripted(monkeypatch, script, kind):
    """One leg run by run_sequence with fs._drive replaced: each try takes its row's seconds of the world's clock and
    ends as the row says (the last row again once the script runs out). -> (the leg's result, [(t, steps)] of every
    try, the poses its steps were built from)"""
    tries, built = [], []

    def drive(w, doc, steps, max_s):
        secs, end, reason, events = script[min(len(tries), len(script) - 1)]
        tries.append((w.base.t, steps))
        w.sleep(secs)
        return end, reason, [], [dict(e) for e in events]

    def steps_from(pose):
        built.append(pose)
        return [{"do": "undock"}, {"glide": [[6.0, 3.0]], "turn_first": True}]

    monkeypatch.setattr(fs, "_drive", drive)
    leg = {"what": "a leg", "doc": {"dock": {"pose": [1.0, 3.0, 0.0]}}, "start": (5.0, 3.0, 0.0), "steps": steps_from}
    if kind:
        leg["gate_again"] = kind
    got = fs.run_sequence(_layout(), [leg], settle_s=0.0)
    return got["parts"][0], tries, built


def test_a_leg_the_maps_gates_refuse_is_asked_again_and_arrives(monkeypatch):
    """go_spot / go_home / the meet (event_host._start_gate_again) and card 1's legs (event_tour._leg's GATE_AGAIN):
    refused twice by the lidar's fit, then on -- every try built from where she stands then, GATE_AGAIN_GAP_S apart,
    the leg's seconds and its judge over all of it."""
    assert (event_tour.GATE_AGAIN_S, event_tour.GATE_AGAIN_GAP_S) == (15.0, 3.0)    # what the counts below are of
    for kind in ("start", "card1"):
        refused = (0.5, "stop", GATE_STOP, [{"turn_first": 2}])
        res, tries, built = _scripted(monkeypatch, [refused, refused, DONE], kind)
        assert res["end"] == "done" and res["gate_again"] == 2 and len(tries) == 3 and len(built) == 3, (kind, res)
        assert all(b[0] - a[0] == pytest.approx(0.5 + event_tour.GATE_AGAIN_GAP_S, abs=0.05)
                   for a, b in zip(tries, tries[1:])), (kind, tries)
        assert res["s"] == pytest.approx(3 * 0.5 + 2 * event_tour.GATE_AGAIN_GAP_S, abs=0.1), (kind, res["s"])
        assert sum("gate again (%s)" % kind in line for line in res["said"]) == 2, res["said"]


def test_a_leg_the_gates_refuse_all_along_is_asked_as_often_as_the_server_asks(monkeypatch):
    """Tries of 0.5 s, refused every time. _start_gate_again: refusals at 0, 3.5, 7, 10.5 s from the first are asked
    again (their next try would begin within GATE_AGAIN_S), the one at 14 s is the answer -- 4 more tries. Card 1's
    `_leg`: tries begun at 3, 6.5, 10, 13.5 s (before GATE_AGAIN_S from the first refusal) are asked again if refused,
    the one begun at 17 s is still made and its refusal ends the card -- 5 more."""
    refused = (0.5, "stop", GATE_STOP, [])
    for kind, more in (("start", 4), ("card1", 5)):
        res, tries, _ = _scripted(monkeypatch, [refused], kind)
        assert res["end"] == "stop" and res["reason"] == GATE_STOP and res["gate_again"] == more, (kind, res["gate_again"])
        assert len(tries) == more + 1


def test_only_the_gates_refusal_the_server_reads_as_one_is_asked_again(monkeypatch):
    """Something in the way, a walk with no `gate_again` (the walk out), a gate's Stop after the walker said `started`
    (card 1's `_gate_again` reads it, event_walk.start's "gate" does not), and one past event_walk.GATE_WAIT_S --
    TURN_FIRST_WAIT_S when the walk turned first -- (the start answered "walking" by then): as the server asks."""
    held = (0.5, "stop", "step 2: something 0.39 m ahead for 45 s", [])
    late = (event_walk.GATE_WAIT_S + 1.0, "stop", GATE_STOP, [])
    late_turned = (event_walk.GATE_WAIT_S + 1.0, "stop", GATE_STOP, [{"turn_first": 2}])
    very_late_turned = (event_walk.TURN_FIRST_WAIT_S + 1.0, "stop", GATE_STOP, [{"turn_first": 2}])
    after_start = (0.5, "stop", GATE_STOP, [{"started": True}])
    for kind, first, asked in (("start", held, False), ("card1", held, False), (None, (0.5, "stop", GATE_STOP, []), False),
                               ("start", after_start, False), ("card1", after_start, True),
                               ("start", late, False), ("start", late_turned, True), ("start", very_late_turned, False),
                               ("card1", late, True)):
        res, tries, _ = _scripted(monkeypatch, [first, DONE], kind)
        assert (res["gate_again"] == 1) == asked and (res["end"] == "done") == asked, (kind, first, res["gate_again"])


def test_the_ceremonys_legs_are_asked_again_by_the_servers_own_rule(tmp_path):
    """card 1's legs after the walk out by `_leg`'s GATE_AGAIN, the meet, card 3's walk on and home by
    `_start_gate_again`, the walk out by neither."""
    if not (ROOT / "data" / "robot" / "waypoints" / "floor1.json").exists():
        pytest.skip("data/robot/waypoints/floor1.json is not on this machine (gitignored): the ceremony's legs are NOT "
                    "checked here")
    spots = tmp_path / "robot_spots.json"
    spots.write_text(json.dumps(SPOTS_NOW), encoding="utf-8")
    legs, _plan = fs.ceremony_legs(_layout(), spots)
    kinds = {}
    for leg in legs:
        kinds.setdefault(leg["role"], set()).add(leg.get("gate_again"))
    assert kinds == {"out": {None}, "counter": {"card1"}, "guest": {"card1"}, "end": {"card1"}, "meet": {"start"},
                     "globe": {"start"}, "home": {"start"}}, kinds


# ---- the world and its judge ----------------------------------------------------------------------------------------

def test_people_of_a_sequence_stand_only_on_their_legs():
    """`on_legs`: card 1's guests in the world while card 1 walks, not in card 3 unless asked (run_sequence's
    leg_index); a person with no `on_legs` is there all along, as before."""
    w = fs.FloorWorld(_layout(), (5.0, 3.0, 0.0), people=[{"at": (7.0, 3.0), "on_legs": [1, 2]}, {"at": (8.0, 1.0)}])
    assert len(w._people_now()) == 1                       # before any leg: the one with no `on_legs` only
    w.leg_index = 2
    assert len(w._people_now()) == 2
    w.leg_index = 3
    assert [tuple(p) for p in w._people_now()] == [(8.0, 1.0)]


def test_the_docks_exemptions_hold_only_in_its_lane():
    """26 Nov: the arms went unjudged wherever her centre projected under BOX_EXIT_M on the dock's line -- with the dock
    at 174 deg that was the globe's point 7 m north of it (card 3's arrival, the turn out, home's start). Beside the dock
    in its lane (the box) it is as before: kept apart, not judged."""
    lay = _layout(extra=_block(1.30, 4.75, 1.50, 4.85) + _block(1.30, 3.36, 1.40, 3.40))
    lay.box_exit_m = fs.BOX_EXIT_M
    w = fs.FloorWorld(lay, (1.40, 5.20, 0.0), roll_off_deg=0.0)   # 0.40 m "out" along the dock's line, 2.2 m aside
    w.reset_judge()
    w._judge()
    assert w.min_arm_gap < 0.0 and w.touched, (w.min_arm_gap, w.min_box_arm_gap)
    w = fs.FloorWorld(lay, (1.40, 3.0, 0.0), roll_off_deg=0.0)    # in today's box, in the lane: a cell 0.36 m aside
    w.reset_judge()
    w._judge()
    assert w.min_arm_gap == 9.0 and w.min_box_arm_gap < 0.0 and not w.touched, (w.min_arm_gap, w.min_box_arm_gap)
    # the base, backing (the sonar holds only ahead) into a thing behind her, level with the dock but 2 m aside of its
    # line: it stops there -- it no longer rolls through it as "on the dock"
    lay = _layout(extra=_block(0.66, 4.80, 0.72, 5.20))
    w = fs.FloorWorld(lay, (1.20, 5.0, 0.0), roll_off_deg=0.0)
    w.cmd = (-0.2, 0.0)
    w.sleep(3.0)
    assert any(t.startswith("base") for t in w.touched) and w.base.x > 1.0, (w.touched, w.base.x)


# ---- the report: WARN over a budget, a failure for a leg that does not arrive ------------------------------------------

def _part(what: str, s: float = 5.0, **over) -> dict:
    """A run_sequence part with nothing wrong in it."""
    p = {"what": what, "end": "done", "reason": "", "s": s, "on_dock": False, "aside_m": None, "crooked_deg": None,
         "pose": (0.0, 0.0, 0.0), "board_pose": (0.0, 0.0), "min_arm_gap": 0.5, "min_base_gap": 0.5, "arm_gap_at": None,
         "min_box_arm_gap": 9.0, "min_person_gap": 9.0, "min_hazard": {}, "max_err_m": 0.0, "min_q": 60, "low_fit_s": 0.0,
         "touched": [], "legs": [], "tight": {}, "moves": [], "said": [], "events": [], "rear_turns": []}
    p.update(over)
    return p


@pytest.fixture
def faked(monkeypatch):
    """ceremony() over runs the test writes: the plan's real legs, the layout a bare room, every leg done under its budget
    unless `box["over"]` says otherwise ({leg index: {part fields}})."""
    box = {"over": {}}

    def run_sequence(layout, legs, *, seed=0, **k):
        parts = []
        for i, leg in enumerate(legs):
            over = dict(box["over"].get(i, {}))
            p = _part(leg["what"], s=over.pop("s", fs.CEREMONY_BUDGET_S.get(leg["role"], 30.0) - 1.0), **over)
            if leg["role"] == "home":
                p.update(on_dock=p["end"] == "done", aside_m=0.0, crooked_deg=0.0)
            parts.append(p)
            if p["end"] != "done":
                break
        return {"parts": parts, "trace": [], "seed": seed, "legs": len(legs)}

    monkeypatch.setattr(fs, "run_sequence", run_sequence)
    lay = _layout()
    lay.relearnt = None
    box["layout"] = lay
    return box


def _quiet(*_):
    pass


def test_a_leg_over_its_budget_is_a_warn_and_not_a_failure(faked):
    faked["over"] = {0: {"s": fs.CEREMONY_BUDGET_S["out"] + 3.0}}
    res = fs.ceremony(2, layout=faked["layout"], out=_quiet, worlds=("plain",))
    assert res["plain"]["new"] == [] and len(res["plain"]["warn"]) == 1, res["plain"]
    assert "over its budget of 20 s" in res["plain"]["warn"][0]


def test_a_leg_that_does_not_arrive_or_touches_is_a_failure(faked):
    k = 6                                                 # card 3's walk to the globe
    faked["over"] = {k: {"end": "stop", "reason": "step 2: something 0.39 m ahead for 45 s"}}
    res = fs.ceremony(2, layout=faked["layout"], out=_quiet, worlds=("plain",))
    assert any("arrived 0 of 2" in b and "beside_globe" in b for b in res["plain"]["new"]), res["plain"]["new"]
    faked["over"] = {2: {"touched": ["arms at (-8.9, -2.0) t=300s"], "min_arm_gap": -0.01}}
    res = fs.ceremony(2, layout=faked["layout"], out=_quiet, worlds=("guests standing",))
    assert any("touched" in b for b in res["guests standing"]["new"]), res["guests standing"]["new"]


def test_the_command_exits_1_on_a_failure_and_0_on_a_warn(faked, monkeypatch):
    real = fs.ceremony
    monkeypatch.setattr(fs, "load_layout", lambda **k: faked["layout"])
    monkeypatch.setattr(fs, "ceremony", lambda *a, **k: real(*a, **dict(k, out=_quiet)))
    faked["over"] = {0: {"s": 99.0}}
    assert fs.main(["ceremony", "--runs", "1"]) == 0
    faked["over"] = {7: {"end": "stop", "reason": "step 3: not on the dock's line"}}
    assert fs.main(["ceremony", "--runs", "1", "--plain"]) == 1


# ---- the rehearsal itself, in today's lobby (29 Nov) ----------------------------------------------------------------------

def _ceremony_tail(lay, spots, *, guests_standing: bool, seed: int = 0) -> tuple[list[dict], dict]:
    """Card 3 and home as the ceremony walks them (ceremony_legs), from card 1's end spot -- the legs after card 1's
    `end`, each guest standing on the same legs as in the whole ceremony. -> (legs, run_sequence result)"""
    legs, plan = fs.ceremony_legs(lay, spots, guests_standing=guests_standing)
    k = next(i for i, leg in enumerate(legs) if leg["role"] == "end")
    tail = [dict(leg) for leg in legs[k + 1:]]
    tail[0]["start"] = tuple(plan["legs"][k]["ends_at"])
    tail[0]["guests"] = [dict(p, on_legs=[j - k - 1 for j in p["on_legs"] if j > k]) for p in legs[0].get("guests", ())]
    return tail, fs.run_sequence(lay, tail, seed=seed)


@pytest.mark.timeout(240)                                # the whole ceremony, then card 3 and home twice (~15 s alone)
def test_the_ceremony_walks_in_one_world_both_ways(today, tmp_path):  # noqa: F811
    """One seed a world (the command takes ten): the default world is the plain one (owner 26 Nov ~05:30: card 1's guests
    are gone by card 3) -- every leg arrives, nothing touched, nothing NEW; card 1's guests are in card 3's world only
    when asked, and there card 3's way by the corner crosses guest 1's place: she waits, she touches nobody.

    29 Nov (the dock in the SW box; 29 Nov's night, its board map the 27 Nov SLAM map the robot holds): the robot's spots
    file is written with TODAY's dock -- SPOTS_NOW's is the east box of 26 Nov, 5.8 m away, and floor_sim puts the dock
    where that file says. In this world card 1's leg from the guests to its end is REFUSED AT ITS START: the lidar lies on
    the board's map with a fit of 0.12-0.19 at the guests' place (< event_walk.MIN_FIT 0.20), as it did on the robot that
    night (look 014232 at the guests' spot: fit 0.11, Q42). Asserted as exactly that: every leg before it arrives, that
    leg stops on the fit gate and nothing else, nothing NEW but it and the legs it leaves unwalked, nothing touched.
    Card 3 and home -- which the stop leaves unwalked -- are walked from card 1's end on their own and held to the
    original words. When the board's map holds the north lobby again (a refreshed map: rebuild the night with its
    explore.bin), the first block fails ON PURPOSE: put back `r["new"] == []` and every leg done."""
    if fs.CURRENT != "20261129":
        pytest.skip("29 Nov's night is not on this machine (scripts/floor_sim_night.py): the ceremony from today's dock is "
                    "NOT checked here")
    spots = tmp_path / "robot_spots.json"
    spots.write_text(json.dumps(dict(SPOTS_NOW, dock={"pose": list(fs.todays_dock()["file_pose"]),
                                                       "recorded_at": "today's floor1.json"})), encoding="utf-8")
    lay = fs.load_layout(spots_file=spots)
    res = fs.ceremony(1, layout=lay, out=_quiet, spots_file=spots)
    assert list(res) == ["plain"], list(res)
    r = res["plain"]
    # (walking audit 29 Nov: the end leg turns to the way out BEFORE the map's gates -- board_walk `turn_first`, marked by
    # event_tour.tour_leg_steps -- and the lidar lies on the board's map there ~0.45: the leg is no longer refused at its
    # start. The block below is the docstring's "put back `r["new"] == []` and every leg done".)
    assert all(leg["done"] == 1 for leg in r["legs"]), [(leg["what"], leg["stops"]) for leg in r["legs"]]
    assert r["new"] == [], r["new"]
    assert not any(leg["touched"] for leg in r["legs"]), r["legs"]
    # card 3 and home, from card 1's end: the original words
    tail, got = _ceremony_tail(lay, spots, guests_standing=False)
    parts = got["parts"]
    assert [p["end"] for p in parts] == ["done"] * len(tail), [(p["what"], p["reason"][:80]) for p in parts]
    assert not any(p["touched"] for p in parts) and min(p["min_arm_gap"] for p in parts) >= fs.MIN_ARM_GAP_M, parts
    home = parts[-1]
    assert home["on_dock"] and abs(home["aside_m"]) <= fs.MAX_DOCK_ASIDE_M and \
        abs(home["crooked_deg"]) <= fs.MAX_DOCK_CROOKED_DEG, (home["aside_m"], home["crooked_deg"])
    later = {leg["role"]: p for leg, p in zip(tail, parts) if leg["role"] in ("globe", "home")}
    assert later["globe"]["min_person_gap"] == 9.0 and later["home"]["min_person_gap"] == 9.0  # nobody there: plain
    tail, got = _ceremony_tail(lay, spots, guests_standing=True)
    legs = {leg["role"]: p for leg, p in zip(tail, got["parts"])}
    assert legs["globe"]["min_person_gap"] < 9.0                                    # card 1's guests still standing
    assert legs["globe"]["min_person_gap"] > 0.10 and not legs["globe"]["touched"], legs["globe"]
    assert not any(p["touched"] for p in got["parts"]), got["parts"]


def test_the_command_walks_the_plain_world_unless_asked(faked, monkeypatch):
    seen = []
    monkeypatch.setattr(fs, "load_layout", lambda **k: faked["layout"])
    monkeypatch.setattr(fs, "ceremony", lambda *a, **k: seen.append(k["worlds"]) or {})
    for argv, worlds in ((["ceremony"], ("plain",)), (["ceremony", "--plain"], ("plain",)),
                         (["ceremony", "--guests-standing"], ("guests standing",)),
                         (["ceremony", "--guests-standing", "--plain"], ("plain", "guests standing"))):
        fs.main(argv + ["--runs", "1"])
        assert seen[-1] == worlds, (argv, seen[-1])
