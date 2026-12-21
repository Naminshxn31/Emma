"""The music under the logo on the hall's screen (owner 30 Nov 2026 ~21:15: "ตอนเราเชื่อมจอเวลาเปิดโลโก้ให้เปิดเพลงในไฟล์นี้
ด้วยได้ไหม C:\\Users\\Lenovo\\Desktop\\videoplayback (1).mp4 แล้วก็ให้มันหยุดตอน emma เริ่ม หรือเพิ่มปุ่มเปิดปิดเพลงมา").

* The laptop (app/room_agent.py): ROOM_AGENT_HALL_MUSIC = the owner's file (a full path or a name on the desktop), served at
  /hall-music to its own page only -- a video file's sound track is what plays; /health says found / kind / size, never
  the path.
* The robot (app/hall_films.music_url): the laptop's address the robot reaches its agent on.
* The page (client/assets/hall-music.js): plays only while the show rests (the logo), from its start each time it is turned
  on, cut short by her voice, faded by the rest's end; a laptop without the file = silence, said."""
from __future__ import annotations

import io
import json
import math
import os
import re
import struct
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app import hall_films, hall_music, room_agent
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "client" / "assets" / "hall-music.js"


# ---- the laptop ------------------------------------------------------------------------------------------------------

@pytest.fixture
def desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("PUBLIC", raising=False)
    monkeypatch.setattr(room_agent, "HALL_BACKDROP_STILL_S", 0.0)
    return home / "Desktop"


def test_the_owners_file_by_its_full_path_a_video_included(desktop, monkeypatch):
    song = desktop / "videoplayback (1).mp4"
    song.write_bytes(b"\0" * 2048)
    monkeypatch.setattr(room_agent, "HALL_MUSIC", str(song))
    assert room_agent._hall_music() == song
    status = room_agent.hall_music_status()
    assert status == {"set": True, "found": True, "ext": ".mp4", "mb": 0.0}
    assert str(desktop) not in json.dumps(status, ensure_ascii=False)                 # (never the path: the account's name)
    monkeypatch.setattr(room_agent, "HALL_MUSIC", str(desktop / "videoplayback (2).mp4"))   # (not there)
    assert room_agent._hall_music() is None and room_agent.hall_music_status()["found"] is False
    notes = desktop / "notes.txt"
    notes.write_text("x", encoding="utf-8")
    monkeypatch.setattr(room_agent, "HALL_MUSIC", str(notes))                         # (not a sound)
    assert room_agent._hall_music() is None


def test_or_by_a_name_on_the_desktop_the_newest(desktop, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_MUSIC", "videoplayback*")
    old = desktop / "videoplayback.mp4"
    old.write_bytes(b"\0")
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    (desktop / "videoplayback (1).docx").write_bytes(b"\0")
    assert room_agent._hall_music() == old
    new = desktop / "videoplayback (1).m4a"
    new.write_bytes(b"\0")
    os.utime(new, (time.time() - 60, time.time() - 60))
    assert room_agent._hall_music() == new


def test_none_set_is_none_and_the_backdrop_is_its_own(desktop, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_MUSIC", "")
    monkeypatch.setattr(room_agent, "HALL_BACKDROP", "*Final*")
    (desktop / "แนวนอน Final.mp4").write_bytes(b"\0")
    assert room_agent._hall_music() is None
    assert room_agent.hall_music_status() == {"set": False, "found": False, "ext": None, "mb": None}
    assert room_agent._hall_backdrop() == desktop / "แนวนอน Final.mp4"              # (the shared lookup: unchanged)


def test_the_agent_serves_it_to_its_own_page_only(desktop, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room_agent, "LOG_DIR", tmp_path / "room-agent")
    song = desktop / "videoplayback (1).mp4"
    song.write_bytes(b"MUSIC")
    monkeypatch.setattr(room_agent, "HALL_MUSIC", str(song))
    client = TestClient(room_agent.create_app())
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: False)
    assert client.get("/hall-music").status_code == 403
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: True)
    r = client.get("/hall-music")
    assert r.status_code == 200 and r.content == b"MUSIC" and r.headers["content-type"].startswith("audio/mp4")
    assert r.headers["cache-control"] == "no-store"
    assert client.get("/health").json()["hall_music"] == {"set": True, "found": True, "ext": ".mp4", "mb": 0.0}
    monkeypatch.setattr(room_agent, "HALL_MUSIC", "")
    assert client.get("/hall-music").status_code == 404


# ---- the robot: where ------------------------------------------------------------------------------------------------

