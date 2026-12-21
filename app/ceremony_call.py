"""Her name first (CEREMONY_NAME_FIRST, owner 24 Nov 2026 ~17:40): the words of Khun Miki that CALL her, and what a
question of his means when its words are not the script's.

"ให้ทั้งหมดที่หุ่นจะตอบก็ต่อเมื่อมีคำว่า emma ไม่ว่าจะถามไปแล้วหรือยังไม่ถาม ... ในกรณีที่เขาพูดชื่อ emma แล้วยังพูดก็ยังไม่ตอบ
รอจนกว่าเขาจะพูดเสร็จ ... ให้หุ่นมองหาคีย์เวิร์ด ... บางทีคำไม่ตรงกับสคริป์ แต่ความหมายเหมือนกันก็ได้"

Pure text in, answer out: no state, no I/O, no logging of his words. app/ceremony_follow.py keeps the state.

* `called`: he speaks TO her ("Emma, where is ...", "... in particular, Emma?"), not about her ("Emma just told us ...",
  "how Emma can help us", "ask Emma to play it later").
* `is_request`: he asks for something, he does not tell the guests about it.
* `by_meaning`: the one cue whose `means` patterns (host.json) are in his words, or None (none / a tie).
"""
from __future__ import annotations

import functools
import re

#: Her name as the recogniser writes it. "Ma," / a caption that opens with a comma (", how can you help us?") is her
#: name with its head lost (rehearsal 24 Nov): only where nothing else could stand.
_NAME = r"(?:emmas?|emmah|emmar|emar|emme|emmi|emmer|emmett?|emmerd|ema|emmy|hemma|gemma|jemma|amma|imma|ima|em ma|em a)"
NAME = re.compile(r"\b" + _NAME + r"(?:['’]s(?=\s*(?:[,?!.]|$)))?(?![a-z])", re.IGNORECASE)
_HEAD_LOST = re.compile(r"^\s*(?:(?:hey|hi|hello|ok|okay|so|well|now|and)[\s,]+)?(?:(?:ma|mama|amy|mr|m a|emmanuel)\s*[,?]|,|\.\s*,)",
                        re.IGNORECASE)
_WORD = re.compile(r"[a-z']+")
#: ...and with its head lost at the END of his sentence ("..., Ma." / "..., Ma?"): set off by a comma, closing the sentence.
#: Blind ASR set 26 Nov: 9 of 144 garbled questions ended so; robot logs 24-26 Nov: a word "Ma" anywhere else 0 times.
_TAIL_LOST = re.compile(r",\s*ma\s*(?=[.?!]|$)", re.IGNORECASE)
#: Her name written in another script inside his English words (25 Nov 18:23: " エマ 、 technology in embassy" was
#: not_called; noise test 26 Nov: 39/42 of these lost). Read as "Emma" only when nothing else in the caption is in that
#: other script -- a caption of the staff's Thai with her Thai name is the room's (and a Thai-only one never gets here:
#: transcript_filter._thai_only drops it first). Robot logs 24-26 Nov: "เอ็มม่า" 8 times, every one in Thai-only talk.
_OTHER_NAMES = ("เอ็มม่า", "เอมม่า", "เอ็มมา", "เอมมา", "เอ็มม้า", "อิมม่า", "เอ็มอา", "エマ", "エンマ", "艾玛", "艾瑪", "엠마", "Эмма", "эмма")
_OTHER_SCRIPT = re.compile("[฀-๿぀-ヿ一-鿿가-힯Ѐ-ӿ]")


def _latin_name(text: str) -> str:
    t = text or ""
    if not any(n in t for n in _OTHER_NAMES) or not re.search(r"[A-Za-z]", t):
        return t
    out = t
    for n in sorted(_OTHER_NAMES, key=len, reverse=True):
        out = out.replace(n, " Emma ")
    return t if _OTHER_SCRIPT.search(out) else " ".join(out.replace(" ,", ",").replace(" 、", ",").split())

#: The word before her name that makes it ABOUT her whatever comes after...
_ABOUT_STRONG = frozenset("ask asked asking let lets welcome meet with introduce named call called invite invited thank "
                          "and hear heard watch watched make made give gave gives robot at "
                          # her name as the object of a verb said to the GUESTS (blind set 26 Nov: "Please remember Emma
                          # when you visit our sales gallery." got a live answer). Not "see"/"like": an ASR with no comma
                          # turns "I would like, Emma, ..." into "like Emma" -- a call.
                          "remember visit find follow hug photograph applaud love".split())
#: ...and the word that does unless he asked first and ends on her name ("where is it Emma?").
_ABOUT_BEFORE = frozenset("as how what when if that than to by about our is was the like for from of see seen where why "
                          "whether because while until after before have had".split())
#: ...a helper verb right before her name asks the GUESTS about her ("Can Emma open the curtains?", "Isn't Emma great?")
#: unless he stops on it ("My question is Emma, how many units?"). The chatter audit of 24 Nov: the curtains opened on it.
_HELPER_BEFORE = frozenset("can can't could will won't would does doesn't did didn't do don't isn't aren't wasn't is was has "
                           "hasn't should".split())
#: ...and telling what was or will be said to her ("I told Emma, turn off the lights. And she did.", "When I say Emma,
#: turn off ...", "My friend said hey Emma ..."). Not "I must say Emma, you know the details very well".
_REPORTED = re.compile(r"\b(?:(?:told|tells|tell|said|says|saying)(?:\s+(?:hey|hi|hello))?|"
                       r"(?:can|could|will|would|when i|when you|when we|if i|if you|if we|later i|just|only)\s+say\s*,?(?:\s+(?:hey|hi|hello))?)\s*$",
                       re.IGNORECASE)
#: ...and the word after it.
_ABOUT_AFTER = frozenset("said says say told tells just has had was knows know's remembers mentioned mentions explained "
                         "explains showed shows already answered answers does did introduced introduces also recommends "
                         "recommended suggested suggests 's speaks spoke talks talked helps wants gave gives".split())
#: A helper verb after her name is about her unless he goes on to "you / we / I / it / there / this / that".
_HELPER = frozenset("will can could would is should may might must shall".split())
_TO_HER = frozenset("you we i it there this that us everyone what where how".split())
#: ("Emma is the pool deep?" asks; "Emma is the smart assistant" tells.)
_TO_HER_IF_ASKED = frozenset("the our your my".split())


