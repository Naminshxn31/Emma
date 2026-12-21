"""
The guests who scanned at the launch event's booth, on the robot (owner, 4 Nov
2026: "ให้คนแสกนหน้า ตัว จากตู้สแกน แล้วเก็บไว้ ... เวลาที่หุ่นเห็นหน้าคนนี้ก็เดินเข้าไปทักเลย").

Their vectors live in FACE_GUESTS_FILE, beside the staff gallery and not in it.
Empty setting = this module does nothing and the greeter loads what it always
loaded. A file of their own because of what happens to it:

* `build_face_gallery.py` rewrites gallery.npz from enrolled/ folders; a guest
  has no folder on the robot and would be gone with no word.
* their consent ends (the notice names the date -- a year, owner 23 Nov 2026:
  "จะให้หุ่นจำได้เวลาวันอื่นที่ลูกค้ามาดูโครงการ"): deleting the guests must not be
  able to touch a colleague.
* `robot_server.py deploy` never ships this file (it is not in EXTRA_GLOBS, and
  nothing under data/faces/ is deleted without --force: tests/test_guests.py).

Same rule as `show_unit(room)`: nothing here decides who somebody is. A row goes
in only with the consent record the booth wrote when the guest pressed "ยินยอม"
(`consent.record_witnessed`), the record goes in first (a row with no record
reads as MISSING, which FACE_REQUIRE_CONSENT=false tolerates), and a revocation
removes the rows as well as marking the record: the watcher already refuses the
name on the next frame, and a vector nobody may use has no reason to stay.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app import consent, enrollment, faces
from app.config import settings

logger = logging.getLogger("condo_voice.guests")

ROOT = Path(__file__).resolve().parent.parent

#: What `Sighting.group` says, and `greeting_for` puts beside the name.
GROUP = "แขกงาน"
#: Rows one guest may bring. The booth sends MAX_ROWS (the poses `booth.ROWS`
#: keeps); more is not a person, it is somebody filling the gallery.
MAX_ROWS = 8
MAX_GUESTS = 1000
#: Around every load-change-save, with `faces.file_lock` inside it: the rebuild
#: lesson (2026-09-29) applied here from the start.
_lock = threading.Lock()
LOCK_WAIT_S = 3.0
_BUSY = "guest list is being written by another process"
#: A vector this far from unit length is not this model's output.
NORM_TOLERANCE = 0.01

_purged_at = [0.0]
PURGE_EVERY_S = 3600.0
#: A withdrawn guest's record (name, dates, "withdrawn") outlives the rows only
#: this long: long enough that a save still queued at a booth meets it, short
#: of the year the consent would have run (review 23 Nov: the screen says
#: "ถอนแล้ว ลบข้อมูลแล้ว", and a year of the name is not that).
REVOKED_KEEP_DAYS = 7.0


#: Guests kept but not greeted yet -- owner, 28 Nov 2026: "เอาข้อมูลเก็บไว้ก่อน ค่อยเอาหน้าที่คล้ายกันมาเพิ่ม ตอนนี้อยากเก็บ
#: ทุกคน แล้วค่อยไปแยกเอา ... เวลาแสกนไม่ต้องมาเช็คว่ามีหรือไม่มี จะได้เก็บทุกคนได้ แล้วค่อยมาจัดการทีหลัง". A scan that
#: used to be refused -- its face already here under another name (`same_face`), or its name already somebody
#: else's (`name_taken`: a colleague, another guest's face, a colleague's record) -- is kept HERE with a copy of the
#: consent the booth witnessed, for the staff to sort out later. Not in the gallery, so Emma does not greet them
#: until then: one face under two names stops Emma naming EITHER (facewatch's margin), and a guest's rows under a
#: colleague's name would share one consent record (review 23 Nov). Ends as every guest does: on its own consent's
#: date (`purge`), on withdrawal (`revoke`), never later.
HELD_FILE = "guests_held.json"
HOLD_REASONS = ("same_face", "name_taken")
MAX_HELD = 1000
#: A suffix the booth puts on a name it already holds ("ต้น -2"): two guests, two records. Never said (`spoken_name`).
_SUFFIX = re.compile(r" -\d{1,3}$")


def spoken_name(name) -> str:
    """The name to say: without the booth's " -2" (owner 28 Nov: every scan kept, a second "ต้น" included)."""
    return _SUFFIX.sub("", str(name or ""))


