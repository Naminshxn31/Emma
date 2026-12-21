"""The debut driven by hand: staff boxes that say one of card 1's recorded lines with the scene's own hand, where the
robot stands (owner 30 Nov ~17:50: "ตอนเปิดตัวเราปรับมาเป็นจะใช้จอยบังคับ แล้วก็เพิ่มกล่องสำหรับให้มันพูดต่างๆ ที่เราตั้ง ส่วนเสียง
ก็ตามนั้นจะได้กดตามเวลาเราบังคับไปถึง พอไปถึงก็ทักทายแล้วยกมือเลย" -> "ก็ตามซีนเลย"; card 1 itself walks only out of the box,
`hand_after_out`, and the gamepad drives the rest with her face up -- app MainActivity.faceDrive).

The boxes are the debut scene's own (data/events/floor1_event.json, scene `debut`):
  debut      her opening line (`recorded`) with the pageant wave -- event_tour._wave_and_line's standing road
  <spot>     each `tour.lines` entry (Khun Miki's hello, the named guests) with the handshake -- event_tour._handshake's
             order: her line first, the hand HAND_AFTER_LINE_S after her first word (owner 27 Nov "มือทำก่อนเสียง")
The words, the takes and the names are the scene's: a new name is a new take there, never typed here.

Gates (aa's list, 30 Nov): one box at a time; never while card 1, an event walk, the phone's drive pad or the gamepad's
wheels run (robot_face_link.hand_drive "moving"); the hand through robot_body's own arm gates (staff_request); the red
stop cuts the line (event_cues.cut) and the hand (its body stop); a line that cannot play is NOT read by the model
(the ceremony is cue-only) -- the box says why instead. CEREMONY_HAND_LINES off = no boxes at all.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import re
import time

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.ceremony_hand_lines")

#: The debut scene the boxes come from.
SCENE_ID = "debut"
#: The opening box's id (the tour's own line ids are its spots: globe_miki, greet_1, ...).
DEBUT_BOX = "debut"
#: The first handshake's moment (Khun Miki's): the music's hit before the hand and the counter's light -- the tour's
#: `first` handshake (event_tour._handshake). Its spot in the scene's tour.
FIRST_HAND = "globe_miki"

#: The press in flight: {"id", "seq", "phase", "at"} or None. One at a time.
STATE: dict = {"busy": None, "last": None}
_seq = itertools.count(900001)

_NAME_RE = re.compile(r"^\s*Hello,\s*(Khun\s+[^!.,]+)", re.IGNORECASE)


def enabled() -> bool:
    return bool(getattr(settings, "ceremony_hand_lines", False))


def _scene() -> dict | None:
    from app import event_host

    try:
        doc = event_host.load() or {}
    except Exception:                                    # noqa: BLE001 -- no file = no boxes
        logger.exception("hand lines: the event file could not be read")
        return None
    for sc in doc.get("scenes") or []:
        if isinstance(sc, dict) and sc.get("id") == SCENE_ID:
            return sc
    return None


def _label(spot: str, rec: dict) -> str:
    """The box's Thai label: the name in her line ("Hello, Khun Pung!" -> "ทักคุณ Pung"), else the spot."""
    m = _NAME_RE.match(str(rec.get("text") or ""))
    if m:
        return "ทักคุณ " + m.group(1)[len("Khun"):].strip()
    return "ทัก (%s)" % spot


def boxes() -> list[dict]:
    """The boxes in show order: the opening, then the tour's lines as the scene lists them (Khun Miki's, the guests).
    [{id, label_th, text, hand: "wave"|"handshake"}] -- [] when off or the scene has none."""
    if not enabled():
        return []
    sc = _scene()
    if sc is None:
        return []
    out = []
    if isinstance(sc.get("recorded"), dict):
        out.append({"id": DEBUT_BOX, "label_th": "เปิดตัว (โบกมือ)", "text": sc["recorded"].get("text") or "",
                    "hand": "wave"})
    tour = sc.get("tour") if isinstance(sc.get("tour"), dict) else {}
    lines = tour.get("lines") if isinstance(tour.get("lines"), dict) else {}
    order = [tour.get("counter")] + list(tour.get("guests") or [])
    order += [k for k in lines if k not in order]
    for spot in order:
        rec = lines.get(spot) if isinstance(spot, str) else None
        if isinstance(rec, dict) and rec.get("file"):
            out.append({"id": spot, "label_th": _label(spot, rec) + " (จับมือ)", "text": rec.get("text") or "",
                        "hand": "handshake"})
    return out


