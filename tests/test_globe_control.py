"""The globe's staff page (owner 27 Nov: "อยากให้ทำลิ้งสำหรับคุมลูกโลกแยกหน่อย เพราะจะให้คนอื่นสามารถกดได้ กดเปลี่ยนคลิปลูกโลก
กรณีหุ่นปิดหรือไม่ได้เชื่อม"). app/room_agent.py `/globe/control` on the globe laptop itself: its own staff key -> an HttpOnly
SameSite=Strict cookie; presses need the cookie, same-origin and JSON; only the globe's actions, through the same
`run_action` the robot's /do runs; the robot's card 4 still reads the truth from `globe_status`."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import room_agent as ra

KEY = "staff-key-for-the-tests-0123456789"
TOKEN = "robot-token-for-the-tests"
SAME = {"origin": "http://testserver", "sec-fetch-site": "same-origin"}
GLOBE_ALL = ("globe_ready", "globe_black", "globe_play", "globe_stop", "globe_close", "globe_status", "globe_loop")


@pytest.fixture
def staff(monkeypatch, tmp_path):
    clip = tmp_path / "globe_launch_music_v2.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    loops = tmp_path / "loops"
    loops.mkdir()
    for name in ("emma_tour", "mission_embassy_world", "1119"):
        (loops / (name + ".mp4")).write_bytes(b"loop")
    monkeypatch.setattr(ra, "GLOBE_CLIP", str(clip))
    monkeypatch.setattr(ra, "GLOBE_LOOPS", str(loops))
    monkeypatch.setattr(ra, "GLOBE_PROFILE", tmp_path / "globe-screen")
    monkeypatch.setattr(ra, "CONTROL_KEY", KEY)
    monkeypatch.setattr(ra, "ROOM_TOKEN", TOKEN)
    monkeypatch.setattr(ra, "ALLOW", set(GLOBE_ALL))
    monkeypatch.setattr(ra, "LOG_DIR", tmp_path / "room-agent")
    monkeypatch.setattr(ra, "_KEY_FAILS", {})
    monkeypatch.setattr(ra, "_STAFF", {"busy": False})
    monkeypatch.setattr(ra, "STAFF_LOAD_POLL_S", 0.01)
    # nothing on this desktop is touched: no window put on top, no browser found to start, no display woken
    monkeypatch.setattr(ra, "_bring_to_front", lambda *a, **k: None)
    monkeypatch.setattr(ra, "_emma_browser", lambda: None)
    monkeypatch.setattr(ra, "_emma_windows", lambda close, profile=None: 0)
    monkeypatch.setattr(ra, "_keep_display_on", lambda on: None)
    monkeypatch.setattr(ra, "monitor", lambda state: {"ok": True})
    ra.GLOBE.update(seq=0, cmd="idle", arg="", report=None, report_at=0.0, polled_at=0.0, launch_at=0.0, by=None)
    yield ra
    ra.GLOBE.update(seq=0, cmd="idle", arg="", report=None, report_at=0.0, polled_at=0.0, launch_at=0.0, by=None)


def _signed_in() -> TestClient:
    client = TestClient(ra.create_app())
    assert client.get(ra.CONTROL_PATH + "?key=" + KEY).status_code == 200
    return client


def _press(client, op, name=None, headers=SAME):
    body = {"op": op} if name is None else {"op": op, "name": name}
    return client.post(ra.CONTROL_PATH + "/do", json=body, headers=headers)


def _log(tmp_path):
    files = sorted((tmp_path / "room-agent").glob("*.jsonl"))
    return [json.loads(line) for f in files for line in f.read_text(encoding="utf-8").splitlines()]


def _recorders(monkeypatch):
    """Every globe capability's run replaced by a recorder (what was called, with what) -- the catalogue entries
    themselves, the one place both /do and the staff page reach."""
    calls = []

    def fake(name):
        def run(**kwargs):
            calls.append((name, kwargs))
            if name == "globe_ready":
                ra.GLOBE.update(seq=ra.GLOBE["seq"] + 1, report="loaded", report_at=time.monotonic(),
                                polled_at=time.monotonic())
            return {"ok": True, "page": "loaded"}
        return run

    for name in GLOBE_ALL:
        monkeypatch.setitem(ra.CAPABILITIES, name, dataclasses.replace(ra.CAPABILITIES[name], run=fake(name)))
    return calls


# ---- off without a key ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["", "short-key"])
def test_no_key_and_the_page_does_not_exist(staff, monkeypatch, key):
    monkeypatch.setattr(ra, "CONTROL_KEY", key)
    client = TestClient(ra.create_app())
    for path in (ra.CONTROL_PATH, ra.CONTROL_PATH + "?key=" + key, ra.CONTROL_PATH + "?key=" + KEY,
                 ra.CONTROL_PATH + "/state"):
        r = client.get(path)
        assert r.status_code == 404 and r.json() == {"detail": "Not Found"}, path
        assert "set-cookie" not in r.headers
    seq = ra.GLOBE["seq"]
    assert _press(client, "stop").status_code == 404
    assert ra.GLOBE["seq"] == seq


# ---- key -> cookie -> page -----------------------------------------------------------------------------------------

def test_the_key_once_sets_a_strict_cookie_then_the_page_opens_without_it(staff):
    client = TestClient(ra.create_app())
    r = client.get(ra.CONTROL_PATH + "?key=" + KEY)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    low = cookie.lower()
    assert "httponly" in low and "samesite=strict" in low and "path=/globe/control" in low, cookie
    assert KEY not in cookie and KEY not in r.text                        # a derived value; the key leaves the address
    assert "location.replace('/globe/control')" in r.text and "?key" not in r.text
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    page = client.get(ra.CONTROL_PATH)
    assert page.status_code == 200 and "หน้าคุมทีมงาน" in page.text and KEY not in page.text
    assert page.headers["x-frame-options"] == "DENY"
    st = client.get(ra.CONTROL_PATH + "/state").json()
    assert st["ok"] and st["page"] == "not_open" and st["clip"] is True
    assert st["clip_name"] == "globe_launch_music_v2.mp4"
    assert {"id": "emma_tour", "label": "ทัวร์ Emma"} in st["loops"] and {"id": "1119", "label": "1119"} in st["loops"]
    # another phone with no cookie: how to sign in, no key in it
    other = TestClient(ra.create_app())
    for path in (ra.CONTROL_PATH, ra.CONTROL_PATH + "/state"):
        r = other.get(path)
        assert r.status_code == 403 and KEY not in r.text, path
    assert "เปิดหน้าคุมลูกโลก.html" in other.get(ra.CONTROL_PATH).text
    assert [line["action"] for line in _log(staff.LOG_DIR.parent)] == ["staff:(sign in)"]


def test_a_cookie_of_an_old_key_or_the_key_itself_is_not_a_sign_in(staff, monkeypatch):
    client = _signed_in()
    monkeypatch.setattr(ra, "CONTROL_KEY", KEY + "-new")                  # the key changed in .env: every phone out
    assert client.get(ra.CONTROL_PATH).status_code == 403
    assert _press(client, "stop").status_code == 403
    forged = TestClient(ra.create_app(), cookies={ra.CONTROL_COOKIE: KEY + "-new"})
    assert forged.get(ra.CONTROL_PATH + "/state").status_code == 403


# ---- wrong keys ----------------------------------------------------------------------------------------------------

def test_wrong_keys_are_rate_limited_and_then_the_right_one_waits_too(staff):
    client = TestClient(ra.create_app())
    for i in range(ra.KEY_TRIES):
        r = client.get(ra.CONTROL_PATH + "?key=guess-%d-xxxxxxxxxxxx" % i)
        assert r.status_code == 403 and "set-cookie" not in r.headers
    r = client.get(ra.CONTROL_PATH + "?key=one-more-guess-xxxxxxx")
    assert r.status_code == 429
    r = client.get(ra.CONTROL_PATH + "?key=" + KEY)                         # the right key waits for the window
    assert r.status_code == 429 and "set-cookie" not in r.headers
    assert [x["detail"] for x in _log(staff.LOG_DIR.parent)].count("bad key") == ra.KEY_TRIES
    for who in ra._KEY_FAILS:                                               # the window passes
        ra._KEY_FAILS[who] = [t - ra.KEY_WINDOW_S - 1 for t in ra._KEY_FAILS[who]]
    assert client.get(ra.CONTROL_PATH + "?key=" + KEY).status_code == 200


def test_a_phone_already_signed_in_is_not_locked_out_by_guessing(staff):
    phone = _signed_in()
    guesser = TestClient(ra.create_app())
    for i in range(ra.KEY_TRIES + 2):
        guesser.get(ra.CONTROL_PATH + "?key=guess-%d-xxxxxxxxxxxx" % i)
    assert phone.get(ra.CONTROL_PATH + "/state").status_code == 200
    assert _press(phone, "stop").json()["ok"]


def test_wrong_keys_from_many_addresses_add_up(staff):
    # (a venue-wide cap above 100 wrong keys a minute is no cap: the loop stops there)
    for i in range(min(ra.KEY_TRIES_ALL, 100)):
        address = "10.0.%d.%d" % (i // 200, i % 200 + 20)
        assert not ra._key_blocked(address)
        ra._key_failed(address)
    assert ra._key_blocked("192.168.79.250")                                # a fresh address: the venue-wide cap


# ---- presses: the cookie, same-origin, JSON ------------------------------------------------------------------------

def test_a_press_without_the_cookie_is_refused(staff, tmp_path):
    client = TestClient(ra.create_app())
    seq = ra.GLOBE["seq"]
    for op in ("stop", "play", "close", "ready"):
        r = _press(client, op)
        assert r.status_code == 403 and r.json()["ok"] is False, op
    assert ra.GLOBE["seq"] == seq and ra.GLOBE["cmd"] == "idle"
    assert {x["detail"] for x in _log(tmp_path)} == {"no cookie"}


@pytest.mark.parametrize("headers", [
    {"origin": "http://evil.example", "sec-fetch-site": "cross-site"},
    {"sec-fetch-site": "cross-site"},
    {"sec-fetch-site": "same-site", "origin": "http://192.168.79.7:8001"},   # the robot's own pages: another origin
    {"origin": "http://evil.example"},
    {"origin": "null"},
    {"origin": "http://testserver.evil.example", "sec-fetch-site": "same-origin"},
    {},                                                                     # neither said: not a browser page
])
def test_a_cross_site_press_is_refused(staff, headers):
    client = _signed_in()
    seq = ra.GLOBE["seq"]
    r = _press(client, "stop", headers=headers)
    assert r.status_code == 403 and r.json()["error"] == "cross_site", headers
    assert ra.GLOBE["seq"] == seq


def test_a_press_is_json_only(staff):
    client = _signed_in()
    seq = ra.GLOBE["seq"]
    r = client.post(ra.CONTROL_PATH + "/do", content='{"op": "stop"}', headers={**SAME, "content-type": "text/plain"})
    assert r.status_code == 415 and ra.GLOBE["seq"] == seq
    r = client.post(ra.CONTROL_PATH + "/do", content="x" * 2000, headers={**SAME, "content-type": "application/json"})
    assert r.status_code == 400
    # a well-formed body over the 1 KB cap is refused too (not just one that does not parse)
    big = json.dumps({"op": "stop", "name": "x" * 1100})
    r = client.post(ra.CONTROL_PATH + "/do", content=big, headers={**SAME, "content-type": "application/json"})
    assert r.status_code == 400 and ra.GLOBE["seq"] == seq
    assert _press(client, "stop").json()["ok"] and ra.GLOBE["cmd"] == "stop"


@pytest.mark.parametrize("headers", [
    {"origin": "http://testserver"},                     # a phone on the LAN over plain http: Origin only (no Sec-Fetch-*)
    {"sec-fetch-site": "same-origin"},
])
def test_a_press_from_the_page_itself_needs_only_one_of_the_two(staff, headers):
    client = _signed_in()
    r = _press(client, "stop", headers=headers)
    assert r.status_code == 200 and r.json()["ok"], r.text


def test_a_phone_signed_in_scanning_the_qr_again_is_let_through_during_a_lockout(staff):
    phone = _signed_in()
    guesser = TestClient(ra.create_app())
    for i in range(ra.KEY_TRIES + 1):
        guesser.get(ra.CONTROL_PATH + "?key=guess-%d-xxxxxxxxxxxx" % i)
    assert ra._key_blocked("testclient")
    r = phone.get(ra.CONTROL_PATH + "?key=" + KEY)
    assert r.status_code == 200 and "location.replace" in r.text and "set-cookie" not in r.headers
    # (no key compared: a wrong one with the cookie is not counted, and sets nothing)
    fails = len(ra._KEY_FAILS["testclient"])
    assert phone.get(ra.CONTROL_PATH + "?key=not-the-key-xxxxxxxxxx").status_code == 200
    assert len(ra._KEY_FAILS["testclient"]) == fails


def test_the_page_says_same_origin_and_the_landing_says_nothing(staff):
    client = TestClient(ra.create_app())
    assert client.get(ra.CONTROL_PATH + "?key=" + KEY).headers["referrer-policy"] == "no-referrer"
    assert client.get(ra.CONTROL_PATH).headers["referrer-policy"] == "same-origin"
    assert client.get(ra.CONTROL_PATH + "/state").headers["referrer-policy"] == "same-origin"


def test_the_staff_key_and_cookie_never_open_the_robots_door(staff):
    client = _signed_in()
    r = client.post("/do", json={"action": "globe_play", "args": {}}, headers={"x-room-token": KEY})
    assert r.status_code == 401
    r = client.post("/do", json={"action": "globe_play", "args": {}})        # the cookie alone
    assert r.status_code == 401
    # and the kiosk's own routes stay this machine's only, cookie or not
    for path in ("/globe/page", "/globe/clip", "/globe/cmd"):
        assert client.get(path).status_code == 403, path


# ---- only the globe ------------------------------------------------------------------------------------------------

def test_only_the_globe_actions_are_reachable(staff, monkeypatch):
    asked = []
    real = ra.run_action

    async def watch(action, args):
        asked.append(action)
        return await real(action, args)

    monkeypatch.setattr(ra, "run_action", watch)
    monkeypatch.setattr(ra, "ALLOW", {"all"})                                # even with the whole catalogue on
    _recorders(monkeypatch)
    client = _signed_in()
    for op in ("open_program", "update", "screen", "type_text", "reboot", "shutdown", "globe_status", "globe_play",
               "status", "", "hall_film_fetch", "monitor", "__class__", "get"):
        r = _press(client, op)
        assert r.status_code == 400 and r.json()["error"] == "unknown", op
    assert asked == []
    assert set(ra.STAFF_ACTIONS.values()) <= set(GLOBE_ALL) - {"globe_status"}
    for op in ra.STAFF_ACTIONS:
        assert _press(client, op, name="emma_tour" if op == "loop" else None).json()["ok"], op
    assert set(asked) <= set(GLOBE_ALL) and "globe_status" not in asked


def test_a_loop_is_chosen_from_this_machines_list_only(staff, monkeypatch):
    opened = []
    monkeypatch.setattr(ra, "WINDOWS", True)
    monkeypatch.setattr(ra, "_globe_open", lambda display, dark, loop="": opened.append(loop) or {"ok": True})
    client = _signed_in()
    for name in ("../../Windows/notepad", "C:\\x.mp4", "EMMA_TOUR", "nope"):
        r = _press(client, "loop", name=name).json()
        assert r["ok"] is False and r["error"] == "no such loop", name
    assert opened == []
    assert _press(client, "loop", name="mission_embassy_world").json()["ok"] and opened == ["mission_embassy_world"]


def test_each_button_runs_the_robots_own_function(staff, monkeypatch):
    # the catalogue's entries ARE the module's globe functions -- the staff page reaches them only through it
    for op, name in ra.STAFF_ACTIONS.items():
        assert ra.CAPABILITIES[name].run is getattr(ra, name), op
    calls = _recorders(monkeypatch)
    robot = TestClient(ra.create_app())
    for op, name in ra.STAFF_ACTIONS.items():
        args = {"name": "emma_tour"} if op == "loop" else {}
        assert robot.post("/do", json={"action": name, "args": args}, headers={"x-room-token": TOKEN}).json()["ok"]
    by_robot = list(calls)
    calls.clear()
    # (the staff "play" goes straight to globe_play while the window is up and loaded)
    ra.GLOBE.update(report="loaded", report_at=time.monotonic(), polled_at=time.monotonic())
    client = _signed_in()
    for op in ra.STAFF_ACTIONS:
        ra.GLOBE["polled_at"] = time.monotonic()
        r = _press(client, op, name="emma_tour" if op == "loop" else None).json()
        assert r["ok"] and r["done_th"], op
    assert calls == by_robot
    assert {line["action"] for line in _log(staff.LOG_DIR.parent)} >= {"staff:" + n for n in ra.STAFF_ACTIONS.values()}


def test_play_on_a_closed_globe_opens_it_waits_for_loaded_then_plays(staff, monkeypatch):
    calls = []

    def ready(**kwargs):
        calls.append("globe_ready")
        ra.GLOBE.update(seq=ra.GLOBE["seq"] + 1, report=None, polled_at=0.0)

        def page_up():                                                      # the new window reads the clip, then says so
            time.sleep(0.1)
            ra.GLOBE.update(report="loaded", report_at=time.monotonic(), polled_at=time.monotonic())
        threading.Thread(target=page_up, daemon=True).start()
        return {"ok": True}

    monkeypatch.setitem(ra.CAPABILITIES, "globe_ready", dataclasses.replace(ra.CAPABILITIES["globe_ready"], run=ready))
    monkeypatch.setitem(ra.CAPABILITIES, "globe_play", dataclasses.replace(
        ra.CAPABILITIES["globe_play"], run=lambda: calls.append("globe_play") or {"ok": True}))
    out = asyncio.run(ra.staff_press("play"))
    assert out["ok"] and "ไม่มีเสียง" in out["done_th"] and calls == ["globe_ready", "globe_play"]
    # never loaded: no play word (a word before the new page's first ask is an old word to it -- never played)
    calls.clear()
    ra.GLOBE.update(report=None, polled_at=0.0)                             # its window gone again
    monkeypatch.setattr(ra, "STAFF_LOAD_WAIT_S", 0.05)
    monkeypatch.setitem(ra.CAPABILITIES, "globe_ready", dataclasses.replace(
        ra.CAPABILITIES["globe_ready"], run=lambda **k: calls.append("globe_ready") or ra.GLOBE.update(
            report=None, polled_at=0.0) or {"ok": True}))
    out = asyncio.run(ra.staff_press("play"))
    assert out["ok"] is False and out["error"] == "not loaded" and calls == ["globe_ready"]


# ---- a window on its way up, and two commanders at once (review 27 Nov) ------------------------------------------------

@pytest.fixture
def launcher(staff, monkeypatch):
    """`_globe_open` for real down to the browser start (Popen recorded, slow like a real one)."""
    import subprocess

    launched = []

    class P:
        pid = 1

    def popen(argv, **k):
        time.sleep(0.05)
        launched.append(argv[-1])
        return P()

    monkeypatch.setattr(ra, "WINDOWS", True)
    monkeypatch.setattr(ra, "_emma_browser", lambda: r"C:\chrome.exe")
    monkeypatch.setattr(ra, "_pick_display", lambda d: {"device": "DISPLAY1", "x": 0, "y": 0, "width": 1920,
                                                        "height": 1080})
    monkeypatch.setattr(subprocess, "Popen", popen)
    return launched


def test_a_window_on_its_way_up_reads_loading_and_is_not_launched_again(launcher):
    assert ra.globe_ready()["ok"] and len(launcher) == 1
    assert ra.globe_status()["page"] == "loading"                           # not "not_open": nobody presses it again
    again = ra.globe_ready()                                                # card 3's arrival, a staff tap...
    assert again["ok"] and again.get("kept") and again.get("starting") and len(launcher) == 1
    assert ra.globe_black()["ok"] and len(launcher) == 2                    # another kind of open: its own window
    ra.GLOBE["launch_at"] = time.monotonic() - ra.GLOBE_START_S - 1         # it never said a word
    assert ra.globe_status()["page"] == "not_open"
    assert ra.globe_black()["ok"] and len(launcher) == 3


def test_staff_play_waits_for_a_window_the_robot_just_opened(launcher):
    from app import globe_clip

    assert ra.globe_ready()["ok"] and len(launcher) == 1                    # the robot's open (card 3's arrival)

    def page_up():
        time.sleep(0.3)
        ra.GLOBE.update(report="loaded", report_at=time.monotonic(), polled_at=time.monotonic())
    threading.Thread(target=page_up, daemon=True).start()
    out = asyncio.run(ra.staff_press("play"))
    assert out["ok"] and len(launcher) == 1 and ra.GLOBE["cmd"] == "play"   # waited, never launched again
    assert ra.staff_view()["last_by"] == "staff"
    # ...and the robot's card 4 after a staff open: it reads "loading", so it waits too (globe_clip.play relaunches only
    # on not_open / ended / stopped / looping / error)
    assert asyncio.run(ra.staff_press("close"))["ok"]
    assert asyncio.run(ra.staff_press("ready"))["ok"] and len(launcher) == 2
    page = ra.globe_status()["page"]
    assert page == "loading" and page not in (None, "not_open") + globe_clip.AGAIN + ("error",)


def test_two_opens_at_once_start_one_window(launcher, monkeypatch):
    # (closing the old window takes PowerShell seconds on the laptop: long enough for the other open to come in)
    monkeypatch.setattr(ra, "_emma_windows", lambda close, profile=None: time.sleep(0.15) or 0)
    out = []
    ts = [threading.Thread(target=lambda: out.append(ra.globe_ready())) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    assert len(out) == 2 and all(o["ok"] for o in out) and len(launcher) == 1, (out, launcher)


def test_a_word_waits_for_the_other_commanders_open(staff):
    """Every word of the page goes through the one lock an open holds: no word with the seq another is writing."""
    done = []
    with ra._GLOBE_LOCK:                                                    # an open going on (another thread's)
        t = threading.Thread(target=lambda: done.append(ra.globe_stop()))
        t.start()
        t.join(0.3)
        assert done == [] and ra.GLOBE["seq"] == 0
    t.join(5)
    assert done and done[0]["ok"] and ra.GLOBE["seq"] == 1


def test_whose_word_it_is(staff, monkeypatch):
    _recorders(monkeypatch)
    calls = []
    monkeypatch.setitem(ra.CAPABILITIES, "globe_stop", dataclasses.replace(
        ra.CAPABILITIES["globe_stop"], run=lambda: calls.append(1) or ra.globe_stop()))
    client = _signed_in()
    robot = TestClient(ra.create_app())
    assert _press(client, "stop").json()["ok"] and ra.GLOBE["by"] == "staff"
    assert robot.post("/do", json={"action": "globe_stop", "args": {}}, headers={"x-room-token": TOKEN}).json()["ok"]
    assert ra.GLOBE["by"] == "robot" and client.get(ra.CONTROL_PATH + "/state").json()["last_by"] == "robot"
    assert calls == [1, 1]


# ---- the key never reaches a log ------------------------------------------------------------------------------------

def test_the_key_never_reaches_the_access_log(staff, monkeypatch):
    import inspect
    import logging

    import uvicorn

    access = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(access, "filters", list(access.filters))
    uvicorn.Config(ra.app, host="127.0.0.1", port=9, log_level="info")      # (sets uvicorn's logging up, as main does)
    ra._hide_keys_in_access_log()
    ra._hide_keys_in_access_log()                                           # once is once
    assert sum(isinstance(f, ra._HideKeys) for f in access.filters) == 1
    got = []

    class Keep(logging.Handler):
        def emit(self, record):
            got.append(record.getMessage())
    keep = Keep()
    access.addHandler(keep)
    try:
        # uvicorn's own access line: client, method, full path, http version, status
        access.info('%s - "%s %s HTTP/%s" %d', "192.168.79.40:5123", "GET", ra.CONTROL_PATH + "?key=" + KEY, "1.1", 200)
        access.info('%s - "%s %s HTTP/%s" %d', "192.168.79.40:5123", "GET", ra.CONTROL_PATH + "?a=1&KEY=" + KEY + "&b=2",
                    "1.1", 403)
    finally:
        access.removeHandler(keep)
    assert len(got) == 2 and all(KEY not in line for line in got) and "key=***" in got[0], got
    # main() runs the server with that filter on, after uvicorn's own logging set-up
    src = inspect.getsource(ra.main)
    assert "uvicorn.run(" not in src and src.index("uvicorn.Config(") < src.index("_hide_keys_in_access_log()") \
        < src.index(".run()")


def test_the_real_page_in_a_real_browser_on_a_lan_address(staff, monkeypatch):
    """The whole chain on a real socket: the QR's link -> the landing -> the Strict cookie -> the page -> two taps -> the
    robot's own globe function. The host is a name mapped to 127.0.0.1 -- not a "trustworthy" origin, so Chromium sends
    Origin and no Sec-Fetch-* (what a phone on the venue Wi-Fi sends over plain http)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the real sign-in/press chain is NOT checked in a browser")
    import logging
    import socket

    import uvicorn

    calls = _recorders(monkeypatch)
    ra.GLOBE.update(report="loaded", report_at=time.monotonic(), polled_at=time.monotonic())
    stay = threading.Event()

    def keep_alive():                                                       # the kiosk page asking, as it does
        while not stay.is_set():
            ra.GLOBE["polled_at"] = time.monotonic()
            time.sleep(0.2)
    threading.Thread(target=keep_alive, daemon=True).start()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    access = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(access, "filters", list(access.filters))
    server = uvicorn.Server(uvicorn.Config(ra.create_app(), host="127.0.0.1", port=port, log_level="info"))
    ra._hide_keys_in_access_log()
    lines = []

    class Keep(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())
    keep = Keep()
    access.addHandler(keep)
    runner = threading.Thread(target=server.run, daemon=True)
    runner.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--host-resolver-rules=MAP globe.test 127.0.0.1"])
            try:
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.goto("http://globe.test:%d/globe/control?key=%s" % (port, KEY))
                page.wait_for_url("**/globe/control", timeout=5000)
                assert "key" not in page.url
                # (selectors, not wait_for_function: the page's CSP has no 'unsafe-eval' -- Playwright's predicate is eval)
                page.wait_for_selector("#b_stop:not([disabled])", timeout=5000)
                page.click("#b_stop")
                page.wait_for_timeout(600)
                assert calls == []
                page.click("#b_stop")
                page.wait_for_selector("#result:has-text('หยุด')", timeout=5000)
                assert calls == [("globe_stop", {})]
                assert page.evaluate("document.cookie") == ""                # HttpOnly: not for the page's scripts
            finally:
                browser.close()
    finally:
        stay.set()
        server.should_exit = True
        runner.join(5)
        access.removeHandler(keep)
    assert any("/globe/control" in line for line in lines) and not any(KEY in line for line in lines), lines


