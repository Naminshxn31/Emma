"""Card 2, the boss's 40-minute test on the robot (28 Nov 2026 22:20-22:56, owner: "ฟังจาก log แล้วเอามาแก้ทั้งหมดเลย ...
ทำให้ตอบไว เข้าใจคำถามมากกว่านี้"). The questions no line answers that got NO answer, and the answers to her own question
that got the wrong one. His words here are paraphrases (the log holds a guest's words; they stay out of the repo).

* an off-script question with her name: her live reply was held a second for nothing, and his next voice segment
  (asking again because she was silent) cancelled it upstream before a word was heard -- 3 of the day's 7;
* the decision that gave up because he went on wrote no row; the cut held reply wrote none either;
* after "what kind of view do you like?": a statement of his answer was only "listened to", an answer that names a
  view the script has a line for played nothing unless it was phrased as a request, and "the view of the common
  area" replayed the facilities overview;
* "Emma, turn it off." right after her lights-on line meant nothing (no light in it).
"""
from __future__ import annotations

import asyncio
import time
import types

import pytest

from app import ceremony, event_cues, event_order, turnlog
from app import ceremony_follow as follow
from app.config import settings
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_name_first import ORDER, named  # noqa: F401 -- fixture
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures


def _all_done(named, upto="s09_l02"):  # noqa: F811
    """Everything of the order up to `upto` done long ago, the order standing there (the robot that night: every
    question asked, the pointer at the staff's gate)."""
    for c in ORDER[:ORDER.index(upto) + 1]:
        named.marks[event_order._key(*named.where[c])] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = named.where[upto]


def _she_asked(cue, ago=2.0):
    """Her line `cue` was just said (event_cues `said_log`: when its audio was all pushed)."""
    event_cues.STATE["said_log"] = [{"id": cue, "at": time.monotonic() - ago}]


@pytest.fixture
def rows_of(monkeypatch):
    got = []
    real = turnlog.record

    def record(event, **fields):
        got.append((event, fields))
        return real(event, **fields)

    monkeypatch.setattr(turnlog, "record", record)
    return got


# ---- an off-script question: no second of hold on top of the closed segment ------------------------------------

def test_fast_decide_lets_her_answer_out_at_once(named, monkeypatch):  # noqa: F811
    """22:32:00 / 22:33:46: "off_script" a second after the decision, and her reply, held all that second, was cut by
    his next segment. With CEREMONY_FAST_DECIDE the VAD's closed segment is the breath: no wait on top."""
    monkeypatch.setattr(follow, "_fast", lambda: True)
    monkeypatch.setattr(follow, "OFF_SCRIPT_WAIT_S", 5.0)
    began = time.monotonic()
    assert named.said("Emma, what is your favourite colour?", gap=40) == []
    assert time.monotonic() - began < 1.5, "the off-script answer waited OFF_SCRIPT_WAIT_S on top of the closed segment"
    assert follow.STATE["may_answer"] is True and named.logos[-1] == "off_script"


def test_without_a_vad_gate_the_breath_is_still_waited_for(named, monkeypatch):  # noqa: F811
    monkeypatch.setattr(follow, "_fast", lambda: False)
    monkeypatch.setattr(follow, "OFF_SCRIPT_WAIT_S", 0.3)
    began = time.monotonic()
    assert named.said("Emma, what is your favourite colour?", gap=40) == []
    assert time.monotonic() - began >= 0.3 and follow.STATE["may_answer"] is True


def test_the_old_picture_comes_down_first_then_her_reply_goes_out(named, monkeypatch):  # noqa: F811
    """The decision is reached: the last story's picture is cleared while her reply is still held (a picture of THIS
    answer comes with its first words -- review 28 Nov night), then `pending` goes off, in the decision itself."""
    monkeypatch.setattr(follow, "_fast", lambda: True)
    seen = []

    async def clear():
        seen.append(follow.STATE["pending"])

    monkeypatch.setattr(ceremony, "_clear_adhoc_picture", clear)
    follow.STATE["pending"] = True
    named.said("Emma, what is your favourite colour?", gap=40)
    assert seen == [True] and follow.STATE["pending"] is False


