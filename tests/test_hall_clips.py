"""The big screen's clips at rest (owner 1 Dec 2026 ~09:55: "อยากเพิ่มจอใหญ่ให้สามารถวิดีโอได้เหมือนกัน จะเป็นวิดีโอสตรอรี่ โลโก้
และก็อีกคลิป โดยเพิ่มช่องกดเป็นหลายอันกับวน แต่เพลงก็ใช้เพลงเดิม" -> Embassy World Story, แนวนอน Final, Embassy Life animetion;
"ก็ทั้งกดเปิดคลิปนั้น กับวนทั้งหมด").

* The laptop (app/room_agent.py): ROOM_AGENT_HALL_CLIPS ("Label=where;...") + ROOM_AGENT_HALL_CLIPS_DIR (a desktop folder:
  every video in it one more button) -> `hall_clips` (labels and ids, never a path) and /hall-clip/<id> to its own page.
* The robot (app/hall_clips.py): the list through its own fixed _ask; the press -> `mirror_rest_clip` {mode, list} with the
  laptop's own addresses; a joining screen is told; the press puts the show at rest (as ขึ้นโลโก้) with the logo's music.
* The page (ceremony-show.js restClip): the backdrop's slot plays the chosen clip -- muted, at rest only -- one looped, or
  all in turn; โลโก้ = none."""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from app import ceremony_reveal, ceremony_slides as cs, hall_clips, hall_films, room_agent
from tests import test_ceremony_reveal as tcr
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name
from tests.test_hall_logo_still import CHROMIUM, CLIP, _Files, _rest

ROOT = Path(__file__).resolve().parents[1]


# ---- the laptop ------------------------------------------------------------------------------------------------------

@pytest.fixture
def desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("PUBLIC", raising=False)
    monkeypatch.setattr(room_agent, "HALL_BACKDROP_STILL_S", 0.0)
    return home / "Desktop"


def _old(f: Path, data: bytes) -> Path:
    """A file written an hour ago (one just written is still being copied in: not served -- HALL_BACKDROP_STILL_S)."""
    f.write_bytes(data)
    os.utime(f, (time.time() - 3600, time.time() - 3600))
    return f


def test_the_laptop_lists_its_clips_in_order_and_never_a_path(desktop, monkeypatch, tmp_path):
    films = tmp_path / "agent" / "data" / "hall-films"
    films.mkdir(parents=True)
    _old(films / "embassy_world_story.mp4", b"S" * 2048)
    monkeypatch.setattr(room_agent, "ROOT", tmp_path / "agent")
    _old(desktop / "แนวนอน Final.mp4", b"F")
    _old(desktop / "Embassy Life animetion.mp4", b"L")
    monkeypatch.setattr(room_agent, "HALL_CLIPS", "Embassy World Story=data/hall-films/embassy_world_story.mp4;"
                                                  "แนวนอน Final=*นอน*Final*;Embassy Life=Embassy Life animetion;Gone=nothing here")
    monkeypatch.setattr(room_agent, "HALL_CLIPS_DIR", "Emma คลิปจอใหญ่")
    room_agent._hall_clips_folder_made()
    folder = desktop / "Emma คลิปจอใหญ่"
    assert folder.is_dir()                                                   # (made at the start: a place to drop one)
    _old(folder / "b clip.webm", b"B")
    _old(folder / "a clip.mp4", b"A")
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    said = room_agent.hall_clips()
    assert said["ok"] is True
    assert [c["label"] for c in said["clips"]] == ["Embassy World Story", "แนวนอน Final", "Embassy Life", "Gone",
                                                    "a clip", "b clip"]
    assert [c["found"] for c in said["clips"]] == [True, True, True, False, True, True]
    assert str(tmp_path) not in json.dumps(said, ensure_ascii=False)        # (never the path: the account's name)
    ids = {c["label"]: c["id"] for c in said["clips"]}
    assert all(re.fullmatch(r"[0-9a-f]{12}", i) for i in ids.values()) and len(set(ids.values())) == 6
    assert ids == {c["label"]: c["id"] for c in room_agent.hall_clips()["clips"]}       # (stable)
    assert room_agent._hall_clip(ids["Embassy Life"]) == desktop / "Embassy Life animetion.mp4"
    assert room_agent._hall_clip(ids["Gone"]) is None
    assert room_agent.CAPABILITIES["hall_clips"].risk == "read"


