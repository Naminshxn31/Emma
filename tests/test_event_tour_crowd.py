"""Card 1 in a crowd (crowd review 26 Nov 2026) -- app/event_tour.py, with board_walk's `held` / `blocked` "by".

On the day the lobby is full of guests:
* someone standing in her way through a leg's whole patience (45 s) ended the card `leg_cut`, the music off -- now the
  leg is walked once more from where she stands first, ONLY when the lidar held her (board_walk `blocked` by "lidar")
  and nothing else ended it;
* a guest in front of her as a leg began (right after a handshake) ended the card `wheels_still` in 15 s -- now that
  clock stops while the LIDAR holds her and runs on the moment it clears. A stand the lidar did not see (the board's,
  a stall with the strip clear, a MoveTo's) still counts: an E-stop looks exactly like those.
The walkers here are scripts that say board_walk's lines; nothing reaches a robot.
"""
from __future__ import annotations

import asyncio
import json

from app import event_host, event_tour, event_walk
from tests.test_event_host import event, stage  # noqa: F401 -- fixtures, used by name
from tests.test_event_tour import STARTED, _handshakes, _run, _until, _walks, tour  # noqa: F401 -- fixtures


def _say(doc: dict) -> str:
    return "print('@@ ' + json.dumps(%r), flush=True); " % (doc,)


def _blocked(by: str | None, reason: str = "step 1 x: something 0.30 m ahead for 45 s") -> str:
    """A walker held by `by` through its patience: its held line, its blocked line (None = an older board_walk: none),
    and the stop."""
    out = STARTED + "import json, sys, time; " + _say({"held": 1, "at": [0.0, 0.0], "by": by})
    if by is not None:
        out += _say({"blocked": 1, "by": by})
    return out + "print('[ 0.2] STOP: %s', flush=True); sys.exit(2)" % reason


def _held_then_arrives(by: str | None, held_s: float) -> str:
    return (STARTED + "import json, time; " + _say({"held": 1, "at": [0.0, 0.0], "by": by})
            + "time.sleep(%.2f); print('[ 1.0] step 1 done', flush=True)" % held_s)


def _held_then_moving_then_slow(by: str, held_s: float) -> str:
    return (STARTED + "import json, time; " + _say({"held": 1, "at": [0.0, 0.0], "by": by})
            + "time.sleep(%.2f); " % held_s + _say({"moving": 1}) + "time.sleep(30)")


# ---- a leg held through its patience: once more --------------------------------------------------------------------

def test_a_leg_the_lidar_held_through_its_patience_is_walked_once_more_and_the_card_goes_on(tour):
    tour["walkers"] = {3: _blocked("lidar")}             # guest_1: someone stood in her way 45 s
    _run(tour)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1", "guest_1", "guest_2", "guest_3",
                                   "beside_host"], tour["log"]
    assert tour["view"]["ended"] == "done", tour["view"]


def test_only_once_then_the_card_ends_as_before(tour):
    tour["walkers"] = {3: _blocked("lidar"), 4: _blocked("lidar")}
    _run(tour)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1", "guest_1"], tour["log"]
    assert tour["view"]["ended"] == "leg_cut" and len(_handshakes(tour["log"])) == 1


def test_a_hold_the_lidar_did_not_see_or_an_older_walker_is_not_walked_again(tour):
    """The board's own stand and a stall with the strip clear are what an E-stop looks like; an older board_walk says no
    `by` at all: the card ends there, as before."""
    for by, reason in (("stall", "step 1 x: asked to go and not moving with nothing in the strip ahead for 45 s"),
                       ("board", "step 1 x: held by a board event (PATH_OCCUPIED: something in the way?) for 45 s"),
                       (None, "step 1 x: something 0.30 m ahead for 45 s")):
        event_tour.reset()
        event_host.reset()
        tour["log"].clear()
        tour["n"] = 0
        tour["walkers"] = {3: _blocked(by, reason)}
        _run(tour)
        assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1"], (by, tour["log"])
        assert tour["view"]["ended"] == "leg_cut", (by, tour["view"])


