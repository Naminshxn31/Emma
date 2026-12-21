"""The LED globe's clip (owner 26 Nov ~13:20-13:40; app/globe_clip.py on the robot, app/room_agent.py `globe_*` on the globe
laptop MARKETING_EMW). The picture is the laptop's own file in a kiosk page held in memory; the sound is the hall page's;
one press starts both -- the picture loaded first, and no sound without the picture."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from app import globe_clip
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]


# ---- the robot's side ---------------------------------------------------------------------------------------------

@pytest.fixture
def agent(monkeypatch):
    """A fake globe laptop: what each action answers, every action asked, the hall's sound."""
    monkeypatch.setattr(settings, "globe_agent_url", "http://192.168.79.77:8777")
    monkeypatch.setattr(settings, "globe_agent_token", "k")
    monkeypatch.setattr(globe_clip, "LOAD_POLL_S", 0.01)
    box = {"pages": ["loaded"], "asked": [], "down": False, "refuse": set(), "sound": []}

    async def ask(action, args=None):
        box["asked"].append(action)
        if box["down"]:
            return {"ok": False, "error": "unreachable"}
        if action in box["refuse"]:
            return {"ok": False, "error": "refused"}
        if action == "globe_status":
            page = box["pages"].pop(0) if len(box["pages"]) > 1 else box["pages"][0]
            return {"ok": True, "page": page, "clip": True}
        return {"ok": True, "page": "loading" if action == "globe_ready" else "loaded"}

    from app import face_mirror

    monkeypatch.setattr(globe_clip, "_ask", ask)
    monkeypatch.setattr(face_mirror, "globe_sound", lambda op: box["sound"].append(op) or True, raising=False)
    globe_clip.reset()
    yield box
    globe_clip.reset()


def test_not_set_up_is_said_and_nothing_sent():
    out = asyncio.run(globe_clip.play())
    assert out["ok"] is False and out["error"] == "no_globe" and "โน้ตบุ๊กลูกโลก" in out["error_th"]
    assert globe_clip.view() is None and globe_clip.on_arrival("beside_globe") is False


def test_loaded_the_press_starts_the_picture_then_the_sound(agent):
    out = asyncio.run(globe_clip.play())
    assert out["ok"] and out["sound"] is True, out
    assert agent["asked"] == ["globe_status", "globe_play"] and agent["sound"] == ["play"]


