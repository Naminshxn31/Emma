"""Card 1 pressable only when she is on the board's map (owner 26 Nov ~11:50: "A ก็ให้เช็คก่อน ถ้าไม่ใช่ก็ไม่สามารถกดได้เลยไหม แล้วก็
ให้ระบบเช็ค จนกว่ามันจะสามารถกดได้"; app/card1_ready.py) -- and only when the walk itself would set out
(event_walk.start_refusal, review 26 Nov #6). That morning on floor 2, floor 1's map still on the board: Q 53, fit 0.12.

* the reading is board_walk's own (MapFit, three frames, the median) against the walk's own bars (Q 40, fit 0.20);
* the shut box: a frame that does not see the room says nothing -- the last good reading stands while she has not moved;
* the tile: not ready (its reason) until a reading passes, measured again in the background on every poll;
* the press: refused before the lights, the screen and the arm's latch are touched;
* off (the default) = nothing of it."""
from __future__ import annotations

import asyncio
import math
import struct
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from app import card1_ready, event_walk
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]

# a square room 6 m across, walls one cell thick, the board's explore-map bytes (<ffIIf, u32 size at 32, int8 from 36)
RES, W, OX = 0.05, 200, -5.0


def _blob() -> bytes:
    cells = np.zeros((W, W), dtype=np.int8)
    lo, hi = int((-3.0 - OX) / RES), int((3.0 - OX) / RES)
    cells[lo, lo:hi + 1] = cells[hi, lo:hi + 1] = cells[lo:hi + 1, lo] = cells[lo:hi + 1, hi] = -100
    head = bytearray(36)
    struct.pack_into("<ffIIf", head, 0, OX, OX, W, W, RES)
    struct.pack_into("<I", head, 32, W * W)
    return bytes(head) + cells.tobytes()


def _ray(x, y, yaw, a) -> float:
    """Distance from (x, y) along the world angle yaw + a to the square's wall."""
    dx, dy = math.cos(yaw + a), math.sin(yaw + a)
    ts = [t for t in ((3.0 - x) / dx if dx > 1e-9 else None, (-3.0 - x) / dx if dx < -1e-9 else None,
                      (3.0 - y) / dy if dy > 1e-9 else None, (-3.0 - y) / dy if dy < -1e-9 else None) if t]
    return min(ts)


def _scan(true_pose, near: float | None = None, gap_deg: float = 0.0) -> dict:
    """The lidar's document as the board sends it: returns of the room's walls from where she REALLY is (or, `near`,
    the box's walls all round at that distance -- but for a door gap of `gap_deg` ahead, through which the room)."""
    x, y, yaw = true_pose
    pts = []
    for k in range(1200):
        a = -math.pi + 2 * math.pi * k / 1200
        boxed = near is not None and not (gap_deg and abs(math.degrees(a)) <= gap_deg / 2)
        pts.append({"angle": a, "distance": near if boxed else _ray(x, y, yaw, a), "valid": True})
    return {"laser_points": pts}


@pytest.fixture
def board(monkeypatch, tmp_path):
    """A board whose pose (`said`) may differ from where she really is (`true`); Q; the lidar; its map; the dock."""
    from app import robot_chassis

    box = {"said": (0.5, 0.2, 0.3), "true": (0.5, 0.2, 0.3), "q": 70, "near": None, "gap": 0.0, "fail": None,
           "dock": "on_dock"}
    monkeypatch.setattr(event_walk, "RUN_DIR", tmp_path / ".run")
    monkeypatch.setattr(settings, "card1_map_check", True)
    monkeypatch.setattr(robot_chassis, "configured", lambda: True)

    async def quality():
        return box["q"]

    async def pose():
        if box["fail"] == "pose":
            raise OSError("no board")
        x, y, yaw = box["said"]
        return {"x": x, "y": y, "yaw": yaw}

    async def raw(method, path):
        return _blob()

    async def request(method, path, payload=None):
        if box["fail"] == "scan":
            return {"laser_points": []}
        return _scan(box["true"], box["near"], box["gap"])

    async def power():
        return {"dockingStatus": box["dock"]}

    monkeypatch.setattr(robot_chassis, "localization_quality", quality)
    monkeypatch.setattr(robot_chassis, "pose", pose)
    monkeypatch.setattr(robot_chassis, "request_raw", raw)
    monkeypatch.setattr(robot_chassis, "request", request)
    monkeypatch.setattr(robot_chassis, "power", power)
    monkeypatch.setattr(card1_ready, "FRAME_GAP_S", 0.0)
    # the event file's dock where the fixture docks her (30 Nov: on the contacts the board's pose must be the dock's --
    # unpinned, the real file's dock (-12.7, -6.5) would hold every reading here as "dock_pose")
    monkeypatch.setattr(card1_ready, "_event_dock", lambda: [0.5, 0.2, math.degrees(0.3)])
    card1_ready.reset()
    yield box
    card1_ready.reset()


def _measure() -> dict:
    return asyncio.run(card1_ready.measure())


# ---- the reading --------------------------------------------------------------------------------------------------

def test_the_fit_is_board_walks_own():
    sys.path.insert(0, str(ROOT / "scripts"))
    import board_walk

    ours, theirs = card1_ready._Fit(_blob()), board_walk.MapFit(_blob())
    assert card1_ready.FIT_TOL_M == board_walk.FIT_TOL_M
    rng = np.random.default_rng(3)
    for _ in range(20):
        pose = (rng.uniform(-2, 2), rng.uniform(-2, 2), rng.uniform(-3, 3))
        pts = rng.uniform(-4, 4, size=(600, 2))
        assert ours.score(pose, pts) == theirs.score(pose, pts)
    assert card1_ready.FRAMES == board_walk.START_FIT_FRAMES
    assert (event_walk.MIN_QUALITY, event_walk.MIN_FIT) == (40, 0.20)


