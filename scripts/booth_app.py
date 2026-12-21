#!/usr/bin/env python3
"""
The launch event's scan booth (docs/emma-face-approach.md).

    python scripts/booth_app.py            # opens http://127.0.0.1:8771

    python scripts/booth_app.py --check    # everything a rehearsal needs, robot included
    python scripts/booth_app.py --new-key  # a GUEST_SYNC_KEY, printed only
    python scripts/booth_app.py --list     # names on this booth, to withdraw one
    python scripts/booth_app.py --wipe     # after the event, a booth that will not be opened again

In .env of the booth machine (nothing starts without the first; see `main`):

    BOOTH_CONSENT_UNTIL=2027-12-02T00:00:00+07:00   when every guest's consent ends
    BOOTH_CONTROLLER=...                            who holds the data (on the notice)
    BOOTH_CONTACT=...                               whom a guest asks (on the notice)
    BOOTH_PIN=...                                   staff, 4-8 digits (the screen's pad has digits only): to
                                                    withdraw somebody, turn the camera, and open /staff
    GUEST_SYNC_URL=https://<robot ip>:8004          the robot's listener
    GUEST_SYNC_KEY=...                              the same key as the robot's .env
    GUEST_SYNC_CERT=certs/lan-cert.pem              the certificate deploy sends the robot
    GUEST_ARCHIVE_URL=https://<project PC ip>:8005  the project computer's copy (notice v3 only; same key and
                                                    certificate as the robot -- scripts/guest_archive.py there)
    BOOTH_RETURN_URL=https://.../kiosk              the check-in kiosk on this PC that hands guests over
    BOOTH_KIOSK=on                                  the screen opens full screen by itself (off = a plain tab)
    BOOTH_BROWSER=                                  a browser of your choice (empty = Chrome, else Edge -- Edge's
                                                    kiosk may be InPrivate: --check says so). Not in the kit
    BOOTH_KEEP_PHOTO=on                             the souvenir photo step -- and only once a notice that
                                                    says a photo is kept is in use (app/booth_photos.py)
    BOOTH_PHOTO_PRINTER=...                         a printer for the souvenir photo (empty = no Print button)
    BOOTH_SCREEN_SCALE=                             empty = the screen drawn at 1080 px wide whatever the panel
                                                    (`screen_scale`); a number = that factor; off = none
    BOOTH_THEME=                                    empty = the check-in kiosk's look by the date: Christmas from
                                                    1 Dec to 6 Jan (Bangkok), else the space sky; xmas or space =
                                                    that one always (`booth_theme`)
    BOOTH_CAMERA_ROTATE=0                           0/90/180/270: the mounted camera's picture turned clockwise
                                                    (staff turn it live on the staff panel, with BOOTH_PIN; that
                                                    wins once used)
    BOOTH_PHONE=on                                  a paired staff phone scans the guest after they agree here --
                                                    only once the notice in use says so (app/booth_phone.py); it
                                                    listens on the LAN at :8772 (HTTPS) and :8773 (its certificate)
    BOOTH_PHONE_QUEUE=on                            (30 Nov) a guest who agrees while a phone is online waits for a
                                                    phone, and the booth goes back to check-in at once: the phone
                                                    shows their registered name, sets the nickname, saves, shows
                                                    their pass QR -- only under a notice that says so (v4, a draft;
                                                    app/booth_queue.py)
    BOOTH_PASS_ORIGIN=                              the check-in site a pass link must be on (empty = BOOTH_RETURN_URL's)
    BOOTH_UPDATE_URL=                               (8 Dec) empty = the update site in scripts/booth_update.py: a kit run
                                                    by start-scan-booth.cmd (scripts/booth_run.py) updates itself from
                                                    it while no guest is at the booth; off = only by hand

and the owner's notice in data/policies/event-guest-v1.txt: no file, no scan, and
a blank in it this machine cannot fill, no scan. Bound to 127.0.0.1 and no flag for it, for
enroll_app.py's reason and one more: a browser opens a camera only on https or
localhost. Every rule is in app/booth.py and app/enrollment.py.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import urllib.request
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# A kit folder with no .env (owner 27 Nov: the update zip -- which leaves the keys out -- unzipped into a NEW folder): the
# settings fall back to the sales robot's defaults and app.config stops the import with "PROJECT_NAME does not match
# PROJECT_ID", a traceback that says nothing about the missing file. Said plainly instead, before anything is imported.
# Only a kit (its own python\) run by hand: the repo's tests load this file under other names, without a .env on CI.
if __name__ == "__main__" and (ROOT / "python" / "python.exe").is_file() and not (ROOT / ".env").is_file():
    _no_env_en = ("       No .env in this folder: copy it from the old booth folder (or unzip the update over it), then run again.\n")
    try:
        print("\n[ !! ] ไม่มีไฟล์ .env ในโฟลเดอร์นี้ (%s)\n"
              "       ก๊อปไฟล์ .env จากโฟลเดอร์ตู้เดิมมาวางที่นี่ หรือแตก zip อัปเดตทับโฟลเดอร์ตู้เดิม แล้วเปิดใหม่\n" % ROOT
              + _no_env_en)
    except UnicodeEncodeError:                # a console that cannot show Thai: the English line still gets out
        print("\n[ !! ] " + _no_env_en.strip() + " (%s)\n" % ROOT)
    sys.exit(2)

from app import booth, booth_admin, booth_photos, face_scan, faces, voice  # noqa: E402
from app import booth_phone  # noqa: E402 -- the staff phone (28 Nov): its own listeners, its routes below
from app import booth_queue  # noqa: E402 -- the phones' queue (30 Nov): guests wait for a phone, the booth goes on
from app.config import settings  # noqa: E402

PAGE = ROOT / "client" / "booth.html"
#: The check-in kiosk's look (owner, 27 Nov 2026: "ไม่เอาอันเดิมมาดู จะได้เหมือนกัน ธีมเดียวกัน" -- the guest goes
#: check-in -> booth -> check-in in one window): the owner's own sky and earth, copied from the kiosk site into
#: client/assets/booth-theme/ and served from here (the PC may be offline), and the booth's type. A fixed list with
#: its types: nothing else under client/ is reachable through this door, and no path is joined from the request.
THEME_DIR = ROOT / "client" / "assets" / "booth-theme"
THEME_FILES = {
    # The type since 27 Nov (owner: "ฟ้อนก็เอา kantalad เหมือนที่ใช้ในโมชั่นพรีเซ้นต์", approved for the booth and the web
    # 28 Nov): Jipatype's Kantalad, the ceremony film's four faces, for the guest's screens and /staff -- copied from
    # client/assets/ceremony-show/fonts/ (gitignored: licensed by the owner, never in git; pack_scan_booth stops
    # without them). The kiosk's Jost / Poppins / Prompt are no longer the booth's and are not served (the photo
    # frames' Jost is data/booth/frames/'s own, read from disk).
    "fonts/Kantalad-Regular.otf": "font/otf",
    "fonts/Kantalad-Medium.otf": "font/otf",
    "fonts/Kantalad-SemiBold.otf": "font/otf",
    "fonts/Kantalad-Bold.otf": "font/otf",
    "img/nebula.jpg": "image/jpeg",
    "img/earth.jpg": "image/jpeg",
    # The kiosk's Christmas card (owner 7 Dec 2026: the scan pages had not changed theme to match), drawn in code for
    # booth.html's html.xmas: 1 Dec - 6 Jan, or BOOTH_THEME (`booth_theme`).
    "xmas.js": "text/javascript; charset=utf-8",
}


def booth_theme() -> str | None:
    """BOOTH_THEME=xmas|space: that look whatever the date. Anything else (empty) = None: the page decides, as the
    check-in kiosk does -- Christmas from 1 Dec to 6 Jan by the Bangkok date. The kiosk's own SETUP switch lives in its
    site's storage, which this page cannot read: this is the booth's."""
    raw = os.getenv("BOOTH_THEME", "").strip().lower()
    return raw if raw in ("xmas", "space") else None


def page_bytes() -> bytes:
    """client/booth.html as served: with BOOTH_THEME, its <html> says which look (data-theme, read by the page's first
    script before anything is drawn); without, the file exactly as it is."""
    page, theme = PAGE.read_bytes(), booth_theme()
    return page.replace(b"<html", b'<html data-theme="%s"' % theme.encode(), 1) if theme else page


#: Larger than a frame (enroll_app.py has no limit: it trusts its operator; this
#: one is a public screen's page).
MAX_BODY = 8 * 1024 * 1024

BOOTH: booth.Booth | None = None

# ---- quiet, for scripts/booth_run.py (owner 8 Dec 2026: the booth updates itself; it restarts only with nobody at it) --
#: When anybody last did anything with the booth: every request counts but the booth page's own /status every 5 s (the
#: browser says it is that page's own: Sec-Fetch-Site) and booth_run.py's own look (X-Booth-Run). The check-in kiosk's
#: "is the booth up?" -- a guest has just checked in and may be handed over -- counts.
_LAST_USE = [time.monotonic()]
#: This kit's version (kit-version.json), for /status: booth_run.py and the page see a restart onto a new one.
KIT_MANIFEST = ROOT / "kit-version.json"


def _kit_code() -> str | None:
    try:
        return json.loads(KIT_MANIFEST.read_text(encoding="utf-8")).get("code")
    except (OSError, ValueError, AttributeError):
        return None


KIT_CODE = _kit_code()


def _touch(handler: BaseHTTPRequestHandler, path: str) -> None:
    if handler.headers.get("X-Booth-Run"):
        return
    if path == "/status" and (handler.headers.get("Sec-Fetch-Site") or "").lower() == "same-origin":
        return
    _LAST_USE[0] = time.monotonic()


def in_use() -> bool:
    """A guest in the booth's hands, or waiting for / with a staff phone. Never raises: /status answers the kiosk's
    "is the booth up?" before every hand-over, and this question must not take that answer down."""
    try:
        if BOOTH is None or BOOTH.in_use():
            return True
        desk = booth_phone.DESK
        if desk is not None and desk.queue.enabled():
            q = desk.queue.summary()
            return bool(q.get("waiting") or q.get("with_phone"))
    except Exception:  # noqa: BLE001 -- unsure is busy: no restart
        return True
    return False


def quiet() -> dict:
    return {"quiet_s": int(time.monotonic() - _LAST_USE[0]), "in_use": in_use(), "code": KIT_CODE}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _send(self, payload, content_type="application/json", status=200):
        body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # Never inside another page: a frame of this booth could start a scan under
        # somebody else's page (review 23 Nov).
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _own_page(self) -> bool:
        """Another site's page can POST to 127.0.0.1 and cannot be stopped by the
        bind. A browser says where it came from; only this page may act. And the
        Host must be this machine's own name for itself: a page on a name that
        re-resolves to 127.0.0.1 (DNS rebinding) is its own origin to the browser,
        Origin == Host and all (review 23 Nov)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in ("127.0.0.1", "localhost"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or urlsplit(origin).netloc == self.headers.get("Host")

    def _staff(self, method: str, body: bytes = b"") -> None:
        """/staff and below: the staff's guest register (app/booth_admin.py holds every rule of it,
        its PIN session included). Header pairs, not a dict: its replies carry Set-Cookie."""
        code, headers, payload = booth_admin.handle(method, self.path, self.headers, body,
                                                    store=BOOTH.store, booth_status=BOOTH.status())
        self.send_response(code)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if not self._own_page():
            self.send_error(403)
            return
        path, _, query = self.path.partition("?")
        _touch(self, path)
        if path == "/staff" or path.startswith("/staff/"):
            self._staff("GET")
        elif path in ("/", "/index.html"):
            self._send(page_bytes(), "text/html; charset=utf-8")
        elif path == "/status":
            self._send(dict(BOOTH.status(), camera_drops=camera_drops(), **quiet()))
        elif path.startswith("/theme/"):
            # The kiosk's type and sky, for this page and /staff: only the listed files, with their own types.
            rel = path[len("/theme/"):]
            kind = THEME_FILES.get(rel)
            file = THEME_DIR / rel if kind else None
            if file is None or not file.is_file():
                self.send_error(404)
            else:
                self._send(file.read_bytes(), kind)
        elif path == "/frames":
            self._send(BOOTH.photo_frames())
        elif path.startswith("/frame/") and path.endswith(".png"):
            # The overlay of a pinned frame, for the live preview; nothing but a listed frame's own file.
            wanted = path[len("/frame/"):-len(".png")]
            overlay = next((f["overlay"] for f in booth_photos.frames() if f["id"] == wanted), None)
            if overlay is None or not booth_photos.enabled():
                self.send_error(404)
            else:
                self._send(Path(overlay).read_bytes(), "image/png")
        elif path == "/voice":
            audio = voice.clip(parse_qs(query).get("text", [""])[0])
            if audio is None:
                self.send_error(404)
            else:
                self._send(audio.read_bytes(), "audio/wav")
        else:
            self.send_error(404)

    def _hand_over(self, length: int) -> None:
        """POST /handoff from the check-in kiosk on this PC (a form, so a navigation:
        Chrome's local-network gate does not stop it, measured on 151). Its Origin is
        "null" there, so it cannot be told from any other page; what it can do is
        only a name in the box of a scan the guest still has to agree to. The Host
        check (rebinding) holds as for everything else."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in ("127.0.0.1", "localhost") or length > 4096:
            self.send_error(403)
            return
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        # The guest's pass link (kiosk.js since 30 Nov, in the same body): held for this guest only, in memory, while
        # the phones' queue could show it to them (app/booth_queue.py) or the check-in site is told of the scan (its
        # token says which guest: Booth.site, 14 Dec) -- a booth with neither never keeps it at all.
        keep = booth_queue.why_off(BOOTH.back) is None or BOOTH.site.link is not None
        link = (form.get("pass") or [""])[0] if keep else None
        BOOTH.hand_over((form.get("guest") or [""])[0], link)
        # The guest's language, when check-in sends one (owner 27 Nov night: the booth opens straight on the notice, in
        # the language the guest already chose there). Only "th" says anything: anything else is English, the default.
        # Not personal, so it may ride in the fragment the page reads (never sent to a server by the browser).
        lang = (form.get("lang") or [""])[0]
        self.send_response(303)
        self.send_header("Location", "/#handoff-th" if lang == "th" else "/#handoff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        _touch(self, self.path)
        if self.path == "/handoff":
            self._hand_over(length)
            return
        if not self._own_page() or length > MAX_BODY:
            self.send_error(403)
            return
        if self.path.startswith("/staff/"):
            if length > booth_admin.MAX_BODY:
                self.send_error(413)
                return
            self._staff("POST", self.rfile.read(length))
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        routes = {
            "/start": lambda: BOOTH.start(body.get("lang")),
            "/lang": lambda: BOOTH.set_lang(body.get("lang")),
            "/consent": lambda: BOOTH.answer(body.get("agree")),
            "/look": lambda: BOOTH.look(body.get("image", ""), body.get("fullWidth")),
            "/capture": lambda: BOOTH.capture(body.get("image", ""), body.get("fullWidth")),
            "/save": lambda: BOOTH.save(body.get("name")),
            "/cancel": lambda: BOOTH.cancel(),
            "/revoke": lambda: BOOTH.revoke(body.get("name"), body.get("pin")),
            "/claim": lambda: {"ok": True, "name": BOOTH.claim_hand_over()},
            "/alive": lambda: BOOTH.alive(),
            "/camera": lambda: _set_camera(body.get("id")),
            # The scan's camera dropping and coming back (booth.html watchCamera): one line in this window each.
            "/camera/event": lambda: _camera_event(body),
            # The staff panel's "turn the camera" (a quarter at a time; BOOTH_PIN, as /revoke) and the page's report
            # of its screen.
            "/camera/rotate": lambda: _turn_camera(body.get("rotate"), body.get("pin")),
            "/screen": lambda: _saw_screen(body),
            # The souvenir photo, after the save. Whose it is and until when is the session's (the scan
            # it just saved), never a name in the body.
            "/photo/preview": lambda: BOOTH.photo_preview(body.get("image"), body.get("frame")),
            "/photo": lambda: BOOTH.photo_keep(body.get("frame"), body.get("screen")),
            "/photo/screen": lambda: BOOTH.photo_screen(body.get("id"), body.get("allowed")),
            "/photo/print": lambda: BOOTH.photo_print(body.get("id")),
            # The staff phone (app/booth_phone.py): ring it after the consent, its progress, "booth camera instead",
            # and the staff panel's pairing (BOOTH_PIN). The phone itself never comes through this door.
            **booth_phone.local_routes(body),
        }
        route = routes.get(self.path)
        if route is None:
            self.send_error(404)
            return
        # In the guest's language at the door: the booth's methods answer in the scan's Thai. The language
        # is the one on the screen that asked (every POST carries it): a /start and a /lang crossing on this
        # threaded server cannot hand one guest two languages (review 23 Nov). Staff's words are not the
        # guest's: /revoke, and a /start that failed on setup, stay as written (Thai, with the setting to fix).
        lang = body.get("lang") if body.get("lang") in booth.LANGS else BOOTH.lang
        if self.path in GUEST_ROUTES:
            BOOTH.lang = lang
        try:
            reply = route()
            if self.path in GUEST_ROUTES and not (self.path == "/start" and not reply.get("ok")):
                # Owner 27 Nov: English leads, Thai beneath -- the other language rides along in `also`.
                reply = booth.bilingual(reply, lang)
            self._send(reply)
        except face_scan.ScanError as exc:
            self._send({"ok": False, "reason": exc.reason}, status=exc.status)
        except ValueError as exc:
            reply = {"ok": False, "reason": str(exc)}
            self._send(booth.bilingual(reply, lang) if self.path in GUEST_ROUTES else reply, status=409)


#: What the guest reads: put into their language. Everything else here is for staff.
GUEST_ROUTES = {"/start", "/lang", "/consent", "/look", "/capture", "/save",
                "/photo/preview", "/photo", "/photo/screen", "/photo/print", "/phone/unqueue"}


class BoothServer(ThreadingHTTPServer):
    """One booth per port. HTTPServer sets SO_REUSEADDR, and on Windows that lets a
    second process bind the same port: both answer, and one guest's scan is split
    between two booths that each hold half of it (23 Nov: a test booth started
    beside the owner's real one and took some of its requests)."""
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        """The page let go of a request before its answer was written (a navigation, an aborted fetch): Windows says
        WinError 10053 and the stock handler printed a whole traceback into the booth's window (owner's photo, 28 Nov)
        -- nothing was wrong. Those go quietly; anything else is still printed as before."""
        if isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def _set_camera(value) -> dict:
    had = BOOTH.camera
    BOOTH.camera = value[:200] if isinstance(value, str) and value.strip() else None
    if had and BOOTH.camera is None:
        # The page forgot the staff's pick because that camera was not there (openCamera's fallback): said here, or
        # every later guest is on the PC's default camera with nobody knowing why (review 28 Nov).
        print("กล้องที่ทีมงานเลือกไว้ไม่อยู่แล้ว %s — ใช้กล้องหลักของเครื่องแทน (เลือกใหม่ได้ที่แผงทีมงาน)"
              % datetime.now().strftime("%H:%M:%S"), flush=True)
    return {"ok": True}


# ---- the scan's camera dropping (28 Nov 2026, the booth PC: "ติดๆดับๆ") ----------------------------------------------
# The page reopens a camera that went away mid-scan (client/booth.html watchCamera) and says so here: what happened,
# the browser's error name, how long -- no picture and no name ever (a body with anything else is refused). One line in
# this window per event, and the day's count in /status (`camera_drops`) for the staff panel. Counted per local day.
CAMERA_EVENTS = ("ended", "mute", "unmute", "reopened", "gave_up")
_CAMERA_LOCK = threading.Lock()
_CAMERA = {"day": None, "today": 0, "last": None, "reopened": 0, "gave_up": 0, "blips": 0}


def camera_drops() -> dict:
    """Today's drops (ended, or no frames for 2 s), the last one's time, and how they ended."""
    with _CAMERA_LOCK:
        if _CAMERA["day"] != datetime.now().date():
            return {"today": 0, "last": None, "reopened": 0, "gave_up": 0, "blips": 0}
        return {k: _CAMERA[k] for k in ("today", "last", "reopened", "gave_up", "blips")}


def _camera_event(body) -> dict:
    if set(body) - {"event", "name", "ms", "lang"}:
        raise ValueError("camera event: unknown field")
    what, name, ms = body.get("event"), body.get("name", ""), body.get("ms")
    if what not in CAMERA_EVENTS:
        raise ValueError("camera event: unknown event")
    # A DOMException's own name (NotReadableError...): ASCII letters only, so nothing else can ride on it.
    if not isinstance(name, str) or len(name) > 40 or (name and not (name.isascii() and name.isalpha())):
        raise ValueError("camera event: bad name")
    if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not 0 <= ms <= 86_400_000:
        raise ValueError("camera event: bad ms")
    now = datetime.now()
    at, secs = now.strftime("%H:%M:%S"), "%.1f วิ" % (ms / 1000.0)
    with _CAMERA_LOCK:
        if _CAMERA["day"] != now.date():
            _CAMERA.update(day=now.date(), today=0, last=None, reopened=0, gave_up=0, blips=0)
        if what in ("ended", "mute"):
            _CAMERA["today"] += 1
            _CAMERA["last"] = at
        elif what == "reopened":
            _CAMERA["reopened"] += 1
        elif what == "gave_up":
            _CAMERA["gave_up"] += 1
        else:
            _CAMERA["blips"] += 1
        n = _CAMERA["today"]
    if what == "ended":
        # Said for every camera the page held, also one between steps (the photo's result): it reopens only while
        # the scan or the photo is on screen -- the next line says whether it did.
        line = "กล้องหลุด %s (ended, เปิดมา %s) — ต่อใหม่เองถ้าแขกยังสแกน/ถ่ายรูปอยู่ [ครั้งที่ %d วันนี้]" % (at, secs, n)
    elif what == "mute":
        line = "กล้องไม่ส่งภาพ %s (mute %s) — กำลังต่อใหม่ [ครั้งที่ %d วันนี้]" % (at, secs, n)
    elif what == "unmute":
        line = "กล้องภาพสะดุด %s (mute %s) — กลับมาเอง ไม่ต้องต่อใหม่" % (at, secs)
    elif what == "reopened":
        line = "กล้องต่อใหม่แล้ว %s — ใช้เวลา %s" % (at, secs)
    else:
        line = ("กล้องต่อใหม่ไม่ได้ %s (%s) หลัง %s — แขกเห็นการ์ด \"เปิดกล้องไม่ได้\": เช็คสาย USB ของกล้อง / ปิดโปรแกรมอื่น"
                "ที่ใช้กล้อง แล้วกดลองอีกครั้ง" % (at, name or "ไม่ทราบสาเหตุ", secs))
    print(line, flush=True)
    return {"ok": True}


def _turn_camera(value, pin) -> dict:
    """Staff only: a wrong PIN raises face_scan.ScanError (do_POST answers it 403 / 429), no BOOTH_PIN = refused."""
    reply = BOOTH.staff_turn_camera(value, pin)
    if reply.get("ok"):
        print("ทีมงานหมุนภาพกล้องเป็น %d° %s" % (reply["rotate"], "(บันทึกในเครื่องตู้แล้ว)" if reply.get("saved")
                                                   else "(ยังไม่ได้บันทึก — %s)" % (reply.get("reason") or "ไม่มีที่เก็บ")),
              flush=True)
    return reply


def _saw_screen(body) -> dict:
    """The page says what it sees; a change goes to the terminal (the booth's log), never a guest's anything."""
    reply, changed = BOOTH.saw_screen(body)
    if changed:
        print(booth.screen_line(BOOTH.screen), flush=True)
    return reply


def _housekeeping() -> None:
    """A walked-off guest's crops, the robot's queue, the robot's state for the
    corner, and the consent's end."""
    purged = time.monotonic()
    while True:
        time.sleep(booth.RETRY_S)
        try:
            BOOTH.sweep()
            if booth_phone.DESK is not None:
                booth_phone.DESK.sweep()   # the phones' queue: a guest nobody took, a phone gone quiet, a pass shown
            BOOTH.flush()
            BOOTH.flush_archive()          # the project computer's copy: its own queue, never the guest's wait
            BOOTH.flush_site()             # the check-in site's "สแกนแล้ว": its own queue too
            for name, why in BOOTH.take_late_refusals():
                # The staff's terminal, not the screen: this guest was told Emma would
                # know them in a moment, and she will not. They scan again with staff.
                print("หุ่นปฏิเสธการสแกนของ %s (%s) — ตู้ลบข้อมูลนั้นแล้ว ให้เขาสแกนใหม่กับเจ้าหน้าที่" % (name, why),
                      flush=True)
            BOOTH.check_robot()
            if time.monotonic() - purged > 3600.0:
                purged = time.monotonic()
                BOOTH.purge()
        except Exception as exc:  # noqa: BLE001 -- a queue that fails retries; a scan goes on
            print("booth housekeeping: %s" % type(exc).__name__, flush=True)


def _cert_path() -> Path:
    cert = Path(os.getenv("GUEST_SYNC_CERT", "").strip() or str(ROOT / "certs" / "lan-cert.pem"))
    return cert if cert.is_absolute() else ROOT / cert


def _link() -> tuple[booth.Link | None, str | None]:
    """The robot, or why there is none."""
    url, key = os.getenv("GUEST_SYNC_URL", "").strip(), os.getenv("GUEST_SYNC_KEY", "").strip()
    if not (url and key):
        missing = " / ".join(n for n, v in (("GUEST_SYNC_URL", url), ("GUEST_SYNC_KEY", key)) if not v)
        hint = " (https://<ip หุ่น>:8004)" if not url else " (python scripts/booth_app.py --new-key)"
        return None, "%s ยังไม่ได้ตั้ง%s: สแกนได้ แต่ข้อมูลรออยู่ในตู้จนกว่าจะตั้ง" % (missing, hint)
    if not url.startswith("https://"):
        return None, "GUEST_SYNC_URL ต้องขึ้นต้นด้วย https:// เช่น https://192.168.0.2:8004"
    try:
        pin = booth.cert_pin(_cert_path())
    except (OSError, ValueError) as exc:
        return None, "อ่านใบรับรองของหุ่นไม่ได้ (%s): %s — ก๊อป certs/lan-cert.pem จากเครื่องที่ deploy หุ่นมา" % (
            _cert_path(), type(exc).__name__)
    return booth.Link(url, key, pin), None


#: What the project computer's door said (Booth.check_archive), for --check and the start.
ARCHIVE_STATES_TH = {
    "ok": "คอมของโครงการพร้อมรับสำเนา",
    "no_link": "ยังไม่ได้ตั้ง GUEST_ARCHIVE_URL",
    "unreachable": ("ติดต่อคอมของโครงการไม่ได้ — เปิด start-guest-archive.cmd บนคอมนั้นไหม, อยู่ Wi-Fi วงเดียวกันไหม, "
                    "ที่อยู่ใน GUEST_ARCHIVE_URL ยังเป็นของคอมนั้นไหม (scripts/guest_archive.py check บอก), Firewall ให้ Python ผ่านไหม"),
    "certificate": "ใบรับรองของคอมโครงการไม่ตรง — คอมนั้นต้องใช้ certs/lan-cert.pem ชุดเดียวกับหุ่น (หรือตั้ง GUEST_ARCHIVE_CERT)",
    "key": "คอมของโครงการปฏิเสธกุญแจ — GUEST_SYNC_KEY ของตู้กับของคอมนั้นไม่ตรงกัน",
    "locked": "คอมของโครงการล็อกตู้ไว้ 1 นาที (กุญแจผิดหลายครั้ง)",
    "off": "ที่อยู่นั้นไม่ใช่ประตูสำเนาของคอมโครงการ (พอร์ตผิด?)",
    "old": ("คอมของโครงการยังใช้โค้ดก่อนข้อความแจ้งที่ตู้ใช้ — ปิดหน้าต่าง start-guest-archive.cmd บนคอมนั้นแล้วเปิดใหม่ "
            "(ไม่งั้นสำเนาของแขกทุกคนถูกปฏิเสธและหายไป)"),
    "error": "คอมของโครงการตอบผิดปกติ",
}


def _archive_link() -> tuple[booth.Link | None, str | None]:
    """The project computer's door (app/guest_archive.py), or why there is none; (None, None) = not set. One line in
    .env, GUEST_ARCHIVE_URL: the key and the certificate pin are the robot's (GUEST_SYNC_KEY, certs/lan-cert.pem),
    so nothing secret has to reach this booth for it."""
    url, key = os.getenv("GUEST_ARCHIVE_URL", "").strip(), os.getenv("GUEST_SYNC_KEY", "").strip()
    if not url:
        return None, None
    if not key:
        return None, "GUEST_ARCHIVE_URL ตั้งแล้ว แต่ GUEST_SYNC_KEY ยังไม่ได้ตั้ง: ส่งสำเนาไปคอมของโครงการไม่ได้"
    if not url.startswith("https://"):
        return None, "GUEST_ARCHIVE_URL ต้องขึ้นต้นด้วย https:// เช่น https://192.168.79.6:8005"
    raw = os.getenv("GUEST_ARCHIVE_CERT", "").strip()
    cert = (Path(raw) if Path(raw).is_absolute() else ROOT / raw) if raw else _cert_path()
    try:
        pin = booth.cert_pin(cert)
    except (OSError, ValueError) as exc:
        return None, "อ่านใบรับรองของคอมโครงการไม่ได้ (%s): %s" % (cert, type(exc).__name__)
    return booth.Link(url, key, pin), None


#: What the check-in site said to --check's probe (Booth.check_site).
SITE_STATES_TH = {
    "ok": "เว็บเช็กอินรับรายงานสแกนของตู้นี้แล้ว",
    "unauthorized": ("เว็บเช็กอินยังไม่รู้จักกุญแจของตู้นี้ — ให้เครื่องที่ดูแลเว็บเพิ่มกุญแจ (GUEST_SYNC_KEY ของตู้ไม่ตรงกับที่เว็บมี) "
                     "สแกนได้ตามปกติ รายงานรออยู่ในตู้จนกว่าจะแก้"),
    "not_found": "ที่อยู่ BOOTH_SITE_URL ไม่มีที่รับรายงานสแกน (เว็บยังไม่ได้ลง booth_face หรือที่อยู่ผิด)",
}
_SITE_OFF = {"off", "0", "no", "false"}


def _site_link() -> tuple[booth.SiteLink | None, str | None]:
    """The check-in site (embassy-world-agent-preview) told of every saved face, or why not; (None, None) = turned off
    (BOOTH_SITE_URL=off). On by default: the address and key are the site's public ones (booth.SITE_URL), and the
    booth proves itself with a key made from GUEST_SYNC_KEY (booth.site_key) -- nothing new has to reach the booth."""
    url = os.getenv("BOOTH_SITE_URL", "").strip()
    if url.lower() in _SITE_OFF:
        return None, None
    url = url or booth.SITE_URL
    key = os.getenv("GUEST_SYNC_KEY", "").strip()
    if not key:
        return None, "ไม่มี GUEST_SYNC_KEY: ตู้บอกเว็บเช็กอินไม่ได้ว่าใครสแกนหน้าแล้ว"
    local = url.startswith(("http://127.0.0.1:", "http://localhost:"))
    if not (url.startswith("https://") or local):
        return None, "BOOTH_SITE_URL ต้องขึ้นต้นด้วย https:// — ไม่ส่งรายงานสแกนขึ้นเว็บ"
    anon = os.getenv("BOOTH_SITE_ANON", "").strip() or booth.SITE_ANON
    event = os.getenv("BOOTH_SITE_EVENT", "").strip() or booth.SITE_EVENT
    return booth.SiteLink(url, anon, booth.site_key(key), event), None


def _fields() -> dict[str, str]:
    return {key: os.getenv(setting, "").strip() for key, setting in booth.BLANKS.items()}


def _back() -> str | None:
    """BOOTH_RETURN_URL, if it is one the booth may send a screen to."""
    raw = os.getenv("BOOTH_RETURN_URL", "").strip()
    back = booth.return_url(raw)
    if raw and back is None:
        print("BOOTH_RETURN_URL ใช้ไม่ได้ (ต้องเป็น https:// หรือ http://127.0.0.1): %s" % raw)
    return back


# ---- the booth's screen ------------------------------------------------------------------------------
# Owner, 27 Nov 2026: "ตู้แสกน ถ้าเราไม่ parsec เข้าไปมันก็แนวตั้ง แต่ไม่เต็มจอ". The booth PC is a portrait
# touchscreen with no keyboard: the tab this used to open (and the check-in window) asked for F11, which only
# somebody on Parsec could press. Now the launcher opens the screen itself, full screen: a kiosk window of
# Chrome (else Edge, which every Windows 10/11 has) in a profile of its OWN, kept in this folder. Its own
# because with the everyday profile Chrome hands the URL to the browser already running and exits -- --kiosk
# is dropped and a tab opens (app/room_agent.py paid for that, 28 Oct). Always the SAME folder: the camera
# permission, the check-in kiosk's sign-in and its "this PC has the face booth" setting are kept there, granted
# once. With BOOTH_RETURN_URL the window opens the check-in page: it hands a guest to the booth in this same
# window (a form POST, scripts/check_kiosk_booth_flow.py) and the booth sends them back there -- full screen
# throughout. Staff leave it with Alt+F4 (a keyboard or Parsec); there is no button for that on the screen.

SCREEN_PROFILE = ROOT / "data" / "booth-screen"


def camera_file() -> Path:
    """Where staff's turn of the camera is kept: beside the kiosk profile, in the folder an update of the kit
    already keeps (docs/emma-scan-booth-rehearsal.md 0.1) -- and out of git (.gitignore data/booth-screen/)."""
    return SCREEN_PROFILE / "booth-camera.json"


SCREEN_BROWSERS = (
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
)
#: The crash-bubble pair: a window closed by force asks "restore pages?" on the next open. A swipe on a
#: touchscreen is "Back" and a pinch is a zoom nobody at the booth can undo. Translate: the PC's Chrome is
#: English and the pages are Thai. Autoplay: a guest handed over from check-in arrives by a navigation.
SCREEN_FLAGS = ("--kiosk", "--no-first-run", "--no-default-browser-check",
                "--hide-crash-restore-bubble", "--disable-session-crashed-bubble", "--noerrdialogs",
                "--disable-features=Translate", "--overscroll-history-navigation=0", "--disable-pinch",
                "--autoplay-policy=no-user-gesture-required")
#: Edge's own kiosk flag: full screen, not its "public browsing" window with an address bar.
EDGE_FLAGS = ("--edge-kiosk-type=fullscreen",)
#: Review 27 Nov, from Microsoft's kiosk-mode docs, NOT tried on a booth PC: Edge's kiosk runs an InPrivate session.
#: If it does, the booth's own profile keeps nothing from one start to the next -- the camera grant, the check-in
#: kiosk's sign-in, its "this PC has the face booth" -- the very things the profile exists to keep (SCREEN_PROFILE).
#: Edge's flags are left as they are (nothing here was measured); the fix is Chrome, which the booth always
#: picks first. --check says so as a [ !! ] line, the start says it in the terminal.
EDGE_WARNING = ("จอตู้จะเปิดด้วย Edge%s (%s) — โหมด kiosk ของ Edge อาจเป็น InPrivate: ทุกครั้งที่เปิดตู้อาจลืมสิทธิ์กล้อง "
                "การล็อกอินหน้าเช็กอิน และ \"เครื่องนี้มีตู้สแกนหน้า\" (ถามสิทธิ์กล้องต่อหน้าแขก) → ลง Google Chrome บนเครื่องตู้ "
                "(ตู้เลือก Chrome ก่อนเสมอ) · Edge may run its kiosk InPrivate: install Chrome")


def is_edge(browser: str) -> bool:
    return Path(browser).stem.lower() == "msedge"

# ---- the panel's size ---------------------------------------------------------------------------------------
# Owner, 27 Nov 2026, photos of the real booth (a tall portrait panel, ~50-55"): "ปรับ uxui ให้ตรงกับจอ 16:9 ปรับให้มัน
# ใหญ่และไม่แย่เหมือนในรูป" -- the check-in keypad, the notice and the scan circle all sat small in the middle with
# wide empty margins: the tips' three cards took about a third of the width where at 1080 px they take 70%, i.e.
# a page about 2160 px wide -- a 4K panel at Windows' 100%. The pages (this booth's, and the check-in kiosk's in the
# same window) were made and checked at 1080 x 1920. So the window is opened at a device scale factor that draws
# them at 1080 px across whatever the panel: --force-device-scale-factor, Chrome's and Edge's own switch, for this
# window's browser only (its own profile = its own process). It overrides Windows' scaling, so it is worked out
# from the panel's real pixels: short side / 1080, never below 1 (a 1080 panel is left exactly as it was: no flag).
# Not CSS zoom: both pages are laid out in vh/vw/vmin, which zoom does not scale with the rest.

#: The width the booth's pages were designed and tested at.
DESIGN_WIDTH = 1080
#: Never more than this (an 8K panel), never less than 1 when worked out (BOOTH_SCREEN_SCALE may ask less).
SCALE_MAX = 4.0


def panel_size() -> tuple[int, int] | None:
    """The primary display in real pixels (width, height as Windows shows it, portrait = taller), or None.
    Asked per-monitor DPI aware on this thread only, so Windows' scaling cannot report the scaled-down size;
    GDI's DESKTOPHORZRES/VERTRES (unscaled whatever the caller) when that call is not there."""
    if sys.platform != "win32":
        return None
    import ctypes

    try:
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    except (AttributeError, OSError):
        return None
    size = None
    try:
        set_ctx = user32.SetThreadDpiAwarenessContext
        set_ctx.restype, set_ctx.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        old = set_ctx(ctypes.c_void_p(-4))                  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        try:
            size = (int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))
        finally:
            if old:
                set_ctx(ctypes.c_void_p(old))
    except (AttributeError, OSError):
        size = None
    if not size or min(size) <= 0:
        try:
            hdc = user32.GetDC(0)
            try:
                size = (int(gdi32.GetDeviceCaps(hdc, 118)), int(gdi32.GetDeviceCaps(hdc, 117)))
            finally:
                user32.ReleaseDC(0, hdc)
        except (AttributeError, OSError):
            return None
    return size if size and min(size) > 0 else None


def _factor_text(f: float) -> str:
    return ("%.2f" % f).rstrip("0").rstrip(".")


def screen_scale(panel: tuple[int, int] | None = None) -> dict:
    """{"panel": [w, h] | None, "scale": factor | None, "how": auto/setting/off/unknown, "text": Thai for staff}.
    `scale` None = no flag at all (the window as it always opened)."""
    panel = panel if panel is not None else panel_size()
    raw = os.getenv("BOOTH_SCREEN_SCALE", "").strip().lower()
    out = {"panel": list(panel) if panel else None, "scale": None, "how": "auto", "text": ""}
    where = "จอหลัก %d×%d px" % tuple(panel) if panel else "ไม่รู้ขนาดจอ"
    if raw in ("off", "no", "false", "none"):
        out.update(how="off", text="%s · BOOTH_SCREEN_SCALE=off: ไม่ขยาย (เปิดแบบเดิม)" % where)
        return out
    if raw:
        try:
            factor = float(raw)
        except ValueError:
            factor = None
        if factor is not None and 0.5 <= factor <= SCALE_MAX:
            out.update(scale=None if factor == 1 else round(factor, 2), how="setting",
                       text="%s · BOOTH_SCREEN_SCALE=%s: ขยาย ×%s" % (where, raw, _factor_text(factor)))
            return out
        out["text"] = "BOOTH_SCREEN_SCALE=%s ใช้ไม่ได้ (ตัวเลข 0.5–%g หรือ off) — คิดจากจอแทน · " % (raw, SCALE_MAX)
    if not panel:
        out.update(how="unknown", text=out["text"] + "ไม่รู้ขนาดจอ: ไม่ขยาย (ตั้ง BOOTH_SCREEN_SCALE เองได้)")
        return out
    # Down to the hundredth, so the page is never narrower than the 1080 it was checked at; 1 or less = no flag.
    factor = min(SCALE_MAX, int(min(panel) * 100 / DESIGN_WIDTH) / 100.0)
    if factor <= 1.0:
        out["text"] += "%s: ไม่ขยาย (ขนาดที่ออกแบบไว้)" % where
    else:
        out.update(scale=factor, text=out["text"] + "%s: เปิดจอตู้ที่ ×%s = หน้ากว้าง %d px (ขนาดที่ออกแบบไว้)" % (
            where, _factor_text(factor), int(min(panel) / factor)))
    return out


def scale_flags(scale: dict | None = None) -> list[str]:
    scale = scale if scale is not None else screen_scale()
    return ["--force-device-scale-factor=%s" % _factor_text(scale["scale"])] if scale.get("scale") else []


def screen_wanted() -> bool:
    """BOOTH_KIOSK=off = the old way (a plain tab, or nothing beside the check-in kiosk)."""
    return os.getenv("BOOTH_KIOSK", "on").strip().lower() not in ("0", "off", "false", "no")


def screen_browser() -> str:
    """Chrome, else Edge; BOOTH_BROWSER names one explicitly."""
    chosen = os.getenv("BOOTH_BROWSER", "").strip().strip('"')
    for raw in ((chosen,) if chosen else SCREEN_BROWSERS):
        path = os.path.expandvars(raw)
        if path and "%" not in path and Path(path).is_file():
            return path
    return ""


def screen_windows(close: bool) -> int:
    """How many browser processes run in the booth's profile; with close=True they are closed -- politely
    first (a clean exit leaves no restore bubble), by force after 3 s. Found by the profile path in their
    command line, never by a remembered pid (a pid is reused; this launcher restarts)."""
    if sys.platform != "win32":
        return 0
    import base64

    profile = str(SCREEN_PROFILE).replace("'", "''")
    script = (
        "$d = '%s'; "
        "$p = @(Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
        "Where-Object { $_.CommandLine -and $_.CommandLine.Contains($d) }); "
        "if (%s) { "
        "foreach ($x in $p) { if ($x.CommandLine -notlike '*--type=*') { "
        "try { (Get-Process -Id $x.ProcessId -ErrorAction Stop).CloseMainWindow() | Out-Null } catch {} } }; "
        "for ($i = 0; $i -lt 30; $i++) { "
        "if (-not @($p | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }).Count) { break }; "
        "Start-Sleep -Milliseconds 100 }; "
        "foreach ($x in $p) { Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue } }; "
        "$p.Count" % (profile, "$true" if close else "$false"))
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
             base64.b64encode(script.encode("utf-16-le")).decode("ascii")],
            capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int((out.stdout or b"").decode("ascii", "replace").strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0


def prepare_screen_profile(where: Path | None = None) -> None:
    """The profile's own settings, read and written back (the camera permission granted there stays): a clean
    last exit (no "restore pages?"), no translate bubble, and nothing remembered from one guest for the next --
    no autofill of typed names, no "save password?" over the check-in kiosk's sign-in."""
    prefs = (where or SCREEN_PROFILE) / "Default" / "Preferences"
    try:
        data = json.loads(prefs.read_text(encoding="utf-8")) if prefs.is_file() else {}
        if not isinstance(data, dict):
            data = {}
        profile = data.setdefault("profile", {})
        profile["exit_type"] = "Normal"
        profile["exited_cleanly"] = True
        profile["password_manager_enabled"] = False
        data["credentials_enable_service"] = False
        data.setdefault("translate", {})["enabled"] = False
        autofill = data.setdefault("autofill", {})
        autofill.update({"enabled": False, "profile_enabled": False, "credit_card_enabled": False})
        prefs.parent.mkdir(parents=True, exist_ok=True)
        prefs.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError, AttributeError) as exc:
        print("ตั้งค่าโปรไฟล์ของจอตู้ไม่ได้ (%s) — จอยังเปิดได้" % type(exc).__name__)


