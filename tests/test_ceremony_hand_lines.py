"""The debut driven by hand (owner 30 Nov 2026 ~17:50: "ตอนเปิดตัวเราปรับมาเป็นจะใช้จอบบังคับ แล้วก็เพิ่มกล่องสำหรับให้มันพูดต่างๆ
ที่เราตั้ง ... พอไปถึงก็ทักทายแล้วยกมือเลย" -> "ก็ตามซีนเลย", "จะเชื่อมจอยแล้วบังคับเองเลย", "แค่ออกจากกล่อง").

What these hold down:
* the boxes are the debut scene's own lines (its recorded opening + the tour's recorded hellos), never typed words; a box
  whose take cannot play is refused -- never read by the model (the ceremony is cue-only);
* one box at a time; none while card 1 / an event walk / the phone's drive pad / the gamepad's wheels run, or while her
  voice is still heard;
* each box's order is the tour's: Khun Miki's = the counter light, the music's hit, her line, the hand after her first
  word; a guest's = the music ducked, her line, the handshake, the music back; the opening = the pageant wave, her line,
  the hand down after it;
* the red stop (event_cues.cut) ends a box before its hand; wheels not seen still = her line with no hand;
* the endpoint takes an id only, behind the staff cookie; /ceremony/state carries the boxes only when the switch is on;
* the gamepad's drive with her face up reaches the server (nav_status.hand_drive): "moving" holds the arm, "still" lets
  the pose check's 15 s go (robot_face_link.server_walking), a stale frame says nothing;
* the page, the robot face page and the app carry it (sources), and the real ceremony page draws and presses the boxes.
"""
from __future__ import annotations

import asyncio
import time
import json
import re
from pathlib import Path

import pytest

from app import ceremony_hand_lines as hl
from app import event_cues, event_host, event_pageant, event_tour, robot_body, robot_face_link
from app.config import settings
from tests.test_ceremony_cards import _ready, real_order  # noqa: F401 -- fixtures
from tests.test_emma_robot_body_nav_app import method
from tests.test_event_order_page import Page, _order, _state, chromium  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent

SCENE = {
    "id": "debut", "title_th": "เดินเปิดตัว", "pageant": True, "gesture": "greet_arm",
    "recorded": {"file": "data/events/clips/debut.wav", "sha256": "0" * 64,
                 "text": "Hello everyone! I'm Emmaaa!", "lang": "en"},
    "tour": {"counter": "globe_miki", "guests": ["greet_1", "greet_2"],
             "lines": {"globe_miki": {"file": "m.wav", "sha256": "1" * 64, "text": "Hello, Khun Miki! Thank you.",
                                      "lang": "en"},
                       "greet_1": {"file": "p.wav", "sha256": "2" * 64, "text": "Hello, Khun Pung! Welcome.",
                                   "lang": "en"},
                       "greet_2": {"file": "j.wav", "sha256": "3" * 64, "text": "Hello, Khun Jess! Lovely.",
                                   "lang": "en"}}},
}


@pytest.fixture
def world(monkeypatch):
    """The boxes on, the scene above, the robot standing with a call, every outside effect recorded."""
    monkeypatch.setattr(settings, "ceremony_hand_lines", True)
    monkeypatch.setattr(hl, "_scene", lambda: SCENE)
    monkeypatch.setitem(hl.STATE, "busy", None)
    monkeypatch.setitem(hl.STATE, "last", None)
    log: list = []
    monkeypatch.setattr(event_tour, "active", lambda: False)
    monkeypatch.setattr(event_tour, "_her_voice_on", lambda: False)
    monkeypatch.setattr(event_tour, "HAND_AFTER_LINE_S", 0.05)
    monkeypatch.setattr(event_tour, "HAND_AFTER_MUSIC_S", 0.01)
    monkeypatch.setattr(event_tour, "DUCK_LEAD_S", 0.01)
    monkeypatch.setattr(event_tour, "arm_cooldown_left", lambda: 0.0)
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: log.append(("lights", name)) or True)
    monkeypatch.setattr(event_tour, "music", lambda op, **kw: log.append(("music", op)) or True)
    monkeypatch.setattr(hl, "_music_on", lambda: True)
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "still")
    monkeypatch.setattr(robot_body, "_staff_session", lambda: object())
    monkeypatch.setattr(event_host, "recorded_pcm", lambda sc: (b"\x00\x00" * 2400, None))

    async def wheels_still(still):
        log.append(("still?",))
        return True

    monkeypatch.setattr(event_host, "_wheels_still", wheels_still)

    async def play_line(line_id, text, pcm, **kw):
        log.append(("line", line_id, text))
        await asyncio.sleep(0.02)
        return {"ok": True, "error": None}

    monkeypatch.setattr(event_cues, "play_line", play_line)

    async def gesture(action, retry=True):
        log.append(("hand", action, retry))
        return {"ok": True}

    monkeypatch.setattr(event_host, "_gesture", gesture)
    pageant = {"active": False}

    async def p_start(seq, still=None, run=None):
        log.append(("pageant", "start"))
        pageant["active"] = True
        return {"ok": True}

    async def p_up(seq, still):
        log.append(("pageant", "up"))
        return True

    async def p_end_after(seq, standing):
        log.append(("pageant", "down"))
        pageant["active"] = False

    async def p_end(why, wait=False):
        log.append(("pageant", "end", why))
        pageant["active"] = False
        return True

    monkeypatch.setattr(event_pageant, "start", p_start)
    monkeypatch.setattr(event_pageant, "hand_up", p_up)
    monkeypatch.setattr(event_pageant, "end_after_line", p_end_after)
    monkeypatch.setattr(event_pageant, "end", p_end)
    monkeypatch.setattr(event_pageant, "active", lambda seq=None: pageant["active"])
    monkeypatch.setattr(event_pageant, "ending", lambda: False)
    yield log


