"""The scan booth's page on its own portrait touchscreen, in a real Chromium (owner 27 Nov 2026: "เวลาแตะกรอก
อยากให้มันขึ้นคีย์บอร์ดมาให้กรอก เช็ค uxui ด้วย"). client/booth.html as shipped, its booth program stood in for by
routes (no camera model, no robot): the guest's taps are touch taps, the staff's typing is a real keyboard."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:18781/"          # never answered by a socket: every request is routed below
SIZES = [(1080, 1920), (768, 1366)]       # the booth's panel, and a smaller portrait screen


def _page_html() -> str:
    return (ROOT / "client" / "booth.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def chromium():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the booth's touch keyboard and portrait layout are NOT "
                    "being checked in a browser")
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch(headless=True, args=["--use-fake-ui-for-media-stream",
                                                          "--use-fake-device-for-media-stream", "--disable-webgl"])
    except Exception as exc:                             # noqa: BLE001 -- no Chromium for playwright
        pw.stop()
        pytest.skip("headless Chromium is not installed (%s) -- the booth's touch keyboard and portrait layout "
                    "are NOT being checked in a browser" % str(exc).splitlines()[0])
    yield browser
    browser.close()
    pw.stop()


class Booth:
    """The booth program as the page sees it. `posts` keeps every POST (path, body)."""

    def __init__(self, browser, size=(1080, 1920), html=None, claim=None, notice="ข้อความแจ้ง\n" * 80,
                 save=None):
        self.posts = []
        self.html = html if html is not None else _page_html()
        self.claim, self.notice = claim, notice
        self.save = save or {"ok": True, "robot": "accepted"}
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True,
                                       permissions=["camera"])
        # The idle clock (90 s) is moved by the test, not waited for.
        self.ctx.add_init_script("""(() => { const now = Date.now.bind(Date); window.__skew = 0;
          Date.now = () => now() + window.__skew; })();""")
        self.ctx.route(BASE + "**", self._answer)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(5000)            # a key that is not there fails the test, not the run
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def _answer(self, route):
        path = route.request.url[len(BASE) - 1:].split("?")[0].split("#")[0]
        body = {}
        if route.request.method == "POST":
            try:
                body = json.loads(route.request.post_data or "{}")
            except ValueError:
                body = {}
            self.posts.append((path, body))
        if path in ("/", "/index.html"):
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=self.html)
        if path == "/theme/xmas.js":
            # The Christmas card's script, as booth_app serves it (never an {"ok": true} run as a script).
            return route.fulfill(status=200, content_type="text/javascript",
                                 body=(ROOT / "client" / "assets" / "booth-theme" / "xmas.js").read_bytes())
        replies = {
            "/status": {"pending": 0, "robot": "ok", "return_url": None, "camera": None, "late_refused": 0},
            "/start": {"ok": True, "consent_text": self.notice},
            "/lang": {"ok": True, "consent_text": self.notice},
            "/consent": {"ok": True, "steps": [], "step": "front", "prompt": "Look at the camera", "hold_ms": 600},
            "/look": {"ok": True, "step": None, "box": None, "steps": []},       # every pose in: the name
            "/claim": {"ok": True, "name": self.claim},
            "/save": self.save,
        }
        if path == "/voice":
            return route.fulfill(status=404, body="")
        return route.fulfill(json=replies.get(path, {"ok": True}))

    def open(self, hash_=""):
        self.page.goto(BASE + hash_)
        self.page.wait_for_timeout(250)
        return self

    def to_name(self):
        """Start, agree, the tips, the (stood-in) scan: the name screen, its field focused."""
        p = self.page
        if p.locator("#sWelcome.on").count():
            p.locator("#begin").tap()
        p.locator("#yes").wait_for(state="visible")
        p.locator("#yes").tap()
        p.locator("#scanGo").wait_for(state="visible")
        p.locator("#scanGo").tap()
        p.locator("#sName.on").wait_for(timeout=5000)
        p.wait_for_timeout(150)
        return self

    def key(self, k):
        self.page.locator('#kb [data-k="%s"]' % k).tap()

    def type(self, text):
        for ch in text:
            self.key("space" if ch == " " else ch)

    def kb_up(self):
        return self.page.evaluate("!document.getElementById('kb').hidden")

    def box(self, sel):
        return self.page.locator(sel).bounding_box()

    def value(self, sel="#name"):
        return self.page.input_value(sel)

    def focused(self):
        return self.page.evaluate("document.activeElement && document.activeElement.id")

    def close(self):
        assert not self.errors, self.errors
        self.ctx.close()


@pytest.fixture
def booth(chromium):
    made = []

    def make(**kw):
        b = Booth(chromium, **kw)
        made.append(b)
        return b

    yield make
    for b in made:
        b.ctx.close()


# ---- the page loads nothing from anywhere -------------------------------------------------------------

def test_the_page_is_self_contained():
    page = _page_html()
    # The booth PC may be offline: no script, sheet, font or picture from elsewhere.
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", page)
    assert "@import" not in page and not re.search(r"url\(\s*['\"]?(https?:)?//", page)
    assert "<link" not in page.lower()


def test_every_typing_field_is_the_booths_keyboards_and_not_windows():
    page = _page_html()
    fields = re.findall(r"<input[^>]*>", page)
    assert len(fields) == 4                       # + the pairing sheet's PIN (28 Nov)
    for tag in fields:
        # inputmode="none": Windows' own touch keyboard (tablet mode) must not come up over this one.
        assert 'data-kb="' in tag and 'inputmode="none"' in tag, tag
    pins = [t for t in fields if 'data-kb="pin"' in t]
    assert 'id="pin"' in pins[0] and 'id="pairPin"' in pins[1]


# ---- the keyboard -----------------------------------------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
def test_the_name_screen_brings_the_keyboard_up_and_it_types_into_the_name(booth, size):
    b = booth(size=size).open().to_name()
    assert b.kb_up() and b.focused() == "name"
    b.type("anan w")
    assert b.value() == "Anan W"                       # a capital at each word, as a phone keyboard does
    assert b.focused() == "name"                      # a key never takes the focus
    b.key("back")
    assert b.value() == "Anan "
    # Typing is a keystroke to the page: the server's 90 s clock hears it (/alive).
    assert any(path == "/alive" for path, _ in b.posts)
    b.close()


def test_thai_layout_with_shift_for_the_upper_row(booth):
    b = booth().open().to_name()
    b.key("lang")
    b.type("กา")
    b.key("shift")
    b.key("ซ")                                        # ซ is on the shifted layer of Kedmanee
    b.key("ิ")
    assert b.value() == "กาซิ"
    assert b.page.locator('#kb [data-k="ซ"]').count() == 0      # shift lets go after one letter
    b.close()


def test_the_keyboard_keeps_maxlength(booth):
    b = booth().open().to_name()
    b.page.evaluate("document.getElementById('name').value = 'x'.repeat(38)")
    b.type("abc")
    assert b.value().lower() == "x" * 38 + "ab"       # maxlength=40, as the server will cut it
    b.close()


def test_a_handed_over_name_is_replaced_by_the_first_key(booth):
    b = booth(claim="Anan Wongsa").open("#handoff").to_name()
    assert b.value() == "Anan Wongsa" and b.kb_up()
    b.type("nick")
    assert b.value() == "Nick"
    b.close()


@pytest.mark.parametrize("size", SIZES + [(1280, 800)])       # + a landscape desktop (Parsec, a rehearsal PC)
def test_the_keyboard_never_covers_the_field_its_words_or_its_buttons(booth, size):
    # The tallest name screen: handed over from check-in (one more line), after a refusal (its reason).
    b = booth(size=size, claim="Anan Wongsa", save={"ok": False, "reason": "ชื่อนี้มีอยู่แล้ว — เติมนามสกุลหรืออักษรย่อ"})
    b.open("#handoff").to_name()
    b.page.locator("#save").tap()
    b.page.wait_for_timeout(200)
    assert b.kb_up() and b.focused() == "name"         # back up for the fix
    top = b.box("#kb")["y"]
    # (The hand-over's "the name you registered with" steps aside while a refusal is said: one line that matters.)
    assert b.page.locator("#nameFrom").is_hidden()
    for sel in ("#name", "#nameWhy", "#save", "#dropName"):
        box = b.box(sel)
        assert box["y"] + box["height"] <= top, (sel, box, top)
    assert b.page.locator("#nameWhy").inner_text().startswith("ชื่อนี้มีอยู่แล้ว")
    b.close()


@pytest.mark.parametrize("size", SIZES)
def test_the_staff_pin_gets_digits_and_the_panel_stays_above_the_keyboard(booth, size):
    b = booth(size=size).open()
    b.page.locator("#staffBtn").tap()
    b.page.locator("#pin").tap()
    assert b.kb_up()
    assert b.page.locator('#kb [data-k="q"]').count() == 0 and b.page.locator('#kb [data-k="0"]').count() == 1
    b.type("4321")
    assert b.value("#pin") == "4321"
    top = b.box("#kb")["y"]
    for sel in ("#pin", "#revoke"):
        box = b.box(sel)
        assert box["y"] + box["height"] <= top, (sel, box, top)
    b.page.locator("#revokeName").tap()
    assert b.page.locator('#kb [data-k="q"]').count() == 1     # the name field gets letters
    b.close()


def test_the_pin_pad_does_not_light_the_key_pressed(booth):
    """Review 27 Nov: the keys glow as they are pressed (`down`), and a digit that glows spells the staff PIN out for
    whoever stands behind them -- the field shows dots for the same reason. Letters still answer the finger."""
    b = booth().open()
    b.page.evaluate("""() => { window.__lit = [];
      new MutationObserver(ms => ms.forEach(m => {
        if (m.target.classList && m.target.classList.contains('down')) window.__lit.push(m.target.getAttribute('data-k'));
      })).observe(document.getElementById('kb'), {subtree: true, attributes: true, attributeFilter: ['class']}); }""")
    b.page.locator("#staffBtn").tap()
    b.page.locator("#pin").tap()
    b.type("4321")
    b.key("back")
    assert b.value("#pin") == "432"
    assert b.page.evaluate("window.__lit") == []
    b.page.locator("#revokeName").tap()                # a name: its keys light as before (the watch sees them)
    b.key("a")
    assert b.page.evaluate("window.__lit") == ["a"]
    b.close()


def test_done_puts_it_away_without_pressing_what_is_under_it(booth):
    # At 768 wide "Done" sits over the staff button in the corner: the tap's click used to open the staff panel.
    b = booth(size=(768, 1366)).open().to_name()
    b.type("ab")
    b.key("done")
    b.page.wait_for_timeout(200)
    assert not b.kb_up()
    assert b.page.evaluate("document.getElementById('staff').classList.contains('on')") is False
    assert b.value() == "Ab"
    b.page.locator("#name").tap()                     # a tap on the field brings it back
    assert b.kb_up()
    b.close()


def test_a_real_keyboard_types_as_before_and_puts_this_one_away(booth):
    b = booth().open().to_name()
    b.page.keyboard.type("Bo")
    assert b.value() == "Bo" and not b.kb_up()        # Parsec: the screen is the staff's again
    b.page.keyboard.press("Enter")                    # Enter does what Save does
    b.page.locator("#sName.is-done").wait_for(timeout=3000)     # saved: said in place (there is no DONE page)
    assert ("/save", {"lang": "en", "name": "Bo"}) in b.posts
    b.close()


def test_a_guest_who_walked_off_mid_name_leaves_no_keyboard_behind(booth):
    b = booth().open().to_name()
    b.type("ab")
    b.page.evaluate("window.__skew = 100000")          # 90 s with nobody touching it
    b.page.locator("#sWelcome.on").wait_for(timeout=3000)
    assert not b.kb_up()
    assert b.page.evaluate("document.body.classList.contains('kb-up')") is False
    b.close()


# ---- the staff panel and the way back to check-in (review 27 Nov) -----------------------------------------------

CHECKIN = "https://checkin.example.test/kiosk"          # a stand-in for the check-in kiosk (routed, never fetched)


def _with_check_in(b):
    """The booth program naming the check-in page it hands guests back to (BOOTH_RETURN_URL, its /status)."""
    b.ctx.route(BASE + "status", lambda route: route.fulfill(json={
        "pending": 0, "robot": "ok", "return_url": CHECKIN, "camera": None, "late_refused": 0}))
    b.ctx.route(CHECKIN + "**", lambda route: route.fulfill(status=200, content_type="text/html", body="check-in"))
    return b


def _staff_open(b):
    return b.page.evaluate("document.getElementById('staff').classList.contains('on')")


def test_a_welcome_nobody_was_handed_to_goes_back_to_check_in(booth):
    """A booth the check-in kiosk hands guests to rests on check-in. Its own welcome reached without a hand-over --
    "Back" from the staff's register, a reload -- used to stay there for good, check-in gone for every guest after
    (review 27 Nov), then for 30 s. Since the owner's word of 27 Nov night ("หน้านี้ไม่ต้อง ก็มันจะมีหน้าให้เลือกว่าจะ
    สแกนหรือไม่" -- check-in asks that question) such a booth has no welcome at all: back at once, told "idle"."""
    b = _with_check_in(booth())
    p = b.page
    p.goto(BASE)
    p.wait_for_url(CHECKIN + "#booth=idle", timeout=3000)
    b.ctx.close()


