"""Which language this conversation is in -- kept by the server, from what the
guest said, so one misheard line cannot move it.

A robot conversation of 19 ต.ค., an English talk: the guest's accent came out
as "Bei der Kondom ist inklusive Karte?" ("is the condo inclusive curtain?")
and Emma told the whole furniture story in German; a "yeah" heard as "ใช่"
turned her Thai; a garbled "de" got the prompt's own Thai example sentence;
a question about which room to buy got a Thai sentence quoted in the sales
context. Twice the guest had to say "speak English".
The prompt already said one stray utterance is not a switch -- a system-prompt
rule; what this model obeys is what rides on a tool result (CLAUDE.md), so the
language is computed here and handed over with every tool result
(`TALK_LANGUAGE_NOTE`, providers/gemini.py).

The rule, in order:
* the guest's first utterance that says enough sets the language (the
  greeting is ours, not theirs: 7 ต.ค. a Thai guest got English replies when
  the greeting counted);
* asking for a language ("answer in German", "พูดภาษาไทย", "พูดภาษาอังกฤษ
  ได้ไหม" -- Thai asks politely with ได้ไหม) sets it at once and holds until
  asked again; "Can you speak Hebrew?" in English is a question about her
  and counts for nothing; a negation next to the verb ("I don't speak Thai",
  "ผมพูดภาษาอังกฤษไม่ได้", "ไม่ต้องพูดภาษาอังกฤษ") or somebody else as the
  subject ("My wife can speak Thai") is no request at all -- the line counts
  in the language it is said in, like any other;
* a whole sentence in another SCRIPT moves it at once (Thai and English do
  not mishear into each other past a word or two; replaying 15 ต.ค., a Thai
  team and an English tester took turns, and "What is there for children?"
  is somebody asking in English);
* the same script (English -> German, where an accent does exactly that)
  moves only on two utterances in a row; after a request, any language
  needs three -- a misread request must not hold a whole talk;
* short ones ("ใช่", "OK", "de") say too little to count either way;
* a language chosen on the robot face's language menu (`pin`, owner 29 ต.ค.:
  "เพิ่มปุ่มภาษา ... หุ่นจะได้ตอบแค่ภาษานั้นๆ จะได้ไม่มีการเปลี่ยนภาษาระหว่างคุย")
  is where the talk starts: no accent and no short word moves it -- but since
  30 พ.ย. (owner: "เวลาคนถามภาษาอะไรก็ตอบภาษานั้นเลย"; the robot's Event-app logs
  25-29 Nov: the pick and spoken requests held replies in one language while
  guests asked in another) a guest's WHOLE SENTENCE in another script does
  (SCRIPT_SWITCH_LETTERS), and in the same script two in a row (SWITCH_RUN), as
  in a talk with no pick. Another pick, or a plain request, moves it at once --
  and a spoken request still HOLDS (LOCKED_RUN, as without a pick): "ต่อไปนี้ตอบ
  เป็นภาษาอังกฤษเท่านั้นนะ" and then a Thai question is somebody who wants English.
  A pick is a tap anybody standing there may have made; a request is the guest's
  own word.
  Measured live (eval cat 32, 29 ต.ค.): pinned Chinese, that request got
  "...using the language button ... I will continue in English now." -- in a
  turn with no tool result the prompt's own rule (a request is used at once)
  wins, so a pin that ignored requests left her English and every later tool
  result saying Chinese. It lives as long as this TalkLanguage, i.e. one
  call: the next guest starts on the rules above again.

Replayed over the robot's logs 12-19 ต.ค. (252 replies): it disagrees with the
language Emma answered in 10 times -- the 19 ต.ค. slips above, a Chinese reply
to "快去外面玩了吧" in a Thai talk, a Thai reply to a knock heard as words.

Pure: no I/O, no settings. Script for th/zh/ja/ko/ru/he/ar/hi; inside Latin
Vietnamese by its own letters, and function words plus the letters only one
of them writes (ñ ¿, ü ß, ç) tell English from German/French/Spanish/Italian,
a tie staying with the talk's language. Robot 29 Nov (Emma Event): with 16
Spanish words a Spanish talk read as English and the stories were told in
English; replayed over every robot call 3-29 Nov (1,420 calls, 249 tool
results) the fix moved the note of 3 tool results, all three that Spanish
talk's, English -> Spanish.

Emma Event 29-30 Nov (agent C's review of the day's logs), three more, each
commented where it lives: a sentence in another script wins on a fifth of its
letters as a Thai one does, CJK counted CJK_WEIGHT times (`detect`: Hebrew and
Japanese lines with our Latin names read English); "พูดภาษา X ได้ด้วย" says
what she can do and asks for nothing (`_ABLE_TH_AFTER`); pieces heard before
she spoke again that are in different scripts are told by the longer one
(`_decisive`). Replayed over every robot call on this PC 9 Oct - 30 Nov (329
calls with words, 484 tool results): 12 notes move, 11 to the language the
guest spoke (a Hebrew talk's ground floor, a Japanese talk the Chinese lock
held, an English question after a staff member's Thai), 1 a short Thai body
command inside an English talk read English.
"""
from __future__ import annotations

import re

