""""เริ่มต้นใหม่" on the ceremony's cards page (owner 27 Nov 2026, the first rehearsal: "จะกดซ้อมอีกรอบไม่ได้ แก้ด้วย", then
"ให้เอเจนท์ไปทำปุ่ม เริ่มต้นใหม่").

After one whole run the order was `finished` and no card took a press; the reset that existed sat behind a link to a
<details> the cards view hides, and it left card 2 paused "closing" (its next press RESUMED the old round's memory).
POST /ceremony/restart (app/ceremony_restart.py) is the new round. What these hold down:

* a finished order goes back to card 1, card 2 is OFF and cleared (its next press is a fresh start, not a resume), and
  the last round's per-round memory goes -- card 1's view and its note on disk, its curtain mark, card 3's meet, the
  order's gen-keyed lights/curtains/opener marks;
* the room's facts stay: the box latch, card 1's map reading, the red stops' count, the globe laptop's word, what the
  hall screen shows;
* refused (nothing touched) while anything moves or runs: a walk, card 1's run, the hand drive, a running step, a press
  on its way, her line still heard, the hand up, a body moving;
* the gate is asked before its own `_back_to_script` (inside, its own script press would refuse it);
* bookkeeping only: no walk, no gesture, no line, no light, no curtain, no film, no app opened;
* what staff still do before card 1 (`todo_th`), from /ceremony/state's own pieces -- the robot back in the box ("กลับแท่น"),
  then card 1 twice; the dock pose only when the pose is lost or bad; never the Event page's "หุ่นอยู่ในกล่องแล้ว";
* the page: a visible button under the cards in every way of pressing, and one in the end banner -- two taps through the
  page's own secondTap, sent once to /ceremony/restart, its to-do lines under it until something is pressed after.

Without Playwright/Chromium the browser tests skip (tests.test_event_order_page's fixture says what is NOT checked).
"""
from __future__ import annotations

import asyncio
import copy
import time
from pathlib import Path

import pytest

from app import ceremony_restart
from app.config import settings
from tests.test_ceremony_cards import real_order  # noqa: F401 -- `real_order`: the fixture
from tests.test_event_order_page import Page, _mark, _state, chromium  # noqa: F401 -- `chromium`: the fixture

ROOT = Path(__file__).resolve().parents[1]
#: The page under test (a module name of its own: the mutation checks swap it in memory)
HTML = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
CEREMONY = ROOT / "data" / "ceremony" / "floor1_ceremony.json"
EVENT = ROOT / "tests" / "data" / "floor1_event_rehearsed.json"
RESTART = "/ceremony/restart"


# ---- the server ------------------------------------------------------------------------------------------------------

@pytest.fixture
def srv(monkeypatch):
    """The real staff server over the tracked ceremony file (card 2 in it: CEREMONY_FOLLOW_HOST on), the ceremony app's
    call up. Nothing pressed."""
    from fastapi.testclient import TestClient

    from app import event_control_server, event_cues, event_host, event_order, event_script, event_tour
    from tests.ceremony_app import ceremony_on

    monkeypatch.setattr(settings, "ceremony_file", str(CEREMONY))
    monkeypatch.setattr(settings, "event_file", str(EVENT))
    monkeypatch.setattr(settings, "ceremony_follow_host", True)
    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    monkeypatch.setattr(event_cues, "_live_call", lambda: object())

    async def context(scene_id):                     # the room screen's debut and the recorded line: not this test's
        return {"reveal": (True, None), "line": "ok", "warnings": []}

    monkeypatch.setattr(event_tour, "ceremony_context", context)
    mods = (event_host, event_script, event_cues, event_order)
    for mod in mods:
        mod.reset()
    monkeypatch.setitem(ceremony_restart.LAST, "at", None)
    ceremony_on()
    client = TestClient(event_control_server.app)
    client.get("/ceremony-control?key=staff-secret")
    yield client
    client.close()
    for mod in mods:
        mod.reset()


def _finish() -> list:
    """The order as the rehearsal left it: every step done, `last` on the hand-over -- `finished`."""
    from app import event_order

    scenes = event_order._scenes()
    flat = event_order._flat(scenes)
    for n, i in flat:
        event_order.STATE["marks"][event_order._key(n, i)] = {
            "state": "done", "at": time.time() - 100, "since": time.monotonic() - 100, "at_step": (n, i), "error_th": None}
    event_order.STATE.update(last=flat[-1], restored=True)
    return flat


