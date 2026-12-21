"""The morning card's walk-safety rows (app/event_readiness_walk.py, owner 26 Nov ~02:30 "อย่าให้พลาดดีกว่า").

The robot was off when these were written: the board is the recorded 25 Nov `getsensorvalues` reply played by a fake
SDK, the switches a fake urlopen, the Wi-Fi a written /proc/net/wireless. Every case: GO, NO-GO, and unknown -- and
unknown is never a GO.
"""
from __future__ import annotations

import asyncio
import copy
import threading
import time
import urllib.error

import pytest

from app import event_readiness, event_readiness_walk as walk, event_tour, event_walk, slamware_sdk
from app.config import settings

#: getsensorvalues on the robot, 25 Nov (scratch sonar_before_getsensorvalues.json), verbatim: nothing in front.
RECORDED = {"0": {"time": 5038488, "value": 5.199999809265137}, "1": {"time": 5038488, "value": 5.302324295043945},
            "2": {"time": 5038488, "value": 5.302324295043945}, "3": {"time": 5038488, "value": 5},
            "4": {"time": 5038488, "value": 5}, "5": {"time": 5038488, "value": 5.099999904632568},
            "6": {"time": 5038488, "value": 5.110000133514404}, "7": {"time": 5038488, "value": 3.4028234663852886e+38},
            "code": 1, "timestamp": 5038488}
#: robot.env's CEREMONY_LIGHTS (26 Nov): two switch boxes, three channels.
LIGHTS = ("card1:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;wave:on:192.168.79.61/0;"
          "lobby_on:on:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0")


def _reply(**values) -> dict:
    """The recorded reply with some sonars reading otherwise: _reply(s5=0.18)."""
    doc = copy.deepcopy(RECORDED)
    for key, value in values.items():
        doc[key[1:]]["value"] = value
    return doc


class FakeSdk:
    """app.slamware_sdk.SlamwareSdk as the board answers; records what it was asked."""
    reply: object = RECORDED
    made: list = []
    calls: list = []
    closed: list = []
    fail_connect: Exception | None = None
    fail_call: Exception | None = None
    gate: threading.Event | None = None

    def __init__(self, host, port, timeout=3.0):
        if FakeSdk.fail_connect is not None:
            raise FakeSdk.fail_connect
        FakeSdk.made.append((host, port, timeout))

    def call(self, command, args=None, timeout=None):
        FakeSdk.calls.append(command)
        if FakeSdk.gate is not None:
            FakeSdk.gate.wait(3.0)                       # a silent board (bounded: a mutation shows as slow, not a hang)
        if FakeSdk.fail_call is not None:
            raise FakeSdk.fail_call
        return copy.deepcopy(FakeSdk.reply)

    def close(self):
        FakeSdk.closed.append(True)


@pytest.fixture
def robot(monkeypatch, tmp_path):
    """The robot's server on the dock: a board to ask, no walk, CEREMONY_LIGHTS unset, no Wi-Fi table."""
    FakeSdk.reply, FakeSdk.made, FakeSdk.calls, FakeSdk.closed = RECORDED, [], [], []
    FakeSdk.fail_connect = FakeSdk.fail_call = FakeSdk.gate = None
    monkeypatch.setattr(slamware_sdk, "SlamwareSdk", FakeSdk)
    monkeypatch.setattr(settings, "robot_enabled", True)
    monkeypatch.setattr(settings, "robot_chassis_url", "http://192.168.11.1:1448")
    monkeypatch.setattr(settings, "ceremony_lights", "")
    monkeypatch.setattr(event_walk, "walking", lambda: False)
    monkeypatch.setattr(event_walk, "pose_busy", lambda: False)
    dock(monkeypatch)
    monkeypatch.setattr(walk, "WIRELESS", tmp_path / "no-wireless")
    # the rest of the card is other files' (tests/test_event_setup_buttons.py): only these rows here
    monkeypatch.setattr(event_readiness, "_files", lambda: [])
    monkeypatch.setattr(event_readiness, "_live", lambda: [])

    async def no_fit(fresh):
        return None

    monkeypatch.setattr(event_readiness, "_fit_row", no_fit)
    event_readiness.reset()
    yield
    if FakeSdk.gate is not None:
        FakeSdk.gate.set()
    event_readiness.reset()


def dock(monkeypatch, docking="on_dock", known=True):
    monkeypatch.setattr(event_walk, "health_view", lambda: {
        "known": known, "board": known, "battery": 90, "charging": True, "docking": docking, "q": 60, "lost": False})


def _check(fresh=True) -> tuple[dict, dict]:
    doc = asyncio.run(event_readiness.check(fresh=fresh))
    return doc, {r["th"]: r for r in doc["rows"]}


