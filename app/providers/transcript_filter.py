"""
Strip affective-dialogue annotations out of Gemini's output transcript.

With `enable_affective_dialog` on, the transcript stream carries emotion
labels alongside the words the model actually speaks:

    emotion_user
    calmness
    emotion_model
    joy
    สวัสดีค่ะ ยินดีต้อนรับ...

Those are internal signals, not speech, so they must not reach the on-screen
conversation. Dropping the feature would fix it too, but that's what makes
the reply's tone follow the guest's, so filter instead.

The awkward part is that transcripts arrive as **deltas** — a marker can be
split across two messages (`"emo"` then `"tion_model\njoy\n"`). So this holds
back any trailing text that could still turn out to be the beginning of a
marker, and releases it once it's clear it isn't.
"""
from __future__ import annotations

import re
import time

MARKERS = ("emotion_user", "emotion_model")

# A marker is followed by whitespace and one label word (calmness, joy, …).
# The trailing \s ensures the label is complete before we drop it.
_MARKER_RE = re.compile(
    r"(?:%s)\s*[A-Za-z_]+\s" % "|".join(re.escape(m) for m in MARKERS)
)
# Same thing but allowing an unterminated label at the very end of the buffer.
_PARTIAL_MARKER_RE = re.compile(
    r"(?:%s)\s*[A-Za-z_]*\s*\Z" % "|".join(re.escape(m) for m in MARKERS)
)


#: Non-speech markup in the transcript of her speech: robot 27 Oct 17:21,
#: after a story she "said" "<no speech>{pause}" (split "<no " / "speech>
#: {pause}") over a moment of silent audio -- shown on the screen as her
#: line. Eval outputs carried "</em>". Speech transcribed has no angle or
#: curly brackets in any language this robot speaks; a tag is letters only.
#: At most three words, the first right after the bracket: a stray "<" or "{"
#: before a sentence ("The lobby <" + "is on the ground floor") is no tag,
#: and was held to the turn's end and dropped with the words after it
#: (review 27 Oct).
_TAG_WORDS = r"[A-Za-z][A-Za-z_-]*(?: [A-Za-z_-]+){0,2}"
_TAG_RE = re.compile(r"</?%s>|\{%s\}" % (_TAG_WORDS, _TAG_WORDS))
#: The opening of a tag still arriving at the end of the buffer.
_PARTIAL_TAG_RE = re.compile(r"(?:</?(?:%s ?)?|\{(?:%s ?)?)\Z" % (_TAG_WORDS, _TAG_WORDS))


def _held_suffix_len(buf: str) -> int:
    """How many trailing chars could still become a marker, so must wait."""
    for marker in MARKERS:
        # Longest suffix of buf that is a proper prefix of this marker.
        limit = min(len(buf), len(marker) - 1)
        for size in range(limit, 0, -1):
            if marker.startswith(buf[-size:]):
                return size
    return 0


class TranscriptBudget:
    """Never let the output transcript run far ahead of the output audio.

    The output transcript is the server's transcription of what the model
    SAYS, so it cannot honestly be much longer than the audio behind it.
    2026-10-11 (FAQ eval, gemini-3.8-live): one turn's transcript carried
    2,241 characters of the model's own planning ("1. **Analyze User
    Request**: The user is asking about ... Let's call `search_condo_info`")
    over 7.5 s of audio — 300 characters a second where speech is 12-15.
    On the robot that text is the speech bubble a guest reads. One in 2,143
    eval turns, none in 8,172 logged gallery replies: rare, and exactly the
    kind of thing nobody would notice until a customer photographed it.

    The allowance is generous (40 characters per second of audio, plus 120
    for the opening words that can land before their audio does), so real
    speech in any language never meets it; what it cuts is text with no
    audio behind it. Per turn: reset on turn_complete and on an interrupt.

    Text past the allowance is HELD, not dropped, and goes out as her audio
    makes room for it (`release`, called by the provider on every audio
    chunk); only what is still held when the turn ends never had audio
    behind it and is dropped (`close`). Robot 28 Nov, the Event app: the
    pools_all story's whole transcript came in the first second of a 26.6 s
    answer; the cut dropped its last 92 characters (Aqua Cinema, the 2,157
    sq.m. line) for good, so the caption lost its end and the page's clock
    never got a piece after the last kept one -- beats 3-7 fired together at
    the end, 1.4-15.4 s behind her voice (story_report lag_ms). 27 Oct: 12 of
    these on story answers (up to 157 of 380 characters), every one inside
    120 + 40/s of the turn's final audio. The planning leak this exists for
    is cut as before: 2,241 characters on 7.5 s of audio still shows at most
    420 of them, and markdown still ends the turn's text at once.
    """

    CHARS_PER_SECOND = 40
    SLACK_CHARS = 120
    #: Held text goes out in pieces of at least this many characters (or all
    #: of it): one piece per audio chunk would be a socket message per word.
    RELEASE_MIN_CHARS = 20
    #: Most text that may wait for her audio. Held text goes out first in,
    #: first out, so a planning leak with no markdown would come out at
    #: 40 characters a second AHEAD of her real answer (review 28 Nov, sim:
    #: 2,000 plain characters, an 81-character answer, 7.5 s of audio -- 420
    #: leak characters shown and none of the answer; before holding it was 120
    #: and 79). Past this the turn is cut the old way: what is held is dropped,
    #: and from then on text past the allowance is dropped, not held. The
    #: story answers that came early needed far less: 92 held characters
    #: (pools_all, 28 Nov), at most 157 of 380 (27 Oct, 12 answers).
    MAX_HELD_CHARS = 600
    #: A transcription of speech has no markdown; the leaked planning did
    #: ("1.  **Analyze User Request**", "`search_condo_info`"). The ratio alone
    #: still let ~400 of its characters through, so text carrying these marks
    #: ends the turn's transcript — from that delta on, nothing more is shown
    #: until the next turn.
    #: NOT a paragraph break, though the leak had those too (review 12 Oct): a
    #: verse the model formats as lines arrives as one atomic "\n\n..." chunk
    #: with no audio, and that chunk is the ONLY signal session.py has to ask
    #: for it out loud (`_respeak_silent_block`). Tainting on "\n\n" silenced
    #: the respeak too — the guest got nothing at all. The rate cap still
    #: bounds such a block.
    _NOT_SPEECH = ("**", "`")

    def __init__(self, bytes_per_second: int) -> None:
        self._bps = bytes_per_second
        self.reset()

    def reset(self) -> None:
        self._audio_bytes = 0
        self._chars = 0
        self._tainted = False
        self._held = ""
        self._overflow = False          # held past MAX_HELD_CHARS: this turn cuts the old way
        self.dropped = 0

    def add_audio(self, nbytes: int) -> None:
        self._audio_bytes += nbytes

    def _room(self) -> int:
        budget = self.SLACK_CHARS + self.CHARS_PER_SECOND * self._audio_bytes / self._bps
        return max(0, int(budget) - self._chars)

    def _take(self, room: int) -> str:
        out, self._held = self._held[:room], self._held[room:]
        self._chars += len(out)
        return out

    def allow(self, text: str) -> str:
        """The part of the held text plus `text` that may be shown now; the
        rest waits for her audio (`release`) or the turn's end (`close`)."""
        if self._tainted or any(mark in text for mark in self._NOT_SPEECH):
            self._tainted = True
            # what was still held came with the leak: never shown either
            self.dropped += len(text) + len(self._held)
            self._held = ""
            return ""
        self._held += text
        out = self._take(self._room())
        if self._overflow or len(self._held) > self.MAX_HELD_CHARS:
            self._overflow = True
            self.dropped += len(self._held)
            self._held = ""
        return out

    def release(self) -> str:
        """Held text her audio since has made room for, or "" (none held, or
        room for less than RELEASE_MIN_CHARS of more than that)."""
        if not self._held:
            return ""
        room = self._room()
        if room < min(len(self._held), self.RELEASE_MIN_CHARS):
            return ""
        return self._take(room)

    def close(self) -> None:
        """The turn's end: text still held never had audio behind it."""
        self.dropped += len(self._held)
        self._held = ""