def test_the_robot_says_where_on_the_laptops_own_address(monkeypatch):
    monkeypatch.setattr(hall_films, "screen", lambda: {"agent": "http://192.168.79.250:8777", "name": "จอล็อบบี้"})
    assert hall_films.music_url() == "http://192.168.79.250:8777/hall-music"
    monkeypatch.setattr(hall_films, "screen", lambda: {"agent": "http://127.0.0.1:18777"})   # (a tunnel: no address)
    assert hall_films.music_url() is None
    monkeypatch.setattr(hall_films, "screen", lambda: None)
    assert hall_films.music_url() is None


def test_the_page_takes_only_a_laptops_music_address():
    rx = re.search(r"var SRC = (/.+/);", ENGINE.read_text(encoding="utf-8")).group(1)
    assert rx == r"/^https?:\/\/[A-Za-z0-9.-]+:\d{1,5}\/hall-music$/"


# ---- the robot: when (app/hall_music.py, hooked in app/face_mirror.py) ------------------------------------------------------------------------

LAPTOP = "http://192.168.79.250:8777/hall-music"


@pytest.fixture
def mirror(monkeypatch):
    from app import face_mirror

    face_mirror.reset()
    monkeypatch.setattr(hall_films, "music_url", lambda: LAPTOP)
    yield face_mirror
    face_mirror.reset()


def _screen(fm):
    import asyncio

    q: asyncio.Queue = asyncio.Queue()
    fm._clients.add(q)
    return q


def _told(q) -> list[dict]:
    out = []
    while not q.empty():
        item = q.get_nowait()
        if isinstance(item, str):
            m = json.loads(item)
            if m.get("type") == "mirror_music":
                out.append(m)
    return out


def test_on_tells_the_screens_where_and_off_why(mirror):
    q = _screen(mirror)
    assert hall_music.turn(True, "logo") is True
    assert _told(q) == [{"type": "mirror_music", "on": True, "why": "logo", "src": LAPTOP, "level": 0.55}]
    assert hall_music.state()["on"] is True
    assert hall_music.turn(False, "staff") is True
    assert _told(q) == [{"type": "mirror_music", "on": False, "why": "staff"}]
    assert hall_music.state() == {"on": False, "why": "staff", "can": True, "screen": None, "after_s": None, "level": 0.55}


def test_no_laptop_address_no_music(mirror, monkeypatch):
    q = _screen(mirror)
    monkeypatch.setattr(hall_films, "music_url", lambda: None)
    assert hall_music.turn(True, "logo") is False
    assert _told(q) == [] and hall_music.state()["on"] is False and hall_music.state()["can"] is False


def test_her_voice_stops_it_once_and_the_script_the_slide_the_debut_the_red_stop_too(mirror):
    q = _screen(mirror)
    hall_music.turn(True, "logo")
    _told(q)
    mirror.publish_audio(b"\x01\x00" * 480)                            # (her first word, any call)
    mirror.publish_audio(b"\x01\x00" * 480)
    assert _told(q) == [{"type": "mirror_music", "on": False, "why": "voice"}]     # (once: not a message a chunk)
    for why, do in (("line", lambda: mirror.subtitle({"id": "c1", "text": "Hello"})),
                    ("red_stop", mirror.subtitle_cut),
                    ("slide", lambda: mirror.motion({"template": "act"}, "c2"))):
        hall_music.turn(True, "staff")
        _told(q)
        do()
        assert _told(q) == [{"type": "mirror_music", "on": False, "why": why}], why
    hall_music.turn(True, "staff")
    _told(q)
    mirror.reveal({"seq": 1, "numbers": [], "zero_s": 1, "impact_s": 2, "clip_at_s": 0, "settle_s": 3, "length_s": 4})
    assert _told(q) == [{"type": "mirror_music", "on": False, "why": "debut"}]


def test_off_while_off_says_nothing_and_the_logo_slide_down_is_not_a_slide(mirror):
    q = _screen(mirror)
    mirror.publish_audio(b"\x01\x00" * 480)
    mirror.subtitle_cut()
    assert _told(q) == []
    hall_music.turn(True, "logo")
    _told(q)
    mirror.motion(None, None)                                           # ("ตอบสด"'s slide down: the logo loop, not a slide)
    mirror.logo()
    assert _told(q) == [] and hall_music.state()["on"] is True


def test_a_screen_that_joins_is_told_what_should_be(mirror):
    hall_music.turn(True, "open")
    join = [json.loads(x) for x in mirror.snapshot()]
    assert {"type": "mirror_music", "on": True, "why": "open", "src": LAPTOP, "level": 0.55} in join
    hall_music.turn(False, "voice")
    join = [json.loads(x) for x in mirror.snapshot()]
    # (a screen back from a blink, still playing what was stopped meanwhile, is told to stop)
    assert {"type": "mirror_music", "on": False, "why": "voice"} in join


