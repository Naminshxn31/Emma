"""The closed box, remembered by the lidar (owner 27 Nov before the rehearsal: "หุ่นอยู่ในกล่องที่เดิม อาจจะต้องให้มันจำตำแหน่ง
ในกล่องนะ ไม่งั้นมันจะจำยังไง จนกว่างานจะเริ่มมันจะอยู่ในกล่อง").

She waits in the reveal box with its door shut until the event. The board's map knows the room, not the shut box: a
frame from inside it fits the map ~0.35 (the room unseen), so neither card 1's check (app/card1_ready.py) nor
"ตั้งตำแหน่งที่แท่น" (board_walk --set-dock-pose: 0.45) can tell where she is. card1_ready leaned on its last good reading
with the door open, kept 12 h, believed while the board's pose has not moved -- but the board's pose jumps 0.14-0.22 m in
the box with nobody moving her (only the dock's contacts excused that, and on 27 Nov the dock had no power: not_on_dock),
and after a reboot the board's pose is stale (27 Nov 09:4x: (-6.30, -5.31), 1.6 m off the dock, fit 0.04).

Here: the shut box's own view, learned once she is known to be where she was when the room was last seen (card1_ready
`ok_last` -- the door shut since, she has not moved): its returns in HER frame (x ahead, y left), and the pose she had.
The same box seen again (MATCH_MIN of the returns within MATCH_TOL_M of the remembered ones) = she has not moved in it,
however long and whatever the board's pose says: card1_ready reads that as on the map while the board's pose is near the
remembered one (BOX_POSE_M -- the box's jumps), and "ตั้งตำแหน่งที่แท่น" puts the remembered pose back on the board when the
box is seen and the room is not (`set_pose_if_seen`, after a reboot). A view that does not match = nothing is known:
the door open for 5 s, as before. Kept under event_walk.RUN_DIR (a server restart, a reboot keep it); a new good reading
with the room in sight learns it again. Nothing here moves her.

Review 27 Nov (after the rehearsal, read-only; the owner: "ไม่น่ามีใครย้ายแล้ว อะไรที่แก้แล้วดีก็แก้"):
* the box moved WITH her in it looks the same from inside -- the view matches wherever the box stands. A good reading
  with the room in sight that is newer than the view and far from its pose (`superseded`) means the box stood elsewhere
  since: card1_ready learns the view again there, and `set_pose_if_seen` refuses a view whose newer far reading was ON
  THE DOCK, or whose pose is not the event file's dock (the button says she is on it) -- it used to put the OLD pose back
  (a probe: the board at (0.5, 0.2) with her really at (1.2, -0.5), and the tile "ready");
* a turn of a few degrees still matched (5 deg: 0.95 on the robot -- the returns slide along the walls): `seen` also
  asks how far the frame is turned against the view (`turn_of`, a search of +-TURN_SEARCH_DEG on a grid of the view)
  and a box seen turned more than MATCH_TURN_DEG is not the box as remembered;
* `set_pose_if_seen` asks the board's own action (board_walk --set-dock-pose's `current()` rule), holds the pose
  (event_walk.pose_hold) while it looks and writes, and reads Q back: under the walk's MIN_QUALITY = not ok."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time

logger = logging.getLogger("condo_voice.box_view")

FILE = "box_view.json"
#: A return of the box seen again counts when it is this near a remembered one (her frame).
MATCH_TOL_M = 0.04
#: The box seen as remembered: at least this share of the returns (median of the frames).
MATCH_MIN = 0.75
#: Only returns this near count (the box's walls and door; anything farther is the room through a gap, or people).
NEAR_M = 1.2
#: At most this many returns are kept / compared (thinned evenly).
MAX_PTS = 500
#: card1_ready believes the board's pose while it is this near the remembered one (the box's jumps: 0.14-0.22 m).
BOX_POSE_M = 0.30
BOX_POSE_DEG = 10.0
#: The box seen turned (review 27 Nov): a frame's returns are turned against the view's over +-TURN_SEARCH_DEG in
#: TURN_STEP_DEG steps and counted within TURN_TOL_M of a remembered one (stricter than MATCH_TOL_M: at 4 cm a turned
#: box still matches -- 5 deg read 0.95 on the robot); the turn is the middle of the top plateau (the turns within
#: TURN_TOP of the best: a noisy frame's best is a few steps wide). Measured on a drawn box (0.9 x 1.0 m, 1 cm noise,
#: scratch walkfix_turn_sim.py): 0 deg read 0.0-0.5, 3 deg 2.5-3.25, 5 deg 4.75-5.0; a 3 cm shift alone read up to 2.25.
#: A plateau over the whole search = a shape that cannot show a turn (a round box: the tests'): 0, the share decides.
TURN_TOL_M = 0.02
TURN_SEARCH_DEG = 8.0
TURN_STEP_DEG = 0.5
TURN_TOP = 0.02
#: ...and a frame turned more than this (median of the frames) is not the box as remembered: she was turned in it, and the
#: remembered heading put on the board would be that far off.
MATCH_TURN_DEG = 3.0
#: The view's grid for `turn_of`: this fine, over +-NEAR_M.
TURN_GRID_RES = 0.01

STATE: dict = {"view": None, "loaded": False, "grid": None, "grid_of": None}


def reset() -> None:
    STATE.update(view=None, loaded=False, grid=None, grid_of=None)


def _path():
    from app import event_walk

    return event_walk.RUN_DIR / FILE


def _near(points):
    """Her-frame returns nearer than NEAR_M, thinned to MAX_PTS, as an (n, 2) array (numpy)."""
    import numpy as np

    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    if not len(pts):
        return pts
    pts = pts[np.hypot(pts[:, 0], pts[:, 1]) < NEAR_M]
    if len(pts) > MAX_PTS:
        pts = pts[np.linspace(0, len(pts) - 1, MAX_PTS).astype(int)]
    return pts


def view() -> dict | None:
    """{"at", "pose": [x, y, yaw rad], "points": [[x, y], ...]} or None."""
    if not STATE["loaded"]:
        STATE["loaded"] = True
        try:
            doc = json.loads(_path().read_text(encoding="utf-8"))
            if (isinstance(doc, dict) and isinstance(doc.get("pose"), list) and len(doc["pose"]) == 3
                    and isinstance(doc.get("points"), list) and len(doc["points"]) >= 50):
                STATE["view"] = doc
        except (OSError, ValueError):
            pass
    return STATE["view"]


def learn(points, pose, *, at: float | None = None) -> bool:
    """Remember the shut box: `points` her-frame returns of one frame, `pose` (x, y, yaw rad) she is known to be at.
    False (nothing kept) when the frame has too few near returns to be a box."""
    near = _near(points)
    if len(near) < 50:
        return False
    doc = {"at": float(at if at is not None else time.time()), "pose": [round(float(v), 4) for v in pose],
           "points": [[round(float(x), 3), round(float(y), 3)] for x, y in near]}
    STATE.update(view=doc, loaded=True)
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")
    except OSError:
        logger.exception("box view: not kept on disk")
    return True


def match(points) -> float | None:
    """The share of this frame's near returns within MATCH_TOL_M of the remembered box's -- None with no view or no
    near returns."""
    import numpy as np

    v = view()
    if v is None:
        return None
    now = _near(points)
    if len(now) < 50:
        return None
    ref = np.asarray(v["points"], dtype=float)
    d2 = ((now[:, None, :] - ref[None, :, :]) ** 2).sum(axis=2).min(axis=1)
    return float((d2 <= MATCH_TOL_M ** 2).mean())


def match_frames(frames) -> float | None:
    """The median of `match` over several frames (one a person may spoil), None when none could be read."""
    scores = [m for m in (match(f) for f in frames) if m is not None]
    if not scores:
        return None
    scores.sort()
    return scores[len(scores) // 2]


def _grid():
    """The view's returns on a grid (TURN_GRID_RES over +-NEAR_M), each widened to TURN_TOL_M -- kept for this view."""
    import numpy as np

    v = view()
    if v is None:
        return None
    if STATE.get("grid_of") is v:
        return STATE["grid"]
    res, lim = TURN_GRID_RES, NEAR_M
    n = int(round(2 * lim / res)) + 1
    occ = np.zeros((n, n), dtype=bool)
    ref = np.asarray(v["points"], dtype=float).reshape(-1, 2)
    cells = np.floor((ref + lim) / res).astype(int)
    inside = (cells >= 0).all(axis=1) & (cells < n).all(axis=1)
    occ[cells[inside, 1], cells[inside, 0]] = True
    r = max(1, int(math.ceil(TURN_TOL_M / res)))
    wide = occ.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy > r * r or (dx == 0 and dy == 0):
                continue
            ys, yd = (slice(0, n - dy), slice(dy, n)) if dy >= 0 else (slice(-dy, n), slice(0, n + dy))
            xs, xd = (slice(0, n - dx), slice(dx, n)) if dx >= 0 else (slice(-dx, n), slice(0, n + dx))
            wide[ys, xs] |= occ[yd, xd]
    STATE.update(grid=(wide, res, lim, n), grid_of=v)
    return STATE["grid"]


