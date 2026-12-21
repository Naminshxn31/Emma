"""The cards page on a phone, owner 26 Nov ~16:30-16:40 (screenshots from the phone):

* "ในกล่องมันบังจอในส่วนอื่น ให้ทำเป็น dropdown เพื่อดูทั้งหมด แต่อันไหนที่แดงก็ขึ้นไว้" -- the sticky status header folds: only
  what is red / amber stays, with a "ดูทั้งหมด" toggle; the app banner stays whatever the fold.
* "พวกนี้ด้วย ... ตรงกลางที่เป็นการ์ดไม่เห็นแล้วบังอีก" -- the bottom bar is one row over STOP (tests/test_ceremony_cards.py
  measures it).
* "จอใหญ่ยังไม่ได้เชื่อม ... อันนี้จะต้องเปิดยังไง" -- "เปิดจอใหญ่" in the big screen's row (two taps; POST /event/big-screen ->
  event_host.big_screen("open", by="staff")), only when the server says it can ask a room PC (`can_open`).
* "ในช่อง 4 อาจจะต้องมีบอกด้วยไหม ว่าขึ้นคลิปแล้ว แล้วก็มีปุ๋มด้านในสำหรับกรณีที่คลิปยังไม่เปิด" -- card 4 says what the globe shows
  (`globe` of /ceremony/state: app/globe_clip.py card_view) and its box under the tiles has "เปิดคลิปค้างไว้" (ready) and,
  while it plays, "หยุดคลิป" (two taps).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import copy

import pytest

from app.config import settings
from tests.test_ceremony_cards import _ready, real_order  # noqa: F401 -- `real_order`: the fixture
from tests.test_event_order_page import Page, _state, chromium  # noqa: F401 -- `chromium`: the fixture


def _run(coro):
    """asyncio.run in its own thread: the module's Chromium tests (playwright's sync API) leave a loop on this one."""
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _doc(order, **extra) -> dict:
    doc = _state(_ready(order))
    doc.update(copy.deepcopy(extra))
    return doc


# ---- the folded status ---------------------------------------------------------------------------------------------

def test_the_status_folds_to_what_is_red_and_opens_on_a_tap(real_order, chromium):  # noqa: F811
    page = Page(chromium, _doc(real_order), width=360, mode=None)
    try:
        # all well: folded, nothing of the lamps shown, the toggle says so
        assert not page.visible("#lampWalk") and not page.visible("#lampFace")
        assert "สถานะปกติ" in page.text("#statusToggle")
        # the face gone: its red lamp stays in the fold, the toggle counts it
        doc = _doc(real_order)
        doc["face"]["connected"] = False
        page.redraw(doc)
        assert page.visible("#lampFace") and not page.visible("#lampWalk")
        assert "1 อย่างต้องดู" in page.text("#statusToggle")
        # the big screen not connected: its row (label + red lamp) stays; the debut's red line too
        doc["screen_link"] = {"connected": False, "count": 0, "aloud": None, "small_only": False,
                              "debut": {"ok": False, "code": "no_screen", "why_th": "ยังไม่มีจอห้องต่ออยู่"}}
        page.redraw(doc)
        assert page.visible("#screenRow") and "ไม่ได้เชื่อม" in page.text("#screenRow")
        # the debut's "no screen" repeats it: folded away, counted once
        assert "ยังไม่พร้อมเปิดตัว" not in page.text("#screenRow")
        assert "2 อย่างต้องดู" in page.text("#statusToggle")
        # a debut held for another reason is its own red line
        doc["screen_link"]["debut"] = {"ok": False, "code": "no_clip", "why_th": "ไม่มีคลิปเปิดตัว"}
        page.redraw(doc)
        assert "ยังไม่พร้อมเปิดตัว: ไม่มีคลิปเปิดตัว" in page.text("#screenRow")
        assert "3 อย่างต้องดู" in page.text("#statusToggle")
        # lights that are on: not in the fold; one that does not answer: in it
        doc["lights"] = {"switches": [{"name_th": "เคาน์เตอร์", "state": "on", "age_s": 1},
                                      {"name_th": "ฝั่งลูกโลก", "state": "no_answer", "age_s": 1}]}
        page.redraw(doc)
        row = page.text("#lightsRow")
        assert "ฝั่งลูกโลก ไม่ตอบ" in row and "เคาน์เตอร์" not in row
        # sticky only while folded (open, it scrolls away above the cards)
        assert page.page.evaluate("getComputedStyle(document.querySelector('header')).position") == "sticky"
        # one tap: everything
        page.page.click("#statusToggle")
        assert page.visible("#lampWalk") and "เคาน์เตอร์ เปิด" in page.text("#lightsRow")
        assert "ย่อสถานะ" in page.text("#statusToggle")
        assert page.page.evaluate("getComputedStyle(document.querySelector('header')).position") == "static"
        # kept on this phone across a reload
        page.page.reload()
        page.page.wait_for_function("document.getElementById('lampServer').classList.contains('on')")
        page.page.wait_for_timeout(300)
        assert page.visible("#lampWalk")
    finally:
        page.close()


def test_the_app_banner_stays_in_the_fold(real_order, chromium):  # noqa: F811
    doc = _doc(real_order)
    doc["mode"]["ceremony_app"] = False
    page = Page(chromium, doc, width=360, mode=None)
    try:
        assert "folded" in page.page.locator("header").get_attribute("class")
        assert page.visible("#appBanner") and "เปิดแอป Emma Ceremony" in page.text("#appBanner")
    finally:
        page.close()


# ---- "เปิดจอใหญ่" -----------------------------------------------------------------------------------------------------

def test_open_the_big_screen_takes_two_taps_and_only_when_the_server_can(real_order, chromium):  # noqa: F811
    link = {"connected": False, "count": 0, "aloud": None, "small_only": False}
    page = Page(chromium, _doc(real_order, screen_link=link), width=360, mode=None)
    try:
        assert not page.visible("#screenOpen")                       # an older server: no `can_open`, no button
        # can_open but not allowed (STAFF_OPEN_BIG_SCREEN off -- owner "ห้ามเปิดจอใหญ่", the default): no button either
        page.redraw(_doc(real_order, screen_link=dict(link, can_open=True)))
        assert not page.visible("#screenOpen")
        page.redraw(_doc(real_order, screen_link=dict(link, can_open=True, staff_open=True)))
        assert page.visible("#screenOpen") and page.text("#screenOpen") == "เปิดจอใหญ่"
        page.page.click("#screenOpen")
        assert "เต็มจอเครื่องนั้น" in page.text("#screenOpen")
        assert not [p for p, _ in page.sent if p == "/event/big-screen"]      # one tap sends nothing
        page.page.wait_for_timeout(450)
        page.page.click("#screenOpen")
        assert "สั่งเปิดจอใหญ่แล้ว" in page.toast()
        assert [b for p, b in page.sent if p == "/event/big-screen"] == [{"want": "open"}]
        # what the agent said, in its Thai
        page.clear_toast()
        page.posts["/event/big-screen"] = {"ok": False, "error": "unreachable", "error_th": "ติดต่อเครื่องจอใหญ่ไม่ได้"}
        page.page.click("#screenOpen")
        page.page.wait_for_timeout(450)
        page.page.click("#screenOpen")
        assert "เปิดจอใหญ่ไม่ได้: ติดต่อเครื่องจอใหญ่ไม่ได้" in page.toast()
        # connected: no "เปิด" -- and in the open view "ขึ้นโลโก้" / "คืนจอ" (owner 26 Nov ~18:45), two taps each
        page.redraw(_doc(real_order, screen_link=dict(link, connected=True, count=1, can_open=True, staff_open=True)))
        assert not page.visible("#screenOpen") and not page.visible("#screenClose")     # folded: not there
        page.page.click("#statusToggle")
        assert page.visible("#screenLogo") and page.visible("#screenClose")
        page.clear_toast()
        page.posts["/event/big-screen"] = {"ok": True}
        page.page.click("#screenClose")
        assert not [b for p, b in page.sent if b == {"want": "close"}]
        page.page.wait_for_timeout(450)
        page.page.click("#screenClose")
        assert "โน้ตบุ๊กกลับเป็นของเครื่อง" in page.toast()
        page.clear_toast()
        page.page.click("#screenLogo")
        page.page.wait_for_timeout(450)
        page.page.click("#screenLogo")
        assert "โลโก้" in page.toast()
        assert [b for p, b in page.sent if p == "/event/big-screen"][-2:] == [{"want": "close"}, {"want": "logo"}]
    finally:
        page.close()


def test_the_big_screen_endpoint(monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server, event_host

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    calls = []
    answer = {"ok": True}

    async def fake(want, *, by="scene"):
        calls.append((want, by))
        return dict(answer)

    monkeypatch.setattr(event_host, "big_screen", fake)
    from app import ceremony_reveal, room_screens

    monkeypatch.setattr(ceremony_reveal, "_screens", lambda: (0, None, False))
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        # off by default (owner "ห้ามเปิดจอใหญ่"): refused, nothing asked
        r = client.post("/event/big-screen", json={"want": "open"}).json()
        assert r["ok"] is False and r["error"] == "not_allowed" and calls == []
        # "คืนจอ" / "ขึ้นโลโก้" are never refused by that switch (owner 26 Nov ~18:45)
        assert client.post("/event/big-screen", json={"want": "close"}).json()["ok"] is True
        assert calls == [("close", "staff")]
        from app import face_mirror

        logos = []
        monkeypatch.setattr(face_mirror, "logo", lambda: logos.append("logo"))
        monkeypatch.setattr(face_mirror, "hall_up", lambda: True)      # (ok only with a hall screen up: review 27 Nov evening)
        assert client.post("/event/big-screen", json={"want": "logo"}).json() == {"ok": True, "want": "logo"}
        assert logos == ["logo"] and calls == [("close", "staff")]
        calls.clear()
        monkeypatch.setattr(settings, "staff_open_big_screen", True)
        assert client.post("/event/big-screen", json={"want": "rm"}).status_code == 400
        assert calls == []
        assert client.post("/event/big-screen", json={"want": "open"}).json() == {"ok": True}
        assert calls == [("open", "staff")]
        answer.update(ok=False, error="no_route")
        r = client.post("/event/big-screen", json={"want": "open"}).json()
        assert r["ok"] is False and "เส้นทาง" in r["error_th"]
        answer.update(error="something new")
        assert client.post("/event/big-screen", json={"want": "open"}).json()["error_th"].endswith("something new")
        # the robot "opened" it earlier and the page dropped since: asked again (big_screen would say ok doing nothing)
        asked = []

        async def reopen(name=None, *, by="asked"):
            asked.append(by)
            return {"ok": True}

        monkeypatch.setitem(room_screens.STATE, "open", "multimedia")
        monkeypatch.setattr(room_screens, "open_screen", reopen)
        n = len(calls)
        assert client.post("/event/big-screen", json={"want": "open"}).json() == {"ok": True}
        assert asked == ["staff"] and len(calls) == n


# ---- card 4: the globe -----------------------------------------------------------------------------------------------

def test_card_four_says_what_the_globe_shows_and_opens_it(real_order, chromium):  # noqa: F811
    page = Page(chromium, _doc(real_order), width=360, mode=None)
    try:
        assert not page.visible("#globeBox")                         # not set up on this robot: no box
        page.redraw(_doc(real_order, globe={"page": "not_open", "reach": "ok", "age_s": 1}))
        assert page.visible("#globeBox") and "ยังไม่เปิดคลิป" in page.text("#globeBox")
        card = page.page.locator(".tile", has_text="มิกิวางมือแล้ว")
        assert "ลูกโลก: ยังไม่เปิดคลิป" in card.inner_text()
        page.page.click("#globeOpen")                                # one tap: nothing plays, nothing moves
        assert "สั่งเปิดคลิปค้างไว้แล้ว" in page.toast()
        assert [b for p, b in page.sent if p == "/ceremony/globe-clip"] == [{"op": "ready"}]
        page.redraw(_doc(real_order, globe={"page": "loaded", "reach": "ok", "age_s": 1}))
        assert "ขึ้นภาพมือค้างไว้แล้ว" in card.inner_text() and not page.visible("#globeOpen")
        # playing: stop, two taps
        page.redraw(_doc(real_order, globe={"page": "playing", "reach": "ok", "age_s": 1}))
        assert page.visible("#globeStop") and not page.visible("#globeOpen")
        page.page.click("#globeStop")
        assert not [b for p, b in page.sent if b == {"op": "stop"}]
        page.page.wait_for_timeout(450)
        page.page.click("#globeStop")
        page.page.wait_for_timeout(300)
        assert [b for p, b in page.sent if p == "/ceremony/globe-clip"][-1] == {"op": "stop"}
        # the laptop off: red, and a retry
        page.redraw(_doc(real_order, globe={"page": "loaded", "reach": "unreachable", "age_s": 40}))
        assert "ติดต่อโน้ตบุ๊กลูกโลกไม่ได้" in page.text("#globeBox") and page.visible("#globeOpen")
        assert "bad" in page.page.locator("#globeBox").get_attribute("class")
    finally:
        page.close()


def test_card_four_box_has_a_black_screen(real_order, chromium):  # noqa: F811
    """Owner 26 Nov ~15:10 "เพิ่มให้เปิดจอดำด้วยได้ไหม บางทีตอนยังไม่โชว์จะให้มันจอดำไว้": "จอดำ" (one tap, op black) beside
    the hand picture's button; never while it plays; the card says when it is black."""
    page = Page(chromium, _doc(real_order, globe={"page": "loaded", "reach": "ok", "age_s": 1}), width=360, mode=None)
    try:
        assert page.visible("#globeBlack") and not page.visible("#globeOpen")
        page.page.click("#globeBlack")                                 # the hand picture is up: two taps
        assert "แตะอีกครั้ง" in page.text("#globeBlack")
        assert not [b for p, b in page.sent if p == "/ceremony/globe-clip"]
        page.page.wait_for_timeout(450)
        page.page.click("#globeBlack")
        assert "สั่งจอดำแล้ว" in page.toast()
        assert [b for p, b in page.sent if p == "/ceremony/globe-clip"] == [{"op": "black"}]
        page.redraw(_doc(real_order, globe={"page": "black", "reach": "ok", "age_s": 1}))
        card = page.page.locator(".tile", has_text="มิกิวางมือแล้ว")
        assert "ลูกโลก: จอดำ" in card.inner_text() and "จอดำอยู่" in page.text("#globeBox")
        assert page.visible("#globeOpen") and page.text("#globeOpen") == "ขึ้นภาพมือค้างไว้"
        page.redraw(_doc(real_order, globe={"page": "playing", "reach": "ok", "age_s": 1}))
        assert not page.visible("#globeBlack")                          # never over the clip while it plays
        # an agent before v3 refuses it: said, with what to do
        page.redraw(_doc(real_order, globe={"page": "loaded", "reach": "ok", "age_s": 1}))
        page.clear_toast()
        page.posts["/ceremony/globe-clip"] = {"ok": False, "error": "refused", "error_th": "โน้ตบุ๊กลูกโลกไม่รับคำสั่ง"}
        page.redraw(_doc(real_order, globe={"page": "ended", "reach": "ok", "age_s": 1}))
        page.page.click("#globeBlack")                                 # nothing up to spoil: one tap
        assert "รุ่นเก่า" in page.toast()
    finally:
        page.close()


