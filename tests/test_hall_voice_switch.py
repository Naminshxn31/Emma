"""The staff switch for Emma's voice on the hall's big screen (owner 30 Nov 2026 ~15:40, after the first show: "เพิ่มปุ๋มสำหรับ
ให้เสียงออกจอใหญ่ได้ไหม เพราะรอบแรกที่โชว์ไปเสียงหุ่นเบา"; app/face_mirror.py set_hall_voice, POST /event/hall-voice).

What these hold down:
* untouched, the switch is CEREMONY_VOICE_ON_ROBOT as it was (robot only when that is on) -- a restart forgets the switch;
* switched on: the ceremony's and the Event app's calls are NOT robot-only (the `ready` a screen gets has no
  `voice_on_robot`, room_screens' echo rule follows), and every screen is told at once mid-call (`mirror_hall_voice`);
* the endpoint takes only a boolean, needs the staff cookie, and the page's state says which (`screen_link.hall_voice`);
* the page has the button in the big screen's row (and the iPad's panel mirrors it), and the hall's /mirror page acts
  on `mirror_hall_voice` with the gain `ready` sets (mirrorHerVoice).
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from app import face_mirror
from app.config import settings
from tests.test_voice_preview_page import _READY, _STATE_IS, _answer, _chromium_face, _in_a_call  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def mirror(monkeypatch):
    monkeypatch.setitem(face_mirror._hall_voice, "on", None)
    monkeypatch.setattr(settings, "ceremony_voice_on_robot", True)
    monkeypatch.setitem(face_mirror._state, "in_call", True)
    monkeypatch.setitem(face_mirror._state, "profile", "ceremony")
    q: asyncio.Queue = asyncio.Queue(maxsize=64)
    monkeypatch.setattr(face_mirror, "_clients", {q})
    yield q
    face_mirror._hall_voice["on"] = None


def _drain(q):
    out = []
    while not q.empty():
        out.append(json.loads(q.get_nowait()))
    return out


def test_untouched_it_is_the_setting(mirror, monkeypatch):
    assert face_mirror.hall_voice() is False and face_mirror.voice_on_robot() is True
    monkeypatch.setattr(settings, "ceremony_voice_on_robot", False)
    assert face_mirror.hall_voice() is True and face_mirror.voice_on_robot() is False


def test_switched_on_the_hall_plays_her_voice_and_every_screen_is_told(mirror):
    assert face_mirror.set_hall_voice(True) is True
    assert face_mirror.voice_on_robot() is False
    assert _drain(mirror) == [{"type": "mirror_hall_voice", "silent": False}]
    view = face_mirror.view({"type": "ready", "profile": "ceremony", "output_rate": 24000})
    assert "voice_on_robot" not in view
    assert face_mirror.set_hall_voice(False) is False
    assert face_mirror.voice_on_robot() is True
    assert _drain(mirror) == [{"type": "mirror_hall_voice", "silent": True}]
    assert face_mirror.view({"type": "ready", "profile": "event"})["voice_on_robot"] is True


def test_the_sales_call_is_never_robot_only(mirror, monkeypatch):
    monkeypatch.setitem(face_mirror._state, "profile", "condo")
    face_mirror.set_hall_voice(False)
    assert face_mirror.voice_on_robot() is False
    assert _drain(mirror) == [{"type": "mirror_hall_voice", "silent": False}]


def test_no_call_nothing_is_sent_the_next_ready_carries_it(mirror, monkeypatch):
    monkeypatch.setitem(face_mirror._state, "in_call", False)
    face_mirror.set_hall_voice(True)
    assert _drain(mirror) == []
    assert "voice_on_robot" not in face_mirror.view({"type": "ready", "profile": "ceremony"})


def test_the_endpoint_and_the_state(mirror, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as anon:
        assert anon.post("/event/hall-voice", json={"on": True}).status_code in (401, 403)
    assert face_mirror._hall_voice["on"] is None                     # the cookie-less press did nothing
    with TestClient(server.app) as client:
        client.get("/event-control?key=staff-secret")
        assert client.post("/event/hall-voice", json={"on": "yes"}).status_code == 400
        r = client.post("/event/hall-voice", json={"on": True}).json()
        assert r == {"ok": True, "hall_voice": True}
        doc = {}
        server._screen_block(doc, False)
        assert doc["screen_link"]["hall_voice"] is True
        assert client.post("/event/hall-voice", json={"on": False}).json()["hall_voice"] is False


def test_the_page_has_the_switch_and_the_hall_page_acts_on_it():
    page = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    row = page[page.index('id="screenRow"'):page.index("</div>", page.index('id="screenRow"'))]
    assert 'id="hallVoice"' in row
    assert 'data-src="hallVoice"' in page                            # the iPad's panel mirrors it
    assert "post('/event/hall-voice', { on: want }" in page
    hall = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert "if (t === 'mirror_hall_voice') { mirrorHerVoice(said.silent === true); return; }" in hall
    # (in the mirror's own socket handler, before the shared onMessage -- the harness rule for mirror code)
    at = hall.index("if (t === 'mirror_hall_voice')")
    assert hall.rfind("sock.onmessage", 0, at) > hall.rfind("function onMessage", 0, at)


# ---- the robot's own speaker with the switch ON (owner 30 Nov ~16:05 "ให้เสียงหุ่นปิดไปด้วยได้ไหม เพราะตอนนี้จะกดมือเอา") ----
# ON = her voice is the big screen's alone: ONE loud speaker. The robot face page is told {type: robot_voice, muted: true}
# while a hall screen that plays sound is ALIVE (its heartbeat, audio running) -- in her pause, the hall told in the same
# breath (mirror_hall_voice silent: false) -- and muted: false the moment none is (never silent everywhere).

_ALOUD = {"sound": True, "w": 1920, "h": 1080, "coarse": False}
_SILENT = {"sound": False, "w": 1920, "h": 1080, "coarse": False}


class _Hall:
    """A /ws/mirror page for face_mirror.serve: says alive when told to, keeps what it was sent, stays until `leave()`."""
    query_params: dict = {}

    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.got: list = []

    def beat(self, audio="running"):
        self.inbox.put_nowait({"type": "websocket.receive", "text": json.dumps({"type": "alive", "audio": audio})})

    def leave(self):
        self.inbox.put_nowait({"type": "websocket.disconnect"})

    def silent(self):
        """What this hall page was last told about her voice: the `ready`'s voice_on_robot or a mirror_hall_voice."""
        last = None
        for m in self.got:
            if m.get("type") == "ready":
                last = m.get("voice_on_robot") is True
            elif m.get("type") == "mirror_hall_voice":
                last = m.get("silent") is True
        return last

    async def receive(self):
        return await self.inbox.get()

    async def send_text(self, text):
        self.got.append(json.loads(text))

    async def send_bytes(self, data):
        pass

    async def close(self, code=1000):
        pass


