"""
The launch event's scan booth: a guest reads the notice, presses "ยินยอม", turns
through the poses, gives a name, and the robot knows them a few seconds later.

    scripts/booth_app.py   the HTTP front (127.0.0.1 only, like enroll_app.py)
    client/booth.html      the screen the guest stands at
    app/guests.py          where it lands, on the robot

The owner builds the booth himself: a PC or a Windows tablet with a camera (his
word, 5 Nov). 127.0.0.1 because a browser opens a camera only on https or
localhost, and because this looks at faces and files them under names.

Every rule about a face is `enrollment.Session`'s, the third front end on it; the
name rule, the English-to-Thai mapping and the PIN counter are `face_scan`'s.
What this adds is what neither the station nor the call screen needed:

* **Its own store** (`configure`): data/faces/booth/, never this PC's gallery. A
  guest filed in the sales room's gallery would be greeted there by name.
* **The words are the owner's**: data/policies/event-guest-v1.txt. No file = no
  scan. No "skip the screen" here: `face_scan`'s staff-attested road exists for
  staff who consented as staff; a guest has only this notice. Its blanks (the
  end date, who holds the data, whom to ask) are filled from this machine's
  settings (`notice`): a blank left on the screen = no scan, never a
  placeholder somebody agreed to.
* **Consent ends on one stated date**: `until` is required at startup and capped
  at consent.MAX_GUEST_DAYS. Owner, 23 Nov 2026: kept past the event so the robot
  knows them when they come back to see the project -- a year, said on the
  notice, not the default of a staff record.
* **The push**: every save and revoke goes through an outbox file first, so a
  robot behind a dead Wi-Fi (the multimedia room, Android restarting) costs a
  delay and never a guest. In order, so a revoke cannot overtake its own save.
* **Pictures don't outlive the push**: the robot takes vectors; the crops here
  are deleted the moment it has accepted them. Under a notice that says so
  (consent.ARCHIVE_VERSIONS, v3: owner 29 Nov "ให้ส่งมาที่เครื่องนี้ด้วย"), a copy --
  vectors, name, record AND the crops -- goes to the project computer through a
  second outbox (`archive`, app/guest_archive.py); its file holds the crops until
  that computer has them. A withdrawal takes a copy not yet sent back off the
  queue and tells that computer too. This machine keeps vectors only to
  refuse one face under two names, until the consent's end (`purge`, which runs
  only while this program is open -- `wipe` for a booth that will not be opened
  again: the robot keeps its own copy and its own end).
* **The souvenir photo** (app/booth_photos.py, owner 27 Nov 2026): after the
  save, and only while `booth_photos.enabled()` (off until a notice that says a
  photo is kept is approved). The name and the consent record it is kept under
  are the ones THIS session just saved (`_photo`), never a name the page sends.
  The raw shot lives in memory between the preview and the keep, and is dropped
  on cancel, after IDLE_S, at the next start and once kept. Withdrawal, a
  refusal by the robot, the purge and `wipe` take the photos with the rest.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import secrets
import shutil
import ssl
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from app import booth_photos, consent, enrollment, face_scan, faces, guests
from app.config import settings

logger = logging.getLogger("condo_voice.booth")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = ROOT / "data" / "faces" / "booth"
POLICY_DIR = ROOT / "data" / "policies"
#: Crops in memory of somebody who walked off mid-scan are dropped after this.
IDLE_S = 90.0
#: A hand-over from the check-in kiosk waits this long for its page to ask for it.
HANDOFF_S = 60.0
#: How long a save waits for the robot's answer, so the guest can be told. The
#: outbox keeps trying after that.
PUSH_TIMEOUT_S = 4.0
RETRY_S = 5.0

#: Which poses go to the robot. See docs/emma-face-approach.md: side poses raised
#: strangers' best scores more than they helped their owner.
ROWS = ("front", "far", "front2")


def policy_path() -> Path:
    return POLICY_DIR / ("%s.txt" % consent.EVENT_GUEST)


def step_back() -> bool:
    """BOOTH_STEP_BACK: the scan's "take one step back" pose. Off unless set (owner 30 Nov 2026: "ตรงแสกนที่อยากให้มันสแกน
    ง่ายขึ้น พวกเดินถอยหลังเอาออกได้ไหม") -- four poses; on = the five of before."""
    return os.getenv("BOOTH_STEP_BACK", "").strip().lower() in ("1", "on", "true", "yes")


def archive_on() -> bool:
    """Whether the notice this booth shows says a copy goes to the project computer (consent.ARCHIVE_VERSIONS)."""
    return consent.EVENT_GUEST in consent.ARCHIVE_VERSIONS


def policy_text() -> str | None:
    """The notice as written, blanks and all, or None for a missing, empty or
    broken file. Never a default: a placeholder is exactly the text somebody
    would agree to."""
    try:
        text = policy_path().read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return text if text.strip() else None


#: The notice's blanks and the setting that fills each. The date is the
#: booth's own `until`, so the words and the record cannot disagree.
BLANKS = {"controller": "BOOTH_CONTROLLER", "contact": "BOOTH_CONTACT"}
_BLANK = re.compile(r"\{([a-z_]+)\}")

_TH_MONTHS = ("มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม",
              "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม")
_EN_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December")
#: Bangkok, written out: the booth machine's own zone may be anything, and the
#: robot's is China's (CLAUDE.md "นาฬิกาหุ่นเป็นเวลาจีน").
BANGKOK = timezone(timedelta(hours=7))


def _day_before_midnight(until: datetime) -> datetime:
    """Midnight is the start of a day: "until 00:00 on 1 Dec" reads as 30 Nov
    to a person. The date a guest is told is the last day they are kept."""
    local = until.astimezone(BANGKOK)
    return local - timedelta(seconds=1) if (local.hour, local.minute, local.second) == (0, 0, 0) else local


def thai_date(until: datetime) -> str:
    day = _day_before_midnight(until)
    return "%d %s %d" % (day.day, _TH_MONTHS[day.month - 1], day.year + 543)


def english_date(until: datetime) -> str:
    day = _day_before_midnight(until)
    return "%d %s %d" % (day.day, _EN_MONTHS[day.month - 1], day.year)


def notice(text: str, until: datetime, fields: dict[str, str]) -> tuple[str | None, str | None]:
    """(the words with every blank filled, None) or (None, why not). A blank
    this machine has no value for, or one nobody defined, is a refusal: what
    the guest reads is what they agree to."""
    values = {"until_th": thai_date(until), "until_en": english_date(until)}
    for key, setting in BLANKS.items():
        value = (fields.get(key) or "").strip()
        if value:
            values[key] = value
    missing = []
    for key in _BLANK.findall(text):
        if key not in values and key not in missing:
            missing.append(key)
    if missing:
        names = ", ".join(BLANKS.get(k, "{%s}" % k) for k in missing)
        return None, "ข้อความแจ้งยังมีช่องว่าง: ตั้ง %s ในไฟล์ .env ของเครื่องตู้ก่อน — ไม่เปิดสแกน" % names
    return _BLANK.sub(lambda m: values[m.group(1)], text), None


def return_url(value: str) -> str | None:
    """BOOTH_RETURN_URL: where the screen goes when a guest is done, for a booth
    the check-in kiosk hands over to on the same PC (owner, 23 Nov: "จุดเช็กอินกับ
    ตู้สแกนหน้าเป็นคอมเครื่องเดียวกัน"). From this machine's settings only, never
    from the link that opened the page (that would be an open redirect), and
    https or this machine itself only."""
    url = (value or "").strip()
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"):
        return url
    return None


def parse_until(value: str, now: datetime | None = None) -> datetime:
    """The moment guests' consent ends. ValueError in plain words for a value
    that is not a zoned time, not in the future, or further than the cap."""
    try:
        until = datetime.fromisoformat((value or "").strip())
    except ValueError:
        raise ValueError("BOOTH_CONSENT_UNTIL ต้องเป็นเวลาแบบ 2027-12-02T00:00:00+07:00") from None
    if until.tzinfo is None:
        raise ValueError("BOOTH_CONSENT_UNTIL ต้องมีเขตเวลา เช่น +07:00")
    now = now or datetime.now(timezone.utc).astimezone()
    if until <= now:
        raise ValueError("BOOTH_CONSENT_UNTIL ผ่านไปแล้ว")
    if until - now > timedelta(days=consent.MAX_GUEST_DAYS):
        raise ValueError("BOOTH_CONSENT_UNTIL ไกลเกิน %d วัน" % consent.MAX_GUEST_DAYS)
    return until


def cert_pin(path: Path) -> str:
    """The sha256 of the robot's certificate, from the same PEM deploy sends it."""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(_first_pem(path))).hexdigest()


def _first_pem(path: Path) -> str:
    text = Path(path).read_text(encoding="ascii")
    end = "-----END CERTIFICATE-----"
    return text[:text.index(end) + len(end)]


class Link:
    """HTTPS to the robot, the certificate pinned. Not checked by hostname: the
    robot's DHCP address drifts (memory: the PC's did three times in a month), and
    a pin is stricter than any name on it. The key goes out only after the pin
    matched."""

    def __init__(self, url: str, key: str, pin: str):
        parts = urlsplit(url)
        self.host, self.port = parts.hostname, parts.port or 443
        self.key, self.pin = key, pin

    def post(self, path: str, doc: dict, timeout: float = PUSH_TIMEOUT_S) -> tuple[int, dict]:
        return self._request("POST", path, doc, timeout)

    def get(self, path: str, timeout: float = PUSH_TIMEOUT_S) -> tuple[int, dict]:
        """/guests/status: is the robot there, is the key right, same model."""
        return self._request("GET", path, None, timeout)

    def _request(self, method: str, path: str, doc: dict | None, timeout: float) -> tuple[int, dict]:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE         # the pin below is the check
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=ctx)
        try:
            conn.connect()
            der = conn.sock.getpeercert(binary_form=True)
            if hashlib.sha256(der).hexdigest() != self.pin:
                raise ssl.SSLError("the robot's certificate is not the pinned one")
            headers = {"Authorization": "Bearer " + self.key}
            body = None
            if doc is not None:
                body = json.dumps(doc, ensure_ascii=False).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body, headers)
            reply = conn.getresponse()
            raw = reply.read()
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = {}
            return reply.status, body if isinstance(body, dict) else {}
        finally:
            conn.close()


