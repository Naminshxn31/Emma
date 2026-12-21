"""The catwalk music under the gamepad's drive (HAND_DRIVE_MUSIC; owner 30 Nov ~21:50 "อยากให้มีเพลง catwalk เวลาขยับจอยด้วย"):
app/robot_face_link.py `_hand_drive_music`, driven by the robot face's real nav_status frames through `_note_face_nav`,
to face_mirror's real `catwalk` (what the hall's screen is told)."""
import asyncio
import json

import pytest

from app import face_mirror, robot_face_link
from app import session as session_module
from app.config import settings


class _Face:
    pass


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    face_mirror.reset()
    robot_face_link.reset_state()
    monkeypatch.setattr(robot_face_link, "_clock", lambda: 1000.0)
    yield
    face_mirror.reset()
    robot_face_link.reset_state()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "catwalk_music", True)
    monkeypatch.setattr(settings, "hand_drive_music", True)
    call = object()
    monkeypatch.setattr(session_module, "_active", call)
    q: asyncio.Queue = asyncio.Queue()
    face_mirror._clients.add(q)
    face_mirror.call_started()
    face_mirror.publish_json({"type": "ready", "output_rate": 24000, "profile": "ceremony"})
    return q


FACE = _Face()


def drive(state: str) -> None:
    robot_face_link._note_face_nav(FACE, {"type": "nav_status", "state": "idle", "hand_drive": state}, 1000.0)


def said(q) -> list[tuple]:
    out = []
    while not q.empty():
        item = q.get_nowait()
        if isinstance(item, str):
            m = json.loads(item)
            if m.get("type") == "catwalk":
                out.append((m["op"], m.get("track")))
    return out


def test_the_first_move_starts_it_a_stand_keeps_it_the_drive_off_ends_it(on):
    drive("still")
    assert said(on) == [], "armed and standing: nothing yet"
    drive("moving")
    assert said(on) == [("walk", "walk")], "Khun Miki's loop on the first move"
    drive("still")
    drive("moving")
    drive("still")
    assert said(on) == [], "a stand to greet (a box, a handshake) keeps it; no second start"
    drive("off")
    assert said(on) == [("off", None)], "the drive switched off (START+A, B, any stop) ends it"
    drive("off")
    assert said(on) == []


def test_after_khun_mikis_hit_the_walk_is_to_the_guests(on):
    drive("moving")
    assert said(on) == [("walk", "walk")]
    drive("still")
    face_mirror.catwalk("hit")                      # Khun Miki's box (ceremony_hand_lines._handshake)
    assert said(on) == [("hit", None)]
    drive("still")
    assert said(on) == [], "the hit ended it: nothing more of ours to end"
    drive("moving")
    assert said(on) == [("walk", "guests")], "on to the guests: their loop, as card 1's own walk changes track"
    drive("off")
    assert said(on) == [("off", None)]
    drive("moving")
    assert said(on) == [("walk", "guests")], "still after the hit in this call"


@pytest.mark.parametrize("after_hit", [False, True])
def test_the_red_stop_holds_it_off_until_the_drive_is_seen_off(on, after_hit):
    # (review by chat aa 30 Nov: the pad still armed/moving must not put the music straight back on)
    if after_hit:
        face_mirror.catwalk("hit")                  # Khun Miki's: the guests' loop is the one playing
    drive("moving")
    said(on)
    from app import event_order

    event_order.staff_stopped()                     # the red stop: the order's stop count (event_control_server)
    face_mirror.subtitle_cut()                      # ...and the hall's cut (event_cues.cut)
    assert said(on) == [("off", None)]
    drive("moving")                                 # the app's frames before it has its own stop
    drive("still")
    drive("moving")
    assert said(on) == [], "a stop holds it off"
    drive("off")                                    # every stop path ends the pad's drive (the app)
    drive("moving")
    assert said(on) == [("walk", "guests" if after_hit else "walk")], "armed and moving again: the music again"


def test_a_restart_holds_it_off_while_the_pad_stays_armed(on):
    from app import event_tour

    drive("moving")
    drive("still")
    said(on)
    from app import event_order

    event_order.STATE["gen"] = int(event_order.STATE.get("gen") or 0) + 1   # "เริ่มต้นใหม่": a new order round
    assert event_tour.walk_music_left_off("restart") is True    # (app/ceremony_restart.py)
    assert said(on) == [("off", None)]
    drive("still")
    drive("moving")
    assert said(on) == [], "repositioning her after a restart is silent until the drive is switched off and on"
    drive("off")
    drive("moving")
    assert said(on) == [("walk", "walk")]


def test_a_hit_on_card_ones_music_then_a_move_is_the_guests_loop(on):
    face_mirror.catwalk("walk")                     # card 1's walk out
    drive("moving")
    said(on)
    face_mirror.catwalk("hit")                      # Khun Miki's box
    drive("still")
    drive("moving")
    assert said(on) == [("hit", None), ("walk", "guests")]