#: What the language is called in the note (Thai, like every other
#: instruction the tools hand the model).
NAMES = {"th": "ไทย", "en": "อังกฤษ", "zh": "จีน", "ja": "ญี่ปุ่น", "ko": "เกาหลี", "ru": "รัสเซีย",
         "he": "ฮีบรู", "ar": "อาหรับ", "de": "เยอรมัน", "fr": "ฝรั่งเศส", "es": "สเปน", "it": "อิตาลี",
         "hi": "ฮินดี", "vi": "เวียดนาม"}

_SCRIPTS = (("th", re.compile(r"[฀-๿]")), ("ja", re.compile(r"[぀-ヿ]")),
            ("zh", re.compile(r"[一-鿿]")), ("ko", re.compile(r"[가-힯]")),
            ("ru", re.compile(r"[Ѐ-ӿ]")), ("he", re.compile(r"[֐-׿]")),
            ("ar", re.compile(r"[؀-ۿ]")), ("hi", re.compile(r"[ऀ-ॿ]")))
#: ...and Latin Extended Additional (U+1E00-1EFF): Vietnamese writes most of
#: its tone-marked vowels there ("Ở tầng hầm có"), which the range above did
#: not count -- robot log 28 Oct, Emma answering in Vietnamese.
_LATIN = re.compile(r"[A-Za-zÀ-ɏ\u1e00-\u1eff]")
#: Letters only Vietnamese uses among the Latin languages here: ă đ ơ ư and
#: the stacked tone marks of U+1EA0-1EF9 (not â ê ô: French has those).
_VIET = re.compile(r"[ăđơưĂĐƠƯ\u1ea0-\u1ef9]")
#: Function words (and a guest's everyday words) per Latin language. Robot 29 Nov, Emma Event, a Spanish talk: the
#: lists had 16 Spanish words, so "Me gusta conocer más. Sobre Embassy World." and "Muchas gracias." matched none and
#: counted ENGLISH -- the talk was English again by the time the guest asked something deep, the facilities story's
#: result said "answer in English", and she told it in English (twice); a German talk went the same way on
#: "Vielen Dank für diese Hilfe." / "Nein, vielen Dank." The chit-chat stayed Spanish only because no tool ran (no
#: note). Words a guest says in a short line ("gracias", "danke", "merci", "grazie") belong here; a word English also
#: uses a lot ("me", "die", "was", "come", "son") either is left out or loses to the English list, which is longer
#: for that reason -- and not at all a word an English guest says in a sales lobby: "per" (price per square metre
#: read Italian) and "c" (Building C read French) came off in review. A word on several lists ("la") counts for each;
#: a tie goes to the talk's language (`detect`).
_WORDS = {
    "en": {"the", "is", "are", "you", "what", "how", "do", "does", "can", "i", "we", "my", "it", "this",
           "there", "have", "a", "an", "of", "to", "in", "and", "for", "where", "much", "many", "room",
           "with", "me", "your", "yes", "not", "be", "will", "would", "could", "should", "about", "from",
           "on", "at", "that", "thank", "thanks", "hello", "hi", "please", "okay", "all", "just", "like",
           "want", "know", "show", "tell", "more", "some", "any", "which", "who", "when", "why", "if", "or",
           "but", "they", "he", "she", "them", "our", "us", "has", "had", "was", "here", "near", "far", "s",
           "m", "t", "ll", "don", "very", "good", "great", "nice", "see", "look", "get", "go", "one", "two"},
    "de": {"der", "die", "das", "und", "ist", "sind", "ich", "wir", "sie", "nicht", "mit", "wie", "was",
           "wo", "ein", "eine", "einem", "haben", "gibt", "es", "auch", "zimmer", "wohnung", "bitte",
           "einen", "einer", "danke", "vielen", "dank", "für", "diese", "dieser", "diesem", "dieses", "kann",
           "kannst", "können", "möchte", "möchten", "gut", "sehr", "ja", "nein", "hallo", "guten", "schön",
           "schönen", "über", "auf", "aus", "bei", "von", "zu", "im", "dem", "den", "mein", "meine", "ihnen",
           "du", "uns", "noch", "schon", "alles", "welche", "welcher", "gern", "gerne", "projekt", "wohnungen",
           "sprechen", "deutsch", "wünsche", "tschüss"},
    "fr": {"le", "la", "les", "est", "sont", "je", "nous", "vous", "avec", "comment", "que", "où", "une",
           "des", "il", "y", "pas", "chambre", "bonjour", "merci", "oui", "qu", "du", "au", "aux", "et",
           "mais", "pour", "dans", "sur", "très", "bien", "beaucoup", "ce", "cette", "ces", "mon", "ma", "votre",
           "piscine", "appartement", "voudrais", "pouvez", "avez", "parler", "français", "projet", "plaît"},
    "es": {"el", "la", "los", "las", "es", "son", "yo", "usted", "con", "cómo", "qué", "dónde", "una",
           "hay", "cuánto", "habitación", "hola", "gracias", "muchas", "muy", "bien", "por", "para", "sobre",
           "más", "también", "está", "están", "estás", "tiene", "tienen", "quiero", "puedo", "puede", "puedes",
           "gusta", "gustó", "gustaría", "conocer", "información", "proyecto", "piscina", "del", "al", "pero",
           "porque", "cuando", "aquí", "este", "esta", "eso", "mi", "su", "tu", "nos", "señor", "señora",
           "buenos", "días", "tardes", "hablar", "español", "sí", "como", "que", "donde", "cuántos", "dime"},
    "it": {"il", "la", "è", "sono", "io", "noi", "con", "come", "che", "dove", "una", "quanto",
           "camera", "non", "ciao", "grazie", "buongiorno", "buonasera", "molto", "bene", "anche",
           "questo", "questa", "ho", "hai", "abbiamo", "vorrei", "posso", "può", "appartamento", "parlare",
           "italiano", "della", "delle", "nel", "nella", "gli", "mi", "ti", "ci", "progetto", "piscina"},
}
#: Letters only one of these languages writes, each worth one word: ñ ¿ ¡ and the acute á í ó ú are Spanish (é is
#: French too), ä ö ü ß German, ç œ and the circumflexes French, ì ò Italian. Vietnamese is decided before this.
_MARKS = (("es", re.compile(r"[ñ¿¡áíóúÑÁÍÓÚ]")), ("de", re.compile(r"[äöüßÄÖÜ]")),
          ("fr", re.compile(r"[çœêâîôûëïÇŒÊÂÎÔÛ]")), ("it", re.compile(r"[ìòÌÒ]")))
