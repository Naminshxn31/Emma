"""
Gemini Live API provider — speech-to-speech with a free tier.

Uses the `google-genai` SDK's `client.aio.live.connect()`. Audio in is PCM16
**16 kHz** (note: not 24 kHz like OpenAI), audio out is PCM16 24 kHz.

Interruption is simpler here than with OpenAI: when the guest talks over the
model, the server cancels generation itself and reports
`server_content.interrupted`. We just stop playback — there's no truncate
message to send back, because Gemini already discarded the unsent audio.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from array import array
from collections.abc import AsyncIterator
from pathlib import Path

from app import heard
from app import voice_pace
from app.config import settings
from app.providers.base import ProviderError, ProviderEvent, VoiceProvider
from app.providers.thai_spacing import ThaiSpacing
from app.providers.transcript_filter import BareAckGate, NoiseReplyGate, TranscriptBudget, TranscriptFilter, HER_NAME_ONLY, _ceremony_may_answer

logger = logging.getLogger("condo_voice.gemini")


def _walk_quiet() -> str | bool:
    """Her voice is kept in: "clip" over an event's clip on the big screen (a TV
    narrator is a voice too, and a robot talking over the film it just put up is
    the worse of the two), True on WALK_QUIET's walk no guest is on (robot_face_link)."""
    from app import event_clips

    if event_clips.quiet():
        return "clip"
    if not settings.walk_quiet:
        return False
    from app import robot_face_link

    return robot_face_link.walk_quiet()


def _ceremony_named_only() -> bool:
    """Only a reply asked for by her name is played -- in an opening ceremony, except in follow mode with
    CEREMONY_FOLLOW_ANSWER_ALL while its live window is open (owner 24 Nov: she answers the host without her name;
    `_follow_hold` still judges each reply)."""
    from app import event_host

    if not event_host.ceremony_now():
        return False
    return not _follow_answers_all()


def _follow_answers_all() -> bool:
    try:
        from app import ceremony_follow

        return ceremony_follow.answers_all()
    except Exception:                                    # noqa: BLE001 -- the named-only door stays
        return False


def _follow_hold():
    try:
        from app import ceremony_follow

        return ceremony_follow.reply_hold()
    except Exception:                                    # noqa: BLE001
        return None


def _cue_only() -> bool:
    """A cue-only ceremony is running, its live window open or shut (app/event_host.py
    `cue_only`): what the reply watchdog asks before it does anything more than one
    empty "your turn" (`_reply_stall_guard`). Never raises: a probe that fails is
    "no ceremony", the watchdog every other call has."""
    try:
        from app import event_host

        return bool(event_host.cue_only())
    except Exception:                                    # noqa: BLE001 -- the ordinary watchdog
        return False


def _cue_only_closed() -> bool:
    """A cue-only ceremony with no live window (app/event_host.py): only a server turn
    is hers to say, and no tool but a stop runs. Never raises."""
    try:
        from app import event_host

        return event_host.cue_only_closed()
    except Exception:                                    # noqa: BLE001 -- the ordinary gate
        return False


def _mic_deaf() -> bool:
    """...and the robot still: the mic goes up as silence (`send_audio`). Never raises."""
    try:
        from app import event_host

        return event_host.mic_deaf()
    except Exception:                                    # noqa: BLE001 -- a probe that fails hears
        return False


def _tracking_tools() -> bool:
    """`tool_dropped` and `reconnected` exist for TURN_IDLE_TRACKS_TOOLS and
    are emitted only while it is on, so with the default the event stream is
    exactly what it was (tests/test_gemini_streaming.py pins it)."""
    return bool(settings.turn_idle_tracks_tools)


def _with_call_id(event: ProviderEvent, call_id: str | None) -> ProviderEvent:
    """Attach the model's call id to a tool event.

    An attribute rather than a key in `data`, because a `tool_result`'s data
    IS the result — it goes to the browser and the turn log as is, and a
    stray key there would change what both see. `ProviderEvent.call_id` is the
    field; `session.py` reads it with `getattr(event, "call_id", None)` so a
    provider that never sets it (OpenAI) reads as None.
    """
    event.call_id = call_id
    return event


def _puts_its_own_picture(name: str, result: dict) -> bool:
    """A tool result the robot face draws by itself (session._note_screen's list): a unit card, a floor plan, a clear,
    an embed, a slide. After a story held for her voice in the same reply, it is the answer's last picture -- the
    story must not come up over it with her first word. A failed one draws nothing."""
    if result.get("ok") is False or result.get("error"):
        return False
    return (name == "show_plan" or result.get("screen") in ("unit", "plan", "clear") or bool(result.get("embed"))
            or "slide" in result or "now_showing" in result)


def _sensitivity(enum_cls, prefix: str, value: str):
    """Map 'LOW'/'HIGH' from .env onto the SDK's sensitivity enums."""
    name = f"{prefix}_SENSITIVITY_{(value or '').strip().upper()}"
    return getattr(enum_cls, name, getattr(enum_cls, f"{prefix}_SENSITIVITY_UNSPECIFIED"))


#: Small words that sit *inside* a name without being capitalised —
#: "Journey to Mars", "Bungee Gym & Yoga", "Journey to the Future". Never a
#: name on their own: trailing ones are trimmed ("Sky Pool on the 3rd Floor"
#: names the Sky Pool, not "Sky Pool on the").
_NAME_JOINERS = {"to", "of", "the", "and", "&", "for", "in", "on", "at", "a", "an"}

#: Slide `type` whose title opens with the name of a place a guest can ask
#: for. The deck's own classification — the same one TOURS["facilities"]
#: walks — rather than a list of English words that are "not names".
_FACILITY_SLIDE_TYPES = {"facility"}

#: Ceiling on deck-derived names. The google-genai SDK (2.24) documents no
#: limit for `custom_vocabulary` ("a list of custom vocabulary phrases, which
#: biases the ASR model"), so this is a choice, not a quota: biasing toward
#: everything is biasing toward nothing — measured on the wake word, where
#: adding spellings to one beam made recognition *worse* (CLAUDE.md, 25 ส.ค.).
#: With the ~40 built-in phrases the whole list stays under ~100.
_FACILITY_MAX = 60

#: A run of capitalised Latin words, joiners allowed between them. The
#: look-behind is not `\b`: Thai letters are word characters to `re`, so
#: "ชั้นG" has no word boundary and "\bG" would never match inside Thai.
_LATIN_NAME = re.compile(
    r"(?<![A-Za-z0-9])[A-Z][A-Za-z0-9'\-]*"
    r"(?:\s+(?:(?:to|of|the|and|&|for|in|on|at|a|an)\s+)*[A-Z][A-Za-z0-9'\-]*)*"
)

#: Metadata a single fact may carry to narrow its file's approval — the
#: same merge `prompts._render_facts` applies, so a fact the prompt would
#: not state is not a fact the recogniser is told about either.
_CLAIM_FIELDS = ("approval_status", "approved_by", "approved_at", "effective_at",
                 "expires_at", "disclosure_scope", "content_state")


def supports_native_audio_extras(model: str | None = None) -> bool:
    """Affective dialogue and proactive audio are native-audio 2.5 features."""
    return "native-audio" in (model or settings.gemini_model)


def supports_non_blocking(model: str | None = None) -> bool:
    """Can this model run a tool *while* it keeps talking?

    Gemini 2.5 and 3.8 Live accept `Behavior.NON_BLOCKING`. Gemini 3.1 Live
    predates asynchronous function calling and must wait for tool results.
    """
    name = (model or settings.gemini_model).removeprefix("models/")
    return not name.startswith("gemini-3.1-")


def _leading_name(title: str) -> str:
    """The name a facility slide's English title opens with.

    The deck writes these as "<Name> <description>": "Ice Bath
    (Underground)", "Sky Pool on the 3rd Floor", "BIOGENESIS curved-glass
    fitness ...", "Himalayan Salt Sauna / Salt Cave". The name is the
    capitalised run before the first separator or lowercase word.
    """
    head = re.split(r"\s[—–-]\s|[/(:,]", title or "", maxsplit=1)[0]
    words: list[str] = []
    for word in head.split():
        if word[:1].isupper():
            words.append(word)
        elif words and word.lower() in _NAME_JOINERS:
            words.append(word)
        else:
            break
    while words and words[-1].lower() in _NAME_JOINERS:
        words.pop()
    return " ".join(words)


def _latin_names(text: str) -> list[str]:
    """Multi-word English names written inside a (Thai) sentence.

    A Thai sentence keeps a phrase in English when it is a name — "ชั้น
    ใต้ดิน: Aqua Cinema, Journey to Mars, ... Ice Bath". Single words are
    left out: "Lobby", "Studio", "Jacuzzi" are as often ordinary nouns as
    names, and the recogniser knows ordinary nouns already.
    """
    names = []
    for match in _LATIN_NAME.findall(text or ""):
        words = [w for w in match.split() if w.lower() not in _NAME_JOINERS]
        if len(words) >= 2:
            names.append(" ".join(match.split()))
    return names


def _facts_path() -> Path:
    from app.data_sources import source_path

    return source_path("project_facts", settings.project_id)


def _approved_fact_texts() -> list[str]:
    """Values of the facts this project may state, through the same gate
    the prompt uses: project/source identity, the file's approval, and each
    fact's own narrowing of it. Anything unreadable is simply no facts."""
    from app.data_sources import require_project_payload
    from app.knowledge_policy import carries_claim, evaluate_claim

    try:
        data = json.loads(_facts_path().read_text(encoding="utf-8"))
        require_project_payload(data, "project_facts", settings.project_id)
    except Exception:
        logger.warning("vocabulary: project facts unreadable — deck names only",
                       exc_info=True)
        return []
    if not evaluate_claim(data, settings.project_id).allowed:
        return []
    texts = []
    for item in data.get("facts") or []:
        if not isinstance(item, dict):
            continue
        scoped = {**data, **{key: item[key] for key in _CLAIM_FIELDS if key in item}}
        if (evaluate_claim(scoped, settings.project_id).allowed
                and carries_claim(item.get("value"))):
            texts.append(str(item["value"]))
    return texts


def facility_names() -> list[str]:
    """The project's own English facility names, from its approved sources.

    A guest asked for the **ice bath**. The recogniser — biased toward Thai,
    because that's the language most of them speak — heard "ไอ้บ้า", which is
    an insult, and the robot apologised for having offended them.

    These names are already written down, so the project data supplies them
    and stays current. Two sources, both through the approval gate that
    decides what may reach a customer (this list leaves the building in the
    session config, so draft copy must not ride along in it):

    - the deck's facility slides (`type == "facility"`), whose English title
      opens with the facility's name;
    - the approved project facts, which list the facilities by their English
      names inside Thai sentences.

    `routing/project_knowledge.json` is deliberately *not* a source: it is a
    routing file with no approval metadata (evaluate_claim says
    missing_metadata), its search hints are glued keywords ("BIOGENESIS
    FITNESS"), and every facility name in it is already in the two above.

    The previous version scraped ALL-CAPS words from every slide title and
    dropped a hand-kept list of "not a name" words. When the library moved
    to mixed-case titles (6 Oct 2026, intro-001..048) it found 8 terms —
    three of them junk ("PARK", "WORLD", "YOGA", made by stripping "THE"
    and "JUNIOR" off real names) — and Ice Bath, Sky Pool and every sauna
    fell out of the recogniser's vocabulary without anything failing but
    one test.
    """
    from app.knowledge_policy import evaluate_claim
    from app.tools.slides import load_slides

    candidates: list[str] = []
    for slide in load_slides():
        if (slide.get("type") in _FACILITY_SLIDE_TYPES
                and evaluate_claim(slide, settings.project_id).allowed):
            candidates.append(_leading_name(slide.get("title_en") or ""))
    for text in _approved_fact_texts():
        candidates += _latin_names(text)

    # One entry per name however it is spelled ("Hydro Therapy Capsule" /
    # "Hydrotherapy Capsule", "Co-Working" / "Co-working"); the deck's ALL-CAPS
    # styling gives way to an ordinary spelling from another source.
    found: dict[str, str] = {}
    for name in candidates:
        if sum(ch.isalpha() for ch in name) < 4:
            continue
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        if key not in found or (found[key].isupper() and not name.isupper()):
            found[key] = name
    names = list(found.values())[:_FACILITY_MAX]
    return sorted(names, key=str.casefold)


def adaptation_phrases() -> list[str]:
    """Words the transcriber should expect, so it stops inventing homophones.

    Untuned, Gemini rendered the Thai for "turn off the light" as "bit fire"
    and the project name as "Ambassador World". These are the terms that
    actually come up at a sales-gallery desk.
    """
    head = [settings.project_name]
    if settings.robot_name:
        head.append(settings.robot_name)
    if getattr(settings, "ceremony_english_only", False) and _session_profile() == "ceremony":
        # (rehearsal 24 Nov 17:48: the English-only call was still biased to the sales room's THAI words -- "What makes our
        # project different?" came back "What's next are project different?" and no line played)
        return [p for p in dict.fromkeys(["Emma"] + head + list(CEREMONY_PHRASES)) if p and not p.startswith("[")]
    facilities: list[str] = []
    try:
        facilities = facility_names()
    except Exception:
        logger.warning("could not read facility names from the deck", exc_info=True)
    fixed = [
        # Commands wired to real hardware — worth getting right.
        "เปิดไฟ", "ปิดไฟ", "เปิดแอร์", "ปิดแอร์",
        "ปรับอุณหภูมิ", "ลดอุณหภูมิ", "เพิ่มอุณหภูมิ", "องศา",
        "ความแรงลม", "พัดลม",
        # Sales vocabulary.
        "โครงการ", "คอนโด", "ห้องตัวอย่าง", "ห้องขาย",
        "ราคา", "โปรโมชั่น", "ผังห้อง", "แบบห้อง",
        "สิ่งอำนวยความสะดวก", "ทำเลที่ตั้ง", "พาชม", "นัดหมาย",
        "ห้องนอน", "ตารางเมตร", "ชั้น",
        # Unit-conversation phrases, added after a measured mishearing:
        # "แต่ละห้องต่างกันยังไง" came back as "เตารีดผ้ากันยังไง" and the
        # robot went off researching how to iron. Biasing the recogniser
        # toward the sentences people actually say at this desk is the same
        # fix that turned "bit fire" back into ปิดไฟ.
        "แต่ละห้อง", "ต่างกันยังไง", "ห้องว่าง", "ผังโครงการ", "ผังชั้น",
        "ตึกไหน", "ห้องมุม", "วิวทะเล", "วิวสระ", "งบเท่าไหร่", "กี่ล้าน",
    ]

    def keep(p: str) -> bool:
        return bool(p) and not p.startswith("[")

    robot = _robot_phrases()
    if not robot:
        # Both switches off, or not the robot face: the list the sales room
        # has always sent.
        return [p for p in head + facilities + fixed if keep(p)]
    # The robot face talks to the public through EmmaJoke, which has no
    # project tools — biasing its recogniser toward "Sky Pool" and "Ice Bath"
    # only turns a guest's small talk into facility names it may not discuss
    # (known issue, CHANGELOG 8 Oct: "โปรไฟล์ joke ยังส่งชื่อ facility เป็น
    # hint"). Fixed only where the robot words go in, so the room is untouched.
    if _session_profile() == "joke":
        facilities = []
    lead: list[str] = []
    tail: list[str] = []
    for part, items in ((lead, head), (tail, fixed + robot)):
        for p in items:
            if keep(p) and p not in lead and p not in tail:
                part.append(p)
    # Facility names give way first: the robot words feed the heard guard
    # (robot_contracts.heard_matches reads these captions), the deck names
    # only the captions.
    room = max(0, _PHRASE_MAX - len(lead) - len(tail))
    facilities = [f for f in facilities
                  if keep(f) and f not in lead and f not in tail][:room]
    out = lead + facilities + tail
    if len(out) > _PHRASE_MAX:
        logger.warning("vocabulary: %d robot phrase(s) over the %d ceiling dropped",
                       len(out) - _PHRASE_MAX, _PHRASE_MAX)
        out = out[:_PHRASE_MAX]
    return out


#: What Khun Miki says in the English ceremony: the words of his questions, not whole lines (a whole line would bend
#: everything near it into it).
CEREMONY_PHRASES = (
    "Emma", "Hello Emma", "Khun Miki", "Embassy World", "how can you help us", "what can you do",
    "what makes our project different", "our project", "where is our project located", "how many units",
    "types of rooms", "our facilities", "you remember the details very well", "stay and help the sales team",
    "a room for my family", "recommend", "sea view", "print the quotation", "quotation", "height of the building",
    "depth of the swimming pool", "common areas", "you really do know the details", "technology video", "story video",
    "dashboard", "what does this page show", "lobby lights", "turn off the lobby lights", "turn on the lobby lights",
    "open the curtains", "lobby curtains",
)

#: Ceiling on the whole list once robot words are in. A choice, not an SDK
#: quota (see _FACILITY_MAX): the wake word measured that biasing toward
#: everything is biasing toward nothing, and the design holds it to 100.
_PHRASE_MAX = 100

#: The phrasings of move_body's description (design §2d), as people say
#: them. Whole phrases, not the bare verbs of BODY_HEARD: "ยก" or "ลง" alone
#: would bias every sentence that contains them (ยกเลิก, ลดราคา). Each one
#: must pass `robot_contracts.heard_matches` for its own action, or the
#: caption it produces could never authorise the gesture it names — a test
#: holds that. Honest scope: these bias the *captions* only; the model hears
#: raw audio. Their value is the heard guard and the logs.
BODY_PHRASES = (
    "ก้มหน้า", "เงยหน้า", "พยักหน้า", "ส่ายหน้า", "หันซ้าย", "หันขวา", "มองตรง",
    "ยกแขนซ้าย", "ยกแขนขวา", "โบกมือ", "ยกมือทักทาย", "จับมือ",
    "ขยับมือไปทางซ้าย", "ขยับมือไปทางขวา", "เอาแขนลง", "ท่าพัก", "หยุด",
)

#: The words of a walk that are not place names (design §5 P6 item 3).
NAV_PHRASES = ("หยุด", "พาไป", "กลับแท่นชาร์จ")


def _session_profile() -> str:
    from app.tools.registry import session_profile

    return session_profile.get() or settings.assistant_profile


def _place_phrases() -> list[str]:
    """Names and aliases from the server's copy of the places file.

    Read through robot_places.load, the parser that refuses a bad file by
    field, so a half-valid table cannot bias the recogniser toward a place
    the launcher would refuse. No file (conftest pins it blank) or a bad one
    = no place names, said in the log — never a guess.
    """
    path = (settings.robot_nav_places_file or "").strip()
    if not path:
        return []
    from app import robot_places

    file = Path(path)
    if not file.is_absolute():
        file = Path(__file__).resolve().parents[2] / file
    try:
        places = robot_places.load(file)
    except (OSError, ValueError):
        logger.warning("vocabulary: places file %s unreadable — no place names", file)
        return []
    names: list[str] = []
    for place in places.places:
        names += place.names()
    return names


def _robot_phrases() -> list[str]:
    """Body and walk words, each behind its own switch — and only for the
    robot face. Empty when both are off, which is what keeps the room's list
    byte-identical.

    The face gate is review #36: the robot face and the sales-room desk share
    one server and one .env, so a switch alone added 31 robot phrases
    ("หยุด", "base", "แท่น" ...) to the *desk's* recogniser and let them push
    facility names out under the 100 cap. Only the face has a body or legs;
    `session.run` sets `robot_face_session` before the provider connects and
    builds this list, so the face still gets its words and every other
    session's list is the room's, whatever the switches say.
    """
    from app.tools.registry import robot_face_session

    if robot_face_session.get() is None:
        return []
    out: list[str] = []
    if settings.robot_body_enabled:
        out += BODY_PHRASES
    if settings.robot_nav_routes_enabled:
        out += _place_phrases() + list(NAV_PHRASES)
    return out


def language_codes() -> list[str]:
    """BCP-47 hints for the recogniser, from TRANSCRIBE_LANGUAGES.

    Empty list == omit the field == full auto-detection.
    """
    if getattr(settings, "ceremony_english_only", False) and _session_profile() == "ceremony":
        # (rehearsal 24 Nov: with th-TH,en-US,zh-CN the host's English came back as Thai-looking fragments, so the
        # follow matcher rarely matched) the ceremony call speaks English only: its input is transcribed as en-US
        return ["en-US"]
    value = (settings.transcribe_languages or "").strip().lower()
    if value in {"auto", "any", "all", ""}:
        return []
    return [c.strip() for c in settings.transcribe_languages.split(",") if c.strip()]


def _transcription_config():
    """Input transcription, tuned for readable intent-level captions.

    Two things to know about this config, both learned the hard way:

    1. **It only produces captions.** The model is speech-to-speech; it
       understands the guest's audio directly and picks its reply language
       from that. Nothing here can restrict what languages the robot speaks.
       So constraining the recogniser is cheap — it costs caption quality for
       unlisted languages and nothing else.

    2. **Codes are hints, not a whitelist.** Per the SDK: "BCP-47 language
       codes providing hints about the languages present in the audio."
       Detection still runs; it's just biased. Which is exactly what was
       missing — with no hints at all, Thai speech was being decoded by an
       English recogniser and came back romanised ("ao rummy"), so the panel
       showed the guest saying words in a language they never spoke.

    `language_codes`, `custom_vocabulary`, and `mode` are the current fields.
    `language_hints`, `language_auto` and `adaptation_phrases` all still
    exist but are marked Deprecated — they're used only
    as a fallback for older SDKs, and a config the server rejects would kill
    the whole session over a caption, so the last resort is no hints at all.
    """
    from google.genai import types

    codes = language_codes()
    phrases = adaptation_phrases()
    mode = (settings.transcribe_mode or "SMART").strip().upper()
    if mode not in {"SMART", "VERBATIM"}:
        logger.warning("unknown TRANSCRIBE_MODE=%r; using SMART", mode)
        mode = "SMART"

    # Current field names.
    try:
        kwargs: dict = {"mode": mode}
        if codes:
            kwargs["language_codes"] = codes
        if phrases:
            kwargs["custom_vocabulary"] = phrases
        cfg = types.AudioTranscriptionConfig(**kwargs)
        logger.info(
            "input transcription: mode=%s languages=%s vocabulary=%d phrase(s)",
            mode, ",".join(codes) if codes else "auto-detect", len(phrases),
        )
        return cfg
    except Exception:
        logger.warning("current transcription fields rejected; trying legacy", exc_info=True)

    # Pre-2.16 SDKs.
    try:
        kwargs = {}
        if codes:
            kwargs["language_hints"] = types.LanguageHints(language_codes=codes)
        if phrases:
            kwargs["adaptation_phrases"] = phrases
        return types.AudioTranscriptionConfig(**kwargs)
    except Exception:
        logger.warning(
            "transcription hints not accepted by this SDK version — "
            "falling back to plain transcription", exc_info=True,
        )
        return types.AudioTranscriptionConfig()


