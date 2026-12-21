"""The staff page's dead man's switch in the ceremony (owner 25 Nov 2026 ~20:45: card 1's rehearsal ended
"control_lost" at guest 2 -- the polls from the staff side stopped over Wi-Fi for more than 5 s while the robot's own
log ran on; asked "ยืดเป็น 15 วิช่วงพิธี"). While the Emma Ceremony app owns the call the window is CEREMONY_HEARTBEAT_S,
everywhere else EVENT_WALK_HEARTBEAT_S as before."""
from __future__ import annotations

import time
from pathlib import Path

from app import event_host, event_roam, event_walk
from app.config import settings


def _at(monkeypatch, silent_s, *, ceremony, window=15.0):
    monkeypatch.setattr(settings, "event_walk_heartbeat_s", 5.0)
    monkeypatch.setattr(settings, "ceremony_heartbeat_s", window)
    monkeypatch.setattr(event_host, "ceremony_now", lambda: ceremony)
    monkeypatch.setitem(event_walk.STATE, "heartbeat", time.monotonic() - silent_s)


def test_the_ceremony_app_gets_the_longer_window(monkeypatch):
    _at(monkeypatch, 8.0, ceremony=True)
    assert event_walk.heartbeat_window_s() == 15.0
    assert event_roam.page_alive() is True
    _at(monkeypatch, 16.0, ceremony=True)
    assert event_roam.page_alive() is False


def test_everything_else_keeps_five_seconds(monkeypatch):
    _at(monkeypatch, 8.0, ceremony=False)
    assert event_walk.heartbeat_window_s() == 5.0
    assert event_roam.page_alive() is False
    _at(monkeypatch, 3.0, ceremony=False)
    assert event_roam.page_alive() is True


def test_off_or_shorter_or_an_error_is_the_walks_own(monkeypatch):
    _at(monkeypatch, 8.0, ceremony=True, window=0.0)
    assert event_walk.heartbeat_window_s() == 5.0
    _at(monkeypatch, 8.0, ceremony=True, window=2.0)
    assert event_walk.heartbeat_window_s() == 5.0      # never shorter than the walk's own

    def boom():
        raise RuntimeError("no ceremony module")

    _at(monkeypatch, 8.0, ceremony=True)
    monkeypatch.setattr(event_host, "ceremony_now", boom)
    assert event_walk.heartbeat_window_s() == 5.0


def test_the_walks_own_watch_reads_the_same_window():
    import inspect

    src = inspect.getsource(event_walk._watch)
    assert "heartbeat_window_s()" in src and "settings.event_walk_heartbeat_s" not in src
    assert "event_walk.heartbeat_window_s()" in inspect.getsource(event_roam.page_alive)


def test_on_the_robot_a_silent_page_never_stops_the_ceremony(monkeypatch):
    # owner ~21:00 "การ์ดเดินต่อเองเมื่อมือถือหลุด": inf, read the way config.py reads it
    env = (Path(__file__).resolve().parents[1] / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    line = next(l for l in env.replace("\r\n", "\n").split("\n") if l.startswith("CEREMONY_HEARTBEAT_S="))
    window = float(line.split("=", 1)[1] or 0)
    assert window == float("inf")
    _at(monkeypatch, 3600.0, ceremony=True, window=window)
    assert event_roam.page_alive() is True               # an hour without a poll: still walking
    _at(monkeypatch, 8.0, ceremony=False, window=window)
    assert event_roam.page_alive() is False              # the Event app / sales robot: 5 s as before
    monkeypatch.setitem(event_walk.STATE, "heartbeat", None)
    _at(monkeypatch, 0.0, ceremony=True, window=window)
    monkeypatch.setitem(event_walk.STATE, "heartbeat", None)
    assert event_roam.page_alive() is False              # never a press from a page at all: not alive


def test_the_default_changes_nothing():
    src = (Path(__file__).resolve().parents[1] / "app" / "config.py").read_text(encoding="utf-8")
    assert 'os.getenv("CEREMONY_HEARTBEAT_S", "0")' in src
    assert settings.ceremony_heartbeat_s == 0.0          # conftest's pin: no .env of a machine changes the suite
