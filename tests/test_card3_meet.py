"""Card 3's meet (owner 26 Nov ~00:20, after the rehearsal): "ตอนจะให้มิกิไปลูกโลก ให้หุ่นเดินมาหามิกิที่หน้าเคาน์เตอร์แล้วก็เอามือ
ซ้ายขึ้นเหมือนเชิญ ให้เดินตามมา" -- the walk to the globe (the event file's beside_globe, its `meet`) is three parts, in
event_host.go_spot: the walk to Khun Miki at the counter (beside_host, card 1's head-on way in), her LEFT arm up there as an
invitation (the recorded raise_left_arm, the app brings it down), then the walk to the globe as before.

What these hold down:
* the three parts in that order, the gesture only with no walk on, the globe's walk only once the app says the arm is
  down -- and every walk through event_walk.start (its arm rest, its stop count from the press);
* the gesture refused or never answered: on to the globe all the same (a turnlog row says so);
* a person's stop, another press, the walk in not arriving, the arm stopped on the robot: card 3 ends there;
* the ceremony order's walk step: running through all three, done when the globe's walk arrives, failed with the
  reason when card 3 ends early.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from app import event_host, event_order, event_script, event_tour, event_walk, robot_body
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]
EVENT = ROOT / "data" / "events" / "floor1_event.json"
HOST = (-8.92, -4.24)
END = (-10.9, -7.18, 45.0)                               # card 1's end spot (screen_end): where card 3 sets out
#: event_host.load as the server has it (the `robot` fixture puts a reader of the test's own copy in its place)
_REAL_LOAD = event_host.load
#: event_host._gesture as the server has it: robot_body.staff_request asked again while the arm answers busy
_REAL_GESTURE = event_host._gesture


def _doc(hold_s: float = 0.05) -> dict:
    raw = json.loads(EVENT.read_text(encoding="utf-8"))
    raw["spots"]["beside_globe"]["meet"]["hold_s"] = hold_s   # the test's own copy: not seconds of waiting
    return raw


class FakeRun:
    def __init__(self, spot: str, rid: str):
        self.id, self.spot, self.state, self.reason = rid, spot, "walking", None

    def view(self) -> dict:
        return {"id": self.id, "spot": self.spot, "state": self.state,
                "reason_th": None if self.state == "arrived" else "มีคนหรือของขวางทาง"}


@pytest.fixture
def robot(monkeypatch):
    """Everything go_spot reaches past the event file, faked and recorded: the walks (each ends as `ends` says, after a
    few ticks), the board's pose (card 1's end, then where the last walk arrived), the gesture (its app rows as `arm`
    says), the turnlog."""
    from app import event_roam, face_mirror, turnlog

    log: list[tuple] = []
    rows: list[dict] = []
    ends: dict[str, str] = {}
    arm = {"mode": "done"}
    at = {"pose": END}
    runs: list[FakeRun] = []

    async def nothing(*a, **k):
        return None

    async def start(spot_id, name, steps, *, dock=None, on_end=None, stops_seen=None, beat=True, **k):
        log.append(("walk", spot_id, [dict(s) for s in steps or []], stops_seen, beat,
                    (robot_body.STATE.get("last_action"), robot_body.STATE.get("state"))))
        if stops_seen is not None and event_walk.stops() != stops_seen:
            return {"ok": False, "error": "stopped", "error_th": "หยุดแล้ว"}
        run = FakeRun(spot_id, "run-%d" % (len(runs) + 1))
        runs.append(run)
        event_walk.STATE["run"] = run

        async def go():
            await asyncio.sleep(0.05)
            if run.state == "walking":
                run.state = ends.get(spot_id, "arrived")
                if run.state == "arrived":
                    at["pose"] = HOST + (0.0,) if spot_id == "beside_host" else at["pose"]
                else:
                    run.reason = "something ahead"
        asyncio.get_running_loop().create_task(go())
        return {"ok": True, "run": run.view()}

    async def where():
        return at["pose"]

    async def gesture(action, **k):
        log.append(("gesture", action, event_walk.walking()))
        if arm["mode"] == "refused":
            return {"ok": False, "error": "not_playable", "error_th": "หุ่นไม่มีท่านี้"}

        async def app_rows():
            if arm["mode"] == "silent":
                return
            await asyncio.sleep(0.02)
            robot_body.STATE.update(last_action=action, state="started", reason=None, at=time.time())
            await asyncio.sleep(0.05)
            robot_body.STATE.update(last_action=action, state=arm["mode"], reason=None, at=time.time())
        asyncio.get_running_loop().create_task(app_rows())
        return {"ok": True}

    async def walk_line(spot_id, rec, seen):
        log.append(("line", spot_id))

    voice = {"first_after": 0.01}

    async def spot_line(spot_id, rec, seen, what, *, on_first=None):
        # the invitation's line said with the arm (owner 27 Nov): where the arm stood when it began
        log.append(("say", what, robot_body.STATE.get("last_action"), robot_body.STATE.get("state")))
        await asyncio.sleep(voice["first_after"])    # (event_cues.play_line answers once her first word is out)
        log.append(("first_word", what, time.monotonic()))
        if on_first is not None:
            on_first(True)
        return True

    def music(op, **kw):
        log.append(("music", op, kw.get("track")))
        return True

    monkeypatch.setattr(event_host, "load", lambda: event_host._normalise(_doc(), {}))
    monkeypatch.setattr(event_host, "dock_doc", lambda doc: None)
    monkeypatch.setattr(event_host, "_gesture", gesture)
    monkeypatch.setattr(event_host, "_robot_settling", lambda: False)
    monkeypatch.setattr(event_host, "_walk_line", walk_line)
    monkeypatch.setattr(event_host, "_spot_line", spot_line)
    monkeypatch.setattr(event_tour, "music", music)
    monkeypatch.setattr(event_host, "MEET_TICK_S", 0.01)
    monkeypatch.setattr(event_host.event_pageant, "end", nothing)
    monkeypatch.setattr(event_roam, "stop", nothing)
    monkeypatch.setattr(event_walk, "stop", nothing)
    monkeypatch.setattr(event_walk, "start", start)
    monkeypatch.setattr(event_tour, "_where", where)
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: False)
    monkeypatch.setattr(face_mirror, "motion", lambda *a, **k: None)
    monkeypatch.setattr(turnlog, "record", lambda event, **f: rows.append({"event": event, **f}))
    robot_body.reset_state()
    event_walk.STATE.update(run=None, stops=0, last_stop=None)
    yield {"log": log, "rows": rows, "ends": ends, "arm": arm, "runs": runs, "voice": voice}
    event_walk.STATE.update(run=None, stops=0, last_stop=None)


def _walks(log) -> list:
    return [e for e in log if e[0] in ("walk", "gesture")]


def test_the_real_globe_spot_has_the_meet_and_the_new_end():
    """The event file: the meet at Khun Miki's counter spot, her left arm; the globe's point and heading measured on the
    robot 26 Nov (-6.52, 0.37), turned out to -178 by the owner's word."""
    spots = event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {})["spots"]
    meet = event_host.meet_of(spots["beside_globe"], spots)
    assert meet == {"spot": "beside_host", "gesture": "raise_left_arm", "hold_s": 2.5, "glide": 0.6}, meet
    assert spots["beside_host"].get("head_on_m") == 1.0              # card 1's way in: back from the table first


