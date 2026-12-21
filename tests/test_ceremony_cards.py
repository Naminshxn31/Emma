"""The ceremony page's cards (owner 25 Nov 2026), in a real browser.

He drew six big tiles, 2 x 3 ("การ์ดขอแบบนี้น่าจะได้ง่าย"), was shown a mock and picked option ข: "เอาแบบ ข ทำหน้าจริงเลย".
client/ceremony-control.html draws them over the running order (`renderCards`), as the page's default way. Since 26 Nov
~01:20 they are five (owner: "หน้าการ์ดอันแรก อยากให้เป็นการ์ด 1 ... ถ้ากดจะปิดไฟ ปิดม่าน แล้วก็ตามการ์ด 1 เลย"): card 1 (the
in-box tick, then the opening), card 2 (`follow`), card 3 (the walk to the globe), the thank-you, the hand-over -- the
order the rehearsals since went (the walk to the globe, then the thank-you). What these hold down:

* each card is the step of the REAL order (data/ceremony/floor1_ceremony.json through app/event_order.py's own
  snapshot) that the owner's table names -- found by what it is, never by a number written in the page;
* a card presses exactly its step through the press of "กดเอง"'s own buttons (pressStep -> POST /ceremony/order/step
  {n, i}); whyTwoTaps is still the one place two taps are decided: the walks, card 1, card 2 and the hand-over take
  two (a double tap is not the second), the thank-you one;
* card 1 before its in-box tick (pressCardOne): as ready as the tick (the opening is "not armed" until it, by design),
  always two taps, and the second presses the tick, then -- only if the server took it, past the press gap, and only
  if the opening is ready in the snapshot after it -- the opening: two POSTs, the tick first; ticked (or skipped),
  it presses the opening alone, as before;
* the cards are the default -- for a phone that never chose and for one that chose before the cards existed (the old
  key) -- and the whole list is one tap away ("ดูบททั้งหมด"), every step its own button, the globe tick among them;
* done / ตอนนี้ / running / not ready / failed, and no "ตอนนี้" on the thank-you while card 2 plays the middle of the
  ceremony (one tap there would say its closing line).

Without Playwright/Chromium the browser tests skip (tests.test_event_order_page's fixture says what is NOT checked);
the source-level checks at the end run everywhere.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import json
import re
from pathlib import Path

import pytest

from app.config import settings
from tests.test_event_order_page import Page, _mark, _state, chromium  # noqa: F401 -- `chromium`: the fixture

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
CEREMONY = ROOT / "data" / "ceremony" / "floor1_ceremony.json"
EVENT = ROOT / "tests" / "data" / "floor1_event_rehearsed.json"
STEP = "/ceremony/order/step"


def _js(start: str, end: str = "\n  }\n") -> str:
    body = PAGE[PAGE.index(start):]
    return body[:body.index(end) + len(end)]


def _one_step(test) -> tuple[int, int]:
    """The one step of the tracked ceremony file that `test` names -- (n, i) of the file."""
    order = json.loads(CEREMONY.read_text(encoding="utf-8"))["order"]
    found = [(sc["n"], i) for sc in order for i, st in enumerate(sc["steps"]) if test(st)]
    assert len(found) == 1, found
    return found[0]


def _owners_cards() -> list[tuple[int, int]]:
    """The owner's tiles (option ข, 26 Nov; + the globe's clip, owner 26 Nov ~13:20), read from the tracked file by what each
    one IS -- (n, i) of the file. Card 1 is the opening's step; its in-box tick (`_in_box`) is the card's first half, not a
    card of its own."""
    # 30 Nov (owner: "เอาลูกโลกเริ่มกัน การ์ด 3 จะไม่มีเดินแล้ว"): the globe's clip first, no card 3
    return [_one_step(lambda st: st["do"] == "globe"),                     # Khun Miki's hand on the globe: its clip
            _one_step(lambda st: st["do"] == "opening"),
            _one_step(lambda st: st["do"] == "follow"),
            _one_step(lambda st: st.get("cue") == "s10_l05"),             # the thank-you
            _one_step(lambda st: st["do"] == "handoff")]


def _in_box() -> tuple[int, int]:
    return _one_step(lambda st: bool(st.get("in_box")))


def _step_of(order: dict, at) -> dict:
    return next(st for sc in order["scenes"] if sc["n"] == at[0] for st in sc["steps"] if st["i"] == at[1])


@pytest.fixture
def real_order(monkeypatch):
    """`order` of /ceremony/state as the REAL server builds it over the tracked ceremony file (card 2 in it:
    CEREMONY_FOLLOW_HOST on, as robot.env has it), the ceremony app's call up. Nothing is pressed."""
    from app import event_cues, event_host, event_order, event_script, event_tour
    from tests.ceremony_app import ceremony_on

    monkeypatch.setattr(settings, "ceremony_file", str(CEREMONY))
    monkeypatch.setattr(settings, "event_file", str(EVENT))
    monkeypatch.setattr(settings, "ceremony_follow_host", True)
    monkeypatch.setattr(event_cues, "_live_call", lambda: object())

    async def context(scene_id):                     # the room screen's debut and the recorded line: not this test's
        return {"reveal": (True, None), "line": "ok", "warnings": []}

    monkeypatch.setattr(event_tour, "ceremony_context", context)
    mods = (event_host, event_script, event_cues, event_order)
    for mod in mods:
        mod.reset()
    ceremony_on()
    try:
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            return pool.submit(asyncio.run, event_order.snapshot()).result()
    finally:
        for mod in mods:
            mod.reset()


def _ready(order: dict, **why) -> dict:
    """A copy with every step ready, no marks, "ถัดไป" at the first step -- `why` {"n_i": reason} = that one not ready."""
    o = copy.deepcopy(order)
    for sc in o["scenes"]:
        for st in sc["steps"]:
            reason = why.get("%d_%d" % (sc["n"], st["i"]))
            st.update(ready=reason is None, why_th=reason, mark=None)
    first = o["scenes"][0]
    o.update(next=[first["n"], first["steps"][0]["i"]], last=None, running=None, finished=False, live=None)
    return o


def _marked(order: dict, *, nxt, last=None, running=None, **marks) -> dict:
    o = copy.deepcopy(order)
    for sc in o["scenes"]:
        for st in sc["steps"]:
            mark = marks.get("m%d_%d" % (sc["n"], st["i"]))
            if mark is not None:
                st["mark"] = mark
    o.update(next=list(nxt) if nxt else None, last=list(last) if last else None,
             running=list(running) if running else None)
    return o


N_CARDS = 5                                                             # (30 Nov: the globe first, no card 3)