def turn_of(points) -> float | None:
    """How far (deg) this frame's near returns are turned against the remembered box's: the turn that lays them best on
    the view (the middle of the top plateau). 0.0 for a shape that cannot show a turn (the plateau over the whole
    search); +-TURN_SEARCH_DEG when the best lies at the search's edge (turned at least that far); None with no view or no
    near returns."""
    import numpy as np

    grid = _grid()
    if grid is None:
        return None
    now = _near(points)
    if len(now) < 50:
        return None
    wide, res, lim, n = grid
    turns = np.arange(-TURN_SEARCH_DEG, TURN_SEARCH_DEG + TURN_STEP_DEG / 2, TURN_STEP_DEG)
    scores = np.empty(len(turns))
    for k, deg in enumerate(turns):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        cx = np.floor((now[:, 0] * c - now[:, 1] * s + lim) / res).astype(int)
        cy = np.floor((now[:, 0] * s + now[:, 1] * c + lim) / res).astype(int)
        ok = (cx >= 0) & (cx < n) & (cy >= 0) & (cy < n)
        scores[k] = float(wide[cy[ok], cx[ok]].sum()) / len(now)
    top = scores >= scores.max() - TURN_TOP
    if top[0] and top[-1]:
        return 0.0
    if top[0] or top[-1]:
        return -TURN_SEARCH_DEG if top[0] else TURN_SEARCH_DEG
    return float(turns[top].mean())


