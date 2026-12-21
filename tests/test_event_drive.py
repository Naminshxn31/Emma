"""The hand-drive console (app/event_drive.py, client/event-drive.html; owner 26 Nov ~02:30, the night before the
launch: "ถ้าระบบรู้ว่ามันมีปัญหาการเดินก็ขึ้นคอนโซลมาเดี๋ยวบังคับ").

The board is a fake SDK (velocitycontrol / setvelocity / cancelaction / getcurrentaction, as app/slamware_sdk.py
speaks them) and the lidar a list of points in the robot's frame (x forward, y left). The thread's tick is driven by
hand (`_Driver.tick` with a clock of our own) except where the thread itself is what is tested.
"""
from __future__ import annotations

import asyncio
import math
import re
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import event_drive, event_walk
from app.config import settings

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "client" / "event-drive.html"
SID = "phone-aaaa"


class FakeSdk:
    """The board's SDK port as VelocitySession uses it. `sent`: every setvelocity (vx, omega) answered "done"."""

    def __init__(self):
        self.calls: list[str] = []
        self.sent: list[tuple[float, float]] = []
        self.fail_next: str | None = None
        self.next_id = 40
        self.closed = False

    def call(self, command, args=None, timeout=None):
        self.calls.append(command)
        if command == "velocitycontrol":
            self.next_id += 1
            return {"code": 1, "id": self.next_id, "action_type": 12}
        if command == "setvelocity":
            if self.fail_next:
                answer, self.fail_next = self.fail_next, None
                return {"codestr": answer}
            self.sent.append((args["vx"], args["omega"]))
            return {"codestr": "done"}
        if command == "getcurrentaction":
            return {"id": 0}
        return {}

    def close(self):
        self.closed = True


def ring(radius: float = 2.95) -> np.ndarray:
    """A room with nothing near: returns all round the lidar's ±103°."""
    a = np.radians(np.linspace(-103.0, 103.0, 400))
    return np.column_stack([radius * np.cos(a), radius * np.sin(a)])


def with_points(*pts) -> np.ndarray:
    return np.vstack([ring(), np.array([p for p in pts for _ in range(5)], dtype=float)])


@pytest.fixture
def drive(monkeypatch):
    monkeypatch.setattr(settings, "event_drive_console", True)
    monkeypatch.setattr(settings, "robot_chassis_url", "http://192.168.11.1:1448")
    sdk = FakeSdk()
    frame = {"pts": ring()}
    monkeypatch.setattr(event_drive, "_open_sdk", lambda: sdk)
    monkeypatch.setattr(event_drive, "_read_points", lambda s: frame["pts"])
    monkeypatch.setattr(event_drive, "_ensure_thread", lambda: None)
    monkeypatch.setattr(event_drive, "_ensure_watch", lambda: None)
    off = [0.0]
    drv = event_drive._Driver(clock=lambda: time.monotonic() + off[0])
    yield SimpleNamespace(sdk=sdk, frame=frame, off=off, drv=drv)
    drv.close()


def H(seq: int, *, vx: float = 0.0, w: float = 0.0, press: int = 1, fast: bool = False, sid: str = SID) -> dict:
    return {"sid": sid, "press": press, "seq": seq, "vx": vx, "w": w, "fast": fast}


def hold(**kw) -> dict:
    doc, status = event_drive.hold(H(**kw))
    assert status == 200, doc
    return doc


def drive_for(d, ticks: int, **kw) -> dict:
    """A finger held for `ticks` ticks: a hold before every tick (the page's ~150 ms), the thread's tick after."""
    seq0 = kw.pop("seq", 1)
    doc = None
    for i in range(ticks):
        doc = hold(seq=seq0 + i, **kw)
        d.drv.tick()
    return doc


def moving(sent) -> list:
    return [s for s in sent if s != (0.0, 0.0)]


# ---- the caps ---------------------------------------------------------------------------------------------------

def test_clamp_caps_and_one_motion_at_a_time():
    assert event_drive.clamp(5.0, 0.0, False) == (pytest.approx(0.125), 0.0)
    assert event_drive.clamp(5.0, 0.0, True) == (pytest.approx(0.25), 0.0)
    assert event_drive.clamp(-5.0, 0.0, False) == (pytest.approx(-0.05), 0.0)
    assert event_drive.clamp(-5.0, 0.0, True) == (pytest.approx(-0.10), 0.0)
    assert event_drive.clamp(0.0, 9.0, False) == (0.0, pytest.approx(0.25))
    assert event_drive.clamp(0.0, -9.0, True) == (0.0, pytest.approx(-0.5))
    assert event_drive.clamp(0.1, 0.3, True) == (pytest.approx(0.1), 0.0)       # a speed and a turn = straight