# ---- the front sonars -------------------------------------------------------------------------------------------------

def test_nothing_in_front_on_the_dock_is_go_read_with_one_sdk_call(robot):
    doc, rows = _check()
    row = rows[walk.SONAR_TH]
    assert row["ok"] is True and doc["go"] is True
    assert FakeSdk.made == [("192.168.11.1", 1445, walk.SDK_STEP_S)]            # the board's SDK port, its own host
    assert FakeSdk.calls == ["getsensorvalues"] and FakeSdk.closed == [True]   # one read-only command, then closed
    assert walk.SDK_STEP_S * 2 <= walk.WAIT_S + 0.01                           # the thread ends about when the wait does


@pytest.mark.parametrize("sid,height", [(0, "0.12"), (5, "0.52"), (6, "0.70")])
def test_a_front_sonar_covered_on_the_dock_is_no_go_naming_it(robot, sid, height):
    FakeSdk.reply = _reply(**{"s%d" % sid: 0.18})
    doc, rows = _check()
    row = rows[walk.SONAR_TH]
    assert row["ok"] is False and doc["go"] is False
    assert row["detail_th"].startswith("เซนเซอร์หน้าถูกบัง (เสื้อ?) — จัดชายเสื้อให้พ้นเซนเซอร์")
    assert "ตัวที่ %d (สูง %s ม.)" % (sid, height) in row["detail_th"] and "0.18 ม." in row["detail_th"]


def test_the_side_sonars_by_the_boxs_walls_are_not_judged(robot):
    FakeSdk.reply = _reply(s1=0.10, s2=0.12, s3=0.0, s4=0.0, s7=0.0)
    assert _check()[1][walk.SONAR_TH]["ok"] is True


def test_covered_off_the_dock_is_a_note_not_no_go(robot, monkeypatch):
    dock(monkeypatch, "not_on_dock")
    FakeSdk.reply = _reply(s5=0.18)
    doc, rows = _check()
    assert rows[walk.SONAR_TH]["ok"] is None and doc["go"] is True
    assert "0.18" in rows[walk.SONAR_TH]["detail_th"] and "แท่น" in rows[walk.SONAR_TH]["detail_th"]
    dock(monkeypatch, known=False)                                       # the board's REST unread: not "on the dock"
    assert _check()[1][walk.SONAR_TH]["ok"] is None


@pytest.mark.parametrize("value", [0.35, 0.42, 0.49])
def test_within_the_boards_hold_but_outside_the_body_is_a_note(robot, value):
    FakeSdk.reply = _reply(s0=value)
    doc, rows = _check()
    assert rows[walk.SONAR_TH]["ok"] is None and doc["go"] is True
    assert "%.2f" % value in rows[walk.SONAR_TH]["detail_th"]


def test_no_echo_and_zero(robot):
    FakeSdk.reply = _reply(s5=float("inf"), s6=3.4028234663852886e+38)
    assert _check()[1][walk.SONAR_TH]["ok"] is True                  # no echo = clear
    FakeSdk.reply = _reply(s5=0.0)
    assert _check()[1][walk.SONAR_TH]["ok"] is False                 # right on the sensor (no-echo here reads 5 m)


@pytest.mark.parametrize("reply", [
    {**RECORDED, "code": 0, "codestr": "unsupported_command"},       # refused
    {k: v for k, v in RECORDED.items() if k != "6"},                 # a front sonar missing
    _reply(s5="5.1"), _reply(s5=None), _reply(s5=True), _reply(s5=float("nan")), _reply(s5=-1.0),
    {**RECORDED, "5": 5.1},                                          # not the {"time", "value"} shape
    {"value": [{"id": 5, "value": 0.18}]},                           # a list (another firmware): not guessed at
    {},
], ids=["refused", "missing", "string", "none", "bool", "nan", "negative", "bare", "list", "empty"])
def test_an_answer_of_another_shape_is_a_note_never_go(robot, reply):
    FakeSdk.reply = reply
    doc, rows = _check()
    row = rows[walk.SONAR_TH]
    assert row["ok"] is None and row["detail_th"].startswith("อ่านเซนเซอร์ไม่ได้ (คำตอบของบอร์ดไม่ใช่แบบที่รู้จัก")
    assert "ชายเสื้อ" in row["detail_th"]


