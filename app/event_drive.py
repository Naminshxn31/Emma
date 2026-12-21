"""Driving the robot by hand from the staff phone (owner 26 Nov ~02:30, the night before the launch:
"อย่าให้พลาดดีกว่า หรือถ้าระบบรู้ว่ามันมีปัญหาการเดินก็ขึ้นคอนโซลมาเดี๋ยวบังคับ").

A walk that stops short in front of the guests (a held strip, a pose jump, the board's patience) used to leave the
staff with two moves: press the card again, or push the robot. This is the third: a hold-to-drive pad on the staff
server (app/event_control_server.py, its key and cookie), page client/event-drive.html.

  GET  /event/drive-page             the page (404 with EVENT_DRIVE_CONSOLE off)
  GET  /event/drive?sid=             what the page shows: can it drive now and why not, the front distance,
                                     the battery, a status line (also the walk's heartbeat: a staff page)
  POST /event/drive {sid, press, seq, vx, w, fast}   one hold, every ~150 ms while a finger is down
  POST /event/drive/release {sid, press, seq}        the finger is up: zero now
  /event/state and /ceremony/state carry `drive` (`state_block`): {available, suggest, why_th, active, url}

**Who decides what.** The page asks a speed; the server clamps it (FWD_MAX / BACK_MAX / TURN_MAX, half of each
unless `fast`), looks at the lidar every tick and sends it to the board's velocity control (app/slamware_sdk.py,
the SDK port board_walk uses). One motion at a time: a hold with both a speed and a turn drives straight.

**Two halves, two threads, on purpose.**
* The SDK talk -- the velocity session, the lidar, the dead man's switch -- runs on its own thread (`_Driver`).
  SlamwareSdk is a blocking socket and this listener shares the event loop with Emma's call: a lidar read that
  hangs 0.4 s must not hold her voice, and a loop that stalls (a heavy request) must not hold the zero. The thread's
  own clock zeroes the speed DEADMAN_S after the last hold whatever the loop does; past ~1 s of nothing the board's
  watchdog stops the wheels itself (slamware_sdk's measurements).
* Every gate that reads the rest of the server -- a walk under way, a card running, a person's stop, the app's
  60 s latch -- is read ON THE EVENT LOOP (`_refusal`, at every hold and by `_watch` every 0.1 s while a press or a
  session is on). Those modules' state is the loop's: robot_face_link's dict of faces read from another thread can
  change size under the read, and "unreadable" there means "not latched".

**Every stop stops it.** The red stop (/event/stop calls `halt` first, synchronously), a voice "หยุด" and the desk
STOP (they count in event_walk.stops(): any change since the press = halted), a walk set going from any page
(event_walk.walking(): the walk wins, the drive ends), a card's tour starting, the robot's B / its own screen (the
app's latch, and the board's "operation_fail" on our next send -- the action taken away: `last_renew == "taken"`,
held TAKEN_LATCH_S like the app's own latch). A stop ends the PRESS: holds of that press are refused until the
finger is lifted and put down again -- a red stop pressed on another phone is not undone by the next hold already
on its way. Nor by a new press (review 26 Nov round 6): a person's stop (red, voice, desk) latches the hand drive
TAKEN_LATCH_S on the server, the app's own 60 s latch mirrored -- that one refuses only once the robot face has
reported it, and a press in between drove. A press whose release reached the server before its first hold (a short
tap overtaken on the Wi-Fi) is never driven either (`released`).

**The arms.** Every lidar check here assumes her arms DOWN (the 0.78 m rectangle). An arm out -- the pageant hand, the
globe's raise_right_arm, a handshake, her talking hand -- refuses the drive ("arm", `_arm_out`); the staff's "rest"
passes robot_face_link's walking gate while only the hand drive holds it (`driven_within`).

**The lidar.** Forward: the strip the arms sweep (robot_lanes.front_distance, half-width 0.39 + 3 cm, the glide's)
must be free FRONT_STOP_M past the front face; nearer than FRONT_SLOW_M the speed is NEAR_SPEED at most. A turn: the
arms' rectangle turned TURN_LOOK_DEG the way it goes (robot_lanes.turn_sweep_gap, the glide's own room check) must
keep TURN_MIN_GAP_M. No fresh frame = no forward and no turn (the press waits, it does not end). Back: the lidar
does not see behind (±103°) -- BACK_MAX is slow on purpose and the bumper is the only guard: look behind first.
The same lidar blocks end the press (lift, then press again: the robot never lurches on by itself when somebody
steps out of the strip).

NOT YET RUN ON THE ROBOT (written 26 Nov with the robot off). Assumed, not seen: that the server process opens the
SDK port beside the Aobo app's own connection the way its board_walk child does every walk, and that a
velocity-control session from here behaves as board_walk's do.
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
import threading
import time
from urllib.parse import urlparse

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.event_drive")

#: The page's address on the staff listener (the cards' "บังคับเอง" opens it).
PAGE_PATH = "/event/drive-page"

#: Caps (m/s, m/s, rad/s). Forward 0.25: half the board's own top (0.5) -- a person steering a 0.78 m robot through
#: guests from a phone's arrows, not a glide. Back 0.10: the lidar does not see behind. Turn 0.5: the glide's
#: validated cruise (board_walk GLIDE_W_SPIN). Without "เร็วขึ้น" each is SLOW of that.
FWD_MAX, BACK_MAX, TURN_MAX = 0.25, 0.10, 0.5
SLOW = 0.5
#: No hold for this long = zero (the page sends every ~150 ms; one lost hold is not a stop, two are).
DEADMAN_S = 0.4
#: No hold nor release for this long = the velocity session is closed (the board drops its action).
IDLE_CLOSE_S = 3.0
#: The thread lives this long after the page last asked anything (it reads the lidar for the page's number).
WATCH_S = 5.0
TICK_S = 0.1
#: The lidar: read every tick while driving, every SCAN_IDLE_S while the page only watches.
SCAN_IDLE_S = 0.4
SCAN_STALE_S = 0.5
SCAN_TIMEOUT_S = 0.4
#: A frame shorter than this is not "nothing there" (board_walk SCAN_MIN_PTS: 1,200-1,600 points in one).
SCAN_MIN_PTS = 200
#: Forward: held nearer than FRONT_STOP_M from the front face; slower than NEAR_SPEED nearer than FRONT_SLOW_M.
#: At 0.25 m/s the base needs ~0.11 m to stop (0.56 m/s^2, the logs) after ~0.06 m of command lag: 0.45 leaves her
#: ~0.28 m short of what is in the strip.
FRONT_STOP_M, FRONT_SLOW_M, NEAR_SPEED = 0.45, 0.80, 0.10
#: The strip: the arms' half-width (robot_lanes.ROBOT_HALF_WIDTH 0.39) + 3 cm -- board_walk's GLIDE_HALF_WIDTH.
STRIP_MARGIN_M = 0.03
#: A turn looks this far round ahead of itself (board_walk GLIDE_SWEEP_DEG) and keeps this much room round the arms'
#: rectangle (board_walk's TURN_SWEEP_MIN_M is 0.03; a person's hand turn gets 2 cm more).
TURN_LOOK_DEG, TURN_MIN_GAP_M = 70.0, 0.05
#: Ramps up (down is at once): m/s^2, rad/s^2.
ACCEL, W_ACCEL = 0.5, 1.5
#: B / the robot's own screen took the action away: no hand drive for this long (the app's own latch is 60 s).
TAKEN_LATCH_S = 60.0
#: A person's stop latches the hand drive TAKEN_LATCH_S too, from `halt` (review 26 Nov round 6): the red stop and a
#: stop by voice / from the desk latch the app 60 s, but `event_walk._app_latched` says so only once the robot face has
#: reported it -- a new press from another phone right after the red stop drove until then.
STOP_LATCH = frozenset({"staff", "voice", "desk"})
#: The pages whose highest released press is kept (`released`): one per page load; the oldest forgotten first.
RELEASED_KEEP = 16
#: A walk that ended short this recently (or is held now) = the cards suggest the console.
SUGGEST_WITHIN_S = 180.0
#: The SDK port (board_walk's SDK_PORT) on the host of ROBOT_CHASSIS_URL; per-call timeout.
SDK_PORT, SDK_TIMEOUT_S = 1445, 1.0
#: Closing a session waits this long for the board to drop the action (VelocitySession.stop): a walk's MoveTo
#: right after must not meet our action still current.
END_WAIT_S = 1.5

_SID_RE = re.compile(r"^[A-Za-z0-9_-]{6,40}$")

#: Why a press / a session ended, for the phone. "idle" says nothing.
WHY_TH = {
    "staff": "หยุดแล้ว — มีคนกดหยุดสีแดง",
    "voice": "หยุดแล้ว — มีคนสั่งหยุดด้วยเสียง",
    "desk": "หยุดแล้ว — สั่งหยุดจากคอม",
    "shutdown": "หยุดแล้ว — เซิร์ฟเวอร์กำลังปิด",
    "walking": "หุ่นกำลังเดินอยู่ — กดหยุดก่อน",
    "other_walker": "หุ่นกำลังเดินตามเส้นทางของแอปอยู่ — กดหยุดก่อน",
    "pose_busy": "หุ่นกำลังหาตำแหน่งตัวเอง (วัดแท่น/ตั้งตำแหน่ง) — รอให้เสร็จก่อน",
    "tour": "การ์ดยังทำงานต่อเนื่องอยู่ — กดหยุดสีแดงก่อน แล้วค่อยบังคับเอง",
    "roam": "หุ่นกำลังเดินวนอยู่ — กดหยุดสีแดงก่อน",
    "approach": "เปิด 'เดินเข้าหาแขก' อยู่ — ปิดก่อน แล้วค่อยบังคับเอง",
    "latched": "ล็อกหยุดบนหุ่นยังทำงานอยู่ (หลังกดหยุด / ปุ่ม B / หน้าจอหุ่น) — รอประมาณ 1 นาทีแล้วกดใหม่",
    "arm": "แขนหุ่นยังยก/กำลังทำท่าอยู่ — เอามือลงก่อน (ปุ่ม 'พัก' หรือ 'เอามือลง') หรือรอให้มือลง แล้วค่อยบังคับเอง",
    "taken": "มีคนกด B หรือหน้าจอหุ่นระหว่างบังคับ — หยุดแล้ว รอ 1 นาทีแล้วกดใหม่",
    "board": "คุยกับบอร์ดเดินไม่ได้ — หุ่นหยุดเองใน 1 วิ ถ้ายังขยับให้กด E-stop บนตัวหุ่น",
    "off": "ปิดการบังคับเองอยู่ (EVENT_DRIVE_CONSOLE)",
    "no_board": "เครื่องนี้ไม่มีบอร์ดเดิน (ROBOT_CHASSIS_URL)",
    "other_driver": "มีคนบังคับหุ่นจากอีกเครื่องอยู่ — รอ 3 วินาทีหลังเขาปล่อยมือ",
    "desk_drive": "มีคนบังคับหุ่นจากคอม (จอยหน้าคุมหุ่น) อยู่ — รอให้เขาปล่อยก่อน",
    "pad_drive": "มีคนขับหุ่นด้วยจอยอยู่ — ให้เขาปล่อยก้านแล้วรอ 3 วินาที",
    "no_scan": "อ่านเลเซอร์ไม่ได้ — เดินหน้า/หมุนไม่ได้ตอนนี้ (ถอยได้)",
    "in_box": "ติ๊ก 'หุ่นอยู่ในกล่อง' ไว้อยู่ — บังคับเองไม่ได้ (การ์ด 1 จะเดินตรงออกจากที่ยืน 1.3 ม.) ถ้าต้องขยับหุ่น กด "
              "'หุ่นออกจากกล่องแล้ว' ก่อน แล้วติ๊กใหม่เมื่อหุ่นกลับเข้ากล่อง",
    "lifted": "",
}


#: Connection retries while it fails (the page polls every second; one log line per failing streak).
CONNECT_RETRY_S = 2.0


def _new_state() -> dict:
    return {
        "gen": 0, "thread": None, "watch_task": None,
        # who drives: the page's random id, its press (a finger down), the highest hold seen
        "sid": None, "press": None, "seq": -1,
        "want": (0.0, 0.0), "fast": False,
        "hold_at": 0.0,             # monotonic, the last hold (0 = released / stopped)
        "touch_at": 0.0,            # the last hold or release (the session's idle clock)
        "watch_at": 0.0,            # the last anything from the page (the thread's lifetime)
        "ended": None,              # (sid, press, code, text): that press is over until a finger goes down again
        "refused_logged": None,     # (sid, press) whose refusal is in the turn log already
        "halt": None,               # a stop asked from the loop, for the thread to carry out
        "stops_seen": None,         # event_walk.stops() when the press began
        "gate": None,               # the loop's latest refusal (the thread drops even its connection on it)
        "taken_until": 0.0,
        "stop_latch_until": 0.0,    # a person's stop (STOP_LATCH): no hand drive till then
        "released": {},             # sid -> the highest press released (a release that overtook its own first hold)
        "moved_at": 0.0,            # monotonic, the last speed other than zero sent (`driven_within`)
        # what the thread reports
        "open": False, "sent": (0.0, 0.0), "front_m": None, "turn_gap": (None, None),
        "scan_at": 0.0, "blocked": None, "error": None,
        "last_end": None,           # {"why", "why_th", "at": wall clock}
    }


_lock = threading.Lock()
_wake = threading.Event()
S: dict = _new_state()


def reset() -> None:
    """Tests (conftest): the thread ends at its next tick (its generation is gone), nothing is remembered."""
    global S
    with _lock:
        task = S.get("watch_task")
        gen = S["gen"] + 1
        S = _new_state()
        S["gen"] = gen
    _wake.set()
    if task is not None and not task.done():
        try:
            task.cancel()
        except RuntimeError:                             # its loop closed with an earlier test
            pass


# ---- the switch and the gates (event loop) -------------------------------------------------------------------

def enabled() -> bool:
    return bool(settings.event_drive_console)


def _sdk_host() -> str | None:
    url = (settings.robot_chassis_url or "").strip()
    if not url:
        return None
    try:
        return urlparse(url if "//" in url else "http://" + url).hostname or None
    except ValueError:
        return None


def available() -> bool:
    return enabled() and _sdk_host() is not None


def _refusal() -> str | None:
    """Why no hand drive now (a WHY_TH key), or None. ON THE EVENT LOOP only (module docstring). A check that cannot
    be read is skipped (logged), except the walk's own: a walk is the one thing the hand must never meet."""
    if not enabled():
        return "off"
    if _sdk_host() is None:
        return "no_board"
    from app import event_walk

    if event_walk.walking():
        return "walking"
    if event_walk.pose_busy():
        return "pose_busy"
    if event_walk._other_walker():
        return "other_walker"
    try:
        from app import robot_chassis

        if robot_chassis.desk_driving():
            # the desk joystick's MoveBy burst (review 27 Nov #8): two people on the wheels at once
            return "desk_drive"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand drive: is the desk joystick on")
    from app import robot_face_link

    from app import event_walk

    if robot_face_link.hand_drive_moved_within(event_walk.HAND_DRIVE_GAP_S):
        # the gamepad drives her with her face up (START+A): since 30 Nov that is the board's velocity control, and a
        # second velocitycontrol is HANDED BACK the gamepad's own live action -- both would send to one id and neither
        # would hear operation_fail (review 30 Nov). Armed and still past the gap is no driver (owner 1 Dec, the walks'
        # rule): a push of the stick then takes the wheels over. Never raises.
        return "pad_drive"
    try:
        from app import event_box

        if event_box.armed():
            # staff said she is in the box and card 1's walk out waits (owner 26 Nov "B C D ทำเลย", review #5): driven
            # out after the tick, its press walked 1.3 m forward -- blind behind -- from wherever she was. A latch held
            # with the walk out used (partly out, not still, unknown) lets the hand recover her (review 26 Nov)
            return "in_box"
    except Exception:                                    # noqa: BLE001 -- not knowing: the walk out may be armed
        logger.exception("hand drive: is she in the box")
        return "in_box"
    try:
        from app import event_tour

        if event_tour.active():
            return "tour"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand drive: is a card's tour on")
    try:
        from app import event_roam

        if event_roam.STATE.get("on"):
            return "roam"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand drive: is the roam on")
    try:
        from app import face_approach

        if face_approach.armed():
            return "approach"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand drive: is walking up to guests on")
    try:
        if _arm_out():
            return "arm"
    except Exception:                                    # noqa: BLE001
        logger.exception("hand drive: is an arm out")
    if event_walk._app_latched() or time.monotonic() < S["stop_latch_until"]:
        return "latched"
    if time.monotonic() < S["taken_until"]:
        return "taken"
    return None