def free_name(name: str, taken) -> str:
    """`name`, or "name -2", "name -3" ... the first that `taken(candidate)` says is free -- within the name length
    the booth allows (the base is shortened, never the suffix). ValueError after 999."""
    if not taken(name):
        return name
    base = spoken_name(name)
    for k in range(2, 1000):
        suffix = " -%d" % k
        head = base[:enrollment.NAME_MAX - len(suffix)].rstrip(" .-'")
        if not head:
            # "-" or "'" alone: " -2" would be saved as "-2", and said (review 28 Nov).
            raise ValueError("ชื่อนี้มีอยู่แล้ว — พิมพ์ชื่อที่มีตัวอักษร")
        candidate = head + suffix
        if not taken(candidate):
            return candidate
    raise ValueError("ชื่อนี้ซ้ำเกิน 999 คน — เติมนามสกุลหรืออักษรย่อ")


def enabled() -> bool:
    return bool((settings.face_guests_file or "").strip())


def held_path() -> Path | None:
    file = path()
    return None if file is None else file.with_name(HELD_FILE)


#: A held file that will not read is moved aside under this suffix (bytes kept for a person to look at), never
#: rewritten from nothing; `purge` deletes such a copy after ASIDE_KEEP_DAYS.
ASIDE = ".unreadable-"
ASIDE_KEEP_DAYS = 7.0


