"""The globe's "every loop clip in turn" (owner 28 Nov 2026).

The owner sent the "แปลงแล้ว" clips: "อับเดทคลิปทั้งหมด แล้วก็ทำเป็นคลิปวน ยกเว้นคลิปที่ใช้กับการ์ด 4 ... เพิ่มปุ่มวนมาพอ". Each loop
button went round ONE clip; on the globe laptop's own page they said "ที่ตอนนี้มันจบคลิปแล้วไม่ไปคลิปอื่น" -- they wanted the clips
one after another. Now one more button, "วนทุกคลิป": the laptop's GLOBE_LOOP_ALL ('*', not an id -- no file can be it) plays
every loop clip once from its start, the next on its end, round and round; the card-4 show clip is never among them (it is
not in the loops folder). Only the clip playing and the next one are kept in memory. Its button is on the laptop's staff
page and on the robot's card 4 (only when the laptop says it can: `cycle`, v11 on).
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time

import pytest

from app import globe_clip
from app import room_agent as ra
from tests.test_globe_clip import agent  # noqa: F401 -- the fake laptop (fixture)
from tests.test_ceremony_cards import real_order  # noqa: F401 -- the fixture
from tests.test_event_order_page import chromium  # noqa: F401 -- the fixture
from tests.test_globe_control import _press, _signed_in, staff  # noqa: F401 -- `staff`: the fixture

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


# ---- the laptop's agent -----------------------------------------------------------------------------------------------

def test_all_is_one_word_for_every_loop_clip_and_no_file_can_be_it(staff, monkeypatch):
    opened = []
    monkeypatch.setattr(ra, "WINDOWS", True)
    monkeypatch.setattr(ra, "_globe_open", lambda display, dark, loop="": opened.append(loop) or {"ok": True})
    assert ra.GLOBE_LOOP_ALL == "*" and not ra._LOOP_ID.match(ra.GLOBE_LOOP_ALL)
    (staff._globe_loops()["emma_tour"].parent / "all.mp4").write_bytes(b"loop")      # a file named like it: just a clip
    assert ra.globe_loop("*")["ok"] and opened == ["*"]
    assert ra.globe_loop("all")["ok"] and opened == ["*", "all"]
    for clip in list(staff._globe_loops().values()):
        clip.unlink()
    out = ra.globe_loop("*")                                     # no loop clips at all: nothing to go round
    assert out["ok"] is False and out["error"] == "no such loop" and opened == ["*", "all"]


def test_all_to_a_live_page_is_a_word_and_a_new_window_opens_on_it(staff, monkeypatch):
    monkeypatch.setattr(ra, "WINDOWS", True)
    ra.GLOBE.update(report="loaded", report_at=time.monotonic(), polled_at=time.monotonic(), page_all=True)
    out = ra.globe_loop("*")
    assert out["ok"] and out["kept"] and ra.GLOBE["cmd"] == "loop" and ra.GLOBE["arg"] == "*"
    # none up: its own kiosk, opened on the round
    started = []
    monkeypatch.setattr(ra, "_emma_browser", lambda: "edge.exe")
    monkeypatch.setattr(ra, "_pick_display", lambda d: {"device": "D1", "x": 0, "y": 0, "width": 800, "height": 600})
    monkeypatch.setattr(ra, "_prepare_profile", lambda p: None)

    class P:
        pid = 1

    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: started.append(argv) or P())
    ra.GLOBE.update(report=None, report_at=0.0, polled_at=0.0, launch_at=0.0)
    out = ra.globe_loop("*")
    assert out["ok"] and started and started[-1][-1].endswith("/globe/page?loop=*")
    ra.GLOBE.pop("page_all", None)


def test_all_to_a_page_from_before_v11_opens_a_new_window(staff, monkeypatch):
    """Review 28 Nov: install.cmd stops python, not the kiosk -- a globe window opened before v11 keeps its old page, which
    drops `*` silently (its loop word takes ids only) while both cards would say the round is on. A live page that never
    said it can (`all` in its reports) is replaced by a new window on `*`; a single clip is still a word to it."""
    monkeypatch.setattr(ra, "WINDOWS", True)
    started = []
    monkeypatch.setattr(ra, "_emma_browser", lambda: "edge.exe")
    monkeypatch.setattr(ra, "_pick_display", lambda d: {"device": "D1", "x": 0, "y": 0, "width": 800, "height": 600})
    monkeypatch.setattr(ra, "_prepare_profile", lambda p: None)

    class P:
        pid = 1

    monkeypatch.setattr(subprocess, "Popen", lambda argv, **k: started.append(argv) or P())
    monkeypatch.setattr(ra, "_local", lambda request: True)
    try:
        with TestClient(ra.create_app()) as c:
            c.post("/globe/report", json={"state": "looping", "seq": 1})                  # an old page: no `all`
            assert ra._globe_alive() and ra.GLOBE["page_all"] is False
            assert ra.globe_loop("emma_tour")["kept"] and started == []                   # one clip: still a word
            out = ra.globe_loop("*")
            assert out["ok"] and not out.get("kept") and started[-1][-1].endswith("/globe/page?loop=*")
            c.post("/globe/report", json={"state": "looping", "seq": 2, "all": True})     # the new page says it can
            out = ra.globe_loop("*")
            assert out["ok"] and out["kept"] and len(started) == 1
    finally:
        ra.GLOBE.pop("page_all", None)


def test_the_page_reads_the_list_and_says_which_clip_is_on(staff, monkeypatch):
    monkeypatch.setattr(ra, "_local", lambda request: True)
    with TestClient(ra.create_app()) as c:
        assert c.get("/globe/loops").json() == {"loops": ["1119", "emma_tour", "mission_embassy_world"]}
        ra.GLOBE.update(cmd="loop", arg="*")
        c.post("/globe/report", json={"state": "looping", "seq": 1, "now": "emma_tour"})
        st = ra._globe_report()
        assert st["page"] == "looping" and st["loop"] == "*" and st["loop_now"] == "emma_tour" and st["cycle"] is True
        c.post("/globe/report", json={"state": "looping", "seq": 1, "now": "../x"})          # not an id: not said
        assert ra._globe_report()["loop_now"] is None
        c.post("/globe/report", json={"state": "loaded", "seq": 1})
        assert ra._globe_report()["loop_now"] is None
    monkeypatch.setattr(ra, "_local", lambda request: False)
    with TestClient(ra.create_app()) as c:
        assert c.get("/globe/loops").status_code == 403                                      # this machine's page only


def test_the_staff_page_offers_it_and_says_so(staff, monkeypatch):
    opened = []
    monkeypatch.setattr(ra, "WINDOWS", True)
    monkeypatch.setattr(ra, "_globe_open", lambda display, dark, loop="": opened.append(loop) or {"ok": True})
    client = _signed_in()
    view = client.get(ra.CONTROL_PATH + "/state").json()
    assert view["all"] is True and "loop_now" in view
    r = _press(client, "loop", name="*").json()
    assert r["ok"] and opened == ["*"] and "วนทุกคลิป" in r["done_th"]
    for clip in list(staff._globe_loops().values())[1:]:
        clip.unlink()
    assert client.get(ra.CONTROL_PATH + "/state").json()["all"] is False                 # one clip: its own button is it


# ---- the page, in a real browser -------------------------------------------------------------------------------------

def _clips(tmp_path, sizes: dict) -> dict:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("no ffmpeg to make test clips -- the globe's round of every loop clip is NOT checked in a browser")
    out = {}
    for name, (px, seconds) in sizes.items():
        out[name] = tmp_path / (name + ".webm")
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=%dx%d:d=%s" % (px, px, seconds),
                        "-c:v", "libvpx", str(out[name])], check=True)
    return out


def _now_runs(reports) -> list:
    """The loop clips the page said were on, one entry per change."""
    runs = []
    for r in reports:
        if r.get("state") == "looping" and r.get("now") and (not runs or runs[-1] != r["now"]):
            runs.append(r["now"])
    return runs


def test_the_page_plays_every_loop_clip_in_turn_and_holds_two_at_most(tmp_path):
    """A round of a, b, c (0.6 s each): a, b, c, a ... each read when its turn comes near, at most two in memory; a clip the
    machine cannot give (404) is passed over; a single clip's button still goes round that one; card 4's play takes the
    player back and the round stops; a window opened on the round (`?loop=*`) starts it at once."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the globe's round of every loop clip is NOT checked in a browser")
    clips = _clips(tmp_path, {"show": (64, 0.8), "a": (16, 0.6), "b": (24, 0.6), "c": (32, 0.6)})
    box = {"seq": 1, "cmd": "idle", "arg": "", "reports": [], "list": ["a", "b", "c"], "reads": {}}

    def route(r):
        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/page":
            return r.fulfill(status=200, content_type="text/html", body=ra.GLOBE_PAGE)
        if path == "/globe/clip":
            return r.fulfill(status=200, content_type="video/webm", body=clips["show"].read_bytes())
        if path == "/globe/loops":
            return r.fulfill(status=200, content_type="application/json", body=json.dumps({"loops": box["list"]}))
        if path.startswith("/globe/loop/"):
            name = path.rsplit("/", 1)[1]
            box["reads"][name] = box["reads"].get(name, 0) + 1
            if name not in clips or name == "show":
                return r.fulfill(status=404, body="")
            return r.fulfill(status=200, content_type="video/webm", body=clips[name].read_bytes())
        if path == "/globe/cmd":
            return r.fulfill(status=200, content_type="application/json",
                             body=json.dumps({"seq": box["seq"], "cmd": box["cmd"], "arg": box["arg"]}))
        if path == "/globe/report":
            box["reports"].append(json.loads(r.request.post_data))
            return r.fulfill(status=200, content_type="application/json", body='{"ok": true}')
        return r.fulfill(status=404, body="")

    def word(cmd, arg=""):
        box.update(seq=box["seq"] + 1, cmd=cmd, arg=arg)

    width = "document.getElementById('v').videoWidth"
    held = "Object.keys(loops).length"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        try:
            page = browser.new_page()
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/page")
            page.wait_for_function("document.getElementById('v').readyState >= 2")
            page.wait_for_timeout(400)
            assert box["reports"][-1]["state"] == "loaded"
            assert all(r.get("all") is True for r in box["reports"])          # this page can go round them all
            word("loop", "*")
            most = 0
            for _ in range(16):                                          # ~3.2 s: a, b, c and round again
                page.wait_for_timeout(200)
                most = max(most, page.evaluate(held))
            runs = _now_runs(box["reports"])
            assert runs[:4] == ["a", "b", "c", "a"], box["reports"]
            assert "ended" not in [r["state"] for r in box["reports"]]   # a round's end is its next clip, never "ended"
            assert most <= 2 and box["reads"]["a"] >= 2                  # let go and read again: two in memory at most
            assert not page.evaluate("document.getElementById('v').loop")
            # card 4's play: the show's clip once, and the round is over
            box["reports"].clear()
            word("play")
            page.wait_for_timeout(1800)
            states = [r["state"] for r in box["reports"]]
            assert "playing" in states and states[-1] == "ended" and page.evaluate(width) == 64, box["reports"]
            assert not [r for r in box["reports"] if r["state"] == "looping"]
            # one clip's own button: round and round that one
            box["reports"].clear()
            word("loop", "b")
            page.wait_for_timeout(1600)
            assert _now_runs(box["reports"]) == ["b"] and page.evaluate("document.getElementById('v').loop")
            assert page.evaluate(width) == 24
            # a clip the machine cannot give is passed over
            box["reports"].clear()
            box["list"] = ["a", "gone", "c"]
            word("loop", "*")
            page.wait_for_timeout(2200)
            assert _now_runs(box["reports"])[:3] == ["a", "c", "a"], box["reports"]
            assert "error" not in [r["state"] for r in box["reports"]]
            # none of them can be given: said
            box["reports"].clear()
            box["list"] = ["gone", "nope"]
            word("loop", "*")
            page.wait_for_timeout(800)
            assert box["reports"][-1]["state"] == "error"
            # a window opened on the round starts it at once
            box["reports"].clear()
            box["list"] = ["a", "b", "c"]
            page2 = browser.new_page()
            page2.route("http://127.0.0.1:9/**", route)
            page2.goto("http://127.0.0.1:9/globe/page?loop=*")
            page2.wait_for_timeout(1700)
            assert _now_runs(box["reports"])[:2] == ["a", "b"], box["reports"]
        finally:
            browser.close()


