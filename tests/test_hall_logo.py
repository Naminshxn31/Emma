"""The cards page's "ขึ้นโลโก้" shows the logo on the hall screen (owner 26 Nov ~18:45 "เปิดโลโก้", then ~19:30 with the LED
still black: "พอกดขึ้นโลโก้ไม่มี คืนจอใช้ได้"). The first try took the slide down (face_mirror.motion(None, None)); with the
ceremony's call on, the stage at rest before the debut is the dark opening (reveal.json `dark`), so the LED stayed black.
Now: face_mirror.logo() -> {"type": "mirror_logo"} -> the page puts the show AT REST (mirrorShowRest: the film's logo held
on the opening clip's last frame -- what the hall shows with no ceremony call), until the call's next line, a slide or
the debut takes the stage back. A screen that joins meanwhile is told again, after its `ready`."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import face_mirror

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _clean():
    face_mirror.reset()
    yield
    face_mirror.reset()


def _screen():
    q: asyncio.Queue = asyncio.Queue()
    face_mirror._clients.add(q)
    return q


def _types(q) -> list[str]:
    out = []
    while not q.empty():
        item = q.get_nowait()
        if isinstance(item, str):
            out.append(json.loads(item).get("type"))
    return out


def _ceremony_call():
    face_mirror.call_started()
    face_mirror.publish_json({"type": "ready", "output_rate": 24000, "profile": "ceremony"})


def _joined() -> list[str]:
    return [json.loads(x).get("type") for x in face_mirror.snapshot()]


# ---- the server --------------------------------------------------------------------------------------------------------

def test_the_logo_goes_to_the_screens_and_to_one_that_joins_after_its_ready():
    q = _screen()
    _ceremony_call()
    _types(q)
    face_mirror.logo()
    assert _types(q) == ["mirror_logo"]
    joined = _joined()
    assert "mirror_logo" in joined and joined.index("mirror_logo") > joined.index("ready")


@pytest.mark.parametrize("what", ["line", "slide", "debut", "new_call"])
def test_the_next_line_slide_debut_or_call_takes_the_stage_back(what):
    _ceremony_call()
    face_mirror.logo()
    if what == "line":
        face_mirror.subtitle({"id": "s02_l03", "text": "Hello, Khun Miki.", "seconds": 3})
    elif what == "slide":
        face_mirror.motion({"template": "act"}, "s04_l03")
    elif what == "debut":
        face_mirror.reveal({"seq": 1, "numbers": [], "zero_s": 1, "impact_s": 2, "clip_at_s": 2, "settle_s": 3,
                            "length_s": 4})
    else:
        _ceremony_call()
    assert face_mirror._state["logo"] is False and "mirror_logo" not in _joined()


def test_a_slide_taken_down_keeps_the_logo():
    _ceremony_call()
    face_mirror.logo()
    face_mirror.motion(None, None)
    assert face_mirror._state["logo"] is True


def test_the_cards_page_endpoint_asks_for_the_logo():
    src = (ROOT / "app" / "event_control_server.py").read_text(encoding="utf-8")
    branch = src[src.index('    if want == "logo":'):src.index('    if want == "close":')]
    assert "face_mirror.logo()" in branch and "face_mirror.motion(" not in branch


# ---- the page --------------------------------------------------------------------------------------------------------

def _between(text: str, start: str, end: str) -> str:
    a = text.index(start)
    return text[a:text.index(end, a)]


SNIPPET_START = "          // the cards page's \"ขึ้นโลโก้\""


def test_the_page_handles_it_in_the_mirrors_own_socket_before_the_debut():
    sock = _between(PAGE, "      sock.onmessage = function (m) {", "      sock.onclose = function () {")
    assert sock.index(SNIPPET_START) < sock.index("if (t === 'ceremony_reveal') { mirrorReveal(said); return; }")
    assert sock.index(SNIPPET_START) < sock.index("if (t === 'mirror_subtitle') {")
    assert sock.index(SNIPPET_START) < sock.index("if (t === 'mirror_motion') { mirrorMotion(said); return; }")
    handler = _between(PAGE, "    function onMessage(", "    // ---- the room screen (mirror): watch the robot's call ----")
    assert "mirror_logo" not in handler and "mirror-staff-logo" not in handler


NODE = r"""
const snippet = require('fs').readFileSync(0, 'utf8');
function el() { const c = new Set(); return { classList: { add: x => c.add(x), remove: x => c.delete(x), contains: x => c.has(x),
                                                            list: () => Array.from(c).sort() } }; }
const cases = JSON.parse(process.argv[1]), out = {};
Object.keys(cases).forEach(function (k) {
  const document = { documentElement: el() }, rests = [];
  const mirrorShowRest = r => rests.push(r);
  const handled = [];
  const step = new Function('document', 'mirrorShowRest', 't', 'said',
                            'return (function () {' + snippet + '\n return "on"; })();');
  cases[k].forEach(function (m) { handled.push(step(document, mirrorShowRest, m.type, m)); });
  out[k] = { rests: rests, handled: handled, html: document.documentElement.classList.list() };
});
process.stdout.write(JSON.stringify(out));
"""


def test_the_page_rests_on_the_logo_until_a_line_a_slide_or_the_debut():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed -- NOT checked here: that mirror_logo rests the hall's show and that the next "
                    "line, slide or debut takes the rest off again")
    snippet = _between(PAGE, SNIPPET_START, "          // the debut on card 1")
    cases = {
        "logo": [{"type": "mirror_logo"}],
        "logo_line": [{"type": "mirror_logo"}, {"type": "mirror_subtitle"}],
        "logo_slide": [{"type": "mirror_logo"}, {"type": "mirror_motion", "slide": {"template": "act"}}],
        "logo_down": [{"type": "mirror_logo"}, {"type": "mirror_motion"}],
        "logo_debut": [{"type": "mirror_logo"}, {"type": "ceremony_reveal"}],
        "line_alone": [{"type": "mirror_subtitle"}],
    }
    out = subprocess.run([node, "-e", NODE, json.dumps(cases)], input=snippet, capture_output=True, text=True,
                         encoding="utf-8", cwd=ROOT)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["logo"] == {"rests": [True], "handled": [None], "html": ["mirror-staff-logo"]}
    for k in ("logo_line", "logo_slide", "logo_debut"):
        assert got[k]["rests"] == [True, False] and got[k]["html"] == [] and got[k]["handled"][1] == "on", k
    assert got["logo_down"]["rests"] == [True] and got["logo_down"]["html"] == ["mirror-staff-logo"]
    assert got["line_alone"]["rests"] == []                 # (no logo up: a line touches no rest)