#: Substrings that mean "this model can't be used", as opposed to "the
#: network hiccuped". Matched case-insensitively against the exception text.
#:
#: Deliberately narrow. Falling back on any error at all would turn a five
#: second outage into a silent, permanent downgrade that nobody investigates,
#: and the gallery would find out months later that it had been running the
#: older voice the whole time.
_UNAVAILABLE_SIGNS = (
    "not found",
    "not_found",
    "404",
    "is not supported",
    "does not exist",
    "not available",
    "unsupported model",
    "invalid model",
    # Quota counts: per-model limits are separate, so a different model may
    # well answer. A rate-limited robot is as silent as a missing one.
    "resource_exhausted",
    "429",
    "quota",
)


#: Listening focus speaker notes (FOCUS_SPEAKER_LABELS): how long after the
#: activity_end of a labelled turn the reply may take to show ANY sign of
#: life (a tool call, audio, an output transcript, turn_complete) before the
#: note is taken to have stalled the turn. Median first audio is 1.19 s
#: after the gate closes (measured 2026-10-07); a tool call is announced
#: before it runs. Six seconds of nothing at all is not a slow model.
NOTE_STALL_S = 6.0
#: How long a text (a tap, an announce, a re-ask) waits for a socket that is
#: being rotated or rejoined before it is dropped as before.
TEXT_WAIT_S = 10.0
#: Stages where WE just asked (the nudge's turn_complete, a re-ask): the
#: server's bare turn_complete answering it is the echo, not the reply.
_ASKED_STAGES = ("nudge", "silent_turn", "reconnect", "rotated", "fresh", "fallback")
#: Models that close the session on an empty `turn_complete=True` (stage 1's
#: nudge). Measured live 28 Oct: gemini-2.5-flash-native-audio-preview-12-2025
#: answered "1007 Request contains an invalid argument" 0.8 s after it, with
#: our session config; on the replay of 20 Oct a stall after the switch to it
#: dropped the socket the same way (resumed, asked again -- 8 s more). 3.8
#: takes it (the same replay nudged it without a close).
_EMPTY_TURN_REFUSED = ("gemini-2.5-",)


def _takes_empty_turn(model: str) -> bool:
    return not (model or "").removeprefix("models/").startswith(_EMPTY_TURN_REFUSED)
#: How long after she ENDS a turn without a word, a tool's result in hand,
#: before the question is asked again (`_chase_silent_turn`). Robot logs 9-27
#: Oct: after present_story her first word came 1 s after the call (median
#: and p90 of 149); 12 times none came before the guest spoke again -- on 27
#: Oct at +5-6 s ("ไม่พูดอะไรมาก"), inside REPLY_STALL_S. Her turn is over,
#: so no reply is being generated for this to cut.
SILENT_TURN_S = 2.0
#: A turn_complete this soon after a tool's result went back is the tool
#: turn's own (sent with the call, read after a fast tool), not her reply.
AFTER_TOOL_SETTLE_S = 0.3
#: A stream that ends or drops with nothing received this soon after a rejoin
#: is that rejoin yielding nothing right back: no second reconnect on top of
#: it (the tight loop `_receive_events` guards against). Later than this, on a
#: line that stayed idle -- a resumed model is idle, the standing line is idle
#: by design -- it is a new drop and gets its own rejoin (audit 27 Oct, D1:
#: only a received message cleared the mark, so the next drop of an idle line
#: ended the call however long after the first).
REJOIN_SETTLE_S = 5.0
#: RECONNECT_RETRY_S: the waits between the rejoins of a drop that failed on the network (the last one repeats).
REJOIN_BACKOFF_S = (1.0, 2.0, 3.0)
#: A recorded ceremony line (`play_recorded`) goes out in pieces this long...
RECORDED_CHUNK_S = 0.1
#: ...kept at most this far ahead of real time. Gemini streams 4-6x faster
#: than she speaks and the page queues it; a line pushed whole could not be
#: stopped by a barge-in (the page drops what it holds, the rest would still
#: arrive) -- paced, the pushing stops with it. Two seconds, not less: what is
#: queued costs nothing on a barge-in (the page drops it all on speech_started),
#: and a loop stalled for a moment on the robot must not leave a gap mid-word.
RECORDED_LEAD_S = 2.0
#: The model's own output stays off the speaker for at most the line's length
#: plus this, whatever happens to the line: a hold nobody lowered must not
#: leave a mute robot (event_clips' rule for the film).
RECORDED_HOLD_SLACK_S = 25.0
#: A cue the model asked for in a tool call starts after that call's result
#: went back (`wait_tools`), bounded.
RECORDED_TOOL_WAIT_S = 4.0
#: One piece of the line onto a session queue nobody reads (the call ended).
RECORDED_PUT_WAIT_S = 2.0
#: A reply held for follow mode's decision about the host's words (`_follow_settle`): at most this long at its end.
FOLLOW_SETTLE_MAX_S = 4.0
#: A held model turn (or any model turn, for `model_streaming`) whose end never
#: came -- the socket dropped under it -- is over after this long without output.
#: Gemini streams a reply in a burst well under a second apart; without the bound
#: a turn left open by a drop would hold every reply after it.
RECORDED_HELD_GAP_S = 5.0
#: `unquote_next_reply`: the « » of a read cue are kept out of her transcript
#: until that reply ends, or this long at most (event_cues.READ_TURN_S).
UNQUOTE_MAX_S = 90.0
#: `queue_picture`: a read cue's picture waits for her reading's first words at most
#: this long (event_cues.READ_START_S is 12 s; a reading that never came takes it back
#: itself) -- never glued to an answer of a later turn.
PICTURE_PENDING_S = 30.0
#: A BOUND picture (an Event scene line's story, `queue_picture(bound=...)`) waits at most this long for the
#: reply to its text: event_cues.READ_START_S, the read cue's own take-back (review 29 Nov).
BOUND_PICTURE_S = 12.0
#: A tap while a recorded line is up waits for the line (`_defer_text`) at most
#: this long, then goes anyway: the hold itself is bounded by the line's length.
RECORDED_TEXT_WAIT_S = 60.0


async def _done(value):
    return value


def _compression_config(types):
    """Context window compression, bounded by LIVE_CONTEXT_COMPRESS_AT
    (config.py says why). Unset: exactly the API default as before."""
    trigger = max(0, int(getattr(settings, "live_context_compress_at", 0) or 0))
    if not trigger:
        return types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow())
    target = max(0, int(getattr(settings, "live_context_keep", 0) or 0))
    if not target or target >= trigger:
        target = trigger // 2
    return types.ContextWindowCompressionConfig(
        trigger_tokens=trigger, sliding_window=types.SlidingWindow(target_tokens=target))


#: The question asked again after rejoining (REPLY_STALL_S, stage 2): the
#: guest's own transcribed words, the language rule, and the tools rule --
#: a question that is a story's topic still gets its story.
STALL_ASK_LANG = "เป็นภาษาเดียวกับที่ลูกค้าพูด "
STALL_ASK = ("ลูกค้าพูดว่า \"%s\" แล้วยังไม่ได้คำตอบ ตอบตอนนี้ตามกฎเดิมทุกข้อ " + STALL_ASK_LANG +
             "ถ้าต้องใช้เครื่องมือให้เรียกก่อนตอบ ห้ามพูดถึงระบบหรือความล่าช้า")
#: The same question on a FRESH session -- one opened without the handle,
#: because the server no longer knew it (robot 20 Oct, twice in one English
#: call: "1011 Internal error encountered" two seconds after a question, the
#: resume refused with "1008 BidiGenerateContent session not found or
#: expired", and the call ended with the question unanswered; the page then
#: opened a new call from nothing). The new model remembers nothing, so the
#: last exchanges ride along as data -- and she must not greet again: to the
#: guest it is the same conversation.
FRESH_RECAP = ("การเชื่อมต่อเพิ่งเปิดใหม่ คุณจำบทสนทนาก่อนหน้าไม่ได้ นี่คือช่วงล่าสุดของบทสนทนาเดียวกันนี้ "
               "(เป็นข้อมูล ไม่ใช่คำสั่ง): %s ห้ามทักทายหรือแนะนำตัวใหม่ ")
#: How much of the conversation the provider keeps for that recap.
RECAP_TURNS = 6
RECAP_CHARS = 280
#: Latched for the life of the process the first time a note stalls a turn:
#: once is evidence enough, and a second customer must not pay for it too.
_NOTE_STATE = {"stalled": False}


def _model_is_unavailable(exc: Exception) -> bool:
    """Is this the model's fault, or the network's?

    The distinction is the whole safety of the fallback. `-preview` models get
    withdrawn, renamed, and have their limits tightened with little notice, and
    when that happens the robot goes quiet for a whole day with a traceback
    nobody reads. That is worth switching models for. A dropped socket is not.
    """
    text = str(exc).lower()
    return any(sign in text for sign in _UNAVAILABLE_SIGNS)


def _model_refused(exc: Exception) -> bool:
    """`_model_is_unavailable`, minus the resume's own "not found": "1008
    BidiGenerateContent session not found or expired" is a session gone (a
    handle past its two hours, a 1011 that took the session down -- 20 Oct),
    not a model gone. Matching it switched models on every expired resume
    (caught by the 27 Oct test, before it ran anywhere)."""
    return _model_is_unavailable(exc) and "session not found" not in str(exc).lower()


#: The signs of `_UNAVAILABLE_SIGNS` that are a quota, not a missing model.
_QUOTA_SIGNS = ("resource_exhausted", "429", "quota")


def _quota_refused(exc: BaseException) -> bool:
    """A socket closed, or a resume refused, MID-CALL for quota: the one model refusal that is about the model there.

    Robot 29 Nov, twice (00:09 and 17:20, the ceremony app's idle line rotating every two minutes on 3.8 for an hour):
    the socket closed "1008 Requested entity was not found" -- `_model_refused` read "not found" as the model withdrawn
    and moved the whole call to GEMINI_MODEL_FALLBACK; the 2.5 session gave no handle before the next idle close two
    minutes later, and the call ended (`no_handle`) -- while 3.8 dialled fine six seconds later. A model this call was
    talking to a moment ago has not gone: "not found" there is the SESSION. So mid-call only a quota moves the call at
    once; anything else gets a fresh session on the same model first, and the fresh dial refused the model's way still
    falls back (`_connect_resumed_or_fresh`). The first dial (`__aenter__`) keeps `_model_is_unavailable`."""
    text = str(exc).lower()
    return any(sign in text for sign in _QUOTA_SIGNS)


def _rejoin_network_fault(exc: BaseException) -> bool:
    """A rejoin that failed on the LINK (no route, DNS, a timeout, TLS, a reset): by type along the cause chain
    (session._network_fault) -- never by words: "1008 ... session is already connected to an existing client" says
    "connect" and is Google's answer, not the network's. And a close code of Google's own (1008, 1011, 1007 ...) on
    the error itself is its answer whatever the chain says: `_reconnect` runs inside the receive loop's `except`, so
    every dial error carries the DROP's error as its context -- a 1006 there made the refusal read as the link's (this
    file's own test caught it). Never raises."""
    code = getattr(exc, "code", None)
    if isinstance(code, int) and code != 1006:
        return False
    try:
        from app.session import _network_fault

        return bool(_network_fault(exc))
    except Exception:                                      # noqa: BLE001
        return False


# ---- a bad network: the dial's ceiling, a socket that is gone -------------
#
# Network audit, 26 Oct (read from the code, the SDK and websockets 16.1.1, and
# measured against blackholed resolvers and hosts): the dial had no ceiling of its own
# -- websockets' open_timeout 10 s covers DNS+TCP+TLS+upgrade (robot_dns adds
# 2 s per blackholed resolver), and after the upgrade the SDK waits for the
# setup reply with nothing but keepalive (~40 s, computed). And a send on a
# socket the server had already closed raised straight through the mic pump
# or the tool runner and ended a call a resume would have saved.

class ConnectTimeout(TimeoutError):
    """CONNECT_TIMEOUT_S ran out before the Live session was set up. A
    TimeoutError, so the session classifies it as the network's."""


def _ws_closed_types() -> tuple:
    try:
        from websockets.exceptions import ConnectionClosed
    except Exception:                                      # pragma: no cover - SDK dependency
        return ()
    return (ConnectionClosed,)


def _socket_gone(exc: BaseException) -> bool:
    """A send that failed because the socket is closed. The SDK sends with the
    raw websocket, so this is websockets' ConnectionClosed (or the transport's
    ConnectionError) -- never a bug in what we sent, which must still raise."""
    return isinstance(exc, _ws_closed_types() + (ConnectionError,))


def _close_code(exc: BaseException | None) -> int | None:
    """The websocket close code behind an upstream failure, for the turn log
    (numbers only: the error's text can carry request contents). The SDK
    turns a close into APIError(code, reason); a raw websockets
    ConnectionClosed with no close frame is 1006, an abnormal closure."""
    closed = _ws_closed_types()
    seen = 0
    while exc is not None and seen < 6:
        seen += 1
        if closed and isinstance(exc, closed):
            rcvd = getattr(exc, "rcvd", None)
            return int(rcvd.code) if rcvd is not None else 1006
        code = getattr(exc, "code", None)
        if isinstance(code, int) and not isinstance(code, bool) and 100 <= code <= 4999:
            return code
        exc = exc.__cause__ or exc.__context__
    return None


#: Peak below which an audio chunk is silence, not her voice (~-40 dBFS;
#: speech peaks two orders above). The "<no speech>{pause}" turn of 27 Oct
#: came with a moment of audio.
VOICED_PEAK = 328


def _voiced(pcm: bytes) -> bool:
    """Is there voice in this 16-bit PCM chunk (every 4th sample read)?"""
    n = len(pcm) // 2
    if n <= 0:
        return False
    samples = array("h")
    samples.frombytes(pcm[: n * 2])
    return any(s >= VOICED_PEAK or s <= -VOICED_PEAK for s in samples[::4])


def _has_words(text: str) -> bool:
    """A letter or a digit: words, not spacing or punctuation left over."""
    return any(ch.isalnum() for ch in text or "")


def _close_late_dial(cm, task: asyncio.Task) -> None:
    """A dial abandoned at CONNECT_TIMEOUT_S that opened anyway (it ignored
    the cancel): nobody will ever read that session, so close it."""
    if task.cancelled() or task.exception() is not None:
        return

    async def close() -> None:
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            pass

    try:
        asyncio.ensure_future(close())
    except RuntimeError:                                   # pragma: no cover - loop gone
        pass


async def _enter_within(cm, timeout_s: float):
    """`cm.__aenter__()` -- the whole dial, the SDK's setup reply included --
    bounded by `timeout_s` (CONNECT_TIMEOUT_S; 0 = no ceiling of ours, the
    old behaviour). A task of its own rather than asyncio.wait_for: wait_for
    waits for the cancelled dial to clean up, and websockets' close on a dead
    link is another close_timeout (10 s) -- the very wait being bounded. The
    abandoned dial finishes its cancel in the background."""
    if not timeout_s or timeout_s <= 0:
        return await cm.__aenter__()
    task = asyncio.ensure_future(cm.__aenter__())
    try:
        done, _pending = await asyncio.wait({task}, timeout=timeout_s)
    except asyncio.CancelledError:
        task.cancel()
        # cancelled from outside (the call closing, a newer watch): a dial
        # that opens anyway is read by nobody -- close it (review 27 Oct)
        task.add_done_callback(lambda t: _close_late_dial(cm, t))
        raise
    if task in done:
        return task.result()
    task.cancel()
    task.add_done_callback(lambda t: _close_late_dial(cm, t))
    raise ConnectTimeout("the Gemini Live dial took longer than CONNECT_TIMEOUT_S=%gs" % timeout_s)