def test_a_welcome_with_no_check_in_to_go_back_to_stays(booth):
    b = booth().open()
    b.page.evaluate("window.__skew = 200000")
    b.page.wait_for_timeout(1300)
    assert b.page.url.startswith(BASE) and b.page.locator("#sWelcome.on").count() == 1
    b.close()


def test_the_staff_panel_keeps_nothing_for_the_next_guest_after_an_idle_reset(booth):
    """Review 27 Nov: the panel never closed by itself. A PIN typed into it outlived a guest's idle reset, for the next
    person to press "withdraw" with, and so did the turn PIN held for a minute and a name typed to withdraw."""
    b = booth().open()
    p = b.page
    p.locator("#staffBtn").tap()
    p.locator("#revokeName").tap()
    b.type("ab")
    p.locator("#pin").tap()
    b.type("4321")
    b.key("done")
    p.locator("#rotate").tap()                                 # the turn: the PIN held for the next quarter
    for _ in range(40):
        if any(path == "/camera/rotate" for path, _ in b.posts):
            break
        p.wait_for_timeout(50)
    assert [body for path, body in b.posts if path == "/camera/rotate"] == [{"lang": "en", "rotate": 90, "pin": "4321"}]
    p.locator("#pin").tap()
    b.type("4321")                                             # typed again, and left there
    b.key("done")
    p.locator("#begin").tap()                                  # a guest starts, and walks off
    p.locator("#sNotice.on").wait_for()
    p.evaluate("window.__skew = 100000")
    p.locator("#sWelcome.on").wait_for(timeout=3000)
    assert not _staff_open(b)
    assert b.value("#pin") == "" and b.value("#revokeName") == ""
    p.evaluate("window.__skew = 0")
    p.locator("#staffBtn").tap()                               # the next person to open it: no PIN of anybody's
    p.locator("#rotate").tap()
    p.wait_for_function("!document.getElementById('kb').hidden")
    assert len([1 for path, _ in b.posts if path == "/camera/rotate"]) == 1
    assert "PIN" in p.locator("#staffSay").inner_text()
    # Any way home, not only a walk-off (the panel touched a moment ago, so its own minute is not what closes it):
    # a PIN typed, then a guest who starts and says "No thanks".
    b.type("4321")
    b.key("done")
    p.locator("#begin").tap()
    p.locator("#sNotice.on").wait_for()
    p.locator("#no").tap()
    p.locator("#sWelcome.on").wait_for()
    assert not _staff_open(b) and b.value("#pin") == ""
    b.close()