@pytest.mark.parametrize("vx,w,fast,top_vx,top_w", [
    (5.0, 0.0, False, 0.125, 0.0), (5.0, 0.0, True, 0.25, 0.0),
    (-5.0, 0.0, False, -0.05, 0.0), (-5.0, 0.0, True, -0.10, 0.0),
    (0.0, 9.0, False, 0.0, 0.25), (0.0, -9.0, True, 0.0, -0.5)])
def test_what_reaches_the_board_is_capped(drive, vx, w, fast, top_vx, top_w):
    drive_for(drive, 12, vx=vx, w=w, fast=fast)
    sent = moving(drive.sdk.sent)
    assert sent, drive.sdk.calls
    assert max(abs(s[0]) for s in sent) == pytest.approx(abs(top_vx))
    assert max(abs(s[1]) for s in sent) == pytest.approx(abs(top_w))
    assert sent[-1] == (pytest.approx(top_vx), pytest.approx(top_w))
    assert all(abs(s[0]) <= event_drive.FWD_MAX + 1e-9 and abs(s[1]) <= event_drive.TURN_MAX + 1e-9 for s in sent)
    assert sent[0] != sent[-1] or abs(top_vx) <= 0.05                 # ramped up, not a jump to the top


# ---- the dead man's switch --------------------------------------------------------------------------------------

def test_no_hold_for_0_4_s_is_a_zero_then_the_session_closes(drive):
    drive_for(drive, 4, vx=1.0)
    assert drive.sdk.sent[-1][0] > 0.0 and event_drive.active()
    drive.off[0] = event_drive.DEADMAN_S + 0.1                        # the page went quiet
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0)
    assert event_drive.active()                                       # the zero first; the session idles out after
    drive.off[0] = event_drive.IDLE_CLOSE_S + 0.2
    drive.drv.tick()
    assert not event_drive.active() and drive.sdk.calls[-1] == "getcurrentaction"


def test_a_released_press_is_a_zero_and_a_late_hold_of_it_is_refused(drive):
    drive_for(drive, 4, vx=1.0)
    doc, status = event_drive.release({"sid": SID, "press": 1})
    assert status == 200 and doc["mine"] is True
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0)
    late = hold(seq=50, vx=1.0)                                       # overtaken on the Wi-Fi: never driven
    assert late["ok"] is False
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0)
    again = hold(seq=51, vx=1.0, press=2)                             # a new press drives
    assert again["ok"] is True


def test_an_older_hold_of_the_same_press_does_not_drive(drive):
    hold(seq=5, vx=1.0)
    stale = hold(seq=3, vx=-1.0)
    assert stale.get("stale") is True
    assert event_drive.S["want"][0] > 0.0


# ---- the lidar --------------------------------------------------------------------------------------------------

def test_forward_is_refused_with_something_in_the_strip(drive):
    drive.frame["pts"] = with_points((0.70, 0.0))                     # 0.40 m off the front face
    drive_for(drive, 3, vx=1.0, fast=True)
    assert not any(s[0] > 0.0 for s in drive.sdk.sent)
    refused = hold(seq=9, vx=1.0, fast=True)
    assert refused["ok"] is False and "ข้างหน้ามีของห่าง 0.40" in refused["error_th"]
    assert refused["front_m"] == pytest.approx(0.40)
    drive_for(drive, 3, vx=-1.0, press=2, seq=10)                    # back: the lidar does not see there
    assert drive.sdk.sent[-1][0] < 0.0


def test_forward_near_something_is_slow(drive):
    drive.frame["pts"] = with_points((0.90, 0.1))                     # 0.60 m off the front face
    drive_for(drive, 10, vx=1.0, fast=True)
    assert max(s[0] for s in drive.sdk.sent) == pytest.approx(event_drive.NEAR_SPEED)


def test_a_turn_with_something_round_the_arms_is_refused_forward_is_not(drive):
    drive.frame["pts"] = with_points((0.0, 0.47))                     # beside the left arm
    drive_for(drive, 3, w=1.0, fast=True)
    assert not any(s[1] != 0.0 for s in drive.sdk.sent)
    refused = hold(seq=9, w=1.0, fast=True)
    assert refused["ok"] is False and "หมุนซ้ายไม่ได้" in refused["error_th"]
    drive_for(drive, 3, vx=1.0, press=2, seq=10)
    assert drive.sdk.sent[-1][0] > 0.0


def test_no_lidar_frame_no_forward_and_no_turn_but_the_press_waits(drive):
    drive.frame["pts"] = None
    doc = drive_for(drive, 3, vx=1.0)
    assert not moving(drive.sdk.sent) and doc["ok"] is True
    drive.frame["pts"] = ring()
    drive_for(drive, 3, vx=1.0, seq=4)
    assert drive.sdk.sent[-1][0] > 0.0


# ---- what refuses and what stops it -----------------------------------------------------------------------------

