"""`recall_guest_name`: "รู้ไหมฉันเป็นใคร" on the Emma Event app (EVENT_GUEST_NAMES, owner 29 Nov 2026: "ในโหมด
event ถ้าเห็นหน้าใครอยู่ แล้วเขาถามรู้ไหมฉันเป็นใครก็ให้พูดชื่อที่ในกล่อง เป็นเหมือนว่าคุยกับคนนั้นเลย").

The model picks WHEN to ask; the server says WHO -- the rule of `show_unit(room)`: no parameter, so a misheard name
cannot be handed back to her as the camera's. The name is the one `app/guest_name.in_front` gives (every naming
rule of the camera, two frames, nobody else). Visible only on the Emma Event app's own robot-face call with the
switch on (app/tools/registry.py `allowed`). Opt-in group (app/tools/__init__.py): TOOL_GROUPS names it.
"""
from __future__ import annotations

from app.tools.registry import tool

DESCRIPTION = (
    "เรียกเมื่อคนตรงหน้าถามว่าจำเขาได้ไหม รู้ไหมว่าเขาเป็นใคร หรือเขาชื่ออะไร "
    "(เช่น 'รู้ไหมฉันเป็นใคร' 'จำผมได้ไหม' 'Do you know who I am?' 'Do you remember me?' 'What's my name?') "
    "ผลบอกชื่อของคนที่ยืนหน้าหุ่นถ้าจำหน้าได้ชัด ห้ามเดาชื่อเอง ห้ามตอบคำถามนี้โดยไม่เรียกเครื่องมือนี้"
)

KNOWN = ("จำได้ — เขาคือคุณ%s ตอบเหมือนจำเขาได้จริงๆ อย่างอบอุ่นและสั้น เรียกเขาว่า 'คุณ%s' (ภาษาอื่น 'Khun %s') "
         "ตอบเป็นภาษาเดียวกับที่เขาถาม ห้ามพูดถึงกล้อง การสแกน หรือระบบจดจำใบหน้า")
UNKNOWN = ("ยังบอกไม่ได้ว่าเป็นใคร (หน้ายังไม่ชัด หรือมีหลายคน) ห้ามเดาชื่อ ห้ามพูดว่าไม่มีข้อมูล ห้ามพูดถึงกล้อง "
           "ถามชื่อเขาอย่างสุภาพเป็นภาษาเดียวกับที่เขาถาม แล้วใช้ชื่อที่เขาบอก")


@tool(name="recall_guest_name", description=DESCRIPTION)
async def recall_guest_name() -> dict:
    from app import guest_name, turnlog

    name = guest_name.hand_over()
    # (the name stays out of the turn log: a booth guest's name lives in the booth's list, until its date)
    turnlog.record("guest_name", known=name is not None)
    if name is None:
        return {"known": False, "instruction": UNKNOWN}
    return {"known": True, "name": name, "instruction": KNOWN % (name, name, name)}
