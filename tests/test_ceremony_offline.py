"""The opening ceremony through an internet outage (CEREMONY_OFFLINE_KEEP, app/ceremony_offline.py).

Owner, 26 Nov 2026: "อยากให้ถึงวันจริงสามารถรันทุกอย่างได้เองและดี". The scripted ceremony needs no Gemini,
yet its call -- which IS the ceremony mode -- ended with Gemini, and every press, walk, card and debut
with it. What these hold down, through `handle_connection` with a fake robot-face socket (no network,
no model, nothing loaded):

* switch on, the ceremony app's face, the dial fails for the network: the SAME call stays up on the
  deaf offline voice -- no error frame, no close; the ceremony stays claimed, the cue's live call is
  there, a pressed recording plays to the page, a walk finds its call without ringing;
* a live call that drops for good (its rejoins failed): the same -- and a recorded line under way is
  played to its end first (`GeminiProvider.line_tail`);
* the way back: Gemini only at a quiet moment -- never while a line is said or still heard, a walk or a
  card runs; dialled beside the offline voice, swapped in place (the call and the claim never end);
* the offline voice here answers nothing and captions nothing (follow mode gets no words);
* switch off, or any other profile / a desk tab: exactly the old error and close.
"""
from __future__ import annotations

import asyncio
import json
import socket
import time
import types

import pytest

from app import ceremony, ceremony_offline, event_cues, event_walk, net_health, robot_face_link
from app.config import settings
from app.providers import ProviderError
from app.providers.base import ProviderEvent
from tests.test_event_cues import script, voice  # noqa: F401 -- fixtures

FACE_UA = "Mozilla/5.0 EmmaRobot/1.0 EmmaBridge/1"
SECOND = 24000 * 2                                   # bytes of one second of her 24 kHz PCM16


def _network_failure() -> ProviderError:
    """What GeminiProvider.__aenter__ raises when the robot cannot resolve the Live host."""
    try:
        raise socket.gaierror(-3, "robot_dns: generativelanguage.googleapis.com (timed out)")
    except socket.gaierror as cause:
        try:
            raise ProviderError("Could not open a Gemini Live session: %s" % cause) from cause
        except ProviderError as wrapped:
            return wrapped


DROP_TEXT = "ConnectionClosedError: no close frame received or sent (abnormal closure, 1006)"


class _Page:
    """The robot face's call socket: held open until `release` is set (or `hold_s`)."""

    def __init__(self, ua: str = FACE_UA, hold_s: float | None = None):
        self.headers = {"user-agent": ua}
        self.query_params = {}
        self.hold_s = hold_s
        self.release = asyncio.Event()
        self.sent: list[str] = []
        self.audio: list[bytes] = []
        self.closed = False
        self.ready = asyncio.Event()

    async def accept(self):
        pass

    async def receive(self):
        if self.hold_s is not None:
            await asyncio.sleep(self.hold_s)
        else:
            await self.release.wait()
        return {"type": "websocket.disconnect"}

    async def send_text(self, text):
        self.sent.append(text)
        if json.loads(text).get("type") == "ready":
            self.ready.set()

    async def send_bytes(self, data):
        self.audio.append(bytes(data))

    async def close(self, *a, **k):
        self.closed = True
        self.release.set()

    def frames_of(self, kind=None):
        out = [json.loads(text) for text in self.sent]
        return [f for f in out if kind is None or f.get("type") == kind]


class _Gemini:
    """A Gemini dial: fails with `fail`, or opens; its stream plays `script`, then -- with `drop`
    set -- waits for it and ends as GeminiProvider does when its rejoins failed (an error event)."""

    input_sample_rate = 16000
    output_sample_rate = 24000
    session_limit_minutes = 15
    auto_resumes = True
    model = "fake-live"
    plays_recorded = False

    def __init__(self, fail: BaseException | None = None, script=(), drop: asyncio.Event | None = None,
                 tail=()):
        self.fail = fail
        self.script = list(script)
        self.drop = drop
        self.tail = list(tail)
        self.entered = 0
        self.exited = 0
        self.audio_in = 0
        self.texts: list[str] = []
        self.hooks: list = []
        self.stood_down = 0
        self._vad_gate = types.SimpleNamespace(voice_door=None)

    async def __aenter__(self):
        self.entered += 1
        if self.fail is not None:
            raise self.fail
        return self

    async def __aexit__(self, *exc):
        self.exited += 1
        return False

    def stand_down_floor(self):
        self.stood_down += 1

    def watch_segments(self, hook, *, keep_audio=False):
        self.hooks.append(hook)
        return True

    async def send_text(self, text):
        self.texts.append(text)

    async def send_audio(self, data):
        self.audio_in += 1

    async def events(self):
        for event in self.script:
            yield event
        if self.drop is not None:
            await self.drop.wait()
            yield ProviderEvent(kind="error", text=DROP_TEXT)
            return
        if self.fail is None:
            await asyncio.Event().wait()       # an open call's stream: until it is closed

    async def line_tail(self, limit_s=90.0):
        for event in self.tail:
            yield event


