"""VOICE_PACE (app/voice_pace.py): her voice slower or faster at the same pitch -- the boss's
list 29 Nov, item 3 ("สามารถปรับความเร็วการพูดของ Emma").

What these pin down:
* 1.0 (the default, every machine as it was) is her bytes untouched: the same object back,
  the live stream's events byte for byte what Gemini sent;
* a pace stretches TIME only: the length is round(n / pace) samples, the pitch is the one she
  spoke at (a resampled slow-down would read 10% lower), the level is hers, syllables land
  uniformly later (the clocks that follow her voice -- captions, story beats -- scale with it);
* the live stream's output never depends on how Gemini cut it, its tail comes out before the
  turn's end, an interruption leaves nothing of the cut turn in front of the next answer;
* a recorded cue is stretched once, where the press reads it -- a line already paced is not
  paced again by the provider's push.
"""
from __future__ import annotations

import asyncio
import random
from types import SimpleNamespace as N

import numpy as np
import pytest

from app import event_cues, voice_pace
from app.config import settings
from app.providers.gemini import GeminiProvider

RATE = 24000


def _voice(seconds=2.0, f0=200.0, seed=0):
    """Speech-like: a harmonic voice at f0 in syllables (on 180 ms, off 70 ms), PCM16 bytes."""
    t = np.arange(int(RATE * seconds)) / RATE
    tone = sum(np.sin(2 * np.pi * f0 * h * t + h) / h for h in (1, 2, 3, 4))
    syll = (np.mod(t, 0.25) < 0.18).astype(float)
    env = np.convolve(syll, np.hanning(241) / np.hanning(241).sum(), "same")
    rng = np.random.default_rng(seed)
    x = 6000 * tone * env + rng.normal(0, 30, len(t))
    return np.clip(np.rint(x), -32768, 32767).astype("<i2").tobytes()


def _arr(pcm):
    return np.frombuffer(pcm, "<i2").astype(np.float64)


def _f0(x):
    """Median pitch of the voiced 40 ms frames (autocorrelation)."""
    out = []
    for i in range(0, len(x) - 960, 480):
        f = x[i:i + 960] - x[i:i + 960].mean()
        if np.sqrt(np.mean(f * f)) < 1000:
            continue
        ac = np.correlate(f, f, "full")[959:]
        k = 60 + int(np.argmax(ac[60:200]))
        out.append(RATE / k)
    return float(np.median(out))


def _onsets(x):
    """Where each syllable starts, in seconds (the envelope crossing half its peak upward)."""
    env = np.convolve(np.abs(x), np.ones(120) / 120, "same")
    on = env > 0.5 * env.max()
    return np.flatnonzero(on[1:] & ~on[:-1]) / RATE


# ---- the setting ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw, want", [("1.0", 1.0), ("", 1.0), ("abc", 1.0), ("nan", 1.0), ("inf", 1.0),
                                       ("0", 1.0), ("-0.9", 1.0), ("0.9", 0.9), (" 0.95 ", 0.95),
                                       ("0.5", 0.8), ("3", 1.2), ("0.998", 1.0), ("1.003", 1.0), (None, 1.0)])
def test_the_pace_reads_safely(raw, want, monkeypatch):
    monkeypatch.setattr(settings, "voice_pace", raw)
    assert voice_pace.pace() == want


def test_every_test_runs_at_her_own_pace():
    """conftest pins it: a .env with VOICE_PACE must not change what any test hears."""
    assert voice_pace.pace() == 1.0


def test_at_one_nothing_is_computed():
    pcm = _voice(0.5)
    assert voice_pace.stretch(pcm) is pcm
    assert voice_pace.stretch(pcm, 1.0) is pcm
    assert voice_pace.stretch(b"", 0.9) == b""


# ---- what a pace does to her voice -----------------------------------------------------------

@pytest.mark.parametrize("at", [0.8, 0.9, 0.95, 1.1, 1.2])
def test_only_time_changes(at):
    pcm = _voice(2.0)
    out = voice_pace.stretch(pcm, at)
    x, y = _arr(pcm), _arr(out)
    assert len(y) == round(len(x) / at)
    assert abs(_f0(y) - _f0(x)) < 0.02 * _f0(x), "the pitch is hers"
    level = 20 * np.log10(np.sqrt(np.mean(y * y)) / np.sqrt(np.mean(x * x)))
    assert abs(level) < 1.0, "the level is hers (%.2f dB)" % level