#: What follows her name and a comma when he tells the guests of her.
_TOLD_OF_HER = re.compile(r"\s*,\s*(?:as (?:you|we|everyone) (?:can|all|will)|who (?:is|can|will|has|was)|our (?:new |smart |own )?(?:robot|assistant|host)|"
                          r"the (?:smart |new )?(?:robot|assistant))\b", re.IGNORECASE)
#: A sentence put to the hall after a word to her ("Thank you, Emma. How many of you came by car?").
#: (not "the ways in which you can help us", blind set 27 Nov: a relative "which" is no question to the hall)
_TO_THE_HALL = re.compile(r"\b(?:how many|who|(?<!in )(?<!by )(?<!of )(?<!to )(?<!for )which|any|some|all|most) (?:of )?(?:you|the guests|our guests)\b(?! (?:think|recommend|suggest))|"
                          r"\braise your hands?\b|\bladies and gentlemen\b|\b(?:everyone|everybody),? please\b|\bplease,? (?:everyone|everybody)\b|"
                          r"\b(?:sit down|take (?:your|a) seats?)\b", re.IGNORECASE)


def _plain_head(sentence: str) -> str:
    """The sentence with her name and a comma after it out of its head ("Emma, I want to tell ..." -> "I want to tell ...")."""
    return re.sub(r"^\s*(?:(?:hey|hi|hello|ok|okay|so|now)[\s,]+)?" + _NAME + r"\b[\s,]*", "", sentence or "", flags=re.IGNORECASE)


def _words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower().replace("’", "'"))


#: What he asks her to do NOW, in a request put through the guests (the verb after "... Emma to" / "Perhaps Emma can").
_ASK_VERBS = (r"(?:tell|show|share|explain|describe|play|open|turn|switch|print|say|present|start|put|screen|introduce|"
              r"inform|give|bring|enlighten|begin|run|roll|answer|recommend|suggest|prepare|pass|close|light|restore|try|"
              r"walk us|take us|handle|provide|help us|help everyone|help our guests)")  # (not "... for Emma to take a rest")
#: He asks her through the guests, now -- an MC's formal phrasing (blind set 27 Nov, 46 of 87 misses: "Let's ask Emma where
#: our project is located.", "May I ask Emma to turn off the lobby lights?", "Perhaps Emma can share with everyone ...",
#: "I would like Emma to tell us where it is.", "It would be wonderful if Emma could tell ...", "Let us hear from Emma ...",
#: "Let's have Emma try a live example."). A call, though her name follows a word that is otherwise ABOUT her ("ask",
#: "let", "hear", "like", "for", "if"). Not "You can ask Emma anything", not "Let's give / welcome Emma", not Emma's.
#: Who asks: he, or "we" with him -- never "you can ask Emma to ...", "our staff ask Emma to ...", "it's easy for Emma to ..."
#: (review 27 Nov: those TELL the guests what she does, and played the lights / curtains / the quotation).
_I_ASK = (r"(?:let'?s|let us|may i|might i|can i|could i|allow me to|i'?d like to|i would like to|i want to|i'?d|i would|"
          r"i will now|i'?ll now|now i'?ll|now i will|we'?d like to|we would like to)\s+(?:now\s+)?")
_ASKED_THROUGH_GUESTS = re.compile(
    r"\b" + _I_ASK + r"(?:ask|request|trouble|call (?:on|upon))\s+" + _NAME + r"\b(?!['’]s)"
    # ("Let us invite Emma to tell everyone ...", not "Let's invite Emma to the stage.")
    r"|\b" + _I_ASK + r"invite\s+" + _NAME + r"\s+to\s+(?:now\s+)?" + _ASK_VERBS + r"\b"
    # ("Let's have Emma try a live example." -- not "Let's have Emma on stage." / "... a round of applause for Emma")
    r"|\b(?:let'?s|let us)\s+(?:now\s+)?hear from\s+" + _NAME + r"\b(?!['’]s)"
    r"|\b(?:let'?s|let us)\s+(?:now\s+)?have\s+" + _NAME + r"\s+(?:" + _ASK_VERBS[3:-1] + r"|try)\b"
    # (a wish to hear her NOW -- "everybody would appreciate hearing from Emma ..."; not "You'll be hearing from Emma
    # throughout the evening", review 27 Nov evening)
    r"|\b(?:would|'d)\s+(?:like|love|appreciate|enjoy)\s+(?:to\s+)?hear(?:ing)? from\s+" + _NAME + r"\b(?!['’]s)"
    r"|\b(?:perhaps|maybe)\s*,?\s+" + _NAME + r"\s*,?\s+(?:can|could|would|might)\s+(?:now\s+)?" + _ASK_VERBS + r"\b"
    # "I would like Emma to tell us ...", "the audience would love Emma to explain ...", "everyone wants Emma to say ..."
    # (review 27 Nov evening: not "our guests WILL ask Emma to print ...", "every day our guests ask Emma to ..." -- told)
    r"|\b(?:i|we)(?:'d| would)?\s+(?:like|love|want)\s+" + _NAME + r"\s+to\s+(?:now\s+)?" + _ASK_VERBS + r"\b"
    r"|\b(?:everyone|everybody|the audience|our guests|the guests|all of us)\s+(?:(?:would|'d)\s+(?:like|love)|wants?)\s+"
    + _NAME + r"\s+to\s+(?:now\s+)?" + _ASK_VERBS + r"\b"
    # "it is time for Emma to screen ...", "it would be nice for Emma to describe ..." (not "it's easy for Emma to ...",
    # not "It's not time for Emma to ... yet")
    r"|\b(?<!not )(?:time|nice|good|great|wonderful|lovely|perfect) for\s+" + _NAME + r"\s+to\s+(?:now\s+)?" + _ASK_VERBS + r"\b"
    # ("It would be wonderful if Emma could tell ..." -- not "What if Emma could ...", "Imagine if Emma could ...";
    # "whether Emma can ..." is gone: "I don't know whether Emma can turn off the lights" called her)
    # (review 27 Nov evening: only a wish -- "wonderful / grateful / I wonder if Emma could ..." -- not "Even if Emma could
    # ...", "Who knows if ...", "I wonder what would happen if ...")
    r"|\b(?:wonderful|great|nice|lovely|good|grateful|happy|helpful|perfect|glad|thankful|appreciate it|wonder|wondered|"
    r"wondering)\s+if\s+" + _NAME + r"\s+(?:could|would|might)\s+(?:now\s+)?" + _ASK_VERBS + r"\b",
    re.IGNORECASE)
