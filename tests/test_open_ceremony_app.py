"""The cards page's "เปิดแอป Emma Ceremony" (owner 26 Nov 2026 ~10:50: "ไม่มีบังคับเปิดแอพงานหรอ" -> "เปิดแอปพิธีตอนนี้ + ทำปุ่ม").

After a boot the robot is in Emma Event (its BootReceiver) and the cards page could only say "open Emma Ceremony on the
robot". app/ceremony.py `open_ceremony_app` asks Emma Event's OWN face (its call, the robot's user agent) to open Emma
Ceremony -- the hand-over's machinery the other way -- and waits for its `open_app_result`:
* only Emma Event's call: no call, the ceremony app's, a desk tab -- refused, nothing sent;
* not while an event walk runs;
* its answer, and only its answer about "ceremony", ends the wait; an Event APK from before says it cannot;
* POST /ceremony/open-ceremony-app: refused with the ceremony app already on."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app import ceremony, event_walk, robot_face_link
from app import session as session_module
from app.config import settings
from tests.ceremony_app import ceremony_on
from tests.test_event_order import rows  # noqa: F401 -- fixture


class _Face:
    """A robot face's call: what it was sent."""

    def __init__(self, profile="event", robot=True):
        self.sent: list = []
        self.provider = None
        self.profile = profile
        if robot:
            robot_face_link._CLAIMED[id(self)] = self

    async def _send_json(self, doc):
        self.sent.append(doc)


@pytest.fixture
def event_face(monkeypatch):
    monkeypatch.setattr(settings, "robot_face_token", "")
    face = _Face()
    monkeypatch.setattr(session_module, "_active", face)
    yield face
    robot_face_link._CLAIMED.pop(id(face), None)


def test_emma_events_face_is_asked_and_its_answer_ends_the_wait(event_face, rows):
    async def go():
        task = asyncio.create_task(ceremony.open_ceremony_app(wait_s=1.0))
        await asyncio.sleep(0)
        assert event_face.sent == [{"type": "open_app", "app": "ceremony"}]
        # another call, another app: nothing
        assert ceremony.open_app_result(SimpleNamespace(), {"app": "ceremony", "ok": True}) is False
        assert ceremony.open_app_result(event_face, {"app": "event", "ok": True}) is False
        assert ceremony.open_app_result(event_face, {"type": "open_app_result", "app": "ceremony", "ok": True,
                                                     "reason": None}) is True
        return await task

    assert asyncio.run(go()) == {"ok": True, "app": "ceremony"}
    assert ceremony.STATE["handoff"] is None
    assert [(r["app"], r["ok"]) for r in rows if r["event"] == "ceremony_open_app"] == [("ceremony", True)]


def test_an_event_apk_from_before_says_it_cannot(event_face, rows):
    async def go():
        task = asyncio.create_task(ceremony.open_ceremony_app(wait_s=1.0))
        await asyncio.sleep(0)
        ceremony.open_app_result(event_face, {"app": "ceremony", "ok": False, "reason": "unknown_app"})
        return await task

    out = asyncio.run(go())
    assert out["ok"] is False and out["reason"] == "unknown_app"
    assert out["error_th"] == "เปิดแอป Emma Ceremony ไม่ได้ — เปิดเองบนหุ่น (แอป Emma Event บนหุ่นยังเป็นรุ่นที่เปิดแอปพิธีไม่ได้)"


def test_no_answer_says_to_open_it_by_hand(event_face):
    out = asyncio.run(ceremony.open_ceremony_app(wait_s=0.05))
    assert out["ok"] is False and out["reason"] == "no_answer"
    assert out["error_th"].startswith("เปิดแอป Emma Ceremony ไม่ได้ — เปิดเองบนหุ่น")
    assert ceremony.STATE["handoff"] is None


@pytest.mark.parametrize("who", ["none", "ceremony", "desk"])
def test_only_emma_events_own_face_is_asked(monkeypatch, who):
    monkeypatch.setattr(settings, "robot_face_token", "")
    face = None if who == "none" else _Face(profile="ceremony" if who == "ceremony" else "event", robot=who != "desk")
    monkeypatch.setattr(session_module, "_active", face)
    out = asyncio.run(ceremony.open_ceremony_app(wait_s=0.05))
    assert out == {"ok": False, "error": "no_event_call", "error_th": ceremony.NO_EVENT_CALL_TH}
    assert face is None or face.sent == []
    if face is not None:
        robot_face_link._CLAIMED.pop(id(face), None)


def test_no_call_rings_the_page_muted_and_asks_the_call_that_comes(monkeypatch):
    """The robot 26 Nov ~12:25: Emma Event's page "Muted since 10:44", no call -- the button said "no call". Now the
    page is rung with an `event_` reason (answered under a held mic, the call opens muted) and that call is asked."""
    monkeypatch.setattr(settings, "robot_face_token", "")
    monkeypatch.setattr(session_module, "_active", None)
    face = _Face()
    rings = []

    async def call_for(still, *, reason="event_walk"):
        rings.append(reason)
        session_module._active = face                     # the page dialled (muted)
        return True

    monkeypatch.setattr(event_walk, "call_for", call_for)

    async def go():
        task = asyncio.create_task(ceremony.open_ceremony_app(wait_s=1.0))
        for _ in range(20):
            await asyncio.sleep(0)
            if face.sent:
                break
        ceremony.open_app_result(face, {"app": "ceremony", "ok": True})
        return await task

    try:
        assert asyncio.run(go()) == {"ok": True, "app": "ceremony"}
        assert rings == ["event_open_ceremony"] and face.sent == [{"type": "open_app", "app": "ceremony"}]
    finally:
        robot_face_link._CLAIMED.pop(id(face), None)


def test_a_ring_nobody_answers_says_no_call(monkeypatch):
    monkeypatch.setattr(settings, "robot_face_token", "")
    monkeypatch.setattr(session_module, "_active", None)

    async def call_for(still, *, reason="event_walk"):
        return False

    monkeypatch.setattr(event_walk, "call_for", call_for)
    assert asyncio.run(ceremony.open_ceremony_app(wait_s=0.05))["error"] == "no_event_call"


def test_not_while_an_event_walk_runs(event_face, monkeypatch):
    monkeypatch.setattr(event_walk, "walking", lambda: True)
    out = asyncio.run(ceremony.open_ceremony_app(wait_s=0.05))
    assert out["error"] == "walking" and event_face.sent == []


def test_the_route(monkeypatch, event_face):
    from fastapi.testclient import TestClient

    from app import event_control_server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    asked = []

    async def fake(*, wait_s=None):
        asked.append(True)
        return {"ok": True, "app": "ceremony"}

    monkeypatch.setattr(ceremony, "open_ceremony_app", fake)
    client = TestClient(event_control_server.app)
    assert client.post("/ceremony/open-ceremony-app", json={}).status_code == 403      # no key cookie: nothing
    client.get("/ceremony-control?key=staff-secret")
    assert client.post("/ceremony/open-ceremony-app", json={}).json() == {"ok": True, "app": "ceremony"}
    assert asked == [True]
    ceremony_on(session=_Face(profile="ceremony"))
    out = client.post("/ceremony/open-ceremony-app", json={}).json()
    assert out["error"] == "already" and asked == [True]
