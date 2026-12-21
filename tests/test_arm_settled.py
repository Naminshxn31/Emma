"""The costume on the arm (owner 25 Nov 2026 ~23:00: "ตอนนี้มันใส่เสื้อ อาจทำให้คิดว่าไม่กลับแต่ความจริงก็ไม่ต่างจากท่าพัก
ไปแก้หน่อยได้ไหม"). On the robot that night the app's "done" came late: pageant_end 22:49:28 -> done 22:49:47 (19 s);
rest started 22:49:51 -> done 22:53:01 (3 min) = card 1's leg to Khun Miki refused "not_done"; a speech gesture done
22:53:10 -> the app's own rest "busy" until 22:53:26 = card 3 refused "busy". ARM_SETTLED_AFTER_S: a move sent down
that long ago is taken as down -- never a handshake held out, never a pageant not asked down; 0 = as before."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from app import event_pageant, event_walk, robot_body
from app.config import settings
from tests.test_ceremony_opening import _run as _opening_run
from tests.test_ceremony_opening import stage  # noqa: F401 -- the ceremony's card 1 with a fake app, used by name


def _row(monkeypatch, action, state, ago):
    monkeypatch.setattr(robot_body, "STATE", {"last_action": action, "state": state, "reason": None,
                                              "at": time.time() - ago})


def _pageant(monkeypatch, *, up=False, asked_down_ago=None):
    now = time.time()
    st = dict(event_pageant.STATE)
    st.update(on=up, since=now - 30.0 if up else 0.0, ended_at=0.0,
              end_asked_at=(now - asked_down_ago) if asked_down_ago is not None else 0.0)
    monkeypatch.setattr(event_pageant, "STATE", st)


def test_off_by_default_nothing_is_assumed(monkeypatch):
    monkeypatch.setattr(settings, "arm_settled_after_s", 0.0)
    _pageant(monkeypatch)
    _row(monkeypatch, "rest", "started", 600.0)
    assert event_walk._arm_settled() is False


def test_a_rest_started_long_enough_ago_is_down_a_fresh_one_is_not(monkeypatch):
    monkeypatch.setattr(settings, "arm_settled_after_s", 6.0)
    _pageant(monkeypatch)
    _row(monkeypatch, "rest", "started", 7.0)
    assert event_walk._arm_settled() is True
    _row(monkeypatch, "rest", "started", 2.0)
    assert event_walk._arm_settled() is False


def test_a_move_done_long_enough_ago_is_down(monkeypatch):
    # 22:53: a speech gesture done, the app's own rest after it still "busy"
    monkeypatch.setattr(settings, "arm_settled_after_s", 6.0)
    _pageant(monkeypatch)
    _row(monkeypatch, "raise_left_arm", "done", 10.0)
    assert event_walk._arm_settled() is True


def test_never_a_handshake_held_out_or_a_gesture_still_going(monkeypatch):
    monkeypatch.setattr(settings, "arm_settled_after_s", 6.0)
    _pageant(monkeypatch)
    for action in ("handshake", "raise_right_arm", "pageant"):
        _row(monkeypatch, action, "started", 60.0)
        assert event_walk._arm_settled() is False, action


def test_never_a_pageant_not_asked_down(monkeypatch):
    monkeypatch.setattr(settings, "arm_settled_after_s", 6.0)
    _pageant(monkeypatch, up=True)
    _row(monkeypatch, "rest", "done", 60.0)
    assert event_walk._arm_settled() is False


def test_a_pageant_asked_down_that_long_ago_is_over(monkeypatch):
    rows = []
    monkeypatch.setattr(event_pageant.turnlog, "record", lambda event, **kw: rows.append((event, kw)))
    monkeypatch.setattr(settings, "arm_settled_after_s", 6.0)
    _pageant(monkeypatch, up=True, asked_down_ago=7.0)
    assert event_pageant.active() is False
    assert rows and rows[0][1]["phase"] == "assumed_down"
    _pageant(monkeypatch, up=True, asked_down_ago=2.0)
    assert event_pageant.active() is True
    monkeypatch.setattr(settings, "arm_settled_after_s", 0.0)
    _pageant(monkeypatch, up=True, asked_down_ago=60.0)
    assert event_pageant.active() is True          # off: the app's word only, as before


def test_the_walk_takes_a_busy_app_with_a_settled_arm_as_rested(monkeypatch):
    # card 3 at 22:53:20-26: "busy" six times while the arm was down
    monkeypatch.setattr(settings, "event_walk_arm_rest", True)
    monkeypatch.setattr(settings, "arm_settled_after_s", 6.0)
    monkeypatch.setattr(event_walk, "REST_COOLDOWN_EVERY_S", 0.01)
    _pageant(monkeypatch)
    _row(monkeypatch, "raise_left_arm", "done", 10.0)
    from app import robot_face_link

    async def ask(face, kind, payload, timeout):
        return {"accepted": False, "reason": "busy"}

    async def no_pageant(why, wait=False):
        return True

    monkeypatch.setattr(robot_face_link, "request", ask)
    monkeypatch.setattr(event_pageant, "end", no_pageant)
    monkeypatch.setattr(event_walk, "_call_face", lambda: object())
    monkeypatch.setitem(event_walk.STATE, "run", None)
    assert asyncio.run(event_walk._arm_rested()) is True
    monkeypatch.setattr(settings, "arm_settled_after_s", 0.0)
    assert asyncio.run(event_walk._arm_rested()) is False    # off: refused as before


def _busy_walk(monkeypatch, row, settled):
    monkeypatch.setattr(settings, "event_walk_arm_rest", True)
    monkeypatch.setattr(settings, "arm_settled_after_s", settled)
    monkeypatch.setattr(event_walk, "REST_COOLDOWN_EVERY_S", 0.01)
    monkeypatch.setattr(event_walk, "REST_BUSY_S", 0.05)
    _pageant(monkeypatch)
    _row(monkeypatch, *row)
    from app import robot_face_link

    asks = []

    async def ask(face, kind, payload, timeout):
        asks.append(payload)
        return {"accepted": False, "reason": "busy"}

    async def no_pageant(why, wait=False):
        return True

    monkeypatch.setattr(robot_face_link, "request", ask)
    monkeypatch.setattr(event_pageant, "end", no_pageant)
    monkeypatch.setattr(event_walk, "_call_face", lambda: object())
    monkeypatch.setitem(event_walk.STATE, "run", None)
    return asyncio.run(event_walk._arm_rested()), asks


def test_busy_with_an_old_rest_started_is_rested_the_clause_this_is_for(monkeypatch):
    # an earlier walk's rest stuck without its "done" (22:49:51 -> 22:53:01), the app busy meanwhile
    ok, asks = _busy_walk(monkeypatch, ("rest", "started", 30.0), 6.0)
    assert ok is True and len(asks) >= 1
    ok, asks = _busy_walk(monkeypatch, ("rest", "started", 30.0), 0.0)
    assert ok is False and len(asks) == 1                   # off: asked once, refused, as before


def test_a_hand_held_out_is_asked_once_and_refused(monkeypatch):
    ok, asks = _busy_walk(monkeypatch, ("handshake", "started", 30.0), 6.0)
    assert ok is False and len(asks) == 1


def test_the_walk_takes_a_rest_started_long_ago_as_done(monkeypatch):
    # card 1 at 22:49:51: rest accepted and started, "done" only at 22:53:01
    monkeypatch.setattr(settings, "event_walk_arm_rest", True)
    monkeypatch.setattr(settings, "arm_settled_after_s", 0.3)
    _pageant(monkeypatch)
    _row(monkeypatch, "pageant", "done", 30.0)
    from app import robot_face_link

    async def ask(face, kind, payload, timeout):
        robot_body.STATE.update(last_action="rest", state="started", at=time.time())
        return {"accepted": True}

    async def no_pageant(why, wait=False):
        return True

    monkeypatch.setattr(robot_face_link, "request", ask)
    monkeypatch.setattr(event_pageant, "end", no_pageant)
    monkeypatch.setattr(event_walk, "_call_face", lambda: object())
    monkeypatch.setitem(event_walk.STATE, "run", None)
    t0 = time.monotonic()
    assert asyncio.run(event_walk._arm_rested()) is True
    assert time.monotonic() - t0 < 3.0


def test_the_robot_takes_six_seconds_and_the_tests_none():
    env = (Path(__file__).resolve().parents[1] / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    assert "\nARM_SETTLED_AFTER_S=6\n" in env.replace("\r\n", "\n")
    assert settings.arm_settled_after_s == 0.0


# ---- 26 Nov: the counter leg after the wave -- the pageant's own "done" is the arm's rest ----------------------------
# The log of 25-26 Nov: line_done -> wheels on card 1's leg up to Khun Miki took 12-13 s in all 8 runs: the app's
# lowering and group 99 (5-6 s; its "done" comes after group 99's #AGF), then the walk's own rest -- ~6 "cooldown"
# answers (the app's 3 s after that done) and group 99 again (1.5-2 s). With the costume (22:48) the walk's
# end(wait=True) also kept asking until the app's late "done" (19 s): the settled window restarted at every ask.

def _waved(monkeypatch, state, *, seq=7, ago=1.0, asked_down_ago=None, settled=0.0):
    """This press's pageant run (`seq`, its start 30 s ago) and the app's latest row for the arm: that run's
    `state` (`ago` s ago for a done). Returns the run's `since` -- what the tour passes as `rested_at`."""
    monkeypatch.setattr(settings, "event_walk_arm_rest", True)
    monkeypatch.setattr(settings, "arm_settled_after_s", settled)
    now = time.time()
    began = now - max(30.0, ago + 10.0)                                 # its start always before its end
    st = dict(event_pageant.STATE)
    st.update(on=state == "started", seq=seq, since=began, accepted_at=began, asked_at=began,
              started_at=began + 1.0, ended_at=(now - ago) if state in ("done", "failed", "stopped") else 0.0,
              end_asked_at=(now - asked_down_ago) if asked_down_ago is not None else 0.0)
    monkeypatch.setattr(event_pageant, "STATE", st)
    _row(monkeypatch, "pageant", state, ago if state != "started" else now - began - 1.0)
    return st["since"]