#: ...and card 1's second way (owner 30 Nov evening "ทั้งสอง การ์ด1 แบบเดิม และจอย"): a tile of its own after card 1, card
#: 1's number, id card-<n>-hand -- not one of the owner's numbered cards (`_cards` leaves it out)
TILES = N_CARDS + 1
HAND = "#card-2-hand"


def _cards(page) -> list[tuple[str | None, str]]:
    loc = page.page.locator("#cards > button:not([id$='-hand'])")
    assert loc.count() == N_CARDS
    return [(loc.nth(k).get_attribute("data-step"), loc.nth(k).get_attribute("class")) for k in range(N_CARDS)]


def _now(page) -> list[int]:
    return [k + 1 for k, (_, cls) in enumerate(_cards(page)) if "now" in cls.split()]


# ---- the cards are the real order's steps ------------------------------------------------------------------------

def test_each_card_is_the_step_of_the_real_order_the_owner_named(real_order, chromium):  # noqa: F811
    expect = _owners_cards()
    assert expect == [(1, 1), (1, 2), (1, 3), (10, 0), (10, 1)]  # 30 Nov: the globe's clip, 1, 2, thanks, end
    assert _in_box() == (1, 0)                                          # card 1's first half
    page = Page(chromium, _state(real_order), mode=None)
    try:
        assert [step for step, _ in _cards(page)] == ["%d:%d" % at for at in expect]
        titles = [t.replace("\n", " ") for t in page.page.locator("#cards .ttitle").all_inner_texts()]
        assert titles == ["ลูกโลก มิกิวางมือแล้ว", "การ์ด 1 อัตโนมัติ", "การ์ด 1 ออกจากกล่องแล้วขับจอย",
                          "การ์ด 2 คุยกับคุณมิกิ", "ขอบคุณ", "จบพิธี"]
        # card 1's second way: the same step, card 1's number
        assert page.page.locator(HAND).get_attribute("data-step") == "%d:%d" % expect[1]
        assert page.text(HAND + " .tnum") == page.text("#card-2 .tnum") == "2"
        # the in-box tick is card 1's, not its own (the globe's old tick is the globe's clip now: a card)
        assert "1:0" not in [step for step, _ in _cards(page)]
    finally:
        page.close()


def test_without_card_2_in_the_order_its_card_says_so_and_presses_nothing(real_order, chromium):  # noqa: F811
    """CEREMONY_FOLLOW_HOST off = no `follow` step in the order (app/event_order._visible): its card is not some other step."""
    order = _ready(real_order)
    for sc in order["scenes"]:
        sc["steps"] = [st for st in sc["steps"] if st["do"] != "follow"]
    page = Page(chromium, _state(order), mode=None)
    try:
        card = page.page.locator("#card-3")
        assert card.get_attribute("data-step") is None and "missing" in card.get_attribute("class")
        assert card.is_disabled() and "โหมดคุยสด (CEREMONY_FOLLOW_HOST) ปิดอยู่" in card.inner_text()
        assert [step for step, _ in _cards(page)][3:] == ["10:0", "10:1"]
    finally:
        page.close()


# ---- the presses -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("card, at, two, armed", [
    (1, (1, 1), False, None),                                # the globe's clip: one tap, Khun Miki's hand is on it
    (2, (1, 2), True, "(หุ่นจะเดินออกจากกล่อง)"),          # its in-box tick done: the opening's own press
    (3, (1, 3), True, "เปิดโหมดคุยสด"),
    (4, (10, 0), True, "(ยังไม่ถึงคิว"),                    # the closing line out of its turn (review 26 Nov)
    (5, (10, 1), True, "(จบพิธี)"),
])
def test_a_card_presses_its_own_step_and_two_taps_where_the_list_takes_two(real_order, chromium, card, at, two,  # noqa: F811
                                                                           armed):
    order = _ready(real_order)
    if card == 2:                       # before the tick card 1 is the tick and the opening (the tests below)
        order = _marked(order, nxt=(1, 2), last=(1, 1), m1_0=_mark("done"), m1_1=_mark("done"))
    page = Page(chromium, _state(order), mode=None)
    try:
        sel = "#card-%d" % card
        assert ("แตะสองครั้ง" in page.text(sel + " .tsub")) is two
        page.page.click(sel)
        page.page.wait_for_timeout(150)
        if two:
            assert page.sent == [] and "armed" in page.page.locator(sel).get_attribute("class")
            assert "แตะอีกครั้งเพื่อ" in page.text(sel) and armed in page.text(sel)
            page.page.click(sel)                                   # a double tap is not a second thought
            page.page.wait_for_timeout(150)
            assert page.sent == []
            page.page.wait_for_timeout(400)
            page.page.click(sel)
            page.page.wait_for_timeout(300)
        # its own step, by the manual press's endpoint -- card 1 says its way (the automatic one: false)
        want = dict({"n": at[0], "i": at[1]}, **({"hand_after_out": False} if card == 2 else {}))
        assert page.sent == [(STEP, want)]
    finally:
        page.close()


def test_a_card_whose_press_got_no_answer_takes_a_second_tap(real_order, chromium):  # noqa: F811
    """The thank-you in its turn is one tap -- until its last press got no answer (the line may have gone): the list's
    rule."""
    page = Page(chromium, _state(_marked(_ready(real_order), nxt=(10, 0), last=(9, 1))), mode=None)
    try:
        page.posts[STEP] = "abort"
        page.page.click("#card-4")
        assert "ไม่รู้ผล" in page.toast()
        page.page.wait_for_timeout(1400)                           # the order's gap after an answer
        assert "กดครั้งก่อนไม่รู้ผล" in page.text("#card-4") and "แตะสองครั้ง" in page.text("#card-4 .tsub")
        page.page.click("#card-4")
        page.page.wait_for_timeout(150)
        assert len(page.sent) == 1 and "(ผลครั้งก่อนไม่รู้)" in page.text("#card-4")
    finally:
        page.close()


# ---- card 1: the in-box tick, then the opening (owner 26 Nov ~01:20) ------------------------------------------------
# "หน้าการ์ดอันแรก อยากให้เป็นการ์ด 1 ... ถ้ากดจะปิดไฟ ปิดม่าน แล้วก็ตามการ์ด 1 เลย": one card, two taps -- the tick (staff's
# word she is in the box: it arms the one walk out), then the opening. Before the tick the real server says the opening
# is not ready ("not armed", event_tour.ceremony_view): the card is as ready as the tick, and the opening's own
# readiness is read again from the snapshot after the tick.

BOX_WHY = "หุ่นกำลังเดิน/ทำต่อเนื่องอยู่ — รอให้จบหรือกดหยุดก่อน"      # event_host.BOX_BUSY_TH (pinned below)


