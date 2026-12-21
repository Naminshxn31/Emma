"""The cards page's "where" line for "The lobby lights are off/on." (26 Nov ~09:00): with card 2 on and the server's
`after_lights` on that step (the robot switches those lights and says the line itself once they read back --
event_order._lights_confirm), the line says Emma says it herself; the press button stays for when the switches did not
answer. Card 2 off, or no `after_lights`: "ทีมงานต้องกดเอง" as before."""
from __future__ import annotations

from tests.test_ceremony_cards import STEP, _marked, _one_step, _ready, real_order  # noqa: F401 -- `real_order`
from tests.test_event_order_page import Page, _mark, _state, chromium  # noqa: F401 -- `chromium`: the fixture


def _doc(real_order, follow_on, flag=True):
    at = _one_step(lambda st: st.get("cue") == "s08_l08")
    order = _marked(_ready(real_order), nxt=at, last=(at[0], at[1] - 1),
                    m1_0=_mark("done"), m1_1=_mark("done"), m1_2=_mark("done"))
    for sc in order["scenes"]:
        for st in sc["steps"]:
            if flag and (sc["n"], st["i"]) == tuple(at):
                st["after_lights"] = True
    doc = _state(order)
    doc["follow"] = {"on": follow_on, "paused": False, "manual_cues": ["s08_l08", "s08_l12", "s08_l16"]}
    return doc, at


def test_card_2_on_says_emma_says_it_herself_and_keeps_the_button(real_order, chromium):  # noqa: F811
    doc, at = _doc(real_order, True)
    page = Page(chromium, doc, mode=None)
    try:
        text = page.text("#cardsWhere")
        assert "Emma พูดเอง" in text and "ทีมงานต้องกดเอง" not in text
        page.page.click("#cardsWhere button")
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": at[0], "i": at[1]})]
    finally:
        page.close()


def test_card_2_off_or_no_flag_is_the_staffs_as_before(real_order, chromium):  # noqa: F811
    for doc, _ in (_doc(real_order, False), _doc(real_order, True, flag=False)):
        page = Page(chromium, doc, mode=None)
        try:
            text = page.text("#cardsWhere")
            assert "ทีมงานต้องกดเอง" in text and "Emma พูดเอง" not in text
        finally:
            page.close()