#: ...and not for later ("Later I will ask Emma to play the video", "Let's ask Emma to play it later", review 27 Nov
#: evening: "Once the CEO finishes, I'd ask Emma to turn off the lobby lights." / "In a few minutes ..." / "When the
#: speeches end, I would like Emma to ..." turned the lights off NOW).
_NOT_NOW = re.compile(r"\b(?:later|afterwards?|(?<!looking )(?<!look )(?<!looks )after(?! (?:me|us|you|him|her|them|all)\b)|(?<!how )soon|shortly|tomorrow|tonight|next time|another (?:time|day)|"
                      r"one day|some ?day|next (?:week|month|year)|"
                      r"in a (?:few )?(?:moments?|minutes?|bit|while|second)|in (?:\w+ )?(?:minutes?|seconds?)|at the end|"
                      r"before we (?:leave|go home|finish)|once(?! (?:more|again)\b)|when (?:the|our|we|you|they|everyone|everybody|it|he|she|i)|"
                      r"yet|not time|throughout|eventually|until)\b",
                      re.IGNORECASE)                 # (not "Before we go further, ...": that is now)
#: ...and not his report of it ("He said let's ask Emma where the project is.", "I told him we'd ask Emma to play the video.")
_TOLD_BEFORE = re.compile(r"\b(?:said|says|told|tells|telling|saying)\b", re.IGNORECASE)


#: In a question put to her ("Let's ask Emma what happens after the handover", "... how it works once you move in") its
#: "after" / "once" / "when" are the question's words, not his timing: only the plain words for later count there.
_NOT_NOW_PLAIN = re.compile(r"\b(?:later|afterwards|(?<!how )soon|shortly|tomorrow|tonight|next time|another time|"
                            r"in a (?:few )?(?:moments?|minutes?|bit|while|second)|in (?:\w+ )?(?:minutes?|seconds?)|"
                            r"yet|not time|throughout|eventually)\b", re.IGNORECASE)
_A_QUESTION = re.compile(r"\s*,?\s*(?:what|where|how|why|which|who|whom|whose|when|whether|if|about)\b", re.IGNORECASE)
#: ...after it, only taking it back ("... the lights. Not yet.") -- not the next thing's timing ("Let's ask Emma where
#: our project is located. We will watch the video later.", review 27 Nov evening: that blocked the question).
_TAKEN_BACK = re.compile(r"\b(?:not yet|not now|wait|hold on|hold that|never ?mind|cancel)\b", re.IGNORECASE)


def asked_through_guests(text: str) -> bool:
    """"Let's ask Emma where our project is located." -- a request to her now, said to the hall. His timing is read in
    the sentence before and the sentence of the request (a transcript may cut "When the video ends." off as its own),
    and after it only a taking back."""
    t = " ".join(_latin_name(text).split())
    for m in _ASKED_THROUGH_GUESTS.finditer(t):
        before = re.split(r"(?<=[.!?])\s*", t[:m.start()])
        head = before[-1]
        if _TOLD_BEFORE.search(head):
            continue
        if re.search(r"\b(?:not|never|no)\b|n't\b", " ".join(head.lower().replace("’", "'").split()[-4:])):
            continue                                 # ("It's not a good time for Emma to ...", "It is never a good time ...")
        prev = before[-2] if len(before) > 1 else ""
        rest = t[m.end():]
        cut = re.search(r"[.!?](?:\s|$)", rest)
        tail, after = (rest[:cut.end()], rest[cut.end():]) if cut else (rest, "")
        timing = _NOT_NOW_PLAIN if _A_QUESTION.match(rest) else _NOT_NOW   # (the question's own words: its tail only --
        return not (_NOT_NOW.search(" ".join((prev, head, t[m.start():m.end()])))   # "After dinner, let's ask Emma about")
                    or timing.search(tail) or _TAKEN_BACK.search(after))
    return False


def called(text: str) -> bool:
    """He calls her in these words (at least one mention of her name that is not ABOUT her)."""
    t = " ".join(_latin_name(text).split())
    if not t:
        return False
    if (_HEAD_LOST.match(t) or _TAIL_LOST.search(t)) and len(_words(t)) >= 3:
        return True
    if asked_through_guests(t):
        return True
    for m in NAME.finditer(t):
        before, after = t[:m.start()], t[m.end():]
        prev = re.search(r"([a-z']+)\s*$", before.lower())
        prev = prev.group(1) if prev and not re.search(r"[.,!?;:]\s*$", before) else None
        stop_after = bool(re.match(r"\s*[.,!?;:]|\s*$", after))
        tail = _words(after)
        nxt = tail[0] if tail else None
        nxt2 = tail[1] if len(tail) > 1 else None
        if after.lower().startswith(("'s", "’s")):
            continue                                     # Emma's answer, Emma's here
        first = not re.search(r"[a-z']+[^a-z']+[a-z']+\s*$", re.split(r"[.!?]", before.lower())[-1])
        if _REPORTED.search(before):
            continue
        if prev in _HELPER_BEFORE and not (after.lstrip()[:1] == "," and not re.match(r"\s*,\s*(?:everyone|everybody|guys)\b", after)) \
                and not (prev in ("do", "did") and stop_after and _asks_before(before)):
            continue                                     # ("What should we do Emma?" asks her)
        if prev in _ABOUT_STRONG and not (prev == "and" and stop_after) and not (prev == "welcome" and first):
            continue
        if prev in _ABOUT_BEFORE and not ((stop_after or prev in ("that", "it", "this")) and _asks_before(before)):
            continue
        if stop_after:
            if _TOLD_OF_HER.match(after) and "?" not in after and not _PLEASE.search(after):
                continue                                 # "Emma, as you can see, is a very smart robot."
            return True
        if nxt in ("really", "always", "never", "still", "even") and nxt2 in _ABOUT_AFTER | {"knows", "remembers", "looks", "does", "is", "has"}:
            continue                                     # "Wow, Emma really knows the details."
        if nxt in _ABOUT_AFTER or nxt == "to" or (nxt == "here" and nxt2 in ("is", "can", "will", "has")):
            continue                                     # "I told Emma to ...", "we want Emma to ...", "Emma here is our robot"
        if nxt in _HELPER and nxt2 not in _TO_HER and not (nxt2 in _TO_HER_IF_ASKED and "?" in after):
            continue
        if nxt == "and" and nxt2 in ("i", "our", "the", "me", "we"):
            continue                                     # "Emma and I will ..."
        return True
    return False