def test_not_walked_again_after_the_latch(tour, monkeypatch):
    """B on the robot (or the robot's screen) as the walker ended: the latch -- never walked again by itself."""
    latched = {"on": False}
    monkeypatch.setattr(event_walk, "_app_latched", lambda: latched["on"])
    real = event_walk._on_line

    def on_line(run, doc):
        if doc.get("blocked") is not None:
            latched["on"] = True
        real(run, doc)

    monkeypatch.setattr(event_walk, "_on_line", on_line)
    tour["walkers"] = {3: _blocked("lidar")}
    _run(tour)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1"], tour["log"]
    assert tour["view"]["ended"] == "leg_cut", tour["view"]          # as before this review: not walked again


def test_not_walked_again_after_a_persons_stop(tour):
    """The red stop while she stands held: the person's stop, nothing more of it."""
    tour["walkers"] = {3: STARTED + "import json, time; " + _say({"held": 1, "at": [0.0, 0.0], "by": "lidar"})
                       + "time.sleep(30)"}

    async def then(box):
        assert await _until(lambda: "guest_1" in _walks(box["log"]))
        assert await _until(lambda: event_walk.current() is not None and event_walk.current().held_at is not None)
        await event_host.stop()

    _run(tour, then)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1"], tour["log"]
    assert tour["view"]["ended"] == "staff"


def test_only_the_lidars_patience_is_walked_again(monkeypatch):
    """`_blocked_again` on its own (the card's own end checks run first in `_walk`; this is the one that reads what
    board_walk and event_walk said): every other end, or a stop since, is not walked again."""
    monkeypatch.setattr(event_tour, "_why_not", lambda seq, **k: None)
    base = {"blocked_by": "lidar", "started": True, "state": "stopped",
            "reason": "step 3 x: something 0.30 m ahead for 45 s"}
    assert event_tour._blocked_again(1, base)
    for change in ({"blocked_by": "stall"}, {"blocked_by": "board"}, {"blocked_by": None}, {"blocked_by": "?"},
                   {"started": False}, {"state": "arrived"}, {"state": "walking"}, {"reason": "staff"},
                   {"reason": "control_lost"}, {"reason": "face_gone"}, {"reason": "app_stop"}, {"reason": "hung"},
                   {"reason": "step 2: the board's velocity action was taken away (B / the robot's screen) -- stopped"}):
        assert not event_tour._blocked_again(1, dict(base, **change)), change
    monkeypatch.setattr(event_tour, "_why_not", lambda seq, **k: "app_stop")
    assert not event_tour._blocked_again(1, base)


def test_the_blocked_line_reaches_the_run():
    run = event_walk.Run("guest_1", "แขก 1")
    event_walk._on_line(run, {"held": 1, "at": [1.0, 2.0], "by": "lidar"})
    assert run.held_at == [1.0, 2.0] and run.held_by == "lidar"
    event_walk._on_line(run, {"held": 1, "at": [1.0, 2.0], "by": "stall"})
    assert run.held_by == "stall"                        # what holds her changed
    event_walk._on_line(run, {"moving": 1})
    assert run.held_at is None and run.held_by is None
    event_walk._on_line(run, {"held": 1, "at": [1.0, 2.0]})
    assert run.held_by is None                           # an older board_walk: not the lidar's
    assert run.blocked_by is None
    event_walk._on_line(run, {"blocked": 1, "by": "lidar"})
    assert run.blocked_by == "lidar"


# ---- the still-wheels clock --------------------------------------------------------------------------------------

def _still_board(monkeypatch):
    monkeypatch.setattr(event_tour, "WHEELS_STILL_END_S", 0.6)
    monkeypatch.setattr(event_tour, "POSE_EVERY_S", 0.05)
    monkeypatch.setattr(event_tour, "_chassis", lambda: True)

    async def still():
        return (-8.62, -4.2, 0.0)

    monkeypatch.setattr(event_tour, "_where", still)


def test_a_guest_the_lidar_sees_in_front_as_a_leg_begins_is_waited_for_not_the_end(tour, monkeypatch):
    _still_board(monkeypatch)
    tour["walkers"] = {3: _held_then_arrives("lidar", 2.0)}     # held over three times the clock, then on
    _run(tour)
    assert tour["view"]["ended"] == "done", tour["view"]
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1", "guest_2", "guest_3", "beside_host"]


