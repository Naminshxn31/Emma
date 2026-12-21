"""Her live reply in the ceremony that RECITES a script line, or CLAIMS one of its real acts (log review 28 Nov 2026).

Two live replies got past every gate that afternoon (.tmp/logreview-1128/report.md sections 5.1 and 5.2):

* 16:03:57 -- the collar mic picked her own recorded s02_l03 + s02_l05 up from the robot's speaker (a segment open
  16:03:21-16:03:56, 30 s over the two lines). Gemini answered that segment with the intro AGAIN, 9 s of it. The
  segment opened before the recording, so the reply's "heard" was the recorded line's server turn (NoiseReplyGate
  skips every ceremony check for one), and `recited_line` only knew replies that start with her context's quote mark.
* 16:17:37 -- an off-script live answer said "Turning off the lobby lights now." (s08_l06's own words) and no light
  command was sent: s08_l06 had played at 16:15:52 and the lights were back on since 16:16:11.

(a) `recital`: the OPENING of her reply against every script line's English (CEREMONY_FILE) and every extra line's
    (floor1_ceremony.extra.json). The measure: the longest run of consecutive words shared with one line that starts
    at her first or second word (a courtesy opener -- "Certainly, Khun Miki." -- stripped first), out of her first
    RUN_WORDS words. MIN_RUN of them = a recital. Measured on every English model turn in the robot logs of 24, 25, 26
    and 28 Nov (scratch: measure_recital.py): her recorded/read lines and the live re-recitals score 10 of 10; the
    live answers that must stay score at most 6 of 10 ("The project's main swimming pool is 155 metres long." 6/9,
    "The building is 8 storeys high, and the roof level..." 6/10, today's 15:03:38 location answer 3/10); a one-word
    paraphrase of s02_l05 scored 8. Plain bag-of-words / bigram overlap could not tell "We offer studios, 1-bedroom
    units, and 2-bedroom units. Studios range..." (a real answer, 0.75) from a recital -- the run has to start where
    her reply starts.
(b) `act_claim`: a sentence of her reply that says one of the acts is happening (host.json `"act": true` rows: the
    lights off / on, the curtains, the two films, the quotation) -- "turning off the lobby lights now", "I'm opening
    the curtains", "the lobby lights are off", "please enjoy the video", "I'm preparing the quotation" -- while that
    act's line has not been played (pressed or by his words) in the last ACT_FRESH_S -- nor the device itself done it
    (the lights switched or found so, the curtains sent: `device_fresh`). Offers, questions, "can", negations and
    plans ("later", "before the video") are no claims. Review 28 Nov (descriptions = silence on stage): a STATE needs a
    now-word or her own subject and no preposition/object after it ("the curtains are open on the sea side", "lights
    are on a timer", "the quotation is ready for this unit" are descriptions), and an "-ing" with a verb after it is a
    subject ("Switching off the lights is one tap in our app"). An act line whose English names none of the families
    below is still covered by (a).

Both are decided on her opening, so the reply gate holds a live ceremony reply until RUN_WORDS whole words of her
transcript are in (or the reply ends, or HOLD_BYTES of her audio): her transcript runs far ahead of her voice (28 Nov:
10+ words within the second of her first audio), so the hold costs a fraction of a second. Never raises: anything
broken = "clear" (the reply goes on to the gate's other rules, as before).
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata

logger = logging.getLogger("condo_voice.ceremony_recital")

#: Her opening: this many words after a courtesy opener.
RUN_WORDS = 10
#: ...and this many of them in one run of a line's words = she is reciting it.
MIN_RUN = 8
#: The run may start at her first or second word ("So, hello, Khun Miki, and hello, everyone...").
RUN_STARTS = 2
#: At most this much of her audio is held while the opening is not yet in (24 kHz 16-bit mono: 4 s of voice).
HOLD_BYTES = 24000 * 2 * 4
#: An act line played this recently: her saying it is happening is true.
ACT_FRESH_S = 60.0

#: A number is one word ("81.5", "1,066" -- split, a short answer of figures reads as a long run of a line).
_WORD = re.compile(r"\d+(?:[.,]\d+)*|\w+(?:'\w+)?")
_COURTESY = re.compile(r"^(?:(?:certainly|of course|sure|okay|ok|alright|all right|yes|absolutely|with pleasure|great|"
                       r"right away|no problem|thank you|thanks)\b[\s,!.]*(?:khun\s+miki\b[\s,!.]*)?)+")


def _clean(text: str | None) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower().replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", t.replace("«", " ").replace("»", " ")).strip()


def words(text: str | None) -> list[str]:
    return _WORD.findall(_clean(text).replace("-", " "))


def opening(text: str | None, *, final: bool = True) -> list[str]:
    """Her first words after a courtesy opener. Not final: the last word may still be cut ("pleas" + "e consult" --
    28 Nov 16:35:21) and is left out unless the text after it has started."""
    t = _COURTESY.sub("", _clean(text))
    ws = words(t)
    if not final and ws and t and (t[-1].isalnum() or t[-1] == "'"):
        ws = ws[:-1]
    return ws[:RUN_WORDS]


# ---- the lines -----------------------------------------------------------------------------

_STOCK: dict = {}


def reset() -> None:
    _STOCK.clear()


def lines() -> dict[str, tuple]:
    """cue id -> (the words of its English, word -> positions): the script's cues and the extra lines'. Cached on the loaded documents
    (event_script.load hands back the same object while the file is unchanged). {} = no script."""
    from app import event_script

    main = event_script.load()
    try:
        from app import ceremony_extra

        extra = ceremony_extra._doc()
    except Exception:                                    # noqa: BLE001 -- the script's own lines still count
        extra = None
    key = (id(main), id(extra))
    held = _STOCK.get("lines")
    if held is not None and held[0] == key and held[2] is main and held[3] is extra:
        return held[1]
    out: dict[str, tuple] = {}
    for doc in (main, extra):
        if doc is None:
            continue
        for c in event_script.cues(doc):
            ws = words(c.get("en"))
            if c.get("id") and ws:
                index: dict[str, list[int]] = {}
                for j, w in enumerate(ws):
                    index.setdefault(w, []).append(j)
                out[str(c["id"])] = (ws, index)
    _STOCK["lines"] = (key, out, main, extra)
    return out


def _runs(ws: list[str], line: tuple) -> tuple[int, int]:
    """(the longest run of `ws` starting at one of its first RUN_STARTS words that is a run of `line`'s words, the
    longest such run that reaches the END of `ws` -- one more word may still extend it). `line` = (words, word ->
    positions): asked on every transcript chunk of a held reply, 70-odd lines a time."""
    words_of, index = line
    best = alive = 0
    n = len(ws)
    for i in range(min(RUN_STARTS, n)):
        for j in index.get(ws[i], ()):
            k = 0
            while i + k < n and j + k < len(words_of) and ws[i + k] == words_of[j + k]:
                k += 1
            best = max(best, k)
            if i + k == n:
                alive = max(alive, k)
    return best, alive


def recital(text: str | None, *, final: bool = True) -> tuple[str, str | None]:
    """("drop", cue) her opening is that line; ("hold", None) it may still turn out to be; ("clear", None) it is not."""
    ws = opening(text, final=final)
    table = lines()
    if not table:
        return "clear", None
    # (`could`: some run may still reach MIN_RUN in her first RUN_WORDS words -- one alive at her last word, or one
    # that may yet start at a word not in)
    best_run, best_cue = 0, None
    could = len(ws) < RUN_STARTS and RUN_WORDS - len(ws) >= MIN_RUN
    for cue_id, line in table.items():
        run, alive = _runs(ws, line)
        if run > best_run:
            best_run, best_cue = run, cue_id
        if alive and alive + (RUN_WORDS - len(ws)) >= MIN_RUN:
            could = True
    if best_run >= MIN_RUN:
        return "drop", best_cue
    if final or len(ws) >= RUN_WORDS or not could:
        return "clear", None
    return "hold", None


# ---- the acts ------------------------------------------------------------------------------

_LIGHTS = r"(?:(?:the|our|all|those|these|lobby|hall|room|venue)\s+){0,3}(?:lights?|lighting|lamps?)"
_CURTAINS = r"(?:(?:the|our|all|those|these|lobby|hall)\s+){0,3}(?:curtains?|blinds?|drapes?)"
_FILM = (r"(?:(?:the|our|this|a|short|tech|technology|smart|story|project|final|last|embassy|world)\s+){0,3}"
         r"(?:video|film|movie|clip|vdo)")
_QUOTE = r"(?:(?:the|a|your|this|that|our|sample|unit's)\s+){0,3}(?:quotation|quote)"

#: A state followed by a preposition or an object is a description, not her act: "the curtains are open ON the sea side",
#: "lights are on A timer", "the video is on OUR website", "the quotation is ready FOR this unit" (review 28 Nov).
_DESCRIBED = (r"(?!\s+(?:on|in|at|for|from|with|during|by|to|of|all|every|each|until|through|across|along|over|around|"
              r"throughout|a|an|the|our|your|their|its|this|that|these|those|so|as)\b)")

#: family -> (what in an act line's English names it, its VERB claims, its STATE claims, its PRESENT claims).
#: * a verb ("turn off the lights") is about now only when the sentence says so (`_verb_claim`);
#: * a state ("the lobby lights are off") only with a now-word or her own subject in the sentence (`_STATE_NOW`,
#:   `_OWN`) and never followed by a preposition or an object (`_DESCRIBED`);
#: * a presentation ("Everyone, please enjoy the video.", "Here's the video.") opens its sentence and is one by itself.
FAMILIES = {
    "lights_off": (r"\blights?\b.*\boff\b|\boff\b.*\blights?\b", (
        r"\b(?:turn|switch|shut|put|dim|kill)\w*\s+(?:off|out|down)\s+" + _LIGHTS + r"\b",
        r"\b(?:turn|switch|shut|put|dim|kill)\w*\s+" + _LIGHTS + r"\s+(?:off|out|down)\b",
    ), (
        r"\b" + _LIGHTS + r"\s+(?:are|is|'re|go|goes|going|have gone|has gone|have been|has been)\s+"
        r"(?:now\s+|just\s+|being\s+|all\s+)?(?:off|out|down|turned off|switched off|dimmed)\b" + _DESCRIBED,
        r"^(?:(?:and|so|now)\s+)?" + _LIGHTS + r"\s+(?:off|out)\b" + _DESCRIBED,
    ), ()),
    "lights_on": (r"\blights?\b.*\bon\b", (
        r"\b(?:turn|switch|put|bring|power)\w*\s+(?:back\s+)?on\s+" + _LIGHTS + r"\b",
        r"\b(?:turn|switch|put|bring|power)\w*\s+" + _LIGHTS + r"\s+(?:back\s+)?(?:on|up)\b",
    ), (
        r"\b" + _LIGHTS + r"\s+(?:are|is|'re|come|comes|coming|have come|has come|have been|has been)\s+"
        r"(?:now\s+|just\s+|being\s+|all\s+)?(?:back\s+)?(?:on|up|turned on|switched on)\b" + _DESCRIBED,
        r"^(?:(?:and|so|now)\s+)?" + _LIGHTS + r"\s+back\s+on\b" + _DESCRIBED,
    ), ()),
    "curtains_open": (r"\bcurtains?\b.*\bopen|\bopen\w*\b.*\bcurtains?\b", (
        r"\b(?:open|draw|pull)\w*\s+(?:back\s+|open\s+)?" + _CURTAINS + r"\b",
    ), (
        r"\b" + _CURTAINS + r"\s+(?:are|is|'re|have been|has been)\s+(?:now\s+|just\s+|being\s+)?"
        r"(?:open|opening|opened|drawn|drawing)\b" + _DESCRIBED,
    ), ()),
    "curtains_close": (r"\bcurtains?\b.*\bclos|\bclos\w*\b.*\bcurtains?\b", (
        r"\b(?:clos|shut)\w*\s+" + _CURTAINS + r"\b",
    ), (
        r"\b" + _CURTAINS + r"\s+(?:are|is|'re|have been|has been)\s+(?:now\s+|just\s+|being\s+)?"
        r"(?:closed|closing|shut)\b" + _DESCRIBED,
    ), ()),
    "film": (r"\b(?:video|film|movie|clip|story)\b", (
        r"\b(?:play|show|start|roll|run|screen|begin)\w*\s+(?:you\s+)?" + _FILM + r"\b",
        r"\bput\w*\s+on\s+" + _FILM + r"\b",
    ), (
        r"\b(?:video|film|movie|clip)\s+(?:is|will be|has)\s+(?:now\s+|just\s+)?(?:playing|starting|started|rolling|"
        r"coming up|about to (?:start|play|begin))\b" + _DESCRIBED,
    ), (
        r"^(?:(?:everyone|ladies and gentlemen|so|now|and|okay)\W+)*(?:please\s+)?enjoy\s+(?:the|our|this)\s+"
        r"(?:\w+\s+){0,3}(?:video|film|movie|clip|story)\b(?!\s+(?:room|wall|area|lounge|zone|theater|theatre|screen))",
        r"^(?:(?:and|so|now)\s+)?here(?:'s| is| comes)\s+" + _FILM + r"\b",
    )),
    "quotation": (r"\b(?:quotation|quote)\b", (
        r"\b(?:prepar|print|generat|creat|send|draft)\w*\s+(?:you\s+)?" + _QUOTE + r"\b",
        r"\b(?:put\w*\s+together|get\w*\s+ready)\s+" + _QUOTE + r"\b",
    ), (
        r"\b" + _QUOTE + r"\s+(?:is|has been|will be)\s+(?:now\s+|just\s+)?(?:ready|being prepared|being printed|"
        r"printing|printed|prepared|on (?:its|the) way)\b" + _DESCRIBED,
    ), ()),
}
#: Her own subject right before the verb makes it a claim: "I'm turning", "let me turn", "I'll turn", "I've turned".
_MARKED_END = re.compile(r"\b(?:i'm|i am|i'll|i will|i've|i have|i just|let me|let's|we're|we are|we'll|we will|we've|"
                         r"we have)\s+(?:(?:now|just|also|already|going to|gonna)\s+){0,2}$")
#: ...her own subject anywhere in a STATE's sentence ("I have the quotation ready now", "let me ... the lights are off")
_OWN = re.compile(r"\b(?:i'm|i am|i've|i have|let me|we're|we've|we have)\b")
#: ...or the verb opening the sentence as "-ing" ("Turning off the lobby lights now."), or "now" in it.
_OPENS = re.compile(r"^(?:(?:and|so|now|okay|ok)\s+)?")
_NOW = re.compile(r"\b(?:now|right now|right away|at once)\b")
#: A state is about now only with one of these in its sentence (review 28 Nov: "Yes, Khun Miki, the quotation is ready
#: for this unit." was a claim) -- or her own subject.
_STATE_NOW = re.compile(r"\b(?:now|right now|right away|just|has been|have been)\b")
#: An "-ing" with a verb of its own after it is the sentence's SUBJECT, not her act: "Switching off the lights IS one tap
#: in our smart home app" (review 28 Nov). Only her own subject right before it makes it hers again.
_FINITE_AFTER = re.compile(r"\b(?:is|are|was|were|takes?|took|makes?|made|means?|lets?|needs?|requires?|helps?|gives?|"
                           r"saves?|works?|happens?|feels?|looks?|costs?|uses?|becomes?|stays?|keeps?)\b")
#: A sentence that says nothing is happening now: an offer, "can", a negation, a plan, a condition.
_NOT_A_CLAIM = re.compile(r"\b(?:not|never|cannot|can't|cant|don't|doesn't|won't|isn't|aren't|unable|no longer|can|could|"
                          r"may|might|would|should|able|if|unless|later|after|before|when|whenever|until|soon|"
                          r"tomorrow|tonight|next|lets you|allows)\b|n't\b")
_QUESTION_START = re.compile(r"^(?:would|shall|should|do|does|did|can|could|may|will you|are you|is it|what|how|which|"
                             r"when|where|why|who)\b")
_SENTENCE = re.compile(r"[^.!?;]+[.!?;]*")


def _compiled() -> dict:
    held = _STOCK.get("families")
    if held is None:
        held = {fam: (re.compile(names), [re.compile(v) for v in verbs], [re.compile(s) for s in states],
                      [re.compile(p) for p in presents])
                for fam, (names, verbs, states, presents) in FAMILIES.items()}
        _STOCK["families"] = held
    return held


def _verb_claim(sentence: str, match: re.Match) -> bool:
    """A verb claim's match is about now: her own subject right before it, "now" in the sentence, or its -ing verb
    opening the sentence -- and an -ing with a verb of its own after it is a subject, not a claim."""
    marked = bool(_MARKED_END.search(sentence[:match.start()]))
    verb = sentence[match.start():].split(" ", 1)[0]
    if not marked and verb.endswith("ing") and _FINITE_AFTER.search(sentence[match.end():]):
        return False
    if marked or _NOW.search(sentence):
        return True
    head = _OPENS.match(sentence)
    return match.start() == (head.end() if head else 0) and verb.endswith("ing")


def _state_claim(sentence: str) -> bool:
    return bool(_STATE_NOW.search(sentence) or _OWN.search(sentence))


def act_families(cue_en: str | None) -> list[str]:
    """Which claim families an act line's English names ("Turning off the lobby lights now." -> lights_off)."""
    t = _clean(cue_en)
    return [fam for fam, (names, _verbs, _states, _presents) in _compiled().items() if names.search(t)]


