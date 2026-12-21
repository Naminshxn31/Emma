"""The walking review of 29 Nov 2026 (read-only review, then the fixes; the robot was off): what a card walk does when
something goes wrong mid-way. One test group per fix:

1. a dock re-learnt at the robot that is far from floor1.json's (the box moved since) is NOT the dock: the file's pose,
   the morning row red, and "วัดแท่นใหม่" searches round the file's pose;
2. "กลับแท่น" with her at the dock and off its contacts walks nothing (the map's dock walk drove 2.94 m out first);
3. card 1's corner walk / wave turn waves "where she stands" only for something the lidar saw or the map's gates --
   never after B / the robot's screen, a stall (an E-stop) or a bumper;
4. a card leg that reached its spot and then read Q < 40 (board_walk's last check) is arrived, not the card's end;
5. "เดินต่อ" of a glide cut between its points goes on from the next one, not back to one she passed;
6. /event/resume counts a red stop that lands while its steps are planned;
7. card 1 keeps the trimmed head still: the app's own 10 s centring is not left to move it;
8. board_walk stops itself (the SIGTERM way) when the server that started it is gone;
9. the phones' words: a stall is the E-stop's, a ceremony walk's lost face is the ceremony app's, card 1's walks and the
   walk home are not "press the step again", and the runbook no longer says a quiet page stops a pressed walk.
Nothing here moves a robot: fake walkers, fake chassis, no fork on Windows.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import math
import os
import sys
import time
from pathlib import Path

import pytest

from app import event_host, event_tour, event_walk
from app.config import settings
from tests.test_event_host import _settle, _walker, event  # noqa: F401 -- fixtures, used by name

ROOT = Path(__file__).resolve().parents[1]
#: read through this name (a mutation run points it at a copy)
BOARD_WALK = Path(os.environ.get("WALKFIX_BOARD_WALK") or ROOT / "scripts" / "board_walk.py")

#: floor1.json's dock of 29 Nov (the box by the multimedia room's door) and the robot's spots file of 28 Nov 12:25
NEW_DOCK = {"pose": [-12.70, -6.58, -17.7], "approach": [-9.89, -7.45], "back_from_m": 1.9, "axis_offset_deg": 2.3,
            "leave_by_approach": True}
EAST_BOX = [-6.934, -6.907, 164.9]


def _bw():
    spec = importlib.util.spec_from_file_location("board_walk_review1129", BOARD_WALK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _route(path: Path, dock: dict) -> None:
    """The event fixture's event file pointed at a route file with `dock`."""
    route = path.parent / "route_1129.json"
    route.write_text(json.dumps({"dock": dock, "paths": {}}), encoding="utf-8")
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["route_file"] = str(route)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    event_host._cache.update(key=None)
    event_host._dock_cache.update(key=None, dock=None)


def _spots_dock(pose, recorded_at="2026-11-28 01:17") -> None:
    event_host.spots_path().write_text(json.dumps({"spots": {}, "dock": {"pose": list(pose), "recorded_at": recorded_at}}),
                                       encoding="utf-8")
    event_host._cache.update(key=None)


def _chassis(monkeypatch, pose, docking="not_on_dock"):
    from app import robot_chassis

    async def read_pose():
        return {"x": pose[0], "y": pose[1], "yaw": math.radians(pose[2])}

    async def power():
        return {"dockingStatus": docking, "isCharging": docking == "on_dock", "batteryPercentage": 80}

    monkeypatch.setattr(robot_chassis, "configured", lambda: True)
    monkeypatch.setattr(robot_chassis, "pose", read_pose)
    monkeypatch.setattr(robot_chassis, "power", power)


def _spawned(monkeypatch) -> list:
    seen = []
    spawn = event_walk._spawn

    async def keep(route):
        seen.append(json.loads(Path(route).read_text(encoding="utf-8"))["paths"]["event"]["steps"])
        return await spawn(route)

    monkeypatch.setattr(event_walk, "_spawn", keep)
    return seen