def test_on_the_map_it_passes(board):
    res = _measure()
    assert res["ok"] and res["why"] == "ok" and res["fit"] > 0.9 and res["far"] >= card1_ready.SEE_OUT_MIN, res


def test_the_wrong_floor_or_a_stale_pose_does_not(board):
    board["said"] = (-1.4, 1.1, 1.2)                     # the board's pose is not where she is
    res = _measure()
    assert not res["ok"] and res["why"] == "wrong_map" and res["fit"] < event_walk.MIN_FIT, res
    assert "ไม่ตรงแผนที่ชั้น 1" in card1_ready.why_th(res) and "ตั้งตำแหน่งที่แท่น" in card1_ready.why_th(res)


def test_a_low_q_does_not_even_on_the_map(board):
    board["q"] = 32
    res = _measure()
    assert not res["ok"] and res["why"] == "low_q" and "Q 32" in card1_ready.why_th(res)


def test_in_the_shut_box_the_last_good_reading_stands_while_she_has_not_moved(board):
    assert _measure()["ok"]                              # seen before the box's door shut
    board["near"] = 0.5                                  # the box all round: nothing of the room
    res = _measure()
    assert res["ok"] and res["why"] == "ok_last" and res["far"] == 0, res
    board["said"] = (0.9, 0.2, 0.3)                      # the board says she moved 0.4 m since ...
    board["dock"] = "not_on_dock"                        # ... and she is off the dock: not her reading
    board["near"] = 0.8                                  # ... and the box does not look as it did (she really moved)
    res = _measure()
    assert not res["ok"] and res["why"] == "blind_moved" and "เปิดประตูกล่อง" in card1_ready.why_th(res)
    assert "ขยับ" in card1_ready.why_th(res)


# ---- the shut box, remembered (app/box_view.py; owner 27 Nov: "อาจจะต้องให้มันจำตำแหน่งในกล่องนะ ... จนกว่างานจะเริ่มมันจะ
# อยู่ในกล่อง") ---------------------------------------------------------------------------------------------------------

def test_the_shut_box_is_learned_and_seen_again_however_the_boards_pose_jumps(board):
    """27 Nov: the dock had no power (not_on_dock) -- a jump of the board's pose in the box (0.14-0.22 m) used to blind
    card 1 until the door was opened. The shut box seen as remembered = she has not moved in it."""
    from app import box_view

    assert _measure()["ok"]                              # the room seen (the door open)
    board["near"] = 0.5
    board["dock"] = "not_on_dock"
    res = _measure()
    assert res["ok"] and res["why"] == "ok_last" and box_view.view() is not None, res
    board["said"] = (0.72, 0.2, 0.3)                     # the box's jump: 0.22 m, off the dock's contacts
    res = _measure()
    assert res["ok"] and res["why"] == "ok_box" and res["box"] >= box_view.MATCH_MIN, res


def test_after_a_reboot_the_remembered_box_says_press_the_dock_pose(board):
    from app import box_view

    assert _measure()["ok"]
    board["near"] = 0.5
    assert _measure()["why"] == "ok_last"
    card1_ready.reset()
    box_view.reset()                                     # (a server restart: both read back from disk)
    board["said"] = (-1.3, 1.6, 2.0)                     # the board's stale pose after a reboot
    res = _measure()
    assert not res["ok"] and res["why"] == "box_pose", res
    assert "ตั้งตำแหน่งที่แท่น" in card1_ready.why_th(res) and "ไม่ต้องเปิดกล่อง" in card1_ready.why_th(res)


def test_a_box_that_does_not_look_as_remembered_is_not_her_place(board):
    from app import box_view

    assert _measure()["ok"]
    board["near"] = 0.5
    assert _measure()["why"] == "ok_last"
    box_view.learn(box_view._near([[0.9 * math.cos(a), 0.9 * math.sin(a)] for a in np.linspace(-3, 3, 400)]),
                   [0.5, 0.2, 0.3], at=time.time() + 5)  # (another box remembered)
    board["said"] = (0.95, 0.2, 0.3)
    board["dock"] = "not_on_dock"
    res = _measure()
    assert not res["ok"] and res["why"] == "blind_moved", res


def test_the_box_match_counts_returns_within_a_few_cm():
    from app import box_view

    ring = [[0.5 * math.cos(a), 0.35 * math.sin(a)] for a in np.linspace(-math.pi, math.pi, 600)]
    assert box_view.learn(ring, [0.0, 0.0, 0.0])
    assert box_view.match(ring) == 1.0
    shifted = [[x + 0.02, y] for x, y in ring]
    assert box_view.match(shifted) >= box_view.MATCH_MIN
    moved = [[x + 0.15, y] for x, y in ring]
    assert box_view.match(moved) < box_view.MATCH_MIN
    assert box_view.match([[3.0, 0.0]] * 100) is None      # nothing near: no word
    assert not box_view.learn([[0.1, 0.0]] * 10, [0, 0, 0])  # too few returns to be a box