def test_a_stand_the_lidar_did_not_see_still_ends_it(tour, monkeypatch):
    """The board's, a stall's or an older walker's stand: an E-stop looks the same -- the clock runs, as before."""
    _still_board(monkeypatch)
    for by in ("stall", "board", None):
        event_tour.reset()
        event_host.reset()
        tour["log"].clear()
        tour["n"] = 0
        tour["walkers"] = {3: _held_then_arrives(by, 3.0)}
        _run(tour)
        assert tour["view"]["ended"] == "wheels_still", (by, tour["view"])


def test_the_clock_runs_on_the_moment_the_lidar_lets_go(tour, monkeypatch):
    """Held by the lidar 1.5 s, then `moving` and the wheels still (an E-stop let go of nothing): wheels_still after the
    clock's own time -- the held time not counted, nothing more."""
    _still_board(monkeypatch)
    tour["walkers"] = {3: _held_then_moving_then_slow("lidar", 1.5)}
    _run(tour)
    assert tour["view"]["ended"] == "wheels_still", tour["view"]
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1"]


def test_the_old_wording_is_kept_where_the_page_reads_it():
    assert "15 วิ" in event_tour.WHY_TH["wheels_still"] and "E-stop" in event_tour.WHY_TH["wheels_still"]
    assert json.dumps(event_tour.LEG_AGAIN_TRIES) == "1"


# ---- the corner onto the box's line (item 5 of the review) ----------------------------------------------------------

def _aside(pt, at) -> float:
    import math

    h = math.radians(at[2])
    return abs(-(pt[0] - at[0]) * math.sin(h) + (pt[1] - at[1]) * math.cos(h))


def test_the_owners_corner_is_moved_square_onto_the_box_line_only_when_that_near():
    """The corner (-9.37, -6.35) was worked out from the dock at 167 deg; the box is put down again every night. Within
    CORNER_ONTO_LINE_M of the line out of the box: onto it (so the walk out rolls on into it, board_walk asks <= 6 deg);
    further, behind her, or no heading: the owner's point as it is. Never moved more than that."""
    import math

    corner = (-9.37, -6.35)
    near = (-6.86, -6.79, 172.0)                          # 0.086 m off
    x, y, aside, moved = event_tour.corner_onto_line(corner, near)
    assert moved and 0.08 < aside < 0.09 and _aside((x, y), near) < 1e-9, (x, y, aside)
    assert abs(math.hypot(x - corner[0], y - corner[1]) - aside) < 1e-9 and aside <= event_tour.CORNER_ONTO_LINE_M
    tonight = (-6.86, -6.79, 174.0)                       # the dock at 00:57 tonight: 0.175 m off -- moved since the bar
    x, y, aside, moved = event_tour.corner_onto_line(corner, tonight)  # is 0.20 (26 Nov ~03:00, the sim's rehearsal)
    assert moved and 0.17 < aside < 0.18 and _aside((x, y), tonight) < 1e-9, (x, y, aside)
    far = (-6.86, -6.79, 176.0)                           # a box put down 2 deg further: ~0.26 m off
    assert event_tour.corner_onto_line(corner, far) == (corner[0], corner[1], event_tour.corner_onto_line(corner, far)[2],
                                                        False)
    assert event_tour.corner_onto_line(corner, far)[2] > event_tour.CORNER_ONTO_LINE_M
    behind = (-6.86, -6.79, -10.0)                       # the corner right behind her, on the line
    assert event_tour.corner_onto_line(corner, behind)[3] is False
    assert event_tour.corner_onto_line(corner, (-6.86, -6.79, None)) == (corner[0], corner[1], None, False)
    for deg in range(150, 190, 2):                        # any box heading: never further than the bar
        x, y, aside, moved = event_tour.corner_onto_line(corner, (-6.86, -6.79, float(deg)))
        assert math.hypot(x - corner[0], y - corner[1]) <= event_tour.CORNER_ONTO_LINE_M + 1e-9, deg


# ---- a leg the map's gates refuse as it begins: tried again for a while (owner 26 Nov "D", review #8) ----------------