def test_not_up_yet_it_is_put_up_and_waited_for(agent):
    agent["pages"] = ["not_open", "loading", "loading", "loaded"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"], out
    assert agent["asked"][:2] == ["globe_status", "globe_ready"] and agent["asked"][-1] == "globe_play"
    assert agent["sound"] == ["play"]


def test_never_loaded_no_picture_and_no_sound(agent, monkeypatch):
    monkeypatch.setattr(globe_clip, "LOAD_WAIT_S", 0.1)
    agent["pages"] = ["loading"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"] is False and out["error"] == "not_loaded" and "globe_play" not in agent["asked"]
    assert agent["sound"] == []                          # one without the other is worse than neither


def test_the_laptop_off_is_said_no_sound(agent):
    agent["down"] = True
    out = asyncio.run(globe_clip.play())
    assert out["ok"] is False and out["error"] == "unreachable" and "เปิดคลิปที่โน้ตบุ๊กลูกโลกเอง" in out["error_th"]
    assert agent["sound"] == []


def test_a_page_in_error_is_not_played(agent):
    agent["pages"] = ["error"]
    out = asyncio.run(globe_clip.play())
    assert out["error"] == "error" and "globe_play" not in agent["asked"]


def test_stop_stops_both(agent):
    out = asyncio.run(globe_clip.stop())
    assert out["ok"] and agent["asked"] == ["globe_stop"] and agent["sound"] == ["stop"]


def test_an_old_ended_is_put_up_again_before_it_plays(agent):
    """26 Nov 15:08:36: the card-4 press "played" (ok, 0.26 s) into a window closed since its last play -- the agent (v2)
    still said 'ended'. Ended / stopped = shown again first, played once it says a fresh 'loaded'."""
    agent["pages"] = ["ended", "ended", "loading", "loaded"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"], out
    assert agent["asked"][:2] == ["globe_status", "globe_ready"] and agent["asked"][-1] == "globe_play"
    agent["asked"].clear()
    agent["pages"] = ["stopped", "loaded"]
    assert asyncio.run(globe_clip.play())["ok"] and agent["asked"][:2] == ["globe_status", "globe_ready"]


def test_black_then_the_hand_then_play(agent):
    """Owner 26 Nov ~15:10 "เพิ่มให้เปิดจอดำด้วยได้ไหม บางทีตอนยังไม่โชว์จะให้มันจอดำไว้": black = the clip loaded behind black;
    a press from black plays at once (nothing to put up first)."""
    out = asyncio.run(globe_clip.black())
    assert out["ok"] and agent["asked"] == ["globe_black"]
    agent["asked"].clear()
    agent["pages"] = ["black"]
    assert asyncio.run(globe_clip.play())["ok"] and agent["asked"] == ["globe_status", "globe_play"]
    agent["refuse"].add("globe_black")                                # an agent before v3: refused, said
    out = asyncio.run(globe_clip.black())
    assert out["ok"] is False and out["error"] == "refused"


def test_the_surface_is_the_five_actions():
    with pytest.raises(ValueError):
        asyncio.run(globe_clip._ask("emma_screen_open", {"url": "http://x/mirror"}))
    # + globe_black (owner 26 Nov ~15:10 "เพิ่มให้เปิดจอดำด้วยได้ไหม บางทีตอนยังไม่โชว์จะให้มันจอดำไว้")
    # + globe_loop (owner 26 Nov ~21:10: the loop clips after the show)
    assert globe_clip.ACTIONS == ("globe_ready", "globe_black", "globe_play", "globe_stop", "globe_close",
                                  "globe_status", "globe_loop")


def test_no_sound_function_yet_is_no_sound_not_an_error(agent, monkeypatch):
    from app import face_mirror

    monkeypatch.delattr(face_mirror, "globe_sound", raising=False)
    out = asyncio.run(globe_clip.play())
    assert out["ok"] and out["sound"] is False


def test_card_3s_arrival_puts_the_picture_up_only_at_its_spot(agent, monkeypatch):
    monkeypatch.setattr(settings, "globe_ready_spot", "beside_globe")

    async def go():
        assert globe_clip.on_arrival("beside_host") is False
        assert globe_clip.on_arrival("beside_globe") is True
        await asyncio.sleep(0.05)
    asyncio.run(go())
    # a fresh look first (27 Nov: staff can start the clip from the laptop's own page), then the picture up
    assert agent["asked"] == ["globe_status", "globe_ready"]


def test_card_3s_arrival_leaves_a_clip_staff_started_from_the_laptop_alone(agent, monkeypatch):
    """27 Nov: the globe laptop's own staff page can play the clip with the robot knowing nothing of it (its played_at
    unset, its cached page old) -- the arrival asks the laptop afresh and does not reset a playing clip to the hand."""
    monkeypatch.setattr(settings, "globe_ready_spot", "beside_globe")
    agent["pages"] = ["playing"]
    globe_clip.STATE.update(page="loaded", played_at=None)

    async def go():
        assert globe_clip.on_arrival("beside_globe") is True
        await asyncio.sleep(0.05)
    asyncio.run(go())
    assert agent["asked"] == ["globe_status"]


def test_the_endpoint(agent, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/ceremony-control?key=staff-secret")
        assert client.post("/ceremony/globe-clip", json={"op": "play"}).json()["ok"] is True
        assert client.post("/ceremony/globe-clip", json={"op": "rm -rf"}).status_code == 400
    assert agent["asked"][-1] == "globe_play"


# ---- the globe laptop's agent -------------------------------------------------------------------------------------

@pytest.fixture
def room(monkeypatch, tmp_path):
    from app import room_agent

    clip = tmp_path / "sphere.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    monkeypatch.setattr(room_agent, "GLOBE_CLIP", str(clip))
    monkeypatch.setattr(room_agent, "GLOBE_PROFILE", tmp_path / "globe-screen")
    monkeypatch.setattr(room_agent, "GLOBE_LOOPS", "")
    # (launch_at: a window another test launched is not "starting" here -- room_agent.GLOBE_START_S)
    room_agent.GLOBE.update(seq=0, cmd="idle", arg="", report=None, report_at=0.0, polled_at=0.0, launch_at=0.0)
    return room_agent


def test_the_page_and_its_clip_answer_this_machine_only(room, monkeypatch):
    from fastapi.testclient import TestClient

    client = TestClient(room.create_app())
    for path in ("/globe/page", "/globe/clip", "/globe/cmd"):
        assert client.get(path).status_code == 403, path               # the LAN ("testclient"), not this machine
    assert client.post("/globe/report", json={"state": "loaded"}).status_code == 403
    monkeypatch.setattr(room, "_local", lambda request: True)
    assert "<video" in client.get("/globe/page").text
    got = client.get("/globe/clip?t=1")
    assert got.content.startswith(b"\x00\x00\x00\x18ftyp") and got.headers["cache-control"] == "no-store"
    # which clip it serves, for the robot side (26 Nov: v4's clip vs the cached old one)
    st = room.globe_status()
    assert st["clip_name"] == "sphere.mp4" and st["clip_bytes"] == len(got.content)
    assert "cache: 'no-store'" in room.GLOBE_PAGE and "/globe/clip?t=" in room.GLOBE_PAGE
    assert client.post("/globe/report", json={"state": "loaded"}).json()["ok"]
    assert room.globe_status()["page"] == "loaded"
    client.post("/globe/report", json={"state": "<script>"})            # not a state: ignored
    assert room.globe_status()["page"] == "loaded"


def test_play_and_stop_are_new_words_for_the_page(room, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room, "_local", lambda request: True)
    client = TestClient(room.create_app())
    first = client.get("/globe/cmd").json()
    assert room.globe_play()["ok"]
    after = client.get("/globe/cmd").json()
    assert after == {"seq": first["seq"] + 1, "cmd": "play", "arg": ""}
    room.globe_stop()
    assert client.get("/globe/cmd").json() == {"seq": first["seq"] + 2, "cmd": "stop", "arg": ""}


def test_a_page_that_stopped_asking_is_not_open_whatever_it_said(room, monkeypatch):
    """26 Nov 15:08: 'ended' from a window closed since. The page asks every 100 ms; silent PAGE_GONE_S = gone."""
    import time as _t
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room, "_local", lambda request: True)
    client = TestClient(room.create_app())
    client.post("/globe/report", json={"state": "ended"})
    assert room.globe_status()["page"] == "ended"
    room.GLOBE["polled_at"] = _t.monotonic() - room.PAGE_GONE_S - 0.5
    assert room.globe_status()["page"] == "not_open"
    client.get("/globe/cmd")                                         # it asks again: up
    assert room.globe_status()["page"] == "ended"


def test_ready_and_black_on_a_live_page_are_words_not_a_new_browser(room, monkeypatch):
    import time as _t

    launched = []
    monkeypatch.setattr(room, "WINDOWS", True)
    monkeypatch.setattr(room, "_bring_to_front", lambda *a, **k: None)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: launched.append(argv))
    room.GLOBE.update(report="black", report_at=_t.monotonic(), polled_at=_t.monotonic())
    out = room.globe_ready()
    assert out["ok"] and out.get("kept") and launched == [] and room.GLOBE["cmd"] == "show"
    assert out["page"] == "loading"                                  # until the page answers -- never the old word
    room.GLOBE.update(report="loaded", polled_at=_t.monotonic())
    assert room.globe_black()["ok"] and launched == [] and room.GLOBE["cmd"] == "black"


def test_black_opens_its_kiosk_dark_when_none_is_up(room, monkeypatch):
    opened = []

    class P:
        pid = 1

    monkeypatch.setattr(room, "WINDOWS", True)
    monkeypatch.setattr(room, "_emma_browser", lambda: r"C:\chrome.exe")
    monkeypatch.setattr(room, "_pick_display", lambda d: {"device": "DISPLAY1", "x": 0, "y": 0, "width": 1920,
                                                          "height": 1080})
    monkeypatch.setattr(room, "_emma_windows", lambda close, profile=None: 0)
    monkeypatch.setattr(room, "_bring_to_front", lambda *a, **k: None)
    monkeypatch.setattr(room, "monitor", lambda state: {"ok": True})
    monkeypatch.setattr(room, "_keep_display_on", lambda on: None)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: opened.append(argv) or P())
    assert room.globe_black()["ok"]
    assert opened[-1][-1] == "http://127.0.0.1:%d/globe/page?dark=1" % room.PORT
    assert room.GLOBE["cmd"] == "black"


def test_ready_opens_its_own_kiosk_on_the_local_page(room, monkeypatch):
    opened = []

    class P:
        pid = 1

    monkeypatch.setattr(room, "WINDOWS", True)
    monkeypatch.setattr(room, "_emma_browser", lambda: r"C:\chrome.exe")
    monkeypatch.setattr(room, "_pick_display", lambda d: {"device": "DISPLAY1", "x": 0, "y": 0, "width": 1920,
                                                          "height": 1080})
    monkeypatch.setattr(room, "_emma_windows", lambda close, profile=None: opened.append(("close", profile)) or 0)
    fronts = []
    monkeypatch.setattr(room, "_bring_to_front", lambda *a, **k: fronts.append(k))
    monkeypatch.setattr(room, "monitor", lambda state: {"ok": True})
    monkeypatch.setattr(room, "_keep_display_on", lambda on: None)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: opened.append(argv) or P())
    out = room.globe_ready()
    assert out["ok"] and out["opened"] == "globe", out
    argv = opened[-1]
    assert argv[-1] == "http://127.0.0.1:%d/globe/page" % room.PORT
    assert "--user-data-dir=%s" % room.GLOBE_PROFILE in argv and "--kiosk" in argv
    # 26 Nov on MARKETING_EMW: an occluded Edge window did not load the clip -- not throttled now
    assert "--disable-backgrounding-occluded-windows" in argv and "--disable-renderer-backgrounding" in argv
    assert "<title>%s</title>" % room.GLOBE_TITLE in room.GLOBE_PAGE
    assert opened[0] == ("close", room.GLOBE_PROFILE)                   # its own window, never the Emma screen's
    import time as _t
    _t.sleep(0.1)
    # found by its TITLE (Edge's window is not the launched pid's: found by pid = never topmost, left behind)
    assert fronts and fronts[0].get("title") == room.GLOBE_TITLE, fronts
    room.globe_play()
    _t.sleep(0.1)
    assert fronts[-1].get("title") == room.GLOBE_TITLE              # on top again at play
    monkeypatch.setattr(room, "GLOBE_CLIP", "")
    assert room.globe_ready()["ok"] is False


