"""Card 2's follow mode comes back by itself after a server restart (owner 25 Nov 2026 ~21:00, "ระบบกลับมาฟังเอง").
It lives in memory: every restart turned it off and she was deaf to Khun Miki until staff pressed card 2 again
("พูดแล้วหุ่นเงียบ", rehearsal 25 Nov). `ceremony._rearm_follow`, spawned by `claim`, starts it when the restored
order has card 2 done."""
import asyncio
from types import SimpleNamespace

import pytest

from app import ceremony, ceremony_follow, event_order, turnlog


@pytest.fixture
def setup(monkeypatch):
    calls = []
    state = {"done": True, "on": False}

    async def start(*, by="order"):
        calls.append(by)
        return {"ok": True, "follow": "on"}

    monkeypatch.setattr(ceremony, "REARM_AFTER_S", 0.0)
    monkeypatch.setattr(ceremony_follow, "start", start)
    monkeypatch.setattr(event_order, "follow_done", lambda: state["done"])
    monkeypatch.setitem(ceremony_follow.STATE, "on", False)
    rows = []
    monkeypatch.setattr(turnlog, "record", lambda *a, **k: rows.append((a, k)))
    session = SimpleNamespace(profile=ceremony.PROFILE)
    monkeypatch.setitem(ceremony.STATE, "session", session)
    return SimpleNamespace(calls=calls, state=state, session=session, rows=rows)


def test_a_new_ceremony_call_turns_card_2_back_on_when_it_was_done(setup):
    asyncio.run(ceremony._rearm_follow(setup.session))
    assert setup.calls == ["restart"]
    assert any(k.get("action") == "rearm" and k.get("ok") for _a, k in setup.rows)


def test_nothing_when_card_2_was_not_done_or_follow_is_on_or_the_call_is_gone(setup, monkeypatch):
    setup.state["done"] = False                                     # a reset order / before card 1's end
    asyncio.run(ceremony._rearm_follow(setup.session))
    assert setup.calls == []
    setup.state["done"] = True
    monkeypatch.setitem(ceremony_follow.STATE, "on", True)          # already listening
    asyncio.run(ceremony._rearm_follow(setup.session))
    assert setup.calls == []
    monkeypatch.setitem(ceremony_follow.STATE, "on", False)
    asyncio.run(ceremony._rearm_follow(SimpleNamespace(profile=ceremony.PROFILE)))   # not the call now on
    assert setup.calls == []


def test_claim_spawns_it(monkeypatch):
    spawned = []
    monkeypatch.setattr(ceremony, "_spawn", lambda coro: (spawned.append(getattr(coro, "__name__", "")), coro.close()))
    monkeypatch.setattr(ceremony, "file_replies", lambda doc=None: "cues")
    monkeypatch.setattr(turnlog, "record", lambda *a, **k: None)
    session = SimpleNamespace(profile=ceremony.PROFILE)
    monkeypatch.setitem(ceremony.STATE, "session", None)
    assert ceremony.claim(session) is True
    assert "_rearm_follow" in spawned
    monkeypatch.setitem(ceremony.STATE, "session", None)


def test_follow_done_reads_the_orders_card_2_mark(monkeypatch):
    scenes = [{"n": 1, "steps": [{"i": 0, "do": "manual"}, {"i": 1, "do": "opening"}, {"i": 2, "do": "follow"}]}]
    monkeypatch.setattr(event_order, "_scenes", lambda: scenes)
    monkeypatch.setattr(event_order, "_restore_once", lambda sc: None)
    monkeypatch.setitem(event_order.STATE, "marks", {})
    assert event_order.follow_done() is False
    monkeypatch.setitem(event_order.STATE, "marks", {event_order._key(1, 2): {"state": "done"}})
    assert event_order.follow_done() is True
    monkeypatch.setitem(event_order.STATE, "marks", {event_order._key(1, 2): {"state": "failed"}})
    assert event_order.follow_done() is False
