"""Emma moves her arms while she talks: right, then left, then right...

Owner, 15 Oct: "เวลาพูดให้หุ่นทำท่าเหมือนอธิบาย ยกมือซ้าย/ขวา" → "ให้ขยับซ้ายขวา
สลับกันตอนคุย". The vendor's own speaking gesture (group 21) and its navigation
one (22) move only the head (owner, watching them 14 Oct), so the poses are
ours: `raise_right_arm` / `raise_left_arm` recorded in the app's pose studio
from the 15 Oct channel sweep (docs/robot-arm-command-map-2026-09-16.md).

What this module decides, and nothing else: WHEN to ask for a gesture and
WHICH side. The server still holds no pulse and no channel (the robot_body
rule): it names an id over the same `robot_face_link` request move_body uses,
and the app's gates still decide -- its "สั่งท่าทางด้วยเสียง" switch, the stop
latch, walking, busy, its cooldown and its 6-per-minute cap, the voice-channel
allow-list and the 1300-1700 clamps. An id the robot has no pose for
(`needs_mapping`) is never sent.

Why not through move_body and its heard guard: the guard proves a GUEST asked
for a motion (a misheard "ยกเลิก" must not lift an arm). Nobody asks for these;
the server times them to her own voice, from a vocabulary of two recorded
poses. The server's keys (`robot_body._server_gate`) and the /arm desk's
disarm (`robot_arm.armed`) still apply.

Timing: one gesture only while at least SPEECH_GESTURE_MIN_LEFT_S of her voice
is still to play (`session._play_until`, the robot face's only playback clock),
so a short reply gets none, and at most one start every SPEECH_GESTURE_GAP_S.
A barge-in stops further gestures; the one in the air finishes and rests on
its own -- a stop would latch the arm for 60 s (BodyGestures.STOP_LATCH_MS).

Two app builds (owner 15 Oct, after the first: "ท่ายังช้าแล้วดูไม่เป็นธรรมชาติ"):
the first plays every pose as a voice gesture -- group 99 after each, then a
3 s cooldown, so ~11 s apart. A build whose body_caps says `"speech": true`
takes `style: "speech"`: no rest between beats (one rest after the last),
no cooldown, its own cap -- paced by the BEAT knobs instead.

Off by default (SPEECH_GESTURES): the sales room PC and the desk page never
reach any of this.
"""
from __future__ import annotations

import asyncio
import logging
import time

from app.config import settings

logger = logging.getLogger("condo_voice.speech_gestures")

#: The order the sides alternate in. Robot's own right first: the
#: "raise_right_arm" id is the robot's right arm (ซ้าย/ขวาคือของตัวหุ่นเอง).
SIDES = ("raise_right_arm", "raise_left_arm")

#: App refusals that mean "the arm is still finishing / resting" (its 3 s
#: cooldown after a gesture's end, or a gesture still playing): ask again
#: after RETRY_AFTER_S instead of a whole SPEECH_GESTURE_GAP_S.
RETRY_SOON = ("cooldown", "busy")
RETRY_AFTER_S = 1.5

#: The latest gesture this module asked for and the robot accepted, for
#: `owns()` (focus must not read her own explaining hand as "the robot is
#: moving, listen to everybody").
LAST: dict = {"action": None, "at": None}


def reset_state() -> None:
    LAST.update(action=None, at=None)


#: A `started` this soon around our accepted request is ours; a guest's
#: "ยกแขนขวา" for the same id much later is not.
OWN_WINDOW_S = (-1.0, 10.0)


def owns(action: str | None, started_at: float | None) -> bool:
    """The body_status `started` (robot_body.STATE) is one of ours: same id,
    reported around the moment we asked. Never raises."""
    try:
        at = LAST.get("at")
        if action is None or action != LAST.get("action"):
            return False
        if not isinstance(at, (int, float)) or not isinstance(started_at, (int, float)):
            return False
        return OWN_WINDOW_S[0] <= started_at - at <= OWN_WINDOW_S[1]
    except Exception:
        return False