#: Enough letters to count: a "ใช่"/"OK"/"de" says nothing about the language.
MIN_LETTERS = 8
#: Utterances in a row in another language that move it: SWITCH_RUN as a
#: rule, LOCKED_RUN after the guest asked for a language.
SWITCH_RUN = 2
LOCKED_RUN = 3
#: ...except a whole sentence in another SCRIPT, which moves it at once:
#: Thai and English do not mishear into each other past a word or two
#: ("ใช่"/yeah, "โอเค"/okay), while an accent turns English into German
#: letter for letter. Replaying the robot log (15 ต.ค., a Thai team and an
#: English tester taking turns): "What is there for children?" in a Thai talk
#: is somebody asking in English, and two-in-a-row answered it in Thai.
#: 12 letters: "ตึ้ง ตึง ตึง" (a knock heard as words, 10) stays out.
SCRIPT_SWITCH_LETTERS = 12
_LATIN_LANGS = {"en", "de", "fr", "es", "it", "vi"}

_VERB_EN = (r"\b((speak|talk|answer|reply|respond)( to (me|us))?( in)?|switch( back)? to"
            r"|change( back)? to|continue in)\s+")
_VERB_TH = r"(พูด|ตอบ|คุย)\s*(เป็น|ด้วย)?\s*"
#: A language asked for, by code: a verb of speaking aimed at her before the
#: name. Not a bare "in English" or "เป็นภาษาอังกฤษ" -- replaying the robot
#: log, "ชื่อเป็นภาษาอังกฤษอะไร" (what is it called in English) read as a
#: request, locked English, and a Thai team's next 15 questions would have
#: been told "answer in English".
_ASK = [
    ("en", re.compile(_VERB_EN + r"english\b|" + _VERB_TH + r"ภาษาอังกฤษ|(说|讲|用)英(语|文)", re.I)),
    ("th", re.compile(_VERB_EN + r"thai\b|" + _VERB_TH + r"ภาษาไทย|(说|讲|用)泰语", re.I)),
    ("zh", re.compile(_VERB_EN + r"(chinese|mandarin)\b|" + _VERB_TH + r"ภาษาจีน|(说|讲|用)中文", re.I)),
    ("de", re.compile(_VERB_EN + r"german\b|" + _VERB_TH + r"ภาษาเยอรมัน|auf deutsch", re.I)),
    ("ja", re.compile(_VERB_EN + r"japanese\b|" + _VERB_TH + r"ภาษาญี่ปุ่น|日本語で", re.I)),
    ("ko", re.compile(_VERB_EN + r"korean\b|" + _VERB_TH + r"ภาษาเกาหลี|한국어로", re.I)),
    ("ru", re.compile(_VERB_EN + r"russian\b|" + _VERB_TH + r"ภาษารัสเซีย|по-русски", re.I)),
    ("fr", re.compile(_VERB_EN + r"french\b|" + _VERB_TH + r"ภาษาฝรั่งเศส|en français", re.I)),
    ("es", re.compile(_VERB_EN + r"spanish\b|" + _VERB_TH + r"ภาษาสเปน|en español", re.I)),
    # Robot log 28 Oct: a guest in a Thai talk was heard as "ภาษาเวียดนาม"
    # and Emma went Vietnamese for three turns while this module, which had
    # no Vietnamese, kept handing every tool result "ตอบเป็นภาษาไทย" -- a
    # request it cannot hear is one it contradicts. The languages NAMES
    # already had with no way to ask for them, plus Vietnamese.
    ("vi", re.compile(_VERB_EN + r"vietnamese\b|" + _VERB_TH + r"ภาษาเวียดนาม|(说|讲|用)越南语"
                      r"|nói tiếng việt", re.I)),
    ("it", re.compile(_VERB_EN + r"italian\b|" + _VERB_TH + r"ภาษาอิตาลี|in italiano", re.I)),
    ("hi", re.compile(_VERB_EN + r"hindi\b|" + _VERB_TH + r"ภาษาฮินดี", re.I)),
    ("ar", re.compile(_VERB_EN + r"arabic\b|" + _VERB_TH + r"ภาษาอาหรับ", re.I)),
    ("he", re.compile(_VERB_EN + r"hebrew\b|" + _VERB_TH + r"ภาษาฮีบรู", re.I)),
]
#: ...and a verb of telling with the language at the end of its clause: robot 29 Nov, Emma Event, "Emma, can you talk
#: about facilities of Project Embassy World in Spanish?" asked for nothing by the rule above (the verb is not next to
#: the name), the talk was English by then, and the facilities story was told in English to the guest who had just
#: asked for Spanish; "can you speak? In Spanish to explain the whole project" (two clauses) the same. Only a verb of
#: telling ("what is it called in English" has none -- the 15 ต.ค. replay above) within the clause, nothing about a word
#: in between ("how do you say pool in Spanish" / "tell me the word for pool in Spanish" ask for a word, not a talk).
#: Review 29 Nov (before it went up): the name must END its phrase -- "the price in Thai baht", "the promotion in
#: Chinese New Year", "the onsen in Japanese style" name no language to talk in, and one of them flipped a menu-picked
#: English talk to Thai for good; the gap may not run past another "in <language>" and "not in X" is no request
#: ("explain in Thai, not in English" asked for English: en was simply tried first); the last request in the line
#: wins (`asked_for`).
_LANG_EN = {"en": "english", "th": "thai", "zh": "(?:chinese|mandarin)", "de": "german", "ja": "japanese",
            "ko": "korean", "ru": "russian", "fr": "french", "es": "spanish", "vi": "vietnamese",
            "it": "italian", "hi": "hindi", "ar": "arabic", "he": "hebrew"}
