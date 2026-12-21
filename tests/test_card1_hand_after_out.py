"""The debut tour's `hand_after_out` (owner 30 Nov 2026 evening, via chat 3c: "ยกเว้นตอนออกตัวตอนตรงให้ทำเหมือนเดิม จะเริ่มหลัง
เสียงกระแทกและ เพลง catwalk เริ่ม" -- the debut driven by gamepad + staff's boxes after the walk out; app/event_tour.py
`hand_after_out`, `_hand_over`, `walk_music_left_off`).

* absent / false (the tracked file) = card 1 as before: tests/test_ceremony_opening.py and the card 1 tests hold that;
* true: the press, the screen's countdown, the hit, the walk straight out of the box (no turn to the globe) -- then, still,
  the box's latch let go and the card ENDS ("hand_after_out", a good end): no wave, no line, no walk to Khun Miki, no
  handshake, no guests, no card 2; the walk's music left ON (the gamepad's drive goes under it);
* the screen's debut at the box's mouth (CARD1_REVEAL_AT_CORNER): the walk out with its music, the music off for the
  debut, then ON again after the hit;
* the walk out short = as before ("debut_short", the music off);
* the music no card owns any more: off with the red stop and "เริ่มต้นใหม่"; nothing on = nothing sent."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app import event_box, event_host, event_tour, face_mirror
from app.config import settings
from tests.test_ceremony_opening import SHORT, _mark, _run, stage  # noqa: F401 -- `stage`: the fixture, used by name

ROOT = Path(__file__).resolve().parents[1]


def _flag(value=True, face=60):
    target = Path(settings.event_file)
    doc = json.loads(target.read_text(encoding="utf-8"))
    debut = next(s for s in doc["scenes"] if s["id"] == "debut")
    debut["tour"]["hand_after_out"] = value
    debut["wave_face"] = face                            # today's file turns to the globe at the walk out's end
    target.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    event_host.reset()


@pytest.fixture
def music(monkeypatch):
    """The hall screen's walk music on (CATWALK_MUSIC, the ceremony's show mode): every op face_mirror.catwalk gets."""
    ops: list = []
    real = face_mirror.catwalk

    def catwalk(op, track="walk"):
        ops.append(op)
        return real(op, track)

    monkeypatch.setattr(settings, "catwalk_music", True)
    monkeypatch.setattr(face_mirror, "show_mode", lambda: True)
    monkeypatch.setattr(face_mirror, "catwalk", catwalk)
    monkeypatch.setitem(face_mirror._state, "catwalk", None)
    return ops


def test_the_tracked_file_has_it_false_and_only_a_literal_true_is_on():
    doc = json.loads((ROOT / "data" / "events" / "floor1_event.json").read_text(encoding="utf-8"))
    debut = next(s for s in doc["scenes"] if s["id"] == "debut")
    assert debut["tour"]["hand_after_out"] is False and not event_tour.hand_after_out(debut)
    assert not event_tour.hand_after_out({"tour": {"counter": "x"}})        # absent
    assert not event_tour.hand_after_out({"tour": {"hand_after_out": "true"}})
    assert not event_tour.hand_after_out({"tour": {"hand_after_out": 1}})
    assert not event_tour.hand_after_out(None) and not event_tour.hand_after_out({"tour": None})
    assert event_tour.hand_after_out({"tour": {"hand_after_out": True}})


def test_on_card_1_ends_out_of_the_box_still_with_the_latch_gone_and_the_music_on(stage, music):
    box = stage
    _flag(True)
    view = event_tour.ceremony_view("debut", {"reveal": (True, None)})
    assert view["steps_th"][-1] == event_tour.OPENING_TH["hand"] and len(view["steps_th"]) == 3, view["steps_th"]
    assert not view["missing"] and not view["turns"]
    _run(box)
    log = box["log"]
    assert box["press"]["ok"], box["press"]
    assert event_tour.STATE["ended"] == event_tour.HAND_AFTER_OUT == "hand_after_out", event_tour.view()
    assert event_tour.STATE["phase"] == "hand"
    # the walk out alone: one walker, straight (no turn to the globe at its end), nothing after it
    assert [e for e in log if e[0] == "walk"] == [("walk", 1, True)], log
    assert box["routes"] == [[{"forward": 1.0, "speed": event_host.BOX_FORWARD_SPEED, "label": "เดินออกไปข้างหน้า",
                               "short_ok": False}]], box["routes"]
    assert not [e for e in log if e[0] in ("pageant", "line", "arm", "abort")], log
    # out and still: the arm hers again; the card over, nothing holding
    assert event_box.view()["in"] is False and not event_box.held(), event_box.view()
    assert not event_tour.active() and not event_tour.running() and not event_tour.ceremony_running()
    assert event_tour.ceremony_result(event_tour.STATE["seq"]) == (True, event_tour.WHY_TH["hand_after_out"])
    assert _mark()["state"] == "done", _mark()
    # the walk's music: on with the hit, never off after it
    assert music == ["walk"] and face_mirror._state["catwalk"] is not None, music
    v = box["view"]
    assert v["ok"] is True and v["by_hand_th"] == [] and v["hand"] == [] and v["why_th"] == event_tour.WHY_TH["hand_after_out"]
    assert v["steps"][-1] == {"text_th": event_tour.OPENING_TH["hand"], "state": "done"}, v["steps"]
    assert [s["state"] for s in v["steps"]] == ["done"] * len(v["steps"])
    # the red stop after it: the music no card owns is turned off -- and a second stop sends nothing
    asyncio.run(event_host.stop())
    assert music == ["walk", "off"] and face_mirror._state["catwalk"] is None, music
    asyncio.run(event_host.stop())
    assert music == ["walk", "off"], music


def test_at_the_boxs_mouth_the_debut_after_the_walk_out_then_the_music_again(stage, music, monkeypatch):
    """CARD1_REVEAL_AT_CORNER (robot.env): out of the box with its music, the music off for the screen's debut there,
    and on again after its hit (as the walk up to Khun Miki starts it today) -- then the card ends, the music on."""
    box = stage
    monkeypatch.setattr(settings, "card1_reveal_at_corner", True)
    _flag(True)
    view = event_tour.ceremony_view("debut", {"reveal": (True, None)})
    assert view["steps_th"] == [event_tour.OPENING_TH[k] for k in ("walk_out_straight", "reveal_straight", "hand")]
    _run(box, timeout=25.0)
    log = box["log"]
    assert event_tour.STATE["ended"] == "hand_after_out", event_tour.view()
    assert [e for e in log if e[0] == "walk"] == [("walk", 1, True)] and len(box["routes"][0]) == 1, box["routes"]
    kinds = [e[0] for e in log]
    assert kinds.index("walk") < kinds.index("reveal"), log                 # the walk out first, the debut at the mouth
    assert not [e for e in log if e[0] in ("pageant", "line", "arm", "abort")], log
    assert music == ["walk", "off", "walk"] and face_mirror._state["catwalk"] is not None, music
    v = event_tour.view()
    assert [s["text_th"] for s in v["steps"]] == [event_tour.OPENING_TH[k] for k in
                                                   ("walk_out_straight", "reveal_straight", "hand")], v["steps"]
    assert event_box.view()["in"] is False and not event_tour.active()


def test_a_walk_out_short_is_as_ever(stage, music):
    box = stage
    _flag(True)
    box["walkers"][1] = SHORT
    _run(box)
    # tests/test_ceremony_opening.py's box she cannot leave, word for word: cut, failed, the latch as ever
    assert event_tour.STATE["ended"] == "debut_cut" and _mark()["state"] == "failed", event_tour.view()
    assert not [e for e in box["log"] if e[0] in ("pageant", "line", "arm")], box["log"]
    assert event_box.view()["in"] is True and event_box.view()["left"] == "moved"
    assert music[-1] == "off" and face_mirror._state["catwalk"] is None, music


def test_the_restart_turns_the_music_no_card_owns_off_and_sends_nothing_when_none_plays(stage, music):
    from app import ceremony_restart

    box = stage
    _flag(True)
    _run(box)
    assert music == ["walk"]
    done = ceremony_restart._reset_round()
    # off once: by the order's reset inside it (event_order.reset_order, since 30 Nov evening) or by its own line after
    assert music == ["walk", "off"] and face_mirror._state["catwalk"] is None, (done, music)
    done = ceremony_restart._reset_round()
    assert done["walk_music_off"] is False and music == ["walk", "off"], (done, music)
    assert event_tour.walk_music_left_off("test") is False


def test_off_the_card_goes_on_to_the_wave_and_the_tour_as_ever(stage, music):
    """The flag false: the same press waves, says its line and tours, and the music ends with the round's hit."""
    box = stage
    _flag(False)
    _run(box, timeout=25.0)
    log = box["log"]
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    assert ("pageant", "pageant") in log and ("line", "scene_debut", "en") in log
    assert len([e for e in log if e[0] == "walk"]) > 1
    assert box["routes"][0][-1].get("do") == "turn" and box["routes"][0][-1]["face"] == 60.0   # the turn to the globe
    assert music[-1] == "hit" and face_mirror._state["catwalk"] is None, music