async def _done():
    for _ in range(200):
        if hl.STATE["busy"] is None and hl.STATE["last"] is not None:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the box never ended: %r" % hl.STATE)


def _kinds(log):
    return [e for e in log if e[0] != "still?"]


def test_the_boxes_are_the_scene_s_own_lines_in_show_order(world):
    boxes = hl.boxes()
    assert [b["id"] for b in boxes] == ["debut", "globe_miki", "greet_1", "greet_2"]
    assert [b["hand"] for b in boxes] == ["wave", "handshake", "handshake", "handshake"]
    assert [b["label_th"] for b in boxes] == ["เปิดตัว (โบกมือ)", "ทักคุณ Miki (จับมือ)", "ทักคุณ Pung (จับมือ)",
                                             "ทักคุณ Jess (จับมือ)"]
    assert boxes[2]["text"] == SCENE["tour"]["lines"]["greet_1"]["text"]


def test_the_real_event_file_gives_the_four_boxes(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_hand_lines", True)
    monkeypatch.setattr(settings, "event_file", str(ROOT / "data" / "events" / "floor1_event.json"))
    event_host.reset()
    ids = [b["id"] for b in hl.boxes()]
    assert ids[0] == "debut" and "globe_miki" in ids and len(ids) >= 3, ids


def test_off_there_are_no_boxes_and_no_state(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_hand_lines", False)
    assert hl.boxes() == [] and hl.state() == {"enabled": False}
    assert hl.refusal()[0] == "off"


@pytest.mark.parametrize("what,code", [("tour", "tour"), ("walk", "walking"), ("pad", "drive_pad"),
                                       ("wheels", "driving"), ("voice", "speaking"), ("busy", "busy")])
def test_a_box_waits_while_anything_else_moves_or_speaks(world, monkeypatch, what, code):
    from app import event_drive, event_walk

    if what == "tour":
        monkeypatch.setattr(event_tour, "active", lambda: True)
    elif what == "walk":
        monkeypatch.setattr(event_walk, "walking", lambda: True)
    elif what == "pad":
        monkeypatch.setattr(event_drive, "active", lambda: True)
    elif what == "wheels":
        monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "moving")
    elif what == "voice":
        monkeypatch.setattr(event_tour, "_her_voice_on", lambda: True)
    else:
        monkeypatch.setitem(hl.STATE, "busy", {"id": "debut", "seq": 1, "phase": "saying", "at": 0})
    r = asyncio.run(hl.press("greet_1"))
    assert r["ok"] is False and r["error"] == code and r["error_th"]
    assert _kinds(world) == [], "nothing said, no hand"
    assert hl.state()["ok"] is False and hl.state()["code"] == code


def test_khun_miki_s_box_is_the_tour_s_first_hand(world):
    async def main():
        r = await hl.press("globe_miki")
        assert r == {"ok": True, "error": None, "error_th": None, "box": "globe_miki"}
        await _done()

    asyncio.run(main())
    got = _kinds(world)
    assert got[:2] == [("lights", "miki"), ("music", "hit")]
    assert ("line", "hand_globe_miki", SCENE["tour"]["lines"]["globe_miki"]["text"]) in got
    assert got.index(("line", "hand_globe_miki", SCENE["tour"]["lines"]["globe_miki"]["text"])) \
        < got.index(("hand", "handshake", True)), "her line first, the hand after her first word"
    assert ("music", "unduck") not in got, "after Khun Miki's hit the music stays off (the tour's own)"
    assert hl.STATE["last"]["said"] is True and hl.STATE["busy"] is None


def test_khun_miki_s_hit_only_over_music_still_playing(world, monkeypatch):
    monkeypatch.setattr(hl, "_music_on", lambda: False)

    async def main():
        await hl.press("globe_miki")
        await _done()

    asyncio.run(main())
    assert ("music", "hit") not in _kinds(world), "a second press later is no second sting"


def test_a_guest_s_box_ducks_says_shakes_and_brings_the_music_back(world):
    async def main():
        await hl.press("greet_2")
        await _done()

    asyncio.run(main())
    got = _kinds(world)
    assert got[0] == ("music", "duck") and got[-1] == ("music", "unduck")
    line = ("line", "hand_greet_2", SCENE["tour"]["lines"]["greet_2"]["text"])
    assert got.index(line) < got.index(("hand", "handshake", True))
    assert ("lights", "miki") not in got


def test_the_opening_box_waves_says_and_lowers(world):
    async def main():
        await hl.press("debut")
        await _done()

    asyncio.run(main())
    got = _kinds(world)
    assert got[0] == ("lights", "wave")
    order = [("pageant", "start"), ("pageant", "up"), ("line", "hand_debut", SCENE["recorded"]["text"]),
             ("pageant", "down")]
    assert [g for g in got if g in order] == order
    assert not any(g[0] == "hand" for g in got), "the pageant is the hand -- no extra gesture"


def test_a_take_that_cannot_play_is_refused_never_read(world, monkeypatch):
    monkeypatch.setattr(event_host, "recorded_pcm", lambda sc: (None, "missing"))
    r = asyncio.run(hl.press("greet_1"))
    assert r["ok"] is False and r["error"] == "no_line" and "ไม่ได้พูด" in r["error_th"]
    assert _kinds(world) == [] and hl.STATE["busy"] is None


def test_an_unknown_box_is_refused(world):
    r = asyncio.run(hl.press("somebody_else"))
    assert r["ok"] is False and r["error"] == "unknown_box"


def test_the_red_stop_before_the_hand_means_no_hand(world, monkeypatch):
    async def play_line(line_id, text, pcm, **kw):
        world.append(("line", line_id, text))
        event_cues.STATE["cut_gen"] += 1                 # the red stop while her line starts
        return {"ok": False, "error": "cut"}

    monkeypatch.setattr(event_cues, "play_line", play_line)

    async def main():
        await hl.press("greet_1")
        await _done()

    asyncio.run(main())
    assert not any(g[0] == "hand" for g in _kinds(world))
    assert hl.STATE["busy"] is None and hl.STATE["last"]["said"] is False


def test_wheels_not_seen_still_her_line_with_no_hand(world, monkeypatch):
    async def wheels_still(still):
        return False

    monkeypatch.setattr(event_host, "_wheels_still", wheels_still)

    async def main():
        await hl.press("greet_1")
        await _done()

    asyncio.run(main())
    got = _kinds(world)
    assert any(g[0] == "line" for g in got) and not any(g[0] == "hand" for g in got)
    assert "ไม่ยกมือ" in hl.STATE["last"]["notes_th"]


def test_one_box_at_a_time(world):
    async def main():
        first = await hl.press("greet_1")
        second = await hl.press("greet_2")
        await _done()
        return first, second

    first, second = asyncio.run(main())
    assert first["ok"] is True and second["error"] == "busy"


# ---- the endpoint and the state -------------------------------------------------------------------------------------

def _client(monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    return TestClient(event_control_server.app)


def test_the_endpoint_takes_an_id_behind_the_cookie(world, monkeypatch):
    pressed = []
    real_press = hl.press

    async def press(box):
        pressed.append(box)
        return {"ok": True, "error": None, "error_th": None, "box": box}

    monkeypatch.setattr(hl, "press", press)
    with _client(monkeypatch) as anon:
        assert anon.post("/ceremony/hand-line", json={"id": "greet_1"}).status_code in (401, 403)
    with _client(monkeypatch) as client:
        client.get("/ceremony-control?key=staff-secret")
        assert client.post("/ceremony/hand-line", json={"id": 5}).status_code == 400
        assert client.post("/ceremony/hand-line", json={"id": "greet_1"}).json()["ok"] is True
        doc = client.get("/ceremony/state").json()
        assert doc["hand_lines"]["enabled"] is True and len(doc["hand_lines"]["boxes"]) == 4
        monkeypatch.setattr(settings, "ceremony_hand_lines", False)
        monkeypatch.setattr(hl, "press", real_press)
        off = client.post("/ceremony/hand-line", json={"id": "greet_1"}).json()
        assert off["ok"] is False and off["error"] == "off", "off = refused by the press itself"
        assert "hand_lines" not in client.get("/ceremony/state").json(), "off = the page as it was"
    assert pressed == ["greet_1"]


# ---- the gamepad's drive with her face up, on the server --------------------------------------------------------------

class _Face:
    pass


def _frame(monkeypatch, drive, age=0.0):
    face = _Face()
    now = 1000.0
    monkeypatch.setattr(robot_face_link, "_clock", lambda: now)
    monkeypatch.setattr(robot_face_link, "_FACE_NAV", {id(face): (face, {"type": "nav_status", "state": "idle",
                                                                        "hand_drive": drive}, now - age)})
    return face


def test_hand_drive_reads_the_faces_fresh_frames(monkeypatch):
    _frame(monkeypatch, "moving")
    assert robot_face_link.hand_drive() == "moving"
    _frame(monkeypatch, "still")
    assert robot_face_link.hand_drive() == "still"
    _frame(monkeypatch, "off")
    assert robot_face_link.hand_drive() == "off"
    _frame(monkeypatch, "moving", age=settings.robot_nav_status_stale_s + 1)
    assert robot_face_link.hand_drive() == "off", "a face gone quiet says nothing (the pose check still holds the arm)"


def test_the_arm_gate_holds_while_the_wheels_turn_and_opens_when_the_gamepad_stopped(monkeypatch):
    from app import event_drive, event_walk, walk_frames

    monkeypatch.setattr(event_walk, "walking", lambda: False)
    monkeypatch.setattr(event_drive, "active", lambda: False)
    monkeypatch.setattr(walk_frames, "base_moving", lambda: True)    # the pose check's 15 s after the last move
    _frame(monkeypatch, "moving")
    assert robot_face_link.server_walking() is True
    _frame(monkeypatch, "still")
    assert robot_face_link.server_walking() is False, "staff stopped at a guest: greet at once"
    _frame(monkeypatch, "off")
    assert robot_face_link.server_walking() is True, "motion nobody reports: the pose check holds as before"
    monkeypatch.setattr(walk_frames, "base_moving", lambda: False)
    assert robot_face_link.server_walking() is False
    _frame(monkeypatch, "moving")
    assert robot_face_link.server_walking() is True, "the app says the wheels turn: held even before the pose moved"


# ---- the sources: the app, the robot face page, the staff page -------------------------------------------------------

def test_the_app_drives_with_her_face_up_behind_the_same_stops():
    src = (ROOT / "apps/emma-robot-android/app/src/main/java/com/emma/robot/control/MainActivity.java").read_text(
        encoding="utf-8")
    keys = src[src.index("public boolean dispatchKeyEvent(KeyEvent event) {"):]
    keys = keys[:keys.index("\n    }\n")]
    # B stops and latches as ever, BEFORE the face-drive keys
    b = keys.index("key == KeyEvent.KEYCODE_BUTTON_B")
    assert 'stopAndDisarm("ปุ่ม B — หยุดและล็อกแล้ว", true, !navLive);' in keys[b:b + 600]
    fd = keys.index("if (!operatorVisible && key == KeyEvent.KEYCODE_BUTTON_A && down && event.getRepeatCount() == 0")
    assert b < fd < keys.index("if (!operatorVisible && isGamepadButton(key)) return true;")
    # START then A within START_THEN_A_MS counts too (owner 30 Nov, the pad test: one after the other, not held)
    assert "(startHeld || SystemClock.elapsedRealtime() - startPressedAt < START_THEN_A_MS)" in keys[fd:fd + 300]
    assert "if (down && event.getRepeatCount() == 0) startPressedAt = SystemClock.elapsedRealtime();" in keys
    start = src[src.index("private void startFaceDrive() {"):]
    start = start[:start.index("\n    }\n")]
    assert "if (!EmmaFace.playsPageant(this) || operatorVisible || faceDrive) return;" in start, "event-day apps only"
    assert "String why = faceDriveRefusal();" in start
    refusal = src[src.index("private String faceDriveRefusal() {"):]
    refusal = refusal[:refusal.index("\n    }\n")]
    assert '"navigating".equals(block)' in refusal, "never two drivers"
    assert "if (block != null)" in refusal, "a walk state it cannot read is not idle"
    # a stop's latch does not refuse a person's re-arm (review 2: every ack-timeout STOP would lock the pad out a minute)
    # -- the stop itself ended the drive; a hand a stop froze out does refuse it
    assert "latched()" not in refusal and "if (armMaybeOut())" in refusal
    maybe = src[src.index("private boolean armMaybeOut() {"):]
    maybe = maybe[:maybe.index("\n    }\n")]
    assert 'armFrozen || "stopped".equals(last) || last == null' in maybe, "frozen, its record, or unreadable = maybe out"
    assert 'if ("stopped".equals(last)) armFrozen = true;' in src and 'else if ("done".equals(last)) armFrozen = false;' in src,         "a frozen arm is remembered until a gesture comes to rest (a refusal recorded failed does not clear it)"
    # never off the dock by itself: no armControls (its 15 cm undock) -- on the dock = refused
    assert "armControls()" not in start and '"on_dock".equalsIgnoreCase(' in start
    # no arm while the wheels turn; the wheels wait for a hand that is out
    assert 'if ("moving".equals(faceDriveState()) && !pageantWithDrive) return "navigating";' in src
    # the pageant is card 1's exception while the gamepad drives (owner 30 Nov ~19:00): its own request only
    pageant = src[src.index("@Override public String bodyPageant(boolean start) {"):]
    pageant = pageant[:pageant.index("\n    }\n")]
    assert pageant.index("pageantWithDrive = faceDrive || before;") < pageant.index("body.requestPageant()")
    # refused (busy: the last wave still coming down) = as it was, that wave keeping its exception (review 3)
    assert "pageantWithDrive = before && pageantUp();" in pageant
    assert "if (pageantWithDrive && !pageantUp()) pageantWithDrive = false;" in src, "its wave over = the rule again"
    held = src[src.index("private boolean faceDriveHeld() {"):]
    held = held[:held.index("\n    }\n")]
    assert "body.moving()" in held, "a hand out in any phase (its hold, its lowering)"
    assert "armMaybeOut()" in held, "a hand a stop froze out holds the wheels too"
    assert "if (pageantWithDrive && pageantUp()) return false;" in held, "the wave rides along"
    # since 30 Nov ~21:30 the drive with her face up is the board's velocity control (owner: "เวลาโค้งเหมือนจะต้องหยุดก่อน
    # ค่อยโค้ง") -- its loop (a hand out = zero asked, the scan off its path, no stop of its own, 'moving' before the
    # wheels) is checked in tests/test_face_drive_velocity.py; what stays here: the scan is read on its own thread
    assert "FACE_SCAN_STALE_MS = 600L;" in src, "review 30 Nov: 350 braked hard on one slow read"
    scan = method(src, "private void startFaceScan()")
    assert "faceScanIo.execute(" in scan and "scanFrontPoints(asked)" in scan
    pump = method(src, "private void startPumpIfReady()")
    assert pump.index("if (faceDrive) {") < pump.index("pumping.compareAndSet(false, true)"), \
        "her face up never reaches moveBy's pulses"
    # every stop path ends it -- the page's red stop (bodyStop/navStop -> stopBodyAndNav) included
    sbn = src[src.index("private boolean stopBodyAndNav(String bodyReason, String navReason, boolean explicit) {"):]
    assert "if (faceDrive) stopFaceDrive(" in sbn[:sbn.index("nav.stop(")]
    # the arrows drive too, only with her face up
    motion = src[src.index("public boolean dispatchGenericMotionEvent(MotionEvent event) {"):]
    motion = motion[:motion.index("\n    }\n")]
    assert "if (faceDrive) {" in motion and "MotionEvent.AXIS_HAT_X" in motion
    # every stop path ends it; the operator screen ends it; the status carries it for the event-day apps only
    disarm = src[src.index("private void stopAndDisarm(String reason, boolean explicit, boolean deleteNow) {"):]
    assert "faceDrive = false;" in disarm[:disarm.index("screenArmed = false;")]
    oper = src[src.index("private void showOperator() {"):]
    assert "if (faceDrive) stopFaceDrive(" in oper[:oper.index("operatorVisible = true;")]
    nav = src[src.index("@Override public String navStatus() {"):]
    nav = nav[:nav.index("\n    }\n")]
    assert "if (!EmmaFace.playsPageant(this)) return status;" in nav and '.put("hand_drive", faceDriveState())' in nav
    # stopping it sets no latch (B is the stop that latches)
    stop = src[src.index("private void stopFaceDrive(String reason) {"):]
    stop = stop[:stop.index("\n    }\n")]
    assert "stopBodyAndNav" not in stop and "latch" not in stop.split("*/")[-1]


def test_the_robot_face_page_passes_the_hand_drive_on():
    page = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    frame = page[page.index("function navStatusFrame(r) {"):]
    frame = frame[:frame.index("\n    }\n")]
    assert "if (r.hand_drive === 'off' || r.hand_drive === 'moving' || r.hand_drive === 'still') " \
           "s.hand_drive = r.hand_drive;" in frame
    key = page[page.index("function statusKey(s) {"):]
    assert "s.hand_drive || ''" in key[:key.index("\n    }")], "a change of it is sent at once"


def test_the_staff_page_presses_an_id_from_the_server_s_list():
    page = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    assert 'id="handBox"' in page and 'id="ipadHandSec"' in page
    assert "post('/ceremony/hand-line', { id: id }, 8000)" in page
    fn = page[page.index("function renderOrder(s) {"):]
    assert fn.index("renderHandLines(s);") < fn.index("if (!o) {"), "drawn before the order's early return"


# ---- the opening's wave while the gamepad drives (owner 30 Nov ~19:00 "โบกท่านางงามพร้อมพูดระหว่างขับ") ----

def test_while_the_gamepad_drives_the_wave_box_goes_and_the_handshakes_wait(world, monkeypatch):
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "moving")
    st = hl.state()
    oks = {b["id"]: b["ok"] for b in st["boxes"]}
    assert oks == {"debut": True, "globe_miki": False, "greet_1": False, "greet_2": False}
    assert asyncio.run(hl.press("greet_1"))["error"] == "driving"

    async def main():
        r = await hl.press("debut")
        assert r["ok"] is True
        await _done()

    asyncio.run(main())
    got = _kinds(world)
    assert ("pageant", "start") in got and ("line", "hand_debut", SCENE["recorded"]["text"]) in got
    assert not any(g == ("still?",) for g in world), "the wave rides along: no wait for still wheels"


def test_the_server_lets_only_the_pageant_through_while_the_gamepad_alone_drives(monkeypatch):
    from app import event_drive, event_walk

    monkeypatch.setattr(event_walk, "walking", lambda: False)
    monkeypatch.setattr(event_drive, "active", lambda: False)
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "moving")
    assert robot_face_link._pageant_walk("pageant") is True
    monkeypatch.setattr(event_walk, "walking", lambda: True)               # an event walk too: card 1's rule only
    monkeypatch.setattr("app.event_pageant.walk_is_mine", lambda: False)
    assert robot_face_link._pageant_walk("pageant") is False
    monkeypatch.setattr(event_walk, "walking", lambda: False)
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "off")      # nobody holds the pad: no exception
    assert robot_face_link._pageant_walk("pageant") is False