class Outbox:
    """Saves and revokes on their way to the robot: one file each, in order."""

    def __init__(self, folder: Path, link: Link | None, prefix: str = "/guests/", refusals=None):
        self.folder = folder
        self.link = link
        #: Where the entries go ("/guests/add" on the robot, "/archive/add" on the project computer), and which of
        #: the far side's answers end an entry for good (GUEST_REFUSALS for the robot).
        self.prefix = prefix
        self.refusals = refusals
        self._lock = threading.Lock()
        #: `add` only numbers its file: never behind `_lock`, which a flush holds across the network (review 29 Nov:
        #: a guest's save waited 2.8 s behind a delivery to a computer that was off). The names still sort in order.
        self._seq_lock = threading.Lock()
        self._seq = 0
        #: The last delivery could not reach the far side at all (no answer): the caller may wait before trying again.
        self.unreachable = False

    def add(self, kind: str, doc: dict) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._seq_lock:
            self._seq += 1
            name = "%017d-%04d-%s.json" % (time.time_ns() // 1000, self._seq, kind)
        path = self.folder / name
        faces.write_atomically(path, lambda fh: fh.write(json.dumps(
            {"kind": kind, "doc": doc}, ensure_ascii=False).encode("utf-8")))
        return path

    def pending(self) -> int:
        return len(list(self.folder.glob("*.json"))) if self.folder.is_dir() else 0

    def drop(self, match) -> int:
        """Take back the queued entries `match(entry)` picks (a withdrawal overtaking its own save on the way to the
        archive, a consent past its end): never sent. Under the flush's lock, so never the file being delivered.
        How many."""
        gone = 0
        with self._lock:
            for path in sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []:
                try:
                    entry = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(entry, dict) and match(entry):
                    # Counted whether or not it would go: a file Windows holds (an indexer, a scanner) is still queued
                    # and will be delivered, so the caller still sends what follows it (review 29 Nov).
                    gone += 1
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as exc:
                        logger.warning("a queued entry could not be taken back: %s", type(exc).__name__)
        return gone

    def flush(self, on_done=None) -> dict:
        """Oldest first; stops at the first that could not be delivered, so
        nothing overtakes it. {"sent": n, "pending": n, "error": ...}."""
        sent = 0
        with self._lock:
            files = sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []
            for path in files:
                try:
                    entry = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    logger.warning("an unreadable outbox file was set aside: %s", path.name)
                    path.replace(path.with_suffix(".bad"))
                    continue
                state, detail = self._deliver(entry)
                if state == "later":
                    return {"sent": sent, "pending": len(files) - sent, "error": detail}
                path.unlink(missing_ok=True)
                sent += 1
                if on_done is not None:
                    on_done(entry, state, detail)
        return {"sent": sent, "pending": 0, "error": None}

    def _deliver(self, entry: dict) -> tuple[str, str | None]:
        if self.link is None:
            return "later", "no_link"
        try:
            status, body = self.link.post(self.prefix + str(entry.get("kind")), entry.get("doc") or {})
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            self.unreachable = True
            return "later", type(exc).__name__
        self.unreachable = False
        if 200 <= status < 300:
            # "held" (28 Nov): kept on the robot for the staff to sort out, not greeted yet -- the guest is told so.
            return "accepted", ("held" if isinstance(body, dict) and body.get("state") == "held" else None)
        error = str(body.get("error") or status)
        if 400 <= status < 500 and error in (GUEST_REFUSALS if self.refusals is None else self.refusals):
            return "refused", error
        # Everything else is this setup's fault, not the guest's: a wrong key,
        # a robot still on the old 30-day rule ("bad_consent"), a different face
        # model, the listener off, a wrong address (404). Kept, and said in the
        # corner, until it is fixed -- review 23 Nov: these used to count as the
        # guest's refusal, and a refusal now deletes the scan.
        return "later", error


#: The robot's answers that are about this guest's scan and will not change on a
#: retry: the only ones that end it (`Booth.flush` lets the scan go).
GUEST_REFUSALS = {"same_face", "revoked", "name_taken", "bad_name"}

#: The project computer's answers that end a queued copy for good (app/guest_archive.py): this guest did not agree to
#: a copy there (a booth and a computer on different notices), or the consent ran out while it waited. Anything else
#: (busy, a wrong key, a computer that is off) waits and is said in the corner, as the robot's do.
#: Also a copy it says it will never take as sent (review 29 Nov): withdrawn already ("revoked"), or a document it
#: cannot read -- kept "later", one such copy at the head of the queue held back every withdrawal behind it.
ARCHIVE_REFUSALS = {"not_agreed", "expired", "revoked", "bad_pictures", "bad_vectors", "bad_name", "bad_request"}
#: After the project computer did not answer at all, housekeeping tries again this much later (a save or a
#: withdrawal tries at once): every attempt at a computer that is off is a PUSH_TIMEOUT_S wait in that loop.
ARCHIVE_RETRY_S = 30.0


# --- telling the check-in site a guest's face is saved (owner 14 Dec 2026: "ทำเลย ให้ตู้ส่งข้อมูลสแกนเข้าเว็บ") -----------
# Until now the site (embassy-world-agent-preview) learnt it only when this booth sent a handed-over guest back "done";
# a guest who came back "queued" (the staff phones), or who walked up to the booth, stayed "ยังไม่สแกน" at Reception and
# the kiosk asked them again. Now every save tells the site itself (`Booth.site`, flushed by housekeeping): the guest's
# pass token when check-in handed them over (memory only, as the pass link always was), else a fingerprint of the name
# they gave (`name_key`) -- never the name, never a face. The site's public.booth_face (its migration
# 20261214000003_booth_face.sql) marks that guest, or nobody when the name is not one of its guests'.

#: The site's database: the address and publishable key every page of the site carries -- nothing secret. .env may name
#: another (BOOTH_SITE_URL, BOOTH_SITE_ANON, BOOTH_SITE_EVENT); BOOTH_SITE_URL=off = no reports.
SITE_URL = "https://iikbanjymkwwqzorjjmj.supabase.co"
SITE_ANON = "sb_publishable_cDNaOiXz5CAfPKxDvidNqg_xky2BYkm"
SITE_EVENT = "ew-agent-preview-2026"
SITE_RPC = "/rest/v1/rpc/"
#: The booth's key there: an HMAC of GUEST_SYNC_KEY for this one purpose (the site keeps its sha256 in
#: private.booth_keys; the key opens neither the robot nor an update). `site_key`.
SITE_CONTEXT = b"emma-booth-face-v1"
#: The site's answers that end a report for good. Anything else (no network, "unauthorized" = the site does not know
#: this booth's key yet) waits, said in /status and --check, and goes when it is fixed.
SITE_REFUSALS = {"invalid"}
#: After a report that could not go (no answer, or an answer that is not a yes), housekeeping tries again this much
#: later; a save tries at once.
SITE_RETRY_S = 60.0
_PASS_TOKEN = re.compile(r"[#?&]t=([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(?![0-9a-fA-F-])")


def site_key(guest_key: str) -> str:
    """What this booth proves itself with to the check-in site (`SiteLink`)."""
    if not guest_key:
        raise ValueError("no GUEST_SYNC_KEY")
    return hmac.new(guest_key.encode("utf-8"), SITE_CONTEXT, hashlib.sha256).hexdigest()


def name_key(name) -> str:
    """The fingerprint the site matches a typed name by (its private.name_key, same steps): NFC, every run of spaces one
    space, trimmed, lower case, sha256 hex. The kiosk hands over "name surname" as registered, so an unchanged name is
    found; a nickname is nobody, and nothing is marked."""
    text = " ".join(unicodedata.normalize("NFC", str(name or "")).split()).lower()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pass_token(link) -> str | None:
    """The token in a link to a guest's pass (…/pass.html#t=<uuid>), or None."""
    m = _PASS_TOKEN.search(link) if isinstance(link, str) else None
    return m.group(1).lower() if m else None


class SiteLink:
    """HTTPS to the check-in site's database: a public address with a real certificate, checked as a browser does
    (not pinned like the robot). Posts {"p": doc + this booth's key and event} to a function; answers (status, body),
    the site's error as body["error"]."""

    def __init__(self, url: str, anon: str, key: str, event: str):
        self.url, self.anon, self.key, self.event = url.rstrip("/"), anon, key, event

    def post(self, path: str, doc: dict, timeout: float = PUSH_TIMEOUT_S) -> tuple[int, dict]:
        parts = urlsplit(self.url)
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout,
                                               context=ssl.create_default_context())
        else:                                       # plain http: this machine only (tests); booth_app checks
            conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)
        body = json.dumps({"p": dict(doc, key=self.key, event=self.event)}, ensure_ascii=False).encode("utf-8")
        try:
            conn.request("POST", parts.path.rstrip("/") + path, body,
                         {"apikey": self.anon, "Content-Type": "application/json", "Accept": "application/json",
                          "User-Agent": "emma-scan-booth"})
            reply = conn.getresponse()
            raw = reply.read(65536)
        finally:
            conn.close()
        try:
            answer = json.loads(raw or b"{}")
        except ValueError:
            answer = {}
        answer = answer if isinstance(answer, dict) else {}
        if not 200 <= reply.status < 300:
            return reply.status, {"error": str(answer.get("message") or answer.get("error") or reply.status)}
        return reply.status, answer


class SiteOutbox(Outbox):
    """The site's reports: one file each, as the robot's queue -- except the guest's pass token, which never goes to
    disk (the pass link's rule, review 23 Nov): it waits in memory beside its report, and a report that outlives a
    restart goes with the name's fingerprint alone."""

    def __init__(self, folder: Path, link: SiteLink | None):
        super().__init__(folder, link, prefix=SITE_RPC, refusals=SITE_REFUSALS)
        self._passes: dict[str, str] = {}

    def report(self, doc: dict, token: str | None = None) -> Path:
        ref = secrets.token_hex(8)
        if token:
            self._passes[ref] = token
        return self.add("booth_face", dict(doc, ref=ref))

    def _deliver(self, entry: dict) -> tuple[str, str | None]:
        doc = dict(entry.get("doc") or {})
        ref = doc.pop("ref", None)
        token = self._passes.get(ref) if ref else None
        if token:
            doc["pass"] = token
        state, detail = super()._deliver({"kind": entry.get("kind"), "doc": doc})
        if state != "later" and ref:
            self._passes.pop(ref, None)
        return state, detail

#: The robot's refusals, for the guest in front of the screen. No other name, and
#: nothing they could act on but to ask the staff.
REFUSED_TH = {
    "same_face": "ใบหน้านี้มีอยู่ในระบบของหุ่นแล้วภายใต้ชื่ออื่น — กรุณาแจ้งเจ้าหน้าที่",
    "revoked": "ชื่อนี้เพิ่งถอนความยินยอม — กรุณาแจ้งเจ้าหน้าที่",
    "name_taken": "ชื่อนี้ซ้ำกับคนที่ Emma รู้จักอยู่แล้ว — กรุณาแจ้งเจ้าหน้าที่ แล้วสแกนใหม่ด้วยชื่อที่เติมนามสกุลหรืออักษรย่อ",
}
_REFUSED = "หุ่นยังรับข้อมูลนี้ไม่ได้ — กรุณาแจ้งเจ้าหน้าที่"
#: A guest in the phones' queue agreed to words this booth no longer shows (app/booth_queue.py): never filed under
#: the new ones. They read and agree at the booth again.
NOTICE_CHANGED = "ข้อความแจ้งของตู้เปลี่ยนแล้ว — ให้แขกอ่านและกดยินยอมที่ตู้อีกครั้ง"


# -- the guest's language -------------------------------------------------------------
# Owner, 23 Nov: "อยากให้สามารถเลือกภาษาได้ th en" -- "ค่าเริ่มต้น en". The scan's own words are
# enrollment's and face_scan's, in Thai, shared with the staff station and the call screen;
# the booth puts what ITS guest reads and hears into English here, at its own door
# (scripts/booth_app.py), and leaves those modules alone. Staff-only text (the corner,
# the withdraw panel, --check) stays Thai.
LANGS = ("en", "th")
#: Where the notice file turns from Thai to English (data/policies/event-guest-v1.txt).
NOTICE_SPLIT = "———— English ————"

