"""The LED globe's clip at the end of the ceremony (owner 26 Nov ~13:20-13:40: "ตอนที่หุ่นลูกโลก ... เปิดคลิปลูกโลกที่ให้มิกิเอามือ
แตะ ... เสียงจะต้องมาจากโน๊ตบุคที่เราเปิดพรีเซ็นต์โมชั่น ... มีการ์ดสำหรับดูว่ามิกิเอามือวาง ให้คนกด แล้วคลิปมันก็จะรันพร้อมเสียงเลย";
"MARKETING_EMW ต่อลูกโลก เล่นรอบเดียว").

* The picture: the globe laptop's room agent (app/room_agent.py `globe_*`) plays its OWN copy of the clip in a kiosk
  window, held in memory -- nothing crosses the Wi-Fi when the hand goes on the globe. The window is put up paused on
  the clip's first frame when card 3's walk arrives at the globe (`GLOBE_READY_SPOT`, `ready`), not before: until then
  the globe shows what it shows.
* The sound: the hall page on the presentation laptop (condo-voice-75's `face_mirror.globe_sound`, preloaded there).
* One press (the ceremony order's `globe` step, condo-voice-75's card; POST /ceremony/globe-clip): `play` -- the
  picture loaded first (put up and waited for, LOAD_WAIT_S at most, when it is not), then the picture's word and the
  sound's together. The picture refused / not loaded = no sound either (one without the other is worse than neither),
  and the card says so in Thai: staff start it on the laptop by hand.
* The agent's surface from here is these five actions and nothing else (`ACTIONS`); its address and key are
  GLOBE_AGENT_URL / GLOBE_AGENT_TOKEN (the key in .env, never in the tracked robot.env).
Off (no GLOBE_AGENT_URL / token) = nothing here does anything; the card says the globe player is not set up.
"""
from __future__ import annotations

import asyncio
import logging
import time

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.globe_clip")

#: The agent's whole surface from the robot (app/room_agent.py `globe_*`).
ACTIONS = ("globe_ready", "globe_black", "globe_play", "globe_stop", "globe_close", "globe_status", "globe_loop")
#: The actions that may open the globe's window (a cold laptop: PowerShell, an old window closed, the display woken)
OPENS = ("globe_ready", "globe_black", "globe_loop")
#: One request to the laptop (LAN): the kiosk's own start takes longer, `ready` returns before the window is up.
REQUEST_TIMEOUT_S = 5.0
#: ... but `globe_ready` / `globe_black` on a cold laptop run PowerShell, close an old window and wake the display
#: before they answer (globe review 26 Nov: past 5 s = "unreachable" while the window was opening).
OPEN_TIMEOUT_S = 20.0
#: A window asked for this recently and not heard from yet reads "loading", never "not open" -- a tap or a press then
#: relaunched the Edge that was starting (globe review 26 Nov).
OPENING_S = 20.0
#: The arrival's `ready` leaves the clip alone when card 4 was pressed this recently (at or before the arrival).
PLAYED_RECENTLY_S = 120.0
#: How long `play` waits for a picture put up just now to say "loaded" (the clip read from its own disk into memory).
LOAD_WAIT_S = 10.0
LOAD_POLL_S = 0.2
#: The page's states in which the clip is in memory and its window was just heard from: played from its start at once.
#: `black` (owner 26 Nov ~15:10: the globe black until the show) plays from black. NOT ended / stopped: put up again
#: first (26 Nov 15:08: an agent before v3 kept 'ended' for a window closed since -- the press "played" into nothing).
LOADED = ("loaded", "black", "playing")
#: Up from an earlier play: shown again (a word to a live page on a v3 agent, a new window on an older one) before it plays
AGAIN = ("ended", "stopped", "looping")
#: The loop clips' names on the card (owner 26 Nov ~21:10, with robot_head_1920x1080.mp4 and "รวม ดาว.mp4"); an id the
#: laptop lists that is not here shows as itself. 27 Nov: the owner's new set (Downloads\EmmaGlobeAgent_v7) replaces those two
#: on the laptop -- the old ids stay here for a laptop still on v6.
LOOP_TH = {"robot_head": "หน้าหุ่น Emma", "stars": "ดวงดาว",
           "robot_head_cute": "หน้าหุ่น Emma", "stars_logo_spin": "ดวงดาว + โลโก้", "emma_tour": "ทัวร์ Emma",
           "mission_embassy_world": "Mission Embassy World", "logo_inside": "โลโก้",
           # 28 Nov: the owner's "แปลงแล้ว" set adds fireworks_globe_40s ("อัปเดตคลิปทั้งหมด แล้วก็ทำเป็นคลิปวน"; EmmaGlobeAgent_v10)
           "fireworks_globe": "พลุ + ลูกโลก"}