def open_screen(url: str) -> str | None:
    """`url` full screen in the booth's own kiosk window (one window: an old one is closed first). The
    browser's name, or None when there is none to open it in."""
    browser = screen_browser()
    if not browser:
        return None
    screen_windows(close=True)
    SCREEN_PROFILE.mkdir(parents=True, exist_ok=True)
    prepare_screen_profile()
    scale = screen_scale()
    if BOOTH is not None:
        BOOTH.panel = dict({k: scale[k] for k in ("panel", "scale", "how")}, opened=True)
    print("จอตู้: %s" % scale["text"])
    if is_edge(browser):
        print("[ !! ] " + EDGE_WARNING % ("", browser))
    flags = (list(SCREEN_FLAGS) + scale_flags(scale) + (list(EDGE_FLAGS) if is_edge(browser) else []))
    detached = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen([browser, "--user-data-dir=%s" % SCREEN_PROFILE, *flags, url],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, creationflags=detached)
    except OSError as exc:
        print("เปิด %s ไม่ได้ (%s)" % (browser, exc))
        return None
    return Path(browser).stem


def show_screen(target: str, back: str | None) -> str:
    """The booth's screen at start: the check-in page (BOOTH_RETURN_URL) or the booth itself, full screen.
    What happened, for the test and the terminal."""
    if screen_wanted():
        name = open_screen(back or target)
        if name:
            if back:
                print("จอตู้: หน้าเช็กอิน (BOOTH_RETURN_URL) เต็มจอใน %s — ปุ่ม \"ให้ Emma จำหน้า\" พาแขกมาตู้ในหน้าต่างเดียวกัน"
                      % name)
            else:
                print("จอตู้: %s เต็มจอใน %s" % (target, name))
            print("ออกจากเต็มจอ: Alt+F4 (คีย์บอร์ด/Parsec) — ตู้ยังทำงานในหน้าต่างนี้ · "
                  "เปิดจอกลับ: ดับเบิลคลิก start-scan-booth.cmd อีกครั้ง")
            return "kiosk"
        print("ไม่พบ Chrome หรือ Edge — เปิดเต็มจอเองไม่ได้ (ตั้ง BOOTH_BROWSER=<path ของเบราว์เซอร์>)")
    if back:
        # One PC for check-in and the booth: the kiosk's browser opens the booth itself.
        # A second booth tab here would share the one scan and cancel a handed-over guest's.
        print("BOOTH_RETURN_URL ตั้งไว้: ไม่เปิดแท็บตู้เอง — หน้าเช็กอินจะเปิดให้เมื่อแขกกดปุ่ม")
        return "none"
    webbrowser.open(target)
    print("เปิดแท็บธรรมดาแล้ว — กด F11 ให้เต็มจอ")
    return "tab"


