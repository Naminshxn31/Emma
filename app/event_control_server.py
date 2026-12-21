"""The event staff's phone pages (owner 30 Oct: "ให้ทีมงานกดเปลี่ยนซีน"; the ceremony's own
page since 9 Nov: "อันนี้ทำแยกกับอันเดิมนะ ไม่งั้นจะปนกัน").

The robot's call server stays on 127.0.0.1 (scripts/robot_server.py) and the
room screen's listener is view-only by its own definition (app/mirror_server.py)
-- these pages start walks, so they are neither: a THIRD listener, plain http on
EVENT_CONTROL_HOST:EVENT_CONTROL_PORT, behind its own EVENT_CONTROL_KEY (the
staff phone never holds WS_TOKEN or MIRROR_TOKEN). Without the key it does not
start at all. Two pages on it, one key, one cookie: the Emma Event app's and the
Emma Ceremony app's.

  /event-control         the Event page (client/event-control.html)
  GET  /event/state      what it shows -- and the walk's dead man's switch:
                         every poll is a heartbeat (app/event_walk.py)
  POST /event/scene      {scene, stop?}   switch scene (walks if it has a spot)
  POST /event/next                       the scene's next stop (the next table)
  POST /event/stop-index {stop}          one stop of the scene (a table's chip)
  POST /event/go         {spot}           walk there, nothing said
  POST /event/card2-point {seen?}         the ceremony cards bar's "ไปจุดการ์ด 2": walk to card 2's spot, nothing said
                                         (owner 30 Nov; event_host.go_card2 -- the ceremony app on too)
  POST /event/say        {scene}          the scene's line where she stands, nothing else
                                         (the "สั่งเอง" card, owner 14 Nov)
  POST /event/body       {action}         one gesture (event_host.MANUAL_GESTURES, the
                                         pageant and its end) -- the same card
  POST /event/stop                       stop: the walk, the arm, the line being said
  POST /event/box-clear                  she is out of the box: the in-the-box arm latch lets go (both pages)
  POST /event/box-arm                    she is in the box: arms card 1's one walk out, the arm latch on (Event page)
  POST /event/tour-hand       {k}        a step card 1 did not get to, by hand (Event page)
  POST /event/box-finish                 the rest of a walk out of the box that stopped short (the Event page)
  POST /ceremony/box-finish              the same, the ceremony page (ceremony app on: the ceremony's own walk)
                                         (BOTH pages' red button)
  POST /event/approach {on}              walking up to scanned guests, on or off
  POST /event/approach/corner {clear?}   the robot's pose now = a corner of its area
  POST /event/resume                     the stopped walk, from the step it reached
  POST /event/dock-pose                  the robot is on the dock: set the pose there
  POST /event/dock-relearn               the dock was put down again: find it, out 0.8 m and back,
                                         write its pose (event_host.relearn_dock; a walk)
  GET  /event/ready      {fresh?}         the morning's GO / NO-GO, read on the robot (app/event_readiness.py)
  POST /event/spot       {spot}           the robot's pose now = this spot
  POST /event/clip       {clip | action}  a film on the big screen, or stop it

  Driving her by hand (EVENT_DRIVE_CONSOLE, app/event_drive.py; owner 26 Nov "ขึ้นคอนโซลมาเดี๋ยวบังคับ"). Off =
  404 and no `drive` key in either state -- the listener as before. Both apps, both pages:
  GET  /event/drive-page                  the hold-to-drive page (client/event-drive.html)
  GET  /event/drive      ?sid=            what it shows (front distance, battery, why not) + the walk's heartbeat
  POST /event/drive      {sid, press, seq, vx, w, fast}  one hold, every ~150 ms while a finger is down
  POST /event/drive/release {sid, press}  the finger is up: zero now
  /event/state and /ceremony/state carry `drive` {available, suggest, why_th, active, url} (`_drive_block`)
  -- the red stop below ends it first.

  /ceremony-control           the Ceremony page (client/ceremony-control.html)
  GET  /ceremony/state        the shared pieces + the cues + the running order (+ heartbeat)
  POST /ceremony/cue          {id}       say a ceremony line (app/event_cues.py)
  POST /ceremony/order/step   {n, i}     one step of the ceremony's running order ({without_screen} the opening)
  POST /ceremony/order/opening-hand {n, i, k}  a step the opening's card did not get to, by hand
  POST /ceremony/order/next   {n?, i?}   the step after the last one taken ({n, i} = the
                                         step the button showed: moved since = stale)
  POST /ceremony/order/skip   {n, i}     mark a step skipped, the order moves past it
  POST /ceremony/order/reset             back to the first step (app/event_order.py)
  POST /ceremony/restart                 "เริ่มต้นใหม่" (owner 27 Nov): a new round -- the order back to card 1, card 2 off and
                                         cleared, the last round's card-1 view; refused while anything moves or runs;
                                         nothing moves, nothing switched; answers `todo_th` (app/ceremony_restart.py)
  POST /ceremony/device       {device, action}  one venue light / curtain command (app/venue_devices.py,
                                         the page's "ไฟ/ม่าน" card; rehearsal and recovery -- the
                                         order's own device steps go through /ceremony/order/*)
  /ceremony-prompter          card 2's prompter, the MC's iPad (client/ceremony-prompter.html, owner 27 Nov)
  GET  /ceremony/prompter/state   its NEXT / NOW / THEN (app/ceremony_prompter.py) -- not a heartbeat
  POST /ceremony/prompter/mode {on}   "ตามบท" on / off at runtime (not a press of the script)
  POST /ceremony/adhoc        {open}     "ตอบสด": her live window for the host off-script, open (true) or
                                         "กลับเข้าบท" (false) -- the action the button showed, never a
                                         toggle, never words (app/ceremony.py `adhoc_open`). Every press
                                         of the script above but a skip closes it first (`_back_to_script`)

**Not mixed (9 Nov).** While the Emma Ceremony app is on the robot (app/ceremony.py), the
Event page's presses that drive her -- a scene, the next stop or a table, a walk, the
resume, a film, walking up on, the card's line and gestures -- answer `ceremony_app`; the
red stop (and the card's "เอามือลง") always works from
either page, and saving a spot, the dock pose and turning walking up OFF are not driving
her. "กลับแท่น" (/event/home, both pages) goes in the ceremony too, but only while nothing of the
ceremony moves or is about to (event_host.go_home, 26 Nov); so does the cards bar's "ไปจุดการ์ด 2" (/event/card2-point,
event_host.go_card2, 30 Nov). The other way round, every ceremony press but a tick answers `not_ceremony_app` while
the ceremony app is not on (app/event_order.py, and /ceremony/cue here).

`/event-control?key=...` (or `/ceremony-control?key=...`) once sets an HttpOnly,
SameSite=Strict cookie (a derived value, never the key itself); every other request needs
the cookie.
SameSite=Strict is what keeps another site's page from POSTing here with it.
Plain http on the office Wi-Fi is the mirror's trade-off too: anyone on that
network who sniffs the cookie could drive the scenes -- and the E-stop, the
voice "หยุด" and the page's STOP all still work against them.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import time
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app import event_host, event_walk
from app.config import settings

logger = logging.getLogger("condo_voice.event_control")

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "client" / "event-control.html"
#: The Emma Ceremony app's staff page (written beside the event one, 9 Nov).
CEREMONY_PAGE = ROOT / "client" / "ceremony-control.html"
#: The hand-drive page (app/event_drive.py, EVENT_DRIVE_CONSOLE).
DRIVE_PAGE = ROOT / "client" / "event-drive.html"
#: Card 2's prompter, the MC's iPad (owner 27 Nov, app/ceremony_prompter.py).
PROMPTER_PAGE = ROOT / "client" / "ceremony-prompter.html"
#: The booth guests Emma keeps, read only (owner 28 Nov: "ขอลิ้งหลังบ้านดูที่เก็บด้วยนะ เผื่อเวลานายถาม").
GUESTS_PAGE = ROOT / "client" / "guests-admin.html"
#: The page paths the key may be brought to (`?key=` once, then the cookie).
PAGES = ("/event-control", "/ceremony-control", "/ceremony-prompter", "/guests")
#: /ceremony-prompter without the staff cookie: how to sign in (no key in it, nothing from the request in it).
PROMPTER_SIGN_IN = (
    '<!doctype html><html lang="th"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Card 2 Prompter: sign in</title>'
    '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#06080d;color:#f3f5f9;'
    'font-family:-apple-system,"Helvetica Neue","Sukhumvit Set","Thonburi",system-ui,sans-serif;padding:24px}'
    'main{max-width:760px}h1{font-size:clamp(26px,5vw,44px);margin:0 0 .4em}p{font-size:clamp(17px,2.6vw,24px);'
    'line-height:1.45;color:#c9cfdb}code{color:#ffd34d;font-size:.95em}.en{color:#8a93a6}</style></head><body><main>'
    '<h1>ยังไม่ได้เข้าสู่ระบบจอบอกบท</h1>'
    '<p>เปิดลิงก์ <code>/ceremony-prompter?key=…</code> ที่มี key ของทีมงานหนึ่งครั้งบนเครื่องนี้ '
    'หรือเปิดหน้าการ์ด <code>/ceremony-control?key=…</code> บนเครื่องนี้ก่อน แล้วกลับมาที่หน้านี้</p>'
    '<p class="en">Card 2 prompter: not signed in. Open <code>/ceremony-prompter?key=…</code> once with the staff key on '
    'this device, or sign in on <code>/ceremony-control?key=…</code> on this device first, then come back here.</p>'
    '</main></body></html>')
COOKIE = "emma_event"
MAX_BODY = 2048
_NO_CACHE = {"Cache-Control": "no-store", "X-Frame-Options": "DENY",
             "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


def _key_ok(value: object) -> bool:
    key = settings.event_control_key
    return (bool(key) and isinstance(value, str)
            and hmac.compare_digest(value.encode("utf-8"), key.encode("utf-8")))


def _cookie_value() -> str:
    return hmac.new(settings.event_control_key.encode("utf-8"), b"emma-event-v1", hashlib.sha256).hexdigest()


def _cookie_ok(request: Request) -> bool:
    value = request.cookies.get(COOKIE) if settings.event_control_key else None
    return bool(value) and hmac.compare_digest(value.encode("utf-8"), _cookie_value().encode("utf-8"))


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def _gate(request: Request, call_next):
    if request.url.path in PAGES and _key_ok(request.query_params.get("key")):
        # the key leaves the address bar at once (history, a screenshot). NOT a 303 (24 Nov, the owner's phone from
        # the QR code: "ขึ้นให้ใส่คีย์"): a link opened from another app/site is a cross-site navigation, and the
        # browser does not send the new SameSite=Strict cookie on a redirect inside that navigation -> 403. A tiny
        # page of our own origin moves on by itself instead: that navigation is same-site, so the cookie goes.
        # The page's own opt-ins ride on (review 29 Nov: "?key=…&ipad=1" / "&cards=1" lost the iPad view at sign-in):
        # every parameter but the key -- and any carrying the key's value -- url-encoded (nothing of it can close a quote).
        kept = [(k, v) for k, v in request.query_params.multi_items() if k != "key" and not _key_ok(v)]
        path = request.url.path + ("?" + urlencode(kept) if kept else "")
        body = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=%s">'
                '<script>location.replace(%r)</script><a href="%s">เปิดหน้าคุม</a>' % (path, path, path))
        response = Response(body, status_code=200, media_type="text/html; charset=utf-8", headers=_NO_CACHE)
        response.set_cookie(COOKIE, _cookie_value(), httponly=True, samesite="strict",
                            max_age=14 * 24 * 3600)
        return response
    if not _cookie_ok(request):
        if request.url.path == "/ceremony-prompter":
            # the MC's iPad opened the prompter link with no cookie (or a wrong key): say how to sign in, in Thai and
            # English -- never a blank page on the stage (27 Nov, the cards page links here)
            return Response(PROMPTER_SIGN_IN, status_code=403, media_type="text/html; charset=utf-8", headers=_NO_CACHE)
        return Response("ต้องเปิดด้วย /event-control?key=... (EVENT_CONTROL_KEY)", status_code=403,
                        media_type="text/plain; charset=utf-8", headers=_NO_CACHE)
    if request.method == "POST" and request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        # (review 27 Nov evening: a "simple" text/plain POST from another page -- the robot's other listener is
        # same-site with this one -- carried the cookie and switched the prompter's mode. Our own pages are same-origin;
        # a client with no such header -- ceremony_watch, curl -- is not a browser page)
        return Response(json.dumps({"ok": False, "error": "cross_site"}), status_code=403,
                        media_type="application/json", headers=_NO_CACHE)
    return await call_next(request)


async def _body(request: Request) -> dict:
    """The JSON object of the press; empty = {}. Too long, not JSON or not an object = 400 (review 27 Nov evening: it
    was {} -- on /ceremony/order/next that meant "the next step, whatever it is now")."""
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status_code=400, detail="body too long")
    if not raw.strip():
        return {}
    try:
        doc = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="not JSON") from None
    if not isinstance(doc, dict):
        raise HTTPException(status_code=400, detail="not an object")
    return doc


#: A press made from a page whose last state is older than this is refused (review 27 Nov evening: on a stalled Wi-Fi
#: a card's POST sat in TCP retransmits and reached the robot 10-60 s later -- Emma spoke or walked at a moment nobody
#: chose). The page sends `seen` = the `server_time` of the state it showed; no `seen` (an older page, a script) = as
#: before.
PRESS_STALE_S = 20.0
STALE_PAGE = {"ok": False, "error": "stale_page",
              "error_th": "หน้านี้ไม่ได้อัปเดตจากหุ่นนานเกินไป (Wi-Fi?) — ยังไม่ได้ทำอะไร ดูสถานะล่าสุดแล้วกดใหม่"}


def _stale(body: dict) -> bool:
    seen = body.get("seen")
    if not isinstance(seen, (int, float)) or isinstance(seen, bool):
        return False
    return time.time() - float(seen) > PRESS_STALE_S


def _json(doc: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(doc, status_code=status, headers=_NO_CACHE)


@app.get("/event-control")
async def page() -> FileResponse:
    return FileResponse(PAGE, headers=_NO_CACHE)


@app.get("/guests")
async def guests_page() -> Response:
    """The staff's read-only list of the booth guests on this robot (names and dates; no face, nothing to change)."""
    if not GUESTS_PAGE.is_file():
        return Response("ไม่พบหน้ารายชื่อแขก (client/guests-admin.html)", status_code=404,
                        media_type="text/plain; charset=utf-8", headers=_NO_CACHE)
    return FileResponse(GUESTS_PAGE, headers=_NO_CACHE)