_ANY_LANG_EN = "(?:" + "|".join(_LANG_EN.values()) + ")"
_TELL_EN = r"(?:speak|talk|answer|reply|respond|explain|tell|describe|present|introduce|continue|repeat)"
_A_WORD = re.compile(r"\b(say|said|called|call|mean|means|meaning|word|words|translate|translation|spell|spelled"
                     r"|pronounce|pronounced|pronunciation)\b|\bwhat\b.*\b(is|are)\s+in\s+\w+\s*$", re.I)
_IN_NAME = r"(?<!not )\bin\s+%s\b(?=\s*(?:[.,!?;:。？！]|$|(?:language|please|now|too|instead|only|to|and|again)\b))"
_GAP = r"(?:(?!\bin\s+" + _ANY_LANG_EN + r"\b)[^.?!。？！]){0,80}?"
_ASK_IN = [(code, re.compile(r"\b" + _TELL_EN + r"\b" + _GAP + _IN_NAME % name
                             + r"|" + (r"(?<!not )\bin\s+%s\b" % name) + r",?\s+(?:to\s+|and\s+|please\s+)?"
                             + _TELL_EN + r"\b", re.I))
           for code, name in _LANG_EN.items()]
#: ...and the guest, or somebody named before a modal, is no one asking her: "Let me explain to my wife in Thai",
#: "I'll tell my wife in Thai", "The sales agent will explain in Thai" (review 29 Nov).
_SELF_OR_OTHER_EN = re.compile(r"(\b(i|we)(['’](ll|d))?\s+((will|can|could|would|want to|need to|have to)\s+)?"
                               r"|\blet\s+(me|us)\s+"
                               r"|\b(the|a|an|my|our|his|her|their|this|that)\s+(\w+\s+){1,2}"
                               r"(will|would|can|could|should|must|may|might)\s+)$", re.I)
#: English "can you speak X?" is a question about her: it moves nothing
#: (the eval's S21-speak-zh: say yes, switch only when told).
_QUESTION_EN = re.compile(r"\b(can|could|do|does)\s+(you|she|emma)\s+(also\s+)?(speak|understand)\b", re.I)
_PLEASE = re.compile(r"\b(please|from now on)\b", re.I)

#: ...and a verb of speaking next to a language name is not always aimed at
#: her. Pre-commit review 26 ต.ค., run on this class: "Sorry, I don't speak
#: Thai" locked Thai, so the next English questions were handed "answer in
#: Thai" (LOCKED_RUN=3 to undo it) -- the exact slip this module exists to
#: stop, caused by the guest objecting to it. "ผมพูดภาษาอังกฤษไม่ได้นะครับ"
#: (I can't speak English), "ไม่ต้องพูดภาษาอังกฤษนะ" (no need for English) and
#: "My wife can speak Thai" locked the same way. A match is no request when
#: a negation sits next to the verb (English before it; Thai before the verb
#: or after the language name) or when somebody else is its subject. "Why"
#: before the negation is still a request ("why don't you speak English",
#: "ทำไมไม่พูดภาษาไทย"). Erring this way is cheap: a line that is no request
#: still counts in the language it is said in (`detect`), while a lock read
#: wrong holds against three utterances. Replaying the robot logs 9-20 ต.ค.
#: (833 guest utterances, 6 requests) before and after: no decision moved --
#: the logs had none of these lines yet, and every real request still holds.
_CLAUSE = re.compile(r"[.,!?;:，。！？]")
_NEG_EN = re.compile(r"\b(\w+n['’]t|dont|cant|wont|cannot|not|never)"
                     r"(\s+(really|even|very|so|quite|actually|well|much|want to|wanna|need to|have to|like to"
                     r"|(want|like|need|prefer)\s+(you|her|emma)\s+to))?\s+$",
                     re.I)
