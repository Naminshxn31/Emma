"""The ceremony's video opens in OUR frame, then the camera goes into it (owner 26 Nov 2026 ~21:55, a screenshot of scene
7's glowing console screen just before the video cut in: "ตรงนี้ทำได้ไหมให้คลิปที่กรอบของเราแล้วค่อยขยายให้เต็มจอไม่ใช่แบบเปิด
คลิปขึ้นมาเลย ... ทำเสร็จขอดูก่อน"; 27 Nov on the first try: "มีให้เลือกจะให้กรอบเท่าคลิป หรือคลิปเท่ากับ แล้วมันดูไม่สมูท
เท่าไหร่เลย", then, of the tech video's own opening -- a camera pushing in on a car's screen: "ให้เหมือนช่วงแรกของคลิปฟิลนี้เลย").

  * client/assets/ceremony-show.js `frame()` / `hold()` / `push()` / `pushEnd()` -- where the slide that is up has a
    screen a film may open in (an act's `cs-screen`, or SCREENS for the acts signed with the slides: emma_console's doors
    window, s07_l02), the act's own moves of it held still, the whole stage's camera into it;
  * client/voice-preview.html mirrorClipPlay -- with that screen up the film fills it (cover, the screen's corners) in a
    box laid over it, fades in, plays there, then the camera goes in ('push', the default) or the box grows over a
    darkening stage ('cover'); no screen = full screen at once, as before.

Run on the REAL /mirror page and listener in headless Chromium, the real s07_l02 slide; the film is the ceremony's
logo clip standing in for the event's (data/events/clips/ is the robot's, not this suite's). Each test was seen RED
with its change undone (a copy of the page/engine served in place of the file -- never the file edited).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import secrets
import socket
import threading
import time
from pathlib import Path

import pytest

from app import ceremony_slides as cs, face_mirror
from app.config import settings
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
ENGINE = (ROOT / "client" / "assets" / "ceremony-show.js").read_text(encoding="utf-8")
PAGE = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")

#: a real Chromium on the real page and a real clip: past the suite's 20 s on a busy PC
CHROMIUM = pytest.mark.timeout(120)
W, H = 1280, 720


def _between(text: str, start: str, end: str) -> str:
    a = text.index(start)
    return text[a:text.index(end, a)]


# ---- the source --------------------------------------------------------------------------------------------------------

def test_the_engine_names_the_signed_acts_screen_without_touching_the_act():
    """The slides' approval digest covers an act's bytes (ceremony_slides.digest): the doors window's screen and the act's
    own moves of it are named in the engine, the act file is not the place."""
    assert "var SCREENS = { emma_console: { screen: '.ec-screen .ec-scr', hold: '.ec-zoomw, .ec-amb' } };" in ENGINE
    found = _between(ENGINE, "  function screenOf(run) {", "\n  }\n")
    assert "run.root.querySelector('.cs-screen')" in found and "(run.act && !run.revealed)" in found
    api = _between(ENGINE, "  window.CeremonyShow = {", "};")
    for name in ("frame: frame", "hold: hold", "push: push", "pushEnd: pushEnd"):
        assert name in api, name
    # every way a slide's stage is taken over ends a camera gone into the last one's screen
    for fn in ("  function show(slide, opts) {", "  function clear() {", "  function revealStart(m) {"):
        assert "pushEnd();" in _between(ENGINE, fn, "\n  }\n"), fn
    act = (ROOT / "client" / "assets" / "ceremony-show" / "acts" / "emma_console.js").read_text(encoding="utf-8")
    assert "cs-screen" not in act


def test_the_page_asks_the_engine_only_from_the_subtitles_block_and_the_film_keeps_its_protocol():
    block = _between(PAGE, "    var MIRROR_SUB_CHARS = ", "    // ---- a film over the face, on the room screen only")
    for name in ("mirrorSlideScreen", "mirrorSlideHold", "mirrorSlidePush", "mirrorSlidePushEnd"):
        assert "    function %s(" % name in block, name
    film = _between(PAGE, "    // ---- a film over the face, on the room screen only", "    var mirrorKeepCtx = null;")
    assert "CeremonyShow" not in film and "ws.send" not in film and "sock.send" not in film
    assert "    var MIRROR_CLIP_FIT = 'cover';" in film               # (the one switch: 'push' | 'cover'; owner 27 Nov: cover)
    # (one name, one function: the slide's own frame tick is mirrorSlideFrame -- a second declaration of a name
    # silently replaces the first in this page)
    for name in ("mirrorSlideScreen", "mirrorSlideHold", "mirrorSlidePush", "mirrorSlidePushEnd", "mirrorClipFrame",
                 "mirrorClipCover", "mirrorClipCurve", "mirrorClipXf"):
        assert PAGE.count("function %s(" % name) == 1, name
    play = _between(PAGE, "    function mirrorClipPlay(cue) {", "\n    }\n")
    # (a cue is its number, its film and that film's address -- review 27 Nov: the number alone matched an orphan film's
    # after a robot restart; and one played to its end here is not played again)
    assert "if (same(mirrorClipCue) && mirrorClipVideo) return;" in play
    assert "if (same(mirrorClipDone)) return;" in play
    assert "c.seq === cue.seq && c.id === cue.id && c.url === cue.url" in play
    assert "document.body.appendChild(mirrorClipFrame(v) || v);" in play
    stop = _between(PAGE, "    function mirrorClipStop() {", "\n    }\n")
    assert stop.index("mirrorClipBox.remove()") < stop.index("if (!mirrorClipVideo) return;")
    assert stop.index("mirrorClipSubFade.cancel()") < stop.index("if (!mirrorClipVideo) return;")


# ---- the page, for real ------------------------------------------------------------------------------------------------

@pytest.fixture
def hall(real, monkeypatch):
    """app/mirror_server on a port of its own, on a loop this test can hand face_mirror's calls to (its queues are that
    loop's), the room screen's token. -> (url, on_loop)."""
    import uvicorn

    from app import mirror_server

    face_mirror.reset()
    monkeypatch.setattr(settings, "mirror_token", secrets.token_urlsafe(12))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    loop = asyncio.new_event_loop()
    server = uvicorn.Server(uvicorn.Config(mirror_server.app, host="127.0.0.1", port=port, lifespan="off",
                                           log_level="warning", access_log=False))
    thread = threading.Thread(target=lambda: loop.run_until_complete(server.serve()), daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)

    def on_loop(fn, *args):
        done: concurrent.futures.Future = concurrent.futures.Future()

        def go():
            try:
                done.set_result(fn(*args))
            except BaseException as exc:  # noqa: BLE001 -- handed back to the test
                done.set_exception(exc)
        loop.call_soon_threadsafe(go)
        return done.result(10)

    yield "http://127.0.0.1:%d/mirror?token=%s" % (port, settings.mirror_token), on_loop
    server.should_exit = True
    thread.join(10)
    face_mirror.reset()


@pytest.fixture
def cover_page():
    """'cover' is the page as it is (owner 27 Nov ~01:00 picked it after watching both demos)."""
    text = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert text.count("    var MIRROR_CLIP_FIT = 'cover';") == 1


@pytest.fixture
def push_page(monkeypatch, tmp_path):
    """The page with its one switch on 'push' (the camera into the screen -- the other choice; a copy served in place
    of the file)."""
    from app import mirror_server

    text = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert text.count("    var MIRROR_CLIP_FIT = 'cover';") == 1
    copy = tmp_path / "voice-preview.html"
    copy.write_text(text.replace("    var MIRROR_CLIP_FIT = 'cover';", "    var MIRROR_CLIP_FIT = 'push';"), encoding="utf-8")
    monkeypatch.setattr(mirror_server, "PAGE", copy)


FILM = ROOT / "data" / "ceremony" / "assets" / "c_logo_reveal.mp4"

#: every frame the page draws: the film and its box as drawn, the stage's camera, the dark behind, the Thai line, the
#: slide's screen
SAMPLE = """() => { window.__s = []; const t0 = performance.now();
  const rect = e => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; };
  const tick = () => {
    const v = document.getElementById('mirrorClip'), box = document.getElementById('mirrorClipBox');
    const b = document.getElementById('mirrorClipBack'), st = document.querySelector('.cs-stage'), sub = document.querySelector('.mirror-sub');
    const eng = window.CeremonyShow, f = eng && eng.frame ? eng.frame() : null, row = { t: performance.now() - t0, f: f };
    if (v) { const c = getComputedStyle(v);
      row.v = Object.assign(rect(v), { tf: c.transform, bg: c.backgroundColor, mark: v.__mark || null }); }
    if (box) { const c = getComputedStyle(box);
      row.box = Object.assign(rect(box), { o: +c.opacity, tf: c.transform,
        grow: box.getAnimations().some(a => a.effect.getKeyframes().some(k => !!k.transform)) }); }
    row.cam = st ? getComputedStyle(st).transform : null;
    row.b = b ? +getComputedStyle(b).opacity : null;
    row.sub = sub ? +getComputedStyle(sub).opacity : null;
    window.__s.push(row);
    if (window.__s.length < 3000) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick); }"""


def _open(browser, url: str, on_loop, *, slide: bool):
    if not FILM.is_file():
        pytest.skip("the ceremony's logo clip is not on this machine -- NOT checked here: that the event's film opens in "
                    "the slide's frame and the camera goes into it")
    page = browser.new_page(viewport={"width": W, "height": H})
    said: list[str] = []
    # (the face's 3D Emma asks for WebGL, which this suite's Chromium has off: not this page's error)
    page.on("pageerror", lambda e: None if "WebGL" in str(e) else said.append(str(e)))
    body = FILM.read_bytes()
    page.route("**/event-clip/**", lambda route: route.fulfill(body=body, content_type="video/mp4",
                                                                headers={"Accept-Ranges": "bytes"}))
    page.goto(url)
    end = time.monotonic() + 20
    while not face_mirror.watching() and time.monotonic() < end:
        time.sleep(0.1)
    assert face_mirror.watching(), "the page never connected"
    page.wait_for_function("() => !!window.CeremonyShow")
    on_loop(face_mirror.call_started)
    on_loop(face_mirror.publish_json, {"type": "ready", "output_rate": 24000, "profile": "ceremony"})
    page.wait_for_function("() => document.documentElement.classList.contains('mirror-show')")
    if slide:
        s = cs.for_cue("s07_l02", lang="en", drafts=True)
        assert s is not None and s["act"] == "emma_console"
        on_loop(face_mirror.subtitle, {"id": "s07_l02", "text": "ได้เลยค่ะคุณมิกิ ขอเชิญทุกท่านรับชมค่ะ", "seconds": 30,
                                        "slide": s})
        page.wait_for_function("() => { const st = window.CeremonyShow.state(); return st.up && st.started && "
                               "!!window.CeremonyShow.frame(); }", timeout=15000)
        page.wait_for_timeout(600)                     # (its window risen and still)
    return page, said


def _play(page, on_loop, seq: int = 1):
    page.evaluate(SAMPLE)
    on_loop(face_mirror.clip_play, {"seq": seq, "id": "tech_presentation", "url": "/event-clip/" + "a" * 64})


def _samples(page) -> list[dict]:
    return page.evaluate("() => window.__s")


def _near(a: dict, b: dict, px: float) -> bool:
    return all(abs(a[k] - b[k]) <= px for k in ("x", "y", "w", "h"))


def _covers(v: dict, box: dict, px: float = 1.5) -> bool:
    """The film's picture covers the part of the box that is on the screen: no light of the screen beside it."""
    x0, y0 = max(0.0, box["x"]), max(0.0, box["y"])
    x1, y1 = min(W, box["x"] + box["w"]), min(H, box["y"] + box["h"])
    return v["x"] <= x0 + px and v["y"] <= y0 + px and v["x"] + v["w"] >= x1 - px and v["y"] + v["h"] >= y1 - px