def test_the_pageants_own_done_is_the_rest_and_only_that(monkeypatch):
    since = _waved(monkeypatch, "done", asked_down_ago=6.0)
    assert event_walk._rest_holds(since, "pageant") is True
    assert event_walk._rest_holds(since) is False                       # only the tour's walk after its wave says so
    assert event_walk._rest_holds(since, "handshake") is False
    assert event_walk._rest_holds(None, "pageant") is False
    assert event_walk._rest_holds(since - 5.0, "pageant") is False      # another run of it (a press before)
    robot_body.STATE.update(last_action="speech_beat", state="done", at=time.time())
    assert event_walk._rest_holds(since, "pageant") is False            # the arm moved since
    since = _waved(monkeypatch, "done", ago=event_walk.REST_HOLDS_S + 5)
    assert event_walk._rest_holds(since, "pageant") is False            # too long ago
    for state in ("failed", "stopped"):
        since = _waved(monkeypatch, state)                              # frozen where it was: not a rest
        assert event_walk._rest_holds(since, "pageant") is False, state
    since = _waved(monkeypatch, "done")
    monkeypatch.setattr(settings, "event_walk_arm_rest", False)
    assert event_walk._rest_holds(since, "pageant") is False


def test_a_pageant_only_started_still_rests(monkeypatch):
    since = _waved(monkeypatch, "started")                              # never asked down
    assert event_walk._rest_holds(since, "pageant") is False
    since = _waved(monkeypatch, "started", asked_down_ago=60.0)         # asked down, no done: off = the app's word
    assert event_walk._rest_holds(since, "pageant") is False
    since = _waved(monkeypatch, "started", asked_down_ago=2.0)
    event_pageant.STATE["on"] = False      # the server stopped believing it (its cap, a status lost): not a lowering
    assert event_walk._rest_holds(since, "pageant") is False
    since = _waved(monkeypatch, "started", asked_down_ago=2.0, settled=6.0)   # asked down, not that long ago
    assert event_walk._rest_holds(since, "pageant") is False
    since = _waved(monkeypatch, "started", asked_down_ago=7.0, settled=6.0)   # the costume: sent down 7 s ago
    assert event_walk._rest_holds(since, "pageant") is True


