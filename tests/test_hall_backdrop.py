"""The event's backdrop on the hall's screen instead of the show's logo (owner 28 Nov 2026 ~19:15, the clip "แนวนอน Final"
on the hall laptop's desktop: "เวลาเราเปิดจอใหญ่ก็ให้เป็นคลิปนี้วนไปได้ไหม เอาแทนโลโก้เรา เพราะมันเป็น backdrop งานด้วย
ส่วนของเราซีนเราก็เหมือนเดิมไปก่อน" -> silent; "ขึ้นโลโก้" brings it back).

* The laptop (app/room_agent.py): its agent finds the file on the logged-on person's desktop by a name pattern
  (ROOM_AGENT_HALL_BACKDROP) and serves it at /hall-backdrop to its own page only; /health says found / kind / size,
  never the path.
* The robot (app/hall_films.backdrop_url, ceremony_slides.acts_manifest): says where -- the laptop's address the robot
  reaches its agent on.
* The page (ceremony-show.js backdropSetup/backdropUpdate): looped, muted, over the held logo wherever the logo is up,
  seen once it plays; never over the ceremony's dark opening or the debut; a laptop without one = the logo."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import ceremony_reveal, ceremony_slides as cs, hall_films, room_agent
from tests import test_ceremony_reveal as tcr
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name
from tests.test_hall_logo_still import CHROMIUM, CLIP, _Files, _rest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = (ROOT / "client" / "assets" / "ceremony-show.js").read_text(encoding="utf-8")


# ---- the laptop: finding the owner's file ---------------------------------------------------------------------------

@pytest.fixture
def desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("PUBLIC", raising=False)
    monkeypatch.setattr(room_agent, "HALL_BACKDROP_STILL_S", 0.0)
    return home / "Desktop"


def test_the_backdrop_is_found_by_its_name_either_way_the_label_reads(desktop, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "*นอน*Final*")
    (desktop / "notes.txt").write_text("x", encoding="utf-8")
    (desktop / "แนวนอน Final.docx").write_text("x", encoding="utf-8")               # (not a film)
    clip = desktop / "แนวนอน Final.mp4"
    clip.write_bytes(b"\0" * 2048)
    os.utime(clip, (time.time() - 3600, time.time() - 3600))
    assert room_agent._hall_backdrop() == clip
    newer = desktop / "แฉวนอน final.mov"                                              # (the other reading; newer)
    newer.write_bytes(b"\0" * 4096)
    os.utime(newer, (time.time() - 60, time.time() - 60))
    assert room_agent._hall_backdrop() == newer
    status = room_agent.hall_backdrop_status()
    assert status == {"set": True, "found": True, "ext": ".mov", "mb": 0.0}
    assert str(desktop) not in json.dumps(status, ensure_ascii=False)                 # (never the path: the account's name)


def test_a_file_still_being_written_is_not_served_yet(desktop, monkeypatch):
    # (review 28 Nov: "newest wins" served an export still being written)
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "*Final*")
    monkeypatch.setattr(room_agent, "HALL_BACKDROP_STILL_S", 10.0)
    old = desktop / "a Final.mp4"
    old.write_bytes(b"\0")
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    (desktop / "b Final.mp4").write_bytes(b"\0")                                      # (just now: still being written)
    assert room_agent._hall_backdrop() == old


def test_none_set_or_none_there_is_none(desktop, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "")
    (desktop / "แนวนอน Final.mp4").write_bytes(b"\0")
    assert room_agent._hall_backdrop() is None
    assert room_agent.hall_backdrop_status() == {"set": False, "found": False, "ext": None, "mb": None}
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "*Backdrop*")
    assert room_agent._hall_backdrop() is None and room_agent.hall_backdrop_status()["found"] is False


def test_a_full_path_is_taken_as_it_is(tmp_path, monkeypatch):
    clip = tmp_path / "bd.webm"
    clip.write_bytes(b"\0")
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", str(clip))
    assert room_agent._hall_backdrop() == clip
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", str(tmp_path / "bd.avi"))
    assert room_agent._hall_backdrop() is None


def test_the_agent_serves_it_to_its_own_page_only(desktop, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room_agent, "LOG_DIR", tmp_path / "room-agent")
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "*นอน*Final*")
    (desktop / "แนวนอน Final.mp4").write_bytes(b"BACKDROP")
    client = TestClient(room_agent.create_app())
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: False)
    assert client.get("/hall-backdrop").status_code == 403
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: True)
    r = client.get("/hall-backdrop")
    assert r.status_code == 200 and r.content == b"BACKDROP" and r.headers["content-type"].startswith("video/mp4")
    assert client.get("/health").json()["hall_backdrop"]["found"] is True
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "")
    assert client.get("/hall-backdrop").status_code == 404


# ---- the robot: where -------------------------------------------------------------------------------------------------

def test_the_robot_says_where_on_the_laptops_own_address(monkeypatch):
    monkeypatch.setattr(hall_films, "screen", lambda: {"agent": "http://192.168.79.250:8777", "name": "จอล็อบบี้"})
    assert hall_films.backdrop_url() == "http://192.168.79.250:8777/hall-backdrop"
    monkeypatch.setattr(hall_films, "screen", lambda: {"agent": "http://127.0.0.1:18777"})   # (a tunnel: no address)
    assert hall_films.backdrop_url() is None
    monkeypatch.setattr(hall_films, "screen", lambda: None)
    assert hall_films.backdrop_url() is None


def test_the_acts_list_carries_it_only_when_there_is_a_laptop(real, monkeypatch):
    monkeypatch.setattr(hall_films, "backdrop_url", lambda: "http://192.168.79.250:8777/hall-backdrop")
    assert cs.acts_manifest()["backdrop"] == "http://192.168.79.250:8777/hall-backdrop"
    monkeypatch.setattr(hall_films, "backdrop_url", lambda: None)
    assert "backdrop" not in cs.acts_manifest()


def test_the_engine_takes_only_a_laptops_backdrop_address():
    rx = re.search(r"var BACKDROP = (/.+/);", ENGINE).group(1)
    assert rx == r"/^https?:\/\/[A-Za-z0-9.-]+:\d{1,5}\/hall-backdrop$/"
    assert "if (m && m.backdrop) backdropSetup(m.backdrop);" in ENGINE
    assert ENGINE.index("if (m && m.idle) idleSetup(m.idle);") < ENGINE.index("if (m && m.backdrop) backdropSetup")


# ---- the screen: a real Chromium, the real engine ------------------------------------------------------------------------

class _WithBackdrop(_Files):
    backdrop: bytes | None = None

    def do_GET(self):
        if self.path.split("?")[0] == "/hall-backdrop":
            if self.backdrop is None:
                return self._send(b"", "text/plain", 404)
            body = self.backdrop
            asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if asked:
                a, b = int(asked.group(1)), int(asked.group(2) or len(body) - 1)
                return self._send(body[a:b + 1], "video/mp4", 206, {"Content-Range": "bytes %d-%d/%d" % (a, b, len(body)),
                                                                    "Accept-Ranges": "bytes"})
            return self._send(body, "video/mp4", 200, {"Accept-Ranges": "bytes"})
        return super().do_GET()


@pytest.fixture
def hall(real, browser):
    """open(backdrop=True) -> the hall's ?show=1 page on the engine and the real files, the ceremony's dark opening, the
    backdrop (the wave clip standing in for the owner's file) served by the same server as the laptop's agent."""
    spec = tcr._short(ceremony_reveal.info())
    spec["dark"] = "build"
    clip, still = cs.asset_index()[cs.IDLE_CLIP], cs.asset_index()[cs.IDLE_STILL]
    sound, wave = cs.asset_index()[cs.reveal_sound_id()], cs.asset_index()[cs.reveal_video_id()]
    _WithBackdrop.files = {e["sha256"]: (Path(e["file"]).read_bytes(), kind) for e, kind in
                           ((clip, "video/mp4"), (still, "image/webp"), (sound, "audio/mpeg"), (wave, "video/mp4"))}
    _WithBackdrop.clip_sha = clip["sha256"]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _WithBackdrop)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    pages = []

    def open_page(*, backdrop: bool = True):
        CLIP.update(bps=0, refuse=False)
        _WithBackdrop.backdrop = Path(wave["file"]).read_bytes() if backdrop else None
        _WithBackdrop.manifest = {"acts": {}, "reveal": spec, "backdrop": "http://127.0.0.1:%d/hall-backdrop" % port,
                                  "idle": {"src": "/ceremony-asset/%s" % clip["sha256"], "w": 1920, "h": 1080,
                                           "type": "video/mp4", "still": "/ceremony-asset/%s" % still["sha256"]}}
        _WithBackdrop.shell = tcr.SHELL.replace('class="mirror mirror-show"',
                                                'class="mirror mirror-show mirror-show-only"')
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.said = []
        page.on("pageerror", lambda e: page.said.append(str(e)))
        pages.append(page)
        page.goto("http://127.0.0.1:%d/" % port)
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


BD = """() => { const st = document.querySelector('.cs-stage'), el = document.querySelector('.cs-hallbd'),
  v = el && el.querySelector('video');
  return {on: st.classList.contains('cs-bd-on'), ready: !!el && el.classList.contains('cs-bd-ready'),
          shown: !!el && getComputedStyle(el).visibility === 'visible' && +getComputedStyle(el).opacity > 0.5,
          playing: !!v && !v.paused, muted: !!v && v.muted, loop: !!v && v.loop, black: st.classList.contains('cs-black'),
          dbt: st.classList.contains('cs-dbt-on'), idle: st.classList.contains('cs-idle-on')}; }"""


def _until(page, test, limit_s=8.0):
    began = time.time()
    while time.time() - began < limit_s:
        look = page.evaluate(BD)
        if test(look):
            return look
        page.wait_for_timeout(100)
    return page.evaluate(BD)


@CHROMIUM
def test_at_rest_the_backdrop_loops_silent_over_the_logo(hall):
    page = hall()
    page.wait_for_timeout(800)
    dark = page.evaluate(BD)
    _rest(page)                                                    # "ขึ้นโลโก้" / no ceremony call
    look = _until(page, lambda x: x["shown"] and x["playing"])
    assert page.said == []
    assert not dark["on"] and dark["black"], dark                  # the ceremony's dark opening: not covered
    assert look["on"] and look["ready"] and look["shown"] and look["playing"], look
    assert look["muted"] and look["loop"], look


@CHROMIUM
def test_a_laptop_without_one_keeps_the_logo(hall):
    page = hall(backdrop=False)
    page.wait_for_timeout(600)
    _rest(page)
    page.wait_for_timeout(2500)
    look = page.evaluate(BD)
    assert page.said == []
    assert look["idle"] and not look["on"] and not look["shown"], look      # (the held logo, as before)


@CHROMIUM
def test_the_ceremony_is_as_it_was_the_debut_and_the_logo_held_after_it(hall):
    """Review 28 Nov: after the debut, between it and the first line, the loop came back over the held logo with the
    ceremony's call up. Now: from the call's return through the debut and well after it, never seen."""
    page = hall()
    spec = hall.spec
    page.wait_for_timeout(600)
    _rest(page)
    _until(page, lambda x: x["shown"])
    page.evaluate("() => document.documentElement.classList.remove('mirror-rest')")   # the ceremony's call back
    assert page.evaluate("(m) => window.CeremonyShow.reveal({...m, seq: 5, sound: false})", spec) is True
    began, seen = time.time(), []
    while time.time() - began < spec["length_s"] + 4.0:                               # (and the held logo after it)
        seen.append(page.evaluate(BD))
        page.wait_for_timeout(150)
    assert page.said == []
    assert any(s["dbt"] for s in seen)
    assert not any(s["on"] or s["shown"] for s in seen), [s for s in seen if s["on"] or s["shown"]][:3]


VIS = """() => { const s = getComputedStyle(document.querySelector('.cs-hallbd'));
  return [s.visibility, +s.opacity, s.zIndex]; }"""


@CHROMIUM
def test_not_wanted_it_is_gone_at_once_and_always_under_a_slide(hall):
    """Review 28 Nov: a 0.5 s fade-out at z-index 2 lay over the slide coming up. Now gone the same frame, and its layer
    under the slides' (z 1) whatever happens."""
    page = hall()
    page.wait_for_timeout(600)
    _rest(page)
    _until(page, lambda x: x["shown"])
    page.wait_for_timeout(700)                                     # (its fade-in over)
    up = page.evaluate(VIS)
    page.evaluate("() => document.documentElement.classList.remove('mirror-rest')")
    page.wait_for_timeout(40)
    down = page.evaluate(VIS)
    assert page.said == []
    assert up[0] == "visible" and up[1] > 0.99 and up[2] == "0", up
    assert down[0] == "hidden" and down[1] == 0, down


def test_only_real_frames_count_and_its_class_is_its_own():
    # review 28 Nov: HEVC/ProRes play as sound only (videoWidth 0) -- that is no backdrop; and `.cs-backdrop` is a
    # slide template's class (its vignette was laid over the clip)
    setup = ENGINE[ENGINE.index("  function backdropSetup(url) {"):]
    setup = setup[:setup.index("\n  }\n")]
    assert "bdEl = h('div', 'cs-hallbd');" in setup
    # (1 Dec: the same rule in a block -- it also clears the clips' skip count, tests/test_hall_clips.py)
    assert "if (bdEl && backdropFrames()) { bdEl.classList.add('cs-bd-ready');" in setup
    assert "if (!bdOk && backdropFrames()) { bdOk = true; backdropUpdate(); }" in setup
    assert "function backdropFrames() { return !!bdVideo && bdVideo.videoWidth > 0 && bdVideo.videoHeight > 0; }" in ENGINE
    style = (ROOT / "client" / "assets" / "ceremony-show.css").read_text(encoding="utf-8")
    assert ".cs-hallbd" in style and "cs-backdrop" not in setup and "cs-backdrop" not in ENGINE[
        ENGINE.index("  function backdropUpdate() {"):ENGINE.index("  function idleUpdate() {")]
