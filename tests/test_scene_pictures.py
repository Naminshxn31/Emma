"""A picture with the Event app's scene lines (owner 29 Nov 2026: "บทไหนภาพไม่ขึ้นก็ทำโมชั่นเลย", app/scene_pictures.py).

What this holds down:
* every `show` in the event file names a story of the APPROVED catalog, for a line the scene really has
  (start / stand / arrive), and never on the ceremony's cards (the debut, its tour, the handshakes: their
  screen is the owner's ceremony design);
* the story is queued with the provider right AFTER the line's text went out and before anything else runs
  -- ahead of her reply, like a ceremony cue's picture -- and never for a line that did not go out;
* the arrival line gets the `arrive` story, the line where she stands the `stand` story, the walk's start the
  `start` story, the card's "พูด" the story of the line it says;
* no `show`, a story the catalog refuses, a call that is not the robot face's = the line exactly as before
  (no `picture` keyword at all reaches `_say`).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app import event_host, event_walk, scene_pictures, stories
from app import session as session_module

ROOT = Path(__file__).resolve().parents[1]
EVENT_FILE = ROOT / "data" / "events" / "floor1_event.json"


# ---- the file ----------------------------------------------------------------------------------

def test_every_show_names_an_approved_story_for_a_line_the_scene_has():
    doc = json.loads(EVENT_FILE.read_text(encoding="utf-8"))
    catalog = stories.load_catalog()
    assert catalog and stories.approved(catalog), "the story catalog is not approved"
    approved = set(stories._valid_stories(catalog))
    named = 0
    for sc in doc["scenes"]:
        show = sc.get("show")
        if show is None:
            continue
        assert isinstance(show, (str, dict)), sc["id"]
        if isinstance(show, dict):
            assert set(show) <= set(scene_pictures.KINDS), sc["id"]
        for kind, story in scene_pictures.topics(sc).items():
            named += 1
            assert story in approved, "%s.%s names %r, not an approved story" % (sc["id"], kind, story)
            assert story != "executives", "real people's photos are the executives' story only"
            line = {"start": sc.get("on_start_th"), "arrive": sc.get("on_arrive_th"),
                    "stand": sc.get("on_stand_th") if "on_stand_th" in sc else
                    (sc.get("on_arrive_th") or sc.get("on_start_th"))}[kind]
            if isinstance(show, dict):
                assert line, "%s.%s: a story for a line the scene does not say" % (sc["id"], kind)
        # the ceremony's cards keep the screen the owner designed for them (the dark debut, the held logo)
        assert not (sc.get("recorded") or sc.get("tour") or sc.get("walk_out_of_box")), sc["id"]
    assert named, "no scene names a story -- nothing was checked"


def test_topic_reads_one_id_or_one_per_kind():
    assert scene_pictures.topic({"show": "park_green"}, "arrive") == "park_green"
    assert scene_pictures.topic({"show": "park_green"}, "start") == "park_green"
    sc = {"show": {"start": "location_beach", "arrive": " lobby_where "}}
    assert scene_pictures.topic(sc, "arrive") == "lobby_where"
    assert scene_pictures.topic(sc, "stand") is None
    assert scene_pictures.topics(sc) == {"start": "location_beach", "arrive": "lobby_where"}
    for junk in ({}, {"show": ""}, {"show": 3}, {"show": ["x"]}, {"show": {"arrive": None}}, None):
        assert scene_pictures.topic(junk, "arrive") is None
    assert scene_pictures.topic({"show": "x"}, "walk") is None and scene_pictures.topic({"show": "x"}, None) is None


# ---- the line and its picture --------------------------------------------------------------------

class _Provider:
    shows_pictures = True
    binds_pictures = True

    def __init__(self, log):
        self.log = log
        self.refuse = False

    async def send_text(self, text):
        self.log.append(("send", text))
        # her reply, as the provider would hand it over at the first chance the loop gets
        asyncio.get_running_loop().call_soon(self.log.append, ("reply",))

    def queue_picture(self, picture, *, bound=None):
        self.log.append(("picture", dict(picture)))
        self.bound = bound
        return not self.refuse


class _Call:
    _robot_face_claim = True

    def __init__(self, log):
        self.provider = _Provider(log)


@pytest.fixture
def call(monkeypatch):
    log = []
    face = _Call(log)
    monkeypatch.setattr(session_module, "_active", face)

    async def announce(text, *, source, still_relevant=None, summon=False, **kw):
        if still_relevant is not None and not still_relevant():
            return False
        await session_module._active.provider.send_text(text)
        return True

    from app import events

    monkeypatch.setattr(events, "announce", announce)
    monkeypatch.setattr(stories, "picture", lambda topic, taps=True: (
        {"ok": True, "screen": "story", "topic": topic, "story": {}} if topic != "nope"
        else {"ok": False, "error": "unknown_story"}))
    monkeypatch.setattr(event_host, "_robot_settling", lambda: False)
    monkeypatch.setattr(event_host, "ceremony_now", lambda: False)
    rows = []
    monkeypatch.setattr(scene_pictures.turnlog, "record", lambda _row, **f: rows.append((_row, f)))
    face.rows = rows
    return face


def _line(sc, source, text="ข้อความระบบ"):
    async def go():
        event_host.STATE["seq"] += 1
        await event_host._say_line(text, source, sc, event_host.STATE["seq"])
        await asyncio.sleep(0)
    asyncio.run(go())


def test_the_arrival_line_puts_its_story_up_right_after_the_text_and_ahead_of_her_reply(call):
    sc = {"id": "welcome", "title_th": "รับแขก", "show": {"arrive": "lobby_where", "stand": "pools_all"}}
    _line(sc, "event_arrived")
    log = call.provider.log
    assert [x[0] for x in log] == ["send", "picture", "reply"]
    assert log[1][1] == {"topic": "lobby_where", "cue": "scene_welcome_arrive", "by": "scene"}
    assert call.provider.bound, "a scene line's picture is always bound to its own reply"
    assert ("event_scene_picture", {"cue": "scene_welcome_arrive", "topic": "lobby_where", "ok": True,
                                    "error": None}) in call.rows


def test_where_she_stands_the_stand_story_and_on_the_walk_the_start_story(call):
    sc = {"id": "farewell", "title_th": "ส่งแขก", "show": {"start": "location_beach", "stand": "pools_all"}}
    _line(sc, "event_scene")
    assert call.provider.log[1][1]["topic"] == "pools_all" and call.provider.log[1][1]["cue"] == "scene_farewell_stand"
    call.provider.log.clear()
    asyncio.run(event_host._say_start(sc, "กำลังไป", lambda: True))
    assert [x[0] for x in call.provider.log[:2]] == ["send", "picture"]
    assert call.provider.log[1][1]["topic"] == "location_beach"


def test_no_line_out_no_picture(call):
    sc = {"id": "tables", "title_th": "โต๊ะ", "show": "facilities_overview"}

    async def go():
        event_host.STATE["seq"] += 1
        seq = event_host.STATE["seq"]
        # a red stop since the press: the line is dropped before it is sent
        await event_host._say_line("x", "event_arrived", sc, seq, stops_seen=event_walk.stops() - 1)
        # ...and a press gone stale while announce waited (its still_relevant refuses at the send): the picture
        # was prepared, the text never went out -- nothing goes up
        await event_host._say_start(sc, "x", lambda: False)
    asyncio.run(go())
    assert call.provider.log == []


def test_a_story_the_catalog_refuses_and_a_call_that_is_not_the_face_go_bare(call, monkeypatch):
    _line({"id": "tables", "title_th": "โต๊ะ", "show": "nope"}, "event_arrived")
    assert [x[0] for x in call.provider.log] == ["send", "reply"]
    assert ("event_scene_picture", {"scene": "tables", "kind": "arrive", "topic": "nope", "ok": False,
                                    "error": "unknown_story"}) in call.rows
    call.provider.log.clear()
    monkeypatch.setattr(call, "_robot_face_claim", False)
    _line({"id": "tables", "title_th": "โต๊ะ", "show": "facilities_overview"}, "event_arrived")
    assert [x[0] for x in call.provider.log] == ["send", "reply"]
    assert any(r[1].get("error") == "not_face" for r in call.rows)
    # a provider that cannot bind it to the line's reply: no picture at all (not one that floats to a later answer)
    call.provider.log.clear()
    monkeypatch.setattr(call, "_robot_face_claim", True)
    monkeypatch.setattr(_Provider, "binds_pictures", False)
    _line({"id": "tables", "title_th": "โต๊ะ", "show": "facilities_overview"}, "event_arrived")
    assert [x[0] for x in call.provider.log] == ["send", "reply"]
    assert any(r[1].get("error") == "unsupported" for r in call.rows)


def test_no_call_yet_is_said_so_and_a_press_with_its_still_rings_first(call, monkeypatch):
    """Review 29 Nov: with no call up at the press, the check ran before the line's announce rang the bell -- the line
    went out bare and the log blamed "not_face". It says "no_call" now; given the press's `still` (the proposed
    event_host change) the bell rings first, as the walk's does, and the picture goes up."""
    from app import event_walk

    monkeypatch.setattr(session_module, "_active", None)
    got = asyncio.run(scene_pictures.prepare("park_green", "roam_lobby", "stand"))
    assert got is None and call.rows[-1][1]["error"] == "no_call"
    rang = []

    async def call_for(still, *, reason="event_walk"):
        rang.append((reason, still()))
        session_module._active = call                     # the call came up
        return True

    monkeypatch.setattr(event_walk, "call_for", call_for)
    got = asyncio.run(scene_pictures.prepare("park_green", "roam_lobby", "stand", still=lambda: True))
    assert rang == [("event_scene_picture", True)]
    assert got is not None and got[1]["topic"] == "park_green" and got[1]["by"] == "scene"


