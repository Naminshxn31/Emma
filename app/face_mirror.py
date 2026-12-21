"""The robot face, copied to a big screen in the room (owner 28 Oct: "ให้จอ
ห้องนั้นโชว์ตัวหน้าเหมือนในจอหุ่นเลย" -- and the listener only to watch:
"หุ่นเปิดช่องดูอย่างเดียว").

The robot's call already sends its page everything the face draws: her
voice, her words, her state, the stories. This module keeps a copy of that
stream for the screens that ask (app/mirror_server.py, /ws/mirror) and
nothing more:

  * Only what the face DRAWS goes out, by type, rebuilt field by field --
    never the guest's words (`user_transcript`; a tool's raw `result` can
    carry `heard` too, tools/computer.py), never a command id the page would
    answer (plans, body and walk commands), never the quick-ask buttons.
    The face itself never shows the guest's words; a screen across the room
    must not be the first to.
  * A screen cannot slow the robot: every screen has its own queue, a full
    queue drops her voice (counted, logged once) -- never a message: one
    makes room by taking out voice not yet sent, and a queue of nothing but
    messages closes that screen so it reconnects from a fresh snapshot --
    and publishing is a put_nowait on the robot's own loop -- no await on
    the reply path.
  * Nothing comes back: the socket's incoming frames are read and dropped.

The call socket (/ws) is never opened by a mirror: the newest connection
there takes the robot over (session.handle_connection).
"""
from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import re
import time

from app import hall_clips, hall_music
from app.config import settings

logger = logging.getLogger("condo_voice.mirror")

#: Frames queued per screen before it is dropping. Her voice is ~10 chunks a
#: second; a LAN screen that is 40 s behind is not watching this call.
QUEUE_MAX = 400
#: State changes the face shows, forwarded as their bare type.
_STATES = frozenset({"speech_started", "interrupted", "turn_complete", "heard_end"})

#: An answer picture's address as the session sends it (tools/slides._public:
#: "/slides/<file>"): one file name of the deck's own images, nothing else.
_SLIDE_URL = re.compile(r"^/slides/[A-Za-z0-9_.-]+\.(?:jpe?g|png|webp|gif|avif)$", re.I)

#: A recorded line's voice goes to the screens WHOLE, the moment the robot starts saying it (the hall's
#: sound over a bad Wi-Fi, 23-24 Nov 2026: the lobby notebook plays her voice aloud for the hall). The
#: robot's own push runs only RECORDED_LEAD_S = 2 s ahead of her voice (providers/gemini.py), so on the
#: room screen's Wi-Fi a radio gap longer than that was a gap in her voice in the hall -- measured with a
#: proxy that stalls the link 1-3 s (docs/emma-ceremony.md, "เสียงในห้องโถงเมื่อ Wi-Fi ไม่ดี"). The line is
#: a pinned recording, known whole at its first word: the screens get all of it then, in pieces this long,
#: and play it on their own clock from where it lands -- nothing is heard sooner than before, the rest is
#: simply already there when the radio stops. The robot's own chunks of it are not sent again; a cut
#: (`interrupted`, the red stop) drops what a page holds, as it always did.
AHEAD_PIECE_S = 0.5
#: A line registered (`ahead`) whose voice has not started within this long is not coming.
AHEAD_PENDING_S = 30.0
#: A cut marks the lines still sounding as cut when the SCREEN may still be playing them: the screen plays
#: behind the server's clock (that lag is the point of sending a line whole), so "the robot finished it" is
#: not "the hall finished it". A line this long (seconds) past its end is certainly over on the screen.
AHEAD_LAG_S = 30.0
#: A screen's `have` (bytes of a line it already holds) beyond any clip of the ceremony is not believed.
AHEAD_MAX_BYTES = 24000 * 2 * 600

_clients: set[asyncio.Queue] = set()
#: One number per registered play of a line (`ahead`): a line played twice has the same id, and a screen's
#: `have` counts the bytes of ONE play (review 24 Nov). Never reset: a token is not reused.
_ahead_seq = itertools.count(1)


class _VoiceText(str):
    """A `mirror_voice` header -- marked so a cut can take the unsent ones out of a screen's queue."""


class _VoiceBytes(bytes):
    """A piece of a recorded line's voice (not the robot's own chunk) -- same reason."""

_state: dict = {"in_call": False, "rate": None, "profile": None, "story": None,
                "clips": None, "clip": None, "subtitle": None, "subtitle_voice_at": None, "motion": None,
                # when the last hall screen's socket closed (monotonic): `hall_seen`
                "hall_left_at": None,
                # the recorded line being said (`ahead`) and the one before it, for a screen back from a blink
                "ahead": None, "ahead_prev": None,
                # the walk's music (`catwalk`): {"track", "duck"} while a loop should be playing in the hall
                "catwalk": None,
                # the globe's sound (`globe_sound`, owner 26 Nov): its start (monotonic) while it should be playing
                "globe": None,
                # the cards page's "ขึ้นโลโก้" (`logo`, owner 26 Nov): the show at rest until a line, a slide or the debut
                "logo": False}
_dropped = {"count": 0, "logged": False}
#: Who wants to know the screens were told to stop (app/ceremony_reveal: the debut's walk must not go out
#: on a hit the room never saw): called with "red_stop", "call_ended", "left_show_mode" or "slide" --
#: exactly what the page takes the debut down on (voice-preview.html mirrorRevealStop's callers).
_stop_hooks: list = []
#: What each screen said it is when it connected (/ws/mirror?sound=1&w=..&h=..&coarse=0): {"sound", "w",
#: "h" (device pixels), "coarse" (touch-first)}. A queue without one (a page from before 23 Nov, a test)
#: is a screen of unknown kind. Only ever warned on, never refused (app/ceremony_reveal).
_kinds: dict = {}
#: The queues of the robot's own chest-screen frame (app/face_film.py, CEREMONY_FACE_FILM): they get everything
#: a screen gets, and are not a screen of the hall -- `screens()` / `screen_kinds()` (the debut's "who is
#: watching", app/ceremony_reveal.py) leave them out.
_film: set = set()
#: Screens whose queue was full of messages alone when another had to go in (`_put`): closed by `serve` at its next frame.
_lagging: set = set()


#: The calls whose voice is on the robot's own speaker only, with CEREMONY_VOICE_ON_ROBOT: the ceremony's (24 Nov) and
#: the Event app's (owner 29 Nov, the Event app up and the big screen open: "ทำไมเสียง emma ออกลำโพงจอใหญ่ได้ ให้เสียง
#: ออกจากตัวหุ่น"). The sales app's call is not one: its hall voice is as it was.
VOICE_ON_ROBOT_PROFILES = ("ceremony", "event")


#: The staff page's switch (owner 30 Nov ~15:40, after the first show: "เพิ่มปุ๋มสำหรับให้เสียงออกจอใหญ่ได้ไหม เพราะรอบแรกที่โชว์ไป
#: เสียงหุ่นเบา"): None = as CEREMONY_VOICE_ON_ROBOT says; True = her voice aloud on the hall's screen, and since ~16:05 the
#: robot's own speaker silent while that screen plays (`robot_voice_muted`: "ให้เสียงหุ่นปิดไปด้วย"); False = the robot's speaker
#: only. In memory: a server restart is the setting again.
_hall_voice: dict = {"on": None}


def hall_voice() -> bool:
    """Her voice aloud on the hall's screen in the ceremony's / the Event app's call: the staff switch, else the opposite
    of CEREMONY_VOICE_ON_ROBOT."""
    on = _hall_voice["on"]
    return (not bool(settings.ceremony_voice_on_robot)) if on is None else bool(on)