def test_the_pitch_check_would_see_a_plain_slow_down():
    """The measure above is not blind: playing the same bytes 10% slower (resampled) drops the pitch."""
    x = _arr(_voice(2.0))
    slowed = np.interp(np.arange(0, len(x) - 1, 0.9), np.arange(len(x)), x)
    assert _f0(slowed) < 0.93 * _f0(x)


def test_her_syllables_land_uniformly_later():
    """Every syllable at t comes out at t / pace: no drift through a long answer."""
    pcm = _voice(6.0)
    want = _onsets(_arr(pcm)) / 0.9
    got = _onsets(_arr(voice_pace.stretch(pcm, 0.9)))
    assert len(got) == len(want)
    assert np.max(np.abs(got - want)) < 0.012


@pytest.mark.parametrize("f0", [200.0, 237.0])
@pytest.mark.parametrize("at", [0.9, 1.1])
def test_a_steady_tone_stays_one_clean_tone(f0, at):
    """No seams: the pieces join on her waveform under their windows (an untapered join clicks at
    every piece -- broadband energy around the tone)."""
    t = np.arange(48000) / RATE
    pcm = (8000 * np.sin(2 * np.pi * f0 * t)).astype("<i2").tobytes()
    y = _arr(voice_pace.stretch(pcm, at))[4800:-4800]
    power = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
    freq = np.fft.rfftfreq(len(y), 1 / RATE)
    assert power[np.abs(freq - f0) < 8].sum() / power.sum() > 0.9999


@pytest.mark.parametrize("at", [0.9, 1.1])
def test_no_seam_clicks_while_her_pitch_moves(at):
    """Speech glides: no two pieces match exactly, so every join must fade under its window. An
    untapered join clicks -- broadband energy where a 200-260 Hz voice has none (measured: ~20x)."""
    t = np.arange(48000) / RATE
    phase = 2 * np.pi * np.cumsum(200 + 30 * t) / RATE
    pcm = (8000 * (np.sin(phase) + 0.5 * np.sin(2 * phase))).astype("<i2").tobytes()

    def high(b):
        y = _arr(b)[2400:-2400]
        power = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
        return power[np.fft.rfftfreq(len(y), 1 / RATE) > 3000].sum() / power.sum()

    assert high(voice_pace.stretch(pcm, at)) < 3 * high(pcm)


def test_silence_stays_silence():
    out = voice_pace.stretch(b"\x00\x00" * 24000, 0.9)
    assert out == b"\x00\x00" * round(24000 / 0.9)


def test_a_pause_is_not_searched():
    """Over silence every place matches equally: a piece there is taken at its own place at this
    pace, never wherever a search over nothing happens to land."""
    s = voice_pace.Stream(0.9)
    s.feed(_voice(0.5) + b"\x00\x00" * 12000)
    assert s._prev == round((s._k - 1) * voice_pace.HOP * 0.9)


def test_the_stream_does_not_care_how_she_was_cut():
    pcm = _voice(3.0)
    whole = voice_pace.stretch(pcm, 0.9)
    rng = random.Random(3)
    s, out, i = voice_pace.Stream(0.9), [], 0
    while i < len(pcm):
        n = rng.choice([1, 3, 40, 961, 1920, 4800])         # odd bytes too: a sample split across pieces
        out.append(s.feed(pcm[i:i + n]))
        i += n
    out.append(s.flush())
    assert b"".join(out) == whole


