"""Card 2 pressed by staff after card 1 ended without starting it (owner 1 Dec ~07:35, verbatim: "ทำไมทักมิกิเสร็จ ถึงพูด allow me
เลย เพราะจะขับจอยไปทักแขกก่อนแล้วพอถึงจุดที่การ์ด 2 จะกดพูด"): card 1 ending at Khun Miki (`end_at_counter`) or out of the box
(`hand_after_out`) does not start card 2; staff drive to the guests by gamepad, and THEIR press of card 2 (the `follow`
step) says the opener (`card2_open`, "Allow me to introduce myself once again…") -- once per order round, only after card 1
is done, only on a fresh start of card 2. app/event_order.press."""
import asyncio

import pytest

from app import event_order
from tests.test_card_two_after_card_one import SCENES, order  # noqa: F401 -- the fixture


@pytest.fixture
def opener(order, monkeypatch):  # noqa: F811
    said = []

    async def card_two_opener():
        said.append(1)
        return {"ok": True}

    monkeypatch.setattr(event_order, "_card_two_opener", card_two_opener)
    monkeypatch.setitem(event_order.STATE, "gen", 7)
    monkeypatch.setitem(event_order.STATE, "opener_gen", None)
    monkeypatch.setattr(event_order, "_find", lambda scenes, n, i: next(
        st for sc in scenes if sc["n"] == n for st in sc["steps"] if st["i"] == i))
    order["said"] = said
    return order


def test_staffs_press_of_card_2_after_card_1_says_the_opener_once(opener):
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}           # card 1 done (ended at Khun Miki)
    got = asyncio.run(event_order.press(1, 2))
    assert got["ok"] and got.get("opener") == {"ok": True} and opener["said"] == [1]
    assert opener["runs"] == [(1, 2, "press", None)]
    # card 2 pressed again (stopped, pressed again): no second opener in the same round
    opener["marks"][event_order._key(1, 2)] = {"state": "failed"}
    asyncio.run(event_order.press(1, 2))
    assert opener["said"] == [1]


def test_no_opener_without_card_1_or_once_card_2_runs(opener):
    asyncio.run(event_order.press(1, 2))                                  # card 1 never ran this round
    assert opener["said"] == []
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}
    opener["marks"][event_order._key(1, 2)] = {"state": "running"}       # card 2 already started (by itself)
    asyncio.run(event_order.press(1, 2))
    assert opener["said"] == []


def test_the_automatic_start_marks_the_round_too(opener):
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}
    assert asyncio.run(event_order.follow_after_opening())["ok"] and opener["said"] == [1]
    opener["marks"][event_order._key(1, 2)] = {"state": "failed"}        # (stopped, then pressed by staff)
    asyncio.run(event_order.press(1, 2))
    assert opener["said"] == [1]


def test_a_new_round_may_say_it_again(opener, monkeypatch):
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}
    asyncio.run(event_order.press(1, 2))
    event_order.STATE["gen"] = 8                                         # (the order reset: a new round)
    opener["marks"][event_order._key(1, 2)] = {"state": "failed"}
    asyncio.run(event_order.press(1, 2))
    assert opener["said"] == [1, 1]


def test_other_steps_never_say_it(opener):
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}
    asyncio.run(event_order.press(2, 0))
    assert opener["said"] == []


def test_card_2s_first_line_pressed_while_the_opener_is_due_is_card_2s_press(opener, monkeypatch):
    """1 Dec 07:50: staff pressed "Hello, Khun Miki…" (s02_l03, the line the opener stands for) from the card-2 lines list
    after card 1 ended at Khun Miki -- the opener never played. Now that press is card 2's own: the follow step + opener."""
    monkeypatch.setattr(event_order, "_opener_pair", lambda: ("s02_l03", "s02_l05"))
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}
    got = asyncio.run(event_order.press(2, 0))                            # scene 2, step 0 = s02_l03
    assert got["ok"] and opener["runs"] == [(1, 2, "press", None)] and opener["said"] == [1]
    # said once: pressed again it is the line itself
    asyncio.run(event_order.press(2, 0))
    assert opener["runs"][-1][:2] == (2, 0) and opener["said"] == [1]


def test_the_first_line_is_itself_when_no_opener_is_due(opener, monkeypatch):
    monkeypatch.setattr(event_order, "_opener_pair", lambda: ("s02_l03", "s02_l05"))
    asyncio.run(event_order.press(2, 0))                                  # no card 1 this round
    assert opener["runs"] == [(2, 0, "press", None)] and opener["said"] == []
    opener["marks"][event_order._key(1, 1)] = {"state": "done"}
    opener["marks"][event_order._key(1, 2)] = {"state": "running"}       # card 2 already started
    asyncio.run(event_order.press(2, 0))
    assert opener["runs"][-1][:2] == (2, 0) and opener["said"] == []


def test_a_talk_press_ends_the_walks_music_and_card_1s_press_does_not(opener, monkeypatch):
    """1 Dec ~07:55 (owner: "พอเดินไปจอดแล้วกดบทคุย เพลง catwalk ยังเล่นอยู่"): a line / card 2 pressed turns the walk's music off
    (event_tour.walk_music_left_off, which sends nothing when none plays); card 1's own press does not."""
    from app import event_tour

    off = []
    monkeypatch.setattr(event_tour, "walk_music_left_off", lambda why: off.append(why) or True)
    asyncio.run(event_order.press(2, 0))                                  # a line
    asyncio.run(event_order.press(1, 2))                                  # card 2
    assert off == ["talk_press", "talk_press"]
    asyncio.run(event_order.press(1, 1))                                  # card 1 (the opening)
    assert off == ["talk_press", "talk_press"]

    def boom(why):
        raise RuntimeError("mirror")

    monkeypatch.setattr(event_tour, "walk_music_left_off", boom)
    assert asyncio.run(event_order.press(2, 0))["ok"]                     # the press stands