def _arm_out() -> bool:
    """An arm out of the rectangle every lidar check here assumes (robot_lanes.ROBOT_HALF_WIDTH 0.39: her arms DOWN --
    the strip ahead, the turn's sweep): the pageant hand up or being asked up (event_pageant), or an arm gesture the app
    said "started" for and has not said over within event_host.CEREMONY_HOME_ARM_S -- the globe's raise_right_arm, a
    handshake, a staff press, her talking hand. The probes event_host._ceremony_home_busy reads (review 26 Nov round 6),
    its `_arm_moving` without the talking-hand exception: go_home's walk rests the arm before it moves, a hand drive has
    no rest before it."""
    from app import event_host, event_pageant, robot_body

    if event_pageant.active() or event_pageant.STATE.get("asking"):
        return True
    st = robot_body.STATE
    at = st.get("at")
    return (st.get("state") == "started" and st.get("last_action") not in (None, "rest", "stop")
            and isinstance(at, (int, float)) and time.time() - float(at) < event_host.CEREMONY_HOME_ARM_S)


def _person_stop() -> str | None:
    """A person's stop (red, voice, desk, shutdown) since this press began: its reason."""
    from app import event_walk

    seen = S["stops_seen"]
    if seen is None or event_walk.stops() == seen:
        return None
    return event_walk.STATE.get("last_stop") or "staff"


