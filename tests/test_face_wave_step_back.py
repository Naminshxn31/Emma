"""FACE_GREETING_WAVE and FACE_STEP_BACK (owner 14 Dec 2026: "แล้วอยากให้มันทักก่อน แล้วยกมือทักทาย แต่ถ้าเจอแล้ว
หน้าไม่สามารถอ่านได้ก็บอกให้เขาถอย"; asked which unreadable face, he answered "ทั้งสองกรณี").

The wave: robot log 14 Dec, every camera greeting of the morning sent its handshake the moment the text was accepted,
about 2 s before her first word. Now `greet_arm` (the vendor's "ยกแขนทักทาย") goes once her voice of the greeting has
started -- the real speech_gestures pacing, the real robot_body gates and the real robot_face_link with a fake face
page (tests/test_speech_gestures.py), nothing reaches a robot.

Stepping back: somebody the lidar sees within 0.7 m in front with no face read for 3 s (case one -- the head camera,
19 deg wide, saw a face 1 time in 18 with a person at 0.4 m, 1-14 Dec), and a face read that is probably somebody she
may name (case two, facewatch `Sighting.unclear`).
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from app import display, events, facewatch, greeter, lidar_people, robot_arm, speech_gestures
from app import robot_face_link as link
from app import session as session_module
from app.config import settings
from tests.test_events import Session
from tests.test_facewatch import FRAME, _at_score, _sees, _watcher
from tests.test_speech_gestures import Face, caps

ROOT = Path(__file__).resolve().parent.parent
WAVE_CAPS = {"greet_arm": "verified", "handshake": "verified",
             "raise_right_arm": "operator_mapped", "raise_left_arm": "operator_mapped"}


# -- the switches -------------------------------------------------------------------------------------------------

def test_both_off_by_default_and_the_robot_turns_them_on():
    from app.config import Settings

    fresh = Settings()
    assert fresh.face_greeting_wave is False and fresh.face_step_back is False
    robot = (ROOT / "data/robot-server/robot.env").read_text(encoding="utf-8")
    assert "\nFACE_GREETING_WAVE=true\n" in robot and "\nFACE_STEP_BACK=true\n" in robot
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "\nFACE_GREETING_WAVE=false\n" in example and "\nFACE_STEP_BACK=false\n" in example


# -- the wave -----------------------------------------------------------------------------------------------------

@pytest.fixture
def arm(monkeypatch):
    for flag in ("robot_body_enabled", "robot_arm_enabled", "robot_arm_motion_enabled", "robot_arm_groups_enabled"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "robot_body_ack_timeout_s", 0.5)
    monkeypatch.setattr(settings, "speech_gesture_first_s", 0.0)
    monkeypatch.setattr(settings, "speech_gestures", False)
    monkeypatch.setattr(settings, "face_greeting_wave", True)
    monkeypatch.setattr(settings, "robot_greeting_gesture_enabled", True)
    rows, shakes = [], []
    from app import turnlog

    monkeypatch.setattr(turnlog, "record", lambda kind, **f: rows.append((kind, f)))

    async def greet(*, session):
        shakes.append(session)
        return True

    monkeypatch.setattr(robot_arm, "greet", greet)
    return {"rows": rows, "shakes": shakes}


def _wave_rows(rows):
    return [f for kind, f in rows if kind == "speech_gesture" and f.get("wave")]


def test_off_the_handshake_goes_with_the_text_as_before(monkeypatch):
    shakes = []

    async def greet(*, session):
        shakes.append(session)
        return True

    monkeypatch.setattr(robot_arm, "greet", greet)
    live = Session()
    monkeypatch.setattr(session_module, "_active", live)

    async def body():
        display.set_audio_lead(0)
        return await events.announce("สวัสดีค่ะ", source="face_known", arm_greeting=True, max_wait=5, then_pause=0)

    assert asyncio.run(body()) is True and shakes == [live]


def test_off_on_the_robot_face_the_handshake_goes_with_the_text(arm, monkeypatch):
    monkeypatch.setattr(settings, "face_greeting_wave", False)

    async def body():
        face = Face()
        face.provider = Session().provider
        caps(face, WAVE_CAPS)
        monkeypatch.setattr(session_module, "_active", face)
        display.set_audio_lead(0)
        assert await events.announce("สวัสดีค่ะ", source="face_known", arm_greeting=True,
                                     max_wait=5, then_pause=0) is True
        return face

    face = asyncio.run(body())
    assert arm["shakes"] == [face] and face.ws.commands() == []


def test_on_but_not_the_robot_face_the_handshake_goes_with_the_text(arm, monkeypatch):
    live = Session()
    monkeypatch.setattr(session_module, "_active", live)

    async def body():
        display.set_audio_lead(0)
        return await events.announce("สวัสดีค่ะ", source="face_known", arm_greeting=True, max_wait=5, then_pause=0)

    assert asyncio.run(body()) is True and arm["shakes"] == [live]


def test_on_the_robot_face_nothing_moves_until_her_voice_then_greet_arm(arm, monkeypatch):
    async def body():
        face = Face()
        face.provider = Session().provider
        caps(face, WAVE_CAPS)
        monkeypatch.setattr(session_module, "_active", face)
        display.set_audio_lead(0)
        assert await events.announce("สวัสดีค่ะ", source="face_known", arm_greeting=True,
                                     max_wait=5, then_pause=0) is True
        await asyncio.sleep(0.05)
        before = (face.ws.commands(), list(arm["shakes"]))
        face.speaks_for(4.0)
        speech_gestures.on_audio(face)                     # her greeting's first chunk
        await asyncio.sleep(0.2)
        return before, face.ws.commands()

    (before_cmds, before_shakes), after = asyncio.run(body())
    assert before_cmds == [] and before_shakes == []
    assert after == ["greet_arm"] and arm["shakes"] == []
    assert speech_gestures.LAST["action"] == "greet_arm"   # focus: her own hand, not "the robot is moving"
    assert _wave_rows(arm["rows"])[-1]["accepted"] is True


def test_the_wave_is_timed_from_the_greetings_voice_not_an_older_replys(arm, monkeypatch):
    monkeypatch.setattr(settings, "speech_gesture_first_s", 0.3)

    async def body():
        face = Face()
        caps(face, WAVE_CAPS)
        assert speech_gestures.queue_greeting_wave(face) is True
        await asyncio.sleep(0.05)
        speech_gestures.on_audio(face)
        await asyncio.sleep(0.1)
        early = face.ws.commands()
        await asyncio.sleep(0.4)
        return early, face.ws.commands()

    early, late = asyncio.run(body())
    assert early == [] and late == ["greet_arm"]


def test_a_robot_without_greet_arm_gets_the_handshake_at_her_voice(arm):
    async def body():
        face = Face()
        caps(face, {"handshake": "verified"})               # no greet_arm to play
        assert speech_gestures.queue_greeting_wave(face) is True
        speech_gestures.on_audio(face)
        await asyncio.sleep(0.1)
        return face

    face = asyncio.run(body())
    assert face.ws.commands() == [] and arm["shakes"] == [face]
    row = _wave_rows(arm["rows"])[-1]
    assert row["reason"] == "not_playable" and row["fallback"] == "handshake"


def test_an_arm_that_is_busy_gets_no_handshake_either(arm):
    async def body():
        face = Face(answer=lambda f: {"accepted": False, "reason": "busy"})
        caps(face, WAVE_CAPS)
        speech_gestures.queue_greeting_wave(face)
        speech_gestures.on_audio(face)
        await asyncio.sleep(0.1)
        return face

    face = asyncio.run(body())
    assert face.ws.commands() == ["greet_arm"] and arm["shakes"] == []
    assert _wave_rows(arm["rows"])[-1]["reason"] == "busy"


def test_no_voice_no_wave(arm, monkeypatch):
    monkeypatch.setattr(speech_gestures, "WAVE_VOICE_WAIT_S", 0.05)

    async def body():
        face = Face()
        caps(face, WAVE_CAPS)
        speech_gestures.queue_greeting_wave(face)
        await asyncio.sleep(0.1)
        speech_gestures.on_audio(face)                     # a reply long after: not the greeting's voice
        await asyncio.sleep(0.1)
        return face

    face = asyncio.run(body())
    assert face.ws.commands() == [] and arm["shakes"] == []
    assert _wave_rows(arm["rows"])[-1]["reason"] == "no_voice"


def test_a_greeting_cut_before_its_hand_went_up_waves_nothing(arm):
    async def body():
        face = Face()
        caps(face, WAVE_CAPS)
        speech_gestures.queue_greeting_wave(face)
        speech_gestures.on_interrupted(face)
        speech_gestures.on_audio(face)
        await asyncio.sleep(0.1)
        return face

    face = asyncio.run(body())
    assert face.ws.commands() == [] and _wave_rows(arm["rows"])[-1]["reason"] == "interrupted"


def test_speech_beats_wait_for_the_wave_to_come_down(arm, monkeypatch):
    monkeypatch.setattr(settings, "speech_gestures", True)
    monkeypatch.setattr(settings, "speech_gesture_min_left_s", 0.5)
    monkeypatch.setattr(settings, "speech_gesture_gap_s", 0.1)

    async def body():
        face = Face(answer=lambda f: {"accepted": True, "reason": None, "status": "verified", "est_ms": 400})
        caps(face, WAVE_CAPS)
        face.speaks_for(3.0)
        speech_gestures.queue_greeting_wave(face)
        speech_gestures.on_audio(face)
        await asyncio.sleep(0.3)
        mid = face.ws.commands()
        await asyncio.sleep(0.6)
        return mid, face.ws.commands()

    mid, late = asyncio.run(body())
    assert mid == ["greet_arm"]                            # nothing over the wave (0.4 s + the gap)
    assert late[:2] == ["greet_arm", "raise_right_arm"]


# -- stepping back: case two (a face read, probably somebody she may name) ----------------------------------------

@pytest.fixture
def step(monkeypatch):
    monkeypatch.setattr(settings, "face_step_back", True)
    greeter.reset_step_back()
    yield
    greeter.reset_step_back()


def _unclear(score=0.46, unclear="band"):
    return facewatch.Sighting(kind="stranger", name=None, score=score, meta={}, faces_in_frame=1, unclear=unclear)


def test_a_face_read_stamps_read_at_and_a_frame_without_one_does_not(monkeypatch):
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    monkeypatch.setattr(facewatch.faces, "locate", lambda frame, det_size=640: [])
    w.see(FRAME, now=1)
    assert w.read_at is None
    _sees(monkeypatch, _at_score(0.30))
    w.see(FRAME, now=2)
    assert w.read_at == 2


def test_a_face_under_the_bar_but_probably_known_is_unclear(monkeypatch):
    from app import consent

    monkeypatch.setattr(settings, "face_step_back", True)
    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=0.5)
    assert s is not None and s.kind == "stranger" and s.unclear == "band"


def test_off_a_probably_known_stranger_is_not_unclear(monkeypatch):
    """(the switch off: `unclear` is not even worked out -- review 14 Dec)"""
    from app import consent

    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=0.5)
    assert s is not None and s.kind == "stranger" and s.unclear is None


def test_a_stranger_well_under_the_bar_is_not_unclear(monkeypatch):
    from app import consent

    monkeypatch.setattr(settings, "face_step_back", True)
    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.38))                   # in the camera's "probable" band, under UNCLEAR_LOW
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=0.5)
    assert s is not None and s.kind == "stranger" and s.unclear is None


def test_somebody_it_may_never_name_is_not_asked_to_step_back(monkeypatch):
    from app import consent

    monkeypatch.setattr(settings, "face_step_back", True)
    monkeypatch.setattr(consent, "may_name", lambda name: (False, "revoked"))
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    assert w.see(FRAME, now=0.5).unclear is None


def test_the_unclear_stranger_is_greeted_and_asked_to_step_back(step):
    text = greeter.greeting_for(_unclear())
    assert "ถอย" in text and "หันหน้า" in text and "ห้ามพูดถึงกล้อง" in text and "ห้ามเดาว่าเป็นใคร" in text


def test_off_the_unclear_stranger_gets_the_usual_greeting(monkeypatch):
    monkeypatch.setattr(settings, "face_step_back", False)
    assert "ถอย" not in greeter.greeting_for(_unclear())


def test_a_clear_stranger_and_a_group_are_not_asked(step, monkeypatch):
    assert "ถอย" not in greeter.greeting_for(_unclear(unclear=None))
    monkeypatch.setattr(greeter, "_is_group", lambda sighting: True)
    assert greeter._asks_back(_unclear()) is False


def test_asked_back_then_named_is_greeted_by_name_without_a_second_hello(step, monkeypatch):
    """The owner at 0.468 then named at 0.547: asked to step back, then the name -- not swallowed as "the person just
    greeted anonymously", and the name's greeting is the ask's second half."""
    from app import consent

    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(session_module, "_active", None)
    said = []

    async def announce(text, **kw):
        said.append(text)
        return True

    monkeypatch.setattr(events, "announce", announce)
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=0.5)
    asyncio.run(greeter._greet(s, w))
    assert "ถอย" in said[-1]
    assert [e.get("greeting") for e in w._strangers] == ["asked_back"]
    _sees(monkeypatch, _at_score(0.60))                    # stepped back, facing: the name
    named = w.see(FRAME, now=4)
    assert named is not None and named.name == "ต้า" and named.after_step_back is True
    assert w._strangers == []                              # the asked face is forgotten, not "greeted anonymously"
    text = greeter.greeting_for(named)
    assert "ห้ามทักสวัสดีหรือแนะนำตัวซ้ำ" in text and "ต้า" in text
    assert greeter._asks_back(named) is False


