"""Walks finish with no Wi-Fi / a dropped call (owner 27 Nov: "เรื่องเดินอยากให้มันเดินให้เสร็จแม้กรณีไม่มีไวไฟหรือหลุด";
the rehearsal: "โดยเฉพาะเรื่องการเดินถ้าติดก็คือจบเลยนะ"). The staff page's silence is tested in test_event_host.py /
test_event_tour.py; here the call: a call socket still dialling is waited for (not the bell nobody can answer), and with
no call at all a pressed walk goes when the arm is known to be down."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app import event_walk, robot_body
from app.config import settings


@pytest.fixture
def faces(monkeypatch):
    """The robot face's sockets as event_walk sees them (robot_face_link.live_faces)."""
    from app import robot_face_link

    box = {"faces": []}
    monkeypatch.setattr(robot_face_link, "live_faces", lambda: list(box["faces"]))
    monkeypatch.setattr(robot_face_link, "is_status_link", lambda face: getattr(face, "status", False))
    monkeypatch.setattr(event_walk, "_keep_call", lambda: None)
    return box


def test_a_call_still_dialling_is_waited_for_not_rung(faces, monkeypatch):
    """27 Nov (Wi-Fi review): a new call claims the robot face before its provider is up (session.py), up to 12 s on the
    ceremony keeper's first dial -- the bell then reaches no page (it is mid-dial) and the walk was refused `no_call`."""
    from app import wake

    monkeypatch.setattr(event_walk, "DIALLING_WAIT_S", 3.0)
    rung = []

    async def summon(**k):
        rung.append(k)
        return 0

    monkeypatch.setattr(wake, "summon", summon)
    call = SimpleNamespace(provider=None)
    faces["faces"] = [call]

    async def go():
        async def voice_comes():
            await asyncio.sleep(0.5)
            call.provider = object()
        asyncio.create_task(voice_comes())
        t0 = time.monotonic()
        up = await event_walk.call_for(lambda: True)
        return up, time.monotonic() - t0

    up, took = asyncio.run(go())
    assert up is True and rung == [] and 0.4 <= took < 2.0


def test_a_call_that_never_gets_its_voice_is_rung_after_the_wait(faces, monkeypatch):
    from app import wake

    monkeypatch.setattr(event_walk, "DIALLING_WAIT_S", 0.4)
    rung = []

    async def summon(**k):
        rung.append(k)
        return 0                                         # nobody answers

    monkeypatch.setattr(wake, "summon", summon)
    faces["faces"] = [SimpleNamespace(provider=None)]
    assert asyncio.run(event_walk.call_for(lambda: True)) is False
    assert len(rung) == 1


def test_no_call_and_no_socket_rings_at_once(faces, monkeypatch):
    from app import wake

    monkeypatch.setattr(event_walk, "DIALLING_WAIT_S", 5.0)
    rung = []

    async def summon(**k):
        rung.append(k)
        return 0

    monkeypatch.setattr(wake, "summon", summon)
    faces["faces"] = [SimpleNamespace(provider=None, status=True)]   # the status link only: not a call
    t0 = time.monotonic()
    assert asyncio.run(event_walk.call_for(lambda: True)) is False
    assert len(rung) == 1 and time.monotonic() - t0 < 1.0


@pytest.fixture
def startable(monkeypatch, tmp_path):
    """event_walk.start up to its spawn: every gate open, no call, the walker's launch answered ok."""
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(settings, "event_walk_arm_rest", True)
    monkeypatch.setattr(event_walk, "_faces", lambda: True)
    monkeypatch.setattr(event_walk, "_other_walker", lambda: False)
    monkeypatch.setattr(event_walk, "_app_latched", lambda: False)
    monkeypatch.setattr(event_walk, "pose_busy", lambda: False)
    box = {"asked_rest": 0, "launched": 0}

    async def no_call(run, autonomous=False):
        return False

    async def rest():
        box["asked_rest"] += 1
        return False

    async def launch(run, steps, dock, on_end):
        box["launched"] += 1
        run.state = "walking"
        return {"ok": True, "run": run.view()}

    monkeypatch.setattr(event_walk, "_call_up", no_call)
    monkeypatch.setattr(event_walk, "_arm_rested", rest)
    monkeypatch.setattr(event_walk, "_launch", launch)
    from app import robot_face_link

    monkeypatch.setitem(robot_face_link.LATCH_SEEN, "at", 0.0)
    robot_body.reset_state()
    yield box
    robot_body.reset_state()
    event_walk.STATE["run"] = None


