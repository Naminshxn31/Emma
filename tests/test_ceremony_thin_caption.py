"""A caption that covers too little of its voice is not the host's (owner 25 Nov 2026 22:58: "ตอนนั้นไม่มีใครพูดอังกฤษ").

Rehearsal 25 Nov 22:57-22:58, robot log: the staff talked Thai by the robot; 6.5 s of it came back captioned "Emma", then
"What can you do?" -- her name and a scripted question, and s02_l03 played to a room where nobody spoke English. That
evening's English captions: his real ones at 3.3-18 letters per second of voice, the made-up ones from long Thai talk at
0.2-1.0. A caption of >= 3 s of voice under 1.5 letters/s is not his: not a call of her name, not his words.

Review 25 Nov (before shipping): returning when the newest caption was thin lost his real question (the thin caption had
cancelled its decision), and pairing a caption with "the latest segment that started before it" gave a real lone "Emma?"
to the room's talk after it -- the pre-roll backdates a segment's start. Now: dropped at arrival when its segment has
closed, every closed segment it may be from is measured (the shortest counts), and what is left is decided on."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app import ceremony_follow as follow
from app.config import settings
from app.vad_gate import VadGate
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_name_first import named  # noqa: F401 -- fixture
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures
from tests.test_vad_gate import CHUNK, ScriptedDetector


def _gate(spans, *, in_speech=False, opened=0.0, t0=None, quiet=0.0):
    """spans: (start incl. pre-roll, really opened, closed, trailing quiet); the open segment: opened / t0 / quiet."""
    return SimpleNamespace(spans=list(spans), in_speech=in_speech, _seg_open=opened,
                           _seg_t0=opened if t0 is None else t0, _focus_quiet_s=quiet, _preroll_max=0, _rate=16000)


@pytest.fixture
def on_gate(monkeypatch):
    def put(gate):
        monkeypatch.setitem(follow.STATE, "session", SimpleNamespace(provider=SimpleNamespace(_vad_gate=gate)))
    monkeypatch.setattr(settings, "vad_silence_ms", 500)
    monkeypatch.setitem(follow.STATE, "thin_seen", [])
    return put


# ---- the measure --------------------------------------------------------------------------

@pytest.mark.parametrize("text,voiced,thin", [
    ("Emma", 6.5, True), ("Khun Miki", 22.4, True), ("Hello Emma.", 12.1, True), ("Wi-Fi", 24.2, True),
    ("Emma", 0.6, False), ("Emma", 1.9, False),                                         # a short call: his however few letters
    ("Emma, where is our project location?", 2.7, False), ("Emma, what about our facilities?", 8.5, False),
    ("What can you do?", 2.1, False),                                                   # what this does NOT catch
    ("Emma", None, False)])                                                             # unknown = his
def test_letters_per_second_of_voice(monkeypatch, text, voiced, thin):
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    assert follow.thin_caption(text, voiced) is thin


def test_only_in_the_english_only_ceremony(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_english_only", False)
    assert follow.thin_caption("Emma", 6.5) is False


def test_the_voice_of_a_caption_is_its_own_segment(on_gate):
    on_gate(_gate([(100.0, 100.3, 103.0, 0.5), (110.0, 110.3, 118.0, 1.5), (120.0, 120.2, 122.6, 0.5)]))
    assert follow._voiced_s(110.4) == pytest.approx(6.5)                  # the 6.5 s one, not the one after it
    assert follow._voiced_s(120.2) == pytest.approx(2.1)                  # (the 6.5 s one closed 2.2 s before: the shorter counts)
    assert follow._voiced_s(99.0) is None                                 # before every segment it knows: unknown
    assert follow._voiced_s(128.0) is None                                # long after its segment closed: unknown


def test_a_real_name_landing_after_the_next_segment_opened_is_not_given_to_it(on_gate):
    # "Emma?" (2 s of voice) closed at 102.0; the room's talk opened at 102.8 with 1 s of pre-roll (start 101.8) and ran
    # 5.4 s; the caption's first words arrived at 103.0. The newest segment that started before it is the room's.
    on_gate(_gate([(99.5, 100.0, 102.0, 0.5), (101.8, 102.8, 108.2, 0.5)]))
    assert follow._voiced_s(103.0) == pytest.approx(2.0)
    assert follow.thin_caption("Emma?", follow._voiced_s(103.0)) is False


def test_a_segment_still_open_counts_its_voice_so_far(on_gate):
    # review 25 Nov: "unknown" kept a made-up "Emma" as a call at its own decision whenever the room talked on past it
    on_gate(_gate([(90.0, 90.3, 95.0, 0.5)], in_speech=True, opened=109.0, t0=108.5, quiet=0.5))
    assert follow._voiced_s(109.5, now=114.0) == pytest.approx(5.0)       # 5.5 s so far, its quiet so far taken off
    assert follow._voiced_s(109.5, now=110.0) == pytest.approx(1.0)       # too young to judge (under 3 s)
    assert follow._voiced_s(95.5, now=114.0) == pytest.approx(4.5)        # a caption from before it opened: its own


def test_a_short_noise_long_before_does_not_rescue_a_made_up_name(on_gate, monkeypatch):
    # review 25 Nov: a 0.5 s "ครับ" closed at 100, the room's Thai opened at 101 and ran to 108, "Emma" came at 103:
    # with any segment of the last 5 s counted, the "ครับ" made it never thin
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    on_gate(_gate([(98.8, 99.0, 100.0, 0.5), (100.0, 101.0, 108.0, 0.5)]))
    assert follow.thin_caption("Emma", follow._voiced_s(103.0)) is True


def test_the_ceremony_calls_own_closing_quiet_is_taken_off(on_gate, monkeypatch):
    # robot.env: the ceremony call closes after 1500 ms of quiet, not VAD_SILENCE_MS -- a real "Emma" with 2 s of voice
    # and no focus quiet recorded must not read as 3 s (4 letters / 3 s = 1.33: under the bar)
    for key, value in (("ceremony_live_end_silence_ms", 1500), ("ceremony_follow_host", True),
                       ("ceremony_follow_cues", True), ("ceremony_script_show_only", True)):
        monkeypatch.setattr(settings, key, value)
    on_gate(_gate([(100.0, 100.2, 103.5, 0.0)]))
    assert follow._voiced_s(100.5) == pytest.approx(2.0)
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    assert follow.thin_caption("Emma", follow._voiced_s(100.5)) is False


def test_no_gate_is_unknown(monkeypatch):
    monkeypatch.setitem(follow.STATE, "session", None)
    assert follow._voiced_s(1.0) is None


# ---- the gate keeps the spans ---------------------------------------------------------------

def test_the_gate_records_each_closed_segment():
    gate = VadGate(ScriptedDetector([True, True, False, True, False]), prefix_padding_ms=0)
    for _ in range(5):
        gate.feed(CHUNK)
    assert len(gate.spans) == 2
    (s0, o0, e0, q0), (s1, o1, e1, _q1) = gate.spans
    assert s0 <= o0 <= e0 <= s1 <= o1 <= e1 and q0 >= 0.0


# ---- the rehearsal, replayed --------------------------------------------------------------

def _rehearsal(named, on_gate):
    """22:57:46 "Emma" (2 s of voice), 22:57:57 "Emma" (6.5 s of Thai), 22:58:04 "What can you do?" (2.1 s) -- each
    caption arriving as its segment closed."""
    t1, t2, t3 = named.now + 3.0, named.now + 14.0, named.now + 21.0
    on_gate(_gate([(t1 - 2.5, t1 - 2.3, t1, 0.5), (t2 - 8.0, t2 - 7.8, t2, 1.5), (t3 - 2.6, t3 - 2.4, t3, 0.5)]))
    return named.said("Emma", gap=3.0) + named.said("Emma", gap=11.0) + named.said("What can you do?", gap=7.0)


def test_the_room_talk_captioned_her_name_does_not_call_her(named, on_gate, monkeypatch):
    rec = []
    monkeypatch.setattr(follow.turnlog, "record", lambda ev, **kw: rec.append((ev, kw)))
    assert _rehearsal(named, on_gate) == []
    assert follow.STATE["last_eval"]["verdict"] == "not_called"
    thin = [kw for ev, kw in rec if kw.get("action") == "thin"]
    assert thin == [{"action": "thin", "letters": 4, "voiced_s": 6.5}]                 # numbers only, never the words


def test_without_the_check_the_same_words_played_the_greeting(named, on_gate, monkeypatch):
    # the replay is the evening's: with the check off s02_l03 plays, as it did at 22:58:05
    monkeypatch.setattr(follow, "COVER_MIN_CPS", 0.0)
    assert _rehearsal(named, on_gate) == ["s02_l03"]


def test_his_real_question_still_plays(named, on_gate):
    t = named.now + 3.0
    on_gate(_gate([(t - 3.9, t - 3.7, t, 0.5)]))                                        # 3.4 s of voice, 30 letters
    assert named.said("Emma, where is our project located?", gap=3.0) == ["s03_l03"]


def test_a_long_real_question_with_pauses_still_plays(named, on_gate):
    t = named.now + 3.0
    on_gate(_gate([(t - 9.0, t - 8.8, t, 0.5)]))                                        # 8.5 s, 28 letters (18:52:31)
    assert named.said("Emma, what about our facilities?", gap=3.0) == ["s04_l06"]


def test_a_thin_caption_after_his_question_does_not_lose_the_question(named, on_gate):
    # review 25 Nov: his question's decision was cancelled by the room's next caption; that caption is thin -- what is
    # left (his question) must still be decided on, not dropped with it
    t, n = named.now + 3.0, named.now + 6.0
    on_gate(_gate([(t - 3.9, t - 3.7, t, 0.5), (n - 7.0, t + 0.4, n, 1.0)]))           # the room's talk: 6 s, "Okay."
    for key, text in ((t, "Emma, where is our project located?"), (n, "Okay.")):
        follow.STATE["utt"][key] = text
        follow._note_call(key, text, key + 0.5)
    asyncio.run(follow._decide_inner())
    assert named.pressed == ["s03_l03"]


def test_a_question_already_decided_is_not_decided_again_after_a_thin_caption(named, on_gate):
    # review 25 Nov: his question's press was held, the staff pressed its line by hand, the room's talk came in -- the
    # thin drop must not decide his question a second time and play the line again
    t, n = named.now + 3.0, named.now + 6.0
    on_gate(_gate([(t - 3.9, t - 3.7, t, 0.5), (n - 7.0, t + 0.4, n, 1.0)]))
    for key, text in ((t, "Emma, where is our project located?"), (n, "Okay.")):
        follow.STATE["utt"][key] = text
        follow._note_call(key, text, key + 0.5)
    follow.STATE["decided_at"] = t                                                    # its decision reached a verdict
    follow.STATE["decided_letters"] = follow._letters("Emma, where is our project located?")
    asyncio.run(follow._decide_inner())
    assert named.pressed == []


def test_his_words_grown_since_their_verdict_are_decided_again(named, on_gate):
    # review round 3: "Emma, where is our project" decided at the talk cap (listening), the rest arrived under the same
    # key, the room's caption cancelled its timer -- the whole question must still be decided
    t, n = named.now + 3.0, named.now + 6.0
    on_gate(_gate([(t - 3.9, t - 3.7, t, 0.5), (n - 7.0, t + 0.4, n, 1.0)]))
    follow.STATE["decided_at"], follow.STATE["decided_letters"] = t, follow._letters("Emma, where is our project")
    for key, text in ((t, "Emma, where is our project located?"), (n, "Okay.")):
        follow.STATE["utt"][key] = text
        follow._note_call(key, text, key + 0.5)
    asyncio.run(follow._decide_inner())
    assert named.pressed == ["s03_l03"]


def test_each_decision_records_its_own_verdict(monkeypatch):
    # review round 3: one shared slot -- a decision held 20 s at the gates popped the slot of the one after it
    monkeypatch.setitem(follow.STATE, "utt", {})
    started, release = asyncio.Event, None

    async def scenario():
        gate = asyncio.Event()

        async def inner(mine=None):
            stamp = max(follow.STATE["utt"])
            mine["stamp"], mine["letters"] = stamp, 10
            if stamp == 1.0:
                await gate.wait()                       # A: held at the gates

        monkeypatch.setattr(follow, "_decide_inner", inner)
        follow.STATE["utt"][1.0] = "x"
        a = asyncio.create_task(follow._decide())
        await asyncio.sleep(0)
        follow.STATE["utt"][2.0] = "y"
        await follow._decide()                          # B on 2.0 ends first: its own verdict
        assert follow.STATE["decided_at"] == 2.0
        gate.set()
        await a                                         # A ends later, newer words came: not recorded, B's stays
        assert follow.STATE["decided_at"] == 2.0

    asyncio.run(scenario())


def test_a_made_up_name_while_the_room_talks_on_is_not_a_call(named, on_gate):
    # review 25 Nov: "Where is our project located?" (no name: not called), then the staff's Thai, "Emma" captioned 1 s
    # into it -- still talking at its decision. Kept as a call, her name joined his question (CALL_AFTER_S) and s03_l03
    # played.
    base = time.monotonic() - 10.0
    named.now = base
    on_gate(_gate([(base + 0.3, base + 0.5, base + 3.0, 0.5)]))
    assert named.said("Where is our project located?", gap=3.0) == []
    n = base + 7.0
    on_gate(_gate([(base + 0.3, base + 0.5, base + 3.0, 0.5)], in_speech=True, opened=base + 6.0))   # 4 s so far
    follow.STATE["utt"][n] = "Emma"
    follow._note_call(n, "Emma", n + 0.5)
    asyncio.run(follow._decide_inner())
    assert named.pressed == [] and n not in follow.STATE["hist"]


def test_a_thin_call_pushed_out_of_his_words_does_not_call_her(named, on_gate):
    # the words buffer keeps 3 utterances, the calls 85 s: a thin "Emma" no longer in his words was still a call
    t, q = named.now + 3.0, named.now + 9.0
    on_gate(_gate([(t - 8.0, t - 7.8, t, 1.5), (q - 2.6, q - 2.4, q, 0.5)]))
    follow._note_call(t, "Emma", t + 0.5)                                              # in the calls, not in his words
    follow.STATE["utt"][q] = "What can you do?"
    follow._note_call(q, "What can you do?", q + 0.5)
    asyncio.run(follow._decide_inner())
    assert named.pressed == [] and t not in follow.STATE["hist"]


def test_a_thin_caption_on_arrival_changes_nothing(on_gate, monkeypatch):
    # dropped where it arrives: no words kept, no call noted, and the decision waiting on his words not cancelled
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    monkeypatch.setattr(follow, "wants_words", lambda session: True)
    monkeypatch.setitem(follow.STATE, "utt", {})
    monkeypatch.setitem(follow.STATE, "hist", {})
    monkeypatch.setitem(follow.STATE, "spent", 0.0)
    cancelled = []
    monkeypatch.setitem(follow.STATE, "timer", SimpleNamespace(cancel=lambda: cancelled.append(1)))
    on_gate(_gate([(100.0, 100.2, 108.0, 1.5)]))
    rec = []
    monkeypatch.setattr(follow.turnlog, "record", lambda ev, **kw: rec.append(kw))
    monkeypatch.setitem(follow.STATE, "thin_pending", {})
    follow.on_host_words(follow.STATE["session"], SimpleNamespace(text="Emma", at=107.5))
    assert follow.STATE["utt"] == {} and follow.STATE["hist"] == {} and cancelled == []
    # logged only once no more of it came (review 25 Nov: a real question's first chunk "Emma," is dropped like this,
    # then kept on its next chunk -- it must not be counted among the room's)
    assert rec == []
    follow._flush_thin(time.monotonic() + follow.THIN_LOG_AFTER_S)
    assert rec == [{"action": "thin", "letters": 4, "voiced_s": 6.5}]


def test_a_real_question_whose_first_chunk_was_thin_is_not_logged(on_gate, monkeypatch):
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    monkeypatch.setattr(follow, "wants_words", lambda session: True)
    for key, value in (("utt", {}), ("hist", {}), ("spent", 0.0), ("timer", None), ("thin_pending", {})):
        monkeypatch.setitem(follow.STATE, key, value)
    monkeypatch.setattr(follow, "_decide_sync", lambda: None)
    b = time.monotonic() - 6.0
    on_gate(_gate([(b, b + 0.2, b + 5.0, 0.5)]))                                        # 4.5 s of his voice
    rec = []
    monkeypatch.setattr(follow.turnlog, "record", lambda ev, **kw: rec.append(kw))
    session = follow.STATE["session"]
    at = b + 5.5
    follow.on_host_words(session, SimpleNamespace(text="Emma,", at=at))                 # 5 letters / 4.5 s: thin so far
    follow.on_host_words(session, SimpleNamespace(text="Emma, where is our project located?", at=at))
    timer = follow.STATE["timer"]
    if timer is not None:
        timer.cancel()
    follow._flush_thin(time.monotonic() + follow.THIN_LOG_AFTER_S)
    assert at in follow.STATE["utt"] and [kw for kw in rec if kw.get("action") == "thin"] == []


# ---- 26 Nov, the noise test: only a SHORT caption over a long voice is the room's ----------------------------------

@pytest.mark.parametrize("text,voiced,thin", [
    ("Emma, where is our project located? And how many units?", 50.0, False),   # babble held the segment to the valve
    ("Emma?", 3.5, False),                                                      # a lone call, somebody talking after it
    ("Emma", 6.5, True), ("Khun Miki", 22.4, True), ("Hello Emma.", 12.1, True),  # the rehearsal's made-up ones
    ("WiFi WiFi", 11.2, True)])
def test_only_a_short_caption_can_be_thin(monkeypatch, text, voiced, thin):
    monkeypatch.setattr(settings, "ceremony_english_only", True)
    assert follow.thin_caption(text, voiced) is thin
    assert follow.COVER_MAX_LETTERS == 12 and follow.COVER_MIN_VOICED_S == 4.0
