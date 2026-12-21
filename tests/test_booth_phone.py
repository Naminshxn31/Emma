"""The scan booth's staff phone (owner, 28 Nov 2026: "ถ้าเขากดยืนยัน เราก็ใช้โทรศัพท์คนที่เฝ้าในการสแกน คนจะได้พูดด้วยเลย
เหมือนระบบของธนาคาร ... ให้มันเด้งหน้าเว็บโทรศัพท์ที่เราเข้าไว้ว่าให้แสกนเลย"): the gate (off unless the notice in use says
so), pairing, the phone's routes refusing everything outside "a consented scan this phone picked up", frames landing
only in that guest's scan and judged by the booth's own scan, the booth's own name-constrained CA, the listeners'
doors, and the QR the staff panel draws. The page itself, against the booth app in Chromium: test_booth_phone_page.py.
"""
from __future__ import annotations

import base64
import http.client
import importlib.util
import ipaddress
import json
import ssl
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from app import booth as booth_module, booth_photos, booth_phone, booth_phone_tls as tls, booth_qr, consent
from app import enrollment, face_scan
from app.booth import Booth
from app.config import settings

ROOT = Path(__file__).resolve().parent.parent
V2 = "event-guest-v2"
PHONE_NOTICE = ("ข้อความของเจ้าของ\nสแกนด้วยโทรศัพท์ของเจ้าหน้าที่\n———— English ————\n"
                "Scanning with a staff member's phone\n")


def jpeg(w=320, h=240, grey=120) -> str:
    ok, buf = cv2.imencode(".jpg", np.full((h, w, 3), grey, np.uint8))
    assert ok
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def judged(monkeypatch):
    """The face model stood in for: every frame "is the shot", a capture takes the step asked for. Which scan object
    judged which frame (and at what camera width) is kept, to see where a phone's frame lands."""
    seen = []

    def judge(self, frame, full_width=None):
        seen.append(("look", id(self), full_width))
        return {"ok": True, "box": [10, 10, 60, 60], "yaw": 0.0, "width": 300,
                "frame": [int(frame.shape[1]), int(frame.shape[0])], **self.state()}

    def capture(self, frame, full_width=None):
        seen.append(("capture", id(self), full_width))
        with self._lock:
            step = self._current_step()
            if step is not None:
                self._pending.append({"vec": np.ones(512, np.float32) / 22.6, "crop": np.zeros((4, 4, 3), np.uint8),
                                      "step": step["key"], "width": 300,
                                      "side": {"side_a": -1, "side_b": 1}.get(step["key"], 0)})
        return {"ok": True, **self.state()}

    monkeypatch.setattr(enrollment.Session, "judge", judge)
    monkeypatch.setattr(enrollment.Session, "capture", capture)
    return seen