def test_a_scene_without_show_calls_say_exactly_as_before(monkeypatch):
    seen = []

    async def say(text, source, still):                  # the old signature: no `picture` keyword
        seen.append(source)
        return True

    monkeypatch.setattr(event_host, "_say", say)
    monkeypatch.setattr(event_host, "_robot_settling", lambda: False)
    _line({"id": "rest", "title_th": "แท่น"}, "event_arrived")
    asyncio.run(event_host._say_start({"id": "rest", "title_th": "แท่น"}, "ขอตัว", lambda: True))
    assert seen == ["event_arrived", "event_scene"]


def test_the_cards_say_puts_up_the_story_of_the_line_it_says(call, monkeypatch, tmp_path):
    from app.config import settings

    doc = json.loads(EVENT_FILE.read_text(encoding="utf-8"))
    doc["scenes"] = [{"id": "tables", "title_th": "โต๊ะ", "stops": [],
                      "on_arrive_th": "ทักแขกที่โต๊ะ", "on_stand_th": "ทักแขกใกล้ๆ",
                      "show": {"arrive": "facilities_overview", "stand": "park_green"}}]
    path = tmp_path / "floor1_event.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(settings, "event_file", str(path))
    monkeypatch.setattr(event_walk, "RUN_DIR", tmp_path / ".run")
    event_host.reset()
    r = asyncio.run(event_host.manual_say("tables"))
    assert r["ok"] and r["kind"] == "stand"
    assert [x[0] for x in call.provider.log][:2] == ["send", "picture"]
    assert call.provider.log[1][1]["topic"] == "park_green" and call.provider.log[1][1]["cue"] == "scene_tables_stand"