def test_a_board_that_cannot_be_reached_is_a_note(robot):
    FakeSdk.fail_connect = ConnectionRefusedError()
    row = _check()[1][walk.SONAR_TH]
    assert row["ok"] is None and "ต่อบอร์ดไม่ได้ (ConnectionRefusedError)" in row["detail_th"]
    FakeSdk.fail_connect = None
    FakeSdk.fail_call = slamware_sdk.SdkError("no answer")
    row = _check()[1][walk.SONAR_TH]
    assert row["ok"] is None and "บอร์ดไม่ตอบ (SdkError)" in row["detail_th"] and FakeSdk.closed == [True]


def test_a_silent_board_costs_the_page_the_cap_not_its_timeouts(robot, monkeypatch):
    monkeypatch.setattr(walk, "WAIT_S", 0.2)
    FakeSdk.gate = threading.Event()
    began = time.monotonic()
    try:
        doc = asyncio.run(_check_and_release(FakeSdk.gate))
    finally:
        FakeSdk.gate.set()
    rows = {r["th"]: r for r in doc["rows"]}
    assert time.monotonic() - began < 1.5
    assert rows[walk.SONAR_TH]["ok"] is None and "ไม่ตอบภายใน 0.2 วิ" in rows[walk.SONAR_TH]["detail_th"]


async def _check_and_release(gate: threading.Event) -> dict:
    doc = await event_readiness.check(fresh=True)
    gate.set()                                           # let the thread end before asyncio.run waits for it
    return doc


@pytest.mark.parametrize("busy", ["walking", "pose_busy"])
def test_not_read_while_a_walk_or_a_pose_search_holds_the_board(robot, monkeypatch, busy):
    monkeypatch.setattr(event_walk, busy, lambda: True)
    row = _check()[1][walk.SONAR_TH]
    assert row["ok"] is None and "ไม่ได้เดิน" in row["detail_th"] and FakeSdk.made == []


def test_no_board_here_no_row(robot, monkeypatch):
    monkeypatch.setattr(settings, "robot_chassis_url", "")
    doc, rows = _check()
    assert walk.SONAR_TH not in rows and FakeSdk.made == []
    monkeypatch.setattr(settings, "robot_chassis_url", "http://192.168.11.1:1448")
    monkeypatch.setattr(settings, "robot_enabled", False)
    assert walk.SONAR_TH not in _check()[1] and FakeSdk.made == []


def test_kept_cache_s_like_the_file_checks_and_read_again_on_check_again(robot, monkeypatch):
    _check(fresh=False)
    _check(fresh=False)
    assert FakeSdk.calls == ["getsensorvalues"]                          # the page's 30 s poll does not re-ask
    FakeSdk.reply = _reply(s5=0.18)
    assert _check(fresh=False)[1][walk.SONAR_TH]["ok"] is True          # still the kept answer
    assert _check(fresh=True)[1][walk.SONAR_TH]["ok"] is False          # "ตรวจอีกครั้ง" reads now
    monkeypatch.setattr(event_readiness, "CACHE_S", 0.0)
    _check(fresh=False)
    assert len(FakeSdk.calls) == 3


def test_a_check_that_crashes_is_still_a_row(robot, monkeypatch):
    async def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(walk, "_sonar_row", boom)
    monkeypatch.setattr(walk, "_lights_row", boom)
    doc, rows = _check()
    assert rows[walk.SONAR_TH]["ok"] is None and "ตรวจไม่ได้" in rows[walk.SONAR_TH]["detail_th"]
    assert rows[walk.LIGHTS_TH]["ok"] is False and doc["go"] is False   # a lights check that cannot run is not a GO


# ---- the ceremony's lights ---------------------------------------------------------------------------------------------

class _Answer:
    def __init__(self, body=b'{"id":0,"output":true}'):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


def _switches(monkeypatch, silent=()):
    asked = []

    def urlopen(url, timeout=None):
        asked.append(url)
        if any("//%s/" % ip in url for ip in silent):
            raise urllib.error.URLError("timed out")
        return _Answer()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return asked


def test_no_ceremony_lights_no_row(robot):
    assert walk.LIGHTS_TH not in _check()[1]