def test_a_box_moved_with_her_in_it_is_learned_again_where_she_is(board, monkeypatch):
    """Review 27 Nov (probe boxmove_probe_r3): the box moved ~1 m with her in it looks the same from inside. Staff set
    the pose at the new place (the room seen: a good reading there), shut the door -- the tile said "box_pose", its
    button put the OLD pose back, then "ok_box" on it: the board at (0.5, 0.2), she at (1.2, -0.5). Now a newer good
    reading elsewhere that she has not moved from wins: the view is learned again there.
    (30 Nov: the pose set right at B is the dock re-learnt there -- "วัดแท่นใหม่", the only way the event file's dock
    moves -- or the dock check holds every reading at B as "dock_pose", which is right for a moved box with A's dock.)"""
    from app import box_view

    assert _measure()["ok"]                              # door open at A
    board["near"] = 0.5
    assert _measure()["why"] == "ok_last"                # door shut at A: the view learned there
    assert box_view.view()["pose"][:2] == [0.5, 0.2]
    board["near"] = None
    board["true"] = board["said"] = (1.2, -0.5, 0.3)     # moved with her in it, the door open, the pose set right
    res = _measure()
    assert not res["ok"] and res["why"] == "dock_pose", res   # the event file's dock still A's
    monkeypatch.setattr(card1_ready, "_event_dock", lambda: [1.2, -0.5, math.degrees(0.3)])   # re-learnt at B
    assert _measure()["ok"]
    board["near"] = 0.5                                  # door shut at B
    res = _measure()
    assert res["ok"] and res["why"] == "ok_last", res
    assert box_view.view()["pose"][:2] == [1.2, -0.5]    # the view is B's now
    res = _measure()
    assert res["ok"] and res["why"] == "ok_box", res     # ... and seen again as B's


def test_out_on_the_floor_and_home_again_the_view_stands(board):
    """...but a newer good reading out on the floor (card 1 walked her round, then home to the box) is not a moved box:
    she has moved since that reading, and the box seen as remembered at the board's pose is hers."""
    assert _measure()["ok"]
    board["near"] = 0.5
    assert _measure()["why"] == "ok_last"                # the view at A
    board["near"], board["dock"] = None, "not_on_dock"
    board["true"] = board["said"] = (-1.5, 1.0, 2.0)     # out on the floor: a good reading there
    assert _measure()["ok"]
    board["true"] = board["said"] = (0.5, 0.2, 0.3)      # home, the door shut at once
    board["near"], board["dock"] = 0.5, "on_dock"
    res = _measure()
    assert res["ok"] and res["why"] == "ok_box", res


def test_the_box_view_asks_the_boards_q_as_the_room_does(board):
    """The box view stands in for the lidar's fit (a shut box cannot give it), never for the board's own Q (review
    27 Nov): under the walk's bar = not ready, and the way out is the room seen."""
    assert _measure()["ok"]
    board["near"] = 0.5
    assert _measure()["why"] == "ok_last"
    board["q"] = 31
    res = _measure()
    assert not res["ok"] and res["why"] == "box_low_q", res
    assert "Q 31" in card1_ready.why_th(res) and "เปิดประตูกล่อง" in card1_ready.why_th(res)


def test_nothing_is_learned_while_she_is_known_out_of_the_box(board, monkeypatch):
    """Review 27 Nov: after card 1 a frame "blind" out on the floor (people all round her) is no box to remember."""
    from app import box_view, event_box

    monkeypatch.setattr(event_box, "out_known", lambda: True)
    assert _measure()["ok"]
    board["near"] = 0.5
    res = _measure()
    assert res["ok"] and res["why"] == "ok_last" and box_view.view() is None, res


def _rect(turn_deg: float = 0.0, w: float = 0.9, d: float = 1.0, cx: float = 0.15, cy: float = -0.05):
    """Her-frame returns of a w x d box round her (her centre at (cx, cy) in it), she turned `turn_deg` in it."""
    t = math.radians(turn_deg)
    pts = []
    for k in range(1200):
        a = -math.pi + 2 * math.pi * k / 1200
        dx, dy = math.cos(a + t), math.sin(a + t)
        ts = [v for v in ((d / 2 - cx) / dx if dx > 1e-9 else None, (-d / 2 - cx) / dx if dx < -1e-9 else None,
                          (w / 2 - cy) / dy if dy > 1e-9 else None, (-w / 2 - cy) / dy if dy < -1e-9 else None) if v]
        r = min(ts)
        pts.append([r * math.cos(a), r * math.sin(a)])
    return pts


def test_a_box_seen_turned_is_not_the_box_as_remembered():
    """Review 27 Nov: on the robot a 5 deg turn still matched 0.95 (the returns slide along the walls). The turn is read
    now (box_view.turn_of) and more than MATCH_TURN_DEG is not the box as remembered."""
    from app import box_view

    assert box_view.learn(_rect(), [0.0, 0.0, 0.0])
    same = box_view.seen([_rect(0.0)] * 3)
    assert same["same"] and abs(same["turn"]) <= 0.5, same
    turned = box_view.seen([_rect(5.0)] * 3)
    assert turned["match"] >= box_view.MATCH_MIN, turned  # the share alone would have passed it
    assert not turned["same"] and 4.0 <= turned["turn"] <= 6.0, turned
    assert box_view.seen([_rect(-5.0)] * 3)["turn"] <= -4.0
    assert box_view.seen([_rect(1.0)] * 3)["same"]       # a degree: the same box
    # a round box cannot show a turn: the share decides, as before (the fixture's box above)
    ring = [[0.5 * math.cos(a), 0.5 * math.sin(a)] for a in np.linspace(-math.pi, math.pi, 600)]
    assert box_view.learn(ring, [0.0, 0.0, 0.0])
    assert box_view.turn_of(ring) == 0.0 and box_view.seen([ring])["same"]


