"""
The scan booth's staff page: who registered at this booth, until when, who withdrew, what is still on
its way to Emma, and the souvenir photos kept with them.

Owner, 27 Nov 2026: "ทำหน้าหลังบ้านสำหรับดูด้วย". Before this the only list was the booth's terminal
(`booth_app.py --list`), which staff at a portrait touchscreen with no keyboard cannot reach.

    client/booth-admin.html    the page (127.0.0.1:8771/staff, on the booth itself or over Parsec)
    scripts/booth_app.py       serves it: `handle()` below is all it calls

What it reads, all on this machine, nothing written (except the session cookie it hands out):

* the consent records (`app.consent`, the booth's own people.json: Booth._configure points the
  process's store at data/faces/booth/);
* the booth's gallery (names only: whether this person's face numbers are still here), the scan
  pictures waiting in enrolled/<name>/ (deleted once Emma has the numbers) and the outbox (who is
  still waiting to reach Emma, a save or a withdrawal) -- the layout app/booth.py writes;
* the souvenir photos, through `app.booth_photos` when it exists (another module's store).

Rules this holds:

* **Staff only, and closed without a PIN.** The booth's BOOTH_PIN (the same .env value the withdraw
  panel uses) is posted once; what comes back is an HttpOnly, SameSite=Strict cookie holding an HMAC
  under a secret this process drew at start, over the PIN and the time it was issued -- never the PIN,
  and nothing a copied cookie can be turned back into it with. It ends SESSION_S after the last list
  (each list renews it), when the booth restarts, or when the PIN changes. No BOOTH_PIN = the page says
  so and opens nothing: an empty PIN must never compare equal to an empty guess (the withdraw road's
  review, 23 Nov).
* **Wrong PINs cost time**: PIN_TRIES, then LOCKOUT_S during which no PIN is even compared -- on ONE
  counter with the booth's other PIN doors, the withdrawal and the camera turn (face_scan's, under
  PIN_CLIENT "local": review 27 Nov, this page used to keep a count of its own, so a guesser had five
  tries a minute here and five more there). Only this machine can reach any of them (the Host check),
  so a per-client key would only hand a guesser more tries.
* **This machine only**: the Host must be 127.0.0.1/localhost (DNS rebinding) and an Origin, when a
  browser sends one, must be this page's own -- booth_app's `_own_page` rule, held here again so the
  page is shut even if it is wired in front of that check.
* **No guest's name in any log**: the booth's rule (server.log keeps no guest's name). Problems are
  logged by kind and exception type.
* **Photos only from the photo store's own list**: an id the store does not list right now is not
  served, so a link to a photo that was deleted or expired shows nothing.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app import booth, consent, face_scan

try:  # another module, built beside this one: the page works before it exists
    from app import booth_photos
except Exception as _exc:  # noqa: BLE001 -- ImportError, or the module failing at import
    booth_photos = None
    if not isinstance(_exc, ImportError):
        logging.getLogger("condo_voice.booth_admin").warning(
            "souvenir photos are unavailable: app.booth_photos failed to load (%s)", type(_exc).__name__)

logger = logging.getLogger("condo_voice.booth_admin")

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "client" / "booth-admin.html"

#: The page and everything under it. One prefix, so the cookie's Path covers all of it.
PREFIX = "/staff"
COOKIE = "emma_booth_staff"
#: A session ends this long after the page last fetched the list (each list renews it). The page
#: locks itself sooner when nobody touches it (its own idle timer): the booth's screen is public.
SESSION_S = 15 * 60
PIN_TRIES = face_scan.PIN_TRIES
LOCKOUT_S = face_scan.LOCKOUT_S
#: Whose wrong PINs these are on face_scan's counter: the booth's withdrawal and camera turn count under
#: the same key (app/booth.py, `client="local"`), so all of the booth's PIN doors add up to one lockout.
PIN_CLIENT = "local"
MAX_BODY = 4096
#: A photo larger than this is not one the photo store made.
MAX_PHOTO_BYTES = 25 * 1024 * 1024
#: The photo store's id list is read once per this many seconds at most (a list of 40 thumbnails
#: asks for 40 images in a burst).
PHOTO_IDS_TTL_S = 3.0

#: Drawn once per process: a cookie from before a restart is not a session after it.
_SECRET = secrets.token_bytes(32)

#: Tests replace these.
_clock = time.monotonic
_wall = time.time

_ids_cache: dict = {"at": -1e9, "ids": frozenset()}

_NO_CACHE = [("Cache-Control", "no-store"), ("X-Frame-Options", "DENY"),
             ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
             ("Content-Security-Policy", "frame-ancestors 'none'")]
#: The page's own policy: nothing from anywhere but this booth (the PC may be offline, and a page
#: that lists guests' names loads no one else's script). Inline style and script are the page; its type is the
#: check-in kiosk's, served by the booth program at /theme/ (font-src 'self', 27 Nov: the kiosk's theme).
PAGE_CSP = ("default-src 'none'; img-src 'self'; font-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class NotTheBooth(Exception):
    """This process's consent store is not the booth's: the machine's own staff store is never listed."""


