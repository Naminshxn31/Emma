"""Card 2's real lines answer only to an order, now (review 27 Nov evening, app/ceremony_call.act_refusal).

host.json `"act": true` marks the six lines that switch, show or print something: the lobby lights off (s08_l06) and back
on (s08_l10), the curtains (s08_l14), the technology film (s07_l02), the story film (s09_l02), the quotation (s05_l11).
A reviewer's 243 sentences at 7 turns through the real decision: 666 of 1,393 cases that must play none of them did --
negations ("please don't open the curtains"), deferrals ("after the applause"), plain statements ("everyone saw the lobby
lights turn off"), questions ("who opened the curtains?"), reported speech, "imagine ...", smart-home questions. After
the guard: 0. The blind MC sets (2,295 asks) hear 2,201 before and after (95.9%), wrong-cue plays 0, negatives that
play a script line 33 -> 28 of 500. Every sentence below fired a real line before.
"""
from __future__ import annotations

import pytest

from app import ceremony_call as call_, ceremony_follow as follow
from app.config import settings
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_miki_round3 import _at
from tests.test_ceremony_name_first import named  # noqa: F401 -- fixtures
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures

# (+ s08_curtain_close, 30 Nov evening: "Closing the lobby curtains now." sends the curtains closed -- owner "เพิ่มปิดม่าน
# มาด้วย"; every check here holds it as it holds the other six)
ACT = ("s05_l11", "s07_l02", "s08_l06", "s08_l10", "s08_l14", "s08_curtain_close", "s09_l02")

