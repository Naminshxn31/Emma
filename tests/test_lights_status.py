"""The lobby lights' state on the staff pages (owner 26 Nov ~10:50: "ไฟล็อบบี้ชั้น 1 ดับ ไม่เห็นบอกสถานะเลย" -- with the robot
upstairs, card 1's press would switch the lights off downstairs and neither page said a word of them).

`event_tour.lights_status` = every CEREMONY_LIGHTS switch as last read back (Switch.GetStatus, read-only), refreshed in
the background at most every LIGHTS_STATUS_S while a page polls, and by every Set's own read-back. The poll never waits for
a switch; no CEREMONY_LIGHTS = no `lights` key (the sales room, the PC)."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from app import event_tour
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]
PLAN = ("card1:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;miki:on:192.168.79.61/0;"
        "lobby_on:on:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0")
NAMES = "192.168.79.61/0=เคาน์เตอร์,192.168.79.62/0=ไฟรอบๆ"


@pytest.fixture(autouse=True)
def _fresh():
    event_tour.reset_lights_status()
    yield
    event_tour.reset_lights_status()


@pytest.fixture
def lights(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_lights", PLAN)
    monkeypatch.setattr(settings, "ceremony_lights_names", NAMES)
    answers = {("192.168.79.61", 0): "on", ("192.168.79.61", 1): "off", ("192.168.79.62", 0): None}
    asked = []

    def read(ip, ch):
        asked.append((ip, ch))
        return answers[(ip, ch)]

    monkeypatch.setattr(event_tour, "_read_switch", read)
    return {"answers": answers, "asked": asked}


async def _settle():
    task = event_tour._LIGHTS_STATUS.get("task")
    if task is not None:
        await task


def test_no_lights_set_is_no_key():
    assert settings.ceremony_lights == "" and settings.ceremony_lights_names == ""     # conftest's pins
    assert event_tour.lights_status() is None


def test_every_switch_once_named_read_back_without_waiting(lights):
    async def go():
        first = event_tour.lights_status()                  # nothing read yet: said so, a read started, not waited for
        assert [r["state"] for r in first["switches"]] == ["unknown"] * 3 and first["answering"] == 0
        assert lights["asked"] == []
        await _settle()
        return event_tour.lights_status()

    st = asyncio.run(go())
    rows = st["switches"]
    assert [(r["ip"], r["ch"]) for r in rows] == [("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)]
    assert [r["name_th"] for r in rows] == ["เคาน์เตอร์", "ไฟ 2", "ไฟรอบๆ"]          # unnamed = its place
    assert [r["state"] for r in rows] == ["on", "off", "no_answer"]
    assert st["answering"] == 2 and st["of"] == 3 and st["read_at"] is not None
    assert all(r["age_s"] is not None and r["age_s"] < 5 for r in rows)
    assert sorted(lights["asked"]) == sorted(set(lights["asked"]))                    # each switch once


def test_reads_again_only_after_its_interval(lights, monkeypatch):
    async def go():
        event_tour.lights_status()
        await _settle()
        n = len(lights["asked"])
        event_tour.lights_status()                          # fresh: no second read
        await _settle()
        assert len(lights["asked"]) == n
        monkeypatch.setitem(event_tour._LIGHTS_STATUS, "read_at", time.time() - event_tour.LIGHTS_STATUS_S - 0.1)
        lights["answers"][("192.168.79.62", 0)] = "off"
        event_tour.lights_status()
        await _settle()
        assert len(lights["asked"]) == 2 * n
        return event_tour.lights_status()

    st = asyncio.run(go())
    assert st["switches"][2]["state"] == "off" and st["answering"] == 3


def test_a_poll_never_waits_for_a_switch(lights, monkeypatch):
    monkeypatch.setattr(event_tour, "_read_switch", lambda ip, ch: time.sleep(1.5) or "on")

    async def go():
        t0 = time.monotonic()
        st = event_tour.lights_status()
        took = time.monotonic() - t0
        event_tour._LIGHTS_STATUS["task"].cancel()
        return took, st

    took, st = asyncio.run(go())
    assert took < 0.2 and st["answering"] == 0


def test_a_sets_own_read_back_is_a_reading_sent_and_failed_are_not(lights, monkeypatch):
    def switch(ip, ch, on):
        return {"ip": ip, "ch": ch, "state": {("192.168.79.61", 0): "off", ("192.168.79.61", 1): "sent"}.get(
            (ip, ch), "failed")}

    monkeypatch.setattr(event_tour, "_switch", switch)
    asyncio.run(event_tour._lights("card1", False, event_tour.lights_switches()))
    seen = event_tour._LIGHTS_SEEN
    assert seen[("192.168.79.61", 0)][0] == "off"
    assert ("192.168.79.61", 1) not in seen and ("192.168.79.62", 0) not in seen


def test_an_older_read_never_overwrites_a_newer_sets_read_back(lights, monkeypatch):
    """Review 26 Nov: a background GetStatus asked just before card 1's Set, written after it, said "on" over the Set's
    "off" for 5 s. A reading is stamped when ASKED and never replaces a newer one."""
    import threading

    gate = threading.Event()

    def slow(ip, ch):
        gate.wait(2.0)
        return "on"                                     # what the switch said BEFORE the Set
    monkeypatch.setattr(event_tour, "_read_switch", slow)

    async def go():
        event_tour.lights_status()                      # the background read starts (asked now)
        await asyncio.sleep(0.05)
        event_tour._lights_seen("192.168.79.61", 0, "off")   # card 1's Set read back "off" meanwhile
        gate.set()
        await event_tour._LIGHTS_STATUS["task"]
        return event_tour.lights_status()
    st = asyncio.run(go())
    assert st["switches"][0]["state"] == "off", st


def test_the_read_is_getstatus_only(monkeypatch):
    """Read-only: the staff pages' look never sets a switch (the owner's rule: no Switch.Set without asking)."""
    import urllib.request

    urls = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"id": 0, "source": "init", "output": true}'

    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout=None: urls.append(url) or Answer())
    assert event_tour._read_switch("192.168.79.61", 1) == "on"
    assert urls == ["http://192.168.79.61/rpc/Switch.GetStatus?id=1"]


def test_names_read_only_what_is_well_formed():
    names = event_tour.lights_names("192.168.79.61/0=เคาน์เตอร์, 8.8.8.8/0=x ,192.168.79.62/9=y,bad,192.168.79.62/0=,"
                                    "192.168.79.62/1=" + "ก" * 60)
    assert names == {("192.168.79.61", 0): "เคาน์เตอร์", ("192.168.79.62", 1): "ก" * 40}


def test_the_robots_names_name_switches_it_drives():
    env = {}
    for line in (ROOT / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8").splitlines():
        key, eq, value = line.partition("=")
        if eq and not line.lstrip().startswith("#"):
            env[key.strip()] = value.strip()
    plan = event_tour.lights_plan(env["CEREMONY_LIGHTS"])
    driven = {t for entries in plan.values() for _on, targets in entries for t in targets}
    names = event_tour.lights_names(env["CEREMONY_LIGHTS_NAMES"])
    assert names and set(names) == driven, (names, driven)


def test_both_pages_get_the_lights_and_none_without_them(lights, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        for path in ("/event/state", "/ceremony/state"):
            doc = client.get(path).json()
            assert [r["name_th"] for r in doc["lights"]["switches"]] == ["เคาน์เตอร์", "ไฟ 2", "ไฟรอบๆ"], path
        monkeypatch.setattr(settings, "ceremony_lights", "")
        for path in ("/event/state", "/ceremony/state"):
            assert "lights" not in client.get(path).json(), path


# ---- the big screen's link (`screen_link`, condo-voice-75's rule: a /ws/mirror page that said hello) ------------------

async def _no_context(scene_id):
    from app import event_tour

    return event_tour._CONTEXT.get("value") or {}


def test_both_pages_say_whether_a_big_screen_is_connected(monkeypatch):
    from fastapi.testclient import TestClient

    from app import ceremony_reveal, event_control_server as server, face_mirror

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    kinds: list = []
    monkeypatch.setattr(face_mirror, "screen_kinds", lambda: list(kinds))
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        ev, cer = client.get("/event/state").json(), client.get("/ceremony/state").json()
        # + `can_open` (26 Nov ~16:30: the page's "เปิดจอใหญ่" only when the robot can ask a room PC -- not in tests)
        # + `hall_voice` (30 Nov ~15:40, the "เปิด/ปิดเสียงที่จอใหญ่" switch) and `robot_silent` (30 Nov, chat 3c: the
        #   robot's own speaker muted while the hall plays her voice -- none here)
        hv = face_mirror.hall_voice()
        # + `hall_music` (30 Nov ~21:15, the music under the logo -- app/hall_music.py; no laptop in the table here)
        hm = {"on": False, "why": None, "can": False, "screen": None, "after_s": None, "level": 0.55}
        # + `hall_volume` (1 Dec ~07:50, "เสียงจอใหญ่ − / +": the hall laptop's volume -- no laptop in the table here)
        hvol = {"can": False, "last": None}
        # + `hall_clips` (1 Dec ~09:55, the big screen's clip buttons -- no laptop in the table here)
        hclips = {"can": False, "clips": [], "mode": "default", "clip": None, "reach": None}
        assert ev["screen_link"] == {"connected": False, "count": 0, "aloud": None, "small_only": False,
                                     "can_open": False, "staff_open": False, "hall_voice": hv, "robot_silent": False, "hall_music": hm,
                                     "hall_volume": hvol,
                                     "hall_clips": hclips}
        assert "debut" not in ev["screen_link"]                                      # card 1's reveal: the cards page
        assert cer["screen_link"]["connected"] is False
        # the debut's line comes from the order's own cached reading (event_tour._CONTEXT), never parsed on the poll:
        # none read yet = no line
        from app import event_tour

        monkeypatch.setitem(event_tour._CONTEXT, "value", None)
        monkeypatch.setattr(event_tour, "ceremony_context", _no_context)
        assert "debut" not in client.get("/ceremony/state").json()["screen_link"]
        monkeypatch.setitem(event_tour._CONTEXT, "value", {"reveal": (False, "no_screen")})
        cer = client.get("/ceremony/state").json()
        assert cer["screen_link"]["debut"] == {"ok": False, "code": "no_screen",
                                               "why_th": ceremony_reveal.why_th("no_screen")}
        kinds[:] = [{"sound": True, "w": 1920, "h": 1080}]
        ev = client.get("/event/state").json()
        assert ev["screen_link"] == {"connected": True, "count": 1, "aloud": 1, "small_only": False, "can_open": False,
                                     "staff_open": False, "hall_voice": hv, "robot_silent": False, "hall_music": hm,
                                     "hall_volume": hvol,
                                     "hall_clips": hclips}
        kinds[:] = [{"sound": False, "w": 400, "h": 860, "coarse": True}]
        ev = client.get("/event/state").json()
        assert ev["screen_link"]["connected"] is True and ev["screen_link"]["small_only"] is True
        assert ev["screen_link"]["aloud"] == 0


# ---- the strip on both pages, in a real browser ------------------------------------------------------------------------

from tests.test_ceremony_cards import _ready, real_order  # noqa: E402,F401 -- `real_order`: the fixture
from tests.test_event_order_page import Page, _state, chromium  # noqa: E402,F401 -- `chromium`: the fixture
from tests.test_event_page_debut import EVENT_PAGE, _state as _event_state, served  # noqa: E402,F401 -- `served`

LIGHTS = {"switches": [{"name_th": "เคาน์เตอร์", "ip": "192.168.79.61", "ch": 0, "state": "on", "age_s": 2.0},
                       {"name_th": "ฝั่งลูกโลก", "ip": "192.168.79.61", "ch": 1, "state": "off", "age_s": 2.0},
                       {"name_th": "ไฟรอบๆ", "ip": "192.168.79.62", "ch": 0, "state": "no_answer", "age_s": 2.0}],
          "answering": 2, "of": 3, "read_at": 0}


def _strip(page) -> tuple[list, list]:
    def lamps(sel):
        return page.page.eval_on_selector_all(sel + " .lamp", "els => els.map(e => [e.className, e.textContent])")
    return lamps("#lightsList"), lamps("#screenList")


def test_the_cards_page_shows_the_lights_and_the_screen(real_order, chromium):  # noqa: F811
    doc = _state(_ready(real_order))
    page = Page(chromium, doc, mode=None)
    try:
        assert not page.visible("#linksBox")                       # neither block: the page as before
        doc2 = _state(_ready(real_order))
        doc2["lights"] = LIGHTS
        doc2["screen_link"] = {"connected": False, "count": 0, "aloud": None, "small_only": False,
                               "debut": {"ok": False, "code": "no_screen", "why_th": "ยังไม่มีจอใหญ่เชื่อม"}}
        page.redraw(doc2)
        assert page.visible("#linksBox") and page.visible("#lightsRow") and page.visible("#screenRow")
        lights, screen = _strip(page)
        assert lights == [["lamp on", "เคาน์เตอร์ เปิด"], ["lamp dark", "ฝั่งลูกโลก ปิด"], ["lamp off", "ไฟรอบๆ ไม่ตอบ"]]
        # ("dup": the debut's "no screen" repeats the line above it -- folded away; tests/test_cards_page_fold.py)
        assert screen == [["lamp off", "ไม่ได้เชื่อม — เปิดหน้าจอใหญ่บนเครื่องจอ"],
                          ["lamp off dup", "ยังไม่พร้อมเปิดตัว: ยังไม่มีจอใหญ่เชื่อม"]]
        doc3 = _state(_ready(real_order))
        doc3["screen_link"] = {"connected": True, "count": 1, "aloud": 1, "small_only": False,
                               "debut": {"ok": True, "code": None, "why_th": None}}
        page.redraw(doc3)
        assert not page.visible("#lightsRow")
        assert _strip(page)[1] == [["lamp on", "เชื่อมอยู่ · เสียงออก"], ["lamp on", "พร้อมเล่นเปิดตัว"]]
    finally:
        page.close()


def test_the_event_page_shows_the_lights_and_the_screen(served, chromium):  # noqa: F811
    snap = _event_state()
    page = Page(chromium, snap, html=EVENT_PAGE, path="/event-control")
    try:
        assert not page.visible("#linksBox")
        snap2 = _event_state()
        snap2["lights"] = LIGHTS
        snap2["screen_link"] = {"connected": True, "count": 2, "aloud": 0, "small_only": True}
        page.redraw(snap2)
        lights, screen = _strip(page)
        assert [t for _c, t in lights] == ["เคาน์เตอร์ เปิด", "ฝั่งลูกโลก ปิด", "ไฟรอบๆ ไม่ตอบ"]
        assert screen == [["lamp warn", "เชื่อมอยู่ 2 จอ · ไม่มีจอเปิดเสียง — แต่มีแค่จอเล็ก (มือถือ/แท็บเล็ต)"]]
        page.posts = {}
        page.page.route("**/event/state", lambda route: route.abort("failed"))      # the phone loses the robot
        page.page.wait_for_timeout(4500)
        lights, screen = _strip(page)
        assert [t for _c, t in lights] == ["เคาน์เตอร์ ?", "ฝั่งลูกโลก ?", "ไฟรอบๆ ?"] and screen == [["lamp", "?"]]
    finally:
        page.close()