def set_hall_voice(on: bool) -> bool:
    """The staff switch (POST /event/hall-voice). A call up: every screen is told at once (`mirror_hall_voice`, its
    `silent` = the robot only for this call's profile -- the page's mirrorHerVoice, the gain its `ready` sets); no call:
    the next `ready` carries it. The robot face's own speaker follows (`robot_voice_muted`). Returns hall_voice()."""
    _hall_voice["on"] = bool(on)
    if _state["in_call"]:
        _put(json.dumps({"type": "mirror_hall_voice", "silent": _voice_on_robot_for(_state["profile"])}))
    logger.info("mirror: her voice on the hall's screen %s (staff)", "ON" if on else "off")
    _robot_voice_check("switch")
    return hall_voice()


#: The robot face's own speaker with the switch ON (owner 30 Nov ~16:05, after the button: "ให้เสียงหุ่นปิดไปด้วยได้ไหม
#: เพราะตอนนี้จะกดมือเอา"): her voice is the hall's alone. The robot face page plays at -80 dB (never 0: its clock --
#: the mouth, pictures and words -- runs on that stream) on {type: robot_voice, muted}. `send`: the call's own
#: `_send_json` (session, at its `ready`); `muted`: what that page was last told (its call starts loud = False);
#: `watch`: the task that re-asks while it is (to be) silent (a screen gone quiet closes nothing -- below); `until`: the
#: call's clock of when her voice ends.
_robot_voice: dict = {"send": None, "muted": None, "watch": None, "until": None}
#: A hall screen is ALIVE only while its page says so: {"type": "alive", "audio": <its AudioContext state>} every
#: 1 s on /ws/mirror (voice-preview.html startMirror). Review 30 Nov: a laptop that loses its Wi-Fi, sleeps or loses
#: power closes no socket -- `serve` ends only when uvicorn's keepalive gives up (20 s + 20 s), and the robot sat
#: silent with the hall playing nothing for that long. queue -> (monotonic time, its audio can sound).
_alive: dict = {}
ALIVE_S = 3.0          # (aa: a hall dropping every 10-20 s, 16:27-16:32 -- each silent drop costs up to this + WATCH_S)


def _aloud_hall(now: float | None = None) -> bool:
    """A hall screen that plays sound (its /ws/mirror said sound=1) is connected, said it is alive within ALIVE_S and
    its audio is RUNNING (one still waiting for a tap, closed, or not made yet -- 'none', a page that has had no call
    -- sounds nothing: the robot keeps speaking until the hall proves it plays). A page from before the heartbeat never
    says so: the robot speaks, as it did."""
    now = time.monotonic() if now is None else now
    for q in list(_clients):
        kind, seen = _kinds.get(q), _alive.get(q)
        if (q not in _film and isinstance(kind, dict) and kind.get("sound") and seen is not None
                and now - seen[0] <= ALIVE_S and seen[1]):
            return True
    return False


def note_alive(queue, raw: object) -> None:
    """A frame a hall page sent on its /ws/mirror (`serve`'s reader): only {"type": "alive", "audio": str} means
    anything; every other frame is dropped as it always was."""
    if not isinstance(raw, str) or len(raw) > 200:
        return
    try:
        said = json.loads(raw)
    except ValueError:
        return
    if not isinstance(said, dict) or said.get("type") != "alive":
        return
    audio = said.get("audio")
    _alive[queue] = (time.monotonic(), audio == "running")
    hall_music.page_said(queue, said)          # (what the music under the logo does there: the cards page shows it)
    _robot_voice_check("hall_alive")


def robot_voice_muted() -> bool:
    """The robot's own speaker silent: the staff switch PRESSED on (not CEREMONY_VOICE_ON_ROBOT=false by itself -- review:
    that once meant "both play"), in the ceremony's / the Event app's call, while a hall screen that plays sound aloud
    is alive (`_aloud_hall`). None (its Wi-Fi blinked, the page was closed, only a silent one is up) = the robot speaks
    again -- her voice is never silent everywhere for longer than ALIVE_S. The sales app's call: never."""
    return (bool(_state["in_call"]) and _state["profile"] in VOICE_ON_ROBOT_PROFILES and _hall_voice["on"] is True
            and _aloud_hall())


def robot_voice_to(send, until=None) -> None:
    """The robot face's call that just sent its `ready` (session._send_json): told at the `ready`'s own
    `publish_json`, after the profile is known. A call starts loud on the page's side (startCall), so loud is what it
    was told: a call that is never silenced -- the sales app's, a switch left off -- gets no message at all.
    `until`: the call's clock of when her voice ends (session._play_until, monotonic) -- the switch-over waits for it."""
    _robot_voice.update(send=send, muted=False, until=until)


def robot_voice_release(send) -> None:
    """A call's end (session, synchronously, before any await): forgets the sink only if it is THAT call's -- a late
    end of the previous call must not take a new call's (review 30 Nov: `call_ended` runs after awaits)."""
    if _robot_voice["send"] is not None and _robot_voice["send"] == send:
        _robot_voice.update(send=None, muted=None, until=None)


def robot_silent() -> bool:
    """The robot face was told to be silent and is (the staff page's lamp) -- not merely that it should be."""
    return _robot_voice["muted"] is True


def _robot_speaking() -> bool:
    """Her voice still sounds on the robot by its call's clock (`until`). Unknown = not speaking."""
    until = _robot_voice.get("until")
    try:
        return until is not None and float(until() or 0.0) > time.monotonic()
    except Exception:                          # noqa: BLE001 -- a clock that cannot be read is no reason to wait
        return False


#: How often the watcher asks again: the switch-over after her pause, a hall whose heartbeat stopped.
WATCH_S = 0.5


def _robot_voice_check(why: str) -> None:
    """Tell the robot face page when `robot_voice_muted()` changes -- and every hall page in the same breath, so that
    exactly ONE speaker is loud (review 30 Nov, round 2: a hall that came back mid-answer played the part sent after
    it joined while the robot still played the part it held -- two sentences at once). Silencing the robot waits for
    her pause (`_robot_speaking`): until then the robot speaks and the hall stays silent; giving it back is at once.
    Never raises, never awaits (tasks on the loop)."""
    send = _robot_voice["send"]
    if send is None:
        return
    muted = robot_voice_muted()
    if muted == _robot_voice["muted"]:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return                                 # no loop (a sync test): nothing could be sent, nothing recorded as told
    if muted and _robot_speaking():
        _robot_voice_watch_on(loop)            # her pause: the watcher asks again
        return
    _robot_voice["muted"] = muted
    loop.create_task(send({"type": "robot_voice", "muted": muted}))
    if _state["in_call"] and _clients:
        _put(json.dumps({"type": "mirror_hall_voice", "silent": _voice_on_robot_for(_state["profile"])}))
    if muted:
        _robot_voice_watch_on(loop)
    logger.info("mirror: the robot's own speaker %s (%s)", "SILENT -- the hall plays her" if muted else "on", why)
    from app import turnlog

    turnlog.record("robot_voice", muted=muted, why=why)


def _robot_voice_watch_on(loop) -> None:
    watch = _robot_voice.get("watch")
    if watch is None or watch.done():
        _robot_voice["watch"] = loop.create_task(_robot_voice_watch())


async def _robot_voice_watch() -> None:
    """While the robot is silent, or should be after her pause: a hall whose heartbeat stopped (`_alive`) frees it
    within ALIVE_S + WATCH_S -- nothing else would ask, a dead socket closing ~40 s later -- and the switch-over
    happens in her pause."""
    while _robot_voice["send"] is not None and (_robot_voice["muted"] is True or robot_voice_muted()):
        await asyncio.sleep(WATCH_S)
        _robot_voice_check("watch")


def _voice_on_robot_for(profile: object) -> bool:
    """The hall plays her silent. With the switch PRESSED on and a robot face that can be silenced (its call's sink):
    exactly while the robot is NOT silent -- one loud speaker. Otherwise as before: robot only = not hall_voice()."""
    if profile not in VOICE_ON_ROBOT_PROFILES:
        return False
    if _hall_voice["on"] is True and _robot_voice["send"] is not None:
        return _robot_voice["muted"] is not True
    return not hall_voice()