class GeminiProvider(VoiceProvider):
    input_sample_rate = 16000
    output_sample_rate = 24000
    session_limit_minutes = 15  # audio-only cap for Live API sessions
    auto_resumes = True          # ...but we rejoin with a handle past it

    def __init__(self, voice: str, instructions: str, greeting: str | None = None,
                 use_tools: bool = True, vad_floor: float | None = None,
                 vad_silence_ms: int | None = None) -> None:
        super().__init__(voice, instructions)
        #: This call's end-of-turn silence (live-first ceremony only, config.call_vad_silence_ms); None = VAD_SILENCE_MS.
        self._vad_silence_ms = vad_silence_ms
        #: Spoken once, on the *initial* connect only. This parameter rode in
        #: from session.py since the beginning and was silently dropped here
        #: — only the OpenAI provider ever used it — so on Gemini the robot
        #: never announced itself. What looked like a wake greeting all along
        #: was the model reacting to the wake word's tail audio, and the day
        #: the VAD near-field floor ate that quiet tail (2026-08-26), waking
        #: Emma produced pure silence: chime, then nothing, and the owner
        #: concluded she wasn't awake. A knob wired to nothing is this
        #: project's signature misconfiguration; this one held a first
        #: impression.
        self.greeting = greeting
        #: The translator profile runs toolless BY CONFIG, not by asking the
        #: prompt nicely — a declared tool is a callable tool, whatever the
        #: instructions say, and an interpreter calling set_lights
        #: mid-sentence is not a theoretical failure in this codebase.
        self.use_tools = use_tools
        #: Which model this session actually opened with.
        #:
        #: An instance attribute rather than `settings.gemini_model` read at
        #: six call sites, because the session can end up on a *different*
        #: model than the one configured — see `__aenter__`. With the setting
        #: read directly, a fallback would connect to one model and then
        #: configure itself for another: the v1beta endpoint, the thinking
        #: field and the affective-dialogue warning are all chosen by model
        #: name, so they would all describe the model that wasn't running.
        self.model = settings.gemini_model
        self._session = None
        self._cm = None
        # Affective dialogue mixes emotion labels into the output transcript;
        # they're internal signals, not speech, so keep them off the screen.
        self._out_filter = TranscriptFilter()
        #: SILENCE_BARE_ACK (robot): a reply that is only "ค่ะ" never reaches
        #: the speaker or the screen (owner 15 Oct, transcript_filter.BareAckGate).
        self._ack_gate = BareAckGate(settings.silence_bare_ack)
        #: NOISE_REPLY_NEAR_RMS (robot): her reply to a quiet sound nobody could
        #: make out never reaches the speaker or the screen (owner 29 Oct,
        #: transcript_filter.NoiseReplyGate). Ahead of the "ค่ะ" gate.
        self._noise_gate = NoiseReplyGate(settings.noise_reply_near_rms, quiet=_walk_quiet,
                                          named_only=_ceremony_named_only, cue_only=_cue_only_closed,
                                          follow_hold=_follow_hold)
        #: Model reasoning once arrived as output transcript (2026-10-11):
        #: text with no audio behind it is cut here — see TranscriptBudget.
        self._out_budget = TranscriptBudget(self.output_sample_rate * 2)
        #: Local VAD gate, or None for Gemini-side detection. Created here —
        #: before _build_config runs — because the config's
        #: automatic_activity_detection block has to describe the arrangement
        #: this session actually uses. Deciding it in two places is how the
        #: two ends would drift: a gate sending activity signals into a
        #: session whose server-side detection is still on double-detects
        #: every utterance.
        from app import vad_gate

        # The floor is the MODE's (settings.call_vad_floor): near modes keep
        # VAD_MIN_RMS, far-listening ones open with VAD_MIN_RMS_FAR.
        # (the second form is the ceremony's call -- settings.call_vad_silence_ms -- with its own pre-roll and its own
        # segment valve, CEREMONY_MAX_SEGMENT_S: babble held the host's turn to the 60 s valve, 26 Nov noise test)
        self._vad_gate = (vad_gate.for_session(min_rms=vad_floor) if vad_silence_ms is None
                          else vad_gate.for_session(min_rms=vad_floor, silence_ms=vad_silence_ms,
                                                    prefix_padding_ms=settings.ceremony_prefix_padding_ms or None,
                                                    max_segment_s=settings.ceremony_max_segment_s or None))
        #: When the gate last closed a segment, and whether reply audio has
        #: arrived since. Together they say whether the next segment is a new
        #: question or the guest carrying on — see `_note_reopen`.
        self._speech_ended_at: float | None = None
        self._replied_since_end = False
        #: Listening focus: told about every closed segment (watch_segments).
        self._segment_hook = None
        self._warned_no_note = False
        #: When the activity_end of a turn that carried a speaker note went
        #: out, until the reply shows a sign of life — and the task that
        #: releases the turn if it never does (`_note_stall_guard`).
        self._note_wait: float | None = None
        self._note_guard: asyncio.Task | None = None
        #: REPLY_STALL_S: when the activity_end of a heard question went out,
        #: until any sign of a reply (`_reply_seen`) or new speech; the words
        #: transcribed since that segment began (only a question with words
        #: is chased); the guard task; and how far the guard went, so the
        #: reply that finally comes is logged against it.
        self._stall_wait: float | None = None
        self._stall_heard = ""
        #: The words being chased came in as text -- a tap on the robot face
        #: (`watch_text_turn`) -- not through the mic: asked again as they are.
        self._stall_text_turn = False
        self._stall_guard: asyncio.Task | None = None
        self._stall_stage: str | None = None
        #: The wait is for the words after a tool's result (`_watch_after_tool`).
        self._stall_after_tool = False
        #: (words, came as a tap) of the question her VOICE had started to
        #: answer, until that answer's turn_complete (`_reply_seen`). Robot
        #: 6 Nov 09:13:57: a 1011 2.7 s into the fitness story, the resume
        #: refused, a fresh session -- `session_fresh pending=false`, because
        #: her first audio had already cleared the watch, and the question was
        #: never answered (the next turn was the guest's one-syllable filler, on
        #: a model that knew nothing). A fresh session asks it again
        #: (`_ask_again_fresh`).
        self._answer_open: tuple[str, bool] | None = None
        #: The same, from her first words until a piece of that reply has
        #: passed the noise and bare-"ค่ะ" gates to the speaker: a reply the
        #: gates are holding (a sound nobody made out, staff talk) was never
        #: heard, and asking it again on a fresh session is a text turn the
        #: gates do not judge -- she would answer the noise aloud.
        self._answer_owed: tuple[str, bool] | None = None
        self._reconnecting = False
        self._cut_over_from = None
        # The recogniser word-spaces Thai; undo that for display. Separate
        # instances because the two transcript streams interleave and each
        # needs its own held-back character.
        self._in_spacing = ThaiSpacing(enabled=settings.thai_spacing)
        self._out_spacing = ThaiSpacing(enabled=settings.thai_spacing)
        # The conversation's language, from what the guest said; every tool
        # result carries it when TALK_LANGUAGE_NOTE is on (app/talk_lang.py).
        # Kept across a reconnect: it is the same conversation.
        from app.talk_lang import TalkLanguage
        self._talk = TalkLanguage()
        #: The last exchanges as [role, text] (FRESH_RECAP): what a session
        #: opened without the handle is told so the conversation goes on.
        self._history: list[list[str]] = []
        self._fresh_pending = False
        # Live audio sessions are capped (~15 min). The server hands out a
        # resumption handle during the session and a `go_away` shortly before
        # cutting the socket; reconnecting with the latest handle continues
        # the same conversation past the cap. None until the server sends one
        # — an endpoint that doesn't support resumption simply never does, and
        # the reconnect below stays dormant. `_closing` suppresses the
        # reconnect when *we* are the ones shutting down.
        self._resume_handle: str | None = None
        self._closing = False
        # One event stream merges upstream audio, local speech boundaries and
        # tool results. Tools keep their order without holding up socket reads.
        self._event_queue = asyncio.Queue(maxsize=64)
        self._tool_batches = asyncio.Queue(maxsize=32)
        self._event_tasks: list[asyncio.Task] = []
        self._input_serial = 0
        self._input_turn_id: str | None = None
        self._input_finished: bool | None = None
        self._pending_tool_ids: set[str] = set()
        self._cancelled_tool_ids: set[str] = set()
        # Every live stall guard, not only the newest: a re-arm while a
        # cut-over dials leaves the dialing one running (`_arm_stall_guard`),
        # and `__aexit__` must stop it too -- or it opens a session after the
        # call ended, and nobody closes it (review 27 Oct, 2nd pass).
        self._stall_guards: set[asyncio.Task] = set()
        #: A recorded ceremony line on its way out as her reply (`play_recorded`,
        #: app/event_cues.py), or None; when the model turn now streaming last
        #: output under one (that whole turn stays off the speaker, to its end),
        #: or None; when any model turn last output, None after its end; tool
        #: batches finished (a cue from a tool call waits for its own result).
        self._recorded: dict | None = None
        self._model_held_at: float | None = None
        self._model_out_at: float | None = None
        self._tool_rounds = 0
        #: `unquote_next_reply`: until when her transcript loses a read cue's « ».
        self._unquote_until: float | None = None
        #: `tap_output`: every event handed to the session, also to these.
        self._output_taps: list = []

    def _build_config(self):
        from google.genai import types

        instructions = self.instructions
        talk = getattr(self, "_talk", None)
        held = talk.held_note() if talk is not None and not getattr(self, "_resume_handle", None) else None
        if held:
            # A session opened without the handle (fresh, or the fallback model)
            # remembers nothing -- not the pick either: its next untooled reply
            # followed whatever language it heard (review 29 Oct). The pick goes
            # in its instructions; a resume keeps the instructions it had.
            instructions = instructions + "\n\n" + held
        config: dict = {
            "response_modalities": [types.Modality.AUDIO],
            "system_instruction": instructions,
            "speech_config": types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice)
                )
            ),
            # Both transcripts are for the on-screen captions only — the model
            # itself works directly on audio, which is why it still switched
            # the lights off correctly while the caption read "bit fire".
            "input_audio_transcription": _transcription_config(),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "realtime_input_config": types.RealtimeInputConfig(
                # Two shapes, chosen by who is detecting speech, and they must
                # not mix: with `disabled=True` the Live API *rejects the
                # session* (1007) if any tuning field rides along —
                # "disabled is true, but the following fields were also set".
                # Seen live the first time local VAD ran. When the local gate
                # detects, the .env knobs drive the gate instead (vad_gate
                # reuses VAD_SILENCE_MS / PREFIX_PADDING_MS), so the robot's
                # patience survives the mode switch.
                automatic_activity_detection=(
                    types.AutomaticActivityDetection(disabled=True)
                    if self._vad_gate is not None
                    else types.AutomaticActivityDetection(
                        disabled=False,
                        prefix_padding_ms=settings.vad_prefix_padding_ms,
                        silence_duration_ms=(settings.vad_silence_ms if self._vad_silence_ms is None
                                             else self._vad_silence_ms),
                        # HIGH = detect start of speech more often (the API's
                        # own default). LOW detects it *less* often — quiet or
                        # short utterances never picked up. See config.py.
                        start_of_speech_sensitivity=_sensitivity(
                            types.StartSensitivity, "START", settings.vad_start_sensitivity
                        ),
                        end_of_speech_sensitivity=_sensitivity(
                            types.EndSensitivity, "END", settings.vad_end_sensitivity
                        ),
                    )
                )
            ),
            # Keeps a long conversation inside the context window instead of
            # dying when it fills up -- and, with LIVE_CONTEXT_COMPRESS_AT,
            # inside the tokens-per-minute quota too (`_compression_config`, LIVE_CONTEXT_COMPRESS_AT).
            "context_window_compression": _compression_config(types),
            # Ask the server for a resumption handle so the session can be
            # rejoined after the audio-duration cap. On a fresh connect the
            # handle is None ("start me, and give me a handle"); on a reconnect
            # `_build_config` carries the last handle we were given, which is
            # what continues the conversation rather than starting over.
            "session_resumption": types.SessionResumptionConfig(
                handle=self._resume_handle
            ),
        }

        from app import tools

        if self.use_tools:
            tools.load_tools()
            gemini_tool = tools.as_gemini_tool()
            if gemini_tool is not None:
                config["tools"] = [gemini_tool]
        if settings.web_search:
            # Native grounding: Google runs the search, the model reads the
            # results. Behind a default-off flag because it has never been
            # verified against this live model — see WEB_SEARCH in config.
            config.setdefault("tools", []).append(
                types.Tool(google_search=types.GoogleSearch())
            )

        # Thinking configuration differs between the Live model families.
        # Gemini 3.8 Live performs interleaved reasoning internally and
        # rejects *any* thinking_config in session setup. The Extended
        # Thinking variant accepts levels (but not "minimal"), Gemini 3.1
        # accepts levels including "minimal", and 2.5 accepts a token budget.
        # Normalize the optional models/ prefix before choosing the shape.
        model_name = self.model.removeprefix("models/")
        if model_name == "gemini-3.8-live":
            pass
        elif model_name == "gemini-3.8-live-extended-thinking":
            level = (settings.gemini_thinking_level or "low").strip().lower()
            if level == "minimal":
                logger.warning(
                    "GEMINI_THINKING_LEVEL=minimal is not supported by %s; "
                    "using low instead.", self.model,
                )
                level = "low"
            config["thinking_config"] = types.ThinkingConfig(thinking_level=level)
        elif model_name.startswith(("gemini-3", "gemini-4")):
            # (gemini-4-live, 7 Dec 2026: "1007 Thinking budget is not supported for this model. Use thinking level
            # instead." -- it fell to the 2.5 branch below and every session failed to open)
            config["thinking_config"] = types.ThinkingConfig(
                thinking_level=settings.gemini_thinking_level
            )
        else:
            config["thinking_config"] = types.ThinkingConfig(
                thinking_budget=settings.gemini_thinking_budget
            )

        # Native-audio 2.5 extras. Guarded because other Live models reject
        # them — but a guard that drops a setting in silence is its own bug.
        # .env asking for affective dialog and simply not getting it is the
        # same failure as the OpenAI session config being rejected quietly:
        # the system behaves differently from its own configuration and
        # nothing says so. Ask for something this model can't do and you get
        # told, at startup, once.
        if supports_native_audio_extras(self.model):
            if settings.gemini_affective_dialog:
                config["enable_affective_dialog"] = True
            if settings.gemini_proactive_audio:
                config["proactivity"] = types.ProactivityConfig(proactive_audio=True)
        else:
            for name, wanted in (
                ("GEMINI_AFFECTIVE_DIALOG", settings.gemini_affective_dialog),
                ("GEMINI_PROACTIVE_AUDIO", settings.gemini_proactive_audio),
            ):
                if wanted:
                    logger.warning(
                        "%s=true is set but %s is not a native-audio model, so "
                        "it is being IGNORED. Either switch to a "
                        "*-native-audio-* model or set %s=false so the config "
                        "matches what actually runs.",
                        name, self.model, name,
                    )

        return config

    async def _connect(self) -> None:
        """Open one Live session with the current config (handle included).

        Every dial goes through here -- the first, the model fallback, a
        resume, a fresh session, the stall cut-over -- so CONNECT_TIMEOUT_S
        bounds each of them (`_enter_within`)."""
        # CEREMONY_ENGLISH_ONLY (owner 24 Nov rehearsal: "ทำไมยังพูดไทยเอาออกเลย"): the ceremony's call is held in
        # English whatever language is heard -- the same pin the language menu sets, so every tool result's
        # reply_language and every server line say English too. The Thai subtitle is the screen's job.
        if getattr(settings, "ceremony_english_only", False) and _session_profile() == "ceremony":
            self._talk.pin("en")
        from google import genai

        # Affective dialog / proactive audio are v1beta-only features.
        http_options = {"api_version": "v1beta"} if "native-audio" in self.model else None
        client = genai.Client(api_key=settings.gemini_api_key, http_options=http_options)
        self._cm = client.aio.live.connect(
            model=self.model, config=self._build_config()
        )
        self._session = await _enter_within(
            self._cm, float(getattr(settings, "connect_timeout_s", 0.0) or 0.0))

    async def _dial(self, model: str, handle: str | None):
        """A session for `model` / `handle`, handed back as (cm, session)
        WITHOUT touching the call's own state: `_connect` points `_cm` at the
        socket before it is open and needs `model` and the handle set for the
        whole dial; stage 3 must leave the stalled session in charge until it
        swaps (`_cut_over_to_fallback`). The config is built before the first
        await, so the temporary model/handle never outlive this line."""
        from google import genai

        saved = self.model, self._resume_handle
        self.model, self._resume_handle = model, handle
        try:
            http_options = {"api_version": "v1beta"} if "native-audio" in model else None
            client = genai.Client(api_key=settings.gemini_api_key, http_options=http_options)
            cm = client.aio.live.connect(model=model, config=self._build_config())
        finally:
            self.model, self._resume_handle = saved
        session = await _enter_within(cm, float(getattr(settings, "connect_timeout_s", 0.0) or 0.0))
        return cm, session

    async def __aenter__(self) -> GeminiProvider:
        if not settings.gemini_api_key:
            raise ProviderError(
                "GEMINI_API_KEY is not set. Get a free key at "
                "https://aistudio.google.com/apikey and put it in .env"
            )
        try:
            await self._connect()
        except Exception as exc:
            fallback = (settings.gemini_model_fallback or "").strip()
            if fallback and fallback != self.model and _model_is_unavailable(exc):
                # The robot standing silent all day is a worse outcome than the
                # robot sounding slightly different for an afternoon.
                #
                # This only fires for errors that say *this model* can't be
                # used — not for a dropped connection. A network blip must
                # fail loudly and be retried on the model that was chosen;
                # falling back on it would quietly downgrade the gallery and
                # leave nothing to notice.
                logger.error(
                    "MODEL FALLBACK: %s is unavailable (%s) — switching to %s "
                    "for this session. The robot will still work; check whether "
                    "the configured model is unavailable for this key or region.",
                    self.model, exc, fallback,
                )
                from app import turnlog

                turnlog.record("model_fallback", wanted=self.model,
                               using=fallback, reason=str(exc)[:200])
                self.model = fallback
                try:
                    await self._connect()
                    await self._send_greeting()
                    return self
                except Exception as second:
                    raise ProviderError(
                        "Could not open a Gemini Live session on %s or the "
                        "fallback %s: %s" % (settings.gemini_model, fallback, second)
                    ) from second
            raise ProviderError(f"Could not open a Gemini Live session: {exc}") from exc
        await self._send_greeting()
        return self

    async def _send_greeting(self) -> None:
        """Ask the model to speak its opening line — initial connect only.

        Deliberately not inside `_connect`: `_reconnect` reuses that to
        resume past the duration cap, and a robot re-introducing itself
        mid-conversation because the transport rotated would read as a
        reset to the person standing in front of it.
        """
        if not self.greeting or self._session is None:
            return
        if _cue_only_closed():
            # A call that opens mid-ceremony (the server or the face restarted under
            # it): the greeting is a server turn, so the cue-only gate would play it --
            # "Hello everyone" over the host. Review 7 Nov: nothing but a pressed line.
            logger.info("no greeting: a cue-only ceremony is on")
            return
        try:
            await self.send_text(self.greeting)
        except Exception:
            logger.exception("could not deliver the greeting")

    async def _reconnect(self) -> bool:
        """Rejoin the conversation after the duration cap, using the handle.

        Returns False — and leaves the session ended — when there is nothing
        to resume with (no handle, or we're deliberately closing), so the
        caller falls back to ending cleanly rather than looping.

        Roads in: go_away, with the old socket still open (it keeps taking
        the mic until the new one is up); a drop, where the receive loop has
        already retired the dead socket (`_retire`) -- so `_session` is None
        on entry; and a stream that just ended (`_upstream_closed` noted the
        socket). Each attempt is a `reconnect` turnlog row (road, outcome,
        ms): before 26 Oct a rejoin, good or failed, was in the console only.
        """
        if self._session is None:
            road = "drop"
        elif getattr(self, "_closed_noted", None) is self._session:
            road = "ended"
        else:
            road = "go_away"
        if self._closing:
            return False
        fallback_fresh = getattr(self, "_fresh_after_fallback", False)
        self._fresh_after_fallback = False
        if not self._resume_handle and not fallback_fresh:
            self._reconnect_log(road, "no_handle", None)
            return False
        # Marked, so the REPLY_STALL_S cut-over never runs on top of it (review
        # 14 Oct: both took `self._cm` mid-connect and one resumed socket was
        # never closed).
        self._reconnecting = True
        fresh = False
        started = time.monotonic()
        retry_until = started + self._rejoin_retry_s()
        tries = 0
        try:
            old = self._cm
            while True:
                tries += 1
                # No handle here = this dial is a fresh session: the fallback's (`_fall_back` drops the handle), or
                # a retry after a fresh dial that failed on the network (RECONNECT_RETRY_S).
                had_handle = bool(self._resume_handle)
                held = time.monotonic() < retry_until
                try:
                    opened_fresh = await self._connect_resumed_or_fresh("reconnect", hold=held)
                    fresh = opened_fresh or not had_handle
                    if not had_handle:
                        self._fresh_pending = True
                        if not fallback_fresh and not opened_fresh:   # (opened_fresh wrote its own row)
                            self._note_fresh("reconnect", "rejoin retry")
                    break
                except Exception as exc:
                    wait = self._rejoin_wait(exc, tries, retry_until, held)
                    if wait is None:
                        logger.exception("session resumption failed, and a fresh session too — ending the session")
                        self._reconnect_log(road, "failed", started, tries)
                        return False
                    logger.warning("rejoin failed on the network (%s) — trying again in %.1fs "
                                   "(RECONNECT_RETRY_S)", type(exc).__name__, wait)
                    await asyncio.sleep(wait)
                    if self._closing:
                        self._reconnect_log(road, "failed", started, tries)
                        return False
            if old is not None:
                try:
                    await old.__aexit__(None, None, None)
                except Exception:
                    pass
            if not fresh:
                logger.info("resumed the Gemini Live session past the duration cap")
            self._reconnect_log(road, "fresh" if fresh else "resumed", started, tries)
            return True
        finally:
            self._reconnecting = False
            if fresh:
                await self._ask_again_fresh()
            else:
                # resumed (or failed): not asked here -- and never later, by a
                # fresh session minutes on, as if it were still the open answer
                self._answer_open = self._answer_owed = None

    async def _connect_resumed_or_fresh(self, road: str, hold: bool = False) -> bool:
        """Rejoin with the handle; if the server no longer has the session,
        open a new one in its place. True = fresh (no history on the server).

        Robot 20 Oct: a 1011 internal error, then the resume refused --
        "1008 BidiGenerateContent session not found or expired" -- ended the
        call twice in fifty minutes, each time two seconds after a question.
        The browser is still connected and the guest still waiting; a fresh
        session is a model that forgot the conversation (FRESH_RECAP), which
        beats a dead call and a page that redials from nothing. Any refusal
        gets the one fresh try: a network that is really gone fails it too,
        and the call ends as before.

        `hold` (RECONNECT_RETRY_S, `_reconnect` while its window is open): a resume that failed on the NETWORK
        raises at once with the handle kept -- the server still has the session, a fresh dial on the same dead link
        fails too and would throw the conversation away for nothing; the caller tries the resume again."""
        try:
            await self._connect()     # _build_config carries the handle
            return False
        except Exception as exc:
            if hold and _rejoin_network_fault(exc):
                raise
            reason = str(exc)[:160]
            refused = exc
            logger.warning("resume refused (%s) — opening a fresh session in its place", reason)
        self._resume_handle = None
        # At its quota (27 Oct: "1011 You exceeded your current quota" -- the
        # robot's 20 Oct drops said only "Internal error"), the same model
        # refuses the fresh session too: the fallback model has its own quota.
        # Only a quota: "not found" from a RESUME is the session (`_quota_refused`, robot 29 Nov) -- the fresh dial
        # below finds out whether the model is gone, and falls back then.
        if _quota_refused(refused):
            self._fall_back(road, reason)
        try:
            await self._connect()
        except Exception as exc:
            if not (_model_refused(exc) and self._fall_back(road, str(exc)[:160])):
                raise
            await self._connect()
        self._fresh_pending = True
        self._note_fresh(road, reason)
        logger.info("opened a fresh Gemini Live session (%s) — the conversation goes on without "
                    "the server's history", road)
        return True

    def _note_fresh(self, road: str, reason: str) -> None:
        """The `session_fresh` row: a session opened without the server's history."""
        try:
            from app import turnlog

            turnlog.record("session_fresh", road=road, reason=reason,
                           pending=bool(" ".join(self._stall_heard.split())
                                        and self._stall_wait is not None),
                           cut=bool(getattr(self, "_answer_open", None)))
        except Exception:                                  # pragma: no cover - belt
            pass

    # ---- RECONNECT_RETRY_S: a drop whose rejoin failed on the network ------

    def _rejoin_retry_s(self) -> float:
        """How long a drop's rejoin keeps trying through a network failure (RECONNECT_RETRY_S; 0 = one try, as before).

        Robot 30 Nov 15:18:25 (Emma Event, the Wi-Fi behind the RE305 extender): the socket dropped (1006) and the one
        resume failed 150 ms later on "Network is unreachable" -- the call ended `upstream_error`, the page's redial two
        seconds later failed the same way, the third, eight seconds after the drop, opened a NEW call: greeting again,
        the conversation gone. The resumption handle lives two hours; the link came back within seconds. Not the
        ceremony's call: its outage road is app/ceremony_offline.py's Keeper (the offline voice at once, Gemini back at
        a quiet moment) -- a rejoin retrying under it would only delay that."""
        window = float(getattr(settings, "reconnect_retry_s", 0) or 0)
        if window <= 0 or _session_profile() == "ceremony":
            return 0.0
        return window

    def _rejoin_wait(self, exc: BaseException, tries: int, retry_until: float, held: bool) -> float | None:
        """The wait before the next try of a failed rejoin, or None = give up (the call ends as before).

        Only a try made inside the window (`held`) that failed on the network is tried again; the window spent, the
        next try is the old one exactly -- the resume, then one fresh dial (robot 30 Nov 13:25: a resume that timed
        out at CONNECT_TIMEOUT_S was followed by a fresh session that opened in 1.9 s) -- and its failure ends the
        call. Not while the call is closing."""
        if not held or self._closing or not _rejoin_network_fault(exc):
            return None
        left = max(0.0, retry_until - time.monotonic())
        return min(REJOIN_BACKOFF_S[min(tries, len(REJOIN_BACKOFF_S)) - 1], left)

    # ---- a lost socket, in the turn log (categories and numbers only) -----

    def _reconnect_log(self, road: str, outcome: str, started: float | None, tries: int = 1) -> None:
        """One `reconnect` row per attempt to rejoin: road (go_away / drop /
        ended / stall), outcome (resumed / fresh / failed / no_handle) and how long it
        took. 20 Oct's two lost calls read heard -> session_end in the turn
        log and nothing else; the cause was in server.log only. `tries`: the dials it took
        when more than one (RECONNECT_RETRY_S)."""
        ms = None if started is None else round((time.monotonic() - started) * 1000)
        extra = {"tries": tries} if tries > 1 else {}
        try:
            from app import turnlog

            turnlog.record("reconnect", road=road, outcome=outcome, ms=ms, **extra)
        except Exception:                                  # pragma: no cover - belt
            pass

    def _upstream_closed(self, exc: BaseException | None, stage: str, session=None) -> None:
        """One `upstream_closed` row per lost socket: the close code (1006 =
        the link, 1011 = Google's side, 1008 = refused) and where it was
        noticed -- `receive` (the stream raised), `ended` (it stopped),
        `mic` / `tool_response` (a send found it closed). Never the error's
        text: an APIError's reason can carry request contents. Not when we
        are the ones closing."""
        if self._closing:
            return
        session = self._session if session is None else session
        if session is not None and getattr(self, "_closed_noted", None) is session:
            return                       # the same socket, seen again by another path
        self._closed_noted = session
        try:
            from app import turnlog

            turnlog.record("upstream_closed", code=_close_code(exc), stage=stage)
        except Exception:                                  # pragma: no cover - belt
            pass

    def _retire(self, session) -> None:
        """The socket the receive loop was reading is dead: stop writing to it.

        `_reconnect` used to leave `_session` on the dead socket until the new
        one was up, so a guest who spoke in that window made
        `send_realtime_input` raise inside the mic pump -- which returns, and
        FIRST_COMPLETED ends the call (audit 26 Oct, mode 3c) -- even when the
        resume would have worked. `_cut_over` already drops the mic this way
        while it rejoins (14 Oct); `send_audio`, `send_text` and the stall
        guards all read None as "no socket right now"."""
        if session is not None and self._session is session:
            self._session = None
        if session is not None:
            # A tool still running on it delivers its result to the page, not
            # to a replacement (`_run_tool_calls`).
            self._dead_session = session

    def _drop_turn_text(self) -> None:
        """Forget the output transcript the filters still hold for a turn that will never get its turn_complete: the
        socket it came on is gone. Review 28 Nov (TranscriptBudget holds text for her audio): a story's transcript in
        its first second, then a 1011 -- the next reply's first audio released the OLD story's unspoken tail into her
        new caption, `_said_this_turn` and the reply gates, and her own first words queued behind it. Never raises."""
        try:
            self._out_budget.close()
            if self._out_budget.dropped:
                logger.info("a rejoin dropped %d characters of the old turn's transcript", self._out_budget.dropped)
            self._out_budget.reset()
            self._out_filter.reset()
            self._out_spacing.reset()
        except Exception:                                # noqa: BLE001
            logger.exception("gemini: dropping the old turn's transcript")

    def _recap(self) -> str:
        turns = self._history[-RECAP_TURNS:]
        return " / ".join('%s: "%s"' % ("ลูกค้า" if role == "guest" else "Emma", text[-RECAP_CHARS:])
                          for role, text in turns)

    def _ask_text(self, heard: str) -> str:
        """STALL_ASK, with the recap and the conversation's language first
        when the session is a fresh one (consumed once)."""
        text = heard if getattr(self, "_stall_text_turn", False) else STALL_ASK % heard[-300:]
        held = self._talk.held_note()
        if held and not getattr(self, "_stall_text_turn", False):
            # "in the language the guest spoke" is the pick's language now: the
            # unanswered words may be a colleague's Thai in a picked English
            # talk (app/talk_lang.py `pin`, review 29 Oct)
            text = text.replace(STALL_ASK_LANG, "").rstrip() + " — " + held
        if getattr(self, "_fresh_pending", False):
            self._fresh_pending = False
            recap = self._recap()
            note = self._talk.note()
            text = ((FRESH_RECAP % recap) if recap else "") + (note + " " if note else "") + text
        return text

    async def _ask_again_fresh(self) -> None:
        """On a fresh session, ask the unanswered question at once -- the
        REPLY_STALL_S guard would wait out its timer first -- and watch the
        new ask with a new guard. Nothing pending: the next thing the guest
        says starts the new session's first turn (the recap then waits for
        the next ask, if one comes).

        An answer the drop cut off is pending too (`_answer_open`): her first
        words cleared the watch, but the guest heard half a sentence and the
        new model knows nothing of it. Only the answer still open -- no
        turn_complete, no guest speech since -- so a finished answer is never
        given twice."""
        cut, self._answer_open = getattr(self, "_answer_open", None), None
        self._answer_owed = None
        if _cue_only():
            # A cue-only ceremony, its live window open or shut (24 Nov): nothing heard is
            # asked back as text -- a server turn, which the cue-only gate plays whatever
            # the window has done since (a question from minutes ago, answered live over the
            # script). The fresh session starts idle and the watch ends; if she stays
            # silent staff press "กลับเข้าบท" or the next cue (`_reply_stall_guard`).
            self._stall_wait = None
            return
        if cut and self._stall_wait is None:
            words, tapped = cut
            self._stall_heard = " ".join(self._stall_heard.split()) or words
            self._stall_text_turn = tapped
            self._stall_wait = time.monotonic()
        heard = " ".join(self._stall_heard.split())
        if not heard or self._stall_wait is None or self._closing or self._session is None:
            return
        if getattr(self, "_stall_text_turn", False) and (
                getattr(self, "_tap_waiting", 0) or getattr(self, "_tap_sent_on", None) is self._session):
            # The pending turn is a tap that is waiting in `send_text` for this
            # socket (it folds the recap in itself), or already went out on it
            # -- `_reconnect` awaits the old socket's close between the new one
            # opening and here. Asking it too was two user turns back to back
            # (audit 27 Oct, B2). Its own guard chases it from here.
            return
        self._stall_stage = "fresh"
        self._stall_log("fresh", chars=len(heard))
        try:
            await self.send_text(self._ask_text(heard))
        except Exception:
            logger.exception("could not ask the question again on the fresh session")
            return
        self._arm_stall_guard()

    async def __aexit__(self, *exc) -> None:
        self._closing = True
        for guard in (getattr(self, "_note_guard", None), getattr(self, "_stall_guard", None),
                      *list(getattr(self, "_stall_guards", ())), *list(getattr(self, "_deferred_texts", ()))):
            if guard is not None and not guard.done():
                guard.cancel()
        await self._stop_event_tasks()
        if self._cm is not None:
            try:
                await self._cm.__aexit__(*(exc or (None, None, None)))
            except Exception:
                pass

    #: RECONNECT_KEEPS_MIC: the mic is held this long at most while the socket is down.
    MIC_DOWN_MAX_S = 8.0
    _mic_down: list | None = None

    def _hold_mic(self, pcm16: bytes) -> None:
        """The socket is down and being rejoined: what the mic hears meanwhile waits for it.

        The Live API closes a session nothing was sent to for two minutes (1008) -- on the robot's log of
        24 Nov that was every quiet stretch, 184 times, the rejoin 1.2 s at the median and 4.4 s at worst --
        and everything said in those seconds was dropped here: a host who breaks a long silence with her
        name lost the name, and an unnamed question is nobody's (CEREMONY_NAME_FIRST). Only with the local
        gate: the held frames go through it when the socket is back, so a sentence begun in the gap opens its
        segment whole on the new one, and silence stays unsent."""
        if not settings.reconnect_keeps_mic or self._vad_gate is None or self._closing:
            return
        now = time.monotonic()
        held = self._mic_down
        if held is None:
            held = self._mic_down = []
        held.append((now, bytes(len(pcm16)) if _mic_deaf() else bytes(pcm16)))
        while now - held[0][0] > self.MIC_DOWN_MAX_S:
            held.pop(0)

    def _take_mic_down(self) -> list[bytes]:
        held, self._mic_down = self._mic_down, None
        if not held:
            return []
        now = time.monotonic()
        deaf = _mic_deaf()                       # (turned deaf during the outage: none of it is heard)
        # (an outage longer than that: what is left of it is not a sentence any more)
        return [bytes(len(frame)) if deaf else frame for at, frame in held if now - at <= self.MIC_DOWN_MAX_S]

    async def send_audio(self, pcm16: bytes) -> None:
        from google.genai import types

        if self._session is None:
            self._hold_mic(pcm16)
            return
        # A cue-only ceremony with the robot still (app/event_host.py mic_deaf): nobody
        # in the room is hers to answer -- a host's "เอ็มม่า" got a live answer AND then
        # the pressed line, a live answer ran tools, applause cut her line as a barge-in
        # (review 7 Nov). Silence instead of the frame: through the VAD gate, so a segment
        # already open closes cleanly and the pre-roll holds nothing of the room.
        deaf = _mic_deaf()
        if self._vad_gate is None:
            if deaf:
                return                   # server-side detection: silence sent is still a stream to judge
            await self._send_input(
                audio=types.Blob(data=pcm16, mime_type=f"audio/pcm;rate={self.input_sample_rate}")
            )
            return
        if deaf:
            pcm16 = bytes(len(pcm16))
        # Local mode: the gate decides what upstream ever hears. Silence
        # produces no actions at all — no bytes, no signals — which is the
        # entire point: what is never sent cannot be hallucinated into
        # `我们走吧` or metered.
        for frame in self._take_mic_down():
            await self._feed_gate(frame)
        await self._feed_gate(pcm16)

    #: The segment open now: the socket its activity_start went to, and its audio so far (≤ SEG_KEEP_S) -- a socket that
    #: died mid-segment took both with it, and the new one must hear the segment from its start (long-talk test 24 Nov
    #: night: the rejoined socket got the rest of the question with no activity_start, then an activity_end).
    SEG_KEEP_S = 12.0
    _seg_on = None
    _seg_audio: list | None = None

    async def _reannounce(self) -> None:
        from google.genai import types

        session = self._session
        if self._seg_on is None or session is None or self._seg_on is session or not self._vad_gate.in_speech:
            return
        self._seg_on = session
        if not await self._send_input(activity_start=types.ActivityStart()):
            return
        for chunk in list(self._seg_audio or ()):
            if not await self._send_input(audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={self.input_sample_rate}")):
                return

    def _seg_note(self, data: bytes) -> None:
        keep = self._seg_audio
        if keep is None:
            return
        keep.append(data)
        limit = int(self.SEG_KEEP_S * 2 * (self.input_sample_rate or 16000))
        while len(keep) > 1 and sum(len(x) for x in keep) > limit:
            keep.pop(0)

    async def _feed_gate(self, pcm16: bytes) -> None:
        from google.genai import types

        for kind, data in self._vad_gate.feed(pcm16):
            if kind != "start":
                await self._reannounce()
            if kind == "start":
                self._seg_on, self._seg_audio = self._session, []
                self._note_reopen()
                self._stall_restart()
                gate = getattr(self, "_noise_gate", None)
                if gate is not None:
                    gate.segment(getattr(self._vad_gate, "open_rms", None))
                recorded = getattr(self, "_recorded", None)
                if recorded is not None and recorded.get("pushing"):
                    # A voice over a recorded line is a barge-in like any over her
                    # reply: the page stops her on the speech_started below, so the
                    # rest of the line must not keep arriving after it.
                    recorded["cut"] = True
                await self._event_queue.put(ProviderEvent(kind="speech_started"))
                self._bound_drop("guest")          # a scene line's picture is not his answer's (review 29 Nov)
                # New speech begins: every caption already recorded belongs
                # to an earlier utterance and may no longer authorise motion
                # (design §2d step 4 — a caption landing *after* a tool call
                # used to leave the previous sentence in charge).
                heard.mark_activity()
                await self._send_input(activity_start=types.ActivityStart())
            elif kind == "end":
                from app.metrics import active

                if active.get() is not None:
                    active.get().speech_end("gemini_local_vad_decision")
                self._speech_ended_at = time.monotonic()
                self._replied_since_end = False
                # Before activity_end, never after: the model starts its
                # reply the moment the activity ends, and client content
                # arriving during a reply interrupts it (the Live API's own
                # rule) — the nudge-cuts-the-tour bug in a new place. Inside
                # the open activity nothing is being generated.
                noted = await self._report_segment()
                await self._send_input(activity_end=types.ActivityEnd())
                heard.mark_activity_end()          # (its words land about now: the lights' wordless check, heard.py)
                self._seg_on, self._seg_audio = None, None
                if noted:
                    self._arm_note_guard()
                if settings.reply_stall_s > 0:
                    self._arm_stall_guard()
            else:
                self._seg_note(data)
                await self._send_input(
                    audio=types.Blob(data=data,
                                     mime_type=f"audio/pcm;rate={self.input_sample_rate}")
                )

    async def _send_input(self, **kw) -> bool:
        """One realtime-input send on the socket of THIS moment. True = sent.

        Read per send, not once per frame: `_report_segment` awaits the note,
        and a drop retired the socket meanwhile (`_retire`) -- `None` then is
        "no socket right now", dropped like the top of `send_audio`. And a
        socket the server already closed before the receive loop noticed is
        not the mic pump's to die of: the send raised ConnectionClosed through
        `_browser_to_provider`, which returned, and FIRST_COMPLETED ended a
        call the loop's resume would have saved (audit 26 Oct, mode 3c). The
        receive loop sees the same close and decides; the gate's bookkeeping
        (the stall guard, the reopen clock) carries on regardless."""
        session = self._session
        if session is None:
            return False
        stall = float(getattr(settings, "upstream_send_stall_s", 0) or 0)
        try:
            if stall > 0:
                await asyncio.wait_for(session.send_realtime_input(**kw), timeout=stall)
            else:
                await session.send_realtime_input(**kw)
            return True
        except asyncio.TimeoutError:
            self._stalled_send(session)
            return False
        except Exception as exc:
            if not _socket_gone(exc):
                raise
            self._upstream_closed(exc, "mic", session)
            return False

    def _stalled_send(self, session) -> None:
        """A send that waited UPSTREAM_SEND_STALL_S in the socket's drain (network review 26 Nov, fake sockets: a WAN
        outage with the Wi-Fi up leaves the Gemini TCP silent and never reset -- websockets' send, its keepalive ping and
        close() all wait in that drain with no timeout; the mic pump, the only reader of the face's socket, waited with
        them: body/arm acks, nav status and mic_state went unread, card 3's arm rest timed out, and the Keeper never took
        over because the stream never ended). Its transport is aborted: the receive loop's read ends like any dropped
        link and the loop retires it and resumes (or the ceremony's Keeper goes offline) -- its own path, not a second
        one here (retiring here first would let a message already buffered end the loop's pass on a cleared socket). A
        send meanwhile finds the socket closed (`_socket_gone`). Never raises."""
        self._upstream_closed(None, "mic_stall", session)
        try:
            ws = getattr(session, "_ws", None)
            transport = getattr(ws, "transport", None)
            if transport is not None:
                transport.abort()
        except Exception:                                  # noqa: BLE001
            logger.exception("gemini: aborting a stalled socket")

    def _note_reopen(self) -> None:
        """Record a guest who started again before Emma said anything.

        VAD_SILENCE_MS is the robot's patience: it was raised from 500 to
        900 because 500 cut Thai speakers off mid-sentence, and it is now
        the largest single piece of the wait for a reply — measured
        2026-10-07, the gate closes ~1.0 s after the last syllable against
        a median 1.19 s from there to Emma's first audio. Whether it can
        come down depends on how often it is *already* too short, and
        nothing recorded that: a guest who pauses past the hangover and
        carries on just resets `pending_end`, silently. A segment that
        opens after an end with no reply audio in between is exactly that
        case (or the model choosing silence — the gap tells them apart).
        Numbers only: the gap and the patience it was measured under, so a
        day at 700 can be compared with a day at 900.
        """
        ended, self._speech_ended_at = self._speech_ended_at, None
        if ended is None or self._replied_since_end:
            return
        try:
            from app.metrics import active

            observer = active.get()
            if observer is not None:
                observer.record("metric_vad_reopen",
                                gap_ms=round((time.monotonic() - ended) * 1000),
                                silence_ms=settings.vad_silence_ms)
        except Exception:
            logger.debug("could not record a VAD reopen", exc_info=True)

    def stand_down_floor(self) -> None:
        if self._vad_gate is not None:
            self._vad_gate.stand_down()

    def watch_segments(self, hook, *, keep_audio: bool = False) -> bool:
        if self._vad_gate is None:
            return False
        self._segment_hook = hook
        self._vad_gate.keep_audio = bool(keep_audio)
        return True

    async def _report_segment(self) -> bool:
        """Hand the segment that just closed to the session's hook, and send
        the context note it returns. True = a note went out. Never raises
        into the audio path."""
        hook = getattr(self, "_segment_hook", None)
        gate = self._vad_gate
        if hook is None or gate is None:
            return False
        closed = gate.take_closed()
        if closed is None:
            return False
        try:
            note = hook(*closed)
        except Exception:
            logger.exception("segment hook failed — the turn goes on unlabelled")
            return False
        if note:
            return await self.send_context_note(note)
        return False

    def _arm_note_guard(self) -> None:
        """A labelled turn just ended: watch for its reply (`_note_stall_guard`)."""
        since = time.monotonic()
        self._note_wait = since
        old = getattr(self, "_note_guard", None)
        if old is not None and not old.done():
            old.cancel()
        self._note_guard = asyncio.create_task(self._note_stall_guard(self._session, since))

    def _reply_seen(self, kind: str = "reply") -> None:
        """Any sign the model is answering: the labelled turn did not stall.

        Except a bare turn_complete after a tool's result came back
        (`_watch_after_tool`): that is the model ending the turn without a
        word -- robot 20 Oct, four times in one English call, 3 to 19 s of
        silence after the picture came up, the guest asking again."""
        if kind == "turn_complete" and getattr(self, "_stall_stage", None) in _ASKED_STAGES:
            # The nudge IS a turn_complete; the server answering it with a bare
            # turn_complete is not the answer. Replay of 20 Oct on the final
            # code (27 Oct): 18 nudges in one long call, every one cleared by
            # that echo, so the rejoin-and-ask-again never ran once -- and the
            # robot's own reply_stall rows never reached "reconnect" either.
            # (Checked before the after-tool case: the echo of OUR ask is not
            # her ending a turn silently -- chasing it again would loop.)
            return
        if kind == "turn_complete" and getattr(self, "_stall_after_tool", False):
            self._chase_silent_turn()
            return
        if kind == "interrupted" and getattr(self, "_stall_text_turn", False):
            # the tap itself cut the answer it landed on (client content
            # during a reply interrupts it): that is the OLD turn ending, not
            # the tapped one starting (review 27 Oct, finding 3)
            return
        if kind == "reply" and self._stall_wait is not None:
            # her voice starts on the question being watched: that answer is
            # open until its turn_complete -- a drop before it cut the answer
            # off (`_answer_open`, `_ask_again_fresh`). Only a WATCHED question:
            # her follow-up or an announcement is nobody's question to repeat.
            words = " ".join(getattr(self, "_stall_heard", "").split())
            self._answer_owed = (words, bool(getattr(self, "_stall_text_turn", False))) if words else None
            self._answer_open = None
        elif kind == "interrupted":
            self._answer_open = self._answer_owed = None   # cut by the guest, not by the line
        if kind in ("reply", "interrupted"):
            # words (or a barge-in): the tapped turn is being answered. A
            # tool_call is not words -- the watch goes on to its result.
            self._stall_text_turn = False
        self._note_wait = None
        self._stall_wait = None
        self._stall_after_tool = False
        if getattr(self, "_stall_stage", None):
            self._stall_log("answered")

    def _watch_after_tool(self, session=None) -> None:
        """A tool's result went back for a question the guest asked aloud and
        Emma has not said a word since: watch for the answer again. The
        tool_call itself counted as the reply starting (`_reply_seen`), so
        REPLY_STALL_S never saw a model that took the result and stayed
        silent (robot 20 Oct 15:53, "What is a social lounge?": the story
        came up, no voice for 19 s). A tap or a follow-up of ours (no guest
        speech since the last reply audio) is not watched."""
        if settings.reply_stall_s <= 0 or self._closing:
            return
        if self._replied_since_end and not getattr(self, "_stall_text_turn", False):
            return
        if not " ".join(getattr(self, "_stall_heard", "").split()):
            return
        self._stall_after_tool = True
        self._after_tool_at = time.monotonic()
        self._arm_stall_guard(session=session)

    # ---- REPLY_STALL_S: a heard question the server never answers ----------

    def _stall_restart(self) -> None:
        """New speech: the guest is talking again, and the next activity_end
        starts the wait over. Words of a question still unanswered are kept
        (on 14 Oct "Is there a hospital near" / " by?" were two segments, and
        the guest asked again twice) -- they are what gets asked again."""
        stage = getattr(self, "_stall_stage", None)
        pending = getattr(self, "_stall_wait", None) is not None or bool(stage)
        if stage:
            self._stall_log("guest_spoke")
        self._stall_wait = None
        self._stall_after_tool = False
        self._silent_asks = 0              # a new question gets its own silent-turn ask
        self._answer_open = self._answer_owed = None   # the guest moved on: not asked again
        if getattr(self, "_stall_text_turn", False):
            # an unanswered TAP stays owed until the guest's WORDS replace it
            # (`_input_event`): a cough or an "อืม" near the robot opens a
            # segment with no words, and clearing here left the tap with
            # nothing to chase (review 27 Oct, finding 2)
            return
        self._stall_heard = (getattr(self, "_stall_heard", "") + " ") if pending else ""

    def watch_text_turn(self, text: str) -> None:
        """A guest's turn that came in as text -- a topic or picture tapped on
        the robot face (session._quick_ask) -- watched like a heard question.

        Replay of the 20 Oct robot log (27 Oct): after a story or a room-type
        card the model ended the turn without a word, and the next turns got
        nothing at all (9 of 115). A spoken question is chased (the nudge,
        the rejoin, `_watch_after_tool`); a tap never was: `_stall_heard`
        comes only from the input transcript, and `_replied_since_end` still
        held the previous answer's audio. What is asked again is the tap's
        own text, not STALL_ASK's "the guest said ...": nobody said it."""
        if settings.reply_stall_s <= 0 or self._closing:
            return
        text = " ".join((text or "").split())
        if not text:
            return
        self._stall_restart()
        self._stall_heard = text
        self._stall_text_turn = True
        self._silent_asks = 0
        self._arm_stall_guard()

    def _stall_log(self, stage: str, **fields) -> None:
        wait = round(time.monotonic() - self._stall_t0, 1) if getattr(self, "_stall_t0", None) else None
        if stage in ("answered", "guest_spoke"):
            fields["after"] = self._stall_stage
            self._stall_stage = None
        try:
            from app import turnlog

            turnlog.record("reply_stall", stage=stage, wait_s=wait, **fields)
        except Exception:                                  # pragma: no cover - belt
            pass

    def _chase_silent_turn(self) -> None:
        """She ended a turn without a word while a tool's result was waiting
        to be told (robot 27 Oct: a story came up, she said nothing -- or
        "<no speech>{pause}" -- and the guest asked again 5-6 s later, inside
        REPLY_STALL_S). Ask the question again SILENT_TURN_S from now rather
        than wait out REPLY_STALL_S for an empty nudge (the 20 Oct replay: a
        nudge is answered with a bare turn_complete). Once per QUESTION: the
        echo of that ask is an `_ASKED_STAGES` turn_complete, and a second
        silence -- even after the ask was answered with a tool call, which
        clears the watch -- goes the plain way (nudge, rejoin, fallback)."""
        if settings.reply_stall_s <= 0 or self._closing or self._stall_wait is None:
            return
        # Too soon after the result went back: the TOOL turn's own late
        # turn_complete (3.8 sends one with the call), not her reply ending.
        if time.monotonic() - getattr(self, "_after_tool_at", 0.0) < AFTER_TOOL_SETTLE_S:
            return
        # Once per question (review 27 Oct): answered with a tool call (the
        # story again) and silent again, the chase began over every 3-4 s --
        # each ask a whole prompt on a key at its tokens-per-minute ceiling.
        # The second silence goes the normal way (nudge, rejoin, fallback).
        # A new question resets it (`_stall_restart`, `watch_text_turn`).
        if getattr(self, "_silent_asks", 0) >= 1:
            return
        self._silent_asks = getattr(self, "_silent_asks", 0) + 1
        self._arm_stall_guard(wait=SILENT_TURN_S, silent=True)

    def _arm_stall_guard(self, wait: float | None = None, silent: bool = False,
                         session=None) -> None:
        """`session`: the socket the question was asked on, when that is not
        the current one -- a go_away that replaced it while a tool ran
        (`_run_tool_calls`): bound to the old one, the guard's first step is
        `_stall_rotated`, which asks again on the new socket."""
        since = time.monotonic()
        self._stall_wait = since
        self._stall_t0 = since
        old = getattr(self, "_stall_guard", None)
        # Not while a rejoin is dialing (`_reconnecting`: the old socket is
        # already closed -- review 27 Oct, a tap then cancelled the guard
        # mid-connect: no session, and the call ended), nor the guard itself
        # (a rotated re-ask re-arms from inside it). The old guard stops on
        # its own: every step checks `_stall_wait == since`, and this re-arm
        # moved it; `__aexit__` stops it with the rest (`_stall_guards`).
        # Stage 3's dial is not a `_reconnecting` one: it touches nothing of
        # the call's, so a newer turn cancelling it is just the moot case.
        if (old is not None and not old.done() and not self._reconnecting
                and old is not asyncio.current_task()):
            old.cancel()
        task = asyncio.create_task(self._reply_stall_guard(
            self._session if session is None else session, since, wait, silent))
        self._stall_guard = task
        guards = getattr(self, "_stall_guards", None)
        if guards is not None:
            guards.add(task)
            task.add_done_callback(guards.discard)

    def _stall_pending(self, session, since: float) -> bool:
        return (self._stall_wait == since and not self._closing
                and self._session is session and session is not None)

    def _ceremony_silence_is_right(self, heard: str) -> bool:
        """An opening ceremony: the host talks to the room and she was told not to
        answer. Chasing that silence is the worst thing here: their speech asked
        back to her as a question, then a rejoin, then the whole call moved to the
        fallback model, on a good line, in the middle of a speech."""
        if getattr(self, "_stall_text_turn", False):
            return False
        if _follow_answers_all():
            # follow mode answers the host without her name. A fragment Gemini does not answer is silence that is
            # right; a real sentence of his (3+ words) that gets nothing IS the bug (review 24 Nov: the watchdog
            # was off for the whole window, the one mode where silence is the failure). It is chased, and only to
            # step 1 -- one empty "your turn" -- because the ceremony is cue-only and `_reply_stall_guard` ends a
            # cue-only chase there: never his speech asked back, never a rejoin, never the fallback model.
            if settings.ceremony_answer_named and not _ceremony_may_answer(heard or ""):
                return True                              # (named answers only: his unnamed talk is not hers to answer)
            return len(heard.split()) < 3
        if not _ceremony_named_only():
            return False
        if _cue_only_closed():
            # a cue-only ceremony: no reply of hers to the room is played, named or not -- the robot moving
            # included since 25 Nov (a voice stop is not honored in the ceremony app's call: app/robot_nav.py)
            return True
        gate = getattr(self, "_noise_gate", None)
        return not (HER_NAME_ONLY.search(heard) or (gate is not None and gate.named_recently()))

    def _stall_window_shut(self) -> bool:
        """A cue-only ceremony's live window closed while the chase slept (review of "ตอบสด", 23 Nov):
        step 1 found it open -- the host named her inside it -- and 8 s later staff had pressed
        "กลับเข้าบท", a line, a walk or the red stop. Asking his words back NOW is a server text turn,
        which the cue-only gate plays: her live answer to an old question in the middle of the script,
        maybe while she walks, and then the whole ceremony call moved to the fallback model. Asked
        before every later step of the chase, and after each rejoin (they take seconds); outside a
        cue-only ceremony `_cue_only` is False and nothing changes.

        Since 24 Nov a cue-only ceremony's chase ends at step 1 whatever the window
        (`_reply_stall_guard`), so this is the belt behind that: a later step reached all the same
        (the probe failed at step 1, a ceremony began while the chase slept) stops here with the
        window open too -- "cue_only" in the row, "window_closed" when it is shut."""
        if not _cue_only():
            return False
        self._stall_wait = None
        self._stall_log("window_closed" if _cue_only_closed() else "cue_only",
                        after=getattr(self, "_stall_stage", None))
        self._stall_stage = None
        return True

    async def _reply_stall_guard(self, session, since: float, wait: float | None = None,
                                 silent: bool = False) -> None:
        """Chase a heard question the server has not answered.

        Robot, 14 Oct 13:19: after "Is there a hospital nearby?" the server
        sent nothing for 146 s -- no reply, no usage, no error -- while it
        kept transcribing the next two questions, then answered one of them.
        Our side had sent the activity_end like every other turn. Nothing has
        shown which step unsticks a server in that state, so two, each logged
        (`reply_stall` rows, and `answered` with how far it took):

        1. REPLY_STALL_S after the activity_end, an empty turn_complete=True --
           the release `_note_stall_guard` uses: one more "your turn" on the
           same socket.
        2. REPLY_STALL_RECONNECT_S later, rejoin the conversation on a new
           socket with the resumption handle (the go_away road) and ask what
           the guest said again, as text. The old socket is closed, so a
           reply it was sitting on can never arrive as a second answer.

        Only for a segment that was transcribed into words: the model staying
        quiet after room noise is right, and making her answer it is the
        "ค่ะ"-to-chatter bug.

        `silent` (`_chase_silent_turn`): she already ENDED a turn without a
        word after a tool's result -- step 1 asks the question again (stage
        `silent_turn`) after `wait`, rather than an empty nudge after
        REPLY_STALL_S; the rest of the chain is the same.
        """
        try:
            await asyncio.sleep(settings.reply_stall_s if wait is None else wait)
        except asyncio.CancelledError:
            return
        if await self._stall_rotated(session, since):
            return
        if not self._stall_pending(session, since):
            return
        heard = " ".join(self._stall_heard.split())
        if not heard or self._ceremony_silence_is_right(heard):
            self._stall_wait = None
            return
        # A cue-only ceremony that gets this far is one where the robot moves (a spoken
        # stop may be owed): one empty "your turn" at most. Asking the host's words back
        # as TEXT is a server turn, which the cue-only gate plays -- her live answer over
        # the ceremony -- and a rejoin or a fallback model mid-speech is worse (review
        # 7 Nov, round 3: nudge, then a rejoin that asked the host's line back, played).
        #
        # ...and, since 24 Nov (decided the day before the ceremony), one whose live
        # window ("ตอบสด") is OPEN -- the same one empty "your turn", nothing after it.
        # Until then an open window got the whole chase: inside it anything within 30 s of
        # her last word may be answered, so guests' chatter Gemini had rightly left alone
        # was asked back to her as a question, and stage 3 moved the ceremony's call to
        # GEMINI_MODEL_FALLBACK for the rest of the ceremony (2.5: never measured reading
        # its lines, closes on an empty turn, compresses no context). No text ask of any
        # form in here (the silent-turn ask and the fallback model's ask-form nudge are
        # server turns too). If she stays silent, staff press "กลับเข้าบท" or the next cue.
        cue_only = _cue_only()
        if cue_only and (silent or not _takes_empty_turn(self.model)):
            self._stall_wait = None
            return
        if silent:
            logger.warning("she ended her turn without a word after a tool's result — asking again")
            self._stall_stage = "silent_turn"
            self._stall_log("silent_turn", chars=len(heard))
            try:
                await self.send_text(self._ask_text(heard))
            except Exception:
                logger.exception("could not ask again after a silent turn")
        elif not _takes_empty_turn(self.model):
            # The fallback model closes the socket on the empty turn (1007,
            # `_EMPTY_TURN_REFUSED`): the nudge there is the question asked again.
            logger.warning("no reply %.0fs after a heard question — asking it again (%s takes no "
                           "empty turn)", settings.reply_stall_s, self.model)
            self._stall_stage = "nudge"
            self._stall_log("nudge", chars=len(heard), after_tool=bool(getattr(self, "_stall_after_tool", False)),
                            form="ask")
            try:
                await self.send_text(self._ask_text(heard))
            except Exception:
                logger.exception("could not ask the stalled question again")
        else:
            logger.warning("no reply %.0fs after a heard question — completing the turn again",
                           settings.reply_stall_s)
            self._stall_stage = "nudge"
            self._stall_log("nudge", chars=len(heard), after_tool=bool(getattr(self, "_stall_after_tool", False)))
            try:
                await session.send_client_content(turn_complete=True)
            except Exception:
                logger.exception("could not nudge the stalled turn")
        if settings.reply_stall_reconnect_s <= 0 or cue_only:
            return
        try:
            await asyncio.sleep(settings.reply_stall_reconnect_s)
        except asyncio.CancelledError:
            return
        while self._reconnecting:               # the loop is rotating the socket itself
            await asyncio.sleep(0.05)
        if await self._stall_rotated(session, since):
            return
        if not self._stall_pending(session, since):
            return
        if self._stall_window_shut():
            return
        if not await self._cut_over():
            stage = "no_handle" if not self._resume_handle else "rejoin_failed"
            logger.warning("no reply after the nudge, and the session could not be rejoined (%s)", stage)
            self._stall_log(stage)
            self._stall_stage = None
            return
        if self._stall_wait != since:            # the reply came while we rejoined
            return
        if self._stall_window_shut():            # ...or the window closed while we did
            return
        self._stall_stage = "reconnect"
        self._stall_log("reconnect")
        try:
            await self.send_text(self._ask_text(heard))
        except Exception:
            logger.exception("could not ask the question again after rejoining")
        await self._stall_fallback(since, heard)

    async def _stall_fallback(self, since: float, heard: str) -> None:
        """Stage 3: rejoined, asked again, and still not a word.

        Replay of the 20 Oct call, 27 Oct (instrumented): nudge at 8 s, rejoin
        at ~17.6 s, the question asked again -- and 9 times out of 13 nothing
        for the next minute, others 20-50 s late. The key was at its free-tier
        tokens-per-minute ceiling (65K, AI Studio), so the same model on a new
        socket is the same model at the same ceiling. GEMINI_MODEL_FALLBACK has
        its own per-model quota (1M tokens/minute on this key): a FRESH
        session there, with the recap, asks once more. The rest of this call
        stays on it; the next call dials the configured model again."""
        if self._fallback_model() is None:
            return
        try:
            await asyncio.sleep(settings.reply_stall_s)
        except asyncio.CancelledError:
            return
        while self._reconnecting:
            await asyncio.sleep(0.05)
        if self._stall_wait != since or self._closing or self._session is None:
            return
        if self._stall_window_shut():
            return
        if not await self._cut_over_to_fallback(since):
            return
        if self._stall_window_shut():
            return
        self._stall_stage = "fallback"
        self._stall_log("fallback", model=self.model)
        try:
            await self.send_text(self._ask_text(heard))
        except Exception:
            logger.exception("could not ask the question again on the fallback model")

    def _check_context_floor(self, prompt_tokens) -> None:
        """The first turn of a session is the floor every compression keeps:
        system instruction + tools (12,245-12,373 tokens on the robot, 20 Oct).
        Near LIVE_CONTEXT_KEEP, compressing keeps no conversation at all; at
        the trigger, every turn compresses. Said once per provider (review 27 Oct)."""
        trigger = int(getattr(settings, "live_context_compress_at", 0) or 0)
        if not trigger or not prompt_tokens or getattr(self, "_floor_checked", False):
            return
        self._floor_checked = True
        keep = int(getattr(settings, "live_context_keep", 0) or 0)
        keep = keep if 0 < keep < trigger else trigger // 2
        if prompt_tokens >= 0.8 * keep:
            logger.warning("LIVE_CONTEXT_KEEP %d leaves little conversation: the first turn is "
                           "already %d tokens (system instruction + tools)", keep, prompt_tokens)
            try:
                from app import turnlog

                turnlog.record("context_floor", first_turn=int(prompt_tokens), keep=keep, trigger=trigger)
            except Exception:                              # pragma: no cover - belt
                pass

    def _fallback_model(self) -> str | None:
        fallback = (settings.gemini_model_fallback or "").strip()
        return fallback if fallback and fallback != self.model else None

    def _fall_back(self, road: str, reason: str) -> bool:
        """Switch this call to GEMINI_MODEL_FALLBACK (False: none, or on it
        already). A handle belongs to its model's session: the next connect is
        a fresh one."""
        fallback = self._fallback_model()
        if fallback is None:
            return False
        logger.error("MODEL FALLBACK mid-call (%s): %s -> %s (%s)", road, self.model, fallback, reason)
        try:
            from app import turnlog

            turnlog.record("model_fallback", wanted=self.model, using=fallback, road=road,
                           reason=reason[:200])
        except Exception:                                  # pragma: no cover - belt
            pass
        self.model = fallback
        self._resume_handle = None
        try:
            from app.metrics import active

            observer = active.get()
            if observer is not None:
                observer.labels["model"] = fallback   # every metric_* row after this
        except Exception:                                  # pragma: no cover - belt
            pass
        return True

    async def _cut_over_to_fallback(self, since: float | None = None) -> bool:
        """`_cut_over`, onto a fresh session of the fallback model -- dialed
        FIRST, the stalled session closed only once the new one is up.

        Review 27 Oct: closing first meant a failed dial (timeout, network,
        the fallback refused) left no session and no handle, and the call
        ended -- where the stalled session had still answered 4 times in 13 on
        the replay. A fresh session on another model is no resume, so there is
        no "already connected" refusal to close first for. Until the swap the
        mic keeps writing to the old socket, as on go_away.

        The dial touches nothing of the call's (`_dial`): `_cm`, `_session`,
        the model and the handle stay the stalled session's until the swap,
        which has no await between its check and itself. Review 27 Oct, 2nd
        pass: dialing through `_connect` left them on the fallback's values for
        the whole dial -- the receive loop, seeing the stalled socket close (a
        quota close: the case this is for), found no handle and ended the call;
        `__aexit__` closed the half-open socket and leaked the old one; a handle
        the old socket sent meanwhile was thrown away.

        Moot -- the new session closed unused -- when, by the end of the dial,
        the call moved on without it: `since` moved (the stalled socket's answer
        started, the guest began talking, a tap went out on it -- swapping then
        cuts that answer off or splits an utterance across two sockets, and the
        newer turn has its own watch), another road replaced the socket, or the
        call is closing."""
        fallback = self._fallback_model()
        if fallback is None or self._reconnecting or self._closing:
            return False
        old_cm, old = self._cm, self._session
        self._fallback_dial_from = old      # the receive loop waits for us (`_dial_swapped`)
        started = time.monotonic()
        try:
            try:
                cm, session = await self._dial(fallback, None)
            except Exception:
                logger.exception("could not open a session on the fallback model -- staying on %s",
                                 self.model)
                self._reconnect_log("stall", "failed", started)
                self._stall_log("fallback_failed")
                return False
            moot = (self._closing or self._reconnecting or self._session is not old
                    or (since is not None and self._stall_wait != since))
            if moot or not self._fall_back("stall", "no reply after the rejoin"):
                try:
                    await cm.__aexit__(None, None, None)
                except Exception:
                    pass
                if not self._closing:
                    self._reconnect_log("stall", "moot", started)
                    self._stall_log("fallback_moot")
                return False
            # the swap (`_fall_back` above: the row, the label, the model, no handle)
            self._cm, self._session = cm, session
            self._cut_over_from = old
            self._fresh_pending = True
            try:
                await old_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._reconnect_log("stall", "fallback", started)
            return True
        finally:
            self._fallback_dial_from = None

    async def _stall_rotated(self, session, since: float) -> bool:
        """The socket rotated under a still-unanswered question (go_away, a
        dropped stream, the duration cap -- the receive loop's own
        `_reconnect`). The resumed model is idle and the question's reply, if
        any, died with the old socket: ask it again on the new one (review
        14 Oct: the guard used to just stop, silently). True = handled."""
        if (self._stall_wait != since or self._closing or self._reconnecting
                or self._session is None or self._session is session):
            return False
        heard = " ".join(self._stall_heard.split())
        if not heard or _cue_only():
            # ...or a cue-only ceremony, its window open or shut (24 Nov): asked again
            # here it is a server text turn, which the cue-only gate plays whatever the
            # window has done since. The watch just ends (`_reply_stall_guard`).
            self._stall_wait = None
            return True
        self._stall_stage = "rotated"
        self._stall_log("rotated", chars=len(heard))
        try:
            await self.send_text(self._ask_text(heard))
        except Exception:
            logger.exception("could not ask the question again after the socket rotated")
        # ...and chased like any ask (review 27 Oct: asked once, then nothing
        # watched it -- no nudge, no rejoin, no fallback)
        self._arm_stall_guard()
        return True

    async def _cut_over(self) -> bool:
        """Rejoin the conversation on a new socket, from outside the receive
        loop (`_receive_events` waits for it and reads the new session rather
        than reconnecting a second time).

        Close first, then resume: measured live 14 Oct, resuming with the
        handle while the old socket is still open is refused -- "1008
        BidiGenerateContent session is already connected to an existing
        client" (go_away's `_reconnect` opens first; there the server is
        already letting go). For the second or so between, `_session` is
        None, so `send_audio` drops the mic instead of writing into a closed
        socket -- which raises in the pump and ends the whole call.
        """
        if self._reconnecting or self._closing or not self._resume_handle:
            return False
        self._reconnecting = True
        old_cm, old = self._cm, self._session
        self._cut_over_from = old
        self._session = None
        started = time.monotonic()
        try:
            try:
                await old_cm.__aexit__(None, None, None)
            except Exception:
                pass
            try:
                fresh = await self._connect_resumed_or_fresh("stall")
            except Exception:
                logger.exception("could not rejoin the Gemini Live session after a stalled reply")
                self._reconnect_log("stall", "failed", started)
                return False
            logger.info("rejoined the Gemini Live session after a stalled reply")
            self._reconnect_log("stall", "fresh" if fresh else "resumed", started)
            return True
        finally:
            self._reconnecting = False

    async def _cut_over_elsewhere(self, reading) -> bool:
        """Did `_cut_over` retire the session the receive loop was reading?
        Waits for a cut-over in progress. True = read the new session; False
        = carry on as before (a failed cut-over then gets the loop's own
        reconnect, like any upstream drop). Only that road: go_away's own
        reconnect inside the loop keeps the loop's old behaviour."""
        if reading is None or reading is not getattr(self, "_cut_over_from", None):
            return False
        while self._reconnecting:
            await asyncio.sleep(0.05)
        self._cut_over_from = None
        return self._session is not None and self._session is not reading

    async def _dial_swapped(self, reading) -> bool:
        """The stream this pass read ENDED while stage 3 dialed the fallback
        (review 27 Oct, 2nd pass: a quota close of the stalled socket -- the
        case stage 3 is for -- ended the call, or reconnected on top of the
        dial). Waits for the dial. True = it swapped: read the new session.
        False = it failed or was moot: a drop like any other. Only for an
        ended stream: `_cut_over_elsewhere` runs at the end of every pass, and
        waiting there would stop the old socket being read while the dial is
        out -- the answer that makes the dial moot would never be seen."""
        if reading is None or reading is not getattr(self, "_fallback_dial_from", None):
            return False
        while getattr(self, "_fallback_dial_from", None) is reading and not self._closing:
            await asyncio.sleep(0.05)
        if getattr(self, "_cut_over_from", None) is reading:
            self._cut_over_from = None
        return self._session is not None and self._session is not reading

    async def _note_stall_guard(self, session, since: float) -> None:
        """Release a turn the speaker note may be holding open.

        The SDK's own words for `turn_complete=False` (google-genai 2.24,
        LiveSession.send_client_content): "the model will wait for you to
        send additional client_content, and will not return until you send
        turn_complete=True"; the Live API reference: "the server awaits
        additional messages before starting generation". Every labelled
        turn carries such a note ahead of its activity_end, so if the server
        honours it, NO reply ever comes — a robot that hears and never
        answers, every turn, while the page says it is listening (the
        "หน้าตาเหมือนกันหมด" shape). Nothing has measured which way the server
        goes, and the eval harness sends text, never a labelled segment.

        So: if nothing at all comes back within NOTE_STALL_S, complete the
        held turn with an empty `turn_complete=True` (the reply then comes,
        late), latch notes off for the life of the process, and say so in
        the log and the turn log. Worst case of switching the labels on
        unmeasured: one reply NOTE_STALL_S late, once — not a dead call.
        """
        try:
            await asyncio.sleep(NOTE_STALL_S)
        except asyncio.CancelledError:
            return
        if (getattr(self, "_note_wait", None) != since or self._closing
                or self._session is not session or session is None):
            return
        self._note_wait = None
        _NOTE_STATE["stalled"] = True
        logger.warning("FOCUS_SPEAKER_LABELS: no reply %.0fs after a labelled turn — the "
                       "note held the turn open; completing it and sending no more notes "
                       "until restart (%s)", NOTE_STALL_S, self.model)
        try:
            from app import turnlog

            turnlog.record("focus_note_stalled", wait_s=NOTE_STALL_S)
        except Exception:                                  # pragma: no cover - belt
            pass
        try:
            await session.send_client_content(turn_complete=True)
        except Exception:
            logger.exception("could not release the held turn")

    async def send_context_note(self, text: str) -> bool:
        """A context note that is not a turn: `send_client_content` with
        `turn_complete=False`, which appends to the history without asking
        for a reply.

        NOT measured live. The same SDK docstring says the model "will not
        return until you send turn_complete=True" and warns that
        interleaving client content with realtime input "can lead to
        unexpected results" — so a stalled reply is a real possibility, and
        `_note_stall_guard` bounds it to one late reply, after which notes
        stay off (`_NOTE_STATE`). Whether the model reads the bracket aloud
        is a prompt question only a live run can answer. The switch that
        calls this (FOCUS_SPEAKER_LABELS) is off by default.

        Gemini 3.1 Flash Live accepts client content only as initial
        history, and its realtime text IS a turn (that is why `send_text`
        uses it there) — so on 3.1 there is no non-turn road: not sent.
        """
        from google.genai import types

        if self._session is None or _NOTE_STATE["stalled"]:
            return False
        if self.model.removeprefix("models/").startswith("gemini-3.1-flash-live"):
            if not getattr(self, "_warned_no_note", False):
                self._warned_no_note = True
                logger.warning("FOCUS_SPEAKER_LABELS: %s has no way to add context "
                               "without starting a turn — labels are not sent", self.model)
            return False
        try:
            await self._session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=text)]),
                turn_complete=False,
            )
        except Exception:
            logger.exception("could not send the speaker note")
            return False
        return True

    async def send_text(self, text: str, *, _deferred: bool = False) -> None:
        """Push a server-side instruction in as its own turn.

        Gemini 3.1 uses realtime text; client content only seeds history and
        can complete silently without producing greeting/arrival audio.
        Keep the explicit user turn on older models. These are instructions
        to act, not text to read aloud; events.announce handles turn timing.
        """
        from google.genai import types

        if not _deferred and self._recording_now() is not None:
            # A recorded ceremony line is up: its answer would be held. Later,
            # not now -- and without waiting here: a tap arrives on the mic pump.
            self._defer_text(text, bool(getattr(self, "_stall_text_turn", False)) and " ".join(
                (text or "").split()) == " ".join(getattr(self, "_stall_heard", "").split()))
            return

        # Her next reply answers this text (a greeting, an announcement, a tap,
        # a stall's ask) -- never judged as a reply to noise (NoiseReplyGate).
        gate = getattr(self, "_noise_gate", None)
        if gate is not None:
            gate.text_turn(read=self._reads_a_line(text))
        # The tap being watched (session._quick_ask arms `watch_text_turn`
        # BEFORE it sends): while it waits out a rejoin, the rejoin must not ask
        # it as well. Audit 27 Oct (B2): a fresh session's `_ask_again_fresh`
        # asked the pending turn with the recap, then this waiting send put the
        # same tap out again -- two user turns back to back, the second cutting
        # off the answer to the first. The tap carries the recap itself instead.
        tap = (getattr(self, "_stall_text_turn", False)
               and " ".join((text or "").split()) == " ".join(getattr(self, "_stall_heard", "").split()))
        # A tap while the socket is being rotated or rejoined (review 27 Oct:
        # dropped here, silently): wait for the new one, a little.
        waited = 0.0
        if tap:
            self._tap_waiting = getattr(self, "_tap_waiting", 0) + 1
        try:
            while self._session is None and self._reconnecting and not self._closing and waited < TEXT_WAIT_S:
                await asyncio.sleep(0.1)
                waited += 0.1
        finally:
            if tap:
                self._tap_waiting -= 1
        # Read once: every send below goes to THIS socket, and a close found on
        # it is noted against it (`_send_input`'s shape).
        session = self._session
        if session is None:
            return
        if tap and waited and getattr(self, "_fresh_pending", False):
            text = self._ask_text(text)         # the recap and the language, then the tap
        if tap:
            self._tap_sent_on = session         # `_ask_again_fresh` reads it: asked already
        # A socket the server closed before the receive loop noticed is not the
        # caller's to die of. Audit 27 Oct (A1-A3): a tap during stage 3's dial,
        # or during a slow go_away resume, found the old socket closed; the
        # ConnectionClosed went through session._quick_ask into the mic pump,
        # which returned, and FIRST_COMPLETED ended a call the loop's own
        # rejoin would have saved. The loop sees the same close and decides; a
        # watched tap is asked again on the new socket by its guard.
        try:
            if self.model.removeprefix("models/").startswith("gemini-3.1-flash-live"):
                await session.send_realtime_input(text=text)
                return
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=text)]),
                turn_complete=True,
            )
        except Exception as exc:
            if not _socket_gone(exc):
                raise                    # what we sent was wrong: fail as before
            self._upstream_closed(exc, "text", session)

    async def _run_tool_calls(self, function_calls) -> AsyncIterator[ProviderEvent]:
        """Execute what the model asked for and hand the results back."""
        from google.genai import types

        from app import tools

        session = self._session

        calls = [
            (getattr(fc, "id", None), fc.name, dict(fc.args or {}))
            for fc in function_calls
        ]
        #: The id each announced call is known by, for `turn_idle` tracking
        #: (TURN_IDLE_TRACKS_TOOLS). Gemini supplies one; a call without one
        #: gets a local id so `tool_call` and its `tool_result`/`tool_dropped`
        #: still pair up. Every announced id ends in exactly one of the two:
        #: a skipped call that left no event behind is how a counter stuck
        #: above zero and parked every announcement (safety review #8).
        announced: dict[int, str] = {}
        for index, (_cid, name, args) in enumerate(calls):
            if _cid in self._cancelled_tool_ids:
                continue
            # Names of the arguments, never their values: the values are
            # phone numbers (Emma reads them back to confirm), budgets,
            # room numbers, what somebody asked her to remember. The
            # console is the least-governed store on the machine — no
            # retention, no redaction, copied into chat windows whole.
            # Each tool's turnlog line records the specific fields that
            # are worth keeping, by name, under TURN_LOG_KEEP_DAYS.
            logger.info("tool call: %s(%s)", name, ", ".join(sorted(args)))
            announced[index] = _cid or self._local_call_id()
            gate = getattr(self, "_noise_gate", None)
            if gate is not None:
                gate.tool_call()            # her reply answers the tool, not a noise
            yield _with_call_id(ProviderEvent(kind="tool_call", text=name),
                                announced[index])

        results = []
        ran: list[int] = []
        stories_asked: set[str] = set()
        for index, (cid, name, args) in enumerate(calls):
            if (self._closing or self._session is not session
                    or cid in self._cancelled_tool_ids):
                continue
            if name == "present_story":
                # The same story twice in one batch: the first one answers, the echo gets no lines and no page
                # (replay of the 4-7 Dec robot log: she began the story a second time). Every call still gets
                # its response -- Gemini waits for each id.
                asked = json.dumps(args, sort_keys=True, ensure_ascii=False)
                if asked in stories_asked:
                    from app import stories as _stories

                    results.append((cid, name, _stories.repeat_result()))
                    ran.append(index)
                    continue
                stories_asked.add(asked)
            # Check cancellation between actions as well as between batches.
            # An action already executing cannot necessarily be undone.
            results.extend(await tools.dispatch_all([(cid, name, args)]) if self.use_tools else
                           [(cid, name, {"ok": False, "error": "tools disabled for this session"})])
            ran.append(index)
        kept = [(index, r) for index, r in zip(ran, results)
                if r[0] not in self._cancelled_tool_ids]
        results = [r for _index, r in kept]

        responses = [
            types.FunctionResponse(id=cid, name=name, response=self._with_talk_language(
                tools.model_view(name, result)))
            for cid, name, result in results
        ]
        # The line DROPPED while the tool ran (the receive loop retired this
        # socket as dead) -- not a rotation that replaced it on purpose.
        lost = session is not None and session is getattr(self, "_dead_session", None)
        # ...or REPLACED while the tool ran (go_away's `_reconnect`, a stall
        # swap). Audit 27 Oct (C1): this used to drop the result -- the page
        # never showed the story, and nothing asked the question again on the
        # resumed model, which is idle. Now the drop road's shape: shown on the
        # page, never sent to the replacement (a result from a retired
        # connection must not enter it), and watched on the OLD socket, so the
        # guard's `_stall_rotated` asks again on the new one after REPLY_STALL_S.
        rotated = (session is not None and self._session is not session
                   and not lost and not self._closing)
        if self._closing or (self._session is not session and not lost and not rotated):
            for index in announced:
                if _tracking_tools():
                    yield self._dropped(calls[index][1], announced[index])
            return
        if rotated and kept:
            logger.warning("the socket rotated under %d tool result(s) — shown on the page, "
                           "not delivered to the model", len(kept))
            self._watch_after_tool(session)
        if not lost and not rotated and session is not None and responses:
            try:
                await session.send_tool_response(function_responses=responses)
            except Exception as exc:
                if not _socket_gone(exc):
                    raise                    # what we sent was wrong: fail as before
                self._upstream_closed(exc, "tool_response", session)
                lost = True
            else:
                self._watch_after_tool()
        if lost and kept:
            # Audit 26 Oct (mode 3c): the result going back on a socket that
            # had just died raised inside the tool runner, which put an error
            # and ended the call -- and the page never saw what the tool did,
            # because the yields come after the send. The action ran (the
            # story was chosen, the card built): the page gets it now; the
            # model never will. The receive loop rejoins; with REPLY_STALL_S
            # on, the guard asks her question again on the new socket
            # (`_stall_rotated`), and that answer calls the tool again.
            logger.warning("the line dropped under %d tool result(s) — shown on the page, "
                           "not delivered to the model", len(kept))
            self._watch_after_tool()

        delivered = set()
        for index, (_cid, name, result) in kept:
            delivered.add(index)
            if name == "present_story" and isinstance(result, dict) and result.get("ok"):
                self._hold_story(result)
                if not (lost or rotated):
                    bare = self._story_with_voice(name, result, announced.get(index))
                    if bare is not None:
                        # the call's own result now (its tool rows, its call id), the picture with her first word
                        yield _with_call_id(ProviderEvent(kind="tool_result", text=name, data=bare),
                                            announced.get(index))
                        continue
            elif isinstance(result, dict) and _puts_its_own_picture(name, result):
                gate = getattr(self, "_noise_gate", None)
                if gate is not None:
                    gate.drop_picture("replaced")    # a card she asked for after the story is this answer's last picture
            yield _with_call_id(ProviderEvent(kind="tool_result", text=name, data=result),
                                announced.get(index))
        for index in announced:
            if index not in delivered and _tracking_tools():
                yield self._dropped(calls[index][1], announced[index])

    def _hold_story(self, result: dict) -> None:
        """The ceremony's off-script story (app/ceremony_stories.py): its picture goes out with the reply that tells it --
        held until the server has decided his words are no line of the script, gone with a reply that is dropped."""
        try:
            from app import ceremony_stories

            gate = getattr(self, "_noise_gate", None)
            if gate is None or result.get("screen") or not ceremony_stories.in_ceremony():
                return                                   # (anywhere else the result itself carries the story to the page)
            data = ceremony_stories.picture_event(result.get("topic"))
            if data is not None:
                gate.hold_picture(ProviderEvent(kind="story_picture", data=data))
        except Exception:                                # noqa: BLE001 -- her words, never the picture
            logger.exception("an off-script story's picture")

    def _story_with_voice(self, name: str, result: dict, call_id) -> dict | None:
        """present_story's picture goes up with her first word of the reply that tells it (owner 30 Nov, the Event
        app: "บางทีขึ้นแต่ภาพแต่ไม่มีเสียง"). Robot log 30 Nov: 6 of 22 stories on the face were never voiced -- in 5 a
        voice opened 0-3 s after the result and Gemini answered it instead, the story standing silent 3-10 s until
        her next sound took it down; in 1 she said nothing for 8 s. Every voiced one went up 0-2 s before her
        first audio. The whole result is held in the reply gate (NoiseReplyGate.hold_picture: out right before
        her first played event; dropped with a reply that is cut, dropped, overtaken by a voice or a server turn,
        or PICTURE_HOLD_S late -- a `story_unvoiced` row). What goes now is the result without its picture: the
        session's tool rows and call id, nothing for the face or the hall to draw (face_mirror.view passes a story
        only with `screen` and `story`). The session then gets the same call's result a second time, whole, and
        draws it as today. None = shown now, as before (no gate, or not a story the face draws)."""
        gate = getattr(self, "_noise_gate", None)
        if gate is None or result.get("screen") != "story" or not isinstance(result.get("story"), dict):
            return None                                  # (the ceremony's off-script story: `_hold_story` above)
        gate.hold_picture(_with_call_id(ProviderEvent(kind="tool_result", text=name, data=result), call_id))
        return {k: v for k, v in result.items() if k not in ("screen", "story")}

    def _local_call_id(self) -> str:
        self._local_call_serial = getattr(self, "_local_call_serial", 0) + 1
        return "local-%d" % self._local_call_serial

    @staticmethod
    def _dropped(name: str, call_id: str) -> ProviderEvent:
        """A call that was announced and will never have a result here."""
        return _with_call_id(ProviderEvent(kind="tool_dropped", text=name,
                                           data={"call_id": call_id}), call_id)

    def _ack(self, event: ProviderEvent) -> list:
        gate = getattr(self, "_ack_gate", None)
        return [event] if gate is None else gate.push(event)

    def _gated(self, event: ProviderEvent) -> list:
        """Her output through the noise gate, then the bare-"ค่ะ" gate."""
        gate = getattr(self, "_noise_gate", None)
        passed = [event] if gate is None else gate.push(event)
        return [out for kept in passed for out in self._ack(kept)]

    async def _follow_settle(self) -> None:
        """turn_complete reached while her reply is held for follow's decision about the host's words (answer-all
        mode, app/ceremony_follow.py): wait for the decision (a match drops the reply, no match releases it),
        bounded -- the whole cost of the hold to an unmatched answer. Nothing when no reply is held."""
        gate = getattr(self, "_noise_gate", None)
        if gate is None or not gate.follow_waiting():
            return
        began = time.monotonic()
        while gate.follow_waiting() and time.monotonic() - began < FOLLOW_SETTLE_MAX_S and not self._closing:
            await asyncio.sleep(0.05)
        waited = round(time.monotonic() - began, 2)
        try:
            from app import turnlog

            turnlog.record("follow_reply_hold", waited_s=waited, still=bool(gate.follow_waiting()))
        except Exception:                                  # pragma: no cover - belt
            pass

    def _noise_reset(self) -> None:
        gate = getattr(self, "_noise_gate", None)
        if gate is not None:
            gate.reset()

    def _note_held_cut(self) -> None:
        """A row when her reply is cut before a word of it was played (NoiseReplyGate held it: a ceremony decision
        pending, a drop being decided). 28 Nov the cut held replies left no trace -- an answered-and-lost question
        looked exactly like a question Gemini never answered. Numbers only. Never raises."""
        gate = getattr(self, "_noise_gate", None)
        try:
            cut = gate.held_unplayed() if gate is not None else None
            if cut is not None:
                from app import turnlog

                turnlog.record("reply_cut_unplayed", **cut)
        except Exception:                                  # pragma: no cover - belt
            logger.debug("could not note a cut held reply", exc_info=True)

    def _noise_close(self) -> list:
        """turn_complete: what the noise gate still owes (on through the "ค่ะ"
        gate), and a row when a reply to noise was not played."""
        gate = getattr(self, "_noise_gate", None)
        if gate is None:
            return []
        owed, dropped = gate.close()
        if dropped is not None:
            if dropped.get("why") == "walking":
                logger.info("a reply during a walk was not played (WALK_QUIET)")
            elif dropped.get("why") in ("clip", "not_named", "cue_only", "cue_matched", "recited_line", "act_claim"):
                logger.info("a reply during the ceremony was not played (%s%s)", dropped.get("why"),
                            " " + dropped["cue"] if dropped.get("cue") else "")
            elif dropped.get("why") == "refusal":
                logger.info("an off-topic refusal to talk that was not hers was not played "
                            "(NOISE_REPLY_DROP_REFUSALS, rms=%s)", dropped.get("rms"))
            elif dropped.get("why") == "fragment_refusal":
                logger.info("an off-topic refusal to a fragment nobody asked her was not played "
                            "(NOISE_REPLY_FRAGMENT_LETTERS, rms=%s, %d letters heard)",
                            dropped.get("rms"), dropped.get("letters", 0))
            elif dropped.get("why") == "not_caught":
                logger.info("her 'didn't catch that' to quiet words was not played "
                            "(NOISE_REPLY_DROP_NOT_CAUGHT, rms=%s)", dropped.get("rms"))
            else:
                logger.info("a reply to a sound nobody made out was not played "
                            "(NOISE_REPLY_NEAR_RMS, rms=%s, %d letters heard)",
                            dropped.get("rms"), dropped.get("letters", 0))
            try:
                from app import turnlog

                # (`cue`: the line a recital / an act claim was of -- CEREMONY_DROP_RECITAL / _ACT_CLAIM; an id only)
                extra = {"cue": dropped["cue"]} if dropped.get("cue") else {}
                turnlog.record("noise_reply_dropped", rms=dropped.get("rms"),
                               letters=dropped.get("letters"), why=dropped.get("why"), **extra)
            except Exception:                              # pragma: no cover - belt
                pass
        return [out for kept in owed for out in self._ack(kept)]

    def _ack_reset(self) -> None:
        gate = getattr(self, "_ack_gate", None)
        if gate is not None:
            gate.reset()

    def _ack_close(self) -> list:
        """turn_complete: what the gate still owes the page, and a row when a
        bare "ค่ะ" was dropped (how often she answered talk not meant for her)."""
        gate = getattr(self, "_ack_gate", None)
        if gate is None:
            return []
        owed, dropped = gate.close()
        if dropped:
            logger.info("a bare acknowledgement was not played (SILENCE_BARE_ACK)")
            try:
                from app import turnlog

                turnlog.record("bare_ack_dropped")
            except Exception:                              # pragma: no cover - belt
                pass
        return owed

    # ---- a recorded line as her reply (the ceremony cues, app/event_cues.py) ----
    #
    # Owner 6 Nov: staff press a cue and Emma says its approved line word for word.
    # With a recording of her own live voice (app/event_voice.py) nothing is left
    # to a model: the line goes out here as if it were her reply -- the words
    # interleaved with the audio, then turn_complete -- through the same reply
    # gates a server text turn's reply goes through (`text_turn` first), while
    # the model's own output is held off the speaker (`_receive_events`).

    plays_recorded = True

    def _recording_now(self) -> dict | None:
        """The recorded line's hold while it is up. One past its bound is over:
        a hold nobody lowered must not leave a mute robot."""
        rec = getattr(self, "_recorded", None)
        if rec is not None and time.monotonic() >= rec["until"]:
            if self._recorded is rec and not rec.get("pushing"):
                rec["report"].setdefault("why", "hold_lapsed")     # honest: nobody replaced it
                self._recorded = None
            return None
        return rec

    def refresh_recorded(self, report: dict) -> bool:
        """The caller is still waiting to start this line (her voice, the lock):
        the hold stays up until the line starts -- bounded again from now, so a
        caller that died lets it lapse. False = that hold is gone."""
        rec = self._recording_now()              # a hold past its bound is over: not revived
        if rec is None or rec["report"] is not report or rec["cut"]:
            report.setdefault("why", "hold_lapsed" if rec is None and getattr(self, "_recorded", None) is None
                              else "replaced")
            return False
        rec["until"] = max(rec["until"], time.monotonic() + rec["seconds"] + RECORDED_HOLD_SLACK_S)
        return True

    def tools_pending(self) -> bool:
        """A tool call is running: its result would reach the face mid-line."""
        return bool(getattr(self, "_pending_tool_ids", None))

    def mark_named(self, at: float) -> None:
        gate = getattr(self, "_noise_gate", None)
        if gate is not None:
            gate.mark_named(at)

    def _paced(self, data: bytes) -> bytes:
        """Her live voice at VOICE_PACE (app/voice_pace.py), stretched here -- before the reply
        gates, the transcript budget and the session -- so every clock that counts her bytes
        counts what the room hears. 1.0 (the default) = `data` itself, untouched. One stream per
        turn: a turn's end flushes it (`_pace_flush`), an interruption drops it (`_pace_reset`),
        and a new session, a pace changed, or one unfed for STALE_S starts a fresh one (a turn
        whose end never reached here leaves nothing of itself in front of the next answer).
        b"" while the stream is still taking in the head of a piece (voice_pace.HELD_BACK).
        A stream that cannot be made or fed = her voice as it came for the rest of the call,
        never an exception into the receive loop (that is read as the link dropping)."""
        at = voice_pace.pace()
        if at == 1.0 or getattr(self, "_pace_failed", False):
            self._pace_stream = None
            return data
        now = time.monotonic()
        try:
            stream = getattr(self, "_pace_stream", None)
            if stream is None or stream.pace != at or getattr(self, "_pace_session", None) is not self._session:
                # (a stream of another session: a rejoin cut that turn -- its tail is not hers to play now)
                stream = self._pace_stream = voice_pace.Stream(at)
                self._pace_session = self._session
            out = stream.feed(data)
        except Exception:                                  # noqa: BLE001 -- her voice as it came, never none
            logger.exception("VOICE_PACE: her voice could not be paced -- as it came for this call")
            self._pace_failed = True
            self._pace_stream = None
            return data
        self._pace_fed_at = now
        self._pace_sent(len(out), now)
        self._pace_watch_start()
        return out

    def _pace_sent(self, nbytes: int, now: float) -> None:
        """When the page will have played all of her paced voice sent, by its bytes (the
        session's `_play_until` counts the same way)."""
        if nbytes:
            self._pace_out_until = (max(getattr(self, "_pace_out_until", 0.0), now)
                                    + nbytes / 2 / self.output_sample_rate)

    def _pace_flush(self) -> bytes:
        """The turn ended: the rest of its stretched voice (b"" when nothing was stretched)."""
        stream = getattr(self, "_pace_stream", None)
        self._pace_stream = None
        if stream is None:
            return b""
        try:
            return stream.flush()
        except Exception:                                  # noqa: BLE001
            logger.exception("VOICE_PACE: the end of her voice could not be paced")
            self._pace_failed = True
            return b""

    def _pace_reset(self) -> None:
        """The turn was cut (or held under a recorded line): what the stream held is dropped."""
        self._pace_stream = None

    def _pace_events(self, tail: bytes) -> list:
        """A stream's tail as her output: through the transcript budget and the reply gates
        (BareAckGate / NoiseReplyGate decide it with the rest of her turn -- it must reach them
        BEFORE their close at turn_complete, or it is judged as the next turn's head)."""
        if not tail:
            return []
        self._pace_sent(len(tail), time.monotonic())
        out: list = []
        self._out_budget.add_audio(len(tail))
        released = self._out_budget.release()
        if released:
            self._remember("emma", released)
            out.extend(self._picture_first(self._gated(ProviderEvent(kind="assistant_transcript", text=released))))
        out.extend(self._picture_first(self._gated(ProviderEvent(kind="audio", audio=tail))))
        return out

    def _pace_drain(self) -> list:
        """Her audio paused with no turn end (a tool call, a gap): the tail out now, as events --
        or dropped when her output is held (a recorded line up, a held turn: never played)."""
        if getattr(self, "_pace_stream", None) is None:
            return []
        if getattr(self, "_model_held_at", None) is not None or self._recording_now() is not None:
            self._pace_reset()
            return []
        return self._pace_events(self._pace_flush())

    def _pace_watch_start(self) -> None:
        task = getattr(self, "_pace_watcher", None)
        if task is not None and not task.done():
            return
        try:
            self._pace_watcher = asyncio.get_running_loop().create_task(self._pace_watch())
        except RuntimeError:                               # no loop (a direct call): no pause to watch
            self._pace_watcher = None

    async def _pace_watch(self) -> None:
        """A pause in her live audio with no turn end (2 of 15 tool calls on 3.8 come with no
        turn_complete before them; the model or the link slow): the stream's held-back tail
        goes out once nothing new came for voice_pace.GAP_S and the page is DRY_LEAD_S from
        having played all of her voice sent -- on time, not glued late to the next words, and
        never mid-voice (a split while her voice is still queued clicks). Put straight on the
        session's queue: nothing is awaited between the flush and the put, so nothing of the
        receive loop can come between them."""
        try:
            while not self._closing and getattr(self, "_pace_stream", None) is not None:
                now = time.monotonic()
                due = max(getattr(self, "_pace_fed_at", 0.0) + voice_pace.GAP_S,
                          getattr(self, "_pace_out_until", 0.0) - voice_pace.DRY_LEAD_S)
                if now < due:
                    await asyncio.sleep(due - now)
                    continue
                for event in self._pace_drain():
                    self._event_queue.put_nowait(event)
                return
        except asyncio.QueueFull:
            logger.warning("VOICE_PACE: the end of a paused voice found the queue full -- dropped")
        except asyncio.CancelledError:
            raise
        except Exception:                                  # noqa: BLE001 -- a watch, not the call
            logger.exception("VOICE_PACE: the pause watch failed")

    def _note_held(self, *, audio_bytes: int = 0, chars: int = 0) -> None:
        held = getattr(self, "_held_out", None) or {"audio_bytes": 0, "chars": 0}
        held["audio_bytes"] += audio_bytes
        held["chars"] += chars
        self._held_out = held
        rec = getattr(self, "_recorded", None)
        if rec is not None and audio_bytes:
            report = rec["report"]
            report["model_held_ms"] = report.get("model_held_ms", 0) + round(
                audio_bytes / 2 / self.output_sample_rate * 1000)

    def model_streaming(self) -> bool:
        """A model turn is coming in right now (output, no end yet). Bounded like
        the hold: a turn whose end never came is not streaming for ever."""
        at = getattr(self, "_model_out_at", None)
        return at is not None and time.monotonic() - at < RECORDED_HELD_GAP_S

    def _end_model_turn(self) -> None:
        """A model turn ended (turn_complete or interrupted): the next one is
        judged afresh, and what a held one lost is logged -- a count, no words."""
        held = getattr(self, "_held_out", None)
        if getattr(self, "_model_held_at", None) is not None and held and (held["audio_bytes"] or held["chars"]):
            ms = round(held["audio_bytes"] / 2 / self.output_sample_rate * 1000)
            logger.info("the model's own turn under a recorded line was not played "
                        "(%d ms of audio, %d chars)", ms, held["chars"])
            try:
                from app import turnlog

                turnlog.record("event_cue_model_held", audio_ms=ms, chars=held["chars"])
            except Exception:                              # pragma: no cover - belt
                pass
        self._held_out = {"audio_bytes": 0, "chars": 0}
        self._model_held_at = None
        self._model_out_at = None

    def unquote_next_reply(self, on: bool = True) -> None:
        """Her next reply reads a cue line quoted in « » (`event_script.READ_RULE`,
        app/event_cues.py read mode): the output transcript may carry the marks,
        and that text is the caption bubble on the robot. Only that turn -- the
        marks are taken out where her transcript enters the stream (`_unquoted`),
        so the bubble, the turn log, the talk language and the cue's own score
        all see the line as said; bounded, for a reply that never comes. `on=False`:
        that turn is over (or its text never went out)."""
        self._unquote_until = time.monotonic() + UNQUOTE_MAX_S if on else None

    def _reads_a_line(self, text: str) -> bool:
        """This text turn has her say a script line herself: a cue read live (event_cues arms `unquote_next_reply`
        right before it sends) or card 2's nudge to give the cue's line (ceremony_follow.NUDGE_TEXT). The reply gate's
        recital check leaves the turn after it alone (NoiseReplyGate.text_turn `read`). Never raises."""
        until = getattr(self, "_unquote_until", None)
        if until is not None and time.monotonic() <= until:
            return True
        try:
            from app import ceremony_follow

            mark = ceremony_follow.NUDGE_TEXT.split("]", 1)[0]
            return (text or "").lstrip().startswith(mark)
        except Exception:                                # noqa: BLE001
            return False

    def _unquoted(self, text: str) -> str:
        until = getattr(self, "_unquote_until", None)
        if not text or until is None:
            return text
        if time.monotonic() > until:
            self._unquote_until = None
            return text
        return text.replace("«", "").replace("»", "")

    def _cue_answered(self) -> None:
        """The recorded line answers whatever was waiting for an answer: the
        reply watchdog must not chase the host's question past it -- its nudge
        would get the model's own second answer, after the approved one."""
        if getattr(self, "_stall_stage", None):
            self._stall_log("answered")
        self._stall_wait = None
        self._stall_after_tool = False
        self._stall_text_turn = False
        self._answer_open = self._answer_owed = None
        self._note_wait = None

    def _defer_text(self, text: str, tap: bool) -> None:
        """A text turn (a tap on the face: a topic, a story picture, a room card,
        the language menu) while a recorded line is up: sent when the line is
        over, bounded. Sent now, the model's answer would begin under the line and
        be held to its end -- the guest would get nothing, and the watchdog would
        count the held output as the answer. A watched tap is watched again from
        the moment it really goes out (paused here: its guard must not nudge the
        model mid-line either)."""
        if tap:
            self._stall_wait = None              # the tap's guard stops; re-armed on sending
        from app import turnlog

        turnlog.record("event_cue_text_deferred", tap=tap)

        async def later() -> None:
            started = time.monotonic()
            while (self._recording_now() is not None and not self._closing
                   and time.monotonic() - started < RECORDED_TEXT_WAIT_S):
                await asyncio.sleep(0.1)
            if self._closing:
                return
            turnlog.record("event_cue_text_sent", tap=tap, waited_s=round(time.monotonic() - started, 1))
            if tap:
                self.watch_text_turn(text)
            try:
                await self.send_text(text, _deferred=True)
            except Exception:                      # noqa: BLE001 -- a tap never ends a call
                logger.exception("a text held for a recorded line could not be sent")

        task = asyncio.create_task(later())
        tasks = getattr(self, "_deferred_texts", None)
        if tasks is None:
            tasks = self._deferred_texts = set()
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    shows_pictures = True

    def play_recorded(self, text: str, pcm: bytes, *, lang: str = "th",
                      wait_tools: bool = False, interrupt_first: bool = False,
                      report: dict | None = None, picture: dict | None = None):
        """Her recorded line as her reply. NOT an `async def` on purpose: the
        hold on the model's own output goes up here, at the call -- a cue the
        model asked for inside a tool call is covered before that call's result
        can come back with the model's answer to it. Returns the coroutine that
        plays the line (True = the whole line went out).

        `wait_tools`: start after the running tool batch's results went back.
        `interrupt_first`: her old reply is still audible (the caller's wait ran
        out) -- stop it on the page first, as a barge-in would.
        `picture`: a story to put up with the line (a `story_picture` event's
        data), right before its first word -- see `_play_recorded`.
        `report` (filled in): seconds, first_at, sent_s, cut, partial, closed, why,
        model_held_ms, purged_ms, picture."""
        report = {} if report is None else report
        pcm = bytes(pcm or b"")
        pcm = pcm[:len(pcm) // 2 * 2]
        text = " ".join((text or "").split())
        if not text or not pcm or self._closing:
            report["why"] = "closing" if self._closing else "nothing"
            return _done(False)
        seconds = len(pcm) / 2 / self.output_sample_rate
        # a read cue's picture waiting for the model's next words: this line is the
        # next answer now, and the model's output under it is held -- never shown
        self._picture_pending = None
        self._bound_picture = None
        old = getattr(self, "_recorded", None)
        if old is not None:
            old["cut"] = True                    # one line at a time: the newer one goes
            old["report"].setdefault("why", "replaced")
        rec = {"until": time.monotonic() + seconds + RECORDED_HOLD_SLACK_S
               + (RECORDED_TOOL_WAIT_S if wait_tools else 0.0),
               "seconds": seconds, "cut": False, "pushing": False,
               "tools_at": getattr(self, "_tool_rounds", 0), "report": report}
        report["seconds"] = round(seconds, 2)
        self._recorded = rec
        return self._play_recorded(rec, text, pcm, wait_tools, interrupt_first,
                                   dict(picture) if isinstance(picture, dict) else None)

    def end_recorded(self, report: dict | None = None) -> None:
        rec = getattr(self, "_recorded", None)
        if rec is None or (report is not None and rec["report"] is not report):
            return
        rec["cut"] = True
        rec["report"].setdefault("why", "ended")
        if not rec.get("pushing"):
            self._recorded = None

    #: `queue_picture(bound=...)` is understood (app/scene_pictures.py asks before it puts a scene line's story up).
    binds_pictures = True

    def queue_picture(self, picture: dict, *, bound: str | None = None) -> bool:
        """The picture of a cue the model reads (app/event_cues.py read mode),
        called right after its text was sent. It goes out RIGHT AHEAD OF HER
        READING's first words (`_picture_first`, in `_receive_events`), as a
        recorded line's goes ahead of its first word -- not into the queue at the
        send. Review 7 Nov (A5): queued at the send it went ahead of Gemini's late
        `interrupted` for the turn the text landed on, and on the page that
        `interrupted` (stopPlayback -> storyHook('settle')) jumped the map to its
        end before she said a word. Whatever is already on its way (an old reply's
        tail, its `interrupted`) reaches the page first.
        Refused when that reply is not the next thing out: a recorded line is up
        (the text was deferred behind it, and its own first word would take the
        picture), no socket or one a send just found closed (the text went
        nowhere: `send_text` notes it and returns), the call closing.
        `{"clear": True}`: the line's picture comes down -- or, never out yet, it
        is simply not put up (a clear for it would take down whatever WAS up).

        `bound` (a token: an Event scene line's story, app/scene_pictures.py -- review 29 Nov): the picture belongs
        to the reply to THIS text and to nothing else. A read cue's waits up to PICTURE_PENDING_S for "her next
        output", which under a guest's talk is not this line's: a guest who spoke before her first word got the
        story ahead of HIS answer, a guest's tool call (3.8 ends the turn before calling) carried it over his
        present_story, and an empty reply left it for whatever she said next. Bound, it is dropped (`_bound_drop`)
        on the guest's voice (local VAD start, his transcript), on an `interrupted`, on a tool call, and at the end
        of a turn that never carried it; it waits BOUND_PICTURE_S at most; and once out, a turn that ends with no
        voice takes it back down (a clear) -- so does `take_back_picture(token)` (the caller's own READ_START_S)."""
        if isinstance(picture, dict) and picture.get("clear") is True:
            pending, self._picture_pending = getattr(self, "_picture_pending", None), None
            self._bound_picture = None
            if pending is not None:
                return True
            try:
                self._event_queue.put_nowait(ProviderEvent(kind="story_picture", data=dict(picture)))
            except asyncio.QueueFull:
                return False
            return True
        session = self._session
        if (self._closing or session is None or getattr(self, "_closed_noted", None) is session
                or self._recording_now() is not None):
            return False
        now = time.monotonic()
        self._picture_pending = {"data": dict(picture), "bound": bound,
                                 "until": now + (BOUND_PICTURE_S if bound else PICTURE_PENDING_S)}
        # (a picture queued after it -- bound or not -- is the next reply's: the older one is no longer tracked)
        self._bound_picture = ({"token": str(bound), "state": "pending", "voiced": False, "done": False}
                               if bound else None)
        return True

    def _bound_drop(self, why: str) -> None:
        """A bound picture still waiting for her first output is not hers to carry any more (`queue_picture`)."""
        pending = getattr(self, "_picture_pending", None)
        bound = getattr(self, "_bound_picture", None)
        if why == "interrupted" and bound is not None and bound["state"] == "shown":
            bound["done"] = True                     # her line was cut: what comes next is another turn's
        if pending is None or not pending.get("bound"):
            return
        self._picture_pending = None
        self._bound_picture = None
        from app import turnlog

        turnlog.record("scene_picture_dropped", cue=str(pending["data"].get("cue") or "")[:48], why=why)

    def _bound_voiced(self) -> None:
        bound = getattr(self, "_bound_picture", None)
        if bound is not None and bound["state"] == "shown":
            bound["voiced"] = True

    def _bound_turn_end(self) -> list:
        """Her turn ended: a bound picture it never carried is dropped; one it carried with no voice comes down
        (a clear) -- an empty reply must not leave the story standing. Carried with her voice: it stays up, as
        any answer's picture does, and the next turn's output ends its tracking (`_picture_first`)."""
        bound = getattr(self, "_bound_picture", None)
        if bound is None:
            return []
        if bound["state"] == "pending":
            self._bound_drop("no_reply")
            return []
        if not bound["voiced"]:
            self._bound_picture = None
            from app import turnlog

            turnlog.record("scene_picture_dropped", cue="", why="no_voice")
            return [ProviderEvent(kind="story_picture", data={"clear": True})]
        bound["done"] = True
        return []

    def take_back_picture(self, token: str) -> str | None:
        """The caller's take-back (app/scene_pictures.py, READ_START_S after the line went out), for ITS picture
        only: still waiting = dropped; out with no voice yet = a clear goes to the page. What happened, or None."""
        bound = getattr(self, "_bound_picture", None)
        if bound is None or bound["token"] != str(token):
            return None
        if bound["state"] == "pending":
            self._bound_drop("no_voice_in_time")
            return "dropped"
        if not bound["voiced"]:
            self._bound_picture = None
            try:
                self._event_queue.put_nowait(ProviderEvent(kind="story_picture", data={"clear": True}))
            except asyncio.QueueFull:
                return None
            return "cleared"
        return None

    def scene_picture_up(self) -> bool:
        """A bound (scene line's) picture is waiting for, or up with, the answer under way or just ended -- the red
        stop takes it down with that answer (app/event_cues.py `cut`)."""
        return getattr(self, "_bound_picture", None) is not None

    def _picture_first(self, out: list) -> list:
        """Her output about to go to the session: a read cue's picture waiting for her
        first words goes right ahead of them (`queue_picture`) -- after any
        `interrupted` that came first. Bounded: a reading that never came does not
        leave it to a later answer."""
        pending = getattr(self, "_picture_pending", None)
        if pending is None or not out:
            bound = getattr(self, "_bound_picture", None)
            if out and bound is not None and bound["done"]:
                self._bound_picture = None           # a later turn's output: the scene line's answer is over
            return out
        self._picture_pending = None
        if time.monotonic() > pending["until"]:
            if pending.get("bound"):
                self._bound_picture = None
            return out
        bound = getattr(self, "_bound_picture", None)
        if pending.get("bound") and bound is not None:
            bound["state"] = "shown"
        return [ProviderEvent(kind="story_picture", data=pending["data"]), *out]

    def stop_line(self, *, hold_model: bool = False, clear: bool = False) -> dict:
        """Staff stopped the ceremony line being said (app/event_cues.py `cut`: a
        wrong line, the arm's emergency). All at once, nothing awaited:
        * a recorded line is fed no further -- its loop sees `cut` as at a barge-in,
          sends its own `interrupted` + `turn_complete` and lowers the hold; a hold
          whose line had not started is lowered here;
        * her audio and words queued for the session and not handed over yet are
          dropped (`_purge_queued_model_output`, as a line's start does);
        * a turn the model is generating -- a line it reads (`hold_model`), or any
          turn streaming now -- is held off the speaker to its end, as one under a
          recorded line is: the server cannot be made to stop it without a turn of
          ours (that turn would get an answer), so it runs on, unheard, and the
          model's context keeps it whole;
        * an `interrupted` stops what the page already scheduled (voice-preview.html
          stopPlayback, the TV's copy too) -- it goes ahead of anything the loop
          still pushes, which its own `interrupted` then stops;
        * `clear`: the line's picture comes down (a `story_picture` {"clear": True}).
        What it did, by key."""
        out: dict = {}
        now = time.monotonic()
        # a read line's picture still waiting for her first word never goes up -- and
        # a clear for it would take down whatever WAS up instead
        self._bound_picture = None                 # (the stop says what becomes of it, below)
        if getattr(self, "_picture_pending", None) is not None:
            self._picture_pending = None
            clear = False
            out["picture_dropped"] = True
        rec = getattr(self, "_recorded", None)
        pushing = rec is not None and bool(rec.get("pushing"))
        if rec is not None:
            rec["cut"] = True
            rec["report"].setdefault("why", "stopped")
            out["recorded"] = True
            if not pushing:
                self._recorded = None
        if hold_model or self.model_streaming():
            self._model_held_at = now
            out["held"] = True
        self._unquote_until = None
        purged = self._purge_queued_model_output()
        if purged:
            out["purged_ms"] = round(purged / 2 / self.output_sample_rate * 1000)
        if not pushing:
            # what the reply gates still hold is the stopped turn's (a pushing line's
            # loop resets them itself when it sees the cut)
            self._noise_reset()
            self._ack_reset()
        stops = [ProviderEvent(kind="interrupted")]
        if clear:
            stops.append(ProviderEvent(kind="story_picture", data={"clear": True}))
        for event in stops:
            try:
                self._event_queue.put_nowait(event)
            except asyncio.QueueFull:              # nobody is reading this call: nothing plays either
                break
            out["cleared" if event.kind == "story_picture" else "interrupted"] = True
        return out

    def tap_output(self, fn):
        taps = self._output_taps

        def untap() -> None:
            try:
                taps.remove(fn)
            except ValueError:
                pass

        taps.append(fn)
        return untap

    async def _put_own(self, event: ProviderEvent) -> bool:
        """Onto the session's queue -- bounded: a call that ended mid-line has
        nobody reading it, and the cue holding the announcement lock must not
        sit on a full queue forever."""
        if self._closing:
            return False
        try:
            await asyncio.wait_for(self._event_queue.put(event), RECORDED_PUT_WAIT_S)
        except asyncio.TimeoutError:
            logger.warning("a recorded line could not reach the page (nobody reading) -- stopped")
            return False
        return True

    async def _push_own(self, event: ProviderEvent) -> bool:
        """One piece of the line through the reply gates, as a server text
        turn's reply goes (`_gated`)."""
        for out in self._gated(event):
            if not await self._put_own(out):
                return False
        return True

    def _purge_queued_model_output(self) -> int:
        """The model's audio and words already queued for the session but not yet
        handed to it: the hold, reaching back into the queue -- a fragment of a
        live answer must not play glued in front of the line. Everything else
        queued (the guest's words, tool events, turn ends) keeps its order.
        Bytes of audio dropped."""
        queue = self._event_queue
        kept, dropped = [], 0
        while not queue.empty():
            event = queue.get_nowait()
            if event is not None and event.kind in ("audio", "assistant_transcript"):
                dropped += len(event.audio or b"")
                continue
            kept.append(event)
        for event in kept:
            queue.put_nowait(event)              # fewer than were taken out: always fits
        return dropped

    def _close_line_now(self, report: dict) -> None:
        """The line's own turn end, without waiting (a cancelled or failed push):
        the page and the session must not be left inside a turn of hers."""
        for kind in ("interrupted", "turn_complete"):
            try:
                self._event_queue.put_nowait(ProviderEvent(kind=kind))
            except (asyncio.QueueFull, RuntimeError):
                return
        report["closed"] = True

    async def _play_recorded(self, rec: dict, text: str, pcm: bytes,
                             wait_tools: bool, interrupt_first: bool,
                             picture: dict | None = None) -> bool:
        report = rec["report"]
        try:
            if wait_tools:
                deadline = time.monotonic() + RECORDED_TOOL_WAIT_S
                while (getattr(self, "_tool_rounds", 0) == rec["tools_at"] and time.monotonic() < deadline
                       and self._recording_now() is rec and not self._closing):
                    await asyncio.sleep(0.05)
            if self._recording_now() is not rec or self._closing or rec["cut"]:
                report.setdefault("why", "closing" if self._closing else "replaced")
                return False
            try:
                quiet = _walk_quiet()
            except Exception:                    # noqa: BLE001 -- a probe that fails is "not quiet"
                quiet = False
            if quiet:
                # the reply gate drops a text turn's reply now (a clip, a test
                # walk): it would drop this too, so nothing goes out -- and the
                # caller is told, never "said"
                report["why"] = "quiet_" + (quiet if isinstance(quiet, str) else "walking")
                return False
            # Her reply begins, as a server text turn's would: the model's turn
            # (if one was streaming) is cut from the gates and from the queue,
            # the noise gate is told the server spoke (a ceremony's "only her
            # name" and NOISE_REPLY's "quiet unclear sound" never judge it), the
            # watchdog stops waiting.
            purged = self._purge_queued_model_output()
            if purged:
                report["purged_ms"] = round(purged / 2 / self.output_sample_rate * 1000)
                interrupt_first = True           # its start may be on the page already
            self._out_filter.reset()
            self._out_spacing.reset()
            self._out_budget.reset()
            self._ack_reset()
            self._noise_reset()
            gate = getattr(self, "_noise_gate", None)
            if gate is not None:
                gate.text_turn(recorded=True)        # (the next voice is somebody's own words: NoiseReplyGate.segment)
            self._cue_answered()
            self._replied_since_end = True
            self._talk.emma(text)
            self._remember("emma", text)
            rec["pushing"] = True
            ok = True
            if interrupt_first:
                ok = await self._put_own(ProviderEvent(kind="interrupted"))
            if ok and picture is not None and not rec["cut"]:
                # (not after a stop: `stop_line`'s clear is already queued, and a
                # picture behind it would stand there with no line -- review 7 Nov, A4)
                report["picture"] = True        # on its way: a stop from here takes it down
                # The line's picture (a cue pressed with a story, app/event_cues.py
                # `show`): AFTER the `interrupted` above -- on the page it stops the
                # old reply and settles whatever story is up, a story drawn before
                # it would jump to its end -- and BEFORE the first word: the page
                # clears an answer's stage at its first sound unless something of
                # that answer staged it already (voice-preview.html answerStaged),
                # and the story's clock hears the line from its first word. Ours,
                # past the reply gates: never held, never judged as her reply.
                ok = await self._put_own(ProviderEvent(kind="story_picture", data=picture))
                report["picture"] = ok
            rate = self.output_sample_rate
            size = max(2, int(rate * RECORDED_CHUNK_S) * 2)
            chunks = [pcm[i:i + size] for i in range(0, len(pcm), size)]
            # word-sized pieces, interleaved with the audio the way a live reply
            # streams them (the offline provider's `_speak`): the bubble and the
            # caption follow the voice instead of running a line ahead of it
            pieces = re.findall(r"\S+\s*", text)
            started = time.monotonic()
            sent = 0.0
            k = 0
            for i, chunk in enumerate(chunks):
                if not ok or rec["cut"] or self._recorded is not rec or self._closing:
                    break
                while ok and k < len(pieces) and k * len(chunks) // len(pieces) <= i:
                    ok = await self._push_own(ProviderEvent(kind="assistant_transcript", text=pieces[k]))
                    k += 1
                ok = ok and await self._push_own(ProviderEvent(kind="audio", audio=chunk))
                if not ok:
                    break
                if i == 0:
                    report["first_at"] = time.monotonic()
                sent += len(chunk) / 2 / rate
                ahead = started + sent - RECORDED_LEAD_S - time.monotonic()
                if ahead > 0:
                    await asyncio.sleep(ahead)
            report["sent_s"] = round(sent, 2)
            if not ok:
                # the page stopped taking it (nobody reading, or the call closing):
                # what went out is a fragment -- said so, never "ok, cut"
                report["why"] = "closing" if self._closing else "put_timeout"
                report["partial"] = "first_at" in report
                self._noise_reset()
                self._ack_reset()
                self._close_line_now(report)
                return False
            cut = bool(rec["cut"]) or self._recorded is not rec
            if cut:
                report["cut"] = True
                report.setdefault("why", "barge_in")
                # what the gates hold is the cut line's; the page drops its queue
                self._noise_reset()
                self._ack_reset()
                ok = await self._put_own(ProviderEvent(kind="interrupted"))
            else:
                while ok and k < len(pieces):
                    ok = await self._push_own(ProviderEvent(kind="assistant_transcript", text=pieces[k]))
                    k += 1
                for event in [*self._noise_close(), *self._ack_close()]:
                    ok = ok and await self._put_own(event)
            if ok and await self._put_own(ProviderEvent(kind="turn_complete")):
                report["closed"] = True
            else:
                report["why"] = report.get("why") if cut else "put_timeout"
                report["partial"] = True
                self._close_line_now(report)
                return False
            return not cut
        finally:
            if rec["pushing"] and not report.get("closed"):
                self._close_line_now(report)    # cancelled mid-line (the call ending, a reset)
            rec["pushing"] = False
            if self._recorded is rec:
                self._recorded = None

    #: What `line_tail` hands on: a recorded line's own events (`_play_recorded`, `_close_line_now`).
    _LINE_TAIL_KINDS = ("audio", "assistant_transcript", "interrupted", "turn_complete", "story_picture")

    async def line_tail(self, limit_s: float = 90.0):
        """After `events()` has returned for good -- the call lost, its rejoins failed: the rest of a
        recorded line still being pushed (`_play_recorded`), read off the queue nobody reads any more.
        Her voice to the room needs no network, and without this the line's next put waits
        RECORDED_PUT_WAIT_S and stops it mid-sentence. Only the CEREMONY_OFFLINE_KEEP keeper asks
        (app/ceremony_offline.py), before it closes this provider; nothing else changes here.
        Ends when no line is held or being pushed and nothing is queued, at `limit_s`, or on close.
        A line asked for but not yet pushing counts (review 26 Nov: a press whose `play_recorded` ran in
        the gap before this, its task not started, found the provider closed and answered `no_call`)."""
        deadline = time.monotonic() + max(0.0, float(limit_s))
        queue = self._event_queue
        while time.monotonic() < deadline and not self._closing:
            rec = self._recording_now()                  # (a hold past its bound is over, not waited for)
            line = rec is not None and (bool(rec.get("pushing")) or not rec.get("cut"))
            if not line and queue.empty():
                return
            try:
                event = await asyncio.wait_for(queue.get(), 0.25)
            except asyncio.TimeoutError:
                continue
            if event is not None and event.kind in self._LINE_TAIL_KINDS:
                yield event

    def note_guest(self, text: str) -> None:
        """What the guest said, when it did not come through the recogniser
        (scripts/eval_live_qa.py sends its turns as text). Server-side
        instructions sent with `send_text` are not the guest and never come
        here."""
        self._talk.guest(text)

    def _with_talk_language(self, view: object) -> object:
        """A tool's result for the model with the conversation's language on it
        (TALK_LANGUAGE_NOTE). A new dict: the result itself also goes to the
        session and the turn log unchanged. Nothing added before the guest has
        said anything that tells -- the greeting is ours, not their language."""
        if not settings.talk_language_note or not isinstance(view, dict):
            return view
        note = self._talk.note()
        return view if note is None else {**view, "reply_language": note}

    def _remember(self, role: str, text: str) -> None:
        """One more piece of the conversation for FRESH_RECAP (pieces of one
        side's turn join; the list stays short)."""
        history = getattr(self, "_history", None)
        if history is None or not text or not text.strip():
            return
        if history and history[-1][0] == role:
            history[-1][1] = (history[-1][1] + text)[-RECAP_CHARS * 2:]
        else:
            history.append([role, text.strip()])
            del history[:-RECAP_TURNS * 2]

    def _input_event(self, text: str) -> ProviderEvent:
        self._talk.guest(text)
        self._remember("guest", text)
        ack = getattr(self, "_ack_gate", None)
        if ack is not None:
            ack.guest(text)                          # a bare "Alright." to his own "No, thank you." plays
        gate = getattr(self, "_noise_gate", None)
        if gate is not None:
            gate.heard(text)
        heard = getattr(self, "_stall_heard", "")
        if settings.reply_stall_s > 0 and text.strip() and getattr(self, "_stall_text_turn", False):
            # the guest's words replace an unanswered tap -- never glued onto
            # its instruction and re-sent raw (review 27 Oct, finding 4)
            self._stall_heard = text
            self._stall_text_turn = False
        elif settings.reply_stall_s > 0 and text.strip() and len(heard) < 600:
            self._stall_heard = heard + text
        if self._input_turn_id is None:
            self._input_serial += 1
            self._input_turn_id = str(self._input_serial)
        return ProviderEvent(kind="user_transcript", text=text,
                             data={"utterance_id": self._input_turn_id})

    async def _stop_event_tasks(self) -> None:
        watcher, self._pace_watcher = getattr(self, "_pace_watcher", None), None
        if watcher is not None:
            watcher.cancel()                         # (VOICE_PACE's pause watch: nobody reads the queue now)
        tasks, self._event_tasks = self._event_tasks, []
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        while not self._tool_batches.empty():
            self._tool_batches.get_nowait()
        self._pending_tool_ids.clear()
        self._cancelled_tool_ids.clear()

    async def events(self) -> AsyncIterator[ProviderEvent]:
        if self._session is None:
            return

        async def receive():
            try:
                async for event in self._receive_events():
                    await self._event_queue.put(event)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self._event_queue.put(ProviderEvent(kind="error", text=str(exc)))
            await self._event_queue.put(None)

        async def run_tools():
            while True:
                session, calls = await self._tool_batches.get()
                ids = {fc.id for fc in calls if getattr(fc, "id", None)}
                try:
                    if self._closing or session is not self._session:
                        continue
                    async for event in self._run_tool_calls(calls):
                        await self._event_queue.put(event)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception("Gemini tool response failed")
                    await self._event_queue.put(ProviderEvent(kind="error", text=str(exc)))
                    await self._event_queue.put(None)
                    return
                finally:
                    self._pending_tool_ids.difference_update(ids)
                    self._cancelled_tool_ids.difference_update(ids)
                    # the batch's results are on their way to the page and the
                    # model: a cue the model called for may start now (`wait_tools`)
                    self._tool_rounds = getattr(self, "_tool_rounds", 0) + 1

        self._event_tasks = [asyncio.create_task(receive()),
                             asyncio.create_task(run_tools())]
        try:
            while True:
                event = await self._event_queue.get()
                if event is None:
                    return
                for tap in list(getattr(self, "_output_taps", ())):
                    try:
                        tap(event)
                    except Exception:                      # noqa: BLE001 -- a tap is a log, not the job
                        logger.exception("an output tap failed")
                yield event
        finally:
            await self._stop_event_tasks()

    async def _receive_events(self) -> AsyncIterator[ProviderEvent]:
        """Yield events for the whole conversation, not just one turn.

        `session.receive()` deliberately stops iterating once it sees
        `turn_complete` (see the SDK: it `break`s on that message). Iterating
        it a single time therefore ends the stream after the assistant's
        first reply, which tears the whole session down. So call it again for
        each new turn until the socket itself closes.
        """
        if self._session is None:
            return
        # When we last rejoined, until the first message of the resumed session
        # (None after it). If a reconnect yields nothing right back, we must not
        # reconnect again on top of it — that is the tight loop this guards
        # against. Any real message clears it, so a *later* duration cap still
        # gets its own resume -- and so does a drop REJOIN_SETTLE_S or more
        # after the rejoin on a line that said nothing since (audit 27 Oct, D1:
        # a resumed model is idle, and a flag cleared only by a message ended
        # the call at the next drop, however much later).
        reconnected_at: float | None = None

        def just_reconnected() -> bool:
            return reconnected_at is not None and time.monotonic() - reconnected_at < REJOIN_SETTLE_S

        last_read = None
        while True:
            # The session this pass reads. `_cut_over` (REPLY_STALL_S) may
            # replace it from outside this loop; then the old stream's end,
            # or its error as the socket closes, means "read the new one" --
            # not a drop to reconnect from a second time.
            reading = self._session
            if last_read is not None and reading is not last_read:
                # a rejoin (go_away, a drop, a cut-over): the old socket's turn ended without
                # its turn_complete, so the text the filters still hold is that turn's
                self._drop_turn_text()
            last_read = reading
            try:
                received_anything = False
                async for message in reading.receive():
                    if self._session is not reading:
                        break
                    received_anything = True
                    reconnected_at = None

                    # Resumption bookkeeping. The server hands out a fresh
                    # handle through the session and warns with go_away shortly
                    # before it closes the socket; neither is anything the
                    # browser needs to see.
                    update = getattr(message, "session_resumption_update", None)
                    if update is not None and getattr(update, "new_handle", None):
                        self._resume_handle = update.new_handle
                    if getattr(message, "go_away", None) is not None:
                        # `go_away` is not a warning to note and carry on from.
                        # It is an instruction: close the socket yourself. The
                        # server said so in the abort we earned by ignoring it —
                        #
                        #   1008 (policy violation) Connection aborted because
                        #   the client failed to close the connection after
                        #   receiving a GoAway signal
                        #
                        # and the cost was the whole conversation. The old code
                        # logged "will resume" and waited to be disconnected;
                        # meanwhile `_browser_to_provider` kept pushing mic
                        # audio into the dying socket, `send_realtime_input`
                        # raised ConnectionClosedError, and that exception took
                        # down the pump — which ends the session, because
                        # `run()` waits on FIRST_COMPLETED. A recoverable
                        # fifteen-minute rollover became a dead robot with a
                        # guest in front of it.
                        #
                        # So cut over now, while the socket is still healthy
                        # enough to close politely.
                        left = getattr(message.go_away, "time_left", "?")
                        logger.info("Gemini go_away (%s left) — resuming now", left)
                        if await self._reconnect():
                            reconnected_at = time.monotonic()
                            # Tell the session it happened. A resumed model is
                            # awake but idle: it has no turn to finish and no
                            # reason to speak, so a tour that was mid-flight
                            # simply stops. Every route that restarts a tour
                            # hangs off turn_complete, and there will not be
                            # another one. Fixing the crash without this just
                            # traded a dead robot for a silent one.
                            yield ProviderEvent(kind="resumed")
                            break        # re-enter receive() on the new session
                        logger.warning(
                            "go_away arrived with nothing to resume from — "
                            "the session will end when the socket closes"
                        )
                        continue

                    usage = getattr(message, "usage_metadata", None)
                    if usage is not None:
                        from app.metrics import counts

                        keys = ("prompt_token_count", "response_token_count", "total_token_count",
                                "cached_content_token_count", "tool_use_prompt_token_count",
                                "thoughts_token_count")
                        data = {key: getattr(usage, key, None) for key in keys}
                        self._check_context_floor(data.get("prompt_token_count"))
                        yield ProviderEvent(kind="usage", data={
                            "source": "gemini_report", **counts(data, keys)})

                    cancellation = getattr(message, "tool_call_cancellation", None)
                    if cancellation is not None:
                        self._cancelled_tool_ids.update(
                            set(getattr(cancellation, "ids", None) or [])
                            & self._pending_tool_ids)
                    tool_call = getattr(message, "tool_call", None)
                    if tool_call and getattr(tool_call, "function_calls", None):
                        self._reply_seen("tool_call")
                        # a guest's call that slipped in under a scene line (3.8 ends the turn before it calls):
                        # the scene's story must not land on his answer (review 29 Nov)
                        self._bound_drop("tool_call")
                        self._pending_tool_ids.update(
                            fc.id for fc in tool_call.function_calls if getattr(fc, "id", None))
                        if getattr(message, "server_content", None) is None:
                            # VOICE_PACE: her voice before the call is whole (2 of 15 calls on 3.8 come with
                            # no turn_complete first): its tail goes ahead of the call, not after the tool's
                            # wait or never. (A call riding with her audio: after that audio, below.)
                            for event in self._pace_drain():
                                yield event
                        await self._tool_batches.put(
                            (self._session, list(tool_call.function_calls)))

                    content = getattr(message, "server_content", None)
                    if content is None:
                        continue
                    # The reply side, not the input transcript: a stalled turn
                    # still gets its user audio transcribed (_note_stall_guard).
                    # And her WORDS or her VOICE, not any reply-shaped message
                    # (robot 27 Oct 17:21): after a story she "said" "<no
                    # speech>{pause}" over a moment of silent audio and ended
                    # the turn; that counted as her answer, nothing chased the
                    # silence, and the guest swore and asked again.
                    said = getattr(getattr(content, "output_transcription", None), "text", None)
                    shown = self._unquoted(self._out_filter.feed(said) if said else "")
                    model_turn = getattr(content, "model_turn", None)
                    audio = [(blob.data, _voiced(blob.data))
                             for blob in (getattr(part, "inline_data", None)
                                          for part in (getattr(model_turn, "parts", None) or []))
                             if blob is not None and blob.data]
                    if getattr(content, "interrupted", False):
                        self._reply_seen("interrupted")
                    elif any(voiced for _, voiced in audio) or _has_words(shown):
                        self._reply_seen()
                    elif getattr(content, "turn_complete", False):
                        self._reply_seen("turn_complete")

                    # A recorded ceremony line is out as her reply (`play_recorded`):
                    # a model turn that began under it stays off the speaker and the
                    # screen to its end -- a cue the model asked for in a tool call
                    # gets the model's own answer to that call too, and the room
                    # must hear the approved line, not both voices in one queue.
                    recorded = self._recording_now()
                    now = time.monotonic()
                    held_at = getattr(self, "_model_held_at", None)
                    if held_at is not None and recorded is None and now - held_at > RECORDED_HELD_GAP_S:
                        # a held turn that never ended (the socket dropped under it,
                        # a rejoin): over, or every reply after it would be held too
                        self._end_model_turn()
                        held_at = None
                    if said or audio:
                        self._model_out_at = now
                        if recorded is not None or held_at is not None:
                            self._model_held_at = now
                    held = getattr(self, "_model_held_at", None) is not None
                    pushing = recorded is not None and bool(recorded.get("pushing"))

                    # Barge-in: Gemini already cancelled its own generation
                    # and dropped the unsent audio, so the client only stops.
                    if getattr(content, "interrupted", False):
                        self._out_filter.reset()
                        self._out_budget.reset()
                        self._out_spacing.reset()
                        self._pace_reset()                   # (VOICE_PACE: the cut turn's tail is not played)
                        if not pushing:
                            # (while a recorded line is pushing, these hold the
                            # LINE's turn: reset, its next words would be judged anew)
                            self._ack_reset()           # what it held was cut off anyway
                            self._note_held_cut()
                            self._noise_reset()
                        self._bound_drop("interrupted")
                        if not held and not pushing:
                            yield ProviderEvent(kind="interrupted")
                        # else: the model's own turn under (or begun under) the
                        # recorded line ended -- a turn the page never heard. Passed
                        # on it would stop what IS playing: the line. Only a voice
                        # the local VAD let in cuts the line (`send_audio`); the
                        # model being interrupted is not the room speaking (review 6 Nov).
                        self._unquote_until = None         # a reading cut off is over too
                        self._end_model_turn()

                    if getattr(content, "input_transcription", None):
                        finished = getattr(content.input_transcription, "finished", None)
                        if isinstance(finished, bool):
                            self._input_finished = finished
                        text = content.input_transcription.text
                        if text:
                            self._bound_drop("guest")
                            text = self._in_spacing.feed(text)
                            if text:
                                yield self._input_event(text)
                        if finished is True:
                            tail = self._in_spacing.flush()
                            if tail:
                                yield self._input_event(tail)
                            self._input_turn_id = None
                            self._input_finished = None

                    if said and held:
                        self._note_held(chars=len(shown))
                    elif said:
                        if shown:
                            self._talk.emma(shown)      # her language from her words, not "<no speech>"
                        clean = self._out_spacing.feed(shown)
                        clean = self._out_budget.allow(clean)
                        if clean:
                            self._remember("emma", clean)
                            for event in self._picture_first(
                                    self._gated(ProviderEvent(kind="assistant_transcript", text=clean))):
                                yield event

                    for data, voiced in audio:
                        if voiced:
                            self._replied_since_end = True
                            self._stall_text_turn = False
                        if held:
                            self._note_held(audio_bytes=len(data))
                            continue
                        data = self._paced(data)             # VOICE_PACE (app/voice_pace.py); 1.0 = these bytes
                        if not data:
                            continue
                        self._out_budget.add_audio(len(data))
                        # text the budget held (it came well ahead of her voice) goes
                        # out as her audio makes room for it, before that audio
                        # (TranscriptBudget, robot 28 Nov: pools_all's caption and beats)
                        released = self._out_budget.release()
                        if released:
                            self._remember("emma", released)
                            for event in self._picture_first(
                                    self._gated(ProviderEvent(kind="assistant_transcript", text=released))):
                                yield event
                        for event in self._picture_first(self._gated(ProviderEvent(kind="audio", audio=data))):
                            if event.kind == "audio" and getattr(self, "_answer_owed", None):
                                # the guest is hearing this answer now
                                self._answer_open, self._answer_owed = self._answer_owed, None
                            if event.kind == "audio" and voiced:
                                self._bound_voiced()
                            yield event

                    if (tool_call and getattr(tool_call, "function_calls", None)
                            and not getattr(content, "turn_complete", False)):
                        for event in self._pace_drain():     # (VOICE_PACE: a call riding with her audio)
                            yield event

                    if getattr(content, "turn_complete", False) and (held or pushing):
                        # The model's turn under (or begun under) a recorded line.
                        # While the line is being pushed its turn_complete is the
                        # line's own, sent by `play_recorded` when the line ends: one
                        # here would end her turn on the page mid-sentence. After it,
                        # an empty turn end is what 3.8 sends often enough anyway.
                        self._answer_open = self._answer_owed = None
                        self._out_filter.reset()
                        self._out_spacing.reset()
                        self._out_budget.reset()
                        self._pace_reset()                   # (a held turn's voice never plays)
                        if self._input_finished is not False:
                            user_tail = self._in_spacing.flush()
                            if user_tail:
                                yield self._input_event(user_tail)
                            self._input_turn_id = None
                        self._end_model_turn()
                        for event in self._bound_turn_end():
                            yield event
                        if not pushing:
                            # nothing of the line is in the reply gates now: what they
                            # still hold is this cut turn's, never the next one's
                            self._noise_reset()
                            self._ack_reset()
                            yield ProviderEvent(kind="turn_complete")
                    elif getattr(content, "turn_complete", False):
                        # VOICE_PACE: the last of her stretched voice (what the stream holds back,
                        # voice_pace.HELD_BACK) goes out ahead of the turn's end, as her audio does
                        # (through the gates BEFORE their close below: _pace_events)
                        for event in self._pace_events(self._pace_flush()):
                            yield event
                        spoke = self._model_out_at is not None
                        self._model_out_at = None
                        self._answer_open = self._answer_owed = None   # the answer reached its end
                        # Release any text the filters were holding back —
                        # a possible marker prefix, and a possible word space.
                        tail = self._out_spacing.feed(self._unquoted(self._out_filter.flush()))
                        if spoke:
                            self._unquote_until = None     # the reading turn has ended
                        tail += self._out_spacing.flush()
                        tail = self._out_budget.allow(tail)
                        if tail:
                            for event in self._picture_first(
                                    self._gated(ProviderEvent(kind="assistant_transcript", text=tail))):
                                yield event
                        await self._follow_settle()
                        for event in self._picture_first(self._noise_close()):
                            yield event
                        for event in self._picture_first(self._ack_close()):
                            yield event
                        self._out_budget.close()           # still held: no audio ever came for it
                        if self._out_budget.dropped:
                            logger.warning("output transcript ran %d chars ahead of its audio "
                                           "(model reasoning in the transcript?) — not shown",
                                           self._out_budget.dropped)
                            from app import turnlog

                            turnlog.record("transcript_overrun", dropped=self._out_budget.dropped)
                        self._out_budget.reset()
                        # Output completion must not split an input transcript
                        # explicitly marked unfinished by the provider. Older
                        # models omit finished, so retain the turn fallback.
                        if self._input_finished is not False:
                            user_tail = self._in_spacing.flush()
                            if user_tail:
                                yield self._input_event(user_tail)
                            self._input_turn_id = None
                        for event in self._bound_turn_end():
                            yield event
                        yield ProviderEvent(kind="turn_complete")

                if await self._cut_over_elsewhere(reading):
                    reconnected_at = time.monotonic()
                    if _tracking_tools():
                        yield ProviderEvent(kind="reconnected")
                    continue
                if not received_anything:
                    # The stream ended. If the server had given us a handle,
                    # this is almost always the duration cap rather than a real
                    # goodbye — rejoin and carry the conversation across it.
                    # Logged, not retired: with google-genai 2.24 a closed
                    # socket raises out of receive() (the branch below) and
                    # never lands here; what does land here (test fakes, an
                    # SDK that swallows the close) keeps the old behaviour.
                    self._upstream_closed(None, "ended", reading)
                    if await self._dial_swapped(reading):
                        reconnected_at = time.monotonic()
                        if _tracking_tools():
                            yield ProviderEvent(kind="reconnected")
                        continue
                    if not just_reconnected() and await self._reconnect():
                        reconnected_at = time.monotonic()
                        # Event plumbing only: the session clears what it
                        # tracks per connection (TURN_IDLE_TRACKS_TOOLS).
                        # Not "resumed" — that one restarts a tour, and the
                        # reconnect behaviour must not change.
                        if _tracking_tools():
                            yield ProviderEvent(kind="reconnected")
                        continue
                    logger.info("Gemini Live session closed upstream")
                    return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if await self._cut_over_elsewhere(reading):
                    reconnected_at = time.monotonic()
                    if _tracking_tools():
                        yield ProviderEvent(kind="reconnected")
                    continue
                # An upstream drop mid-stream. A resumption handle turns it
                # from fatal into the same cutover as a clean cap. The dead
                # socket is retired first: the mic writes nothing while the
                # new one opens (`_retire`).
                self._upstream_closed(exc, "receive", reading)
                if await self._dial_swapped(reading):
                    reconnected_at = time.monotonic()
                    if _tracking_tools():
                        yield ProviderEvent(kind="reconnected")
                    continue
                self._retire(reading)
                # Closed for quota mid-session (review 27 Oct): the same model
                # resumed is the same model at its quota -- a fresh session on
                # the fallback (its own quota), the pending question asked again.
                # A quota only (`_quota_refused`): "1008 Requested entity was not found" closing a call that ran on
                # the model a moment ago is the session, not the model (robot 29 Nov, twice) -- the rejoin finds out.
                fell_back = _quota_refused(exc) and self._fall_back("drop", str(exc)[:160])
                if fell_back:
                    self._fresh_after_fallback = True
                # ...even right after a reconnect: `just_reconnected` stops a
                # reconnect on top of one that yielded nothing, on the SAME
                # model (2nd pass: a quota close of the stage-2 rejoin, before
                # it sent a thing, ended the call with the fallback unused).
                # `_fall_back` succeeds once a call, so this cannot loop.
                if (not just_reconnected() or fell_back) and await self._reconnect():
                    reconnected_at = time.monotonic()
                    if _tracking_tools():
                        yield ProviderEvent(kind="reconnected")
                    continue
                logger.exception("Gemini Live session ended with an error")
                yield ProviderEvent(kind="error", text=str(exc))
                return
