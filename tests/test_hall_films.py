"""The event's films kept on the hall laptop itself (owner 27 Nov 2026: "เก็บวิดีโอไว้ในโน้ตบุ๊กจอใหญ่").

The rehearsal that day: the hall page fetched the 150 MB tech film from the robot on every big-screen open, card 2 and
reload -- 783 MB in one hour over the robot's 2.4 GHz Wi-Fi, pings to 3.5 s, card 2's preload 6 min 46 s. What these hold:

* the laptop's agent (app/room_agent.py `hall_*`) serves a film only by its sha256 (the robot's own pin of it), only to its
  own machine (loopback or its own LAN address), and fills its store from the robot ONCE -- one download at a time,
  resumed when broken, never kept when the hash is wrong;
* the robot (app/hall_films.py) asks it only what it holds and to fetch one; it names the laptop's copy to the page only
  for films the laptop said it holds; off by default = nothing asked, the films' list as before;
* the page (client/voice-preview.html) plays the laptop's copy and fetches nothing from the robot; refused or broken =
  the robot's copy, as before -- never a black screen;
* /event-clip/<sha> is kept by the screen (its address is its content's hash).

Each test was seen RED with its change undone in memory (a scratch pytest plugin; never the files edited).
"""
from __future__ import annotations

import asyncio
import hashlib
import http.server
import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import event_clips, face_mirror, hall_films, mirror_server, room_agent
from app.config import settings
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name
from tests.test_clip_in_frame import CHROMIUM, FILM, hall  # noqa: F401 -- fixtures, used by name
from tests.test_event_ceremony import event  # noqa: F401 -- fixture, used by name

ROOT = Path(__file__).resolve().parents[1]
FILM_BYTES = b"not really a film"          # the `event` fixture's opening.mp4
FILM_SHA = hashlib.sha256(FILM_BYTES).hexdigest()
LAPTOP = "http://192.168.79.250:8777"
SCREEN = "จอล็อบบี้"
KEY = "laptop-key"


# ---- the laptop's agent ------------------------------------------------------------------------------------------------

@pytest.fixture
def store(tmp_path, monkeypatch):
    """The hall laptop's agent with a film store, its two actions on."""
    folder = tmp_path / "hall-films"
    folder.mkdir()
    monkeypatch.setattr(room_agent, "HALL_FILMS", str(folder))
    monkeypatch.setattr(room_agent, "ROOM_TOKEN", KEY)
    monkeypatch.setattr(room_agent, "ALLOW", {"hall_films", "hall_film_fetch"})
    monkeypatch.setattr(room_agent, "LOG_DIR", tmp_path / "room-agent")
    # (a file written by a test is hashed at the next look; the wait for a copy to settle has its own test)
    monkeypatch.setattr(room_agent, "HALL_FILM_STABLE_S", 0.0)
    room_agent._HALL.update(shas={}, seen={}, films={}, fetch={}, scanned=False)
    yield folder
    room_agent._HALL.update(shas={}, seen={}, films={}, fetch={}, scanned=False)


def _do(client, action, **args):
    return client.post("/do", json={"action": action, "args": args}, headers={"x-room-token": KEY}).json()


def _req(client_ip: str, server_ip: str = "192.168.79.250"):
    return SimpleNamespace(client=SimpleNamespace(host=client_ip), scope={"server": (server_ip, 8777)})


def test_only_this_machine_is_served_its_films():
    own = room_agent._own_machine
    assert own(_req("127.0.0.1")) and own(_req("::1")) and own(_req("::ffff:127.0.0.1"))
    # the hall page on this laptop asks for its own LAN address (no Local Network Access prompt): it arrives FROM it
    assert own(_req("192.168.79.250", "192.168.79.250"))
    assert own(_req("::ffff:192.168.79.250", "192.168.79.250"))
    for other in ("192.168.79.7", "192.168.79.251", "10.0.0.250", "testclient", ""):
        assert not own(_req(other, "192.168.79.250")), other
    assert not own(SimpleNamespace(client=None, scope={"server": ("192.168.79.250", 8777)}))


def test_a_film_is_served_by_its_hash_and_nothing_else(store, monkeypatch):
    (store / "tech_presentation.mp4").write_bytes(FILM_BYTES)
    (store / ("." + "b" * 64 + ".part")).write_bytes(b"half")
    (store / "notes.txt").write_text("x")
    room_agent._hall_scan()
    client = TestClient(room_agent.app)
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: True)
    got = client.get("/hall-film/" + FILM_SHA)
    assert got.status_code == 200 and got.content == FILM_BYTES
    assert got.headers["content-type"].startswith("video/mp4")
    assert client.get("/hall-film/" + "b" * 64).status_code == 404            # a fetch still going is not a film
    assert client.get("/hall-film/" + hashlib.sha256(b"x").hexdigest()).status_code == 404
    assert client.get("/hall-film/../../.env").status_code == 404
    assert client.get("/hall-film/" + FILM_SHA.upper()).status_code == 404
    # another cut under the same name: another hash -- the robot's pin of the old one finds nothing
    (store / "tech_presentation.mp4").write_bytes(b"another cut")
    assert client.get("/hall-film/" + FILM_SHA).status_code == 404          # at once, before the next look
    room_agent._hall_scan()
    assert client.get("/hall-film/" + hashlib.sha256(b"another cut").hexdigest()).content == b"another cut"
    monkeypatch.setattr(room_agent, "_own_machine", lambda request: False)
    assert client.get("/hall-film/" + hashlib.sha256(b"another cut").hexdigest()).status_code == 403


