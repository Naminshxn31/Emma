"""The answer screens in motion (owner 30 Nov 2026: "คำถามพวกผังรูปภาพยังเป็นแบบเก่าไม่มีโมชั่น ... อะไรที่เรา
เคยทำที่ไม่ใช่โมชั่น ที่มีโชว์แค่รูปภาพทำเป็นโมชั่นเลยทั้งหมด อนุมัติ").

The room card (show_unit / show_room_type), the floor plan with its live sale status (show_plan) and an
answer picture (ANSWER_IMAGES) were one still card each on the robot face while the stories moved. They play
on the story engine now (client/assets/emma-story.js TEMPLATES.unit / plan / picture), built by the page
(client/voice-preview.html unitStory / planStory / pictureStory) from the tool result's own fields. What is
checked here: the wiring and the engine's rules in the files, then the real page in a real headless Chromium
at the robot's 1080x1920 -- nothing before her voice, the parts in step with it, no number on screen that the
result did not carry and never a price, the plan's render acknowledgement still sent, the plan's colours on
their rooms, the end state at once when the guest cuts in -- and the same three laid out across the room TV's
landscape stage. The room TV's own answer picture (showMirrorSlide) lands with motion too.

ANSWER_MOTION_CLIENT (a folder) overrides client/ files for the mutation proofs (CHANGELOG 30 Nov): the
tests run against a scratch copy, never a mutated repo file.
"""
from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import re
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "client"
_OVERRIDE = Path(os.environ["ANSWER_MOTION_CLIENT"]) if os.environ.get("ANSWER_MOTION_CLIENT") else None


def _path(rel: str) -> Path:
    if _OVERRIDE is not None and (_OVERRIDE / rel).is_file():
        return _OVERRIDE / rel
    return CLIENT / rel


def _src(rel: str) -> str:
    return _path(rel).read_text(encoding="utf-8")


def _between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def _template(js: str, name: str) -> str:
    body = js.split("TEMPLATES.%s = function (S, p) {" % name, 1)[1]
    return body.split("\n  TEMPLATES.", 1)[0].split("// ------------------------------------------------------------- public API", 1)[0]


# ---- the files ----------------------------------------------------------------------------------------------

def test_the_robot_face_draws_the_three_answer_screens_with_the_engine():
    page = _src("voice-preview.html")
    unit = _between(page, "    function showUnit(u) {", "\n    }\n")
    assert unit.lstrip().startswith("if (unitStory(u)) return;")
    plan = _between(page, "    function showPlan(r, verifiedImageUrl) {", "\n    }\n")
    assert plan.lstrip().startswith("var moving = planStory(r, verifiedImageUrl);\n      if (moving) return moving;")
    slide = _between(page, "    function showSlide(slide) {", "\n    }\n")
    assert slide.index("if (mirror) { showMirrorSlide(slide); return; }") < slide.index("if (pictureStory(slide)) return;") \
        < slide.index("openStage();")
    play = _between(page, "    function playAnswer(data, tokenPath) {", "\n    }\n")
    # the robot face only (the desk /preview keeps its still cards), on the stories' clock and stage
    assert "if (!appShell || mirror || !window.EmmaStory) return null;" in play
    assert "clock: heardClock," in play and "openStage();" in play and "classList.add('emma-story')" in play
    # a token only on this server's own path for the picture, never a remote one
    assert "a.origin === location.origin && a.pathname.indexOf(tokenPath) === 0" in play
    # the engine could not draw it: the stage back, and the caller's still card
    assert "if (!drawnAnswer) { clearStage(); return null; }" in play
    # the robot's stories never ask for the landscape layout (test_stories), and neither do these
    assert "layout" not in play


def test_the_payload_is_the_results_own_fields_and_never_a_price():
    page = _src("voice-preview.html")
    builders = _between(page, "    function unitStory(u) {", "    var UNIT_STATUS_EN")
    read = set(re.findall(r"\bu\.([a-z_]+)", builders)) | set(re.findall(r"\br\.([a-z_]+)", builders))
    # the still card's fields, nothing else (no price_thb / base_price_thb / promo on the robot's screen)
    assert read <= {"floor", "type", "sqm", "aspect", "source", "updated_at", "photo", "room", "floorplan",
                    "example_of", "status_th", "status", "counts", "building", "units", "dim", "x", "y", "w",
                    "h", "poly"}, read
    for word in ("price_thb", "base_price", "promo", "฿", "THB", "ล้าน"):
        assert word not in builders, word
    # the still card's own words for the price and the blanks
    assert "Price — please ask our sales team" in builders and "ราคา — สอบถามฝ่ายขาย" in builders
    assert "Unit plan — coming from our sales team" in builders and "Room photo — coming from our sales team" in builders