def test_he_went_on_is_a_row_not_silence(named, monkeypatch, rows_of):  # noqa: F811
    monkeypatch.setattr(follow, "_fast", lambda: True)
    monkeypatch.setattr(follow, "POLL_S", 0.02)
    monkeypatch.setattr(follow, "OFF_SCRIPT_WAIT_S", 0.2)          # (the grace runs out: still talking)
    named.talking = True
    named.said("Emma, what is your favourite colour?", gap=40)
    assert follow.STATE["may_answer"] is False
    assert ("ceremony_follow", {"action": "off_script_later", "why": "talking"}) in rows_of


def test_a_segment_held_open_at_the_decision_still_gets_its_second(named, monkeypatch):  # noqa: F811
    """`_quiet` gave up on a segment noise held open (HOST_TALK_MAX_S): the old second of grace, for that path only --
    the segment closes inside it, she answers."""
    monkeypatch.setattr(follow, "_fast", lambda: True)
    monkeypatch.setattr(follow, "POLL_S", 0.02)
    monkeypatch.setattr(follow, "OFF_SCRIPT_WAIT_S", 1.0)
    talking = {"n": 0}

    def host_talking():
        talking["n"] += 1
        return talking["n"] <= 5                         # (open at the decision, closed ~0.1 s later)

    monkeypatch.setattr(follow, "_host_talking", host_talking)
    named.said("Emma, what is your favourite colour?", gap=40)
    assert follow.STATE["may_answer"] is True


# ---- the reply held for the decision and cut upstream: a row ---------------------------------------------------

def _cut_message():
    content = types.SimpleNamespace(interrupted=True, input_transcription=None, output_transcription=None,
                                    model_turn=None, turn_complete=False)
    return types.SimpleNamespace(session_resumption_update=None, go_away=None, usage_metadata=None,
                                 tool_call_cancellation=None, tool_call=None, server_content=content)


def test_a_held_reply_cut_before_a_word_was_played_leaves_a_row(monkeypatch):
    from tests.test_noise_reply import _message, _provider, _run

    provider = _provider(monkeypatch)
    provider._noise_gate.segment(0.03)
    kinds, rows = _run(monkeypatch, provider, [
        _message(heard="de"),
        _message(text="Sorry,", audio=b"\x01\x00" * 3000),          # held: 0.125 s, the noise rule still undecided
        _cut_message(),
        _message(turn_complete=True)])
    assert "audio" not in kinds
    cut = [f for e, f in rows if e == "reply_cut_unplayed"]
    assert cut == [{"audio_ms": 125, "state": "undecided"}], rows


def test_a_reply_already_heard_is_no_cut_row(monkeypatch):
    from tests.test_noise_reply import _message, _provider, _run

    provider = _provider(monkeypatch)
    provider._noise_gate.segment(0.03)
    kinds, rows = _run(monkeypatch, provider, [
        _message(heard="where is the parking"),
        _message(text="The parking is", audio=b"\x01\x00" * 3000),
        _cut_message(),
        _message(turn_complete=True)])
    assert "audio" in kinds and not [e for e, _f in rows if e == "reply_cut_unplayed"]


# ---- his answer to the question she just asked ----------------------------------------------------------------

def test_her_question_asked_again_and_answered_in_a_statement_plays_its_line(named):  # noqa: F811
    """22:50:31: s05_l03 replayed ("what kind of view do you like?"), his answer a statement -- neither a request nor
    short -- and s05_l06 (done 23 minutes before) played nothing."""
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("Okay Emma, I'm interested in a view of the ocean.", gap=3) == ["s05_l06"]


def test_the_same_statement_with_no_question_of_hers_open_is_no_ask_again(named):  # noqa: F811
    _all_done(named)
    _she_asked("s05_l03", ago=follow.REPLY_TO_HER_S + 30)
    assert named.said("Okay Emma, I'm interested in a view of the ocean.", gap=3) == []


def test_a_bare_answer_to_her_question_does_not_replay_another_line(named):  # noqa: F811
    """22:48:56: "Emma, the view of the common area." after her view question replayed the facilities overview
    (s04_l06's `means` "common areas"). It is his answer to her: she answers it live. (That exact phrasing is now also
    a `means_not` of s04_l06 in host.json -- the other agent's -- so this one names the facilities instead.)"""
    _all_done(named)
    _she_asked("s05_l03")
    for said in ("Emma, the view of the shared spaces.", "Emma, a view over the facilities."):
        assert named.said(said, gap=3) == [], said
        assert follow.STATE["may_answer"] is True and named.logos[-1] == "off_script"
        follow.STATE["live_at"] = 0.0                    # (her answer to the first never came out: the question is open)


