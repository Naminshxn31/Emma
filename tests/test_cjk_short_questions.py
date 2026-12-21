"""A short Chinese / Japanese / Korean QUESTION counts (review 26 Nov, finding 7). One CJK character carries about a word:
"多少钱？" (how much?), "有健身房吗？" (is there a gym?) are whole questions in 3-6 characters. Before, they said nothing to the
language memory (under MIN_LETTERS 8: the talk stayed English, every tool result said "answer in English") and read as
possible noise (NOISE_MAX_LETTERS 4: a quiet one had her reply dropped). Weighted x3 -- only in a question: the
recogniser's own short CJK on a quiet room ("我们走吧。" 24 Aug, "你好。" 24 Nov) has no question in it and changes nothing."""
from __future__ import annotations

import pytest

from app import talk_lang as tl
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NOISE_HOLD_BYTES, NoiseReplyGate
from tests.test_talk_lang import _talk


@pytest.fixture(autouse=True)
def _cjk_on(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "talk_cjk_questions", True)       # robot.env (conftest pins it off)


def test_not_a_question_because_a_particle_sits_inside_a_word():
    """Review 26 Nov: 까 inside "가까이" (closer) / "여기까지" (up to here), 几 in "几乎" (almost) are no questions."""
    for s in ("가까이 오세요.", "오늘은 여기까지입니다.", "几乎没有。", "我们走吧。"):
        assert not tl.cjk_question(s), s
    for s in ("有健身房吗？", "有健身房吗", "游泳池在哪里", "这个多少钱", "수영장 있나요", "어디예요", "プールはありますか"):
        assert tl.cjk_question(s), s


def test_off_is_as_before(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "talk_cjk_questions", False)
    assert not tl.cjk_question("多少钱？") and tl.weight("多少钱？") == tl.letters("多少钱？") and tl.detect("多少钱？") is None


def test_a_short_cjk_question_tells_the_language():
    assert [tl.detect(s) for s in ("多少钱？", "有健身房吗？", "游泳池在哪里？", "离海滩多远？", "수영장 어디예요?", "얼마예요?")] == [
        "zh", "zh", "zh", "zh", "ko", "ko"]


def test_short_cjk_that_asks_nothing_still_says_nothing():
    for s in ("我们走吧。", "你好。", "谢谢", "お疲れ。", "价格？", "好的"):
        assert tl.detect(s) is None, s


def test_the_reviews_chinese_guest_is_answered_in_chinese():
    """The review's probe: an English question, then four short Chinese ones -- the talk stayed English all the way."""
    _, seen = _talk("How much is the studio?", "游泳池在哪里？", "多少钱？", "离海滩多远？", "有健身房吗？")
    assert seen == ["en", "zh", "zh", "zh", "zh"]
    _, seen = _talk("How much is the studio?", "多少钱？", "有健身房吗？")      # 3 characters: two in a row
    assert seen == ["en", "en", "zh"]


def test_a_hallucinated_chinese_line_does_not_move_an_english_talk():
    _, seen = _talk("Where is the project?", "我们走吧。", "你好。", "Is there a pool?")
    assert seen == ["en"] * 4


def test_thai_and_latin_counts_are_as_before():
    for s in ("ใช่", "OK", "อาคารสูงเท่าไหร่", "Where is the project?", "Wie groß ist die Wohnung?"):
        assert tl.weight(s) == tl.letters(s), s


def _gate(rms, heard):
    g = NoiseReplyGate(0.06)
    g.segment(rms)
    g.heard(heard)
    return g


def test_a_quiet_short_cjk_question_gets_its_reply_a_quiet_cjk_sound_does_not():
    for heard in ("多少钱？", "价格？", "얼마예요?"):
        g = _gate(0.03, heard)
        first = ProviderEvent(kind="assistant_transcript", text="x")
        assert g.push(first) == [first], heard
    g = _gate(0.03, "对的。")
    assert g.push(ProviderEvent(kind="assistant_transcript", text="x")) == []
    assert g.push(ProviderEvent(kind="audio", audio=b"\x01\x00" * (NOISE_HOLD_BYTES // 2))) == []
    assert g.close()[1] is not None


# ---- the Event prompt: the venue's lights, curtains, screen and sound are the staff's (review 26 Nov, finding 6) -------

def test_the_event_prompt_says_the_venue_is_the_staffs_and_bans_tool_talk():
    from app import event_host
    from app.prompts import build_instructions

    block = event_host.event_block()
    assert event_host.VENUE_BY_STAFF in block
    rule = event_host.VENUE_BY_STAFF
    assert "ทีมงานเป็นคนควบคุม" in rule and "ห้ามบอกว่าทำแล้ว" in rule and "ห้ามพูดถึงเครื่องมือ" in rule
    # quoted fragments only: nothing she could say back as a whole answer (CLAUDE.md, 27 Oct)
    import re
    assert all(len(q) <= 20 for q in re.findall(r"'([^']*)'", rule))
    # the Event profile only: the sales room's prompt and the ceremony's are as they were
    condo = build_instructions("Embassy World", profile="condo", robot_face=True)
    ceremony = build_instructions("Embassy World", profile="ceremony", robot_face=True)
    assert rule not in condo and rule not in ceremony
    assert rule in build_instructions("Embassy World", profile="event", robot_face=True)
