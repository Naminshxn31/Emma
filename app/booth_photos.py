"""
The scan booth's souvenir photo: after the scan the guest may pose, pick a frame,
and have the framed picture kept -- printed for them, or shown on the event's
screen if they said yes to that (owner, 27 Nov 2026: "สุดท้ายเราอาจจะให้เขาโพสท่า
ถ่ายรูปได้ อาจจะมีกรอบรูปให้เลือกได้ จากนั้นก็ถ่าย แล้วเราอาจจะเอารูปนั้นไปปริ้นให้เขา
หรือเอาโชว์ขึ้นจอ ก็แล้วแต่ แต่อยากให้เก็บ").

**Off unless the words say so.** The notice a guest agrees to today
(data/policies/event-guest-v1.txt) promises the opposite: "the pictures ... are
deleted as soon as the data reaches the robot". A photo kept under it is a
photo kept against the words the guest read. So `enabled()` is true only when
BOOTH_KEEP_PHOTO is on in the booth's .env AND the notice in use
(`consent.EVENT_GUEST`) is one whose words cover a kept photo
(PHOTO_NOTICE_VERSIONS: v2, approved by the owner 28 Nov) AND that
file is there, carries the photo clause in both languages and no draft mark.
And `save` keeps a photo only for a name whose own consent record is live and
was given under such a notice: a v1 guest scanned yesterday did not agree to it.

**What is kept is what the notice says**: the framed picture (`compose`), one
JPEG, with no EXIF (re-encoded) -- never the raw shot. The name stays in
index.json; no file name is ever made from it (ids are random hex). It ends
on the consent's own `expires_at` (never later: `save` caps it), on withdrawal
(`delete_for`), or when the guest asks for only the photo to go (`delete`).

**Printing** reuses the sales room's road (app/tools/documents.py
`find_pdf_helper`: PDF_PRINT_EXE, else SumatraPDF where it installs itself),
which prints a JPEG as well as a PDF, silently. Nothing happens unless
BOOTH_PHOTO_PRINTER names a printer. No shell-verb fallback: on Windows that
opens the Photos app's print dialog -- a modal on the public screen.

Switching the booth to the v2 notice (owner's approval first) needs, measured
against the code on 27 Nov (1 and 2 done 28 Nov, the owner approved v2 in chat):

1. `consent.EVENT_GUEST = "event-guest-v2"`.
2. data/policies/event-guest-v2.draft.txt -> event-guest-v2.txt, its first
   line (the draft mark, with a blank nothing fills, so the booth refuses to
   open on it) removed. Keep event-guest-v1.txt: v1 records name those words.
3. The booth reads the new file by itself (`booth.policy_path()` is
   "<EVENT_GUEST>.txt"); BOOTH_KEEP_PHOTO=on in the booth's .env.
4. **The robot checks the version, and must be deployed first.** (Changed 28 Nov: the robot now keeps and
   purges guests by `consent.GUEST_VERSIONS` = v1 and v2 -- what is below was the code before that; it still has to
   REACH the robot before any booth switches.)
   `consent.record_witnessed` refuses any `consent_version != EVENT_GUEST`
   (the booth then sees "bad_consent" and queues the guest until fixed), and
   treats a record of another version as a colleague's ("taken"). And
   `guests.purge` counts as guests only records `== EVENT_GUEST`: with v2 the
   constant, every v1 guest's rows would be dropped as orphans at the next
   purge and their v1 records never purged at all -- kept past the date on
   their notice. Both need a set of guest versions (v1 and v2), not one.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from app import consent, faces

if TYPE_CHECKING:                  # Pillow is imported where it is used: the booth server starts without it
    from PIL import Image

logger = logging.getLogger("condo_voice.booth_photos")

ROOT = Path(__file__).resolve().parent.parent
#: The booth's own store (app/booth.py DEFAULT_STORE) / photos. `configure` for
#: a booth whose store is elsewhere (and for tests).
DEFAULT_FOLDER = ROOT / "data" / "faces" / "booth" / "photos"
#: The frames: overlays rendered by scripts/render_booth_frames.py, pinned in frames.json.
FRAMES_DIR = ROOT / "data" / "booth" / "frames"
#: Where the notices are. Not imported from app.booth: booth will call this
#: module (withdrawal, purge), and the two must not import each other.
POLICY_DIR = ROOT / "data" / "policies"

#: Notices whose words cover a kept souvenir photo. v1's say the pictures are deleted.
#: v4 (a draft, 30 Nov: app/booth_queue.py) keeps v3's photo clause word for word -- here before it is approved, so
#: that approving it cannot switch the photo off (the draft mark and EVENT_GUEST keep it off until then).
PHOTO_NOTICE_VERSIONS = frozenset({"event-guest-v2", "event-guest-v3", "event-guest-v4"})   # v3: v2 + the archive copy
#: Both must be in the notice file: the clause, in each language the guest can read it in.
PHOTO_CLAUSE = ("รูปที่ระลึก", "Souvenir photo")
#: The draft's first line. A notice carrying it is not approved, whatever its file is called.
DRAFT_MARK = "{draft_not_approved}"

BANGKOK = timezone(timedelta(hours=7))
_ID = re.compile(r"^[0-9a-f]{32}$")
#: What `purge` may sweep when the index does not name it: a photo, or a temp file of one or of the index.
_LEFTOVER = re.compile(r"^(?:[0-9a-f]{32}\.jpg|(?:[0-9a-f]{32}\.jpg|index\.json)\..+\.tmp)$")
#: Larger than the booth server's body limit is never a camera frame.
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
#: Photos one guest may keep: a tapped-twice button is not a reason for twenty.
MAX_PER_GUEST = 5
#: Prints of one photo. Paper does not come back (documents.py, "อะไรนะ 50").
MAX_PRINTS = 2
JPEG_QUALITY = 92
THUMB_SIZE = (432, 540)
LOCK_WAIT_S = 5.0
_BUSY = "ไฟล์รายการรูปที่ระลึกกำลังถูกเขียนอยู่ — ลองใหม่อีกครั้ง"
#: Printers that do not print: they open a "save as" dialog on the booth's screen.
_NOT_PAPER = ("print to pdf", "xps", "onenote", "fax")

_folder: Path = DEFAULT_FOLDER
_lock = threading.RLock()
_warned = [0.0]


class IndexUnreadable(ValueError):
    """index.json is there and cannot be read. Not an empty list: rewriting it
    from nothing would orphan every photo in it -- and a withdrawal could not
    find whose they are. Writers refuse; readers see no photos."""


def configure(folder: Path | str) -> None:
    """The booth's store is elsewhere (Booth(store=...)): its photos go with it."""
    global _folder
    _folder = Path(folder)


