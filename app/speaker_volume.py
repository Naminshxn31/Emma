"""The robot's speaker volume by a guest's words (owner 22 Dec 2026: "ปรับแก้ให้มันสามารถควบคุมเสียง ...").

Robot 22 Dec 14:46: a guest said "громкость маленькая" (the volume is low). Emma answered that she would speak
louder -- she cannot: her voice has no knob, the robot's media volume has (6 of 15 that day), and nothing on the
server could reach it.

The rule of `show_unit(room)`: the model picks a STEP (louder / quieter / loudest), never a level. The level is the
app's (VolumeRules.java: a step is ~15% of the range, never under a fifth of it, never over the top), and the page
puts back the level its call started with when the call ends (one guest's "louder" is not the next one's). The
words must be the guest's own (`heard`), like every tool that touches the robot. Only the robot face's own call of
the sales app (app/tools/registry.py), and only an APK whose body caps say `volume` answers -- an older one is told
so, never asked.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import re

logger = logging.getLogger("condo_voice.speaker_volume")

#: The model's word -> the app's step (EmmaFace: emma-face:volume:<step>).
STEPS = {"louder": "up", "quieter": "down", "loudest": "max"}

#: Asking for it louder. Not a bare ดัง ("เสียงดังไป" is too loud) nor a bare เบา ("เบาลง" is quieter):
#: the complaint is "เบาไป", the request "ดังขึ้น". **เสียงดัง is ONE word to the tokenizer** (review 22 Dec:
#: "พูดเสียงดังหน่อย" = พูด|เสียงดัง|หน่อย never held ดัง|หน่อย, so every เสียงดัง phrasing was "not heard") --
#: its phrases are listed whole, both ways. Chinese is matched as text (no spaces), so never a bare 太小/大一点
#: ("房间太小" is a small room).
LOUDER_WORDS = ("ดังขึ้น", "ดังๆ", "ดัง ๆ", "ดังกว่านี้", "ดังหน่อย", "ดังอีก", "พูดดัง", "เพิ่มเสียง", "เร่งเสียง",
                "เสียงดังขึ้น", "เสียงดังหน่อย", "เสียงดังๆ", "เสียงดังกว่านี้", "เสียงดังอีก",
                "ไม่ได้ยิน", "ไม่ค่อยได้ยิน", "ได้ยินไม่ชัด", "เบาไป", "เบาจัง", "เบามาก", "เบาเกินไป",
                "louder", "speak up", "turn it up", "turn up", "volume up", "can't hear", "cant hear",
                "cannot hear", "can not hear", "too quiet", "too soft", "too low",
                "громче", "погромче", "не слышно", "плохо слышно", "слишком тихо")
LOUDER_CJK = ("大声", "大点声", "大声一点", "声音大一点", "音量大一点", "声音太小", "音量太小", "太小声",
              "听不见", "听不清", "调大")
QUIETER_WORDS = ("เบาลง", "เบาหน่อย", "เบาๆ", "เบา ๆ", "ลดเสียง", "เบาเสียง", "หรี่เสียง", "ดังไป", "ดังเกินไป",
                 "ดังมากไป", "เสียงดังไป", "เสียงดังเกิน", "เสียงดังเกินไป", "เสียงดังมาก", "เสียงดังจัง", "หนวกหู",
                 "quieter", "softer", "turn it down", "turn down", "volume down", "too loud", "lower the volume",
                 "тише", "потише", "слишком громко")
QUIETER_CJK = ("小声", "小点声", "小声一点", "声音小一点", "音量小一点", "太吵", "太大声", "声音太大", "音量太大", "调小")
#: The volume named with no direction: the model's direction stands unless the words say the other one
#: ("громкость маленькая" = the volume + a word we do not list -> the model's louder). Bare тихо / громко /
#: เสียงดัง / เสียงเบา say which way only with what is around them ("Говори громко" asks for MORE; "เสียงเบา
#: หน่อย" asks for LESS), so they are the volume, not a direction. Not ลำโพง / speaker / звук / 声音: "ห้องนี้มี
#: ลำโพงไหม" is a question about a room, and a word that names nothing to change cannot carry a step.
VOLUME_WORDS = ("ระดับเสียง", "ปรับเสียง", "เปิดเสียง", "เสียงดัง", "เสียงเบา", "volume", "громкость", "тихо", "тихий",
                "громко", "громкий")
VOLUME_CJK = ("音量",)
#: All the way up. The strong words are a louder request by themselves; the weak ones ("max", "เต็มที่") only
#: take a request that already says louder (or names the volume) to the top -- review: "max" anywhere in a
#: sentence handed the speaker's top to a guest who asked for nothing.
LOUDEST_WORDS = ("ดังสุด", "ดังที่สุด", "เสียงดังสุด", "เสียงดังที่สุด", "loudest", "full volume", "на максимум")
LOUDEST_CJK = ("最大声", "音量最大", "开到最大")
TOP_WORDS = ("เต็มที่", "max", "maximum", "максимум", "максимально")
TOP_CJK = ("最大",)
#: A request taken back or refused moves nothing.
NOT_WORDS = ("อย่า", "ไม่ต้อง", "ไม่เอา", "ไม่ต้องการ", "don't", "dont", "do not", "no need",
             "не надо", "не нужно", "не надо громче")
NOT_CJK = ("不要", "别", "不用")

#: How long the page has to answer: it asks the app with one prompt and answers at once.
ACK_TIMEOUT_S = 3.0

_seq = itertools.count(1)
#: (id(session), seq) -> the future the tool waits on.
_PENDING: dict[tuple[int, int], asyncio.Future] = {}


def offered(session) -> bool:
    """This call's robot face is an APK that answers emma-face:volume:* (its body caps say so)."""
    from app import robot_face_link

    return (session is not None and robot_face_link.is_robot_face(session)
            and (robot_face_link.caps(session, "body") or {}).get("volume") is True)