class _AnsweringPage(Page):
    """The page, and /ceremony/state turning into `after` once a POST was answered -- the server's own snapshot
    after the tick (its mark done; the opening armed or not). `after` None = the state stays."""
    after: dict | None = None

    def _route(self, route):
        out = super()._route(route)
        if route.request.method == "POST" and self.after is not None:
            self.state = self.after
        return out


def _wait_sent(page, n: int, ms: int = 4000):
    for _ in range(ms // 100):
        if len(page.sent) >= n:
            return
        page.page.wait_for_timeout(100)


def _not_armed(real_order) -> str:
    """The real server's own words for the opening before the tick (its `ready` false by design)."""
    opening = _step_of(real_order, _owners_cards()[1])
    assert opening["ready"] is False and opening["why_th"], opening
    return opening["why_th"]


def _globe_done(order: dict) -> dict:
    """The globe's clip pressed (30 Nov: it comes before card 1 -- card 1 is "now" once it is done)."""
    return _marked(order, nxt=(1, 2), last=(1, 1), m1_1=_mark("done"))


def _two_taps(page, sel="#card-2"):
    page.page.click(sel)
    page.page.wait_for_timeout(500)                                # past ARM_MIN_MS: a second thought
    page.page.click(sel)


def test_card_one_before_the_tick_is_as_ready_as_the_tick(real_order, chromium):  # noqa: F811
    from app import event_host

    assert event_host.BOX_BUSY_TH == BOX_WHY
    not_armed = _not_armed(real_order)
    box, opening = _in_box(), _owners_cards()[1]
    # the tick not ready (she walks): the card is not -- the tick's reason, never the opening's
    page = Page(chromium, _state(_globe_done(_ready(real_order, **{"%d_%d" % box: BOX_WHY}))), mode=None)
    try:
        card = page.page.locator("#card-2")
        assert card.get_attribute("data-step") == "%d:%d" % opening
        assert card.is_disabled() and "unready" in card.get_attribute("class")
        assert "ยังไม่พร้อม: " + BOX_WHY in page.text("#card-2") and not_armed not in page.text("#card-2")
        assert "แตะสองครั้ง" in page.text("#card-2 .tsub")
        # the tick ready, the opening "not armed" (as the real server has it before the tick): pressable, two taps
        page.redraw(_state(_globe_done(_ready(real_order, **{"%d_%d" % opening: not_armed}))))
        assert not card.is_disabled() and "unready" not in card.get_attribute("class")
        text = page.text("#card-2")
        assert "ยังไม่พร้อม" not in text and not_armed not in text
        assert "ยืนยันหุ่นอยู่ในกล่อง" in text and "แตะสองครั้ง" in page.text("#card-2 .tsub") and _now(page) == [2]
        # ticked: the card is the opening's again -- its own readiness, its own reason
        page.redraw(_state(_marked(_ready(real_order, **{"%d_%d" % opening: not_armed}), nxt=opening, last=box,
                                   m1_0=_mark("done"))))
        assert card.is_disabled() and "ยังไม่พร้อม: " + not_armed[:30] in page.text("#card-2")
        assert page.sent == []
    finally:
        page.close()


def test_card_one_two_taps_press_the_tick_then_the_opening(real_order, chromium):  # noqa: F811
    not_armed = _not_armed(real_order)
    box, opening = _in_box(), _owners_cards()[1]
    page = _AnsweringPage(chromium, _state(_globe_done(_ready(real_order, **{"%d_%d" % opening: not_armed}))), mode=None)
    page.after = _state(_marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark("done")))   # armed
    try:
        page.page.click("#card-2")
        page.page.wait_for_timeout(150)
        assert page.sent == [] and "armed" in page.page.locator("#card-2").get_attribute("class")
        assert "แตะอีกครั้งเพื่อยืนยันหุ่นอยู่ในกล่อง และเริ่มการ์ด 1" in page.text("#card-2")
        page.page.wait_for_timeout(400)
        page.page.click("#card-2")
        page.page.wait_for_timeout(300)
        # the tick first, alone: the opening waits out the press gap
        assert page.sent == [(STEP, {"n": box[0], "i": box[1]})]
        assert "บันทึกว่าทำแล้ว" in page.toast()
        page.clear_toast()
        _wait_sent(page, 2)
        assert page.sent == [(STEP, {"n": box[0], "i": box[1]}),
                             (STEP, {"n": opening[0], "i": opening[1], "hand_after_out": False})]
        assert "เปิดตัว" in page.toast()
        page.page.wait_for_timeout(1500)
        assert len(page.sent) == 2                                   # and nothing more
    finally:
        page.close()


def test_card_one_a_refused_tick_presses_nothing_more(real_order, chromium):  # noqa: F811
    box = _in_box()
    page = Page(chromium, _state(_ready(real_order)), mode=None)
    try:
        # the server's own refusal shape (app/event_order._run over event_host.box_arm)
        page.posts[STEP] = {"ok": False, "n": box[0], "i": box[1], "do": "manual",
                            "result": {"ok": False, "error": "walking", "error_th": BOX_WHY},
                            "error": "walking", "error_th": BOX_WHY}
        _two_taps(page)
        said = page.toast()
        assert "ไม่ได้: " + BOX_WHY in said, said
        page.page.wait_for_timeout(2000)
        assert page.sent == [(STEP, {"n": box[0], "i": box[1]})]
        assert BOX_WHY in page.text("#toast")                       # its words, not the opening's
    finally:
        page.close()


def test_card_one_the_opening_not_ready_after_the_tick_is_said_and_not_pressed(real_order, chromium):  # noqa: F811
    not_armed = _not_armed(real_order)
    box, opening = _in_box(), _owners_cards()[1]
    why = "ยังไม่มีจอห้องต่ออยู่ (เปิดหน้าจอห้อง /mirror บนจอใหญ่ก่อน)"   # one of the opening's own (not "not armed")
    assert why not in not_armed
    page = _AnsweringPage(chromium, _state(_globe_done(_ready(real_order, **{"%d_%d" % opening: not_armed}))), mode=None)
    # after the tick: ticked, and the opening still not ready -- for its own reason now
    page.after = _state(_marked(_ready(real_order, **{"%d_%d" % opening: why}), nxt=opening, last=box,
                                m1_0=_mark("done")))
    try:
        _two_taps(page)
        assert "บันทึกว่าทำแล้ว" in page.toast()
        page.clear_toast()
        said = page.toast()                                         # from the snapshot after the tick, not before
        assert said.startswith("ยังไม่พร้อม: " + why) and not_armed not in said, said
        page.page.wait_for_timeout(500)
        assert page.sent == [(STEP, {"n": box[0], "i": box[1]})]
    finally:
        page.close()