# ---- bound to its own reply (the real Gemini provider; review 29 Nov) --------------------------------------------

from types import SimpleNamespace  # noqa: E402

from app.providers.base import ProviderEvent  # noqa: E402
from tests.test_event_cues import (  # noqa: E402,F401 -- fixtures
    _drain, _gemini, _msg, _no_reconnect, _read_all, _session, _Socket, face, rows, script, voice)

VOICE = b"\x10\x27" * 4800            # 0.2 s of a voice loud enough to be her speaking
SCENE = {"topic": "location_beach", "cue": "scene_welcome_start", "by": "scene"}


def _guest_words(text):
    content = SimpleNamespace(interrupted=False, input_transcription=SimpleNamespace(text=text, finished=True),
                              output_transcription=None, model_turn=None, turn_complete=False)
    return SimpleNamespace(session_resumption_update=None, go_away=None, usage_metadata=None,
                           tool_call_cancellation=None, tool_call=None, server_content=content)


def _run(provider, monkeypatch, *messages):
    async def model():
        for m in messages:
            yield m

    provider._session = _Socket(model)
    _no_reconnect(provider, monkeypatch)
    got = []
    asyncio.run(_read_all(provider, got))
    return got + _drain(provider)


def _pictures(events_):
    return [e.data for e in events_ if e.kind == "story_picture"]


