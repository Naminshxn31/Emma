"""Card 2's prompter and its "ตามบท" mode (owner 27 Nov 2026, after the rehearsal; app/ceremony_prompter.py).

"ลองทำแบบที่เป็นคอนเสิร์จเขาทำ ที่จะมีอีกจอให้ดูว่าต่อต้องพูดอะไรหลังจากที่ emma พูดบทก่อนหน้าไป เราอาจจะให้มันตามสคริปเลย จะปิด
ด้นสด แต่ก็ต้องฟังคำถาม ... ของเดิมก็เก็บไว้"

What these hold down:
* the page's words are the script's: every question of the order is on the prompter file, in the shared 17-question
  page's order, and every one of them -- as it is written on the MC's screen -- plays its own line through the real
  decision, in both modes;
* off (the default) = not one decision changes (the hooks answer "as before" first);
* the mode: only NEXT or THEN plays by his words -- a question further on, one asked again, an extra line: nothing,
  and she answers nothing live; her own questions' answers (no name), the lights' `after` rule and the name rule stay;
* the staff listener: the page and its state behind the key's cookie, the mode switched at runtime, the state is no
  heartbeat and carries no word anybody said;
* the page in a browser: no scrolling at either iPad orientation, and the last prompt kept when the connection drops.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

import pytest

from app import ceremony, ceremony_extra, ceremony_follow as follow, ceremony_prompter as prompter, event_clips
from app import event_cues, event_order, event_walk
from app.config import settings
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixtures
from tests.test_ceremony_name_first import named  # noqa: F401
from tests.test_event_order_page import chromium  # noqa: F401 -- a browser

ROOT = Path(__file__).resolve().parents[1]
PROMPTER_FILE = ROOT / "data" / "ceremony" / "floor1_ceremony.prompter.json"
PAGE = ROOT / "client" / "ceremony-prompter.html"
#: The shared page of Khun Miki's questions (17, 26 Nov): the prompter shows the same ones, in the same order.
SHARED_17 = ["s02_l03", "s02_l09", "s03_l03", "s04_l03", "s04_l06", "s04_l09", "s04_l15", "s05_l03", "s05_l06",
             "s05_l11", "s06_l03", "s06_l05", "s07_l02", "s08_l06", "s08_l10", "s08_l14", "s09_l02"]
#: ...and what the screen shows: those, with his "close the curtains" after the open one since 30 Nov evening (owner
#: "เพิ่มปิดม่านมาด้วย เพราะในบทวันนี้เขามีสั่งแต่เราไม่มีบทตอบ" -- he asked it in both shows of the day; s08_curtain_close).
ON_SCREEN = SHARED_17[:16] + ["s08_curtain_close"] + SHARED_17[16:]


def _plain(say: str) -> str:
    """The words on the MC's screen, as he says them (the brackets only mark what to say)."""
    return say.replace("[", "").replace("]", "")


def _screen_questions() -> list[tuple[str, str]]:
    rows = json.loads(PROMPTER_FILE.read_text(encoding="utf-8"))["lines"]
    return [(cue, _plain(rows[cue]["say"])) for cue in ON_SCREEN]


def _ask_all(named, *, prompter_on: bool) -> list:
    """Every question on the screen, in order, as the MC reads it; the bare answers to her own questions within their
    20 s (her line just said: event_cues `said_log`, as on the day)."""
    if prompter_on:
        prompter.set_mode(True, by="test")
    got = []
    for cue, text in _screen_questions():
        if cue == "s05_l11":
            # (s05_l08 "would you like me to prepare a quotation?" follows s05_l06 by itself on the day)
            event_cues.STATE["said_log"] = [{"id": "s05_l08", "at": time.monotonic()}]
        gap = 3.0 if cue in ("s05_l06", "s05_l11") else 40.0
        got.append((cue, named.said(text, gap=gap)))
    return got


@pytest.fixture
def script_only(named):                                                       # noqa: F811
    prompter.set_mode(True, by="test")
    return named


def _taken_up_to(named, cue: str) -> None:
    """Every step of the order before `cue` taken (done), the order's last step the one just before it."""
    flat = event_order._flat(event_order._scenes())
    at = named.where[cue]
    for n, i in flat[:flat.index(at)]:
        named.marks[event_order._key(n, i)] = {"state": "done", "at": time.time() - 600}
    event_order.STATE["last"] = flat[flat.index(at) - 1]


