"""The opening ceremony through an internet outage (CEREMONY_OFFLINE_KEEP, 26 Nov 2026).

Owner, the night before the second day: "อยากให้ถึงวันจริงสามารถรันทุกอย่างได้เองและดี". A read-only
review that night found that the scripted ceremony needs no Gemini at all -- its lines are her own
recordings, its walks are the board's, its films and lights are the room's -- and yet stopped whole when
the internet did: the ceremony mode IS the ceremony app's call (app/ceremony.py `on()` reads
`session._active`), and the call ended with Gemini -- a dial that failed, or a drop whose one resume
and one fresh try failed (providers/gemini.py `_reconnect`). With the call gone every press was refused
`not_ceremony_app`, every recorded cue `no_call`, every walk `no_call` after 8 s, card 1 ended 10 s
later (`event_tour._ceremony_lost`), the debut refused, the staff page's heartbeat window fell from
inf to 5 s.

So the call does not end. `Keeper` is the ceremony call's provider: Gemini, and -- when Gemini cannot
be had -- the offline voice under the SAME call on the same page socket (the rates are the same, the
page is told nothing: its `ready` stands). `session._active`, the ceremony's claim, the robot face's
call and `session.provider` (this object: its identity never changes, so a press in flight is never
"no_call") all stay as they were; none of event_host / event_walk / event_tour needed a change.

What the offline voice is HERE: deaf (app/providers/offline.py `listens=False`) -- no gate, no
recognizer loaded, nothing routed, every server text dropped. It plays the recorded lines staff press
(`play_recorded`, the same road a press takes over Gemini: event_cues `_recorded_line`) and nothing
else: "no live answers" and "follow mode gets no captions" by construction, so nothing heard in a hall
full of people can start a line. A cue with no recording a person listened to cannot be read offline
-- event_cues refuses it `offline` at once, as it always did.

Going offline (`_go_offline`, a `ceremony_offline` row with action "on"):
* the dial fails -- any category: the voice here says only approved, pressed recordings, so no failure
  is a reason to prefer a dead ceremony (the phone says which: network or not);
* the link is already known down (net_health's prober, NET_STATUS on the robot) -- no 10 s deaf dial;
* the live call's stream ends for good (Gemini's own rejoins have failed). A recorded line still being
  pushed then is played to its end first (`GeminiProvider.line_tail`): her voice to the room needs no
  network, and a line cut in half is the one thing the room would hear of the outage.

Coming back (`_back`): in place, never by ending the call (ending it is exactly the gap this exists
to close: claim off, card 1's clock, the follow mode re-armed). When the link answers (the prober, or
a probe of our own) and the ceremony is quiet -- no line pressed/said/still heard, no walk, no gesture,
no card, no debut, no press in flight, her voice played out -- for BACK_QUIET_S, a fresh Gemini is
dialled BESIDE the offline voice (the room hears nothing of a failed dial), and swapped in only if the
ceremony is still quiet right after (looked at with nothing awaited between the look and the swap);
busy for BACK_HOLD_S = closed, tried again later. A failed dial waits BACK_RETRY_S, doubling up to BACK_RETRY_MAX_S. A fresh
session remembers nothing said before -- in the ceremony that is nothing: her lines are recordings.

Off (the default) the server never imports this: `session.VoiceSession._ceremony_keep` is False and
every call, the ceremony's too, is byte for byte what it was (tests/test_ceremony_offline.py holds the
old error-and-close). Never the sales robot's calls: profile `ceremony` on the robot face only
(`applies`). The first dial and every dial back are bounded (FIRST_DIAL_MAX_S / BACK_DIAL_MAX_S);
one failed pass of the way back never ends it.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time

from app import turnlog
from app.config import settings
from app.providers.base import ProviderEvent

logger = logging.getLogger("condo_voice.ceremony_offline")

#: What the ceremony page shows while the call is on the offline voice (`snapshot()["text_th"]`).
TEXT_TH = "เน็ตหลุด — โหมดกดเองยังใช้ได้"
#: ...when it was not the network (a quota, a refused key): the presses work all the same.
TEXT_NOT_NET_TH = "ต่อ Gemini ไม่ได้ — โหมดกดเองยังใช้ได้"
#: The second line: where the way back stands.
BACK_TH = {
    "waiting_net": "รอเน็ตกลับ — Emma ตอบสดไม่ได้ ทีมงานกดบทเอง",
    "waiting_quiet": "เน็ตกลับแล้ว — จะกลับไปคุยสดเองตอนไม่มีบท/การเดิน/การ์ดค้าง",
    "dialling": "กำลังต่อ Gemini กลับ",
    "dial_failed": "ต่อ Gemini กลับไม่สำเร็จ — จะลองใหม่เอง",
}
#: The categories that read "เน็ตหลุด"; any other (quota, auth, a refused setup ...) reads TEXT_NOT_NET_TH.
_NETWORK = ("network", "closed")

#: How often the way back looks.
BACK_WATCH_S = 1.0
#: The ceremony quiet this long before Gemini is dialled (a press a second after a line ends is common).
BACK_QUIET_S = 3.0
#: Without a background prober, the link is asked at most this often.
BACK_RECHECK_S = 10.0
#: A Gemini that opened waits this long for a quiet moment to be swapped in, else it is closed.
BACK_HOLD_S = 30.0
#: A dial back that has not opened in this long has failed (a timeout: the network's category).
BACK_DIAL_MAX_S = 30.0
#: ...and the call's FIRST dial: CONNECT_TIMEOUT_S is 0 on the robot and a setup reply that stalls
#: (~40 s seen) left the call with no provider at all -- every press `no_call`, every walk ringing the
#: bell. A healthy dial takes 1-3 s; one slower than this goes offline and comes back in place.
FIRST_DIAL_MAX_S = 12.0
#: After a dial back that failed (or found no quiet moment): wait this long, doubling, up to the max.
BACK_RETRY_S = 30.0
#: (was 300: review 26 Nov -- on a flapping link the doubling reached 5 min and, never reset within an outage, held live
#: answers and the auto-cues off up to 5 min after the internet was back. A dial is bounded (BACK_DIAL_MAX_S) and silent.)
BACK_RETRY_MAX_S = 60.0
#: A recorded line under way when the live call was lost: played out at most this long.
LINE_TAIL_MAX_S = 90.0

#: For the ceremony page (one robot, one ceremony call): the keeper on the offline voice now, since
#: when (monotonic), why ("dial" / "drop" / "net_state"), the failure's category, the way back's stage.
STATE: dict = {"keeper": None, "on": False, "since": None, "why": None, "category": None,
               "back": None, "busy": None}


def reset() -> None:
    STATE.update(keeper=None, on=False, since=None, why=None, category=None, back=None, busy=None)


def applies(profile: str, provider_name: str, robot_face: bool) -> bool:
    """This call is kept through an outage: the switch on, the Emma Ceremony app's face, Gemini."""
    return (bool(settings.ceremony_offline_keep) and profile == "ceremony"
            and provider_name == "gemini" and bool(robot_face))


