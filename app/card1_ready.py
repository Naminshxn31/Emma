"""Card 1 pressable only when she is where the board's map says (owner 26 Nov ~11:50: "A ก็ให้เช็คก่อน ถ้าไม่ใช่ก็ไม่สามารถ
กดได้เลยไหม แล้วก็ให้ระบบเช็ค จนกว่ามันจะสามารถกดได้"; review 26 Nov #1).

Measured on floor 2 that morning with floor 1's map still on the board: Q 53 (over the walk's bar of 40) and the lidar's
fit 0.12-0.13 (under its 0.20). Card 1's walk out of the box is not map-gated (she is in the box), so the wrong floor was
only caught at the box's mouth -- after the lights went off, the music, the screen, and 1.3 m walked. Now the same two
numbers the walk's own gates read (event_walk.MIN_QUALITY, MIN_FIT; board_walk's MapFit, copied here as `_Fit`: three
frames, the median) are measured in the background every CHECK_EVERY_S while a staff page polls, and the card is not
ready until they pass; its press measures again when the last reading is older than FRESH_S.

In the box with its door shut the lidar may not see the room (nobody has measured that; at 00:57 26 Nov the dock's
search in the box read 0.87): a frame with fewer than SEE_OUT_MIN returns beyond SEE_OUT_M says nothing either way.
Then the last good reading stands while she has not moved since: the board's pose within LAST_OK_MOVE_M /
LAST_OK_TURN_DEG of it, OR on the dock both then and now (review 26 Nov: in the box the board's pose jumps 0.14-0.22 m
along the dock's line with nobody moving her -- CHANGELOG 23 Nov, floor_sim BOX_JUMP) and the pose moved no more than
such a jump (box_view.BOX_POSE_M / BOX_POSE_DEG) or both readings near the event file's dock (review 27 Nov #1, probed:
"on the dock both times" alone passed a stale pose 1.6 m off after a reboot, and the box's view was learned at it) --
and the board's Q passes the walk's bar now (the same review: Q 20 on the first shut-box reading said "ok_last"; the
last reading stands in for the lidar's fit, never for Q). Kept on disk (LAST_OK_FILE,
LAST_OK_MAX_S): a server restart with the door shut does not blind the card. Safe because that fallback is for a frame
that sees NOTHING of the room -- only inside the box, which is only on floor 1: carried to floor 2 and docked there,
she sees the room, and the room is read. A frame that sees the room through a gap is judged on its far returns too
(the box's own walls are not on the map).

The shut box remembered (app/box_view.py, 27 Nov) answers first -- but not when a newer good reading stood elsewhere and
she is still there (the box moved with her in it: the view is learned again there), not when it is seen turned, and its
"ready" asks the board's Q as the room's reading does (review 27 Nov). It is learned only while she is not known out of
the box (event_box.out_known).

On the dock's contacts a reading that passes is held when the board's pose is not the event file's dock pose (`dock_off`,
DOCK_TURN_DEG: owner 30 Nov, the second show -- a stale pose on the dock, 7.8 deg off, passed here and card 1's straight
line went over the floor bump). Each change of the tile's word is a `card1_ready` turnlog row.

Off (CARD1_MAP_CHECK, the default) = nothing measured, nothing refused: the PC and the sales room as before.
"""
from __future__ import annotations

import asyncio
import logging
import math
import struct
import time

from app.config import settings

logger = logging.getLogger("condo_voice.card1_ready")