def test_the_store_says_what_it_holds_and_hashes_a_film_once(store, monkeypatch):
    (store / "a.mp4").write_bytes(FILM_BYTES)
    hashed = []
    real_hash = room_agent._sha256_file
    monkeypatch.setattr(room_agent, "_sha256_file", lambda p: hashed.append(p.name) or real_hash(p))
    client = TestClient(room_agent.app)
    for _ in range(3):
        room_agent._hall_scan()
        out = _do(client, "hall_films")
        assert out["ok"] is True and out["films"] == [{"sha": FILM_SHA, "bytes": len(FILM_BYTES)}]
    assert hashed == ["a.mp4"]
    monkeypatch.setattr(room_agent, "HALL_FILMS", "")
    assert _do(client, "hall_films")["ok"] is False                       # no store on this machine: said, not crashed


def test_a_film_still_being_copied_in_is_hashed_only_once_it_stops_changing(store, monkeypatch):
    """Review 27 Nov: a film copied in by hand was hashed again on every request while it grew."""
    monkeypatch.setattr(room_agent, "HALL_FILM_STABLE_S", 0.3)
    hashed = []
    real_hash = room_agent._sha256_file
    monkeypatch.setattr(room_agent, "_sha256_file", lambda p: hashed.append(p.name) or real_hash(p))
    film = store / "tech_presentation.mp4"
    film.write_bytes(FILM_BYTES[:5])
    room_agent._hall_scan()
    with film.open("ab") as f:
        f.write(FILM_BYTES[5:])
    room_agent._hall_scan()
    assert hashed == [] and room_agent.hall_films()["films"] == []
    time.sleep(0.35)
    room_agent._hall_scan()
    assert hashed == ["tech_presentation.mp4"]
    assert room_agent.hall_films()["films"] == [{"sha": FILM_SHA, "bytes": len(FILM_BYTES)}]


def test_serving_a_verified_film_never_waits_on_hashing_another(store, monkeypatch):
    (store / "a.mp4").write_bytes(FILM_BYTES)
    room_agent._hall_scan()
    (store / "b.mp4").write_bytes(b"a big film still being looked at")
    gate, started = threading.Event(), threading.Event()
    real_hash = room_agent._sha256_file

    def slow(path):
        if path.name == "b.mp4":
            started.set()
            gate.wait(10)
        return real_hash(path)

    monkeypatch.setattr(room_agent, "_sha256_file", slow)
    scan = threading.Thread(target=room_agent._hall_scan, daemon=True)
    scan.start()
    try:
        assert started.wait(5)                                                # the scan is hashing b, its lock held
        monkeypatch.setattr(room_agent, "_own_machine", lambda request: True)
        client = TestClient(room_agent.app)
        began = time.monotonic()
        got = client.get("/hall-film/" + FILM_SHA)
        assert got.status_code == 200 and got.content == FILM_BYTES
        assert time.monotonic() - began < 2.0
        assert _do(client, "hall_films")["films"] == [{"sha": FILM_SHA, "bytes": len(FILM_BYTES)}]
    finally:
        gate.set()
        scan.join(10)


def test_the_films_actions_are_off_until_the_room_turns_them_on(store, monkeypatch):
    monkeypatch.setattr(room_agent, "ALLOW", {"emma_screen_open", "emma_screen_close"})      # the hall laptop today
    out = _do(TestClient(room_agent.app), "hall_films")
    assert out["ok"] is False and out["error"] == "not enabled here"


class _Films(http.server.BaseHTTPRequestHandler):
    """The robot's /event-clip/<sha>, Range and all: what was asked, and a body that can be cut short or held."""

    body = b""
    asked: list = []
    cut_at = None
    gate = None

    def do_GET(self):  # noqa: N802 -- http.server's name
        cls = type(self)
        cls.asked.append({"path": self.path, "range": self.headers.get("Range")})
        if cls.gate is not None:
            cls.gate.wait(10)
        start, rng = 0, self.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            if start >= len(cls.body):
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % len(cls.body))
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(cls.body) - 1, len(cls.body)))
        else:
            self.send_response(200)
        rest = cls.body[start:]
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(rest)))
        self.end_headers()
        self.wfile.write(rest if cls.cut_at is None else rest[:cls.cut_at])

    def log_message(self, *args):
        pass


@pytest.fixture
def robot_films():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Films)
    _Films.body, _Films.asked, _Films.cut_at, _Films.gate = b"", [], None, None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%d" % server.server_address[1]
    if _Films.gate is not None:
        _Films.gate.set()
    server.shutdown()
    server.server_close()


def _fetched(sha: str, timeout: float = 10.0) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        state = room_agent._HALL["fetch"].get(sha)
        if state is not None and state["state"] != "fetching":
            return state
        time.sleep(0.02)
    raise AssertionError("the fetch never ended")


def _url(base: str, sha: str, ticket: str = "T" * 32) -> str:
    return "%s/event-clip/%s?ticket=%s" % (base, sha, ticket)


def test_a_film_is_fetched_once_kept_by_its_hash_and_never_again(store, robot_films):
    body = b"F" * 300_000
    sha = hashlib.sha256(body).hexdigest()
    _Films.body = body
    client = TestClient(room_agent.app)
    out = _do(client, "hall_film_fetch", sha=sha, url=_url(robot_films, sha))
    assert out["ok"] is True and out["fetching"] is True
    assert _fetched(sha)["state"] == "done"
    assert (store / (sha + ".mp4")).read_bytes() == body and not list(store.glob(".*.part"))
    assert _do(client, "hall_films")["films"] == [{"sha": sha, "bytes": len(body)}]
    again = _do(client, "hall_film_fetch", sha=sha, url=_url(robot_films, sha))
    assert again == {"ok": True, "held": True} and len(_Films.asked) == 1      # held: never fetched again


