"""The hall screen's film path after the review of 27 Nov 2026 (twelve findings, each checked against the files first).

Server (app/event_clips.py, app/face_mirror.py, app/hall_films.py, app/room_agent.py):
  1. a film that ended is no longer told to a hall page that joins (it played the whole film again, sound and all);
  2. staff's stop reaches a film this server holds no cue of (a restart mid-film), and cue numbers start from the clock;
  4. one screen's "error" is not the hall's -- only every hall screen's;
  5. a full screen queue never drops a message: voice makes room, a queue of messages alone closes that screen;
  6. the laptop's agent says `scanning` until it has hashed its store once, and the robot keeps what it knew meanwhile;
  7. the ceremony's film waits for a hall page that is only reloading; a screen the robot opened is not reopened then;
  9. the robot's own chest frame is no hall screen for the globe's sound or the live subtitle;
 12. the room agent's token is compared in constant time.
Page (client/voice-preview.html's mirror film code, client/assets/catwalk-music.js), in a real headless Chromium:
  1. a cue played to its end here is not played again (a replay, a reload of the tab);
  3. "playing" / "ended" are said again until the robot took them, a few times at most, only while still so;
  8. the chest frame (?film=1) plays the film without its sound;
 10. a film's copy in memory is let go when a newer list replaces it (after it stops, if it is playing);
 11. a walk's music file that will not load is asked again later each time, and not for ever.

Each test was seen RED with its fix undone in memory (a scratch pytest plugin that loads the module from a reverted copy of
its source, or serves a reverted copy of the page -- never the files edited).
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import event_clips, event_host, face_mirror, hall_films, mirror_server, room_agent, room_screens
from app.config import settings
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name
from tests.test_ceremony_reveal import browser  # noqa: F401 -- fixture, used by name
from tests.test_clip_in_frame import CHROMIUM, hall  # noqa: F401 -- fixtures, used by name
from tests.test_event_ceremony import _sent, _settle, event, said, screen  # noqa: F401 -- fixtures, used by name
from tests.test_hall_films import (FILM_BYTES, FILM_SHA, KEY, ROBOT, _connected, _page, _wait, laptop,  # noqa: F401
                                   store)

ROOT = Path(__file__).resolve().parents[1]
#: the walk's music engine (fix 11) -- a module name, so a check can serve another copy of it
CATWALK_ENGINE = ROOT / "client" / "assets" / "catwalk-music.js"


def _cue(queue) -> dict:
    return [m for m in _sent(queue) if m["type"] == "mirror_clip_play"][-1]


def _second_screen() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=50)
    face_mirror._clients.add(q)
    return q


class _WS:
    """A screen's socket for face_mirror.serve: what was sent, a send that can be held, a close's code."""

    def __init__(self):
        self.sent: list = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.gone = asyncio.Event()
        self.closed = None
        self.query_params: dict = {}

    async def send_text(self, text):
        await self.gate.wait()
        self.sent.append(text)

    async def send_bytes(self, data):
        await self.gate.wait()
        self.sent.append(data)

    async def receive(self):
        await self.gone.wait()
        return {"type": "websocket.disconnect"}

    async def close(self, code=1000):
        self.closed = code


# ---- 1. an ended film is not replayed ------------------------------------------------------------------------------------

def test_an_ended_film_is_not_told_to_a_screen_that_joins_and_its_end_sends_nothing(event, said, screen):
    async def go():
        assert (await event_host.play_clip("opening", by="staff"))["ok"]
        assert await _settle(event_clips.quiet)
        cue = _cue(screen)
        assert [json.loads(m)["type"] for m in face_mirror.snapshot()][-1] == "mirror_clip_play"   # (joining mid-film: told)
        event_clips.report(cue["seq"], "opening", "playing", 180.0)
        event_clips.report(cue["seq"], "opening", "ended")
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.ENDED)
        assert "mirror_clip_play" not in [json.loads(m)["type"] for m in face_mirror.snapshot()]
        assert "mirror_clip_stop" not in [m["type"] for m in _sent(screen)]          # the page let it go itself

    asyncio.run(go())


def test_the_end_of_one_cue_leaves_a_later_cue_held():
    face_mirror.reset()
    face_mirror.clip_play({"seq": 5, "id": "opening", "url": "/event-clip/abc"})
    face_mirror.clip_done(4)
    assert [json.loads(m)["type"] for m in face_mirror.snapshot()][-1] == "mirror_clip_play"
    face_mirror.clip_done(5)
    assert "mirror_clip_play" not in [json.loads(m)["type"] for m in face_mirror.snapshot()]
    face_mirror.reset()


# ---- 2. a stop with no cue held; the cue numbers of a new life ----------------------------------------------------------

def test_staffs_stop_reaches_a_film_this_server_holds_no_cue_of(event, said, screen):
    event_clips.reset()                                    # the robot's server restarted mid-film: the hall page rolls on
    assert asyncio.run(event_clips.stop("staff")) is False  # (still "nothing was running here")
    assert [m["type"] for m in _sent(screen)] == ["mirror_clip_stop"]


def test_a_cue_after_a_restart_never_has_the_number_of_the_film_still_rolling(event, said, screen, monkeypatch):
    async def one_cue() -> int:
        await event_host.play_clip("opening")
        assert await _settle(event_clips.quiet)
        seq = _cue(screen)["seq"]
        await event_clips.stop()
        return seq

    before = asyncio.run(one_cue())
    clock = time.time()
    monkeypatch.setattr(event_clips.time, "time", lambda: clock + 40.0)   # the robot back 40 s later
    event_clips.reset()
    assert asyncio.run(one_cue()) != before


# ---- 3. the robot takes the same word twice as once -------------------------------------------------------------------------

def test_a_report_said_again_is_the_report_once(event, said, screen):
    async def go():
        await event_host.play_clip("opening")
        assert await _settle(event_clips.quiet)
        seq = _cue(screen)["seq"]
        assert event_clips.report(seq, "opening", "playing", 60.0)
        assert event_clips.report(seq, "opening", "playing", 60.0)
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.PLAYING)
        assert event_clips.report(seq, "opening", "ended")
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.ENDED)
        assert event_clips.report(seq, "opening", "ended") is False                  # over: nothing more to do
        assert event_clips.STATE["phase"] == event_clips.ENDED

    asyncio.run(go())


# ---- 4. one screen's error is not the hall's ----------------------------------------------------------------------------

def test_another_pages_error_leaves_the_halls_film_playing(event, said, screen, monkeypatch):
    rows: list = []
    monkeypatch.setattr(event_clips.turnlog, "record", lambda kind, **f: rows.append({"event": kind, **f}))
    second = _second_screen()                              # a phone / a second PC on /mirror

    async def go():
        await event_host.play_clip("opening", by="staff")
        assert await _settle(event_clips.quiet)
        cue = _cue(screen)
        _sent(second)
        assert event_clips.report(cue["seq"], "opening", "playing", 180.0)          # the hall laptop
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.PLAYING)
        assert event_clips.report(cue["seq"], "opening", "error") is False          # the phone: autoplay refused
        await asyncio.sleep(0.1)
        assert event_clips.STATE["phase"] == event_clips.PLAYING and event_clips.quiet()
        assert "mirror_clip_stop" not in [m["type"] for m in _sent(screen) + _sent(second)]
        assert any(r["event"] == "event_clip" and r.get("phase") == "screen_error" for r in rows)
        # every hall screen said so: it failed, her voice back, the film down
        assert event_clips.report(cue["seq"], "opening", "error")
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.FAILED)
        assert "mirror_clip_stop" in [m["type"] for m in _sent(screen)]

    asyncio.run(go())


def test_one_pages_error_before_any_played_waits_for_the_others(event, said, screen):
    _second_screen()

    async def go():
        await event_host.play_clip("opening")
        assert await _settle(event_clips.quiet)
        cue = _cue(screen)
        event_clips.report(cue["seq"], "opening", "error")
        await asyncio.sleep(0.1)
        assert event_clips.STATE["phase"] == event_clips.ASKED
        event_clips.report(cue["seq"], "opening", "playing", 180.0)
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.PLAYING)
        await event_clips.stop()

    asyncio.run(go())


# ---- 5. a full queue never drops a message --------------------------------------------------------------------------------

def test_a_screen_behind_on_her_voice_still_gets_the_films_stop():
    face_mirror.reset()
    q: asyncio.Queue = asyncio.Queue(maxsize=face_mirror.QUEUE_MAX)
    face_mirror._clients.add(q)
    for _ in range(face_mirror.QUEUE_MAX):
        face_mirror.publish_audio(b"\x01\x00" * 480)         # her voice while the screen's Wi-Fi stalls
    face_mirror.clip_stop()
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    face_mirror.reset()
    assert items[-1] == json.dumps({"type": "mirror_clip_stop"})
    assert len(items) == face_mirror.QUEUE_MAX               # (one chunk of her voice made room for it)


def test_a_recorded_lines_voice_makes_room_whole_not_half():
    face_mirror.reset()
    q: asyncio.Queue = asyncio.Queue(maxsize=4)
    face_mirror._clients.add(q)
    q.put_nowait(face_mirror._VoiceText('{"type": "mirror_voice"}'))
    q.put_nowait(face_mirror._VoiceBytes(b"\x00\x01"))
    q.put_nowait(face_mirror._VoiceBytes(b"\x00\x02"))
    q.put_nowait('{"type": "turn_complete"}')
    face_mirror.clip_stop()
    items = [q.get_nowait() for _ in range(q.qsize())]
    face_mirror.reset()
    assert items == ['{"type": "turn_complete"}', json.dumps({"type": "mirror_clip_stop"})]


def test_a_screen_whose_queue_is_messages_alone_is_closed_to_reconnect_afresh():
    async def go():
        face_mirror.reset()
        ws = _WS()
        task = asyncio.create_task(face_mirror.serve(ws))
        assert await _settle(lambda: face_mirror._clients and ws.sent)
        queue = next(iter(face_mirror._clients))
        ws.gate.clear()                                      # its Wi-Fi stalls: nothing more gets out
        face_mirror.publish_json({"type": "turn_complete"})
        await asyncio.sleep(0.05)                            # (the server took that one and waits on the send)
        for _ in range(face_mirror.QUEUE_MAX):
            face_mirror.publish_json({"type": "turn_complete"})
        face_mirror.clip_stop()
        assert queue in face_mirror._lagging
        ws.gate.set()
        await asyncio.wait_for(task, 5)
        assert ws.closed == 1013 and queue not in face_mirror._clients and not face_mirror._lagging
        face_mirror.reset()

    asyncio.run(go())


# ---- 6. the laptop still hashing its store --------------------------------------------------------------------------------

def test_the_agent_says_it_is_still_looking_until_it_hashed_its_store_once(store, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_FILM_STABLE_S", 0.3)
    (store / "tech_presentation.mp4").write_bytes(FILM_BYTES)
    room_agent._hall_scan()                                  # the boot's first look: noted, hashed a few seconds later
    assert room_agent.hall_films() == {"ok": True, "films": [], "fetching": [], "scanning": True}
    time.sleep(0.35)
    room_agent._hall_scan()
    assert room_agent.hall_films() == {"ok": True, "films": [{"sha": FILM_SHA, "bytes": len(FILM_BYTES)}], "fetching": []}
    (store / "late.mp4").write_bytes(b"copied in later")     # (once looked at whole, a new copy does not undo that)
    room_agent._hall_scan()
    assert "scanning" not in room_agent.hall_films()


def test_an_empty_store_or_none_is_a_whole_answer_at_once(store, monkeypatch):
    room_agent._hall_scan()
    assert "scanning" not in room_agent.hall_films()
    room_agent._HALL["scanned"] = False
    monkeypatch.setattr(room_agent, "HALL_FILMS", str(store / "not-there"))
    room_agent._hall_scan()
    assert "scanning" not in room_agent.hall_films()


def test_the_robot_keeps_the_laptops_copies_while_its_agent_is_still_looking(laptop, monkeypatch):
    monkeypatch.setattr(room_agent, "HALL_FILM_STABLE_S", 0.3)
    (laptop.store / "opening.mp4").write_bytes(FILM_BYTES)
    room_agent._hall_scan()                                  # the laptop just rebooted: its agent's first look
    hall_films.STATE["held"] = {FILM_SHA}                    # what it said before
    asyncio.run(hall_films.refresh())
    assert hall_films.STATE["held"] == {FILM_SHA}
    assert hall_films.local_url(FILM_SHA)
    # its whole answer is taken as it is -- a film gone from it is forgotten (as before)
    time.sleep(0.35)
    room_agent._hall_scan()
    (laptop.store / "opening.mp4").unlink()
    room_agent._hall_scan()
    asyncio.run(hall_films.refresh())
    assert hall_films.STATE["held"] == set()


# ---- 7. a hall page coming back ---------------------------------------------------------------------------------------------

def test_the_ceremonys_film_waits_for_a_hall_page_that_is_reloading(event, said, monkeypatch):
    face_mirror.reset()
    monkeypatch.setattr(event_clips, "HALL_BACK_WAIT_S", 2.0)
    face_mirror._state["hall_left_at"] = time.monotonic() - 3.0    # the hall page's socket closed 3 s ago

    async def go():
        assert (await event_clips.play("opening", open_screen=False))["ok"]
        await asyncio.sleep(0.3)
        back = _second_screen()                              # ...and it is back
        assert await _settle(event_clips.quiet)
        assert "mirror_clip_play" in [m["type"] for m in _sent(back)]
        await event_clips.stop()

    asyncio.run(go())
    face_mirror.reset()


def test_a_hall_page_that_does_not_come_back_is_said_to_staff(event, said, monkeypatch):
    face_mirror.reset()
    monkeypatch.setattr(event_clips, "HALL_BACK_WAIT_S", 0.3)
    face_mirror._state["hall_left_at"] = time.monotonic() - 3.0

    async def go():
        assert (await event_clips.play("opening", open_screen=False))["ok"]
        assert await _settle(lambda: event_clips.STATE["phase"] == event_clips.FAILED)
        assert event_clips.STATE["error"] == "no_hall_page" and not event_clips.quiet()

    asyncio.run(go())
    face_mirror._state["hall_left_at"] = time.monotonic() - event_clips.HALL_BACK_S - 1    # long gone: refused at once
    assert asyncio.run(event_clips.play("opening", open_screen=False))["error"] == "no_hall_page"
    face_mirror.reset()


def test_a_hall_screens_socket_closing_is_remembered_the_chest_frames_is_not():
    async def go(film: bool):
        face_mirror.reset()
        ws = _WS()
        task = asyncio.create_task(face_mirror.serve(ws, film=film))
        assert await _settle(lambda: face_mirror._clients)
        ws.gone.set()
        await asyncio.wait_for(task, 5)
        return face_mirror.hall_seen(30.0)

    assert asyncio.run(go(film=False)) is True
    assert asyncio.run(go(film=True)) is False
    face_mirror.reset()


def test_a_screen_the_robot_opened_is_not_reopened_while_its_page_comes_back(event, said, monkeypatch):
    face_mirror.reset()
    monkeypatch.setattr(room_screens, "offered", lambda: True)
    monkeypatch.setattr(room_screens, "state", lambda: {"open": True, "screen": "lobby"})
    opened = []

    async def fake_open(name=None, *, by="asked"):
        opened.append(by)
        face_mirror._clients.add(asyncio.Queue(maxsize=50))
        return {"ok": True, "screen": "lobby"}

    monkeypatch.setattr(room_screens, "open_screen", fake_open)

    async def go():
        assert (await event_clips.play("opening"))["ok"]
        await asyncio.sleep(0.3)
        _second_screen()                                     # its page back from a blink
        assert await _settle(event_clips.quiet)
        assert opened == []
        await event_clips.stop()

    asyncio.run(go())
    face_mirror.reset()


def test_a_screen_believed_open_whose_page_never_comes_back_is_opened(event, said, monkeypatch):
    face_mirror.reset()
    monkeypatch.setattr(event_clips, "HALL_BACK_WAIT_S", 0.2)
    monkeypatch.setattr(room_screens, "offered", lambda: True)
    monkeypatch.setattr(room_screens, "state", lambda: {"open": True, "screen": "lobby"})
    opened = []

    async def fake_open(name=None, *, by="asked"):
        opened.append(by)
        face_mirror._clients.add(asyncio.Queue(maxsize=50))
        return {"ok": True, "screen": "lobby"}

    monkeypatch.setattr(room_screens, "open_screen", fake_open)

    async def go():
        assert (await event_clips.play("opening"))["ok"]
        assert await _settle(event_clips.quiet)
        assert opened == ["scene"]
        await event_clips.stop()

    asyncio.run(go())
    face_mirror.reset()


# ---- 9. the chest frame is no hall screen -----------------------------------------------------------------------------------

def test_the_chest_frame_alone_is_no_hall_for_the_globes_sound_or_the_live_subtitle(monkeypatch):
    face_mirror.reset()
    monkeypatch.setattr(settings, "catwalk_music", True)
    film: asyncio.Queue = asyncio.Queue(maxsize=50)
    face_mirror._clients.add(film)
    face_mirror._film.add(film)
    face_mirror._state.update(in_call=True, profile="ceremony", subtitle=None)
    assert face_mirror.globe_sound("stop") is False
    assert face_mirror.live_subtitle_ok() is False
    _second_screen()                                         # a hall screen: both as before
    assert face_mirror.globe_sound("stop") is True
    assert face_mirror.live_subtitle_ok() is True
    face_mirror.reset()


# ---- 12. the agent's key ----------------------------------------------------------------------------------------------------

def test_the_agents_key_is_compared_in_constant_time(store, monkeypatch):
    compared = []
    real_compare = room_agent.hmac.compare_digest

    class _Hmac:
        @staticmethod
        def compare_digest(a, b):
            compared.append((type(a), type(b)))
            return real_compare(a, b)

    monkeypatch.setattr(room_agent, "hmac", _Hmac)
    client = TestClient(room_agent.app)
    ok = client.post("/do", json={"action": "hall_films", "args": {}}, headers={"x-room-token": KEY})
    bad = client.post("/do", json={"action": "hall_films", "args": {}}, headers={"x-room-token": KEY + "x"})
    none = client.post("/do", json={"action": "hall_films", "args": {}})
    assert ok.status_code == 200 and bad.status_code == 401 and none.status_code == 401
    assert compared == [(bytes, bytes)] * 3


# ---- the page, for real -----------------------------------------------------------------------------------------------------

def _end_it(page):
    page.evaluate("() => { const v = document.getElementById('mirrorClip'); v.currentTime = Math.max(0, v.duration - 0.3); }")


@CHROMIUM
def test_a_film_played_to_its_end_here_is_not_played_again_by_a_replay_or_a_reload(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="refused")
    cue = {"seq": 7, "id": "tech_presentation", "url": ROBOT}
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])
        assert _wait(page, lambda: "ready" in said), said
        on_loop(face_mirror.clip_play, cue)
        assert _wait(page, lambda: "playing" in said), said
        assert page.evaluate("() => document.getElementById('mirrorClip').muted") is False    # (the hall's: aloud)
        _end_it(page)
        assert _wait(page, lambda: "ended" in said), said
        on_loop(face_mirror.clip_play, cue)                                  # the same cue again (a reconnect's snapshot)
        page.wait_for_timeout(1500)
        assert said.count("playing") == 1 and page.evaluate("() => !document.getElementById('mirrorClip')")
        # this tab reloads -- and its new socket's snapshot replays the cue still held here (face_mirror.clip_play was
        # called directly: no event_clips to let it go), the very case of a reload racing the robot's own end
        page.reload()
        assert _wait(page, lambda: said.count("ready") == 2), said          # (connected again, the list taken)
        page.wait_for_timeout(1500)
        assert said.count("playing") == 1 and page.evaluate("() => !document.getElementById('mirrorClip')")
        on_loop(face_mirror.clip_play, {**cue, "seq": 8})                    # a NEW cue of that film plays
        assert _wait(page, lambda: said.count("playing") == 2), said
    finally:
        page.close()


@CHROMIUM
def test_a_cue_with_the_rolling_films_number_but_another_film_is_played(hall, browser):  # noqa: F811
    """A cue is its number, its film and that film's address: the number alone was "the film already rolling" for a cue
    of another film that happened to carry it (both lives of the robot's server counted from 0)."""
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="refused")
    other = "/event-clip/" + "d" * 64
    try:
        _connected(page)
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: "playing" in said), said
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "embassy_world_story", "url": other})
        assert _wait(page, lambda: page.evaluate("() => (document.getElementById('mirrorClip') || {}).src || ''")
                     .endswith(other)), said
        assert _wait(page, lambda: said.count("playing") == 2), said
    finally:
        page.close()


