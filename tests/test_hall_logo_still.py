"""The hall's held logo while its clip has not drawn its last frame (owner 28 Nov 2026, a photo of the LED wall:
"หน้านี้โลโก้หายแก้ยัง" -- "ถ่ายตอนเปิดจอใหญ่ก็กดขึ้นโลโก้ก็เป็นเลย เพราะเพิ่งรีให้มันเห็นที่เปลี่ยน").

After an F5 of the hall laptop the film's logo -- the opening clip held on its last frame (ceremony-show.js idleHold, a
seek to its end) -- needs the 4.8 MB clip again, over the robot's Wi-Fi. "ขึ้นโลโก้" pressed before its last keyframe was
in, or a clip that never comes, left the lit stage with nothing on it: the photo. Reproduced on the PC with the real
listener and engine and the clip held back (scratchpad logo_check/repro_logo_net.py).

First try: the clip's last frame as the video's poster. The independent review measured it at 100 KB/s: the dark opening
has already drawn frame 0 (black) by the press, and a video that has drawn a frame never goes back to its poster -- ~4 s
of the bare stage, the photo again (and the poster put the final logo in front of a late debut). Now the still is a
picture of its own over the clip (`cs-idle-still`), shown only while a hold waits for its frame (`cs-idle-pending`), gone
when that frame is drawn and the moment the clip plays."""
from __future__ import annotations

import io
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app import ceremony_reveal, ceremony_slides as cs
from tests import test_ceremony_reveal as tcr
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
ENGINE = (ROOT / "client" / "assets" / "ceremony-show.js").read_text(encoding="utf-8")
STYLE = (ROOT / "client" / "assets" / "ceremony-show.css").read_text(encoding="utf-8")


# ---- the server ---------------------------------------------------------------------------------------------------------

def test_the_clip_comes_with_its_last_frame_as_a_still_the_listener_serves(real):
    idle = cs.acts_manifest()["idle"]
    still = cs.asset_index()[cs.IDLE_STILL]
    assert cs.IDLE_STILL == "c_logo_end" and cs.act_asset_problem(cs.IDLE_STILL) is None
    assert idle["still"] == "/ceremony-asset/%s" % still["sha256"] and "poster" not in idle
    assert idle["src"] == "/ceremony-asset/%s" % cs.asset_index()[cs.IDLE_CLIP]["sha256"]
    path, kind = cs.asset_file(still["sha256"])
    assert kind == "image/webp" and path.name == "c_logo_end.webp"
    assert (still["w"], still["h"]) == (1920, 1080)              # (the clip's own frame: the same picture, the same fit)


def test_no_still_when_it_may_not_be_shown(real, monkeypatch):
    real_problem = cs.act_asset_problem
    monkeypatch.setattr(cs, "act_asset_problem",
                        lambda asset_id, video=False: "asset_excluded" if asset_id == cs.IDLE_STILL
                        else real_problem(asset_id, video=video))
    idle = cs.acts_manifest()["idle"]
    assert "still" not in idle and idle["src"].startswith("/ceremony-asset/")      # (the clip as before)


def test_the_robot_gets_the_still_whether_or_not_a_slide_names_it():
    import importlib.util

    spec = importlib.util.spec_from_file_location("robot_server_mod", ROOT / "scripts" / "robot_server.py")
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    assert rs.CEREMONY_IDLE_STILL == cs.IDLE_STILL
    assert "used: set[str] = {CEREMONY_IDLE_CLIP, CEREMONY_IDLE_STILL} | _reveal_ids(root)" in (
        ROOT / "scripts" / "robot_server.py").read_text(encoding="utf-8")
    assert "data/ceremony/assets/c_logo_end.webp" in rs.ceremony_film_files(ROOT)