@pytest.fixture
def rows(monkeypatch):
    from app import turnlog

    out: list[dict] = []
    monkeypatch.setattr(turnlog, "record", lambda event, **f: out.append({"event": event, **f}))
    return out


@pytest.fixture
def keep_on(monkeypatch):
    """The switch on, the way back quick (and asked of a probe that says what the test says)."""
    monkeypatch.setattr(settings, "ceremony_offline_keep", True)
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "idle_timeout_s", 0)
    monkeypatch.setattr(settings, "canva_url", "")
    monkeypatch.setattr(ceremony_offline, "BACK_WATCH_S", 0.02)
    monkeypatch.setattr(ceremony_offline, "BACK_QUIET_S", 0.1)
    monkeypatch.setattr(ceremony_offline, "BACK_RECHECK_S", 0.0)
    monkeypatch.setattr(ceremony_offline, "BACK_RETRY_S", 0.05)
    link = {"up": False}

    async def probe(*a, **k):
        return (True, "probe_ok") if link["up"] else (False, "dns")

    monkeypatch.setattr(net_health, "probe", probe)
    return link


def _dials(monkeypatch, *providers):
    """`get_provider` for the session: each Gemini dial takes the next fake; "offline" never comes
    through here (the keeper builds its own deaf one)."""
    from app import session as session_module

    queue = list(providers)
    asked: list[str] = []

    def get_provider(name, *a, **k):
        asked.append(name)
        assert name == "gemini", "the keeper builds the offline voice itself"
        return queue.pop(0)

    monkeypatch.setattr(session_module, "get_provider", get_provider)
    return asked


async def _until(cond, limit: float = 3.0, what: str = "condition"):
    deadline = time.monotonic() + limit
    while not cond():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for " + what)
        await asyncio.sleep(0.01)


def _keeper():
    from app import session as session_module

    provider = getattr(session_module._active, "provider", None)
    assert isinstance(provider, ceremony_offline.Keeper)
    return provider


async def _press(cue_id: str = "s1_greet") -> dict:
    return await event_cues.play(cue_id, by="staff")


# ---- the dial fails: the same call goes on ------------------------------------------------------------

def test_a_failed_dial_keeps_the_ceremony_call_and_a_pressed_recording_plays(
        monkeypatch, rows, keep_on, script, voice):
    pcm = b"\x10\x00" * (SECOND // 2 // 2)                  # 0.5 s of her voice
    voice["s1_greet"] = pcm
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()))
    page = _Page()
    from app import session as session_module

    def no_ring(*a, **k):
        raise AssertionError("a walk rang the bell with the call up")

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        assert keeper.offline and keeper.model == "offline"
        # the ceremony is still the robot's: claimed, the cue's live call there, a walk's call up
        assert ceremony.on() and event_cues._live_call() is session_module._active
        assert event_walk._call_ready()
        from app import wake

        monkeypatch.setattr(wake, "summon", no_ring)
        assert await event_walk.call_for(lambda: True) is True
        snap = ceremony_offline.snapshot()
        assert snap["on"] is True and snap["text_th"] == "เน็ตหลุด — โหมดกดเองยังใช้ได้"
        assert snap["why"] == "dial" and snap["category"] == "network" and snap["back"] == "waiting_net"
        result = await _press()
        assert result.get("ok") is True and result.get("mode") == "recorded", result
        await _until(lambda: b"".join(page.audio) == pcm, what="the recording on the page")
        await _until(lambda: page.frames_of("turn_complete"), what="her turn's end")
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini"], "no second dial: the link never came back"
    assert not page.frames_of("error"), "a kept ceremony is not an error on the face"
    ready = page.frames_of("ready")
    assert len(ready) == 1 and ready[0]["provider"] == "gemini" and "offline" not in ready[0]
    assert (ready[0]["input_rate"], ready[0]["output_rate"]) == (16000, 24000)
    said = "".join(f["text"] for f in page.frames_of("assistant_transcript")).split()
    assert said == event_cues._pick("s1_greet")[0]["th"].split()
    on = [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "on"]
    assert on == [{"event": "ceremony_offline", "action": "on", "why": "dial", "category": "network"}]
    assert [r["reason"] for r in rows if r["event"] == "session_end"] == ["browser_closed"]
    assert not ceremony.on(), "the call's own end still ends the mode"
    assert ceremony_offline.STATE["on"] is False