def test_only_the_first_leg_after_the_wave_names_the_pageant(monkeypatch):
    from app import event_tour

    plan = [{"kind": "walk", "spot": "beside_host"}, {"kind": "handshake", "spot": "beside_host"},
            {"kind": "walk", "spot": "guest_1"}]
    monkeypatch.setitem(event_tour.STATE, "plan", plan)
    since = _waved(monkeypatch, "done", seq=7)
    assert event_tour._waved_rest(7, 0) == (since, "pageant")
    assert event_tour._waved_rest(7, 2) == (None, "rest")               # after a hand: the hand's (or a rest)
    assert event_tour._waved_rest(8, 0) == (None, "rest")               # another press's pageant


def _app_answers_the_pageant(monkeypatch, box, *, done):
    """The pageant's link as the app answers it: its "started" row as its frames go, an end taken (est_ms: lowering)
    and -- `done` -- its "done" 0.1 s later (after the lowering and group 99's #AGF: BodyController.pageantLower ->
    restReturn -> finish), every end after it answered est_ms null. Not `done`: the costume's "done" never comes.
    The guests' name look (3 s a hand, nobody named here) is cut short: the arm's rest is what these tests are about."""
    from app import event_tour
    from app import robot_face_link as link

    monkeypatch.setattr(event_tour, "NAME_LOOK_S", 0.1)
    over = {"done": False, "lowering": False}

    def row(state):
        robot_body.STATE.update(last_action="pageant", state=state, reason=None, at=time.time())
        event_pageant._on_status(None, {"action": "pageant", "state": state})

    async def request(session, kind, payload, timeout):
        action = payload["action"]
        box["log"].append(("pageant", action))
        if action == "pageant":
            row("started")
            return {"accepted": True, "reason": None, "est_ms": 20000}
        if over["done"]:
            return {"accepted": True, "reason": None, "est_ms": None}
        if done and not over["lowering"]:
            over["lowering"] = True

            async def lowered():
                await asyncio.sleep(0.1)
                over["done"] = True
                row("done")
            asyncio.get_running_loop().create_task(lowered())
        return {"accepted": True, "reason": None, "est_ms": 3000}

    monkeypatch.setattr(link, "request", request)