def _says(text: str, words, cjk) -> bool:
    from app import heard

    return heard.has_words(text, words) or any(w in text for w in cjk)


def heard_step(text: str | None, action: str) -> str | None:
    """The step these words allow for the model's `action`, or None. "loudest" without a word for the top is one
    step up (a guest who said "louder" is not handed the speaker's top)."""
    if not text or action not in STEPS:
        return None
    low = text.lower()
    if _says(low, NOT_WORDS, NOT_CJK):
        return None
    top = _says(low, LOUDEST_WORDS, LOUDEST_CJK)
    louder = _says(low, LOUDER_WORDS, LOUDER_CJK) or top
    quieter = _says(low, QUIETER_WORDS, QUIETER_CJK)
    named = _says(low, VOLUME_WORDS, VOLUME_CJK)
    if action == "quieter":
        return "down" if (quieter or named) and not louder else None
    if quieter or not (louder or named):
        return None
    if action == "loudest" and (top or _says(low, TOP_WORDS, TOP_CJK)):
        return "max"
    return "up"


def heard_ok(action: str) -> str | None:
    """The guest's own fresh words (a sound after them with no words of its own does not void them -- the rule of
    the lights and the gestures) ask for it: the step, and the caption is spent. None = not heard."""
    from app import heard

    caption = heard.caption_for(wordless_after_ok=True)
    if caption is None:
        return None
    step = heard_step(caption.text, action)
    if step is None or not heard.consume(None, caption):
        return None
    return step


async def change(session, step: str) -> dict:
    """One step on this call's robot face; the page's answer {ok, level, max, before, reason}, or
    {"ok": False, "reason": "no_answer"} when none came. Never raises."""
    if step not in STEPS.values():
        return {"ok": False, "reason": "bad_request"}
    ws = getattr(session, "ws", None)
    if ws is None:
        return {"ok": False, "reason": "no_call"}
    seq = next(_seq)
    key = (id(session), seq)
    future = asyncio.get_running_loop().create_future()
    _PENDING[key] = future
    try:
        await ws.send_text(_frame(seq, step))
        return await asyncio.wait_for(future, timeout=ACK_TIMEOUT_S)
    except asyncio.TimeoutError:
        return {"ok": False, "reason": "no_answer"}
    except Exception:  # noqa: BLE001 -- the volume never ends a conversation
        logger.exception("speaker volume: %s", step)
        return {"ok": False, "reason": "no_answer"}
    finally:
        _PENDING.pop(key, None)


def _frame(seq: int, step: str) -> str:
    import json

    return json.dumps({"type": "speaker_volume", "seq": seq, "step": step})


_CODE = re.compile(r"^[a-z_]{1,32}$")


def receive(session, event: dict) -> None:
    """`speaker_volume_ack` from this call's robot face: whitelisted, matched to the waiting step by seq."""
    seq = event.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        return
    future = _PENDING.get((id(session), seq))
    if future is None or future.done():
        return
    out: dict = {"ok": event.get("ok") is True}
    for key in ("level", "max", "before"):
        value = event.get(key)
        out[key] = value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 else None
    reason = event.get("reason")
    out["reason"] = reason if isinstance(reason, str) and _CODE.match(reason) else None
    if out["ok"] and (out["level"] is None or out["max"] is None):
        out.update(ok=False, reason="bad_request")
    future.set_result(out)