def test_the_globe_actions_are_off_until_the_room_enables_them(room, monkeypatch):
    monkeypatch.setattr(room, "ALLOW", set())
    out = asyncio.run(room.run_action("globe_play", {}))
    assert out["ok"] is False and out["error"] == "not enabled here"
    monkeypatch.setattr(room, "ALLOW", {"globe_play"})
    assert asyncio.run(room.run_action("globe_play", {}))["ok"]


def test_the_package_carries_the_clip_where_install_copies_it(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import make_room_package as mrp

    clip = tmp_path / "Sphere.mp4"
    clip.write_bytes(b"clip")
    built = mrp.build("ลูกโลก", tmp_path / "pkg", "0.0.0.0", 8777, "globe_ready,globe_play,globe_stop,globe_close,"
                      "globe_status", "", None, bundle_python=False, globe_clip=clip)
    out = Path(built["out"])
    assert (out / "data" / "globe" / "Sphere.mp4").read_bytes() == b"clip"            # install.cmd xcopies data/
    env = (out / ".env").read_text(encoding="utf-8")
    assert "ROOM_AGENT_GLOBE_CLIP=data/globe/Sphere.mp4" in env
    assert "ROOM_AGENT_ALLOW=globe_ready,globe_play,globe_stop,globe_close,globe_status" in env


# ---- the page itself, in a real browser --------------------------------------------------------------------------

def test_the_page_plays_once_on_a_new_word_only(room, tmp_path):
    """Loaded = paused on its first frame and "loaded"; a word older than the page is not played; a NEW play word plays
    once and "ended" holds; stop says "stopped". (A webm here: the test browser has no H.264 -- the kiosk is Chrome/Edge.)"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the globe page's play-once logic is NOT checked in a browser")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("no ffmpeg to make a test clip -- the globe page's play-once logic is NOT checked in a browser")
    clip = tmp_path / "c.webm"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=0.6", "-c:v", "libvpx",
                    str(clip)], check=True)
    state = {"seq": 7, "cmd": "play", "reports": []}           # a play word from BEFORE the page

    def route(r):
        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/page":
            return r.fulfill(status=200, content_type="text/html", body=room.GLOBE_PAGE)
        if path == "/globe/clip":
            return r.fulfill(status=200, content_type="video/webm", body=clip.read_bytes())
        if path == "/globe/cmd":
            return r.fulfill(status=200, content_type="application/json",
                             body='{"seq": %d, "cmd": "%s", "arg": ""}' % (state["seq"], state["cmd"]))
        if path == "/globe/report":
            import json
            state["reports"].append(json.loads(r.request.post_data)["state"])
            return r.fulfill(status=200, content_type="application/json", body='{"ok": true}')
        return r.fulfill(status=404, body="")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            page = browser.new_page()
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/page")
            page.wait_for_function("document.getElementById('v').readyState >= 2")
            page.wait_for_timeout(500)
            assert "loaded" in state["reports"] and "playing" not in state["reports"], state["reports"]
            state.update(seq=8, cmd="play")
            page.wait_for_timeout(1500)
            assert "playing" in state["reports"] and state["reports"][-1] == "ended", state["reports"]
            state.update(seq=9, cmd="stop")
            page.wait_for_timeout(400)
            assert state["reports"][-1] == "stopped"
            # black (owner 26 Nov ~15:10): the cover over the frame; "show" takes it off; play from black plays
            covered = "!document.getElementById('k').hidden"
            state.update(seq=10, cmd="black")
            page.wait_for_timeout(400)
            assert state["reports"][-1] == "black" and page.evaluate(covered)
            state.update(seq=11, cmd="show")
            page.wait_for_timeout(400)
            assert state["reports"][-1] == "loaded" and not page.evaluate(covered)
            state.update(seq=12, cmd="black")
            page.wait_for_timeout(400)
            state.update(seq=13, cmd="play")
            page.wait_for_timeout(1500)
            assert "playing" in state["reports"][-3:] and state["reports"][-1] == "ended", state["reports"]
            assert not page.evaluate(covered)
            # a page opened dark: it loads under the cover and says "black"
            state["reports"].clear()
            page2 = browser.new_page()
            page2.route("http://127.0.0.1:9/**", route)
            page2.goto("http://127.0.0.1:9/globe/page?dark=1")
            page2.wait_for_function("document.getElementById('v').readyState >= 2")
            page2.wait_for_timeout(500)
            assert state["reports"][-1] == "black" and page2.evaluate(covered), state["reports"]
        finally:
            browser.close()


# ---- the loop clips (owner 26 Nov ~21:10 "ตอนโชว์เสร็จอาจจะเปิดคลิปพวกนี้รันระหว่างนั้นยาวๆ ในการ์ดก็ให้กดสามารถเลือกว่าจะโชว์อันไหน") --

def test_a_loop_is_asked_by_a_listed_name_and_the_halls_sound_stops(agent, monkeypatch):
    sent = []
    fake = globe_clip._ask

    async def ask(action, args=None):
        sent.append((action, args))
        return await fake(action, args)

    monkeypatch.setattr(globe_clip, "_ask", ask)
    globe_clip.STATE["loops"] = ["robot_head", "stars"]
    out = asyncio.run(globe_clip.loop("stars"))
    assert out["ok"] and out["loop"] == "stars" and sent[-1] == ("globe_loop", {"name": "stars"})
    assert agent["sound"] == ["stop"]                                   # the show's sound goes with the show's picture
    n = len(sent)
    for bad in ("../../Windows/notepad", "", "STARS"):                  # not on the laptop's list: nothing asked
        out = asyncio.run(globe_clip.loop(bad))
        assert out["ok"] is False and out["error"] == "no_loop" and "error_th" in out
    assert len(sent) == n and agent["sound"] == ["stop"]


def test_a_loop_on_an_agent_before_v6_says_install_the_new_one(agent, monkeypatch):
    async def ask(action, args=None):
        return {"ok": False, "error": "unknown action"}

    monkeypatch.setattr(globe_clip, "_ask", ask)
    out = asyncio.run(globe_clip.loop("stars"))
    assert out["error"] == "old_agent" and "v6" in out["error_th"]
    assert agent["sound"] == []                                         # refused: the show (and its sound) left alone


def test_card_4_from_a_loop_puts_the_show_clip_up_first(agent):
    agent["pages"] = ["looping", "loading", "loaded"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"], out
    assert agent["asked"][:2] == ["globe_status", "globe_ready"] and agent["asked"][-1] == "globe_play"


def test_card_view_lists_the_loops_by_name(agent):
    import time as _t

    globe_clip.STATE.update(page="looping", loops=["robot_head", "stars", "x1"], loop="stars", reach="ok", at=_t.time())
    v = globe_clip.card_view()
    assert v["loops"] == [{"id": "robot_head", "label": "หน้าหุ่น Emma"}, {"id": "stars", "label": "ดวงดาว"},
                          {"id": "x1", "label": "x1"}]
    assert v["loop"] == "stars"
    globe_clip.STATE.update(page="loaded")
    assert globe_clip.card_view()["loop"] is None
    globe_clip.reset()
    assert globe_clip.card_view()["loops"] == []                         # an agent before v6 lists none: no buttons


def test_the_laptops_answer_carries_its_loops(monkeypatch):
    import httpx

    monkeypatch.setattr(settings, "globe_agent_url", "http://globe.test:8777")
    monkeypatch.setattr(settings, "globe_agent_token", "k")
    answer = {"ok": True, "page": "looping", "loops": ["robot_head", "stars", 7], "loop": "stars"}

    class R:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            return answer

    class C:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            return R()

    monkeypatch.setattr(httpx, "AsyncClient", C)
    globe_clip.reset()
    try:
        asyncio.run(globe_clip._ask("globe_status"))
        assert globe_clip.STATE["loops"] == ["robot_head", "stars"] and globe_clip.STATE["loop"] == "stars"
        answer.pop("loops")
        asyncio.run(globe_clip._ask("globe_status"))                     # an older agent: the list is not wiped
        assert globe_clip.STATE["loops"] == ["robot_head", "stars"]
    finally:
        globe_clip.reset()


def test_the_endpoint_loops_by_name(agent, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/ceremony-control?key=staff-secret")
        assert client.post("/ceremony/globe-clip", json={"op": "loop", "name": "stars"}).json()["ok"] is True
    assert agent["asked"][-1] == "globe_loop"


def _loops(tmp_path):
    folder = tmp_path / "loops"
    folder.mkdir()
    (folder / "stars.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"stars")
    (folder / "robot_head.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"head")
    (folder / "Bad Name.mp4").write_bytes(b"x")                          # not an id: never listed
    (folder / "notes.txt").write_bytes(b"x")
    return folder


def test_the_loops_are_this_machines_files_chosen_by_name(room, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room, "GLOBE_LOOPS", str(_loops(tmp_path)))
    assert room.globe_status()["loops"] == ["robot_head", "stars"]
    for bad in ("../sphere", "Bad Name", "notes", ""):
        assert room.globe_loop(bad)["error"] == "no such loop"
    client = TestClient(room.create_app())
    assert client.get("/globe/loop/stars").status_code == 403           # the LAN: never
    monkeypatch.setattr(room, "_local", lambda request: True)
    got = client.get("/globe/loop/stars?t=1")
    assert got.content.endswith(b"stars") and got.headers["cache-control"] == "no-store"
    assert client.get("/globe/loop/nope").status_code == 404
    monkeypatch.setattr(room, "ALLOW", {"globe_play"})
    assert asyncio.run(room.run_action("globe_loop", {"name": "stars"}))["error"] == "not enabled here"


def test_a_loop_is_a_word_to_a_live_page_and_its_own_kiosk_when_none(room, monkeypatch, tmp_path):
    import time as _t
    from fastapi.testclient import TestClient

    class P:
        pid = 1

    monkeypatch.setattr(room, "GLOBE_LOOPS", str(_loops(tmp_path)))
    opened = []
    monkeypatch.setattr(room, "WINDOWS", True)
    monkeypatch.setattr(room, "_bring_to_front", lambda *a, **k: None)
    monkeypatch.setattr(room, "_emma_browser", lambda: r"C:\chrome.exe")
    monkeypatch.setattr(room, "_pick_display", lambda d: {"device": "DISPLAY1", "x": 0, "y": 0, "width": 1920,
                                                          "height": 1080})
    monkeypatch.setattr(room, "_emma_windows", lambda close, profile=None: 0)
    monkeypatch.setattr(room, "monitor", lambda state: {"ok": True})
    monkeypatch.setattr(room, "_keep_display_on", lambda on: None)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: opened.append(argv) or P())
    monkeypatch.setattr(room, "_local", lambda request: True)
    client = TestClient(room.create_app())
    room.GLOBE.update(report="loaded", report_at=_t.monotonic(), polled_at=_t.monotonic())
    out = room.globe_loop("stars")
    assert out["ok"] and out.get("kept") and opened == []
    assert client.get("/globe/cmd").json()["cmd"] == "loop" and client.get("/globe/cmd").json()["arg"] == "stars"
    assert out["page"] == "loading" and out["loop"] is None              # until the page says it goes round
    client.post("/globe/report", json={"state": "looping"})
    st = room.globe_status()
    assert st["page"] == "looping" and st["loop"] == "stars"
    room.globe_ready()                                                   # the show's clip back: no loop named
    client.post("/globe/report", json={"state": "loaded"})
    assert room.globe_status()["loop"] is None and client.get("/globe/cmd").json()["arg"] == ""
    # no window up: its own kiosk, opened on the loop
    room.GLOBE.update(report=None, polled_at=0.0)
    assert room.globe_loop("robot_head")["ok"]
    assert opened[-1][-1] == "http://127.0.0.1:%d/globe/page?loop=robot_head" % room.PORT
    assert room.GLOBE["cmd"] == "loop" and room.GLOBE["arg"] == "robot_head"
    # a loop needs no show clip on the machine
    monkeypatch.setattr(room, "GLOBE_CLIP", "")
    room.GLOBE.update(report=None, polled_at=0.0)
    assert room.globe_loop("stars")["ok"] and room.globe_ready()["ok"] is False


def test_the_package_carries_the_loops_where_install_copies_them(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import make_room_package as mrp

    clip = tmp_path / "Sphere.mp4"
    clip.write_bytes(b"clip")
    stars = tmp_path / "stars.mp4"
    stars.write_bytes(b"stars")
    built = mrp.build("ลูกโลก", tmp_path / "pkg", "0.0.0.0", 8777, "globe_status,globe_loop", "", None,
                      bundle_python=False, globe_clip=clip, globe_loops=[stars])
    out = Path(built["out"])
    assert (out / "data" / "globe" / "loops" / "stars.mp4").read_bytes() == b"stars"
    env = (out / ".env").read_text(encoding="utf-8")
    assert "ROOM_AGENT_GLOBE_LOOPS=data/globe/loops" in env and "ROOM_AGENT_GLOBE_CLIP=data/globe/Sphere.mp4" in env
    thai = tmp_path / "รวม ดาว.mp4"                                     # its name is its id: a-z 0-9 _ only
    thai.write_bytes(b"x")
    with pytest.raises(SystemExit):
        mrp.build("ลูกโลก", tmp_path / "pkg2", "0.0.0.0", 8777, "globe_status", "", None, bundle_python=False,
                  globe_loops=[thai])


def test_the_page_goes_round_a_loop_and_back_to_the_show_clip(room, tmp_path):
    """In a real browser: a loop word plays the loop clip round and round ("looping", never "ended"), read from this
    machine once; "show" brings the show's clip back on its first frame; card 4's play plays the show's clip once; a page
    opened on `?loop=` goes round at once; a loop the machine does not have = "error". (webm: the test browser has no H.264)"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the globe page's loop clips are NOT checked in a browser")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("no ffmpeg to make test clips -- the globe page's loop clips are NOT checked in a browser")
    show, loop = tmp_path / "s.webm", tmp_path / "l.webm"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=0.6", "-c:v", "libvpx",
                    str(show)], check=True)
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=32x32:d=0.6", "-c:v", "libvpx",
                    str(loop)], check=True)
    state = {"seq": 1, "cmd": "idle", "arg": "", "reports": [], "loop_reads": 0}

    def route(r):
        import json

        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/page":
            return r.fulfill(status=200, content_type="text/html", body=room.GLOBE_PAGE)
        if path == "/globe/clip":
            return r.fulfill(status=200, content_type="video/webm", body=show.read_bytes())
        if path == "/globe/loop/a":
            state["loop_reads"] += 1
            return r.fulfill(status=200, content_type="video/webm", body=loop.read_bytes())
        if path == "/globe/cmd":
            return r.fulfill(status=200, content_type="application/json",
                             body=json.dumps({"seq": state["seq"], "cmd": state["cmd"], "arg": state["arg"]}))
        if path == "/globe/report":
            state["reports"].append(json.loads(r.request.post_data)["state"])
            return r.fulfill(status=200, content_type="application/json", body='{"ok": true}')
        return r.fulfill(status=404, body="")

    def word(cmd, arg=""):
        state.update(seq=state["seq"] + 1, cmd=cmd, arg=arg)

    width = "document.getElementById('v').videoWidth"
    covered = "!document.getElementById('k').hidden"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            page = browser.new_page()
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/page")
            page.wait_for_function("document.getElementById('v').readyState >= 2")
            page.wait_for_timeout(400)
            assert state["reports"][-1] == "loaded" and page.evaluate(width) == 64
            word("loop", "a")
            page.wait_for_timeout(2000)                                  # the 0.6 s loop clip, three times round
            assert state["reports"][-1] == "looping" and "ended" not in state["reports"], state["reports"]
            assert page.evaluate(width) == 32 and page.evaluate("document.getElementById('v').loop")
            assert not page.evaluate("document.getElementById('v').paused") and not page.evaluate(covered)
            word("show")                                                 # the hand picture back, paused, first frame
            page.wait_for_timeout(500)
            assert state["reports"][-1] == "loaded" and page.evaluate(width) == 64
            assert page.evaluate("document.getElementById('v').paused && !document.getElementById('v').loop")
            word("loop", "a")                                            # again: from memory, not read again
            page.wait_for_timeout(800)
            assert state["reports"][-1] == "looping" and state["loop_reads"] == 1
            word("black")                                                # black at once, the show's clip behind
            page.wait_for_timeout(500)
            assert state["reports"][-1] == "black" and page.evaluate(covered) and page.evaluate(width) == 64
            word("loop", "a")
            page.wait_for_timeout(800)
            assert state["reports"][-1] == "looping" and not page.evaluate(covered)
            state["reports"].clear()
            word("play")                                                 # card 4 from a loop: the show's clip, once
            page.wait_for_timeout(1800)
            assert "playing" in state["reports"] and state["reports"][-1] == "ended", state["reports"]
            assert page.evaluate(width) == 64
            word("loop", "nope")                                         # not on this machine
            page.wait_for_timeout(600)
            assert state["reports"][-1] == "error"
            # a page opened on a loop goes round at once; the show's clip still read for later
            state["reports"].clear()
            page2 = browser.new_page()
            page2.route("http://127.0.0.1:9/**", route)
            page2.goto("http://127.0.0.1:9/globe/page?loop=a")
            page2.wait_for_timeout(1500)
            assert state["reports"][-1] == "looping" and page2.evaluate(width) == 32, state["reports"]
            word("show")
            page2.wait_for_timeout(600)
            assert state["reports"][-1] == "loaded" and page2.evaluate(width) == 64
        finally:
            browser.close()


