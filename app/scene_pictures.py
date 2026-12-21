"""A picture with an Event-app scene's line (owner 29 Nov 2026: "บทพูดของฉากในแอป Event ยังเป็นร่าง อยากให้เช็ค
ทั้งหมดว่าบทไหนมีโมชั่นบ้าง บทไหนภาพไม่ขึ้นก็ทำโมชั่นเลย").

A scene line of the Event app (app/event_host.py: the line as a scene starts, at its arrival, where she stands, the
card's "พูด") is a text the model says. Nothing put a picture with it: the robot face kept Emma alone, and the hall's
event-day screen (/mirror?show=1, ROOM_SCREEN_SHOW_FIRST) stayed on its resting logo -- measured in Chromium 29 Nov,
every one of the 8 Event scenes. A scene names an APPROVED story for its lines (`show` in data/events/floor1_event.json)
and that story goes up as THIS line's screen, exactly as a ceremony cue's `show` does (app/event_cues.py read mode):

* the id is checked BEFORE the line is sent (`prepare`, off the loop: stories.picture -- the approved catalog, the
  switch, the pinned pictures), on the robot face's own live call, on a provider that shows pictures;
* the picture is queued with the provider RIGHT AFTER the text went out (`put_up`, nothing awaited between the two):
  it goes to the page ahead of her reply's first words (providers/gemini.py `_picture_first`), the session draws it
  as a present_story result (`session._story_picture`, no taps) and face_mirror copies it to the hall screen. A line
  that never went out puts nothing up. BOUND to that reply (review 29 Nov): a guest's voice or words, an
  `interrupted`, a tool call or an empty turn before her first word drop it; out with no voice = taken back down;
  TAKE_BACK_S after the line with no voice yet = taken back; the red stop takes it down with her answer
  (event_cues.cut); and it is not her telling the story (`by` "scene": no `stories.mark_shown`);
* the model never sees the payload and chooses nothing: the story's own approved words and numbers are what the
  screen shows (CLAUDE.md: "เรื่องเล่าพูดข้อเท็จจริงของตัวเองบนจอ") -- which story goes with which line is the event
  file's, i.e. the owner's.

No `show`, a story the catalog does not have, the switch off, a draft catalog, a call that is not the robot face's:
the line goes out exactly as before, with no picture (a turn-log row says why when a picture was named).

`show` is either one story id (every line of the scene) or {"start": id, "stand": id, "arrive": id}:
  start  -- the line as the scene's walk sets out (scene_text walking=True: on_start_th)
  stand  -- the scene acted where she stands (scene_text walking=False, a stop where she stands, "พูด" there)
  arrive -- the line when the walk arrived (arrival_text, "พูด" at the spot)
"""
from __future__ import annotations

import asyncio
import itertools
import logging

from app import turnlog

logger = logging.getLogger("condo_voice.scene_pictures")

KINDS = ("start", "stand", "arrive")
#: event_host._say_line's `source` -> the kind of line it is saying. Any other source (the debut's walk line, a held
#: walk, trouble) = no picture.
SOURCE_KIND = {"event_scene": "stand", "event_arrived": "arrive"}


def topic(sc: object, kind: str | None) -> str | None:
    """The story the event file names for this line of scene `sc`, or None."""
    if not isinstance(sc, dict) or kind not in KINDS:
        return None
    show = sc.get("show")
    if isinstance(show, dict):
        show = show.get(kind)
    if not isinstance(show, str):
        return None
    show = show.strip()
    return show or None


def topics(sc: object) -> dict:
    """{kind: story} for every kind the scene names (the phone page, the tests)."""
    return {k: t for k in KINDS if (t := topic(sc, k)) is not None}