def test_the_cards_page_reads_what_the_hall_page_says_it_plays(mirror):
    q = _screen(mirror)
    mirror._kinds[q] = {"sound": True, "w": 1920, "h": 1080, "coarse": False}
    hall_music.turn(True, "logo")
    assert hall_music.state()["screen"] is None                      # (no beat yet: not known)
    mirror.note_alive(q, json.dumps({"type": "alive", "audio": "running", "music": "unavailable"}))
    assert hall_music.state()["screen"] == "unavailable"
    mirror.note_alive(q, json.dumps({"type": "alive", "audio": "running", "music": "playing"}))
    assert hall_music.state()["screen"] == "playing"
    mirror.note_alive(q, json.dumps({"type": "alive", "audio": "running", "music": "<b>x</b>"}))   # (only its own words)
    assert hall_music.state()["screen"] is None


# ---- the page: a real Chromium, the real player -----------------------------------------------------------------------

def _tone(seconds: float = 6.0, rate: int = 24000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                               for i in range(int(seconds * rate))))
    return out.getvalue()


class _Hall(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    song: bytes | None = None
    kind = "audio/wav"
    delay = 0.0

    def log_message(self, *_a):
        pass

    def _send(self, body: bytes, kind: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/plain"):
            cls = b"" if self.path == "/plain" else b" class='mirror-show-only'"
            self._send(b"<!doctype html><html" + cls + b"><body>hall"
                       b"<script src='/assets/hall-music.js'></script></body></html>", "text/html")
        elif self.path == "/assets/hall-music.js":
            self._send(ENGINE.read_bytes(), "text/javascript")
        elif self.path == "/hall-music" and self.song is not None:
            time.sleep(self.delay)                    # (a slow first byte: the owner's file is 1,067 MB)
            self._send(self.song, self.kind)
        else:
            self._send(b"{}", "application/json", 404)


@pytest.fixture
def hall(browser):  # noqa: F811 -- the fixture
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Hall)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % server.server_address[1]
    pages = []

    def open_(song: bytes | None = _tone(), kind: str = "audio/wav", path: str = "/", delay: float = 0.0):
        _Hall.song = song
        _Hall.kind = kind
        _Hall.delay = delay
        page = browser.new_page()
        pages.append(page)
        page.goto(base + path)
        page.wait_for_function("() => !!window.HallMusic")
        return page
    open_.src = base + "/hall-music"
    # (the same file by another address: the laptop's address changed in the robot's table)
    open_.src2 = "http://localhost:%d/hall-music" % server.server_address[1]
    yield open_
    for page in pages:
        page.close()
    server.shutdown()


def _say(page, **m):
    page.evaluate("(m) => window.HallMusic.message(m)", m)


def _rest(page, on: bool):
    page.evaluate("(on) => document.documentElement.classList.toggle('mirror-rest', on)", on)


def _dbg(page):
    return page.evaluate("() => window.HallMusic.debug()")


CHROMIUM = pytest.mark.timeout(120)


@CHROMIUM
def test_on_plays_only_while_the_logo_is_up_and_rises_to_its_level(hall):
    page = hall()
    _say(page, on=True, src=hall.src)
    page.wait_for_timeout(400)
    assert page.evaluate("() => window.HallMusic.state()") == "waiting"                # (the show is not at rest: silent)
    assert _dbg(page) is None or _dbg(page)["paused"]
    _rest(page, True)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    page.wait_for_timeout(1800)
    d = _dbg(page)
    assert not d["paused"] and 0.5 <= d["volume"] <= 0.56, d                           # (faded up to LEVEL, no further)
    _rest(page, False)                                                                 # (a line / a slide took the stage)
    page.wait_for_timeout(1200)
    assert _dbg(page)["paused"] and _dbg(page)["volume"] == 0
    assert page.evaluate("() => window.HallMusic.state()") == "waiting"


@CHROMIUM
def test_her_voice_cuts_it_short_and_on_again_starts_from_the_top(hall):
    page = hall()
    _rest(page, True)
    _say(page, on=True, src=hall.src)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    page.wait_for_timeout(2500)
    assert _dbg(page)["at"] > 2.0
    _say(page, on=False, why="voice")
    page.wait_for_timeout(350)                                                         # (quick: under her first word)
    d = _dbg(page)
    assert d["paused"] and d["volume"] == 0, d
    assert page.evaluate("() => window.HallMusic.state()") == "off"
    _say(page, on=True, src=hall.src)                                                  # (the cards page's button)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    assert _dbg(page)["at"] < 1.5                                                      # (from its start, not mid-song)


@CHROMIUM
def test_the_same_word_again_is_not_a_new_start(hall):
    # (a screen back from a Wi-Fi blink is told `on` again by the snapshot: the music plays on, it does not jump back)
    page = hall()
    _rest(page, True)
    _say(page, on=True, src=hall.src)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    page.wait_for_timeout(2500)
    _say(page, on=True, src=hall.src)
    page.wait_for_timeout(200)
    d = _dbg(page)
    assert not d["paused"] and d["at"] > 2.0, d
    # ...nor while it waits (the rest taken down a moment -- a ceremony call that came and went with no word of hers)
    _rest(page, False)
    page.wait_for_timeout(1000)
    _say(page, on=True, src=hall.src)
    _rest(page, True)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    assert _dbg(page)["at"] > 2.0


@CHROMIUM
def test_no_file_on_the_laptop_is_silence_said(hall):
    page = hall(song=None)
    _rest(page, True)
    _say(page, on=True, src=hall.src)
    page.wait_for_function("() => window.HallMusic.state() === 'unavailable'", timeout=10000)
    _say(page, on=True, src="http://127.0.0.1:1/somewhere-else")                       # (not the laptop's /hall-music)
    page.wait_for_timeout(200)
    assert page.evaluate("() => window.HallMusic.state()") == "off"


@CHROMIUM
def test_a_video_with_no_sound_track_is_said_to_have_none(hall):
    # (the owner's "videoplayback (1).mp4" is 1,067 MB: a YouTube download is often the picture alone -- the hall would be
    # silent while the cards page said "playing")
    page = hall(song=(ROOT / "tests" / "data" / "hall-music" / "picture_only.webm").read_bytes(), kind="audio/webm")
    _rest(page, True)
    _say(page, on=True, src=hall.src)
    page.wait_for_function("() => window.HallMusic.state() === 'no_sound'", timeout=15000)
    # ...and a file with a sound track stays "playing" past the same check
    page2 = hall()
    _rest(page2, True)
    _say(page2, on=True, src=hall.src)
    page2.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    page2.wait_for_timeout(4500)
    assert page2.evaluate("() => window.HallMusic.state()") == "playing"


# ---- the big screen connecting (face_mirror.serve) -------------------------------------------------------------------------

class _Page:
    """A /ws/mirror page for face_mirror.serve: keeps what it was told, stays until `leave()`."""
    query_params: dict = {}

    def __init__(self):
        import asyncio

        self.inbox = asyncio.Queue()
        self.got: list = []

    async def receive(self):
        return await self.inbox.get()

    async def send_text(self, text):
        self.got.append(json.loads(text))

    async def send_bytes(self, _b):
        pass

    async def close(self, code=1000):
        pass

    def leave(self):
        self.inbox.put_nowait({"type": "websocket.disconnect"})

    def music(self):
        return [m for m in self.got if m.get("type") == "mirror_music"]


ALOUD = {"sound": True, "w": 1920, "h": 1080, "coarse": False}


def test_a_page_connecting_never_turns_it_on_only_a_press_does(mirror):
    # (review 30 Nov ~22:45: "a hall page after a minute with none" = a robot server restart mid-ceremony, or a long Wi-Fi
    # drop of the laptop -- the music came back by itself after Emma had started)
    import asyncio

    async def run():
        async def visit(kind, film=False):
            page = _Page()
            task = asyncio.create_task(mirror.serve(page, kind, film=film))
            await asyncio.sleep(0.05)
            page.leave()
            await task
            return page.music()

        mirror._state["hall_left_at"] = None                          # (a server just restarted: no hall page seen yet)
        # (a page that held the music before a restart is told it is off -- 1 Dec ~08:05 on the robot: it played on)
        assert await visit(ALOUD) == [{"type": "mirror_music", "on": False, "why": "restart"}] and hall_music.state()["on"] is False
        mirror._state["hall_left_at"] = time.monotonic() - 900        # (back after a quarter of an hour without Wi-Fi)
        # (a page that held the music before a restart is told it is off -- 1 Dec ~08:05 on the robot: it played on)
        assert await visit(ALOUD) == [{"type": "mirror_music", "on": False, "why": "restart"}] and hall_music.state()["on"] is False
        # pressed on, then Emma started: a page back after any gap is told off
        hall_music.turn(True, "logo")
        hall_music.off("voice")
        mirror._state["hall_left_at"] = time.monotonic() - 900
        assert await visit(ALOUD) == [{"type": "mirror_music", "on": False, "why": "voice"}]
    # (on a thread of its own: the module's sync Playwright keeps an event loop running on this one)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        pool.submit(asyncio.run, run()).result(timeout=60)


def test_a_press_while_her_voice_still_sounds_waits_for_its_end(mirror, monkeypatch):
    # (her answer reaches the robot 4-6x faster than it is spoken: its last chunk -- the voice hook -- is long gone when
    # staff press in its last seconds; the music must not come in over her)
    q = _screen(mirror)
    end = time.monotonic() + 6.0
    monkeypatch.setitem(mirror._robot_voice, "until", lambda: end)
    hall_music.turn(True, "staff")
    m = _told(q)[0]
    assert m["on"] is True and 5000 <= m["after_ms"] <= 6000, m
    assert 5.0 <= hall_music.state()["after_s"] <= 6.0
    join = [json.loads(x) for x in mirror.snapshot() if "mirror_music" in x]
    assert join[0]["after_ms"] <= m["after_ms"]                           # (a page joining: what is left of it)
    monkeypatch.setitem(mirror._robot_voice, "until", lambda: time.monotonic() - 1)     # (her voice over)
    hall_music.turn(False, "staff")
    hall_music.turn(True, "staff")
    assert "after_ms" not in _told(q)[-1] and hall_music.state()["after_s"] is None
    monkeypatch.setitem(mirror._robot_voice, "until", lambda: 1 / 0)               # (a clock that cannot be read: no hold)
    hall_music.turn(False, "staff")
    hall_music.turn(True, "staff")
    assert "after_ms" not in _told(q)[-1]


def test_a_page_that_went_quiet_is_not_believed(mirror, monkeypatch):
    q = _screen(mirror)
    hall_music.turn(True, "logo")
    mirror.note_alive(q, json.dumps({"type": "alive", "audio": "running", "music": "playing"}))
    assert hall_music.state()["screen"] == "playing"
    at, said = hall_music._pages[q]
    hall_music._pages[q] = (at - hall_music.STALE_S - 1, said)            # (the laptop asleep: no beat since)
    assert hall_music.state()["screen"] is None


def test_the_open_press_turns_it_on(mirror, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server
    from app import event_host
    from app.config import settings

    async def opened(want, by=None):
        return {"ok": True}

    async def refused(want, by=None):
        return {"ok": False, "error": "unreachable"}

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    monkeypatch.setattr(settings, "staff_open_big_screen", True)
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        monkeypatch.setattr(event_host, "big_screen", refused)
        client.post("/event/big-screen", json={"want": "open"})
        assert hall_music.state()["on"] is False                           # (nothing opened: nothing plays)
        monkeypatch.setattr(event_host, "big_screen", opened)
        assert client.post("/event/big-screen", json={"want": "open"}).json()["ok"] is True
        assert hall_music.state()["on"] is True and hall_music.state()["why"] == "open"


# ---- the cards page ------------------------------------------------------------------------------------------------------

def test_the_button_the_logo_press_and_the_state(mirror, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server
    from app.config import settings

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as anon:
        assert anon.post("/event/hall-music", json={"on": True}).status_code in (401, 403)
    assert hall_music.state()["on"] is False                           # the cookie-less press did nothing
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/hall-music", json={"on": "yes"}).status_code == 400
        r = client.post("/event/hall-music", json={"on": True}).json()
        assert r["ok"] is True and r["hall_music"]["on"] is True and r["hall_music"]["why"] == "staff"
        r = client.post("/event/hall-music", json={"on": False}).json()
        assert r["ok"] is True and r["hall_music"]["on"] is False
        # "ขึ้นโลโก้" brings the music too (no screen connected: the press says so, the music waits for one)
        client.post("/event/big-screen", json={"want": "logo"})
        assert hall_music.state() == {"on": True, "why": "logo", "can": True, "screen": None, "after_s": None, "level": 0.55}
        monkeypatch.setattr(hall_films, "music_url", lambda: None)
        hall_music.turn(False, "staff")
        r = client.post("/event/hall-music", json={"on": True}).json()
        assert r["ok"] is False and r["error"] == "no_laptop" and r["error_th"]
    doc: dict = {}
    server._screen_block(doc, False)
    assert doc["screen_link"]["hall_music"] == {"on": False, "why": "staff", "can": False, "screen": None, "after_s": None, "level": 0.55}


def test_the_pages_carry_it():
    page = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    row = page[page.index('id="screenRow"'):page.index("</div>", page.index('id="screenRow"'))]
    assert 'id="hallMusic"' in row
    assert 'data-src="hallMusic"' in page                               # the iPad's panel mirrors it
    assert "post('/event/hall-music', { on: want }" in page
    hall = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert "if (t === 'mirror_music') { mirrorHallMusic(said); return; }" in hall
    at = hall.index("if (t === 'mirror_music')")
    assert hall.rfind("sock.onmessage", 0, at) > hall.rfind("function onMessage", 0, at)    # (the mirror's own socket)
    # a hall screen that plays sound only, never the robot's chest frame
    assert "if (!mirrorSound || (typeof mirrorFilm !== 'undefined' && mirrorFilm)) return;" in hall
    # what it plays goes up on the alive beat (the cards page shows that, not the press)
    assert "music: hm ? hm.state() : undefined" in hall
    # the robot gone = the music stops after a while (the cards page could not turn it off)
    link = hall[hall.index("function mirrorCatwalkLink(up)"):]
    assert "if (hm) { if (up) hm.found(); else hm.lost(); }" in link[:link.index("\n    }\n")]


#: hall-music.js changed = bump HALL_MUSIC_V in voice-preview.html (/assets has no Cache-Control: the hall keeps the old file)
HALL_MUSIC_TAG = ("20261130-c", "82f4080516249c71")


def test_the_players_tag_moves_with_it():
    import hashlib

    hall = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert re.findall(r"var HALL_MUSIC_V = '([\w-]+)'", hall) == [HALL_MUSIC_TAG[0]]
    digest = hashlib.sha256(ENGINE.read_bytes()).hexdigest()[:16]
    assert digest == HALL_MUSIC_TAG[1], (
        "hall-music.js changed: bump HALL_MUSIC_V in voice-preview.html and set HALL_MUSIC_TAG = (<new tag>, %r)" % digest)


@CHROMIUM
def test_after_ms_starts_it_only_when_her_voice_is_over(hall):
    page = hall()
    _rest(page, True)
    _say(page, on=True, src=hall.src, after_ms=1500)
    page.wait_for_timeout(700)
    assert page.evaluate("() => window.HallMusic.state()") == "waiting"
    assert _dbg(page) is None or _dbg(page)["paused"]
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)


@CHROMIUM
def test_a_new_address_leaves_no_old_player_behind(hall):
    # (review 30 Nov: the old element kept playing at full level for good -- even through her voice's "off")
    page = hall()
    page.evaluate("""() => { window.__players = [];
        const real = window.Audio;
        window.Audio = function () { const a = new real(); window.__players.push(a); return a; }; }""")
    _rest(page, True)
    _say(page, on=True, src=hall.src)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    _say(page, on=True, src=hall.src2)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    assert page.evaluate("() => window.__players.length") == 2
    assert page.evaluate("() => window.__players[0].paused")                  # (the old one: silent at once)
    _say(page, on=False, why="voice")
    page.wait_for_timeout(400)
    assert page.evaluate("() => window.__players.every(a => a.paused)")


@CHROMIUM
def test_a_page_that_never_rests_says_so_instead_of_waiting(hall):
    page = hall(path="/plain")
    _rest(page, True)
    _say(page, on=True, src=hall.src)
    page.wait_for_timeout(500)
    assert page.evaluate("() => window.HallMusic.state()") == "not_show"
    assert _dbg(page) is None


@CHROMIUM
def test_stopped_before_it_began_is_not_no_file(hall):
    # (review 30 Nov: pause() during a pending play() rejects with AbortError -- the lamp said "no file on the laptop")
    page = hall(delay=2.5)                        # (its play() still pending when the fade's pause comes, 0.8 s later)
    _rest(page, True)
    page.evaluate("(src) => { window.HallMusic.message({on: true, src: src}); "
                  "document.documentElement.classList.remove('mirror-rest'); }", hall.src)
    page.wait_for_timeout(3500)
    assert page.evaluate("() => window.HallMusic.state()") == "waiting"


# ---- its loudness: the cards page's "เสียงเพลง − / +" (owner 30 Nov ~23:20 "สามารถเพิ่มลดเสียงได้ไหม") ----------------------

def test_the_level_steps_and_stays_in_its_range_and_every_screen_is_told(mirror):
    q = _screen(mirror)
    assert hall_music.state()["level"] == 0.55
    assert hall_music.volume(+1) == 0.65
    assert json.loads(q.get_nowait()) == {"type": "mirror_music_level", "level": 0.65}
    for _ in range(10):
        hall_music.volume(+1)
    assert hall_music.state()["level"] == 1.0                           # (the most an <audio> plays)
    for _ in range(20):
        hall_music.volume(-1)
    assert hall_music.state()["level"] == 0.05                          # (never 0: "off" is the other button)
    hall_music.turn(True, "staff")
    on = [json.loads(x) for x in mirror.snapshot() if "mirror_music" in x][0]
    assert on["level"] == 0.05                                           # (a screen that joins starts at it)


def test_the_endpoint_moves_it(mirror, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server
    from app.config import settings

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/hall-music", json={"volume": "loud"}).status_code == 400
        assert client.post("/event/hall-music", json={"volume": "up"}).json()["hall_music"]["level"] == 0.65
        assert client.post("/event/hall-music", json={"volume": "down"}).json()["hall_music"]["level"] == 0.55
        assert hall_music.state()["on"] is False                        # (a level is not an on)


def test_the_pages_carry_the_level():
    page = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    row = page[page.index('id="screenRow"'):page.index("</div>", page.index('id="screenRow"'))]
    # (1 Dec ~07:50 the owner: the buttons move "ทั้งหมดของจอใหญ่ทีเดียว" -- the laptop's volume, not the music alone; the
    # music's own level stays in the server, set by nothing on the page: tests/test_hall_music.py's volume tests below)
    assert 'id="hallVolDown"' in row and 'id="hallVolUp"' in row and 'id="hallMusicDown"' not in page
    assert 'data-src="hallVolDown"' in page and 'data-src="hallVolUp"' in page            # (the iPad's panel)
    assert "post('/event/hall-volume', { step: way }" in page
    hall = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert "if (t === 'mirror_music_level') { mirrorHallMusic(said); return; }" in hall
    # before the player is loaded every word waits, in order (a level after an `on` must not lose the `on`)
    loader = hall[hall.index("function mirrorHallMusic(m) {"):]
    loader = loader[:loader.index("\n    }\n")]
    assert "mirrorHallMusicLater.push(m);" in loader and "later.forEach(" in loader


@CHROMIUM
def test_the_level_moves_what_plays_and_the_next_start(hall):
    page = hall()
    _rest(page, True)
    _say(page, on=True, src=hall.src, level=0.3)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    page.wait_for_timeout(1800)
    assert abs(_dbg(page)["volume"] - 0.3) < 0.02
    page.evaluate("() => window.HallMusic.message({type: 'mirror_music_level', level: 0.9})")
    page.wait_for_timeout(600)
    assert abs(_dbg(page)["volume"] - 0.9) < 0.02
    _say(page, on=False, why="voice")
    page.wait_for_timeout(400)
    page.evaluate("() => window.HallMusic.message({type: 'mirror_music_level', level: 0.15})")   # (while off: no sound)
    page.wait_for_timeout(300)
    assert _dbg(page)["paused"] and _dbg(page)["volume"] == 0
    _say(page, on=True, src=hall.src)
    page.wait_for_function("() => window.HallMusic.state() === 'playing'", timeout=10000)
    page.wait_for_timeout(1800)
    assert abs(_dbg(page)["volume"] - 0.15) < 0.02                       # (the next start is at the new level)


# ---- every sound of the hall at once: the hall laptop's own volume (owner 1 Dec ~07:50 "ทั้งหมดของจอใหญ่ทีเดียว") -----------

class _Ran:
    """subprocess.run stand-in: the PowerShell the agent would run is kept, never run (this PC's volume is not a test's)."""

    def __init__(self, said: str):
        self.said, self.scripts = said, []

    def __call__(self, cmd, **kw):
        import base64
        from types import SimpleNamespace

        loader = base64.b64decode(cmd[-1]).decode("utf-16-le")
        path = re.search(r"Get-Content -LiteralPath '([^']+)'", loader).group(1)
        self.scripts.append(Path(path).read_text(encoding="utf-8-sig"))
        return SimpleNamespace(stdout=(self.said + chr(10)).encode(), stderr=b"", returncode=0)


def test_the_laptop_moves_its_own_volume_a_step_and_says_where_it_is(monkeypatch, tmp_path):
    import subprocess

    monkeypatch.setattr(room_agent, "WINDOWS", True)
    monkeypatch.setattr(room_agent, "LOG_DIR", tmp_path)
    ran = _Ran('{"ok":true,"master_volume":0.6,"master_mute":false}')
    monkeypatch.setattr(subprocess, "run", ran)
    assert room_agent.emma_screen_volume(step="up") == {"ok": True, "volume": 60, "mute": False}
    script = ran.scripts[-1]
    assert "$mode = 'volume'" in script and "$volumeDelta = 10" in script and "$volume = -1" in script
    assert "__DELTA__" not in script and "__VOLUME__" not in script
    room_agent.emma_screen_volume(step="down")
    assert "$volumeDelta = -10" in ran.scripts[-1]
    room_agent.emma_screen_volume(level="35")
    assert "$volume = 35" in ran.scripts[-1] and "$volumeDelta = 0" in ran.scripts[-1]
    room_agent.emma_screen_volume()                                     # (read only)
    assert "$volume = -1" in ran.scripts[-1] and "$volumeDelta = 0" in ran.scripts[-1]
    assert room_agent.emma_screen_volume(step="sideways")["ok"] is False
    assert room_agent.emma_screen_volume(level="loud")["ok"] is False
    # the keeper's own modes get a delta of 0 (a placeholder left in = a PowerShell that does not parse)
    hold = room_agent._own_script(1, -1)
    assert "$volumeDelta = 0" in hold and "__DELTA__" not in hold
    # the volume block touches nothing of the keeper: no state file, no sessions, no windows
    block = hold[hold.index("if ($mode -eq 'volume') {"):hold.index("if ($mode -eq 'check') {")]
    assert "Save-State" not in block and "Minimize" not in block and "Sessions" not in block
    cap = room_agent.CAPABILITIES["emma_screen_volume"]
    assert cap.optional == ("step", "level") and cap.args == ()


def _off_thread(coro):
    """asyncio.run on a thread of its own: the module's sync Playwright keeps an event loop running on this one."""
    import asyncio
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=60)


def test_the_robot_asks_only_the_volume_and_keeps_what_it_heard(monkeypatch):
    import asyncio

    from app import room_screens

    asked = []

    async def ask(screen, action, args, timeout=0):
        asked.append((action, args))
        return {"ok": True, "volume": 70, "mute": False}

    room_screens.reset()
    real_ask = room_screens._ask
    monkeypatch.setattr(room_screens, "_ask", ask)
    monkeypatch.setattr(room_screens, "pick", lambda name, pose=None: {"name": "จอล็อบบี้", "agent": "http://x:1", "token": "t"})
    assert room_screens.volume_state() is None
    out = _off_thread(room_screens.volume("up"))
    assert out == {"ok": True, "screen": "จอล็อบบี้", "volume": 70, "mute": False, "error": None}
    assert asked == [("emma_screen_volume", {"step": "up"})]
    assert room_screens.volume_state()["level"] == 70
    assert _off_thread(room_screens.volume("loud"))["ok"] is False and len(asked) == 1
    # (the surface the robot may ask a room PC: open, close, the volume -- nothing else)
    assert room_screens.VOLUME == "emma_screen_volume"
    with pytest.raises(ValueError):
        _off_thread(real_ask({}, "open_program", {}))
    room_screens.reset()


def test_the_cards_page_button_and_an_old_laptop(mirror, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server
    from app import room_screens
    from app.config import settings

    async def old_agent(step, name=None):
        return {"ok": False, "screen": "จอล็อบบี้", "volume": None, "mute": None, "error": "unknown action"}

    async def new_agent(step, name=None):
        return {"ok": True, "screen": "จอล็อบบี้", "volume": 40, "mute": False, "error": None}

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/hall-volume", json={"step": "loud"}).status_code == 400
        monkeypatch.setattr(room_screens, "volume", old_agent)
        r = client.post("/event/hall-volume", json={"step": "up"}).json()
        assert r["ok"] is False and "ลงโปรแกรมชุดใหม่" in r["error_th"]
        monkeypatch.setattr(room_screens, "volume", new_agent)
        assert client.post("/event/hall-volume", json={"step": "down"}).json()["volume"] == 40
    doc: dict = {}
    server._screen_block(doc, False)
    assert set(doc["screen_link"]["hall_volume"]) == {"can", "last"}


def test_the_screen_opened_or_the_logo_up_do_not_start_it_over_the_walk_the_globe_or_the_debut(mirror, monkeypatch):
    # (17's review 1 Dec: "เปิดจอใหญ่" at 08:59:23 turned the logo's music on over card 1's live walk music)
    import time as _t

    for key, value, taken in (("catwalk", {"track": "walk", "duck": False}, "walk"),
                              ("globe", _t.monotonic(), "globe"),
                              ("reveal_until", _t.monotonic() + 30, "debut")):
        mirror.reset()
        monkeypatch.setitem(mirror._state, key, value)
        assert hall_music.speakers_taken() == taken
        for why in ("open", "logo"):
            assert hall_music.turn(True, why) is True and hall_music.state()["on"] is False, (key, why)
        assert hall_music.turn(True, "staff") is True and hall_music.state()["on"] is True      # (its own button: on)
    mirror.reset()
    assert hall_music.speakers_taken() is None
    hall_music.turn(True, "logo")
    assert hall_music.state()["on"] is True