@pytest.fixture
def quick_say(monkeypatch, tmp_path):
    """The page with its "said again" every 0.3 s (not 2 s) -- a copy served in place of the file (whatever page the
    listener serves now: an in-memory change of it stays in)."""
    text = Path(mirror_server.PAGE).read_text(encoding="utf-8")
    old = "    var MIRROR_CLIP_SAY_MS = 2000, MIRROR_CLIP_SAY_TRIES = 5;"
    copy = tmp_path / "voice-preview.html"
    copy.write_text(text.replace(old, "    var MIRROR_CLIP_SAY_MS = 300, MIRROR_CLIP_SAY_TRIES = 5;"), encoding="utf-8")
    monkeypatch.setattr(mirror_server, "PAGE", copy)


def _flaky(page, lose: dict):
    """The page's reports: the first `lose[state]` of each state never reach the robot (a Wi-Fi hole). -> what was tried."""
    tried: list = []

    def answer(route):
        body = json.loads(route.request.post_data or "{}")
        state = body.get("state")
        tried.append((body.get("seq"), state))
        if lose.get(state, 0) > 0:
            lose[state] -= 1
            route.abort()
            return
        route.fulfill(status=204, body=b"")

    page.route("**/event-clip-state", answer)                # (the newest route answers first)
    return tried


