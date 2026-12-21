"""The ceremony call's own VAD valve (CEREMONY_MAX_SEGMENT_S, 26 Nov 2026 noise test).

7-talker babble through the real gate held Khun Miki's turn open to the 60 s valve in 86% of runs at 0 dB SNR, and
Gemini's caption arrives only after activity_end (32/32 live chunks) -- nothing is decided until the valve. 15 s split
none of his 24 longest clean lines; end of turn at +5 dB median 20.3 -> 7.0 s. Only the ceremony's call (the one with
its own end silence, settings.call_vad_silence_ms) takes it; every other call keeps MAX_SEGMENT_S, and 0 = as before."""
from __future__ import annotations

import inspect

import pytest

from app import vad_gate
from app.config import settings


@pytest.fixture
def seen(monkeypatch):
    got = []

    def fake(*args):
        got.append(args)
        return None                                       # (no detector: for_session answers None, as without a model)

    monkeypatch.setattr(settings, "vad_mode", "local")
    monkeypatch.setattr(vad_gate, "_make_detector", fake)
    return got


def test_the_valve_reaches_the_detector(seen):
    vad_gate.for_session(min_rms=0.02, silence_ms=1500, prefix_padding_ms=1000, max_segment_s=15)
    assert seen == [(1500, 15)]


def test_without_it_every_call_is_as_before(seen):
    vad_gate.for_session(min_rms=0.02)
    vad_gate.for_session(min_rms=0.02, silence_ms=1500, prefix_padding_ms=1000)
    vad_gate.for_session(min_rms=0.02, silence_ms=1500, max_segment_s=0)
    assert seen == [(), (1500,), (1500,)]


def test_only_the_ceremony_call_passes_it():
    from app.providers import gemini

    src = inspect.getsource(gemini)
    at = src.index("self._vad_gate = (vad_gate.for_session(min_rms=vad_floor) if vad_silence_ms is None")
    block = src[at:at + 600]
    plain, ceremony = block.split("else", 1)
    assert "max_segment_s" not in plain                   # every other call: the 60 s valve as before
    assert "max_segment_s=settings.ceremony_max_segment_s or None" in ceremony


def test_the_detector_takes_the_valve():
    src = inspect.getsource(vad_gate._make_detector)
    assert "max_speech_duration = MAX_SEGMENT_S if not max_segment_s else float(max_segment_s)" in src


def test_the_default_is_off_and_the_robot_sets_15():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert 'os.getenv("CEREMONY_MAX_SEGMENT_S", "0")' in (root / "app" / "config.py").read_text(encoding="utf-8")
    assert "\nCEREMONY_MAX_SEGMENT_S=15\n" in (root / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    assert settings.ceremony_max_segment_s == 0.0         # conftest pins it: the tests run the 60 s valve


def test_the_ceremony_apps_echo_guard_after_her_line_is_150_ms():
    # 26 Nov noise test: Khun Miki starting 0.15 s after her line lost its head -- 84/216 named lines missed at 350 ms,
    # 0 at 150 (cost ~0.3 s of her reverb tail sent up). Only after her line ends on the ceremony app's page; the
    # barge-in stop keeps 350, and every other page keeps 350.
    from pathlib import Path

    page = (Path(__file__).resolve().parents[1] / "client" / "voice-preview.html").read_text(encoding="utf-8")
    ended = page[page.index("      src.onended = function () {"):]
    ended = ended[:ended.index("flushHeldSpeech();")]
    assert "echoGuardUntil = performance.now() + (typeof ceremonyApp !== 'undefined' && ceremonyApp ? 150 : 350);" in ended
    stop = page[page.index("    function stopPlayback() {"):]
    stop = stop[:stop.index("duckPlayback(1);")]
    assert "echoGuardUntil = performance.now() + 350;" in stop