# ---- the file: the screen's words -------------------------------------------------------------------------

def test_the_prompter_shows_the_shared_17_questions_in_the_order_and_knows_every_question(real_lines):  # noqa: F811
    rows = json.loads(PROMPTER_FILE.read_text(encoding="utf-8"))
    assert rows["format"] == prompter.FORMAT
    every = [d["cue"] for d in follow._all_host_cues()]
    assert set(every) <= set(rows["lines"]), set(every) - set(rows["lines"])   # (no host cue left to the fallback)
    # the dashboard (s07_l07) was the one skip on his list (26 Nov); since 30 Nov it is out of the order itself, its
    # prompter row ("skip") kept -- so no cue of the order is skipped any more
    assert [c for c in every if rows["lines"][c].get("skip")] == []
    assert "s07_l07" not in every and rows["lines"]["s07_l07"].get("skip") is True
    qs = prompter.questions()
    assert [q["cue"] for q in qs] == ON_SCREEN and [q["no"] for q in qs] == list(range(1, 19))
    for cue in ON_SCREEN:
        row = rows["lines"][cue]
        assert re.search(r"\[[^\]]+\]", row["say"]), cue                         # something to say, highlighted
        assert row.get("topic_en") and row.get("hint_th"), cue
        assert not re.search(r"\d", _plain(row["say"])), cue                      # no number of ours on his screen
    assert [c for c in ON_SCREEN if rows["lines"][c].get("no_name")] == ["s05_l06", "s05_l11"]


@pytest.mark.parametrize("mode", ["off", "script_only"])
def test_every_question_on_the_screen_plays_its_own_line_in_order(named, mode):  # noqa: F811
    got = _ask_all(named, prompter_on=mode == "script_only")
    bad = [(cue, out) for cue, out in got if out != [cue]]
    assert not bad, bad


# ---- off: as before ----------------------------------------------------------------------------------------

def test_off_is_card_2_as_before(named, monkeypatch):                          # noqa: F811
    """The same talk with the hooks answering "off" and with them cut out of the decision: the same lines, the same
    verdicts, the same leave to answer live."""
    talk = [("Emma, where is our project located?", 40), ("Emma, how can you help us?", 40),
            ("Emma, what time is it now?", 6), ("Emma, how can you help us?", 40),
            ("Emma, please play the story film.", 40), ("Emma, today we have many guests.", 6)]

    def run() -> list:
        out = []
        for text, gap in talk:
            out.append((tuple(named.said(text, gap=gap)), (follow.STATE["last_eval"] or {}).get("verdict"),
                        follow.STATE["may_answer"]))
        return out

    marks0, last0, said0 = dict(named.marks), event_order.STATE["last"], list(event_cues.STATE["said_log"])
    with_hooks = run()
    named.marks.clear()
    named.marks.update(marks0)
    event_order.STATE["last"] = last0
    event_cues.STATE["said_log"] = said0
    follow.reset()
    follow.STATE.update(on=True, paused=None)
    monkeypatch.setattr(follow, "_prompter_on", lambda: False)
    monkeypatch.setattr(follow, "_prompter_holds", lambda *a: False)
    without = run()
    assert with_hooks == without
    assert with_hooks[0][0] == ("s03_l03",) and with_hooks[2][2] is True    # out of order plays; off the script = live


# ---- the mode: only NEXT or THEN, no live answer -----------------------------------------------------------

def test_a_question_further_on_plays_nothing_and_she_stays_silent(script_only):
    assert prompter.allowed() == ["s02_l03", "s02_l09"]
    assert script_only.said("Emma, where is our project located?", gap=40) == []          # question 3 at question 1
    ev = follow.STATE["last_eval"]
    assert ev["verdict"] == "not_next" and ev["cue"] == "s03_l03"
    assert follow.STATE["may_answer"] is False and follow.STATE["dropped"] is True        # her live reply: dropped
    assert follow.may_answer("Emma, where is our project located?") is False
    assert script_only.logos == []                                                         # the screen as it was
    # asked in their turn, they play
    assert script_only.said("Emma, how can you help us?", gap=40) == ["s02_l03"]
    assert script_only.said("Emma, what makes our project different?", gap=40) == ["s02_l09"]
    assert script_only.said("Emma, where is our project located?", gap=40) == ["s03_l03"]


