"""A short remark to Emma is not an ask (conversation review 26 Nov, offline probes of card 2 with the real decision).

Any utterance of 6 words or fewer used to count as a request (ceremony_call.short), so a remark that only names her and
TELLS played a recorded line: "Emma, you will turn off the lights later." at scene 8 played "Turning off the lobby lights
now" -- and the Shelly lights really switched off; "Emma, I'll print the quotation later." printed it; "Emma, the
facilities are amazing." played the 20 s facilities line with its film. Now:
* short = asked only when it is not a sentence with its own subject and verb (`short_request`): a question, an order,
  a bare noun phrase still are ("Emma, the location?", "Emma, lights off");
* the action lines (lights, curtains, quotation, the two films) refuse a future or "myself" ("later", "I'll", "myself");
* the scripted lines still play, the praise before a joke (`tell`) too."""
from __future__ import annotations

import time

import pytest

from app import event_cues, event_order
from tests.test_ceremony_follow import fol, real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_name_first import ORDER, named  # noqa: F401 -- fixture
from tests.test_event_order import call, calls, event, rows  # noqa: F401 -- fixtures


def _at(named, cue, asked=None):  # noqa: F811
    """The order just before `cue` (everything before it done long ago); `asked` = her line just said."""
    for c in ORDER[:ORDER.index(cue)]:
        named.marks[event_order._key(*named.where[c])] = {"state": "done", "at": time.time() - 600}
    if ORDER.index(cue):
        event_order.STATE["last"] = named.where[ORDER[ORDER.index(cue) - 1]]
    if asked:
        event_cues.STATE["said_log"] = [{"id": asked, "at": time.monotonic()}]


@pytest.mark.parametrize("cue, said, asked", [
    ("s08_l06", "Emma, you will turn off the lights later.", None),
    ("s08_l06", "Emma, we will turn off the lobby lights soon.", None),
    ("s08_l10", "Emma, the staff will turn the lights back on later.", None),
    ("s08_l14", "Emma, I will open the curtains myself.", None),
    ("s05_l11", "Emma, I'll print the quotation later.", "s05_l08"),
    ("s04_l06", "Emma, the facilities are amazing.", None),
    ("s07_l02", "Emma, we will play the video later.", None),
    ("s09_l02", "Emma, you'll play the story video soon.", None),
])
def test_a_short_remark_plays_nothing(named, cue, said, asked):  # noqa: F811
    _at(named, cue, asked)
    assert named.said(said, gap=40) == [], said


def test_a_remark_out_of_turn_plays_nothing(named):  # noqa: F811
    # (a joke's praise said TO her out of turn still plays its joke -- by design, see
    # test_ceremony_closing_and_probe.test_told_praise_about_her_out_of_its_turn_plays_no_joke)
    _at(named, "s03_l03")
    assert named.said("Emma, I will open the curtains myself.", gap=40) == []
    assert named.said("Emma, you will turn off the lights later.", gap=40) == []


@pytest.mark.parametrize("cue, said, asked", [
    ("s08_l06", "Emma, please turn off the lobby lights.", None),
    ("s08_l06", "Emma, lights off.", None),
    ("s08_l14", "Emma, open the curtains.", None),
    ("s05_l11", "Emma, please print the quotation.", "s05_l08"),
    ("s05_l11", "Yes please.", "s05_l08"),
    ("s04_l06", "Emma, what about our facilities?", None),
    ("s03_l03", "Emma, the location?", None),
    ("s04_l09", "Wow, you remember the details very well, Emma.", None),       # praise before the joke: told, still plays
    ("s06_l05", "That's right, Emma. You really do know the details very well.", None),
])
def test_the_asks_still_play(named, cue, said, asked):  # noqa: F811
    _at(named, cue, asked)
    assert named.said(said, gap=40 if asked is None else 3) == [cue], said