def _card_two_closed() -> None:
    """Card 2 as the rehearsal left it: on, paused "closing" after the thank-you, with the round's memory."""
    from app import ceremony, ceremony_follow

    ceremony_follow.STATE.update(on=True, paused="closing", since=time.time() - 600, session=ceremony.STATE["session"],
                                 joke_done={(2, 5)}, closing_resumed=123.0, redials=2)
    ceremony_follow.STATE["auto_skipped"].add((5, 7))


def _last_round(monkeypatch) -> dict:
    """The per-round memory one run leaves, and the room's facts beside it. Returns the facts as they were."""
    from app import card1_ready, event_box, event_host, event_order, event_tour, face_mirror, globe_clip

    gen = event_order.STATE["gen"]
    event_order.LIGHTS_RAN["s08_l06"] = (gen, "done")
    event_order.CURTAINS_RAN["s08_l14"] = (gen, "sent")
    event_order.STATE["opener_gen"] = gen
    event_order.STATE["stops"] = 7
    event_tour.STATE.update(seq=5, scene="opening", owner="ceremony", phase="settling", ended="done",
                            ended_at=time.time() - 300, plan=[], opening=[{"key": "wave", "state": "done"}])
    event_tour._note()
    event_tour._CURTAIN["failed_at"] = time.monotonic()
    event_host._MEET_DONE.update(spot="counter", at=time.time() - 200, run="r9", onward="r10")
    # the room: she walked out of the box (single use), card 1's map read, the globe played, the hall's logo
    event_box.arm("ceremony_tick")
    assert event_box.press("opening", 1.0)
    event_box.outcome("out")
    monkeypatch.setitem(card1_ready.STATE, "result", {"ok": True, "why": None, "q": 81, "at_m": 1.0})
    monkeypatch.setitem(globe_clip.STATE, "played_at", 12.0)
    monkeypatch.setitem(globe_clip.STATE, "page", "ended")
    monkeypatch.setitem(face_mirror._state, "logo", True)
    return {"box": dict(event_box.STATE), "card1": dict(card1_ready.STATE["result"]),
            "globe": (globe_clip.STATE["played_at"], globe_clip.STATE["page"]), "logo": face_mirror._state["logo"],
            "stops": 7}


def _facts() -> dict:
    from app import card1_ready, event_box, event_order, face_mirror, globe_clip

    event_box._load()
    return {"box": dict(event_box.STATE), "card1": dict(card1_ready.STATE["result"]),
            "globe": (globe_clip.STATE["played_at"], globe_clip.STATE["page"]), "logo": face_mirror._state["logo"],
            "stops": event_order.STATE["stops"]}


def test_a_finished_order_restarts_at_card_one_and_card_two_starts_fresh(srv, monkeypatch):
    from app import ceremony_follow, event_host, event_order, event_tour

    flat = _finish()
    _card_two_closed()
    facts = _last_round(monkeypatch)
    before = srv.get("/ceremony/state").json()["order"]
    assert before["finished"] is True and before["next"] is None           # the rehearsal's state: no card takes a press
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is True and r["restarted"] is True, r
    assert r["reset"]["follow"] == "paused:closing" and r["reset"]["order"] is True
    assert isinstance(r["at"], float) and r["todo_th"][-1] == ceremony_restart.CARD_ONE_TH
    # the order: back at its first step, nothing marked, the end not said
    after = srv.get("/ceremony/state").json()["order"]
    assert after["finished"] is False and after["last"] is None and after["next"] == list(flat[0])
    assert all(st["mark"] is None for sc in after["scenes"] for st in sc["steps"])
    assert event_order.STATE["marks"] == {}
    # card 2: off and cleared -- its next press is a fresh start, never a resume of the last round
    st = ceremony_follow.STATE
    assert st["on"] is False and st["paused"] is None and st["session"] is None
    assert st["joke_done"] is None and st["auto_skipped"] == set() and st["closing_resumed"] == 0.0
    started = asyncio.run(ceremony_follow.start(by="order"))
    assert started == {"ok": True, "follow": "on"}, started
    ceremony_follow.stop("test")
    # the last round's memory
    assert event_order.LIGHTS_RAN == {} and event_order.CURTAINS_RAN == {} and "opener_gen" not in event_order.STATE
    assert event_tour.view() is None and not event_tour._path().exists()
    assert event_tour._CURTAIN["failed_at"] is None and event_host._MEET_DONE == {}
    # ...and the room's facts, untouched
    assert _facts() == facts