def test_the_one_after_next_plays_and_the_skipped_one_is_marked_skipped(script_only):
    assert script_only.said("Emma, what makes our project different?", gap=40) == ["s02_l09"]
    assert script_only.marks[event_order._key(*script_only.where["s02_l03"])]["state"] == "skipped"
    assert prompter.allowed() == ["s03_l03", "s04_l03"]


def test_a_question_asked_again_plays_nothing_in_the_mode_and_its_line_again_off(script_only):
    assert script_only.said("Emma, how can you help us?", "Emma, what makes our project different?",
                            gap=40) == ["s02_l03", "s02_l09"]
    assert script_only.said("Emma, how can you help us?", gap=40) == []
    assert follow.STATE["last_eval"]["verdict"] == "not_next"
    prompter.set_mode(False, by="test")
    assert script_only.said("Emma, how can you help us?", gap=40) == ["s02_l03"]         # off: asked again = played


def test_off_the_script_she_answers_nothing_live(script_only):
    assert script_only.said("Emma, today we have many guests with us.") == []
    assert follow.STATE["may_answer"] is False                                            # telling: she listens (as before)
    assert script_only.said("What time is it now?") == []
    assert follow.STATE["may_answer"] is False and follow.STATE["dropped"] is True
    assert follow.STATE["last_eval"]["verdict"] == "off_script_silent"
    assert script_only.logos == []                                                         # nothing answered: no logo either
    prompter.set_mode(False, by="test")
    assert script_only.said("Emma, what time is it now?", gap=20) == [] and follow.STATE["may_answer"] is True


def test_the_mode_closes_the_live_reply_gate_too(monkeypatch):
    from app.providers import transcript_filter as tf

    monkeypatch.setattr(settings, "ceremony_answer_named", False)
    assert tf._ceremony_answer_named() is False
    prompter.set_mode(True, by="test")
    assert tf._ceremony_answer_named() is True
    monkeypatch.setattr(settings, "ceremony_name_first", False)                           # (even off her name first)
    assert follow.may_answer("Emma, what time is it?") is False
    prompter.set_mode(False, by="test")
    assert follow.may_answer("Emma, what time is it?") is True and tf._ceremony_answer_named() is False


def test_her_own_questions_are_answered_without_her_name_in_the_mode(script_only):
    _taken_up_to(script_only, "s05_l03")
    assert script_only.said("Emma, suppose I am a customer looking for a room for my family. How would you help "
                            "recommend?", gap=40) == ["s05_l03"]
    assert script_only.said("I would like a room with a sea view.", gap=3) == ["s05_l06"]
    event_cues.STATE["said_log"] = [{"id": "s05_l08", "at": time.monotonic()}]
    assert script_only.said("Yes, please print the quotation.", gap=3) == ["s05_l11"]
    assert script_only.said("Please print the quotation.", gap=40) == []                 # long after, no name: as before


def test_the_lights_come_back_on_only_after_they_went_off_in_the_mode(script_only):
    _taken_up_to(script_only, "s08_l06")
    assert prompter.allowed() == ["s08_l06", "s08_l10"]
    assert script_only.said("Emma, please turn the lights back on.", gap=40) == []        # THEN, but too early (`after`)
    assert follow.STATE["last_eval"]["verdict"] == "too_early"
    assert script_only.said("Emma, please turn off the lights.", gap=40) == ["s08_l06"]
    assert script_only.said("Emma, please turn the lights back on.", gap=40) == ["s08_l10"]


def test_an_extra_line_for_an_off_script_question_plays_off_but_not_in_the_mode(named, monkeypatch):  # noqa: F811
    rule = {"x_weather": {"means": [r"\bweather\b"], "not": [], "not_all": [], "next": [], "alike": None, "tell": False}}
    monkeypatch.setattr(ceremony_extra, "rules", lambda: rule)
    named.where["x_weather"] = named.where["s02_l03"]           # (the harness marks a played line in the order)
    assert named.said("Emma, what is the weather like in Pattaya today?", gap=40) == ["x_weather"]
    prompter.set_mode(True, by="test")
    assert named.said("Emma, what is the weather like in Pattaya tomorrow?", gap=40) == []
    assert follow.STATE["last_eval"]["verdict"] == "not_next"


# ---- what the page shows --------------------------------------------------------------------------------------

