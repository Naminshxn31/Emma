"""The globe's clip plays from 0:08 (owner 28 Nov, his player paused on the hand's burst: "ให้เริ่มตรงนี้เลย"; with the hall's
speakers: "เวลากดการ์ด 4 กับเล่นคลิปลูกโลก อยากให้มีเสียง"). The laptop's page holds the clip's FIRST frame as before (a snapshot
over the player), the player waits parked at GLOBE_FROM_S, and a play starts there at once; the laptop's agent says where
(`from_s`) and the robot starts the hall's sound from the same second -- an older agent says nothing: both from 0:00."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess

import pytest

from app import globe_clip
from app.config import settings


# ---- the robot's side ----------------------------------------------------------------------------------------------

@pytest.fixture
def laptop(monkeypatch):
    monkeypatch.setattr(settings, "globe_agent_url", "http://192.168.79.77:8777")
    monkeypatch.setattr(settings, "globe_agent_token", "k")
    monkeypatch.setattr(globe_clip, "LOAD_POLL_S", 0.01)
    box = {"from_s": 8.0, "sound": []}

    async def ask(action, args=None):
        out = {"ok": True, "page": "loaded", "clip": True}
        if box["from_s"] is not None:
            out["from_s"] = box["from_s"]
        return out

    from app import face_mirror

    def sound(op, from_s=0.0):
        box["sound"].append((op, from_s))
        return True

    monkeypatch.setattr(globe_clip, "_ask", ask)
    monkeypatch.setattr(face_mirror, "globe_sound", sound, raising=False)
    globe_clip.reset()
    yield box
    globe_clip.reset()


def test_the_halls_sound_starts_where_the_laptop_says_its_picture_starts(laptop):
    out = asyncio.run(globe_clip.play())
    assert out["ok"] and out["from_s"] == 8.0 and laptop["sound"] == [("play", 8.0)]


@pytest.mark.parametrize("said", [None, 0, -3, 99, "8", "x", True])
def test_an_older_agent_or_nonsense_is_both_from_the_start(laptop, said):
    laptop["from_s"] = said
    out = asyncio.run(globe_clip.play())
    want = 8.0 if said == "8" else 0.0                     # ("8": a number in a string still says 8 s -- float("8"))
    assert out["ok"] and out["from_s"] == want
    assert laptop["sound"] == [("play", want)]


def test_a_sound_fake_without_from_s_still_works_from_the_start(monkeypatch):
    """`_sound` asks the old one-argument shape when there is no offset (another chat's fakes, an older face_mirror)."""
    from app import face_mirror

    got = []
    monkeypatch.setattr(face_mirror, "globe_sound", lambda op: got.append(op) or True, raising=False)
    assert globe_clip._sound("play") is True and got == ["play"]


# ---- the laptop's agent ----------------------------------------------------------------------------------------------

def _agent(monkeypatch, value):
    from app import room_agent

    if value is None:
        monkeypatch.delenv("ROOM_AGENT_GLOBE_FROM_S", raising=False)
    else:
        monkeypatch.setenv("ROOM_AGENT_GLOBE_FROM_S", value)
    return room_agent._from_s_env()


@pytest.mark.parametrize("value,want", [(None, 8.0), ("8", 8.0), ("0", 0.0), ("12.5", 12.5), ("61", 8.0), ("-1", 8.0),
                                        ("x", 8.0), ("", 0.0)])
def test_the_agents_setting(monkeypatch, value, want):
    assert _agent(monkeypatch, value) == want


def test_the_agents_answer_says_where_and_the_page_has_the_number():
    from app import room_agent

    assert room_agent._globe_report()["from_s"] == room_agent.GLOBE.get("from_s", room_agent.GLOBE_FROM_S)
    assert "var FROM_S = %r," % float(room_agent.GLOBE_FROM_S) in room_agent.GLOBE_PAGE
    assert "__FROM_S__" not in room_agent.GLOBE_PAGE


# ---- the page, in a real browser -------------------------------------------------------------------------------------

def _clip(tmp_path, seconds: float, name: str):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("no ffmpeg to make a test clip -- the globe page's start at FROM_S is NOT checked in a browser")
    out = tmp_path / name
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=%s" % seconds,
                    "-c:v", "libvpx", "-g", "10", str(out)], check=True)
    return out


