"""`speaker_volume` -- the robot's speaker louder or quieter, by a guest's words (owner 22 Dec 2026; the rules are in
app/speaker_volume.py). Group `volume`: opt-in (`_OPT_IN`), visible only on the robot face's own call of the sales
app (`registry.allowed`). Never in MULTI_SESSION_SAFE.

The model picks a step -- never a level."""
from __future__ import annotations

import asyncio

from app.tools.registry import tool

DESCRIPTION = (
    "ปรับความดังของลำโพงตัวหุ่นจริง: เรียกทันทีเมื่อคนตรงหน้าบอกว่าเสียงเบา ไม่ได้ยิน ขอให้ดังขึ้น "
    "('เสียงเบาไป' 'ดังขึ้นหน่อย' 'louder please' 'I can't hear you' 'громче') → louder · "
    "บอกว่าดังไปหรือขอให้เบาลง → quieter · ขอดังสุด → loudest · "
    "พูดดังขึ้นเองไม่ได้ ห้ามสัญญาว่าจะพูดดังขึ้นแทนการเรียกเครื่องมือนี้ · ผลไม่สำเร็จห้ามเรียกซ้ำเอง"
)
PARAMETERS = {
    "type": "object",
    "properties": {"action": {"type": "string", "enum": ["louder", "quieter", "loudest"]}},
    "required": ["action"],
}

#: what she may say about each outcome (the hardware read back, never the request)
_DONE = {"up": "ปรับลำโพงให้ดังขึ้นแล้ว", "down": "ปรับลำโพงให้เบาลงแล้ว", "max": "ปรับลำโพงให้ดังสุดแล้ว"}
_AT_END = {"up": "ลำโพงดังสุดแล้ว ปรับเพิ่มไม่ได้อีก บอกสั้นๆ ตามนั้น แล้วชวนให้เข้ามาใกล้อีกนิด",
           "max": "ลำโพงดังสุดแล้ว ปรับเพิ่มไม่ได้อีก บอกสั้นๆ ตามนั้น แล้วชวนให้เข้ามาใกล้อีกนิด",
           "down": "ลำโพงเบาสุดเท่าที่ตั้งไว้แล้ว บอกสั้นๆ ตามนั้น"}
_CANNOT = ("ปรับเสียงลำโพงจากตรงนี้ยังไม่ได้ บอกตรงๆ สั้นๆ ว่าให้พนักงานช่วยปรับ "
           "ห้ามบอกว่าปรับแล้ว และห้ามสัญญาว่าจะพูดดังขึ้นเอง")


@tool(name="speaker_volume", description=DESCRIPTION, parameters=PARAMETERS, tags=["robot", "volume"],
      exclusive=True)
async def speaker_volume(action: str) -> dict:
    from app import heard, speaker_volume as volume, turnlog
    from app.tools import registry

    action = (action or "").strip().lower()
    if action not in volume.STEPS:
        return {"ok": False, "error": "unknown action", "known": list(volume.STEPS)}
    face = registry.robot_face_session.get()
    if not volume.offered(face):
        turnlog.record("speaker_volume", action=action, state="unsupported")
        return {"ok": False, "action": action, "hardware": "unsupported", "instruction": _CANNOT}
    step = volume.heard_ok(action)
    if step is None:
        # a sound after the words: wait (<= 2 s) for it to end and for its words to land, then read again
        wait = heard.wordless_wait()
        if wait > 0:
            await asyncio.sleep(wait)
            step = volume.heard_ok(action)
    if step is None:
        turnlog.record("speaker_volume", action=action, state="not_heard")
        return {"ok": False, "action": action, "reason": "not_heard",
                "instruction": "ยังไม่ได้ยินคนตรงหน้าขอปรับเสียงเอง ถามสั้นๆ หนึ่งประโยคตามภาษาของบทสนทนาว่า"
                               "อยากให้เสียงดังขึ้นหรือเบาลง แล้วรอคำตอบ ห้ามบอกว่าปรับแล้ว"}
    got = await volume.change(face, step)
    turnlog.record("speaker_volume", action=action, step=step, state="done" if got.get("ok") else "failed",
                   before=got.get("before"), level=got.get("level"), max=got.get("max"), reason=got.get("reason"))
    if not got.get("ok"):
        return {"ok": False, "action": action, "hardware": "failed", "reason": got.get("reason"),
                "instruction": _CANNOT}
    if got.get("level") == got.get("before"):
        return {"ok": True, "action": action, "hardware": "ok", "level": got["level"], "max": got["max"],
                "changed": False, "instruction": _AT_END[step] + " ตามภาษาของบทสนทนา"}
    return {"ok": True, "action": action, "hardware": "ok", "level": got["level"], "max": got["max"],
            "changed": True,
            "instruction": _DONE[step] + " (ระบบอ่านค่ากลับแล้ว) ตอบรับสั้นๆ ประโยคเดียวตามภาษาของบทสนทนา "
                                         "แล้วคุยเรื่องเดิมต่อ ห้ามบอกตัวเลขระดับเสียง"}
