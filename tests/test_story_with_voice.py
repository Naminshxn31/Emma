"""present_story's picture goes up with her first word of the reply that tells it -- on the real receive loop and the
real tool runner (gemini._run_tool_calls). Owner 30 Nov 2026 (the Emma Event app): "บางทีขึ้นแต่ภาพแต่ไม่มีเสียง".
Robot log 30 Nov: 6 of 22 stories on the face never voiced -- 5 overtaken by a voice 0-3 s after the result (her
reply cut, the story silent 3-10 s), 1 a model silent 8 s. The gate's own rules: tests/test_picture_with_voice.py."""
from __future__ import annotations

import asyncio
import types

import pytest

from app.config import settings
from tests.test_reply_stall import LOUD, QUIET, _Feed, _audio, _content, _provider, _said, rows  # noqa: F401

VOICE = (int(0.2 * 32767)).to_bytes(2, "little", signed=True) * 480
STORY = {"ok": True, "screen": "story", "topic": "project_concept", "story": {"id": "project_concept", "taps": []},
         "say": [{"th": "โครงการของเรา", "en": "Our project"}], "instruction": "พูดตามบรรทัด say"}
UNIT = {"ok": True, "screen": "unit", "unit": {"room": "A-203"}}


class _Sock(_Feed):
    def __init__(self):
        super().__init__()
        self.responses = []

    async def send_tool_response(self, **kw):
        self.responses.append(kw)


@pytest.fixture
def calm(monkeypatch):
    # no stall watchdog in these: its re-ask is a server turn (it drops a held picture by design)
    monkeypatch.setattr(settings, "reply_stall_s", 30.0)
    monkeypatch.setattr(settings, "reply_stall_reconnect_s", 30.0)
    monkeypatch.setattr(settings, "gemini_model_fallback", "")


def _tools(monkeypatch, results):
    from app import tools

    async def dispatch_all(calls):
        return [(cid, name, dict(results[name])) for cid, name, _args in calls]

    monkeypatch.setattr(tools, "dispatch_all", dispatch_all)
    monkeypatch.setattr(tools, "model_view", lambda name, result: {k: v for k, v in result.items() if k != "story"})


def _call(name, cid):
    return types.SimpleNamespace(id=cid, name=name, args={})


def _run(provider, sock, calls, after):
    """The guest asks, the tools run (their events as the session gets them), then `after` -- (kind, payload)
    steps on the loop. Every event the session would get, in order."""
    got = []

    async def run():
        async def consume():
            async for ev in provider._receive_events():
                got.append(ev)

        loop = asyncio.create_task(consume())
        await provider.send_audio(LOUD)
        provider._input_event("อยากรู้ข้อมูลโครงการ")
        await provider.send_audio(QUIET)
        async for ev in provider._run_tool_calls(calls):
            got.append(ev)
        for kind, payload in after:
            if kind == "mic":
                await provider.send_audio(payload)
            else:
                await sock.inbox.put(payload)
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        loop.cancel()

    asyncio.run(run())
    return got


def _stories(got):
    return [e for e in got if e.kind == "tool_result" and isinstance(e.data, dict) and "story" in e.data]


def test_the_story_goes_up_with_her_first_word_not_with_the_result(monkeypatch, calm, rows):
    provider, _ = _provider(monkeypatch, [True, False])
    provider.use_tools = True
    sock = _Sock()
    provider._session = sock
    _tools(monkeypatch, {"present_story": STORY})
    got = _run(provider, sock, [_call("present_story", "c1")],
               [("in", _said("โครงการของเรา")), ("in", _audio(VOICE)), ("in", _content(turn_complete=True))])
    results = [e for e in got if e.kind == "tool_result"]
    # now: the call's result, nothing to draw -- its call id for the session's tool rows
    assert "story" not in results[0].data and "screen" not in results[0].data
    assert results[0].call_id == "c1" and results[0].data["topic"] == "project_concept"
    # with her first word: the same call's result, whole -- right ahead of it
    kinds = [e.kind for e in got]
    shown = _stories(got)
    assert len(shown) == 1 and shown[0].data["story"] == STORY["story"] and shown[0].call_id == "c1"
    assert kinds.index("tool_result", kinds.index("tool_result") + 1) == kinds.index("assistant_transcript") - 1
    assert sock.responses, "the model got the result as always"
    assert not [r for r in rows if r["event"] == "story_unvoiced"]


