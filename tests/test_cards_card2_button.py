"""The ceremony cards bar's "ไปจุดการ์ด 2", beside "กลับแท่น" (owner 30 Nov 2026 ~08:10: "ให้เอเจนท์เพิ่มปุ่มใกล้กลับแท่น
โดยเป็นปุ่มจุดการ์ด2 ที่จะพูดเผื่อกรณีหุ่นมันหยุดเหมือนเมื่อกี้"). That morning card 1's walk to guest 1 stopped by itself
mid-way (a board-pose glitch) and she stood short of where card 2 is spoken. What these hold down:

* the server (event_host.go_card2, POST /event/card2-point): one walk to the event file's `card2_point` -- the walk every
  spot press takes (go_spot), ending on the spot's heading, nothing said, no gesture -- with the Emma Ceremony app on
  too (where /event/go is refused `ceremony_app`); refused while anything moves or is about to (go_home's own probes,
  whichever app runs), and on the dock; with the ceremony app on it holds the order's press gate to its answer and is
  named for app/ceremony.py's re-dial (ceremony_home_run_id); the red stop stops it; a stale page's press is refused;
* the page: the button right beside "กลับแท่น" where "กลับแท่น" shows (off the dock, not while she walks) and not while a
  step of the order runs, its label whole on a phone, two taps through the page's secondTap, the right request, and
  what it got said in the server's words -- never "on her way" for a refusal or for no answer.
Nothing here moves a robot: fake walkers and a page with a fake server.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from app import event_host, event_walk
from app.config import settings
from tests.test_ceremony_cards import PAGE as PAGE_SRC, _ready, _walk, real_order  # noqa: F401 -- `real_order`: fixture
from tests.test_event_home import BUSY, DOCKS, WALKS_HOME, _ceremony_busy, _routes
from tests.test_event_host import _settle, _walker, event  # noqa: F401 -- fixtures, used by name
from tests.test_event_order_page import Page, _state, chromium  # noqa: F401 -- `chromium`: the fixture

ROOT = Path(__file__).resolve().parents[1]
CARD2 = "/event/card2-point"
SPOT = json.loads((ROOT / "data" / "events" / "floor1_event.json").read_text(encoding="utf-8"))["spots"]["card2_point"]


@pytest.fixture
def card2(event):  # noqa: F811
    """test_event_host's event file (tests/data/floor1_event_rehearsed.json, a rehearsal's copy from before 30 Nov) with
    the tracked file's card 2 spot in it, as the robot has it."""
    doc = json.loads(event.read_text(encoding="utf-8"))
    doc["spots"]["card2_point"] = dict(SPOT)
    event.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    event_host.reset()
    return event


def _card2_words(key: str) -> str:
    return dict(event_host.CEREMONY_HOME_BUSY_TH, **event_host.CARD2_BUSY_TH)[key]


def _no_voice(monkeypatch):
    """Anything that would make her speak or gesture fails the test (the button only walks)."""
    from app import robot_body

    def spoke(*a, **k):
        raise AssertionError("ไปจุดการ์ด 2 must not make her speak or gesture: %r %r" % (a, k))

    monkeypatch.setattr(event_host, "_say_line", spoke)
    monkeypatch.setattr(event_host, "_walk_line", spoke)
    monkeypatch.setattr(robot_body, "staff_request", spoke)


# ---- the server ----------------------------------------------------------------------------------------------------

def test_the_spot_is_card_1s_end_in_the_tracked_event_file():
    assert event_host.CARD2_SPOT == "card2_point"
    assert SPOT["pose"] == [-11.43, -6.82, 62] and "การ์ด 2" in SPOT["name_th"]
    # nothing of its own to say, play or light up on the way (go_spot reads these off the spot)
    assert not {"show", "meet", "catwalk", "dock", "steps", "straight"} & set(SPOT)


