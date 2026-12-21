"""Her live reply in the ceremony that recites a script line, or claims one of its real acts (log review 28 Nov 2026).

16:03:57 the collar mic picked her own recorded s02_l03 + s02_l05 up from the robot's speaker and Gemini answered that
segment with the intro AGAIN, 9 s (the segment opened before the line: its "heard" was the recorded line's server turn,
which NoiseReplyGate never judged; `recited_line` only knew a reply opening with «). 16:17:37 an off-script answer said
"Turning off the lobby lights now." -- s08_l06's words -- and no light command was sent. CEREMONY_DROP_RECITAL /
CEREMONY_DROP_ACT_CLAIM (app/ceremony_recital.py). What these hold down:

* both replies are dropped (`recited_line` s02_l03, `act_claim` s08_l06) and the row names the cue, never the words;
* the live answers that must stay stay -- today's 15:03:38 location answer, and the real answers of 24 Nov and the
  Event app that come closest to a line ("The project's main swimming pool is 155 metres long." 6 of 9 words);
* the claim is allowed when its act line DID play in the last minute; offers, "can", questions and plans are no claims;
* never judged: a recorded line itself, a line she reads (a server turn), a reply to a tool's result (an off-script
  story), the Event / sales apps, the switches off;
* the opening is held until 10 words are in, and released whole when it is no recital.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from app import ceremony_recital as rec, event_cues, event_host
from app.config import settings
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NoiseReplyGate
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixture: the tracked script + host file

INTRO = ("Hello, Khun Miki, and hello, everyone. I'm Emma. I represent Embassy World, and I'm the smart assistant for "
         "our sales team and all of our agents.")
#: 16:03:57 as the transcript came (turnlog `said` rows), and 16:17:37
INTRO_CHUNKS = ["Hello, Khun Miki, ", "and hello,", " everyone. I'm Emma.", " I represent", " Embassy World,",
                " and I'm the smart assistant", " for our sales team", " and all of our agents."]
LIGHTS_CHUNKS = ["Turning off the ", "lobby lights now."]
#: Real live answers that must stay (28 Nov 15:03:38, the Event app 28 Nov, robot logs 24 + 26 Nov): the ones that
#: come closest to a line's words.
KEEP = [
    "The project is located in the Jomtien Second Road area, approximately 600 metres from Jomtien Beach in a straight "
    "line.",
    "We offer studios, 1-bedroom units, and 2-bedroom units. Studios range from 24 to 29 square metres, 1-bedroom units "
    "are 33 to 35 square metres, and 2-bedroom units are 51.5 to 52.5 square metres.",
    "The project's main swimming pool is 155 metres long.",
    "The building is 8 storeys high, and the roof level is about 23 metres above road level.",
    "The Sky Pool is located on floor three of Building A. Would you like to hear more about our common areas?",
    "You can see the pool through the curved glass walls as you work out, with the Sky Pool's glass bottom right above "
    "you.",
    "Hello, Khun Miki. Would you like to know about the security features of Embassy World?",
    "The light control feature is not available for remote demonstration right now. Would you like to know more about "
    "the different unit types available?",
    "The Smart Home package is an addition you can try when you visit the project showroom. Would you like to know more "
    "about the unit types?",
    "Regarding the completion schedule, please consult with our sales team for the most accurate timeline confirmation.",
    "Yes, I can speak English. Would you like to continue our conversation in English?",
    "Hello, I'm Emma. Welcome to Embassy World. Is this your first visit to our project?",
]


@pytest.fixture
def ceremony(real_lines, monkeypatch):  # noqa: F811
    """The ceremony app's call, both switches on (robot.env), the tracked script + its extra lines, no line played."""
    monkeypatch.setattr(event_host, "ceremony_now", lambda: True)
    monkeypatch.setattr(settings, "ceremony_drop_recital", True)
    monkeypatch.setattr(settings, "ceremony_drop_act_claim", True)
    from app import event_tour

    event_tour.reset_lights_status()                      # (no switching / curtain press left over from a test before)
    monkeypatch.setattr(event_tour, "_CURTAINS_LAST", {})
    event_cues.reset()
    rec.reset()
    yield
    event_cues.reset()
    rec.reset()