# ---- chosen at the press (owner 30 Nov evening: "งั้นก็ทั้งสอง การ์ด1 แบบเดิม และจอย") ----------------------------------

@pytest.fixture
def rows(monkeypatch):
    from app import turnlog

    got: list = []
    real = turnlog.record

    def record(event, **kw):
        got.append(dict(kw, event=event))
        return real(event, **kw)

    monkeypatch.setattr(turnlog, "record", record)
    return got


def _pressed(rows):
    return [r for r in rows if r["event"] == "event_tour" and r.get("phase") == "pressed"][-1]


def test_the_press_says_the_gamepad_way_and_the_file_says_nothing(stage, music, rows):
    """The file's default false; the press's own {hand_after_out: true}: card 1 ends out of the box, the view and the
    turnlog say which way ran and who chose it."""
    box = stage
    _flag(False)
    _run(box, hand_after_out=True)
    assert event_tour.STATE["ended"] == "hand_after_out", event_tour.view()
    assert [e for e in box["log"] if e[0] == "walk"] == [("walk", 1, True)]
    assert not [e for e in box["log"] if e[0] in ("pageant", "line", "arm")], box["log"]
    v = box["view"]
    assert v["hand_after_out"] is True and v["hand_from"] == "press"
    assert _pressed(rows)["mode"] == "hand" and _pressed(rows)["mode_from"] == "press"
    order = [r for r in rows if r["event"] == "event_order" and r.get("do") == "opening"]
    assert order and order[-1]["via"] == "press_hand", order