def voice_on_robot() -> bool:
    """Her voice is on the robot's own speaker only: CEREMONY_VOICE_ON_ROBOT, in the ceremony's or the Event app's
    call. The room screen then plays it at its silent gain (voice-preview.html mirrorHerVoice) and nothing of it is
    replayed late in the hall (room_screens.echo_tail_s)."""
    return _state["in_call"] and _voice_on_robot_for(_state["profile"])


def watching() -> bool:
    """Any screen connected -- the session's hook costs nothing without one."""
    return bool(_clients)


def hall_up() -> bool:
    """A screen OF THE HALL is connected -- not the robot's own chest frame (app/face_film.py), which gets the stream
    but is no hall page (review 27 Nov evening: a film pressed with only the chest frame up was "playing" to nobody)."""
    return screens() > 0


def hall_seen(within_s: float) -> bool:
    """A hall screen is connected, or one left no longer than `within_s` ago -- a page reloading or back from a Wi-Fi
    blink is gone for the seconds of its own retry (app/event_clips.py HALL_BACK_S)."""
    if hall_up():
        return True
    left = _state.get("hall_left_at")
    return left is not None and time.monotonic() - left <= within_s


def _pace_of(value: object) -> float | None:
    """`ready`'s voice_pace (app/voice_pace.py) as the room screens may see it: a finite number in its range, or
    None -- nothing else of a field rides through."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    from app import voice_pace

    v = float(value)
    return v if voice_pace.PACE_MIN <= v <= voice_pace.PACE_MAX and v != 1.0 else None


def view(payload: object) -> dict | None:
    """The face's own message as a mirror may see it, or None (dropped)."""
    if not isinstance(payload, dict):
        return None
    kind = payload.get("type")
    if kind in _STATES:
        return {"type": kind}
    if kind == "assistant_transcript":
        text = payload.get("text")
        return {"type": kind, "text": text if isinstance(text, str) else ""}
    if kind == "ready":
        out = {"type": "ready"}
        if isinstance(payload.get("output_rate"), int):
            out["output_rate"] = payload["output_rate"]
        if isinstance(payload.get("profile"), str):
            out["profile"] = payload["profile"]
        if _voice_on_robot_for(out.get("profile")):
            out["voice_on_robot"] = True           # (the hall's page plays her silent: the robot speaks)
        pace = _pace_of(payload.get("voice_pace"))
        if pace is not None:
            out["voice_pace"] = pace               # (VOICE_PACE: a number only -- the TV's story engine scales its rates)
        return out
    if kind == "tool_result":
        result = payload.get("result")
        if not isinstance(result, dict):
            return None
        screen = result.get("screen")
        if screen == "story" and isinstance(result.get("story"), dict):
            if _story_is_the_scripts(result.get("topic")):
                return None                        # live first: the script's own cue slide is the hall's answer
            # stories.page_payload: pinned /story-asset/<sha> pictures, the
            # catalog's lines and labels -- "no sources, notes or guest
            # questions" (stories.py); `say`/`instruction`/`details` stay home
            return {"type": "tool_result", "result": {
                "ok": True, "screen": "story", "topic": result.get("topic"), "story": result["story"]}}
        if screen == "clear":
            return {"type": "tool_result", "result": {"screen": "clear"}}
        # The answer picture (ANSWER_IMAGES: search_condo_info put the slide
        # that matches her answer on the robot's screen -- session.py adds it
        # as `slide`). Robot log 28 Oct, staff on the media-room TV: the robot
        # showed it and the room screen did not ("บางคำถามมีรูป แต่ทำไมอยู่ๆก็
        # ไม่มี"), because only stories passed here. Rebuilt from the address
        # and the titles; the slide's summaries and policy traces stay home.
        picture = _slide_view(payload.get("slide"))
        if picture is not None:
            return {"type": "tool_result", "result": {"screen": "slide"}, "slide": picture}
    return None


def _story_is_the_scripts(topic: object) -> bool:
    """CEREMONY_FOLLOW_CUES off, follow running (owner 24 Nov: "ไม่ต้องโชว์ ... จะได้ไม่ต้องชนกัน"): a story whose topic
    is a cue's `show` in the order is not a second motion on the hall screen. Off-script stories pass as before."""
    if not (settings.ceremony_follow_host and not settings.ceremony_follow_cues and _state["profile"] == "ceremony"):
        return False
    try:
        from app import ceremony_follow

        if settings.ceremony_free_talk and ceremony_follow.free_talk():
            return not ceremony_follow.story_wanted(topic)   # free talk (24 Nov ~12:40): her story shows unless a cue slide holds the exchange

        return ceremony_follow.hall_story_covered(topic)
    except Exception:                              # noqa: BLE001 -- the story goes out
        return False


def _slide_view(slide: object) -> dict | None:
    if not isinstance(slide, dict):
        return None
    url = slide.get("url")
    if not isinstance(url, str) or not _SLIDE_URL.match(url):
        return None
    out = {"url": url}
    for key in ("title_th", "title_en"):
        if isinstance(slide.get(key), str):
            out[key] = slide[key][:200]
    return out


def _put(item) -> None:
    for queue in list(_clients):
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            # Her voice may be dropped on a screen that is behind; the server's own words may not (review 27 Nov: a full
            # queue dropped the film's stop, its cue, a subtitle's end, the walk's music off). A message makes room by
            # taking out voice that screen has not been sent yet. (A recorded line's header is its voice: it goes with it.)
            said = not isinstance(item, (bytes, _VoiceText))
            if said and _make_room(queue):
                queue.put_nowait(item)
                continue
            _dropped["count"] += 1
            if not _dropped["logged"]:
                _dropped["logged"] = True
                logger.warning("mirror: a room screen is not keeping up -- frames dropped (logged once)")
            if said:
                # nothing but messages queued and still full: that screen is gone in all but name -- its socket is
                # closed (`serve`), and the page's own reconnect starts it again from a fresh snapshot
                _lagging.add(queue)


def _make_room(queue: asyncio.Queue) -> bool:
    """One place in a full screen's queue: its oldest chunk of her live voice out -- else a recorded line's voice, all of
    what is queued of it (half a line would be counted as the line's by the page: the cut's own road, `_purge_voice`)."""
    q = getattr(queue, "_queue", None)
    if q is None:
        return False
    for i, x in enumerate(q):
        if isinstance(x, bytes) and not isinstance(x, _VoiceBytes):
            del q[i]
            return True
    keep = [x for x in q if not isinstance(x, (_VoiceText, _VoiceBytes))]
    if len(keep) == len(q):
        return False
    q.clear()
    q.extend(keep)
    return True


def _purge_voice() -> None:
    """A cut: what of a recorded line's voice has not gone out yet is not sent. Review 24 Nov: a stop
    queued behind the whole line (1.4 MB for 30 s) reached a screen on a weak Wi-Fi seconds late. Only the
    line's own header and pieces go; every other queued message keeps its place."""
    for queue in list(_clients):
        q = getattr(queue, "_queue", None)
        if q is None:
            continue
        keep = [x for x in q if not isinstance(x, (_VoiceText, _VoiceBytes))]
        if len(keep) != len(q):
            q.clear()
            q.extend(keep)


