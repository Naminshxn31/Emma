"""The project computer's door for the scan booth's copy (app/guest_archive.py).

The robot's door (app/guest_sync_server.py) with another store behind it: the same key (GUEST_SYNC_KEY -- the booth
already holds it, so no new secret has to reach the booth, and a booth trusted to give the robot a guest is the one
trusted to give this computer the same guest), the same lockout after wrong keys, HTTPS only with this computer's LAN
certificate (certs/lan-cert.pem -- the one the booth already pins for the robot, so the pin matches here too).

  POST /archive/add     one guest: name, vectors, model tag, consent record, the scan pictures
  POST /archive/revoke  {name, consent_at?}: the guest's folder, gone
  GET  /archive/status  how many: never who

Runs on its own (`scripts/guest_archive.py`): this computer is not always running the voice server, and the copy must
not depend on it. Refuses to start without a key, without a certificate, or with its folder inside a sync client's
folder (guest_archive.synced_why). Purges at start and hourly.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import guest_archive, guest_sync_server
from app.config import settings

logger = logging.getLogger("condo_voice.guest_archive")

#: Five crops of ~150 KB in base64, the vectors and the record: ~1 MB. Room for MAX_PICTURES at their cap, no more.
MAX_BODY = guest_archive.MAX_PICTURES * guest_archive.MAX_PICTURE_BYTES * 4 // 3 + (256 << 10)
PURGE_EVERY_S = 3600.0
DEFAULT_PORT = 8005

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# The robot door's key check and lockout, as they are (one function, so the two cannot drift).
app.middleware("http")(guest_sync_server._gate)


def _json(doc: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(doc, status_code=status, headers=guest_sync_server._HEADERS)


async def _body(request: Request) -> dict | None:
    """The JSON body, read no further than MAX_BODY (behind the key: only the booth gets this far)."""
    size, parts = 0, []
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            return None
        parts.append(chunk)
    with contextlib.suppress(ValueError):
        doc = json.loads(b"".join(parts) or b"{}")
        return doc if isinstance(doc, dict) else None
    return None


def _status_of(result: dict) -> int:
    if result.get("ok"):
        return 200
    return 503 if result.get("error") in ("busy", "write_failed") else 409


@app.post("/archive/add")
async def add(request: Request) -> JSONResponse:
    doc = await _body(request)
    if doc is None:
        return _json({"ok": False, "error": "bad_request"}, 400)
    result = await asyncio.to_thread(guest_archive.add, doc)
    return _json(result, _status_of(result))


@app.post("/archive/revoke")
async def revoke(request: Request) -> JSONResponse:
    doc = await _body(request)
    if doc is None:
        return _json({"ok": False, "error": "bad_request"}, 400)
    result = await asyncio.to_thread(guest_archive.revoke, doc.get("name"), doc.get("consent_at"))
    return _json(result, _status_of(result))


@app.get("/archive/status")
async def status() -> JSONResponse:
    return _json(await asyncio.to_thread(guest_archive.status))


def refusal() -> str | None:
    """Why the door must not open, in Thai for this computer's terminal; None = it may."""
    if not settings.guest_sync_key:
        return "GUEST_SYNC_KEY ยังไม่ได้ตั้งใน .env ของเครื่องนี้ (ใช้ค่าเดียวกับตู้และหุ่น)"
    if not (settings.ssl_certfile and settings.ssl_keyfile):
        return "SSL_CERTFILE / SSL_KEYFILE ยังไม่ได้ตั้ง: ข้อมูลใบหน้าไม่ข้าม Wi-Fi แบบไม่เข้ารหัส"
    return guest_archive.synced_why()


async def _purge_loop() -> None:
    while True:
        await asyncio.sleep(PURGE_EVERY_S)
        try:
            await asyncio.to_thread(guest_archive.purge)
        except Exception as exc:  # noqa: BLE001 -- the door stays open; the next hour tries again
            logger.warning("archive purge failed: %s", type(exc).__name__)


async def serve(host: str = "0.0.0.0", port: int = DEFAULT_PORT) -> int:
    why = refusal()
    if why:
        logger.error("guest archive stays off: %s", why)
        print(why, flush=True)
        return 1
    import uvicorn

    gone = await asyncio.to_thread(guest_archive.purge)
    if gone:
        print("ลบข้อมูลแขกที่หมดอายุแล้ว %d คน" % gone, flush=True)
    config = uvicorn.Config(app, host=host, port=port, ssl_certfile=settings.ssl_certfile,
                            ssl_keyfile=settings.ssl_keyfile, lifespan="off", log_config=None, access_log=False)
    server = uvicorn.Server(config)
    purger = asyncio.create_task(_purge_loop())
    print("เก็บสำเนาข้อมูลแขกที่ %s — รับจากตู้ที่ https://<ip เครื่องนี้>:%d (แขก %d คน)"
          % (guest_archive.folder(), port, guest_archive.count()), flush=True)
    try:
        await server.serve()
    except (OSError, SystemExit) as exc:
        print("เปิดพอร์ต %s:%d ไม่ได้ (%s) — มีโปรแกรมอื่นใช้อยู่หรือเปล่า" % (host, port, exc), flush=True)
        return 1
    finally:
        purger.cancel()
    return 0
