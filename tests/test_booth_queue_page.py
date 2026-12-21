"""The phones' queue in a real Chromium against the real booth app (owner, 29-30 Nov 2026: "พอคนกดแสกนหน้า ก็ให้ตู้กลับไป
หน้าแรกแล้วเริ่มอีกคนได้เลย ... พอมี 2 เครื่องหนึ่งกด ก็แสกน แสกนเสร็จก็ขึ้น qr ในมือถือเลย"): two guests agree at the booth
and the booth goes back to check-in each time (#booth=queued); two staff phones take them in order, show the registered
name, scan, set the nickname, save, and show the guest's own pass QR (read back off the phone's screen); "not them"
puts a guest back first, "guest left" drops them. Switch off, or no phone online = today's booth. And the check-in
kiosk itself (embassy-world-agent-preview/kiosk.js): the pass link in the hand-over's body, and no pass on #booth=queued.

As in test_booth_phone_page.py: both phone listeners on loopback, the phone contexts ignore certificate errors, the
face model stood in for (`judged`). NOT CHECKED anywhere: a real phone (Safari's camera, its keyboard for Thai), the
check-in site live, and a guest's phone reading the QR from a staff phone's real screen.
"""
from __future__ import annotations

import importlib.util
import ipaddress
import json
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cv2
import numpy as np
import pytest

from app import booth_phone, consent, enrollment
from tests.test_booth_keyboard import chromium  # noqa: F401 -- the module-scoped browser fixture
from tests.test_booth_phone import judged, notice, store  # noqa: F401 -- fixtures
from tests.test_booth_phone_page import Phone
from tests.test_booth_queue import CHECKIN, V4, make, on, pass_for  # noqa: F401 -- fixtures and helpers

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT.parent / "embassy-world-agent-preview"


