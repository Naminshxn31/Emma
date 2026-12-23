"""
Browser-facing WebSocket session.

    browser  <--normalized WS-->  this server  <--provider SDK/WS-->  Gemini | OpenAI

The server is a proxy rather than a passthrough so that:

- the API key never reaches the browser,
- the condo instructions are applied server-side (a guest can't rewrite the
  assistant's rules from devtools),
- the browser speaks one protocol regardless of which provider is active.

Audio crosses the browser link as **binary frames** rather than base64 JSON —
roughly a third less bytes and no encode/decode per chunk on either end.

See `app/providers/base.py` for the protocol and the provider differences it
papers over.
"""
from __future__ import annotations

import asyncio
import contextvars
import itertools
import json
import logging
import queue
import math
import re
import threading
import time
from pathlib import Path

from fastapi import WebSocket, WebSocketDisconnect

from app import greet_back
from app import display, face_mirror, heard, live_subtitle, robot_contracts, robot_face_link, speech_gestures, turnlog, voices
from app.config import settings
from app.prompts import SALES_PROFILES, build_instructions, greeting_for
from app.providers import ProviderError, default_voice_for, get_provider

logger = logging.getLogger("condo_voice.session")


def _frame_rms(pcm16: bytes) -> float:
    """0..1 loudness of one PCM16 mono frame (the turn log's scale)."""
    n = len(pcm16) // 2
    if not n:
        return 0.0
    import numpy as np

    a = np.frombuffer(pcm16[: n * 2], dtype="<i2").astype(np.float32) / 32768.0
    return float(np.sqrt(np.mean(a * a)))


#: Words of a failure that was the network's. The first three were the whole
#: list until 26 Oct, when the robot's own failure strings were run through it
#: and three outage shapes came out "provider" -- an outage read as Google's
#: fault: robot_dns's "...(timed out)" / "no answer from" (a gaierror says
#: "timed out", never "timeout"), websockets' "timed out during opening
#: handshake" (a blackholed host, 10.0 s), and an SSL CERTIFICATE_VERIFY_FAILED
#: (a captive portal's certificate, or a robot clock gone wrong).
_NETWORK_WORDS = ("connect", "timeout", "network", "timed out", "robot_dns", "no answer from",
                  "name resolution", "getaddrinfo", "gaierror", "nodename nor servname",
                  "name or service not known", "no address associated", "opening handshake",
                  "certificate", "unreachable", "no route to host", "connection reset",
                  "connection refused", "abnormal closure", "broken pipe")
#: Short words only as words: "tls" sits inside other words.
_NETWORK_RE = re.compile(r"\b(ssl|tls)\b")
#: errno of a socket that never reached anybody (POSIX, and Windows' WSA codes).
_NETWORK_ERRNOS = frozenset(
    code for code in (getattr(__import__("errno"), name, None) for name in (
        "ENETUNREACH", "EHOSTUNREACH", "ENETDOWN", "EHOSTDOWN", "ETIMEDOUT",
        "ECONNREFUSED", "ECONNRESET", "ECONNABORTED", "WSAENETUNREACH", "WSAEHOSTUNREACH",
        "WSAENETDOWN", "WSAEHOSTDOWN", "WSAETIMEDOUT", "WSAECONNREFUSED", "WSAECONNRESET",
        "WSAECONNABORTED"))
    if code is not None)


def _network_fault(exc: BaseException | None) -> bool:
    """By TYPE, along the cause chain (ProviderError is raised `from` the real
    failure): DNS (robot_dns raises socket.gaierror), a timeout of any layer,
    TLS, a refused/reset socket, and a websocket closed with no close frame
    (1006, an abnormal closure -- the link, not the server)."""
    import socket
    import ssl

    try:
        from websockets.exceptions import ConnectionClosed
    except Exception:                                      # pragma: no cover - SDK dependency
        ConnectionClosed = ()
    seen = 0
    while exc is not None and seen < 8:
        seen += 1
        if isinstance(exc, (socket.gaierror, socket.herror, TimeoutError, ssl.SSLError,
                            ConnectionError)):
            return True
        if isinstance(exc, OSError) and getattr(exc, "errno", None) in _NETWORK_ERRNOS:
            return True
        if ConnectionClosed and isinstance(exc, ConnectionClosed):
            rcvd = getattr(exc, "rcvd", None)
            if rcvd is None or getattr(rcvd, "code", None) == 1006:
                return True
        elif getattr(exc, "code", None) == 1006:        # the SDK's APIError for that close
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _provider_failure_kind(exc: Exception) -> str:
    """Classify provider failures without logging URLs, tokens, or messages.

    One of permission / quota / auth / network / provider. "network" is what
    a fallback (and the face's "No internet" line) acts on, so it is decided
    by the exception's type first and its words second; quota and auth keep
    their words-only test (an APIError's code is the websocket close code,
    not the HTTP status)."""
    value = str(exc).lower()
    if "winerror 5" in value or "access is denied" in value or "permission" in value:
        return "permission"
    if any(word in value for word in ("quota", "429", "resource_exhausted")):
        return "quota"
    if any(word in value for word in ("api key", "api_key", "401", "403", "unauthorized")):
        return "auth"
    if (_network_fault(exc) or any(word in value for word in _NETWORK_WORDS)
            or _NETWORK_RE.search(value)):
        return "network"
    return "provider"


#: What the page is told when the dial fails, by category -- never the
#: exception's own text (audit 26 Oct: `str(exc)` went to the page, so the
#: robot face painted resolver detail for a moment and then said "Ready").
#: Thai, for the desk page that prints `message` as a system line; the robot
#: face draws its own English from `category` (FIXED_UI_LANG). The detail is
#: in the server's console (`_report_failed_dial`), not on a public screen.
DIAL_FAILED_TEXT = {
    "network": "เชื่อมต่ออินเทอร์เน็ตไปหาผู้ช่วยไม่ได้ — Emma ยังคุยไม่ได้ ลองใหม่อีกครั้ง",
    "quota": "โควตาของผู้ช่วยเต็มชั่วคราว — ลองใหม่อีกครั้ง",
    # {key}: the provider that dialled (review 26 Oct: hard-coded Gemini sent
    # staff with a bad OPENAI_API_KEY to the wrong line of .env)
    "auth": "API key ถูกปฏิเสธ — ตรวจ {key} ใน .env ของเครื่องนี้",
    "permission": "เครื่องนี้ไม่มีสิทธิ์เปิดการเชื่อมต่อผู้ช่วย — ดู log ของเซิร์ฟเวอร์",
    "provider": "เปิดการเชื่อมต่อผู้ช่วยไม่สำเร็จ — ลองใหม่อีกครั้ง",
}

#: Call-mic debug recorder (CALL_DEBUG). Customer audio on disk, off by
#: default and gitignored — the WAKE_DEBUG equivalent for a live call, for
#: tuning the near-field floor by ear. The directory is a module constant so
#: tests redirect it to a tmp path instead of touching the repo's data/.
CALL_DEBUG_DIR = Path(__file__).resolve().parent.parent / "data" / "call_debug"

#: "Nothing sent yet" for the attention cue — distinct from None (centre).
_UNSENT = object()


def _array_held_by_app() -> bool:
    """The robot app reports its native array capture as running.
    DOA off (every PC, the default) never imports app.doa."""
    if not settings.doa_enabled:
        return False
    try:
        from app import doa

        link = doa.snapshot().get("link") or {}
        return (link.get("status") or {}).get("state") == "capturing"
    except Exception:
        return False


def _invite_text(bearing: float | None, why: str) -> str:
    """What the model is asked to say to a caller outside the lens.

    An instruction, not words to read: the model picks the sentence and the
    language, the way every announcement works (greeter.greeting_for). The
    side is the robot's own (+ bearing = its left); named only when the array
    was sure and the caller is clearly off to one side. Quoted wrong phrases,
    because that is what this model obeys: narrating the machinery ("ระบบ
    ตรวจพบเสียง") is the greeter's "ระบบจดจำใบหน้าตรวจพบ" one sense over.
    """
    side = ""
    if bearing is not None and abs(bearing) >= VoiceSession.INVITE_SIDE_MIN_DEG:
        side = " (เสียงมาทาง%sของหุ่น)" % ("ซ้าย" if bearing > 0 else "ขวา")
    who = ("มีคนเรียกชื่อคุณอยู่นอกระยะหน้าหุ่น" if why == "name"
           else "มีคนพูดกับหุ่นอยู่นอกระยะหน้าหุ่น")
    return (who + side + " — เชิญเขามายืนตรงหน้าหุ่นสั้นๆ ประโยคเดียว เช่น "
            "'เชิญมายืนตรงหน้าได้เลยค่ะ' ใช้ภาษาเดียวกับที่คุยกันอยู่ "
            "ห้ามพูดถึงกล้องหรือไมค์ ห้ามพูดว่า 'ระบบตรวจพบเสียง' "
            "และห้ามตอบเรื่องที่เพิ่งตอบไปแล้วซ้ำ")


#: The goodbye (FOCUS_GOODBYE). Same shape as the invitation: an instruction,
#: the model's own words and language, the machinery never narrated, and no
#: question — a question to somebody walking away is a sentence to nobody.
GOODBYE_TEXT = ("คนที่คุยอยู่เพิ่งเดินออกไปจากหน้าหุ่น — กล่าวลาสั้นๆ ประโยคเดียว "
                "เช่น 'ขอบคุณที่แวะมานะคะ' ใช้ภาษาเดียวกับที่คุยกันอยู่ "
                "ห้ามถามคำถาม ห้ามเล่าเรื่องที่ค้างอยู่ต่อ ห้ามพูดถึงกล้อง "
                "และห้ามพูดว่า 'ระบบตรวจพบ'")
def _ceremony_now() -> bool:
    from app import event_host

    return event_host.ceremony_now()


#: The follow-up after silence (FOLLOW_UP_AFTER_S). An instruction, the
#: model's own words: one question that carries the topic on, never a
#: "anything else?" -- and explicitly the "ไม่ถามต่อ" rule's exception.
FOLLOW_UP_TEXT = ("ระบบแจ้ง: ลูกค้าเงียบไปหลังคำตอบล่าสุด ให้ถามต่อหนึ่งประโยคสั้นๆ "
                  "ที่ต่อจากเรื่องที่เพิ่งคุย ชวนไปขั้นถัดไปที่ทำได้จริงด้วยเครื่องมือที่มี "
                  "หรือชวนให้เราแนะนำส่วนอื่นของโครงการ (นี่คือข้อยกเว้นของกฎไม่ถามต่อ) ใช้ภาษาเดียวกับลูกค้า "
                  "ห้ามทวนคำตอบเดิม ห้ามถามว่า 'มีอะไรให้ช่วยอีกไหมคะ' ห้ามเปิดเรื่องราคาเอง "
                  # owner 15 Oct: "ทำไมชอบถามว่าลงทุนหรืออยู่เอง ควรจะถามเกี่ยวกับโครงการ"
                  "ห้ามถามว่าซื้อไว้อยู่เองหรือลงทุน "
                  "และห้ามเอ่ยถึงข้อความแจ้งนี้")
def follow_up_text() -> str:
    """FOLLOW_UP_TEXT, plus the offer of the rest of a story she just answered short (STORIES_BRIEF, owner 7 Dec:
    "ตอบสั้นก่อน ค่อยเล่าเมื่อขอ" -- app/stories.py `brief_offer`). Never raises: the plain text then."""
    try:
        from app import stories

        return FOLLOW_UP_TEXT + stories.brief_offer()
    except Exception:  # noqa: BLE001 -- a follow-up is never worth an error
        return FOLLOW_UP_TEXT


#: Her answer already ends on a question: the guest's silence is them
#: thinking about it, not an opening for a second one.
_ENDS_ON_QUESTION = re.compile(
    # คะ (high tone) is the question particle; ค่ะ (falling, with ่) the
    # statement one, so it never matches -- nor does นะคะ ("...ได้เลยนะคะ").
    # Review 12 Oct: the first version listed question words and matched
    # "เกี่ยว" through "กี่" (Thai has no spaces) while missing "...แบบไหนดีคะ".
    r"(?<!นะ)คะ\s*[?？.!]*\s*$"
    r"|(ไหม|มั้ย|หรือเปล่า|หรือยัง)\s*[?？.!]*\s*$"
    r"|[?？]\s*$")
#: The guest closed the topic or the visit: a follow-up is selling at them.
#: Thai is matched as WORDS (retrieval.tokenize), never as substrings --
#: บาย sits inside สบาย ("อยู่สบายไหม" is a question, not a goodbye), the same
#: trap as ราคา inside อาคาร (CLAUDE.md). Latin has spaces, so a regex.
_CLOSING_TH = ("ขอบคุณ", "ไม่เป็นไร", "แค่นี้", "พอแล้ว", "ไว้ก่อน", "ไปก่อน", "บาย", "ลาก่อน",
               "ไม่สนใจ")
_CLOSING_EN = re.compile(r"\bthank|that'?s all|that is all|\bbye\b|no thanks|not interested",
                         re.IGNORECASE)


def mic_device_row(event: dict) -> dict:
    """The input a call's page opened (`mic_state` why=call_open, sent after `ready`): its name and
    what the browser applied, and the names of the inputs it can see. Owner 10 Nov: an external mic
    may replace the robot's array -- before this, nothing in the logs said which input a call used
    (the page sent an empty label), so a receiver ignored by Android's routing looked like a quiet
    room. Device names only, cut short; anything of the wrong type is dropped, never coerced."""
    def number(value):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 384000
        return value if ok else None

    def flag(value):
        return value if isinstance(value, bool) else None

    label = event.get("label")
    inputs = event.get("inputs")
    row = {"label": label[:60] if isinstance(label, str) else "",
           "rate": number(event.get("rate")), "channels": number(event.get("channels")),
           "agc": flag(event.get("agc")), "ec": flag(event.get("ec")), "ns": flag(event.get("ns")),
           "inputs": [x[:40] for x in inputs[:6] if isinstance(x, str)] if isinstance(inputs, list) else None}
    # 28 Nov log review: the label was "" in all 27 rows that day -- which USB card the kernel is capturing
    # (MIC_CARD_STATUS, app/mic_card.py: collar / array / unknown + the ALSA id). Off = the row as it was.
    try:
        from app import mic_card

        row.update(mic_card.row())
    except Exception:                                    # noqa: BLE001 -- the row, never the reading
        logger.exception("mic_device: the capture card")
    return row


#: "Wait, please. I would like to talk first" and "be quiet" (robot 1 Dec): nine seconds later her own follow-up
#: question went into the guest's introduction. The floor is theirs for FLOOR_HOLD_S, or until they call her by name
#: or ask for something (a tool runs) -- one utterance was not enough: the introduction itself has no such word in it
#: (review 4 Dec).
FLOOR_HOLD_S = 60.0
_WAIT_EN = re.compile(
    r"\b(?:wait|hold on|hang on|(?:one|just a) (?:moment|second|minute|sec)(?! bed)|give me a (?:minute|moment|second)|"
    r"(?:be|keep|stay) (?:quiet|silent)|quiet please|stop talking|don'?t talk|let me (?:talk|speak|finish)|"
    r"(?:talk|speak) first)\b|^\W*quiet\W*$", re.I)
_CANT_WAIT = re.compile(r"\b(?:can'?t|cannot|can not) wait\b", re.I)
_WAIT_TH = ("รอก่อน", "รอสักครู่", "รอแป๊บ", "รอเดี๋ยว", "สักครู่", "เดี๋ยวก่อน", "แป๊บนึง", "แป๊บหนึ่ง", "เงียบก่อน",
            "เงียบหน่อย", "เงียบๆ", "หยุดพูด", "หยุดก่อน", "ฟังก่อน", "พูดก่อน", "คุยก่อน", "อย่าเพิ่งพูด")
_WAIT_OTHER = re.compile(
    r"שקט|חכי|חכה|רגע|подожди|помолчи|тихо|минутку|секунд|等一下|等一等|稍等|安静|安靜|待って|静かに|잠깐|잠시만|조용히|"
    r"\b(?:espera|espere|un momento|silencio|attends|attendez|un instant|warte|warten sie|moment mal|einen moment|"
    r"várj|várjon|egy pillanat|csend)\b", re.I)
#: A question about waiting or quiet is a buyer's question ("ห้องเงียบไหม", "Здесь тихо?", "Wait, how much is it?").
#: "...ได้ไหม" / "can you..." is a request.
_PLEASE_DO = re.compile(r"\b(?:can|could|would|will) you\b|ได้ไหม|ได้มั้ย|能不能|可以", re.I)
_QUESTION = re.compile(r"[?？؟]|ไหม|มั้ย|吗|嗎|か。|^\W*(?:how|what|when|where|which|who|why|is|are|do|does)\b|"
                       r"\bhow (?:much|many|long|far)\b", re.I)


def _guest_asked_to_wait(text: str) -> bool:
    text = text or ""
    if _QUESTION.search(text) and not _PLEASE_DO.search(text):
        return False
    if _WAIT_EN.search(_CANT_WAIT.sub(" ", text)) or _WAIT_OTHER.search(text):
        return True
    if re.fullmatch(r"\s*เงียบ\s*(?:นะ|สิ|ครับ|ค่ะ|คะ|นะคะ|นะครับ)?\s*", text):
        return True
    from app import heard

    return heard.has_words(text, _WAIT_TH)


def _guest_closed(text: str) -> bool:
    if _CLOSING_EN.search(text or ""):
        return True
    from app.tools.retrieval import tokenize

    hay = " %s " % " ".join(tokenize(text or ""))
    return any(" %s " % " ".join(tokenize(term)) in hay for term in _CLOSING_TH)
CALL_DEBUG_KEEP = 12
CALL_DEBUG_RATE = 16000


# ---- OFFLINE_FALLBACK: the dial that falls back (docs/emma-offline-mode.md) ----

class _OfflineFallbackDial:
    """`async with` over a Gemini dial that, when the dial fails because the
    network did, opens the offline provider on the SAME page socket instead.

    Same socket, not "send the error and let the page redial": the audit (26
    Oct) measured what the redial is on the robot -- "Connecting..." for up to
    10 s, a close, a pill saying "Ready" on a robot that cannot talk, and the
    standing line ringing the same failure again ~15 s later, all day. The
    page cannot tell this from an ordinary dial: it gets `ready` with the same
    rates (16 kHz in, 24 kHz out) and `offline: true`.

    Built only with OFFLINE_FALLBACK on (`VoiceSession._offline_dial`); off,
    run() enters the provider itself exactly as it always did. `provider` is
    whichever one is open; `__aexit__` closes that one."""

    def __init__(self, session: "VoiceSession", provider, make_offline) -> None:
        self.session = session
        self.provider = provider
        self._make_offline = make_offline
        self.fell_back = False

    async def __aenter__(self) -> "_OfflineFallbackDial":
        from app import net_health

        started = time.monotonic()
        try:
            await self.provider.__aenter__()
        except ProviderError as exc:
            if not await self.session._should_go_offline(exc, time.monotonic() - started):
                raise
            try:
                offline = self._make_offline()
                await offline.__aenter__()
            except Exception:
                # Never two failures on the screen: the page gets the Gemini
                # dial's honest category ("No internet ...") as before.
                logger.exception("the offline voice did not open either -- "
                                 "reporting the dial's own failure")
                raise exc
            self.provider = offline
            self.fell_back = True
            return self
        # A dial that went through: whatever failed before was not "in a row".
        net_health.note_dial_success()
        return self

    async def __aexit__(self, *exc_info):
        return await self.provider.__aexit__(*exc_info)