@pytest.fixture
def robot(monkeypatch):
    face_mirror.reset()
    monkeypatch.setitem(face_mirror._hall_voice, "on", None)
    monkeypatch.setattr(settings, "ceremony_voice_on_robot", True)
    yield
    face_mirror.reset()
    face_mirror._hall_voice["on"] = None


def _call(profile, told, until=None):
    async def send(payload):
        told.append(payload)
    face_mirror.call_started()
    face_mirror.robot_voice_to(send, until)
    face_mirror.publish_json({"type": "ready", "profile": profile, "output_rate": 24000})
    return send


async def _screen(kind, beat=True, film=False, audio="running"):
    hall = _Hall()
    if beat:
        hall.beat(audio)
    task = asyncio.create_task(face_mirror.serve(hall, kind, film=film))
    await asyncio.sleep(0.05)
    return hall, task


async def _gone(hall, task):
    hall.leave()
    await task
    await asyncio.sleep(0)


def _muted(told):
    return [m["muted"] for m in told]


_SILENCE = {"type": "robot_voice", "muted": True}
_VOICE = {"type": "robot_voice", "muted": False}


def test_switched_on_exactly_one_speaker_is_loud_and_only_while_an_aloud_hall_is_alive(robot):
    told = []

    async def main():
        _call("ceremony", told)
        await asyncio.sleep(0)
        assert told == [], "a call starts loud: nothing to tell"
        face_mirror.set_hall_voice(True)
        await asyncio.sleep(0)
        assert told == [], "no big screen with sound up: the robot keeps speaking"
        hall, task = await _screen(_ALOUD)
        await asyncio.sleep(0.05)
        assert told == [_SILENCE] and face_mirror.robot_silent() is True
        assert hall.silent() is False, "the hall plays her: the robot is silent"
        await _gone(hall, task)                          # its page closed
        assert told == [_SILENCE, _VOICE], "no big screen left: the robot speaks at once"
        hall, task = await _screen(_ALOUD)               # back
        await asyncio.sleep(0.05)
        assert _muted(told) == [True, False, True] and hall.silent() is False
        face_mirror.set_hall_voice(False)                # the staff switch off
        await asyncio.sleep(0.05)
        assert told[-1] == _VOICE and hall.silent() is True
        face_mirror.set_hall_voice(True)
        await asyncio.sleep(0.05)
        assert told[-1] == _SILENCE and hall.silent() is False
        hall.beat()                                      # a heartbeat that changes nothing tells nothing
        await asyncio.sleep(0.05)
        assert len(told) == 5
        await _gone(hall, task)
        assert _muted(told) == [True, False, True, False, True, False], "told once per change"

    asyncio.run(main())


