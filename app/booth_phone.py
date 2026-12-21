"""
The scan booth's staff phone (owner, 28 Nov 2026: "ถ้าเขากดยืนยัน เราก็ใช้โทรศัพท์คนที่เฝ้าในการสแกน คนจะได้พูดด้วย
เลยเหมือนระบบของธนาคาร ... ให้มันเด้งหน้าเว็บโทรศัพท์ที่เราเข้าไว้ว่าให้แสกนเลย เพราะตู้ลงทะเบียนมีอันเดียวอยู่แล้ว").

The guest still reads the notice and presses "I agree" ON THE BOOTH -- the consent stays their own act. Then, if a
paired staff phone is online, the booth says "a staff member will scan your face" and the phone pops "Scan the
guest now"; the staff member points the phone at the guest, talks them through the poses (the same prompts the
booth's screen shows), and every frame goes over the venue Wi-Fi to THIS booth, which judges it with the same
`Booth` scan the booth's own camera feeds (`Booth.judge_for`): one scan logic, one session, one consent. When every
pose is in, the booth's screen moves on to the name, as it always did. No phone online, no pick-up within
RING_S, or "use the booth camera" (either side) = today's booth-camera scan, the poses already taken kept.

What the phone can NOT do, by construction (every phone route goes through `Desk`): start a scan, give or answer
consent, save, name anybody, read a name or a picture, or send a frame when no guest has agreed right now and its
staff member has not picked up that guest's scan. A frame lands only in the scan the job was opened for -- never in
the next guest's (`judge_for` takes the scan object, not "whatever is open"). It keeps nothing: frames live in its
page's memory only; its localStorage holds its device token and nothing else.

The one exception, behind its own switch and its own notice (app/booth_queue.py, BOOTH_PHONE_QUEUE, owner 30 Nov):
the phones' queue, where the phone shows the guest it took their registered name, saves the name they give, and
shows their pass as a QR -- only under a notice whose words say so (v4, a draft until the owner approves it).

**Off unless the words say so** (as app/booth_photos.py): the v1 notice says nothing of a phone. `enabled()` needs
BOOTH_PHONE=on AND the notice in use to be one whose words cover the staff phone
(PHONE_NOTICE_VERSIONS: v2, approved by the owner 28 Nov) with the phone clause in both languages and no
draft mark, AND `cryptography` (the kit's packages since 28 Nov: a full kit once), AND a BOOTH_PIN (pairing is
behind it).

Transport (app/booth_phone_tls.py): a camera in a web page needs a secure context, so the phone talks HTTPS to a
second listener (PHONE_PORT, all interfaces, private-network clients only) with the booth's own name-constrained CA,
installed once per phone from a third, plain-HTTP listener (CA_PORT) that serves the CA certificate and its
install page and nothing else -- nothing guest-related ever goes over plain HTTP. Both listen only while phone mode
is on. The booth's own 127.0.0.1:8771 server and its origin checks are untouched; its screen reaches this module
through `local_routes` there.

Pairing (`Pairing`): staff open the booth's staff panel, type BOOTH_PIN, get a QR with a one-time code (random,
CODE_S, single use, CODE_TRIES wrong tries end it). The phone trades it for a device token (random, 256 bits); the
booth keeps only its SHA-256, compared in constant time, in data/booth-screen/phone-pairing.json (out of git, out
of the kit, never written by an update). Staff unpair a phone from the same panel.
"""
from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import logging
import os
import secrets
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import booth_phone_tls as tls
from app import booth_qr, booth_queue, consent

logger = logging.getLogger("condo_voice.booth_phone")

ROOT = Path(__file__).resolve().parent.parent
POLICY_DIR = ROOT / "data" / "policies"
PAGE = ROOT / "client" / "booth-phone.html"
CERT_PAGE = ROOT / "client" / "booth-phone-cert.html"
#: data/booth-screen (booth_app.SCREEN_PROFILE): what this PC keeps and an update never writes.
DEFAULT_FOLDER = ROOT / "data" / "booth-screen"

#: Notices whose words cover the staff phone. v1 says nothing of one. v4 (a draft, 30 Nov: the phones' queue,
#: app/booth_queue.py) keeps v2's clause and adds what the phone shows -- here before it is approved so that approving it
#: cannot switch the phone off; the draft mark and EVENT_GUEST still keep it off until then.
PHONE_NOTICE_VERSIONS = frozenset({"event-guest-v2", "event-guest-v3", "event-guest-v4"})   # v3 keeps v2's phone clause
#: Both must be in the notice file: the clause, in each language the guest can read it in.
PHONE_CLAUSE = ("โทรศัพท์ของเจ้าหน้าที่", "staff member's phone")
DRAFT_MARK = "{draft_not_approved}"