def publish_json(payload: object) -> None:
    """A message the robot face's call just sent its page."""
    out = view(payload)
    if out is None:
        return
    if out["type"] in ("interrupted", "speech_started"):
        _ahead_cut()                           # her line cut short: what follows of it goes as it comes
    if out["type"] == "ready":
        _state["rate"] = out.get("output_rate") or _state["rate"]
        _state["profile"] = out.get("profile") or _state["profile"]
        _state["pace"] = out.get("voice_pace")   # (VOICE_PACE: a screen that joins later gets it too; none = 1.0)
        if out.get("profile") and out["profile"] != "ceremony":
            _stopped("left_show_mode")         # (the page leaves show mode on it: the debut goes with it)
    elif out["type"] == "speech_started":
        _state["story"] = None                 # a new question owns the screen
    elif out["type"] == "tool_result":
        # what is on the robot's screen now: a story or an answer picture
        _state["story"] = out if out["result"].get("screen") in ("story", "slide") else None
    if _clients:
        _put(json.dumps(out, ensure_ascii=False))
    if out["type"] == "ready":
        # (the profile is known now: robot_voice_to set the sink. After the ready went out -- its voice_on_robot is the
        # state before this check, and the screens' mirror_hall_voice must come behind it)
        _robot_voice_check("ready")


def publish_audio(chunk: bytes) -> None:
    """Her voice, as the face receives it (PCM16 mono at the ready's rate):
    the mirror plays it muted, so its captions and stories keep her time."""
    if chunk:
        hall_music.off("voice")                # (the music under the logo stops the moment Emma starts -- owner 30 Nov)
    if chunk and _state["subtitle"] is not None and _state["subtitle_voice_at"] is None:
        _state["subtitle_voice_at"] = time.monotonic()        # her voice of this line began
    if chunk and _ahead_took(bytes(chunk)):
        return                                 # a recorded line's: the screens have it whole already
    if _clients and chunk:
        _put(bytes(chunk))


# ---- a recorded line's voice, whole (see AHEAD_PIECE_S) -------------------------------------
# Server-built like the subtitle: the pinned recording event_cues is about to play, never anything of
# the face's stream but the bytes the robot itself pushes -- matched byte for byte, so the screens hear
# exactly what the robot says and nothing it does not (a line refused before its first word never goes).

def _rate() -> int:
    return int(_state["rate"] or 24000)