def _record_of(box_id: str) -> tuple[dict | None, dict | None]:
    """(the scene-shaped dict event_host.recorded_pcm reads, the box) for an id, or (None, None)."""
    sc = _scene()
    if sc is None:
        return None, None
    box = next((b for b in boxes() if b["id"] == box_id), None)
    if box is None:
        return None, None
    if box_id == DEBUT_BOX:
        return sc, box
    rec = ((sc.get("tour") or {}).get("lines") or {}).get(box_id)
    return ({"recorded": rec, "title_th": box["label_th"]} if isinstance(rec, dict) else None), box


def refusal(hand: str | None = "handshake") -> tuple[str, str] | None:
    """(code, Thai) why no box of this `hand` may start now, or None. Read by the page (each box's state) and by
    `press`. The opening's wave may go while the gamepad drives (owner 30 Nov ~19:00 "โบกท่านางงามพร้อมพูดระหว่างขับ" --
    card 1's exception); a handshake reaches out to a person and waits for still wheels."""
    if not enabled():
        return "off", "กล่องทักปิดอยู่ (CEREMONY_HAND_LINES)"
    if STATE["busy"] is not None:
        return "busy", "กล่องก่อนหน้ายังทำอยู่ — รอให้จบก่อน"
    try:
        from app import event_tour

        if event_tour.active():
            return "tour", "การ์ด 1 ยังทำอยู่ — รอให้เดินออกจากกล่องจบก่อน"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand lines: card 1's state")
    try:
        from app import event_walk

        if event_walk.walking():
            return "walking", "หุ่นกำลังเดินเองอยู่"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand lines: the event walk's state")
    try:
        from app import event_drive

        if event_drive.active():
            return "drive_pad", "มีคนบังคับจากหน้าจอยบนมือถืออยู่"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand lines: the drive pad's state")
    from app import robot_face_link

    if hand != "wave" and robot_face_link.hand_drive() == "moving":
        return "driving", "ล้อกำลังหมุน (จอย) — ปล่อยก้านให้หุ่นหยุดก่อนจับมือ"
    try:
        from app import event_tour

        if event_tour._her_voice_on():
            # (aa 30 Nov: Khun Miki's hit and light must not fire over a line still heard -- every box waits her out)
            return "speaking", "หุ่นยังพูดอยู่ — รอพูดจบก่อน"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand lines: her voice")
    return None


def holds_arm() -> bool:
    """A box is under way: its hand (the wave, the handshake) has the arm -- her talking arm (speech_gestures) waits.
    Rehearsal 1 Dec 07:32: the boxes' recorded lines started her talking beats, and each box's handshake was refused
    (request_pending / cooldown / busy) by the beat holding the arm. Never raises."""
    return STATE.get("busy") is not None


def state() -> dict:
    """For the staff page (/ceremony/state `hand_lines`): the boxes, whether one may start and why not, the press in
    flight and the last outcome. {"enabled": False} when off."""
    if not enabled():
        return {"enabled": False}
    why = refusal()
    from app import robot_face_link

    out = []
    for b in boxes():
        mine = refusal(b["hand"])
        out.append(dict(b, ok=mine is None, why_th=mine[1] if mine else None))
    return {"enabled": True, "boxes": out, "ok": why is None, "code": why[0] if why else None,
            "why_th": why[1] if why else None, "busy": dict(STATE["busy"]) if STATE["busy"] else None,
            "last": dict(STATE["last"]) if STATE["last"] else None, "hand_drive": robot_face_link.hand_drive()}