# -- the PIN and the cookie ----------------------------------------------------------------------------

def _pin() -> str:
    """BOOTH_PIN from the booth's .env -- the value booth_app also gives the withdraw panel."""
    return (os.getenv("BOOTH_PIN") or "").strip()


def pin_set() -> bool:
    return bool(_pin())


def reset() -> None:
    """Forget wrong tries (tests; a booth restart does the same)."""
    face_scan.forget_pin_failures(PIN_CLIENT)
    _ids_cache.update(at=-1e9, ids=frozenset())


def check_pin(pin) -> dict:
    """{"ok": True} or why not: "no_pin" (the page stays shut), "wrong_pin" with the tries left before
    the wait, "locked" with the seconds left. While locked the PIN is not compared at all: a lockout
    that still answers the guess is no lockout. Counted on face_scan's counter with the booth's other
    PIN doors (PIN_CLIENT), compared with BOOTH_PIN as this page reads it."""
    real = _pin()
    if not real:
        return {"ok": False, "error": "no_pin"}
    try:
        face_scan._check_pin(pin if isinstance(pin, str) else "", PIN_CLIENT, expected=real)
    except face_scan.ScanError as exc:
        if exc.status == 429:                       # face_scan logged the lockout when it began
            return {"ok": False, "error": "locked", "wait_s": int(exc.wait_s or LOCKOUT_S)}
        left = exc.tries_left if exc.tries_left is not None else PIN_TRIES - 1
        logger.info("booth staff page: wrong PIN (%d of %d)", PIN_TRIES - left, PIN_TRIES)
        return {"ok": False, "error": "wrong_pin", "tries_left": left}
    logger.info("booth staff page unlocked")
    return {"ok": True}


def _sign(issued: int, pin: str) -> str:
    message = b"emma-booth-staff-v1|%d|" % issued + pin.encode("utf-8")
    return hmac.new(_SECRET, message, hashlib.sha256).hexdigest()


def cookie_value(now: float | None = None) -> str | None:
    """The session's value: when it was issued, and the HMAC over that and the PIN. None without a PIN."""
    pin = _pin()
    if not pin:
        return None
    issued = int(_wall() if now is None else now)
    return "%d.%s" % (issued, _sign(issued, pin))


def cookie_ok(value, now: float | None = None) -> bool:
    pin = _pin()
    if not pin or not isinstance(value, str) or "." not in value or len(value) > 200:
        return False
    issued_s, _, mac = value.partition(".")
    if not (issued_s.isdigit() and len(issued_s) <= 12):
        return False
    issued, now = int(issued_s), (_wall() if now is None else now)
    if issued > now + 5 or now - issued >= SESSION_S:
        return False
    return hmac.compare_digest(mac.encode("utf-8"), _sign(issued, pin).encode("utf-8"))


def _set_cookie(value: str) -> tuple[str, str]:
    return ("Set-Cookie", "%s=%s; Path=%s; Max-Age=%d; HttpOnly; SameSite=Strict" % (COOKIE, value, PREFIX, SESSION_S))