def offline_provider(voice: str, instructions: str, dial_kwargs: dict):
    """The ceremony's offline voice: deaf, recordings only (app/providers/offline.py `listens=False`).
    Built directly, not through get_provider: that name exists only with OFFLINE_FALLBACK on, and this
    switch must not turn the sales backup on."""
    from app.providers.offline import OfflineProvider

    return OfflineProvider(voice, instructions, greeting=None,
                           use_tools=bool(dial_kwargs.get("use_tools", True)),
                           vad_floor=dial_kwargs.get("vad_floor"), listens=False)


def _kind(exc: BaseException) -> str:
    """session._provider_failure_kind: a category, never the exception's text."""
    try:
        from app.session import _provider_failure_kind

        return _provider_failure_kind(exc if isinstance(exc, Exception) else Exception(str(exc)))
    except Exception:                                    # noqa: BLE001
        return "provider"


async def _close_quietly(provider, exc_info=(None, None, None)) -> None:
    if provider is None:
        return
    try:
        await provider.__aexit__(*exc_info)
    except Exception:                                    # noqa: BLE001 -- a dead call's close
        logger.debug("ceremony offline: closing a provider", exc_info=True)


_late: set = set()


async def _enter_bounded(provider, timeout_s: float):
    """`provider.__aenter__()` within `timeout_s` (gemini.py `_enter_within`'s shape): a task of its own,
    not asyncio.wait_for -- that waits for the cancelled dial to clean up, and websockets' close on a dead
    link is another 10 s. An abandoned dial is closed in the background whatever it does."""
    task = asyncio.ensure_future(provider.__aenter__())

    def close_late(_task) -> None:
        closing = asyncio.ensure_future(_close_quietly(provider))
        _late.add(closing)
        closing.add_done_callback(_late.discard)

    try:
        done, _pending = await asyncio.wait({task}, timeout=max(0.01, float(timeout_s)))
    except asyncio.CancelledError:
        task.cancel()
        task.add_done_callback(close_late)
        raise
    if task in done:
        return task.result()
    task.cancel()
    task.add_done_callback(close_late)
    raise TimeoutError("the Gemini Live dial took longer than %gs" % timeout_s)