_WHY_EN = re.compile(r"\bwhy(\s+you)?\s+$", re.I)
_PEOPLE_EN = (r"(wife|husband|son|daughter|kids?|child|children|friends?|family|mother|father|mom|mum|dad"
              r"|parents?|partner|boyfriend|girlfriend|brother|sister|colleagues?|boss|baby)")
#: ...and people in general (robot 28 Nov, Emma Event: "It's uh people talk Thai and don't give me
#: answer." -- a tester complaining -- pinned the call to Thai at 16:29:12; "people" had no possessive
#: and was not on the list). A vocative "everyone, please speak English" is still a request: the
#: clause ends at the comma, and "please" is no auxiliary. "guys" is not on it, and none of it counts
#: right after "you" (review 28 Nov: "you guys speak English please" / "Hi guys speak English please"
#: were requests before the list and must stay requests).
_ANYONE_EN = (r"((the|these|those|some|many|most|other|all|thai|local|chinese|foreign)\s+)?"
              r"(people|persons|guests|customers|visitors|buyers|staff|others|everyone|everybody"
              r"|someone|somebody|nobody|no\s+one)")
_THIRD_EN = re.compile(r"\b(he|she|they|(?<!you )" + _ANYONE_EN + r"|(my|his|her|our|their|your)\s+" + _PEOPLE_EN + r")\s+"
                       r"((can|could|will|would|does|do|did|also|only|just|really|even|to|wants? to|likes? to"
                       r"|\w+n['’]t|dont|cant|cannot|not|never)\s+){0,3}$", re.I)
_NEG_TH_BEFORE = re.compile(r"(ไม่\s*ต้อง|ไม่\s*ค่อย|ไม่\s*ได้|ไม่\s*เคย|ไม่|อย่า|ห้าม)\s*$")
_NEG_TH_AFTER = re.compile(r"\s*((ก็|ยัง)?\s*ไม่\s*(ได้|เป็น)|(ก็|ยัง|ได้)?\s*ไม่\s*(เก่ง|ค่อย|คล่อง))")
#: ...but "ให้เขาพูดภาษาอังกฤษ" (have her speak English) is the guest asking
#: for it, through somebody: เขา right after ให้ is the one to be told.
_THIRD_TH = re.compile(r"((?<!ให้)(?<!ให้ )เขา|ภรรยา|ภริยา|สามี|แฟน|ลูก(?!ค้า)|เพื่อน|พ่อ|แม่|ญาติ)(ชาย|สาว|ๆ)?\s*(ของ)?\s*"
                       r"(ผม|ฉัน|ดิฉัน|เรา|หนู)?\s*(ก็|จะ|เอง|ยัง)?\s*$")
_THAI_START = re.compile(r"\s*[฀-๿]")
#: ...nor is saying what she CAN do: "เอ็มม่าพูดภาษา X ได้ด้วย" (Emma speaks X too), a staff member telling a guest
#: (Emma Event 29 Nov), was read as a request for Chinese and locked it -- the Japanese talk after it and two Thai
#: questions kept "answer in Chinese" on every tool result for six minutes (LOCKED_RUN). "ได้" then ด้วย/ดี/เก่ง/คล่อง/
#: เหมือนกัน says what she can do, "ได้เหรอ/ได้หรอ" asks whether, surprised. "ได้ไหม" (asking politely), "ได้เลย"/"ได้นะ"
#: (go ahead) and a bare "ได้" are what they were.
_ABLE_TH_AFTER = re.compile(r"\s*(ก็|ยัง)?\s*ได้\s*(ด้วย|ดี|เก่ง|คล่อง|เหมือนกัน|เหรอ|หรอ)")
#: While a language is held (the menu): a request in a polite question's
#: shape -- Thai ได้ไหม, Chinese 吗/能不能/会不会, Russian можете/можно ли -- is a
#: question; what she answers decides (TalkLanguage._held). Unheld talks keep
#: reading Thai ได้ไหม as a request ("Thai asks politely", 19 ต.ค.).
_ASKS_POLITELY = re.compile(r"ได้\s*(ไหม|มั้ย|มั๊ย|หรือ\s*(เปล่า|ไม่)|รึ\s*(เปล่า|ป่าว)|ป่ะ|ปะ)|เป็น\s*(ไหม|มั้ย)"
                            r"|吗|能不能|会不会|可不可以|можете|можно\s+ли|умеете", re.I)
#: The guest accepting her offer of the language they asked about: a short
#: yes in any of the menu's languages (a longer line counts by its language).
_YES = re.compile(r"\s*(yes|yeah|yep|sure|ok(ay)?|please|of course|go ahead|ใช่|ได้|เอา|ครับ|ค่ะ|คะ|จ้า|โอเค|ตกลง"
                  r"|да|конечно|пожалуйста|давайте|是|好|可以|对|行)", re.I)
YES_LETTERS = 20
#: "Can she speak Chinese?" asks about her (`_QUESTION_EN`), not about a third
#: person: it stays a question, which moves nothing.
_ASKS_HER_EN = re.compile(r"\b(can|could|do|does)\s+(you|she|emma)\s+(also\s+)?$", re.I)