#: FACE_GREETING_WAVE (owner 14 Dec: "อยากให้มันทักก่อน แล้วยกมือทักทาย"): the camera's greeting is said first and her
#: hand rises once her voice of it has started -- the vendor's "ยกแขนทักทาย" (group 3), our id `greet_arm`.
WAVE_ACTION = "greet_arm"
#: No voice of the greeting this long after its text was accepted = no wave (a gesture never goes without her
#: voice: robot_arm.greet's rule, events.announce). Her first chunk comes 1-2 s after the text on the robot.
WAVE_VOICE_WAIT_S = 8.0
#: How long the wave holds the arm when the robot gives no `est_ms`: no speech beat is asked before it ends.
WAVE_HOLD_S = 4.0
#: The robot refused greet_arm for a reason that says it has no such gesture right now, not that the arm is busy:
#: the handshake the greeting rode before goes instead (robot_arm.greet's own gates decide it).
WAVE_FALLBACK = ("server_disabled", "no_caps", "not_playable", "disabled", "needs_mapping", "bad_request")


class _State:
    __slots__ = ("task", "side", "last", "silent_reason", "wave_queued", "wave_voice")

    def __init__(self) -> None:
        self.task: asyncio.Task | None = None
        self.side = 0
        self.last = float("-inf")
        self.silent_reason: str | None = None
        #: FACE_GREETING_WAVE: when a camera greeting's text was accepted (monotonic), and when its voice began.
        self.wave_queued: float | None = None
        self.wave_voice: float | None = None


def _state(session) -> _State:
    st = getattr(session, "_speech_gestures", None)
    if st is None:
        st = _State()
        try:
            session._speech_gestures = st
        except Exception:
            pass
    return st


def _record(**fields) -> None:
    try:
        from app import turnlog

        turnlog.record("speech_gesture", **fields)
    except Exception:
        logger.debug("turnlog failed", exc_info=True)


def _left_s(session) -> float:
    """How long she still speaks. A recorded line (the whole ceremony is recorded lines) is pushed only RECORDED_LEAD_S
    ahead of her voice, so the playback clock never read more than ~2 s left and no gesture ever passed MIN_LEFT --
    rehearsal 25 Nov 01:14, s10_l05 18.7 s standing, not one arm (owner: "การ์ดสองตอนคุยต้องขยับมือด้วยนะ"). The
    line's own length from its first word says the rest."""
    now = time.monotonic()
    left = float(getattr(session, "_play_until", 0.0) or 0.0) - now
    try:
        rec = getattr(getattr(session, "provider", None), "_recorded", None)
        if isinstance(rec, dict) and rec.get("pushing") and not rec.get("cut"):
            first = (rec.get("report") or {}).get("first_at")
            if isinstance(first, (int, float)):
                left = max(left, float(first) + float(rec.get("seconds") or 0.0) - now)
    except Exception:  # noqa: BLE001 -- the playback clock alone, as before
        pass
    return left