def test_a_meet_that_cannot_be_done_is_no_meet():
    spots = event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {})["spots"]
    globe = dict(spots["beside_globe"])
    for bad in ({"spot": "nowhere", "gesture": "raise_left_arm"}, {"spot": "dock", "gesture": "raise_left_arm"},
                {"spot": "beside_globe", "gesture": "raise_left_arm"}, {"spot": "beside_host", "gesture": "stop"},
                {"spot": "beside_host", "gesture": "handshake"}, {"spot": "beside_host", "gesture": "nod"},
                {"spot": "beside_host", "gesture": "raise_left_arm", "hold_s": 60},
                {"spot": "beside_host", "gesture": "raise_left_arm", "glide": 2.0}, "beside_host"):
        assert event_host.meet_of(dict(globe, meet=bad), spots) is None, bad
    assert event_host.meet_of(dict(globe, meet=None), spots) is None


def test_card3_walks_to_khun_miki_raises_the_left_arm_then_walks_to_the_globe(robot):
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    log = robot["log"]
    order = [(e[0], e[1]) for e in _walks(log)]
    assert order == [("walk", "beside_host"), ("gesture", "raise_left_arm"), ("walk", "beside_globe")], order
    first, gesture, last = _walks(log)
    # part 1: card 1's counter leg -- the head-on point a metre back from the table, then straight in, facing it
    glide = next(s for s in first[2] if s.get("glide"))
    assert glide["glide"] == [[-9.92, -4.24], [-8.92, -4.24]] and glide["face"] == 0.0 and glide["speed"] == 0.6
    assert first[3] == 0 and first[4] is True                       # the press's stop count; the press itself
    # part 2: no walk on when the arm went up
    assert gesture[2] is False
    # part 3: only once the app said the arm is down, from the press's stop count, not the press any more
    assert last[5] == ("raise_left_arm", "done"), last[5]
    assert last[3] == 0 and last[4] is False
    steps = last[2]
    assert any(s.get("glide") and s["glide"][-1] == [-6.52, 0.37] for s in steps)
    # the turn out to the lobby is the glide's own last turn (28 Nov: one turn, not two halves with a stand between)
    assert steps[-1]["glide"][-1] == [-6.52, 0.37] and steps[-1]["face"] == -178.0, steps[-1]
    assert steps[-1]["face_w_spin"] == event_tour.TURN_W_SPIN and not [s for s in steps if s.get("do") == "turn"]
    # the answer is the globe's walk: its run is what the order's mark follows
    assert out["walk"]["run"]["id"] == robot["runs"][-1].id and robot["runs"][-1].spot == "beside_globe"
    assert out["meet"]["gesture"]["state"] == "done"
    phases = [r.get("phase") for r in robot["rows"] if r["event"] == "event_walk"]
    assert phases == ["meet_walk", "meet_gesture", "meet_on"], phases


