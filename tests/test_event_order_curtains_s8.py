"""Scene 8's curtains (owner 26 Nov ~17:51 through the walking chat: "ในฉาก 8 ... มิกิ ก็ทำตามเลย เหมือนไฟ"; then ~18:45 on
"The curtains are open." 35 s later: "มันนานไปไหม ก็บอกม่านกำลังเปิด ... แล้วก็ปล่อยมันทำงาน หุ่นก็กลับมาคุยต่อเหมือนเดิม").
Once "Opening the lobby curtains now" (s08_l14) has started -- pressed or played by card 2, both through `_play_cue` --
both curtains are sent open (event_tour.curtains_now: RF with its own Config, VENUE_DEVICES stays off, so the order's
device step stays hidden and card 2's pointer is never held by it), and the staff's confirm tick and "The curtains are
open." (s08_l16) are taken at once, UNSAID: card 2 goes on with his next question. A curtain that sent nothing, a fresh
order meanwhile, or a machine that cannot send them = the tick and the line stay staff's, as rehearsed."""
from __future__ import annotations

import asyncio
import json

import pytest

from app import ceremony_follow, event_cues, event_order, event_script, event_tour
from app.config import settings
from tests.test_event_order import _signed, call, calls, event, rows  # noqa: F401 -- fixtures

SCRIPT = {"format": event_script.FORMAT, "host_th": "คุณมิกิ", "cues": [
    _signed({"id": "s08_l12", "scene": 8, "th": "เปิดไฟเรียบร้อยแล้วค่ะ", "numbers": []}),
    _signed({"id": "s08_l14", "scene": 8, "th": "กำลังเปิดผ้าม่านค่ะ", "numbers": []}),
    _signed({"id": "s08_l16", "scene": 8, "th": "เปิดผ้าม่านเรียบร้อยแล้วค่ะ", "numbers": []}),
    _signed({"id": "s09_l02", "scene": 9, "th": "เชิญรับชมค่ะ", "numbers": []}),
], "order": [
    {"n": 8, "title_th": "ม่าน", "steps": [
        {"do": "cue", "cue": "s08_l12"},
        {"do": "cue", "cue": "s08_l14"},
        {"do": "device", "device": "lobby_curtains", "action": "open"},   # hidden: VENUE_DEVICES off
        {"do": "manual", "label_th": "ผ้าม่านเปิดเสร็จ"},
        {"do": "cue", "cue": "s08_l16"},
    ]},
    {"n": 9, "title_th": "Story", "steps": [{"do": "cue", "cue": "s09_l02"}]},
]}
KINDS = {"s08_l12": {"kind": "manual"}, "s08_l14": {"kind": "host"}, "s08_l16": {"kind": "manual"},
         "s09_l02": {"kind": "host"}}


@pytest.fixture
def curtains(event, monkeypatch):
    with open(settings.ceremony_file, "w", encoding="utf-8") as fh:
        json.dump(SCRIPT, fh, ensure_ascii=False)
    event_script.reset()
    event_order.reset()
    seen = {"asked": [], "answer": {"ok": True, "done": 2, "of": 2}, "ready": True, "played": []}

    async def curtains_now(want, by="staff"):
        seen["asked"].append((want, by))
        return dict(seen["answer"], want=want)

    async def play(cand, res, by, skipped=None):
        seen["played"].append((cand, by))
        return {"ok": True}

    monkeypatch.setattr(event_tour, "curtains_now", curtains_now)
    monkeypatch.setattr(event_tour, "curtains_ready", lambda: seen["ready"])
    monkeypatch.setattr(event_order, "LIGHTS_CONFIRM_SETTLE_S", 0.0)
    monkeypatch.setattr(event_order, "LIGHTS_CONFIRM_PAUSE_S", 0.0)
    monkeypatch.setattr(event_cues, "line_audible", lambda now=None: False)
    monkeypatch.setattr(ceremony_follow, "_host_talking", lambda: False)
    monkeypatch.setattr(ceremony_follow, "lines", lambda: KINDS)
    monkeypatch.setattr(ceremony_follow, "_play", play)
    monkeypatch.setitem(ceremony_follow.STATE, "on", True)
    monkeypatch.setitem(ceremony_follow.STATE, "paused", False)
    event_order.CURTAINS_RAN.clear()
    yield seen
    event_order.CURTAINS_RAN.clear()


def _press_and_wait(n, i, during=None):
    async def go():
        result = await event_order.press(n, i)
        if during is not None:
            await asyncio.sleep(0)
            got = during()
            if asyncio.iscoroutine(got):
                await got
        for _ in range(300):
            if not event_order._lights_tasks:
                break
            await asyncio.sleep(0.01)
        return result
    return asyncio.run(go())


def _mark(n, i):
    return (event_order.STATE["marks"].get(event_order._key(n, i)) or {}).get("state")


def test_her_curtains_line_opens_them_and_she_goes_on_without_saying_they_are_open(curtains, calls, call, rows):
    assert _press_and_wait(8, 1)["ok"]
    assert curtains["asked"] == [("open", "scene8")]
    assert _mark(8, 3) == "done" and _mark(8, 4) == "done"           # the tick and "…are open": taken at once
    assert curtains["played"] == [] and [c[1] for c in calls if c[0] == "cue"] == ["s08_l14"]   # never said
    assert event_order.CURTAINS_RAN["s08_l14"][1] == "sent"
    sent, = [r for r in rows if r["event"] == "ceremony_curtains"]
    assert sent["ok"] and sent["want"] == "open" and sent["cue"] == "s08_l14"
    # card 2's next question is the Story's: nothing of scene 8 left in front of it
    assert asyncio.run(event_order.snapshot())["next"] == [9, 0]


def test_the_device_step_stays_hidden(curtains):
    snap = asyncio.run(event_order.snapshot())
    sc8 = next(sc for sc in snap["scenes"] if sc["n"] == 8)
    assert [st["do"] for st in sc8["steps"]] == ["cue", "cue", "manual", "cue"]   # VENUE_DEVICES off: no device step
    # (and the cards page is not told she says "…are open" herself: she never does)
    assert not next(st for st in sc8["steps"] if st["i"] == 4).get("after_lights")


def test_a_machine_that_cannot_send_them_leaves_everything_to_staff(curtains, calls, call, rows):
    curtains["ready"] = False
    assert _press_and_wait(8, 1)["ok"]
    assert curtains["asked"] == [] and _mark(8, 3) is None and _mark(8, 4) is None


def test_a_curtain_that_sent_nothing_ticks_and_says_nothing(curtains, calls, call, rows):
    curtains["answer"] = {"ok": False, "done": 1, "of": 2}
    assert _press_and_wait(8, 1)["ok"]
    assert curtains["asked"] == [("open", "scene8")] and _mark(8, 3) is None and _mark(8, 4) is None
    assert "s08_l14" not in event_order.CURTAINS_RAN


def test_a_fresh_order_while_they_were_sent_takes_nothing(curtains, calls, call, rows, monkeypatch):
    async def curtains_now(want, by="staff"):
        event_order.STATE["gen"] += 1                                       # "เริ่มลำดับใหม่" meanwhile
        return {"ok": True, "done": 2, "of": 2, "want": want}

    monkeypatch.setattr(event_tour, "curtains_now", curtains_now)
    assert _press_and_wait(8, 1)["ok"]
    assert _mark(8, 3) is None and _mark(8, 4) is None and not event_order.CURTAINS_RAN


def test_another_line_sends_nothing(curtains, calls, call, rows):
    assert _press_and_wait(8, 0)["ok"]
    assert curtains["asked"] == []