def test_the_press_says_the_automatic_way_over_a_file_that_says_the_gamepad(stage, music, rows):
    box = stage
    _flag(True)
    _run(box, timeout=25.0, hand_after_out=False)
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    assert ("pageant", "pageant") in box["log"] and len([e for e in box["log"] if e[0] == "walk"]) > 1
    assert box["view"]["hand_after_out"] is False and box["view"]["hand_from"] == "press"
    assert _pressed(rows)["mode"] == "auto" and _pressed(rows)["mode_from"] == "press"


def test_a_press_that_says_nothing_takes_the_files_way(stage, music, rows):
    box = stage
    _flag(True)
    _run(box)
    assert event_tour.STATE["ended"] == "hand_after_out" and box["view"]["hand_from"] == "file"
    assert _pressed(rows)["mode"] == "hand" and _pressed(rows)["mode_from"] == "file"


def test_the_way_is_the_openings_alone(stage):
    """{hand_after_out} on any other step of the order is refused, as {without_screen} is."""
    from app import event_order

    async def go(at, **kw):
        return await event_order.press(*at, **kw)

    scenes = event_order._scenes()
    other = next(((sc["n"], st["i"]) for sc in scenes or [] for st in sc["steps"] if st.get("do") not in ("opening",)),
                 None)
    if other is None:
        pytest.skip("no ceremony order on this machine: the refusal of {hand_after_out} off the opening is NOT checked here")
    for value in (True, False):
        out = asyncio.run(go(other, hand_after_out=value))
        assert out["ok"] is False and out["error"] == "bad_step", out


def test_the_endpoint_carries_the_way_and_refuses_what_is_not_one(monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server, event_order

    seen = []

    async def press(n, i, *, without_screen=False, hand_after_out=None):
        seen.append((n, i, without_screen, hand_after_out))
        return {"ok": True, "n": n, "i": i}

    monkeypatch.setattr(event_order, "press", press)
    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(event_control_server.app) as client:
        client.get("/ceremony-control?key=staff-secret")
        for body, want in (({"n": 1, "i": 2, "hand_after_out": True}, True),
                           ({"n": 1, "i": 2, "hand_after_out": False}, False), ({"n": 1, "i": 2}, None)):
            r = client.post("/ceremony/order/step", json=body)
            assert r.status_code == 200 and seen[-1] == (1, 2, False, want), (r.status_code, r.text, seen)
        r = client.post("/ceremony/order/step", json={"n": 1, "i": 2, "hand_after_out": "yes"})
        assert r.status_code == 400 and len(seen) == 3
