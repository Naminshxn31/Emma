"""scripts/map_align.py: a freshly SLAM-mapped floor put into the OLD map's frame.

Owner, 27 Nov 2026: floor 1 is re-mapped tonight and every spot, route, dock and tour point is
a coordinate in the old frame. What is held here: a known motion of a map is found again to
2 cm / 0.3 deg with furniture changed; the written .stcm reads back with its grid on the old
map's lattice, its dock markers back where the old map had them, and re-aligns to the old map
at identity; a map that fits two ways (a plain room turned 180 deg, a piece of a corridor) is
refused; and, on the real backup, the old map's un-turned architect plan (memory
"floor1-plan-tilt") cannot pull a new lidar map 10.8 deg off without the run being refused.

The test inputs are made here with this file's own arithmetic (moving a grid, moving dock
poses), never with map_align's -- a sign error in the tool must not cancel out in a round trip.
The real backup is gitignored: those tests skip and say what goes unchecked; the synthetic
floor tests always run.
"""
from __future__ import annotations

import importlib.util
import math
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from app import map_check as mc  # noqa: E402
from app import map_package as mp  # noqa: E402


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ma = _load("map_align", "scripts/map_align.py")

BACKUP = ROOT / ".tmp/map-check/20261127-floor1-remap/floor1_before_remap.stcm"
BACKUP_SHA = "14ba0957d3bc3194f36ad6adffbc7323b6cb5566db178c8847ce98ca35d5c675"
#: The owner's example motion (new -> old).
TRUTH = (0.73, -0.41, math.radians(11.3))
TOL_M = 0.02
TOL_DEG = 0.3


# ---- this file's own arithmetic -----------------------------------------------------------------
def _to_old(t, pts):
    x, y, yaw = t
    c, s = math.cos(yaw), math.sin(yaw)
    p = np.asarray(pts, float).reshape(-1, 2)
    return np.column_stack([x + c * p[:, 0] - s * p[:, 1], y + s * p[:, 0] + c * p[:, 1]])


def _to_new(t, pts):
    x, y, yaw = t
    c, s = math.cos(yaw), math.sin(yaw)
    p = np.asarray(pts, float).reshape(-1, 2)
    dx, dy = p[:, 0] - x, p[:, 1] - y
    return np.column_stack([c * dx + s * dy, -s * dx + c * dy])


def _moved(grid: mc.Grid, t, base=(0.013, -0.021)) -> mc.Grid:
    """`grid` as a map made in another frame, where p_grid = t(p_new): the new frame's cells
    sampled from `grid` (3x3 sub-samples, an occupied sub-sample wins so walls stay whole),
    on a lattice through `base`, covering grid's known cells plus a 2-cell border."""
    res = grid.res
    known = grid.cells != 0
    rows, cols = np.nonzero(known.any(axis=1))[0], np.nonzero(known.any(axis=0))[0]
    corners = [[grid.ox + c * res, grid.oy + r * res] for r in (rows[0], rows[-1] + 1) for c in (cols[0], cols[-1] + 1)]
    q = _to_new(t, corners)
    ox = base[0] + (math.floor((q[:, 0].min() - base[0]) / res) - 2) * res
    oy = base[1] + (math.floor((q[:, 1].min() - base[1]) / res) - 2) * res
    w = int(math.ceil((q[:, 0].max() - ox) / res)) + 2
    h = int(math.ceil((q[:, 1].max() - oy) / res)) + 2
    cc, rr = np.meshgrid(np.arange(w), np.arange(h))
    out = np.zeros((h, w), np.int16)
    worst = np.full((h, w), 127, np.int16)
    for fy in (1 / 6, 1 / 2, 5 / 6):
        for fx in (1 / 6, 1 / 2, 5 / 6):
            p = _to_old(t, np.column_stack([(ox + (cc + fx) * res).ravel(), (oy + (rr + fy) * res).ravel()]))
            c = np.floor((p[:, 0] - grid.ox) / res).astype(int)
            r = np.floor((p[:, 1] - grid.oy) / res).astype(int)
            ok = (c >= 0) & (c < grid.w) & (r >= 0) & (r < grid.h)
            v = np.zeros(len(p), np.int16)
            v[ok] = grid.cells[r[ok], c[ok]]
            v = v.reshape(h, w)
            if fx == 1 / 2 and fy == 1 / 2:
                out = v.copy()
            worst = np.minimum(worst, v)
    out[worst < -10] = worst[worst < -10]
    return mc.Grid(out.astype(np.int8), ox, oy, res)