EN = {
    # the poses (enrollment.STEPS) and what the camera says about a frame (enrollment.SPOKEN, judge)
    "มองตรงมาที่กล้อง": "Look straight at the camera",
    "หันหน้าไปทางขวาของคุณช้าๆ": "Slowly turn your face to your right",
    "หันไปอีกด้านหนึ่ง": "Now slowly turn to the other side",
    "ถอยห่างออกไปสักก้าว": "Take one step back",
    "กลับมามองตรง แล้วยิ้มค้างไว้": "Look straight again and hold a smile",
    "ยังไม่เห็นหน้า": "I can't see your face yet",
    "ทีละคนนะคะ": "One person at a time, please",
    "เข้ามาใกล้อีกนิด": "Come a little closer",
    "อ่านใบหน้าไม่ได้": "I can't read your face, please try again",
    "ครบแล้ว กดบันทึกได้": "All done. Press Save",
    "ครบแล้ว — กดบันทึกได้": "All done. Press Save",
    "ภาพนี้เหมือนใบเดิม ลองขยับอีกนิด": "That looks like the last picture, move a little",
    "ข้ามข้อนี้ — กล้องอยู่ใกล้เกินกว่าจะถอยได้": "Skipped: the camera is too close to step back",
    "เก็บภาพไม่สำเร็จ ลองอีกครั้ง": "Couldn't take the picture, please try again",
    "อ่านภาพไม่ได้ — ลองใหม่": "Couldn't read the picture, please try again",
    "ไม่ได้ส่งภาพมา": "Couldn't read the picture, please try again",
    # the booth's own
    "ยังไม่ได้ยินยอม": "Please read the notice and agree first",
    "ยังไม่ได้เริ่ม หรือยังไม่ได้ยินยอม": "Please read the notice and agree first",
    "ยังเก็บภาพไม่ครบทุกท่า": "Not every pose is done yet",
    "ชื่อนี้มีอยู่แล้ว — เติมนามสกุลหรืออักษรย่อ": "That name is taken. Add a surname or an initial",
    "ใบหน้านี้มีอยู่ในระบบของหุ่นแล้วภายใต้ชื่ออื่น — กรุณาแจ้งเจ้าหน้าที่":
        "This face is already registered under another name. Please ask our staff",
    "ชื่อนี้เพิ่งถอนความยินยอม — กรุณาแจ้งเจ้าหน้าที่": "This name was just withdrawn. Please ask our staff",
    "ชื่อนี้ซ้ำกับคนที่ Emma รู้จักอยู่แล้ว — กรุณาแจ้งเจ้าหน้าที่ แล้วสแกนใหม่ด้วยชื่อที่เติมนามสกุลหรืออักษรย่อ":
        "Emma already knows someone by this name. Please ask our staff, and scan again with a surname or an initial",
    "หุ่นยังรับข้อมูลนี้ไม่ได้ — กรุณาแจ้งเจ้าหน้าที่": "Emma couldn't take this yet. Please ask our staff",
    "ข้อความแจ้งของตู้เปลี่ยนแล้ว — ให้แขกอ่านและกดยินยอมที่ตู้อีกครั้ง":
        "The booth's notice has changed. Please read and agree at the booth again",
    # face_scan's refusals on save
    "ใบหน้านี้มีอยู่ในระบบแล้วภายใต้ชื่ออื่น — ให้พนักงานตรวจที่สถานีลงทะเบียน":
        "This face is already registered under another name. Please ask our staff",
    "ภาพที่เก็บไม่ใช่คนเดียวกันทั้งหมด (มีคนอื่นเข้ามาในภาพ) — ปิดแล้วเริ่มสแกนใหม่":
        "Someone else came into the pictures. Please start again",
    "บันทึกไม่สำเร็จ — ให้พนักงานตรวจที่สถานีลงทะเบียน": "Couldn't save. Please ask our staff",
    # the name rules (enrollment.safe_person_name)
    "ยังไม่ได้ใส่ชื่อ": "Please type a name",
    "ชื่อนี้มีอยู่แล้ว": "That name is taken. Add a surname or an initial",
    "ชื่อขึ้นต้นหรือลงท้ายด้วยจุดไม่ได้": "A name can't start or end with a dot",
    "ชื่อมีจุดติดกันสองตัวไม่ได้": "A name can't have two dots in a row",
    "ชื่อมีอักขระพิเศษที่มองไม่เห็น — พิมพ์ใหม่": "The name has a hidden character. Please type it again",
    "ชื่อใช้ได้เฉพาะตัวอักษร ตัวเลข เว้นวรรค และ . - '": "Use letters, numbers, spaces and . - ' only",
    "ชื่อนี้ใช้เป็นโฟลเดอร์ไม่ได้": "That name can't be used. Please try another",
    "ชื่อนี้ Windows สงวนไว้ ใช้เป็นชื่อไม่ได้": "That name can't be used. Please try another",
}

#: The souvenir photo's answers (app/booth_photos.py error codes, and this booth's own),
#: for the guest at the screen. Nobody's name, nothing to fix but to ask the staff.
_PHOTO_STAFF = "บันทึกรูปไม่สำเร็จ — กรุณาแจ้งเจ้าหน้าที่"
_PRINT_STAFF = "พิมพ์ไม่สำเร็จ — กรุณาแจ้งเจ้าหน้าที่"
PHOTO_TH = {
    "off": "ตู้นี้ยังไม่เปิดถ่ายรูปที่ระลึก",
    "no_session": "ถ่ายรูปที่ระลึกได้หลังลงทะเบียนเสร็จเท่านั้น",
    "no_consent": "ถ่ายรูปที่ระลึกได้หลังลงทะเบียนเสร็จเท่านั้น",
    "bad_frame": "เลือกกรอบรูปอีกครั้ง",
    "bad_image": "เก็บภาพไม่สำเร็จ ลองอีกครั้ง",
    "not_previewed": "ถ่ายรูปก่อน แล้วค่อยกดเก็บ",
    "too_many": "เก็บรูปที่ระลึกได้สูงสุด %d รูปต่อคน" % booth_photos.MAX_PER_GUEST,
    "not_found": "ไม่พบรูปนี้แล้ว",
    "busy": _PHOTO_STAFF, "index_unreadable": _PHOTO_STAFF, "write_failed": _PHOTO_STAFF,
    "consent_unreadable": _PHOTO_STAFF, "bad_expiry": _PHOTO_STAFF,
}
#: print_photo's answers. "sent" is the spooler's yes, not paper in a hand (booth_photos.print_photo).
PRINT_TH = {
    "too_many": "พิมพ์รูปนี้ครบ %d ใบแล้ว" % booth_photos.MAX_PRINTS,
    "not_found": "ไม่พบรูปนี้แล้ว",
}
EN.update({
    "ตู้นี้ยังไม่เปิดถ่ายรูปที่ระลึก": "Souvenir photos are not on at this booth",
    "ถ่ายรูปที่ระลึกได้หลังลงทะเบียนเสร็จเท่านั้น": "A souvenir photo can be taken only right after you register",
    "เลือกกรอบรูปอีกครั้ง": "Please pick a frame again",
    "ถ่ายรูปก่อน แล้วค่อยกดเก็บ": "Take the photo first, then keep it",
    PHOTO_TH["too_many"]: "You can keep up to %d souvenir photos" % booth_photos.MAX_PER_GUEST,
    "ไม่พบรูปนี้แล้ว": "This photo isn't here any more",
    _PHOTO_STAFF: "Couldn't keep the photo. Please ask our staff",
    PRINT_TH["too_many"]: "This photo has been printed %d times already" % booth_photos.MAX_PRINTS,
    _PRINT_STAFF: "Couldn't print. Please ask our staff",
})
_EN_PATTERNS = (
    (re.compile(r"^มี (\d+) หน้าในภาพ — ทีละคน$"), lambda m: "%s faces in the picture, one person at a time" % m.group(1)),
    (re.compile(r"^เข้ามาใกล้อีกนิด \(.*\)$"), lambda m: EN["เข้ามาใกล้อีกนิด"]),
    (re.compile(r"^ชื่อยาวเกิน (\d+) ตัวอักษร$"), lambda m: "A name can be at most %s characters" % m.group(1)),
)
#: Anything Thai with no English here: a refusal nobody wrote English for. Said plainly,
#: never shown in Thai to a guest who chose English.
EN_FALLBACK = "Something isn't right. Please ask our staff"


def _is_thai(text: str) -> bool:
    return any("\u0e00" <= ch <= "\u0e7f" for ch in text)


def to_en(text):
    """One guest-facing sentence in English (see EN)."""
    if not isinstance(text, str) or not text or not _is_thai(text):
        return text
    if text in EN:
        return EN[text]
    for suffix, english in ((" — ข้าม (กล้องใกล้เกินไป)", " (skipped: camera too close)"),):
        if text.endswith(suffix):
            head = to_en(text[: -len(suffix)])
            return head + english if head != EN_FALLBACK else EN_FALLBACK
    m = re.match(r"^(.+?) \(ตอนนี้ \d+px ขอ \d+px\)$", text)
    if m:
        return to_en(m.group(1))
    for pattern, render in _EN_PATTERNS:
        m = pattern.match(text)
        if m:
            return render(m)
    return EN_FALLBACK


def in_language(reply, lang):
    """A booth reply in the guest's language: what they read (prompt, reason, steps)
    and hear (say). Thai is the scan's own; nothing changes for it."""
    if lang != "en" or not isinstance(reply, dict):
        return reply
    out = dict(reply)
    for key in ("prompt", "reason", "say"):
        if key in out:
            out[key] = to_en(out[key])
    if isinstance(out.get("steps"), list):
        out["steps"] = [dict(s, prompt=to_en(s.get("prompt"))) if isinstance(s, dict) else s for s in out["steps"]]
    return out


#: What the screen shows in its smaller second line, under the guest's language (owner 27 Nov:
#: "ปรับ uxui kiosk ให้เป็นภาษาอังกฤษเด่นกว่า" -- English first and large, Thai beneath it).
BILINGUAL = ("prompt", "reason")


def bilingual(reply, lang):
    """`in_language`, plus `also`: the same sentences in the other language, for the line beneath.
    Only what differs: a sentence that is already the same in both (a name, an English refusal
    nobody wrote Thai for) is not said twice."""
    out = in_language(reply, lang)
    if not isinstance(reply, dict):
        return out
    other = in_language(reply, "th" if lang == "en" else "en")
    for side in (out, other):
        for k in BILINGUAL:
            if isinstance(side.get(k), str):
                side[k] = _PIXELS.sub("", side[k])
    also = {k: other[k] for k in BILINGUAL
            if isinstance(other.get(k), str) and other[k] and other[k] != out.get(k)}
    if also:
        out["also"] = also
    return out


#: The scan's Thai carries pixel counts for whoever runs the staff station ("(ตอนนี้ 150px ขอ 120px)").
#: The guest reads the sentence; a number in pixels is not an instruction anybody can follow.
_PIXELS = re.compile(r"\s*\((?:ตอนนี้ )?\d+px ขอ \d+px[^)]*\)")


def notice_in(text: str, lang: str) -> str:
    """The notice in one language: the file holds both, Thai first (NOTICE_SPLIT)."""
    if NOTICE_SPLIT not in text:
        return text
    th, en = text.split(NOTICE_SPLIT, 1)
    return (en if lang == "en" else th).strip() + "\n"


def _turned(scan: enrollment.Session) -> list[int]:
    """Which ways this guest has already turned (enrollment's `side`: -1 = to their own right, +1 =
    to their own left). The screen's arrow for "now the other side" points by it: the booth may have
    no sound (owner 27 Nov: "ตู้อาจจะไม่มีเสียง"), and enrollment accepts either side first, so an
    arrow that assumed the right would point a guest who turned left back the way they had been."""
    with scan._lock:
        return sorted({p.get("side") for p in scan._pending if p.get("side") in (-1, 1)})


def judge_frame(scan: enrollment.Session, what: str, image, full_width=None) -> tuple[dict, float] | None:
    """One picture judged by THIS scan (`capture` for what="capture", else `judge`) and how long the face model took,
    in ms; None for something that is not a picture. The one judging road of every frame that is not the booth's own
    camera: the staff phone that was rung (`Booth.judge_for`) and the phones' queue (app/booth_queue.py, owner 30 Nov)
    -- whose scans are per guest, so there is no "the booth's scan" to check against there."""
    frame = enrollment.decode_data_url(image)
    if frame is None:
        return None
    t = time.monotonic()
    judged = scan.capture(frame, full_width) if what == "capture" else scan.judge(frame, full_width)
    return judged, (time.monotonic() - t) * 1000


def _photo_no(code: str) -> dict:
    return {"ok": False, "error": code, "reason": PHOTO_TH.get(code, _PHOTO_STAFF)}


def image_bytes(value) -> bytes | None:
    """A picture the page sent as a data URL (base64), as bytes; None for anything else. What it
    is a picture of is booth_photos' to decide (it opens JPEG/PNG/WEBP only, within its limits)."""
    if not isinstance(value, str) or not value.startswith("data:image/"):
        return None
    head, sep, data = value.partition(",")
    if not sep or not head.endswith(";base64"):
        return None
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    return raw if 0 < len(raw) <= booth_photos.MAX_BYTES else None


def printer_ready() -> bool:
    """Whether a Print button means anything: print_photo's own first gates (BOOTH_PHOTO_PRINTER set,
    a printer that prints on paper, printing not switched off), asked without printing anything."""
    printer = os.getenv("BOOTH_PHOTO_PRINTER", "").strip()
    return (bool(printer) and bool(settings.print_enabled)
            and not any(word in printer.lower() for word in booth_photos._NOT_PAPER))