@app.get("/guests/list")
async def guests_list() -> JSONResponse:
    """What /guests shows. Read off the loop: the consent file and the guest list are disk reads under their locks."""
    from app import consent, guests

    def read() -> dict:
        try:
            return guests.overview()
        except consent.Unreadable:
            return {"ok": False, "error": "consent_unreadable", "error_th": "อ่านไฟล์ความยินยอมบนหุ่นไม่ได้"}
        except ValueError:
            return {"ok": False, "error": "unreadable", "error_th": "อ่านรายชื่อแขกบนหุ่นไม่ได้"}

    return _json(await asyncio.to_thread(read))


@app.get("/ceremony-control")
async def ceremony_page() -> Response:
    """The Ceremony page. Not on this machine (yet) = 404, never a crash of the listener."""
    if not CEREMONY_PAGE.is_file():
        return Response("ไม่พบหน้าคุมพิธี (client/ceremony-control.html)", status_code=404,
                        media_type="text/plain; charset=utf-8", headers=_NO_CACHE)
    return FileResponse(CEREMONY_PAGE, headers=_NO_CACHE)


def _drive_block(doc: dict) -> None:
    """`drive` for the cards' "บังคับเอง" ({available, suggest, why_th, active, url}, app/event_drive.state_block):
    the ONE place both /event/state and /ceremony/state get it (the ceremony's card page polls the latter), so the
    two cannot drift. Off (the default) = no key. Never in the poll's way."""
    if not settings.event_drive_console:
        return
    try:
        from app import event_drive

        doc["drive"] = event_drive.state_block()
    except Exception:                                    # noqa: BLE001 -- the walk's poll comes first
        logger.exception("staff page: the hand drive's block")


def _lights_block(doc: dict) -> None:
    """`lights` for both pages (owner 26 Nov ~10:50 "ไฟล็อบบี้ชั้น 1 ดับ ไม่เห็นบอกสถานะเลย"; event_tour.lights_status): what
    the lobby's switches last read back, read-only, refreshed in the background. No CEREMONY_LIGHTS = no key. Never in
    the poll's way."""
    try:
        from app import event_tour

        lights = event_tour.lights_status()
    except Exception:                                    # noqa: BLE001 -- the walk's poll comes first
        logger.exception("staff page: the lights' state")
        return
    if lights is not None:
        doc["lights"] = lights


def _screen_block(doc: dict, debut: bool) -> None:
    """`screen_link` for both pages (owner 26 Nov ~11:00 "สถานะการเชื่อมจอด้วย ไม่งั้นเราจะรู้ได้ยังไง"): whether a big screen
    is connected NOW -- a /ws/mirror page that said hello (face_mirror.screen_kinds), how many, how many play the sound
    aloud (None = not said), only phone-like ones (ceremony_reveal._screens, condo-voice-75's rule). NOT `screen.open`:
    that is only the robot having asked the room PC's agent to open its window. `debut` (/ceremony/state): can card 1's
    reveal play now (ceremony_reveal.ready, its Thai). Never in the poll's way."""
    try:
        from app import ceremony_reveal

        count, aloud, small_only = ceremony_reveal._screens()
        block = {"connected": count > 0, "count": count, "aloud": aloud, "small_only": small_only}
        try:
            from app import room_screens

            # the page's "เปิดจอใหญ่" (owner 26 Nov ~16:30 "อันนี้จะต้องเปิดยังไง"): shown only when this server can ask a room
            # PC's agent at all -- an older server has no such field, and its page shows no button to a 404
            block["can_open"] = bool(room_screens.offered())
            # the page shows its button only with this too (owner "ห้ามเปิดจอใหญ่": off by default)
            block["staff_open"] = bool(settings.staff_open_big_screen)
        except Exception:                                # noqa: BLE001 -- no button, the rest of the block stands
            logger.exception("staff page: can the big screen be opened")
        try:
            from app import face_mirror

            # "เสียงออกจอใหญ่" (owner 30 Nov ~15:40): her voice aloud on the big screen too, or the robot only
            block["hall_voice"] = bool(face_mirror.hall_voice())
            # the robot's own speaker silent right now (owner 30 Nov ~16:05 "ให้เสียงหุ่นปิดไปด้วย"; aa ok'd this line)
            block["robot_silent"] = bool(face_mirror.robot_silent())
        except Exception:                                # noqa: BLE001 -- no switch shown, the rest of the block stands
            logger.exception("staff page: the hall voice switch")
        try:
            from app import hall_music

            # the music under the logo (owner 30 Nov ~21:15): the server's word and what the hall page says it does
            block["hall_music"] = hall_music.state()
        except Exception:                                # noqa: BLE001 -- no button, the rest of the block stands
            logger.exception("staff page: the hall music")
        try:
            from app import room_screens

            # "เสียงจอใหญ่ − / +" (owner 1 Dec ~07:50 "ทั้งหมดของจอใหญ่ทีเดียว"): shown with a hall laptop in the table; its level
            # as the laptop last said it (None = not asked yet -- never asked on a poll: each ask runs a PowerShell there)
            block["hall_volume"] = {"can": bool(room_screens.offered()), "last": room_screens.volume_state()}
        except Exception:                                # noqa: BLE001 -- no buttons, the rest of the block stands
            logger.exception("staff page: the hall volume")
        try:
            from app import hall_clips

            # the big screen's clip buttons (owner 1 Dec ~09:55): the laptop's list, asked again in the background when old
            hall_clips.refresh_soon()
            block["hall_clips"] = hall_clips.state()
        except Exception:                                # noqa: BLE001 -- no buttons, the rest of the block stands
            logger.exception("staff page: the hall clips")
        if debut:
            # the order's own reading (event_tour.ceremony_context: in a thread, 3 s TTL) -- ready() itself parses the
            # assets index on every call (review 26 Nov: ~11 ms a poll on the loop, per phone); none yet = no line
            from app import event_tour

            reveal = (event_tour._CONTEXT.get("value") or {}).get("reveal")
            if reveal is not None:
                ok, code = reveal
                block["debut"] = {"ok": bool(ok), "code": code, "why_th": ceremony_reveal.why_th(code) or None}
        doc["screen_link"] = block
    except Exception:                                    # noqa: BLE001 -- the walk's poll comes first
        logger.exception("staff page: the big screen's link")


