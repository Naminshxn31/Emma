"""EVENT_GREET_BACK: a guest's spoken greeting gets the handshake too on the Emma Event app (owner 30 Nov 2026:
"อย่าลืมจับมือทักทายทุกครั้งที่เจอคนนะ หรือมีคนพูดด้วยเวลาทักทายพวกนี้"). app/greet_back.py."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app import greet_back, robot_arm, robot_face_link
from app.config import settings


class _Call:
    def __init__(self, profile="event"):
        self.profile = profile


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "event_greet_back", True)
    monkeypatch.setattr(settings, "robot_greeting_gesture_enabled", True)
    monkeypatch.setattr(robot_face_link, "is_robot_face", lambda s: True)
    from app import event_host

    monkeypatch.setattr(event_host, "ceremony_now", lambda: False)
    monkeypatch.setattr(robot_arm, "LAST_GREET", [0.0])
    asked = []

    async def greet(session=None):
        asked.append(session)
        return True

    monkeypatch.setattr(robot_arm, "greet", greet)
    greet_back.reset()
    return asked


@pytest.mark.parametrize("text", ["สวัสดีค่ะ", "สวัสดีครับเอ็มม่า", "หวัดดี", "Hello Emma", "hi there", "Emma, hello!",
                                  "Good morning", "你好", "こんにちは", "Hola", "Bonjour Emma", "안녕하세요"])
def test_greetings(text):
    assert greet_back.is_greeting(text), text


@pytest.mark.parametrize("text", ["สวัสดิการมีอะไรบ้าง", "ห้องมีกี่แบบ", "ผมอยากถามว่าสวัสดีไหม", "history of the project",
                                  "which floor", "high floor please", "Hilton is near?", ""])
def test_not_greetings(text):
    assert not greet_back.is_greeting(text), text


def test_a_greeting_asks_for_the_hand_once_per_utterance_and_gap(on, monkeypatch):
    call = _Call()

    async def go():
        assert greet_back.heard(call, "สวัสดี", "u1") is True
        assert greet_back.heard(call, "ค่ะ", "u1") is False                  # same utterance
        assert greet_back.heard(call, "Hello", "u2") is False                # inside SHAKE_GAP_S
        await asyncio.sleep(0)
    asyncio.run(go())
    assert on == [call]


def test_one_utterance_is_one_hand_even_past_the_gap(on):
    call = _Call()

    async def go():
        assert greet_back.heard(call, "สวัสดี", "u1") is True
        greet_back._last[0] = 0.0                                          # the gap long past
        assert greet_back.heard(call, "ค่ะ เอ็มม่า", "u1") is False         # still the same utterance
        await asyncio.sleep(0)
    asyncio.run(go())
    assert on == [call]


def test_the_greeting_split_over_transcript_pieces_counts(on):
    call = _Call()

    async def go():
        assert greet_back.heard(call, "Hel", "u1") is False
        assert greet_back.heard(call, "lo Emma", "u1") is True
        await asyncio.sleep(0)
    asyncio.run(go())
    assert on == [call]


def test_a_camera_greetings_hand_counts_for_the_gap(on, monkeypatch):
    import time

    monkeypatch.setattr(robot_arm, "LAST_GREET", [time.monotonic()])
    assert greet_back.heard(_Call(), "สวัสดี", "u1") is False
    assert on == []


def test_only_the_event_apps_robot_face_call_with_the_switch(on, monkeypatch):
    for profile in ("condo", "ceremony", "joke"):
        assert greet_back.heard(_Call(profile), "สวัสดี", "u-" + profile) is False
    monkeypatch.setattr(robot_face_link, "is_robot_face", lambda s: False)
    assert greet_back.heard(_Call(), "สวัสดี", "pc") is False
    monkeypatch.setattr(robot_face_link, "is_robot_face", lambda s: True)
    monkeypatch.setattr(settings, "event_greet_back", False)
    assert greet_back.heard(_Call(), "สวัสดี", "off") is False
    from app import event_host

    monkeypatch.setattr(settings, "event_greet_back", True)
    monkeypatch.setattr(event_host, "ceremony_now", lambda: True)
    assert greet_back.heard(_Call(), "สวัสดี", "cer") is False
    assert on == []


def test_the_session_feeds_it_and_robot_env_turns_it_on():
    root = Path(__file__).resolve().parent.parent
    src = (root / "app" / "session.py").read_text(encoding="utf-8")
    assert "greet_back.heard(self, event.text" in src
    env = (root / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    assert "EVENT_GREET_BACK=true" in [ln for ln in env.splitlines() if not ln.startswith("#")]
    arm = (root / "app" / "robot_arm.py").read_text(encoding="utf-8")
    assert "LAST_GREET[0] = _monotonic()" in arm
