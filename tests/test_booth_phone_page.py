"""The staff phone's page and the booth's screen together, in a real Chromium against the real booth app (owner,
28 Nov 2026: "ถ้าคนที่กดอนุมัติ ก็ให้มันเด้งหน้าเว็บโทรศัพท์ที่เราเข้าไว้ว่าให้แสกนเลย"): staff pair a phone from the
booth's staff panel (PIN, QR code), the guest agrees ON THE BOOTH, the phone rings, the staff member scans with
the phone's camera (Chromium's fake one), the booth judges every frame in that guest's scan and moves on to the
name; no pick-up or "Use the booth camera" = the booth's own camera, as before.

Both listeners run on loopback here (CLIENT_NETS lets loopback in for the test only) with the booth's own CA and a
leaf for 127.0.0.1; the phone's browser context ignores certificate errors -- the trust a real phone gets by
installing the CA is checked in test_booth_phone.py (name constraints), not here. NOT CHECKED anywhere: a real
iPhone or Android phone (Safari's camera, the profile install, the wake lock).
"""
from __future__ import annotations

import importlib.util
import ipaddress
import json
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from app import booth_phone, enrollment
from tests.test_booth_keyboard import chromium  # noqa: F401 -- the module-scoped browser fixture
from tests.test_booth_phone import build, judged, notice, store  # noqa: F401 -- fixtures and helpers

ROOT = Path(__file__).resolve().parent.parent


def _app():
    spec = importlib.util.spec_from_file_location("booth_app_phone_page", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def live(store, judged, monkeypatch):  # noqa: F811
    pytest.importorskip("cryptography", reason="cryptography not installed: the staff phone's page is NOT checked")
    monkeypatch.setattr(booth_phone, "CLIENT_NETS", booth_phone.CLIENT_NETS + (ipaddress.ip_network("127.0.0.0/8"),))
    monkeypatch.setattr(enrollment, "hold_ms", lambda step: 40)            # the hold is the booth's; short for a test
    from app import voice

    monkeypatch.setattr(voice, "cached", lambda text: None)               # this PC's clip cache is not the test's
    mod = _app()
    b = build(store)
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


class Phone:
    """A staff phone: its own browser context (no cookies, no storage shared with the booth)."""

    def __init__(self, browser, out):
        self.ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True,
                                       permissions=["camera"], ignore_https_errors=True)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(15000)
        self.url = out["url"]
        self.errors, self.replies = [], []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

        def keep(response):
            if "/api/" in response.url:
                try:
                    self.replies.append((response.url.split("/api/", 1)[1], response.json()))
                except Exception:  # noqa: BLE001 -- a reply with no body
                    pass

        self.page.on("response", keep)

    def pair(self, code):
        self.page.goto(self.url + "#pair=" + code)
        self.page.locator("#vIdle.on").wait_for()
        return self

    def close(self):
        self.ctx.close()


def booth_page(browser, url):
    ctx = browser.new_context(viewport={"width": 1080, "height": 1920}, has_touch=True, permissions=["camera"])
    ctx.add_init_script("Object.defineProperty(window, 'speechSynthesis', {value: undefined});")
    # The booth's 90 s idle clock is moved by the test, not waited for.
    ctx.add_init_script("""(() => { const now = Date.now.bind(Date); window.__skew = 0;
      Date.now = () => now() + window.__skew; })();""")
    page = ctx.new_page()
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    return ctx, page, errors


def _agree(page):
    page.locator("#begin").tap()
    page.locator("#sNotice.on").wait_for()
    page.locator("#yes").tap()