def test_the_order_reset_alone_left_card_two_paused_which_this_does_not(srv):
    """Why the order's own reset was not enough (the rehearsal's card 2): it leaves follow on and paused, and the next
    press of card 2 resumes the old round."""
    from app import ceremony_follow

    _finish()
    _card_two_closed()
    # (review 27 Nov evening: the old reset now refuses under card 2 and points at the restart -- it used to reset the
    # order under it, the card left on and paused "closing", its next press a resume of the old round)
    r = srv.post("/ceremony/order/reset", json={}).json()
    assert r["ok"] is False and r["error"] == "card2_on"
    assert ceremony_follow.STATE["on"] is True and ceremony_follow.STATE["paused"] == "closing"
    assert srv.post(RESTART, json={}).json()["ok"] is True
    assert ceremony_follow.STATE["on"] is False and ceremony_follow.STATE["paused"] is None


#: What makes it refuse -> how to stand it in (the module and name patched to say so), and the `busy` it answers.
BUSY = {
    "walking": ("event_walk", "walking", "walking"),
    "tour": ("event_tour", "active", "tour"),
    "drive": ("event_drive", "active", "drive"),
    "line_heard": ("event_cues", "line_audible", "line"),
    "pageant": ("event_pageant", "active", "pageant"),
    # (focus itself, not event_host.robot_moving -- that one reads a failing probe as "still", review 27 Nov)
    "body_moving": ("focus", "_robot_moving", "moving"),
    "base_moving": ("robot_face_link", "server_walking", "moving"),
    "box_walk_out": ("event_box", "pending", "box"),
}


@pytest.mark.parametrize("case", sorted(BUSY))
def test_refused_while_anything_moves_or_runs_and_nothing_is_touched(srv, monkeypatch, case):
    import importlib

    from app import ceremony_follow, event_order

    module, name, busy = BUSY[case]
    _finish()
    _card_two_closed()
    marks = copy.deepcopy(event_order.STATE["marks"])
    monkeypatch.setattr(importlib.import_module("app." + module), name, lambda *a, **k: True)
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is False and r["error"] == "busy" and r["busy"] == busy, r
    assert r["error_th"] and any("฀" <= ch <= "๿" for ch in r["error_th"]), r        # said, in Thai
    assert "todo_th" not in r
    assert event_order.STATE["marks"] == marks and event_order.STATE["last"] is not None       # the order as it was
    assert ceremony_follow.STATE["on"] is True and ceremony_follow.STATE["paused"] == "closing"


@pytest.mark.parametrize("how", ["running_step", "press_on_its_way"])
def test_refused_while_a_step_of_the_order_runs_or_is_being_pressed(srv, monkeypatch, how):
    from app import event_order

    _finish()
    scenes = event_order._scenes()
    n, i = event_order._flat(scenes)[3]
    if how == "running_step":
        monkeypatch.setattr(event_order, "_settle", lambda scenes: None)      # (its path still says it runs)
        event_order.STATE["marks"][event_order._key(n, i)]["state"] = "running"
    else:
        monkeypatch.setitem(event_order.STATE, "pressing", object())
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is False and r["busy"] in ("order_running", "order_pressing"), r
    assert event_order.STATE["last"] is not None


def test_a_probe_that_raises_refuses(srv, monkeypatch):
    from app import event_walk

    def broken():
        raise RuntimeError("board gone")

    _finish()
    monkeypatch.setattr(event_walk, "walking", broken)
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is False and r["busy"] == "unknown" and r["error_th"] == ceremony_restart.BUSY_TH["unknown"]


#: Everything that would move her, switch the room, play or open something -- none of it runs on a restart.
ACTIONS = [("event_walk", "start"), ("event_walk", "stop"), ("event_walk", "set_dock_pose"), ("event_host", "go_spot"),
           ("event_host", "dock_pose"), ("event_host", "big_screen"), ("event_host", "play_clip"),
           ("event_host", "start_scene"), ("event_tour", "lights_now"), ("event_tour", "lights_moment"),
           ("event_tour", "curtains_now"), ("venue_devices", "run"), ("event_cues", "play"), ("event_cues", "play_line"),
           ("robot_body", "staff_request"), ("robot_face_link", "request"), ("globe_clip", "play"),
           ("globe_clip", "ready"), ("ceremony", "handoff"), ("ceremony", "open_ceremony_app"),
           ("ceremony_reveal", "start"), ("ceremony_reveal", "abort")]