def only_her_name(text: str) -> bool:
    """"Emma?", "Emma, please." -- her name and nothing to go on."""
    return called(text) and len([w for w in _plain(text).split() if w not in ("please", "hey", "hello", "so", "ok", "okay")]) == 0


#: The words of a thank-you / a well-done and nothing else ("Thank you, Emma.", "Great answer, Emma.", "Well done, Emma").
_THANKS_ONLY = frozenset("thank thanks you so much very great good answer answers job well done excellent perfect wonderful "
                         "amazing nice lovely brilliant fantastic that's that was a an the okay ok wow really".split())
_THANKS_CORE = frozenset("thank thanks great good excellent perfect wonderful amazing nice lovely brilliant fantastic done".split())


def only_thanks(text: str) -> bool:
    """He thanks her or says well done, and nothing more: it closes the exchange -- no question of his follows in it."""
    words = _plain(text).split()
    return bool(words) and all(w in _THANKS_ONLY for w in words) and any(w in _THANKS_CORE for w in words)


def _asks_before(before: str) -> bool:
    """"... what is that, Emma?" / "... where is it Emma?": a question came before her name."""
    return bool(re.search(r"\b(?:what|where|how|which|who|when|can you|could you|please)\b", before.lower()))


_REQUEST_START = re.compile(
    r"(?:what|where|how|which|who|when|why|can you|could you|would you|will you|can we|could we|may i|may we|shall we|"
    r"do you|do we|does|is there|is it|are there|are we|have you|has it|you tell|tell|show|please|play|open|turn|switch|"
    r"print|spin|pin|stay|suppose|i would like|i'd like|i would love|i'd love|i want|i prefer|we would like|we'd like|"
    r"we want|make|watch|give|explain|introduce|describe|let's|lets|let us|help|start|run|put|bring|prepare|draw|close|"
    r"pass|send|issue|walk us|run us|say|share|pull|light|imagine|pretend|say i|any|anything|regarding|about|compare|"
    # an MC's short command on stage (blind set 27 Nov: "Emma, go ahead, lights off in the lobby.", "Emma, roll the
    # Embassy World Story!", "Okay, Emma, lights back up in the lobby.", "Emma, let there be light, lobby lights on again.")
    # (not "Lights, camera, action!" -- review 27 Nov: the lights only with what to do with them)
    r"go ahead|roll|kill|cue|let there be|(?:lobby )?lights? (?:off|on|out|back|up))\b", re.IGNORECASE)
_FILLER_START = re.compile(
    r"^(?:(?:ok|okay|so|and|well|wow|now|no|yes|yeah|alright|all right|right|great|good|very good|perfect|excellent|"
    r"thanks|thank you|thank you very much|then|but|ma|hello|hi|hey|dear|"
    r"in that case|first|next|finally|lastly|also|just|maybe|um|uh|er|again|once more|sorry|excuse me|pardon)\b[\s,]*)+", re.IGNORECASE)


_TO_GUESTS = re.compile(r"^please (?:be|welcome|enjoy|give|join|take|have|look|wait|say (?:hello|hi|thank)|come|don't|do not|excuse)\b",
                        re.IGNORECASE)
#: "please" asks -- of her ("lights on please"), not of the guests ("please welcome ...", "please be careful").
_PLEASE = re.compile(r"\bplease\b(?! (?:be|welcome|enjoy|give|join|take|have|look|wait|say (?:hello|hi|thank)|come|don't|do not|excuse))", re.IGNORECASE)
_CURIOUS = re.compile(r"(?:want|wants|like|love|curious|eager|happy)(?:s|d)? to (?:know|hear|learn|understand) "
                      r"(?:what|how|where|which|why|more|about)", re.IGNORECASE)


#: What he is about to TELL the guests ("I want to tell everyone ...", "We would like to thank ..."), and what he asks of the
#: guests after a filler ("So please be patient with us.") -- no request to her (long-talk test 24 Nov night).
_TOLD = re.compile(r"^(?:(?:now|and|so|well|okay|ok|first|today)[\s,]+)*(?:i|we) (?:want|would like|wish|'d like|'d love|would love) "
                   r"to (?:tell|thank|say|show you|invite|welcome|introduce|share|explain|talk|announce|present)\b", re.IGNORECASE)
_TO_GUESTS_AFTER = re.compile(r"^(?:(?:so|and|now|ok|okay|well|then)[\s,]+)+please (?:be|take|enjoy|welcome|join|have|wait)\b",
                              re.IGNORECASE)


#: A clause that opens like a question and is a statement: "Where we are located is ...", "What makes it special is ...".
_WH_STATEMENT = re.compile(r"^(?:what|where|how|why|when)\s+(?:we|i|you|they|it|our \w+|the \w+|this \w+)(?:\s+[a-z']+){1,4}?"
                           r"\s+(?:is|are|was|were)\b", re.IGNORECASE)