def _known_down() -> bool:
    """net_health already says the link is down (its prober runs: NET_STATUS / OFFLINE_FALLBACK), or two
    dials in a row failed for the network and the back-off is not over. Never raises: unknown = dial."""
    try:
        from app import net_health

        if not net_health.watched():
            return False
        return net_health.health.offline() or net_health.health.dial_backoff_left() > 0
    except Exception:                                    # noqa: BLE001
        return False


def _note_dial(category: str | None) -> None:
    """A dial's outcome for net_health (its lamp; every decision it feeds elsewhere is OFFLINE_FALLBACK's)."""
    try:
        from app import net_health

        if category is None:
            net_health.note_dial_success()
        else:
            net_health.note_dial_failure(category)
    except Exception:                                    # noqa: BLE001
        logger.debug("ceremony offline: net_health", exc_info=True)


# ---- what is under way in the ceremony (the way back waits for none of it) ------------------------

def _line() -> bool:
    from app import event_cues

    return bool(event_cues.line_audible())


def _walk() -> bool:
    from app import event_walk

    return bool(event_walk.walking())


def _moving() -> bool:
    from app import event_host

    return bool(event_host.robot_moving())


def _card() -> bool:
    from app import event_tour

    return bool(event_tour.active())


def _debut() -> bool:
    from app import ceremony_reveal

    return bool(ceremony_reveal.running())


def _press() -> bool:
    from app import ceremony, event_order

    return (event_order.STATE.get("pressing") is not None
            or int(ceremony.STATE.get("script_presses") or 0) > 0)


#: (name, probe): the first that says yes is what the way back is waiting for. A probe that fails is
#: "busy" -- the offline voice keeps working; only the return waits.
PROBES = (("line", _line), ("walk", _walk), ("moving", _moving), ("card", _card), ("debut", _debut),
          ("press", _press))


def busy_reason(keeper: "Keeper | None" = None, now: float | None = None) -> str | None:
    now = time.monotonic() if now is None else now
    if keeper is not None and keeper._voice_until(now) > now:
        return "voice"
    for name, probe in PROBES:
        try:
            if probe():
                return name
        except Exception:                                # noqa: BLE001 -- unknown = wait
            # loud once: a probe that always fails keeps the call off Gemini for good (review 26 Nov)
            if name not in _PROBE_FAILED:
                _PROBE_FAILED.add(name)
                logger.warning("ceremony offline: the %s probe fails -- Gemini waits for it", name,
                               exc_info=True)
            return name
    return None


_PROBE_FAILED: set = set()


# ---- the provider ---------------------------------------------------------------------------------