#: How often a polling page has her measured again (in the background, never awaited by a poll).
CHECK_EVERY_S = 3.0
#: ... and once she is known out of the box (card 1 done): this seldom, not never (27 Nov: after a server restart with no
#: reading kept in memory the tile said "checking" for ever -- card 1 not pressable for another round -- and the shut box
#: was never learned while she waited in it again, app/box_view.py).
OUT_OF_BOX_EVERY_S = 30.0
#: A reading this old still decides the press; older = measured again at the press.
FRESH_S = 10.0
#: The walk's own gate: three frames, the median (board_walk START_FIT_FRAMES), one frame a person may spoil.
FRAMES = 3
FRAME_GAP_S = 0.15
#: board_walk.FIT_TOL_M: a return counts when it is this near an occupied cell of the board's map.
FIT_TOL_M = 0.06
#: A frame "sees the room" with at least this many returns farther than this (the box's walls are nearer).
SEE_OUT_M = 1.2
SEE_OUT_MIN = 150
#: A frame of fewer returns is not read (board_walk SCAN_MIN_PTS is of the same order).
MIN_PTS = 200
#: The last good reading stands, when the room cannot be seen, while the board's pose is within these of it.
LAST_OK_MOVE_M = 0.15
LAST_OK_TURN_DEG = 8.0
#: The board's map is downloaded again after this (a new map is uploaded rarely; a relearn re-reads it anyway).
MAP_TTL_S = 300.0
#: The last good reading on disk (under event_walk.RUN_DIR), believed this long at most.
LAST_OK_FILE = "card1_last_ok.json"
LAST_OK_MAX_S = 12 * 3600.0
#: On the dock's contacts the board's pose must BE the event file's dock pose (event_host.dock_doc, the re-learnt one when
#: there is one), whatever else passes -- owner 30 Nov 2026 evening, the second show: "รอบ 2 หุ่นเดินไปชนจุดพื้นนูน".
#: Before it the board said (-12.804, -6.350, -24.4 deg) on the contacts: 7.8 deg / 21 cm off the dock's (-12.668, -6.506,
#: -16.6) -- "ตั้งตำแหน่งที่แท่น" not pressed; since 15:32 two walks home had been refused on that pose (fit 0.09/0.15) -- and
#: this check passed it. Card 1 walks out of the box and then ONE straight line by the board's heading (event_tour
#: straight_steps, ~9 m past the floor bump's 0.70 m): the lidar, frame to frame, says she drove dead straight and the
#: board's pose neither slid nor jumped on the way -- the board's own heading was ~3-4 deg short of the truth from the
#: start (her lidar laid on show 1's and the morning's, which both arrived: +4.0 / +3.0 deg), so she went ~0.45 m left of
#: the line, her centre 0.20-0.28 m from the bump's (the 29 Nov contacts: 0.35-0.40), and the bump turned her -14 deg
#: (lidar -14.4, board -14.1): stopped there, card 1 cut. The lidar's fit cannot catch this in a crowd (her walls
#: hidden: 0.19 at that pose on the dock, 0.25 at the box's mouth -- over the walks' old 0.20), the dock pose can, from
#: the board alone, the box's door shut or not. The day's good starts on the contacts: 0.7-2.2 deg, aside <= 6 cm, along
#: <= 9 cm (00:37, 08:00, 08:46, 14:35). Along the dock's line the box's own jumps (0.14-0.22 m, box_view.BOX_POSE_M) pass.
#: Only a reading that would PASS is held by it (its own reasons stand otherwise); off the contacts, or no dock known, it
#: says nothing. 3 deg is ~0.5 m sideways at the bump: it catches a stale pose, not a degree or two (the line's margin).
DOCK_TURN_DEG = 3.0
DOCK_ASIDE_M = 0.15
DOCK_ALONG_M = 0.30

