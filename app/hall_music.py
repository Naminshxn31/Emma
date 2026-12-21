"""The music under the logo on the hall's screen (owner 30 Nov 2026 ~21:15: "ตอนเราเชื่อมจอเวลาเปิดโลโก้ให้เปิดเพลงในไฟล์นี้
ด้วยได้ไหม C:\\Users\\Lenovo\\Desktop\\videoplayback (1).mp4 แล้วก็ให้มันหยุดตอน emma เริ่ม หรือเพิ่มปุ่มเปิดปิดเพลงมา").

The file is the OWNER's, on the hall laptop's desktop; that laptop's agent serves it to its own page (its /hall-music
route, ROOM_AGENT_HALL_MUSIC) -- nothing of it passes through the robot, and this server never calls that agent for it
(the agent's own tests hold that: no app module but the agent's names it). This module only says WHEN, to the hall
screens (`mirror_music` {on, why, src, after_ms}), and the page (client/assets/hall-music.js) plays it only while the show
rests (the logo / the event's backdrop) -- so a line, a slide or the ceremony's call taking the stage silences it there at once.

    ON   the cards page's "เปิดจอใหญ่" (the open the robot asked the laptop for), "ขึ้นโลโก้", "เปิดเพลง"
    OFF  her voice (any call -- the moment Emma starts: face_mirror.publish_audio), a line of the script, a slide, the debut,
         the red stop, the walk's music, the globe's sound or the event's film starting (the hall's speakers are theirs),
         "ปิดเพลง"

Only a PRESS turns it on (review 30 Nov ~22:45). It used to come on when a hall page connected after a minute with none --
which a robot server restart (Android rebooting mid-ceremony) and a long Wi-Fi drop of the hall laptop look exactly like:
the music back in the hall, by itself, after Emma had started. In memory: a server restart = off.

A press while her voice still sounds (her answer reaches the robot 4-6x faster than it is spoken, so its last chunk -- the
voice hook -- has long arrived) waits for her voice's end: `after_ms`, by the call's own clock (session._play_until, the
one face_mirror.robot_voice_to holds). The page says what it does on its alive beat (`music`) -- the cards page shows THAT,
not the server's wish (a press is not music: the laptop may have no file, or a picture-only one)."""
from __future__ import annotations

import json
import logging
import time

logger = logging.getLogger("condo_voice.hall_music")

#: What a hall page may say it is doing (hall-music.js `state()`); anything else is not believed.
PAGE_STATES = ("off", "waiting", "loading", "playing", "no_sound", "not_show", "blocked", "unavailable")
#: Which of several screens' words the cards page shows: the most hopeful.
_RANK = {"playing": 7, "loading": 6, "waiting": 5, "no_sound": 4, "not_show": 3, "blocked": 2, "unavailable": 1, "off": 0}
#: A page's word older than this is not shown (a laptop gone to sleep closes no socket: its last "playing" would stay).
STALE_S = 5.0
#: Her voice's end is waited for at most this long (a clock that never ends must not hold the music for ever).
HOLD_MAX_S = 120.0

#: The music's loudness on the hall page (its <audio> volume, 0..1): the cards page's "เสียงเพลง − / +" (owner 30 Nov
#: ~23:20 "สามารถเพิ่มลดเสียงได้ไหม") moves it a STEP at a time between LEVEL_MIN and 1.0 -- the most an <audio> element
#: plays; louder than that is the laptop's own volume. In memory: a server restart = DEFAULT_LEVEL again.
DEFAULT_LEVEL = 0.55
LEVEL_STEP = 0.1
LEVEL_MIN = 0.05

_state: dict = {"on": False, "why": None, "at": None, "hold_until": None, "level": DEFAULT_LEVEL}
#: queue -> (monotonic time, what that hall page last said it plays)
_pages: dict = {}


def _mirror():
    from app import face_mirror

    return face_mirror


def _url() -> str | None:
    from app import hall_films

    try:
        return hall_films.music_url()
    except Exception:                                   # noqa: BLE001 -- no address = no music, never an error up
        logger.exception("hall music: the laptop's address")
        return None


def _voice_left(now: float) -> float:
    """Seconds of her voice still to sound on the robot by its call's clock (0 = none / not known)."""
    try:
        until = _mirror()._robot_voice.get("until")
        end = float(until() or 0.0) if until is not None else 0.0
    except Exception:                                   # noqa: BLE001 -- a clock that cannot be read holds nothing
        return 0.0
    return max(0.0, min(HOLD_MAX_S, end - now))


def _message(on: bool, why: str | None, url: str | None, now: float) -> dict:
    out: dict = {"type": "mirror_music", "on": bool(on), "why": why}
    if on and url:
        out["src"] = url
        out["level"] = _state["level"]
        hold = _state.get("hold_until")
        if hold is not None and hold > now:
            out["after_ms"] = int((hold - now) * 1000)
    return out


#: The presses that turn it on BY THE WAY (the big screen opened, the logo up) -- not the music's own button.
AUTO_ON = ("open", "logo", "clip")