@pytest.mark.parametrize("at", [0.8, 0.9, 1.2])
@pytest.mark.parametrize("size", [2, 98, 1920, 8400])
def test_the_stream_holds_back_only_what_its_next_piece_needs(at, size):
    """At most HELD_BACK + HOP*pace input samples (36 ms at 0.90, 40.5 at 1.20), every way she is cut --
    and the bound is reached (it is the bound, not slack)."""
    s = voice_pace.Stream(at)
    fed = out = 0
    worst = 0.0
    pcm = _voice(2.0)
    bound = voice_pace.HELD_BACK + voice_pace.HOP * at
    for i in range(0, len(pcm), size):
        piece = pcm[i:i + size]
        fed += len(piece) // 2
        out += len(s.feed(piece)) // 2
        if fed > 2 * voice_pace.FRAME:
            worst = max(worst, fed - out * at)
    assert worst <= bound + 1 and bound <= 0.0406 * RATE
    if size <= 98:
        assert worst > bound - size // 2 - 2, "the bound is reached: it is the stream's, not slack"


# ---- her live voice (providers/gemini.py) ----------------------------------------------------------

class _Live:
    def __init__(self):
        self.incoming = asyncio.Queue()

    async def receive(self):
        while True:
            message = await self.incoming.get()
            if message is None:
                return
            yield message
            if getattr(getattr(message, "server_content", None), "turn_complete", False):
                return

    async def send_realtime_input(self, **payload):
        pass

    async def send_tool_response(self, **payload):
        pass


def _audio(data, *, text=None, done=False):
    return N(server_content=N(model_turn=N(parts=[N(inline_data=N(data=data))]),
                              output_transcription=N(text=text) if text else None,
                              turn_complete=done))


def _turn(provider, messages):
    """Her events for these messages, to her turn's end."""
    async def run():
        provider._session = live = _Live()
        for m in messages:
            live.incoming.put_nowait(m)
        out = []
        stream = provider.events()
        try:
            async with asyncio.timeout(5):
                async for event in stream:
                    out.append(event)
                    if event.kind == "turn_complete":
                        return out
        finally:
            await stream.aclose()
    return asyncio.run(run())


def _pieces(pcm, size=1920):
    return [pcm[i:i + size] for i in range(0, len(pcm), size)]


def test_her_live_voice_is_untouched_at_one():
    pcm = _voice(1.0)
    chunks = _pieces(pcm, 2400)
    events = _turn(GeminiProvider("voice", "test"),
                   [_audio(c, text="Hello " if i == 0 else None) for i, c in enumerate(chunks)]
                   + [N(server_content=N(turn_complete=True))])
    assert [e.audio for e in events if e.kind == "audio"] == chunks, "every piece as Gemini sent it, in order"


def test_her_live_voice_at_a_pace_comes_out_whole_before_the_turn_ends(monkeypatch):
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    pcm = _voice(2.0)
    events = _turn(GeminiProvider("voice", "test"),
                   [_audio(c) for c in _pieces(pcm)] + [_audio(b"", text="Hello there.", done=True)])
    kinds = [e.kind for e in events]
    audio = b"".join(e.audio for e in events if e.kind == "audio")
    assert audio == voice_pace.stretch(pcm, 0.9), "streamed = stretched whole: nothing lost at the turn's end"
    assert kinds[-1] == "turn_complete" and max(i for i, k in enumerate(kinds) if k == "audio") < len(kinds) - 1
    assert "Hello there." in "".join(e.text or "" for e in events if e.kind == "assistant_transcript")


def test_a_cut_turn_leaves_nothing_in_front_of_the_next_answer(monkeypatch):
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    provider = GeminiProvider("voice", "test")
    first, second = _voice(1.0, f0=180.0), _voice(1.5, f0=220.0, seed=1)

    async def run():
        provider._session = live = _Live()
        for c in _pieces(first):
            live.incoming.put_nowait(_audio(c))
        live.incoming.put_nowait(N(server_content=N(interrupted=True)))
        for c in _pieces(second):
            live.incoming.put_nowait(_audio(c))
        live.incoming.put_nowait(N(server_content=N(turn_complete=True)))
        out = []
        stream = provider.events()
        try:
            async with asyncio.timeout(5):
                async for event in stream:
                    out.append(event)
                    if event.kind == "turn_complete":
                        return out
        finally:
            await stream.aclose()

    events = asyncio.run(run())
    cut = next(i for i, e in enumerate(events) if e.kind == "interrupted")
    after = b"".join(e.audio for e in events[cut:] if e.kind == "audio")
    assert after == voice_pace.stretch(second, 0.9), "the next answer is its own voice only"
    before = b"".join(e.audio for e in events[:cut] if e.kind == "audio")
    assert 0 < len(before) < len(voice_pace.stretch(first, 0.9))


