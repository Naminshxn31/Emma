"""MIC_SEND_QUEUE (walking chat's review 27 Nov; owner "เดินสำคัญสุด ถ้าค้างจบเลย"): the mic frame was sent INSIDE the face
socket's reader (`await provider.send_audio`), so with the internet down and the Wi-Fi up a stalled send held every
message behind it -- a body ack read after its 2.5 s, `_after_timeout` sent the body stop, the app latched 60 s and the
walk ended `app_stop`. On: frames go up from their own task through a bounded queue (full = the oldest dropped), and the
reader keeps reading. Off (the default, conftest): sent in the reader exactly as before."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app import turnlog
from app.config import settings
from app.session import VoiceSession

FRAME = b"\x10\x00" * 160


class _Page:
    """Sends its messages one by one (yielding between them, as a socket does), then hangs up."""

    def __init__(self, messages, gap=0.01):
        self.messages = list(messages)
        self.sent: list[str] = []
        self.gap = gap

    async def receive(self):
        await asyncio.sleep(self.gap)
        if self.messages:
            m = self.messages.pop(0)
            return {"type": "websocket.receive", "bytes": m} if isinstance(m, bytes) else \
                {"type": "websocket.receive", "text": json.dumps(m)}
        return {"type": "websocket.disconnect"}

    async def send_text(self, text):
        self.sent.append(text)


class _Provider:
    def __init__(self, *, stall=False, fail=False, slow=0.0):
        self.got: list[bytes] = []
        self.stall, self.fail, self.slow = stall, fail, slow

    async def send_audio(self, data):
        if self.fail:
            raise ValueError("not a closed socket")
        if self.stall:
            await asyncio.Event().wait()                 # the internet down, the Wi-Fi up: the drain never returns
        if self.slow:
            await asyncio.sleep(self.slow)               # (a slow uplink: the frames queue behind it)
        self.got.append(data)


@pytest.fixture
def rows(monkeypatch):
    out: list[dict] = []
    monkeypatch.setattr(turnlog, "record", lambda event, **kw: out.append({"event": event, **kw}))
    return out


def _session(page, provider):
    s = VoiceSession(page)
    s.provider = provider
    return s


def test_off_a_stalled_send_holds_the_reader_as_before():
    assert settings.mic_send_queue == 0
    s = _session(_Page([FRAME, {"type": "stop"}]), _Provider(stall=True))
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(asyncio.wait_for(s._browser_to_provider(), 0.5))


def test_on_a_stalled_send_never_holds_the_reader(monkeypatch, rows):
    monkeypatch.setattr(settings, "mic_send_queue", 10)
    monkeypatch.setattr(VoiceSession, "MIC_FLUSH_S", 0.05)
    s = _session(_Page([FRAME, FRAME, {"type": "stop"}]), _Provider(stall=True))
    asyncio.run(asyncio.wait_for(s._browser_to_provider(), 2.0))   # the message behind the frames is read at once
    assert s._end_reason == "stop" and getattr(s, "_mic_task", None) is None


def test_on_every_frame_goes_up_in_order_and_the_last_ones_are_flushed_at_the_end(monkeypatch, rows):
    monkeypatch.setattr(settings, "mic_send_queue", 10)
    frames = [bytes([i]) * 320 for i in range(6)]
    # (a page faster than the uplink: when it hangs up, frames are still queued -- they go up before the sender stops)
    provider = _Provider(slow=0.03)
    s = _session(_Page(frames, gap=0.0), provider)
    asyncio.run(asyncio.wait_for(s._browser_to_provider(), 3.0))
    assert provider.got == frames and s._end_reason == "browser_closed"
    assert not [r for r in rows if r["event"].startswith("mic_queue")]


def test_on_a_full_queue_drops_the_oldest_and_says_so(monkeypatch, rows):
    monkeypatch.setattr(settings, "mic_send_queue", 3)
    monkeypatch.setattr(VoiceSession, "MIC_FLUSH_S", 0.05)
    s = _session(_Page([FRAME] * 8 + [{"type": "stop"}]), _Provider(stall=True))
    asyncio.run(asyncio.wait_for(s._browser_to_provider(), 3.0))
    assert s._end_reason == "stop"
    assert [r for r in rows if r["event"] == "mic_queue_full"] == [{"event": "mic_queue_full", "size": 3}]
    dropped, = [r["frames"] for r in rows if r["event"] == "mic_queue_dropped"]
    assert dropped >= 3                                   # (8 frames, 1 held by the stalled send, 3 queued)


def test_on_a_send_that_raises_still_fails_the_pump(monkeypatch, rows):
    monkeypatch.setattr(settings, "mic_send_queue", 10)
    s = _session(_Page([FRAME, FRAME, FRAME, FRAME]), _Provider(fail=True))
    asyncio.run(asyncio.wait_for(s._browser_to_provider(), 3.0))
    assert s._end_reason == "mic_pump_failed"


def test_the_robot_runs_it_and_the_sales_room_does_not():
    root = Path(__file__).resolve().parents[1]
    env = (root / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8").splitlines()
    assert "MIC_SEND_QUEUE=100" in env
    # (the default is off; an empty value is off too -- review 27 Nov evening: `MIC_SEND_QUEUE=` stopped the server at import)
    assert 'mic_send_queue: int = int(os.getenv("MIC_SEND_QUEUE") or 0)' in (root / "app" / "config.py").read_text(encoding="utf-8")