def _end_press(code: str, text: str | None = None) -> None:
    """Under _lock: the press held now is over (a hold of it is refused until a finger goes down again), zero asked.
    A press already over keeps its first reason: the red stop's "staff" must not turn into the "latched" that the stop's
    own latch (STOP_LATCH) makes the loop's watcher see a tick later."""
    ended = S["ended"]
    if S["sid"] is not None and S["press"] is not None and (ended is None or ended[:2] != (S["sid"], S["press"])):
        S["ended"] = (S["sid"], S["press"], code, WHY_TH.get(code, code) if text is None else text)
    S["want"] = (0.0, 0.0)
    S["hold_at"] = 0.0


def halt(reason: str) -> bool:
    """Stop the hand drive now (the red stop calls it first, synchronously; any thread may). The press held now is
    over, the speed asked is zero at once, the thread is woken to send the zero and close the session. True = a
    press or a session was on."""
    with _lock:
        was = bool(S["open"] or S["hold_at"] > 0.0)
        _end_press(reason)
        if was:
            S["halt"] = reason
        if reason in STOP_LATCH:
            # whether or not anything drove: the app latches on this stop too, and says so only later
            S["stop_latch_until"] = time.monotonic() + TAKEN_LATCH_S
    _wake.set()
    return was


def driven_within(seconds: float) -> bool:
    """A session of ours open, or a speed other than zero sent from here within `seconds` (robot_face_link: the wheels
    that walk_frames' motion check saw move were the hand's -- the arm's rest is let through then). Any thread."""
    with _lock:
        return bool(S["open"]) or (S["moved_at"] > 0.0 and time.monotonic() - S["moved_at"] <= seconds)