def speakers_taken(now: float | None = None) -> str | None:
    """Why the hall's speakers are someone else's now: the walk's music ("walk"), the globe's sound ("globe"), the
    debut ("debut") -- None = free. Never raises."""
    try:
        fm = _mirror()
        now = time.monotonic() if now is None else now
        if fm._state.get("catwalk") is not None:
            return "walk"
        globe = fm._state.get("globe")
        if globe is not None and now - globe < getattr(fm, "GLOBE_SOUND_S", 90.0):
            return "globe"
        until = fm._state.get("reveal_until")
        if until is not None and now < until:
            return "debut"
    except Exception:                                   # noqa: BLE001 -- unknown = free (the button still works)
        logger.exception("hall music: whose are the speakers")
    return None


def turn(on: bool, why: str) -> bool:
    """On or off, said to every hall screen now. False = nothing was turned on: no laptop in the table (no address for
    its file). An off is always True (also when it was off already: nothing is sent then). An AUTO_ON while the hall's
    speakers are taken (`speakers_taken`, 17's review 1 Dec: "เปิดจอใหญ่" at 08:59:23 over card 1's live walk music) is
    nothing -- True, as nothing is wrong; the music's own button still turns it on."""
    if on and why in AUTO_ON:
        taken = speakers_taken()
        if taken is not None:
            logger.info("hall music not on (%s): the speakers are the %s's", why, taken)
            return True
    url = _url() if on else None
    if on and not url:
        return False
    if not on and not _state["on"]:
        return True
    now = time.monotonic()
    left = _voice_left(now) if on else 0.0
    _state.update(on=bool(on), why=str(why)[:20], at=now, hold_until=(now + left) if left > 0 else None)
    fm = _mirror()
    if fm._clients:
        fm._put(json.dumps(_message(on, _state["why"], url, now)))
    logger.info("hall music %s (%s)%s", "ON" if on else "off", why, " after her voice, %.1f s" % left if left else "")
    try:
        from app import turnlog

        turnlog.record("hall_music", on=bool(on), why=_state["why"], after_s=round(left, 1))
    except Exception:                                   # noqa: BLE001 -- the log is not the music
        pass
    return True


def volume(step: int) -> float:
    """"เสียงเพลง −" (-1) / "+" (+1): one LEVEL_STEP, held between LEVEL_MIN and 1.0, told to every hall screen at once
    (`mirror_music_level`) -- playing or not: the next start is at it. Returns the level now."""
    now = _state["level"]
    if step > 0:
        new = min(1.0, round(now + LEVEL_STEP, 2))
    elif step < 0:
        # (from 0.15 down: 0.05, never 0 -- "off" is the other button, and a silent "playing" would lie)
        new = max(LEVEL_MIN, round(now - LEVEL_STEP, 2))
    else:
        new = now
    _state["level"] = new
    fm = _mirror()
    if fm._clients:
        fm._put(json.dumps({"type": "mirror_music_level", "level": new}))
    logger.info("hall music level %.2f", new)
    return new


def off(why: str) -> None:
    """The cheap one for the hooks (face_mirror: her every voice chunk): nothing unless it is on."""
    if _state["on"]:
        turn(False, why)


def is_on() -> bool:
    return bool(_state["on"])


def join() -> list[str]:
    """For a screen that joins: what should be. On = where (and how long her voice still holds it); off = said too once it
    has ever been on (a screen back from a Wi-Fi blink may still play what was stopped meanwhile) -- a screen of a day
    with no music is told nothing."""
    now = time.monotonic()
    if _state["on"]:
        url = _url()
        if url:
            return [json.dumps(_message(True, _state["why"], url, now))]
        return [json.dumps(_message(False, "no_laptop", None, now))]
    if _state["why"] is not None:
        return [json.dumps(_message(False, _state["why"], None, now))]
    # Never turned on since this server started -- but a hall page is not restarted with it: it reconnects still holding
    # the music it was told before the restart, plays it at the next logo, and no voice of hers stops it (`off` sends
    # nothing while this says off). Seen on the robot 1 Dec ~08:05 (page "playing", server off). With a laptop to play
    # from, a joining page is told: off.
    if _url() is not None:
        return [json.dumps(_message(False, "restart", None, now))]
    return []


def page_said(queue, said: dict) -> None:
    """A hall page's alive beat (face_mirror.note_alive): its `music`, believed only as one of PAGE_STATES."""
    value = said.get("music")
    if value is None:
        return
    _pages[queue] = (time.monotonic(), value if value in PAGE_STATES else None)


def forget(queue) -> None:
    _pages.pop(queue, None)


def state() -> dict:
    """For the cards page: {"on": the server's word, "why": its last reason, "can": a laptop to play it from, "screen":
    what a hall page said it does within STALE_S (None = none has), "after_s": her voice still holding it}."""
    now = time.monotonic()
    clients = _mirror()._clients
    said = [s for q, (at, s) in list(_pages.items()) if q in clients and s and now - at <= STALE_S]
    hold = _state.get("hold_until")
    return {"on": bool(_state["on"]), "why": _state["why"], "can": _url() is not None,
            "screen": max(said, key=lambda s: _RANK[s]) if said else None,
            "after_s": round(hold - now, 1) if _state["on"] and hold is not None and hold > now else None,
            "level": _state["level"]}


def reset() -> None:
    """Tests (face_mirror.reset)."""
    _state.update(on=False, why=None, at=None, hold_until=None, level=DEFAULT_LEVEL)
    _pages.clear()