def test_the_agent_serves_a_clip_to_its_own_page_only(desktop, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room_agent, "LOG_DIR", tmp_path / "room-agent")
    _old(desktop / "แนวนอน Final.mp4", b"FINAL")
    monkeypatch.setattr(room_agent, "HALL_CLIPS", "แนวนอน Final=*นอน*Final*")
    monkeypatch.setattr(room_agent, "HALL_CLIPS_DIR", "")
    cid = room_agent.hall_clips()["clips"][0]["id"]
    client = TestClient(room_agent.create_app())
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: False)
    assert client.get("/hall-clip/" + cid).status_code == 403
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: True)
    r = client.get("/hall-clip/" + cid)
    assert r.status_code == 200 and r.content == b"FINAL" and r.headers["content-type"].startswith("video/mp4")
    assert client.get("/hall-clip/" + "0" * 12).status_code == 404
    assert client.get("/hall-clip/..%2F..%2Fsecret").status_code == 404


# ---- the robot -------------------------------------------------------------------------------------------------------

LAPTOP = {"agent": "http://192.168.79.250:8777", "token": "t", "name": "จอล็อบบี้"}
LISTED = [{"id": "aaaaaaaaaaaa", "label": "Embassy World Story", "found": True},
          {"id": "bbbbbbbbbbbb", "label": "แนวนอน Final", "found": True},
          {"id": "cccccccccccc", "label": "Gone", "found": False}]


@pytest.fixture
def robot(monkeypatch):
    from app import face_mirror

    face_mirror.reset()
    monkeypatch.setattr(hall_films, "screen", lambda: LAPTOP)
    asked = []

    async def ask(action, args=None):
        asked.append(action)
        return {"ok": True, "clips": LISTED}

    monkeypatch.setattr(hall_clips, "_ask", ask)
    hall_clips._ask_seen = asked
    yield face_mirror
    face_mirror.reset()


def _screen(fm):
    q: asyncio.Queue = asyncio.Queue()
    fm._clients.add(q)
    return q


def _told(q, kind="mirror_rest_clip") -> list[dict]:
    out = []
    while not q.empty():
        item = q.get_nowait()
        if isinstance(item, str):
            m = json.loads(item)
            if m.get("type") == kind:
                out.append(m)
    return out


def _off_thread(coro):
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=30)


def test_a_press_tells_the_screens_which_by_the_laptops_own_addresses(robot):
    q = _screen(robot)
    assert _off_thread(hall_clips.refresh())[1]["label"] == "แนวนอน Final"
    out = hall_clips.choose("clip", "bbbbbbbbbbbb")
    assert out["ok"] is True and out["mode"] == "clip"
    assert _told(q) == [{"type": "mirror_rest_clip", "mode": "clip",
                         "list": ["http://192.168.79.250:8777/hall-clip/bbbbbbbbbbbb"]}]
    hall_clips.choose("all")
    assert _told(q)[0]["list"] == ["http://192.168.79.250:8777/hall-clip/aaaaaaaaaaaa",
                                   "http://192.168.79.250:8777/hall-clip/bbbbbbbbbbbb"]      # (not the one it cannot find)
    hall_clips.choose("logo")
    assert _told(q) == [{"type": "mirror_rest_clip", "mode": "logo"}]
    # a screen that joins (a reload, a Wi-Fi blink) is told the choice; the default is the page's own
    assert {"type": "mirror_rest_clip", "mode": "logo"} in [json.loads(x) for x in robot.snapshot()]
    hall_clips.choose("default")
    # (the default is said too, with a laptop: a page reconnecting after a restart drops what it played -- review 1 Dec)
    assert [json.loads(x) for x in robot.snapshot() if "mirror_rest_clip" in x] == [{"type": "mirror_rest_clip", "mode": "default"}]
    # refused: a clip not listed / one it cannot find, a mode that is none, no laptop
    assert hall_clips.choose("clip", "cccccccccccc")["error"] == "unknown_clip"
    assert hall_clips.choose("clip", "dddddddddddd")["error"] == "unknown_clip"
    assert hall_clips.choose("dance")["error"] == "bad_mode"


def test_no_laptop_no_clips(robot, monkeypatch):
    monkeypatch.setattr(hall_films, "screen", lambda: None)
    assert hall_clips.choose("all")["error"] == "no_laptop"
    assert hall_clips.state()["can"] is False