# ---- the robot's card 4 still reads the truth -----------------------------------------------------------------------

def test_the_robot_reads_what_staff_did_and_its_next_press_still_works(staff):
    client = _signed_in()
    robot = TestClient(ra.create_app())

    def robot_do(action, args=None):
        return robot.post("/do", json={"action": action, "args": args or {}}, headers={"x-room-token": TOKEN}).json()

    assert _press(client, "stop").json()["ok"]
    assert ra.GLOBE["cmd"] == "stop" and robot_do("globe_status")["cmd"] == "stop"
    assert client.get(ra.CONTROL_PATH + "/state").json()["last_by"] == "staff"
    assert robot_do("globe_play")["ok"] and ra.GLOBE["cmd"] == "play"
    assert client.get(ra.CONTROL_PATH + "/state").json()["last_by"] == "robot"
    # the page's own word reported back reads the same on both sides
    ra.GLOBE.update(report="playing", report_at=time.monotonic(), polled_at=time.monotonic())
    assert robot_do("globe_status")["page"] == "playing"
    assert client.get(ra.CONTROL_PATH + "/state").json()["page"] == "playing"


def test_the_loop_names_are_the_robots_card_4_names():
    from app import globe_clip

    assert ra.GLOBE_LOOP_TH == globe_clip.LOOP_TH