def test_the_engine_takes_the_still_from_its_own_listener_and_shows_it_only_while_a_hold_waits():
    setup = ENGINE[ENGINE.index("  function idleSetup(m) {"):]
    setup = setup[:setup.index("\n  }\n")]
    assert "if (typeof m.still === 'string' && FILE.test(m.still)) {" in setup
    assert ("idleEl.appendChild(add(h('span', 'cs-idle-m'), v, idleStill ? add(h('span', 'cs-idle-gate'), idleStill) : null));"
            in setup)                                                                 # (over the clip, its wrapper, a gate)
    assert "v.addEventListener('play', function () { stillOwed(false); });" in setup
    assert "['seeked', 'loadeddata', 'canplay'].forEach(function (e) { v.addEventListener(e, stillCheck); });" in setup
    assert ".poster" not in ENGINE and "'poster'" not in ENGINE                               # (the first try: gone)
    hold = ENGINE[ENGINE.index("  function idleHold() {"):]
    hold = hold[:hold.index("\n  }\n")]
    assert hold.index("stillOwed(true);") < hold.index("idleVideo.currentTime = Math.max(0, d - 0.05)")
    # every word on the class goes through stillOwed
    assert ENGINE.count("'cs-idle-pending'") == 2
    assert re.search(r"var FILE = /\^\\/\(\?:story-asset\|ceremony-asset\)\\/\[0-9a-f\]\{64\}\$/;", ENGINE)
    assert (".cs-stage.cs-idle-on.cs-idle-pending:not(.cs-up):not(.cs-dbt-on) .cs-idle-gate { opacity: 1; transition: none; }"
            in STYLE)
    assert ".cs-stage.cs-up .cs-idle-gate, .cs-stage.cs-dbt-on .cs-idle-gate { opacity: 0; transition: none; }" in STYLE
    assert re.search(r"\n\.cs-idle-gate \{[^}]*opacity: 0;", STYLE)
    settled = ENGINE[ENGINE.index("  function revealSettled(a) {"):]
    settled = settled[:settled.index("\n  }\n")]
    assert settled.index("stillOwed(true);") < settled.index("idleVideo.currentTime = Math.max(0, d - 0.05)")


def test_the_still_is_styled_as_the_clips_twin_rule_for_rule():
    """Review 28 Nov, round 2: on its own the still popped in at full opacity under the clip's entrance (a doubled logo).
    Every rule that styles the idle video styles the still in the same selector list -- its entrance, its breath, the
    debut's looks -- so whatever the clip does, its twin does; only the gate decides whether it is seen."""
    plain = re.sub(r"/\*.*?\*/", "", STYLE, flags=re.S)
    rules = re.findall(r"([^{}]+)\{([^}]*)\}", plain)
    video = [sel for sel, _ in rules if ".cs-idle video" in sel]
    assert len(video) == 7, video
    for sel in video:
        parts = [p.strip() for p in sel.split(",")]
        for p in parts:
            if p.endswith(".cs-idle video"):
                assert p[:-len("video")] + ".cs-idle-still" in parts, sel
    # and nothing styles the still outside those lists (its look is the clip's, its showing the gate's)
    assert all(".cs-idle video" in sel for sel, _ in rules if "cs-idle-still" in sel)


# ---- the screen: a real Chromium, the real engine and files, the clip over a slow link ------------------------------------
# A real HTTP server answering byte ranges, its clip at a set speed: the laptop's Wi-Fi as the review measured it.

CHROMIUM = pytest.mark.timeout(120)
#: The logo's middle (fractions of the screen): the chrome ring and the wordmark.
LOGO_BOX = (0.36, 0.22, 0.64, 0.66)
#: Its mean brightness (0..255): ~29 the lit stage with nothing, ~54-60 the logo (review, 28 Nov).
BARE, LIT = 40.0, 47.0

CLIP = {"bps": 0, "refuse": False}