def test_the_engine_has_the_templates_and_lays_them_across_the_tv():
    js = _src("assets/emma-story.js")
    for name in ("unit", "plan", "picture"):
        assert "TEMPLATES.%s = function (S, p) {" % name in js
        body = _template(js, name)
        # every one of them has its landscape branch (the room TV's stage)
        assert "if (S.land) {" in body, name
        # nothing shows before the picture's shape is known (laidOut), so nothing moves once seen
        assert "laidOut(S, " in body, name
    land = _between(js, "  var LAND = {", "};")
    for name in ("unit", "plan", "picture"):
        assert " %s: 1" % name in land
    # the pace of a card's beats: bounded, and only when the payload asks for it (a catalog story never does)
    assert "pace != null && pace >= 0.5 && pace <= 4 ? { fallbackS: pace } : null" in js
    # the floor plan's colours: three layers that move as one each, never a shape at a time
    plan = _template(js, "plan")
    assert "['sold', 'reserved', 'available'].forEach(function (tone) {" in plan
    assert "es-wipe es-player" in plan
    for banned in ("innerHTML", ".style.transition", ".style.animation", "boxShadow", ".style.filter"):
        for name in ("unit", "plan", "picture"):
            assert banned not in _template(js, name), (name, banned)


def test_their_css_moves_transform_and_opacity_only():
    css = _src("assets/emma-story.css")
    block = _between(css, "/* ---- the answer screens (30 Nov", "/* ---- the room TV's landscape stage")
    body = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    assert ".es-ucol" in body and ".es-wipe" in body and ".mirror-pic.es-arrive" in body
    found = 0
    for decl in re.findall(r"transition(?:-[a-z]+)?\s*:\s*([^;}]+)", body):
        if re.match(r"\s*[\d.]+s\s*$", decl):           # a duration alone (transition-duration)
            continue
        for part in re.split(r",(?![^(]*\))", decl):
            found += 1
            assert part.strip().split()[0] in ("transform", "opacity"), decl
    assert found >= 4                                   # the rules were found, not skipped
    for banned in ("infinite", "filter", "blur(", "clip-path", "will-change", "box-shadow", "backdrop"):
        assert banned not in body, banned
    # never a bare vw/vh: the TV's stage sets its own unit (test_stories)
    assert not re.search(r"\d(?:vw|vh)\b", body)
    # the window and the picture in it move together: one duration for both
    assert ".es-player, .es-player > .es-wipe-in { transition-duration: .95s; }" in block


def test_the_tvs_answer_picture_lands_and_is_still_found_by_its_fit():
    page = _src("voice-preview.html")
    show = _between(page, "    function showMirrorSlide(slide) {", "\n    }\n")
    assert "img.className = 'mirror-pic es-arrive';" in show
    assert "img.onload = function () { fitMirrorStage(); mirrorPicArrive(doc, img); };" in show
    arrive = _between(page, "    function mirrorPicArrive(doc, img) {", "\n    }\n")
    # a sibling over the drawn box, never a wrapper: mirrorCrop finds `.vp-stage-inner > img.mirror-pic`
    assert "img.parentNode.insertBefore(fx, img.nextSibling);" in arrive and "es-sheen" in arrive
    assert "doc.querySelector('.vp-stage-inner > img.mirror-pic')" in page
    assert "token" not in show + arrive


def test_the_cue_words_cannot_hide_in_other_words():
    """A beat comes when her voice reaches one of its words. "ว่าง" alone is inside "ระหว่าง"; a number is
    the room's or the size's or the time's (the stories' rule, docs/emma-story-engine.md)."""
    page = _src("voice-preview.html")
    cues = _between(page, "    var CUE_FLOOR = [", "    var CUE_PRICE")
    words = re.findall(r"'([^']+)'", cues)
    assert words and "ว่าง" not in words and "ยังว่าง" in words
    assert not any(re.search(r"\d", w) for w in words)


# ---- the real page, a real browser --------------------------------------------------------------------------

