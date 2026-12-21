"""Card 6 (the hand-over to Emma Event) is refused while the internet is down (review 26 Nov, outages per card): Emma
Event has no keeper of its own (OFFLINE_FALLBACK off on the robot), so it would open with no call -- mute, every walk
`no_call`, and the cards page's way back `no_event_call` -- while the ceremony's own call is kept through the outage
(CEREMONY_OFFLINE_KEEP). The step says why before it is pressed, and the press sends nothing to the face. Once the link is
back the same press hands over as before. Also: the keeper's way back waits at most a minute between dials (was 5)."""
from __future__ import annotations

import asyncio

import pytest

from app import ceremony, ceremony_offline, event_script, net_health
from app.config import settings
from tests.ceremony_app import ceremony_on
from tests.test_ceremony_app import _Face
from tests.test_event_order import REAL_SCRIPT, _snap, _step, event, rows  # noqa: F401 -- fixtures


@pytest.fixture
def link(monkeypatch):
    """A prober runs (as on the robot: NET_STATUS) and its word is set by the test."""
    monkeypatch.setattr(settings, "net_status", True)
    monkeypatch.setattr(settings, "net_probe_s", 15.0)
    state = {"down": True}
    monkeypatch.setattr(net_health.health, "offline", lambda: state["down"])
    return state


def test_a_handoff_while_the_link_is_down_is_refused_and_nothing_reaches_the_face(link, rows):  # noqa: F811
    face = ceremony_on(session=_Face())
    out = asyncio.run(ceremony.handoff("event", wait_s=0.05))
    assert out == {"ok": False, "error": "net_down", "error_th": ceremony.NET_DOWN_HANDOFF_TH, "reason": "net_down"}
    assert face.sent == [] and ceremony.STATE["handoff"] is None
    assert [(r["ok"], r["reason"]) for r in rows if r["event"] == "ceremony_handoff"] == [(False, "net_down")]
    # the link back: the same press asks the face as before
    link["down"] = False

    async def answered():
        task = asyncio.create_task(ceremony.handoff("event", wait_s=1.0))
        await asyncio.sleep(0)
        assert face.sent[-1] == {"type": "open_app", "app": "event"}
        assert ceremony.open_app_result(face, {"type": "open_app_result", "app": "event", "ok": True}) is True
        return await task

    assert asyncio.run(answered()) == {"ok": True, "app": "event"}


def test_no_prober_falls_back_to_the_ceremony_calls_own_offline_voice(monkeypatch):
    monkeypatch.setattr(settings, "net_status", False)
    monkeypatch.setattr(settings, "offline_fallback", False)
    assert ceremony.net_down() is False
    monkeypatch.setitem(ceremony_offline.STATE, "on", True)
    assert ceremony.net_down() is True


def test_the_handoff_step_says_why_before_it_is_pressed(event, link):  # noqa: F811
    """The real order's last step (card 6), on its step row: not ready with the reason while down, ready once back."""
    (event.parent / "floor1_ceremony.json").write_text(REAL_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    event_script.reset()
    end = _step(_snap(), 10, 1)                     # (scene 10's second step since 30 Nov: no card 3 walk, no globe there)
    assert end["do"] == "handoff" and end["ready"] is False and end["why_th"] == ceremony.NET_DOWN_HANDOFF_TH
    link["down"] = False
    end = _step(_snap(), 10, 1)
    assert end["ready"] is True and not end.get("why_th")


def test_the_way_back_waits_at_most_a_minute_between_dials():
    assert ceremony_offline.BACK_RETRY_MAX_S <= 60.0
    assert ceremony_offline.BACK_RETRY_S <= ceremony_offline.BACK_RETRY_MAX_S