def test_the_staff_panel_closes_itself_after_a_minute_without_a_touch_inside(booth):
    b = booth().open()
    p = b.page
    p.locator("#staffBtn").tap()
    p.wait_for_function("document.getElementById('svideo').srcObject !== null")   # its camera check is on
    p.evaluate("window.__peek = document.getElementById('svideo').srcObject")
    p.locator("#pin").tap()
    b.type("43")
    b.key("done")
    p.evaluate("window.__skew = 40000")
    p.locator("#staffScreen").tap()                            # a touch inside it: another minute
    p.evaluate("window.__skew = 90000")
    p.wait_for_timeout(1300)
    assert _staff_open(b) and b.value("#pin") == "43"
    p.locator(".brand").tap()                                  # a touch elsewhere does not keep it open
    p.evaluate("window.__skew = 101000")
    p.wait_for_function("!document.getElementById('staff').classList.contains('on')", timeout=3000)
    assert b.value("#pin") == ""
    assert p.evaluate("document.getElementById('svideo').srcObject") is None
    assert p.evaluate("window.__peek.getTracks().every(t => t.readyState === 'ended')")   # the camera let go
    b.close()


# ---- the portrait screens -----------------------------------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
def test_every_screen_fills_the_portrait_panel_with_finger_sized_buttons(booth, size):
    b = booth(size=size).open()
    p = b.page

    def check(screen):
        assert p.evaluate("document.documentElement.scrollWidth") <= size[0], screen     # no sideways scroll
        for el in p.locator("#%s button:visible, #langs button" % screen).all():
            box = el.bounding_box()
            assert box["height"] >= 48 and box["width"] >= 48, (screen, el.inner_text(), box)
            assert box["y"] + box["height"] <= size[1], (screen, el.inner_text(), box)       # on screen, no scrolling

    check("sWelcome")
    start = b.box("#begin")
    # One kind of button on every screen (owner 27 Nov night, the button rows): Start alone is one of a pair's
    # buttons, centred, not a full-width bar.
    assert start["width"] >= 0.4 * size[0] and start["height"] >= 80
    begin = start
    p.locator("#begin").tap()
    p.locator("#sNotice.on").wait_for()
    check("sNotice")
    agree = b.box("#yes")
    assert abs(agree["height"] - begin["height"]) <= 1      # one height everywhere (the notice's card is wider)
    notice = b.box("#noticeText")
    # The notice reads in a panel of its own from the top, the buttons right under it in a standing hand's reach (owner
    # 27 Nov: "ปุ่มกดมันจะต่ำเกินไปไหม" -- it used to take the screen down to "I agree" at 92 %; tests/test_booth_reach.py).
    assert notice["height"] >= 0.22 * size[1] and notice["y"] <= 0.2 * size[1]
    # Long notice: until its end is in sight, the screen says there is more.
    assert p.locator("#more").is_visible()
    p.evaluate("const n = document.getElementById('noticeText'); n.scrollTop = n.scrollHeight")
    p.wait_for_timeout(100)
    assert not p.locator("#more").is_visible()
    p.locator("#yes").tap()
    p.locator("#sTips.on").wait_for()
    check("sTips")
    p.locator("#scanGo").tap()
    p.locator("#sName.on").wait_for(timeout=5000)
    # A refusal is read from a metre: not the browser's 16 px it used to be.
    assert float(p.evaluate("getComputedStyle(document.getElementById('nameWhy')).fontSize")[:-2]) >= 20
    assert p.locator("#progress li.on").inner_text().strip().startswith("3")
    b.close()


