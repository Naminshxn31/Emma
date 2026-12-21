"""The language memory (app/talk_lang.py) and three things the Emma Event logs of 29-30 Nov showed it getting wrong.

Every line here is invented, in the shape of what the robot heard (guest words stay off the repo):
* a sentence in another script that carries our Latin names (Emma, Embassy World, the facilities' English names)
  read English, and a Hebrew talk's story came out in English;
* "เอ็มม่าพูดภาษา X ได้ด้วย" -- a staff member telling a guest what she can do -- locked X for the talk;
* a staff member's Thai and a guest's English question, heard before she spoke again, were read as one Thai line.
"""
from app import talk_lang as tl


def _talk(*turns):
    t = tl.TalkLanguage()
    seen = []
    for line in turns:
        t.guest(line)
        seen.append(t.language())
        t.emma("(reply)")
    return t, seen


# ---- a sentence in another script with our Latin names in it -------------------------------------------------------

def test_a_hebrew_sentence_with_english_names_is_hebrew():
    assert tl.detect("Emma, ספרי לי על ה-Sky Pool.") == "he"
    assert tl.detect("אמה, מה יש ב-ground floor של Building A?") == "he"


def test_a_japanese_or_chinese_question_with_the_project_name_is_that_language():
    assert tl.detect("Water Lagoon はどこですか？") == "ja"
    assert tl.detect("我想了解 Embassy World 的游泳池。") == "zh"
    assert tl.detect("Emma 、Sky Pool は何階ですか?") == "ja"


def test_english_with_no_other_script_and_thai_with_names_are_as_before():
    assert tl.detect("Emma, can you speak Hebrew please?") == "en"
    assert tl.detect("What about the Sky Pool and the Water Lagoon?") == "en"
    assert tl.detect("อยากรู้เรื่อง Water Lagoon ค่ะ") == "th"
    assert tl.detect("Привет! Расскажите про Sky Pool.") == "ru"


def test_a_hebrew_line_with_a_floor_name_takes_the_talk_back_from_english():
    # 29 Nov's shape: a Hebrew talk, somebody's English line, then the guest again in Hebrew with an English
    # floor name -- read as names only it moved nothing, and the floor's story was told in English
    t, seen = _talk("שלום, אני רוצה לשמוע על המתקנים בפרויקט.",
                    "What should we see next? Is there anything else to look at?",
                    "Emma, ספרי לי על ה-ground floor.")
    assert seen == ["he", "en", "he"]
    assert "ฮีบรู" in t.note()


# ---- saying what she can do is no request ---------------------------------------------------------------------------

def test_saying_she_can_also_speak_a_language_asks_for_nothing():
    assert tl.asked_for("เอ็มม่าพูดภาษาญี่ปุ่นได้ด้วยนะ") == (None, False)
    assert tl.asked_for("น้องพูดภาษาจีนได้เก่งมาก") == (None, False)
    assert tl.asked_for("พูดภาษาจีนได้เหรอ") == (None, False)


def test_asking_her_for_the_language_is_still_a_request():
    assert tl.asked_for("พูดภาษาญี่ปุ่นหน่อย") == ("ja", False)
    assert tl.asked_for("พูดภาษาญี่ปุ่นได้เลย") == ("ja", False)
    assert tl.asked_for("พูดภาษาญี่ปุ่นได้ไหมคะ") == ("ja", False)      # Thai asks politely (unheld talk)


def test_a_statement_about_her_does_not_hold_a_talk_in_that_language():
    # the menu picked Chinese; a staff member tells a guest she also speaks Chinese; then a Thai question comes:
    # it is answered in Thai, as a whole Thai sentence moves a picked talk (30 Nov) -- the statement held nothing
    t = tl.TalkLanguage()
    t.pin("zh")
    t.guest("เอ็มม่าพูดภาษาจีนได้ด้วยนะ")
    t.emma("是的，我可以说中文。")
    t.guest("อยากทราบว่าโครงการนี้มีสระว่ายน้ำกี่สระคะ")
    assert t.language() == "th"


# ---- pieces in different scripts before she speaks again ------------------------------------------------------------

def test_staff_thai_then_a_guests_english_question_is_told_by_the_question():
    t = tl.TalkLanguage()
    t.guest("ขอพี่เปิดเสียงให้ดังขึ้นอีกนิดนึง")
    t.emma("ขอบคุณค่ะ")
    t.guest("ช่วยลดไฟตรงนั้นหน่อยนะ")          # staff again, before she speaks
    t.guest("Hey, could you tell me about the gym please?")
    assert t.language() == "en"


def test_a_guests_english_question_then_staff_thai_stays_english():
    t = tl.TalkLanguage()
    t.guest("What about the fitness centre? Is it open every day?")
    t.guest("ยังพูดได้อยู่เหรอเนี่ย")
    assert t.language() == "en"


def test_pieces_in_one_script_and_names_still_join_as_one_sentence():
    t = tl.TalkLanguage()
    t.guest("Ich möchte")
    t.guest("mehr über das Projekt wissen")
    assert t.language() == "de"
    t = tl.TalkLanguage()
    t.guest("อยากรู้เรื่อง")
    t.guest("Water Lagoon")
    assert t.language() == "th"


def test_a_picked_talk_tells_mixed_pieces_by_the_longer_one_too():
    t = tl.TalkLanguage()
    t.pin("en")
    t.guest("Could you show me the rooms with a view of the lagoon?")
    t.guest("เดี๋ยวไปเอาน้ำมาให้")
    assert t.language() == "en"