class TranscriptFilter:
    """Streaming filter: feed deltas in, get display-safe text out."""

    def __init__(self) -> None:
        self._buf = ""

    def feed(self, delta: str) -> str:
        self._buf = _TAG_RE.sub("", self._buf + delta)
        out_parts: list[str] = []

        while True:
            match = _MARKER_RE.search(self._buf)
            if match:
                out_parts.append(self._buf[: match.start()])
                self._buf = self._buf[match.end():]
                continue
            break

        # A marker whose label hasn't finished arriving yet: keep waiting.
        partial = _PARTIAL_MARKER_RE.search(self._buf)
        if partial:
            out_parts.append(self._buf[: partial.start()])
            self._buf = self._buf[partial.start():]
            return "".join(out_parts)

        # A tag whose closing bracket has not arrived yet: keep waiting.
        tag = _PARTIAL_TAG_RE.search(self._buf)
        if tag:
            out_parts.append(self._buf[: tag.start()])
            self._buf = self._buf[tag.start():]
            return "".join(out_parts)

        hold = _held_suffix_len(self._buf)
        if hold:
            out_parts.append(self._buf[:-hold])
            self._buf = self._buf[-hold:]
        else:
            out_parts.append(self._buf)
            self._buf = ""

        return "".join(out_parts)

    #: A held-back fragment this long that still prefixes a marker is almost
    #: certainly a marker, not speech — no real reply ends in "emot". Shorter
    #: fragments ("e", "em") are far more likely to be the end of a word, so
    #: they get released rather than silently swallowed.
    _FRAGMENT_IS_MARKER_AT = 4

    def flush(self) -> str:
        """End of turn: release anything held back, minus dangling markers."""
        # a tag that never closed is markup too ("<no speech" at the turn's end)
        remaining = _PARTIAL_TAG_RE.sub("", _PARTIAL_MARKER_RE.sub("", self._buf))
        if len(remaining) >= self._FRAGMENT_IS_MARKER_AT:
            for marker in MARKERS:
                if marker.startswith(remaining):
                    remaining = ""  # a marker that never finished arriving
                    break
        self._buf = ""
        return remaining

    def reset(self) -> None:
        self._buf = ""


#: What a reply that is ONLY an acknowledgement reads as, once spaces,
#: punctuation and case are gone. The prompt's "ตอบแค่ ค่ะ" for talk not meant
#: for her comes out in the talk's language, so the other languages' bare
#: acknowledgement is the same turn (7 Dec, every robot log 18 Nov-7 Dec: 9 of
#: 1,889 replies were a bare "Yes." / "Okay." / "Alright." / "Хорошо.", 8 of
#: them to staff talking among themselves -- "Alex, picture, please." -> "Yes.").
#: Not "sure" / "ได้ค่ะ": those agree to something asked of her.
BARE_ACKS = ("ค่ะ", "คะ", "ค่า",
             "yes", "yeah", "yep", "ok", "okay", "alright", "allright", "mhm", "mmhm", "mmhmm", "uhhuh", "uhuh",
             "хорошо", "да", "ладно", "好的", "好", "嗯", "はい")
_ACK_NOISE = re.compile(r"[\s.,!?…ๆ\-–—\"'()\[\]{}。！？、，；：]+")
#: A bare "ค่ะ" is about half a second of audio; past this much held audio
#: the reply is something else whatever its transcript says (24 kHz s16le).
ACK_MAX_HELD_BYTES = int(24000 * 2 * 1.2)


def _her_bytes(n: int) -> int:
    """A limit in bytes of her voice as Gemini spoke it (ACK_MAX_HELD_BYTES, NOISE_HOLD_BYTES), in the bytes these
    gates count: her voice as it plays, stretched by VOICE_PACE (app/voice_pace.py) -- a bare "ค่ะ" of 1.2 s is 1.5 s
    of bytes at 0.80 and is still a "ค่ะ". `n` itself at 1.0."""
    from app import voice_pace

    return voice_pace.paced_bytes(n)


#: The guest's own thanks or goodbye: a bare acknowledgement after it is her answer to him, not to talk among
#: staff -- it plays (replay of the 4-7 Dec log, 7 Dec: "No, thank you." -> "Alright." was dropped and she said
#: nothing to a guest leaving; none of the 9 bare "ค่ะ" dropped on the robot 4-7 Dec followed such words).
_CLOSING = re.compile(r"thank|bye|ขอบคุณ|ไม่เป็นไร|ลาก่อน|บาย|спасибо|до свидания|谢谢|再见|ありがとう|danke|merci|gracias",
                      re.IGNORECASE)


def _ack_norm(text: str) -> str:
    return _ACK_NOISE.sub("", text or "").casefold()