_FIRED_BEFORE = [
    ('s05_l11', 'Emma, I already have a quotation.'),  # was s05_l11
    ('s05_l11', "Emma, I'd like to give you a quote from our chairman."),  # was s05_l11
    ('s05_l11', 'Emma, cancel the quotation.'),  # was s05_l11
    ('s05_l11', 'Emma, do you have a favourite quote?'),  # was s05_l11
    ('s05_l11', "Emma, hold on, don't print the quotation."),  # was s05_l11
    ('s05_l11', 'Emma, never print a quotation without asking.'),  # was s05_l11
    ('s05_l11', 'Emma, no quotation for me, thank you.'),  # was s05_l11
    ('s05_l11', 'Emma, not the quotation yet.'),  # was s05_l11
    ('s05_l11', 'Emma, print the quotation after the ceremony.'),  # was s05_l11
    ('s05_l11', 'Emma, print the quotation when I say so.'),  # was s05_l11
    ('s05_l11', 'Emma, the quotation shows the price.'),  # was s05_l11
    ('s05_l11', 'Emma, who will print the quotation?'),  # was s05_l11
    ('s07_l02', 'Emma, after we play the technology video, I want you to explain the dashboard.'),  # was s07_l02
    ('s07_l02', 'Emma, are there security cameras with video recording technology?'),  # was s07_l02
    ('s07_l02', 'Emma, can you show us the technology in the rooms?'),  # was s07_l02
    ('s07_l02', 'Emma, did everyone enjoy the technology video?'),  # was s07_l02
    ('s07_l02', 'Emma, do the rooms have a smart TV for video calls?'),  # was s07_l02
    ('s07_l02', 'Emma, does the building have CCTV video technology?'),  # was s07_l02
    ('s07_l02', 'Emma, is the technology video in English?'),  # was s07_l02
    ('s07_l02', "Emma, play the technology video after the CEO's speech."),  # was s07_l02
    ('s07_l02', 'Emma, play the technology video once the CEO arrives.'),  # was s07_l02
    ('s07_l02', "Emma, please don't play the technology video now."),  # was s07_l02
    ('s07_l02', 'Emma, what did you think of the technology video?'),  # was s07_l02
    ('s08_l06', 'As you can see, Emma, the lobby lights turn off with a single command.'),  # was s08_l06
    ('s08_l06', "Emma, I bet you can't turn off the lobby lights."),  # was s08_l06
    ('s08_l06', "Emma, I hope you won't turn off the lobby lights."),  # was s08_l06
    ('s08_l06', "Emma, I'm going to turn off the lobby lights myself."),  # was s08_l06
    ('s08_l06', 'Emma, a guest just asked me if you can turn off the lights.'),  # was s08_l06
    ('s08_l06', 'Emma, a smart home lets you switch off the lights from bed.'),  # was s08_l06
    ('s08_l06', 'Emma, are the lights off in the show room?'),  # was s08_l06
    ('s08_l06', 'Emma, are the lobby lights going to turn off?'),  # was s08_l06
    ('s08_l06', 'Emma, as you know, the lights in the lobby can be switched off by the system.'),  # was s08_l06
    ('s08_l06', 'Emma, before you turn off the lobby lights, let me say a few words.'),  # was s08_l06
    ('s08_l06', 'Emma, can I turn off the lights with my voice?'),  # was s08_l06
    ('s08_l06', 'Emma, can guests turn off the lights in the lobby?'),  # was s08_l06
    ('s08_l06', 'Emma, can the lights be turned off from a phone?'),  # was s08_l06
    ('s08_l06', 'Emma, can you put out a statement about the lighting design?'),  # was s08_l06
    ('s08_l06', 'Emma, can you switch some of the lights to warm white?'),  # was s08_l06
    ('s08_l06', 'Emma, can you turn off the lights in the show unit?'),  # was s08_l06
    ('s08_l06', 'Emma, can you turn the color of the lights to blue?'),  # was s08_l06
    ('s08_l06', 'Emma, everyone saw the lobby lights turn off.'),  # was s08_l06
    ('s08_l06', 'Emma, how did you turn off the lights earlier?'),  # was s08_l06
    ('s08_l06', 'Emma, how do you turn off the lobby lights?'),  # was s08_l06
    ('s08_l06', 'Emma, if you turn off the lobby lights, nobody can see the stage.'),  # was s08_l06
    ('s08_l06', 'Emma, imagine you could turn off the lights of the whole city.'),  # was s08_l06
    ('s08_l06', "Emma, in a second I'll ask you to turn off the lobby lights."),  # was s08_l06
    ('s08_l06', 'Emma, in just a moment I will ask you to turn off the lobby lights.'),  # was s08_l06
    ('s08_l06', 'Emma, is it possible to turn off the lights using the app?'),  # was s08_l06
    ('s08_l06', "Emma, it's too early to turn off the lobby lights."),  # was s08_l06
    ('s08_l06', 'Emma, lights off is not a good idea.'),  # was s08_l06
    ('s08_l06', 'Emma, lights off? No, not now.'),  # was s08_l06
    ('s08_l06', 'Emma, my kids always say turn off the lights!'),  # was s08_l06
    ('s08_l06', 'Emma, my question is not about turning off the lights.'),  # was s08_l06
    ('s08_l06', 'Emma, never turn off the lobby lights during a party.'),  # was s08_l06
    ('s08_l06', 'Emma, no lights off please, the photographers are working.'),  # was s08_l06
    ('s08_l06', 'Emma, nobody wants you to switch off the lights right now.'),  # was s08_l06
    ('s08_l06', 'Emma, our guests will see the lobby lights turn off.'),  # was s08_l06
    ('s08_l06', 'Emma, remember to turn off the lobby lights when the party ends.'),  # was s08_l06
    ('s08_l06', 'Emma, somebody said you can turn off the lights with your mind.'),  # was s08_l06
    ('s08_l06', 'Emma, thank you for turning the lights off.'),  # was s08_l06
    ('s08_l06', 'Emma, the last time I said turn off the lights, everything went dark.'),  # was s08_l06
    ('s08_l06', 'Emma, the lights should stay on, no lights off today.'),  # was s08_l06
    ('s08_l06', 'Emma, the lobby lights can turn off by themselves.'),  # was s08_l06
    ('s08_l06', 'Emma, the lobby lights turn off with one word from you.'),  # was s08_l06
    ('s08_l06', 'Emma, there is no need to turn off the lobby lights.'),  # was s08_l06
    ('s08_l06', 'Emma, they turned off the lights in the show unit to save power.'),  # was s08_l06
    ('s08_l06', 'Emma, turn off the lights after the applause.'),  # was s08_l06
    ('s08_l06', 'Emma, turn off the lights in a second.'),  # was s08_l06
    ('s08_l06', 'Emma, turn off the lights only when the CEO arrives.'),  # was s08_l06
    ('s08_l06', 'Emma, turn off the lights until the video ends.'),  # was s08_l06
    ('s08_l06', 'Emma, turning off the lobby lights is easy for you, right?'),  # was s08_l06
    ('s08_l06', 'Emma, wait until I say so before you turn off the lobby lights.'),  # was s08_l06
    ('s08_l06', 'Emma, what happens if someone turns off the lobby lights?'),  # was s08_l06
    ('s08_l06', 'Emma, which lights out there are smart?'),  # was s08_l06
    ('s08_l06', 'Emma, who turned off the lobby lights?'),  # was s08_l06
    ('s08_l06', 'Emma, yesterday the staff turned off the lobby lights.'),  # was s08_l06
    ('s08_l06', "Emma, you shouldn't turn off the lobby lights yet."),  # was s08_l06
    ('s08_l06', 'Even if Emma could turn off the lights, we would not want that.'),  # was s08_l06
    ('s08_l06', 'I wonder what would happen if Emma could turn off the lights.'),  # was s08_l06
    ('s08_l06', 'It is never a good time for Emma to turn off the lights during dinner.'),  # was s08_l06
    ('s08_l06', "It's not a good time for Emma to turn off the lights."),  # was s08_l06
    ('s08_l06', "Let's ask Emma how she turns off the lobby lights."),  # was s08_l06
    ('s08_l06', "Let's ask Emma when the lights will turn off."),  # was s08_l06
    ('s08_l06', 'My wife told me, Emma, turn off the lights when you leave.'),  # was s08_l06
    ('s08_l06', 'Thank you, Emma. Next, the lobby lights will turn off.'),  # was s08_l06
    ('s08_l10', 'Emma, I prefer the lobby with the lights on.'),  # was s08_l10
    ('s08_l10', 'Emma, are the lights in the back of the room smart too?'),  # was s08_l10
    ('s08_l10', 'Emma, before you turn the lights back on, open the curtains.'),  # was s08_l10
    ('s08_l10', 'Emma, can I turn on the lights with my voice?'),  # was s08_l10
    ('s08_l10', 'Emma, lights on the ceiling, beautiful!'),  # was s08_l10
    ('s08_l10', 'Emma, never turn the lights back on.'),  # was s08_l10
    ('s08_l10', 'Emma, the guests can turn on the lights in the show room by themselves.'),  # was s08_l10
    ('s08_l10', 'Emma, the team will turn the lobby lights back on in a moment.'),  # was s08_l10
    ('s08_l10', "Emma, there's no need to turn the lights back on."),  # was s08_l10
    ('s08_l10', "Wow, Emma, it's so dark! Don't turn the lobby lights back on yet, let everyone enjoy it."),  # was s08_l10
    ('s08_l14', 'Emma, I want to open a discussion, I am certain it will be fun.'),  # was s08_l14
    ('s08_l14', "Emma, I'm not certain, let's open the floor for questions."),  # was s08_l14
    ('s08_l14', 'Emma, are the curtains also smart?'),  # was s08_l14
    ('s08_l14', 'Emma, are there blinds in the bedrooms too?'),  # was s08_l14
    ('s08_l14', 'Emma, can residents open the curtains with their phone?'),  # was s08_l14
    ('s08_l14', 'Emma, do not open the curtains yet.'),  # was s08_l14
    ('s08_l14', 'Emma, do the blinds in the bedroom open automatically?'),  # was s08_l14
    ('s08_l14', 'Emma, in two minutes, open the curtains.'),  # was s08_l14
    ('s08_l14', 'Emma, is the lift certain to be ready on time?'),  # was s08_l14
    ('s08_l14', 'Emma, never open the curtains during the speech.'),  # was s08_l14
    ('s08_l14', 'Emma, open the curtains in just a moment.'),  # was s08_l14
    ('s08_l14', 'Emma, open the curtains in two minutes.'),  # was s08_l14
    ('s08_l14', 'Emma, open the curtains when the lights come back on.'),  # was s08_l14
    ('s08_l14', "Emma, please don't open the curtains."),  # was s08_l14
    ('s08_l14', 'Emma, thank you. Ladies and gentlemen, the curtains will open to show you the sea.'),  # was s08_l14
    ('s08_l14', 'Emma, the curtains open automatically at sunrise.'),  # was s08_l14
    ('s08_l14', 'Emma, the curtains open to a beautiful sea view.'),  # was s08_l14
    ('s08_l14', 'Emma, the curtains were opened this morning by our staff.'),  # was s08_l14
    ('s08_l14', 'Emma, the curtains will open by themselves.'),  # was s08_l14
    ('s08_l14', 'Emma, when the curtains open you will see the sea.'),  # was s08_l14
    ('s08_l14', 'Emma, which part of the plan is certain?'),  # was s08_l14
    ('s08_l14', 'Emma, who opened the curtains?'),  # was s08_l14
    ('s08_l14', 'It would not be nice for Emma to open the curtains now.'),  # was s08_l14
    ('s08_l14', "Let's ask Emma whether the curtains open by themselves."),  # was s08_l14
    ('s08_l14', "Let's ask Emma who opened the curtains."),  # was s08_l14
    ('s08_l14', 'Perhaps Emma can open the curtains on another day.'),  # was s08_l14
    ('s08_l14', 'Who knows if Emma could open the curtains?'),  # was s08_l14
    ('s09_l02', "Emma, don't play the story video yet."),  # was s09_l02
    ('s09_l02', 'Emma, have you seen the Embassy World story video?'),  # was s09_l02
    ('s09_l02', 'Emma, is the story video the last part of the ceremony?'),  # was s09_l02
    ('s09_l02', "Emma, let's see the success stories of our customers."),  # was s09_l02
    ('s09_l02', 'Emma, play the story video at the end.'),  # was s09_l02
    ('s09_l02', 'Emma, play the story video when I give the signal.'),  # was s09_l02
    ('s09_l02', 'Emma, start the story video only after I finish.'),  # was s09_l02
    ('s09_l02', 'Emma, tell us the story of our project.'),  # was s09_l02
    ('s09_l02', 'Emma, we played the story video for the investors last week.'),  # was s09_l02
    ('s09_l02', 'Emma, what is the story of Embassy World?'),  # was s09_l02
    ('s09_l02', 'Emma, what is the story video about?'),  # was s09_l02
    ('s09_l02', 'Emma, who made the story video?'),  # was s09_l02
    # 28 Nov paraphrase round: "make the lobby dark / bright" are his words for the lights now; with no "make" in the
    # order verbs the negation was never seen (the lights went on / the curtains opened)
    ('s08_l10', "Emma, please don't make the lobby bright."),  # was s08_l10
    ('s08_l10', "Emma, don't make it bright in here yet."),
    ('s08_l06', "Emma, please don't make the lobby dark."),
    ('s08_l14', "Emma, don't make the curtains open."),  # was s08_l14
    # the robot 28 Nov 03:10: a bare "quotation" during the film (12 s after her name) took s05_l11 "again by means" --
    # only the order's step check held the printer. A bare noun is her question's answer only (`means_next`)
    ('s07_l02', "Emma, quotation."),
    ('s07_l02', "Emma, the quotation."),
    ('s09_l02', "Emma, quotation."),
]