def _start(**kw):
    return asyncio.run(event_walk.start("guest_1", "แขก 1", [{"to": [0.0, 0.0]}], dock=None, **kw))


@pytest.mark.parametrize("last", ["rest", "handshake", "pageant"])
def test_no_call_a_pressed_walk_goes_when_the_arm_is_known_down(startable, last):
    robot_body.STATE.update(last_action=last, state="done", reason=None, at=time.time() - 120)
    out = _start()
    assert out["ok"] is True and startable["launched"] == 1, out


def test_an_old_arm_row_or_one_before_the_latch_is_not_known_down(startable):
    """Review 27 Nov: the operator screen moves the arm with no row the server sees, and opening it latches the app --
    a row from before the latch was last seen on, or older than ARM_DOWN_MAX_AGE_S, is not the arm's state now."""
    from app import robot_face_link

    robot_body.STATE.update(last_action="rest", state="done", reason=None, at=time.time() - event_walk.ARM_DOWN_MAX_AGE_S - 5)
    assert _start()["error"] == "no_call"
    robot_body.STATE.update(at=time.time() - 30)
    robot_face_link.LATCH_SEEN["at"] = time.time() - 10              # B / the operator screen since that rest
    assert _start()["error"] == "no_call"
    robot_face_link.LATCH_SEEN["at"] = time.time() - 60              # the latch before it: the rest came after
    assert _start()["ok"] is True and startable["launched"] == 1


def test_a_latch_reported_by_the_robot_face_is_remembered(monkeypatch):
    from app import robot_face_link

    monkeypatch.setitem(robot_face_link.LATCH_SEEN, "at", 0.0)
    face = SimpleNamespace()
    robot_face_link._note_face_nav(face, {"type": "nav_status", "state": "idle", "stop_latch_s": 0}, 0.0)
    assert robot_face_link.LATCH_SEEN["at"] == 0.0
    robot_face_link._note_face_nav(face, {"type": "nav_status", "state": "idle", "stop_latch_s": 42}, 0.0)
    assert time.time() - robot_face_link.LATCH_SEEN["at"] < 2.0
    robot_face_link._FACE_NAV.pop(id(face), None)


def test_a_call_that_drops_during_the_rest_falls_back_the_same(startable, monkeypatch):
    """Review 27 Nov: the call was up for `_call_up`, gone when the rest was asked (`_arm_rested` False, no call face)."""
    async def up(run, autonomous=False):
        return True

    monkeypatch.setattr(event_walk, "_call_up", up)
    monkeypatch.setattr(event_walk, "_call_face", lambda: None)
    robot_body.STATE.update(last_action="handshake", state="done", reason=None, at=time.time() - 20)
    out = _start()
    assert out["ok"] is True and startable["asked_rest"] == 1 and startable["launched"] == 1, out


def test_a_rest_refused_with_the_call_still_up_is_still_refused(startable, monkeypatch):
    async def up(run, autonomous=False):
        return True

    monkeypatch.setattr(event_walk, "_call_up", up)
    monkeypatch.setattr(event_walk, "_call_face", lambda: SimpleNamespace(provider=object()))
    robot_body.STATE.update(last_action="rest", state="done", reason=None, at=time.time() - 20)
    out = _start()
    assert out["ok"] is False and out["error"] == "arm_not_rest" and startable["launched"] == 0, out


@pytest.mark.parametrize("state", [("speech_right", "done"), ("handshake", "started"), ("rest", "failed"),
                                   ("rest", "stopped"), (None, None)])
def test_no_call_and_the_arm_not_known_down_is_still_refused(startable, state):
    action, st = state
    if action is not None:
        robot_body.STATE.update(last_action=action, state=st, reason=None, at=time.time())
    out = _start()
    assert out["ok"] is False and out["error"] == "no_call" and startable["launched"] == 0, out


def test_no_call_a_walk_nobody_pressed_is_still_refused(startable):
    robot_body.STATE.update(last_action="rest", state="done", reason=None, at=time.time())
    out = _start(autonomous=True)
    assert out["ok"] is False and out["error"] == "no_call" and startable["launched"] == 0, out


def test_the_rests_ack_waits_longer_than_a_gestures(monkeypatch):
    monkeypatch.setattr(settings, "robot_body_ack_timeout_s", 2.5)
    monkeypatch.setattr(event_walk, "REST_ACK_TIMEOUT_S", 8.0)
    assert event_walk._rest_ack_timeout() == 8.0
    monkeypatch.setattr(settings, "robot_body_ack_timeout_s", 9.0)
    assert event_walk._rest_ack_timeout() == 9.0