def _clear_cookie() -> tuple[str, str]:
    return ("Set-Cookie", "%s=; Path=%s; Max-Age=0; HttpOnly; SameSite=Strict" % (COOKIE, PREFIX))


def _cookie_from(headers: dict) -> str | None:
    for part in (headers.get("cookie") or "").split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key == COOKIE:
            return value
    return None


# -- what is on this booth ----------------------------------------------------------------------------

def _store(store=None) -> Path:
    """The booth's own folder (BOOTH.store), and only when this process's consent store is in it
    (Booth._configure). Otherwise NotTheBooth: data/faces/people.json holds colleagues' records."""
    folder = Path(store) if store is not None else booth.DEFAULT_STORE
    if consent.people_path().parent.resolve() != folder.resolve():
        raise NotTheBooth()
    return folder


def _when(value) -> datetime | None:
    return consent._when(value)


def _bkk(dt: datetime) -> datetime:
    return dt.astimezone(booth.BANGKOK)


_EN_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _day_labels(day: datetime, today: datetime) -> dict:
    d = _bkk(day).date()
    t = _bkk(today).date()
    if d == t:
        return {"en": "Today", "th": "วันนี้"}
    if d == t - timedelta(days=1):
        return {"en": "Yesterday", "th": "เมื่อวาน"}
    return {"en": "%s %d %s %d" % (_EN_DAYS[d.weekday()], d.day, booth._EN_MONTHS[d.month - 1], d.year),
            "th": "%d %s %d" % (d.day, booth._TH_MONTHS[d.month - 1], d.year + 543)}


def _clock_text(dt: datetime) -> str:
    return _bkk(dt).strftime("%H:%M")


def _long_en(dt: datetime) -> str:
    local = _bkk(dt)
    return "%d %s %d, %s" % (local.day, booth._EN_MONTHS[local.month - 1], local.year, local.strftime("%H:%M"))


def _gallery_names(folder: Path) -> tuple[set[str] | None, bool]:
    """(names whose face numbers are on this booth, readable). No file = nobody, and readable."""
    path = folder / "gallery.npz"
    if not path.is_file():
        return set(), True
    try:
        from app import faces

        return set(faces.Gallery.load(path).names), True
    except Exception as exc:  # noqa: BLE001 -- a damaged gallery is a note on the page, not a dead page
        logger.warning("booth staff page: the gallery could not be read (%s)", type(exc).__name__)
        return None, False


def _queue(folder: Path) -> tuple[dict[str, str], int, int]:
    """({name: "add" | "revoke"} for what is still on its way to Emma (a later entry wins), how many
    entries are waiting, how many set aside as unreadable). Only the kind and the name are read out;
    the vectors in an entry never leave this function."""
    box = folder / "outbox"
    if not box.is_dir():
        return {}, 0, 0
    waiting: dict[str, str] = {}
    files = sorted(box.glob("*.json"))
    for path in files:
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            kind, name = entry.get("kind"), (entry.get("doc") or {}).get("name")
        except (OSError, ValueError, AttributeError):
            continue                                       # the booth sets it aside on its next flush
        if kind in ("add", "revoke") and isinstance(name, str):
            waiting[name] = kind
    return waiting, len(files), len(list(box.glob("*.bad")))


def _shots(folder: Path, name: str) -> int:
    """Scan pictures still on this booth (only while the push waits: app/booth.py `_drop_shots`)."""
    base = (folder / "enrolled").resolve()
    try:
        person = (folder / "enrolled" / name).resolve()
    except (OSError, ValueError):
        return 0
    if person.parent != base or not person.is_dir():
        return 0
    return sum(1 for _ in person.glob("*.jpg"))


def _why_off(mod) -> str | None:
    """The photo store's own reason it keeps nothing (Thai, for staff), when it has one to give."""
    try:
        why = mod.why_off() if hasattr(mod, "why_off") else None
    except Exception:  # noqa: BLE001
        return None
    return why if isinstance(why, str) and why.strip() else None