def test_every_switch_answering_is_go_and_nothing_is_set(robot, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", LIGHTS)
    asked = _switches(monkeypatch)
    doc, rows = _check()
    assert rows[walk.LIGHTS_TH]["ok"] is True and "2/2" in rows[walk.LIGHTS_TH]["detail_th"] and doc["go"] is True
    assert sorted(asked) == ["http://192.168.79.61/rpc/Switch.GetStatus?id=0", "http://192.168.79.62/rpc/Switch.GetStatus?id=0"]
    assert not any("Switch.Set" in u for u in asked)


def test_a_switch_that_does_not_answer_is_no_go_with_its_address(robot, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", LIGHTS)
    _switches(monkeypatch, silent=("192.168.79.62",))
    doc, rows = _check()
    row = rows[walk.LIGHTS_TH]
    assert row["ok"] is False and doc["go"] is False
    assert "ไม่ตอบ 1/2 ตัว: 192.168.79.62 (timed out)" in row["detail_th"] and "192.168.79.61" not in row["detail_th"]


def test_an_answer_that_is_not_a_shelly_switch_is_no_go(robot, monkeypatch):
    """Review 26 Nov round 6: HTTP 200 alone read "answers" -- another device at the switch's address (a router's page,
    a captive portal) was a GO, and the lights would not have gone off at card 1."""
    monkeypatch.setattr(settings, "ceremony_lights", LIGHTS)

    def urlopen(url, timeout=None):
        if "//192.168.79.62/" in url:
            return _Answer(b"<html>Router login</html>")
        return _Answer()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    doc, rows = _check()
    row = rows[walk.LIGHTS_TH]
    assert row["ok"] is False and doc["go"] is False
    assert "ไม่ตอบ 1/2 ตัว: 192.168.79.62 (not a Shelly switch)" in row["detail_th"], row["detail_th"]


def test_a_slow_switch_is_no_go_and_check_again_waits_on_it_not_beside_it(robot, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", LIGHTS)
    monkeypatch.setattr(walk, "WAIT_S", 0.2)
    gate, asked = threading.Event(), []

    def probe(ip):
        asked.append(ip)
        if ip == "192.168.79.62" and asked.count(ip) == 1:
            gate.wait(3.0)                               # the first contact after a start (25 Nov 23:42: 2.4 s)
        return {"ip": ip, "ok": True, "ms": 1}

    monkeypatch.setattr(event_tour, "_probe", probe)

    async def three():
        first = await event_readiness.check(fresh=True)
        asyncio.get_running_loop().call_later(0.05, gate.set)     # it answers while "ตรวจอีกครั้ง" waits
        second = await event_readiness.check(fresh=True)
        seen.extend(asked)
        return first, second, await event_readiness.check(fresh=True)

    seen: list = []
    try:
        first, second, third = asyncio.run(three())
    finally:
        gate.set()
    row = {r["th"]: r for r in first["rows"]}[walk.LIGHTS_TH]
    assert row["ok"] is False and "192.168.79.62 (ไม่ตอบภายใน 0.2 วิ)" in row["detail_th"] and first["go"] is False
    assert {r["th"]: r for r in second["rows"]}[walk.LIGHTS_TH]["ok"] is True and second["go"] is True
    assert seen.count("192.168.79.62") == 1 and seen.count("192.168.79.61") == 2     # waited on, not asked beside
    assert third["go"] is True and asked.count("192.168.79.62") == 2                 # answered = asked again next time


# ---- the Wi-Fi --------------------------------------------------------------------------------------------------------

HEAD = ("Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
        " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n")


def _wireless(robot_tmp, monkeypatch, *lines):
    path = robot_tmp / "wireless"
    path.write_text(HEAD + "".join(line + "\n" for line in lines), encoding="ascii")
    monkeypatch.setattr(walk, "WIRELESS", path)


@pytest.mark.parametrize("lines,ok,said", [
    (["  wlan0: 0000   54.  -56.  -256        0      0      0      0      0        0"], True, "-56 dBm (wlan0)"),
    (["  wlan0: 0000   30.  -75.  -256        0      0      0      0      0        0"], None, "อ่อน -75 dBm"),
    (["  wlan0: 0000   54.  200.  -256        0      0      0      0      0        0"], True, "-56 dBm"),   # unsigned
    (["   p2p0: 0000    0.  -90.  -256        0      0      0      0      0        0",
      "  wlan0: 0000   54.  -60.  -256        0      0      0      0      0        0"], True, "-60 dBm (wlan0)"),
])
def test_wifi_strength(robot, monkeypatch, tmp_path, lines, ok, said):
    _wireless(tmp_path, monkeypatch, *lines)
    doc, rows = _check()
    assert rows[walk.WIFI_TH]["ok"] is ok and said in rows[walk.WIFI_TH]["detail_th"] and doc["go"] is True


@pytest.mark.parametrize("lines", [[], ["  wlan0: 0000    0.    0.     0        0      0      0      0      0        0"],
                                   ["garbage"]])
def test_no_wifi_reading_no_row(robot, monkeypatch, tmp_path, lines):
    _wireless(tmp_path, monkeypatch, *lines)
    assert walk.WIFI_TH not in _check()[1]


def test_unreadable_wifi_table_no_row(robot):
    assert walk.WIFI_TH not in _check()[1]                               # the fixture's table does not exist