@CHROMIUM
def test_playing_and_ended_are_said_again_until_the_robot_took_them(hall, browser, quick_say):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="refused")
    try:
        _connected(page)
        tried = _flaky(page, {"playing": 2, "ended": 1})
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])
        assert _wait(page, lambda: (None, "ready") in tried), tried
        on_loop(face_mirror.clip_play, {"seq": 3, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: tried.count((3, "playing")) == 3), tried
        page.wait_for_timeout(1000)
        assert tried.count((3, "playing")) == 3                              # taken: not said again
        _end_it(page)
        assert _wait(page, lambda: tried.count((3, "ended")) == 2), tried
        page.wait_for_timeout(1000)
        assert tried.count((3, "ended")) == 2
    finally:
        page.close()


@CHROMIUM
def test_a_word_never_taken_is_said_a_few_times_and_not_after_its_film_is_down(hall, browser, quick_say):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="refused")
    try:
        _connected(page)
        tried = _flaky(page, {"playing": 1000})
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])
        assert _wait(page, lambda: (None, "ready") in tried), tried
        on_loop(face_mirror.clip_play, {"seq": 4, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: tried.count((4, "playing")) == 5), tried
        page.wait_for_timeout(1500)
        assert tried.count((4, "playing")) == 5                              # (MIRROR_CLIP_SAY_TRIES at most)
        on_loop(face_mirror.clip_play, {"seq": 5, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: tried.count((5, "playing")) >= 2), tried
        on_loop(face_mirror.clip_stop)
        page.wait_for_timeout(200)
        n = tried.count((5, "playing"))
        page.wait_for_timeout(1500)
        assert tried.count((5, "playing")) == n < 5                          # its film down: no more
    finally:
        page.close()


@CHROMIUM
def test_the_robots_own_chest_frame_plays_the_film_without_its_sound(hall, browser):  # noqa: F811
    url, on_loop = hall
    page, asked, said, mode = _page(browser, url + "&film=1", local="refused")
    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])
        assert _wait(page, lambda: asked["robot_fetch"] >= 1)
        page.wait_for_timeout(500)
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": ROBOT})
        assert _wait(page, lambda: page.evaluate("() => !!document.getElementById('mirrorClip')"))
        assert page.evaluate("() => document.getElementById('mirrorClip').muted") is True
        assert said == []                                                    # (and it reports nothing, as before)
    finally:
        page.close()