def _furniture(grid: mc.Grid, seed=1, remove=0.10, blobs=6) -> tuple[mc.Grid, float]:
    """~`remove` of the occupied cells cleared in round patches (furniture taken away) and
    `blobs` boxes put on free floor (furniture brought in)."""
    rng = np.random.default_rng(seed)
    cells = grid.cells.copy()
    rr, cc = np.nonzero(cells < -10)
    n0 = len(rr)
    Y, X = np.mgrid[0:grid.h, 0:grid.w]
    gone = 0
    while gone < remove * n0:
        k = rng.integers(n0)
        rad = rng.uniform(4, 8)
        m = ((Y - rr[k]) ** 2 + (X - cc[k]) ** 2 <= rad * rad) & (cells < -10)
        cells[m] = 127
        gone += int(m.sum())
    free = np.argwhere(cells == 127)
    for _ in range(blobs):
        r, c = free[rng.integers(len(free))]
        hh, ww = int(rng.integers(8, 24)), int(rng.integers(8, 24))
        r1, c1 = min(grid.h - 1, r + hh), min(grid.w - 1, c + ww)
        cells[r:r1, c:c1] = 0
        cells[r:r1, c] = cells[r:r1, c1] = -127
        cells[r, c:c1 + 1] = cells[r1, c:c1 + 1] = -127
    return mc.Grid(cells, grid.ox, grid.oy, grid.res), gone / n0


def _close(found, truth, pts):
    """|dx|, |dy|, |dyaw| of the transform, and the furthest any wall cell lands from where it should."""
    t = (found.x, found.y, found.yaw)
    worst = float(np.hypot(*(_to_old(t, pts) - _to_old(truth, pts)).T).max())
    dyaw = abs(math.degrees((found.yaw - truth[2] + math.pi) % (2 * math.pi) - math.pi))
    return abs(found.x - truth[0]), abs(found.y - truth[1]), dyaw, worst


def _assert_recovered(res, truth, new):
    assert res.ok, res.problems
    dx, dy, dyaw, worst = _close(res.best.t, truth, ma.occupied_points(new))
    assert dx <= TOL_M and dy <= TOL_M, (res.best.t, truth)
    assert dyaw <= TOL_DEG, (res.best.t, truth)
    assert worst <= TOL_M, worst


def _stcm(layers):
    """An .stcm as measured (memory "stcm-plan-maps"; tests/test_map_package.py builds them the same way)."""
    head = b"STCM" + struct.pack("<H", 0x12) + b"\x01\x00\x01\x00\x01\x00" + struct.pack("<I", len(layers)) + b"\0\0"
    body = b""
    for kv, payload in layers:
        meta = struct.pack("<H", len(kv))
        for k, v in kv.items():
            meta += struct.pack("<H", len(k)) + k.encode() + struct.pack("<H", len(v)) + v.encode()
        body += struct.pack("<I", 4 + len(meta) + len(payload)) + meta + payload
    return head + body


def _pose_entry(ident, x, y, yaw, meta):
    out = struct.pack("<H", len(ident)) + ident.encode() + b"\0" + struct.pack("<fff", x, y, yaw) + b"\0"
    out += struct.pack("<H", len(meta))
    for k, v in meta.items():
        out += struct.pack("<H", len(k)) + k.encode() + struct.pack("<H", len(v)) + v.encode()
    return out


def _explore_kv(g: mc.Grid):
    return {"dimension_height": str(g.h), "dimension_width": str(g.w), "origin_x": repr(float(np.float32(g.ox))),
            "origin_y": repr(float(np.float32(g.oy))), "resolution_x": "0.0500000007", "resolution_y": "0.0500000007",
            "type": "vnd.slamtec.map-layer/vnd.grid-map+binary", "usage": "explore"}


def _new_frame_pose(t, x, y, yaw_rad):
    (nx, ny), = _to_new(t, [[x, y]])
    return float(nx), float(ny), (yaw_rad - t[2] + math.pi) % (2 * math.pi) - math.pi