def test_the_switch_over_waits_for_her_pause_with_the_hall_silent_till_then(robot):
    """Review 30 Nov, round 2: a hall that came back mid-answer played what was sent after it joined while the robot
    still played what it held -- two sentences at once. Now the robot speaks to her pause, the hall silent meanwhile."""
    told = []
    speaking = {"until": 0.0}

    async def main():
        face_mirror.set_hall_voice(True)
        _call("event", told, until=lambda: speaking["until"])
        speaking["until"] = time.monotonic() + 0.8      # she is saying something
        hall, task = await _screen(_ALOUD)
        await asyncio.sleep(0.1)
        assert told == [] and face_mirror.robot_voice_muted() is True, "wanted, not yet: she is speaking"
        assert hall.silent() is True, "the hall stays silent while the robot speaks"
        await asyncio.sleep(1.4)                         # her pause: the watcher switches
        assert told == [_SILENCE] and hall.silent() is False
        speaking["until"] = time.monotonic() + 5        # speaking again (silent on the robot, the hall plays)
        await _gone(hall, task)                          # the hall goes mid-sentence: back to the robot AT ONCE
        assert told == [_SILENCE, _VOICE]

    asyncio.run(main())


def test_a_screen_whose_heartbeat_stops_gives_the_robot_its_voice_back(robot, monkeypatch):
    """Review 30 Nov: a laptop that loses its Wi-Fi closes no socket (uvicorn's keepalive: ~40 s)."""
    monkeypatch.setattr(face_mirror, "ALIVE_S", 0.3)
    told = []

    async def main():
        face_mirror.set_hall_voice(True)
        _call("event", told)
        hall, task = await _screen(_ALOUD)
        await asyncio.sleep(0.05)
        assert told == [_SILENCE]
        await asyncio.sleep(1.2)                         # no heartbeat: the watcher asks again
        assert told == [_SILENCE, _VOICE] and hall.silent() is True
        hall.beat()                                      # it comes back on the same socket
        await asyncio.sleep(0.05)
        assert told[-1] == _SILENCE and hall.silent() is False
        await _gone(hall, task)

    asyncio.run(main())


def test_a_silent_screen_unproven_audio_an_old_page_or_the_robots_own_frame_never_silence_the_robot(robot):
    told = []

    async def main():
        _call("event", told)
        face_mirror.set_hall_voice(True)
        up = [await _screen(_SILENT),
              await _screen(None),                               # a page that did not say what it is
              await _screen(_ALOUD, beat=False),                 # a page from before the heartbeat
              await _screen(_ALOUD, audio="suspended"),          # its audio still waits for a tap
              await _screen(_ALOUD, audio="none"),               # no audio made yet: not proven
              await _screen(_ALOUD, film=True)]                  # the robot's chest frame
        await asyncio.sleep(0.05)
        assert told == [] and face_mirror.robot_voice_muted() is False
        for h, t in up:
            await _gone(h, t)

    asyncio.run(main())


def test_untouched_the_switch_never_silences_the_robot_even_with_the_setting_off(robot, monkeypatch):
    """Review 30 Nov: CEREMONY_VOICE_ON_ROBOT=false used to mean "both play" -- only a staff press silences the robot."""
    monkeypatch.setattr(settings, "ceremony_voice_on_robot", False)
    told = []

    async def main():
        hall, task = await _screen(_ALOUD)
        _call("ceremony", told)
        hall.beat()
        await asyncio.sleep(0.05)
        assert face_mirror.hall_voice() is True and told == []
        assert hall.silent() is False, "both play, as before"
        await _gone(hall, task)

    asyncio.run(main())


