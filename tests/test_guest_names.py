"""EVENT_GUEST_NAMES: the Emma Event app knows who is in front by name (owner 29-30 Nov 2026: "ถ้าเห็นหน้าใครอยู่
แล้วเขาถามรู้ไหมฉันเป็นใครก็ให้พูดชื่อที่ในกล่อง" / "เวลาคุยกันอยู่ก็มีชื่อเขาไปด้วยไหม ... บอกไปว่าทักไปแล้ว ทั้งที่บาง
ที่ยังไม่ได้ทัก"). app/guest_name.py, app/tools/guest_name.py, facewatch `Watcher.owe`, greeter `_owe`."""
from __future__ import annotations

import asyncio
import importlib
from pathlib import Path

import pytest

from app import facewatch, greeter, guest_name
from app import session as session_module
from app.config import settings
from app.tools import registry
from tests.test_facewatch import ALICE, FRAME, _sees, _watcher


class _Call:
    def __init__(self, profile):
        self.profile = profile


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "event_guest_names", True)
    monkeypatch.setattr(settings, "face_enabled", True)
    monkeypatch.setattr(session_module, "_active", _Call("event"))
    facewatch.forget_named()
    yield
    facewatch.forget_named()


def _named(name, t, frames=2, booth=True):
    for i in range(frames):
        facewatch._note_named(t + i * 0.5, name, booth)
        facewatch._note_front(t + i * 0.5, name, booth)       # the nearest face of that frame, as _see notes it


# -- who is in front ----------------------------------------------------------------------------------------------

def test_in_front_is_the_cameras_one_name_said_without_the_booths_suffix(on):
    import time

    now = time.monotonic()
    _named("ต้น -2", now - 3)
    assert guest_name.in_front(now) == "ต้น"
    assert "คุณต้น" in guest_name.note(now)


def test_two_names_one_frame_or_an_old_sighting_name_nobody(on):
    import time

    now = time.monotonic()
    _named("ต้น", now - 3, frames=1)
    assert guest_name.in_front(now) is None                       # one frame is one draw of a noisy match
    _named("ต้น", now - 2.5, frames=1)
    _named("mix", now - 1, frames=2)
    assert guest_name.in_front(now) is None                       # two people named: nobody
    facewatch.forget_named()
    _named("ต้น", now - guest_name.IN_FRONT_S - 5)
    assert guest_name.in_front(now) is None                       # walked off


def test_staff_in_the_gallery_count_as_well_as_booth_guests(on):
    import time

    now = time.monotonic()
    _named("ต้า", now - 2, booth=False)
    assert guest_name.in_front(now) == "ต้า"


def test_off_names_nobody_and_only_the_event_call_is_live(on, monkeypatch):
    import time

    now = time.monotonic()
    _named("ต้น", now - 2)
    assert guest_name.live_here() is True
    for profile in ("condo", "ceremony", "joke"):
        monkeypatch.setattr(session_module, "_active", _Call(profile))
        assert guest_name.live_here() is False, profile
    monkeypatch.setattr(session_module, "_active", _Call("event"))
    monkeypatch.setattr(settings, "event_guest_names", False)
    assert guest_name.in_front(now) is None and guest_name.live_here() is False


# -- the tool -----------------------------------------------------------------------------------------------------

@pytest.fixture
def tool_loaded(monkeypatch):
    from app.tools import guest_name as module

    if registry.get("recall_guest_name") is None:          # another test cleared the registry
        importlib.reload(module)
    monkeypatch.setattr(settings, "tools_enabled", True)
    monkeypatch.setattr(settings, "tool_groups", "knowledge,guest_name")
    return module


def _visible(profile, face=True):
    p = registry.session_profile.set(profile)
    f = registry.robot_face_session.set(object() if face else None)
    try:
        entry = registry.get("recall_guest_name")
        return entry is not None and registry.allowed(entry)
    finally:
        registry.robot_face_session.reset(f)
        registry.session_profile.reset(p)