def test_in_the_shut_box_a_jump_of_the_boards_pose_on_the_dock_is_not_a_move(board):
    """Review 26 Nov: in the box the board's pose jumps 0.14-0.22 m along the dock's line with nobody moving her
    (CHANGELOG 23 Nov; floor_sim BOX_JUMP 0.18) -- on the dock then and now, the last good reading stands."""
    assert _measure()["ok"]
    board["near"] = 0.5
    board["said"] = (0.68, 0.2, 0.3)                     # 0.18 m along, on the dock still
    res = _measure()
    assert res["ok"] and res["why"] == "ok_last", res


def test_on_the_dock_both_times_is_no_pass_for_a_pose_far_off(board, monkeypatch):
    """Review 27 Nov #1 (probed): after a reboot the board's pose is stale (27 Nov 09:4x: 1.6 m off the dock) and the
    dock's contacts still read on_dock -- "docked both times" alone said ok_last, and the shut box's view was learned
    at that wrong pose. Only the box's own jump passes (box_view.BOX_POSE_M), or both readings near the event dock."""
    from app import box_view

    monkeypatch.setattr(card1_ready, "_event_dock", lambda: None)
    assert _measure()["ok"]                              # the room seen at (0.5, 0.2), on the dock
    board["near"] = 0.5                                  # the door shut
    board["said"] = (1.5, -0.6, 0.3)                     # the board's stale pose: 1.3 m off, the contacts on_dock
    res = _measure()
    assert not res["ok"] and res["why"] == "blind_moved", res
    assert box_view.view() is None                       # nothing learned at the wrong pose
    board["said"] = (0.75, 0.2, 0.3)                     # a jump of the box's own size (0.25 m): the reading stands
    assert _measure()["why"] == "ok_last"


def test_on_the_dock_both_times_near_the_event_dock_passes_a_bigger_jump(board, monkeypatch):
    monkeypatch.setattr(card1_ready, "_event_dock", lambda: [0.5, 0.2, math.degrees(0.3)])
    board["said"] = board["true"] = (0.3, 0.2, 0.3)
    assert _measure()["ok"]                              # the room seen 0.2 m short of the dock
    board["near"] = 0.5
    board["said"] = (0.72, 0.2, 0.3)                     # 0.42 m on -- both near the event file's dock
    assert _measure()["why"] == "ok_last"
    monkeypatch.setattr(card1_ready, "_event_dock", lambda: [-2.0, 1.0, 0.0])
    card1_ready.reset()
    from app import box_view

    box_view.reset()
    (event_walk.RUN_DIR / box_view.FILE).unlink()
    assert _measure()["why"] == "blind_moved"            # the dock elsewhere: 0.42 m is no jump of the box's


# ---- on the dock's contacts, the dock's pose (owner 30 Nov evening, the second show: "รอบ 2 หุ่นเดินไปชนจุดพื้นนูน") -----

SHOW2_DOCK = [-12.668, -6.506, -16.6]                    # the event file's (re-learnt) dock that day


def test_the_second_shows_stale_pose_on_the_dock_is_off_and_the_days_good_starts_are_not(monkeypatch):
    """The board's pose on the contacts before card 1 of the second show, against the dock's: 7.8 deg turned, 11 cm
    aside, 17.5 cm deep -- and the day's starts that walked the same line without touching (00:37, 08:00, 08:46,
    14:35: walk pictures 20261130-*-event-forward, their first frame)."""
    monkeypatch.setattr(card1_ready, "_event_dock", lambda: list(SHOW2_DOCK))
    off = card1_ready.dock_off((-12.804, -6.350, -0.426), True)
    assert off is not None and off["turn_deg"] == pytest.approx(-7.8, abs=0.15), off
    assert off["aside_m"] == pytest.approx(0.111, abs=0.01) and off["along_m"] == pytest.approx(-0.175, abs=0.01), off
    for x, y, deg in ((-12.646, -6.511, -17.3), (-12.637, -6.480, -14.4), (-12.684, -6.567, -15.9),
                      (-12.746, -6.469, -15.5)):
        assert card1_ready.dock_off((x, y, math.radians(deg)), True) is None, (x, y, deg)
    # off the contacts (or not known), or no dock: it says nothing
    assert card1_ready.dock_off((-12.804, -6.350, -0.426), False) is None
    assert card1_ready.dock_off((-12.804, -6.350, -0.426), None) is None
    monkeypatch.setattr(card1_ready, "_event_dock", lambda: None)
    assert card1_ready.dock_off((-12.804, -6.350, -0.426), True) is None


def test_on_the_dock_a_pose_turned_off_the_docks_is_held_though_the_lidar_passes_it(board):
    """The second show's case: in a crowd the lidar's fit cannot tell (it passed), the board's pose against the dock's
    can. Her pose and the board's agree here (the fit passes at it) -- turned 7.8 deg from the event file's dock on its
    contacts = not ready, with the button to press; never kept as the last good reading."""
    turned = (0.5, 0.2, 0.3 - math.radians(7.8))
    board["said"] = board["true"] = turned
    res = _measure()
    assert not res["ok"] and res["why"] == "dock_pose" and res["passed"] == "ok", res
    assert res["fit"] > 0.9 and res["dock_off"]["turn_deg"] == pytest.approx(-7.8, abs=0.1), res
    text = card1_ready.why_th(res)
    assert "ตั้งตำแหน่งที่แท่น" in text and "7.8°" in text and "พื้นนูน" in text, text
    assert card1_ready._last_ok() is None                # a stale pose on the dock is no last good reading
    board["dock"] = "not_on_dock"                        # off the contacts: nothing known of where the dock is
    assert _measure()["why"] == "ok"
    board["dock"] = "on_dock"
    board["said"] = board["true"] = (0.5, 0.2, 0.3 - math.radians(2.0))   # 2 deg: the day's docking, it passes
    assert _measure()["why"] == "ok"