def test_the_staff_page_has_the_button_first_across_the_row(staff):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the staff page's 'วนทุกคลิป' button is NOT checked")
    loops = ["emma_tour", "fireworks_globe", "logo_inside", "mission_embassy_world", "robot_head_cute", "stars_logo_spin"]
    box = {"page": "loaded", "posts": [], "all": True}

    def state():
        return {"ok": True, "page": box["page"], "clip": True, "clip_name": "globe_launch_music_v2.mp4",
                "loops": [{"id": i, "label": globe_clip.LOOP_TH.get(i, i)} for i in loops],
                "loop": "*" if box["page"] == "looping" else None, "last_by": "staff", "all": box["all"],
                "loop_now": "fireworks_globe" if box["page"] == "looping" else None}

    def route(r):
        path = r.request.url.split("127.0.0.1:9")[1].split("?")[0]
        if path == "/globe/control":
            return r.fulfill(status=200, content_type="text/html; charset=utf-8", body=ra.GLOBE_CONTROL_PAGE)
        if path == "/globe/control/state":
            return r.fulfill(status=200, content_type="application/json", body=json.dumps(state()))
        if path == "/globe/control/do":
            box["posts"].append(json.loads(r.request.post_data))
            return r.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "done_th": "ok"}))
        return r.fulfill(status=404, body="")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            page.route("http://127.0.0.1:9/**", route)
            page.goto("http://127.0.0.1:9/globe/control")
            page.wait_for_function("document.querySelectorAll('#loops button').length === 7")
            first = page.locator("#loops button").nth(0)
            assert first.get_attribute("data-loop") == "*" and first.inner_text() == "วนทุกคลิป (ต่อกันทีละคลิป)"
            row = page.evaluate("[document.getElementById('loops').getBoundingClientRect().width,"
                                " document.querySelector('#loops button').getBoundingClientRect().width]")
            assert row[1] > row[0] * 0.9, row                                     # across the row
            assert "fireworks_globe" not in page.inner_text("#loops")              # its Thai name
            assert page.evaluate("document.documentElement.scrollWidth") <= 390
            first.click()
            page.wait_for_timeout(500)
            assert box["posts"] == [] and "แตะอีกครั้ง" in first.inner_text()
            first.click()
            page.wait_for_timeout(300)
            assert box["posts"] == [{"op": "loop", "name": "*"}]
            box["page"] = "looping"
            page.wait_for_timeout(1300)
            assert "วนทุกคลิปต่อกัน — ตอนนี้: พลุ + ลูกโลก" in page.inner_text("#now")
            assert first.inner_text() == "✓ วนทุกคลิปอยู่" and first.is_disabled()
            box.update(page="loaded", all=False)                                    # an agent with one clip: no button
            page.wait_for_timeout(1300)
            assert page.locator("#loops button[data-loop='*']").count() == 0
        finally:
            browser.close()


