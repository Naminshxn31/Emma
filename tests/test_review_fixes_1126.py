"""Fixes from the read-only reviews of 26 Nov ~15:45 (card 3 and the globe's clip; app/event_host.py, app/globe_clip.py).

* card 3: the globe's LAST turn refused at the spot ("no room to turn": Khun Miki, invited to follow, or a photographer
  close as she turns) lost the whole reveal -- the line, the right hand and the globe's picture still come now;
* the globe: card 4 pressed at or before card 3's arrival -- the arrival's `ready` reset the clip under Khun Miki's
  hand and its duck silenced the hall to the clip's end; the card read the agent's old "loaded" for seconds after a
  press; a window just asked for read "not open" (a tap relaunched the starting browser); stop waited for the laptop
  before silencing the hall; a page in error was not put up again.
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app import event_host, globe_clip
from app.config import settings
from tests.test_card3_meet import robot  # noqa: F401 -- the fake robot of card 3
from tests.test_globe_clip import agent  # noqa: F401 -- the fake globe laptop

POSE = [-6.52, 0.37, -178]


def _run(state="stopped", reason="no room to turn -88° here: the arms would pass 0.51 m from something", done=1,
         at=(-6.50, 0.40)):
    steps = [{"glide": [[-8.1, -0.25], [-6.52, 0.37]], "steer_in": True}, {"do": "turn", "face": -178}]
    return SimpleNamespace(state=state, reason=reason, steps=steps, done=done, last_at=list(at) if at else None)


# ---- card 3: the reveal without the last turn ----------------------------------------------------------------------

def test_only_the_last_turn_refused_at_the_spot_still_reveals():
    assert event_host._reached_but_the_turn(_run(), POSE) is True


def test_the_glides_own_last_turn_held_at_the_spot_still_reveals():
    """28 Nov: the globe's turn out is the glide's own `face` -- held by someone in the arms' way past the walk's patience,
    board_walk stops "step N: no room to turn ... for 45 s" with the glide itself the step not done."""
    steps = [{"do": "undock"}, {"glide": [[-8.1, -0.25], [-6.52, 0.37]], "face": -178, "face_w_spin": 0.3}]
    held = "step 1: no room to turn 95° (the arms would pass 0.18 m from something) for 45 s"
    run = SimpleNamespace(state="stopped", reason=held, steps=steps, done=1, last_at=[-6.50, 0.40])
    assert event_host._reached_but_the_turn(run, POSE) is True
    for other in (dict(vars(run), last_at=[-8.1, -0.25]),               # held at the corner's turn, not at the globe
                  dict(vars(run), reason="step 1: something 0.30 m ahead for 45 s"),
                  dict(vars(run), steps=[{"do": "undock"}, {"glide": [[-6.52, 0.37]]}])):   # no last turn to skip
        assert event_host._reached_but_the_turn(SimpleNamespace(**other), POSE) is False, other


@pytest.mark.parametrize("run", [
    _run(reason="bumper"),                                           # a touch is not "no room"
    _run(state="failed"),
    _run(done=0),                                                    # the glide itself never finished
    _run(at=(-7.3, 0.05)),                                           # stopped short of the spot
    _run(at=None),                                                   # where she is not known
])
def test_anything_else_is_no_reveal(run):
    assert event_host._reached_but_the_turn(run, POSE) is False


def test_the_arrival_show_runs_for_the_refused_turn_and_not_after_a_person_stop(monkeypatch):
    said, gestures, rows = [], [], []

    async def gesture(name):
        gestures.append(name)
        return {"ok": True}

    async def line(spot_id, clip, seen, what):
        said.append(what)

    async def counted(run):
        return None

    monkeypatch.setattr(event_host, "_gesture", gesture)
    monkeypatch.setattr(event_host, "_spot_line", line)
    monkeypatch.setattr(event_host, "_count_only", counted)
    monkeypatch.setattr(event_host, "_music", lambda what: None)
    monkeypatch.setattr(event_host.turnlog, "record", lambda *a, **k: rows.append(k))
    stops = {"n": 0}
    monkeypatch.setattr(event_host.event_walk, "stops", lambda: stops["n"])
    show = {"gesture": "raise_right_arm", "arrive": {"file": "x.wav"}}
    asyncio.run(event_host._arrived_show("beside_globe", show, 0, POSE)(_run()))
    assert gestures == ["raise_right_arm"] and said == ["arrive"]
    assert any(r.get("phase") == "show_without_turn" for r in rows)
    stops["n"] = 1                                                   # the red stop since the press: nothing
    gestures.clear(), said.clear()
    asyncio.run(event_host._arrived_show("beside_globe", show, 0, POSE)(_run()))
    assert gestures == [] and said == []


def test_no_duck_over_the_globes_sound(monkeypatch):
    music = []

    async def nothing(*a, **k):
        return {"ok": True}

    monkeypatch.setattr(event_host, "_gesture", nothing)
    monkeypatch.setattr(event_host, "_spot_line", nothing)
    monkeypatch.setattr(event_host, "_count_only", nothing)
    monkeypatch.setattr(event_host, "_music", lambda what: music.append(what))
    monkeypatch.setattr(event_host.event_walk, "stops", lambda: 0)
    from app import face_mirror

    monkeypatch.setitem(face_mirror._state, "globe", time.monotonic())   # card 4 already pressed: its sound plays
    show = {"gesture": "raise_right_arm", "arrive": {"file": "x.wav"}}
    asyncio.run(event_host._arrived_show("beside_globe", show, 0, POSE)(_run(state="arrived")))
    assert "duck" not in music
    monkeypatch.setitem(face_mirror._state, "globe", None)
    asyncio.run(event_host._arrived_show("beside_globe", show, 0, POSE)(_run(state="arrived")))
    assert music == ["duck"]


# ---- the globe ------------------------------------------------------------------------------------------------------

def test_the_arrival_leaves_a_clip_just_played_alone(agent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "globe_ready_spot", "beside_globe")
    assert asyncio.run(globe_clip.play())["ok"]
    assert globe_clip.card_view()["page"] == "playing"               # said at once, not the agent's old "loaded"
    agent["asked"].clear()

    async def arrive():
        assert globe_clip.on_arrival("beside_globe") is False
        await asyncio.sleep(0.02)
    asyncio.run(arrive())
    assert agent["asked"] == []                                      # no ready under Khun Miki's hand
    monkeypatch.setitem(globe_clip.STATE, "played_at", time.monotonic() - globe_clip.PLAYED_RECENTLY_S - 1)
    monkeypatch.setitem(globe_clip.STATE, "page", "ended")

    async def later():
        assert globe_clip.on_arrival("beside_globe") is True        # a rehearsal long ago: the hand picture again
        await asyncio.sleep(0.02)
    asyncio.run(later())
    # (since 27 Nov the arrival asks the laptop fresh first -- a clip staff started from the laptop's own page is left alone)
    assert agent["asked"] == ["globe_status", "globe_ready"]


def test_a_window_just_asked_for_reads_loading_and_is_not_relaunched(agent):  # noqa: F811
    assert asyncio.run(globe_clip.ready())["ok"]
    globe_clip.STATE.update(page="not_open")                          # the agent: nothing has spoken yet
    assert globe_clip.card_view()["page"] == "loading"
    agent["asked"].clear()
    agent["pages"] = ["not_open", "loading", "loaded"]
    assert asyncio.run(globe_clip.play())["ok"]
    assert "globe_ready" not in agent["asked"] and agent["asked"][-1] == "globe_play"


def test_stop_silences_the_hall_before_asking_the_laptop(agent):  # noqa: F811
    agent["down"] = True
    order = []
    from app import face_mirror

    face_mirror.globe_sound = lambda op: order.append(("sound", op)) or True
    real = globe_clip._ask

    async def ask(action, args=None):
        order.append(("ask", action))
        return await real(action, args)

    globe_clip._ask = ask
    try:
        out = asyncio.run(globe_clip.stop())
    finally:
        globe_clip._ask = real
    assert out["sound"] is True and order[0] == ("sound", "stop")


def test_a_page_in_error_is_put_up_again(agent):  # noqa: F811
    agent["pages"] = ["error", "loading", "loaded"]
    out = asyncio.run(globe_clip.play())
    assert out["ok"], out
    assert agent["asked"][:2] == ["globe_status", "globe_ready"] and agent["asked"][-1] == "globe_play"


# ---- card 3 pressed while a film still plays ------------------------------------------------------------------------

def test_card_3_stops_a_film_still_playing(robot, monkeypatch):  # noqa: F811
    """The Story film's quiet dropped both of card 3's recorded lines (review 26 Nov; condo-voice-75 agreed: staff pressing
    card 3 means "move on")."""
    from app import event_clips

    stopped = []

    async def stop(why="staff"):
        stopped.append(why)
        return True

    monkeypatch.setattr(event_clips, "active", lambda: True)
    monkeypatch.setattr(event_clips, "stop", stop)
    out = asyncio.run(event_host.go_spot("beside_globe"))
    assert out["ok"] and stopped == ["card3"]
    monkeypatch.setattr(event_clips, "active", lambda: False)
    stopped.clear()
    asyncio.run(event_host.go_spot("beside_host"))                   # a spot without a show: never touches a film
    assert stopped == []