def test_the_invitation_line_comes_with_the_left_arm_and_the_music_with_the_walk_on(robot):
    """Owner 27 Nov rehearsal: "เชิญที่เสียงกับท่าไม่พร้อมกันมันดีเลย์ไป" -- the left arm up at 10:50:12, the line on the walk
    on at 10:50:29. Now the line once the app says the arm is going up, before the walk on; the hall's music with the
    walk on at once (no line left to wait for), never the walk's own line again."""
    from app import event_tour as tour

    tour.HAND_AFTER_LINE_S = 0.1                                      # (conftest puts it back to 0 for the next test)
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    log = robot["log"]
    kinds = [e[0] for e in log if e[0] in ("walk", "gesture", "say", "line", "music")]
    # her line first, the arm after it (then "มือทำก่อนเสียง": HAND_AFTER_LINE_S)
    assert kinds[:4] == ["walk", "say", "gesture", "walk"], log
    say = next(e for e in log if e[0] == "say")
    assert say[1] == "first" and say[2] != "raise_left_arm", say      # before the arm was asked for
    assert not [e for e in log if e[0] == "line"], log               # not said again over the walk on
    walk_on = max(i for i, e in enumerate(log) if e[0] == "walk")
    music = [i for i, e in enumerate(log) if e[0] == "music" and e[1] == "walk"]
    assert music and music[0] > walk_on, log
    assert out["meet"]["gesture"]["said_first"] is True


