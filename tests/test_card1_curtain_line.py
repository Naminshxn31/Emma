"""Card 1's line as it closes the lobby curtains (owner 30 Nov 2026 ~16:15, the event's second show starting: "ม่าน ...
เพิ่มบทเข้าไป ... ตอนปิดม่าน"; app/event_tour.py `_curtain_line`).

What these hold down:
* the words are a script file of their own (data/ceremony/floor1_ceremony.card1.json), a draft as written: never in the
  ceremony's own file, its running order or its cue list;
* a draft (or no file) = card 1 exactly as before: nothing played, nothing read, not a row, the curtain's note unchanged;
* words signed AND the take listened to (scripts/approve_event_script.py --file ... --by ... --listened, run here on a
  COPY) = the line played once, from that very take, right after the curtain command and before the lights and the music;
* words signed, the take not listened to = NOT said, and never read live by the model either (card 1's rule);
* no curtain sent (CARD1_CURTAIN_CLOSE_S 0, the press again after a failure) = no line; a line that could not be over
  before the curtain's wait ends = not started; a slow line never holds the curtain's wait, the lights or the music.
Nothing here signs the real file (a test fixture signs its copy in tmp_path).
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import math
import time
from array import array
from pathlib import Path

import pytest

from app import event_cues, event_order, event_script, event_tour, event_voice
from app.config import settings
from app.offline.voice import clip_key, write_wav
from tests.test_card1_curtain import curtain  # noqa: F401 -- the fixture
from tests.test_card1_lights import _fake, _red_stop, _rows
from tests.test_ceremony_opening import _polls, _run, _until, stage  # noqa: F401 -- `stage`: the fixture

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data" / "ceremony" / "floor1_ceremony.card1.json"
CEREMONY = ROOT / "data" / "ceremony" / "floor1_ceremony.json"
APPROVE = ROOT / "scripts" / "approve_event_script.py"
LINE_EN = "Closing the lobby curtains now."
#: The take written for the tests: this long (s) -- the curtain's wait is set against it.
TAKE_S = 0.3


def _approve_module():
    spec = importlib.util.spec_from_file_location("approve_event_script_card1", APPROVE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tone(seconds: float) -> bytes:
    """Her "voice": a 220 Hz tone, 24 kHz mono PCM16."""
    n = int(event_voice.RATE * seconds)
    return array("h", (int(8000 * math.sin(2 * math.pi * 220 * i / event_voice.RATE)) for i in range(n))).tobytes()


@pytest.fixture
def line(stage, curtain, monkeypatch):
    """The real card-1 line file copied beside the stage's ceremony file (a draft, as the real one is), a take of its
    English in the voice folder there (what render_event_script.py writes), every play_line of the line recorded in
    the stage's log (("curtain_line", text, lang, pcm, still) -- the debut's own line still goes to the stage's fake),
    the curtain's wait long enough for it. `sign(voice=...)` signs the COPY with the owner's own tool."""
    script = Path(settings.ceremony_file)
    target = script.with_suffix(event_tour.CURTAIN_LINE_SUFFIX)
    target.write_text(REAL.read_text(encoding="utf-8"), encoding="utf-8")
    base = script.parent / "voice"
    pcm = _tone(TAKE_S)
    key = clip_key(settings.gemini_model, settings.gemini_voice, "en", LINE_EN)
    write_wav(base / (key + ".wav"), pcm)
    import hashlib

    index = {"schema": event_voice.SCHEMA, "model": settings.gemini_model, "voice": settings.gemini_voice,
             "rate": event_voice.RATE, "clips": {key: {
                 "file": key + ".wav", "sha256": hashlib.sha256((base / (key + ".wav")).read_bytes()).hexdigest(),
                 "lang": "en", "cue": event_tour.CURTAIN_LINE_ID, "fidelity": 1.0, "min_fidelity": 0.92,
                 "transcript": LINE_EN, "numbers": {"missing": [], "extra": []}, "seconds": TAKE_S, "takes": 1}}}
    (base / "index.json").write_text(json.dumps(index), encoding="utf-8")
    event_voice.reset()
    box = stage
    stub = event_cues.play_line
    calls = box.setdefault("line_calls", [])

    async def play_line(line_id, text, pcm_, *, lang="en", scene_th=None, still=None, **kw):
        if line_id != event_tour.CURTAIN_LINE_ID:
            return await stub(line_id, text, pcm_, lang=lang, scene_th=scene_th, still=still)
        calls.append({"at": time.monotonic(), "text": text, "lang": lang, "pcm": pcm_, "still": still,
                      "still_then": still() if still else None, "scene_th": scene_th, "kw": kw})
        box["log"].append(("curtain_line", text, lang))
        if box.get("line_delay"):
            await asyncio.sleep(box["line_delay"])
        return {"ok": True, "mode": "recorded"}

    monkeypatch.setattr(event_cues, "play_line", play_line)
    monkeypatch.setattr(settings, "card1_curtain_close_s", 1.6)
    seen = box.setdefault("recording_reads", [])
    real_recording = event_cues._recording

    async def recording(c):
        seen.append(c.get("id"))
        return await real_recording(c)

    monkeypatch.setattr(event_cues, "_recording", recording)

    def sign(*, voice: bool) -> None:
        done = _approve_module().approve(target, "test", None, audit=None, voice=voice)
        assert done[0] == event_tour.CURTAIN_LINE_ID and (event_tour.CURTAIN_LINE_ID + ":voice" in done) == voice
        event_voice.reset()

    yield {"target": target, "pcm": pcm, "sign": sign, "calls": calls, "reads": seen}
    event_voice.reset()


def _press_and_stop(box, monkeypatch, t: dict):
    """Card 1 pressed, the red stop once its first walk is out (as tests/test_card1_curtain.py does); `t["start"]` = the
    screen's start (the music)."""
    from app import ceremony_reveal

    stub = ceremony_reveal.start

    async def start():
        t["start"] = time.monotonic()
        return await stub()

    monkeypatch.setattr(ceremony_reveal, "start", start)

    async def watch(b):
        assert await _until(lambda: any(e[0] == "walk" for e in b["log"]))
        await _red_stop()

    _run(box, then=watch)


