"""The debut tour's `end_at_counter` (owner 30 Nov 2026 23:24, via chat 86: "card 1's walk goes only up to Khun Miki --
the guest-greeting part comes out (they'll drive to the guests by joystick)"; app/event_tour.py `planned`, `_tour`,
DONE_AT_COUNTER).

* true (the tracked file, the owner's now): the automatic card 1 is the box, the straight line, the turn in, Khun Miki's
  handshake and his line -- then it ENDS ("done_at_counter", the round as planned): no guest, no walk to card 2's spot,
  no to_end rescue, and card 2 starts by itself there as after a whole round (`_card_two`);
* the walk music: Khun Miki's handshake takes it down with its hit, as ever -- no second sting at the end;
* false = the whole round as before (tests/test_ceremony_opening.py walks the rehearsed file's);
* the phone says it before (ceremony_view) and after (the view); the simulator follows it (floor_sim.tour_sequences)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app import event_box, event_host, event_order, event_tour, face_mirror
from app.config import settings
from tests.test_card1_hand_after_out import music  # noqa: F401 -- the fixture, used by name
from tests.test_ceremony_opening import _run, stage  # noqa: F401 -- `stage`: the fixture, used by name

ROOT = Path(__file__).resolve().parents[1]


def _at_counter(value=True):
    target = Path(settings.event_file)
    doc = json.loads(target.read_text(encoding="utf-8"))
    debut = next(s for s in doc["scenes"] if s["id"] == "debut")
    debut["tour"]["end_at_counter"] = value
    target.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    event_host.reset()


def test_the_tracked_file_ends_card_1_at_khun_miki():
    doc = json.loads((ROOT / "data" / "events" / "floor1_event.json").read_text(encoding="utf-8"))
    debut = next(s for s in doc["scenes"] if s["id"] == "debut")
    assert debut["tour"]["end_at_counter"] is True                       # the owner's, 30 Nov 23:24
    assert debut["tour"]["hand_after_out"] is False                      # the joystick tile's own, unchanged
    spots = event_host._normalise(doc, {})["spots"]
    tour = event_tour.parse(debut["tour"], spots)
    assert tour["end_at_counter"] is True and tour["guests"] == ["greet_1", "greet_2"]   # the guests kept for "false"
    plan = event_tour.planned(tour, spots)
    assert [(s["kind"], s["spot"]) for s in plan["steps"]] == [("walk", "globe_miki"), ("handshake", "globe_miki")]
    assert plan["end_at_counter"] is True and plan["missing"] == [] and plan["guests_ok"] and not plan["walk_up_ok"]
    # false: the whole round as before -- the guests and card 2's spot
    full = event_tour.planned(dict(tour, end_at_counter=False), spots)
    assert [s["spot"] for s in full["steps"] if s["kind"] == "walk"] == ["globe_miki", "greet_1", "greet_2", "card2_point"]
    # not by an empty guest list: that is no tour at all
    assert event_tour.parse(dict(debut["tour"], guests=[]), spots) is None


def test_on_card_1_ends_after_khun_mikis_handshake_and_card_2_starts(stage, music, monkeypatch):
    box = stage
    _at_counter(True)
    card2 = []

    def follow_after_opening():
        card2.append(event_tour.STATE["ended"])
        return {"ok": True}

    monkeypatch.setattr(event_order, "follow_after_opening", follow_after_opening, raising=False)
    view = event_tour.ceremony_view("debut", {"reveal": (True, None)})
    assert view["end_at_counter"] is True and event_tour.END_AT_COUNTER_TH in view["steps_th"]
    assert not any("แขก" in w and "บันทึก" in w for w in view["warn_th"]), view["warn_th"]
    _run(box, timeout=25.0)
    log = box["log"]
    assert event_tour.STATE["ended"] == event_tour.DONE_AT_COUNTER == "done_at_counter", event_tour.view()
    walks = [e for e in log if e[0] == "walk"]
    assert len(walks) == 2, log                                           # the walk out, the walk to Khun Miki: no more
    assert [e[1] for e in log if e[0] == "arm"] == ["handshake"]          # his hand alone
    assert ("pageant", "pageant") in log and ("line", "scene_debut", "en") in log   # the debut as ever
    assert not event_tour.STATE.get("to_end")
    # 1 Dec ~07:35 (owner: "...ขับจอยไปทักแขกก่อนแล้วพอถึงจุดที่การ์ด 2 จะกดพูด"): NOT by itself -- staff press card 2 later
    assert card2 == []
    assert not event_tour.active()
    # the music: on for the walks, down with Khun Miki's hit -- and no second sting at the end
    assert music.count("hit") == 1 and music[-1] in ("hit", "duck", "unduck"), music
    assert face_mirror._state["catwalk"] is None
    v = box["view"]
    assert v["ok"] is True and v["why_th"] == event_tour.WHY_TH["done_at_counter"] and v["by_hand_th"] == []
    assert event_tour.ceremony_result(event_tour.STATE["seq"]) == (True, None)    # done, no warning words on the card
    assert event_box.view()["in"] is False


def test_off_card_1_goes_on_to_the_guests_and_card_2s_spot(stage, music, monkeypatch):
    box = stage
    _at_counter(False)
    card2 = []
    monkeypatch.setattr(event_order, "follow_after_opening", lambda: card2.append(1) or {"ok": True}, raising=False)
    _run(box, timeout=25.0)
    assert event_tour.STATE["ended"] == "done", event_tour.view()
    assert len([e for e in box["log"] if e[0] == "walk"]) > 2
    assert len([e for e in box["log"] if e[0] == "arm"]) > 1
    assert card2 == [1] and music[-1] == "hit"                            # the round's own end, its sting


def test_the_simulator_follows_the_setting(monkeypatch, tmp_path):
    from tests.test_floor_sim import fs

    monkeypatch.setattr(fs, "EVENT_FILE", ROOT / "data" / "events" / "floor1_event.json")
    lay = fs.load_layout()
    if lay is None or fs.CURRENT != "20261129":
        pytest.skip("29 Nov's night is not on this machine: card 1's tour in the simulator is NOT checked here")
    event_host.reset()
    legs = fs.tour_sequences(lay)[fs.TOUR_NAME]
    assert len(legs) == 3, [leg["what"] for leg in legs]                  # out, Khun Miki, home -- no guest
    assert "home from globe_miki" in legs[-1]["what"] and not any(leg.get("tour_guest") for leg in legs)
    # false: the guests and the end spot again
    doc = json.loads((ROOT / "data" / "events" / "floor1_event.json").read_text(encoding="utf-8"))
    next(s for s in doc["scenes"] if s["id"] == "debut")["tour"]["end_at_counter"] = False
    copy = tmp_path / "floor1_event.json"
    copy.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(fs, "EVENT_FILE", copy)
    event_host.reset()
    full = fs.tour_sequences(lay)[fs.TOUR_NAME]
    assert len([leg for leg in full if leg.get("tour_guest")]) == 2 and len(full) == 6, [leg["what"] for leg in full]
    assert "to the end spot (card2_point)" in full[-2]["what"]
    event_host.reset()
