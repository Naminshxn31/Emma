"""ROOM_SCREEN_BOOT_CLOSE (26 Nov, owner "ปุ่มจอใหญ่หาย กดไปก็ไม่เห็นเชื่อมเลย"): the server's start closed every room screen's
kiosk -- on the event day every restart (8 of them) took the hall page down. False (robot.env, event days only) = the start
leaves it up; the page reconnects by itself. Default true = the sales room as before."""
from __future__ import annotations

import asyncio

import pytest

from app import room_screens
from app.config import settings


@pytest.fixture
def watcher(monkeypatch):
    closed = []

    async def close_one(screen, by, timeout):
        closed.append((screen["name"], by))
        return {"ok": True}

    monkeypatch.setattr(room_screens, "offered", lambda: True)
    monkeypatch.setattr(room_screens, "screens", lambda: [{"name": "ล็อบบี้"}])
    monkeypatch.setattr(room_screens, "_close_one", close_one)
    monkeypatch.setattr(room_screens, "decide", lambda pose: None)
    monkeypatch.setattr(room_screens, "current_pose", lambda: None)
    monkeypatch.setattr(settings, "robot_chassis_poll_s", 0.5)
    return closed


def _start_and_stop():
    async def go():
        task = asyncio.create_task(room_screens._watch())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())


def test_the_start_closes_the_room_screens_by_default(watcher):
    assert settings.room_screen_boot_close is True                 # (conftest: the default, the sales room)
    _start_and_stop()
    assert watcher == [("ล็อบบี้", "boot")]


def test_on_event_days_a_restart_leaves_the_hall_page_up(watcher, monkeypatch):
    monkeypatch.setattr(settings, "room_screen_boot_close", False)
    _start_and_stop()
    assert watcher == []