QUICK = "import json; print('@@ ' + json.dumps({'started': True}), flush=True)"


# ---- 1. the stale re-learnt dock ------------------------------------------------------------------------------------

def test_a_relearnt_dock_far_from_the_files_is_not_the_dock_and_the_morning_row_says_so(event, monkeypatch):
    _route(event, NEW_DOCK)
    _spots_dock(EAST_BOX)
    doc = event_host.load()
    dock = event_host.dock_doc(doc)
    assert dock["pose"] == NEW_DOCK["pose"] and dock["approach"] == NEW_DOCK["approach"]
    stale = event_host.stale_relearn(doc)
    assert stale and stale["pose"] == EAST_BOX and stale["off_m"] > 5.0, stale
    view = event_host.relearn_view()
    assert view["today"] is False and view["stale"]
    from app import event_readiness

    row = next(r for r in event_readiness._live() if r["th"] == "วัดแท่นแล้ววันนี้")
    assert row["ok"] is False and "วัดแท่นใหม่" in row["detail_th"] and "ไม่ตรงกับแท่นในไฟล์" in row["detail_th"], row


@pytest.mark.parametrize("shift, turn, used", [((0.20, 0.0), 0.0, True), ((0.0, 0.14), 6.0, True),
                                               ((0.29, 0.0), 0.0, True), ((0.31, 0.0), 0.0, False),
                                               ((0.10, 0.0), 11.0, False)])
def test_a_relearnt_dock_near_the_files_is_used_as_before(event, shift, turn, used):
    _route(event, NEW_DOCK)
    x, y, deg = NEW_DOCK["pose"]
    learnt = [round(x + shift[0], 3), round(y + shift[1], 3), round(deg + turn, 1)]
    _spots_dock(learnt, recorded_at=time.strftime("%Y-%m-%d 07:50"))
    doc = event_host.load()
    assert event_host.dock_doc(doc)["pose"] == (learnt if used else NEW_DOCK["pose"])
    assert (event_host.stale_relearn(doc) is None) is used
    assert event_host.relearn_view()["today"] is used


def test_the_relearn_searches_round_the_files_pose_even_with_a_relearnt_one(event, monkeypatch):
    _route(event, NEW_DOCK)
    _spots_dock([-12.60, -6.58, -17.7])                   # a good re-learn, 10 cm off the file's
    asked = []

    async def status():
        return "on_dock"

    async def find(dock, *, set_it, hold=None):
        asked.append(list(dock["pose"]))
        return {"ok": True, "found": {"ok": False, "fit": 0.1}}

    monkeypatch.setattr(event_host, "_docking_status", status)
    monkeypatch.setattr(event_walk, "find_dock_pose", find)
    asyncio.run(event_host.relearn_dock())
    assert asked == [NEW_DOCK["pose"]]
    # the walks themselves still use the good re-learn
    assert event_host.dock_doc(event_host.load())["pose"] == [-12.60, -6.58, -17.7]


# ---- 2. "กลับแท่น" at the dock, off its contacts -----------------------------------------------------------------------

def _at(along, aside=0.0, turn=0.0):
    x, y, deg = -7.3, -6.2, 168.8                         # the event fixture's route dock
    h = math.radians(deg)
    return (x + along * math.cos(h) - aside * math.sin(h), y + along * math.sin(h) + aside * math.cos(h), deg + turn)


@pytest.mark.parametrize("pose, walks", [(_at(0.10), False), (_at(-0.05, 0.12, -4.0), False), (_at(0.149), False),
                                         (_at(0.16), True), (_at(0.05, 0.16), True), (_at(0.05, 0.0, 6.0), True)])