class VoiceSession:
    #: A summoned session that never got its greeting and heard nobody
    #: ends this soon, whatever IDLE_TIMEOUT_S says.
    SUMMONED_ABANDON_S = 30.0
    #: Longest a summoned session stays deaf waiting for its greeting.
    #: Dial + announce wait (0.4s) + generation + a spoken greeting is well
    #: under this; past it, listening anyway is the only safe choice.
    SUMMONED_HOLD_MAX_S = 10.0

    def __init__(self, ws: WebSocket, provider_name: str | None = None, voice: str | None = None,
                 profile: str | None = None, lang: str | None = None,
                 summoned: bool = False) -> None:
        self.ws = ws
        #: Opened because the server rang the page (a face at the door, a
        #: reminder), not because somebody said the name or pressed Start.
        #: Such a session gets its greeting from the event that rang it —
        #: `events.announce` delivers one the moment the line is up — so the
        #: provider's own opening line is dropped. With both, the second
        #: arrived while the first was still being generated and Gemini
        #: treated it as a barge-in: "หวัดดีค่ะ" cut off mid-word, then
        #: "สวัสดีค่ะ มีอะไรให้ช่วยไหมคะ" — the robot interrupting itself.
        self.summoned = summoned
        #: While set, microphone audio from the browser is dropped here and
        #: never reaches the model. A summoned session opens with the mic
        #: live 2-3 seconds before its greeting has even been generated, and
        #: whatever the room says in that window — the person at the door
        #: starting to talk, the owner at the desk, a passer-by — lands as
        #: the *first* turn, ahead of the greeting Emma was rung to give.
        #: The owner's words: "ตื่นแล้วทักทาย ให้ emma พูดก่อนค่อยฟังคนพูด".
        #: So a summoned session is deaf until the greeting has been heard
        #: (`_greeting_turn_done` sets the moment from the browser's audio
        #: lead), or until SUMMONED_HOLD_MAX_S if no greeting ever comes —
        #: the announcement can be dropped (`still_relevant` false) and a
        #: session that stays deaf forever is this bug with the sign
        #: flipped. One clock, read where the audio arrives; no task.
        self._ears_closed_until: float | None = (
            time.monotonic() + float(getattr(settings, "summoned_hold_max_s",
                                             self.SUMMONED_HOLD_MAX_S))
            if summoned else None
        )
        self._greeting_turn_seen = False
        #: Set while the model is not in the middle of answering a
        #: server-side announcement. `events.announce` clears it when it
        #: injects a turn and waits for it before injecting the next one.
        #: The audio queue alone could not keep two announcements apart:
        #: between "text sent" and "first audio chunk arrives" the queue
        #: is empty, `wait_until_heard` returns at once, and the second
        #: text lands while the model is still generating the first —
        #: which Gemini treats as a barge-in. Seen on screen 2026-09-01:
        #: "สวัสดีค่ะ มีอะไรให้" cut off, marked ถูกพูดแทรก, then the
        #: second greeting. The robot interrupting itself, again.
        self.turn_idle = asyncio.Event()
        self.turn_idle.set()
        self.provider_name = provider_name or settings.provider
        # Fixed by this server's configuration, never supplied by the model
        # or a visitor URL. All project data loaders use the same ID.
        self.project_id = settings.project_id
        #: Per-connection persona. The URL can ask for one (?profile=
        #: translator) so the sales room flips into interpreter mode with a
        #: bookmark instead of an .env edit and a restart. Falls back to the
        #: machine's configured profile, and unknown names land on condo
        #: inside build_instructions — same safety as everywhere else.
        self.profile = (profile or settings.assistant_profile).strip().lower()
        # A public mode URL cannot unlock the machine owner's private persona.
        # `event` = the sales host at an event (the "Emma Event" robot app,
        # app/event_host.py): condo's rules with the event's block on top.
        # `ceremony` = the sales host in the opening ceremony (the "Emma Ceremony"
        # robot app, owner 9 Nov -- app/ceremony.py): condo's rules with the
        # ceremony's block, and its face's call IS the ceremony mode.
        if self.profile not in {"condo", "emma", "joke", "translator", "event", "ceremony"}:
            self.profile = "condo"
        if self.profile == "emma" and settings.assistant_profile != "emma":
            self.profile = "condo"
        #: Translator mode's Thai->X target (?lang=es on the page URL).
        self.lang = (lang or "en").strip().lower()
        chosen = voice or default_voice_for(self.provider_name)
        if not voices.is_valid(self.provider_name, chosen):
            chosen = default_voice_for(self.provider_name)
        self.voice = chosen
        self.provider = None
        #: OFFLINE_FALLBACK (off by default: both falsy, nothing imported).
        #: `_offline_first`: why this call opens offline without trying Gemini
        #: -- "net_state" (app/net_health.py already knows the link is down)
        #: or "asked" (`?provider=offline` on a machine with the switch on: how
        #: the owner tries the backup without pulling the cable). `_offline`:
        #: the provider that actually opened is the offline one.
        self._offline = False
        #: CEREMONY_OFFLINE_KEEP (off by default: False, nothing imported): the Emma Ceremony app's
        #: face call is kept through an outage by app/ceremony_offline.py's Keeper -- its own fallback,
        #: never OFFLINE_FALLBACK's (no offline-first dial, no call ended when the link is back).
        self._ceremony_keep = self._ceremony_keep_choice()
        self._offline_first = self._offline_first_choice()
        #: Milliseconds of reply audio handed to the browser for the current
        #: turn — OpenAI needs this to truncate an interrupted reply.
        self._sent_audio_ms = 0.0
        #: Which slide the tour was nudged at, and how many times, so a model
        #: that keeps ignoring the nudge isn't pestered forever. Reset the
        #: moment the position actually moves.
        self._nudge_index: int | None = None
        self._nudge_count = 0
        #: Did the model actually say anything this turn? The nudge exists for
        #: a model that narrates and then stops, and it has to be able to tell
        #: that apart from a model that said nothing at all — see
        #: `_nudge_tour_if_stalled`, where confusing the two ran a 59-page
        #: deck out in silence.
        self._spoke_this_turn = False
        #: The pending deferred nudge, if any. One at a time: a second would
        #: land on top of the first and push the deck two slides.
        self._nudge_task: asyncio.Task | None = None
        #: When a guest was last heard. Starts now rather than at zero, or a
        #: session would time out before anybody had a chance to speak.
        self._last_heard_at = time.monotonic()
        #: Where the idle clock may start besides guest speech: the moment a
        #: summoned line's greeting has been heard (`_greeting_turn_done`).
        #: The idle quiet is measured from the later of the two. Set nowhere
        #: else — the robot narrating to nobody must never reset it.
        self._idle_from = 0.0
        #: Whether a guest has EVER been heard on this line. `_last_heard_at`
        #: cannot say that (it starts at "now"), and two rules need the
        #: distinction: a virgin standing line is held open forever, and the
        #: greeter must not deliver a greeting into a line somebody has
        #: already started talking on (that is a conversation, ungreeted or
        #: not — ประโยคทักทายไม่ให้พูดแทรก).
        self._ever_heard = False
        #: A transcript chunk shaped like a formatted verse block arrived —
        #: many newlines, one atomic chunk — which is the signature of text
        #: Gemini wrote but never voiced. See `_respeak_silent_block`.
        self._silent_block_seen = False
        self._respeak_fired = False
        #: Follow-up after silence (FOLLOW_UP_AFTER_S): a guest question is
        #: awaiting its follow-up decision; the generation every guest voice
        #: bumps (a pending follow-up whose generation moved is void); what
        #: she said since the guest last spoke, and what the guest said.
        self._answer_pending = False
        self._follow_up_gen = 0
        self._follow_up_task: asyncio.Task | None = None
        self._said_since_guest = ""
        self._guest_text = ""
        #: A booth guest's greeting (events.announce said_private): 1 = its turn, 2 = that turn is
        #: over and nobody has spoken since. No text in `said` rows until then.
        self._said_private = 0
        # The choice buttons under her own question (_offer_choices): what she
        # said since the last turn_complete, and which set is on screen now.
        self._said_this_turn = ""
        self._choices_offered: str | None = None
        #: Engagement (FOCUS_WAKE / FOCUS_INVITE / FOCUS_GOODBYE /
        #: FOCUS_ATTENTION): all None/False unless a switch is on.
        self._began_at = time.monotonic()
        self._call_ears = None
        self._ears_task: asyncio.Task | None = None
        self._invite_task: asyncio.Task | None = None
        self._invite_at: float | None = None
        self._goodbye_done = False
        self._attention_sent = _UNSENT
        #: HEAD_FOLLOW (app/head_follow.py): made on the first tick of a robot
        #: face's call, None everywhere else.
        self._head_follow = None

    @property
    def metrics(self):
        # Lazy also supports protocol tests that construct sessions via __new__.
        if not hasattr(self, "_metrics"):
            from app.metrics import SessionMetrics

            self._metrics = SessionMetrics(getattr(self, "provider_name", "unknown"))
        return self._metrics

    async def run(self) -> None:
        # Tool visibility follows the persona of THIS conversation, and the set
        # belongs HERE rather than in __init__ — measured: a ContextVar set in
        # __init__ lands in the *caller's* context, so every test that merely
        # built a session repainted the tool list for every test after it in the
        # same process (90 red, all green again when run alone). Inside the
        # coroutine the write stays in the task asyncio copies for it, which is
        # also the context the provider and the tool calls inherit.
        from app.tools import registry as _registry

        _registry.session_profile.set(self.profile)
        headers = getattr(self.ws, "headers", {})
        robot_face = "EmmaRobot/" in headers.get("user-agent", "")
        # The ContextVar is the user agent's *claim*, and it has to be: tool
        # declarations are fixed when the provider connects below, before any
        # frame from the page can arrive, so a face_hello can never widen
        # them afterwards. With ROBOT_FACE_TOKEN set, the proof is checked
        # where it can be — every command and every inbound body/nav frame
        # goes through `robot_face_link.is_robot_face`, which needs the hello.
        _registry.robot_face_session.set(self if robot_face else None)
        if robot_face:
            robot_face_link.claim(self)
            # The Emma Ceremony app's face: the ceremony mode is on from here, before the dial
            # (owner 9 Nov -- the app open IS the mode: a call that opens mid-ceremony must not
            # greet the room). A takeover or this call's end turns it off (app/ceremony.py).
            if self.profile == "ceremony":
                from app import ceremony

                ceremony.claim(self)
        # Captions and activity marks are kept per conversation (heard.py);
        # the provider has no reference to its session, so it finds it here.
        heard.bind_session(self)
        query = getattr(self.ws, "query_params", {})
        # An already-open /preview page may still run yesterday's JS after a
        # server reload. Only a page that loaded the acoustic gate advertises
        # this capability; otherwise the old half-duplex guard stays on.
        # ECHO_BARGE gates the whole exception: the owner ran it for one
        # morning (2026-09-30) and ordered it out — the duck-and-check made
        # Emma's voice stutter, and "she finishes her sentence" won.
        echo_barge = (settings.echo_barge and self.profile == "joke"
                      and query.get("echo_barge") == "1")
        await self.ws.accept()

        # An offline call needs no key: nothing it does leaves this machine.
        if not self._offline_first and not settings.api_key_for(self.provider_name):
            key = "GEMINI_API_KEY" if self.provider_name == "gemini" else "OPENAI_API_KEY"
            await self._send_json({
                "type": "error",
                "code": "missing_api_key",
                "message": f"{key} is not set on the server. Add it to .env and restart.",
            })
            self._note_end("missing_api_key")
            await self.ws.close()
            return

        instructions = build_instructions(
            settings.project_name,
            languages=settings.reply_languages,
            robot_name=settings.robot_name,
            profile=self.profile,
            translator_target=self.lang,
            robot_face=robot_face,
        )
        dial_kwargs = dict(
            # No greeting in the ceremony app (9 Nov): the room hears only the ceremony's lines,
            # and a call that opens mid-ceremony (the network, a restart) must not welcome anyone.
            greeting=None if (self.summoned or self.profile == "ceremony") else greeting_for(self.profile),
            # Toolless by config for the translator, not by prompt: a
            # declared tool is a callable tool whatever the prompt says.
            use_tools=(self.profile != "translator"),
            # Near or far is the mode's (LISTEN_FAR_PROFILES): the sales host
            # hears the person in front, EmmaJoke/interpreter hear the room.
            vad_floor=settings.call_vad_floor(self.profile),
        )
        _silence_ms = settings.call_vad_silence_ms(self.profile)
        if _silence_ms is not None:
            # CEREMONY_LIVE_END_SILENCE_MS (owner 24 Nov): the live-first ceremony call waits longer for the host to finish
            dial_kwargs["vad_silence_ms"] = _silence_ms
        if self._offline_first:
            # OFFLINE_FALLBACK, link already known down (or asked for): no
            # Gemini dial to wait 10 s on -- the offline voice opens at once.
            turnlog.record("offline_fallback", why=self._offline_first, category=None)
            provider = get_provider("offline", self.voice, instructions, **dial_kwargs)
        else:
            provider = get_provider(self.provider_name, self.voice, instructions, **dial_kwargs)
        if settings.one_voice_profiles:
            # ONE_VOICE_PROFILES (app/one_voice.py, owner 19 Nov): the voice door at the local
            # VAD's opening, for the profiles listed. Empty (the default) = this one read.
            # In a thread: the first call hashes the 28 MB speaker model (review 19 Nov).
            from app import one_voice

            gate = getattr(provider, "_vad_gate", None)
            if gate is not None:
                gate.voice_door = await asyncio.to_thread(one_voice.door_for, self.profile)
            else:
                # No local VAD gate (VAD_MODE=gemini, the default; the Silero model missing; the
                # offline provider): nothing to hang the door on, so every voice passes -- said
                # out loud, not silently (review 20 Nov: this branch used to log nothing).
                one_voice.no_gate(self.profile, provider=type(provider).__name__)
        if self._ceremony_keep:
            # CEREMONY_OFFLINE_KEEP: Gemini, and under it the offline voice when Gemini cannot be had --
            # the same call, so the ceremony stays claimed (app/ceremony_offline.py). After the door
            # above: it went onto Gemini's own gate, and the keeper carries it to the next Gemini.
            from app import ceremony_offline

            provider = ceremony_offline.Keeper(
                self, provider,
                make_live=lambda: get_provider(self.provider_name, self.voice, instructions, **dial_kwargs),
                make_offline=lambda: ceremony_offline.offline_provider(self.voice, instructions, dial_kwargs))
        opener = self._offline_dial(provider, instructions, dial_kwargs)

        from app.metrics import active

        metrics_token = active.set(self.metrics)
        self.metrics.labels.update(model=getattr(provider, "model", settings.openai_model
                                                if self.provider_name == "openai" else ""),
                                   vad=settings.vad_mode if self.provider_name == "gemini"
                                   else settings.openai_turn_detection)
        # How long the dial took, to the millisecond (voice_ready.connect_ms,
        # provider_error.ms): turnlog `t` is HH:MM:SS, and the one sign of a
        # weak link in the robot's logs was connect time (26 Oct audit).
        dial_started = time.monotonic()
        try:
            async with opener:
                if opener is not provider:
                    # OFFLINE_FALLBACK: the one that opened (Gemini, or the
                    # offline voice the failed dial fell back to).
                    provider = opener.provider
                    self._offline = self._offline or opener.fell_back
                if self._offline_first:
                    self._offline = True
                if hasattr(provider, "model"):
                    self.metrics.labels["model"] = provider.model
                self.provider = provider
                if self.summoned and settings.vad_summoned_bypass:
                    # The machine opened this session to talk to somebody
                    # at a distance; the near-field floor would filter out
                    # exactly that person's reply. See VadGate.stand_down.
                    provider.stand_down_floor()
                self._watch_segments(provider)
                self._open_call_ears(provider)
                turnlog.record("voice_ready",
                               connect_ms=round((time.monotonic() - dial_started) * 1000),
                               # only an offline call carries it: a healthy
                               # call's row stays exactly as it was
                               **({"provider": "offline"} if self._offline else {}))
                hold_speech = bool(settings.hold_speech
                                   and settings.half_duplex and not echo_barge
                                   and not settings.listens_far(self.profile))
                ready = {
                    "type": "ready",
                    "provider": "offline" if self._offline else self.provider_name,
                    # Which persona this session actually opened with — shown
                    # in the header, because "ไม่เห็นแปลภาษาเลย" turned out to
                    # mean a translator URL served by a pre-translator server,
                    # and nothing on screen said which mode was really running.
                    "profile": self.profile,
                    "voice": self.voice,
                    "input_rate": provider.input_sample_rate,
                    "output_rate": provider.output_sample_rate,
                    "session_limit_min": provider.session_limit_minutes,
                    "auto_resumes": provider.auto_resumes,
                    # The browser knows exactly when playback is happening,
                    # so it gates the mic rather than the server guessing.
                    "half_duplex": settings.half_duplex and not echo_barge,
                    "barge_in": echo_barge,
                    # Hold-speech rides ON half-duplex: she still cannot be
                    # interrupted; the page just queues what people say over
                    # her (above the floor) and sends it when her audio ends.
                    #
                    # NOT on a far-listening profile. Hold-speech tells her own
                    # echo from a person by one rule: the echo sits UNDER
                    # hold_floor. That holds for the near-field sales host, but
                    # the robot's omnidirectional array on `joke` hears its own
                    # speaker at peak 0.13–0.28 (measured 2026-10-01, well over
                    # the 0.04 floor) — so every sentence she says is queued as
                    # "someone talked over me" and flushed back as the next
                    # turn. She answered herself for whole paragraphs (owner:
                    # "emma ได้ยินเสียงตัวเองทำให้เพี้ยนพูดเองยาวๆ"). A far mic
                    # cannot separate loud echo from a person, so hold is off
                    # there; half-duplex still drops the mic while she speaks.
                    "hold_speech": hold_speech,
                    "hold_floor": settings.hold_speech_floor,
                }
                # VOICE_PACE (app/voice_pace.py): the pace her voice plays at, for the pages' story engine (its
                # rates are of her voice as Gemini speaks it). Only when one is set: every `ready` as it was at 1.0.
                from app import voice_pace

                if voice_pace.pace() != 1.0:
                    ready["voice_pace"] = voice_pace.pace()
                # Tap-to-ask topics (app/quick_asks.py), the robot face only:
                # the sales-room desk page's `ready` stays exactly as it was.
                self._robot_face_claim = robot_face
                if robot_face:
                    from app import quick_asks

                    asks = quick_asks.for_page(self.profile, settings.project_name)
                    if asks is not None:
                        ready["quick_asks"] = asks
                if robot_face and self.profile == "ceremony" and settings.ceremony_face_black:
                    # CEREMONY_FACE_BLACK (owner 25 Nov "ให้มันดำไปเลย"): the chest screen plain black, no film
                    ready["face_black"] = True
                elif robot_face and self.profile == "ceremony" and settings.ceremony_face_film:
                    # The ceremony's film on the chest screen too (app/face_film.py): the face page's frame
                    # enters with this one-time ticket (face_mirror.view does not pass `ready`'s extras on)
                    from app import face_film

                    film = face_film.ticket()
                    if film:
                        ready["film_ticket"] = film
                        if settings.ceremony_face_film_scale < 1:
                            ready["film_scale"] = round(settings.ceremony_face_film_scale, 2)
                if self._offline:
                    # OFFLINE_FALLBACK: the face says so in its status pill
                    # (an honest "Offline mode", not a Gemini-sounding Ready).
                    ready["offline"] = True
                # ARRAY_MIC (docs/emma-array-mic-2026-11-02.md): whether this
                # page goes without its mic. None with the switch off or on any
                # page but the robot face with an APK that can: `ready` as before.
                mic_offer = await self._array_mic_offer(provider, echo_barge, hold_speech)
                if mic_offer is not None:
                    ready["array_mic"] = mic_offer == ""
                    if mic_offer:
                        from app import array_audio as _array_audio

                        ready["array_mic_why"] = mic_offer
                        # "call" = the page holds the array for this call only
                        ready["array_mic_scope"] = _array_audio.offer_scope(mic_offer)
                await self._send_json(ready)
                self._open_array_and_enhancer(provider, echo_barge, hold_speech, mic_offer=mic_offer)

                up = asyncio.create_task(self._browser_to_provider())
                down = asyncio.create_task(self._provider_to_browser())
                unanswered = asyncio.create_task(self._resume_after_silence())
                jobs = {up, down, unanswered}
                # A normal voice call does not imply a handshake. The camera
                # greeting requests it in events.announce; an explicit spoken
                # request reaches the fixed request_handshake tool instead.
                # Only when it is switched on. These tasks race under
                # FIRST_COMPLETED, so a task that returns immediately ends
                # the session immediately — with IDLE_TIMEOUT_S unset (the
                # default) an "off" watcher hung up on every guest the
                # instant they connected. A disabled feature must not be
                # present as a task at all.
                #
                # The canva follower had this exact bug five lines below the
                # comment describing it: `_follow_canva` returns immediately
                # when CANVA_URL is blank, and it sat in the race
                # unconditionally. The gallery machine never saw it — its
                # CANVA_URL is always set — so it waited for the first
                # profile with no presentation screen, where every session
                # died at "ready". Found by simulating exactly that.
                # ...and never under MULTI_SESSION: the Canva window is the
                # machine's, and N testers' sessions each polling and
                # narrating one shared window is the two-clocks bug times N.
                if settings.canva_url and settings.canva_poll_s > 0 and not settings.multi_session:
                    jobs.add(asyncio.create_task(self._follow_canva()))
                if settings.idle_timeout_s or self.summoned or settings.focus_enabled:
                    jobs.add(asyncio.create_task(self._close_when_nobody_is_there()))
                # Engagement (attention cue, invitation from denials, the
                # goodbye): in the race because the goodbye ends the call,
                # and only when one of them is on — it never returns
                # otherwise (the FIRST_COMPLETED lesson two blocks up).
                if self._wants_engagement_watch():
                    jobs.add(asyncio.create_task(self._engagement_watch()))
                # An offline call that fell back on its own ends at the first
                # quiet moment once the link is back, so the next dial is
                # Gemini (`_offline_until_online`). Only then in the race --
                # a watcher that is not needed must not be a task at all.
                if self._offline and self._offline_first != "asked":
                    jobs.add(asyncio.create_task(self._offline_until_online()))
                _done, pending = await asyncio.wait(
                    jobs, return_when=asyncio.FIRST_COMPLETED,
                )
                self._note_end_from(_done)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

        except ProviderError as exc:
            await self._report_failed_dial(exc, time.monotonic() - dial_started)
        except Exception:
            logger.exception("voice session failed")
            self._note_end("internal")
            # Never str(exc) on the page: an internal error's text can hold
            # anything the code had in hand, a guest's words included.
            await self._send_json({"type": "error", "code": "internal",
                                   "message": "ระบบขัดข้อง — ลองใหม่อีกครั้ง"})
        finally:
            # Nothing is in flight on a closed line: a set left non-empty
            # here would park announcements on this session's ghosts.
            self._clear_tools_in_flight("session_end")
            self._flush_call_debug()
            if getattr(self, "_array_tap", None) is not None:
                self._array_tap.report()
                if self._array_tap.was_sole:
                    from app import array_audio

                    array_audio.loop_watch_stop()
            self.metrics.finish("session_closed")
            active.reset(metrics_token)
            for name in ("_nudge_task", "_respeak_task", "_ears_task", "_invite_task",
                         "_follow_up_task"):
                task = getattr(self, name, None)
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            speech_gestures.on_closed(self)
            ears = getattr(self, "_call_ears", None)
            if ears is not None:
                # What the in-call ear cost on THIS machine's event loop —
                # the robot's own number, not the PC's (app/call_wake.py).
                cost = ears.report()
                logger.info("in-call wake word: %.0fs of audio, %s ms per second, %d hit(s)",
                            cost["audio_s"], cost["ms_per_s"], cost["hits"])
                turnlog.record("focus_wake_cpu", **cost)
            if getattr(self, "_is_robot", False):
                # The robot's socket is gone. `app_gone` existed for this
                # and nothing called it (found 2026-09-01): the state said
                # "connected" until the next restart, every walk command
                # went down a socket that no longer existed and came back
                # "ok". The robot itself, if mid-walk, keeps walking —
                # that is the app's job to stop, and the reason the app
                # must cancel navigation on its own when the link drops.
                from app.tools import robot_link

                robot_link.app_gone()
            try:
                await self.ws.close()
            except Exception:
                pass

    # ---- why a call ended, and a dial that failed (26 Oct, bad network) ----

    #: session_end.reason for the task that finished first, by its coroutine,
    #: when that task did not say more itself (`_note_end` -- the first cause
    #: wins). 20 Oct's two calls lost to Google read heard -> session_end with
    #: nothing between; five robot sessions ended <20 s after an unanswered
    #: question, and the turn log could not say why.
    _ENDED_BY = {
        "_browser_to_provider": "browser", "_provider_to_browser": "upstream",
        "_resume_after_silence": "silence_watch", "_follow_canva": "canva",
        "_close_when_nobody_is_there": "idle_timeout", "_engagement_watch": "goodbye",
        "_offline_until_online": "network_back",
    }

    def keep_line(self) -> None:
        """Somebody's approach is using this line (face_approach): its idle clock counts from now.
        Not `_idle_from` (one writer, and it means a greeting turn) nor `_last_heard_at` (nobody was
        heard). When the approach stops calling it, the ordinary rules end the line."""
        self._kept_at = time.monotonic()

    def open_ears(self, why: str) -> None:
        """A summoned call hears from now, not after its greeting (SUMMONED_HOLD_MAX_S): the walk up
        to somebody (face_approach), whose greeting comes at the stop and whose "หยุด" comes before it."""
        self._ears_opened_early = True
        if getattr(self, "_ears_closed_until", None) is not None:
            self._ears_closed_until = None
            turnlog.record("ears_open", greeted=False, why=why)

    def _note_end(self, reason: str) -> None:
        """Why this call is ending (a category, never text). First cause
        wins: the pump that saw the socket close says it before the race
        notices the pump returned."""
        if not getattr(self, "_end_reason", None):
            self._end_reason = reason

    def _note_end_from(self, done) -> None:
        names = []
        for task in done:
            coro = task.get_coro() if hasattr(task, "get_coro") else None
            names.append(getattr(coro, "__name__", ""))
        order = list(self._ENDED_BY)
        for name in sorted(names, key=lambda n: order.index(n) if n in order else len(order)):
            self._note_end(self._ENDED_BY.get(name, "watcher"))

    async def _report_failed_dial(self, exc: Exception, took_s: float) -> None:
        """The dial failed: a category for the turn log and the page, the
        detail for the console only.

        Audit 26 Oct: the page got `str(exc)` -- resolver and host detail on
        the robot's public screen for a moment, then the socket closed and
        the face's pill said "Ready" while she could not talk. The page now
        gets `category` (network / quota / auth / permission / provider) and
        a fixed line; the robot face draws its own English from the category
        and keeps it after the close. The console had nothing at all before:
        the exception text only ever went to the page."""
        kind = _provider_failure_kind(exc)
        # A dial's error, before a word was spoken: host, close code, reason.
        logger.warning("could not open the voice session (%s, %.1fs): %s", kind, took_s,
                       str(exc)[:300])
        turnlog.record("provider_error", category=kind, ms=round(took_s * 1000))
        self._note_end("dial_failed")
        key = "GEMINI_API_KEY" if self.provider_name == "gemini" else "OPENAI_API_KEY"
        await self._send_json({"type": "error", "code": "provider_error", "category": kind,
                               "message": DIAL_FAILED_TEXT.get(kind, DIAL_FAILED_TEXT["provider"])
                               .format(key=key)})

    # ---- OFFLINE_FALLBACK: choosing the offline voice (docs/emma-offline-mode.md) ----
    #
    # Two ways a call becomes offline, both only with the switch on and only
    # for a Gemini call: the link is already known down (net_health's
    # hysteresis: two failures in a row, or two failed DIALS in a row and the
    # back-off not over) -- no 10 s dial to wait on; or this
    # call's own dial failed for the network -- the same page socket gets the
    # offline voice instead of an error and a close. Either way the call ends
    # at a quiet moment once the link answers again, so the next dial is
    # Gemini: fixed lines and stories are a backup, never the better Emma.

    def _ceremony_keep_choice(self) -> bool:
        """CEREMONY_OFFLINE_KEEP applies to this call: the switch on, the ceremony profile, the robot
        face, Gemini (app/ceremony_offline.py `applies`). Off: False without importing anything."""
        if not settings.ceremony_offline_keep:
            return False
        from app import ceremony_offline

        headers = getattr(self.ws, "headers", None) or {}
        return ceremony_offline.applies(self.profile, self.provider_name,
                                        "EmmaRobot/" in (headers.get("user-agent", "") or ""))

    def _offline_first_choice(self) -> str | None:
        if not settings.offline_fallback:
            return None                    # off: net_health is never imported
        if getattr(self, "_ceremony_keep", False):
            return None                    # the ceremony's keeper decides for itself (no listening backup)
        if self.provider_name == "offline":
            return "asked"
        if self.provider_name != "gemini":
            return None
        from app import net_health

        if net_health.is_offline():
            return "net_state"
        # Two failed Gemini dials in a row: the link may answer a probe and
        # still refuse every Live dial (review 26 Oct) -- wait out the
        # back-off with the backup instead of another 10 s deaf dial.
        return "dial_backoff" if net_health.dial_backoff_left() > 0 else None

    def _offline_dial(self, provider, instructions: str, dial_kwargs: dict):
        """What run() enters: the provider itself (switch off, a non-Gemini
        call, or already offline), or the dial that can fall back."""
        if (self._offline_first or not settings.offline_fallback
                or self.provider_name != "gemini" or getattr(self, "_ceremony_keep", False)):
            return provider
        return _OfflineFallbackDial(
            self, provider,
            lambda: get_provider("offline", self.voice, instructions, **dial_kwargs))

    async def _should_go_offline(self, exc: Exception, took_s: float) -> bool:
        """The Gemini dial failed: is it the network's fault? By the failure's
        category first; any other category is asked of the network itself
        (one probe, NET_PROBE_TIMEOUT_S) -- a quota or a refused key on a link
        that answers stays the error it was, and is reported as before."""
        from app import net_health

        kind = _provider_failure_kind(exc)
        net_health.note_dial_failure(kind)
        if kind != "network" and await net_health.probe_now():
            return False
        logger.warning("could not open the voice session (%s, %.1fs): %s -- opening the "
                       "offline voice on the same line", kind, took_s, str(exc)[:300])
        # The dial's own row, as `_report_failed_dial` writes it, plus where
        # the call went instead (categories and numbers only).
        turnlog.record("provider_error", category=kind, ms=round(took_s * 1000),
                       fallback="offline")
        turnlog.record("offline_fallback", why="dial", category=kind)
        return True

    #: An offline call the link has come back for ends after this long with
    #: nobody speaking, tapping, or hearing her -- a guest mid-question or
    #: watching her answer keeps the backup until they pause.
    OFFLINE_RETURN_QUIET_S = 10.0
    #: How often the watcher looks, and how often it asks the network itself.
    OFFLINE_WATCH_S = 1.0
    OFFLINE_RECHECK_S = 10.0

    def _offline_quiet_s(self, now: float) -> float | None:
        """Seconds of quiet, or None while anybody is mid-turn: a voice, an
        answer owed, her audio still playing."""
        if self._guest_speaking() or self._reply_owed(now):
            return None
        audible = self._array_audible_until(now)
        if audible > now:
            return None
        return now - max(self._last_heard_at, audible, getattr(self, "_quick_ask_at", -1e9))

    async def _offline_until_online(self) -> None:
        """End this offline call at its first quiet moment once the link
        answers, with the frame an idle call ends on (the page hangs up the
        same way, and on the robot the standing line rings again -- online).

        Not left to IDLE_TIMEOUT_S: a guest who keeps talking keeps an idle
        timeout away forever, and would be served fixed lines all afternoon
        while Gemini was reachable again. Asked of the network, not inferred:
        while net_health still says OFFLINE its background prober moves the
        state (two answers in a row); without a prober (NET_PROBE_S=0), or
        when the state never left ONLINE (one failed dial), this asks.

        Never inside a dial back-off (net_health.DIAL_BACKOFF_S): there the
        probe answering is exactly what has been wrong -- ending the call on
        it was the all-day loop the review reproduced (dial fails, backup,
        probe OK, hang up, dial fails ...)."""
        from app import net_health

        asked_at = -1e9
        while True:
            await asyncio.sleep(self.OFFLINE_WATCH_S)
            now = time.monotonic()
            quiet = self._offline_quiet_s(now)
            if quiet is None or quiet < self.OFFLINE_RETURN_QUIET_S:
                continue
            if net_health.health.offline() and settings.net_probe_s > 0:
                continue
            if net_health.dial_backoff_left() > 0:
                continue
            if now - asked_at < self.OFFLINE_RECHECK_S:
                continue
            asked_at = now
            if (not await net_health.probe_now() or net_health.health.offline()
                    or net_health.dial_backoff_left() > 0):
                continue
            # the probe took time: somebody may have started talking
            now = time.monotonic()
            quiet = self._offline_quiet_s(now)
            if quiet is None or quiet < self.OFFLINE_RETURN_QUIET_S:
                continue
            logger.info("the network is back -- ending the offline call at a quiet moment "
                        "(%.0fs) so the next one is Gemini", quiet)
            turnlog.record("offline_end", reason="network_back", quiet_s=round(quiet))
            self._note_end("network_back")       # before the frame the page hangs up on
            await self._send_json({"type": "idle_timeout", "quiet_s": round(quiet)})
            return

    #: Seconds between microphone reports during a call.
    MIC_REPORT_S = 5.0
    #: Peak below this is room noise, not a voice (same bar as the standby
    #: ears' SPEECH — one number for "is anybody talking" on both paths).
    MIC_SPEECH = 0.02

    def _mic_report(self, pcm16: bytes) -> None:
        """Say what the call's microphone is sending, every few seconds.

        The standby ears have had this since the day "เรียกแล้วไม่เกิดอะไรขึ้น"
        could not be diagnosed; the call never did, and on 2026-08-31 the
        same blindness came back one door over: the camera greeted, the
        browser's bytes reached this pump (`ears_open` logged), and then
        nothing — no `vad floor` line, no `heard`, the owner "พูดไม่ได้
        สั่งอะไรไม่ได้เลย". A page sending all-zero PCM (another stream
        still holding the device — the wake ears, in a handover), a
        microphone too far to register, and a Silero that never opened
        are three different repairs that leave the same empty log. This
        line separates them. Three verdicts, the standby's three, plus
        one the standby cannot need: a real microphone never reads an
        exact zero, so peak=0.0000 is not "quiet" — it is a second
        stream, and the fix is a reload, not a louder voice.
        """
        import math

        import numpy as np

        samples = np.frombuffer(pcm16, dtype="<i2").astype("float32") / 32768.0
        if not len(samples):
            return
        rms = math.sqrt(float((samples * samples).sum()) / len(samples))
        peak = float(np.abs(samples).max())
        st = getattr(self, "_mic_probe", None)
        gate = getattr(self.provider, "_vad_gate", None)
        if st is None:
            st = self._mic_probe = {"at": time.monotonic(), "peak": 0.0,
                                    "sum": 0.0, "n": 0, "zero": 0,
                                    "segs0": getattr(gate, "segments", None), "open": False}
        if getattr(gate, "in_speech", False):
            st["open"] = True
        st["peak"] = max(st["peak"], rms)
        st["sum"] += rms
        st["n"] += 1
        if peak == 0.0:
            st["zero"] += 1
        now = time.monotonic()
        if now - st["at"] < self.MIC_REPORT_S:
            return
        avg = st["sum"] / st["n"]
        segs = getattr(gate, "segments", None)
        # Segments opened in THIS window, not since the call began: the
        # cumulative count read "speech level reached -- look at Gemini's
        # side" for 43 s of speech-level audio on 28 Oct (robot, media room)
        # while not one segment opened -- the tester then asked whether she could hear.
        start = st.get("segs0")
        fresh = (segs - start) if isinstance(segs, int) and isinstance(start, int) else segs
        if st["zero"] == st["n"]:
            # Measured 2026-09-01: the browser's track read live and
            # unmuted, the stream was the standby's own handed over, and
            # the device was delivering nothing to ANY program (WASAPI,
            # MME, WDM-KS all frameless). The fix was below the browser —
            # hence check-mic.cmd, which asks the device directly.
            verdict = ("DIGITAL SILENCE — every sample is exactly zero. A real "
                       "microphone never reads that. Run check-mic.cmd: if the "
                       "device shows NO FRAMES there too, it is the microphone "
                       "itself (mute button, replug the USB, reboot) — no page "
                       "reload or setting can help")
            if getattr(getattr(self, "_array_tap", None), "was_sole", False):
                # ARRAY_MIC: the page's frames ARE zeros (a silent clock); a
                # window of nothing else means the array sent nothing usable
                # -- the tap hands the mic back after ARRAY_MIC_DEAF_S.
                verdict = ("DIGITAL SILENCE — the call is on the mic array alone "
                           "(ARRAY_MIC) and the array sent nothing usable in this "
                           "window (or Emma was audible throughout): see "
                           "array_report / array_mic_handback")
            elif _array_held_by_app():
                # Measured on the robot 2026-10-10: the Bothlent array gives
                # Android one capture stream; with the app's 8-channel DOA
                # capture open first, the WebView's call mic read exact zeros
                # for the whole call — and the line above sent the reader to
                # a .cmd that does not exist on a robot.
                verdict = ("DIGITAL SILENCE — the robot app is holding the mic "
                           "array (DOA_ENABLED): this array gives Android one "
                           "capture stream, so the page's mic reads zeros. Set "
                           "DOA_ENABLED=false and restart")
        elif st["peak"] < self.MIC_SPEECH:
            verdict = ("too quiet to be speech — room noise only. Move closer, "
                       "or raise " + ("ARRAY_AUDIO_GAIN (the call is on the mic array)"
                                      if getattr(getattr(self, "_array_tap", None), "was_sole", False)
                                      else "CALL_MIC_BOOST") + " in .env")
        elif segs == 0:
            verdict = ("speech level reached but Silero opened no segment — "
                       "the detector, not the microphone")
        elif fresh == 0 and not st.get("open"):
            verdict = ("speech level reached but no segment opened in this window — "
                       "the detector or a door (vad floor / focus rows), not the microphone")
        else:
            verdict = "speech level reached — if nothing is heard, look at Gemini's side"
        logger.info("call audio: avg=%.4f peak=%.4f (speech >= %.2f)%s — %s",
                    avg, st["peak"], self.MIC_SPEECH,
                    "" if segs is None else f" | vad segments={segs}", verdict)
        # Numbers only, into the turn log: the console is the one thing a
        # screenshot never contains, and the first report of this line
        # (2026-09-01) arrived as exactly that — a screenshot.
        tap = getattr(self, "_array_tap", None)
        # ARRAY_MIC: these levels are the array's (after ARRAY_AUDIO_GAIN), not
        # the page mic's every threshold was tuned on -- the row says so, so a
        # reader never compares the two scales by accident. Off: the row as before.
        source = ({"source": "page" if tap.handed_back else "array",
                   "gain": settings.array_audio_gain}
                  if getattr(tap, "was_sole", False) else {})
        turnlog.record("mic_report", avg=round(avg, 4), peak=round(st["peak"], 4),
                       zero_frames=st["zero"], frames=st["n"], vad_segments=segs,
                       new_segments=fresh, verdict=verdict.split(" — ")[0][:40], **source)
        st.update(at=now, peak=0.0, sum=0.0, n=0, zero=0, segs0=segs,
                  open=bool(getattr(gate, "in_speech", False)))

    # ---- the robot's array as the call's ears (ARRAY_AUDIO, app/array_audio.py) ----

    async def _array_mic_offer(self, provider, echo_barge: bool, hold_speech: bool) -> str | None:
        """ARRAY_MIC: "" = this call hears with the array alone (the page
        runs a silent source); a reason = it cannot, and the page takes its
        mic after the app let go -- for this CALL (a transient reason: the
        page's own bridge hold, freed when the call's mic stops) or for the
        app run (array_audio.FINAL_REASONS: `array_release` here and the
        page's bridge release); None = not this page's business (`ready`
        unchanged).

        The array must be live when `ready` goes out, waited for up to
        ARRAY_MIC_START_WAIT_S: "the page enters the mode only when the
        stream is live" -- and a call that starts without the array keeps
        the page's mic until it ends (a standing line can stay open long),
        so a few hundred ms of an app still opening the array are worth
        waiting for."""
        from app import array_audio

        offer = array_audio.sole_offer(
            self, input_rate=getattr(provider, "input_sample_rate", 16000),
            barge_in=echo_barge, hold_speech=hold_speech)
        if offer is None:
            return None
        if offer == "":
            ok, why = await array_audio.wait_sole(settings.array_mic_start_wait_s)
            if ok:
                return ""
            offer = why
        scope = array_audio.offer_scope(offer)
        logger.info("array mic not used for this %s (%s) — the page takes its mic",
                    "app run" if scope == "run" else "call", offer)
        turnlog.record("array_mic_handback", phase="start", why=offer, scope=scope)
        if scope == "run":
            # final: the app lets go until it restarts (an old page's JS never
            # asks it to). A call-scoped hold is the page's own ask through its
            # bridge -- it must not count on this link being up (no_link).
            await array_audio.request_release(offer)
        return offer

    def _open_array_and_enhancer(self, provider, echo_barge: bool, hold_speech: bool,
                                 mic_offer: str | None = None) -> None:
        """Both off (the default): neither attribute is set to anything but
        None and the page's bytes go up exactly as before. ARRAY_MIC: a
        sole tap when the array is this call's ears, no tap at all when the
        page took its mic (the app let go of the array for its whole run)."""
        from app import array_audio

        self._play_until = 0.0
        if mic_offer is None:
            self._array_tap = array_audio.tap_for(
                self, input_rate=getattr(provider, "input_sample_rate", 16000),
                barge_in=echo_barge, hold_speech=hold_speech)
        elif mic_offer == "":
            self._array_tap = array_audio.Tap(sole=True)
            self._array_tap.on_handback = self._array_handback
            array_audio.loop_watch_start()     # stops in the session's finally
        else:
            self._array_tap = None
        self._enhancer = None
        if settings.enhance_enabled:
            from app import enhance

            self._enhancer = enhance.for_session(getattr(provider, "input_sample_rate", 16000))

    #: After a guarded stretch ends, how long the frames' loudness is still watched (and only
    #: watched): what the room said back AFTER the tail is the number the tail is set from.
    ROOM_ECHO_WATCH_S = 0.6

    def _room_echo_guard(self, data: bytes) -> bytes | None:
        """The room's speakers play her voice later than the robot's own (room_screens.
        echo_tail_s): until that long after her voice ended by the server's clock, the mic
        frame is silence. With the local VAD gate that is zeros of the same length (the
        ceremony's deaf mic: an open segment closes cleanly, the pre-roll keeps nothing of
        her echo); with server-side detection it is None = nothing sent (gemini.send_audio's
        own rule: silence sent upstream is still a stream to judge).

        One turn-log row per stretch, numbers only: `peak` over the whole stretch, `after` =
        inside the tail itself, `post` = the ROOM_ECHO_WATCH_S after the tail (heard as it
        came) -- a `post` as loud as `after` says the tail is too short. On the robot face
        the page drops frames itself while she plays and 0.35 s after, so the stretch's
        frames are the tail's from +0.35 s."""
        from app import room_screens

        until = getattr(self, "_play_until", 0.0) or 0.0
        tail = room_screens.echo_tail_s() if until else 0.0
        now = time.monotonic()
        held = getattr(self, "_room_echo", None)
        if tail > 0 and now < until + tail:
            if held is None or held.get("ended") is not None:
                if held is not None:
                    self._room_echo_row(held)             # a new reply began inside the watch
                held = self._room_echo = {"frames": 0, "peak": 0.0, "after": 0.0, "post": 0.0,
                                          "tail": tail, "ended": None}
            rms = _frame_rms(data)
            held["frames"] += 1
            held["peak"] = max(held["peak"], rms)
            if now >= until:                              # her voice has ended: what the tail itself heard
                held["after"] = max(held["after"], rms)
            if getattr(self.provider, "_vad_gate", None) is None:
                return None
            return bytes(len(data))
        if held is not None:
            if held["ended"] is None:
                held["ended"] = now
            if now - held["ended"] < self.ROOM_ECHO_WATCH_S:
                held["post"] = max(held["post"], _frame_rms(data))
            else:
                self._room_echo = None
                self._room_echo_row(held)
        return data

    def _room_echo_row(self, held: dict) -> None:
        turnlog.record("room_echo_guard", frames=held["frames"], peak=round(held["peak"], 4),
                       after=round(held["after"], 4), post=round(held["post"], 4), tail_s=held["tail"])

    def _note_playback(self, seconds: float) -> None:
        """Reply audio handed to the page plays back to back from the moment
        it arrives (the page's playHead): the server's own clock of when
        Emma may still be audible, for the array, which has no AEC."""
        now = time.monotonic()
        self._play_until = max(getattr(self, "_play_until", 0.0), now) + seconds

    def _array_audible_until(self, now: float) -> float:
        """When Emma stops being audible by the server's clock: her reply
        bytes playing back to back, or the page's reported audio lead. 0 =
        she has not spoken on this call."""
        lead = display.remaining_lead()
        return max(getattr(self, "_play_until", 0.0), now + lead if lead > 0 else 0.0)

    def _array_speaking(self, now: float) -> bool:
        """Emma may be audible: her reply bytes are still playing by the
        server's clock, or the page reports an audio lead, plus the tail."""
        return now < self._array_audible_until(now) + settings.array_audio_echo_tail_s

    def _array_frame(self, page: bytes) -> bytes:
        """The page frame, or the array's audio in its place (never both)."""
        verified = robot_face_link.is_robot_face(self)
        if not verified and not self._array_tap.sole:
            return page                 # ROBOT_FACE_TOKEN set and no hello yet
        # ARRAY_MIC: an unverified page gets no array audio either, but its
        # frames are a silent clock -- so the tap counts it as deaf and hands
        # the mic back to it (never to the app: `_array_handback`).
        now = time.monotonic()
        gate = getattr(self.provider, "_vad_gate", None)
        in_speech = getattr(gate, "in_speech", None) if gate is not None else None
        audible = self._array_audible_until(now)
        return self._array_tap.frame(page, now, speaking=self._array_speaking(now),
                                     in_speech=in_speech, audible_until=audible or None,
                                     verified=verified)

    def _array_handback(self, why: str) -> None:
        """ARRAY_MIC: the array delivered nothing for ARRAY_MIC_DEAF_S. The
        page swaps its silent source for its own mic (`array_mic_lost`) for
        the rest of THIS call -- after asking the app, through its bridge, to
        hold the array (emma-face:mic:hold:deaf) and waiting for the capture
        to END; it frees the app when the call's mic is stopped. Nothing goes
        to the app from here (lead's review, 2 Nov): a call-scoped hold is
        the page's own ask and must not count on the link, the app counts
        deaf holds per run itself (the 3rd is a release), and a page that
        merely claims the robot's user agent has no bridge to the app."""

        async def tell() -> None:
            await self._send_json({"type": "array_mic_lost", "why": why})

        try:
            # held: a task nobody references may be collected mid-send
            self._handback_task = asyncio.get_running_loop().create_task(tell())
        except RuntimeError:
            logger.warning("array mic hand-back outside the event loop — the page was not told")

    def _call_debug_feed(self, pcm16: bytes) -> None:
        """Roll the last CALL_DEBUG_MAX_S of call-mic audio into a buffer.

        Off unless CALL_DEBUG=true. The call path writes no audio otherwise
        (turnlog is numbers only) — this is the WAKE_DEBUG equivalent for a
        live call, so the near-field floor (VAD_MIN_RMS) can be tuned by ear
        against front-vs-side recordings. It is customer speech on disk;
        data/call_debug is gitignored and this stays off outside a mic-chase.
        What is captured is exactly what the provider receives (post the
        browser mic chain) — i.e. what Gemini actually hears.
        """
        if not settings.call_debug:
            return
        buf = getattr(self, "_call_cap", None)
        if buf is None:
            buf = self._call_cap = bytearray()
        buf.extend(pcm16)
        cap = max(1, settings.call_debug_max_s) * CALL_DEBUG_RATE * 2
        if len(buf) > cap:
            del buf[:len(buf) - cap]

    def _flush_call_debug(self) -> None:
        """Write the buffered call audio at session end; newest few kept."""
        buf = getattr(self, "_call_cap", None)
        self._call_cap = None
        if not buf:
            return
        import wave

        try:
            CALL_DEBUG_DIR.mkdir(parents=True, exist_ok=True)
            path = CALL_DEBUG_DIR / time.strftime("call-%Y%m%d-%H%M%S.wav")
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(CALL_DEBUG_RATE)
                w.writeframes(bytes(buf))
            for old in sorted(CALL_DEBUG_DIR.glob("call-*.wav"))[:-CALL_DEBUG_KEEP]:
                old.unlink(missing_ok=True)
            logger.info("call debug: wrote %s (%.1fs of call audio)",
                        path.name, len(buf) / 2 / CALL_DEBUG_RATE)
        except Exception:
            logger.exception("call debug: could not write clip")

    # ---- listening focus (docs/listening-focus-2026-10-09.md) ----

    def _watch_segments(self, provider) -> None:
        """Ask the provider to report every closed speech segment, when focus
        or voice prints want them. Both off (the default): not even asked.

        Loud when it cannot: FOCUS_ENABLED with no local segmenter means
        `may_open` is never asked — the switch is on and nothing changes,
        the misconfiguration shape this project keeps paying for.
        """
        from app import focus

        want_focus = focus.enabled()
        want_voice = bool(settings.voiceprint_enabled)
        if not (want_focus or want_voice):
            return
        watch = getattr(provider, "watch_segments", None)
        ok = bool(watch(self._segment_closed, keep_audio=want_voice)) if watch else False
        if not ok:
            logger.warning("FOCUS_ENABLED / VOICEPRINT_ENABLED need VAD_MODE=local "
                           "(and its model): this session has no local speech "
                           "segments, so neither can see anything")
            turnlog.record("focus_unavailable", why="no_local_vad")

    def _segment_closed(self, gate_segment: int, t0: float, t1: float,
                        pcm16: bytes) -> str | None:
        """A speech segment just closed; called on the audio path by the
        provider, before the end-of-turn signal. Returns the speaker note to
        send ahead of it, or None.

        Attribution first, the voice print second: `focus.observe_voice`
        for this segment must arrive after `focus.segment_closed` made the
        segment known. The print itself runs on the voice-print thread —
        nothing here may wait on a model.
        """
        from app import focus

        segment = next(_SEGMENT_IDS)       # unique per process, see _SEGMENT_IDS
        note = None
        mine = getattr(self, "_focus_epoch", None)
        if mine is not None and mine != focus.epoch():
            # Superseded: a newer session reset focus while this one is still
            # unwinding. Its last segment belongs to no conversation — not the
            # new one's attribution, not the new one's voice clusters.
            return None
        if focus.enabled():
            label = focus.segment_closed(segment, t0, t1, epoch=mine)
            if (label is not None and settings.focus_speaker_labels
                    and getattr(self, "profile", "") != "translator"):
                note = focus.context_note(label)
        if settings.voiceprint_enabled and pcm16:
            _voiceprints.submit(segment, t0, t1, pcm16)
        return note

    #: With focus on, a conversation nobody faces any more ends after this
    #: long without a guest heard — instead of IDLE_TIMEOUT_S (120 s on the
    #: robot) of hearing whoever walks past. Only when the camera is
    #: delivering: a dead camera is not an empty room. Cheap to be early:
    #: on the robot the standing line rings a fresh line at once, so the
    #: person who comes back is heard straight away — only the previous
    #: visitor's words leave the model's context, which is the point.
    FOCUS_AWAY_S = 30.0

    # ---- engagement: behave like an established reception robot ----
    #
    # Owner, 9 Oct 2026: "ลองปรับให้เหมือนหุ่นต้อนรับอื่นให้ดีที่สุด". Focus
    # (app/focus.py) decides what is heard; this is the session's half — what
    # the robot DOES about it: hear its name from outside the lens, invite the
    # caller in, look at whoever speaks, and say goodbye to somebody who walked
    # off mid-conversation. Every switch is off by default and needs
    # FOCUS_ENABLED; off, none of these methods is reached and no task exists.
    # Anything the robot says by itself goes through `events.announce` (waits
    # for the ear, re-checks relevance after the wait, one at a time).

    #: The invitation names a side only past this many degrees off-axis.
    INVITE_SIDE_MIN_DEG = 15.0
    #: An invitation whose cause is older than this by the time everything
    #: queued before it has been heard is not said: "please step in" thirty
    #: seconds after the call is a sentence to whoever is there now.
    INVITE_STALE_S = 30.0
    #: `_quiet_moment`: a guest who just finished is owed a reply for at most
    #: this long (the model may choose silence), and the whole wait is
    #: bounded by QUIET_WAIT_S.
    REPLY_OWED_S = 8.0
    QUIET_WAIT_S = 20.0
    #: The watcher's tick — also the attention cue's top rate (4 a second).
    ENGAGE_TICK_S = 0.25
    #: The attention cue is resent only when the bearing moved this much:
    #: the page smooths, so finer steps are traffic and nothing else.
    ATTEND_STEP_DEG = 3.0
    #: Her voice may still be in the room this long after the server's clock
    #: says the last byte played: Android's output latency (~0.1-0.3 s, see
    #: `_array_frame`) plus a margin, so a goodbye's last syllable is not cut.
    AUDIBLE_TAIL_S = 0.5
    #: A voice at the door (opened or denied, `focus.last_voice_at`) this
    #: recent = somebody is talking now. Denied frames are asked about every
    #: 20 ms while they are loud, so a pause longer than this is a pause.
    VOICE_RECENT_S = 0.6
    #: Longest the goodbye waits for itself to be heard before ending the call.
    GOODBYE_HEARD_MAX_S = 15.0

    def _she_is_audible(self, now: float) -> bool:
        """Emma's reply may still be playing: the page's reported audio lead
        (index.html sends one) or, where the page sends none — the robot face,
        voice-preview.html — the server's own clock of reply bytes played back
        to back from arrival (`_note_playback`), plus AUDIBLE_TAIL_S.

        Review 10 Oct: engagement leaned on `events.announce`'s audio wait,
        which reads `display.remaining_lead()` — always 0 on the robot face. The
        invitation then went in while her answer to the caller was still being
        generated (client content mid-reply interrupts it — the Live API's own
        rule), and the goodbye's `idle_timeout` closed the page's AudioContext
        the moment the goodbye was GENERATED: nobody ever heard it.
        """
        until = self._array_audible_until(now)
        return bool(until) and now < until + self.AUDIBLE_TAIL_S

    async def _until_she_is_heard(self, max_wait: float) -> None:
        """Until her queued voice has played out (`_she_is_audible`), bounded."""
        deadline = time.monotonic() + max(0.0, max_wait)
        while time.monotonic() < deadline and self._she_is_audible(time.monotonic()):
            await asyncio.sleep(0.1)

    def _open_call_ears(self, provider) -> None:
        """FOCUS_WAKE: the name inside a camera-opened call (app/call_wake.py).

        Only where it can change anything: rule 2 (a face in front) binds only
        a summoned call with FOCUS_REQUIRE_FACE, and only a local VAD gate
        ever asks focus at all. The model loads off the event loop; until it
        has, the call simply has no ear for the name (fail open per input).
        """
        from app import focus

        if not (settings.focus_wake and focus.enabled() and self.summoned
                and settings.focus_require_face):
            return
        if getattr(provider, "_vad_gate", None) is None:
            return                       # _watch_segments has already said why
        self._ears_task = asyncio.create_task(
            self._load_call_ears(getattr(provider, "input_sample_rate", 16000)))

    async def _load_call_ears(self, rate: int) -> None:
        from app import call_wake

        try:
            spotter = await asyncio.to_thread(call_wake.load)
        except Exception:
            logger.exception("in-call wake word could not load")
            return
        if spotter is not None:
            self._call_ears = call_wake.CallEars(spotter, rate)

    def _hear_name(self, pcm16: bytes) -> None:
        """Feed the call's ear; on the name, open focus's out-of-view window
        and, for a caller nobody can see, ask for the invitation."""
        try:
            hit = self._call_ears.feed(pcm16)
        except Exception:
            logger.exception("in-call wake word failed — off for this call")
            self._call_ears = None
            return
        if not hit:
            return
        from app import focus

        if self._she_is_audible(time.monotonic()):
            # Her own voice saying her own name ("เอ็มม่าค่ะ") through a mic
            # with no echo cancelling. Half-duplex pages send nothing while
            # she plays; a page that does must not open the room to itself.
            # Not `display.remaining_lead()` alone: the robot face page — the
            # only one this ear runs for — never reports a lead (review 10 Oct).
            turnlog.record("focus_wake", ignored="own_voice")
            return
        info = focus.heard_name(time.monotonic())
        if settings.focus_invite and info["camera"] and not info["in_view"]:
            self._schedule_invite(info["bearing"], "name")

    def _guest_speaking(self) -> bool:
        """Somebody is talking right now: a segment is open, or focus was just
        asked about a voice — allowed or DENIED. A voice focus refused never
        opens a segment, and reading "no segment" as "silence" said the goodbye
        over a guest asking with their face in a brochure (review 10 Oct)."""
        gate = getattr(getattr(self, "provider", None), "_vad_gate", None)
        if getattr(gate, "in_speech", False):
            return True
        from app import focus

        voice = focus.last_voice_at()
        return voice is not None and time.monotonic() - voice < self.VOICE_RECENT_S

    def _reply_owed(self, now: float) -> bool:
        """The guest finished a segment and no reply audio has come yet.

        The window `events.announce` cannot see: between a guest's
        activity_end and the first chunk of the answer (~1.2 s measured) the
        audio queue is empty and turn_idle is set, so an announcement sent
        then lands while the model is generating — the robot talking over
        its own answer, the barge-in bug again."""
        provider = getattr(self, "provider", None)
        ended = getattr(provider, "_speech_ended_at", None)
        if ended is None or getattr(provider, "_replied_since_end", True):
            return False
        return now - ended < self.REPLY_OWED_S

    async def _quiet_moment(self) -> None:
        """Until nobody is mid-sentence, no answer is owed and her own answer
        has been heard (bounded). The last one is announce's job everywhere
        but the robot face, whose page reports no audio lead — and an owed
        answer that has only STARTED is still being generated there."""
        deadline = time.monotonic() + self.QUIET_WAIT_S
        while time.monotonic() < deadline:
            now = time.monotonic()
            if not (self._guest_speaking() or self._reply_owed(now)
                    or self._she_is_audible(now)):
                return
            await asyncio.sleep(0.2)

    def _schedule_invite(self, bearing: float | None, why: str) -> None:
        """One invitation at a time, at most one per FOCUS_INVITE_EVERY_S —
        per ROBOT, not per line (`focus.claim_invite`): the standing line
        rings a fresh line seconds after the last one ends, and a per-line
        limit restarted with every ring (review 10 Oct)."""
        from app import focus

        task = getattr(self, "_invite_task", None)
        if task is not None and not task.done():
            return
        now = time.monotonic()
        if not focus.claim_invite(now, settings.focus_invite_every_s):
            turnlog.record("focus_invite", sent=False, why=why, reason="rate")
            return
        self._invite_at = now
        self._invite_task = asyncio.create_task(self._invite(bearing, why, now))

    async def _invite(self, bearing: float | None, why: str, since: float) -> None:
        """Pepper's BasicAwareness in words: the caller is outside the zone,
        so tell them where the zone is. Never over her own sentence or the
        guest's (`_quiet_moment`, then announce's own waits)."""
        from app import events, focus

        await self._quiet_moment()

        def still_relevant() -> bool:
            now = time.monotonic()
            if now - since > self.INVITE_STALE_S:
                return False
            away = focus.engaged_age()
            # Camera dead: stepping in front would not make them heard.
            # Somebody engaged now: they came in (or are being served).
            if away is None or away < max(0.5, float(settings.focus_hold_s)):
                return False
            # The name was heard but nobody was, after it: a detector false
            # fire, or a caller who said nothing more — no sentence to an
            # empty room for it (the window it opened is all it gets).
            if why == "name" and self._last_heard_at <= since:
                return False
            # Still talking (the caller, the guest), or her answer still
            # playing on a page that reports no lead: not over either.
            return not (self._guest_speaking() or self._she_is_audible(now))

        await events.announce(_invite_text(bearing, why), source="focus_invite",
                              still_relevant=still_relevant)

    def _wants_engagement_watch(self) -> bool:
        from app import focus

        if not focus.enabled():
            return False
        return bool(settings.focus_attention or settings.head_follow
                    or (settings.focus_goodbye and self.summoned)
                    or (settings.focus_invite and settings.focus_invite_denied_n > 0
                        and self.summoned and settings.focus_require_face))

    async def _engagement_watch(self) -> None:
        """The attention cue, the invitation from denials, the goodbye.

        Races under FIRST_COMPLETED, so it returns only when the goodbye has
        ended the call; one failing tick is logged and the next one runs.
        """
        from app import focus

        failed_at = float("-inf")
        while True:
            await asyncio.sleep(self.ENGAGE_TICK_S)
            now = time.monotonic()
            try:
                if settings.focus_attention:
                    await self._send_attention(now)
                if settings.head_follow:
                    await self._turn_head(now)
                if (settings.focus_invite and settings.focus_invite_denied_n > 0
                        and not _ceremony_now()
                        and self.summoned and settings.focus_require_face
                        and (getattr(self, "_greeting_turn_seen", False)
                             or getattr(self, "_ever_heard", False))):
                    # Only once this line holds a conversation. On a virgin
                    # standing line (all day, nobody greeted) voices denied
                    # again and again from one side are the staff chatting
                    # beside the robot that focus exists to ignore — and the
                    # invitation itself un-virgins the line, which the idle
                    # rule then ends and the standing line re-rings: an
                    # invitation into the same chat every half minute
                    # (review 10 Oct). A caller by NAME is not gated here.
                    bearing = focus.calling_out_of_view(now, settings.focus_invite_denied_n)
                    if bearing is not None:
                        self._schedule_invite(bearing, "voice")
                if (settings.focus_goodbye and self.summoned
                        and not self._goodbye_done and self._left_mid_conversation(now)):
                    self._goodbye_done = True              # once per call
                    if await self._say_goodbye():
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                if now - failed_at > 60.0:
                    failed_at = now
                    logger.exception("engagement watcher tick failed")

    async def _send_attention(self, now: float) -> None:
        """Furhat's gaze: the bearing the face should turn to, to the robot's
        own face page only (the one with the mascot), only when it moved."""
        if not robot_face_link.is_robot_face(self):
            return
        from app import focus

        cue = focus.attention(now)
        bearing = None if cue["bearing"] is None else float(cue["bearing"])
        if bearing is not None and cue.get("source") != "doa":
            # A face's bearing is in the HEAD camera's degrees; the mascot is
            # on the chest screen, which does not turn. With HEAD_FOLLOW the
            # head turns toward the person and their camera bearing shrinks
            # to ~0, so the mascot looked straight ahead while the head looked
            # at them (found 2 Nov, docs/emma-multi-person-2026-11-02.md).
            # The person stands at camera bearing + head pan. offset_deg() is
            # (0, 0) with HEAD_FOLLOW off: the cue is what it always was. The
            # array's direction does not turn with the head (head_follow.py).
            from app import head_follow

            pan = head_follow.offset_deg()[0]
            if pan:
                bearing += pan
        bearing = None if bearing is None else round(bearing, 1)
        last = self._attention_sent
        if last is not _UNSENT:
            if bearing is None and last is None:
                return
            if (bearing is not None and last is not None
                    and abs(bearing - last) < self.ATTEND_STEP_DEG):
                return
        self._attention_sent = bearing
        await self._send_json({"type": "attention", "bearing": bearing,
                               "source": cue["source"]})

    async def _turn_head(self, now: float) -> None:
        """The robot's real head toward the same cue (HEAD_FOLLOW), the
        robot face's call only -- a desk page has no head to turn."""
        if not robot_face_link.is_robot_face(self):
            return
        if self._head_follow is None:
            from app import head_follow

            self._head_follow = head_follow.HeadFollow(self)
        await self._head_follow.tick(now)

    def _left_mid_conversation(self, now: float) -> bool:
        """The person this camera-opened call was with walked away from it.

        All of: greeted and heard (a conversation happened); a face was
        engaged during THIS call and none has been for FOCUS_GOODBYE_AFTER_S
        (never under FOCUS_HOLD_S — a glance is not a leave); nobody heard
        since they went (a caller by name out of view is still talking to
        her); and they were heard within FOCUS_AWAY_S before going — after a
        long silence it was not a conversation they walked out of."""
        from app import focus

        if not (getattr(self, "_greeting_turn_seen", False)
                and getattr(self, "_ever_heard", False)):
            return False
        after = max(float(settings.focus_hold_s), float(settings.focus_goodbye_after_s))
        away = focus.engaged_age(now)
        if away is None or away < after:
            return False                    # camera dead, or still here
        if away >= now - getattr(self, "_began_at", now):
            return False                    # nobody engaged during this call
        left_at = now - away
        heard_at = self._last_heard_at
        if heard_at > left_at:
            return False
        voice = focus.last_voice_at()
        if voice is not None and voice > left_at:
            # A voice at the door since the face went, even one focus
            # refused: the guest reading a brochure (face lost) asking a
            # question, a child under the lens, the guest a step to the side.
            # Not a walk-away to say goodbye to and hang up on (review 10 Oct).
            return False
        return left_at - heard_at <= self.FOCUS_AWAY_S

    async def _say_goodbye(self) -> bool:
        """Say a brief goodbye, then end the call. True = the call ended.

        The reception norm (a robot does not go on answering the room after
        its guest left): one sentence through announce, and then the line
        closes — the standing line rings a fresh one, so the next visitor
        meets a model with no previous visitor in its context. If they come
        back while she says it, the conversation simply goes on.
        """
        from app import events, focus

        heard_at = self._last_heard_at

        def still_gone() -> bool:
            away = focus.engaged_age()
            return (away is not None and away >= max(0.5, float(settings.focus_hold_s))
                    and self._last_heard_at == heard_at and not self._guest_speaking())

        def may_say() -> bool:
            # Not over her own answer still playing (the robot face reports
            # no audio lead, so announce's own wait cannot see it).
            return still_gone() and not self._she_is_audible(time.monotonic())

        await self._quiet_moment()
        if not await events.announce(GOODBYE_TEXT, source="focus_goodbye",
                                     still_relevant=may_say):
            return False
        idle = getattr(self, "turn_idle", None)
        if idle is not None:
            try:
                await asyncio.wait_for(idle.wait(), timeout=events.TURN_WAIT_S)
            except asyncio.TimeoutError:
                pass
        # Heard, not generated: `idle_timeout` makes the page end the call and
        # close its AudioContext, so ending at turn_complete cut the goodbye
        # before a word of it played on the robot face (review 10 Oct).
        await self._until_she_is_heard(self.GOODBYE_HEARD_MAX_S)
        if not still_gone() or self._she_is_audible(time.monotonic()):
            turnlog.record("focus_goodbye", ended=False)
            return False
        quiet = round(time.monotonic() - self._last_heard_at)
        logger.info("the guest walked away mid-conversation — said goodbye, ending the call")
        turnlog.record("focus_goodbye", ended=True)
        turnlog.record("idle_timeout", quiet_s=quiet, why="left")
        # Before the frame: the page hangs up on it, and on the robot (server
        # on 127.0.0.1) its close can beat this task back to the race.
        self._note_end("goodbye")
        await self._send_json({"type": "idle_timeout", "quiet_s": quiet})
        from app.tools import slides

        try:
            await slides.shutdown_display()
        except Exception:
            logger.exception("could not close the display after the goodbye")
        return True

    def _greeting_turn_done(self) -> None:
        """The first completed turn of a summoned session is its greeting.

        `turn_complete` means the model stopped *generating*; the browser
        still has the whole greeting queued (the model writes 4-6x faster
        than it speaks). The ears open when that queue runs dry — the same
        clock every screen already waits on — and not one moment earlier,
        because with HALF_DUPLEX the browser is muting its mic until then
        anyway; the server hold just closes the window *before* playback
        that the browser cannot see.
        """
        # getattr, like `_silent_block_seen` below: tests build sessions
        # with __new__ and drive this pump without __init__ ever running.
        if getattr(self, "_greeting_turn_seen", False):
            return
        closed = getattr(self, "_ears_closed_until", None)
        if closed is None:
            # The ears are already open. Only one case is still a greeting:
            # a summoned line nobody has spoken on — the standing line,
            # whose 10 s hold a mic frame ended long ago, greeted by the
            # camera minutes or hours later. Returning here (as this did
            # until review 10 Oct) left the greeted line "virgin": never
            # idled, re-greetable, and once the guest spoke ended by the
            # 30 s ABANDON rule instead of IDLE_TIMEOUT_S. A turn on a line
            # somebody already spoke on is an answer, not a greeting.
            # ...and a line face_approach opened its ears on before the stop (`open_ears`): chatter
            # heard on the way made it "used", and its greeting was never counted -- the line then
            # lived by the 30 s ABANDON rule, not IDLE_TIMEOUT_S (review 6 Nov).
            if not (getattr(self, "summoned", False)
                    and (not getattr(self, "_ever_heard", False) or getattr(self, "_ears_opened_early", False))):
                return
        self._greeting_turn_seen = True
        now = time.monotonic()
        # The idle clock starts when the greeting has been HEARD, not at the
        # dial: a standing line is dialled hours before its greeting, and
        # `_last_heard_at` (guest speech only) still held the dial time —
        # the first idle tick after the greeting hung up on a guest who had
        # not had a breath to answer (probe 10 Oct). Not `_last_heard_at`:
        # that clock is guest speech and nothing else.
        self._idle_from = max(now + display.remaining_lead(),
                              self._array_audible_until(now))
        if closed is not None:
            self._ears_closed_until = min(closed, now + display.remaining_lead())

    async def _nav_unlock(self, event: dict) -> None:
        """`{type: "nav_unlock", pin}` from the robot face's นำทาง slot.

        Finding #23: the unlock that lets ROBOT_NAV_VOICE=unlocked start a
        walk by voice is bound to THIS session, not to an IP. Only the robot
        face may send it (robot_face_link.is_robot_face — the user agent, and
        the face token when one is set); the wrong-PIN lockout is still keyed
        by the TCP peer, inside robot_nav.unlock.
        """
        from app import robot_nav

        if not robot_face_link.is_robot_face(self):
            logger.info("nav_unlock from a page that is not the robot face — ignored")
            await self._send_json({"type": "nav_unlock_result", "ok": False,
                                   "reason": "หน้านี้ไม่ใช่หน้าจอหุ่น"})
            return
        client = getattr(getattr(self.ws, "client", None), "host", None) or ""
        try:
            result = robot_nav.unlock(event.get("pin"), client, session=self)
        except robot_nav.PinError as exc:
            await self._send_json({"type": "nav_unlock_result", "ok": False,
                                   "reason": exc.reason, "status": exc.status})
            return
        await self._send_json({"type": "nav_unlock_result", **result})

    # ---- browser -> provider ----

    async def _browser_to_provider(self) -> None:
        try:
            while True:
                message = await self.ws.receive()
                if message.get("type") == "websocket.disconnect":
                    self._note_end("browser_closed")
                    return

                if (data := message.get("bytes")) is not None:
                    if self._ears_closed_until is not None:
                        if time.monotonic() < self._ears_closed_until:
                            continue
                        self._ears_closed_until = None
                        logger.info("summoned session: greeting %s — listening now",
                                    "heard" if self._greeting_turn_seen
                                    else "never came (hold expired)")
                        turnlog.record("ears_open",
                                       greeted=self._greeting_turn_seen)
                    if getattr(self, "_array_tap", None) is not None:
                        data = self._array_frame(data)
                        if not data:
                            continue
                    if getattr(self, "_enhancer", None) is not None:
                        data = self._enhancer.process(data)
                        if not data:
                            continue
                    self._mic_report(data)
                    self._call_debug_feed(data)
                    # the room's copy of her own voice (ROOM_SCREEN_ECHO_TAIL_S): before the
                    # name ears too -- her own "Emma" out of the room's speakers is not a call
                    data = self._room_echo_guard(data)
                    if data is None:
                        continue
                    if getattr(self, "_call_ears", None) is not None:
                        # Before the gate sees this frame: a hit here opens
                        # focus's window in time for the gate's question on
                        # this very frame, so "Emma, ..." in one breath is
                        # heard with its pre-roll (FOCUS_WAKE).
                        self._hear_name(data)
                    await self._send_mic(data)
                    continue

                if (text := message.get("text")) is not None:
                    try:
                        event = json.loads(text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                        continue
                    if event.get("type") == "stop":
                        self._note_end("stop")
                        return
                    if event.get("type") == "barge_in":
                        # A camera-summoned call normally holds its ears until
                        # the greeting is heard. EmmaJoke's browser first
                        # ducks the speaker and confirms a person is still
                        # speaking; only then may that person interrupt the
                        # greeting. The later mic frames must not be dropped
                        # by the original summoned hold.
                        if (self.summoned and self.profile == "joke"
                                and self._ears_closed_until is not None):
                            self._ears_closed_until = None
                            turnlog.record("ears_open", greeted=False, why="barge_in")
                        continue
                    if event.get("type") == "display.render_ack":
                        from app import plan_display

                        session_id = turnlog.session_id.get()
                        if session_id:
                            plan_display.receive_ack(session_id, event)
                        continue
                    if event.get("type") == "client_metric":
                        self.metrics.client(event)
                        continue
                    if event.get("type") == "head_look_ack":
                        # The app's answer to a head look, relayed by the
                        # robot face (app/head_follow.py): what the head IS
                        # doing. Only this call's controller reads it, and it
                        # whitelists the fields itself.
                        if (self._head_follow is not None and robot_face_link.is_robot_face(self)
                                and len(text) <= 256):
                            self._head_follow.ack(event)
                        continue
                    if event.get("type") == "speaker_volume_ack":
                        # The app's answer to a volume step (app/speaker_volume.py), relayed by the robot
                        # face: matched to the waiting tool call by seq, fields whitelisted there.
                        if robot_face_link.is_robot_face(self) and len(text) <= 256:
                            from app import speaker_volume

                            speaker_volume.receive(self, event)
                        continue
                    if event.get("type") == "quick_ask":
                        await self._quick_ask(event)
                        continue
                    if event.get("type") == "open_app_result":
                        # The robot face's answer to the ceremony's handoff (app/ceremony.py
                        # `handoff`: it asked this page to open the Emma Event app). Only the
                        # call that was asked counts; the module checks that itself.
                        if len(text) <= 512:
                            from app import ceremony

                            ceremony.open_app_result(self, event)
                        continue
                    if event.get("type") == "story_report":
                        self._story_report(event.get("report"))
                        continue
                    if event.get("type") == "mic_state":
                        # The browser half of the `call audio:` report:
                        # which device, whether the OS muted it, whether
                        # the stream was handed over from standby or
                        # opened fresh. Numbers and a device name only.
                        logger.info("call mic (%s): %r muted=%s state=%s handed=%s",
                                    event.get("why"), event.get("label"),
                                    event.get("muted"), event.get("state"),
                                    event.get("handed"))
                        turnlog.record("mic_state", why=event.get("why"),
                                       muted=bool(event.get("muted")),
                                       state=event.get("state"),
                                       handed=bool(event.get("handed")))
                        if event.get("why") == "call_open":
                            turnlog.record("mic_device", **mic_device_row(event))
                        # The mic button (voice-preview.html toggleMute): the
                        # turn log's only record of a press (5 Nov: what the
                        # owner reported could only be inferred from gaps).
                        # ...and the camera's line under a hold: waiting for its greeting
                        # (muted) and after it (open). Review 6 Nov: the waiting line never told,
                        # so it was held open for ever as an unused standing line, and the phone
                        # read the hold, not the mic, while the greeted call's mic was open.
                        if event.get("why") in ("mute_tap", "hold_waiting", "hold_greeting", "hold_expired"):
                            self._page_muted = bool(event.get("muted"))
                            # A person's tap in this call, or the camera's waiting line: greeter tells them apart.
                            self._page_muted_why = event.get("why") if self._page_muted else None
                        continue
                    if event.get("type") == "audio_lead":
                        # How far the browser's audio queue runs ahead of the
                        # guest's ear. The other screens wait that long before
                        # switching, or they show the next slide while the
                        # robot is still talking about the last one.
                        display.set_audio_lead(event.get("ms", 0))
                        continue
                    if event.get("type") == "nav_unlock":
                        # The staff PIN typed on the robot face, over the
                        # face's own socket (finding #23): the HTTP unlock
                        # was keyed by client IP, and under adb reverse the
                        # robot and every browser on the server PC are all
                        # 127.0.0.1. Never logged with the PIN.
                        await self._nav_unlock(event)
                        continue
                    if (event.get("type") in robot_contracts.INBOUND_TYPES
                            or event.get("type") == "face_hello"):
                        # The face page relaying the Android app: acks,
                        # status, caps, and its token hello. One module owns
                        # these frames (design §2a); it checks that this
                        # socket is the robot face, the frame size and every
                        # id, and drops what fails. The raw size goes along
                        # because the limit is on what arrived, not on what
                        # survived parsing.
                        robot_face_link.receive(self, event,
                                                raw_size=len(text.encode("utf-8")))
                        continue
                    if event.get("type") == "robot_ready":
                        # The Android app on the robot identifying itself, and
                        # reporting which POIs its own map actually contains.
                        # The robot is the authority on that — the points were
                        # made by walking it there once — so this is the only
                        # place `KNOWN_PLACES` comes from.
                        #
                        # "A browser never sends this" was the whole guard
                        # until 2026-09-01. It is true of the page this
                        # project ships and of nothing else: any client on
                        # the LAN holding WS_TOKEN (it is in every browser's
                        # URL) could send it, become "the robot", and take
                        # every walk command. So the robot carries its own
                        # credential, and no ROBOT_TOKEN configured means no
                        # socket is ever the robot.
                        from app.tools import robot_link

                        if (not settings.robot_token
                                or event.get("token") != settings.robot_token):
                            logger.warning("robot_ready ignored — %s",
                                           "ROBOT_TOKEN is not set on this server"
                                           if not settings.robot_token
                                           else "wrong token")
                            turnlog.record("robot_rejected",
                                           why="no_server_token" if not settings.robot_token
                                           else "bad_token")
                            continue
                        if not robot_link.app_connected(event.get("places")):
                            logger.warning("robot_ready ignored — invalid places")
                            continue
                        self._is_robot = True
                        turnlog.record("robot_ready",
                                       places=len(robot_link.KNOWN_PLACES))
                        continue
                    if event.get("type") == "robot_arrived":
                        # Sent when the SDK's navigation callback fires, long
                        # after the tool call that started the walk returned.
                        # Only from the socket that proved it is the robot,
                        # and only while a walk is pending (`arrived` checks
                        # that half) — an arrival from anywhere else is a
                        # turn injected into the conversation by a stranger.
                        from app.tools import robot_link

                        if not getattr(self, "_is_robot", False):
                            logger.warning("robot_arrived ignored — this socket "
                                           "never sent an accepted robot_ready")
                            continue
                        place = event.get("place")
                        ok = event.get("ok")
                        if await robot_link.arrived(place, ok):
                            turnlog.record("robot_arrived", place=place, ok=ok)
                        continue
                    if event.get("type") == "played":
                        # Browser reporting how much reply audio it actually
                        # played before the guest cut in. Only OpenAI needs it
                        # for truncation -- but the page has STOPPED her voice
                        # (a tap over her, a barge-in): the server's playback
                        # clock ends now too. Gemini sends no `interrupted`
                        # once generation is done, so without this the next
                        # answer was queued behind audio nobody heard and the
                        # reply window, follow-up and idle hold all ran late
                        # (review 13 Oct).
                        self._play_until = min(getattr(self, "_play_until", 0.0), time.monotonic())
                        truncate = getattr(self.provider, "truncate", None)
                        if truncate is not None:
                            await truncate(int(event.get("heard_ms", 0)))
        except (WebSocketDisconnect, RuntimeError):
            self._note_end("browser_closed")
            return
        except Exception:
            logger.exception("browser->provider pump failed")
            self._note_end("mic_pump_failed")
        finally:
            await self._mic_queue_close()

    # ---- the mic's own sender (MIC_SEND_QUEUE) ----

    #: How long a pump that ends waits for the frames still queued to go up (the last words before a close).
    MIC_FLUSH_S = 1.0

    async def _send_mic(self, data: bytes) -> None:
        """One mic frame to the provider. MIC_SEND_QUEUE off: awaited here, as before. On: queued for `_mic_sender`, so
        a stalled send never holds the face socket's reader (and every message behind it: the body's acks). Full =
        the oldest frame goes (counted, logged once per call). A sender that failed fails the pump here, as the
        awaited send did (`mic_pump_failed`)."""
        size = int(settings.mic_send_queue or 0)
        if size <= 0:
            await self.provider.send_audio(data)
            return
        task = getattr(self, "_mic_task", None)
        if task is not None and task.done():
            task.result()                                # (raises what the sender met; a cancel = CancelledError)
        q = getattr(self, "_mic_q", None)
        if q is None or task is None:
            q = self._mic_q = asyncio.Queue(maxsize=size)
            self._mic_dropped = 0
            self._mic_task = asyncio.get_running_loop().create_task(self._mic_sender(q))
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            try:
                q.get_nowait()
                q.task_done()
            except asyncio.QueueEmpty:
                pass
            q.put_nowait(data)
            self._mic_dropped = getattr(self, "_mic_dropped", 0) + 1
            if self._mic_dropped == 1:
                logger.warning("mic: the upstream is not taking frames -- the oldest are dropped (%d queued)", size)
                turnlog.record("mic_queue_full", size=size)

    async def _mic_sender(self, q: asyncio.Queue) -> None:
        while True:
            data = await q.get()
            try:
                await self.provider.send_audio(data)
            finally:
                q.task_done()

    async def _mic_queue_close(self) -> None:
        """The pump ended: what is queued goes up (at most MIC_FLUSH_S), then the sender stops. Never raises."""
        task, q = getattr(self, "_mic_task", None), getattr(self, "_mic_q", None)
        self._mic_task = self._mic_q = None
        if task is None:
            return
        try:
            if q is not None and not task.done():
                await asyncio.wait_for(q.join(), self.MIC_FLUSH_S)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass
        except Exception:                                # noqa: BLE001 -- the call is ending anyway
            logger.debug("mic: flushing the queue at the pump's end", exc_info=True)
        if not task.done():
            task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):      # noqa: BLE001 -- (its failure was the pump's already)
            pass
        dropped = getattr(self, "_mic_dropped", 0)
        if dropped:
            turnlog.record("mic_queue_dropped", frames=dropped)

    # ---- provider -> browser ----

    async def _provider_to_browser(self) -> None:
        try:
            async for event in self.provider.events():
                if settings.turn_idle_tracks_tools:
                    self.prune_tools_in_flight()
                if event.kind == "speech_stopped":
                    self.metrics.speech_end(event.text or "provider_vad_event")
                    if getattr(self, "_robot_face_claim", False):
                        # The robot face shows "thinking" the moment the guest
                        # is heard to have finished (owner, 10 Oct: "ความเร็ว
                        # การตอบ"): measured, ~1.1 s pass from here to her first
                        # audio, and a face frozen in "listening" for that long
                        # reads as not having heard. A cue, not a turn: the desk
                        # page never gets it and its frames are unchanged.
                        await self._send_json({"type": "heard_end"})
                    continue
                if event.kind == "usage":
                    self.metrics.usage(event.data or {})
                    continue
                if event.kind in {"assistant_transcript", "tool_call"}:
                    self.metrics.ensure()
                if event.kind == "audio" and event.audio:
                    if (turn_id := self.metrics.audio()) is not None:
                        await self._send_json({"type": "metric_turn", "turn_id": turn_id})
                    self._sent_audio_ms += (
                        len(event.audio) / 2 / self.provider.output_sample_rate * 1000
                    )
                    # Every session, not only with the array tap: the robot
                    # face page (voice-preview.html) never reports an audio
                    # lead, so `display.remaining_lead()` is 0 there and this
                    # is the only clock of her voice that engagement can read
                    # (`_she_is_audible`). Arithmetic only; with no array tap
                    # and engagement off nothing reads it.
                    self._note_playback(len(event.audio) / 2 / self.provider.output_sample_rate)
                    # Her arms while she talks (SPEECH_GESTURES, robot face
                    # only, off by default): paced from the clock just moved.
                    speech_gestures.on_audio(self)
                    await self.ws.send_bytes(event.audio)
                    if self._mirrored():
                        face_mirror.publish_audio(event.audio)

                elif event.kind == "speech_started":
                    self.metrics.finish("new_speech")
                    self.metrics.pending_end = None
                    self._guest_started_turn()
                    # Close the question the moment a voice starts, not when
                    # the transcript lands. A guest thinking out loud through
                    # "เอ่อ... เคยมาค่ะ ตอนเด็กๆ" takes several seconds, and
                    # the grace timer must not expire and start the next slide
                    # over the top of them mid-sentence.
                    from app.tools import slides

                    slides.answer_received()
                    await self._send_json({"type": "speech_started"})
                    # The guest's own words never reach the robot's screen —
                    # a public misreading of "ปิดไฟ" as "bit fire" makes a
                    # working robot look broken, and Emma reads phone numbers
                    # back out loud. An indicator says the same thing safely.
                    await display.set_phase("listening")

                elif event.kind == "interrupted":
                    self.metrics.finish("interrupted")
                    self._sent_audio_ms = 0.0
                    # The page stops her audio on this message: so does the
                    # array's playback clock (its tail still runs).
                    self._play_until = min(getattr(self, "_play_until", 0.0), time.monotonic())
                    speech_gestures.on_interrupted(self)
                    live_subtitle.cut()                    # the hall's Thai line of her live answer comes down (CEREMONY_LIVE_SUBTITLE_TH)
                    self._spoke_this_turn = False
                    self._said_this_turn = ""
                    # A barge-in mid-tour is a pause, not a skip: keep the deck
                    # on the current slide so the advance nudge resumes it
                    # rather than stepping over a slide nobody finished hearing.
                    from app.tools import slides

                    slides.pause_for_barge_in()
                    # Same reason `pause_for_barge_in` exists, one screen
                    # over: the queue holds words nobody heard, and the
                    # chest screen must not finish the sentence for her.
                    display.drop_unheard()
                    await self._send_json({"type": "interrupted"})
                    await display.set_phase("listening")

                elif event.kind == "resumed":
                    # Picked the session back up past the duration cap. The
                    # model is connected and idle; if a tour was running, it
                    # needs telling to carry on. `_nudge_tour_if_stalled`
                    # already checks everything that matters, except that it
                    # normally requires the model to have spoken this turn —
                    # and across a reconnect there was no turn at all.
                    logger.info("provider resumed — checking whether a tour is owed")
                    # A resumed model is idle with no turn to finish; calls
                    # of the old connection will never report back.
                    self._clear_tools_in_flight("resumed")
                    self._spoke_this_turn = True
                    await self._nudge_tour_if_stalled()
                    self._spoke_this_turn = False

                elif event.kind == "turn_complete":
                    if getattr(self, "_said_private", 0):
                        self._said_private = 2
                    self.metrics.finish()
                    self._note_ceremony_answer(None)       # live-first slide picker: her answer is complete
                    live_subtitle.end_turn()               # ...and the hall's Thai line ends after its last sentence
                    # she may have answered a question about a language in it
                    # (app/talk_lang.py `_held`): the menu's button follows
                    await self._show_held_language()
                    # Evidence line for "ทำงานแต่ไม่มีเสียง" mornings
                    # (2026-08-27, page parked overnight): a transcript with
                    # (almost) no audio behind it. When a silent morning
                    # shows NO silent_turn lines, the audio did reach the
                    # browser and the fault is the machine's output device —
                    # identical on screen, opposite fixes.
                    if self._spoke_this_turn and self._sent_audio_ms < 200:
                        turnlog.record("silent_turn",
                                       audio_ms=round(self._sent_audio_ms))
                    audio_ms, self._sent_audio_ms = self._sent_audio_ms, 0.0
                    display.end_turn()
                    self._greeting_turn_done()
                    if self._spoke_this_turn or audio_ms >= 200:
                        # The guest's reply window (FOCUS_REPLY_WINDOW_S)
                        # starts when her voice has played out -- the server's
                        # own playback clock, since the robot face reports no
                        # audio lead (`remaining_lead` reads 0 there).
                        from app import focus

                        now = time.monotonic()
                        focus.her_turn_ended(max(now + display.remaining_lead(),
                                                 getattr(self, "_play_until", 0.0) or 0.0),
                                             epoch=getattr(self, "_focus_epoch", None))
                    idle = getattr(self, "turn_idle", None)
                    if idle is not None:
                        if settings.turn_idle_tracks_tools and getattr(
                                self, "_tools_in_flight", None):
                            # gemini-3.8 sends turn_complete before (13/15)
                            # or during its tool call; the turn is not over
                            # until the tool's own reply completes, so an
                            # announcement here would land inside that gap.
                            self._idle_held_by_tools = True
                        else:
                            idle.set()
                            self._idle_held_by_tools = False
                    await self._send_json({"type": "turn_complete"})
                    if (getattr(self, "_screen_owed", False) and not getattr(self, "_screen_staged", False)
                            and (self._spoke_this_turn or audio_ms > 0)):
                        # The page clears its stage on this same event; the
                        # story's taps go with it -- but only for an answer
                        # that said something. Audit 27 Oct: a turn with no
                        # reply at all (a bare "ค่ะ" dropped by SILENCE_BARE_ACK,
                        # 3.8's empty turn before its tool call) wiped the
                        # story the guest was looking at, taps and all.
                        self._story_taps = set()
                    await self._offer_choices()
                    await self._nudge_tour_if_stalled()
                    self._maybe_schedule_follow_up()
                    self._spoke_this_turn = False
                    if getattr(self, "_silent_block_seen", False):
                        self._silent_block_seen = False
                        if not getattr(self, "_respeak_fired", False):
                            # Once per user turn: if the retry also comes
                            # back as a block, asking a third time is a loop,
                            # not a fix. Re-armed when the user next speaks.
                            self._respeak_fired = True
                            self._respeak_task = asyncio.create_task(self._respeak_silent_block())

                elif event.kind == "user_transcript":
                    # A separate ASR caption of the guest audio. Gemini's
                    # conversational model consumes the audio directly, so
                    # this text can be wrong even when Emma understood and
                    # answered the spoken request correctly. Keep it useful
                    # for diagnostics without treating it as model truth.
                    turnlog.record("heard", text=event.text or "")
                    self._guest_text = (getattr(self, "_guest_text", "") + " " + (event.text or ""))[-300:]
                    self._note_floor()
                    # Kept so the destructive slide tools can check whether
                    # anybody asked for what they are about to do. See
                    # `app/heard.py` — this is the field that decides. Per
                    # session too, with its time, for the body/nav guards.
                    _utt = (event.data or {}).get("utterance_id")
                    heard.record(event.text or "", session=self,
                                 utterance_id=_utt if isinstance(_utt, str) else None)
                    # EVENT_GREET_BACK: "สวัสดี" / "Hello Emma" from a guest = the handshake too (app/greet_back.py)
                    greet_back.heard(self, event.text or "", _utt if isinstance(_utt, str) else None)
                    self._note_ceremony_words()       # "ตอบสด": the host's topic on the event screen
                    # Somebody is in the room. Only guest speech resets the
                    # idle clock — the robot narrating to nobody is the case
                    # the timer exists to end, and it is busy throughout.
                    self._last_heard_at = time.monotonic()
                    self._ever_heard = True
                    self._respeak_fired = False
                    payload = {"type": "user_transcript", "text": event.text or ""}
                    utterance_id = (event.data or {}).get("utterance_id")
                    if isinstance(utterance_id, str):
                        payload["utterance_id"] = utterance_id
                    await self._send_json(payload)
                    await self._show_held_language()

                elif event.kind == "assistant_transcript":
                    if (event.text or "").strip():
                        self._spoke_this_turn = True
                    # A big atomic chunk full of newlines is text the model
                    # wrote but never voiced — spoken words stream in tiny
                    # word-sized pieces (measured: ≤13 chars). Three rap
                    # verses on 2026-08-26 arrived exactly this shape, on
                    # screen and silent.
                    _chunk = event.text or ""
                    if _chunk.count("\n") >= 2 and len(_chunk) >= 40:
                        self._silent_block_seen = True
                        turnlog.record("silent_block", chars=len(_chunk))
                    if getattr(self, "_said_private", 0) or getattr(self, "_guest_named", False):
                        # The name is in here, spelled however the transcript spells it. `_guest_named`: a booth
                        # guest's name went beside a tool result of this call (app/guest_name.py `hand_over`,
                        # EVENT_GUEST_NAMES) -- she may say it in any answer from then on.
                        turnlog.record("said", text="", withheld=True, chars=len(event.text or ""))
                    else:
                        turnlog.record("said", text=event.text or "")
                    self._said_since_guest = (getattr(self, "_said_since_guest", "") + (event.text or ""))[-400:]
                    self._said_this_turn = (getattr(self, "_said_this_turn", "") + (event.text or ""))[-400:]
                    self._note_ceremony_answer(event.text or "")   # live-first slide picker: her words (app/ceremony_follow.py)
                    live_subtitle.feed(event.text or "")           # hall's Thai subtitle of HER words (never the host's): off = returns at once
                    await self._send_json({"type": "assistant_transcript", "text": event.text or ""})
                    # ...and to the robot's own screen, which unlike this tab
                    # is being read by the guest — so it goes through the
                    # audio clock instead of straight out. See app/display.py.
                    await display.say(event.text or "")
                    await display.set_phase("speaking")

                elif event.kind == "reconnected":
                    # The transport rotated without a go_away (gemini.py's
                    # silent rejoin). Nothing for the browser; calls of the
                    # old connection will never report back.
                    self._clear_tools_in_flight("reconnect")

                elif event.kind == "tool_dropped":
                    self._tool_finished(event, dropped=True)
                    self._tool_mark(event, opened=False)

                elif event.kind == "tool_call":
                    self._floor_until = 0.0              # they asked for something (_note_floor)
                    self._tool_started(event)
                    self._tool_mark(event, opened=True)
                    # Review 12 Oct: a follow-up must not land while a tool runs
                    # (gemini-3.8 completes a turn BEFORE its call; with
                    # TURN_IDLE_TRACKS_TOOLS off nothing else holds it). The
                    # answer stays pending: the tool's spoken reply re-arms it.
                    self._follow_up_gen = getattr(self, "_follow_up_gen", 0) + 1
                    turnlog.record("tool", name=event.text or "")
                    await self._send_json({"type": "tool_call", "name": event.text or ""})

                elif event.kind == "tool_result":
                    self._tool_finished(event, dropped=False)
                    self._tool_mark(event, opened=False)
                    # Failures get a line of their own. 2026-08-26 16:26:
                    # play_youtube failed live ("มีข้อผิดพลาดนิดหน่อยค่ะ"),
                    # the same call worked from a fresh process minutes
                    # later, and the log held only the tool's *name* — the
                    # transient error had no evidence anywhere, which is the
                    # WAKE_DEBUG lesson again. Error text is tool-authored,
                    # never guest speech, so it is safe to keep.
                    _res = event.data or {}
                    if isinstance(_res, dict) and (
                        _res.get("ok") is False or "error" in _res
                    ):
                        turnlog.record(
                            "tool_error", name=event.text or "",
                            error=str(_res.get("error")
                                      or _res.get("message") or _res)[:200])
                    payload = {
                        "type": "tool_result",
                        "name": event.text or "",
                        "result": event.data or {},
                    }
                    # Mirror the slide into the conversation window too. With
                    # only /display showing it, running a presentation with no
                    # second window open looked like nothing happened at all.
                    data = event.data or {}
                    changed_screen = isinstance(data, dict) and (
                        "slide" in data or "now_showing" in data or data.get("cleared")
                    )
                    if changed_screen:
                        from app.tools import slides

                        payload["slide"] = slides.current_slide()
                        payload["displays"] = display.client_count()
                        # The audio lead at the instant the picture changed is
                        # the whole answer to "ทำไมภาพมาก่อนเสียง" — reading it
                        # afterwards is too late, it has already drained.
                        shown = payload["slide"] or {}
                        turnlog.record(
                            "screen",
                            tool=event.text or "",
                            slide=shown.get("id"),
                            position=shown.get("position"),
                            audio_lead_s=round(display.remaining_lead(), 1),
                        )
                    self._note_screen(event.text or "", data, bool(changed_screen))
                    self._note_ceremony_picture(payload, own=True)      # her own tool's picture
                    await self._send_json(payload)

                elif event.kind == "story_picture":
                    # A story with a line the server says (a ceremony cue pressed
                    # with a picture): no tool ran, so none of the tool rows above.
                    await self._story_picture(event.data or {})

                elif event.kind == "error":
                    # A rejected session is safety-critical: preserve that
                    # warning, but never echo the provider's raw error body
                    # (which may contain request contents or source text).
                    rejected = "REJECTED" in (event.text or "")
                    self._note_end("upstream_error")
                    category = ("rejected" if rejected
                                else _provider_failure_kind(Exception(event.text or "")))
                    if settings.offline_fallback and not getattr(self, "_offline", False):
                        # OFFLINE_FALLBACK: a line lost for good mid-call is
                        # the provider's rejoin failing -- a failed dial for
                        # the hysteresis, so the next dial knows sooner.
                        from app import net_health

                        net_health.note_dial_failure(category)
                    await self._send_json({
                        "type": "error", "code": "upstream",
                        # A category, never the text (26 Oct): the robot face
                        # draws its own English line from it (FIXED_UI_LANG)
                        # instead of the Thai message below.
                        "category": category,
                        "message": (
                            "Session setup REJECTED; guardrails unavailable. Stop this customer session."
                            if rejected else "การเชื่อมต่อผู้ช่วยขัดข้องชั่วคราว"
                        ),
                    })
            self._note_end("upstream_closed")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("provider->browser pump failed")
            self._note_end("reply_pump_failed")

    # ---- turn_idle vs tool calls (TURN_IDLE_TRACKS_TOOLS) ----
    #
    # Off by default, and then none of this runs: the sales room's announce
    # and nudge timing is exactly what it was. On, a tool call in flight keeps
    # `turn_idle` clear, tracked BY CALL ID with its start time — never a
    # counter. gemini.py yields no tool_result for a cancelled id or after a
    # stale session, so a counter stuck above zero would have parked every
    # announcement and nudge for good: CLAUDE.md's "stop nudging, nothing
    # wakes" bug (safety review #8). Every way out is covered: the result,
    # `tool_dropped`, `resumed`, a reconnect, the session's end, and a
    # ceiling per entry.

    def _tool_started(self, event) -> None:
        if not settings.turn_idle_tracks_tools:
            return
        call_id = getattr(event, "call_id", None) or (event.data or {}).get("call_id")
        if not isinstance(call_id, str) or not call_id:
            # A provider without call ids (OpenAI) cannot be tracked; it
            # keeps today's timing rather than a guess.
            return
        from app.tools.registry import SLOW_TOOL_TIMEOUT_S, TOOL_TIMEOUT_S, get

        entry = get(event.text or "")
        # The dispatcher's own ceiling for this tool, plus slack. A paced
        # tool (next_slide) legitimately runs past TOOL_TIMEOUT_S, and
        # discarding it early would let an announcement into its gap.
        ceiling = (SLOW_TOOL_TIMEOUT_S if entry is not None and entry.paced
                   else TOOL_TIMEOUT_S) + 2.0
        flight = self.__dict__.setdefault("_tools_in_flight", {})
        flight[call_id] = (time.monotonic(), ceiling)
        idle = getattr(self, "turn_idle", None)
        if idle is not None:
            idle.clear()
            self._idle_held_by_tools = True

    def _tool_finished(self, event, *, dropped: bool) -> None:
        if not settings.turn_idle_tracks_tools:
            return
        flight = getattr(self, "_tools_in_flight", None)
        call_id = getattr(event, "call_id", None)
        if call_id is None and dropped:
            call_id = (event.data or {}).get("call_id")
        if not flight or call_id not in flight:
            return
        del flight[call_id]
        # A result is followed by the model's reply to it, whose own
        # turn_complete sets idle. A dropped call has no reply coming, so
        # nothing else would: release here.
        if dropped and not flight:
            self._release_idle()

    def prune_tools_in_flight(self, now: float | None = None) -> None:
        """Discard entries past their ceiling. Called on every provider event
        and by `events.announce` before it waits."""
        flight = getattr(self, "_tools_in_flight", None)
        if not flight:
            return
        clock = time.monotonic() if now is None else now
        for call_id, (started, ceiling) in list(flight.items()):
            if clock - started > ceiling:
                del flight[call_id]
                logger.info("tool call %s never reported back in %.0fs — no longer "
                            "holding turn_idle for it", call_id, ceiling)
        if not flight:
            self._release_idle()

    def _tool_mark(self, event, *, opened: bool) -> None:
        """Tool calls open, each with its start, and the time of the last call or
        result, whatever TURN_IDLE_TRACKS_TOOLS says: the camera greeter's "is she
        answering somebody" (greeter._conversation_state). Per call and timed from
        its own start: with tracking off, gemini.py yields no tool_dropped for a
        cancelled call, and a count would stay up (review 6 Nov)."""
        call_id = getattr(event, "call_id", None) or (getattr(event, "data", None) or {}).get("call_id")
        now = time.monotonic()
        open_calls = self.__dict__.setdefault("_tool_calls_open", {})
        if opened:
            open_calls[call_id or "call@%.6f" % now] = now
        elif call_id in open_calls:
            del open_calls[call_id]
        elif call_id is None and open_calls:
            open_calls.pop(min(open_calls, key=open_calls.get))   # no ids: the oldest
        self._tool_seen_at = now

    def _clear_tools_in_flight(self, why: str) -> None:
        self.__dict__.setdefault("_tool_calls_open", {}).clear()
        flight = getattr(self, "_tools_in_flight", None)
        if flight:
            logger.info("forgetting %d tool call(s) in flight (%s)", len(flight), why)
            flight.clear()
        self._release_idle()

    def _release_idle(self) -> None:
        """Set turn_idle again, but only if the tool tracking is what cleared
        it — an announcement's own pending turn is not ours to end."""
        if not getattr(self, "_idle_held_by_tools", False):
            return
        self._idle_held_by_tools = False
        idle = getattr(self, "turn_idle", None)
        if idle is not None:
            idle.set()

    async def _follow_canva(self) -> None:
        """Narrate whatever page a person puts on the Canva window.

        The robot drives the deck, but a salesperson standing at the screen
        will click it too — and the robot had no idea, so it kept talking
        about a slide nobody was looking at. Every page already has its
        script; this just makes the *screen* able to choose which one, so
        either side can lead and the other follows.

        Runs for the life of the call. Everything expensive is inside
        `poll_external`, which returns None unless the page really moved
        without us, so the common case is one cheap `location.hash` read a
        second.
        """
        from app.config import settings

        if not settings.canva_url or settings.canva_poll_s <= 0:
            return

        from app.tools import canva_display, slides

        while True:
            await asyncio.sleep(settings.canva_poll_s)
            try:
                page = await canva_display.poll_external()
                if page is None:
                    continue
                order = slides.follow_external_page(page)
                if order is None:
                    continue
                logger.info("following canva to page %d", page)
                await display.show(order["slide"])
                await self._send_json({
                    "type": "tool_result",
                    "name": "follow_canva",
                    "result": {"ok": True, "page": page},
                    "slide": order["slide"],
                    "displays": display.client_count(),
                })
                # Somebody moved the Canva window by hand, which they can do
                # at any moment — including while the robot is still talking
                # about the page they just left.
                from app import events

                await events.announce(order["text"], source="follow_canva")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("could not follow the canva window")

    async def _resume_after_silence(self) -> None:
        """Pick the tour back up when a slide's question goes unanswered.

        Every other route into `_nudge_tour_if_stalled` hangs off
        turn_complete, and that is exactly the event a waiting robot will
        never produce again: it asked its question, the turn ended *during*
        the grace period while `should_continue_tour()` was deliberately
        False, and then nothing happens. No speech, no tool call, no turn —
        nothing left to trigger on. The tour would stand there indefinitely
        in front of a guest who simply didn't feel like answering.

        So the expiry needs a clock of its own. One cheap comparison a second
        against a field that is almost always None.
        """
        from app.tools import slides

        try:
            while True:
                await asyncio.sleep(1.0)
                if not slides.STATE["awaiting"]:
                    continue
                # awaiting_answer() clears the flag itself once the grace has
                # run out, so this both tests and expires it.
                #
                # Strictly redundant today: should_continue_tour() below calls
                # awaiting_answer() too, so deleting this line changes no
                # behaviour, and a revert test proved as much. Kept anyway,
                # because the alternative is that this loop's correctness
                # depends on a detail inside a function whose job is a
                # different question ("does the tour owe a slide?"). Someone
                # optimising that guard out of should_continue_tour would
                # silently turn this watcher into a thing that interrupts
                # guests mid-answer.
                if slides.awaiting_answer():
                    continue
                if not slides.should_continue_tour():
                    continue
                logger.info("question went unanswered — resuming the tour")
                from app import events

                # The queue is usually empty by now — the grace period has
                # just run out — but "usually" is what the other three
                # callers assumed too, and it is free to be sure.
                await events.announce(
                    slides.CONTINUE_NUDGE,
                    source="tour_resume",
                    still_relevant=slides.should_continue_tour,
                )
        except asyncio.CancelledError:
            raise

    #: How long past the guest's last words her voice may hold the idle
    #: clock (`_close_when_nobody_is_there`): longer than any one answer
    #: (stories run 20-35 s), short of a tour narrated to an empty room.
    ANSWER_HOLDS_IDLE_S = 90.0

    async def _close_when_nobody_is_there(self) -> None:
        """Hang up on an empty room.

        A gallery session ends when a guest walks away, which produces no
        event at all: the socket stays open, the Live API connection stays
        billed, and the browser goes on holding a fullscreen window. On a
        free tier that is quota; on a paid one it is money, at $0.005 a
        minute of audio in, for a room with nobody in it.

        "Nobody is there" is the absence of *guest* speech. Deliberately not
        the absence of all activity — the robot narrating a 65-page deck to
        an empty room is the exact case this exists to end, and it is busy
        the whole time.

        The timer resets on `heard`, so a guest who listens quietly through
        a long slide and then speaks is fine; the window is minutes, not
        seconds. Off by default, because a demo that hangs up mid-sentence
        because somebody set it to thirty seconds is worse than the bill.
        """
        try:
            while True:
                await asyncio.sleep(5.0)
                from app import event_host

                if event_host.ceremony_now():
                    # Nobody talks to her through a three-minute clip, and the camera
                    # is not looking for anybody: a hang-up here is a deaf robot when
                    # the host next says her name. The clock starts over afterwards.
                    # A mark of its own: `_idle_from` has one writer, the greeting (a
                    # test holds that), and this one ends with EVENT_CEREMONY_MAX_S.
                    self._ceremony_at = time.monotonic()
                    continue
                limit = settings.idle_timeout_s
                if self.summoned and not getattr(self, "_greeting_turn_seen", False):
                    # Not when muted (5 Nov): a virgin line is held so a greeting
                    # lands fast, and landing on a closed mic she would greet
                    # somebody she cannot hear. It ends, and the page rests on
                    # "Muted"; the camera's bell dials a line that can listen.
                    if (settings.standing_line and not self._ever_heard
                            and not getattr(self, "_page_muted", False)):
                        # The standing line (owner 2026-09-30): a virgin
                        # summoned session IS the held-open line the next
                        # face greeting lands on in under a second, and it
                        # costs ~nothing while idle — local VAD never
                        # streams silence. It stops being virgin the moment
                        # it is greeted or hears anybody, and then every
                        # ordinary rule below ends it: one visitor's words
                        # must not still be in the model's context when the
                        # next visitor walks up. app/standing.py rings a
                        # fresh line after that.
                        continue
                    # Rung by the camera and never greeted: the face that
                    # rang did not confirm (a colleague in cooldown whose
                    # score dipped for two frames). Nothing to say and
                    # nobody talking is not a conversation worth two
                    # minutes of an open Gemini line.
                    limit = min(limit, self.SUMMONED_ABANDON_S) if limit else self.SUMMONED_ABANDON_S
                why = None
                from app import focus as _focus

                if _focus.enabled() and self.summoned:
                    # Listening focus: nobody has faced the robot for a
                    # while and nobody has been heard either — the visitor
                    # left. Placed after the standing-line hold above, so a
                    # virgin held-open line is never ended by it.
                    #
                    # Camera-opened calls only, the same line as focus rule
                    # 2 (begin_session): a call somebody started with the
                    # button is heard from outside the lens (owner, 9 Oct),
                    # and ending it 30 s after their last words — which is
                    # mid-answer when Emma's reply runs longer — is ignoring
                    # them the other way. Their call keeps IDLE_TIMEOUT_S.
                    from app import focus

                    away = focus.engaged_age()
                    # ...except at a room's big screen (owner 29 Oct): people
                    # watch the TV there, not the head camera -- the media
                    # room's calls hung up "no_face" 30 s after every answer
                    # (27 on 28 Oct) with the testers standing beside it. The
                    # voice decides there: IDLE_TIMEOUT_S of nobody heard,
                    # held by her own voice, like a call somebody tapped.
                    if (away is not None and away >= self.FOCUS_AWAY_S
                            and focus.at_big_screen() is None and not focus.person_near()):
                        limit = min(limit, self.FOCUS_AWAY_S) if limit else self.FOCUS_AWAY_S
                        why = "no_face"
                if not limit:
                    continue
                now = time.monotonic()
                # Her voice holds the clock: a guest listening to a long
                # answer is not an empty room. 13 Oct, live on the robot: a
                # tapped facilities question, her 31 s answer with its story,
                # hung up "no_face" at 30 s mid-sentence (the guest stood under
                # the head camera), story and all. Held only so far past the
                # guest's last words, so narration to nobody still ends (the
                # deck case in the docstring).
                held = min(self._array_audible_until(now),
                           self._last_heard_at + self.ANSWER_HOLDS_IDLE_S)
                # `_greeted_at`: a camera greeting on a line somebody already used (greeter.py,
                # FACE_GREET_LAPSE_S), which `_idle_from` does not see.
                quiet = now - max(self._last_heard_at, getattr(self, "_idle_from", 0.0), held,
                                  getattr(self, "_ceremony_at", 0.0), getattr(self, "_greeted_at", 0.0),
                                  getattr(self, "_kept_at", 0.0))
                if quiet < limit:
                    continue
                logger.info("no guest speech for %.0fs%s — ending the session", quiet,
                            " and nobody in front of the camera" if why else "")
                turnlog.record("idle_timeout", quiet_s=round(quiet), why=why)
                self._note_end("idle_timeout")   # before the frame the page hangs up on
                await self._send_json({"type": "idle_timeout",
                                       "quiet_s": round(quiet)})
                from app.tools import slides
                try:
                    await slides.shutdown_display()
                except Exception:
                    logger.exception("could not close the display on idle")
                return
        except asyncio.CancelledError:
            raise

    # ---- follow-up after silence (FOLLOW_UP_AFTER_S, owner 12 Oct) ----
    #: How long the watcher may wait in all (her answer playing, a tool
    #: running, then the silence itself) before it gives the answer up.
    FOLLOW_UP_MAX_WAIT_S = 90.0
    #: With a live camera, nobody engaged in front for this long = nobody to ask.
    FOLLOW_UP_FACE_GONE_S = 3.0

    def _guest_started_turn(self) -> None:
        """The guest spoke (or tapped a topic): whatever follow-up was
        pending is void -- they are talking; the next answer gets its own."""
        if getattr(self, "_said_private", 0) == 2:
            self._said_private = 0               # not during the greeting's own turn: a cough
        task = getattr(self, "_follow_up_task", None)
        if task is not None and not task.done() and getattr(self, "_answer_pending", False):
            turnlog.record("follow_up", sent=False, why="guest_spoke")
        self._follow_up_gen = getattr(self, "_follow_up_gen", 0) + 1
        self._answer_pending = True
        self._said_since_guest = ""
        self._guest_text = ""
        self._said_this_turn = ""
        self._choices_offered = None     # the page drops its buttons on the same events
        # Each answer owns the screen (voice-preview.html answerOwed/answerStaged):
        # mirrored here so a story's taps live exactly as long as its overview.
        self._screen_owed = True
        self._screen_staged = False
        self._story_owns_answer = False

    def _void_follow_up(self) -> None:
        """Something else spoke for her (an announcement): the pending answer
        is not hers to follow up any more, and that turn must not arm one
        (review 12 Oct: robot_arrived / follow_canva / an invite completing
        while an answer was pending re-armed it 4 s after her own news)."""
        self._answer_pending = False
        self._follow_up_gen = getattr(self, "_follow_up_gen", 0) + 1

    def _maybe_schedule_follow_up(self) -> None:
        """At a turn_complete that carried her answer to the guest: (re)start
        the silence watcher for it. Re-armed by a later turn_complete of the
        same answer (gemini-3.8 completes a turn before its tool call, then
        again after the tool's reply), and never armed by her own follow-up,
        greeting or announcements -- only a guest turn sets `_answer_pending`."""
        if settings.follow_up_after_s <= 0 or getattr(self, "profile", "condo") not in SALES_PROFILES:
            return
        if not (getattr(self, "_answer_pending", False) and self._spoke_this_turn):
            return
        if getattr(getattr(self, "provider", None), "_vad_gate", None) is None:
            # VAD_MODE=gemini: no local gate, so neither speech_started nor
            # `_guest_speaking` can see the guest -- it would talk over them.
            if not getattr(self, "_follow_up_blind_logged", False):
                self._follow_up_blind_logged = True
                logger.info("follow-up after silence: off for this call -- needs VAD_MODE=local")
            return
        self._follow_up_gen = getattr(self, "_follow_up_gen", 0) + 1
        old = getattr(self, "_follow_up_task", None)
        if old is not None and not old.done():
            old.cancel()
        self._follow_up_task = asyncio.create_task(self._follow_up_after_silence(self._follow_up_gen))

    def _note_floor(self) -> None:
        """The guest asked her to wait or be quiet: no follow-up of hers for FLOOR_HOLD_S. Their next words with her
        name in them, or a question she runs a tool for, give the floor back."""
        from app.providers.transcript_filter import HER_NAME_ONLY

        text = getattr(self, "_guest_text", "") or ""
        if _guest_asked_to_wait(text):
            self._floor_until = time.monotonic() + FLOOR_HOLD_S
        elif HER_NAME_ONLY.search(text):
            self._floor_until = 0.0

    def _follow_up_veto(self, now: float) -> str | None:
        """Why this silence must not be followed up, or None."""
        from app import event_host, focus
        from app.tools import slides

        if event_host.ceremony_now():
            return "ceremony"                # a question of hers into somebody's speech
        if getattr(self, "_page_muted", False):
            # The silence is the mute itself: nobody could answer her question,
            # and to the person who pressed it she just came back talking.
            return "muted"
        if _ENDS_ON_QUESTION.search((getattr(self, "_said_since_guest", "") or "").strip()):
            return "she_asked"
        if _guest_closed(getattr(self, "_guest_text", "") or ""):
            return "guest_closed"
        if (now < getattr(self, "_floor_until", 0.0)
                or _guest_asked_to_wait(getattr(self, "_guest_text", "") or "")):
            return "guest_waiting"
        if slides.STATE.get("deck") or slides.STATE.get("awaiting"):
            return "tour"
        if focus._robot_moving():
            return "robot_moving"
        if focus.enabled():
            away = focus.engaged_age(now)
            # (not at a room's big screen: no face there is the TV, not an
            # empty room -- 28 Oct, 5 follow-ups vetoed with testers present)
            if (away is not None and away >= self.FOLLOW_UP_FACE_GONE_S
                    and focus.at_big_screen() is None and not focus.person_near()):
                return "nobody_in_front"     # the goodbye is the walk-away's answer
        return None

    async def _follow_up_after_silence(self, gen: int) -> None:
        """Owner 12 Oct: answer completely; if then nothing is heard for
        FOLLOW_UP_AFTER_S, ask one short follow-up; if a voice is heard,
        listen and answer instead -- no follow-up for that answer at all.

        The clock starts when her voice has PLAYED OUT (`_she_is_audible`),
        not at turn_complete: the model generates 4-6x faster than she speaks.
        A tool still running or an answer still owed is not silence. Any
        voice, even one focus refused (`_guest_speaking`), cancels: the guest
        talking to a friend beside her is not a pause to fill."""
        from app import events

        wait_s = float(settings.follow_up_after_s)
        start = time.monotonic()
        quiet_since: float | None = None
        while True:
            await asyncio.sleep(0.2)
            if gen != getattr(self, "_follow_up_gen", 0):
                return
            now = time.monotonic()
            if now - start > self.FOLLOW_UP_MAX_WAIT_S:
                return
            if self._guest_speaking():
                self._answer_pending = False
                turnlog.record("follow_up", sent=False, why="voice_heard")
                return
            if (getattr(self, "_tools_in_flight", None) or self._she_is_audible(now)
                    or self._reply_owed(now)):
                quiet_since = None
                continue
            if quiet_since is None:
                quiet_since = now
                continue
            if now - quiet_since >= wait_s:
                break
        why = self._follow_up_veto(now)
        if why is None and _active is not self:
            why = "superseded"          # a newer call owns the robot now
        self._answer_pending = False
        if why:
            turnlog.record("follow_up", sent=False, why=why)
            return

        def still_quiet() -> bool:
            return (gen == getattr(self, "_follow_up_gen", 0) and _active is self
                    and not self._guest_speaking()
                    and not self._she_is_audible(time.monotonic()))

        sent = await events.announce(follow_up_text(), source="follow_up", still_relevant=still_quiet)
        turnlog.record("follow_up", sent=bool(sent), after_s=round(wait_s, 1))

    async def _respeak_silent_block(self) -> None:
        """Ask the model to say out loud what it only wrote.

        Measured 2026-08-26, four rap deliveries: the model formats a verse
        as a quoted multi-line block, the block reaches output_transcription
        as one atomic chunk, and no audio comes with it — the guest watches
        text appear in silence. The same words as flowing speech carry full
        audio every time (six probe sessions, profanity included, Emma's
        own prompt included). A prompt rule alone did not hold: with the
        rule live the very next session block-formatted again — so the net
        is mechanical. Goes through events.announce because this is the
        robot speaking without being spoken to, and announce is the one
        pipe that waits for the ear, re-checks relevance, and cannot talk
        over another announcement."""
        from app import events

        await events.announce(
            "ระบบแจ้ง: ท่อนที่จัดรูปแบบเป็นบรรทัดเมื่อกี้ไม่มีเสียงออกลำโพง "
            "ผู้ใช้ไม่ได้ยินเลย ให้พูดเนื้อหาเดิมทั้งหมดอีกครั้งเป็นประโยคพูดต่อเนื่องปกติ "
            "ห้ามขึ้นบรรทัดใหม่ ห้ามใส่ชื่อท่อนในวงเล็บ และห้ามเอ่ยถึงข้อความแจ้งนี้",
            source="respeak_silent_block",
        )

    async def _nudge_tour_if_stalled(self) -> None:
        """Keep a slide tour moving when the model narrates and then stops.

        The tour is meant to advance itself: narrate a slide, call next_slide,
        repeat. The live model does not do this reliably — it narrates the
        cover, ends its turn, and waits, so the deck never leaves slide one.
        KEEP_GOING can't reach it there because that instruction rides on a
        tool *result*, and with no tool call there is no result to carry it.

        turn_complete is the one moment we know the model has stopped. If a
        tour still owes a slide, push next_slide as its own turn. In Gemini
        Live a real next_slide arrives as a tool call *before* turn_complete,
        so seeing turn_complete with the deck still behind means the model
        genuinely stalled — no race with an advance already in flight.

        Only for a model that *narrated* and then stopped. That qualifier is
        the whole safety of this function, and leaving it out turned the nudge
        into a machine for skipping the presentation:

            nudging model to advance the tour from slide 19
            next_slide -> ew-020 (20/59): waited 0.8s for audio
            nudging model to advance the tour from slide 20
            next_slide -> ew-021 (21/59): waited 0.8s for audio
            ... 26 slides, ~1s each

        CONTINUE_NUDGE ends "อย่าพูดอย่างอื่น" — say nothing else. The model
        obeyed: it called next_slide, said nothing, and completed the turn.
        That empty turn looked exactly like a stall, so we nudged again, and
        the deck walked itself to slide 45 in silence. (0.8s is SLIDE_PAUSE_S
        alone — the audio queue was empty every time, which is the log saying
        outright that nothing was ever spoken.)

        MAX_TOUR_NUDGES did not save it: the cap only counts repeats at the
        *same* index, and each nudge moved the index, so the counter reset
        every round and the limit was never once reached. A bound that the
        thing it's bounding can reset is not a bound.

        So: no speech this turn, no nudge. A model that has gone quiet without
        narrating is not stalled mid-tour, and pushing it harder is what
        caused the damage. KEEP_GOING rides on the next tool result and is the
        right instrument there.

        Bounded three ways now: the model must have spoken, the position has
        to move for the nudge to repeat freely, and MAX_TOUR_NUDGES caps how
        long we lean on a model that keeps ignoring it.
        """
        from app.tools import slides

        if not slides.should_continue_tour():
            self._nudge_index = None
            self._nudge_count = 0
            return

        if not self._spoke_this_turn:
            logger.info(
                "not nudging the tour: the model said nothing this turn, so it "
                "is not a model that narrated and stopped"
            )
            return

        index = slides.STATE["index"]
        if index == self._nudge_index:
            self._nudge_count += 1
        else:
            self._nudge_index = index
            self._nudge_count = 1

        if self._nudge_count > slides.MAX_TOUR_NUDGES:
            logger.info(
                "tour stalled at slide %d — nudged %d times, giving up",
                index + 1, self._nudge_count - 1,
            )
            return

        # Wait for the guest to finish hearing the slide before pushing.
        #
        # `turn_complete` means the model stopped *generating*, not that anyone
        # has heard it — it generates several times faster than it speaks, so
        # at this moment there can still be twenty seconds of narration sitting
        # in the browser's queue. The nudge goes in as a user turn, and a user
        # turn during playback is a barge-in: Gemini cancels its own generation
        # and drops the audio that hadn't been sent yet.
        #
        # So the mechanism built to keep the tour moving was cutting the tour
        # off. Measured over one real session: of 81 slides with a script
        # longer than 40 characters, 21 delivered under 60% of it, some as
        # little as 16% — the guest heard one sentence of six and the deck
        # moved on. Every "waited 0.8s for audio" in the server log after a
        # nudge is the same event: the queue was empty because the nudge had
        # just emptied it.
        #
        # This is the audio-lead rule again, one path further out than it was
        # ever applied: anything that changes what the guest *experiences* has
        # to be timed against their ear, not the model's clock. It was applied
        # to the picture and not to this.
        if self._nudge_task is not None and not self._nudge_task.done():
            return          # one pending nudge is enough
        self._nudge_task = asyncio.create_task(self._nudge_once_heard(index))

    async def _nudge_once_heard(self, index: int) -> None:
        """Push the tour on, but only after the guest has caught up.

        The waiting, the re-check afterwards and the delivery now live in
        `events.announce`. That sequence is the same for every event that
        makes the robot speak unprompted, and this was the only one of four
        callers that had all three parts. What stays here is the piece only
        the tour can answer: whether nudging is still the right thing by the
        time the guest has finished listening.
        """
        from app import events
        from app.tools import slides

        def still_worth_nudging() -> bool:
            # The model usually calls next_slide on its own, and nudging a
            # tour that already moved would skip a slide nobody heard.
            if not slides.should_continue_tour() or slides.STATE["index"] != index:
                return False
            # A question is open. That silence belongs to the guest.
            return not slides.awaiting_answer()

        await events.announce(
            slides.CONTINUE_NUDGE,
            source="tour_nudge",
            still_relevant=still_worth_nudging,
        )

    #: Two taps closer than this are one finger, not two questions.
    QUICK_ASK_MIN_GAP_S = 1.2

    def _note_screen(self, name: str, data: object, changed_screen: bool) -> None:
        """What a tool result put on the robot face's stage, as the page will
        see it (voice-preview.html tool_result): a story brings its taps; any
        other picture replaces it -- except an answer picture (ANSWER_IMAGES)
        inside an answer a story already owns, which the page ignores."""
        if not isinstance(data, dict) or not getattr(self, "_robot_face_claim", False):
            return
        if name == "present_story":
            if data.get("ok") and data.get("screen") == "story":
                from app import stories

                self._story_topic = data.get("topic")
                self._story_taps = stories.tap_ids(data)
                self._story_owns_answer = True
                self._screen_staged = True
            return
        if changed_screen and getattr(self, "_story_owns_answer", False):
            return                       # the story wins this answer's screen
        # Only what the robot face actually draws over a story: the unit card,
        # a floor plan, an embed, a clear (the text tables are not ported there).
        if changed_screen or data.get("embed") or data.get("screen") in ("unit", "plan", "clear"):
            self._screen_staged = True
            self._story_taps = set()

    async def _story_picture(self, data: dict) -> None:
        """A story put up with a line the SERVER says -- a ceremony cue staff
        pressed with a picture (app/event_cues.py `show`, owner 7 Nov: the map on
        the TV with the location line). The provider put this right before the
        line's first word, so it goes to the page exactly as a present_story
        result inside that answer does -- same message, name and shape: the face
        stages it (voice-preview.html showStory -> answerStaged), the line's first
        sound finds the stage already this answer's and does not clear it, and
        the story's clock hears the line from its first word; the room screen
        gets its copy through `_send_json` (face_mirror.view). Built HERE from the
        id alone: this call's own context decides which taps exist, and nothing
        but the page ever sees the payload -- no tool ran, nothing goes back to
        the model (event_cues tells it the id beside later tool results)."""
        from app import stories

        topic = data.get("topic") if isinstance(data.get("topic"), str) else None
        cue = data.get("cue") if isinstance(data.get("cue"), str) else None
        # present_story's own rows have no `by`; "scene" = an Event scene line's picture (app/scene_pictures.py)
        by = data.get("by") if data.get("by") in ("offscript", "scene") else "cue"
        if data.get("clear") is True:
            # The picture of a line that did not stand: staff stopped it, or her
            # voice of it never came (event_cues.cut / read mode) -- down on the
            # face and the TV (face_mirror passes a clear), its taps with it.
            if getattr(self, "_robot_face_claim", False):
                turnlog.record("story_picture_cleared", cue=cue, by=by)
                self._note_screen("event_cue", {"screen": "clear"}, False)
                cleared = {"type": "tool_result", "name": "event_cue", "result": {"screen": "clear"}}
                self._note_ceremony_picture(cleared, own=False)
                await self._send_json(cleared)
            return
        if not getattr(self, "_robot_face_claim", False):
            turnlog.record("story_picture_failed", topic=topic, cue=cue, by=by, error="not_robot_face")
            return
        try:
            # No taps (review 7 Nov, B2): a guest or the host touching the chest screen
            # made her talk over the ceremony and changed the picture on the TV. A
            # ceremony line's picture is to look at.
            result = await asyncio.to_thread(stories.picture, topic, taps=False)
        except Exception:                       # noqa: BLE001 -- a picture never stops her line
            logger.exception("the picture %s could not be built", topic)
            result = {"ok": False, "error": "error"}
        if not isinstance(result, dict) or not result.get("ok") or not isinstance(result.get("story"), dict):
            # the catalog changed between the press and her line: the line plays bare
            turnlog.record("story_picture_failed", topic=topic, cue=cue, by=by,
                           error=str((result or {}).get("error") or "error")[:40])
            return
        turnlog.record("story_shown", topic=result["topic"], taps=len(result["story"].get("taps") or []),
                       by=by, cue=cue)
        if by != "scene":
            # A scene line's picture is not her telling the story (review 29 Nov): marked "just told", a guest's
            # "how far is the sea?" under location_beach was kept from that story for SHOWN_WINDOW_S and got a bare
            # answer that took the picture down -- and the tables scene marked facilities_overview at every stop.
            stories.mark_shown(result["topic"])
        self._note_screen("present_story", result, False)
        shown = {"type": "tool_result", "name": "present_story", "result": result}
        self._note_ceremony_picture(shown, own=by == "offscript")   # a cue's own picture: never ตอบสด's to take
        await self._send_json(shown)
        if by == "offscript" and isinstance(data.get("sub"), dict):
            # the hall's Thai line of the story she tells (app/ceremony_stories.py): the approved words, like a cue's
            from app import face_mirror

            face_mirror.subtitle(data["sub"])
            task = asyncio.create_task(self._story_subtitle_end(data["sub"].get("id")))
            self._story_sub_task = task

    async def _story_subtitle_end(self, sub_id) -> None:
        """The hall's line of an off-script story comes down when her voice is over (the page has its own ends too)."""
        from app import ceremony_stories, face_mirror

        began, quiet = time.monotonic(), None
        while time.monotonic() - began < ceremony_stories.SUB_MAX_S:
            await asyncio.sleep(0.25)
            now = time.monotonic()
            if self._she_is_audible(now) or now - began < 4.0:
                quiet = None
            elif quiet is None:
                quiet = now
            elif now - quiet >= 2.5:
                break
        face_mirror.subtitle_end(sub_id)

    async def _offer_choices(self) -> None:
        """Owner 12 Oct: "ลูกค้ากำลังมองหาห้องแบบสตูดิโอ หนึ่งห้องนอน หรือสองห้องนอนคะ
        คำพวกนี้อยากให้ขึ้นเป็นตัวเลือกบนจอด้วยให้ลูกค้ากดเข้าไปดูได้".

        Decided at every turn_complete that carried her voice, from what she
        said in that stretch (gemini-3.8 completes a turn before its tool call
        too -- a stretch with no words changes nothing). Her question gets its
        buttons; her next spoken line without one takes them down, so the
        buttons always belong to the last thing she asked. Robot face, condo,
        and only when the tool a tap leads to is visible here."""
        from app import quick_asks
        from app.prompts import _tool_visible

        said, self._said_this_turn = getattr(self, "_said_this_turn", ""), ""
        if not said.strip() or not getattr(self, "_robot_face_claim", False):
            return
        name = None
        if getattr(self, "profile", "condo") in SALES_PROFILES and _ENDS_ON_QUESTION.search(said.strip()):
            name = quick_asks.choices_asked(said)
            if name and not _tool_visible(quick_asks.CHOICES[name]["tool"]):
                name = None
            if name and getattr(self, "_story_owns_answer", False) and getattr(self, "_story_taps", None):
                # The story's overview already holds this choice as taps; a
                # second row of the same buttons under it is noise.
                name = None
        if name == getattr(self, "_choices_offered", None):
            return
        self._choices_offered = name
        if name:
            turnlog.record("choices", set=name)
            await self._send_json(quick_asks.choices_for_page(name))
        else:
            await self._send_json({"type": "choices", "set": None, "items": []})

    #: A story id as the catalog writes them (app/stories.py ids).
    _STORY_ID = re.compile(r"[a-z0-9_]{1,64}")

    def _story_report(self, report) -> None:
        """The story engine's own report from the robot face (emma-story.js
        `Story.report`), one per story: per beat when it went up and where
        its cue word fell in her voice (seconds of her voice played), and the
        frame times while it played with her voice and the 3D Emma running.
        The reviewer (13 Oct) could not judge picture-to-voice timing or
        smoothness from silent screen recordings; this is that evidence from
        real conversations. Numbers and the story id only -- anything else in
        the message is dropped, and a malformed report writes nothing."""
        if not isinstance(report, dict):
            return
        sid = report.get("id")
        if not isinstance(sid, str) or not self._STORY_ID.fullmatch(sid):
            return
        beats = report.get("beats")
        if not isinstance(beats, list):
            return

        def number(value, high):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            try:
                value = float(value)      # an int past 1e308 raises: the call must not end
            except (OverflowError, ValueError):
                return None
            return round(value, 2) if math.isfinite(value) and 0 <= value <= high else None

        at_s, cue_s, lag_ms = [], [], []
        for beat in beats[:24]:
            beat = beat if isinstance(beat, dict) else {}
            at, cue = number(beat.get("at"), 600), number(beat.get("cue"), 600)
            at_s.append(at)
            cue_s.append(cue)
            lag_ms.append(None if at is None or cue is None else round((at - cue) * 1000))
        frames = number(report.get("frames"), 100000)
        long_frames = number(report.get("long_frames"), 100000)
        turnlog.record("story_report", topic=sid, beats=len(at_s), at_s=at_s, cue_s=cue_s,
                       lag_ms=lag_ms, interrupted=report.get("interrupted") is True,
                       # (STORIES_BRIEF: answered short, the overview at once -- no beat timing to read)
                       **({"brief": True} if report.get("brief") is True else {}),
                       audio_s=number(report.get("audio_s"), 600),
                       frames=None if frames is None else int(frames),
                       fps=number(report.get("fps"), 240), p95_ms=number(report.get("p95_ms"), 10000),
                       long_frames=None if long_frames is None else int(long_frames))

    async def _show_held_language(self) -> None:
        """A picked language moved by a plain spoken request ("Can you speak
        English please?", app/talk_lang.py): the menu's button follows, so the
        screen never names a language she is not speaking. Nothing before a
        pick, nothing when the held language did not change."""
        tl = getattr(getattr(self, "provider", None), "_talk", None)
        held = tl.pinned if tl is not None else None
        if held is None or held == getattr(self, "_lang_shown", None):
            return
        self._lang_shown = held
        # the evidence analyze_log can read (review 29 Oct: a spoken switch left no trace)
        turnlog.record("lang_pinned", lang=held, by="talk")
        await self._send_json({"type": "lang_pinned", "lang": held})

    async def _quick_ask(self, event: dict) -> None:
        """A topic tapped on the robot face (app/quick_asks.py): an id and a
        language code in, the server's own words out as a user turn. An id
        this profile does not have, a page that is not the robot face, or a
        second tap within QUICK_ASK_MIN_GAP_S goes nowhere."""
        if not getattr(self, "_robot_face_claim", False) or getattr(self, "provider", None) is None:
            return
        from app import event_host

        if event_host.cue_only():
            # A cue-only ceremony (review 7 Nov, B2): a topic, a story's picture, a choice
            # under her question, the language menu -- a touch on the chest screen made
            # her talk over the host and changed the TV's picture. Only staff's presses.
            ask_id = event.get("id")
            turnlog.record("quick_ask_ignored", why="cue_only",
                           id=ask_id if isinstance(ask_id, str) and self._STORY_ID.fullmatch(ask_id) else None)
            return
        from app import quick_asks

        # The language the talk is in (owner 15 Oct: talking English, a tap
        # was answered in Thai): the provider's TalkLanguage first -- what the
        # guest said, the language every tool result already carries
        # (TALK_LANGUAGE_NOTE). Audit 27 Oct: `script_lang` reads any Latin
        # script as English and kanji as Chinese, so a German talk's tap told
        # her "answer in English" and a Japanese one "in Chinese". The script
        # of her own latest words, else the guest's, only when it cannot tell.
        tl = getattr(self.provider, "_talk", None)
        talk = tl.language() if tl is not None else None
        if talk is None:
            talk = (quick_asks.script_lang(getattr(self, "_said_since_guest", ""))
                    or quick_asks.script_lang(getattr(self, "_guest_text", "")))
        ask_id = event.get("id")
        tap = None
        if isinstance(ask_id, str) and ask_id.startswith("story_"):
            # A tap on a story's own overview (app/stories.py): only an id of
            # the story this session put on screen last, and the words are the
            # catalog's -- the same rule as a choice under her question.
            text = None
            if ask_id in getattr(self, "_story_taps", ()):
                from app import stories

                tap = stories.find_tap(getattr(self, "_story_topic", None), ask_id)
                # Off the event loop (review 26 Oct): a tapped picture's text
                # (stories.tap_more_text) runs up to six report FAQ matches and
                # three passage searches, each embedding its query -- 55 ms
                # median, 185 ms worst over the 163 picture taps on the PC, and
                # several times that on the robot's two ARM threads, with her
                # audio to the page stalled meanwhile. Taps stay in order (this
                # handler is awaited by the receive loop); to_thread copies the
                # context, so the turn-log session and registry vars resolve.
                text = (await asyncio.to_thread(stories.tap_text, tap, event.get("lang"), talk)
                        if tap is not None else None)
            if text is None:
                return
        else:
            text = quick_asks.text_for(self.profile, ask_id, event.get("lang"), talk,
                                       cut=event.get("cut") is True)
            if text is None:
                return
            choice_set = quick_asks.choice_set_of(ask_id)
            if choice_set is not None and choice_set != getattr(self, "_choices_offered", None):
                # A choice is an answer to her question -- only while that
                # question's buttons are on screen (a stale page, or a crafted
                # frame, does not get to make her call the tool).
                return
        now = time.monotonic()
        if now - getattr(self, "_quick_ask_at", -1e9) < self.QUICK_ASK_MIN_GAP_S:
            return
        self._quick_ask_at = now
        # Somebody touched the screen: the person the summoned call was
        # holding its ears for is here (the same opening barge_in makes),
        # and the idle clock counts a tap as being served.
        self._last_heard_at = now
        # ...and a tap is a guest in conversation, as speech is (review 12 Oct):
        # without this the camera greeter's `_in_conversation` still read the
        # summoned line as an ungreeted wait and announced "สวัสดีค่ะ" over the
        # answer to the topic the guest had just tapped.
        self._ever_heard = True
        if getattr(self, "_ears_closed_until", None) is not None:
            self._ears_closed_until = None
            turnlog.record("ears_open", greeted=False, why="quick_ask")
        lang = event.get("lang")
        turnlog.record("quick_ask", id=ask_id, lang=lang if lang in quick_asks.LANGS else None)
        picked = quick_asks.picked_language(ask_id)
        if picked is not None and tl is not None and tl.pin(picked):
            # The language menu (owner 29 Oct): the call's language from now on,
            # whatever is heard (app/talk_lang.py `pin`). Pinned only here, past
            # the tap gap -- a dropped tap pins nothing -- and the page's button
            # shows the language from this frame, not from its own tap, so it
            # never names a language the server is not holding.
            self._lang_shown = tl.pinned
            turnlog.record("lang_pinned", lang=tl.pinned, by="menu")
            await self._send_json({"type": "lang_pinned", "lang": tl.pinned})
        self._guest_started_turn()        # a tapped question is a question
        # ...and new activity, as speech is (review 26 Oct): the guest's last
        # spoken sentence is no longer the utterance the next tool call
        # answers. knowledge._guest_words takes the latest caption after the
        # latest activity_start (at most 30 s old) and put its FAQ answer
        # FIRST in a search the model made for the tap. The motion guards
        # read the same mark: a sentence from before a tap cannot authorise
        # a move after it either.
        heard.mark_activity(self)
        if tap is not None and tap.get("more"):
            # A tapped picture (stories.tap_more_text): the page keeps the story
            # with the picture enlarged as this answer's screen (onTap keep), so
            # the story's taps live on and an answer picture does not replace it.
            self._screen_staged = True
            self._story_owns_answer = True
        # Chased like a spoken question when the answer never comes
        # (REPLY_STALL_S; replay of 20 Oct, 27 Oct: silence after a story) --
        # and watched BEFORE it is sent. Audit 27 Oct (B1): a tap made while a
        # stage-2 rejoin dialed waited inside send_text, and the stalled
        # guard, finding its own watch still in place, asked the OLD question
        # on the new socket first; the tap followed it at once -- two user
        # turns back to back, the second cutting off the answer to the first.
        # Watched first, the guard sees a newer turn and stops.
        watch = getattr(self.provider, "watch_text_turn", None)
        # A tapped question is timed like a spoken one: from the tap to her
        # first audio (metric_first_audio, end_signal_source "tap").
        observer = getattr(self, "metrics", None)
        if observer is not None:
            observer.speech_end("tap")
        try:
            if watch is not None:
                watch(text)
            await self.provider.send_text(text)
        except Exception:
            # No tap may end a call. Audit 27 Oct (A2): a socket closed under
            # the tap raised through here into `_browser_to_provider`, whose
            # return ended the call (FIRST_COMPLETED) -- the receive loop's
            # own rejoin would have saved it.
            logger.exception("a tapped question could not be sent — the call goes on")

    async def _send_json(self, payload: dict) -> None:
        try:
            await self.ws.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass
        if self._mirrored():
            # the room screen's copy (app/face_mirror.py rebuilds what it may
            # see, field by field: never the guest's words, never a command)
            if payload.get("type") == "ready":
                face_mirror.call_started()
                # the robot's own speaker with the hall-voice switch ON (owner 30 Nov): told by face_mirror on this
                # call's socket, first at this `ready`'s publish below (the profile known)
                face_mirror.robot_voice_to(self._send_json, lambda: getattr(self, "_play_until", 0.0) or 0.0)
            face_mirror.publish_json(payload)

    def _note_ceremony_picture(self, payload: dict, *, own: bool) -> None:
        """What the robot face is about to show, for the ceremony page's "ตอบสด" (app/ceremony.py
        note_face_message): `own` = her own tool's result (the receive loop), else a picture or a
        clear the server put up itself (`_story_picture`: a cue's `show`, a stopped cue's clear).
        A picture of her live answer is taken off at the next line pressed. Never raises."""
        if not getattr(self, "_robot_face_claim", False):
            return
        try:
            from app import ceremony

            ceremony.note_face_message(self, payload, own=own)
        except Exception:                          # noqa: BLE001 -- the face's message goes out
            logger.exception("ceremony: noting the face's picture")

    def _note_ceremony_words(self) -> None:
        """The host's words so far in this utterance, for the event screen's topic slide while the ceremony
        page's "ตอบสด" is open (app/ceremony_motion.py: the server decides, never the model). Runs on every
        caption of every call (the sales robot's too): `wants_words` is asked FIRST -- not the ceremony app's
        call, no window open, or no slide to show = nothing else runs, the caption is not even read. The words
        go nowhere but the matcher (no log, no screen). Never raises."""
        try:
            from app import ceremony_motion

            if settings.ceremony_follow_host:
                # "ทั้งพิธีคุยสด" (owner 24 Nov, app/ceremony_follow.py): the host's words against the host line of
                # the next cue of the order -- the server decides. Off (default) = this line does not exist.
                from app import ceremony_follow

                if ceremony_follow.wants_words(self):
                    ceremony_follow.on_host_words(self, heard.latest_caption(self))
            if not ceremony_motion.wants_words(self):
                return
            ceremony_motion.on_host_words(self, heard.latest_caption(self))
        except Exception:                          # noqa: BLE001 -- the screen, never the call
            logger.exception("ceremony: the host's topic")

    def _note_ceremony_answer(self, text) -> None:
        """Her live answer's words (text) or its end (None) for the live-first slide picker
        (app/ceremony_follow.py `on_answer_words` / `on_answer_done`). Only with follow on; nothing else runs.
        The words go nowhere but the matcher. Never raises."""
        try:
            if not settings.ceremony_follow_host:
                return
            from app import ceremony_follow

            if text is None:
                ceremony_follow.on_answer_done(self)
            else:
                ceremony_follow.on_answer_words(self, text)
        except Exception:                          # noqa: BLE001 -- the call, never the picker
            logger.exception("ceremony: her answer for the picker")

    def _mirrored(self) -> bool:
        """This call is the robot face's and a room screen may copy it
        (MIRROR_PORT): the sales room's desk page and MULTI_SESSION never."""
        return (bool(settings.mirror_port) and bool(getattr(self, "_robot_face_claim", False))
                and not settings.multi_session)