def _photo_state() -> tuple[dict, list[dict]]:
    """({"enabled", "available", "error", "why_th"}, the photo store's list as it gives it). Never raises."""
    mod = booth_photos
    if mod is None:
        return {"enabled": False, "available": False, "error": None, "why_th": None}, []
    try:
        on = bool(mod.enabled())
    except Exception as exc:  # noqa: BLE001
        logger.warning("booth staff page: photo store did not say whether it is on (%s)", type(exc).__name__)
        return {"enabled": False, "available": True, "error": "unreadable", "why_th": None}, []
    if not on:
        return {"enabled": False, "available": True, "error": None, "why_th": _why_off(mod)}, []
    try:
        items = [p for p in (mod.list_photos() or []) if isinstance(p, dict)]
    except Exception as exc:  # noqa: BLE001
        logger.warning("booth staff page: photos could not be listed (%s)", type(exc).__name__)
        return {"enabled": True, "available": True, "error": "unreadable", "why_th": None}, []
    return {"enabled": True, "available": True, "error": None, "why_th": None}, items


def _frame_labels() -> dict[str, tuple[str, str]]:
    """{frame id: (English label, Thai label)} from the photo store, when it lists its frames."""
    try:
        listed = booth_photos.frames() if booth_photos is not None and hasattr(booth_photos, "frames") else []
        return {str(f["id"]): (str(f.get("label_en") or f["id"]), str(f.get("label_th") or ""))
                for f in listed or [] if isinstance(f, dict) and f.get("id")}
    except Exception as exc:  # noqa: BLE001 -- a frame without a label shows its id
        logger.warning("booth staff page: frame labels could not be read (%s)", type(exc).__name__)
        return {}


def _photo_view(p: dict, labels: dict) -> dict | None:
    pid = p.get("id")
    if not isinstance(pid, str) or not pid or len(pid) > 200:
        return None
    taken, until = _when(p.get("taken_at")), _when(p.get("expires_at"))
    frame = p.get("frame") if isinstance(p.get("frame"), str) else None
    frame_en, frame_th = labels.get(frame, (frame, None)) if frame else (None, None)
    return {"id": pid,
            "taken_at": p.get("taken_at") if isinstance(p.get("taken_at"), str) else None,
            "taken_en": _long_en(taken) if taken else None,
            "frame": frame, "frame_en": frame_en, "frame_th": frame_th or None,
            # the guest's own yes to the event screen (booth_photos `screen`); False when not said
            "screen": p.get("screen") is True,
            "until_en": booth.english_date(until) if until else None,
            "until_th": booth.thai_date(until) if until else None}


