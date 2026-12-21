"""Scene 8's lines switch the lobby lights for real (owner 26 Nov 2026 ~01:30, after a stand-in Khun Miki asked her to:
"อยากให้เชื่อมตอนคุย ไม่เห็นปิดเปิดไฟได้"). In the rehearsal at 01:11 she said "Turning off the lobby lights now" and nothing
switched: the lights were the staff's.

app/event_order.py `_play_cue` -> `_lights_for_cue`: once s08_l06 / s08_l10 has STARTED (pressed, or played by card 2's
follow -- both come through `_play_cue`), event_tour.lights_now("lobby_off" / "lobby_on"); when every switch read back as
asked ("done"), the confirm tick after the line in its scene is marked done (so "…เรียบร้อยแล้วค่ะ" may follow). Anything
else leaves the tick to staff. A refused line switches nothing; any other line switches nothing."""
from __future__ import annotations

import asyncio
import json

import pytest

from app import event_order, event_script, event_tour
from app.config import settings
from tests.test_event_order import _signed, call, calls, event, rows  # noqa: F401 -- fixtures

SCRIPT = {"format": event_script.FORMAT, "host_th": "คุณมิกิ", "cues": [
    _signed({"id": "s08_l06", "scene": 8, "th": "กำลังปิดไฟล็อบบี้ค่ะ", "numbers": []}),
    _signed({"id": "s08_l08", "scene": 8, "th": "ปิดไฟเรียบร้อยแล้วค่ะ", "numbers": []}),
    _signed({"id": "s08_l10", "scene": 8, "th": "กำลังเปิดไฟล็อบบี้ค่ะ", "numbers": []}),
    _signed({"id": "s08_l12", "scene": 8, "th": "เปิดไฟเรียบร้อยแล้วค่ะ", "numbers": []}),
    _signed({"id": "s02_l03", "scene": 2, "th": "สวัสดีค่ะ", "numbers": []}),
], "order": [
    {"n": 2, "title_th": "ทัก", "steps": [{"do": "cue", "cue": "s02_l03"}]},
    {"n": 8, "title_th": "ไฟ", "steps": [
        {"do": "cue", "cue": "s08_l06"},
        {"do": "manual", "label_th": "ดับแล้ว"},
        {"do": "cue", "cue": "s08_l08"},
        {"do": "cue", "cue": "s08_l10"},
        {"do": "manual", "label_th": "สว่างแล้ว"},
        {"do": "cue", "cue": "s08_l12"},
    ]},
]}


@pytest.fixture
def lights(event, monkeypatch):
    """Our scene-8 script as the ceremony's file, and lights_now faked: `answer` is what it says; `asked` its moments."""
    with open(settings.ceremony_file, "w", encoding="utf-8") as fh:
        json.dump(SCRIPT, fh, ensure_ascii=False)
    event_script.reset()
    event_order.reset()
    seen = {"asked": [], "answer": {"state": "done", "done": 3, "of": 3}}

    async def lights_now(name, cap=None):
        seen["asked"].append(name)
        return dict(seen["answer"], moment=name)

    monkeypatch.setattr(event_tour, "lights_now", lights_now)
    return seen


def _press_and_settle(n, i):
    async def go():
        result = await event_order.press(n, i)
        for _ in range(50):                               # the lights run in the background after the line started
            if not event_order._lights_tasks:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0)
        return result
    return asyncio.run(go())


def _mark(n, i):
    return (event_order.STATE["marks"].get(event_order._key(n, i)) or {}).get("state")


def test_the_lights_off_line_switches_them_and_ticks_the_confirm(lights, calls, call, rows):
    assert _press_and_settle(8, 0)["ok"]
    assert lights["asked"] == ["lobby_off"]
    assert _mark(8, 1) == "done"                                     # "ดับแล้ว" ticked by the read-back
    row, = [r for r in rows if r["event"] == "ceremony_lights"]
    assert row["state"] == "done" and row["tick"] == [8, 1] and row["moment"] == "lobby_off"


def test_the_lights_on_line_ticks_its_own_confirm(lights, calls, call, rows):
    assert _press_and_settle(8, 3)["ok"]
    assert lights["asked"] == ["lobby_on"] and _mark(8, 4) == "done" and _mark(8, 1) is None


@pytest.mark.parametrize("state", ["partial", "failed", "none"])
def test_not_every_switch_read_back_leaves_the_tick_to_staff(lights, calls, call, rows, state):
    lights["answer"] = {"state": state, "done": 1, "of": 3}
    assert _press_and_settle(8, 0)["ok"]
    assert lights["asked"] == ["lobby_off"] and _mark(8, 1) is None


def test_another_line_switches_nothing(lights, calls, call, rows):
    assert _press_and_settle(2, 0)["ok"]
    assert lights["asked"] == []


def test_a_refused_line_switches_nothing(lights, calls, call, rows, monkeypatch):
    from app import event_cues

    async def refused(cue_id, *, by="staff", show=None):
        return {"ok": False, "error": "busy", "error_th": "ยุ่งอยู่"}

    monkeypatch.setattr(event_cues, "play", refused)
    _press_and_settle(8, 0)
    assert lights["asked"] == [] and _mark(8, 1) is None


def test_the_follow_path_comes_through_the_same_place():
    # card 2's follow plays a matched line with the staff's own press (ceremony_follow._play -> event_order.press ->
    # _dispatch -> _play_cue): one hook covers both
    import inspect

    src = inspect.getsource(event_order._play_cue)
    assert "_lights_for_cue(cue_id)" in src and src.index("event_cues.play(") < src.index("_lights_for_cue(cue_id)")
