#!/usr/bin/env python
"""Put a freshly SLAM-mapped floor into the OLD map's frame, so every recorded spot keeps working.

Owner, 27 Nov 2026: floor 1 is re-mapped tonight with SLAM on. A fresh map starts its own frame
where the board happened to be -- 0.3-1 m and up to ~15 deg off the old one, possibly more -- while
every dock pose, spot, route and tour point in the repo and on the robot is a coordinate in the
OLD frame. So the new grid is moved into the old frame instead of moving every spot.

    python scripts/map_align.py --old OLD.stcm --new NEW.stcm --out ALIGNED.stcm [--report report.png]

* --old / --new: a .stcm, or an explore blob (.bin, the board's GET maps/explore) -- read by content.
  Blobs are enough to ALIGN; --out .stcm needs an .stcm for --new (its other layers are the
  container). --out *.bin writes an explore blob of the aligned grid instead.
* --box XMIN YMIN XMAX YMAX (old frame, m): match only the old map's walls inside it. Floor 1's old
  map still holds the architect's plan, un-turned, as outlines (memory "floor1-plan-tilt": ~10.8 deg
  off the lidar frame the spots were recorded in -- about half the old map's occupied cells, all of
  the offices east of x ~ -2). A new map that sees much of the offices can fit those ghosts better
  than the lobby; the candidate list then shows two answers ~11 deg apart and the run is refused.
  --box round the lobby (where the spots are) settles it on the lidar.

How (numpy only, like map_check):
1. Coarse: every heading in 1 deg steps; the new map's occupied cells rotated and rasterised at
   COARSE_M, FFT-correlated with the old occupancy (max-pooled to COARSE_M, dilated one cell) -- the
   whole map, every translation. A few peaks per heading; the best distinct ones go on.
2. Refine candidates, best peak first: trimmed point-to-point ICP of the new occupied cells onto the
   nearest old occupied cell, thresholds 0.4 m shrinking to 5 cm (exact nearest in the last stages).
   A peak that would slide into an answer already found is skipped, so the list reaches genuinely
   different answers (DISTINCT of them, at most MAX_REFINE refinements).
3. Judge. score = sum over the new wall cells of max(0, 1 - d / 10 cm), d = distance to the nearest
   old wall cell. Distinct answers (RMS displacement over the new map's walls > SAME_M) are compared:
   runner-up score / best score must be at most MAX_RATIO; the best must have MIN_INLIERS new wall
   cells within 10 cm of an old wall, and MIN_FRAC10 of the new wall cells that land on the old map's
   known area; the fit must be tight (MIN_TIGHT of the cells within 10 cm also within 5 cm -- a
   wrong partial fit grazes walls); and the matched walls must pin both directions (`constraint`:
   the weaker / stronger eigenvalue of sum(n n^T) over the matched old walls' normals -- a corridor
   slides along itself). Anything else is refused: nothing is written, exit 2.

Writing: the new grid resampled into the old frame -- same resolution, cells on the old map's lattice
(old origin + k cells), extent = the new map's known cells moved, plus its own unknown border (at
most 2 cells, the board's). Each output cell takes the new map's value at its centre (cell values
kept as they are: -127
occupied, 127 free, 0 unknown, graded in between); if any of 3x3 sub-samples of the cell hits an
occupied cell it takes the most occupied value, so a thin wall never drops out under rotation.

The .stcm's other layers (map_check.clean.stcm keeps them; here the frame moves):
* pose maps (home_dock_pose, point_of_interest): the NEW map's entries are moved by the same
  transform (x, y and yaw; layout of app/map_package._pose_map, every byte accounted for). If the new
  layer is empty and the old map's has entries, those are carried as they are (already in the old
  frame). A pose map that does not parse byte for byte is written EMPTY with a warning -- its numbers
  are in the new frame and would be wrong.
* line maps (virtual walls/tracks), rectangle areas (forbidden), anything else: the binary layout is
  not decoded (empty on floor 1 so far), so the new map's entries cannot be moved. Empty in the new
  map -> the old map's layer is carried verbatim if it has entries (already in the old frame). Entries
  in the new map -> left OUT with a printed warning (the old map's layer is used if it has one,
  otherwise the layer is written empty) -- redraw them on the aligned map.

It never talks to the robot. Uploading (PUT maps/stcm resets the pose and renumbers artifacts) is a
separate step on the owner's go, as with map_check.
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import map_check as mc  # noqa: E402
from app import map_package as mp  # noqa: E402

#: Coarse search: cell (m) and heading step (deg). At 0.2 m and 1 deg the worst heading error,
#: 0.5 deg, moves a wall 25 m from the centre ~22 cm -- inside the one-cell dilation.
COARSE_M = 0.20
STEP_DEG = 1.0
PEAKS_PER_HEADING = 3
#: Coarse peaks kept (best first); closer than COARSE_SAME_M (RMS displacement of the new walls)
#: they are one peak.
COARSE_KEEP = 60
COARSE_SAME_M = 0.6
#: A peak within BASIN_M of an answer already refined is skipped (it slides into it). Refining
#: stops at DISTINCT different answers or MAX_REFINE refinements. Without the skip the 10 best
#: peaks of the real map were all the true answer a few degrees off: runner-up "0%" said nothing.
#: BASIN_M is the coarse peak spacing, not more (review: at 1.0 an answer 0.3-1 m from the best was
#: never refined, so the ratio could not see it).
BASIN_M = 0.6
DISTINCT = 6
MAX_REFINE = 25
#: Refined answers closer than this are the same answer.
SAME_M = 0.30
#: ICP: points used, threshold stages (m); the stages from EXACT_BELOW_M use the exact nearest cell.
#: The first stage is about two coarse cells: wide enough for the coarse error (a cell plus half a
#: heading step), narrow enough that each candidate stays in its own basin -- started at 0.8 m every
#: wrong peak slid into the true one and the runner-up said nothing.
ICP_POINTS = 8000
ICP_STAGES_M = (0.4, 0.25, 0.15, 0.10, 0.07, 0.05)
ICP_ITERS = 40
EXACT_BELOW_M = 0.11
#: Nearest-occupied lookup reaches this far (cells): must cover the first ICP stage.
FIELD_CELLS = 9
#: Judging. score = sum over the new wall cells of max(0, 1 - d / INLIER_M), d = distance to the
#: nearest old wall cell: a cell on a wall counts 1, at 5 cm 0.5, past 10 cm nothing -- a loose
#: partial fit (many cells at 6-10 cm) does not pass for a tight one. MAX_RATIO, measured on the
#: 27 Nov backup moved by a known transform with furniture changed: runner-up / best 0.30 (whole
#: map), 0.26 (the lobby alone), 0.24 (lobby, --box); a new map that also sees the offices where
#: they really are lets the old map's un-turned plan compete: 0.73 with the PLAN winning (10.8 deg
#: off), 0.55 with the lidar winning. 0.5 refuses both; --box round the lobby settles them. Counted
#: in whole cells within 10 cm instead the legitimate runner-up was 0.42 and the ghosts 0.74 / 0.63.
INLIER_M = 0.10
TIGHT_M = 0.05
MAX_RATIO = 0.50
MIN_INLIERS = 200
MIN_FRAC10 = 0.35
MIN_CONSTRAINT = 0.04
#: Tightness = cells within 5 cm / cells within 10 cm. A true fit of two lidar maps of one building
#: puts its walls ON the old walls; a wrong partial fit grazes them. Measured (27 Nov backup, moved,
#: furniture changed): true fits 0.86-0.99 (0.83 for real walls on the un-turned plan), wrong
#: partial fits 0.54-0.59 -- independent of how much furniture changed, unlike the fractions.
#: Partial fits onto the plan ghost reached 0.66-0.72: this gate is for loose fits, the ratio is
#: what refuses ghosts.
MIN_TIGHT = 0.65
#: Output-cell sub-samples per axis (occupied wins).
SUPERSAMPLE = 3
#: Unknown border round the known cells of the written grid: the new map's own, at most this --
#: the board's convention (the 27 Nov backup: exactly 2 cells on all four sides).
BORDER_CELLS = 2


# ---- frames ------------------------------------------------------------------------------------
@dataclass
class Rigid:
    """new -> old: p_old = R(yaw) p_new + (x, y)."""
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0

    def apply(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=float).reshape(-1, 2)
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        return np.column_stack([self.x + c * p[:, 0] - s * p[:, 1], self.y + s * p[:, 0] + c * p[:, 1]])

    def inverse(self) -> "Rigid":
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        return Rigid(-(c * self.x + s * self.y), -(-s * self.x + c * self.y), -self.yaw)

    def pose(self, x: float, y: float, yaw: float) -> tuple[float, float, float]:
        px, py = self.apply([[x, y]])[0]
        return float(px), float(py), wrap(yaw + self.yaw)

    def __str__(self) -> str:
        return "x %+.3f m  y %+.3f m  yaw %+.2f deg" % (self.x, self.y, math.degrees(self.yaw))


def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def kabsch(P: np.ndarray, Q: np.ndarray) -> Rigid:
    """The rigid motion taking P onto Q in least squares (2-D closed form)."""
    pc, qc = P.mean(axis=0), Q.mean(axis=0)
    a, b = P - pc, Q - qc
    yaw = math.atan2(float((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum()), float((a * b).sum()))
    c, s = math.cos(yaw), math.sin(yaw)
    return Rigid(float(qc[0] - (c * pc[0] - s * pc[1])), float(qc[1] - (s * pc[0] + c * pc[1])), yaw)


def spread(pts: np.ndarray) -> tuple[float, float, float]:
    """(mean x, mean y, total variance) of a point set -- all rms_apart needs."""
    p = np.asarray(pts, dtype=float).reshape(-1, 2)
    return float(p[:, 0].mean()), float(p[:, 1].mean()), float(p.var(axis=0).sum())


def rms_apart(a: Rigid, b: Rigid, pts) -> float:
    """RMS distance between where a and b put the same points. Closed form: with A = R_a - R_b
    (a rotation scaled by k, k^2 = 2 - 2 cos(dyaw)), E|A p + dt|^2 = k^2 var(p) + |A mean + dt|^2."""
    mx, my, var = pts if isinstance(pts, tuple) else spread(pts)
    k2 = 2.0 - 2.0 * math.cos(a.yaw - b.yaw)
    (ax, ay), = a.apply([[mx, my]])
    (bx, by), = b.apply([[mx, my]])
    return math.sqrt(max(0.0, k2 * var + (ax - bx) ** 2 + (ay - by) ** 2))


# ---- maps --------------------------------------------------------------------------------------
@dataclass
class MapFile:
    grid: mc.Grid
    blob: bytes | None = None          # the .stcm, when it is one
    path: str = ""

    @property
    def is_stcm(self) -> bool:
        return self.blob is not None


def load(path: str | Path) -> MapFile:
    data = Path(path).read_bytes()
    if data[:4] == b"STCM":
        return MapFile(mc.parse_stcm(data), data, str(path))
    return MapFile(mc.parse_explore(data), None, str(path))


def occupied_points(grid: mc.Grid) -> np.ndarray:
    r, c = np.nonzero(grid.occ())
    x, y = grid.world(r, c)
    return np.column_stack([x, y]).astype(float)


def _shift(mask: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """out[r, c] = mask[r + dy, c + dx] (False off the edge)."""
    h, w = mask.shape
    out = np.zeros_like(mask)
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[ys, xs] = mask[yd, xd]
    return out


class Target:
    """The old map as something to match against: its occupied cells (inside --box), a
    nearest-occupied-cell field for ICP, and its known area."""

    def __init__(self, grid: mc.Grid, box=None) -> None:
        self.g = grid
        occ = grid.occ()
        known = occ | grid.free()
        if box is not None:
            x0, y0, x1, y1 = box
            cx, cy = grid.world(np.arange(grid.h)[:, None], np.arange(grid.w)[None, :])
            inside = (cx >= x0) & (cx <= x1) & (cy >= y0) & (cy <= y1)
            occ, known = occ & inside, known & inside
        self.occ, self.known = occ, mc._dilate(known, 2)
        self.n_occ = int(occ.sum())
        h, w = occ.shape
        self.dr = np.zeros((h, w), np.int16)
        self.dc = np.zeros((h, w), np.int16)
        self.has = np.zeros((h, w), bool)
        offs = sorted((dy * dy + dx * dx, dy, dx) for dy in range(-FIELD_CELLS, FIELD_CELLS + 1)
                      for dx in range(-FIELD_CELLS, FIELD_CELLS + 1) if dy * dy + dx * dx <= FIELD_CELLS ** 2)
        for _d2, dy, dx in offs:
            hit = _shift(occ, dy, dx) & ~self.has
            if hit.any():
                self.dr[hit], self.dc[hit] = dy, dx
                self.has |= hit
        # The exact lookup's window, k cells each way: a point lies in its cell, so a cell k + 1
        # away is at least k + 0.5 cells off -- past the largest distance the exact lookup must
        # get right (k = 2 at 5 cm; 7 x 7 was two-thirds of the run time for nothing). The
        # occupancy gets a k-cell border so the window needs no bounds checks.
        k = self.k = max(1, math.ceil(max(EXACT_BELOW_M, INLIER_M) / grid.res - 0.5))
        self.occ_pad = np.zeros((h + 2 * k, w + 2 * k), bool)
        self.occ_pad[k:k + h, k:k + w] = occ

    def cells(self, pts: np.ndarray):
        g = self.g
        col = np.floor((pts[:, 0] - g.ox) / g.res).astype(np.int64)
        row = np.floor((pts[:, 1] - g.oy) / g.res).astype(np.int64)
        inside = (col >= 0) & (col < g.w) & (row >= 0) & (row < g.h)
        return row, col, inside

    def nearest(self, pts: np.ndarray, exact: bool):
        """Distance (m; inf = none within reach) and the nearest old occupied cell centre per point.
        Not exact: the occupied cell nearest the point's CELL (off by under a cell). Exact: also
        every occupied cell within self.k of the point's cell, so a match under EXACT_BELOW_M or
        INLIER_M is exact. Points off the old grid: the field only."""
        g = self.g
        fx, fy = (pts[:, 0] - g.ox) / g.res, (pts[:, 1] - g.oy) / g.res       # in cells
        col, row = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64)
        inside = (col >= 0) & (col < g.w) & (row >= 0) & (row < g.h)
        rr, cc = np.where(inside, row, 0), np.where(inside, col, 0)
        ok = inside & self.has[rr, cc]
        ncx, ncy = cc + self.dc[rr, cc] + 0.5, rr + self.dr[rr, cc] + 0.5
        d = np.where(ok, np.hypot(fx - ncx, fy - ncy), np.inf)
        if exact and inside.any():
            k = np.nonzero(inside)[0]
            r0, c0, px, py = rr[k], cc[k], fx[k], fy[k]
            best, bx, by = d[k], ncx[k], ncy[k]
            n = self.k
            for dy in range(-n, n + 1):
                for dx in range(-n, n + 1):
                    hit = self.occ_pad[r0 + dy + n, c0 + dx + n]
                    if not hit.any():
                        continue
                    cx, cy = c0 + dx + 0.5, r0 + dy + 0.5
                    dd = np.where(hit, np.hypot(px - cx, py - cy), np.inf)
                    better = dd < best
                    best = np.where(better, dd, best)
                    bx, by = np.where(better, cx, bx), np.where(better, cy, by)
            d[k], ncx[k], ncy[k] = best, bx, by
        return d * g.res, np.column_stack([g.ox + ncx * g.res, g.oy + ncy * g.res])

    def normals(self, pts: np.ndarray) -> np.ndarray:
        """Unit normal of the old wall at each (matched) old cell centre: the minor axis of the
        occupied cells within 2 cells. Rows of nan where the neighbourhood is a blob, not a wall."""
        g = self.g
        row, col, inside = self.cells(pts)
        sxx = np.zeros(len(pts))
        syy = np.zeros(len(pts))
        sxy = np.zeros(len(pts))
        n = np.zeros(len(pts))
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                r2, c2 = row + dy, col + dx
                ins = (r2 >= 0) & (r2 < g.h) & (c2 >= 0) & (c2 < g.w)
                hit = ins & self.occ[np.where(ins, r2, 0), np.where(ins, c2, 0)]
                sxx += hit * dx * dx
                syy += hit * dy * dy
                sxy += hit * dx * dy
                n += hit
        n = np.maximum(n, 1)
        sxx, syy, sxy = sxx / n, syy / n, sxy / n
        # the 2x2 covariance's eigen-system; the normal is the smaller eigenvalue's vector
        tr, det = sxx + syy, sxx * syy - sxy * sxy
        disc = np.sqrt(np.maximum(tr * tr / 4 - det, 0))
        lo, hi = tr / 2 - disc, tr / 2 + disc
        vx, vy = sxy, lo - sxx
        flat = np.hypot(vx, vy) < 1e-9
        vx, vy = np.where(flat, np.where(sxx <= syy, 1.0, 0.0), vx), np.where(flat, np.where(sxx <= syy, 0.0, 1.0), vy)
        norm = np.hypot(vx, vy)
        out = np.column_stack([vx / norm, vy / norm])
        out[(hi <= 0) | (lo > 0.5 * hi)] = np.nan          # a lone cell or a round blob: no direction
        return out


# ---- the search --------------------------------------------------------------------------------
@dataclass
class Fit:
    t: Rigid
    inl5: int = 0
    inl10: int = 0
    overlap: int = 0
    constraint: float = 0.0
    coarse: float = 0.0
    score: float = 0.0

    @property
    def frac5(self) -> float:
        return self.inl5 / self.overlap if self.overlap else 0.0

    @property
    def frac10(self) -> float:
        return self.inl10 / self.overlap if self.overlap else 0.0


@dataclass
class Result:
    best: Fit | None
    runner: Fit | None
    fits: list = field(default_factory=list)
    ratio: float = 1.0
    problems: list = field(default_factory=list)
    n_points: int = 0

    @property
    def ok(self) -> bool:
        return self.best is not None and not self.problems


def _good_size(n: int) -> int:
    while True:
        m = n
        for p in (2, 3, 5):
            while m % p == 0:
                m //= p
        if m == 1:
            return n
        n += 1


def coarse_candidates(target: Target, P: np.ndarray, *, step_deg: float = STEP_DEG,
                      cell_m: float = COARSE_M, keep: int = COARSE_KEEP) -> list[tuple[float, Rigid]]:
    g = target.g
    f = max(1, int(round(cell_m / g.res)))
    cell = f * g.res
    H, W = -(-g.h // f), -(-g.w // f)
    pad = np.zeros((H * f, W * f), bool)
    pad[:g.h, :g.w] = target.occ
    A = mc._dilate(pad.reshape(H, f, W, f).any(axis=(1, 3)), 1).astype(np.float64)
    c0 = P.mean(axis=0)
    P0 = P - c0
    half = float(np.hypot(P0[:, 0], P0[:, 1]).max()) + cell
    D = int(math.ceil(2 * half / cell)) + 1
    Hp, Wp = _good_size(H + D), _good_size(W + D)
    Ap = np.zeros((Hp, Wp))
    Ap[:H, :W] = A
    FA = np.fft.rfft2(Ap)
    sample = spread(P)
    sup = max(1, int(math.ceil(COARSE_SAME_M / cell)))
    peaks = []
    for deg in np.arange(0.0, 360.0, step_deg):
        th = math.radians(float(deg))
        c, s = math.cos(th), math.sin(th)
        qx, qy = c * P0[:, 0] - s * P0[:, 1], s * P0[:, 0] + c * P0[:, 1]
        i = np.floor((qy + half) / cell).astype(np.int64)
        j = np.floor((qx + half) / cell).astype(np.int64)
        K = np.bincount(i * Wp + j, minlength=Hp * Wp).astype(np.float64).reshape(Hp, Wp)
        S = np.fft.irfft2(FA * np.conj(np.fft.rfft2(K)), s=(Hp, Wp))
        for _ in range(PEAKS_PER_HEADING):
            k = int(np.argmax(S))
            score = float(S.flat[k])
            if score <= 0.5:
                break
            u, v = divmod(k, Wp)
            S[np.ix_(np.arange(u - sup, u + sup + 1) % Hp, np.arange(v - sup, v + sup + 1) % Wp)] = -1
            uu = u - Hp if u >= H else u
            vv = v - Wp if v >= W else v
            # a point in K cell (i, j) lands in A cell (i + uu, j + vv)
            tx = g.ox + vv * cell + half
            ty = g.oy + uu * cell + half
            peaks.append((score, Rigid(tx - (c * c0[0] - s * c0[1]), ty - (s * c0[0] + c * c0[1]), th)))
    peaks.sort(key=lambda t: -t[0])
    out: list[tuple[float, Rigid]] = []
    for score, t in peaks:
        if all(rms_apart(t, o, sample) > COARSE_SAME_M for _s, o in out):
            out.append((score, t))
            if len(out) >= keep:
                break
    return out


def icp(target: Target, P: np.ndarray, t: Rigid, stages=ICP_STAGES_M) -> Rigid:
    for thr in stages:
        exact = thr < EXACT_BELOW_M
        for _ in range(ICP_ITERS):
            d, M = target.nearest(t.apply(P), exact)
            ok = d < thr
            if ok.sum() < 10:
                return t
            n = kabsch(P[ok], M[ok])
            moved = math.hypot(n.x - t.x, n.y - t.y) + abs(wrap(n.yaw - t.yaw)) * 10
            t = n
            if moved < 1e-5:
                break
    return t


def judge(target: Target, P: np.ndarray, t: Rigid) -> Fit:
    Q = t.apply(P)
    d, M = target.nearest(Q, True)
    row, col, inside = target.cells(Q)
    on_known = inside & target.known[np.where(inside, row, 0), np.where(inside, col, 0)]
    inl10 = d <= INLIER_M
    fit = Fit(t, int((d <= TIGHT_M).sum()), int(inl10.sum()), int((on_known | inl10).sum()))
    fit.score = float(np.clip(1.0 - d / INLIER_M, 0.0, 1.0).sum())
    if inl10.sum() >= 3:
        nrm = target.normals(M[inl10])
        nrm = nrm[np.isfinite(nrm).all(axis=1)]
        if len(nrm):
            ev = np.linalg.eigvalsh(nrm.T @ nrm / len(nrm))
            fit.constraint = float(ev[0] / ev[1]) if ev[1] > 0 else 0.0
    return fit


def align(old: mc.Grid, new: mc.Grid, *, box=None, max_ratio: float = MAX_RATIO, min_frac: float = MIN_FRAC10,
          step_deg: float = STEP_DEG, log=print) -> Result:
    if abs(old.res - new.res) > 1e-6:
        log("note: resolutions differ (old %.4f, new %.4f) -- matching works in metres" % (old.res, new.res))
    target = Target(old, box)
    P = occupied_points(new)
    res = Result(None, None, n_points=len(P))
    if target.n_occ < 50 or len(P) < 50:
        res.problems.append("too few occupied cells to match (old %d%s, new %d)" % (
            target.n_occ, " inside --box" if box else "", len(P)))
        return res
    rng = np.random.default_rng(0)
    Pi = P[rng.permutation(len(P))[:ICP_POINTS]] if len(P) > ICP_POINTS else P
    cands = coarse_candidates(target, P, step_deg=step_deg, keep=COARSE_KEEP)
    fits: list[Fit] = []
    sample = spread(P)
    refined = 0
    for score, t in cands:
        # a peak this close to an answer already found slides into it: refining it again would
        # only fill the list with copies of the best and leave the real runner-up unexamined
        if any(rms_apart(t, o.t, sample) < BASIN_M for o in fits):
            continue
        f = judge(target, P, icp(target, Pi, t))
        f.coarse = score
        refined += 1
        same = [o for o in fits if rms_apart(o.t, f.t, sample) < SAME_M]
        if same:
            if f.score > same[0].score:
                fits[fits.index(same[0])] = f
        else:
            fits.append(f)
        if len(fits) >= DISTINCT or refined >= MAX_REFINE:
            break
    fits.sort(key=lambda f: -f.score)
    res.fits = fits
    if not fits:
        res.problems.append("no candidate survived")
        return res
    res.best = fits[0]
    res.runner = fits[1] if len(fits) > 1 else None
    res.ratio = res.runner.score / res.best.score if res.runner and res.best.score else 0.0
    b = res.best
    if b.inl10 < MIN_INLIERS:
        res.problems.append("only %d new wall cells within %.0f cm of the old walls (need %d)" % (
            b.inl10, INLIER_M * 100, MIN_INLIERS))
    if b.frac10 < min_frac:
        res.problems.append("only %.0f%% of the new walls over the old map lie on old walls (need %.0f%%)" % (
            100 * b.frac10, 100 * min_frac))
    if res.ratio > max_ratio:
        r = res.runner
        res.problems.append(
            "not unique: another answer %.2f m / %.1f deg away scores %.0f%% of the best (max %.0f%%) -- two strong "
            "answers usually mean the old map holds walls drawn in another frame (floor 1: the un-turned architect "
            "plan, ~10.8 deg off the lidar); rerun with --box round the area the spots are in" % (
                rms_apart(b.t, r.t, sample), abs(math.degrees(wrap(r.t.yaw - b.t.yaw))), 100 * res.ratio, 100 * max_ratio))
    if b.inl10 and b.inl5 / b.inl10 < MIN_TIGHT:
        res.problems.append("a loose fit: only %.0f%% of the new wall cells within 10 cm lie within 5 cm (need %.0f%%)" % (
            100 * b.inl5 / b.inl10, 100 * MIN_TIGHT))
    if b.constraint < MIN_CONSTRAINT:
        res.problems.append("the matched walls do not pin both directions (constraint %.3f < %.2f): a corridor slides" % (
            b.constraint, MIN_CONSTRAINT))
    return res


# ---- resampling into the old frame ---------------------------------------------------------------
def _border(grid: mc.Grid) -> int:
    known = grid.cells != 0
    if not known.any():
        return 2
    rows, cols = np.nonzero(known.any(axis=1))[0], np.nonzero(known.any(axis=0))[0]
    return max(0, min(int(rows[0]), int(cols[0]), grid.h - 1 - int(rows[-1]), grid.w - 1 - int(cols[-1])))


def resample(new: mc.Grid, t: Rigid, lattice: mc.Grid) -> mc.Grid:
    """The new grid in the old frame (t: new -> old), on `lattice`'s cell lattice when the
    resolutions agree. Extent: the new map's known cells moved, plus its own unknown border (at most
    BORDER_CELLS)."""
    res = new.res
    known = new.cells != 0
    if known.any():
        # the known cells themselves, moved: the box of the moved box grew a 843 x 482 map to
        # 951 x 732 at 11 deg
        r, c = np.nonzero(known)
        q = t.apply(np.column_stack(new.world(r, c)))
    else:
        q = t.apply([[new.ox + a * new.w * res, new.oy + b * new.h * res] for a in (0, 1) for b in (0, 1)])
    m = min(_border(new), BORDER_CELLS) * res + res * 0.71
    xmin, ymin = q.min(axis=0) - m
    xmax, ymax = q.max(axis=0) + m
    if abs(lattice.res - res) < 1e-6:
        bx, by = lattice.ox, lattice.oy
    else:
        bx, by = 0.0, 0.0
    ox = float(np.float32(bx + math.floor((xmin - bx) / res + 1e-9) * res))
    oy = float(np.float32(by + math.floor((ymin - by) / res + 1e-9) * res))
    w = int(math.ceil((xmax - ox) / res - 1e-9))
    h = int(math.ceil((ymax - oy) / res - 1e-9))
    inv = t.inverse()
    out = np.zeros((h, w), np.int8)
    cols_, rows_ = np.meshgrid(np.arange(w), np.arange(h))
    offs = (np.arange(SUPERSAMPLE) + 0.5) / SUPERSAMPLE - 0.5
    centre = SUPERSAMPLE // 2
    worst = np.full((h, w), 127, np.int16)
    for a, oyy in enumerate(offs):
        for b, oxx in enumerate(offs):
            px = ox + (cols_ + 0.5 + oxx) * res
            py = oy + (rows_ + 0.5 + oyy) * res
            p = inv.apply(np.column_stack([px.ravel(), py.ravel()]))
            c = np.floor((p[:, 0] - new.ox) / new.res).astype(np.int64)
            r = np.floor((p[:, 1] - new.oy) / new.res).astype(np.int64)
            ins = (c >= 0) & (c < new.w) & (r >= 0) & (r < new.h)
            v = np.zeros(len(p), np.int16)
            v[ins] = new.cells[r[ins], c[ins]]
            v = v.reshape(h, w)
            if a == centre and b == centre:
                out = v.astype(np.int8)
            worst = np.where(v < worst, v, worst)
    occ = worst < mc.OCC_BELOW
    out[occ] = worst[occ].astype(np.int8)
    return mc.Grid(out, ox, oy, res, mp.explore_header(ox, oy, w, h, res))


# ---- the .stcm ---------------------------------------------------------------------------------
@dataclass
class Layer:
    keys: list            # [(key str, value str)] in file order
    payload: bytes

    def get(self, k: str, default=None):
        for a, b in self.keys:
            if a == k:
                return b
        return default

    def set(self, k: str, v: str) -> None:
        for i, (a, _b) in enumerate(self.keys):
            if a == k:
                self.keys[i] = (a, v)
                return
        self.keys.append((k, v))

    def encode(self) -> bytes:
        meta = struct.pack("<H", len(self.keys))
        for a, b in self.keys:
            ab, bb = a.encode("utf-8"), b.encode("utf-8")
            meta += struct.pack("<H", len(ab)) + ab + struct.pack("<H", len(bb)) + bb
        return struct.pack("<I", 4 + len(meta) + len(self.payload)) + meta + self.payload

    @property
    def usage(self) -> str:
        return self.get("usage", "")

    @property
    def empty(self) -> bool:
        return int(self.get("count") or 0) == 0 and not self.payload


def read_layers(blob: bytes) -> tuple[bytes, list[Layer]]:
    """The .stcm's header bytes and its layers, keys in file order (map_check._stcm_layers'
    reading, kept lossless: encode() gives the same bytes back)."""
    (hl,) = struct.unpack_from("<H", blob, 4)
    layers = []
    for kv, p, end in mc._stcm_layers(blob):
        layers.append(Layer(list(kv.items()), bytes(blob[p:end])))
    return bytes(blob[:hl]), layers


def write_layers(header: bytes, layers: list[Layer]) -> bytes:
    head = bytearray(header)
    struct.pack_into("<I", head, 0x0C, len(layers))
    return bytes(head) + b"".join(l.encode() for l in layers)


def _pose_offsets(data: bytes, count: int):
    """Byte offsets of each entry's x/y/yaw float32s, or None unless every byte is accounted for
    (app/map_package._pose_map's layout)."""
    pos, offs = 0, []
    try:
        for _ in range(count):
            (n,) = struct.unpack_from("<H", data, pos)
            data[pos + 2:pos + 2 + n].decode("utf-8")
            pos += 2 + n + 1
            struct.unpack_from("<fff", data, pos)
            offs.append(pos)
            pos += 12 + 1
            (k,) = struct.unpack_from("<H", data, pos)
            pos += 2
            for _ in range(2 * k):
                (a,) = struct.unpack_from("<H", data, pos)
                data[pos + 2:pos + 2 + a].decode("utf-8")
                pos += 2 + a
    except (struct.error, UnicodeDecodeError):
        return None
    return offs if pos == len(data) else None


def _pose_entries(layer: Layer):
    entries = mp._pose_map(layer.payload, int(layer.get("count") or 0))
    return entries or []


def move_poses(layer: Layer, t: Rigid) -> Layer | None:
    offs = _pose_offsets(layer.payload, int(layer.get("count") or 0))
    if offs is None:
        return None
    data = bytearray(layer.payload)
    for o in offs:
        x, y, yaw = struct.unpack_from("<fff", data, o)
        struct.pack_into("<fff", data, o, *t.pose(x, y, yaw))
    return Layer(list(layer.keys), bytes(data))


def _emptied(layer: Layer) -> Layer:
    out = Layer(list(layer.keys), b"")
    out.set("count", "0")
    return out


def aligned_stcm(new_blob: bytes, grid: mc.Grid, t: Rigid, old_blob: bytes | None = None, log=print) -> bytes:
    """The new .stcm with its grid replaced by `grid` (already in the old frame) and its other
    layers moved into the old frame -- or carried from the old map, or left out with a warning."""
    header, layers = read_layers(new_blob)
    old_layers = {}
    if old_blob is not None:
        for l in read_layers(old_blob)[1]:
            old_layers.setdefault(l.usage, l)
    out = []
    saw_grid = False
    for layer in layers:
        usage, kind = layer.usage, layer.get("type") or ""
        old = old_layers.get(usage)
        if usage == "explore":
            if saw_grid:
                raise ValueError("more than one explore layer")
            saw_grid = True
            l = Layer(list(layer.keys), grid.cells.astype(np.int8).tobytes())
            l.set("dimension_width", str(grid.w))
            l.set("dimension_height", str(grid.h))
            l.set("origin_x", repr(float(np.float32(grid.ox))))
            l.set("origin_y", repr(float(np.float32(grid.oy))))
            out.append(l)
        elif layer.empty:
            if old is not None and not old.empty and (old.get("type") or "") == kind:
                log("%s: empty in the new map; the old map's %s entries carried as they are (already in the old frame)"
                    % (usage, old.get("count")))
                out.append(old)
            else:
                out.append(layer)
        elif "pose-map" in kind:
            moved = move_poses(layer, t)
            if moved is None:
                log("WARNING %s: %s entries that do not parse byte for byte -- LEFT OUT (written empty); "
                    "their numbers are in the new frame" % (usage, layer.get("count")))
                out.append(_emptied(layer))
                continue
            for e_new, e_out in zip(_pose_entries(layer), _pose_entries(moved)):
                line = "%s %r: new frame (%.3f, %.3f) %.1f deg -> old frame (%.3f, %.3f) %.1f deg" % (
                    usage, e_new["id"], *e_new["pose"], *e_out["pose"])
                near = [e for e in (_pose_entries(old) if old is not None else [])]
                if near:
                    o = min(near, key=lambda e: math.hypot(e["pose"][0] - e_out["pose"][0], e["pose"][1] - e_out["pose"][1]))
                    line += "   (old map's nearest %r %.2f m away, %.1f deg)" % (
                        o["id"], math.hypot(o["pose"][0] - e_out["pose"][0], o["pose"][1] - e_out["pose"][1]),
                        abs((o["pose"][2] - e_out["pose"][2] + 180) % 360 - 180))
                log(line)
            out.append(moved)
        else:
            if old is not None and not old.empty and (old.get("type") or "") == kind:
                log("WARNING %s: the new map's %s entries are LEFT OUT (layout not decoded, cannot be moved); "
                    "the old map's %s entries kept (already in the old frame)" % (usage, layer.get("count"), old.get("count")))
                out.append(old)
            else:
                log("WARNING %s: the new map's %s entries are LEFT OUT (layout not decoded, cannot be moved) -- "
                    "written empty; redraw them on the aligned map" % (usage, layer.get("count")))
                out.append(_emptied(layer))
    if not saw_grid:
        raise ValueError("the new .stcm has no explore layer")
    have = {l.usage for l in layers}
    for usage, l in old_layers.items():
        if usage not in have and usage != "explore" and not l.empty:
            log("WARNING %s: only the old map has this layer (%s entries) -- not carried" % (usage, l.get("count")))
    return write_layers(header, out)


# ---- picture -----------------------------------------------------------------------------------
def draw_report(path: str | Path, old: mc.Grid, aligned: mc.Grid, res: Result, box=None) -> None:
    from PIL import Image, ImageDraw

    def extent(g):
        k = g.cells != 0
        if not k.any():
            return g.ox, g.oy, g.ox + g.w * g.res, g.oy + g.h * g.res
        rows, cols = np.nonzero(k.any(axis=1))[0], np.nonzero(k.any(axis=0))[0]
        return g.ox + cols[0] * g.res, g.oy + rows[0] * g.res, g.ox + (cols[-1] + 1) * g.res, g.oy + (rows[-1] + 1) * g.res

    e1, e2 = extent(old), extent(aligned)
    x0, y0 = min(e1[0], e2[0]) - 0.5, min(e1[1], e2[1]) - 0.5
    x1, y1 = max(e1[2], e2[2]) + 0.5, max(e1[3], e2[3]) + 0.5
    px = 0.04
    W, H = int((x1 - x0) / px) + 1, int((y1 - y0) / px) + 1
    img = np.full((H, W, 3), 255, np.uint8)

    def paint(g, mask, colour):
        r, c = np.nonzero(mask)
        x, y = g.world(r, c)
        u = ((x - x0) / px).astype(int)
        v = (H - 1 - (y - y0) / px).astype(int)
        ok = (u >= 0) & (u < W) & (v >= 0) & (v < H)
        for du in (0, 1):
            for dv in (0, 1):
                uu, vv = np.clip(u[ok] + du, 0, W - 1), np.clip(v[ok] + dv, 0, H - 1)
                img[vv, uu] = colour

    paint(old, old.free(), (236, 236, 236))
    paint(old, old.occ(), (150, 150, 150))
    paint(aligned, aligned.occ(), (220, 30, 30))
    pic = Image.fromarray(img)
    dr = ImageDraw.Draw(pic)
    if box is not None:
        bx0, by0, bx1, by1 = box
        dr.rectangle([(bx0 - x0) / px, H - 1 - (by1 - y0) / px, (bx1 - x0) / px, H - 1 - (by0 - y0) / px],
                     outline=(30, 90, 220), width=2)
    lines = ["grey = old map walls, red = new map walls moved into the old frame"]
    if res.best is not None:
        b = res.best
        lines.append("new -> old: %s" % b.t)
        lines.append("within 5 cm %.0f%%, 10 cm %.0f%% (%d cells); runner-up %.0f%% of best; constraint %.2f" % (
            100 * b.frac5, 100 * b.frac10, b.inl10, 100 * res.ratio, b.constraint))
    lines.append("REFUSED: " + "; ".join(res.problems) if res.problems else "unique: written")
    for i, s in enumerate(lines):
        dr.text((8, 6 + 14 * i), s, fill=(0, 0, 0) if i < len(lines) - 1 or not res.problems else (200, 0, 0))
    pic.save(path)


# ---- the command -------------------------------------------------------------------------------
def report(res: Result, log=print, max_ratio: float = MAX_RATIO) -> None:
    log("new map: %d occupied cells matched" % res.n_points)
    if res.fits:
        log("distinct answers (new -> old), best first:")
        for i, f in enumerate(res.fits[:6]):
            log("  %d. %s   score %8.0f   within 5 cm %5.1f%%  10 cm %5.1f%%  (%d of %d cells)  constraint %.2f" % (
                i + 1, f.t, f.score, 100 * f.frac5, 100 * f.frac10, f.inl10, f.overlap, f.constraint))
    if res.best is not None:
        b = res.best
        log("")
        log("TRANSFORM new -> old: %s" % b.t)
        log("  (a point p in the new map is at R(yaw) p + (x, y) in the old frame)")
        log("CONFIDENCE: within 5 cm %.1f%%, within 10 cm %.1f%% of the new walls that land on the old map's known area; "
            "best distinct runner-up scores %.0f%% of the best (refused above %.0f%%); tightness %.2f (refused below %.2f); "
            "constraint %.2f (refused below %.2f)" % (
                100 * b.frac5, 100 * b.frac10, 100 * res.ratio, 100 * max_ratio, b.inl5 / max(1, b.inl10), MIN_TIGHT,
                b.constraint, MIN_CONSTRAINT))
    for p in res.problems:
        log("REFUSED: " + p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--old", required=True, help="the map whose frame the spots are in (.stcm or explore .bin)")
    ap.add_argument("--new", required=True, help="the fresh map (.stcm or explore .bin)")
    ap.add_argument("--out", help="ALIGNED.stcm (needs --new .stcm) or ALIGNED.bin (explore blob)")
    ap.add_argument("--report", help="overlay picture (.png)")
    ap.add_argument("--box", type=float, nargs=4, metavar=("XMIN", "YMIN", "XMAX", "YMAX"),
                    help="match only the old map's walls inside this box (old frame, m)")
    ap.add_argument("--max-ratio", type=float, default=MAX_RATIO,
                    help="refuse when the best distinct runner-up scores more than this share of the best (default %(default)s)")
    ap.add_argument("--min-frac", type=float, default=MIN_FRAC10,
                    help="refuse when fewer of the new walls over the old map lie within 10 cm of old walls (default %(default)s)")
    a = ap.parse_args(argv)

    old, new = load(a.old), load(a.new)
    out = Path(a.out) if a.out else None
    if out is not None and out.suffix.lower() == ".stcm" and not new.is_stcm:
        print("--out .stcm needs --new to be an .stcm (its layers are the container); give --out *.bin for an explore blob")
        return 1
    print("old: %s  %dx%d @ %.3f m, origin (%.3f, %.3f)" % (old.path, old.grid.w, old.grid.h, old.grid.res, old.grid.ox, old.grid.oy))
    print("new: %s  %dx%d @ %.3f m, origin (%.3f, %.3f)" % (new.path, new.grid.w, new.grid.h, new.grid.res, new.grid.ox, new.grid.oy))
    if a.box:
        print("matching only the old map inside x %.2f..%.2f, y %.2f..%.2f" % (a.box[0], a.box[2], a.box[1], a.box[3]))
    res = align(old.grid, new.grid, box=a.box, max_ratio=a.max_ratio, min_frac=a.min_frac)
    report(res, max_ratio=a.max_ratio)
    aligned = resample(new.grid, res.best.t, old.grid) if res.best is not None else None
    if a.report and aligned is not None:
        draw_report(a.report, old.grid, aligned, res, a.box)
        print("picture: %s" % a.report)
    if not res.ok:
        print("nothing written")
        return 2
    if out is None:
        return 0
    if out.suffix.lower() == ".stcm":
        blob = aligned_stcm(new.blob, aligned, res.best.t, old.blob)
        back = mc.parse_stcm(blob)
        wrong = []
        if back.cells.shape != aligned.cells.shape or not np.array_equal(back.cells, aligned.cells):
            wrong.append("cells")
        if abs(back.ox - aligned.ox) > 1e-6 or abs(back.oy - aligned.oy) > 1e-6 or abs(back.res - aligned.res) > 1e-6:
            wrong.append("origin/resolution")
        if [l.usage for l in read_layers(blob)[1]] != [l.usage for l in read_layers(new.blob)[1]]:
            wrong.append("layer list")
        if any(not l["read"] for l in mp.stcm_layers(blob) if "pose-map" in (l["type"] or "")):
            wrong.append("a pose layer")
        if wrong:
            raise SystemExit("the written .stcm does not read back right (%s) -- not written" % ", ".join(wrong))
    else:
        blob = mp.explore_blob(aligned)
    out.write_bytes(blob)
    print("written: %s  %dx%d @ %.3f m, origin (%.3f, %.3f) in the old frame, %d bytes" % (
        out, aligned.w, aligned.h, aligned.res, aligned.ox, aligned.oy, len(blob)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