def test_the_tool_is_the_event_apps_own_robot_face_call_with_the_switch(on, tool_loaded, monkeypatch):
    assert _visible("event") is True
    assert _visible("event", face=False) is False                 # the PC
    for profile in ("condo", "ceremony", "joke", "emma"):
        assert _visible(profile) is False, profile
    monkeypatch.setattr(settings, "event_guest_names", False)
    assert _visible("event") is False


def test_the_tool_says_the_name_or_ask_and_never_logs_it(on, tool_loaded, monkeypatch):
    import time

    rows = []
    from app import turnlog

    monkeypatch.setattr(turnlog, "record", lambda event, **f: rows.append({"event": event, **f}))
    out = asyncio.run(tool_loaded.recall_guest_name())
    assert out["known"] is False and "name" not in out and "ห้ามเดาชื่อ" in out["instruction"]
    _named("ต้น -2", time.monotonic() - 2)
    out = asyncio.run(tool_loaded.recall_guest_name())
    assert out["known"] is True and out["name"] == "ต้น" and "คุณต้น" in out["instruction"]
    assert rows == [{"event": "guest_name", "known": False}, {"event": "guest_name", "known": True}]
    assert registry.get("recall_guest_name").parameters == {"type": "object", "properties": {}}


# -- beside every tool result -------------------------------------------------------------------------------------

def _view(profile, result):
    p = registry.session_profile.set(profile)
    try:
        return registry.model_view("search_condo_info", result)
    finally:
        registry.session_profile.reset(p)


def test_the_name_rides_beside_the_event_calls_tool_results(on, monkeypatch):
    import time

    from app import event_host

    monkeypatch.setattr(event_host, "scene_note", lambda: None)
    result = {"found": True}
    assert _view("event", result) is result                       # nobody named: the same object back
    _named("ต้น", time.monotonic() - 2)
    out = _view("event", result)
    assert "คุณต้น" in out["guest_in_front"] and out["found"] is True and "guest_in_front" not in result
    assert _view("condo", result) is result                       # the sales app: byte for byte
    monkeypatch.setattr(event_host, "ceremony_note", lambda: None)
    monkeypatch.setattr(event_host, "live_note", lambda: None)
    assert _view("ceremony", result) is result
    monkeypatch.setattr(settings, "event_guest_names", False)
    assert _view("event", result) is result


# -- the greeting's wording ---------------------------------------------------------------------------------------

def _known(name="ต้น", owed=False):
    return facewatch.Sighting(kind="known", name=name, score=0.7, meta={"group": "guest"}, owed=owed)


def test_the_event_greeting_does_not_forbid_the_name_the_tool_results_carry(on, monkeypatch):
    text = greeter.greeting_for(_known())
    assert "ห้ามเรียกชื่ออีก" not in text and "guest_in_front" in text and "ต้น" in text
    owed = greeter.greeting_for(_known(owed=True))
    assert "ยืนอยู่หน้าหุ่นมาสักพัก" in owed and "เพิ่งเดินเข้ามา" not in owed
    monkeypatch.setattr(session_module, "_active", _Call("condo"))
    assert "ห้ามเรียกชื่ออีก" in greeter.greeting_for(_known())  # the sales app as before


# -- a greeting owed is not "ทักไปแล้ว" ------------------------------------------------------------------------------

def test_somebody_decided_but_not_greeted_is_asked_about_again_not_called_greeted(monkeypatch):
    _sees(monkeypatch, ALICE)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    assert w.see(FRAME, now=0).name == "ต้า"
    w.owe("ต้า", now=0)                                           # she was talking to somebody else
    assert w.see(FRAME, now=5) is None
    assert "ยังไม่ได้ทัก" in w.status["verdict"] and "ทักไปแล้ว" not in w.status["verdict"]
    again = w.see(FRAME, now=w.OWED_RETRY_S + 1)
    assert again is not None and again.name == "ต้า" and again.owed is True
    w.owe("ต้า", now=w.OWED_RETRY_S + 1)                          # still talking
    assert w.see(FRAME, now=w.OWED_RETRY_S + 2) is None
    w.paid("ต้า")                                                 # greeted at last
    assert w.see(FRAME, now=40) is None and "ทักไปแล้ว" in w.status["verdict"]