def test_refused_while_a_walk_is_on_and_nothing_touches_the_board(drive, monkeypatch):
    monkeypatch.setattr(event_walk, "walking", lambda: True)
    doc = hold(seq=1, vx=1.0)
    assert doc["ok"] is False and doc["error"] == "walking"
    assert doc["error_th"] == "หุ่นกำลังเดินอยู่ — กดหยุดก่อน"
    drive.drv.tick()
    assert drive.sdk.calls == []                                      # not even a lidar read beside the walker


def test_a_walk_set_going_mid_drive_ends_it(drive, monkeypatch):
    drive_for(drive, 4, vx=1.0)
    assert event_drive.active()
    monkeypatch.setattr(event_walk, "walking", lambda: True)
    assert event_drive._gates_once() == "walking"                     # the loop's watcher, between two holds
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0) and not event_drive.active() and drive.sdk.closed


def test_the_thread_itself_ends_the_drive_when_a_walk_starts(drive, monkeypatch):
    """The loop busy (its watcher has not looked yet): the thread's own tick sees the walk and stops."""
    drive_for(drive, 4, vx=1.0)
    monkeypatch.setattr(event_walk, "walking", lambda: True)
    drive.drv.tick()                                                  # no _gates_once: the thread alone
    assert drive.sdk.sent[-1] == (0.0, 0.0) and not event_drive.active() and drive.sdk.closed
    assert hold(seq=9, vx=1.0)["ok"] is False


@pytest.mark.parametrize("gate", ["tour", "latched", "pose_busy", "in_box"])
def test_the_other_gates_refuse(drive, monkeypatch, gate):
    from app import event_box, event_tour

    if gate == "in_box":
        # staff ticked "she is in the box" (owner 26 Nov "B C D ทำเลย", review #5): no driving her out of it by hand
        monkeypatch.setattr(event_box, "armed", lambda: True)
    elif gate == "tour":
        monkeypatch.setattr(event_tour, "active", lambda: True)
    elif gate == "latched":
        monkeypatch.setattr(event_walk, "_app_latched", lambda: True)
    else:
        monkeypatch.setattr(event_walk, "pose_busy", lambda: True)
    doc = hold(seq=1, vx=1.0)
    assert doc["ok"] is False and doc["error"] == gate and doc["error_th"] == event_drive.WHY_TH[gate]


def test_the_desk_joystick_refuses_the_hand_drive(drive, monkeypatch):
    """Review 27 Nov #8: the desk joystick (robot_chassis.drive's MoveBy bursts) and the phone's hand drive could run at
    once -- two people on the wheels."""
    from app import robot_chassis

    monkeypatch.setattr(robot_chassis, "desk_driving", lambda: True)
    doc = hold(seq=1, vx=1.0)
    assert doc["ok"] is False and doc["error"] == "desk_drive" and doc["error_th"] == event_drive.WHY_TH["desk_drive"]
    drive.drv.tick()
    assert drive.sdk.calls == []


@pytest.mark.parametrize("pad", ["moving"])
def test_the_gamepads_drive_refuses_the_phones(drive, monkeypatch, pad):
    """Review 30 Nov: the gamepad drives with her face up by the board's velocity control -- the phone's velocitycontrol
    would be handed back the gamepad's live action, both sending to one id, neither stopped."""
    from app import robot_face_link

    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: pad)
    doc = hold(seq=1, vx=1.0)
    assert doc["ok"] is False and doc["error"] == "pad_drive" and doc["error_th"] == event_drive.WHY_TH["pad_drive"]
    drive.drv.tick()
    assert drive.sdk.calls == []
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "off")
    assert hold(seq=2, vx=1.0)["ok"] is True, "the gamepad's drive off: the phone drives again"


def test_the_desk_joystick_is_its_dead_mans_switch_not_the_boards_action():
    """robot_chassis.STATE["moving"] follows the board's current action -- the hand drive's own velocity action while it
    drives: the joystick's question is its own burst's dead man's switch."""
    from app import robot_chassis

    assert robot_chassis.desk_driving() is False

    async def go():
        robot_chassis._drive_task = asyncio.get_running_loop().create_task(asyncio.sleep(10))
        try:
            on = robot_chassis.desk_driving()
        finally:
            robot_chassis._drive_task.cancel()
        await asyncio.sleep(0)
        return on
    try:
        assert asyncio.run(go()) is True
    finally:
        robot_chassis._drive_task = None
    robot_chassis.STATE["moving"] = True
    try:
        assert robot_chassis.desk_driving() is False
    finally:
        robot_chassis.STATE["moving"] = None


