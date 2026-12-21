"""STORIES_BRIEF: answer short first (owner 7 Dec 2026: "แก้เรื่องบทและการคุยให้มันสมูท และตอบได้ตรงคำถาม"; asked,
chose "ตอบสั้นก่อน ค่อยเล่าเมื่อขอ"). Robot 4-5 Dec: "Water Lagoon" -> 824 characters of the site plan, "BIOGENESIS" ->
517. The server reads the guest's own words (heard -- the model still picks the topic only) and decides only whether to
answer short; she picks the answering line(s) from the approved ones (review 7 Dec: the server picking lines by shared
words chose wrong across the real catalog). Short = the page shows the overview at once. The follow-up after silence
offers the rest once; a yes, words asking to be told / shown / listed, a floor picked from the story before, or a tap
tell it all. The fixture catalog is scripts/story_fixture.py.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app import heard, session, stories
from app.config import settings
from tests.test_stories import _built, approved, catalog_dir  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def brief(approved, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "stories_brief", True)
    who = object()
    heard.bind_session(who)
    yield who
    heard.bind_session(None)


def ask(who, text):
    heard.mark_activity(who)
    heard.record(text, who)


# ---- short or whole: the guest's words -------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Sky Pool", "BIOGENESIS", "Water Lagoon",               # a bare name
    "สตูดิโอขนาดเท่าไหร่", "สตูดิโอขนาดเท่าไหร่คะ",            # one narrow question (a polite ending must not hide it:
    "location อยู่ไหนคะ",                                    # the tokenizer cut "ไหนคะ" into "ไห" + "นคะ", live 7 Dec)
    "How big is a one bedroom?", "Is there a gym?", "มีซาวน่าไหม", "How far is the airport?",
    # one thing asked with what/which/who (second review: told whole, 512-814 characters)
    "What floor is the gym on?", "What is the depth of the lagoon?", "Which floor is the Sky Pool on?", "Who is the CFO?",
])
def test_a_bare_name_or_one_narrow_question_is_answered_short(approved, text):  # noqa: F811
    assert stories.brief_wanted(stories.available()["fx_room_types"], text) is True


@pytest.mark.parametrize("text", [
    "มีห้องแบบไหนบ้าง", "ชั้นใต้ดินมีอะไรบ้าง",                # a list
    "เล่าเรื่องห้องให้ฟังหน่อย", "ขอดูแบบห้องทั้งหมด", "Tell me about the room types",
    "Can you show me the rooms?", "Please explain the room types to me",
    "What saunas are there?", "What's in the basement?", "Who are the executives?",   # review 7 Dec: cut at the colon
    "What room types do you have?", "What kinds of rooms?",
    "ส่วนกลางมีอะไร", "สระมีอะไร", "มีห้องแบบไหน",                # a list in Thai with no "บ้าง" (second review)
    "ห้องใหญ่สุดกี่ตารางเมตร", "What is the biggest room?",     # a superlative: the end of a list
    "I would like to know everything about the rooms here in this project",
    "", "ค่ะ", "Emma",
])
def test_asking_to_be_told_shown_or_for_a_list_gets_the_whole_story(approved, text):  # noqa: F811
    assert stories.brief_wanted(stories.available()["fx_room_types"], text) is False


def test_a_floor_picked_from_the_story_just_told_is_told_whole(approved):  # noqa: F811
    """Review 7 Dec: the facilities overview asks which floor; "Basement" / "ชั้น G" are bare names, and the floor's
    story got one line. A pick of the last story's own next story is that story in full."""
    offered = stories.available()
    ground = offered["fx_ground"]
    assert stories.brief_wanted(ground, "ชั้น G") is True
    assert stories.brief_wanted(ground, "ชั้น G", offered=offered, last="fx_facilities") is False


def test_a_yes_after_the_short_answer_is_the_whole_story(approved):  # noqa: F811
    story = stories.available()["fx_room_types"]
    for yes in ("Yes please", "อยากฟังค่ะ", "ได้ค่ะ", "Sure"):
        assert stories.brief_wanted(story, yes, answered_short="fx_room_types") is False, yes
    # a new narrow question about the same story is short again (review 7 Dec: it got all nine lines), a short one too
    # (second review: "How deep?" / "ลึกเท่าไหร่" counted as a yes)
    for ask_more in ("หนึ่งห้องนอนกี่ตารางเมตร", "How big?", "ใหญ่แค่ไหน", "อยากรู้ว่าใหญ่แค่ไหน"):
        assert stories.brief_wanted(story, ask_more, answered_short="fx_room_types") is True, ask_more


