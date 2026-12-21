"""Scene 8's curtains, closed again (owner 30 Nov 2026 evening, after the day's two shows: "เพิ่มปิดม่านมาด้วย เพราะในบท
วันนี้เขามีสั่งแต่เราไม่มีบทตอบ"). In both shows Khun Miki asked her to close the lobby curtains some 25-30 s after her
"Opening the lobby curtains now." -- the script had no line for that, card 2 found nothing (`off_script`) and her live
answer told the room she could not control the curtains, while staff closed them by hand from the cards page.

What these hold down:

* the reply is `s08_curtain_close` ("Of course, Khun Miki. Closing the lobby curtains now."), a line of scene 8 right
  after the open pair's "The curtains are open.", with a venue device step `lobby_curtains close` right after it -- the
  open pair's own shape (the line, then its device step; hidden while VENUE_DEVICES is off). No staff tick and no
  "...are closed" line: the script has none, nothing waits for the curtains, and a tick nobody presses would hold his
  Story question wherever the script is not read past (the independent review, 30 Nov evening);
* his request picks it -- only once the curtains were opened (host.json `after`: s08_l14; or sent open by a line cut
  after), never before; "closed" never opens them (s08_l14's guard) and "open" never closes them; "close to the
  curtains", "the curtains are closed", an order to others or taken back play nothing; a close he does not ask for does
  not hold the Story film, with the script read past or not;
* a draft is never said and sends nothing; signed, her line sends both curtains closed, as s08_l14 sends them open, and
  takes nothing else;
* card 1's own curtain line (`c1_curtain_close`, its own file) is untouched: another moment of the show, other words.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app import ceremony_follow, ceremony_motion, event_cues, event_order, event_script, event_tour
from app.config import settings
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixture
from tests.test_ceremony_paraphrases import card2  # noqa: F401 -- fixture: card 2's real decision, the robot's switches
from tests.test_event_order import _signed, call, calls, event, rows  # noqa: F401 -- fixtures

ROOT = Path(__file__).resolve().parents[1]
REAL_SCRIPT = ROOT / "data" / "ceremony" / "floor1_ceremony.json"
CARD1_SCRIPT = ROOT / "data" / "ceremony" / "floor1_ceremony.card1.json"
HOST = ROOT / "data" / "ceremony" / "floor1_ceremony.host.json"
PROMPTER = ROOT / "data" / "ceremony" / "floor1_ceremony.prompter.json"
IPAD = ROOT / "data" / "ceremony" / "floor1_ceremony.ipad.json"
PENDING_SLIDE = ROOT / "data" / "ceremony" / "slides_pending" / "s08_curtain_close.json"
CUE = "s08_curtain_close"
EN = "Of course, Khun Miki. Closing the lobby curtains now."
TH = "ได้เลยค่ะคุณมิกิ กำลังปิดผ้าม่านล็อบบี้ค่ะ"


def _real() -> dict:
    return json.loads(REAL_SCRIPT.read_text(encoding="utf-8"))


# ---- the files -----------------------------------------------------------------------------------------------------

def test_the_close_line_follows_the_open_pair_with_its_own_device_step():
    doc = _real()
    cue = next(c for c in doc["cues"] if c["id"] == CUE)
    assert (cue["en"], cue["th"], cue["scene"], cue["script_lines"]) == (EN, TH, 8, [])
    steps = next(sc for sc in doc["order"] if sc["n"] == 8)["steps"]
    k_open = steps.index({"do": "cue", "cue": "s08_l14"})
    k = steps.index({"do": "cue", "cue": CUE})
    opened, closed = steps[k_open + 1], steps[k + 1]
    # the open pair as it was: its line, its device step, the staff's tick, "The curtains are open."
    assert (opened["do"], opened["device"], opened["action"]) == ("device", "lobby_curtains", "open")
    assert [st.get("do") for st in steps[k_open:k]] == ["cue", "device", "manual", "cue"]
    assert steps[k - 1] == {"do": "cue", "cue": "s08_l16"}
    # ...then the close: its line and its device step (the same device), and nothing after them in scene 8
    assert (closed["do"], closed["device"], closed["action"]) == ("device", "lobby_curtains", "close")
    assert k + 2 == len(steps)
    assert next(sc for sc in doc["order"] if sc["n"] == 9)["steps"][0] == {"do": "cue", "cue": "s09_l02"}
    # her line switches the curtains like the open one does (event_order `_curtains_for_cue`)
    assert event_order.CURTAIN_CUES == {"s08_l14": "open", CUE: "close"}


def test_signed_only_by_a_person_and_card_ones_curtain_line_is_another_line():
    # 30 Nov ~20:05 the owner had its words signed ("เซ้นเลย", pete); the take waits for his listening (--listened).
    # Either way: a draft has no stamp at all, a signature has all three.
    cue = next(c for c in _real()["cues"] if c["id"] == CUE)
    if cue["approved_by"] is None:
        assert cue["approved_at"] is None and cue["approved_sha256"] is None and "approved_voice_sha256" not in cue
    else:
        assert isinstance(cue["approved_by"], str) and cue["approved_by"].strip()
        assert cue["approved_at"] and cue["approved_sha256"]
    card1 = json.loads(CARD1_SCRIPT.read_text(encoding="utf-8"))
    ids = [c["id"] for c in card1["cues"]]
    assert ids == ["c1_curtain_close"] and CUE not in ids
    assert "c1_curtain_close" not in {c["id"] for c in _real()["cues"]}
    assert card1["cues"][0]["en"] != EN                                 # two moments, two lines: never the same words twice


def test_his_line_the_prompter_the_ipad_and_the_hall_screen_know_it():
    row = json.loads(HOST.read_text(encoding="utf-8"))["lines"][CUE]
    assert row["kind"] == "host" and row["act"] is True and row["after"] == "s08_l14"
    assert row["host_th"] == next(c for c in _real()["cues"] if c["id"] == CUE)["host_th"]
    say = json.loads(PROMPTER.read_text(encoding="utf-8"))["lines"][CUE]
    assert "[close the curtains]" in say["say"] and not say.get("skip")
    assert json.loads(IPAD.read_text(encoding="utf-8"))["labels"][CUE]
    assert ceremony_motion.EXCLUDED[CUE] == "curtains"                  # no topic slide over a switch line


def test_the_pending_slide_is_clean_for_the_line_and_is_not_served_yet(real_lines):  # noqa: F811
    """Its slide waits beside the folder (the slides' signature covers every slide: one more file in slides/ = the whole
    film off until the owner signs again) -- clean for this line, so moving it in is the only step."""
    from app import ceremony_slides as cs

    slide = json.loads(PENDING_SLIDE.read_text(encoding="utf-8"))
    assert cs.problems(slide, event_script.cue(CUE)) == []
    assert CUE not in (cs.load() or {}).get("slides", {})


# ---- his words (card 2's real decision, the robot's switches) -------------------------------------------------------

#: The day's two requests had these shapes (said twice in one breath; "again"): written here, not copied from the log.
ASKED = ["Please close the curtains. Emma, please close the curtains.",
         "Emma, please close the curtains again. Close the curtains.",
         "Emma, please close the lobby curtains.", "Emma, close the curtain, please.",
         "Emma, could you close the curtains again?", "Emma, would you mind closing the curtains?",
         "Emma, please draw the curtains closed.", "Emma, shut the curtains, please.", "Emma, close them please."]


def test_his_request_after_the_curtains_opened_plays_the_close_line(card2):  # noqa: F811
    bad = [(t, got) for t in ASKED for got in [card2.said(CUE, t)] if got != [CUE]]
    assert not bad, bad


@pytest.mark.parametrize("at", ["s08_l06", "s08_l10", "s08_l14"])
def test_before_the_curtains_were_opened_it_plays_nothing(card2, at):  # noqa: F811
    for text in ("Emma, please close the curtains.", "Emma, please close the curtains again. Close the curtains."):
        assert card2.said(at, text) == [], (at, text)


def test_closed_never_opens_them_and_open_never_closes_them(card2):  # noqa: F811
    # (before: s08_l14's means read "draw the curtains closed" as an order to OPEN them -- its guard had "close", not "closed")
    assert card2.said("s08_l14", "Emma, please draw the curtains closed.") == []
    assert card2.said("s08_l14", "Emma, please open the curtains.") == ["s08_l14"]
    for text in ("Emma, please open the curtains.", "Emma, open the curtains again.", "Emma, the curtains are closed.",
                 "Emma, thank you for closing the curtains.", "Emma, don't close the curtains yet.",
                 "Emma, close the curtains later.", "Emma, could someone close the curtains over there?",
                 "Emma, the curtains close slowly.", "Emma, can residents close the curtains with their phone?",
                 # (the independent review, 30 Nov evening: each of these played the close line and sent the curtains)
                 "Emma, please stand close to the curtains.", "Emma, please move close to the lobby curtains.",
                 "Emma, guests close to the curtains, please step back.", "Thank you Emma, the curtains are closed.",
                 "Emma, great, now the curtains are closed.", "Emma, perfect. Curtains closed.",
                 "Emma, thanks, the curtains shut perfectly.", "Emma, ask everyone to close the curtains.",
                 "Emma, tell everyone how to close the curtains.", "Emma, close the curtains? No.",
                 "Emma, close the curtains. Just kidding.", "Emma, close the curtains, or not?",
                 "Emma, please don't let the curtains close."):
        assert CUE not in card2.said(CUE, text), text


@pytest.mark.parametrize("read_past", [True, False])
def test_after_the_open_pair_the_story_is_in_front_with_the_close_read_past_or_not(real_lines, read_past):  # noqa: F811
    """Card 2's pointer once "The curtains are open." is taken: the close line AND the Story question are both in front --
    with the script read past (the robot: CEREMONY_SCRIPT_SHOW_ONLY) and without it (its rollback). A staff tick after the
    close would end the scan there without it (the independent review, 30 Nov evening)."""
    scenes = event_order._scenes()
    flat = event_order._flat(scenes)
    at = next((n, i) for n, i in flat if (event_order._find(scenes, n, i) or {}).get("cue") == "s08_l16")
    marks = {event_order._key(n, i): {"state": "done"} for n, i in flat[:flat.index(at) + 1]}
    ptr = ceremony_follow.pointer_of(scenes, marks, at, ceremony_follow.lines(), read_past=read_past)
    assert ptr["kind"] == "host" and [c["cue"] for c in ptr["cands"]][:2] == [CUE, "s09_l02"]


def test_the_open_lines_own_rules_never_take_closed(real_lines):  # noqa: F811
    """s08_l14 alone (the close line's longer match wins beside it -- this is its own guard): its `means` read "draw /
    pull ... curtains", and its guard had "close" but not "closed" -- "draw the curtains closed" was an order to OPEN."""
    from app import ceremony_call

    rules = ceremony_follow._meaning_rules(["s08_l14"], None)
    for text in ("Emma, please draw the curtains closed.", "Emma, pull the curtains closed, please.",
                 "Emma, the lobby curtains, closing them please."):
        assert ceremony_call.by_meaning(text, rules) is None, text
    assert ceremony_call.by_meaning("Emma, please draw the curtains open.", rules)["cue"] == "s08_l14"


def test_a_close_he_does_not_ask_for_does_not_hold_the_story(card2):  # noqa: F811
    assert card2.said(CUE, "Emma, please play the Embassy World Story video.") == ["s09_l02"]


# ---- a draft says nothing; signed, the curtains close -------------------------------------------------------------

def test_the_draft_is_never_said_and_sends_nothing(real_lines, monkeypatch, tmp_path):  # noqa: F811
    # the real ceremony files, the close line taken back to draft (its words were signed 30 Nov evening; this holds
    # what a draft does, whatever the real file says now)
    for src in REAL_SCRIPT.parent.glob(REAL_SCRIPT.stem + "*.json"):
        (tmp_path / src.name).write_bytes(src.read_bytes())
    draft = tmp_path / REAL_SCRIPT.name
    doc = json.loads(draft.read_text(encoding="utf-8"))
    cue = next(c for c in doc["cues"] if c["id"] == CUE)
    cue.update(approved_by=None, approved_at=None, approved_sha256=None)
    cue.pop("approved_voice_sha256", None)
    draft.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    monkeypatch.setattr(settings, "ceremony_file", str(draft))
    event_script.reset()
    asked = []

    async def curtains_now(want, by="staff"):
        asked.append((want, by))
        return {"ok": True, "done": 2, "of": 2, "want": want}

    monkeypatch.setattr(event_tour, "curtains_now", curtains_now)
    monkeypatch.setattr(event_tour, "curtains_ready", lambda: True)
    monkeypatch.setattr(event_cues, "_live_call", lambda: object())
    assert CUE not in event_script.servable()
    got = asyncio.run(event_cues.play(CUE))
    assert not got["ok"] and got["error"] == "not_approved"
    got = asyncio.run(event_order._play_cue(CUE, None))                # the order's own press of the line
    assert not got["ok"] and got["error"] == "not_approved"
    assert asked == [] and CUE not in event_order.CURTAINS_RAN


SCRIPT = {"format": event_script.FORMAT, "host_th": "คุณมิกิ", "cues": [
    _signed({"id": "s08_l14", "scene": 8, "th": "กำลังเปิดผ้าม่านค่ะ", "numbers": []}),
    _signed({"id": "s08_l16", "scene": 8, "th": "เปิดผ้าม่านเรียบร้อยแล้วค่ะ", "numbers": []}),
    _signed({"id": CUE, "scene": 8, "th": "กำลังปิดผ้าม่านค่ะ", "numbers": []}),
    _signed({"id": "s09_l02", "scene": 9, "th": "เชิญรับชมค่ะ", "numbers": []}),
], "order": [
    {"n": 8, "title_th": "ม่าน", "steps": [
        {"do": "cue", "cue": "s08_l14"},
        {"do": "device", "device": "lobby_curtains", "action": "open"},    # hidden: VENUE_DEVICES off
        {"do": "manual", "label_th": "ผ้าม่านเปิดเสร็จ"},
        {"do": "cue", "cue": "s08_l16"},
        {"do": "cue", "cue": CUE},
        {"do": "device", "device": "lobby_curtains", "action": "close"},   # hidden too
    ]},
    {"n": 9, "title_th": "Story", "steps": [{"do": "cue", "cue": "s09_l02"}]},
]}


@pytest.fixture
def curtains(event, monkeypatch):  # noqa: F811
    with open(settings.ceremony_file, "w", encoding="utf-8") as fh:
        json.dump(SCRIPT, fh, ensure_ascii=False)
    event_script.reset()
    event_order.reset()
    seen = {"asked": [], "answer": {"ok": True, "done": 2, "of": 2}}

    async def curtains_now(want, by="staff"):
        seen["asked"].append((want, by))
        return dict(seen["answer"], want=want)

    monkeypatch.setattr(event_tour, "curtains_now", curtains_now)
    monkeypatch.setattr(event_tour, "curtains_ready", lambda: True)
    monkeypatch.setattr(event_cues, "line_audible", lambda now=None: False)
    monkeypatch.setattr(ceremony_follow, "lines", lambda: {"s08_l14": {"kind": "host"}, "s08_l16": {"kind": "manual"},
                                                           CUE: {"kind": "host"}, "s09_l02": {"kind": "host"}})
    event_order.CURTAINS_RAN.clear()
    yield seen
    event_order.CURTAINS_RAN.clear()


def _press_and_wait(n, i):
    async def go():
        result = await event_order.press(n, i)
        for _ in range(300):
            if not event_order._lights_tasks:
                break
            await asyncio.sleep(0.01)
        return result
    return asyncio.run(go())


def test_signed_her_line_closes_both_curtains_and_takes_nothing_else(curtains, calls, call, rows):  # noqa: F811
    assert _press_and_wait(8, 4)["ok"]
    assert curtains["asked"] == [("close", "scene8")]
    assert [c for c in calls if c[0] == "cue"] == [("cue", CUE, "staff", None)]                 # her line, said once
    sent, = [r for r in rows if r["event"] == "ceremony_curtains"]
    assert sent["ok"] and sent["want"] == "close" and sent["cue"] == CUE
    assert event_order.CURTAINS_RAN[CUE][1] == "sent"
    # no tick after it and no "...are closed" line: the Story is next, nothing of scene 8 is marked by the curtains
    assert [r for r in rows if r["event"] == "event_order" and r.get("via") == "curtains"] == []
    assert asyncio.run(event_order.snapshot())["next"] == [9, 0]


def test_the_open_line_still_opens_them(curtains, calls, call, rows):  # noqa: F811
    assert _press_and_wait(8, 0)["ok"]
    assert curtains["asked"] == [("open", "scene8")]


def test_a_curtain_that_sent_nothing_changes_nothing_else(curtains, calls, call, rows):  # noqa: F811
    curtains["answer"] = {"ok": False, "done": 1, "of": 2}
    assert _press_and_wait(8, 4)["ok"]
    assert curtains["asked"] == [("close", "scene8")] and CUE not in event_order.CURTAINS_RAN
    assert asyncio.run(event_order.snapshot())["next"] == [9, 0]


def test_an_open_line_cut_after_its_curtains_went_is_no_reason_to_hold_the_close(curtains, monkeypatch):  # noqa: F811
    """A red stop during "Opening ..." leaves s08_l14 "failed" -- the curtains were sent all the same. His "close the
    curtains" then is not too early (ceremony_follow._too_early reads event_order.curtains_ran, as it reads lights_ran)."""
    monkeypatch.setattr(ceremony_follow, "lines", lambda: {"s08_l14": {"kind": "host"},
                                                           CUE: {"kind": "host", "after": "s08_l14"}})
    said = ["Emma, please close the curtains."]
    event_order.STATE["marks"][event_order._key(8, 0)] = {"state": "failed", "at": 0}
    assert ceremony_follow._too_early(CUE, said)
    event_order.CURTAINS_RAN["s08_l14"] = (event_order.STATE["gen"], "sent")
    assert not ceremony_follow._too_early(CUE, said)
    event_order.CURTAINS_RAN["s08_l14"] = (event_order.STATE["gen"] - 1, "sent")   # an older order's: not this one
    assert ceremony_follow._too_early(CUE, said)