# ---- "เปิด/ปิดไฟทั้งหมด" ------------------------------------------------------------------------------------------------

def test_all_the_lights_on_or_off_two_taps_and_shown_while_one_is_off(real_order, chromium):  # noqa: F811
    """Owner 26 Nov ~15:30 "เปิด/ปิดไฟทั้งหมด" (after: card 1 with the lights already off -- turn them on first?)."""
    on = {"switches": [{"name_th": "เคาน์เตอร์", "state": "on", "age_s": 1}, {"name_th": "ไฟรอบๆ", "state": "on", "age_s": 1}]}
    page = Page(chromium, _doc(real_order, lights=on), width=360, mode=None)
    try:
        # all on, folded: no lights row (nothing to look at); open: only "ปิดไฟทั้งหมด"
        assert not page.visible("#lightsRow")
        page.page.click("#statusToggle")
        assert page.visible("#lightsOff") and not page.visible("#lightsOn")
        page.page.click("#statusToggle")
        # one off (card 1 ran -- the plan): folded, nothing pinned (review 26 Nov: the row covered the cards from card 1
        # on); open: the light and both buttons
        mixed = {"switches": [{"name_th": "เคาน์เตอร์", "state": "off", "age_s": 1}, {"name_th": "ไฟรอบๆ", "state": "on", "age_s": 1}]}
        page.redraw(_doc(real_order, lights=mixed))
        assert not page.visible("#lightsRow") and "สถานะปกติ" in page.text("#statusToggle")
        page.page.click("#statusToggle")
        assert "เคาน์เตอร์ ปิด" in page.text("#lightsRow") and page.visible("#lightsOn") and page.visible("#lightsOff")
        page.page.click("#lightsOn")
        assert "แตะอีกครั้ง" in page.text("#lightsOn")
        assert not [x for x, _ in page.sent if x == "/event/lights"]
        page.posts["/event/lights"] = {"ok": True, "want": "on", "done": 2, "of": 2}
        page.page.wait_for_timeout(450)
        page.page.click("#lightsOn")
        assert "เปิดไฟทั้งหมดแล้ว (2/2" in page.toast()
        assert [bd for x, bd in page.sent if x == "/event/lights"] == [{"want": "on"}]
        # a switch that did not confirm: said by name
        page.clear_toast()
        page.posts["/event/lights"] = {"ok": False, "want": "off", "done": 1, "of": 2, "error": "not_all",
                                       "error_th": "ไฟรอบๆ ไม่ยืนยันว่าปิดแล้ว — ดูที่ไฟ / แอป Shelly"}
        page.page.click("#lightsOff")
        page.page.wait_for_timeout(450)
        page.page.click("#lightsOff")
        assert "ปิดไฟไม่ครบ: ไฟรอบๆ ไม่ยืนยัน" in page.toast()
    finally:
        page.close()