def test_the_sales_call_and_the_switch_left_off_never_send_a_thing(robot):
    told = []

    async def main():
        hall, task = await _screen(_ALOUD)
        _call("condo", told)                             # the sales app: its hall voice is as it was
        face_mirror.set_hall_voice(True)
        hall.beat()
        await asyncio.sleep(0.05)
        assert told == []
        face_mirror.call_ended()
        face_mirror.set_hall_voice(False)                # robot only (the setting)
        _call("ceremony", told)
        hall.beat()
        await asyncio.sleep(0.05)
        assert told == []
        await _gone(hall, task)

    asyncio.run(main())


def test_a_call_that_starts_with_the_switch_on_and_a_screen_up_is_silenced_at_its_ready(robot):
    told = []

    async def main():
        face_mirror.set_hall_voice(True)
        hall, task = await _screen(_ALOUD)
        _call("ceremony", told)
        await asyncio.sleep(0.05)
        assert told == [_SILENCE]
        # the hall heard the ready (silent: the robot not yet silenced) and THEN the switch-over -- in that order
        kinds = [(m["type"], m.get("voice_on_robot", m.get("silent"))) for m in hall.got
                 if m.get("type") in ("ready", "mirror_hall_voice")]
        assert kinds[-2:] == [("ready", True), ("mirror_hall_voice", False)], kinds
        face_mirror.call_ended()                         # no call: loud (a dead socket or a new call: safe)
        await asyncio.sleep(0)
        assert told[-1] == _VOICE
        await _gone(hall, task)

    asyncio.run(main())


def test_only_the_call_s_own_end_forgets_its_sink(robot):
    """Review 30 Nov: the session's end awaits before `call_ended`; a new call's `ready` can land in between."""
    told_old, told_new = [], []

    async def main():
        face_mirror.set_hall_voice(True)
        hall, task = await _screen(_ALOUD)
        old = _call("ceremony", told_old)
        new = _call("ceremony", told_new)                # the next call's ready
        face_mirror.robot_voice_release(old)             # the old call's end: not the new call's sink
        assert face_mirror._robot_voice["send"] is new
        face_mirror.robot_voice_release(new)
        assert face_mirror._robot_voice["send"] is None
        await _gone(hall, task)

    asyncio.run(main())


def test_the_session_s_ready_sets_the_robot_face_as_the_one_told_and_its_end_releases_it(robot):
    import functools
    import types

    from app import session as session_mod

    class _WS:
        def __init__(self):
            self.said = []

        async def send_text(self, text):
            self.said.append(json.loads(text))

    async def main():
        face_mirror.set_hall_voice(True)
        hall, task = await _screen(_ALOUD)
        me = types.SimpleNamespace(ws=_WS(), _mirrored=lambda: True, _play_until=time.monotonic() + 0.6)
        me._send_json = functools.partial(session_mod.VoiceSession._send_json, me)
        await me._send_json({"type": "ready", "profile": "ceremony", "output_rate": 24000})
        await asyncio.sleep(0.1)
        assert [m["type"] for m in me.ws.said] == ["ready"], "her own clock: still speaking"
        await asyncio.sleep(1.2)
        assert [m["type"] for m in me.ws.said] == ["ready", "robot_voice"]
        assert me.ws.said[1]["muted"] is True
        await _gone(hall, task)
        await asyncio.sleep(0.01)
        assert me.ws.said[-1] == _VOICE

    asyncio.run(main())
    src = (ROOT / "app" / "session.py").read_text(encoding="utf-8")
    end = src[src.index("async def handle_connection("):]
    release = end.index("face_mirror.robot_voice_release(session._send_json)")
    assert release < end.index("await display.clear_subtitle()"), "released before the end's first await"


def test_the_staff_state_says_whether_the_robot_is_silent(robot, monkeypatch):
    from app import event_control_server as server

    told = []

    async def main():
        doc = {}
        server._screen_block(doc, False)
        assert doc["screen_link"]["robot_silent"] is False
        face_mirror.set_hall_voice(True)
        _call("ceremony", told)
        hall, task = await _screen(_ALOUD)
        await asyncio.sleep(0.05)
        doc = {}
        server._screen_block(doc, False)
        assert doc["screen_link"]["robot_silent"] is True
        await _gone(hall, task)
        doc = {}
        server._screen_block(doc, False)
        assert doc["screen_link"]["robot_silent"] is False

    asyncio.run(main())