def test_a_known_face_with_no_ask_before_it_gets_the_usual_greeting(step):
    plain = facewatch.Sighting(kind="known", name="ต้า", score=0.6, meta={}, faces_in_frame=1)
    assert "ห้ามทักสวัสดีหรือแนะนำตัวซ้ำ" not in greeter.greeting_for(plain)


def _asked_back(monkeypatch, at=0.5):
    from app import consent

    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=at)
    assert w.stranger_greeting(s.stranger_ref, "asked_back", now=at) is True
    return w


def test_asked_back_then_still_a_stranger_waits_for_them_to_step_back(step, monkeypatch):
    w = _asked_back(monkeypatch)
    w.see(FRAME, now=3)
    assert w.see(FRAME, now=3.5) is None and "ขอให้ถอย" in w.status["verdict"]


def test_asked_back_then_still_a_stranger_6s_after_her_voice_is_greeted_once_as_its_second_half(step, monkeypatch):
    """Review 14 Dec: they stepped back as asked, the face is read, nobody it knows -- a greeting that thanks them and
    goes on (not silence after "please step back"), and only once. Round three: 6 s after her voice of the ask ENDED,
    not after its text (6 s from the text was the end of her line -- before they had stepped back)."""
    w = _asked_back(monkeypatch)
    assert w.ask_heard(w._strangers[0]["n"], at=5.5) is True   # text at 0.5, her voice 1.5-5.5
    w.see(FRAME, now=9)
    assert w.see(FRAME, now=9.5) is None                  # 4 s after her voice: still giving them time
    s = w.see(FRAME, now=11.5)
    assert s is not None and s.kind == "stranger" and s.after_step_back is True and s.unclear is None
    assert w._strangers[0]["greeting"] == "sent"           # she did say hello: not "waiting", not unsent
    text = greeter.greeting_for(s)
    assert "ขอบคุณ" in text and "ห้ามทักสวัสดีซ้ำ" in text and "ถอย" in text and greeter._asks_back(s) is False
    w.see(FRAME, now=12)
    assert w.see(FRAME, now=12.5) is None                 # never twice