def test_bookkeeping_only_nothing_moves_switches_plays_or_opens(srv, monkeypatch):
    import importlib

    called = []
    for module, name in ACTIONS:
        mod = importlib.import_module("app." + module)
        assert callable(getattr(mod, name)), (module, name)

        def fake(*a, _n=module + "." + name, **k):
            called.append(_n)
            raise AssertionError(_n)

        monkeypatch.setattr(mod, name, fake)
    _finish()
    _card_two_closed()
    assert srv.post(RESTART, json={}).json()["ok"] is True
    assert called == []


def test_with_the_ceremony_app_off_after_the_hand_over_it_restarts_and_says_open_it(srv):
    """The rehearsal's own case: the hand-over (10.3) opened Emma Event -- the restart is bookkeeping, it goes; its first
    line is the app."""
    from tests.ceremony_app import ceremony_off

    _finish()
    ceremony_off()
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is True, r
    assert r["todo_th"][0] == ceremony_restart.APP_TH and r["todo_th"][-1] == ceremony_restart.CARD_ONE_TH


# ---- what staff still do before card 1 ------------------------------------------------------------------------------

def _health(**kw) -> dict:
    base = {"known": True, "board": True, "battery": 80, "charging": True, "q": 81, "lost": False,
            "low_battery": False, "docking": "on_dock"}
    return dict(base, **kw)


def _todo_state(order: dict, *, app=True, health=None, place=None, tick_why=None, link=None, lights=None) -> dict:
    o = copy.deepcopy(order)
    for sc in o["scenes"]:
        for st in sc["steps"]:
            if st.get("in_box"):
                st.update(ready=tick_why is None, why_th=tick_why)
            if st.get("do") == "opening":
                st["opening"] = dict(st.get("opening") or {}, place_th=place)
    doc = {"mode": {"ceremony_app": app}, "walk": {"health": health if health is not None else _health()}, "order": o,
           "screen_link": link if link is not None else {"connected": True, "count": 1, "can_open": True,
                                                            "staff_open": False, "debut": {"ok": True, "code": None}}}
    if lights is not None:
        doc["lights"] = lights
    return doc


def test_the_to_do_lines_are_the_pages_own_state(real_order):  # noqa: F811
    todo = ceremony_restart.todo_th
    ready = todo(_todo_state(real_order))
    assert ready == [ceremony_restart.CARD_ONE_TH]                       # in the box on its dock, all well: card 1 alone
    # the app first: what staff fix first
    assert todo(_todo_state(real_order, app=False))[0] == ceremony_restart.APP_TH
    # off the dock: back in the box -- "กลับแท่น" walks her into the box dock -- then card 1 twice
    off = todo(_todo_state(real_order, health=_health(docking="not_on_dock", charging=False)))
    assert off == [ceremony_restart.OFF_DOCK_TH, ceremony_restart.CARD_ONE_TH]
    assert "กลับแท่น" in off[0]
    # the board not read: look yourself
    assert todo(_todo_state(real_order, health={"known": False}))[0] == ceremony_restart.BOX_UNSURE_TH
    # the dock pose only when the pose is lost or bad: Q low...
    lost = todo(_todo_state(real_order, health=_health(q=30, lost=True)))
    assert lost[0] == ceremony_restart.LOST_TH % 30 and "ตั้งตำแหน่งที่แท่น" in lost[0]
    # ...or card 1's own gate (card1_ready's words, `place_th`) -- its words, once, not the board's line as well
    place = "บอร์ดไม่แน่ใจตำแหน่ง (Q 30 ต้องได้ 40) — เข็นหุ่นเข้าแท่นแล้วกด 'ตั้งตำแหน่งที่แท่น'"
    held = todo(_todo_state(real_order, health=_health(q=30, lost=True), place=place))
    assert held == [ceremony_restart.PLACE_TH % place, ceremony_restart.CARD_ONE_TH]
    # not on the dock, not charging: never a word of the dock pose (it does not hold card 1)
    assert not any("ตั้งตำแหน่ง" in line for line in off)
    # partly out of the box: the tick's own refusal
    partial = "หุ่นออกจากกล่องไปบางส่วนแล้ว"
    assert ceremony_restart.TICK_TH % partial in todo(_todo_state(real_order, tick_why=partial))
    # the big screen: not connected (+ its button only where the page shows one), or the debut not ready
    no_screen = {"connected": False, "count": 0, "can_open": True, "staff_open": False}
    assert ceremony_restart.SCREEN_TH in todo(_todo_state(real_order, link=no_screen))
    can = todo(_todo_state(real_order, link=dict(no_screen, staff_open=True)))
    assert ceremony_restart.SCREEN_TH + ceremony_restart.SCREEN_OPEN_TH in can
    debut = {"connected": True, "count": 1, "debut": {"ok": False, "code": "silent", "why_th": "ไม่มีเสียงเปิดตัว"}}
    assert ceremony_restart.DEBUT_TH % "ไม่มีเสียงเปิดตัว" in todo(_todo_state(real_order, link=debut))
    # the lobby dark from the last round: a suggestion, the page's own button (the restart never switches them)
    dark = {"switches": [{"name_th": "เคาน์เตอร์", "state": "off"}, {"name_th": "รอบๆ", "state": "on"}]}
    assert ceremony_restart.LIGHTS_TH in todo(_todo_state(real_order, lights=dark))
    assert ceremony_restart.LIGHTS_TH not in todo(_todo_state(real_order, lights={"switches": [{"state": "on"}]}))
    # never the Event page's "หุ่นอยู่ในกล่องแล้ว": card 1's tile takes the tick as its first tap
    every = off + lost + held + can + todo(_todo_state(real_order, app=False, health={"known": False}))
    assert not any("หุ่นอยู่ในกล่องแล้ว'" in line or "'หุ่นอยู่ในกล่องแล้ว" in line for line in every)
    assert all(line.strip() for line in every)