# ---- the booth's camera, mounted turned ---------------------------------------------------------------------
# Owner, 27 Nov 2026, with photos of the real booth: "ปรับกล้องด้วยได้ไหมตอนนี้กล่องต้องปรับไปอีก 90 องศา" -- the camera in
# the white kiosk sits a quarter turn off: the scan circle showed the room sideways, and the face detector (which
# finds upright faces) told a guest standing close to "come a little closer". The setting is how far, CLOCKWISE,
# the camera's picture is turned so that people stand upright in it. The page applies it to everything that comes
# from the camera -- the circle's preview, the frames sent for detection (so "closer", the pose and the side
# turned are worked out on an upright face), the souvenir photo and its preview -- from this one number: what the
# guest sees and what is judged cannot disagree. This program only keeps the number; it never turns a picture.
# BOOTH_CAMERA_ROTATE in .env is where it starts (0 = as today); staff turn it live from the staff panel, and that
# choice is kept on this machine (`camera_file`, beside the kiosk profile -- the folder an update already keeps)
# and wins over .env until changed again. Staff only, with BOOTH_PIN (`staff_turn_camera`): the panel opens for
# anybody who taps "ทีมงาน", and a turn that sticks is every later guest's scan stuck on "Look straight" (review 27 Nov).
CAMERA_TURNS = (0, 90, 180, 270)

#: BOOTH_PIN as the booth's own PIN pad can type it (the pad has the ten digits and nothing else): a PIN with a
#: letter in it cannot be typed at the screen at all, so nobody could withdraw a guest there or turn the camera.
PIN_DIGITS = (4, 8)


def pin_problem(pin) -> str | None:
    """Why BOOTH_PIN cannot be the booth's PIN (Thai, for --check), or None. Never says the PIN itself."""
    text = (pin or "").strip() if isinstance(pin, str) else ""
    if not text:
        return "ยังไม่ได้ตั้ง"
    if not re.fullmatch(r"[0-9]+", text):          # ASCII only: str.isdigit() also takes Thai digits (๑๒๓), not on the pad
        return "มีตัวที่ไม่ใช่เลข 0–9 (แป้น PIN บนจอตู้มีแต่ตัวเลข พิมพ์ไม่ได้)"
    if len(text) < PIN_DIGITS[0]:
        return "สั้นกว่า %d หลัก (เดาง่าย)" % PIN_DIGITS[0]
    if len(text) > PIN_DIGITS[1]:
        return "ยาวกว่า %d หลัก" % PIN_DIGITS[1]
    return None