def test_the_invitation_arm_counts_from_her_first_word_not_from_the_line_asked(robot, monkeypatch):
    """Review 27 Nov: HAND_AFTER_LINE_S counted from the line's task being made, and `_spot_line` goes on to the END of
    her voice -- so a line slow to start (her reply still on, the lock) had the left arm up before her voice again. Now
    the arm waits for her first word (`on_first`), then the lead."""
    monkeypatch.setattr(event_tour, "HAND_AFTER_LINE_S", 0.1)
    robot["voice"]["first_after"] = 0.4
    real = event_host._gesture
    up = []

    async def timed(action, **k):
        up.append(time.monotonic())
        return await real(action, **k)

    monkeypatch.setattr(event_host, "_gesture", timed)
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    word = next(e[2] for e in robot["log"] if e[0] == "first_word")
    assert up and up[0] - word >= 0.1 - 0.03, (up, word)


def test_the_invitation_line_gets_no_talking_beat_and_its_arm_is_asked_once(robot, monkeypatch):
    """Rehearsal 28 Nov 01:27:11-23 (owner: "ตอนเชิญคุณมิกิ เหมือนพูดไปประโยคหนึ่ง อีกประโยคเงียบ"): the invitation's line went
    out, her talking arm (SPEECH_GESTURES) sent a beat 0.8 s into it -- raise_left_arm, accepted -- and the invitation's own
    left arm, asked HAND_AFTER_LINE_S after her first word, was refused `busy` ten times until the line was over, then
    went up again in silence for 7.3 s: one arm with the words, one without. Now the meet holds the arm from the beats
    (event_host.meet_holds_arm -> speech_gestures "meet"): no beat at all, the invitation's arm asked once. The real
    pacing, the real gates and the real `_gesture` retry; the app is a fake that answers busy while a beat plays."""
    from app import speech_gestures
    from tests.test_speech_gestures import Face, caps

    for flag in ("robot_body_enabled", "robot_arm_enabled", "robot_arm_motion_enabled", "speech_gestures"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "robot_body_ack_timeout_s", 0.5)
    monkeypatch.setattr(settings, "speech_gesture_first_s", 0.0)
    monkeypatch.setattr(settings, "speech_gesture_min_left_s", 1.0)
    monkeypatch.setattr(settings, "speech_gesture_beat_min_left_s", 1.0)
    monkeypatch.setattr(settings, "speech_gesture_gap_s", 0.15)
    monkeypatch.setattr(event_tour, "HAND_AFTER_LINE_S", 0.2)
    monkeypatch.setattr(event_host, "ARM_RETRY_EVERY_S", 0.05)
    monkeypatch.setattr(event_host, "_gesture", _REAL_GESTURE)
    face = Face()
    caps(face)
    asked: list[str] = []
    beat_at: list[float] = []

    async def staff_request(action, **k):
        asked.append(action)
        beat_at.extend(time.monotonic() for _ in face.ws.commands()[len(beat_at):])
        if beat_at and time.monotonic() - beat_at[-1] < 0.4:
            return {"ok": False, "error": "busy", "error_th": "แขนกำลังทำท่าอื่น"}   # a talking beat plays

        async def app_rows():
            await asyncio.sleep(0.02)
            robot_body.STATE.update(last_action=action, state="started", reason=None, at=time.time())
            await asyncio.sleep(0.05)
            robot_body.STATE.update(last_action=action, state="done", reason=None, at=time.time())
        asyncio.get_running_loop().create_task(app_rows())
        return {"ok": True}

    async def spot_line(spot_id, rec, seen, what, *, on_first=None):
        face.speaks_for(3.0)                         # her line plays for 3 s: long enough for a beat
        speech_gestures.on_audio(face)               # its first chunk to the page: the pacer's clock starts
        await asyncio.sleep(0.02)
        if on_first is not None:
            on_first(True)
        await asyncio.sleep(0.6)
        return True

    monkeypatch.setattr(robot_body, "staff_request", staff_request)
    monkeypatch.setattr(event_host, "_spot_line", spot_line)

    async def go():
        try:
            return await event_host.go_spot("beside_globe", stops_seen=0)
        finally:
            speech_gestures.on_closed(face)

    out = asyncio.run(go())
    assert out["ok"], out
    assert face.ws.commands() == [], face.ws.commands()             # no talking beat over the invitation
    assert asked == ["raise_left_arm"], asked                       # its own arm, once, with the words
    assert out["meet"]["gesture"]["state"] == "done" and out["meet"]["gesture"]["said_first"] is True
    assert any(r["event"] == "speech_gesture" and r.get("reason") == "meet" for r in robot["rows"]), robot["rows"]
    assert event_host.meet_holds_arm() is False                     # let go once the meet answered