def test_on_the_offline_voice_nothing_heard_is_answered_or_captioned(monkeypatch, rows, keep_on):
    """Deaf by construction: no gate, no recognizer, no route; a server text (a scene's "say it yourself",
    a follow-up) is dropped -- the follow mode gets no words and the room no answer."""
    from app.offline import asr
    from app import session as session_module

    def no_engine():
        raise AssertionError("the recognizer was loaded")

    monkeypatch.setattr(asr, "engine", no_engine)
    _dials(monkeypatch, _Gemini(fail=_network_failure()))
    page = _Page()

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        assert keeper._vad_gate is None and keeper.listens is False
        await keeper.send_audio(b"\x01\x02" * 8000)
        await keeper.send_text("[ระบบ] พูดประโยคนี้: Hello everyone")
        await asyncio.sleep(0.2)
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert not page.frames_of("user_transcript") and not page.frames_of("assistant_transcript")
    assert page.audio == []
    assert not [r for r in rows if r["event"] in ("offline_asr", "offline_route")]


def test_a_server_text_on_the_offline_voice_ends_its_turn_and_holds_no_press(
        monkeypatch, rows, keep_on, script, voice):
    """events.announce clears `turn_idle` for the answer it sends a text for; the deaf voice says nothing
    and ends that turn at once -- or the next press waited VOICE_WAIT_S (15 s) for a turn that never ended."""
    voice["s1_greet"] = b"\x11\x00" * 2400
    _dials(monkeypatch, _Gemini(fail=_network_failure()))
    page = _Page()
    from app import events
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        session = session_module._active
        assert await events.announce("[ระบบ] พูดประโยคต้อนรับของฉากนี้", source="scene") is True
        await _until(lambda: session.turn_idle.is_set(), limit=2.0, what="the text's turn over")
        started = time.monotonic()
        result = await _press()
        assert result.get("ok") is True, result
        assert time.monotonic() - started < 3.0, "the press did not wait for a turn that never ends"
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    said = "".join(f["text"] for f in page.frames_of("assistant_transcript"))
    assert "ต้อนรับ" not in said, "nothing of the server's text is ever said"


def test_a_link_known_down_opens_the_offline_voice_without_a_dial(monkeypatch, rows, keep_on):
    monkeypatch.setattr(settings, "net_status", True)
    monkeypatch.setattr(settings, "net_probe_s", 15.0)
    net_health.health.failure("dns")
    net_health.health.failure("dns")
    assert net_health.health.offline()
    gemini = _Gemini()
    _dials(monkeypatch, gemini)
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        assert _keeper().offline and ceremony.on()
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert gemini.entered == 0, "no 10 s deaf dial into a link known down"
    assert [r["why"] for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "on"] == ["net_state"]


# ---- the call drops for good -------------------------------------------------------------------------

