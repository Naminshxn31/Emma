"""Card 1 closes the lobby curtain first (owner 26 Nov ~16:35: "การ์ด 1 ต้องปิดม่าน รอให้ปิดเสร็จก็ดับไฟแล้วค่อยเริ่มต่อจากนั้น
เลย") -- CARD1_CURTAIN_CLOSE_S > 0: the close sent through the venue's Broadlink (its own Config, enabled for that one
command: VENUE_DEVICES stays off), that long waited, THEN the lights and the music. Nothing went out = card 1 does not start
(the box still armed); pressed again within CURTAIN_SKIP_S = without the curtain. And the venue's hub found by its MAC when
its address changed / said when the BroadLink app has it locked (owner: "เข้าไปหน้าหลังบ้านเพื่อแก้ไม่ได้")."""
from __future__ import annotations

import asyncio
import time

import pytest

from app import event_order, event_tour, venue_devices
from app.config import settings
from tests.test_card1_lights import _fake, _red_stop, _rows   # noqa: F401
from tests.test_ceremony_opening import _mark, _polls, _run, _until, stage  # noqa: F401 -- `stage`: the fixture
from tests.test_event_order_page import chromium  # noqa: F401 -- the fixture
from tests.test_ceremony_cards import real_order  # noqa: F401 -- the fixture


@pytest.fixture
def curtain(monkeypatch):
    """The venue's curtain as card 1 sees it: every run() recorded (never a real hub), its answer settable."""
    box = {"calls": [], "answer": {"ok": True, "hardware": "sent", "error": None}, "at": []}

    async def run(device_id, action, *, by="staff", cfg=None):
        box["calls"].append((device_id, action, by, bool(cfg and cfg.enabled)))
        box["at"].append(time.monotonic())
        return dict(box["answer"], device=device_id, action=action)

    monkeypatch.setattr(venue_devices, "run", run)
    monkeypatch.setattr(settings, "card1_curtain_close_s", 0.4)
    monkeypatch.setattr(settings, "card1_curtain", "lobby_curtain_left:close,lobby_curtain_right:close")
    monkeypatch.setattr(settings, "venue_devices", False)            # VENUE_DEVICES stays off: card 1's own Config
    event_tour._CURTAIN["failed_at"] = None
    yield box
    event_tour._CURTAIN["failed_at"] = None


def test_off_by_default_nothing_is_sent():
    assert settings.card1_curtain_close_s == 0.0
    assert asyncio.run(event_tour._curtain_send()) is None


def test_the_curtain_closes_first_and_the_music_waits_for_it(stage, curtain, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)
    from app import ceremony_reveal

    stub, t = ceremony_reveal.start, {}

    async def start():
        t["start"] = time.monotonic()
        return await stub()

    monkeypatch.setattr(ceremony_reveal, "start", start)

    async def watch(b):
        assert await _until(lambda: any(e[0] == "walk" for e in b["log"]))
        await _red_stop()

    _run(box, then=watch)
    assert box["press"]["ok"], box["press"]
    # both curtains (each its own RF code), enabled for these commands only
    assert curtain["calls"] == [("lobby_curtain_left", "close", "card1", True), ("lobby_curtain_right", "close", "card1", True)]
    assert t["start"] - curtain["at"][-1] >= 0.38                    # the curtain's time waited before the music
    got = [kw for ev, kw in rows if ev == "event_tour" and kw.get("phase") == "curtain"]
    assert [r["device"] for r in got] == ["lobby_curtain_left", "lobby_curtain_right"]
    assert all(r["hardware"] == "sent" and r["wait_s"] == 0.4 for r in got)


def test_nothing_went_out_card_1_does_not_start_and_the_next_press_goes_without(stage, curtain):
    box = stage
    curtain["answer"] = {"ok": False, "hardware": "failed", "error": "hub_locked",
                         "error_th": venue_devices.ERRORS_TH["hub_locked"]}

    async def press():
        poll = asyncio.create_task(_polls(box))
        try:
            return await event_order.press(1, 1)
        finally:
            poll.cancel()

    out = asyncio.run(press())
    assert out["ok"] is False and out["error"] == "curtain_failed" and "Lock device" in out["error_th"]
    assert ("reveal", "start") not in box["log"] and not [e for e in box["log"] if e[0] == "walk"]
    assert event_tour.STATE["phase"] is None or event_tour.STATE["ended"] is not None or not event_tour.active()
    # again (staff closed it by hand): without the curtain, nothing sent
    n = len(curtain["calls"])
    skipped = asyncio.run(event_tour._curtain_send())
    assert skipped["ok"] and skipped["wait_s"] == 0.0 and len(curtain["calls"]) == n
    curtain["answer"] = {"ok": True, "hardware": "sent", "error": None}
    assert asyncio.run(event_tour._curtain_send())["wait_s"] == 0.4    # only once: the next press sends again