def _counter_leg(box):
    """The rest asked right before the counter leg (the second walk: the first is the walk out of the box)."""
    log = box["log"]
    second = [k for k, e in enumerate(log) if e[0] == "walk"][1]
    return log[second - 1] == ("rest",)


@pytest.mark.timeout(90)                                 # a whole card 1 (its own _run waits 20 s for its end)
def test_the_counter_leg_after_the_pageants_done_asks_no_second_rest(stage, monkeypatch):
    from app import event_tour

    box = stage
    _app_answers_the_pageant(monkeypatch, box, done=True)
    _opening_run(box)
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    assert ("pageant", "pageant") in box["log"] and ("pageant", "pageant_end") in box["log"]
    assert not _counter_leg(box), box["log"]
    assert box["log"].count(("rest",)) == 1, box["log"]                # the countdown's: one group 99 fewer


@pytest.mark.timeout(90)
def test_the_counter_leg_after_a_pageant_only_started_rests_the_arm(stage, monkeypatch):
    from app import event_tour

    box = stage
    monkeypatch.setattr(event_tour, "DEBUT_DONE_WAIT_S", 0.3)
    _app_answers_the_pageant(monkeypatch, box, done=False)
    _opening_run(box)
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    assert _counter_leg(box), box["log"]


@pytest.mark.timeout(90)
def test_the_costume_counter_leg_goes_at_the_settled_time(stage, monkeypatch):
    """ARM_SETTLED_AFTER_S on and the app's "done" late (never, here): the card waits for the hand ~the settled time
    after her line's end -- not the debut's 60 s for a "started" row, not the walk's rest on top."""
    from app import event_tour

    box = stage
    monkeypatch.setattr(settings, "arm_settled_after_s", 0.3)
    _app_answers_the_pageant(monkeypatch, box, done=False)
    _opening_run(box)
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    assert not _counter_leg(box), box["log"]
    assert box["log"].count(("rest",)) == 1, box["log"]


