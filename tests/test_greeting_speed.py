"""How long a camera greeting takes on the robot (owner 29 Nov, "ค.เร็วในการทักทาย?").

Measured on the robot's turn logs 9 Oct-28 Nov: a frame with a face costs 0.8-1.0 s there
(face_perf), against 34 ms on the PC. Two clocks built on PC frame times broke on that:

- the arrival track (`_follow`, TRACK_GAP_S 1.0 s from the last frame's START) began a new
  arrival on every robot frame -- track_s 0.0 on 202 of 270 face_seen rows, and FACE_TRACK_WAIT_S
  could never run out there;
- the greeter's pre-ring read `someone_at` as stale after 1.0 s, and `someone_at` is the time the
  frame BEGAN: a stranger's ring one frame before the decision was lost on slow frames.

And the wait after the decision had only one-second stamps: `announce` now says how long it
took (`took_ms`, `summon_ms`) and the reply's first audio how long after the server's own text
(`robot_turn_to_audio_ms`). Every row here is synthetic.
"""
from __future__ import annotations

import asyncio
import importlib.util
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import faces, facewatch, metrics, turnlog
from app.config import settings

FRAME = np.zeros((480, 640, 3), np.uint8)
#: Textured, so the arrival wait's blur test reads it as sharp; the box is (0, 0, 200, 200).
BLURRED = np.full((480, 640, 3), 120, np.uint8)


def _unit(*values: float) -> np.ndarray:
    v = np.zeros(512, np.float32)
    for i, x in enumerate(values):
        v[i] = x
    return v / np.linalg.norm(v)


ALICE = _unit(1)
UNKNOWN = _unit(0.2, 0.2, 1)              # ~0.19 against ALICE: a real stranger


def _watcher(**kw) -> facewatch.Watcher:
    kw.setdefault("gallery", faces.Gallery(["ต้า", "mix"], np.stack([ALICE, _unit(0, 1)]),
                                           [{"group": "staff"}, {"group": "staff"}]))
    kw.setdefault("threshold", 0.45)
    kw.setdefault("confirm_frames", 2)     # the robot's FACE_CONFIRM_FRAMES
    kw.setdefault("cooldown_s", 600)
    kw.setdefault("min_face_px", 110)
    kw.setdefault("track_wait_s", 0)
    return facewatch.Watcher(**kw)


def _sees(monkeypatch, vec, width=200):
    face = faces.Face((0, 0, width, width), 0.9, vec)
    monkeypatch.setattr(faces, "locate", lambda frame, det_size=640: [face])


