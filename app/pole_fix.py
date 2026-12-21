"""Where she really stands, from the lobby's barrier poles (owner 29-30 Nov 2026, card 1 straight to the globe).

Owner, 29 Nov ~23:35 after the map's glide turned left near the globe: "เดินตรงก็ได้แล้ว ทำไมชอบหมุน" -- and the barrier
poles were put up for her ("ตอนนี้เอาที่กั้นมาไว้ให้"). On the robot that night: the board's pose jumped 0.36-0.41 m
mid-glide near the globe (twice) and was right whenever she stood still; driven straight with omega 0 the base veered
~4.5 deg left -- the poles measured both. Card 1's leg to Khun Miki at the globe (event_tour `straight_steps`) is
therefore aimed by the POLES where she stands, then driven by the wheels with board_walk's `hold_line`.

How: one board pose read standing still, SCANS lidar frames; each known pole is looked for within NEAR_M of where the
board's pose puts it (robot frame); the tightest group of returns there (within GROUP_M of the one nearest her) is its
near face, its centre CENTRE_BEHIND_M further along the ray. The pairs (seen in the robot frame, known in the board's
map frame) give a 2-D rigid fit = the pose the poles say. Every subset of two or more poles is tried, the largest that
agrees kept: three or more by their worst residual (FIT_RESIDUAL_M), two by their spacing (PAIR_SPACING_TOL_M) -- a
pole someone moved, or a leg taken for a pole, spoils a fit and is left out. From the box's mouth two poles that line up
behind another were wrong matches (29 Nov): which poles the event file lists is the event file's choice.

Measured on the robot 29-30 Nov (scratchpad prototype, the same arithmetic): at the box's out point the board's pose
and the poles' agreed to 0.05 m / 0.3 deg with R1 + L2 (residual 0.008 m); 6+ rounds of the straight aimed this way
went through the gate with no contact. Read-only: no wheel turns here. The poles' places are a survey of one night --
someone moves a pole = survey again (the event file's `straight.poles`)."""
from __future__ import annotations

import asyncio
import itertools
import logging
import math

logger = logging.getLogger(__name__)

#: A pole is looked for within this of where the board's pose puts it (robot frame, metres).
NEAR_M = 0.45
#: ...its near face: the returns within this of the one nearest her.
GROUP_M = 0.08
#: ...and at least this many returns.
MIN_POINTS = 3
#: The pole's centre behind its near face, along the ray (a ~5 cm stanchion pole).
CENTRE_BEHIND_M = 0.025
#: Lidar returns used (metres): the poles stand 1-9 m from where card 1 aims.
RANGE_M = (0.1, 10.0)
#: Two poles agree when their spacing as seen is their spacing as known within this...
PAIR_SPACING_TOL_M = 0.05
#: ...three or more when the fit's worst residual is within this.
FIT_RESIDUAL_M = 0.06
#: Lidar frames read for one fix (standing still).
SCANS = 3
#: One board read's patience (seconds).
READ_S = 3.0


def _rigid(pairs):
    """world = R * robot + t by least squares over [(robot (x, y), world (x, y))]: (tx, ty, theta, worst residual)."""
    n = len(pairs)
    ax = sum(a[0] for a, _ in pairs) / n
    ay = sum(a[1] for a, _ in pairs) / n
    wx = sum(w[0] for _, w in pairs) / n
    wy = sum(w[1] for _, w in pairs) / n
    sxx = sum((a[0] - ax) * (w[0] - wx) + (a[1] - ay) * (w[1] - wy) for a, w in pairs)
    sxy = sum((a[0] - ax) * (w[1] - wy) - (a[1] - ay) * (w[0] - wx) for a, w in pairs)
    th = math.atan2(sxy, sxx)
    c, s = math.cos(th), math.sin(th)
    tx, ty = wx - (c * ax - s * ay), wy - (s * ax + c * ay)
    res = max(math.hypot(c * a[0] - s * a[1] + tx - w[0], s * a[0] + c * a[1] + ty - w[1]) for a, w in pairs)
    return tx, ty, th, res


