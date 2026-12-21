"""The lobby's lights by voice (app/lobby_lights.py, app/tools/lights.py; owner 3 Dec 2026). No Shelly: the
switch is event_tour._switch, replaced here by a fake that says what a relay would read back."""
from __future__ import annotations

import asyncio
import json

import pytest

from app import event_tour, heard, lobby_lights, turnlog
from app.config import settings

TABLE = ("counter|192.168.79.61/0|ไฟเคาน์เตอร์|counter lights;globe|192.168.79.61/1|ไฟฝั่งลูกโลก|by the globe;"
         "around|192.168.79.62/0|ไฟรอบๆ|all round")


def _tool():
    import importlib

    import app.tools.lights as module
    import app.tools.registry as reg

    entry = reg.get("lobby_lights")
    if entry is None or entry.handler is not module.lobby_lights:
        reg._REGISTRY.pop("lobby_lights", None)
        importlib.reload(module)
        entry = reg.get("lobby_lights")
    return entry


@pytest.fixture
def lights(monkeypatch):
    monkeypatch.setattr(settings, "lobby_lights", TABLE)
    monkeypatch.setattr(settings, "tool_groups", "knowledge,lights")
    lobby_lights.forget_asked()
    switched: list[tuple[str, int, bool]] = []
    answers: dict = {"state": None}

    def switch(ip, ch, on):
        switched.append((ip, ch, on))
        state = answers["state"] or ("on" if on else "off")
        if callable(state):
            state = state(ip, ch, on)
        return {"ip": ip, "ch": ch, "state": state}

    monkeypatch.setattr(event_tour, "_switch", switch)
    session = object()
    heard.bind_session(session)
    yield {"switched": switched, "answers": answers, "session": session}
    lobby_lights.forget_asked()
    heard.bind_session(None)
    event_tour.reset_lights_status()          # the real relays' addresses must not stay "off" for later tests


def say(session, text):
    heard.mark_activity(session)
    heard.record(text, session)


def run(action, which="all"):
    from app.tools import lights as module

    _tool()
    return asyncio.run(module.lobby_lights(action, which))


# ---- the table -------------------------------------------------------------------------------------------------

def test_the_table_reads_ids_addresses_and_names_and_skips_what_does_not_read():
    t = lobby_lights.table(TABLE)
    assert list(t) == ["counter", "globe", "around"]
    assert t["counter"] == {"targets": [("192.168.79.61", 0)], "th": "ไฟเคาน์เตอร์", "en": "counter lights"}
    bad = ("all|192.168.79.61/0|x;Bad Id|192.168.79.61/0|x;public|8.8.8.8/0|x;ch9|192.168.79.61/9|x;"
           "loop|127.0.0.1/0|x;ok|10.0.0.5/1,10.0.0.5/2|ห้อง")
    assert list(lobby_lights.table(bad)) == ["ok"]           # "all" is taken; an address the robot may not fetch: out
    assert lobby_lights.table(bad)["ok"]["targets"] == [("10.0.0.5", 1), ("10.0.0.5", 2)]
    assert lobby_lights.table("") == {}


# ---- heard, not guessed ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,on", [
    ("เปิดไฟหน่อย", True), ("ช่วยปิดไฟล็อบบี้ให้หน่อยค่ะ", False), ("ดับไฟ", False), ("เปิดไฟรอบๆ", True),
    ("Emma, turn off the lights please", False), ("Turn the lights on", True), ("Can you turn on the lights?", True),
    ("开灯", True), ("请关灯", False),
])
def test_the_guests_own_words_ask(text, on):
    assert lobby_lights.asks_for(text, on) is True
    assert lobby_lights.asks_for(text, not on) is False