def test_the_lights_endpoint_reads_back_every_switch(monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server, event_tour

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    targets = [("192.168.79.61", 0), ("192.168.79.62", 0)]
    monkeypatch.setattr(event_tour, "lights_switches", lambda: list(targets))
    monkeypatch.setattr(event_tour, "lights_names", lambda raw=None: {targets[0]: "เคาน์เตอร์", targets[1]: "ไฟรอบๆ"})
    sets, answer = [], {}

    def switch(ip, ch, on):                                          # never a real Shelly from a test
        sets.append((ip, ch, on))
        return {"ip": ip, "ch": ch, "state": answer.get(ip, "on" if on else "off")}

    monkeypatch.setattr(event_tour, "_switch", switch)
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/lights", json={"want": "dim"}).status_code == 400 and sets == []
        r = client.post("/event/lights", json={"want": "on"}).json()
        assert r["ok"] and r["done"] == 2 and r["of"] == 2 and sorted(sets) == sorted((i, c, True) for i, c in targets)
        answer["192.168.79.62"] = "failed"
        r = client.post("/event/lights", json={"want": "off"}).json()
        assert r["ok"] is False and r["done"] == 1 and "ไฟรอบๆ" in r["error_th"] and "เคาน์เตอร์" not in r["error_th"]
        # card 1 under way (its dark moment): "on" refused, nothing sent; "off" still goes
        monkeypatch.setattr(event_tour, "active", lambda: True)
        n = len(sets)
        r = client.post("/event/lights", json={"want": "on"}).json()
        assert r["ok"] is False and r["error"] == "card1_running" and len(sets) == n
        assert client.post("/event/lights", json={"want": "off"}).json()["done"] >= 1 and len(sets) > n
        monkeypatch.setattr(event_tour, "active", lambda: False)
        monkeypatch.setattr(event_tour, "lights_switches", lambda: [])
        r = client.post("/event/lights", json={"want": "on"}).json()
        assert r["ok"] is False and r["error"] == "no_lights"


def test_a_set_read_back_without_a_real_output_is_not_a_reading(monkeypatch):
    """Lights review 26 Nov: `bool(doc.get("output"))` read any JSON 200 as "off" -- confirmed for card 1 and "ok" for
    ปิดไฟทั้งหมด. Only a real boolean is a reading (as _read_switch / _probe)."""
    import io
    import urllib.request

    from app import event_tour

    bodies = []

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(url, timeout=None):                                     # never a real Shelly
        return R(b"{}" if "Set" in url else bodies.pop(0))

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    bodies.append(b'{"id": 0}')
    assert event_tour._switch("192.0.2.1", 0, False)["state"] == "sent"
    bodies.append(b'{"output": false}')
    assert event_tour._switch("192.0.2.1", 0, False)["state"] == "off"
    bodies.append(b'{"output": true}')
    assert event_tour._switch("192.0.2.1", 0, True)["state"] == "on"


def test_card_four_box_gives_the_screen_back(real_order, chromium):  # noqa: F811
    """Owner 26 Nov ~16:00 "เพิ่มปุ๋มออกด้วยกรณีต้องคืนจอให้คนอื่น": "ปิดหน้าคลิป (คืนจอ)", two taps, op close -- shown while a
    window is up, not when there is none."""
    page = Page(chromium, _doc(real_order, globe={"page": "not_open", "reach": "ok", "age_s": 1}), width=360, mode=None)
    try:
        assert not page.visible("#globeClose")
        page.redraw(_doc(real_order, globe={"page": "black", "reach": "ok", "age_s": 1}))
        assert page.visible("#globeClose")
        page.page.click("#globeClose")
        assert "แตะอีกครั้ง" in page.text("#globeClose")
        assert not [b for p, b in page.sent if p == "/ceremony/globe-clip"]
        page.page.wait_for_timeout(450)
        page.page.click("#globeClose")
        assert "ปิดหน้าคลิปแล้ว" in page.toast()
        assert [b for p, b in page.sent if p == "/ceremony/globe-clip"] == [{"op": "close"}]
    finally:
        page.close()


def test_card_view_asks_the_laptop_in_the_background_at_most_every_few_seconds(monkeypatch):
    from app import globe_clip

    assert globe_clip.card_view() is None                           # conftest: not set up
    monkeypatch.setattr(settings, "globe_agent_url", "http://globe.test:8777")
    monkeypatch.setattr(settings, "globe_agent_token", "k")
    asks = []

    async def fake_ask(action, args=None):
        asks.append(action)
        globe_clip.STATE.update(page="loaded", at=1.0, reach="ok")
        return {"ok": True, "page": "loaded"}

    monkeypatch.setattr(globe_clip, "_ask", fake_ask)
    globe_clip.reset()

    async def run():
        first = globe_clip.card_view()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        second = globe_clip.card_view()                               # within STATUS_EVERY_S: no second ask
        await asyncio.sleep(0)
        return first, second

    try:
        first, second = _run(run())
        assert first["page"] is None and second["page"] == "loaded" and second["reach"] == "ok"
        assert asks == ["globe_status"]
        assert globe_clip.card_view()["page"] == "loaded"             # no loop here: no ask, the last word
        assert asks == ["globe_status"]
    finally:
        globe_clip.reset()


def test_an_unreachable_laptop_is_said_without_a_log_row_per_ask(monkeypatch):
    from app import globe_clip, turnlog

    monkeypatch.setattr(settings, "globe_agent_url", "http://127.0.0.1:9")    # nothing listens
    monkeypatch.setattr(settings, "globe_agent_token", "k")
    monkeypatch.setattr(globe_clip, "REQUEST_TIMEOUT_S", 1.0)
    rows = []
    monkeypatch.setattr(turnlog, "record", lambda *a, **k: rows.append((a, k)))
    globe_clip.reset()

    async def run():
        globe_clip.card_view()
        await globe_clip._POLL["task"]
        return globe_clip.card_view()

    try:
        view = _run(run())
        assert view["reach"] == "unreachable" and rows == []
    finally:
        globe_clip.reset()


def test_the_ceremony_state_carries_card_fours_line(monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server, globe_clip

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert "globe" not in client.get("/ceremony/state").json()             # not set up
        monkeypatch.setattr(globe_clip, "card_view", lambda: {"page": "loaded", "reach": "ok", "age_s": 2.0})
        assert client.get("/ceremony/state").json()["globe"] == {"page": "loaded", "reach": "ok", "age_s": 2.0}


def test_eight_loop_clips_fit_a_phone_two_to_a_row(real_order, chromium):  # noqa: F811
    """Owner 27 Nov, phone screenshot: "ทำไมลิ้งการ์ดเล็กลง ทำให้มัน responce และตรงลูกโลกก็เอาลงไป แบบนี้แทบไม่เห็นเลย" -- the
    globe laptop listed eight loop clips, they sat in one row past the screen's edge, and a page wider than the phone makes
    the phone shrink ALL of it. Now: two to a row, long ids wrap, and nothing is wider than the phone."""
    ids = ["1119", "emma_tour", "logo_inside", "mission_embassy_world", "robot_head", "robot_head_cute", "stars",
           "stars_logo_spin"]
    loops = [{"id": i, "label": i} for i in ids]
    page = Page(chromium, _doc(real_order, globe={"page": "ended", "reach": "ok", "age_s": 1, "loops": loops}), width=360,
                mode="cards")
    try:
        assert page.visible("#globeLoops")
        assert page.page.evaluate("document.documentElement.scrollWidth") <= 360
        boxes = page.page.evaluate("""() => Array.from(document.querySelectorAll('#globeLoops button')).map(b => {
            const r = b.getBoundingClientRect(); return [r.left, r.right, r.top, r.height, b.scrollWidth <= b.clientWidth + 1]; })""")
        assert len(boxes) == 8
        assert len({round(b[2]) for b in boxes}) == 4                     # two to a row: four rows
        assert all(b[1] <= 360 and b[0] >= 0 and b[3] >= 44 and b[4] for b in boxes), boxes
    finally:
        page.close()


if __name__ == "__main__":                                              # pragma: no cover
    pytest.main([__file__, "-q"])


def test_card_four_box_offers_the_loop_clips(real_order, chromium):  # noqa: F811
    """Owner 26 Nov ~21:10 "ตอนโชว์เสร็จอาจจะเปิดคลิปพวกนี้รันระหว่างนั้นยาวๆ ในการ์ดก็ให้กดสามารถเลือกว่าจะโชว์อันไหนด้วย": one
    button per loop the laptop lists (none from an older agent), two taps, op loop + its id; the one going round is filled
    and named on card 4."""
    loops = [{"id": "robot_head", "label": "หน้าหุ่น Emma"}, {"id": "stars", "label": "ดวงดาว"}]
    page = Page(chromium, _doc(real_order, globe={"page": "ended", "reach": "ok", "age_s": 1, "loops": []}), width=360,
                mode=None)
    try:
        assert page.visible("#globeBox") and not page.visible("#globeLoops")       # an agent before v6: no buttons
        page.redraw(_doc(real_order, globe={"page": "ended", "reach": "ok", "age_s": 1, "loops": loops}))
        assert page.visible("#globeLoops")
        buttons = page.page.locator("#globeLoops button")
        assert buttons.count() == 2 and buttons.nth(0).inner_text() == "วน: หน้าหุ่น Emma"
        buttons.nth(1).click()
        assert "แตะอีกครั้ง" in buttons.nth(1).inner_text()
        assert not [b for p, b in page.sent if p == "/ceremony/globe-clip"]
        page.page.wait_for_timeout(450)
        buttons.nth(1).click()
        page.page.wait_for_timeout(300)
        assert [b for p, b in page.sent if p == "/ceremony/globe-clip"] == [{"op": "loop", "name": "stars"}]
        assert "ดวงดาว" in page.toast()
        page.redraw(_doc(real_order, globe={"page": "looping", "loop": "stars", "reach": "ok", "age_s": 1,
                                            "loops": loops}))
        card = page.page.locator(".tile", has_text="มิกิวางมือแล้ว")
        assert "วนคลิป ดวงดาว" in card.inner_text() and "ดวงดาว" in page.text("#globeText")
        assert "วนอยู่" in buttons.nth(1).inner_text() and buttons.nth(1).is_disabled()
        assert page.visible("#globeOpen") and page.text("#globeOpen") == "ขึ้นภาพมือค้างไว้"
        # the laptop off: no loop buttons to press into nothing
        page.redraw(_doc(real_order, globe={"page": "looping", "loop": "stars", "reach": "unreachable", "age_s": 30,
                                            "loops": loops}))
        assert not page.visible("#globeLoops")
    finally:
        page.close()