def test_home_by_the_map_from_at_the_dock_off_its_contacts_walks_nothing(event, monkeypatch, pose, walks):
    _walker(monkeypatch, QUICK)
    seen = _spawned(monkeypatch)
    _chassis(monkeypatch, pose)
    out = asyncio.run(event_host.go_home(way="map"))
    if walks:
        assert seen and seen[-1][-1].get("do") == "dock", out
    else:
        assert out == {"ok": False, "error": "at_dock", "error_th": event_host.AT_DOCK_TH, "way": "map"}
        assert seen == [] and "ดันหุ่นเข้าแท่นเบาๆ" in out["error_th"]


def test_home_on_the_contacts_is_the_dock_walk_as_ever(event, monkeypatch):
    _walker(monkeypatch, QUICK)
    seen = _spawned(monkeypatch)
    _chassis(monkeypatch, _at(0.0), docking="on_dock")      # board_walk's dock says "already on the dock", moves nothing
    asyncio.run(event_host.go_home(way="map"))
    assert seen and seen[-1][-1].get("do") == "dock"


@pytest.mark.parametrize("along, backs", [(0.03, False), (0.06, True)])
def test_home_along_the_line_keeps_its_own_rule_and_the_same_words(event, monkeypatch, along, backs):
    _walker(monkeypatch, QUICK)
    seen = _spawned(monkeypatch)
    event_walk._note_forward_line({"from": [0.0, 0.0, 90.0], "to": [0.0, 1.0, 90.0], "on_dock": True})
    _chassis(monkeypatch, (0.0, along, 90.0))
    out = asyncio.run(event_host.go_home(way="back"))
    if backs:
        assert seen and "back_to" in seen[-1][0], out    # a few cm back onto the contacts: no excursion
    else:
        assert out["error_th"] == event_host.AT_DOCK_TH and seen == []


# ---- 3. and 4. card 1's walk ends --------------------------------------------------------------------------------------

@pytest.fixture
def card(tmp_path, monkeypatch):
    """event_tour._walk with event_walk.start faked: the walker 'ended' as each test says."""
    monkeypatch.setattr(event_walk, "RUN_DIR", tmp_path / ".run")
    event_tour.reset()
    event_tour.STATE.update(seq=7, owner="event", ended=None, phase="waving", plan=[{"kind": "walk", "spot": "x"}],
                            until=time.monotonic() + 60.0)
    monkeypatch.setattr(event_tour, "_why_not", lambda seq, leg=None: None)
    monkeypatch.setattr(event_host, "_spawn", lambda coro: coro.close())

    def walk(fields: dict, steps: list[dict], **kw):
        async def start(spot, name, st, *, dock=None, on_end=None, on_event=None, **more):
            run = event_walk.Run(spot, name)
            run.steps = [dict(s) for s in st]
            run.saw_started = True
            for k, v in fields.items():
                setattr(run, k, v)
            event_walk.STATE["run"] = run

            async def finish():
                await asyncio.sleep(0.01)
                await on_end(run)

            asyncio.get_running_loop().create_task(finish())
            return {"ok": True, "run": {"id": run.id}}

        monkeypatch.setattr(event_walk, "start", start)
        got = asyncio.run(event_tour._walk(7, kw.pop("spot", "forward"), "x", steps, None, **kw))
        return got, event_tour.STATE["ended"], event_walk.STATE["run"]

    return walk


TURN = [{"do": "turn", "face": 80.0, "w_spin": 0.3, "label": "หันหาแขก", "map": True}]
CORNER = [{"forward": 1.3, "short_ok": False}, {"glide": [[-9.89, -7.42]], "face": 80.0, "after_box": True}]
#: board_walk's stop lines as event_walk keeps them (`_pump`: the STOP line, 120 characters at most)
TAKEN = "step 2 ไปมุมแล้วหันหาแขก: the board's velocity action was taken away (B / the robot's screen) -- stopped"
STALL = ("step 2 ไปมุมแล้วหันหาแขก: asked to go and not moving (caught on something below the lidar?) -- the front sonars "
         "read clear (an E-stop pressed?)")[:120]