def _frames_cost(monkeypatch, seconds: float):
    """Every `see()` costs `seconds` on its own clock -- the robot's frame, without sleeping one."""
    calls = [0]

    def clock():
        n = calls[0]
        calls[0] += 1
        return (n // 2) * 100.0 + (n % 2) * seconds

    monkeypatch.setattr(facewatch, "_cost_clock", clock)


@pytest.fixture
def fast_confirm(monkeypatch):
    monkeypatch.setattr(settings, "face_fast_confirm", True)


# -- the arrival track on a slow camera ----------------------------------------------------

def test_a_stranger_at_the_robots_pace_is_one_arrival(monkeypatch, fast_confirm):
    """Four frames of a stranger, a frame costing 0.95 s plus FACE_FPS's sleep: 1.15 s apart.
    Before: each frame was a new arrival and the decision said track_s 0.0."""
    _sees(monkeypatch, UNKNOWN)
    _frames_cost(monkeypatch, 0.95)
    w = _watcher()
    for now in (0.0, 1.15, 2.3):
        assert w.see(FRAME, now=now) is None
    seen = w.see(FRAME, now=3.45)
    assert seen is not None and seen.kind == "stranger"
    assert seen.track_s == pytest.approx(3.45)


def test_a_real_gap_is_still_a_new_arrival(monkeypatch, fast_confirm):
    """Cheap frames (the PC) 1.2 s apart: nobody was being looked at for 1.2 s. As before."""
    _sees(monkeypatch, UNKNOWN)
    _frames_cost(monkeypatch, 0.03)
    w = _watcher()
    for now in (0.0, 1.2, 2.4):
        assert w.see(FRAME, now=now) is None
    seen = w.see(FRAME, now=3.6)
    assert seen is not None and seen.track_s == 0.0


def test_a_frame_that_hung_does_not_bridge_any_gap(monkeypatch, fast_confirm):
    """A 30 s frame (a model loading) is capped: it vouches for no continuity past TRACK_COST_MAX_S."""
    _sees(monkeypatch, UNKNOWN)
    _frames_cost(monkeypatch, 30.0)
    w = _watcher()
    for now in (0.0, 4.0, 8.0):
        assert w.see(FRAME, now=now) is None
    seen = w.see(FRAME, now=12.0)
    assert seen is not None and seen.track_s == 0.0


def test_the_arrival_wait_runs_out_on_the_robot(monkeypatch):
    """FACE_TRACK_WAIT_S on slow frames: before, every frame restarted the wait, so a blurred
    stranger was held for ever. Now the wait is the arrival's and ends at 3 s."""
    _sees(monkeypatch, UNKNOWN)
    _frames_cost(monkeypatch, 0.95)
    w = _watcher(confirm_frames=1, track_wait_s=3.0)
    decided = None
    for i in range(10):
        decided = w.see(BLURRED, now=i * 1.15) or decided
        if decided:
            break
    assert decided is not None and decided.kind == "stranger"
    assert decided.track_s >= 3.0 and decided.held >= 2


# -- the pre-ring for a name (FACE_RING_NAMED_FIRST) --------------------------------------

def test_off_a_colleague_rings_on_the_deciding_frame_as_before(monkeypatch):
    assert settings.face_ring_named_first is False, "conftest pins it off: .env must not decide this test"
    _sees(monkeypatch, ALICE)
    w = _watcher()
    assert w.see(FRAME, now=0.0) is None
    assert w.someone_at is None, "one frame is a bad witness (the default)"
    assert w.see(FRAME, now=1.0).name == "ต้า"
    assert w.someone_at == 1.0


def test_on_a_name_rings_on_its_first_frame_and_still_needs_its_streak(monkeypatch):
    monkeypatch.setattr(settings, "face_ring_named_first", True)
    _sees(monkeypatch, ALICE)
    w = _watcher()
    assert w.see(FRAME, now=0.0) is None, "a ring names nobody"
    assert w.someone_at == 0.0
    assert w.see(FRAME, now=1.0).name == "ต้า"


def test_on_a_stranger_keeps_the_floor(monkeypatch):
    monkeypatch.setattr(settings, "face_ring_named_first", True)
    _sees(monkeypatch, UNKNOWN)
    w = _watcher()                                   # a stranger needs 4, rings at 3
    for now in (0.0, 0.2):
        w.see(FRAME, now=now)
    assert w.someone_at is None
    w.see(FRAME, now=0.4)
    assert w.someone_at == 0.4
    w1 = _watcher(confirm_frames=1)                  # needs 2: the floor of two is all there is
    w1.see(FRAME, now=0.0)
    assert w1.someone_at is None, "two frames of a stranger, as ever"


def test_on_a_colleague_in_cooldown_does_not_ring(monkeypatch):
    monkeypatch.setattr(settings, "face_ring_named_first", True)
    _sees(monkeypatch, ALICE)
    w = _watcher()
    w.see(FRAME, now=0.0)
    assert w.see(FRAME, now=1.0).name == "ต้า"
    w.someone_at = None
    for now in (2.0, 3.0, 4.0):
        w.see(FRAME, now=now)
    assert w.someone_at is None


def test_on_a_recognised_face_that_may_not_be_named_does_not_ring_early(monkeypatch):
    """Two people in frame: recognised, greeted without the name (FACE_NAME_WHEN_ALONE). Not a
    name, so the stranger's floor."""
    monkeypatch.setattr(settings, "face_ring_named_first", True)
    near = faces.Face((0, 0, 200, 200), 0.9, ALICE)
    other = faces.Face((300, 0, 480, 180), 0.9, _unit(0, 0, 0, 1))
    monkeypatch.setattr(faces, "locate", lambda frame, det_size=640: [near, other])
    w = _watcher(name_when_alone=True)
    w.see(FRAME, now=0.0)
    assert w.someone_at is None


# -- the greeter's pre-ring reads the frame, not a 1 s clock -------------------------------

def _run_greeter(monkeypatch, watcher, frames=1):
    from app import camera, events, greeter, wake
    from app import session as session_module

    rings = []

    class _Cap:
        def __init__(self):
            self.frames = [np.zeros((8, 8, 3), np.uint8)] * frames

        def read(self):
            if not self.frames:
                return False, None
            return True, self.frames.pop(0)

        def release(self):
            pass

    async def ring(reason="server"):
        rings.append(reason)
        return 1

    async def no_announce(*a, **k):
        raise AssertionError("nothing was confirmed")

    monkeypatch.setattr(facewatch.Watcher, "from_settings", classmethod(lambda cls: watcher))
    monkeypatch.setattr(camera, "open_camera", lambda *a, **k: _Cap())
    monkeypatch.setattr(wake, "summon", ring)
    monkeypatch.setattr(events, "announce", no_announce)
    monkeypatch.setattr(session_module, "_active", None)
    monkeypatch.setattr(settings, "face_fps", 100.0)
    monkeypatch.setattr(greeter, "MAX_EMPTY_READS", 2)
    asyncio.run(greeter.run())
    return rings


def test_a_slow_frame_still_rings_for_the_face_it_found(monkeypatch):
    """The robot's frame: `see()` began 1.05 s before the loop got its answer."""

    class _Slow:
        threshold, cooldown_s, someone_at = 0.45, 600.0, None

        def see(self, frame, now=None):
            self.someone_at = time.monotonic()
            time.sleep(1.05)
            return None

    assert _run_greeter(monkeypatch, _Slow()) == ["face_approach"]


def test_an_old_face_from_an_earlier_frame_does_not_ring(monkeypatch):
    class _Stale:
        threshold, cooldown_s = 0.45, 600.0

        def __init__(self):
            self.someone_at = time.monotonic() - 5.0

        def see(self, frame, now=None):
            return None

    assert _run_greeter(monkeypatch, _Stale()) == []


# -- the wait after the decision, to the millisecond -----------------------------------------

def _announce_rows(monkeypatch):
    rows = []
    monkeypatch.setattr(turnlog, "record", lambda event, **f: rows.append({"event": event, **f}))
    return rows


def test_announce_says_how_long_it_took(monkeypatch):
    from app import display, events
    from app import session as session_module

    class _Provider:
        async def send_text(self, text):
            pass

    async def heard(**kw):
        return 0.0

    rows = _announce_rows(monkeypatch)
    monkeypatch.setattr(display, "wait_until_heard", heard)
    monkeypatch.setattr(session_module, "_active", SimpleNamespace(provider=_Provider(), turn_idle=None))
    assert asyncio.run(events.announce("x", source="robot_arrived")) is True
    row = [r for r in rows if r["event"] == "announce"][-1]
    assert row["sent"] is True and isinstance(row["took_ms"], int) and row["took_ms"] >= 0
    assert "summon_ms" not in row


def test_announce_says_how_long_the_dial_took(monkeypatch):
    from app import display, events, wake
    from app import session as session_module

    class _Provider:
        async def send_text(self, text):
            pass

    async def heard(**kw):
        return 0.0

    line = SimpleNamespace(provider=_Provider(), turn_idle=None)

    async def ring(reason="server"):
        session_module._active = line          # the page dials at once
        return 1

    rows = _announce_rows(monkeypatch)
    monkeypatch.setattr(display, "wait_until_heard", heard)
    monkeypatch.setattr(session_module, "_active", None)
    monkeypatch.setattr(wake, "summon", ring)
    assert asyncio.run(events.announce("x", source="robot_arrived", summon=True)) is True
    row = [r for r in rows if r["event"] == "announce"][-1]
    assert row["summon_ms"] >= 200 and row["took_ms"] >= row["summon_ms"]


def test_no_line_says_how_long_it_waited(monkeypatch):
    from app import events, wake
    from app import session as session_module

    async def nobody(reason="server"):
        return 0

    rows = _announce_rows(monkeypatch)
    monkeypatch.setattr(session_module, "_active", None)
    monkeypatch.setattr(events, "SUMMON_WAIT_S", 0.3)
    monkeypatch.setattr(wake, "summon", nobody)
    assert asyncio.run(events.announce("x", source="robot_arrived", summon=True)) is False
    row = [r for r in rows if r["event"] == "announce"][-1]
    assert row["reason"] == "no session" and row["summon_ms"] >= 250


@pytest.fixture
def observed(monkeypatch):
    rows, now = [], [10.0]
    monkeypatch.setattr(turnlog, "record", lambda event, **fields: rows.append({"event": event, **fields}))
    return metrics.SessionMetrics("gemini", "test", "local", clock=lambda: now[0]), rows, now


def _first_audio(rows):
    return [r for r in rows if r["event"] == "metric_first_audio"][-1]


def test_her_reply_to_the_servers_text_is_timed_from_the_text(observed):
    obs, rows, now = observed
    obs.robot_turn()
    now[0] += 0.8
    obs.ensure()
    now[0] += 0.3
    obs.audio()
    assert _first_audio(rows)["robot_turn_to_audio_ms"] == pytest.approx(1100.0)


def test_a_guest_turn_has_no_robot_timing(observed):
    obs, rows, now = observed
    obs.speech_end("gemini_local_vad_decision")
    now[0] += 1.0
    obs.audio()
    assert "robot_turn_to_audio_ms" not in _first_audio(rows)


def test_a_guest_speaking_after_the_text_takes_the_reply_back(observed):
    obs, rows, now = observed
    obs.robot_turn()
    now[0] += 0.5
    obs.speech_end("gemini_local_vad_decision")
    now[0] += 1.0
    obs.audio()
    assert "robot_turn_to_audio_ms" not in _first_audio(rows)


def test_a_reply_long_after_the_text_is_not_timed_from_it(observed):
    obs, rows, now = observed
    obs.robot_turn()
    now[0] += metrics.ROBOT_TURN_MAX_S + 1
    obs.audio()
    assert "robot_turn_to_audio_ms" not in _first_audio(rows)


def test_one_text_times_one_reply(observed):
    obs, rows, now = observed
    obs.robot_turn()
    now[0] += 1.0
    obs.audio()
    obs.finish()
    now[0] += 1.0
    obs.audio()
    assert "robot_turn_to_audio_ms" not in _first_audio(rows)


# -- analyze_log reads them -------------------------------------------------------------------

def test_analyze_log_prints_the_greeting_wait(capsys):
    path = Path(__file__).resolve().parents[1] / "scripts" / "analyze_log.py"
    spec = importlib.util.spec_from_file_location("analyze_log_greeting_speed", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = [
        {"event": "face_seen", "kind": "known", "track_s": 0.84},
        {"event": "announce", "source": "face_known", "sent": True, "waited": 0.0, "took_ms": 40},
        {"event": "metric_first_audio", "robot_turn_to_audio_ms": 1200.0},
        {"event": "announce", "source": "face_stranger", "sent": True, "waited": 0.0, "took_ms": 2100,
         "summon_ms": 2050},
        {"event": "metric_first_audio", "robot_turn_to_audio_ms": 900.0},
        {"event": "metric_first_audio", "robot_turn_to_audio_ms": 5000.0},   # not a greeting's
    ]
    mod.face_speed(rows)
    out = capsys.readouterr().out
    assert "known, line up: announce -> text sent median 0.04 s" in out
    assert "stranger, dialled: announce -> text sent median 2.10 s" in out
    assert "decision ->" not in out          # took_ms starts at announce(), after any quiet-moment wait
    assert "text -> her first audio: median 1.05 s" in out and "(2)" in out