# ---- a synthetic floor (always runs) ------------------------------------------------------------
def _floor(furniture=0) -> mc.Grid:
    """16 x 11 m, L-shaped (the north-east corner is another tenant's), two rooms and a corridor,
    columns, an L counter -- nothing symmetric. A plain rectangle outline fit 69% after a half
    turn and an L outline 53% (the outline is most of the walls) -- both rightly refused -- so
    the east side has two notches and the inside more walls. Walls 2 cells, free inside, unknown
    outside; row 0 = the bottom."""
    res, W, H = 0.05, 320, 220
    c = np.zeros((H, W), np.int8)

    def box(x0, y0, x1, y1, v):
        c[int(round(y0 / res)):int(round(y1 / res)), int(round(x0 / res)):int(round(x1 / res))] = v

    box(0.5, 0.5, 15.5, 10.5, 127)
    for x0, y0, x1, y1 in ((0.4, 0.4, 15.6, 0.5), (0.4, 10.5, 15.6, 10.6), (0.4, 0.4, 0.5, 10.6), (15.5, 0.4, 15.6, 10.6)):
        box(x0, y0, x1, y1, -127)
    box(11.0, 7.6, 15.6, 10.6, 0)          # north-east notch
    box(11.0, 7.5, 11.1, 10.6, -127)
    box(13.0, 0.4, 15.6, 2.4, 0)           # south-east notch
    box(13.0, 0.4, 13.1, 2.5, -127)
    box(13.0, 2.4, 15.6, 2.5, -127)
    box(0.5, 4.0, 2.5, 4.1, -127)          # a small room in the west, door at x 2.5..3.5
    box(3.5, 4.0, 4.0, 4.1, -127)
    box(4.0, 0.5, 4.1, 4.1, -127)
    box(8.5, 5.0, 10.0, 5.1, -127)         # a free-standing T
    box(9.2, 5.1, 9.3, 6.4, -127)
    box(6.0, 0.5, 6.1, 3.0, -127)          # wall with a door at y 3..4
    box(6.0, 4.0, 6.1, 7.5, -127)
    box(6.0, 7.5, 9.0, 7.6, -127)          # wall with a door at x 9..10
    box(10.0, 7.5, 15.5, 7.6, -127)
    box(2.9, 2.9, 3.2, 3.2, -127)          # columns
    box(2.9, 7.9, 3.2, 8.2, -127)
    box(11.0, 4.0, 11.3, 4.3, -127)
    box(12.0, 1.5, 14.0, 1.6, -127)        # L counter
    box(14.0, 1.5, 14.1, 3.2, -127)
    box(8.0, 9.0, 8.1, 10.5, -127)         # a stub wall in the corridor
    for x0, y0 in ((1.5, 5.0), (8.0, 2.0), (3.5, 9.5))[:3 - furniture] + ((4.0, 1.2), (9.5, 5.5))[:furniture]:
        box(x0, y0, x0 + 0.6, y0 + 0.05, -127)
        box(x0, y0 + 0.4, x0 + 0.6, y0 + 0.45, -127)
    return mc.Grid(c, -3.1, -2.2, res, mp.explore_header(-3.1, -2.2, W, H, res))


@pytest.mark.parametrize("truth", [TRUTH, (-2.4, 3.1, math.radians(-38.0)), (0.2, -0.5, math.radians(171.0))])
def test_a_synthetic_floor_is_found_again_after_a_known_motion(truth):
    old = _floor()
    new = _moved(_floor(furniture=2), truth)
    res = ma.align(old, new, log=lambda *a: None)
    _assert_recovered(res, truth, new)
    assert res.best.frac5 > 0.8 and res.ratio <= ma.MAX_RATIO


def _room():
    """A plain 8 x 5 m room, nothing inside: the same after a half turn."""
    c = np.zeros((120, 180), np.int8)
    c[10:110, 10:170] = -127
    c[12:108, 12:168] = 127
    return mc.Grid(c, 0.0, 0.0, 0.05)


def _corridor(length_m, start_m=0.0):
    """A straight corridor 2 m wide, walls 2 cells, open ends (unknown beyond)."""
    w = int(round(length_m / 0.05))
    c = np.zeros((60, w), np.int8)
    c[10:12, :] = -127
    c[12:48, :] = 127
    c[48:50, :] = -127
    return mc.Grid(c, start_m, 0.0, 0.05)