#: Every loop clip in turn (owner 28 Nov "จบคลิปแล้วไม่ไปคลิปอื่น"): the laptop's GLOBE_LOOP_ALL -- each clip once, the next on its
#: end, round and round (never the show's clip). Its button shows only when the laptop says it can (`cycle`, v11 on).
ALL = "*"

ERRORS_TH = {
    "no_globe": "ยังไม่ได้ตั้งเครื่องเล่นคลิปลูกโลก (GLOBE_AGENT_URL/GLOBE_AGENT_TOKEN) — เปิดคลิปที่โน้ตบุ๊กลูกโลกเอง",
    "unreachable": "ติดต่อโน้ตบุ๊กลูกโลกไม่ได้ (Wi-Fi / เครื่องปิด / โปรแกรมไม่ได้รัน) — เปิดคลิปที่โน้ตบุ๊กลูกโลกเอง",
    "refused": "โน้ตบุ๊กลูกโลกไม่รับคำสั่ง — เปิดคลิปที่เครื่องเอง",
    "not_loaded": "คลิปลูกโลกยังโหลดไม่เสร็จ — ภาพกับเสียงยังไม่เริ่ม ลองกดอีกครั้ง หรือเปิดคลิปที่เครื่องเอง",
    "error": "หน้าคลิปลูกโลกเล่นไม่ได้ — เปิดคลิปที่โน้ตบุ๊กลูกโลกเอง",
    "old_agent": "โปรแกรมบนโน้ตบุ๊กลูกโลกยังเป็นรุ่นเก่า (ไม่มีคลิปวน) — ติดตั้ง EmmaGlobeAgent_v6 ก่อน",
    "not_enabled": "โน้ตบุ๊กลูกโลกยังไม่ได้เปิดคำสั่งคลิปวน (ROOM_AGENT_ALLOW ไม่มี globe_loop) — ติดตั้ง EmmaGlobeAgent_v6 ใหม่",
    "no_loop": "โน้ตบุ๊กลูกโลกไม่มีคลิปวนนี้ — รีเฟรชหน้าคุมแล้วเลือกใหม่",
    "old_all": "โปรแกรมบนโน้ตบุ๊กลูกโลกยังไม่มี \"วนทุกคลิป\" — ติดตั้ง EmmaGlobeAgent_v11 ก่อน",
}

#: The last thing the laptop said (for the card: never a network call on a page's poll). `reach`: whether the last ask
#: got through ("ok" / "unreachable" / "refused"), `reach_at` its time.
STATE: dict = {"page": None, "at": None, "last": None, "reach": None, "reach_at": None, "opening_at": None,
               "played_at": None, "loops": None, "loop": None, "loop_asked": False, "cycle": False, "loop_now": None}