@pytest.mark.parametrize("turn,said", _FIRED_BEFORE)
def test_none_of_these_plays_a_real_line(named, turn, said):
    _at(named, turn)
    assert [c for c in named.said(said, gap=40) if c in ACT] == [], said


# his orders -- the script's own lines, the prompter's words, and the blind sets' polite / terse / ASR forms
_ORDERS = [
    ("s08_l06", "Emma, please turn off the lobby lights."),
    ("s08_l06", "Today I would like everyone to see the system working for themselves. Let's start with the lobby lights. "
                "Emma, please turn off the lobby lights."),
    ("s08_l06", "Emma, the lights. Off."),
    ("s08_l06", "Emma, go ahead, lights off in the lobby."),
    ("s08_l06", "Emma, if you don't mind, please turn off the lobby lights."),
    ("s08_l06", "Emma, now the lights. Turn them off, please."),
    ("s08_l06", "So, Emma, lobby lights, turn off please."),
    ("s08_l06", "May I ask Emma to switch the lobby lights off for us?"),
    ("s08_l10", "Emma, please turn the lobby lights back on."),
    ("s08_l10", "Okay, Emma, lights back up in the lobby."),
    ("s08_l10", "Emma, if you wouldn't mind, light up the lobby again."),
    ("s08_l14", "And what about the curtains, Emma? Please open the lobby curtains as well."),
    ("s08_l14", "Might I trouble Emma to open the lobby curtains as well?"),
    ("s08_l14", "The audience would be pleased, Emma, if you opened the lobby curtains too."),
    ("s08_l14", "Then, Emma, if you would be so kind, have the lobby curtains opened."),
    ("s08_l14", "Emma, please open the curtains, they will show you the sea."),
    ("s07_l02", "Emma, please play the Embassy World technology video for everyone."),
    ("s07_l02", "Thank you all for your wonderful patience tonight. Now, Emma, please play the Embassy World technology video "
                "for everyone. I think you will love it."),
    ("s07_l02", "Emma, please play the technology video that tells the story of our smart home."),
    ("s07_l02", "Emma, stop talking and play the technology video, please."),
    ("s07_l02", "Okay Emma, hit it, the Embassy World technology video!"),
    ("s09_l02", "Emma, please play the Embassy World Story video."),
    ("s09_l02", "Before the official preview, Emma, please play the Embassy World Story video."),
    ("s09_l02", "Emma, after all this technology, please play the story video."),
    ("s09_l02", "Now the story, Emma. Play the video!"),
    ("s09_l02", "Emma please play the Embassy World Stori video"),
    ("s09_l02", "Emma, would you mind playing the Embassy World Story for the audience?"),
    ("s05_l11", "Great. Please print the quotation, and pass it on to the staff member who is looking after me, Emma."),
    ("s05_l11", "Marvellous. Perhaps Emma could print the quotation and then hand it on to the staff looking after my account."),
    ("s05_l11", "Emma, before we finish, please print the quotation."),
    # "make" is an order verb now (28 Nov): his "make ..." orders still play, "don't make us wait" refuses nothing
    ("s08_l10", "Emma, please make the lobby bright again."),
    ("s08_l06", "Emma, please make the lobby dark."),
    ("s09_l02", "Emma, don't make us wait, please play the Embassy World Story video."),
    # ...and at its own turn the bare noun still answers her "shall I print a quotation?" (`means_next`)
    ("s05_l11", "Emma, quotation."),
    ("s05_l11", "Emma, the quotation."),
    ("s05_l11", "Emma, quotation please."),
    ("s05_l11", "Emma, yes, the quotation."),
]


