"""Card 3 straight to the globe (owner 29 Nov 2026: "ไปลูกโลกตรงเลย"; CARD3_MEET, app/event_host.py `meet_of`). What these
hold down:
* the switch on (the default): the globe spot's `meet` is walked as before (to Khun Miki first, the invitation);
* off: `meet_of` answers None for every spot -- card 3's walk and the page's globe button go straight to the spot, the
  `meet` stays in the event file;
* scripts/floor_sim.py `ceremony` reads the ROBOT's switch (robot.env): off = no meet leg, Khun Miki stands at the counter
  through her walk to the globe (judged); on = the meet leg as before.
"""
from __future__ import annotations

import json
from pathlib import Path

from app import event_host
from app.config import settings
from tests.test_floor_sim import fs

ROOT = Path(__file__).resolve().parents[1]
EVENT = ROOT / "data" / "events" / "floor1_event.json"


def _spots() -> dict:
    return event_host._normalise(json.loads(EVENT.read_text(encoding="utf-8")), {})["spots"]


def test_the_meet_is_walked_with_the_switch_on_and_not_with_it_off(monkeypatch):
    spots = _spots()
    assert settings.card3_meet is True                     # conftest: the default, as before
    meet = event_host.meet_of(spots["beside_globe"], spots)
    assert meet is not None and meet["spot"] == "beside_host" and meet["gesture"] == "raise_left_arm"
    monkeypatch.setattr(settings, "card3_meet", False)
    assert event_host.meet_of(spots["beside_globe"], spots) is None
    assert "meet" in spots["beside_globe"]                 # the file keeps it: on again = as it was


def _plan_with(monkeypatch, value):
    real = fs._robot_env
    monkeypatch.setattr(fs, "_robot_env", lambda key: value if key == "CARD3_MEET" else real(key))
    return fs.ceremony_plan()


def test_the_simulator_walks_no_card_3_whatever_the_robots_switch_says(monkeypatch):
    """30 Nov (owner: "การ์ด 3 จะไม่มีเดินแล้ว"): the order has no walk to the globe any more -- CARD3_MEET on or off, the
    ceremony's walking is card 1 (out, Khun Miki at the globe, the two guests, its end) and home."""
    # (30 Nov 23:24 the event file ends card 1 at Khun Miki -- `end_at_counter`, the guests by joystick: then out, Khun
    # Miki, home; the whole round (the setting false) as before. Either way no walk of card 3.)
    import json as _json
    doc = _json.loads((Path(__file__).resolve().parents[1] / "data" / "events" / "floor1_event.json").read_text(encoding="utf-8"))
    at_miki = next(sc for sc in doc["scenes"] if sc.get("id") == "debut")["tour"].get("end_at_counter") is True
    want = ["out", "counter", "home"] if at_miki else ["out", "counter", "guest", "guest", "end", "home"]
    for value in ("false", "true"):
        plan = _plan_with(monkeypatch, value)
        assert [leg["role"] for leg in plan["legs"]] == want, value
        assert plan["no_meet"] == [], value
    assert settings.card3_meet is True                     # read for the plan only, put back


def test_khun_miki_stands_at_the_globe_through_card_1_and_not_for_home(monkeypatch):
    """(30 Nov: he waits at the globe for card 1's straight walk -- the counter leg is his -- and is gone for home)"""
    layout = fs.load_layout()
    legs, plan = fs.ceremony_legs(layout)
    roles = [leg["role"] for leg in legs]
    miki = next(p for p in legs[0]["guests"] if p["tour_guest"] == "miki")
    assert roles.index("counter") in miki["on_legs"]
    assert roles.index("home") not in miki["on_legs"]