def test_an_owed_greeting_lapses_into_the_conversation_but_never_reads_greeted(monkeypatch):
    _sees(monkeypatch, ALICE)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    assert w.see(FRAME, now=0) is not None
    w.owe("ต้า", now=0)
    t = 0
    while t < w.OWED_MAX_S:                                       # standing there the whole time, she still talking
        t += 5
        again = w.see(FRAME, now=t)
        if again is not None:
            assert again.owed is True
            w.owe("ต้า", now=t)
    t += 5
    assert w.see(FRAME, now=t) is None
    assert "ทักไปแล้ว" not in w.status["verdict"] and "ไม่ทักแทรก" in w.status["verdict"]
    assert w.see(FRAME, now=t + w.OWED_RETRY_S + 1) is None       # no more asks
    assert not w.owes("ต้า")
    # away for the whole cooldown, back: a new arrival, greeted as ever
    assert w.see(FRAME, now=t + w.OWED_RETRY_S + 1 + 601).name == "ต้า"


def test_nothing_owed_is_the_old_rule_and_forget_clears_it(monkeypatch):
    _sees(monkeypatch, ALICE)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    assert w.see(FRAME, now=0) is not None
    assert w.see(FRAME, now=30) is None and "ทักไปแล้ว" in w.status["verdict"]
    w.owe("ต้า", now=30)
    w.forget()
    assert not w.owes("ต้า")


def test_the_greeter_owes_only_on_the_event_call_with_the_switch(on, monkeypatch):
    w = _watcher()
    assert greeter._owe(w, _known("ต้า")) is True and w.owes("ต้า")
    w.paid("ต้า")
    assert greeter._owe(w, facewatch.Sighting(kind="stranger", name=None, score=0.1)) is False
    monkeypatch.setattr(session_module, "_active", _Call("condo"))
    assert greeter._owe(w, _known("ต้า")) is False and not w.owes("ต้า")
    monkeypatch.setattr(session_module, "_active", _Call("event"))
    monkeypatch.setattr(settings, "event_guest_names", False)
    assert greeter._owe(w, _known("ต้า")) is False


def test_a_greeting_sent_is_paid_and_one_not_sent_stays_owed(on, monkeypatch):
    from app import events

    sent = {"ok": True}

    async def fake_announce(text, **kwargs):
        return sent["ok"]

    monkeypatch.setattr(events, "announce", fake_announce)
    monkeypatch.setattr(greeter.turnlog, "record", lambda *a, **k: None)
    w = _watcher()
    w.owe("ต้า")
    asyncio.run(greeter._greet(_known("ต้า"), w))
    assert not w.owes("ต้า")
    sent["ok"] = False
    asyncio.run(greeter._greet(_known("ต้า"), w))
    assert not w.owes("ต้า")                                       # just greeted: a failed send now is no debt
    w._paid_at.clear()
    asyncio.run(greeter._greet(_known("ต้า"), w))
    assert w.owes("ต้า")