@pytest.mark.parametrize("ceremony", [True, False])
def test_card2_walks_to_its_spot_facing_its_heading_and_says_nothing(card2, monkeypatch, ceremony):  # noqa: F811
    from app import event_order
    from tests.ceremony_app import ceremony_on

    if ceremony:
        ceremony_on()
    _walker(monkeypatch, DOCKS)
    _no_voice(monkeypatch)
    gate = []
    spawn = event_walk._spawn

    async def spawned(route):
        gate.append(event_order.STATE["pressing"] is not None)
        return await spawn(route)

    monkeypatch.setattr(event_walk, "_spawn", spawned)
    routes = _routes(monkeypatch)
    out = asyncio.run(event_host.go_card2())
    assert out["ok"] is True and out["walk"]["ok"] is True, out
    assert out["walk"]["run"]["spot"] == "card2_point"
    assert len(routes) == 1, routes
    last = routes[0][-1]
    assert last["to"] == [-11.43, -6.82] and last["face"] == 62, routes
    # the order's gate held up to the walk's start in the ceremony (as "กลับแท่น"), neither read nor taken outside it
    assert gate == [ceremony]
    assert event_order.STATE["pressing"] is None


@pytest.mark.parametrize("what", list(BUSY))
def test_card2_in_the_ceremony_is_refused_while_anything_of_it_moves_or_is_about_to(card2, monkeypatch, what):  # noqa: F811
    from app import event_order, event_pageant
    from tests.ceremony_app import ceremony_on

    ceremony_on()
    _walker(monkeypatch, DOCKS)
    routes = _routes(monkeypatch)
    ended = []

    async def end(why):
        ended.append(why)

    monkeypatch.setattr(event_pageant, "end", end)
    kept = _ceremony_busy(what)
    pressing = event_order.STATE["pressing"]
    out = asyncio.run(event_host.go_card2())
    key = BUSY[what]
    assert out == {"ok": False, "error": "ceremony_busy", "busy": key, "error_th": _card2_words(key)}, out
    # nothing touched: no walk spawned, the walk under way not stopped, the hand not brought down, the gate as it was
    assert routes == [] and ended == []
    if isinstance(kept, event_walk.Run):
        assert kept.state == what and event_walk.STATE["run"] is kept
    assert event_order.STATE["pressing"] is pressing


@pytest.mark.parametrize("what", ["walking", "starting", "tour"])
def test_card2_outside_the_ceremony_still_never_cuts_a_walk_or_card_1(card2, monkeypatch, what):  # noqa: F811
    _walker(monkeypatch, DOCKS)
    routes = _routes(monkeypatch)
    kept = _ceremony_busy(what)
    out = asyncio.run(event_host.go_card2())
    assert out["ok"] is False and out["error"] == "ceremony_busy" and out["busy"] == BUSY[what], out
    assert routes == []
    if isinstance(kept, event_walk.Run):
        assert kept.state == what and event_walk.STATE["run"] is kept


def test_card2_words_name_this_button_not_the_walk_home():
    for key in ("drive", "unknown"):
        assert "การ์ด 2" in _card2_words(key) and "กลับแท่น" not in _card2_words(key)


@pytest.mark.parametrize("ceremony", [True, False])
def test_card2_on_the_dock_is_refused_and_moves_nothing(card2, monkeypatch, ceremony):  # noqa: F811
    from tests.ceremony_app import ceremony_on

    if ceremony:
        ceremony_on()
    _walker(monkeypatch, DOCKS)
    routes = _routes(monkeypatch)
    monkeypatch.setattr(event_walk, "health_view",
                        lambda: {"known": True, "board": True, "docking": "on_dock", "low_battery": False})
    out = asyncio.run(event_host.go_card2())
    assert out == {"ok": False, "error": "on_dock", "error_th": event_host.CARD2_ON_DOCK_TH}, out
    assert routes == []
    # off the dock: it walks
    monkeypatch.setattr(event_walk, "health_view",
                        lambda: {"known": True, "board": True, "docking": "not_on_dock", "low_battery": False})
    assert asyncio.run(event_host.go_card2())["ok"] is True and len(routes) == 1