def test_the_cards_page_press_puts_the_show_at_rest_with_the_logo_music(robot, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server
    from app import hall_music
    from app.config import settings

    monkeypatch.setattr(hall_films, "music_url", lambda: "http://192.168.79.250:8777/hall-music")
    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    q = _screen(robot)
    with TestClient(server.app) as anon:
        assert anon.post("/event/hall-clip", json={"mode": "logo"}).status_code in (401, 403)
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/hall-clip", json={"mode": "dance"}).status_code == 400
        r = client.post("/event/hall-clip", json={"mode": "clip", "clip": "aaaaaaaaaaaa"}).json()
        assert r["ok"] is True and r["mode"] == "clip" and r["clip"] == "aaaaaaaaaaaa"
        told = []
        while not q.empty():
            item = q.get_nowait()
            if isinstance(item, str):
                told.append(json.loads(item)["type"])
        # the show at rest (a story or a slide down -- face_mirror.logo), the clip, and the logo's music
        assert "mirror_logo" in told and "mirror_rest_clip" in told and "mirror_music" in told, told
        assert hall_music.state()["on"] is True and hall_music.state()["why"] == "clip"
        # ...but never the music over the walk's (hall_music's guard)
        hall_music.turn(False, "staff")
        monkeypatch.setitem(robot._state, "catwalk", {"track": "walk", "duck": False})
        client.post("/event/hall-clip", json={"mode": "all"})
        assert hall_music.state()["on"] is False
        r = client.post("/event/hall-clip", json={"mode": "clip", "clip": "cccccccccccc"}).json()
        assert r["ok"] is False and r["error_th"]
    doc: dict = {}
    server._screen_block(doc, False)
    assert doc["screen_link"]["hall_clips"]["can"] is True and doc["screen_link"]["hall_clips"]["mode"] == "all"


def test_the_pages_carry_it():
    page = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    row = page[page.index('id="screenRow"'):page.index("</div>", page.index('id="screenRow"'))]
    assert 'id="hallClips"' in row and 'id="ipadHallClips"' in page
    assert "post('/event/hall-clip', clip ? { mode: mode, clip: clip } : { mode: mode }" in page
    hall = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert "if (t === 'mirror_rest_clip') { mirrorRestClip(said); return; }" in hall
    at = hall.index("if (t === 'mirror_rest_clip')")
    assert hall.rfind("sock.onmessage", 0, at) > hall.rfind("function onMessage", 0, at)     # (the mirror's own socket)
    engine = (ROOT / "client" / "assets" / "ceremony-show.js").read_text(encoding="utf-8")
    assert re.search(r"var RESTCLIP = (/.+/);", engine).group(1) == r"/^https?:\/\/[A-Za-z0-9.-]+:\d{1,5}\/hall-clip\/[0-9a-f]{12}$/"


# ---- the screen: a real Chromium, the real engine ----------------------------------------------------------------------

class _WithClips(_Files):
    clips: dict = {}
    backdrop: bytes | None = None
    acts_delay = 0.0

    def _video(self, body: bytes):
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if asked:
            a, b = int(asked.group(1)), int(asked.group(2) or len(body) - 1)
            return self._send(body[a:b + 1], "video/mp4", 206, {"Content-Range": "bytes %d-%d/%d" % (a, b, len(body)),
                                                                "Accept-Ranges": "bytes"})
        return self._send(body, "video/mp4", 200, {"Accept-Ranges": "bytes"})

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/hall-backdrop" and self.backdrop is not None:
            return self._video(self.backdrop)
        if path == "/ceremony-acts.json" and self.acts_delay:
            time.sleep(self.acts_delay)                      # (the acts list late: a clip chosen before the logo is set up)
        m = re.fullmatch(r"/hall-clip/([0-9a-f]{12})", path)
        if m and m.group(1) in self.clips:
            return self._video(self.clips[m.group(1)])
        return super().do_GET()


@pytest.fixture
def hall(real, browser):  # noqa: F811 -- fixtures
    spec = tcr._short(ceremony_reveal.info())
    spec["dark"] = "build"
    clip, still = cs.asset_index()[cs.IDLE_CLIP], cs.asset_index()[cs.IDLE_STILL]
    sound, wave = cs.asset_index()[cs.reveal_sound_id()], cs.asset_index()[cs.reveal_video_id()]
    _WithClips.files = {e["sha256"]: (Path(e["file"]).read_bytes(), kind) for e, kind in
                        ((clip, "video/mp4"), (still, "image/webp"), (sound, "audio/mpeg"), (wave, "video/mp4"))}
    _WithClips.clip_sha = clip["sha256"]
    # (two clips: the debut's wave and the logo's opening clip, standing in for the owner's files)
    _WithClips.clips = {"aaaaaaaaaaaa": Path(wave["file"]).read_bytes(), "bbbbbbbbbbbb": Path(clip["file"]).read_bytes()}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _WithClips)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    pages = []

    def open_page(*, backdrop: bool = True, acts_delay: float = 0.0, then=None):
        CLIP.update(bps=0, refuse=False)
        _WithClips.acts_delay = acts_delay
        _WithClips.backdrop = Path(wave["file"]).read_bytes() if backdrop else None
        _WithClips.manifest = {"acts": {}, "reveal": spec, "backdrop": "http://127.0.0.1:%d/hall-backdrop" % port,
                               "idle": {"src": "/ceremony-asset/%s" % clip["sha256"], "w": 1920, "h": 1080,
                                        "type": "video/mp4", "still": "/ceremony-asset/%s" % still["sha256"]}}
        _WithClips.shell = tcr.SHELL.replace('class="mirror mirror-show"', 'class="mirror mirror-show mirror-show-only"')
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.said = []
        page.on("pageerror", lambda e: page.said.append(str(e)))
        pages.append(page)
        page.goto("http://127.0.0.1:%d/" % port)
        if then is not None:                                 # (before the acts list came: the engine is up, no logo yet)
            page.wait_for_function("() => !!window.CeremonyShow")
            then(page)
        page.wait_for_function("() => !!window.CeremonyShow && !!document.querySelector('.cs-idle video')")
        return page

    open_page.src = lambda cid: "http://127.0.0.1:%d/hall-clip/%s" % (port, cid)
    open_page.backdrop = "http://127.0.0.1:%d/hall-backdrop" % port
    yield open_page
    for page in pages:
        try:
            page.close()
        except Exception:                                   # noqa: BLE001
            pass
    srv.shutdown()