def _curtain_note() -> str | None:
    rows = [r for r in event_tour.STATE.get("opening") or [] if r["key"] == "curtain"]
    return rows[0]["note_th"] if rows else None


# ---- the file -----------------------------------------------------------------------------------------------------

def test_the_real_line_is_a_clean_unsigned_draft_of_its_own_out_of_the_ceremonys_file():
    raw = json.loads(REAL.read_text(encoding="utf-8"))
    doc = event_script.load(REAL)
    assert doc is not None and event_script.speak(doc) == "en"
    (c,) = event_script.cues(doc)
    assert c["id"] == event_tour.CURTAIN_LINE_ID and c["en"] == LINE_EN and c["th"] == "กำลังปิดผ้าม่านล็อบบี้ค่ะ"
    # unsigned: nobody's name written for the owner, no take pinned as listened to
    (r,) = raw["cues"]
    assert r.get("approved_by") is None and r.get("approved_sha256") is None and not r.get("approved_voice_sha256")
    assert not event_script.approved(c) and event_script.servable(doc) == {}
    # clean once signed (the content rules, the English said): `servable(drafts=True)` = signable as it is
    assert list(event_script.servable(doc, drafts=True)) == [event_tour.CURTAIN_LINE_ID]
    assert event_script.status(doc)[0]["problems"] == []
    # NOT a cue of the ceremony's own file, nor a step of its order
    ceremony = event_script.load(CEREMONY)
    assert event_script.cue(event_tour.CURTAIN_LINE_ID, ceremony) is None
    assert not [st for sc in event_script.order(ceremony) or [] for st in sc["steps"]
                if st.get("cue") == event_tour.CURTAIN_LINE_ID]
    # beside CEREMONY_FILE, whatever it is called (the robot's default: the real file)
    assert Path(str(CEREMONY)).with_suffix(event_tour.CURTAIN_LINE_SUFFIX) == REAL


