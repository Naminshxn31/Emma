"""Card 4 (the globe's clip) warns when the hall heard nothing (owner 26 Nov ~20:08 "ลองกดไปเพลงจอใหญ่ก็ไม่ขึ้น"): globe_clip.play
answered ok with `sound` False -- no hall page connected (the big screen closed at 19:20, never opened again) -- and the
card said "✓ ทำแล้ว". The step is still done (the picture went up on the globe), with GLOBE_NO_SOUND_TH on its mark: the
cards page's markWarn shows a done step's error_th, as it does for a line whose picture never came up."""
from __future__ import annotations

import asyncio
import copy
import json

import pytest

from app import event_order, event_script, globe_clip
from app.config import settings
from tests.test_event_order import SCRIPT, call, calls, event, rows  # noqa: F401 -- fixtures


@pytest.fixture
def globe_step(event, monkeypatch):  # noqa: F811
    doc = copy.deepcopy(SCRIPT)
    doc["order"][0]["steps"].insert(0, {"do": "globe"})
    with open(settings.ceremony_file, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    event_script.reset()
    event_order.reset()
    answer = {"ok": True, "sound": False, "waited_s": 0.79}

    async def play():
        return dict(answer)

    monkeypatch.setattr(globe_clip, "view", lambda: {"page": "loaded"})
    monkeypatch.setattr(globe_clip, "play", play)
    return answer


def _mark(n, i):
    return event_order.STATE["marks"].get(event_order._key(n, i)) or {}


def test_no_hall_page_the_card_is_done_and_says_the_hall_heard_nothing(globe_step, calls, call):  # noqa: F811
    assert asyncio.run(event_order.press(1, 0))["ok"]
    mark = _mark(1, 0)
    assert mark["state"] == "done" and mark["error_th"] == event_order.GLOBE_NO_SOUND_TH
    assert "เปิดจอใหญ่" in event_order.GLOBE_NO_SOUND_TH


def test_with_the_hall_heard_it_is_plainly_done(globe_step, calls, call):  # noqa: F811
    globe_step["sound"] = True
    assert asyncio.run(event_order.press(1, 0))["ok"]
    mark = _mark(1, 0)
    assert mark["state"] == "done" and not mark.get("error_th")