SHORT_ENDS = [{"state": "stopped", "reason": TAKEN}, {"state": "stopped", "reason": STALL},
              {"state": "stopped", "reason": "turn: 20 s and still 31.0° off"},
              {"state": "stopped", "reason": "turn: board event (bumper?) -- stopped where it is"},
              {"state": "stopped", "reason": "app_stop"}]
HELD_SHORT = [{"state": "stopped", "reason": "step 2 ไปมุม: something 0.30 m ahead for 45 s", "blocked_by": "lidar"},
              {"state": "stopped", "reason": "step 2 ไปมุม: something 0.40 m ahead for 45 s"},          # no `blocked` line
              {"state": "stopped", "reason": "step 1 x: something on the right, where the arm is for 45 s (1.0 of 1.3 m)"},
              {"state": "stopped", "reason": "no room to turn 70° here: the arms would pass 0.02 m from something"},
              {"state": "stopped", "reason": "localization quality 30 < 40 after the walk out (step 2) -- set the pose first"},
              {"state": "failed", "reason": "step 2: ended 0.72 m from the point"}]


@pytest.mark.parametrize("fields", SHORT_ENDS)
def test_the_wave_turn_ends_the_card_after_a_persons_stop_a_stall_or_a_bumper(card, fields):
    got, ended, run = card(fields, TURN, where=None, cut="wave_turn_cut", soft=True, wheels=False)
    assert got is False and ended is not None, (fields, ended)
    assert run.by == "card1"                             # the phones' next move: card 1's rows


@pytest.mark.parametrize("fields", HELD_SHORT)
def test_the_wave_turn_held_short_by_what_the_lidar_saw_waves_where_she_stands(card, fields):
    got, ended, _run = card(fields, TURN, where=None, cut="wave_turn_cut", soft=True, wheels=False)
    assert got is False and ended is None, (fields, ended)


@pytest.fixture
def out_of_box(monkeypatch):
    from app import event_box

    monkeypatch.setattr(event_box, "walk_ended", lambda run, of_m, tol_m, first_step=False: "full")
    monkeypatch.setattr(event_walk, "walked_m", lambda run: 1.3)

    async def released():
        return True

    monkeypatch.setattr(event_tour, "_release_box_when_still", released)


@pytest.mark.parametrize("fields", SHORT_ENDS)
def test_the_corner_walk_ends_the_card_after_a_persons_stop_a_stall_or_a_bumper(card, out_of_box, fields):
    got, ended, _run = card(fields, CORNER, where=None, rested_at=None, wheels=False, cut="debut_cut", box_of=1.3,
                            corner=True)
    assert got is False and ended is not None, (fields, ended)


@pytest.mark.parametrize("fields", HELD_SHORT)
def test_the_corner_walk_held_short_by_what_the_lidar_saw_waves_where_she_stands(card, out_of_box, fields):
    got, ended, _run = card(fields, CORNER, where=None, rested_at=None, wheels=False, cut="debut_cut", box_of=1.3,
                            corner=True)
    assert got is True and ended is None and event_tour.STATE["walk_arrived"] is False, (fields, ended)


LEG = [{"do": "undock"}, {"glide": [[-8.92, -4.24]], "face": 0.0, "speed": 0.6}]


def test_a_leg_that_reached_its_spot_with_q_under_40_is_arrived(card):
    got, ended, _run = card({"state": "stopped", "reason": "step 2: localization quality 35"}, LEG, spot="beside_host",
                            where=0, retry=True, gate_retry=True)
    assert got is True and ended is None


@pytest.mark.parametrize("fields", [{"state": "stopped", "reason": "step 1: localization quality 35"},      # not her spot
                                    {"state": "stopped", "reason": "staff"},
                                    {"state": "stopped", "reason": "step 2: localization quality 35", "saw_started": False}])