def test_no_ceremony_file_no_line_file(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_file", "")
    assert event_tour.curtain_line_path() is None
    assert event_tour._curtain_line_cue() == (None, None)


# ---- a draft: card 1 as before ------------------------------------------------------------------------------------

def test_a_draft_is_card_1_as_before_nothing_read_nothing_played_not_a_row(stage, line, curtain, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)
    t: dict = {}
    _press_and_stop(box, monkeypatch, t)
    assert box["press"]["ok"], box["press"]
    assert curtain["calls"] == [("lobby_curtain_left", "close", "card1", True), ("lobby_curtain_right", "close", "card1", True)]
    assert t["start"] - curtain["at"][-1] >= 1.55                         # the curtain's wait, whole
    assert line["calls"] == [] and not [e for e in box["log"] if e[0] == "curtain_line"]
    assert line["reads"] == []                                           # a draft's take is not even read
    assert not [kw for ev, kw in rows if kw.get("phase") == "curtain_line"]
    assert _curtain_note() == "ส่งคำสั่งปิดม่านแล้ว — รอ 2 วิ"            # the phone's row as it always was


# ---- signed and listened: said once, at the close, before the lights and the music ---------------------------------

def test_signed_and_listened_is_said_once_after_the_curtain_command_and_before_the_lights_and_the_music(
        stage, line, curtain, monkeypatch):
    box = stage
    from tests.test_card1_lights import CARD1

    _fake(monkeypatch, CARD1, log=box["log"])                           # the lobby's lights: logged as they answer
    rows = _rows(monkeypatch)
    line["sign"](voice=True)
    t: dict = {}
    _press_and_stop(box, monkeypatch, t)
    assert box["press"]["ok"], box["press"]
    (call,) = line["calls"]                                              # once
    assert call["text"] == LINE_EN and call["lang"] == "en" and call["kw"] == {}   # (no hall subtitle, no slide)
    assert call["pcm"] == line["pcm"]                                    # the very take pinned by --listened
    assert call["still_then"] is True and call["still"]() is False       # ours while the curtain closes, not after
    assert call["at"] >= curtain["at"][-1]                               # after the curtain command went out
    log = box["log"]
    said = log.index(("curtain_line", LINE_EN, "en"))
    lights = [i for i, e in enumerate(log) if e[0] == "light"]
    assert lights and said < lights[0] < log.index(("reveal", "start"))  # before the lights, before the music
    assert t["start"] - curtain["at"][-1] >= 1.55                        # the curtain's wait, not shortened
    (row,) = [kw for ev, kw in rows if kw.get("phase") == "curtain_line"]
    assert row["said"] is True and row["why"] is None and row["seconds"] == TAKE_S
    assert _curtain_note().endswith("· " + event_tour.CURTAIN_LINE_SAID_TH)


def test_a_slow_line_never_holds_the_curtains_wait_the_lights_or_the_music(stage, line, curtain, monkeypatch):
    box = stage
    box["line_delay"] = 8.0                                              # her first word never comes in time
    line["sign"](voice=True)
    t: dict = {}
    _press_and_stop(box, monkeypatch, t)
    assert box["press"]["ok"], box["press"]
    assert len(line["calls"]) == 1
    assert 1.55 <= t["start"] - curtain["at"][-1] < 3.0                  # the curtain's own wait, not the line's 8 s


# ---- signed, not listened: not said, not read --------------------------------------------------------------------

def test_words_signed_but_the_take_not_listened_to_is_not_said_nor_read_live(stage, line, curtain, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)
    line["sign"](voice=False)
    pressed = []

    async def play(*a, **k):                                             # the cue player's read-live road
        pressed.append(a)
        return {"ok": False, "error": "error"}

    monkeypatch.setattr(event_cues, "play", play)
    t: dict = {}
    _press_and_stop(box, monkeypatch, t)
    assert box["press"]["ok"], box["press"]
    assert line["calls"] == [] and pressed == []
    assert line["reads"] == [event_tour.CURTAIN_LINE_ID]                 # it looked: the take is not the listened one
    (row,) = [kw for ev, kw in rows if kw.get("phase") == "curtain_line"]
    assert row["said"] is False and row["why"] == "not_listened"
    assert "บทปิดม่านไม่ได้พูด" in _curtain_note() and "--listened" in _curtain_note()
    assert t["start"] - curtain["at"][-1] >= 1.55


# ---- no curtain = no line; no time = no line ---------------------------------------------------------------------

def test_no_curtain_sent_no_line(stage, line, curtain, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)
    line["sign"](voice=True)
    monkeypatch.setattr(settings, "card1_curtain_close_s", 0.0)          # robot.env since 27 Nov: curtains by hand
    _press_and_stop(box, monkeypatch, {})
    assert box["press"]["ok"], box["press"]
    assert curtain["calls"] == [] and line["calls"] == [] and line["reads"] == []
    assert not [kw for ev, kw in rows if kw.get("phase") == "curtain_line"]


def test_the_press_after_a_failed_curtain_goes_without_it_and_without_the_line(stage, line, curtain, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)
    line["sign"](voice=True)
    curtain["answer"] = {"ok": False, "hardware": "failed", "error": "hub_unreachable", "error_th": "ติดต่อไม่ได้"}

    async def press():
        poll = asyncio.create_task(_polls(box))
        try:
            return await event_order.press(1, 1)
        finally:
            poll.cancel()

    assert asyncio.run(press())["error"] == "curtain_failed"            # nothing went out: card 1 did not start
    curtain["answer"] = {"ok": True, "hardware": "sent", "error": None}
    n = len(curtain["calls"])
    _press_and_stop(box, monkeypatch, {})                                 # again within CURTAIN_SKIP_S: no curtain
    assert box["press"]["ok"], box["press"]
    assert len(curtain["calls"]) == n and _curtain_note() == event_tour.CURTAIN_SKIPPED_TH
    assert line["calls"] == [] and line["reads"] == []
    assert not [kw for ev, kw in rows if kw.get("phase") == "curtain_line"]


def test_a_line_that_could_not_be_over_before_the_lights_is_not_started(stage, line, curtain, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)
    line["sign"](voice=True)
    # the take (0.3 s) + CURTAIN_LINE_SLACK_S (1.0) does not fit in a 0.8 s wait
    monkeypatch.setattr(settings, "card1_curtain_close_s", 0.8)
    t: dict = {}
    _press_and_stop(box, monkeypatch, t)
    assert box["press"]["ok"], box["press"]
    assert line["calls"] == []
    (row,) = [kw for ev, kw in rows if kw.get("phase") == "curtain_line"]
    assert row["said"] is False and row["why"] == "no_time"
    assert "เวลารอม่านไม่พอ" in _curtain_note()
    assert t["start"] - curtain["at"][-1] >= 0.75
