"""A dropped call's rejoin through a network outage, and "not found" mid-call (robot logs 29-30 Nov 2026).

30 Nov 15:18:25, Emma Event on the robot (Wi-Fi behind a TP-Link RE305 extender): the Live socket dropped (1006) and
the ONE resume failed 150 ms later on "Network is unreachable". The call ended `upstream_error`, the page's redial two
seconds later failed the same way, and the call that opened eight seconds after the drop started from nothing --
greeting again, the conversation gone -- while the resumption handle was good for two hours. RECONNECT_RETRY_S keeps
trying the RESUME (handle kept) while the dial fails on the network.

29 Nov 00:09 and 17:20, the ceremony app's idle line (rotating on 3.8 every two minutes for an hour): the socket closed
"1008 Requested entity was not found" -- read as the MODEL withdrawn, the call moved to gemini-2.5, which gave no handle
before the next idle close, and the call ended (`no_handle`); 3.8 dialled fine six seconds later. Mid-call, only a
quota moves the call to the fallback at once.

Every socket here is a fake: nothing touches the network.
"""
from __future__ import annotations

import asyncio
import errno
import types

import pytest

from app.config import settings
from app.providers import gemini

FALLBACK = "gemini-2.5-flash-native-audio-preview-12-2025"


@pytest.fixture
def rows(monkeypatch):
    from app import turnlog

    out: list[dict] = []
    monkeypatch.setattr(turnlog, "record", lambda event, **f: out.append({"event": event, **f}))
    return out


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(gemini, "REJOIN_BACKOFF_S", (0.01, 0.02, 0.03))
    monkeypatch.setattr(settings, "reconnect_retry_s", 0.5)
    monkeypatch.setattr(gemini, "_session_profile", lambda: "event")


def _api_error(code: int, reason: str):
    from google.genai.errors import APIError

    return APIError(code, reason, None)


def _unreachable():
    return OSError(errno.ENETUNREACH, "Network is unreachable")


def _message(**content):
    base = dict(interrupted=False, input_transcription=None, output_transcription=None,
                model_turn=None, turn_complete=False)
    base.update(content)
    return types.SimpleNamespace(session_resumption_update=None, go_away=None, usage_metadata=None,
                                 tool_call_cancellation=None, tool_call=None,
                                 server_content=types.SimpleNamespace(**base))


class Live:
    def __init__(self, passes=()):
        self.passes = list(passes)

    async def send_realtime_input(self, **kw):
        pass

    async def send_client_content(self, **kw):
        pass

    async def receive(self):
        if not self.passes:
            await asyncio.Event().wait()
        for message in self.passes.pop(0):
            yield message


class Dead(Live):
    def __init__(self, error):
        super().__init__()
        self.error = error

    async def receive(self):
        raise self.error
        yield                                               # pragma: no cover - a generator


class _Cm:
    def __init__(self):
        self.exited = False

    async def __aexit__(self, *exc):
        self.exited = True


def _provider(monkeypatch, dial_results):
    """A provider whose dials answer from `dial_results` in order: an exception raised, or a Live opened. Each dial
    is recorded as (model, handle) -- the handle tells a resume from a fresh session."""
    from app import vad_gate
    from app.providers.gemini import GeminiProvider

    monkeypatch.setattr(vad_gate, "for_session", lambda **_: None)
    provider = GeminiProvider("Kore", "x")
    provider.model = "gemini-3.8-live"
    provider._cm = _Cm()
    provider._resume_handle = "handle"
    dials: list[tuple] = []
    results = list(dial_results)

    async def connect():
        dials.append((provider.model, provider._resume_handle))
        result = results.pop(0)
        if isinstance(result, BaseException):
            raise result
        provider._session = result
        provider._cm = _Cm()

    monkeypatch.setattr(provider, "_connect", connect)
    return provider, dials


def _run_until_turn(provider):
    async def run():
        kinds = []
        stream = provider._receive_events()
        async for event in stream:
            kinds.append(event.kind)
            if event.kind in ("turn_complete", "error"):
                break
        await stream.aclose()
        return kinds

    return asyncio.run(asyncio.wait_for(run(), 5))


def _rejoins(rows):
    return [r for r in rows if r["event"] == "reconnect"]


# ---- RECONNECT_RETRY_S ------------------------------------------------------