def test_a_short_notice_has_no_hint_and_the_progress_follows_the_screens(booth):
    b = booth(notice="Short notice.").open()
    p = b.page
    assert not p.locator("#progress").is_visible()    # the first screen: no steps yet
    p.locator("#begin").tap()
    p.locator("#sNotice.on").wait_for()
    assert not p.locator("#more").is_visible()
    assert p.locator("#progress li.on").inner_text().strip().startswith("1")
    b.close()


# ---- the floating keyboard (owner 27 Nov: "คีย์บอร์ดขอแบบลอยได้ไหม บางที่ถ้าเป็นตามรูปจะต่ำเกิน ... ให้เขาสามารถปรับ
# คีย์บอร์ดได้ตามที่เขาสะดวก แล้วมันก็จะขึ้นแบบนั้นทุกครั้ง") ------------------------------------------------------

STORE = "emma-booth-keyboard"
OLD_KEY = 0.052 * 1920                        # the docked keyboard's key on the 1080 x 1920 panel (5.2vh)


def _centre(box):
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _drag_to(b, x, y, check=None):
    """The grip dragged with a pointer to (x, y) (a mouse: Playwright's touch has no drag). `check` runs mid-drag."""
    g = b.box("#kb .grip .bar")
    p = b.page
    p.mouse.move(g["x"] + g["width"] / 2, g["y"] + g["height"] / 2)
    p.mouse.down()
    p.mouse.move(x, y, steps=12)
    mid = check() if check else None
    p.mouse.up()
    b.drop = (x, y)
    p.wait_for_timeout(100)
    return mid


def _drag_by(b, dx, dy, check=None):
    g = b.box("#kb .grip .bar")
    return _drag_to(b, g["x"] + g["width"] / 2 + dx, g["y"] + g["height"] / 2 + dy, check)