async def press(box_id: str) -> dict:
    """A staff box. Answers once it has started (or why not); the line and the hand play on in the background.
    {"ok", "error", "error_th", "box"}."""
    why = refusal(None)                                  # (the box's own hand is known below: the general gates first)
    if why is not None and why[0] != "driving":
        return {"ok": False, "error": why[0], "error_th": why[1]}
    sc, box = _record_of(str(box_id or ""))
    if sc is None or box is None:
        return {"ok": False, "error": "unknown_box", "error_th": "ไม่มีกล่องนี้ในฉากเปิดตัว"}
    why = refusal(box["hand"])
    if why is not None:
        return {"ok": False, "error": why[0], "error_th": why[1]}
    from app import event_host

    pcm, line_why = await asyncio.to_thread(event_host.recorded_pcm, sc)
    if pcm is None:
        from app import event_tour

        th = event_tour.LINE_WHY_TH.get(line_why, str(line_why)) if line_why else "ไม่มีเสียงอัดของประโยคนี้"
        turnlog.record("hand_line", box=box["id"], ok=False, error="no_line", why=line_why)
        return {"ok": False, "error": "no_line", "error_th": "ไม่ได้พูด: " + th}
    why = refusal(box["hand"])                           # (the read took a moment)
    if why is not None:
        return {"ok": False, "error": why[0], "error_th": why[1]}
    seq = next(_seq)
    STATE["busy"] = {"id": box["id"], "seq": seq, "phase": "starting", "at": time.time()}
    from app import event_cues

    cut_gen = event_cues.STATE["cut_gen"]

    def still() -> bool:
        # the red stop (event_cues.cut bumps cut_gen) and nothing else of this press's own having moved on
        busy = STATE["busy"]
        return event_cues.STATE["cut_gen"] == cut_gen and busy is not None and busy.get("seq") == seq

    task = asyncio.get_running_loop().create_task(_run(seq, box, sc, pcm, still))
    event_host._tasks.add(task)
    task.add_done_callback(event_host._tasks.discard)
    turnlog.record("hand_line", box=box["id"], ok=True, phase="pressed")
    return {"ok": True, "error": None, "error_th": None, "box": box["id"]}


def _phase(seq: int, phase: str) -> None:
    busy = STATE["busy"]
    if busy is not None and busy.get("seq") == seq:
        busy["phase"] = phase


async def _run(seq: int, box: dict, sc: dict, pcm: bytes, still) -> None:
    notes: list[str] = []
    said = False
    try:
        from app import event_walk, robot_body

        if robot_body._staff_session() is None:
            _phase(seq, "calling")
            if not await event_walk.call_for(still, reason="hand_line"):
                notes.append("ไม่มีสายของแอปพิธี — ไม่ได้พูด")
                return
        _phase(seq, "settling")
        from app import event_host, robot_face_link

        if box["hand"] == "wave" and robot_face_link.hand_drive() != "off":
            settled = True                               # the gamepad drives: the wave rides along (card 1's exception)
        else:
            settled = await event_host._wheels_still(still)
        if not still():
            notes.append("ถูกหยุด")
            return
        arm = settled is not False
        if not arm:
            notes.append("ไม่เห็นว่าล้อหยุดนิ่ง — พูดอย่างเดียว ไม่ยกมือ")
        if box["hand"] == "wave":
            said = await _wave(seq, box, sc, pcm, still, arm, notes)
        else:
            said = await _handshake(seq, box, sc, pcm, still, arm, notes)
    except asyncio.CancelledError:
        raise
    except Exception:                                    # noqa: BLE001 -- a box never takes anything else down
        logger.exception("hand lines: the box %s", box.get("id"))
        notes.append("ผิดพลาด")
    finally:
        busy = STATE["busy"]
        if busy is not None and busy.get("seq") == seq:
            STATE["busy"] = None
        STATE["last"] = {"id": box["id"], "said": said, "notes_th": " · ".join(notes) or None, "at": time.time()}
        turnlog.record("hand_line", box=box["id"], phase="over", said=said, notes=len(notes))