@pytest.mark.parametrize("text", [
    "ไฟฟ้าดับ", "อย่าปิดไฟนะ", "ไม่ต้องเปิดไฟ", "ใครปิดไฟ", "เดี๋ยวค่อยปิดไฟทีหลัง", "ไฟสว่างดี",
    "Don't turn off the lights", "Who turned off the lights?", "Why are the lights off",
    "Emma, you will turn off the lights later.", "Please do not switch on the light", "ราคาเท่าไหร่", "",
    # review 3 Dec: questions about the lights, a future, the buyer's own room or app, her own question heard back
    "ปิดไฟกี่โมง", "ไฟเปิดอยู่ไหม", "Are the lights on?", "What time do you turn off the lights?",
    "สมาร์ทโฮมเปิดปิดไฟได้ไหม", "Can I turn the lights on in my unit with my phone?", "ห้องนี้ปิดไฟเองอัตโนมัติไหม",
    "พอพิธีจบเดี๋ยวน้องเอ็มม่าจะปิดไฟให้นะครับ", "Emma, you'll turn the lights off after the speech, right?",
    "จะให้ปิดไฟไหม", "Would you like me to turn off the lights?", "ปิดไฟแล้ว",
    # Chinese: 关 inside 关于, 开 inside 离开 / 开发商 (one character is no word)
    "关于这个灯光", "开发商的灯光", "离开的时候灯", "不要关灯",
    # 4 Dec: the buyer's own rooms are words of their own (ห้องนอน), and questions with no ไหม
    "ปิดไฟห้องนอนได้ไหม", "ไฟในห้องน้ำปิดเองไหม", "ไฟที่นี่เปิดตลอดเลยหรือ", "ระบบเปิดปิดไฟเป็นแบบไหน", "ค่าไฟเท่าไหร่",
])
def test_talk_about_the_lights_is_not_a_request(text):
    assert lobby_lights.asks_for(text, True) is False
    assert lobby_lights.asks_for(text, False) is False


# ---- who sees the tool -----------------------------------------------------------------------------------------

def test_the_tool_is_the_robot_faces_on_a_sales_call_with_the_table_and_the_group(lights, monkeypatch):
    import app.tools.registry as reg

    entry = _tool()
    assert entry.group == "lights"
    face = reg.robot_face_session.set(object())
    try:
        assert reg.allowed(entry) is True
        # (the Event app's prompt says staff run the lights: never both)
        for profile, ok in (("condo", True), ("event", False), ("ceremony", False), ("joke", False), ("emma", False)):
            token = reg.session_profile.set(profile)
            try:
                assert reg.allowed(entry) is ok, profile
            finally:
                reg.session_profile.reset(token)
        monkeypatch.setattr(settings, "tool_groups", "knowledge")
        assert reg.allowed(entry) is False                     # opt-in group
        monkeypatch.setattr(settings, "tool_groups", "")
        assert reg.allowed(entry) is False                     # blank = the sales room's default: not loaded
        monkeypatch.setattr(settings, "tool_groups", "knowledge,lights")
        monkeypatch.setattr(settings, "lobby_lights", "")
        assert reg.allowed(entry) is False                     # no table, no tool
    finally:
        reg.robot_face_session.reset(face)
    monkeypatch.setattr(settings, "lobby_lights", TABLE)
    assert reg.allowed(entry) is False                         # a desktop tab is not the robot


def test_the_model_names_a_light_never_an_address(lights):
    from app.tools import lights as module

    description, params = module._declare()
    assert params["properties"]["which"]["enum"] == ["all", "counter", "globe", "around"]
    assert params["properties"]["action"]["enum"] == ["on", "off"]
    assert "192.168" not in json.dumps(params) + description
    assert "ไฟเคาน์เตอร์" in description


def test_the_prompt_line_comes_and_goes_with_the_tool(lights, monkeypatch):
    import app.tools.registry as reg
    from app import prompts

    _tool()
    face = reg.robot_face_session.set(object())
    try:
        with_tool = prompts._robot_face_block()
        assert prompts.LIGHTS_FACE_LINE in with_tool and "ไฟล็อบบี้ได้ตรงๆ" in with_tool
        monkeypatch.setattr(settings, "lobby_lights", "")
        without = prompts._robot_face_block()
        assert prompts.LIGHTS_FACE_LINE not in without and "lobby_lights" not in without
        assert "ตอบคำถามเรื่องกล้องและจับมือได้ตรงๆ" in without     # the line as it was, byte for byte
    finally:
        reg.robot_face_session.reset(face)