def test_with_the_door_shut_the_last_good_reading_does_not_pass_a_pose_turned_off_the_dock(board):
    """The shut box (ok_last / ok_box) is not a way round it: the board's pose turned on the dock after the door shut
    (a reboot, a pose jump) is held too."""
    assert _measure()["ok"]                              # seen with the door open, on the dock's pose
    board["near"] = 0.5
    assert _measure()["why"] == "ok_last"
    board["said"] = (0.5, 0.2, 0.3 + math.radians(6.0))  # the board's heading 6 deg off, she has not moved
    res = _measure()
    assert not res["ok"] and res["why"] == "dock_pose" and res["passed"] in ("ok_last", "ok_box"), res
    board["said"] = (0.68, 0.2, 0.3)                     # the box's own jump along the dock's line: still passes
    assert _measure()["ok"]


def test_a_change_of_the_tiles_word_is_a_turnlog_row(board, monkeypatch):
    from app import turnlog

    rows = []
    monkeypatch.setattr(turnlog, "record", lambda event, **kw: rows.append((event, kw)))

    async def go():
        first = await card1_ready.measure()
        card1_ready.STATE["result"] = first
        card1_ready.STATE["result"] = await card1_ready.measure()   # the same word: no row
        board["said"] = board["true"] = (0.5, 0.2, 0.3 - math.radians(7.8))
        return await card1_ready.measure()

    last = asyncio.run(go())
    mine = [kw for ev, kw in rows if ev == "card1_ready"]
    assert [r["why"] for r in mine] == ["ok", "dock_pose"], mine
    assert mine[-1]["dock_off"] == last["dock_off"] and mine[-1]["docked"] is True


def test_a_low_q_on_the_first_shut_box_reading_is_not_ok_last(board):
    """Review 27 Nov #1 (probed): Q 20 on the first reading with the door shut said "ok_last" (and learned the view).
    The last good reading stands in for the lidar's fit, never for the board's own Q."""
    from app import box_view

    assert _measure()["ok"]
    board["near"] = 0.5
    board["q"] = 20
    res = _measure()
    assert not res["ok"] and res["why"] == "last_low_q", res
    assert "Q 20" in card1_ready.why_th(res) and "เปิดประตูกล่อง" in card1_ready.why_th(res)
    assert box_view.view() is None                       # nothing learned on it
    board["q"] = 70
    assert _measure()["why"] == "ok_last"


def test_the_last_good_reading_outlives_a_server_restart(board):
    assert _measure()["ok"]
    card1_ready.reset()                                  # the server restarted, the box shut meanwhile
    board["near"] = 0.5
    res = _measure()
    assert res["ok"] and res["why"] == "ok_last", res
    card1_ready.reset()
    import json
    path = event_walk.RUN_DIR / card1_ready.LAST_OK_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["at"] -= card1_ready.LAST_OK_MAX_S + 1           # too old to believe
    path.write_text(json.dumps(doc), encoding="utf-8")
    # the shut box learned meanwhile (app/box_view.py, 27 Nov) outlives it: she is waiting in the box until the event
    res = _measure()
    assert res["ok"] and res["why"] == "ok_box", res
    from app import box_view

    (event_walk.RUN_DIR / box_view.FILE).unlink()
    box_view.reset()
    card1_ready.reset()
    assert _measure()["why"] == "blind"                  # no reading and no box remembered: the door open for 5 s


def test_the_room_through_a_gap_of_the_box_is_judged_on_its_far_returns(board):
    """The box's own walls are not on the map: a door gap that shows the room passes on the room's walls."""
    board["near"], board["gap"] = 0.5, 70.0
    res = _measure()
    assert res["far"] >= card1_ready.SEE_OUT_MIN and res["fit"] < event_walk.MIN_FIT and res["fit_far"] > 0.9, res
    assert res["ok"] and res["why"] == "ok"
    board["said"] = (-1.4, 1.1, 1.2)                     # ... and the wrong floor through the same gap still fails
    res = _measure()
    assert not res["ok"] and res["why"] == "wrong_map", res


def test_out_of_the_box_readings_only_seldom(board, monkeypatch):
    """Review 26 Nov: no three scans every 3 s for nothing once she is out. 27 Nov: but never NO reading -- after a server
    restart the tile said "checking" for ever and card 1 was not pressable for the next round."""
    from app import event_box

    monkeypatch.setattr(event_box, "out_known", lambda: True)

    async def go():
        first = card1_ready.status()                     # no reading at all (a restart): one is started
        task = card1_ready.STATE.get("task")
        await task
        res = card1_ready.status()
        again = card1_ready.STATE.get("task")            # the same, done: none new 3 s on
        card1_ready.STATE["result"]["at_m"] -= card1_ready.CHECK_EVERY_S + 0.1
        card1_ready.status()
        within = card1_ready.STATE.get("task") is again
        card1_ready.STATE["result"]["at_m"] -= card1_ready.OUT_OF_BOX_EVERY_S
        card1_ready.status()
        later = card1_ready.STATE.get("task") is not again
        return first, task, res, within, later
    first, task, res, within, later = asyncio.run(go())
    assert first["why"] == "checking" and task is not None and res["ok"] is True
    assert within and later