@app.get("/event/state")
async def state() -> JSONResponse:
    event_walk.heartbeat()
    doc = event_host.snapshot()
    doc["server_time"] = time.time()
    if settings.face_approach:
        # Walking up to scanned guests (app/face_approach.py): its switch is
        # staff's, here. Off = the state this page always had.
        from app import face_approach

        doc["approach"] = face_approach.snapshot()
    # No cues, no running order since 9 Nov: they are the Ceremony page's (/ceremony/state).
    _drive_block(doc)
    _lights_block(doc)
    _screen_block(doc, debut=False)
    return _json(doc)


@app.get("/ceremony/state")
async def ceremony_state(request: Request = None) -> JSONResponse:   # (None: called in-process)
    """What the Ceremony page shows: the heartbeat first (the walk's dead man's switch is the
    same for both pages), the pieces both pages share (the walk, the films, the big screen, the
    spots, the modes -- event_host.shared_snapshot), then the cues and the running order.
    `?watch=1`: a reader with no stop button (scripts/ceremony_watch.py) -- no heartbeat (review 27 Nov evening: the PC's
    watcher alone kept a roaming walk alive after every staff phone had gone)."""
    if request is None or request.query_params.get("watch") != "1":
        event_walk.heartbeat()
    doc = event_host.shared_snapshot()
    # the server's clock, beside the order: its live window's end (`order.live.until`) is
    # counted down on the phone without the order changing every second (it is rebuilt
    # only when it changes -- a row replaced under a finger misses its tap)
    doc["server_time"] = time.time()
    # The ceremony's cues (app/event_cues.py): approved script text and what the
    # last press did -- never a guest's words. After the heartbeat, and never in
    # its way: a script that cannot be read is an empty list, not a dead poll.
    try:
        from app import event_cues

        doc["cues"] = await event_cues.snapshot()
    except Exception:                                    # noqa: BLE001 -- the walk's poll comes first
        logger.exception("ceremony staff page: the cue list")
        doc["cues"] = {"cues": [], "call": False, "host_th": None}
    # The ceremony's running order (app/event_order.py): the script's scenes as steps
    # staff press one by one. None = the script has no order. Never in the poll's way.
    try:
        from app import event_order

        doc["order"] = await event_order.snapshot()
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony staff page: the running order")
        doc["order"] = None
    # "เพิ่งพูด" (owner 29 Nov 2026, the iPad cards: "ให้มันบอกด้วยว่าบทนี้หุ่นพึ่งพูดไป"): the line of hers the room heard
    # last -- its id, its place in the order and its APPROVED text, never a word anybody said. The one source of it
    # (app/event_cues.py `just_said`); /ceremony/prompter/state carries the same. None = nothing said yet.
    from app import event_cues as _cues

    doc["just_said"] = _cues.just_said()
    # The iPad view's plain box names (owner 29 Nov 2026: "คนทั่วไปไม่รู้ฉากหรอกว่าอยู่ไหน ... รู้เลยว่าช่องนี้คืออะไร";
    # app/ceremony_ipad.py): asked only by that view (?ipad=1) -- every other reader gets what it always got.
    if request is not None and request.query_params.get("ipad") == "1":
        from app import ceremony_ipad

        doc["ipad_labels"] = ceremony_ipad.labels()
        # Khun Miki's English line before each line of hers, its words to listen for [highlighted] (owner 30 Nov 2026)
        doc["ipad_host"] = ceremony_ipad.host_lines()
    # "ตอบสด" (app/ceremony.py): open or not, until when, whether it may open now and why not, how the
    # last one ended. Never in the poll's way: unreadable = no key (the page then shows no button).
    try:
        from app import ceremony

        doc["adhoc"] = ceremony.adhoc_snapshot()
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony staff page: ตอบสด")
    # The debut driven by hand (owner 30 Nov, app/ceremony_hand_lines.py): the boxes, whether one may start now and why
    # not. CEREMONY_HAND_LINES off = no key (the page as it was). Never in the poll's way.
    if settings.ceremony_hand_lines:
        try:
            from app import ceremony_hand_lines

            doc["hand_lines"] = ceremony_hand_lines.state()
        except Exception:                                # noqa: BLE001
            logger.exception("ceremony staff page: the hand-line boxes")
    # "ทั้งพิธีคุยสด" (owner 24 Nov, app/ceremony_follow.py): only with CEREMONY_FOLLOW_HOST on -- off (the default)
    # = no `follow` key, the page as before. Never in the poll's way.
    if settings.ceremony_follow_host:
        try:
            from app import ceremony_follow

            doc["follow"] = ceremony_follow.snapshot()
        except Exception:                                # noqa: BLE001
            logger.exception("ceremony staff page: follow mode")
    # Which mic Android is reading (MIC_CARD_STATUS, log review 28 Nov, app/mic_card.py): `mic` {mic: collar|array|unknown,
    # card, text_th, warn}, shown beside card 2. Off (the default) = no key, the page as before. A few /proc reads,
    # cached 3 s; never in the poll's way.
    if settings.mic_card_status:
        try:
            from app import mic_card

            s = mic_card.status()
            doc["mic"] = {k: s[k] for k in ("mic", "card", "text_th", "warn")}
        except Exception:                                # noqa: BLE001
            logger.exception("ceremony staff page: the mic card")
    # The ceremony through an outage (CEREMONY_OFFLINE_KEEP, app/ceremony_offline.py): `offline.on` while
    # the call is on the offline voice, with `text_th` for the phone ("เน็ตหลุด — โหมดกดเองยังใช้ได้") and
    # `back_th` for the way back. Off (the default) = no `offline` key, the page as before. Never in the
    # poll's way.
    if settings.ceremony_offline_keep:
        try:
            from app import ceremony_offline

            doc["offline"] = ceremony_offline.snapshot()
        except Exception:                                # noqa: BLE001
            logger.exception("ceremony staff page: the offline voice")
    # The lobby curtains' buttons (owner 26 Nov ~17:51): only where both can be sent; the last command (RF says nothing back)
    try:
        from app import event_tour

        curtains = event_tour.curtains_status()
        if curtains is not None:
            doc["curtains"] = curtains
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony staff page: the curtains")
    # Card 4's line (owner 26 Nov ~16:40, app/globe_clip.py card_view): what the globe laptop shows now. Not set up = no
    # `globe` key. Never in the poll's way (the laptop is asked in the background).
    try:
        from app import globe_clip

        globe = globe_clip.card_view()
        if globe is not None:
            doc["globe"] = globe
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony staff page: the globe's clip")
    # The venue's lights and curtains the robot drives (app/venue_devices.py): only when this
    # machine drives one -- off (the default) = no `venue` key, the page as before.
    try:
        from app import venue_devices

        venue = venue_devices.snapshot()
        if venue is not None:
            doc["venue"] = venue
    except Exception:                                    # noqa: BLE001 -- never the poll's end
        logger.exception("ceremony staff page: the venue devices")
    _drive_block(doc)
    _lights_block(doc)
    _screen_block(doc, debut=True)
    # "เริ่มต้นใหม่"'s to-do lines, read again on every poll after the press (review 27 Nov: built once at the press, "กลับแท่น",
    # the app and the big screen stayed listed after staff had done them). Never in the poll's way.
    try:
        from app import ceremony_restart

        at = ceremony_restart.LAST.get("at")
        if at is not None and time.time() - at > ceremony_restart.LAST_KEEP_S:
            ceremony_restart.LAST["at"] = at = None       # (long past: no page still shows its lines -- not read for ever)
        if at is not None:
            doc["restart"] = {"at": at, "todo_th": ceremony_restart.todo_th(doc)}
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony staff page: the restart's to-do lines")
    return _json(doc)