def _stored(b):
    return b.page.evaluate("k => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return 'bad'; } }",
                           STORE)


def _scale(b):
    return float(b.page.get_attribute("#kb", "data-scale"))


def _at_home(b):
    """Where it opens by default on the booth's panel: centred, its foot on the floor of a standing guest's reach
    (--reach-bottom: owner 27 Nov, "ปุ่มกดมันจะต่ำเกินไปไหม" -- it used to open centred at 64 %, its keys down to 77 %)."""
    kb = b.box("#kb")
    floor = b.page.evaluate("parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--reach-bottom'))")
    assert floor == 64
    assert abs(_centre(kb)[0] - 540) <= 2 and abs(kb["y"] + kb["height"] - floor / 100 * 1920) <= 2, kb


def _reach(b):
    """The page's reach band in px (--reach-top / --reach-bottom), or None on a page without one."""
    v = b.page.evaluate("""() => { const cs = getComputedStyle(document.documentElement);
      return [cs.getPropertyValue('--reach-top'), cs.getPropertyValue('--reach-bottom')].map(v => v.trim()); }""")
    if not all(v):
        return None
    return tuple(float(x[:-2]) / 100 * b.page.viewport_size["height"] for x in v)


def _in_reach(b, sel="#kb"):
    """All of `sel` (the keyboard: its grip, its keys, its edge) inside the reach band."""
    top, bottom = _reach(b)
    box = b.box(sel)
    return box["y"] >= top - 0.5 and box["y"] + box["height"] <= bottom + 0.5


def _kept_in_reach(b):
    """The kept centre, with the keyboard as drawn now, inside the reach band."""
    kept, (top, bottom), h = _stored(b), _reach(b), b.box("#kb")["height"]
    size = b.page.viewport_size["height"]
    return kept["cy"] is None or (kept["cy"] * size - h / 2 >= top - 1 and kept["cy"] * size + h / 2 <= bottom + 1)


def _on_screen(b, size):
    kb = b.box("#kb")
    return kb["x"] >= 0 and kb["y"] >= 0 and kb["x"] + kb["width"] <= size[0] and kb["y"] + kb["height"] <= size[1]


@pytest.mark.parametrize("size", [(1080, 1920), (1280, 800)])
def test_the_keyboard_floats_smaller_and_mid_screen(booth, size):
    b = booth(size=size).open().to_name()
    kb, (w, h) = b.box("#kb"), size
    assert kb["width"] <= min(0.88 * w, 820) + 1 and kb["width"] < w - 40          # a panel, not a full-width bar
    assert abs(_centre(kb)[0] - w / 2) <= 2                                          # centred
    assert _on_screen(b, size)
    if size == (1080, 1920):
        assert kb["y"] > 0.3 * h and kb["y"] + kb["height"] < 0.88 * h             # mid-screen, off the bottom edge
        key = b.box('#kb [data-k="q"]')
        assert 0.75 * OLD_KEY <= key["height"] <= 0.86 * OLD_KEY, key              # 15-20% shorter than the old keys
    for sel in ('[data-size="-1"]', '[data-size="1"]'):
        box = b.box("#kb " + sel)
        assert box["width"] >= 48 and box["height"] >= 48, sel
    b.close()


def test_the_pin_pad_floats_too_and_narrower(booth):
    b = booth().open()
    b.page.locator("#staffBtn").tap()
    b.page.locator("#pin").tap()
    pad = b.box("#kb")
    assert pad["width"] <= 400 + 1 and abs(_centre(pad)[0] - 540) <= 2
    b.close()


def test_the_grip_moves_it_and_the_screen_edges_stop_it(booth):
    b = booth().open().to_name()
    before = b.box("#kb")
    # Up and left: inside the reach band (it opens with its foot on the band's floor; the band's edges stop it on the
    # portrait panel -- test_one_guests_drag_or_size_never_takes_the_keyboard_out_of_reach below).
    focus = _drag_by(b, -100, -150, check=lambda: (b.focused(), b.kb_up()))
    assert focus == ("name", True)                    # mid-drag: the field keeps the focus and the keyboard stays up
    after = b.box("#kb")
    assert abs(after["x"] - (before["x"] - 100)) <= 3 and abs(after["y"] - (before["y"] - 150)) <= 3
    assert b.focused() == "name"
    _drag_to(b, 1, 1919)                              # towards the bottom-left corner, and past it
    assert _on_screen(b, (1080, 1920)) and _in_reach(b)
    _drag_to(b, 1079, 1)                              # the top-right corner
    assert _on_screen(b, (1080, 1920)) and _in_reach(b)
    b.type("ab")                                      # it still types where it went
    assert b.value() == "Ab" and b.focused() == "name"
    b.close()


def test_on_a_landscape_monitor_only_the_screen_edges_stop_it(booth):
    """No reach band on a desk monitor or Parsec: dragged and sized as it always was."""
    size = (1280, 800)
    b = booth(size=size).open().to_name()
    _drag_to(b, size[0] / 2, size[1] - 1)
    kb = b.box("#kb")
    assert _on_screen(b, size) and kb["y"] + kb["height"] >= size[1] - 12      # down to the screen's foot
    seen = []
    for _ in range(3):
        b.page.locator('#kb [data-size="1"]').tap()
        seen.append(_scale(b))
    assert seen == [1.1, 1.25, 1.25] and _stored(b)["s"] == 1.25
    b.close()