def test_in_the_shut_box_with_no_reading_before_it_is_not_pressable(board):
    board["near"] = 0.5
    res = _measure()
    assert not res["ok"] and res["why"] == "blind", res


def test_no_board_or_no_lidar_is_not_pressable(board):
    board["fail"] = "pose"
    assert _measure()["why"] == "no_board"
    board["fail"] = "scan"
    assert _measure()["why"] == "no_scan"


# ---- the tile's reading: in the background, never awaited, again and again ----------------------------------------

def test_off_is_nothing(monkeypatch):
    monkeypatch.setattr(settings, "card1_map_check", False)
    assert card1_ready.status() is None
    assert asyncio.run(card1_ready.press_check()) is None
    from app import event_tour

    assert event_tour._place_why() == []


def test_the_tile_waits_for_a_reading_then_follows_it(board):
    async def go():
        first = card1_ready.status()
        assert first == {"ok": None, "why": "checking"}
        assert card1_ready.why_th(first) == card1_ready.WHY_TH["checking"]
        await card1_ready.STATE["task"]
        good = card1_ready.status()
        assert good["ok"], good
        board["said"] = (-1.4, 1.1, 1.2)                 # carried / the wrong floor: the next reading says so
        card1_ready.STATE["result"]["at_m"] -= card1_ready.CHECK_EVERY_S + 0.1
        card1_ready.status()
        await card1_ready.STATE["task"]
        return card1_ready.status()
    res = asyncio.run(go())
    assert not res["ok"] and res["why"] == "wrong_map"


def test_not_measured_while_she_walks(board, monkeypatch):
    monkeypatch.setattr(event_walk, "walking", lambda: True)

    async def go():
        card1_ready.status()
        return card1_ready.STATE.get("task")
    assert asyncio.run(go()) is None


def test_the_press_measures_again_when_the_reading_is_old(board):
    async def go():
        card1_ready.STATE["result"] = {"ok": True, "why": "ok", "at": time.time() - 60, "at_m": time.monotonic() - 60}
        board["said"] = (-1.4, 1.1, 1.2)
        return await card1_ready.press_check()
    res = asyncio.run(go())
    assert not res["ok"] and res["why"] == "wrong_map"


# ---- the walk's own refusals, the same as event_walk.start's ------------------------------------------------------

@pytest.mark.parametrize("why", ["pose_busy", "hand_drive", "no_face", "low_battery", "stop_latched"])
def test_start_refusal_is_starts_own(monkeypatch, why):
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(event_walk, "walking", lambda: False)
    monkeypatch.setattr(event_walk, "pose_busy", lambda: why == "pose_busy")
    monkeypatch.setattr(event_walk, "_other_walker", lambda: False)
    monkeypatch.setattr(event_walk, "_hand_driving", lambda: why == "hand_drive")   # review 27 Nov #8
    monkeypatch.setattr(event_walk, "_faces", lambda: why != "no_face")
    monkeypatch.setattr(event_walk, "_app_latched", lambda: why == "stop_latched")
    monkeypatch.setattr(event_walk, "health_view", lambda: {"low_battery": why == "low_battery"})
    assert event_walk.start_refusal() == why
    out = asyncio.run(event_walk.start("x", "x", [{"to": [1.0, 1.0]}], dock=None))
    assert out["ok"] is False and out["error"] == why, out


# ---- the press: refused before anything of the room ---------------------------------------------------------------

def test_card_1s_press_is_refused_before_the_lights_the_screen_and_the_latch(board, monkeypatch):
    from app import ceremony_reveal, event_box, event_host, event_tour

    board["said"] = (-1.4, 1.1, 1.2)                     # floor 2, floor 1's map
    touched = []
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(event_host, "scene", lambda sid: {"id": "debut", "walk_out_of_box": True, "forward_m": 1.3})
    monkeypatch.setattr(event_box, "armed", lambda: True)
    monkeypatch.setattr(event_box, "press", lambda *a, **k: touched.append("latch") or True)
    monkeypatch.setattr(ceremony_reveal, "ready", lambda: (True, None))
    monkeypatch.setattr(event_walk, "start_refusal", lambda **k: None)

    async def lights(name, cap=None):
        touched.append("lights")
        return 0.1, True
    monkeypatch.setattr(event_tour, "lights_first", lights)
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: touched.append("lights") or True)
    out = asyncio.run(event_tour.begin_ceremony("debut", order={"gen": 1, "key": "k", "mark": {}, "stops": None}))
    assert out["ok"] is False and out["error"] == "card1_wrong_map", out
    assert "ไม่ตรงแผนที่ชั้น 1" in out["error_th"] and touched == []
    # the walk's own refusal (review #6), before the lights too
    monkeypatch.setattr(event_walk, "start_refusal", lambda **k: "pose_busy")
    out = asyncio.run(event_tour.begin_ceremony("debut", order={"gen": 1, "key": "k", "mark": {}, "stops": None}))
    assert out["ok"] is False and out["error"] == "pose_busy" and touched == []