def test_a_real_question_for_that_line_still_plays_it_after_her_question(named):  # noqa: F811
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("Emma, what facilities do we have?", gap=3) == ["s04_l06"]


def test_an_answer_no_line_has_is_answered_live_not_listened_to(named):  # noqa: F811
    """22:48:39: "Emma, the project's swimming pool view is good for me." -- `listening`, silence."""
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("Emma, the swimming pool view suits me fine.", gap=3) == []
    assert follow.STATE["may_answer"] is True and follow.STATE["last_eval"]["verdict"] in ("blocked", "nothing")


def test_one_live_answer_per_question_of_hers(named):  # noqa: F811
    """Once she answered his answer live, her question is answered: his next statement is listened to, as anywhere."""
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("Emma, the swimming pool view suits me fine.", gap=3) == []
    assert follow.STATE["may_answer"] is True
    follow.on_answer_words(follow.STATE["session"], "A pool view is a lovely choice.")   # (her answer, out)
    assert named.said("Emma, my wife agrees with me.", gap=3) == []
    assert follow.STATE["may_answer"] is False


def test_an_answer_cut_before_a_word_leaves_her_question_open(named):  # noqa: F811
    """(review 28 Nov night) the decision let her answer, but nothing of it came out (cut / dropped): his repeat of
    the answer is still an answer to her question, not silence."""
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("Emma, the swimming pool view suits me fine.", gap=3) == []
    assert named.said("Emma, I said the pool view suits me fine.", gap=3) == []
    assert follow.STATE["may_answer"] is True


@pytest.mark.parametrize("said", ["Emma, ladies and gentlemen are waiting for the next part.",
                                  "Emma, everyone here likes the pool view.",
                                  "Emma, ชอบ pool มากเลยครับ ตรงนี้สวยดี"])
def test_words_for_the_room_are_no_answer_to_her_question(named, said):  # noqa: F811
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said(said, gap=3) == []
    assert follow.STATE["may_answer"] is False, said


def test_with_no_question_of_hers_open_a_statement_is_still_only_listened_to(named):  # noqa: F811
    _all_done(named)
    assert named.said("Emma, the swimming pool view suits me fine.", gap=40) == []
    assert follow.STATE["may_answer"] is False


def test_a_thank_you_after_her_question_is_still_only_listened_to(named):  # noqa: F811
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("Thank you, Emma.", gap=3) == []
    assert follow.STATE["may_answer"] is False


def test_an_answer_without_her_name_is_still_not_answered_live(named):  # noqa: F811
    """(the owner's rule: no name, no live answer -- only the line her question leads to, `_reply_rules`)"""
    _all_done(named)
    _she_asked("s05_l03")
    assert named.said("The swimming pool view suits me fine.", gap=3) == []
    assert follow.STATE["may_answer"] is False


# ---- the same question again, asked again ------------------------------------------------------------------

def test_a_question_of_his_asked_again_gets_the_same_answer_again(named):  # noqa: F811
    """22:37:03 / 22:37:38: the location line had played on his question; he asked it again in other words 7-11 s
    after it ended -- `already`, silence ("ถามได้หลายๆ แบบ ... ได้คำตอบเดิม" was what they were testing)."""
    _all_done(named, "s02_l09")
    assert named.said("Emma, where can we find our project?", gap=40) == ["s03_l03"]
    assert named.said("Emma, so where is the project located?", gap=8) == ["s03_l03"]


def test_his_scripted_question_after_a_remark_played_it_is_still_the_answer_already(named):  # noqa: F811
    """What `already` is for (26 Nov): a remark of his played the line early, then his own question came."""
    _all_done(named, "s04_l03")
    assert named.said("Emma, the facilities are amazing, right?", gap=5) == ["s04_l06"]
    assert named.said("Emma, what about our facilities?", gap=5) == []
    assert follow.STATE["last_eval"]["verdict"] == "already"


def test_a_line_the_staff_pressed_is_the_answer_already(named):  # noqa: F811
    _all_done(named, "s03_l03")
    _she_asked("s03_l03", ago=1.0)                           # (pressed by hand: no question of his played it)
    assert named.said("Emma, where is the project located?", gap=5) == []
    assert follow.STATE["last_eval"]["verdict"] == "already"