def fit(points, poles: dict, board) -> dict:
    """The pose the poles say. `points`: lidar returns (x, y) in the robot frame; `poles`: {name: (x, y)} in the board's
    map frame; `board`: the board's pose (x, y, yaw radians) read with them. Pure.
    {"pose": (x, y, yaw radians) | None, "seen": [names fitted], "left_out": [names seen but not agreeing],
     "found": [names with returns], "residual_m": worst residual | None, "why": None | "too_few" | "no_agreement"}."""
    bx, by, bt = (float(v) for v in board)
    c, s = math.cos(-bt), math.sin(-bt)
    found = []
    for name, (wx, wy) in poles.items():
        dx, dy = float(wx) - bx, float(wy) - by
        rx, ry = c * dx - s * dy, s * dx + c * dy
        near = [(x, y) for x, y in points if math.hypot(x - rx, y - ry) < NEAR_M]
        if len(near) < MIN_POINTS:
            continue
        first = min(near, key=lambda q: math.hypot(*q))
        grp = [(x, y) for x, y in near if math.hypot(x - first[0], y - first[1]) < GROUP_M]
        if len(grp) < 2:
            continue                                     # (a pole 8.5 m off gives ~1.5 returns a frame: 2 of 3 frames)
        mx, my = sum(x for x, _ in grp) / len(grp), sum(y for _, y in grp) / len(grp)
        r = math.hypot(mx, my)
        if r <= 0.0:
            continue
        k = (r + CENTRE_BEHIND_M) / r
        found.append((name, (mx * k, my * k), (float(wx), float(wy))))
    names = [n for n, _, _ in found]
    if len(found) < 2:
        return {"pose": None, "seen": [], "left_out": [], "found": names, "residual_m": None, "why": "too_few"}
    best = None
    for size in range(len(found), 1, -1):
        for sub in itertools.combinations(found, size):
            tx, ty, th, res = _rigid([(a, w) for _, a, w in sub])
            if size == 2:
                (_, a1, w1), (_, a2, w2) = sub
                ok = abs(math.hypot(a1[0] - a2[0], a1[1] - a2[1]) - math.hypot(w1[0] - w2[0], w1[1] - w2[1])) \
                    <= PAIR_SPACING_TOL_M
            else:
                ok = res <= FIT_RESIDUAL_M
            if ok and (best is None or res < best[1][3]):
                best = (sub, (tx, ty, th, res))
        if best is not None:
            break                                        # the largest subset that agrees
    if best is None:
        return {"pose": None, "seen": [], "left_out": names, "found": names, "residual_m": None,
                "why": "no_agreement"}
    sub, (tx, ty, th, res) = best
    seen = [n for n, _, _ in sub]
    return {"pose": (tx, ty, th), "seen": seen, "left_out": [n for n in names if n not in seen], "found": names,
            "residual_m": res, "why": None}


#: Reads for one fix: a read with no agreeing subset is read again (30 Nov on the robot, standing still: one of two
#: reads 0.5 s apart found none -- the scratch walk's `fixed()` asked three times).
FIX_TRIES = 3
FIX_GAP_S = 0.5


async def fix(poles: dict) -> dict | None:
    """`fit` from the board's pose and SCANS lidar frames read now (she must be standing still: the caller's), plus
    "board": that pose and "tries" -- up to FIX_TRIES reads until one agrees. None = nothing could be read (no chassis,
    a read failed) -- the caller goes by the board."""
    out = None
    for k in range(FIX_TRIES):
        out = await _fix_once(poles)
        if out is None or out.get("pose") is not None:
            break
        await asyncio.sleep(FIX_GAP_S)
    if out is not None:
        out["tries"] = k + 1
    return out


async def _fix_once(poles: dict) -> dict | None:
    from app import robot_chassis

    if not poles or not robot_chassis.configured():
        return None
    try:
        pose = await asyncio.wait_for(robot_chassis.pose(), READ_S)
        board = (float(pose["x"]), float(pose["y"]), float(pose["yaw"]))
        points = []
        for _ in range(SCANS):
            frame = await asyncio.wait_for(robot_chassis.laserscan(), READ_S)
            for p in frame.get("points") or ():
                d = float(p.get("distance") or 0.0)
                if p.get("valid") and RANGE_M[0] < d < RANGE_M[1]:
                    a = float(p["angle"])
                    points.append((d * math.cos(a), d * math.sin(a)))
    except Exception:                                    # noqa: BLE001 -- the board's pose is the walk's then
        logger.exception("pole fix: could not read the board's pose / lidar")
        return None
    out = fit(points, poles, board)
    out["board"] = board
    return out