@pytest.fixture
def pressing(monkeypatch, tmp_path):
    """Card 1's press with its lidar reading faked (`answer`, and `during`: what lands while it is awaited), no curtain,
    no screen, no lights; the walk not run (`ran` says what it would have found)."""
    from app import event_box, event_host, event_tour

    monkeypatch.setattr(event_walk, "RUN_DIR", tmp_path / ".run")
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(settings, "card1_map_check", True)
    monkeypatch.setattr(settings, "card1_curtain_close_s", 0.0)
    monkeypatch.setattr(settings, "event_tour", False)
    monkeypatch.setattr(settings, "ceremony_lights", "")
    monkeypatch.setattr(event_host, "scene", lambda sid: {"id": "debut", "walk_out_of_box": True, "forward_m": 1.3})
    state = {"during": None, "answer": {"ok": True, "why": "ok"}, "refusals": [None], "ran": {}}

    def refusal(**k):
        return state["refusals"].pop(0) if len(state["refusals"]) > 1 else state["refusals"][0]

    async def press_check():
        await asyncio.sleep(0.02)                        # the lidar's reading (1-6 s on the robot)
        if state["during"] is not None:
            state["landed"] = state["during"]()
        return state["answer"]

    async def run(seq, sc):
        state["ran"].update(boxed=event_walk._boxed([{"forward": 1.3, "short_ok": False, "label": "x"}]),
                            pending=event_box.pending())

    monkeypatch.setattr(event_walk, "start_refusal", refusal)
    monkeypatch.setattr(card1_ready, "press_check", press_check)
    monkeypatch.setattr(event_tour, "_ceremony_run", run)
    event_box.reset()
    event_tour.reset()
    event_box.arm("ceremony_tick")
    yield state
    event_tour.reset()
    event_box.reset()


def _press_card_1() -> dict:
    from app import event_tour

    async def go():
        out = await event_tour.begin_ceremony("debut", order={"gen": 1, "key": "k", "mark": None, "stops": None},
                                              without_screen=True)
        await asyncio.sleep(0.05)
        return out
    return asyncio.run(go())


def test_staffs_out_of_the_box_waits_for_card_1s_press(pressing):
    """Review 27 Nov #2 (probed): "หุ่นออกจากกล่องแล้ว" while the press awaited the lidar's reading disarmed the box --
    and the press went on, its walk out no longer the box's single use. Now staff's word waits for the press."""
    from app import event_box, event_host

    pressing["during"] = event_host.box_clear
    out = _press_card_1()
    assert pressing["landed"]["ok"] is False and pressing["landed"]["error"] == "walking", pressing["landed"]
    assert out["ok"] is True, out
    assert pressing["ran"]["pending"] is True            # the arm used by THIS press
    assert not event_box.armed()


def test_staffs_in_the_box_waits_for_card_1s_press_too(pressing):
    from app import event_box, event_host

    pressing["during"] = lambda: event_host.box_arm("ceremony_tick")
    out = _press_card_1()
    assert pressing["landed"]["ok"] is False and pressing["landed"]["error"] == "walking", pressing["landed"]
    assert out["ok"] is True and not event_box.armed()   # used once, never armed again under the press


def test_an_arm_used_meanwhile_refuses_the_press_before_anything_of_the_room(pressing, monkeypatch):
    """...and whatever used the arm during those awaits (another press of the walk out), the press reads the answer of
    its own use of it: refused, nothing of the room touched -- it used to be ignored, and the walk out went on."""
    from app import event_box, event_tour

    touched = []
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: touched.append(name) or True)
    pressing["during"] = lambda: event_box.press("event_card", 1.3)
    out = _press_card_1()
    assert out["ok"] is False and out["error"] == "not_armed", out
    assert touched == [] and pressing["ran"] == {} and not event_tour.active()


def test_the_walks_own_refusal_is_asked_again_after_the_lidars_reading(pressing, monkeypatch):
    """A lidar search (the morning card's "ตรวจอีกครั้ง"), a walk, the app's latch -- come while the lidar was read: the
    press is refused there, the arm unused."""
    from app import event_box, event_tour

    touched = []
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: touched.append(name) or True)
    pressing["refusals"] = [None, "pose_busy"]
    out = _press_card_1()
    assert out["ok"] is False and out["error"] == "pose_busy", out
    assert event_box.armed() and touched == [] and pressing["ran"] == {}


def test_a_curtain_that_sent_nothing_gives_the_arm_back(pressing, monkeypatch):
    from app import event_box, event_tour

    async def curtain():
        return {"ok": False, "error": "curtain_failed", "error_th": "x"}
    monkeypatch.setattr(event_tour, "_curtain_send", curtain)
    out = _press_card_1()
    assert out["ok"] is False and out["error"] == "curtain_failed"
    assert event_box.armed() and not event_box.pending() and not event_tour.pressing()


def test_the_tiles_view_holds_card_1_on_it(board, monkeypatch):
    from app import event_host, event_tour

    monkeypatch.setattr(event_host, "scene", lambda sid: {"id": "debut", "walk_out_of_box": True, "forward_m": 1.3})
    monkeypatch.setattr(event_walk, "start_refusal", lambda **k: "low_battery")
    card1_ready.STATE["result"] = {"ok": False, "why": "wrong_map", "q": 53, "fit": 0.12, "min_q": 40, "min_fit": 0.2,
                                   "at": time.time(), "at_m": time.monotonic()}
    view = event_tour.ceremony_view("debut", {"reveal": (True, None)})
    assert not view["ready"] and view["place_th"]
    assert event_walk.REASONS_TH["low_battery"] in view["place_th"]
    # 1 Dec ~16:05 (owner: "กดไม่ได้รีบแก้เลย"): the board's map check is no longer the tiles' gate -- said apart
    # (`map_th`) and as a warning; the automatic press refuses on it (card1_ready.press_check)
    assert "0.12" not in view["place_th"] and "0.12" in view["map_th"]
    assert any("0.12" in w for w in view["warn_th"])
    monkeypatch.setattr(settings, "card1_map_check", False)
    view = event_tour.ceremony_view("debut", {"reveal": (True, None)})
    assert view["place_th"] is None


