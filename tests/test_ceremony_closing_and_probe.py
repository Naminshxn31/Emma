"""Card 2 to card 6 checked end to end (26 Nov 2026, the night before the full rehearsal: "ถึงวันจริงสามารถรันทุกอย่างได้เองและดี").

* The thank-you (s10_l05, card 4) closes the talk: rehearsal 25 Nov 22:52-22:58 it was pressed and follow stayed on --
  a live reply to the staff's Thai talk held card 3's walk ("arm_not_rest") and a made-up "Emma" + "What can you do?"
  played her greeting after her goodbye. Follow now pauses there (`ceremony_follow.closing_at`); staff can resume.
* A paraphrase set written blind to host.json's patterns (scratch `blind_set.json`, 180 questions with her name + 106
  sentences that must not play a line) found six wrong ones -- each pinned below with its neighbour that must still play.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from app import ceremony_call as call_, ceremony_follow as follow, event_order
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixture
from tests.test_ceremony_name_first import ORDER, named  # noqa: F401 -- fixture
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures


def _all_said(named):                                                    # noqa: F811
    """Every host line of card 2 played long ago (the order stands at card 3's walk, before the thank-you)."""
    for cue in ORDER:
        named.marks[event_order._key(*named.where[cue])] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = named.where["s09_l02"]


def _thanks_at() -> tuple[int, int]:
    """(n, i) of the thank-you (s10_l05) in the real order -- read, not pinned: (10, 2) until 30 Nov, (10, 0) since card 3
    went (owner "การ์ด 3 จะไม่มีเดินแล้ว")."""
    return next((sc["n"], st["i"]) for sc in event_order._scenes() for st in sc["steps"] if st.get("cue") == "s10_l05")


def _thanks(named, at=None):                                             # noqa: F811
    """Staff press the thank-you card: the order's last cue."""
    named.marks[event_order._key(*_thanks_at())] = {"state": "done", "at": at or time.time()}


# ---- the thank-you closes the talk ---------------------------------------------------------------

def test_the_closing_line_is_the_orders_last_cue(named):                 # noqa: F811
    assert follow.closing_at() is None
    named.marks[event_order._key(*_thanks_at())] = {"state": "running", "at": 123.0}
    assert follow.closing_at() == 123.0
    assert [st.get("cue") for sc in event_order._scenes() for st in sc["steps"] if st.get("do") == "cue"][-1] == "s10_l05"


def test_before_the_thank_you_a_question_asked_again_still_plays(named):  # noqa: F811
    """(24 Nov 16:46, "พอกลับมาถามซ้ำโมชั่นก็ไม่เปลี่ยน": after the story video the order stands at the walk -- asked again
    still plays. Only the thank-you ends it.)"""
    _all_said(named)
    assert named.said("Emma, how can you help us?", gap=40) == ["s02_l03"]


def test_after_the_thank_you_nothing_plays_and_nothing_is_answered(named):  # noqa: F811
    _all_said(named)
    _thanks(named)
    for text in ("Emma, how can you help us?", "Emma, where is our project located?", "Emma, what time is it?",
                 "You are so smart, Emma."):
        assert named.said(text, gap=40) == [], text
        assert follow.STATE["may_answer"] is False
        assert follow.STATE["last_eval"]["verdict"] == "closed"


def test_the_rehearsal_of_25_nov_2257_thank_you_pressed_with_no_q_and_a(named):  # noqa: F811
    """Card 2 began, staff pressed the thank-you at once, then the room's Thai was captioned "Emma" and, 7 s later,
    "What can you do?": s02_l03 played. Now nothing does -- whatever the captions' rate of letters."""
    _thanks(named)
    assert named.said("Emma", "What can you do?", gap=7) == []


def test_the_keeper_pauses_follow_at_the_thank_you_and_staff_may_talk_on(named):  # noqa: F811
    _thanks(named, at=time.time() - 1)
    asyncio.run(follow._tick())
    assert follow.STATE["paused"] == "closing" and follow.PAUSED_TH["closing"]
    assert follow.resume("page") is True                                   # pressed by mistake: "กลับมาโหมดสด"
    asyncio.run(follow._tick())
    assert follow.STATE["paused"] is None                                  # not paused again for the same thank-you
    assert named.said("Emma, how can you help us?", gap=40) == ["s02_l03"]
    _thanks(named, at=time.time() + 5)                                     # pressed again later: closes again
    asyncio.run(follow._tick())
    assert follow.STATE["paused"] == "closing"


def test_a_restart_after_the_thank_you_comes_back_paused(named):         # noqa: F811
    _thanks(named, at=time.time() - 1)
    follow.STATE["closing_resumed"] = time.time()                          # staff had talked on before the restart...
    follow.reset()                                                         # ...the server restarts (start() resets)
    follow.STATE.update(on=True, paused=None)
    asyncio.run(follow._tick())
    assert follow.STATE["paused"] == "closing"


# ---- the blind set: what it found ----------------------------------------------------------------

def test_a_room_type_question_with_available_is_the_unit_count_and_how_many_available_is_not(named):  # noqa: F811
    assert named.said("Now let us talk about the rooms. Emma, what is the total number of units, and what kinds of rooms "
                      "are available?", gap=40) == ["s04_l03"]
    for text in ("Emma, how many units are still available?", "Emma, how many rooms are available now?",
                 "Emma, are there any rooms left?"):
        assert named.said(text, gap=40) == [], text


def test_a_question_about_the_lights_is_not_a_command_to_switch_them(named):  # noqa: F811
    for text in ("Emma, what time do the lobby lights turn on every evening?", "Emma, when do the lights go off?",
                 "Emma, are the lobby lights on a timer?"):
        assert named.said(text, gap=40) == [], text
    assert named.said("Emma, please turn off the lobby lights.", gap=40) == ["s08_l06"]
    assert named.said("Emma, please turn the lobby lights back on.", gap=40) == ["s08_l10"]


def test_the_depth_of_another_pool_is_not_the_main_pools_line(named):     # noqa: F811
    """1.3 m is the main pool only (CLAUDE.md: Sky Pool / the underground pool have no number)."""
    for text in ("Emma, what is the depth of the children pool?", "Emma, how deep is the sky pool?",
                 "Emma, how deep is the kid's pool?"):
        assert named.said(text, gap=40) == [], text
    assert named.said("Emma, how deep is the swimming pool?", gap=40) == ["s06_l03"]


def test_facilities_on_another_floor_are_not_the_overview(named):         # noqa: F811
    assert named.said("Emma, how many types of facilities are on the fifth floor?", gap=40) == []
    assert named.said("Emma, what about our facilities?", gap=40) == ["s04_l06"]


def test_remember_emma_is_about_her():
    assert not call_.called("Please remember Emma when you visit our sales gallery.")
    assert not call_.called("Everyone will love Emma.")
    assert call_.called("Remember, Emma, the guests are listening.")
    assert call_.called("Wow, very good. I think Emma, please play the technology video.")   # (rehearsal 24 Nov)


def test_a_customers_premise_before_her_name_is_part_of_the_question(named):   # noqa: F811
    assert named.said("Suppose I am a customer with my wife and my children, looking for a room. Emma, how would you "
                      "help me?", gap=40) == ["s05_l03"]
    # ...a sentence TOLD before her name is still not (24 Nov: the guests' families are not a customer)
    assert named.said("We have seen the rooms for families. Emma, how can you help us?", gap=40) == ["s02_l03"]
    assert call_.asked_part("We saw the rooms. Emma, how can you help us?") == "Emma, how can you help us?"
    assert call_.asked_part("Imagine I am a buyer. Emma, how would you help?") == "Imagine I am a buyer. Emma, how would you help?"


# ---- one wait for his voice per utterance (rehearsal 26 Nov 01:13:49 -> 01:13:56, 7 s to her line) ----------------

def test_the_press_waits_only_what_the_decision_left_of_his_voice(named, monkeypatch):   # noqa: F811
    monkeypatch.setattr(follow, "POLL_S", 0.02)
    monkeypatch.setattr(follow, "HOST_TALK_MAX_S", 1.0)
    named.talking = True                                              # laughter / applause holds the segment open
    follow.STATE["talk_waited"] = 1.0                                 # `_quiet` already waited all of it
    began = time.monotonic()
    assert named.said("Emma, how can you help us?", gap=40) == ["s02_l03"]
    assert time.monotonic() - began < 0.8
    follow.STATE["talk_waited"] = 0.0                                 # it did not wait: the press still does
    began = time.monotonic()
    assert named.said("Emma, what makes our project different?", gap=40) == ["s02_l09"]
    assert time.monotonic() - began >= 0.95


def test_quiet_hands_its_wait_to_the_press(monkeypatch):
    monkeypatch.setattr(settings_(), "ceremony_name_first", True)
    monkeypatch.setattr(settings_(), "ceremony_script_show_only", True)
    monkeypatch.setattr(settings_(), "ceremony_follow_cues", True)
    monkeypatch.setattr(follow, "_host_talking", lambda: True)

    async def nothing():
        return None

    monkeypatch.setattr(follow, "_decide", nothing)

    async def go():
        follow.STATE["talk_since"] = time.monotonic() - follow.HOST_TALK_MAX_S - 0.05
        follow._quiet()
        await asyncio.sleep(0)

    asyncio.run(go())
    assert follow.STATE["talk_waited"] >= follow.HOST_TALK_MAX_S
    follow.reset()
    assert follow.STATE["talk_waited"] == 0.0


def settings_():
    from app.config import settings

    return settings


# ---- a line just played is the answer, not a question asked again ------------------------------------------------

def test_his_question_right_after_her_answer_to_it_does_not_play_it_twice(named):   # noqa: F811
    """26 Nov, card 2 run end to end: a told "the facilities are amazing" after "Thank you, Emma." played the facilities
    line at its turn, and his scripted question five seconds after it ended played all of it again."""
    for cue in ORDER[:4]:
        named.marks[event_order._key(*named.where[cue])] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = named.where["s04_l03"]
    assert named.said("Emma, the facilities are amazing, right?", gap=5) == ["s04_l06"]
    assert named.said("Emma, what about our facilities?", gap=5) == []
    assert follow.STATE["last_eval"]["verdict"] == "already" and follow.STATE["may_answer"] is False
    assert follow.STATE["dropped"] is True                                # (her live reply to it is dropped too)
    assert named.said("Emma, what about our facilities?", gap=40) == ["s04_l06"]   # asked again later: as before


def test_a_joke_is_not_told_twice_in_a_row(named):                       # noqa: F811
    for cue in ORDER[:10]:
        named.marks[event_order._key(*named.where[cue])] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = named.where["s06_l03"]
    assert named.said("Thank you, Emma. Ladies and gentlemen, as you can see, Emma knows our project very well.",
                      gap=20) == ["s06_l05"]                              # (its own turn: the praise about her plays it)
    assert named.said("That's right, Emma. You really do know the details very well.", gap=15) == []
    assert named.said("Emma, you really know everything!", gap=400) == ["s06_l05"]   # minutes later: told again


def test_told_praise_about_her_out_of_its_turn_plays_no_joke(named):     # noqa: F811
    assert named.said("Thank you, Emma. Ladies and gentlemen, as you can see, Emma knows our project very well.",
                      gap=40) == []
    assert named.said("Emma, you really do know the details very well.", gap=40) == ["s06_l05"]   # said to her: plays


# ---- her name in another script, the location asked plainly, a praise before either joke ------------------------

def test_her_name_in_another_script_inside_english_calls_her_and_thai_talk_does_not():
    assert call_.called(" エマ 、 technology in embassy")                      # 25 Nov 18:23 (was not_called)
    assert call_.called("เอ็มม่า, where is our project located?")
    assert call_.called("艾玛, how many units?")
    assert not call_.called("เอ็มม่า Wi-Fi หลุด")                              # the staff's Thai with an English word
    assert not call_.called("เอ็มม่า project location อยู่ไหน")


def test_the_location_asked_plainly_is_the_location_line(named):         # noqa: F811
    """Rehearsal 26 Nov 01:11:52 "Emma, location." (listening) and 01:17:06 "Emma, where is the location?" (a live answer
    that recited s03_l03): both are s03_l03."""
    assert named.said("Emma, location.", gap=40) == ["s03_l03"]
    assert named.said("Emma, where is the location?", gap=40) == ["s03_l03"]
    assert named.said("Emma, where is the location of the gym?", gap=40) == []
    for text, cue in (("Emma, units?", "s04_l03"), ("Emma, curtains.", "s08_l14"), ("Emma, height.", "s06_l03"),
                      ("Emma, what's different?", "s02_l09")):
        assert named.said(text, gap=40) == [cue], text
    for text in ("Emma, come here.", "Emma, wait.", "Emma, lights."):
        assert named.said(text, gap=40) == [], text
    # (30 Nov evening: the close line -- "Emma, please close the curtains." -- stands between the open pair and the Story.
    # A bare "video" is the very next line's only (host.json `means_next`): with the close not asked, it is no Story yet;
    # the Story asked in its own words plays past it. Once the close is taken or skipped the bare word is the Story's again.)
    assert named.said("Emma, video.", gap=40) == []
    close = named.where["s08_curtain_close"]
    named.marks[event_order._key(*close)] = {"state": "skipped", "at": time.time() - 60}
    event_order.STATE["last"] = close
    assert named.said("Emma, video.", gap=40) == ["s09_l02"]                  # (the story video is the next line now)


def test_joke_1s_words_told_of_her_at_joke_2s_turn_play_joke_2(named):    # noqa: F811
    for cue in ORDER[:10]:
        named.marks[event_order._key(*named.where[cue])] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = named.where["s06_l03"]
    assert named.said("Thank you, Emma. As you can see, Emma remembers every detail very well.", gap=20) == ["s06_l05"]


def test_lights_back_on_never_before_they_were_off(named):               # noqa: F811
    """Noise test 26 Nov: "turn off the lobby lights" heard as "turn on" played "Turning the lobby lights on now" with the
    lights never off (host.json `after`)."""
    assert named.said("Emma, please turn on the lobby lights.", gap=40) == []
    assert follow.STATE["last_eval"]["verdict"] == "too_early" and follow.STATE["may_answer"] is False
    assert named.said("Emma, please turn off the lobby lights.", gap=40) == ["s08_l06"]
    assert named.said("Emma, please turn the lobby lights back on.", gap=40) == ["s08_l10"]


def test_her_name_in_korean_or_russian_inside_english():
    assert call_.called("엠마, how many units?") and call_.called("Эмма, where is the project?")
    assert call_.called("エンマ, open the curtains.")
    assert not call_.called("Эмма привет project")


def test_a_lone_call_with_talk_after_it_is_kept_and_made_up_ones_are_not(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ceremony_english_only", True)
    assert follow.thin_caption("Emma.", 4.5) is False                     # (5 letters / 4.5 s = 1.1: his)
    for text, voiced in (("Hello Emma.", 12.1), ("Emma", 6.5), ("Khun Miki", 22.4), ("Emma", 4.3)):
        assert follow.thin_caption(text, voiced) is True, text


def test_her_name_with_its_head_lost_at_the_end_of_his_sentence(named):    # noqa: F811
    """Blind ASR set 26 Nov: 9 of 144 garbled questions ended ", Ma." / ", Ma?" (robot logs 24-26 Nov: "Ma" anywhere
    else 0 times)."""
    assert call_.called("Where is our project locate, Ma?")
    assert not call_.called("I love my ma.") and not call_.called("Mama is here tonight")
    assert named.said("Wow. You remember detail very well, Ma.", gap=40) == ["s04_l09"]
    assert named.said("Emma, our can to heal us.", gap=40) == ["s02_l03"]          # (rehearsal 24 Nov 16:37:34)


def test_a_thank_you_does_not_carry_her_call_to_his_talk_to_the_guests(named):   # noqa: F811
    """Blind MC set 26 Nov: after "Thank you, Emma." his told sentences to the guests played lines / got live answers in 48
    of 180 sequences. A thank-you closes the exchange; a question in the same breath, or one with her name, still plays."""
    for told in ("Everyone loves the sea view from the upper floors.", "Please enjoy the technology video, everyone.",
                 "Next, the Story video is about to begin.", "Amazing, right everyone?"):
        assert named.said("Thank you, Emma.", told, gap=4) == [], told
        assert follow.STATE["may_answer"] is False
    assert named.said("Thank you, Emma. Now, where is our project located?", gap=40) == ["s03_l03"]
    assert named.said("Great answer, Emma.", "Emma, what about our facilities?", gap=4) == ["s04_l06"]
    assert call_.only_thanks("Thank you so much, Emma.") and call_.only_thanks("Well done, Emma!")
    assert not call_.only_thanks("That's right, Emma.") and not call_.only_thanks("Emma, good evening.")


# ---- a bare answer to HER question (owner 26 Nov ~02:20: "มิกิตอบแค่ ใช่ มันก็ได้แล้วไหม") ---------------------------------

def _her_question_asked(named, line, next_cue):                         # noqa: F811
    """Every host line before `next_cue` played long ago; her `line` (ending "?") has just been said."""
    for cue in ORDER[:ORDER.index(next_cue)]:
        named.marks[event_order._key(*named.where[cue])] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = named.where[ORDER[ORDER.index(next_cue) - 1]]
    from app import event_cues

    event_cues.STATE["said_log"] = [{"id": line, "at": time.monotonic()}]


@pytest.mark.parametrize("said", ["Yes.", "Yes please.", "Sure.", "OK.", "Of course.", "Please do.", "Go ahead.",
                                  "Yes, Khun Miki.", "Yes, thank you.", "Sure, go ahead, Khun Miki.", "Yes, Emma.",
                                  "Yes, Emma. Please print it and send it to the staff member looking after me."])
def test_yes_to_would_you_like_me_to_prepare_a_quotation_prints_it(named, said):   # noqa: F811
    _her_question_asked(named, "s05_l08", "s05_l11")
    assert named.said(said, gap=3) == ["s05_l11"]


@pytest.mark.parametrize("said", ["No.", "Not now.", "No thanks.", "Thank you, Khun Miki.", "Yes, the view is nice.",
                                  "Okay everyone, please sit down.", "I think the quotation printer is out of paper.",
                                  "Emma, please print the floor plan of the one bedroom.", "Emma, please close the curtains."])
def test_no_or_talk_to_somebody_else_in_the_window_prints_nothing(named, said):     # noqa: F811
    _her_question_asked(named, "s05_l08", "s05_l11")
    assert "s05_l11" not in named.said(said, gap=3)


@pytest.mark.parametrize("said", ["Yes.", "Yes please.", "Sure."])
def test_a_short_yes_on_a_loud_rooms_long_segment_still_prints(named, monkeypatch, said):  # noqa: F811
    """26 Nov 03:00 (owner: "มิกิตอบแค่ ใช่ มันก็ได้แล้วไหม"): a loud room holds his "Yes." in a 12 s segment -- 3 letters over
    12 s is a thin caption, dropped as the room's Thai. Inside her question's window, by its cue's own reply rules: kept."""
    from app.config import settings

    monkeypatch.setattr(settings, "ceremony_english_only", True)
    monkeypatch.setattr(follow, "_voiced_s", lambda at, now=None: 12.0)
    assert follow.thin_caption(said, 12.0) is True                          # thin by the rule alone
    _her_question_asked(named, "s05_l08", "s05_l11")
    assert named.said(said, gap=3) == ["s05_l11"]


def test_a_thin_yes_with_no_question_of_hers_is_still_dropped(named, monkeypatch):  # noqa: F811
    from app.config import settings

    monkeypatch.setattr(settings, "ceremony_english_only", True)
    monkeypatch.setattr(follow, "_voiced_s", lambda at, now=None: 6.0)
    _her_question_asked(named, "s04_l15", "s05_l03")                       # "With pleasure, Khun Miki!" asks nothing
    assert follow._answers_her("Yes.") is False
    assert named.said("Yes, Emma.", gap=3) == []


def test_the_window_is_thirty_seconds_and_only_after_her_question(named):  # noqa: F811
    # (20 until the rehearsal of 28 Nov: his answer came 16-18 s after her question with staff talk between)
    assert follow.REPLY_TO_HER_S == 30.0
    _her_question_asked(named, "s05_l08", "s05_l11")
    assert named.said("Yes.", gap=35) == []                               # too late: her name, as before
    _her_question_asked(named, "s04_l15", "s05_l03")                       # "With pleasure, Khun Miki!" asks nothing
    assert named.said("Yes.", gap=3) == []


def test_a_sea_view_answer_to_her_view_question_needs_no_name(named):    # noqa: F811
    _her_question_asked(named, "s05_l03", "s05_l06")
    assert named.said("I would like a room with a sea view.", gap=4) == ["s05_l06"]
    _her_question_asked(named, "s05_l03", "s05_l06")
    assert named.said("Everyone loves the sea view from the upper floors and the pool.", gap=4) == []   # told, not answered