def list_json(store=None, now: datetime | None = None, booth_status: dict | None = None) -> dict:
    """The page's whole view: the counts, and one row per person (newest first) with their consent,
    where their face data is and their photos. `booth_status` = Booth.status() for why the queue waits."""
    now = now or datetime.now(timezone.utc).astimezone()
    folder = _store(store)
    problems: list[str] = []
    try:
        people = consent.load()
    except consent.Unreadable:
        logger.warning("booth staff page: the consent file could not be read")
        people, problems = {}, ["consent_unreadable"]
    on_booth, gallery_ok = _gallery_names(folder)
    if not gallery_ok:
        problems.append("gallery_unreadable")
    waiting, pending, unreadable = _queue(folder)
    if unreadable:
        problems.append("queue_unreadable")
    photos_on, photo_items = _photo_state()
    if photos_on.get("error"):
        problems.append("photos_unreadable")
    by_name: dict[str, list[dict]] = {}
    labels = _frame_labels() if photo_items else {}
    for item in photo_items:
        view, name = _photo_view(item, labels), item.get("name")
        if view is not None and isinstance(name, str) and name:
            by_name.setdefault(name, []).append(view)
    for shots in by_name.values():
        shots.sort(key=lambda v: v["taken_at"] or "")

    today = _bkk(now).date()
    rows, total, today_n, withdrawn, expired = [], 0, 0, 0, 0
    for name in set(people) | set(by_name):
        e = people.get(name) or {}
        agreed, until, gone = _when(e.get("consent_at")), _when(e.get("expires_at")), _when(e.get("revoked_at"))
        if gone is not None or e.get("revoked_at"):
            state = "withdrawn"
        elif not e or agreed is None:
            state = "no_record"
        elif until is None or until <= now:
            state = "expired"
        else:
            state = "kept"
        if agreed is not None:
            total += 1
            today_n += _bkk(agreed).date() == today
        withdrawn += state == "withdrawn"
        expired += state == "expired"
        queued = waiting.get(name)
        if queued == "revoke":
            sync = "withdraw_waiting"
        elif queued == "add":
            sync = "waiting"
        elif state == "withdrawn":
            sync = "told"
        elif state in ("kept", "expired"):
            sync = "synced"
        else:
            sync = "none"
        photos = by_name.get(name, [])
        when = agreed or gone or (_when(photos[-1]["taken_at"]) if photos else None)
        rows.append({
            "name": name, "state": state, "sync": sync,
            "consent_at": e.get("consent_at"), "expires_at": e.get("expires_at"), "revoked_at": e.get("revoked_at"),
            "agreed_en": _long_en(agreed) if agreed else None,
            "agreed_time": _clock_text(agreed) if agreed else None,
            "until_en": booth.english_date(until) if until else None,
            "until_th": booth.thai_date(until) if until else None,
            "withdrawn_en": _long_en(gone) if gone else None,
            "face_on_booth": (name in on_booth) if on_booth is not None else None,
            "shots": _shots(folder, name),
            "photos": photos,
            "day": _bkk(when).date().isoformat() if when else None,
            "_sort": when.timestamp() if when else float("-inf"),
        })
    rows.sort(key=lambda r: (r["_sort"], r["name"]), reverse=True)
    days: dict[str, dict] = {}
    for r in rows:
        r.pop("_sort")
        if r["day"] and r["day"] not in days:
            days[r["day"]] = _day_labels(datetime.fromisoformat(r["day"] + "T12:00:00+07:00"), now)
    status = booth_status or {}
    return {
        "ok": True,
        "now_en": _long_en(now),
        "now_time": _clock_text(now),
        "counts": {"total": total, "today": today_n, "withdrawn": withdrawn, "expired": expired,
                   "waiting": pending, "photos": sum(len(v) for v in by_name.values()) if photos_on["enabled"] else None},
        "photos": photos_on,
        "problems": problems,
        "robot": {"state": status.get("robot"), "th": status.get("robot_th") or None,
                  "push_error": status.get("push_error")} if status else None,
        "days": days,
        "guests": rows,
    }


# -- the photos ----------------------------------------------------------------------------------------

def _listed(photo_id) -> bool:
    """Only an id the photo store lists right now (cached PHOTO_IDS_TTL_S)."""
    if not isinstance(photo_id, str) or not photo_id or len(photo_id) > 200:
        return False
    now = _clock()
    if now - _ids_cache["at"] > PHOTO_IDS_TTL_S:
        state, items = _photo_state()
        ids = frozenset(p.get("id") for p in items if isinstance(p.get("id"), str)) if state["enabled"] else frozenset()
        _ids_cache.update(at=now, ids=ids)
    return photo_id in _ids_cache["ids"]