# ---- the robot's card 4 ---------------------------------------------------------------------------------------------

def test_the_robot_asks_for_all_by_its_word(agent, monkeypatch):  # noqa: F811
    sent = []
    fake = globe_clip._ask

    async def ask(action, args=None):
        sent.append((action, args))
        return await fake(action, args)

    monkeypatch.setattr(globe_clip, "_ask", ask)
    globe_clip.STATE.update(loops=["emma_tour", "fireworks_globe"], cycle=True)
    out = asyncio.run(globe_clip.loop("*"))
    assert out["ok"] and sent[-1] == ("globe_loop", {"name": "*"}) and agent["sound"] == ["stop"]


def test_a_laptop_before_v11_says_install_it(agent, monkeypatch):  # noqa: F811
    async def ask(action, args=None):
        return {"ok": False, "error": "no such loop", "loops": ["emma_tour"]}

    monkeypatch.setattr(globe_clip, "_ask", ask)
    globe_clip.STATE.update(loops=["emma_tour", "stars"], cycle=False)
    out = asyncio.run(globe_clip.loop("*"))
    assert out["error"] == "old_all" and "v11" in out["error_th"]
    out = asyncio.run(globe_clip.loop("emma_tour"))                     # a single clip gone: still that message
    assert out["error"] == "no_loop"