#: `cycle`: the laptop can go round every loop clip (ALL); `loop_now`: the clip on now in such a round.
#: `loop_asked`: a loop clip was asked for last (not ready / black / close / a play since) -- while it still loads the page
#: reads 'loading' (or 'not_open' for a window opened on it), never 'loaded': card 4 puts the show clip up first.
#: Card 4's own line (owner 26 Nov ~16:40 "ในช่อง 4 อาจจะต้องมีบอกด้วยไหม ว่าขึ้นคลิปแล้ว"): the laptop asked in the
#: background at most every STATUS_EVERY_S, only while a cards page polls -- never in the poll's way, and no turnlog row
#: per ask (a laptop that is off would write one every 3 s all day).
STATUS_EVERY_S = 3.0
_POLL: dict = {"task": None, "asked": 0.0}


def configured() -> bool:
    return bool((settings.globe_agent_url or "").strip() and (settings.globe_agent_token or "").strip())


def reset() -> None:
    STATE.update(page=None, at=None, last=None, reach=None, reach_at=None, opening_at=None, played_at=None, loops=None,
                 loop=None, loop_asked=False, cycle=False, loop_now=None)
    _POLL.update(task=None, asked=0.0)


async def _ask(action: str, args: dict | None = None) -> dict:
    """One action of the globe laptop's agent. Never raises: {"ok": False, "error": "unreachable"} when it cannot."""
    if action not in ACTIONS:
        raise ValueError(action)
    import httpx

    url = (settings.globe_agent_url or "").strip().rstrip("/")
    timeout = OPEN_TIMEOUT_S if action in OPENS else REQUEST_TIMEOUT_S
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(url + "/do", json={"action": action, "args": args or {}},
                                  headers={"x-room-token": (settings.globe_agent_token or "").strip()})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not isinstance(body, dict):
            body = {}
        if r.status_code != 200:
            STATE.update(reach="refused", reach_at=time.time())
            return {"ok": False, "error": "refused", "detail": body.get("error") or "http %d" % r.status_code}
        STATE.update(reach="ok", reach_at=time.time())
        if isinstance(body.get("loops"), list):
            # a v6 agent: its loop clips, and the one going round (owner 26 Nov ~21:10) -- an older one says neither
            STATE["loops"] = [x for x in body["loops"] if isinstance(x, str)][:12]
            STATE["loop"] = body.get("loop") if isinstance(body.get("loop"), str) else None
            # v11 (owner 28 Nov): it can go round them all, and which one is on in such a round -- read from a status
            # (an answer with `page`), never from a refusal's body: a failed press must not hide the button (review)
            if body.get("page") or "cycle" in body:
                STATE["cycle"] = body.get("cycle") is True
                now = body.get("loop_now")
                STATE["loop_now"] = now if isinstance(now, str) and now in STATE["loops"] else None
        if body.get("page"):
            page = body["page"]
            if page not in ("loading", "not_open") and action not in OPENS:
                STATE["opening_at"] = None                   # the window spoke: no longer "starting"
            STATE.update(page=page, at=time.time())
        return body
    except Exception as exc:                             # noqa: BLE001 -- off, asleep, the firewall
        STATE.update(reach="unreachable", reach_at=time.time())
        return {"ok": False, "error": "unreachable", "detail": type(exc).__name__}


def _fail(why: str, **extra) -> dict:
    out = {"ok": False, "error": why, "error_th": ERRORS_TH.get(why, ERRORS_TH["refused"]), **extra}
    STATE["last"] = {"op": extra.get("op"), "ok": False, "error": why, "at": time.time()}
    turnlog.record("globe_clip", op=extra.get("op"), ok=False, error=why, detail=extra.get("detail"))
    return out


def _sound(op: str, from_s: float = 0.0) -> bool:
    """The hall page's sound (condo-voice-75's face_mirror.globe_sound), `play` from `from_s`. False = none there -- never an
    error here."""
    try:
        from app import face_mirror

        fn = getattr(face_mirror, "globe_sound", None)
        if not callable(fn):
            return False
        return bool(fn(op, from_s=from_s)) if from_s > 0 else bool(fn(op))
    except Exception:                                    # noqa: BLE001
        logger.exception("globe clip: the hall's sound (%s)", op)
        return False