def _gate():
    # the ceremony's gate as the provider builds it (card 2's window: nothing cue-only, follow decided nothing)
    return NoiseReplyGate(0.06, named_only=lambda: False, cue_only=lambda: False, follow_hold=lambda: None)


def _stream(gate, chunks, audio=b"\x01\x00" * 2400):
    """Her reply as it streams: a transcript chunk, then some audio, each through the gate. -> (out, dropped)."""
    out = []
    for text in chunks:
        out += gate.push(ProviderEvent(kind="assistant_transcript", text=text))
        out += gate.push(ProviderEvent(kind="audio", audio=audio))
    owed, dropped = gate.close()
    return out + owed, dropped


def _said(events) -> str:
    return "".join(e.text for e in events if e.kind == "assistant_transcript")


# ---- the two replies of 28 Nov --------------------------------------------------------------------------------------

def test_her_own_intro_heard_off_the_speaker_is_not_recited_again(ceremony):
    g = _gate()
    g.segment(0.022)                                      # 16:03:21 the segment opens (her own line plays into it)
    g.text_turn(recorded=True)                            # 16:03:25 s02_l03: the recorded line's own words come
    line = [ProviderEvent(kind="assistant_transcript", text=w + " ") for w in INTRO.split(" ")]
    played = [e for ev in line for e in g.push(ev)]       # through the same gate (gemini `_push_own`)...
    assert played == line, "the recorded line itself is never judged"
    assert g.close() == ([], None)                        # ...and its close uses its heard up
    first = g.push(ProviderEvent(kind="assistant_transcript", text=INTRO_CHUNKS[0]))   # 16:03:57 her live reply
    assert first == [] and g._state is None, "held: 3 words could still be anything"
    out, dropped = _stream(g, INTRO_CHUNKS[1:])
    assert out == []
    assert dropped == {"rms": None, "letters": 0, "why": "recited_line", "cue": "s02_l03"}


def test_the_lights_claim_with_no_light_sent_is_dropped(ceremony):
    g = _gate()
    g.segment(0.33)
    g.heard(" Okay, already it's control Emma the smart home that we put in the electric room. Opinion, what you think?")
    out, dropped = _stream(g, LIGHTS_CHUNKS)
    assert out == [] and dropped["why"] == "act_claim" and dropped["cue"] == "s08_l06"
    assert "text" not in dropped and "said" not in dropped            # an id, never her words or his


def test_the_claim_is_true_when_its_line_just_played(ceremony):
    event_cues.STATE["last"]["s08_l06"] = {"ok": True, "at": time.time() - 20}
    g = _gate()
    g.segment(0.33)
    g.heard("Emma, are the lights off?")
    out, dropped = _stream(g, LIGHTS_CHUNKS)
    assert dropped is None and _said(out) == "Turning off the lobby lights now."
    event_cues.STATE["last"]["s08_l06"] = {"ok": True, "at": time.time() - rec.ACT_FRESH_S - 30}   # 16:15:52 -> 16:17:37
    g = _gate()
    g.segment(0.33)
    assert _stream(g, LIGHTS_CHUNKS)[1]["why"] == "act_claim"


# ---- what stays -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer", KEEP)
def test_the_live_answers_that_must_stay_stay(ceremony, answer):
    g = _gate()
    g.segment(0.2)
    g.heard("Emma, tell me")
    words = answer.split(" ")
    chunks = [" ".join(words[k:k + 3]) + " " for k in range(0, len(words), 3)]
    chunks[-1] = chunks[-1].rstrip()
    out, dropped = _stream(g, chunks)
    assert dropped is None and _said(out) == answer, answer