def test_no_voice_reported_the_second_half_waits_for_a_guess_of_her_line(step, monkeypatch):
    w = _asked_back(monkeypatch)                           # text at 0.5, no voice clock: heard ~8.5
    w.see(FRAME, now=13)
    assert w.see(FRAME, now=13.5) is None
    assert w.see(FRAME, now=14.5).after_step_back is True


def test_an_ask_older_than_a_minute_is_spent(step, monkeypatch):
    """Round three: walked off and back 7 minutes later -- not "thanks for stepping back"; she did greet them."""
    w = _asked_back(monkeypatch)
    w.see(FRAME, now=420)
    assert w.see(FRAME, now=420.5) is None and w._strangers[0]["greeting"] == "sent"
    assert "ทักแล้ว" in w.status["verdict"]


def test_a_name_read_long_after_the_ask_is_not_its_second_half(step, monkeypatch):
    w = _asked_back(monkeypatch)
    _sees(monkeypatch, _at_score(0.60))                    # (the same vector: swallowed as the greeted stranger)
    assert w.see(FRAME, now=300) is None and "ไม่ทักซ้ำ" in w.status["verdict"]


def _sees_at(monkeypatch, vec, box):
    from app import faces

    face = faces.Face(tuple(box), 0.9, vec)
    monkeypatch.setattr(faces, "locate", lambda frame, det_size=640: [face])