PHONE_PORT = 8772
CA_PORT = 8773
#: The phone polls every ~1.5 s; this long without one = not online (a phone with its screen off, its page in the
#: background, out of Wi-Fi). The booth then scans with its own camera, as it always did.
ONLINE_S = 6.0
#: The phone rang and nobody picked up.
RING_S = 20.0
#: Picked up, then no frame WITH A FACE this long (the page closed, the Wi-Fi dropped, the phone lies on a counter
#: filming the ceiling): the booth's camera takes over.
LOST_S = 25.0
#: A job ends this long after it rang, whatever the phone sends: the booth camera's own limit for a guest who walked
#: away (app/booth.py IDLE_S; a test holds the two equal).
JOB_MAX_S = 90.0
#: The pairing code on the staff panel.
CODE_S = 120.0
CODE_TRIES = 5
#: Wrong codes from one address are counted this long; at most this many addresses are counted (more = refused
#: without comparing until they age out: that many addresses guessing at once is one guesser).
TRY_WINDOW_S = 600.0
MAX_TRY_ADDRESSES = 256
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # no 0/O, 1/I: it may be typed from the panel
CODE_LEN = 10
MAX_DEVICES = 4
#: A frame from the phone (a 1280 x 720 JPEG at 0.92 as base64 is ~0.6 MB; a phone may give more); everything else.
MAX_FRAME_BODY = 4 * 1024 * 1024
MAX_SMALL_BODY = 4096
#: The routes that carry a frame (the queue's two since 30 Nov, app/booth_queue.py).
FRAME_PATHS = ("/api/look", "/api/capture", "/api/queue/look", "/api/queue/capture")
#: A phone on the venue Wi-Fi finishes its TLS handshake in well under a second.
HANDSHAKE_S = 10.0
#: All of one request's body (a 4 MB frame over a slow Wi-Fi is a few seconds).
BODY_S = 15.0
#: Who may talk to the phone listener at all: the venue's own network. Tests add loopback.
CLIENT_NETS = tls.PRIVATE_NETS
#: The keys of a judged frame the phone may see: where the face is and what to say. Never a name (none is there;
#: this is the second lock).
PHONE_KEYS = ("ok", "step", "steps", "prompt", "reason", "also", "box", "yaw", "turned", "hold_ms", "frame", "width",
              "say", "guest_lang")

_THAI_STATE = {"ringing": "โทรศัพท์กำลังเรียก", "taken": "ทีมงานกำลังสแกนด้วยโทรศัพท์", "done": "สแกนด้วยโทรศัพท์ครบแล้ว",
               "expired": "ไม่มีใครรับในโทรศัพท์ — ใช้กล้องตู้", "released": "ทีมงานให้ใช้กล้องตู้",
               "lost": "โทรศัพท์หยุดส่งภาพ — ใช้กล้องตู้", "gone": "แขกออกจากการสแกนแล้ว", "withdrawn": "ใช้กล้องตู้"}


# -- is it on ------------------------------------------------------------------------

def _switch_on() -> bool:
    return os.getenv("BOOTH_PHONE", "").strip().lower() in ("1", "on", "true", "yes")


def why_off() -> str | None:
    """None when a staff phone may scan; else why not, in Thai, for the staff (--check, the staff panel)."""
    if not _switch_on():
        return "BOOTH_PHONE ไม่ได้เปิด — สแกนด้วยกล้องตู้เท่านั้น"
    version = consent.EVENT_GUEST
    if version not in PHONE_NOTICE_VERSIONS or "draft" in version:
        return ("ข้อความแจ้งที่ใช้อยู่ (%s) ไม่ได้บอกแขกว่าทีมงานใช้โทรศัพท์สแกน — สแกนด้วยกล้องตู้จนกว่าจะเปลี่ยนเป็นฉบับที่"
                "อนุมัติแล้ว" % version)
    try:
        text = (POLICY_DIR / ("%s.txt" % version)).read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return "ไม่มีข้อความแจ้ง %s.txt — สแกนด้วยกล้องตู้เท่านั้น" % version
    if DRAFT_MARK in text:
        return "ข้อความแจ้ง %s ยังเป็นร่าง — สแกนด้วยกล้องตู้เท่านั้น" % version
    if not all(word in text for word in PHONE_CLAUSE):
        return "ข้อความแจ้ง %s ไม่มีหัวข้อโทรศัพท์ของเจ้าหน้าที่ — สแกนด้วยกล้องตู้เท่านั้น" % version
    missing = tls.available()
    if missing:
        return missing
    from app.config import settings

    # --check runs before booth_app copies BOOTH_PIN into the settings; the running booth has it there.
    if not ((settings.face_scan_pin or "").strip() or os.getenv("BOOTH_PIN", "").strip()):
        return "ยังไม่ได้ตั้ง BOOTH_PIN — จับคู่โทรศัพท์ไม่ได้ (การจับคู่ต้องใช้ PIN ทีมงาน)"
    return None


def enabled() -> bool:
    return why_off() is None


# -- pairing ---------------------------------------------------------------------------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _label(user_agent: str) -> str:
    """What kind of phone, for the staff panel's list: from its User-Agent, never anything typed."""
    ua = user_agent or ""
    if "iPhone" in ua or "iPad" in ua:
        return "iPhone"
    if "Android" in ua:
        return "Android"
    return "โทรศัพท์"


class Refused(Exception):
    def __init__(self, code: str, reason: str, status: int = 403):
        super().__init__(reason)
        self.code, self.reason, self.status = code, reason, status