def folder() -> Path:
    return _folder


def index_path() -> Path:
    return _folder / "index.json"


# -- is it on ------------------------------------------------------------------------

def _switch_on() -> bool:
    """BOOTH_KEEP_PHOTO in the booth's .env (read like every BOOTH_* setting:
    scripts/booth_app.py's os.getenv). Off unless said."""
    return os.getenv("BOOTH_KEEP_PHOTO", "").strip().lower() in ("1", "on", "true", "yes")


def why_off() -> str | None:
    """None when photos may be kept; else why not, in Thai, for the staff."""
    if not _switch_on():
        return "BOOTH_KEEP_PHOTO ไม่ได้เปิด — ไม่เก็บรูปที่ระลึก"
    version = consent.EVENT_GUEST
    if version not in PHOTO_NOTICE_VERSIONS or "draft" in version:
        return ("ข้อความแจ้งที่ใช้อยู่ (%s) ไม่ได้บอกแขกว่าเก็บรูป — ไม่เก็บรูปที่ระลึก "
                "จนกว่าจะเปลี่ยนเป็นฉบับที่อนุมัติแล้ว" % version)
    try:
        text = (POLICY_DIR / ("%s.txt" % version)).read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return "ไม่มีข้อความแจ้ง %s.txt — ไม่เก็บรูปที่ระลึก" % version
    if DRAFT_MARK in text:
        return "ข้อความแจ้ง %s ยังเป็นร่าง — ไม่เก็บรูปที่ระลึก" % version
    if not all(word in text for word in PHOTO_CLAUSE):
        return "ข้อความแจ้ง %s ไม่มีหัวข้อรูปที่ระลึก — ไม่เก็บรูปที่ระลึก" % version
    return None