LOOK = """() => { const st = document.querySelector('.cs-stage'), el = document.querySelector('.cs-hallbd'),
  v = el && el.querySelector('video'), r = window.CeremonyShow.restState();
  return {src: r.src, mode: r.mode, k: r.k, on: st.classList.contains('cs-bd-on'),
          shown: !!el && getComputedStyle(el).visibility === 'visible' && +getComputedStyle(el).opacity > 0.5,
          playing: !!v && !v.paused, muted: !!v && v.muted, loop: !!v && v.loop}; }"""


def _until(page, test, limit_s=10.0):
    began = time.time()
    while time.time() - began < limit_s:
        look = page.evaluate(LOOK)
        if test(look):
            return look
        page.wait_for_timeout(100)
    return page.evaluate(LOOK)


def _choose(page, mode, *srcs):
    page.evaluate("(m) => window.CeremonyShow.restClip(m)", {"mode": mode, "list": list(srcs)})


@CHROMIUM
def test_one_clip_loops_silent_where_the_backdrop_was_and_logo_is_none(hall):
    page = hall()
    _rest(page)
    _until(page, lambda x: x["shown"] and x["playing"])                       # (the backdrop, as before)
    _choose(page, "clip", hall.src("bbbbbbbbbbbb"))
    look = _until(page, lambda x: x["shown"] and x["playing"] and x["src"].endswith("bbbbbbbbbbbb"))
    assert look["src"] == hall.src("bbbbbbbbbbbb") and look["muted"] and look["loop"], look
    _choose(page, "logo")
    look = _until(page, lambda x: not x["shown"])
    assert not look["shown"] and not look["playing"] and look["src"] == "", look           # (the logo's held frame)
    _choose(page, "default")
    look = _until(page, lambda x: x["shown"] and x["playing"])
    assert look["src"] == hall.backdrop, look
    # (not one of the laptop's clip addresses: refused, the default kept)
    _choose(page, "clip", "http://evil.example:80/x.mp4")
    assert page.evaluate(LOOK)["mode"] == "default"
    assert page.said == []


@CHROMIUM
def test_all_plays_each_in_turn_round_and_round(hall):
    page = hall()
    _rest(page)
    _choose(page, "all", hall.src("aaaaaaaaaaaa"), hall.src("bbbbbbbbbbbb"))
    look = _until(page, lambda x: x["playing"] and x["src"].endswith("aaaaaaaaaaaa"))
    assert not look["loop"] and look["muted"], look
    for want in ("bbbbbbbbbbbb", "aaaaaaaaaaaa"):
        page.evaluate("() => { const v = document.querySelector('.cs-hallbd video'); v.currentTime = Math.max(0, v.duration - 0.2); }")
        look = _until(page, lambda x, w=want: x["playing"] and x["src"].endswith(w))
        assert look["src"].endswith(want), look
    assert page.said == []


