"""A guest's spoken greeting answered with the hand too, on the Emma Event app (EVENT_GREET_BACK).

Owner 30 Nov 2026, on the after-ceremony walk among the guests: "อย่าลืมจับมือทักทายทุกครั้งที่เจอคนนะ หรือมีคนพูดด้วย
เวลาทักทายพวกนี้". The camera's greeting already brings the handshake (ROBOT_GREETING_GESTURE_ENABLED, owner 10 Oct
"เอาท่าจับมือท่า 6 ทักทายทุกคนที่หุ่นเห็นหน้า"); a guest who greets HER first -- "สวัสดีค่ะ", "Hello Emma" -- got words
only: the voice handshake (move_body / request_handshake) needs "จับมือ"/"shake hands" in what was heard, by design.

Here: the first words of an utterance, as the transcript gives them, being a greeting -> `robot_arm.greet` (the camera
greeting's own hand: every gate of it -- not while the wheels turn, not in the box, disarmed, the app's cooldown and
per-minute cap). At most one hand per SHAKE_GAP_S whoever asked for it (a camera greeting's hand counts), one per
utterance, never during the ceremony. The Event app's own robot-face call only; off = nothing, as before.

What it cannot know: who said it. A "hello" from somebody beside the person in front still holds the hand out in front.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

from app.config import settings

logger = logging.getLogger(__name__)

#: One hand in this long, whoever asked for it (the camera greeting's included): somebody who says "hello" to the
#: robot that just shook their hand is not met with a second.
SHAKE_GAP_S = 20.0
#: The greeting must be the utterance's opening words (after "Emma", if said): "สวัสดี" deep in a sentence is talk.
OPENING_CHARS = 30

_NAME = r"(?:emma|เอ็มม่า|เอ็มมา|เอมม่า|艾玛)"
_LATIN = re.compile(r"^\W*(?:" + _NAME + r"\W+)?(?:hello|hi|hey|hiya|hola|hallo|bonjour|ciao|"
                    r"good\s+(?:morning|afternoon|evening)|guten\s+tag|buenos\s+d[ií]as)\b", re.I)
#: Scripts without spaces: a greeting is the opening (Thai is never matched inside a word: "สวัสดิการ" is not
#: "สวัสดี" -- different vowel -- and only the opening is looked at).
_OPENINGS = ("สวัสดี", "หวัดดี", "你好", "您好", "こんにちは", "안녕하세요", "안녕", "здравствуйте", "привет")

_buf: dict = {}
_done: set = set()
_last = [0.0]


def offered(session) -> bool:
    if not settings.event_greet_back or not settings.robot_greeting_gesture_enabled:
        return False
    if getattr(session, "profile", None) != "event":
        return False
    from app import robot_face_link

    return bool(robot_face_link.is_robot_face(session))


def is_greeting(text: str) -> bool:
    t = (text or "").strip()[:OPENING_CHARS]
    if not t:
        return False
    if _LATIN.search(t):
        return True
    low = t.lower()
    low = re.sub(r"^\W*" + _NAME + r"\W*", "", low)
    return low.startswith(_OPENINGS)


def heard(session, text: str, utterance_id: str | None) -> bool:
    """A transcript piece of the guest. True = a hand was asked for (the task started)."""
    if not offered(session):
        return False
    key = (id(session), utterance_id)
    if key in _done:
        return False
    buf = (_buf.get(key, "") + (text or ""))[:OPENING_CHARS * 2]
    _buf[key] = buf
    while len(_buf) > 64:
        _buf.pop(next(iter(_buf)))
    if not is_greeting(buf):
        return False
    _done.add(key)
    while len(_done) > 64:
        _done.pop()
    from app import event_host

    if event_host.ceremony_now():
        return False
    now = time.monotonic()
    from app import robot_arm

    last = max(_last[0], float(getattr(robot_arm, "LAST_GREET", [0.0])[0]))
    if now - last < SHAKE_GAP_S:
        return False
    _last[0] = now
    asyncio.get_running_loop().create_task(_shake(session))
    return True


async def _shake(session) -> None:
    from app import robot_arm, turnlog

    try:
        ok = await robot_arm.greet(session=session)
    except Exception:                                   # noqa: BLE001 -- a hand is never worth the call
        logger.exception("greet back failed")
        ok = False
    turnlog.record("greet_back", asked=bool(ok))


def reset() -> None:
    _buf.clear()
    _done.clear()
    _last[0] = 0.0