def test_the_asked_person_matching_no_vector_in_the_same_place_is_not_asked_again(step, monkeypatch):
    """Round three: their next frames matched neither their own blurry face nor a name and scored in the band again
    -- a new stranger, unclear, asked a second time. Stepped back = a smaller face in about the same place."""
    w = _asked_back(monkeypatch)                           # their face at (0, 0, 200, 200)
    _sees_at(monkeypatch, _at_score(0.46, other=9), (100, 100, 220, 220))   # IoU 0.23, its centre inside
    w.see(FRAME, now=3)
    assert w.see(FRAME, now=3.5) is None and "ขอให้ถอย" in w.status["verdict"]
    assert len(w._strangers) == 1


def test_somebody_else_in_another_place_is_a_new_stranger(step, monkeypatch):
    w = _asked_back(monkeypatch)
    _sees_at(monkeypatch, _at_score(0.30, other=9), (400, 200, 600, 400))
    s = w.see(FRAME, now=3)
    assert s is not None and s.kind == "stranger" and s.after_step_back is False


def test_named_in_the_same_place_with_another_vector_is_the_asks_second_half(step, monkeypatch):
    w = _asked_back(monkeypatch)
    _sees_at(monkeypatch, _at_score(0.60, other=9), (100, 100, 220, 220))  # (no vector match with the asked face)
    named = w.see(FRAME, now=25)                           # past the usual 20 s same-spot window: the ask's own
    assert named is not None and named.name == "ต้า" and named.after_step_back is True and w._strangers == []


def test_the_follow_up_on_the_robot_introduces_her_and_never_opens_with_how_can_i_help(step, monkeypatch):
    monkeypatch.setattr(settings, "face_camera_source", "robot")
    monkeypatch.setattr(settings, "assistant_profile", "condo")
    s = facewatch.Sighting(kind="stranger", name=None, score=0.3, meta={}, faces_in_frame=1, after_step_back=True)
    text = greeter.greeting_for(s)
    assert "Emma" in text and "ห้ามเปิดด้วย \"มีอะไรให้ช่วยไหม\"" in text


def test_off_a_face_tied_to_an_ask_gets_the_usual_greeting(monkeypatch):
    monkeypatch.setattr(settings, "face_step_back", False)
    s = facewatch.Sighting(kind="stranger", name=None, score=0.3, meta={}, faces_in_frame=1, after_step_back=True)
    assert "ขอบคุณ" not in greeter.greeting_for(s)


def test_the_greeting_after_case_ones_ask_uses_it_up(step, monkeypatch):
    """Case one ties to no face: the greeting that follows is its second half, and the one after that a new hello."""
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(session_module, "_active", None)

    async def announce(text, **kw):
        return True

    monkeypatch.setattr(events, "announce", announce)
    greeter._note_step_back("close", None)
    s = facewatch.Sighting(kind="stranger", name=None, score=0.3, meta={}, faces_in_frame=1)
    assert "ขอบคุณ" in greeter.greeting_for(s)
    asyncio.run(greeter._greet(s, None))
    assert greeter._after_step_back() is False and "ขอบคุณ" not in greeter.greeting_for(s)


def test_off_a_leftover_ask_changes_no_greeting(step, monkeypatch):
    greeter._STEP.update(follow=time.monotonic(), kind="close")
    monkeypatch.setattr(settings, "face_step_back", False)
    assert greeter._after_step_back() is False and "ขอบคุณ" not in greeter.greeting_for(_unclear())