@pytest.mark.parametrize("tick", ["done", "skipped"])
def test_card_one_once_ticked_presses_the_opening_as_before(real_order, chromium, tick):  # noqa: F811
    box, opening = _in_box(), _owners_cards()[1]
    page = Page(chromium, _state(_marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark(tick))), mode=None)
    try:
        page.page.click("#card-2")
        page.page.wait_for_timeout(150)
        assert page.sent == [] and "(หุ่นจะเดินออกจากกล่อง)" in page.text("#card-2")   # the list's own two taps
        assert "ยืนยันหุ่นอยู่ในกล่อง" not in page.text("#card-2")
        page.page.wait_for_timeout(400)
        page.page.click("#card-2")
        page.page.wait_for_timeout(1800)                            # past the gap: no tick pressed before it
        assert page.sent == [(STEP, {"n": opening[0], "i": opening[1], "hand_after_out": False})]
    finally:
        page.close()


@pytest.mark.parametrize("ticked", [False, True])
def test_card_one_a_double_tap_is_not_a_second_thought(real_order, chromium, ticked):  # noqa: F811
    box, opening = _in_box(), _owners_cards()[1]
    order = _ready(real_order)
    if ticked:
        order = _marked(order, nxt=opening, last=box, m1_0=_mark("done"))
    page = Page(chromium, _state(order), mode=None)
    try:
        page.page.click("#card-2")
        page.page.wait_for_timeout(150)                             # under ARM_MIN_MS
        page.page.click("#card-2")
        page.page.wait_for_timeout(1800)
        assert page.sent == []
    finally:
        page.close()


# ---- the default, and the whole list one tap away ------------------------------------------------------------------

def test_the_cards_are_the_default_and_the_whole_list_is_one_tap_away(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_ready(real_order)), mode=None)
    try:
        assert page.visible("#cardsBox") and page.page.locator("#cards > button").count() == TILES
        assert page.page.locator('#orderMode [data-mode="cards"]').get_attribute("aria-pressed") == "true"
        assert not page.visible("#order") and page.page.locator("#nextBtn").is_hidden()
        # a phone that chose "ตามลำดับ" before the cards existed (the old key) opens on the cards too
        page.page.add_init_script("try { localStorage.setItem('emma.ceremony.press', 'order'); } catch (e) {}")
        page.page.reload()
        page.page.wait_for_function("document.getElementById('lampServer').classList.contains('on')")
        page.page.wait_for_timeout(250)
        assert page.visible("#cardsBox") and not page.visible("#order")
        # "ดูบททั้งหมด": every step of the order, each with its own "กดเอง" button
        page.page.click("#cardsAll")
        page.page.wait_for_timeout(200)
        assert page.visible("#order") and page.visible("#orderMode") and page.visible("#cardsBox")
        steps = sum(len(sc["steps"]) for sc in _state(real_order)["order"]["scenes"])
        assert page.page.locator("#order .step").count() == steps
        assert page.page.locator("#order .step .sgo").count() == steps
        assert page.page.locator("#nextBtn").is_hidden()          # pressed as "กดเอง": no "ถัดไป"
        # a tick that is not a card (scene 7's video, the LED team's): one tap from the list (the globe's tick was this
        # test's until 26 Nov -- it is the globe's clip card now)
        tick = page.page.locator("#step-7-1 .sgo")
        assert tick.is_visible() and "บอกว่าทำแล้ว" in tick.inner_text()
        tick.click()
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": 7, "i": 1})]
        # "การ์ด" from the list's head: the list folds, back to the cards, nothing pressed
        page.page.click('#orderMode [data-mode="cards"]')
        page.page.wait_for_timeout(150)
        assert not page.visible("#order") and page.visible("#cardsBox") and len(page.sent) == 1
        # "กดเอง" chosen: the list as it was, no cards -- and kept on this phone
        page.page.click("#cardsAll")
        page.page.click('#orderMode [data-mode="manual"]')
        page.page.wait_for_timeout(150)
        assert not page.visible("#cardsBox") and page.visible("#order")
        assert page.page.evaluate("localStorage.getItem('emma.ceremony.view')") == "manual"
    finally:
        page.close()


# ---- what each card says -------------------------------------------------------------------------------------------

def test_done_now_running_not_ready_and_failed(real_order, chromium):  # noqa: F811
    base = _ready(real_order, **{"10_0": "การเดินปิดอยู่ (EVENT_WALK_ENABLED)"})
    page = Page(chromium, _state(base), mode=None)
    try:
        # nothing pressed: the globe's clip (30 Nov: first of the day) is "now"
        assert _now(page) == [1] and "ตอนนี้" in page.text("#card-1")
        # the globe's clip and the in-box tick done: card 1 (the opening) is "now"
        page.redraw(_state(_marked(base, nxt=(1, 2), last=(1, 1), m1_0=_mark("done"), m1_1=_mark("done"))))
        assert _now(page) == [2] and "ตอนนี้" in page.text("#card-2") and "done" not in _cards(page)[1][1]
        # card 1 under way: running, and nothing else is "now" while it runs
        doc = _state(_marked(base, nxt=(1, 3), last=(1, 2), running=(1, 2), m1_0=_mark("done"), m1_1=_mark("done"),
                             m1_2=_mark("running")))
        page.redraw(doc)
        assert "running" in _cards(page)[1][1] and "กำลังทำ" in page.text("#card-2") and _now(page) == []
        # card 2 playing the middle (scene 4): no card is "now" -- the thank-you is not yet -- and where it is, said;
        # the globe, cards 1 and 2 done
        done4 = {"m1_0": _mark("done"), "m1_1": _mark("done"), "m1_2": _mark("done"), "m1_3": _mark("done")}
        page.redraw(_state(_marked(base, nxt=(4, 2), last=(4, 1), **done4)))
        assert _now(page) == [] and page.visible("#cardsWhere") and "ฉาก 4" in page.text("#cardsWhere")
        cards = _cards(page)
        assert all("done" in cards[k][1] for k in (0, 1, 2)) and "ทำแล้ว" in page.text("#card-2")
        # the last scene reached: the thank-you is "now"; not ready = its reason, and it cannot be pressed
        page.redraw(_state(_marked(base, nxt=(10, 0), last=(9, 1), **done4)))
        assert _now(page) == [4] and not page.visible("#cardsWhere")
        assert "unready" in _cards(page)[3][1] and page.page.locator("#card-4").is_disabled()
        assert "ยังไม่พร้อม: การเดินปิดอยู่" in page.text("#card-4")
        # after it, the end
        page.redraw(_state(_marked(_ready(real_order), nxt=(10, 1), last=(10, 0), m10_0=_mark("done"), **done4)))
        assert _now(page) == [5]
        # card 1 stopped short: red, why, and no card is "now" until it is dealt with
        why = "เดินไม่ถึงจุด: มีคนหรือของขวางทาง"
        page.redraw(_state(_marked(base, nxt=(1, 3), last=(1, 2), m1_0=_mark("done"), m1_1=_mark("done"),
                                   m1_2=_mark("failed", error_th=why))))
        assert "failed" in _cards(page)[1][1] and "ไม่สำเร็จ: " + why in page.text("#card-2") and _now(page) == []
    finally:
        page.close()