def test_a_menu_story_is_told_whole(approved):  # noqa: F811
    """Second review: "ส่วนกลางมีอะไร" / a bare "Facilities" got two lines of the overview, its floors and its own
    question cut. A story whose taps lead to other stories is a menu."""
    offered = stories.available()
    assert stories.brief_wanted(offered["fx_facilities"], "Facilities", offered=offered) is False
    assert stories.brief_wanted(offered["fx_room_types"], "Studio", offered=offered) is True   # taps lead to a tool
    # related-story buttons are not a menu: 63 of the 64 approved stories end with them, and that first rule made
    # every one of them whole (fx_ground's tap leads back to the floors)
    assert stories.brief_wanted(offered["fx_ground"], "Biogenesis", offered=offered) is True


def test_a_measure_of_every_room_is_the_whole_list(approved):  # noqa: F811
    """7 Dec, the approved room types story: "ห้องกี่ตารางเมตร" got the studio and one-bedroom lines and no
    two-bedroom. A measure asked of the rooms in general, on more lines than a short answer holds, is a list."""
    story = stories.available()["fx_room_types"]
    for every in ("ห้องกี่ตารางเมตร", "ห้องขนาดเท่าไหร่", "How big are the rooms?", "What sizes are the rooms?",
                  # the project's name is not one item named (review 7 Dec)
                  "How big are the rooms at Embassy World?", "Embassy World ห้องกี่ตารางเมตร",
                  "ห้องที่ Embassy World กี่ตารางเมตร"):
        assert stories.brief_wanted(story, every) is False, every
    for one in ("สตูดิโอกี่ตารางเมตร", "How big is the studio?", "สองห้องนอนใหญ่แค่ไหน", "ห้องสตูดิโอกี่ตารางเมตร",
                "How big is the studio room?"):
        assert stories.brief_wanted(story, one) is True, one
    # no word for every item: one answer ("สูงกี่เมตร", "ใกล้ทะเลไหม" on their own stories)
    assert stories.brief_wanted(story, "ใหญ่แค่ไหน") is True


_RUN_ON = [
    {"th": "แนวคิดของเราคือชีวิตที่ดีกว่า", "en": "Our idea is a better life."},
    {"th": "มี Water Lagoon กลางโครงการ", "en": "Here, a Water Lagoon sits in the middle,"},
    {"th": "และติดสวนสาธารณะ", "en": "and we are next to a public park,"},
    {"th": "มีที่ออกกำลังกาย", "en": "with places to work out,"},
    {"th": "และ Junior World ให้เด็กๆ", "en": "and Junior World, where children can play."},
    {"th": "แล้วมีแอป Embassy AI", "en": "Then technology, like the Embassy AI app, helps."},
]


@pytest.mark.parametrize("text", ["Embassy World", "เอ็มบาสซี่ เวิลด์", "โครงการ Embassy World"])
def test_the_projects_own_name_picks_no_line(text):
    """Replay of the 4-7 Dec robot log: a bare "Embassy World" got "...and Junior World, where children can play." and
    "...like the Embassy AI app..." -- the lines sharing a word with the name. The opening answers it."""
    picked = stories.brief_lines({"lines": _RUN_ON}, text)
    assert picked[:3] == [0, 1, 2] and 5 not in picked, picked


def test_a_line_that_starts_mid_sentence_brings_its_start():
    picked = stories.brief_lines({"lines": _RUN_ON}, "Junior World")
    assert {1, 2, 3, 4} <= set(picked), "the sentence starts at line 1, three lines before: %s" % picked


