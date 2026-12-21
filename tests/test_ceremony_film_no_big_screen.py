"""The ceremony's film never opens the big screen itself (owner 26 Nov "ห้ามเปิดจอใหญ่", then on the Story video:
"เล่นเอง" -- after s09_l02, by itself). event_clips used to open the room PC's kiosk Chrome whenever no hall page was
watching: the press would take over the .250 laptop's screen. Now the ceremony's two film roads -- a cue's `clip` after
her line (event_cues._clip, while the Emma Ceremony app is on) and the order's `clip` step -- play only on a page that is
already up, and otherwise say why (`no_hall_page`). The Event app keeps the old road (it may open the screen). And card 2
sends the films to the hall page ahead of their line (robot -> screen is Wi-Fi)."""
from __future__ import annotations

import asyncio

import pytest

from app import ceremony, ceremony_follow, event_clips, event_cues, event_host, event_order, face_mirror, room_screens
from tests.test_event_order import _clips, _snap, _step, calls, event  # noqa: F401 -- fixtures
from tests.test_event_order_card2_lights import card2  # noqa: F401 -- fixture

STORY = {"id": "embassy_world_story", "title_th": "วิดีโอ Embassy World Story", "has_file": True, "path": None,
         "seconds": None, "after_th": None}


@pytest.fixture
def opened(monkeypatch):
    """Every ask to open the big screen, recorded -- none may come from the ceremony."""
    out = []

    async def open_screen(*args, **kwargs):
        out.append((args, kwargs))
        return {"ok": True}

    monkeypatch.setattr(room_screens, "open_screen", open_screen)
    monkeypatch.setattr(room_screens, "offered", lambda: True)          # a screen IS in the table (as on the robot)
    monkeypatch.setattr(event_clips, "table", lambda: {"embassy_world_story": dict(STORY)})
    event_clips.reset()
    yield out
    event_clips.reset()


def test_no_hall_page_is_refused_and_the_screen_is_never_opened(opened, monkeypatch):
    monkeypatch.setattr(face_mirror, "hall_up", lambda: False)
    got = asyncio.run(event_clips.play("embassy_world_story", open_screen=False))
    assert got == {"ok": False, "error": "no_hall_page", "error_th": event_clips.ERRORS_TH["no_hall_page"]}
    assert opened == [] and event_clips.STATE["phase"] == event_clips.IDLE
    assert "หุ่นไม่เปิดจอใหญ่เอง" in event_clips.ERRORS_TH["no_hall_page"]


def test_the_page_gone_between_the_press_and_the_film_fails_it_without_opening_the_screen(opened, monkeypatch):
    monkeypatch.setattr(face_mirror, "hall_up", lambda: False)
    ended = []

    async def on_end(clip, phase):
        ended.append(phase)

    monkeypatch.setattr(event_clips, "CONNECT_WAIT_S", 0.05)       # (a road that opened the screen would wait here)
    event_clips.STATE["seq"] = 7
    asyncio.run(event_clips._run(7, dict(STORY), False, on_end, False))
    assert opened == [] and event_clips.STATE["error"] == "no_hall_page" and ended == [event_clips.FAILED]


def test_the_event_app_keeps_its_road_it_may_open_the_screen(opened, monkeypatch):
    monkeypatch.setattr(face_mirror, "hall_up", lambda: False)
    monkeypatch.setattr(event_clips, "CONNECT_WAIT_S", 0.05)
    event_clips.STATE["seq"] = 3
    asyncio.run(event_clips._run(3, dict(STORY), False, None))      # (opened, then no page within the wait: failed)
    assert len(opened) == 1


@pytest.mark.parametrize("ceremony_on, expect", [(True, False), (False, True)])
def test_a_lines_film_asks_not_to_open_the_screen_while_the_ceremony_app_is_on(ceremony_on, expect, monkeypatch):
    seen = []

    async def play_clip(clip_id, *, by="staff", lead_in=False, open_screen=True):
        seen.append((clip_id, lead_in, open_screen))
        return {"ok": True}

    monkeypatch.setattr(ceremony, "on", lambda: ceremony_on)
    monkeypatch.setattr(event_host, "play_clip", play_clip)
    run = {"id": "s09_l02", "by": "staff", "cue": {"clip": "embassy_world_story"}}
    asyncio.run(event_cues._clip(run))
    assert seen == [("embassy_world_story", True, expect)] and run["clip_ok"] is True


def test_the_orders_film_step_waits_for_a_hall_page_not_for_the_big_screen(event, calls, monkeypatch):  # noqa: F811
    _clips(monkeypatch)                                   # a screen in the table, a page watching
    assert _step(_snap(), 2, 1)["ready"] is True
    monkeypatch.setattr(face_mirror, "hall_up", lambda: False)
    step = _step(_snap(), 2, 1)
    assert step["ready"] is False and step["why_th"] == event_clips.ERRORS_TH["no_hall_page"]
    assert asyncio.run(event_order.press(2, 1))["error"] == "not_ready" and calls == []
    # no screen in the table, a page up (opened by hand): the order's film plays
    monkeypatch.setattr(room_screens, "offered", lambda: False)
    monkeypatch.setattr(face_mirror, "hall_up", lambda: True)
    assert _step(_snap(), 2, 1)["ready"] is True


def test_card_2_sends_the_films_to_the_hall_page_ahead(card2, calls, monkeypatch):  # noqa: F811
    asked = []

    async def start(by="staff"):
        return {"ok": True}

    async def prepare():
        asked.append("films")

    monkeypatch.setattr(ceremony_follow, "start", start)
    monkeypatch.setattr(event_clips, "prepare", prepare)

    async def go():
        out = await event_order.press(1, 0)
        for _ in range(5):
            await asyncio.sleep(0)
        return out

    assert asyncio.run(go())["ok"]
    assert asked == ["films"]