def test_the_globes_reveal_holds_the_talking_arm_while_it_shows(monkeypatch):
    """The other spot line with an arm of its own (the right hand and the arrival line at the globe): held too, and
    let go after."""
    seen = []

    async def gesture(name):
        seen.append(("gesture", event_host.meet_holds_arm()))
        return {"ok": True}

    async def line(spot_id, clip, seen_, what):
        seen.append(("line", event_host.meet_holds_arm()))

    async def counted(run):
        return None

    monkeypatch.setattr(event_host, "_gesture", gesture)
    monkeypatch.setattr(event_host, "_spot_line", line)
    monkeypatch.setattr(event_host, "_count_only", counted)
    monkeypatch.setattr(event_host, "_music", lambda what: None)
    monkeypatch.setattr(event_host.event_walk, "stops", lambda: 0)
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: False)
    run = FakeRun("beside_globe", "run-x")
    run.state = "arrived"
    show = {"gesture": "raise_right_arm", "arrive": {"file": "x.wav"}}
    asyncio.run(event_host._arrived_show("beside_globe", show, 0, [-6.52, 0.37, -178])(run))
    assert seen == [("gesture", True), ("line", True)], seen
    assert event_host.meet_holds_arm() is False


def test_no_music_for_a_walk_on_that_is_already_over(robot, monkeypatch):
    """Review 27 Nov: the hall's music for the walk on was started after `start` answered without asking whether that walk
    still went -- stopped by then, its own end (the music's off) had been and gone, and the music played on."""
    real = event_walk.start

    async def over_at_once(spot_id, name, steps, **k):
        out = await real(spot_id, name, steps, **k)
        if spot_id == "beside_globe":
            event_walk.STATE["run"].state = "stopped"     # a stop as `start` answered
        return out

    monkeypatch.setattr(event_walk, "start", over_at_once)
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"] and out["meet"]["gesture"]["said_first"] is True, out
    assert not [e for e in robot["log"] if e[0] == "music" and e[1] == "walk"], robot["log"]


def test_the_invitation_is_said_even_when_the_arm_is_refused(robot):
    robot["arm"]["mode"] = "refused"
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    assert [e[1] for e in robot["log"] if e[0] == "say"] == ["first"], robot["log"]
    assert out["meet"]["gesture"]["state"] == "refused" and out["meet"]["gesture"]["said_first"] is True


@pytest.mark.parametrize("mode, state", [("refused", "refused"), ("silent", "silent"), ("failed", "failed")])
def test_the_gesture_refused_or_unanswered_still_walks_on_to_the_globe(robot, monkeypatch, mode, state):
    monkeypatch.setattr(event_host, "MEET_START_S", 0.1)
    robot["arm"]["mode"] = mode
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    assert [(e[0], e[1]) for e in _walks(robot["log"])] == [
        ("walk", "beside_host"), ("gesture", "raise_left_arm"), ("walk", "beside_globe")]
    row = next(r for r in robot["rows"] if r.get("phase") == "meet_gesture")
    assert row["state"] == state and row["ok"] is False


