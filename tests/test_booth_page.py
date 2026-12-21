"""The scan booth's page in a real Chromium, sound off (owner 27 Nov 2026: "ปรับ uxui kiosk ให้เป็นภาษาอังกฤษเด่นกว่า",
"ตู้อาจจะไม่มีเสียง อาจจะต้องขึ้นข้อความบอก"): English leads on every screen with Thai beneath it, EN | ไทย swaps
them, and every instruction the booth would speak is on the screen, large. The scan itself (owner 27 Nov:
"ไปดูแสกนที่เขาทำกันว่ามันควรเป็นแบบไหน แบบตอนนี้ uxui ไม่ผ่านเลย") follows face-enrollment products: tips before the
camera, one round viewfinder whose ring of ticks fills an arc per pose, the camera's hint only on the booth
program's word, a clear finish, and failures that say what to do with a way to try again. The look is the check-in
kiosk's ("ธีมเดียวกัน"). The booth program is stood in for by routes that answer what each test says."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

from tests.test_booth_keyboard import chromium  # noqa: F401 -- the module-scoped browser fixture

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:18783/"           # never answered by a socket: every request is routed below
CHECKIN = "https://checkin.example.test/kiosk"     # the check-in kiosk the booth hands guests back to (routed)
THEME = ROOT / "client" / "assets" / "booth-theme"
KEYS = ["front", "side_a", "side_b", "far", "front2"]
#: The ring's arcs and how many of its sixty ticks each has (front = top; sides; step back = bottom; smile = the gaps).
ARCS = {"top": 12, "right": 12, "lowR": 6, "bottom": 12, "lowL": 6, "left": 12}


def _page_html() -> str:
    return (ROOT / "client" / "booth.html").read_text(encoding="utf-8")


def _theme_files() -> dict:
    spec = importlib.util.spec_from_file_location("booth_app_page_theme", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.THEME_FILES


def _steps(done=()):
    return [{"key": k, "done": k in done, "skipped": False} for k in KEYS]


class Stub:
    """The booth program as the page sees it; `look` is what the camera says next."""

    def __init__(self, browser, size=(1080, 1920), reduced=False, no_camera=False, check_in=False):
        self.posts = []
        self.back = CHECKIN if check_in else None      # BOOTH_RETURN_URL, as /status gives it
        self.save = {"ok": True, "robot": "accepted"}
        self.look = {"ok": False, "step": "front", "prompt": "Look straight at the camera",
                     "also": {"prompt": "มองตรงมาที่กล้อง"}, "reason": "", "box": None, "steps": [], "turned": []}
        self.offline = False
        kw = {"reduced_motion": "reduce"} if reduced else {}
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True,
                                       permissions=["camera"], **kw)
        # The stall clock (15 s without a face) is moved by the test, not waited for.
        self.ctx.add_init_script("""(() => { const now = Date.now.bind(Date); window.__skew = 0;
          Date.now = () => now() + window.__skew; })();""")
        if no_camera:
            self.ctx.add_init_script("navigator.mediaDevices.getUserMedia = () => Promise.reject(new Error('none'));")
        self.ctx.route(BASE + "**", self._answer)
        self.ctx.route(CHECKIN + "**", lambda route: route.fulfill(status=200, content_type="text/html", body="check-in"))
        # Which screens were ever drawn, frame by frame (a welcome that flashes under a hand-over counts).
        self.ctx.add_init_script("""(() => { window.__drawn = []; const look = () => {
            document.querySelectorAll('.screen').forEach(el => { if (el.getClientRects().length && window.__drawn
              .indexOf(el.id) < 0) window.__drawn.push(el.id); }); requestAnimationFrame(look); };
            requestAnimationFrame(look); })();""")
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(5000)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def _answer(self, route):
        path = route.request.url[len(BASE) - 1:].split("?")[0].split("#")[0]
        body = {}
        if route.request.method == "POST":
            body = json.loads(route.request.post_data or "{}")
            self.posts.append((path, body))
        if path in ("/", "/index.html"):
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=_page_html())
        if path.startswith("/theme/"):
            # As booth_app serves them: the listed files with their own types; a licensed face this machine does
            # not have (Kantalad is gitignored) is a 404, as on a booth without it.
            kind, file = {".woff2": "font/woff2", ".otf": "font/otf", ".jpg": "image/jpeg", ".js": "text/javascript"}[Path(path).suffix],                 THEME / path[len("/theme/"):]
            if not file.is_file():
                return route.fulfill(status=404, body="")
            return route.fulfill(status=200, content_type=kind, body=file.read_bytes())
        if path == "/voice":
            return route.fulfill(status=404, body="")
        if path == "/look" and self.offline:
            return route.abort()
        notice = "Notice in English." if body.get("lang", "en") == "en" else "ข้อความแจ้งภาษาไทย"
        replies = {
            "/status": {"pending": 0, "robot": "ok", "return_url": self.back, "camera": None, "late_refused": 0,
                        "photos": False},
            "/claim": {"ok": True, "name": "Anan Wongsa"},
            "/save": self.save,
            "/start": {"ok": True, "consent_text": notice},
            "/lang": {"ok": True, "consent_text": notice},
            "/consent": dict(self.look, ok=True),
            "/look": self.look,
            "/capture": {"ok": False},
        }
        return route.fulfill(json=replies.get(path, {"ok": True}))

    def lines(self, sel):
        """[first line, second line] of a two-language element."""
        return self.page.evaluate("""s => { const e = document.querySelector(s);
          const a = e.querySelector('.l1'), b = e.querySelector('.l2');
          return [a ? a.textContent : null, b ? b.textContent : null]; }""", sel)

    def size(self, sel):
        return float(self.page.evaluate("s => getComputedStyle(document.querySelector(s)).fontSize", sel)[:-2])

    def ticks(self):
        """{arc: [class of each tick, in its fill order]} of the ring: clockwise from the arc's start, the left
        side (and its smile gap) from the top down."""
        return self.page.evaluate("""() => { const out = {};
          document.querySelectorAll('#ticks line').forEach(l => {
            const k = l.getAttribute('data-arc'), x = +l.getAttribute('x2'), y = +l.getAttribute('y2');
            let a = (Math.atan2(x, -y) * 180 / Math.PI + 360) % 360;
            if (k === 'top' && a >= 324) a -= 360;
            if (k === 'left' || k === 'lowL') a = -a;
            (out[k] = out[k] || []).push([a, l.getAttribute('class') || '']); });
          for (const k in out) out[k] = out[k].sort((p, q) => p[0] - q[0]).map(t => t[1]);
          return out; }""")

    def to_scan(self):
        p = self.page
        p.goto(BASE)
        p.locator("#begin").tap()
        p.locator("#yes").tap()
        p.locator("#sTips.on").wait_for()
        p.locator("#scanGo").tap()
        p.locator("#sScan.on").wait_for()
        return p

    def looks(self):
        return sum(1 for path, _ in self.posts if path == "/look")


@pytest.fixture
def stub(chromium):
    made = []

    def make(**kw):
        s = Stub(chromium, **kw)
        made.append(s)
        return s

    yield make
    for s in made:
        assert not s.errors, s.errors
        s.ctx.close()


def test_english_leads_and_thai_sits_beneath_it(stub):
    s = stub()
    p = s.page
    p.goto(BASE)
    p.wait_for_timeout(250)
    assert p.evaluate("document.documentElement.lang") == "en"
    assert s.lines("#begin") == ["Start", "เริ่ม"]
    assert s.lines("#sWelcome h1") == ["Let Emma get to know you", "ให้ Emma รู้จักคุณ"]
    # The second line is smaller and softer than the first, on every kind of line -- but a Thai second line is never
    # small (owner 27 Nov night, at the tips' buttons: "ภาษาไทยดูเล็กไปเลย"): 30 px or more in a button and under body
    # text, 32 under a title (Kantalad's Thai reads smaller than its Latin at the same size).
    for sel, least in (("#begin", 30), ("#sWelcome h1", 32), ("#sWelcome .lead", 30)):
        assert s.size(sel + " .l2") < s.size(sel + " .l1"), sel
        assert s.size(sel + " .l2") >= least, sel
        assert p.evaluate("s => document.querySelector(s).lang", sel + " .l2") == "th", sel
    # EN | ไทย swaps them; English is back for the next guest.
    p.locator('#langs [data-lang="th"]').tap()
    p.wait_for_timeout(100)
    assert s.lines("#begin") == ["เริ่ม", "Start"]
    # A Thai line is set one step over its English size: Thai is never visibly the smaller language.
    assert s.size("#begin .l1") > 34 and s.size("#sWelcome h1 .l1") > 88
    p.locator('#langs [data-lang="en"]').tap()
    p.wait_for_timeout(100)
    # The notice: English first, and a switch that says, in Thai, that it reads it in Thai.
    p.locator("#begin").tap()
    p.locator("#sNotice.on").wait_for()
    assert p.locator("#noticeText").inner_text() == "Notice in English."
    assert s.lines("#noticeLang") == ["อ่านภาษาไทย", "Read in Thai"]
    box = p.locator("#noticeLang").bounding_box()
    assert box["height"] >= 48 and box["width"] >= 48
    p.locator("#noticeLang").tap()
    p.wait_for_timeout(200)
    assert p.locator("#noticeText").inner_text() == "ข้อความแจ้งภาษาไทย"
    assert ("/lang", {"lang": "th"}) in s.posts
    assert s.lines("#noticeLang") == ["Read in English", "อ่านภาษาอังกฤษ"]
    assert s.lines("#yes") == ["ยินยอม", "I agree"]


# ---- the tips: one screen before the camera --------------------------------------------------------------------

def test_agreeing_shows_the_tips_before_the_camera_opens(stub):
    s = stub()
    p = s.page
    p.goto(BASE)
    p.locator("#begin").tap()
    p.locator("#yes").tap()
    p.locator("#sTips.on").wait_for()
    assert ("/consent", {"lang": "en", "agree": True}) in s.posts        # the consent is the tap on "I agree"
    p.wait_for_timeout(400)
    # No camera and no frame sent yet: the tips are read first.
    assert p.evaluate("document.getElementById('video').srcObject") is None and s.looks() == 0
    assert p.locator("#progress li.on").inner_text().strip().startswith("2")
    for sel, en, th in (("#tipLight", "Good light", "แสงสว่างพอ"),
                        ("#tipHat", "Hat & sunglasses off", "ถอดหมวก แว่นดำ"),
                        ("#tipOne", "One person", "ทีละคน")):
        assert s.lines(sel + " span") == [en, th]
        assert p.locator(sel + " svg").bounding_box()["width"] >= 48          # a drawing, read from a metre
    assert s.lines("#scanGo") == ["Start scan", "เริ่มสแกน"]
    p.locator("#scanGo").tap()
    p.locator("#sScan.on").wait_for()
    p.wait_for_function("document.getElementById('video').srcObject !== null")
    p.wait_for_timeout(600)
    assert s.looks() >= 1                                                      # the scan runs from here


def test_cancel_on_the_tips_lets_the_scan_go(stub):
    s = stub()
    p = s.page
    p.goto(BASE)
    p.locator("#begin").tap()
    p.locator("#yes").tap()
    p.locator("#tipsCancel").tap()
    p.locator("#sWelcome.on").wait_for()
    assert any(path == "/cancel" for path, _ in s.posts)


# ---- the ring ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("step,turned,done,pose,now,lit", [
    ("front", [], (), "front", {"top"}, set()),
    # "turn to your right": the guest's right is the mirrored screen's right
    ("side_a", [], ("front",), "right", {"right"}, {"top"}),
    # they turned right (-1): that arc is theirs, now the left
    ("side_b", [-1], ("front", "side_a"), "left", {"left"}, {"top", "right"}),
    # they turned left first (enrollment takes either side first): now the right
    ("side_b", [1], ("front", "side_a"), "right", {"right"}, {"top", "left"}),
    ("far", [-1, 1], ("front", "side_a", "side_b"), "far", {"bottom"}, {"top", "right", "left"}),
    # the smile closes the circle: the two gaps left
    ("front2", [-1, 1], ("front", "side_a", "side_b", "far"), "smile", {"lowR", "lowL"},
     {"top", "right", "left", "bottom"}),
])
def test_each_pose_fills_its_own_arc_of_the_ring(stub, step, turned, done, pose, now, lit):
    s = stub()
    s.look = {"ok": False, "step": step, "prompt": "Instruction for %s" % step, "also": {"prompt": "คำสั่งภาษาไทย"},
              "reason": "", "box": None, "steps": _steps(done), "turned": turned}
    p = s.to_scan()
    p.wait_for_function("document.getElementById('ring').getAttribute('data-pose') === %s" % json.dumps(pose))
    p.wait_for_timeout(400)
    ticks = s.ticks()
    assert {k: len(v) for k, v in ticks.items()} == ARCS
    for arc, classes in ticks.items():
        want = "next" if arc in now else "lit" if arc in lit else ""
        assert set(classes) == {want}, (arc, classes)
    # One instruction under the circle, English large and Thai small.
    assert s.lines("#prompt") == ["Instruction for %s" % step, "คำสั่งภาษาไทย"]
    assert s.size("#prompt") >= 44                     # read standing a metre away, on the 1080 x 1920 panel
    ring = p.locator("#ring").bounding_box()
    # One large circle, high on the panel under the camera. Owner 27 Nov, on the 2160 x 3840 preview ("ปุ่มกดมันจะต่ำ
    # เกินไปไหม"): the buttons came up into a standing hand's reach (tests/test_booth_reach.py) and the circle gave them
    # the room -- about half the panel's width now, not 70 %. Its own size: the step-back pose shrinks it on purpose.
    assert p.evaluate("document.getElementById('ring').offsetWidth") >= 0.48 * 1080
    assert p.evaluate("document.getElementById('ring').getBoundingClientRect().bottom") <= 0.36 * 1920
    # The camera is mirrored inside it; nothing of it shows outside the circle.
    assert p.evaluate("getComputedStyle(document.querySelector('#stage video')).transform").startswith("matrix(-1")
    assert p.evaluate("getComputedStyle(document.getElementById('stage')).borderRadius") == "50%"
    # The chevron at the circle's edge points the way to turn, only on the turning poses.
    for side in ("r", "l"):
        chev = p.locator("#ring .chev.%s path" % side).first
        shown = p.evaluate("getComputedStyle(document.querySelector('#ring .chev.%s')).display" % side) != "none"
        assert shown == (pose == {"r": "right", "l": "left"}[side]), (side, pose)
        if shown:
            box, mid = chev.bounding_box(), ring["x"] + ring["width"] / 2
            assert (box["x"] > mid) if side == "r" else (box["x"] + box["width"] < mid)
    # Step back: the circle gently shrinks.
    if pose == "far":
        p.wait_for_function("new DOMMatrix(getComputedStyle(document.getElementById('ring')).transform).a < 0.9")
    else:
        assert p.evaluate("getComputedStyle(document.getElementById('ring')).transform") in ("none", "matrix(1, 0, 0, 1, 0, 0)")


def test_the_held_pose_fills_its_arc_and_the_shot_is_asked_for(stub):
    s = stub()
    p = s.to_scan()
    p.wait_for_timeout(300)
    assert set(s.ticks()["top"]) == {"next"}
    s.look = {"ok": True, "step": "front", "prompt": "Look straight at the camera", "also": {"prompt": "มองตรงมาที่กล้อง"},
              "reason": "", "box": [10, 10, 60, 60], "steps": _steps(), "turned": [], "hold_ms": 3000}
    p.wait_for_function("document.getElementById('why').className === 'hold'")
    # The hold counts from the end of the spoken instruction (nobody follows what they have not heard yet):
    # the arc starts filling then, from its start, a little at a time.
    p.wait_for_function("[...document.querySelectorAll('#ticks line[data-arc=top]')]"
                        ".some(l => l.getAttribute('class') === 'lit')", timeout=8000)
    p.wait_for_timeout(700)
    top = s.ticks()["top"]
    assert 1 <= top.count("lit") <= 11, top                # part of the arc, smoothly, not all at once
    assert top[:top.count("lit")] == ["lit"] * top.count("lit")         # filled from its start, in order
    p.wait_for_timeout(3000)
    assert any(path == "/capture" for path, _ in s.posts)  # held long enough: the booth program is asked for the shot


def test_what_the_camera_says_is_shown_only_on_the_booths_word(stub):
    s = stub()
    p = s.to_scan()
    p.wait_for_timeout(500)
    assert p.locator("#why").inner_text() == "" and p.locator("#why").get_attribute("class") == ""
    s.look = {"ok": False, "step": "front", "prompt": "Look straight at the camera", "reason": "Come a little closer",
              "also": {"prompt": "มองตรงมาที่กล้อง", "reason": "เข้ามาใกล้อีกนิด"}, "box": None, "steps": [],
              "turned": []}
    p.wait_for_function("document.querySelector('#why').textContent.indexOf('Come a little closer') === 0")
    assert s.lines("#why") == ["Come a little closer", "เข้ามาใกล้อีกนิด"]
    assert p.locator("#why").get_attribute("class") == "hint"
    assert s.size("#why") >= 40
    # Warm, not the instruction's colour.
    assert p.evaluate("getComputedStyle(document.getElementById('why')).color") == "rgb(242, 196, 107)"
    # The same sentence as the instruction is not said twice.
    s.look = dict(s.look, reason="Look straight at the camera")
    p.wait_for_function("document.querySelector('#why').textContent === ''")
    # No reason from the booth program: nothing under the instruction.
    s.look = dict(s.look, reason="")
    p.wait_for_timeout(500)
    assert p.locator("#why").inner_text() == ""
    # Holding: said, and the arc fills (the hold bar is gone).
    s.look = dict(s.look, ok=True, reason="", hold_ms=60000)
    p.wait_for_function("document.querySelector('#why').className === 'hold'")
    assert s.lines("#why") == ["Hold still…", "ค้างไว้…"]
    assert p.locator("#hold").count() == 0 and p.locator("#dots").count() == 0


def test_every_pose_in_closes_the_ring_draws_a_check_then_the_name(stub):
    s = stub()
    p = s.to_scan()
    s.look = {"ok": True, "step": None, "box": None, "steps": _steps(KEYS), "turned": [-1, 1]}
    p.locator("#ring.done").wait_for()
    assert all(set(v) == {"lit"} for v in s.ticks().values())
    assert s.lines("#prompt") == ["Scan complete", "สแกนครบแล้ว"]
    p.wait_for_function("getComputedStyle(document.querySelector('#ring .check')).opacity === '1'")
    assert p.locator("#retry").is_hidden()
    p.locator("#sName.on").wait_for()


# ---- failing, and the way back ----------------------------------------------------------------------------------

def test_a_scan_the_booth_program_forgot_says_start_again(stub):
    s = stub()
    p = s.to_scan()
    s.look = {"ok": False, "reason": "ยังไม่ได้เริ่ม หรือยังไม่ได้ยินยอม", "box": None}      # no step: no scan open
    p.locator("#sScan[data-fail='lost']").wait_for()
    assert s.lines("#failTitle") == ["The scan has stopped", "การสแกนหยุดแล้ว"]
    assert s.lines("#failText") == [None, None]           # "Please start again" is the button's own word
    assert s.lines("#retry") == ["Start again", "เริ่มใหม่"]
    assert p.locator("#prompt").is_hidden() and p.locator("#why").is_hidden()
    # The loop stops: nothing more is sent while the screen waits for the guest.
    n = s.looks()
    p.wait_for_timeout(700)
    assert s.looks() == n
    box = p.locator("#retry").bounding_box()
    assert box["height"] >= 48 and box["width"] >= 48
    p.locator("#retry").tap()
    p.locator("#sNotice.on").wait_for()                     # agreed again: a fresh scan from the notice
    assert sum(1 for path, _ in s.posts if path == "/start") == 2


def test_a_booth_program_that_does_not_answer_says_so_and_tries_again(stub):
    s = stub()
    p = s.to_scan()
    s.offline = True
    p.locator("#sScan[data-fail='offline']").wait_for()
    assert s.lines("#failTitle")[0] == "The booth isn't answering"
    assert s.lines("#failText")[0] == "Please ask our staff."
    assert s.lines("#retry") == ["Try again", "ลองอีกครั้ง"]
    s.offline = False
    n = s.looks()
    p.locator("#retry").tap()
    p.wait_for_function("!document.getElementById('sScan').hasAttribute('data-fail')")
    p.wait_for_timeout(700)
    assert s.looks() > n and p.locator("#retry").is_hidden()


def test_no_face_for_a_while_stalls_with_help_and_try_again(stub):
    s = stub()
    p = s.to_scan()
    p.wait_for_timeout(500)
    assert p.evaluate("document.getElementById('sScan').hasAttribute('data-fail')") is False
    p.evaluate("window.__skew = 16000")                     # 15 s with no face at the lens
    p.locator("#sScan[data-fail='stall']").wait_for()
    assert s.lines("#failTitle") == ["We can't see your face", "ยังไม่เห็นใบหน้า"]
    assert s.lines("#failText")[0] == "Stand an arm's length away."
    p.evaluate("window.__skew = 0")
    n = s.looks()
    p.locator("#retry").tap()
    p.wait_for_timeout(700)
    assert s.looks() > n and p.evaluate("document.getElementById('sScan').hasAttribute('data-fail')") is False


def test_a_camera_that_will_not_open_says_so(stub):
    s = stub(no_camera=True)
    p = s.to_scan()
    p.locator("#sScan[data-fail='camera']").wait_for()
    assert s.lines("#failTitle") == ["The camera didn't open", "เปิดกล้องไม่ได้"]
    assert s.lines("#failText") == ["Please ask our staff.", "กรุณาแจ้งเจ้าหน้าที่"]
    assert s.looks() == 0
    p.locator("#retry").tap()
    p.locator("#sScan[data-fail='camera']").wait_for()      # still no camera: still said, not a blank circle
    p.locator("#stopScan").tap()
    p.locator("#sWelcome.on").wait_for()


def test_reduced_motion_draws_the_finish_without_moving(stub):
    s = stub(reduced=True)
    p = s.to_scan()
    s.look = dict(s.look, step="side_a", turned=[])
    p.wait_for_function("document.getElementById('ring').getAttribute('data-pose') === 'right'")
    assert p.evaluate("getComputedStyle(document.querySelector('#ring .chev.r path')).animationName") == "none"
    s.look = {"ok": True, "step": None, "box": None, "steps": _steps(KEYS), "turned": [-1, 1]}
    p.locator("#ring.done").wait_for()
    assert p.evaluate("getComputedStyle(document.querySelector('#ring .check')).strokeDashoffset") in ("0", "0px")
    p.locator("#sName.on").wait_for()


@pytest.mark.parametrize("size", [(1080, 1920), (768, 1366), (1280, 800)])
def test_no_screen_scrolls_sideways_and_every_button_is_a_finger(stub, size):
    s = stub(size=size)
    p = s.page
    p.goto(BASE)
    p.wait_for_timeout(250)
    for screen in ("sWelcome", "sNotice", "sTips", "sScan"):
        if screen != "sWelcome":
            p.locator({"sNotice": "#begin", "sTips": "#yes", "sScan": "#scanGo"}[screen]).tap()
            p.locator("#%s.on" % screen).wait_for()
            p.wait_for_timeout(700)
        assert p.evaluate("document.documentElement.scrollWidth") <= size[0], screen
        for el in p.locator("#%s button:visible" % screen).all():
            box = el.bounding_box()
            assert box["height"] >= 48 and box["width"] >= 48, (screen, box)
            assert box["y"] + box["height"] <= size[1], (screen, box)        # in sight without scrolling
    # The circle and the words beside or under it are all on the screen.
    ring = p.locator("#ring").bounding_box()
    assert ring["y"] >= 0 and ring["y"] + ring["height"] <= size[1] and ring["x"] >= 0 and ring["x"] + ring["width"] <= size[0]
    prompt = p.locator("#prompt").bounding_box()
    assert prompt["y"] + prompt["height"] <= size[1] and prompt["width"] > 200


# ---- the kiosk's look, from this booth only ---------------------------------------------------------------------

def test_the_page_loads_its_type_and_sky_from_the_booth_only():
    page = _page_html()
    theme = _theme_files()
    assert "fonts.googleapis" not in page and "@import" not in page and not re.search(r"\bInter\b", page)
    # Every font and picture is one of booth_app's listed /theme/ files (or drawn inline).
    for ref in re.findall(r"""url\(\s*["']?([^"')]+)""", page):
        assert ref.startswith("data:") or ref[len("/theme/"):] in theme, ref
    for ref in re.findall(r"""src="([^"]+)\"""", page):
        assert ref[len("/theme/"):] in theme, ref
    # One family for every word (owner 27 Nov: "ฟ้อนก็เอา kantalad เหมือนที่ใช้ในโมชั่นพรีเซ้นต์"): Kantalad's four
    # faces, each from booth_app's list, `block` (no word drawn in another face first), and nothing else.
    faces = re.findall(r"@font-face\s*\{([^}]*)\}", page)
    assert len(faces) == 4, faces
    for name, face in zip(("Regular", "Medium", "SemiBold", "Bold"), faces):
        assert 'font-family:"Kantalad"' in face and "font-display:block" in face, face
        assert 'url("/theme/fonts/Kantalad-%s.otf") format("opentype")' % name in face, face
        assert "fonts/Kantalad-%s.otf" % name in theme and theme["fonts/Kantalad-%s.otf" % name] == "font/otf"
    for gone in ("Jost", "Poppins", "Prompt"):
        assert gone not in page.split("<script>", 1)[0], gone
    assert '--f:"Kantalad"' in page and "font-family:var(--f)" in page
    # The colours: lifted midnight plates, grey-white text, one accent, green for success only.
    for token in ("--space:#02050D", "--plate:#121D38", "--text:#E7EBF2", "--accent:#A9D3F2", "--ok:#7AD6A6"):
        assert token in page, token


def test_the_booth_type_really_loads(stub):
    """Kantalad, through the booth's own /theme/ door, for Thai and Latin alike: the screen's words are drawn in it,
    at the weights the spec names (Medium 500 for words, SemiBold 600 for buttons, Bold 700 for titles)."""
    s = stub()
    p = s.page
    p.goto(BASE)
    p.locator('#langs [data-lang="th"]').tap()
    for sel in ("#sWelcome h1", "#begin", "#sWelcome .lead", "#top .brand"):
        assert p.evaluate("s => getComputedStyle(document.querySelector(s)).fontFamily", sel).startswith('"Kantalad"') \
            or p.evaluate("s => getComputedStyle(document.querySelector(s)).fontFamily", sel).startswith("Kantalad"), sel
    weights = p.evaluate("""() => ['#sWelcome h1', '#begin', '#sWelcome .lead'].map(s =>
        +getComputedStyle(document.querySelector(s)).fontWeight)""")
    assert weights == [700, 600, 500], weights
    # The licensed faces are gitignored: where this machine has them, every one the page asks for really loads (and
    # Chrome, which drops a face it cannot read without a word, has nothing to fall back to).
    files = [THEME / "fonts" / ("Kantalad-%s.otf" % n) for n in ("Medium", "SemiBold", "Bold")]
    if all(f.is_file() for f in files):
        loaded = p.evaluate("""async () => { await document.fonts.ready;
          await Promise.all(['500', '600', '700'].map(w => document.fonts.load(w + ' 30px Kantalad', 'ไทย Emma')));
          return [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.weight); }""")
        for want in ("Kantalad 450 549", "Kantalad 550 649", "Kantalad 650 900"):
            assert want in loaded, loaded
        assert p.evaluate("document.fonts.check('600 30px Kantalad', 'ไทย')") is True


# ---- the way through from check-in (owner 27 Nov night) --------------------------------------------------------
# "หน้านี้ไม่ต้อง ก็มันจะมีหน้าให้เลือกว่าจะสแกนหรือไม่ จากนั้นก็ถามความยินยอมเลย" -- check-in already asks "ให้ Emma
# จำหน้าคุณไหม?", so a booth that check-in hands guests to has no welcome of its own; and "สแกนเสร็จก็ให้ขึ้นหน้าแสกน qr
# สำหรับ พาสปอร์ต" -- no DONE page either: saved, said for a moment, and straight back to check-in's pass.

DONE = {"ok": True, "step": None, "box": None, "steps": _steps(KEYS), "turned": [-1, 1]}


def _handed_over_to_the_name(s, hash_="#handoff"):
    p = s.page
    s.look = DONE
    p.goto(BASE + hash_)
    p.locator("#sNotice.on").wait_for()
    p.locator("#yes").tap()
    p.locator("#sTips.on").wait_for()
    p.locator("#scanGo").tap()
    p.locator("#sName.on").wait_for()
    return p


def test_a_hand_over_lands_on_the_notice_and_never_draws_a_welcome(stub):
    s = stub(check_in=True)
    p = s.page
    p.goto(BASE + "#handoff")
    p.locator("#sNotice.on").wait_for()
    p.wait_for_timeout(300)
    assert "sWelcome" not in p.evaluate("window.__drawn"), p.evaluate("window.__drawn")    # not even for a frame
    assert [path for path, _ in s.posts if path in ("/claim", "/start", "/consent")] == ["/claim", "/start"]
    assert p.url == BASE                                       # the marker is off the address bar
    # The progress starts here: three steps, the first one on.
    assert p.locator("#progress li:visible").count() == 3
    assert p.locator("#progress li.on b").inner_text() == "1"


def test_a_thai_hand_over_opens_the_notice_in_thai_and_its_switch_is_in_reach(stub):
    """Check-in sends the language the guest chose there (`lang` in its form; booth_app's /#handoff-th)."""
    s = stub(check_in=True)
    p = s.page
    p.goto(BASE + "#handoff-th")
    p.locator("#sNotice.on").wait_for()
    assert p.evaluate("document.documentElement.lang") == "th"
    assert ("/start", {"lang": "th"}) in s.posts
    assert p.locator("#noticeText").inner_text() == "ข้อความแจ้งภาษาไทย"
    assert s.lines("#yes") == ["ยินยอม", "I agree"]
    assert s.lines("#noticeLang") == ["Read in English", "อ่านภาษาอังกฤษ"]
    box = p.locator("#noticeLang").bounding_box()              # the other language, at a standing hand
    assert 0.24 * 1920 <= box["y"] and box["y"] + box["height"] <= 0.64 * 1920
    # A plain #handoff is English, as every new guest.
    s2 = stub(check_in=True)
    s2.page.goto(BASE + "#handoff")
    s2.page.locator("#sNotice.on").wait_for()
    assert s2.page.evaluate("document.documentElement.lang") == "en" and ("/start", {"lang": "en"}) in s2.posts


def test_saved_goes_straight_back_to_the_check_in_pass(stub):
    s = stub(check_in=True)
    p = _handed_over_to_the_name(s)
    # There is no DONE page at all: not in the page, not its souvenir panel, not its Print button.
    for gone in ("#sDone", "#doneKeep", "#doneImg", "#print"):
        assert p.locator(gone).count() == 0, gone
    p.locator("#save").tap()
    # Said where the name was, for a moment: the tick and one line, in the success colour.
    p.locator("#sName.is-done").wait_for()
    assert s.lines("#doneTitle") == ["All done", "เรียบร้อยแล้วค่ะ"]
    assert s.lines("#doneText") == ["Emma will greet you by name.", "Emma จะทักทายคุณด้วยชื่อค่ะ"]
    assert p.locator("#name").is_hidden() and p.locator("#save").is_hidden() and p.locator("#doneOk").is_hidden()
    assert p.evaluate("getComputedStyle(document.querySelector('#nameDone .tick .ring')).stroke") == "rgb(122, 214, 166)"
    # ... then check-in, told the guest finished: the kiosk shows the pass it holds for them (kiosk.js passAfterFace).
    p.wait_for_url(CHECKIN + "#booth=done", timeout=4000)
    assert ("/save", {"lang": "en", "name": "Anan Wongsa"}) in s.posts


def test_saved_with_nowhere_to_go_back_to_shows_the_booths_own_welcome(stub):
    """A booth used on its own (no BOOTH_RETURN_URL, nobody handed over): the same moment, a little longer, then its
    welcome -- the PC is never left on a screen with nothing to press."""
    s = stub()
    p = s.page
    s.look = DONE
    p.goto(BASE)
    p.locator("#begin").tap()
    p.locator("#yes").tap()
    p.locator("#scanGo").tap()
    p.locator("#sName.on").wait_for()
    p.locator('#kb [data-k="a"]').tap()
    p.locator("#save").tap()
    p.locator("#sName.is-done").wait_for()
    p.wait_for_timeout(1500)
    assert p.locator("#sName.is-done").is_visible()             # longer than the hand-over's moment
    p.locator("#sWelcome.on").wait_for(timeout=5000)
    assert p.url.startswith(BASE) and not p.locator("#sName").is_visible()


def test_not_sent_to_emma_says_why_with_one_button(stub):
    s = stub(check_in=True)
    p = _handed_over_to_the_name(s)
    s.save = {"ok": True, "robot": "refused",
              "reason": "This face is already registered under another name. Please ask our staff",
              "also": {"reason": "ใบหน้านี้มีอยู่ในระบบของหุ่นแล้วภายใต้ชื่ออื่น — กรุณาแจ้งเจ้าหน้าที่"}}
    p.locator("#save").tap()
    p.locator("#sName.is-done.is-refused").wait_for()
    assert s.lines("#doneTitle") == ["Not sent to Emma", "ยังส่งถึง Emma ไม่ได้"]
    assert s.lines("#doneText")[0].startswith("This face is already registered")
    # The error colour, not the success one; and one button, in reach.
    assert p.evaluate("getComputedStyle(document.querySelector('#nameDone .tick .ring')).stroke") == "rgb(255, 170, 168)"
    assert [b.get_attribute("id") for b in p.locator("#sName .row button:visible").all()] == ["doneOk"]
    box = p.locator("#doneOk").bounding_box()
    assert 0.24 * 1920 <= box["y"] and box["y"] + box["height"] <= 0.64 * 1920
    p.wait_for_timeout(2000)
    assert p.url.startswith(BASE)                               # long enough to read: not the saved moment's 1.3 s
    p.locator("#doneOk").tap()
    p.wait_for_url(CHECKIN + "#booth=done", timeout=4000)


def test_a_booth_check_in_hands_guests_to_never_rests_on_its_welcome(stub):
    """A reload, or Back from the staff's register, with BOOTH_RETURN_URL set: back to check-in at once, "idle" (no
    pass held for anybody). And "No thanks" / Cancel go back there too, "cancel" -- never to a welcome."""
    s = stub(check_in=True)
    p = s.page
    p.goto(BASE)
    p.wait_for_url(CHECKIN + "#booth=idle", timeout=3000)
    s = stub(check_in=True)
    p = s.page
    p.goto(BASE + "#handoff")
    p.locator("#sNotice.on").wait_for()
    p.locator("#no").tap()
    p.wait_for_url(CHECKIN + "#booth=cancel", timeout=3000)
    assert ("/consent", {"lang": "en", "agree": False}) in s.posts
    s = stub(check_in=True)
    p = s.page
    p.goto(BASE + "#handoff")
    p.locator("#yes").tap()
    p.locator("#sTips.on").wait_for()
    p.locator("#tipsCancel").tap()
    p.wait_for_url(CHECKIN + "#booth=cancel", timeout=3000)


def test_without_the_step_back_the_smile_closes_the_bottom_too(stub):
    """BOOTH_STEP_BACK off (owner 30 Nov): no far pose, so the smile's arcs are the bottom and the two gaps beside it --
    the circle still closes."""
    s = stub()
    steps = [st for st in _steps(("front", "side_a", "side_b")) if st["key"] != "far"]
    s.look = {"ok": False, "step": "front2", "prompt": "Smile", "also": {"prompt": "ยิ้ม"}, "reason": "", "box": None,
              "steps": steps, "turned": [-1, 1]}
    p = s.to_scan()
    p.wait_for_function("document.getElementById('ring').getAttribute('data-pose') === 'smile'")
    p.wait_for_timeout(400)
    for arc, classes in s.ticks().items():
        want = "next" if arc in {"lowR", "bottom", "lowL"} else "lit"
        assert set(classes) == {want}, (arc, classes)