def test_a_staff_phone_paired_on_the_panel_scans_the_guest_who_agreed_on_the_booth(chromium, live, judged):  # noqa: F811
    b, url, out = live
    ctx, page, errors = booth_page(chromium, url)
    phone = None
    try:
        # Staff pair the phone: the panel, the PIN, two codes (the certificate, the one-time pairing).
        page.locator("#staffBtn").tap()
        page.locator("#phonePair:not([hidden])").wait_for()
        assert "เปิด" in page.locator("#phoneLine").text_content()
        page.locator("#pin").fill("4321")
        page.locator("#phonePair").tap()
        page.locator("#phoneQr svg >> nth=1").wait_for()
        captions = page.locator("#phoneQr figcaption").all_text_contents()
        assert out["install_url"] in captions[0]
        code = re.search(r"รหัส ([A-Z0-9]+)", captions[1]).group(1)
        assert out["fingerprint"] in page.locator("#phoneFp").text_content()
        assert page.locator("#pin").input_value() == ""                     # the PIN left the field at once
        phone = Phone(chromium, out).pair(code)
        # It keeps its token and nothing else; the code is out of its address bar.
        assert phone.page.evaluate("Object.keys(localStorage)") == ["emma-booth-phone"]
        assert "#pair" not in phone.page.url
        page.locator("#staffBtn").tap()                                    # the panel closes: its codes go with it
        assert page.locator("#phoneQr svg").count() == 0

        # The guest agrees on the booth: the booth says a staff member will scan, the phone rings.
        _agree(page)
        page.locator("#sPhone.on").wait_for()
        assert "staff member" in page.locator("#sPhone h1").text_content()
        phone.page.locator("#vRing.on").wait_for()
        phone.page.locator("#ringBtn").tap()
        phone.page.locator("#vScan.on").wait_for()
        assert phone.page.locator("#prompt .l1").text_content().strip()      # the booth program's own words
        page.locator("#phoneSay .l1:text-matches('Scanning')").wait_for()
        # Every pose from the phone, judged by the booth in this guest's scan; the booth's screen goes to the name.
        phone.page.locator("#vDone.on").wait_for(timeout=40000)
        # "Scan complete", never "Scan stopped" (a poll that crossed the last capture used to say the latter).
        assert "สแกนครบแล้ว" in phone.page.locator("#doneTitle").text_content()
        page.locator("#sName.on").wait_for()
        scan = b.consented_scan()
        assert scan is not None and scan.state()["step"] is None
        assert {s for _what, s, _w in judged} == {id(scan)}
        assert all(isinstance(w, (int, float)) and w > 0 for _what, _s, w in judged)
        assert phone.page.evaluate("document.getElementById('video').srcObject") is None   # its camera is off
        # After a whole scan it still keeps its token and nothing else (sessionStorage: at most its own language).
        assert phone.page.evaluate("Object.keys(localStorage)") == ["emma-booth-phone"]
        assert set(phone.page.evaluate("Object.keys(sessionStorage)")) <= {"lang"}
        # The name is the booth's; the phone never sees it.
        page.locator("#name").fill("Anan Wongsa")
        page.locator("#save").tap()
        page.locator("#sName.is-done").wait_for()
        phone.page.wait_for_timeout(2000)                                    # a poll or two after the save
        assert not any("Anan" in json.dumps(doc, ensure_ascii=False) for _p, doc in phone.replies)
        allowed = set(booth_phone.PHONE_KEYS) | {"ok", "job", "token", "device", "error", "reason"}
        assert all(set(doc) <= allowed for _p, doc in phone.replies), phone.replies[:3]
        assert errors == [] and phone.errors == []
    finally:
        if phone:
            phone.close()
        ctx.close()


def test_nobody_picks_up_and_the_booths_own_camera_scans(chromium, live, judged, monkeypatch):  # noqa: F811
    b, url, out = live
    monkeypatch.setattr(booth_phone, "RING_S", 1.5)
    phone = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    ctx, page, errors = booth_page(chromium, url)
    try:
        _agree(page)
        page.locator("#sPhone.on").wait_for()
        phone.page.locator("#vRing.on").wait_for()
        # Nobody taps the phone: the tips and the booth's camera, as before; the phone stops ringing.
        page.locator("#sTips.on").wait_for(timeout=8000)
        phone.page.locator("#vIdle.on").wait_for(timeout=8000)
        assert judged == []
        assert errors == [] and phone.errors == []
    finally:
        phone.close()
        ctx.close()


