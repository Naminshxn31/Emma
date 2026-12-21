"""
The scan booth's queue for the staff phones (owner, 29-30 Nov 2026: "แก้ตู้โดยอยากให้มันทำงานให้ไวขึ้น โดยพอคนกดแสกน
หน้า ก็ให้ตู้กลับไปหน้าแรกแล้วเริ่มอีกคนได้เลย ... พอมี 2 เครื่องหนึ่งกด ก็แสกน แสกนเสร็จก็ขึ้น qr ในมือถือเลย ทำวนแบบจะไวกว่าไหม").

Today (app/booth_phone.py) one guest holds the booth from "I agree" until their name is saved, whoever scans them. With
BOOTH_PHONE_QUEUE on, a guest who agrees while a paired phone is online joins this queue instead, and the booth goes
back to check-in for the next guest at once. A staff phone takes the oldest waiting guest, scans them, sets the name
Emma will call them, saves -- the booth's own save, every rule of it (`Booth.save_queued`) -- and shows the guest's
pass QR for them to scan with their own phone. The owner's three decisions: the pass on the STAFF phone after the save;
no queue numbers ("เขาเดินมาที่ตู้อยู่แล้ว คนที่รับผิดชอบก็ต้องทำอยู่แล้ว" -- the staff at the booth take the guest who just
agreed); the nickname set on the phone ("ก็ให้แก้ชื่อเล่นในมือถือเลย"), which shows the registered name, so the staff
greet the guest by it and check they have the right person.

**Off unless every part says so** (as app/booth_phone.py, the photo, the archive): BOOTH_PHONE_QUEUE=on, the staff
phone itself on (`booth_phone.why_off`), the notice in use one whose words say the phone shows the guest's name and
their pass (QUEUE_NOTICE_VERSIONS: v4, approved by the owner 30 Nov 2026 -- "อนุมัติ v4 แล้ว" -- v1 to v3 promise the phone "never sees
your name"), and the check-in site's address known (`pass_origin`). Off = today's booth, byte for byte. And per guest
(`Booth.to_queue`): only a guest check-in handed over WITH a pass link this booth accepts (`pass_ok`), and only while
a phone is online -- else today's road (the phone rings, or the booth's camera), the pass on the kiosk as before.

What an entry holds, in memory only (never a file, never a log line, never a terminal line): the registered name, the
notice version agreed to, the guest's language, the pass link -- and, once a phone takes them, THAT guest's own scan
(an `enrollment.Session` per guest: two phones scan two guests at once, and neither is the booth screen's scan). Until
a phone takes them no face data exists at all: a guest who left is a name and a link, forgotten after WAIT_S.

A phone can, for the guest it took and no other: scan them, put them back at the front of the queue ("not this person /
not here yet" -- their poses discarded), drop them (left: nothing kept, as an unfinished scan always was), set the
name and save, then show the pass. It never sees a pass link as text (the QR is drawn here, `booth_qr`), a consent
record, or anybody else's name.

Switching the booth to v4 (after the owner approves the words; measured against the code on 30 Nov):

1. data/policies/event-guest-v4.draft.txt -> event-guest-v4.txt, its first line (the draft mark) removed.
2. app/consent.py: `EVENT_GUEST = "event-guest-v4"`, and v4 into GUEST_VERSIONS and ARCHIVE_VERSIONS (v4 keeps v3's
   copy on the project computer word for word). booth_phone.PHONE_NOTICE_VERSIONS and booth_photos'
   PHOTO_NOTICE_VERSIONS have v4 already (30 Nov): approving v4 must not switch the phone or the photo off.
3. **The robot first** (`robot_server.py deploy`): its consent.check_witnessed refuses a version outside
   GUEST_VERSIONS -- every v4 guest would wait in the booth's queue as "bad_consent" until it knows v4. The project
   computer the same (guest_archive refuses "not_agreed" outside ARCHIVE_VERSIONS).
4. The booth's update (pack_scan_booth.py --update) and BOOTH_PHONE_QUEUE=on in its .env.
"""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from app import booth as booth_mod
from app import booth_qr, consent, enrollment, face_scan, guests

#: Notices whose words say the staff phone shows the guest's registered name and their pass. v1-v3 say the phone
#: "never sees your name" (v2's phone clause, kept in v3).
QUEUE_NOTICE_VERSIONS = frozenset({"event-guest-v4"})
#: Both must be in the notice file: the clause, in each language the guest can read it in.
QUEUE_CLAUSE = ("แสดงชื่อที่คุณลงทะเบียนไว้", "shows the name you registered")

