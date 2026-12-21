"""The room screen's own listener (owner 28 Oct, app/face_mirror.py).

The robot's server stays on 127.0.0.1 (scripts/robot_server.py: the call
socket opens programs, drives the base, hears the room). This is a SECOND,
separate ASGI app on MIRROR_HOST:MIRROR_PORT, plain http (a view-only page
needs no microphone, so no secure origin), and it serves only:

  /mirror               the robot face page (client/voice-preview.html), which
                        reads its path and runs view-only (no mic, no call,
                        every send a no-op)
  /assets/...           the page's static files (story engine, 3D Emma)
  /plan-display-protocol.js, /story-asset/<sha>   what the page loads
  /ws/mirror            app/face_mirror.serve -- read-only

Every request needs MIRROR_TOKEN: `/mirror?token=...` once, which sets an
HttpOnly cookie for the rest (the page's three.js imports and pictures carry
no token). Without MIRROR_TOKEN the listener does not start at all.

`/mirror?ticket=...` is the same door for the screens the robot opens itself
(app/room_screens.py): a one-time ticket, spent on first use and dead after
TICKET_TTL_S, then a redirect to /mirror without it. That URL sits in a
browser's command line on a room PC -- anyone at its Task Manager can read
it -- so it must not be the token.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles

from app import face_mirror
from app.config import settings

logger = logging.getLogger("condo_voice.mirror")

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "client" / "voice-preview.html"
ASSETS = ROOT / "client" / "assets"
PLAN_PROTOCOL = ROOT / "client" / "plan-display-protocol.js"
COOKIE = "emma_mirror"
_NO_CACHE = {"Cache-Control": "no-cache, must-revalidate", "X-Frame-Options": "SAMEORIGIN",
             "X-Content-Type-Options": "nosniff"}


def _token_ok(token: object) -> bool:
    return (bool(settings.mirror_token) and isinstance(token, str)
            and hmac.compare_digest(token.encode("utf-8"), settings.mirror_token.encode("utf-8")))


def _cookie_value() -> str:
    # derived, so the token itself never sits in a cookie
    return hmac.new(settings.mirror_token.encode("utf-8"), b"emma-mirror-v1", hashlib.sha256).hexdigest()


def _cookie_ok(conn) -> bool:
    value = conn.cookies.get(COOKIE) if settings.mirror_token else None
    return bool(value) and hmac.compare_digest(value.encode("utf-8"), _cookie_value().encode("utf-8"))


#: How long a ticket the robot hands a room PC stays good: the agent there
#: starts a browser, which asks for the page within a few seconds.
TICKET_TTL_S = 120.0
_tickets: dict[str, float] = {}


def issue_ticket() -> str:
    """One entrance to /mirror, for one room screen, once."""
    now = time.monotonic()
    for old, at in list(_tickets.items()):
        if now - at > TICKET_TTL_S:
            del _tickets[old]
    ticket = secrets.token_urlsafe(24)
    _tickets[ticket] = now
    return ticket


def _spend_ticket(value: object) -> bool:
    if not settings.mirror_token or not isinstance(value, str):
        return False
    at = _tickets.pop(value, None)
    return at is not None and time.monotonic() - at <= TICKET_TTL_S


#: The hall laptop's one fetch of a film into its own store (owner 27 Nov "เก็บวิดีโอไว้ในโน้ตบุ๊กจอใหญ่",
#: app/hall_films.py with HALL_FILMS_PULL): a ticket for THAT film's address only, spent on the request it opens (a fetch
#: broken off is asked again with a new one, and goes on from where it stopped). Never the page's cookie: it opens nothing
#: else, and the laptop's agent never holds MIRROR_TOKEN.
_clip_tickets: dict[str, tuple[str, float]] = {}
_CLIP_PATH = re.compile(r"/event-clip/([0-9a-f]{64})")


def issue_clip_ticket(sha256: str) -> str:
    now = time.monotonic()
    for old, (_, at) in list(_clip_tickets.items()):
        if now - at > TICKET_TTL_S:
            del _clip_tickets[old]
    ticket = secrets.token_urlsafe(24)
    _clip_tickets[ticket] = (sha256, now)
    return ticket


def _spend_clip_ticket(value: object, sha256: str) -> bool:
    if not settings.mirror_token or not isinstance(value, str):
        return False
    found = _clip_tickets.pop(value, None)
    return found is not None and found[0] == sha256 and time.monotonic() - found[1] <= TICKET_TTL_S


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def _gate(request: Request, call_next):
    clip = _CLIP_PATH.fullmatch(request.url.path)
    if clip and "ticket" in request.query_params and _spend_clip_ticket(request.query_params.get("ticket"), clip.group(1)):
        return await call_next(request)                  # the hall laptop's one fetch of that film (no cookie set)
    if request.url.path == "/mirror" and _spend_ticket(request.query_params.get("ticket")):
        rest = [(k, v) for k, v in request.query_params.multi_items() if k not in ("ticket", "token")]
        response = RedirectResponse("/mirror" + ("?" + urlencode(rest) if rest else ""), status_code=303)
        response.set_cookie(COOKIE, _cookie_value(), httponly=True, samesite="strict",
                            max_age=30 * 24 * 3600)
        return response
    if request.url.path == "/mirror" and _token_ok(request.query_params.get("token")):
        response = await call_next(request)
        response.set_cookie(COOKIE, _cookie_value(), httponly=True, samesite="strict",
                            max_age=30 * 24 * 3600)
        return response
    if not _cookie_ok(request):
        return Response("ต้องเปิดด้วย /mirror?token=... (MIRROR_TOKEN)", status_code=403,
                        media_type="text/plain; charset=utf-8")
    return await call_next(request)


@app.get("/mirror")
async def mirror_page() -> FileResponse:
    return FileResponse(PAGE, headers=_NO_CACHE)


@app.get("/plan-display-protocol.js")
async def plan_protocol() -> FileResponse:
    return FileResponse(PLAN_PROTOCOL, media_type="text/javascript", headers=_NO_CACHE)


@app.get("/story-asset/{sha256}")
async def story_asset(sha256: str):
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        return Response(status_code=404)
    from app import stories

    found = await asyncio.to_thread(stories.asset_body, sha256)
    if found is None:
        return Response(status_code=404)
    body, media_type = found
    return Response(content=body, media_type=media_type,
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


#: How long the screen keeps a ceremony file (its address is its hash): a week covers the rehearsal and the
#: event's two days.
ASSET_KEEP_S = 7 * 24 * 3600


@app.get("/ceremony-asset/{sha256}")
async def ceremony_asset(sha256: str):
    """A file of the ceremony film's own index (app/ceremony_slides.py: a full-size
    picture, its depth map, a checked candidate, a clip), by the hash the server itself
    put in a slide -- nothing else in that folder, and only while its entry may be shown."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        return Response(status_code=404)
    from app import ceremony_slides

    found = await asyncio.to_thread(ceremony_slides.asset_file, sha256)
    if found is None:
        return Response(status_code=404)
    path, media_type = found
    # (the address is the content's own hash: it can be kept -- for the event's days, not an hour: review
    # 22 Nov, s06's opening became a 2.8 MB clip fetched at the moment her line starts over the hall's
    # Wi-Fi; a run-through the day before now leaves every file on the screen for the ceremony. Nothing
    # stale can come of it: a changed file is another address, and only a slide the server sends names one)
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": "private, max-age=%d, immutable" % ASSET_KEEP_S,
                                 "X-Content-Type-Options": "nosniff"})