def test_an_opening_that_is_no_line_goes_on_as_soon_as_its_words_are_in_and_whole(ceremony):
    g = _gate()
    g.segment(0.2)
    g.heard("Emma, how big is the pool?")
    a = ProviderEvent(kind="audio", audio=b"\x01\x00" * 2400)
    t1 = ProviderEvent(kind="assistant_transcript", text="The project's main swimming pool ")
    t2 = ProviderEvent(kind="assistant_transcript", text="is 155 metres long, and it runs through the ")
    assert g.push(a) == [] and g.push(t1) == []                        # held: it could still be s06_l03's words
    assert g.push(t2) == [a, t1, t2], "released in order, nothing lost"


def test_claims_and_no_claims():
    claims = {"I'm switching the lights off for you now.": ["lights_off"],
              "The lobby lights are now off.": ["lights_off"], "Lights off now!": ["lights_off"],
              "The lights have been turned off.": ["lights_off"], "The quotation is ready now.": ["quotation"],
              "Certainly. Turning the lobby lights on now.": ["lights_on"],
              "Opening the lobby curtains now.": ["curtains_open"], "Let me open the curtains.": ["curtains_open"],
              "Everyone, please enjoy the video.": ["film"], "I'll prepare the quotation for you.": ["quotation"],
              "Of course! I'm preparing your quotation now.": ["quotation"]}
    for text, fams in claims.items():
        assert rec.claims(text) == fams, text
    for text in ("With the smart home, you can turn off the lights from your phone.",
                 "Would you like me to turn off the lights?", "I can't turn off the lights myself.",
                 "Our staff will play the video later.", "The video shows our smart home system.",
                 "The smart home system turns off the lights when you leave.",
                 "Before the video, the team will dim the lights.", "Shall I prepare a quotation?",
                 # her own subject / "now" / an -ing opening, and still no claim: a negation, a plan, an offer
                 "I'm not turning off the lights now.", "I'll turn off the lights after the video.",
                 "I can turn off the lights now if you like.", "Turning off the lights later, Khun Miki.",
                 # a state with no now-word and not hers (review 28 Nov: the bare "...are off" was a claim)
                 "The lobby lights are off.", "Lights off!"):
        assert rec.claims(text) == [], text


#: Review 28 Nov: ordinary descriptions that the first rule took for her act -- each would have been silence on stage.
DESCRIPTIONS = {
    "The curtains are open on the sea side all day, so the living room gets the morning light.": None,
    "Switching off the lights is one tap in our smart home app, Khun Miki.": None,
    "Yes, Khun Miki, the quotation is ready for this unit.": None,
    "Every unit's lights are on a timer, so the corridors are never dark.": None,
    "The video is on our website, and the sales team can send you the link.": None,
    "Switching off the lights now takes one tap.": None,
    "Residents enjoy the movie room on the ground floor.": None,
    # ...with a now-word too: what follows the state says it is a description
    "Right now the curtains are open on the sea side.": None,
    "The quotation is now ready for this unit.": None,
    "Every unit's lights are now on a timer.": None,
}


@pytest.mark.parametrize("answer", list(DESCRIPTIONS))
def test_a_description_is_no_act_claim(ceremony, answer):
    assert rec.claims(answer) == [], answer
    assert rec.judge(answer, final=True, recite=True, act=True) == ("clear", None), answer


def test_her_own_act_words_are_still_claims_after_the_review(ceremony):
    for said in ("Turning off the lobby lights now.", "Certainly, Khun Miki. Turning off the lobby lights now.",
                 "The lobby lights are now off.", "Opening the lobby curtains now.",
                 "Of course, Khun Miki. Everyone, please enjoy the video.", "I'm preparing the quotation now."):
        assert rec.judge(said, final=True, recite=False, act=True)[0] == "act_claim", said