def enabled() -> bool:
    return why_off() is None


# -- frames -------------------------------------------------------------------------

def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=4)
def _frames_at(manifest: str, stamp: tuple) -> tuple[dict, ...]:
    """The pinned frames, verified once per change of the files (`stamp`)."""
    base = Path(manifest).parent
    try:
        doc = json.loads(Path(manifest).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("no readable frames.json in %s -- no souvenir frames", base)
        return ()
    font = doc.get("font") or {}
    font_path = base / str(font.get("file") or "")
    font_ok = font_path.is_file() and _sha(font_path) == font.get("sha256")
    if not font_ok:
        logger.warning("the frames' font is missing or not the pinned one -- no souvenir frames")
        return ()
    out = []
    for f in doc.get("frames") or []:
        try:
            path = base / str(f["file"])
            if Path(f["file"]).name != f["file"] or not path.is_file() or _sha(path) != f["sha256"]:
                logger.warning("frame %r is missing or not the pinned file -- left out", f.get("id"))
                continue
            x, y, w, h = (int(v) for v in f["window"])
            out.append({"id": str(f["id"]), "label_en": str(f["label_en"]), "label_th": str(f["label_th"]),
                        "overlay": path, "window": (x, y, w, h), "date": dict(f.get("date") or {}),
                        "background": str(f.get("background") or "#02050D"),
                        "size": tuple(int(v) for v in doc["size"]), "font": font_path})
        except (KeyError, TypeError, ValueError):
            logger.warning("frame entry %r is malformed -- left out", f.get("id") if isinstance(f, dict) else f)
    return tuple(out)


def _all_frames() -> tuple[dict, ...]:
    manifest = FRAMES_DIR / "frames.json"
    try:
        stamp = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(FRAMES_DIR.iterdir()))
    except OSError:
        return ()
    return _frames_at(str(manifest), stamp)


def frames() -> list[dict]:
    """[{id, label_en, label_th, overlay (Path), window (x, y, w, h)}] -- only frames
    whose file is the pinned one."""
    return [{"id": f["id"], "label_en": f["label_en"], "label_th": f["label_th"],
             "overlay": f["overlay"], "window": f["window"]} for f in _all_frames()]


def _frame(frame_id) -> dict | None:
    return next((f for f in _all_frames() if f["id"] == frame_id), None)


# -- compose ------------------------------------------------------------------------

_EN_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December")


def date_text(when: datetime, fmt: str) -> str:
    """The photo's own date, in Bangkok (the booth PC may be set to any zone)."""
    day = when.astimezone(BANGKOK)
    if fmt == "dots":
        return "%02d.%02d.%d" % (day.day, day.month, day.year)
    return "%d %s %d" % (day.day, _EN_MONTHS[day.month - 1], day.year)


@lru_cache(maxsize=16)
def _font(path: str, size: int, weight: int, opsz: float):
    from PIL import ImageFont

    font = ImageFont.truetype(path, size)
    try:
        axes = font.get_variation_axes()
        values = []
        for axis in axes:
            name = axis.get("name")
            name = name.decode("ascii", "replace") if isinstance(name, bytes) else str(name)
            # An axis the font does not have is simply not in the list (Jost has Weight only:
            # `opsz` then changes nothing); one it has that is not named here keeps its default.
            wanted = {"Weight": weight, "Optical size": opsz}.get(name, axis.get("default"))
            values.append(max(axis["minimum"], min(axis["maximum"], wanted)))
        font.set_variation_by_axes(values)
    except (OSError, AttributeError, KeyError):
        pass                         # a static font: its one weight
    return font