@pytest.mark.parametrize("capture", [True, False])
def test_a_drag_that_ends_over_a_button_does_not_press_it(booth, capture):
    b = booth()
    if not capture:                                   # a browser that refuses pointer capture: the finger leaves the grip
        b.ctx.add_init_script("Element.prototype.setPointerCapture = function () { throw new Error('no capture'); };")
    b.open().to_name()
    # Every click that reaches the page (the guard stops the drag's own in the capture phase, before this hears it).
    b.page.evaluate("window.__clicks = []; window.addEventListener('click', e => window.__clicks.push(e.target.id || e.target.tagName))")
    cancel = b.box("#dropName")
    _drag_to(b, cancel["x"] + cancel["width"] / 2, cancel["y"] + cancel["height"] / 2)
    b.page.wait_for_timeout(300)
    # Chromium fires a click where the mouse lifts at the end of a drag (as after "Done"): that one is the drag's.
    assert b.page.evaluate("window.__clicks") == []
    assert b.page.locator("#sName.on").count() == 1   # still on the name: the drop was the drag's, not Cancel's
    assert not any(path == "/cancel" for path, _ in b.posts)
    assert b.page.evaluate("document.getElementById('kb').classList.contains('moving')") is False   # the drag ended
    kept = _stored(b)
    assert kept is not None and kept["s"] == 1         # and where it was dropped is kept
    b.page.wait_for_timeout(900)
    b.page.locator("#dropName").tap()                  # after that, a tap is a tap
    b.page.locator("#sWelcome.on").wait_for()
    b.close()


def test_a_drag_whose_finger_leaves_the_grip_still_ends(booth):
    """No pointer capture and one jump off the grip: the grip never hears the lift -- the drag ends anyway (it used to
    stay "moving" until the next lift on the grip), and nothing under the finger is pressed."""
    b = booth()
    b.ctx.add_init_script("Element.prototype.setPointerCapture = function () { throw new Error('no capture'); };")
    b.open().to_name()
    g, cancel = b.box("#kb .grip .bar"), b.box("#dropName")
    p = b.page
    p.mouse.move(g["x"] + g["width"] / 2, g["y"] + g["height"] / 2)
    p.mouse.down()
    p.mouse.move(cancel["x"] + cancel["width"] / 2, cancel["y"] + cancel["height"] / 2, steps=1)
    p.mouse.up()
    p.wait_for_timeout(300)
    assert p.evaluate("document.getElementById('kb').classList.contains('moving')") is False
    assert p.locator("#sName.on").count() == 1 and not any(path == "/cancel" for path, _ in b.posts)
    assert b.focused() == "name" and b.kb_up()
    b.close()


def test_a_minus_and_a_plus_step_the_size_within_its_bounds(booth):
    b = booth(size=(1280, 800)).open().to_name()          # a monitor: no reach band, the whole range
    p = b.page
    w0, k0 = b.box("#kb")["width"], b.box('#kb [data-k="q"]')["height"]
    seen = [_scale(b)]
    for _ in range(3):
        p.locator('#kb [data-size="1"]').tap()
        seen.append(_scale(b))
    assert seen == [1, 1.1, 1.25, 1.25]
    assert b.box("#kb")["width"] > w0 and b.box('#kb [data-k="q"]')["height"] > k0
    assert _on_screen(b, (1280, 800))
    b.close()
    # The booth's portrait panel (A+ stops where it still fits in reach: the test below): A- all the way down.
    b = booth().open().to_name()
    p = b.page
    for _ in range(6):
        p.locator('#kb [data-size="-1"]').tap()
    assert _scale(b) == 0.8
    assert b.focused() == "name"                      # the size buttons never take the focus
    # Smallest, Thai too (twelve keys a row): every key still a finger, every letter still readable.
    for layout in ("en", "th"):
        if layout == "th":
            b.key("lang")
        for key in p.locator("#kb .k").all():
            box = key.bounding_box()
            assert box["width"] >= 47.5 and box["height"] >= 48, (layout, key.get_attribute("data-k"), box)
        assert float(p.evaluate("getComputedStyle(document.querySelector('#kb .k')).fontSize")[:-2]) >= 18
    b.close()


def test_where_it_is_and_how_big_are_kept_and_put_back_after_a_reload(booth):
    b = booth().open().to_name()
    _drag_by(b, -200, -150)                           # up over the field's buttons: kept so
    b.page.wait_for_timeout(900)                      # (past the drop's own click guard)
    b.page.locator('#kb [data-size="-1"]').tap()      # placed again, it steps aside under Save...
    b.page.wait_for_timeout(300)
    # ...and the tap's click is the keyboard's, not Save's, now under the finger (found 27 Nov: it saved the name).
    assert b.page.locator("#sName.on").count() == 1 and not any(path == "/save" for path, _ in b.posts)
    where = _centre(b.box("#kb"))
    kept = _stored(b)
    assert kept["s"] == 0.9 and 0 <= kept["cx"] <= 1 and 0 <= kept["cy"] <= 1
    assert set(kept) == {"v", "cx", "cy", "s"}             # the booth's setting: nothing of the guest's
    assert b.page.evaluate("Object.keys(localStorage)") == [STORE]
    b.key("done")
    b.page.wait_for_timeout(150)
    b.page.locator("#name").tap()                     # the next open: the same place, the same size
    assert b.kb_up() and _scale(b) == 0.9
    again = _centre(b.box("#kb"))
    assert abs(again[0] - where[0]) <= 2 and abs(again[1] - where[1]) <= 2
    b.page.reload()                                   # the kiosk profile keeps it for the next guest
    b.page.wait_for_timeout(250)
    b.to_name()
    assert _scale(b) == 0.9
    again = _centre(b.box("#kb"))
    assert abs(again[0] - where[0]) <= 2 and abs(again[1] - where[1]) <= 2
    b.close()