async def prepare(story: str | None, scene_id: str, kind: str, *, still=None):
    """Before the line is sent: (session, picture data) when `story` can go up with it on this call, else None (and a
    turn-log row with why, when a story was named). The data is the id alone -- the session builds the payload.

    `still` (the press's own, when the caller has one): with no call up yet, the staff bell is rung first
    (event_walk.call_for, the walk's and the debut hand's road) -- the line's announce would ring it anyway, but only
    AFTER this check, so the line went out bare (review 29 Nov). Without `still` nothing is rung here: "no_call"."""
    if not story:
        return None
    from app import session as session_module

    if still is not None and session_module._active is None:
        from app import event_walk

        try:
            await event_walk.call_for(still, reason="event_scene_picture")
        except Exception:                    # noqa: BLE001 -- the line rings for itself
            logger.exception("scene %s: ringing for its picture", scene_id)
    session = session_module._active
    why = None
    if session is None:
        why = "no_call"                       # nobody to show it to yet (the line's own announce rings later)
    elif not getattr(session, "_robot_face_claim", False):
        why = "not_face"                      # nothing draws a story but the robot face (and its copy on the hall)
    else:
        provider = getattr(session, "provider", None)
        if (not getattr(provider, "shows_pictures", False) or not getattr(provider, "binds_pictures", False)
                or not callable(getattr(provider, "queue_picture", None))):
            why = "unsupported"               # a provider that cannot bind it to this line's reply: none at all
    if why is None:
        from app import stories

        try:
            got = await asyncio.to_thread(lambda: stories.picture(story, taps=False))
        except Exception:                    # noqa: BLE001 -- the line goes out bare
            logger.exception("scene %s: its picture %s", scene_id, story)
            got = {"ok": False, "error": "error"}
        if got.get("ok"):
            # by "scene": the session does not mark it "just told" (stories.mark_shown) -- it is not her telling it
            return session, {"topic": got["topic"], "cue": "scene_%s_%s" % (scene_id, kind), "by": "scene"}
        why = str(got.get("error") or "error")[:40]
    turnlog.record("event_scene_picture", scene=scene_id, kind=kind, topic=story, ok=False, error=why)
    return None


#: After the line went out: no voice of its reply within this long = the picture is taken back (a read cue's own
#: rule, app/event_cues.py READ_START_S: her answers start within 1.8 s in 95% of robot turns).
TAKE_BACK_S = 12.0
_tokens = itertools.count(1)
_watch: set = set()


def put_up(prepared) -> bool:
    """Right after the line's text went out (announce returned True) and before anything yields: the picture rides
    ahead of her reply -- BOUND to that reply (providers/gemini.py `queue_picture(bound=)`: a guest's voice, a tool
    call, an interruption or an empty turn drops it), and taken back TAKE_BACK_S later if no voice of it came.
    A call replaced meanwhile = nothing (it was this call's line)."""
    if not prepared:
        return False
    from app import session as session_module

    session, data = prepared
    ok = False
    token = "scene-%d" % next(_tokens)
    if session_module._active is session:
        try:
            ok = bool(session.provider.queue_picture(dict(data), bound=token))
        except Exception:                    # noqa: BLE001 -- her line is already out
            logger.exception("scene picture %s", data.get("topic"))
    turnlog.record("event_scene_picture", cue=data.get("cue"), topic=data.get("topic"), ok=ok,
                   error=None if ok else "not_shown")
    if ok:
        try:
            task = asyncio.get_running_loop().create_task(_take_back(session.provider, token, data))
            _watch.add(task)
            task.add_done_callback(_watch.discard)
        except RuntimeError:                 # (no loop: nothing to watch from)
            pass
    return ok


async def _take_back(provider, token: str, data: dict) -> None:
    await asyncio.sleep(TAKE_BACK_S)
    take = getattr(provider, "take_back_picture", None)
    try:
        what = take(token) if callable(take) else None
    except Exception:                        # noqa: BLE001
        logger.exception("scene picture take-back")
        return
    if what:
        turnlog.record("event_scene_picture", cue=data.get("cue"), topic=data.get("topic"), ok=False,
                       error="no_voice_" + what)