@pytest.fixture
def viewing(real_lines, monkeypatch):                                        # noqa: F811
    monkeypatch.setattr(settings, "ceremony_follow_host", True)
    monkeypatch.setattr(settings, "ceremony_script_show_only", True)
    monkeypatch.setattr(follow, "active", lambda: True)
    monkeypatch.setattr(follow, "_gate_why", lambda recorded=False: None)
    monkeypatch.setattr(event_order, "_settle", lambda scenes: None)
    monkeypatch.setattr(event_cues, "line_audible", lambda now=None: False)
    monkeypatch.setattr(ceremony, "_adhoc_live", lambda now: {"cue": "adhoc"})
    follow.STATE.update(on=True, paused=None)
    # card 1 and card 2's own step taken (the `named` harness's start)
    # (scene 1's steps from the real order: 30 Nov the globe's step moved in before card 1 -- 4 steps, was 3)
    first = len(event_order._scenes()[0]["steps"])
    event_order.STATE.update(marks={event_order._key(1, i): {"state": "skipped"} for i in range(first)}, last=(1, first - 1),
                             chain=None)
    marks = event_order.STATE["marks"]
    where = {d["cue"]: (d["n"], d["i"]) for d in follow._all_host_cues()}

    def take(*cues, state="done"):
        flat = event_order._flat(event_order._scenes())
        for cue in cues:
            marks[event_order._key(*where[cue])] = {"state": state, "at": time.time() - 60}
            if event_order.STATE["last"] is None or flat.index(where[cue]) > flat.index(tuple(event_order.STATE["last"])):
                event_order.STATE["last"] = where[cue]

    return take


def test_next_then_and_how_far_the_card_has_got(viewing):
    doc = prompter.view()
    assert doc["next"]["cue"] == "s02_l03" and doc["then"]["cue"] == "s02_l09"
    assert doc["progress"] == {"no": 1, "total": 18, "done": 0}             # (17 + the curtains closed, 30 Nov)
    assert doc["now"]["kind"] == "listening" and doc["mode"]["on"] is False
    viewing("s02_l03", state="skipped")                         # card 2's opener said her greeting
    viewing("s02_l09")
    doc = prompter.view()
    assert (doc["next"]["cue"], doc["next"]["no"], doc["then"]["cue"]) == ("s03_l03", 3, "s04_l03")
    assert doc["next"]["topic_en"] == "Location" and "[where]" in doc["next"]["say"]
    viewing("s05_l03")                                          # (everything before it taken: last moved there)
    doc = prompter.view()
    assert doc["next"]["cue"] == "s05_l06" and doc["next"]["no_name"] is True
    assert doc["now"]["th"].startswith("Emma ฟังอยู่ — ตอบคำถามของเธอ")
    viewing("s07_l02")
    assert prompter.view()["next"]["cue"] == "s08_l06"          # (the dashboard is not his question: past it)
    viewing("s09_l02")
    doc = prompter.view()
    assert doc["next"] is None and doc["now"]["kind"] == "end" and doc["after_all"]["en"].startswith("Last: Emma's closing thanks")


def test_now_says_what_emma_is_doing(viewing, monkeypatch):
    event_cues.STATE["runs"] = {7: {"id": "s03_l03", "phase": "speaking", "seq": 7}}
    follow.STATE["last_fire"] = {"at": time.time(), "cue": "s03_l03", "by": "host", "ok": True}
    now = prompter.view()["now"]
    assert (now["kind"], now["topic_en"], now["heard"]) == ("speaking", "Location", True)
    event_cues.STATE["runs"] = {8: {"id": "s02_l05", "phase": "speaking", "seq": 8}}   # a continuation: its question's topic
    now = prompter.view()["now"]
    assert (now["topic_en"], now["heard"]) == ("What Emma can do", False)
    event_cues.STATE["runs"] = {}
    event_clips.STATE.update(phase="playing", clip="tech_presentation", at=time.monotonic() - 40, duration=240)
    now = prompter.view()["now"]
    assert now["kind"] == "film" and 195 <= now["left_s"] <= 200
    event_clips.STATE.update(phase="ended")
    follow.STATE["last_fire"]["at"] = time.time() - 30          # (a line played before his last words, not after)
    follow.STATE["last_eval"] = {"at": time.time(), "verdict": "not_next", "cue": "s04_l06"}
    assert prompter.view()["now"]["kind"] == "not_next"
    follow.STATE["last_eval"]["at"] = time.time() - prompter.NOT_NEXT_SHOW_S - 1
    assert prompter.view()["now"]["kind"] == "listening"
    follow.STATE["paused"] = "stop"
    assert prompter.view()["now"]["kind"] == "paused"
    follow.STATE["paused"] = None
    monkeypatch.setattr(follow, "active", lambda: False)
    assert prompter.view()["now"]["kind"] == "off"


