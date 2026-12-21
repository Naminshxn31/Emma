"""Who is in front of the Emma Event robot, by name (EVENT_GUEST_NAMES, owner 29-30 Nov 2026).

The owner, twice: "ในโหมด event ถ้าเห็นหน้าใครอยู่ แล้วเขาถามรู้ไหมฉันเป็นใครก็ให้พูดชื่อที่ในกล่อง เป็นเหมือนว่าคุยกับ
คนนั้นเลย" and "ถ้าหุ่นเห็นหน้าใครเวลาคุยกันอยู่ก็มีชื่อเขาไปด้วยไหม ... บางทีเหมือนหุ่นแล้วบอกไปว่าทักไปแล้ว ทั้งที่บาง
ที่ยังไม่ได้ทัก". Until now a name reached the model in ONE sentence -- the camera's greeting, which also told her
"หลังจากนี้ห้ามเรียกชื่ออีก" (app/greeter.py: no speaker identification, a name kept is a name given to whoever
speaks next). And a person the camera recognised while she was talking to somebody else never got even that: the
greeting was dropped not to cut in (owner 30 Sep), the camera's clock said greeted, the lens said "ทักไปแล้ว", and
the name never reached her (robot log 27-29 Nov: 8 such, 7 of them never greeted that day).

The name here is the camera's, under every rule that names anybody (`facewatch.named_since`: the gallery bar, the
booth guest bar, the margin, alone in frame, consent -- all asked per frame in `Watcher._see`), seen in at least
two frames of the last IN_FRONT_S with no other name among them. Three roads, all behind the one switch and the
Emma Event app's own call (the sales app, the ceremony and every other machine: as before, byte for byte):

* `recall_guest_name` (app/tools/guest_name.py): "รู้ไหมฉันเป็นใคร" / "Do you remember me?" -- the name, or "ask
  them, do not guess".
* `note()`: the name beside every tool result of the call (app/tools/registry.py `_with_event_scene`): an
  instruction beside a tool result reaches the model; one at the end of the system prompt does not (CLAUDE.md).
* `greeting_tail()`: the greeting's "never use the name again" becomes "use it where a tool result says they are
  in front" -- the two orders must not cancel each other (CLAUDE.md "คำสั่งที่ขัดกันเอง").

The price, known: the camera knows who is IN FRONT, not who is SPEAKING (no mouth, no direction of sound on the
robot). A friend beside them, outside the 19 deg lens, asking "who am I" is told the name of the person in front.
The owner's call ("เป็นเหมือนว่าคุยกับคนนั้นเลย"); a second face in frame names nobody.
"""
from __future__ import annotations

import time

from app.config import settings

#: A name counts as "in front now" when the camera named them in this many seconds (>= facewatch.NAMED_FRAMES
#: frames, nobody else named). The robot's camera loop gives ~1 frame a second with a face in it (face_perf,
#: 6 Nov): eight seconds is several frames, and short enough that somebody who walked off is not named.
IN_FRONT_S = 8.0
#: ...and the LAST decided frame (facewatch.front) still names them, no older than this: a stranger, a second face or
#: nobody in front ends "this is A" at once, not when A's named frames age out (review 30 Nov: a friend who stepped
#: in and asked "who am I" was told A's name for up to 8 s). The robot's frames with a face: ~1 a second, up to 2.5.
FRONT_FRESH_S = 3.0

#: Names handed to the model (the tool, the note beside a result), by the name the camera knows: when (monotonic).
#: For `given_since` (an owed greeting to somebody she has been calling by name is no greeting -- greeter).
_given: dict[str, float] = {}


def offered() -> bool:
    """The switch and a camera to ask. Not the profile: see `live_here`."""
    return bool(settings.event_guest_names) and bool(settings.face_enabled)


def live_here(session=None) -> bool:
    """The Emma Event app's call (its profile) with the switch on -- the one place names go further than the
    greeting. `session` None = the active call."""
    if not offered():
        return False
    if session is None:
        from app import session as session_module

        session = session_module._active
    return getattr(session, "profile", None) == "event"


def _in_front(now: float | None = None) -> tuple[str, str, bool] | None:
    """(name to say, the camera's name, booth guest?) for the one person named in front just now, or None."""
    if not offered():
        return None
    from app import facewatch, guests

    now = time.monotonic() if now is None else now
    name = facewatch.named_since(now - IN_FRONT_S, booth_only=False)
    if not name:
        return None
    last = facewatch.front(FRONT_FRESH_S, now)
    if last is None or last[0] != name:
        return None
    said = guests.spoken_name(name).strip()
    return (said, name, bool(last[1])) if said else None


def in_front(now: float | None = None) -> str | None:
    """The name to say for the one person the camera has named in front just now, or None."""
    found = _in_front(now)
    return found[0] if found else None


def hand_over(now: float | None = None) -> str | None:
    """`in_front`, for a name about to reach the model: remembered (`given_since`), and on a booth guest's the call's
    `said` rows are withheld from then on (session.py `_guest_named`): she will say the name in answers to come, and a
    booth guest's name lives in the booth's list until its date -- never in a 30-day log (review 30 Nov #1)."""
    found = _in_front(now)
    if found is None:
        return None
    said, name, booth = found
    _given[name] = time.monotonic()
    if booth:
        from app import session as session_module

        active = session_module._active
        if active is not None:
            try:
                active._guest_named = True
            except Exception:                       # noqa: BLE001 -- a stand-in without attributes
                pass
    return said


def given_since(name: str | None, since: float | None) -> bool:
    """The model was handed `name` at or after `since` (monotonic)."""
    if not name or since is None:
        return False
    at = _given.get(name)
    return at is not None and at >= since


def forget() -> None:
    _given.clear()


#: Beside a tool result. Short pieces, not a sentence she could lift and say (CLAUDE.md 27 Oct: a whole sentence in
#: an instruction is a sentence she says word for word).
NOTE = ("คนที่ยืนหน้าหุ่นตอนนี้คือคุณ%s — คุยกับเขาเหมือนรู้จักกันแล้ว เรียกชื่อได้บ้างตามธรรมชาติ "
        "(ไทย 'คุณ%s' ภาษาอื่น 'Khun %s') ไม่ต้องทุกประโยค ไม่ต้องทักใหม่ ห้ามพูดถึงกล้องหรือการจดจำใบหน้า "
        "บันทึกนี้ใช้แทนคำว่า 'ห้ามเรียกชื่ออีก' ในคำทักก่อนหน้า")


def note(now: float | None = None) -> str | None:
    """The tool results' line about who is in front, or None (nobody named, switch off)."""
    name = hand_over(now)
    if name is None:
        return None
    return NOTE % (name, name, name)


def greeting_tail(who: str) -> str:
    """The end of a camera greeting on the Emma Event app's call, in place of "ห้ามเรียกชื่ออีก"."""
    return ("หลังจากนี้เรียกชื่อคุณ%s ได้เมื่อผลเครื่องมือบอกว่าเขายังยืนอยู่หน้าหุ่น (guest_in_front) "
            "ถ้าผลไม่บอก อาจเป็นคนอื่นที่ยืนอยู่ด้วย อย่าเดาว่าใครพูด" % who)