#: Where the laptop's clip starts on `play` (owner 28 Nov: 0:08, "ให้เริ่มตรงนี้เลย"): its agent says it (`from_s`, v9 on); an
#: older agent says nothing and plays from 0:00 -- the hall's sound from 0:00 then too (the two never apart).
FROM_MAX_S = 60.0


def _from_s(answer: dict) -> float:
    try:
        raw = answer.get("from_s")
        if isinstance(raw, bool):                        # (true is no second)
            return 0.0
        v = float(raw or 0.0)
    except (TypeError, ValueError, AttributeError):
        return 0.0
    return v if 0.0 < v <= FROM_MAX_S else 0.0


async def ready() -> dict:
    """The picture up, paused on the clip's first frame (card 3's arrival at the globe; staff may press it too)."""
    if not configured():
        return _fail("no_globe", op="ready")
    display = (settings.globe_agent_display or "").strip()
    r = await _ask("globe_ready", {"display": display} if display else {})
    if not r.get("ok"):
        return _fail(r.get("error") if r.get("error") == "unreachable" else "refused", op="ready", detail=r.get("error"))
    STATE.update(opening_at=time.monotonic(), loop_asked=False)
    turnlog.record("globe_clip", op="ready", ok=True)
    return {"ok": True, "page": r.get("page")}


async def play() -> dict:
    """Card 3's press when Khun Miki's hand is on the globe: the picture (put up and loaded first when it is not) and the
    hall's sound, started together. {ok, error, error_th, sound, waited_s}."""
    if not configured():
        return _fail("no_globe", op="play")
    began = time.monotonic()
    st = await _ask("globe_status")
    if not st.get("ok"):
        return _fail(st.get("error") if st.get("error") == "unreachable" else "refused", op="play",
                     detail=st.get("error"))
    page = st.get("page")
    # a loop asked for last (review 26 Nov): while it loads the page reads 'loading' / 'not_open', never 'loaded' -- the
    # show clip is put up first, not waited for (it waited 10 s and failed, Khun Miki's hand on the globe)
    again = bool(STATE.get("loop_asked"))
    if page not in LOADED or again:
        readied = False
        # (a window asked for a moment ago and still starting: waited for, never relaunched under itself)
        if again or (page in (None, "not_open") and not _opening()) or page in AGAIN or page == "error":
            up = await ready()
            if not up.get("ok"):
                return dict(up, op="play")
            readied = True
            began = time.monotonic()                     # the load wait counts from the window's own start
        while time.monotonic() - began < LOAD_WAIT_S:
            await asyncio.sleep(LOAD_POLL_S)
            st = await _ask("globe_status")
            page = st.get("page")
            if page in AGAIN and not readied and st.get("ok"):
                # it turned to a loop (or ended) while waited for: the show clip put up again, once
                up = await ready()
                if not up.get("ok"):
                    return dict(up, op="play")
                readied = True
                began = time.monotonic()
                continue
            # (an older agent may still say the old 'ended' for a moment: only a fresh loaded counts)
            if page in LOADED or page == "error" or not st.get("ok"):
                break
        if page not in LOADED:
            return _fail("error" if page == "error" else "not_loaded", op="play", page=page)
    r = await _ask("globe_play")
    if not r.get("ok"):
        return _fail(r.get("error") if r.get("error") == "unreachable" else "refused", op="play", detail=r.get("error"))
    # the page takes the word within ~100 ms -- the card says "playing" now, not the agent's "loaded" of a moment ago
    # (globe review 26 Nov: for up to 3 s it offered one-tap จอดำ / ขึ้นภาพมือ over the playing clip)
    STATE.update(page="playing", at=time.time(), played_at=time.monotonic(), opening_at=None, loop_asked=False)
    from_s = _from_s(r)
    sound = _sound("play", from_s)
    waited = round(time.monotonic() - began, 2)
    STATE["last"] = {"op": "play", "ok": True, "sound": sound, "at": time.time()}
    turnlog.record("globe_clip", op="play", ok=True, sound=sound, waited_s=waited, from_s=from_s)
    return {"ok": True, "sound": sound, "waited_s": waited, "from_s": from_s}