# ---- switching -------------------------------------------------------------------------------------------------

def test_off_by_the_guests_word_switches_every_light_and_says_what_the_switches_read_back(lights):
    rows = []
    real = turnlog.record
    turnlog.record = lambda event, **f: rows.append((event, f))
    try:
        say(lights["session"], "ช่วยปิดไฟให้หน่อยค่ะ")
        out = run("off")
    finally:
        turnlog.record = real
    assert out["ok"] is True and out["hardware"] == "ok" and out["done"] == 3
    assert sorted(lights["switched"]) == [("192.168.79.61", 0, False), ("192.168.79.61", 1, False),
                                          ("192.168.79.62", 0, False)]
    row = [f for e, f in rows if e == "lobby_lights"][0]
    assert row["state"] == "done" and row["want"] == "off" and row["of"] == 3
    assert event_tour.lights_switched("off") is not None


def test_one_light_by_its_id(lights):
    say(lights["session"], "turn on the counter lights please")
    out = run("on", "counter")
    assert out["ok"] is True and lights["switched"] == [("192.168.79.61", 0, True)]
    assert "ไฟเคาน์เตอร์" in out["instruction"]


def test_without_the_guests_word_she_asks_and_a_yes_does_it(lights):
    s = lights["session"]
    out = run("off")                                     # nothing heard
    assert out["reason"] == "not_heard" and lights["switched"] == []
    assert "ห้ามบอกว่าทำแล้ว" in out["instruction"]
    say(s, "ใช่ค่ะ")
    assert run("off")["ok"] is True and len(lights["switched"]) == 3


def test_a_yes_to_the_other_way_or_with_no_question_is_nothing(lights):
    s = lights["session"]
    run("on")                                            # she asked about ON
    say(s, "ใช่ค่ะ")
    assert run("off")["ok"] is False and lights["switched"] == []
    lobby_lights.forget_asked()
    say(s, "ok")
    assert run("on")["ok"] is False and lights["switched"] == []


def test_talk_about_the_lights_switches_nothing(lights):
    for text in ("ใครปิดไฟ", "Who turned off the lights?", "Emma, you will turn off the lights later.", "ไฟฟ้าดับ"):
        say(lights["session"], text)
        assert run("off")["ok"] is False, text
    assert lights["switched"] == []


def test_one_sentence_switches_once(lights):
    say(lights["session"], "ปิดไฟ")
    assert run("off")["ok"] is True
    assert run("off")["reason"] == "not_heard"           # the model trying again on the same words
    assert len(lights["switched"]) == 3


def _words_then_a_wordless_sound(s, ended_ago):
    """Robot 5 Dec 11:13: "ปิด ไฟ" (caption), then a segment of sound that ended `ended_ago` s ago with no words."""
    import time

    t = time.monotonic()
    heard.mark_activity(s, now=t - 6)
    heard.record("ปิด ไฟ", s, now=t - 5)
    heard.mark_activity(s, now=t - 4)
    heard.mark_activity_end(s, now=t - ended_ago)


def test_a_sound_after_the_words_with_no_words_of_its_own_does_not_void_them(lights):
    """Robot 5 Dec 11:13:20: "ปิด ไฟ" heard, then 3 s of sound with no caption; her call was refused `not_heard` and she
    asked "ปิดไฟดวงไหน". Once that sound has ended a second ago with no words, the lights read the words before it --
    motion never does."""
    s = lights["session"]
    _words_then_a_wordless_sound(s, ended_ago=2.0)
    assert heard.caption_for() is None, "motion's guard is as it was"
    assert heard.wordless_wait() == 0.0
    assert run("off")["ok"] is True and len(lights["switched"]) == 3
    assert run("off")["reason"] == "not_heard", "still spent once"


