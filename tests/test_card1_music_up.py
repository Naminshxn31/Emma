"""The catwalk music comes back up when her line is over, not when the hand comes down (owner 30 Nov ~08:03 after card 1 on
the robot: "ตรงจังหวะหุ่นพูดเสร็จเพลงหายไป คือให้เปิดเพลงตอนพูดจบเลย"; app/event_tour.py `_music_up_after_voice`).

That run's line ended 08:01:38; the straight leg waved on to WAVE_DOWN_LEFT_M before Khun Miki and the unduck waited for
the hand: 08:01:53 -- 15 s of a quiet hall. What these hold down:
* her voice heard and then over MUSIC_UP_TAIL_S = one `unduck`, while the walk goes;
* a voice never heard (no audio reached the robot) = nothing (the wave's own unduck after the hand, as before), and
  nothing once the walk is over;
* `_wave_on_the_way` starts it after the line, only when the line was said and she still walks, and cancels it at its end.
"""
from __future__ import annotations

import asyncio
import inspect
import time
import types

import pytest

from app import event_tour


@pytest.fixture
def hall(monkeypatch):
    sent: list[tuple[float, str]] = []
    monkeypatch.setattr(event_tour, "music", lambda op, **kw: sent.append((time.monotonic(), op)) or True)
    monkeypatch.setattr(event_tour, "MUSIC_UP_POLL_S", 0.02)
    from app import session as session_module

    fake = types.SimpleNamespace(_play_until=0.0)
    monkeypatch.setattr(session_module, "_active", fake)
    return sent, fake


def test_the_music_comes_up_once_her_voice_is_over(hall):
    sent, fake = hall

    async def go():
        fake._play_until = time.monotonic() + 0.3            # her line, playing for 0.3 s
        task = asyncio.create_task(event_tour._music_up_after_voice(lambda: True))
        out = await asyncio.wait_for(task, 3.0)
        return out, fake._play_until

    out, ended = asyncio.run(go())
    assert out is True
    assert [op for _t, op in sent] == ["unduck"]
    at = sent[0][0]
    assert at >= ended + event_tour.MUSIC_UP_TAIL_S - 0.01          # not before she is quiet for the tail
    assert at <= ended + event_tour.MUSIC_UP_TAIL_S + 0.3          # and right after it -- not seconds later


def test_a_voice_never_heard_sends_nothing(hall, monkeypatch):
    sent, fake = hall
    monkeypatch.setattr(event_tour, "MUSIC_UP_WAIT_S", 0.4)
    fake._play_until = 0.0                                   # nothing ever queued
    assert asyncio.run(event_tour._music_up_after_voice(lambda: True)) is False
    assert sent == []


def test_nothing_once_the_walk_is_over(hall):
    sent, fake = hall
    walking = {"on": True}

    async def go():
        fake._play_until = time.monotonic() + 0.3
        task = asyncio.create_task(event_tour._music_up_after_voice(lambda: walking["on"]))
        await asyncio.sleep(0.1)
        walking["on"] = False                                # arrived / stopped before her line was over
        return await asyncio.wait_for(task, 3.0)

    assert asyncio.run(go()) is False
    assert sent == []


def test_the_wave_starts_it_after_the_line_and_cancels_it_at_its_end():
    src = inspect.getsource(event_tour._wave_on_the_way)
    line = src.index("event_cues.play_line(")
    start = src.index("_music_up_after_voice(")
    hand = src.index("_wave_down_at(run)")
    assert line < start < hand, "the music's task starts after the line, before the wait for the hand"
    assert "if said and still() and run.state == \"walking\"" in src[line:start]
    fin = src.index("finally:")
    assert "music_up.cancel()" in src[fin:]