class _Files(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    shell = ""
    manifest: dict = {}
    files: dict = {}
    clip_sha = ""

    def log_message(self, *_a):
        pass

    def _send(self, body: bytes, kind: str, status=200, extra=None, slow=False):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if not slow or not CLIP["bps"]:
            self.wfile.write(body)
            return
        step = max(1, CLIP["bps"] // 20)
        for i in range(0, len(body), step):
            try:
                self.wfile.write(body[i:i + step])
                self.wfile.flush()
            except OSError:
                return
            time.sleep(0.05)

    def do_GET(self):
        path = self.path.split("?")[0].lstrip("/")
        if path == "":
            return self._send(self.shell.encode(), "text/html")
        if path in ("assets/ceremony-show.js", "assets/ceremony-show.css"):
            return self._send((tcr.CLIENT / path).read_bytes(),
                              "text/css" if path.endswith(".css") else "text/javascript")
        if path == "ceremony-acts.json":
            return self._send(json.dumps(self.manifest).encode(), "application/json")
        m = re.fullmatch(r"ceremony-asset/([0-9a-f]{64})", path)
        if m and m.group(1) in self.files:
            body, kind = self.files[m.group(1)]
            slow = m.group(1) == self.clip_sha
            if slow and CLIP["refuse"]:
                return self._send(b"", "text/plain", 404)
            asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if asked:
                a, b = int(asked.group(1)), int(asked.group(2) or len(body) - 1)
                return self._send(body[a:b + 1], kind, 206, {"Content-Range": "bytes %d-%d/%d" % (a, b, len(body)),
                                                             "Accept-Ranges": "bytes"}, slow=slow)
            return self._send(body, kind, 200, {"Accept-Ranges": "bytes"}, slow=slow)
        return self._send(b"", "text/plain", 404)


@pytest.fixture
def hall(real, browser):
    """open(rest_at_open, bps, refuse) -> the page: the hall's ?show=1 shape on the engine and the real files, the
    ceremony's dark opening (reveal.json `build`), the clip at `bps` bytes a second (0 = at once) or refused."""
    spec = tcr._short(ceremony_reveal.info())
    spec["dark"] = "build"
    clip, still = cs.asset_index()[cs.IDLE_CLIP], cs.asset_index()[cs.IDLE_STILL]
    sound, wave = cs.asset_index()[cs.reveal_sound_id()], cs.asset_index()[cs.reveal_video_id()]
    _Files.files = {e["sha256"]: (Path(e["file"]).read_bytes(), kind) for e, kind in
                    ((clip, "video/mp4"), (still, "image/webp"), (sound, "audio/mpeg"), (wave, "video/mp4"))}
    _Files.clip_sha = clip["sha256"]
    _Files.manifest = {"acts": {}, "reveal": spec, "idle": {
        "src": "/ceremony-asset/%s" % clip["sha256"], "w": 1920, "h": 1080, "type": "video/mp4",
        "still": "/ceremony-asset/%s" % still["sha256"]}}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Files)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pages = []

    def open_page(*, rest_at_open: bool = False, bps: int = 0, refuse: bool = False):
        CLIP.update(bps=bps, refuse=refuse)
        cls = "mirror mirror-show mirror-show-only" + (" mirror-rest" if rest_at_open else "")
        _Files.shell = tcr.SHELL.replace('class="mirror mirror-show"', 'class="%s"' % cls)
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.said = []
        page.on("pageerror", lambda e: page.said.append(str(e)))
        pages.append(page)
        page.goto("http://127.0.0.1:%d/" % srv.server_address[1])
        page.wait_for_function("() => !!window.CeremonyShow && !!document.querySelector('.cs-idle video')")
        return page

    open_page.spec = spec
    yield open_page
    for page in pages:
        try:
            page.close()
        except Exception:                                   # noqa: BLE001 -- closed by the test
            pass
    srv.shutdown()
    CLIP.update(bps=0, refuse=False)


def _logo(page) -> float:
    from PIL import Image
    im = Image.open(io.BytesIO(page.screenshot())).convert("L")
    w, h = im.size
    box = im.crop((int(LOGO_BOX[0] * w), int(LOGO_BOX[1] * h), int(LOGO_BOX[2] * w), int(LOGO_BOX[3] * h))).resize((40, 40))
    return sum(box.getdata()) / 1600


LOOK = """() => { const v = document.querySelector('.cs-idle video'), st = document.querySelector('.cs-stage');
  return {ready: v.readyState, t: +v.currentTime.toFixed(2), d: +(v.duration || 0).toFixed(2), paused: v.paused,
          pending: st.classList.contains('cs-idle-pending'), black: st.classList.contains('cs-black'),
          dbt: st.classList.contains('cs-dbt-on')}; }"""


def _rest(page):
    page.evaluate("() => document.documentElement.classList.add('mirror-rest')")      # "ขึ้นโลโก้" / no call


@CHROMIUM
def test_after_an_f5_the_logo_is_up_the_moment_it_is_asked_for_while_the_clip_still_comes(hall):
    """The owner's flow at the review's 100 KB/s: the page opens in the ceremony's dark opening (frame 0 of the clip drawn
    by then), "ขึ้นโลโก้" ~1 s later. Before: ~4 s of the bare lit stage. Now: the logo at once, the still, until the held
    frame is drawn under it -- then that frame, the still gone. No moment without the logo."""
    page = hall(bps=100_000)
    page.wait_for_timeout(1000)
    dark = tcr._dark(page)
    _rest(page)
    page.wait_for_timeout(400)
    seen, began = [], time.time()
    while time.time() - began < 25:
        look = page.evaluate(LOOK)
        seen.append((round(time.time() - began, 1), round(_logo(page), 1), look))
        if not look["pending"] and look["ready"] >= 2 and abs(look["t"] - (look["d"] - 0.05)) < 0.06:
            break
    page.wait_for_timeout(700)                                     # (the still's fade-out)
    after = (_logo(page), page.evaluate(LOOK))
    assert page.said == []
    assert dark < 2, dark                                          # the dark opening, as before
    assert seen[0][2]["pending"], seen[:3]                         # the hold waited for its frame: the still was up
    assert all(s[1] > LIT for s in seen), [s[:2] for s in seen]    # the logo every moment, never the bare stage
    assert not after[1]["pending"] and after[1]["ready"] >= 2 and after[0] > LIT, after   # the clip's own frame took over


@CHROMIUM
def test_a_clip_that_never_comes_leaves_the_still_up(hall):
    page = hall(refuse=True)
    page.wait_for_timeout(900)
    dark = tcr._dark(page)
    _rest(page)
    page.wait_for_timeout(2500)
    look = page.evaluate(LOOK)
    assert page.said == [] and dark < 2
    assert look["ready"] == 0 and look["pending"] and _logo(page) > LIT, look


TWIN = """() => { const v = getComputedStyle(document.querySelector('.cs-idle video')),
  s = getComputedStyle(document.querySelector('.cs-idle-still'));
  return [v.opacity, v.transform, s.opacity, s.transform]; }"""


@CHROMIUM
def test_through_a_slide_and_back_the_still_moves_with_the_clip(hall):
    """Review 28 Nov, round 2: a slide going down brings the logo back with its entrance (hidden .2 s, in from 0.94); the
    still popped in at full opacity under it. Now its opacity and transform are the clip's at every moment."""
    page = hall(refuse=True)                                       # (the clip never comes: the still waits for ever)
    page.wait_for_timeout(700)
    _rest(page)
    page.wait_for_timeout(500)
    page.evaluate("() => document.querySelector('.cs-stage').classList.add('cs-up')")       # a slide up ...
    page.wait_for_timeout(400)
    page.evaluate("() => document.querySelector('.cs-stage').classList.remove('cs-up')")    # ... and down again
    seen, began = [], time.time()
    while time.time() - began < 2.0:
        seen.append(page.evaluate(TWIN))
    assert page.said == [] and len(seen) > 10
    assert all(v_op == s_op and v_tf == s_tf for v_op, v_tf, s_op, s_tf in seen), [s for s in seen if s[0] != s[2]][:3]
    assert float(seen[0][0]) < 0.5 and float(seen[-1][0]) > 0.99, (seen[0], seen[-1])     # (an entrance, seen whole)


@CHROMIUM
def test_the_still_is_the_clips_held_frame(hall):
    """The clip there at once: the screen at rest on the clip's own last frame, and the still alone -- the same logo."""
    page = hall(rest_at_open=True)
    page.wait_for_function("() => { const v = document.querySelector('.cs-idle video'), st = document.querySelector('.cs-stage');"
                           " return v.duration > 0 && Math.abs(v.currentTime - (v.duration - 0.05)) < 0.06 && v.readyState >= 2"
                           " && !st.classList.contains('cs-idle-pending'); }", timeout=10000)
    page.wait_for_timeout(900)
    held = _logo(page)
    page.evaluate("() => { document.querySelector('.cs-idle video').style.visibility = 'hidden';"
                  " document.querySelector('.cs-stage').classList.add('cs-idle-pending'); }")
    page.wait_for_timeout(300)
    still = _logo(page)
    assert page.said == []
    assert held > LIT and abs(held - still) < 6, (held, still)


#: The still as the screen draws it: its own visibility, and its opacity times every ancestor's up to the stage's
#: (the dark opening's black is an opacity 0 on .cs-idle).
STILL_SEEN = """() => { const s = document.querySelector('.cs-idle-still');
  if (getComputedStyle(s).visibility === 'hidden') return false;
  let a = 1;
  for (let e = s; e && e !== document.body; e = e.parentElement) a *= +getComputedStyle(e).opacity;
  return a > 0.01; }"""


@CHROMIUM
def test_a_debut_pressed_while_a_hold_still_waits_takes_the_still_away(hall):
    """"ขึ้นโลโก้" right after the F5 (the still up, the clip still coming), then the ceremony's call back and card 1 at
    once: from the moment the debut is on its stage the still is not seen, and the clip playing ends the hold's wait --
    the debut's own logo, never the still in front of it."""
    page = hall(bps=100_000)
    spec = hall.spec
    page.wait_for_timeout(800)
    _rest(page)
    page.wait_for_timeout(400)
    waiting = page.evaluate(LOOK)
    page.evaluate("() => document.documentElement.classList.remove('mirror-rest')")   # the ceremony's call back
    assert page.evaluate("(m) => window.CeremonyShow.reveal({...m, seq: 4, sound: false})", spec) is True
    began, seen = time.time(), []
    while time.time() - began < spec["length_s"] + 2.0:
        seen.append({**page.evaluate(LOOK), "still": page.evaluate(STILL_SEEN)})
        page.wait_for_timeout(120)
    assert page.said == []
    assert waiting["pending"], waiting
    assert not any(s["still"] for s in seen if s["dbt"]), [s for s in seen if s["dbt"] and s["still"]][:3]
    played = [k for k, s in enumerate(seen) if not s["paused"]]
    # the clip played: no wait left through the debut (its end holds the clip's last frame again: revealSettled)
    assert played and not any(s["pending"] for s in seen[played[0]:] if s["dbt"]), seen


@CHROMIUM
def test_the_debut_with_a_late_clip_never_shows_the_still(hall):
    """The review's second case: the clip arriving after the debut's hit put the final logo up ahead of the burst. The
    still belongs to a hold only: through the whole debut it is never up, whatever the clip does."""
    page = hall(bps=150_000)
    spec = hall.spec
    page.wait_for_timeout(500)
    assert page.evaluate("(m) => window.CeremonyShow.reveal({...m, seq: 3, sound: false})", spec) is True
    began, seen = time.time(), []
    while time.time() - began < spec["length_s"] + 2.0:
        seen.append(page.evaluate(LOOK))
        page.wait_for_timeout(120)
    assert page.said == []
    assert not any(s["pending"] for s in seen if s["dbt"]), seen
    assert not any(s["pending"] and not s["paused"] for s in seen), seen          # (a playing clip: never the still)