def test_no_walk_starts_while_a_person_drives_or_just_did(drive, monkeypatch):
    """Review 27 Nov #8: event_walk.start ignored the hand drive -- its session's close takes up to 1.5 s, and the
    walk's board_walk met the velocity action ("board running another action"). Refused while it drives and for
    HAND_DRIVE_GAP_S after its last speed; then as before."""
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(event_walk, "_faces", lambda: False)          # past the drive's gate, the next one refuses
    drive_for(drive, 3, vx=1.0)
    assert event_drive.active()
    assert event_walk.start_refusal() == "hand_drive"
    out = asyncio.run(event_walk.start("x", "x", [{"to": [1.0, 1.0]}], dock=None))
    assert out["ok"] is False and out["error"] == "hand_drive" and "บังคับหุ่นเอง" in out["error_th"], out
    drive.off[0] = event_drive.IDLE_CLOSE_S + 0.2
    drive.drv.tick()                                                  # the session idles out and closes
    assert not event_drive.active()
    assert event_walk.start_refusal() == "hand_drive"                 # its last speed under HAND_DRIVE_GAP_S ago
    with event_drive._lock:
        event_drive.S["moved_at"] -= event_walk.HAND_DRIVE_GAP_S + 0.1
    assert event_walk.start_refusal() == "no_face"                    # as before: the next gate


def test_the_wheels_fence_holds_against_the_hand_drive(drive, monkeypatch):
    """robot_chassis.run_fence (the desk joystick's MoveBy, relocalize, the greeter's turn, the planner) ignored the
    hand drive (review 27 Nov #8)."""
    from app import robot_chassis

    robot_chassis.run_fence()                                         # nobody drives: open
    drive_for(drive, 3, vx=1.0)
    with pytest.raises(robot_chassis.Fenced) as refused:
        robot_chassis.run_fence()
    assert refused.value.code == "hand_drive" and "บังคับหุ่นเอง" in refused.value.thai


def test_the_ceremonys_walk_home_waits_for_the_hand_drive(drive):
    from app import event_host

    assert event_host._ceremony_home_busy() is None
    drive_for(drive, 3, vx=1.0)
    assert event_host._ceremony_home_busy() == "drive" and "drive" in event_host.CEREMONY_HOME_BUSY_TH


# ---- a page merely open holds nothing of the board (review 27 Nov B2) ---------------------------------------------

def test_an_open_page_starts_no_thread(monkeypatch):
    """Opening client/event-drive.html started the drive thread (view), which held a second SDK connection to the board
    and read the lidar every SCAN_IDLE_S with nobody pressing. The first hold starts it."""
    monkeypatch.setattr(settings, "event_drive_console", True)
    monkeypatch.setattr(settings, "robot_chassis_url", "http://192.168.11.1:1448")
    started = []
    monkeypatch.setattr(event_drive, "_ensure_thread", lambda: started.append("thread"))
    monkeypatch.setattr(event_drive, "_ensure_watch", lambda: None)
    doc = event_drive.view(SID)
    assert doc["can_drive"] is True and started == []
    assert event_drive.hold(H(1, vx=1.0))[0]["ok"] is True and started == ["thread"]


def test_the_thread_connects_only_while_a_press_drives(drive):
    """...and the thread itself: a page watching (`watch_at`) is no reason to hold the board's SDK port or read the
    lidar. A press opens it; the press's session closed and IDLE_CLOSE_S gone, the connection goes too."""
    opened = []
    real_open = event_drive._open_sdk
    event_drive._open_sdk = lambda: opened.append(1) or real_open()
    try:
        with event_drive._lock:
            event_drive.S["watch_at"] = time.monotonic()               # the page polls
        drive.drv.tick()
        assert opened == [] and drive.drv.sdk is None and event_drive.view(SID)["front_m"] is None
        drive_for(drive, 3, vx=1.0)
        assert opened == [1] and drive.drv.sdk is not None
        event_drive.release({"sid": SID, "press": 1})
        drive.off[0] = event_drive.IDLE_CLOSE_S + 0.2
        drive.drv.tick()                                              # the session idles out
        assert not event_drive.active()
        drive.drv.tick()
        assert drive.drv.sdk is None and drive.sdk.closed             # the connection is gone with it
    finally:
        event_drive._open_sdk = real_open


def test_the_pages_poll_gives_up_after_three_seconds():
    """A stalled status poll held the page on its last "พร้อม" with the arrows live (review 27 Nov B2)."""
    js = _script()
    poll = _block(js, js.index("async function poll("))
    m = re.search(r"const POLL_TIMEOUT_MS = (\d+);", js)
    assert m and int(m.group(1)) <= 3000
    assert "new AbortController()" in poll and "signal:" in poll and "ctl.abort()" in poll
    assert "finally" in poll and "clearTimeout(cut)" in poll
    catch = poll[poll.index("} catch (e) {"):]
    assert "btn.disabled = true" in catch and "canDrive = false" in catch


