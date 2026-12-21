"""The independent review of the 29 Nov walking fixes (batch 2, A-F) found three bugs -- each here, red before its fix.

1. turn_first spun the robot on a pose the Q gate then refused (board_walk `_turn_first` before the Q gate): Q forced to 20
   in the half room, a 178 deg turn, THEN "localization quality 20 < 40". The "Q < 40 at a leg's end = arrived" rules
   lean on the next leg's gate asking Q before any wheel turns.
2. The catwalk music started when the walker was spawned, before its gates, and ended when it ended: go_spot's gate
   retry (every 3 s) played "walk, off, walk, off" in the hall. Now: on `started`, and its end only after one.
3. A look turn's over-ask guard ("asked for ... and the board's heading says ...") -- an E-stop left in -- before
   `started` (a turn_first walk) showed no E-stop words: it is the stall now.
Plus the stale re-learnt dock's morning row says how much it is turned, not "ห่าง 0.0 ม." for a dock turned in place."""
from __future__ import annotations

import math

from app import event_walk
from tests.test_floor_sim import fs
from tests.test_event_host import event  # noqa: F401 -- a fixture, used by name
from tests.test_walk_fix2_1129 import START, _drive, _glide, halfroom  # noqa: F401 -- `halfroom` is a fixture


def _turned(w) -> float:
    yaw = math.degrees(w.base.yaw - w.off)
    return abs(((yaw - START[2]) + 180.0) % 360.0 - 180.0)


def test_turn_first_with_q_under_the_bar_turns_nothing_and_the_q_gate_refuses(halfroom, monkeypatch):
    monkeypatch.setattr(fs.FloorWorld, "quality", lambda self: 20)
    w, end, reason, said, events = _drive(halfroom, [{"do": "undock"}, _glide(turn_first=True)])
    assert end == "stop" and reason.startswith("localization quality 20 < 40"), reason
    assert not any(e.get("started") for e in events) and not any("turn_first" in e for e in events), events
    assert _turned(w) < 3.0, _turned(w)                    # (was: ~178 deg, then the refusal)


def test_turn_first_with_q_at_the_bar_still_turns_first(halfroom, monkeypatch):
    # the fix is the Q gate's own bar, no more: Q 42 (the guests' spot on 29 Nov) still turns, then walks
    monkeypatch.setattr(fs.FloorWorld, "quality", lambda self: 42)
    w, end, reason, said, events = _drive(halfroom, [{"do": "undock"}, _glide(turn_first=True)])
    assert end == "done", (reason, said)
    assert [k for e in events for k in e if k in ("turn_first", "started")] == ["turn_first", "started"]


# ---- 2. the catwalk music: on `started`, never for a walk its gate refused ---------------------------------------

class _Run:
    def __init__(self, spot="dock"):
        self.id, self.spot, self.state = "r1", spot, "walking"
        self.saw_started, self.turning_first, self.start_at, self.last_at, self.done = False, False, None, None, 0
        self.steps = []

        class _Gate:
            def set(self):
                pass
        self.gate = _Gate()


def test_the_catwalk_music_starts_on_started_once(monkeypatch):
    calls = []
    monkeypatch.setattr(event_walk, "_catwalk", lambda run, phase: calls.append(phase))
    monkeypatch.setattr(event_walk, "_note_active", lambda run: None)
    run = _Run()
    event_walk._on_line(run, {"turn_first": 1})
    assert calls == []                                    # turning first, past no gate yet: no music
    event_walk._on_line(run, {"started": True, "at": [1.0, 2.0]})
    event_walk._on_line(run, {"started": True})            # (said again: once)
    assert calls == ["start"] and run.saw_started


def _pumped(monkeypatch, lines, code):
    """event_walk._pump over a fake walker that prints `lines` and exits `code` -> the catwalk calls made."""
    import asyncio

    calls = []
    monkeypatch.setattr(event_walk, "_catwalk", lambda run, phase: calls.append(phase))
    monkeypatch.setattr(event_walk, "_note_active", lambda run: None)
    monkeypatch.setattr(event_walk, "_clear_active", lambda: None)
    monkeypatch.setattr(event_walk, "forget_back_line", lambda why: None)

    class _Out:
        def __init__(self, rows):
            self.rows = [r.encode("utf-8") + bytes([10]) for r in rows]

        async def readline(self):
            return self.rows.pop(0) if self.rows else b""

    class _Proc:
        def __init__(self):
            self.stdout = _Out(lines)

        async def wait(self):
            return code
    run = event_walk.Run("dock", "แท่นชาร์จ")
    run.proc = _Proc()
    run.steps = [{"glide": [[1.0, 1.0]]}]
    asyncio.run(event_walk._pump(run, None))
    return calls, run


def test_a_walk_its_gate_refused_plays_no_music_at_all(monkeypatch):
    # go_spot's gate retries (one walker per 3 s): a walker that never said `started` plays neither "walk" nor "off"
    calls, run = _pumped(monkeypatch, ['@@ {"turn_first": 1}', "STOP: the lidar does not lie on this map (fit 0.11)"], 2)
    assert calls == [] and not run.saw_started


def test_a_walk_that_set_out_plays_its_music_and_its_end(monkeypatch):
    calls, run = _pumped(monkeypatch, ['@@ {"started": true, "at": [0, 0]}', '@@ {"step": 1}'], 0)
    assert calls == ["start", "end"] and run.saw_started


# ---- 3. the look turn's over-ask guard is the E-stop's stall --------------------------------------------------------

def test_the_over_ask_guard_before_started_is_the_stall_with_the_e_stop_words():
    line = "step 2: asked for 150° and the board's heading says 0° of 150° -- stopped"
    assert event_walk.kind_of(line) == "stall"
    # (the lidar's gate and a lost pose are what they were)
    assert event_walk.kind_of("the lidar does not lie on this map at the board's pose (fit 0.11 < 0.20, Q42)") == "lost"
    assert event_walk.kind_of("localization quality 30 < 40 -- set the pose first") == "lost"


# ---- the stale re-learnt dock's morning row: how much it is turned too ----------------------------------------------

def test_the_stale_docks_row_says_the_turn_for_a_dock_turned_in_place(event):  # noqa: F811
    from app import event_host, event_readiness
    from tests.test_walk_review_1129 import NEW_DOCK, _route, _spots_dock

    _route(event, NEW_DOCK)
    x, y, deg = NEW_DOCK["pose"]
    _spots_dock([x, y, round(deg + 12.0, 1)])
    assert event_host.stale_relearn(event_host.load())["turn_deg"] > 10.0
    row = next(r for r in event_readiness._live() if r["th"] == "วัดแท่นแล้ววันนี้")
    assert row["ok"] is False and "หัน 12°" in row["detail_th"] and "ห่าง 0.00 ม." in row["detail_th"], row