#: An MC's polite or formal request (blind set 27 Nov, 21 of 87 misses): "I wonder if you could ...", "Perhaps you could ...",
#: "would you be so kind as to ...", "I'd be grateful if ...", "Kindly ...", "if you wouldn't mind, ...", "our guests are
#: curious about ...", "There is something I would like to learn from you, Emma, namely ...". Not "time for" / "nice to".
_POLITE_ASK = re.compile(
    r"\bi wonder(?:ed)?\b.{0,20}\b(?:if|whether)\b"
    r"|\b(?:perhaps|maybe)\s*,?\s+(?:" + _NAME + r"\s*,?\s+)?(?:you|" + _NAME + r")\s*,?\s+(?:can|could|might|would)\b"
    r"|\bbe so kind\b|\b(?:grateful|appreciate it|thankful) if\b"
    # ("kindly" as "please": not what the GUESTS are asked -- "Kindly take your seats, Emma will start soon.", review 27 Nov)
    r"|\bkindly\b(?! (?:be|welcome|enjoy|give|join|take|have|look|wait|come|don't|do not|excuse|remain|stay|keep|stand|sit|"
    r"raise|put your|switch your|turn your|silence|move|make your|follow|note|be aware|be advised|remember|keep in mind|"
    r"notice))"                                          # (review 27 Nov evening: "Kindly note the lights will go off ...")
    r"|\bif you (?:could|would|can|might|wouldn't mind|would not mind|don't mind|do not mind)\b|\b(?:would|do) you mind\b"
    r"|\b(?:would|'d) (?:like|love) to (?:hear|learn|know|understand)\b|\b(?:curious|eager|keen|dying) (?:about|to)\b"
    r"|\b(?:appreciate|love|like|enjoy) (?:hearing|to hear)\b|\bwould be (?:nice|great|wonderful|lovely|good|helpful) (?:if|for)\b"
    r"|\bmay i ask (?:you|if|whether|what|where|how|which|when|for)\b|\bmight i (?:ask|trouble) you\b"
    # his choice, in her own question's window ("A room facing the sea would be my preference.", "I'd prefer ...",
    # "We would love a room that faces the ocean.", "What I am hoping for is ...", "Ideally ...", "My wish is ...")
    # (the noun as his answer -- "is ...", "would be ...", "my choice, a sea view", "... would be my preference." --
    # not "Our choice of location was deliberate", review 27 Nov evening)
    r"|\b(?:my|our) (?:preference|choice|wish)(?=\s+is\b|\s+would be\b|\s*[,:.!]|\s*$)"
    r"|\b(?:i'?d|i would|we'?d|we would) (?:prefer|love a|love an|love to have|"
    r"(?:very much )?appreciate a)\b|\b(?:delighted|happy|glad) with (?:a|an)\b"
    r"|\bideally\b(?! (?:located|situated|placed|positioned|set))|\bhoping for\b"
    r"|\blooking for (?:a|an) (?:\w+ )?(?:room|unit|condo|home|apartment|residence|place|view)\b",
    re.IGNORECASE)


def is_request(text: str) -> bool:
    """He is asking for something, not telling the guests about it."""
    last = re.split(r"(?<=[.!?])\s+", " ".join((text or "").split()))[-1]
    if "?" not in (text or "") and (_TOLD.search(_plain_head(last)) or _TO_GUESTS_AFTER.match(last.strip())):
        return False
    if _TO_THE_HALL.search(last) and not NAME.search(last):
        return False                                     # (the hall is asked, not she)
    if "?" in (text or "") or _CURIOUS.search(text or "") or _PLEASE.search(text or ""):
        return True
    if _POLITE_ASK.search(_latin_name(text or "")) or asked_through_guests(text or ""):
        return True
    for clause in re.split(r"[.!?,;]+|\b" + _NAME + r"\b", text or "", flags=re.IGNORECASE):
        if _TO_GUESTS.match(clause.strip()) or _TOLD.search(clause.strip()) or _TO_GUESTS_AFTER.match(clause.strip()):
            continue
        if _WH_STATEMENT.match(_FILLER_START.sub("", clause.strip())):
            continue                                     # ("Where we are located is one of the best places ...")
        clause = clause.strip()
        if clause and (_REQUEST_START.match(clause) or _REQUEST_START.match(_FILLER_START.sub("", clause))):
            return True
    return False


_ATTENTION = re.compile(r"^(?:(?:please|now|ok|okay|so|just) )*(?:listen|wait|hold on|one (?:moment|second|minute)|a moment|get ready|"
                        r"be ready|pay attention|look at me|come on)\b")
_TELL_ME = re.compile(r"^(?:please )?(?:tell|explain|describe|talk|show)\b")
_HOW = re.compile(r"^(?:what|where|how|which|who|when|why)\b")
_THEM = re.compile(r"\b(?:it|them|that|this|those|these|one)\b")
#: ("should": review 28 Nov night -- "Emma, should we turn it off?" read as a bare five-word cue in `act_refusal`, and the
#: lobby went dark; "should we ..." opens a question, not an order)
_QUESTION = re.compile(r"^(?:what|where|how|which|who|when|why|can|could|would|will|do|does|did|is|are|have|has|may|shall|"
                       r"should)\b")


def only_attention(text: str) -> bool:
    """"Emma, please listen." -- he is about to say something: nothing to answer, she goes on listening."""
    plain = _plain(last_words(text, 1))
    return len(plain.split()) <= 5 and bool(_ATTENTION.match(plain))


_UNFINISHED = frozenset("know the a an of to and or about for with is are was be what how where which who when our my your its "
                        "if that like please can could would will you we i us tell show in on at from see hear "
                        "many much".split())
#: A command that is only its verb so far ("Emma, turn off", "Emma, please open"): the thing comes in his next words. With
#: anything else said ("lights off", "turn it off", "start the video") it is whole (review 24 Nov night: the verb alone at
#: the end of every finished command made "Emma, please turn the lights off" wait for ever without a full stop).
_VERB_END = frozenset("off open close turn play print start switch draw".split())
_VERB_ONLY = _VERB_END | frozenset("please can could would will you now just hey ok okay so".split())


#: All he said so far is the opening of a question ("Emma, do we have", "Emma, can you tell me"): more is coming.
_OPENER_ONLY = re.compile(r"^(?:(?:so|and|okay|ok|um|uh|well|hey|now|please)\s+)*(?:do (?:we|you) have|is there|are there|"
                          r"(?:can|could|would) you (?:tell|show|give) (?:me|us)|(?:tell|show|give) (?:me|us)|what (?:is|are)|"
                          r"where (?:is|are)|how (?:many|much|big|far|long)|do you know|i (?:want|would like|'d like) to know)$")