class Pairing:
    """The paired phones (hashes of their tokens) and the one pairing code on the staff panel right now."""

    def __init__(self, path: Path, clock=time.monotonic):
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._code: dict | None = None
        self.devices: list[dict] = self._load()
        #: When each phone last polled, this run (`touch`): who gives way when a fifth phone pairs.
        self._seen: dict[str, float] = {}
        #: Wrong codes per client address: [count, first at]. Per address, not per code (review 28 Nov: five wrong
        #: tries from anybody on the Wi-Fi used to end the code for the staff member holding the QR).
        self._tries: dict[str, list] = {}

    def _load(self) -> list[dict]:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        rows = doc.get("devices") if isinstance(doc, dict) else None
        keep = []
        for d in rows if isinstance(rows, list) else []:
            if (isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("hash"), str)
                    and len(d["hash"]) == 64):
                keep.append({"id": d["id"], "hash": d["hash"], "label": str(d.get("label") or "")[:20],
                             "paired_at": str(d.get("paired_at") or "")[:32]})
        return keep[:MAX_DEVICES]

    def _save(self) -> None:
        body = json.dumps({"v": 1, "devices": self.devices}, ensure_ascii=False).encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".%s.tmp" % secrets.token_hex(4))
        tmp.write_bytes(body)
        os.replace(tmp, self.path)

    def new_code(self) -> str:
        """A fresh one-time code (the last one, if any, stops working)."""
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
        with self._lock:
            self._code = {"hash": _sha(code), "until": self._clock() + CODE_S, "tries": 0}
        return code

    def redeem(self, code, user_agent: str = "", client: str = "?") -> tuple[str, str, str | None]:
        """(device id, token, the id of the phone it replaced or None) for the code on the panel; Refused otherwise.

        Single use: a right code ends it. One answer for "no code open" and "wrong code" (two told an outsider when
        a code was open), compared the same way either way. Wrong codes count per client address (CODE_TRIES within
        TRY_WINDOW_S, then that address is refused without comparing); they never end the code for the staff
        member's phone. A booth with MAX_DEVICES phones already replaces the one seen least recently (review 28 Nov:
        an iPhone's Safari forgets a site's storage after 7 days unvisited, and each re-pair added an entry until the
        booth refused them all) -- decided before the code is used, so no refusal ever spends a code."""
        bad = Refused("bad_code", "This pairing code doesn't work: ask for a new QR on the booth's staff panel")
        with self._lock:
            now = self._clock()
            for addr in [a for a, (_n, first) in self._tries.items() if now - first > TRY_WINDOW_S]:
                del self._tries[addr]
            entry = self._tries.get(client)
            if (entry is None and len(self._tries) >= MAX_TRY_ADDRESSES) or (entry and entry[0] >= CODE_TRIES):
                raise bad
            pending = self._code
            if pending is not None and now > pending["until"]:
                self._code = pending = None
            given = code.strip().upper() if isinstance(code, str) else ""
            right = secrets.compare_digest(_sha(given), pending["hash"] if pending else _sha("\0no code\0"))
            if not right:
                self._tries[client] = [(entry[0] if entry else 0) + 1, entry[1] if entry else now]
                raise bad
            self._code = None
            self._tries.pop(client, None)
            replaced = None
            if len(self.devices) >= MAX_DEVICES:
                old = min(self.devices, key=lambda d: (self._seen.get(d["id"], float("-inf")), d["paired_at"]))
                replaced = old["id"]
                self.devices = [d for d in self.devices if d["id"] != replaced]
                self._seen.pop(replaced, None)
            token = secrets.token_urlsafe(32)
            device = {"id": secrets.token_hex(4), "hash": _sha(token), "label": _label(user_agent),
                      "paired_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
            self.devices.append(device)
            self._save()
            return device["id"], token, replaced

    def touch(self, device_id: str) -> None:
        with self._lock:
            self._seen[device_id] = self._clock()

    def device_for(self, token) -> str | None:
        """The paired device a token belongs to, or None. Every stored hash is compared (no early exit)."""
        if not isinstance(token, str) or not 20 <= len(token) <= 200:
            return None
        wanted, found = _sha(token), None
        with self._lock:
            for d in self.devices:
                if secrets.compare_digest(wanted, d["hash"]):
                    found = d["id"]
        return found

    def remove(self, device_id=None) -> int:
        """One device by id, or every one (None)."""
        with self._lock:
            before = len(self.devices)
            self.devices = [d for d in self.devices if device_id is not None and d["id"] != device_id]
            self._seen = {k: v for k, v in self._seen.items() if any(d["id"] == k for d in self.devices)}
            gone = before - len(self.devices)
            if gone:
                self._save()
            return gone

    def listing(self) -> list[dict]:
        with self._lock:
            return [{"id": d["id"], "label": d["label"], "paired_at": d["paired_at"]} for d in self.devices]

    def code_open(self) -> float:
        """Seconds the open code has left (0 = none)."""
        with self._lock:
            return max(0.0, self._code["until"] - self._clock()) if self._code else 0.0


# -- the job: one guest's scan handed to a phone ---------------------------------------------

def _steps_only(state: dict) -> list[dict]:
    return [{"key": s.get("key"), "done": bool(s.get("done")), "skipped": bool(s.get("skipped"))}
            for s in state.get("steps") or [] if isinstance(s, dict)]


def phone_view(reply: dict) -> dict:
    """A judged frame as the phone may see it (PHONE_KEYS)."""
    return {k: reply[k] for k in PHONE_KEYS if k in reply}


class Desk:
    """Between the booth's screen (`offer`, `state`, `cancel`: 127.0.0.1) and the paired phones (`poll`, `take`,
    `frame`, `release`: the HTTPS listener). One job at a time, bound to the scan object the guest agreed to.

    Its clocks are the guest's, not the phone's (review 28 Nov: a phone left on a counter sending black frames kept a
    guest's consent and face crops in memory for good): only a frame the booth judged to HAVE a face moves `face_at`
    (and the booth's own 90 s, `Booth.judge_for`); LOST_S without one = the booth's camera; and a job lives
    JOB_MAX_S from its ring whatever comes in -- the booth camera's own limit (app/booth.py IDLE_S)."""

    def __init__(self, booth, pairing: Pairing, clock=time.monotonic):
        self.booth = booth
        self.pairing = pairing
        self._clock = clock
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}
        self._job: dict | None = None
        #: Phones that reached the listener but did not trust its certificate (the CA not installed yet): when, for
        #: the staff panel -- the one failure a phone cannot report, because its page never loads.
        self.tls_refused_at: float | None = None
        self.info: dict = {}
        #: The guests who agreed and wait for a phone (app/booth_queue.py, BOOTH_PHONE_QUEUE; owner 30 Nov). Off = every
        #: method below answers as it did before it existed.
        self.queue = booth_queue.Queue(booth, clock=clock)

    # -- helpers (under self._lock) --
    def _online(self) -> list[str]:
        now, paired = self._clock(), {d["id"] for d in self.pairing.listing()}
        return [d for d, at in self._seen.items() if d in paired and now - at <= ONLINE_S]

    @staticmethod
    def _end(job: dict, state: str) -> None:
        """The job is over. Only a finished scan's object is kept (the booth's screen reads its poses for the name
        step); any other end lets go of it at once -- a guest who left must not stay in memory through this job."""
        job["state"] = state
        if state != "done":
            job["scan"] = None

    def _live_job(self) -> dict | None:
        job = self._job
        if job is None:
            return None
        now = self._clock()
        if job["state"] in ("ringing", "taken"):
            if self.booth.consented_scan() is not job["scan"]:
                self._end(job, "gone")
            elif now - job["at"] > JOB_MAX_S:
                self._end(job, "lost")
            elif job["state"] == "ringing" and now - job["at"] > RING_S:
                self._end(job, "expired")
            elif job["state"] == "taken" and now - job["face_at"] > LOST_S:
                self._end(job, "lost")
        elif job["state"] == "done" and job["scan"] is not None and self.booth.consented_scan() is not job["scan"]:
            job["scan"] = None                         # saved, or the guest left: nothing more to read from it
        return job

    # -- the booth's screen --
    def offer(self) -> dict:
        """The guest has just agreed on the booth: ring a phone, or say why the booth's camera scans."""
        why = why_off()
        if why:
            return {"ok": True, "phone": False, "why": why}
        scan = self.booth.consented_scan()
        if scan is None:
            return {"ok": False, "phone": False, "reason": "ยังไม่ได้ยินยอม"}
        if self.queue.enabled():
            # The phones' queue (owner 30 Nov): a phone online and a pass from check-in = the guest waits for a phone
            # and the booth goes back to check-in. Anything else is today's road below (a ring, or the booth's camera).
            with self._lock:
                online = bool(self._online())
            if not online:
                return {"ok": True, "phone": False, "why": "no_phone"}
            queued = self.queue.offer()
            if queued is not None:
                return queued
            scan = self.booth.consented_scan()
            if scan is None:
                return {"ok": False, "phone": False, "reason": "ยังไม่ได้ยินยอม"}
        with self._lock:
            if not self._online():
                return {"ok": True, "phone": False, "why": "no_phone"}
            now = self._clock()
            self._job = {"id": secrets.token_hex(8), "scan": scan, "state": "ringing", "device": None,
                         "at": now, "face_at": now, "face_seen": False}
        return {"ok": True, "phone": True, "ring_s": RING_S}

    def state(self) -> dict:
        """For the booth's screen and its staff panel: the job's state and the scan's progress. Numbers and states
        only -- no prompt, no picture, no name. `face_ago_ms`: since the phone's last frame with a face (the booth's
        screen counts its own idle from it, never from a frame without one)."""
        why = why_off()
        with self._lock:
            job = self._live_job()
            online = len(self._online())
            now = self._clock()
            out = {"ok": True, "on": why is None, "why": why, "online": online, "paired": len(self.pairing.devices),
                   "state": job["state"] if job else "none",
                   "state_th": _THAI_STATE.get(job["state"], "") if job else "",
                   "tls_refused_s": (round(now - self.tls_refused_at) if self.tls_refused_at is not None else None),
                   "code_s": round(self.pairing.code_open()),
                   "url": self.info.get("url"), "install_url": self.info.get("install_url"),
                   "fingerprint": self.info.get("fingerprint")}
            if job and job["state"] == "taken" and job["face_seen"]:
                out["face_ago_ms"] = int((now - job["face_at"]) * 1000)
            scan = job["scan"] if job and job["state"] in ("ringing", "taken", "done") else None
        if scan is not None:
            s = scan.state()
            out.update(steps=_steps_only(s), step=s.get("step"))
        if self.queue.enabled():
            out["queue"] = self.queue.summary()          # counts only, for the staff panel's line
        return out

    def cancel(self) -> dict:
        """"Use the booth camera" on the booth's screen: the phone lets go at its next poll."""
        with self._lock:
            if self._job is not None and self._job["state"] in ("ringing", "taken"):
                self._end(self._job, "withdrawn")
            self._job = None
        return {"ok": True}

    def drop_device(self, device_id=None) -> None:
        """A phone unpaired: whatever it held goes back to the booth's camera."""
        with self._lock:
            for d in ([device_id] if device_id else list(self._seen)):
                self._seen.pop(d, None)
            job = self._job
            if job and job["state"] == "taken" and (device_id is None or job["device"] == device_id):
                self._end(job, "released")
        self.queue.drop_device(device_id)

    def sweep(self) -> None:
        """booth_app's housekeeping: the queue's limits run even while no phone polls."""
        self.queue.sweep()

    # -- the phone --
    def poll(self, device: str) -> dict:
        out = self._poll(device)
        if self.queue.enabled():
            out.update(self.queue.poll_view(device))
        return out

    def _poll(self, device: str) -> dict:
        self.pairing.touch(device)
        with self._lock:
            self._seen[device] = self._clock()
            job = self._live_job()
            if job is not None and job["state"] == "done" and job["device"] == device:
                # Finished: said as such to the phone that did it (review 28 Nov: a poll that crossed the last
                # capture read "no job" and the phone said "Scan stopped" after a complete scan).
                return {"ok": True, "job": {"id": job["id"], "state": "done", "ring_s": None}}
            if job is None or job["state"] not in ("ringing", "taken"):
                return {"ok": True, "job": None}
            if job["state"] == "taken" and job["device"] != device:
                return {"ok": True, "job": None}             # another phone has this guest
            left = max(0.0, RING_S - (self._clock() - job["at"])) if job["state"] == "ringing" else None
            return {"ok": True, "job": {"id": job["id"], "state": job["state"], "ring_s": left}}

    def take(self, device: str, job_id, lang: str = "th") -> tuple[int, dict]:
        from app import booth as booth_mod

        with self._lock:
            self._seen[device] = self._clock()
            job = self._live_job()
            if job is None or job["id"] != job_id or job["state"] != "ringing":
                return 409, {"ok": False, "error": "no_scan"}
            job["state"], job["device"], job["face_at"] = "taken", device, self._clock()
            scan = job["scan"]
        # "ok" is a judged frame's "this is the shot": nothing has been judged yet (review 28 Nov: True here showed
        # "Hold still" in green before the camera had opened).
        state = dict(scan.state(), ok=False, turned=booth_mod._turned(scan))
        return 200, self._guest_lang(phone_view(booth_mod.bilingual(state, lang)))

    def _guest_lang(self, view: dict) -> dict:
        """+ the GUEST's language (the booth's page sends it with every press): the phone speaks the instructions in it,
        whatever language the staff read the phone in (owner 28 Nov: the voice out of the phone)."""
        view["guest_lang"] = "en" if getattr(self.booth, "lang", "th") == "en" else "th"
        return view

    def frame(self, device: str, job_id, what: str, image, full_width, lang: str = "th",
              net_ms=None) -> tuple[int, dict]:
        """One frame from the phone that holds this guest's scan, judged by the booth's own scan (`judge_for`).
        `net_ms`: the phone's own round trip of its last frame, for the scan's timing (booth.ScanClock)."""
        from app import booth as booth_mod

        with self._lock:
            self._seen[device] = self._clock()
            job = self._live_job()
            if job is None or job["id"] != job_id or job["state"] != "taken" or job["device"] != device:
                return 409, {"ok": False, "error": "no_scan"}
            scan = job["scan"]
        reply = self.booth.judge_for(scan, what, image, full_width, net_ms=net_ms)
        if "step" not in reply:
            return 409, {"ok": False, "error": "no_scan"}
        face = bool(reply.get("box")) or reply.get("ok") is True
        with self._lock:
            if self._job is not job or job["state"] != "taken":
                return 409, {"ok": False, "error": "no_scan"}      # ended while this frame was judged
            if face:
                job["face_at"], job["face_seen"] = self._clock(), True
            if reply.get("step") is None:
                self._end(job, "done")
        return 200, self._guest_lang(phone_view(booth_mod.bilingual(reply, lang)))

    def release(self, device: str, job_id) -> dict:
        """The phone's "booth camera instead"."""
        with self._lock:
            job = self._live_job()
            if job is not None and job["id"] == job_id and (
                    job["state"] == "ringing" or (job["state"] == "taken" and job["device"] == device)):
                self._end(job, "released")
        return {"ok": True}