def test_no_short_answer_of_the_real_catalog_starts_mid_sentence():
    """Every story of the approved catalog, asked each of its own listed questions: a short answer never opens on a
    line whose sentence began in the line before (the English line ends on , : ; or a dash)."""
    import json
    path = ROOT / "data" / "projects" / "embassy_world" / "stories" / "stories.json"
    bad = []
    for story in json.loads(path.read_text(encoding="utf-8"))["stories"]:
        lines = story.get("lines") or []
        for q in (story.get("questions_th") or []) + (story.get("questions_en") or []) + ["Embassy World"]:
            picked = stories.brief_lines(story, q)
            bad += [(story["id"], q, k) for k in picked if k and k - 1 not in picked and stories._runs_on(lines[k - 1])]
            # ...nor stops on a line whose sentence goes on (review 7 Dec: "Is there a monorail?" stopped at
            # "Pattaya is also planning a monorail," -- the opening's 4-line sentence had used up the cap)
            bad += [(story["id"], q, k, "end") for k in picked
                    if k + 1 < len(lines) and k + 1 not in picked and stories._runs_on(lines[k])]
    assert not bad, bad[:5]


def test_the_line_the_guest_asked_about_wins_the_room():
    lines = [{"th": "จากที่นี่ไปพัทยากลาง 12 นาที", "en": "From here, Central Pattaya is 12 minutes,"},
             {"th": "เทอร์มินอล 21 ใกล้กัน", "en": "Terminal 21 about the same,"},
             {"th": "อู่ตะเภา 30 นาที", "en": "U-Tapao about 30 minutes,"},
             {"th": "และสุวรรณภูมิชั่วโมงครึ่ง", "en": "and Suvarnabhumi an hour and a half."},
             {"th": "พัทยากำลังจะมีโมโนเรล", "en": "Pattaya is also planning a monorail,"},
             {"th": "และรถไฟความเร็วสูง", "en": "and a high-speed rail."}]
    assert stories.brief_lines({"questions_en": ["Is there a monorail?"], "lines": lines}, "Is there a monorail?") == [4, 5]
    # both sentences carry the guest's words and do not fit side by side: together they are the story, told whole
    assert stories.brief_lines({"lines": lines}, "U-Tapao and the monorail?") == [0, 1, 2, 3, 4, 5]


def test_the_rare_word_of_the_question_beats_the_storys_topic_word():
    """Second review 7 Dec, the catalog's own questions: "What does the Park view mean?" got the Garden line -- "view"
    and "mean" on the opening tied "park" on its own line, and a tie goes to the earlier line. A word counts by how
    rare it is in the story."""
    lines = [{"th": "แต่ละวิวมีความหมาย", "en": "Each view label means what you see."},
             {"th": "วิวสวนคือสวนในโครงการ", "en": "Garden view means the gardens inside."},
             {"th": "วิวทะเลสาบคือลากูน", "en": "Lagoon view means the Water Lagoon."},
             {"th": "วิวสวนสาธารณะคือสวนหนองโพรง", "en": "Park view means Nong Phrong park."},
             {"th": "วิวเมืองคือเมือง", "en": "City view means the town."}]
    picked = stories.brief_lines({"lines": lines}, "What does the Park view mean?")
    assert 3 in picked, picked
    lines2 = [{"th": "บันจี้ยิมอยู่ชั้น G", "en": "Bungee Gym is on the ground floor."},
              {"th": "บันจี้ยิมใช้สายรัด", "en": "Bungee Gym uses a harness."},
              {"th": "เหมาะกับทุกวัย", "en": "It suits every age."},
              {"th": "เผาผลาญ 600 ถึง 700 แคลอรี่", "en": "A class burns around 600 to 700 calories."}]
    assert 3 in stories.brief_lines({"lines": lines2}, "How many calories does Bungee Gym burn?")


def test_the_projects_name_takes_its_ti_but_not_the_ti_of_a_word():
    """Second review 7 Dec: "พื้นที่โครงการ Embassy World" lost the ที่ of พื้นที่ (area)."""
    strip = stories._OWN_NAME_PHRASE.sub
    assert "พื้นที่" in strip(" ", "พื้นที่โครงการ Embassy World ใหญ่แค่ไหน")
    assert "สถานที่" in strip(" ", "สถานที่ Embassy World อยู่ไหน")
    assert strip(" ", "ห้องที่ Embassy World กี่ตารางเมตร").split() == ["ห้อง", "กี่ตารางเมตร"]
    assert "at" not in strip(" ", "How big are the rooms at Embassy World?").split()