def claims(text: str | None) -> list[str]:
    """The act families a sentence of `text` says are happening (no act line looked at)."""
    found = []
    for raw in _SENTENCE.findall(_clean(text)):
        s = _COURTESY.sub("", raw.strip().rstrip(".!;").strip()).strip()
        if not s or raw.rstrip().endswith("?") or _QUESTION_START.search(s) or _NOT_A_CLAIM.search(s):
            continue
        for fam, (_names, verbs, states, presents) in _compiled().items():
            if fam in found:
                continue
            if (any(p.search(s) for p in presents)
                    or (any(p.search(s) for p in states) and _state_claim(s))
                    or any(_verb_claim(s, m) for p in verbs for m in p.finditer(s))):
                found.append(fam)
    return found


def act_cues() -> dict[str, list[str]]:
    """family -> the act lines (host.json `"act": true`) that perform it. {} = no host file / no act."""
    from app import ceremony_follow, event_script

    out: dict[str, list[str]] = {}
    for cue_id, row in (ceremony_follow.lines() or {}).items():
        if not row.get("act"):
            continue
        c = event_script.cue(cue_id)
        for fam in act_families(c.get("en") if c else None):
            out.setdefault(fam, []).append(cue_id)
    return out


def fired(cue_id: str, now: float | None = None) -> bool:
    """That act line is playing, or was played in the last ACT_FRESH_S (app/event_cues.py `runs` / `last`)."""
    from app import event_cues

    if any(isinstance(r, dict) and r.get("id") == cue_id for r in (event_cues.STATE.get("runs") or {}).values()):
        return True
    last = (event_cues.STATE.get("last") or {}).get(cue_id) or {}
    at = last.get("at")
    clock = time.time() if now is None else now
    return bool(last.get("ok")) and isinstance(at, (int, float)) and clock - at <= ACT_FRESH_S


