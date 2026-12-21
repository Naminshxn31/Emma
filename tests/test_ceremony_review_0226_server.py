"""The 26 Nov 02:45 review's server-side fixes (the page's are in test_ceremony_review_0226.py):
4. "Turn the lights back on" is not "too early" when the lights-off line's lights switched and the line was cut after.
6. "เริ่มลำดับใหม่" during the lights' read-back wait does not tick the fresh order.
And the snapshot's red-stop count, which card 1's two-part press reads."""
from __future__ import annotations

import asyncio

from app import ceremony_follow, event_order, event_tour
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures
from tests.test_event_order_lights import _mark as _mark_of, _press_and_settle, lights  # noqa: F401 -- `lights`


# ---- 4 + 6: the lights ------------------------------------------------------------------------------------------

def test_lights_on_is_not_too_early_once_the_lights_off_switched(lights, calls, call, rows, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ceremony_follow, "lines", lambda: {"s08_l10": {"after": "s08_l06", "kind": "host"}})
    monkeypatch.setattr(ceremony_follow, "_all_host_cues", lambda: [])
    assert ceremony_follow._too_early("s08_l10", []) is True          # nothing yet: too early, as before
    assert _press_and_settle(8, 0)["ok"]
    assert event_order.lights_ran("s08_l06")
    # the line then cut (a red stop settles it "failed") -- the lobby is dark all the same
    event_order.STATE["marks"][event_order._key(8, 0)]["state"] = "failed"
    assert ceremony_follow._too_early("s08_l10", []) is False
    event_order.reset()                                                # a fresh order: not this order's lights
    assert not event_order.lights_ran("s08_l06")


def test_a_reset_during_the_read_back_does_not_tick_the_fresh_order(lights, calls, call, rows, monkeypatch):  # noqa: F811
    async def slow(name, cap=None):
        event_order.reset()                                            # "เริ่มลำดับใหม่" while the switches answer
        return {"state": "done", "done": 3, "of": 3, "moment": name}

    monkeypatch.setattr(event_tour, "lights_now", slow)
    assert _press_and_settle(8, 0)["ok"]
    assert _mark_of(8, 1) is None and event_order.STATE["last"] is None
    row, = [r for r in rows if r["event"] == "ceremony_lights"]
    assert row["state"] == "done" and row["tick"] is None


def test_the_stops_count_is_the_red_stops():
    event_order.reset()
    before = event_order.STATE["stops"]
    event_order.staff_stopped()
    assert event_order.STATE["stops"] == before + 1
    snap = asyncio.run(event_order.snapshot())
    assert snap is None or snap["stops"] == before + 1