def _app():
    spec = importlib.util.spec_from_file_location("booth_app_queue_page", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def live(store, on, judged, monkeypatch):  # noqa: F811
    pytest.importorskip("cryptography", reason="cryptography not installed: the phones' queue pages are NOT checked")
    monkeypatch.setattr(booth_phone, "CLIENT_NETS", booth_phone.CLIENT_NETS + (ipaddress.ip_network("127.0.0.0/8"),))
    monkeypatch.setattr(enrollment, "hold_ms", lambda step: 40)            # the hold is the booth's; short for a test
    from app import voice

    monkeypatch.setattr(voice, "cached", lambda text: None)
    mod = _app()
    b = make(store)
    monkeypatch.setattr(mod, "BOOTH", b)

    class Quiet(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass

    httpd = Quiet(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    out = booth_phone.serve(b, folder=store / "screen", host="127.0.0.1", port=0, ca_port=0, ips=["127.0.0.1"])
    assert out["on"] is True, out
    yield b, "http://127.0.0.1:%d/" % httpd.server_address[1], out
    booth_phone.shutdown()
    httpd.shutdown()
    httpd.server_close()


class BoothScreen:
    """The booth's own screen (1080 x 1920, portrait), handed guests by check-in; check-in itself is a stand-in page
    that records how each guest came back (#booth=...)."""

    def __init__(self, browser, url):
        self.url = url
        self.ctx = browser.new_context(viewport={"width": 1080, "height": 1920}, has_touch=True,
                                       permissions=["camera"])
        self.ctx.add_init_script("Object.defineProperty(window, 'speechSynthesis', {value: undefined});")
        self.ctx.route(CHECKIN + "**", lambda route: route.fulfill(status=200, content_type="text/html",
                                                                    body="<!doctype html><title>check-in</title>"))
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(15000)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def guest(self, b, name, link):
        """Check-in hands a guest over (name and pass link in the form body: here the booth's own method) and they
        agree on the notice."""
        b.hand_over(name, link)
        self.page.goto(self.url + "#handoff")
        self.page.locator("#sNotice.on").wait_for()
        self.page.locator("#yes").tap()

    def close(self):
        self.ctx.close()


def _qr_on_screen(page) -> str:
    """What a guest's phone camera would read off the staff phone's screen: the #passQr element, as drawn."""
    png = page.locator("#passQr").screenshot()
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    return cv2.QRCodeDetector().detectAndDecode(img)[0]


def _count(phone) -> str:
    return phone.page.locator("#queueCount b").text_content()


@pytest.mark.timeout(150)
def test_two_guests_agree_the_booth_goes_on_and_two_phones_scan_name_and_show_their_passes(chromium, live):  # noqa: F811
    b, url, out = live
    screen = BoothScreen(chromium, url)
    p1 = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    p2 = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    try:
        p1.page.locator("#queueBox:not([hidden])").wait_for()
        assert _count(p1) == "0" and p1.page.locator("#takeBtn").is_disabled()
        # Guest one agrees: "a staff member will scan your face", then check-in -- told "queued", no pass there.
        screen.guest(b, "Guest One", pass_for("tokAAAA1111"))
        screen.page.locator("#sQueued.on").wait_for()
        assert screen.page.locator("#sQueued h1 .l1").text_content() == "A staff member will scan your face"
        assert screen.page.locator("#sQueued h1 .l2").text_content() == "เชิญเจ้าหน้าที่สแกนหน้าค่ะ"
        screen.page.wait_for_url(CHECKIN + "#booth=queued", timeout=8000)
        assert b.consented_scan() is None                               # the booth is free for the next guest
        screen.guest(b, "Guest Two", pass_for("tokBBBB2222"))
        screen.page.wait_for_url(CHECKIN + "#booth=queued", timeout=8000)
        # The phones: how many wait, never who; each takes the oldest, and sees that guest's registered name.
        p1.page.locator("#queueCount b:text-is('2')").wait_for()
        p1.page.locator("#takeBtn").tap()
        p1.page.locator("#vGuest.on").wait_for()
        assert p1.page.locator("#guestName").text_content() == "คุณ Guest One"
        p2.page.locator("#queueCount b:text-is('1')").wait_for()
        p2.page.locator("#takeBtn").tap()
        p2.page.locator("#vGuest.on").wait_for()
        assert p2.page.locator("#guestName").text_content() == "คุณ Guest Two"
        # Phone one scans its guest: every pose in THAT guest's scan, then the name, prefilled with the registered one.
        p1.page.locator("#guestScan").tap()
        p1.page.locator("#vScan.on").wait_for()
        assert p1.page.locator("#scanBooth .l1").text_content() == "พักไว้ก่อน — คืนเข้าคิว"
        p1.page.locator("#vName.on").wait_for(timeout=40000)
        assert p1.page.locator("#nick").input_value() == "Guest One"
        assert "Guest One" in p1.page.locator("#nickReg").text_content()
        p1.page.locator("#nick").fill("a..b")                            # the booth's own name rules, said here
        p1.page.locator("#nickSave").tap()
        p1.page.locator("#nickWhy .l1:not(:empty)").wait_for()
        assert p1.page.locator("#vName.on").count() == 1
        p1.page.locator("#nick").fill("Ann")
        p1.page.locator("#nickSave").tap()
        p1.page.locator("#vPass.on").wait_for()
        assert _qr_on_screen(p1.page) == pass_for("tokAAAA1111")         # Guest One's own pass, off the screen
        assert "Ann" in p1.page.locator("#passSaid").text_content()
        record = consent.load()["Ann"]
        assert record["consent_version"] == V4 and b.outbox.pending() == 1   # the booth's own save, to the robot
        # Phone two: not them / not here yet -> back first in line; taken again; then the guest left.
        p2.page.locator("#guestBack").tap()
        p2.page.locator("#vIdle.on").wait_for()
        assert "คืนแขกเข้าคิวแล้ว" in p2.page.locator("#queueSay").text_content()
        p2.page.locator("#queueCount b:text-is('1')").wait_for()
        p2.page.locator("#takeBtn").tap()
        p2.page.locator("#vGuest.on").wait_for()
        assert p2.page.locator("#guestName").text_content() == "คุณ Guest Two"
        p2.page.locator("#guestDrop").tap()
        assert p2.page.locator("#vGuest.on").count() == 1                # one tap only arms it
        p2.page.locator("#guestDrop").tap()
        p2.page.locator("#vIdle.on").wait_for()
        p2.page.locator("#queueCount b:text-is('0')").wait_for()
        # Done: the QR leaves the phone's screen, and the booth forgets the link.
        p1.page.locator("#passDone").tap()
        p1.page.locator("#vIdle.on").wait_for()
        assert p1.page.locator("#passQr svg").count() == 0 and booth_phone.DESK.queue._rows == []
        # v4: "the phone keeps neither your name nor your pass" -- not in a hidden view either (review 30 Nov)
        for phone in (p1, p2):
            assert phone.page.evaluate("""() => [document.getElementById('guestName').textContent,
                document.getElementById('nick').value, document.getElementById('nickReg').textContent]""") == ["", "", ""]
        # Nothing of a pass link as text ever reached a phone, and a phone keeps nothing.
        for phone in (p1, p2):
            assert not any("pass.html" in json.dumps(doc) for _p, doc in phone.replies)
            assert phone.page.evaluate("Object.keys(localStorage)") == ["emma-booth-phone"]
            assert set(phone.page.evaluate("Object.keys(sessionStorage)")) <= {"lang"}
        assert not any("Guest Two" in json.dumps(doc, ensure_ascii=False) for _p, doc in p1.replies)
        assert screen.errors == [] and p1.errors == [] and p2.errors == []
    finally:
        p1.close()
        p2.close()
        screen.close()


def test_a_reloaded_phone_picks_up_its_own_guest_and_never_the_next(chromium, live):  # noqa: F811
    b, url, out = live
    screen = BoothScreen(chromium, url)
    p1 = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    try:
        screen.guest(b, "Guest One", pass_for("tokAAAA1111"))
        screen.page.wait_for_url(CHECKIN + "#booth=queued", timeout=8000)
        screen.guest(b, "Guest Two", pass_for("tokBBBB2222"))
        screen.page.wait_for_url(CHECKIN + "#booth=queued", timeout=8000)
        p1.page.locator("#queueCount b:text-is('2')").wait_for()
        p1.page.locator("#takeBtn").tap()
        p1.page.locator("#vGuest.on").wait_for()
        p1.page.reload()
        p1.page.locator("#vGuest.on").wait_for()
        assert p1.page.locator("#guestName").text_content() == "คุณ Guest One"
        assert booth_phone.DESK.queue.summary() == {"on": True, "waiting": 1, "with_phone": 1}
        assert p1.errors == []
    finally:
        p1.close()
        screen.close()


def test_use_the_booth_camera_on_the_queued_screen_is_todays_scan(chromium, live):  # noqa: F811
    b, url, out = live
    screen = BoothScreen(chromium, url)
    p1 = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    try:
        screen.guest(b, "Guest One", pass_for("tokAAAA1111"))
        screen.page.locator("#sQueued.on").wait_for()
        screen.page.locator("#queuedBooth").tap()
        screen.page.locator("#sTips.on").wait_for()
        screen.page.wait_for_timeout(4500)                               # past the queued screen's own 4 s
        assert screen.page.locator("#sTips.on").count() == 1 and "#booth" not in screen.page.url
        assert b.consented_scan() is not None and booth_phone.DESK.queue.summary()["waiting"] == 0
        assert screen.errors == []
    finally:
        p1.close()
        screen.close()


def test_no_phone_online_is_todays_booth(chromium, live):  # noqa: F811
    b, url, _out = live
    screen = BoothScreen(chromium, url)
    try:
        screen.guest(b, "Guest One", pass_for("tokAAAA1111"))
        screen.page.locator("#sTips.on").wait_for()
        assert screen.page.locator("#sQueued.on").count() == 0 and b.consented_scan() is not None
        assert screen.errors == []
    finally:
        screen.close()


def test_switch_off_the_booth_rings_the_phone_as_today_and_the_phone_shows_no_queue(chromium, live, monkeypatch):  # noqa: F811
    b, url, out = live
    monkeypatch.delenv("BOOTH_PHONE_QUEUE")
    screen = BoothScreen(chromium, url)
    p1 = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    try:
        p1.page.wait_for_timeout(1700)                                   # a poll or two
        assert p1.page.locator("#queueBox").is_hidden()
        screen.guest(b, "Guest One", pass_for("tokAAAA1111"))
        screen.page.locator("#sPhone.on").wait_for()                     # today's: the phone rings for this guest
        p1.page.locator("#vRing.on").wait_for()
        assert screen.page.locator("#sQueued.on").count() == 0
        assert all(set(doc) <= {"ok", "job"} for path, doc in p1.replies if path.startswith("poll"))
        assert screen.errors == [] and p1.errors == []
    finally:
        p1.close()
        screen.close()


@pytest.mark.parametrize("lang", ["en", "th"])
def test_the_queued_screen_is_in_a_standing_hands_reach(chromium, lang):  # noqa: F811
    """docs 0.1.2: every button between the reach lines, the white one no lower than 56 %, no words below the band,
    and its one button by the row rule (under its plate, the size of every other, centred) -- as every screen."""
    from tests.test_booth_reach import BASE as REACH, Booth as Reach, _page_html, _says

    seen = {}
    b = Reach(chromium, _page_html())
    p = b.page
    try:
        _says(b, "/phone/offer", {"ok": True, "phone": True, "queued": True, "guest": "g1", "waiting": 1})
        p.goto(REACH)
        p.wait_for_timeout(300)
        if lang == "th":
            p.locator('#langs [data-lang="th"]').tap()
        p.locator("#begin").tap()
        p.locator("#sNotice.on").wait_for()
        p.locator("#yes").tap()
        p.locator("#sQueued.on").wait_for()
        b.check("queued", seen)
        b.row_rules("queued")
        assert p.locator("#progress li.on").count() == 1 and "2" in p.locator("#progress li.on b").text_content()
    finally:
        b.close()
    assert seen == {"queued": True}


# ---- the check-in kiosk (embassy-world-agent-preview) ------------------------------------------------------------

SITE = "https://checkin.example.test/"
GUEST = {"name": "Malee", "surname": "Test", "agent": "Agency", "passNo": "EW-0001", "token": "tok12345678",
         "arrived": True, "checkedInAt": "10:00", "tel": "081-234-xxxx", "source": "Invited"}
#: api.js stood in for: a signed-in staff account, one guest by phone number, the site's own pass links.
API_STUB = """
window.EWApi = { ready: true, eventId: 'ev', badge: function () {},
  auth: { hasSession: function () { return Promise.resolve(true); },
          me: function () { return Promise.resolve({ role: 'staff', name: 'Staff', email: 's@example.test' }); },
          signIn: function () { return Promise.reject({ code: 'bad_login' }); },
          signOut: function () { return Promise.resolve(); } },
  post: function (p) {
    if (p.action === 'ping') return Promise.resolve({ stats: { arrived: 0, total: 1, walkin: 0 } });
    if (p.action === 'lookup') return Promise.resolve({ guests: [%s] });
    return Promise.resolve({}); },
  passUrl: function (t) { return '%spass.html#t=' + encodeURIComponent(t); },
  siteBase: function () { return '%s'; },
  limitTel: function () {}, formatTel: function (d) { return d; }, displayTel: function (d) { return d; },
  maskTel: function (d) { return d; }, plausibleTel: function () { return true; },
  validTel: function (d) { return /^0\\d{9}$/.test(String(d || '')); },
  digits: function (s) { return String(s || '').replace(/\\D/g, ''); } };
""" % (json.dumps(GUEST), SITE, SITE)


def _kiosk(browser, js: Path):
    """kiosk.html from the check-in site's folder, with `js` as its kiosk.js; the booth on 127.0.0.1:8771 answers
    /status and records the hand-over (never reached: routed)."""
    ctx = browser.new_context(viewport={"width": 1080, "height": 1920}, permissions=["camera"])
    ctx.add_init_script("try { localStorage.setItem('ew-kiosk-face', '1'); } catch (e) {}")
    # The staff granted "local network access" once in SETUP (docs 0.0 step 2): granted here -- under both names
    # (kiosk.js asks Chrome 145+'s "loopback-network" first since 7 Dec; a Chromium that knows it said "prompt").
    ctx.add_init_script("""(() => { const q = navigator.permissions && navigator.permissions.query.bind(navigator.permissions);
      if (q) navigator.permissions.query = (d) => d && (d.name === 'local-network-access' || d.name === 'loopback-network')
        ? Promise.resolve({ state: 'granted' }) : q(d); })();""")
    handoffs = []

    def site(route):
        path = urlsplit(route.request.url).path.lstrip("/") or "kiosk.html"
        if path == "assets/js/api.js":
            return route.fulfill(status=200, content_type="application/javascript", body=API_STUB)
        if path in ("assets/js/config.js", "assets/js/vendor/supabase.js", "assets/js/scanner.js",
                    "assets/js/nebula.js", "assets/js/space.js"):
            return route.fulfill(status=200, content_type="application/javascript", body="")
        file = js if path == "assets/js/kiosk.js" else WEB / path
        if not file.is_file():
            return route.fulfill(status=404, body="")
        kind = {".html": "text/html; charset=utf-8", ".js": "application/javascript", ".css": "text/css"}.get(
            file.suffix, "application/octet-stream")
        return route.fulfill(status=200, content_type=kind, body=file.read_bytes())

    def booth(route):
        if route.request.url.endswith("/handoff"):
            handoffs.append((route.request.url, route.request.post_data or ""))
            return route.fulfill(status=200, content_type="text/html", body="<!doctype html><title>booth</title>")
        return route.fulfill(status=200, content_type="application/json", body="{}")

    ctx.route(SITE + "**", site)
    ctx.route("http://127.0.0.1:8771/**", booth)
    page = ctx.new_page()
    page.set_default_timeout(15000)
    return ctx, page, handoffs


def _to_the_booth(page):
    page.goto(SITE + "kiosk.html")
    page.locator("#s-home:not([hidden])").wait_for()
    for k in "0812345678":
        page.locator("#pad [data-k='%s']" % k).click()
    page.locator("#findBtn").click()
    page.locator("#s-found:not([hidden])").wait_for()
    page.locator("#confirmBtn").click()
    page.locator("#s-face:not([hidden])").wait_for()
    page.locator("#faceBtn").click()
    page.wait_for_url("http://127.0.0.1:8771/handoff")


@pytest.mark.skipif(not (WEB / "assets" / "js" / "kiosk.js").is_file(),
                    reason="the check-in site's folder is not beside this repo: kiosk.js's hand-over and #booth=queued "
                           "are NOT checked")
@pytest.mark.parametrize("copy", ["assets/js/kiosk.js", "deploy/assets/js/kiosk.js"])
def test_the_kiosk_sends_the_pass_in_the_body_and_shows_no_pass_when_queued(chromium, copy):  # noqa: F811
    ctx, page, handoffs = _kiosk(chromium, WEB / copy)
    try:
        _to_the_booth(page)
        url, body = handoffs[-1]
        form = parse_qs(body)
        assert form["guest"] == ["Malee Test"] and form["pass"] == [SITE + "pass.html#t=tok12345678"]
        assert urlsplit(url).query == "" and "tok" not in url                # never in a URL
        # Back from the booth, queued: HOME for the next guest, the held pass dropped.
        page.goto(SITE + "kiosk.html#booth=queued")
        page.locator("#s-home:not([hidden])").wait_for()
        page.wait_for_timeout(600)
        assert page.locator("#s-welcome").is_hidden()
        assert page.evaluate("sessionStorage.getItem('ew-kiosk-after-face')") is None
        # The control: the same guest back "done" gets their pass -- the test can see a pass when there is one.
        _to_the_booth(page)
        page.goto(SITE + "kiosk.html#booth=done")
        page.locator("#s-welcome:not([hidden])").wait_for()
        assert page.locator("#wName").text_content() == "Malee Test"
    finally:
        ctx.close()


def test_a_phone_scanning_a_rung_guest_never_picks_up_a_queued_one_mid_scan(chromium, live):  # noqa: F811
    """Review 30 Nov: with a queued guest held for this phone (a take whose reply was lost), the poll used to pick them
    up in the middle of a scan the booth rang for -- and that scan's frames then went into the queued guest's."""
    b, url, out = live
    screen = BoothScreen(chromium, url)
    p1 = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    takes = []
    try:
        screen.guest(b, "Rung Guest", None)                              # no pass link: today's booth, the phone rings
        p1.page.locator("#vRing.on").wait_for()
        p1.page.route("**/api/look", lambda route: None)                 # the rung scan stays mid-way (no reply)
        p1.page.locator("#ringBtn").tap()
        p1.page.locator("#vScan.on").wait_for()

        def mine(route):
            reply = route.fetch()
            body = reply.json()
            body["mine"] = {"id": "q-held", "state": "taken"}
            route.fulfill(response=reply, json=body)

        p1.page.route("**/api/poll", mine)
        p1.page.on("request", lambda r: takes.append(r.url) if "/api/queue/take" in r.url else None)
        p1.page.wait_for_timeout(3500)                                   # two polls or more
        assert takes == [] and p1.page.locator("#vScan.on").count() == 1
        assert p1.page.locator("#vGuest.on").count() == 0 and p1.errors == []
    finally:
        p1.close()
        screen.close()