def _why_not(session, action: str) -> str | None:
    """Server-side reasons not to even ask. None = ask the robot."""
    from app import robot_arm, robot_body

    if not robot_body._server_gate(action):
        return "server_disabled"
    try:
        from app import event_pageant

        if event_pageant.claims_arm():
            # the debut's pageant has the arm, or is about to: a beat held out when it takes the arm
            # would stay out under it until group 99 (review 9 Nov)
            return "pageant"
    except Exception:  # noqa: BLE001
        pass
    try:
        from app import event_tour

        if event_tour.holds_arm():
            # card 1's tour (owner 23 Nov): its handshakes have the arm between its walks, each waited out to
            # the app's own `done` -- a beat in between is refused busy there, or holds the arm out over the
            # next walk's rest
            return "tour"
    except Exception:  # noqa: BLE001
        pass
    try:
        from app import event_host

        if event_host.meet_holds_arm():
            # card 3's invitation (its line WITH its left arm) or the globe's reveal (right hand + line): rehearsal
            # 28 Nov 01:27:12 a beat 0.8 s into the invitation's line took the arm, the invitation's own arm was
            # refused busy until the line ended and went up again in silence (owner: "พูดไปประโยคหนึ่ง อีกประโยคเงียบ")
            return "meet"
    except Exception:  # noqa: BLE001
        pass
    try:
        from app import ceremony_hand_lines

        if ceremony_hand_lines.holds_arm():
            # a staff box of the debut by hand (its wave, its handshake after her first word): rehearsal 1 Dec 07:32,
            # the box's own line started a beat and all three boxes' handshakes were refused (owner: "ตอนกดการ์ดทักแขก
            # ไม่ยกมือขึ้นมาจับ")
            return "hand_line"
    except Exception:  # noqa: BLE001
        pass
    try:
        from app import event_box

        if event_box.holds(session):
            # in the box (owner 23 Nov: "เดินออกมาก่อน จึงค่อยยกมือ"): a beat of a line said in the box -- the recorded
            # one too, ~0.8 s into it -- would swing an arm into its wall (review 23 Nov)
            return "in_box"
    except Exception:  # noqa: BLE001 -- not knowing: keep the arm down
        return "in_box"
    if not robot_arm.armed():
        return "latched"
    avail = robot_body.available(session)
    if avail is None:
        return "no_caps"
    if action not in avail:
        return "not_playable"
    return None


def queue_greeting_wave(session) -> bool:
    """events.announce accepted a camera greeting's text (FACE_GREETING_WAVE): her hand goes up once her voice of it
    has started (`on_audio` -> `_run` -> `_wave`). False = not here (not the robot face): the caller sends the
    handshake as before. Never raises."""
    try:
        from app import robot_face_link

        if (not settings.face_greeting_wave or not settings.robot_greeting_gesture_enabled
                or not robot_face_link.is_robot_face(session)):
            # (ROBOT_GREETING_GESTURE_ENABLED off: no gesture rides a greeting -- robot_arm.greet says the same)
            return False
        st = _state(session)
        st.wave_queued, st.wave_voice = time.monotonic(), None
        return True
    except Exception:  # noqa: BLE001 -- the handshake path, as before
        logger.debug("greeting wave not queued", exc_info=True)
        return False


def _drop_wave(st: _State, why: str) -> None:
    if st.wave_queued is not None:
        st.wave_queued = st.wave_voice = None
        _record(action=WAVE_ACTION, sent=False, reason=why, wave=True)


def on_audio(session) -> None:
    """A chunk of her reply went to the page. Cheap: starts the pacing task
    for this reply if none runs -- or, the first chunk of a camera greeting
    with a wave queued, a fresh one that starts with the wave."""
    try:
        st = getattr(session, "_speech_gestures", None)
        waving = st is not None and st.wave_queued is not None
        if not settings.speech_gestures and not waving:
            return
        from app import robot_face_link

        if not robot_face_link.is_robot_face(session):
            return
        st = _state(session)
        if st.wave_queued is not None and st.wave_voice is None:
            now = time.monotonic()
            if now - st.wave_queued > WAVE_VOICE_WAIT_S:
                _drop_wave(st, "no_voice")
            else:
                # the greeting's first chunk: its wave is timed from here, whatever task ran for an older reply
                st.wave_voice = now
                if st.task is not None and not st.task.done():
                    st.task.cancel()
                st.task = asyncio.get_running_loop().create_task(_run(session, st))
                return
        if not settings.speech_gestures:
            return
        if st.task is not None and not st.task.done():
            return
        st.task = asyncio.get_running_loop().create_task(_run(session, st))
    except Exception:
        logger.debug("speech gesture start failed", exc_info=True)


def on_interrupted(session) -> None:
    """Barge-in: no further gestures for that reply -- and no wave for a greeting cut before its hand went up."""
    st = getattr(session, "_speech_gestures", None)
    if st is not None:
        _drop_wave(st, "interrupted")
        if st.task is not None and not st.task.done():
            st.task.cancel()


on_closed = on_interrupted