#: A guest waits at most this long for a phone, from the moment they agreed. Ten minutes: a scan by phone takes about
#: a minute, so even one phone gets through the guests who agreed with this one well inside it (the owner's guests
#: walk from the kiosk to the staff at once: "เขาเดินมาที่ตู้อยู่แล้ว"); past it the guest has gone. What is dropped is a
#: name and a link -- no face data exists before a phone takes them.
WAIT_S = 600.0
#: A guest a phone took, with nothing from that phone this long -- no frame with a face, no key typed, no button: the
#: booth's own limit for a guest who walked off (booth.IDLE_S). Their poses are discarded and they go back to the front
#: of the queue (the phone died or left the Wi-Fi with the guest still standing there; a guest who walked off then
#: ends at WAIT_S). Frames with no face do not count: a phone left on a counter must not keep a guest's crops (review
#: 28 Nov, booth_phone's rule).
IDLE_S = booth_mod.IDLE_S
#: A saved guest's pass stays on the phone's screen this long, or until the staff press "done". The link is then
#: forgotten here (and the page clears its QR at the same time).
PASS_S = 180.0
#: More waiting than this = the guest goes the old way (the phone rings, or the booth's camera). Not a number anybody
#: should reach -- a bound on what a stuck queue holds in memory.
MAX_WAITING = 40

#: The pass link the kiosk sends: <the check-in site>/<path>/pass.html#t=<token> (embassy-world-agent-preview api.js
#: passUrl). The token's characters as encodeURIComponent leaves them.
_PASS_FRAGMENT = re.compile(r"t=[A-Za-z0-9._~%-]{8,256}")

_ON = ("1", "on", "true", "yes")


def _say(line: str) -> None:
    """The booth's terminal: counts and states, never a name or a link."""
    try:
        print(line, flush=True)
    except (OSError, UnicodeError):
        pass


# -- is it on --------------------------------------------------------------------------------------------------------

def _switch_on() -> bool:
    return os.getenv("BOOTH_PHONE_QUEUE", "").strip().lower() in _ON


def pass_origin(back: str | None = None) -> str | None:
    """The check-in site a pass link must be on: BOOTH_PASS_ORIGIN when set, else where the booth sends its screen back
    (BOOTH_RETURN_URL -- the check-in kiosk IS that site). Its scheme and host only. Through `booth.return_url`'s rule
    (https, or this machine for a test), so a typo cannot make it a plain-http site."""
    raw = os.getenv("BOOTH_PASS_ORIGIN", "").strip()
    if raw:
        url = booth_mod.return_url(raw)
    elif back:
        url = booth_mod.return_url(back)
    else:
        url = booth_mod.return_url(os.getenv("BOOTH_RETURN_URL", ""))
    if url is None:
        return None
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None:
        return None
    return "%s://%s" % (parts.scheme, parts.netloc.lower())


def pass_ok(link, back: str | None = None) -> str | None:
    """`link` when it is a pass on the check-in site -- its own origin, its pass page, a token and nothing else -- or
    None. A staff phone shows this as a QR for a guest to open on their own phone: it must never be able to show an
    arbitrary link (the kiosk's form is the only thing that sends one, and a form can be posted by any page)."""
    origin = pass_origin(back)
    if origin is None or not isinstance(link, str) or not 0 < len(link) <= 600:
        return None
    if any(not (33 <= ord(ch) <= 126) for ch in link) or "\\" in link:
        return None                      # spaces, control or non-ASCII characters, a backslash (a slash to a browser)
    try:
        parts = urlsplit(link)
    except ValueError:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if "%s://%s" % (parts.scheme, parts.netloc.lower()) != origin:
        return None
    if not parts.path.endswith("/pass.html") or parts.query or not _PASS_FRAGMENT.fullmatch(parts.fragment):
        return None
    return link


