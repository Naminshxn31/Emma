"""The SILENT hall keeps the robot's time (owner 29 Nov ~00:45: "บางที่เหมือนเสียงกับโมชั่นไม่ตรงกัน บทพูดไปแล้วแต่
โมชั่นยังไม่มาเลย"). With her voice on the robot only (CEREMONY_VOICE_ON_ROBOT) the hall's words and slide ran on the
silent copy of her voice the hall page plays -- started where it landed over the laptop's Wi-Fi, and a line pressed
right after another queued behind the late one. Now a line's `mirror_voice` carries the robot server's monotonic stamp
(`mono_ms`) and how far the robot is into the line (`pos_ms`); a silent hall drops the line before's queued voice and
does not queue what the robot has already said (voice-preview.html mirrorVoiceAt), and every screen reports the
numbers (POST /mirror-voice-lag -> turnlog `hall_voice_lag`).

The page's side runs in a real Chromium against the real mirror listener (tests/test_hall_voice_page.py's harness)."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import config, face_mirror, mirror_server, turnlog
from tests.test_hall_voice_page import RATE, _open, _pcm, _state, browser, hall  # noqa: F401 -- fixtures, used by name


def _pushes(pcm: bytes, n: int = 4) -> list[bytes]:
    step = int(RATE * 0.1) * 2
    return [pcm[i * step:(i + 1) * step] for i in range(n)]


# ---- the server: the stamps -------------------------------------------------------------------------------------

def _drain(q) -> list:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def test_the_lines_voice_header_carries_the_servers_clock_and_where_the_robot_is():
    face_mirror.reset()
    face_mirror.call_started()
    q = face_mirror.asyncio.Queue()
    face_mirror._clients.add(q)
    try:
        pcm = _pcm(3.0)
        face_mirror.ahead("s02_l03", pcm)
        before = int(time.monotonic() * 1000)
        for chunk in _pushes(pcm, 1):
            face_mirror.publish_audio(chunk)
        after = int(time.monotonic() * 1000)
        head = next(json.loads(x) for x in _drain(q) if isinstance(x, str) and "mirror_voice" in x)
        assert before <= head["mono_ms"] <= after
        assert head["pos_ms"] == 0 and head["from"] == 0          # her first word: the robot is at its start
        # a screen joining mid-line is sent the rest from where the robot is: pos_ms says how far that is
        face_mirror._state["ahead"]["at"] -= 2.0
        items = face_mirror._voice_items(face_mirror._state["ahead"], 4800)
        late = json.loads(items[0])
        assert late["from"] == 4800 and 1990 <= late["pos_ms"] <= 2200
    finally:
        face_mirror._clients.discard(q)
        face_mirror.reset()


def test_the_hello_carries_the_first_stamp_of_the_socket():
    face_mirror.reset()
    msgs, _voice = face_mirror._join(time.monotonic(), None)
    hello = json.loads(msgs[0])
    assert hello["type"] == "mirror_hello" and isinstance(hello["mono_ms"], int)
    assert abs(hello["mono_ms"] - time.monotonic() * 1000) < 2000


# ---- the server: the report -------------------------------------------------------------------------------------

@pytest.fixture()
def rows(monkeypatch):
    got: list = []
    monkeypatch.setattr(turnlog, "record", lambda event, **kw: got.append((event, kw)))
    return got


def test_a_report_is_numbers_and_the_line_only(rows):
    assert face_mirror.voice_lag({"id": "s05_l06", "behind_ms": 1840, "queued_ms": 3100, "skip_ms": 1840,
                                  "silent": True, "text": "words never go"})
    assert rows == [("hall_voice_lag", {"line": "s05_l06", "behind_ms": 1840, "queued_ms": 3100, "skip_ms": 1840,
                                        "silent": True})]


@pytest.mark.parametrize("doc", [
    None, [], {"behind_ms": 1, "queued_ms": 0, "skip_ms": 0},                       # no line
    {"id": "a b", "behind_ms": 1, "queued_ms": 0, "skip_ms": 0},                    # not an id
    {"id": "x" * 65, "behind_ms": 1, "queued_ms": 0, "skip_ms": 0},
    {"id": "l1", "behind_ms": -1, "queued_ms": 0, "skip_ms": 0},                    # out of range
    {"id": "l1", "behind_ms": 1, "queued_ms": 60001, "skip_ms": 0},
    {"id": "l1", "behind_ms": True, "queued_ms": 0, "skip_ms": 0},                  # a bool is not a number
    {"id": "l1", "behind_ms": float("nan"), "queued_ms": 0, "skip_ms": 0},
    {"id": "l1", "behind_ms": "12", "queued_ms": 0, "skip_ms": 0},
    {"id": "l1", "queued_ms": 0, "skip_ms": 0},                                     # one missing
])
def test_anything_else_is_dropped(rows, doc):
    assert face_mirror.voice_lag(doc) is False
    assert rows == []


def test_the_route_takes_the_screens_report_behind_its_cookie(rows, monkeypatch):
    monkeypatch.setattr(config.settings, "mirror_token", "t0k", raising=False)
    client = TestClient(mirror_server.app)
    body = {"id": "l1", "behind_ms": 250, "queued_ms": 0, "skip_ms": 250, "silent": True}
    assert client.post("/mirror-voice-lag", json=body).status_code == 403          # no cookie: not a screen of ours
    assert rows == []
    client.get("/mirror?token=t0k")                                                # the screen's entrance: its cookie
    assert client.post("/mirror-voice-lag", json=body).status_code == 204
    assert client.post("/mirror-voice-lag", content=b"x" * 2000).status_code == 413
    assert client.post("/mirror-voice-lag", content=b"not json").status_code == 204
    assert rows == [("hall_voice_lag", {"line": "l1", "behind_ms": 250, "queued_ms": 0, "skip_ms": 250,
                                        "silent": True})]


# ---- the page, in Chromium ----------------------------------------------------------------------------------------

CHROMIUM = pytest.mark.timeout(90)


def _ceremony(on_loop, monkeypatch, *, voice_on_robot: bool):
    # (the server says it, CEREMONY_VOICE_ON_ROBOT -- face_mirror rebuilds `ready` field by field)
    monkeypatch.setattr(config.settings, "ceremony_voice_on_robot", voice_on_robot, raising=False)
    on_loop(face_mirror.call_started)
    on_loop(face_mirror.publish_json, {"type": "ready", "output_rate": RATE, "profile": "ceremony"})


def _line(on_loop, line_id: str, pcm: bytes, *, late_s: float = 0.0, text: str = "", sub: bool = True):
    """Line `line_id` as event_cues sends it -- its subtitle first, then its voice whole at the robot's first word --
    with its `mirror_voice` header stamped `late_s` older than now (the radio held it that long)."""
    words = text or " ".join("word%d" % i for i in range(60))
    if sub:
        on_loop(face_mirror.subtitle, {"id": line_id, "text": words, "seconds": len(pcm) / 2 / RATE})

    def voice():
        face_mirror.ahead(line_id, pcm)
        a = face_mirror._state["ahead"]
        a.update(state="live", at=time.monotonic(), off=0)
        items = face_mirror._voice_items(a, 0)
        head = json.loads(items[0])
        head["mono_ms"] -= int(late_s * 1000)
        face_mirror._put(face_mirror._VoiceText(json.dumps(head)))
        for item in items[1:]:
            face_mirror._put(item)
        a["off"] = a["n"]
        a["state"] = "said"
    on_loop(voice)


def _reports(page):
    page.evaluate("""() => { window.__lag = []; const f = window.fetch;
        window.fetch = function (u, o) { if (String(u).indexOf('/mirror-voice-lag') >= 0) window.__lag.push(JSON.parse(o.body));
                                         return f.apply(this, arguments); }; }""")


@CHROMIUM
def test_a_silent_hall_does_not_queue_what_the_robot_has_already_said(browser, hall, monkeypatch):
    port, on_loop = hall
    page, errors = _open(browser, port, "&show=1&sound=1")
    _reports(page)
    _ceremony(on_loop, monkeypatch, voice_on_robot=True)
    page.wait_for_function("() => document.documentElement.classList.contains('mirror-show')", timeout=10000)
    _line(on_loop, "s05_l06", _pcm(12.0), late_s=3.0)
    page.wait_for_function("() => (window.__lag || []).length === 1", timeout=10000)
    lag = page.evaluate("() => window.__lag[0]")
    assert lag["id"] == "s05_l06" and lag["silent"] is True
    assert 2900 <= lag["behind_ms"] <= 3600 and abs(lag["skip_ms"] - lag["behind_ms"]) <= 60
    # 12 s of her voice, 3 s of it said by the robot before it landed: ~9 s queued here, not 12
    page.wait_for_timeout(600)
    queued = _state(page)["queued"]
    assert 7.5 <= queued <= 9.2, queued
    # ...and its words are where the robot is: a quarter of the line in, not its first piece
    words = page.evaluate("() => document.querySelector('.mirror-sub-text').textContent")
    assert words and not words.startswith("word0 "), words
    assert [e for e in errors if "WebGL" not in e] == []
    page.close()


@CHROMIUM
def test_a_silent_hall_drops_the_line_befores_late_voice_for_the_next_line(browser, hall, monkeypatch):
    port, on_loop = hall
    page, errors = _open(browser, port, "&show=1&sound=1")
    _reports(page)
    _ceremony(on_loop, monkeypatch, voice_on_robot=True)
    page.wait_for_function("() => document.documentElement.classList.contains('mirror-show')", timeout=10000)
    _line(on_loop, "s04_l09", _pcm(20.0))
    page.wait_for_function("() => window.EmmaMirror.state().queued > 15", timeout=10000)
    # the robot is done with it (the hall is ~19 s behind on its silent copy): the next line, pressed right after
    _line(on_loop, "s04_l11", _pcm(4.0), text="the next line has its own words here")
    page.wait_for_function("() => (window.__lag || []).length === 2", timeout=10000)
    second = page.evaluate("() => window.__lag[1]")
    assert second["id"] == "s04_l11" and second["queued_ms"] > 15000
    page.wait_for_timeout(500)
    assert _state(page)["queued"] < 4.5                     # only the new line's own voice is queued here
    # its words are up now -- not waiting ~19 s for the line before's silent voice to play out here
    page.wait_for_function("() => (document.querySelector('.mirror-sub-text') || {}).textContent"
                           " === 'the next line has its own words here'", timeout=3000)
    assert [e for e in errors if "WebGL" not in e] == []
    page.close()


@CHROMIUM
def test_a_hall_that_plays_her_voice_aloud_keeps_its_own_clock_and_only_reports(browser, hall, monkeypatch):
    port, on_loop = hall
    page, errors = _open(browser, port, "&show=1&sound=1")
    _reports(page)
    _ceremony(on_loop, monkeypatch, voice_on_robot=False)                # the hall hears THIS screen: nothing is skipped
    page.wait_for_function("() => document.documentElement.classList.contains('mirror-show')", timeout=10000)
    _line(on_loop, "s04_l09", _pcm(10.0), late_s=3.0)
    page.wait_for_function("() => (window.__lag || []).length === 1", timeout=10000)
    lag = page.evaluate("() => window.__lag[0]")
    assert lag["silent"] is False and lag["skip_ms"] == 0 and lag["behind_ms"] >= 2900
    page.wait_for_timeout(500)
    assert _state(page)["queued"] > 9.0                     # all of it, on its own clock
    _line(on_loop, "s04_l11", _pcm(4.0))
    page.wait_for_function("() => (window.__lag || []).length === 2", timeout=10000)
    page.wait_for_timeout(500)
    assert _state(page)["queued"] > 12.0                    # queued behind the line before, as it always was
    assert [e for e in errors if "WebGL" not in e] == []
    page.close()


@CHROMIUM
def test_a_line_with_no_thai_of_its_own_takes_the_dropped_lines_words_down_with_its_voice(browser, hall, monkeypatch):
    # (review 29 Nov: a play_line with no sub_th -- card 2's opening -- left the line before's words up over its voice)
    port, on_loop = hall
    page, errors = _open(browser, port, "&show=1&sound=1")
    _reports(page)
    _ceremony(on_loop, monkeypatch, voice_on_robot=True)
    page.wait_for_function("() => document.documentElement.classList.contains('mirror-show')", timeout=10000)
    _line(on_loop, "s04_l09", _pcm(20.0), text="the line before says these words")
    page.wait_for_function("() => (document.querySelector('.mirror-sub-text') || {}).textContent"
                           " === 'the line before says these words'", timeout=5000)
    page.wait_for_function("() => window.EmmaMirror.state().queued > 15", timeout=10000)
    _line(on_loop, "card2_open", _pcm(4.0), sub=False)
    page.wait_for_function("() => (window.__lag || []).length === 2", timeout=10000)
    page.wait_for_function("() => !document.querySelector('.mirror-sub.on')", timeout=2000)
    assert [e for e in errors if "WebGL" not in e] == []
    page.close()