def _held_doc() -> dict:
    """{"entries": [...], "revoked": {name: iso}}.

    A file that will not read (review 28 Nov: the robot's Android resets by itself, and a torn file here used to stop
    every push behind it -- the booth's outbox goes in order, so a later withdrawal never reached the robot) is moved
    aside, bytes intact, and the list starts again: its scans were unusable already, and a withdrawal that cannot
    arrive is the worse failure. Said in the log by kind, never a name."""
    file = held_path()
    if file is None or not file.is_file():
        return {"entries": [], "revoked": {}}
    try:
        doc = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
            raise ValueError("shape")
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        aside = file.with_name(file.name + ASIDE + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        try:
            os.replace(file, aside)
        except OSError:
            raise ValueError("held guest list unreadable and could not be moved aside") from None
        logger.warning("held guest list unreadable (%s): moved aside as %s, started again", type(exc).__name__,
                       aside.name)
        return {"entries": [], "revoked": {}}
    revoked = doc.get("revoked") if isinstance(doc.get("revoked"), dict) else {}
    return {"entries": [e for e in doc["entries"] if isinstance(e, dict)], "revoked": dict(revoked)}


def _save_held(doc: dict) -> None:
    """Through `faces.write_atomically` (fsync, then one replace -- as people.json): a reset mid-write leaves the old
    list or the new, never a torn one."""
    blob = json.dumps({"version": 1, "entries": doc["entries"], "revoked": doc["revoked"]},
                      ensure_ascii=False).encode("utf-8")
    faces.write_atomically(held_path(), lambda fh: fh.write(blob))


def load_held() -> list[dict]:
    return _held_doc()["entries"]


def _hold(name: str, vecs: np.ndarray, payload: dict, why: str) -> dict:
    """Keep a scan the gallery cannot take (see HELD_FILE). Under `add`'s locks. The consent is checked exactly as a
    kept one is; a withdrawal after it still wins (a queued push must not undo it)."""
    entry = payload.get("consent")
    at, until = consent.check_witnessed(name, entry)             # ValueError -> "bad_consent", as `add` says
    if until <= datetime.now(timezone.utc).astimezone():
        # A push retried after its own consent's date: nothing to keep, and nothing for the booth to retry for ever.
        return {"ok": True, "state": "expired"}
    old = consent.load().get(name) or {}
    withdrawn = consent._when(old.get("revoked_at"))
    if old.get("consent_version") in consent.GUEST_VERSIONS and withdrawn is not None and withdrawn >= at:
        return {"ok": False, "error": "revoked"}
    doc = _held_doc()
    marked = consent._when(doc["revoked"].get(name))
    if marked is not None and marked >= at:
        return {"ok": False, "error": "revoked"}
    for e in doc["entries"]:
        if e.get("name") == name and (e.get("consent") or {}).get("consent_at") == entry["consent_at"]:
            return {"ok": True, "state": "held", "why": e.get("why")}     # a retry whose answer was lost
    if len(doc["entries"]) >= MAX_HELD:
        return {"ok": False, "error": "full"}
    doc["entries"].append({
        "id": secrets.token_hex(8), "name": name, "why": why,
        "consent": {k: entry.get(k) for k in ("consent_at", "consent_by", "consent_version", "expires_at")},
        "station": str(payload.get("station") or "")[:40],
        "received_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "vectors": [encode_vector(v) for v in vecs]})
    _save_held(doc)
    logger.info("guest kept for the staff to sort out: %s (%d waiting)", why, len(doc["entries"]))
    return {"ok": True, "state": "held", "why": why}


def path() -> Path | None:
    name = (settings.face_guests_file or "").strip()
    if not name:
        return None
    file = Path(name).expanduser()
    return file if file.is_absolute() else ROOT / file


def load() -> faces.Gallery:
    """The guest rows; an empty gallery with no file. ValueError for a file
    that cannot be used (`faces.Gallery.load`)."""
    file = path()
    if file is None or not file.is_file():
        return faces.Gallery([], np.zeros((0, 512), np.float32))
    return faces.Gallery.load(file)


def live_gallery(base_path: Path) -> faces.Gallery | None:
    """The staff gallery plus the guests, or None when there is neither. A
    damaged guest file is not a reason to lose the staff: said, and left out."""
    base = faces.Gallery.load(base_path) if base_path.is_file() else None
    try:
        guests = load()
    except ValueError as exc:
        logger.warning("guest list not used: %s", exc)
        return base
    if base is None:
        return guests if len(guests) else None
    return base.appended(guests.names, guests.vecs, guests.meta) if len(guests) else base


def count() -> int:
    """How many guests, for /guests/status: a number, never who."""
    try:
        return len(set(load().names))
    except ValueError:
        return 0


def decode_vectors(items) -> np.ndarray | None:
    """Base64 float32 rows, each unit length and of this model's width, or None."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ROWS:
        return None
    rows = []
    for item in items:
        if not isinstance(item, str):
            return None
        try:
            raw = base64.b64decode(item, validate=True)
        except ValueError:
            return None
        if len(raw) != 512 * 4:
            return None
        vec = np.frombuffer(raw, dtype=np.float32)
        if not np.all(np.isfinite(vec)) or abs(float(np.linalg.norm(vec)) - 1.0) > NORM_TOLERANCE:
            return None
        rows.append(vec)
    return np.stack(rows)


def encode_vector(vec) -> str:
    return base64.b64encode(np.asarray(vec, dtype=np.float32).tobytes()).decode("ascii")


def _same_face_elsewhere(vecs: np.ndarray, name: str) -> bool:
    """Is one of these rows somebody else already known here, at the naming bar?

    One person under two names is never named at all: every frame has a "second
    person" inside the margin (8 Oct: 23 of 27 "recognised but not named" lines
    were one colleague enrolled twice). Better said at the booth, where they are
    standing, than discovered by a robot that never greets them. Tested row by
    row, as `enrollment.review` does and for its reason.

    At the event's bar, not the door's: two different guests over 0.50 happen in
    a gallery this size (studio photos against 200 people, 3.6%), and telling
    somebody "this face is already here" for a stranger's resemblance is a person
    turned away. Missing a real duplicate costs only that name never being said."""
    known = live_gallery(Path(settings.face_gallery).expanduser())
    if known is None or not len(known):
        return False
    sims = vecs @ known.vecs.T
    for row in sims:
        for i in np.argsort(-row)[:5]:
            if row[int(i)] < max(settings.face_threshold, settings.face_approach_threshold):
                break
            if known.names[int(i)] != name:
                return True
    return False


def add(payload: dict) -> dict:
    """One guest from the booth. {"ok": True, "state": recorded|already} or
    {"ok": False, "error": key}. Never raises for what a client sent.

    Refuses rather than repairs: a wrong model tag is a gallery that ranks
    strangers above the right person (faces.py "Two embedding spaces").
    """
    if not enabled():
        return {"ok": False, "error": "off"}
    try:
        name = enrollment.safe_person_name(payload.get("name") if isinstance(payload.get("name"), str) else "")
    except ValueError:
        return {"ok": False, "error": "bad_name"}
    if payload.get("model_tag") != faces.MODEL_TAG:
        return {"ok": False, "error": "wrong_model"}
    vecs = decode_vectors(payload.get("vectors"))
    if vecs is None:
        return {"ok": False, "error": "bad_vectors"}
    file = path()
    try:
        with _lock, faces.file_lock(file, LOCK_WAIT_S, _BUSY):
            current = load()
            people = set(current.names)
            if name not in people and len(people) >= MAX_GUESTS:
                return {"ok": False, "error": "full"}
            # Before the record, nothing written to the gallery. These two used to be refusals (the booth then
            # deleted the scan); since 28 Nov they are kept for the staff (HELD_FILE: the owner wants everyone kept).
            if _same_face_elsewhere(vecs, name):
                return _hold(name, vecs, payload, "same_face")
            if name in _staff_names():
                return _hold(name, vecs, payload, "name_taken")
            if name in people and not _same_person(vecs, current, name):
                # Another face under a name a guest already holds (a second booth,
                # a booth that was wiped): it would replace that guest's rows and
                # record with somebody else's. The same face scanning again is
                # still a re-scan (review 23 Nov).
                return _hold(name, vecs, payload, "name_taken")
            state = consent.record_witnessed(name, payload.get("consent"), str(payload.get("station") or ""))
            if state == "revoked":
                return {"ok": False, "error": "revoked"}
            if state == "taken":
                return _hold(name, vecs, payload, "name_taken")
            keep = [i for i, n in enumerate(current.names) if n != name]
            if state == "already" and name in people:
                return {"ok": True, "state": state}
            rows = faces.Gallery([current.names[i] for i in keep], current.vecs[keep],
                                 [current.meta[i] for i in keep])
            # `since`: the day they scanned, so a greeting on a later visit is a
            # welcome back, not a first meeting (greeter.greeting_for).
            since = str((payload.get("consent") or {}).get("consent_at") or "")
            metas = [{"group": GROUP, "source": "booth", "since": since} for _ in vecs]
            rows.appended([name] * len(vecs), vecs, metas).save(file)
    except faces.LockBusy:
        return {"ok": False, "error": "busy"}
    except consent.Unreadable:
        return {"ok": False, "error": "consent_unreadable"}
    except ValueError as exc:
        # record_witnessed's refusals, or a guest file that cannot be read.
        logger.info("guest refused: %s", type(exc).__name__)
        return {"ok": False, "error": "bad_consent"}
    except OSError:
        logger.exception("guest list could not be written")
        return {"ok": False, "error": "write_failed"}
    logger.info("guest added: %d rows, %d guests", len(vecs), len(set(load().names)))
    return {"ok": True, "state": state}


def _same_person(vecs: np.ndarray, current: faces.Gallery, name: str) -> bool:
    """Do these rows match the rows already kept under `name`, at the naming bar?"""
    mine = [i for i, n in enumerate(current.names) if n == name]
    if not mine:
        return True
    best = float((vecs @ current.vecs[mine].T).max())
    return best >= max(settings.face_threshold, settings.face_approach_threshold)


def _staff_names() -> set[str]:
    """Names in the robot's own gallery. A guest under a colleague's name would
    share one consent record with them: the guest's withdrawal or end would be
    the colleague's (review 23 Nov)."""
    base = Path(settings.face_gallery).expanduser()
    if not base.is_file():
        return set()
    try:
        return set(faces.Gallery.load(base).names)
    except ValueError:
        return set()


def _drop_held(names: set[str], consent_at: str | None = None) -> int:
    """Remove the held scans under these names -- only the one with this `consent_at` when it is given (one name can
    be two people now). How many."""
    file = held_path()
    if file is None or not file.is_file():
        return 0
    doc = _held_doc()
    keep = [e for e in doc["entries"]
            if e.get("name") not in names
            or (consent_at is not None and (e.get("consent") or {}).get("consent_at") != consent_at)]
    gone = len(doc["entries"]) - len(keep)
    if gone:
        doc["entries"] = keep
        _save_held(doc)
    return gone


def _drop_rows(names: set[str]) -> int:
    file = path()
    if file is None or not file.is_file():
        return 0
    current = load()
    keep = [i for i, n in enumerate(current.names) if n not in names]
    dropped = len(current) - len(keep)
    if dropped:
        faces.Gallery([current.names[i] for i in keep], current.vecs[keep],
                      [current.meta[i] for i in keep]).save(file)
    return dropped


def revoke(name, consent_at=None) -> dict:
    """Withdraw a guest: the record says so, and the rows are gone.

    Recorded even when nobody by that name is here yet: `consent.revoke` writes
    it, so a save still queued at the booth arrives to a refusal.

    `consent_at` (the booth sends its own record's, 28 Nov) says WHICH guest: since every scan is kept, one name can
    be a live guest and a held one -- two people (review: B's withdrawal used to revoke A's record and rows, A's took
    B's held scan). Without it (a name the booth never had), everyone under the name, as before. And a colleague's
    name -- a record that is not a guest's, or a staff gallery name with no record (the 16 from staff.csv have none, on
    purpose) -- is never touched: the guest's withdrawal is marked in the held list instead (review: it used to write
    a revoked record under the colleague's name, and Emma stopped naming them)."""
    if not enabled():
        return {"ok": False, "error": "off"}
    try:
        name = enrollment.safe_person_name(name if isinstance(name, str) else "")
    except ValueError:
        return {"ok": False, "error": "bad_name"}
    at = consent_at if isinstance(consent_at, str) and consent._when(consent_at) is not None else None
    try:
        with _lock, faces.file_lock(path(), LOCK_WAIT_S, _BUSY):
            old = consent.load().get(name) or {}
            guest_record = old.get("consent_version") in consent.GUEST_VERSIONS
            colleague = not guest_record and (bool(old) or name in _staff_names())
            # The live guest under this name is the one withdrawing (or no `consent_at` says otherwise).
            theirs = guest_record and (at is None or old.get("consent_at") == at)
            had = False
            dropped = 0
            if colleague or (guest_record and not theirs):
                doc = _held_doc()
                doc["revoked"][name] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
                _save_held(doc)
            else:
                # Stamped as a guest's (a name that never arrived is still purged) and
                # kept out of server.log.
                had = consent.revoke(name, version=consent.EVENT_GUEST, log_name=False)
                dropped = _drop_rows({name})
            held = _drop_held({name}, at)
            had = bool(had or held)
    except faces.LockBusy:
        return {"ok": False, "error": "busy"}
    except ValueError:
        return {"ok": False, "error": "consent_unreadable"}
    except OSError:
        logger.exception("guest could not be removed")
        return {"ok": False, "error": "write_failed"}
    return {"ok": True, "had": bool(had), "rows": dropped}


def purge(now: datetime | None = None) -> dict:
    """Drop every guest past their consent: rows and record. The revoked keep
    only their record, for REVOKED_KEEP_DAYS (a queued save must still meet
    it) or until it would have expired, whichever is first. Staff are not looked at: only records
    stamped with a guest notice (consent.GUEST_VERSIONS).

    And a row whose own guest record is gone (a `deploy --force` that put this
    PC's people.json over the robot's, a hand edit): nothing says when it ends
    any more, so nothing would ever remove it, and FACE_REQUIRE_CONSENT=false
    reads a missing record as fine. A year of that is a face kept with no
    consent behind it. `add` writes the record before the row under this same
    lock, so a row being added is never seen without its record."""
    if not enabled():
        return {"rows": 0, "records": 0}
    now = now or datetime.now(timezone.utc).astimezone()
    try:
        with _lock, faces.file_lock(path(), LOCK_WAIT_S, _BUSY):
            people = consent.load()
            # Every guest notice, not only the one in use (consent.GUEST_VERSIONS: v1 guests are still guests after a
            # switch to v2 -- their rows must not turn into orphans, their records must still end on their date).
            guests = {n: e for n, e in people.items() if e.get("consent_version") in consent.GUEST_VERSIONS}
            over = {n for n in guests if consent._when(guests[n].get("expires_at")) is None
                    or consent._when(guests[n]["expires_at"]) <= now}
            revoked = {n for n in guests if guests[n].get("revoked_at")}
            stale = {n for n in revoked if (consent._when(guests[n]["revoked_at"]) is None or
                     consent._when(guests[n]["revoked_at"]) + timedelta(days=REVOKED_KEEP_DAYS) <= now)}
            orphans = set(load().names) - set(guests)
            rows = _drop_rows(over | revoked | orphans)
            records = consent.forget(over | stale)
            rows += _purge_held(now)
    except (ValueError, OSError) as exc:
        logger.warning("guest purge skipped: %s", type(exc).__name__)
        return {"rows": 0, "records": 0, "skipped": True}
    if rows or records:
        logger.info("guest purge: %d rows, %d records removed", rows, records)
    return {"rows": rows, "records": records}


def _purge_held(now: datetime) -> int:
    """Held scans past their own consent's date (or with none readable), and withdrawal marks older than
    REVOKED_KEEP_DAYS. How many scans went."""
    file = held_path()
    if file is None:
        return 0
    for aside in file.parent.glob(file.name + ASIDE + "*"):
        try:
            if time.time() - aside.stat().st_mtime > ASIDE_KEEP_DAYS * 86400:
                aside.unlink()
        except OSError:
            pass
    if not file.is_file():
        return 0
    doc = _held_doc()
    keep = []
    for e in doc["entries"]:
        until = consent._when((e.get("consent") or {}).get("expires_at"))
        if until is not None and until > now:
            keep.append(e)
    marks = {n: at for n, at in doc["revoked"].items()
             if consent._when(at) is not None and consent._when(at) + timedelta(days=REVOKED_KEEP_DAYS) > now}
    gone = len(doc["entries"]) - len(keep)
    if gone or marks != doc["revoked"]:
        _save_held({"entries": keep, "revoked": marks})
    return gone


def overview(now: datetime | None = None) -> dict:
    """For the staff's read-only page on the robot (event_control_server /guests, owner 28 Nov: "ขอลิ้งหลังบ้านดูที่เก็บ"):
    who Emma knows from the booth, who waits for the staff, how many withdrew. Names and dates only -- no vector, no
    picture (the robot keeps none)."""
    now = now or datetime.now(timezone.utc).astimezone()
    people = consent.load()
    rows = Counter(load().names)
    live = []
    for name, n in rows.items():
        rec = people.get(name) or {}
        live.append({"name": name, "said": spoken_name(name), "rows": n, "since": rec.get("consent_at"),
                     "until": rec.get("expires_at"), "version": rec.get("consent_version"),
                     "station": rec.get("witnessed_by"), "state": consent.status(name, now=now, people=people)})
    held = [{"id": e.get("id"), "name": e.get("name"), "why": e.get("why"),
             "since": (e.get("consent") or {}).get("consent_at"), "until": (e.get("consent") or {}).get("expires_at"),
             "station": e.get("station"), "received_at": e.get("received_at"), "rows": len(e.get("vectors") or [])}
            for e in load_held()]
    withdrawn = sum(1 for n, e in people.items()
                    if e.get("consent_version") in consent.GUEST_VERSIONS and e.get("revoked_at") and n not in rows)
    live.sort(key=lambda g: str(g["since"] or ""), reverse=True)
    held.sort(key=lambda g: str(g["received_at"] or ""), reverse=True)
    return {"ok": True, "enabled": enabled(), "live": live, "held": held, "withdrawn": withdrawn,
            "staff": len(_staff_names()), "now": now.isoformat(timespec="seconds")}


def purge_due() -> bool:
    """Asked by the greeter's loop: an hour apart, first at the first ask."""
    if not enabled():
        return False
    now = time.monotonic()
    if _purged_at[0] and now - _purged_at[0] < PURGE_EVERY_S:
        return False
    _purged_at[0] = now
    return True


def reset() -> None:
    _purged_at[0] = 0.0