class Keeper:
    """The ceremony call's provider with CEREMONY_OFFLINE_KEEP on (see the module doc). Everything the
    session and the ceremony's modules read of a provider -- `play_recorded`, `stop_line`, `model`,
    `_vad_gate`, `_recorded`, ... -- is the provider of NOW's (`__getattr__`); what changes between
    them is kept here so the next one gets it too (`watch_segments`, `stand_down_floor`, one_voice's
    door)."""

    #: event_cues.play_line plays a scene's recording on this call's offline voice too (it refuses
    #: the sales backup's: that one answers by itself).
    keeps_ceremony = True

    def __init__(self, session, live, make_live, make_offline) -> None:
        self._session = session
        self._live = live
        self._make_live = make_live
        self._make_offline = make_offline
        self._active = live
        self._offline = None
        self._pending = None
        self._closing = False
        self._back_task: asyncio.Task | None = None
        self._watching = None
        self._stood_down = False
        self._mic_failed = None
        # (all of the keeper's own state here: a name missing from it would be read off the active voice)
        self._door = None
        self._asked_at = -1e9
        self._probe_ok = False
        # the page's `ready` is Gemini's whichever voice opened (it is never sent again)
        self.input_sample_rate = getattr(live, "input_sample_rate", 16000)
        self.output_sample_rate = getattr(live, "output_sample_rate", 24000)
        self.session_limit_minutes = getattr(live, "session_limit_minutes", 15)
        self.auto_resumes = getattr(live, "auto_resumes", True)
        self.voice = getattr(live, "voice", None)
        self.instructions = getattr(live, "instructions", "")

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        active = self.__dict__.get("_active")
        if active is None:
            raise AttributeError(name)
        return getattr(active, name)

    @property
    def offline(self) -> bool:
        """The call is on the offline voice now."""
        return self._offline is not None and self._active is self._offline

    # ---- open / close ----

    async def __aenter__(self) -> "Keeper":
        if _known_down():
            # no 10 s deaf dial into a link already known down: the ceremony's presses work at once
            if await self._go_offline("net_state", "network"):
                return self
        started = time.monotonic()
        try:
            await _enter_bounded(self._live, FIRST_DIAL_MAX_S)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            kind = _kind(exc)
            took = time.monotonic() - started
            logger.warning("ceremony: could not open the voice session (%s, %.1fs): %s", kind, took,
                           str(exc)[:300])
            turnlog.record("provider_error", category=kind, ms=round(took * 1000), fallback="ceremony_offline")
            _note_dial(kind)
            if await self._go_offline("dial", kind):
                return self
            raise                                        # the offline voice did not open either: as ever
        _note_dial(None)
        return self

    async def __aexit__(self, *exc_info):
        self._closing = True
        task = self._back_task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        seen: set[int] = set()
        for provider in (self._active, self._pending, self._offline, self._live):
            if provider is None or id(provider) in seen:
                continue
            seen.add(id(provider))
            await _close_quietly(provider, exc_info if provider is self._active and exc_info else (None, None, None))
        if STATE["keeper"] is self:
            if STATE["on"]:
                turnlog.record("ceremony_offline", action="off", reason="call_ended",
                               offline_s=round(time.monotonic() - (STATE["since"] or time.monotonic())))
            reset()
        return False

    # ---- in ----

    async def send_audio(self, pcm16: bytes) -> None:
        provider = self._active
        try:
            await provider.send_audio(pcm16)
        except Exception:                                # noqa: BLE001 -- the mic never ends the ceremony's call
            if self._mic_failed is not provider:
                self._mic_failed = provider
                logger.exception("ceremony: the mic could not go to the voice -- dropped (the call stays)")

    async def send_text(self, text: str, *args, **kwargs):
        return await self._active.send_text(text, *args, **kwargs)

    def watch_segments(self, hook, *, keep_audio: bool = False) -> bool:
        self._watching = (hook, keep_audio)
        ok = bool(self._active.watch_segments(hook, keep_audio=keep_audio))
        # on the deaf offline voice there is nothing to report; Gemini gets the hook when it is back
        return ok or self.offline

    def stand_down_floor(self) -> None:
        self._stood_down = True
        self._active.stand_down_floor()

    def _reapply(self, provider, door=None) -> None:
        if door is not None:
            gate = getattr(provider, "_vad_gate", None)
            if gate is not None:
                gate.voice_door = door
        if self._watching is not None:
            hook, keep = self._watching
            try:
                provider.watch_segments(hook, keep_audio=keep)
            except Exception:                            # noqa: BLE001
                logger.exception("ceremony: segments on the new voice")
        if self._stood_down:
            try:
                provider.stand_down_floor()
            except Exception:                            # noqa: BLE001
                logger.exception("ceremony: the floor on the new voice")

    # ---- out ----

    async def events(self):
        while not self._closing:
            inner = self._active
            error_text = None
            stream = inner.events()
            try:
                async for event in stream:
                    if event.kind == "error" and inner is self._live:
                        # the live call's end -- said below, if nothing takes over (never as text on the page)
                        error_text = event.text or ""
                        continue
                    yield event
            except asyncio.CancelledError:
                raise
            except Exception as exc:                     # noqa: BLE001 -- a stream that broke is a stream that ended
                logger.exception("ceremony: the voice's stream failed")
                error_text = str(exc)
            finally:
                with contextlib.suppress(Exception):
                    await stream.aclose()
            if self._closing:
                return
            if inner is not self._active:
                # swapped by `_back` (Gemini back in place of the offline voice): its stream from here.
                # The session clears what it tracked of the old one (TURN_IDLE_TRACKS_TOOLS).
                yield ProviderEvent(kind="reconnected")
                continue
            if inner is self._live:
                # Gemini's own rejoins have failed: its line under way first, then the offline voice
                async for event in self._line_tail(inner):
                    yield event
                category = _kind(Exception(error_text)) if error_text else "closed"
                if await self._go_offline("drop", category):
                    yield ProviderEvent(kind="reconnected")
                    continue
                if error_text is not None:
                    yield ProviderEvent(kind="error", text=error_text)
                return
            return                                       # the offline voice's stream ends only when closed

    async def _line_tail(self, live):
        tail = getattr(live, "line_tail", None)
        if not callable(tail):
            return
        started, n = time.monotonic(), 0
        try:
            async for event in tail(LINE_TAIL_MAX_S):
                n += 1
                yield event
        except Exception:                                # noqa: BLE001 -- the line, not the call
            logger.exception("ceremony: the rest of the line after the drop")
        if n:
            turnlog.record("ceremony_offline", action="line_tail", events=n,
                           seconds=round(time.monotonic() - started, 1))

    # ---- the offline voice ----

    async def _go_offline(self, why: str, category: str) -> bool:
        try:
            offline = self._make_offline()
            await offline.__aenter__()
        except Exception:                                # noqa: BLE001
            logger.exception("ceremony: the offline voice did not open -- the call ends as it always did")
            turnlog.record("ceremony_offline", action="failed", why=why, category=category)
            return False
        dead = self._live
        # one_voice's door (ONE_VOICE_PROFILES) lives on Gemini's gate: carried to the next Gemini
        self._door = getattr(getattr(dead, "_vad_gate", None), "voice_door", None)
        self._offline = offline
        self._active = offline
        self._reapply(offline)
        self._settle_turn()
        STATE.update(keeper=self, on=True, since=time.monotonic(), why=why, category=category,
                     back="waiting_net", busy=None)
        turnlog.record("ceremony_offline", action="on", why=why, category=category)
        logger.warning("ceremony: no Gemini (%s, %s) -- the call goes on with the offline voice: "
                       "staff's presses only, no live answers, no captions", why, category)
        await _close_quietly(dead)
        if self._back_task is None or self._back_task.done():
            # (in the call's own context: a Gemini dialled from here declares the ceremony's tools)
            self._back_task = asyncio.create_task(self._back(), name="ceremony-offline-back")
        return True

    def _settle_turn(self) -> None:
        """A turn of the lost call's that never ended must not hold announcements and presses up
        (`turn_idle`): nothing of that call is coming any more."""
        idle = getattr(self._session, "turn_idle", None)
        if idle is not None and not idle.is_set():
            idle.set()
            if hasattr(self._session, "_idle_held_by_tools"):
                self._session._idle_held_by_tools = False

    def _voice_until(self, now: float) -> float:
        """When her voice already handed to the page ends: the offline voice's clock, the session's."""
        until = 0.0
        offline = self._offline
        if offline is not None:
            until = float(getattr(offline, "_audio_until", 0.0) or 0.0)
        audible = getattr(self._session, "_array_audible_until", None)
        if callable(audible):
            try:
                until = max(until, float(audible(now)))
            except Exception:                            # noqa: BLE001
                pass
        return until

    # ---- the way back ----

    async def _back(self) -> None:
        retry_at, fails, quiet_from = 0.0, 0, None
        self._asked_at, self._probe_ok = -1e9, False
        while not self._closing and self.offline:
            await asyncio.sleep(BACK_WATCH_S)
            try:
                now = time.monotonic()
                if now < retry_at:
                    continue
                if not await self._link_back(now):
                    quiet_from = None
                    _back_stage(self, "waiting_net")
                    continue
                now = time.monotonic()
                why = busy_reason(self, now)
                if why is not None:
                    quiet_from = None
                    _back_stage(self, "waiting_quiet", why)
                    continue
                quiet_from = now if quiet_from is None else quiet_from
                if now - quiet_from < BACK_QUIET_S:
                    _back_stage(self, "waiting_quiet")
                    continue
                if await self._dial_back():
                    return
            except asyncio.CancelledError:
                raise
            except Exception:                            # noqa: BLE001 -- one bad pass: the next one tries again
                # (review 26 Nov: one exception used to end the way back for the rest of the ceremony)
                logger.exception("ceremony: the way back to Gemini failed once -- trying again later")
                _back_stage(self, "dial_failed")
            fails += 1
            retry_at = time.monotonic() + min(BACK_RETRY_MAX_S, BACK_RETRY_S * 2 ** (fails - 1))
            quiet_from = None

    async def _link_back(self, now: float) -> bool:
        from app import net_health

        if net_health.watched() and net_health.health.offline():
            return False                                 # the prober's word (two answers in a row move it)
        if now - self._asked_at >= BACK_RECHECK_S:
            self._asked_at = now
            self._probe_ok = bool(await net_health.probe_now())
        return self._probe_ok and not net_health.health.offline()

    async def _dial_back(self) -> bool:
        new = self._pending = self._make_live()
        _back_stage(self, "dialling")
        started = time.monotonic()
        try:
            # bounded: CONNECT_TIMEOUT_S is 0 on the robot, and a setup read that stalls (~40 s seen) would
            # hold the way back for good
            await _enter_bounded(new, BACK_DIAL_MAX_S)
        except asyncio.CancelledError:
            self._pending = None
            await _close_quietly(new)
            raise
        except Exception as exc:                         # noqa: BLE001
            self._pending = None
            kind = _kind(exc)
            await _close_quietly(new)
            _note_dial(kind)
            logger.warning("ceremony: Gemini is not back yet (%s): %s", kind, str(exc)[:200])
            turnlog.record("ceremony_offline", action="dial", ok=False, category=kind,
                           ms=round((time.monotonic() - started) * 1000))
            _back_stage(self, "dial_failed")
            return False
        _note_dial(None)
        turnlog.record("ceremony_offline", action="dial", ok=True, ms=round((time.monotonic() - started) * 1000))
        deadline = time.monotonic() + BACK_HOLD_S
        while not self._closing:
            why = busy_reason(self)
            if why is None:
                break
            _back_stage(self, "waiting_quiet", why)
            if time.monotonic() >= deadline:
                self._pending = None
                await _close_quietly(new)
                turnlog.record("ceremony_offline", action="dial_dropped", busy=why)
                return False
            await asyncio.sleep(0.2)
        if self._closing:
            return False                                 # (__aexit__ closes the pending one)
        # The swap: nothing awaited between the last look and here.
        old = self._offline
        offline_s = round(time.monotonic() - (STATE["since"] or time.monotonic()))
        door = getattr(self, "_door", None)
        self._live = new
        self._active = new
        self._pending = None
        self._offline = None
        self._reapply(new, door)
        if STATE["keeper"] is self:
            STATE.update(on=False, since=None, why=None, category=None, back=None, busy=None)
        turnlog.record("ceremony_offline", action="off", reason="network_back", offline_s=offline_s)
        logger.info("ceremony: Gemini is back -- in place of the offline voice after %ss", offline_s)
        # its stream returns once closed: `events` reads Gemini's from there
        await _close_quietly(old)
        return True