def test_a_red_stop_while_the_curtain_closes_starts_no_music_and_no_walk(stage, curtain, monkeypatch):
    box = stage
    monkeypatch.setattr(settings, "card1_curtain_close_s", 5.0)

    async def go():
        poll = asyncio.create_task(_polls(box))
        try:
            press = asyncio.create_task(event_order.press(1, 1))
            assert await _until(lambda: bool(curtain["calls"]))
            await asyncio.sleep(0.3)
            assert event_tour.STATE["phase"] == "curtain"
            await _red_stop()
            box["press"] = await press
            await asyncio.sleep(0.3)
        finally:
            poll.cancel()

    asyncio.run(go())
    assert box["press"]["ok"] is False and box["press"]["error"] == "staff", box["press"]
    assert ("reveal", "start") not in box["log"] and not [e for e in box["log"] if e[0] in ("walk", "light")]
    assert _mark()["state"] == "failed"


def test_the_debuts_hold_counts_from_after_the_curtain(stage, curtain, monkeypatch):
    """condo-voice-75's check: a clock started by the press must not run out in the curtain's wait -- the hold (DEBUT_HOLD_S,
    shortened here below the wait) is given again when the curtain is closed: the debut still starts and walks out."""
    box = stage
    monkeypatch.setattr(event_tour, "DEBUT_HOLD_S", 0.8)
    monkeypatch.setattr(settings, "card1_curtain_close_s", 0.6)
    seen = {}

    async def watch(b):
        # the press answered right after the curtain (+ the reveal's start): the hold is the curtain's end + 0.8 s, not the
        # press + 0.8 s (that one ran out 0.2 s after the curtain closed) -- card 1 is still the running card
        await asyncio.sleep(0.4)
        seen["active"] = event_tour.active()
        await _red_stop()

    _run(box, then=watch)
    assert box["press"]["ok"], box["press"]
    assert ("reveal", "start") in box["log"] and seen["active"] is True


def test_unknown_may_have_gone_out_so_it_is_waited_and_said(curtain):
    curtain["answer"] = {"ok": False, "hardware": "unknown", "error": "no_ack"}
    out = asyncio.run(event_tour._curtain_send())
    assert out["ok"] and out["wait_s"] == 0.4 and "ดูม่าน" in out["note_th"]


# ---- the hub by its MAC / locked ---------------------------------------------------------------------------------------

class _Dev:
    def __init__(self, host, mac, locked=False, auth_ok=True):
        self.host, self.mac, self.is_locked, self._ok, self.timeout = (host, 80), mac, locked, auth_ok, 1

    def auth(self):
        if not self._ok:
            raise OSError("auth")


def _cfg(mac="aabbccddeeff"):
    return venue_devices.Config(enabled=True, dry_run=False, devices_file="", codes_file="", hub_host="192.0.2.17",
                                hub_mac=mac, hub_devtype="0x520b", http_base="", http_token="", timeout_s=8.0)


def test_a_hub_that_moved_is_found_by_its_mac_and_remembered(monkeypatch):
    import broadlink

    monkeypatch.setattr(venue_devices, "_FOUND", {})
    monkeypatch.setattr(venue_devices, "_sleep", lambda s: None)
    tried = []

    def gendevice(devtype, host, mac):
        tried.append(host[0])
        return _Dev(host[0], mac, auth_ok=host[0] == "192.0.2.44")

    monkeypatch.setattr(broadlink, "gendevice", gendevice)
    monkeypatch.setattr(broadlink, "discover", lambda timeout=None, **k: [_Dev("192.0.2.99", bytes.fromhex("010203040506")),
                                                                          _Dev("192.0.2.44", bytes.fromhex("aabbccddeeff"))])
    hub = venue_devices._hub(_cfg())
    assert hub is not None and hub.host[0] == "192.0.2.44"               # the one with ITS mac, never the other box
    assert venue_devices._FOUND["host"] == "192.0.2.44"
    tried.clear()
    assert venue_devices._hub(_cfg()).host[0] == "192.0.2.44" and tried == ["192.0.2.44"]   # remembered: asked first