def test_bound_her_voiced_reply_carries_it_ahead_of_its_first_words(monkeypatch):
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    got = _run(provider, monkeypatch, _msg(text="ยินดีต้อนรับค่ะ", audio=VOICE), _msg(turn_complete=True))
    kinds = [e.kind for e in got]
    assert kinds.index("story_picture") < min(kinds.index("assistant_transcript"), kinds.index("audio"))
    assert _pictures(got) == [SCENE], "carried once, and her voiced reply keeps it up"
    assert provider.scene_picture_up(), "up with the answer just ended (the red stop's to take down)"
    # the next turn's output ends its tracking: a later stop is that answer's, not the scene line's
    _run(provider, monkeypatch, _msg(text="ค่ะ", audio=VOICE, turn_complete=True))
    assert not provider.scene_picture_up()


@pytest.mark.parametrize("before", ["interrupted", "guest_words", "empty_turn"])
def test_bound_it_never_rides_on_what_comes_after_a_guest_or_an_empty_turn(monkeypatch, before):
    """A guest spoke before her first word (his transcript, or the `interrupted` of the turn), or her reply was an
    empty turn: what she says next is not this line's reply -- the story must not land ahead of it."""
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    first = {"interrupted": _msg(interrupted=True), "guest_words": _guest_words("ห้องน้ำอยู่ไหน"),
             "empty_turn": _msg(turn_complete=True)}[before]
    got = _run(provider, monkeypatch, first, _msg(text="ห้องน้ำอยู่ทางนี้ค่ะ", audio=VOICE, turn_complete=True))
    assert _pictures(got) == []
    assert provider._picture_pending is None and not provider.scene_picture_up()


def test_bound_the_guests_own_voice_drops_it(monkeypatch):
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    provider._bound_drop("guest")                        # the local VAD's start (`_feed_gate`) calls exactly this
    assert provider._picture_pending is None
    import inspect

    from app.providers import gemini

    src = inspect.getsource(gemini.GeminiProvider._feed_gate)
    start = src.index('ProviderEvent(kind="speech_started")')
    assert 'self._bound_drop("guest")' in src[start:start + 300], "the guest's voice start drops it"


def test_bound_a_tool_call_drops_it(monkeypatch):
    """3.8 ends a turn before it calls a tool: a scene line sent in that gap must not put its story over the guest's
    present_story answer."""
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    got = _run(provider, monkeypatch, _msg(tool="c1"),
               _msg(text="นี่คือภาพสระค่ะ", audio=VOICE, turn_complete=True))
    assert provider._tool_batches.qsize() == 1, "the guest's call was received"
    assert _pictures(got) == [] and provider._picture_pending is None and not provider.scene_picture_up()


def test_bound_a_line_cut_by_a_guest_is_not_the_next_answers_to_stop(monkeypatch):
    """Up with her line, then a guest cut in: the guest's answer that follows is not the scene line's -- a red stop
    during it must not be told a scene picture is up (it would take down HIS answer's screen)."""
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    got = _run(provider, monkeypatch, _msg(text="ยินดีต้อน", audio=VOICE), _msg(interrupted=True),
               _msg(text="ห้องน้ำอยู่ทางนี้ค่ะ", audio=VOICE))
    assert _pictures(got) == [SCENE]
    assert not provider.scene_picture_up()


def test_bound_out_with_no_voice_it_comes_back_down(monkeypatch):
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    got = _run(provider, monkeypatch, _msg(text="อืม"), _msg(turn_complete=True))
    assert _pictures(got) == [SCENE, {"clear": True}]


