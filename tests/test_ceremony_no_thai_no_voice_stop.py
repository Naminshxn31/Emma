"""A stop from her voice is not honored in the Emma Ceremony app's call (owner 25 Nov 2026 ~20:30).

Rehearsal 25 Nov 20:27, card 1 of the ceremony: during her pageant wave somebody in the room said
"ไป ต่อ เกิน ไป แล้ว" (the mic is open while the robot moves), the model called stop_moving ->
event_walk.stop_from("voice") -> the tour's stop counter moved and card 1 ended "voice". The owner:
"ไม่ฟังภาษาไทยกับคำว่าหยุด". In the ceremony app's call (event_host.ceremony_now -- the probe the
reply gate's Thai rule asks too) stop_moving, move_body(stop) and the offline provider's heard stop
stop NOTHING, in any language; staff's red stop still stops; outside the ceremony app (the sales
room, the Emma Event app) a voice stop stops as before. The Thai reply gate itself is
tests/test_ceremony_no_thai.py's (transcript_filter, another session's work).
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app import event_host, event_tour, event_walk, robot_body, robot_nav, turnlog
from app.config import settings
from app.offline import asr
from app.tools import robot_link
from tests.ceremony_app import ceremony_on
from tests.test_offline_provider import FakeEngine, _approved_lines, _run, _stop_seen, offline  # noqa: F401

#: The words of 20:27, as the turnlog had them.
HEARD_2027 = "ไป ต่อ เกิน ไป แล้ว"


@pytest.fixture(autouse=True)
def _clean_walk_and_tour():
    """conftest resets neither: a tour or a stop count from another test must not decide these."""
    event_walk.reset()
    event_tour.reset()
    yield
    event_tour.reset()
    event_walk.reset()


@pytest.fixture
def rows(monkeypatch):
    out: list[dict] = []
    monkeypatch.setattr(turnlog, "record", lambda event, **kw: out.append({"event": event, **kw}))
    return out


@pytest.fixture
def wires(monkeypatch):
    """Every road a voice stop could take past the walk's own stop, recorded instead of taken."""
    calls: list[tuple] = []

    async def send(command, **kw):
        calls.append(("board", command))
        return "mock"

    async def nav_stop(face):
        calls.append(("face_nav_stop", face))
        return {"ok": True, "nav_stop": {"accepted": True, "reason": None},
                "body_stop": {"accepted": True, "reason": None}, "instruction": "x"}

    async def body_request(action, *a, **kw):
        calls.append(("body", action))
        return {"ok": True, "hardware": "requested"}

    monkeypatch.setattr(robot_link, "send", send)
    monkeypatch.setattr(robot_nav, "stop", nav_stop)
    monkeypatch.setattr(robot_body, "request", body_request)
    return calls


def _ceremony_tour() -> int:
    """Card 1 under way as the ceremony's opening step (event_tour owner "ceremony"), its stops seen now."""
    seen = event_walk.stops()
    event_tour.STATE.update(seq=7, scene="debut", phase="after_debut", ended=None, owner="ceremony",
                            until=time.monotonic() + 120.0, stops_seen=seen)
    assert event_tour.active()
    return seen


def _stop_moving():
    from app.tools.robot import stop_moving

    return asyncio.run(stop_moving())


def _move_body_stop():
    from app.tools.body import move_body

    return asyncio.run(move_body("stop"))


# ---- in the ceremony app's call: nothing stops ---------------------------------------------------------------------

def test_a_voice_stop_in_the_ceremony_call_stops_nothing(rows, wires):
    ceremony_on()
    seen = _ceremony_tour()
    for out, tool, action in ((_stop_moving(), "stop_moving", None), (_move_body_stop(), "move_body", "stop")):
        assert out["ok"] is False and out["hardware"] == "refused" and out["error"] == "ceremony_voice_stop", tool
        assert out["instruction"] == robot_nav.CEREMONY_VOICE_STOP_SAY
        assert {"event": "voice_stop_ignored", "tool": tool, "action": action, "walking": False} in rows
    assert wires == [], "no stop went anywhere: not the face, not the arm, not the board"
    assert event_walk.stops() == seen and event_walk.STATE["last_stop"] is None
    assert event_tour.active() and event_tour.STATE["ended"] is None, "card 1 goes on"
    # the row names no words of anybody's
    for row in rows:
        if row["event"] == "voice_stop_ignored":
            assert set(row) == {"event", "tool", "action", "walking"}


def test_the_card_1_cut_of_20_27_no_longer_happens_through_the_registry(rows, wires, monkeypatch):
    """The model's stop_moving from Thai words while she walks, the way it ran: through registry.dispatch, where a stop
    `preempt`s the cue-only refusal (that is why the room's Thai reached the walk at all)."""
    from app import heard
    from app.tools import registry
    import app.tools.robot as robot_tools

    call = ceremony_on()                                                 # cue-only, no live window
    seen = _ceremony_tour()
    monkeypatch.setattr(settings, "tools_enabled", True)
    monkeypatch.setattr(settings, "tool_groups", "robot")
    saved = dict(registry._REGISTRY)
    token = registry.session_profile.set("ceremony")
    try:
        if registry.get("stop_moving") is None:                          # another test cleared the registry
            registry.tool(name="stop_moving", description="test", parameters={"type": "object", "properties": {}},
                          tags=["robot"], preempt=lambda args: True)(robot_tools.stop_moving)
        assert event_host.cue_only_closed() and registry._preempts(registry.get("stop_moving"), {})
        heard.record(HEARD_2027, call)
        out = asyncio.run(registry.dispatch("stop_moving", {}))
    finally:
        registry.session_profile.reset(token)
        registry._REGISTRY.clear()
        registry._REGISTRY.update(saved)
        heard.forget(call)
    assert out["error"] == "ceremony_voice_stop" and wires == []
    assert event_walk.stops() == seen and event_tour.active()
    assert not [r for r in rows if r["event"] == "tool_refused"], "refused by the stop itself, not by cue-only"