def test_after_a_handshake_the_guests_loop_comes_on_once_the_hand_is_down(world, monkeypatch):
    """Owner 1 Dec ~10:05 ("ตอนจับมือเสร็จ ... ต้องมีเพลงตลอดนะ"): the box's handshake at rest (the app's done) and no walk
    music on = the guests' loop -- after Khun Miki's hit as after a guest's hello. Not with music on, not after a red stop."""
    from app import event_tour, robot_body, robot_face_link

    monkeypatch.setattr(hl, "MUSIC_AFTER_HAND_MAX_S", 3.0)
    on = {"music": False}
    monkeypatch.setattr(hl, "_music_on", lambda: on["music"])
    asked = []
    monkeypatch.setattr(event_tour, "music", lambda op, **kw: asked.append((op, kw.get("track"))) or True)

    async def main(stop_between=False):
        asked.clear()
        robot_body.STATE.update(last_action=None, state=None, at=None)
        hl._music_after_hand(lambda: True)
        await asyncio.sleep(0.3)
        assert asked == [], "the hand still out: no music yet"
        if stop_between:
            from app import event_order

            event_order.staff_stopped()
        robot_body.STATE.update(last_action="handshake", state="done", at=time.time())
        await asyncio.sleep(0.6)
        return list(asked)

    assert asyncio.run(main()) == [("walk", "guests")]
    assert asyncio.run(main(stop_between=True)) == [], "a red stop meanwhile: no music"
    on["music"] = True
    assert asyncio.run(main()) == [], "music on already: nothing"