def _not_a_request(text: str, match: re.Match) -> str | None:
    """Why this verb-and-language `match` is not the guest asking her for
    that language ("negation" / "third person" / "statement"), or None when it is."""
    head = _CLAUSE.split(text[:match.start()])[-1]
    if _THAI_START.match(match.group()):
        neg = _NEG_TH_BEFORE.search(head)
        if neg and "ทำไม" not in head[max(0, neg.start() - 20):neg.start()]:
            return "negation"
        if _NEG_TH_AFTER.match(text, match.end()):
            return "negation"
        if _ABLE_TH_AFTER.match(text, match.end()):
            return "statement"
        if _THIRD_TH.search(head):
            return "third person"
    elif _LATIN.match(match.group()):
        neg = _NEG_EN.search(head)
        if neg and not _WHY_EN.search(head[:neg.start()]):
            return "negation"
        if _THIRD_EN.search(head) and not _ASKS_HER_EN.search(head):
            return "third person"
    return None


def _decisive(parts: list) -> str:
    """What an utterance heard in pieces (before she spoke again) is told by: all of it -- unless its pieces are in
    different scripts, each saying enough to tell, when it is two people (or two sentences) and the one that says more
    decides. Emma Event 30 Nov: a staff member's short Thai line and a guest's English question about the pool came
    before she spoke, were read as one, the Thai fifth won, and the pool story's result said "answer in Thai" to an
    English question. Not the LAST piece: a rehearsal of 26 Nov had the English question first and a staff member's
    Thai remark about her after it. Names alone ("Embassy World", "Sky Pool") tell nothing and keep the whole."""
    if len(parts) < 2:
        return " ".join(parts)
    told = {detect(p, prefer="-") for p in parts} - {None}
    if len({"latin" if code in _LATIN_LANGS else code for code in told}) < 2:
        return " ".join(parts)
    return max(parts, key=weight)


def letters(text: str) -> int:
    t = text or ""
    return sum(len(p.findall(t)) for _code, p in _SCRIPTS) + len(_LATIN.findall(t))


#: A Chinese / Japanese / Korean character carries about a word (review 26 Nov, finding 7: "多少钱？", "有健身房吗？",
#: "离海滩多远？" are whole questions in 3-6 characters, under MIN_LETTERS 8 -- the talk stayed English and every tool
#: result said "answer in English"). Counted CJK_WEIGHT times -- ONLY in a question: the recogniser's own short CJK on a
#: quiet room ("我们走吧。" 24 Aug, "你好。" 24 Nov) has no question mark or question word, and must not move her language.
CJK_WEIGHT = 3
_CJK_CODES = {"zh", "ja", "ko"}
_CJK = re.compile(r"[぀-ヿ一-鿿가-힯]")
#: A question: a question mark, a sentence-final particle (吗/呢, か, 까/나요/니 -- AT THE END: review 26 Nov, "가까이
#: 오세요." (come closer) and "여기까지입니다." have 까 inside a word), or a question word (多少/什么/哪里 ..., 어디/얼마) --
#: never a bare 几/哪 ("几乎" = almost).
_CJK_QUESTION = re.compile(r"[?？]|(?:[吗嗎呢]|ですか|ますか|까|나요|니)[。.!！]?\s*$"
                           r"|多少|什么|甚麼|怎么|怎麼|有没有|是不是|哪里|哪儿|哪個|哪个|几点|几个|几楼|어디|얼마")


def cjk_question(text: str) -> bool:
    """A caption with CJK characters that asks something (a question mark, a final particle, a question word).
    TALK_CJK_QUESTIONS off (the default) = never: the sales room's language memory and noise gate as before."""
    from app.config import settings

    if not getattr(settings, "talk_cjk_questions", False):
        return False
    t = text or ""
    return bool(_CJK.search(t)) and bool(_CJK_QUESTION.search(t))


def weight(text: str) -> int:
    """`letters`, with the CJK characters of a question counted CJK_WEIGHT times (`cjk_question`)."""
    n = letters(text)
    return n + (CJK_WEIGHT - 1) * len(_CJK.findall(text or "")) if cjk_question(text) else n