def test_the_package_writes_its_own_staff_key_only_when_asked(tmp_path):
    import re
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import make_room_package as mrp

    off = mrp.build("ลูกโลก", tmp_path / "a", "0.0.0.0", 8777, "globe_status", "", None, bundle_python=False)
    assert off["control_key"] == ""
    assert "ROOM_AGENT_CONTROL_KEY" not in (Path(off["out"]) / ".env").read_text(encoding="utf-8")
    on = mrp.build("ลูกโลก", tmp_path / "b", "0.0.0.0", 8777, "globe_status", "", "robot-token-xxxxxxxxxxxx",
                   bundle_python=False, globe_control=True)
    env = (Path(on["out"]) / ".env").read_text(encoding="utf-8")
    found = re.findall(r"^ROOM_AGENT_CONTROL_KEY=(.*)$", env, re.M)
    assert found == [on["control_key"]] and len(found[0]) >= ra.CONTROL_KEY_MIN
    assert re.fullmatch(r"[A-Za-z0-9_-]+", found[0]) and found[0] != "robot-token-xxxxxxxxxxxx"
    # a rebuilt package keeps the key it is given (phones stay signed in); a short one is refused at build time
    again = mrp.build("ลูกโลก", tmp_path / "c", "0.0.0.0", 8777, "globe_status", "", None, bundle_python=False,
                      control_key=found[0])
    assert again["control_key"] == found[0]
    with pytest.raises(SystemExit):
        mrp.build("ลูกโลก", tmp_path / "d", "0.0.0.0", 8777, "globe_status", "", None, bundle_python=False,
                  control_key="short")