def test_started_while_she_speaks_it_starts_ducked_and_comes_up_when_she_is_quiet(on, monkeypatch):
    # (review round 2: a walk always starts at full level -- the first push during the opening box's greeting played the
    # loop over her)
    from app import event_tour

    voice = {"on": True}
    monkeypatch.setattr(event_tour, "_her_voice_on", lambda: voice["on"])

    async def go():
        drive("moving")
        assert said(on) == [("walk", "walk"), ("duck", None)]
        await asyncio.sleep(0.5)
        assert said(on) == [], "still speaking: still ducked"
        voice["on"] = False
        await asyncio.sleep(0.5)
        assert said(on) == [("unduck", None)]

    asyncio.run(go())


def test_a_box_under_way_ducks_it_too_and_an_unduck_by_another_is_not_repeated(on, monkeypatch):
    from app import ceremony_hand_lines, event_tour

    monkeypatch.setattr(event_tour, "_her_voice_on", lambda: False)
    monkeypatch.setitem(ceremony_hand_lines.STATE, "busy", {"id": "globe_miki", "phase": "starting"})

    async def go():
        drive("moving")
        assert said(on) == [("walk", "walk"), ("duck", None)], "a box ducks before her line starts: so does this"
        face_mirror.catwalk("unduck")               # the box's own _music_back
        ceremony_hand_lines.STATE["busy"] = None
        await asyncio.sleep(0.5)
        assert said(on) == [("unduck", None)], "the box's unduck only: the watch sees it up and stops"

    asyncio.run(go())


def test_quiet_it_starts_at_its_level(on, monkeypatch):
    from app import event_tour

    monkeypatch.setattr(event_tour, "_her_voice_on", lambda: False)
    drive("moving")
    assert said(on) == [("walk", "walk")]


def test_a_new_call_after_a_dropped_one_is_a_fresh_start_no_hold(on, monkeypatch):
    drive("moving")
    said(on)
    face_mirror.call_ended()                        # the call dropped: the music with it
    monkeypatch.setattr(session_module, "_active", object())
    face_mirror.call_started()
    face_mirror.publish_json({"type": "ready", "output_rate": 24000, "profile": "ceremony"})
    said(on)
    drive("moving")
    assert said(on) == [("walk", "walk")], "the show goes on: the pad's next move brings it back"


def test_card_ones_own_music_is_the_cards(on):
    face_mirror.catwalk("walk")                     # card 1's walk out (hand_after_out) started it
    said(on)
    drive("moving")
    drive("still")
    drive("off")
    assert said(on) == [], "not ours: switching the drive off leaves card 1's music to the card / the boxes / the red stop"


def test_a_new_call_forgets_the_hit(on, monkeypatch):
    face_mirror.catwalk("hit")
    drive("moving")
    assert said(on)[-1] == ("walk", "guests")
    drive("off")
    monkeypatch.setattr(session_module, "_active", object())   # another call
    said(on)
    drive("moving")
    assert said(on) == [("walk", "walk")]


def test_only_in_the_ceremonys_show_mode_and_only_with_the_switch(on, monkeypatch):
    face_mirror.publish_json({"type": "ready", "output_rate": 24000, "profile": "event"})
    said(on)
    drive("moving")
    drive("off")
    assert said(on) == [], "Emma Event's call: the hall's page would not play it, nothing is marked ours"
    face_mirror.publish_json({"type": "ready", "output_rate": 24000, "profile": "ceremony"})
    monkeypatch.setattr(settings, "hand_drive_music", False)
    said(on)
    drive("moving")
    assert said(on) == [], "switch off: the music is card 1's alone, as it was"


def test_a_failure_never_breaks_the_link(on, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(face_mirror, "catwalk", boom)
    drive("moving")                                 # no raise
    assert robot_face_link.hand_drive() == "moving"



def test_after_a_talk_cards_press_the_next_push_brings_it_back(on):
    """Owner 1 Dec ~10:05 ("หุ่นเริ่มเดินด้วยจอย ต้องมีเพลงตลอดนะ"): a talk card's press ends the walk's music (event_order
    `talk_press`) -- not a stop: no switching the drive off and on, the pad's NEXT push brings it back; never straight
    back under the line just pressed while the stick is still held."""
    from app import event_tour

    drive("moving")
    said(on)
    assert event_tour.walk_music_left_off("talk_press") is True
    assert said(on) == [("off", None)]
    drive("moving")                                 # still pushing from before the press: not back under her line
    assert said(on) == []
    drive("still")                                  # let go
    drive("moving")                                 # a new push
    assert said(on) == [("walk", "walk")]


def test_a_box_s_music_after_its_hand_is_the_pads_own(on):
    """ceremony_hand_lines puts the guests' loop back after a handshake: switching the drive off ends it like the pad's."""
    face_mirror.catwalk("walk", track="guests")
    robot_face_link.note_box_music()
    said(on)
    drive("still")
    drive("off")
    assert said(on) == [("off", None)]