#: The devices themselves: a family whose act really happened without its line (review 28 Nov: card 2's own
#: `lights_moment("card2")`, event_order's already-so swap, the curtains' buttons) is true too.
_DEVICE = {"lights_off": ("lights", "off"), "lights_on": ("lights", "on"),
           "curtains_open": ("curtains", "open"), "curtains_close": ("curtains", "close")}


def device_fresh(fam: str, now: float | None = None) -> bool:
    """The lights were switched to / found as it says (event_tour.lights_switched), or the curtains sent that way
    (event_tour._CURTAINS_LAST), in the last ACT_FRESH_S. Never raises: unknown = not fresh."""
    kind = _DEVICE.get(fam)
    if kind is None:
        return False
    clock = time.time() if now is None else now
    try:
        from app import event_tour

        if kind[0] == "lights":
            at = event_tour.lights_switched(kind[1])
        else:
            last = event_tour._CURTAINS_LAST
            at = last.get("at") if last.get("want") == kind[1] and last.get("ok") else None
        return isinstance(at, (int, float)) and clock - at <= ACT_FRESH_S
    except Exception:                                    # noqa: BLE001
        return False


def act_claim(text: str | None) -> str | None:
    """The act line her words claim when none of that act's lines fired lately and the device itself did not do it
    either -- None = no such claim."""
    fams = claims(text)
    if not fams:
        return None
    acts = act_cues()
    for fam in fams:
        lines_of = acts.get(fam)
        if lines_of and not any(fired(c) for c in lines_of) and not device_fresh(fam):
            return lines_of[0]
    return None


def judge(text: str | None, *, final: bool, recite: bool, act: bool) -> tuple[str, str | None]:
    """NoiseReplyGate's question about her opening: ("recited_line" | "act_claim", cue) = drop the reply; ("hold",
    None) = not enough of it in yet; ("clear", None) = neither. Never raises: anything broken = clear."""
    try:
        held = False
        if recite:
            verdict, cue = recital(text, final=final)
            if verdict == "drop":
                return "recited_line", cue
            held = verdict == "hold"
        if act:
            if not final and len(opening(text, final=False)) < RUN_WORDS:
                return "hold", None
            cue = act_claim(text)
            if cue is not None:
                return "act_claim", cue
        return ("hold", None) if held else ("clear", None)
    except Exception:                                    # noqa: BLE001 -- her reply, never this check
        logger.exception("ceremony recital: judging a reply")
        return "clear", None