def test_a_step_staff_do_by_hand_is_said_so(viewing, monkeypatch):
    monkeypatch.setattr(follow, "pointer", lambda: {"kind": "gate", "cands": [], "at": (8, 1), "label": "ไฟล็อบบี้ดับ",
                                                    "why_th": "x"})
    now = prompter.view()["now"]
    assert now["kind"] == "staff" and "ไฟล็อบบี้ดับ" in now["th"]


# ---- the staff listener -----------------------------------------------------------------------------------------

@pytest.fixture
def staff(real_lines, monkeypatch):                                          # noqa: F811
    from fastapi.testclient import TestClient

    from app import event_control_server

    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    monkeypatch.setattr(settings, "ceremony_follow_host", True)
    return TestClient(event_control_server.app)


def test_the_page_and_its_state_are_behind_the_key_and_the_mode_switches_at_runtime(staff, monkeypatch):
    assert staff.get("/ceremony/prompter/state").status_code == 403
    assert staff.get("/ceremony-prompter").status_code == 403
    assert staff.post("/ceremony/prompter/mode", json={"on": True}).status_code == 403
    first = staff.get("/ceremony-prompter?key=staff-secret")
    assert first.status_code == 200 and "staff-secret" not in first.text      # the key leaves the address bar
    page = staff.get("/ceremony-prompter")
    assert page.status_code == 200 and "/ceremony/prompter/state" in page.text
    doc = staff.get("/ceremony/prompter/state").json()
    assert {"next", "then", "now", "progress", "mode"} <= set(doc) and doc["mode"]["on"] is False
    r = staff.post("/ceremony/prompter/mode", json={"on": True}).json()
    assert r["ok"] and r["mode"]["on"] is True and prompter.on() is True
    assert staff.get("/ceremony/prompter/state").json()["mode"]["on"] is True
    assert staff.post("/ceremony/prompter/mode", json={"on": "yes"}).status_code == 400
    assert staff.post("/ceremony/prompter/mode", json={}).status_code == 400
    assert staff.post("/ceremony/prompter/mode", json={"on": False}).json()["mode"]["on"] is False
    monkeypatch.setattr(settings, "ceremony_follow_host", False)
    assert staff.post("/ceremony/prompter/mode", json={"on": True}).status_code == 404
    assert prompter.on() is False


def test_the_state_is_no_heartbeat_and_carries_no_word_anybody_said(staff, monkeypatch):
    beats = []
    monkeypatch.setattr(event_walk, "heartbeat", lambda: beats.append(1))
    secret = "Zanzibar marmalade 0812345678"
    follow.STATE.update(on=True, utt={123.0: secret}, hist={123.0: {"t": 1.0, "called": True, "letters": 9}},
                        ans=secret, pick={"words": secret})
    event_cues.STATE["said"] = {"id": "s03_l03", "at": time.monotonic(), "text": secret}
    staff.get("/ceremony-prompter?key=staff-secret")
    body = staff.get("/ceremony/prompter/state").text
    assert secret not in body and "Zanzibar" not in body and "0812345678" not in body
    assert beats == []                                          # the iPad cannot stop a walk: it must not keep one going


def test_the_env_default_and_the_staff_switch(monkeypatch):
    assert prompter.on() is False                                # conftest: off
    monkeypatch.setattr(settings, "ceremony_prompter_mode", True)
    assert prompter.on() is True and prompter.mode_view()["default"] is True
    prompter.set_mode(False, by="test")
    assert prompter.on() is False                                # staff win over the start value
    prompter.reset()                                             # a restart: staff's "off" is kept
    assert prompter.on() is False
    prompter.state_path().unlink()
    prompter.reset()                                             # nothing kept: the start value
    assert prompter.on() is True


# ---- review 27 Nov: a cut question, a restart, the second tap, the sign-in ---------------------------------------