FULL = {"x": 0, "y": 0, "w": W, "h": H}
FULL_AT_ONCE = "() => { const v = document.getElementById('mirrorClip'); return v && getComputedStyle(v).transform === 'none'; }"
FILLED = ("() => { const v = document.getElementById('mirrorClip'), b = document.getElementById('mirrorClipBox'); return v && b && "
          "getComputedStyle(v).transform === 'none' && getComputedStyle(b).transform === 'none'; }")


def _phases(rows):
    """-> (the rows with the film's box, the first drawn one's index, the hold's rows, the grow's rows)."""
    seen = [r for r in rows if r.get("box")]
    assert seen, "the film never opened in a box"
    k = next(i for i, r in enumerate(seen) if r["box"]["o"] > 0)
    held = [r for r in seen[k:] if not r["box"]["grow"] and r["box"]["w"] < 0.9 * W]
    grow = [r for r in seen if r["box"]["grow"]]
    return seen, k, held, grow


@CHROMIUM
def test_the_film_fills_the_screen_then_the_camera_goes_into_it(hall, browser, push_page):
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=True)
    try:
        _play(page, on_loop)
        page.wait_for_function(FILLED, timeout=15000)
        page.wait_for_timeout(300)
        rows = _samples(page)
    finally:
        page.close()
    assert said == []
    seen, k, held, grow = _phases(rows)
    first = seen[0]
    # from its first frame on the page: the box lies on the console's screen of light, the picture covering it
    assert first["f"] is not None and _near(first["box"], first["f"], 3.0) and first["box"]["o"] == 0, first
    assert first["v"]["w"] < 0.75 * W and _covers(first["v"], first["box"])
    assert abs(first["v"]["w"] - first["box"]["w"]) < 3                    # (as wide as the screen: cover, no light beside it)
    # drawn: fading in there, the stage still, the Thai line still up; it plays there a moment before the camera moves
    painted = seen[k]
    assert painted["cam"] == "none" and painted["sub"] > 0.5 and _covers(painted["v"], painted["box"])
    assert held[-1]["t"] - painted["t"] >= 500, (painted["t"], held[-1]["t"])
    assert all(r["f"] is not None and _near(r["box"], r["f"], 3.0) and _covers(r["v"], r["box"]) for r in held)
    # the camera: the whole stage and the box as one -- the box stays on the screen as both move, the picture always
    # covers what of the screen is on view, nothing ever shrinks, the Thai line goes
    assert grow and all(r["cam"] not in (None, "none") for r in grow[1:])
    assert all(r["f"] is None or _near(r["box"], r["f"], 3.0) for r in grow), [(r["box"], r["f"]) for r in grow[:3]]
    assert all(_covers(r["v"], r["box"]) for r in grow), [(r["v"], r["box"]) for r in grow if not _covers(r["v"], r["box"])][:3]
    for key in ("box", "v"):
        widths = [r[key]["w"] for r in grow]
        assert all(b >= a - 1.0 for a, b in zip(widths, widths[1:])), (key, [(i, round(a, 1), round(b, 1)) for i, (a, b) in enumerate(zip(widths, widths[1:])) if b < a - 1.0])
    assert len(grow) >= 10 and 1000 <= grow[-1]["t"] - grow[0]["t"] <= 2600     # (drawn as a move, not a jump)
    end = grow[-1]["box"]                                                   # (the screen's edges out past the view's)
    assert end["x"] < -5 and end["y"] < -5 and end["x"] + end["w"] > W + 5 and end["y"] + end["h"] > H + 5, end
    assert grow[-1]["sub"] < 0.05 and all(r["b"] is None for r in seen)
    # nothing snaps: the film is whole before the camera ends, and the handing over to the plain full-screen film is
    # the same picture
    assert _near(grow[-1]["v"], FULL, 1.0)
    after = next(r for r in seen if r["t"] > grow[-1]["t"])
    assert _near(after["v"], FULL, 0.5) and after["v"]["tf"] == "none"
    last = seen[-1]
    assert _near(last["v"], FULL, 0.5) and _near(last["box"], FULL, 0.5) and last["v"]["bg"] == "rgb(0, 0, 0)"
    assert last["cam"] == "none"                                            # (the stage back under it, unseen)