def test_a_room_that_fits_after_a_half_turn_is_refused():
    old = _room()
    new = _moved(old, TRUTH)
    res = ma.align(old, new, log=lambda *a: None)
    assert not res.ok
    assert res.ratio > ma.MAX_RATIO
    assert any("not unique" in p for p in res.problems), res.problems


def test_a_piece_of_a_long_corridor_is_refused():
    old = _corridor(30.0)
    piece = _corridor(10.0, start_m=10.0)
    new = _moved(piece, TRUTH)
    res = ma.align(old, new, log=lambda *a: None)
    assert not res.ok and res.best is not None
    # both gates, each on its own: the twin answers along the corridor, and the walls' one direction
    assert any("not unique" in p for p in res.problems), res.problems
    assert any("corridor" in p for p in res.problems), res.problems
    assert res.best.constraint < ma.MIN_CONSTRAINT


def test_a_one_cell_wall_stays_whole_when_turned():
    """Every output cell a moved wall passes through is a wall cell (occupied wins over the
    sub-samples): the centre value alone leaves cells of a turned one-cell wall free."""
    c = np.full((120, 200), 127, np.int8)
    c[60, 20:180] = -127                       # a one-cell wall along x
    c[10:110, 100] = -127                      # and one along y
    g = mc.Grid(c, -1.0, -3.0, 0.05)
    t = (0.31, -0.17, math.radians(11.3))
    out = ma.resample(g, ma.Rigid(*t), g)
    along = np.concatenate([np.column_stack([np.linspace(g.ox + 21 * 0.05, g.ox + 179 * 0.05, 800), np.full(800, g.oy + 60.5 * 0.05)]),
                            np.column_stack([np.full(500, g.ox + 100.5 * 0.05), np.linspace(g.oy + 11 * 0.05, g.oy + 109 * 0.05, 500)])])
    q = _to_old(t, along)
    col = np.floor((q[:, 0] - out.ox) / out.res).astype(int)
    row = np.floor((q[:, 1] - out.oy) / out.res).astype(int)
    hit = out.cells[row, col] < -10
    assert hit.all(), "%d of %d points of the moved walls fall on free cells" % ((~hit).sum(), len(hit))


def test_a_pose_layer_that_does_not_parse_is_left_out_and_old_layers_are_carried(tmp_path, capsys):
    """A pose map whose bytes are not all accounted for holds new-frame numbers nobody can move:
    written EMPTY, said. A layer the new map has empty and the old map has entries in (already in
    the old frame) is carried byte for byte."""
    old_g = _floor()
    new_g = _moved(_floor(furniture=2), TRUTH)
    rect = "vnd.slamtec.map-layer/vnd.rectangle-area-map-v2+binary"
    new_blob = _stcm([
        (_explore_kv(new_g), new_g.cells.tobytes()),
        ({"count": "1", "type": "vnd.slamtec.map-layer/vnd.pose-map+binary", "usage": "home_dock_pose"}, b"\x01\x02\x03"),
        ({"count": "0", "id": "new-id", "type": rect, "usage": "rectangle_area", "version": "1"}, b""),
    ])
    old_blob = _stcm([
        (_explore_kv(old_g), old_g.cells.tobytes()),
        ({"count": "0", "type": "vnd.slamtec.map-layer/vnd.pose-map+binary", "usage": "home_dock_pose"}, b""),
        ({"count": "1", "id": "old-id", "type": rect, "usage": "rectangle_area", "version": "1"}, b"\x11" * 33),
    ])
    (tmp_path / "old.stcm").write_bytes(old_blob)
    (tmp_path / "new.stcm").write_bytes(new_blob)
    rc = ma.main(["--old", str(tmp_path / "old.stcm"), "--new", str(tmp_path / "new.stcm"), "--out", str(tmp_path / "a.stcm")])
    said = capsys.readouterr().out
    assert rc == 0, said
    raw = {l.usage: l for l in ma.read_layers((tmp_path / "a.stcm").read_bytes())[1]}
    assert raw["home_dock_pose"].empty and raw["home_dock_pose"].get("count") == "0"
    assert "WARNING home_dock_pose" in said and "LEFT OUT" in said
    assert raw["rectangle_area"].payload == b"\x11" * 33 and raw["rectangle_area"].get("id") == "old-id"
    assert "rectangle_area: empty in the new map" in said