def _hand_state(order=None, **over) -> dict:
    s = _state(order if order is not None else _order([]))
    s["hand_lines"] = dict({"enabled": True, "ok": True, "code": None, "why_th": None, "busy": None, "last": None,
                            "hand_drive": "still",
                            "boxes": [{"id": "debut", "label_th": "เปิดตัว (โบกมือ)", "text": "Hello", "hand": "wave"},
                                      {"id": "greet_1", "label_th": "ทักคุณ Pung (จับมือ)", "text": "Hi", "hand":
                                       "handshake"}]}, **over)
    return s


def test_on_the_real_page_the_boxes_show_and_a_tap_sends_the_id(chromium, real_order):  # noqa: F811
    order = _ready(real_order)
    p = Page(chromium, _hand_state(order), mode=None)
    try:
        assert p.visible("#handBox")
        assert p.page.locator("#handBtns button").count() == 2
        assert p.page.locator("#ipadHandBtns button").count() == 2, "the iPad's panel has the same boxes"
        assert "จอย: เปิดอยู่" in p.text("#handText")
        p.page.click("#hand-greet_1")
        assert "ส่งแล้ว" in p.toast()
        assert ("/ceremony/hand-line", {"id": "greet_1"}) in p.sent
        # refused now: the buttons are greyed and the line says why
        p.redraw(_hand_state(order, ok=False, code="driving", why_th="ล้อกำลังหมุน (จอย) — ปล่อยก้านให้หุ่นหยุดก่อน",
                             hand_drive="moving"))
        assert p.page.locator("#hand-greet_1").is_disabled()
        assert "ปล่อยก้าน" in p.text("#handText")
        # a box's readiness flipping (moving / still) is set in place: the same button, never a rebuild under a finger
        p.page.evaluate("() => { window.__btn = document.getElementById('hand-greet_1'); }")
        p.redraw(_hand_state(order))
        assert not p.page.locator("#hand-greet_1").is_disabled()
        assert p.page.evaluate("() => window.__btn === document.getElementById('hand-greet_1')")
    finally:
        p.ctx.close()