def _back_to_script(why: str = "script"):
    """`async with _back_to_script() as closed:` around a press of the ceremony's script: "ตอบสด" closes FIRST
    (owner 23 Nov -- pressing the next line is going back to the script), before anything of the press
    is read or awaited, and stays shut until the press has answered (app/ceremony.py `script_press`: a
    tap from another phone in the press's awaits is refused "busy"). Left open, a line pressed under it
    is answered twice: her live answer to the host's "Emma ..." and then the line (its press waits for
    her answer to end, event_cues `_until_quiet`); a walk or a gesture under it has her answering while
    she moves. Closed whatever the press then does -- refused or not, the host is back on the script.
    Every POST /ceremony/* but "ตอบสด" itself, a skip and the venue card goes through it
    (tests/test_ceremony_adhoc.py walks the routes) -- and "เริ่มต้นใหม่" only once it is not refused (a stray tap while
    she walks must change nothing on the hall screen: /ceremony/restart). `closed` True = a window was open (the answer says
    so)."""
    from app import ceremony

    return ceremony.script_press(why)


def _closed_first(doc: dict, closed: bool) -> dict:
    """The press's own answer, plus `adhoc_closed` when it closed "ตอบสด" (the phone says so)."""
    return {**doc, "adhoc_closed": True} if closed and isinstance(doc, dict) else doc


@app.post("/ceremony/adhoc")
async def adhoc(request: Request) -> JSONResponse:
    """"ตอบสด" (owner 23 Nov: the host may go off-script): {open: true} opens her live window with the
    server's own brief, {open: false} is "กลับเข้าบท". The phone sends the action its button showed --
    never a toggle (a double tap, a second phone, an answer that never came: nothing flips back) and
    never words. One tap on the page: it moves nothing and says nothing by itself, and closing must
    always be possible (the page's `whyTwoTaps` keeps two taps for a walk, the hand-over, a light).
    The answer carries `adhoc` (the page's state, as GET /ceremony/state has it)."""
    from app import ceremony

    body = await _body(request)
    want = body.get("open")
    if want is not True and want is not False:
        return _json({"ok": False, "error": "bad_request"}, 400)
    if want:
        doc = ceremony.adhoc_open()
    else:
        doc = {"ok": True, "open": False, "closed": ceremony.adhoc_close("staff")}
    return _json({**doc, "adhoc": ceremony.adhoc_snapshot()})


@app.post("/ceremony/follow")
async def follow(request: Request) -> JSONResponse:
    """"ทั้งพิธีคุยสด" (owner 24 Nov, app/ceremony_follow.py): {action: "on"} = card 2's button again (the same start),
    "resume" = after the red stop, "off" = "หยุดโหมดสด / กลับไปกดเอง". The phone sends the action its button showed,
    never words. Ending it must always be possible: "off" is never gated. The answer carries `follow`."""
    if not settings.ceremony_follow_host:
        return _json({"ok": False, "error": "follow_off"}, 404)
    from app import ceremony_follow

    body = await _body(request)
    action = body.get("action")
    if action == "on":
        doc = await ceremony_follow.start(by="page")
    elif action == "resume":
        doc = {"ok": ceremony_follow.resume("page")}
    elif action == "off":
        doc = {"ok": True, "stopped": ceremony_follow.stop("staff")}
    else:
        return _json({"ok": False, "error": "bad_request"}, 400)
    return _json({**doc, "follow": ceremony_follow.snapshot()})


@app.get("/ceremony-prompter")
async def prompter_page() -> Response:
    """Card 2's prompter on the MC's iPad (owner 27 Nov). Not on this machine = 404, never a crash of the listener."""
    if not PROMPTER_PAGE.is_file():
        return Response("ไม่พบหน้าบอกบท (client/ceremony-prompter.html)", status_code=404,
                        media_type="text/plain; charset=utf-8", headers=_NO_CACHE)
    return FileResponse(PROMPTER_PAGE, headers=_NO_CACHE)


@app.get("/ceremony/prompter/state")
async def prompter_state(request: Request = None) -> JSONResponse:   # (None: called in-process)
    """The prompter's slim state (app/ceremony_prompter.py `view`): NEXT / NOW / THEN / progress / the mode -- the
    script data and the order's marks only, never a word anybody said. NOT the walk's heartbeat (/ceremony/state is):
    the MC's iPad cannot stop anything, and an iPad left on must not keep an unwatched walk going.
    `just_said` always (app/event_cues.py, the cards page's own); `?cards=1` = also `questions`, every question of his as a
    card (owner 29 Nov 2026, the prompter's cards view) -- asked only by that view, the default answer as it was."""
    from app import ceremony_prompter

    try:
        doc = ceremony_prompter.view(cards=request is not None and request.query_params.get("cards") == "1")
    except Exception:                                    # noqa: BLE001 -- the page says "unreadable", the listener stays
        logger.exception("ceremony prompter: its state")
        doc = {"ok": False, "error": "unreadable", "server_time": time.time()}
    return _json(doc)


@app.post("/ceremony/prompter/mode")
async def prompter_mode(request: Request) -> JSONResponse:
    """"ตามบท" on or off ({on: true|false}, the action the prompter's two-tap switch showed -- never a toggle): no
    deploy, no restart (app/ceremony_prompter.py `set_mode`). Not a press of the script: the window stays as it is.
    No card 2 on this machine = 404."""
    if not settings.ceremony_follow_host:
        return _json({"ok": False, "error": "follow_off"}, 404)
    from app import ceremony_prompter

    body = await _body(request)
    want = body.get("on")
    if want is not True and want is not False:
        return _json({"ok": False, "error": "bad_request"}, 400)
    doc = ceremony_prompter.set_mode(want, by="page")
    return _json({**doc, "mode": ceremony_prompter.mode_view()})


@app.post("/ceremony/cue")
async def cue(request: Request) -> JSONResponse:
    """A line of the ceremony script, by its id in the script file -- never words:
    the `show_unit(room)` rule. Approved lines only (event_cues refuses the rest), and only
    with the Emma Ceremony app on the robot (the order's rule: a ceremony line said into the
    Event app's day is the mix the owner asked to keep apart)."""
    from app import ceremony, event_cues

    async with _back_to_script() as closed:
        body = await _body(request)
        if not ceremony.on():
            return _json(_closed_first(ceremony.refusal(), closed))
        return _json(_closed_first(await event_cues.play(str(body.get("id") or "")[:64], by="staff"), closed))


def _step_of(body: dict) -> tuple[int, int] | None:
    """(n, i) of a step, ints only: a step is named by its place, never by words."""
    n, i = body.get("n"), body.get("i")
    if (isinstance(n, int) and not isinstance(n, bool) and isinstance(i, int) and not isinstance(i, bool)
            and 0 < n < 1000 and 0 <= i < 1000):
        return n, i
    return None


@app.post("/ceremony/order/step")
async def order_step(request: Request) -> JSONResponse:
    """{n, i}; the opening step also {without_screen: true} -- started on purpose without the room screen's
    countdown (the page's own two-tap button, offered only while the screen cannot count down) -- and
    {hand_after_out: true | false}: card 1 out of the box and then the gamepad (true), or the whole automatic card
    (false), chosen at the press (owner 30 Nov "ทั้งสอง การ์ด1 แบบเดิม และจอย"); absent = the event file's default."""
    from app import event_order

    body = await _body(request)
    if _stale(body):
        return _json(STALE_PAGE)
    async with _back_to_script() as closed:
        at = _step_of(body)
        if at is None or body.get("without_screen") not in (None, True, False) or \
                body.get("hand_after_out") not in (None, True, False):
            return _json(_closed_first({"ok": False, "error": "bad_request"}, closed), 400)
        return _json(_closed_first(await event_order.press(*at, without_screen=body.get("without_screen") is True,
                                                           hand_after_out=body.get("hand_after_out")),
                                   closed))


@app.post("/ceremony/order/opening-hand")
async def order_opening_hand(request: Request) -> JSONResponse:
    """{n, i, k}: step k of the ceremony's opening that its card did not get to, by hand (app/event_order.py
    `opening_hand`) -- a walk to its spot or a handshake, named by its place in the card, never words."""
    from app import event_order

    body = await _body(request)
    if _stale(body):
        return _json(STALE_PAGE)
    async with _back_to_script() as closed:
        at, k = _step_of(body), body.get("k")
        if at is None or not isinstance(k, int) or isinstance(k, bool) or not 0 <= k < 50:
            return _json(_closed_first({"ok": False, "error": "bad_request"}, closed), 400)
        return _json(_closed_first(await event_order.opening_hand(*at, k), closed))


@app.post("/ceremony/order/next")
async def order_next(request: Request) -> JSONResponse:
    """{} = the next step, whatever it is now; {n, i} = the step the phone's button
    showed -- if the order moved since (another phone, a skip, a restart), nothing runs
    and the answer is `stale` with the real next."""
    from app import event_order

    body = await _body(request)
    if _stale(body):
        return _json(STALE_PAGE)
    async with _back_to_script() as closed:
        expect = None
        if "n" in body or "i" in body:
            expect = _step_of(body)
            if expect is None:
                return _json(_closed_first({"ok": False, "error": "bad_request"}, closed), 400)
        return _json(_closed_first(await event_order.next(expect), closed))


@app.post("/ceremony/order/skip")
async def order_skip(request: Request) -> JSONResponse:
    """A step marked skipped: nothing of it runs, so "ตอบสด" stays open (staff may skip the lines the host
    ad-libbed past while he is still talking)."""
    from app import event_order

    body = await _body(request)
    if _stale(body):
        return _json(STALE_PAGE)
    at = _step_of(body)
    if at is None:
        return _json({"ok": False, "error": "bad_request"}, 400)
    return _json(await event_order.skip(*at))