def test_explore_blobs_align_and_an_stcm_cannot_be_written_from_one(tmp_path, capsys):
    old = _floor()
    new = _moved(_floor(furniture=2), TRUTH)
    (tmp_path / "old.bin").write_bytes(mp.explore_blob(old))
    (tmp_path / "new.bin").write_bytes(mp.explore_blob(new))
    assert ma.main(["--old", str(tmp_path / "old.bin"), "--new", str(tmp_path / "new.bin"),
                    "--out", str(tmp_path / "a.stcm")]) == 1
    assert not (tmp_path / "a.stcm").exists()
    assert ma.main(["--old", str(tmp_path / "old.bin"), "--new", str(tmp_path / "new.bin"),
                    "--out", str(tmp_path / "a.bin")]) == 0
    back = mc.parse_explore((tmp_path / "a.bin").read_bytes())
    res = ma.align(old, back, log=lambda *a: None)
    _assert_recovered(res, (0.0, 0.0, 0.0), back)


def test_the_written_stcm_moves_the_new_maps_markers_and_carries_the_old_ones(tmp_path, capsys):
    """Container = the new .stcm. Its dock markers are moved by the same transform; a pose map
    empty in the new map but not in the old is carried from the old map; a line-map with
    entries cannot be moved: the old map's layer is used when it has one, else written empty --
    both said out loud."""
    old_g = _floor()
    new_g = _moved(_floor(furniture=2), TRUTH)
    docks_old = [("home_dock", 4.0, 5.0, math.radians(100.0)), ("start", -0.25, 0.0, 0.0)]
    new_docks = b"".join(_pose_entry(i, *_new_frame_pose(TRUTH, x, y, yaw), {"display_name": i}) for i, x, y, yaw in docks_old)
    pose_kv = {"count": "2", "type": "vnd.slamtec.map-layer/vnd.pose-map+binary", "usage": "home_dock_pose"}
    line = "vnd.slamtec.map-layer/vnd.line-map+binary"
    new_blob = _stcm([
        (_explore_kv(new_g), new_g.cells.tobytes()),
        ({"count": "1", "type": line, "usage": "virtual_walls"}, b"\x07" * 21),
        ({"count": "1", "type": line, "usage": "virtual_tracks"}, b"\x09" * 21),
        (pose_kv, new_docks),
        ({"count": "0", "type": "vnd.slamtec.map-layer/vnd.pose-map+binary", "usage": "point_of_interest"}, b""),
    ])
    poi_old = _pose_entry("desk", 2.0, 3.0, 0.5, {"display_name": "desk"})
    old_blob = _stcm([
        (_explore_kv(old_g), old_g.cells.tobytes()),
        ({"count": "2", "type": line, "usage": "virtual_walls"}, b"\x05" * 42),
        ({"count": "0", "type": line, "usage": "virtual_tracks"}, b""),
        (dict(pose_kv), b"".join(_pose_entry(i, x, y, yaw, {"display_name": i}) for i, x, y, yaw in docks_old)),
        ({"count": "1", "type": "vnd.slamtec.map-layer/vnd.pose-map+binary", "usage": "point_of_interest"}, poi_old),
    ])
    (tmp_path / "old.stcm").write_bytes(old_blob)
    (tmp_path / "new.stcm").write_bytes(new_blob)
    rc = ma.main(["--old", str(tmp_path / "old.stcm"), "--new", str(tmp_path / "new.stcm"),
                  "--out", str(tmp_path / "aligned.stcm"), "--report", str(tmp_path / "r.png")])
    said = capsys.readouterr().out
    assert rc == 0, said
    assert (tmp_path / "r.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    out = (tmp_path / "aligned.stcm").read_bytes()
    layers = {l["usage"]: l for l in mp.stcm_layers(out)}
    for ident, x, y, yaw in docks_old:
        e = next(e for e in layers["home_dock_pose"]["entries"] if e["id"] == ident)
        assert e["pose"][0] == pytest.approx(x, abs=TOL_M) and e["pose"][1] == pytest.approx(y, abs=TOL_M), e
        assert abs((e["pose"][2] - math.degrees(yaw) + 180) % 360 - 180) <= TOL_DEG, e
    assert layers["point_of_interest"]["entries"][0]["pose"][:2] == pytest.approx([2.0, 3.0], abs=1e-4)
    raw = {l.usage: l for l in ma.read_layers(out)[1]}
    assert raw["virtual_walls"].payload == b"\x05" * 42 and raw["virtual_walls"].get("count") == "2"
    assert raw["virtual_tracks"].payload == b"" and raw["virtual_tracks"].get("count") == "0"
    assert "WARNING virtual_walls" in said and "WARNING virtual_tracks" in said and "LEFT OUT" in said
    g = mc.parse_stcm(out)
    k = (g.ox - old_g.ox) / g.res
    assert abs(k - round(k)) < 1e-3, "the aligned grid is not on the old map's lattice"
    res = ma.align(old_g, g, log=lambda *a: None)
    _assert_recovered(res, (0.0, 0.0, 0.0), g)


def test_stcm_layers_read_and_write_back_byte_for_byte():
    g = _floor()
    blob = _stcm([(_explore_kv(g), g.cells.tobytes()),
                  ({"count": "1", "type": "vnd.slamtec.map-layer/vnd.pose-map+binary", "usage": "home_dock_pose"},
                   _pose_entry("home_dock", 1.0, 2.0, 0.3, {"display_name": "home_dock"}))])
    header, layers = ma.read_layers(blob)
    assert ma.write_layers(header, layers) == blob


# ---- the real backup of 27 Nov --------------------------------------------------------------------
def _backup() -> bytes:
    if not BACKUP.exists():
        pytest.skip("%s is not on this machine (gitignored): the floor-1 recovery, the written .stcm's docks on the "
                    "real layout and the plan-ghost refusal are NOT checked here" % BACKUP.name)
    blob = BACKUP.read_bytes()
    import hashlib
    if hashlib.sha256(blob).hexdigest() != BACKUP_SHA:
        pytest.skip("%s is not the 27 Nov backup (sha differs): the floor-1 checks are NOT run on it" % BACKUP.name)
    return blob


def test_the_floor1_backup_layers_write_back_byte_for_byte():
    blob = _backup()
    header, layers = ma.read_layers(blob)
    assert ma.write_layers(header, layers) == blob


def test_floor1_moved_by_a_known_transform_with_furniture_changed_is_found_again():
    old = mc.parse_stcm(_backup())
    changed, gone = _furniture(old)
    assert 0.09 < gone < 0.2
    new = _moved(changed, TRUTH)
    res = ma.align(old, new, log=lambda *a: None)
    _assert_recovered(res, TRUTH, new)


@pytest.mark.timeout(60)                  # two whole-floor alignments (~6 s each) and a write
def test_floor1_aligned_stcm_reads_back_in_the_old_frame(tmp_path, capsys):
    old_blob = _backup()
    old = mc.parse_stcm(old_blob)
    changed, _gone = _furniture(old, seed=2)
    new = _moved(changed, TRUTH)
    olds = {l.usage: l for l in ma.read_layers(old_blob)[1]}
    docks = mp.stcm_layers(old_blob)
    entries = next(l for l in docks if l["usage"] == "home_dock_pose")["entries"]
    assert len(entries) == 2
    moved = b"".join(_pose_entry(e["id"], *_new_frame_pose(TRUTH, e["pose"][0], e["pose"][1], math.radians(e["pose"][2])),
                                 e["metadata"]) for e in entries)
    layers = []
    for l in ma.read_layers(old_blob)[1]:
        kv = dict(l.keys)
        if l.usage == "explore":
            layers.append((_explore_kv(new), new.cells.tobytes()))
        elif l.usage == "home_dock_pose":
            layers.append((kv, moved))
        else:
            layers.append((kv, l.payload))
    (tmp_path / "new.stcm").write_bytes(_stcm(layers))
    rc = ma.main(["--old", str(BACKUP), "--new", str(tmp_path / "new.stcm"), "--out", str(tmp_path / "aligned.stcm"),
                  "--report", str(tmp_path / "report.png")])
    said = capsys.readouterr().out
    assert rc == 0, said
    out = (tmp_path / "aligned.stcm").read_bytes()
    g = mc.parse_stcm(out)
    k = (g.ox - old.ox) / g.res, (g.oy - old.oy) / g.res
    assert all(abs(v - round(v)) < 1e-3 for v in k), "not on the old lattice: %s" % (k,)
    assert g.res == pytest.approx(old.res)
    # the board's extent: this new map is the old one moved, so its known cells come back to the
    # old map's box (2 unknown cells round them), give or take the rounding of a turned cell
    assert abs(g.w - old.w) <= 4 and abs(g.h - old.h) <= 4, (g.w, g.h, old.w, old.h)
    # the board's cell values, not a re-coding of them
    assert set(np.unique(g.cells)) <= set(np.unique(new.cells))
    # walls where the old map has them
    near_old = mc._dilate(old.occ(), 2)
    r, c = np.nonzero(g.occ())
    x, y = g.world(r, c)
    cc = np.floor((x - old.ox) / old.res).astype(int)
    rr = np.floor((y - old.oy) / old.res).astype(int)
    ok = (cc >= 0) & (cc < old.w) & (rr >= 0) & (rr < old.h)
    assert near_old[rr[ok], cc[ok]].mean() > 0.9
    # the dock markers back where the old map had them
    back = next(l for l in mp.stcm_layers(out) if l["usage"] == "home_dock_pose")["entries"]
    for e_old, e_back in zip(entries, back):
        assert e_back["id"] == e_old["id"]
        assert e_back["pose"][0] == pytest.approx(e_old["pose"][0], abs=TOL_M)
        assert e_back["pose"][1] == pytest.approx(e_old["pose"][1], abs=TOL_M)
        assert abs((e_back["pose"][2] - e_old["pose"][2] + 180) % 360 - 180) <= TOL_DEG
    assert [l.usage for l in ma.read_layers(out)[1]] == list(olds), "layers lost or reordered"
    # and the aligned map against the old one: identity
    res = ma.align(old, g, log=lambda *a: None)
    _assert_recovered(res, (0.0, 0.0, 0.0), g)


@pytest.mark.timeout(60)                  # two whole-floor alignments (~6 s each) and a write
def test_floor1_the_old_maps_unturned_plan_cannot_pull_a_new_map_off_unrefused():
    """The old board map holds the architect's plan, un-turned, as outlines (memory floor1-plan-tilt:
    the lidar frame is the plan turned -10.8 deg about (-9.6, -4.7), shifted (-0.69, -0.10)). A new
    lidar map that sees the lobby AND the offices where they really are fits the plan ghosts better
    than the lobby: that must be refused (measured 0.74 = written 10.8 deg off at the old 0.80), and
    --box round the lobby must find the lidar frame."""
    old = mc.parse_stcm(_backup())
    X, Y = old.world(np.arange(old.h)[:, None], np.arange(old.w)[None, :])
    lobby = old.cells.copy()
    lobby[~((X > -16) & (X < -2.5) & (Y > -13.5) & (Y < 2.5))] = 0
    turn, pivot, shift = math.radians(-10.8), np.array([-9.6, -4.7]), np.array([-0.69, -0.10])
    r, c = np.nonzero(old.occ() & (X > -2.0))
    p = np.column_stack(old.world(r, c)) - pivot
    real = p @ np.array([[math.cos(turn), math.sin(turn)], [-math.sin(turn), math.cos(turn)]]) + pivot + shift
    col = np.floor((real[:, 0] - old.ox) / old.res).astype(int)
    row = np.floor((real[:, 1] - old.oy) / old.res).astype(int)
    ok = (col >= 0) & (col < old.w) & (row >= 0) & (row < old.h)
    lobby[row[ok], col[ok]] = -127
    new = _moved(mc.Grid(lobby, old.ox, old.oy, old.res), TRUTH)
    res = ma.align(old, new, log=lambda *a: None)
    assert not res.ok and any("not unique" in p for p in res.problems), (res.best.t, res.ratio, res.problems)
    boxed = ma.align(old, new, box=(-16, -13.5, -2.5, 2.5), log=lambda *a: None)
    _assert_recovered(boxed, TRUTH, new)


def test_floor1_a_map_of_another_place_is_refused():
    """The wrong map handed over (here: this file's synthetic floor offered as a new floor 1):
    refused -- it fits several ways, and loosely (walls grazed, not lain on)."""
    old = mc.parse_stcm(_backup())
    res = ma.align(old, _moved(_floor(), TRUTH), log=lambda *a: None)
    assert not res.ok
    assert any("not unique" in p for p in res.problems), res.problems
    assert any("loose fit" in p for p in res.problems), res.problems