def seen(frames) -> dict:
    """The shut box judged over several frames: {"match": median share | None, "turn": median deg | None, "same": bool}
    -- `same` = the box as remembered: the share >= MATCH_MIN and turned no more than MATCH_TURN_DEG."""
    share = match_frames(frames)
    turns = sorted(t for t in (turn_of(f) for f in frames) if t is not None)
    turn = turns[len(turns) // 2] if turns else None
    same = share is not None and share >= MATCH_MIN and turn is not None and abs(turn) <= MATCH_TURN_DEG
    return {"match": None if share is None else round(share, 2), "turn": None if turn is None else round(turn, 2),
            "same": same}


def pose_near(pose) -> bool:
    """The board's pose (x, y, yaw rad) within BOX_POSE_M / BOX_POSE_DEG of the remembered one."""
    v = view()
    if v is None:
        return False
    x, y, yaw = (float(c) for c in pose)
    vx, vy, vyaw = v["pose"]
    turn = abs((math.degrees(yaw - vyaw) + 180.0) % 360.0 - 180.0)
    return math.hypot(x - vx, y - vy) <= BOX_POSE_M and turn <= BOX_POSE_DEG


def superseded(last: dict | None) -> bool:
    """A good reading with the room in sight (card1_ready's last_ok: {"at", "pose", "docked"}) NEWER than the view and
    not near its pose: she (or the box with her in it) has stood elsewhere since the view was learned. Each caller adds
    its own "and she is still there" -- out on the floor after card 1 and back in the box is not a moved box."""
    v = view()
    if v is None or not isinstance(last, dict) or not isinstance(last.get("pose"), (list, tuple)):
        return False
    try:
        return float(last.get("at") or 0.0) > float(v.get("at") or 0.0) and not pose_near(last["pose"])
    except (TypeError, ValueError):
        return False


def at_dock(dock: dict | None) -> dict:
    """The remembered pose against the event file's dock (event_host.dock_doc: [x, y, deg]): {"ok": bool, "off_m",
    "off_deg"} -- ok within BOX_POSE_M / BOX_POSE_DEG. No dock pose = not ok."""
    v = view()
    pose = (dock or {}).get("pose") if isinstance(dock, dict) else None
    if v is None or not isinstance(pose, (list, tuple)) or len(pose) < 3:
        return {"ok": False, "off_m": None, "off_deg": None}
    vx, vy, vyaw = v["pose"]
    off_m = math.hypot(float(pose[0]) - vx, float(pose[1]) - vy)
    off_deg = abs((float(pose[2]) - math.degrees(vyaw) + 180.0) % 360.0 - 180.0)
    return {"ok": off_m <= BOX_POSE_M and off_deg <= BOX_POSE_DEG, "off_m": round(off_m, 3), "off_deg": round(off_deg, 1)}


async def _frames(n: int = 3, gap_s: float = 0.15) -> list:
    from app import robot_chassis, robot_lanes

    out = []
    for k in range(n):
        if k:
            await asyncio.sleep(gap_s)
        try:
            raw = await robot_chassis.request("GET", robot_chassis.LASERSCAN)
            out.append(robot_lanes.scan_points(raw if isinstance(raw, dict) else {}))
        except Exception:                                # noqa: BLE001
            logger.exception("box view: the lidar")
    return out


async def _board_busy() -> bool:
    """The board runs an action of its own (a MoveTo, a dock, a velocity session): board_walk --set-dock-pose's own rule
    (`current()` not None = busy). Not readable = busy: a pose written under moving wheels is the thing to avoid."""
    from app import robot_chassis

    try:
        return await robot_chassis.current_action() is not None
    except Exception:                                    # noqa: BLE001
        logger.exception("box view: the board's action")
        return True


async def set_pose_if_seen(dock: dict | None = None) -> dict:
    """"ตั้งตำแหน่งที่แท่น" in the shut box (event_host.dock_pose, when the room is not seen): the box seen as remembered =
    the remembered pose put on the board (the board's REST, as board_walk --set-dock-pose writes it), read back.
    `dock` = the event file's (event_host.dock_doc): the button says she is on it, so a remembered pose that is not it is
    not this button's to write (review 27 Nov: the box moved after the view was learned).
    {"ok": True, "match", "turn", "q", "by": "box_view"} or {"ok": False, "error": no_view | busy | busy_board | no_dock |
    not_at_dock | stale_view | not_the_box | failed | low_q} -- `low_q`: written, and the board's Q under the walk's own
    MIN_QUALITY read back (card1_ready's tile says so too: the box view stands in for the lidar's fit, never for Q)."""
    from app import event_walk, robot_chassis

    v = view()
    if v is None:
        return {"ok": False, "error": "no_view"}
    if event_walk.walking() or event_walk.pose_busy():
        return {"ok": False, "error": "busy"}
    near_dock = at_dock(dock)
    if not near_dock["ok"]:
        return {"ok": False, "error": "no_dock" if near_dock["off_m"] is None else "not_at_dock",
                "off_m": near_dock["off_m"], "off_deg": near_dock["off_deg"]}
    try:
        from app import card1_ready

        last = card1_ready._last_ok(any_age=True)
    except Exception:                                    # noqa: BLE001 -- no reading known: nothing says it moved
        logger.exception("box view: the last good reading")
        last = None
    if superseded(last) and last.get("docked") is True:
        # a reading ON THE DOCK, with the room in sight, newer than the view and elsewhere: the dock (the box) stood there
        # since -- a reading out on the floor (card 1 walked, then home) says nothing about the box, and is not this
        return {"ok": False, "error": "stale_view"}
    with event_walk.pose_hold("box_view"):
        # (held from here to the read-back: no walk starts meanwhile -- event_walk.start refuses pose_busy -- and
        # card1_ready does not measure under it)
        if await _board_busy():
            return {"ok": False, "error": "busy_board"}
        judged = seen(await _frames())
        if not judged["same"]:
            return {"ok": False, "error": "not_the_box", "match": judged["match"], "turn": judged["turn"]}
        if event_walk.walking() or await _board_busy():   # again, right before the write
            return {"ok": False, "error": "busy"}
        x, y, yaw = v["pose"]
        try:
            await robot_chassis.request("PUT", "/api/core/slam/v1/localization/pose",
                                        {"x": x, "y": y, "z": 0, "yaw": yaw, "pitch": 0, "roll": 0})
            await asyncio.sleep(2.0)
            q = await robot_chassis.localization_quality()
        except Exception:                                # noqa: BLE001
            logger.exception("box view: the pose not written")
            return {"ok": False, "error": "failed", "match": judged["match"]}
    if not (isinstance(q, int) and not isinstance(q, bool) and q >= event_walk.MIN_QUALITY):
        # written, and the board does not trust it: the same bar the walk and card 1's tile read (Q 40) -- the phone
        # says so, never "ok" (review 27 Nov: whatever Q read back it said ok)
        return {"ok": False, "error": "low_q", "q": q, "match": judged["match"], "written": True}
    return {"ok": True, "match": judged["match"], "turn": judged["turn"], "q": q, "by": "box_view"}