def test_the_cards_fit_a_phone_and_stop_keeps_the_bottom_edge(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_ready(real_order)), width=360, mode=None)
    try:
        assert page.page.evaluate("document.documentElement.scrollWidth") <= 360          # no sideways scroll
        boxes = [page.page.locator("#card-%d" % k).bounding_box() for k in range(1, N_CARDS + 1)]
        assert all(b["height"] >= 120 and b["width"] >= 140 for b in boxes)              # big tap targets
        assert boxes[0]["y"] == boxes[1]["y"] and boxes[0]["x"] < boxes[1]["x"]           # 2 a row, in the cards' order
        assert boxes[2]["y"] > boxes[0]["y"] and boxes[4]["y"] > boxes[2]["y"]
        stop = page.page.locator("#stopBtn").bounding_box()
        # STOP keeps the bottom edge and the whole width; 56 px tall since the owner's "บังอีก" (26 Nov ~16:30: the bar
        # covered the cards) -- and the whole bar is ONE row over it now, not three
        assert stop["y"] + stop["height"] >= 860 - 12 and stop["height"] >= 56 and stop["width"] >= 360 - 2 * 12 - 1
        bar = page.page.locator(".stopbar").bounding_box()
        assert bar["height"] <= 150, bar
    finally:
        page.close()


# ---- the source: what the browser tests stand on -------------------------------------------------------------------

def test_the_cards_press_through_the_manual_press_alone():
    cards = PAGE[PAGE.index("// ---- the six cards"):PAGE.index("// The server's answer (app/event_order.py")]
    # one way out: the step's press of "กดเอง" -- card 1 before its tick: the same press's pieces (the page's two-tap
    # helper, orderPost to the same endpoint), never a POST, an arming or a two-tap rule of its own
    tile = _js("function cardTile(")
    assert "b.onclick = c.withBox ? function () { pressCardOne(v.step, !!c.hand); }" in tile
    assert ": function () { pressStep(v.step[0], v.step[1]); };" in tile
    one = _js("async function pressCardOne(")
    rest = cards.replace(one, "")
    for gone in ("orderPost(", "post(", "fetch(", "secondTap(", "TWO_TAP_KINDS", "stepArmed = "):
        assert gone not in rest, gone
    for gone in ("post(", "fetch(", "TWO_TAP_KINDS", "stepArmed = "):
        assert gone not in one, gone
    assert one.count("secondTap(") == 1 and one.count("orderPost(") == 2
    assert one.count("orderPost('/ceremony/order/step', ") == 2
    # the same endpoint (card 1's tiles add their way: `way`, {hand_after_out})
    assert "orderPost('/ceremony/order/step', Object.assign({ n: n, i: i }, way || {})" in _js("function pressStep(")
    # the opening only after the tick was taken, past the press gap, and ready in the snapshot after it
    for before, after in (("secondTap(", "orderPost("), ("if (!r || !r.ok) return;", "ORDER_GAP_MS + 100"),
                          ("ORDER_GAP_MS + 100", "if (!open.st.ready)"),
                          ("if (!open.st.ready)", "orderPost('/ceremony/order/step', { n: openAt[0]")):
        assert one.index(before) < one.index(after), (before, after)
    assert "return r;" in _js("async function orderPost(")                    # the answer it is decided on
    assert PAGE.count("function whyTwoTaps(") == 1 and "whyTwoTaps(o, n, i, st)" in _js("function cardView(")
    assert "go.onclick = function () { pressStep(sc.n, st.i); };" in _js("function stepRow(")   # the same press
    # found by what they are: no step number written into the finding
    for finder in (_js("function cardSteps("), _js("function cardBoxStep(")):
        assert not re.search(r"\b[1-9]\d*\b", finder), finder
    # drawn with the order, every redraw of it (the two-tap timer, a press's answer, a poll)
    order = _js("function renderOrder(")
    assert "renderCards(s, o);" in order and "renderCards(s, null);" in order
    # (26 Nov review) keyed per tile, and only a changed tile is replaced: a tap on another card is not lost
    render = _js("function renderCards(")
    assert "return JSON.stringify(v);" in render and "if (old && old[k] === keys[k]) return;" in render
    assert "root.replaceChild(tile, root.children[k])" in render


def test_the_folded_list_is_the_whole_list():
    style = PAGE[PAGE.index("<style>"):PAGE.index("</style>")]
    fold = style[style.index("body.cards-folded #orderHead"):]
    fold = fold[:fold.index("}")]
    for part in ("#orderHead", "#orderMode", "#orderNote", "#orderWarn", "#orderCleared", "#order,", "#orderTools"):
        assert part in fold, part
    assert "document.body.classList.toggle('cards-folded', cardsView() && !listOpen);" in _js("function paintMode(")
    # its warnings said over the cards while it is folded
    render = _js("function renderCards(")
    assert "$('orderWarn').hidden" in render and "$('orderCleared').hidden" in render
    assert 'data-mode="cards"' in PAGE and 'id="cardsAll"' in PAGE and 'id="cardsBox" hidden' in PAGE


# ---- "พัก" and "กลับแท่น" over the red stop; no film box (owner 26 Nov 2026) ----------------------------------------
# "ให้แก้ตรงการ์ดมีปุ่มพัก กลับแท่นหรือปุ่มที่จำเป็น อะไรที่ไม่จำเป็นก็เอาออกเลย": "พัก" = the hand down where she stands (the
# Event page's "เอามือลง", POST /event/body {action: "pageant_end"} -- never refused); "กลับแท่น" = the Event page's own
# (POST /event/home {way}), shown off the dock, two taps; the server may refuse it while the ceremony app is on, and its
# words are said. The big screen's film box is not in the cards view.

HOME, BODY = "/event/home", "/event/body"