def why_off(back: str | None = None) -> str | None:
    """None when guests may queue for the staff phones; else why not, in Thai, for the staff (--check, the panel)."""
    from app import booth_phone

    if not _switch_on():
        return "BOOTH_PHONE_QUEUE ไม่ได้เปิด — แขกรอที่ตู้จนบันทึกชื่อแบบเดิม"
    phone = booth_phone.why_off()
    if phone:
        return "โทรศัพท์ทีมงานยังไม่เปิด (%s)" % phone
    version = consent.EVENT_GUEST
    if version not in QUEUE_NOTICE_VERSIONS or "draft" in version:
        return ("ข้อความแจ้งที่ใช้อยู่ (%s) บอกแขกว่าโทรศัพท์ไม่เห็นชื่อ — คิวเปิดได้เมื่อใช้ฉบับที่บอกว่าโทรศัพท์แสดงชื่อและบัตร "
                "(v4) ที่เจ้าของอนุมัติแล้ว" % version)
    try:
        text = booth_mod.policy_path().read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return "ไม่มีข้อความแจ้ง %s.txt" % version
    if booth_phone.DRAFT_MARK in text:
        return "ข้อความแจ้ง %s ยังเป็นร่าง" % version
    if not all(word in text for word in QUEUE_CLAUSE):
        return "ข้อความแจ้ง %s ไม่มีข้อที่บอกว่าโทรศัพท์แสดงชื่อและบัตร (ทั้งไทยและอังกฤษ)" % version
    if pass_origin(back) is None:
        return "ไม่รู้ที่อยู่ของเว็บเช็กอิน — ตั้ง BOOTH_RETURN_URL (หรือ BOOTH_PASS_ORIGIN) เป็น https:// ของหน้าเช็กอิน"
    return None


def enabled(back: str | None = None) -> bool:
    return why_off(back) is None