def _draw_tracked(draw, x: float, y: float, text: str, font, fill, tracking: float, anchor: str) -> None:
    """Text with letter-spacing (Pillow has none), anchored like Pillow: l/m/r + s (baseline)."""
    widths = [font.getlength(ch) for ch in text]
    total = sum(widths) + tracking * max(0, len(text) - 1)
    x -= {"l": 0.0, "m": total / 2, "r": total}.get(anchor[:1], 0.0)
    for ch, width in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=fill, anchor="l" + (anchor[1:2] or "s"))
        x += width + tracking


def _decode(image_bytes) -> "Image.Image":
    from PIL import Image, ImageOps

    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes or len(image_bytes) > MAX_BYTES:
        raise ValueError("bad_image")
    try:
        img = Image.open(io.BytesIO(bytes(image_bytes)))
        if img.format not in ("JPEG", "PNG", "WEBP") or img.width * img.height > MAX_PIXELS:
            raise ValueError("bad_image")
        img.load()
        img = ImageOps.exif_transpose(img)
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("bad_image") from None
    return img.convert("RGB")


def compose(jpeg_bytes, frame_id, *, when: datetime | None = None) -> bytes:
    """The photo with the frame drawn over it, as a JPEG: what is printed, shown
    and kept. The date line is the photo's own (`when`, default now), drawn here.
    ValueError("bad_frame") / ValueError("bad_image")."""
    from PIL import Image, ImageDraw, ImageOps

    frame = _frame(frame_id)
    if frame is None:
        raise ValueError("bad_frame")
    photo = _decode(jpeg_bytes)
    size = frame["size"]
    x, y, w, h = frame["window"]
    canvas = Image.new("RGB", size, frame["background"])
    # Faces sit a little above the middle of a camera frame.
    canvas.paste(ImageOps.fit(photo, (w, h), Image.Resampling.LANCZOS, centering=(0.5, 0.45)), (x, y))
    with Image.open(frame["overlay"]) as overlay:
        canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay.convert("RGBA").resize(size))
    spec = frame["date"]
    if spec:
        font = _font(str(frame["font"]), int(spec.get("size", 30)), int(spec.get("weight", 300)),
                     float(spec.get("opsz", 14)))
        text = date_text(when or datetime.now(timezone.utc), str(spec.get("format", "long")))
        if spec.get("case") == "upper":                  # "27 NOVEMBER 2026", letter-spaced like the kiosk's eyebrow
            text = text.upper()
        size_px = float(spec.get("size", 30))
        _draw_tracked(ImageDraw.Draw(canvas), float(spec["x"]), float(spec["y"]), text, font,
                      spec.get("color", "#F4F7FF"), float(spec.get("tracking", 0)) * size_px,
                      str(spec.get("anchor", "ls")))
    out = io.BytesIO()
    # 4:4:4 -- thin light type on the night-sky mat smears at 4:2:0.
    canvas.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY, subsampling=0, optimize=True)
    return out.getvalue()


# -- the index ----------------------------------------------------------------------

def _read_index() -> list[dict]:
    """Every entry. [] only when there is no file; IndexUnreadable otherwise."""
    path = index_path()
    raw = None
    for attempt in range(10):
        try:
            raw = path.read_bytes()
            break
        except FileNotFoundError:
            return []
        except PermissionError:          # Windows, mid os.replace (consent.load's measurement)
            if attempt == 9:
                raise IndexUnreadable("index.json cannot be read") from None
            time.sleep(0.02)
        except OSError:
            raise IndexUnreadable("index.json cannot be read") from None
    try:
        doc = json.loads(raw.decode("utf-8"))
        photos = doc["photos"]
        if not isinstance(photos, list) or not all(isinstance(e, dict) and _ID.match(str(e.get("id")))
                                                    for e in photos):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise IndexUnreadable("index.json is damaged") from None
    return photos


