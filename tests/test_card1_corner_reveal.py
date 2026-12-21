"""Card 1's new order (owner 27 Nov: "ปิดม่าน ปิดไฟ แล้วหุ่นตรงมาจนถึงจุดโค้ง ค่อยขึ้นเพลงกับภาพ เพราะต้องให้คนปิดกล่องก่อน แล้ว
คนก็ต้องรอหุ่นเดินออกมาก่อน พอถึงจุดโค้งก็ตามซีนเดิมอาจจะต้องรอเสียงเปิดกลับคลิปเปิดก่อน แล้วจะไม่มีเสียงเดิน catwalk ตอนแรก
จากนั้นก็เดินตรงไปหามิกิที่หน้าเคาร์เตอร์ ก็มีเสียงเพลง เพลงดับก็ทักทายปกติ" + "จุดเดิมทำเลย"): CARD1_REVEAL_AT_CORNER --
out of the box first in silence, the screen's debut at the corner, on its hit the wave and the line with no catwalk
music, the music on the walk to Khun Miki and off before his hand. Off (the default) = the debut's hit walks her out."""
from __future__ import annotations

import asyncio
import time

import pytest

from app import event_tour
from app.config import settings
from tests.test_card1_lights import _red_stop                      # noqa: F401
from tests.test_ceremony_opening import _run, _until, stage  # noqa: F401 -- `stage`: the fixture


@pytest.fixture
def corner(stage, monkeypatch):
    box = stage
    monkeypatch.setattr(settings, "card1_reveal_at_corner", True)

    def music(op, **kw):
        box["log"].append(("music", op, kw.get("track")))
        return True

    monkeypatch.setattr(event_tour, "music", music)
    return box


def _index(log, pred):
    return next((i for i, e in enumerate(log) if pred(e)), None)


def test_off_by_default():
    assert settings.card1_reveal_at_corner is False


def test_out_of_the_box_first_then_the_debut_at_the_corner_then_the_wave(corner):
    box = corner
    _run(box, timeout=30.0)
    log = box["log"]
    res = box["press"]["result"]
    assert box["press"]["ok"] and res["reveal_at_corner"] is True and res["reveal"] is False, box["press"]
    out = _index(log, lambda e: e[0] == "walk")
    reveal = _index(log, lambda e: e == ("reveal", "start"))
    wave = _index(log, lambda e: e[0] == "pageant")
    line = _index(log, lambda e: e[0] == "line")
    assert out is not None and reveal is not None and out < reveal, log
    assert wave is not None and line is not None and reveal < wave and reveal < line, log
    # the catwalk music with the walk out (owner 27 Nov rehearsal: "ตอนเปิดที่หุ่นเดินออกมาอยากให้เพลง catwalk เปิดด้วย"),
    # down at the corner before the screen's debut, none on its hit
    out_music = _index(log, lambda e: e[0] == "music" and e[1] == "walk")
    off = _index(log, lambda e: e[0] == "music" and e[1] == "off")
    assert out_music is not None and out_music < out, log
    assert off is not None and out < off < reveal, log
    assert not [e for e in log[reveal:line] if e[0] == "music" and e[1] == "walk"], log
    # the music again on the walk to Khun Miki, off before his hand ("เพลงดับก็ทักทายปกติ")
    to_miki = next((i for i, e in enumerate(log) if i > line and e[0] == "music" and e[1] == "walk"), None)
    second_walk = _index(log, lambda e: e[0] == "walk" and e[1] == 2)
    assert to_miki is not None and second_walk is not None, log
    hit = next((i for i, e in enumerate(log) if i > line and e[0] == "music" and e[1] == "hit"), None)
    hand = _index(log, lambda e: e == ("arm", "handshake"))
    assert hit is not None and hand is not None and to_miki < hit < hand, log
    rows = [(r["key"], r["state"]) for r in event_tour.STATE["opening"]]
    assert rows == [("walk_out_quiet", "done"), ("reveal_corner", "done"), ("wave", "done")], rows
    assert event_tour.STATE["ended"] == "done"


def test_a_screen_that_refuses_at_the_corner_does_not_stop_the_card(corner):
    """She is out, the room waits: the wave and the line go on, its row says why ("ถ้าติดก็คือจบเลย")."""
    box = corner
    box["start"] = {"ok": False, "why": "no_screen"}
    _run(box, timeout=30.0)
    log = box["log"]
    assert any(e[0] == "pageant" for e in log) and any(e[0] == "line" for e in log), log
    row = next(r for r in event_tour.STATE["opening"] if r["key"] == "reveal_corner")
    assert row["state"] == "cut" and "จอเปิดตัวไม่เริ่ม" in (row["note_th"] or "")
    assert event_tour.STATE["ended"] == "done"