@app.get("/ceremony-acts.json")
async def ceremony_acts() -> Response:
    """The acts of the ceremony film (client/assets/ceremony-show/acts/): the folder's own
    listing with a tag of each one's bytes, so the screen preloads them and never runs a
    stale copy."""
    from app import ceremony_slides

    body = await asyncio.to_thread(ceremony_slides.acts_manifest)
    return Response(json.dumps(body), media_type="application/json", headers=_NO_CACHE)


@app.get("/slides/{name}")
async def slide_image(name: str):
    """An answer picture the robot's screen shows (face_mirror forwards its
    address): the call server's /slides rule exactly (app/slide_assets.py) --
    an image of the active catalogue that the display policy allows, never
    index.json or a file dropped beside the deck -- behind this listener's
    cookie instead of WS_TOKEN (the room PC never holds the call's token)."""
    from app.tools import slides

    if (Path(name).name != name or Path(name).suffix.lower()
            not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}):
        return Response(status_code=404)
    source = next((item for item in slides.load_slides() if item.get("file") == name), None)
    if source is None or slides.display_payload({
            "id": source.get("id"), "source_id": "slide_catalog",
            "project_id": settings.project_id}) is None:
        return Response(status_code=404)
    folder = Path(settings.slides_dir).expanduser()
    if not folder.is_absolute():
        folder = ROOT / folder
    path = folder / name
    if not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "private, no-store",
                                       "X-Content-Type-Options": "nosniff"})