def _later(monkeypatch, seconds: float) -> None:
    """event_drive's own clock `seconds` on (its latches); the rest of the world as it is."""
    real = time.monotonic
    monkeypatch.setattr(event_drive, "time", SimpleNamespace(monotonic=lambda: real() + seconds, time=time.time))


def test_a_persons_stop_since_the_press_ends_it(drive, monkeypatch):
    drive_for(drive, 3, vx=1.0)
    asyncio.run(event_walk.stop("voice"))                             # "หยุด" by voice: counted, no walk to stop
    assert event_drive._gates_once() == "voice"
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0) and not event_drive.active()
    refused = hold(seq=9, vx=1.0)
    assert refused["ok"] is False and refused["error_th"] == event_drive.WHY_TH["voice"]
    assert event_drive._gates_once() == "latched"                     # the watcher's next look: the stop's latch...
    assert hold(seq=9, vx=1.0)["error_th"] == event_drive.WHY_TH["voice"]   # ...and the press keeps its first reason
    # a new press is a new intent -- once the stop's latch is over, as the app's own (review 26 Nov round 6)
    latched = hold(seq=10, vx=1.0, press=2)
    assert latched["ok"] is False and latched["error"] == "latched"
    _later(monkeypatch, event_drive.TAKEN_LATCH_S + 1.0)
    assert hold(seq=11, vx=1.0, press=3)["ok"] is True


def test_a_new_press_right_after_another_phones_red_stop_does_not_drive(drive, monkeypatch):
    """Review 26 Nov round 6: the red stop on another phone ended the press; the finger lifted and pressed again at
    once drove -- until the app's latch was reported. The stop latches the hand drive on the server (STOP_LATCH)."""
    hold(seq=1, vx=1.0, press=1)
    drive.drv.tick()
    event_walk.STATE["stops"] = event_walk.stops() + 1                # the red stop (/event/stop counts it too)
    event_drive.halt("staff")
    drive.drv.tick()
    event_drive.release({"sid": SID, "press": 1})
    again = hold(seq=3, vx=1.0, press=2)                              # the app's latch not reported yet
    n0 = len(drive.sdk.sent)
    for _ in range(3):
        drive.drv.tick()
    assert again["ok"] is False and again["error"] == "latched", again
    assert not moving(drive.sdk.sent[n0:])
    _later(monkeypatch, event_drive.TAKEN_LATCH_S + 1.0)
    assert hold(seq=4, vx=1.0, press=3)["ok"] is True


def test_a_red_stop_with_nobody_driving_latches_and_other_ends_do_not(drive):
    assert event_drive.halt("staff") is False                         # nothing on: the app latches all the same
    doc = hold(seq=1, vx=1.0)
    assert doc["ok"] is False and doc["error"] == "latched"
    drive.drv.tick()
    assert drive.sdk.calls == []
    event_drive.reset()
    for reason in ("walking", "tour", "taken", "board"):              # not a person's stop: no latch of its own
        event_drive.halt(reason)
    assert hold(seq=1, vx=1.0, press=2)["ok"] is True


def test_a_hold_that_lands_after_its_own_release_is_never_driven(drive):
    """Review 26 Nov round 6: a short tap -- its release reached the server before its first hold (the Wi-Fi), and the
    hold then drove DEADMAN_S with the finger up. The highest released press of the page is kept."""
    hold(seq=1, vx=1.0, press=1)
    drive.drv.tick()
    event_drive.release({"sid": SID, "press": 1})
    drive.drv.tick()
    n0 = len(drive.sdk.sent)
    rel, _ = event_drive.release({"sid": SID, "press": 2})            # the finger is up already
    assert rel["mine"] is False                                       # the server never saw press 2
    doc = hold(seq=3, vx=1.0, press=2)                                # ...then its hold lands
    for _ in range(3):
        drive.drv.tick()
    assert doc["ok"] is False and doc["error"] == "lifted" and doc["error_th"] == "ยกนิ้วแล้วกดใหม่", doc
    assert not moving(drive.sdk.sent[n0:])
    assert hold(seq=4, vx=1.0, press=1)["ok"] is False                # an older press: never again
    assert hold(seq=5, vx=1.0, press=3)["ok"] is True                 # the next press drives


def test_b_on_the_robot_takes_the_action_and_the_drive_stays_off(drive):
    drive_for(drive, 3, vx=1.0)
    drive.sdk.fail_next = "operation_fail"                            # the app DELETEd the action (B / its screen)
    hold(seq=5, vx=1.0)
    drive.drv.tick()
    assert not event_drive.active() and drive.sdk.sent[-1] == (0.0, 0.0)
    refused = hold(seq=6, vx=1.0, press=2)
    assert refused["ok"] is False and refused["error"] == "taken"