#: The voice session that owns the robot right now.
#:
#: There is exactly one of everything downstream: one Canva window, one
#: screen, one set of lights, one `slides.STATE` holding one tour position.
#: That is not a limitation to be engineered away — it is a description of a
#: robot standing in a room. The bug was that nothing said so. A second
#: connection got its own VoiceSession and then quietly shared all the global
#: state with the first: two tours writing one position, two models steering
#: one Canva window, and the tell would be a deck that "randomly" jumped.
#:
#: Easy to hit by accident, too. Reload the page without the old socket
#: closing cleanly and you have two.
_active: VoiceSession | None = None


#: Segment ids handed to focus and the voice prints. Per process, not per
#: gate: a voice print still being computed when its session ends would
#: otherwise report "segment 3" into the next session, whose own segment 3
#: is somebody else — focus drops ids it never saw closed.
_SEGMENT_IDS = itertools.count(1)


class _VoiceprintWorker:
    """The one thread voice prints run on (VOICEPRINT_ENABLED).

    Off the audio path by construction: `submit` is a non-blocking put into
    a small bounded queue, and a full queue drops the segment (with a log
    row) rather than wait — a late voice print is worth less than a guest's
    audio arriving on time. Started on first use, so a machine with the
    switch off never has the thread at all.

    The session boundary goes through the same queue (`forget`): pending
    prints of the old session are discarded, and `voiceprint.reset()` runs
    on this thread, after any print already in flight — never beside it.
    Voice prints are never kept past the session (spec).
    """

    MAX_PENDING = 4

    def __init__(self) -> None:
        self._q: queue.Queue = queue.Queue(maxsize=self.MAX_PENDING)
        self._thread: threading.Thread | None = None
        self._gen = 0
        self._missing = False
        self._failed_at = 0.0

    def submit(self, segment: int, t0: float, t1: float, pcm16: bytes) -> None:
        if self._missing:
            return
        self._start()
        try:
            self._q.put_nowait(("segment", self._gen, contextvars.copy_context(),
                                (segment, t0, t1, pcm16)))
        except queue.Full:
            turnlog.record("voiceprint_dropped", segment=segment)

    def forget(self) -> None:
        """Session boundary. A no-op until the thread exists."""
        if self._thread is None:
            return
        self._gen += 1
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        try:
            self._q.put_nowait(("reset", self._gen, None, None))
        except queue.Full:            # pragma: no cover - drained just above
            pass

    def _start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="voiceprint",
                                            daemon=True)
            self._thread.start()

    def _run(self) -> None:
        import importlib
        import sys

        while True:
            kind, gen, ctx, args = self._q.get()
            if kind == "reset":
                module = sys.modules.get("app.voiceprint")
                reset = getattr(module, "reset", None) if module is not None else None
                if reset is not None:
                    try:
                        reset()
                    except Exception:
                        logger.exception("voiceprint.reset failed")
                continue
            if gen != self._gen:
                continue                  # the session it belonged to has ended
            try:
                module = importlib.import_module("app.voiceprint")
            except ImportError:
                logger.warning("VOICEPRINT_ENABLED but app/voiceprint.py is not "
                               "importable — voice prints off until restart")
                self._missing = True
                continue
            try:
                ctx.run(module.segment, *args)
            except Exception:
                now = time.monotonic()
                if now - self._failed_at > 60.0:
                    self._failed_at = now
                    logger.exception("voiceprint.segment failed")


