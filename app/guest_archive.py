"""
The project computer's copy of the booth's guests: the face numbers, the name, the consent record and the scan
pictures. Owner, 29 Nov 2026: "ให้ส่งมาที่เครื่องนี้ด้วย จะได้เก็บไว้ด้วย" -- asked which, "ค่าใบหน้า+ชื่อ+รูปสแกน".

    app/booth.py                  queues each save and withdrawal for this computer (its own outbox, beside the robot's)
    app/guest_archive_server.py   the HTTPS door the booth posts to
    scripts/guest_archive.py      runs that door on this computer; also `list`, `purge`, `revoke`, `check`
    data/faces/archive/           where it lands: one folder per guest, "<date>_<time> <name>"

Rules this holds:

* **Only guests who agreed to it.** A record whose notice is not in consent.ARCHIVE_VERSIONS is refused
  ("not_agreed"), whatever the booth sends: v1 and v2 said the face data stays on the booth and the robot, and that
  the pictures are deleted once the robot has the data. The booth checks the same thing before it queues; this is
  the second check, on the machine that would keep it.
* **A copy, never a gallery.** Nothing here is read by a greeter: the folder is not FACE_GALLERY or FACE_GUESTS_FILE,
  and no code that names people opens it. A guest kept here is not greeted by this computer's camera.
* **Withdrawn and expired go from here too.** `revoke` deletes the guest's folder (that consent, or everyone under the
  name when the booth never had them) and keeps a mark (REVOKED_FILE, REVOKED_KEEP_DAYS as the robot keeps its own)
  so a copy still on its way from another booth is refused, not filed again after the withdrawal (review 29 Nov).
  `purge` deletes folders past their consent's end -- at the door's start and hourly while it runs
  (`scripts/guest_archive.py purge` by hand).
* **A deletion never leaves the name behind.** Pictures first (a picture held open by a viewer = "busy", the record
  still there, the booth asks again); then the folder is renamed to a nameless `.removing-` one before its record goes
  (review 29 Nov: a record deleted before a folder that would not go left "<date> <name>" with no record -- nothing
  listed it, nothing removed it, the booth had stopped asking). Leftovers are swept at every add, revoke and purge.
* **No name in any log.** Counts and error kinds only, as the booth and the robot do.
* **Not in a synced folder.** The notice says the data is not sent anywhere: a folder OneDrive, Dropbox or Google Drive
  copies to the cloud would make that untrue without anybody noticing (`synced_why`), so the door refuses to start there.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import secrets
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import consent, enrollment, faces, guests
from app.config import settings

logger = logging.getLogger("condo_voice.guest_archive")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "data" / "faces" / "archive"
RECORD = "record.json"
#: Withdrawals this computer has carried out, so a late copy is refused: {"marks": [{"name", "consent_at"|None, "at"}]}.
REVOKED_FILE = ".revoked.json"
#: As long as the robot keeps its own withdrawal record (guests.REVOKED_KEEP_DAYS): a mark is itself a name kept.
REVOKED_KEEP_DAYS = guests.REVOKED_KEEP_DAYS
#: A scan keeps at most five poses (enrollment.STEPS); a little room, never an open list.
MAX_PICTURES = 8
#: One face crop at JPEG 92 is ~30-150 KB; a picture far past that is not a crop.
MAX_PICTURE_BYTES = 2 << 20
#: A folder being written (`_incoming`): an add cut off part-way leaves one; `purge` removes those older than this.
INCOMING_KEEP_S = 3600.0
BANGKOK = timezone(timedelta(hours=7))
#: The names the booth gives its crops (enrollment.save_shots: "<stamp>_<i>.jpg", "<stamp>_<i>-<bump>.jpg"). fullmatch:
#: `$` also takes a name ending in a newline (review 29 Nov).
_PICTURE_NAME = re.compile(r"\d{8}-\d{6}_\d{1,2}(-\d{1,3})?\.jpg")
_INCOMING = ".incoming-"
_REMOVING = ".removing-"
#: Folder names a sync client owns. Matched against every part of the resolved path (review 29 Nov: Google Drive for
#: desktop is "G:\\My Drive\\...", iCloud for Windows "iCloudDrive").
_SYNCED = ("onedrive", "dropbox", "google drive", "googledrive", "my drive", "shared drives", "icloud", "icloud drive",
           "iclouddrive", "box sync", "box", "mega", "megasync", "pcloud drive", "sync")

_lock = threading.Lock()


def folder() -> Path:
    raw = (getattr(settings, "guest_archive_dir", "") or "").strip()
    path = Path(raw) if raw else DEFAULT_DIR
    return path if path.is_absolute() else ROOT / path


def synced_why(path: Path | None = None) -> str | None:
    """Why this folder must not hold the copy (a sync client's), or None."""
    path = (path or folder()).resolve()
    for part in path.parts:
        low = part.lower().rstrip("\\/")
        if any(low == name or low.startswith(name + " -") or low.startswith(name + "-") for name in _SYNCED):
            return "%s อยู่ในโฟลเดอร์ที่ซิงก์ขึ้นคลาวด์ (%s) — ข้อความแจ้งสัญญาว่าไม่ส่งออกไปที่ใด" % (path, part)
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _records() -> list[tuple[Path, dict]]:
    """(folder, record) of every guest kept here. A folder whose record cannot be read is left alone (and counted by
    `check`): it might be somebody's, and only a person should decide."""
    base = folder()
    out = []
    for sub in sorted(base.iterdir()) if base.is_dir() else ():
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        try:
            doc = json.loads((sub / RECORD).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict):
            out.append((sub, doc))
    return out


def _unreadable() -> int:
    base = folder()
    if not base.is_dir():
        return 0
    known = {p for p, _ in _records()}
    return sum(1 for sub in base.iterdir() if sub.is_dir() and not sub.name.startswith(".") and sub not in known)


def _pictures(items) -> list[tuple[str, bytes]] | None:
    """[(file name, JPEG bytes)] or None for anything else. Every one must be a JPEG within its size."""
    if not isinstance(items, list) or len(items) > MAX_PICTURES:
        return None
    out, seen = [], set()
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict) or not isinstance(item.get("jpg"), str):
            return None
        try:
            raw = base64.b64decode(item["jpg"], validate=True)
        except (ValueError, binascii.Error):
            return None
        if not (0 < len(raw) <= MAX_PICTURE_BYTES) or raw[:3] != b"\xff\xd8\xff":
            return None
        name = item.get("file") if isinstance(item.get("file"), str) else ""
        if not _PICTURE_NAME.fullmatch(name) or name in seen:
            name = "shot_%d.jpg" % i
        seen.add(name)
        out.append((name, raw))
    return out


