"""Thai words get no reply anywhere in the English-only opening ceremony (owner 25 Nov 2026 ~20:30, "ไม่ฟังภาษาไทย",
after "ไป ต่อ เกิน ไป แล้ว" heard during card 1's walk cut the card). Before: only card 2's answer-all window dropped a
Thai caption (`_ceremony_thai_ignored`); her name's own rule came first and its spellings include the Thai "เอ็มม่า"
(HER_NAME_ONLY) -- so in the rest of the ceremony a Thai caption with her name, or one inside the name's 30 s window,
got her reply. Now `_ceremony_english_any` (CEREMONY_ENGLISH_ONLY + the ceremony app's call) drops it first."""
import pytest

from app.config import settings
from app.providers import transcript_filter as tf
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NoiseReplyGate


@pytest.fixture
def ceremony(monkeypatch):
    from app import event_host

    on = {"v": True}
    monkeypatch.setattr(event_host, "ceremony_now", lambda: on["v"])
    monkeypatch.setattr(tf, "_ceremony_answers_all", lambda: False)        # card 1's walk: not card 2's window
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    return on


def _gate():
    # the ceremony's gate as the provider builds it: her name only (card 2 not answering all), nothing cue-only
    return NoiseReplyGate(0.06, named_only=lambda: True, cue_only=lambda: False, follow_hold=lambda: None)


def _reply(g, heard, said="Sure, Khun Miki."):
    g.segment(0.08)
    g.heard(heard)
    return g.push(ProviderEvent(kind="assistant_transcript", text=said))


def test_a_thai_caption_with_her_thai_name_gets_no_reply_in_the_ceremony(ceremony):
    g = _gate()
    assert _reply(g, "เอ็มม่า ไป ต่อ เกิน ไป แล้ว") == []
    assert g.close()[1]["why"] == "thai_ignored"


def test_a_thai_caption_inside_her_names_window_gets_no_reply(ceremony):
    g = _gate()
    assert _reply(g, "Emma, where is our project located?") != []          # English with her name: hers
    g.close()
    assert g.named_recently()
    assert _reply(g, "ไป ต่อ เกิน ไป แล้ว") == []                           # the window does not carry Thai
    assert g.close()[1]["why"] == "thai_ignored"


def test_english_still_works_and_mixed_words_are_his(ceremony):
    assert _reply(_gate(), "Emma, how can you help us?") != []
    assert _reply(_gate(), "Emma, QR Code อยู่ไหน") != []                     # any Latin letter: his, as before


def test_outside_the_ceremony_or_with_the_switch_off_nothing_changes(ceremony, monkeypatch):
    ceremony["v"] = False                                                   # the sales robot, the event app
    assert _reply(_gate(), "เอ็มม่า ไป ต่อ เกิน ไป แล้ว") != []
    ceremony["v"] = True
    monkeypatch.setattr(settings, "ceremony_english_only", False)
    assert _reply(_gate(), "เอ็มม่า ไป ต่อ เกิน ไป แล้ว") != []


def test_her_reply_in_thai_is_dropped_in_the_whole_ceremony(ceremony):
    g = _gate()
    assert _reply(g, "Emma, can you speak Thai?", said="ได้ค่ะ เอ็มม่าพูดภาษาไทยได้ค่ะ") == []
    assert g.close()[1]["why"] == "thai_reply"


def test_a_script_line_recited_as_a_live_reply_is_dropped(ceremony):
    # rehearsal 25 Nov 22:53:03: a bare "Khun Miki" inside the window her thank-you line opened got her live
    # «Hello, Khun Miki, and hello, everyone. I'm Emma…» -- the greeting card 2's opener replaced
    g = _gate()
    g.mark_named(0.0)
    assert _reply(g, "Khun Miki", said="«Hello, Khun Miki, and hello, everyone. I'm Emma.") == []
    assert g.close()[1]["why"] == "recited_line"
    assert _reply(_gate(), "Emma, where is our project located?", said="Our project is in Jomtien.") != []   # a live answer: hers


def test_outside_the_ceremony_a_quoted_reply_is_left_alone(ceremony):
    ceremony["v"] = False
    assert _reply(_gate(), "Emma, say hello", said="«Hello everyone!»") != []