#: Words a question never ends on (no "?" and no full stop): a line is not pressed on them, the next words come first
#: ("So Emma," / "what facilities are" / "on the third floor?" pressed the facilities line before the floor came).
_DANGLING = frozenset("are is was were the a an of to and or about for with our my your their many much".split())


def dangling(text: str) -> bool:
    """His words stop where no question can end: wait for the rest before pressing anything (long-talk test 24 Nov night)."""
    words = _plain(text).split()
    if not words or "?" in (text or "") or (text or "").rstrip().endswith((".", "!")):
        return False
    return words[-1] in _DANGLING or bool(_OPENER_ONLY.match(" ".join(words)))


def unfinished(text: str) -> bool:
    """He stopped in the middle ("I would like to know", "can you tell us about the"): more is coming."""
    words = _plain(text).split()
    if not words or "?" in (text or "") or (text or "").rstrip().endswith((".", "!")):
        return False
    return (words[-1] in _UNFINISHED or (words[-1] in _VERB_END and all(w in _VERB_ONLY for w in words))
            or bool(_OPENER_ONLY.match(" ".join(words))))


def is_question(text: str) -> bool:
    return "?" in (text or "") or bool(_QUESTION.match(_FILLER_START.sub("", _plain(text))))


def asks_how(text: str) -> bool:
    return bool(_HOW.match(_FILLER_START.sub("", _plain(text))))


def points_back(text: str) -> bool:
    """"Emma, please turn them off." -- what "them" is was said just before her name."""
    plain = _plain(text)
    return len(plain.split()) <= 6 and bool(_THEM.search(plain))


def short(text: str, words: int = 6) -> bool:
    """So few words that they are the question, however the recogniser left them ("Emma and all project different.")."""
    return len(_plain(text).split()) <= words


#: A short sentence that TELLS (conversation review 26 Nov, card 2 offline probes: "Emma, you will turn off the lights
#: later." played "Turning off the lobby lights now" and the Shelly lights really went off; "Emma, I'll print the quotation
#: later." printed it; "Emma, the facilities are amazing." played the 20 s facilities line) -- its own subject and verb:
#: a contracted subject ("I'll", "you're"), or a subject word and later a verb of its own. Not a question, an order or a
#: bare noun phrase ("Emma, the location?", "Emma and all project different.").
_SHORT_TOLD = re.compile(
    r"^(?:(?:and|so|well|okay|ok|oh|wow|yes|yeah|now|then|but|hey)\s+)*(?:"
    r"(?:i|we|you|they|he|she|it|that|this|there|everyone|everybody)'(?:ll|m|re|s|ve|d)\b"
    r"|(?:i|we|you|they|he|she|it|this|that|these|those|the|our|my|your|their|everyone|everybody|everything|all)\b"
    r".*\b(?:is|are|was|were|am|will|would|look|looks|looked|seem|seems|feel|feels|know|knows|knew|love|loves|"
    r"remember|remembers|sound|sounds|think|thinks|see|sees|saw)\b)")
#: (not "can / could / do / should / need / want": a garbled question keeps them -- "Emma, our can to heal us." was "how
#: can you help us", rehearsal 24 Nov -- and "you can turn off the lights now" asks; "I would like ..." is a request by
#: `is_request` before this is read)


def short_request(text: str) -> bool:
    """`short`, and not a sentence that tells (`_SHORT_TOLD`): a question mark, an order, a bare noun phrase."""
    if not short(text):
        return False
    if "?" in (text or ""):
        return True
    return not _SHORT_TOLD.match(_plain(text))


# ---- what he means ------------------------------------------------------------------------

def _plain(text: str) -> str:
    """Lower case, her name and punctuation out, one space between words (what the `means` patterns read)."""
    t = NAME.sub(" ", _TAIL_LOST.sub(" ", _latin_name(text)).lower().replace("’", "'"))
    return " ".join(re.sub(r"[^a-z0-9' ]+", " ", t).split())


def last_words(text: str, min_words: int = 3) -> str:
    """His last sentence, with the one before it while it is too short to mean anything ("..., Emma?", "Please.")."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", " ".join((text or "").split())) if p.strip()]
    out = ""
    for p in reversed(parts):
        out = (p + " " + out).strip()
        if len(_plain(out).split()) >= min_words:
            break
    return out


#: A sentence that sets up the question after it (a role he plays): it belongs to the question, it is not told.
_PREMISE = re.compile(r"\b(?:suppose|supposing|imagine|pretend|let'?s say|let us say)\b|"
                      r"\b(?:i'?m|i am|we'?re|we are) (?:a |an )?(?:customer|buyer|client|investor|family)\b", re.IGNORECASE)


def asked_part(text: str) -> str:
    """From the last sentence that opens by calling her, to the end ("We saw the rooms. Emma, how can you help us?" ->
    "Emma, how can you help us?"); the whole when none does. A premise right before it stays with it (blind set 26 Nov:
    "Suppose I am a customer with my wife and my children, looking for a room. Emma, how would you help me?" played
    question 1 -- "how would you help" without the customer who rules question 1 out)."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", " ".join((text or "").split())) if p.strip()]
    for k in range(len(parts) - 1, 0, -1):
        if NAME.search(" ".join(parts[k].split()[:3])) and called(parts[k]):
            while k > 0 and _PREMISE.search(parts[k - 1]):
                k -= 1
            return " ".join(parts[k:])
    return " ".join(parts)


@functools.lru_cache(maxsize=4096)
def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern)


def find(pattern: str, text: str) -> re.Match | None:
    """re.search(pattern, text) for a pattern STRING of host.json / extra.host.json, compiled once per process.
    Why (28 Nov): the paraphrase round took the patterns one decision reads from 496 to ~1,065 -- past re's own
    512-entry cache, so every re.search recompiled every pattern: by_meaning 0.8 -> 59 ms, one decision 6-7 -> 64 ms on
    the PC (slower on the robot, and it runs on the event loop). Every data pattern goes through here, not re.search."""
    return _rx(pattern).search(text)