def test_a_hub_locked_in_its_app_is_said(monkeypatch):
    import broadlink

    monkeypatch.setattr(venue_devices, "_FOUND", {})
    monkeypatch.setattr(venue_devices, "_sleep", lambda s: None)
    monkeypatch.setattr(broadlink, "gendevice", lambda devtype, host, mac: _Dev(host[0], mac, auth_ok=False))
    monkeypatch.setattr(broadlink, "discover", lambda timeout=None, **k: [_Dev("192.0.2.17", bytes.fromhex("aabbccddeeff"),
                                                                              locked=True)])
    assert venue_devices._hub(_cfg()) is None and venue_devices._HUB_WHY["why"] == "locked"
    dev = venue_devices.Device(id="lobby_curtains", name_th="ม่าน", kind="curtains", adapter="broadlink",
                               codes={"close": "c"}, repeat=1) if hasattr(venue_devices, "Device") else None
    if dev is not None:
        monkeypatch.setattr(venue_devices, "load_codes", lambda cfg: {"c": "00"})
        assert venue_devices._send_broadlink(dev, "close", _cfg())["error"] == "hub_locked"


# ---- the cards page's curtain buttons (owner 26 Nov ~17:51 "อยากได้ปุ่มเปิด/ปิดม่านบนหน้าคุมด้วย") ------------------------------

def test_curtains_now_sends_both_and_remembers_the_last(curtain):
    out = asyncio.run(event_tour.curtains_now("open", by="staff"))
    assert out["ok"] and out["done"] == 2 and [c[:2] for c in curtain["calls"]] == [("lobby_curtain_left", "open"),
                                                                                  ("lobby_curtain_right", "open")]
    assert all(c[3] for c in curtain["calls"])                          # enabled for these, VENUE_DEVICES off
    assert event_tour._CURTAINS_LAST["want"] == "open" and event_tour._CURTAINS_LAST["ok"]
    curtain["answer"] = {"ok": False, "hardware": "failed", "error": "hub_unreachable", "error_th": "ติดต่อไม่ได้"}
    out = asyncio.run(event_tour.curtains_now("close"))
    assert out["ok"] is False and out["done"] == 0
    assert asyncio.run(event_tour.curtains_now("dim"))["ok"] is False


def test_the_curtains_endpoint(curtain, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    monkeypatch.setattr(event_tour, "curtains_ready", lambda: True)
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/curtains", json={"want": "half"}).status_code == 400
        assert client.post("/event/curtains", json={"want": "close"}).json()["ok"] is True
        monkeypatch.setattr(event_tour, "active", lambda: True)          # card 1's curtain / dark moment
        n = len(curtain["calls"])
        r = client.post("/event/curtains", json={"want": "open"}).json()
        assert r["ok"] is False and r["error"] == "card1_running" and len(curtain["calls"]) == n
        monkeypatch.setattr(event_tour, "active", lambda: False)
        monkeypatch.setattr(event_tour, "curtains_ready", lambda: False)
        assert client.post("/event/curtains", json={"want": "open"}).json()["error"] == "no_curtains"
        assert "curtains" not in client.get("/ceremony/state").json()     # no buttons where it cannot send
        monkeypatch.setattr(event_tour, "curtains_ready", lambda: True)
        assert client.get("/ceremony/state").json()["curtains"]["last"]["want"] == "close"


def test_the_curtain_row_is_in_the_open_view_and_takes_two_taps(curtain, real_order, chromium):  # noqa: F811
    from tests.test_ceremony_cards import _ready
    from tests.test_event_order_page import Page, _state

    doc = _state(_ready(real_order))
    page = Page(chromium, doc, width=360, mode=None)
    try:
        assert not page.visible("#curtainRow")                          # no `curtains`: no row
        doc2 = dict(doc, curtains={"last": None})
        page.redraw(doc2)
        assert not page.visible("#curtainRow")                          # folded: not shown
        page.page.click("#statusToggle")
        assert page.visible("#curtainRow") and "ยังไม่ได้สั่ง" in page.text("#curtainRow")
        page.page.click("#curtainClose")
        assert "แตะอีกครั้ง" in page.text("#curtainClose") and not [b for p_, b in page.sent if p_ == "/event/curtains"]
        page.page.wait_for_timeout(450)
        page.posts["/event/curtains"] = {"ok": True, "want": "close", "done": 2, "of": 2}
        page.page.click("#curtainClose")
        assert "สั่งปิดม่านทั้งสองข้างแล้ว" in page.toast()
        assert [b for p_, b in page.sent if p_ == "/event/curtains"] == [{"want": "close"}]
    finally:
        page.close()