def test_the_1518_drop_resumes_the_same_session_once_the_link_is_back(monkeypatch, rows, fast):
    """The replay: two resumes fail on "Network is unreachable", the third opens -- the SAME session (the handle),
    no fresh session, no new greeting, the call goes on."""
    back = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [_unreachable(), _unreachable(), back])
    provider._session = Dead(_api_error(1006, "abnormal closure [internal]"))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and "turn_complete" in kinds, "the call goes on"
    assert provider._session is back
    assert dials == [("gemini-3.8-live", "handle")] * 3, "every try is the resume, the handle kept"
    assert [(r["road"], r["outcome"], r.get("tries")) for r in _rejoins(rows)] == [("drop", "resumed", 3)]
    assert not [r for r in rows if r["event"] in ("session_fresh", "model_fallback")]


def test_off_by_default_the_one_resume_and_one_fresh_try_end_the_call_as_before(monkeypatch, rows):
    """RECONNECT_RETRY_S=0 (conftest, the PC's .env): byte for byte the old road -- the resume, its refusal read
    as any other, the one fresh dial, the call ended."""
    monkeypatch.setattr(gemini, "_session_profile", lambda: "event")
    provider, dials = _provider(monkeypatch, [_unreachable(), _unreachable()])
    provider._session = Dead(_api_error(1006, "abnormal closure [internal]"))
    kinds = _run_until_turn(provider)
    assert kinds == ["error"]
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None)]
    assert [(r["outcome"], r.get("tries")) for r in _rejoins(rows)] == [("failed", None)]


def test_a_link_that_stays_down_ends_with_the_old_last_try(monkeypatch, rows, fast):
    """The window spent, the next try is the old one exactly: the resume, then one fresh dial -- and the call ends
    when that fails too (the page's redial and the offline voice take over as before)."""
    monkeypatch.setattr(settings, "reconnect_retry_s", 0.05)
    provider, dials = _provider(monkeypatch, [_unreachable()] * 40)
    provider._session = Dead(_api_error(1006, "abnormal closure [internal]"))
    kinds = _run_until_turn(provider)
    assert kinds == ["error"]
    assert dials[-2:] == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None)], "the last try: resume, fresh"
    assert all(handle == "handle" for _model, handle in dials[:-1]), "inside the window the handle is never dropped"
    row = _rejoins(rows)
    assert len(row) == 1 and row[0]["outcome"] == "failed" and row[0]["tries"] == len(dials) - 1


def test_a_resume_that_timed_out_still_gets_the_fresh_session_after_the_window(monkeypatch, rows, fast):
    """30 Nov 13:25: a resume that hit CONNECT_TIMEOUT_S, then a fresh session that opened at once. Retrying the
    resume must not lose that last fresh try."""
    monkeypatch.setattr(settings, "reconnect_retry_s", 0.01)
    timeout = gemini.ConnectTimeout("the Gemini Live dial took longer than CONNECT_TIMEOUT_S=15s")
    opened = Live(passes=[[_message(turn_complete=True)]])

    async def slow_timeout():
        await asyncio.sleep(0.02)                    # the try itself outlasts the window
        raise timeout

    provider, dials = _provider(monkeypatch, [])
    results = [None, None, opened]

    async def connect():
        dials.append((provider.model, provider._resume_handle))
        result = results.pop(0)
        if result is None:
            await slow_timeout()
        provider._session = result
        provider._cm = _Cm()

    monkeypatch.setattr(provider, "_connect", connect)
    provider._session = Dead(_api_error(1006, "abnormal closure [internal]"))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider._session is opened
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", "handle"), ("gemini-3.8-live", None)]
    assert [r["outcome"] for r in _rejoins(rows)] == ["fresh"]
    assert [r["road"] for r in rows if r["event"] == "session_fresh"] == ["reconnect"]


def test_googles_own_refusal_is_not_retried(monkeypatch, rows, fast):
    """30 Nov 14:49 / 14:54 (a send stuck 4 s, the socket aborted here): the resume was refused "already connected
    to an existing client" -- Google's answer, not the network's (it says "connect", hence by type, not words). The
    fresh session opens at once, as before."""
    opened = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [
        _api_error(1008, "BidiGenerateContent session is already connected to an existing client"), opened])
    provider._session = Dead(_api_error(1006, "abnormal closure [internal]"))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider._session is opened
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None)]
    assert [(r["outcome"], r.get("tries")) for r in _rejoins(rows)] == [("fresh", None)]


