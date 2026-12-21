"""The scan booth's portrait panel, where a standing guest's hand goes (owner 27 Nov 2026, on the 2160 x 3840 preview:
"ปุ่มกดมันจะต่ำเกินไปไหม ... ในรูปที่ถ่ายถ้าเต็มจอมันจะอยู่ด้านล่างเลยนะ", then "อย่าเอาไปไว้ด้านล่างไม่งั้นจะต่ำเกิน
ตู้ก็เท่ากับขนาดจอที่ให้ไปเลย"). The booth is a tall kiosk on a plinth: its panel runs from about 45 cm to 167 cm above
the floor, so the foot of the page is knee height and "I agree" at 92 % of the height sat about 55 cm up.

client/booth.html names the band once (--reach-top / --reach-bottom on :root: comfortable standing touch, about
85-135 cm). On the booth's own page size, 1080 x 1920 CSS (the 2160 x 3840 panel at x2), in English and in Thai, on
every guest screen and state -- the welcome, the long notice, the tips, the scan with a hint, a long hint and its
failure, the name with the keyboard up (as it opens, after a refused name, handed over from check-in), the souvenir
photo's four screens, the saved moment and "not sent to Emma" with its OK (there is no DONE page since 27 Nov night) --
this walks the page as a guest would and checks:

* every control a guest can press is inside the band: buttons, the name field, the photo's frame choices, the
  notice's language switch and its "read on" hint, the welcome's language switch, and the keyboard where it opens;
* each screen's white button sits at hand height (its middle no lower than 56 % of the page);
* nothing a guest reads is below the band, and the page never scrolls;
* THE ACTION ROW (owner 27 Nov night, circling "Cancel | Start scan": "เช็คด้วยพวกนี้ ... การวางตำแหน่งด้วย"): under its
  plate, 24 px below it, its outer edges on the plate's edges; two buttons of one width and height, or one alone of the
  same size, centred; every button its own words over the other language, both centred.

Not checked, on purpose: the staff's corner (staff only), and the top bar's EN | ไทย after the welcome screen (the
check-in kiosk's place for it; every line there is in both languages, and the notice carries its own switch in reach).

The booth program is stood in for by routes, the camera by Chromium's fake device: nothing here is anybody's face."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest

from tests.test_booth_keyboard import chromium  # noqa: F401 -- the module-scoped browser fixture

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:18787/"           # never answered by a socket: every request is routed below
THEME = ROOT / "client" / "assets" / "booth-theme"
FRAMES = ROOT / "data" / "booth" / "frames"
#: The notice guests read now (v2 since 28 Nov: about twice v1's length -- the screen must still reach its buttons).
NOTICE = ROOT / "data" / "policies" / "event-guest-v2.txt"
SIZE = (1080, 1920)                        # the booth's page: the 2160 x 3840 panel at x2 (booth_app's scale flag)
PRIMARY_MIDDLE = 0.56                      # the white button's middle, at most this far down the page
#: The screens whose buttons are an action row under a plate (the photo's screens lay theirs beside the picture).
ROW_SCREENS = {"sNotice", "sTips", "sScan", "sName"}

#: Everything a guest can press on the screen that is on, the welcome's language switch, and the keyboard's keys.
TARGETS = """() => {
  const vis = el => { const r = el.getBoundingClientRect(); if (!r.width || !r.height) return null;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || +cs.opacity === 0) return null; return r; };
  const out = [], on = document.querySelector('.screen.on');
  const add = (el, what) => { const r = vis(el); if (r) out.push({what, top: r.top, bottom: r.bottom,
    go: el.matches('button.go')}); };
  on.querySelectorAll('button, input, select, a, [role=button]').forEach(el => add(el, el.id || el.getAttribute('data-frame') || el.tagName));
  if (on.id === 'sWelcome') document.querySelectorAll('#langs button').forEach(el => add(el, 'langs:' + el.dataset.lang));
  const kb = document.getElementById('kb');
  if (!kb.hidden) kb.querySelectorAll('[data-k], [data-size], .grip').forEach(el =>
    add(el, 'kb:' + (el.getAttribute('data-k') || el.getAttribute('data-size') || 'grip')));
  return out; }"""

#: The action row of the screen that is on, against the plate right above it (the nearest visible element before it).
ROW = """() => {
  const on = document.querySelector('.screen.on'), row = [...on.querySelectorAll('.row')].find(r => r.getClientRects().length);
  if (!row) return null;
  let plate = row.previousElementSibling;
  while (plate && !plate.getClientRects().length) plate = plate.previousElementSibling;
  const box = el => { const r = el.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right,
    width: r.width, height: r.height, mid: (r.left + r.right) / 2}; };
  const buttons = [...row.querySelectorAll('button')].filter(b => b.getClientRects().length).map(b => {
    const l1 = b.querySelector('.l1'), l2 = b.querySelector('.l2');
    return {id: b.id, box: box(b), l1: l1 && box(l1), l2: l2 && l2.textContent ? box(l2) : null}; });
  return {row: box(row), plate: plate && box(plate), plateIsPlate: !!plate && plate.matches('.plate, .glass'), buttons}; }"""
#: The lowest bottom edge of any visible words on the screen that is on.
WORDS_FOOT = """() => { let low = 0;
  document.querySelector('.screen.on').querySelectorAll('*').forEach(el => {
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) return;
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (!r.height || cs.visibility === 'hidden' || +cs.opacity === 0) return;
    low = Math.max(low, r.bottom); });
  return low; }"""

BAND = """() => { const cs = getComputedStyle(document.documentElement);
  return [cs.getPropertyValue('--reach-top').trim(), cs.getPropertyValue('--reach-bottom').trim()]; }"""


def _page_html() -> str:
    return (ROOT / "client" / "booth.html").read_text(encoding="utf-8")


def _notice(lang: str) -> str:
    text = NOTICE.read_text(encoding="utf-8")
    parts = text.split("———— English ————")
    if len(parts) < 2:
        return text
    return parts[1].strip() if lang == "en" else parts[0].strip()


def _framed_jpeg() -> str:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (1080, 1350), (40, 70, 120)).save(out, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


class Booth:
    """The booth program as the page sees it: souvenir photos on with a printer, its pinned frames; `look` and `save`
    are what the camera and the save say next."""

    def __init__(self, browser, html: str):
        doc = json.loads((FRAMES / "frames.json").read_text(encoding="utf-8"))
        self.frames = {"ok": True, "on": True, "frames": [
            {"id": f["id"], "label_en": f["label_en"], "label_th": f["label_th"], "window": list(f["window"]),
             "size": list(doc["size"])} for f in doc["frames"]]}
        self.html, self.preview = html, _framed_jpeg()
        self.look = "face"
        self.save = {"ok": True, "robot": "accepted", "photo": True}
        self.ctx = browser.new_context(viewport={"width": SIZE[0], "height": SIZE[1]}, has_touch=True,
                                       permissions=["camera"])
        self.ctx.add_init_script("Object.defineProperty(window, 'speechSynthesis', {value: undefined});")
        # The stall clock (15 s without a face) is moved by the test, not waited for.
        self.ctx.add_init_script("""(() => { const now = Date.now.bind(Date); window.__skew = 0;
          Date.now = () => now() + window.__skew; })();""")
        self.ctx.route(BASE + "**", self._answer)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(10000)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def _answer(self, route):
        path = route.request.url[len(BASE) - 1:].split("?")[0].split("#")[0]
        body = json.loads(route.request.post_data or "{}") if route.request.method == "POST" else {}
        if path in ("/", "/index.html"):
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=self.html)
        if path.startswith("/theme/"):
            # As booth_app serves them: the listed files with their own types; a licensed face this machine does
            # not have (Kantalad is gitignored) is a 404, as on a booth without it.
            kind, file = {".woff2": "font/woff2", ".otf": "font/otf", ".jpg": "image/jpeg", ".js": "text/javascript"}[Path(path).suffix],                 THEME / path[len("/theme/"):]
            if not file.is_file():
                return route.fulfill(status=404, body="")
            return route.fulfill(status=200, content_type=kind, body=file.read_bytes())
        if path.startswith("/frame/"):
            return route.fulfill(status=200, content_type="image/png", body=(FRAMES / path[len("/frame/"):]).read_bytes())
        if path == "/voice":
            return route.fulfill(status=404, body="")
        look = {"ok": False, "step": "front", "prompt": "Look straight at the camera", "reason": "Come a little closer",
                "also": {"prompt": "มองตรงมาที่กล้อง", "reason": "เข้ามาใกล้อีกนิด"}, "box": [1, 1, 50, 50],
                "steps": [], "turned": []}
        if self.look == "long":                    # the longest hint the booth program gives during the poses
            look.update(reason="That looks like the last picture, move a little",
                        also={"prompt": "มองตรงมาที่กล้อง", "reason": "ภาพนี้เหมือนภาพที่แล้ว ขยับอีกนิด"})
        elif self.look == "none":
            look.update(box=None, reason="")
        elif self.look == "done":
            look = {"ok": True, "step": None, "box": None, "steps": []}
        notice = _notice(body.get("lang", "en"))
        replies = {"/status": {"pending": 0, "robot": "ok", "return_url": None, "camera": None, "late_refused": 0,
                               "photos": True, "printer": True, "pin_set": True},
                   "/start": {"ok": True, "consent_text": notice}, "/lang": {"ok": True, "consent_text": notice},
                   "/consent": dict(look, ok=True), "/look": look, "/capture": {"ok": False},
                   "/save": self.save, "/frames": self.frames, "/claim": {"ok": True, "name": "Anan Wongsa"},
                   "/photo/preview": {"ok": True, "image": self.preview},
                   "/photo": {"ok": True, "id": "p1", "printer": True}}
        return route.fulfill(json=replies.get(path, {"ok": True}))

    # ---- what is checked on every screen ----------------------------------------------------------------------------

    def check(self, where: str, seen: dict):
        p = self.page
        p.wait_for_timeout(450)                    # the screen's own entrance (.6 s) is a fade + 12 px: settle first
        # The page's own band (the test below pins it at 24 / 64 %); a page without one is held to that band too.
        top, bottom = ((float(v[:-2]) if v else d) / 100 * SIZE[1] for v, d in zip(p.evaluate(BAND), (24, 64)))
        bad, primary = [], []
        for t in p.evaluate(TARGETS):
            if t["top"] < top - 0.5 or t["bottom"] > bottom + 0.5:
                bad.append((t["what"], round(100 * t["top"] / SIZE[1], 1), round(100 * t["bottom"] / SIZE[1], 1)))
            if t["go"]:
                primary.append((t["what"], (t["top"] + t["bottom"]) / 2 / SIZE[1]))
        assert not bad, (where, "outside the reach band %.0f-%.0f %%" % (100 * top / SIZE[1], 100 * bottom / SIZE[1]), bad)
        for what, middle in primary:
            assert middle <= PRIMARY_MIDDLE, (where, what, "the white button's middle at %.1f %%" % (100 * middle))
        assert p.evaluate(WORDS_FOOT) <= bottom + 0.5, (where, "words below the reach band")
        assert p.evaluate("document.documentElement.scrollHeight") <= SIZE[1], (where, "the page scrolls")
        if p.evaluate("document.querySelector('.screen.on').id") in ROW_SCREENS:
            self.row_rules(where)
        seen[where] = True

    def row_rules(self, where: str):
        """One placement rule for every action row (see the module's docstring)."""
        r = self.page.evaluate(ROW)
        if r is None and self.page.evaluate("!!document.querySelector('#sName.is-done:not(.is-refused)')"):
            return                                          # saved: a moment with nothing to press
        assert r and r["plateIsPlate"], (where, "the row is not under a plate", r)
        row, plate, buttons = r["row"], r["plate"], r["buttons"]
        assert abs(row["top"] - plate["bottom"] - 24) <= 1, (where, "the gap under the plate", row["top"] - plate["bottom"])
        assert abs(row["left"] - plate["left"]) <= 1 and abs(row["right"] - plate["right"]) <= 1, (where, "edges", row, plate)
        assert buttons, where
        sizes = {(round(b["box"]["width"]), round(b["box"]["height"])) for b in buttons}
        assert len(sizes) == 1, (where, "buttons of different sizes", sizes)
        if len(buttons) == 2:                               # a pair fills the row edge to edge
            assert abs(buttons[0]["box"]["left"] - row["left"]) <= 1 and abs(buttons[1]["box"]["right"] - row["right"]) <= 1
        else:                                               # one alone: the same size, centred
            assert abs(buttons[0]["box"]["mid"] - row["mid"]) <= 1, (where, "a lone button off centre")
        for b in buttons:
            assert b["box"]["height"] >= 0.058 * SIZE[1], (where, b["id"], "a button lower than the others' 112 px")
            if b["l2"]:                                     # its own words over the other language, both centred
                assert b["l2"]["top"] >= b["l1"]["bottom"] - 2, (where, b["id"], "inline, not stacked")
                assert abs(b["l1"]["mid"] - b["box"]["mid"]) <= 2 and abs(b["l2"]["mid"] - b["box"]["mid"]) <= 2, (where, b["id"])

    def close(self):
        assert not self.errors, self.errors
        self.ctx.close()


def walk(browser, html: str, lang: str) -> dict:
    """Every guest screen and state, as a guest goes through them; returns what was checked."""
    seen = {}
    b = Booth(browser, html)
    p = b.page
    try:
        p.goto(BASE)
        p.wait_for_timeout(300)
        if lang == "th":
            p.locator('#langs [data-lang="th"]').tap()
        b.check("welcome", seen)
        p.locator("#begin").tap()
        p.locator("#sNotice.on").wait_for()
        p.wait_for_function("!document.getElementById('more').hidden")      # the long notice: there is more
        b.check("notice", seen)
        p.evaluate("const n = document.getElementById('noticeText'); n.scrollTop = n.scrollHeight")
        p.wait_for_function("document.getElementById('more').hidden")
        b.check("notice read to its end", seen)
        p.locator("#yes").tap()
        p.locator("#sTips.on").wait_for()
        b.check("tips", seen)
        p.locator("#scanGo").tap()
        p.locator("#sScan.on").wait_for()
        p.wait_for_function("document.getElementById('why').textContent.length > 0")
        b.check("scan with a hint", seen)
        b.look = "long"
        p.wait_for_function("document.getElementById('why').textContent.indexOf('move a little') >= 0"
                            " || document.getElementById('why').textContent.indexOf('ขยับ') >= 0")
        b.check("scan with a long hint", seen)
        b.look = "none"
        p.wait_for_timeout(400)
        p.evaluate("window.__skew = 20000")         # no face for 15 s: say what to do, Try again
        p.locator("#retry").wait_for(state="visible")
        b.check("scan failed", seen)
        b.look = "done"
        p.evaluate("window.__skew = 0")
        p.locator("#retry").tap()
        p.locator("#sName.on").wait_for()
        p.wait_for_function("!document.getElementById('kb').hidden")
        b.check("name, keyboard up", seen)
        for k in (("a", "b") if lang == "en" else ("ก", "า")):
            p.locator('#kb [data-k="%s"]' % k).tap()
        b.save = {"ok": False, "reason": "That name is taken. Add a surname or an initial",
                  "also": {"reason": "ชื่อนี้มีคนใช้แล้ว เติมนามสกุลหรืออักษรย่อ"}}
        p.locator("#save").tap()
        p.wait_for_function("document.getElementById('nameWhy').textContent.length > 0"
                            " && !document.getElementById('kb').hidden")
        b.check("name refused, keyboard up again", seen)
        b.save = {"ok": True, "robot": "accepted", "photo": True}
        p.locator("#save").tap()
        p.locator("#sPhotoAsk.on").wait_for()
        p.wait_for_function("document.querySelectorAll('#askFrames img').length === 3")
        b.check("photo: the question", seen)
        p.locator("#photoGo").tap()
        p.locator("#sPhoto.on").wait_for()
        p.wait_for_function("document.getElementById('pvideo').videoWidth > 0")
        b.check("photo: pick a frame", seen)
        p.locator("#shoot").tap()
        p.locator("#sPhotoResult.on").wait_for(timeout=12000)
        b.check("photo: the result", seen)
        p.locator("#keep").tap()
        p.locator("#sPhotoShare.on").wait_for()
        b.check("photo: on the event screen?", seen)
        p.locator("#shareYes").tap()
        p.locator("#sName.is-done").wait_for()             # saved: said in place, no DONE page (and no Print)
        b.check("saved, the moment", seen)
    finally:
        b.close()
    # Handed over from check-in: the registered name prefilled (one more line on the name screen), keyboard up.
    b = Booth(browser, html)
    p = b.page
    try:
        b.look = "done"
        p.goto(BASE + "#handoff")
        p.locator("#sNotice.on").wait_for()
        if lang == "th":
            p.locator('#langs [data-lang="th"]').tap()
        p.locator("#yes").tap()
        p.locator("#scanGo").tap()
        p.locator("#sName.on").wait_for()
        p.wait_for_function("!document.getElementById('kb').hidden && !document.getElementById('nameFrom').hidden")
        b.check("name handed over from check-in, keyboard up", seen)
        b.save = {"ok": True, "robot": "refused", "reason": "This face is already registered under another name. "
                  "Please ask our staff", "also": {"reason": "ใบหน้านี้มีอยู่ในระบบของหุ่นแล้วภายใต้ชื่ออื่น — กรุณาแจ้งเจ้าหน้าที่"}}
        p.locator("#save").tap()
        p.locator("#sName.is-done.is-refused").wait_for()
        b.check("not sent to Emma, with OK", seen)
    finally:
        b.close()
    return seen


@pytest.mark.timeout(150)                                 # a whole visit, fifteen screens and states, in a browser
@pytest.mark.parametrize("lang", ["en", "th"])
def test_every_guest_control_is_within_a_standing_hands_reach(chromium, lang):  # noqa: F811
    seen = walk(chromium, _page_html(), lang)
    assert len(seen) == 16, sorted(seen)          # every screen and state above was reached and checked


def _says(b, path: str, reply: dict) -> None:
    """The booth program answers `path` with `reply` from now on (routes added last are asked first)."""
    b.ctx.route(BASE + path.lstrip("/"), lambda route: route.fulfill(json=reply))


@pytest.mark.timeout(120)
@pytest.mark.parametrize("lang", ["en", "th"])
def test_the_error_states_fit_without_scrolling(chromium, lang):  # noqa: F811
    """Review 27 Nov: four refusals grew their screen past its room -- the page scrolled and its buttons moved down:
    the welcome refused at setup (English +119 px), the photo's preview failed (+4), keeping it failed (+24 English,
    +10 Thai; the white button's middle at 56.0 %, the cap). Each is checked here as every screen is above."""
    seen = {}
    b = Booth(chromium, _page_html())
    p = b.page
    try:
        p.goto(BASE)
        p.wait_for_timeout(300)
        if lang == "th":
            p.locator('#langs [data-lang="th"]').tap()
        # A setup reason from the booth program (Thai: it is for the staff), as long as they come.
        _says(b, "/start", {"ok": False, "reason": "ยังไม่มีข้อความแจ้งเตือน (data/policies/event-guest-v1.txt) — ไม่เปิดสแกน"})
        p.locator("#begin").tap()
        p.wait_for_function("document.getElementById('welcomeWhy').textContent.length > 0")
        b.check("welcome refused", seen)
    finally:
        b.close()
    b = Booth(chromium, _page_html())
    p = b.page
    try:
        b.look = "done"
        p.goto(BASE)
        p.wait_for_timeout(300)
        if lang == "th":
            p.locator('#langs [data-lang="th"]').tap()
        p.locator("#begin").tap()
        p.locator("#sNotice.on").wait_for()
        p.locator("#yes").tap()
        p.locator("#scanGo").tap()
        p.locator("#sName.on").wait_for()
        p.locator('#kb [data-k="%s"]' % ("a" if lang == "en" else "ก")).tap()
        p.locator("#save").tap()
        p.locator("#sPhotoAsk.on").wait_for()
        p.locator("#photoGo").tap()
        p.locator("#sPhoto.on").wait_for()
        p.wait_for_function("document.getElementById('pvideo').videoWidth > 0")
        _says(b, "/photo/preview", {"ok": False, "reason": "Couldn't keep the photo. Please ask our staff",
                                    "also": {"reason": "บันทึกรูปไม่สำเร็จ — กรุณาแจ้งเจ้าหน้าที่"}})
        p.locator("#shoot").tap()
        p.wait_for_function("document.getElementById('photoWhy').classList.contains('bad')", timeout=12000)
        b.check("photo: the preview failed", seen)
        b.ctx.unroute(BASE + "photo/preview")
        p.locator("#shoot").tap()
        p.locator("#sPhotoResult.on").wait_for(timeout=12000)
        _says(b, "/photo", {"ok": False, "reason": "You can keep up to 5 souvenir photos",
                            "also": {"reason": "เก็บรูปที่ระลึกได้สูงสุด 5 รูปต่อคน"}})
        p.locator("#keep").tap()
        p.wait_for_function("document.getElementById('resultWhy').textContent.length > 0")
        b.check("photo: keeping it failed", seen)
    finally:
        b.close()
    assert len(seen) == 3, sorted(seen)


def test_the_band_is_named_once_and_only_for_the_portrait_panel(chromium):  # noqa: F811
    """One place to retune (the comment on :root says how, from two tape measurements), and on a landscape monitor
    (a desk, Parsec) there is no band: the keyboard opens where it always did there."""
    page = _page_html()
    root = page.split(":root {", 1)[1].split("}", 1)[0]
    assert "--reach-top:24vh;" in root and "--reach-bottom:64vh;" in root
    assert page.count("--reach-top:") == 2 and page.count("--reach-bottom:") == 2   # :root, and landscape's "none"
    ctx = chromium.new_context(viewport={"width": 1280, "height": 800})
    try:
        p = ctx.new_page()
        p.set_content(page)
        assert p.evaluate(BAND) == ["", ""]
    finally:
        ctx.close()