def test_the_call_waits_for_the_sound_to_settle(lights):
    """The call came 1 s after the sound ended on 5 Dec: the words of a sound land up to ~1 s after its end (p90), so
    the tool waits out WORDLESS_AFTER_S from the end before it reads past it."""
    s = lights["session"]
    _words_then_a_wordless_sound(s, ended_ago=0.3)
    assert 0.5 < heard.wordless_wait() <= heard.WORDLESS_AFTER_S
    assert run("off")["ok"] is True and len(lights["switched"]) == 3


def test_words_that_land_while_it_waits_are_the_ones_read(lights, monkeypatch):
    s = lights["session"]
    _words_then_a_wordless_sound(s, ended_ago=0.3)
    import app.tools.lights as module

    async def words_land(_seconds):
        heard.record("เดี๋ยวก่อน ไม่ต้องปิดนะ", s)       # the later segment's caption, late
    monkeypatch.setattr(module.asyncio, "sleep", words_land)
    assert run("off")["ok"] is False and lights["switched"] == []


def test_a_sound_still_going_or_a_tap_voids_the_words(lights, monkeypatch):
    s = lights["session"]
    say(s, "ปิดไฟ")
    heard.mark_activity(s)                               # a segment opened and never ended (or a tap: no end either)
    assert heard.wordless_wait() == 2.0
    import app.tools.lights as module

    async def no_wait(_seconds):
        return None
    monkeypatch.setattr(module.asyncio, "sleep", no_wait)
    assert run("off")["reason"] == "not_heard" and lights["switched"] == []


def test_words_in_the_later_segment_are_the_ones_read(lights):
    s = lights["session"]
    say(s, "ปิดไฟ")
    say(s, "เดี๋ยวก่อน ไม่ต้องปิดนะ")                       # the later segment did bring words
    assert run("off")["ok"] is False and lights["switched"] == []


def test_an_unknown_light_is_asked_about_never_guessed(lights):
    say(lights["session"], "ปิดไฟห้องน้ำ")
    out = run("off", "toilet")
    assert out["ok"] is False and out["error"] == "unknown light" and lights["switched"] == []


@pytest.mark.parametrize("state,hardware,said_done", [
    (lambda ip, ch, on: "off" if ch == 0 else "failed", "partial", False),
    ("sent", "sent", False),
    ("failed", "failed", False),
])
def test_never_done_unless_every_switch_read_it_back(lights, state, hardware, said_done):
    lights["answers"]["state"] = state
    say(lights["session"], "ปิดไฟ")
    out = run("off")
    assert out["ok"] is False and out["hardware"] == hardware
    assert "ห้ามบอก" in out["instruction"]


def test_a_switch_that_raises_is_a_failure_not_a_crash(lights, monkeypatch):
    def boom(ip, ch, on):
        raise OSError("no route")

    monkeypatch.setattr(event_tour, "_switch", boom)
    say(lights["session"], "เปิดไฟ")
    out = run("on")
    assert out["ok"] is False and out["hardware"] == "failed"


@pytest.mark.parametrize("answer", ["ไม่ครับ", "ไม่ค่ะ", "ไม่ใช่ค่ะ", "ไม่เป็นไรครับ", "เดี๋ยวก่อนครับ", "ยังครับ",
                                    "ไม่ได้ขอครับ", "No, please leave them on", "no", "ครับ", "ค่ะ", "please"])
def test_no_and_a_bare_polite_word_are_not_a_yes(lights, answer):
    """Review 3 Dec: ค่ะ / ครับ / please were yes words, so "ไม่ครับ" to her question switched every light off."""
    run("off")
    say(lights["session"], answer)
    assert run("off")["ok"] is False, answer
    assert lights["switched"] == []


def test_a_question_on_one_call_is_no_yes_on_the_next(lights):
    run("off")                                            # asked on this call
    other = object()
    heard.bind_session(other)                             # the next guest's call
    say(other, "ใช่ค่ะ")
    assert run("off")["ok"] is False and lights["switched"] == []