def _cut(named, cue: str) -> None:
    """His question played, then the red stop cut her answer: `failed`, and the order had moved to it at the press."""
    named.marks[event_order._key(*named.where[cue])] = {"state": "failed", "at": time.time() - 30, "error": "stopped"}
    event_order.STATE["last"] = named.where[cue]


@pytest.mark.parametrize("mode", ["off", "script_only"])
def test_a_question_the_red_stop_cut_can_be_asked_again(named, mode):          # noqa: F811
    if mode == "script_only":
        prompter.set_mode(True, by="test")
    _cut(named, "s02_l03")
    assert prompter.allowed() == ["s02_l03", "s02_l09"]                       # NEXT again until it plays through
    assert prompter.questions() and prompter.ahead_of(prompter.questions())[0]["cue"] == "s02_l03"
    assert named.said("Emma, how can you help us?", gap=40) == ["s02_l03"]
    assert prompter.allowed() == ["s02_l09", "s03_l03"]                       # heard through: on to the next


def test_a_cut_question_he_moved_on_from_is_let_go(script_only):
    _cut(script_only, "s02_l03")
    assert script_only.said("Emma, what makes our project different?", gap=40) == ["s02_l09"]
    assert prompter.allowed() == ["s03_l03", "s04_l03"]
    assert script_only.said("Emma, how can you help us?", gap=40) == []      # moved on: an earlier question again


def test_the_switch_is_kept_across_a_restart_and_follows_the_orders_age_rule(monkeypatch):
    target = prompter.state_path()
    prompter.set_mode(True, by="test")
    kept = json.loads(target.read_text(encoding="utf-8"))
    assert kept["on"] is True and kept["saved_at"] <= time.time()
    prompter.reset()                                             # the server died mid-ceremony and came back
    assert prompter.on() is True and prompter.mode_view()["on"] is True
    # yesterday's (older than the order's EVENT_CEREMONY_MAX_S): the .env start value
    kept["saved_at"] = time.time() - settings.event_ceremony_max_s - 60
    target.write_text(json.dumps(kept), encoding="utf-8")
    prompter.reset()
    assert prompter.on() is False
    monkeypatch.setattr(settings, "ceremony_prompter_mode", True)
    assert prompter.on() is True                                 # (the start value, not the stale file)
    monkeypatch.setattr(settings, "ceremony_prompter_mode", False)
    # dated ahead of this clock: not trusted (the order's rule)
    kept["saved_at"] = time.time() + 3600
    target.write_text(json.dumps(kept), encoding="utf-8")
    prompter.reset()
    assert prompter.on() is False


def test_the_switch_ages_in_memory_unless_card_2_runs_with_it(monkeypatch):
    prompter.set_mode(True, by="test")
    old = time.monotonic() - settings.event_ceremony_max_s - 60
    prompter.MODE["mono"] = old
    monkeypatch.setitem(follow.STATE, "on", True)                # card 2 running with it: touched, kept on
    assert prompter.on() is True and prompter.MODE["mono"] > old
    prompter.MODE["mono"] = old
    prompter.MODE["kept"] = time.monotonic() - prompter.KEEP_TOUCH_S - 1
    assert prompter.on() is True
    assert json.loads(prompter.state_path().read_text(encoding="utf-8"))["saved_at"] > time.time() - 5   # written again
    monkeypatch.setitem(follow.STATE, "on", False)
    prompter.MODE["mono"] = old                                  # untouched for the age: back to the start value
    assert prompter.on() is False and not prompter.state_path().exists()
    prompter.reset()
    assert prompter.on() is False


def test_without_the_cookie_the_prompter_says_how_to_sign_in(staff):
    for url in ("/ceremony-prompter", "/ceremony-prompter?key=wrong"):
        r = staff.get(url)
        assert r.status_code == 403 and r.headers["content-type"].startswith("text/html"), url
        text = r.text
        assert "เข้าสู่ระบบ" in text and "not signed in" in text.lower(), url
        assert "/ceremony-prompter?key=" in text and "/ceremony-control" in text, url
        assert "staff-secret" not in text and "wrong" not in text, url
    # the state poll of a page whose cookie is gone says the same on the page (no blank screen)
    page = PAGE.read_text(encoding="utf-8")
    assert "r.status === 403" in page and "/ceremony-control" in page[page.index("r.status === 403"):]


