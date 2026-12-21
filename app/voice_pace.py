"""Her speaking pace (VOICE_PACE): Emma's Gemini voice played slower or faster, same pitch.

The boss's list, item 3 (29 Nov 2026): "สามารถปรับความเร็วการพูดของ Emma". Telling the
model to speak slower does not work (27 Oct, A/B live: 177 -> 181 words a minute) and
Gemini Live has no rate setting, so her voice is stretched in time HERE, on the server,
before any of it goes anywhere: WSOLA (waveform-similarity overlap-add) -- 30 ms pieces of
her voice laid 15 ms apart, each one taken from where it best continues the piece before
(searched within 7.5 ms, about one pitch period of her voice), so the pitch, the formants
and the voice stay hers; only the time between her syllables changes.

Why on the server and not in the robot face's player: every clock that follows her voice
counts its BYTES at 24 kHz -- the session's `_play_until` (the follow-up timer, the room
echo guard, the reply gates), a recorded line's paced push and its hold
(providers/gemini.py `play_recorded`), the cue's subtitle length and "audible" end
(app/event_cues.py), the room screens' copy of a line (face_mirror.ahead), and on the page
the playHead that the stories, captions and slides follow. Stretched bytes keep every one
of them right with no change anywhere else; a page that stretched what it plays would
leave all of the server's clocks short by the same amount.

Two roads use it, and only these:
* her live answers -- providers/gemini.py `_paced`, a `Stream` per turn: a turn's end and a
  tool call flush it, an interruption / a held turn / a new session drop it, and a pause in
  her audio flushes it just before the page would have played out all of her voice sent
  (GAP_S, DRY_LEAD_S) -- never while her voice is still queued: a stream split mid-voice
  clicks (measured: 1,000x the energy above 3 kHz at the join);
* the ceremony's recorded cues (Gemini Despina renders, app/event_cues.py `_recording`):
  the pinned take is read and checked as before, then stretched whole. The pin and the
  owner's `--listened` are of the take; what plays at a pace other than 1.0 is that take
  stretched by this code -- listen to its own samples before setting one.
Not the scene lines recorded in another voice (event_cues.play_line: the debut's Jessica
take, picked by ear and timed with the walk and the music), nor the offline fallback's
clips.

1.0 = her voice exactly as it came: the same bytes object, nothing computed, numpy not
even imported (the default -- every machine as it was). Outside PACE_MIN..PACE_MAX it is
clamped; anything unreadable is 1.0.
"""
from __future__ import annotations

import math

from app.config import settings

RATE = 24000                 #: the Live API's output rate -- the only one this is tuned for
FRAME = 720                  #: 30 ms a piece
HOP = FRAME // 2             #: laid 15 ms apart: periodic Hann halves sum to exactly 1
SEEK = 180                   #: +-7.5 ms around where the piece would be at this pace
PACE_MIN, PACE_MAX = 0.80, 1.20
#: A live stream holds back at most HELD_BACK + HOP * pace input samples (36 ms at 0.90, 40.5 ms
#: at 1.20): a piece is cut only once the input past its search is in.
HELD_BACK = SEEK + FRAME - HOP
#: A pause in her live audio with no turn end (a tool call that came with none, the model or
#: the link slow): the held-back tail goes out once nothing new came for GAP_S AND the page is
#: DRY_LEAD_S from having played all of her voice sent -- on time, and never mid-voice.
GAP_S = 0.2
DRY_LEAD_S = 0.06
#: A piece quieter than this (RMS ~ -56 dBFS) is silence: taken where it falls, no search
#: (a search over silence picks a random spot and drifts the timing).
_SILENT = HOP * 50.0 ** 2

_window = None


def pace(value: object = None) -> float:
    """The pace set (VOICE_PACE), or `value`: 1.0 unless it reads as a number; clamped to
    PACE_MIN..PACE_MAX; within 0.005 of 1.0 IS 1.0 (nothing stretched)."""
    raw = getattr(settings, "voice_pace", 1.0) if value is None else value
    try:
        p = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(p) or p <= 0:
        return 1.0
    p = min(PACE_MAX, max(PACE_MIN, p))
    return 1.0 if abs(p - 1.0) < 0.005 else round(p, 3)


def paced_bytes(n: int) -> int:
    """A limit of `n` bytes of her voice as Gemini spoke it, in bytes of her voice as it plays
    at the pace set -- the reply gates count the stretched bytes (transcript_filter: a bare
    "ค่ะ" of 1.2 s is 1.5 s of bytes at 0.80 and must still be held). `n` itself at 1.0."""
    p = pace()
    return n if p == 1.0 else int(n / p)