def test_two_asks_while_it_fetches_are_one_download(store, robot_films):
    body = b"G" * 50_000
    sha = hashlib.sha256(body).hexdigest()
    _Films.body, _Films.gate = body, threading.Event()
    client = TestClient(room_agent.app)
    first = _do(client, "hall_film_fetch", sha=sha, url=_url(robot_films, sha))
    second = _do(client, "hall_film_fetch", sha=sha, url=_url(robot_films, sha, "U" * 32))
    assert first.get("started") is True and second.get("fetching") is True and "started" not in second
    going = _do(client, "hall_films")["fetching"]
    assert [f["sha"] for f in going] == [sha] and going[0]["state"] == "fetching"
    _Films.gate.set()
    assert _fetched(sha)["state"] == "done"
    assert len(_Films.asked) == 1


def test_a_fetch_cut_short_goes_on_from_where_it_stopped(store, robot_films):
    body = bytes(range(256)) * 800
    sha = hashlib.sha256(body).hexdigest()
    _Films.body, _Films.cut_at = body, 70_000
    client = TestClient(room_agent.app)
    _do(client, "hall_film_fetch", sha=sha, url=_url(robot_films, sha))
    assert _fetched(sha)["state"] == "failed"
    part = store / (".%s.part" % sha)
    assert part.stat().st_size == 70_000 and not (store / (sha + ".mp4")).exists()
    assert _do(client, "hall_films")["films"] == []                        # half a film is no film
    _Films.cut_at = None
    _do(client, "hall_film_fetch", sha=sha, url=_url(robot_films, sha, "V" * 32))
    assert _fetched(sha)["state"] == "done"
    assert _Films.asked[-1]["range"] == "bytes=70000-"
    assert (store / (sha + ".mp4")).read_bytes() == body and not part.exists()


def test_a_film_that_is_not_the_pinned_cut_is_never_kept(store, robot_films):
    _Films.body = b"the wrong cut"
    sha = hashlib.sha256(b"the right cut").hexdigest()
    _do(TestClient(room_agent.app), "hall_film_fetch", sha=sha, url=_url(robot_films, sha))
    state = _fetched(sha)
    assert state["state"] == "failed" and state["error"] == "sha mismatch"
    assert list(store.iterdir()) == []


def test_only_the_robots_address_of_that_film_is_fetched(store, robot_films):
    client = TestClient(room_agent.app)
    other = hashlib.sha256(b"other").hexdigest()
    for url in (robot_films + "/event-clip/" + other + "?ticket=" + "T" * 32,      # another film's address
                robot_films + "/mirror?ticket=" + "T" * 32,
                robot_films + "/event-clip/" + FILM_SHA,                           # no ticket
                robot_films + "/event-clip/" + FILM_SHA + "?ticket=" + "T" * 32 + "&x=1",
                "http://u:p@127.0.0.1:1/event-clip/" + FILM_SHA + "?ticket=" + "T" * 32,
                "file:///C:/event-clip/" + FILM_SHA + "?ticket=" + "T" * 32,
                robot_films + "/event-clip/" + FILM_SHA + "?ticket=" + "T" * 32 + "#x"):
        out = _do(client, "hall_film_fetch", sha=FILM_SHA, url=url)
        assert out["ok"] is False, url
    assert _do(client, "hall_film_fetch", sha="../x", url=_url(robot_films, FILM_SHA))["ok"] is False
    assert _do(client, "hall_film_fetch", sha=FILM_SHA, url=_url(robot_films, FILM_SHA), type="exe")["ok"] is False
    assert _Films.asked == [] and room_agent._HALL["fetch"] == {}


# ---- the robot's own door for that fetch -------------------------------------------------------------------------------

@pytest.fixture
def mirror_client(event, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "mirror_token", "room-secret")
    face_mirror.reset()
    mirror_server._clip_tickets.clear()
    with TestClient(mirror_server.app) as client:
        yield client
    face_mirror.reset()


def test_a_film_ticket_opens_that_film_once_and_nothing_else(mirror_client):
    sha = event_clips._sha(event_clips.CLIPS_DIR / "opening.mp4")
    ticket = mirror_server.issue_clip_ticket(sha)
    got = mirror_client.get("/event-clip/" + sha, params={"ticket": ticket})
    assert got.status_code == 200 and got.content == FILM_BYTES
    assert "set-cookie" not in got.headers                                 # the page's cookie it is not
    assert mirror_client.get("/event-clip/" + sha, params={"ticket": ticket}).status_code == 403   # once
    other = mirror_server.issue_clip_ticket("c" * 64)
    assert mirror_client.get("/event-clip/" + sha, params={"ticket": other}).status_code == 403    # another film's
    page_ticket = mirror_server.issue_ticket()
    assert mirror_client.get("/event-clip/" + sha, params={"ticket": page_ticket}).status_code == 403
    film_ticket = mirror_server.issue_clip_ticket(sha)
    assert mirror_client.get("/mirror", params={"ticket": film_ticket}).status_code == 403          # nor the page


def test_the_screen_may_keep_a_film_its_address_is_its_hash(mirror_client):
    sha = event_clips._sha(event_clips.CLIPS_DIR / "opening.mp4")
    mirror_client.get("/mirror?token=room-secret")
    got = mirror_client.get("/event-clip/" + sha)
    assert got.status_code == 200
    cache = got.headers["cache-control"]
    assert "immutable" in cache and "private" in cache and "no-store" not in cache