def test_the_live_window_open_changes_nothing(rows, wires):
    """Card 2's follow window / "ตอบสด" open: tools run there -- the stop still does not."""
    ceremony_on()
    assert event_host.live_open(cue_id="s4_recommend", brief_th=None)
    assert event_host.ceremony_now() and not event_host.cue_only_closed()
    seen = _ceremony_tour()
    assert _stop_moving()["error"] == "ceremony_voice_stop"
    assert _move_body_stop()["error"] == "ceremony_voice_stop"
    assert wires == [] and event_walk.stops() == seen


def test_the_named_ceremony_refuses_it_too(rows, wires):
    ceremony_on(replies="named")
    assert _stop_moving()["error"] == "ceremony_voice_stop" and wires == []


def test_the_instruction_quotes_no_sentence_and_names_no_staff_or_button():
    say = robot_nav.CEREMONY_VOICE_STOP_SAY
    assert "'หยุดแล้ว'" in say and "ไม่ต้องพูดอะไร" in say
    for word in ("ทีมงาน", "ปุ่ม", "E-stop"):                            # ceremony.ADHOC_PROMPT_TH: no staff, no buttons
        assert word not in say, word


# ---- staff's red stop still stops in the ceremony --------------------------------------------------------------------

def test_the_staff_red_stop_still_stops_in_the_ceremony(rows, wires):
    ceremony_on()
    seen = _ceremony_tour()
    out = asyncio.run(event_host.stop())
    assert out["ok"] is True and out["tour_stopped"] is True
    assert event_walk.stops() == seen + 1 and event_walk.STATE["last_stop"] == "staff"
    assert event_tour.STATE["ended"] == "staff"
    assert not [r for r in rows if r["event"] == "voice_stop_ignored"]


# ---- outside the ceremony app: a voice stop stops, as before --------------------------------------------------------

@pytest.mark.parametrize("where", ["sales_room", "event_app"])
def test_outside_the_ceremony_app_a_voice_stop_still_stops(rows, wires, where):
    from app import session as session_module

    if where == "event_app":
        session_module._active = SimpleNamespace(profile="event")        # the Emma Event app's call: card 1 there
    assert not event_host.ceremony_now()
    seen = event_walk.stops()
    out = _stop_moving()
    assert out.get("error") != "ceremony_voice_stop"
    assert event_walk.stops() == seen + 1 and event_walk.STATE["last_stop"] == "voice"
    assert ("board", "cancel_navigation") in wires
    _move_body_stop()
    assert event_walk.stops() == seen + 2 and ("body", "stop") in wires
    assert not [r for r in rows if r["event"] == "voice_stop_ignored"]


def test_a_probe_that_fails_lets_the_stop_go(rows, wires, monkeypatch):
    """A broken check must never be why something did not stop."""
    def boom():
        raise RuntimeError("probe")

    monkeypatch.setattr(event_host, "ceremony_now", boom)
    seen = event_walk.stops()
    _stop_moving()
    assert event_walk.stops() == seen + 1


# ---- the offline provider's heard stop ------------------------------------------------------------------------------

@pytest.mark.parametrize("heard_text", ["หยุด", HEARD_2027 + " หยุด", "Emma stop"])
def test_offline_a_heard_stop_in_the_ceremony_is_silent(offline, monkeypatch, tmp_path, rows, heard_text):  # noqa: F811
    """Offline: a heard stop used to cut her voice and dispatch the stop tool. In the ceremony app's call: neither."""
    _approved_lines(tmp_path, monkeypatch)
    monkeypatch.setattr(asr, "engine", lambda: FakeEngine(heard_text, "th"))
    monkeypatch.setattr(offline.OfflineProvider, "_robot_moving", staticmethod(lambda: True))
    monkeypatch.setattr(offline, "_mic_deaf", lambda: False)             # the robot moves: the mic is open
    calls = _stop_seen(monkeypatch, offline)
    ceremony_on()
    events = _run(offline.OfflineProvider("Despina", "x"), audio_frames=8)
    assert calls == []
    assert not [e for e in events if e.kind in ("tool_call", "interrupted", "assistant_transcript", "audio")]
    routes = [r for r in rows if r["event"] == "offline_route"]
    assert routes and routes[-1]["action"] == "silent" and routes[-1]["why"] == "voice_stop_ignored"


def test_offline_outside_the_ceremony_the_heard_stop_still_goes(offline, monkeypatch, tmp_path, rows):  # noqa: F811
    _approved_lines(tmp_path, monkeypatch)
    monkeypatch.setattr(asr, "engine", lambda: FakeEngine("หยุด", "th"))
    monkeypatch.setattr(offline.OfflineProvider, "_robot_moving", staticmethod(lambda: True))
    calls = _stop_seen(monkeypatch, offline)
    assert not event_host.ceremony_now()
    _run(offline.OfflineProvider("Despina", "x"), audio_frames=8)
    assert calls == [("stop_moving", {})]