GATE_FIT = ("the lidar does not lie on this map at the board's pose (fit 0.12 < 0.20, Q53): the wrong map, or a stale "
            "pose -- set the pose first")


def _gate_refused(reason: str = GATE_FIT) -> str:
    """A walker the map's gates stop before it sets out (board_walk `run`): no `started`, its Stop line."""
    return "import sys; print('[ 0.0] STOP: %s', flush=True); sys.exit(2)" % reason


def _real_gate_wait(monkeypatch):
    """event_walk.start's own wait for the walker's gates, as on the robot (the `event` fixture zeroes it): the map's
    refusal lands INSIDE start, {"ok": False, "error": "gate"} -- the path the robot takes (review 26 Nov)."""
    monkeypatch.setattr(event_walk, "GATE_WAIT_S", 6.0)


def test_a_leg_the_maps_gates_refuse_is_tried_again_and_the_card_goes_on(tour, monkeypatch):
    _real_gate_wait(monkeypatch)
    monkeypatch.setattr(event_tour, "GATE_AGAIN_GAP_S", 0.05)
    tour["walkers"] = {3: _gate_refused(), 4: _gate_refused("localization quality 32 < 40 -- set the pose first")}
    _run(tour)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1", "guest_1", "guest_1", "guest_2", "guest_3",
                                   "beside_host"], tour["log"]
    assert tour["view"]["ended"] == "done", tour["view"]


def test_the_gates_still_refusing_after_their_while_end_the_card_as_before(tour, monkeypatch):
    _real_gate_wait(monkeypatch)
    monkeypatch.setattr(event_tour, "GATE_AGAIN_GAP_S", 0.05)
    monkeypatch.setattr(event_tour, "GATE_AGAIN_S", 0.4)
    tour["walkers"] = {k: _gate_refused() for k in range(3, 40)}
    _run(tour)
    tries = _walks(tour["log"]).count("guest_1")
    assert 2 <= tries <= 12 and "guest_2" not in _walks(tour["log"]), tour["log"]
    # refused before it set out, as a gate's refusal always ended it (the robot's path: inside event_walk.start)
    assert tour["view"]["ended"] == "leg_refused", tour["view"]


def test_a_persons_stop_in_the_gap_ends_it_no_more_tries(tour, monkeypatch):
    _real_gate_wait(monkeypatch)
    monkeypatch.setattr(event_tour, "GATE_AGAIN_GAP_S", 1.5)
    tour["walkers"] = {k: _gate_refused() for k in range(3, 40)}

    async def stop_in_the_gap(box):
        await _until(lambda: _walks(box["log"]).count("guest_1") >= 1)
        await asyncio.sleep(0.4)
        await event_walk.stop("staff")
    _run(tour, then=stop_in_the_gap)
    assert _walks(tour["log"]).count("guest_1") == 1, tour["log"]
    assert tour["view"]["ended"] != "done", tour["view"]


def test_a_gate_refusal_after_it_set_out_is_tried_again_too(tour, monkeypatch):
    """The `ended` path (a walker that said started, then the gate of a later step): the same retry, GATE_WAIT_S 0."""
    monkeypatch.setattr(event_tour, "GATE_AGAIN_GAP_S", 0.05)
    tour["walkers"] = {3: _gate_refused()}
    _run(tour)
    assert _walks(tour["log"]).count("guest_1") == 2 and tour["view"]["ended"] == "done", tour["log"]


def test_a_gate_retry_keeps_the_legs_corner_way():
    """She never set out: the retry is the leg as first planned (`via_heading` kept) -- review 26 Nov: from short of
    the corner after the wave, the retry walked the way WITHOUT the corner."""
    import inspect

    src = inspect.getsource(event_tour._leg)
    assert "via_heading=via_heading if went == GATE_AGAIN else None" in src


def test_only_the_gates_lines_are_tried_again():
    assert event_tour._GATE_STOP.match(GATE_FIT) and event_tour._GATE_STOP.match("localization quality 32 < 40 -- set")
    for other in ("step 1 x: something 0.30 m ahead for 45 s", "step 1: ended 0.90 m from the point (the board gave up on it)",
                  "the board is running another action", "control_lost"):
        assert not event_tour._GATE_STOP.match(other), other