def test_the_robot_face_page_acts_on_robot_voice_and_every_call_starts_loud():
    page = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    handler = page[page.index("function onMessage(msg) {"):]
    case = handler[handler.index("case 'robot_voice':"):]
    assert "robotVoice(evt.muted === true);" in case[:case.index("break;")]
    # not her answer: a tap's "Thinking..." fallback must not be fed by it
    assert "evt.type !== 'robot_voice' && evt.type !== 'speaker_volume') serverSeq++;" in " ".join(handler.split())
    start = page[page.index("function startCall() {"):]
    assert "robotVoice(false);" in start[:start.index("ws = new WebSocket(")]
    out = page[page.index("function playbackOutput(ctx) {"):]
    assert "if (!mirror && robotVoiceMuted) playbackBaseGain = 0.0001;" in out[:out.index("playbackGainNode.gain.value")]
    fn = page[page.index("function robotVoice(muted) {"):]
    assert fn.index("if (mirror) return;") < fn.index("robotVoiceMuted = !!muted;")
    # the hall page's only frame up: its heartbeat, sent through the real socket before `send` becomes a no-op
    mirror = page[page.index("function startMirror() {"):]
    mirror = mirror[:mirror.index("sock.onclose = function () {")]
    assert mirror.index("var aliveSend = sock.send.bind(sock);") < mirror.index("sock.send = function () {};")
    # (+ the music under the logo's state since 30 Nov ~22:30, app/hall_music.py -- tests/test_hall_music.py)
    assert "JSON.stringify({ type: 'alive', audio: audioCtx ? audioCtx.state : 'none', music: hm ? hm.state() : undefined })" in mirror
    staff = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
    assert "typeof scr.robot_silent === 'boolean' ? scr.robot_silent" in staff
    assert "'เสียง Emma ออกจอใหญ่ หุ่นเงียบ (จอหลุด = หุ่นพูดเอง)'" in staff
    assert "'เปิดเสียงจอใหญ่ไว้ แต่ไม่มีจอใหญ่ที่เปิดเสียง — หุ่นพูดเอง'" in staff
    assert "'เสียง Emma ออกจอใหญ่ด้วย'" not in staff


# ---- the same on the real robot face page in Chromium: the gain her voice goes through ----

# playbackOutput's node on the robot (app shell): the gain that feeds the -4 dB limiter that feeds the speakers
_GAINS = r"""
(() => {
  const connect = AudioNode.prototype.connect;
  const links = [];
  AudioNode.prototype.connect = function (dst) { links.push([this, dst]); return connect.apply(this, arguments); };
  window.__playGain = () => {
    for (let i = links.length - 1; i >= 0; i--) {
      const [src, dst] = links[i];
      if (src instanceof GainNode && dst instanceof DynamicsCompressorNode && dst.threshold.value === -4
          && links.some(([s, d]) => s === dst && d instanceof AudioDestinationNode)) return src.gain.value;
    }
    return null;
  };
})();
"""


def test_on_the_real_page_the_robot_goes_quiet_comes_back_and_a_new_call_starts_loud(_chromium_face):  # noqa: F811
    ctx, page = _in_a_call(_chromium_face, init=_GAINS)
    try:
        # told before her first sound (a call that starts with the switch on): the node is made silent
        page.evaluate("() => window.__emit({type: 'robot_voice', muted: true})")
        events, _ = _answer("Hello everyone, welcome to the opening of our project. ", 3.0)
        page.evaluate("(ev) => window.__play(ev)", events)
        page.wait_for_function("() => window.__playGain() !== null", timeout=5000)
        assert page.evaluate("() => window.__playGain()") < 0.001
        page.wait_for_function(_STATE_IS, arg="speaking", timeout=5000)   # her clock (mouth, words) runs on it
        page.evaluate("() => window.__emit({type: 'robot_voice', muted: false})")     # the big screen dropped
        page.wait_for_function("() => window.__playGain() > 1.7", timeout=3000)
        page.evaluate("() => window.__emit({type: 'robot_voice', muted: true})")      # back
        page.wait_for_function("() => window.__playGain() < 0.001", timeout=3000)
        # the call ends silenced; the next one is loud until its server says otherwise (aa: a page back mid-call)
        page.evaluate("() => window.EmmaCall.stopForFaceScan()")
        page.wait_for_timeout(600)
        assert page.evaluate("() => window.EmmaCall.answerSummons('standing_line')") is True
        page.wait_for_function("() => !!window.__callWS && window.__callWS.readyState === 1", timeout=5000)
        page.evaluate(_READY)
        page.wait_for_timeout(400)
        events, _ = _answer("Welcome back. ", 3.0)
        page.evaluate("(ev) => window.__play(ev)", events)
        page.wait_for_function("() => window.__playGain() !== null && window.__playGain() > 1.7", timeout=5000)
    finally:
        ctx.close()