_voiceprints = _VoiceprintWorker()


def _reset_conversation_state() -> None:
    import sys

    for name in ("app.tools.slides", "app.tools.calc"):
        module = sys.modules.get(name)
        if module is not None:
            (module.reset_state if name.endswith("slides") else module.reset)()
    heard.forget()
    display.set_audio_lead(0)
    display.cancel_pending_reveal()
    # Listening focus: who spoke, the voice clusters and the main speaker
    # belong to one conversation (the room — faces in view — stays).
    from app import focus

    focus.reset()
    _voiceprints.forget()


async def handle_connection(ws: WebSocket, provider: str | None = None, voice: str | None = None,
                            profile: str | None = None, lang: str | None = None,
                            summoned: bool = False) -> None:
    """Run a voice session, taking the robot over from any previous one.

    Newest wins rather than newest rejected. A stale tab must not be able to
    lock the robot out — the person standing in front of it has no idea some
    other browser somewhere is still holding a socket open, and "the robot
    stopped working, restart the server" is a worse failure than "your old
    tab stopped working".
    """
    global _active

    # MULTI_SESSION: a shared test server has no robot to take over — many
    # browsers, no machine. Nobody supersedes anybody, and nobody becomes
    # `_active`: leaving the slot empty is what keeps `events.announce`
    # structurally unable to deliver one tester's event into another
    # tester's conversation, rather than relying on those events never
    # firing. The machine-bound tool groups are already stripped in
    # `enabled_tool_groups`, so the shared state the takeover exists to
    # clear (slides.STATE, the calc sheet) can never be written here.
    single_session = not settings.multi_session
    previous = _active if single_session else None
    if previous is not None:
        logger.info("a new voice session took over — closing the previous one")
        turnlog.record("session_takeover")
        note_end = getattr(previous, "_note_end", None)
        if callable(note_end):
            note_end("superseded")        # its own session_end says why
        # The ceremony app's call is over the moment another takes the robot (the Event app's
        # face, a desk tab): `ceremony.on()` already reads that from `_active`; this says so.
        from app import ceremony as _ceremony

        _ceremony.release(previous, "superseded")
        try:
            await previous._send_json({
                "type": "error",
                "code": "superseded",
                "message": "เปิดหน้าใหม่แล้ว หน้านี้จึงหยุดทำงาน",
            })
            await previous.ws.close()
        except Exception:
            pass          # it was probably already dead; that is why we're here

        # The robot is being handed over, so the tour it was mid-way through
        # belongs to nobody. Leaving it running would have the new session
        # inherit a position from a conversation it never had.
        from app.tools import slides

        slides.reset_state()
        # The ROI sheet holds the previous guest's budget and assumptions —
        # numbers, which are more personal than slides. Same rule as the
        # transcript wipe: one visitor's figures are not the next one's
        # business. sys.modules, not an import: importing would register the
        # calc tools on machines whose TOOL_GROUPS excludes them.
        import sys as _sys

        _calc = _sys.modules.get("app.tools.calc")
        if _calc is not None:
            _calc.reset()

    if single_session:
        _reset_conversation_state()

    session = VoiceSession(ws, provider_name=provider, voice=voice, profile=profile, lang=lang,
                           summoned=summoned)
    if single_session:
        _active = session
        # Listening focus: only a camera-opened (summoned) call needs a face
        # in front; a call a person started is heard from outside the lens.
        from app import focus

        focus.begin_session(summoned)
        # The conversation this session's segments belong to — taken after
        # `_reset_conversation_state` above bumped it (see `_segment_closed`).
        session._focus_epoch = focus.epoch()
    import uuid

    log_token = turnlog.session_id.set(uuid.uuid4().hex)
    from app import plan_display

    plan_display.register(turnlog.session_id.get(),
                          lambda command: ws.send_text(json.dumps(command, ensure_ascii=False)))
    # An offline-first call (OFFLINE_FALLBACK, link known down) says so from
    # its first row; with the switch off `_offline_first` is always None.
    turnlog.record("session_start",
                   provider="offline" if session._offline_first else session.provider_name,
                   voice=session.voice,
                   # (walking chat's review 27 Nov: the event's, the ceremony's and the sales calls looked alike in the logs)
                   profile=getattr(session, "profile", None))
    try:
        await session.run()
    finally:
        # Acks this session was waiting for resolve `disconnected` now, not
        # at their timeout; its caps, nav state and issued run ids go with it.
        robot_face_link.session_closed(session)
        # ...and the ceremony mode, if this was the ceremony app's call (another session's
        # is left alone: a superseded call closing late must not end the new one's mode).
        from app import ceremony as _ceremony

        _ceremony.release(session, getattr(session, "_end_reason", None) or "ended")
        heard.forget(session)
        if getattr(session, "_head_follow", None) is not None and _active is session:
            # Only the call that owned the head (a superseded call closing late must not unsettle
            # the live one's), and never a reason for the rest of this cleanup not to run: `_active`
            # left set is a robot that never greets again (review 6 Nov).
            try:
                from app import head_follow as _head_follow

                _head_follow.call_ended()
            except Exception:                # noqa: BLE001
                logger.exception("head follow: call end not recorded")
        try:
            # the robot's own speaker (hall-voice switch, app/face_mirror.py): this call's sink only, before any await --
            # `call_ended` below runs after awaits a new call's `ready` can land in (review 30 Nov)
            face_mirror.robot_voice_release(session._send_json)
            if _active is session:
                _reset_conversation_state()
                _active = None
            # A superseded visitor cannot wipe the new owner's subtitles.
            if _active is None:
                await display.clear_subtitle()
                await display.set_phase("idle")
                # ...nor the room screen's face (app/face_mirror.py)
                if session._mirrored():
                    face_mirror.call_ended()
            # Why, as a category (browser_closed / stop / upstream_error /
            # upstream_closed / dial_failed / idle_timeout / goodbye /
            # superseded / ...): 20 Oct's lost calls read heard -> session_end.
            turnlog.record("session_end", reason=getattr(session, "_end_reason", None) or "unknown")
        finally:
            plan_display.unregister(turnlog.session_id.get())
            turnlog.session_id.reset(log_token)
