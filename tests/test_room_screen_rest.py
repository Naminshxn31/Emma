"""The hall's event-day screen rests on the film's logo, never the robot face (owner 26 Nov 2026 ~00:20: "ตอนปิดแล้ว
หรือจบของเราหน้าจอก็ให้ขึ้นโลโก้ไม่ต้องเป็นตัวหุ่นตอนนี้ ให้เอเจนท์แยกทำ").

The screen the robot opens with ROOM_SCREEN_SHOW_FIRST (?show=1, tests/test_room_screen_show_first.py) left the show on
any `ready` that was not the ceremony's: the ceremony handed over to Emma Event and the hall got the 3D Emma and "Talk to
Emma at the robot" -- and kept it while the robot was off ("Reconnecting..."). Under ?show=1 the page now never leaves
the show (html.mirror-show-only): a call that is not the ceremony's, or none, RESTS it (html.mirror-rest) and the film
shows its own logo -- the opening clip held on its last frame, over the dark opening's black (ceremony-show.js). A page
without ?show=1 (the sales room, a screen opened by hand) is as before."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import ceremony_reveal
from tests import test_ceremony_reveal as tcr
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
ENGINE = (ROOT / "client" / "assets" / "ceremony-show.js").read_text(encoding="utf-8")


def _between(text: str, start: str, end: str) -> str:
    a = text.index(start)
    return text[a:text.index(end, a)]


# ---- the page -------------------------------------------------------------------------------------------------------

def test_only_the_robots_event_day_screen_is_the_shows_only():
    head = PAGE[:PAGE.index("</script>")]
    mirror = _between(head, "  if (location.pathname === '/mirror') {", "\n  }\n")           # (the hall's /mirror only)
    assert ("if (new URLSearchParams(location.search).get('show') === '1') "
            "document.documentElement.classList.add('mirror-show-only');") in mirror
    assert PAGE.count("classList.add('mirror-show-only')") == 1                      # (nothing else puts it on)
    assert "mirror-rest" not in head                                                 # (the server's word decides that)


def test_a_call_that_is_not_the_ceremonys_rests_the_show_instead_of_ending_it():
    mode = _between(PAGE, "    function mirrorShowMode(on) {", "fitMirrorStage();\n    }\n")
    assert "if (root.classList.contains('mirror-show-only')) { mirrorShowRest(!on); if (!on) return; }" in mode
    assert mode.index("mirrorShowRest(!on)") < mode.index("root.classList.toggle('mirror-show', !!on);")
    rest = _between(PAGE, "    function mirrorShowRest(rest) {", "\n    }\n")
    assert "if (!root.classList.contains('mirror-show-only') ||" in rest           # (no ?show=1: never)
    assert "mirrorRevealStop(); mirrorSubDown(); mirrorCatwalkStop();" in rest      # (what leaving the show takes down)


def test_no_call_rests_it_and_a_blink_of_this_screen_does_not():
    sock = _between(PAGE, "      sock.onmessage = function (m) {", "      sock.onclose = function () {")
    assert "if (t === 'mirror_end' || (t === 'mirror_hello' && !said.in_call)) mirrorShowRest(true);" in sock
    assert sock.index("mirrorShowRest(true)") < sock.index("onMessage(m);")
    assert "mirrorShowRest" not in _between(PAGE, "      sock.onclose = function () {", "      };")
    assert PAGE.count("mirrorShowRest(") == 5             # its definition, mirrorShowMode, the no-call line, the staff logo (2) -- no more
    # (the shared handlers have no name of it: their harnesses run slices of them alone, CLAUDE.md)
    handler = _between(PAGE, "    function onMessage(", "    // ---- the room screen (mirror): watch the robot's call ----")
    assert "mirrorShowRest" not in handler and "mirror-rest" not in handler
    hook = _between(PAGE, "    function storyHook(", "\n    }\n")
    assert "mirrorShowRest" not in hook
    # ...and it sits in the subtitle's block, the slice the mirror harnesses run
    assert "    function mirrorShowRest(rest) {" in _between(PAGE, "    var MIRROR_SUB_CHARS = ", "    // ---- a film over the face")


NODE = r"""
const block = require('fs').readFileSync(0, 'utf8');
function el() { const c = new Set(); return { className: '', children: [], textContent: '', appendChild: function (x) { this.children.push(x); },
  classList: { add: x => c.add(x), remove: x => c.delete(x), contains: x => c.has(x), toggle: (x, on) => on ? c.add(x) : c.delete(x),
               list: () => Array.from(c).sort() } }; }