def check_line(back: str | None = None) -> tuple[bool | None, str]:
    """--check's row: a note when off (today's booth is not wrong), and where passes may come from when on."""
    why = why_off(back)
    if why:
        return None, "คิวสแกนหน้าด้วยโทรศัพท์: ปิด — %s" % why
    return True, ("คิวสแกนหน้าด้วยโทรศัพท์: เปิด · แขกที่กดยินยอมแล้วรอให้โทรศัพท์ทีมงานรับ (ไม่เกิน %d นาที) · บัตรเข้างานรับเฉพาะ "
                  "%s/…/pass.html" % (int(WAIT_S // 60), pass_origin(back)))


# -- the queue -------------------------------------------------------------------------------------------------------

def _no(error: str, status: int = 409) -> tuple[int, dict]:
    return status, {"ok": False, "error": error}


class Queue:
    """The guests who agreed at the booth and wait for a staff phone, oldest first, and the one each phone holds.

    Every method takes the queue's own lock and never holds it across a call into the booth (the booth's lock is taken
    first wherever both are: `Booth.to_queue` / `save_queued` run outside this one)."""

    def __init__(self, booth, clock=time.monotonic):
        self.booth = booth
        self._clock = clock
        self._lock = threading.Lock()
        #: Every entry, in queue order (a guest put back goes to the front). States: waiting, taken (a phone is
        #: scanning or naming them), saving, saved (their pass on that phone).
        self._rows: list[dict] = []

    def enabled(self) -> bool:
        return enabled(self.booth.back)

    # -- housekeeping (under self._lock) --
    def _sweep_locked(self, now: float) -> list[dict]:
        """Past their limits: waiting past WAIT_S = gone; a phone quiet past IDLE_S = back to the front, poses
        discarded; a pass shown past PASS_S = forgotten. What to let go of outside the lock (`_finish`)."""
        out, front, keep = [], [], []
        for e in self._rows:
            if e["state"] == "waiting" and now - e["at"] > WAIT_S:
                out.append(self._forget(e))
            elif e["state"] == "taken" and now - e["touched"] > IDLE_S:
                out.append(self._release(e))
                if now - e["at"] > WAIT_S:
                    self._forget(e)
                else:
                    front.append(e)
            elif e["state"] == "saved" and now - e["saved_at"] > PASS_S:
                out.append(self._forget(e))
            else:
                keep.append(e)
        self._rows = front + keep
        return out

    @staticmethod
    def _release(e: dict) -> dict:
        """The entry's scan let go (put back / dropped / swept): what `_finish` discards and sums up."""
        gone = {"scan": e.get("scan"), "clock": e.get("clock")}
        e.update(state="waiting", device=None, scan=None, clock=None)
        return gone

    def _forget(self, e: dict) -> dict:
        gone = self._release(e)
        e.update(state="gone", name=None, link=None, saved=None)
        return gone

    def _finish(self, gone: list[dict]) -> None:
        for g in gone:
            if g.get("scan") is not None:
                g["scan"].discard()
            clock = g.get("clock")
            if clock is not None and clock.order and not clock.done:
                self.booth.last_scan = clock.summary()
                _say(self.booth.last_scan["line"])

    def sweep(self) -> None:
        with self._lock:
            gone = self._sweep_locked(self._clock())
        self._finish(gone)

    def _waiting(self) -> int:
        return sum(1 for e in self._rows if e["state"] == "waiting")

    def _held(self, device: str) -> dict | None:
        return next((e for e in self._rows if e["device"] == device and e["state"] in ("taken", "saving", "saved")),
                    None)

    def _mine(self, device: str, gid, states=("taken",)) -> dict | None:
        e = self._held(device)
        return e if e is not None and isinstance(gid, str) and e["id"] == gid and e["state"] in states else None

    # -- the booth's screen --
    def offer(self) -> dict | None:
        """The guest has just agreed at the booth and a phone is online (`Desk.offer`): into the queue, and the booth
        goes back to check-in -- or None (off, no pass link from check-in, a full queue): today's road."""
        if not self.enabled():
            return None
        with self._lock:
            gone = self._sweep_locked(self._clock())
            full = self._waiting() >= MAX_WAITING
        self._finish(gone)
        if full:
            return None
        guest = self.booth.to_queue(lambda link: pass_ok(link, self.booth.back) is not None)
        if guest is None:
            return None
        now = self._clock()
        entry = {"id": secrets.token_hex(8), "name": guest["name"], "link": guest["pass"],
                 "lang": "en" if guest.get("lang") == "en" else "th", "version": guest["version"],
                 "at": now, "touched": now, "state": "waiting", "device": None, "scan": None, "clock": None,
                 "saved": None, "saved_at": None}
        with self._lock:
            self._rows.append(entry)
            waiting = self._waiting()
        _say("แขกเข้าคิวสแกนหน้าด้วยโทรศัพท์ — รอ %d คน" % waiting)
        return {"ok": True, "phone": True, "queued": True, "guest": entry["id"], "waiting": waiting}

    def unqueue(self, gid) -> dict:
        """"Use the booth camera" on the booth's "a staff member will scan you" screen: back to this booth's own scan,
        while no phone has taken them yet."""
        with self._lock:
            e = next((e for e in self._rows if isinstance(gid, str) and e["id"] == gid), None)
            if e is None or e["state"] != "waiting":
                return {"ok": False, "taken": e is not None}
            self._rows.remove(e)
            guest = {"name": e["name"], "pass": e["link"], "lang": e["lang"]}
            self._forget(e)
        return self.booth.from_queue(guest)

    def summary(self) -> dict:
        """For the booth's staff panel: how many wait and how many a phone holds. Never who."""
        with self._lock:
            gone = self._sweep_locked(self._clock())
            out = {"on": True, "waiting": self._waiting(),
                   "with_phone": sum(1 for e in self._rows if e["state"] in ("taken", "saving", "saved"))}
        self._finish(gone)
        return out

    # -- the phone --
    def poll_view(self, device: str) -> dict:
        """Added to the phone's poll: how many wait (a number, never a name), and the guest this phone holds, if any
        (a reloaded page takes up where it was)."""
        with self._lock:
            gone = self._sweep_locked(self._clock())
            e = self._held(device)
            out = {"queue": {"waiting": self._waiting()},
                   "mine": {"id": e["id"], "state": e["state"]} if e is not None else None}
        self._finish(gone)
        return out

    def _view(self, e: dict, lang: str) -> dict:
        """What the phone may see of the guest it holds: their registered name (the v4 notice says so), the scan's
        progress in the booth's own words, and once saved the name kept and the pass as a QR drawn here. `ok` is the
        scan's own ("this is the shot") while one is open, as in today's take: the phone reads `guest`."""
        from app import booth_phone

        out = {"ok": True, "guest": {"id": e["id"], "name": e["name"], "state": e["state"]}, "guest_lang": e["lang"]}
        scan = e.get("scan")
        if e["state"] in ("taken", "saving") and scan is not None:
            state = dict(scan.state(), ok=False, turned=booth_mod._turned(scan))
            out.update(booth_phone.phone_view(booth_mod.bilingual(state, lang)))
        if e["state"] == "saved" and e.get("saved"):
            out["saved"] = dict(e["saved"])
            if e.get("link"):
                out["pass_qr"] = booth_qr.svg(e["link"], size_px=320)
        return out

    def take(self, device: str, lang: str = "th", resume: bool = False) -> tuple[int, dict]:
        """"รับแขกคนถัดไป": the oldest waiting guest, to this phone only -- one lock, so two phones never get the same
        guest. A phone that already holds one gets that one back (its page was reloaded), never a second. `resume`:
        only that one (a reloaded page picking up where it was must not take the next guest by itself)."""
        now = self._clock()
        with self._lock:
            gone = self._sweep_locked(now)
            e = self._held(device)
            out = None
            if e is None and not resume:
                e = next((r for r in self._rows if r["state"] == "waiting"), None)
                if e is not None:
                    e.update(state="taken", device=device, scan=enrollment.Session(guest_lock=True, step_back=booth_mod.step_back()), touched=now,
                             clock=None)
            if e is not None:
                out = self._view(e, lang)
        self._finish(gone)
        if out is None:
            return _no("no_guest" if resume else "empty")
        return 200, out

    def put_back(self, device: str, gid) -> tuple[int, dict]:
        """"ไม่ใช่คนนี้ / ยังไม่มา": the guest back at the front of the queue, their poses discarded."""
        with self._lock:
            e = self._mine(device, gid)
            if e is None:
                return _no("no_guest")
            gone = [self._release(e)]
            self._rows.remove(e)
            self._rows.insert(0, e)
        self._finish(gone)
        return 200, {"ok": True}

    def drop(self, device: str, gid) -> tuple[int, dict]:
        """The guest left: nothing of them is kept (no face data was saved), as an unfinished scan at the booth."""
        with self._lock:
            e = self._mine(device, gid, ("taken", "saved"))
            if e is None:
                return _no("no_guest")
            self._rows.remove(e)
            gone = [self._forget(e)]
        self._finish(gone)
        return 200, {"ok": True}

    def done(self, device: str, gid) -> tuple[int, dict]:
        """The pass was shown: the link is forgotten, and the phone is free for the next guest."""
        with self._lock:
            e = self._mine(device, gid, ("saved",))
            if e is None:
                return _no("no_guest")
            self._rows.remove(e)
            self._forget(e)
        return 200, {"ok": True}

    def alive(self, device: str, gid) -> tuple[int, dict]:
        """The staff are typing the guest's name (a phone sends this as keys are typed, as the booth's own page does)."""
        with self._lock:
            e = self._mine(device, gid)
            if e is None:
                return _no("no_guest")
            e["touched"] = self._clock()
        return 200, {"ok": True}

    def rescan(self, device: str, gid, lang: str = "th") -> tuple[int, dict]:
        """"สแกนใหม่": the poses taken so far discarded, the same guest scanned again."""
        with self._lock:
            e = self._mine(device, gid)
            if e is None:
                return _no("no_guest")
            gone = [{"scan": None, "clock": e.get("clock")}]
            e["scan"].discard()
            e.update(clock=None, touched=self._clock())
            out = self._view(e, lang)
        self._finish(gone)
        return 200, out

    def frame(self, device: str, gid, what: str, image, full_width, lang: str = "th",
              net_ms=None) -> tuple[int, dict]:
        """One frame for the guest this phone holds, judged in THAT guest's scan with the booth's own judging
        (`booth.judge_frame`, `face_scan._frame_reply`) -- the way `Booth.judge_for` judges a rung phone's frame."""
        from app import booth_phone

        with self._lock:
            e = self._mine(device, gid)
            if e is None:
                return _no("no_guest")
            scan = e["scan"]
        done = booth_mod.judge_frame(scan, what, image, full_width)
        if done is None:
            # A frame that is not a picture is not the end of the guest's scan (the next one may be): said, and on.
            reply = dict(scan.state(), ok=False, box=None, reason="อ่านภาพไม่ได้ — ลองใหม่")
            return 200, dict(booth_phone.phone_view(booth_mod.bilingual(reply, lang)), guest_lang=e["lang"])
        judged, judge_ms = done
        now = self._clock()
        summary = None
        with self._lock:
            live = e in self._rows and e["scan"] is scan and e["state"] == "taken" and e["device"] == device
            if live:
                if judged.get("box") or judged.get("ok") is True:
                    e["touched"] = now                 # only a frame WITH a face is the guest still being there
                reply = face_scan._frame_reply(judged)
                if e["clock"] is None:
                    e["clock"] = booth_mod.ScanClock(scan, now)
                if not e["clock"].done and e["clock"].note("phone", "capture" if what == "capture" else "look",
                                                           reply, judge_ms, net_ms, now):
                    summary = e["clock"].summary()
        if not live:
            scan.discard()                             # let go while this frame was judged: what it added goes too
            return _no("no_guest")
        if summary is not None:
            self.booth.last_scan = summary
            _say(summary["line"])
        out = booth_phone.phone_view(booth_mod.bilingual({**reply, "turned": booth_mod._turned(scan)}, lang))
        out["guest_lang"] = e["lang"]
        return 200, out

    def save(self, device: str, gid, name, lang: str = "th") -> tuple[int, dict]:
        """The name the staff typed (the registered one, or the nickname the guest gave), saved by the booth's own save
        for this guest's scan. Saved = the pass QR, for the guest to scan with their own phone."""
        with self._lock:
            e = self._mine(device, gid)
            if e is None:
                return _no("no_guest")
            scan = e["scan"]
            if scan.state()["step"] is not None:
                return 200, booth_mod.bilingual({"ok": False, "reason": "ยังเก็บภาพไม่ครบทุกท่า"}, lang)
            e.update(state="saving", touched=self._clock())
            version, link = e["version"], e.get("link")
        try:
            # the pass link too: the booth tells the check-in site whose face this is (owner 14 Dec 2026)
            reply = self.booth.save_queued(scan, name, version, pass_url=link)
        except Exception:
            with self._lock:
                if e["state"] == "saving":
                    e.update(state="taken", touched=self._clock())
            raise
        with self._lock:
            if reply.get("ok"):
                saved = {"name": reply["name"], "spoken": guests.spoken_name(reply["name"]),
                         "renamed": bool(reply.get("renamed")), "robot": reply.get("robot")}
                if reply.get("reason"):
                    saved["reason"] = reply["reason"]
                e.update(state="saved", scan=None, clock=None, saved=saved, saved_at=self._clock())
                out = self._view(e, lang)
            else:
                e.update(state="taken", touched=self._clock())
                out = None
        if out is None:
            # The booth's own refusal (a name rule, the shots not one person): said on the phone, the guest still held.
            return 200, booth_mod.bilingual({"ok": False, "reason": reply.get("reason") or ""}, lang)
        saved = out["saved"]
        if "reason" in saved:
            translated = booth_mod.bilingual({"reason": saved["reason"]}, lang)
            saved["reason"] = translated["reason"]
            if "also" in translated:
                saved["also"] = translated["also"]
        _say("บันทึกแขกจากคิวโทรศัพท์แล้ว — หุ่น: %s" % (saved.get("robot") or "?"))
        return 200, out

    def drop_device(self, device=None) -> None:
        """A phone unpaired: the guest it was scanning goes back to the front; a pass it was showing is forgotten."""
        with self._lock:
            gone, front = [], []
            for e in list(self._rows):
                if device is not None and e["device"] != device:
                    continue
                if e["state"] == "taken":
                    gone.append(self._release(e))
                    self._rows.remove(e)
                    front.append(e)
                elif e["state"] == "saved":
                    self._rows.remove(e)
                    gone.append(self._forget(e))
            self._rows = front + self._rows
        self._finish(gone)

    def handle(self, device: str, what: str, body: dict, lang: str) -> tuple[int, dict]:
        """The phone's /api/queue/<what> (app/booth_phone.py's listener: the token, the door and the body's size are
        checked there first)."""
        if not self.enabled():
            return _no("queue_off", 404)
        gid = body.get("guest") if isinstance(body.get("guest"), str) else None
        if what == "take":
            return self.take(device, lang, resume=body.get("resume") is True)
        if what in ("look", "capture"):
            image = body.get("image")
            full = body.get("fullWidth")
            full = full if isinstance(full, (int, float)) and not isinstance(full, bool) else None
            net = body.get("net")
            net = net if isinstance(net, (int, float)) and not isinstance(net, bool) else None
            return self.frame(device, gid, what, image if isinstance(image, str) else "", full, lang, net_ms=net)
        if what == "save":
            name = body.get("name")
            return self.save(device, gid, name if isinstance(name, str) else "", lang)
        if what == "back":
            return self.put_back(device, gid)
        if what == "drop":
            return self.drop(device, gid)
        if what == "done":
            return self.done(device, gid)
        if what == "alive":
            return self.alive(device, gid)
        if what == "rescan":
            return self.rescan(device, gid, lang)
        return _no("not_found", 404)