# ---- the robot's side --------------------------------------------------------------------------------------------------

@pytest.fixture
def laptop(event, store, tmp_path, monkeypatch):  # noqa: F811
    """The robot's room-screens table with the hall laptop, whose agent is the real one (in-process) with a store."""
    table = tmp_path / "room-screens.json"
    table.write_text(json.dumps({"screens": [{"name": SCREEN, "agent": LAPTOP, "token": KEY}]}, ensure_ascii=False),
                     encoding="utf-8")
    monkeypatch.setattr(settings, "room_screens_file", str(table))
    monkeypatch.setattr(settings, "hall_films_screen", SCREEN)
    asked: list = []
    real_client = httpx.AsyncClient

    class Agent(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(transport=httpx.ASGITransport(app=room_agent.app), timeout=kwargs.get("timeout", 5.0))

        async def post(self, url, *args, **kwargs):
            asked.append((url, (kwargs.get("json") or {}).get("action")))
            return await super().post(url, *args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", Agent)
    face_mirror.reset()
    queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    face_mirror._clients.add(queue)
    yield SimpleNamespace(store=store, asked=asked, queue=queue)
    face_mirror.reset()


def _lists(queue) -> list[list[dict]]:
    out = []
    while not queue.empty():
        item = json.loads(queue.get_nowait())
        if item["type"] == "mirror_clips":
            out.append(item["clips"])
    return out


async def _quiet():
    for key in ("task", "pull", "task"):
        task = hall_films.STATE.get(key)
        if task is not None:
            await asyncio.wait({task}, timeout=5)


def test_off_by_default_nothing_is_asked_and_the_list_is_as_before(event, monkeypatch):  # noqa: F811
    posted = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: posted.append(a) or (_ for _ in ()).throw(AssertionError))
    face_mirror.reset()
    queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    face_mirror._clients.add(queue)

    async def go():
        await event_clips.prepare()
        await _quiet()

    asyncio.run(go())
    lists = _lists(queue)
    assert lists == [[{"id": c["id"], "url": c["url"]} for c in lists[0]]] and all("local" not in c for c in lists[0])
    assert posted == [] and hall_films.STATE["asked_at"] is None
    face_mirror.reset()


def test_the_page_is_told_the_laptops_copy_of_the_films_it_holds(laptop):
    (laptop.store / "opening.mp4").write_bytes(FILM_BYTES)
    room_agent._hall_scan()

    async def go():
        await event_clips.prepare()
        await _quiet()

    asyncio.run(go())
    lists = _lists(laptop.queue)
    assert lists and lists[0][0] == {"id": "opening", "url": "/event-clip/" + FILM_SHA,
                                     "local": LAPTOP + "/hall-film/" + FILM_SHA}
    assert all("local" not in c for c in lists[0][1:])                     # (films of the file it does not hold)
    assert [a for _, a in laptop.asked] == ["hall_films"]
    assert event_clips.snapshot()["clips"][0]["local"] is True


def test_a_film_the_laptop_does_not_hold_is_the_robots_as_before(laptop):
    (laptop.store / "opening.mp4").write_bytes(b"another cut of it")
    room_agent._hall_scan()

    async def go():
        await event_clips.prepare()
        await _quiet()

    asyncio.run(go())
    assert all("local" not in c for c in _lists(laptop.queue)[0])
    assert event_clips.snapshot()["clips"][0]["local"] is False


def test_an_older_agent_or_one_without_the_actions_names_no_copy(laptop, monkeypatch):
    (laptop.store / "opening.mp4").write_bytes(FILM_BYTES)
    room_agent._hall_scan()
    hall_films.STATE["held"] = {FILM_SHA}                                  # what an earlier answer said
    monkeypatch.setattr(room_agent, "ALLOW", {"emma_screen_open", "emma_screen_close"})

    async def go():
        await event_clips.prepare()
        await _quiet()

    asyncio.run(go())
    assert hall_films.STATE["reach"] == "refused" and hall_films.STATE["held"] == set()
    assert all("local" not in c for c in _lists(laptop.queue)[-1])


def test_a_laptop_that_answers_late_is_named_when_it_does(laptop, monkeypatch):
    """The list never waits long for the laptop: it goes out, and again with the laptop's copy when that answer lands."""
    (laptop.store / "opening.mp4").write_bytes(FILM_BYTES)
    room_agent._hall_scan()
    monkeypatch.setattr(hall_films, "FIRST_WAIT_S", 0.0)
    slow = hall_films._ask

    async def late(action, args=None):
        await asyncio.sleep(0.3)
        return await slow(action, args)

    monkeypatch.setattr(hall_films, "_ask", late)

    async def go():
        await event_clips.prepare()
        await _quiet()

    asyncio.run(go())
    lists = _lists(laptop.queue)
    assert len(lists) == 2 and "local" not in lists[0][0] and lists[1][0]["local"] == LAPTOP + "/hall-film/" + FILM_SHA
    # and a screen that joins later is told the laptop's copy too
    joined = [json.loads(m) for m in face_mirror.snapshot()]
    assert next(m for m in joined if m["type"] == "mirror_clips")["clips"][0]["local"].endswith(FILM_SHA)


def test_with_pull_on_the_laptop_fetches_a_missing_film_from_the_robot_once(laptop, monkeypatch):
    """HALL_FILMS_PULL: the laptop's one fetch, through the robot's own door (a one-time ticket for that film)."""
    import uvicorn

    monkeypatch.setattr(settings, "hall_films_pull", True)
    monkeypatch.setattr(settings, "mirror_token", "room-secret")
    monkeypatch.setattr(settings, "mirror_host", "127.0.0.1")
    monkeypatch.setattr(hall_films, "PULL_POLL_S", 0.05)
    with __import__("socket").socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(settings, "mirror_port", port)
    mirror_server._clip_tickets.clear()
    server = uvicorn.Server(uvicorn.Config(mirror_server.app, host="127.0.0.1", port=port, lifespan="off",
                                           log_level="warning", access_log=False))
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=lambda: loop.run_until_complete(server.serve()), daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    try:
        async def go():
            await event_clips.prepare()
            await _quiet()
            await event_clips.prepare()                                    # card 2, a reload: held -- not again
            await _quiet()

        asyncio.run(go())
    finally:
        server.should_exit = True
        thread.join(10)
    assert (laptop.store / (FILM_SHA + ".mp4")).read_bytes() == FILM_BYTES
    actions = [a for _, a in laptop.asked]
    assert actions.count("hall_film_fetch") == 1, actions
    lists = _lists(laptop.queue)
    assert "local" not in lists[0][0] and lists[-1][0]["local"] == LAPTOP + "/hall-film/" + FILM_SHA
    # while the laptop fetched it the page was told to wait, not to download the same bytes too
    assert any(c[0].get("hold") is True and "local" not in c[0] for c in lists[1:-1]), lists
    assert mirror_server._clip_tickets == {}                               # its ticket spent on the one fetch


def test_without_pull_nothing_is_fetched_by_the_laptop(laptop):
    async def go():
        await event_clips.prepare()
        await _quiet()

    asyncio.run(go())
    assert [a for _, a in laptop.asked] == ["hall_films"]


def test_the_screens_are_told_only_a_laptops_film_address():
    face_mirror.reset()
    face_mirror.clip_prepare([
        {"id": "a", "url": "/event-clip/" + FILM_SHA, "local": LAPTOP + "/hall-film/" + FILM_SHA},
        {"id": "b", "url": "/event-clip/" + FILM_SHA, "local": "javascript:alert(1)"},
        {"id": "c", "url": "/event-clip/" + FILM_SHA, "local": LAPTOP + "/hall-film/../../.env"},
        {"id": "d", "url": "/event-clip/" + FILM_SHA, "local": "http://u:p@x/hall-film/" + FILM_SHA},
        {"id": "e", "url": "/event-clip/" + FILM_SHA, "sha": FILM_SHA}])
    sent = face_mirror.clip_list()
    assert sent[0]["local"] == LAPTOP + "/hall-film/" + FILM_SHA
    assert all(set(c) == {"id", "url"} for c in sent[1:])
    face_mirror.reset()


# ---- the pull is not a show-time path (review 27 Nov) ------------------------------------------------------------------

A, B = "a" * 64, "b" * 64


class _FakeLaptop:
    """The laptop's two answers, driven by the test: what it holds, what it fetches."""

    def __init__(self):
        self.held, self.fetching, self.asked = set(), {}, []

    async def __call__(self, action, args=None):
        self.asked.append((action, (args or {}).get("sha")))
        if action == "hall_films":
            return {"ok": True, "films": [{"sha": s, "bytes": 1} for s in sorted(self.held)],
                    "fetching": [{"sha": s, **f} for s, f in self.fetching.items()]}
        sha = args["sha"]
        if sha in self.held:
            return {"ok": True, "held": True}
        self.fetching[sha] = {"state": "fetching", "have": 0, "total": 100, "error": None}
        return {"ok": True, "fetching": True, "started": True}

    def fetches(self):
        return [s for a, s in self.asked if a == "hall_film_fetch"]


@pytest.fixture
def puller(tmp_path, monkeypatch):
    table = tmp_path / "room-screens.json"
    table.write_text(json.dumps({"screens": [{"name": SCREEN, "agent": LAPTOP, "token": KEY}]}, ensure_ascii=False),
                     encoding="utf-8")
    monkeypatch.setattr(settings, "room_screens_file", str(table))
    monkeypatch.setattr(settings, "hall_films_screen", SCREEN)
    monkeypatch.setattr(settings, "hall_films_pull", True)
    monkeypatch.setattr(settings, "mirror_port", 8002)
    monkeypatch.setattr(settings, "mirror_token", "room-secret")
    monkeypatch.setattr(hall_films, "PULL_POLL_S", 0.02)
    from app import room_screens

    monkeypatch.setattr(room_screens, "_robot_ip_toward", lambda host: "192.168.79.7")
    monkeypatch.setattr(event_clips, "path_for", lambda sha: (Path("film.mp4"), "video/mp4"))
    fake = _FakeLaptop()
    monkeypatch.setattr(hall_films, "_ask", fake)
    said = []

    async def resend():
        said.append(dict(hall_films.STATE["fetching"]))
    monkeypatch.setattr(event_clips, "resend", resend)
    busy = {"on": False}
    monkeypatch.setattr(hall_films, "_show_busy", lambda: busy["on"])
    hall_films.STATE.update(asked_at=time.monotonic(), reach="ok")         # the laptop asked a moment ago
    yield SimpleNamespace(laptop=fake, said=said, busy=busy)
    mirror_server._clip_tickets.clear()


async def _until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return cond()


def test_films_are_pulled_one_at_a_time(puller):
    async def go():
        hall_films.follow([{"sha": A}, {"sha": B}])
        assert await _until(lambda: puller.laptop.fetches() == [A])
        await asyncio.sleep(0.1)
        assert puller.laptop.fetches() == [A]                              # B waits for A
        puller.laptop.fetching.pop(A)
        puller.laptop.held.add(A)
        assert await _until(lambda: puller.laptop.fetches() == [A, B])
        puller.laptop.fetching.pop(B)
        puller.laptop.held.add(B)
        await asyncio.wait({hall_films.STATE["pull"]}, timeout=5)

    asyncio.run(go())
    assert hall_films.STATE["held"] == {A, B}


def test_no_pull_starts_while_the_show_is_on(puller):
    puller.busy["on"] = True

    async def go():
        hall_films.follow([{"sha": A}])
        await asyncio.sleep(0.2)
        assert puller.laptop.fetches() == []                               # card 2 / a step / the ceremony's call
        puller.busy["on"] = False
        assert await _until(lambda: puller.laptop.fetches() == [A])
        hall_films.STATE["pull"].cancel()

    asyncio.run(go())


def test_the_show_is_on_for_the_ceremonys_call_card_2_a_step_and_a_film(monkeypatch):
    from app import ceremony_follow, event_order

    real = hall_films._show_busy
    assert real() is False
    monkeypatch.setattr(face_mirror, "show_mode", lambda: True)
    assert real() is True
    monkeypatch.setattr(face_mirror, "show_mode", lambda: False)
    monkeypatch.setattr(ceremony_follow, "active", lambda: True)
    assert real() is True
    monkeypatch.setattr(ceremony_follow, "active", lambda: False)
    monkeypatch.setitem(event_order.STATE, "marks", {"0:1": {"state": "running"}})
    assert real() is True
    monkeypatch.setitem(event_order.STATE, "marks", {"0:1": {"state": "done"}})
    monkeypatch.setattr(event_clips, "active", lambda: True)
    assert real() is True


def test_a_film_copied_in_by_hand_is_told_to_the_page_at_once(puller):
    """`hall_film_fetch` answering "held" (copied in since the last ask): the list goes out again now."""
    puller.laptop.held.add(A)

    async def go():
        hall_films.follow([{"sha": A}])
        await asyncio.wait({hall_films.STATE["pull"]}, timeout=5)

    asyncio.run(go())
    assert hall_films.STATE["held"] == {A} and puller.said, puller.said
    assert hall_films.local_url(A) == LAPTOP + "/hall-film/" + A


def test_a_broken_pull_is_asked_once_more_later_and_never_during_the_show(puller, monkeypatch):
    monkeypatch.setattr(hall_films, "RETRY_AFTER_S", 0.1)

    async def go():
        hall_films.follow([{"sha": A}])
        assert await _until(lambda: puller.laptop.fetches() == [A])
        puller.busy["on"] = True                                           # card 2 starts meanwhile
        puller.laptop.fetching[A]["state"] = "failed"
        await asyncio.sleep(0.4)
        assert puller.laptop.fetches() == [A]                              # not again during the show
        puller.busy["on"] = False
        assert await _until(lambda: puller.laptop.fetches() == [A, A])
        puller.laptop.fetching[A]["state"] = "failed"
        await asyncio.wait({hall_films.STATE["pull"]}, timeout=5)
        await asyncio.sleep(0.3)

    asyncio.run(go())
    assert puller.laptop.fetches() == [A, A]                               # once more, not for ever


def test_while_the_laptop_fetches_the_page_waits_and_a_stall_lets_it_go(puller, monkeypatch):
    monkeypatch.setattr(hall_films, "STALL_S", 0.3)

    async def go():
        hall_films.follow([{"sha": A}])
        assert await _until(lambda: puller.laptop.fetches() == [A])
        assert await _until(lambda: hall_films.waiting(A))
        n = len(puller.said)
        assert n >= 1                                                      # told to wait
        puller.laptop.fetching[A]["have"] = 10                             # it comes...
        await asyncio.sleep(0.2)
        assert hall_films.waiting(A)
        await asyncio.wait({hall_films.STATE["pull"]}, timeout=5)          # ...then no byte more

    asyncio.run(go())
    assert not hall_films.waiting(A) and A in hall_films.STATE["gave_up"]
    assert len(puller.said) >= 2                                           # the page let go to the robot's copy


def test_the_list_says_hold_while_the_laptop_fetches(laptop):
    hall_films.STATE.update(asked_at=time.monotonic(), reach="ok",
                            fetching={FILM_SHA: {"state": "fetching", "have": 5, "total": 17, "error": None}},
                            progress={FILM_SHA: [5, time.monotonic()]})

    async def go():
        await event_clips.prepare()

    asyncio.run(go())
    row = _lists(laptop.queue)[0][0]
    assert row["hold"] is True and "local" not in row
    face_mirror.clip_prepare([{"id": "x", "url": ROBOT, "hold": "yes"}])     # only a true `hold`
    assert face_mirror.clip_list() == [{"id": "x", "url": ROBOT}]


# ---- the room package --------------------------------------------------------------------------------------------------

def test_the_room_package_carries_the_film_and_its_hash(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_room_package", ROOT / "scripts" / "make_room_package.py")
    pkg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pkg)
    film = tmp_path / "tech_presentation.mp4"
    film.write_bytes(FILM_BYTES)
    built = pkg.build("จอล็อบบี้", tmp_path / "out", "0.0.0.0", 8777, "emma_screen_open,emma_screen_close,hall_films",
                      "", "tok", bundle_python=False, hall_films=[film])
    out = tmp_path / "out"
    assert (out / "data" / "hall-films" / "tech_presentation.mp4").read_bytes() == FILM_BYTES
    env = (out / ".env").read_text(encoding="utf-8")
    assert "ROOM_AGENT_HALL_FILMS=data/hall-films" in env and FILM_SHA in env
    assert built["hall_films"] == [{"sha256": FILM_SHA, "name": "tech_presentation.mp4"}]
    with pytest.raises(SystemExit):
        pkg.build("x", tmp_path / "out2", "0.0.0.0", 8777, "", "", "tok", bundle_python=False,
                  hall_films=[tmp_path / "nope.mp4"])


def test_the_laptops_films_never_reach_the_repo():
    for written in ("data/hall-films/tech_presentation.mp4", "data/hall-films/." + "a" * 64 + ".part"):
        result = subprocess.run(["git", "check-ignore", "-q", written], cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8")
        assert result.returncode == 0, written


# ---- the page, for real ------------------------------------------------------------------------------------------------

LOCAL = LAPTOP + "/hall-film/" + FILM_SHA
ROBOT = "/event-clip/" + FILM_SHA


def _page(browser, url, *, local: str):  # noqa: F811
    """The real /mirror page; the laptop's address answers `local` ('film' / 'refused' / 'gone' after the first ask), the
    robot's address the film. -> (page, what was asked, what the page told the robot)."""
    if not FILM.is_file():
        pytest.skip("the ceremony's logo clip is not on this machine -- NOT checked here: that the hall page plays the "
                    "laptop's own copy of a film and falls back to the robot's")
    body = FILM.read_bytes()
    page = browser.new_page(viewport={"width": 640, "height": 360})
    asked = {"robot": 0, "local": 0, "robot_fetch": 0}
    said: list = []
    mode = {"local": local, "robot": "film", "held": [], "held_local": [], "dropped": []}

    def robot(route):
        asked["robot"] += 1
        if route.request.resource_type == "fetch":
            asked["robot_fetch"] += 1                  # a whole download (not the <video>'s own stream)
        if mode["robot"] == "hold":
            mode["held"].append(route)                 # a slow Wi-Fi: no answer yet
            return
        route.fulfill(body=body, content_type="video/mp4", headers={"Accept-Ranges": "bytes"})

    def laptop(route):
        asked["local"] += 1
        if mode["local"] == "hold":
            mode["held_local"].append(route)           # the agent busy: no answer yet
            return
        if mode["local"] == "film":
            route.fulfill(body=body, content_type="video/mp4", headers={"Accept-Ranges": "bytes"})
        elif mode["local"] == "refused":
            route.fulfill(status=403, body=b"{}", content_type="application/json")
        else:
            route.abort()

    def state(route):
        said.append(json.loads(route.request.post_data or "{}").get("state"))
        route.fulfill(status=204, body=b"")

    page.route("**/event-clip/**", robot)
    page.route(LAPTOP + "/**", laptop)
    # a download the page let go (its AbortController): what was not carried over the Wi-Fi
    page.on("requestfailed", lambda request: mode["dropped"].append(request.url))
    page.route("**/event-clip-state", state)
    page.goto(url)
    return page, asked, said, mode


def _wait(page, cond, timeout=15.0):
    """(The page's routes are answered only while this thread is inside a Playwright call: never time.sleep here.)"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        page.wait_for_timeout(50)
    return cond()


def _connected(page):
    assert _wait(page, face_mirror.watching, 20), "the page never connected"


@CHROMIUM
def test_the_hall_page_plays_the_laptops_copy_and_fetches_nothing_from_the_robot(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, _ = _page(browser, url, local="film")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src") == LOCAL
        assert asked["robot"] == 0 and asked["local"] >= 1 and "error" not in said
    finally:
        page.close()


@CHROMIUM
def test_a_page_the_laptop_refuses_fetches_the_robots_copy_as_before(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, _ = _page(browser, url, local="refused")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        assert asked["robot"] == 1 and asked["local"] >= 1
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src").startswith("blob:")
    finally:
        page.close()


@CHROMIUM
def test_a_laptop_copy_that_breaks_at_the_cue_plays_the_robots_instead(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="film")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        mode["local"] = "gone"                                             # the agent stopped since
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src").endswith(ROBOT)
        assert "error" not in said and asked["robot"] >= 1
    finally:
        page.close()


@CHROMIUM
def test_a_laptop_copy_that_never_answers_at_the_cue_plays_the_robots_after_the_stall(hall, browser):  # noqa: F811
    """Review 27 Nov evening: the laptop's agent that holds the film's request open gives the page no error to fall back
    on -- the hall stayed black. No first frame in MIRROR_CLIP_STALL_MS = the robot's copy, as for an error."""
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="film")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        mode["local"] = "hold"                                             # the agent takes the request, answers nothing
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said, 15), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src").endswith(ROBOT)
        assert "error" not in said and asked["robot"] >= 1 and mode["held_local"]
    finally:
        for route in mode["held_local"]:
            try:
                route.abort()
            except Exception:                                              # noqa: BLE001 -- the page let it go
                pass
        page.close()