@pytest.mark.parametrize("text", ["ช่วยปิดไฟให้หน่อยได้ไหมคะ", "เอ็มม่า ปิดไฟ", "Could you please turn off the lights",
                                  "请关灯"])
def test_plain_requests_still_switch(lights, text):
    say(lights["session"], text)
    assert run("off")["ok"] is True, text


def _sentences(test) -> list:
    return list(next(m for m in test.pytestmark if m.name == "parametrize").args[1])


def test_the_same_once_the_tokenizer_has_learned_the_deck():
    """On the robot the slide index is always loaded, and the tokenizer then knows the deck's phrases: "สมาร์ทโฮม" was
    one word, the guard's สมาร์ท / โฮม never matched, and "สมาร์ทโฮมเปิดปิดไฟได้ไหม" switched the lobby off (4 Dec, found
    only because this file ran after one that had loaded the deck)."""
    from pathlib import Path

    from app.tools import retrieval

    doc = json.loads((Path(settings.slides_dir) / "index.json").read_text(encoding="utf-8"))
    slides = doc if isinstance(doc, list) else next(v for v in doc.values()
                                                    if isinstance(v, list) and v and isinstance(v[0], dict))
    words = [str(k) for s in slides for f in ("keywords_th", "keywords_en") for k in (s.get(f) or [])]
    assert "สมาร์ทโฮม" in words
    kept = retrieval._tokeniser, retrieval._tokeniser_ready
    try:
        assert retrieval.init_tokeniser(words)
        assert "สมาร์ทโฮม" in retrieval.tokenize("สมาร์ทโฮมเปิดปิดไฟได้ไหม")
        for text in _sentences(test_talk_about_the_lights_is_not_a_request):
            assert not lobby_lights.asks_for(text, True) and not lobby_lights.asks_for(text, False), text
        for text, on in _sentences(test_the_guests_own_words_ask):
            assert lobby_lights.asks_for(text, on) and not lobby_lights.asks_for(text, not on), text
        for text in ("ปิด ไฟ", "เปิดไฟแหน่เบาะ", "เปิดไฟหน้าเคาน์เตอร์ให้หน่อย", "เปิดไฟให้หมดเลย", "ปิดไฟฝั่งลูกโลก"):
            assert lobby_lights.asks_for(text, "เปิด" in text), text
    finally:
        retrieval._tokeniser, retrieval._tokeniser_ready = kept


def test_the_switches_are_kept_in_touch_read_only_and_only_when_there_are_any(lights, monkeypatch):
    """Robot 4 Dec 11:30: ten minutes after the last contact "เปิดไฟ" reached none of them; 90 s later, all."""
    rows, asked = [], []
    answers = {"192.168.79.61": True, "192.168.79.62": True}
    monkeypatch.setattr(turnlog, "record", lambda event, **f: rows.append((event, f)))
    monkeypatch.setattr(event_tour, "_probe", lambda ip: asked.append(ip) or {"ip": ip, "ok": answers[ip]})
    monkeypatch.setattr(lobby_lights, "WARM_S", 0.02)

    async def scenario():
        lobby_lights.start()
        await asyncio.sleep(0.15)
        answers["192.168.79.62"] = False
        await asyncio.sleep(0.15)
        lobby_lights.stop()
        n = len(asked)
        await asyncio.sleep(0.1)
        assert len(asked) == n                           # stopped is stopped

    asyncio.run(scenario())
    assert len(asked) > 4 and set(asked) == set(answers)  # one look per device, not per channel
    assert lights["switched"] == []                       # never a Set
    checks = [f for e, f in rows if e == "lobby_lights_check"]
    assert [c["answering"] for c in checks] == [2, 1]     # a row only when an answer changes
    monkeypatch.setattr(settings, "lobby_lights", "")
    lobby_lights.start()
    assert lobby_lights._warm["task"] is None
