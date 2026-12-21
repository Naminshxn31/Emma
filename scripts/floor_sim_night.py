"""Build a floor_sim night from a few lidar looks: an older night's truth brought up to date by ray-casting.

    python scripts/floor_sim_night.py 20261129          # -> .tmp/floor1-20261129/{truth.bin, board.bin, build.json}

29 Nov 2026 (the dock moved to the SW of the lobby, in a fabric box in front of the multimedia room): floor_sim's
newest night was 16 Nov, and that night something stood where the box stands now -- every walk out of the new dock
stopped at once ("undock: something 0.08 m ahead") while on the robot she walked out of it and home again. The owner:
"ทางที่หุ่นเดินไม่มีอะไรวางอยู่แล้ว". What there is of tonight: twelve look dirs (`.tmp/dockmove-1128/<hhmmss>/`, board
lidar scans + the board's pose at capture + its map then) taken by hand along card 1 -> card 3 -> home. Not enough for a
map_check (that wants >= 2 walks agreeing), enough to say what is NOT there any more and what stands in the box.

How a night is made, every rule with its reason:

* the BOARD map is the event map the board held tonight (the 27 Nov SLAM map aligned into the old frame and `:save`d;
  restored from the dock dir's explore.bin -- identical in all twelve dirs). Copied next to the truth so a cleanup of
  the look dirs does not take the night with it.
* the TRUTH starts as the base night's (16 Nov: its board map + what >= 2 walks' lidar agreed) and keeps its grid
  (origin, size), so the base night's glass ("phantom" cells of its map_check findings) still lines up.
* per look dir, per return (valid, 0.15..RAY_MAX_M m): the cells the beam passed before it hit are FREE -- up to
  CLEAR_BEFORE_M short of the hit and no further than CLEAR_MAX_M out (the poses carry ~5 cm / ~1 deg: 7 cm sideways
  at 4 m); a cell within PROTECT_M of a return of the same look is never freed (a beam grazing a surface it sees,
  with the pose's error, would otherwise eat it), nor a glass cell of the base night (the beam passes glass that is
  there). The hit cell is OCCUPIED when the return is within HIT_MAX_M.
* a cell some look hit and another look's beam passed through (a person who walked by, or a pose's error) goes
  by the count of looks: more passes than hits = free.
* where she stood at every look (her base, 0.70 x 0.60) is free: a base cannot stand in a table.
* a look whose board pose was stale is given the pose it really had, said in `POSES_FIXED` with the fit that shows it.

What it cannot do, said in build.json: nothing behind her (the lidar's arc), nothing under the lidar's plane, nothing
above it (the counter's top stays floor_sim's ABOVE_LIDAR), and only what the twelve looks reached -- the rest of the
lobby is the base night's.
"""
from __future__ import annotations

import json
import math
import shutil
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent

#: returns used at all (the board's lidar reads to ~12 m; past 8 m the angle's error is > 14 cm sideways)
RAY_MAX_M = 8.0
#: the beam frees cells up to this short of its hit and no further out than CLEAR_MAX_M
CLEAR_BEFORE_M = 0.15
CLEAR_MAX_M = 4.5
#: a return marks its cell solid when it is this near
HIT_MAX_M = 5.0
#: never freed: a cell this near a return of the same look
PROTECT_M = 0.10
#: her base (app/robot_lanes ROBOT_BASE_LENGTH / ROBOT_BASE_WIDTH)
BASE_L, BASE_W = 0.70, 0.60

NIGHTS = {
    "20261129": {
        "base_truth": ".tmp/map-check/20261116-floor1-dock/clean_plus_footprint.bin",
        "base_findings": ".tmp/map-check/20261116-floor1-dock/findings.json",
        "board": ".tmp/dockmove-1128/013227/explore.bin",
        "looks_dir": ".tmp/dockmove-1128",
        # from 013227 on the board was in the event frame (the earlier dirs are in a wrongly rotated frame: not used)
        "looks": ["013227", "013755", "013856", "013924", "014004", "014046", "014232", "014553", "014732", "014757",
                  "014818", "014848"],
        "out": ".tmp/floor1-20261129",
        "dock": (-12.70, -6.58, -17.7),
    },
}

#: Looks whose status.json pose was not where she stood. 013227: on the dock and charging, the board said
#: (-12.81, -6.38) -11.3 deg -- its own scans lie on the event map with a fit of 0.05 there and 0.77 at 013755's pose
#: (on the dock, charging, five minutes later, after the board re-localised: (-12.71, -6.56) -17.0, fit 0.77).
POSES_FIXED = {"013227": {"pose_of": "013755",
                          "why": "stale board pose at capture (fit 0.05 on the event map); same dock as 013755 (fit 0.77)"}}