def test_a_live_call_lost_for_good_goes_on_offline_and_its_line_plays_out(
        monkeypatch, rows, keep_on, script, voice):
    """Gemini's own resume and fresh try failed (its stream ends with an error): no error frame, the
    ceremony stays claimed, the line still being pushed reaches the page whole, then a pressed recording
    plays on the offline voice."""
    pcm = b"\x20\x00" * (SECOND // 2 // 4)
    voice["s1_greet"] = pcm
    drop = asyncio.Event()
    tail = [ProviderEvent(kind="assistant_transcript", text="the rest "),
            ProviderEvent(kind="audio", audio=b"\x07\x00" * 480),
            ProviderEvent(kind="turn_complete")]
    live = _Gemini(script=[ProviderEvent(kind="assistant_transcript", text="Hello "),
                           ProviderEvent(kind="audio", audio=b"\x05\x00" * 480)], drop=drop, tail=tail)
    _dials(monkeypatch, live)
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        assert not keeper.offline and keeper.model == "fake-live"
        await _until(lambda: len(page.audio) == 1, what="the live call's audio")
        session = session_module._active
        session.turn_idle.clear()                        # a turn of the lost call's that never ended
        drop.set()
        await _until(lambda: keeper.offline, what="the offline voice")
        assert ceremony.on() and event_cues._live_call() is session
        assert session.turn_idle.is_set(), "nothing of the lost call holds the next press up"
        assert live.exited >= 1, "the dead Gemini is closed"
        before = len(page.audio)
        result = await _press()
        assert result.get("ok") is True, result
        await _until(lambda: b"".join(page.audio[before:]) == pcm, what="the recording on the page")
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert not page.frames_of("error")
    assert page.audio[0] == b"\x05\x00" * 480 and page.audio[1] == b"\x07\x00" * 480, \
        "the line under way when the link dropped played to its end, before anything else"
    said = "".join(f["text"] for f in page.frames_of("assistant_transcript"))
    assert said.startswith("Hello the rest ")
    on = [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "on"]
    assert on == [{"event": "ceremony_offline", "action": "on", "why": "drop", "category": "network"}]
    assert [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "line_tail"]
    assert [r["reason"] for r in rows if r["event"] == "session_end"] == ["browser_closed"]


def test_a_turn_of_the_lost_call_that_never_ended_holds_nothing_up(monkeypatch, rows, keep_on):
    """The call drops mid-answer (no line of ours under way, no turn end ever coming): `turn_idle` is set
    when the offline voice takes over -- or every announcement and press waits for that turn."""
    drop = asyncio.Event()
    _dials(monkeypatch, _Gemini(drop=drop))
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper, session = _keeper(), session_module._active
        session.turn_idle.clear()
        drop.set()
        await _until(lambda: keeper.offline, what="the offline voice")
        assert session.turn_idle.is_set()
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())


def test_without_the_offline_voice_a_lost_call_ends_as_it_always_did(monkeypatch, rows, keep_on):
    """The offline voice did not open either: the error frame (a category, never the text) and the end."""
    drop = asyncio.Event()
    _dials(monkeypatch, _Gemini(drop=drop))

    def broken(*a, **k):
        raise RuntimeError("no offline voice here")

    monkeypatch.setattr(ceremony_offline, "offline_provider", broken)
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        drop.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    errors = page.frames_of("error")
    assert len(errors) == 1 and errors[0]["category"] == "network"
    assert "1006" not in json.dumps(errors), "never the provider's text on the page"
    assert [r["reason"] for r in rows if r["event"] == "session_end"] == ["upstream_error"]


# ---- the way back ------------------------------------------------------------------------------------

def test_gemini_comes_back_in_place_only_once_the_line_is_over(monkeypatch, rows, keep_on, script, voice):
    """The link back while a pressed line is still being heard: no swap until it has played out (with its
    tail); then a fresh Gemini dialled beside the offline voice and swapped in -- the call, the claim and
    `session.provider` never change, and Gemini's stream reaches the page."""
    pcm = b"\x30\x00" * int(24000 * 1.2)                  # 1.2 s of her voice
    voice["s1_greet"] = pcm
    back = _Gemini(script=[ProviderEvent(kind="assistant_transcript", text="I am back.")])
    first = _Gemini(fail=_network_failure())
    first._vad_gate.voice_door = "one_voice door"             # ONE_VOICE_PROFILES' door, set on the first gate
    asked = _dials(monkeypatch, first, back)
    hook = (lambda *a: None)
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        session = session_module._active
        assert keeper.offline
        assert keeper.watch_segments(hook, keep_audio=True) is True   # (focus's hook: Gemini's when back)
        keeper.stand_down_floor()
        result = await _press()
        assert result.get("ok") is True, result
        keep_on["up"] = True                                # the internet is back mid-line
        line_end = time.monotonic() + 1.2
        while time.monotonic() < line_end:
            assert keeper.offline and back.entered == 0, "never mid-line"
            assert event_cues.line_audible() or keeper._voice_until(time.monotonic()) > time.monotonic()
            await asyncio.sleep(0.05)
        await _until(lambda: not keeper.offline, limit=6.0, what="Gemini back")
        assert not event_cues.line_audible(), "only once the line (and its tail) was over"
        assert session_module._active is session and session.provider is keeper and ceremony.on()
        assert keeper._active is back and back.hooks == [hook] and back.stood_down == 1
        assert back._vad_gate.voice_door == "one_voice door", "the door goes on the next Gemini's gate"
        await _until(lambda: any(f.get("text") == "I am back." for f in page.frames_of("assistant_transcript")),
                     what="the new Gemini's words")
        assert ceremony_offline.snapshot() == {"on": False}
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini", "gemini"]
    assert back.entered == 1 and back.exited == 1
    off = [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "off"]
    assert len(off) == 1 and off[0]["reason"] == "network_back"
    assert [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "dial"][-1]["ok"] is True
    assert not page.frames_of("error")