def test_the_robot_env_turns_it_on_with_the_tool_group():
    from pathlib import Path

    env = (Path(__file__).resolve().parent.parent / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    lines = [ln for ln in env.splitlines() if not ln.startswith("#")]
    assert "EVENT_GUEST_NAMES=true" in lines
    groups = [ln for ln in lines if ln.startswith("TOOL_GROUPS=")]
    assert groups and "guest_name" in groups[-1].split("=", 1)[1].split(",")


# -- review 30 Nov ------------------------------------------------------------------------------------------------

def test_a_stranger_a_second_face_or_nobody_in_front_ends_the_name_at_once(on):
    import time

    now = time.monotonic()
    _named("ต้า", now - 3, booth=False)
    assert guest_name.in_front(now) == "ต้า"
    for after in ((None, False),):                               # a stranger / an unnamed second face / no face
        facewatch._note_front(now - 0.5, *after)
        assert guest_name.in_front(now) is None
    _named("ต้า", now - 1, frames=1, booth=False)                 # back in front, named again
    assert guest_name.in_front(now) == "ต้า"
    assert guest_name.in_front(now + guest_name.FRONT_FRESH_S + 1) is None   # the camera stopped deciding


def test_a_booth_guests_name_handed_over_withholds_the_calls_said_rows(on, monkeypatch):
    import time

    call = _Call("event")
    monkeypatch.setattr(session_module, "_active", call)
    _named("ต้า", time.monotonic() - 2, booth=False)
    assert guest_name.note() and not getattr(call, "_guest_named", False)      # staff: as the greeting rows always were
    facewatch.forget_named()
    _named("ต้น", time.monotonic() - 2, booth=True)
    assert guest_name.note() and call._guest_named is True
    src = (Path(__file__).resolve().parent.parent / "app" / "session.py").read_text(encoding="utf-8")
    assert 'getattr(self, "_said_private", 0) or getattr(self, "_guest_named", False)' in src


def test_an_owed_greeting_to_somebody_she_has_been_calling_by_name_is_let_go(on, monkeypatch):
    import time

    rows = []
    monkeypatch.setattr(greeter.turnlog, "record", lambda event, **f: rows.append({"event": event, **f}))
    w = _watcher()
    assert w.owe("ต้า")
    owed = _known("ต้า", owed=True)
    assert greeter._owed_still(w, owed) is owed                  # nothing handed over since: still owed
    _named("ต้า", time.monotonic() - 1, booth=False)
    assert guest_name.note()                                       # her answer carried the name
    assert greeter._owed_still(w, owed) is None and not w.owes("ต้า")
    assert rows[-1] == {"event": "face_greet_owed", "kind": "known", "why": "named_in_talk"}


def test_an_owed_greeting_is_dropped_when_another_apps_call_is_up(on, monkeypatch):
    w = _watcher()
    w.owe("ต้า")
    monkeypatch.setattr(session_module, "_active", _Call("condo"))
    assert greeter._owed_still(w, _known("ต้า", owed=True)) is None and not w.owes("ต้า")
    w.owe("ต้า", now=10_000)                                      # (paid just now: the race guard first)
    monkeypatch.setattr(session_module, "_active", None)           # no call: the greeting rings one, as ever
    w._paid_at.clear()
    w.owe("ต้า")
    assert greeter._owed_still(w, _known("ต้า", owed=True)) is not None


def test_just_paid_is_not_owed_again_and_away_then_back_is_owed_afresh(monkeypatch):
    _sees(monkeypatch, ALICE)
    w = _watcher(confirm_frames=1, cooldown_s=600)
    w.paid("ต้า", now=100)
    assert w.owe("ต้า", now=110) is False and not w.owes("ต้า")   # the retry frame that raced the greeting
    assert w.owe("ต้า", now=100 + w.PAID_HOLD_S + 1) is True
    w2 = _watcher(confirm_frames=1, cooldown_s=600)
    assert w2.see(FRAME, now=0) is not None
    w2.owe("ต้า", now=0)
    back = w2.see(FRAME, now=395)                                   # away 395 s (inside the cooldown), back
    assert back is not None and back.owed is True                   # not "อยู่ในวงคุย", not "ทักไปแล้ว"


def test_the_walk_up_greeting_pays_the_door_cameras_debt(monkeypatch):
    w = _watcher()
    w.owe("ต้า")
    monkeypatch.setattr(greeter, "_WATCHER", [w])
    greeter.paid_name("ต้า")
    assert not w.owes("ต้า")
    src = (Path(__file__).resolve().parent.parent / "app" / "face_approach.py").read_text(encoding="utf-8")
    assert 'greeter.paid_name(c["name"])' in src


def test_the_note_overrides_the_greetings_never_again():
    assert "ห้ามเรียกชื่ออีก" in guest_name.NOTE                    # it names the line it replaces