@pytest.mark.parametrize("cue,said", _ORDERS)
def test_his_orders_still_play_at_their_turn(named, cue, said):
    _at(named, cue)
    assert named.said(said, gap=40) == [cue], said


@pytest.mark.parametrize("said,why", [
    ("Emma, please don't open the curtains.", "negated"),
    ("Emma, turn off the lights after the applause.", "later"),
    ("Emma, everyone saw the lobby lights turn off.", "told"),
    ("Emma, who will open the curtains?", "question"),
    ("Let's ask Emma who can open the curtains.", "asks_her"),
    ("My wife told me, Emma, turn off the lights when you leave.", "later"),
    ("Emma, my kids always say turn off the lights!", "reported"),
    ("Emma, imagine you could turn off the lights of the whole city.", "imagined"),
    ("Emma, today I would like everyone to see the system working for themselves. Let's start with the lobby lights.", "means"),
    ("Emma, can you turn off the lights in each unit by voice?", "not"),
])
def test_the_check_says_why(real_lines, monkeypatch, said, why):   # noqa: F811
    row = follow.lines()["s08_l14" if "curtain" in said else "s08_l06"]
    assert row["act"] is True
    assert call_.act_refusal(said, row) == why


def test_the_seven_real_lines_are_marked_and_only_they(real_lines):   # noqa: F811
    assert sorted(c for c, r in follow.lines().items() if r.get("act")) == sorted(ACT)


def test_every_scripted_ask_of_a_real_line_passes_the_check(real_lines):   # noqa: F811
    """The script's own words and every `ask_en` of a real line: the check must never hold the MC's prompter line."""
    for cue in ACT:
        row = follow.lines()[cue]
        for said in [row["host_en"]] + ["Emma, please " + a + "." for a in row["ask_en"]]:
            assert call_.act_refusal(said, row) is None, (cue, said)


def test_off_without_her_name_first(named, monkeypatch):
    """The check belongs to the robot's mode (her name first); off, card 2 decides as before."""
    monkeypatch.setattr(settings, "ceremony_name_first", False)
    assert follow._act_holds({"cue": "s08_l06"}, None, ["Emma, never turn off the lobby lights."]) is False