def active() -> bool:
    """A velocity session of ours is open (robot_face_link.server_walking: no arm gesture and no camera's handshake
    while a person drives her)."""
    return bool(S["open"])


# ---- the page's calls (event loop) ---------------------------------------------------------------------------

def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2 ** 53 else None


def clamp(vx: float, w: float, fast: bool) -> tuple[float, float]:
    """The speed a hold may ask: the caps (SLOW of them unless `fast`), one motion at a time (a speed and a turn
    together drive straight: the strip check is what a straight line passes)."""
    k = 1.0 if fast else SLOW
    vx = max(-BACK_MAX * k, min(FWD_MAX * k, vx))
    w = max(-TURN_MAX * k, min(TURN_MAX * k, w))
    if vx != 0.0:
        w = 0.0
    return vx, w


def _live() -> dict:
    with _lock:
        sent, front, gaps, blocked, scan_at = S["sent"], S["front_m"], S["turn_gap"], S["blocked"], S["scan_at"]
    fresh = scan_at > 0.0 and time.monotonic() - scan_at <= SCAN_STALE_S * 3
    return {"sent": {"vx": round(sent[0], 3), "w": round(sent[1], 3)},
            "front_m": round(front, 2) if (front is not None and fresh) else None,
            "front_clear": bool(fresh and front is None),
            "turn_ok": {"left": None if not fresh or gaps[0] is None else gaps[0] >= TURN_MIN_GAP_M,
                        "right": None if not fresh or gaps[1] is None else gaps[1] >= TURN_MIN_GAP_M},
            "blocked_th": blocked}