@pytest.mark.parametrize("raw", ["not json", '{"cx": "x", "cy": 5, "s": 9}', '{"cx": -1, "cy": 0.5, "s": 0.3}',
                                 "[1, 2]", "null", '{"cx": 0.5}', '{"v": 1, "cx": "0.2", "cy": null, "s": "1.1"}'])
def test_a_bad_kept_setting_is_the_default(booth, raw):
    """Each value is taken only when it is one the keyboard could have kept: a number in range, a listed scale."""
    b = booth().open()
    b.page.evaluate("([k, v]) => localStorage.setItem(k, v)", [STORE, raw])
    b.to_name()
    assert _scale(b) == 1
    _at_home(b)
    b.close()


def test_storage_that_throws_is_the_default_and_nothing_breaks(booth):
    b = booth()
    b.ctx.add_init_script("""Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } });""")
    b.open().to_name()
    assert _scale(b) == 1
    _drag_by(b, -100, -100)                           # moving it still works; it is not kept, and that is no error
    b.page.locator('#kb [data-size="-1"]').tap()
    assert _scale(b) == 0.9
    b.close()                                         # asserts no page error


def test_a_kept_corner_is_put_back_on_the_screen(booth):
    b = booth(size=(768, 1366)).open()
    b.page.evaluate("k => localStorage.setItem(k, JSON.stringify({v: 1, cx: 1, cy: 1, s: 1.25}))", STORE)
    b.to_name()
    # A portrait screen: on it and in reach, at the largest size that stays in reach under the name's buttons.
    assert _scale(b) < 1.25 and _on_screen(b, (768, 1366)) and _in_reach(b)
    # The screen changes size with the keyboard up (Parsec, a rotation): still all on it, and the kept size again
    # (a monitor has no reach band).
    b.page.set_viewport_size({"width": 1280, "height": 800})
    b.page.wait_for_timeout(300)
    assert _on_screen(b, (1280, 800)) and _scale(b) == 1.25
    b.close()


def test_a_kept_place_over_the_field_steps_aside_for_that_open_only(booth):
    b = booth().open().to_name()
    field = b.box("#name")
    over = round(_centre(field)[1] / 1920, 4)
    b.key("done")
    b.page.evaluate("([k, cy]) => localStorage.setItem(k, JSON.stringify({v: 1, cx: 0.5, cy: cy, s: 1}))", [STORE, over])
    b.page.locator("#name").tap()
    assert b.kb_up() and b.focused() == "name"
    top = b.box("#kb")["y"]
    # Below the field and the button that carries on (a refused name is said above the field now, in its words).
    for sel in ("#name", "#save", "#dropName"):
        box = b.box(sel)
        assert box["y"] + box["height"] <= top, (sel, box, top)
    assert _stored(b)["cy"] == over                    # the person's place is still the kept one
    b.close()


def test_the_staffs_reset_puts_it_back_where_it_starts(booth):
    b = booth().open().to_name()
    _drag_by(b, -200, -150)
    b.page.locator('#kb [data-size="-1"]').tap()
    b.page.locator('#kb [data-size="-1"]').tap()
    assert _stored(b)["s"] == 0.8
    b.key("done")
    b.page.wait_for_timeout(150)
    b.page.locator("#staffBtn").tap()
    reset = b.box("#kbReset")
    assert reset["height"] >= 48 and reset["width"] >= 48
    b.page.locator("#kbReset").tap()
    assert _stored(b) is None
    assert "เริ่มต้น" in b.page.locator("#staffSay").inner_text()
    b.page.locator("#staffBtn").tap()
    b.page.locator("#name").tap()
    assert _scale(b) == 1
    _at_home(b)
    b.close()


