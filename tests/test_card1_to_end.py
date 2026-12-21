"""Card 1: a guest leg stopped by the board's pose sliding goes on to card 2's spot (owner 30 Nov ~08:10, after the way
back to guest 1 stopped by itself at 1.04 of 1.53 m -- "off its own line by the pose: 0.17 m aside" -- : "ตั้งไว้ว่าถ้าเกิด
เหตุการณ์แบบนี้ให้ไปที่จุดการ์ด 2 เลย"; app/event_tour.py LEG_TO_END).

What these hold down:
* a guest leg (after Khun Miki's hand) whose walker ended "off its own line by the ..." or "the board's pose jumped ..."
  = the guests left are skipped, the card walks its LAST walk (card 2's spot / the way back) and ends "done" with
  TO_END_TH; the page's rows say the skipped ones as skipped;
* never for the last walk itself (no loop), the leg up to Khun Miki (his hand is the card), a stall / the board's own
  stand (an E-stop looks like those), or with the latch on (B / the robot's screen): those end the card as before.
The walkers are scripts that say board_walk's lines (the test_event_tour stage); nothing reaches a robot.
"""
from __future__ import annotations

from app import event_host, event_tour, event_walk
from tests.test_event_host import event, stage  # noqa: F401 -- fixtures, used by name
from tests.test_event_tour import STARTED, _handshakes, _run, _walks, tour  # noqa: F401 -- fixtures

#: this morning's stop, in ASCII (a walker's stdout on Windows is not UTF-8)
SLID = "step 4 to guest 1: off its own line by the pose: 0.17 m aside, -3 deg turned (1.04 of 1.53 m)"
JUMPED = "step 2 to guest 1: the board's pose jumped 0.62 m in 0.2 s -- stopped where it is (0.40 of 1.50 m)"


def _stops(reason: str) -> str:
    return STARTED + "import sys, time; time.sleep(0.1); print('[ 0.2] STOP: ' + %r, flush=True); sys.exit(2)" % reason


def _again(tour):
    event_tour.reset()
    event_host.reset()
    tour["log"].clear()
    tour["n"] = 0


def test_a_guest_leg_off_its_line_by_the_pose_goes_on_to_the_end(tour):
    tour["walkers"] = {3: _stops(SLID)}                   # walk 3 = guest_1 (after the debut and Khun Miki)
    _run(tour)
    walks = _walks(tour["log"])
    assert walks == ["stage_centre", "beside_host", "guest_1", "beside_host"], tour["log"]
    assert len(_handshakes(tour["log"])) == 1                   # Khun Miki's only: the guests skipped
    v = tour["view"]
    assert v["ended"] == "done" and v["detail_th"] == event_tour.TO_END_TH, v
    texts = [s["text_th"] for s in v["steps"]]
    skipped = [t for t in texts if t.startswith(event_tour.TO_END_SKIP_TH)]
    assert skipped and all(s["state"] == "cut" for s in v["steps"] if s["text_th"].startswith(event_tour.TO_END_SKIP_TH))
    assert v["steps"][-1]["state"] == "done", v["steps"]        # the walk to the end: done


def test_a_pose_jump_on_a_guest_leg_goes_on_to_the_end_too(tour):
    tour["walkers"] = {4: _stops(JUMPED)}                 # walk 4 = guest_2
    _run(tour)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1", "guest_2", "beside_host"], tour["log"]
    assert tour["view"]["ended"] == "done" and tour["view"]["detail_th"] == event_tour.TO_END_TH


def test_never_for_the_last_walk_nor_the_walk_up_to_khun_miki(tour):
    tour["walkers"] = {6: _stops(SLID)}                   # the way back itself: no loop
    _run(tour)
    assert _walks(tour["log"])[-1] == "beside_host" and _walks(tour["log"]).count("beside_host") == 2, tour["log"]
    assert tour["view"]["ended"] == "leg_cut", tour["view"]
    _again(tour)
    tour["walkers"] = {2: _stops(SLID)}                   # up to Khun Miki: his hand is the card
    _run(tour)
    assert _walks(tour["log"]) == ["stage_centre", "beside_host"], tour["log"]
    assert tour["view"]["ended"] == "leg_cut", tour["view"]


def test_a_stall_or_the_boards_own_stand_ends_the_card_as_before(tour):
    for reason in ("step 4 x: asked to go and not moving with nothing in the strip ahead for 45 s",
                   "step 4 x: held by a board event (PATH_OCCUPIED: something in the way?) for 45 s"):
        _again(tour)
        tour["walkers"] = {3: _stops(reason)}
        _run(tour)
        assert _walks(tour["log"]) == ["stage_centre", "beside_host", "guest_1"], (reason, tour["log"])
        assert tour["view"]["ended"] == "leg_cut", (reason, tour["view"])


def test_not_with_the_latch_on(tour, monkeypatch):
    """B on the robot (or its screen's stop) as the walker ended: never walked on by itself."""
    latched = {"on": False}
    monkeypatch.setattr(event_walk, "_app_latched", lambda: latched["on"])
    real = event_walk._on_line

    def on_line(run, doc):
        if doc.get("started"):
            latched["on"] = tour["n"] >= 3
        real(run, doc)

    monkeypatch.setattr(event_walk, "_on_line", on_line)
    tour["walkers"] = {3: _stops(SLID)}
    _run(tour)
    assert "beside_host" not in _walks(tour["log"])[2:], tour["log"]
    assert tour["view"]["ended"] != "done", tour["view"]


def test_a_new_press_forgets_the_last_runs_skip(tour):
    tour["walkers"] = {3: _stops(SLID)}
    _run(tour)
    assert tour["view"]["detail_th"] == event_tour.TO_END_TH
    _again(tour)
    tour["walkers"] = {}
    event_tour.STATE["to_end"] = {"from": 2, "to": 6}      # the last run's skip, left behind: the press clears it
    _run(tour)                                           # every walk arrives
    assert tour["view"]["ended"] == "done" and tour["view"]["detail_th"] != event_tour.TO_END_TH
    assert not [s for s in tour["view"]["steps"] if s["text_th"].startswith(event_tour.TO_END_SKIP_TH)]