def test_a_voice_before_her_first_word_and_the_story_never_goes_up(monkeypatch, calm, rows):
    """30 Nov 17:26:29: somebody else's voice within a second of present_story's result; she answered it."""
    provider, _ = _provider(monkeypatch, [True, False, True, False])
    provider.use_tools = True
    sock = _Sock()
    provider._session = sock
    _tools(monkeypatch, {"present_story": STORY})
    got = _run(provider, sock, [_call("present_story", "c1")],
               [("mic", LOUD), ("mic", QUIET), ("in", _content(interrupted=True)),
                ("in", _said("คำตอบของคำใหม่ค่ะ")), ("in", _audio(VOICE)),
                ("in", _content(turn_complete=True))])
    assert _stories(got) == []
    assert any(e.kind == "assistant_transcript" for e in got), "her answer to the new words still plays"
    assert {"event": "story_unvoiced", "topic": "project_concept", "why": "voice"} in rows


def test_a_card_she_asks_for_after_the_story_is_the_answers_picture(monkeypatch, calm, rows):
    provider, _ = _provider(monkeypatch, [True, False])
    provider.use_tools = True
    sock = _Sock()
    provider._session = sock
    _tools(monkeypatch, {"present_story": STORY, "show_unit": UNIT})
    got = _run(provider, sock, [_call("present_story", "c1"), _call("show_unit", "c2")],
               [("in", _said("ห้อง A-203")), ("in", _audio(VOICE)), ("in", _content(turn_complete=True))])
    assert _stories(got) == []
    assert [e.data.get("screen") for e in got if e.kind == "tool_result"] == [None, "unit"]
    assert {"event": "story_unvoiced", "topic": "project_concept", "why": "replaced"} in rows


def test_a_line_that_dropped_under_the_result_still_shows_it_at_once(monkeypatch, calm, rows):
    """As before (audit 26 Oct, mode 3c): the model never gets this result -- the page does, now."""
    provider, _ = _provider(monkeypatch, [True, False])
    provider.use_tools = True
    sock = _Sock()
    provider._session = sock
    provider._dead_session = sock
    _tools(monkeypatch, {"present_story": STORY})
    got = []

    async def run():
        async for ev in provider._run_tool_calls([_call("present_story", "c1")]):
            got.append(ev)

    asyncio.run(run())
    assert len(_stories(got)) == 1


def test_the_same_story_twice_in_one_batch_is_told_once(monkeypatch, calm, rows):
    """Replay of the 4-7 Dec robot log: "Empire Group" -> two present_story calls for one story in one tool_call, and
    she began it a second time ("...16 successful developments.Our project is developed by Empire Group,"). The first
    runs; the echo is answered without running (no lines, no page) -- every id still gets its response. By the batch,
    not a clock: a re-ask on a fresh session after a dropped line is a new batch and is told (review 7 Dec)."""
    from app import tools

    provider, _ = _provider(monkeypatch, [True, False])
    provider.use_tools = True
    sock = _Sock()
    provider._session = sock
    ran = []

    async def dispatch_all(calls):
        ran.extend(cid for cid, _name, _args in calls)
        return [(cid, name, dict(STORY)) for cid, name, _args in calls]

    monkeypatch.setattr(tools, "dispatch_all", dispatch_all)
    monkeypatch.setattr(tools, "model_view", lambda name, result: {k: v for k, v in result.items() if k != "story"})
    batch = [types.SimpleNamespace(id="c1", name="present_story", args={"topic": "developer"}),
             types.SimpleNamespace(id="c2", name="present_story", args={"topic": "developer"}),
             types.SimpleNamespace(id="c3", name="present_story", args={"topic": "location"})]

    async def run(calls):
        return [ev async for ev in provider._run_tool_calls(calls)]

    asyncio.run(run(batch))
    assert ran == ["c1", "c3"], "the echo never runs; another story in the same batch does"
    answered = [r.id for sent in sock.responses for r in sent["function_responses"]]
    assert sorted(answered) == ["c1", "c2", "c3"], "Gemini waits for every id"
    echo = next(r for sent in sock.responses for r in sent["function_responses"] if r.id == "c2")
    assert echo.response.get("repeat") is True and "say" not in echo.response
    ran.clear()
    asyncio.run(run([types.SimpleNamespace(id="c4", name="present_story", args={"topic": "developer"})]))
    assert ran == ["c4"], "the same story in the next batch (a yes, a re-ask) is told"