def test_a_stop_after_the_walk_in_ends_card3_there(robot):
    """The red stop while the arm is up: no walk to the globe -- a stop between the parts ends the card."""
    async def go():
        task = asyncio.create_task(event_host.go_spot("beside_globe", stops_seen=0))
        for _ in range(300):
            if any(e[0] == "gesture" for e in robot["log"]):
                break
            await asyncio.sleep(0.01)
        event_walk.STATE.update(stops=event_walk.STATE["stops"] + 1, last_stop="staff")   # a person's stop
        t0 = time.monotonic()
        out = await task
        return out, time.monotonic() - t0

    robot["arm"]["mode"] = "silent"                                # the arm still up when the stop comes
    out, took = asyncio.run(go())
    assert out["ok"] is False and out["error"] == "stopped", out
    assert took < 1.0, "the card ends at the stop, not when the arm's wait runs out (%.1f s)" % took
    assert out["error_th"] == event_walk.REASONS_TH["staff"]
    assert [(e[0], e[1]) for e in _walks(robot["log"])] == [("walk", "beside_host"), ("gesture", "raise_left_arm")]


def test_a_stop_as_she_arrives_at_khun_miki_raises_no_arm(robot):
    async def go():
        task = asyncio.create_task(event_host.go_spot("beside_globe", stops_seen=0))
        for _ in range(300):
            if robot["runs"]:
                break
            await asyncio.sleep(0.005)
        event_walk.STATE.update(stops=1, last_stop="staff")
        return await task

    out = asyncio.run(go())
    assert out["ok"] is False and out["error"] == "stopped"
    assert [(e[0], e[1]) for e in _walks(robot["log"])] == [("walk", "beside_host")]


def test_another_press_during_the_invitation_ends_card3(robot):
    async def go():
        task = asyncio.create_task(event_host.go_spot("beside_globe", stops_seen=0))
        for _ in range(300):
            if any(e[0] == "gesture" for e in robot["log"]):
                break
            await asyncio.sleep(0.01)
        event_host.STATE["seq"] += 1                               # a scene / a spot / home pressed
        return await task

    robot["arm"]["mode"] = "silent"
    out = asyncio.run(go())
    assert out["ok"] is False and out["error"] == "replaced"
    assert not [e for e in robot["log"] if e[0] == "walk" and e[1] == "beside_globe"]


@pytest.mark.parametrize("ending", ["stopped", "failed"])
def test_the_walk_in_not_arriving_ends_card3_without_the_arm(robot, ending):
    """B on the robot, the board giving up, someone in the way past the walk's patience: no arm, no globe."""
    robot["ends"]["beside_host"] = ending
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"] is False and out["error"] == "meet_cut"
    assert out["error_th"].startswith(event_host.MEET_ERRORS_TH["meet_cut"])
    assert [(e[0], e[1]) for e in _walks(robot["log"])] == [("walk", "beside_host")]


def test_the_arm_stopped_on_the_robot_ends_card3(robot):
    robot["arm"]["mode"] = "stopped"
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"] is False and out["error"] == "arm_stopped"
    assert not [e for e in robot["log"] if e[0] == "walk" and e[1] == "beside_globe"]


def test_the_walk_in_refused_is_the_answer(robot, monkeypatch):
    async def refused(*a, **k):
        return {"ok": False, "error": "arm_not_rest", "error_th": "แขนไม่อยู่ท่าพัก"}

    monkeypatch.setattr(event_walk, "start", refused)
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"] is False and out["error"] == "arm_not_rest" and out["error_th"] == "แขนไม่อยู่ท่าพัก"
    assert not [e for e in robot["log"] if e[0] == "gesture"]


def test_the_spots_lights_go_once_a_walk_of_the_press_has_started(robot, monkeypatch):
    """Review 27 Nov #6: the spot's lights (CEREMONY_LIGHTS spot.<id>) went with the press -- a walk refused (in_box,
    arm_not_rest, the hand drive) switched them all the same. Now once the press's first walk has started (the meet's
    walk in), and once."""
    sent = []
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: sent.append((name, len(robot["log"]))) or True)
    assert asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))["ok"]
    assert [n for n, _ in sent] == ["spot.beside_globe"], sent
    walks = [i for i, e in enumerate(robot["log"]) if e[0] == "walk"]
    assert len(walks) == 2 and walks[0] < sent[0][1] <= walks[1]      # after the walk in started, before the walk on