def test_use_the_booth_camera_takes_the_scan_back_from_the_phone(chromium, live, monkeypatch):  # noqa: F811
    b, url, out = live
    # A pose that never holds (no face in the fake camera's picture): the scan stays open on the phone until the
    # booth takes it back.
    looks = []

    def no_face(self, frame, full_width=None):
        looks.append(id(self))
        return {"ok": False, "box": None, "yaw": 0.0, **self.state()}

    monkeypatch.setattr(enrollment.Session, "judge", no_face)
    phone = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    ctx, page, errors = booth_page(chromium, url)
    try:
        _agree(page)
        page.locator("#sPhone.on").wait_for()
        phone.page.locator("#vRing.on").wait_for()
        phone.page.locator("#ringBtn").tap()
        phone.page.locator("#vScan.on").wait_for()
        phone.page.wait_for_function("document.getElementById('video').srcObject !== null")
        page.wait_for_function("document.querySelector('#phoneSay .l1').textContent.indexOf('Scanning') >= 0")
        for _ in range(50):                            # the phone's frames are reaching the booth's scan
            if len(looks) >= 2:
                break
            phone.page.wait_for_timeout(100)
        assert len(looks) >= 2
        page.locator("#phoneBooth").tap()
        page.locator("#sTips.on").wait_for()
        phone.page.locator("#vDone.on").wait_for()
        assert "booth camera" in phone.page.locator("#doneText").text_content()
        phone.page.wait_for_function("document.getElementById('video').srcObject === null")
        seen = len(looks)
        phone.page.wait_for_timeout(1200)
        assert len(looks) == seen                     # nothing more from the phone once the booth took it back
        # The guest's scan is still the one they agreed to: the booth's own camera goes on in it.
        assert b.consented_scan() is not None and set(looks) == {id(b.consented_scan())}
        assert errors == [] and phone.errors == []
    finally:
        phone.close()
        ctx.close()


def test_a_phone_filming_nothing_does_not_keep_the_guest(chromium, live, monkeypatch):  # noqa: F811
    """Review 28 Nov: a phone left on a counter sending frames with no face kept the booth on "staff will scan" and
    the guest's scan in memory for good. The booth's own idle clock runs from the last frame WITH a face."""
    b, url, out = live
    looks = []

    def no_face(self, frame, full_width=None):
        looks.append(id(self))
        return {"ok": False, "box": None, "yaw": 0.0, **self.state()}

    monkeypatch.setattr(enrollment.Session, "judge", no_face)
    phone = Phone(chromium, out).pair(booth_phone.DESK.pairing.new_code())
    ctx, page, errors = booth_page(chromium, url)
    try:
        _agree(page)
        page.locator("#sPhone.on").wait_for()
        phone.page.locator("#ringBtn").tap()
        phone.page.locator("#vScan.on").wait_for()
        for _ in range(50):
            if len(looks) >= 3:
                break
            phone.page.wait_for_timeout(100)
        assert len(looks) >= 3 and page.locator("#sPhone.on").count() == 1
        # The page's clock runs 100 s in ~6 s, frames coming in all along, none of them with a face. Gradually: a
        # page that still counted every frame as the guest (the 27 Nov line) refreshes its idle clock every 0.7 s
        # and never leaves. The booth program's own clocks are real time here, so only the page can end this.
        for _ in range(25):
            page.evaluate("window.__skew += 4000")
            page.wait_for_timeout(250)
        page.locator("#sWelcome.on").wait_for(timeout=5000)
        assert b.consented_scan() is None                  # the booth let the guest's scan go
        phone.page.locator("#vDone.on").wait_for()
        assert "หยุดสแกนแล้ว" in phone.page.locator("#doneTitle").text_content()
        assert errors == [] and phone.errors == []
    finally:
        phone.close()
        ctx.close()


def test_no_phone_online_is_todays_booth(chromium, live):  # noqa: F811
    _b, url, _out = live
    ctx, page, errors = booth_page(chromium, url)
    try:
        _agree(page)
        page.locator("#sTips.on").wait_for()
        page.wait_for_timeout(500)
        assert page.locator("#sPhone.on").count() == 0 and page.locator("#sTips.on").count() == 1
        assert errors == []
    finally:
        ctx.close()