def test_right_after_case_ones_ask_an_unclear_face_is_not_asked_again(step):
    greeter._STEP.update(follow=time.monotonic(), kind="close")
    assert greeter._asks_back(_unclear()) is False
    text = greeter.greeting_for(_unclear())
    assert "ขอบคุณ" in text and "ห้ามทักสวัสดีซ้ำ" in text


def test_case_twos_ask_ties_its_second_half_to_that_face_not_to_anybody(step):
    """Review 14 Dec (global follow state): case two's ask follows its own face (`after_step_back`); somebody else
    walking up in the 30 s is greeted as anybody, and an unclear one is asked."""
    greeter._STEP.update(follow=time.monotonic(), kind="face")
    assert greeter._after_step_back() is False
    assert greeter._asks_back(_unclear()) is True


def test_the_asked_back_mark_lands_whatever_call_is_up(step, monkeypatch):
    """(not only on a call that owes greetings: a name read after stepping back is the point of asking)"""
    from app import consent

    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    monkeypatch.setattr(settings, "face_greet_owed", False)
    monkeypatch.setattr(session_module, "_active", None)
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=0.5)
    greeter._stranger_greeting(w, s, "asked_back")
    assert w._strangers[0]["greeting"] == "asked_back"


# -- stepping back: case one (standing close, no face read) -------------------------------------------------------

class _Person:
    def __init__(self, distance=0.5, bearing=5.0):
        self.distance, self.bearing = distance, bearing


@pytest.fixture
def lidar(monkeypatch):
    """`people`: what case one sees -- somebody who walked in and stands (lidar_people.standing). `things`: every
    cluster in front (lidar_people.people) -- defaults to the same."""
    seen = {"people": [_Person()], "things": None}
    monkeypatch.setattr(lidar_people, "enabled", lambda: True)
    monkeypatch.setattr(lidar_people, "background_ready", lambda now=None: True)
    monkeypatch.setattr(lidar_people, "people", lambda now=None, max_age=None: list(
        seen["people"] if seen["things"] is None else seen["things"]))
    monkeypatch.setattr(lidar_people, "standing", lambda now=None, still_s=None: [
        {"distance": p.distance, "bearing": p.bearing} for p in seen["people"]])
    return seen


PERSON = (0.5, 5.0)


class _W:
    read_at = None


def test_close_and_unread_for_three_seconds_is_due_once_per_stay(step, lidar):
    w = _W()
    assert greeter._step_back_due(w, 100.0) is None        # just arrived
    assert greeter._step_back_due(w, 102.0) is None
    assert greeter._step_back_due(w, 103.1) is not None
    greeter._STEP.update(asked_stay=True, asked_at=103.1)  # asked
    assert greeter._step_back_due(w, 110.0) is None        # same stay
    for t in range(112, 300, 2):                           # still there, past the 120 s gap: still the same stay
        assert greeter._step_back_due(w, float(t)) is None
    lidar["people"] = []
    greeter._step_back_due(w, 315.0)                       # gone 15 s: the stay is over
    lidar["people"] = [_Person()]
    greeter._step_back_due(w, 320.0)
    assert greeter._step_back_due(w, 323.5) is not None    # somebody new, past the 120 s gap


def test_nobody_new_is_asked_within_the_gap(step, lidar):
    w = _W()
    greeter._step_back_due(w, 100.0)
    greeter._STEP.update(asked_stay=True, asked_at=103.5)
    lidar["people"] = []
    greeter._step_back_due(w, 120.0)                       # the stay is over
    lidar["people"] = [_Person()]
    greeter._step_back_due(w, 130.0)
    assert greeter._step_back_due(w, 134.0) is None        # somebody new 30 s later: not asked yet
    assert greeter._step_back_due(w, 224.0) is not None


def test_a_face_read_lately_is_not_case_one(step, lidar):
    w = _W()
    greeter._step_back_due(w, 100.0)
    w.read_at = 102.0
    assert greeter._step_back_due(w, 103.5) is None
    assert greeter._step_back_due(w, 105.5) is not None


def test_beside_the_robot_or_further_away_is_not_case_one(step, lidar):
    w = _W()
    lidar["people"] = [_Person(bearing=70.0), _Person(distance=0.9)]
    greeter._step_back_due(w, 100.0)
    assert greeter._step_back_due(w, 104.0) is None


def test_no_lidar_no_case_one(step, lidar, monkeypatch):
    monkeypatch.setattr(lidar_people, "enabled", lambda: False)
    w = _W()
    greeter._step_back_due(w, 100.0)
    assert greeter._step_back_due(w, 104.0) is None


def test_a_lidar_still_gathering_its_background_is_no_opinion(step, lidar, monkeypatch):
    """(after a base move or a restart every person-sized thing is "new": not a person standing close)"""
    monkeypatch.setattr(lidar_people, "background_ready", lambda now=None: False)
    w = _W()
    greeter._step_back_due(w, 100.0)
    assert greeter._step_back_due(w, 104.0) is None


def test_off_never_due(lidar, monkeypatch):
    monkeypatch.setattr(settings, "face_step_back", False)
    greeter.reset_step_back()
    w = _W()
    greeter._step_back_due(w, 100.0)
    assert greeter._step_back_due(w, 104.0) is None