@pytest.mark.parametrize("meet", [True, False])
def test_no_lights_for_a_walk_that_never_started(robot, monkeypatch, meet):
    sent = []
    monkeypatch.setattr(event_tour, "lights_moment", lambda name: sent.append(name) or True)

    async def refused(*a, **k):
        return {"ok": False, "error": "in_box", "error_th": "หุ่นยังอยู่ในกล่อง"}

    monkeypatch.setattr(event_walk, "start", refused)
    if not meet:
        raw = _doc()
        raw["spots"]["beside_globe"].pop("meet")
        monkeypatch.setattr(event_host, "load", lambda: event_host._normalise(raw, {}))
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"] is False and out["error"] == "in_box" and sent == []


def test_no_meet_is_the_walk_straight_to_the_spot(robot, monkeypatch):
    """The owner's flow off = the meet taken out of the file: one walk, as before (and a by-hand head-on walk never meets)."""
    raw = _doc()
    raw["spots"]["beside_globe"].pop("meet")
    monkeypatch.setattr(event_host, "load", lambda: event_host._normalise(raw, {}))
    assert asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))["ok"]
    assert [(e[0], e[1]) for e in _walks(robot["log"])] == [("walk", "beside_globe")]
    assert robot["log"][0][4] is True                               # the press, as ever


# ---- the ceremony order's walk step (app/event_order.py, unchanged): its progress through the three parts ----------

@pytest.fixture
def order(robot, tmp_path, monkeypatch):
    from tests.ceremony_app import ceremony_on

    target = tmp_path / "floor1_event.json"
    target.write_text(json.dumps(_doc(), ensure_ascii=False), encoding="utf-8")
    script = {"format": event_script.FORMAT, "host_th": "คุณมิกิ", "cues": [], "order": [
        {"n": 10, "title_th": "เปิดพรีวิว", "steps": [{"do": "walk", "spot": "beside_globe", "label_th": "ไปยืนข้างลูกโลก LED"}]}]}
    (tmp_path / "floor1_ceremony.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(settings, "event_file", str(target))
    monkeypatch.setattr(settings, "ceremony_file", str(tmp_path / "floor1_ceremony.json"))
    monkeypatch.setattr(settings, "event_walk_enabled", True)
    monkeypatch.setattr(event_walk, "RUN_DIR", tmp_path / ".run")
    monkeypatch.setattr(event_host, "load", _REAL_LOAD)       # the tmp file above, through the real reader
    event_host.reset()
    event_script.reset()
    event_order.reset()
    ceremony_on()
    yield robot
    event_host.reset()
    event_script.reset()
    event_order.reset()


def _mark() -> dict:
    return event_order.STATE["marks"][event_order._key(10, 0)]


def test_the_order_step_runs_through_all_three_parts_and_is_done_when_she_reaches_the_globe(order):
    seen = []

    async def go():
        task = asyncio.create_task(event_order.press(10, 0))
        while not task.done():
            mark = event_order.STATE["marks"].get(event_order._key(10, 0))
            if mark is not None:
                event_order._settle(event_order._scenes() or [])   # what the phone's poll does
                seen.append((mark["state"], mark.get("run"), [e[0] + ":" + e[1] for e in _walks(order["log"])][-1:]))
            await asyncio.sleep(0.01)
        return await task

    out = asyncio.run(go())
    assert out["ok"], out
    # while she walks in and invites, the step is running and follows no run yet (part 1 arriving is not card 3 done)
    during = [s for s in seen if s[2] and s[2][0] in ("walk:beside_host", "gesture:raise_left_arm")]
    assert during and all(s[0] == "running" and s[1] is None for s in during), seen
    mark = _mark()
    globe = order["runs"][-1]
    assert mark["state"] == "running" and mark["run"] == globe.id and globe.spot == "beside_globe"
    globe.state = "walking"
    event_order._settle(event_order._scenes() or [])
    assert _mark()["state"] == "running"
    globe.state = "arrived"
    event_order._settle(event_order._scenes() or [])
    assert _mark()["state"] == "done"


def test_the_order_step_fails_with_the_reason_when_card3_ends_at_khun_miki(order):
    order["ends"]["beside_host"] = "stopped"
    out = asyncio.run(event_order.press(10, 0))
    assert out["ok"] is False and out["error"] == "meet_cut"
    mark = _mark()
    assert mark["state"] == "failed" and mark["error_th"].startswith(event_host.MEET_ERRORS_TH["meet_cut"])
    assert not [e for e in order["log"] if e[0] == "walk" and e[1] == "beside_globe"]


# ---- review 26 Nov: pressed again at the globe; the walk on after the invitation ---------------------------------------

GLOBE = (-6.52, 0.37, -178.0)


def test_card3_pressed_again_at_the_globe_leaves_by_its_way_to_khun_miki(robot, monkeypatch):
    """_meet hands the event file's spots to meet_leg: standing at the globe, the walk to Khun Miki goes out by the
    globe's `leave_via` first -- never one glide from there through the cabinet."""
    asked = []

    async def where():
        asked.append(1)
        return GLOBE if len(asked) == 1 else HOST + (0.0,)

    monkeypatch.setattr(event_tour, "_where", where)
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    first = _walks(robot["log"])[0]
    leave = event_host._normalise(_doc(), {})["spots"]["beside_globe"]["leave_via"]
    glides = [s for s in first[2] if s.get("glide")]
    assert first[1] == "beside_host" and glides[0]["glide"] == leave, first[2]
    assert glides[-1]["glide"][-1] == list(HOST)


def test_the_walk_on_after_the_invitation_turns_at_the_watched_rate(robot):
    """Khun Miki follows her from his spot -- behind her, where the lidar does not look: every turn of the walk on to the
    globe (the glide's own, from its first one of ~78 deg right next to him, and the turn steps) at event_tour.TURN_W_SPIN;
    the walk in to him is as it was."""
    out = asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))
    assert out["ok"], out
    first, _gesture, last = _walks(robot["log"])
    on = [s for s in last[2] if s.get("glide") or s.get("do") == "turn"]
    assert on and all(s["w_spin"] == event_tour.TURN_W_SPIN for s in on), last[2]
    assert any(s.get("glide") for s in on)
    assert not [s for s in first[2] if "w_spin" in s], first[2]


