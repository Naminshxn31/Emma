"""Khun Miki's "Hello" waits out the app's gesture cooldown before it is said (owner 29 Nov 2026: "เช็คด้วยตอนทักทายมิกิ
เหมือนจะพูดก่อนแขนจะยกมาจับมือ"). The robot's log that day (16:19, 16:43, the wave now on the walk): the wave's hand came
down AT Khun Miki, the line went out, the handshake was refused `cooldown` 1-3 times (BodyGestures.COOLDOWN_MS 3000 from
the last gesture's end) and the hand came 2-3 s after the line. Now the line waits out what is left of that cooldown, so
the hand still comes HAND_AFTER_LINE_S after her first word (27 Nov's "มือทำก่อนเสียง" order kept)."""
from __future__ import annotations

import time

from app import event_tour, robot_body
from tests.test_event_host import event, stage  # noqa: F401 -- fixtures, used by name
from tests.test_event_tour import _run, tour  # noqa: F401 -- fixture + helper
from tests.test_event_tour_line import LINE, _says, _with


def test_the_cooldown_left_counts_from_the_last_gestures_end(monkeypatch):
    monkeypatch.setattr(event_tour, "APP_COOLDOWN_S", 3.0)
    monkeypatch.setattr(event_tour, "APP_COOLDOWN_MARGIN_S", 0.3)
    now = time.time()
    for state in ("done", "stopped", "failed"):
        monkeypatch.setattr(robot_body, "STATE", {"last_action": "pageant", "state": state, "reason": None, "at": now - 1.0})
        assert 2.2 < event_tour.arm_cooldown_left() <= 2.3, state
    # still going (a pageant taken as down with no "done" yet): nothing known to wait for -- the handshake's retry is left
    monkeypatch.setattr(robot_body, "STATE", {"last_action": "pageant", "state": "started", "reason": None, "at": now})
    assert event_tour.arm_cooldown_left() == 0.0
    monkeypatch.setattr(robot_body, "STATE", {"last_action": "pageant", "state": "done", "reason": None, "at": now - 10.0})
    assert event_tour.arm_cooldown_left() == 0.0
    monkeypatch.setattr(robot_body, "STATE", {"last_action": None, "state": None, "reason": None, "at": None})
    assert event_tour.arm_cooldown_left() == 0.0


def test_the_app_side_constant_is_the_one_waited_for():
    # (if the app's COOLDOWN_MS changes, this wait must change with it)
    from pathlib import Path

    java = (Path(__file__).resolve().parent.parent / "apps" / "emma-robot-android" / "app" / "src" / "main" / "java" / "com"
            / "emma" / "robot" / "control" / "BodyGestures.java").read_text(encoding="utf-8")
    assert "static final long COOLDOWN_MS = 3000;" in java
    src = Path(event_tour.__file__).read_text(encoding="utf-8")
    assert "APP_COOLDOWN_S = 3.0" in src


def test_khun_mikis_line_waits_for_the_arm_to_be_able_to_follow_it(tour, monkeypatch):  # noqa: F811
    _with(monkeypatch, lines={"beside_host": LINE})
    _says(tour, monkeypatch, voice=0.2)
    monkeypatch.setattr(event_tour, "HAND_AFTER_LINE_S", 0.15)        # (conftest: 0 -- the order needs its lead)
    waits = {"n": 0}

    def left():
        waits["n"] += 1
        if waits["n"] == 1:
            waits["asked_at"] = time.monotonic()
            return 0.4                                   # the wave's hand just down: 0.4 s of the app's cooldown left
        return 0.0

    monkeypatch.setattr(event_tour, "arm_cooldown_left", left)
    asked = {}
    from app import event_cues

    real_play = event_cues.play_line

    async def play_line(line_id, *a, **k):
        asked.setdefault(line_id, time.monotonic())
        return await real_play(line_id, *a, **k)

    monkeypatch.setattr(event_cues, "play_line", play_line)
    _run(tour)
    assert "asked_at" in waits and "tour_beside_host" in asked, (waits, asked)
    assert asked["tour_beside_host"] - waits["asked_at"] >= 0.38, asked["tour_beside_host"] - waits["asked_at"]
    log = tour["log"]
    assert log.index(("line", "tour_beside_host")) < log.index(("arm", "handshake")), log   # the line still first
    assert tour["view"]["ended"] == "done"


def test_no_line_no_wait(tour, monkeypatch):  # noqa: F811
    # a handshake with no line of its own (the guests'): the cooldown is the handshake's own retry, as it was
    called = []
    monkeypatch.setattr(event_tour, "arm_cooldown_left", lambda: called.append(1) or 0.0)
    _run(tour)
    assert called == [] and tour["view"]["ended"] == "done"