def test_an_order_with_no_card_one_says_so():
    assert ceremony_restart.todo_th({"order": {"scenes": []}}) == [ceremony_restart.NO_CARD_ONE_TH]
    assert ceremony_restart.todo_th({}) == [ceremony_restart.NO_CARD_ONE_TH]


# ---- the page --------------------------------------------------------------------------------------------------------

def _finished(order: dict, *, at=None) -> dict:
    """The real order, every step done (`at` = the marks' time), the end said."""
    o = copy.deepcopy(order)
    flat = []
    for sc in o["scenes"]:
        for st in sc["steps"]:
            st.update(ready=True, why_th=None, mark=_mark("done", at=at))
            flat.append([sc["n"], st["i"]])
    o.update(next=None, last=flat[-1], running=None, finished=True, live=None)
    return o


def _fresh(order: dict) -> dict:
    o = copy.deepcopy(order)
    for sc in o["scenes"]:
        for st in sc["steps"]:
            st.update(ready=True, why_th=None, mark=None)
    first = o["scenes"][0]
    o.update(next=[first["n"], first["steps"][0]["i"]], last=None, running=None, finished=False, live=None)
    return o


TODO = [ceremony_restart.OFF_DOCK_TH, ceremony_restart.CARD_ONE_TH]


def _restarted(at: float) -> dict:
    return {"ok": True, "restarted": True, "at": at, "reset": {"follow": "paused:closing", "order": True},
            "todo_th": TODO}


def _two_taps(page, sel: str):
    page.page.click(sel)
    page.page.wait_for_timeout(500)                     # past ARM_MIN_MS: a second thought, not a double tap
    page.page.click(sel)


@pytest.mark.parametrize("sel", ["#restartBtn", "#orderEndRestart"])
def test_a_finished_order_offers_it_in_the_end_banner_and_under_the_cards_two_taps(real_order, chromium, sel):  # noqa: F811
    page = Page(chromium, _state(_finished(real_order)), html=HTML, mode="cards")
    try:
        assert page.visible("#restartBox") and page.visible("#restartBtn")
        assert page.visible("#orderEnd") and page.visible("#orderEndRestart")
        assert "เริ่มต้นใหม่" in page.text("#orderEndRestart") and "แตะสองครั้ง" in page.text("#restartBtn")
        # not in a <details>: nothing to open first
        assert page.page.evaluate("!document.getElementById('restartBtn').closest('details')")
        assert page.page.evaluate("!document.getElementById('orderEndRestart').closest('details')")
        page.posts[RESTART] = _restarted(time.time())
        page.page.click(sel)
        assert page.sent == []                                            # one tap arms it, sends nothing
        assert "แตะอีกครั้ง" in page.text(sel)
        page.page.wait_for_timeout(500)
        page.page.click(sel)
        page.page.wait_for_function("document.getElementById('restartTodo').children.length > 0")
        assert page.sent == [(RESTART, {})]
        assert [t.strip() for t in page.page.locator("#restartTodo li").all_inner_texts()] == TODO
        assert "เริ่มต้นใหม่แล้ว" in page.text("#restartNote")
        assert "เริ่มต้นใหม่แล้ว" in page.toast()
    finally:
        page.close()