def detect(text: str, prefer: str | None = None) -> str | None:
    """th/zh/ja/ko/ru/he/ar/hi by script, en/de/fr/es/it by function words
    inside Latin, None when `text` says too little to tell. Thai wins on a
    fifth of the letters: a Thai sentence carries English names in it.
    Inside Latin a tie goes to `prefer` (the talk's language) when it is one of
    the tied -- "la información" is as French as Spanish by its words, and in a
    Spanish talk it is Spanish -- and English needs only to tie the rest."""
    t = text or ""
    counts = {code: len(p.findall(t)) for code, p in _SCRIPTS}
    latin = len(_LATIN.findall(t))
    total = sum(counts.values()) + latin
    if weight(t) < MIN_LETTERS:                         # a short CJK question counts (`weight`, review 26 Nov)
        return None
    if counts["th"] >= 0.2 * total:
        return "th"
    # Every other script carries our Latin names the way a Thai sentence does, so it wins on a fifth too -- a CJK
    # character counted CJK_WEIGHT times (a syllable each). Emma Event 29-30 Nov: a Hebrew line asking for a floor by
    # its English name ("Emma", "ground floor" outweighed the Hebrew letters) read English, and that floor was told in
    # English in a Hebrew talk; a Japanese and a Chinese question carrying "Embassy World" read English / nothing, so
    # the notes went on saying Chinese and Thai.
    scaled = {code: n * (CJK_WEIGHT if code in _CJK_CODES else 1) for code, n in counts.items() if code != "th"}
    best = max(scaled, key=scaled.get)
    if scaled[best] and scaled[best] >= 0.2 * (sum(scaled.values()) + counts["th"] + latin):
        # kana marks Japanese even among kanji; kanji alone read as Chinese
        return "ja" if counts["ja"] else best
    if len(_VIET.findall(t)) >= max(2, latin // 6):
        return "vi"
    words = re.findall(r"[a-zß-ɏ]+", t.lower())          # ß sits just below à: "heißt" is one word
    scores = {code: sum(w in vocab for w in words) for code, vocab in _WORDS.items()}
    for code, mark in _MARKS:
        scores[code] += len(mark.findall(t))
    top = max(scores.values())
    if top == 0:
        # names only ("Sea view, high floor?", "Embassy World Water Lagoon"): no vote inside a talk -- it neither moves
        # the talk nor resets a run (review 29 Nov: counted as the talk's language, a wrong first pick stuck); the
        # first line of a talk still reads English, as before
        return None if prefer else "en"
    tied = [code for code in scores if scores[code] == top]
    if prefer in tied:
        return prefer
    if "en" in tied:
        return "en"
    return tied[0]


def asked_for(text: str) -> tuple[str | None, bool]:
    """(the language the guest names, True when it is only a question about
    her) -- (None, False) when no language is named as a choice."""
    t = text or ""
    question = None
    for code, pattern in _ASK:
        # every mention, not only the first: "I don't speak English, please
        # speak Thai" refuses one and asks for the other
        for match in pattern.finditer(t):
            if _not_a_request(t, match):
                continue
            if not (_QUESTION_EN.search(t) and not _PLEASE.search(t)):
                return code, False
            question = question or code
    # "can you talk about the pool in Spanish?" asks her to DO it in Spanish: a request, not a question about her
    # (that one is "can you speak Spanish?", above) -- and it still counts after one: "Can you speak Spanish? Tell
    # me about the pool in Spanish." (review 29 Nov). The LAST in the line wins, by its place, not by this table's
    # order: "Explain it in English. No wait, tell me in Spanish." is a guest correcting herself.
    told = None
    for code, pattern in _ASK_IN:
        for match in pattern.finditer(t):
            head = _CLAUSE.split(t[:match.start()])[-1]
            if _A_WORD.search(match.group()) or _SELF_OR_OTHER_EN.search(head) or _not_a_request(t, match):
                continue
            if told is None or match.start() > told[1]:
                told = (code, match.start())
    if told is not None:
        return told[0], False
    return (question, True) if question else (None, False)


class TalkLanguage:
    """Fed the guest's words and Emma's as they are transcribed; says which
    language the conversation is in. Guest chunks before Emma speaks again
    are one utterance (the recogniser sends a sentence in pieces)."""

    def __init__(self) -> None:
        self._utterances: list[str] = []
        #: ...and the pieces each was heard in (`_decisive`).
        self._parts: list[list[str]] = []
        self._open = False             # the last thing heard was the guest's
        self._pinned: str | None = None    # chosen on the language menu
        #: Both sides since the pick, as [role, text]: a held language follows
        #: what SHE does after a language is raised (`language`), so her
        #: replies are kept too, from the pick on.
        self._after: list[list[str]] = []

    def pin(self, code) -> bool:
        """The guest chose `code` on the screen's language menu: the language
        of this conversation from now on, whatever is heard (module doc).
        A code this module cannot name changes nothing."""
        if not isinstance(code, str) or code not in NAMES:
            return False
        self._pinned = code
        self._after = []
        self._open = False             # what she hears next is after the pick
        return True

    @property
    def pinned(self) -> str | None:
        """The language the call is held to (a pick, or a request after it),
        or None while nothing has been picked."""
        return self.language() if self._pinned is not None else None

    def guest(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        joined = bool(self._open and self._utterances)
        if joined:
            self._utterances[-1] += " " + text
            self._parts[-1].append(text)
        else:
            self._utterances.append(text)
            self._parts.append([text])
            self._open = True
        if self._pinned is not None:
            if joined and self._after and self._after[-1][0] == "guest":
                self._after[-1][1] += " " + text
                self._after[-1][2].append(text)
            else:
                self._after.append(["guest", text, [text]])

    def emma(self, text: str) -> None:
        if (text or "").strip():
            self._open = False
            if self._pinned is not None:
                if self._after and self._after[-1][0] == "emma":
                    self._after[-1][1] += text
                else:
                    self._after.append(["emma", text])

    def language(self) -> str | None:
        if self._pinned is not None:
            return self._held()
        lang, locked, streak, run = None, False, None, 0
        for u, parts in zip(self._utterances, self._parts):
            asked, question = asked_for(u)
            if asked and not question:
                lang, locked, streak, run = asked, True, None, 0
                continue
            if asked:
                continue                  # "can you speak Chinese?" says nothing either way
            u = _decisive(parts)
            got = detect(u, prefer=lang)
            if got is None:
                continue
            if lang is None:
                lang = got
            elif got == lang:
                streak, run = None, 0
            else:
                run = run + 1 if streak == got else 1
                streak = got
                other_script = (got in _LATIN_LANGS) != (lang in _LATIN_LANGS) or (
                    got not in _LATIN_LANGS and lang not in _LATIN_LANGS)
                # a whole sentence in another script moves it now; otherwise two
                # in a row; after a request, three -- a request holds against a
                # slip, but a request misread must not hold against a whole
                # conversation in the other language
                if locked:
                    move = run >= LOCKED_RUN
                else:
                    move = run >= SWITCH_RUN or (other_script and weight(u) >= SCRIPT_SWITCH_LETTERS)
                if move:
                    lang, locked, streak, run = got, False, None, 0
        return lang

    def _held(self) -> str:
        """The language a picked talk is in now (module doc): the pick, moved
        only by a plain request ("Please speak English", which she obeys at
        once -- live eval cat 32), or by a QUESTION about a language that she
        then answers in it, or that the guest then accepts (a yes, or a whole
        sentence in it). Review 29 Oct: "Can you speak Russian?" -> "พูดได้ค่ะ
        ต้องการให้ใช้ภาษารัสเซียไหมคะ" -> "Да, пожалуйста..." switched her while
        every tool result kept saying Thai; and "พูดภาษาจีนได้ไหมคะ" (a Thai
        request by the rules above) held Chinese over five Thai questions --
        while a language is held, a polite question form is a question, and
        what she answers decides."""
        lang, raised = self._pinned, None
        streak, run, locked = None, 0, False
        for role, text, *parts in self._after:
            if role == "emma":
                if raised and detect(text) == raised:
                    lang, raised = raised, None        # she switched: follow her
                    streak, run, locked = None, 0, True
                continue
            asked, question = asked_for(text)
            if asked and not question and not _ASKS_POLITELY.search(text):
                lang, raised = asked, None             # asked for plainly
                streak, run, locked = None, 0, True
                continue
            if asked:
                raised = asked if asked != lang else None
                continue
            if raised and (detect(text) == raised
                           or (_YES.match(text) and letters(text) <= YES_LETTERS)):
                lang = raised                          # the guest took her offer
                raised, streak, run, locked = None, None, 0, True
                continue
            raised = None
            text = _decisive(parts[0]) if parts else text
            # 30 Nov (owner "เวลาคนถามภาษาอะไรก็ตอบภาษานั้นเลย"): the guest speaking another language moves a picked
            # talk as it moves any talk -- a whole sentence in another script at once, the same script two in a row;
            # a short word or an accent still does not
            got = detect(text, prefer=lang)
            if got is None or got == lang:
                streak, run = None, 0
                continue
            run = run + 1 if streak == got else 1
            streak = got
            other_script = (got in _LATIN_LANGS) != (lang in _LATIN_LANGS) or (
                got not in _LATIN_LANGS and lang not in _LATIN_LANGS)
            if locked:
                move = run >= LOCKED_RUN               # a spoken wish holds as it does without a pick
            else:
                move = run >= SWITCH_RUN or (other_script and weight(text) >= SCRIPT_SWITCH_LETTERS)
            if move:
                lang, streak, run, locked = got, None, 0, False
        return lang

    def held_note(self) -> str | None:
        """The note for a server-written turn (an announcement, a stall's
        ask) while a language is held, else None. Those texts say "the
        guest's language" -- right until the language is a pick: an English
        pick with a Thai colleague's line in between asked its follow-up in
        Thai (review 29 ต.ค.). Unheld talks keep their texts as they were."""
        return self.note() if self._pinned is not None else None

    def note(self) -> str | None:
        """The line a tool result carries, or None before the guest has said
        anything that tells."""
        lang = self.language()
        if lang is None:
            return None
        name = NAMES.get(lang, lang)
        if self._pinned is not None:
            return ("ภาษาของบทสนทนานี้ตอนนี้คือภาษา%s (ลูกค้าเลือกที่ปุ่มภาษา ขอ หรือพูดภาษานี้ล่าสุด): ตอบเป็นภาษา%s "
                    "ทั้งคำตอบ แม้ข้อความในผลนี้เป็นภาษาอื่น; ลูกค้าพูดเป็นประโยคภาษาอื่นเมื่อไหร่ ตอบเป็นภาษาที่เขาพูด "
                    "คำสั้นหรือสำเนียงไม่ใช่การเปลี่ยนภาษา" % (name, name))
        return ("ภาษาของบทสนทนานี้คือภาษา%s: ตอบเป็นภาษา%sทั้งคำตอบ แม้ข้อความในผลนี้เป็นภาษาอื่น; "
                "คำสั้นหรือประโยคเดียวที่ฟังเหมือนภาษาอื่น (สำเนียง เสียงหลุด) ไม่ใช่การเปลี่ยนภาษา "
                "เปลี่ยนเมื่อลูกค้าขอ หรือพูดภาษาใหม่สองประโยคติดเท่านั้น" % (name, name))
