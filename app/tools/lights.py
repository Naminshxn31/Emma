"""`lobby_lights` -- the floor-1 lobby's lights on or off, by voice (owner 3 Dec 2026; app/lobby_lights.py has the
rules). Group `lights`: opt-in (`_OPT_IN`), visible only on the robot face's own call of a sales app (not the
ceremony, whose lights are its script's cues) with LOBBY_LIGHTS set (`registry.allowed`). Never in
MULTI_SESSION_SAFE.

The model picks on/off and which light from the table's ids -- never an address."""
from __future__ import annotations

import asyncio

from app.tools.registry import tool

DESCRIPTION = (
    "เปิดหรือปิดไฟล็อบบี้ตรงนี้ (สวิตช์จริง): เรียกทันทีเมื่อคนตรงหน้าขอ 'เปิดไฟ' 'ปิดไฟ' 'ดับไฟ' "
    "'turn the lights on/off' ใครขอก็ได้ · ไม่ได้ขอแต่พูดถึงไฟ (ถามว่าใครปิด ทำไมมืด หรือว่าทีหลัง) ไม่ใช่คำขอ "
    "· ไม่ระบุดวง = all · ผลไม่สำเร็จห้ามเรียกซ้ำเอง"
)


def _declare():
    from app import lobby_lights

    lights = lobby_lights.table()
    ids = ["all", *lights]
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["on", "off"]},
            "which": {"type": "string", "enum": ids, "description": "ดวงไหน (all = ทุกดวงในล็อบบี้)"},
        },
        "required": ["action"],
    }
    names = ", ".join("%s=%s" % (key, entry["th"]) for key, entry in lights.items())
    return DESCRIPTION + (" · ไฟที่มี: " + names if names else ""), parameters


PARAMETERS = {
    "type": "object",
    "properties": {"action": {"type": "string", "enum": ["on", "off"]},
                   "which": {"type": "string"}},
    "required": ["action"],
}


@tool(name="lobby_lights", description=DESCRIPTION, parameters=PARAMETERS, declare=_declare,
      tags=["robot", "lights"], exclusive=True)
async def lobby_lights(action: str, which: str = "all") -> dict:
    from app import lobby_lights as lights

    action = (action or "").strip().lower()
    which = (which or "all").strip().lower()
    if action not in ("on", "off"):
        return {"ok": False, "error": "unknown action", "known": ["on", "off"]}
    on = action == "on"
    if which != "all" and which not in lights.table():
        return {"ok": False, "error": "unknown light", "known": ["all", *lights.table()],
                "instruction": "ไม่มีไฟชื่อนั้น ถามสั้นๆ ว่าหมายถึงดวงไหน หรือทั้งหมด ห้ามบอกว่าเปิดหรือปิดแล้ว"}
    ok = lights.heard_ok(on)
    if not ok:
        # a sound after the words: wait (<= 2 s) for it to end and for its words to land, then read again -- the plain
        # "ปิด ไฟ" of 5 Dec 11:13 was asked about because 3 s of sound with no words came after it (heard.caption_for)
        from app import heard

        wait = heard.wordless_wait()
        if wait > 0:
            await asyncio.sleep(wait)
            ok = lights.heard_ok(on)
    if not ok:
        lights.note_asked(on)
        return {"ok": False, "action": action, "reason": "not_heard",
                "instruction": "ยังไม่ได้ยินคนตรงหน้าขอเรื่องไฟเอง ถามสั้นๆ หนึ่งประโยคตามภาษาของบทสนทนาว่าจะให้"
                               + ("เปิด" if on else "ปิด") + "ไฟไหม แล้วรอคำตอบ ห้ามบอกว่าทำแล้ว"}
    lights.forget_asked()
    name = lights.name_of(which)
    got = await lights.switch(which, on)
    word = "เปิด" if on else "ปิด"
    if got["state"] == "done":
        return {"ok": True, "action": action, "which": which, "hardware": "ok", "done": got["done"], "of": got["of"],
                "instruction": "สวิตช์ยืนยันแล้วว่า%s%sแล้ว ตอบรับสั้นๆ ประโยคเดียวตามภาษาของบทสนทนา" % (word, name)}
    if got["state"] == "partial":
        return {"ok": False, "action": action, "which": which, "hardware": "partial", "done": got["done"],
                "of": got["of"],
                "instruction": "%sได้แค่ %d จาก %d ดวง บอกตรงๆ สั้นๆ ว่าบางดวงยังไม่%s ให้พนักงานช่วยดู "
                               "ห้ามบอกว่า%sครบแล้ว" % (word, got["done"], got["of"], word, word)}
    if got["state"] == "sent":
        return {"ok": False, "action": action, "which": which, "hardware": "sent",
                "instruction": "ส่งคำสั่ง%sไฟไปแล้วแต่สวิตช์ไม่ตอบกลับว่า%sแล้ว บอกสั้นๆ ว่าส่งคำสั่งไปแล้ว "
                               "ห้ามบอกว่าไฟ%sแล้ว" % (word, word, word)}
    return {"ok": False, "action": action, "which": which, "hardware": "failed",
            "instruction": "สั่งไฟไม่ได้ (สวิตช์ไม่ตอบ) บอกตรงๆ สั้นๆ ว่าตอนนี้%sไฟให้ไม่ได้ ให้พนักงานช่วย "
                           "ห้ามบอกว่า%sแล้ว" % (word, word)}