def test_without_the_meet_the_globe_walk_turns_as_before(robot, monkeypatch):
    """No meet (no Khun Miki following, the staff's spot list without it): the glide asks no rate -- board_walk's own."""
    raw = _doc()
    raw["spots"]["beside_globe"].pop("meet")
    monkeypatch.setattr(event_host, "load", lambda: event_host._normalise(raw, {}))
    assert asyncio.run(event_host.go_spot("beside_globe", stops_seen=0))["ok"]
    steps = _walks(robot["log"])[0][2]
    assert [s for s in steps if s.get("glide")] and not [s for s in steps if s.get("glide") and "w_spin" in s], steps


def test_after_invitation_steps_keeps_a_slower_turn_and_leaves_the_rest():
    slow = event_tour.TURN_W_SPIN
    steps = [{"do": "undock"}, {"glide": [[0.0, 1.0]], "speed": 0.6}, {"do": "turn", "face": 10.0, "w_spin": 0.2},
             {"do": "turn", "face": 20.0, "look": True}, {"to": [1.0, 1.0], "face": 0.0}, {"do": "dock"}]
    got = event_host.after_invitation_steps(steps)
    assert got == [{"do": "undock"}, {"glide": [[0.0, 1.0]], "speed": 0.6, "w_spin": slow},
                   {"do": "turn", "face": 10.0, "w_spin": 0.2}, {"do": "turn", "face": 20.0, "look": True, "w_spin": slow},
                   {"to": [1.0, 1.0], "face": 0.0}, {"do": "dock"}], got
    assert steps[1] == {"glide": [[0.0, 1.0]], "speed": 0.6}          # the plan given is not changed in place
    assert event_host.after_invitation_steps(None) is None and event_host.after_invitation_steps([]) == []
