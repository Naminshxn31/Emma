"""Card 2's own lights (walking review 26 Nov, #7): CEREMONY_LIGHTS sets a `card2` moment (the counter's light on) and no
production code ever sent it -- after a card 1 that stopped before the wave, card 2 ran in a dark lobby. The follow step
(card 2, started by itself after card 1 or by hand) sends it once card 2 has started; a refused start sends nothing."""
from __future__ import annotations

import asyncio
import copy
import json

import pytest

from app import ceremony_follow, event_order, event_script, event_tour
from tests.test_event_order import SCRIPT, calls, event  # noqa: F401 -- fixtures


@pytest.fixture
def card2(event, monkeypatch):  # noqa: F811
    from app.config import settings

    monkeypatch.setattr(settings, "ceremony_follow_host", True)      # (off = the follow step is not in the order)
    doc = copy.deepcopy(SCRIPT)
    doc["order"][0]["steps"].insert(0, {"do": "follow"})
    with open(settings.ceremony_file, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    event_script.reset()
    event_order.reset()
    sent = []
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: sent.append(name) or True)
    monkeypatch.setattr(ceremony_follow, "start_refusal", lambda: None)
    return sent


def test_card_2_turns_its_lights_on(card2, calls, monkeypatch):  # noqa: F811
    async def start(by="staff"):
        return {"ok": True}

    monkeypatch.setattr(ceremony_follow, "start", start)
    out = asyncio.run(event_order.press(1, 0))
    assert out["ok"], out
    assert card2 == ["card2"]


def test_a_refused_card_2_switches_nothing(card2, calls, monkeypatch):  # noqa: F811
    async def start(by="staff"):
        return {"ok": False, "error": "no_host_file", "error_th": "x"}

    monkeypatch.setattr(ceremony_follow, "start", start)
    assert asyncio.run(event_order.press(1, 0))["ok"] is False
    assert card2 == []
