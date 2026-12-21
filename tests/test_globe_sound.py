"""The globe's sound on the hall's screen (owner 26 Nov ~13:20: at the end of the ceremony staff press when Khun Miki's hand
is on the LED globe; the clip plays on the globe from its own laptop -- app/globe_clip.py -- and has no sound track; the
sound comes from the hall's screen). app/face_mirror.py `globe_sound` + client/assets/catwalk-music.js:
* only with CATWALK_MUSIC, a `catwalk_globe` file and a screen -- since 28 Nov in any app's call or none (card 4 from
  Emma Event, owner "เวลากดการ์ด 4 ... อยากให้มีเสียง"), from `from_s` (where the globe's picture starts);
* once, never a loop; a walk's loop still on goes; her voice silences it like the rest;
* `stop`, `off` and the red stop end it -- not the call over / the show mode left / a walk's end (`keep_globe`)."""
from __future__ import annotations

import json

import pytest

from app import face_mirror
from tests.test_catwalk_music import _call, _clean, _screen, _sent, _say, _state, browser, on, page  # noqa: F401


@pytest.fixture
def globe(on):  # noqa: F811
    (on / "catwalk_globe.opus").write_bytes(b"sound globe")
    return on


def test_play_and_stop_are_said_in_the_show_mode(globe):  # noqa: F811
    q = _screen()
    _call()
    _sent(q)
    assert face_mirror.globe_sound("play") is True
    assert _sent(q) == [{"type": "catwalk", "op": "globe"}]
    assert face_mirror.globe_sound("stop") is True
    assert _sent(q) == [{"type": "catwalk", "op": "globe_off"}]
    assert face_mirror.globe_sound("loop") is False


def test_nothing_without_the_file_the_switch_or_a_screen(on, monkeypatch):  # noqa: F811
    q = _screen()
    _call()
    _sent(q)
    assert face_mirror.globe_sound("play") is False                        # (no catwalk_globe file)
    (on / "catwalk_globe.flac").write_bytes(b"x")
    face_mirror._clients.clear()
    _call()
    assert face_mirror.globe_sound("play") is False                        # (no screen)
    from app.config import settings

    monkeypatch.setattr(settings, "catwalk_music", False)
    _screen()
    assert face_mirror.globe_sound("play") is False


@pytest.mark.parametrize("call", ["event", "none"])
def test_card_4_from_emma_event_or_no_call_has_its_sound_too(globe, call):  # noqa: F811
    """Owner 28 Nov ("เวลากดการ์ด 4 กับเล่นคลิปลูกโลก อยากให้มีเสียง"): the rehearsal's press from Emma Event said sound=false
    (no ceremony show mode). The hall's sound plays for card 4 whatever app the call is -- or with no call at all."""
    q = _screen()
    if call == "event":
        _call("event")
    _sent(q)
    assert face_mirror.globe_sound("play") is True
    assert _sent(q) == [{"type": "catwalk", "op": "globe"}]


def test_the_sound_starts_where_the_globes_picture_starts(globe):  # noqa: F811
    q = _screen()
    _sent(q)
    assert face_mirror.globe_sound("play", from_s=8.0) is True
    assert _sent(q) == [{"type": "catwalk", "op": "globe", "from_s": 8.0}]
    for bad in (-1, 0, 61, "x", None, float("nan")):                       # (nothing sensible: from the start)
        assert face_mirror.globe_sound("play", from_s=bad) is True
        assert _sent(q) == [{"type": "catwalk", "op": "globe"}], bad


def test_only_the_red_stop_ends_it_not_the_call_over_or_another_apps_call(globe):  # noqa: F811
    """Since 28 Nov the clip plays on on the globe whatever the calls do -- its sound with it: the call over, a call of
    another app (show mode left) and a walk's end (`off`) no longer take it mid-clip; the red stop does."""
    q = _screen()
    _call()
    face_mirror.catwalk("walk")
    face_mirror.globe_sound("play")
    _sent(q)
    face_mirror.publish_json({"type": "ready", "output_rate": 24000, "profile": "event"})   # (show mode left)
    assert _sent(q) == [{"type": "catwalk", "op": "off", "keep_globe": True}]
    face_mirror.call_ended()
    assert _sent(q) == [] and face_mirror._state["globe"] is not None
    assert face_mirror.catwalk("off") is True
    assert _sent(q) == [{"type": "catwalk", "op": "off", "keep_globe": True}]
    # a hall screen back from a blink meanwhile: told the walk's music is off, the globe's kept
    assert json.loads(face_mirror.snapshot()[-1]) == {"type": "catwalk", "op": "off", "keep_globe": True}
    face_mirror.subtitle_cut()                                             # the red stop
    assert {"type": "catwalk", "op": "globe_off"} in _sent(q) and face_mirror._state["globe"] is None
    assert json.loads(face_mirror.snapshot()[-1]) == {"type": "catwalk", "op": "off"}