@app.post("/ceremony/order/reset")
async def order_reset(request: Request) -> JSONResponse:
    """The old "เริ่มลำดับใหม่ตั้งแต่ขั้นแรก" (the order only). Review 27 Nov evening: two stray taps mid-card-2 cleared every
    mark under a running card 2 -- the iPad's NEXT jumped back to Q1 and, in "ตามบท", his real next question was held.
    Now: the restart's own gate (a walk, a line, card 1 running), and with card 2 on it says to use "เริ่มต้นใหม่"."""
    from app import ceremony_follow, ceremony_restart as restart, event_order

    if _stale(await _body(request)):
        return _json(STALE_PAGE)
    refused = restart.refusal()
    if refused is not None:
        return _json(refused)
    if ceremony_follow.STATE.get("on"):
        return _json({"ok": False, "error": "card2_on",
                      "error_th": "การ์ด 2 ยังเปิดอยู่ — ใช้ปุ่ม \"เริ่มต้นใหม่\" (ปิดการ์ด 2 และล้างทั้งรอบ)"})
    async with _back_to_script("reset") as closed:            # as the order's own live step closes with it
        return _json(_closed_first(event_order.reset_order(), closed))


@app.post("/ceremony/restart")
async def ceremony_restart(request: Request) -> JSONResponse:
    """"เริ่มต้นใหม่" (owner 27 Nov, the first rehearsal: "จะกดซ้อมอีกรอบไม่ได้ แก้ด้วย" / "ให้เอเจนท์ไปทำปุ่ม เริ่มต้นใหม่"):
    a second round of the ceremony -- app/ceremony_restart.py. Bookkeeping only: nothing moves, nothing is switched or
    played. Its gate is asked BEFORE `_back_to_script` (inside it, this press's own script press reads as "a press on its
    way"); nothing is awaited between the two. Refused = nothing touched ("ตอบสด" stays as it is); done = "ตอบสด" closes
    (the host is back on the script, as every press of it). Done = {"ok", "restarted", "at", "reset", "todo_th"}: what staff still do before card 1, from the same
    pieces /ceremony/state shows (the order's card 1, the box's walk health, the app, the big screen's link, the lights)."""
    from app import ceremony_restart as restart, event_order

    if _stale(await _body(request)):
        return _json(STALE_PAGE)
    refused = restart.refusal()
    if refused is not None:
        # refused = nothing touched, "ตอบสด" and the hall screen included (review 27 Nov: through `_back_to_script` a
        # refused restart still closed her live window and took a topic slide off the hall screen)
        return _json(await restart.restart(refused=refused))
    async with _back_to_script("reset") as closed:
        doc = await restart.restart(refused=refused)
        if isinstance(doc, dict) and doc.get("ok"):
            try:
                state = event_host.shared_snapshot()
                state["order"] = await event_order.snapshot()
                _screen_block(state, debut=True)              # (after the order's snapshot: it fills the debut's reading)
                _lights_block(state)
                doc = {**doc, "todo_th": restart.todo_th(state)}
            except Exception:                                 # noqa: BLE001 -- the round is reset; the lines are help
                logger.exception("ceremony restart: what is left to do")
                doc = {**doc, "todo_th": [restart.CARD_ONE_TH]}
        return _json(_closed_first(doc, closed))


@app.post("/ceremony/globe-clip")
async def ceremony_globe_clip(request: Request) -> JSONResponse:
    """The LED globe's clip (owner 26 Nov ~13:20, app/globe_clip.py): {op: ready | black | play | stop | close | status}, and
    {op: loop, name} -- one of the laptop's loop clips, by the id it listed (owner 26 Nov ~21:10). The
    ceremony order's `globe` step calls globe_clip.play() itself (its gates and marks); this is the card's stop, and a
    way to put the picture up or take it down by hand. Never the clip's file or the laptop's address from the page."""
    from app import globe_clip

    body = await _body(request)
    op = str(body.get("op") or "")
    if op == "loop":
        return _json(await globe_clip.loop(str(body.get("name") or "")[:32]))
    fn = {"ready": globe_clip.ready, "black": globe_clip.black, "play": globe_clip.play, "stop": globe_clip.stop,
          "close": globe_clip.close, "status": globe_clip.status}.get(op)
    if fn is None:
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    return _json(await fn())


@app.post("/event/lights")
async def lights_all(request: Request) -> JSONResponse:
    """{want: "on" | "off"}: every lobby switch of CEREMONY_LIGHTS at once (owner 26 Nov ~15:30 "เปิด/ปิดไฟทั้งหมด", after
    "กรณีไม่ตรงเราสามารสั่งมันได้ไหม ... อาจะต้องเปิดก่อนแล้วถึงกดการ์ด 1"). The answer is each switch's own read-back
    (event_tour._switch: on / off / sent / failed) -- `ok` only when every one reads what was asked. Card 1 still turns
    them off by itself (a light already off does not hold it: its Set is the same off)."""
    from app import event_tour

    body = await _body(request)
    want = body.get("want")
    if want not in ("on", "off"):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    if want == "on" and event_tour.active():
        # card 1's dark moment (lights review 26 Nov): a "ปิด" lamp mid-card-1 is the plan, not a fault
        return _json({"ok": False, "error": "card1_running",
                      "error_th": "การ์ด 1 กำลังทำอยู่ — ไฟปิดตามแผน เปิดไฟได้หลังการ์ด 1 จบ (ฉุกเฉิน: กดหยุดสีแดงก่อน)"})
    targets = event_tour.lights_switches()
    if not targets:
        return _json({"ok": False, "error": "no_lights",
                      "error_th": "เครื่องนี้ไม่ได้ตั้งไฟล็อบบี้ (CEREMONY_LIGHTS) — เปิด/ปิดจากแอป Shelly"})
    results = await event_tour._lights("staff_" + want, want == "on", targets)
    names = event_tour.lights_names()
    rows = [{"name_th": names.get((r.get("ip"), r.get("ch"))) or "%s ช่อง %s" % (r.get("ip"), r.get("ch")),
             "state": r.get("state")} for r in results]
    done = sum(1 for r in results if r.get("state") == want)
    out = {"ok": bool(results) and done == len(targets), "want": want, "done": done, "of": len(targets), "switches": rows}
    if not out["ok"]:
        miss = [r["name_th"] for r in rows if r["state"] != want] or ["ทุกดวง"]
        out.update(error="not_all", error_th="%s ไม่ยืนยันว่า%sแล้ว — ดูที่ไฟ / แอป Shelly"
                   % (", ".join(miss), "เปิด" if want == "on" else "ปิด"))
    return _json(out)


@app.post("/event/hall-voice")
async def hall_voice(request: Request) -> JSONResponse:
    """{on: true | false}: Emma's voice aloud on the hall's big screen too, or on the robot's speaker only (owner 30 Nov
    ~15:40, after the first show: "เพิ่มปุ๋มสำหรับให้เสียงออกจอใหญ่ได้ไหม เพราะรอบแรกที่โชว์ไปเสียงหุ่นเบา") -- face_mirror.
    set_hall_voice: in memory, a restart is CEREMONY_VOICE_ON_ROBOT again. Nothing moves: one tap, any time."""
    from app import face_mirror

    body = await _body(request)
    on = body.get("on")
    if not isinstance(on, bool):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    return _json({"ok": True, "hall_voice": face_mirror.set_hall_voice(on)})


@app.post("/event/hall-clip")
async def hall_clip(request: Request) -> JSONResponse:
    """{mode: "logo" | "clip" | "all" | "default", clip?: id}: what the big screen shows at rest (owner 1 Dec ~09:55, its clip
    buttons; app/hall_clips.py) -- muted, the logo's music plays on. One tap, nothing moves."""
    from app import hall_clips

    body = await _body(request)
    mode, clip = body.get("mode"), body.get("clip")
    if mode not in hall_clips.MODES or (clip is not None and not isinstance(clip, str)):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    if mode in ("clip", "all"):
        await hall_clips.refresh()                       # (the laptop's list now: a clip put in its folder a minute ago)
    result = hall_clips.choose(mode, clip)
    if result.get("ok") and mode != "default":
        # a press is "this on the big screen now": the show at rest as "ขึ้นโลโก้" puts it (a story or a slide down), and the
        # logo's music with it (hall_music's guard: never over the walk's music, the globe's sound or the debut)
        from app import face_mirror, hall_music

        face_mirror.logo()
        hall_music.turn(True, "clip")
        result.update(hall_clips.state())
    if not result.get("ok"):
        result["error_th"] = {
            "no_laptop": "หุ่นไม่รู้จักโน้ตบุ๊กจอใหญ่ (HALL_FILMS_SCREEN / ตารางจอ)",
            "unknown_clip": "โน้ตบุ๊กจอใหญ่ไม่มีคลิปนี้แล้ว (ไฟล์ถูกย้าย/เปลี่ยนชื่อ?) — รีเฟรชหน้าคุม",
            "no_clips": "โน้ตบุ๊กจอใหญ่ยังไม่มีคลิป — ต้องลงโปรแกรมชุดใหม่ หรือวางวิดีโอในโฟลเดอร์คลิปบนเดสก์ท็อป",
        }.get(str(result.get("error")), "สั่งไม่ได้: " + str(result.get("error")))
    return _json(result)