def _images():
    from PIL import Image, ImageDraw

    def webp(im):
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=85)
        return buf.getvalue()

    plan = Image.new("RGB", (600, 660), (255, 255, 255))
    d = ImageDraw.Draw(plan)
    d.rectangle([60, 60, 540, 600], outline=(20, 20, 20), width=8)
    d.line([60, 330, 380, 330], fill=(20, 20, 20), width=5)
    floor = Image.new("RGB", (900, 500), (250, 250, 248))
    d = ImageDraw.Draw(floor)
    units, counts = [], {"available": 0, "reserved": 0, "sold": 0}
    statuses = ["sold", "available", "reserved", "available", "sold", "available"]
    for k in range(6):
        x0, y0 = 60 + k * 130, 150
        d.rectangle([x0, y0, x0 + 110, y0 + 200], outline=(40, 40, 40), width=4)
        st = statuses[k]
        counts[st] += 1
        units.append({"no": "Q-%d" % k, "status": st, "dim": False, "x": x0 / 9, "y": y0 / 5,
                      "w": 110 / 9, "h": 200 / 5, "poly": None})
    slide = Image.new("RGB", (1280, 720), (30, 40, 90))
    buf = io.BytesIO()
    slide.save(buf, "JPEG", quality=80)
    return webp(plan), webp(floor), units, counts, buf.getvalue()


class _Server:
    def __init__(self):
        self.plan, self.floor, self.units, self.counts, self.slide = _images()
        self.plan_sha = hashlib.sha256(self.plan).hexdigest()
        self.floor_sha = hashlib.sha256(self.floor).hexdigest()
        srv = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(CLIENT), **k)

            def log_message(self, *a):
                pass

            def _send(self, body, ctype, code=200):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?")[0]
                if path in ("/preview", "/mirror"):
                    return self._send(_path("voice-preview.html").read_bytes(), "text/html; charset=utf-8")
                if path in ("/assets/emma-story.js", "/assets/emma-story.css", "/assets/story-stage.html"):
                    ext = path.rsplit(".", 1)[1]
                    return self._send(_path(path[1:]).read_bytes(),
                                      {"js": "text/javascript", "css": "text/css", "html": "text/html"}[ext])
                if path == "/voices":
                    return self._send(json.dumps({"voices": [{"id": "Kore", "name": "Kore"}], "default": "Kore"}).encode(),
                                      "application/json")
                if path == "/health":
                    return self._send(json.dumps({
                        "ok": True, "provider": "gemini", "api_key_configured": True,
                        "wake": {"enabled": False, "ready": False, "standby": False}, "auto_connect": False,
                        "transcript_keep_min": 5,
                        "mic": {"boost": 1, "boost_call": 1, "noise_suppression": False, "compressor": False, "agc": False,
                                "listen": {"split": False, "far_profiles": [], "default_far": False}},
                        "robot": {}}).encode(), "application/json")
                if path == "/unit-plan/" + srv.plan_sha:
                    return self._send(srv.plan, "image/webp")
                if path == "/verified-plan/" + srv.floor_sha:
                    return self._send(srv.floor, "image/webp")
                if path == "/slides/answer_test.jpg":
                    return self._send(srv.slide, "image/jpeg")
                return super().do_GET()

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()


@pytest.fixture(scope="module")
def chromium():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the answer screens' motion on the real page is NOT being checked")
    try:
        import PIL  # noqa: F401
    except ImportError:
        pytest.skip("Pillow is not installed -- the answer screens' motion on the real page is NOT being checked")
    from scripts.record_stories import FAKE_SOCKET

    server = _Server()
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch(headless=True, args=[
            "--autoplay-policy=no-user-gesture-required", "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream", "--disable-webgl", "--disable-3d-apis"])
    except Exception as exc:
        pw.stop()
        server.close()
        pytest.skip("headless Chromium is not installed (%s) -- the answer screens' motion is NOT being checked"
                    % str(exc).splitlines()[0])
    yield browser, server, FAKE_SOCKET
    browser.close()
    pw.stop()
    server.close()


def _page_error(errors, exc):
    """A page error, except the one the harness causes on purpose: WebGL is off (Emma's 3D body is not drawn
    in headless -- scripts/perf_robot_face.py), and three.js says so."""
    if "WebGL" not in str(exc):
        errors.append(str(exc))