def by_meaning(text: str, rules: dict) -> dict | None:
    """`rules` = {cue: {"means": [pattern, ...], "not": [pattern, ...], "next"?: [...], "alike"?}}. The one cue of which a pattern is in his last
    sentence -- or, when the last sentence names none, in the whole of a short utterance. A tie = the longest stretch of
    his words matched wins; as long = None."""
    whole = " ".join((text or "").split())
    asked = _plain(asked_part(whole))
    for piece in dict.fromkeys((last_words(whole), whole if len(_plain(whole).split()) <= 40 else "")):
        plain = _plain(piece)
        if not plain:
            continue
        hits = {}
        for cue, row in rules.items():
            if any(find(p, plain) for p in row.get("not") or ()):
                continue
            if any(find(p, asked) for p in row.get("not_all") or ()):
                continue                                 # ("I am a customer with a family. How would you help?")
            spans = [m.end() - m.start() for p in row.get("means") or () for m in [find(p, plain)] if m]
            if row.get("next") and not is_question(piece) and not _TELL_ME.match(plain):
                # (only while this line is the very next: a bare answer to her question, praise before a joke)
                spans += [m.end() - m.start() for p in row["next"] for m in [find(p, plain)] if m]
            if spans and (row.get("tell") or short_request(piece) or is_request(piece)):
                # (a question / a command of his is ASKED: "I think everyone wants to see the technology" is told)
                hits[cue] = max(spans)
        if hits:
            ranked = sorted(hits.items(), key=lambda kv: -kv[1])
            if len(ranked) > 1 and ranked[1][1] == ranked[0][1]:
                return None
            n = len(plain.split())
            return {"verdict": "match", "cue": ranked[0][0], "by": "means", "cover": 1.0,
                    "second": 1.0 if len(ranked) > 1 else 0.0, "matched": max(1, n), "tokens": n, "heard": n}
    return None


# ---- the lines that switch, show or print something real ----------------------------------------------------------
# host.json `"act": true`: the lobby lights off (s08_l06) and back on (s08_l10), the curtains (s08_l14), the two films
# (s07_l02, s09_l02), the quotation (s05_l11). Review 27 Nov evening (243 sentences through the real path, 1,393 cases
# that must play none of them): the word matcher is a bag of words and the near path pressed with no request check --
# "Emma, please don't open the curtains.", "Emma, turn off the lights after the applause.", "Emma, everyone saw the
# lobby lights turn off.", "Emma, who opened the curtains?", "My wife told me, Emma, turn off the lights when you
# leave." each fired real hardware (666 wrong plays). A missed line is pressed by the staff; a wrong one switches the
# lobby mid-speech -- so these lines answer only to an order, now, in their own words (`act_refusal`), whichever path
# found them. Measured on the blind MC sets (2,295 asks): see CHANGELOG 27 Nov evening.

#: what an order to one of them does (a negation before one of these is "don't"). "make": the paraphrase round (28 Nov)
#: gave the lights "make the lobby dark / bright again" -- "Emma, please don't make the lobby bright." switched the real
#: lights on, "don't make the curtains open" opened them (no verb here = no negation seen).
_ACT_VERB = (r"(?:turn|switch|shut|put|power|take|kill|cut|close|open|draw|pull|play|show|start|run|roll|screen|print|"
             r"prepare|issue|light|bring|restore|brighten|darken|dim|watch|spin|make)")   # (not "see": "I don't see why not")
#: idioms with a negation in them that refuse nothing ("if you don't mind, please ...", "I can't wait", "don't make us
#: wait, play the video!")
_ACT_IDIOMS = re.compile(r"\b(?:(?:if you )?(?:don'?t|do not) mind|can'?t wait|cannot wait|no problem|not only|"
                         r"why not|let us not forget|let'?s not forget|not forgetting|"
                         r"(?:don'?t|do not) make (?:us|me|them|everyone|everybody|the guests|our guests) wait)\b")
_ACT_NEGATED = re.compile(
    r"\b(?:don'?t|do not|does not|doesn'?t|never|not|no need to|no reason to|shouldn'?t|should not|won'?t|will not|"
    r"wouldn'?t|can'?t|cannot|mustn'?t|must not|needn'?t|forget to|forget about)\s+(?:\w+\s+){0,2}?" + _ACT_VERB + r"\w*\b"
    r"|\bno (?:lights?|lighting|lamps?|curtains?|blinds?|video|videos|film|movie|clip|quotation|quote)\b"
    r"|\bnot (?:yet|now|today|tonight|right now)\b|\b(?:cancel|skip|never ?mind)\b|\bhold (?:on|off|it)\b"
    r"|\bnot (?:a good|the right) (?:idea|time|moment)\b|\bbad idea\b|\btoo (?:early|soon)\b|\b(?:lights? off|curtains?)\s*\?\s*no\b")
#: ...and not for later. ("Before the official preview, Emma, please play ..." is the script's own line: before X is
#: NOW; "before we finish, please print it", "after all this technology", "looking after me", "when you're ready" too.)
_ACT_LATER = re.compile(
    r"\b(?:later|afterwards?|(?<!how )soon|shortly|tomorrow|tonight|next time|another (?:time|day)|one day|some ?day|"
    r"next (?:week|month|year)|in a (?:few )?(?:moments?|minutes?|bit|while|seconds?|secs?)|"
    r"in (?:just )?a (?:sec(?:ond)?|moment|minute|bit|while)|in (?:\w+ )?(?:minutes?|seconds?|hours?)|at the end|"
    r"as soon as|until|till|eventually|not time|"
    r"(?<!looking )(?<!look )(?<!looks )(?<!looked )after(?! (?:me|us|you|him|her|them|all)\b)|once(?! (?:more|again)\b)|"
    r"when (?!you(?:'re| are) ready)(?:the|our|we|i|they|he|she|it|everyone|everybody|someone|guests|you)|"
    r"before you (?:turn|switch|open|play|print|start|show|run|close)|"
    r"(?:at|by) (?:\d|noon|midnight|sunset|sunrise|dinner|lunch)|"
    r"wait (?:for|until|till) (?:my|the|our|me|everyone))\b")