def test_q_under_40_anywhere_else_still_ends_the_card(card, fields):
    got, ended, _run = card(fields, LEG, spot="beside_host", where=0, retry=True, gate_retry=True)
    assert got is not True and ended is not None, (fields, got, ended)


# ---- 5. and 6. "เดินต่อ" ------------------------------------------------------------------------------------------------

GLOBE = {"glide": [[-8.1, -0.25], [-6.52, 0.37]], "steer_in": True, "speed": 0.6, "face": -178, "label": "globe"}


def _stopped_globe_walk() -> event_walk.Run:
    run = event_walk.Run("beside_globe", "ข้างลูกโลก")
    run.steps = [{"do": "undock"}, dict(GLOBE)]
    run.done, run.state, run.reason = 1, "stopped", "staff"
    run.dock = dict(NEW_DOCK)
    event_walk.STATE["run"] = run
    return run


def test_resume_of_a_glide_goes_on_from_the_next_point_not_back(event, monkeypatch):
    _stopped_globe_walk()

    async def where():
        return (-7.3, 0.06, 21.0)                         # past (-8.1, -0.25), on the way to (-6.52, 0.37)

    seen = {}

    async def start(spot, name, steps, **kw):
        seen.update(steps=steps, kw=kw)
        return {"ok": True}

    monkeypatch.setattr(event_tour, "_where", where)
    monkeypatch.setattr(event_walk, "start", start)
    asyncio.run(event_walk.resume_last(stops_seen=4))
    glide = next(s for s in seen["steps"] if s.get("glide"))
    assert glide["glide"] == [[-6.52, 0.37]] and seen["kw"]["stops_seen"] == 4


def test_resume_before_the_glides_first_point_keeps_it(event, monkeypatch):
    _stopped_globe_walk()

    async def where():
        return (-8.9, -3.0, 70.0)                         # not there yet

    seen = {}

    async def start(spot, name, steps, **kw):
        seen["steps"] = steps
        return {"ok": True}

    monkeypatch.setattr(event_tour, "_where", where)
    monkeypatch.setattr(event_walk, "start", start)
    asyncio.run(event_walk.resume_last())
    assert next(s for s in seen["steps"] if s.get("glide"))["glide"] == GLOBE["glide"]


def test_a_red_stop_while_resume_plans_its_steps_is_counted(event, monkeypatch):
    from fastapi.responses import JSONResponse

    from app import event_control_server as ecs

    _walker(monkeypatch, QUICK)
    seen = _spawned(monkeypatch)
    run = event_walk.Run("reception", "ส่วนต้อนรับ")
    run.steps, run.done, run.state, run.reason = [{"do": "undock"}, {"to": [-9.0, -5.2], "face": 90}], 1, "stopped", "staff"
    event_walk.STATE["run"] = run

    async def where():
        await event_walk.stop("staff")                    # the red stop, pressed while the pose is read
        return (-9.5, -5.0, 90.0)

    monkeypatch.setattr(event_tour, "_where", where)
    response = asyncio.run(ecs.resume())
    assert isinstance(response, JSONResponse)
    out = json.loads(response.body)
    assert out["ok"] is False and seen == [], out


# ---- 7. card 1's still head --------------------------------------------------------------------------------------------

@pytest.fixture
def head(monkeypatch):
    from app import head_follow, robot_body, robot_face_link

    sent = []

    async def look(session, pan, tilt, seq=None):
        sent.append((pan, tilt))
        return True

    monkeypatch.setattr(robot_face_link, "look", look)
    monkeypatch.setattr(settings, "head_follow", True)
    monkeypatch.setattr(settings, "head_pan_trim_pct", -10)
    monkeypatch.setattr(head_follow, "_tour", lambda: True)
    monkeypatch.setattr(head_follow, "_pageant", lambda: False)
    robot_body.STATE.update(last_action="rest", state="done", reason=None, at=time.time() - 30.0)
    follow = head_follow.HeadFollow(object())
    now = 1000.0
    # the ceremony's trimmed centre, told and taken 5 s ago
    follow.pan = follow.tilt = 0
    follow.confirmed, follow.confirmed_at, follow.confirmed_wall = (0, 0), now - 5.0, time.time() - 5.0
    follow.sent_at = now - 5.0
    return follow, sent, now