@pytest.mark.parametrize("busy", ["walk", "card", "debut"])
def test_no_way_back_while_a_walk_a_card_or_the_debut_runs(monkeypatch, rows, keep_on, busy):
    back = _Gemini()
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()), back)
    running = {"on": True}
    probes = [(name, (lambda: running["on"]) if name == busy else (lambda: False))
              for name, _probe in ceremony_offline.PROBES]
    monkeypatch.setattr(ceremony_offline, "PROBES", tuple(probes))
    keep_on["up"] = True
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        await asyncio.sleep(0.6)
        assert keeper.offline and back.entered == 0, busy
        snap = ceremony_offline.snapshot()
        assert snap["back"] == "waiting_quiet" and snap["busy"] == busy
        running["on"] = False
        await _until(lambda: not keeper.offline, limit=4.0, what="Gemini back")
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini", "gemini"]


def test_something_starting_during_the_dial_back_holds_the_swap(monkeypatch, rows, keep_on):
    """A press lands while Gemini is being dialled: the new Gemini waits (BACK_HOLD_S) and is swapped in
    once it is over -- or closed, the offline voice untouched, and tried again later."""
    monkeypatch.setattr(ceremony_offline, "BACK_HOLD_S", 0.3)
    running = {"on": False}
    probes = [(name, (lambda: running["on"]) if name == "line" else (lambda: False))
              for name, _probe in ceremony_offline.PROBES]
    monkeypatch.setattr(ceremony_offline, "PROBES", tuple(probes))

    class _Slow(_Gemini):
        async def __aenter__(self):
            running["on"] = True                          # a press, the moment the dial goes out
            return await super().__aenter__()

    first, second = _Slow(), _Gemini()
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()), first, second)
    keep_on["up"] = True
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        await _until(lambda: first.exited == 1, what="the held Gemini closed")
        assert keeper.offline, "busy all through the hold: the offline voice stays"
        running["on"] = False
        await _until(lambda: not keeper.offline, limit=4.0, what="the next try")
        assert keeper._active is second
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini", "gemini", "gemini"]
    assert [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "dial_dropped"]


def test_a_failed_dial_back_leaves_the_offline_voice_and_waits(monkeypatch, rows, keep_on):
    retry = _Gemini(fail=_network_failure())
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()), retry, _Gemini())
    keep_on["up"] = True
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        await _until(lambda: retry.entered == 1, what="the first try back")
        assert keeper.offline and ceremony.on()
        await _until(lambda: not keeper.offline, limit=4.0, what="the second try back")
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini", "gemini", "gemini"]
    dials = [r["ok"] for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "dial"]
    assert dials == [False, True]
    assert not page.frames_of("error")


def test_a_dial_back_that_hangs_is_given_up_and_tried_again(monkeypatch, rows, keep_on):
    """CONNECT_TIMEOUT_S is 0 on the robot: a dial back whose setup never answers must not hold the way
    back for good (BACK_DIAL_MAX_S); the offline voice is untouched meanwhile."""
    monkeypatch.setattr(ceremony_offline, "BACK_DIAL_MAX_S", 0.2)

    class _Hang(_Gemini):
        async def __aenter__(self):
            self.entered += 1
            await asyncio.Event().wait()

    hang, good = _Hang(), _Gemini()
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()), hang, good)
    keep_on["up"] = True
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        await _until(lambda: not keeper.offline, limit=4.0, what="the try after the hung one")
        assert keeper._active is good and hang.exited >= 1, "the abandoned dial is closed"
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini", "gemini", "gemini"]
    dials = [(r["ok"], r.get("category")) for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "dial"]
    assert dials == [(False, "network"), (True, None)]