@app.post("/event/hall-volume")
async def hall_volume(request: Request) -> JSONResponse:
    """{step: "up" | "down"}: the hall laptop's master volume one step -- every sound out of the hall's speakers at once
    (owner 1 Dec ~07:50, asked which sounds "เสียงจอใหญ่ − / +" moves: "ทั้งหมดของจอใหญ่ทีเดียว"; app/room_screens.volume ->
    its agent's master-volume action, room_screens.VOLUME). `volume` = the level the laptop says it is at now
    (0-100)."""
    from app import room_screens

    body = await _body(request)
    step = body.get("step")
    if step not in ("up", "down"):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    result = await room_screens.volume(step)
    if not result.get("ok"):
        code = str(result.get("error") or "error")
        result["error_th"] = BIG_SCREEN_TH.get(code) or (
            "เครื่องจอใหญ่ยังไม่มีคำสั่งปรับเสียง — ต้องลงโปรแกรมชุดใหม่บนโน้ตบุ๊กจอใหญ่" if "not enabled" in code or "unknown" in code
            else "เครื่องจอใหญ่ตอบว่า: " + code)
    return _json(result)


@app.post("/event/hall-music")
async def hall_music_switch(request: Request) -> JSONResponse:
    """{on: true | false}: the music under the logo on the big screen (owner 30 Nov ~21:15 "...หรือเพิ่มปุ่มเปิดปิดเพลงมา",
    app/hall_music.py). On = the hall page plays it while its logo is up; Emma starting stops it again. One tap, nothing
    moves. `hall_music` = the server's word and what the hall page says it does.
    {volume: "up" | "down"} (owner 30 Nov ~23:20 "เพลงที่เปิดพร้อมโลโก้สามารถเพิ่มลดเสียงได้ไหม"): one step louder / softer,
    playing or not (hall_music.volume)."""
    from app import hall_music

    body = await _body(request)
    if "volume" in body:
        step = {"up": 1, "down": -1}.get(body.get("volume"))
        if step is None:
            return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
        hall_music.volume(step)
        return _json({"ok": True, "hall_music": hall_music.state()})
    on = body.get("on")
    if not isinstance(on, bool):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    if not hall_music.turn(on, "staff"):
        return _json({"ok": False, "error": "no_laptop", "hall_music": hall_music.state(),
                      "error_th": "หุ่นไม่รู้จักโน้ตบุ๊กจอใหญ่ (HALL_FILMS_SCREEN / ตารางจอ) — เปิดเพลงไม่ได้"})
    return _json({"ok": True, "hall_music": hall_music.state()})


@app.post("/ceremony/hand-line")
async def hand_line(request: Request) -> JSONResponse:
    """{id}: one of the debut's boxes (app/ceremony_hand_lines.py, owner 30 Nov ~17:50: the gamepad drives, staff press
    "greet" on arrival) -- her recorded line with the scene's hand where she stands. Only an id from the scene's own
    list; the words and takes are the scene's. One tap: nothing walks. A press of the script: "ตอบสด" closes first
    (`_back_to_script` -- left open, she would answer the host and then say the line, the hand under her answer).
    CEREMONY_HAND_LINES off = refused by the press itself (`off`)."""
    from app import ceremony_hand_lines

    body = await _body(request)
    async with _back_to_script() as closed:
        box = body.get("id")
        if not isinstance(box, str) or not box or len(box) > 48:
            return _json(_closed_first({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"},
                                       closed), 400)
        return _json(_closed_first(await ceremony_hand_lines.press(box), closed))


@app.post("/event/curtains")
async def curtains_all(request: Request) -> JSONResponse:
    """{want: "open" | "close"}: both lobby curtains (owner 26 Nov ~17:51 "อยากได้ปุ่มเปิด/ปิดม่านบนหน้าคุมด้วย") --
    event_tour.curtains_now. Open is refused while card 1 runs (its curtain closing / dark moment), as the lights' on."""
    from app import event_tour

    body = await _body(request)
    want = body.get("want")
    if want not in ("open", "close"):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    if want == "open" and event_tour.active():
        return _json({"ok": False, "error": "card1_running",
                      "error_th": "การ์ด 1 กำลังทำอยู่ — ม่านปิดตามแผน เปิดม่านได้หลังการ์ด 1 จบ (ฉุกเฉิน: กดหยุดสีแดงก่อน)"})
    if not event_tour.curtains_ready():
        return _json({"ok": False, "error": "no_curtains",
                      "error_th": "เครื่องนี้ยังสั่งม่านไม่ได้ (กล่อง Broadlink / รหัสม่าน) — ใช้แอป Broadlink"})
    out = await event_tour.curtains_now(want, by="staff")
    if not out["ok"]:
        bad = [r["name_th"] + ": " + (r.get("error_th") or str(r.get("hardware"))) for r in out["curtains"]
               if r.get("hardware") not in ("sent", "ok", "unknown", "mock")]
        out["error_th"] = " · ".join(bad) or "สั่งม่านไม่ได้"
    return _json(out)


#: What the room PC's agent said, for the staff page (room_screens / event_host.big_screen errors)
BIG_SCREEN_TH = {
    "unreachable": "ติดต่อเครื่องจอใหญ่ไม่ได้ — เครื่องปิด/ไม่ได้ต่อ Wi-Fi วงเดียวกับหุ่น หรือโปรแกรม Emma Room Agent ไม่ได้รันบนเครื่องนั้น",
    "no_route": "หุ่นหาเส้นทางไปเครื่องจอใหญ่ไม่ได้ — หุ่นกับเครื่องจออยู่คนละวง Wi-Fi?",
    "which_screen": "ไม่รู้ว่าจะเปิดจอไหน — ตารางจอ (room-screens.json) บนหุ่นว่างหรือมีหลายจอ",
    "unknown_screen": "ไม่มีจอชื่อนี้ในตารางจอบนหุ่น",
    "bad_screen": "รีเฟรชหน้าคุมแล้วกดใหม่",
}


@app.post("/event/big-screen")
async def big_screen_open(request: Request) -> JSONResponse:
    """{want: "open"}: the page's "เปิดจอใหญ่" (owner 26 Nov ~16:30, the big screen's row red "ไม่ได้เชื่อม": "อันนี้จะต้อง
    เปิดยังไง"). The one way a scene's `tv` and the order's screen step take (event_host.big_screen -> room_screens: the room
    PC's agent opens its kiosk on /mirror). Open only: closing it from a phone in the middle of the day is not asked for.
    `ok` = the agent said it opened its window -- the page connecting is the screen row turning green, not this."""
    body = await _body(request)
    want = body.get("want")
    if want not in ("open", "close", "logo"):
        return _json({"ok": False, "error": "bad_screen", "error_th": BIG_SCREEN_TH["bad_screen"]}, 400)
    if want == "logo":
        # (owner 26 Nov ~18:45 "เปิดโลโก้"): whatever slide is up comes down, the show's own logo loop stays -- the way card 3
        # takes card 2's slide down (event_host.go_spot). Nothing opened, nothing closed.
        from app import face_mirror

        # (face_mirror.logo, owner ~19:30 "พอกดขึ้นโลโก้ไม่มี": taking the slide down left the ceremony's dark stage -- black)
        face_mirror.logo()
        from app import hall_music

        hall_music.turn(True, "logo")          # (owner 30 Nov ~21:15: "เวลาเปิดโลโก้ให้เปิดเพลง" -- Emma starting stops it)
        if not face_mirror.hall_up():
            # (review 27 Nov evening: it always said "จอใหญ่กลับเป็นโลโก้แล้ว", a screen connected or not)
            return _json({"ok": False, "want": "logo", "error": "no_hall_page",
                          "error_th": "ไม่มีจอใหญ่เชื่อมอยู่ — ยังไม่มีจอไหนได้รับโลโก้"})
        return _json({"ok": True, "want": "logo"})
    if want == "close":
        # (owner "คืนหน้า"): the Emma page off that laptop, its desktop back -- never refused by STAFF_OPEN_BIG_SCREEN
        result = await event_host.big_screen("close", by="staff")
        if not result.get("ok"):
            code = str(result.get("error") or "error")
            result["error_th"] = BIG_SCREEN_TH.get(code) or ("เครื่องจอใหญ่ตอบว่า: " + code)
        return _json(result)
    if not settings.staff_open_big_screen:
        return _json({"ok": False, "error": "not_allowed",
                      "error_th": "ปิดการเปิดจอใหญ่จากหน้านี้ไว้ (STAFF_OPEN_BIG_SCREEN) — เปิดหน้า /mirror ที่เครื่องจอเอง"})
    from app import room_screens

    try:
        from app import ceremony_reveal

        connected = ceremony_reveal._screens()[0] > 0
    except Exception:                                    # noqa: BLE001 -- unknown: the usual road
        connected = True
    if room_screens.state().get("open") and not connected:
        # the robot opened it earlier and the page dropped since: event_host.big_screen would answer "ok" without asking
        # the agent (review 26 Nov) -- staff pressed because nothing is up, so ask it again
        result = await room_screens.open_screen((event_host.load() or {}).get("screen"), by="staff")
        result = {"ok": bool(result.get("ok")), **({} if result.get("ok") else {"error": result.get("error") or "error"})}
    else:
        result = await event_host.big_screen("open", by="staff")
    if not result.get("ok"):
        code = str(result.get("error") or "error")
        result["error_th"] = BIG_SCREEN_TH.get(code) or ("เครื่องจอใหญ่ตอบว่า: " + code)
    else:
        from app import hall_music

        # (owner 30 Nov ~21:15 "ตอนเราเชื่อมจอเวลาเปิดโลโก้ให้เปิดเพลง": the press, never a page reconnecting -- a robot
        # server restart or a long Wi-Fi drop of the laptop must not bring it back after Emma started; review 22:45)
        hall_music.turn(True, "open")
    return _json(result)


@app.post("/ceremony/device")
async def venue_device(request: Request) -> JSONResponse:
    """The "ไฟ/ม่าน" card: one command to a venue device, by its id and an action id -- never words.
    Not the ceremony app's alone: rehearsing the lights, or bringing them back after the ceremony, is
    staff's at any time. The answer is app/venue_devices.run's own: `hardware` says how far it got
    ("sent" is not "the lights are off"). Not a press of the script: "ตอบสด" stays as it is."""
    from app import venue_devices

    body = await _body(request)
    device, action = body.get("device"), body.get("action")
    if not isinstance(device, str) or not isinstance(action, str):
        return _json({"ok": False, "error": "bad_request"}, 400)
    return _json(await venue_devices.run(device[:32], action[:16], by="staff_card"))


def _ceremony_on() -> bool:
    """The Emma Ceremony app is on the robot: the Event page's presses that drive her are
    refused (owner 9 Nov, "ไม่งั้นจะปนกัน")."""
    return bool(event_host.ceremony_now())


@app.post("/event/approach")
async def approach(request: Request) -> JSONResponse:
    from app import face_approach

    body = await _body(request)
    on = body.get("on") is True
    if on and _ceremony_on():
        return _json(event_host.ceremony_refusal())      # off is never refused
    from app import event_tour

    if on and event_tour.active():
        # card 1's tour walks and shakes hands by itself (owner 23 Nov): a walk up to somebody between its legs
        # would be a second driver, and turns the head the tour holds still
        return _json({"ok": False, "error": "tour",
                      "error_th": "การ์ด 1 กำลังทำต่อเนื่องอยู่ — เปิดเดินเข้าทักได้หลังการ์ดจบ หรือกดหยุดสีแดงก่อน"})
    # `arm`, not `set_enabled`: with FACE_APPROACH_RETURN on, switching on also takes her post (owner 3 Dec 2026)
    return _json(await face_approach.arm(on))


@app.post("/event/approach/corner")
async def approach_corner(request: Request) -> JSONResponse:
    from app import face_approach

    body = await _body(request)
    return _json(await face_approach.add_corner(clear=body.get("clear") is True))


@app.post("/event/clip")
async def clip(request: Request) -> JSONResponse:
    """The event's film on the big screen, by its id in the event file, or off."""
    from app import event_clips

    body = await _body(request)
    if body.get("action") == "stop":
        return _json({"ok": True, "stopped": await event_clips.stop("staff")})
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())      # the ceremony's films are its order's steps
    return _json(await event_host.play_clip(str(body.get("clip") or ""), by="staff"))