WHY_TH = {
    "checking": "กำลังเช็คว่าหุ่นอยู่ในแผนที่ชั้น 1 — รอสักครู่",
    "no_board": "อ่านตำแหน่งจากบอร์ดเดินไม่ได้ — การ์ด 1 กดไม่ได้จนกว่าจะอ่านได้",
    "no_map": "อ่านแผนที่จากบอร์ดเดินไม่ได้ — การ์ด 1 กดไม่ได้จนกว่าจะอ่านได้",
    "no_scan": "อ่านเลเซอร์ไม่ได้ — การ์ด 1 กดไม่ได้จนกว่าจะอ่านได้",
    "low_q": "บอร์ดไม่แน่ใจตำแหน่ง (Q %(q)s ต้องได้ %(min_q)s) — เข็นหุ่นเข้าแท่นแล้วกด 'ตั้งตำแหน่งที่แท่น'",
    "wrong_map": "เลเซอร์ไม่ตรงแผนที่ชั้น 1 (%(fit).2f ต้องได้ %(min_fit).2f) — หุ่นอยู่ผิดชั้น หรือตำแหน่งในบอร์ดค้าง: "
                 "เข็นหุ่นเข้าแท่นแล้วกด 'ตั้งตำแหน่งที่แท่น'",
    "blind": "หุ่นอยู่ในกล่อง เลเซอร์มองไม่เห็นห้อง และยังไม่มีผลเช็คก่อนเข้ากล่อง — เปิดประตูกล่องให้เลเซอร์มองเห็นห้องสัก 5 วิ",
    "blind_moved": "หุ่นอยู่ในกล่อง เลเซอร์มองไม่เห็นห้อง และหุ่นขยับ/ออกจากแท่นตั้งแต่เช็คครั้งก่อน — เปิดประตูกล่องให้เลเซอร์"
                   "มองเห็นห้องสัก 5 วิ",
    "box_pose": "หุ่นอยู่ในกล่องที่เดิม (เลเซอร์จำกล่องได้) แต่ตำแหน่งในบอร์ดไม่ตรง (เช่นหลังรีบูต) — กด 'ตั้งตำแหน่งที่แท่น' "
                "ไม่ต้องเปิดกล่อง หุ่นไม่ขยับ",
    "box_low_q": "หุ่นอยู่ในกล่องที่เดิม แต่บอร์ดไม่แน่ใจตำแหน่ง (Q %(q)s ต้องได้ %(min_q)s) — เปิดประตูกล่องให้เลเซอร์มองเห็นห้อง"
                 "สัก 5 วิ",
    "last_low_q": "หุ่นอยู่ในกล่อง ไม่ขยับตั้งแต่เช็คครั้งก่อน แต่บอร์ดไม่แน่ใจตำแหน่ง (Q %(q)s ต้องได้ %(min_q)s) — เปิดประตู"
                  "กล่องให้เลเซอร์มองเห็นห้องสัก 5 วิ",
    "dock_pose": "หุ่นอยู่บนแท่น แต่ตำแหน่งในบอร์ดไม่ตรงแท่น (หันต่าง %(turn).1f° เยื้อง %(aside).0f ซม.) — กด 'ตั้งตำแหน่งที่แท่น' "
                 "ก่อน: การ์ด 1 เดินตรงยาวตามทิศของบอร์ด หันผิด 3° = ห่างแนว ~0.5 ม. ตรงพื้นนูน (รอบ 2 วันที่ 30 พ.ย. ชนเพราะแบบนี้)",
}

STATE: dict = {"task": None, "result": None, "last_ok": None, "map": None, "map_at": 0.0, "loaded": False}


def reset() -> None:
    task = STATE.get("task")
    if task is not None and not task.done():
        task.cancel()
    STATE.update(task=None, result=None, last_ok=None, map=None, map_at=0.0, loaded=False)


def _last_path():
    from app import event_walk

    return event_walk.RUN_DIR / LAST_OK_FILE


def _last_ok(*, any_age: bool = False) -> dict | None:
    """The last good reading: this process's, else the file's (a restart), when not older than LAST_OK_MAX_S -- or of any
    age (`any_age`: app/box_view.py asks whether the box stood elsewhere since its view was learned, and the view has no
    expiry -- a reading that is too old to stand for her place still says the box was there after the view)."""
    if not STATE.get("loaded"):
        STATE["loaded"] = True
        try:
            import json

            doc = json.loads(_last_path().read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("pose"), list) and STATE.get("last_ok") is None:
                STATE["last_ok"] = doc
        except (OSError, ValueError):
            pass
    last = STATE.get("last_ok")
    if not last or (not any_age and time.time() - float(last.get("at") or 0.0) > LAST_OK_MAX_S):
        return None
    return last


def _keep_last(reading: dict) -> None:
    STATE["last_ok"] = reading
    try:
        import json

        path = _last_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({k: reading.get(k) for k in ("at", "pose", "docked", "q", "fit")}), encoding="utf-8")
    except OSError:
        logger.exception("card 1 readiness: the last good reading could not be kept")


def enabled() -> bool:
    if not getattr(settings, "card1_map_check", False):
        return False
    from app import robot_chassis

    return robot_chassis.configured()