def _write_index(photos: list[dict]) -> None:
    data = json.dumps({"version": 1, "photos": photos}, ensure_ascii=False, indent=1).encode("utf-8")
    faces.write_atomically(index_path(), lambda fh: fh.write(data))


class _Writing:
    """This process's threads (RLock) and other processes (the booth's --list /
    --wipe, a back office): `faces.file_lock` on index.json. Not re-entrant
    across handles, so nothing below takes it twice."""

    def __enter__(self):
        _lock.acquire()
        try:
            _folder.mkdir(parents=True, exist_ok=True)
            self._held = faces.file_lock(index_path(), LOCK_WAIT_S, _BUSY)
            self._held.__enter__()
        except BaseException:
            _lock.release()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self._held.__exit__(*exc)
        finally:
            _lock.release()
        return False


def _when(value) -> datetime | None:
    return consent._when(value)


def _ended(entry: dict, now: datetime) -> bool:
    ends = _when(entry.get("expires_at"))
    return ends is None or ends <= now


def _photo_file(photo_id: str) -> Path:
    return _folder / ("%s.jpg" % photo_id)


def _unreadable_once(exc: Exception) -> None:
    if time.monotonic() - _warned[0] > 60.0:
        _warned[0] = time.monotonic()
        logger.warning("souvenir photo index: %s -- no photo is listed or written until it is fixed", exc)


def _public(entry: dict) -> dict:
    return {"id": entry["id"], "name": entry.get("name"), "taken_at": entry.get("taken_at"),
            "frame": entry.get("frame"), "expires_at": entry.get("expires_at"),
            "screen": entry.get("screen") is True}


def list_photos() -> list[dict]:
    """[{id, name, taken_at, frame, expires_at, screen}], oldest first. A photo past its
    date is not listed even before the next purge. `screen` = the guest said yes
    to the event screen; nothing else may put it there."""
    now = datetime.now(timezone.utc)
    try:
        photos = _read_index()
    except IndexUnreadable as exc:
        _unreadable_once(exc)
        return []
    return sorted((_public(e) for e in photos if not _ended(e, now)), key=lambda e: str(e["taken_at"]))


def _entry(photo_id) -> dict | None:
    if not isinstance(photo_id, str) or not _ID.match(photo_id):
        return None
    try:
        photos = _read_index()
    except IndexUnreadable as exc:
        _unreadable_once(exc)
        return None
    entry = next((e for e in photos if e.get("id") == photo_id), None)
    if entry is None or _ended(entry, datetime.now(timezone.utc)):
        return None
    return entry


def photo_path(photo_id) -> Path | None:
    """The framed JPEG, or None: an id that is not one, past its date, deleted, or
    a file that is no longer the bytes that were saved."""
    entry = _entry(photo_id)
    if entry is None:
        return None
    path = _photo_file(entry["id"])
    try:
        if _sha(path) != entry.get("sha256"):
            logger.warning("souvenir photo %s is not the file that was saved -- not served", entry["id"])
            return None
    except OSError:
        return None
    return path


def thumb_bytes(photo_id) -> bytes | None:
    """A small JPEG of it (432x540), for a list on a page."""
    from PIL import Image

    path = photo_path(photo_id)
    if path is None:
        return None
    try:
        with Image.open(path) as img:
            img = img.convert("RGB")
            img.thumbnail(THUMB_SIZE, Image.Resampling.LANCZOS)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=82)
            return out.getvalue()
    except OSError:
        return None


# -- keep, delete -------------------------------------------------------------------