async def _wave(seq: int, box: dict, sc: dict, pcm: bytes, still, arm: bool, notes: list) -> bool:
    """The opening: event_tour._wave_and_line's standing road -- the pageant, her line after its lead, the hand down
    after the line; the pageant refused = the scene's `gesture` once her first word is out."""
    from app import event_cues, event_host, event_pageant, event_tour

    _phase(seq, "waving")
    event_tour.lights_moment("wave")                     # her greeting with the pageant pose (owner 25 Nov ~20:19)
    hand = None
    if arm and sc.get("pageant"):
        hand = await event_pageant.start(seq, still=still)
        if event_pageant.active(seq) and not event_pageant.ending():
            await event_pageant.hand_up(seq, still)
        elif not hand.get("ok"):
            notes.append("ไม่ได้ยกมือท่านางงาม: %s" % (hand.get("error_th") or hand.get("error")))
    if not still():
        await event_pageant.end("hand_line_cut")
        return False
    if event_tour.music("duck"):
        await asyncio.sleep(event_tour.DUCK_LEAD_S)
    _phase(seq, "saying")
    rec = sc["recorded"]
    result = await event_cues.play_line("hand_" + box["id"], rec["text"], pcm, lang=rec.get("lang") or "en",
                                        scene_th=box["label_th"], still=still)
    said = bool(result.get("ok"))
    if not said:
        notes.append("ไม่ได้พูด: %s" % (event_cues.ERRORS_TH.get(result.get("error") or "") or result.get("error")))
    if event_pageant.active(seq):
        from app import robot_face_link

        await event_pageant.end_after_line(seq, standing=robot_face_link.hand_drive() != "moving")
    elif arm and said and sc.get("gesture") and hand is not None and not hand.get("ok") and still():
        fallback = await event_host._gesture(sc["gesture"], retry=False)
        if not fallback.get("ok"):
            notes.append("ไม่ได้โบกมือ: %s" % (fallback.get("error_th") or fallback.get("error")))
    await _music_back(still)
    return said


async def _handshake(seq: int, box: dict, sc: dict, pcm: bytes, still, arm: bool, notes: list) -> bool:
    """A hello with the handshake: event_tour._handshake's order -- Khun Miki's is the first hand (the music's hit and
    the counter's light first); the app's gesture cooldown waited out, her line, the hand HAND_AFTER_LINE_S after her
    first word."""
    from app import event_cues, event_host, event_tour

    if box["id"] == FIRST_HAND:
        event_tour.lights_moment("miki")
        if _music_on() and event_tour.music("hit"):
            # (the hit only over the walk's music still playing: a second press of this box later is no second sting)
            await asyncio.sleep(event_tour.HAND_AFTER_MUSIC_S)
        said = await _hello(seq, box, sc, pcm, still, arm, notes)
    else:
        event_tour.music("duck")
        try:
            said = await _hello(seq, box, sc, pcm, still, arm, notes)
        finally:
            await _music_back(still)                     # (every way out: a stop before her line ducked it too)
    if arm and still():
        _music_after_hand(still)
    return said


