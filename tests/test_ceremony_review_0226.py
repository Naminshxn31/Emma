"""The 26 Nov 02:45 review of the night's integrated changes (before the full rehearsal), its fixes held down:

1. The cards view's "where" line: a line card 2 never plays (scene 8's "…are off" / "…are on", kind manual) or a tick
   gets its own press there -- it said "card 2 plays it" with no button, and the line stayed behind unsaid.
2. The closing line (the thank-you, the order's last cue) out of its turn = two taps: a stray tap on its big card during
   scenes 2-9 played the 20 s closing, and the closing paused card 2 until "กลับมาโหมดสด".
3. A red stop between card 1's two halves (the tick, the opening) stops the opening too.
4. "Turn the lights back on" is not "too early" when the lights-off line's lights switched and the line was cut after.
6. "เริ่มลำดับใหม่" during the lights' read-back wait does not tick the fresh order.
(5 -- the 15 s valve over a long improvised speech -- is a known limit, said in the runsheet; 7 and 8 are page drawing /
a toast, held by test_ceremony_cards.) The server halves (4, 6, the snapshot's stop count) are in
test_ceremony_review_0226_server.py: the browser fixture keeps an event loop running in this module."""
from __future__ import annotations

from app import ceremony_follow, event_order
from tests.test_ceremony_cards import (STEP, _AnsweringPage, _globe_done, _in_box, _marked, _one_step, _owners_cards,
                                       _ready, _wait_sent, real_order)  # noqa: F401 -- `real_order`: the fixture
from tests.test_event_order_page import Page, _mark, _state, chromium  # noqa: F401 -- `chromium`: the fixture


def _follow(on=True, paused=False, manual=()):
    return {"on": on, "paused": paused, "manual_cues": list(manual)}


# ---- 1: the where line --------------------------------------------------------------------------------------------

def test_a_line_card_2_never_plays_gets_its_own_press_on_the_where_line(real_order, chromium):  # noqa: F811
    at = _one_step(lambda st: st.get("cue") == "s08_l08")
    order = _marked(_ready(real_order), nxt=at, last=(at[0], at[1] - 1),
                    m1_0=_mark("done"), m1_1=_mark("done"), m1_2=_mark("done"))
    doc = _state(order)
    doc["follow"] = _follow(manual=["s08_l08", "s08_l12", "s08_l16"])
    page = Page(chromium, doc, mode=None)
    try:
        text = page.text("#cardsWhere")
        assert "ฉาก 8" in text and "ทีมงานต้องกดเอง" in text and "โหมดคุยสดเล่นบทตามคุณมิกิเอง" not in text
        page.page.click("#cardsWhere button")
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": at[0], "i": at[1]})]
    finally:
        page.close()


def test_a_line_card_2_plays_is_said_so_with_nothing_to_press(real_order, chromium):  # noqa: F811
    host = set(ceremony_follow.coverage()["host"])
    at = next((sc["n"], st["i"]) for sc in real_order["scenes"] for st in sc["steps"]
              if st.get("cue") in host and sc["n"] == 4)
    order = _marked(_ready(real_order), nxt=at, last=(at[0], at[1] - 1) if at[1] else (at[0] - 1, 0),
                    m1_0=_mark("done"), m1_1=_mark("done"), m1_2=_mark("done"))
    doc = _state(order)
    doc["follow"] = _follow(manual=["s08_l08"])
    page = Page(chromium, doc, mode=None)
    try:
        assert "โหมดคุยสดเล่นบทตามคุณมิกิเอง" in page.text("#cardsWhere")
        assert page.page.locator("#cardsWhere button").count() == 0
    finally:
        page.close()


# ---- 2: the closing line out of its turn --------------------------------------------------------------------------

def test_the_thank_you_takes_two_taps_while_card_2_plays_the_middle(real_order, chromium):  # noqa: F811
    thanks = _owners_cards()[3]                     # (card 4 since 30 Nov: the globe's clip first, no card 3)
    order = _marked(_ready(real_order), nxt=(4, 2), last=(4, 1),
                    m1_0=_mark("done"), m1_1=_mark("done"), m1_2=_mark("done"))
    assert event_order and next(st for sc in order["scenes"] if sc["n"] == thanks[0]
                                for st in sc["steps"] if st["i"] == thanks[1]).get("closes") is True
    page = Page(chromium, _state(order), mode=None)
    try:
        assert "แตะสองครั้ง" in page.text("#card-4 .tsub")
        page.page.click("#card-4")
        page.page.wait_for_timeout(200)
        assert page.sent == [] and "ยังไม่ถึงคิว" in page.text("#card-4")
        page.page.wait_for_timeout(400)
        page.page.click("#card-4")
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": thanks[0], "i": thanks[1]})]
        # its turn reached (since 30 Nov the thank-you opens its scene: the last step of the scene before it done): one tap
        prev = max((sc["n"], st["i"]) for sc in real_order["scenes"] for st in sc["steps"] if sc["n"] == thanks[0] - 1)
        page.redraw(_state(_marked(_ready(real_order), nxt=thanks, last=prev)))
        assert "แตะสองครั้ง" not in page.text("#card-4 .tsub")
    finally:
        page.close()


def test_only_the_last_cue_is_the_closing_line(real_order):  # noqa: F811
    closes = [(sc["n"], st["i"]) for sc in real_order["scenes"] for st in sc["steps"] if st.get("closes")]
    assert closes == [_owners_cards()[3]]                  # the thank-you (card 4 since 30 Nov)
    assert all("cue" in st for sc in real_order["scenes"] for st in sc["steps"] if st["do"] == "cue")
    assert isinstance(real_order["stops"], int)           # (a count across the run: reset() keeps it, by design)


# ---- 3: a red stop between card 1's two halves --------------------------------------------------------------------

def test_a_red_stop_between_the_tick_and_the_opening_stops_the_opening(real_order, chromium):  # noqa: F811
    box, opening = _in_box(), _owners_cards()[1]           # card 1 = the page's second tile since 30 Nov (the globe's first)
    before = _state(_globe_done(_ready(real_order)))
    page = _AnsweringPage(chromium, before, mode=None)
    after = _state(_marked(_ready(real_order), nxt=opening, last=box, m1_0=_mark("done")))
    # another phone's red stop, after the tick: one more than the page saw at the press (the count is the server's
    # since its start -- earlier tests in the run leave it above 0, so a fixed 1 could equal it)
    after["order"]["stops"] = int(before["order"].get("stops") or 0) + 1
    page.after = after
    try:
        page.page.click("#card-2")
        page.page.wait_for_timeout(500)
        page.page.click("#card-2")
        _wait_sent(page, 2, ms=6000)
        assert page.sent == [(STEP, {"n": box[0], "i": box[1]})]   # the tick only: no opening
        assert "หยุดแล้ว" in page.toast()
    finally:
        page.close()