def _walk(docking="not_on_dock", *, back=None, run=None, known=True) -> dict:
    """/ceremony/state's `walk` (event_walk.snapshot: health_view, back_view) -- off the dock unless said."""
    health = ({"known": True, "board": True, "battery": 81, "charging": False, "q": 77, "lost": False,
               "low_battery": False, "docking": docking} if known else {"known": False})
    return {"enabled": True, "run": run, "health": health, "back": back}


def _clips() -> dict:
    """/ceremony/state's `clips` (event_clips.snapshot) with a ceremony film listed: the box would show."""
    return {"phase": "idle", "clip": None, "by": None, "title_th": None, "elapsed_s": None, "duration_s": None,
            "error_th": None, "screen_ready": False, "screen_up": False,
            "clips": [{"id": "tech_presentation", "title_th": "วิดีโอเทคโนโลยี (คุณเจน)", "has_file": False, "ready": None}]}


def _box(page, sel: str) -> dict:
    return page.page.locator(sel).bounding_box()


def test_rest_and_home_sit_over_the_red_stop_in_the_cards_view(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_ready(real_order), walk=_walk()), width=412, mode=None)
    try:
        page.page.set_viewport_size({"width": 412, "height": 915})
        page.page.wait_for_timeout(1300)
        assert page.visible("#cardsRest") and page.visible("#cardsHome")
        assert page.text("#cardsRestTop") == "พัก" and page.text("#cardsHomeTop") == "กลับแท่น"
        assert "แตะสองครั้ง" in page.text("#cardsHomeSub") and "ตามแผนที่" in page.text("#cardsHomeSub")
        stop, rest, home = _box(page, "#stopBtn"), _box(page, "#cardsRest"), _box(page, "#cardsHome")
        # STOP keeps the bottom edge, the whole width and the biggest face; the two sit side by side right over it
        assert stop["y"] + stop["height"] >= 915 - 12 and stop["width"] > rest["width"] + home["width"]
        assert stop["height"] > rest["height"] and stop["height"] > home["height"]
        assert rest["y"] == home["y"] and rest["x"] < home["x"]
        assert rest["y"] + rest["height"] <= stop["y"] and stop["y"] - (rest["y"] + rest["height"]) <= 12
        assert all(b["height"] >= 48 for b in (rest, home))                              # tap targets
        assert page.page.evaluate("document.documentElement.scrollWidth") <= 412           # no sideways scroll
        colour = "getComputedStyle(document.getElementById('%s')).backgroundColor"
        assert page.page.evaluate(colour % "cardsRest") != page.page.evaluate(colour % "stopBtn")
        assert page.page.evaluate(colour % "cardsHome") != page.page.evaluate(colour % "stopBtn")
        # the last card is not hidden under the taller bar
        pad = page.page.evaluate("parseFloat(getComputedStyle(document.body).paddingBottom)")
        assert pad >= _box(page, ".stopbar")["height"]
        # on the dock: no "กลับแท่น" (the Event page's rule), "พัก" stays
        page.redraw(_state(_ready(real_order), walk=_walk("on_dock")))
        assert page.visible("#cardsRest") and page.page.locator("#cardsHome").is_hidden()
        # while she walks: no "กลับแท่น" either
        run = {"state": "walking", "name": "ข้างลูกโลก", "elapsed_s": 3, "tail": [], "held": False}
        page.redraw(_state(_ready(real_order), walk=_walk(run=run)))
        assert page.page.locator("#cardsHome").is_hidden()
        # no board reading: after a walk that did not arrive -- as the Event page
        stopped = dict(run, state="stopped", reason_th="หยุดโดยคน")
        page.redraw(_state(_ready(real_order), walk=_walk(known=False, run=stopped)))
        assert page.visible("#cardsHome")
        # "กดเอง": the list as it was -- neither of the two in the bar
        page.page.click("#cardsAll")
        page.page.click('#orderMode [data-mode="manual"]')
        page.page.wait_for_timeout(200)
        assert page.page.locator("#cardsBar").is_hidden() and page.visible("#stopBtn")
        assert page.sent == []
    finally:
        page.close()


def test_rest_puts_the_hand_down_in_one_tap_and_says_what_it_got(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_ready(real_order), walk=_walk("on_dock")), mode=None)
    try:
        page.posts[BODY] = {"ok": True, "action": "pageant_end", "note": None, "tour_ended": True,
                            "error": None, "error_th": None}
        page.page.click("#cardsRest")
        page.page.wait_for_function("!document.getElementById('cardsBarNote').hidden")
        assert page.sent == [(BODY, {"action": "pageant_end"})]
        note = page.text("#cardsBarNote")
        assert "สั่งเอามือลงแล้ว — หุ่นอยู่กับที่" in note and "การ์ด 1 หยุดทำต่อ" in note
        # nothing up = nothing sent: said so, never "down"
        page.posts[BODY] = {"ok": True, "action": "pageant_end", "note": "nothing_up", "tour_ended": False,
                            "error": None, "error_th": None}
        page.page.click("#cardsRest")
        page.page.wait_for_function("document.getElementById('cardsBarNote').innerText.indexOf('ไม่มีมือยกอยู่') >= 0")
        assert len(page.sent) == 2 and "สั่งเอามือลงแล้ว" not in page.text("#cardsBarNote")
        # the app never said it came down: the server's words
        page.posts[BODY] = {"ok": False, "action": "pageant_end", "note": None, "tour_ended": False, "error": "not_down",
                            "error_th": "ส่งคำสั่งเอามือลงไม่ถึงหุ่น — ถ้าแขนยังยก กดปุ่มหยุดสีแดง"}
        page.page.click("#cardsRest")
        page.page.wait_for_function("document.getElementById('cardsBarNote').innerText.indexOf('พักไม่ได้') >= 0")
        assert "ส่งคำสั่งเอามือลงไม่ถึงหุ่น" in page.text("#cardsBarNote")
        assert "ok" not in page.page.locator("#cardsBarNote").get_attribute("class").split()
    finally:
        page.close()