def test_a_recorded_line_is_not_paced_twice(monkeypatch):
    """The provider's push sends a recorded line's bytes as given -- event_cues paced them already."""
    from tests.test_event_cues import _drain, _gemini

    monkeypatch.setattr(settings, "voice_pace", "0.9")
    provider = _gemini(monkeypatch)
    pcm = _voice(0.5)
    report: dict = {}
    assert asyncio.run(provider.play_recorded("Hello everyone.", pcm, lang="en", report=report)) is True
    assert b"".join(e.audio for e in _drain(provider) if e.kind == "audio") == pcm
    assert report["seconds"] == round(len(pcm) / 2 / RATE, 2)


# ---- a recorded cue (app/event_cues.py) ------------------------------------------------------------

def _cue_voice(monkeypatch, pcm):
    class Voice:
        @staticmethod
        def clip_sha(c, lang="th"):
            return "sha-ok"

        @staticmethod
        def pcm(c, lang="th", base=None, *, sha=None):
            return pcm

    monkeypatch.setattr(event_cues, "_voice", lambda: Voice)
    return {"id": "s05_l03", "lang": "en", "th": "Of course, Khun Miki.", "approved_voice_sha256": "sha-ok"}


def test_a_recorded_cue_plays_its_take_as_is_at_one(monkeypatch):
    pcm = _voice(0.8)
    got, why = asyncio.run(event_cues._recording(_cue_voice(monkeypatch, pcm)))
    assert why is None and got == pcm


def test_a_recorded_cue_is_paced_where_it_is_read(monkeypatch):
    """Everything after `_recording` -- the push, the subtitle's seconds, the room screens' copy -- has these bytes."""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    pcm = _voice(0.8)
    got, why = asyncio.run(event_cues._recording(_cue_voice(monkeypatch, pcm)))
    assert why is None and got == voice_pace.stretch(pcm, 0.9)
    assert len(got) // 2 == round(len(pcm) // 2 / 0.9)


def test_a_pace_that_fails_plays_the_take_as_recorded(monkeypatch):
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    pcm = _voice(0.4)

    def broken(*a, **k):
        raise RuntimeError("no numpy today")

    monkeypatch.setattr(voice_pace, "stretch", broken)
    got, why = asyncio.run(event_cues._recording(_cue_voice(monkeypatch, pcm)))
    assert why is None and got == pcm


def test_the_staff_see_how_long_a_paced_cue_will_be_heard(monkeypatch):
    class Voice:
        @staticmethod
        def clip_sha(c, lang="th"):
            return "sha-ok"

        @staticmethod
        def status(c, lang="th"):
            return {"recorded": True, "fidelity": 1.0, "seconds": 14.46, "why": None}

    monkeypatch.setattr(event_cues, "_voice", lambda: Voice)
    cue = {"id": "s05_l03", "lang": "en", "th": "Of course.", "approved_voice_sha256": "sha-ok"}
    assert event_cues._voice_status(cue)["seconds"] == 14.46
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    assert event_cues._voice_status(cue)["seconds"] == 16.07


# ---- live: pauses, tool calls, holds, sessions, failures (review 29 Nov) --------------------------------

def _receive(provider, script, monkeypatch):
    """Her events for `script` (an async generator of Live messages, free to change the provider
    between them), through the real receive loop."""
    from app import turnlog

    monkeypatch.setattr(turnlog, "record", lambda *a, **k: None)
    provider.model = "gemini-3.8-live"

    class Session:
        def __init__(self):
            self.passes = 0

        async def receive(self):
            self.passes += 1
            if self.passes == 1:
                async for m in script():
                    yield m

    provider._session = Session()

    async def reconnect():
        return False

    monkeypatch.setattr(provider, "_reconnect", reconnect)
    out = []

    async def go():
        async for event in provider._receive_events():
            out.append(event)

    asyncio.run(go())
    return out


def _done():
    return N(server_content=N(turn_complete=True))


def _call(name="search_condo_info"):
    return N(tool_call=N(function_calls=[N(id=name, name=name, args={})]))