def save(name, jpeg_bytes, frame_id, *, expires_at, screen: bool = False,
         now: datetime | None = None) -> dict:
    """Frame the shot and keep it for `name` until `expires_at` (their consent's).
    {"ok": True, "id", "taken_at", "frame", "expires_at", "screen"} or
    {"ok": False, "error": off | no_consent | consent_unreadable | bad_expiry |
    bad_frame | bad_image | too_many | busy | index_unreadable | write_failed}."""
    if not enabled():
        return {"ok": False, "error": "off"}
    now = (now or datetime.now(timezone.utc)).astimezone(BANGKOK)
    if not isinstance(name, str) or not name.strip():
        return {"ok": False, "error": "no_consent"}
    try:
        record = consent.load().get(name)
    except consent.Unreadable:
        return {"ok": False, "error": "consent_unreadable"}
    # Their own live record, given under words that cover a photo: not a v1
    # guest's, not a withdrawn one, not one the robot refused (booth forgets it).
    if (not record or record.get("consent_version") not in PHOTO_NOTICE_VERSIONS
            or consent.status(name, now=now, people={name: record}) != consent.OK):
        return {"ok": False, "error": "no_consent"}
    if isinstance(expires_at, datetime):
        expires_at = expires_at.isoformat()
    ends, theirs = _when(expires_at), _when(record.get("expires_at"))
    if ends is None or theirs is None or ends <= now:
        return {"ok": False, "error": "bad_expiry"}
    ends = min(ends, theirs)                     # never outlives the face data
    try:
        framed = compose(jpeg_bytes, frame_id, when=now)
    except ValueError as exc:
        return {"ok": False, "error": "bad_frame" if str(exc) == "bad_frame" else "bad_image"}
    entry = {"id": secrets.token_hex(16), "name": name, "taken_at": now.isoformat(timespec="seconds"),
             "frame": frame_id, "expires_at": ends.isoformat(timespec="seconds"), "screen": screen is True,
             "consent_version": record.get("consent_version"),
             "sha256": hashlib.sha256(framed).hexdigest(), "prints": 0}
    try:
        with _Writing():
            photos = _read_index()
            if sum(1 for e in photos if e.get("name") == name and not _ended(e, now)) >= MAX_PER_GUEST:
                return {"ok": False, "error": "too_many"}
            path = _photo_file(entry["id"])
            faces.write_atomically(path, lambda fh: fh.write(framed))
            try:
                _write_index(photos + [entry])
            except BaseException:
                path.unlink(missing_ok=True)
                raise
    except faces.LockBusy:
        return {"ok": False, "error": "busy"}
    except IndexUnreadable as exc:
        _unreadable_once(exc)
        return {"ok": False, "error": "index_unreadable"}
    except OSError as exc:
        logger.warning("a souvenir photo could not be written: %s", type(exc).__name__)
        return {"ok": False, "error": "write_failed"}
    logger.info("souvenir photo kept (frame %s, until %s)", frame_id, entry["expires_at"])
    return {"ok": True, **_public(entry)}


def set_screen(photo_id, allowed) -> dict:
    """The guest's answer to "show it on the event screen?". Only JSON true is a yes."""
    try:
        with _Writing():
            photos = _read_index()
            entry = next((e for e in photos if e.get("id") == photo_id), None)
            if entry is None or _ended(entry, datetime.now(timezone.utc)):
                return {"ok": False, "error": "not_found"}
            entry["screen"] = allowed is True
            _write_index(photos)
    except faces.LockBusy:
        return {"ok": False, "error": "busy"}
    except IndexUnreadable:
        return {"ok": False, "error": "index_unreadable"}
    return {"ok": True, "screen": allowed is True}


def _remove(photos: list[dict], gone: list[dict]) -> int:
    """Under _Writing: the index without `gone` first (no longer served), then the files.
    A file Windows will not let go of (being printed) is a stray `purge` removes."""
    ids = {e["id"] for e in gone}
    _write_index([e for e in photos if e["id"] not in ids])
    for photo_id in ids:
        try:
            _photo_file(photo_id).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("a souvenir photo file could not be removed yet (%s) -- purge retries",
                           type(exc).__name__)
    return len(ids)


def delete_for(name) -> int:
    """Withdrawal: every photo of `name`. How many. IndexUnreadable / faces.LockBusy
    (ValueErrors) when it cannot be done: a withdrawal must not look done when it is not."""
    if not isinstance(name, str) or not name:
        return 0
    with _Writing():
        photos = _read_index()
        gone = [e for e in photos if e.get("name") == name]
        removed = _remove(photos, gone) if gone else 0
    if removed:
        logger.info("souvenir photos removed on withdrawal: %d", removed)
    return removed