def _ends_against_a_late_done(monkeypatch, *, settled, asked_down_ago=None, end_wait=4.0):
    """event_pageant.end("walk", wait=True) against an app that answers every end "lowering" (est_ms) and never
    says done -- the costume. (result, seconds taken, asks)."""
    from app import robot_face_link as link

    monkeypatch.setattr(settings, "arm_settled_after_s", settled)
    monkeypatch.setattr(event_pageant, "END_ASK_EVERY_S", 0.02)
    monkeypatch.setattr(event_pageant, "END_WAIT_S", end_wait)
    asks = []

    async def request(session, kind, payload, timeout):
        asks.append(payload["action"])
        return {"accepted": True, "est_ms": 3000}

    monkeypatch.setattr(link, "request", request)
    monkeypatch.setattr(event_pageant, "_session", lambda: object())
    monkeypatch.setattr(event_pageant.turnlog, "record", lambda event, **kw: None)
    now = time.time()
    st = dict(event_pageant.STATE)
    st.update(on=True, seq=1, since=now - 20.0, accepted_at=now - 20.0, ended_at=0.0, asking=False,
              end_asked_at=(now - asked_down_ago) if asked_down_ago is not None else 0.0)
    monkeypatch.setattr(event_pageant, "STATE", st)
    t0 = time.monotonic()
    out = asyncio.run(event_pageant.end("walk", wait=True))
    return out, time.monotonic() - t0, asks


def test_end_wait_lets_go_at_the_settled_time_not_the_apps_late_done(monkeypatch):
    ok, took, asks = _ends_against_a_late_done(monkeypatch, settled=0.3)
    assert ok is True and 0.25 <= took < 1.5, (ok, took, len(asks))  # ~settled, not END_WAIT_S (4 here, 22 live)
    assert not event_pageant.active()
    # asked down already (her line's end, 1 s ago): one ask, then on -- the re-asks never move the time it went down
    ok, took, asks = _ends_against_a_late_done(monkeypatch, settled=0.3, asked_down_ago=1.0)
    assert ok is True and asks == ["pageant_end"] and took < 0.5
    # off: the app's word only, as before -- END_WAIT_S of asking, and not down
    ok, took, asks = _ends_against_a_late_done(monkeypatch, settled=0.0, end_wait=0.4)
    assert ok is False and took >= 0.35 and len(asks) > 3


def test_the_walks_rest_takes_a_pageant_sent_down_long_enough_ago_as_down(monkeypatch):
    """After end(wait=True) let go at the settled time the app still answers the rest "busy" (its group 99 under the
    costume): a pageant row asked down that long ago is a lowering one -- refused at once before (26 Nov)."""
    monkeypatch.setattr(event_walk, "REST_COOLDOWN_EVERY_S", 0.01)
    monkeypatch.setattr(event_walk, "REST_BUSY_S", 0.05)
    from app import robot_face_link

    asks = []

    async def ask(face, kind, payload, timeout):
        asks.append(payload)
        return {"accepted": False, "reason": "busy"}

    async def no_pageant(why, wait=False):
        return True

    monkeypatch.setattr(robot_face_link, "request", ask)
    monkeypatch.setattr(event_pageant, "end", no_pageant)
    monkeypatch.setattr(event_walk, "_call_face", lambda: object())
    monkeypatch.setitem(event_walk.STATE, "run", None)
    _waved(monkeypatch, "started", asked_down_ago=7.0, settled=6.0)
    assert asyncio.run(event_walk._arm_rested()) is True
    asks.clear()
    _waved(monkeypatch, "started", settled=6.0)                         # never asked down: a hand still up
    assert asyncio.run(event_walk._arm_rested()) is False and len(asks) == 1


def test_the_walks_rest_outwaits_the_apps_own_fallback():
    """22:49:51 rest started -> 22:50:06 done (the app's REST_AGF_TIMEOUT_MS fallback, 15 s): ARM_REST_WAIT_S 12 ran
    out at 22:50:03 and the walk was refused "not_done"."""
    import re

    java = (Path(__file__).resolve().parents[1] / "apps" / "emma-robot-android" / "app" / "src" / "main" / "java" / "com"
            / "emma" / "robot" / "control" / "BodyGestures.java").read_text(encoding="utf-8")
    fallback_s = int(re.search(r"REST_AGF_TIMEOUT_MS = (\d+);", java).group(1)) / 1000.0
    assert event_walk.ARM_REST_WAIT_S >= 16.0 and event_walk.ARM_REST_WAIT_S > fallback_s