class _Fit:
    """board_walk.MapFit, the same reading of the same grid (tests/test_card1_ready.py ties the two): the fraction of
    returns within FIT_TOL_M of an occupied cell (< -10) of the board's explore map at a pose."""

    def __init__(self, blob: bytes, tol_m: float = FIT_TOL_M):
        import numpy as np

        ox, oy, w, h, res = struct.unpack_from("<ffIIf", blob, 0)
        (size,) = struct.unpack_from("<I", blob, 32)
        if size != w * h or len(blob) < 36 + size or not res > 0:
            raise ValueError("explore map: size %d for %d x %d, %d bytes" % (size, w, h, len(blob)))
        occ = np.frombuffer(blob[36:36 + size], dtype=np.int8).reshape(h, w) < -10
        r = max(1, int(round(tol_m / res)))
        near = occ.copy()
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dy * dy > r * r or (dx == 0 and dy == 0):
                    continue
                ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
                xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
                near[ys, xs] |= occ[yd, xd]
        self.ox, self.oy, self.w, self.h, self.res = float(ox), float(oy), int(w), int(h), float(res)
        self.near = near

    def score(self, pose, points, max_pts: int = 400) -> float:
        import numpy as np

        p = np.asarray(points, dtype=float).reshape(-1, 2)
        if not len(p):
            return 0.0
        p = p[:: max(1, len(p) // max_pts)]
        x, y, yaw = pose
        c, s = math.cos(yaw), math.sin(yaw)
        col = np.floor((x + p[:, 0] * c - p[:, 1] * s - self.ox) / self.res).astype(int)
        row = np.floor((y + p[:, 0] * s + p[:, 1] * c - self.oy) / self.res).astype(int)
        inside = (col >= 0) & (col < self.w) & (row >= 0) & (row < self.h)
        hits = self.near[row[inside], col[inside]].sum()
        return float(hits) / len(p)


async def _map() -> "_Fit | None":
    from app import robot_chassis

    now = time.monotonic()
    if STATE.get("map") is not None and now - float(STATE.get("map_at") or 0.0) < MAP_TTL_S:
        return STATE["map"]
    blob = await robot_chassis.request_raw("GET", robot_chassis.MAP_EXPLORE)
    if not blob:
        return None
    fit = await asyncio.to_thread(_Fit, blob)
    STATE.update(map=fit, map_at=now)
    return fit


def _moved(a, b, move_m: float = LAST_OK_MOVE_M, turn_deg: float = LAST_OK_TURN_DEG) -> bool:
    """Poses (x, y, yaw rad) further apart than `move_m` or turned more than `turn_deg`."""
    turn = abs((math.degrees(float(a[2]) - float(b[2])) + 180.0) % 360.0 - 180.0)
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1])) > move_m or turn > turn_deg


def _event_dock() -> list | None:
    """The event file's dock pose (event_host.dock_doc: [x, y, deg], the re-learnt one when there is one), or None."""
    try:
        from app import event_host

        dock = event_host.dock_doc(event_host.load() or {})
        pose = (dock or {}).get("pose")
        if isinstance(pose, (list, tuple)) and len(pose) >= 3:
            return [float(pose[0]), float(pose[1]), float(pose[2])]
    except Exception:                                    # noqa: BLE001 -- no dock known: the jump's own bound only
        logger.exception("card 1 readiness: the event file's dock")
    return None


def _dock_jump(then, now) -> bool:
    """On the dock both times, the board's pose may have jumped (in the box: 0.14-0.22 m along the dock's line, nobody
    moving her) -- but only that far: within box_view.BOX_POSE_M / BOX_POSE_DEG of the last good reading, or both near
    the event file's dock. Review 27 Nov #1, probed: "docked both times" alone passed a stale pose 1.6 m off (a reboot,
    the dock's contacts read on_dock), and the shut box's view was learned at that wrong pose."""
    from app import box_view

    if not _moved(then, now, box_view.BOX_POSE_M, box_view.BOX_POSE_DEG):
        return True
    dock = _event_dock()
    if dock is None:
        return False
    at = (dock[0], dock[1], math.radians(dock[2]))
    return (not _moved(at, then, box_view.BOX_POSE_M, box_view.BOX_POSE_DEG)
            and not _moved(at, now, box_view.BOX_POSE_M, box_view.BOX_POSE_DEG))


