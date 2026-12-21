"""The cards page's "ตั้งตำแหน่งที่แท่น" (owner 27 Nov before the rehearsal: "ไม่เห็นมีให้กดเลย กดตรงไหน"): after a boot the
board's pose was 1.6 m off the dock with Q 58 -- not "lost" by the board, yet card 1 not pressable (event_tour
`place_th`: not on the board's map) and the button that fixes it hidden. It shows while card 1 is held by where she
stands, as well as for the board's "lost"; never while the wheels turn."""
from __future__ import annotations

from tests.test_ceremony_cards import _ready, real_order  # noqa: F401 -- `real_order`: the fixture
from tests.test_event_order_page import Page, _state, chromium  # noqa: F401 -- `chromium`: the fixture

PLACE = "หุ่นไม่อยู่บนแผนที่ของบอร์ด (เลเซอร์ตรง 0.20) — เข็นเข้าแท่นแล้วกด 'ตั้งตำแหน่งที่แท่น'"


def _held(order: dict, place: str | None) -> dict:
    o = _ready(order)
    for sc in o["scenes"]:
        for st in sc["steps"]:
            if st.get("do") == "opening":
                st["opening"] = dict(st.get("opening") or {}, place_th=place)
    return o


def test_card_1_held_by_its_place_shows_the_dock_pose_button(real_order, chromium):  # noqa: F811
    page = Page(chromium, _state(_held(real_order, None)), mode="cards")
    try:
        assert not page.visible("#dockPoseBtn")                       # the board not lost, card 1 free: no button
        page.redraw(_state(_held(real_order, PLACE)))
        page.redraw(_state(_held(real_order, PLACE)))                 # (the walk card reads the order's last word)
        assert page.visible("#dockPoseBtn") and "ตั้งตำแหน่งที่แท่น" in page.text("#dockPoseBtn")
        moving = _state(_held(real_order, PLACE), walk={
            "enabled": True, "run": {"id": "r1", "spot": "dock", "name_th": "แท่น", "state": "walking", "kind": None},
            "health": {"known": True, "board": True, "battery": 82, "charging": False, "q": 78, "lost": False,
                       "low_battery": False, "docking": "not_on_dock"}})
        page.redraw(moving)
        assert not page.visible("#dockPoseBtn")                       # never while she walks
    finally:
        page.close()