def _folder_name(name: str, at: datetime) -> str:
    return "%s %s" % (at.astimezone(BANGKOK).strftime("%Y-%m-%d_%H%M%S"), name)


# -- withdrawal marks ------------------------------------------------------------------------------

def _marks(now: datetime) -> list[dict]:
    """The withdrawals still kept (younger than REVOKED_KEEP_DAYS). An unreadable file = none (and said)."""
    path = folder() / REVOKED_FILE
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logger.warning("the archive's withdrawal marks could not be read")
        return []
    out = []
    for m in doc.get("marks") or [] if isinstance(doc, dict) else []:
        at = consent._when(m.get("at")) if isinstance(m, dict) else None
        if at is not None and at + timedelta(days=REVOKED_KEEP_DAYS) > now and isinstance(m.get("name"), str):
            out.append(m)
    return out


def _save_marks(marks: list[dict]) -> None:
    path = folder() / REVOKED_FILE
    if not marks:
        path.unlink(missing_ok=True)
        return
    folder().mkdir(parents=True, exist_ok=True)
    body = json.dumps({"marks": marks}, ensure_ascii=False).encode("utf-8")
    faces.write_atomically(path, lambda fh: fh.write(body))


def _withdrawn(name: str, consent_at: str, at: datetime, now: datetime) -> bool:
    """Was this consent withdrawn here: that very consent, or everyone under the name after it was given."""
    for m in _marks(now):
        if m["name"] != name:
            continue
        if m.get("consent_at") == consent_at:
            return True
        when = consent._when(m.get("at"))
        if m.get("consent_at") is None and when is not None and when >= at:
            return True
    return False