async def measure() -> dict:
    """One reading: {"ok", "why", "q", "fit", "fit_far", "far", "pose", "docked", "at", "at_m"} -- `at` the wall time of
    its end (shown, kept), `at_m` time.monotonic() of its end (what staleness is judged by). Never raises."""
    reading = await _measure()
    reading.update(at=time.time(), at_m=time.monotonic())
    if reading.get("ok") and reading.get("why") == "ok":
        _keep_last(dict(reading))
    # a turnlog row when the tile's word changes (30 Nov: what card 1's tile said before the second show was nowhere)
    prev = STATE.get("result")
    if prev is None or (prev.get("ok"), prev.get("why")) != (reading.get("ok"), reading.get("why")):
        try:
            from app import turnlog

            turnlog.record("card1_ready", ok=reading.get("ok"), why=reading.get("why"), q=reading.get("q"),
                           fit=reading.get("fit"), fit_far=reading.get("fit_far"), far=reading.get("far"),
                           docked=reading.get("docked"), pose=reading.get("pose"), dock_off=reading.get("dock_off"))
        except Exception:                                # noqa: BLE001 -- a log line, never more
            logger.exception("card 1 readiness: the turnlog row")
    return reading


async def _docked() -> bool | None:
    from app import robot_chassis

    try:
        power = await robot_chassis.power()
    except Exception:                                    # noqa: BLE001
        return None
    status = (power or {}).get("dockingStatus")
    return None if status is None else status == "on_dock"


def dock_off(pose, docked) -> dict | None:
    """On the dock's contacts (`docked` True) with the board's `pose` (x, y, yaw rad) not the event file's dock pose
    beyond DOCK_TURN_DEG / DOCK_ASIDE_M / DOCK_ALONG_M: {"turn_deg", "aside_m", "along_m"} (the board's pose against the
    dock's, along/aside its line). None = it agrees, not on the contacts, or no dock / pose known. Pure but for the dock."""
    if docked is not True or not isinstance(pose, (list, tuple)) or len(pose) < 3:
        return None
    dock = _event_dock()
    if dock is None:
        return None
    try:
        x, y, yaw = float(pose[0]), float(pose[1]), float(pose[2])
        dx, dy, deg = float(dock[0]), float(dock[1]), float(dock[2])
    except (TypeError, ValueError):
        return None
    ux, uy = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    along = (x - dx) * ux + (y - dy) * uy
    aside = -(x - dx) * uy + (y - dy) * ux
    turn = (math.degrees(yaw) - deg + 180.0) % 360.0 - 180.0
    if abs(turn) <= DOCK_TURN_DEG and abs(aside) <= DOCK_ASIDE_M and abs(along) <= DOCK_ALONG_M:
        return None
    return {"turn_deg": round(turn, 1), "aside_m": round(aside, 3), "along_m": round(along, 3)}


async def _measure() -> dict:
    """The reading (`_reading`), and one that would pass held while she is on the dock's contacts with the board's pose
    not the dock's (`dock_off`, owner 30 Nov: the second show's walk onto the floor bump). Kept as the last good reading
    only when it passes here too (`measure`): a stale pose on the dock is never what the shut box stands on."""
    res = await _reading()
    if res.get("ok") and res.get("docked") is True:
        off = dock_off(res.get("pose"), True)
        if off is not None:
            return dict(res, ok=False, why="dock_pose", passed=res.get("why"), dock_off=off)
    return res