class BareAckGate:
    """Keep a reply that is only "ค่ะ" (or "Yes." / "Хорошо." -- BARE_ACKS) off the speaker and the screen.

    Owner, 15 Oct: talk not meant for Emma (staff among themselves) must get
    silence, not "ค่ะ" -- 24 of 142 robot turns 12-14 Oct were exactly that.
    The prompt cannot ask for silence (3.8 then speaks its stage direction:
    "Silently observe without responding."), but it reliably says a bare
    "ค่ะ", so the server drops that turn.

    A turn's first events are held until its transcript can no longer be a
    bare acknowledgement -- usually the first transcript piece ("ที่จอดรถ...",
    "Our parking..."), which in gemini-3.8 arrives with or before the first
    audio, so an answer is not delayed. A reply that opens "ค่ะ ..." waits for
    its next piece. At turn_complete a turn whose whole transcript is a bare
    acknowledgement is dropped; anything else held is released in order.
    Held audio past ACK_MAX_HELD_BYTES is released whatever the transcript.
    """

    def __init__(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self._guest = ""
        self.reset()

    def guest(self, text: str) -> None:
        """The guest's words since the last reply (the provider's input transcript): they decide `close`."""
        self._guest = (self._guest + " " + (text or ""))[-200:]

    def reset(self) -> None:
        self._held: list = []
        self._text = ""
        self._bytes = 0
        self._passing = False

    def _could_be_bare(self) -> bool:
        n = _ack_norm(self._text)
        return any(ack.startswith(n) for ack in BARE_ACKS)

    def push(self, event) -> list:
        """An output event (assistant_transcript or audio) -> what to send now."""
        if not self.enabled or self._passing:
            return [event]
        self._held.append(event)
        if event.kind == "assistant_transcript":
            self._text += event.text or ""
        elif event.kind == "audio":
            self._bytes += len(event.audio or b"")
        if self._could_be_bare() and self._bytes <= _her_bytes(ACK_MAX_HELD_BYTES):
            return []
        out, self._held, self._passing = self._held, [], True
        return out

    def close(self) -> tuple[list, bool]:
        """turn_complete: (events still owed, True if a bare acknowledgement
        was dropped). The next turn starts deciding again."""
        held, text = self._held, _ack_norm(self._text)
        guest, self._guest = self._guest, ""
        self.reset()
        if not self.enabled or not held:
            return [], False
        if text in BARE_ACKS and not _CLOSING.search(guest):
            return [], True
        return held, False


# ---- a reply to noise (owner 29 Oct) -------------------------------------------
#
# "บางทีหุ่นพูดเองเหมือนจะได้ยินเสียงใกล้แล้วมาตีความเอง อะไรที่ฟังไม่ชัดก็ไม่ต้องตอบ
# ให้คิดว่าเป็น noise แต่ถ้าเสียงดังอยู่ใกล้ แต่ฟังไม่ทันก็บอกหรือถามใหม่ ... ส่วนเสียงที่ไกล
# หรือฟังไม่ชัดก็ข้ามไป". Prompt rule 3 asks her to have ANY sound she could not
# make out said again, so a cough or a far word through the gate got a sentence.
# Robot logs 9-27 Oct: 610 segments let through, 184 answered; 18 answers to a
# segment the recogniser made 0-4 letters of. Those without a tool call and
# quieter than a voice at the robot (open rms < 0.06) were noise answered --
# "ดิฉันพร้อมให้ข้อมูล...", a Chinese refusal, "เช้า in English is morning"
# for "อ่ะ"; the loud ones (0.08: a show_unit, a story) and the ones that
# called a tool ("by?" -> hospitals) were questions whose caption came out
# short. So the server decides, by what it knows and the model does not:
# quiet + nothing heard + no tool = not played; loud and unclear still gets
# rule 3's "please say it again".

def _ceremony_answers_all() -> bool:
    """The ceremony's follow window with answer-all on (app/ceremony_follow.py `answers_all`): her reply to the
    host is never dropped for being quiet. Never raises; anything else = False (every other call unchanged)."""
    try:
        from app import ceremony_follow

        return bool(ceremony_follow.answers_all())
    except Exception:  # noqa: BLE001
        return False


def _ceremony_thai_ignored() -> bool:
    """CEREMONY_ENGLISH_ONLY inside the ceremony's answer-all window (owner 24 Nov ~15:06: "วันจริงเองห้ามพูดไทย ไม่ต้อง
    ฟังไทยด้วย"). Never raises; anything else = False."""
    try:
        from app.config import settings

        return bool(settings.ceremony_english_only) and _ceremony_answers_all()
    except Exception:  # noqa: BLE001
        return False


def _ceremony_answer_named() -> bool:
    """CEREMONY_ANSWER_NAMED (owner 24 Nov ~15:38) -- or card 2's "ตามบท" mode (owner 27 Nov, app/ceremony_prompter.py): a
    live reply of hers in the answer-all window goes out only when the decision said so (`may_answer`, which the mode
    keeps False). Never raises."""
    try:
        from app.config import settings

        if settings.ceremony_answer_named:
            return True
        from app import ceremony_prompter

        return ceremony_prompter.on()
    except Exception:  # noqa: BLE001
        return False


def _ceremony_name_first() -> bool:
    """CEREMONY_NAME_FIRST inside the ceremony's answer-all window. Never raises."""
    try:
        from app import ceremony_follow

        return ceremony_follow.name_first() and _ceremony_answers_all()
    except Exception:  # noqa: BLE001
        return False


def _ceremony_may_answer(text: str) -> bool:
    """His words may be answered live: they name her -- or, her name first, the decision said so. Never raises; a broken
    probe = the name rule."""
    try:
        from app import ceremony_follow

        return ceremony_follow.may_answer(text)
    except Exception:  # noqa: BLE001
        return bool(HER_NAME_ONLY.search(text or ""))


def _ceremony_english_any() -> bool:
    """CEREMONY_ENGLISH_ONLY anywhere in the opening ceremony (event_host.ceremony_now: the ceremony app's call), not only
    in card 2's answer-all window (`_ceremony_thai_ignored`): card 1's walk, card 3, her name's window. Never raises."""
    try:
        from app import event_host
        from app.config import settings

        return bool(settings.ceremony_english_only) and bool(event_host.ceremony_now())
    except Exception:  # noqa: BLE001
        return False


def _ceremony_recital_checks() -> tuple[bool, bool]:
    """(CEREMONY_DROP_RECITAL, CEREMONY_DROP_ACT_CLAIM) on the ceremony app's call (event_host.ceremony_now); (False,
    False) anywhere else -- the Event and sales apps' replies are never judged by them. Never raises."""
    try:
        from app import event_host
        from app.config import settings

        recite, act = bool(settings.ceremony_drop_recital), bool(settings.ceremony_drop_act_claim)
        if not (recite or act) or not event_host.ceremony_now():
            return False, False
        return recite, act
    except Exception:  # noqa: BLE001
        return False, False


def _thai_only(text: str) -> bool:
    """A caption in Thai script with no Latin letter in it (staff talking in the room, 24 Nov rehearsal)."""
    t = text or ""
    return (sum(1 for c in t if "฀" <= c <= "๿") >= 2
            and not any(("a" <= c <= "z") or ("A" <= c <= "Z") for c in t))


def _cjk_question(text: str | None) -> bool:
    from app import talk_lang

    return talk_lang.cjk_question(text or "")


def _letters(text: str) -> int:
    """Letters of a caption, Thai vowel and tone marks included (they are not
    `isalpha`: "ครับ" is 4, the way the logs were measured)."""
    return sum(1 for c in text or "" if c.isalpha() or "฀" <= c <= "๿")

#: A server's own text turn (a cue the model reads) may go on this long with no heard words of its own.
SERVER_TURN_S = 30.0
#: Letters of caption a guest's words make at the least ("ครับ" is 4).
NOISE_MAX_LETTERS = 4
#: The ceremony host's collar mic (GCK, rehearsal 24 Nov ~0.02-0.03): an EMPTY transcript at this level or more in
#: follow's answer-all window is a sentence the recogniser missed, not a room sound (NoiseReplyGate._verdict).
CEREMONY_HOST_MIN_RMS = 0.015
#: ...but her name is never noise, however short and quiet ("Emma" is 4), nor
#: a guest saying they missed what SHE said (replay 15 Oct: "What?" at 0.053;
#: 28 Oct: "ห้ะ" at 0.047).
_HER_NAME = re.compile(r"emma|เอ็มม่า|เอมม่า|เอ็มมา|อิมม่า|เอ็มอา"
                       r"|\b(what|pardon|sorry|huh|again)\b|อะไร|ห้ะ|หะ|什么|что", re.IGNORECASE)
#: Just her name (not "what?"): during an event's opening ceremony a reply has to
#: be asked for by it. The owner's own mouth: "เอ็มอา/อิหม่า" (26 Aug, wake word).
HER_NAME_ONLY = re.compile(r"emma|เอ็มม่า|เอมม่า|เอ็มมา|เอมมา|อิมม่า|อิหม่า|เอ็มอา", re.IGNORECASE)
#: ...and for this long after a reply her name earned, the same person goes on
#: without it. From her last output event, which is generated well ahead of her
#: voice (4-6x): a short answer leaves about this long after she stops talking.
NAMED_WINDOW_S = 30.0
#: The transcript of the guest's words lands before her first audio in 429 of
#: 437 replies (robot logs 9-27 Oct); for the rest she waits this long for it.
NOISE_HOLD_BYTES = int(24000 * 2 * 0.8)

# ---- a refusal to talk that was not hers (NOISE_REPLY_DROP_REFUSALS) ------------------------------------------------
#
# The prompt's rule for people talking among themselves is "ตอบแค่ ค่ะ" (SILENCE_BARE_ACK drops that "ค่ะ"), but on the
# robot the model as often answers them with the off-topic refusal -- "ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ ...", "I apologize,
# but I can only provide information about ...", "抱歉，我只负责 ..." -- said into the middle of somebody else's talk.
# Robot logs 9 Oct - 30 Nov (2,039 replies, the ceremony left out): ~87 such refusals; to words quiet at the robot
# (the loudest opening since her last reply under NOISE_REPLY_NEAR_RMS), with no question mark and not calling her
# ("Emma", "what?" -- `_HER_NAME`), 28, every one of them talk that was not hers (office talk among staff, a TV news
# reader, staff moving furniture at the event, a family planning a trip); the refusals that answered somebody asking
# HER (other projects, the date, a recipe) all had a question mark, her name, a tool call or a voice at the robot, and
# are untouched. So that refusal is not played, as the "ค่ะ" is not. Rows: noise_reply_dropped why=refusal.
# Held only while it can still be one: a quiet, unasked line's reply that OPENS with an apology, until the refusal shows
# (dropped), REFUSAL_DECIDE_LETTERS of it show none, or NOISE_HOLD_BYTES of her voice are held (played).
_APOLOGY = re.compile(r"[\s\"'«]*(ขออภัย|ขอโทษ|ต้องขออภัย|i['’]?\s*a?m sorry|sorry|i apologi[sz]e|apologies|my apologies"
                      r"|unfortunately|抱歉|对不起|不好意思|很抱歉|申し訳|すみません|ごめんなさい|סליחה|מצטערת|אני מתנצלת"
                      r"|מתנצלת|извините|простите|к сожалению|lo siento|disculp|perdón|entschuldigung|es tut mir leid"
                      r"|désolée?|mi dispiace)", re.I)
_SCOPE = re.compile(r"ดูแลเฉพาะ|ดูแลแค่|เฉพาะ(เรื่อง|ข้อมูล)?โครงการ"
                    r"|\bonly\s+(provide|give|offer|share|help|assist|answer|talk|discuss|handle|cover|here to)"
                    r"|\bcan only\b|\bI only\b"
                    r"|只负责|只能(提供|回答|介绍)|仅负责|のみを?担当|のみご案内|だけを担当"
                    r"|נוגע רק|מטפלת רק|עוסקת רק|רק (ב|על |ל)?(פרויקט|מתקני|מידע)"
                    r"|только (о|по|на|про)\s|занимаюсь только|solo (puedo|proporciono|informaci)"
                    r"|nur (über|zum|zu) |uniquement", re.I)
#: Her text this long with an apology but no refusal in it is something else ("ขออภัยค่ะ ท่านี้ยังไม่รองรับค่ะ ...").
REFUSAL_DECIDE_LETTERS = 40
#: ...and her voice this long while it still may be (an apology, no refusal yet, under REFUSAL_DECIDE_LETTERS). Robot
#: 22 Dec 13:17: "отправь" (0.056, a fragment nobody asked her) got "Извините, но я могу отвечать только на вопросы о
#: проекте Embassy World." -- played: NOISE_HOLD_BYTES (0.8 s) ran out at "Извините, но я могу", before "только на"
#: (the refusal) had come in; her Russian/English refusals say it ~1.5-2 s in. Only while it may still be a refusal:
#: an apology without one decides at REFUSAL_DECIDE_LETTERS as before, and what is held plays when it does.
REFUSAL_HOLD_BYTES = int(24000 * 2 * 2.5)


def _refusal_pending(said: str, project: bool = False) -> bool:
    """Her reply so far opens with an apology and neither shows the refusal nor is long enough to be something else.
    `project`: the loud rule's refusal (`_project_refusal` -- its sentence names the project too)."""
    if not (said or "").strip():
        return False
    return (_project_refusal(said, False) if project else _scope_refusal(said, False)) is None
#: A question to whoever was asked: a question mark (Thai captions seldom carry one: a Thai question with no mark and
#: no name stays "unasked" -- the replay above found none among the refusals that answered somebody asking her).
_QUESTION_MARK = re.compile(r"[?？]")


def _refusals_dropped() -> bool:
    from app.config import settings

    return bool(getattr(settings, "noise_reply_drop_refusals", False))


# ---- a refusal to a fragment, a "didn't catch that" to quiet words (7 Dec) -----------------------------------------
#
# Staff at the robot, 4 Dec 13:14 (the sales app at the lobby): "ปัญหาก็คือบางทีมันฟังมั่ว", after "องศา" got "ขออภัยค่ะ
# ดิฉันดูแลเฉพาะโครงการ ..." and their own "แล้วให้ลูกค้าพูดสมมติ" a refusal too. The quiet rule above never saw them: the
# words were LOUD (0.07-0.31 -- people standing at the robot, or the GCK collar's level). Replay of every robot reply on
# the PC (9 Oct - 7 Dec, 2,711 played): 138 loud refusals with no tool; the ~60 to unasked captions of at most
# FRAGMENT letters were a word or a half-sentence of other people's talk ("พรุ่งนี้", "ซื้อหวย", "เริ่มหนาวแล้ว",
# "ได้เวลาเหรอ", "โควิด") -- the few said TO her ("สวัสดีตอนเช้า", an Isan "เปิดไฟแหน่เบาะ") were refused wrongly anyway,
# and silence is no worse than that. Longer ones keep their refusal: a whole off-topic question to her lives there
# ("วันนี้สภาพอากาศเป็นยังไงบ้าง"). NOISE_REPLY_FRAGMENT_LETTERS (robot.env), 0 = off.
# Her "ขอโทษค่ะ เอ็มม่าได้ยินไม่ชัด ..." is the owner's rule for a voice NEAR that was missed (29 Oct: "ถ้าเสียงดังอยู่ใกล้
# แต่ฟังไม่ทันก็บอกหรือถามใหม่"); to QUIET words it is the other half of that rule -- "อะไรที่ฟังไม่ชัดก็ไม่ต้องตอบ ให้คิดว่า
# เป็น noise" -- and her own words say she did not make it out. The 4-letter caption bar caught "อือ"; "ผู้หญิง มั้ย"
# at 0.038 (5 Dec) and "อันนี้ไปไหน" at 0.056 got the line. NOISE_REPLY_DROP_NOT_CAUGHT (robot.env), off = as before.
_NOT_CAUGHT = re.compile(r"ได้ยินไม่ชัด|ฟังไม่ชัด|ฟังไม่ค่อย|ไม่ค่อยได้ยิน|ได้ยินไม่ค่อย|ฟังไม่ทัน|ฟังไม่ถนัด"
                         r"|didn['’]?t (quite )?(catch|hear)|couldn['’]?t (quite )?(catch|hear)|did not (quite )?catch"
                         r"|没听清|没听到|聞き取れ|не расслышала|не услышала|no (te )?(escuché|entendí)", re.I)


def _fragment_letters() -> int:
    from app.config import settings

    return int(getattr(settings, "noise_reply_fragment_letters", 0) or 0)


def _not_caught_dropped() -> bool:
    from app.config import settings

    return bool(getattr(settings, "noise_reply_drop_not_caught", False))


def _not_caught(said: str, final: bool) -> bool | None:
    """Her reply so far: True = it opens with an apology and says she did not catch it, False = it does not, None = too
    early to tell (`_scope_refusal`'s shape)."""
    t = said or ""
    if not t.strip():
        return False if final else None
    if not _APOLOGY.match(t):
        return False if (final or _letters(t) >= 3) else None
    if _NOT_CAUGHT.search(t):
        return True
    return False if (final or _letters(t) >= REFUSAL_DECIDE_LETTERS) else None


#: A guest saying they cannot hear HER is talking to her (review 7 Dec: "ไม่ค่อยได้ยินเลย" at 0.04 had her "ขออภัยค่ะ
#: ถ้าฟังไม่ค่อยชัด ดิฉันขอพูดอีกครั้ง" dropped as not_caught). `_HER_NAME` holds "what?"/"ห้ะ" for the short ones.
_CANT_HEAR_HER = re.compile(r"ไม่ได้ยิน|ไม่ค่อยได้ยิน|ฟังไม่ทัน|ฟังไม่ชัด|ฟังไม่ค่อย|พูดอีกที|พูดใหม่|ดังอีก|ดังหน่อย|ดังๆ|ช้าๆ|ช้าหน่อย"
                            r"|\b(can['’]?t hear|cannot hear|couldn['’]?t hear|didn['’]?t hear|did not hear|speak up|louder"
                            r"|say (that|it) again|repeat)\b|听不(清|到|见)|再说|聞こえ", re.I)


def _unasked(text: str) -> bool:
    """Nothing in what was heard asks her: no question mark, not her name or "what?" (`_HER_NAME`), no CJK question,
    not "I can't hear you" (`_CANT_HEAR_HER`)."""
    t = text or ""
    return not (_QUESTION_MARK.search(t) or _HER_NAME.search(t) or _cjk_question(t) or _CANT_HEAR_HER.search(t))


#: The project, named in the sentence that refuses (the loud rule only). Review 7 Dec: `_SCOPE`'s wide words ("can
#: only", "uniquement", "только по") after an apology are also how she says a true thing to a guest at the robot --
#: "Unfortunately, I can only share the promotions our sales team has approved.", "Désolée, le parking est uniquement
#: pour les résidents." Every refusal of hers in the replay names what she covers: the project.
_PROJECT = re.compile(r"โครงการ|embassy|project|项目|專案|プロジェクト|проект|proyecto|projet|projekt|progetto|פרויקט", re.I)
_SENTENCE_END = re.compile(r"[.!?。！？\n]")


def _project_refusal(said: str, final: bool) -> bool | None:
    """`_scope_refusal`, stricter: the refusing sentence must also name the project (`_PROJECT`)."""
    t = said or ""
    first = _scope_refusal(t, final)
    if first is not True:
        return first
    for sentence in _SENTENCE_END.split(t):
        if _SCOPE.search(sentence) and _PROJECT.search(sentence):
            return True
    return False if (final or _letters(t) >= REFUSAL_DECIDE_LETTERS) else None


def _scope_refusal(said: str, final: bool) -> bool | None:
    """Her reply so far (`said`): True = it is the off-topic refusal, False = it is not, None = too early to tell (it
    opens with an apology and the refusal may still come; `final` decides with what there is)."""
    t = said or ""
    if not t.strip():
        return False if final else None
    if not _APOLOGY.match(t):
        return False if (final or _letters(t) >= 3) else None
    if _SCOPE.search(t):
        return True
    return False if (final or _letters(t) >= REFUSAL_DECIDE_LETTERS) else None


#: A picture held for her reply (`NoiseReplyGate.hold_picture`) goes out with it this long after the hold at most.
#: Robot 29-30 Nov: a story that was voiced went up 0-2 s before her first audio (38 of 38); REPLY_STALL_S asks a
#: silent model again at 8 s, and the reply to that may still tell it. Older than this, it is no answer's picture.
PICTURE_HOLD_S = 12.0


def _note_unvoiced(picture, why: str) -> None:
    """Row `story_unvoiced` {topic, why}: a picture held for her reply that never went up -- the reply it was for was
    cut, dropped or overtaken by new words first (owner 30 Nov: "บางทีขึ้นแต่ภาพแต่ไม่มีเสียง"). A catalog id and a
    reason, no words. Never raises."""
    try:
        data = getattr(picture, "data", None)
        topic = data.get("topic") if isinstance(data, dict) else None
        from app import turnlog

        turnlog.record("story_unvoiced", topic=topic[:48] if isinstance(topic, str) else None, why=str(why)[:40])
        if isinstance(topic, str):
            from app import stories

            stories.unmark_told(topic)           # not told: a guest asking again is handed the story (SHOWN_WINDOW_S)
    except Exception:  # noqa: BLE001 -- a row, never the reply
        pass


class NoiseReplyGate:
    """Keep her answer to a quiet sound nobody could make out off the speaker
    and the screen (module comment above). Off when `near_rms` is 0.

    The guest's side since her last reply is one "heard" (a question in two
    segments is one question): the loudest segment's opening rms, the
    caption so far, and whether a tool was called for it. Her reply is
    decided at its first event -- usually with the caption already in --
    held at most NOISE_HOLD_BYTES of audio while the caption is still empty.
    A reply to a server text or a tap (`text_turn`) is never judged."""

    def __init__(self, near_rms: float, quiet=None, named_only=None, cue_only=None, follow_hold=None) -> None:
        self.near = float(near_rms or 0.0)
        #: () -> bool: a cue-only ceremony with no live window (app/event_host.py
        #: cue_only_closed): she speaks only the lines staff press, so every reply that
        #: is not a server turn is dropped, named or not. The mic is deaf then too --
        #: this is for the audio that still goes up while the robot moves (a spoken
        #: stop must reach the stop tools) and for a segment the window's end cut.
        self.cue_only = cue_only
        #: () -> bool: only a reply asked for by her name is played. An opening
        #: ceremony: the one voice she listens to is speaking to the ROOM, and a
        #: door that lets only that voice in still answers every sentence of its
        #: speech. A server text or a tap is never judged; tool calls still run.
        self.named_only = named_only
        #: () -> "wait" | "drop" | None (app/ceremony_follow.py `reply_hold`, owner 24 Nov: she answers the host
        #: without her name while follow mode's window is open): "wait" = the server has not yet decided whether
        #: the host's words are his scripted line -- her reply is held; "drop" = they were, the recording plays
        #: alone and this reply never does; None = hers to say, judged by the ordinary rules below.
        self.follow_hold = follow_hold
        self._named_at = float("-inf")
        #: () -> bool: everything she says now is kept off the speaker and the
        #: screen (WALK_QUIET -- a test walk, robot_face_link.walk_quiet), tool
        #: calls untouched. Asked at a reply's first event, like the rest.
        self.quiet = quiet
        self._heard: dict | None = None
        #: The words the reply going out now was judged on (`_heard` at its first event): a voice that opens while it
        #: streams starts the NEXT reply's words, and this one's turn_complete must not take them (robot 24 Nov 18:56).
        self._answers: dict | None = None
        self._server_at = float("-inf")
        #: ...of the last script line she READ herself (`text_turn(read=True)`: a cue read live, the follow nudge): what
        #: she says next may still be that line, in a second model turn -- the recital check (`_recital`) leaves it alone
        #: this long. Any other server text (announcements, taps, stall re-asks) does not open it.
        self._server_read_at = float("-inf")
        #: The cue a dropped reply recited or claimed (`_recital`), for its row.
        self._cue: str | None = None
        #: The picture of a story she is about to tell in the ceremony (app/ceremony_stories.py): it goes out right before
        #: the first of her reply that does -- never for a reply that is dropped.
        self._picture = None
        self._picture_at = 0.0
        self.reset()

    def hold_picture(self, event) -> None:
        """The picture of the reply she is about to give: it goes out right before that reply's first event that is
        played (`_with_picture`) -- and never with a reply that is dropped, cut (`reset`), overtaken by a voice
        before its first word (`segment`) or a server turn (`text_turn`), nor once PICTURE_HOLD_S old. A newer
        hold replaces it (two stories in one reply: the last one is told)."""
        if self._picture is not None and self._picture is not event:
            self.drop_picture("replaced")
        self._picture = event
        self._picture_at = time.monotonic()

    def drop_picture(self, why: str) -> None:
        """The held picture is nobody's any more: never sent (a `story_unvoiced` row says why)."""
        picture, self._picture = self._picture, None
        if picture is not None:
            _note_unvoiced(picture, why)

    def _with_picture(self, out: list) -> list:
        if self._picture is None or not out:
            return out
        picture, self._picture = self._picture, None
        if time.monotonic() - self._picture_at > PICTURE_HOLD_S:
            _note_unvoiced(picture, "stale")
            return out
        return [picture, *out]

    @property
    def enabled(self) -> bool:
        return self.near > 0.0

    def reset(self) -> None:
        """A turn's output state (a new turn, or one cut off) -- and the picture held for it: her reply cut before a
        word of it went out (an `interrupted`, a recorded line taking over, a stop) leaves it nobody's. turn_complete's
        `close` keeps it (3.8 ends the tool's own turn before the reply that tells it)."""
        self._reset_turn()
        self.drop_picture("cut")

    def _reset_turn(self) -> None:
        self._held: list = []
        self._bytes = 0
        self._state: str | None = None        # None: undecided, "pass", "drop"
        self._output = False
        self._why = "noise"
        self._cue = None
        self._recital_memo = None
        self._named_turn = False

    def held_unplayed(self) -> dict | None:
        """Her reply is being cut (`interrupted`) with nothing of it played: what it held -- {"audio_ms", "state"
        ("undecided" = still waiting for the ceremony's decision, or the drop's why)} -- or None (nothing held, or it
        was out already). Robot 28 Nov 22:32:02 / 22:33:48: a reply held for card 2's decision was cut upstream by
        the host's next voice segment, and `reset` threw it away with no row anywhere (a drop at turn_complete has one,
        `close`). Numbers only."""
        if not self._output or self._state == "pass":
            return None
        state = "undecided" if self._state is None else self._why
        return {"audio_ms": round(self._bytes / 48.0), "state": state}

    def segment(self, rms) -> None:
        """A voice segment opened (VAD start) at this rms. Over her reply as
        it streams, it starts a new "heard" (what she was saying is answered);
        before her reply, it joins the one waiting -- a tap's or a tool's
        reply stays theirs (replay 15 Oct: a tapped story's first words came
        just after a 0.023 sound, which used to own the story)."""
        rms = float(rms) if isinstance(rms, (int, float)) else None
        if self._heard is None or self._output or self._heard.get("recorded"):
            # (a recorded line's server turn is never answered by her -- the line IS the answer: the voice after it is
            # somebody's own words. Rehearsal 26 Nov 01:14:15: a bare "Emma" after the chained joke joined the joke's
            # server turn, her reply passed as an answer to the server -- every ceremony check skipped -- and she
            # offered "the security features" and asked him a question no line follows. 25 Nov 22:53 too: a "Khun
            # Miki" from the staff's Thai after the thank-you got the greeting recited, past `recited_line`.)
            self._heard = {"rms": rms, "text": "", "tool": False, "server": False}
        elif rms is not None:
            prior = self._heard["rms"]
            self._heard["rms"] = rms if prior is None else max(prior, rms)
        # New words of the guest: the old answer's picture is nobody's -- also when they join the words a tool's reply
        # is still owed to. A segment opening is an activity_start: Gemini drops the reply it was about to give and
        # answers what was said since. Robot 30 Nov (Event app), 5 of 22 stories: a voice opened 0-3 s after
        # present_story's picture, before her first word; in all 5 her next reply answered those words, and the page
        # had held the story, silent, for 3-10 s until her first sound took it down.
        self.drop_picture("voice")

    def heard(self, text: str) -> None:
        if self._heard is not None and text:
            self._heard["text"] += text

    def tool_call(self) -> None:
        """She called a tool: her reply answers its result, never noise."""
        if self._heard is None:
            self._heard = {"rms": None, "text": "", "tool": True, "server": False}
        else:
            self._heard["tool"] = True

    def text_turn(self, recorded: bool = False, read: bool = False) -> None:
        """The server or a tap spoke last: her next reply answers that. `recorded`: a recorded line of hers went out
        (the provider's play_recorded) -- a model turn that streams with nothing new heard is still the server's, but the
        next voice segment starts a heard of its own (`segment`)."""
        self._heard = {"rms": None, "text": "", "tool": False, "server": True, "recorded": bool(recorded)}
        self._server_at = time.monotonic()
        if read and not recorded:
            # `read`: a script line she says herself (a cue read live, the follow nudge) -- only then may her next model
            # turn still be that line; an announcement, a tap or a stall's re-ask leaves the recital check on
            self._server_read_at = self._server_at
        self.drop_picture("server")

    def _quiet_now(self) -> str | bool:
        try:
            return self.quiet()
        except Exception:  # noqa: BLE001 -- a probe that fails is "not quiet"
            return False

    def _named_only_now(self) -> bool:
        try:
            return bool(self.named_only())
        except Exception:  # noqa: BLE001 -- a probe that fails is the ordinary gate
            return False

    def _cue_only_now(self) -> bool:
        try:
            return bool(self.cue_only())
        except Exception:  # noqa: BLE001 -- a probe that fails is the ordinary gate
            return False

    def _said(self) -> str:
        """Her words of the reply held so far."""
        return "".join(getattr(e, "text", "") or "" for e in self._held
                       if getattr(e, "kind", None) == "assistant_transcript")

    def follow_waiting(self) -> bool:
        """A reply is held for follow's decision about the host's words (turn_complete waits for it, bounded)."""
        if self.follow_hold is None:
            return False
        h = self._heard
        if h is None or h["server"] or self._state is not None:
            return False
        try:
            return self.follow_hold() == "wait"
        except Exception:  # noqa: BLE001 -- a probe that fails is "no wait"
            return False

    def named_recently(self, now: float | None = None) -> bool:
        """Her name earned a reply a moment ago: this person is talking to her."""
        clock = time.monotonic() if now is None else now
        return clock - self._named_at <= NAMED_WINDOW_S

    def mark_named(self, at: float) -> None:
        """She just spoke a line of the exchange (a ceremony cue, app/event_cues.py):
        the window runs from `at` -- when that line's AUDIO ends, which may still be
        ahead. A cue goes out as a server turn, so nothing else opens it, and the
        host's next unnamed line ("ว้าว คุณฉลาดมาก...") was the speech of a stranger."""
        self._named_at = max(self._named_at, float(at))

    def _recital(self, h: dict | None, final: bool) -> str | None:
        """"recited_line" / "act_claim" = drop her reply, "hold" = her opening is not in yet, None = neither (or the
        checks are off, or this is no live reply of the ceremony app's call). A reply to a tool's result (an off-script
        story tells an approved story's words) and the turn after a line she READ are never judged here."""
        recite, act = _ceremony_recital_checks()
        if not (recite or act) or (h is not None and h["tool"]):
            return None
        if time.monotonic() - self._server_read_at <= SERVER_TURN_S:
            return None
        said = "".join(getattr(e, "text", "") or "" for e in self._held
                       if getattr(e, "kind", None) == "assistant_transcript")
        try:
            from app import ceremony_recital

            last = final or self._bytes >= ceremony_recital.HOLD_BYTES
            memo = self._recital_memo
            if memo is not None and memo[0] == (said, last, recite, act):
                verdict, cue = memo[1]       # (asked again on every audio chunk held: the words have not changed)
            else:
                verdict, cue = ceremony_recital.judge(said, final=last, recite=recite, act=act)
                self._recital_memo = ((said, last, recite, act), (verdict, cue))
        except Exception:  # noqa: BLE001 -- a check that fails is the ordinary rules
            return None
        if verdict == "hold":
            return "hold"
        if verdict in ("recited_line", "act_claim"):
            self._cue = cue
            return verdict
        return None

    def _verdict(self, final: bool) -> str | None:
        if self.quiet is not None:
            why = self._quiet_now()
            if why:
                self._why = why if isinstance(why, str) else "walking"
                return "drop"
        h = self._heard
        if self.cue_only is not None and (h is None or not h["server"]) and self._cue_only_now():
            # a cue-only ceremony: whatever she was asked, by whatever name -- only a
            # server turn (a cue staff pressed, a scene's line) is hers to say
            self._why = "cue_only"
            return "drop"
        if self.follow_hold is not None and h is not None and not h["server"]:
            try:
                held = self.follow_hold()
            except Exception:  # noqa: BLE001 -- a probe that fails is the ordinary rules
                held = None
            if held == "drop":
                self._why = "cue_matched"
                return "drop"
            if held == "wait" and not final:
                return None
        if (self.follow_hold is not None and h is not None and not h["server"] and _thai_only(h["text"])
                and _ceremony_english_any()):
            # Owner 25 Nov ~20:30 ("ไม่ฟังภาษาไทย", after "ไป ต่อ เกิน ไป แล้ว" heard during card 1's walk cut the card):
            # Thai words get no reply anywhere in the English-only ceremony -- before her name's own rule, whose spellings
            # include the Thai "เอ็มม่า" (HER_NAME_ONLY) and whose 30 s window let a Thai caption through
            self._why = "thai_ignored"
            return "drop"
        if (self.follow_hold is not None and (h is None or not h["server"]) and _ceremony_english_any()
                and any(getattr(e, "kind", None) == "assistant_transcript"
                        and (getattr(e, "text", "") or "").lstrip().startswith("«") for e in self._held)
                and time.monotonic() - self._server_at > SERVER_TURN_S):
            # A script line RECITED as a live reply (rehearsal 25 Nov 22:53:03: a bare "Khun Miki" inside the window her
            # thank-you line opened got «Hello, Khun Miki, and hello, everyone. I'm Emma…» -- the greeting card 2's opener
            # replaced, and its speech gesture then held card 3's walk, "arm_not_rest"). The ceremony's lines play as
            # recordings or server turns; a live reply that opens with the quote mark her context gives them is the model
            # reading one out -- never hers to say.
            self._why = "recited_line"
            return "drop"
        if self.follow_hold is not None and (h is None or not h["server"]):
            # Her opening IS a script line, or says one of its real acts happened (CEREMONY_DROP_RECITAL /
            # CEREMONY_DROP_ACT_CLAIM, log review 28 Nov: 16:03:57 the intro again, 16:17:37 "Turning off the lobby
            # lights now." with no light switched -- app/ceremony_recital.py). Never a server turn: a recorded line's
            # own words come through here too (gemini `_push_own`), and its close uses its heard up -- the 16:03:57
            # reply (its segment opened before the line) was a reply to nothing heard, h None, and passed.
            why = self._recital(h, final)
            if why == "hold":
                return None
            if why is not None:
                self._why = why
                return "drop"
        if (self.follow_hold is not None and (h is None or not h["server"])
                and (_ceremony_thai_ignored() or _ceremony_english_any())
                and any(getattr(e, "kind", None) == "assistant_transcript" and _thai_only(getattr(e, "text", "") or "")
                        for e in self._held) and time.monotonic() - self._server_at > SERVER_TURN_S):
            # The belt: whatever let it through, a reply of hers that comes out in Thai is not played in the English-only
            # ceremony (robot 24 Nov 18:56: "ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ ..." to somebody asking for a song).
            self._why = "thai_reply"
            return "drop"
        if self.named_only is not None and h is not None and not h["server"] and self._named_only_now():
            if HER_NAME_ONLY.search(h["text"]) or self.named_recently():
                self._named_turn = True
                return "pass"
            if final or self._bytes >= _her_bytes(NOISE_HOLD_BYTES):
                self._why = "not_named"
                return "drop"
            return None
        if (self.follow_hold is not None and h is None and _ceremony_name_first()
                and time.monotonic() - self._server_at > SERVER_TURN_S and not _ceremony_may_answer("")):
            # a reply to nothing anybody is known to have said: not his call
            self._why = "not_named"
            return "drop"
        if (self.follow_hold is not None and h is not None and not h["server"] and _thai_only(h["text"])
                and _ceremony_thai_ignored()):
            # The ceremony is English only, both ways (owner 24 Nov ~15:06): Thai words in the room -- the staff, a
            # guest -- are not hers to answer. A caption with any Latin letter is his and goes on as before.
            self._why = "thai_ignored"
            return "drop"
        if (self.follow_hold is not None and h is not None and not h["server"] and _ceremony_answers_all()
                and _ceremony_answer_named() and not _ceremony_may_answer(h["text"])):
            # (owner 24 Nov ~15:38: however long he talks, she answers off the script only when he calls her by name;
            # a matched question of the script was decided above -- its line plays, this reply is dropped anyway)
            if final or self._bytes >= _her_bytes(NOISE_HOLD_BYTES):
                self._why = "not_named"
                return "drop"
            return None
        if (self.follow_hold is not None and h is not None and not h["server"]
                and (h["rms"] is None or h["rms"] >= CEREMONY_HOST_MIN_RMS) and _ceremony_answers_all()):
            # The host's collar mic in the ceremony's live window (reviews 24 Nov, both confirmed by repro): his
            # level is ~0.02-0.03, under NOISE_REPLY_NEAR_RMS 0.06, so a sentence the recogniser MISSED (an empty
            # transcript) and a short real question ("Why?", "Yes?", or a long one whose caption had only reached
            # "So," when her audio began) had her answer dropped as "noise" -- silence on stage. At his level her
            # reply passes; a sound under CEREMONY_HOST_MIN_RMS still meets the ordinary noise rule below.
            return "pass"
        if (not self.enabled or h is None or h["server"] or h["tool"] or h["rms"] is None):
            return "pass"
        if h["rms"] >= self.near:
            # A voice at the robot: her answer stands -- except her off-topic refusal to a fragment nobody asked her
            # (NOISE_REPLY_FRAGMENT_LETTERS, comment at _NOT_CAUGHT)
            limit = _fragment_letters()
            if not (limit > 0 and _letters(h["text"]) <= limit and _unasked(h["text"])):
                return "pass"
            done = final or self._bytes >= _her_bytes(NOISE_HOLD_BYTES)
            if done and not final and _refusal_pending(self._said(), project=True):
                done = self._bytes >= _her_bytes(REFUSAL_HOLD_BYTES)       # (REFUSAL_HOLD_BYTES, 22 Dec)
            if not h["text"].strip():
                # no caption yet: what they said is not known to be a fragment (review 7 Dec -- the guest's caption lands
                # after her first audio in 8 of 437 replies; a whole question read as "" would lose its refusal) -- wait,
                # and a voice at the robot nobody could caption is the owner's "near and missed": hers to answer
                return "pass" if done else None
            refused = _project_refusal(self._said(), done)
            if refused is None:
                return None
            if refused:
                if not done:
                    return None        # a drop costs nothing to delay: the caption may still grow past the bar
                self._why = "fragment_refusal"
                return "drop"
            return "pass"
        if _letters(h["text"]) > NOISE_MAX_LETTERS or _HER_NAME.search(h["text"]) or _cjk_question(h["text"]):
            # words enough, or somebody calling her by name -- or a short Chinese / Japanese / Korean question ("多少钱？"
            # is 3 letters and a whole question; review 26 Nov, finding 7)
            refusals, not_caught = _refusals_dropped(), _not_caught_dropped()
            if not ((refusals or not_caught) and _unasked(h["text"])):
                return "pass"
            # ...but words nobody asked HER, quiet at the robot: her off-topic refusal to them is not played
            # (NOISE_REPLY_DROP_REFUSALS, comment at _APOLOGY), nor her "didn't catch that" (NOISE_REPLY_DROP_NOT_CAUGHT,
            # comment at _NOT_CAUGHT)
            said = self._said()
            done = final or self._bytes >= _her_bytes(NOISE_HOLD_BYTES)
            if done and not final and _refusal_pending(said):
                done = self._bytes >= _her_bytes(REFUSAL_HOLD_BYTES)       # (REFUSAL_HOLD_BYTES, 22 Dec)
            refused = _scope_refusal(said, done) if refusals else False
            missed = _not_caught(said, done) if not_caught else False
            if refused or missed:
                self._why = "refusal" if refused else "not_caught"
                return "drop"
            if refused is None or missed is None:
                return None
            return "pass"
        if final or self._bytes >= _her_bytes(NOISE_HOLD_BYTES):
            return "drop"
        return None

    def push(self, event) -> list:
        """An output event (assistant_transcript or audio) -> what to send now."""
        if not self._output:
            self._answers = self._heard
        self._output = True
        if self._state == "pass":
            if self._named_turn:
                self._named_at = time.monotonic()
            return self._with_picture([event])
        if self._state == "drop":
            return []
        self._held.append(event)
        if event.kind == "audio":
            self._bytes += len(event.audio or b"")
        verdict = self._verdict(False)
        if verdict is None:
            return []
        self._state = verdict
        if verdict == "pass" and self._named_turn:
            self._named_at = time.monotonic()
        out, self._held = self._held, []
        if verdict != "pass":
            self.drop_picture("dropped_" + str(self._why))
            return []
        return self._with_picture(out)

    def close(self) -> tuple[list, dict | None]:
        """turn_complete: (events still owed, the dropped reply's facts or
        None). A turn that said something uses up what was heard; an empty
        one (3.8 completes before its tool call) leaves it for the reply."""
        state = self._state or (self._verdict(True) if self._output else "pass")
        held, output, why, cue = self._held, self._output, self._why, self._cue
        heard = self._answers if output else self._heard
        self._reset_turn()                       # (not `reset`: a picture still held waits for the reply that tells it)
        # (only the words this reply answered are used up: somebody who spoke while it streamed is the next one's)
        if output and self._heard is self._answers:
            self._heard = None
        self._answers = None
        if state == "drop" and output:
            self.drop_picture("dropped_" + str(why))
            facts = {"rms": None if heard is None else heard["rms"],
                     "letters": 0 if heard is None else _letters(heard["text"]), "why": why}
            if cue is not None:
                facts["cue"] = cue                   # (the line she recited / whose act she claimed: an id, no words)
            return [], facts
        return self._with_picture(held), None