@CHROMIUM
def test_the_laptops_copy_named_later_stops_the_robots_download(hall, browser):  # noqa: F811
    """The robot's first list after a restart goes out before the laptop answered (app/hall_films.py FIRST_WAIT_S): the
    page starts the robot's download, then the list again names the laptop's copy -- that is played, the download let go."""
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="film")
    mode["robot"] = "hold"
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])        # the laptop not asked yet
        assert _wait(page, lambda: asked["robot"] == 1)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        assert _wait(page, lambda: any(u.endswith(ROBOT) for u in mode["dropped"])), mode["dropped"]
        for route in mode["held"]:                                         # the Wi-Fi answers at last: too late
            try:
                route.fulfill(body=b"late", content_type="video/mp4")
            except Exception:                                              # noqa: BLE001 -- the page let it go
                pass
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src") == LOCAL
        assert asked["robot"] == 1 and "fetch_failed" not in said and "error" not in said
    finally:
        page.close()


def test_the_pages_names_for_the_laptops_copy_are_each_its_own():
    """One name, one thing, in this page: a second `var` of a name silently replaces the first. (The first try named the
    wait for the laptop's fetch MIRROR_CLIP_HOLD_MS -- the film's in-frame hold of 700 ms further down: the page then
    waited 0.7 s, not 15 minutes, and downloaded the film the laptop was fetching.)"""
    import re

    page = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    for name in ("MIRROR_CLIP_WAIT_MS", "MIRROR_CLIP_RECHECK_MS", "MIRROR_CLIP_LOCAL_MS", "MIRROR_CLIP_HOLD_MS"):
        assert len(re.findall(r"\b%s\s*=(?!=)" % name, page)) == 1, name
    for name in ("mirrorClipFetch", "mirrorClipNext", "mirrorClipDrop", "mirrorClipGet", "mirrorClipFailed",
                 "mirrorClipLocalLater", "mirrorClipLocal"):
        assert page.count("function %s(" % name) == 1, name