def _back_stage(keeper: Keeper, stage: str, busy: str | None = None) -> None:
    if STATE["keeper"] is keeper and STATE["on"]:
        STATE["back"], STATE["busy"] = stage, busy


# ---- the ceremony page (/ceremony/state) ---------------------------------------------------------

def snapshot() -> dict | None:
    """`offline` on GET /ceremony/state: None with the switch off (no key: the page as before).
    {"on": False} on Gemini; on the offline voice {"on": True, "since_s", "why", "category", "back",
    "busy", "text_th", "back_th"} -- categories and seconds only."""
    if not settings.ceremony_offline_keep:
        return None
    keeper = STATE["keeper"]
    on = bool(STATE["on"]) and keeper is not None
    if on:
        try:
            from app import ceremony

            on = ceremony.active_session() is keeper._session
        except Exception:                                # noqa: BLE001
            on = False
    if not on:
        return {"on": False}
    category = STATE["category"]
    return {"on": True, "since_s": round(time.monotonic() - (STATE["since"] or time.monotonic())),
            "why": STATE["why"], "category": category, "back": STATE["back"], "busy": STATE["busy"],
            "text_th": TEXT_TH if category in _NETWORK else TEXT_NOT_NET_TH,
            "back_th": BACK_TH.get(STATE["back"] or "")}