def test_on_the_real_page_no_boxes_without_the_server_s(chromium, real_order):  # noqa: F811
    p = Page(chromium, _state(_ready(real_order)), mode=None)
    try:
        assert not p.visible("#handBox")
        assert p.page.locator("#handBtns button").count() == 0
    finally:
        p.ctx.close()


# ---- card 2's lines, a section of their own (owner 30 Nov ~18:40 "ทำช่องแยกบทที่จะพูดการ์ด 2 กับบทของการ์ด 1") ----

def test_card_2_s_lines_are_their_own_section_and_press_their_step(chromium, real_order):  # noqa: F811
    order = _ready(real_order)
    p = Page(chromium, _hand_state(order), mode=None)
    try:
        assert p.visible("#card2Box") and p.visible("#handBox")
        assert "บทการ์ด 1" in p.text("#handBox") and "บทการ์ด 2" in p.text("#card2Box")
        flat = [(sc["n"], st) for sc in order["scenes"] for st in sc["steps"]]
        start = next(k for k, (_n, st) in enumerate(flat) if st["do"] == "follow")
        end = next(k for k, (_n, st) in enumerate(flat) if st["do"] == "handoff")
        want = [(n, st["i"]) for n, st in flat[start + 1:end] if st["do"] == "cue" and st.get("voice") != "live"]
        ids = p.page.eval_on_selector_all("#card2Btns button", "bs => bs.map(b => b.id)")
        assert ids == ["card2-%d-%d" % at for at in want], "every worded line of card 2, in order, nothing else"
        assert len(ids) >= 10
        # a tap is the step's own press (pressStep): out of its turn = a second tap first, then the server's press
        n, i = want[3]
        p.page.click("#card2-%d-%d" % (n, i))
        p.page.wait_for_timeout(200)
        if not any(path == "/ceremony/order/step" for path, _b in p.sent):
            assert "แตะอีกครั้ง" in p.text("#card2-%d-%d" % (n, i))
            p.page.click("#card2-%d-%d" % (n, i))
            p.page.wait_for_timeout(300)
        assert ("/ceremony/order/step", {"n": n, "i": i}) in p.sent
    finally:
        p.ctx.close()