def test_the_page_warns_when_the_mode_meets_live_first(viewing, monkeypatch):
    assert prompter.view()["alerts"] == []
    prompter.set_mode(True, by="test")
    assert prompter.view()["alerts"] == []
    monkeypatch.setattr(settings, "ceremony_follow_cues", False)
    assert any("CEREMONY_FOLLOW_CUES" in a["th"] for a in prompter.view()["alerts"])


def test_the_second_tap_sends_what_the_first_showed_or_nothing(chromium):              # noqa: F811
    page = chromium.new_page(viewport={"width": 1180, "height": 820})
    served = {"on": False}
    posted = []

    def state(route, *_):
        doc = _state()
        doc["mode"] = {**doc["mode"], "on": served["on"]}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(doc))

    def mode(route, *_):
        posted.append(json.loads(route.request.post_data))
        served["on"] = posted[-1]["on"]
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "mode": {**_state()["mode"], "on": served["on"]}}))

    page.route("**/ceremony/prompter/state", state)
    page.route("**/ceremony/prompter/mode", mode)
    page.route("**/ceremony-prompter", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=PAGE.read_text(encoding="utf-8")))
    try:
        page.goto("http://prompter.test/ceremony-prompter")
        page.wait_for_function("document.getElementById('badge').textContent.startsWith('NORMAL')")
        page.click("#switch")                                     # armed: "turn it on"
        served["on"] = True                                       # another device turned it on meanwhile
        page.wait_for_function("document.getElementById('badge').textContent.startsWith('SCRIPT')")
        page.click("#switch")
        page.wait_for_timeout(600)
        assert posted == []                                       # never "off" from a button that said "on"
        # a clean two taps sends what the first one showed
        page.wait_for_timeout(prompter_arm_ms() + 200)
        page.click("#switch")
        assert "กลับโหมดปกติ" in page.text_content("#switch")
        # (review 27 Nov evening: a double tap by accident is no decision -- the second tap inside the gap is not counted,
        # the button stays armed)
        page.click("#switch")
        page.wait_for_timeout(100)
        assert posted == [] and "กลับโหมดปกติ" in page.text_content("#switch")
        page.wait_for_timeout(prompter_tap_gap_ms())
        page.click("#switch")
        page.wait_for_function("document.getElementById('badge').textContent.startsWith('NORMAL')")
        assert posted == [{"on": False}]
    finally:
        page.close()


def prompter_arm_ms() -> int:
    text = PAGE.read_text(encoding="utf-8")
    return int(re.search(r"ARM_MS = (\d+)", text).group(1))


def prompter_tap_gap_ms() -> int:
    return int(re.search(r"TAP_GAP_MS = (\d+)", PAGE.read_text(encoding="utf-8")).group(1))


def test_a_403_is_asked_again_and_the_page_comes_back_once_signed_in(chromium):     # noqa: F811
    """Review 27 Nov evening: one 403 stopped the poll for good -- signing in on the cards page left the iPad dark until
    someone reloaded it. Now it asks again slowly, and the first good answer brings the prompt back."""
    page = chromium.new_page(viewport={"width": 1180, "height": 820})
    signed = {"in": False}

    def state(route, *_):
        if not signed["in"]:
            route.fulfill(status=403, content_type="text/plain", body="no")
            return
        route.fulfill(status=200, content_type="application/json", body=json.dumps(_state()))

    page.route("**/ceremony/prompter/state", state)
    page.route("**/ceremony-prompter", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=PAGE.read_text(encoding="utf-8")))
    try:
        page.goto("http://prompter.test/ceremony-prompter")
        page.wait_for_function("document.getElementById('nowTh').textContent.includes('ยังไม่ได้เข้าสู่ระบบ')")
        signed["in"] = True
        page.wait_for_function("document.getElementById('badge').textContent.startsWith('SCRIPT')",
                               timeout=int(re.search(r"DENIED_POLL_MS = (\d+)", PAGE.read_text(encoding="utf-8")).group(1)) + 4000)
    finally:
        page.close()