def test_a_tag_remark_is_no_ask_again(named):  # noqa: F811
    _all_done(named, "s02_l09")
    assert named.said("Emma, where can we find our project?", gap=40) == ["s03_l03"]
    assert not follow._asks_for_it("Emma, the location is wonderful, isn't it?")
    assert not follow._asks_for_it("Emma, the video is very interesting, don't you think?")
    assert follow._asks_for_it("Emma, where is the project?")


@pytest.mark.parametrize("upto, first, again, cue", [
    ("s07_l02", "Emma, please turn off the lobby lights.", "Emma, can you turn off the lobby lights?", "s08_l06"),  # (s07_l07 out, 30 Nov)
    ("s05_l06", "Emma, please print the quotation.", "Emma, could you print the quotation?", "s05_l11"),
    ("s06_l05", "Emma, could you play the technology video?", "Emma, could you play the technology video?", "s07_l02"),
])
def test_a_line_that_switches_or_plays_something_is_not_asked_again(named, upto, first, again, cue):  # noqa: F811
    """(review 28 Nov night) the lights switched twice, the quotation printed twice, the film restarted."""
    _all_done(named, upto)
    assert named.said(first, gap=40) == [cue]
    assert named.said(again, gap=6) == []
    assert follow.STATE["last_eval"]["verdict"] == "already"


def test_only_the_last_play_counts_a_staff_press_since_is_already(named):  # noqa: F811
    """(review 28 Nov night) his question played the line minutes ago; staff pressed it again by hand just now -- his
    re-ask is the staff's line answered, not his question again."""
    _all_done(named, "s02_l09")
    assert named.said("Emma, where can we find our project?", gap=40) == ["s03_l03"]
    named.said("Ladies and gentlemen, welcome.", gap=200)
    named.marks[event_order._key(*named.where["s03_l03"])] = {"state": "done", "at": time.time()}   # (a new press)
    _she_asked("s03_l03", ago=1.0)
    assert named.said("Emma, where is the project located?", gap=5) == []
    assert follow.STATE["last_eval"]["verdict"] == "already"


# ---- "turn it off" right after her lights line ----------------------------------------------------------------

def _lights_back_on(named):  # noqa: F811
    _all_done(named, "s08_l10")
    _she_asked("s08_l10", ago=3.0)


def test_a_pronoun_order_after_her_lights_line_is_the_lights(named):  # noqa: F811
    """22:46:16, 15 s after "Turning the lobby lights on now.": "Emma, turn it off." -- nothing, asked again."""
    _lights_back_on(named)
    assert named.said("Emma, switch it off.", gap=3) == ["s08_l06"]


@pytest.mark.parametrize("said", [
    "Emma, switch it off later.", "Emma, don't switch it off.", "Emma, did you switch it off?", "Emma, switch it on.",
    # review 28 Nov night: these darkened the lobby (the same sentences naming the lights are held)
    "Emma, should we turn it off?", "Emma, should we switch them off?", "Emma, turn it off, or not?",
    "Emma, ask everyone to switch it off.", "Emma, ask the guests to turn it off.",
    "Emma, maybe turn it off?", "Emma, we can turn them off together.", "Emma, the guests turn it off.",
    "Emma, no, turn it off.", "Emma, wait, turn it off.", "Emma, turn it off. Just kidding.",
    "Emma, why not turn it off?", "Emma, shall we turn it off?", "Emma, should I turn it off?"])
def test_the_act_check_still_reads_that_order(named, said):  # noqa: F811
    _lights_back_on(named)
    assert named.said(said, gap=3) == [], said


@pytest.mark.parametrize("said", ["Emma, could you turn it off?", "Emma, please switch them off.",
                                  "Emma, turn it off please.", "Okay Emma, now switch it off."])
def test_the_plain_orders_still_play(named, said):  # noqa: F811
    _lights_back_on(named)
    assert named.said(said, gap=3) == ["s08_l06"], said


def test_a_told_sentence_before_her_name_does_not_hide_the_order(named):  # noqa: F811
    """(review 28 Nov night) `_since_call` joins the sentence before her name to a pronoun order: the order is read
    alone, as his last sentence."""
    _lights_back_on(named)
    assert named.said("Wow, everyone, look at our beautiful lobby.", "Emma, switch it off.", gap=3) == ["s08_l06"]