# -- removing ----------------------------------------------------------------------------------------

def _remove(path: Path) -> None:
    """The guest's folder, gone. OSError while the pictures are still there = nothing else touched (the record and its
    name stay listed, to be asked again). Once they are gone the folder is renamed nameless before the record goes;
    a leftover after that is the sweep's (`_sweep`), never a "<date> <name>" folder nothing lists."""
    for item in list(path.iterdir()):
        if item.name == RECORD:
            continue
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
    gone = path.with_name(_REMOVING + secrets.token_hex(8))
    path.rename(gone)
    try:
        shutil.rmtree(gone)
    except OSError as exc:
        logger.warning("a removed guest's folder is left for the next sweep: %s", type(exc).__name__)


def _sweep() -> None:
    """Folders a removal renamed and could not finish. Under `_lock`."""
    base = folder()
    for sub in base.iterdir() if base.is_dir() else ():
        if sub.is_dir() and sub.name.startswith(_REMOVING):
            shutil.rmtree(sub, ignore_errors=True)


# -- the booth's calls -----------------------------------------------------------------------------

def add(doc: dict, now: datetime | None = None) -> dict:
    """One guest from the booth. {"ok": True, "state": "recorded" | "already"} or {"ok": False, "error": key}.
    Never raises for what a client sent."""
    now = now or _now()
    if not isinstance(doc, dict):
        return {"ok": False, "error": "bad_request"}
    try:
        name = enrollment.safe_person_name(doc.get("name") if isinstance(doc.get("name"), str) else "")
    except ValueError:
        return {"ok": False, "error": "bad_name"}
    record = doc.get("consent")
    try:
        at, until = consent.check_witnessed(name, record)
    except ValueError:
        return {"ok": False, "error": "bad_consent"}
    if record.get("consent_version") not in consent.ARCHIVE_VERSIONS:
        # v1/v2: the words this guest agreed to keep the data on the booth and the robot only.
        return {"ok": False, "error": "not_agreed"}
    if until <= now:
        return {"ok": False, "error": "expired"}
    if guests.decode_vectors(doc.get("vectors")) is None:
        return {"ok": False, "error": "bad_vectors"}
    pictures = _pictures(doc.get("pictures") if doc.get("pictures") is not None else [])
    if pictures is None:
        return {"ok": False, "error": "bad_pictures"}
    tag = doc.get("model_tag")
    keep = {
        "v": 1, "name": name, "said": guests.spoken_name(name),
        "consent": {k: record.get(k) for k in ("consent_at", "consent_by", "consent_version", "expires_at")},
        "station": str(doc.get("station") or "")[:40],
        "received_at": now.isoformat(timespec="seconds"),
        "model_tag": tag if isinstance(tag, str) and len(tag) <= 80 else None,
        "vectors": list(doc["vectors"]),
        "pictures": [file for file, _ in pictures],
    }
    base = folder()
    try:
        with _lock:
            _sweep()
            if _withdrawn(name, record["consent_at"], at, now):
                # A copy that was on its way when the guest withdrew (another booth's queue): never filed again.
                return {"ok": False, "error": "revoked"}
            for _path, old in _records():
                if old.get("name") == name and (old.get("consent") or {}).get("consent_at") == record["consent_at"]:
                    return {"ok": True, "state": "already"}    # a retry of a push whose answer was lost
            base.mkdir(parents=True, exist_ok=True)
            final = base / _folder_name(name, at)
            bump = 1
            while final.exists():
                bump += 1
                final = base / ("%s (%d)" % (_folder_name(name, at), bump))
            # Written whole in a folder nobody lists, then renamed: a reader never sees half a guest.
            temp = base / (_INCOMING + secrets.token_hex(8))
            temp.mkdir()
            try:
                for file, raw in pictures:
                    (temp / file).write_bytes(raw)
                body = json.dumps(keep, ensure_ascii=False, indent=1).encode("utf-8")
                faces.write_atomically(temp / RECORD, lambda fh: fh.write(body))
                temp.rename(final)
            except BaseException:
                shutil.rmtree(temp, ignore_errors=True)
                raise
    except OSError as exc:
        logger.warning("an archived guest could not be written: %s", type(exc).__name__)
        return {"ok": False, "error": "write_failed"}
    logger.info("archived a guest (%d pictures)", len(pictures))
    return {"ok": True, "state": "recorded"}