async def _hello(seq: int, box: dict, sc: dict, pcm: bytes, still, arm: bool, notes: list) -> bool:
    """Her line and the hand after her first word (the handshake's body; the music is the caller's)."""
    from app import event_cues, event_host, event_tour

    if not still():
        return False
    left = event_tour.arm_cooldown_left() if arm else 0.0
    if left > 0:
        _phase(seq, "arm_cooldown")
        till = time.monotonic() + left
        while time.monotonic() < till and still():
            await asyncio.sleep(0.05)
    if not still():
        return False
    _phase(seq, "saying")
    rec = sc["recorded"]

    async def say() -> bool:
        result = await event_cues.play_line("hand_" + box["id"], rec["text"], pcm, lang=rec.get("lang") or "en",
                                            scene_th=box["label_th"], still=still)
        if not result.get("ok"):
            notes.append("ไม่ได้พูด: %s" % (event_cues.ERRORS_TH.get(result.get("error") or "") or result.get("error")))
        return bool(result.get("ok"))

    saying = asyncio.get_running_loop().create_task(say())
    try:
        if arm:
            why = await event_tour.hand_after_line(lambda: event_tour.first_word(saying),
                                                   lambda: None if still() else "cut")
            if why is None and still():
                _phase(seq, "hand")
                # asked again for a moment while the arm answers busy / cooldown / request_pending (rehearsal 1 Dec
                # 07:32, owner "ตอนกดการ์ดทักแขกไม่ยกมือขึ้นมาจับ": all three boxes' hands were refused so -- her talking
                # arm had taken it over her line, now held off while a box runs, speech_gestures `hand_line`; an arm
                # still coming down from her last answer is the case left). One box = one hand: a second press is
                # refused while the box runs (`refusal`), so the retry never plays a hand twice.
                result = await event_host._gesture("handshake", retry=True)
                if not result.get("ok"):
                    notes.append("ไม่ได้ยื่นมือ: %s" % (result.get("error_th") or result.get("error")))
    finally:
        said = await saying                              # (her line is never left running unwatched)
    return said


#: How long the guests' loop waits for the handshake to come to rest at most (the app's handshake ~10 s + its lowering).
MUSIC_AFTER_HAND_MAX_S = 25.0
_AFTER_HAND_TASKS: set = set()


def _music_after_hand(still) -> None:
    """Owner 1 Dec ~10:05 ("ตอนจับมือเสร็จ ... ต้องมีเพลงตลอดนะ"): once this box's handshake has come to rest (the app's
    `done` / `stopped` / `failed` for it, MUSIC_AFTER_HAND_MAX_S at most), the guests' loop is on if no walk music plays
    -- after Khun Miki's hit as after a guest's hello, as card 1's own walk goes on to the guests. Not after a stop of
    the box (`still`), the red stop or "เริ่มต้นใหม่" meanwhile (event_order's counts), or with music already on. A task:
    the box itself is over when her line is (the hand runs on). Never raises."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    from app import robot_face_link

    marks = robot_face_link._order_marks()
    asked = time.time()

    async def watch() -> None:
        from app import event_tour, robot_body

        until = time.monotonic() + MUSIC_AFTER_HAND_MAX_S
        while time.monotonic() < until:
            await asyncio.sleep(0.25)
            if robot_face_link._order_marks() != marks:
                return                                   # (a red stop / a new order round meanwhile)
            st = robot_body.STATE
            if (st.get("last_action") == "handshake" and st.get("state") in ("done", "stopped", "failed")
                    and float(st.get("at") or 0.0) >= asked - 1.0):
                break
        if robot_face_link._order_marks() != marks or _music_on() or STATE.get("busy") is not None:
            return                                       # (a stop, music on already, or the next box under way: its own)
        if event_tour.music("walk", track="guests"):
            robot_face_link.note_box_music()
            turnlog.record("hand_line", phase="music", track="guests")

    task = loop.create_task(watch())
    _AFTER_HAND_TASKS.add(task)
    task.add_done_callback(_AFTER_HAND_TASKS.discard)


def _music_on() -> bool:
    """The catwalk walk music is playing on the hall's screen (face_mirror's own record of it)."""
    try:
        from app import face_mirror

        return face_mirror._state.get("catwalk") is not None
    except Exception:                                    # noqa: BLE001
        return False


async def _music_back(still) -> None:
    """The catwalk music up again once her voice is over (the tour's `unduck`): her reply's end by the call's clock."""
    from app import event_tour

    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline and still():
        if not event_tour._her_voice_on():
            break
        await asyncio.sleep(0.1)
    event_tour.music("unduck")