def delete(photo_id) -> bool:
    """One photo, on the guest's word (the notice offers deleting the photo alone)."""
    if not isinstance(photo_id, str) or not _ID.match(photo_id):
        return False
    with _Writing():
        photos = _read_index()
        gone = [e for e in photos if e.get("id") == photo_id]
        return bool(gone) and _remove(photos, gone) == 1


def purge(now: datetime | None = None, *, people: dict | None = None) -> int:
    """Past their date: gone. With `people` (the booth's consent.load()), also every
    photo whose guest has no live record any more (withdrawn, refused by the
    robot, expired, forgotten). And files the index does not name: a save that
    died between its two writes, a file that was busy at a delete, temp files.
    How many photos were removed. Never refuses on the switch: deleting is
    always allowed."""
    now = now or datetime.now(timezone.utc)
    if not _folder.is_dir():
        return 0

    def lapsed(entry: dict) -> bool:
        if _ended(entry, now):
            return True
        if people is None:
            return False
        name = entry.get("name")
        return consent.status(name, now=now, people=people) != consent.OK if isinstance(name, str) else True

    try:
        with _Writing():
            photos = _read_index()
            gone = [e for e in photos if lapsed(e)]
            removed = _remove(photos, gone) if gone else 0
            named = {"%s.jpg" % e["id"] for e in photos if e not in gone}
            for leftover in _folder.iterdir():
                # Only names this module makes (a photo, write_atomically's temp files):
                # a folder configured wrongly must not lose anybody else's JPEGs.
                if leftover.name in named or not leftover.is_file() or not _LEFTOVER.match(leftover.name):
                    continue
                try:
                    leftover.unlink()
                    removed += leftover.suffix == ".jpg"
                except OSError:
                    pass
    except (IndexUnreadable, faces.LockBusy) as exc:
        logger.warning("souvenir photo purge skipped: %s", type(exc).__name__)
        return 0
    if removed:
        logger.info("souvenir photo purge: %d removed", removed)
    return removed


# -- print --------------------------------------------------------------------------

def print_photo(photo_id) -> dict:
    """One copy to BOOTH_PHOTO_PRINTER. {"ok", "hardware": "sent" | "failed", "error"}.
    "sent" = the spooler took it (like venue devices: sent is not printed). Never raises."""
    def failed(error: str) -> dict:
        return {"ok": False, "hardware": "failed", "error": error}

    printer = os.getenv("BOOTH_PHOTO_PRINTER", "").strip()
    if not printer:
        return failed("off")
    if any(word in printer.lower() for word in _NOT_PAPER):
        return failed("not_a_paper_printer")
    from app.config import settings

    if not settings.print_enabled:
        return failed("off")
    entry = _entry(photo_id)
    path = photo_path(photo_id)
    if entry is None or path is None:
        return failed("not_found")
    if int(entry.get("prints") or 0) >= MAX_PRINTS:
        return failed("too_many")
    if not sys.platform.startswith("win"):
        return failed("windows_only")
    from app.tools.documents import find_pdf_helper

    helper = find_pdf_helper()
    if not helper:
        return failed("no_print_helper")     # SumatraPDF / PDF_PRINT_EXE
    try:
        subprocess.run([helper, "-print-to", printer, "-print-settings", "fit", "-silent", str(path.resolve())],
                       check=True, capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return failed("timeout")
    except (OSError, subprocess.SubprocessError) as exc:
        return failed(type(exc).__name__)
    try:
        with _Writing():
            photos = _read_index()
            for e in photos:
                if e.get("id") == photo_id:
                    e["prints"] = int(e.get("prints") or 0) + 1
            _write_index(photos)
    except (IndexUnreadable, faces.LockBusy, OSError) as exc:
        logger.warning("a print was sent but not counted: %s", type(exc).__name__)
    return {"ok": True, "hardware": "sent", "error": None}