def test_card_view_offers_all_only_when_the_laptop_can(agent):  # noqa: F811
    globe_clip.STATE.update(page="looping", loops=["emma_tour", "fireworks_globe"], loop="*", loop_now="fireworks_globe",
                            reach="ok", at=time.time(), cycle=True)
    v = globe_clip.card_view()
    assert v["all"] is True and v["loop"] == "*" and v["loop_now"] == "fireworks_globe"
    globe_clip.STATE.update(cycle=False)
    assert globe_clip.card_view()["all"] is False                       # v10 and before: no button
    globe_clip.STATE.update(cycle=True, loops=["emma_tour"])
    assert globe_clip.card_view()["all"] is False                       # one clip: its own button is it
    globe_clip.STATE.update(page="loaded")
    assert globe_clip.card_view()["loop_now"] is None


def test_the_laptops_answer_says_it_can_and_which_clip_is_on(monkeypatch):
    import httpx

    from app.config import settings

    monkeypatch.setattr(settings, "globe_agent_url", "http://globe.test:8777")
    monkeypatch.setattr(settings, "globe_agent_token", "k")
    answer = {"ok": True, "page": "looping", "loops": ["emma_tour", "fireworks_globe"], "loop": "*", "cycle": True,
              "loop_now": "fireworks_globe"}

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
        assert globe_clip.STATE["cycle"] is True and globe_clip.STATE["loop_now"] == "fireworks_globe"
        answer.clear()
        answer.update(ok=False, error="no such loop", loops=["emma_tour", "fireworks_globe"])
        asyncio.run(globe_clip._ask("globe_loop"))                       # a refused press (review): the button stays
        assert globe_clip.STATE["cycle"] is True
        out = asyncio.run(globe_clip.loop("*"))                          # and a v11 refusal of * is not "install v11"
        assert out["error"] == "no_loop"
        answer.clear()
        answer.update(ok=True, page="looping", loops=["emma_tour", "fireworks_globe"], loop="*", loop_now="../x",
                      cycle="yes")                                       # nonsense: not believed
        asyncio.run(globe_clip._ask("globe_status"))
        assert globe_clip.STATE["cycle"] is False and globe_clip.STATE["loop_now"] is None
        answer.pop("cycle")
        answer.pop("loop_now")                                           # v10: no round
        asyncio.run(globe_clip._ask("globe_status"))
        assert globe_clip.STATE["cycle"] is False
    finally:
        globe_clip.reset()