# ---- the review of the loop clips (26 Nov) ----------------------------------------------------------------------------

def test_card_4_right_after_a_loop_puts_the_show_clip_up_first(agent):
    """A loop still loading reads 'loading' (or 'not_open' for a window opened on it), never 'loaded': card 4 waited 10 s
    for it and failed -- no picture, no sound, Khun Miki's hand on the globe."""
    globe_clip.STATE["loops"] = ["stars"]
    assert asyncio.run(globe_clip.loop("stars"))["ok"]
    agent["asked"].clear()
    agent["pages"] = ["loading", "loading", "loaded"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"], out
    assert agent["asked"][:2] == ["globe_status", "globe_ready"] and agent["asked"][-1] == "globe_play"
    agent["asked"].clear()
    agent["pages"] = ["loaded"]
    assert asyncio.run(globe_clip.play())["ok"] and "globe_ready" not in agent["asked"]   # once: not every press


def test_a_page_that_turns_to_a_loop_while_waited_for_is_put_up_again_once(agent):
    agent["pages"] = ["loading", "looping", "loading", "loaded"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"], out
    assert agent["asked"].count("globe_ready") == 1 and agent["asked"][-1] == "globe_play"


def test_a_package_without_globe_loop_in_allow_says_so(agent, monkeypatch):
    async def ask(action, args=None):
        return {"ok": False, "error": "not enabled here"}

    monkeypatch.setattr(globe_clip, "_ask", ask)
    out = asyncio.run(globe_clip.loop("stars"))
    assert out["error"] == "not_enabled" and "ROOM_AGENT_ALLOW" in out["error_th"]


def test_the_page_drops_the_loop_for_a_show_clip_on_its_way_and_reads_a_loop_once(room, tmp_path):
    """Review 26 Nov: (a) a window opened on a loop, its show clip still being read, a "show" word: the loop went on round
    and its end read as the show clip's 'ended'; (b) the same loop asked twice while it loads was read twice."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the globe page's loop review fixes are NOT checked in a browser")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("no ffmpeg to make test clips -- the globe page's loop review fixes are NOT checked in a browser")
    show, loop = tmp_path / "s.webm", tmp_path / "l.webm"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=0.6", "-c:v", "libvpx",
                    str(show)], check=True)
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=32x32:d=0.5", "-c:v", "libvpx",
                    str(loop)], check=True)
    st = {"seq": 1, "cmd": "idle", "arg": "", "reports": [], "held": {}, "hold": set(), "loop_reads": 0}

    def route(r):
        import json

        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/loop/a":
            st["loop_reads"] += 1
        if path in st["hold"]:
            st["held"][path] = r
            return None
        if path == "/globe/page":
            return r.fulfill(status=200, content_type="text/html", body=room.GLOBE_PAGE)
        if path == "/globe/clip":
            return r.fulfill(status=200, content_type="video/webm", body=show.read_bytes())
        if path == "/globe/loop/a":
            return r.fulfill(status=200, content_type="video/webm", body=loop.read_bytes())
        if path == "/globe/cmd":
            return r.fulfill(status=200, content_type="application/json",
                             body=json.dumps({"seq": st["seq"], "cmd": st["cmd"], "arg": st["arg"]}))
        if path == "/globe/report":
            st["reports"].append(json.loads(r.request.post_data)["state"])
            return r.fulfill(status=200, content_type="application/json", body='{"ok": true}')
        return r.fulfill(status=404, body="")

    def word(cmd, arg=""):
        st.update(seq=st["seq"] + 1, cmd=cmd, arg=arg)

    def release(path, body):
        st["hold"].discard(path)
        st["held"].pop(path).fulfill(status=200, content_type="video/webm", body=body)

    width = "document.getElementById('v').videoWidth"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            # (a) on a loop, the show clip held back, a show word: the loop stops at once, no false 'ended'
            st["hold"].add("/globe/clip")
            page = browser.new_page()
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/page?loop=a")
            page.wait_for_timeout(1200)
            assert st["reports"][-1] == "looping", st["reports"]
            word("show")
            page.wait_for_timeout(1500)                                  # the 0.5 s loop would have ended thrice
            assert "ended" not in st["reports"] and page.evaluate("document.getElementById('v').paused"), st["reports"]
            assert page.evaluate(width) != 32                            # no loop frame left on the globe
            release("/globe/clip", show.read_bytes())
            page.wait_for_timeout(800)
            assert st["reports"][-1] == "loaded" and page.evaluate(width) == 64, st["reports"]
            page.close()
            # (b) the same loop asked twice while it loads: one read
            st.update(reports=[], loop_reads=0)
            st["hold"].add("/globe/loop/a")
            page = browser.new_page()
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/page")
            page.wait_for_timeout(600)
            word("loop", "a")
            page.wait_for_timeout(400)
            word("loop", "a")
            page.wait_for_timeout(400)
            release("/globe/loop/a", loop.read_bytes())
            page.wait_for_timeout(1000)
            assert st["reports"][-1] == "looping" and st["loop_reads"] == 1, (st["reports"], st["loop_reads"])
            # a failed read is tried again on the next word
            st["hold"].add("/globe/loop/a")
            page.evaluate("delete loops['a']")                           # (as if never read)
            word("loop", "a")
            page.wait_for_timeout(400)
            st["hold"].discard("/globe/loop/a")
            st["held"].pop("/globe/loop/a").fulfill(status=404, body="")
            page.wait_for_timeout(500)
            assert st["reports"][-1] == "error"
            word("loop", "a")
            page.wait_for_timeout(1000)
            assert st["reports"][-1] == "looping" and st["loop_reads"] == 3, (st["reports"], st["loop_reads"])
        finally:
            browser.close()