def test_unbound_a_read_cues_picture_is_as_it_was(monkeypatch):
    """The ceremony's read cue (event_cues, no `bound`) keeps its own rules: an `interrupted` before her reading is
    the OLD reply's (review 7 Nov, A5) and must not drop it."""
    provider = _gemini(monkeypatch)
    pic = {"topic": "location_beach", "cue": "s1_greet", "by": "cue"}
    assert provider.queue_picture(dict(pic))
    got = _run(provider, monkeypatch, _msg(interrupted=True), _msg(text="สวัสดีค่ะ", audio=VOICE, turn_complete=True))
    assert _pictures(got) == [pic]


def test_take_back_acts_only_on_its_own_picture(monkeypatch):
    provider = _gemini(monkeypatch)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    assert provider.take_back_picture("t0") is None and provider._picture_pending is not None
    assert provider.take_back_picture("t1") == "dropped" and provider._picture_pending is None
    assert _drain(provider) == [], "a picture that never went up is not cleared (that would take down another)"
    assert provider.queue_picture(dict(SCENE), bound="t2")
    provider._picture_first([ProviderEvent(kind="assistant_transcript", text="ค่ะ")])     # out, no voice yet
    assert provider.take_back_picture("t2") == "cleared"
    assert _pictures(_drain(provider)) == [{"clear": True}]


def test_put_up_takes_it_back_when_no_voice_came(call, monkeypatch):
    monkeypatch.setattr(scene_pictures, "TAKE_BACK_S", 0.01)
    taken = []
    call.provider.take_back_picture = lambda token: taken.append(token) or "cleared"

    async def go():
        assert scene_pictures.put_up((call, dict(SCENE)))
        await asyncio.sleep(0.05)
    asyncio.run(go())
    assert taken == [call.provider.bound]
    assert call.rows[-1][1]["error"] == "no_voice_cleared"


def test_the_red_stop_takes_a_scene_lines_story_down_with_her_answer(rows, face, monkeypatch):
    """Review 29 Nov: event_cues.cut stopped her answer with clear=False, so the scene story jumped to its end and
    stood on the face and the hall screen."""
    import time

    from app import event_cues

    provider = _gemini(monkeypatch)
    sess = _session(provider)
    assert provider.queue_picture(dict(SCENE), bound="t1")
    provider._picture_first([ProviderEvent(kind="audio", audio=VOICE)])
    provider._bound_voiced()
    sess._play_until = time.monotonic() + 5.0                # her line still playing
    assert asyncio.run(event_cues.cut("staff")) is True
    out = _drain(provider)
    assert [e.kind for e in out] == ["interrupted", "story_picture"] and out[1].data == {"clear": True}
    assert not provider.scene_picture_up()
    # her own answer with no scene picture: the stop is as it was (nothing cleared)
    sess._play_until = time.monotonic() + 5.0
    assert asyncio.run(event_cues.cut("staff")) is True
    assert [e.kind for e in _drain(provider)] == ["interrupted"]


def test_a_scene_picture_is_not_her_telling_the_story(monkeypatch):
    """Review 29 Nov: marked "just told", search kept "how far is the sea?" from location_beach for 90 s."""
    from app.session import VoiceSession

    marked, sent = [], []
    monkeypatch.setattr(stories, "mark_shown", lambda topic: marked.append(topic))
    monkeypatch.setattr(stories, "picture", lambda topic, taps=True: {"ok": True, "screen": "story", "topic": topic,
                                                                      "story": {"taps": []}})
    sess = VoiceSession(ws=None)
    sess._robot_face_claim = True

    async def send(payload):
        sent.append(payload)

    monkeypatch.setattr(sess, "_send_json", send)
    asyncio.run(sess._story_picture(dict(SCENE)))
    assert marked == [] and sent and sent[-1]["result"]["topic"] == "location_beach"
    asyncio.run(sess._story_picture({"topic": "location_beach", "cue": "s1_greet", "by": "cue"}))
    assert marked == ["location_beach"], "a ceremony cue's picture is marked as before"