def test_the_red_stop_stops_the_walk_to_card2(card2, monkeypatch):  # noqa: F811
    from tests.ceremony_app import ceremony_on

    ceremony_on()
    _walker(monkeypatch, WALKS_HOME)

    async def go():
        out = await event_host.go_card2()
        assert out["ok"], out
        run = event_walk.current()
        assert run is not None and run.spot == "card2_point" and run.state in ("starting", "walking")
        stopped = await event_host.stop()                # the red stop's own part (/event/stop)
        assert await _settle(lambda: not event_walk.walking())
        return stopped, run

    stopped, run = asyncio.run(go())
    assert stopped["stopped"] is True and run.state == "stopped", (stopped, run.state)


def test_the_walk_to_card2_in_the_ceremony_is_named_while_it_walks(card2, monkeypatch):  # noqa: F811
    """A ceremony call that re-dials mid-walk (app/ceremony.py `_quiet_the_event`) must not stop it as the Event's:
    ceremony_home_run_id names it from the moment it exists to its end, as the walk home."""
    from app import ceremony
    from tests.ceremony_app import ceremony_on

    ceremony_on()
    _walker(monkeypatch, WALKS_HOME)
    start = event_walk.start
    inside = []

    async def started(*a, **k):
        out = await start(*a, **k)
        inside.append(event_host.ceremony_home_run_id())  # go_card2 has not answered yet
        return out

    monkeypatch.setattr(event_walk, "start", started)

    async def go():
        out = await event_host.go_card2()
        rid = out["walk"]["run"]["id"]
        during = event_host.ceremony_home_run_id()
        ours = ceremony._ceremony_walk(event_walk.current())
        await event_walk.stop("staff")
        assert await _settle(lambda: not event_walk.walking())
        return rid, during, ours, event_host.ceremony_home_run_id()

    rid, during, ours, after = asyncio.run(go())
    assert inside == [rid] and during == rid and ours is True and after is None, (inside, rid, during, ours, after)