def ahead(line_id: str, pcm: bytes) -> None:
    """The recorded line the robot is about to say (app/event_cues.py, right before the provider's push):
    its voice goes to the screens whole at its first word. Replaces any line registered before."""
    old = _state["ahead"]
    if old is not None and old["at"] is not None:
        _state["ahead_prev"] = {k: v for k, v in old.items() if k != "pcm"}
    if not isinstance(pcm, (bytes, bytearray)) or len(pcm) < 2:
        _state["ahead"] = None
        return
    data = bytes(pcm[:len(pcm) // 2 * 2])
    _state["ahead"] = {"id": str(line_id or "")[:64], "pcm": data, "n": len(data), "off": 0, "at": None,
                       "state": "pending", "set": time.monotonic(), "tok": next(_ahead_seq)}


def ahead_gone(line_id: str) -> None:
    """The line registered did not play out on the robot. Not started (refused, stopped before its first
    word): nothing of it goes. Started and still being pushed when it ended (the robot's page stopped
    taking it, the call closing -- no `interrupted` came through the call): the screens hold the rest of
    it, so they are told to stop it -- the road every cut takes. A cut already seen does nothing more."""
    a = _state["ahead"]
    if a is None or a["id"] != str(line_id or "")[:64]:
        return
    if a["at"] is None:
        _state["ahead"] = None
    elif a["state"] == "live":
        a["state"] = "cut"
        _purge_voice()
        if _clients:
            _put(json.dumps({"type": "interrupted"}))


def _drop_live_voice() -> None:
    """A new call (or none): a recorded line of the old one still sounding on the screens stops there --
    they hold all of it, where they used to hold its last 2 s."""
    a = _state["ahead"]
    state = _voice_state(a)
    if state is not None and state["state"] == "live" and _clients:
        _purge_voice()
        _put(json.dumps({"type": "interrupted"}))


def _ahead_took(chunk: bytes) -> bool:
    """The robot's own chunk of the registered line: True = the screens have it already (sent whole at
    the line's first chunk). Anything else is not the line's and goes as it always did."""
    a = _state["ahead"]
    if a is None or a["state"] not in ("pending", "live"):
        return False
    now = time.monotonic()
    if a["state"] == "pending" and now - a["set"] > AHEAD_PENDING_S:
        _state["ahead"] = None
        return False
    off = a["off"]
    if a["pcm"][off:off + len(chunk)] != chunk:
        if a["state"] == "live":
            # (never seen: the robot's voice left the line without a cut) -- the rest goes as it comes
            a["state"] = "cut"
            logger.warning("mirror: the robot's voice left recorded line %s mid-way", a["id"])
        return False
    if a["state"] == "pending":
        a.update(state="live", at=now)
        if _clients:
            for item in _voice_items(a, 0):
                _put(item)
    a["off"] = off + len(chunk)
    if a["off"] >= a["n"]:
        a["state"] = "said"                    # all of it pushed: her voice of it plays on its own clock
    return True


def _ahead_cut() -> None:
    """Her voice of the line was cut short (`interrupted`, a barge-in, the red stop): the page drops what it
    holds of it, and any later chunk of the robot's goes as it comes."""
    # (the line before too: a press over its tail sends its `interrupted` after the new line is registered)
    # Not only a line the server clock still calls live: the screen plays BEHIND that clock, so a line the
    # robot finished may still be sounding there (blink + red stop: it must not be resumed and played out).
    now = time.monotonic()
    for a in (_state["ahead"], _state["ahead_prev"]):
        if a is not None and a.get("at") is not None and a["state"] in ("live", "said") \
                and now < a["at"] + a["n"] / 2 / _rate() + AHEAD_LAG_S:
            a["state"] = "cut"
    _purge_voice()                             # what is not sent yet is not sent: the cut goes first


def _voice_state(a: dict | None, now: float | None = None) -> dict | None:
    """{"id", "state"} of a line whose voice started: "live" (the robot is still saying it), "over"
    (said to its end), "cut". For the hello: a screen back from a blink decides what it plays on."""
    if a is None or a.get("at") is None:
        return None
    now = time.monotonic() if now is None else now
    if a["state"] == "cut":
        state = "cut"
    else:
        state = "live" if now < a["at"] + a["n"] / 2 / _rate() + 0.5 else "over"
    return {"id": a["id"], "tok": a.get("tok"), "state": state}


def _voice_items(a: dict, start: int) -> list:
    """`mirror_voice` (which line, from which byte of it, how many bytes follow) and then that voice in
    pieces -- the page counts the bytes after it as this line's."""
    pcm = a.get("pcm")
    if not pcm:
        return []
    start = max(0, min(len(pcm), int(start)))
    start -= start % 2
    if start >= len(pcm):
        return []
    size = max(2, int(_rate() * AHEAD_PIECE_S) * 2)
    now = time.monotonic()
    # `mono_ms` (this server's monotonic clock as the header is built) and `pos_ms` (how far the robot's own voice of
    # the line is by then): a hall that plays her voice SILENT (CEREMONY_VOICE_ON_ROBOT) keeps the robot's time with
    # them instead of its own -- the owner 29 Nov ~00:45: "บางที่เหมือนเสียงกับโมชั่นไม่ตรงกัน บทพูดไปแล้วแต่โมชั่นยังไม่มาเลย"
    # (voice-preview.html mirrorVoiceAt). Monotonic, not the wall clock: the robot's clock and the laptop's are
    # never compared, only how much later than its quickest this header reached the screen.
    items: list = [_VoiceText(json.dumps({"type": "mirror_voice", "id": a["id"], "tok": a.get("tok"),
                                          "from": start, "bytes": len(pcm) - start,
                                          "mono_ms": int(now * 1000),
                                          "pos_ms": int(max(0.0, now - a["at"]) * 1000) if a.get("at") is not None else 0}))]
    items.extend(_VoiceBytes(pcm[i:i + size]) for i in range(start, len(pcm), size))
    return items


#: voice_lag's numbers are believed up to this (ms): a screen a minute behind is not watching this line.
VOICE_LAG_MAX_MS = 60000


def voice_lag(doc) -> bool:
    """What a hall page says about one recorded line (POST /mirror-voice-lag, voice-preview.html mirrorVoiceAt): how
    much later than its quickest the line's voice reached it (`behind_ms`), how much of the line before was still
    queued there (`queued_ms`), what it skipped to keep the robot's time (`skip_ms`, a SILENT hall only) and whether
    it plays her voice silent. Numbers and the line's id only -- the turnlog row the owner's "the motion comes late"
    (29 Nov) is measured by. Anything else is dropped."""
    if not isinstance(doc, dict):
        return False
    line = doc.get("id")
    if not isinstance(line, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", line):
        return False
    row: dict = {"line": line}
    for key in ("behind_ms", "queued_ms", "skip_ms"):
        v = doc.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not 0 <= v <= VOICE_LAG_MAX_MS:
            return False
        row[key] = int(v)
    row["silent"] = doc.get("silent") is True
    from app import turnlog

    turnlog.record("hall_voice_lag", **row)
    return True


# ---- a clip on the screen (app/event_clips.py) --------------------------------------
# Not the face's stream: the server's own messages, built here field by field from the
# event file's ids and pinned hashes. Kept for a screen that connects after them -- the
# window takes seconds to open, and a cue sent into that gap would be no clip at all.

#: The hall laptop's own address of a film (app/hall_films.py): its agent, /hall-film/<the film's hash>, nothing else.
_LOCAL_FILM = re.compile(r"https?://[A-Za-z0-9.-]+(?::\d{1,5})?/hall-film/[0-9a-f]{64}")


def clip_prepare(rows: list[dict]) -> None:
    """`local` (owner 27 Nov "เก็บวิดีโอไว้ในโน้ตบุ๊กจอใหญ่"): the hall laptop's own copy of that film, tried first by the
    page -- only that machine is served it, any other page fetches `url` from the robot as before. `hold`: the laptop is
    fetching it -- the page waits for it (its own limit) instead of downloading the same bytes over the Wi-Fi."""
    out = []
    for r in rows:
        one = {"id": str(r["id"]), "url": str(r["url"])}
        local = r.get("local")
        if isinstance(local, str) and _LOCAL_FILM.fullmatch(local):
            one["local"] = local
        elif r.get("hold") is True:
            one["hold"] = True
        out.append(one)
    _state["clips"] = out
    if _clients:
        _put(json.dumps({"type": "mirror_clips", "clips": _state["clips"]}))


def clip_list() -> list[dict] | None:
    """The films' list the screens were last told (None = none yet)."""
    return _state["clips"]


def clip_play(cue: dict) -> None:
    """Replayed to a screen joining only until the next cue or stop: a browser that
    restarted mid-film starts it again, which beats a dark TV with a silent robot."""
    hall_music.off("clip")                     # (the event's film has the hall's speakers)
    _state["clip"] = {"type": "mirror_clip_play", "seq": int(cue["seq"]),
                      "id": str(cue["id"]), "url": str(cue["url"])}
    if _clients:
        _put(json.dumps(_state["clip"]))


def clip_stop() -> None:
    _state["clip"] = None
    if _clients:
        _put(json.dumps({"type": "mirror_clip_stop"}))


def clip_done(seq: int) -> None:
    """The film of cue `seq` played to its end: no longer told to a screen that joins (it would play it all again).
    Nothing is sent -- the screens that played it have let it go themselves. A later cue held is left as it is."""
    held = _state["clip"]
    if held is not None and held.get("seq") == seq:
        _state["clip"] = None


# ---- the ceremony's subtitle (app/event_cues.py) -------------------------------------
# Owner 17 Nov: her voice on stage is English, "ซับไทย ... ด้านล่าง", and the room screen
# shows the pictures and that line with no Emma on it ("เอาหุ่นออกแล้วเอาพวกนี้ไปใส่แทน").
# The server's own message, as a clip's is: the cue's approved Thai line and its scene's
# title, both from the ceremony file -- never the face's stream, never a guest's word.

#: A line longer than this is not a cue of the file (the longest is under 700).
SUBTITLE_MAX = 1200


def subtitle(cue: dict) -> None:
    """The line going out now: {"id", "text", "scene", "seconds"} (`seconds` = how long
    her voice of it is expected to take; the page corrects it from the voice it plays).
    `slide` = the line's motion slide (app/ceremony_slides.py `for_cue`: checked against
    the cue and rebuilt there, from the slides file -- the cue code's own, like the words)."""
    text = cue.get("text")
    if not isinstance(text, str) or not text.strip():
        return
    out = {"type": "mirror_subtitle", "id": str(cue.get("id") or "")[:64], "text": text.strip()[:SUBTITLE_MAX]}
    if isinstance(cue.get("scene"), str) and cue["scene"].strip():
        out["scene"] = cue["scene"].strip()[:120]
    seconds = cue.get("seconds")
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 < seconds < 600:
        out["seconds"] = round(float(seconds), 1)
    if isinstance(cue.get("slide"), dict) and isinstance(cue["slide"].get("template"), str):
        out["slide"] = cue["slide"]
        _stopped("slide")                      # (a slide coming up takes the debut's place on the screen)
    _state["logo"] = False                     # (a line of the script takes the stage back from the staff's logo)
    hall_music.off("line")                     # (and the music under the logo: a line of hers is Emma starting)
    _state["subtitle"] = out
    _state["motion"] = None                    # a line of the script: its own slide (or none) from here
    _state["subtitle_voice_at"] = None
    if _clients:
        _put(json.dumps(out, ensure_ascii=False))


def motion(slide: dict | None, cue: str | None) -> None:
    """"ตอบสด" (app/ceremony_motion.py, owner 23 Nov): the host off-script, a slide of ours on his topic in
    its settled state -- or, `slide` None, the show's own logo loop (any slide down). Server-built like the
    subtitle: a cue id and the slide ceremony_slides.for_cue checked, never the face's stream, never a word
    of anybody's. Kept for a screen that joins until a line's subtitle or the call's end replaces it."""
    out = {"type": "mirror_motion"}
    if isinstance(slide, dict) and isinstance(slide.get("template"), str) and isinstance(cue, str) and cue:
        out.update(id=cue[:64], slide=slide)
        _stopped("slide")                      # (a slide coming up takes the debut's place: as subtitle())
    _state["motion"] = out if "slide" in out else None
    if "slide" in out:
        _state["logo"] = False                 # (a slide takes the stage back from the staff's logo)
    if _clients:
        _put(json.dumps(out, ensure_ascii=False))


def logo() -> None:
    """The cards page's "ขึ้นโลโก้" (owner 26 Nov ~18:45 "เปิดโลโก้", then ~19:30 "พอกดขึ้นโลโก้ไม่มี"): the hall's show AT REST --
    the film's logo held on the opening clip's last frame (voice-preview.html mirrorShowRest) -- over whatever is up. With
    the ceremony's call on, the stage at rest before the debut is the dark opening (reveal.json `dark`), so taking a
    slide down (`motion(None, None)`, the first try) left the LED black. The page keeps it until the call's next line,
    a slide or the debut takes the stage back; a screen that joins meanwhile is told again (`_join`). Server-built,
    no words."""
    _state["motion"] = None
    _state["story"] = None                     # (a story left up hid the logo -- 1 Dec; a screen that joins: not again)
    _state["logo"] = True
    if _clients:
        _put(json.dumps({"type": "mirror_logo"}))


def motion_now() -> dict | None:
    """The topic slide of "ตอบสด" held for a joining screen now (None: none, or a line/the cut replaced it) --
    app/ceremony_motion.py asks after a press whether the pressed line's subtitle took its place."""
    return _state["motion"]


def subtitle_end(cue_id: str | None = None, *, cut: bool = False) -> None:
    """The line is over (`cut`: stopped by staff -- down at once, not after her voice).
    With an id, only that line's: a late end of the line before must not take the next
    one's words down."""
    held = _state["subtitle"]
    if held is None or (cue_id is not None and held.get("id") != str(cue_id)[:64]):
        return
    _state["subtitle"] = None
    if _clients:
        _put(json.dumps({"type": "mirror_subtitle_end", "id": held.get("id"), "cut": bool(cut)}))


def subtitle_cut() -> None:
    """The red stop (event_cues.cut): whatever line or slide is on the screen comes down
    now -- sent with no id and even when no line is held any more. Review 17 Nov: a line
    the model reads is "over" here at its turn_complete with most of its voice still
    queued on the screen, so a stop in that tail found nothing to end and the slide
    jumped to its end state and stayed (a stopped joke showing its punchline). Only in a
    ceremony's call or with a line held: any other call's messages are as they were."""
    _stopped("red_stop")                       # (the debut stops on it too -- the page and the walk)
    try:
        from app import live_subtitle

        live_subtitle.cut()                    # (her live answer's Thai line, if one is on: CEREMONY_LIVE_SUBTITLE_TH)
    except Exception:                          # noqa: BLE001 -- the stop goes out
        logger.exception("mirror: live subtitle cut")
    _state["motion"] = None                    # (the page takes a ตอบสด slide down on this cut too)
    _ahead_cut()                               # (a screen back from a blink must not play the rest of it on)
    if _state["subtitle"] is None and _state["profile"] != "ceremony":
        return
    _state["subtitle"] = None
    if _clients:
        _put(json.dumps({"type": "mirror_subtitle_end", "cut": True}))


# ---- her LIVE answer's Thai subtitle (app/live_subtitle.py, owner 24 Nov) ------------------------------
# Server-built like a cue's: the id of her turn, an index, the Thai the server translated -- never the face's
# stream, never a word of the host's. Not kept for a joining screen (a live sentence is gone with its voice).


def live_subtitle_ok() -> bool:
    """A hall screen is connected in the ceremony's call and no cue's line is up (a line of the script has
    its own subtitle): the only time her live words are translated at all. (The robot's own chest frame is no hall
    screen: `hall_up`.)"""
    return hall_up() and _state["in_call"] and _state["profile"] == "ceremony" and _state["subtitle"] is None


def _live_id(turn) -> str:
    return "live-" + str(int(turn))[:12]


def live_mark(turn: int, n: int) -> None:
    """Sentence `n` of her turn begins about here in her voice: sent in step with her audio frames, the page
    keeps where its own audio clock is when it arrives (voice-preview.html mirrorLiveMark)."""
    if _clients:
        _put(json.dumps({"type": "mirror_live_mark", "id": _live_id(turn), "n": int(n)}))


def live_subtitle(turn: int, n: int, text: str, seconds: float) -> None:
    if not isinstance(text, str) or not text.strip() or not _clients:
        return
    out = {"type": "mirror_subtitle", "live": True, "id": _live_id(turn), "n": int(n), "text": text.strip()[:SUBTITLE_MAX]}
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 < seconds < 600:
        out["seconds"] = round(float(seconds), 1)
    _put(json.dumps(out, ensure_ascii=False))


def live_subtitle_end(turn: int, *, cut: bool = False) -> None:
    """Her answer is over (`cut`: interrupted or stopped -- down at once). Carries the turn's id: a late end of
    the answer before cannot take the next answer's words down."""
    if _clients:
        _put(json.dumps({"type": "mirror_subtitle_end", "id": _live_id(turn), "cut": bool(cut)}))


# ---- the debut (app/ceremony_reveal.py) ----------------------------------------------------------
# The server's own message, like a clip's: built here field by field -- the numbers and the times, the
# pinned sound's and video's addresses, nothing else. Never replayed to a screen that joins later: a
# countdown that started without it is over.

_ASSET = re.compile(r"/ceremony-asset/[0-9a-f]{64}")


def on_stop(fn) -> None:
    if fn not in _stop_hooks:
        _stop_hooks.append(fn)


def _stopped(why: str) -> None:
    _state["reveal_until"] = None
    if why in ("red_stop", "slide"):
        hall_music.off(why)                    # (the music under the logo -- app/hall_music.py)
    if why in _CATWALK_STOPS:
        _state["catwalk_hit_at"] = None               # (a stop: no pictures lingering for a screen that comes back)
    if why in _CATWALK_STOPS and _state["catwalk"] is not None:
        _state["catwalk"] = None
        _put(json.dumps(_keep_globe({"type": "catwalk", "op": "off"}) if why != "red_stop" else {"type": "catwalk", "op": "off"}))
    # the globe's sound: the red stop only (owner 28 Nov: card 4 plays it from Emma Event too -- a call over or a call of
    # another app took it mid-clip, the clip playing on); the hall page holds the same rule (catwalk-music.js stop(.., globeToo))
    if why == "red_stop" and _state.get("globe") is not None:
        _state["globe"] = None
        _put(json.dumps({"type": "catwalk", "op": "globe_off"}))
    for fn in list(_stop_hooks):
        try:
            fn(why)
        except Exception:
            logger.exception("mirror: a stop hook failed")


def screens() -> int:
    return len([q for q in _clients if q not in _film])


def screen_kinds() -> list:
    """What each connected screen said it is ({"sound", "w", "h"}), None for one that did not say."""
    return [_kinds.get(q) for q in list(_clients) if q not in _film]


def kind_from_query(params) -> dict | None:
    """/ws/mirror's query as a screen's kind -- None when the page did not say (no `sound`)."""
    if params.get("sound") not in ("0", "1"):
        return None

    def size(key: str) -> int:
        try:
            return max(0, min(20000, int(params.get(key) or 0)))
        except ValueError:
            return 0
    return {"sound": params.get("sound") == "1", "w": size("w"), "h": size("h"), "coarse": params.get("coarse") == "1"}


def show_mode() -> bool:
    """The screens are in the ceremony's show mode: a call is up and it is the ceremony app's
    (the page turns show mode on from that call's `ready`)."""
    return bool(_state["in_call"]) and _state["profile"] == "ceremony"


def reveal(spec: dict) -> None:
    out: dict = {"type": "ceremony_reveal", "seq": int(spec["seq"]),
                 "numbers": [[int(n), round(float(t), 3)] for n, t in spec["numbers"][:20]],
                 "beats": [round(float(t), 3) for t in (spec.get("beats") or [])[:64]]}
    for key in ("zero_s", "impact_s", "clip_at_s", "settle_s", "length_s"):
        out[key] = round(float(spec[key]), 3)
    if spec.get("dark") in (True, "build"):          # (black, or black until the hit: app/ceremony_reveal.py dark())
        out["dark"] = spec["dark"]
    if isinstance(spec.get("src"), str) and _ASSET.fullmatch(spec["src"]):
        out["src"] = spec["src"]
    # (live until its end: a screen back from a blink in that time plays on, after it is told to stop)
    _state["reveal_until"] = time.monotonic() + float(spec["length_s"]) + 1.0
    # The debut has the stage (review 25 Nov): a walk's music left on (its hit/off never came, or a press within the
    # pictures' linger) is over, and a line or a ตอบสด slide still held is not replayed to a screen that blinks during the
    # build -- it ended the debut on that screen while the robot still walked out on the hit. The tour's own `walk`
    # comes on the hit, after this.
    if _state["catwalk"] is not None:
        _state["catwalk"] = None
        if _clients:
            _put(json.dumps({"type": "catwalk", "op": "off"}))
    # (story: a story left up by an off-script answer hid the debut on the hall -- 1 Dec; the page takes it down on this
    # message, and a screen that joins during or after the debut must not be handed it again)
    _state.update(subtitle=None, motion=None, subtitle_voice_at=None, catwalk_hit_at=None, logo=False, story=None)
    _state["reveal_sent"] = True
    hall_music.off("debut")                    # (the debut has the hall's speakers)
    video = spec.get("video")
    if isinstance(video, dict) and isinstance(video.get("src"), str) and _ASSET.fullmatch(video["src"]):
        out["video"] = {"src": video["src"], "at_s": round(float(video["at_s"]), 3),
                        "length_s": round(float(video["length_s"]), 3)}
    if _clients:
        _put(json.dumps(out))


def reveal_stop() -> None:
    _state["reveal_until"] = None
    if _clients:
        _put(json.dumps({"type": "ceremony_reveal_stop"}))


# ---- the walk's music (card 1; owner 24 Nov, CATWALK_MUSIC) ------------------------------------------
# The page plays it on its own clock (client/assets/catwalk-music.js), aloud only where it plays sound: a
# Wi-Fi blink is not heard, and a slide or a line going up does not end it (her own line ducks it, the
# tour says when). What ends it: `hit`, `off`, the red stop, the call over, the show mode left.

_CATWALK_OPS = ("walk", "duck", "unduck", "hit", "off")
#: the page's own LINGER_MS (client/assets/catwalk-music.js): after a hit the pictures stay this long
CATWALK_LINGER_S = 45.0
_CATWALK_TRACKS = ("walk", "guests")
_CATWALK_STOPS = ("red_stop", "call_ended", "left_show_mode")


def catwalk(op: str, track: str = "walk") -> bool:
    """Said by the tour (app/event_tour.py). False = nothing was sent: the switch is off, no such word, or a
    `walk` outside the ceremony's show mode (the page would not play it)."""
    if not settings.catwalk_music or op not in _CATWALK_OPS:
        return False
    now = _state["catwalk"]
    if op == "walk":
        if not show_mode():
            return False
        now = _state["catwalk"] = {"track": track if track in _CATWALK_TRACKS else "walk", "duck": False}
        hall_music.off("walk")                       # (the hall's speakers are the walk's)
        out = {"type": "catwalk", "op": "walk", **now}
    else:
        if op in ("duck", "unduck"):
            # (no walk on, e.g. right after a handshake's `hit`: still said -- the hit's sting rings ~2.6 s and her line
            # comes over it; the page silences what plays. Owner 25 Nov ~03:20: "ตอนหุ่นพูด เพลงไม่ดับ")
            if now is not None:
                now["duck"] = op == "duck"
        else:
            _state["catwalk"] = None
            # (a screen that blinks during the handshake keeps the pictures the hit lets linger -- review 25 Nov)
            _state["catwalk_hit_at"] = time.monotonic() if op == "hit" else None
        out = {"type": "catwalk", "op": op}
        if op == "off":
            _keep_globe(out)                             # (a walk's end after card 4: the walk's music, not the globe's)
    if _clients:
        _put(json.dumps(out))
    return True


#: The globe's sound (owner 26 Nov ~13:20, the end of the ceremony at the LED globe: staff press when Khun Miki's hand is on
#: it; the clip plays on the globe from its own laptop -- app/globe_clip.py -- and has no sound track; the sound is the hall's).
#: Once, never a loop; her voice silences it like the walk's music; `globe_off` and the red stop end it. A screen that joins
#: meanwhile does not start it half way.
#: Owner 28 Nov ("เวลากดการ์ด 4 กับเล่นคลิปลูกโลก อยากให้มีเสียง ... ให้เริ่มตรงนี้เลย", chose the hall's speakers): card 4 plays it
#: from Emma Event too, NOT only in the ceremony's show mode (the rehearsal's press from Emma Event had no sound: sound=false),
#: and the call over / the show mode left no longer end it (the clip on the globe plays on whatever the calls do); `from_s` =
#: where the globe's picture starts (the laptop's agent v9: 0:08), the sound from the same second.
GLOBE_OPS = ("play", "stop")
#: The globe's sound is taken to be on this long after its play (the clip is 84 s): a screen that joins then is not told
#: `off` for it (`_catwalk_join`).
GLOBE_SOUND_S = 90.0


def _keep_globe(off: dict) -> dict:
    """An `off` (the walk's music) said while the globe's sound should be on: marked `keep_globe`, so the hall page ends the
    walk's music only (catwalk-music.js) -- its `off` used to end the globe's too, and since 28 Nov a walk's end, a call over
    or a screen's rejoin can come mid-clip (card 4 from Emma Event)."""
    at = _state.get("globe")
    if at is not None and time.monotonic() - at < GLOBE_SOUND_S:
        off["keep_globe"] = True
    return off


def globe_sound(op: str, from_s: float = 0.0) -> bool:
    """`play` / `stop` the globe's sound on the hall's screen(s), `play` from `from_s` seconds into it. False = nothing was
    sent: the switch (CATWALK_MUSIC) off, no `catwalk_globe` file, or no screen connected. Never raises."""
    try:
        if not settings.catwalk_music or op not in GLOBE_OPS:
            return False
        if op == "play":
            from app import catwalk_music

            if "globe" not in catwalk_music.addresses():
                return False
            _state["globe"] = time.monotonic()
            hall_music.off("globe")                      # (the hall's speakers are the globe's)
            out = {"type": "catwalk", "op": "globe"}
            try:
                at = float(from_s or 0.0)
            except (TypeError, ValueError):
                at = 0.0
            if 0.0 < at <= 60.0:
                out["from_s"] = round(at, 2)
        else:
            _state["globe"] = None
            out = {"type": "catwalk", "op": "globe_off"}
        if not hall_up():                                # (the robot's chest frame alone is no hall to play it in)
            return False
        _put(json.dumps(out))
        return True
    except Exception:                                    # noqa: BLE001 -- the clip plays without its sound
        logger.exception("mirror: the globe's sound")
        return False


def _catwalk_join() -> list[str]:
    """For a screen that joins: the files to have ready, and what should be playing -- `off` too, for a screen
    back from a blink that still plays what was stopped meanwhile."""
    if not settings.catwalk_music:
        return []
    from app import catwalk_music

    files = catwalk_music.addresses()
    if not files:
        return []
    now = _state["catwalk"] if show_mode() else None
    out = {"type": "catwalk", "op": "walk", "back": True, **now} if now else {"type": "catwalk", "op": "off"}
    if not now:
        _keep_globe(out)                                 # (a hall screen back from a blink keeps the globe's sound -- 28 Nov)
    hit_at = _state.get("catwalk_hit_at")
    if not now and show_mode() and hit_at is not None and time.monotonic() - hit_at < CATWALK_LINGER_S:
        out["linger"] = True
    return [json.dumps({"type": "catwalk_files", "files": files, "gallery": catwalk_music.gallery()}), json.dumps(out)]


def call_started() -> None:
    # (no line of the call before: a call replaced mid-reading never says call_ended)
    _drop_live_voice()
    _purge_voice()
    _state.update(in_call=True, story=None, subtitle=None, motion=None, ahead=None, ahead_prev=None, logo=False)
    if _clients:
        _put(json.dumps({"type": "mirror_start"}))


def call_ended() -> None:
    _stopped("call_ended")
    _purge_voice()
    _state.update(in_call=False, story=None, subtitle=None, motion=None, ahead=None, ahead_prev=None)
    # (no call: not silent. The sink is the session's to forget -- robot_voice_release, before any await of its end; a
    # late end of the call before must not take a new call's. Told loud here = a dead socket, or a new call: safe.)
    _robot_voice_check("call_ended")
    if _clients:
        _put(json.dumps({"type": "mirror_end"}))


def snapshot() -> list[str]:
    """What a screen that joins now needs: is there a call, at what rate is
    her voice, and the story on the robot's screen (it lands on its last
    frame: no voice of it will come)."""
    return _join(time.monotonic(), None)[0]


def resume_asked(params) -> tuple[str, int, int] | None:
    """/ws/mirror's `line` + `have`: a screen back from a Wi-Fi blink still playing that recorded line,
    holding its first `have` bytes of the play numbered `tok` (voice-preview.html startMirror). None = an
    ordinary join."""
    try:
        line, have, tok = params.get("line"), int(params.get("have") or -1), int(params.get("tok"))
    except (AttributeError, TypeError, ValueError):
        return None
    if not isinstance(line, str) or not line or len(line) > 64 or not 0 <= have <= AHEAD_MAX_BYTES or tok < 1:
        return None
    return line, have, tok


def _join(now: float, resume: tuple[str, int, int] | None) -> tuple[list[str], list]:
    """`snapshot`'s messages, and her voice of the recorded line being said for the screen to queue right
    behind them: from where the robot is in it (its subtitle's `late`) -- or, for a screen back from a blink
    that still plays it (`resume`), from where its own copy of it ends, its subtitle not sent again."""
    # (`mono_ms`: the first stamp of this socket -- what a later line's `mirror_voice` is compared with, mirrorVoiceAt)
    hello: dict = {"type": "mirror_hello", "in_call": _state["in_call"], "mono_ms": int(time.monotonic() * 1000)}
    if settings.hall_screen_left_pct > 0:
        hello["left"] = round(float(settings.hall_screen_left_pct), 1)   # (HALL_SCREEN_LEFT_PCT: the box in front)
    voice: list = []
    a = _state["ahead"]
    resumed = None
    if _state["in_call"]:
        # what a screen back from a blink needs to decide what it plays on (only in a call, only when known)
        for key, rec in (("voice", a), ("voice_prev", _state["ahead_prev"])):
            state = _voice_state(rec, now)
            if state is not None:
                hello[key] = state
        if _state["subtitle"]:
            hello["line"] = _state["subtitle"].get("id")
        if (resume is not None and a is not None and a["at"] is not None and a["state"] != "cut"
                and resume[0] == a["id"] and resume[2] == a.get("tok")):
            resumed = a["id"]
            voice = _voice_items(a, resume[1])
    out = [json.dumps(hello)]
    if _state["in_call"]:
        ready = {"type": "ready"}
        if _state["rate"]:
            ready["output_rate"] = _state["rate"]
        if _state["profile"]:
            ready["profile"] = _state["profile"]
        if _voice_on_robot_for(_state["profile"]):
            ready["voice_on_robot"] = True
        if _state.get("pace"):
            ready["voice_pace"] = _state["pace"]
        out.append(json.dumps({"type": "mirror_start"}))
        out.append(json.dumps(ready))
        if _state["logo"]:
            out.append(json.dumps({"type": "mirror_logo"}))     # (after `ready`: its show mode ends a rest)
        if _state["story"]:
            out.append(json.dumps(_state["story"], ensure_ascii=False))
        held = _state["subtitle"]
        late = None
        if held and _state["subtitle_voice_at"] is not None:
            late = round(max(0.1, now - _state["subtitle_voice_at"]), 1)
        if held and resumed is not None and held.get("id") == resumed:
            pass                               # still on that screen, its clock running: not again
        elif held:
            if late is not None:
                # a screen joining mid-line: how many seconds of her voice of this line
                # are already gone, so its slide picks the beats up from there -- never
                # from the start (late), never at the end state (review 17 Nov: a joke's
                # punchline or a "done" tick ahead of her words). A line with no slide too
                # (24 Nov): her voice of it now comes from there (`voice` below), and its
                # words must not start over from their first piece under it.
                held = {**held, "late": late}
            out.append(json.dumps(held, ensure_ascii=False))
        elif _state["motion"]:
            out.append(json.dumps(_state["motion"], ensure_ascii=False))     # "ตอบสด"'s topic slide
        live = _voice_state(a, now)
        if resumed is None and live is not None and live["state"] == "live":
            # joining while a recorded line is being said: her voice of it from where the robot is -- the
            # very seconds its subtitle's `late` says are gone (a line without a subtitle: from its start time)
            gone = late if late is not None and held and held.get("id") == a["id"] else now - a["at"]
            voice = _voice_items(a, int(gone * _rate()) * 2)
    if _state["clips"]:
        out.append(json.dumps({"type": "mirror_clips", "clips": _state["clips"]}))
    if _state["clip"]:
        out.append(json.dumps(_state["clip"]))
    # a screen back from a Wi-Fi blink plays its debut on through it (the page does not stop on a closed
    # socket): told to stop when the server's debut is over or was taken down meanwhile
    until = _state.get("reveal_until")
    if until is not None and time.monotonic() >= until:
        _state["reveal_until"] = None
        until = None
    if until is None and _state.get("reveal_sent"):
        out.append(json.dumps({"type": "ceremony_reveal_stop"}))
    out += _catwalk_join()
    out += hall_music.join()
    out += hall_clips.join()                   # (the big screen's clip at rest -- app/hall_clips.py, 1 Dec)
    return out, voice


async def serve(ws, kind: dict | None = None, *, film: bool = False) -> None:
    """One screen, after its gate (mirror_server): the snapshot, then the
    stream, until either side goes. Incoming frames are read and dropped.
    `kind`: what the screen said it is (kind_from_query). `film`: the robot's own chest-screen frame
    (app/face_film.py) -- it gets the stream, and is not counted as a screen of the hall."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX)
    texts, voice = _join(time.monotonic(), resume_asked(getattr(ws, "query_params", None) or {}))
    # Registered BEFORE the snapshot goes out, with no await between the two: whatever the robot
    # publishes from this moment waits in the queue behind the snapshot. Sent first and registered
    # after, a frame published while the snapshot was on its way was lost -- with a recorded line's
    # voice sent whole at its first word, that was the whole line.
    _clients.add(queue)
    if film:
        _film.add(queue)
    if kind is not None:
        _kinds[queue] = kind
    if not film:
        _robot_voice_check("hall_joined")      # (alive only from its first heartbeat: `note_alive` silences the robot)
    for item in voice:                         # her voice of the line being said, right behind the snapshot
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            break

    async def drain_incoming() -> None:
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                return
            if not film and message.get("text"):
                note_alive(queue, message.get("text"))     # (its heartbeat: the robot's own speaker follows)

    reader = None
    try:
        for item in texts:
            await ws.send_text(item)
        reader = asyncio.create_task(drain_incoming())
        while not reader.done():
            getter = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({getter, reader}, return_when=asyncio.FIRST_COMPLETED)
            if getter not in done:
                getter.cancel()
                break
            item = getter.result()
            if queue in _lagging:
                break                          # a message could not be queued for it (`_put`): it reconnects afresh
            if isinstance(item, bytes):
                await ws.send_bytes(item)
            else:
                await ws.send_text(item)
    except Exception:
        pass                                   # the screen went: nothing to report
    finally:
        if queue in _clients and queue not in _film:
            _state["hall_left_at"] = time.monotonic()     # (a hall page reloading is back in seconds: `hall_seen`)
        _clients.discard(queue)
        _kinds.pop(queue, None)
        _film.discard(queue)
        _alive.pop(queue, None)
        hall_music.forget(queue)
        _robot_voice_check("hall_left")        # (no aloud hall screen left: the robot speaks at once)
        lagged = queue in _lagging
        _lagging.discard(queue)
        if reader is not None:
            reader.cancel()
        if lagged:
            with contextlib.suppress(Exception):
                await ws.close(code=1013)      # "try again later": the page's own reconnect, from a fresh snapshot


def reset() -> None:
    """Tests: no screens, no call."""
    _clients.clear()
    _kinds.clear()
    _film.clear()
    _lagging.clear()
    _state.update(in_call=False, rate=None, profile=None, story=None, clips=None, clip=None, subtitle=None,
                  reveal_until=None, reveal_sent=False, motion=None, ahead=None, ahead_prev=None, catwalk=None,
                  logo=False, hall_left_at=None, globe=None, catwalk_hit_at=None)
    _state.pop("pace", None)
    _dropped.update(count=0, logged=False)
    _robot_voice.update(send=None, muted=None, watch=None, until=None)
    _alive.clear()
    hall_music.reset()
    hall_clips.reset()