def test_the_ask_rings_and_says_it_with_no_hand(step, lidar, monkeypatch):
    sent = []

    async def announce(text, **kw):
        sent.append((text, kw))
        return True

    rows = []
    monkeypatch.setattr(events, "announce", announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda kind, **f: rows.append((kind, f)))
    monkeypatch.setattr(session_module, "_active", None)
    assert asyncio.run(greeter._ask_step_back(_W(), PERSON)) is True
    text, kw = sent[0]
    assert "ถอยออกมาประมาณหนึ่งก้าว" in text and kw["source"] == "face_step_back" and kw["summon"] is True
    assert not kw.get("arm_greeting")
    assert greeter._after_step_back() is True
    assert rows[-1] == ("face_step_back", {"sent": True, "near_m": 0.5, "deg": 5})


def test_never_into_a_conversation_and_said_once_per_reason(step, lidar, monkeypatch):
    sent, rows = [], []

    async def announce(text, **kw):
        sent.append(text)
        return True

    monkeypatch.setattr(events, "announce", announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda kind, **f: rows.append((kind, f)))
    monkeypatch.setattr(greeter, "_conversation_state", lambda *a, **k: "exchange")
    for _ in range(3):
        assert asyncio.run(greeter._ask_step_back(_W(), PERSON)) is False
    assert sent == [] and [f["why"] for _k, f in rows] == ["talking"]
    assert greeter._STEP["asked_stay"] is False            # asked later in the stay, once she is free