def test_card_four_has_the_button_first_across_the_row(real_order, chromium):  # noqa: F811
    """Card 4's box: "วนทุกคลิป" first, across both columns, two taps -> op loop, name '*'; going, card 4 says which clip is on;
    a laptop before v11 (no `all`) shows no such button."""
    from tests.test_cards_page_fold import _doc
    from tests.test_event_order_page import Page

    loops = [{"id": "emma_tour", "label": "ทัวร์ Emma"}, {"id": "fireworks_globe", "label": "พลุ + ลูกโลก"}]
    page = Page(chromium, _doc(real_order, globe={"page": "ended", "reach": "ok", "age_s": 1, "loops": loops}), width=360,
                mode=None)
    try:
        buttons = page.page.locator("#globeLoops button")
        assert buttons.count() == 2 and page.page.locator("#globeLoops button[data-loop='*']").count() == 0
        page.redraw(_doc(real_order, globe={"page": "ended", "reach": "ok", "age_s": 1, "loops": loops, "all": True}))
        assert buttons.count() == 3 and buttons.nth(0).inner_text() == "วนทุกคลิป (ต่อกันทีละคลิป)"
        widths = page.page.evaluate("[document.getElementById('globeLoops').getBoundingClientRect().width,"
                                    " document.querySelector('#globeLoops button').getBoundingClientRect().width]")
        assert widths[1] > widths[0] * 0.9, widths
        assert page.page.evaluate("document.documentElement.scrollWidth") <= 360
        buttons.nth(0).click()
        assert "แตะอีกครั้ง" in buttons.nth(0).inner_text()
        page.page.wait_for_timeout(450)
        buttons.nth(0).click()
        page.page.wait_for_timeout(300)
        assert [b for p, b in page.sent if p == "/ceremony/globe-clip"] == [{"op": "loop", "name": "*"}]
        assert "วนทุกคลิป" in page.toast()
        page.redraw(_doc(real_order, globe={"page": "looping", "loop": "*", "loop_now": "fireworks_globe", "reach": "ok",
                                            "age_s": 1, "loops": loops, "all": True}))
        card = page.page.locator(".tile", has_text="มิกิวางมือแล้ว")
        assert "วนทุกคลิป" in card.inner_text()
        assert "ตอนนี้: พลุ + ลูกโลก" in page.text("#globeText")
        assert buttons.nth(0).inner_text() == "✓ วนทุกคลิปอยู่" and buttons.nth(0).is_disabled()
        assert not buttons.nth(2).is_disabled()                         # a single clip can still be chosen
    finally:
        page.close()