def test_the_page_holds_the_first_frame_parked_at_from_and_plays_from_there(tmp_path):
    """FROM_S 1.0 on a 3 s clip: loaded = the snapshot up, the player at 1.0, said with `from` 1.0; a play hides the
    snapshot and plays from 1.0 to its end; `show` puts the snapshot back, parked again; a loop takes the snapshot down.
    A 0.6 s clip (shorter than FROM_S + 1) plays from 0:00, held on the player itself, `from` 0."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the globe page's start at FROM_S is NOT checked in a browser")
    from app import room_agent

    long_clip, short_clip = _clip(tmp_path, 3, "long.webm"), _clip(tmp_path, 0.6, "short.webm")
    page_html = room_agent._GLOBE_PAGE_T.replace("__FROM_S__", "1.0")
    state = {"seq": 1, "cmd": "idle", "arg": "", "reports": [], "clip": long_clip}

    def route(r):
        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/page":
            return r.fulfill(status=200, content_type="text/html", body=page_html)
        if path == "/globe/clip":
            return r.fulfill(status=200, content_type="video/webm", body=state["clip"].read_bytes())
        if path.startswith("/globe/loop/"):
            return r.fulfill(status=200, content_type="video/webm", body=short_clip.read_bytes())
        if path == "/globe/cmd":
            return r.fulfill(status=200, content_type="application/json",
                             body=json.dumps({"seq": state["seq"], "cmd": state["cmd"], "arg": state["arg"]}))
        if path == "/globe/report":
            state["reports"].append(json.loads(r.request.post_data))
            return r.fulfill(status=200, content_type="application/json", body='{"ok": true}')
        return r.fulfill(status=404, body="")

    def last():
        return state["reports"][-1] if state["reports"] else {}

    poster_up = "!document.getElementById('p').hidden"
    at = "document.getElementById('v').currentTime"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            pg = browser.new_page()
            pg.route("http://127.0.0.1:9/**", route)
            pg.goto("http://127.0.0.1:9/globe/page")
            pg.wait_for_function("() => document.getElementById('v').readyState >= 2")
            pg.wait_for_timeout(600)
            assert last().get("state") == "loaded" and last().get("from") == 1.0, state["reports"]
            assert pg.evaluate(poster_up) and abs(pg.evaluate(at) - 1.0) < 0.05
            assert pg.evaluate("document.getElementById('p').width") == 64          # (the first frame, snapped)
            assert pg.evaluate("document.getElementById('v').paused")
            state.update(seq=2, cmd="play")
            pg.wait_for_timeout(400)
            assert not pg.evaluate(poster_up) and pg.evaluate(at) >= 1.0
            assert any(r["state"] == "playing" for r in state["reports"])
            pg.wait_for_timeout(2600)
            assert last().get("state") == "ended", state["reports"]
            state.update(seq=3, cmd="show")
            pg.wait_for_timeout(500)
            assert last().get("state") == "loaded" and pg.evaluate(poster_up) and abs(pg.evaluate(at) - 1.0) < 0.05
            state.update(seq=4, cmd="stop")
            pg.wait_for_timeout(400)
            assert last().get("state") == "stopped" and pg.evaluate(poster_up)
            state.update(seq=5, cmd="loop", arg="stars")
            pg.wait_for_timeout(700)
            assert last().get("state") == "looping" and not pg.evaluate(poster_up)
            assert "from" not in last()                                                # (a loop says no `from`)
            state.update(seq=6, cmd="play", arg="")                                    # back to the show's clip: from 1.0
            pg.wait_for_timeout(700)
            assert not pg.evaluate(poster_up) and pg.evaluate(at) >= 1.0
            # a clip too short for FROM_S: from 0:00, the player itself holding its first frame
            state.update(clip=short_clip, reports=[], seq=10, cmd="idle")
            pg2 = browser.new_page()
            pg2.route("http://127.0.0.1:9/**", route)
            pg2.goto("http://127.0.0.1:9/globe/page")
            pg2.wait_for_function("() => document.getElementById('v').readyState >= 2")
            pg2.wait_for_timeout(500)
            assert last().get("state") == "loaded" and last().get("from") == 0, state["reports"]
            assert not pg2.evaluate(poster_up) and pg2.evaluate(at) < 0.05
        finally:
            browser.close()


def test_the_report_keeps_the_pages_from(monkeypatch):
    """The page's own `from` (a short clip = 0) is what the agent answers -- not its setting."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from app import room_agent

    app = room_agent.create_app()
    monkeypatch.setattr(room_agent, "_local", lambda request: True)
    monkeypatch.setitem(room_agent.GLOBE, "from_s", 8.0)
    with TestClient(app) as c:
        c.post("/globe/report", json={"state": "loaded", "seq": 1, "from": 0})
        assert room_agent.GLOBE["from_s"] == 0.0
        c.post("/globe/report", json={"state": "loaded", "seq": 1, "from": 99})            # (nonsense: kept as it was)
        assert room_agent.GLOBE["from_s"] == 0.0
        c.post("/globe/report", json={"state": "loaded", "seq": 1, "from": True})
        assert room_agent.GLOBE["from_s"] == 0.0
    assert room_agent._globe_report()["from_s"] == 0.0