def _refused(code: str, text: str | None, sid: str, press: int) -> dict:
    with _lock:
        first = S["refused_logged"] != (sid, press)
        S["refused_logged"] = (sid, press)
    if first:
        turnlog.record("event_drive", phase="refused", why=code)
    th = WHY_TH.get(code, code) if text is None else text
    return {"ok": False, "error": code, "error_th": th or "ยกนิ้วแล้วกดใหม่", **_live()}


def hold(body: dict) -> tuple[dict, int]:
    """One hold from the page (a finger is down). (answer, http status)."""
    if not enabled():
        return {"ok": False, "error": "off", "error_th": WHY_TH["off"]}, 404
    sid, press, seq = body.get("sid"), _int(body.get("press")), _int(body.get("seq"))
    vx, w = _num(body.get("vx", 0.0)), _num(body.get("w", 0.0))
    if not (isinstance(sid, str) and _SID_RE.match(sid)) or press is None or seq is None or vx is None or w is None:
        return {"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าแล้วกดใหม่"}, 400
    fast = body.get("fast") is True
    now = time.monotonic()
    with _lock:
        S["watch_at"] = now
        other = S["sid"] not in (None, sid) and (S["open"] or now - S["touch_at"] < IDLE_CLOSE_S)
        ended = S["ended"]
        current = S["sid"] == sid and S["press"] == press
        stale = current and seq <= S["seq"]
        lifted = press <= S["released"].get(sid, -1)
    if other:
        return _refused("other_driver", None, sid, press), 200
    if ended is not None and ended[:2] == (sid, press):
        return _refused(ended[2], ended[3] or "ยกนิ้วแล้วกดใหม่", sid, press), 200
    if lifted:
        # its finger is up already: the release overtook this hold on the Wi-Fi (a short tap), or an older press --
        # never driven (review 26 Nov round 6: it drove DEADMAN_S with the finger up)
        return _refused("lifted", None, sid, press), 200
    if stale:
        return {"ok": True, "stale": True, **_live()}, 200          # overtaken on the way: a newer hold is in
    code = _refusal()
    if code is not None:
        with _lock:
            S["gate"] = code
        if current:
            halt(code)
        return _refused(code, None, sid, press), 200
    from app import event_walk

    with _lock:
        S["gate"] = None
        if not current:                                  # a new press: a stop from now on ends it
            S["stops_seen"] = event_walk.stops()
        S.update(sid=sid, press=press, seq=seq, want=clamp(vx, w, fast), fast=fast, hold_at=now, touch_at=now)
    why = _person_stop()
    if why is not None:                                  # a stop landed between two holds of this press
        halt(why)
        return _refused(why, None, sid, press), 200
    _ensure_thread()
    _ensure_watch()
    _wake.set()
    return {"ok": True, **_live()}, 200


def release(body: dict) -> tuple[dict, int]:
    """The finger is up (or the page left): zero at once, and that press is over -- a hold of it still on its way is
    refused, not driven."""
    if not enabled():
        return {"ok": False, "error": "off", "error_th": WHY_TH["off"]}, 404
    sid, press = body.get("sid"), _int(body.get("press"))
    if not (isinstance(sid, str) and _SID_RE.match(sid)):
        return {"ok": False, "error": "bad_request"}, 400
    with _lock:
        # the highest press this page has lifted, whoever the server thinks is pressing: a hold of it or of an older one
        # that comes after is refused (`hold`) -- `mine` alone knew only the press the server had seen a hold of
        up = press if press is not None else (S["press"] if S["sid"] == sid else None)
        if up is not None:
            rel = S["released"]
            top = max(rel.pop(sid, -1), up)
            rel[sid] = top
            while len(rel) > RELEASED_KEEP:
                rel.pop(next(iter(rel)))
        mine = S["sid"] == sid and (press is None or S["press"] == press)
        if mine:
            S["touch_at"] = time.monotonic()
            ended = S["ended"]
            if ended is not None and ended[:2] == (sid, S["press"]):
                S["want"], S["hold_at"] = (0.0, 0.0), 0.0      # keep the stop's reason for the page
            else:
                _end_press("lifted", "")
    _wake.set()
    return {"ok": True, "mine": mine, **_live()}, 200


def _status_th(code: str | None, other: bool, error: str | None, driving: bool, sent: tuple) -> str:
    if code is not None:
        return WHY_TH.get(code, code)
    if other:
        return WHY_TH["other_driver"]
    if error:
        return error
    if driving and (sent[0] or sent[1]):
        return ("กำลังเดินหน้า" if sent[0] > 0 else "กำลังถอย" if sent[0] < 0
                else "กำลังหมุนซ้าย" if sent[1] > 0 else "กำลังหมุนขวา")
    return "พร้อม — กดค้างที่ลูกศร ปล่อยนิ้ว = หยุด"