def test_a_first_dial_that_hangs_goes_offline_within_its_bound(monkeypatch, rows, keep_on):
    """CONNECT_TIMEOUT_S is 0 on the robot: a setup that never answers left the call with no provider (every
    press `no_call`). The first dial is bounded (FIRST_DIAL_MAX_S) and the ceremony goes on offline."""
    monkeypatch.setattr(ceremony_offline, "FIRST_DIAL_MAX_S", 0.3)

    class _Hang(_Gemini):
        async def __aenter__(self):
            self.entered += 1
            await asyncio.Event().wait()

    hang = _Hang()
    _dials(monkeypatch, hang)
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        started = time.monotonic()
        await asyncio.wait_for(page.ready.wait(), 5)
        assert time.monotonic() - started < 2.0
        assert _keeper().offline and event_cues._live_call() is session_module._active
        await _until(lambda: hang.exited >= 1, what="the abandoned dial closed")
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    on = [r for r in rows if r["event"] == "ceremony_offline" and r.get("action") == "on"]
    assert on == [{"event": "ceremony_offline", "action": "on", "why": "dial", "category": "network"}]


def test_the_way_back_survives_an_error_and_tries_again(monkeypatch, rows, keep_on):
    from app import session as session_module

    good = _Gemini()
    made = {"n": 0}

    def get_provider(name, *a, **k):
        made["n"] += 1
        if made["n"] == 1:
            return _Gemini(fail=_network_failure())
        if made["n"] == 2:
            raise RuntimeError("a Gemini that could not even be built")
        return good

    monkeypatch.setattr(session_module, "get_provider", get_provider)
    keep_on["up"] = True
    page = _Page()

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper = _keeper()
        await _until(lambda: not keeper.offline, limit=4.0, what="Gemini back after the error")
        assert keeper._active is good
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert made["n"] == 3


def test_a_gemini_that_came_back_and_drops_again_goes_offline_again(monkeypatch, rows, keep_on):
    """Two outages in one ceremony: the second drop finds the keeper on the Gemini it swapped in, goes
    offline again with a new way back, and comes back again -- the call never ends."""
    drop = asyncio.Event()
    second, third = _Gemini(drop=drop), _Gemini()
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()), second, third)
    keep_on["up"] = True
    page = _Page()
    from app import session as session_module

    async def go():
        call = asyncio.create_task(session_module.handle_connection(page, provider="gemini", profile="ceremony"))
        await asyncio.wait_for(page.ready.wait(), 5)
        keeper, session = _keeper(), session_module._active
        await _until(lambda: keeper._active is second, limit=4.0, what="the first way back")
        keep_on["up"] = False
        drop.set()
        await _until(lambda: keeper.offline, what="offline again")
        assert ceremony_offline.snapshot()["why"] == "drop" and ceremony.on()
        keep_on["up"] = True
        await _until(lambda: keeper._active is third, limit=4.0, what="the second way back")
        assert session_module._active is session and session.provider is keeper
        page.release.set()
        await asyncio.wait_for(call, 5)

    asyncio.run(go())
    assert asked == ["gemini", "gemini", "gemini"]
    actions = [(r["action"], r.get("why") or r.get("reason")) for r in rows
               if r["event"] == "ceremony_offline" and r["action"] in ("on", "off")]
    assert actions == [("on", "dial"), ("off", "network_back"), ("on", "drop"), ("off", "network_back")]
    assert not page.frames_of("error")


def test_the_real_probes_answer(monkeypatch):
    """busy_reason with the real modules (the other tests stand some of them in): nothing under way = None,
    and a walk, a card, a press in flight each hold the way back."""
    from app import event_order, event_tour

    assert ceremony_offline.busy_reason() is None
    monkeypatch.setitem(event_walk.STATE, "run", types.SimpleNamespace(state="walking"))
    assert ceremony_offline.busy_reason() == "walk"
    monkeypatch.setitem(event_walk.STATE, "run", None)
    monkeypatch.setitem(event_tour.STATE, "phase", "walk")
    monkeypatch.setitem(event_tour.STATE, "ended", None)
    monkeypatch.setitem(event_tour.STATE, "until", time.monotonic() + 60)
    assert ceremony_offline.busy_reason() == "card"
    monkeypatch.setitem(event_tour.STATE, "phase", None)
    monkeypatch.setitem(event_order.STATE, "pressing", object())
    assert ceremony_offline.busy_reason() == "press"
    assert not ceremony_offline._PROBE_FAILED, "no probe failed for want of a name"