@CHROMIUM
def test_cover_grows_the_films_box_over_a_darkening_stage(hall, browser, cover_page):
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=True)
    try:
        _play(page, on_loop)
        page.wait_for_function(FILLED, timeout=15000)
        page.wait_for_timeout(300)
        rows = _samples(page)
    finally:
        page.close()
    assert said == []
    seen, k, held, grow = _phases(rows)
    assert _near(seen[0]["box"], seen[0]["f"], 3.0) and _covers(seen[0]["v"], seen[0]["box"])
    assert grow and all(r["cam"] == "none" for r in seen)                # (no camera: the stage stays)
    assert all(_covers(r["v"], r["box"]) for r in grow)
    backs = [r["b"] for r in grow if r["b"] is not None]
    assert backs and backs[0] < 0.2 and all(b >= a - 0.01 for a, b in zip(backs, backs[1:]))
    assert _near(seen[-1]["v"], FULL, 0.5) and seen[-1]["b"] == 1 and seen[-1]["v"]["tf"] == "none"


@CHROMIUM
def test_with_no_slide_up_the_film_is_full_screen_from_its_first_frame_as_before(hall, browser):
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=False)
    try:
        assert page.evaluate("() => window.CeremonyShow.frame()") is None
        _play(page, on_loop)
        page.wait_for_function("() => { const v = document.getElementById('mirrorClip'); return v && !v.paused && "
                               "v.currentTime > 0.3; }", timeout=15000)
        rows = _samples(page)
        extra = page.evaluate("() => !!document.getElementById('mirrorClipBack') || !!document.getElementById('mirrorClipBox')")
    finally:
        page.close()
    assert said == []
    seen = [r for r in rows if r.get("v")]
    assert seen and extra is False and all(r["b"] is None and r.get("box") is None for r in rows)
    for r in seen:                                       # every frame: the whole screen, black round it, the stage still
        assert _near(r["v"], FULL, 0.5) and r["v"]["tf"] == "none" and r["v"]["bg"] == "rgb(0, 0, 0)", r
        assert r["cam"] == "none"