def _audio_of(events):
    return b"".join(e.audio for e in events if e.kind == "audio")


def test_her_voice_before_a_tool_call_is_whole_at_the_call(monkeypatch):
    """3.8: 2 of 15 tool calls come with no turn_complete before them. "สักครู่ค่ะ" goes out whole at
    the call, ahead of it -- not after the tool's wait, nor never. (The pause watch kept out: GAP_S 60.)"""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 60.0)
    pcm = _voice(0.6)

    async def script():
        for c in _pieces(pcm):
            yield _audio(c)
        yield _call()

    events = _receive(GeminiProvider("voice", "test"), script, monkeypatch)
    assert _audio_of(events) == voice_pace.stretch(pcm, 0.9)


def test_a_tool_call_riding_with_her_audio_drains_after_that_audio(monkeypatch):
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 60.0)
    pcm = _voice(0.6)
    pieces = _pieces(pcm)

    async def script():
        for c in pieces[:-1]:
            yield _audio(c)
        last = _audio(pieces[-1])
        last.tool_call = _call().tool_call
        yield last

    events = _receive(GeminiProvider("voice", "test"), script, monkeypatch)
    assert _audio_of(events) == voice_pace.stretch(pcm, 0.9)


def test_a_held_turn_leaves_nothing_of_itself_in_the_next_answer(monkeypatch):
    """Her turn under a recorded line (`_model_held_at`): its voice never plays, and its stream is
    dropped at that turn's end -- the next answer is its own voice only."""
    import time as _time

    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 60.0)
    provider = GeminiProvider("voice", "test")
    first, under, nxt = _voice(0.5, f0=180.0), _voice(0.3, f0=190.0, seed=2), _voice(0.8, f0=230.0, seed=3)

    async def script():
        for c in _pieces(first):
            yield _audio(c)
        provider._model_held_at = _time.monotonic()          # a recorded line went up over her
        yield _audio(under, done=True)
        for c in _pieces(nxt):
            yield _audio(c)
        yield _done()

    events = _receive(provider, script, monkeypatch)
    ends = [i for i, e in enumerate(events) if e.kind == "turn_complete"]
    assert _audio_of(events[ends[0]:]) == voice_pace.stretch(nxt, 0.9)


def test_a_new_session_starts_a_new_stream(monkeypatch):
    """A rejoin cut that turn: what its stream held is not glued in front of the new session's voice."""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    provider = GeminiProvider("voice", "test")
    a, b = _voice(0.5, f0=180.0), _voice(0.5, f0=230.0, seed=4)
    provider._session = object()
    provider._paced(a)
    provider._session = object()
    assert provider._paced(b) + provider._pace_flush() == voice_pace.stretch(b, 0.9)


def test_a_pause_with_the_page_about_to_run_dry_sends_the_tail_on_time(monkeypatch):
    """Nothing new for GAP_S and her voice sent all but played out: the held-back tail goes out
    (on the session's queue), and the next voice is a fresh stream."""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 0.05)
    monkeypatch.setattr(voice_pace, "DRY_LEAD_S", 0.0)
    provider = GeminiProvider("voice", "test")
    pcm = _voice(0.1)

    async def run():
        provider._session = object()
        head = provider._paced(pcm)
        await asyncio.sleep(0.4)
        tail = []
        while not provider._event_queue.empty():
            tail.append(provider._event_queue.get_nowait())
        await provider._stop_event_tasks()
        return head, tail, provider._pace_stream

    head, tail, stream = asyncio.run(run())
    assert head + _audio_of(tail) == voice_pace.stretch(pcm, 0.9)
    assert stream is None


def test_a_pause_while_her_voice_is_still_queued_does_not_split_the_stream(monkeypatch):
    """A gap shorter than what the page still has to play: no flush (a split mid-voice clicks) --
    the next audio continues the same stream, byte for byte one stretch of the whole."""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 0.05)
    monkeypatch.setattr(voice_pace, "DRY_LEAD_S", 0.0)
    provider = GeminiProvider("voice", "test")
    a, b = _voice(2.0), _voice(0.5, seed=5)

    async def run():
        provider._session = object()
        out = provider._paced(a)
        await asyncio.sleep(0.3)                              # past GAP_S, ~2 s of her voice still to play
        early = provider._event_queue.qsize()
        out += provider._paced(b) + provider._pace_flush()
        await provider._stop_event_tasks()
        return out, early

    out, early = asyncio.run(run())
    assert early == 0
    assert out == voice_pace.stretch(a + b, 0.9)