def test_the_globe_is_not_kept_past_its_own_length(globe, monkeypatch):  # noqa: F811
    q = _screen()
    face_mirror.globe_sound("play")
    _sent(q)
    monkeypatch.setitem(face_mirror._state, "globe", face_mirror._state["globe"] - face_mirror.GLOBE_SOUND_S - 1)
    assert json.loads(face_mirror.snapshot()[-1]) == {"type": "catwalk", "op": "off"}


def _ready4(pg):
    pg.evaluate("() => window.CatwalkMusic.files({ walk: '/catwalk/walk?v=1', guests: '/catwalk/guests?v=1', "
                "hit: '/catwalk/hit?v=1', globe: '/catwalk/globe?v=1' })")
    pg.wait_for_function("() => window.CatwalkMusic.state().ready.length === 4")


def test_it_plays_once_takes_the_hall_and_ends(page):  # noqa: F811
    _ready4(page)
    _say(page, op="walk", track="walk")
    page.wait_for_timeout(200)
    assert _state(page)["playing"] == "walk"
    _say(page, op="globe")
    s = _state(page)
    assert s["globe"] is True and s["playing"] is None                    # (the walk's loop gave way)
    page.wait_for_timeout(1700)                                          # (past the file's own 1.2 s: once, not a loop)
    assert _state(page)["globe"] is False
    _say(page, op="globe")
    assert _state(page)["globe"] is True
    _say(page, op="globe_off")
    assert _state(page)["globe"] is False


def test_off_and_the_page_stop_end_it_and_her_voice_silences_it(page):  # noqa: F811
    _ready4(page)
    _say(page, op="globe")
    _say(page, op="duck")
    page.wait_for_timeout(800)
    assert _state(page)["duck_gain"] <= 0.01 and _state(page)["globe"] is True
    _say(page, op="unduck")
    _say(page, op="off")
    assert _state(page)["globe"] is False
    _say(page, op="globe")
    page.evaluate("() => window.CatwalkMusic.stop(0.1, true)")          # (the red stop's: mirrorCatwalkStop(true))
    assert _state(page)["globe"] is False


def test_the_calls_and_the_walks_end_leave_the_globes_sound_alone(page):  # noqa: F811
    """Owner 28 Nov: card 4 from Emma Event -- the call over / the show mode left / the show at rest (the page's
    mirrorCatwalkStop() without the red stop) and an `off` marked keep_globe (a walk's end, a rejoin) end the walk's music
    only; the globe's plays on."""
    _ready4(page)
    _say(page, op="walk", track="walk")
    page.wait_for_timeout(150)
    _say(page, op="globe")
    page.evaluate("() => window.CatwalkMusic.stop(0.1)")
    assert _state(page)["globe"] is True
    _say(page, op="off", keep_globe=True)
    assert _state(page)["globe"] is True
    page.evaluate("() => window.CatwalkMusic.lost()")                    # (its timer: not the globe's either)
    assert _state(page)["globe"] is True


def test_it_starts_from_from_s(page):  # noqa: F811
    """The hall's sound from where the globe's picture starts (0:08 since the laptop's agent v9). The engine has no clock
    of the source node to read: the offset is checked at the call (AudioBufferSourceNode.start is wrapped)."""
    _ready4(page)
    page.evaluate("""() => { window.__starts = [];
        const real = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function (when, off) { window.__starts.push(off === undefined ? null : off);
                                                                      return real.apply(this, arguments); }; }""")
    _say(page, op="globe", from_s=0.5)
    _say(page, op="globe")
    _say(page, op="globe", from_s=99)                                       # (past the file: from the start)
    assert page.evaluate("() => window.__starts") == [0.5, 0, 0]


def test_asked_before_its_file_is_here_it_starts_when_it_comes(page):  # noqa: F811
    _say(page, op="globe")
    assert _state(page)["globe"] is False
    _ready4(page)
    page.wait_for_function("() => window.CatwalkMusic.state().globe === true")