@CHROMIUM
def test_a_stop_mid_push_takes_the_film_down_at_once_and_gives_the_line_back(hall, browser, push_page):
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=True)
    try:
        _play(page, on_loop)
        # the camera moving: the box wider than the screen it opened on, not yet past the view
        page.wait_for_function("() => { const b = document.getElementById('mirrorClipBox'); if (!b) return false;"
                               " const w = b.getBoundingClientRect().width; return w > 0.85 * %d && w < 1.4 * %d; }"
                               % (W, W), timeout=15000, polling="raf")
        on_loop(face_mirror.clip_stop)
        page.wait_for_function("() => !document.getElementById('mirrorClip') && !document.getElementById('mirrorClipBox')"
                               " && !document.getElementById('mirrorClipBack')", timeout=1500)
        page.wait_for_timeout(1500)                      # (and nothing of it comes back: no frame tick left running)
        gone = page.evaluate("() => !document.getElementById('mirrorClip') && !document.getElementById('mirrorClipBox')")
        sub = page.evaluate("() => document.querySelector('.mirror-sub').getAnimations().length")
    finally:
        page.close()
    assert said == [] and gone is True and sub == 0


@CHROMIUM
def test_a_stop_mid_grow_on_the_shipped_cover_page_takes_it_all_down(hall, browser, cover_page):
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=True)
    try:
        _play(page, on_loop)
        # the camera moving: the box wider than the screen it opened on, not yet past the view
        page.wait_for_function("() => { const b = document.getElementById('mirrorClipBox'); if (!b) return false;"
                               " const w = b.getBoundingClientRect().width; return w > 0.85 * %d && w < 1.4 * %d; }"
                               % (W, W), timeout=15000, polling="raf")
        on_loop(face_mirror.clip_stop)
        page.wait_for_function("() => !document.getElementById('mirrorClip') && !document.getElementById('mirrorClipBox')"
                               " && !document.getElementById('mirrorClipBack')", timeout=1500)
        page.wait_for_timeout(1500)                      # (and nothing of it comes back: no frame tick left running)
        gone = page.evaluate("() => !document.getElementById('mirrorClip') && !document.getElementById('mirrorClipBox')")
        sub = page.evaluate("() => document.querySelector('.mirror-sub').getAnimations().length")
    finally:
        page.close()
    assert said == [] and gone is True and sub == 0


