"""The launch ceremony's running order, pressed step by step on the staff phone.

Owner 7 Nov 2026: "ทำเป็นแบบกดสั่งด้วยนะ พวกซีนต่างๆ" -- the whole ceremony (nine
scenes of คุณมิกิ's script) run from the phone, one step at a time, following the host.
The steps are data (`order` in CEREMONY_FILE, app/event_script.py `order()` /
`order_problems()`); this module presses them, through the paths that already exist and
keep their own gates:

  screen  -> event_host.big_screen    (the room's big screen open/close: a scene's `tv` code)
  walk    -> event_host.go_spot       (EVENT_WALK_ENABLED, a recorded spot, event_walk's gates)
  body    -> robot_body.staff_request (every gesture gate but the heard guard -- see there)
  cue     -> event_cues.play          (approved lines only; `show` = a story beside the line)
  clip    -> event_host.play_clip     (a file and a big screen)
  handoff -> ceremony.handoff         (the robot face opens the Emma Event app, and says so)
  device  -> venue_devices.run        (the venue's lights / curtains: an IR/RF frame or an http call)
  manual  -> nothing runs: pressing marks it done (lights, curtains, "next page", printing --
             things not connected to anything; the step says so in its note)

**A device step is part of the order only on a machine that drives that device** (owner 20 Nov,
"เตรียมด้วยนะ หุ่นอาจจะต้องสั่งปิดไฟ ปิดม่านได้"; app/venue_devices.py). VENUE_DEVICES off, or the device
still `manual` in the venue file = the step is not in `_scenes()` at all: not shown, not pressed, not
"ถัดไป" -- the ceremony runs exactly as before (each step keeps its file index `i`, the page never shows
it). In use, it sits BEFORE the staff tick that confirms the room really changed, and the line saying
"are off" stays after that tick: sent is not done (IR/RF are one-way). So the tick right after a device
step in use reads the device's own confirm note, not the file's "หุ่นไม่ได้คุมไฟ". A device press is not a
line: it may go while her line is still heard or the robot moves (the lights go off on her "now"); every
other gate holds. A failed one says how to go on by hand (retry with "ถัดไป", or skip it and the team
does it -- the tick still waits). The red stop does not touch a light.

**Only with the Emma Ceremony app on the robot** (owner 9 Nov: "อันนี้ทำแยกกับอันเดิมนะ ไม่งั้น
จะปนกัน" -- app/ceremony.py): every step but a manual tick answers `not_ceremony_app`
otherwise, and its readiness says so. No `scene` step since then: the scenes are the Emma Event
app's, and opening the ceremony app is what starts the ceremony (the step 1.0 that switched the
mode is now the big screen's).

A cue with only a live brief (s4_recommend: คุณมิกิ asks, Emma answers from the
live data) opens her LIVE WINDOW (event_host.live_open, its `live_th` as the brief):
the ceremony is cue-only, and outside such a window she answers nobody. Staff press it
BEFORE คุณมิกิ asks; it stays running ("Emma กำลังฟังคุณมิกิ") and "ถัดไป" (or the step
again) closes it once she has answered (`live_close("done")`) -- only then is it taken.
The window closing by itself (its own limit: `live_state()` None) ends it done, with a
note; the red stop closes it (`staff_stopped`). Until 7 Nov the press was a tick and
the brief never reached the model.

What it holds to:

* **A step names an id, never words** (the `show_unit(room)` rule): the phone sends (n, i).
* **Readiness is the real gates' answer, read without pressing** (`ready`, `why_th`): a draft
  line, a film on the big screen, walking switched off, a spot nobody recorded, an arm
  latched, no call on the robot face. "ภาพไม่ขึ้น" for a story that is not offered is a
  warning, not "not ready": the line is the step, the picture rides along.
* **Nothing slow on the event loop.** The phone polls every second. The cue rows'
  content checks (number sources, report chapters) come from event_cues' own cached
  status, computed in a thread; the stories catalog is read in a thread here, cached.
  Review 7 Nov: a clean cue's empty problem list sent this module back to
  `event_script.problems()` on the loop, 11 times a poll, ~250 ms a poll.
* **`next` never jumps.** A step that is not ready answers `not_ready` and the order stays
  where it was -- staff skip it on purpose (`skip`), never by a second tap. A phone that
  says which step its button showed (`expect`) is refused when the order moved since.
* **`last` never rewinds.** It moves to a step that was taken (accepted by its path, or
  skipped) only when that step comes after it: a third handshake pressed again after the
  greeting must not bring the greeting back as "ถัดไป" (review 7 Nov, the skip case).
* **One press at a time, one line at a time.** The press gate is set before the first
  await (review 7 Nov: two presses at once both ran). While a ceremony line is being said
  (the order's, or one pressed on /ceremony/cue) every press but a tick is refused,
  "กำลังพูดอยู่". A cue stays `running` while event_cues says it is, AND while her voice
  of it still plays (`event_cues.line_audible`: a read line ends for the model at its
  turn_complete with ~20 s of her voice still to come -- review 7 Nov), then done/failed.
  A clip step stays `running` until the big screen says it plays (or failed).
* **The red stop wins over a press in flight** (`staff_stopped`, cut_gen, the walk's own
  count): a press that was still reading its readiness when it came runs nothing, and a
  walk that a press set out after it is stopped at once (review 7 Nov).
* **It survives a restart.** `last` and the marks are kept next to the walk's run file
  (`state_path`), with the order's digest and the time: an Android reset mid-ceremony
  must not hand staff step 1.0 again (the big screen opened again drops the film it
  fetched). Ignored when the order changed or it is older than EVENT_CEREMONY_MAX_S (or dated
  in the future: a clock that was behind); a step that was running when the server died
  comes back failed. The same age rule holds without a restart (`_expire_old`): a morning
  rehearsal's progress is cleared before the real ceremony, and the page says so.
* **One turn-log row per press** (`event_order`): n, i, do, ok, error, via. No words.
* **A joke is said straight through** (`"chain": true` on its set-up line; owner 23 Nov, watching the
  preview: "ฉากที่เล่นมุข ที่ตอนโดดลงสระ และแฟนพันธุ์แท้ให้พูดต่อเนื่องเลย ไม่ต้องเว้นช่วงมันดูเงียบ และช้า"):
  staff press the set-up once and the punchline -- the next step of the scene -- is pressed by the
  server the moment the set-up has been said (`_chain_watch`): its event_cues run over and ok. Not
  after the cut's AUDIBLE_SLACK_S, not after a second look at the page: the press goes in while the
  set-up's last seconds still play and event_cues waits them out before the punchline's first word
  (`_until_quiet`, every press's own wait) -- so the room hears no gap but the voice's own. It is a
  press like a staff press (`_run`, via "chain"), every gate but that one tail (`_line_busy(tail=
  False)`: another line, a press entering, a running mark still refuse it). A stop of any kind
  since the set-up was pressed, the set-up failed or cut, the order reset, or the punchline pressed
  or skipped by staff meanwhile = no punchline from here. A gate that refuses = the punchline waits
  for staff as before, and its step says why (`chain` in the snapshot) -- a set-up that failed or was
  cut says to press the SET-UP again (CHAIN_LEAD_FAILED_TH), and pressing it again retires the old
  chain at once (no passing "missed"). Not kept across a restart: the set-up comes back failed
  "restarted", the punchline is staff's. The room screen holds a line that arrives while the voice
  before it is still queued there until that voice has played out (client/voice-preview.html
  `mirrorSubNext`): the robot's clock is not the screen's, which plays her voice later by the Wi-Fi.

Nothing here has run on the robot yet.
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import time
import unicodedata
from pathlib import Path

from app import event_script, turnlog

logger = logging.getLogger("condo_voice.event_order")

#: How much of a cue's line names its button when the file gives no label.
LABEL_CHARS = 40
#: The stories catalog's answer (names, which are offered), read in a thread and kept
#: this long -- the same trade as event_cues' STATUS_TTL_S for its rows.
STATIC_TTL_S = 10.0

#: `stops`: the red stops so far (`staff_stopped`). `changed_at`: monotonic time of the last
#: thing staff did to the order (marks, `last`), for the age rule. `cleared`: the old progress the
#: age rule cleared ({"at", "from"}), for the page, until the next press.
STATE: dict = {"marks": {}, "last": None, "pressing": None, "gen": 0, "restored": False, "persisted": None,
               "stops": 0, "changed_at": None, "seen": None, "cleared": None, "chain": None}
_STATIC: dict = {"at": None, "key": None, "value": None}
#: The venue device steps being pressed now, (n, i): their own gate instead of STATE["pressing"] (review
#: 20 Nov -- a device press must not hold every other step). Like `pressing`, reset() never clears it.
_DEVICE_PRESSING: set = set()

#: A chained line (`"chain": true`, owner 23 Nov): how often its watcher looks at the line before it...
CHAIN_POLL_S = 0.05
#: ...and how long at most: past event_cues' own bounds for one line (VOICE_WAIT_S 15 + LOCK_WAIT_S 45 +
#: READ_TURN_S 90, the line itself) -- a set-up still not over by then is not followed.
CHAIN_WAIT_S = 240.0
#: The watchers (strong references: a task nobody holds may be collected mid-wait).
_CHAIN_TASKS: set = set()
#: What a chained pair's steps say on the phone (`chain` in the snapshot).
CHAIN_LEAD_TH = "กดครั้งเดียว: บทถัดไปตามมาเองทันทีที่ Emma พูดบทนี้จบ ไม่ต้องกดซ้ำ (กดหยุดแดงระหว่างนี้ = ไม่เล่นต่อ)"
CHAIN_FOLLOW_TH = "ตามมาเองทันทีหลังบทก่อนหน้า ไม่ต้องกด — กดเองเฉพาะเมื่อไม่ตามมา"
CHAIN_WAITING_TH = "รอ Emma พูดบทก่อนหน้าจบ แล้วบทนี้ตามมาเอง — ไม่ต้องกด"
CHAIN_PRESSED_TH = "ตามมาเองหลังบทก่อนหน้าแล้ว"
CHAIN_MISSED_TH = "ไม่ได้ตามมาเอง: %s — กดบทนี้เองได้เลย"
#: ...but a set-up that failed or was cut is no set-up for this line (review 23 Nov): the SET-UP is
#: pressed again, and this line follows it by itself -- "ถัดไป" ("ตามลำดับ") still stands on this one
CHAIN_LEAD_FAILED_TH = ("ไม่ได้ตามมาเอง: บทก่อนหน้า (มุกเกริ่น) ไม่ได้พูดจบ — กดบทก่อนหน้าอีกครั้ง แล้วบทนี้จะตามมาเอง "
                        "(อย่ากดบทนี้เดี่ยวๆ: จะเป็นเฉลยที่ไม่มีมุกเกริ่น)")
#: ...and on the set-up itself, which "ถัดไป" stands on again (`_chain_redo`)
CHAIN_LEAD_AGAIN_TH = "บทนี้ไม่ได้พูดจบ — กดอีกครั้ง แล้วบทถัดไปจะตามมาเอง"
CHAIN_WHY_TH = {"stopped": "กดหยุดแล้ว", "lead_failed": "บทก่อนหน้าไม่ได้พูดจบ",
                "timeout": "บทก่อนหน้าไม่จบในเวลา", "error": "ผิดพลาด"}

ERRORS_TH = {
    "no_order": "บทพิธีไม่มีลำดับขั้น",
    "no_step": "ไม่พบขั้นนี้ในลำดับพิธี",
    "end": "จบลำดับพิธีแล้ว",
    "running": "Emma กำลังพูดอยู่ — รอให้จบก่อน",
    "moving": "หุ่นกำลังเดินหรือทำท่าอยู่ — รอให้จบก่อนแล้วค่อยกดบทพูด",
    "busy": "กำลังทำขั้นก่อนหน้าอยู่ — รอสักครู่",
    "stale": "ลำดับเปลี่ยนแล้ว — ดูหน้าจออีกครั้ง",
    "not_ready": "ขั้นนี้ยังทำไม่ได้",
    "bad_step": "ขั้นนี้ในไฟล์ผิด",
    "error": "ผิดพลาด — ขั้นนี้ยังไม่ได้ทำ",
    "checking": "กำลังตรวจบท…",
    "restarted": "เซิร์ฟเวอร์เริ่มใหม่ระหว่างขั้นนี้",
    "stopped": "กดหยุดแล้ว — ขั้นนี้ไม่ได้ทำ",
    "live": "ช่องตอบสดเปิดอยู่ — กด 'ถัดไป' เมื่อ Emma ตอบคุณมิกิจบ",
    "no_live": "เครื่องนี้ยังเปิดช่องตอบสดไม่ได้ (event_host.live_open)",
    "live_refused": "เปิดช่องตอบสดไม่ได้ — Emma จะไม่ตอบ",
    "not_ceremony_app": "เปิดแอป Emma Ceremony บนหุ่นก่อน",
    # the ceremony's opening (card 1, app/event_tour.py `begin_ceremony`) under way: it walks, waves, shakes hands
    # by itself -- a line, a walk or a gesture of the order now would land in the middle of it
    "opening": "การ์ดเปิดตัวกำลังทำต่อเนื่องอยู่ — รอให้จบ หรือกดหยุดสีแดงก่อน",
    "no_hand": "ขั้นนี้ไม่มีอะไรเหลือให้ทำเองแล้ว — ดูหน้าจออีกครั้ง",
    # the in-box tick (third review, 23 Nov): staff's word that she is in the box, never a reflex "ถัดไป"
    "in_box_tap": ("ขั้นยืนยันหุ่นอยู่ในกล่องกด 'ถัดไป' ไม่ได้ — เมื่อหุ่นอยู่ในกล่องจริง แตะปุ่มของขั้นนี้เองสองครั้ง"),
    # a walk step pressed again while its own walk runs (walking review 26 Nov: card 3 twice = Khun Miki, the arm, the
    # globe, all over again)
    "walking": "ขั้นนี้กำลังเดินอยู่ — รอให้ถึงก่อน หรือกดหยุดสีแดง",
}
#: A walk before card 1 was ever pressed (walking review 26 Nov: a stray double tap on card 3 walked her out of the box to
#: Khun Miki and the globe -- the walk's own gates read the box latch, which only the in-box tick sets).
BEFORE_OPENING_TH = "การ์ด 1 ยังไม่ได้เริ่ม (หุ่นอาจยังอยู่ในกล่อง) — ถ้าหุ่นไม่ได้อยู่ในกล่อง ข้ามการ์ด 1 ใน \"ดูบททั้งหมด\" ก่อน"

#: What a live step's mark says (event_host.live_open).
LIVE_RUNNING_TH = "Emma กำลังฟังคุณมิกิ"
LIVE_EXPIRED_TH = "ช่องตอบสดปิดเองแล้ว (ครบเวลา หรือเปลี่ยนฉาก) — ถ้าคุณมิกิยังถาม Emma จะไม่ตอบ"
LIVE_STOPPED_TH = "ปิดช่องตอบสดแล้ว (กดหยุด)"
#: The app's 60 s latch after a stop (B, the operator screen, the red stop's body stop): a
#: gesture or a walk pressed now is refused "latched" by the robot (review 7 Nov, A6).
LATCHED_TH = "เพิ่งกดหยุด — หุ่นล็อกแขนและการเดิน 60 วินาที รอสักครู่"
#: A screen step with no big screen set up on this machine (event_host.big_screen would fail).
SCREEN_UNSET_TH = "จอใหญ่ยังไม่ได้ตั้งค่า (ROOM_SCREENS / MIRROR_PORT)"
#: ...and one the room PC did not do (its own code after it, for whoever fixes the room).
SCREEN_FAILED_TH = {"open": "เปิดจอใหญ่ไม่สำเร็จ", "close": "ปิดจอใหญ่ไม่สำเร็จ"}


def reset() -> None:
    # `gen`: a press still in flight when the order is reset must not move the new
    # order's `last` when its path answers. `restored` False: the next use looks for
    # a saved order again (conftest; reset_order() says it already did).
    # `pressing` is NOT cleared (review 7 Nov): a press in flight (a walk's arm rest, a
    # line waiting for her voice) still holds the gate until it answers -- cleared, a
    # second press ran alongside it. conftest clears it itself between tests.
    # `chain` None: a watcher still waiting finds the order reset (`gen`) and presses nothing.
    STATE.update(marks={}, last=None, gen=int(STATE.get("gen") or 0) + 1,
                 restored=False, persisted=None, changed_at=None, seen=None, cleared=None, chain=None,
                 opener_gen=None)
    _STATIC.update(at=None, key=None, value=None)


# ---- the steps --------------------------------------------------------------------------

def _scenes() -> list[dict] | None:
    scenes = event_script.order()
    return None if scenes is None else _visible(scenes)


def _visible(scenes: list[dict]) -> list[dict]:
    """The order without the device steps this machine does not drive (app/venue_devices.py `in_use`):
    VENUE_DEVICES off = every one of them gone, the order as it was before they were written in. A
    step keeps its file index `i` -- a press names (n, i) of the file."""
    from app import venue_devices
    from app.config import settings

    out = []
    for sc in scenes:
        # card 2 (`follow`, owner 24 Nov, app/ceremony_follow.py) is in the order only with CEREMONY_FOLLOW_HOST on:
        # off = the order exactly as it was (the device steps' rule)
        steps = [st for st in sc["steps"]
                 if (st["do"] != "device" or venue_devices.in_use(st.get("device")))
                 and (st["do"] != "follow" or settings.ceremony_follow_host)]
        out.append(sc if len(steps) == len(sc["steps"]) else {**sc, "steps": steps})
    return out


def _is_device(step: dict) -> bool:
    return step.get("do") == "device"


def _is_globe(step: dict) -> bool:
    """The globe's clip (owner 26 Nov): pressed the moment Khun Miki's hand is on the globe -- her reveal line ("please
    place your hand right in the middle of the globe!") may still be heard, and that is no reason to wait."""
    return step.get("do") == "globe"


#: The globe step with no player for it (app/globe_clip.py, the walking chat's) on this machine...
GLOBE_MISSING_TH = "ยังไม่มีตัวเล่นคลิปลูกโลกบนเครื่องนี้ — ทีมจอเล่นเอง"
#: ...or with the globe's laptop not set up (GLOBE_AGENT_URL: its package on MARKETING_EMW, then robot.env + secrets).
GLOBE_UNSET_TH = "ยังไม่ได้ตั้งเครื่องลูกโลก (GLOBE_AGENT_URL) — ทีมจอเล่นคลิปเอง ข้ามขั้นนี้ได้"
#: The globe played, the hall heard nothing: no hall page connected (globe_clip.play `sound` False) -- the card warns
GLOBE_NO_SOUND_TH = "ลูกโลกเล่นแล้วแต่ไม่มีเพลง — จอใหญ่ไม่ได้เชื่อม (กด 'เปิดจอใหญ่' แล้วรอแถวจอใหญ่เขียว)"


def _globe_why() -> str | None:
    """Why the globe step cannot be pressed now, or None: the player's `view()` (no network call -- None = its laptop is not
    set up). Whether the laptop answers is the press's own word (globe_clip.play says why in Thai). Never raises."""
    try:
        from app import globe_clip
    except Exception:                                    # noqa: BLE001 -- (not there)
        return GLOBE_MISSING_TH
    try:
        return GLOBE_UNSET_TH if globe_clip.view() is None else None
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the globe player's view")
        return GLOBE_MISSING_TH


def _flat(scenes: list[dict]) -> list[tuple[int, int]]:
    return [(sc["n"], st["i"]) for sc in scenes if sc["n"] is not None for st in sc["steps"]]


def _find(scenes: list[dict], n, i) -> dict | None:
    for sc in scenes:
        if sc["n"] == n and sc["n"] is not None:
            for st in sc["steps"]:
                if st["i"] == i:
                    return st
    return None


def _after(scenes: list[dict], last) -> tuple[int, int] | None:
    """The step after `last` -- the first when nothing was taken yet, or when the
    file changed under a `last` it no longer has."""
    flat = _flat(scenes)
    if not flat:
        return None
    if last is None or tuple(last) not in flat:
        return flat[0]
    k = flat.index(tuple(last)) + 1
    return flat[k] if k < len(flat) else None


def _advance(scenes: list[dict], n, i) -> None:
    """`last` moves to (n, i) only forward -- never back over steps already taken."""
    flat = _flat(scenes)
    here = (n, i)
    last = STATE["last"]
    if (last is None or tuple(last) not in flat
            or (here in flat and flat.index(here) > flat.index(tuple(last)))):
        STATE["last"] = here


def _key(n, i) -> str:
    return "%s.%s" % (n, i)


def _cue_of(step: dict) -> dict | None:
    return event_script.cue(step.get("cue")) if step.get("do") == "cue" else None


def _ceremony_app() -> bool:
    """The Emma Ceremony app is on the robot (app/ceremony.py). Never raises: unknown = not on."""
    try:
        from app import ceremony

        return bool(ceremony.on())
    except Exception:                                    # noqa: BLE001
        return False


def _tick(step: dict) -> bool:
    """A press that runs nothing: a manual step. (A cue with only a live brief was one
    until 7 Nov; it opens her live window now -- `_is_live`.)"""
    return step.get("do") == "manual"


def _robot_moving() -> bool:
    """A walk or a gesture under way (event_host.robot_moving). Never raises: unknown = still."""
    try:
        from app import event_host

        probe = getattr(event_host, "robot_moving", None)
        return bool(callable(probe) and probe())
    except Exception:                                    # noqa: BLE001
        return False


def _is_live(step: dict) -> bool:
    """A cue with no line, only a brief for her live answer (s4_recommend)."""
    c = _cue_of(step)
    return c is not None and not c.get("th") and bool(c.get("live_th"))


def _live_api(name: str):
    """event_host.live_open / live_close / live_state, or None on a server without them."""
    from app import event_host

    fn = getattr(event_host, name, None)
    return fn if callable(fn) else None


def _live_state() -> dict | None:
    fn = _live_api("live_state")
    try:
        state = fn() if fn is not None else None
    except Exception:                                    # noqa: BLE001 -- unreadable = closed
        logger.exception("event order: the live window")
        return None
    return state if isinstance(state, dict) else None


def _live_close(why: str) -> bool:
    fn = _live_api("live_close")
    if fn is None:
        return False
    try:
        fn(why)
        return True
    except Exception:                                    # noqa: BLE001 -- the mark still ends
        logger.exception("event order: closing the live window")
        return False


def _live_mark() -> tuple[str, dict] | None:
    """The live step whose window is open (one at a time: opening another is refused)."""
    for key, mark in STATE["marks"].items():
        if mark.get("state") == "running" and mark.get("live"):
            return key, mark
    return None


def _opening_running() -> bool:
    """The ceremony's opening (app/event_tour.py) is under way. Never raises: unknown = not."""
    try:
        from app import event_tour

        return bool(event_tour.ceremony_running())
    except Exception:                                    # noqa: BLE001
        return False


def _app_latched() -> bool:
    from app import event_walk

    return bool(event_walk._app_latched())


def _stop_gen() -> tuple:
    """Every count a stop moves: the red stops here (`staff_stopped`), event_cues' cuts
    (`cut_gen`, when it has one), people's walk stops (event_walk.stops)."""
    from app import event_cues, event_walk

    gen = getattr(event_cues, "cut_gen", None)
    try:
        cut = gen() if callable(gen) else None
    except Exception:                                    # noqa: BLE001
        cut = None
    return int(STATE.get("stops") or 0), cut, event_walk.stops()


def staff_stopped() -> bool:
    """The red stop (app/event_control_server.py), synchronously before anything it awaits:
    a press still reading its readiness runs nothing (`_run` compares `_stop_gen`), and an
    open live window closes -- its step failed "stopped". True = a live window was open."""
    STATE["stops"] = int(STATE.get("stops") or 0) + 1
    live = _live_mark()
    if live is None:
        return False
    key, mark = live
    _live_close("staff")
    mark.update(state="failed", error="stopped", error_th=LIVE_STOPPED_TH)
    scenes = _scenes()
    if scenes is not None:
        _persist(scenes)
    turnlog.record("event_order", n=mark["at_step"][0], i=mark["at_step"][1], do="cue", ok=False,
                   error="stopped", via="stop")
    return True


# ---- kept across a restart -------------------------------------------------------------------

def state_path() -> Path | None:
    """Next to the walk's run file (data/events/.run/, gitignored). conftest points
    this at nothing: a test must never write the robot's real copy."""
    from app import event_walk

    return event_walk.RUN_DIR / "order.json"


def _digest(scenes: list[dict]) -> str:
    return hashlib.sha256(json.dumps(scenes, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _saved_marks() -> dict:
    return {key: {"state": m["state"], "at": m["at"], "at_step": list(m["at_step"]),
                  "error": m.get("error"), "error_th": m.get("error_th"),
                  # a device step's word on how far it got (venue_devices `hardware`): only on those
                  **({"hardware": m["hardware"]} if m.get("hardware") else {})}
            for key, m in STATE["marks"].items()}


def _persist(scenes: list[dict], *, force: bool = False) -> None:
    """Write `last` + the marks when they changed (atomically: tmp then replace). An
    order nobody has touched writes nothing; `force` (reset) writes even that, over an
    older copy."""
    body = {"last": list(STATE["last"]) if STATE["last"] else None, "marks": _saved_marks()}
    sig = json.dumps(body, ensure_ascii=False, sort_keys=True)
    if sig != STATE.get("seen"):
        # the time of the last thing staff did, kept in memory too (the age rule, `_expire_old`)
        STATE["seen"] = sig
        STATE["changed_at"] = time.monotonic() if (body["last"] or body["marks"]) else None
    path = state_path()
    if path is None:
        return
    if sig == STATE["persisted"] or (not force and STATE["persisted"] is None
                                     and body["last"] is None and not body["marks"]):
        return
    doc = {"about": "the ceremony's running order on the staff phone (app/event_order.py) -- "
                    "where it got to, so a restart does not start it again",
           "digest": _digest(scenes), "saved_at": time.time(), **body}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        STATE["persisted"] = sig
    except OSError:
        logger.exception("event order: could not keep where the order got to")


def _restore_once(scenes: list[dict]) -> None:
    """The first use after a start: where the order got to, if it is this order and
    from this ceremony."""
    if STATE["restored"]:
        return
    STATE["restored"] = True
    path = state_path()
    if path is None:
        return
    from app.config import settings

    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        logger.exception("event order: the kept order could not be read")
        return
    if not isinstance(doc, dict) or doc.get("digest") != _digest(scenes):
        logger.info("event order: the kept order is for another order -- starting at the first step")
        return
    saved = doc.get("saved_at")
    now = time.time()
    if not isinstance(saved, (int, float)) or isinstance(saved, bool) or saved > now + 60:
        # a clock nobody trusts: stamped ahead of now = written by a clock that was ahead, or read
        # by one still behind (a boot before the network set it) -- its age came out negative,
        # "fresh" for as long as the gap, and a rehearsal's order handed to the ceremony (review
        # 7 Nov, A7)
        logger.info("event order: the kept order is dated ahead of this clock -- starting at the first step")
        return
    if now - saved > settings.event_ceremony_max_s:
        if doc.get("last") or doc.get("marks"):
            STATE["cleared"] = {"at": now, "from": float(saved)}     # the page says it was cleared
        return                                   # yesterday's ceremony
    flat = _flat(scenes)
    last = doc.get("last")
    if isinstance(last, list) and len(last) == 2 and tuple(last) in flat:
        STATE["last"] = tuple(last)
    for key, raw in (doc.get("marks") or {}).items():
        if not isinstance(raw, dict) or not isinstance(raw.get("at_step"), list):
            continue
        at_step = tuple(raw["at_step"])
        if at_step not in flat or raw.get("state") not in ("running", "done", "failed", "skipped"):
            continue
        mark = {"state": raw["state"], "at": float(raw.get("at") or 0), "since": 0.0, "at_step": at_step,
                "error": raw.get("error"), "error_th": raw.get("error_th")}
        if raw.get("hardware") in ("ok", "sent", "mock", "failed", "unknown", "manual"):
            mark["hardware"] = raw["hardware"]
        if mark["state"] == "running":
            # nothing is watching it any more: the line, the walk -- whatever it was
            mark.update(state="failed", error="restarted", error_th=ERRORS_TH["restarted"])
        STATE["marks"][key] = mark
    turnlog.record("event_order", n=STATE["last"][0] if STATE["last"] else None,
                   i=STATE["last"][1] if STATE["last"] else None, do=None, ok=True, error=None, via="restore")
    # Not written back now: `saved_at` is the time of the last thing staff did, and a
    # server restarting every hour must not keep yesterday's order alive. The next
    # change writes (the failed marks with it).
    STATE["persisted"] = STATE["seen"] = json.dumps({"last": list(STATE["last"]) if STATE["last"] else None,
                                                     "marks": _saved_marks()}, ensure_ascii=False, sort_keys=True)
    STATE["changed_at"] = time.monotonic() - max(0.0, now - float(saved))


def _expire_old(scenes: list[dict]) -> None:
    """The age rule without a restart (review 7 Nov, B8): the order last touched longer
    ago than EVENT_CEREMONY_MAX_S is a rehearsal's -- cleared, so the real ceremony does
    not start at "ถัดไป: ฉาก 6". Never while a step is running. The page says so."""
    from app.config import settings

    at = STATE.get("changed_at")                     # monotonic: NTP setting the clock after a boot
    if at is None or not (STATE["marks"] or STATE["last"]):   # must not look like hours gone by
        return
    age = time.monotonic() - at
    if age <= settings.event_ceremony_max_s:
        return
    if any(m.get("state") == "running" for m in STATE["marks"].values()):
        return
    reset()
    STATE["restored"] = True
    now = time.time()
    STATE["cleared"] = {"at": now, "from": now - age}
    _persist(scenes, force=True)
    turnlog.record("event_order", n=None, i=None, do=None, ok=True, error=None, via="expired")


# ---- what each mark became -----------------------------------------------------------------

def _cue_runs() -> list[dict]:
    from app import event_cues

    runs = event_cues.STATE.get("runs")
    return list(runs.values()) if isinstance(runs, dict) else []


def _cue_last(cue_id: str) -> dict | None:
    from app import event_cues

    last = event_cues.STATE.get("last")
    entry = last.get(cue_id) if isinstance(last, dict) else None
    return entry if isinstance(entry, dict) else None


def _audible() -> bool:
    """Her voice of a ceremony line still to be heard (event_cues.line_audible): a read
    line's turn is over for the model at its turn_complete, ~20 s before the room has
    heard it (review 7 Nov, A3). A server without the probe = not audible."""
    from app import event_cues

    probe = getattr(event_cues, "line_audible", None)
    try:
        return bool(probe()) if callable(probe) else False
    except Exception:                                    # noqa: BLE001
        return False


#: The big screen's word on a film (app/event_clips.py STATE["phase"]).
_CLIP_GOING = ("opening", "asked")


def _settle_clip(mark: dict, *, warn_only: bool) -> None:
    """A film the step started, from the big screen's own word: running until it plays,
    done then; failed (or, for a line's film, done with a warning) when it did not.
    `clip_seq` = event_clips' seq of that film: moved = stopped or another film."""
    from app import event_clips

    st = event_clips.STATE
    phase, err = st.get("phase"), None
    if st.get("seq") != mark.get("clip_seq"):
        err = "คลิปถูกหยุดก่อนเริ่มเล่น" if phase == "stopped" else "มีคลิปอื่นเปิดมาแทน"
    elif phase in ("playing", "ended"):
        mark["state"] = "done"
        mark.pop("clip_seq", None)
        return
    elif phase in _CLIP_GOING:
        return                                           # the screen has not said yet
    elif phase == "failed":
        err = event_clips.ERRORS_TH.get(st.get("error") or "", event_clips.ERRORS_TH["error"])
    else:
        err = "คลิปไม่ได้เล่น"
    mark.pop("clip_seq", None)
    if warn_only:
        mark.update(state="done", error_th="วิดีโอไม่ขึ้น: " + err)
    else:
        mark.update(state="failed", error="clip", error_th=err)


def _settle(scenes: list[dict]) -> None:
    """A running mark becomes done/failed once its path says so (lazily, here)."""
    from app import event_clips, event_cues, event_walk

    for key, mark in STATE["marks"].items():
        if mark.get("state") != "running":
            continue
        if mark.get("live"):
            state = _live_state()
            if state is None or state.get("cue") != mark["live"]:
                # closed by itself (its own limit) -- or by something else: she no longer listens
                mark.update(state="done", error_th=LIVE_EXPIRED_TH)
                _advance(scenes, *mark["at_step"])
        elif mark.get("cue"):
            if mark.get("clip_seq") is not None:
                _settle_clip(mark, warn_only=True)       # the line is said; its film is going up
                continue
            if (mark.get("pending") or any(r.get("id") == mark["cue"] for r in _cue_runs())
                    or _audible()):
                continue
            last = _cue_last(mark["cue"])
            if last is not None and float(last.get("at") or 0) >= mark["at"] - 1.0:
                if last.get("ok"):
                    mark["state"] = "done"
                    clip = last.get("clip")
                    if isinstance(clip, dict):
                        # the line's film (s8_story_video), from the cue's own row (B4)
                        film = clip.get("id") or (event_script.cue(mark["cue"]) or {}).get("clip")
                        if not clip.get("ok"):
                            mark["error_th"] = "วิดีโอไม่ขึ้น: %s" % (clip.get("error_th") or clip.get("error")
                                                                      or ERRORS_TH["error"])
                        elif film and event_clips.STATE.get("clip") != film:
                            mark["error_th"] = "วิดีโอไม่ขึ้น: มีคลิปอื่นเปิดมาแทน"
                        else:
                            # cued: running until the big screen says it plays (or failed)
                            mark.update(state="running", clip_seq=event_clips.STATE.get("seq"))
                            _settle_clip(mark, warn_only=True)
                else:
                    mark.update(state="failed", error=last.get("error"),
                                error_th=event_cues.ERRORS_TH.get(last.get("error") or "", ERRORS_TH["error"]))
            else:
                mark["state"] = "done"      # it was accepted and nothing is saying it any more
        elif mark.get("clip_seq") is not None:
            _settle_clip(mark, warn_only=False)
        elif mark.get("tour") is not None:
            # the ceremony's opening (app/event_tour.py): running until its card ends, done when it went as planned
            # (the whole round, or all the recorded spots allowed -- its note says which), failed where it stopped
            from app import event_tour

            result = event_tour.ceremony_result(mark["tour"])
            if result is not None:
                ok, note = result
                if ok:
                    mark.update(state="done", error_th=note)
                else:
                    mark.update(state="failed", error="opening", error_th=note or ERRORS_TH["error"])
        elif mark.get("run"):
            run = event_walk.current()
            if run is None or run.id != mark["run"]:
                mark.update(state="failed", error="replaced", error_th="มีการเดินอื่นมาแทน")
            elif run.state == "arrived":
                mark["state"] = "done"
            elif run.state in ("stopped", "failed", "interrupted"):
                mark.update(state="failed", error=run.reason, error_th=run.view().get("reason_th"))
    _persist(scenes)


def _running(scenes: list[dict]) -> tuple[int, int] | None:
    """The step of the order still running, the latest pressed first."""
    found = None
    for key, mark in STATE["marks"].items():
        if mark.get("state") == "running" and (found is None or mark["since"] >= found[1]["since"]):
            found = (key, mark)
    return None if found is None else tuple(found[1]["at_step"])


def _line_busy(*, tail: bool = True) -> bool:
    """A ceremony line is being said or waiting to be -- one of the order's, or one
    pressed on /ceremony/cue (event_cues' own runs) -- or still being HEARD: her voice of a
    read line plays on ~20 s past the turn the model ended (review 7 Nov, A3).

    `tail=False` is a chained line's press alone (`_chain_watch`): the line before it is over on
    the server, its mark done, and only its last seconds still play -- event_cues itself waits them
    out before the next line's first word (`_until_quiet`: the page's own word on her voice for a
    recording; the tail with its slack for a reading). Everything else still counts: a running
    line of the order, any event_cues run, and a press still in its first awaits (`entering`)."""
    if any(m.get("state") == "running" and m.get("cue") and m.get("clip_seq") is None
           for m in STATE["marks"].values()):
        return True
    if _cue_runs():
        return True
    if not tail:
        from app import event_cues

        return bool(event_cues.STATE.get("entering"))
    return _audible()


# ---- readiness: the real gates, asked without pressing ---------------------------------------

async def _prepare_films() -> None:
    try:
        from app import event_clips

        await event_clips.prepare()
    except Exception:                                    # noqa: BLE001 -- a film fetched late still plays
        logger.exception("event order: the films ahead of card 2")


def _clip_why(clip_id: str | None) -> str | None:
    """The order's film step: plays only on a hall page already up -- the order never opens the big screen itself
    (owner 26 Nov "ห้ามเปิดจอใหญ่"; `_dispatch` passes open_screen=False, the same gate as here)."""
    from app import event_clips, face_mirror

    clip = event_clips.table().get(clip_id or "")
    if clip is None:
        return event_clips.ERRORS_TH["no_clip"]
    if not clip["has_file"]:
        return event_clips.ERRORS_TH["no_file"]
    if not face_mirror.hall_up():
        return event_clips.ERRORS_TH["no_hall_page"]
    return None


def _cut(text: str) -> str:
    """The head of a line for a button: LABEL_CHARS, never splitting a vowel or a tone
    mark from its letter."""
    if len(text) <= LABEL_CHARS:
        return text
    end = LABEL_CHARS
    while end < len(text) and unicodedata.category(text[end]) == "Mn":
        end += 1
    return text[:end].rstrip() + "…"


#: A cue's content problems the staff can read, the rest by code.
_CUE_PROBLEMS_TH = {
    "empty": "ยังไม่มีบท (รอเนื้อหา)",
    "clip_missing": "ยังไม่มีไฟล์วิดีโอของบทนี้ (data/events/clips/)",
    "clip_unknown": "ไม่พบวิดีโอของบทนี้ในไฟล์งาน",
}


def _cue_view(step: dict, ctx: dict) -> dict:
    """A cue step from event_cues' own row for it -- its content checks were made in a
    thread and cached there (`event_cues.snapshot`), and nothing here repeats them: no
    row yet = "กำลังตรวจบท…", never a check on the loop."""
    from app import event_cues

    cue_id = step["cue"]
    c = ctx["cues"].get(cue_id)
    row = ctx["cue_rows"].get(cue_id)
    out = {"line_th": None, "voice": None, "ready": False, "why_th": None, "show_th": None,
           "label": "Emma: %s" % cue_id}
    if c is None:
        out["why_th"] = ERRORS_TH["bad_step"] + ": ไม่พบบท %s" % cue_id
        return out
    if c.get("th"):
        out["line_th"] = c["th"]
        if (row or {}).get("speak") == "en" and c.get("en"):
            out["line_en"] = c["en"]             # what she SAYS; line_th is the screen's subtitle
        out["label"] = "Emma: «%s»" % _cut(c["th"])
        recorded = bool(row and row.get("recorded") and row.get("voice_approved"))
        out["voice"] = "recorded" if recorded else "read"
    elif c.get("live_th"):
        # her live window (event_host.live_open): the brief reaches the model now, so it is
        # approved and checked like a line, and she answers on the robot face's call
        out.update(voice="live", label="Emma ตอบสด: %s" % cue_id)
    else:
        out["label"] = "Emma: %s (ยังไม่มีบท)" % cue_id
    live = bool(not c.get("th") and c.get("live_th"))
    why = None
    if live and _live_api("live_open") is None:
        why = ERRORS_TH["no_live"]
    elif row is None:
        why = ERRORS_TH["checking"]
    else:
        problems = list(row.get("problems") or [])
        if problems:
            named = [_CUE_PROBLEMS_TH[p] for p in problems if p in _CUE_PROBLEMS_TH]
            why = " · ".join(named) if named else "%s (%s)" % (event_cues.ERRORS_TH["problems"],
                                                              ", ".join(problems[:3]))
        elif not c.get("th") and not live:
            why = _CUE_PROBLEMS_TH["empty"]
        elif not row.get("approved"):
            why = event_cues.ERRORS_TH["not_approved"]
        elif not ctx["call"]:
            why = event_cues.ERRORS_TH["no_call"]
        elif ctx["quiet"]:
            why = event_cues.ERRORS_TH["quiet"]          # what event_cues.play would answer
        elif c.get("clip") and not ctx["screens"]:
            # the line's film (s8_story_video) goes to the big screen after it: no screen = the
            # line is said and the film never comes (review 7 Nov, B4) -- the file is checked
            # by the cue's own problems (clip_missing)
            from app import event_clips

            why = "วิดีโอหลังบท: " + event_clips.ERRORS_TH["no_screen"]
    out["ready"] = why is None
    out["why_th"] = why
    show = step.get("show")
    if show:
        out["show_th"] = "ภาพ: %s" % ctx["story_names"].get(show, show)
        warn = None
        if ctx["stories"] is None:
            warn = "ภาพไม่ขึ้น: เรื่องเล่าปิดอยู่บนเครื่องนี้ (STORIES_ENABLED)"
        elif show not in ctx["stories"]:
            warn = "ภาพไม่ขึ้น: เรื่อง %s ยังไม่พร้อมหรือยังไม่อนุมัติ" % show
        if warn:
            out["why_th"] = warn if why is None else why + " · " + warn
    return out


def _view(step: dict, ctx: dict) -> dict:
    """{ready, why_th, label, line_th, show_th, voice} for one step."""
    from app import event_walk, robot_body
    from app import robot_contracts as rc

    do = step["do"]
    out = {"ready": True, "why_th": None, "label": None, "line_th": None, "show_th": None, "voice": None}
    doc = ctx["event"]
    if do is None:
        out.update(ready=False, why_th=ERRORS_TH["bad_step"] + " (do)", label="?")
    elif do == "screen":
        want = step.get("screen")
        out["label"] = {"open": "เปิดจอใหญ่", "close": "ปิดจอใหญ่"}.get(want or "", "จอใหญ่: %s" % want)
        if want not in ("open", "close"):
            out.update(ready=False, why_th=ERRORS_TH["bad_step"] + ": จอ %s" % want)
        elif not ctx["screens"]:
            out.update(ready=False, why_th=SCREEN_UNSET_TH)
    elif do == "handoff":
        out["label"] = "เปิดแอป Emma Event" if step.get("to") == "event" else "เปิดแอป %s" % step.get("to")
        if step.get("to") != "event":
            out.update(ready=False, why_th=ERRORS_TH["bad_step"] + ": แอป %s" % step.get("to"))
        else:
            from app import ceremony

            if ceremony.net_down():                      # (ceremony.handoff refuses the same: card 6 in an outage)
                out.update(ready=False, why_th=ceremony.NET_DOWN_HANDOFF_TH)
    elif do == "walk":
        from app import event_host
        from app.config import settings

        spot = (doc.get("spots") or {}).get(step["spot"])
        out["label"] = "เดินไป%s" % (spot["name_th"] if spot else step["spot"])
        why = []
        if spot is None:
            why.append(ERRORS_TH["bad_step"] + ": ไม่พบจุด %s" % step["spot"])
        if not settings.event_walk_enabled:
            why.append(event_walk.REASONS_TH["disabled"])
        if spot is not None and event_host.spot_steps(spot) is None:
            why.append(event_walk.REASONS_TH["no_steps"] + " — บันทึกที่หน้างานด้วยปุ่ม 'บันทึกตำแหน่งตอนนี้'")
        from app import event_box

        if event_box.held():
            why.append(event_walk.REASONS_TH["in_box"])  # event_walk.start refuses it (third review, 23 Nov)
        elif _opening_unpressed():
            why.append(BEFORE_OPENING_TH)
        if not why and ctx["latched"]:
            why.append(LATCHED_TH)                       # the app refuses it for 60 s (review 7 Nov, A6)
        if why:
            out.update(ready=False, why_th=" · ".join(why))
    elif do == "body":
        out["label"] = "ท่า: %s" % rc.BODY_LABELS.get(step["action"] or "", step["action"])
        why = robot_body.staff_ready(step["action"] or "")
        if why:
            out.update(ready=False, why_th=robot_body.staff_reason_th(why))
        elif ctx["latched"]:
            # after a red stop the robot answers "latched" for 60 s: it showed ready and failed
            # when pressed (review 7 Nov, A6). robot_arm.armed() is the server's own latch, not this
            out.update(ready=False, why_th=LATCHED_TH)
    elif do == "cue":
        cue = _cue_view(step, ctx)
        out.update(ready=cue["ready"], why_th=cue["why_th"], label=cue["label"], line_th=cue["line_th"],
                   show_th=cue["show_th"], voice=cue["voice"])
        if cue.get("line_en"):
            out["line_en"] = cue["line_en"]
    elif do == "clip":
        clip = (doc.get("clips") or {}).get(step["clip"] or "")
        out["label"] = "คลิป: %s" % (clip["title_th"] if clip else step["clip"])
        why = _clip_why(step["clip"])
        if why:
            out.update(ready=False, why_th=why)
    elif do == "device":
        from app import venue_devices

        out["label"] = venue_devices.step_label(step.get("device"), step.get("action"))
        why = venue_devices.why_not(step.get("device"), step.get("action"))
        if why:
            out.update(ready=False, why_th=why)
        else:
            # pressable, and still worth a word: a rehearsal's dry run, the last command that failed,
            # the morning check that could not reach it (files and memory only: never the network)
            out["why_th"] = venue_devices.warning(step.get("device"))
    elif do == "globe":
        out["label"] = "คลิปลูกโลก + เสียงในห้อง (คุณมิกิวางมือแล้ว)"
        why = _globe_why()
        if why:
            out.update(ready=False, why_th=why)
    elif do == "follow":
        # card 2: the whole ceremony live (app/ceremony_follow.py) -- its own gates (cue-only call, a host file)
        from app import ceremony_follow

        out["label"] = "คุยสดกับคุณมิกิ (การ์ด 2)"
        why = ceremony_follow.start_refusal()
        if why:
            out.update(ready=False, why_th=why)
        else:
            # pressable, and said (log review 28 Nov: on the robot's array card 2 played 1 of 16 lines right, on the
            # collar 17 of 19): Android read the array at boot -- MIC_CARD_STATUS, app/mic_card.py. Never a refusal.
            from app import mic_card

            out["why_th"] = mic_card.warning_th()
    elif do == "manual":
        out["label"] = "ทำเอง"
        if step.get("in_box"):
            from app import event_host

            # refused now (she walks, the opening runs, she is partly out): said before the press, not after
            why = event_host.box_arm_refusal()
            if why is not None:
                out.update(ready=False, why_th=why["error_th"])
    elif do == "opening":
        # card 1 as the ceremony's first step (owner 23 Nov, app/event_tour.py): ready on its own gates; what it
        # will do, what it will not, and its last press's progress ride with the step (`opening`)
        from app import event_tour

        out["label"] = "เปิดตัว (การ์ด 1)"
        opening = event_tour.ceremony_view(step.get("scene"), ctx.get("opening"),
                                           without_screen=bool(ctx.get("without_screen")),
                                           hand_press=bool(ctx.get("hand_press")))
        out["opening"] = opening
        why = [opening["why_th"]] if opening["why_th"] else []
        if not why and ctx["latched"]:
            why.append(LATCHED_TH)
        if ctx["latched"] or not ctx.get("ceremony_app"):
            out["opening"] = {**opening, "ready_without_screen": False}
        if why:
            out.update(ready=False, why_th=" · ".join(why))
        elif opening["warn_th"]:
            out["why_th"] = " · ".join(opening["warn_th"])  # pressable: a warning, at full strength on the page
    if do not in ("manual", "device", "opening") and ctx.get("opening_running"):
        # the opening walks, waves and shakes hands by itself: nothing else of the order goes in the middle of it
        out.update(ready=False, why_th=ERRORS_TH["opening"])
    if do != "manual" and not ctx.get("ceremony_app"):
        # every press but a tick is the ceremony app's (owner 9 Nov, "ไม่งั้นจะปนกัน"): said first,
        # it is what staff fix first -- the step's own reasons after it
        why = ERRORS_TH["not_ceremony_app"]
        out.update(ready=False, why_th=why + (" · " + out["why_th"] if out["why_th"] else ""))
    return out


def _static_now() -> dict:
    """In a thread: the stories catalog (every asset's stat, ~7 ms a call measured)."""
    from app import stories
    from app.config import settings

    offered = None
    names: dict[str, str] = {}
    try:
        catalog = stories.load_catalog()
        for story in (catalog or {}).get("stories") or []:
            if isinstance(story, dict) and story.get("id"):
                asks = story.get("questions_th") or []
                names[story["id"]] = ("%s (%s)" % (story["id"], asks[0])) if asks else story["id"]
        if settings.stories_enabled:
            offered = set(stories.available(catalog))
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the stories")
    return {"stories": offered, "story_names": names}


async def _static() -> dict:
    from app.config import settings

    now = time.monotonic()
    key = bool(settings.stories_enabled)
    if _STATIC["value"] is None or _STATIC["key"] != key or now - _STATIC["at"] >= STATIC_TTL_S:
        value = await asyncio.to_thread(_static_now)
        _STATIC.update(at=now, key=key, value=value)
    return _STATIC["value"]


def _quiet() -> bool:
    from app import event_cues

    probe = getattr(event_cues, "_quiet", None)
    try:
        return bool(probe()) if callable(probe) else False
    except Exception:                                    # noqa: BLE001 -- a probe that fails is "not quiet"
        return False


async def _context() -> dict:
    """What every step's readiness reads, once per snapshot. The two costly sources run
    in threads and are cached on their own (the cue rows in event_cues, the stories
    here); the rest is stat-cached files and module state."""
    from app import event_cues, event_host, room_screens

    try:
        cue_snap = await event_cues.snapshot()
    except Exception:                                    # noqa: BLE001 -- the order still shows
        logger.exception("event order: the cue rows")
        cue_snap = {"cues": [], "call": event_cues._live_call() is not None}
    static = await _static()
    script = event_script.load()
    opening = None
    # (this module's own `next` is the phone's "ถัดไป": no builtin next() here)
    scene_id = None
    for sc in _scenes() or []:
        for st in sc["steps"]:
            if st.get("do") == "opening" and scene_id is None:
                scene_id = st.get("scene")
    if scene_id is not None:
        from app import event_tour

        try:
            opening = await event_tour.ceremony_context(scene_id)   # the recorded line, the screen: in a thread
        except Exception:                                # noqa: BLE001 -- the order still shows
            logger.exception("event order: the opening's readiness")
    from app import event_tour

    return {"opening": opening, "opening_running": event_tour.ceremony_running(), "event": event_host.load() or {},
            "cues": {c["id"]: c for c in event_script.cues(script)},
            "cue_rows": {r["id"]: r for r in cue_snap.get("cues") or [] if isinstance(r, dict)},
            "call": bool(cue_snap.get("call")), "quiet": _quiet(),
            "stories": static["stories"], "story_names": static["story_names"],
            "screens": room_screens.offered(), "latched": _app_latched(),
            "ceremony_app": _ceremony_app()}


async def snapshot() -> dict | None:
    """The `order` object of GET /ceremony/state; None = the script has no order."""
    scenes = _scenes()
    if scenes is None:
        return None
    _restore_once(scenes)
    _expire_old(scenes)
    _settle(scenes)
    ctx = await _context()
    chains = _chain_views(scenes)
    box_of = _box_of_m(scenes)
    out = []
    for sc in scenes:
        if sc["n"] is None:
            continue
        steps = []
        prev = None
        for st in sc["steps"]:
            try:
                view = _view(st, ctx)
            except Exception:                            # noqa: BLE001 -- one bad step, not a dead page
                logger.exception("event order: step %s.%s", sc["n"], st["i"])
                view = {"ready": False, "why_th": ERRORS_TH["error"], "label": None,
                        "line_th": None, "show_th": None, "voice": None}
            mark = STATE["marks"].get(_key(sc["n"], st["i"]))
            if mark is not None and mark.get("state") == "running" and mark.get("live"):
                # her window is open: closing it is always possible (a call dropped mid-answer
                # must not leave a step nobody can end)
                view = {**view, "ready": True, "why_th": None}
            # a screen step says which way (the page's "เปิดจอใหญ่" / "ปิดจอใหญ่" hint)
            screen = {"screen": st.get("screen")} if st["do"] == "screen" else {}
            note_th = st["note_th"]
            if st["do"] == "manual" and prev is not None and _is_device(prev):
                # the tick that confirms a device step in use (a device step is in `scenes` only then):
                # the file's note says "หุ่นไม่ได้คุมไฟ" -- now it does, and the tick is still the proof
                from app import venue_devices

                note_th = venue_devices.confirm_note_th(prev.get("device"), prev.get("action"))
            box = {}
            if st["do"] == "manual" and st.get("in_box"):
                # what the tick does, with the walk it arms (third review, 23 Nov: ONE walk out of X m)
                from app import event_box

                box = {"in_box": True, "box_th": event_box.tick_th(box_of)}
                note_th = (note_th + " · " if note_th else "") + box["box_th"]
            prev = st
            # a step of a chained pair (the joke's set-up, its punchline) says so -- only those
            chain = {"chain": chains[(sc["n"], st["i"])]} if (sc["n"], st["i"]) in chains else {}
            steps.append({"i": st["i"], "do": st["do"] or "manual", **screen, **chain, **box,
                          **({"cue": st["cue"]} if st.get("do") == "cue" and st.get("cue") else {}),
                          "label_th": st["label_th"] or view["label"] or "?",
                          "note_th": note_th, "line_th": view["line_th"], "show_th": view["show_th"],
                          **({"line_en": view["line_en"]} if view.get("line_en") else {}),
                          "voice": view["voice"], "ready": bool(view["ready"]), "why_th": view["why_th"],
                          # the ceremony's opening: what one press does, its screen, its last press's progress
                          **({"opening": view["opening"]} if view.get("opening") else {}),
                          "mark": None if mark is None else {"state": mark["state"],
                                                             "error_th": mark.get("error_th"),
                                                             "at": mark["at"],
                                                             "live": bool(mark.get("live")),
                                                             # running on the big screen's word: a
                                                             # clip step, or a line's film after it
                                                             "film": mark.get("clip_seq") is not None,
                                                             # a device step: how far it got
                                                             **({"hardware": mark["hardware"]}
                                                                if mark.get("hardware") else {})}})
        out.append({"n": sc["n"], "title_th": sc["title_th"], "steps": steps})
    _mark_closing(out)
    _mark_lights_confirms(out)
    last = STATE["last"]
    nxt = _target(scenes)
    running = _running(scenes)
    return {"scenes": out, "last": list(last) if last else None,
            "next": list(nxt) if nxt else None, "running": list(running) if running else None,
            # the end of the order is said, not just a button gone (review 7 Nov, B8)
            "finished": nxt is None and last is not None,
            # the red stops so far: card 1's two-part press stops itself when one came between its halves (review 26 Nov)
            "stops": int(STATE.get("stops") or 0),
            "live": _live_view(), "cleared_th": _cleared_th()}


def _mark_closing(out: list[dict]) -> None:
    """The ceremony's closing line in the snapshot (`closes`: the order's last cue step when it is one staff press --
    ceremony_follow.closing_at's own rule): the page takes two taps for it out of its turn (review 26 Nov). Never raises."""
    try:
        from app import ceremony_follow

        last = None
        for sc in out:
            for st in sc["steps"]:
                if st.get("do") == "cue" and st.get("cue"):
                    last = st
        if last is not None and (ceremony_follow.lines().get(last["cue"]) or {"kind": "manual"})["kind"] == "manual":
            last["closes"] = True
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the closing line")


def _mark_lights_confirms(out: list[dict]) -> None:
    """The "…are off/on" lines card 2 says by itself once the switches read back (`_lights_confirm`) -- `after_lights`
    in the snapshot, so the cards page does not tell staff they must press it. Only where the robot switches that
    moment's lights (CEREMONY_LIGHTS set for it): elsewhere they are still the staff's. Never raises."""
    try:
        from app import event_tour

        plan = event_tour.lights_plan()
        said = set()
        for cue_id, moment in LIGHTS_CUES.items():
            confirm = _confirm_after(cue_id) if moment in plan else None
            if confirm is not None:
                said.add((confirm["n"], confirm["i"]))
        for sc in out:
            for st in sc["steps"]:
                if (sc["n"], st["i"]) in said:
                    st["after_lights"] = True
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the lines said after the lights")


def _opening_unpressed() -> bool:
    """The order has an opening step (card 1) that was never pressed, skipped or run in this order: no mark at all.
    Never raises (unknown = False: the walk's other gates stand)."""
    try:
        for sc in _scenes() or []:
            for st in sc.get("steps") or []:
                if st.get("do") == "opening" and STATE["marks"].get(_key(sc["n"], st["i"])) is None:
                    return True
        return False
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: was the opening pressed")
        return False


def _box_of_m(scenes: list[dict]) -> float | None:
    """The opening's walk out of the box, in metres (its scene's forward_m) -- what the in-box tick arms."""
    from app import event_host

    for sc in scenes:
        for st in sc["steps"]:
            if st.get("do") == "opening":
                scene = event_host.scene(st["scene"]) if st.get("scene") else None
                return (scene or {}).get("forward_m")
    return None


def _target(scenes: list[dict]) -> tuple[int, int] | None:
    """What "ถัดไป" does now: close her open live window, else the step after `last` -- but a joke's
    set-up that was not said whole while "ถัดไป" would stand on its punchline: the set-up again
    (`_chain_redo`; its punchline then follows by itself)."""
    live = _live_mark()
    if live is not None:
        return tuple(live[1]["at_step"])
    after = _after(scenes, STATE["last"])
    redo = _chain_redo()
    if redo is not None and after == redo[1]:
        return redo[0]
    return after


def _chain_redo() -> tuple[tuple[int, int], tuple[int, int]] | None:
    """(set-up, punchline) of a chain whose set-up was not said whole (review 23 Nov: "ถัดไป" ("ตามลำดับ")
    stood on the punchline -- one tap, a punchline with no set-up), while nothing has happened to the
    pair since: the set-up's mark is still the one that failed, the punchline not pressed nor skipped
    after it. A set-up pressed again or skipped retires the chain (`_run`, `skip`)."""
    chain = STATE.get("chain")
    if not chain or chain.get("state") != "missed" or chain.get("why") != "lead_failed":
        return None
    lead, follow, mark = chain["lead"], chain["follow"], chain.get("mark")
    if mark is None or STATE["marks"].get(_key(*lead)) is not mark:
        return None
    taken = STATE["marks"].get(_key(*follow))
    if taken is not None and taken.get("since", 0.0) >= mark.get("since", 0.0):
        return None
    return lead, follow


def _live_view() -> dict | None:
    """The open live window for the page: its step and when it closes by itself (`until`,
    event_host's wall clock -- the page counts down against GET /ceremony/state's
    `server_time`: a value that changed every second would rebuild the order every poll)."""
    live = _live_mark()
    if live is None:
        return None
    until = (_live_state() or {}).get("until")
    ok = isinstance(until, (int, float)) and not isinstance(until, bool)
    return {"n": live[1]["at_step"][0], "i": live[1]["at_step"][1], "until": until if ok else None}


def _cleared_th() -> str | None:
    """Until the next press: the old progress the age rule cleared (staff who rehearsed in
    the morning see why the order is back at step 1)."""
    from app.config import settings

    cleared = STATE.get("cleared")
    if not cleared:
        return None
    limit = max(1, int(round(settings.event_ceremony_max_s / 3600.0)))
    when = ("เมื่อ %s" % time.strftime("%H:%M", time.localtime(cleared["from"]))
            if cleared["at"] - cleared["from"] < 20 * 3600 else "เมื่อวานหรือก่อนนั้น")
    return "ล้างความคืบหน้าเก่าแล้ว (กดครั้งล่าสุด%s — เก่าเกิน %d ชั่วโมง) เริ่มจากขั้นแรก" % (when, limit)


# ---- the press ---------------------------------------------------------------------------

def _refused(error: str, n=None, i=None, why_th: str | None = None) -> dict:
    out = {"ok": False, "error": error, "error_th": why_th or ERRORS_TH.get(error, ERRORS_TH["error"])}
    if n is not None:
        out.update(n=n, i=i)
    return out


def _log(n, i, do, ok: bool, error: str | None, via: str) -> None:
    turnlog.record("event_order", n=n, i=i, do=do, ok=ok, error=error, via=via)


async def _play_cue(cue_id: str, show: str | None) -> dict:
    """event_cues.play, with `show` only when the step has one -- and only when this
    event_cues takes it (it is being added alongside; without it, the line alone). A line that says the lobby
    lights change switches them once it has started (`_lights_for_cue`)."""
    from app import event_cues

    if show:
        try:
            takes_show = "show" in inspect.signature(event_cues.play).parameters
        except (TypeError, ValueError):
            takes_show = False
        if takes_show:
            result = await event_cues.play(cue_id, by="staff", show=show)
        else:
            result = await event_cues.play(cue_id, by="staff")
            result = {**result, "show": {"ok": False, "error": "unsupported",
                                         "error_th": "เครื่องนี้ยังขึ้นภาพพร้อมบทไม่ได้"}}
    else:
        result = await event_cues.play(cue_id, by="staff")
    if isinstance(result, dict) and result.get("ok"):
        _lights_for_cue(cue_id)
        _curtains_for_cue(cue_id)
    return result


#: Scene 8's lines that SAY the lobby lights change (owner 26 Nov ~01:30, after a stand-in Khun Miki asked her to: "อยากให้
#: เชื่อมตอนคุย ไม่เห็นปิดเปิดไฟได้" -- she said "Turning off the lobby lights now" and nothing switched). The lights go once
#: her line has started (pressed or played by card 2's follow: both come through `_play_cue`), never before it and
#: never when it was refused; the moments are CEREMONY_LIGHTS' own (robot.env lobby_off / lobby_on, event_tour.lights_now).
LIGHTS_CUES = {"s08_l06": "lobby_off", "s08_l10": "lobby_on"}
_lights_tasks: set = set()
#: cue -> (the order's gen, the lights' state) once its switches answered at all ("done" / "partial"): the room is as the
#: line said even when the line itself was cut after (review 26 Nov: a red stop settled s08_l06 "failed" with the lobby
#: dark, and "turn the lights back on" was then refused as too early -- ceremony_follow._too_early reads this too)
LIGHTS_RAN: dict = {}


def _lights_for_cue(cue_id: str) -> bool:
    """The lights of a scene-8 line, in the background (her line is not held for them). True = sent."""
    moment = LIGHTS_CUES.get(str(cue_id))
    if not moment:
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    task = loop.create_task(_lights_then_tick(str(cue_id), moment))
    _lights_tasks.add(task)
    task.add_done_callback(_lights_tasks.discard)
    return True


#: Scene 8's curtains (owner 26 Nov ~17:51, through the walking chat: "ในฉาก 8 ("The curtains are open.") มิกิ ก็ทำตามเลย
#: เหมือนไฟ" -- then ~18:45, on "The curtains are open." 35 s later: "มันนานไปไหม ก็บอกม่านกำลังเปิด ... แล้วก็ปล่อยมันทำงาน
#: หุ่นก็กลับมาคุยต่อเหมือนเดิม"): once "Opening the lobby curtains now" has started, both curtains are sent open
#: (event_tour.curtains_now: RF through the venue's Broadlink with its own Config -- VENUE_DEVICES stays off, so the order's
#: device step stays hidden and card 2's pointer is not held by it), and the staff's confirm tick and "The curtains are
#: open." are TAKEN at once, unsaid: her line already says they are opening, the curtains run on their own (~20-35 s), and
#: card 2 goes on with his next question. A curtain that sent nothing (or a fresh order meanwhile) = the tick and the line
#: stay staff's, as rehearsed. Only where this machine can send them (`event_tour.curtains_ready`).
#: ...and closed again (owner 30 Nov evening, after both shows of the day: "เพิ่มปิดม่านมาด้วย เพราะในบทวันนี้เขามีสั่งแต่เรา
#: ไม่มีบทตอบ" -- Khun Miki asked her to close them ~25-30 s after "Opening ..." and she answered live that she could not):
#: "Closing the lobby curtains now" (s08_curtain_close, after s08_l16) sends both closed the same way. No staff tick and
#: no "...are closed" line follow it (the script has none; a tick nobody presses would hold his Story question where the
#: script is not read past): `_confirm_after` / `_tick_after` find nothing, nothing is taken.
CURTAIN_CUES = {"s08_l14": "open", "s08_curtain_close": "close"}
#: cue -> (the order's gen, "sent") once both curtains went out
CURTAINS_RAN: dict = {}


def _curtains_ready() -> bool:
    try:
        from app import event_tour

        return bool(event_tour.curtains_ready())
    except Exception:                                    # noqa: BLE001
        return False


def _curtains_for_cue(cue_id: str) -> bool:
    """The curtains of a scene-8 line, in the background (her line is not held for them). True = started."""
    want = CURTAIN_CUES.get(str(cue_id))
    if not want or not _curtains_ready():
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    task = loop.create_task(_curtains_then_tick(str(cue_id), want))
    _lights_tasks.add(task)
    task.add_done_callback(_lights_tasks.discard)
    return True


async def _curtains_then_tick(cue_id: str, want: str) -> None:
    """Both curtains sent: the confirm tick and the "…are open" line after her line are taken at once, unsaid (the owner's
    18:45 word: she goes on talking). A curtain that sent nothing, or a fresh order meanwhile = both stay staff's. Never
    raises."""
    gen = STATE["gen"]
    try:
        from app import event_tour

        res = await event_tour.curtains_now(want, by="scene8") or {}
        ok = bool(res.get("ok"))
        turnlog.record("ceremony_curtains", cue=cue_id, want=want, ok=ok, done=res.get("done"), of=res.get("of"))
        if not ok or STATE["gen"] != gen:
            return
        CURTAINS_RAN[cue_id] = (gen, "sent")
        confirm = _confirm_after(cue_id)
        if confirm is not None:
            taken = list(confirm.get("ticks") or []) + [(confirm["n"], confirm["i"])]
        else:
            at = _tick_after(cue_id)
            taken = [at] if at is not None else []
        for n, i in taken:
            await mark_shown(n, i, via="curtains")
    except Exception:                                    # noqa: BLE001 -- the curtains never end the ceremony
        logger.exception("event order: the curtains of %s", cue_id)


def _tick_after(cue_id: str):
    """The staff's confirm tick that follows that line in its scene ("ดับแล้ว" / "สว่างแล้ว"): (n, i), or None."""
    scenes = _scenes()
    for sc in scenes or []:
        steps = sc.get("steps") or []
        for k, st in enumerate(steps):
            if st.get("do") == "cue" and st.get("cue") == cue_id:
                for later in steps[k + 1:]:
                    if _tick(later) and not later.get("in_box"):
                        return sc["n"], later["i"]
                    if later.get("do") == "cue":
                        return None                       # (the next line came first: no tick of its own)
                return None
    return None


def lights_ran(cue_id: str) -> bool:
    """That line's lights switched (some or all read back) in this order (`LIGHTS_RAN`). Never raises."""
    got = LIGHTS_RAN.get(str(cue_id))
    return bool(got) and got[0] == STATE.get("gen")


def curtains_ran(cue_id: str) -> bool:
    """That line's curtains were sent (both) in this order (`CURTAINS_RAN`) -- even when the line itself was cut after
    (a red stop during "Opening ..." leaves s08_l14 "failed" with the curtains open: his "close the curtains" is not too
    early then -- the independent review of 30 Nov evening, the lights' 26 Nov case again). Never raises."""
    got = CURTAINS_RAN.get(str(cue_id))
    return bool(got) and got[0] == STATE.get("gen")


async def _lights_then_tick(cue_id: str, moment: str) -> None:
    """The switches, then the confirm tick when EVERY switch read back as asked ("done") -- so the "…เรียบร้อยแล้วค่ะ" line
    after it may follow. Anything else (a switch that did not answer, "sent" without a read-back) leaves the tick to
    staff, as before. Never raises."""
    gen = STATE["gen"]
    stops = _stop_gen()
    try:
        from app import event_tour

        res = await event_tour.lights_now(moment)
        state = (res or {}).get("state")
        if state in ("done", "partial"):
            LIGHTS_RAN[cue_id] = (gen, state)
        # "เริ่มลำดับใหม่" during the up-to-3.5 s wait: the fresh order is not ticked (it would start at scene 8)
        at = _tick_after(cue_id) if state == "done" and STATE["gen"] == gen else None
        # (its own event name: every "event_order" row is one press's, read by n/i/via -- review 26 Nov)
        turnlog.record("ceremony_lights", cue=cue_id, moment=moment, state=state,
                       done=(res or {}).get("done"), of=(res or {}).get("of"), tick=list(at) if at else None)
        if at is not None:
            await mark_shown(at[0], at[1], via="lights")
        if state == "done" and STATE["gen"] == gen:
            # every switch read back as asked: card 2 says so by itself once her line is over (`_lights_confirm`)
            task = asyncio.get_running_loop().create_task(_lights_confirm(cue_id, gen, stops))
            _lights_tasks.add(task)
            task.add_done_callback(_lights_tasks.discard)
    except Exception:                                    # noqa: BLE001 -- the lights never end the ceremony
        logger.exception("event order: the lights of %s", cue_id)


def _confirm_after(cue_id: str) -> dict | None:
    """The line that says a lights line came true -- "The lobby lights are off." after "Turning off the lobby lights
    now." -- in its scene: the first line after it, when that line is one Khun Miki never asks for (host.json `manual`;
    with no host file: one past a confirm tick), with the confirm ticks between. {"n", "i", "cue", "show", "ticks":
    [(n, i)]}; None = no such line (the next line is his to ask, or none). Never raises."""
    try:
        from app import ceremony_follow

        kinds = ceremony_follow.lines()
        for sc in _scenes() or []:
            steps = sc.get("steps") or []
            for k, st in enumerate(steps):
                if st.get("do") != "cue" or st.get("cue") != cue_id:
                    continue
                ticks: list = []
                for later in steps[k + 1:]:
                    if later.get("do") == "cue":
                        kind = (kinds.get(later.get("cue")) or {}).get("kind")
                        if _is_live(later) or not (kind == "manual" if kinds else ticks):
                            return None
                        return {"n": sc["n"], "i": later["i"], "cue": later["cue"], "show": later.get("show"),
                                "ticks": ticks}
                    if _tick(later) and not later.get("in_box"):
                        ticks.append((sc["n"], later["i"]))
                return None
        return None
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the line after %s", cue_id)
        return None


async def _lights_already(cue_id: str) -> dict | None:
    """Owner 26 Nov ~09:00 ("หุ่นต้องรู้ไหมว่าไฟเปิดหรือปิดอยู่ อย่างไฟเปิดอยู่ มิกิบอกให้เปิด หุ่นก็ต้องตอบประมาณว่า ไฟเปิดแล้ว"): before
    "Turning off/on the lobby lights now" the switches of its moment are read (read-only, event_tour.lights_read, at most
    LIGHTS_READ_CAP_S). Every one already as asked = her line that says so ("The lobby lights are off." / "…are on.")
    plays instead and nothing is switched: `_confirm_after`'s line, plus why. Anything else -- a switch that differs,
    one that did not answer, no lights set (the PC), no such line -- None: the line goes as before. Never raises.

    What this does not do: a "turn on" heard before the lights were ever off is still too early (ceremony_follow.
    _too_early) -- the noise test of 26 Nov heard "turn off" as "turn on", and "they are on" would answer the wrong ask."""
    try:
        from app import event_tour

        moment = LIGHTS_CUES.get(str(cue_id))
        confirm = _confirm_after(cue_id) if moment else None
        if confirm is None:
            return None
        res = await event_tour.lights_read(moment)
        state = (res or {}).get("state")
        if state != "none":
            # (its own event: a "ceremony_lights" row is one switching's -- its `state` is what the switches did)
            turnlog.record("ceremony_lights_read", cue=cue_id, moment=moment, read=state, same=(res or {}).get("read"),
                           of=(res or {}).get("of"), instead=confirm["cue"] if state == "already" else None)
        if state != "already":
            return None
        # the lights are as asked: her live "the lights are off/on" is true now (app/ceremony_recital.py act claims)
        event_tour.note_lights("off" if moment.endswith("_off") else "on")
        return {**confirm, "why": "already_off" if moment.endswith("_off") else "already_on"}
    except Exception:                                    # noqa: BLE001 -- the line goes as before
        logger.exception("event order: reading the lights before %s", cue_id)
        return None


async def _lights_were_so(cue_id: str, swap: dict, gen) -> None:
    """Her "…are off/on" line played for a lights line (`_lights_already`): the room is as both lines say -- the lights
    line counts as run (`LIGHTS_RAN`: "turn them back on" is not too early), its confirm ticks and the line said are
    taken, so card 2 and the staff's "กด: …" do not say it again. Not in a fresh order. Never raises."""
    try:
        if STATE["gen"] != gen:
            return
        LIGHTS_RAN[str(cue_id)] = (gen, "already")
        for n, i in list(swap.get("ticks") or []) + [(swap["n"], swap["i"])]:
            await mark_shown(n, i, via="lights_already")
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the lights already as %s says", cue_id)


#: After every switch read back as asked, her "…are off/on" line follows "Turning … now" by itself (card 2 on) once her
#: line is over and Khun Miki is quiet, this long after -- the gap card 2's opener leaves before its `then` (and the
#: first look after the read-back, as `_after_opener`'s).
LIGHTS_CONFIRM_PAUSE_S = 0.6
LIGHTS_CONFIRM_SETTLE_S = 0.5
#: ...waiting at most this long (from the read-back) for her line to end and him to stop talking.
LIGHTS_CONFIRM_WAIT_S = 15.0


async def _lights_confirm(cue_id: str, gen, stops: tuple) -> None:
    """The switches of a lights line all read back as asked: its "…are off/on" line (`_confirm_after`) pressed the way
    card 2 presses a line (ceremony_follow._play, every gate of the order) -- the robot knows the room is as it says
    (owner 26 Nov ~09:00). Nothing after a red stop, a fresh order, with card 2 off or paused, while a line or his voice
    is still going at the end of the wait, or when that line or any later step was taken meanwhile (he moved on, or
    staff pressed it). Before this, staff pressed it ("กด: …" on the cards page) -- they still can when this said
    nothing. Never raises."""
    try:
        from app import ceremony_follow, event_cues

        confirm = _confirm_after(cue_id)
        if confirm is None:
            return
        from app.config import settings

        if not settings.ceremony_lights_confirm_line:
            # one sentence per press (CEREMONY_LIGHTS_CONFIRM_LINE off, owner 28 Nov): the read-back line is marked said --
            # the order and the iPad's NEXT move on -- and never played; the room's lights are the confirmation
            out = await mark_shown(confirm["n"], confirm["i"], via="lights_quiet")
            turnlog.record("event_order", do="lights_confirm", ok=bool(out.get("ok")), quiet=True, cue=confirm["cue"],
                           after=cue_id, error=None if out.get("ok") else out.get("error"))
            return
        if not ceremony_follow.STATE.get("on"):
            # staff press every line (no card 2): theirs to press, as before -- nothing to wait for
            turnlog.record("event_order", do="lights_confirm", ok=False, error="follow_off", cue=confirm["cue"],
                           after=cue_id)
            return
        deadline = time.monotonic() + LIGHTS_CONFIRM_WAIT_S
        await asyncio.sleep(LIGHTS_CONFIRM_SETTLE_S)
        while event_cues.line_audible() or ceremony_follow._host_talking():
            if time.monotonic() > deadline or _stop_gen() != stops or STATE["gen"] != gen:
                break
            await asyncio.sleep(0.25)
        await asyncio.sleep(LIGHTS_CONFIRM_PAUSE_S)
        why = None
        if _stop_gen() != stops:
            why = "stopped"
        elif STATE["gen"] != gen:
            why = "reset"
        elif not ceremony_follow.STATE.get("on") or ceremony_follow.STATE.get("paused"):
            why = "follow_off"
        elif event_cues.line_audible() or ceremony_follow._host_talking():
            why = "busy"
        else:
            scenes = _scenes() or []
            flat = _flat(scenes)
            here = (confirm["n"], confirm["i"])
            later = flat[flat.index(here):] if here in flat else [here]
            # "meanwhile" = since her lights line was pressed (rehearsal 26 Nov 22:31: the globe step pressed as a test
            # at 21:59, before card 2 even began, counted as "he moved on" -- "The lobby lights are off/on." never came).
            # A mark restored from disk has since 0.0: never "meanwhile".
            began = 0.0                                  # (no `next()` here: this module's own `next` is the order's press)
            for n, i in flat:
                if (_find(scenes, n, i) or {}).get("cue") == cue_id:
                    began = (STATE["marks"].get(_key(n, i)) or {}).get("since", 0.0)
                    break
            if any((m := STATE["marks"].get(_key(n, i)) or {}).get("state") in ("done", "running")
                   and m.get("since", 0.0) >= began for n, i in later):
                why = "taken"
        if why is not None:
            turnlog.record("event_order", do="lights_confirm", ok=False, error=why, cue=confirm["cue"], after=cue_id)
            return
        result = await ceremony_follow._play({"n": confirm["n"], "i": confirm["i"], "cue": confirm["cue"]}, None,
                                             "lights_confirm")
        ok = bool(isinstance(result, dict) and result.get("ok"))
        turnlog.record("event_order", do="lights_confirm", ok=ok, cue=confirm["cue"], after=cue_id,
                       error=None if ok else (result or {}).get("error"))
    except Exception:                                    # noqa: BLE001 -- staff can still press it
        logger.exception("event order: the line after the lights of %s", cue_id)


async def _dispatch(step: dict, mark: dict, *, press: dict | None = None) -> dict:
    """Run one step through its own path. The result's `ok` = that path accepted it. `press`: this press of the
    order -- {"gen", "key", "stops", "without_screen"} -- for the step that runs on after its answer (the opening)."""
    from app import event_clips, event_host, event_walk, robot_body

    if _tick(step):
        if step.get("in_box"):
            # staff say she is in the box (second review 23 Nov): the opening's one walk out armed, the arm latch on --
            # refused while she walks or the opening runs (its own end says where she is)
            return event_host.box_arm("ceremony_tick")
        return {"ok": True}                               # a manual step: the press is it
    do = step["do"]
    if do == "globe":
        from app import globe_clip

        result = await globe_clip.play()
        if isinstance(result, dict) and result.get("ok") and result.get("sound") is False:
            # (owner 26 Nov ~20:08 "ลองกดไปเพลงจอใหญ่ก็ไม่ขึ้น": the clip played on the globe with no hall page connected --
            # the card said "✓ ทำแล้ว". A done mark that still warns, as a line's missing picture does: markWarn)
            mark["error_th"] = GLOBE_NO_SOUND_TH
        return result
    if do == "follow":
        from app import ceremony_follow

        result = await ceremony_follow.start(by="order")  # (owner 24 Nov) on for the rest of the ceremony; done at once
        if isinstance(result, dict) and result.get("ok"):
            # card 2's own lights (CEREMONY_LIGHTS `card2`, owner 25 Nov ~18:40 "the counter on ... for card 2"; 29 Nov: all
            # three OFF, "ให้คนโฟกัสที่จอใหญ่เท่านั้น" -- what it does is robot.env's, not this code's): set in
            # robot.env and never sent until the walking review (26 Nov) -- after a card 1 that stopped before the wave
            # card 2 ran in a dark lobby. Card 2 started by itself or by hand: both come here. Background, never awaited.
            try:
                from app import event_tour

                event_tour.lights_moment("card2")
            except Exception:                            # noqa: BLE001 -- the lights never end anything
                logger.exception("event order: card 2's lights")
            # the ceremony's films (s09_l02's Story, owner 26 Nov "เล่นเอง") reach the hall page ahead of their line:
            # robot -> screen is Wi-Fi, and nothing else tells a page the ceremony did not open (event_host.big_screen
            # is the only other caller, and the ceremony never opens the big screen). Background, never awaited.
            asyncio.create_task(_prepare_films())
            # the robot's array is live, not the collar (MIC_CARD_STATUS, log review 28 Nov): pressed all the same -- a
            # done mark that still warns (markWarn), read fresh now
            from app import mic_card

            warn = mic_card.warning_th()
            if warn:
                mark["error_th"] = warn
        return result
    if do == "opening":
        # card 1 as the ceremony's first step (owner 23 Nov, app/event_tour.py): the screen's countdown sent, or (staff's
        # deliberate "without the screen") the walk out about to go -- running until the card ends (`_settle`)
        from app import event_tour

        press = press or {}
        result = await event_tour.begin_ceremony(step.get("scene"), without_screen=bool(press.get("without_screen")),
                                                 order={"gen": press.get("gen"), "key": press.get("key"), "mark": mark,
                                                        "stops": press.get("stops")},
                                                 hand_after_out=press.get("hand_after_out"))
        if result.get("ok"):
            mark.update(state="running", tour=result.get("seq"))
        return result
    if do == "screen":
        # awaited (the room PC takes seconds): the step is done when the screen says so. by
        # "scene": the very press a scene's `tv` makes (room_screens keeps a "staff" close as
        # closed by hand, which the old ceremony scene's open/close never was)
        result = await event_host.big_screen(step["screen"], by="scene")
        if isinstance(result, dict) and not result.get("ok") and not result.get("error_th"):
            what = SCREEN_FAILED_TH.get(step["screen"], SCREEN_FAILED_TH["open"])
            result = {**result, "error_th": "%s (%s)" % (what, result.get("error") or "error")}
        return result
    if do == "handoff":
        from app import ceremony

        return await ceremony.handoff(step["to"])
    if do == "walk":
        seen = event_walk.stops()
        # The ceremony's own walk from before its first await (review of the split, 9 Nov): its
        # run id lands on the mark only when go_spot answers -- up to ~20 s (the arm's rest) --
        # and a ceremony call that re-dialled in between took the walk for the event's and
        # stopped it (ceremony._ceremony_walk). `walk_pending` says "ours" until then.
        mark["walk_pending"] = True
        try:
            result = await event_walk.unless_stopped(seen, await event_host.go_spot(step["spot"], stops_seen=seen))
        finally:
            mark.pop("walk_pending", None)
        if result.get("ok"):
            run = (result.get("walk") or {}).get("run") or {}
            mark.update(state="running", run=run.get("id"))
        return result
    if do == "body":
        return await robot_body.staff_request(step["action"])
    if do == "cue" and _is_live(step):
        return await _open_live(step, mark)
    if do == "cue":
        mark.update(state="running", cue=step["cue"], pending=True)
        cue_id, show, swap, gen = step["cue"], step.get("show"), None, STATE["gen"]
        try:
            if cue_id in LIGHTS_CUES:
                # the lights already as asked: her "…are off/on" line instead, nothing switched (`_lights_already`)
                swap = await _lights_already(cue_id)
                if swap is not None:
                    cue_id, show = swap["cue"], swap.get("show")
                    mark.update(cue=cue_id, instead_of=step["cue"])
            result = await _play_cue(cue_id, show)
        finally:
            mark["pending"] = False
        if swap is not None and isinstance(result, dict) and result.get("ok"):
            result = {**result, "instead": {"cue": cue_id, "of": step["cue"], "why": swap["why"]}}
            await _lights_were_so(step["cue"], swap, gen)
        show = result.get("show") if isinstance(result, dict) else None
        if isinstance(show, dict) and show.get("ok") is False:
            mark["error_th"] = "ภาพไม่ขึ้น: %s" % (show.get("error_th") or show.get("error") or "")
        return result
    if do == "clip":
        result = await event_host.play_clip(step["clip"], by="staff", open_screen=False)
        if isinstance(result, dict) and result.get("ok"):
            # cued is not playing (review 7 Nov, B4): running until the big screen says so
            mark.update(state="running", clip_seq=event_clips.STATE.get("seq"))
        return result
    if do == "device":
        return await _device(step, mark)
    return {"ok": False, "error": "bad_step", "error_th": ERRORS_TH["bad_step"]}


#: After a device command that did not go: how the ceremony goes on (the tick after it still waits).
DEVICE_FALLBACK_TH = " — กด 'ถัดไป' ลองอีกครั้ง หรือ 'ข้ามขั้นนี้' แล้วให้ทีมทำเอง (ขั้นติ๊กยืนยันยังรออยู่)"
#: ...and after one that MAY have gone ("unknown"): the room first -- a toggle IR remote sent twice turns
#: the lights back on, a one-button curtain remote stops (review 20 Nov). The page asks two taps for it.
DEVICE_UNKNOWN_TH = (" — ดูห้องก่อน ถ้ายังไม่เปลี่ยนค่อยกดซ้ำ (แตะสองครั้ง) หรือ 'ข้ามขั้นนี้' แล้วให้ทีมทำเอง "
                     "(ขั้นติ๊กยืนยันยังรออยู่)")


async def _device(step: dict, mark: dict) -> dict:
    """The venue device, through app/venue_devices.run. Done = it went out (`hardware` says how far:
    "sent" is the hub's word, "ok" the device's own, "mock" a rehearsal) -- never "the room changed":
    the staff tick after it says that. A failure keeps the order where it was."""
    from app import venue_devices

    result = await venue_devices.run(step.get("device"), step.get("action"), by="ceremony")
    mark["hardware"] = result.get("hardware")
    if result.get("hardware") == "mock":
        mark["error_th"] = venue_devices.DRY_RUN_TH          # a done step that warns: nothing went out
    if not result.get("ok"):
        how = DEVICE_UNKNOWN_TH if result.get("hardware") == "unknown" else DEVICE_FALLBACK_TH
        result = {**result, "error_th": (result.get("error_th") or ERRORS_TH["error"]) + how}
    return result


async def _open_live(step: dict, mark: dict) -> dict:
    """Her live window for this cue, with its brief (the model reads it; nothing is said for
    her). Accepted = running until "ถัดไป" closes it, or it closes by itself."""
    c = _cue_of(step) or {}
    opener = _live_api("live_open")
    if opener is None:
        return {"ok": False, "error": "no_live", "error_th": ERRORS_TH["no_live"]}
    opened = opener(cue_id=step["cue"], brief_th=c.get("live_th"))
    if inspect.isawaitable(opened):
        opened = await opened
    if not opened:
        return {"ok": False, "error": "live_refused", "error_th": ERRORS_TH["live_refused"]}
    mark.update(state="running", live=step["cue"], error_th=None)
    return {"ok": True, "live": "open", "note_th": LIVE_RUNNING_TH}


def _close_live(scenes: list[dict], n, i, step: dict, mark: dict, via: str) -> dict:
    """"ถัดไป" (or the step again) while her window is open: she has answered. Never gated --
    like a stop, ending something must always be possible."""
    _live_close("done")
    mark.update(state="done", error_th=None)
    _advance(scenes, n, i)                               # taken now, not when it was opened
    STATE["cleared"] = None
    _persist(scenes)
    _log(n, i, "cue", True, None, via)
    return {"ok": True, "n": n, "i": i, "do": "cue", "result": {"ok": True, "live": "closed"}}


async def _run(scenes: list[dict], n, i, *, via: str, stops: tuple | None = None, chained: bool = False,
               without_screen: bool = False, hand_after_out: bool | None = None) -> dict:
    """One press. Everything up to setting the press gate is synchronous: a second
    press arriving while this one awaits anything finds the gate set.

    `chained` = the server pressing a chained line (`_chain_watch`), with `stops` as they were when
    the line before it was pressed: a stop since = nothing runs. Its one difference from a staff
    press: the tail of the line before it does not refuse it (`_line_busy(tail=False)`)."""
    if stops is None:
        stops = _stop_gen()                               # before any await: a red stop since = nothing runs
    step = _find(scenes, n, i)
    if step is None:
        return _refused("no_step", n, i)
    _settle(scenes)
    live = _live_mark()
    if live is not None and tuple(live[1]["at_step"]) == (n, i):
        return _close_live(scenes, n, i, step, live[1], via)
    tick = _tick(step)
    token = None
    if not tick:
        if not _ceremony_app():
            # the ceremony's presses are the ceremony app's (owner 9 Nov, "ไม่งั้นจะปนกัน"): with the
            # Event app (or nothing) on the robot, a line, a walk, the big screen, a handoff from
            # this order would be the ceremony's machinery running into the event's day
            _log(n, i, step["do"], False, "not_ceremony_app", via)
            return _refused("not_ceremony_app", n, i)
        if live is not None:
            # her window is open: a line, a walk, a gesture now is over her answer to the host
            _log(n, i, step["do"], False, "live", via)
            return _refused("live", n, i)
        if not _is_device(step) and step["do"] != "opening" and _opening_running():
            # the opening walks, waves and shakes hands by itself (app/event_tour.py): a line, a walk, a gesture of
            # the order now would land in the middle of it (the opening pressed again: its own readiness says so)
            _log(n, i, step["do"], False, "opening", via)
            return _refused("opening", n, i)
        if _line_busy(tail=not chained) and not _is_live(step) and not _is_device(step) and not _is_globe(step):
            # Not the live window: opening it says nothing, and it must be open BEFORE the
            # host answers -- s4_ask_view ends "บอกฉันได้เลยค่ะ" and the host replies at once;
            # refused until her tail played out, the start of that reply went up as silence
            # (review 7 Nov, round 3). Nor a venue device: it says nothing either, and its beat is
            # her "Turning off the lobby lights now" while that is still being heard (20 Nov).
            _log(n, i, step["do"], False, "running", via)
            return _refused("running", n, i)
        if step["do"] == "cue" and not _is_live(step) and _robot_moving():
            # A line while the robot moves: the mic is open then (a spoken stop must be
            # heard), so applause over a handshake or the arrival cut the line pressed
            # straight after as a barge-in (review 7 Nov, round 3). No step needs both at
            # once: the script walks, then speaks; shakes hands, then greets.
            _log(n, i, step["do"], False, "moving", via)
            return _refused("moving", n, i)
        if step["do"] == "walk" and (STATE["marks"].get(_key(n, i)) or {}).get("state") == "running":
            # its own walk is still going (or its go_spot not answered yet: walk_pending) -- not a second one
            _log(n, i, step["do"], False, "walking", via)
            return _refused("walking", n, i)
        if _is_device(step):
            # A venue device does not take the order's one press gate (review 20 Nov: a hub that does not
            # answer held every other step for up to VENUE_DEVICE_TIMEOUT_S): its own guard is per step --
            # the same step still sending is "busy" (and venue_devices allows one command per device).
            mine = STATE["marks"].get(_key(n, i))
            if (n, i) in _DEVICE_PRESSING or (mine is not None and mine.get("state") == "running"):
                _log(n, i, step["do"], False, "busy", via)
                return _refused("busy", n, i)
            _DEVICE_PRESSING.add((n, i))                   # before the first await, like the gate
            token = ("device", (n, i))
        elif STATE["pressing"] is not None:
            _log(n, i, step["do"], False, "busy", via)
            return _refused("busy", n, i)
        else:
            token = STATE["pressing"] = object()           # before the first await
    gen = STATE["gen"]
    STATE["cleared"] = None                               # the page's "cleared" note: a press reads on
    try:
        ctx = await _context()
        ctx["without_screen"] = without_screen            # the opening on purpose without the screen's countdown
        # card 1 the gamepad's way (1 Dec ~15:20, owner via chat 17): the board's map check is not its gate
        # (event_tour._map_why) -- the press's own choice, or the event file's when the press says none
        if step.get("do") == "opening":
            ctx["hand_press"] = hand_after_out is True or (
                hand_after_out is None and _file_hand_way(step))
        view = _view(step, ctx)
        if _stop_gen() != stops:
            # the red stop came while this press read its readiness (review 7 Nov, A2): it was
            # pressed before the stop, and runs nothing after it
            _log(n, i, step["do"], False, "stopped", via)
            return _refused("stopped", n, i)
        if not view["ready"]:
            _log(n, i, step["do"], False, "not_ready", via)
            return _refused("not_ready", n, i, view["why_th"] or ERRORS_TH["not_ready"])
        mark = {"state": "running", "at": time.time(), "since": time.monotonic(), "at_step": (n, i),
                "error_th": None}
        if STATE["gen"] == gen:
            if step.get("chain") and (STATE.get("chain") or {}).get("lead") == (n, i):
                # the set-up pressed again: its old chain is over NOW (review 23 Nov -- its watcher saw
                # the new mark before this press's own chain began, and put a passing "missed" on the
                # punchline); this press starts its own once accepted
                STATE["chain"] = None
            STATE["marks"][_key(n, i)] = mark
            _persist(scenes)                              # a death from here on comes back "failed"
        try:
            result = await _dispatch(step, mark, press={"gen": gen, "key": _key(n, i), "stops": stops,
                                                        "without_screen": without_screen,
                                                        "hand_after_out": hand_after_out})
        except Exception:                                # noqa: BLE001 -- the phone gets an answer
            logger.exception("event order: step %s.%s", n, i)
            result = {"ok": False, "error": "error", "error_th": ERRORS_TH["error"]}
    finally:
        if token is not None and STATE["pressing"] is token:
            STATE["pressing"] = None
        if isinstance(token, tuple) and token[0] == "device":
            _DEVICE_PRESSING.discard(token[1])
    ok = bool(isinstance(result, dict) and result.get("ok"))
    if ok:
        if mark["state"] == "running" and not (mark.get("cue") or mark.get("run") or mark.get("live")
                                               or mark.get("clip_seq") is not None or mark.get("tour") is not None):
            mark["state"] = "done"
        if STATE["gen"] == gen and not mark.get("live"):
            _advance(scenes, n, i)                        # a live window is taken when it is closed
        if STATE["gen"] == gen and step.get("chain") and mark.get("cue") and mark["state"] == "running":
            _chain_start(scenes, (n, i), mark, stops, gen)   # the joke's punchline follows by itself
    else:
        error = (result or {}).get("error") or "error"
        mark.update(state="failed", error=error,
                    error_th=(result or {}).get("error_th") or ERRORS_TH["error"])
        if STATE["gen"] == gen and step.get("chain") and step.get("do") == "cue":
            _chain_lead_refused(scenes, (n, i), mark)     # a joke's set-up not said: never "it follows"
    if STATE["gen"] == gen:
        _persist(scenes)
    _log(n, i, step["do"], ok, None if ok else mark.get("error"), via)
    out = {"ok": ok, "n": n, "i": i, "do": step["do"], "result": result}
    if not ok:
        out.update(error=mark.get("error"), error_th=mark.get("error_th"))
    return out


# ---- a chained line: the joke said straight through (owner 23 Nov) -----------------------------

def _chain_follower(scenes: list[dict], n, i) -> tuple[int, int] | None:
    """The step a `"chain": true` on (n, i) presses: the very next step of its scene in the file,
    when both are worded lines (not a live brief: its end is the model's; not a line with a film
    after it: the next line would start over the film). None = no chain here
    (event_script.order_problems names what is wrong with one that is written)."""
    if n is None:
        return None
    for sc in scenes:
        if sc["n"] != n:
            continue
        steps = sc["steps"]
        for k, st in enumerate(steps):
            if st["i"] != i:
                continue
            if not st.get("chain") or st["do"] != "cue" or k + 1 >= len(steps):
                return None
            after = steps[k + 1]
            # the file's next step, not one past a step this machine hides (a device step between
            # them is a file error: order_problems)
            if after["do"] != "cue" or after["i"] != i + 1:
                return None
            lead, follow = _cue_of(st), _cue_of(after)
            if (lead is None or follow is None or not lead.get("th") or not follow.get("th")
                    or lead.get("clip")):
                return None
            return n, after["i"]
    return None


def _chain_views(scenes: list[dict]) -> dict:
    """(n, i) -> the `chain` of a step in a chained pair, for the page: {role, state, th, warn}.
    `state` is this pair's chain now: "waiting" (the set-up is being said), "pressed" (the server
    pressed the punchline), "taken" (staff pressed or skipped it first), "missed" (it did not
    follow -- `th` says why and that staff press it), None (not pressed since)."""
    out = {}
    current = STATE.get("chain")
    for sc in scenes:
        for st in sc["steps"]:
            if not st.get("chain"):
                continue
            follow = _chain_follower(scenes, sc["n"], st["i"])
            if follow is None:
                continue
            lead = (sc["n"], st["i"])
            mine = current if current is not None and (current["lead"], current["follow"]) == (lead, follow) else None
            state = mine["state"] if mine is not None else None
            if state == "waiting" and (mine.get("task") is None or mine["task"].done()):
                state = None                       # nothing is watching it any more: never "waiting" for nothing
            again = state == "missed" and mine.get("why") == "lead_failed"
            out[lead] = {"role": "lead", "state": state, "th": CHAIN_LEAD_AGAIN_TH if again else CHAIN_LEAD_TH,
                         "warn": again}
            if again:
                th = CHAIN_LEAD_FAILED_TH
            elif state == "missed":
                th = CHAIN_MISSED_TH % (mine.get("why_th") or CHAIN_WHY_TH["error"])
            else:
                th = {"waiting": CHAIN_WAITING_TH, "pressed": CHAIN_PRESSED_TH}.get(state, CHAIN_FOLLOW_TH)
            out[follow] = {"role": "follow", "state": state, "th": th, "warn": state == "missed"}
    return out


def _chain_start(scenes: list[dict], lead: tuple[int, int], mark: dict, stops: tuple, gen: int) -> None:
    """The set-up of a chained pair was accepted: watch it, and press its punchline when it is said.
    One chain at a time (a newer one -- the set-up pressed again -- replaces it)."""
    follow = _chain_follower(scenes, *lead)
    if follow is None:
        return
    chain = {"lead": lead, "follow": follow, "state": "waiting", "why_th": None, "task": None, "mark": mark}
    STATE["chain"] = chain
    task = asyncio.get_running_loop().create_task(_chain_watch(scenes, chain, mark, stops, gen))
    chain["task"] = task
    _CHAIN_TASKS.add(task)
    task.add_done_callback(_CHAIN_TASKS.discard)


def _chain_lead_refused(scenes: list[dict], lead: tuple[int, int], mark: dict) -> None:
    """The set-up's press failed on its way (event_cues refused it -- `quiet`, `no_call` ...): no chain
    is watching, and the punchline must not say it follows (review 23 Nov) -- the set-up was not said,
    press it again (CHAIN_LEAD_FAILED_TH; "ถัดไป" on it: `_chain_redo`)."""
    follow = _chain_follower(scenes, *lead)
    if follow is not None:
        STATE["chain"] = {"lead": lead, "follow": follow, "state": "missed", "why": "lead_failed",
                          "why_th": CHAIN_WHY_TH["lead_failed"], "task": None, "mark": mark}


def _lead_said(mark: dict) -> bool | None:
    """The chained set-up: True = said whole (its event_cues run over and ok -- its last seconds may
    still be playing), False = not (failed, skipped, cut), None = not yet. `_settle`'s reading
    without its wait for the voice's tail: that wait is event_cues' own, before the next line."""
    state = mark.get("state")
    if state == "done":
        return True
    if state != "running":
        return False
    if mark.get("pending") or any(r.get("id") == mark["cue"] for r in _cue_runs()):
        return None
    last = _cue_last(mark["cue"])
    if last is not None and float(last.get("at") or 0) >= mark["at"] - 1.0:
        # a line cut short (her own stop, a newer line over it) is not a set-up to answer
        return bool(last.get("ok")) and not last.get("cut")
    return True                                          # accepted, and nothing is saying it any more


async def _chain_watch(scenes: list[dict], chain: dict, mark: dict, stops: tuple, gen: int) -> None:
    """Until the set-up is said, then its punchline pressed -- as a press (`_run`, via "chain")."""
    lead, follow = chain["lead"], chain["follow"]
    deadline = time.monotonic() + CHAIN_WAIT_S
    why = None
    try:
        while True:
            await asyncio.sleep(CHAIN_POLL_S)
            if STATE.get("chain") is not chain or STATE["gen"] != gen:
                return                                   # a newer chain, or the order was reset
            if STATE["marks"].get(_key(*lead)) is not mark:
                # the set-up's mark replaced by staff (skipped): the joke is theirs now. (A press of
                # it again retires this chain first -- `_run` -- so it never shows a passing "missed".)
                chain["state"] = "taken"
                return
            if _stop_gen() != stops:
                why = "stopped"                          # the red stop (or any stop) since the set-up
                break
            taken = STATE["marks"].get(_key(*follow))
            if taken is not None and taken.get("since", 0.0) >= mark["since"]:
                chain["state"] = "taken"                 # staff pressed (or skipped) the punchline first
                return
            said = _lead_said(mark)
            if said is False:
                why = "lead_failed"
                break
            if said is None or STATE["pressing"] is not None:
                # not said yet -- or a press in flight (staff's, maybe of the punchline itself):
                # looked at again once it has answered
                if time.monotonic() > deadline:
                    why = "timeout"
                    break
                continue
            break
        if why is not None:
            chain.update(state="missed", why=why, why_th=CHAIN_WHY_TH[why])
            _log(follow[0], follow[1], "cue", False, why, "chain")
            return
        # said: the set-up is done (what is left of it is its voice's last seconds, which event_cues
        # waits out before the punchline's first word) -- and the punchline is pressed NOW, no gap
        if mark.get("state") == "running":
            mark["state"] = "done"
            _persist(scenes)
        try:
            from app import event_cues

            event_cues.STATE["chained_next"] = (_find(scenes, *follow) or {}).get("cue")   # (read sooner: CHAIN_READ_LEAD_S)
        except Exception:                                # noqa: BLE001 -- the ordinary wait
            pass
        result = await _run(scenes, follow[0], follow[1], via="chain", stops=stops, chained=True)
        if result.get("ok"):
            chain["state"] = "pressed"
        else:
            chain.update(state="missed", why_th=result.get("error_th") or CHAIN_WHY_TH["error"])
    except asyncio.CancelledError:
        raise
    except Exception:                                    # noqa: BLE001 -- staff press it
        logger.exception("event order: the chain %s -> %s", lead, follow)
        chain.update(state="missed", why_th=CHAIN_WHY_TH["error"])
    finally:
        if chain["state"] == "waiting":
            chain.update(state="missed", why_th=CHAIN_WHY_TH["error"])


async def press(n, i, *, without_screen: bool = False, hand_after_out: bool | None = None) -> dict:
    """Run step (n, i), wherever the order is: staff following the host may go back
    or jump (`last` only ever moves forward). A step that is not ready is not run.
    `without_screen`: the opening step, started on purpose without the room screen's countdown (the page's own
    two-tap button, shown only while the screen cannot count down). `hand_after_out`: the opening step only -- True =
    card 1 ends once out of the box and the gamepad drives on (event_tour `hand_after_out`), False = the whole
    automatic card, None = the event file's default (owner 30 Nov: "ทั้งสอง การ์ด1 แบบเดิม และจอย", chosen at the press)."""
    scenes = _scenes()
    if scenes is None:
        return _refused("no_order")
    _restore_once(scenes)
    _expire_old(scenes)
    step = _find(scenes, n, i)
    if (without_screen or hand_after_out is not None) and (step is None or step.get("do") != "opening"):
        return _refused("bad_step", n, i)
    via = ("press_no_screen" if without_screen else "press") + ("_hand" if hand_after_out is True else "")
    # a talk pressed ends the walk's music still playing (1 Dec ~07:55, owner via chats 86/17: "พอเดินไปจอดแล้วกดบทคุย เพลง
    # catwalk ยังเล่นอยู่" -- the gamepad's drive music, card 1's hand_after_out music: no card left to end them)
    if step is not None and step.get("do") in ("cue", "follow", "handoff", "globe"):
        try:
            from app import event_tour

            event_tour.walk_music_left_off("talk_press")
        except Exception:                                # noqa: BLE001 -- the press stands
            logger.exception("order: the walk's music at a talk press")
    # card 2 pressed by staff after card 1 (1 Dec ~07:35, owner: "...ขับจอยไปทักแขกก่อนแล้วพอถึงจุดที่การ์ด 2 จะกดพูด"): the
    # opener (`card2_open`, "Allow me to introduce myself once again…") is said by THIS press when card 1 ended without
    # starting card 2 (at Khun Miki, `end_at_counter`; or out of the box, `hand_after_out`) -- once per order round
    # (`opener_gen`), only after the opening step is done, only on a fresh start of the follow step
    # ...and the line the opener stands for (`card2_open.instead_of`, "Hello, Khun Miki…") pressed while the opener is due
    # (1 Dec 07:50: staff pressed it from the card-2 lines list, not the card-2 tile, and the opener never played) = card
    # 2's own press: the follow step + the opener, which goes on with its `then`
    if step is not None and step.get("do") == "cue" and not without_screen and hand_after_out is None:
        fol = _follow_for_opener_line(scenes, step)
        if fol is not None:
            turnlog.record("event_order", n=n, i=i, do="cue", ok=True, error=None, via="press_as_card2",
                           cue=step.get("cue"), follow=list(fol))
            n, i = fol
            step = _find(scenes, n, i)
    opener = (step is not None and step.get("do") == "follow"
              and (STATE["marks"].get(_key(n, i)) or {}).get("state") not in ("done", "running")
              and _opening_done_before(scenes, n, i) and STATE.get("opener_gen") != STATE.get("gen"))
    stops = _stop_gen()
    out = await _run(scenes, n, i, via=via, without_screen=without_screen, hand_after_out=hand_after_out)
    if opener and out.get("ok") and _stop_gen() == stops:
        STATE["opener_gen"] = STATE.get("gen")
        out = {**out, "opener": await _card_two_opener()}
    return out


def _follow_for_opener_line(scenes: list[dict], step: dict) -> tuple | None:
    """(n, i) of card 2's follow step when `step` is the cue the opener stands for (`card2_open.instead_of`) and the opener
    is due: card 1 (the opening) done, card 2 (the follow after it) not started, the opener not said this round. Else None.
    Never raises."""
    try:
        instead, _then = _opener_pair()
        if not instead or step.get("cue") != instead or STATE.get("opener_gen") == STATE.get("gen"):
            return None
        for sc in scenes:
            steps = sc.get("steps") or []
            for k, st in enumerate(steps):
                if st.get("do") != "opening":
                    continue
                for later in steps[k + 1:]:
                    if later.get("do") == "follow":
                        if (STATE["marks"].get(_key(sc["n"], later["i"])) or {}).get("state") in ("done", "running"):
                            return None
                        if not _opening_done_before(scenes, sc["n"], later["i"]):
                            return None
                        return (sc["n"], later["i"])
        return None
    except Exception:                                    # noqa: BLE001 -- the line as pressed
        logger.exception("order: card 2's first line as card 2")
        return None


def _file_hand_way(step: dict) -> bool:
    """The event file's `tour.hand_after_out` for an opening step (event_tour.hand_after_out). Never raises."""
    try:
        from app import event_host, event_tour

        return event_tour.hand_after_out(event_host.scene(step.get("scene")) if step.get("scene") else None)
    except Exception:                                    # noqa: BLE001 -- the map check stays
        logger.exception("order: the opening's way")
        return False


def _opening_done_before(scenes: list[dict], n, fi) -> bool:
    """The opening step (card 1) before step (n, fi) in its scene is marked done. Never raises."""
    try:
        for sc in scenes:
            if sc.get("n") != n:
                continue
            for st in sc.get("steps") or []:
                if st.get("i") is not None and st["i"] >= fi:
                    break
                if st.get("do") == "opening":
                    return (STATE["marks"].get(_key(n, st["i"])) or {}).get("state") == "done"
    except Exception:                                    # noqa: BLE001 -- no opener, the press stands
        logger.exception("order: card 1 before card 2")
    return False


async def next(expect: tuple[int, int] | None = None) -> dict:  # noqa: A001 -- the phone's "ถัดไป"
    """Run the step after the last one taken (the first when none) -- or, while her live
    window is open, close it. Not ready = `not_ready` with its (n, i), and the order stays
    where it was. `expect` = the step the phone's button showed: the order moved since
    (another phone, a skip, a restart) = `stale`, nothing runs."""
    scenes = _scenes()
    if scenes is None:
        return _refused("no_order")
    _restore_once(scenes)
    _expire_old(scenes)
    _settle(scenes)
    target = _target(scenes)
    if expect is not None and (target is None or tuple(expect) != target):
        _log(expect[0], expect[1], None, False, "stale", "next")
        out = _refused("stale", expect[0], expect[1])
        out["next"] = list(target) if target else None
        return out
    if target is None:
        return _refused("end")
    step = _find(scenes, *target)
    if step is not None and _tick(step) and step.get("in_box"):
        # one tap of "ถัดไป" after a reset went through the tick and re-armed the walk out (third review, 23 Nov):
        # it takes the step's own button, two taps (the page's whyTwoTaps)
        _log(target[0], target[1], step["do"], False, "in_box_tap", "next")
        return _refused("in_box_tap", target[0], target[1])
    return await _run(scenes, target[0], target[1], via="next")


async def skip(n, i) -> dict:
    """Staff skip a step on purpose: marked skipped; the order moves past it only if
    it was ahead (skipping an earlier step never rewinds `last`)."""
    scenes = _scenes()
    if scenes is None:
        return _refused("no_order")
    _restore_once(scenes)
    _expire_old(scenes)
    step = _find(scenes, n, i)
    if step is None:
        return _refused("no_step", n, i)
    _settle(scenes)
    mark = STATE["marks"].get(_key(n, i))
    if mark is not None and mark.get("state") == "running":
        _log(n, i, step["do"], False, "running", "skip")
        return _refused("running", n, i)
    STATE["marks"][_key(n, i)] = {"state": "skipped", "at": time.time(), "since": time.monotonic(),
                                  "at_step": (n, i), "error_th": None}
    if (STATE.get("chain") or {}).get("lead") == (n, i):
        STATE["chain"] = None                         # a joke's set-up skipped: its punchline is staff's
    STATE["cleared"] = None
    _advance(scenes, n, i)
    _persist(scenes)
    _log(n, i, step["do"], True, None, "skip")
    return {"ok": True, "n": n, "i": i, "do": step["do"]}


async def mark_shown(n, i, *, via: str = "shown") -> dict:
    """CEREMONY_FOLLOW_CUES off (owner 24 Nov: she answers live): the host said this cue's line and its slide went
    up on the hall screen (app/ceremony_follow.py) -- the step is marked done the way a press would, WITHOUT playing
    anything, so the pointer moves on. A running step is refused; a taken one is left as it is."""
    scenes = _scenes()
    if scenes is None:
        return _refused("no_order")
    _restore_once(scenes)
    _expire_old(scenes)
    step = _find(scenes, n, i)
    if step is None:
        return _refused("no_step", n, i)
    _settle(scenes)
    mark = STATE["marks"].get(_key(n, i))
    if mark is not None and mark.get("state") == "running":
        return _refused("running", n, i)
    if mark is None or mark.get("state") not in ("done", "skipped"):
        STATE["marks"][_key(n, i)] = {"state": "done", "at": time.time(), "since": time.monotonic(),
                                      "at_step": (n, i), "error_th": None}
    STATE["cleared"] = None
    _advance(scenes, n, i)
    _persist(scenes)
    _log(n, i, step["do"], True, None, via)
    return {"ok": True, "n": n, "i": i, "do": step["do"], "shown": True}


#: Card 2 after a whole card 1 (`follow_after_opening`): how long it waits for the order's own mark of the opening and
#: for her last line or move of card 1 to be over.
AFTER_OPENING_WAIT_S = 20.0
#: The refusals that only mean "not yet" (a line still sounding, the opening's mark not settled, a move finishing).
_NOT_YET = ("running", "opening", "busy", "moving", "live")


async def follow_after_opening() -> dict:
    """Card 1 went the whole round and she stands at card 2's spot (owner 25 Nov 00:09: "...ไปถึงตำแหน่งหุ่นจะการ์ดสองเอง
    เลย"): the `follow` step after the opening step, in its scene, is pressed through the normal path and all its gates --
    card 2 starts by itself. Called by app/event_tour.py at the opening's whole end (`_card_two`), before the order's own
    runner may have marked the opening done: it waits for that mark, and for her last line or move of card 1, at most
    AFTER_OPENING_WAIT_S. A red stop since, a failed or skipped opening, a follow already taken, or none = nothing."""
    import asyncio

    stops = _stop_gen()
    deadline = time.monotonic() + AFTER_OPENING_WAIT_S
    last = None
    while True:
        scenes = _scenes()
        if scenes is None:
            return _refused("no_order")
        _restore_once(scenes)
        _expire_old(scenes)
        _settle(scenes)
        found = None
        for sc in scenes:
            steps = sc["steps"]
            for k, st in enumerate(steps):
                if st.get("do") != "opening":
                    continue
                for later in steps[k + 1:]:
                    if later.get("do") == "follow":
                        found = (sc["n"], st["i"], later["i"])
                        break
            if found is not None:
                break
        if found is None:
            return _refused("no_step")
        n, oi, fi = found
        opening = (STATE["marks"].get(_key(n, oi)) or {}).get("state")
        if (STATE["marks"].get(_key(n, fi)) or {}).get("state") in ("done", "running"):
            return {"ok": True, "n": n, "i": fi, "already": True}
        if _stop_gen() != stops:
            _log(n, fi, "follow", False, "stopped", "after_opening")
            return _refused("stopped", n, fi)
        if opening in ("failed", "skipped"):
            return _refused("opening", n, fi)
        if opening == "done":
            last = await _run(scenes, n, fi, via="after_opening", stops=stops)
            if last.get("ok") and _stop_gen() == stops:
                STATE["opener_gen"] = STATE.get("gen")
                last = {**last, "opener": await _card_two_opener()}
            if last.get("ok") or last.get("error") not in _NOT_YET:
                return last
        if time.monotonic() >= deadline:
            out = last or _refused("opening", n, fi)
            _log(n, fi, "follow", False, "after_opening_timeout", "after_opening")
            return out
        await asyncio.sleep(0.5)


async def _card_two_opener() -> dict:
    """Her first words of card 2 to Khun Miki (owner 25 Nov: "อาจจะเป็นคนพูดเปิดกับมิกิเลย"): the event file's top-level
    `card2_open` = {file under data/events/clips/, sha256 of the take the owner picked by ear, text, lang} -- the scenes'
    `recorded` rules and road (event_host.recorded_pcm, event_cues.play_line: her reply first, the lock, the red stop).
    None in the file = nothing said: card 2 just listens. Never raises.

    Owner 25 Nov ~11:00 ("ตอนไปจุดการ์ดสองที่จะเริ่มพูด เราอาจจะต้องเป็นคนเปิด ... ขอแนะนำตัวอีกครั้ง ... แล้วก็ตามบทต่อเลย
    ไม่ต้องทักมิกิ เพราะว่าตอนการ์ดแรกมีไปจับมือทักทายแล้ว"): optional `sub_th` (the hall screen's Thai line under it),
    `then` (the cue pressed once the opener is over, card 2's own press) and `instead_of` (the cue the opener stands for:
    skipped, never played -- its "Hello, Khun Miki" was said with the handshake). Without `then` nothing follows."""
    try:
        from app import event_cues, event_host

        stops = _stop_gen()
        path = event_host._path()
        raw = event_host._read_json(path) if path is not None else None
        if not isinstance(raw, dict) or raw.get("card2_open") is None:
            return {"ok": False, "error": "none"}
        rec = event_host._recorded_entry({"id": "card2_open", "recorded": raw["card2_open"]})
        if rec is None:
            return {"ok": False, "error": "format"}
        extra = raw["card2_open"] if isinstance(raw["card2_open"], dict) else {}
        sub = extra.get("sub_th") if isinstance(extra.get("sub_th"), str) and extra["sub_th"].strip() else None
        then = extra.get("then") if isinstance(extra.get("then"), str) else None
        instead = extra.get("instead_of") if isinstance(extra.get("instead_of"), str) else None
        scene_th = ((event_script.cue(then) or {}).get("scene_th") if then else None) or None
        import asyncio

        if then:
            # held from HERE, before the clip is read off disk (review 30 Nov ~02:30: a keeper tick in that gap opened
            # the live window, and an open window is not closed by the hold)
            STATE["opener_hold_until"] = time.monotonic() + OPENER_HOLD_MAX_S       # (`opener_holds`)
        pcm, why = await asyncio.to_thread(event_host.recorded_pcm, {"recorded": rec})
        if pcm is None:
            STATE["opener_hold_until"] = 0.0             # no opener: card 2 listens at once
            turnlog.record("event_order", do="card2_open", ok=False, error=why, via="after_opening")
            return {"ok": False, "error": why or "missing"}
        # its film (owner 25 Nov, "อย่าลืมโมชั่นด้วยนะ"): the signed film of the line it stands in for, retitled with its
        # own first sentence (ceremony_slides.opener_slide) -- only with the Thai line under it, as every slide
        slide = None
        if instead and sub:
            from app import ceremony_slides

            slide = ceremony_slides.opener_slide(instead, rec["text"], sub, lang=rec["lang"])
        result = await event_cues.play_line("card2_open", rec["text"], pcm, lang=rec["lang"], sub_th=sub,
                                            scene_th=scene_th, slide=slide)
        if not result.get("ok"):
            STATE["opener_hold_until"] = 0.0             # no opener said: card 2 listens at once
        turnlog.record("event_order", do="card2_open", ok=bool(result.get("ok")), error=result.get("error"),
                       via="after_opening")
        if result.get("ok") and instead:
            # her greeting is said from here on, in this order (a reset bumps `gen`): `opener_stand_in` -- a question of
            # his for `instead_of` asked DURING the opener or before `then` was pressed is `then`, not the old greeting
            STATE["opener_gen"] = STATE["gen"]
        if result.get("ok") and then:
            task = asyncio.get_running_loop().create_task(
                _after_opener(then, instead, stops, len(pcm) / 2 / event_host.RECORDED_RATE))
            _CHAIN_TASKS.add(task)
            task.add_done_callback(_CHAIN_TASKS.discard)
        return {"ok": bool(result.get("ok")), "error": result.get("error")}
    except Exception:                                    # noqa: BLE001 -- card 2 listens all the same
        logger.exception("event order: card 2's first words")
        return {"ok": False, "error": "error"}


def follow_done() -> bool:
    """Card 2 (the order's `follow` step) is marked done in this ceremony's order -- the kept order restored after a
    server restart (`_restore_once`: same order, not yesterday's). For `ceremony._rearm_follow`. Never raises."""
    try:
        scenes = _scenes()
        if not scenes:
            return False
        _restore_once(scenes)
        for sc in scenes:
            for st in sc["steps"]:
                if st.get("do") == "follow":
                    return (STATE["marks"].get(_key(sc["n"], st["i"])) or {}).get("state") == "done"
        return False
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: is card 2 done")
        return False


def _opener_pair() -> tuple[str | None, str | None]:
    """The event file's `card2_open` = (instead_of, then), or (None, None). Never raises."""
    try:
        from app import event_host

        path = event_host._path()
        raw = event_host._read_json(path) if path is not None else None
        extra = raw.get("card2_open") if isinstance(raw, dict) else None
        if not isinstance(extra, dict):
            return None, None
        instead = extra.get("instead_of") if isinstance(extra.get("instead_of"), str) else None
        then = extra.get("then") if isinstance(extra.get("then"), str) else None
        return instead, then
    except Exception:                                    # noqa: BLE001
        return None, None


def opener_stand_in(cue: str | None) -> dict | None:
    """Card 2's opener stands in for its `instead_of` line (owner 25 Nov ~18:50, "แก้เลย"): once that line is marked
    skipped -- the opener played and her `then` line followed it (`_after_opener`), or staff skipped it -- a question of
    the host that picks it ("how can you help us", "introduce yourself": s02_l03's own questions, reached by card 2's
    out-of-order / asked-again path) plays the `then` line instead. Rehearsal 25 Nov 18:22: that path played the old
    greeting "Hello, Khun Miki, and hello, everyone. I'm Emma…" -- after the opener it would introduce her a second time.
    The line itself, never skipped (card 2 pressed by hand, no opener), plays as before. {"n", "i", "cue", "state"} of
    the `then` step, or None. Never raises."""
    try:
        instead, then = _opener_pair()
        if not cue or not instead or not then or cue != instead or then == instead:
            return None
        scenes = _scenes() or []
        at = {st.get("cue"): (sc["n"], st["i"]) for sc in scenes for st in sc["steps"] if st.get("do") == "cue"}
        if instead not in at or then not in at:
            return None
        said = STATE.get("opener_gen") is not None and STATE.get("opener_gen") == STATE["gen"]
        if not said and (STATE["marks"].get(_key(*at[instead])) or {}).get("state") != "skipped":
            return None                                  # (the skipped mark: the opener said it before a server restart)
        mark = STATE["marks"].get(_key(*at[then])) or {}
        state = mark.get("state")
        # `just`: `then` is playing or was pressed moments ago -- it IS the answer to this question (review 25 Nov: a
        # question held behind the opener's voice would otherwise play `then` a second time right after itself)
        just = state == "running" or (state == "done" and isinstance(mark.get("at"), (int, float))
                                      and time.time() - mark["at"] < OPENER_THEN_JUST_S)
        return {"n": at[then][0], "i": at[then][1], "cue": then, "state": state, "just": just}
    except Exception:                                    # noqa: BLE001
        logger.exception("event order: the opener's stand-in")
        return None


#: `opener_stand_in`: the opener's `then` line pressed this recently (s) is the answer already -- not pressed again.
#: 60 (was 40, 26 Nov): s02_l05 itself is 13.9 s, so 40 left ~26 s after her last word for Khun Miki to say his own
#: s02_l03 line ("Hello Emma, welcome ... how you can help us" -- still in his actor script) before it replayed 14 s of
#: the answer she had just given; applause first is enough to pass that. A real "how can you help" asked again within
#: ~46 s of that answer is not a question anybody needs answered twice.
OPENER_THEN_JUST_S = 60.0

#: After card 2's opener: the line after it waits for her voice to be over (and the host's), at most this long past the
#: clip's own length, then this beat -- one breath between the two lines, as between a chain's set-up and punchline.
OPENER_THEN_SLACK_S = 12.0
OPENER_THEN_PAUSE_S = 0.6


def opener_holds() -> bool:
    """Card 2's opener and its `then` line are said as one: no live window between them (owner 30 Nov ~02:05, the
    rehearsal at 00:40: the window opened 0.6 s before s02_l05 -- the hall's logo, a gap he could talk in). True from the
    opener's start until its `then` is pressed, its wait gives up, or OPENER_HOLD_MAX_S past the start. Never raises."""
    try:
        return time.monotonic() < float(STATE.get("opener_hold_until") or 0.0)
    except Exception:                                    # noqa: BLE001
        return False


#: ...that hold at most this long from the opener's start (its clip ~11 s + OPENER_THEN_SLACK_S + the press).
OPENER_HOLD_MAX_S = 40.0


async def _after_opener(then: str, instead: str | None, stops: tuple, seconds: float) -> None:
    """Card 2's opener is over: its `then` cue, pressed the way card 2 presses a line (ceremony_follow._play: the window
    closes, every gate of the order's press), with `instead_of` skipped. Nothing after a red stop, with card 2 paused or
    off, or when `then` was already taken (asked meanwhile). Never raises."""
    import asyncio

    try:
        from app import ceremony_follow, event_cues

        deadline = time.monotonic() + seconds + OPENER_THEN_SLACK_S
        await asyncio.sleep(0.5)
        # ...and for her to stand still (30 Nov ~08:50, card 1 + 2 on the robot: s02_l05 was refused "moving" 3 s after
        # the opener -- the press is refused while a walk or a gesture is under way, `_robot_moving`, and her talking
        # arms or a walk's rest settling are that); the same deadline, then the press as before (its own gate answers)
        while event_cues.line_audible() or ceremony_follow._host_talking() or _robot_moving():
            if time.monotonic() > deadline or _stop_gen() != stops:
                break
            await asyncio.sleep(0.25)
        await asyncio.sleep(OPENER_THEN_PAUSE_S)
        why = None
        if _stop_gen() != stops:
            why = "stopped"
        elif not ceremony_follow.STATE.get("on") or ceremony_follow.STATE.get("paused"):
            why = "follow_off"
        elif event_cues.line_audible():
            why = "still_speaking"
        scenes = _scenes() or []
        at = {st.get("cue"): (sc["n"], st["i"]) for sc in scenes for st in sc["steps"] if st.get("do") == "cue"}
        if why is None and then not in at:
            why = "no_step"
        if why is None and (STATE["marks"].get(_key(*at[then])) or {}).get("state") in ("done", "running"):
            why = "taken"
        if why is not None:
            turnlog.record("event_order", do="card2_open_then", ok=False, error=why, cue=then)
            return
        skipped = []
        if instead in at and (STATE["marks"].get(_key(*at[instead])) or {}).get("state") not in ("done", "running"):
            skipped = [{"n": at[instead][0], "i": at[instead][1]}]
        cand = {"n": at[then][0], "i": at[then][1], "cue": then}
        result = await ceremony_follow._play(cand, None, "card2_open", skipped=skipped)
        ok = bool(isinstance(result, dict) and result.get("ok"))
        turnlog.record("event_order", do="card2_open_then", ok=ok, cue=then,
                       error=None if ok else (result or {}).get("error"))
    except Exception:                                    # noqa: BLE001 -- staff / his question still play it
        logger.exception("event order: the line after card 2's opener")
    finally:
        STATE["opener_hold_until"] = 0.0                 # pressed, refused or given up: the window is card 2's again


async def opening_hand(n, i, k) -> dict:
    """One step the ceremony's opening did not get to, done by hand from its own card on the ceremony page
    (app/event_tour.py `view()["hand"]`: a walk to a spot, a handshake) -- the order's old walk and handshake steps
    live on there, for a card that stopped short only (owner 23 Nov: the opening replaced them). The gates of a walk
    or a body step of the order: the ceremony app, no live window, no line being said, one press at a time, the
    app's 60 s latch, a stop since the press; never while the opening itself runs. The page asks two taps."""
    from app import event_host, event_tour, event_walk, robot_body

    scenes = _scenes()
    if scenes is None:
        return _refused("no_order")
    stops = _stop_gen()                                   # before any await: a red stop since = nothing runs
    step = _find(scenes, n, i)
    if step is None or step.get("do") != "opening":
        return _refused("no_step", n, i)
    view = event_tour.view() or {}
    hand = None                                           # (no builtin next() here: `next` is the phone's "ถัดไป")
    for h in view.get("hand") or [] if view.get("owner") == "ceremony" else []:
        if h["k"] == k:
            hand = h
    if hand is None or hand.get("done"):
        return _refused("no_hand", n, i)
    do = "walk" if hand["kind"] == "walk" else "body"
    wave = hand["kind"] == "wave"                         # the opening's own wave and line (event_tour.wave_by_hand)
    if not _ceremony_app():
        why = "not_ceremony_app"
    elif _live_mark() is not None:
        why = "live"
    elif _opening_running():
        why = "opening"
    elif _line_busy():
        why = "running"
    elif STATE["pressing"] is not None:
        why = "busy"
    else:
        why = None
    if why is not None:
        _log(n, i, do, False, why, "opening_hand")
        return _refused(why, n, i)
    # (the wave's gates are the pageant's own and the in-the-box latch: event_tour.wave_by_hand)
    gate = None if do == "walk" or wave else robot_body.staff_ready("handshake")
    if _app_latched() or gate:
        _log(n, i, do, False, "not_ready", "opening_hand")
        return _refused("not_ready", n, i, LATCHED_TH if not gate else robot_body.staff_reason_th(gate))
    token = STATE["pressing"] = object()                  # before the first await
    try:
        if do == "walk":
            seen = event_walk.stops()
            # the card's walk to a handshake by hand comes the card's way in (head-on at the counter, owner 23 Nov)
            result = await event_walk.unless_stopped(seen, await event_host.go_spot(
                hand["spot"], stops_seen=seen, head_on=bool(hand.get("head_on"))))
            run = ((result.get("walk") or {}).get("run") or {}).get("id") if result.get("ok") else None
            if run is not None:
                event_tour.hand_walk(run)                 # the ceremony's own walk: a re-dial does not stop it
        elif _stop_gen() != stops:
            result = _refused("stopped", n, i)
        elif wave:
            result = await event_tour.wave_by_hand(still=lambda: _stop_gen() == stops and _ceremony_app())
        else:
            result = await robot_body.staff_request("handshake")
    except Exception:                                    # noqa: BLE001 -- the phone gets an answer
        logger.exception("event order: the opening's step %s by hand", k)
        result = {"ok": False, "error": "error", "error_th": ERRORS_TH["error"]}
    finally:
        if STATE["pressing"] is token:
            STATE["pressing"] = None
    ok = bool(isinstance(result, dict) and result.get("ok"))
    if ok:
        event_tour.hand_pressed(k)
    _log(n, i, do, ok, None if ok else (result or {}).get("error"), "opening_hand")
    out = {"ok": ok, "n": n, "i": i, "do": do, "k": k, "result": result}
    if not ok:
        out.update(error=(result or {}).get("error") or "error", error_th=(result or {}).get("error_th") or ERRORS_TH["error"])
    return out


def reset_order() -> dict:
    """The phone's "เริ่มลำดับใหม่": every mark gone, back to the first step -- and the
    kept copy too (it must not come back after the next restart). Her live window, if
    one is open, closes with it. A press still in flight keeps its gate (reset())."""
    if _live_mark() is not None:
        _live_close("reset")
    # the walk's music card 1's `hand_after_out` leaves on under the gamepad's drive has no card to end it (30 Nov
    # evening): a new order is a new start, as the red stop and "เริ่มต้นใหม่" (event_tour.walk_music_left_off)
    try:
        from app import event_tour

        event_tour.walk_music_left_off("reset")
    except Exception:                                    # noqa: BLE001 -- the reset itself stands
        logger.exception("order: the walk's music at the reset")
    reset()
    STATE["restored"] = True
    scenes = _scenes()
    if scenes is not None:
        _persist(scenes, force=True)
    turnlog.record("event_order", n=None, i=None, do=None, ok=True, error=None, via="reset")
    return {"ok": True}