@pytest.fixture
def notice(monkeypatch, tmp_path):
    """The v2 notice in use, approved, with the phone clause; BOOTH_PHONE on, a BOOTH_PIN."""
    folder = tmp_path / "policies"
    folder.mkdir()
    (folder / ("%s.txt" % V2)).write_text(PHONE_NOTICE, encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", V2)
    monkeypatch.setattr(booth_module, "POLICY_DIR", folder)
    monkeypatch.setattr(booth_phone, "POLICY_DIR", folder)
    monkeypatch.setenv("BOOTH_PHONE", "on")
    monkeypatch.setattr(settings, "face_scan_pin", "4321")
    return folder


@pytest.fixture
def store(monkeypatch, tmp_path, notice):
    monkeypatch.setattr(enrollment, "ENROLLED", enrollment.ENROLLED)
    monkeypatch.setattr(settings, "face_gallery", settings.face_gallery)
    monkeypatch.setattr(settings, "face_consent_days", settings.face_consent_days)
    monkeypatch.setattr(settings, "face_threshold", settings.face_threshold)
    monkeypatch.setattr(settings, "face_scan_enabled", True)
    monkeypatch.setattr(booth_photos, "_folder", booth_photos._folder)
    monkeypatch.setattr(booth_phone, "DESK", None)
    face_scan.reset()
    return tmp_path


def build(store) -> Booth:
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    return Booth(store / "booth", until=until, link=None)


def agreed(b: Booth) -> Booth:
    assert b.start()["ok"] and b.answer(True)["ok"]
    return b


def desk_for(b: Booth, store, clock=None):
    clock = clock or Clock()
    pairing = Pairing(store, clock)
    return booth_phone.Desk(b, pairing, clock=clock), clock


def Pairing(store, clock):
    return booth_phone.Pairing(store / "screen" / "phone-pairing.json", clock=clock)


def paired(desk) -> tuple[str, str]:
    code = desk.pairing.new_code()
    return desk.pairing.redeem(code, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)")[:2]


# ---- the gate: off unless the words say so -------------------------------------------------------------------

def test_off_unless_switched_on(store, monkeypatch):
    monkeypatch.delenv("BOOTH_PHONE", raising=False)
    assert "BOOTH_PHONE" in booth_phone.why_off()
    monkeypatch.setenv("BOOTH_PHONE", "on")
    assert booth_phone.why_off() is None


def test_off_under_todays_notice(store, monkeypatch):
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v1")
    (store / "policies" / "event-guest-v1.txt").write_text(PHONE_NOTICE, encoding="utf-8")
    # v1's words say nothing of a phone: even a v1 file that happened to mention one is not the version that does.
    assert "event-guest-v1" in booth_phone.why_off()


@pytest.mark.parametrize("text,why", [
    (booth_phone.DRAFT_MARK + "\n" + PHONE_NOTICE, "ร่าง"),
    ("ข้อความของเจ้าของ\nSouvenir photo\nรูปที่ระลึก\n", "โทรศัพท์ของเจ้าหน้าที่"),
    ("สแกนด้วยโทรศัพท์ของเจ้าหน้าที่\n", "โทรศัพท์ของเจ้าหน้าที่"),          # Thai only: the English reader was not told
])
def test_off_while_the_notice_is_a_draft_or_silent_on_the_phone(store, text, why):
    (store / "policies" / ("%s.txt" % V2)).write_text(text, encoding="utf-8")
    assert why in booth_phone.why_off()


def test_off_without_the_notice_file_without_cryptography_or_without_a_pin(store, monkeypatch):
    monkeypatch.setattr(tls, "available", lambda: "no cryptography")
    assert booth_phone.why_off() == "no cryptography"
    monkeypatch.setattr(tls, "available", lambda: None)
    monkeypatch.setattr(settings, "face_scan_pin", "")
    monkeypatch.delenv("BOOTH_PIN", raising=False)
    assert "BOOTH_PIN" in booth_phone.why_off()
    monkeypatch.setattr(settings, "face_scan_pin", "4321")
    (store / "policies" / ("%s.txt" % V2)).unlink()
    assert "ไม่มีข้อความแจ้ง" in booth_phone.why_off()


def test_cryptography_missing_and_cryptography_that_will_not_load_are_told_apart(monkeypatch):
    """28 Nov: the booth said "no cryptography" on a folder the full kit had been unzipped over. Two fixes, two lines."""
    assert tls.available() is None
    # In the kit, but its binary part will not load (a half-finished unzip, a blocked file): the import's own words.
    import cryptography

    monkeypatch.setitem(sys.modules, "cryptography.x509", None)
    monkeypatch.delattr(cryptography, "x509", raising=False)   # else `from cryptography import x509` reads the attribute
    why = tls.available()
    assert why.startswith("มีแพ็กเกจ cryptography แต่โหลดไม่ได้ (") and "cryptography.x509" in why
    assert "ชุดตู้เต็ม" in why and len(why) < 400
    # Not in the kit at all.
    monkeypatch.setitem(sys.modules, "cryptography", None)
    assert tls.available().startswith("ไม่มีแพ็กเกจ cryptography ในชุดตู้นี้")


def test_the_approved_notice_says_so_in_both_languages():
    """data/policies/event-guest-v2.txt (owner approved adding the staff phone, then the whole v2, 28 Nov): the clause
    in both languages, and the "face data stays on our machines" sentences still true with a phone in the picture.
    The draft mark is gone (the booth would refuse it) and v2 is the notice the booth shows."""
    text = (ROOT / "data" / "policies" / "event-guest-v2.txt").read_text(encoding="utf-8")
    assert booth_phone.DRAFT_MARK not in text
    # v3 (29 Nov) = v2's phone clause, word for word, plus the project computer's copy; since 30 Nov the booth shows
    # v4 (v3 with the queue's phone lines: test_booth_queue)
    assert consent.EVENT_GUEST == "event-guest-v4"
    v3 = (ROOT / "data" / "policies" / "event-guest-v3.txt").read_text(encoding="utf-8")
    assert text[text.index("สแกนด้วยโทรศัพท์ของเจ้าหน้าที่\n"):text.index("รูปที่ระลึก (ถ้าคุณเลือกถ่าย)")] in v3
    for word in booth_phone.PHONE_CLAUSE + booth_photos.PHOTO_CLAUSE:
        assert word in text, word
    th, en = text.split(booth_module.NOTICE_SPLIT)
    assert "ส่งตรงถึงตู้นี้ผ่าน Wi-Fi ของเราเอง" in th and "ไม่เก็บภาพไว้" in th
    assert "over our own Wi-Fi" in en and "keeps no pictures" in en
    # The old sentence ("stays on our own machines ... not sent anywhere") is kept, and says where the phone's
    # pictures go -- in the same bullet, so nobody reads one without the other.
    stays = [line for line in en.splitlines() if "Your face data" in line and "stays on our own machines" in line]
    assert len(stays) == 1 and "phone" in stays[0]
    stays_th = [line for line in th.splitlines() if "ข้อมูลใบหน้า" in line and "อยู่ในเครื่องของเราเท่านั้น" in line]
    assert len(stays_th) == 1 and "โทรศัพท์" in stays_th[0]


# ---- pairing ---------------------------------------------------------------------------------------------------

def test_a_code_pairs_one_phone_once_and_only_its_hash_is_kept(store):
    clock = Clock()
    p = Pairing(store, clock)
    code = p.new_code()
    assert len(code) == booth_phone.CODE_LEN and set(code) <= set(booth_phone.CODE_ALPHABET)
    device, token, replaced = p.redeem(code.lower(), "Mozilla/5.0 (Linux; Android 15)")
    assert p.device_for(token) == device and replaced is None
    raw = (store / "screen" / "phone-pairing.json").read_text(encoding="utf-8")
    assert token not in raw and code not in raw
    assert json.loads(raw)["devices"][0]["label"] == "Android"
    # Single use.
    with pytest.raises(booth_phone.Refused) as no:
        p.redeem(code)
    assert no.value.code == "bad_code"
    # The pairing outlives the booth program (a new Pairing on the same file = a restart).
    again = Pairing(store, clock)
    assert again.device_for(token) == device
    assert again.device_for(token[:-1] + ("A" if token[-1] != "A" else "B")) is None
    assert again.device_for("") is None and again.device_for(None) is None and again.device_for("x" * 500) is None


def test_no_code_and_a_wrong_code_get_one_answer(store):
    """Two answers told anybody on the Wi-Fi when a code was open (review 28 Nov)."""
    clock = Clock()
    p = Pairing(store, clock)
    answers = []
    for setup in (lambda: None, p.new_code, lambda: (p.new_code(), setattr(clock, "t", clock.t + booth_phone.CODE_S + 1))):
        setup()
        with pytest.raises(booth_phone.Refused) as r:
            p.redeem("WRONGWRONG", client="192.168.0.%d" % len(answers))
        answers.append((r.value.code, r.value.reason, r.value.status))
    assert len(set(answers)) == 1 and answers[0][0] == "bad_code"


def test_wrong_tries_lock_out_the_guesser_not_the_code(store):
    """Five wrong codes from anybody on the Wi-Fi used to end the code for the staff member holding the QR."""
    clock = Clock()
    p = Pairing(store, clock)
    code = p.new_code()
    for _ in range(booth_phone.CODE_TRIES):
        with pytest.raises(booth_phone.Refused):
            p.redeem("WRONGWRONG", client="192.168.0.66")
    # The guesser is refused even with the right code (it is not compared any more)...
    with pytest.raises(booth_phone.Refused):
        p.redeem(code, client="192.168.0.66")
    # ...and the staff member's phone, another address, still pairs with it.
    device, _token, _r = p.redeem(code, client="192.168.0.20")
    assert p.devices[0]["id"] == device
    # The guesser's count ages out.
    clock.t += booth_phone.TRY_WINDOW_S + 1
    code = p.new_code()
    assert p.redeem(code, client="192.168.0.66")[0]


def test_a_full_booth_replaces_the_phone_seen_least_recently_without_spending_a_code(store):
    """An iPhone's Safari forgets the token after 7 days unvisited; each re-pair added a row until the booth refused
    every phone ("too_many") -- after using up the code (review 28 Nov)."""
    clock = Clock()
    p = Pairing(store, clock)
    rows = []
    for _ in range(booth_phone.MAX_DEVICES):
        rows.append(p.redeem(p.new_code())[:2])
        clock.t += 1
    for device, _token in rows:
        p.touch(device)
        clock.t += 1
    p.touch(rows[0][0])                                   # the first phone is the one in use now
    device, token, replaced = p.redeem(p.new_code())
    assert replaced == rows[1][0]                         # the one seen least recently gives way
    assert len(p.devices) == booth_phone.MAX_DEVICES and p.device_for(token) == device
    assert p.device_for(rows[1][1]) is None and p.device_for(rows[0][1]) == rows[0][0]
    # Staff can still unpair one, or all.
    assert p.remove(rows[0][0]) == 1 and p.device_for(rows[0][1]) is None
    assert p.remove(None) == booth_phone.MAX_DEVICES - 1 and p.devices == []


# ---- the job: a phone acts only inside a scan the guest agreed to, the one it picked up --------------------------

def test_nothing_rings_before_the_guest_agrees_or_with_no_phone_online(store, judged):
    b = build(store)
    desk, clock = desk_for(b, store)
    b.start()
    assert desk.offer()["phone"] is False and desk.offer()["ok"] is False     # not agreed yet: nothing rings
    agreed(b)
    assert desk.offer() == {"ok": True, "phone": False, "why": "no_phone"}
    device, _token = paired(desk)
    desk.poll(device)
    clock.t += booth_phone.ONLINE_S + 1                  # its screen went off: not online any more
    assert desk.offer()["phone"] is False
    desk.poll(device)
    assert desk.offer()["phone"] is True
    assert desk.poll(device)["job"]["state"] == "ringing"


def test_a_phone_cannot_send_a_frame_it_was_not_handed(store, judged):
    b = agreed(build(store))
    desk, clock = desk_for(b, store)
    device, _ = paired(desk)
    other, _ = paired(desk)
    desk.poll(device)
    # No job at all.
    assert desk.frame(device, "nope", "look", jpeg(), 640)[0] == 409
    assert desk.take(device, "nope")[0] == 409
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    # Rung but not picked up: no frame yet.
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 409
    assert desk.take(device, job)[0] == 200
    # Picked up by one phone: the other sees nothing and can do nothing.
    assert desk.poll(other)["job"] is None
    assert desk.take(other, job)[0] == 409
    assert desk.frame(other, job, "look", jpeg(), 640)[0] == 409
    assert judged == []
    code, reply = desk.frame(device, job, "look", jpeg(), 640)
    assert code == 200 and reply["ok"] is True and judged == [("look", id(b.consented_scan()), 640)]


def test_a_frame_never_lands_in_the_next_guests_scan(store, judged):
    """The race the scan object guards: this guest cancels and the next one agrees while the phone is still sending."""
    b = agreed(build(store))
    desk, _ = desk_for(b, store)
    device, _ = paired(desk)
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    desk.take(device, job)
    first = b.consented_scan()
    b.cancel()
    agreed(b)                                            # the next guest, agreed on the booth
    assert b.consented_scan() is not first
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 409
    assert desk.frame(device, job, "capture", jpeg(), 640)[0] == 409
    assert judged == [] and b.consented_scan()._pending == []
    assert desk.state()["state"] == "gone"
    # And Booth.judge_for itself, asked with the old scan, refuses without looking.
    assert b.judge_for(first, "look", jpeg())["ok"] is False and judged == []


def test_the_phones_frames_are_judged_like_the_booths_own(store, judged):
    b = agreed(build(store))
    image = jpeg()
    mine = b.look(image, 640)
    theirs = b.judge_for(b.consented_scan(), "look", image, 640)
    assert mine == theirs
    assert judged[0] == judged[1]


def test_the_whole_scan_from_the_phone_then_the_name_on_the_booth(store, judged):
    b = agreed(build(store))
    desk, _ = desk_for(b, store)
    device, _ = paired(desk)
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    code, first = desk.take(device, job, "en")
    assert code == 200 and first["step"] == "front" and first["prompt"] and first["also"]["prompt"]
    for _ in range(len(enrollment.STEPS) + 2):
        code, shot = desk.frame(device, job, "capture", jpeg(), 640, "th")
        assert code == 200
        assert set(shot) <= set(booth_phone.PHONE_KEYS)
        if shot["step"] is None:
            break
    assert shot["step"] is None
    s = desk.state()
    assert s["state"] == "done" and s["step"] is None and all(step["done"] or step["skipped"] for step in s["steps"])
    # What the booth's screen reads: numbers and states, no prompt, nothing of a picture.
    assert not {"prompt", "also", "box", "image"} & set(s) and all(set(x) == {"key", "done", "skipped"} for x in s["steps"])
    # Done: the phone is no longer let in, the name is the booth's. Its poll says "done" (not "no job": a poll that
    # crossed the last capture's reply used to show "Scan stopped"), to that phone only, with nothing but the id.
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 409
    assert desk.poll(device)["job"] == {"id": job, "state": "done", "ring_s": None}
    other, _ = paired(desk)
    assert desk.poll(other)["job"] is None
    assert b.save("Anan")["ok"] is True
    assert desk.poll(device)["job"]["state"] == "done" and desk._job["scan"] is None   # saved: the scan is let go


def test_nobody_picks_up_the_phone_lets_go_or_stops_sending(store, judged):
    b = agreed(build(store))
    desk, clock = desk_for(b, store)
    device, _ = paired(desk)
    desk.poll(device)
    desk.offer()
    clock.t += booth_phone.RING_S + 1
    assert desk.state()["state"] == "expired" and desk.poll(device)["job"] is None
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    desk.take(device, job)
    desk.frame(device, job, "look", jpeg(), 640)
    clock.t += booth_phone.LOST_S + 1
    assert desk.state()["state"] == "lost"
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 409
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    desk.take(device, job)
    desk.release(device, job)
    assert desk.state()["state"] == "released" and desk.frame(device, job, "look", jpeg(), 640)[0] == 409
    # The booth's own "Use the booth camera".
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    desk.take(device, job)
    assert desk.cancel() == {"ok": True}
    assert desk.state()["state"] == "none" and desk.poll(device)["job"] is None
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 409


def _taken(store, clock=None):
    b = agreed(build(store))
    desk, clock = desk_for(b, store, clock)
    device, _ = paired(desk)
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    code, first = desk.take(device, job)
    assert code == 200
    return b, desk, clock, device, job, first


def test_picking_up_is_not_a_judged_frame(store, judged):
    """Review 28 Nov: the take reply said ok, and the phone showed "Hold still" in green before its camera opened."""
    _b, _desk, _clock, _device, _job, first = _taken(store)
    assert first["ok"] is False and "box" not in first


def test_frames_of_nothing_do_not_keep_the_guest(store, judged, monkeypatch):
    """Review 28 Nov: a phone left on a counter sending frames of nothing kept the guest's consent and face crops in
    memory for good, and the booth on its "staff will scan" screen."""
    b, desk, clock, device, job, _first = _taken(store)
    monkeypatch.setattr(enrollment.Session, "judge",
                        lambda self, frame, full_width=None: {"ok": False, "box": None, "yaw": 0.0, **self.state()})
    touched = b._touched
    for _ in range(5):
        clock.t += 4
        assert desk.frame(device, job, "look", jpeg(), 640)[0] == 200
    assert b._touched == touched                         # the booth's own 90 s are not moved by them
    assert "face_ago_ms" not in desk.state()             # nor the booth screen's
    clock.t += booth_phone.LOST_S
    assert desk.state()["state"] == "lost" and desk._job["scan"] is None
    # The booth's sweep lets the guest go 90 s after the last sign of them, as for the booth's own camera.
    b.sweep(now=touched + booth_module.IDLE_S + 1)
    assert b.consented_scan() is None


def test_frames_with_a_face_keep_it_but_never_past_the_booths_own_limit(store, judged):
    b, desk, clock, device, job, _first = _taken(store)
    assert booth_phone.JOB_MAX_S == booth_module.IDLE_S
    touched = b._touched
    clock.t += 2
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 200
    assert b._touched > touched and desk.state()["face_ago_ms"] == 0
    clock.t += 3
    assert desk.state()["face_ago_ms"] == 3000
    while clock.t - 1000.0 < booth_phone.JOB_MAX_S - 5:  # a face every 5 s: under LOST_S each time
        clock.t += 5
        assert desk.frame(device, job, "look", jpeg(), 640)[0] == 200
    clock.t += 6
    assert desk.state()["state"] == "lost"               # 90 s after the ring, whatever the phone sends
    assert desk.frame(device, job, "look", jpeg(), 640)[0] == 409


def test_a_capture_that_finishes_after_the_guest_left_keeps_nothing(store, judged, monkeypatch):
    """Review 28 Nov: the guest cancels WHILE the face model works on a capture (no lock is held over it): the crop
    used to be appended to the dropped scan, which the job then kept until the next guest."""
    b, desk, _clock, device, job, _first = _taken(store)
    scan = b.consented_scan()

    def capture(self, frame, full_width=None):
        b.cancel()                                       # the guest leaves mid-capture
        self._pending.append({"vec": np.ones(512, np.float32), "crop": np.zeros((4, 4, 3), np.uint8),
                              "step": "front", "width": 300, "side": 0})
        return {"ok": True, **self.state()}

    monkeypatch.setattr(enrollment.Session, "capture", capture)
    assert desk.frame(device, job, "capture", jpeg(), 640)[0] == 409
    assert scan._pending == []                           # the crop went with the guest
    assert desk.state()["state"] == "gone" and desk._job["scan"] is None


def test_an_unpaired_phone_lets_go_of_the_scan(store, judged):
    b = agreed(build(store))
    desk, _ = desk_for(b, store)
    device, token = paired(desk)
    desk.poll(device)
    desk.offer()
    job = desk.poll(device)["job"]["id"]
    desk.take(device, job)
    desk.pairing.remove(device)
    desk.drop_device(device)
    assert desk.state()["state"] == "released" and desk.pairing.device_for(token) is None


def test_a_phone_mode_that_is_off_never_rings(store, judged, monkeypatch):
    b = agreed(build(store))
    desk, _ = desk_for(b, store)
    device, _ = paired(desk)
    desk.poll(device)
    monkeypatch.delenv("BOOTH_PHONE")
    r = desk.offer()
    assert r["phone"] is False and "BOOTH_PHONE" in r["why"] and desk.poll(device)["job"] is None


# ---- the booth's CA and the leaf --------------------------------------------------------------------------------

@pytest.fixture
def ca(tmp_path):
    pytest.importorskip("cryptography", reason="cryptography not installed: the booth's CA is NOT checked")
    return tls.ensure_ca(tmp_path / "phone-tls"), tmp_path / "phone-tls"


def test_the_ca_is_name_constrained_to_private_addresses(ca):
    from cryptography import x509
    from cryptography.x509.oid import ExtendedKeyUsageOID

    (key, cert), folder = ca
    nc = cert.extensions.get_extension_for_class(x509.NameConstraints)
    assert nc.critical
    assert nc.value.excluded_subtrees is None
    ips = {str(n.value) for n in nc.value.permitted_subtrees if isinstance(n, x509.IPAddress)}
    assert ips == {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"}
    # Every other name type a phone checks gets the reserved "invalid" only, i.e. nothing (review 28 Nov: e-mail and
    # URI were left open, and OpenSSL 3.5 accepted leaves with them).
    for kind in (x509.DNSName, x509.RFC822Name, x509.UniformResourceIdentifier):
        assert {n.value for n in nc.value.permitted_subtrees if isinstance(n, kind)} == {"invalid"}, kind
    bc = cert.extensions.get_extension_for_class(x509.BasicConstraints)
    assert bc.critical and bc.value.ca and bc.value.path_length == 0
    ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    assert ku.key_cert_sign and not ku.digital_signature
    assert list(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) == [
        ExtendedKeyUsageOID.SERVER_AUTH]
    assert tls.ca_problem(key, cert) is None
    # Made once: the same CA again (a phone installs it once), its key in the folder only.
    assert tls.ensure_ca(folder)[1] == cert
    assert (folder / "ca-key.pem").read_bytes().startswith(b"-----BEGIN PRIVATE KEY-----")
    assert b"PRIVATE" not in tls.ca_der(cert)


def _test_ca(permitted, eku=True, path_length=0):
    """A CA of the test's own making (never the booth's): what somebody could put into the booth's folder."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "not the booth's")])
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    b = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(start + timedelta(days=900))
         .add_extension(x509.BasicConstraints(ca=True, path_length=path_length), critical=True)
         .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True))
    if permitted is not None:
        b = b.add_extension(x509.NameConstraints(permitted_subtrees=permitted, excluded_subtrees=None), critical=True)
    if eku:
        b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    return key, b.sign(key, hashes.SHA256())


def _leaf(ca_key, ca_cert, sans):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "x")]))
            .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(start + timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return key, cert


def _openssl_accepts(tmp_path, ca_cert, key, cert) -> bool:
    """A real TLS handshake on loopback, the client trusting `ca_cert` only (OpenSSL's chain check, name constraints
    included; the host name is not the point here, so not checked)."""
    import socket
    import threading

    from cryptography.hazmat.primitives import serialization

    d = tmp_path / ("h%d" % len(list(tmp_path.iterdir())))
    d.mkdir()
    (d / "ca.pem").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    (d / "leaf.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (d / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(str(d / "leaf.pem"), str(d / "key.pem"))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def answer():
        conn, _ = listener.accept()
        try:
            server_ctx.wrap_socket(conn, server_side=True).close()
        except OSError:
            conn.close()

    threading.Thread(target=answer, daemon=True).start()
    client_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client_ctx.check_hostname = False
    client_ctx.load_verify_locations(str(d / "ca.pem"))
    try:
        with socket.create_connection(listener.getsockname(), timeout=10) as raw, client_ctx.wrap_socket(raw):
            return True
    except ssl.SSLCertVerificationError:
        return False
    finally:
        listener.close()


def test_openssl_refuses_an_email_or_uri_name_under_the_booths_ca(ca, tmp_path):
    """OpenSSL (the phones' kind of verifier): an e-mail or a URI name beside a private address is refused under the
    booth's CA. The same leaves under the 27 Nov constraints (IP + DNS only) are accepted -- the case is real."""
    from cryptography import x509

    (key, cert), _folder = ca
    ip = x509.IPAddress(ipaddress.ip_address("192.168.0.5"))
    email = x509.RFC822Name("someone@bank.example")
    uri = x509.UniformResourceIdentifier("https://bank.example/")
    assert _openssl_accepts(tmp_path, cert, *_leaf(key, cert, [ip]))
    for extra in (email, uri, x509.DNSName("bank.example")):
        assert not _openssl_accepts(tmp_path, cert, *_leaf(key, cert, [ip, extra])), extra
    old_key, old = _test_ca([x509.IPAddress(n) for n in tls.PRIVATE_NETS] + [x509.DNSName("invalid")])
    assert _openssl_accepts(tmp_path, old, *_leaf(old_key, old, [ip, email]))


@pytest.mark.parametrize("what", ["unconstrained", "old constraints", "no eku", "path length 1", "key of another",
                                  "one file only", "garbage"])
def test_a_ca_in_the_folder_that_is_not_ours_is_never_served(tmp_path, store, what):
    """Review 28 Nov: ensure_ca took ANY key and certificate that matched each other -- a local account could put an
    unconstrained CA in the folder and the booth would hand it to every phone. Not served, and not made over either
    (the staff are told to delete the folder)."""
    pytest.importorskip("cryptography", reason="cryptography not installed: the CA check is NOT checked")
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    folder = store / "screen" / "phone-tls"
    folder.mkdir(parents=True)
    ip_only = [x509.IPAddress(n) for n in tls.PRIVATE_NETS]
    key, cert = {"unconstrained": lambda: _test_ca(None),
                 "old constraints": lambda: _test_ca(ip_only + [x509.DNSName("invalid")]),
                 "no eku": lambda: _test_ca(tls.permitted_subtrees(), eku=False),
                 "path length 1": lambda: _test_ca(tls.permitted_subtrees(), path_length=1)}.get(
        what, lambda: _test_ca(tls.permitted_subtrees()))()
    pem_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    if what == "key of another":
        other, _c = _test_ca(tls.permitted_subtrees())
        pem_key = other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption())
    if what != "one file only":
        (folder / "ca-key.pem").write_bytes(b"garbage" if what == "garbage" else pem_key)
    (folder / "ca.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    with pytest.raises(tls.CAProblem):
        tls.ensure_ca(folder)
    b = build(store)
    out = booth_phone.serve(b, folder=store / "screen", host="127.0.0.1", port=0, ca_port=0, ips=["127.0.0.1"])
    assert out["on"] is False and "ใบรับรองหลักของตู้" in out["why"] and booth_phone._SERVERS == []
    assert booth_phone.check_line(store / "screen")[0] is False
    assert {f.name: f.read_bytes() for f in folder.iterdir() if f.name in before} == before


@pytest.mark.skipif(sys.platform != "win32", reason="NOT CHECKED here: the Windows ACL of the CA's folder")
def test_the_cas_folder_is_this_account_and_system_only_on_windows(ca):
    """0o600 means nothing on Windows; the kit's folder inherits Users: read (review 28 Nov). After ensure_ca the
    folder and its key carry two entries -- this account and SYSTEM -- and inherit nothing."""
    import subprocess

    _pair, folder = ca
    me = tls._my_sid()
    for target in (folder, folder / "ca-key.pem"):
        acl = subprocess.run(["icacls", str(target)], capture_output=True).stdout.decode("mbcs", "replace")
        entries = [line.strip() for line in acl.replace(str(target), "", 1).splitlines()
                   if line.strip() and "processed" not in line]
        assert len(entries) == 2 and any(e.startswith("NT AUTHORITY\\SYSTEM:") for e in entries), acl
        assert not any(w in acl for w in ("BUILTIN\\Users", "Everyone", "Authenticated Users")), acl
        if target == folder:
            assert "(I)" not in acl, acl                                   # nothing inherited from above
    assert me and me.startswith("S-1-5-")


def test_the_leaf_names_this_pcs_addresses_only_and_lives_397_days(ca):
    from cryptography import x509
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    (key, cert), _folder = ca
    _lk, leaf = tls.mint_leaf(key, cert, ["192.168.0.5", "10.1.2.3"])
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert {str(ip) for ip in san.get_values_for_type(x509.IPAddress)} == {"192.168.0.5", "10.1.2.3"}
    assert san.get_values_for_type(x509.DNSName) == []
    # No common name: some verifiers check a CN as a DNS name against the CA's constraint, and refuse it.
    assert leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME) == []
    assert (leaf.not_valid_after_utc - leaf.not_valid_before_utc) <= timedelta(days=397)
    assert ExtendedKeyUsageOID.SERVER_AUTH in leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca


def test_a_phone_that_trusts_the_ca_trusts_it_for_nothing_on_the_internet(ca):
    """cryptography's own verifier (the WebPKI rules phones apply): the booth's leaf passes; a leaf the same CA signed
    for a public address, or for a DNS name, fails on the name constraint -- the reason a staff phone can carry this
    CA safely."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509 import verification as v

    (key, cert), _folder = ca
    store = v.Store([cert])

    def verify(leaf, name):
        return v.PolicyBuilder().store(store).build_server_verifier(name).verify(leaf, [])

    _k, good = tls.mint_leaf(key, cert, ["192.168.79.11"])
    assert verify(good, x509.IPAddress(ipaddress.ip_address("192.168.79.11")))
    _k, public = tls.mint_leaf(key, cert, ["8.8.8.8"])
    with pytest.raises(v.VerificationError):
        verify(public, x509.IPAddress(ipaddress.ip_address("8.8.8.8")))
    dkey = ec.generate_private_key(ec.SECP256R1())
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    bank = (x509.CertificateBuilder().subject_name(x509.Name([])).issuer_name(cert.subject)
            .public_key(dkey.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(start + timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("bank.example.com")]), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    with pytest.raises(v.VerificationError):
        verify(bank, x509.DNSName("bank.example.com"))


def test_lan_addresses_are_private_ipv4_only(monkeypatch):
    rows = [(2, 1, 6, "", (ip, 0)) for ip in ("127.0.0.1", "169.254.3.4", "8.8.8.8", "192.168.1.98", "10.0.0.7",
                                               "172.31.2.2", "172.32.0.1")]
    monkeypatch.setattr(tls.socket, "getaddrinfo", lambda *a, **k: rows)
    found = tls.lan_ipv4()                               # (+ this PC's own default-route address, if private)
    assert all(tls.is_private(ip) for ip in found) and len(found) == len(set(found))
    assert {"192.168.1.98", "10.0.0.7", "172.31.2.2"} <= set(found)
    assert not {"127.0.0.1", "169.254.3.4", "8.8.8.8", "172.32.0.1"} & set(found)


# ---- the listeners ---------------------------------------------------------------------------------------------

@pytest.fixture
def served(store, judged, monkeypatch):
    """Both listeners on loopback (loopback let in for the test only: CLIENT_NETS), a booth with a consented guest."""
    pytest.importorskip("cryptography", reason="cryptography not installed: the phone listeners are NOT checked")
    monkeypatch.setattr(booth_phone, "CLIENT_NETS", booth_phone.CLIENT_NETS + (ipaddress.ip_network("127.0.0.0/8"),))
    b = build(store)
    out = booth_phone.serve(b, folder=store / "screen", host="127.0.0.1", port=0, ca_port=0, ips=["127.0.0.1"])
    assert out["on"] is True, out
    yield b, booth_phone.DESK, out
    booth_phone.shutdown()


def _https(out, method, path, body=None, token=None, headers=None):
    port = int(out["url"].rsplit(":", 1)[1].strip("/"))
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ssl._create_unverified_context(), timeout=10)
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    try:
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if r.getheader("Content-Type", "").startswith("application/json") else raw), r
    finally:
        conn.close()


def test_the_phone_listener_pairs_and_refuses_without_a_token(served):
    b, desk, out = served
    status, page, r = _https(out, "GET", "/")
    assert status == 200 and b"emma-booth-phone" in page and b"Bearer" in page
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    assert _https(out, "GET", "/api/poll")[0] == 401
    assert _https(out, "POST", "/api/look", {"job": "x", "image": jpeg()})[0] == 401
    code = desk.pairing.new_code()
    status, doc, _ = _https(out, "POST", "/api/pair", {"code": code})
    assert status == 200 and doc["token"]
    assert _https(out, "GET", "/api/poll", token=doc["token"])[1] == {"ok": True, "job": None}
    # The code was single use.
    assert _https(out, "POST", "/api/pair", {"code": code})[0] == 403


def test_the_phone_listener_checks_its_host_its_origin_and_its_sizes(served):
    """The door's refusal ("forbidden") told from the pairing's ("bad_code"): a door that refused every Origin used
    to pass this, its same-origin case expecting a refusal anyway (review 28 Nov)."""
    _b, desk, out = served
    host = out["url"][len("https://"):].strip("/")
    status, doc, _ = _https(out, "GET", "/", headers={"Host": "evil.example:443"})
    assert status == 403 and doc["error"] == "forbidden"
    code = desk.pairing.new_code()
    status, doc, _ = _https(out, "POST", "/api/pair", {"code": code}, headers={"Origin": "https://evil.example"})
    assert status == 403 and doc["error"] == "forbidden" and desk.pairing.code_open() > 0     # the door: code untouched
    status, doc, _ = _https(out, "POST", "/api/pair", {"code": "WRONGWRONG"}, headers={"Origin": "https://" + host})
    assert status == 403 and doc["error"] == "bad_code"                    # through the door: the pairing's own answer
    status, doc, _ = _https(out, "POST", "/api/pair", {"code": code}, headers={"Origin": "https://" + host})
    assert status == 200 and doc["token"]                                  # same origin, the right code: paired
    # Refused on the length it declares, before a byte of it is read (the connection goes with the refusal).
    assert _declared(out, "/api/pair", booth_phone.MAX_SMALL_BODY + 1) == 413
    token = doc["token"]
    assert _declared(out, "/api/look", booth_phone.MAX_FRAME_BODY + 1, token) == 413
    assert _declared(out, "/api/take", booth_phone.MAX_SMALL_BODY + 1, token) == 413      # a frame's size is frames' only


def test_nothing_of_a_body_is_read_without_a_token(served, monkeypatch):
    """Review 28 Nov: a 4 MB body from anybody on the Wi-Fi was read and parsed, then answered 401."""
    _b, _desk, out = served
    read = []
    real = booth_phone.PhoneHandler._body
    monkeypatch.setattr(booth_phone.PhoneHandler, "_body", lambda self, n: (read.append(n), real(self, n))[1])
    started = time.monotonic()
    # 4 MB declared, nothing sent: answered on the header at once.
    assert _declared(out, "/api/look", booth_phone.MAX_FRAME_BODY) == 401
    assert _declared(out, "/api/capture", booth_phone.MAX_FRAME_BODY, token="x" * 43) == 401
    assert time.monotonic() - started < 3 and read == []
    # Pairing is the one route read before a token -- within its small limit.
    assert _declared(out, "/api/pair", booth_phone.MAX_SMALL_BODY + 1) == 413 and read == []


def _raw_tls(out):
    import socket

    port = int(out["url"].rsplit(":", 1)[1].strip("/"))
    raw = socket.create_connection(("127.0.0.1", port), timeout=10)
    return ssl._create_unverified_context().wrap_socket(raw), port


def test_a_body_that_trickles_in_is_dropped_at_its_deadline(served, monkeypatch):
    """A per-read timeout alone let a body that comes a byte at a time hold its connection for hours."""
    _b, desk, out = served
    monkeypatch.setattr(booth_phone, "BODY_S", 1.0)
    _d, token = paired(desk)
    sock, port = _raw_tls(out)
    try:
        sock.sendall(("POST /api/look HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\n"
                      "Content-Type: application/json\r\nContent-Length: 5000\r\n\r\n{" % (port, token)).encode())
        started, closed = time.monotonic(), False
        while time.monotonic() - started < 8:
            try:
                sock.sendall(b" ")
                sock.settimeout(0.3)
                if sock.recv(1) == b"":
                    closed = True
                    break
            except (TimeoutError, ssl.SSLWantReadError):
                continue
            except OSError:
                closed = True
                break
        assert closed and time.monotonic() - started < 5
    finally:
        sock.close()


def test_connections_are_capped_and_the_rest_turned_away_at_once(store, judged, monkeypatch):
    """200 slow connections from anybody on the Wi-Fi were 203 live threads (review 28 Nov): no cap of its own."""
    import socket

    pytest.importorskip("cryptography", reason="cryptography not installed: the phone listener is NOT checked")
    monkeypatch.setattr(booth_phone, "CLIENT_NETS", booth_phone.CLIENT_NETS + (ipaddress.ip_network("127.0.0.0/8"),))
    monkeypatch.setattr(booth_phone._Listener, "max_connections", 3)
    out = booth_phone.serve(build(store), folder=store / "screen", host="127.0.0.1", port=0, ca_port=0,
                            ips=["127.0.0.1"])
    port = int(out["url"].rsplit(":", 1)[1].strip("/"))
    held, extra = [], []
    try:
        base = threading.active_count()
        held = [socket.create_connection(("127.0.0.1", port), timeout=5) for _ in range(3)]   # never handshake
        deadline = time.monotonic() + 5
        while threading.active_count() < base + 3 and time.monotonic() < deadline:
            time.sleep(0.05)
        busy = threading.active_count()
        for _ in range(20):
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            extra.append(s)
            try:
                assert s.recv(1) == b""                  # closed at once, unanswered: no thread spent on it
            except ConnectionResetError:
                pass
        assert threading.active_count() <= busy + 1
        for s in held:
            s.close()
        deadline = time.monotonic() + 5
        status = None
        while time.monotonic() < deadline:          # the slots come back once the held ones are gone
            try:
                status = _https(out, "GET", "/")[0]
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.1)
        assert status == 200
    finally:
        for s in held + extra:
            s.close()
        booth_phone.shutdown()


def test_the_certificate_listener_says_503_when_full(store, judged, monkeypatch):
    import socket

    pytest.importorskip("cryptography", reason="cryptography not installed: the certificate listener is NOT checked")
    monkeypatch.setattr(booth_phone, "CLIENT_NETS", booth_phone.CLIENT_NETS + (ipaddress.ip_network("127.0.0.0/8"),))
    monkeypatch.setattr(booth_phone._Listener, "max_connections", 1)
    out = booth_phone.serve(build(store), folder=store / "screen", host="127.0.0.1", port=0, ca_port=0,
                            ips=["127.0.0.1"])
    port = int(out["install_url"].rsplit(":", 1)[1].strip("/"))
    try:
        held = socket.create_connection(("127.0.0.1", port), timeout=5)          # sends nothing: holds the one slot
        time.sleep(0.3)
        other = socket.create_connection(("127.0.0.1", port), timeout=5)
        assert other.recv(64).startswith(b"HTTP/1.1 503")
        held.close()
        other.close()
    finally:
        booth_phone.shutdown()


def _declared(out, path, length, token=None) -> int:
    port = int(out["url"].rsplit(":", 1)[1].strip("/"))
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ssl._create_unverified_context(), timeout=10)
    try:
        conn.putrequest("POST", path)
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(length))
        if token:
            conn.putheader("Authorization", "Bearer " + token)
        conn.endheaders()
        return conn.getresponse().status
    finally:
        conn.close()


def test_a_client_off_the_private_network_is_not_answered(served, monkeypatch):
    _b, _desk, out = served
    monkeypatch.setattr(booth_phone, "CLIENT_NETS", tls.PRIVATE_NETS)      # loopback is not the venue's network
    with pytest.raises((ConnectionError, ssl.SSLError, OSError, http.client.HTTPException)):
        _https(out, "GET", "/")


def test_a_phone_that_does_not_trust_the_booth_yet_is_told_to_the_staff(served):
    """The one failure a phone cannot report (its page never loads): its browser refuses the booth's certificate.
    The staff panel says so ("install QR 1")."""
    _b, desk, out = served
    port = int(out["url"].rsplit(":", 1)[1].strip("/"))
    strict = ssl.create_default_context()                 # the system's CAs only: the booth's CA not installed
    strict.check_hostname = False
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=strict, timeout=10)
    with pytest.raises(ssl.SSLError):
        conn.request("GET", "/")
    conn.close()
    # The server's side of that handshake ends in its own thread: an alert ("unknown ca") or, on Windows about a third
    # of the time, a reset (review 28 Nov: that case was missed, and this test failed 2 runs in 5). Both count.
    deadline = time.monotonic() + 5
    while desk.tls_refused_at is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert desk.tls_refused_at is not None and desk.state()["tls_refused_s"] is not None


@pytest.mark.parametrize("exc,counted", [
    (ssl.SSLError(1, "[SSL: TLSV1_ALERT_UNKNOWN_CA] tlsv1 alert unknown ca"), True),
    (ssl.SSLError(1, "[SSL: SSLV3_ALERT_CERTIFICATE_UNKNOWN] sslv3 alert certificate unknown"), True),
    (ConnectionResetError(10054, "An existing connection was forcibly closed"), True),   # Windows, ~1 in 3
    (ConnectionAbortedError(10053, "aborted"), True),
    (ssl.SSLEOFError(8, "EOF occurred in violation of protocol"), False),            # a port scan, not a phone
    (TimeoutError("timed out"), False),
])
def test_a_refused_handshake_is_counted_however_windows_reports_it(monkeypatch, exc, counted):
    """The flaky half of the test above, made deterministic: each way the handshake can end, fed to the handler."""
    import socketserver

    class Request:
        def settimeout(self, _s):
            pass

        def do_handshake(self):
            raise exc

    class Server:
        desk = booth_phone.Desk(None, None, clock=lambda: 42.0)

    monkeypatch.setattr(socketserver.StreamRequestHandler, "setup", lambda self: None)
    h = booth_phone.PhoneHandler.__new__(booth_phone.PhoneHandler)
    h.request, h.server = Request(), Server()
    with pytest.raises(type(exc)):
        h.setup()
    assert (Server.desk.tls_refused_at == 42.0) is counted


def test_a_scan_through_the_listener_lands_in_the_guests_scan(served):
    b, desk, out = served
    agreed(b)
    _d, token = paired(desk)
    _https(out, "GET", "/api/poll", token=token)
    assert desk.offer()["phone"] is True
    job = _https(out, "GET", "/api/poll", token=token)[1]["job"]
    assert job["state"] == "ringing"
    status, first, _ = _https(out, "POST", "/api/take", {"job": job["id"], "lang": "en"}, token=token)
    assert status == 200 and first["step"] == "front"
    status, look, _ = _https(out, "POST", "/api/look", {"job": job["id"], "image": jpeg(), "fullWidth": 720},
                             token=token)
    assert status == 200 and look["ok"] is True and set(look) <= set(booth_phone.PHONE_KEYS)


def test_the_certificate_listener_serves_the_ca_and_nothing_else(served):
    from cryptography import x509

    _b, desk, out = served
    port = int(out["install_url"].rsplit(":", 1)[1].strip("/"))

    def get(path, method="GET"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(method, path)
            r = conn.getresponse()
            return r.status, r.read(), r
        finally:
            conn.close()

    status, der, r = get("/emma-booth-ca.crt")
    assert status == 200 and r.getheader("Content-Type") == "application/x-x509-ca-cert"
    cert = x509.load_der_x509_certificate(der)
    assert tls.fingerprint(cert) == out["fingerprint"]
    status, page, _ = get("/")
    assert status == 200 and out["fingerprint"].encode() in page and out["url"].encode() in page
    assert b"#pair=" not in page
    for path in ("/api/poll", "/status", "/phone/state", "/booth.html", "/emma-booth-ca.pem", "/../ca-key.pem"):
        assert get(path)[0] == 404, path
    assert get("/api/pair", "POST")[0] == 501
    # Built with nothing of the guest's side to serve: no desk, no booth, no pairing.
    server = next(s for s in booth_phone._SERVERS if isinstance(s, booth_phone.CertServer))
    assert not hasattr(server, "desk")


# ---- the booth's own door (booth_app's 127.0.0.1 routes) ---------------------------------------------------------

def _app():
    spec = importlib.util.spec_from_file_location("booth_app_phone_test", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _post(mod, path, doc):
    import io

    body = json.dumps(doc).encode("utf-8")
    h = mod.Handler.__new__(mod.Handler)
    h.headers = {"Host": "127.0.0.1:8771", "Content-Length": str(len(body)), "Origin": "http://127.0.0.1:8771"}
    h.rfile, h.wfile, h.path = io.BytesIO(body), io.BytesIO(), path
    sent = []
    h.send_response = lambda code, *a: sent.append(code)
    h.send_header = lambda *a: None
    h.end_headers = lambda: None
    h.send_error = lambda code, *a: sent.append(code)
    h.do_POST()
    raw = h.wfile.getvalue()
    return sent[0], (json.loads(raw) if raw else None)


def test_pairing_codes_are_behind_the_pin_on_the_booths_own_door(served, monkeypatch):
    b, desk, out = served
    mod = _app()
    monkeypatch.setattr(mod, "BOOTH", b)
    status, r = _post(mod, "/phone/pair-code", {"pin": "0000"})
    assert status == 403 and desk.pairing.code_open() == 0
    face_scan.reset()
    status, r = _post(mod, "/phone/pair-code", {"pin": "4321"})
    assert status == 200 and r["url"].startswith(out["url"] + "#pair=") and r["qr"].startswith("<svg")
    assert r["fingerprint"] == out["fingerprint"] and desk.pairing.code_open() > 0
    status, r = _post(mod, "/phone/state", {})
    assert status == 200 and r["on"] is True and r["state"] == "none"
    assert _post(mod, "/phone/unpair", {"pin": "0000", "id": "all"})[0] == 403


def test_phone_mode_off_leaves_the_booth_as_it_was(store, judged, monkeypatch):
    monkeypatch.delenv("BOOTH_PHONE")
    b = agreed(build(store))
    out = booth_phone.serve(b, folder=store / "screen", host="127.0.0.1", port=0, ca_port=0, ips=["127.0.0.1"])
    assert out["on"] is False and "BOOTH_PHONE" in out["why"] and booth_phone._SERVERS == []
    assert not (store / "screen" / "phone-tls").exists()                 # no CA made, no port opened
    mod = _app()
    monkeypatch.setattr(mod, "BOOTH", b)
    status, r = _post(mod, "/phone/offer", {})
    assert status == 200 and r["phone"] is False


def test_check_says_off_and_why_or_on_with_the_fingerprint(store, monkeypatch):
    monkeypatch.delenv("BOOTH_PHONE")
    ok, text = booth_phone.check_line(store / "screen")
    assert ok is None and "ปิด" in text and "BOOTH_PHONE" in text
    pytest.importorskip("cryptography", reason="cryptography not installed: the on row is NOT checked")
    monkeypatch.setenv("BOOTH_PHONE", "on")
    monkeypatch.setattr(tls, "lan_ipv4", lambda: ["192.168.0.20"])
    ok, text = booth_phone.check_line(store / "screen")
    _key, cert = tls.ensure_ca(store / "screen" / "phone-tls")
    assert ok is True and "https://192.168.0.20:8772/" in text and "http://192.168.0.20:8773/" in text
    assert tls.fingerprint(cert) in text and "Firewall" in text
    monkeypatch.setattr(tls, "lan_ipv4", lambda: [])
    assert booth_phone.check_line(store / "screen")[0] is False


def test_check_scan_booth_has_the_phone_row(store, monkeypatch, capsys):
    mod = _app()
    monkeypatch.setattr(mod, "SCREEN_PROFILE", store / "screen")
    monkeypatch.setattr(mod, "_link", lambda: (None, "no robot in this test"))
    monkeypatch.delenv("BOOTH_CONSENT_UNTIL", raising=False)
    monkeypatch.delenv("BOOTH_PHONE")
    mod.check()
    rows = [line for line in capsys.readouterr().out.splitlines() if "สแกนด้วยโทรศัพท์ทีมงาน" in line]
    assert len(rows) == 1 and rows[0].startswith("[ -- ]") and "BOOTH_PHONE" in rows[0]


# ---- the kit: what an update may write, what the booth needs -------------------------------------------------------

def test_the_kit_carries_the_phone_and_an_update_never_writes_its_keys():
    spec = importlib.util.spec_from_file_location("pack_phone_test", ROOT / "scripts" / "pack_scan_booth.py")
    pack = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pack)
    assert "cryptography" in pack.ROOTS
    source = (ROOT / "scripts" / "pack_scan_booth.py").read_text(encoding="utf-8")
    assert '"client/booth-phone.html"' in source and '"client/booth-phone-cert.html"' in source
    spec = importlib.util.spec_from_file_location("update_phone_test", ROOT / "scripts" / "booth_update.py")
    upd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upd)
    for rel in ("data/booth-screen/phone-tls/ca-key.pem", "data/booth-screen/phone-tls/ca.pem",
                "data/booth-screen/phone-pairing.json"):
        assert not upd.is_managed(rel), rel
    for rel in ("app/booth_phone.py", "app/booth_phone_tls.py", "app/booth_qr.py", "client/booth-phone.html"):
        assert upd.is_managed(rel), rel


# ---- the QR the staff panel draws ------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["https://192.168.0.5:8772/#pair=ABCDEFGHJK", "http://192.168.79.11:8773/", "x",
                                  "https://10.0.0.1:8772/" + "a" * 60, "https://172.16.0.1:8772/" + "b" * 260,
                                  "สวัสดี Emma"])
def test_the_qr_reads_back(text):
    """OpenCV's own decoder reads every code back: versions 1 to 13 here (the version block from 7, the 16-bit count
    from 10) -- the tables are the standard's, not a near miss a phone would refuse."""
    rows = booth_qr.matrix(text)
    n = len(rows) + 8
    img = np.full((n, n), 255, np.uint8)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                img[y + 4, x + 4] = 0
    img = cv2.resize(img, (n * 8, n * 8), interpolation=cv2.INTER_NEAREST)
    value, _pts, _ = cv2.QRCodeDetector().detectAndDecode(img)
    assert value == text
    svg = booth_qr.svg(text)
    assert svg.startswith("<svg") and "<script" not in svg


# ---- owner 28 Nov: the voice out of the phone, the guest's language, the round trip --------------------------------

def test_the_phone_gets_only_the_booths_own_rendered_lines(served, monkeypatch, tmp_path):
    """POST /api/voice: a line the booth itself says (voice.opening_lines) and already rendered on this PC -- never a
    sentence of the phone's choosing, never a render (a paired phone must not make the booth pay for TTS)."""
    from app import voice

    _b, desk, out = served
    device, token = paired(desk)
    clip = tmp_path / "front.wav"
    clip.write_bytes(b"RIFF....WAVEfake")
    line = enrollment.STEPS[0]["prompt"]
    rendered = []
    # a cache that even holds a stray sentence: the booth's own lines are the only ones the phone gets
    monkeypatch.setattr(voice, "cached", lambda text: clip if text in (line, "พูดอะไรก็ได้") else None)
    monkeypatch.setattr(voice, "clip", lambda *a, **k: rendered.append(a) or None)
    assert _https(out, "POST", "/api/voice", {"text": line})[0] == 401
    status, body, r = _https(out, "POST", "/api/voice", {"text": line}, token=token)
    assert status == 200 and body == b"RIFF....WAVEfake" and r.getheader("Content-Type") == "audio/wav"
    assert _https(out, "POST", "/api/voice", {"text": "พูดอะไรก็ได้"}, token=token)[0] == 404
    assert _https(out, "POST", "/api/voice", {"text": enrollment.STEPS[1]["prompt"]}, token=token)[0] == 404
    assert rendered == []


def test_the_phone_is_told_the_guests_language_and_sends_its_round_trip(served, monkeypatch):
    b, desk, out = served
    seen = []
    real = b.judge_for
    monkeypatch.setattr(b, "judge_for", lambda *a, **k: seen.append(k.get("net_ms")) or real(*a, **k))
    agreed(b)
    b.lang = "en"                                                        # the guest reads the booth in English
    _d, token = paired(desk)
    _https(out, "GET", "/api/poll", token=token)
    assert desk.offer()["phone"] is True
    job = _https(out, "GET", "/api/poll", token=token)[1]["job"]["id"]
    status, doc, _ = _https(out, "POST", "/api/take", {"job": job, "lang": "th"}, token=token)
    assert status == 200 and doc["guest_lang"] == "en"
    status, doc, _ = _https(out, "POST", "/api/look", {"job": job, "image": jpeg(), "fullWidth": 640, "net": 321},
                            token=token)
    assert status == 200 and doc["guest_lang"] == "en" and seen[-1] == 321
    _https(out, "POST", "/api/look", {"job": job, "image": jpeg(), "fullWidth": 640, "net": "x"}, token=token)
    assert seen[-1] is None