def test_a_line_with_no_end_mark_runs_on():
    """Review 7 Dec: "about 224 spaces for cars" and "801 one-bedrooms" end on no mark and are mid-sentence;
    "สตูดิโอมีกี่ห้อง" stopped before "and 148 two-bedrooms."."""
    assert stories._runs_on({"en": "801 one-bedrooms"}) and stories._runs_on({"en": "about 224 spaces for cars"})
    assert not stories._runs_on({"en": "and 148 two-bedrooms."}) and not stories._runs_on({"en": 'He said "yes."'})
    assert not stories._runs_on({"en": ""}), "an empty line ends nothing"


def test_a_short_answer_that_is_every_line_is_told_whole(brief):
    """facilities_basement is one sentence of seven lines: "Is there a spa?" picked all of it and still flagged it
    short -- the page jumped to the end and the follow-up offered "the rest" of nothing (review 7 Dec)."""
    story = {"id": "one_sentence", "lines": [
        {"th": "ชั้นใต้ดินมี Aqua Cinema", "en": "Down in the basement there's Aqua Cinema,"},
        {"th": "ซาวน่าเกลือ", "en": "a Himalayan Salt Sauna,"},
        {"th": "และ Ice Bath", "en": "and an Ice Bath."}]}
    ask(brief, "Is there a spa?")
    assert stories.brief_wanted(story, "Is there a spa?") is True
    assert stories._brief(story, {}) is None


def test_only_the_overview_of_the_real_catalog_is_a_menu():
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "data" / "projects" / "embassy_world" / "stories" / "stories.json"
    menus = [s["id"] for s in json.loads(path.read_text(encoding="utf-8"))["stories"] if stories._menu(s)]
    assert menus == ["facilities_overview"], "a new story that ends with a question is told whole: check it is a menu"


# ---- the tool result and the follow-up -------------------------------------------------------------------------------

def test_short_first_then_the_whole_story_on_a_yes(brief):
    ask(brief, "สตูดิโอขนาดเท่าไหร่")
    out = stories.tool_result("fx_room_types")
    said = [line["th"] for line in out["say"]]
    # the two likeliest lines, in story order -- she picks
    assert len(said) <= stories.BRIEF_MAX_LINES and "สตูดิโอ ขนาด 24 ถึง 29 ตารางเมตร" in said
    assert out["instruction"].startswith(stories.BRIEF + stories.INSTRUCTION_REST)
    assert "ครบทุกบรรทัด" not in out["instruction"]
    assert out["story"]["brief"] is True and len(out["story"]["beats"]) == 5
    assert stories.last_shown() is None, "a short answer is not 'just told': a search for the rest is handed back"
    offer = stories.brief_offer()
    assert "fx_room_types" in offer and "อยากฟังหรือดูเรื่องนี้เพิ่มไหม" in offer
    assert session.follow_up_text() == session.FOLLOW_UP_TEXT + offer
    ask(brief, "อยากฟังค่ะ")                              # the yes to the offer
    assert stories.brief_offer() == "", "the guest spoke: nothing to follow up"
    full = stories.tool_result("fx_room_types")
    assert full["instruction"].startswith(stories.INSTRUCTION) and "brief" not in full["story"]
    assert stories.last_shown() == "fx_room_types"


def test_the_offer_lasts_only_while_the_guest_says_nothing(brief):
    """Second review: the offer went stale after answers with no tool, and came again after a decline. (Not the
    two-line Sky Pool fixture: both its lines answer "Sky Pool", which is the whole story -- nothing to offer.)"""
    ask(brief, "สตูดิโอขนาดเท่าไหร่")
    stories.tool_result("fx_room_types")
    text = session.follow_up_text()
    assert text.startswith(session.FOLLOW_UP_TEXT) and "present_story หัวข้อ fx_room_types" in text
    ask(brief, "ไม่เป็นไรค่ะ")                            # a decline, or any other words
    assert session.follow_up_text() == session.FOLLOW_UP_TEXT


def test_another_answer_or_an_unheard_story_leaves_nothing_to_offer(brief):
    ask(brief, "สตูดิโอขนาดเท่าไหร่")
    stories.tool_result("fx_room_types")
    stories.note_other_answer()                          # a search answered next (knowledge.search_condo_info)
    assert stories.brief_offer() == ""
    ask(brief, "สตูดิโอขนาดเท่าไหร่")
    stories.tool_result("fx_room_types")
    stories.unmark_told("fx_room_types")                   # her reply never played
    assert stories.brief_offer() == ""