# ---- the cards page: card 1's tile held on `place_th` even before its in-box tick ----------------------------------

from tests.test_ceremony_cards import (_globe_done, _in_box, _not_armed, _owners_cards, _ready,  # noqa: E402,F401
                                       real_order)
from tests.test_event_order_page import Page, _state, chromium  # noqa: E402,F401 -- `chromium`: the fixture

PLACE = "เลเซอร์ไม่ตรงแผนที่ชั้น 1 (0.12 ต้องได้ 0.20) — หุ่นอยู่ผิดชั้น หรือตำแหน่งในบอร์ดค้าง: เข็นหุ่นเข้าแท่นแล้วกด 'ตั้งตำแหน่งที่แท่น'"


def _with_place(order: dict, opening, place) -> dict:
    for sc in order["scenes"]:
        for st in sc["steps"]:
            if (sc["n"], st["i"]) == tuple(opening):
                st.setdefault("opening", {})["place_th"] = place
    return order


def test_card_1_the_gamepads_way_does_not_take_the_map_check(pressing):
    """1 Dec ~15:20 (owner via chat 17: "กดการ์ด 1 แบบใช้จอยให้มันเดินตรงออกเลยได้ไหม ที่เหลือบังคับจอยเอง"): after the
    ceremony's crowd the board's pose sat 1.2 m / -34 deg off the dock and card1_ready refused card 1 (`dock_pose`). The
    gamepad's way walks only the straight walk out of the box (no map, no line_deg): its press skips card1_ready; the
    automatic card still takes it."""
    from app import event_box, event_tour

    pressing["answer"] = {"ok": False, "why": "dock_pose", "dock_off": {"turn_deg": -34.3, "aside_m": 1.23}}

    async def go(hand):
        out = await event_tour.begin_ceremony("debut", order={"gen": 1, "key": "k", "mark": None, "stops": None},
                                              without_screen=True, hand_after_out=hand)
        await asyncio.sleep(0.05)
        return out

    out = asyncio.run(go(False))                         # the automatic card: refused as before, the arm kept
    assert out["ok"] is False and out["error"] == "card1_dock_pose", out
    assert event_box.armed() and pressing["ran"] == {}
    out = asyncio.run(go(True))                          # the gamepad's way: out of the box
    assert out["ok"] is True, out
    assert pressing["ran"]["pending"] is True and event_tour.STATE["hand_after_out"] is True


def test_card_1_the_gamepads_way_still_takes_the_walks_own_refusal(pressing):
    from app import event_tour

    pressing["refusals"] = ["pose_busy"]
    out = asyncio.run(event_tour.begin_ceremony("debut", order={"gen": 1, "key": "k", "mark": None, "stops": None},
                                                without_screen=True, hand_after_out=True))
    assert out["ok"] is False and out["error"] == "pose_busy", out


def test_the_opening_view_says_the_map_check_apart(monkeypatch):
    """The cards page's gamepad tile is pressable when card1_ready's words are its one reason (`map_th`); a press of that
    tile (`hand_press`) does not count them."""
    from app import event_box, event_host, event_tour

    monkeypatch.setattr(settings, "card1_map_check", True)
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(settings, "event_tour", False)
    monkeypatch.setattr(event_walk, "start_refusal", lambda **k: None)
    monkeypatch.setattr(event_host, "scene", lambda sid: {"id": "debut", "walk_out_of_box": True, "forward_m": 1.3})
    monkeypatch.setattr(card1_ready, "status", lambda: {"ok": False, "why": "dock_pose",
                                                        "dock_off": {"turn_deg": -34.3, "aside_m": 1.23}})
    event_tour.reset()
    event_box.reset()
    event_box.arm("ceremony_tick")
    try:
        ctx = {"reveal": (True, None)}
        auto = event_tour.ceremony_view("debut", ctx, without_screen=True)
        # (1 Dec ~16:05: the tiles are not held on it -- the automatic press refuses on it, a warning says it)
        assert auto["ready"] is True and auto["map_th"] and auto["place_th"] is None, auto
        assert any(auto["map_th"] in w for w in auto["warn_th"])
        hand = event_tour.ceremony_view("debut", ctx, without_screen=True, hand_press=True)
        assert hand["ready"] is True and hand["place_th"] is None, hand
    finally:
        event_box.reset()
        event_tour.reset()


# (before the Chromium test: its sync Playwright leaves a loop running in this thread for the module)
def test_card_one_is_held_on_where_she_stands_before_its_tick_and_lets_go_when_it_passes(real_order, chromium):  # noqa: F811
    not_armed = _not_armed(real_order)
    opening = _owners_cards()[1]               # card 1 = the page's second tile since 30 Nov (the globe's clip first)
    page = Page(chromium, _state(_with_place(_globe_done(_ready(real_order, **{"%d_%d" % opening: not_armed})), opening,
                                             PLACE)), mode=None)
    try:
        card = page.page.locator("#card-2")
        assert card.is_disabled() and "unready" in card.get_attribute("class")
        assert "ยังไม่พร้อม: " + PLACE in page.text("#card-2")
        page.page.click("#card-2", force=True)
        page.page.wait_for_timeout(200)
        assert page.sent == []                                             # nothing pressed, not even the tick
        # the next reading passes (pose set at the dock): the card as before -- two taps, the tick then the opening
        page.redraw(_state(_with_place(_globe_done(_ready(real_order, **{"%d_%d" % opening: not_armed})), opening, None)))
        assert not card.is_disabled() and "ยืนยันหุ่นอยู่ในกล่อง" in page.text("#card-2")
    finally:
        page.close()