@pytest.mark.parametrize("back, way", [(None, "map"), ({"out_m": 1.2}, "back")])
def test_home_takes_two_taps_and_asks_the_way_the_button_says(real_order, chromium, back, way):  # noqa: F811
    page = Page(chromium, _state(_ready(real_order), walk=_walk(back=back)), mode=None)
    try:
        assert ("ถอยตามทางที่ออกมา ≤ 1.2 ม." in page.text("#cardsHomeSub")) is (way == "back")
        page.posts[HOME] = {"ok": True, "way": way, "walk": {"ok": True, "run": {"name": "กลับแท่น"}}}
        page.page.click("#cardsHome")
        page.page.wait_for_timeout(150)
        assert page.sent == [] and "confirm" in page.page.locator("#cardsHome").get_attribute("class")
        assert page.text("#cardsHomeTop") == "แตะอีกครั้ง"
        assert ("ดูข้างหลังหุ่นว่าว่างก่อน" in page.text("#cardsHomeSub")) is (way == "back")
        page.page.click("#cardsHome")                                   # a double tap is not a second thought
        page.page.wait_for_timeout(150)
        assert page.sent == []
        page.page.wait_for_timeout(400)
        page.page.click("#cardsHome")
        page.page.wait_for_function("!document.getElementById('cardsBarNote').hidden")
        assert page.sent == [(HOME, {"way": way})]
        assert "หุ่นกำลังเดินกลับแท่น" in page.text("#cardsBarNote")
        # the arming lapses by itself: one tap, then nothing for longer than ARM_MS -- the next tap only arms again
        page.page.click("#cardsHome")
        page.page.wait_for_timeout(4400)
        assert page.text("#cardsHomeTop") == "กลับแท่น"
        page.page.click("#cardsHome")
        page.page.wait_for_timeout(200)
        assert len(page.sent) == 1
    finally:
        page.close()


def test_a_refused_or_unanswered_home_is_said_never_as_on_her_way(real_order, chromium):  # noqa: F811
    from app import event_host

    page = Page(chromium, _state(_ready(real_order), walk=_walk()), mode=None)
    try:
        def two_taps():
            page.page.click("#cardsHome")
            page.page.wait_for_timeout(500)
            page.page.click("#cardsHome")

        # the ceremony busy (26 Nov: event_host.go_home refuses `ceremony_busy` while anything of the ceremony moves)
        page.posts[HOME] = {"ok": False, "error": "ceremony_busy", "busy": "pageant",
                            "error_th": event_host.CEREMONY_HOME_BUSY_TH["pageant"]}
        two_taps()
        page.page.wait_for_function("!document.getElementById('cardsBarNote').hidden")
        note = page.text("#cardsBarNote")
        assert note == "กลับแท่นไม่ได้: " + event_host.CEREMONY_HOME_BUSY_TH["pageant"], note
        assert "ok" not in page.page.locator("#cardsBarNote").get_attribute("class").split()
        # still said a poll later (a toast would be gone), and the button is the button again
        page.page.wait_for_timeout(1300)
        assert page.visible("#cardsBarNote") and page.text("#cardsBarNote") == note
        assert page.text("#cardsHomeTop") == "กลับแท่น"
        # the walk that did not set out: its own words
        page.posts[HOME] = {"ok": False, "way": "map", "walk": {"ok": False, "error": "lost",
                                                                "error_th": "หุ่นไม่แน่ใจตำแหน่ง"},
                            "error": "lost", "error_th": "หุ่นไม่แน่ใจตำแหน่ง"}
        two_taps()
        page.page.wait_for_function("document.getElementById('cardsBarNote').innerText.indexOf('ตำแหน่ง') >= 0")
        assert page.text("#cardsBarNote") == "กลับแท่นไม่ได้: หุ่นไม่แน่ใจตำแหน่ง"
        # no answer at all (the Wi-Fi): unknown, never "on her way"
        page.posts[HOME] = "abort"
        two_taps()
        page.page.wait_for_function("document.getElementById('cardsBarNote').innerText.indexOf('ไม่รู้ผล') >= 0")
        assert "กำลังเดิน" not in page.text("#cardsBarNote")
        assert [path for path, _ in page.sent] == [HOME, HOME, HOME]
    finally:
        page.close()


def test_the_film_box_is_not_in_the_cards_view(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_ready(real_order), clips=_clips()), mode=None)
    try:
        assert page.visible("#cardsBox") and page.page.locator("#clipCard").is_hidden()
        assert "คลิปบนจอใหญ่" not in page.page.inner_text("main")
        # the list open under the cards: still the cards view -- no film box
        page.page.click("#cardsAll")
        page.page.wait_for_timeout(200)
        assert page.page.locator("#clipCard").is_hidden()
        # "กดเอง": the page as it was, the box with it
        page.page.click('#orderMode [data-mode="manual"]')
        page.page.wait_for_timeout(1300)
        assert page.visible("#clipCard") and "คลิปบนจอใหญ่" in page.text("#clipNow")
        # everything else the owner did not ask to remove is still there in the cards view
        page.page.click('#orderMode [data-mode="cards"]')
        page.page.wait_for_timeout(200)
        for sel in ("#cardsBox", "#cardsAll", "#stopBtn", "#walk"):
            assert page.visible(sel), sel
        assert page.page.locator("#cards > button").count() == TILES
    finally:
        page.close()


def test_rest_and_home_in_the_source():
    """What the browser tests stand on: the endpoints and bodies, the page's own two-tap helper, the Event page's rule."""
    bar = PAGE[PAGE.index("// ---- the cards view's own two"):PAGE.index("// ---- \"ตอบสด\"")]
    assert "post('/event/body', { action: 'pageant_end' })" in bar
    assert "post('/event/home', { way: back ? 'back' : 'map' })" in bar
    # two taps through secondTap -- no arming of its own; "พัก" has none ("ไปจุดการ์ด 2" beside "กลับแท่น", owner 30 Nov:
    # its own second tap, the same helper -- tests/test_cards_card2_button.py)
    assert "if (!secondTap('home'))" in bar and "if (!secondTap('card2'))" in bar and bar.count("secondTap(") == 2
    for gone in ("ARM_MS", "Date.now() - ", "armedAt"):
        assert gone not in bar, gone
    # off the dock, as the Event page reads it
    assert "health.docking !== 'on_dock'" in _js("function standsOffDock(")
    # in the bar, right over STOP, after "ถัดไป" / the end of the order
    stopbar = PAGE[PAGE.index('<div class="stopbar">'):]
    stopbar = stopbar[:stopbar.index('id="stopBtn"')]
    assert stopbar.index('id="orderEnd"') < stopbar.index('id="cardsBarNote"') < stopbar.index('id="cardsBar"')
    # drawn with the order (every poll and every two-tap timer), before the bar's height is painted
    order = _js("function renderOrder(")
    assert order.index("renderCardsBar(s);") < order.index("renderNextBtn(o);")
    assert "var show = cardsView() && hasOrder(s);" in _js("function renderCardsBar(")
    # the film box: out of the cards view only (its stop stays for "กดเอง" / "ตามลำดับ")
    style = PAGE[PAGE.index("<style>"):PAGE.index("</style>")]
    assert "body.cards #clipCard { display: none !important; }" in style
    assert "act('/event/clip', { action: 'stop' }" in PAGE