# Every press that walks awaits things before its walk's `start` (the roam's stop, the walk it
# replaces, a pose read): a red stop in that window found no walk to stop, and the walk set out
# after it (review 7 Nov). `event_walk.unless_stopped` stops the walk such a press started.

@app.post("/event/scene")
async def scene(request: Request) -> JSONResponse:
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())
    body = await _body(request)
    stop = body.get("stop")
    seen = event_walk.stops()
    result = await event_host.start_scene(str(body.get("scene") or ""),
                                          stop_index=stop if isinstance(stop, int) else 0,
                                          stops_seen=seen)
    return _json(await event_walk.unless_stopped(seen, result))


@app.post("/event/next")
async def next_stop(request: Request) -> JSONResponse:
    """{at, scene}: the stop (and scene) the page showed as hers -- any other now is refused `stale` (review 27 Nov B1,
    event_host.next_stop). Without them (an older page): as before."""
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())
    body = await _body(request)
    at = body.get("at")
    at = at if isinstance(at, int) and not isinstance(at, bool) else None
    scene = body.get("scene")
    scene = scene[:64] if isinstance(scene, str) and scene else None
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.next_stop(stops_seen=seen, at=at, scene_id=scene)))


@app.post("/event/stop-index")
async def stop_index(request: Request) -> JSONResponse:
    body = await _body(request)
    index = body.get("stop")
    if not isinstance(index, int):
        return _json({"ok": False, "error": "bad_request"}, 400)
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.go_stop(index, stops_seen=seen)))


@app.post("/event/go")
async def go(request: Request) -> JSONResponse:
    if _ceremony_on():
        # event_host.go_spot itself is the ceremony order's walk too: the refusal is the page's
        return _json(event_host.ceremony_refusal())
    body = await _body(request)
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.go_spot(str(body.get("spot") or ""), stops_seen=seen)))


@app.post("/event/say")
async def say(request: Request) -> JSONResponse:
    """The "สั่งเอง" card (owner 14 Nov "ทำแบบ manual"): a scene's line where she stands -- by the
    scene's id, never words. No walk, no gesture, the scene staff chose stays."""
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())
    body = await _body(request)
    return _json(await event_host.manual_say(str(body.get("scene") or "")[:64]))


@app.post("/event/body")
async def body_gesture(request: Request) -> JSONResponse:
    """The card's gestures, by id (event_host.MANUAL_GESTURES, "pageant", "pageant_end"). Bringing
    the hand down is never refused; the rest wait for Emma Event (the ceremony's arm is its order's)."""
    body = await _body(request)
    action = str(body.get("action") or "")[:32]
    if action != "pageant_end" and _ceremony_on():
        return _json(event_host.ceremony_refusal())
    return _json(await event_host.manual_gesture(action))


@app.post("/event/home")
async def home(request: Request) -> JSONResponse:
    """The walk card's "กลับแท่น": back along a walk ahead, else the map's dock walk
    (event_host.go_home) -- the way the button showed when it was confirmed (`way`), or nothing.
    The ceremony's cards page has it too (owner 26 Nov: "ให้แก้ตรงการ์ดมีปุ่มพัก กลับแท่นหรือปุ่มที่จำเป็น"): no
    `ceremony_app` refusal here any more -- with the ceremony app on, event_host.go_home itself lets it go only
    while nothing of the ceremony moves or is about to ("ceremony_busy" otherwise), one rule in one place."""
    body = await _body(request)
    way = body.get("way")
    if way not in ("back", "map"):
        return _json({"ok": False, "error": "bad_request", "error_th": "รีเฟรชหน้าคุมแล้วกดใหม่"}, 400)
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.go_home(stops_seen=seen, way=way)))


@app.post("/event/card2-point")
async def card2_point(request: Request) -> JSONResponse:
    """The ceremony cards bar's "ไปจุดการ์ด 2", beside "กลับแท่น" (owner 30 Nov 2026 ~08:10: "ให้เอเจนท์เพิ่มปุ่มใกล้กลับแท่น
    โดยเป็นปุ่มจุดการ์ด2 ที่จะพูดเผื่อกรณีหุ่นมันหยุดเหมือนเมื่อกี้" -- card 1's walk to guest 1 had stopped by itself mid-way):
    the walk to card 2's spot, nothing said (event_host.go_card2). Its own endpoint, not /event/go {spot}: that one is
    refused `ceremony_app` with the ceremony app on (the Event page's spot list is not the ceremony's), and this walk is
    for the ceremony -- go_card2 lets it go only while nothing of it moves or is about to, as /event/home. A page whose
    last state is older than PRESS_STALE_S is refused (a POST that sat in a stalled Wi-Fi walks her at a moment nobody
    chose: the order presses' rule)."""
    body = await _body(request)
    if _stale(body):
        return _json(STALE_PAGE)
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.go_card2(stops_seen=seen)))


#: The walk stop failed: what the phone says (the arm and the line were still stopped).
STOP_FAILED_TH = "หยุดการเดินไม่สำเร็จ — ถ้าหุ่นยังเคลื่อนที่ กดปุ่มหยุดฉุกเฉิน (E-stop) บนตัวหุ่นทันที"


@app.post("/event/stop")
async def stop() -> JSONResponse:
    """The red button: everything that can move or speak, at once. The walk (and the
    roam and walking up to guests: event_host.stop), the ARM (review 7 Nov: a wave or
    one of the order's handshakes went on after this button -- robot_body.staff_stop,
    a body stop on every face socket; the app then latches arm and walking 60 s) and a
    ceremony line being said (event_cues.cut). Concurrently, and each whatever the
    others do: the arm stop goes out even when the walk stop raises.

    Her live window (the order's live step, or the ceremony page's "ตอบสด") closes too, and the
    order learns of the stop first and synchronously (`event_order.staff_stopped`): a press still
    reading its readiness runs nothing after this button (review 7 Nov).

    {"ok", "stopped", "body": {"sent", "error_th", "note_th"}, "line_cut": bool,
     "live_closed": bool}."""
    from app import ceremony, event_cues, event_order, robot_body

    drive_stopped = None
    if settings.event_drive_console:
        try:
            from app import event_drive

            # first and synchronously (app/event_drive.py): the press held on a phone is over and the drive's own
            # thread sends the zero now -- the walk's stop below awaits a subprocess, the hand's must not wait for it
            drive_stopped = event_drive.halt("staff")
        except Exception:                                # noqa: BLE001 -- the stops below still go
            logger.exception("event staff page: the hand drive's stop")
            drive_stopped = False
    try:
        live_closed = event_order.staff_stopped()
    except Exception:                                    # noqa: BLE001 -- the stops below still go
        logger.exception("event staff page: the order's stop")
        live_closed = False
    if settings.ceremony_follow_host:
        try:
            from app import ceremony_follow

            ceremony_follow.pause("stop")                # owner 24 Nov: the red stop pauses the live mode until staff resume it
        except Exception:                                # noqa: BLE001 -- the stops below still go
            logger.exception("event staff page: pausing follow mode")
    try:
        # "ตอบสด" is no step of the order (staff_stopped does not see it): closed here, as synchronously,
        # with the reason its page says ("กดหยุดแดง") -- event_host.stop and the cut would close it too,
        # later and as "stop"/"cut"
        live_closed = ceremony.adhoc_close("staff_stopped") or live_closed
    except Exception:                                    # noqa: BLE001 -- the stops below still go
        logger.exception("event staff page: closing ตอบสด")

    async def walk() -> dict:
        return await event_host.stop()

    async def line() -> bool:
        cut = getattr(event_cues, "cut", None)
        return bool(await cut("staff")) if callable(cut) else False

    body_task = asyncio.ensure_future(robot_body.staff_stop())       # first: it is the arm
    walk_r, body_r, line_r = await asyncio.gather(walk(), body_task, line(), return_exceptions=True)
    if isinstance(walk_r, BaseException):
        logger.error("event staff page: the walk stop raised", exc_info=walk_r)
        doc = {"ok": False, "stopped": False, "error": "error", "error_th": STOP_FAILED_TH}
    else:
        doc = dict(walk_r)
    if isinstance(body_r, BaseException):
        logger.error("event staff page: the arm stop raised", exc_info=body_r)
        body_r = {"sent": False, "error_th": robot_body.STAFF_STOP_FAILED_TH % "ผิดพลาด", "note_th": None}
    if isinstance(line_r, BaseException):
        logger.error("event staff page: cutting the line raised", exc_info=line_r)
        line_r = False
    doc.update(body=body_r, line_cut=bool(line_r), live_closed=bool(live_closed))
    if drive_stopped is not None:
        doc["drive_stopped"] = bool(drive_stopped)          # only with EVENT_DRIVE_CONSOLE on: the answer as before
    return _json(doc)