def test_a_stop_while_the_session_opens_sends_a_zero_not_the_speed(drive):
    """The tick read the speed, then the red stop landed while velocitycontrol was being asked: the first send
    is the zero, not one tick of the old speed."""
    real = drive.sdk.call

    def call(command, args=None, timeout=None):
        if command == "velocitycontrol":
            event_drive.halt("staff")
        return real(command, args, timeout)

    drive.sdk.call = call
    hold(seq=1, vx=1.0, fast=True)
    drive.drv.tick()
    assert drive.sdk.sent and drive.sdk.sent[0] == (0.0, 0.0)
    drive.drv.tick()
    assert not moving(drive.sdk.sent) and not event_drive.active()


def test_one_phone_drives_at_a_time(drive):
    drive_for(drive, 2, vx=1.0)
    other = hold(seq=1, vx=1.0, sid="phone-bbbb")
    assert other["ok"] is False and other["error"] == "other_driver"


def test_bad_holds_are_400(drive):
    for body in ({}, H(1) | {"sid": "x"}, H(1) | {"vx": "1"}, H(1) | {"vx": float("nan")}, H(1) | {"press": True}):
        assert event_drive.hold(body)[1] == 400


def test_a_driven_robot_is_walking_for_the_arm(drive):
    from app import robot_face_link

    assert robot_face_link.server_walking() is False
    drive_for(drive, 2, vx=1.0)
    assert robot_face_link.server_walking() is True                   # no talking arm, no camera's handshake


# ---- the arms (review 26 Nov round 6) ----------------------------------------------------------------------------

def _arm(monkeypatch, action: str, state: str = "started", ago: float = 1.0) -> None:
    from app import robot_body

    for key, value in (("last_action", action), ("state", state), ("reason", None), ("at", time.time() - ago)):
        monkeypatch.setitem(robot_body.STATE, key, value)


@pytest.mark.parametrize("arm", ["pageant", "asking", "raise_right_arm", "handshake", "raise_left_arm"])
def test_an_arm_out_refuses_the_drive(drive, monkeypatch, arm):
    """Every lidar check here assumes the arms down (the 0.78 m rectangle): the pageant hand, the globe's arm, a
    handshake, her talking hand stick out of it."""
    from app import event_pageant

    if arm == "pageant":
        monkeypatch.setattr(event_pageant, "active", lambda *a, **k: True)
    elif arm == "asking":
        monkeypatch.setitem(event_pageant.STATE, "asking", True)
    else:
        _arm(monkeypatch, arm)
    doc = hold(seq=1, vx=1.0)
    assert doc["ok"] is False and doc["error"] == "arm" and doc["error_th"] == event_drive.WHY_TH["arm"]
    drive.drv.tick()
    assert drive.sdk.calls == []                                      # nothing beside it, not even the lidar
    assert event_drive.view(SID)["why"] == "arm"


def test_an_arm_down_or_long_over_does_not_refuse(drive, monkeypatch):
    from app import event_host

    for action, state, ago in (("raise_right_arm", "done", 1.0), ("rest", "started", 1.0), ("stop", "started", 1.0),
                               ("handshake", "started", event_host.CEREMONY_HOME_ARM_S + 5.0)):
        _arm(monkeypatch, action, state, ago)
        assert event_drive._refusal() is None, (action, state, ago)


def test_an_arm_going_up_mid_drive_ends_it(drive, monkeypatch):
    from app import event_pageant

    drive_for(drive, 3, vx=1.0)
    monkeypatch.setitem(event_pageant.STATE, "asking", True)
    assert event_drive._gates_once() == "arm"
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0) and not event_drive.active()


def test_the_arms_rest_passes_while_only_the_hand_drive_holds_the_arm(drive, monkeypatch):
    """The drive refuses with an arm out and staff bring it down with "rest" -- robot_face_link's walking gate must not
    refuse that rest for the hand's own wheels (its session, or walk_frames' motion check after it). Her gestures
    stay refused, and a walk / a base moving with no hand drive keep refusing the rest as before."""
    from app import robot_face_link as link, walk_frames
    from tests.test_robot_arm_lock import Face

    monkeypatch.setattr(settings, "robot_body_ack_timeout_s", 0.5)
    drive_for(drive, 2, vx=1.0)
    face = Face(answer=True)
    nod = asyncio.run(link.request(face, "body", {"action": "nod"}, 0.5))
    assert nod["accepted"] is False and nod["reason"] == "navigating"
    assert asyncio.run(link.request(face, "body", {"action": "rest"}, 0.5))["accepted"] is True
    drive.off[0] = event_drive.IDLE_CLOSE_S + 0.2                     # the session closed; the motion check still says moving
    drive.drv.tick()
    assert not event_drive.active()
    monkeypatch.setattr(walk_frames, "base_moving", lambda: True)
    assert link.server_walking() is True
    assert asyncio.run(link.request(face, "body", {"action": "rest"}, 0.5))["accepted"] is True
    monkeypatch.setattr(event_walk, "walking", lambda: True)          # a walk of the server's: its own rule
    refused = asyncio.run(link.request(face, "body", {"action": "rest"}, 0.5))
    assert refused["accepted"] is False and refused["reason"] == "navigating"
    monkeypatch.setattr(event_walk, "walking", lambda: False)
    event_drive.reset()                                               # the base moving, no hand drive: as before
    refused = asyncio.run(link.request(face, "body", {"action": "rest"}, 0.5))
    assert refused["accepted"] is False and refused["reason"] == "navigating"