#: an order in a polite or indirect form (the blind MC sets: "Might I trouble Emma to ...", "Perhaps Emma could print
#: ...", "Could the quotation be printed ...", "Do show the ... video", "if you would be so kind", "Okay Emma, hit it")
_ACT_ASKS = re.compile(
    r"\b(?:can|could|would|will) you\b|\bplease\b|\blet'?s\b|\blet us\b|\bgo ahead\b|\b(?:what|how) about\b|"
    r"\b(?:is|would) it (?:be )?possible (?:for you )?to\b|\b(?:may|might|can|could) (?:i|we) (?:ask|have|see|trouble)\b|"
    r"\b(?:could|can|may) we (?:have|see|get|watch)\b|\bwould you mind\b|\b(?:i|we)(?:'d| would) (?:like|love|appreciate)\b|"
    r"\bperhaps\b|\bif you (?:would|could|please|will|opened|turned|played|printed|switched|showed|ran)\b|"
    r"\bwould be (?:so )?(?:pleased|grateful|great|wonderful|lovely|nice|happy|kind)\b|\bwould appreciate\b|"
    r"\b(?:do|hit) (?:show|print|play|run|open|turn|switch|start)\b|\bhit (?:it|play)\b|"
    r"\b(?:waiting|eager|keen|dying) to (?:see|watch)\b|"
    r"\b(?:could|can|may|might) (?:the|our|this|that|it|they|those) (?:\w+ ){0,3}be (?:printed|played|opened|turned|shown|switched|run|started)\b")
#: "Let's ask Emma who opened the curtains." -- a question put to her, not an order
_ACT_ASK_HER_WH = re.compile(r"\bask\s+" + _NAME + r"\s+(?:who|what|how|when|why|where|whether|if|which)\b")
#: someone else's words told to her ("My wife told me, Emma, turn off the lights", "a guest just asked me if you can
#: turn off the lights") -- not "as I said, please ..."
_ACT_REPORTED = re.compile(
    r"(?<!as i )(?<!as we )\b(?:told|tells|said|says|say|asked|asks|saying)\b(?:\s+(?:me|us|him|her|them|you|everyone))?"
    r"[\s,:\"“]*(?:" + _NAME + r"[\s,]*)?(?:\w+\s+){0,3}?" + _ACT_VERB + r"\w*\b")
#: a world of "if" ("Emma, imagine you could turn off the lights of the whole city.") -- not "the story we wish to tell"
_ACT_IMAGINED = re.compile(r"\b(?:imagine|imagining|pretend|suppose|supposing|what if|if only)\b")
#: his Thai: the word matcher read the line's own Thai words; "don't / not yet / later" in Thai holds it
_THAI = re.compile("[฀-๿]")
_ACT_THAI_NO = re.compile("อย่า|ไม่ต้อง|ยังไม่|ไว้ก่อน|ทีหลัง|เดี๋ยวค่อย|ไม่ใช่ตอนนี้|ยกเลิก")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def act_refusal(text: str, row: dict, *, reply: bool = False) -> str | None:
    """Why `row` (a host.json line with `"act": true`, as ceremony_follow.lines() keeps it) must NOT play on `text` (his
    words since he called her) -- "means" / "not" / "negated" / "later" / "asks_her" / "reported" / "imagined" /
    "question" / "told" -- or None: it is his order, now.

    The ORDER is the sentence(s) in which the line's own words are (`means`, or `act_also`: an order as a pronoun or a
    bare noun -- "Turn them off, please.", "Emma, lights, please." -- read here only, never by the meaning match); a
    sentence before or after it ("Thank you, Emma, for all the information so far." / "I think you will love it.") is
    not read for its words -- only a taking back after it ("..., Emma. Not yet."). His Thai: the word matcher matched the
    Thai line; only a Thai "don't / later" holds it. `reply`: his bare answer to her own question ("Yes, please.") --
    `means_reply` / `means_next` count, and no order form is asked of it."""
    whole = " ".join(_latin_name(text or "").replace("’", "'").split())
    parts = [p for p in _SENTENCE.split(whole) if p.strip()] or [whole]
    # (`means_next`: his bare answer while this line is the very next -- "Emma, yes please." to "shall I print it?")
    means = (list(row.get("means") or ()) + list(row.get("act_also") or ()) + list(row.get("means_next") or ())
             + (list(row.get("means_reply") or ()) if reply else []))

    def hits(t: str) -> bool:
        plain = _plain(t)
        return bool(plain) and any(find(p, plain) for p in means)

    thai = bool(_THAI.search(whole))
    order = [p for p in parts if hits(p)]
    if order:
        # his LAST sentence with the line's words is the order: an earlier one of his talk to the guests ("You will see
        # the lobby lights turn off and the curtains open later today. Please open the lobby curtains.") is not read
        order = order[-1:]
    else:
        if not (hits(whole) or thai):
            return "means"                               # (a lead-in -- "Let's start with the lobby lights." -- or loose words)
        order = parts                                    # (across sentences: "Now the story, Emma. Play the video!")
    if thai and _ACT_THAI_NO.search(whole):
        return "negated"
    if any(find(p, _plain(" ".join(order))) for p in row.get("not") or ()):
        return "not"
    for piece in order:
        low = piece.lower()
        if _ACT_NEGATED.search(_ACT_IDIOMS.sub(" ", low)):
            return "negated"
        if _ACT_LATER.search(low):
            return "later"
        if _ACT_ASK_HER_WH.search(low):
            return "asks_her"
        if _ACT_REPORTED.search(low):
            return "reported"
        if _ACT_IMAGINED.search(low):
            return "imagined"
    end = max(parts.index(p) for p in order)
    if any(_TAKEN_BACK.search(p) for p in parts[end + 1:]):
        return "negated"
    # the order form is read in the order and the one sentence after it ("..., Emma. Could you put it on for us?")
    asked = " ".join(order + parts[end + 1:end + 2])
    low_asked = asked.lower()
    last = order[-1]
    plain_last = _plain(last)
    bare = "?" in last and not _QUESTION.match(_FILLER_START.sub("", plain_last)) and len(plain_last.split()) <= 5
    if is_question(last) and not _ACT_ASKS.search(low_asked) and not bare:
        return "question"                                # ("Emma, and the curtains?" is his cue: no wh-, no "do / is")
    if not reply and not (is_request(asked) or short_request(last) or _ACT_ASKS.search(low_asked) or thai):
        return "told"
    return None