def test_should_opens_a_question(real_lines):  # noqa: F811
    from app import ceremony_call

    assert ceremony_call.is_question("should we turn off the lights")
    assert ceremony_call.act_refusal("Emma, should we switch off the lobby lights.",
                                     follow.lines()["s08_l06"]) == "question"


def test_no_act_line_of_hers_just_said_no_device(named):  # noqa: F811
    _all_done(named, "s08_l10")
    _she_asked("s08_l10", ago=follow.POINT_BACK_S + 30)
    assert named.said("Emma, switch it off.", gap=3) == []


# ---- second review (28 Nov night) ------------------------------------------------------------------------------

@pytest.fixture
def robotlike(named, monkeypatch):  # noqa: F811
    """Every script line servable, as on the robot: under the test fixtures s04_l06 is not (a number sourced from the
    gitignored report), so its own closing question never opened her question's window here."""
    from app import event_script

    every = {c["id"]: c for c in event_script.cues()}
    monkeypatch.setattr(event_script, "servable", lambda *a, **k: every)
    return named


def _step_of(cue):
    return next(((sc["n"], st["i"]) for sc in event_order._scenes() for st in sc["steps"] if st.get("cue") == cue))


@pytest.mark.parametrize("parts", [
    ("Emma, the screen is too bright. Turn it off.",), ("Emma, the music. Turn it off.",),
    ("Emma, this video. Switch it off.",), ("Emma, the projector. Can you turn it off?",),
    ("Emma, the microphone is too loud.", "Turn it off please."), ("Emma, the sound is too loud. Turn it off.",)])
def test_it_named_before_the_order_is_not_her_lights(named, parts):  # noqa: F811
    """N1: what "it" is was said before the order -- the screen, the music, a video -- and the lobby went dark."""
    _lights_back_on(named)
    assert named.said(*parts, gap=2) == [], parts


@pytest.mark.parametrize("upto", ["s08_l06", "s08_l10"])
def test_it_named_before_the_order_is_not_her_lights_on_either(named, upto):  # noqa: F811
    """The mirror, after her lights-off line: with lights-on still to come (its `means_next` reads "put it on" -- the
    robot's code too) and with it done (the pointed order)."""
    _all_done(named, upto)
    _she_asked("s08_l06", ago=3.0)
    assert named.said("Emma, the video. Put it on.", gap=2) == []
    # (no other thing named: her lights -- said later than the join window, `_since_call` CALL_AFTER_S: right after
    # "the video" sentence it is joined to it, and held)
    assert named.said("Emma, put it on.", gap=follow.CALL_AFTER_S + 4) == ["s08_l10"]


def test_the_lights_named_before_the_order_are_hers(named):  # noqa: F811
    _lights_back_on(named)
    assert named.said("Emma, the lobby lights. Turn them off.", gap=2) == ["s08_l06"]


@pytest.mark.parametrize("ago", [22.0, 28.0])
def test_it_never_re_fires_the_act_line_she_just_said(named, ago):  # noqa: F811
    """N4: `_just_played` frees a line 20 s after its end, POINT_BACK_S is 30: "turn it off" after her lights-off line
    re-sent OFF."""
    _all_done(named, "s08_l06")
    _she_asked("s08_l06", ago=ago)
    assert named.said("Emma, turn it off.", gap=0.1) == []


def test_a_re_ask_after_her_next_line_is_no_replay(robotlike):
    """N2: the sea view line, then her quotation question -- the sea view asked again is not replayed (her last line
    is another one)."""
    named = robotlike
    _all_done(named, "s05_l03")
    _she_asked("s05_l03", ago=3.0)
    assert named.said("Emma, I would like a room with a sea view.", gap=3) == ["s05_l06"]
    event_cues.STATE["said_log"] = event_cues.STATE["said_log"] + [{"id": "s05_l08", "at": time.monotonic()}]
    named.marks[event_order._key(*_step_of("s05_l08"))] = {"state": "done", "at": time.time()}
    event_order.STATE["last"] = _step_of("s05_l08")
    assert named.said("Emma, can I have the sea view room, please?", gap=4) == []