def image_type(data: bytes) -> str | None:
    """JPEG, PNG or WebP by their first bytes; anything else is not served as a picture."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def photo_bytes(photo_id) -> bytes | None:
    """The full photo, or None (not listed, gone, too large, not an image)."""
    if booth_photos is None or not _listed(photo_id):
        return None
    try:
        path = booth_photos.photo_path(photo_id)
        if path is None or not Path(path).is_file() or Path(path).stat().st_size > MAX_PHOTO_BYTES:
            return None
        data = Path(path).read_bytes()
    except Exception as exc:  # noqa: BLE001
        logger.warning("booth staff page: a photo could not be read (%s)", type(exc).__name__)
        return None
    return data if image_type(data) else None


def thumb_bytes(photo_id) -> bytes | None:
    if booth_photos is None or not _listed(photo_id):
        return None
    try:
        data = booth_photos.thumb_bytes(photo_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("booth staff page: a thumbnail could not be read (%s)", type(exc).__name__)
        return None
    return data if isinstance(data, bytes) and len(data) <= MAX_PHOTO_BYTES and image_type(data) else None


# -- the page and the door -----------------------------------------------------------------------------

def page_html() -> bytes:
    return PAGE.read_bytes()


def _own_page(headers: dict) -> bool:
    """booth_app's rule: this machine's own name in Host (a rebinding page re-resolved to 127.0.0.1 is
    its own origin to the browser), and an Origin, when there is one, of this page."""
    host_header = headers.get("host") or ""
    host = host_header.rsplit(":", 1)[0].strip("[]").lower()
    if host not in ("127.0.0.1", "localhost"):
        return False
    origin = headers.get("origin")
    return origin is None or urlsplit(origin).netloc == host_header


def _lower(headers) -> dict:
    try:
        items = headers.items()
    except AttributeError:
        return {}
    out: dict[str, str] = {}
    for key, value in items:
        out.setdefault(str(key).lower(), str(value))
    return out


def _json(status: int, doc: dict, extra=()) -> tuple[int, list, bytes]:
    body = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    return status, [("Content-Type", "application/json; charset=utf-8"), *_NO_CACHE, *extra], body


def _text(status: int, text: str) -> tuple[int, list, bytes]:
    return status, [("Content-Type", "text/plain; charset=utf-8"), *_NO_CACHE], text.encode("utf-8")


def handle(method: str, path: str, headers, body: bytes = b"", store=None,
           booth_status: dict | None = None) -> tuple[int, list[tuple[str, str]], bytes]:
    """One request to /staff or below: (status, header pairs, body). Header pairs, not a dict: a
    response can carry Set-Cookie. `store` = BOOTH.store; `booth_status` = BOOTH.status()."""
    route = urlsplit(path or "").path
    if route != PREFIX and not route.startswith(PREFIX + "/"):
        return _text(404, "not found")
    h = _lower(headers)
    if not _own_page(h):
        return _text(403, "forbidden")
    method = (method or "").upper()

    if route == PREFIX:
        if method != "GET":
            return _text(405, "method not allowed")
        try:
            page = page_html()
        except OSError:
            return _text(500, "client/booth-admin.html is missing")
        return 200, [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"),
                     ("X-Frame-Options", "DENY"), ("X-Content-Type-Options", "nosniff"),
                     ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", PAGE_CSP)], page

    if route == PREFIX + "/session":
        return _json(200, {"ok": True, "pin_set": pin_set(), "open": cookie_ok(_cookie_from(h))})

    if method == "POST":
        if len(body or b"") > MAX_BODY:
            return _json(413, {"ok": False, "error": "too_large"})
        if route == PREFIX + "/lock":
            return _json(200, {"ok": True}, [_clear_cookie()])
        if route == PREFIX + "/unlock":
            try:
                doc = json.loads(body or b"{}")
            except ValueError:
                doc = None
            if not isinstance(doc, dict):
                return _json(400, {"ok": False, "error": "bad_request"})
            verdict = check_pin(doc.get("pin"))
            if verdict["ok"]:
                return _json(200, {"ok": True, "session_s": SESSION_S}, [_set_cookie(cookie_value())])
            status = {"no_pin": 503, "locked": 429}.get(verdict["error"], 403)
            return _json(status, verdict)
        return _json(404, {"ok": False, "error": "not_found"})

    if method != "GET":
        return _text(405, "method not allowed")
    if not pin_set():
        return _json(503, {"ok": False, "error": "no_pin"})
    if not cookie_ok(_cookie_from(h)):
        return _json(401, {"ok": False, "error": "locked"}, [_clear_cookie()])

    if route == PREFIX + "/list":
        try:
            doc = list_json(store, booth_status=booth_status)
        except NotTheBooth:
            return _json(500, {"ok": False, "error": "not_the_booth"})
        # Each list renews the session: an open page stays open until its own idle lock.
        return _json(200, doc, [_set_cookie(cookie_value())])

    for kind, read in (("/thumb/", thumb_bytes), ("/photo/", photo_bytes)):
        if route.startswith(PREFIX + kind):
            data = read(unquote(route[len(PREFIX + kind):]))
            if data is None:
                return _text(404, "no such photo")
            return 200, [("Content-Type", image_type(data)), *_NO_CACHE], data
    return _json(404, {"ok": False, "error": "not_found"})