_BLOBS = """
window.__blobs = { made: [], gone: [] };
(function () {
  var make = URL.createObjectURL.bind(URL), drop = URL.revokeObjectURL.bind(URL);
  URL.createObjectURL = function (b) { var u = make(b); window.__blobs.made.push([u, b && b.size]); return u; };
  URL.revokeObjectURL = function (u) { window.__blobs.gone.push(u); return drop(u); };
})();
"""


@CHROMIUM
def test_a_films_copy_in_memory_is_let_go_when_a_newer_list_replaces_it(hall, browser):  # noqa: F811
    from tests.test_clip_in_frame import FILM

    url, on_loop = hall
    page, asked, said, mode = _page(browser, url, local="refused")
    page.add_init_script(_BLOBS)
    page.reload()
    other, third = "/event-clip/" + "e" * 64, "/event-clip/" + "f" * 64
    size = len(FILM.read_bytes())

    def films():
        return [u for u, n in page.evaluate("() => window.__blobs.made") if n == size]

    def gone():
        return page.evaluate("() => window.__blobs.gone")

    try:
        _connected(page)
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": ROBOT}])
        assert _wait(page, lambda: len(films()) == 1), films()
        first = films()[0]
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": other}])     # another cut of it
        assert _wait(page, lambda: len(films()) == 2), films()
        assert first in gone()
        second = films()[1]
        on_loop(face_mirror.clip_play, {"seq": 1, "id": "tech_presentation", "url": other})
        assert _wait(page, lambda: said.count("playing") == 1), said
        on_loop(face_mirror.clip_prepare, [{"id": "tech_presentation", "url": third}])     # a newer one mid-film
        page.wait_for_timeout(800)
        assert second not in gone() and "error" not in said                 # the film playing from it plays on
        on_loop(face_mirror.clip_stop)
        assert _wait(page, lambda: second in gone()), gone()
    finally:
        page.close()