def revoke(name, consent_at=None, now: datetime | None = None) -> dict:
    """Delete the guest's folder: that consent (`consent_at`), or everyone under the name when it is None (a name the
    booth never had), and keep a mark that refuses a late copy. {"ok": True, "removed": n} or {"ok": False, "error"};
    nothing kept = still ok (and still marked: the copy may be on its way)."""
    now = now or _now()
    try:
        name = enrollment.safe_person_name(name if isinstance(name, str) else "")
    except ValueError:
        return {"ok": False, "error": "bad_name"}
    at = consent_at if isinstance(consent_at, str) and consent_at else None
    removed = 0
    try:
        with _lock:
            _sweep()
            marks = _marks(now)
            marks.append({"name": name, "consent_at": at, "at": now.isoformat(timespec="seconds")})
            # The mark first: a copy arriving while the folder is being removed is refused, not filed beside it.
            _save_marks(marks)
            for path, doc in _records():
                if doc.get("name") != name:
                    continue
                if at is not None and (doc.get("consent") or {}).get("consent_at") != at:
                    continue
                try:
                    _remove(path)
                except OSError as exc:
                    # A picture open in a viewer (Windows holds it): said, and the booth asks again -- a withdrawal
                    # must not look done while the pictures are still here.
                    logger.warning("a withdrawn guest's archive could not be removed yet: %s", type(exc).__name__)
                    return {"ok": False, "error": "busy"}
                removed += 1
    except OSError as exc:
        logger.warning("a withdrawal could not be kept: %s", type(exc).__name__)
        return {"ok": False, "error": "busy"}
    if removed:
        logger.info("archive: %d withdrawn guest folder(s) removed", removed)
    return {"ok": True, "removed": removed}


def purge(now: datetime | None = None) -> int:
    """Past the consent's end: the guest's folder, gone. Also an add cut off part-way (`_incoming`, an hour old), a
    removal left half-done, and withdrawal marks past their week. How many guests were removed."""
    now = now or _now()
    gone = 0
    with _lock:
        _sweep()
        for path, doc in _records():
            ends = consent._when((doc.get("consent") or {}).get("expires_at"))
            if ends is not None and ends > now:
                continue
            try:
                _remove(path)
                gone += 1
            except OSError as exc:
                logger.warning("an expired archive folder could not be removed yet: %s", type(exc).__name__)
        base = folder()
        for sub in base.iterdir() if base.is_dir() else ():
            if sub.is_dir() and sub.name.startswith(_INCOMING):
                try:
                    if time.time() - sub.stat().st_mtime > INCOMING_KEEP_S:
                        shutil.rmtree(sub)
                except OSError:
                    pass
        try:
            kept = _marks(now)
            if (folder() / REVOKED_FILE).exists():
                _save_marks(kept)
        except OSError as exc:
            logger.warning("old withdrawal marks could not be removed yet: %s", type(exc).__name__)
    if gone:
        logger.info("archive: %d guest(s) past their consent removed", gone)
    return gone


def count() -> int:
    return len(_records())


def entries() -> list[dict]:
    """For this computer's own terminal (`scripts/guest_archive.py list`): who is kept, newest first."""
    rows = []
    for path, doc in _records():
        c = doc.get("consent") or {}
        rows.append({"folder": path.name, "name": doc.get("name"), "said": doc.get("said"),
                     "consent_at": c.get("consent_at"), "expires_at": c.get("expires_at"),
                     "version": c.get("consent_version"), "station": doc.get("station"),
                     "pictures": len(doc.get("pictures") or []), "rows": len(doc.get("vectors") or [])})
    rows.sort(key=lambda r: str(r["consent_at"] or ""), reverse=True)
    return rows


def status() -> dict:
    """For the booth's --check: how many, never who."""
    return {"ok": True, "guests": count(), "versions": sorted(consent.ARCHIVE_VERSIONS)}