@CHROMIUM
def test_a_reconnects_replay_of_the_same_cue_does_not_restart_the_film(hall, browser):
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=True)
    try:
        _play(page, on_loop, seq=4)
        page.wait_for_function(FILLED, timeout=15000)
        page.evaluate("() => { document.getElementById('mirrorClip').__mark = 'first'; }")
        t_before = page.evaluate("() => document.getElementById('mirrorClip').currentTime")
        page.evaluate(SAMPLE)
        on_loop(face_mirror.clip_play, {"seq": 4, "id": "tech_presentation", "url": "/event-clip/" + "a" * 64})
        page.wait_for_timeout(800)
        rows = _samples(page)
        t_after = page.evaluate("() => document.getElementById('mirrorClip').currentTime")
    finally:
        page.close()
    assert said == []
    seen = [r["v"] for r in rows if r.get("v")]
    assert seen and all(v["mark"] == "first" and _near(v, FULL, 0.5) and v["tf"] == "none" for v in seen)
    assert t_after > t_before                            # (the same film, rolling on -- not from its start)


@CHROMIUM
def test_the_acts_own_zoom_does_not_start_under_the_film(hall, browser, push_page):
    """s07_l02's own end (options.end 'zoom', owner 20 Nov): 900 ms after the line settles its window zooms into the
    screen for 2.6 s. A film cued as the line ends holds that still: the camera alone goes in, the box on the screen."""
    url, on_loop = hall
    page, said = _open(browser, url, on_loop, slide=True)
    try:
        # her line said to its end (its beats on time, the screen's light settled) and over: its end hook's zoom is due
        # 900 ms later -- the film is cued 700 ms after, so that zoom would start while the film waits in the screen
        page.evaluate("() => window.CeremonyShow.progress(1)")
        page.wait_for_timeout(1400)
        page.evaluate("() => window.CeremonyShow.settle()")
        page.wait_for_timeout(700)
        _play(page, on_loop)
        page.wait_for_function(FILLED, timeout=15000)
        rows = _samples(page)
        page.wait_for_timeout(400)
        released = page.evaluate("() => document.querySelector('.ec-zoomw').style.transform")
    finally:
        page.close()
    assert said == []
    seen, k, held, grow = _phases(rows)
    # held: the screen never zoomed while the film waited (its light's own settle to full size, .995 -> 1, is all that
    # moves -- this test fires the line's beats late, after the cue)
    stills = [r["f"]["w"] for r in seen if r["f"] is not None and r["t"] < grow[0]["t"]]
    assert max(stills) / min(stills) < 1.02, (min(stills), max(stills))
    assert all(r["f"] is None or _near(r["box"], r["f"], 3.0) for r in grow)
    assert released == ""                                                   # (let go once the film covers everything)