def test_card_one_re_sends_the_trimmed_centre_before_the_app_centres_it(head):
    follow, sent, now = head
    asyncio.run(follow.tick(now))
    assert sent == [(0, 0)] and follow.pending["why"] == "hold"


@pytest.mark.parametrize("what", ["no_trim", "arm_moved", "too_late", "turned", "unanswered", "too_soon"])
def test_card_one_re_sends_nothing_that_could_move_the_head(head, monkeypatch, what):
    from app import robot_body

    follow, sent, now = head
    if what == "no_trim":
        monkeypatch.setattr(settings, "head_pan_trim_pct", 0)
    elif what == "arm_moved":                             # a handshake's group 6 since: the head is where it put it
        robot_body.STATE.update(last_action="handshake", state="started", at=time.time() - 1.0)
    elif what == "too_late":                              # the app may have centred it itself (10 s)
        follow.confirmed_at = now - 8.5
    elif what == "turned":
        follow.pan = 12
    elif what == "unanswered":
        follow.pending = {"seq": 1, "pan": 0, "tilt": 0, "at": now - 1, "why": "hold"}
    elif what == "too_soon":
        follow.sent_at = now - 2.0
    asyncio.run(follow.tick(now))
    assert sent == [], what


# ---- 8. board_walk stops with its server ---------------------------------------------------------------------------------

def test_board_walk_stops_itself_when_its_parent_is_gone():
    bw = _bw()
    ppid = {"v": 4321}
    killed = []
    ticks = {"n": 0}

    hushed = []

    def sleep(s):
        ticks["n"] += 1
        if ticks["n"] == 25:
            ppid["v"] = 1                                 # the server died: init took the walker

    t = bw.stop_with_parent(0.0, getppid=lambda: ppid["v"], kill=lambda: killed.append(ticks["n"]), platform="linux",
                            sleep=sleep, quiet=lambda: hushed.append(ticks["n"]))
    t.join(2.0)
    # 24 checks with the parent alive and not one stop; the first check after it died: its output quiet, then the stop
    assert killed == [25] and hushed == [25] and not t.is_alive()


def test_board_walk_never_watches_where_it_cannot():
    bw = _bw()
    killed = []
    assert bw.stop_with_parent(getppid=lambda: 4321, kill=lambda: killed.append(True), platform="win32") is None
    assert bw.stop_with_parent(getppid=lambda: 1, kill=lambda: killed.append(True), platform="linux") is None
    assert killed == []


def test_board_walk_watches_its_parent_only_when_asked(monkeypatch):
    bw = _bw()
    asked = []

    class Done(Exception):
        pass

    monkeypatch.setattr(bw, "stop_on_signals", lambda: None)
    monkeypatch.setattr(bw, "stop_with_parent", lambda *a, **k: asked.append(True))

    def stop(*a):
        raise Done()

    monkeypatch.setattr(bw, "load_path", stop)
    with pytest.raises(Done):
        bw.main(["route.json", "event"])
    assert asked == []
    with pytest.raises(Done):
        bw.main(["route.json", "event", "--stop-with-parent"])
    assert asked == [True]


def test_the_server_asks_its_walker_to_stop_with_it(monkeypatch, tmp_path):
    args = []

    async def exec_(*a, **k):
        args.extend(a)
        return None

    monkeypatch.setattr(asyncio, "create_subprocess_exec", exec_)
    asyncio.run(event_walk._spawn(tmp_path / "walk.json"))
    assert "--stop-with-parent" in args and args.index("--stop-with-parent") > args.index(event_walk.PATH_NAME)