def stretch(pcm: bytes, at: object = None) -> bytes:
    """A whole 24 kHz PCM16 mono line at the pace (`at`, else VOICE_PACE): about
    len/pace bytes long. At 1.0 the very same object comes back."""
    p = pace(at)
    if p == 1.0 or not pcm:
        return pcm
    s = Stream(p)
    return s.feed(pcm) + s.flush()


class Stream:
    """One voice stretched as it arrives: `feed` whatever comes (any size, an odd byte is
    carried), `flush` at its end. The output does not depend on how the input was cut --
    `feed(a); feed(b); flush()` is byte for byte `stretch(a + b)` -- and it holds back at most
    HELD_BACK + HOP * pace input samples. In all, round(samples / pace) samples come out."""

    def __init__(self, at: float):
        self.pace = float(at)
        self.reset()

    def reset(self) -> None:
        import numpy as np

        global _window
        if _window is None:
            _window = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(FRAME) / FRAME)
        # HOP zeros ahead of her voice (virtual): its first sample is then under two pieces like
        # every other one, never faded in by a lone half window; those HOP output samples are
        # never sent (`_lead`)
        self._x = np.zeros(HOP)
        self._base = 0            # absolute index (in the padded input) of self._x[0]
        self._k = 0               # the next piece
        self._prev = None         # where the last piece was taken from (absolute)
        self._acc = np.zeros(FRAME)
        self._done = 0            # output samples final so far, the lead included
        self._sent = 0            # real output samples sent
        self._n = 0               # real input samples fed
        self._odd = b""

    def feed(self, data: bytes) -> bytes:
        import numpy as np

        data = self._odd + bytes(data or b"")
        cut = len(data) // 2 * 2
        self._odd = data[cut:]
        if cut:
            x = np.frombuffer(data[:cut], dtype="<i2").astype(np.float64)
            self._x = np.concatenate((self._x, x))
            self._n += len(x)
        return self._run(final=False)

    def flush(self) -> bytes:
        """The rest of it (the input's end padded with silence), then a fresh stream."""
        out = self._run(final=True)
        self.reset()
        return out

    # ---- inside ------------------------------------------------------------------------

    def _seg(self, start: int, length: int):
        """Padded input [start, start+length), silence past what has come."""
        import numpy as np

        i = start - self._base
        got = self._x[i:i + length]
        if len(got) == length:
            return got
        return np.concatenate((got, np.zeros(length - len(got))))

    def _pick(self, a: int) -> int:
        """Where piece k is taken from: near its place at this pace (`a`), where it best
        continues the piece before (normalised cross-correlation of its first half with the
        previous piece's second half -- the two halves that overlap on the way out)."""
        import numpy as np

        if self._prev is None:
            return a
        tmpl = self._seg(self._prev + HOP, HOP)
        if float(tmpl @ tmpl) < _SILENT:
            return a
        lo = max(a - SEEK, self._base)
        hi = a + SEEK
        region = self._seg(lo, hi - lo + HOP)
        num = np.correlate(region, tmpl, "valid")
        sq = np.concatenate(([0.0], np.cumsum(region * region)))
        energy = sq[HOP:] - sq[:-HOP]
        return lo + int(np.argmax(num / np.sqrt(energy + 1e-9)))

    def _run(self, *, final: bool) -> bytes:
        import numpy as np

        have = self._base + len(self._x)
        target = HOP + round(self._n / self.pace) if final else None
        pieces = []
        while True:
            a = round(self._k * HOP * self.pace)
            if final:
                if self._done >= target:
                    break
            elif a + SEEK + FRAME > have:
                break
            start = self._pick(a)
            self._acc += self._seg(start, FRAME) * _window
            pieces.append(self._acc[:HOP].copy())
            self._acc = np.concatenate((self._acc[HOP:], np.zeros(HOP)))
            self._prev = start
            self._k += 1
            self._done += HOP
            # what the next piece can still read: its template and its search
            keep = min(self._prev + HOP, round(self._k * HOP * self.pace) - SEEK)
            if keep - self._base > 4 * FRAME:
                self._x = self._x[keep - self._base:]
                self._base = keep
        if not pieces:
            return b""
        y = np.concatenate(pieces)
        first = self._done - len(y)             # the first of these, in output samples (lead included)
        lo = max(0, HOP - first)                # the lead is never sent
        hi = len(y) if target is None else max(lo, min(len(y), target - first))
        y = y[lo:hi]
        self._sent += len(y)
        return np.clip(np.rint(y), -32768, 32767).astype("<i2").tobytes()
