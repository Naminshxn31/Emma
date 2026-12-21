"""NOISE_REPLY_DROP_REFUSALS: her off-topic refusal to quiet words that did not ask HER is not played.

The prompt's rule for people talking among themselves is "ตอบแค่ ค่ะ" (dropped by SILENCE_BARE_ACK); on the robot it
as often came out as the refusal "ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ ..." said into somebody else's talk. Replay of every
robot reply on the PC (9 Oct - 30 Nov, 2,039): 28 such refusals to quiet unasked words, all staff/office talk or a TV;
every refusal that answered somebody asking her had a question mark, her name, a tool or a voice at the robot.
The lines below are invented, in the shape of those.
"""
from __future__ import annotations

import pathlib

import pytest

from app.config import settings
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NOISE_HOLD_BYTES, NoiseReplyGate


def _t(text):
    return ProviderEvent(kind="assistant_transcript", text=text)


def _a(n=4800):
    return ProviderEvent(kind="audio", audio=b"\x01\x00" * (n // 2))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "noise_reply_drop_refusals", True)


def _gate(rms, heard, near=0.06):
    g = NoiseReplyGate(near)
    g.segment(rms)
    g.heard(heard)
    return g


STAFF_TH = "พรุ่งนี้ต้องเอาเอกสารไปส่งที่ออฟฟิศก่อนเที่ยงนะ"
REFUSALS = ("ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ Embassy World ค่ะ สนใจห้องแบบไหนเป็นพิเศษไหมคะ",
            "I apologize, but I can only provide information about the Embassy World project.",
            "抱歉，我只负责 Embassy World 项目的相关介绍。",
            "Sorry, I can only help with the project.")


def test_a_refusal_to_quiet_talk_that_did_not_ask_her_is_not_played(on):
    for refusal in REFUSALS:
        g = _gate(0.03, STAFF_TH)
        assert g.push(_t(refusal)) == [], refusal
        assert g.push(_a()) == []
        owed, dropped = g.close()
        assert owed == [] and dropped is not None and dropped["why"] == "refusal", refusal


def test_off_it_plays_as_before():
    assert settings.noise_reply_drop_refusals is False, "the switch is the robot's (robot.env)"
    g = _gate(0.03, STAFF_TH)
    first = _t(REFUSALS[0])
    assert g.push(first) == [first]
    assert g.close() == ([], None)


def test_somebody_asking_her_keeps_the_refusal(on):
    """A question mark, her name or "what?" (`_HER_NAME`), a CJK question: somebody asked, the refusal is the answer."""
    for heard in ("Do you have a recipe for a good cheesecake?", "เอ็มม่า พรุ่งนี้วันอะไรคะ",
                  "Emma tell me about football", "今天天气怎么样？"):
        g = _gate(0.03, heard)
        first = _t(REFUSALS[0])
        assert g.push(first) == [first], heard


def test_a_voice_at_the_robot_or_a_tool_keeps_it(on):
    g = _gate(0.08, STAFF_TH)                       # at the robot: the noise gate's own line
    first = _t(REFUSALS[0])
    assert g.push(first) == [first]
    g = _gate(0.03, STAFF_TH)
    g.tool_call()
    first = _t(REFUSALS[0])
    assert g.push(first) == [first]


def test_an_answer_that_is_no_apology_plays_at_its_first_words(on):
    g = _gate(0.03, STAFF_TH)
    first = _t("ที่จอดรถของเราอยู่ชั้นใต้ดินค่ะ")
    assert g.push(first) == [first]


def test_an_apology_that_is_no_refusal_plays_once_it_shows(on):
    g = _gate(0.03, STAFF_TH)
    opening = _t("ขออภัยค่ะ ")
    assert g.push(opening) == []                    # could still be the refusal
    rest = _t("ท่านี้ยังไม่รองรับค่ะ ตอนนี้เอ็มม่ายกแขนหรือทักทายได้ค่ะ")
    assert g.push(rest) == [opening, rest]
    assert g.close() == ([], None)


def test_the_refusal_is_found_across_pieces(on):
    g = _gate(0.03, STAFF_TH)
    assert g.push(_t("ขออภัยค่ะ ")) == []
    assert g.push(_a()) == []
    assert g.push(_t("ดิฉันดูแลเฉพาะโครงการ Embassy World ค่ะ")) == []
    owed, dropped = g.close()
    assert owed == [] and dropped["why"] == "refusal"


def test_the_hold_is_bounded_by_her_voice(on):
    """An apology whose words lag: released after NOISE_HOLD_BYTES of her voice, as the noise gate's own hold."""
    g = _gate(0.03, STAFF_TH)
    opening = _t("Sorry, ")
    assert g.push(opening) == []
    voice = _a(NOISE_HOLD_BYTES + 4800)
    assert g.push(voice) == [opening, voice]


def test_a_short_unclear_sound_still_meets_the_noise_rule(on):
    g = _gate(0.03, "อือ")
    assert g.push(_t("ขอโทษค่ะ เอ็มม่าได้ยินไม่ชัด")) == []
    owed, dropped = g.close()
    assert dropped is not None and dropped["why"] == "noise"


def test_through_the_provider_the_row_says_refusal(monkeypatch, on):
    from tests.test_noise_reply import _message, _provider, _run

    provider = _provider(monkeypatch)
    provider._noise_gate.segment(0.03)
    kinds, rows = _run(monkeypatch, provider, [
        _message(heard=STAFF_TH),
        _message(text=REFUSALS[0], audio=b"\x01\x00" * 6000),
        _message(turn_complete=True)])
    assert "audio" not in kinds and "assistant_transcript" not in kinds
    assert "turn_complete" in kinds
    dropped = [f for e, f in rows if e == "noise_reply_dropped"]
    assert len(dropped) == 1 and dropped[0]["why"] == "refusal" and dropped[0]["rms"] == 0.03


def test_robot_env_turns_it_on_beside_the_noise_gate():
    env = (pathlib.Path(__file__).resolve().parents[1] / "data" / "robot-server" / "robot.env").read_text("utf-8")
    lines = [l.strip() for l in env.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    assert "NOISE_REPLY_DROP_REFUSALS=true" in lines
    assert "NOISE_REPLY_NEAR_RMS=0.06" in lines, "the rule lives inside the noise gate: on only with it"