async def black() -> dict:
    """The globe black, the clip loaded behind it (owner 26 Nov ~15:10 "เพิ่มให้เปิดจอดำด้วยได้ไหม บางทีตอนยังไม่โชว์จะให้มัน
    จอดำไว้"). Card 3's arrival (`ready`) shows the hand picture from it; card 4 plays from it. An agent before v3 has no
    such action: said ("refused"), nothing else done."""
    if not configured():
        return _fail("no_globe", op="black")
    display = (settings.globe_agent_display or "").strip()
    r = await _ask("globe_black", {"display": display} if display else {})
    if not r.get("ok"):
        return _fail(r.get("error") if r.get("error") == "unreachable" else "refused", op="black", detail=r.get("error"))
    STATE.update(opening_at=time.monotonic(), loop_asked=False)
    turnlog.record("globe_clip", op="black", ok=True)
    return {"ok": True, "page": r.get("page")}


async def loop(name: str) -> dict:
    """One of the globe laptop's loop clips on the globe, round and round, silent (owner 26 Nov ~21:10 "ตอนโชว์เสร็จอาจจะเปิด
    คลิปพวกนี้รันระหว่างนั้นยาวๆ ในการ์ดก็ให้กดสามารถเลือกว่าจะโชว์อันไหนด้วย"). `name` = an id the laptop listed -- never a
    path. Once it goes, the hall's globe sound stops (the show's picture it went with is gone). Card 3's arrival and card 4
    take the globe back to the show's clip (`ready` / `play`: 'looping' is put up again first)."""
    if not configured():
        return _fail("no_globe", op="loop")
    name = str(name or "").strip()
    known = STATE.get("loops")
    if not name or (name != ALL and known is not None and name not in known):
        return _fail("no_loop", op="loop", detail=name[:32])
    display = (settings.globe_agent_display or "").strip()
    args = {"name": name}
    if display:
        args["display"] = display
    r = await _ask("globe_loop", args)
    if not r.get("ok"):
        why = str(r.get("error") or "")
        code = ("unreachable" if why == "unreachable" else "old_agent" if why == "unknown action"
                else "not_enabled" if why == "not enabled here"
                # a laptop before v11 has no ALL: "no such loop" there is its age, not a missing file
                else ("old_all" if name == ALL and not STATE.get("cycle") else "no_loop") if why == "no such loop"
                else "refused")
        return _fail(code, op="loop", detail=why[:40])
    STATE.update(opening_at=time.monotonic(), played_at=None, loop_asked=True)
    sound = _sound("stop")
    STATE["last"] = {"op": "loop", "ok": True, "at": time.time()}
    turnlog.record("globe_clip", op="loop", ok=True, loop=name, sound=sound)
    return {"ok": True, "loop": name, "page": r.get("page"), "sound": sound}


async def stop() -> dict:
    """The clip stopped (the picture to its first frame) and the hall's sound with it -- the hall first (a laptop that
    does not answer must not keep the room loud for 5 s)."""
    sound = _sound("stop")
    if not configured():
        return dict(_fail("no_globe", op="stop"), sound=sound)
    r = await _ask("globe_stop")
    if not r.get("ok"):
        return dict(_fail(r.get("error") if r.get("error") == "unreachable" else "refused", op="stop"), sound=sound)
    turnlog.record("globe_clip", op="stop", ok=True, sound=sound)
    return {"ok": True, "sound": sound}


async def close() -> dict:
    """The globe's window down (the globe shows what it showed before)."""
    if not configured():
        return _fail("no_globe", op="close")
    r = await _ask("globe_close")
    if not r.get("ok"):
        return _fail(r.get("error") if r.get("error") == "unreachable" else "refused", op="close")
    STATE.update(page="not_open", at=time.time(), loop_asked=False)
    turnlog.record("globe_clip", op="close", ok=True)
    return {"ok": True}