def test_the_endpoint_walks_in_the_ceremony_where_the_spot_list_is_refused(card2, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from app import event_control_server as server
    from tests.ceremony_app import ceremony_off, ceremony_on

    walked = []

    async def go_spot(spot_id, *, stops_seen=None, **k):
        walked.append(spot_id)
        return {"ok": True, "walk": {"ok": True, "run": {"id": "r", "spot": spot_id}}}

    monkeypatch.setattr(event_host, "go_spot", go_spot)
    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    ceremony_on()
    with TestClient(server.app) as client:
        client.get("/ceremony-control?key=staff-secret")
        doc = client.post(CARD2, json={"seen": time.time()}).json()
        assert doc["ok"] is True and walked == ["card2_point"], doc
        # the Event page's spot list stays the Event's in the ceremony: unchanged
        assert client.post("/event/go", json={"spot": "card2_point"}).json()["error"] == "ceremony_app"
        assert walked == ["card2_point"]
        # a page whose last state is old (a POST stuck in a stalled Wi-Fi): nothing walks
        doc = client.post(CARD2, json={"seen": time.time() - 60}).json()
        assert doc["error"] == "stale_page" and walked == ["card2_point"], doc
        # busy: the server's words reach the phone as they are
        _ceremony_busy("pageant")
        doc = client.post(CARD2, json={}).json()
        assert doc == {"ok": False, "error": "ceremony_busy", "busy": "pageant",
                       "error_th": _card2_words("pageant")} and walked == ["card2_point"], doc
        from app import event_pageant

        event_pageant.STATE.update(on=False)
        ceremony_off()
        doc = client.post(CARD2, json={}).json()                             # out of the ceremony: walks too
        assert doc["ok"] is True and walked == ["card2_point", "card2_point"], doc


def test_the_endpoint_is_the_hosts():
    src = (ROOT / "app" / "event_control_server.py").read_text(encoding="utf-8")
    block = src[src.index('@app.post("/event/card2-point")'):]
    block = block[:block.index("\n\n\n")]
    assert "event_host.go_card2(stops_seen=seen)" in block and "event_walk.unless_stopped(seen, " in block
    assert "_ceremony_on()" not in block and "ceremony_refusal" not in block        # the ceremony is go_card2's to judge


# ---- the page --------------------------------------------------------------------------------------------------------

def _off_dock(order, **walk_kw) -> dict:
    return _state(_ready(order), walk=_walk(**walk_kw))


def _box(page, sel: str) -> dict:
    return page.page.locator(sel).bounding_box()


@pytest.mark.parametrize("width", [320, 360, 412])
def test_the_button_sits_beside_home_and_its_label_is_whole(real_order, chromium, width):  # noqa: F811
    page = Page(chromium, _off_dock(real_order), width=width, mode=None)
    try:
        page.page.wait_for_timeout(300)
        assert page.visible("#cardsHome") and page.visible("#cardsCard2")
        assert page.text("#cardsCard2Top") == "ไปจุดการ์ด 2"
        # right after "กลับแท่น" in the bar, on its row, over the red stop
        assert page.page.evaluate("document.getElementById('cardsHome').nextElementSibling.id") == "cardsCard2"
        home, card2, stop = _box(page, "#cardsHome"), _box(page, "#cardsCard2"), _box(page, "#stopBtn")
        assert card2["y"] == home["y"] and card2["x"] > home["x"] + home["width"] - 1
        assert card2["y"] + card2["height"] <= stop["y"] and card2["height"] >= 48
        colour = "getComputedStyle(document.getElementById('%s')).backgroundColor"
        assert page.page.evaluate(colour % "cardsCard2") != page.page.evaluate(colour % "stopBtn")
        # no label of the bar cut at a phone's width (26 Nov review: "กลั…" / "บัง…")
        cut = page.page.evaluate("""() => Array.from(document.querySelectorAll('#cardsBar .nb1'))
            .filter(e => e.offsetParent).filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.id)""")
        assert cut == [], cut
        assert page.page.evaluate("document.documentElement.scrollWidth") <= width
        assert page.sent == []
    finally:
        page.close()


def test_the_button_shows_where_home_shows_and_not_while_a_step_runs(real_order, chromium):  # noqa: F811
    page = Page(chromium, _off_dock(real_order), mode=None)
    try:
        assert page.visible("#cardsCard2")
        page.redraw(_state(_ready(real_order), walk=_walk("on_dock")))                       # on the dock
        assert page.page.locator("#cardsCard2").is_hidden() and page.page.locator("#cardsHome").is_hidden()
        run = {"state": "walking", "name": "แขก 1", "elapsed_s": 3, "tail": [], "held": False}
        page.redraw(_state(_ready(real_order), walk=_walk(run=run)))                          # she walks
        assert page.page.locator("#cardsCard2").is_hidden()
        stopped = dict(run, state="stopped", reason_th="หยุดเอง")
        page.redraw(_state(_ready(real_order), walk=_walk(known=False, run=stopped)))        # stopped short
        assert page.visible("#cardsCard2") and page.visible("#cardsHome")
        o = _ready(real_order)
        o["running"] = list(o["next"])                                                        # a step of the order runs
        page.redraw(_state(o, walk=_walk()))
        assert page.page.locator("#cardsCard2").is_hidden()
        assert page.sent == []
    finally:
        page.close()


def test_the_button_takes_two_taps_and_sends_the_walk_to_card2(real_order, chromium):  # noqa: F811
    page = Page(chromium, _off_dock(real_order), mode=None)
    try:
        page.posts[CARD2] = {"ok": True, "walk": {"ok": True, "run": {"id": "r1", "name": "หน้ากล่อง จุดพูดการ์ด 2"}}}
        page.page.click("#cardsCard2")
        page.page.wait_for_timeout(150)
        assert page.sent == [] and "confirm" in page.page.locator("#cardsCard2").get_attribute("class")
        assert page.text("#cardsCard2Top") == "แตะอีกครั้ง" and "จุดพูดการ์ด 2" in page.text("#cardsCard2Sub")
        page.page.click("#cardsCard2")                                   # a double tap is not a second thought
        page.page.wait_for_timeout(150)
        assert page.sent == []
        page.page.wait_for_timeout(400)
        page.page.click("#cardsCard2")
        page.page.wait_for_function("!document.getElementById('cardsBarNote').hidden")
        assert page.sent == [(CARD2, {})], page.sent
        assert isinstance(page.seen[-1], (int, float))                    # the state the press was made on
        assert "หุ่นกำลังเดินไปจุดการ์ด 2" in page.text("#cardsBarNote")
        assert "ok" in page.page.locator("#cardsBarNote").get_attribute("class").split()
        # "กลับแท่น" was not pressed by it, and its own arming is its own
        assert all(path != "/event/home" for path, _ in page.sent)
        # the arming lapses by itself
        page.page.click("#cardsCard2")
        page.page.wait_for_timeout(4400)
        assert page.text("#cardsCard2Top") == "ไปจุดการ์ด 2"
        page.page.click("#cardsCard2")
        page.page.wait_for_timeout(200)
        assert len(page.sent) == 1
    finally:
        page.close()


def test_a_refused_or_unanswered_press_is_said_never_as_on_her_way(real_order, chromium):  # noqa: F811
    page = Page(chromium, _off_dock(real_order), mode=None)
    try:
        def two_taps():
            page.page.click("#cardsCard2")
            page.page.wait_for_timeout(500)
            page.page.click("#cardsCard2")

        page.posts[CARD2] = {"ok": False, "error": "ceremony_busy", "busy": "line", "error_th": _card2_words("line")}
        two_taps()
        page.page.wait_for_function("!document.getElementById('cardsBarNote').hidden")
        note = page.text("#cardsBarNote")
        assert note == "ไปจุดการ์ด 2 ไม่ได้: " + _card2_words("line"), note
        assert "ok" not in page.page.locator("#cardsBarNote").get_attribute("class").split()
        # the walk refused at its own gate: its words
        page.posts[CARD2] = {"ok": False, "walk": {"ok": False, "error": "pose_busy",
                                                    "error_th": event_walk.REASONS_TH["pose_busy"]},
                             "error": "pose_busy", "error_th": event_walk.REASONS_TH["pose_busy"]}
        two_taps()
        page.page.wait_for_function("document.getElementById('cardsBarNote').innerText.indexOf('เลเซอร์') >= 0")
        assert page.text("#cardsBarNote") == "ไปจุดการ์ด 2 ไม่ได้: " + event_walk.REASONS_TH["pose_busy"]
        # no answer at all (the Wi-Fi): unknown, never "on her way"
        page.posts[CARD2] = "abort"
        two_taps()
        page.page.wait_for_function("document.getElementById('cardsBarNote').innerText.indexOf('ไม่รู้ผล') >= 0")
        assert "กำลังเดิน" not in page.text("#cardsBarNote")
        assert [path for path, _ in page.sent] == [CARD2, CARD2, CARD2]
        assert page.text("#cardsCard2Top") == "ไปจุดการ์ด 2"
    finally:
        page.close()


def test_the_button_in_the_source():
    bar = PAGE_SRC[PAGE_SRC.index("// ---- the cards view's own two"):PAGE_SRC.index("// ---- \"ตอบสด\"")]
    assert "if (!secondTap('card2'))" in bar
    assert "post('/event/card2-point', " in bar and "seen: state.server_time" in bar
    for gone in ("ARM_MS", "Date.now() - ", "armedAt"):                 # no arming of its own
        assert gone not in bar, gone
    render = PAGE_SRC[PAGE_SRC.index("  function renderCardsBar(s) {"):]
    render = render[:render.index("\n  }\n")]
    assert "standsOffDock(s.walk)" in render.split("c2.hidden = ")[1].split(";")[0]