def test_the_lights_or_curtains_really_done_make_the_claim_true(ceremony, monkeypatch):
    """Review 28 Nov: card 2's own `lights_moment("card2")` and event_order's already-so swap switch / find the lights
    with no lights LINE played -- "the lights are on" after them is true. The curtains' buttons the same."""
    from app import event_tour

    on = "Certainly. Turning the lobby lights on now."
    assert rec.judge(on, final=True, recite=False, act=True) == ("act_claim", "s08_l10")
    event_tour.note_lights("on")
    assert rec.judge(on, final=True, recite=False, act=True) == ("clear", None)
    event_tour.note_lights("on", at=time.time() - rec.ACT_FRESH_S - 5)
    assert rec.judge(on, final=True, recite=False, act=True)[0] == "act_claim"
    event_tour.note_lights("off")                                       # the other way round is no proof
    assert rec.judge(on, final=True, recite=False, act=True)[0] == "act_claim"
    curtains = "Opening the lobby curtains now."
    monkeypatch.setattr(event_tour, "_CURTAINS_LAST", {"want": "open", "at": time.time(), "ok": True, "by": "staff"})
    assert rec.judge(curtains, final=True, recite=False, act=True) == ("clear", None)
    monkeypatch.setattr(event_tour, "_CURTAINS_LAST", {"want": "open", "at": time.time(), "ok": False, "by": "staff"})
    assert rec.judge(curtains, final=True, recite=False, act=True)[0] == "act_claim"
    event_tour.reset_lights_status()


def test_a_real_switching_and_the_already_so_swap_are_what_counts(monkeypatch):
    from app import event_order, event_tour

    event_tour.reset_lights_status()
    answers = {"done": {"state": "off"}, "failed": {"state": "failed"}}
    monkeypatch.setattr(event_tour, "_switch", lambda ip, ch, on: {"ip": ip, "ch": ch, **answers[pick[0]]})
    monkeypatch.setattr(event_tour.turnlog, "record", lambda *a, **k: None)
    pick = ["failed"]
    asyncio.run(event_tour._lights("lobby_off", False, [("192.0.2.1", 0)]))
    assert event_tour.lights_switched("off") is None, "nothing switched: no proof"
    pick[0] = "done"
    asyncio.run(event_tour._lights("lobby_off", False, [("192.0.2.1", 0)]))
    assert time.time() - event_tour.lights_switched("off") < 5
    event_tour.reset_lights_status()

    async def already(moment, *a, **k):
        return {"state": "already", "read": "off", "of": 1}

    monkeypatch.setattr(event_tour, "lights_read", already)
    monkeypatch.setattr(event_order, "LIGHTS_CUES", {"s08_l06": "lobby_off"})
    monkeypatch.setattr(event_order, "_confirm_after", lambda cue: {"cue": "s08_l08"})
    monkeypatch.setattr(event_order.turnlog, "record", lambda *a, **k: None)
    swap = asyncio.run(event_order._lights_already("s08_l06"))
    assert swap and swap["why"] == "already_off"
    assert time.time() - event_tour.lights_switched("off") < 5
    event_tour.reset_lights_status()


def test_every_act_line_of_the_host_file_names_a_claim(real_lines):  # noqa: F811
    """A new act line whose English names none of the families would be covered by the recital rule alone."""
    from app import ceremony_follow

    acts = [c for c, row in ceremony_follow.lines().items() if row.get("act")]
    assert acts, "the host file has act lines"
    by_family = rec.act_cues()
    assert sorted(c for cues in by_family.values() for c in cues) == sorted(acts)


def test_a_number_is_one_word():
    assert rec.words("about 81.5 square metres, 1,066 units") == ["about", "81.5", "square", "metres", "1,066", "units"]
    assert rec.opening("Certainly, Khun Miki. Turning off") == ["turning", "off"]
    assert rec.opening("please consult with our sales team pleas", final=False)[-1] == "team"   # a cut word waits


# ---- never judged -----------------------------------------------------------------------------------------------------

def test_a_line_she_reads_and_a_reply_to_a_tool_are_never_judged(ceremony):
    g = _gate()
    g.text_turn(read=True)                                # a script line she READS: her reply is the line
    first = ProviderEvent(kind="assistant_transcript", text=INTRO)
    assert g.push(first) == [first]
    g.close()
    g.segment(0.2)                                        # ...and a voice right after it: still within its turn
    assert g.push(first) == [first]
    g.close()
    g2 = _gate()
    g2.segment(0.2)
    g2.heard("Emma, what is Aqua Cinema?")
    g2.tool_call()                                        # an off-script story: the story's approved words
    from app import ceremony_extra

    story = ceremony_extra._doc()
    aqua = next(c["en"] for c in story["cues"] if c["id"] == "x_aqua_cinema_where")
    t = ProviderEvent(kind="assistant_transcript", text=aqua)
    assert g2.push(t) == [t]