def test_a_pause_under_a_hold_drops_the_tail(monkeypatch):
    import time as _time

    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 0.05)
    monkeypatch.setattr(voice_pace, "DRY_LEAD_S", 0.0)
    provider = GeminiProvider("voice", "test")

    async def run():
        provider._session = object()
        provider._paced(_voice(0.1))
        provider._model_held_at = _time.monotonic()
        await asyncio.sleep(0.3)
        n = provider._event_queue.qsize()
        await provider._stop_event_tasks()
        return n, provider._pace_stream

    n, stream = asyncio.run(run())
    assert n == 0 and stream is None


@pytest.mark.parametrize("where", ["make", "feed"])
def test_a_stream_that_fails_gives_her_voice_as_it_came(where, monkeypatch):
    """Never an exception into the receive loop (it is read as the link dropping: a rejoin per chunk)."""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    real = voice_pace.Stream

    class Broken(real):
        def __init__(self, at):
            if where == "make":
                raise MemoryError("no room")
            super().__init__(at)

        def feed(self, data):
            raise ValueError("bad piece")

    monkeypatch.setattr(voice_pace, "Stream", Broken)
    provider = GeminiProvider("voice", "test")
    provider._session = object()
    pcm = _voice(0.2)
    assert provider._paced(pcm) is pcm
    assert provider._pace_failed is True
    assert provider._paced(pcm[:100]) == pcm[:100], "the rest of the call: as it came"


def test_a_stream_that_fails_in_the_loop_is_not_a_dropped_link(monkeypatch):
    monkeypatch.setattr(settings, "voice_pace", "0.9")

    class Broken:
        def __init__(self, at):
            raise MemoryError("no room")

    monkeypatch.setattr(voice_pace, "Stream", Broken)
    pcm = _voice(0.4)
    chunks = _pieces(pcm)

    async def script():
        for c in chunks:
            yield _audio(c)
        yield _done()

    provider = GeminiProvider("voice", "test")
    events = _receive(provider, script, monkeypatch)
    # (an exception out of _paced would end the pass at the first chunk: no more audio, no turn end)
    assert _audio_of(events) == pcm
    assert [e.kind for e in events].count("turn_complete") == 1 and not any(e.kind == "error" for e in events)


# ---- the reply gates count her paced bytes ----------------------------------------------------------

def _said(text, audio=None, done=False):
    parts = [N(inline_data=N(data=audio))] if audio else []
    return N(server_content=N(output_transcription=N(text=text) if text else None,
                              model_turn=N(parts=parts) if parts else None, turn_complete=done))


def test_the_tail_is_judged_with_its_own_turn_by_the_reply_gates(monkeypatch):
    """SILENCE_BARE_ACK: a bare "ค่ะ" turn is dropped WITH its paced tail -- flushed into the gate before
    the gate closes at turn_complete. A tail flushed after the close would be the next turn's head."""
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    monkeypatch.setattr(voice_pace, "GAP_S", 60.0)
    ka, answer = _voice(0.3), _voice(0.6, f0=230.0, seed=6)

    async def script():
        yield _said("ค่ะ", ka)
        yield _done()
        yield _said("ที่จอดรถของเราอยู่ชั้นใต้ดิน", answer)
        yield _done()

    provider = GeminiProvider("Kore", "x")
    provider._ack_gate.enabled = True
    events = _receive(provider, script, monkeypatch)
    ends = [i for i, e in enumerate(events) if e.kind == "turn_complete"]
    assert _audio_of(events[:ends[0]]) == b"", "the bare ka plays nothing, its tail included"
    assert _audio_of(events[ends[0]:]) == voice_pace.stretch(answer, 0.9)


