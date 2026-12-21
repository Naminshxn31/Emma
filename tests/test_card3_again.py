"""Card 3 pressed again after its walk on to the globe ended short (owner 26 Nov "B C D ทำเลย", review #4: a guest on the
corner for 45 s, or the red stop, and the press walked her BACK to Khun Miki and invited him again). Now
(event_host._meet_fresh): the invitation within MEET_FRESH_S, and nothing walked since but its own walk on, which did not
arrive (or never set out) = on to the globe from where she stands, no second walk in, no second arm up; past the corner
already = not walked back to it (past_points_dropped). Anything else -- the globe reached, another walk since, a stale
invitation, the meet itself cut short -- = the whole meet, as before."""
from __future__ import annotations

import asyncio
import time

from app import event_host, event_tour
from tests.test_card3_meet import _walks, robot  # noqa: F401 -- `robot`: the fixture

GLOBE = (-6.52, 0.37)
CORNER = (-8.1, -0.25)


def _order(log) -> list:
    return [(e[0], e[1]) for e in _walks(log)]


def _presses(*spots, between=None) -> list:
    """Presses in ONE loop, each walk left to end (the fake walk's own end task, ~0.05 s, lives in the loop it was
    started in: a loop per press would cancel it and every walk would stay "walking")."""
    async def go():
        out = []
        for k, spot in enumerate(spots):
            if between is not None:
                between(k)
            out.append(await event_host.go_spot(spot, stops_seen=0))
            await asyncio.sleep(0.15)
        return out
    return asyncio.run(go())


def test_stopped_on_the_way_to_the_globe_the_next_press_walks_on_without_a_second_invitation(robot):  # noqa: F811
    robot["ends"]["beside_globe"] = "stopped"            # a guest on the corner: held, the walk ended short

    def second(k):
        if k == 1:
            assert _order(robot["log"]) == [("walk", "beside_host"), ("gesture", "raise_left_arm"),
                                            ("walk", "beside_globe")]
            robot["ends"]["beside_globe"] = "arrived"
    first, out = _presses("beside_globe", "beside_globe", between=second)
    assert first["ok"] and out["ok"] and out["meet"] == {"ok": True, "skipped": "fresh"}, out
    assert _order(robot["log"]) == [("walk", "beside_host"), ("gesture", "raise_left_arm"), ("walk", "beside_globe"),
                                    ("walk", "beside_globe")]
    last = [e for e in robot["log"] if e[0] == "walk"][-1][2]       # (the tease line rides after it)
    # Khun Miki may still follow her: every turn of the walk on at the watched rate, as after the invitation
    turns = [s for s in last if s.get("glide") or s.get("do") == "turn"]
    assert turns and all(s["w_spin"] == event_tour.TURN_W_SPIN for s in turns), last
    assert any(r.get("phase") == "meet_skipped" for r in robot["rows"])


def test_the_globe_reached_a_press_again_is_the_whole_meet(robot):  # noqa: F811
    assert all(o["ok"] for o in _presses("beside_globe", "beside_globe"))
    assert _order(robot["log"]) == [("walk", "beside_host"), ("gesture", "raise_left_arm"), ("walk", "beside_globe")] * 2


def test_another_walk_since_or_a_stale_invitation_is_the_whole_meet(robot, monkeypatch):  # noqa: F811
    robot["ends"]["beside_globe"] = "stopped"
    _presses("beside_globe", "dock", "beside_globe")                      # staff sent her home in between
    assert _order(robot["log"])[-3:-1] == [("walk", "beside_host"), ("gesture", "raise_left_arm")], _order(robot["log"])
    robot["log"].clear()
    real = time.time

    def later(k):
        if k == 1:                                                         # the walk on stopped, but 400 s on
            monkeypatch.setattr(event_host, "time", type("T", (), {"time": staticmethod(lambda: real() + 400),
                                                                   "monotonic": staticmethod(time.monotonic)}))
    _presses("beside_globe", "beside_globe", between=later)
    assert _order(robot["log"])[-3:-1] == [("walk", "beside_host"), ("gesture", "raise_left_arm")], _order(robot["log"])


def test_the_meet_itself_cut_short_is_no_invitation(robot):  # noqa: F811
    robot["ends"]["beside_host"] = "stopped"             # never reached Khun Miki: nobody was invited

    def again(k):
        if k == 1:
            robot["ends"]["beside_host"] = "arrived"
            robot["log"].clear()
    first, out = _presses("beside_globe", "beside_globe", between=again)
    assert first["ok"] is False and out["ok"]
    assert _order(robot["log"]) == [("walk", "beside_host"), ("gesture", "raise_left_arm"), ("walk", "beside_globe")]


def test_past_the_corner_the_corner_is_not_walked_back_to():
    steps = [{"do": "undock"}, {"glide": [list(CORNER), list(GLOBE)], "speed": 0.6}, {"do": "turn", "face": -178}]
    before = event_host.past_points_dropped(steps, (-8.4, -2.0, 70.0))      # short of the corner: walked as ever
    assert before[1]["glide"] == [list(CORNER), list(GLOBE)]
    after = event_host.past_points_dropped(steps, (-7.3, 0.05, 20.0))       # between the corner and the globe
    assert after[1]["glide"] == [list(GLOBE)] and after[2] == steps[2]
    at = event_host.past_points_dropped(steps, (GLOBE[0] + 0.3, GLOBE[1] + 0.1, 0.0))   # the last point always stays
    assert at[1]["glide"] == [list(GLOBE)]
    assert steps[1]["glide"] == [list(CORNER), list(GLOBE)]                 # pure


def test_a_hand_drive_since_is_a_walk_since(robot, monkeypatch):  # noqa: F811
    """Review 26 Nov: the hand drive makes no Run of event_walk -- driven back near the counter or the dock after a
    short walk on, card 3 again is the whole meet, not a walk to the globe from there."""
    from app import event_drive

    robot["ends"]["beside_globe"] = "stopped"

    def drove(k):
        if k == 1:
            monkeypatch.setattr(event_drive, "driven_within", lambda seconds: True)
            robot["log"].clear()
    _presses("beside_globe", "beside_globe", between=drove)
    assert _order(robot["log"])[:2] == [("walk", "beside_host"), ("gesture", "raise_left_arm")], robot["log"]


def test_the_tease_line_is_not_said_again_on_the_walk_on(robot):  # noqa: F811
    robot["ends"]["beside_globe"] = "stopped"
    _presses("beside_globe", "beside_globe")
    # said once, with the invitation's arm at Khun Miki (owner 27 Nov) -- not over either walk on
    assert [e[1] for e in robot["log"] if e[0] == "say"] == ["first"], robot["log"]
    assert [e for e in robot["log"] if e[0] == "line"] == [], robot["log"]