def test_the_pairing_sheet_asks_the_pin_shows_two_steps_and_says_when_the_phone_paired(chromium, live):  # noqa: F811
    """Owner, 28 Nov: "กดจับคู่มือถือแล้วไม่เห็นใีอะไรเกิดขึ้นเลย", then "ปรับ uxui ให้ใช้งานง่ายหน่อย". The pairing tap used
    to say "PIN first" only up by the PIN field, out of sight, and drew two 190 px codes under the panel's fold with no
    word when the phone made it. Now a sheet of its own: the PIN asked there (the PIN pad up), a wrong one said there,
    the two codes large as numbered steps with the second's time left, and the booth's own word when the phone paired."""
    _b, url, out = live
    ctx, page, errors = booth_page(chromium, url)
    phone = None
    try:
        page.locator("#staffBtn").tap()
        page.locator("#phonePair:not([hidden])").wait_for()
        page.locator("#phonePair").tap()
        page.locator("#pairSheet:not([hidden])").wait_for()
        assert page.locator("#pairPinStep").is_visible()
        assert page.evaluate("document.activeElement.id") == "pairPin"
        assert page.locator("#kb:not([hidden])").count() == 1                 # the booth's own PIN pad
        # A wrong PIN: said in the sheet, asked again, no code.
        page.locator("#pairPin").fill("0000")
        page.locator("#pairGo").tap()
        page.wait_for_function("document.getElementById('pairSay').textContent.length > 0")
        assert page.locator("#phoneQr svg").count() == 0 and page.locator("#pairPinStep").is_visible()
        page.locator("#pairPin").fill("4321")
        page.locator("#pairGo").tap()
        page.locator("#phoneQr svg >> nth=1").wait_for()
        assert page.locator("#pairPinStep").is_hidden() and page.locator("#pairPin").input_value() == ""
        figs = page.locator("#phoneQr figure")
        assert figs.count() == 2
        first, second = figs.nth(0).inner_text(), figs.nth(1).inner_text()
        assert "ติดตั้งใบรับรอง" in first and out["install_url"] in first and "จับคู่" in second
        assert re.search(r"เหลือเวลา [12]:\d\d", page.locator("#pairLeft").inner_text())
        assert "รอโทรศัพท์สแกน" in page.locator("#pairStatus").inner_text()
        assert out["fingerprint"] in page.locator("#phoneFp").text_content()
        # Both codes whole on the screen at once, each large enough to scan from arm's length.
        height = page.viewport_size["height"]
        for i in range(2):
            box = page.locator("#phoneQr svg").nth(i).bounding_box()
            assert box["y"] >= 0 and box["y"] + box["height"] <= height and box["width"] >= 250, box
        code = re.search(r"รหัส ([A-Z0-9]+)", page.locator("#phoneQr figcaption").nth(1).text_content()).group(1)
        phone = Phone(chromium, out).pair(code)
        page.wait_for_function("document.getElementById('pairStatus').textContent.includes('จับคู่สำเร็จ')",
                               timeout=10000)
        assert "paired" in (figs.nth(1).get_attribute("class") or "")
        assert page.locator("#pairAgain").is_visible() and page.locator("#phoneList > div").count() == 1
        # Closed: the codes, the list, the held PIN go with it; the panel's line counts the phone.
        page.locator("#pairClose").tap()
        assert page.locator("#pairSheet").is_hidden() and page.locator("#phoneQr svg").count() == 0
        page.wait_for_function("document.getElementById('phoneLine').textContent.includes('จับคู่แล้ว 1')")
        assert errors == [] and phone.errors == []
    finally:
        if phone is not None:
            phone.close()
        ctx.close()


def test_the_panel_waits_for_a_live_code_and_a_spent_one_asks_the_pin_again(chromium, live):  # noqa: F811
    """The staff are at their phone while it installs the certificate: the panel's 60 s idle close must not take the
    codes away under them. It waits while the code is live and a minute after (the sheet says it ran out); a new code
    then needs the PIN again (held 60 s, no longer: a sheet left open must not hand a passer-by a pairing code)."""
    _b, url, _out = live
    ctx, page, errors = booth_page(chromium, url)
    try:
        page.locator("#staffBtn").tap()
        page.locator("#phonePair:not([hidden])").wait_for()
        page.locator("#pin").fill("4321")                                  # typed in the panel first, as before
        page.locator("#phonePair").tap()
        page.locator("#phoneQr svg >> nth=1").wait_for()
        assert page.locator("#pairPinStep").is_hidden() and page.locator("#pin").input_value() == ""
        page.evaluate("window.__skew = 61000")                             # no touch for 61 s, the code still live
        page.wait_for_timeout(1600)
        assert page.locator("#pairSheet").is_visible() and page.locator("#staff.on").count() == 1
        page.evaluate("window.__skew = 125000")                            # the 120 s code ran out
        page.wait_for_function("document.getElementById('pairLeft').textContent.includes('หมดเวลา')")
        page.wait_for_timeout(1200)
        assert page.locator("#pairSheet").is_visible() and page.locator("#pairAgain").is_visible()
        assert "expired" in (page.locator("#phoneQr figure").nth(1).get_attribute("class") or "")
        page.locator("#pairAgain").tap()                                   # the PIN was typed 125 s ago: asked again
        page.locator("#pairPinStep:not([hidden])").wait_for()
        assert page.evaluate("document.activeElement.id") == "pairPin"
        page.evaluate("window.__skew = 250000")                            # then nobody: the idle rule closes it all
        page.wait_for_timeout(1600)
        assert page.locator("#pairSheet").is_hidden() and page.locator("#staff.on").count() == 0
        assert errors == []
    finally:
        ctx.close()