def test_a_fresh_dial_that_failed_on_the_link_is_tried_again_as_fresh(monkeypatch, rows, fast):
    """Refused for the session (not the network), then the fresh dial hit the outage: the next try is a fresh dial
    (no handle left) -- and is called fresh: the recap and the question asked again ride on it."""
    opened = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [
        _api_error(1008, "BidiGenerateContent session not found or expired"), _unreachable(), opened])
    provider._session = Dead(_api_error(1011, "Internal error encountered."))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider._session is opened
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None), ("gemini-3.8-live", None)]
    assert [(r["outcome"], r["tries"]) for r in _rejoins(rows)] == [("fresh", 2)]
    assert provider._fresh_pending is True
    assert [r["reason"] for r in rows if r["event"] == "session_fresh"] == ["rejoin retry"]


def test_a_fresh_session_is_one_row_however_it_was_reached(monkeypatch, rows, fast):
    """The retried fresh dial refused by Google, then the one more fresh dial opens: one `session_fresh` row."""
    opened = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [
        _api_error(1008, "BidiGenerateContent session not found or expired"), _unreachable(),
        _api_error(1011, "Internal error encountered."), opened])
    provider._session = Dead(_api_error(1011, "Internal error encountered."))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider._session is opened
    assert len(dials) == 4
    assert len([r for r in rows if r["event"] == "session_fresh"]) == 1


def test_never_the_ceremony_call(monkeypatch, rows, fast):
    """The ceremony's outage road is its Keeper (app/ceremony_offline.py): the offline voice at once. A rejoin
    retrying under it would only hold that back."""
    monkeypatch.setattr(gemini, "_session_profile", lambda: "ceremony")
    provider, dials = _provider(monkeypatch, [_unreachable(), _unreachable()])
    provider._session = Dead(_api_error(1006, "abnormal closure [internal]"))
    kinds = _run_until_turn(provider)
    assert kinds == ["error"]
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None)], "one try, as before"


def test_a_call_closing_during_the_wait_stops_trying(monkeypatch, rows, fast):
    monkeypatch.setattr(gemini, "REJOIN_BACKOFF_S", (0.05,))
    provider, dials = _provider(monkeypatch, [_unreachable()] * 40)
    provider._session = None

    async def run():
        task = asyncio.create_task(provider._reconnect())
        await asyncio.sleep(0.02)
        provider._closing = True
        return await task

    assert asyncio.run(run()) is False
    assert len(dials) == 1, "no dial after the call began to close"
    assert [r["outcome"] for r in _rejoins(rows)] == ["failed"]


# ---- "not found" mid-call is the session, not the model ----------------------

def test_requested_entity_not_found_mid_call_stays_on_the_model(monkeypatch, rows):
    """29 Nov 17:20, replayed: the close and the resume both say "Requested entity was not found". The fresh session
    opens on 3.8 -- the call is not moved to 2.5."""
    monkeypatch.setattr(settings, "gemini_model_fallback", FALLBACK)
    opened = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [_api_error(1008, "Requested entity was not found."), opened])
    provider._session = Dead(_api_error(1008, "Requested entity was not found."))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider._session is opened
    assert provider.model == "gemini-3.8-live"
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None)]
    assert not [r for r in rows if r["event"] == "model_fallback"]
    assert [r["outcome"] for r in _rejoins(rows)] == ["fresh"]


def test_a_model_really_gone_still_falls_back_on_the_fresh_dial(monkeypatch, rows):
    """The fresh dial on the same model refused the model's way: THAT is the model gone -- the fallback opens."""
    monkeypatch.setattr(settings, "gemini_model_fallback", FALLBACK)
    opened = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [
        _api_error(1008, "Requested entity was not found."),
        _api_error(1008, "models/gemini-3.8-live is not found for API version v1beta"), opened])
    provider._session = Dead(_api_error(1008, "Requested entity was not found."))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider._session is opened
    assert provider.model == FALLBACK
    assert dials == [("gemini-3.8-live", "handle"), ("gemini-3.8-live", None), (FALLBACK, None)]


def test_a_quota_close_mid_call_still_moves_to_the_fallback_at_once(monkeypatch, rows):
    """Review 27 Oct, kept: a socket closed for quota -- the same model resumed is the same model at its quota."""
    monkeypatch.setattr(settings, "gemini_model_fallback", FALLBACK)
    opened = Live(passes=[[_message(turn_complete=True)]])
    provider, dials = _provider(monkeypatch, [opened])
    provider._session = Dead(_api_error(1011, "You exceeded your current quota, please check your plan"))
    kinds = _run_until_turn(provider)
    assert "error" not in kinds and provider.model == FALLBACK
    assert dials == [(FALLBACK, None)]
    assert [r["road"] for r in rows if r["event"] == "model_fallback"] == ["drop"]