def test_a_double_tap_is_not_a_second_thought(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_finished(real_order)), html=HTML, mode="cards")
    try:
        page.page.click("#restartBtn")
        page.page.wait_for_timeout(60)
        page.page.click("#restartBtn")
        page.page.wait_for_timeout(300)
        assert page.sent == []
    finally:
        page.close()


def test_a_refusal_is_said_in_the_servers_words(real_order, chromium):  # noqa: F811
    why = "หุ่นกำลังเดินอยู่ — รอให้จบหรือกดหยุดก่อน"
    page = Page(chromium, _state(_finished(real_order)), html=HTML, mode="cards")
    try:
        page.posts[RESTART] = {"ok": False, "error": "busy", "busy": "walking", "error_th": why}
        _two_taps(page, "#restartBtn")
        page.page.wait_for_function("!document.getElementById('restartNote').hidden")
        assert page.text("#restartNote") == "เริ่มต้นใหม่ ไม่ได้: " + why
        assert page.page.locator("#restartTodo").is_hidden()
    finally:
        page.close()


def test_its_lines_stay_until_something_is_pressed_after_it(real_order, chromium):  # noqa: F811
    at = time.time()
    page = Page(chromium, _state(_finished(real_order, at=at - 600)), html=HTML, mode="cards")
    try:
        page.posts[RESTART] = _restarted(at)
        _two_taps(page, "#restartBtn")
        page.page.wait_for_function("document.getElementById('restartTodo').children.length > 0")
        page.redraw(_state(_fresh(real_order)))                          # the order back at card 1: the lines stay
        assert page.visible("#restartTodo")
        assert page.page.locator("#orderEnd").is_hidden()                 # (the end banner goes with the end)
        o = _fresh(real_order)
        o["scenes"][0]["steps"][0]["mark"] = _mark("done", at=at + 30)    # card 1's tick pressed after it
        page.redraw(_state(o))
        assert page.page.locator("#restartTodo").is_hidden() and page.page.locator("#restartNote").is_hidden()
    finally:
        page.close()


@pytest.mark.parametrize("mode", ["cards", "manual", "order"])
def test_the_button_is_there_in_every_way_of_pressing_and_only_with_an_order(real_order, chromium, mode):  # noqa: F811
    page = Page(chromium, _state(_fresh(real_order)), html=HTML, mode=mode)
    try:
        assert page.visible("#restartBtn")
        assert "การ์ด 1" in page.text("#restartSub")
        page.redraw(_state(None))
        assert page.page.locator("#restartBox").is_hidden()
    finally:
        page.close()


def test_part_way_through_it_warns_before_the_press(real_order, chromium):  # noqa: F811
    o = _fresh(real_order)
    o["scenes"][0]["steps"][0]["mark"] = _mark("done")
    o["last"] = [o["scenes"][0]["n"], o["scenes"][0]["steps"][0]["i"]]
    page = Page(chromium, _state(o), html=HTML, mode="cards")
    try:
        assert page.text("#restartSub").startswith("⚠ พิธียังไม่จบ")
    finally:
        page.close()


def test_in_the_cards_view_the_old_link_that_led_nowhere_is_gone_and_in_order_view_it_stays(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_finished(real_order)), html=HTML, mode="cards")
    try:
        assert page.page.locator("#orderEndReset").is_hidden() and page.visible("#orderEndRestart")
    finally:
        page.close()
    page = Page(chromium, _state(_finished(real_order)), html=HTML, mode="order")
    try:
        assert page.visible("#orderEndReset") and page.visible("#orderEndRestart")
    finally:
        page.close()