# ---- the staff listener ---------------------------------------------------------------------------------------

def _client(monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    client = TestClient(server.app)
    client.get("/event-control?key=staff-secret")
    return client


def test_the_red_stop_ends_the_drive(drive, monkeypatch):
    client = _client(monkeypatch)
    drive_for(drive, 4, vx=1.0)
    stopped = client.post("/event/stop", json={}).json()
    assert stopped["drive_stopped"] is True
    drive.drv.tick()
    assert drive.sdk.sent[-1] == (0.0, 0.0) and not event_drive.active()
    refused = client.post("/event/drive", json=H(9, vx=1.0)).json()
    assert refused["ok"] is False and refused["error_th"] == event_drive.WHY_TH["staff"]


def test_the_endpoints(drive, monkeypatch):
    client = _client(monkeypatch)
    page = client.get("/event/drive-page")
    assert page.status_code == 200 and "บังคับหุ่นเอง" in page.text
    st = client.get("/event/drive?sid=" + SID).json()
    assert st["ok"] and st["can_drive"] is True and st["caps"]["fwd"] == event_drive.FWD_MAX
    assert event_walk.STATE["heartbeat"] is not None                  # a staff page: its poll is a heartbeat
    assert client.post("/event/drive", json=H(1, vx=1.0)).json()["ok"] is True
    rel = client.post("/event/drive/release", json={"sid": SID, "press": 1}).json()
    assert rel["ok"] is True and rel["mine"] is True


def test_both_states_carry_the_same_drive_block(drive, monkeypatch):
    client = _client(monkeypatch)
    ev, cer = client.get("/event/state").json(), client.get("/ceremony/state").json()
    assert set(ev["drive"]) == {"available", "suggest", "why_th", "active", "url"}
    assert ev["drive"] == cer["drive"]
    assert ev["drive"]["available"] is True and ev["drive"]["url"] == "/event/drive-page"


def test_switch_off_nothing_changes(monkeypatch):
    client = _client(monkeypatch)
    assert settings.event_drive_console is False                      # the code default (conftest pins it)
    assert client.get("/event/drive-page").status_code == 404
    assert client.get("/event/drive").status_code == 404
    assert client.post("/event/drive", json=H(1, vx=1.0)).status_code == 404
    assert client.post("/event/drive/release", json={"sid": SID}).status_code == 404
    assert "drive" not in client.get("/event/state").json()
    assert "drive" not in client.get("/ceremony/state").json()
    assert "drive_stopped" not in client.post("/event/stop", json={}).json()
    assert event_drive.S["thread"] is None and event_drive.hold(H(1, vx=1.0))[1] == 404


# ---- suggest ------------------------------------------------------------------------------------------------------

def _run(state: str, reason: str | None, ended_ago: float | None = 10.0, held: bool = False):
    run = event_walk.Run("table_1", "walk")
    run.state, run.reason = state, reason
    run.ended = None if ended_ago is None else time.monotonic() - ended_ago
    run.held_at = [1.0, 2.0] if held else None
    event_walk.STATE["run"] = run
    return run


def test_suggest_after_a_walk_that_ended_short(drive):
    assert event_drive.state_block()["suggest"] is False              # no walk yet
    _run("failed", "blocked")
    b = event_drive.state_block()
    assert b["suggest"] is True and "บังคับเองได้" in b["why_th"]
    _run("failed", "blocked", ended_ago=event_drive.SUGGEST_WITHIN_S + 5)
    assert event_drive.state_block()["suggest"] is False              # too long ago
    _run("stopped", "replaced")
    assert event_drive.state_block()["suggest"] is False              # another walk took over
    _run("arrived", None)
    assert event_drive.state_block()["suggest"] is False
    _run("walking", None, ended_ago=None, held=True)
    b = event_drive.state_block()
    assert b["suggest"] is True and "กดหยุดก่อน" in b["why_th"]
    event_walk.STATE["run"] = None


# ---- the real thread --------------------------------------------------------------------------------------------

def test_the_thread_zeroes_by_itself_when_the_holds_stop(monkeypatch):
    monkeypatch.setattr(settings, "event_drive_console", True)
    monkeypatch.setattr(settings, "robot_chassis_url", "http://192.168.11.1:1448")
    monkeypatch.setattr(event_drive, "IDLE_CLOSE_S", 0.6)
    monkeypatch.setattr(event_drive, "WATCH_S", 0.6)
    sdk = FakeSdk()
    monkeypatch.setattr(event_drive, "_open_sdk", lambda: sdk)
    monkeypatch.setattr(event_drive, "_read_points", lambda s: ring())
    t0 = time.monotonic()
    seq = 0
    while time.monotonic() - t0 < 0.5:
        seq += 1
        assert event_drive.hold(H(seq, vx=1.0))[0]["ok"] is True
        time.sleep(0.12)
    assert any(s[0] > 0.0 for s in sdk.sent)
    stopped_at = time.monotonic()
    while time.monotonic() - stopped_at < 2.5 and event_drive.S["thread"] is not None:
        time.sleep(0.05)
    assert sdk.sent[-1] == (0.0, 0.0)
    assert event_drive.S["thread"] is None and not event_drive.active() and sdk.closed


# ---- the page ---------------------------------------------------------------------------------------------------

def _script() -> str:
    html = PAGE.read_text(encoding="utf-8")
    return html[html.index("<script>"):html.index("</script>")]


def _block(src: str, start: int) -> str:
    """The {...} block that opens at or after `start`."""
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError("unbalanced")


def _calls(src: str, name: str) -> list[int]:
    """Where `name(` is CALLED (not defined)."""
    return [m.start() for m in re.finditer(r"(?<![\w.])%s\(" % name, src)
            if not src[max(0, m.start() - 9):m.start()].endswith("function ")]


def _inside(src: str, pos: int, header: str) -> bool:
    k = src.rfind(header, 0, pos)
    return k >= 0 and pos < src.index("{", k) + len(_block(src, k))


def test_the_page_drives_only_from_a_finger_that_is_down():
    js = _script()
    assert "WebSocket" not in js and "ws.send" not in js and "setInterval" not in js
    # the POST of a hold: in holdOnce only; holdOnce called from pump only; pump from press only; press from the
    # arrows' pointerdown only
    assert [m.start() for m in re.finditer(r"'/event/drive'", js)] and all(
        _inside(js, p, "async function holdOnce(") for p in [m.start() for m in re.finditer(r"'/event/drive'", js)])
    for name, home in (("holdOnce", "async function pump("), ("pump", "function press("),
                       ("press", "addEventListener('pointerdown'")):
        calls = _calls(js, name)
        assert calls, name
        assert all(_inside(js, p, home) for p in calls), (name, home)


def test_the_turns_and_the_reverse_say_look_behind_first():
    """Review 26 Nov round 6: the lidar sees ±103° -- a turn on the spot swings the rear corners through the arc it
    does not see, not only a reverse. The turn's own label (`lftok`/`rgtok`, rewritten by the poll) is not the note."""
    html = PAGE.read_text(encoding="utf-8")
    for d in ("lft", "rgt", "bak"):
        m = re.search(r'<button class="%s"[^>]*>(.*?)</button>' % d, html, re.S)
        assert m and '<small class="rear">มองด้านหลังก่อน</small>' in m.group(1), d
    fwd = re.search(r'<button class="fwd"[^>]*>(.*?)</button>', html, re.S)
    assert fwd and "มองด้านหลัง" not in fwd.group(1)
    for label in ("lftok", "rgtok"):
        m = re.search(r'<small id="%s">([^<]*)</small>' % label, html)
        assert m and "มองด้านหลัง" not in m.group(1), label


def test_the_page_releases_on_every_way_a_finger_leaves():
    js = _script()
    rel = _block(js, js.index("function release("))
    assert "'/event/drive/release'" in rel and "keepalive" in js and "held = null" in rel
    for event in ("pointerup", "pointercancel", "lostpointercapture"):
        assert re.search(r"addEventListener\('%s', up\)" % event, js), event
    assert "release()" in _block(js, js.index("const up = "))
    for event in ("'blur'", "'pagehide'", "'visibilitychange'"):
        k = js.index("addEventListener(" + event)
        assert "release(" in js[k:js.index("\n", k)], event
    # a refused hold, two failed holds, the poll saying "cannot drive": each ends the press
    pump = _block(js, js.index("async function pump("))
    assert pump.count("release(") == 2
    assert "if (!canDrive && held)" in js and "release(" in js[js.index("if (!canDrive && held)"):][:120]
    # the red stop is the staff server's own
    assert "postJson('/event/stop'" in js



def test_the_gamepad_armed_and_still_lets_the_phone_drive(drive, monkeypatch):
    """Owner 1 Dec (the walks' rule): armed and still past the gap is no driver -- a push of the stick later takes over."""
    from app import robot_face_link

    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "still")
    assert hold(seq=1, vx=1.0)["ok"] is True