@app.post("/event/box-clear")
async def box_clear() -> JSONResponse:
    """"หุ่นออกจากกล่องแล้ว — ปลดล็อกแขน" (two taps on either page; app/event_box.py): the in-the-box latch lets go. Both
    pages, the ceremony too -- it is what makes the arm hers again after somebody moved her out by hand."""
    return _json(event_host.box_clear())


@app.post("/event/box-arm")
async def box_arm() -> JSONResponse:
    """"หุ่นอยู่ในกล่องแล้ว" (two taps, the Event page): staff say she is in the box -- the one walk out of card 1 is armed
    and the arm latch holds from now (app/event_box.py). Not driving her: allowed from either page."""
    return _json(event_host.box_arm("event_page"))


@app.post("/event/tour-hand")
async def tour_hand(request: Request) -> JSONResponse:
    """{k}: step k of card 1 that its press did not get to, by hand from the Event page (app/event_tour.py
    `event_hand`: the wave and the line, a walk to its spot, a handshake) -- named by its place, never words."""
    from app import event_tour

    if event_host.ceremony_now():
        return _json(event_host.ceremony_refusal())
    body = await _body(request)
    k = body.get("k")
    if not isinstance(k, int) or isinstance(k, bool) or not 0 <= k < 50:
        return _json({"ok": False, "error": "bad_request"}, 400)
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_tour.event_hand(k, stops_seen=seen)))


@app.post("/event/box-finish")
async def box_finish() -> JSONResponse:
    """"เดินออกให้ครบ" (two taps, the Event page): only what is left of a walk out of the box that stopped short. It
    drives her: refused while the ceremony app is on (its page has /ceremony/box-finish)."""
    if event_host.ceremony_now():
        return _json(event_host.ceremony_refusal())
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.box_finish(stops_seen=seen)))


@app.post("/ceremony/box-finish")
async def ceremony_box_finish() -> JSONResponse:
    """The same from the ceremony page: only with the ceremony app on, and the walk is the ceremony's own (a re-dial
    of its call does not stop it: event_tour.hand_walk)."""
    from app import ceremony, event_tour

    async with _back_to_script() as closed:                   # a walk: not with her answering the host
        if not ceremony.on():
            return _json(_closed_first(ceremony.refusal(), closed))
        seen = event_walk.stops()
        result = await event_walk.unless_stopped(seen, await event_host.box_finish(stops_seen=seen))
        run = ((result.get("walk") or {}).get("run") or {}).get("id") if result.get("ok") else None
        if run is not None:
            event_tour.hand_walk(run)
        return _json(_closed_first(result, closed))


@app.post("/ceremony/open-ceremony-app")
async def ceremony_open_app() -> JSONResponse:
    """The cards page's "เปิดแอป Emma Ceremony" (owner 26 Nov ~10:50): Emma Event's face opens Emma Ceremony
    (ceremony.open_ceremony_app). Nothing with the ceremony app already on."""
    from app import ceremony

    if ceremony.on():
        return _json({"ok": False, "error": "already", "error_th": "หุ่นอยู่ในแอป Emma Ceremony แล้ว"})
    return _json(await ceremony.open_ceremony_app())


@app.post("/event/resume")
async def resume() -> JSONResponse:
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())
    # "เดินต่อ" awaits pose reads before its walk's `start`, as every walking press (the comment above /event/scene):
    # a red stop in that window is counted here and the walk is refused or stopped (walking review 29 Nov)
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.resume(stops_seen=seen)))


@app.post("/event/dock-pose")
async def dock_pose() -> JSONResponse:
    return _json(await event_host.dock_pose())


@app.post("/event/dock-relearn")
async def dock_relearn() -> JSONResponse:
    """วัดแท่นใหม่ (owner 19 Nov: the dock is put down again at every setup). It walks: refused
    while the ceremony app is on (event_host.relearn_dock), and a red stop during its checks wins."""
    if _ceremony_on():
        return _json(event_host.ceremony_refusal())
    seen = event_walk.stops()
    return _json(await event_walk.unless_stopped(seen, await event_host.relearn_dock(stops_seen=seen)))


@app.get("/event/ready")
async def ready(request: Request) -> JSONResponse:
    """The morning's GO / NO-GO for the phone, read-only. `?fresh=1` re-reads the files."""
    from app import event_readiness

    try:
        return _json(await event_readiness.check(fresh=request.query_params.get("fresh") == "1"))
    except Exception:                                    # noqa: BLE001 -- a check, never the page's end
        logger.exception("event staff page: the morning check")
        return _json({"go": False, "rows": [{"ok": False, "th": "ตรวจความพร้อม", "detail_th": "ตรวจไม่ได้"}],
                      "at": time.time(), "not_here_th": ""})


@app.post("/event/spot")
async def spot(request: Request) -> JSONResponse:
    body = await _body(request)
    return _json(await event_host.save_spot(str(body.get("spot") or "")))


def _drive_off() -> JSONResponse:
    return _json({"ok": False, "error": "off", "error_th": "ปิดการบังคับเองอยู่ (EVENT_DRIVE_CONSOLE)"}, 404)


@app.get("/event/drive-page")
async def drive_page() -> Response:
    """The hold-to-drive page. Off, or not on this machine = 404 (the listener as before)."""
    if not settings.event_drive_console or not DRIVE_PAGE.is_file():
        return Response("ไม่มีหน้าบังคับเอง (EVENT_DRIVE_CONSOLE)", status_code=404,
                        media_type="text/plain; charset=utf-8", headers=_NO_CACHE)
    return FileResponse(DRIVE_PAGE, headers=_NO_CACHE)


@app.get("/event/drive")
async def drive_state(request: Request) -> JSONResponse:
    """What the drive page shows. A staff page with the red stop on it: its poll is the walk's heartbeat too."""
    if not settings.event_drive_console:
        return _drive_off()
    from app import event_drive

    event_walk.heartbeat()
    return _json(event_drive.view(request.query_params.get("sid")))


@app.post("/event/drive")
async def drive_hold(request: Request) -> JSONResponse:
    """One hold (a finger down). Short POSTs, not a socket: this listener's gate (the cookie, SameSite=Strict, the
    body cap) is an http middleware a WebSocket route would go round; the order of holds is the page's own (each
    waits for the last answer) and `seq`/`press` throw out one that arrives late."""
    if not settings.event_drive_console:
        return _drive_off()
    from app import event_drive

    doc, status = event_drive.hold(await _body(request))
    return _json(doc, status)


@app.post("/event/drive/release")
async def drive_release(request: Request) -> JSONResponse:
    if not settings.event_drive_console:
        return _drive_off()
    from app import event_drive

    doc, status = event_drive.release(await _body(request))
    return _json(doc, status)


def _server_class():
    import uvicorn

    class EventServer(uvicorn.Server):
        # the main server owns SIGINT/SIGTERM (mirror_server's reason)
        def capture_signals(self):
            return contextlib.nullcontext()

    return EventServer


_server = {"obj": None}


async def serve() -> None:
    """The listener, until `stop_server()`. Off without the port or the key."""
    if not settings.event_control_port:
        return
    if not settings.event_control_key:
        logger.error("EVENT_CONTROL_PORT=%s is set but EVENT_CONTROL_KEY is not -- "
                     "the event staff page stays off", settings.event_control_port)
        return
    import uvicorn

    try:
        await event_host.recover_after_restart()
    except Exception:                                    # noqa: BLE001 -- the page matters more
        logger.exception("event staff page: could not look for an interrupted walk")
    config = uvicorn.Config(app, host=settings.event_control_host, port=settings.event_control_port,
                            lifespan="off", log_config=None, access_log=False)
    server = _server_class()(config)
    _server["obj"] = server
    logger.info("event staff pages: http://%s:%s/event-control?key=... and /ceremony-control?key=... (walking %s)",
                settings.event_control_host, settings.event_control_port,
                "on" if settings.event_walk_enabled else "off")
    try:
        await server.serve()
    except (OSError, SystemExit) as exc:
        logger.error("event staff page could not listen on %s:%s (%s)",
                     settings.event_control_host, settings.event_control_port, exc)


def stop_server() -> None:
    server = _server["obj"]
    if server is not None:
        server.should_exit = True