def read_grid(path: Path) -> dict:
    blob = Path(path).read_bytes()
    ox, oy, w, h, res = struct.unpack_from("<ffIIf", blob, 0)
    (size,) = struct.unpack_from("<I", blob, 32)
    if size != w * h or len(blob) < 36 + size:
        raise ValueError("%s: %d cells for %d x %d" % (path, size, w, h))
    cells = np.frombuffer(blob[36:36 + size], dtype=np.int8).reshape(h, w).copy()
    return {"blob": blob, "ox": float(ox), "oy": float(oy), "w": int(w), "h": int(h), "res": float(res), "cells": cells}


def write_grid(g: dict, occ: np.ndarray, free: np.ndarray, path: Path) -> None:
    """The base grid's header, its cells as they were but for `occ` (-100) and `free` (100)."""
    cells = g["cells"].copy()
    cells[free] = 100
    cells[occ] = -100
    head = g["blob"][:36]
    Path(path).write_bytes(head + cells.tobytes())


def phantoms(findings: Path, g: dict) -> np.ndarray:
    mask = np.zeros((g["h"], g["w"]), bool)
    try:
        doc = json.loads(Path(findings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return mask
    for f in doc.get("findings") or []:
        if f.get("kind") == "phantom" and f.get("rc"):
            r, c = np.asarray(f["rc"][0]), np.asarray(f["rc"][1])
            ok = (r >= 0) & (r < g["h"]) & (c >= 0) & (c < g["w"])
            mask[r[ok], c[ok]] = True
    return mask


def look(spec: dict, name: str) -> tuple[tuple[float, float, float], np.ndarray, dict]:
    """(pose (x, y, deg), returns [[angle rad, distance m]], status) of one look dir."""
    d = ROOT / spec["looks_dir"] / name
    st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    fixed = POSES_FIXED.get(name)
    src = fixed["pose_of"] if fixed else name
    pose = json.loads((ROOT / spec["looks_dir"] / src / "status.json").read_text(encoding="utf-8"))["pose"]
    pts = []
    for f in sorted(d.glob("scan*.json")):
        for p in json.loads(f.read_text(encoding="utf-8"))["laser_points"]:
            if p.get("valid") and 0.15 < float(p["distance"]) < RAY_MAX_M:
                pts.append((float(p["angle"]), float(p["distance"])))
    return tuple(float(v) for v in pose[:3]), np.asarray(pts, dtype=float).reshape(-1, 2), st


def _rc(g: dict, x, y):
    return (np.floor((np.asarray(y) - g["oy"]) / g["res"]).astype(int),
            np.floor((np.asarray(x) - g["ox"]) / g["res"]).astype(int))


def _inside(g: dict, r, c):
    return (r >= 0) & (r < g["h"]) & (c >= 0) & (c < g["w"])


def _near_mask(g: dict, r, c, radius_m: float) -> np.ndarray:
    """Cells within `radius_m` of the given cells."""
    m = np.zeros((g["h"], g["w"]), bool)
    ok = _inside(g, r, c)
    m[r[ok], c[ok]] = True
    k = int(math.ceil(radius_m / g["res"]))
    out = m.copy()
    h, w = m.shape
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            if dx * dx + dy * dy > k * k or (dx == 0 and dy == 0):
                continue
            ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
            xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
            out[ys, xs] |= m[yd, xd]
    return out


def base_cells(g: dict, pose) -> np.ndarray:
    """The cells whose centre lies under her base at `pose` (x, y, deg)."""
    x, y, deg = pose
    a = math.radians(deg)
    r0, c0 = _rc(g, x, y)
    k = int(math.ceil(math.hypot(BASE_L, BASE_W) / 2 / g["res"])) + 1
    rr, cc = np.mgrid[int(r0) - k:int(r0) + k + 1, int(c0) - k:int(c0) + k + 1]
    px = g["ox"] + (cc + 0.5) * g["res"] - x
    py = g["oy"] + (rr + 0.5) * g["res"] - y
    lx, ly = px * math.cos(a) + py * math.sin(a), -px * math.sin(a) + py * math.cos(a)
    m = (np.abs(lx) <= BASE_L / 2) & (np.abs(ly) <= BASE_W / 2) & _inside(g, rr, cc)
    out = np.zeros((g["h"], g["w"]), bool)
    out[rr[m], cc[m]] = True
    return out


def build(name: str) -> dict:
    spec = NIGHTS[name]
    base = read_grid(ROOT / spec["base_truth"])
    res = base["res"]
    occ0 = base["cells"] < -10
    glass = phantoms(ROOT / spec["base_findings"], base)
    hits = np.zeros(occ0.shape, np.int16)      # looks that hit the cell
    passes = np.zeros(occ0.shape, np.int16)    # looks whose beam passed it (protected cells aside)
    stood = np.zeros(occ0.shape, bool)
    per_look = {}
    for lk in spec["looks"]:
        pose, ad, st = look(spec, lk)
        x, y, deg = pose
        a = math.radians(deg) + ad[:, 0]
        dist = ad[:, 1]
        hx, hy = x + dist * np.cos(a), y + dist * np.sin(a)
        hr, hc = _rc(base, hx, hy)
        protect = _near_mask(base, hr, hc, PROTECT_M)
        hit_l = np.zeros(occ0.shape, bool)
        sel = (dist <= HIT_MAX_M) & _inside(base, hr, hc)
        hit_l[hr[sel], hc[sel]] = True
        pass_l = np.zeros(occ0.shape, bool)
        step = res / 2.0
        for ang, dd in zip(a, dist):
            end = min(dd - CLEAR_BEFORE_M, CLEAR_MAX_M)
            if end <= 0.2:
                continue
            s = np.arange(0.2, end, step)
            r, c = _rc(base, x + s * math.cos(ang), y + s * math.sin(ang))
            ok = _inside(base, r, c)
            pass_l[r[ok], c[ok]] = True
        pass_l &= ~protect & ~glass & ~hit_l
        hits += hit_l
        passes += pass_l
        stood |= base_cells(base, pose)
        per_look[lk] = {"pose": [round(v, 3) for v in pose], "board_pose_at_capture": st.get("pose"),
                        "quality": st.get("quality"), "docking": st.get("docking"), "returns": int(len(ad)),
                        "hit_cells": int(hit_l.sum()), "passed_cells": int(pass_l.sum()),
                        **({"pose_fixed": POSES_FIXED[lk]["why"]} if lk in POSES_FIXED else {})}
    occ = occ0.copy()
    free_now = (passes > hits) & occ0                  # was solid, tonight's beams went through it
    solid_now = (hits > 0) & (hits >= passes)          # tonight's returns
    occ[free_now] = False
    occ[solid_now] = True
    occ[stood] = False
    free = (passes > 0) & ~occ
    out = ROOT / spec["out"]
    out.mkdir(parents=True, exist_ok=True)
    write_grid(base, occ, free, out / "truth.bin")
    shutil.copyfile(ROOT / spec["board"], out / "board.bin")
    new = occ & ~occ0
    gone = occ0 & ~occ
    rows, cols = np.nonzero(new)
    blobs = _blobs(base, new)
    report = {
        "night": name, "built_by": "scripts/floor_sim_night.py", "base_truth": spec["base_truth"],
        "board": spec["board"] + " (copied to board.bin)", "glass_from": spec["base_findings"],
        "dock": list(spec["dock"]),
        "rules": {"RAY_MAX_M": RAY_MAX_M, "CLEAR_BEFORE_M": CLEAR_BEFORE_M, "CLEAR_MAX_M": CLEAR_MAX_M,
                  "HIT_MAX_M": HIT_MAX_M, "PROTECT_M": PROTECT_M},
        "looks": per_look,
        "cells": {"base_solid": int(occ0.sum()), "now_solid": int(occ.sum()), "freed": int(gone.sum()),
                  "added": int(new.sum()), "under_her_base_at_a_look": int((stood & occ0).sum())},
        "added_blobs": blobs,
        "not_seen": "behind her at every look (the lidar's arc -97..+110 deg), under and above the lidar's plane, and "
                    "everything the twelve looks did not reach: the base night's there",
    }
    (out / "build.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report


def _blobs(g: dict, mask: np.ndarray) -> list[dict]:
    """Connected groups (8-neighbour) of added cells: where, how big -- for a person to look at (a passer-by that
    no other look's beam went through stays in)."""
    seen = np.zeros(mask.shape, bool)
    out = []
    for r0, c0 in zip(*np.nonzero(mask)):
        if seen[r0, c0]:
            continue
        stack, cells = [(r0, c0)], []
        seen[r0, c0] = True
        while stack:
            r, c = stack.pop()
            cells.append((r, c))
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < mask.shape[0] and 0 <= cc < mask.shape[1] and mask[rr, cc] and not seen[rr, cc]:
                        seen[rr, cc] = True
                        stack.append((rr, cc))
        rr, cc = np.asarray(cells).T
        x, y = g["ox"] + (cc + 0.5) * g["res"], g["oy"] + (rr + 0.5) * g["res"]
        out.append({"cells": len(cells), "x": [round(float(x.min()), 2), round(float(x.max()), 2)],
                    "y": [round(float(y.min()), 2), round(float(y.max()), 2)]})
    return sorted(out, key=lambda b: -b["cells"])


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    names = argv or sorted(NIGHTS)
    for n in names:
        if n not in NIGHTS:
            print("no such night: %s (have %s)" % (n, ", ".join(sorted(NIGHTS))))
            return 2
        try:
            rep = build(n)
        except OSError as e:
            print("%s: cannot be built here -- %s" % (n, e))
            return 2
        c = rep["cells"]
        print("%s -> %s: solid %d -> %d (freed %d, added %d in %d groups)" % (
            n, NIGHTS[n]["out"], c["base_solid"], c["now_solid"], c["freed"], c["added"], len(rep["added_blobs"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