@pytest.fixture
def quick_recheck(monkeypatch, tmp_path):
    """The page with its re-checks of the laptop's copy after 0.3 s (not 30 s) -- a copy served in place of the file
    (whatever page the listener serves now: an in-memory mutation of it stays in)."""
    text = Path(mirror_server.PAGE).read_text(encoding="utf-8")
    old = "    var MIRROR_CLIP_RECHECK_MS = [30000, 60000, 120000, 300000];"
    assert text.count(old) == 1
    copy = tmp_path / "voice-preview.html"
    copy.write_text(text.replace(old, "    var MIRROR_CLIP_RECHECK_MS = [300, 300, 300, 300];"), encoding="utf-8")
    monkeypatch.setattr(mirror_server, "PAGE", copy)


@CHROMIUM
def test_while_the_laptop_fetches_it_the_page_waits_then_plays_its_copy(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, _ = _page(browser, url, local="film")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "hold": True}])
        page.wait_for_timeout(1000)
        assert asked["robot"] == 0 and asked["local"] == 0 and said == []   # nothing downloaded twice
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        assert asked["robot"] == 0
    finally:
        page.close()


@CHROMIUM
def test_a_fetch_by_the_laptop_that_ended_without_its_copy_is_the_robots(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, _ = _page(browser, url, local="film")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "hold": True}])
        page.wait_for_timeout(500)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])   # failed / stalled
        assert _wait(page, lambda: "ready" in said), said
        assert asked["robot"] == 1 and asked["local"] == 0
    finally:
        page.close()


