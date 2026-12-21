"""Khun Miki's own words, round 3 (27 Nov 2026, owner "ขอเยอะกว่านี้ทุก situation ทำซ้ำจนผลออกมานิ่ง").

Blind sets written without the patterns (scratchpad miki_para/r3_*.json: terse/joking, indirect/formal, Thai-English):
an MC's formal phrasing missed 87 of 255 -- 46 at the name gate ("Let's ask Emma where our project is located." read as
talk ABOUT her), 21 at the request gate ("I wonder, Emma, if you could ..."), the rest words host.json had not seen
("illumination", "switching off", "roll the story"). And two patterns of 26 Nov never matched at all: their \\b had
become a backspace in the JSON.

* `called`: a request put to her through the guests, now, is a call -- not one for later, not "give Emma a hand";
* `is_request`: an MC's polite request, and his choice in her own question's window, are requests;
* the sea view as news of what other people like is no answer -- with no `after` guard: his lines may still be asked out
  of their turn (owner "ถามข้ามได้"; a praise said to her at another turn still plays its joke, as designed).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import ceremony_call as call_, ceremony_follow as follow, event_order
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_name_first import ORDER, RULES_OF, host_rows, named  # noqa: F401 -- fixtures
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures

ROOT = Path(__file__).resolve().parents[1]


def _strings(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str):
        yield obj


@pytest.mark.parametrize("name", ["floor1_ceremony.host.json", "floor1_ceremony.extra.json", "floor1_ceremony.extra.host.json"])
def test_no_pattern_holds_a_control_character(name):
    """26 Nov: "\\b" written into the JSON as "\b" (a backspace) -- the pattern compiles and never matches anything."""
    path = ROOT / "data" / "ceremony" / name
    if not path.exists():
        pytest.skip("%s is not in this checkout: its patterns are not checked" % name)
    bad = [s for s in _strings(json.loads(path.read_text(encoding="utf-8"))) if any(ord(c) < 32 and c not in "\n\t" for c in s)]
    assert bad == []


def test_the_two_repaired_patterns_match(host_rows):
    assert call_.by_meaning("Emma, tell us what you're able to do.", RULES_OF(host_rows))["cue"] == "s02_l03"
    assert call_.by_meaning("Emma, I would like a room that looks out over the sea.", RULES_OF(host_rows))["cue"] == "s05_l06"


# ---- the name: asked through the guests -----------------------------------------------------

@pytest.mark.parametrize("said", [
    "Let's ask Emma where our project is located.", "May I ask Emma to switch the lobby lights off for us?",
    "Let us invite Emma to tell everyone where our project is to be found.", "To show the system in action, I'd ask Emma to turn off the lobby lights.",
    "Perhaps Emma can open the lobby curtains too, to show our guests.", "I would like Emma to tell us where it is.",
    "Before we dive in, I'm sure the audience would love Emma to explain how our project is different.",
    "It would be wonderful if Emma could tell the audience how our place is not like the others.",
    "Ladies and gentlemen, let us hear from Emma about her capabilities.", "Let's have Emma try a live example.",
    "Before we go further, I'm sure everybody would appreciate hearing from Emma about what she can do to help us.",
    "With all the care that went into this project, I think it is time for Emma to screen the Embassy World Story film."])
def test_asked_through_the_guests_now_is_a_call(said):
    assert call_.called(said), said


@pytest.mark.parametrize("said", [
    "Let's ask Emma to play it later", "Later I will ask Emma to play the technology video.", "Let's give Emma a big hand.",
    "Let's welcome Emma.", "You can ask Emma anything", "I told Emma to turn off the lights.",
    "We want Emma to help our sales team every day.", "I would like to invite Emma's designers on stage.",
    "After dinner, let's ask Emma about the rooms.", "Perhaps Emma can show you the rooms tomorrow.",
    "Emma knows where the project is", "As Emma said, we have a thousand units.",
    # what she does, TOLD to the guests (review 27 Nov: these played the lights / the curtains / the quotation)
    "In the show room, you can ask Emma to turn off the lights.", "Every morning our staff ask Emma to open the curtains.",
    "Feel free to ask Emma to print a quotation for you anytime.", "It's very easy for Emma to explain everything about the facilities.",
    "Right now, Emma can answer any question about the facilities.", "You can ask Emma to show you the rooms.",
    "Let's invite Emma to the stage.", "He said let's ask Emma where the project is.", "I told him we'd ask Emma to play the video."])
def test_talk_about_her_or_for_later_is_still_no_call(said):
    assert not call_.called(said), said


# ---- the request ----------------------------------------------------------------------------

@pytest.mark.parametrize("said", [
    "Emma, I wonder if you could switch the lights in the lobby on once more.", "Perhaps you could show us, Emma, the facilities.",
    "Emma, would you be so kind as to share the total count of residences?", "Excellent, Emma. Kindly produce a printed copy of the quotation.",
    "Emma, I'd be grateful if you could print the price quotation.", "Emma, if you wouldn't mind, light up the lobby again.",
    "Emma, our guests are curious about the address of our project.", "Emma, welcome. Our guests are eager to learn about the ways in which you can help us.",
    "There is something else I would like to learn from you, Emma, namely the location of the project.",
    "Emma, go ahead, lights off in the lobby.", "Okay, Emma, lights back up in the lobby.",
    # his choice in her own question's window
    "A room facing the sea would be my preference.", "I'd prefer a unit with a sea view, if one is available.",
    "We would love a room that faces the ocean.", "What I am hoping for is a room that looks out onto the sea.",
    "Ideally the residence would have a sea view."])
def test_polite_requests_and_his_choice_are_requests(said):
    assert call_.is_request(said), said


@pytest.mark.parametrize("said", ["Please be careful, do not touch Emma", "Emma, today we have many guests with us.", "Thank you, Emma.",
                                  "So now you know how many units we have.", "Which of you came by car tonight?",
                                  # (review 27 Nov: asked of the guests, a stock phrase, a cheer)
                                  "Kindly take your seats, Emma will start soon.", "Lights, camera, action!",
                                  "Everyone would love to see the facilities.", "Lights in the lobby will go off soon.",
                                  "Thank you Emma. As you can see, our project is ideally located near the beach."])
def test_telling_is_still_not_a_request(said):
    assert not call_.is_request(said), said


def test_a_question_to_the_hall_is_still_the_halls_and_a_relative_which_is_not():
    assert call_._TO_THE_HALL.search("A question for all of you: where is our project located?")
    assert call_._TO_THE_HALL.search("Which of you came by car?")
    assert not call_._TO_THE_HALL.search("the ways in which you can help us")


def test_his_choice_answers_her_question_without_her_name(real_lines):              # noqa: F811
    rules = follow._reply_rules("s05_l06")
    for said in ("A room facing the sea would be my preference.", "We would love a room that faces the ocean.",
                 "I'd prefer a unit with a sea view, if one is available."):
        res = call_.by_meaning(said, rules)
        assert res is not None and res["cue"] == "s05_l06", said


# ---- the decision, at each line's turn --------------------------------------------------------

def _at(named, cue):
    """Everything before `cue` in the order has played."""
    k = ORDER.index(cue)
    for c in ORDER[:k]:
        named.marks[event_order._key(*named.where[c])] = {"state": "done", "at": 0}
    if k:
        event_order.STATE["last"] = named.where[ORDER[k - 1]]


@pytest.mark.parametrize("cue,said", [
    ("s03_l03", "Let's ask Emma where our project is located."),
    ("s03_l03", "Everyone has seen how special Embassy World is, so I would like Emma to tell us where it is."),
    ("s04_l03", "Emma, the audience is curious about the overall number of residences and the different room types we offer."),
    ("s04_l06", "Next, the amenities. Emma, if there is anything you would like to put on display for everyone, please do."),
    ("s07_l02", "Let's ask Emma to screen the Embassy World technology film for all of us."),
    ("s08_l06", "May I ask Emma to switch the lobby lights off for us, as the first example of the system?"),
    ("s08_l06", "Perhaps Emma can begin by switching off the illumination of the lobby."),
    ("s08_l06", "Emma, off with the lobby lights."),
    ("s08_l10", "Perhaps, Emma, you could restore the illumination in the lobby."),
    ("s08_l14", "Might I trouble Emma to open the lobby curtains as well?"),
    ("s09_l02", "Emma, roll the Embassy World Story!"),
    ("s09_l02", "Emma, I wonder if you could start the Embassy World Story video for everyone, ahead of the official preview.")])
def test_an_mcs_own_words_play_the_line_at_its_turn(named, cue, said):
    _at(named, cue)
    assert named.said(said, gap=40) == [cue]


@pytest.mark.parametrize("cue,said", [
    ("s02_l03", "Emma, I have always wondered what your name means. Does it have a special meaning?"),
    ("s02_l03", "May I invite our distinguished VIP guests to come up on stage and stand beside Emma for a photograph?"),
    ("s02_l03", "Many people love the sea view in this area, Emma, it's very famous."),
    ("s03_l03", "Emma, most of our families choose a sea view."),
    ("s07_l02", "Later I will ask Emma to play the technology video."),
    ("s08_l06", "After this, let's ask Emma to turn off the lights."),
    # (review 27 Nov: told to the guests, at the very line's turn -- real hardware)
    ("s08_l06", "In the show room, you can ask Emma to turn off the lights."),
    ("s08_l14", "Every morning our staff ask Emma to open the curtains."),
    ("s05_l11", "Feel free to ask Emma to print a quotation for you anytime."),
    # (not "A question for all of you: where is our project located?" after a call: the script's own words, the word
    # matcher plays it at its turn -- as before this change; only the hall regex is pinned, below)
    ("s03_l03", "Thank you Emma. As you can see, our project is ideally located near the beach."),
])
def test_near_a_line_but_not_it_plays_nothing(named, cue, said):
    _at(named, cue)
    assert named.said(said, gap=40) == []


def test_each_praise_plays_its_own_joke_in_its_own_scene(named):
    _at(named, "s04_l09")
    assert named.said("Whoa, Emma, you know your details!", gap=40) == ["s04_l09"]   # (joke 2's words at joke 1's turn)


# ---- review 27 Nov evening: the deployed words, with real hardware behind them ----------------------------
# (scratchpad full_review/probe_r1_sentences.txt; host.json before this: 14 of these wrong -- smart-home questions about
# the rooms turned the lobby lights off, "please return to the lobby" / "the lights on the facade look great" turned
# them on, and "..., and you will see" / "the staff will pass it to me" / "I'll have the quotation" / "so we can see it
# for ourselves" played nothing; the name gate: "Kindly note that ...", "time for Emma to take a rest", "Our choice of
# location was ...", "... We will watch the video later." after a question to her)

_REVIEW_EVENING = [
    ("s08_l06", "In a few minutes, I will ask Emma to turn off the lobby lights.", []),
    ("s08_l06", "When the video ends, I will ask Emma to turn off the lobby lights.", []),
    ("s08_l14", "Next, I will ask Emma to open the curtains.", []),
    ("s04_l06", "Shortly, you will hear from Emma about our facilities.", []),
    ("s02_l03", "You'll be hearing from Emma throughout the evening.", []),
    ("s05_l11", "Our guests will ask Emma to print a quotation for them.", []),
    ("s05_l11", "Every day our guests ask Emma to print a quotation.", []),
    ("s05_l11", "The guests can ask Emma to print a quotation at the sales gallery.", []),
    ("s08_l06", "It's not time for Emma to turn off the lights yet.", []),
    ("s07_l02", "Not yet, it is not time for Emma to play the video.", []),
    ("s08_l06", "I don't know whether Emma can turn off the lights.", []),
    ("s08_l14", "We will see whether Emma can open the curtains.", []),
    ("s08_l06", "What if Emma could turn off the lights?", []),
    ("s05_l11", "Imagine if Emma could print your quotation.", []),
    ("s03_l03", "Let's ask Emma where our project is located.", ["s03_l03"]),
    ("s08_l06", "May I ask Emma to turn off the lobby lights?", ["s08_l06"]),
    ("s03_l03", "Let's ask Emma where our project is located. We will watch the video later.", ["s03_l03"]),
    ("s03_l03", "I would like Emma to tell us where it is.", ["s03_l03"]),
    ("s03_l03", "Let us hear from Emma about the location.", ["s03_l03"]),
    ("s02_l03", "Let's have Emma on stage.", []),
    ("s02_l03", "Let's have a big round of applause for Emma.", []),
    ("s02_l03", "We are eager to welcome all of you today, Emma.", []),
    ("s03_l03", "Our choice of location was deliberate, Emma.", []),
    ("s08_l06", "Kindly note that Emma will turn off the lights.", []),
    ("s08_l06", "Kindly note, Emma, the lights will go off.", []),
    ("s08_l06", "Emma, go ahead, lights off in the lobby.", ["s08_l06"]),
    ("s09_l02", "Emma, roll the Embassy World Story!", ["s09_l02"]),
    ("s08_l10", "Okay, Emma, lights back up in the lobby.", ["s08_l10"]),
    ("s02_l03", "Lights, camera, action, Emma!", []),
    ("s08_l10", "Emma, lights on the facade look great.", []),
    ("s08_l06", "Emma, do the lights in the rooms turn off by voice?", []),
    ("s08_l06", "Emma, are you switching off?", []),
    ("s08_l10", "Emma, please return to the lobby.", []),
    ("s03_l03", "Which of you came by car? Thank you Emma.", []),
    ("s08_l06", "I wonder if Emma could turn off the lights.", ["s08_l06"]),
    ("s04_l06", "It would be wonderful if Emma could tell us about the facilities.", ["s04_l06"]),
    ("s03_l03", "He said let's ask Emma where the project is.", []),
    ("s05_l11", "I said earlier, let's ask Emma to print the quotation.", []),
    ("s08_l14", "Thank you Emma. Ladies and gentlemen, it is time for Emma to open the curtains.", ["s08_l14"]),
    ("s08_l06", "Ladies and gentlemen, the lights will go off when Emma is asked.", []),
    ("s07_l02", "Later I will ask Emma to play the video.", []),
    ("s02_l03", "Soon we will hear from Emma.", []),
    ("s05_l11", "How soon can you print the quotation, Emma?", []),
    ("s05_l11", "Emma, before we finish, please print the quotation.", ["s05_l11"]),
    ("s04_l06", "Let us invite Emma to tell everyone about the facilities.", ["s04_l06"]),
    ("s02_l03", "Everyone loves Emma to bits.", []),
    ("s02_l03", "I'd like to introduce Emma to all of you.", []),
    ("s08_l06", "I would like Emma to turn off the lights after the speech.", []),
    ("s08_l06", "I would like Emma to turn off the lights after our CEO speaks.", []),
    ("s08_l06", "I would like Emma to turn off the lights once the CEO finishes.", []),
    ("s05_l11", "Emma, perhaps you could print the quotation for me.", ["s05_l11"]),
    ("s08_l06", "Emma, the lighting turns off at midnight.", []),
    ("s05_l06", "Emma, there are many people who love the sea view.", []),
    ("s08_l06", "Emma, you will turn off the lights later.", []),
    ("s08_l06", "Emma, can residents switch off the lights in their room by phone?", []),
    ("s08_l06", "Thank you, Emma. Now, it's time for Emma to take a rest.", []),
    ("s08_l06", "Emma, the lights. Off.", ["s08_l06"]),
    ("s05_l06", "Emma, my wish is that every guest enjoys today.", []),
    ("s08_l06", "Emma, are the lights in each unit off when nobody is home?", []),
    ("s08_l06", "Emma, does the lighting go out when I leave the room?", []),
    # the will-filter must not block his real command
    ("s08_l06", "Emma, please turn off the lobby lights, and you will see the difference.", ["s08_l06"]),
    ("s05_l11", "Emma, please print the quotation, and the staff will pass it to me.", ["s05_l11"]),
    ("s05_l11", "Emma, yes, I'll have the quotation please.", ["s05_l11"]),
    ("s08_l14", "Emma, please open the curtains, they will show you the sea.", ["s08_l14"]),
    ("s09_l02", "Emma, please play the Embassy World story video, you will love it.", ["s09_l02"]),
    ("s08_l06", "Emma, please turn off the lobby lights so we can see it for ourselves.", ["s08_l06"]),
    # ...and still blocks someone else doing this line's action
    ("s08_l06", "Emma, the staff will turn off the lights.", []),
    ("s08_l06", "Emma, don't worry, we'll turn them off ourselves.", []),
    ("s05_l11", "Emma, the team will print the quotation.", []),
    ("s08_l14", "Emma, the staff are going to open the curtains.", []),
    # (blind set r4: a question ABOUT the quotation is not "print it" -- the one-word question "quotation" played it)
    ("s05_l06", "Emma, is the quotation expensive?", []),
    ("s05_l06", "In a few minutes Emma will print a quotation for one lucky guest.", []),
    ("s05_l11", "Staff, please make sure the printer is ready for the quotation.", []),
]


@pytest.mark.parametrize("cue,said,want", _REVIEW_EVENING)
def test_review_evening_sentences_at_their_lines_turn(named, cue, said, want):
    _at(named, cue)
    assert named.said(said, gap=40) == want


@pytest.mark.parametrize("said", ["Kindly note that Emma will turn off the lights.", "Kindly note, Emma, the lights will go off.",
                                  "Thank you, Emma. Now, it's time for Emma to take a rest.", "Our choice of location was deliberate, Emma.",
                                  "You'll be hearing from Emma throughout the evening.", "We will see whether Emma can open the curtains."])
def test_review_evening_not_a_request_put_to_her(said):
    assert not (call_.called(said) and call_.is_request(said)), said


def test_a_question_to_her_keeps_its_own_after_and_a_later_thing_after_it_is_not_his_timing():
    assert call_.asked_through_guests("Let's ask Emma what happens after the handover.")
    assert call_.asked_through_guests("Let's ask Emma where our project is located. We will watch the video later.")
    assert not call_.asked_through_guests("Let's ask Emma where our project is located later.")
    assert not call_.asked_through_guests("When the video ends. I would like Emma to turn off the lights.")
    assert not call_.asked_through_guests("Let's ask Emma to turn off the lights. Not yet, though.")