def view(sid: str | None) -> dict:
    """GET /event/drive: what the page shows. The page is watching: the thread reads the lidar for its number."""
    from app import event_walk

    code = _refusal()
    now = time.monotonic()
    with _lock:
        S["gate"] = code
        S["watch_at"] = now
        mine = sid is not None and S["sid"] == sid
        other = S["sid"] is not None and not mine and (S["open"] or now - S["touch_at"] < IDLE_CLOSE_S)
        last_end = dict(S["last_end"]) if S["last_end"] else None
        error, driving, sent = S["error"], S["open"], S["sent"]
    # (no thread started from here -- review 27 Nov B2: a page merely open held a second SDK connection to the board and
    # read the lidar every SCAN_IDLE_S all the while; the first hold starts it, and the connection lasts the press and
    # its session's close: the front distance is a number while a finger drives)
    h = event_walk.health_view()
    known = bool(h.get("known") and h.get("board"))
    return {"ok": True, "enabled": enabled(), "can_drive": code is None and not other, "why": code,
            "why_th": WHY_TH.get(code, code) if code else None,
            "status_th": _status_th(code, other, error, driving, sent), "driving": driving, "mine": mine,
            "other": other, "last_end": last_end,
            "battery": h.get("battery") if known else None, "charging": h.get("charging") if known else None,
            "caps": {"fwd": FWD_MAX, "back": BACK_MAX, "turn": TURN_MAX, "slow": SLOW},
            "front_stop_m": FRONT_STOP_M, "server_time": time.time(), **_live()}


def state_block() -> dict:
    """The `drive` key of /event/state AND /ceremony/state (the cards' "บังคับเอง" -- one function, both pages).
    suggest: the latest walk is held now, or ended short (not replaced by another, not a shutdown) within
    SUGGEST_WITHIN_S. why_th: that, else why the hand cannot drive now, else ""."""
    from app import event_walk

    run = event_walk.current()
    suggest, why = False, ""
    if run is not None:
        if run.state == "walking" and run.held_at is not None:
            suggest, why = True, "หุ่นติดอยู่ระหว่างทาง — กดหยุดก่อน แล้วบังคับเองได้"
        elif (run.state in ("stopped", "failed", "interrupted") and run.reason not in ("replaced", "shutdown")
              and run.ended is not None and time.monotonic() - run.ended <= SUGGEST_WITHIN_S):
            try:
                reason = run.view().get("reason_th") or ""
            except Exception:                            # noqa: BLE001 -- the suggestion is not worth the poll
                reason = ""
            suggest, why = True, "เดินไม่ถึง%s — บังคับเองได้" % ((" (%s)" % reason) if reason else "")
    on = available()
    if not why or not on:
        code = _refusal()
        why = WHY_TH.get(code, code) if code else (why if on else "")
    return {"available": on, "suggest": bool(suggest and on), "why_th": why, "active": active(), "url": PAGE_PATH}


# ---- the loop's watcher --------------------------------------------------------------------------------------

def _ensure_watch() -> None:
    task = S["watch_task"]
    if task is not None and not task.done():
        return
    try:
        S["watch_task"] = asyncio.get_running_loop().create_task(_watch(S["gen"]))
    except RuntimeError:                                 # no loop (a sync test): the holds still gate
        pass


def _gates_once() -> str | None:
    """One look at the gates (on the loop): a refusal or a person's stop = `halt` with it. Its reason, or None.
    A refusal is also the thread's `gate` (it drops even its lidar connection beside a walk); a person's stop is
    not a lasting condition, only the end of the press."""
    code = _refusal()
    why = code or _person_stop()
    if why is not None:
        with _lock:
            S["gate"] = code
        halt(why)
    return why


async def _watch(gen: int) -> None:
    """While a press is held or a session is open: the gates every TICK_S on the loop (a walk set going between two
    holds, a voice stop, the app's latch) -- not only when the next hold comes."""
    while S["gen"] == gen:
        with _lock:
            on = S["open"] or S["hold_at"] > 0.0
        if not on:
            return
        try:
            _gates_once()
        except Exception:                                # noqa: BLE001 -- the dead man's switch still holds
            logger.exception("hand drive: the gates")
        await asyncio.sleep(TICK_S)


# ---- the thread: the board ---------------------------------------------------------------------------------

def _open_sdk():
    """A connection to the board's SDK port (tests replace this)."""
    from app import slamware_sdk as sw

    sdk = sw.SlamwareSdk(_sdk_host(), SDK_PORT, timeout=SDK_TIMEOUT_S)
    sdk.call("getsdpversion")
    return sdk


def _read_points(sdk):
    """Robot-frame lidar points (x forward, y left), or None for a frame too short to trust (tests replace this)."""
    from app import robot_lanes as rl
    from app.slamware_sdk import laser_scan

    pts = rl.scan_points(laser_scan(sdk, SCAN_TIMEOUT_S))
    return pts if len(pts) >= SCAN_MIN_PTS else None


def front_gap(points) -> float | None:
    """How far ahead of the front face the arms' strip is free (None = nothing within 3 m of the lidar)."""
    from app import robot_lanes as rl

    d = rl.front_distance(points, half_width=rl.ROBOT_HALF_WIDTH, margin=STRIP_MARGIN_M)
    return None if d is None else max(0.0, d - rl.ROBOT_BASE_LENGTH / 2.0)


def turn_gaps(points) -> tuple[float, float]:
    """Room left round the arms' rectangle turning TURN_LOOK_DEG left, right."""
    from app import robot_lanes as rl

    a = math.radians(TURN_LOOK_DEG)
    return rl.turn_sweep_gap(points, a, step_deg=2.0), rl.turn_sweep_gap(points, -a, step_deg=2.0)


def _walk_on() -> bool:
    """event_walk.walking() from the thread: two plain attribute reads (STATE["run"], its .state) -- the one gate
    safe to read off the loop. A walk set going while the loop is busy (its watcher looks every TICK_S) costs this
    one tick, not the loop's next look. Unreadable = a walk (the hand must never meet one)."""
    try:
        from app import event_walk

        return bool(event_walk.walking())
    except Exception:                                    # noqa: BLE001
        return True