def test_card_2_s_section_presses_only_through_the_order_s_press():
    page = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    fn = page[page.index("  function renderCard2Lines(o) {"):]
    fn = fn[:fn.index("\n  }\n")]
    assert "b.onclick = function () { pressStep(n, i); };" in fn
    assert "post(" not in fn and "fetch(" not in fn
    cards = page[page.index("  function renderCards(s, o) {"):]
    assert "renderCard2Lines(o);" in cards[:cards.index("var warn = [];")]



def test_her_talking_arm_waits_while_a_box_runs(monkeypatch):
    """Rehearsal 1 Dec 07:32 (owner: "ตอนกดการ์ดทักแขกไม่ยกมือขึ้นมาจับ"): each box's recorded line started her talking beat
    and the beat held the arm -- every box's handshake refused request_pending / cooldown / busy. While a box runs the
    beat is not asked (speech_gestures `hand_line`); the box's own handshake is asked again for a moment (retry=True)."""
    from app import robot_body, speech_gestures

    monkeypatch.setattr(robot_body, "_server_gate", lambda action: True)
    face = object()
    monkeypatch.setitem(hl.STATE, "busy", None)
    assert speech_gestures._why_not(face, "raise_right_arm") != "hand_line"
    monkeypatch.setitem(hl.STATE, "busy", {"id": "greet_1", "seq": 1, "phase": "saying"})
    assert hl.holds_arm() is True
    assert speech_gestures._why_not(face, "raise_right_arm") == "hand_line"
    assert speech_gestures._why_not(face, "raise_left_arm") == "hand_line"
    monkeypatch.setitem(hl.STATE, "busy", None)
    assert hl.holds_arm() is False