def _call(chromium, app=True, token="t0k"):
    """The page in a call over the harness's fake socket (scripts/record_stories.py FAKE_SOCKET: what the
    page sends is kept in window.__sent -- the render acknowledgement among it)."""
    browser, server, fake = chromium
    ctx = browser.new_context(viewport={"width": 1080, "height": 1920}, device_scale_factor=1, permissions=["microphone"])
    ctx.add_init_script(fake)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: _page_error(errors, e))
    query = "&".join(p for p in ("app=1" if app else "", "cue=0", "token=" + token if token else "") if p)
    page.goto("http://127.0.0.1:%d/preview?%s" % (server.port, query))
    page.wait_for_function("() => document.querySelector('.control.mic') && window.EmmaStory")
    page.wait_for_timeout(1000)
    page.click(".control.mic")
    page.wait_for_function("() => !!window.__callWS && window.__callWS.readyState === 1")
    page.evaluate("""() => window.__emit({type: 'ready', provider: 'gemini', profile: 'condo', voice: 'Kore',
        input_rate: 16000, output_rate: 24000, half_duplex: true, barge_in: false, hold_speech: false,
        quick_asks: {brand: 'Embassy World', langs: [], hint: {}, items: []}})""")
    page.wait_for_timeout(300)
    return ctx, page, errors