# -- the listeners -------------------------------------------------------------------------

_SECURITY_HEADERS = (
    ("Cache-Control", "no-store"),
    ("X-Frame-Options", "DENY"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
)
_PHONE_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
              "img-src 'self' data:; media-src 'self' blob: mediastream:; frame-ancestors 'none'; base-uri 'none'; "
              "form-action 'none'")


def _client_ok(address) -> bool:
    try:
        ip = ipaddress.ip_address(address[0])
    except (ValueError, TypeError, IndexError):
        return False
    return ip.version == 4 and any(ip in net for net in CLIENT_NETS)


class _Listener(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 16
    #: Connections served at once. ThreadingHTTPServer has no cap of its own: 200 slow connections from anybody on
    #: the Wi-Fi were 203 live threads (review 28 Nov, measured). A few phones need a few each (a poll and a frame
    #: may overlap, and a browser may open a spare).
    max_connections = 32

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(*args, **kwargs)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self._full(request)
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def _full(self, request) -> None:
        """Over the cap: told at once, no thread spent on it."""

    def handle_error(self, request, client_address):
        pass                                   # a phone that left mid-request; never a traceback on the booth's terminal


class PhoneServer(_Listener):
    def __init__(self, address, desk: Desk, ctx: ssl.SSLContext, hosts: set[str]):
        self.desk, self.ctx, self.hosts = desk, ctx, hosts
        super().__init__(address, PhoneHandler)

    def get_request(self):
        sock, addr = self.socket.accept()
        # The handshake in the request's own thread (PhoneHandler.setup), not here: a phone that stalls mid-handshake
        # would hold the accept loop, and every other phone with it.
        return self.ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr

    def verify_request(self, request, client_address):
        return _client_ok(client_address)

    # _full: the connection is closed unanswered. A 503 over TLS would need the handshake first -- a thread for each,
    # which is what the cap is there to save; the phone's page retries its poll.


class _Base(BaseHTTPRequestHandler):
    server_version = "booth"
    sys_version = ""

    def log_message(self, *_args):
        pass                                   # nothing about who asked what: the booth's terminal is not a log of guests

    def _reply(self, status: int, body: bytes, content_type: str, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in _SECURITY_HEADERS + tuple(extra):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, doc: dict):
        self._reply(status, json.dumps(doc, ensure_ascii=False).encode("utf-8"), "application/json")


#: Handshake refusals that mean "this phone does not trust the booth's certificate": the alert its browser sends,
#: or -- on Windows, a third of the time (review 28 Nov, measured) -- the connection reset in the middle of it.
_DISTRUST = ("unknown ca", "certificate unknown", "bad certificate")


class PhoneHandler(_Base):
    protocol_version = "HTTP/1.1"             # keep-alive: one TLS handshake per phone, not one per frame
    #: Each read waits this long (an idle keep-alive connection closes after it).
    timeout = 15

    def setup(self):
        super().setup()
        try:
            # A handshake gets HANDSHAKE_S, not a read's 15 s: a client that opens connections and never finishes one
            # ties up a slot each for that long.
            self.request.settimeout(HANDSHAKE_S)
            self.request.do_handshake()
            self.request.settimeout(self.timeout)
        except OSError as exc:                 # ssl.SSLError is an OSError too
            text = str(exc).lower()
            if isinstance(exc, (ConnectionResetError, ConnectionAbortedError)) or any(t in text for t in _DISTRUST):
                self.server.desk.tls_refused_at = self.server.desk._clock()
            raise

    def _allowed(self) -> bool:
        """The venue network only, this booth's own address (a page on a name that re-resolves here is its own
        origin to the browser: DNS rebinding), and same-origin requests only (no CORS answered, ever)."""
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin.lower() == "https://" + host

    def _device(self) -> str | None:
        auth = self.headers.get("Authorization") or ""
        token = auth[len("Bearer "):].strip() if auth.startswith("Bearer ") else ""
        return self.server.desk.pairing.device_for(token)

    def _refuse(self, status: int, error: str) -> None:
        """Refused before the body is read: the connection goes with it (a keep-alive stream would read the unread
        body as the next request)."""
        self.close_connection = True
        self._json(status, {"ok": False, "error": error})

    def _body(self, length: int) -> bytes | None:
        """The body, within BODY_S for all of it (a per-read timeout alone lets a body that trickles in a byte at a
        time hold its slot for hours). None = it did not come in time (the connection is dropped)."""
        end, parts, left = time.monotonic() + BODY_S, [], length
        try:
            while left > 0:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return None
                self.connection.settimeout(min(remaining, self.timeout))
                chunk = self.rfile.read1(min(left, 65536))
                if not chunk:
                    return None
                parts.append(chunk)
                left -= len(chunk)
        except OSError:
            return None
        finally:
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass
        return b"".join(parts)

    def do_GET(self):
        if not self._allowed():
            self._refuse(403, "forbidden")
            return
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._reply(200, PAGE.read_bytes(), "text/html; charset=utf-8",
                        (("Content-Security-Policy", _PHONE_CSP), ("Permissions-Policy", "camera=(self)")))
        elif path == "/api/poll":
            device = self._device()
            if device is None:
                self._json(401, {"ok": False, "error": "not_paired"})
            else:
                self._json(200, self.server.desk.poll(device))
        else:
            self._json(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        """Everything that can be decided from the headers is, before a byte of the body is read (review 28 Nov: a
        4 MB body from anybody was read and parsed, then answered 401): the door, the token (every route but
        /api/pair), the declared length. Only then the body, against its deadline."""
        path = self.path.split("?", 1)[0]
        if not self._allowed():
            self._refuse(403, "forbidden")
            return
        desk = self.server.desk
        device = None
        if path != "/api/pair":
            device = self._device()
            if device is None:
                self._refuse(401, "not_paired")
                return
        try:
            length = int(self.headers.get("Content-Length") or "-1")
        except ValueError:
            length = -1
        limit = MAX_FRAME_BODY if path in FRAME_PATHS else MAX_SMALL_BODY
        if length < 0 or length > limit:
            self._refuse(413, "too_large")
            return
        raw = self._body(length)
        if raw is None:
            self.close_connection = True
            return
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self._json(400, {"ok": False, "error": "bad_request"})
            return
        if path == "/api/pair":
            try:
                device, token, replaced = desk.pairing.redeem(body.get("code"), self.headers.get("User-Agent") or "",
                                                              client=self.client_address[0])
            except Refused as exc:
                self._json(exc.status, {"ok": False, "error": exc.code, "reason": exc.reason})
                return
            print("จับคู่โทรศัพท์ทีมงานแล้ว (%s)%s" % (device, " — แทนเครื่อง %s ที่ไม่ได้ใช้นานสุด" % replaced
                                                   if replaced else ""), flush=True)
            self._json(200, {"ok": True, "token": token, "device": device})
            return
        lang = body.get("lang") if body.get("lang") in ("en", "th") else "th"
        job = body.get("job") if isinstance(body.get("job"), str) else None
        if path == "/api/take":
            self._json(*desk.take(device, job, lang))
        elif path in ("/api/look", "/api/capture"):
            image = body.get("image")
            full = body.get("fullWidth")
            full = full if isinstance(full, (int, float)) and not isinstance(full, bool) else None
            net = body.get("net")
            net = net if isinstance(net, (int, float)) and not isinstance(net, bool) else None
            self._json(*desk.frame(device, job, path[len("/api/"):], image if isinstance(image, str) else "", full,
                                   lang, net_ms=net))
        elif path == "/api/voice":
            # The booth's own voice for the phone's speaker (owner 28 Nov: "ให้เสียงออกจากโทรศัพท์ด้วย"): only a line the
            # booth itself says (`voice.opening_lines`) and only as already rendered on this PC -- a paired phone never
            # makes the booth render (or pay for) a sentence of its choosing.
            from app import voice

            text = body.get("text") if isinstance(body.get("text"), str) else ""
            clip = voice.cached(text) if text and text in voice.opening_lines() else None
            if clip is None:
                self._json(404, {"ok": False, "error": "no_clip"})
            else:
                self._reply(200, clip.read_bytes(), "audio/wav")
        elif path == "/api/release":
            self._json(200, desk.release(device, job))
        elif path.startswith("/api/queue/"):
            # The phones' queue (app/booth_queue.py, BOOTH_PHONE_QUEUE): off = 404 to every one of these.
            self._json(*desk.queue.handle(device, path[len("/api/queue/"):], body, lang))
        elif path == "/api/forget":
            # The phone's own "unpair this phone": it can forget itself, never another.
            desk.drop_device(device)
            desk.pairing.remove(device)
            self._json(200, {"ok": True})
        else:
            self._json(404, {"ok": False, "error": "not_found"})


class CertServer(_Listener):
    def __init__(self, address, der: bytes, page: bytes):
        self.der, self.page = der, page
        super().__init__(address, CertHandler)

    def verify_request(self, request, client_address):
        return _client_ok(client_address)

    def _full(self, request) -> None:
        try:
            request.settimeout(1.0)
            request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass


class CertHandler(_Base):
    """Plain HTTP, on purpose (the phone does not trust the booth yet): the CA certificate and how to install it.
    Nothing else -- no pairing code, no guest, no page of the booth."""

    #: BaseHTTPRequestHandler waits for ever by default: a connection that sends nothing would keep its slot.
    timeout = 10

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._reply(200, self.server.page, "text/html; charset=utf-8",
                        (("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                                                     "frame-ancestors 'none'"),))
        elif path == "/emma-booth-ca.crt":
            # DER with the CA type: iPhone Safari offers it as a profile to install; Android saves it for
            # Settings > Install a certificate.
            self._reply(200, self.server.der, "application/x-x509-ca-cert",
                        (("Content-Disposition", 'attachment; filename="emma-booth-ca.crt"'),))
        else:
            self._reply(404, b"not found", "text/plain")

    do_HEAD = do_GET


# -- running it ------------------------------------------------------------------------------

DESK: Desk | None = None
#: What the last `serve` said when it did not start the listeners (the staff panel says it).
NOT_STARTED: str | None = None
_SERVERS: list = []


def _cert_page(fingerprint: str, phone_url: str) -> bytes:
    text = CERT_PAGE.read_text(encoding="utf-8")
    return (text.replace("{{FINGERPRINT}}", html.escape(fingerprint))
            .replace("{{PHONE_URL}}", html.escape(phone_url))).encode("utf-8")


def serve(booth, folder: Path = DEFAULT_FOLDER, host: str = "0.0.0.0", port: int = PHONE_PORT,
          ca_port: int = CA_PORT, ips: list[str] | None = None) -> dict:
    """Both listeners, when phone mode is on: {"on": True, "url", "install_url", "fingerprint", "ips"} or
    {"on": False, "why"}. Not on = nothing listens beyond 127.0.0.1 (the booth as it was)."""
    global NOT_STARTED
    out = _serve(booth, Path(folder), host, port, ca_port, ips)
    NOT_STARTED = None if out["on"] else out["why"]
    return out


def _serve(booth, folder: Path, host: str, port: int, ca_port: int, ips) -> dict:
    global DESK
    pairing = Pairing(Path(folder) / "phone-pairing.json")
    desk = Desk(booth, pairing)
    DESK = desk
    why = why_off()
    if why:
        return {"on": False, "why": why}
    ips = list(ips) if ips is not None else tls.lan_ipv4()
    if not ips:
        return {"on": False, "why": "เครื่องตู้ไม่มีที่อยู่ในวง LAN (10.x / 172.16–31.x / 192.168.x) — ต่อ Wi-Fi ก่อน แล้วเปิดตู้ใหม่"}
    try:
        ctx, ca = tls.server_context(Path(folder) / "phone-tls", ips)
    except tls.CAProblem as exc:
        return {"on": False, "why": str(exc)}           # not ours, or not protected: nothing is served with it
    except (OSError, ValueError, ssl.SSLError) as exc:
        return {"on": False, "why": "สร้างใบรับรองของโทรศัพท์ไม่ได้ (%s)" % type(exc).__name__}
    servers: list = []
    try:
        servers.append(PhoneServer((host, port), desk, ctx, set()))
        servers.append(CertServer((host, ca_port), tls.ca_der(ca), b""))
        phone, cert = servers
    except OSError as exc:
        for s in servers:
            s.server_close()
        return {"on": False, "why": "เปิดพอร์ต %d/%d ไม่ได้ (%s) — มีโปรแกรมอื่นใช้อยู่" % (port, ca_port, type(exc).__name__)}
    port, ca_port = phone.server_address[1], cert.server_address[1]
    phone.hosts = {"%s:%d" % (ip, port) for ip in ips}
    url, install = "https://%s:%d/" % (ips[0], port), "http://%s:%d/" % (ips[0], ca_port)
    fp = tls.fingerprint(ca)
    cert.page = _cert_page(fp, url)
    desk.info = {"url": url, "install_url": install, "fingerprint": fp, "ips": ips}
    for s in (phone, cert):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    _SERVERS.extend((phone, cert))
    return {"on": True, **desk.info}


def shutdown() -> None:
    while _SERVERS:
        s = _SERVERS.pop()
        s.shutdown()
        s.server_close()


# -- the booth's screen (booth_app's 127.0.0.1 routes) ------------------------------------------

def _staff(pin) -> None:
    """BOOTH_PIN, counted with the booth's other PIN doors (face_scan._check_pin "local"): ScanError 403/429."""
    from app import face_scan
    from app.config import settings

    if not (settings.face_scan_pin or "").strip():
        raise face_scan.ScanError("ยังไม่ได้ตั้ง BOOTH_PIN — จับคู่โทรศัพท์ไม่ได้", 403)
    face_scan._check_pin(pin, "local")


def _off(desk: Desk | None) -> dict:
    """Phone mode is not running: the booth's own camera scans, and the staff panel says why."""
    why = why_off() or NOT_STARTED or "โหมดโทรศัพท์ยังไม่เริ่ม — ปิดแล้วเปิดตู้ใหม่"
    return {"ok": True, "phone": False, "on": False, "state": "none", "why": why}


def pair_code(pin) -> dict:
    _staff(pin)
    desk = DESK
    if desk is None or not desk.info or why_off():
        return dict(_off(desk), ok=False, reason=_off(desk)["why"])
    code = desk.pairing.new_code()
    url = desk.info["url"] + "#pair=" + code
    return {"ok": True, "url": url, "code": code, "qr": booth_qr.svg(url), "expires_s": int(CODE_S),
            "install_url": desk.info["install_url"], "install_qr": booth_qr.svg(desk.info["install_url"]),
            "fingerprint": desk.info["fingerprint"], "devices": desk.pairing.listing()}


def devices(pin) -> dict:
    _staff(pin)
    desk = DESK
    if desk is None:
        return {"ok": True, "devices": []}
    with desk._lock:
        online = set(desk._online())
    return {"ok": True, "devices": [dict(d, online=d["id"] in online) for d in desk.pairing.listing()]}


def unpair(pin, device_id) -> dict:
    _staff(pin)
    desk = DESK
    if desk is None:
        return {"ok": True, "removed": 0}
    which = device_id if isinstance(device_id, str) and device_id and device_id != "all" else None
    if which is None and device_id != "all":
        return {"ok": False, "reason": "ไม่ได้บอกว่าโทรศัพท์เครื่องไหน"}
    removed = desk.pairing.remove(which)
    desk.drop_device(which)
    return {"ok": True, "removed": removed, "devices": desk.pairing.listing()}


def local_routes(body: dict) -> dict:
    """booth_app's POST routes for this module (its own door checks -- 127.0.0.1, the Origin -- come first)."""
    desk = DESK
    return {
        "/phone/offer": lambda: desk.offer() if desk is not None and desk.info else _off(desk),
        "/phone/state": lambda: desk.state() if desk is not None and desk.info else _off(desk),
        "/phone/cancel": lambda: desk.cancel() if desk is not None else {"ok": True},
        # The booth's "a staff member will scan you" screen (app/booth_queue.py): "Use the booth camera" instead.
        "/phone/unqueue": lambda: desk.queue.unqueue(body.get("guest")) if desk is not None else {"ok": False},
        "/phone/pair-code": lambda: pair_code(body.get("pin")),
        "/phone/devices": lambda: devices(body.get("pin")),
        "/phone/unpair": lambda: unpair(body.get("pin"), body.get("id")),
    }


def check_line(folder: Path = DEFAULT_FOLDER, port: int = PHONE_PORT, ca_port: int = CA_PORT) -> tuple[bool | None, str]:
    """--check's row: (None = a note, True = on and ready, False = on but broken) and the Thai line."""
    why = why_off()
    if why:
        return None, "สแกนด้วยโทรศัพท์ทีมงาน: ปิด — %s" % why
    ips = tls.lan_ipv4()
    if not ips:
        return False, "สแกนด้วยโทรศัพท์ทีมงาน: เปิด แต่เครื่องตู้ไม่มีที่อยู่ LAN — ต่อ Wi-Fi วงเดียวกับโทรศัพท์"
    try:
        _key, ca = tls.ensure_ca(Path(folder) / "phone-tls")
    except tls.CAProblem as exc:
        return False, "สแกนด้วยโทรศัพท์ทีมงาน: %s" % exc
    except (OSError, ValueError) as exc:
        return False, "สแกนด้วยโทรศัพท์ทีมงาน: สร้างใบรับรองไม่ได้ (%s)" % type(exc).__name__
    paired = len(Pairing(Path(folder) / "phone-pairing.json").devices)
    return True, ("สแกนด้วยโทรศัพท์ทีมงาน: เปิด · ลิงก์โทรศัพท์ https://%s:%d/ · ติดตั้งใบรับรอง http://%s:%d/ · "
                  "ลายนิ้วมือ CA (SHA-256) %s · จับคู่แล้ว %d เครื่อง · ครั้งแรกที่เปิดตู้ Windows Firewall จะถาม: กด "
                  "\"Allow\" สำหรับ Private networks (ไม่งั้นโทรศัพท์เข้าไม่ได้)" % (
                      ips[0], port, ips[0], ca_port, tls.fingerprint(ca), paired))
