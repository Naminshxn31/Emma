"""Card 1 waves on the walk up to Khun Miki (owner 29 Nov 2026: "ให้เดินไปหามิกิด้วยพร้อมโบก พอไปถึงเอาลงเร็วๆ แล้วหันหน้าจับมือ
เลย"; CEREMONY_WAVE_WALKING, app/event_tour.py `_wave_on_the_way`). What these hold down:
* the switch on: no standing pageant at the corner -- the counter leg sets out right after the walk out, the pageant is
  asked ON that walk (the debut's own walk exception: event_pageant.walk_is_mine true when it is asked), the recorded
  line after it, the hand sent down once her voice is over, before the first handshake;
* the first handshake waits until the APP says no pageant is up (its ack's est_ms null), never on the server's belief;
* the switch off: the standing wave as before (tests/test_ceremony_opening.py holds that whole order).
"""
from __future__ import annotations

import pytest

from app import event_pageant, event_tour, event_walk
from app import robot_face_link as link
from app.config import settings
from tests.test_ceremony_opening import STARTED, _kinds, _run, stage  # noqa: F401 -- the fixture, used by name

#: The counter leg as a walk that takes a moment (the wave happens on it): started, walking 1.5 s, arrived.
WALKS = STARTED + "import time; time.sleep(1.5); print('[ 1.5] step 1 done', flush=True)"


@pytest.fixture
def waving(stage, monkeypatch):
    """The opening's stage with CEREMONY_WAVE_WALKING on, the counter leg a walk of 1.5 s, and every pageant request
    logged with whether the walk under way was the pageant's own (the face link's exception) when it was asked."""
    box = stage
    monkeypatch.setattr(settings, "ceremony_wave_walking", True)
    box["walkers"][2] = WALKS
    box["end_est"] = []                                   # est_ms the app answers to each pageant_end, in turn (then None)
    asks = {"end": 0}

    async def request(session, kind, payload, timeout):
        action = payload["action"]
        box["log"].append(("pageant", action, event_pageant.walk_is_mine(), event_walk.walking()))
        if action == "pageant_end":
            k = asks["end"]
            asks["end"] += 1
            est = box["end_est"][k] if k < len(box["end_est"]) else None
            return {"accepted": True, "reason": None, "est_ms": est}
        return {"accepted": True, "reason": None, "est_ms": 18000}

    monkeypatch.setattr(link, "request", request)
    return box


def _walk_at(log, n):
    return next(k for k, e in enumerate(log) if e[0] == "walk" and e[1] == n)


def test_the_hand_comes_up_on_the_walk_to_khun_miki_not_at_the_corner(waving):
    box = waving
    _run(box, timeout=30.0)
    log = box["log"]
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    first, second = _walk_at(log, 1), _walk_at(log, 2)
    pageant = next(k for k, e in enumerate(log) if e[:2] == ("pageant", "pageant"))
    # nothing of the pageant between the walk out and the counter leg: it is asked once that leg is under way...
    assert first < second < pageant, log
    # ...on the walk it is the exception for (robot_face_link._pageant_walk asks walk_is_mine)
    assert log[pageant][2] is True and log[pageant][3] is True, log[pageant]
    line = log.index(("line", "scene_debut", "en"))
    hand = log.index(("arm", "handshake"))
    end = next(k for k, e in enumerate(log) if e[:2] == ("pageant", "pageant_end"))
    assert pageant < line < end < hand, log
    assert [e[1] for e in log if e[0] == "arm"] == ["handshake"] * 4           # Khun Miki and the three guests
    # the opening's wave row says it happened, on the way
    rows = {r["key"]: r["state"] for r in event_tour.STATE.get("opening") or []}
    assert rows.get("wave") == "done", event_tour.STATE.get("opening")


def test_the_first_handshake_waits_for_the_app_to_say_the_hand_is_down(waving):
    box = waving
    box["end_est"] = [3000, 3000, 1500]                    # still coming down at the first three asks
    _run(box, timeout=30.0)
    log = box["log"]
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    ends = [k for k, e in enumerate(log) if e[:2] == ("pageant", "pageant_end")]
    hand = log.index(("arm", "handshake"))
    # asked until the app had nothing up (the fourth ask) -- and only then the hand out to Khun Miki
    assert len(ends) >= 4 and ends[3] < hand, log
    assert not [k for k in ends if k > hand], log


def test_the_switch_off_is_the_standing_wave_at_the_corner(stage):
    box = stage
    box["walkers"][2] = WALKS
    assert settings.ceremony_wave_walking is False
    _run(box, timeout=30.0)
    log = box["log"]
    second = _walk_at(log, 2)
    assert ("pageant", "pageant") in log[:second] and ("line", "scene_debut", "en") in log[:second], log
    assert "pageant" not in _kinds(log[second:second + 2]), log


def test_the_wave_walks_only_for_the_ceremony_with_a_tour_and_a_pageant(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_wave_walking", True)
    event_tour.reset()
    try:
        event_tour.STATE.update(owner="ceremony", tour_on=True, counter_ok=True,
                                plan=[{"kind": "walk", "spot": "beside_host"}, {"kind": "handshake"}])
        assert event_tour._wave_walks({"pageant": True}) is True
        assert event_tour._wave_walks({"pageant": False}) is False
        event_tour.STATE["owner"] = "event"                  # the Event page's card 1: as it was
        assert event_tour._wave_walks({"pageant": True}) is False
        event_tour.STATE.update(owner="ceremony", counter_ok=False)
        assert event_tour._wave_walks({"pageant": True}) is False
        monkeypatch.setattr(settings, "ceremony_wave_walking", False)
        event_tour.STATE["counter_ok"] = True
        assert event_tour._wave_walks({"pageant": True}) is False
    finally:
        event_tour.reset()


def test_a_card_reset_forgets_a_wave_left_for_the_walk():
    class Done:
        def done(self):
            return True

    event_tour.STATE.update(wave_walk={"scene": "debut", "begun": False}, waving=Done())
    event_tour.reset()
    assert event_tour.STATE.get("wave_walk") is None and event_tour.STATE.get("waving") is None


def test_the_wave_task_ends_with_the_card_but_never_mid_start():
    """Review 29 Nov: the task is cancelled at the card's end / the handshake's wait -- but not while the pageant's start
    is out to the app (cut there, an accepted start would leave the hand up with no run on the server to end it)."""
    import asyncio

    async def go():
        async def forever():
            await asyncio.sleep(30)

        event_tour.reset()
        mid_start = asyncio.get_running_loop().create_task(forever())
        event_tour.STATE.update(wave_walk={"asking": True}, waving=mid_start)
        event_tour._stop_waving()
        await asyncio.sleep(0)
        assert not mid_start.cancelled() and event_tour.STATE["waving"] is None
        mid_start.cancel()
        later = asyncio.get_running_loop().create_task(forever())
        event_tour.STATE.update(wave_walk={"asking": False}, waving=later)
        event_tour._end(event_tour.STATE["seq"], "staff")
        await asyncio.sleep(0)
        assert later.cancelled() and event_tour.STATE["waving"] is None
        event_tour.reset()

    asyncio.run(go())