function run(hall, steps) {
  const calls = [];
  const document = { documentElement: el(), body: el(), createElement: el };
  document.documentElement.classList.add('mirror');
  if (hall) { document.documentElement.classList.add('mirror-show'); document.documentElement.classList.add('mirror-show-only'); }
  const window = { CeremonyShow: { revealStop: () => calls.push('revealStop'), clear: () => calls.push('clear'), show: () => true,
                                   progress: () => {}, settle: () => {} },
                   CatwalkMusic: { stop: () => calls.push('music'), pictures_down: () => {} } };
  const fn = new Function('document', 'window', 'mirrorSound', 'audioCtx', 'Date', 'setInterval', 'clearInterval',
    'mirrorFrame', 'fitMirrorStage', 'playHead', 'steps', 'calls', block + `
    if (document.documentElement.classList.contains('mirror-show')) mirrorShowParts();       // (the boot, as with ?show=1)
    steps.forEach(function (s) {
      if (s.mode !== undefined) mirrorShowMode(s.mode);
      if (s.rest !== undefined) mirrorShowRest(s.rest);
      if (s.line) mirrorSubShow({ id: 'x', text: 'ขอบคุณค่ะ', scene: 'ฉากสุดท้าย', slide: { template: 'act' }, seconds: 3 });
    });
    return { html: document.documentElement.classList.list(), calls: calls,
             sub: !!mirrorSubBox && mirrorSubBox.classList.contains('on'), scene: mirrorBackScene ? mirrorBackScene.textContent : null };`);
  return fn(document, window, true, { currentTime: 0, state: 'running' }, { now: () => 0 }, () => 1, () => {}, null, () => {}, 0, steps, calls);
}
const cases = JSON.parse(process.argv[1]);
const out = {};
Object.keys(cases).forEach(k => { out[k] = run(cases[k][0], cases[k][1]); });
process.stdout.write(JSON.stringify(out));
"""


def _run_page(cases: dict) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed -- NOT checked here: that the hall's screen rests instead of leaving the show, "
                    "and that a screen without ?show=1 leaves it as before")
    block = _between(PAGE, "    var MIRROR_SUB_CHARS = ", "    // ---- a film over the face")
    out = subprocess.run([node, "-e", NODE, json.dumps(cases)], input=block, capture_output=True, text=True,
                         encoding="utf-8", cwd=ROOT)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_hall_screen_rests_and_any_other_screen_leaves_the_show_as_before():
    got = _run_page({
        # the ceremony's last line up, then Emma Event's `ready`
        "handed_over": [True, [{"mode": True}, {"line": 1}, {"mode": False}]],
        "back": [True, [{"mode": False}, {"mode": True}]],
        "no_call": [True, [{"rest": True}]],
        "no_call_twice": [True, [{"rest": True}, {"rest": True}]],
        "no_call_then_ceremony": [True, [{"rest": True}, {"mode": True}]],
        # the sales room's screen (no ?show=1): the show off on another call, and no rest ever
        "sales": [False, [{"mode": True}, {"line": 1}, {"mode": False}]],
        "sales_no_call": [False, [{"mode": True}, {"rest": True}]],
    })
    hand = got["handed_over"]
    assert "mirror-show" in hand["html"] and "mirror-rest" in hand["html"]
    # what leaving the show took down still goes: the debut, the line and its slide, the walk's music, the scene's title
    assert hand["calls"] == ["revealStop", "clear", "music"] and hand["sub"] is False and hand["scene"] == ""
    assert got["back"]["html"] == ["mirror", "mirror-show", "mirror-show-only"]
    assert got["no_call"]["html"] == ["mirror", "mirror-rest", "mirror-show", "mirror-show-only"]
    assert got["no_call_twice"]["calls"] == got["no_call"]["calls"] == ["revealStop", "music"]
    assert "mirror-rest" not in got["no_call_then_ceremony"]["html"] and "mirror-show" in got["no_call_then_ceremony"]["html"]
    sales = got["sales"]
    assert sales["html"] == ["mirror"] and sales["calls"] == ["revealStop", "clear", "music"] and sales["sub"] is False
    assert sales["scene"] == "ฉากสุดท้าย"                            # (as before: the old title stays under the face)
    assert got["sales_no_call"]["html"] == ["mirror", "mirror-show"] and got["sales_no_call"]["calls"] == []


# ---- the engine --------------------------------------------------------------------------------------------------------

def test_the_engine_reads_the_rest_and_keeps_the_dark_opening_for_the_ceremony():
    update = _between(ENGINE, "  function idleUpdate() {", "\n  }\n")
    assert "blackApply();" in update and "!idleOpened && !stage.classList.contains('cs-black') && !rest" in update
    assert "black && (!resting() || !!rv)" in _between(ENGINE, "  function blackApply() {", "\n  }\n")
    # every word on the black goes through `black`: nothing else puts the class on or takes it off
    assert ENGINE.count("'cs-black'") == 3                      # (blackApply's add and remove, idleUpdate's read)
    assert "if (r.untilHit) { black = false; blackApply(); }" in ENGINE


#: a real Chromium on the real clip (the last of them also closes the module's browser): past the suite's 20 s on a busy PC
CHROMIUM = pytest.mark.timeout(90)


def _rest_page(browser, monkeypatch, *, rest_at_open: bool):
    """The engine on the real files, reveal.json's `build` dark opening, in the hall's ?show=1 page shape."""
    spec = tcr._short(ceremony_reveal.info())
    spec["dark"] = "build"
    cls = "mirror mirror-show mirror-show-only" + (" mirror-rest" if rest_at_open else "")
    monkeypatch.setattr(tcr, "SHELL", tcr.SHELL.replace('class="mirror mirror-show"', 'class="%s"' % cls))
    page, said = tcr._page(browser, spec, "true")
    return page, said, spec


def _look(page):
    look = page.evaluate(tcr.LOOK)
    look["black"] = page.evaluate("() => document.querySelector('.cs-stage').classList.contains('cs-black')")
    return look


def _held(look) -> bool:
    c = look["clip"]
    return c["paused"] and c["d"] > 1 and abs(c["t"] - (c["d"] - 0.05)) < 0.06 and c["opacity"] == 1


def _wait_held(page, timeout_ms: int = 8000):
    page.wait_for_function("() => { const v = document.querySelector('.cs-idle video'); return v && v.duration > 0 && "
                           "Math.abs(v.currentTime - (v.duration - 0.05)) < 0.06 && getComputedStyle(v).opacity === '1'; }",
                           timeout=timeout_ms)


@CHROMIUM
def test_at_rest_the_film_holds_its_logo_over_the_dark_opening_and_the_ceremony_gets_its_black_back(real, browser, monkeypatch):
    page, said, _spec = _rest_page(browser, monkeypatch, rest_at_open=False)
    try:
        page.wait_for_timeout(900)
        opened = (_look(page), tcr._dark(page))
        page.evaluate("() => document.documentElement.classList.add('mirror-rest')")      # Emma Event's ready / no call
        _wait_held(page)
        page.wait_for_timeout(600)
        rest = (_look(page), tcr._dark(page))
        page.evaluate("() => document.documentElement.classList.remove('mirror-rest')")   # the ceremony's call back
        page.wait_for_timeout(400)
        back = (_look(page), tcr._dark(page))
    finally:
        page.close()
    assert said == []
    # the ceremony's dark opening, as before this change: black, the clip never played
    assert opened[0]["black"] and opened[0]["clip"]["t"] < 0.1 and opened[0]["clip"]["paused"] and opened[1] < 2, opened
    # at rest: the logo, held on its last frame, on the lit stage -- the opening never played
    assert not rest[0]["black"] and _held(rest[0]) and "cs-idle-on" in rest[0]["cls"] and rest[1] > 15, rest
    # the ceremony's call before the hit: its black again
    assert back[0]["black"] and back[1] < 2, back


@CHROMIUM
def test_a_screen_that_opens_at_rest_is_never_black_and_never_plays_the_opening(real, browser, monkeypatch):
    page, said, _spec = _rest_page(browser, monkeypatch, rest_at_open=True)
    try:
        _wait_held(page)
        page.wait_for_timeout(1200)
        look = (_look(page), tcr._dark(page))
        played = page.evaluate("() => (window.__media || []).some(m => m.tagName === 'VIDEO' && m.closest('.cs-idle'))")
    finally:
        page.close()
    assert said == []
    assert not look[0]["black"] and _held(look[0]) and look[1] > 15, look
    assert played is False                                    # (held on its last frame, never the opening played again)


@CHROMIUM
def test_after_the_spotlight_the_logo_is_the_ceremonys_and_the_rests_alike(real, browser, monkeypatch):
    page, said, spec = _rest_page(browser, monkeypatch, rest_at_open=False)
    try:
        page.wait_for_timeout(600)
        assert page.evaluate("(m) => window.CeremonyShow.reveal({...m, seq: 3, sound: false})", spec) is True
        page.wait_for_function("() => window.CeremonyShow.state().reveal === undefined && "
                               "document.querySelector('.cs-stage').classList.contains('cs-dbt-done')",
                               timeout=int(spec["length_s"] * 1000) + 6000)
        lit = _look(page)
        page.evaluate("() => document.documentElement.classList.add('mirror-rest')")       # the call over: at rest
        page.wait_for_timeout(300)
        rest = _look(page)
        page.evaluate("() => document.documentElement.classList.remove('mirror-rest')")    # a second ceremony call
        page.wait_for_timeout(300)
        back = _look(page)
    finally:
        page.close()
    assert said == []
    assert not lit["black"] and _held(lit)
    assert not rest["black"] and _held(rest) and not back["black"] and _held(back)    # (the hit lifted it for the evening)