@CHROMIUM
def test_a_music_file_that_will_not_load_is_asked_again_later_each_time_and_not_for_ever(browser):  # noqa: F811
    from tests.test_catwalk_music import SHELL

    engine = CATWALK_ENGINE.read_text(encoding="utf-8").replace(
        "var RETRY_MS = 4000, RETRY_MAX_MS = 60000, RETRY_TRIES = 6;",
        "var RETRY_MS = 100, RETRY_MAX_MS = 400, RETRY_TRIES = 6;")      # (this test's seconds)
    page = browser.new_page()
    asked: list = []

    def answer(route):
        path = route.request.url.split("//", 1)[1].split("/", 1)[1].split("?")[0]
        if path == "":
            return route.fulfill(body=SHELL, content_type="text/html")
        if path == "engine.js":
            return route.fulfill(body=engine, content_type="text/javascript")
        if path.endswith("walk"):
            asked.append(time.monotonic())
            return route.fulfill(status=200, body=b"not a sound", content_type="audio/wav")   # (does not decode)
        return route.fulfill(status=404, body="")

    page.route("**/*", answer)
    try:
        page.goto("http://catwalk.test/")
        page.evaluate("() => window.CatwalkMusic.files({ walk: '/catwalk/walk?v=1' })")
        page.wait_for_timeout(4000)
        assert len(asked) == 6, asked
        gaps = [b - a for a, b in zip(asked, asked[1:])]
        assert gaps[2] > gaps[0] * 1.8, gaps                                # later each time
        page.evaluate("() => window.CatwalkMusic.files({ walk: '/catwalk/walk?v=2' })")    # a new address: asked again
        page.wait_for_timeout(300)
        assert len(asked) >= 7
    finally:
        page.close()