def camera_turn(value) -> int | None:
    """0 / 90 / 180 / 270 from a setting or the page ("90", 90, "-90" = 270); None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str):
        text = value.strip().lower().replace("°", "").replace("deg", "").strip()
        if not re.fullmatch(r"-?\d{1,4}", text):
            return None
        value = int(text)
    if not isinstance(value, int):
        return None
    turn = value % 360
    return turn if turn in CAMERA_TURNS else None


def load_camera_turn(path: Path | None) -> int | None:
    """The turn staff saved on this machine, or None (no file, unreadable, not one of the four)."""
    if path is None:
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return camera_turn(doc.get("rotate")) if isinstance(doc, dict) else None


#: What the page says it sees (owner 27 Nov: the booth's panel draws everything small; nobody knows its real size
#: yet): its CSS viewport, devicePixelRatio and the screen, as numbers only, for the staff panel and the terminal.
def screen_report(doc) -> dict | None:
    if not isinstance(doc, dict):
        return None

    def pair(v, top):
        if not (isinstance(v, (list, tuple)) and len(v) == 2):
            return None
        try:
            a, b = (int(round(float(x))) for x in v)
        except (TypeError, ValueError, OverflowError):
            return None
        return [a, b] if 0 < a <= top and 0 < b <= top else None

    inner, screen = pair(doc.get("inner"), 20000), pair(doc.get("screen"), 20000)
    try:
        dpr = round(float(doc.get("dpr")), 3)
    except (TypeError, ValueError):
        dpr = None
    if inner is None or dpr is None or not (0.1 <= dpr <= 10):
        return None
    return {"inner": inner, "dpr": dpr, "screen": screen}


def screen_line(seen: dict) -> str:
    """One line for the terminal: what the page sees, and whether that is the size it was made for."""
    w, h = seen["inner"]
    text = "จอตู้ (ที่หน้าเห็น): %d×%d px · devicePixelRatio %s" % (w, h, ("%g" % seen["dpr"]))
    if seen.get("screen"):
        text += " · screen %d×%d" % tuple(seen["screen"])
    if min(w, h) > 1300:
        text += (" — กว้างเกินที่ออกแบบ (1080) ตัวหนังสือจะเล็ก: เปิดจอด้วย start-scan-booth.cmd"
                 " หรือตั้ง BOOTH_SCREEN_SCALE")
    return text


#: How the robot answered the last /guests/status, for the corner and --check.
ROBOT_STATES_TH = {
    "ok": "หุ่นพร้อมรับข้อมูล",
    "no_link": "ยังไม่ได้ตั้งที่อยู่หุ่น (GUEST_SYNC_URL / GUEST_SYNC_KEY)",
    "unreachable": ("ติดต่อหุ่นไม่ได้ — ตู้กับหุ่นอยู่ Wi-Fi วงเดียวกันไหม, ที่อยู่ใน GUEST_SYNC_URL "
                    "ยังเป็นของหุ่นไหม, หุ่นเปิดแอป Emma อยู่ไหม"),
    "certificate": "ใบรับรองของหุ่นไม่ตรงกับ GUEST_SYNC_CERT — ใช้ไฟล์ certs/lan-cert.pem ชุดเดียวกับที่ส่งขึ้นหุ่น",
    "key": "หุ่นปฏิเสธกุญแจ — GUEST_SYNC_KEY ของตู้กับของหุ่นไม่ตรงกัน (robot_server.py secrets)",
    "locked": "หุ่นล็อกตู้ไว้ 1 นาที (กุญแจผิดหลายครั้ง)",
    "model": "โมเดลใบหน้าของตู้กับหุ่นคนละรุ่น — หุ่นจะไม่รับข้อมูล",
    "old": ("หุ่นยังใช้โค้ดเก่า (เก็บได้ 30 วัน หรือยังไม่รู้จักข้อความแจ้งที่ตู้ใช้) — python scripts/robot_server.py deploy ก่อน"),
    "off": "หุ่นยังไม่เปิดรับแขก (FACE_GUESTS_FILE / GUEST_SYNC_PORT ใน robot.env แล้ว deploy)",
    "error": "หุ่นตอบผิดปกติ",
}
ROBOT_CHECK_S = 30.0


#: The scan's poses (enrollment.STEPS keys), short, for the staff.
STEP_TH = {"front": "มองตรง", "side_a": "หันขวา", "side_b": "หันอีกด้าน", "far": "ถอยห่าง", "front2": "มองตรงยิ้ม"}
SOURCE_TH = {"booth": "กล้องตู้", "phone": "โทรศัพท์"}


class ScanClock:
    """How one scan went, in numbers and the booth's own words -- never a picture, never a name.

    Owner, 28 Nov 2026: "บางทีแสกนไวบ้างช้าบ้าง ทำแสกนของเรามันดีๆแล้วนิ่ง". Why one scan took four times another is
    read here, not guessed: per pose its seconds, how many frames were judged and why they did not pass (the booth's
    own reason, as the guest saw it), the face model's time per frame, and for a phone its round trip. Said in the
    booth's terminal and on the staff panel (/status `scan_timing`) when the scan completes or is let go."""

    def __init__(self, scan, now: float):
        self.scan, self.t0, self.last = scan, now, now
        self.sources: set[str] = set()
        self.steps: dict[str, dict] = {}
        self.order: list[str] = []
        self.current: str | None = None
        self.judge_ms: list[float] = []
        self.net_ms: list[float] = []
        self.done = False

    def note(self, source: str, what: str, reply: dict, judge_ms: float, net_ms, now: float) -> bool:
        """One judged frame. True when this frame completed the scan."""
        self.sources.add(source)
        self.last = now
        self.judge_ms.append(judge_ms)
        if isinstance(net_ms, (int, float)) and not isinstance(net_ms, bool) and 0 <= net_ms < 60000:
            self.net_ms.append(float(net_ms))
        key = reply.get("step") if "step" in reply else self.current
        if self.current is not None and what == "capture":
            self.steps[self.current]["captures"] += 1
        if key != self.current:
            if self.current is not None:
                self.steps[self.current]["end"] = now
            if key is not None and key not in self.steps:
                self.steps[key] = {"start": now, "end": None, "looks": 0, "passed": 0, "captures": 0, "why": {}}
                self.order.append(key)
            self.current = key
        if key is not None and what == "look":
            row = self.steps[key]
            row["looks"] += 1
            if reply.get("ok") is True:
                row["passed"] += 1
            else:
                why = str(reply.get("reason") or "")[:60]
                if why:
                    row["why"][why] = row["why"].get(why, 0) + 1
        if key is None and not self.done:
            self.done = True
            return True
        return False

    def summary(self, now: float | None = None) -> dict:
        end = self.last if now is None else now
        rows = []
        for key in self.order:
            row = self.steps[key]
            secs = ((row["end"] if row["end"] is not None else end) - row["start"])
            why = sorted(row["why"].items(), key=lambda kv: -kv[1])[:2]
            rows.append({"step": key, "step_th": STEP_TH.get(key, key), "seconds": round(secs, 1),
                         "looks": row["looks"], "passed": row["passed"], "captures": row["captures"],
                         "why": [{"reason": r, "times": n} for r, n in why]})

        def mid(values):
            return round(sorted(values)[len(values) // 2]) if values else None

        doc = {"done": self.done, "seconds": round(end - self.t0, 1), "source": "+".join(sorted(self.sources)),
               "steps": rows, "judge_ms": mid(self.judge_ms), "net_ms": mid(self.net_ms),
               "stuck": None if self.done else STEP_TH.get(self.current or "", self.current)}
        doc["line"] = self._line(doc)
        return doc

    @staticmethod
    def _line(doc: dict) -> str:
        source = " + ".join(SOURCE_TH.get(s, s) for s in doc["source"].split("+") if s) or "?"
        head = ("สแกนล่าสุด (%s): ครบใน %.0f วิ" % (source, doc["seconds"]) if doc["done"]
                else "สแกนล่าสุด (%s): ไม่ครบ — หยุดที่ท่า %s หลัง %.0f วิ" % (source, doc["stuck"] or "?", doc["seconds"]))
        parts = [head]
        if doc["steps"]:
            slow = max(doc["steps"], key=lambda r: r["seconds"])
            missed = slow["looks"] - slow["passed"]
            why = ", ".join("'%s' ×%d" % (w["reason"], w["times"]) for w in slow["why"])
            parts.append("ช้าสุด %s %.1f วิ (ไม่ผ่าน %d จาก %d ภาพ%s)"
                         % (slow["step_th"], slow["seconds"], missed, slow["looks"], (": " + why) if why else ""))
        if doc["judge_ms"] is not None:
            parts.append("ตัดสินภาพ ~%d ms" % doc["judge_ms"])
        if doc["net_ms"] is not None:
            parts.append("รับส่งภาพกับโทรศัพท์ ~%d ms" % doc["net_ms"])
        return " · ".join(parts)


class Booth:
    def __init__(self, store: Path = DEFAULT_STORE, until: datetime | None = None, station: str = "booth-1",
                 link: Link | None = None, fields: dict[str, str] | None = None, back: str | None = None,
                 camera_file: Path | None = None, archive: Link | None = None, site: SiteLink | None = None):
        if until is None:
            raise ValueError("BOOTH_CONSENT_UNTIL ยังไม่ได้ตั้ง — ไม่มีวันหมดอายุ ไม่เปิดสแกน")
        self.store = Path(store)
        self.until = until
        self.station = station
        self.fields = dict(fields or {})
        self.back = back
        self.outbox = Outbox(self.store / "outbox", link)
        #: The project computer's copy (app/guest_archive.py, owner 29 Nov): its own queue, so a computer that is off
        #: never holds up the robot, and the reverse. Used only for guests whose notice says so (`archive_on`).
        self.archive = Outbox(self.store / "archive_outbox", archive, prefix="/archive/", refusals=ARCHIVE_REFUSALS)
        self._archive_error: str | None = None
        self._archive_next = 0.0
        #: The check-in site's reports (owner 14 Dec 2026): "this guest's face is saved", so Reception and the kiosk know.
        self.site = SiteOutbox(self.store / "site_outbox", site)
        self._site_error: str | None = None
        self._site_next = 0.0
        self._lock = threading.RLock()
        self._scan: enrollment.Session | None = None
        self._consented = False
        self._touched = 0.0
        self._results: dict[str, tuple[str, str | None]] = {}
        #: Names a `save` is waiting on right now: their result is that save's to tell.
        self._waiting: set[str] = set()
        #: Refusals nobody stood there for (the queue delivered them later): the
        #: corner counts them, the terminal names them (`take_late_refusals`).
        self.late_refused = 0
        self._push_error: str | None = None
        self._robot: dict = {"state": "no_link" if link is None else None, "guests": None, "at": 0.0}
        self._handoff: tuple[str, float, str | None] | None = None
        #: The guest check-in handed over, once their page claimed them (`claim_hand_over`): their registered name and
        #: -- only while the phones' queue could use it (app/booth_queue.py, owner 30 Nov) -- the link to their pass.
        #: `start` binds it to that guest's scan as `_guest`; every end of that scan (cancel, save, a new guest, the
        #: walk-off sweep, the queue taking them) lets it go. Memory only: the pass link is never written or logged.
        self._arrival: tuple[str, str | None, float] | None = None
        self._guest: dict | None = None
        #: The camera staff picked in the corner, for every page after (a hand-over is a
        #: fresh page load and used to fall back to the default camera each time). An id, no picture.
        self.camera: str | None = None
        #: This guest's language, as the page last sent it (every POST carries it; the
        #: page starts every guest in English, owner 23 Nov "ค่าเริ่มต้น en"). Replies are
        #: put into it at booth_app's door; the methods here answer in the scan's Thai.
        self.lang = "en"
        #: The souvenir photo of the guest who has just saved: {"name", "ids", "shot", "frame"}, or
        #: None. The name is the one `save` filed -- the page never names whose photo it is.
        self._photo: dict | None = None
        #: How the mounted camera's picture is turned (CAMERA_TURNS): staff's saved choice on this machine,
        #: else BOOTH_CAMERA_ROTATE, else 0. `camera_rotate_from` says which, for the panel and --check.
        self.camera_file = Path(camera_file) if camera_file else None
        self.camera_rotate_env = os.getenv("BOOTH_CAMERA_ROTATE", "").strip()
        saved, env = load_camera_turn(self.camera_file), camera_turn(self.camera_rotate_env)
        if saved is not None:
            self.camera_rotate, self.camera_rotate_from = saved, "saved"
        elif env is not None:
            self.camera_rotate, self.camera_rotate_from = env, "env"
        else:
            self.camera_rotate, self.camera_rotate_from = 0, "default"
        #: The booth's screen: what booth_app opened it at (`panel`: the panel's size and the scale factor)
        #: and what the page says it sees (`screen`, screen_report). Numbers only.
        self.panel: dict | None = None
        self.screen: dict | None = None
        #: How the scan in hand is going (ScanClock), and how the last one went (its summary, for /status).
        self._clock: ScanClock | None = None
        self._summed = None
        self.last_scan: dict | None = None
        self._configure()

    def _configure(self) -> None:
        """This process's enrolment store is the booth's own, not the machine's."""
        self.store.mkdir(parents=True, exist_ok=True)
        enrollment.ENROLLED = self.store / "enrolled"
        settings.face_gallery = str(self.store / "gallery.npz")
        # `enrollment.review`'s same-face check at the event's bar (guests._same_face_elsewhere).
        settings.face_threshold = max(settings.face_threshold, settings.face_approach_threshold)
        # The souvenir photos live with the guests they belong to: withdrawn, purged and wiped with them.
        booth_photos.configure(self.store / "photos")

    # -- one guest ----------------------------------------------------------

    def _alive(self) -> None:
        self._touched = time.monotonic()

    def notice(self) -> tuple[str | None, str | None]:
        """The words this guest reads, in their language, or why there are none.
        Every blank is checked in the whole file, both languages."""
        raw = policy_text()
        if raw is None:
            return None, "ยังไม่มีข้อความแจ้งเตือน (data/policies/%s.txt) — ไม่เปิดสแกน" % consent.EVENT_GUEST
        # v3 with no GUEST_ARCHIVE_URL yet still scans (29 Nov, when v3 was approved): the copy -- pictures included --
        # waits in this booth's own queue (`archive`, "no_link") until the line is set, as a robot that is away does,
        # and --check / the staff corner say so. Refusing the scan instead would stop the booth for the minutes
        # between a code update and the .env line, and nothing a guest agreed to is lost by waiting.
        text, why = notice(raw, self.until, self.fields)
        return (notice_in(text, self.lang), None) if text is not None else (None, why)

    def set_lang(self, lang) -> dict:
        """The guest tapped EN / ไทย: the notice again in that language."""
        if lang in LANGS:
            self.lang = lang
        text, _why = self.notice()
        return {"ok": True, "lang": self.lang, "consent_text": text}

    def start(self, lang=None) -> dict:
        """The notice, and a fresh scan. Whatever was open is dropped."""
        if lang in LANGS:
            self.lang = lang
        text, why = self.notice()
        if text is None:
            return {"ok": False, "reason": why}
        with self._lock:
            if self._scan is not None:
                self._scan.discard()
            self._end_clock()
            # guest_lock (owner 28 Nov, "ทำไมให้มันโฟกัสคนหน้าพอ"): after the first shot the scan follows THIS guest's face,
            # not whoever is biggest in the frame (enrollment.LOCK_FLOOR).
            self._scan, self._consented = enrollment.Session(guest_lock=True, step_back=step_back()), False
            self._photo = None                 # the last guest's shot is not the next one's
            # The guest check-in just handed over is this scan's (their page claims, then starts): anybody else's
            # hand-over is not. Claimed more than HANDOFF_S ago = not this guest.
            arrival, self._arrival = self._arrival, None
            fresh = arrival is not None and time.monotonic() - arrival[2] <= HANDOFF_S
            self._guest = {"name": arrival[0], "pass": arrival[1]} if fresh else None
            self._alive()
            return {"ok": True, "consent_text": text, "consent_version": consent.EVENT_GUEST, "lang": self.lang,
                    "until": self.until.isoformat(timespec="minutes"), **self._scan.state()}

    def answer(self, agree) -> dict:
        """Only JSON true is a yes; anything else ends the scan."""
        with self._lock:
            if agree is not True or self._scan is None:
                self.cancel()
                return {"ok": True, "closed": True}
            self._consented = True
            self._alive()
            return {"ok": True, **self._scan.state()}

    def _live(self) -> enrollment.Session | None:
        with self._lock:
            self._alive()
            return self._scan if self._consented else None

    def look(self, image, full_width=None) -> dict:
        scan = self._live()
        frame = enrollment.decode_data_url(image)
        if scan is None or frame is None:
            return {"ok": False, "reason": "ยังไม่ได้เริ่ม หรือยังไม่ได้ยินยอม", "box": None}
        t = time.monotonic()
        reply = face_scan._frame_reply(scan.judge(frame, full_width))
        self._note(scan, "booth", "look", reply, (time.monotonic() - t) * 1000)
        return {**reply, "turned": _turned(scan)}

    def capture(self, image, full_width=None) -> dict:
        scan = self._live()
        frame = enrollment.decode_data_url(image)
        if scan is None or frame is None:
            return {"ok": False, "reason": "ยังไม่ได้เริ่ม หรือยังไม่ได้ยินยอม"}
        t = time.monotonic()
        reply = face_scan._frame_reply(scan.capture(frame, full_width))
        self._note(scan, "booth", "capture", reply, (time.monotonic() - t) * 1000)
        return {**reply, "turned": _turned(scan)}

    # -- the staff phone's frames (app/booth_phone.py, owner 28 Nov 2026) -----

    def consented_scan(self) -> enrollment.Session | None:
        """The scan a guest has agreed to right now, or None -- without touching its clock: a staff phone asks on
        every poll, and a poll is not the guest being here."""
        with self._lock:
            return self._scan if self._consented else None

    def judge_for(self, scan, what: str, image, full_width=None, net_ms=None) -> dict:
        """`look` (what="look") or `capture` for a frame that must land in THIS scan: the one a staff phone was handed
        for this guest. The same judging as the booth's own camera (the same session, `_frame_reply`, `_turned`);
        what differs is only that "whatever scan is open" is not good enough -- a phone's frame that arrives after
        this guest cancelled and the next one agreed must not become the next guest's pose.

        Review 28 Nov, two more: only a frame with a face in it is the guest still being here (`_alive`): a phone
        left on a counter sending frames of nothing used to keep this scan -- the consent, the crops -- for good. And
        the guest can leave WHILE a frame is judged (the lock is not held over the face model): a capture that
        finishes after the scan was dropped would leave its crop in an object nobody owns, so it is dropped too."""
        refused = {"ok": False, "reason": "ยังไม่ได้เริ่ม หรือยังไม่ได้ยินยอม", "box": None}
        with self._lock:
            if scan is None or scan is not self._scan or not self._consented:
                return refused
        done = judge_frame(scan, what, image, full_width)
        if done is None:
            return refused
        judged, judge_ms = done
        with self._lock:
            live = scan is self._scan and self._consented
            if live and (judged.get("box") or judged.get("ok") is True):
                self._alive()
        if not live:
            scan.discard()                     # not this booth's scan any more: whatever this frame added goes
            return refused
        reply = face_scan._frame_reply(judged)
        self._note(scan, "phone", "capture" if what == "capture" else "look", reply, judge_ms, net_ms)
        return {**reply, "turned": _turned(scan)}

    # -- how the scan went (ScanClock: owner 28 Nov, "บางทีแสกนไวบ้างช้าบ้าง") ---------------------------

    def _note(self, scan, source: str, what: str, reply: dict, judge_ms: float, net_ms=None) -> None:
        with self._lock:
            if scan is not self._scan or scan is self._summed:
                return                                   # a frame of a scan already let go, or already summed up
            now = time.monotonic()
            if self._clock is None or self._clock.scan is not scan:
                self._end_clock()
                self._clock = ScanClock(scan, now)
            if self._clock.done:
                return
            if self._clock.note(source, what, reply, judge_ms, net_ms, now):
                self._end_clock()

    def _say_batch(self, result: dict) -> None:
        """How alike the scan's shots were, in the booth's terminal when it mattered (a shot left out, or the scan
        refused): numbers and pose names only. The enrolment log line has them all, but nothing on the booth showed
        it (no logging configured) -- "why was a lone guest refused" had no evidence anywhere (28 Nov)."""
        dropped, link = result.get("dropped") or [], result.get("link")
        if link is None or (result.get("ok") and not dropped):
            return
        floor = enrollment.LINK_FLOOR
        if result.get("ok"):
            line = "บันทึกแล้ว — ตัดภาพท่า %s ที่ไม่เหมือนภาพอื่นออก (ความเหมือน %.2f < %.2f)" % (
                ", ".join(STEP_TH.get(k, k) for k in dropped), link, floor)
        else:
            line = "ไม่บันทึก — ภาพที่เข้ากันเหลือไม่พอ (ความเหมือน %.2f < %.2f)" % (link, floor)
        if self.last_scan is not None:                  # the staff panel's line of this scan says it too
            self.last_scan = dict(self.last_scan, line=self.last_scan["line"] + " · " + line)
        try:
            print(line, flush=True)
        except (OSError, UnicodeError):
            pass

    def _end_clock(self) -> None:
        """The scan in hand is over (complete, cancelled, or a new guest started): its summary to the terminal and
        /status. Numbers and the booth's own words only -- no name exists yet at this point."""
        clock, self._clock = self._clock, None
        if clock is None or not clock.order:
            return
        self._summed = clock.scan                        # one summary per scan: a frame after it starts none
        self.last_scan = clock.summary()
        try:
            print(self.last_scan["line"], flush=True)
        except (OSError, UnicodeError):                  # a terminal that cannot take it never stops a scan
            pass

    def alive(self) -> dict:
        """The page says the guest is still typing their name: typing touched nothing
        here, and a slow reader saved into "ยังไม่ได้ยินยอม" (review 23 Nov). The 90 s
        for somebody who walked off stays: it counts from their last keystroke."""
        return {"ok": self._live() is not None}

    def in_use(self, now: float | None = None) -> bool:
        """A guest anywhere in the booth's hands: a scan (agreed or not yet), the photo step after it (both let go by
        `sweep` once they walk off), or a name handed over by check-in that the page has not taken yet.
        scripts/booth_run.py restarts the booth for an update only when this is False and nobody has touched it for a
        while. Touches nothing: unlike `_live`, asking does not count as the guest still being there."""
        now = time.monotonic() if now is None else now
        held = self._handoff
        with self._lock:
            return (self._scan is not None or self._photo is not None
                    or (held is not None and now - held[1] <= HANDOFF_S))

    def cancel(self) -> dict:
        """The scan, or the photo step after it, ends: their pictures leave memory."""
        with self._lock:
            if self._scan is not None:
                self._scan.discard()
            self._end_clock()
            self._scan, self._consented = None, False
            self._photo = None
            self._guest = None                 # their pass link goes with them
        return {"ok": True, "closed": True}

    def sweep(self, now: float | None = None) -> None:
        """Somebody's face does not stay in memory because they walked away."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if (self._scan is not None or self._photo is not None) and now - self._touched > IDLE_S:
                self.cancel()

    def save(self, name) -> dict:
        """File them here, queue them for the robot, and try once while they wait."""
        return self._save(name)

    def save_queued(self, scan: enrollment.Session, name, version: str, pass_url: str | None = None) -> dict:
        """A guest the phones' queue scanned (app/booth_queue.py, owner 30 Nov: the nickname set on the staff phone):
        the booth's own save, every rule of it -- the name rules, "ต้น -2", the robot's queue, the project computer's
        copy, the consent record -- for THAT guest's scan, which is not this screen's. `version`: the notice they
        agreed to at the booth; a booth that shows other words now is not what they agreed to. No souvenir photo: that
        step is on the booth's screen, and they are at the phone. `pass_url`: the pass link the queue held for that
        guest, for the check-in site's report (memory only)."""
        return self._save(name, queued=(scan, version), pass_url=pass_url)

    def _save(self, name, queued: tuple | None = None, pass_url: str | None = None) -> dict:
        with self._lock:
            if queued is None:
                scan, version = self._scan, consent.EVENT_GUEST
                if scan is None or not self._consented:
                    return {"ok": False, "reason": "ยังไม่ได้ยินยอม"}
                pass_url = (self._guest or {}).get("pass")      # the handed-over guest's, before the save lets it go
            else:
                scan, version = queued
                if scan is None or version != consent.EVENT_GUEST:
                    return {"ok": False, "reason": NOTICE_CHANGED}
            if scan.state()["step"] is not None:
                return {"ok": False, "reason": "ยังเก็บภาพไม่ครบทุกท่า"}
            try:
                name = enrollment.safe_person_name(name if isinstance(name, str) else "")
                # Owner, 28 Nov: "เวลาแสกนไม่ต้องมาเช็คว่ามีหรือไม่มี จะได้เก็บทุกคน แล้วค่อยมาจัดการทีหลัง". A name this booth
                # already holds used to be refused ("ชื่อนี้มีอยู่แล้ว"); now the second "ต้น" is kept as "ต้น -2" (two
                # people, two records -- Emma says "ต้น", guests.spoken_name), and a face already here under another
                # name is kept too (gallery_check below; the robot holds it for the staff, app/guests.py HELD_FILE).
                asked = name
                name = guests.free_name(name, face_scan._name_taken)
            except face_scan.ScanError as exc:
                return {"ok": False, "reason": exc.reason}
            except ValueError as exc:
                return {"ok": False, "reason": str(exc)}
            keyed = scan.keyed_vectors(ROWS)
            # An answer about an earlier scan under this name (refused, let go)
            # must not be told to this guest as theirs.
            self._results.pop(name, None)
            settings.face_consent_days = (self.until - datetime.now(timezone.utc).astimezone()) / timedelta(days=1)
            # trim (owner 28 Nov, two colleagues alone at the booth refused as "someone else came into the pictures"):
            # one shot that does not look like the rest is left out instead of the whole scan refused.
            result = scan.save(name, add_to_gallery=True, consent_version=version, gallery_check=False,
                               trim=True)
            self._say_batch(result)
            if not result.get("ok"):
                return {"ok": False, "reason": face_scan._screen_reason(str(result.get("reason") or ""))}
            # The robot gets the poses this booth kept: never a shot it left out as not this person.
            rows = [vec for key, vec in keyed if key not in (result.get("dropped") or [])]
            if queued is None:
                self._scan, self._consented, self._guest = None, False, None
            record = consent.load().get(result["name"]) or {}
            # Read before the robot's entry is queued (review 29 Nov): a housekeeping flush that gets the robot's yes
            # in between deletes the crops here, and the copy went with none.
            copy = record.get("consent_version") in consent.ARCHIVE_VERSIONS
            pictures = self._pictures_of(result["name"]) if copy else []
            self._waiting.add(result["name"])
            self.outbox.add("add", {
                "name": result["name"], "vectors": [guests.encode_vector(v) for v in rows],
                "model_tag": faces.MODEL_TAG, "consent": record, "station": self.station})
            if copy:
                # The project computer's copy, with the crops read above. Queued only: housekeeping sends it.
                self.archive.add("add", {
                    "name": result["name"], "vectors": [guests.encode_vector(v) for v in rows],
                    "model_tag": faces.MODEL_TAG, "consent": record, "station": self.station,
                    "pictures": pictures})
                self._archive_next = 0.0
            if self.site.link is not None:
                # The check-in site (owner 14 Dec 2026): this guest's face is saved. Their pass when check-in handed them
                # over, else the fingerprint of the name they gave (before "ต้น -2") -- never the name. Queued only.
                self.site.report({"station": self.station, "nameKey": name_key(asked),
                                  "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, pass_token(pass_url))
                self._site_next = 0.0
        try:
            outcome = self.flush()
            said = self._robot_says(result["name"], outcome)
            # The souvenir photo is offered to this guest, under this name, now: never for a scan the
            # robot refused (its record is gone), never while the notice in use says pictures are deleted.
            photo = queued is None and said.get("robot") != "refused" and booth_photos.enabled()
            if photo:
                with self._lock:
                    self._photo = {"name": result["name"], "ids": [], "shot": None, "frame": None}
                    self._alive()
            # renamed: the screen shows the name it was kept under ("ต้น -2"), the one to give for a withdrawal
            # (review 28 Nov: nobody was told, and the staff withdrew the first ต้น for the second).
            return {"ok": True, "name": result["name"], "renamed": result["name"] != asked,
                    "until": self.until.isoformat(timespec="minutes"), **said, "photo": photo}
        finally:
            self._waiting.discard(result["name"])

    # -- the souvenir photo (after the save) ---------------------------------

    def photo_frames(self) -> dict:
        """The frames a guest picks from: the pinned ones, and none while photos are off."""
        on = booth_photos.enabled()
        frames = []
        for f in booth_photos.frames() if on else ():
            # The window and the overlay's size: the live preview puts the (mirrored) camera exactly
            # where `compose` will put the photo, so what the guest poses in is what is framed.
            try:
                from PIL import Image

                with Image.open(f["overlay"]) as overlay:
                    size = list(overlay.size)
            except (ImportError, OSError):
                continue
            frames.append({"id": f["id"], "label_en": f["label_en"], "label_th": f["label_th"],
                           "window": list(f["window"]), "size": size})
        return {"ok": True, "on": on and bool(frames), "frames": frames}

    def _photo_session(self) -> dict | None:
        with self._lock:
            if self._photo is not None:
                self._alive()
            return self._photo

    def photo_preview(self, image, frame) -> dict:
        """The shot framed exactly as it would be kept, for the guest to see -- and nothing written.
        The raw shot waits here, in memory, for a Keep (`photo_keep`); a Retake replaces it."""
        if not booth_photos.enabled():
            return _photo_no("off")
        session = self._photo_session()
        if session is None:
            return _photo_no("no_session")
        raw = image_bytes(image)
        if raw is None:
            return _photo_no("bad_image")
        try:
            framed = booth_photos.compose(raw, frame)
        except ValueError as exc:
            return _photo_no("bad_frame" if str(exc) == "bad_frame" else "bad_image")
        with self._lock:
            if self._photo is not session:      # cancelled, swept or a new guest meanwhile
                return _photo_no("no_session")
            session["shot"], session["frame"] = raw, frame
        return {"ok": True, "frame": frame,
                "image": "data:image/jpeg;base64," + base64.b64encode(framed).decode("ascii")}

    def photo_keep(self, frame, screen=False) -> dict:
        """Keep the shot the guest last saw framed, under the name this session saved and until
        that name's consent ends. The frame must be the one previewed: what is kept is what was shown."""
        if not booth_photos.enabled():
            return _photo_no("off")
        with self._lock:
            session = self._photo
            if session is None:
                return _photo_no("no_session")
            self._alive()
            if session["shot"] is None or frame != session["frame"]:
                return _photo_no("not_previewed")
            shot, name = session["shot"], session["name"]
        try:
            record = consent.load().get(name) or {}
        except consent.Unreadable:
            return _photo_no("consent_unreadable")
        kept = booth_photos.save(name, shot, frame, expires_at=record.get("expires_at"), screen=screen is True)
        if not kept.get("ok"):
            return _photo_no(str(kept.get("error") or "write_failed"))
        with self._lock:
            if self._photo is session:
                session["shot"], session["frame"] = None, None      # kept: the raw shot leaves memory
                session["ids"].append(kept["id"])
        return {"ok": True, "id": kept["id"], "screen": kept.get("screen") is True, "printer": printer_ready()}

    def _own_photo(self, photo_id) -> bool:
        with self._lock:
            return self._photo is not None and isinstance(photo_id, str) and photo_id in self._photo["ids"]

    def photo_screen(self, photo_id, allowed) -> dict:
        """The guest's own answer to "show it on the event screen?", for a photo of this session only."""
        if not self._own_photo(photo_id):
            return _photo_no("not_found")
        self._alive()
        try:
            r = booth_photos.set_screen(photo_id, allowed is True)
        except OSError:
            r = {"ok": False, "error": "write_failed"}
        return {"ok": True, "screen": r.get("screen") is True} if r.get("ok") else _photo_no(
            str(r.get("error") or "busy"))

    def photo_print(self, photo_id) -> dict:
        """One copy of a photo of this session. "sent" = the spooler took it, not paper in a hand."""
        if not self._own_photo(photo_id):
            return {"ok": False, "hardware": "failed", "error": "not_found", "reason": PRINT_TH["not_found"]}
        self._alive()
        r = booth_photos.print_photo(photo_id)
        if r.get("ok"):
            return {"ok": True, "hardware": r.get("hardware") or "sent"}
        code = str(r.get("error") or "")
        return {"ok": False, "hardware": "failed", "error": code, "reason": PRINT_TH.get(code, _PRINT_STAFF)}

    def _robot_says(self, name: str, outcome: dict) -> dict:
        state, detail = self._results.pop(name, (None, None))
        if state == "accepted":
            return {"robot": "held" if detail == "held" else "accepted"}
        if state == "refused":
            return {"robot": "refused", "reason": REFUSED_TH.get(detail or "", _REFUSED)}
        return {"robot": "pending", "pending": outcome.get("pending", 0)}

    def flush(self) -> dict:
        refused: set[str] = set()
        #: name -> (consent_at, version) of each refused scan: its copy on the project computer goes too.
        refused_rec: dict[str, tuple] = {}

        def done(entry, state, detail):
            who = (entry.get("doc") or {}).get("name")
            if entry.get("kind") == "add" and isinstance(who, str):
                self._results[who] = (state, detail)
                if state == "accepted":
                    self._drop_shots(who)
                elif state == "refused":
                    refused.add(who)
                    rec = (entry.get("doc") or {}).get("consent") or {}
                    refused_rec[who] = (rec.get("consent_at"), rec.get("consent_version"))

        outcome = self.outbox.flush(done)
        self._push_error = outcome.get("error")
        if refused:
            # The robot will never take this scan (its file is gone from the
            # outbox, and only GUEST_REFUSALS get here): the pictures, vectors and
            # record have no use left, and with a year's consent they would have
            # sat here a year. The guest is told to ask the staff and scans again.
            # After the outbox's lock, not inside it: `save` holds this booth's
            # lock while it adds. `purge` retries what a busy file stops here.
            with self._lock:
                try:
                    self._forget_here(refused)
                    consent.forget(refused)
                except Exception as exc:  # noqa: BLE001 -- the queue goes on; purge tries again
                    logger.warning("a refused scan could not be removed yet: %s", type(exc).__name__)
                for who in refused:
                    # A souvenir photo kept before the refusal came (the queue was slow): it has no
                    # record left to be kept under. purge (no live record = gone) retries a failure.
                    try:
                        booth_photos.delete_for(who)
                    except (ValueError, OSError) as exc:
                        logger.warning("a refused guest's photos could not be removed yet: %s", type(exc).__name__)
                    if self._photo is not None and self._photo.get("name") == who:
                        self._photo = None
            # The project computer's copy of a scan nobody keeps (taken back here, or withdrawn there). After the
            # booth's lock: taking it back waits for a delivery in flight, and a guest at the screen must not.
            for who in refused:
                at, version = refused_rec.get(who, (None, None))
                if isinstance(at, str) and at:
                    self._forget_copy(who, at, version)
        return outcome

    def _pictures_of(self, name: str) -> list[dict]:
        """The crops this save just wrote, for the project computer: [{"file", "jpg" (base64)}]. Only this guest's
        (their own fresh folder) and only the shots the save kept (a trimmed shot, maybe somebody else's face, was
        never written). A crop that cannot be read is left out and said, never the save refused for it."""
        from app import guest_archive

        folder = enrollment.ENROLLED / name
        out = []
        for shot in sorted(folder.glob("*.jpg"))[:guest_archive.MAX_PICTURES] if folder.is_dir() else ():
            try:
                out.append({"file": shot.name, "jpg": base64.b64encode(shot.read_bytes()).decode("ascii")})
            except OSError as exc:
                logger.warning("a crop could not be read for the archive: %s", type(exc).__name__)
        return out

    def _archive_forget(self, name: str, at: str | None, version) -> None:
        """This guest's copy for the project computer, gone too: an add still queued here is taken back (it holds their
        pictures), and a withdrawal is queued for a copy that may have arrived (an answer lost on the way). `at` None
        = a name this booth never had: everyone under it there, as the robot does -- only when there is an archive."""
        def queued(entry):
            doc = entry.get("doc") or {}
            return (entry.get("kind") == "add" and doc.get("name") == name
                    and (at is None or (doc.get("consent") or {}).get("consent_at") == at))

        taken = self.archive.drop(queued)
        if version in consent.ARCHIVE_VERSIONS or taken or (at is None and self.archive.link is not None):
            self.archive.add("revoke", dict({"name": name}, **({"consent_at": at} if at else {})))

    def _forget_copy(self, name: str, at: str | None, version) -> bool:
        """`_archive_forget` that never raises (a disk that refuses the queue file): said, and False."""
        try:
            self._archive_forget(name, at, version)
            self._archive_next = 0.0
            return True
        except Exception as exc:  # noqa: BLE001 -- the withdrawal here and on the robot goes on
            logger.warning("the project computer's copy could not be queued for removal: %s", type(exc).__name__)
            return False

    def flush_archive(self, force: bool = False) -> dict:
        """The project computer's queue (booth_app's housekeeping, every RETRY_S): never on the guest's wait. After a
        computer that did not answer, the next try waits ARCHIVE_RETRY_S unless a save or a withdrawal came."""
        now = time.monotonic()
        if not force and self.archive.unreachable and now < self._archive_next:
            return {"sent": 0, "pending": self.archive.pending(), "error": self._archive_error}
        outcome = self.archive.flush()
        self._archive_error = outcome.get("error")
        self._archive_next = time.monotonic() + ARCHIVE_RETRY_S if self.archive.unreachable else 0.0
        return outcome

    def flush_site(self, force: bool = False) -> dict:
        """The check-in site's reports (booth_app's housekeeping, every RETRY_S): never on the guest's wait. After one
        that could not go, the next try waits SITE_RETRY_S unless a save came."""
        now = time.monotonic()
        if not force and now < self._site_next:
            return {"sent": 0, "pending": self.site.pending(), "error": self._site_error}
        outcome = self.site.flush()
        self._site_error = outcome.get("error")
        self._site_next = time.monotonic() + SITE_RETRY_S if outcome.get("error") else 0.0
        return outcome

    def check_site(self) -> str:
        """The check-in site, for --check: "ok", "no_link", or what is wrong ("unauthorized" = it does not know this
        booth's key yet, an exception's name = no answer). Marks nobody (booth_face's probe)."""
        link = self.site.link
        if link is None:
            return "no_link"
        try:
            status, body = link.post(SITE_RPC + "booth_face", {"probe": True, "station": self.station})
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            return type(exc).__name__
        if 200 <= status < 300 and body.get("result") == "ready":
            return "ok"
        return str(body.get("error") or status)

    def check_archive(self) -> str:
        """The project computer's /archive/status, for --check: "ok", or what is wrong (ROBOT_STATES_TH's codes)."""
        link = self.archive.link
        if link is None:
            return "no_link"
        try:
            code, body = link.get("/archive/status")
        except ssl.SSLError:
            return "certificate"
        except (OSError, http.client.HTTPException):
            return "unreachable"
        if code == 200 and body.get("ok"):
            # Its notices (guest_archive.status): a computer still running the code of before the booth's notice
            # answers "not_agreed" to every copy, and that ends the copy for good (ARCHIVE_REFUSALS) -- review 30 Nov,
            # the booth moved to v4 with the archive window started on v3's code.
            versions = body.get("versions")
            if isinstance(versions, list) and consent.EVENT_GUEST not in versions:
                return "old"
            return "ok"
        return {401: "key", 429: "locked", 404: "off"}.get(code, "error")

    def take_late_refusals(self) -> list[tuple[str, str]]:
        """Refusals the queue met with nobody waiting at the screen, once each:
        the guest was told "Emma will know you in a moment" and she will not.
        For the staff's terminal (names) -- the corner shows only a count."""
        out = []
        for name, (state, detail) in list(self._results.items()):
            if state == "refused" and name not in self._waiting:
                self._results.pop(name, None)
                out.append((name, detail or ""))
            elif state == "accepted" and name not in self._waiting:
                self._results.pop(name, None)
        self.late_refused += len(out)
        return out

    def _drop_shots(self, name: str) -> None:
        """The robot has its vectors: the pictures have no further use."""
        folder = enrollment.ENROLLED / name
        for shot in folder.glob("*.jpg") if folder.is_dir() else ():
            try:
                shot.unlink()
            except OSError as exc:
                logger.warning("a shot could not be removed: %s", exc)

    def revoke(self, name, pin, client: str = "local") -> dict:
        """Staff, with the PIN, for somebody who changed their mind: here, and on
        the robot as soon as it can be told. Done by the outbox's order, so a save
        still waiting is delivered first and then withdrawn."""
        if not (settings.face_scan_pin or "").strip():
            # face_scan's own gate refuses an empty PIN before it compares; this
            # road called the compare directly, and "" == "" let anybody at the
            # public screen withdraw anybody (review 23 Nov).
            return {"ok": False, "reason": "ยังไม่ได้ตั้ง BOOTH_PIN — ถอนที่ตู้ไม่ได้ แจ้งผู้ดูแลระบบ"}
        face_scan._check_pin(pin, client)
        try:
            name = enrollment.safe_person_name(name if isinstance(name, str) else "")
        except ValueError as exc:
            return {"ok": False, "reason": str(exc)}
        with self._lock:
            # Which guest under that name, for the robot (28 Nov: every scan kept, so the robot may hold a second
            # person by this name from another booth -- app/guests.py revoke acts on THIS consent only). None = a
            # name this booth never had: the robot withdraws everyone under it, as before.
            mine = consent.load().get(name) or {}
            at = mine.get("consent_at") if mine.get("consent_version") in consent.GUEST_VERSIONS else None
            had = consent.revoke(name, version=consent.EVENT_GUEST, log_name=False)
            # The robot's copy first: a local file that will not delete (busy,
            # damaged) must not keep the robot naming somebody who withdrew.
            self.outbox.add("revoke", dict({"name": name}, **({"consent_at": at} if at else {})))
            self._forget_here({name})
            # Their souvenir photos go with the face data (the v2 notice says so). A photo index that
            # cannot be read or is busy is said to the staff: a withdrawal must not look done when the
            # photos are still here. (purge also drops photos with no live record, within the hour.)
            try:
                booth_photos.delete_for(name)
                photos_removed = True
            except (ValueError, OSError) as exc:   # IndexUnreadable, faces.LockBusy, a file Windows holds
                logger.warning("a withdrawn guest's photos could not be removed: %s", type(exc).__name__)
                photos_removed = False
            if self._photo is not None and self._photo.get("name") == name:
                self._photo = None
        # The project computer's copy, by the same consent (notice v3; owner 29 Nov). After the booth's lock: taking
        # back a copy waits for a delivery in flight (review 29 Nov: a guest's screen stalled 2.6 s behind it).
        copy_ok = self._forget_copy(name, at, mine.get("consent_version"))
        outcome = self.flush()
        return dict({"ok": True, "had": bool(had), "robot_pending": outcome.get("pending", 0),
                     "photos_removed": photos_removed}, **({} if copy_ok else {"copy_removed": False}))

    def _forget_here(self, names: set[str]) -> None:
        for name in names:
            try:
                folder = enrollment._person_folder(name)
            except ValueError:
                continue
            shutil.rmtree(folder, ignore_errors=True)
        path = Path(settings.face_gallery)
        if path.is_file():
            with faces.file_lock(path, enrollment.GALLERY_LOCK_WAIT_S, "gallery busy"):
                current = faces.Gallery.load(path)
                keep = [i for i, n in enumerate(current.names) if n not in names]
                if len(keep) != len(current):
                    faces.Gallery([current.names[i] for i in keep], current.vecs[keep],
                                  [current.meta[i] for i in keep]).save(path)

    def purge(self, now: datetime | None = None) -> int:
        """Past the consent: name, vectors, record, gone from this machine. A
        withdrawal's record goes REVOKED_KEEP_DAYS after it (guests.py's rule),
        and so do queue files nobody could read (`.bad`: a guest's vectors)."""
        now = now or datetime.now(timezone.utc).astimezone()
        for box in (self.outbox, self.archive):
            for bad in box.folder.glob("*.bad") if box.folder.is_dir() else ():
                try:
                    bad.unlink()
                except OSError as exc:
                    logger.warning("an unreadable queue file could not be removed: %s", exc)

        def past(entry) -> bool:
            ends = consent._when(((entry.get("doc") or {}).get("consent") or {}).get("expires_at"))
            return entry.get("kind") == "add" and (ends is None or ends <= now)

        # A copy for the project computer still queued past its consent's end (that computer off all year): its
        # pictures go from here, never sent.
        self.archive.drop(past)
        try:
            people = consent.load()
        except consent.Unreadable:
            booth_photos.purge(now)            # past their own date still goes; whose they are, later
            return 0

        def ended(e: dict) -> bool:
            ends = consent._when(e.get("expires_at"))
            if ends is None or ends <= now:
                return True
            withdrawn = consent._when(e.get("revoked_at"))
            return withdrawn is not None and withdrawn + timedelta(days=guests.REVOKED_KEEP_DAYS) <= now

        over = {n for n, e in people.items() if ended(e)}
        if over:
            with self._lock:
                self._forget_here(over)
                consent.forget(over)
        # Souvenir photos: past their date, or whose guest has no live record any more (withdrawn,
        # refused, just forgotten above). Read again: `over` is gone from the file now.
        try:
            booth_photos.purge(now, people=consent.load())
        except consent.Unreadable:
            booth_photos.purge(now)
        return len(over)

    def wipe(self) -> dict:
        """Everything of the guests' on this machine, for a booth that will not be
        opened again (purge runs only while it is open). The robot keeps its own
        copy and its own end date. Refused while the queue still holds anything:
        that is a scan or a withdrawal the robot has not had."""
        copies = self.archive.pending()
        pending = self.outbox.pending() + copies
        if pending:
            return dict({"ok": False, "pending": pending}, **({"archive_pending": copies} if copies else {}))
        if consent.people_path().parent != self.store or Path(settings.face_gallery).parent != self.store:
            # Never the machine's own staff store: only what `_configure` pointed here.
            return {"ok": False, "reason": "not the booth's own store"}
        with self._lock:
            if self._scan is not None:
                self._scan.discard()
            self._scan, self._consented = None, False
            self._photo = None
            self._guest = self._arrival = None
            for part in (self.store / "enrolled", self.store / "outbox", self.store / "archive_outbox",
                         self.store / "site_outbox", self.store / "photos"):
                shutil.rmtree(part, ignore_errors=True)
            for part in (Path(settings.face_gallery), consent.people_path()):
                part.unlink(missing_ok=True)
        return {"ok": True}

    def check_robot(self, now: float | None = None, force: bool = False) -> dict:
        """Ask the robot's /guests/status, at most every ROBOT_CHECK_S. The
        corner says whether a scan will reach it before somebody stands there;
        a rehearsal finds the wrong key at the first minute, not the first guest."""
        now = time.monotonic() if now is None else now
        link = self.outbox.link
        if link is None:
            self._robot = {"state": "no_link", "guests": None, "at": now}
            return dict(self._robot)
        if not force and self._robot.get("state") is not None and now - self._robot["at"] < ROBOT_CHECK_S:
            return dict(self._robot)
        guests_n = None
        try:
            code, body = link.get("/guests/status")
        except ssl.SSLError:
            state = "certificate"
        except (OSError, http.client.HTTPException):
            state = "unreachable"
        else:
            if code == 200 and body.get("ok"):
                state = "ok" if body.get("model_tag") == faces.MODEL_TAG else "model"
                guests_n = body.get("guests") if isinstance(body.get("guests"), int) else None
                # A robot still on the 30-day rule refuses every record this booth
                # writes ("expiry out of range"): said here, before a guest scans.
                need = (self.until - datetime.now(timezone.utc).astimezone()) / timedelta(days=1)
                most = body.get("max_days")
                if state == "ok" and not (isinstance(most, (int, float)) and most >= need):
                    state = "old"
                # And the robot's notices, when it says them (guest_sync_server.status since 30 Nov; a robot of
                # before says nothing, and is read as before): one that does not know this booth's notice refuses
                # every guest ("bad_consent").
                versions = body.get("versions")
                if state == "ok" and isinstance(versions, list) and consent.EVENT_GUEST not in versions:
                    state = "old"
            elif code == 401:
                state = "key"
            elif code == 429:
                state = "locked"
            elif code == 404:
                state = "off"
            else:
                state = "error"
        self._robot = {"state": state, "guests": guests_n, "at": now}
        return dict(self._robot)

    def guest_list(self) -> list[dict]:
        """For staff at this machine's terminal (booth_app.py --list), so a guest
        who asks to be withdrawn can be found by the name they typed. Never on
        the screen: the screen is where the public stands."""
        try:
            people = consent.load()
        except consent.Unreadable:
            return []
        return sorted(({"name": n, "consent_at": e.get("consent_at"), "expires_at": e.get("expires_at"),
                        "revoked": bool(e.get("revoked_at"))} for n, e in people.items()),
                      key=lambda r: str(r["consent_at"]))

    def hand_over(self, name, pass_url=None) -> None:
        """The check-in kiosk on this PC sends the guest's registered name, in a form
        POST's body: never in a URL, which the browser keeps in its history (review
        23 Nov). Only a prefill for the name box: the guest still reads the notice,
        agrees and may change it. The last one wins; nobody's name waits past HANDOFF_S.

        `pass_url`: the link to this guest's pass, in the same body -- given only while the phones' queue could use
        it (booth_app's door asks app/booth_queue.py) or the check-in site is told of saved faces (`site`: only the
        token in it goes, in that report), so a booth with neither never holds it. Memory only, never on disk or in a
        log. Checked when the guest agrees (`to_queue`: the check-in site's own pass page only), never shown to this
        screen."""
        text = " ".join(str(name or "").split())[:80]
        link = pass_url.strip() if isinstance(pass_url, str) and 0 < len(pass_url.strip()) <= 600 else None
        self._handoff = (text, time.monotonic(), link) if text else None

    def claim_hand_over(self, now: float | None = None) -> str | None:
        """The page asks once for the name it was opened with; then it is gone (the pass link, if any, waits for this
        guest's scan: `start`)."""
        now = time.monotonic() if now is None else now
        held, self._handoff = self._handoff, None
        if held is None or now - held[1] > HANDOFF_S:
            self._arrival = None
            return None
        self._arrival = (held[0], held[2], now)
        return held[0]

    # -- the staff phones' queue (app/booth_queue.py, owner 30 Nov 2026) -------------------------------------------

    def to_queue(self, accept) -> dict | None:
        """The guest who has just agreed, taken off this screen for the phones' queue -- or None, and today's booth goes
        on: no hand-over from check-in, a pass link `accept(link)` does not take, or no check-in to go back to.
        What leaves with them: their registered name, their pass link, their language and the notice they agreed to.
        Their scan here ends (nothing was taken yet: they had only just agreed); the phone that takes them opens one
        of their own."""
        with self._lock:
            guest = self._guest
            if (self._scan is None or not self._consented or guest is None or not self.back
                    or not guest.get("name") or not guest.get("pass") or not accept(guest["pass"])):
                return None
            self._scan.discard()
            self._end_clock()
            self._scan, self._consented, self._guest = None, False, None
            self._photo = None
            return {"name": guest["name"], "pass": guest["pass"], "lang": self.lang, "version": consent.EVENT_GUEST}

    def from_queue(self, guest: dict) -> dict:
        """"Use the booth camera" on the booth's "a staff member will scan you" screen (the notice says that button is
        there): the guest back on this screen, agreed as they were, with a fresh scan -- and today's booth from here
        (the name step, the pass on the kiosk)."""
        with self._lock:
            if self._scan is not None:
                self._scan.discard()
            self._end_clock()
            self._scan, self._consented = enrollment.Session(guest_lock=True, step_back=step_back()), True
            self._guest = {"name": guest["name"], "pass": guest["pass"]}
            self._photo = None
            if guest.get("lang") in LANGS:
                self.lang = guest["lang"]
            self._alive()
            return {"ok": True, **self._scan.state()}

    def set_camera_turn(self, value) -> dict:
        """The camera's picture turned (a quarter at a time): applied at once and kept on this machine, so the next
        start and every page after use it. Not kept (no file, a disk that refuses) = still applied until this program
        closes, and said. No PIN here: the screen's door is `staff_turn_camera`, never this."""
        turn = camera_turn(value)
        if turn is None:
            return {"ok": False, "reason": "หมุนได้แค่ 0 / 90 / 180 / 270 องศา", "rotate": self.camera_rotate}
        self.camera_rotate, self.camera_rotate_from = turn, "saved"
        if self.camera_file is None:
            return {"ok": True, "rotate": turn, "saved": False}
        try:
            body = json.dumps({"v": 1, "rotate": turn,
                               "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")})
            faces.write_atomically(self.camera_file, lambda fh: fh.write(body.encode("utf-8")))
        except OSError as exc:
            logger.warning("the camera's turn could not be kept: %s", type(exc).__name__)
            return {"ok": True, "rotate": turn, "saved": False,
                    "reason": "หมุนแล้ว แต่บันทึกลงเครื่องไม่ได้ (%s) — เปิดตู้ใหม่จะกลับเป็นค่าเดิม" % type(exc).__name__}
        return {"ok": True, "rotate": turn, "saved": True}

    def staff_turn_camera(self, value, pin, client: str = "local") -> dict:
        """The staff panel's button (/camera/rotate): `set_camera_turn`, behind BOOTH_PIN. Review 27 Nov: the panel
        opens without a PIN and the turn is kept on this machine over .env, so any guest who tapped "ทีมงาน" could turn
        every later guest's picture sideways -- a scan that never gets past "Look straight" (measured, 27 Nov) -- and
        it stayed so across restarts. The PIN is checked as the withdrawal's is: the same counter, so wrong PINs
        here and there add up to one lockout.

        No BOOTH_PIN = refused, not "turned for this run only": a turn kept in memory is still every later guest's
        scan stuck sideways until somebody restarts the booth. Staff without a PIN set BOOTH_CAMERA_ROTATE in .env.
        (A booth without BOOTH_PIN is already not ready by --check, and pack_scan_booth refuses to build its kit.)"""
        if not (settings.face_scan_pin or "").strip():
            # face_scan._check_pin compares as it is told: "" == "" would let anybody in (the withdrawal's lesson).
            return {"ok": False, "error": "no_pin", "rotate": self.camera_rotate,
                    "reason": "ยังไม่ได้ตั้ง BOOTH_PIN — หมุนภาพกล้องบนจอไม่ได้: ตั้ง BOOTH_CAMERA_ROTATE (หรือ BOOTH_PIN) "
                              "ใน .env ของตู้ แล้วเปิดตู้ใหม่"}
        face_scan._check_pin(pin, client)          # ScanError 403 / 429: nothing turned, nothing kept
        return self.set_camera_turn(value)

    def saw_screen(self, doc) -> tuple[dict, bool]:
        """The page's own report of its screen (/screen). (the reply, whether it changed since the last)."""
        seen = screen_report(doc)
        if seen is None:
            return {"ok": False}, False
        changed, self.screen = seen != self.screen, seen
        return {"ok": True}, changed

    def status(self) -> dict:
        """What the screen's corner shows. How many are waiting: never who."""
        robot = self._robot.get("state")
        return {"pending": self.outbox.pending(), "linked": self.outbox.link is not None,
                "until": self.until.isoformat(timespec="minutes"), "robot": robot,
                "robot_th": ROBOT_STATES_TH.get(robot or "", ""),
                # Why the queue is stuck (a code: "bad_consent", "wrong_model", ...) and
                # how many scans the robot refused after the guest had walked away.
                "push_error": self._push_error if self.outbox.pending() else None,
                "late_refused": self.late_refused,
                # The project computer's copy (owner 29 Nov): whether this notice sends one, how many wait, why.
                "archive": {"on": archive_on(), "linked": self.archive.link is not None,
                            "pending": self.archive.pending(),
                            "error": self._archive_error if self.archive.pending() else None},
                # The check-in site's reports (owner 14 Dec 2026): how many wait, why.
                "site": {"linked": self.site.link is not None, "pending": self.site.pending(),
                         "error": self._site_error if self.site.pending() else None},
                # Where a handed-over screen goes back to (the check-in kiosk), or None.
                "return_url": self.back, "camera": self.camera,
                # The souvenir photo step: whether it is offered, why not (Thai, for staff), and
                # whether a Print button means anything.
                "photos": booth_photos.enabled(), "photos_why": booth_photos.why_off(),
                "printer": printer_ready(),
                # The mounted camera's turn the page applies to everything from the camera, and where it came
                # from ("saved" on this machine / "env" / "default"); the screen as opened and as the page sees it.
                "camera_rotate": self.camera_rotate, "camera_rotate_from": self.camera_rotate_from,
                # Whether staff can turn it (or withdraw anybody) at the screen at all: a BOOTH_PIN is set. Never the PIN.
                "pin_set": bool((settings.face_scan_pin or "").strip()),
                "panel": self.panel, "screen": self.screen,
                # How the last scan went (ScanClock): the staff panel's line. Numbers and the booth's words only.
                "scan_timing": self.last_scan}