# ---- switch off / not the ceremony's call: exactly as before -----------------------------------------

def _old_failed_dial(monkeypatch, rows, page, profile):
    from app import session as session_module
    from app.session import DIAL_FAILED_TEXT

    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "idle_timeout_s", 0)
    monkeypatch.setattr(settings, "canva_url", "")
    asked = _dials(monkeypatch, _Gemini(fail=_network_failure()))
    asyncio.run(asyncio.wait_for(session_module.handle_connection(page, provider="gemini", profile=profile), 5))
    assert asked == ["gemini"]
    assert page.frames_of() == [{"type": "error", "code": "provider_error", "category": "network",
                                 "message": DIAL_FAILED_TEXT["network"]}]
    assert page.closed
    assert not [r for r in rows if r["event"] == "ceremony_offline"]
    assert [r["reason"] for r in rows if r["event"] == "session_end"] == ["dial_failed"]


def test_switch_off_the_ceremony_call_fails_its_dial_as_it_always_did(monkeypatch, rows):
    assert settings.ceremony_offline_keep is False
    _old_failed_dial(monkeypatch, rows, _Page(hold_s=0.1), "ceremony")
    assert not ceremony.on()
    assert ceremony_offline.snapshot() is None


@pytest.mark.parametrize("ua, profile", [
    (FACE_UA, "event"),                      # the Emma Event app's face
    (FACE_UA, "condo"),                      # the sales app's face
    ("Mozilla/5.0 Chrome/150", "ceremony"),  # a desk tab asking for the profile
])
def test_switch_on_any_other_call_fails_its_dial_as_it_always_did(monkeypatch, rows, ua, profile):
    monkeypatch.setattr(settings, "ceremony_offline_keep", True)
    _old_failed_dial(monkeypatch, rows, _Page(ua=ua, hold_s=0.1), profile)


def test_the_choice_reads_nothing_with_the_switch_off(monkeypatch):
    from app.session import VoiceSession

    for profile in ("ceremony", "event", "condo"):
        assert VoiceSession(_Page(), profile=profile)._ceremony_keep is False
    monkeypatch.setattr(settings, "ceremony_offline_keep", True)
    assert VoiceSession(_Page(), profile="ceremony")._ceremony_keep is True
    assert VoiceSession(_Page(), profile="ceremony", provider_name="openai")._ceremony_keep is False
    assert VoiceSession(_Page(ua="Mozilla/5.0 Chrome/150"), profile="ceremony")._ceremony_keep is False


def test_with_offline_fallback_on_the_ceremony_call_is_still_the_keepers(monkeypatch):
    """OFFLINE_FALLBACK's listening backup (and its offline-first dial / its end of the call when the link
    is back) is never the ceremony's: the keeper is entered as it is."""
    from app.session import VoiceSession

    monkeypatch.setattr(settings, "offline_fallback", True)
    monkeypatch.setattr(settings, "ceremony_offline_keep", True)
    monkeypatch.setattr(net_health, "is_offline", lambda: True)
    session = VoiceSession(_Page(), profile="ceremony")
    assert session._offline_first is None
    marker = object()
    assert session._offline_dial(marker, "x", {}) is marker
    # the sales robot's call with both switches on: OFFLINE_FALLBACK's, as before
    assert VoiceSession(_Page(), profile="condo")._offline_first == "net_state"


# ---- the pieces -------------------------------------------------------------------------------------