def _short_wav(path):
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 4800)                                # 0.2 s of silence: decodable, quick
    return path


def _phone_scan(chromium, live, page, guest_th, mute=False):  # noqa: F811
    """The booth's guest agrees (Thai or English), the phone takes the scan to the end; the phone's speech recorded."""
    b, url, out = live
    if guest_th:
        page.locator('#langs [data-lang="th"]').tap()
    phone = Phone(chromium, out)
    phone.ctx.add_init_script("""(() => { window.__said = [];
      const fake = { speak: u => { window.__said.push(u.text); setTimeout(() => u.onend && u.onend(), 100); },
                     cancel() {}, getVoices: () => [] };
      Object.defineProperty(window, 'speechSynthesis', { value: fake }); })();""")
    page.locator("#staffBtn").tap()
    page.locator("#pin").fill("4321")
    page.locator("#phonePair").tap()
    page.locator("#phoneQr svg >> nth=1").wait_for()
    code = re.search(r"รหัส ([A-Z0-9]+)", page.locator("#phoneQr figcaption").nth(1).text_content()).group(1)
    phone.pair(code)
    page.locator("#pairClose").tap()
    page.locator("#staffBtn").tap()
    _agree(page)
    phone.page.locator("#vRing.on").wait_for()
    if mute:
        phone.page.evaluate("document.getElementById('voiceBtn').click()")
    phone.page.locator("#ringBtn").tap()
    phone.page.locator("#vDone.on").wait_for(timeout=60000)
    return phone


def test_the_phone_says_a_thai_guests_instructions_in_the_booths_own_voice(chromium, live, judged, monkeypatch,  # noqa: F811
                                                                           tmp_path):
    """Owner 28 Nov: "ให้เสียงออกจากโทรศัพท์ด้วย". A Thai guest: the booth's rendered clip of each line, fetched with the
    phone's token -- the phone's own voice never reads Thai."""
    from app import voice

    asked = []
    clip = _short_wav(tmp_path / "line.wav")
    monkeypatch.setattr(voice, "cached", lambda text: asked.append(text) or clip)
    _b, url, _out = live
    ctx, page, errors = booth_page(chromium, url)
    phone = None
    try:
        phone = _phone_scan(chromium, live, page, guest_th=True)
        prompts = {s["prompt"] for s in enrollment.STEPS}
        assert enrollment.STEPS[0]["prompt"] in asked and set(asked) <= prompts, asked
        assert phone.page.evaluate("window.__said.filter(t => t)") == []
        assert errors == [] and phone.errors == []
    finally:
        if phone:
            phone.close()
        ctx.close()


@pytest.mark.timeout(90)                                                 # two whole scans
def test_the_phone_says_an_english_guests_instructions_and_the_button_mutes_it(chromium, live, judged,  # noqa: F811
                                                                              monkeypatch):
    from app import voice

    asked = []
    monkeypatch.setattr(voice, "cached", lambda text: asked.append(text) or None)
    _b, url, _out = live
    ctx, page, errors = booth_page(chromium, url)
    phone = None
    try:
        phone = _phone_scan(chromium, live, page, guest_th=False)
        said = phone.page.evaluate("window.__said.filter(t => t)")
        assert said and all(re.search(r"[A-Za-z]", t) and not re.search(r"[\u0e00-\u0e7f]", t) for t in said), said
        assert asked == []                                               # English is never a booth clip
        phone.close()
        phone = None
        page.locator("#sName.on").wait_for()
        page.locator("#dropName").tap()                                  # the next guest, the phone muted
        page.locator("#sWelcome.on").wait_for()
        phone = _phone_scan(chromium, live, page, guest_th=False, mute=True)
        assert phone.page.evaluate("window.__said.filter(t => t)") == []
        assert errors == [] and phone.errors == []
    finally:
        if phone:
            phone.close()
        ctx.close()