def test_a_file_the_robot_cannot_read_is_said_as_such_not_as_the_wifi(chromium):     # noqa: F811
    """Review 27 Nov evening: the server's {"ok": false, "error": "unreadable"} was shown as "Connection lost -- check the
    iPad's Wi-Fi", which sends staff to the wrong place."""
    page = chromium.new_page(viewport={"width": 1180, "height": 820})
    page.route("**/ceremony/prompter/state", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps({"ok": False, "error": "unreadable"})))
    page.route("**/ceremony-prompter", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=PAGE.read_text(encoding="utf-8")))
    try:
        page.goto("http://prompter.test/ceremony-prompter")
        page.wait_for_function("document.getElementById('nowTh').textContent.includes('อ่านไฟล์บท')")
        page.wait_for_timeout(4000)                                  # (past LOST_AFTER_MS: still not "the Wi-Fi")
        assert "Wi-Fi ของไอแพด" not in page.text_content("#nowTh")
    finally:
        page.close()


def test_the_question_is_fitted_again_when_its_box_changes():
    """Review 27 Nov evening (portrait): the NOW panel wraps to more lines as it changes and the question's box shrinks;
    the fit is keyed on the box, not the window."""
    text = PAGE.read_text(encoding="utf-8")
    assert text.count('qb.clientWidth + "x" + qb.clientHeight') == 2
    assert "window.innerWidth + \"x\" + window.innerHeight" not in text


# ---- the page in a browser ------------------------------------------------------------------------------------------

def _state(**over) -> dict:
    doc = {"ok": True, "server_time": time.time(), "enabled": True,
           "mode": {"on": True, "default": False, "changed_at": None, "en": "Script only", "th": "ตามบท"},
           "next": {"cue": "s05_l03", "no": 8, "topic_en": "A room for a family",
                    "say": json.loads(PROMPTER_FILE.read_text(encoding="utf-8"))["lines"]["s05_l03"]["say"],
                    "hint_th": "สมมติเป็นลูกค้าหาห้องให้ครอบครัว", "note_en": None, "no_name": False},
           "then": {"cue": "s05_l06", "no": 9, "topic_en": "Your answer: a sea view",
                    "say": "I would like a room with a [sea view].", "hint_th": None, "note_en": None, "no_name": True},
           "progress": {"no": 8, "total": 17, "done": 7}, "after_all": None, "follow": {"on": True, "paused": False},
           "now": {"kind": "listening", "en": "Listening — ask the next question", "th": "Emma ฟังอยู่"}, "alerts": []}
    doc.update(over)
    return doc


@pytest.mark.parametrize("size", [(1180, 820), (820, 1180), (390, 844)])
def test_the_page_never_scrolls_and_keeps_the_last_prompt_when_the_link_drops(chromium, size):  # noqa: F811
    ctx = chromium.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    up = {"ok": True}

    def answer(route):
        if not up["ok"]:
            return route.abort()
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(_state()))

    page.route("**/ceremony/prompter/state", answer)
    page.route("**/ceremony-prompter", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=PAGE.read_text(encoding="utf-8")))
    try:
        page.goto("http://prompter.test/ceremony-prompter")
        page.wait_for_function("document.getElementById('topic').textContent === 'A room for a family'")
        marks = page.eval_on_selector_all("#q mark", "els => els.map(e => e.textContent)")
        assert marks == ["room for my family", "recommend"]
        assert page.eval_on_selector_all("#q .nm", "els => els.map(e => e.textContent)") == ["Emma"]
        fits = page.evaluate("""() => {
            const d = document.documentElement, box = document.getElementById('qbox'), p = document.getElementById('q');
            return [d.scrollHeight <= innerHeight + 1, d.scrollWidth <= innerWidth + 1,
                    p.scrollHeight <= box.clientHeight + 1, parseFloat(getComputedStyle(p).fontSize)]; }""")
        assert fits[:3] == [True, True, True], fits
        assert fits[3] >= 26, fits                                   # (readable from the stage, not shrunk to fit)
        up["ok"] = False
        page.wait_for_function("document.getElementById('now').classList.contains('k-lost')", timeout=8000)
        assert "Connection lost" in page.text_content("#nowEn")
        assert page.text_content("#topic") == "A room for a family"   # the last prompt stays
        assert "room for my family" in page.text_content("#q")
    finally:
        ctx.close()


def test_the_page_puts_no_server_word_through_innerhtml():
    text = PAGE.read_text(encoding="utf-8")
    script = text[text.index("<script>"):]
    assert "innerHTML" not in script and "insertAdjacentHTML" not in script and "document.write" not in script
    # (the state has no field of anybody's words; the page asks for none either)
    assert "transcript" not in script
    assert not re.search(r"\.(utt|words|ans|said|text|caption|heard_text)\b", script)