def test_play_line_plays_on_the_ceremony_offline_voice_but_not_on_the_sales_backup(monkeypatch):
    """A scene's recording (card 1's spots, card 2's opener) on the keeper's offline voice: played. The
    sales backup's offline call keeps `no_player` (it is not the ceremony's)."""
    from app.providers.offline import OfflineProvider

    monkeypatch.setattr(robot_face_link, "is_robot_face", lambda session: True)
    from app import session as session_module
    from app.session import VoiceSession

    async def go(keeps: bool):
        offline = OfflineProvider("Despina", "x", listens=False)
        await offline.__aenter__()
        session = VoiceSession(ws=None)
        session.provider = offline
        if keeps:
            session.provider = ceremony_offline.Keeper(session, _Gemini(), lambda: _Gemini(), lambda: offline)
            session.provider._offline = session.provider._active = offline
        session_module._active = session
        drain = asyncio.create_task(_drain(session.provider))
        try:
            return await event_cues.play_line("scene_x", "Hello everyone.", b"\x01\x00" * 4800, lang="en")
        finally:
            drain.cancel()
            await asyncio.gather(drain, return_exceptions=True)
            await offline.__aexit__()

    async def _drain(provider):
        async for _event in provider.events():
            pass

    assert asyncio.run(go(False)).get("error") == "no_player"
    event_cues.reset()
    result = asyncio.run(go(True))
    assert result.get("ok") is True, result


def test_gemini_line_tail_hands_on_the_rest_of_a_line_still_being_pushed():
    """GeminiProvider.line_tail: after its stream ended, the line `_play_recorded` is still pushing
    reaches the keeper -- its own events only -- and ends with the line."""
    from app.providers.gemini import GeminiProvider

    async def go():
        provider = GeminiProvider("Despina", "x")
        queue = provider._event_queue
        await queue.put(None)                              # the receive task's end, already read past
        await queue.put(ProviderEvent(kind="usage", data={}))   # not a line's
        pcm = b"\x01\x00" * int(24000 * 0.6)
        report: dict = {}
        # a REAL recorded line, asked for but not started yet (the review's gap: its task has not run)
        line = asyncio.ensure_future(provider.play_recorded("Hello everyone.", pcm, lang="en", report=report))
        got = [e async for e in provider.line_tail(10.0)]
        ok = await line
        nothing = [e async for e in provider.line_tail(5.0)]
        return got, ok, report, pcm, nothing

    got, ok, report, pcm, nothing = asyncio.run(go())
    kinds = [e.kind for e in got]
    assert "usage" not in kinds and kinds[-1] == "turn_complete"
    assert b"".join(e.audio for e in got if e.kind == "audio") == pcm, "the whole line, not a fragment"
    assert "".join(e.text for e in got if e.kind == "assistant_transcript").split() == ["Hello", "everyone."]
    assert ok is True and report.get("closed") is True
    assert nothing == [], "no line under way: returns at once"


def test_the_ceremony_page_state_carries_offline_only_with_the_switch(monkeypatch):
    from app import event_control_server

    async def state():
        response = await event_control_server.ceremony_state()
        return json.loads(response.body)

    assert "offline" not in asyncio.run(state())
    monkeypatch.setattr(settings, "ceremony_offline_keep", True)
    assert asyncio.run(state())["offline"] == {"on": False}
    from tests.ceremony_app import ceremony_on

    call = ceremony_on()
    keeper = ceremony_offline.Keeper(call, _Gemini(), lambda: _Gemini(), lambda: None)
    ceremony_offline.STATE.update(keeper=keeper, on=True, since=time.monotonic() - 42, why="drop",
                                  category="network", back="waiting_net")
    doc = asyncio.run(state())["offline"]
    assert doc["on"] is True and doc["text_th"] == "เน็ตหลุด — โหมดกดเองยังใช้ได้"
    assert doc["back_th"] == ceremony_offline.BACK_TH["waiting_net"] and doc["since_s"] >= 42
    ceremony_offline.STATE["category"] = "quota"
    assert asyncio.run(state())["offline"]["text_th"] == ceremony_offline.TEXT_NOT_NET_TH


def test_the_switch_is_robot_env_only():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("_robot_server_for_test", root / "scripts" / "robot_server.py")
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    assert "CEREMONY_OFFLINE_KEEP" in rs.ROBOT_ENV_ONLY
    assert "CEREMONY_OFFLINE_KEEP" not in rs.compose_env("CEREMONY_OFFLINE_KEEP=true\nGEMINI_API_KEY=x\n", "")
    assert "CEREMONY_OFFLINE_KEEP=true" in rs.compose_env("", "CEREMONY_OFFLINE_KEEP=true\n")