def test_her_quotation_question_answered_with_the_unit_named_is_the_quotation(robotlike):
    """The answer to "would you like me to prepare a quotation?" that names the unit: the quotation, not the sea view
    line again (the longer 'sea view' of the line before is what the quotation is for)."""
    named = robotlike
    _all_done(named, "s05_l03")
    _she_asked("s05_l03", ago=3.0)
    assert named.said("Emma, I would like a room with a sea view.", gap=3) == ["s05_l06"]
    event_cues.STATE["said_log"] = event_cues.STATE["said_log"] + [{"id": "s05_l08", "at": time.monotonic()}]
    named.marks[event_order._key(*_step_of("s05_l08"))] = {"state": "done", "at": time.time()}
    event_order.STATE["last"] = _step_of("s05_l08")
    assert named.said("Emma, yes, I'd like the quotation for the sea view room.", gap=4) == ["s05_l11"]


@pytest.mark.parametrize("again", ["Emma, so what can you help us with?", "Emma, how can you help us?"])
def test_a_re_ask_before_her_continuation_is_no_replay(named, again):  # noqa: F811
    """N2: card 2 by hand, his question played the greeting; her continuation (s02_l05) is next -- a re-ask in that
    second played the greeting twice."""
    assert named.said("Emma, how can you help us?", gap=3) == ["s02_l03"]
    assert follow.pointer()["kind"] == "continues"
    assert named.said(again, gap=3) == []


def test_a_re_ask_after_her_own_question_is_no_replay(robotlike):
    """N2: after s04_l06's own closing question, "can you tell me more about the facilities?" replayed 20 s."""
    named = robotlike
    _all_done(named, "s04_l03")
    assert named.said("Emma, what facilities do we have?", gap=40) == ["s04_l06"]
    assert named.said("Emma, can you tell me more about the facilities?", gap=6) == []


@pytest.mark.parametrize("said", ["Emma, that's a good question.", "Emma, hmm, let me think about it.",
                                  "Emma, I'm not sure yet.", "Emma, interesting question, let me see."])
@pytest.mark.parametrize("asked", ["s04_l06", "s05_l03"])
def test_thinking_aloud_is_no_answer_to_her_question(robotlike, said, asked):
    """N3: fillers got a live answer at once."""
    named = robotlike
    _all_done(named, asked)
    _she_asked(asked, ago=3.0)
    assert named.said(said, gap=3) == []
    assert follow.STATE["may_answer"] is False, said


def test_after_her_own_facilities_question_a_real_answer_is_answered_live(robotlike):
    named = robotlike
    _all_done(named, "s04_l06")
    _she_asked("s04_l06", ago=3.0)
    assert named.said("Emma, the pool, of course.", gap=3) == []
    assert follow.STATE["may_answer"] is True


def test_a_re_ask_after_another_line_of_hers_is_no_replay(named):  # noqa: F811
    """N2: only while the line is her LAST one -- the location, then the unit count, then the location again within
    seconds: the conversation moved on, `already`."""
    _all_done(named, "s02_l09")
    assert named.said("Emma, where can we find our project?", gap=40) == ["s03_l03"]
    assert named.said("Emma, how many units do we have?", gap=3) == ["s04_l03"]
    assert named.said("Emma, so where is the project located?", gap=3) == []


def test_print_it_after_her_quotation_question_is_the_quotation(robotlike):
    """Her question named the thing ("would you like me to prepare a quotation?"): his "it" is hers, whatever he said
    before it (round-2 fix must not hold it)."""
    named = robotlike
    _all_done(named, "s05_l06")
    named.marks[event_order._key(*_step_of("s05_l08"))] = {"state": "done", "at": time.time()}
    event_order.STATE["last"] = _step_of("s05_l08")
    _she_asked("s05_l08", ago=3.0)
    assert named.said("Emma, my wife will like this. Yes, print it please.", gap=3) == ["s05_l11"]


def test_the_last_sentence_after_an_order_is_not_the_order(named):  # noqa: F811
    """(act guard test) "... play the technology video for everyone. I think you will love it." -- its last sentence
    has an "it" and no order: the order is the sentence with the video in it."""
    _all_done(named, "s06_l05")
    said = ("Thank you all for your wonderful patience tonight. Now, Emma, please play the technology video for "
            "everyone. I think you will love it.")
    assert named.said(said, gap=40) == ["s07_l02"]