async def status() -> dict:
    if not configured():
        return _fail("no_globe", op="status")
    r = await _ask("globe_status")
    if not r.get("ok"):
        return _fail(r.get("error") if r.get("error") == "unreachable" else "refused", op="status")
    return {"ok": True, "page": r.get("page"), "clip": r.get("clip")}


def view() -> dict | None:
    """For the cards page, without a network call: set up or not, the page's last word and when. None = not set up."""
    if not configured():
        return None
    return {"page": STATE.get("page"), "at": STATE.get("at"), "last": STATE.get("last")}


async def _poll_status() -> None:
    await _ask("globe_status")                           # STATE (page / reach) is written by _ask itself


def card_view() -> dict | None:
    """Card 4's line for /ceremony/state: what the globe laptop last said, and an ask in the background when that is
    older than STATUS_EVERY_S (one at a time). None = not set up (no key on this machine)."""
    if not configured():
        return None
    task, now = _POLL["task"], time.monotonic()
    if (task is None or task.done()) and now - _POLL["asked"] >= STATUS_EVERY_S:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            _POLL["asked"] = now
            _POLL["task"] = loop.create_task(_poll_status())
    at = STATE.get("at")
    page = STATE.get("page")
    if page in (None, "not_open") and _opening():
        page = "loading"                                 # asked for a moment ago, its window still starting
    return {"page": page, "reach": STATE.get("reach"),
            "age_s": None if not at else round(max(0.0, time.time() - at), 1),
            # the loop clips' buttons (owner 26 Nov ~21:10): none from an agent before v6
            "loops": [{"id": i, "label": LOOP_TH.get(i, i)} for i in (STATE.get("loops") or [])],
            "loop": STATE.get("loop") if page == "looping" else None,
            # "วนทุกคลิป" (owner 28 Nov): its button (a v11 laptop with two clips or more) and the clip on now in a round
            "all": bool(STATE.get("cycle")) and len(STATE.get("loops") or []) > 1,
            "loop_now": STATE.get("loop_now") if page == "looping" else None}


def _opening() -> bool:
    at = STATE.get("opening_at")
    return at is not None and time.monotonic() - float(at) < OPENING_S


def on_arrival(spot_id: str) -> bool:
    """Card 3's walk arrived at the globe (`GLOBE_READY_SPOT`): the picture put up, paused, in the background."""
    if not configured() or not spot_id or spot_id != (settings.globe_ready_spot or "").strip():
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    from app import event_host

    played = STATE.get("played_at")
    if STATE.get("page") == "playing" or (played is not None and time.monotonic() - float(played) < PLAYED_RECENTLY_S):
        # card 4 was pressed at or before the arrival: the clip is Khun Miki's now -- a `ready` would reset it to its first
        # frame (or, on an older agent, close the window) under her hand (globe review 26 Nov)
        turnlog.record("globe_clip", op="ready", ok=False, error="playing_left_alone")
        return False
    task = loop.create_task(_ready_unless_playing())
    event_host._tasks.add(task)
    task.add_done_callback(event_host._tasks.discard)
    return True


async def _ready_unless_playing() -> dict:
    """The arrival's `ready`, after a fresh look at the laptop: since 27 Nov staff can start the clip from the globe laptop's own
    page (room_agent `/globe/control`, for when the robot is off), so the robot's `played_at` and its cached status (up to a few
    seconds old) no longer know every play -- a clip staff started just before card 3 arrives must not be reset to the hand
    picture under Khun Miki. Unreadable status = the old behaviour (ready)."""
    now = await status()
    if now.get("ok") and now.get("page") == "playing":
        turnlog.record("globe_clip", op="ready", ok=False, error="playing_left_alone", by="fresh_status")
        return {"ok": False, "error": "playing_left_alone"}
    return await ready()