def test_a_red_stop_in_the_countdown_at_the_corner_ends_it_with_no_wave(corner):
    box = corner
    box["impact_in"] = 3.0

    async def stop_in_the_countdown(b):
        assert await _until(lambda: ("reveal", "start") in b["log"])
        await asyncio.sleep(0.3)
        await _red_stop()

    _run(box, then=stop_in_the_countdown, timeout=30.0)
    log = box["log"]
    assert not [e for e in log if e[0] in ("pageant", "line")], log
    assert len([e for e in log if e[0] == "walk"]) == 1
    assert event_tour.STATE["ended"] == "staff"


@pytest.mark.parametrize("why", ["call_ended", "red_stop", None])
def test_the_ceremony_call_dropping_in_the_countdown_at_the_corner_does_not_end_it(corner, monkeypatch, why):
    """Review 27 Nov: at the corner she is OUT already. The ceremony's call dropping under the countdown (Wi-Fi, the face
    reloading) took the screen's debut down ("call_ended") and ended card 1 as "reveal_cut": no wave, no Khun Miki --
    against the owner's rule "เดินให้เสร็จแม้กรณีไม่มีไวไฟหรือหลุด". Now it goes on as a screen refusing there does. Taken
    down for anything else (the red stop's own cut, not known) = the card ends, as before."""
    from tests.ceremony_app import ceremony_off, ceremony_on

    box = corner
    box["impact_in"] = 1.5
    monkeypatch.setattr(event_tour, "_reveal_down_why", lambda run: why)

    async def drop_in_the_countdown(b):
        assert await _until(lambda: ("reveal", "start") in b["log"])
        await asyncio.sleep(0.2)
        if why == "call_ended":
            ceremony_off()                               # the call drops ...
        b["screen_stop"]()                               # ... and the screen's debut is taken down with it
        await asyncio.sleep(0.3)
        if why == "call_ended":
            ceremony_on()                                # re-dialled

    _run(box, then=drop_in_the_countdown, timeout=30.0)
    log = box["log"]
    row = next(r for r in event_tour.STATE["opening"] if r["key"] == "reveal_corner")
    if why == "call_ended":
        assert any(e[0] == "pageant" for e in log) and any(e[0] == "line" for e in log), log
        assert any(e[0] == "walk" and e[1] == 2 for e in log), log              # on to Khun Miki
        assert row["state"] == "cut" and row["note_th"] == event_tour.REVEAL_LOST_TH, row
        assert event_tour.STATE["ended"] == "done", event_tour.STATE["ended"]
    else:
        assert not [e for e in log if e[0] in ("pageant", "line")], log
        assert event_tour.STATE["ended"] == "reveal_cut", event_tour.STATE["ended"]


def test_the_down_why_is_what_the_screen_hook_recorded():
    """event_tour._reveal_down_why reads ceremony_reveal's own record, as face_mirror's stop hooks write it (the call over
    = "call_ended")."""
    from app import ceremony_reveal, face_mirror

    ceremony_reveal.reset()
    try:
        now = time.monotonic()
        ceremony_reveal._state["runs"]["debut-9"] = {"run": "debut-9", "sent": now, "impact_at": now + 5.0,
                                                     "ends_at": now + 8.0, "zero_at": now + 4.0, "down": None,
                                                     "why": None}
        ceremony_reveal._state["current"] = "debut-9"
        assert event_tour._reveal_down_why("debut-9") is None
        face_mirror._stopped("call_ended")
        assert ceremony_reveal.cancelled_before_impact("debut-9")
        assert event_tour._reveal_down_why("debut-9") == "call_ended"
        assert event_tour._reveal_down_why("nope") is None
    finally:
        ceremony_reveal.reset()


def test_the_staff_page_says_the_new_order_before_the_press(corner):
    view = event_tour.ceremony_view("debut", {"ready": (True, None), "warnings": [], "line": "ok"})
    assert view["steps_th"][:3] == [event_tour.OPENING_TH["walk_out_quiet"], event_tour.OPENING_TH["reveal_corner"],
                                    event_tour.OPENING_TH["wave"]]
