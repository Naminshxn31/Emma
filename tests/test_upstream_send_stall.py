"""A mic send stuck in the socket's drain (network review 26 Nov, fake sockets): a WAN outage with the Wi-Fi up leaves the
Gemini TCP silent and never reset, and websockets' send waited in drain() with no timeout -- the mic pump with it, so the
face's socket went unread (body/arm acks, nav status, mic_state) and the call never ended for the Keeper to take over.

UPSTREAM_SEND_STALL_S (app/providers/gemini.py `_send_input` / `_stalled_send`): a send that waits that long is the link
gone -- an `upstream_closed` row (stage mic_stall), the socket's transport aborted so the receive loop's own drop path
runs, and the mic pump goes on. 0 (the default, the PC's) = the send waits as before."""
from __future__ import annotations

import asyncio
import types

import pytest

from app.config import settings
from tests.test_bad_network import _provider
from tests.test_event_order import rows  # noqa: F401 -- fixture


class _Transport:
    def __init__(self):
        self.aborted = 0

    def abort(self):
        self.aborted += 1


class _Stuck:
    """A socket whose sends never finish (the drain that never drains)."""

    def __init__(self):
        self._ws = types.SimpleNamespace(transport=_Transport())
        self.sent = 0

    async def send_realtime_input(self, **kw):
        self.sent += 1
        await asyncio.Event().wait()


class _Fine(_Stuck):
    async def send_realtime_input(self, **kw):
        self.sent += 1


def test_a_stuck_send_drops_the_socket_and_the_pump_goes_on(monkeypatch, rows):  # noqa: F811
    monkeypatch.setattr(settings, "upstream_send_stall_s", 0.05)
    provider = _provider(monkeypatch)
    stuck = _Stuck()
    provider._session = stuck
    assert asyncio.run(provider._send_input(audio=b"x")) is False
    assert stuck._ws.transport.aborted == 1
    assert [r.get("stage") for r in rows if r["event"] == "upstream_closed"] == ["mic_stall"]


def test_a_send_that_goes_through_is_untouched(monkeypatch, rows):  # noqa: F811
    monkeypatch.setattr(settings, "upstream_send_stall_s", 0.05)
    provider = _provider(monkeypatch)
    fine = _Fine()
    provider._session = fine
    assert asyncio.run(provider._send_input(audio=b"x")) is True
    assert fine._ws.transport.aborted == 0 and not [r for r in rows if r["event"] == "upstream_closed"]


def test_off_by_default_the_send_waits_as_before(monkeypatch):
    assert settings.upstream_send_stall_s == 0                 # (the PC's .env pinned off by the default)
    provider = _provider(monkeypatch)
    stuck = _Stuck()
    provider._session = stuck

    async def go():
        task = asyncio.create_task(provider._send_input(audio=b"x"))
        await asyncio.sleep(0.15)
        waiting = not task.done()
        task.cancel()
        return waiting

    assert asyncio.run(go()) is True and stuck._ws.transport.aborted == 0


@pytest.mark.parametrize("ws", [None, types.SimpleNamespace(), types.SimpleNamespace(transport=None)])
def test_a_socket_without_a_transport_is_still_dropped_quietly(monkeypatch, rows, ws):  # noqa: F811
    monkeypatch.setattr(settings, "upstream_send_stall_s", 0.05)
    provider = _provider(monkeypatch)
    stuck = _Stuck()
    stuck._ws = ws
    provider._session = stuck
    assert asyncio.run(provider._send_input(audio=b"x")) is False