@pytest.mark.timeout(90)                                 # three guests' worth of reloads and drags, in a browser
@pytest.mark.parametrize("size", SIZES)
def test_one_guests_drag_or_size_never_takes_the_keyboard_out_of_reach(booth, size):
    """Review 27 Nov: one guest's drag to the foot of the screen was kept (cy 0.86), and every later guest's keys
    opened at 76-99 % of the height -- below a standing hand, for the rest of the event; A+ at its largest on the name
    screen stepped the keyboard under Save and down to 69 %, and that size was kept too. On the portrait panel the
    band's edges stop a drag as the screen's do, A+ stops at the largest size that still fits in reach under the
    name's buttons, and a place or size kept from before is put back inside the band."""
    w, h = size
    b = booth(size=size).open().to_name()
    p = b.page
    assert _in_reach(b)
    _drag_to(b, w / 2, h - 5)                                   # one guest: all the way down
    assert _in_reach(b) and _kept_in_reach(b)
    p.reload()
    p.wait_for_timeout(250)
    b.to_name()                                                 # the next guest
    assert _in_reach(b)
    for _ in range(3):                                          # one guest: as big as it goes
        p.locator('#kb [data-size="1"]').tap()
    assert _in_reach(b) and _kept_in_reach(b)
    assert "off" in p.locator('#kb [data-size="1"]').get_attribute("class").split()     # A+ says it stops
    kb = b.box("#kb")
    for sel in ("#name", "#save", "#dropName"):                 # and it still covers none of the name's own
        box = b.box(sel)
        assert box["y"] + box["height"] <= kb["y"], (sel, box, kb)
    p.reload()
    p.wait_for_timeout(250)
    b.to_name()
    assert _in_reach(b)
    # Smallest, dropped on the band's floor, then one size up (it grows around its centre): what is kept is a place
    # where the bigger keyboard is still in reach, not the smaller one's centre.
    for _ in range(2):
        p.locator('#kb [data-size="-1"]').tap()
    p.wait_for_timeout(900)
    _drag_to(b, w / 2, h - 5)
    p.wait_for_timeout(900)
    p.locator('#kb [data-size="1"]').tap()
    assert _in_reach(b) and _kept_in_reach(b)
    # 0.9 on both since 28 Nov (the field moved into its plate and the smaller screen scales with the page: room for
    # 0.9 there too; it used to be 0.8 only) -- what matters is the line above: in reach, and kept in reach
    assert _scale(b) == 0.9
    # A place and a size kept before this rule (the reviewer's: one drag, then A+ at the largest).
    p.evaluate("k => localStorage.setItem(k, JSON.stringify({v: 1, cx: 0.5, cy: 0.86, s: 1.25}))", STORE)
    p.reload()
    p.wait_for_timeout(250)
    b.to_name()
    assert _in_reach(b) and p.evaluate("scrollY") == 0
    save = b.box("#save")
    assert save["y"] + save["height"] <= b.box("#kb")["y"]
    # The staff's PIN pad: in reach too.
    p.locator("#dropName").tap()
    p.locator("#sWelcome.on").wait_for()
    p.locator("#staffBtn").tap()
    p.locator("#pin").tap()
    assert b.kb_up() and _in_reach(b)
    b.close()


def test_the_tallest_name_screen_keeps_its_keyboard_in_reach_and_off_the_field(booth):
    """Handed over from check-in (one more line) and refused (its reason): the keyboard used to step under Save and
    down to 67 % of the height. Now it opens smaller, in reach, and covers nothing of the name's."""
    b = booth(claim="Anan Wongsa", save={"ok": False, "reason": "ชื่อนี้มีอยู่แล้ว — เติมนามสกุลหรืออักษรย่อ"})
    b.open("#handoff").to_name()
    b.page.locator("#save").tap()
    b.page.wait_for_timeout(250)
    assert b.kb_up() and _in_reach(b) and b.page.evaluate("scrollY") == 0
    top = b.box("#kb")["y"]
    # (The hand-over's "the name you registered with" steps aside while a refusal is said: one line that matters.)
    assert b.page.locator("#nameFrom").is_hidden()
    for sel in ("#name", "#nameWhy", "#save", "#dropName"):
        box = b.box(sel)
        assert box["y"] + box["height"] <= top, (sel, box, top)
    b.close()


def test_escape_and_a_changed_screen_still_put_it_away(booth):
    b = booth().open().to_name()
    _drag_by(b, 0, -150)
    b.page.keyboard.press("Escape")
    assert not b.kb_up() and b.focused() == "name"
    b.page.locator("#name").tap()                     # a tap on the field it is still in brings it back
    b.page.wait_for_function("!document.getElementById('kb').hidden")
    b.page.locator("#dropName").tap()                  # the screen goes: no keyboard for a field nobody sees
    b.page.locator("#sWelcome.on").wait_for()
    assert not b.kb_up() and b.page.evaluate("document.body.classList.contains('kb-up')") is False
    b.close()


def test_a_guest_kept_under_a_second_name_or_held_is_told_so(booth):
    """Owner 28 Nov: every scan kept. The second "ต้น" is kept as "ต้น -2": the done screen says the name it was kept
    under, the one to give for a withdrawal (review: nobody was told, and the staff withdrew the first ต้น). A scan the
    robot holds for the staff is not told "Emma will greet you by name"."""
    b = booth(save={"ok": True, "robot": "held", "renamed": True, "name": "ต้น -2", "photo": False})
    b.open().to_name()
    b.page.locator("#name").fill("ต้น")
    b.page.locator("#save").tap()
    b.page.locator("#sName.is-done").wait_for(timeout=5000)
    text = b.page.locator("#doneText").inner_text()
    assert "staff will check" in text or "ทีมงานจะตรวจ" in text
    assert "greet you by name." not in text.split("\n")[0] or "check" in text
    said = b.page.locator("#doneAs")
    assert said.is_visible() and "ต้น -2" in said.inner_text()
    b.close()
    plain = booth(save={"ok": True, "robot": "accepted", "renamed": False, "name": "ต้น", "photo": False})
    plain.open().to_name()
    plain.page.locator("#name").fill("ต้น")
    plain.page.locator("#save").tap()
    plain.page.locator("#sName.is-done").wait_for(timeout=5000)
    assert plain.page.locator("#doneAs").is_hidden()
    plain.close()