@pytest.mark.skipif(sys.platform == "win32", reason="NOT CHECKED on Windows: the real fork, the dead parent and the "
                                                    "SIGTERM path (stop_with_parent is off there: os.kill = TerminateProcess)")
def test_board_walk_stops_the_sigterm_way_when_the_parent_dies_for_real(tmp_path):
    import subprocess

    marker = tmp_path / "stopped.txt"
    child = ("import sys, time, importlib.util; spec = importlib.util.spec_from_file_location('bw', %r); "
             "bw = importlib.util.module_from_spec(spec); spec.loader.exec_module(bw); bw.stop_on_signals(); "
             "bw.stop_with_parent(0.05)\n"
             "try:\n    time.sleep(10)\nexcept KeyboardInterrupt:\n    open(%r, 'w').write('stopped')\n"
             % (str(BOARD_WALK), str(marker)))
    parent = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', %r]); import time; time.sleep(0.6)"
              % child)
    subprocess.run([sys.executable, "-c", parent], timeout=20)
    for _ in range(100):
        if marker.exists():
            break
        time.sleep(0.05)
    assert marker.read_text() == "stopped"


# ---- 9. the phones' words ---------------------------------------------------------------------------------------------

def test_a_stall_reads_as_the_e_stop_not_as_someone_in_the_way():
    run = event_walk.Run("beside_host", "ข้างคุณมิกิ")
    run.steps, run.done, run.state, run.reason = LEG, 1, "stopped", STALL
    view = run.view()
    assert view["kind"] == "stall" and view["still_th"] == event_walk.STALL_TH
    assert "มีคนหรือของขวางทาง" not in view["reason_th"] and event_walk.ESTOP_TH in view["still_th"]
    assert event_walk.STILL_TH.endswith(event_walk.ESTOP_TH)            # the E-stop's own words, once
    assert event_walk.kind_of("step 1 x: asked to go and not moving for 2.6 s (caught on something below the lidar?)") \
        == "stall"


def test_a_ceremony_walks_lost_face_points_at_the_ceremony_app():
    run = event_walk.Run("beside_globe", "ข้างลูกโลก")
    run.steps, run.done, run.state, run.reason = [{"do": "undock"}, dict(GLOBE)], 1, "stopped", "face_gone"
    assert "Emma Event" in run.view()["next_th"]
    run.ceremony = True
    next_th = run.view()["next_th"]
    assert "Emma Ceremony" in next_th and "เดินต่อ" not in next_th


def test_the_ceremony_card_never_says_press_the_step_again_for_card_one_or_the_walk_home():
    html = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    body = html[html.index("function stoppedNextTh(run)"):html.index("function renderRecovery(run, walk)")]
    assert "run.by === 'card1'" in body and "HOME_SPOTS[run.spot]" in body and "run.kind === 'face'" in body
    assert "ห้ามกดขั้นเปิดตัวซ้ำ" in body and "'กลับแท่น' อีกครั้ง" in body
    recovery = html[html.index("function renderRecovery(run, walk)"):]
    recovery = recovery[:recovery.index("\n  }\n")]
    assert "stoppedNextTh(run)" in recovery and "กดขั้นเดินในลำดับพิธีอีกครั้ง" not in recovery


def test_the_runbook_no_longer_says_a_quiet_page_stops_a_pressed_walk():
    doc = (ROOT / "docs" / "emma-event-host.md").read_text(encoding="utf-8")
    assert "หน้าคุมขาดการติดต่อเกิน 5 วินาที → หุ่นหยุดเอง เฉพาะการเดินที่ไม่มีใครกด" in doc
    assert "· หน้าคุมเงียบ 5 วิ ·" not in doc and "ปุ่มหยุดแดง/หน้าคุมเงียบ 5 วิ/" not in doc