def _answer(text, cps=12.5, start_ms=300, piece=18):
    """Her answer as Gemini sends it: each transcript piece just before its audio, 4x faster than it plays."""
    events, send, seed = [], float(start_ms), 0
    for k in range(0, len(text), piece):
        p = text[k:k + piece]
        dur = len(p) / cps
        chunks = max(1, int(-(-dur // 0.1)))
        events.append([round(send) - 1, "json", {"type": "assistant_transcript", "text": p}])
        for _ in range(chunks):
            events.append([round(send), "audio", {"ms": dur * 1000 / chunks, "amp": 0.09, "seed": seed}])
            seed += 1
            send += 100 / 4
    events.append([round(send + 200), "json", {"type": "turn_complete"}])
    return sorted(events, key=lambda e: e[0])


# what a guest can SEE in the stage (opacity through every ancestor, not the element's own)
_SEEN = """() => {
  const root = document.querySelector('.vp-stage .es-root');
  if (!root) return null;
  const eff = (e) => { let o = 1; for (let n = e; n && n !== document.body; n = n.parentElement) {
    const cs = getComputedStyle(n); if (cs.visibility === 'hidden' || cs.display === 'none') return 0; o *= parseFloat(cs.opacity); }
    return o; };
  const words = [...root.querySelectorAll('*')].filter(e => e.children.length === 0 && (e.textContent || '').trim()
    && eff(e) > 0.5).map(e => e.textContent.replace(/\\s+/g, ' ').trim());
  const boxes = [...root.querySelectorAll('.es-box')].map(b => eff(b));
  return { cls: root.className, words: words, boxes: boxes, all: root.textContent };
}"""

_UNIT = {"room": "A-208", "building": "A", "floor": 2, "type": "Studio", "sqm": 25.5, "aspect": "POOLABC",
         "status": "available", "status_th": "ว่าง", "example_of": "Studio", "source": "live",
         "updated_at": "2026-11-30 10:20", "photo": "",
         # a leak upstream must still never reach the robot's screen
         "price_thb": 2990000, "base_price_thb": 3190000, "promo": True}
_TH = ("นี่คือตัวอย่างห้องสตูดิโอที่ยังว่างอยู่จริงค่ะ ห้อง A-208 อยู่ชั้นสอง ขนาดยี่สิบห้าตารางเมตรครึ่ง "
       "ถ้าอยากดูห้องอื่นของแบบนี้ ทีมขายเปิดผังขายให้ดูได้เลยค่ะ ส่วนราคาขอให้คุยกับทีมขายโดยตรงนะคะ")


def _poll(page, until_s, step_ms=100):
    """(seconds since the answer began, what is seen) until `until_s`."""
    rows = []
    while True:
        t = page.evaluate("() => (performance.now() - window.__t0) / 1000")
        rows.append((t, page.evaluate(_SEEN)))
        if t >= until_s:
            return rows
        page.wait_for_timeout(step_ms)


def _first(rows, word):
    return next((t for t, s in rows if s and any(word in w for w in s["words"])), None)


@pytest.mark.timeout(120)
def test_the_room_card_moves_with_her_voice_and_carries_only_the_results_fields(chromium):
    ctx, page, errors = _call(chromium)
    try:
        server = chromium[1]
        unit = dict(_UNIT, floorplan="/unit-plan/" + server.plan_sha)
        events = [[0, "json", {"type": "speech_started"}],
                  [80, "json", {"type": "tool_result", "name": "show_room_type", "result": {"ok": True, "screen": "unit", "unit": unit}}]]
        events += _answer(_TH, start_ms=900)
        page.evaluate("(ev) => { window.__t0 = performance.now(); window.__play(ev); }", events)
        rows = _poll(page, 22.0)
        voice = 0.9
        # a motion card, not the still one
        assert rows[-1][1]["cls"] == "es-root es-t-unit"
        assert page.evaluate("() => document.querySelectorAll('.vp-stage .vp-card').length") == 0
        # nothing before her voice ...
        before = [s for t, s in rows if t < voice - 0.05]
        assert before and all(s is None or (not s["words"] and max(s["boxes"] or [0]) < 0.05) for s in before), before[-1]
        # ... the room with her first words, then its status, its facts, the price line -- in that order
        room, status, floor, price = (_first(rows, w) for w in ("Room A-208", "Available", "Floor 2", "Price"))
        assert None not in (room, status, floor, price), (room, status, floor, price)
        assert voice <= room < status <= floor <= price, (room, status, floor, price)
        # the facts come with "ชั้น" (her floor), the price line with "ราคา" -- not seconds before her voice gets there
        said = lambda w: voice + len(re.sub(r"\s", "", _TH[:_TH.index(w)])) / 12.5
        assert floor >= said("ชั้น") - 0.4 and price >= said("ราคา") - 0.4, (floor, said("ชั้น"), price, said("ราคา"))
        # the end: everything, and no number the result did not carry -- never a price
        end = rows[-1][1]
        text = " ".join(end["words"])
        for part in ("Example of an available Studio unit", "Room A-208", "Available", "Floor 2", "Studio",
                     "25.5", "POOLABC", "Price — please ask our sales team", "10:20",
                     "Room photo — coming from our sales team"):
            assert part in text, part
        # the time it was read, on one line: its date's hyphens do not break (the same digits)
        assert "2026‑11‑30 10:20" in end["all"], end["all"]
        carried = set(re.findall(r"\d+(?:\.\d+)?", " ".join(str(unit[k]) for k in
                                                           ("room", "floor", "sqm", "updated_at"))))
        assert set(re.findall(r"\d+(?:\.\d+)?", end["all"])) <= carried, end["all"]
        for price_text in ("2990000", "2,990,000", "3190000", "3,190,000", "฿", "THB", "Promo"):
            assert price_text not in end["all"], price_text
        # the plan: this server's own picture, with the token; a tap opens it large and sends nothing
        src = page.evaluate("() => document.querySelector('.es-t-unit img.es-uplan').src")
        assert "/unit-plan/" + server.plan_sha in src and "token=t0k" in src
        before_tap = page.evaluate("() => (window.__sent || []).length")
        page.click(".es-t-unit img.es-zoomable", force=True)
        page.wait_for_timeout(500)
        assert page.evaluate("() => !!document.querySelector('.es-t-unit .es-zoomview.on')")
        assert page.evaluate("() => (window.__sent || []).slice(%d).filter(s => s.indexOf('quick_ask') >= 0).length"
                             % before_tap) == 0
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.timeout(120)
def test_the_guest_cutting_in_puts_the_whole_card_up_at_once(chromium):
    ctx, page, errors = _call(chromium)
    try:
        unit = dict(_UNIT, floorplan="/unit-plan/" + chromium[1].plan_sha)
        events = [[0, "json", {"type": "tool_result", "name": "show_unit", "result": {"ok": True, "screen": "unit", "unit": unit}}]]
        events += _answer(_TH, start_ms=300)
        page.evaluate("(ev) => { window.__t0 = performance.now(); window.__play(ev); }", events)
        page.wait_for_timeout(1500)                       # her first words: the room is up, its facts are not
        seen = page.evaluate(_SEEN)
        assert "Room A-208" in seen["words"] and "Floor 2" not in seen["words"]
        page.evaluate("() => { window.__stop(); window.__emit({type: 'speech_started'}); }")
        page.wait_for_timeout(250)
        seen = page.evaluate(_SEEN)
        for part in ("Available", "Floor 2", "Price — please ask our sales team"):
            assert any(part in w for w in seen["words"]), (part, seen["words"])
        assert min(seen["boxes"]) > 0.95
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.timeout(120)
def test_the_floor_plan_is_acknowledged_and_its_colours_sit_on_their_rooms(chromium):
    ctx, page, errors = _call(chromium)
    try:
        server = chromium[1]
        command = {"type": "display_command", "action": "show_plan", "command_id": "c-am-1", "project_id": "embassy_world",
                   "asset_id": "floor_2", "expected_sha256": server.floor_sha, "url": "/verified-plan/" + server.floor_sha,
                   "plan": {"floor": 2, "building": None, "units": server.units, "counts": server.counts}}
        page.evaluate("(c) => window.__emit(c)", command)
        page.wait_for_function("() => (window.__sent || []).some(s => s.indexOf('render_ack') >= 0)", timeout=8000)
        ack = [json.loads(s) for s in page.evaluate("() => window.__sent") if "render_ack" in s]
        assert ack == [{"type": "display.render_ack", "command_id": "c-am-1", "project_id": "embassy_world",
                        "asset_id": "floor_2", "sha256": server.floor_sha, "status": "rendered"}]
        assert page.evaluate("() => document.querySelectorAll('.vp-stage .vp-card').length") == 0
        page.wait_for_timeout(1200)
        geo = page.evaluate("""() => { const b = document.querySelector('.es-t-plan .es-pbox'), im = b.querySelector('img.es-pbase');
            return {bw: b.clientWidth, bh: b.clientHeight, nw: im.naturalWidth, nh: im.naturalHeight,
                    on: [...document.querySelectorAll('.es-t-plan .es-player')].map(l => l.classList.contains('on')),
                    seen: getComputedStyle(b).opacity}; }""")
        # the frame IS the picture's shape (the colours are % of the picture)
        assert abs(geo["bw"] / geo["bh"] - geo["nw"] / geo["nh"]) < 0.01 * geo["nw"] / geo["nh"], geo
        # up at once (the acknowledgement says it is shown), the colours wait for her voice
        assert float(geo["seen"]) > 0.95 and geo["on"] == [False, False, False], geo
        page.evaluate("(ev) => { window.__t0 = performance.now(); window.__play(ev); }",
                      _answer("เปิดผังชั้นสองให้ดูแล้วค่ะ สีแดงคือห้องที่ขายแล้ว สีเหลืองคือห้องที่จองแล้ว "
                              "และส่วนที่โปร่งคือห้องที่ยังว่างอยู่ค่ะ"))
        rows = []
        for _ in range(60):
            page.wait_for_timeout(150)
            rows.append(page.evaluate("""() => [ (performance.now() - window.__t0) / 1000,
                [...document.querySelectorAll('.es-t-plan .es-player svg')].map(s => [s.getAttribute('class').split('es-tone-')[1],
                  s.closest('.es-player').classList.contains('on')]) ]"""))
        firsts = {}
        for t, layers in rows:
            for tone, on in layers:
                if on and tone not in firsts:
                    firsts[tone] = t
        assert set(firsts) == {"sold", "reserved", "available"}, rows[-1]
        assert firsts["sold"] <= firsts["reserved"] <= firsts["available"], firsts
        # the key shows the result's own counts
        keys = page.evaluate("() => [...document.querySelectorAll('.es-t-plan .es-pkey')].map(k => k.textContent)")
        assert keys == ["Available%d" % server.counts["available"], "Reserved%d" % server.counts["reserved"],
                        "Sold%d" % server.counts["sold"]], keys
        assert not errors, errors
    finally:
        ctx.close()


# What a guest can see of the plan, read in the same task as the acknowledgement leaves the page: every
# ancestor's opacity multiplied, every transform up to the stage, and where it is drawn.
_PLAN_AT_ACK = """(() => {
  const ws = window.__callWS, send = ws.send.bind(ws);
  ws.send = (d) => {
    if (String(d).indexOf('render_ack') >= 0) {
      const im = document.querySelector('.es-t-plan img.es-pbase');
      const out = {found: !!im};
      if (im) {
        let o = 1; const moved = [];
        for (let n = im; n && n !== document.body; n = n.parentElement) {
          const cs = getComputedStyle(n);
          o *= parseFloat(cs.opacity);
          if (cs.visibility === 'hidden' || cs.display === 'none') o = 0;
          if (cs.transform && cs.transform !== 'none' && cs.transform !== 'matrix(1, 0, 0, 1, 0, 0)')
            moved.push((n.className && n.className.baseVal === undefined ? n.className : '') + ' ' + cs.transform);
        }
        const r = im.getBoundingClientRect();
        Object.assign(out, {opacity: o, moved: moved, rect: [r.left, r.top, r.right, r.bottom],
                            W: innerWidth, H: innerHeight, natural: im.naturalWidth});
      }
      window.__planAtAck = out;
    }
    return send(d);
  };
})()"""


@pytest.mark.timeout(120)
def test_the_plan_is_whole_on_screen_when_its_render_is_acknowledged(chromium):
    """Review 30 Nov: plan-display-protocol.js acknowledges after decode + two frames, and
    app/plan_display.py turns that into "the screen confirms the plan is shown" -- while the first
    motion version still held the plan at opacity 0, drawn off its paper (-948 px), for ~1.5 s more.
    The check that looked 1.2 s after the ACK could not see it. Here: at the ACK itself."""
    ctx, page, errors = _call(chromium)
    try:
        server = chromium[1]
        page.evaluate(_PLAN_AT_ACK)
        command = {"type": "display_command", "action": "show_plan", "command_id": "c-am-ack", "project_id": "embassy_world",
                   "asset_id": "floor_2", "expected_sha256": server.floor_sha, "url": "/verified-plan/" + server.floor_sha,
                   "plan": {"floor": 2, "building": None, "units": server.units, "counts": server.counts}}
        page.evaluate("(c) => window.__emit(c)", command)
        page.wait_for_function("() => !!window.__planAtAck", timeout=8000)
        got = page.evaluate("() => window.__planAtAck")
        assert got["found"] and got["natural"] > 0, got
        assert got["opacity"] > 0.99, got                         # opaque, not fading in
        assert got["moved"] == [], got                            # not drawn off its paper, not rising
        left, top, right, bottom = got["rect"]
        assert right - left > 400 and bottom - top > 200, got    # laid out at its size
        assert left >= 0 and top >= 0 and right <= got["W"] and bottom <= got["H"], got
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.timeout(120)
def test_an_answer_picture_lands_with_her_voice(chromium):
    ctx, page, errors = _call(chromium)
    try:
        events = [[0, "json", {"type": "speech_started"}],
                  [80, "json", {"type": "tool_result", "name": "search_condo_info", "result": {"found": True},
                                "slide": {"url": "/slides/answer_test.jpg", "title_en": "x", "title_th": "x"}}]]
        events += _answer("โครงการของเรามีสระว่ายน้ำหลายแบบค่ะ", start_ms=900)
        page.evaluate("(ev) => { window.__t0 = performance.now(); window.__play(ev); }", events)
        page.wait_for_timeout(500)
        seen = page.evaluate(_SEEN)
        assert seen["cls"] == "es-root es-t-picture" and seen["boxes"] == [0], seen
        page.wait_for_timeout(2500)
        assert page.evaluate(_SEEN)["boxes"] == [1]
        src = page.evaluate("() => document.querySelector('.es-t-picture img').src")
        assert src.endswith("/slides/answer_test.jpg?token=t0k"), src
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.timeout(120)
def test_the_desk_preview_keeps_its_still_card(chromium):
    ctx, page, errors = _call(chromium, app=False)
    try:
        page.evaluate("(u) => window.__emit({type: 'tool_result', name: 'show_unit', result: {screen: 'unit', unit: u}})", _UNIT)
        page.wait_for_timeout(300)
        assert page.evaluate("() => document.querySelectorAll('.vp-stage .vp-card').length") == 1
        assert page.evaluate("() => document.querySelectorAll('.vp-stage .es-root').length") == 0
    finally:
        ctx.close()


@pytest.mark.timeout(120)
def test_the_three_lay_out_across_the_tvs_landscape_stage(chromium):
    browser, server, _ = chromium
    ctx = browser.new_context(viewport={"width": 2052, "height": 1080}, device_scale_factor=1)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: _page_error(errors, e))
    try:
        page.goto("http://127.0.0.1:%d/assets/story-stage.html" % server.port)
        page.wait_for_function("() => window.EmmaStory")
        cue = [{"cues": []}]
        payloads = [
            {"id": "answer_unit", "template": "unit", "pace_s": 1.6, "beats": cue * 4,
             "params": {"kicker": "Example of an available Studio unit", "title": "Room A-208",
                        "plan": {"src": "/unit-plan/" + server.plan_sha}, "plan_missing": "Unit plan — coming from our sales team",
                        "facts": [{"text": "Floor 2"}, {"text": "Studio"}, {"text": "25.5 sq.m.", "em": True}],
                        "badge": {"text": "Available", "tone": "available"}, "note": "Price — please ask our sales team",
                        "foot": ["Live from the sales system · updated 2026-11-30 10:20"]}},
            {"id": "answer_plan", "template": "plan", "pace_s": 1.6, "beats": cue * 5,
             "params": {"title": "Floor 2", "base": {"src": "/verified-plan/" + server.floor_sha}, "units": server.units,
                        "legend": [{"tone": t, "label": t.title(), "value": server.counts[t]} for t in ("available", "reserved", "sold")],
                        "note": "Live status"}},
            {"id": "answer_picture", "template": "picture", "pace_s": 1.6, "beats": cue,
             "params": {"base": {"src": "/slides/answer_test.jpg"}}},
        ]
        for data in payloads:
            assert page.evaluate("""(d) => { const m = document.querySelector('.vp-stage-inner'); m.textContent = '';
                return window.EmmaStory.play(d, {mount: m, layout: 'land', clock: () => null}); }""", data)
            page.wait_for_timeout(400)
            page.evaluate("() => window.EmmaStory.settle()")
            page.wait_for_timeout(600)
            got = page.evaluate("""() => { const root = document.querySelector('.es-root');
                const r = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
                const col = root.querySelector('.es-ucol');
                return {land: root.classList.contains('es-land'), boxes: [...root.querySelectorAll('.es-box')].map(r),
                        col: col ? r(col) : null, W: innerWidth, H: innerHeight}; }""")
            assert got["land"], data["template"]
            for box in got["boxes"] + ([got["col"]] if got["col"] else []):
                assert box[0] >= -1 and box[1] >= -1 and box[2] <= got["W"] + 1 and box[3] <= got["H"] + 1, (data["template"], box)
            if got["col"]:
                # the words beside the picture, never over it
                assert got["col"][0] >= max(b[2] for b in got["boxes"]) - 1, (data["template"], got)
            # the picture takes the stage: at least half its height
            assert max(b[3] - b[1] for b in got["boxes"]) >= got["H"] * 0.5, (data["template"], got)
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.timeout(120)
def test_the_tvs_answer_picture_lands_with_motion(chromium):
    browser, server, fake = chromium
    ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    ctx.add_init_script(fake)
    ctx.add_init_script("""(() => { const W = window.WebSocket; window.WebSocket = function (url) { const s = new W(url);
        if (/\\/ws\\/mirror/.test(String(url))) window.__mirrorWS = s; return s; };
        Object.assign(window.WebSocket, W); window.WebSocket.prototype = W.prototype; })();""")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: _page_error(errors, e))
    try:
        page.goto("http://127.0.0.1:%d/mirror" % server.port)
        page.wait_for_function("() => window.__mirrorWS && window.__mirrorWS.onmessage")
        page.wait_for_timeout(500)
        page.evaluate("""() => window.__mirrorWS.onmessage({data: JSON.stringify({type: 'tool_result',
            result: {screen: 'slide'}, slide: {url: '/slides/answer_test.jpg', title_en: 'x', title_th: 'x'}})})""")
        page.wait_for_function("""() => { const f = document.querySelector('.mirror-frame');
            const d = f && f.contentDocument; const im = d && d.querySelector('.vp-stage-inner > img.mirror-pic');
            return im && im.classList.contains('on'); }""", timeout=8000)
        got = page.evaluate("""() => { const d = document.querySelector('.mirror-frame').contentDocument;
            const im = d.querySelector('.vp-stage-inner > img.mirror-pic'), fx = d.querySelector('.es-mirror-fx');
            return {cls: im.className, fx: !!fx && fx.classList.contains('on') && !!fx.querySelector('.es-sheen'),
                    trans: getComputedStyle(im).transitionProperty}; }""")
        assert got["cls"] == "mirror-pic es-arrive on" and got["fx"], got
        assert set(p.strip() for p in got["trans"].split(",")) <= {"opacity", "transform"}, got
        assert not errors, errors
    finally:
        ctx.close()