@CHROMIUM
def test_a_clip_waits_for_the_rest_like_the_backdrop(hall):
    # (in the ceremony's show, not at rest: nothing over its stage -- the press itself puts the show at rest, server side)
    page = hall(backdrop=False)
    _choose(page, "clip", hall.src("aaaaaaaaaaaa"))
    page.wait_for_timeout(1500)
    assert not page.evaluate(LOOK)["shown"]
    _rest(page)
    assert _until(page, lambda x: x["shown"] and x["playing"])["shown"]


# ---- the review's cases (1 Dec) -------------------------------------------------------------------------------------------

def test_a_clip_still_being_copied_into_the_folder_is_not_a_button_yet(desktop, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_CLIPS", "")
    monkeypatch.setattr(room_agent, "HALL_CLIPS_DIR", "Emma คลิปจอใหญ่")
    monkeypatch.setattr(room_agent, "HALL_BACKDROP_STILL_S", 10.0)
    room_agent._hall_clips_folder_made()
    folder = desktop / "Emma คลิปจอใหญ่"
    _old(folder / "done.mp4", b"D")
    (folder / "copying.mp4").write_bytes(b"C")                              # (just now: still being copied in)
    assert [c["label"] for c in room_agent.hall_clips()["clips"]] == ["done"]


def test_after_a_robot_restart_a_joining_screen_is_told_the_default(robot):
    # (a hall page reconnects without a reload, still playing the clip it was told before the restart)
    told = [json.loads(x) for x in robot.snapshot() if "mirror_rest_clip" in x]
    assert told == [{"type": "mirror_rest_clip", "mode": "default"}]


@CHROMIUM
def test_a_clip_then_all_starting_with_it_moves_on_and_the_same_word_again_does_not_restart(hall):
    # (review 1 Dec: the loop flag was left from the clip when "all" began with the same address -- one clip for ever)
    page = hall()
    _rest(page)
    _choose(page, "clip", hall.src("aaaaaaaaaaaa"))
    _until(page, lambda x: x["playing"] and x["loop"])
    _choose(page, "all", hall.src("aaaaaaaaaaaa"), hall.src("bbbbbbbbbbbb"))
    look = _until(page, lambda x: not x["loop"])
    assert not look["loop"], look
    page.evaluate("() => { const v = document.querySelector('.cs-hallbd video'); v.currentTime = Math.max(0, v.duration - 0.2); }")
    look = _until(page, lambda x: x["playing"] and x["src"].endswith("bbbbbbbbbbbb"))
    assert look["src"].endswith("bbbbbbbbbbbb"), look
    _choose(page, "all", hall.src("aaaaaaaaaaaa"), hall.src("bbbbbbbbbbbb"))      # (a Wi-Fi blink's snapshot)
    page.wait_for_timeout(300)
    assert page.evaluate(LOOK)["src"].endswith("bbbbbbbbbbbb")
    assert page.said == []


@CHROMIUM
def test_all_skips_a_clip_that_is_gone(hall):
    page = hall()
    _rest(page)
    _choose(page, "all", hall.src("dddddddddddd"), hall.src("bbbbbbbbbbbb"))      # (the first: 404 on the laptop)
    look = _until(page, lambda x: x["playing"] and x["src"].endswith("bbbbbbbbbbbb"))
    assert look["src"].endswith("bbbbbbbbbbbb"), look


@CHROMIUM
def test_a_clip_chosen_before_the_logo_is_set_up_stays_above_it(hall):
    # (review 1 Dec: the slot made first, then the idle logo inserted after it = the held logo painted over the clip)
    page = hall(acts_delay=1.5, then=lambda pg: _choose(pg, "clip", hall.src("bbbbbbbbbbbb")))
    assert page.evaluate("() => !!document.querySelector('.cs-hallbd')")
    order = page.evaluate("""() => { const kids = Array.from(document.querySelector('.cs-stage').children);
        return [kids.findIndex(e => e.classList.contains('cs-idle')), kids.findIndex(e => e.classList.contains('cs-hallbd'))]; }""")
    assert order[0] >= 0 and order[1] > order[0], order