def test_a_call_muted_by_a_tap_is_never_asked(step, lidar, monkeypatch):
    class _Muted:
        profile, _page_muted, _page_muted_why = "condo", True, "mute_tap"

    sent = []

    async def announce(text, **kw):
        sent.append(text)
        return True

    monkeypatch.setattr(events, "announce", announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    monkeypatch.setattr(greeter, "_conversation_state", lambda *a, **k: None)
    monkeypatch.setattr(session_module, "_active", _Muted())
    assert asyncio.run(greeter._ask_step_back(_W(), PERSON)) is False and sent == []


def test_the_ceremony_is_never_asked(step, lidar, monkeypatch):
    sent = []

    async def announce(text, **kw):
        sent.append(text)
        return True

    monkeypatch.setattr(events, "announce", announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(greeter, "_ceremony_on", lambda: True)
    assert asyncio.run(greeter._ask_step_back(_W(), PERSON)) is False and sent == []


def test_the_camera_loop_asks_when_nothing_else_is_greeted(step, lidar, monkeypatch):
    from app import camera, wake

    asked = []

    class _Watcher:
        threshold, cooldown_s, someone_at, read_at = 0.45, 600.0, None, None

        def see(self, frame, now=None):
            return None

    async def ask(watcher, person):
        asked.append(person[0])
        greeter._STEP.update(asked_stay=True, asked_at=time.monotonic())
        return True

    async def ring(reason="server"):
        return 0

    class _Cap:
        def __init__(self):
            self.frames = [object()] * 40

        def read(self):
            return (True, self.frames.pop(0)) if self.frames else (False, None)

        def release(self):
            pass

    monkeypatch.setattr(greeter, "STEP_BACK_AFTER_S", 0.0)
    monkeypatch.setattr(facewatch.Watcher, "from_settings", classmethod(lambda cls: _Watcher()))
    monkeypatch.setattr(camera, "open_camera", lambda *a, **k: _Cap())
    monkeypatch.setattr(wake, "summon", ring)
    monkeypatch.setattr(greeter, "_ask_step_back", ask)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(settings, "face_fps", 200.0)
    monkeypatch.setattr(greeter, "MAX_EMPTY_READS", 2)
    asyncio.run(greeter.run())
    assert asked == [0.5]                                  # once, though every frame saw them close


def test_a_thing_set_down_in_front_is_not_case_one(step, lidar):
    """Review 14 Dec: the lidar's "person" is any cluster in front of its background (a bag, a chair moved there) --
    case one asks only somebody the follower saw walk in and stand."""
    w = _W()
    lidar["things"], lidar["people"] = [_Person()], []
    greeter._step_back_due(w, 100.0)
    assert greeter._step_back_due(w, 104.0) is None


def test_case_twos_ask_blocks_case_one_for_the_gap(step, lidar):
    """Review 14 Dec: case two's person asked again by case one 20 s later was a second "hello, step back"."""
    w = _W()
    greeter._note_step_back("face", None)
    now = time.monotonic()
    greeter._step_back_due(w, now)
    assert greeter._step_back_due(w, now + 20.0) is None


def test_case_two_asks_to_step_back_only_with_somebody_close(step, lidar):
    lidar["things"] = [_Person(distance=0.8)]
    assert "ถอยออกมาหน่อย" in greeter.greeting_for(_unclear())
    lidar["things"] = []                                   # a small face far away: stepping back is the wrong way
    text = greeter.greeting_for(_unclear())
    assert "ถอย" not in text and "หันหน้ามาทางหุ่นตรงๆ" in text


def test_case_two_with_no_lidar_asks_to_step_back(step, monkeypatch):
    monkeypatch.setattr(lidar_people, "enabled", lambda: False)
    assert "ถอยออกมาหน่อย" in greeter.greeting_for(_unclear())


def test_case_two_rings_with_no_hand_and_its_answer_marks_asked_back(step, monkeypatch):
    from app import consent

    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    monkeypatch.setattr(session_module, "_active", None)
    sent = []

    async def announce(text, **kw):
        sent.append(kw)
        return True

    monkeypatch.setattr(events, "announce", announce)
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    s = w.see(FRAME, now=0.5)
    asyncio.run(greeter._greet(s, w))
    assert sent[-1]["arm_greeting"] is False
    assert greeter._STEP["kind"] == "face" and greeter._STEP["asked_stay"] is True
    # their second half rides the hand
    s2 = facewatch.Sighting(kind="stranger", name=None, score=0.3, meta={}, faces_in_frame=1, after_step_back=True)
    asyncio.run(greeter._greet(s2, w))
    assert sent[-1]["arm_greeting"] is True


class _Line:
    """A call: her voice clock, the guest's last words, nothing else going on."""
    profile = "condo"
    _page_muted, _page_muted_why = False, None
    _quick_ask_at, _tool_seen_at = -1e9, -1e9
    _tool_calls_open: dict = {}

    def __init__(self):
        self._last_heard_at = 0.0
        self.voice_until = 0.0

    def _guest_speaking(self):
        return False


def test_her_own_step_back_line_is_no_conversation(step, monkeypatch):
    """Review 14 Dec: the 20 s lapse after her voice read the step-back line as a conversation -- the person who
    stepped back as asked was never greeted (a stranger) or 25-35 s later (a name)."""
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    line = _Line()
    monkeypatch.setattr(greeter, "_her_voice_until", lambda session, now: session.voice_until)
    t = time.monotonic()
    greeter._note_step_back("close", line)
    line.voice_until = t + 3.0
    assert greeter._conversation_state(line, t + 1.0) == "pending"     # her line still playing: wait for it
    assert greeter._conversation_state(line, t + 5.0) is None          # ended: free, not 20 s of "exchange"
    line._last_heard_at = t + 4.0                                      # the guest answered her: a conversation
    assert greeter._conversation_state(line, t + 5.0) == "exchange"


def test_the_step_back_line_on_another_call_or_long_ago_is_no_excuse(step, monkeypatch):
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    monkeypatch.setattr(greeter, "_her_voice_until", lambda session, now: session.voice_until)
    line, other = _Line(), _Line()
    t = time.monotonic()
    greeter._note_step_back("close", other)
    line.voice_until = t + 3.0
    assert greeter._conversation_state(line, t + 5.0) == "exchange"
    greeter._note_step_back("close", line)
    greeter._STEP["follow"] = t - greeter.STEP_BACK_FOLLOW_S - 1
    assert greeter._conversation_state(line, t + 5.0) == "exchange"


class _Provider:
    def __init__(self):
        self._speech_ended_at = None
        self._replied_since_end = True
        self._stall_wait = None


def test_after_the_ask_her_answer_coming_still_waits(step, monkeypatch):
    """Round three: the bypass skips only the lapse. A guest who just spoke (their transcript ~1 s late, 10 % of turns)
    or a tool open for them is her answer coming -- the second half must not go in over it."""
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    monkeypatch.setattr(greeter, "_her_voice_until", lambda session, now: session.voice_until)
    line = _Line()
    line.provider = _Provider()
    t = time.monotonic()
    greeter._note_step_back("close", line)
    line.voice_until = t + 3.0
    line.provider._speech_ended_at, line.provider._replied_since_end = t + 4.5, False   # "oh sorry", no words yet
    assert greeter._conversation_state(line, t + 5.0) == "pending"
    line.provider._speech_ended_at = None
    line._tool_calls_open = {"c1": t + 4.0}
    assert greeter._conversation_state(line, t + 5.0) == "exchange"


def test_any_ask_holds_case_two_for_the_gap(step):
    """Round three: case one's person, read badly 40 s later, was asked a second time by case two."""
    greeter._note_step_back("close", None)
    greeter._STEP["follow"] = time.monotonic() - 40.0      # past the follow window, inside the gap
    assert greeter._asks_back(_unclear()) is False
    greeter._STEP["asked_at"] = time.monotonic() - greeter.STEP_BACK_GAP_S - 1
    assert greeter._asks_back(_unclear()) is True


def test_the_asks_settle_is_stamped_when_her_voice_of_it_ends(step, monkeypatch):
    class _Voice:
        def __init__(self, start, end):
            self.start, self.end = start, end

        def _array_audible_until(self, now):
            return self.end if now >= self.start else 0.0

    stamps = []

    class _Cam:
        def ask_heard(self, ref, at=None):
            stamps.append((ref, at))
            return True

    async def body():
        t = time.monotonic()
        await greeter._ask_heard(_Cam(), 7, _Voice(t + 0.2, t + 0.6), t)
        return t

    t = asyncio.run(body())
    assert len(stamps) == 1 and stamps[0][0] == 7 and stamps[0][1] >= t + 0.6


def test_no_voice_of_the_ask_no_stamp(step, monkeypatch):
    monkeypatch.setattr(greeter, "ASK_HEARD_WAIT_S", 0.5)
    stamps = []

    class _Cam:
        def ask_heard(self, ref, at=None):
            stamps.append(at)

    asyncio.run(greeter._ask_heard(_Cam(), 7, object(), time.monotonic()))
    assert stamps == []


def test_case_two_sent_starts_the_heard_stamp(step, monkeypatch):
    from app import consent

    monkeypatch.setattr(consent, "may_name", lambda name: (True, None))
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    line = _Line()
    monkeypatch.setattr(session_module, "_active", line)
    heard = []
    monkeypatch.setattr(greeter, "_hear_ask", lambda watcher, sighting, session: heard.append(session))

    async def announce(text, **kw):
        return True

    monkeypatch.setattr(events, "announce", announce)
    w = _watcher(confirm_frames=1, cooldown_s=600, threshold=0.50)
    _sees(monkeypatch, _at_score(0.46))
    w.see(FRAME, now=0)
    asyncio.run(greeter._greet(w.see(FRAME, now=0.5), w))
    assert heard == [line]


def test_a_second_half_dropped_into_a_conversation_reads_greeted(step, monkeypatch):
    """(she did say hello and ask: "ไม่ได้ทัก" would have them greeted again later)"""
    monkeypatch.setattr(settings, "face_greet_owed", True)
    monkeypatch.setattr(session_module, "_active", _Line())
    w = _asked_back(monkeypatch)
    w.see(FRAME, now=15)
    s = w.see(FRAME, now=15.5)
    assert s.after_step_back is True
    greeter._stranger_greeting(w, s, "pending")
    greeter._owe(w, s)                                     # the loop's "exchange" road
    assert w._strangers[0]["greeting"] == "sent"


def test_with_speaker_labels_the_name_after_an_ask_goes_the_label_way(step, monkeypatch):
    from app import focus

    monkeypatch.setattr(focus, "labels_deliverable", lambda: True)
    s = facewatch.Sighting(kind="known", name="ต้า", score=0.6, meta={}, faces_in_frame=1, after_step_back=True)
    assert "[ผู้พูด: คุณต้า]" in greeter.greeting_for(s)


def test_her_step_back_line_is_no_conversation_with_the_lapse_off_too(step, monkeypatch):
    """(FACE_GREET_LAPSE_S=0 reads any line that heard something as a conversation: her own ask is not one)"""
    monkeypatch.setattr(settings, "face_greet_lapse_s", 0.0)
    monkeypatch.setattr(greeter, "_her_voice_until", lambda session, now: session.voice_until)
    line = _Line()
    t = time.monotonic()
    greeter._note_step_back("close", line)
    line.voice_until = t + 3.0
    assert greeter._conversation_state(line, t + 5.0) is None


def test_a_tapped_mute_still_wins_over_the_step_back_line(step, monkeypatch):
    monkeypatch.setattr(settings, "face_greet_lapse_s", 20.0)
    monkeypatch.setattr(greeter, "_her_voice_until", lambda session, now: 0.0)
    line = _Line()
    line._page_muted, line._page_muted_why = True, "mute_tap"
    greeter._note_step_back("close", line)
    assert greeter._conversation_state(line) == "exchange"


def test_the_wave_obeys_the_greeting_gesture_switch(arm, monkeypatch):
    monkeypatch.setattr(settings, "robot_greeting_gesture_enabled", False)
    face = Face()
    caps(face, WAVE_CAPS)
    assert speech_gestures.queue_greeting_wave(face) is False


def test_no_beat_over_the_fallback_handshake(arm, monkeypatch):
    monkeypatch.setattr(settings, "speech_gestures", True)
    monkeypatch.setattr(settings, "speech_gesture_min_left_s", 0.5)
    monkeypatch.setattr(settings, "speech_gesture_gap_s", 0.1)
    monkeypatch.setattr(speech_gestures, "WAVE_HOLD_S", 0.6)

    async def body():
        face = Face()
        caps(face, {"handshake": "verified", "raise_right_arm": "operator_mapped",
                    "raise_left_arm": "operator_mapped"})
        face.speaks_for(3.0)
        speech_gestures.queue_greeting_wave(face)
        speech_gestures.on_audio(face)
        await asyncio.sleep(0.4)
        mid = face.ws.commands()
        await asyncio.sleep(0.6)
        return face, mid, face.ws.commands()

    face, mid, late = asyncio.run(body())
    assert arm["shakes"] == [face] and mid == []           # the handshake's hold: no beat on top of it
    assert late[:1] == ["raise_right_arm"]


def test_the_lidar_follows_walk_ups_for_the_step_back_too(monkeypatch):
    """(lidar_people.Follower was updated only while the walk-up was armed: `standing` was always empty for case one)"""
    from app import robot_chassis

    updates = []
    monkeypatch.setattr(lidar_people, "_walking", lambda: False)
    monkeypatch.setattr(lidar_people, "want_far", lambda: False)
    monkeypatch.setattr(lidar_people.STATE["follow"], "update", lambda found, now: updates.append(now))

    async def laserscan(max_points=0):
        return {"points": [], "pose": None}

    monkeypatch.setattr(robot_chassis, "laserscan", laserscan)
    monkeypatch.setattr(settings, "face_step_back", False)
    asyncio.run(lidar_people.poll_once(now=10.0))
    assert updates == []
    monkeypatch.setattr(settings, "face_step_back", True)
    asyncio.run(lidar_people.poll_once(now=11.0))
    assert updates == [11.0]


def test_link_state_is_clean_for_the_next_test():
    link.reset_state()
