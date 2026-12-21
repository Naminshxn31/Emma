"""Two walk guards of the ceremony's order (walking review 26 Nov, scratch tests test_rw_card3_twice / test_rw_drive_box):

* a walk step is not ready while the order's opening step (card 1) was never pressed, skipped or run -- a stray double
  tap on card 3 walked her out of the box to Khun Miki and the globe (the walk's own gates read the box latch, which
  only the in-box tick sets). Skipped card 1 (the robot not in the box) = walks as before;
* a walk step pressed again while its own walk runs is refused ("walking") -- card 3 twice went to Khun Miki, raised the
  arm and walked to the globe all over again."""
from __future__ import annotations

import asyncio
import copy
import json

import pytest

from app import event_order, event_script, event_walk
from tests.test_event_order import SCRIPT, _snap, _step, _walkable, calls, event  # noqa: F401 -- fixtures


@pytest.fixture
def with_opening(event):  # noqa: F811
    """Our script with an opening step (card 1) before scene 1's walk."""
    from app.config import settings

    doc = copy.deepcopy(SCRIPT)
    doc["order"][0]["steps"].insert(0, {"do": "opening", "scene": "debut"})
    with open(settings.ceremony_file, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    event_script.reset()
    event_order.reset()
    return event


def test_a_walk_waits_for_card_1(with_opening, calls, monkeypatch):  # noqa: F811
    _walkable(monkeypatch, with_opening)
    walk = _step(_snap(), 1, 1)
    assert walk["do"] == "walk" and walk["ready"] is False
    assert walk["why_th"] == event_order.BEFORE_OPENING_TH
    out = asyncio.run(event_order.press(1, 1))
    assert out["ok"] is False and out["error"] == "not_ready" and ("walk", "stage_centre") not in calls
    # card 1 skipped (she is not in the box): walks as before
    assert asyncio.run(event_order.skip(1, 0))["ok"]
    assert _step(_snap(), 1, 1)["ready"] is True
    assert asyncio.run(event_order.press(1, 1))["ok"] and ("walk", "stage_centre") in calls


def test_no_opening_in_the_order_walks_as_before(event, calls, monkeypatch):  # noqa: F811
    _walkable(monkeypatch, event)
    assert _step(_snap(), 1, 0)["ready"] is True
    assert asyncio.run(event_order.press(1, 0))["ok"]


def test_a_walk_pressed_again_while_it_walks_is_refused(event, calls, monkeypatch):  # noqa: F811
    _walkable(monkeypatch, event)
    assert asyncio.run(event_order.press(1, 0))["ok"]
    run = type("Run", (), {"id": "run-1", "state": "running", "reason": None, "view": lambda self: {}})()
    monkeypatch.setattr(event_walk, "current", lambda: run)
    assert _step(_snap(), 1, 0)["mark"]["state"] == "running"
    again = asyncio.run(event_order.press(1, 0))
    assert again["ok"] is False and again["error"] == "walking"
    assert [c for c in calls if c[0] == "walk"] == [("walk", "stage_centre")]          # one walk, not two
    # arrived: pressed again = a walk again (the staff's two taps on a step already done)
    run.state = "arrived"
    assert _step(_snap(), 1, 0)["mark"]["state"] == "done"
    assert asyncio.run(event_order.press(1, 0))["ok"]