def _ramp(prev: float, want: float, step: float) -> float:
    if want == 0.0:
        return 0.0
    if prev != 0.0 and (prev > 0.0) != (want > 0.0):
        return 0.0                                       # the other way: through zero first
    if abs(want) <= abs(prev):
        return want                                      # slowing: at once
    return prev + math.copysign(min(step, abs(want) - abs(prev)), want)


class _Driver:
    """The thread's half: one SDK connection, at most one velocity session, the lidar."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.sdk = None
        self.v = None
        self.vx = self.w = 0.0
        self.points = None
        self.front: float | None = None
        self.gaps: tuple = (None, None)
        self.scan_at = 0.0
        self.opened_at: float | None = None
        self.top = [0.0, 0.0, 0.0]                       # the fastest forward, back, turn sent this session
        self.blocks = 0
        self.connect_failed_at: float | None = None

    # -- the connection
    def _connect(self, now: float) -> bool:
        if self.sdk is not None:
            return True
        if self.connect_failed_at is not None and now - self.connect_failed_at < CONNECT_RETRY_S:
            return False
        try:
            self.sdk = _open_sdk()
        except Exception as e:                           # noqa: BLE001
            if self.connect_failed_at is None:
                logger.warning("hand drive: the board's SDK port: %s: %s", type(e).__name__, str(e)[:120])
            self.connect_failed_at = self.clock()
            with _lock:
                S["error"] = WHY_TH["board"]
            return False
        self.connect_failed_at = None
        with _lock:
            S["error"] = None
        return True

    def disconnect(self) -> None:
        if self.sdk is not None:
            try:
                self.sdk.close()
            except Exception:                            # noqa: BLE001
                pass
        self.sdk = None
        self.points, self.front, self.gaps, self.scan_at = None, None, (None, None), 0.0
        with _lock:
            S["front_m"], S["turn_gap"], S["scan_at"] = None, (None, None), 0.0

    def _scan(self, now: float) -> None:
        try:
            pts = _read_points(self.sdk)
        except Exception as e:                           # noqa: BLE001 -- a frame missed: stale, not a stop
            logger.warning("hand drive: lidar read: %s: %s", type(e).__name__, str(e)[:120])
            if "closed" in str(e):
                if self.v is not None:
                    self._lost("board")
                self.disconnect()
            return
        if pts is None:
            return
        self.points, self.scan_at = pts, now
        self.front, self.gaps = front_gap(pts), turn_gaps(pts)
        with _lock:
            S["front_m"], S["turn_gap"], S["scan_at"] = self.front, self.gaps, now

    # -- the session
    def _open(self, fast: bool) -> bool:
        from app import event_walk
        from app.slamware_sdk import VelocitySession

        try:
            v = VelocitySession(self.sdk, wait_idle_s=END_WAIT_S)
            v.open()
        except Exception as e:                           # noqa: BLE001
            logger.warning("hand drive: velocity control refused: %s: %s", type(e).__name__, str(e)[:120])
            with _lock:
                S["error"] = WHY_TH["board"]
            return False
        self.v, self.vx, self.w, self.opened_at = v, 0.0, 0.0, self.clock()
        self.top, self.blocks = [0.0, 0.0, 0.0], 0
        with _lock:
            S["open"] = True
        turnlog.record("event_drive", phase="start", fast=fast, stops=event_walk.stops())
        logger.warning("hand drive: session open (a person drives the robot from the staff page)")
        return True

    def _log_end(self, why: str, **extra) -> None:
        secs = round(self.clock() - (self.opened_at or self.clock()), 1)
        with _lock:
            S["open"] = False
            if why != "idle":
                S["last_end"] = {"why": why, "why_th": WHY_TH.get(why, why), "at": time.time()}
        turnlog.record("event_drive", phase="end", why=why, secs=secs, top_fwd=round(self.top[0], 2),
                       top_back=round(self.top[1], 2), top_turn=round(self.top[2], 2), blocks=self.blocks, **extra)
        logger.warning("hand drive: session closed (%s) after %.1f s", why, secs)

    def end(self, why: str) -> None:
        """Zero, then close the session (waiting for the board to drop the action). Never raises."""
        v, self.v = self.v, None
        if v is None:
            return
        try:
            v.set(0.0, 0.0)
        except Exception:                                # noqa: BLE001 -- the stop below tries again
            pass
        self.vx = self.w = 0.0
        with _lock:
            S["sent"] = (0.0, 0.0)
        try:
            v.stop(wait_idle_s=END_WAIT_S)
        except Exception:                                # noqa: BLE001 -- the board's watchdog stops her in ~1 s
            logger.warning("hand drive: closing the session failed -- the board's watchdog stops it", exc_info=True)
        self._log_end(why)

    def _lost(self, why: str, **extra) -> None:
        """The connection failed under the session: nothing to send a zero on -- the board's watchdog stops the
        wheels ~1 s after the last setvelocity (slamware_sdk). The press is over."""
        self.v = None
        self.vx = self.w = 0.0
        with _lock:
            S["error"] = WHY_TH["board"]
            S["sent"] = (0.0, 0.0)
            _end_press("board")
        self._log_end(why, **extra)

    def close(self) -> None:
        self.end("idle")
        self.disconnect()

    # -- one tick
    def tick(self) -> bool:
        """One tick. False = nobody is watching and nothing is open: the thread may end."""
        now = self.clock()
        with _lock:
            halt_why, S["halt"] = S["halt"], None
            want, hold_at, touch_at = S["want"], S["hold_at"], S["touch_at"]
            watch_at, fast, gate, press = S["watch_at"], S["fast"], S["gate"], (S["sid"], S["press"])
        watched = now - watch_at < WATCH_S
        if halt_why is not None:
            self.end(halt_why)
        if gate is None and _walk_on():
            gate = "walking"
            with _lock:
                _end_press("walking")
        if gate is not None:
            # a walk, a card, a latch: nothing of ours beside it -- not even a connection reading the lidar
            self.end(gate)
            self.disconnect()
            return watched
        held = hold_at > 0.0 and now - hold_at <= DEADMAN_S
        vx, w = want if held else (0.0, 0.0)
        # the board's SDK connection only while a finger drives, its session is open, or a press was touched within
        # IDLE_CLOSE_S -- never because a page is merely open (review 27 Nov B2: a second connection to the board and a
        # lidar read every SCAN_IDLE_S, with nobody pressing)
        engaged = bool(vx or w or self.v is not None or now - max(touch_at, hold_at) < IDLE_CLOSE_S)
        if not engaged:
            if self.sdk is not None:
                self.disconnect()
            return watched
        if not self._connect(now):
            if self.v is not None:
                self._lost("board")
            return watched
        if self.sdk is not None and now - self.scan_at >= (TICK_S if (vx or w or self.v is not None) else SCAN_IDLE_S):
            self._scan(now)
            now = self.clock()
        fresh = self.points is not None and now - self.scan_at <= SCAN_STALE_S
        blocked = None                                   # (code, text, ends the press)
        if vx > 0.0:
            if not fresh:
                vx, blocked = 0.0, ("no_scan", WHY_TH["no_scan"], False)
            elif self.front is not None and self.front < FRONT_STOP_M:
                vx, blocked = 0.0, ("front", "ข้างหน้ามีของห่าง %.2f ม. — เดินหน้าไม่ได้ (หมุนหรือถอยก่อน)"
                                    % self.front, True)
            elif self.front is not None and self.front < FRONT_SLOW_M:
                vx = min(vx, NEAR_SPEED)
        if w != 0.0:
            gap = self.gaps[0 if w > 0.0 else 1]
            if not fresh:
                w, blocked = 0.0, ("no_scan", WHY_TH["no_scan"], False)
            elif gap is not None and gap < TURN_MIN_GAP_M:
                w, blocked = 0.0, ("turn", "หมุน%sไม่ได้ — แขนจะเฉียดของห่าง %.2f ม."
                                   % ("ซ้าย" if want[1] > 0.0 else "ขวา", max(gap, 0.0)), True)
        with _lock:
            S["blocked"] = blocked[1] if blocked else None
            if blocked and blocked[2] and press[0] is not None and (S["sid"], S["press"]) == press:
                _end_press(blocked[0], blocked[1])
        if blocked and blocked[2]:
            self.blocks += 1
        if (vx or w) and self.v is None and not self._open(fast):
            vx = w = 0.0
        if self.v is None:
            return self.v is not None or watched
        vx = _ramp(self.vx, vx, ACCEL * TICK_S)
        w = _ramp(self.w, w, W_ACCEL * TICK_S)
        with _lock:
            # a stop or a release since this tick read the state (the red stop pressed while the session was
            # opening): this send is a zero, not one more tick of the old speed
            if S["halt"] is not None or S["hold_at"] == 0.0:
                vx = w = 0.0
        try:
            renewed = self.v.set(vx, w)
        except Exception as e:                           # noqa: BLE001 -- the board's watchdog stops her
            logger.warning("hand drive: setvelocity: %s: %s", type(e).__name__, str(e)[:120])
            self._lost("board", error=type(e).__name__)
            self.disconnect()
            return True
        if renewed and self.v.last_renew == "taken":
            # B or the robot's own screen DELETEd the action: a person at the robot. The renewal sent a zero.
            with _lock:
                S["taken_until"] = now + TAKEN_LATCH_S
                _end_press("taken")
            self.end("taken")
            return True
        self.vx, self.w = (0.0, 0.0) if renewed else (vx, w)
        self.top = [max(self.top[0], self.vx), max(self.top[1], -self.vx), max(self.top[2], abs(self.w))]
        with _lock:
            S["sent"] = (self.vx, self.w)
            if self.vx or self.w:
                S["moved_at"] = time.monotonic()
        if now - max(touch_at, hold_at) > IDLE_CLOSE_S:
            self.end("idle")
        return True


def _ensure_thread() -> None:
    with _lock:
        t = S["thread"]
        if t is not None and t.is_alive():
            return
        t = threading.Thread(target=_run, args=(S["gen"],), name="event-drive", daemon=True)
        S["thread"] = t
        t.start()                                        # inside the lock: a second caller sees it alive


def _run(gen: int) -> None:
    d = _Driver()
    try:
        while S["gen"] == gen:
            if not d.tick():
                with _lock:
                    # nobody watching, nothing open -- unless a hold came in during the tick
                    if time.monotonic() - S["watch_at"] >= WATCH_S and not S["open"]:
                        if S["thread"] is threading.current_thread():
                            S["thread"] = None
                        break
            _wake.wait(TICK_S)
            _wake.clear()
    except Exception:                                    # noqa: BLE001 -- the zero below still goes out
        logger.exception("hand drive: the thread failed")
    finally:
        d.close()
        with _lock:
            if S["thread"] is threading.current_thread():
                S["thread"] = None