def test_a_tap_or_old_words_tell_it_all(brief, monkeypatch):
    ask(brief, "สตูดิโอขนาดเท่าไหร่")
    heard.mark_activity(brief)                           # a tap: new activity, no caption (session._quick_ask)
    assert "brief" not in stories.tool_result("fx_room_types")["story"]
    heard.mark_activity(brief, now=0.0)
    heard.record("สตูดิโอขนาดเท่าไหร่", brief, now=1.0)
    monkeypatch.setattr(heard.time, "monotonic", lambda: 1.0 + stories.BRIEF_CAPTION_S + 1)
    assert "brief" not in stories.tool_result("fx_room_types")["story"]


def test_off_every_story_is_told_whole(approved):  # noqa: F811
    assert settings.stories_brief is False, "the switch is the robot's (robot.env)"
    who = object()
    heard.bind_session(who)
    try:
        ask(who, "สตูดิโอขนาดเท่าไหร่")
        out = stories.tool_result("fx_room_types")
    finally:
        heard.bind_session(None)
    assert out["instruction"].startswith(stories.INSTRUCTION) and "brief" not in out["story"]
    assert stories.brief_offer() == ""


def test_the_search_clears_the_offer_and_the_page_goes_to_the_overview():
    knowledge = (ROOT / "app" / "tools" / "knowledge.py").read_text(encoding="utf-8")
    assert "stories.note_other_answer()" in knowledge
    engine = (ROOT / "client" / "assets" / "emma-story.js").read_text(encoding="utf-8")
    assert "if (reducedMotion() || data.brief) { this.toEnd(true); return; }" in engine
    # ...and its report says "answered short", not "cut by the guest" (second review: every one counted as cut)
    assert "interrupted: !!interrupted && !this.data.brief, brief: !!this.data.brief" in engine


def test_robot_env_turns_it_on():
    env = (ROOT / "data" / "robot-server" / "robot.env").read_text("utf-8")
    lines = [line.strip() for line in env.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert "STORIES_BRIEF=true" in lines and "STORIES_ENABLED=true" in lines


@pytest.mark.parametrize("story,text,line", [
    ("fx_room_types", "สตูดิโอขนาดเท่าไหร่", 1),
    ("fx_room_types", "How big is a one bedroom?", 2),
    ("fx_room_types", "สองห้องนอนกี่ตารางเมตรคะ", 3),
    ("fx_room_types", "สองห้องนอนกี่ตารางเมตร", 3),       # "ตารางเมตร" is one word to the tokenizer (second review)
    ("fx_ground", "Is there a Junior World?", 4),        # a list story's item: its own line, not the opening
    ("fx_ground", "มี Junior World ไหม", 4),
    ("fx_sky_pool", "Sky Pool อยู่ชั้นไหน", 0),
])
def test_the_candidate_lines_hold_the_answer(approved, story, text, line):  # noqa: F811
    picked = stories.brief_lines(stories.available()[story], text)
    assert line in picked and stories.BRIEF_CANDIDATES <= len(picked) <= stories.BRIEF_MAX_LINES
    assert picked == sorted(picked)


def test_a_line_cut_mid_sentence_takes_the_lines_that_finish_it():
    """Live 7 Dec: "มีซาวน่าไหม" -> "...มีซาวน่าสามแบบค่ะ ซาวน่าเกลือหิมาลัย" -- "three kinds of sauna:" and the first of
    the three. The candidate lines run on to the end of the sentence (the English line's punctuation)."""
    story = {"id": "x", "questions_en": ["Is there a sauna?"], "lines": [
        {"th": "ชั้นใต้ดินมีซาวน่าสามแบบ", "en": "The basement has three kinds of sauna:"},
        {"th": "ซาวน่าเกลือ", "en": "a salt sauna,"},
        {"th": "ซาวน่าเตียงแขวน", "en": "a swing sauna,"},
        {"th": "และซาวน่าหิน", "en": "and a stone sauna."},
        {"th": "ห้องอาบน้ำเย็นอยู่ข้างกัน", "en": "The ice bath is next door."},
    ]}
    assert stories.brief_lines(story, "มีซาวน่าไหม") == [0, 1, 2, 3]