def test_a_bare_ka_stretched_past_the_old_limit_is_still_a_ka(monkeypatch):
    """ACK_MAX_HELD_BYTES is 1.2 s of her voice as spoken: 1.1 s of "ค่ะ" at 0.80 is 1.375 s of bytes."""
    monkeypatch.setattr(settings, "voice_pace", "0.8")
    monkeypatch.setattr(voice_pace, "GAP_S", 60.0)
    ka = _voice(1.1)

    async def script():
        yield _said("ค่ะ", ka)
        yield _done()

    provider = GeminiProvider("Kore", "x")
    provider._ack_gate.enabled = True
    events = _receive(provider, script, monkeypatch)
    assert _audio_of(events) == b"" and any(e.kind == "turn_complete" for e in events)


def test_the_noise_gate_waits_as_long_for_the_caption_at_a_pace(monkeypatch):
    """NOISE_HOLD_BYTES is 0.8 s of her voice as spoken: at 0.80 the gate still waits after 0.8 s of
    paced bytes, and the guest's caption arriving then lets her answer through."""
    from app.providers.base import ProviderEvent
    from app.providers.transcript_filter import NOISE_HOLD_BYTES, NoiseReplyGate

    monkeypatch.setattr(settings, "voice_pace", "0.8")
    g = NoiseReplyGate(0.06)
    g.segment(0.03)
    g.heard("")
    first = ProviderEvent(kind="assistant_transcript", text="ที่จอดรถของเราอยู่ชั้นใต้ดินค่ะ")
    assert g.push(first) == []
    assert g.push(ProviderEvent(kind="audio", audio=b"\x01\x00" * (NOISE_HOLD_BYTES // 2))) == []
    g.heard("ที่จอดรถมีกี่คัน")
    assert g.push(ProviderEvent(kind="audio", audio=b"\x01\x00" * 100))[:1] == [first], \
        "his caption came in time: her answer plays"


def test_the_gate_limits_are_the_same_at_one():
    from app.providers import transcript_filter as tf

    assert tf._her_bytes(tf.ACK_MAX_HELD_BYTES) == tf.ACK_MAX_HELD_BYTES
    assert tf._her_bytes(tf.NOISE_HOLD_BYTES) == tf.NOISE_HOLD_BYTES


# ---- the room screens get the pace, a number and nothing else ---------------------------------------

def test_ready_names_the_pace_only_when_one_is_set(monkeypatch):
    """The pages' story engine rates are of her voice as Gemini speaks it: `ready` says the pace -- and a
    machine at 1.0 gets the `ready` it always got."""
    from fastapi.testclient import TestClient

    from tests.test_voice import _Content, _Msg, _fake_gemini

    _fake_gemini(monkeypatch, [_Msg(_Content(turn_complete=True))])
    from app.main import app

    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        plain = ws.receive_json()
    assert plain["type"] == "ready" and "voice_pace" not in plain
    monkeypatch.setattr(settings, "voice_pace", "0.9")
    _fake_gemini(monkeypatch, [_Msg(_Content(turn_complete=True))])
    with client.websocket_connect("/ws") as ws:
        paced = ws.receive_json()
    assert paced["voice_pace"] == 0.9
    assert {k: v for k, v in paced.items() if k != "voice_pace"} == plain

def test_the_mirror_passes_the_pace_as_a_number_only():
    from app import face_mirror

    face_mirror.reset()
    try:
        base = {"type": "ready", "output_rate": 24000, "profile": "ceremony"}
        assert "voice_pace" not in face_mirror.view(base)
        assert face_mirror.view({**base, "voice_pace": 0.9})["voice_pace"] == 0.9
        for bad in ("0.9", True, 5.0, 1.0, float("nan"), {"x": 1}):
            assert "voice_pace" not in face_mirror.view({**base, "voice_pace": bad}), bad
        face_mirror.call_started()
        face_mirror.publish_json({**base, "voice_pace": 0.9})
        joined = [m for m in face_mirror.snapshot() if '"ready"' in m]
        assert joined and '"voice_pace": 0.9' in joined[0], "a screen that joins later gets it too"
        face_mirror.publish_json(base)                         # the pace back to 1.0: the next joiner gets none
        assert '"voice_pace"' not in [m for m in face_mirror.snapshot() if '"ready"' in m][0]
    finally:
        face_mirror.reset()