# ---- card 1 the gamepad's way on the iPad (owner 30 Nov "ทั้งสอง การ์ด1 แบบเดิม และจอย"; the iPad's order box is the file's) ----

def test_the_ipad_presses_card_1_the_gamepads_way(chromium, real_order):  # noqa: F811
    from tests.test_ceremony_ipad_cards import IpadPage

    order = _ready(real_order)
    flat = [(sc["n"], st) for sc in order["scenes"] for st in sc["steps"]]
    n, opening = next((n, st) for n, st in flat if st["do"] == "opening")
    box = next((st for _m, st in flat if st.get("in_box")), None)
    assert box is not None, "the real order has card 1's in-box tick"
    box["mark"] = {"state": "done"}                      # (ticked already: the press is the opening's own)
    page = IpadPage(chromium, _hand_state(order))
    try:
        b = page.page.locator("#ipadCardOneHand")
        assert b.is_visible() and "ออกจากกล่องแล้วขับจอย" in b.inner_text()
        b.click()
        page.page.wait_for_timeout(200)
        if not any(path == "/ceremony/order/step" for path, _b in page.sent):
            assert "แตะอีกครั้ง" in b.inner_text(), "a second tap first (the tile's own arming)"
            page.page.wait_for_timeout(400)
            b.click()
            page.page.wait_for_timeout(400)
        assert ("/ceremony/order/step", {"n": n, "i": opening["i"], "hand_after_out": True}) in page.sent
        # running / done: no press from here
        opening["mark"] = {"state": "done"}
        page.redraw(_hand_state(order))
        assert b.is_disabled() and "จบแล้ว" in b.inner_text()
    finally:
        page.ctx.close()


def test_card_2_s_first_line_says_the_opener_comes_first_when_it_is_due(chromium, real_order):  # noqa: F811
    """Chat aa 1 Dec: card 1 ended at Khun Miki (or out of the box for the gamepad) without starting card 2 -- card 2's
    first line pressed in its section IS card 2's press, "Allow me…" first (event_order.press): said on that row."""
    order = _ready(real_order)
    flat = [(sc["n"], st) for sc in order["scenes"] for st in sc["steps"]]
    opening = next(st for _n, st in flat if st["do"] == "opening")
    p = Page(chromium, _hand_state(order), mode=None)
    try:
        first = p.page.locator("#card2Btns button").first
        assert "Allow me" not in first.inner_text(), "card 1 not done yet: nothing to say"
        opening["mark"] = {"state": "done"}
        opening["opening"] = dict(opening.get("opening") or {}, tour={"ended": "done_at_counter"})
        p.redraw(_hand_state(order))
        assert "กดแล้วพูด Allow me… ก่อน" in p.page.locator("#card2Btns button").first.inner_text()
        assert "Allow me" not in p.page.locator("#card2Btns button").nth(1).inner_text(), "the first line only"
    finally:
        p.ctx.close()