@CHROMIUM
def test_a_good_laptop_copy_wins_over_a_robot_download_that_failed_meanwhile(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="hold")
    mode["robot"] = "hold"
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])
        assert _wait(page, lambda: asked["robot"] == 1)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: len(mode["held_local"]) == 1)            # the check of the laptop's copy pending
        mode["held"].pop().abort()                                         # the robot's download fails meanwhile
        page.wait_for_timeout(300)
        mode["held_local"].pop().fulfill(body=FILM.read_bytes(), content_type="video/mp4",
                                         headers={"Accept-Ranges": "bytes"})
        assert _wait(page, lambda: "ready" in said), said
        assert "fetch_failed" not in said
        mode["local"] = "film"
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src") == LOCAL
    finally:
        page.close()


@CHROMIUM
def test_the_laptops_copy_is_tried_again_later_after_a_failed_check(hall, browser, quick_recheck):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="refused")
    mode["robot"] = "hold"                                                 # a slow Wi-Fi for the robot's copy
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: asked["robot"] == 1)                    # refused: the robot's, as before
        mode["local"] = "film"                                             # the agent is back
        assert _wait(page, lambda: "ready" in said), said
        assert asked["local"] >= 2
        assert _wait(page, lambda: any(u.endswith(ROBOT) for u in mode["dropped"])), mode["dropped"]
    finally:
        page.close()


@CHROMIUM
def test_after_a_laptop_copy_broke_mid_film_the_next_cue_has_it_again(hall, browser, quick_recheck):  # noqa: F811
    """The film goes on from the robot; the laptop's copy is asked again while it is away -- and that is all: no whole
    download of the film that is streaming at that very moment (27 Nov: a re-check that came back refused started one,
    and that download then won over the laptop's copy for every later cue -- this test failed 2 runs in 4)."""
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="film")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT, "local": LOCAL}])
        assert _wait(page, lambda: "ready" in said), said
        mode["local"] = "gone"
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src").endswith(ROBOT)
        away = asked["local"]
        assert _wait(page, lambda: asked["local"] >= away + 2)             # asked again (twice) while it is away
        assert asked["robot_fetch"] == 0                                   # ...and the film not downloaded meanwhile
        on_loop(face_mirror.clip_stop)
        said.clear()
        mode["local"] = "film"                                             # the agent is back
        assert _wait(page, lambda: "ready" in said), said                  # (its answer in: not a fixed wait)
        said.clear()
        on_loop(face_mirror.clip_play, {"seq": 2, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').src") == LOCAL
        assert asked["robot_fetch"] == 0
    finally:
        page.close()