@app.get("/event-clip/{sha256}")
async def event_clip_file(sha256: str):
    """A film of the event file's `clips`, by the hash the server itself told this
    screen (app/event_clips.py): nothing else in that folder or anywhere."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        return Response(status_code=404)
    from app import event_clips

    found = await asyncio.to_thread(event_clips.path_for, sha256)
    if found is None:
        return Response(status_code=404)
    path, media_type = found
    # Kept by the screen (owner 27 Nov: 783 MB of this in one hour over the robot's Wi-Fi -- every open, card 2 and reload
    # fetched it again): its address is its content's own hash, so nothing stale can come of keeping it -- another cut is
    # another address, and only a list the server sends names one. A second line only: Chrome keeps no single entry
    # larger than an eighth of its disk cache, and a 150 MB film is past that on most PCs; the hall laptop's own copy
    # (app/hall_films.py) is the fix.
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": "private, max-age=%d, immutable" % ASSET_KEEP_S,
                                 "X-Content-Type-Options": "nosniff"})


@app.get("/catwalk/{name}")
async def catwalk_file(name: str):
    """The walk's music (app/catwalk_music.py): one of its three names, only while CATWALK_MUSIC is on. The
    address the server sent moves with the file, so the screen may keep it."""
    from app import catwalk_music

    found = await asyncio.to_thread(catwalk_music.body, name)
    if found is None:
        return Response(status_code=404)
    path, media_type = found
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": "private, max-age=%d" % ASSET_KEEP_S, "X-Content-Type-Options": "nosniff"})


@app.post("/event-clip-state")
async def event_clip_state(request: Request) -> Response:
    """The one thing a screen tells the robot: what became of a clip it was cued. Fixed
    words about one cue (`event_clips.report`); the socket stays one-way."""
    from app import event_clips

    raw = await request.body()
    if len(raw) > 2048:
        return Response(status_code=413)
    with contextlib.suppress(ValueError):
        doc = json.loads(raw or b"{}")
        if isinstance(doc, dict):
            event_clips.report(doc.get("seq"), doc.get("clip"), doc.get("state"), doc.get("duration"))
    return Response(status_code=204, headers=_NO_CACHE)


@app.post("/mirror-voice-lag")
async def mirror_voice_lag(request: Request) -> Response:
    """A hall page's numbers about one recorded line: how late her voice of it reached the screen and what the screen
    skipped to keep the robot's time (face_mirror.voice_lag; owner 29 Nov "บทพูดไปแล้วแต่โมชั่นยังไม่มาเลย"). Numbers
    only, like /event-clip-state; the socket stays one-way."""
    raw = await request.body()
    if len(raw) > 1024:
        return Response(status_code=413)
    with contextlib.suppress(ValueError):
        face_mirror.voice_lag(json.loads(raw or b"{}"))
    return Response(status_code=204, headers=_NO_CACHE)


if ASSETS.is_dir():
    app.mount("/assets", StaticFiles(directory=str(ASSETS)), name="assets")


@app.websocket("/ws/mirror")
async def ws_mirror(ws: WebSocket) -> None:
    if not (_cookie_ok(ws) or _token_ok(ws.query_params.get("token"))):
        await ws.close(code=4403)
        return
    await ws.accept()
    # (what the screen says it is -- sound aloud, its size: app/ceremony_reveal.ready counts the hall's screens)
    await face_mirror.serve(ws, face_mirror.kind_from_query(ws.query_params))


def _server_class():
    import uvicorn

    class MirrorServer(uvicorn.Server):
        # The main server owns SIGINT/SIGTERM: uvicorn 0.52's serve() would
        # take them over for the whole process (capture_signals) and stop
        # this one first. Stopped by `should_exit` from main's shutdown hook.
        def capture_signals(self):
            return contextlib.nullcontext()

    return MirrorServer


_server = {"obj": None}


async def serve() -> None:
    """The listener, until `stop()`. Off without MIRROR_PORT or MIRROR_TOKEN."""
    if not settings.mirror_port:
        return
    if not settings.mirror_token:
        logger.error("MIRROR_PORT=%s is set but MIRROR_TOKEN is not -- the room screen listener stays off",
                     settings.mirror_port)
        return
    import uvicorn

    config = uvicorn.Config(app, host=settings.mirror_host, port=settings.mirror_port,
                            lifespan="off", log_config=None, access_log=False)
    server = _server_class()(config)
    _server["obj"] = server
    logger.info("room screen mirror: http://%s:%s/mirror?token=... (view only)",
                settings.mirror_host, settings.mirror_port)
    try:
        await server.serve()
    except (OSError, SystemExit) as exc:          # the port taken: the call server goes on
        logger.error("room screen mirror could not listen on %s:%s (%s)",
                     settings.mirror_host, settings.mirror_port, exc)


def stop() -> None:
    server = _server["obj"]
    if server is not None:
        server.should_exit = True