def test_the_page_presses_it_through_its_own_two_tap_helper_and_orderpost():
    body = HTML[HTML.index("// ---- \"เริ่มต้นใหม่\""):HTML.index("// ---- the poll")]
    press = body[body.index("async function pressRestart("):]
    press = press[:press.index("\n  }\n")]
    assert "if (!secondTap('restart')) return;" in press
    assert press.index("secondTap('restart')") < press.index("orderPost('/ceremony/restart', {}, 'restart', null, 'restart')")
    assert HTML.count("'/ceremony/restart'") == 1                       # one way to it
    for gone in ("ARM_MS", "armedAt", "post('/ceremony/restart'"):          # no arming of its own, no bare POST
        assert gone not in body.replace("RESTART_SAY_MS", ""), gone
    assert "$('restartBtn').onclick = pressRestart;" in body and "$('orderEndRestart').onclick = pressRestart;" in body
    order = HTML[HTML.index("  function renderOrder(s) {"):]
    order = order[:order.index("\n  }\n")]
    assert "paintRestart(o);" in order and "paintRestart(null);" in order


def test_a_refused_restart_does_not_even_close_her_live_window(srv, monkeypatch):
    """Review 27 Nov: through `_back_to_script` a refused "เริ่มต้นใหม่" still closed "ตอบสด" and took a topic slide off the
    hall screen -- a stray tap during the real ceremony, while she walks, would show on the big screen. Refused = nothing.
    Done = "ตอบสด" closes first, as every press of the script."""
    from app import ceremony, event_walk

    used = []
    real = ceremony.script_press

    def spy(why="script"):
        used.append(why)
        return real(why)

    monkeypatch.setattr(ceremony, "script_press", spy)
    _finish()
    monkeypatch.setattr(event_walk, "walking", lambda *a, **k: True)
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is False and r["busy"] == "walking" and used == [], (r, used)
    monkeypatch.setattr(event_walk, "walking", lambda *a, **k: False)
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is True and used == ["reset"], (r, used)


def test_refused_while_she_is_answering_live(srv, monkeypatch):
    """Review 27 Nov: card 2's or "ตอบสด"'s live reply mid-sentence -- the restart closes the window and cuts the rest."""
    from types import SimpleNamespace

    from app import ceremony, event_cues

    _finish()
    monkeypatch.setattr(ceremony, "active_session", lambda: SimpleNamespace(provider=object()))
    monkeypatch.setattr(event_cues, "_asks", lambda provider, what: what == "model_streaming")
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is False and r["busy"] == "answering", r


def test_a_motion_probe_that_raises_refuses(srv, monkeypatch):
    """Review 27 Nov: event_host.robot_moving() swallowed a broken probe as "not moving" -- here it refuses."""
    from app import focus

    def broken():
        raise RuntimeError("probe down")

    _finish()
    monkeypatch.setattr(focus, "_robot_moving", broken)
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is False and r["busy"] == "unknown", r


def test_an_order_that_cannot_be_reset_is_said_and_the_rest_is_still_cleared(srv, monkeypatch):
    """Review 27 Nov: reset_order() raising left half a reset and a 500."""
    from app import event_host, event_order

    _finish()
    event_host._MEET_DONE.update(spot="counter", at=time.time(), run="r1", onward="r2")

    def broken():
        raise OSError("disk")

    monkeypatch.setattr(event_order, "reset_order", broken)
    r = srv.post(RESTART, json={})
    assert r.status_code == 200
    r = r.json()
    assert r["ok"] is False and r["error"] == "order_failed" and r["error_th"], r
    assert not event_host._MEET_DONE                     # the other pieces cleared all the same


def test_the_to_do_lines_are_read_again_on_every_poll(srv, monkeypatch):
    """Review 27 Nov: built once at the press, "กลับแท่น" / the app / the big screen stayed listed after staff did them."""
    from app import ceremony_restart

    _finish()
    r = srv.post(RESTART, json={}).json()
    assert r["ok"] is True
    seen = []
    monkeypatch.setattr(ceremony_restart, "todo_th", lambda state: seen.append(1) or ["line %d" % len(seen)])
    a = srv.get("/ceremony/state").json()["restart"]
    b = srv.get("/ceremony/state").json()["restart"]
    assert a["at"] == b["at"] == r["at"] and a["todo_th"] == ["line 1"] and b["todo_th"] == ["line 2"]


def test_the_page_paints_the_lines_of_the_latest_poll():
    """...and the page shows the poll's lines (`state.restart`, same `at`) over the press's own."""
    assert "state.restart" in HTML and "restart.at === said.at" in HTML
