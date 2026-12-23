"""NOISE_REPLY_FRAGMENT_LETTERS / NOISE_REPLY_DROP_NOT_CAUGHT (7 Dec 2026).

Staff at the robot on 4 Dec, the sales app at the lobby: "ปัญหาก็คือบางทีมันฟังมั่ว" -- a loud "องศา" (0.31) had just got
"ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ ...", and their own talk the same. The quiet-refusal rule never saw it (loud). Replay of
every robot reply on the PC (9 Oct - 7 Dec, 2,711 played): 59 loud refusals to unasked captions of <= 20 letters, every
one a bit of somebody else's talk or a misheard word; 7 "didn't catch" lines to quiet words. The lines below are
invented in the shape of those.
"""
from __future__ import annotations

import pathlib

import pytest

from app.config import settings
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NOISE_HOLD_BYTES, REFUSAL_HOLD_BYTES, NoiseReplyGate


def _t(text):
    return ProviderEvent(kind="assistant_transcript", text=text)


def _a(n=4800):
    return ProviderEvent(kind="audio", audio=b"\x01\x00" * (n // 2))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "noise_reply_drop_refusals", True)
    monkeypatch.setattr(settings, "noise_reply_fragment_letters", 20)
    monkeypatch.setattr(settings, "noise_reply_drop_not_caught", True)


def _gate(rms, heard, near=0.06):
    g = NoiseReplyGate(near)
    g.segment(rms)
    g.heard(heard)
    return g


REFUSAL = "ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ Embassy World ค่ะ อยากให้ดิฉันแนะนำส่วนไหนของโครงการเป็นพิเศษไหมคะ"
NOT_CAUGHT = "ขอโทษค่ะ เอ็มม่าได้ยินไม่ชัด ลูกค้าอยากทราบเรื่องแบบห้อง ทำเล หรือสิ่งอำนวยความสะดวกคะ"


# ---- a refusal to a fragment, at any loudness ---------------------------------------------------------------------

@pytest.mark.parametrize("rms,heard", [(0.307, "องศา"), (0.067, "โควิด"), (0.086, "ได้เวลาเหรอ"),
                                       (0.199, "ยก ไง อ่ะ"), (0.3, "29 29")])
def test_a_refusal_to_a_loud_fragment_nobody_asked_her_is_not_played(on, rms, heard):
    for refusal in (REFUSAL, "I apologize, but I can only provide information about the Embassy World project."):
        g = _gate(rms, heard)
        assert g.push(_t(refusal)) == [], heard
        assert g.push(_a()) == []
        owed, dropped = g.close()
        assert owed == [] and dropped is not None and dropped["why"] == "fragment_refusal", heard


def test_off_it_plays_as_before():
    assert settings.noise_reply_fragment_letters == 0, "the switch is the robot's (robot.env)"
    g = _gate(0.307, "องศา")
    first = _t(REFUSAL)
    assert g.push(first) == [first]
    assert g.close() == ([], None)


def test_a_whole_question_keeps_its_refusal(on):
    """Longer than the fragment bar: an off-topic question asked of her (the replay's weather question, 28 letters)."""
    g = _gate(0.42, "วันนี้สภาพอากาศเป็นยังไงบ้าง")
    first = _t(REFUSAL)
    assert g.push(first) == [first]
    assert g.close() == ([], None)


def test_the_bar_counts_letters_the_way_the_logs_did(on, monkeypatch):
    monkeypatch.setattr(settings, "noise_reply_fragment_letters", 4)
    g = _gate(0.2, "องศา")                              # 4 letters: at the bar, dropped
    assert g.push(_t(REFUSAL)) == []
    g = _gate(0.2, "โควิด")                             # 5 (the vowel mark counts): over it, played
    first = _t(REFUSAL)
    assert g.push(first) == [first]


def test_somebody_asking_her_keeps_it(on):
    for heard in ("Emma", "เอ็มม่า กี่โมงแล้ว", "อะไรนะ", "Weather?", "几点了？"):
        g = _gate(0.2, heard)
        first = _t(REFUSAL)
        assert g.push(first) == [first], heard


def test_a_tool_call_keeps_it(on):
    g = _gate(0.2, "ส่ายหน้า")
    g.tool_call()
    first = _t("ขออภัยค่ะ ท่าส่ายหน้ายังไม่ได้ตั้งค่าค่ะ")
    assert g.push(first) == [first]


def test_an_answer_to_a_loud_fragment_plays_at_its_first_words(on):
    g = _gate(0.2, "BIOGENESIS")
    first = _t("ฟิตเนส Biogenesis อยู่ชั้น G อาคาร A ค่ะ")
    assert g.push(first) == [first]


def test_near_and_missed_is_still_asked_again(on):
    """The owner's 29 Oct rule, the near half: a loud word she did not catch gets her "please say it again"."""
    g = _gate(0.074, "อย่าง ไร")
    opening = _t(NOT_CAUGHT)
    assert g.push(opening) == [opening]
    assert g.close() == ([], None)


def test_the_refusal_is_found_across_pieces_and_the_hold_is_bounded(on):
    g = _gate(0.31, "องศา")
    assert g.push(_t("ขออภัยค่ะ ")) == []
    assert g.push(_a()) == []
    assert g.push(_t("ดิฉันดูแลเฉพาะโครงการ")) == []
    owed, dropped = g.close()
    assert owed == [] and dropped["why"] == "fragment_refusal"
    g = _gate(0.31, "องศา")
    opening = _t("Sorry, ")
    assert g.push(opening) == []
    voice = _a(REFUSAL_HOLD_BYTES + 4800)
    assert g.push(voice) == [opening, voice]


@pytest.mark.parametrize("heard,answer", [
    ("Can I get a discount", "Unfortunately, I can only share the promotions our sales team has approved."),
    ("Бассейн открыт", "К сожалению, бассейн работает только по выходным."),
    ("Le parking", "Désolée, le parking est uniquement pour les résidents."),
])
def test_a_true_answer_that_sounds_like_scope_plays(on, heard, answer):
    """Review 7 Dec: `_SCOPE`'s wide words after an apology are also a real answer to a guest at the robot. The loud
    rule needs the refusing sentence to name the project."""
    g = _gate(0.2, heard)
    first = _t(answer)
    assert g.push(first) == [first]                      # a whole sentence with no project in it: played at once
    assert g.close() == ([], None)
    g = _gate(0.2, heard)                                # the same in pieces: held while it could still turn...
    head, tail = _t(answer[:24]), _t(answer[24:])
    assert g.push(head) == []
    assert g.push(tail) == [head, tail]                  # ...and played, never dropped


def test_a_caption_still_growing_past_the_bar_keeps_the_refusal(on):
    """Review 7 Dec: her refusal can show before the guest's caption is whole (8 of 437 replies). The drop waits for
    the hold; a caption that grows past the bar meanwhile plays the refusal."""
    g = _gate(0.42, "วันนี้")
    held = [_t(REFUSAL)]
    assert g.push(held[0]) == []
    g.heard("สภาพอากาศเป็นยังไงบ้าง")
    voice = _a(NOISE_HOLD_BYTES + 4800)
    assert g.push(voice) == [held[0], voice]


def test_no_caption_at_all_is_not_a_fragment(on):
    """A loud voice nobody captioned is the owner's "near and missed" -- what she says to it plays (after the hold)."""
    g = _gate(0.12, "")
    first = _t(REFUSAL)
    assert g.push(first) == []
    voice = _a(NOISE_HOLD_BYTES + 4800)
    assert g.push(voice) == [first, voice]


@pytest.mark.parametrize("heard,line", [
    ("ไม่ค่อยได้ยินเลย", "ขออภัยค่ะ ถ้าฟังไม่ค่อยชัด ดิฉันขอพูดอีกครั้งนะคะ"),
    ("I can't hear you well", "Sorry if you didn't hear me clearly. Let me say it again."),
])
def test_a_guest_who_cannot_hear_her_is_answered(on, heard, line):
    """Review 7 Dec: "I can't hear you" is said TO her; her apology to it is not a "didn't catch" to noise."""
    g = _gate(0.04, heard)
    first = _t(line)
    assert g.push(first) == [first]


# ---- "didn't catch that" to quiet words ---------------------------------------------------------------------------

@pytest.mark.parametrize("rms,heard", [(0.038, "ผู้หญิง มั้ย"), (0.056, "อันนี้ไปไหน"), (0.044, " facility ")])
def test_didnt_catch_to_quiet_words_is_not_played(on, rms, heard):
    for line in (NOT_CAUGHT, "Sorry, I didn't quite catch that. Would you like to hear about the room types?"):
        g = _gate(rms, heard)
        assert g.push(_t(line)) == [], heard
        owed, dropped = g.close()
        assert owed == [] and dropped is not None and dropped["why"] == "not_caught", heard


def test_didnt_catch_off_it_plays(monkeypatch):
    monkeypatch.setattr(settings, "noise_reply_drop_refusals", True)
    assert settings.noise_reply_drop_not_caught is False
    g = _gate(0.038, "ผู้หญิง มั้ย")
    first = _t(NOT_CAUGHT)
    assert g.push(first) == [first]


def test_didnt_catch_to_quiet_words_that_asked_her_plays(on):
    g = _gate(0.04, "เอ็มม่า ผู้หญิงไหม")
    first = _t(NOT_CAUGHT)
    assert g.push(first) == [first]


def test_quiet_talk_still_gets_the_refusal_row_and_an_answer_still_plays(on):
    g = _gate(0.03, "พรุ่งนี้ต้องเอาเอกสารไปส่งที่ออฟฟิศก่อนเที่ยงนะ")
    assert g.push(_t(REFUSAL)) == []
    assert g.close()[1]["why"] == "refusal"
    g = _gate(0.03, "พรุ่งนี้ต้องเอาเอกสารไปส่งที่ออฟฟิศก่อนเที่ยงนะ")
    first = _t("ที่จอดรถของเราอยู่ชั้นใต้ดินค่ะ")
    assert g.push(first) == [first]


def test_through_the_provider_the_row_says_why(monkeypatch, on):
    from tests.test_noise_reply import _message, _provider, _run

    provider = _provider(monkeypatch)
    provider._noise_gate.segment(0.307)
    kinds, rows = _run(monkeypatch, provider, [
        _message(heard="องศา"),
        _message(text=REFUSAL, audio=b"\x01\x00" * 6000),
        _message(turn_complete=True)])
    assert "audio" not in kinds and "assistant_transcript" not in kinds
    dropped = [f for e, f in rows if e == "noise_reply_dropped"]
    assert len(dropped) == 1 and dropped[0]["why"] == "fragment_refusal" and dropped[0]["letters"] == 4


def test_robot_env_turns_them_on_beside_the_noise_gate():
    env = (pathlib.Path(__file__).resolve().parents[1] / "data" / "robot-server" / "robot.env").read_text("utf-8")
    lines = [line.strip() for line in env.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert "NOISE_REPLY_FRAGMENT_LETTERS=20" in lines
    assert "NOISE_REPLY_DROP_NOT_CAUGHT=true" in lines
    assert "NOISE_REPLY_NEAR_RMS=0.06" in lines, "both live inside the noise gate: on only with it"