def test_the_event_and_sales_apps_and_the_switches_off_are_as_before(ceremony, monkeypatch):
    for ceremony_now, recite, act in ((False, True, True), (True, False, False)):
        monkeypatch.setattr(event_host, "ceremony_now", lambda v=ceremony_now: v)
        monkeypatch.setattr(settings, "ceremony_drop_recital", recite)
        monkeypatch.setattr(settings, "ceremony_drop_act_claim", act)
        g = _gate()
        g.text_turn(recorded=True)
        first = ProviderEvent(kind="assistant_transcript", text=INTRO_CHUNKS[0])
        assert g.push(first) == [first], (ceremony_now, recite, act)
        g = _gate()
        g.segment(0.33)
        lights = ProviderEvent(kind="assistant_transcript", text="Turning off the lobby lights now.")
        assert g.push(lights) == [lights], (ceremony_now, recite, act)


def test_the_switches_are_off_by_default():
    assert settings.ceremony_drop_recital is False and settings.ceremony_drop_act_claim is False


# ---- through the provider: the recorded line plays, the recital after it does not -------------------------------------

def test_the_recorded_line_plays_whole_and_her_recital_after_it_is_dropped_with_its_row(ceremony, monkeypatch):
    from tests.test_event_cues import _drain, _gemini, _pcm
    from tests.test_noise_reply import _message, _run

    monkeypatch.setattr(settings, "noise_reply_near_rms", 0.06)
    provider = _gemini(monkeypatch)
    pcm = _pcm(0.3)
    report: dict = {}
    assert asyncio.run(provider.play_recorded(INTRO, pcm, lang="en", report=report)) is True
    line = _drain(provider)
    assert "".join(e.text for e in line if e.kind == "assistant_transcript") == INTRO
    assert b"".join(e.audio for e in line if e.kind == "audio") == pcm, "the recorded line itself is never judged"
    messages = []
    for chunk in INTRO_CHUNKS:
        messages.append(_message(text=chunk, audio=b"\x01\x00" * 2400))
    messages.append(_message(turn_complete=True))
    kinds, rows = _run(monkeypatch, provider, messages)
    assert "audio" not in kinds and "assistant_transcript" not in kinds
    assert ("noise_reply_dropped", {"rms": None, "letters": 0, "why": "recited_line", "cue": "s02_l03"}) in rows


# ---- which server texts leave the check off for 30 s (review 28 Nov, doubt a) -------------------------------------------

def test_only_a_line_she_reads_leaves_the_next_turn_unjudged(ceremony):
    """An announcement, a tap or a stall's re-ask (send_text, not a reading) used to switch the check off for 30 s."""
    g = _gate()
    g.text_turn()                                         # e.g. an announcement: her reply to it is the server's
    hello = ProviderEvent(kind="assistant_transcript", text="Welcome, everyone.")
    assert g.push(hello) == [hello]
    g.close()
    g.segment(0.2)                                        # a voice after it, and her reply recites the intro
    assert _stream(g, INTRO_CHUNKS)[1]["why"] == "recited_line"


def test_the_provider_says_which_texts_are_her_lines(monkeypatch):
    from app import ceremony_follow
    from tests.test_event_cues import _gemini

    provider = _gemini(monkeypatch)
    assert provider._reads_a_line("[พิธีกรถามว่า] ...") is False          # a server's ordinary text
    assert provider._reads_a_line("แตะ: ห้องตัวอย่าง") is False           # a tap
    assert provider._reads_a_line(ceremony_follow.NUDGE_TEXT % "s03_l03") is True
    provider.unquote_next_reply()                         # event_cues arms it right before a read cue goes out
    assert provider._reads_a_line("«Of course. Embassy World is in the Jomtien Second Road area…»") is True
    provider.unquote_next_reply(False)
    assert provider._reads_a_line("«Of course.»") is False