def test_the_cards_say_the_internet_is_down_in_the_servers_words():
    # CEREMONY_OFFLINE_KEEP (26 Nov): the ceremony call stays up on a deaf offline voice; /ceremony/state `offline` says
    # so and the cards say it first, over the order's own warnings
    from pathlib import Path

    page = (Path(__file__).resolve().parents[1] / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    block = page[page.index("  function renderCards(s, o) {"):]
    block = block[:block.index("$('cardsWarn').hidden = !warn.length;")]
    assert "var off = s && s.offline;" in block
    assert "if (off && off.on) warn.push((off.text_th || 'เน็ตหลุด — โหมดกดเองยังใช้ได้')" in block
    assert block.index("off.on") < block.index("orderWarn")


# ---- card 1's two ways, chosen at the press (owner 30 Nov evening: "งั้นก็ทั้งสอง การ์ด1 แบบเดิม และจอย") ----------------

def test_card_one_the_gamepad_way_is_a_tile_of_its_own_that_says_its_way(real_order, chromium):  # noqa: F811
    box, opening = _in_box(), _owners_cards()[1]
    page = Page(chromium, _state(_marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark("done"),
                                         m1_1=_mark("done"))), mode=None)
    try:
        hand = page.page.locator(HAND)
        assert hand.get_attribute("data-step") == "%d:%d" % opening and "แตะสองครั้ง" in page.text(HAND + " .tsub")
        assert "now" in hand.get_attribute("class").split() and _now(page) == [2]        # card 1's "ตอนนี้", both ways
        assert "ต่อด้วยจอย" in page.text(HAND + " .tsub")
        page.page.click(HAND)
        page.page.wait_for_timeout(150)
        assert page.sent == [] and "armed" in hand.get_attribute("class")
        assert "armed" not in page.page.locator("#card-2").get_attribute("class")      # its own arming, not card 1's
        page.page.wait_for_timeout(400)
        page.page.click(HAND)
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": opening[0], "i": opening[1], "hand_after_out": True})]
    finally:
        page.close()


def test_card_one_one_tap_on_each_way_is_no_press(real_order, chromium):  # noqa: F811
    """Arming one way and tapping the other is not the second tap of either: two ways, two armings."""
    box, opening = _in_box(), _owners_cards()[1]
    page = Page(chromium, _state(_marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark("done"),
                                         m1_1=_mark("done"))), mode=None)
    try:
        page.page.click("#card-2")
        page.page.wait_for_timeout(500)
        page.page.click(HAND)
        page.page.wait_for_timeout(500)
        assert page.sent == []
        assert "armed" in page.page.locator(HAND).get_attribute("class")
        assert "armed" not in page.page.locator("#card-2").get_attribute("class")
    finally:
        page.close()


def test_card_one_the_gamepad_way_before_the_tick_presses_the_tick_then_its_opening(real_order, chromium):  # noqa: F811
    not_armed = _not_armed(real_order)
    box, opening = _in_box(), _owners_cards()[1]
    page = _AnsweringPage(chromium, _state(_globe_done(_ready(real_order, **{"%d_%d" % opening: not_armed}))), mode=None)
    page.after = _state(_marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark("done")))
    try:
        _two_taps(page, HAND)
        _wait_sent(page, 2)
        assert page.sent == [(STEP, {"n": box[0], "i": box[1]}),
                             (STEP, {"n": opening[0], "i": opening[1], "hand_after_out": True})]
    finally:
        page.close()


def test_card_one_the_way_that_did_not_run_says_which_did(real_order, chromium):  # noqa: F811
    box, opening = _in_box(), _owners_cards()[1]
    order = _marked(_ready(real_order), nxt=opening, last=opening, running=opening, m1_0=_mark("done"),
                    m1_1=_mark("done"), m1_2=_mark("running"))
    st = _step_of(order, opening)
    st["opening"] = dict(st.get("opening") or {}, tour={"ended": None, "now_th": "เดินออกจากกล่อง (แขนลง)",
                                                         "hand_after_out": True, "hand_from": "press", "hand": []})
    page = Page(chromium, _state(order), mode=None)
    try:
        assert "การ์ด 1 รอบนี้กดแบบออกจากกล่องแล้วขับจอย" in page.text("#card-2")
        assert "รอบนี้กดแบบ" not in page.text(HAND) and "กำลังทำ" in page.text(HAND)
    finally:
        page.close()


def test_card_one_says_it_ends_at_khun_miki_when_the_servers_plan_does(real_order, chromium):  # noqa: F811
    """The debut tour's `end_at_counter` (owner 30 Nov 23:24: the guests by joystick): the automatic tile's words follow the
    server's plan (ceremony_view `end_at_counter`), and once done it says card 2 starts by itself."""
    box, opening = _in_box(), _owners_cards()[1]
    order = _marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark("done"), m1_1=_mark("done"))
    st = _step_of(order, opening)
    st["opening"] = dict(st.get("opening") or {}, end_at_counter=True)
    page = Page(chromium, _state(order), mode=None)
    try:
        sub = page.text("#card-2 .tsub")
        assert "กดการ์ด 2" in sub and "ทักแขก 2 คน" not in sub, sub
        assert "ต่อด้วยจอย" in page.text(HAND + " .tsub")                     # the joystick tile as it was
        st["opening"]["end_at_counter"] = False
        page.redraw(_state(order))
        assert "ทักแขก 2 คน" in page.text("#card-2 .tsub")                   # false: the whole round's words
        done = _marked(_ready(real_order), nxt=(1, 3), last=opening, m1_0=_mark("done"), m1_1=_mark("done"),
                       m1_2=_mark("done"))
        st = _step_of(done, opening)
        st["opening"] = dict(st.get("opening") or {}, end_at_counter=True,
                             tour={"ended": "done_at_counter", "why_th": "ถึงคุณมิกิแล้ว — ขับจอยไปทักแขก แล้วกดการ์ด 2",
                                   "hand_after_out": False, "hand": []})
        page.redraw(_state(done))
        assert "ถึงคุณมิกิแล้ว — ขับจอยไปทักแขก" in page.text("#card-2") and "⚠" not in page.text("#card-2")
        # card 2's tile says what its press starts with (1 Dec ~07:45, owner: "Allow me to introduce myself once again… ไม่เห็น
        # การ์ดนี้นะ"): the opener is no card of its own -- event_order.press says it first
        assert "Allow me to introduce myself once again" in page.text("#card-3"), page.text("#card-3")
        st["opening"]["tour"] = dict(st["opening"]["tour"], ended="done")            # the whole round: card 2 started itself
        page.redraw(_state(done))
        assert "Allow me" not in page.text("#card-3")
    finally:
        page.close()