def _beats(session) -> bool:
    """The robot plays `style: "speech"` (body_caps from this call)."""
    from app import robot_face_link

    caps = robot_face_link.caps(session, "body") or {}
    return caps.get("speech") is True


async def _wave(session, st: _State) -> None:
    """The camera greeting's hand (FACE_GREETING_WAVE), once, SPEECH_GESTURE_FIRST_S into its voice: `greet_arm`
    through the same face link and gates as a speech beat (`_why_not`: the server keys, the /arm latch, the event's
    arm owners, the box, the robot's own caps), else the handshake (`WAVE_FALLBACK`). Never raises."""
    from app import robot_arm, robot_face_link

    st.wave_queued = st.wave_voice = None
    why = _why_not(session, WAVE_ACTION)
    accepted, reason, est_ms = False, why, None
    try:
        if why is None:
            ack = await robot_face_link.request(session, "body", {"action": WAVE_ACTION},
                                                settings.robot_body_ack_timeout_s)
            accepted = ack.get("accepted") is True
            reason = None if accepted else ack.get("reason")
            est_ms = ack.get("est_ms")
        if accepted:
            LAST.update(action=WAVE_ACTION, at=time.time())
            robot_arm.LAST_GREET[0] = time.monotonic()      # app/greet_back.py: one hand per greeting
            hold = (float(est_ms) / 1000.0 if isinstance(est_ms, (int, float)) and est_ms > 0 else WAVE_HOLD_S)
            # no speech beat until the wave is down (it would be refused busy, then retried onto the wave's rest)
            st.last = time.monotonic() + hold
            _record(action=WAVE_ACTION, sent=True, accepted=True, reason=None, wave=True)
            return
        fallback = False
        if reason in WAVE_FALLBACK:
            fallback = await robot_arm.greet(session=session)
            if fallback:
                st.last = time.monotonic() + WAVE_HOLD_S      # (the handshake holds the arm too: no beat over it)
        _record(action=WAVE_ACTION, sent=why is None, accepted=False, reason=reason, wave=True,
                fallback="handshake" if fallback else None)
    except Exception:  # noqa: BLE001 -- a hand is never worth the call
        logger.exception("greeting wave failed")


async def _run(session, st: _State) -> None:
    from app import robot_face_link

    await asyncio.sleep(max(0.0, settings.speech_gesture_first_s))
    if st.wave_voice is not None:
        await _wave(session, st)
        if not settings.speech_gestures:
            return
    while True:
        beats = _beats(session)
        gap = settings.speech_gesture_beat_gap_s if beats else settings.speech_gesture_gap_s
        min_left = (settings.speech_gesture_beat_min_left_s if beats
                    else settings.speech_gesture_min_left_s)
        if _left_s(session) < min_left:
            return
        wait = st.last + gap - time.monotonic()
        if wait > 0:
            await asyncio.sleep(min(wait, 0.5))
            continue
        action = SIDES[st.side % len(SIDES)]
        why = _why_not(session, action)
        if why is not None:
            # Once per reason, not per reply: a switch that is off would
            # otherwise write a row for every answer of the day.
            if why != st.silent_reason:
                _record(action=action, sent=False, reason=why)
                st.silent_reason = why
            return
        st.silent_reason = None
        left = round(_left_s(session), 1)
        st.last = time.monotonic()
        payload = {"action": action, "style": "speech"} if beats else {"action": action}
        ack = await robot_face_link.request(session, "body", payload,
                                            settings.robot_body_ack_timeout_s)
        accepted = ack.get("accepted") is True
        reason = None if accepted else ack.get("reason")
        if accepted:
            LAST.update(action=action, at=time.time())
            st.side += 1
        elif reason in RETRY_SOON:
            # Robot 15 Oct: the answer's first gesture came 3 s after the
            # greeting's ended -- "cooldown" -- and the full gap then cost
            # ten seconds of the answer. The arm is free again in moments.
            st.last = time.monotonic() - gap + min(gap, RETRY_AFTER_S)
        _record(action=action, sent=True, accepted=accepted, reason=reason, left_s=left,
                beats=beats)