def test_the_page_says_the_music_is_the_robots():
    page = ra.GLOBE_CONTROL_PAGE
    assert "เสียงเพลงของคลิปลูกโลกมาจากจอใหญ่ผ่านหุ่น" in page and "ไม่มีเสียง" in page
    assert "/globe/control/do" in page and "'/do'" not in page and "x-room-token" not in page.lower()


# ---- the page itself, in a real browser at phone width ---------------------------------------------------------------

def test_the_page_fits_a_phone_and_asks_two_taps(staff):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the staff page's phone layout and two taps are NOT checked")
    loops = ["robot_head", "stars", "robot_head_cute", "stars_logo_spin", "emma_tour", "mission_embassy_world",
             "logo_inside", "1119"]
    from app import globe_clip

    box = {"page": "loaded", "posts": [], "status": 200}

    def state():
        return {"ok": True, "page": box["page"], "clip": True, "clip_name": "globe_launch_music_v2.mp4",
                "loops": [{"id": i, "label": globe_clip.LOOP_TH.get(i, i)} for i in loops],
                "loop": "stars" if box["page"] == "looping" else None, "last_by": "robot"}

    def route(r):
        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/control":
            return r.fulfill(status=200, content_type="text/html; charset=utf-8", body=ra.GLOBE_CONTROL_PAGE)
        if path == "/globe/control/state":
            return r.fulfill(status=box["status"], content_type="application/json", body=json.dumps(state()))
        if path == "/globe/control/do":
            box["posts"].append(json.loads(r.request.post_data))
            return r.fulfill(status=200, content_type="application/json",
                             body=json.dumps({"ok": True, "done_th": "ส่งแล้ว"}))
        return r.fulfill(status=404, body="")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                    has_touch=True)
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/control")
            page.wait_for_function("document.querySelectorAll('#loops button').length === 8")
            page.wait_for_timeout(200)
            width = page.evaluate("[document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]")
            assert width[0] <= 390 and width[1] <= 390 and width[2] == 390, width
            sizes = page.evaluate("Array.from(document.querySelectorAll('button')).map(function (b) {"
                                  " var r = b.getBoundingClientRect(); return [r.left, r.right, r.height, b.textContent]; })")
            assert len(sizes) == 13
            for left, right, height, text in sizes:
                assert left >= 0 and right <= 390 and height >= 44, (left, right, height, text)
            assert "ขึ้นภาพมือค้างไว้แล้ว" in page.inner_text("#now")
            assert "ไม่มีเสียง" in page.inner_text("#soundNote")
            assert "หุ่น (การ์ด 4)" in page.inner_text("#meta")
            # play: the first tap arms, the second sends -- once
            page.click("#b_play")
            page.wait_for_timeout(500)
            assert box["posts"] == [] and "แตะอีกครั้ง" in page.inner_text("#b_play")
            page.click("#b_play")
            page.wait_for_timeout(300)
            assert box["posts"] == [{"op": "play"}]
            # the hand picture up: "เปิดคลิปค้างไว้" is one tap
            page.click("#b_ready")
            page.wait_for_timeout(300)
            assert box["posts"][-1] == {"op": "ready"}
            # a loop: two taps, by its id
            page.click("#loops button[data-loop='mission_embassy_world']")
            page.wait_for_timeout(500)
            assert box["posts"][-1] == {"op": "ready"}
            page.click("#loops button[data-loop='mission_embassy_world']")
            page.wait_for_timeout(300)
            assert box["posts"][-1] == {"op": "loop", "name": "mission_embassy_world"}
            # close: two taps; an armed tap left alone runs out
            page.click("#b_close")
            page.wait_for_timeout(4300)
            page.click("#b_close")
            page.wait_for_timeout(300)
            assert box["posts"][-1] == {"op": "loop", "name": "mission_embassy_world"}
            # signed out (a new key on the laptop): said, every button off
            box["status"] = 403
            page.wait_for_timeout(1500)
            assert "ยังไม่ได้เข้าสู่ระบบ" in page.inner_text("#now")
            assert page.evaluate("Array.from(document.querySelectorAll('button')).every(function (b) {"
                                 " return b.disabled; })")
        finally:
            browser.close()