async def _reading() -> dict:
    from app import event_walk, robot_chassis, robot_lanes

    base: dict = {"min_q": event_walk.MIN_QUALITY, "min_fit": event_walk.MIN_FIT}
    try:
        q = await robot_chassis.localization_quality()
        p = await robot_chassis.pose()
        pose = (float(p["x"]), float(p["y"]), float(p["yaw"]))
    except Exception:                                    # noqa: BLE001
        logger.exception("card 1 readiness: the board's pose")
        return {**base, "ok": False, "why": "no_board"}
    docked = await _docked()
    try:
        grid = await _map()
    except Exception:                                    # noqa: BLE001
        logger.exception("card 1 readiness: the board's map")
        grid = None
    if grid is None:
        return {**base, "ok": False, "why": "no_map", "q": q}
    import numpy as np

    scores, far_scores, far, frames = [], [], [], []
    for k in range(FRAMES):
        if k:
            await asyncio.sleep(FRAME_GAP_S)
        try:
            raw = await robot_chassis.request("GET", robot_chassis.LASERSCAN)
            pts = robot_lanes.scan_points(raw if isinstance(raw, dict) else {})
        except Exception:                                # noqa: BLE001
            logger.exception("card 1 readiness: the lidar")
            continue
        if len(pts) < MIN_PTS:
            continue
        frames.append(pts)
        out = np.hypot(pts[:, 0], pts[:, 1]) > SEE_OUT_M
        far.append(int(out.sum()))
        scores.append(await asyncio.to_thread(grid.score, pose, pts))
        far_scores.append(await asyncio.to_thread(grid.score, pose, pts[out]) if out.any() else 0.0)
    base.update(q=q, pose=[round(v, 4) for v in pose], docked=docked)
    if not scores:
        return {**base, "ok": False, "why": "no_scan"}
    mid = len(scores) // 2
    fit, fit_far, far_n = sorted(scores)[mid], sorted(far_scores)[mid], sorted(far)[mid]
    base.update(fit=round(fit, 3), fit_far=round(fit_far, 3), far=far_n)
    sees_out = far_n >= SEE_OUT_MIN
    q_ok = isinstance(q, int) and q >= event_walk.MIN_QUALITY
    # the room seen through a gap of the box: its far returns are the room's walls, the near ones the box's own
    fit_ok = fit >= event_walk.MIN_FIT or (sees_out and fit_far >= event_walk.MIN_FIT)
    if q_ok and fit_ok:
        return dict(base, ok=True, why="ok")
    if not sees_out:
        from app import box_view

        last = _last_ok()
        # she has not moved since the last good reading: by the board's pose, or on the dock then and now with the pose
        # moved no more than the box's own jump (`_dock_jump`, review 27 Nov #1)
        still_there = last is not None and (not _moved(last["pose"], pose)
                                            or (docked is True and last.get("docked") is True
                                                and _dock_jump(last["pose"], pose)))
        # the shut box as remembered (owner 27 Nov: "อาจจะต้องให้มันจำตำแหน่งในกล่องนะ ... จนกว่างานจะเริ่มมันจะอยู่ในกล่อง";
        # app/box_view.py): the same box seen = she has not moved in it, however long and however the board's pose jumped
        # -- UNLESS a newer good reading stood elsewhere and she is still there (review 27 Nov, probed: the box moved ~1 m
        # with her in it looks the same from inside; staff set the pose at the new place, shut the door, and this said
        # "box_pose" -- whose button put the OLD pose back -- then "ok_box" on it). Then the view is not hers: the rule
        # below learns it again where she is. Out on the floor after card 1 and home again is NOT that: she has moved
        # since that reading, and the view stands.
        judged = box_view.seen(frames)
        if judged["same"] and not (still_there and box_view.superseded(last)):
            if box_view.pose_near(pose):
                if not q_ok:
                    # the box view stands in for the lidar's fit, which a shut box cannot give -- never for the board's
                    # own Q, which it can (review 27 Nov: "ตั้งตำแหน่งที่แท่น" read Q back and said ok whatever it was)
                    return dict(base, ok=False, why="box_low_q", box=judged["match"], turn=judged["turn"])
                return dict(base, ok=True, why="ok_box", box=judged["match"], turn=judged["turn"])
            # the box as remembered, the board's pose not (a reboot): "ตั้งตำแหน่งที่แท่น" puts it back, door shut
            return dict(base, ok=False, why="box_pose", box=judged["match"], turn=judged["turn"])
        if still_there and not q_ok:
            # the last good reading stands in for the lidar's fit, which a shut box cannot give -- never for the board's
            # own Q, which it can (review 27 Nov #1, probed: Q 20 on the first shut-box reading said "ok_last", and the
            # box's view was learned on it). Nothing learned here: the way out is the room seen, as for "box_low_q"
            return dict(base, ok=False, why="last_low_q", last_at=last.get("at"))
        if still_there:
            # the room unseen (the box's door shut): the last good reading, she has not moved since
            # ... and the shut box learned now (no view yet, this shut box not the one remembered -- the door shut a
            # little differently, or the box stood elsewhere since), at the pose the room was last seen from; seen
            # again it answers above from now on. Only while she is not known out of the box (review 27 Nov: after
            # card 1 a reading "blind" out on the floor -- people all round her -- is no box to remember)
            if not _out_of_box():
                box_view.learn(frames[len(frames) // 2], last["pose"])
            return dict(base, ok=True, why="ok_last", last_at=last.get("at"))
        return dict(base, ok=False, why="blind_moved" if last is not None else "blind")
    return dict(base, ok=False, why="low_q" if not q_ok else "wrong_map")


def _out_of_box() -> bool:
    """Card 1 done (she is out of the box, known): readings in the background every OUT_OF_BOX_EVERY_S only, not three
    scans every 3 s for nothing (review 26 Nov). The press still measures (`press_check`)."""
    try:
        from app import event_box

        return bool(event_box.out_known())
    except Exception:                                    # noqa: BLE001
        return False


def _busy() -> bool:
    """Not measured while she walks, a lidar search holds the pose, or someone drives her: what the lidar sees then is
    not her standing in the box -- and card 1 is not pressable anyway."""
    from app import event_walk

    if event_walk.walking() or event_walk.pose_busy():
        return True
    try:
        from app import event_drive

        return bool(event_drive.active())
    except Exception:                                    # noqa: BLE001
        return False


async def _refresh() -> None:
    try:
        STATE["result"] = await measure()
    except Exception:                                    # noqa: BLE001 -- a page's line, never more
        logger.exception("card 1 readiness")


def status() -> dict | None:
    """What the card's tile reads (event_tour.ceremony_view): the last reading -- {"ok": None, "why": "checking"} before
    the first -- and, older than CHECK_EVERY_S, a new one started in the background (never awaited here). None = the
    check is off (CARD1_MAP_CHECK, or no board on this machine)."""
    if not enabled():
        return None
    res = STATE.get("result")
    task = STATE.get("task")
    every = OUT_OF_BOX_EVERY_S if _out_of_box() else CHECK_EVERY_S
    stale = res is None or time.monotonic() - float(res.get("at_m") or 0.0) >= every
    if stale and (task is None or task.done()) and not _busy():
        try:
            STATE["task"] = asyncio.get_running_loop().create_task(_refresh())
        except RuntimeError:                             # no loop (a script): the reading as it is
            pass
    return res if res is not None else {"ok": None, "why": "checking"}


async def press_check() -> dict | None:
    """Card 1's press: the last reading if FRESH_S young, else one now. None = the check is off."""
    if not enabled():
        return None
    res = STATE.get("result")
    if res is None or time.monotonic() - float(res.get("at_m") or 0.0) > FRESH_S:
        task = STATE.get("task")
        if task is not None and not task.done():
            with_timeout = asyncio.wait_for(asyncio.shield(task), 6.0)
            try:
                await with_timeout
            except Exception:                            # noqa: BLE001 -- measured below instead
                pass
            res = STATE.get("result")
        if res is None or time.monotonic() - float(res.get("at_m") or 0.0) > FRESH_S:
            res = await measure()
            STATE["result"] = res
    return res


def why_th(res: dict | None) -> str | None:
    """The tile's reason for a reading that does not pass, in Thai; None for one that does."""
    if res is None or res.get("ok"):
        return None
    text = WHY_TH.get(res.get("why") or "checking", WHY_TH["checking"])
    off = res.get("dock_off") if isinstance(res.get("dock_off"), dict) else {}
    try:
        return text % {"q": res.get("q"), "min_q": res.get("min_q"), "fit": float(res.get("fit") or 0.0),
                       "min_fit": float(res.get("min_fit") or 0.0), "turn": abs(float(off.get("turn_deg") or 0.0)),
                       "aside": abs(float(off.get("aside_m") or 0.0)) * 100.0}
    except (TypeError, ValueError):
        return text