def _booth_answers(port: int) -> bool:
    """Is it a booth on `port` (a second launch), not some other program?"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/status" % port, timeout=2) as r:
            return "until" in json.loads(r.read() or b"{}")
    except (OSError, ValueError):
        return False


def _already_running(port: int, no_open: bool) -> int:
    """The port is taken: a booth already runs in another window (its screen closed with Alt+F4 -> open the screen
    again), or another program holds it. Nothing of this process's booth exists yet, and nothing is built here."""
    if not no_open and screen_wanted() and _booth_answers(port):
        # The address the running booth would use itself: this .env's BOOTH_RETURN_URL, else the booth.
        if open_screen(_back() or "http://127.0.0.1:%d/" % port):
            print("ตู้สแกนเปิดอยู่แล้วในอีกหน้าต่าง (พอร์ต %d) — เปิดจอตู้เต็มจอให้ใหม่แล้ว "
                  "ตู้ยังทำงานในหน้าต่างเดิม ปิดหน้าต่างนี้ได้" % port)
            return 0
    print("มีตู้สแกนเปิดอยู่แล้วที่พอร์ต %d — ใช้หน้าต่างนั้น (ปิดหน้าต่างเก่าก่อน ถ้าจะเปิดใหม่)" % port)
    return 1


def _port_taken(port: int) -> bool:
    """Something holds 127.0.0.1:`port`: the bind BoothServer would make fails. Instant either way (a GET to a
    closed port on Windows takes ~2 s to be refused)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # POSIX: a socket in TIME_WAIT is no booth; a listening one still refuses the bind
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        probe.close()


def check(port: int | None = None) -> int:
    """Everything a rehearsal needs from this machine, in one list. 0 = ready.

    `port`: the booth's (main passes --port). A booth already running there is left alone (review 27 Nov:
    start-scan-booth.cmd runs this first on every double-click, and it built a Booth over the running booth's
    store, asked the robot for up to PUSH_TIMEOUT_S and flushed the outbox beside the running booth's own
    flushes -- the Outbox's lock is per process): the robot and the queue are not asked from here then, and the
    lines say so. None = not looked at (the tests' own calls)."""
    bad = 0

    def line(ok: bool | None, text: str) -> None:
        nonlocal bad
        mark = {True: "[ ok ]", False: "[ !! ]", None: "[ -- ]"}[ok]
        if ok is False:
            bad += 1
        print("%s %s" % (mark, text))

    busy = port is not None and _port_taken(port)
    if busy and _booth_answers(port):
        line(None, "ตู้สแกนเปิดอยู่แล้วที่พอร์ต %d — ตรวจเครื่องนี้ต่อ แต่ไม่ถามหุ่นและไม่ส่งคิวซ้อนตู้ที่เปิดอยู่ "
                   "(ดูสถานะหุ่น/คิวที่มุม \"ทีมงาน\" บนจอตู้)" % port)
    elif busy:
        line(False, "พอร์ต %d มีโปรแกรมอื่นใช้อยู่ (หรือตู้ที่ไม่ตอบ) — ตู้จะเปิดไม่ได้: ปิดโปรแกรมนั้นก่อน "
                    "หรือเปิดตู้ด้วย --port อื่น · ไม่ถามหุ่นและไม่แตะคิวส่งจากหน้าต่างนี้" % port)

    line(faces.available(), "โมเดลใบหน้า (%s)" % faces.MODEL_TAG if faces.available()
         else "ไม่มีโมเดลใบหน้า: python scripts/fetch_face_model.py")
    until = None
    if not os.getenv("BOOTH_CONSENT_UNTIL", "").strip():
        line(False, "BOOTH_CONSENT_UNTIL ยังไม่ได้ตั้ง (วันที่ลบข้อมูลแขก เช่น 2027-12-02T00:00:00+07:00 = เก็บถึง 1 ธ.ค. 2570)")
    else:
        try:
            until = booth.parse_until(os.getenv("BOOTH_CONSENT_UNTIL", ""))
            line(True, "เก็บข้อมูลแขกถึง %s (BOOTH_CONSENT_UNTIL)" % booth.thai_date(until))
        except ValueError as exc:
            line(False, str(exc))
    raw = booth.policy_text()
    if raw is None:
        line(False, "ไม่มีข้อความแจ้ง %s" % booth.policy_path())
    else:
        # Checked with a stand-in date when the real one is missing: every problem in
        # one run (owner's first run, 23 Nov, saw three lines and not the fourth).
        stand_in = until or datetime.now(timezone.utc).astimezone() + timedelta(days=1)
        text, why = booth.notice(raw, stand_in, _fields())
        line(text is not None, "ข้อความแจ้งครบทุกช่อง" if text is not None else why)
    # A failure, not a note: the notice promises a withdrawal "at this booth".
    back = _back()
    line(True if back else None, "จบแล้วกลับไปหน้าเช็กอิน: %s" % back if back
         else "BOOTH_RETURN_URL ไม่ได้ตั้ง: ตู้ใช้เดี่ยวๆ ได้ แต่ปุ่มจากหน้าเช็กอินจะไม่กลับไปหน้าเช็กอินเอง")
    # The screen opens full screen by itself (owner 27 Nov): no browser = a tab and F11 on a PC with no keyboard.
    if not screen_wanted():
        line(None, "BOOTH_KIOSK=off: ตู้ไม่เปิดจอเต็มจอเอง (เปิดแท็บธรรมดา แล้วกด F11)")
    else:
        browser = screen_browser()
        if not browser:
            line(False, "ไม่พบ Chrome หรือ Edge: จอตู้เปิดเต็มจอเองไม่ได้ — ตั้ง BOOTH_BROWSER=<path ของเบราว์เซอร์>")
        elif is_edge(browser):
            # Not ready, though the screen does open: an unattended booth that forgets its camera grant asks for it
            # in front of the next guest, and a check-in page that forgets its sign-in stops at its login.
            line(False, EDGE_WARNING % (" ตามที่ตั้ง BOOTH_BROWSER" if os.getenv("BOOTH_BROWSER", "").strip() else "",
                                        browser))
        else:
            line(True, "จอตู้เปิดเต็มจอด้วย %s (โปรไฟล์ของตู้: %s)" % (Path(browser).stem, SCREEN_PROFILE))
        # The panel and the factor the window opens at (owner 27 Nov: everything sat small on the real panel).
        line(None, "ขนาดจอ: %s" % screen_scale()["text"])
    # The mounted camera's turn (owner 27 Nov: "กล่องต้องปรับไปอีก 90 องศา"): which, and from where. A note.
    raw_turn = os.getenv("BOOTH_CAMERA_ROTATE", "").strip()
    saved_turn = booth.load_camera_turn(camera_file())
    if raw_turn and booth.camera_turn(raw_turn) is None:
        line(False, "BOOTH_CAMERA_ROTATE=%s ใช้ไม่ได้ — 0 / 90 / 180 / 270 เท่านั้น" % raw_turn)
    elif saved_turn is not None:
        line(None, "ภาพกล้องหมุน %d° (ทีมงานตั้งบนเครื่องนี้ %s%s)" % (
            saved_turn, camera_file(), " — ใช้แทน BOOTH_CAMERA_ROTATE=%s" % raw_turn if raw_turn else ""))
    else:
        line(None, "ภาพกล้องหมุน %d° (%s) — หมุนเพิ่มได้ที่แผงทีมงานบนจอตู้ (ใส่ BOOTH_PIN)" % (
            booth.camera_turn(raw_turn) or 0, "BOOTH_CAMERA_ROTATE" if raw_turn else "ค่าเริ่มต้น"))
    # The PIN the booth's own pad can type (digits only): withdrawing a guest and turning the camera both ask for it.
    pin_why = booth.pin_problem(os.getenv("BOOTH_PIN", ""))
    if pin_why is None:
        line(True, "BOOTH_PIN ตั้งแล้ว (ถอนความยินยอมและหมุนภาพกล้องที่ตู้)")
    elif not os.getenv("BOOTH_PIN", "").strip():
        line(False, "BOOTH_PIN ยังไม่ได้ตั้ง: ถอนความยินยอมที่ตู้ไม่ได้ ทั้งที่ข้อความแจ้งสัญญาไว้ (และหมุนภาพกล้องบนจอไม่ได้)")
    else:
        line(False, "BOOTH_PIN ใช้ไม่ได้: %s — ตั้งเป็นเลข %d–%d หลัก" % ((pin_why,) + booth.PIN_DIGITS))
    # The souvenir photo: off is today's normal (a note, not a failure) until a notice that says a
    # photo is kept is approved (app/booth_photos.py).
    photos_why = booth_photos.why_off()
    if photos_why:
        line(None, "รูปที่ระลึก: ปิด — %s" % photos_why)
    else:
        frames = booth_photos.frames()
        line(bool(frames), "รูปที่ระลึก: เปิด (กรอบรูป %d แบบ)" % len(frames) if frames
             else "รูปที่ระลึก: เปิด แต่ไม่มีกรอบรูปที่ตรงกับ data/booth/frames/frames.json — ขั้นถ่ายรูปจะไม่มีกรอบให้เลือก")
        try:
            import PIL  # noqa: F401 -- the frames are drawn with Pillow
        except ImportError:
            line(False, "รูปที่ระลึก: ไม่มี Pillow — pip install pillow (หรือสร้างชุดตู้ใหม่)")
        printer = os.getenv("BOOTH_PHOTO_PRINTER", "").strip()
        line(None, "พิมพ์รูปที่ระลึกที่ %s" % printer if booth.printer_ready() else
             "ไม่มีเครื่องพิมพ์รูปที่ระลึก (BOOTH_PHOTO_PRINTER): ไม่มีปุ่มพิมพ์บนจอ")
    # The staff phone (owner 28 Nov): off is today's normal (a note), like the photo, until the notice says so.
    line(*booth_phone.check_line(SCREEN_PROFILE))
    # The phones' queue (owner 30 Nov): off is today's booth (a note), until the v4 notice is approved and switched on.
    line(*booth_queue.check_line())
    link, why = _link()
    if link is None:
        line(False, why)
    else:
        line(True, "ใบรับรองของหุ่น %s (ปัก sha256 %s…)" % (_cert_path().name, link.pin[:12]))
        # Not beside a booth that is running (or a port something else holds): no second Booth on its store.
        if until is not None and not busy:
            b = booth.Booth(until=until, station=os.getenv("BOOTH_STATION", "booth-1"), link=link,
                            fields=_fields())
            robot = b.check_robot(force=True)
            text = booth.ROBOT_STATES_TH.get(robot["state"], robot["state"])
            if robot["state"] == "ok" and robot.get("guests") is not None:
                text += " (มีแขกบนหุ่น %d คน)" % robot["guests"]
            line(robot["state"] == "ok", "%s — %s" % (os.getenv("GUEST_SYNC_URL", "").strip(), text))
            pending = b.outbox.pending()
            if pending:
                why = b.flush().get("error")
                line(None, "รอส่งถึงหุ่น %d รายการ (ส่งไม่ได้เพราะ: %s)" % (pending, why))
            else:
                line(True, "ไม่มีข้อมูลค้างส่ง")
            unreadable = list(b.outbox.folder.glob("*.bad")) if b.outbox.folder.is_dir() else []
            if unreadable:
                line(None, "ไฟล์คิวที่อ่านไม่ได้ %d ไฟล์ (ลบเองในรอบ purge ถัดไปขณะตู้เปิด)" % len(unreadable))
    # The project computer's copy (owner 29 Nov): sent only under a notice that says so (consent.ARCHIVE_VERSIONS).
    archive, archive_why = _archive_link()
    if booth.archive_on():
        if archive is None:
            line(False, archive_why or ("ข้อความแจ้ง %s บอกแขกว่าเก็บสำเนาที่คอมพิวเตอร์ของโครงการ แต่ยังไม่ได้ตั้ง "
                                        "GUEST_ARCHIVE_URL — สแกนได้ แต่สำเนา (รวมรูปสแกน) รออยู่ในตู้จนกว่าจะตั้ง" % booth.consent.EVENT_GUEST))
        elif until is not None and not busy:
            b = booth.Booth(until=until, station=os.getenv("BOOTH_STATION", "booth-1"), archive=archive,
                            fields=_fields())
            state = b.check_archive()
            line(state == "ok", "%s — %s" % (os.getenv("GUEST_ARCHIVE_URL", "").strip(), ARCHIVE_STATES_TH.get(state, state)))
            waiting = b.archive.pending()
            if waiting:
                why = b.flush_archive().get("error")
                left = b.archive.pending()
                line(None if not left else False if state == "ok" else None,
                     "รอส่งสำเนาถึงคอมของโครงการ %d รายการ%s" % (left, " (ส่งไม่ได้เพราะ: %s)" % why if left else " — ส่งแล้ว"))
    elif archive is not None or archive_why:
        line(None, "ตั้ง GUEST_ARCHIVE_URL ไว้ แต่ข้อความแจ้งที่ใช้อยู่ (%s) ไม่ได้บอกแขกเรื่องคอมของโครงการ — ไม่ส่งสำเนา"
             % booth.consent.EVENT_GUEST)
    line(*site_line(until, busy))
    line(*update_line())
    print()
    print("พร้อมซ้อม" if not bad else "ยังไม่พร้อม: แก้ %d ข้อที่มี [ !! ]" % bad)
    return 0 if not bad else 1


def site_text(state: str) -> str:
    if state in SITE_STATES_TH:
        return SITE_STATES_TH[state]
    if "Could not find the function" in state:
        return SITE_STATES_TH["not_found"]
    if state and state[0].isupper() and " " not in state:   # an exception's name: no answer
        return "ต่อเว็บเช็กอินไม่ได้ตอนนี้ (%s) — สแกนได้ตามปกติ รายงานรออยู่ในตู้แล้วส่งเองเมื่อต่อได้" % state
    return "เว็บเช็กอินตอบผิดปกติ (%s)" % state


def site_line(until, busy: bool) -> tuple[bool | None, str]:
    """--check's line on telling the check-in site who scanned (Booth.site): off, not set up, or what the site said to
    a probe that marks nobody -- and the reports still waiting. Not reaching it is a note: scans go on without it."""
    site, why = _site_link()
    if site is None:
        return (None, "รายงานสแกนขึ้นเว็บเช็กอิน: ปิด (BOOTH_SITE_URL=off)") if why is None else (False, why)
    if until is None or busy:
        return None, "รายงานสแกนขึ้นเว็บเช็กอิน: เปิด — %s (ไม่ได้ถามเว็บ: ตู้เปิดอยู่)" % site.url
    b = booth.Booth(until=until, station=os.getenv("BOOTH_STATION", "booth-1"), site=site, fields=_fields())
    state = b.check_site()
    waiting = b.site.pending()
    tail = ""
    if waiting:
        left = b.flush_site(force=True)["pending"] if state == "ok" else waiting
        tail = " · รอส่ง %d รายการ" % left if left else " · ส่งรายการที่ค้าง %d รายการแล้ว" % waiting
    if state == "ok":
        return True, "รายงานสแกนขึ้นเว็บเช็กอิน: %s%s" % (site_text(state), tail)
    return (False if state in ("unauthorized", "not_found") or "Could not find" in state else None,
            "รายงานสแกนขึ้นเว็บเช็กอิน: %s%s" % (site_text(state), tail))


def _updater():
    """scripts/booth_update.py (not a package: loaded by its path, as pack_scan_booth.py does)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("booth_update_for_app", ROOT / "scripts" / "booth_update.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def is_kit(root: Path = ROOT) -> bool:
    """An unzipped emma-scan-booth kit (its own python\\), not the repo: only a kit updates itself."""
    return (root / "python" / "python.exe").is_file() and not (root / ".git").exists()


def update_line(root: Path = ROOT, timeout: float = 10) -> tuple[bool | None, str]:
    """--check's line on updating by itself (scripts/booth_run.py): on or off, and whether the update site answers
    for this booth's key. Not reaching it is a note: the booth works without it, and a zip by hand still updates it."""
    if not is_kit(root):
        return None, "อัปเดตอัตโนมัติ: เฉพาะชุดตู้ (โฟลเดอร์ emma-scan-booth) — ที่นี่อัปเดตด้วย git"
    upd = _updater()
    base = upd.update_url(root)
    if base is None:
        return None, "อัปเดตอัตโนมัติ: ปิด (BOOTH_UPDATE_URL ใน .env) — อัปเดตด้วย update-scan-booth.cmd"
    key = upd.guest_key(root)
    if not key:
        return False, "อัปเดตอัตโนมัติ: ไม่มี GUEST_SYNC_KEY ใน .env — ตรวจลายเซ็นไม่ได้"
    here = upd.label(upd.installed_manifest(root))
    try:
        m = upd.remote_manifest(base, key, timeout=timeout)
    except upd.Refused as why:
        return False, "อัปเดตอัตโนมัติ: เว็บอัปเดตตอบ แต่ใช้กับตู้นี้ไม่ได้ — %s" % why
    except Exception as exc:  # noqa: BLE001 -- offline, DNS, a proxy: said, never a stop
        if getattr(exc, "code", None) in (401, 403):
            return False, ("อัปเดตอัตโนมัติ: เว็บอัปเดตไม่รับกุญแจของตู้นี้ — GUEST_SYNC_KEY ใน .env ไม่ตรงกับเครื่องที่ขึ้นเว็บ"
                           " (ตู้ใช้ได้ตามปกติ แต่จะไม่ได้อัปเดต)")
        return None, "อัปเดตอัตโนมัติ: ต่อเว็บอัปเดตไม่ได้ตอนนี้ (%s) — ตู้ใช้ได้ตามปกติ ลองใหม่เองทุก 10 นาที" % type(exc).__name__
    old = upd.installed_manifest(root)
    if old is not None and m["code"] == old.get("code"):
        return True, "อัปเดตอัตโนมัติ: เปิด — ตู้นี้เป็นรุ่นล่าสุดบนเว็บแล้ว %s" % here
    return True, "อัปเดตอัตโนมัติ: เปิด — ตู้นี้ %s · บนเว็บ %s (ตู้ลงเองตอนไม่มีแขก 2 นาที)" % (here, upd.label(m))


def list_guests() -> int:
    """Names on this booth, for a withdrawal: in this terminal only."""
    try:
        until = booth.parse_until(os.getenv("BOOTH_CONSENT_UNTIL", ""))
    except ValueError:
        until = datetime.now(timezone.utc).astimezone() + timedelta(days=1)
    rows = booth.Booth(until=until, link=None).guest_list()
    for r in rows:
        print("%s  ลงทะเบียน %s  หมดอายุ %s%s" % (r["name"], str(r["consent_at"])[:16], str(r["expires_at"])[:10],
                                               "  (ถอนแล้ว)" if r["revoked"] else ""))
    print("%d คน" % len(rows))
    return 0


def wipe() -> int:
    """The booth's own store, gone: for a booth PC that will not be opened again
    after the event, since its purge runs only while it is open."""
    try:
        until = booth.parse_until(os.getenv("BOOTH_CONSENT_UNTIL", ""))
    except ValueError:
        until = datetime.now(timezone.utc).astimezone() + timedelta(days=1)
    link, _why = _link()
    archive, _why = _archive_link()
    site, _why = _site_link()
    b = booth.Booth(until=until, link=link, archive=archive, site=site)
    if link is not None:
        b.flush()
    if archive is not None:
        b.flush_archive()
    if site is not None:
        b.flush_site(force=True)       # the last "สแกนแล้ว" to the check-in site; what cannot go is only fingerprints
    unsent = b.site.pending()
    out = b.wipe()
    if not out["ok"]:
        if out.get("archive_pending"):
            print("ยังมี %d รายการรอส่งถึงคอมของโครงการ — เปิด start-guest-archive.cmd บนคอมนั้นให้ส่งครบก่อน แล้วค่อยล้าง"
                  % out["archive_pending"])
        elif out.get("pending"):
            print("ยังมี %d รายการรอส่งถึงหุ่น — ต่อหุ่นให้ส่งครบก่อน (check-scan-booth.cmd) แล้วค่อยล้าง" % out["pending"])
        else:
            print(out.get("reason"))
        return 1
    print("ลบข้อมูลแขกบนเครื่องตู้แล้ว (%s) — ข้อมูลบนหุ่นยังอยู่จนถึงวันที่บนข้อความแจ้ง" % b.store)
    if unsent:
        print("รายงานสแกน %d รายการส่งขึ้นเว็บเช็กอินไม่ทัน ถูกลบไปด้วย — แขกกลุ่มนั้นตั้ง 'สแกนแล้ว' ใน Admin เองได้" % unsent)
    return 0


def main() -> int:
    global BOOTH
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--check", action="store_true", help="ตรวจเครื่องตู้ + การเชื่อมหุ่น แล้วจบ (ไม่เปิดกล้อง)")
    ap.add_argument("--new-key", action="store_true", help="สุ่ม GUEST_SYNC_KEY ใหม่ (พิมพ์ออกจอเท่านั้น)")
    ap.add_argument("--list", action="store_true", help="รายชื่อแขกบนตู้นี้ สำหรับการถอนความยินยอม")
    ap.add_argument("--wipe", action="store_true",
                    help="ลบข้อมูลแขกทั้งหมดบนเครื่องตู้ (หลังงาน ถ้าจะไม่เปิดตู้อีก) — หุ่นยังจำได้ตามวันของมันเอง")
    # booth_run.py's restart after an update: the screen the run before opened is still up (with --no-open).
    ap.add_argument("--restarted", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.new_key:
        print("GUEST_SYNC_KEY=%s" % secrets.token_urlsafe(32))
        print("ใส่บรรทัดนี้ใน .env ของเครื่องตู้ และใน .env ของ PC ที่ส่งค่าขึ้นหุ่น แล้วรัน: "
              "python scripts/robot_server.py secrets")
        return 0
    if args.check:
        return check(args.port)
    if args.list:
        return list_guests()
    if args.wipe:
        return wipe()

    if not faces.available():
        print("face models not found: python scripts/fetch_face_model.py")
        return 1
    try:
        until = booth.parse_until(os.getenv("BOOTH_CONSENT_UNTIL", ""))
    except ValueError as exc:
        print(exc)
        return 1
    # The port first, before anything is built (review 27 Nov): a second double-click on start-scan-booth.cmd used
    # to build a whole Booth on the running booth's own store, ask the robot (up to PUSH_TIMEOUT_S) and run purge()
    # -- a second process deleting guests' files under the first one's feet -- and only then find the port taken.
    # Binding IS the probe: instant, and nothing can take the port between a look and the bind (a GET to a closed
    # port on Windows takes ~2 s to be refused). Bound before the booth exists is fine: nothing is served until
    # serve_forever below, by which time BOOTH is set; a request meanwhile waits in the socket's backlog.
    try:
        server = BoothServer(("127.0.0.1", args.port), Handler)
    except OSError:
        return _already_running(args.port, args.no_open)
    raw = booth.policy_text()
    if raw is None:
        print("no approved notice in %s: guests cannot be scanned until the owner's words are there"
              % booth.policy_path())
    else:
        _text, why = booth.notice(raw, until, _fields())
        if why:
            print(why)
    settings.face_scan_pin = os.getenv("BOOTH_PIN", "").strip()
    link, why = _link()
    if why:
        print(why)
    archive, why = _archive_link()
    if why:
        print(why)
    if booth.archive_on():
        print("สำเนาไปคอมของโครงการ: %s" % (os.getenv("GUEST_ARCHIVE_URL", "").strip() if archive is not None
                                           else "ยังไม่ได้ตั้ง GUEST_ARCHIVE_URL — สำเนารออยู่ในตู้จนกว่าจะตั้ง"))
    elif archive is not None:
        print("ตั้ง GUEST_ARCHIVE_URL ไว้ แต่ข้อความแจ้ง %s ไม่ได้บอกแขก — ไม่ส่งสำเนา" % booth.consent.EVENT_GUEST)
    site, why = _site_link()
    print("รายงานสแกนขึ้นเว็บเช็กอิน: %s" % ("เปิด (%s)" % site.url if site is not None else why or "ปิด (BOOTH_SITE_URL=off)"))
    BOOTH = booth.Booth(until=until, station=os.getenv("BOOTH_STATION", "booth-1"), link=link,
                        fields=_fields(), back=_back(), camera_file=camera_file(), archive=archive, site=site)
    if BOOTH.camera_rotate or BOOTH.camera_rotate_env:
        print("ภาพกล้องหมุน %d° (%s)" % (BOOTH.camera_rotate, {"saved": "ทีมงานตั้งบนเครื่องนี้", "env": "BOOTH_CAMERA_ROTATE"}
                                         .get(BOOTH.camera_rotate_from, "ค่าเริ่มต้น")))
    print(booth.ROBOT_STATES_TH.get(BOOTH.check_robot(force=True)["state"], ""))
    gone = BOOTH.purge()
    if gone:
        print("removed %d guests past their consent" % gone)
    threading.Thread(target=_housekeeping, daemon=True).start()
    # The staff phone's two LAN listeners, only when phone mode is on (app/booth_phone.py); else nothing but 127.0.0.1.
    phone = booth_phone.serve(BOOTH, SCREEN_PROFILE)
    print("โทรศัพท์ทีมงาน: %s" % ("เปิด %s (ติดตั้งใบรับรอง %s, CA %s…)" % (
        phone["url"], phone["install_url"], phone["fingerprint"][:23]) if phone["on"] else "ปิด — %s" % phone["why"]))
    if phone["on"]:
        print(booth_queue.check_line(BOOTH.back)[1])
    target = "http://127.0.0.1:%d/" % args.port
    print("scan booth: %s  (consent until %s)" % (target, until.isoformat(timespec="minutes")))
    if settings.gemini_api_key:
        threading.Thread(target=voice.warm, daemon=True).start()
    # What the staff panel says about the screen until (and unless) this program opens it itself.
    scale = screen_scale()
    BOOTH.panel = dict({k: scale[k] for k in ("panel", "scale", "how")}, opened=bool(args.restarted and screen_wanted()))
    if args.restarted:
        print("ตู้เริ่มใหม่หลังอัปเดตอัตโนมัติ — จอเดิมยังเปิดอยู่ ไม่เปิดซ้ำ", flush=True)
    if not args.no_open:
        show_screen(target, BOOTH.back)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())
