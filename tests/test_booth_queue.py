"""The scan booth's queue for the staff phones (owner, 29-30 Nov 2026: "พอคนกดแสกนหน้า ก็ให้ตู้กลับไปหน้าแรกแล้วเริ่มอีกคนได้
เลย ... พอมี 2 เครื่องหนึ่งกด ก็แสกน แสกนเสร็จก็ขึ้น qr ในมือถือเลย"): the gate (off unless the switch, the phone and the v4
notice say so), the pass link (the check-in site's own pass page only), the queue (FIFO, one guest per phone, put back,
drop, the limits), the per-guest scans, the nickname on the phone with the booth's own save (robot, archive, consent),
and the pass QR only after the save. The pages: test_booth_queue_page.py.
"""
from __future__ import annotations

import io
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from app import booth as booth_module, booth_photos, booth_phone, booth_queue, consent, enrollment, guests
from app.booth import Booth
from app.config import settings
from tests.test_booth_phone import (PHONE_NOTICE, Clock, _app, _https, _post, jpeg, judged, notice,  # noqa: F401
                                    paired, store)

ROOT = Path(__file__).resolve().parent.parent
V4 = "event-guest-v4"
CHECKIN = "https://checkin.example.test/kiosk"
#: An approved-looking v4 for the tests: the phone clause (v2's) and the queue clause, in both languages.
V4_NOTICE = ("ข้อความของเจ้าของ\nสแกนด้วยโทรศัพท์ของเจ้าหน้าที่\n• โทรศัพท์แสดงชื่อที่คุณลงทะเบียนไว้\n———— English ————\n"
             "Scanning with a staff member's phone\n• The phone shows the name you registered\n")


def pass_for(token: str) -> str:
    return "https://checkin.example.test/pass.html#t=" + token


class FakeLink:
    """The robot: answers what the test says, keeps what it was sent."""

    def __init__(self, status=200, body=None):
        self.status, self.body = status, body or {"ok": True}
        self.sent: list[tuple[str, dict]] = []

    def post(self, path, doc, timeout=1.0):
        self.sent.append((path, doc))
        return self.status, self.body


@pytest.fixture
def on(store, monkeypatch):
    """v4 in use (approved-looking), BOOTH_PHONE and BOOTH_PHONE_QUEUE on, check-in's address known."""
    folder = store / "policies"
    (folder / ("%s.txt" % V4)).write_text(V4_NOTICE, encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", V4)
    monkeypatch.setenv("BOOTH_PHONE_QUEUE", "on")
    monkeypatch.delenv("BOOTH_PASS_ORIGIN", raising=False)
    monkeypatch.delenv("BOOTH_RETURN_URL", raising=False)
    return folder


def make(store, link=None, archive=None) -> Booth:
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    return Booth(store / "booth", until=until, link=link, back=CHECKIN, archive=archive)


def desk_for(b: Booth, store, clock=None):
    clock = clock or Clock()
    pairing = booth_phone.Pairing(store / "screen" / "phone-pairing.json", clock=clock)
    return booth_phone.Desk(b, pairing, clock=clock), clock


def arrive(b: Booth, name: str, link: str | None) -> Booth:
    """Check-in hands a guest over (name and pass link in the form body), their page claims them, they agree."""
    b.hand_over(name, link)
    assert b.claim_hand_over() == name
    assert b.start()["ok"] and b.answer(True)["ok"]
    return b


def online(desk, *devices):
    for d in devices:
        desk.poll(d)


def scan_all(desk, device, gid):
    """Every pose from this phone (the `judged` stand-in: each capture takes the step asked for)."""
    for _ in range(len(enrollment.STEPS) + 2):
        code, shot = desk.queue.frame(device, gid, "capture", jpeg(), 640)
        assert code == 200, shot
        if shot["step"] is None:
            return shot
    raise AssertionError("the scan did not finish")


# ---- off = today's booth ---------------------------------------------------------------------------------------

def test_switch_off_every_answer_is_todays(store, judged, monkeypatch):
    """BOOTH_PHONE_QUEUE off (the default): the offer rings a phone as today, the poll and the panel's state carry no
    new key, the queue's routes are 404, and the hand-over door keeps no pass link at all."""
    monkeypatch.delenv("BOOTH_PHONE_QUEUE", raising=False)
    b = arrive(make(store), "Anan Wongsa", pass_for("tok12345678"))
    assert b._guest == {"name": "Anan Wongsa", "pass": pass_for("tok12345678")}   # the booth's own method keeps it
    desk, _ = desk_for(b, store)
    device, _ = paired(desk)
    assert desk.poll(device) == {"ok": True, "job": None}
    assert desk.offer() == {"ok": True, "phone": True, "ring_s": booth_phone.RING_S}
    assert set(desk.poll(device)) == {"ok", "job"} and "queue" not in desk.state()
    assert b.consented_scan() is not None                                   # the guest is still the booth's
    assert desk.queue.handle(device, "take", {}, "th") == (404, {"ok": False, "error": "queue_off"})
    # The door: a pass in the form is not even held while the queue is off.
    mod = _app()
    monkeypatch.setattr(mod, "BOOTH", b)
    _door(mod, "guest=Anan+Wongsa&pass=" + pass_for("tok12345678").replace("#", "%23"))
    assert b.claim_hand_over() == "Anan Wongsa" and b._arrival[1] is None


def _door(mod, form: str) -> list:
    class Req:
        def __init__(self, body):
            self.headers = {"Host": "127.0.0.1:8771"}
            self.rfile = io.BytesIO(body)
            self.sent = []

        def send_error(self, code):
            self.sent.append(code)

        def send_response(self, code):
            self.sent.append(code)

        def send_header(self, k, v):
            self.sent.append((k, v))

        def end_headers(self):
            pass

    body = form.encode()
    r = Req(body)
    mod.Handler._hand_over(r, len(body))
    return r.sent


def test_the_door_holds_the_pass_link_only_while_the_queue_is_on(store, on, monkeypatch):
    mod = _app()
    b = make(store)
    monkeypatch.setattr(mod, "BOOTH", b)
    sent = _door(mod, "guest=Anan+Wongsa&pass=" + pass_for("tok12345678").replace("#", "%23"))
    assert sent[0] == 303 and ("Location", "/#handoff") in sent           # the link stays out of every URL
    assert b.claim_hand_over() == "Anan Wongsa" and b._arrival[1] == pass_for("tok12345678")
    assert b.start()["ok"] and b._guest["pass"] == pass_for("tok12345678") and b._arrival is None
    b.cancel()
    assert b._guest is None                                              # gone with the guest's scan


@pytest.mark.parametrize("change,why", [
    (lambda mp, folder: mp.delenv("BOOTH_PHONE_QUEUE"), "BOOTH_PHONE_QUEUE"),
    (lambda mp, folder: mp.setattr(consent, "EVENT_GUEST", "event-guest-v3")
     or (folder / "event-guest-v3.txt").write_text(V4_NOTICE, encoding="utf-8"), "event-guest-v3"),
    (lambda mp, folder: (folder / "event-guest-v4.txt").write_text(booth_phone.DRAFT_MARK + "\n" + V4_NOTICE,
                                                                  encoding="utf-8"), "ร่าง"),
    (lambda mp, folder: (folder / "event-guest-v4.txt").write_text(V4_NOTICE.split("———— English")[0] + "\n"
                                                                  "Scanning with a staff member's phone\n",
                                                                  encoding="utf-8"), "แสดงชื่อและบัตร"),
    (lambda mp, folder: mp.delenv("BOOTH_PHONE"), "โทรศัพท์ทีมงานยังไม่เปิด"),
])
def test_off_unless_the_switch_the_phone_and_the_v4_words_say_so(store, on, monkeypatch, change, why):
    assert booth_queue.why_off(CHECKIN) is None
    change(monkeypatch, on)
    assert why in booth_queue.why_off(CHECKIN)


def test_off_without_an_address_for_the_check_in_site(store, on, monkeypatch):
    assert "BOOTH_RETURN_URL" in booth_queue.why_off(None)
    assert booth_queue.why_off(CHECKIN) is None
    monkeypatch.setenv("BOOTH_RETURN_URL", "http://checkin.example.test/kiosk")      # plain http: not a way back
    assert booth_queue.why_off(None) is not None
    monkeypatch.setenv("BOOTH_PASS_ORIGIN", "https://passes.example.test")
    assert booth_queue.why_off(None) is None
    assert booth_queue.check_line(None)[0] is True and "https://passes.example.test" in booth_queue.check_line(None)[1]
    monkeypatch.delenv("BOOTH_PHONE_QUEUE")
    ok, text = booth_queue.check_line(None)
    assert ok is None and "ปิด" in text and "สแกนด้วยโทรศัพท์ทีมงาน" not in text   # its own row, not the phone's


# ---- the pass link: the check-in site's own pass page, nothing else -------------------------------------------------

@pytest.mark.parametrize("link,ok", [
    (pass_for("ab12cd34ef56"), True),
    ("https://CHECKIN.example.test/pass.html#t=ab12cd34ef56", True),
    ("https://checkin.example.test/site/pass.html#t=ab%2Bcd34ef56", True),
    ("https://evil.example/pass.html#t=ab12cd34ef56", False),
    ("http://checkin.example.test/pass.html#t=ab12cd34ef56", False),
    ("https://checkin.example.test:8443/pass.html#t=ab12cd34ef56", False),
    ("https://checkin.example.test@evil.example/pass.html#t=ab12cd34ef56", False),
    ("https://x@checkin.example.test/pass.html#t=ab12cd34ef56", False),
    ("https://checkin.example.test\\@evil.example/pass.html#t=ab12cd34ef56", False),
    ("https://checkin.example.test/pass.html?next=https://evil.example#t=ab12cd34ef56", False),
    ("https://checkin.example.test/kiosk.html#t=ab12cd34ef56", False),
    ("https://checkin.example.test/pass.html", False),
    ("https://checkin.example.test/pass.html#t=short", False),
    ("https://checkin.example.test/pass.html#t=ab12cd34ef56&x=javascript:1", False),
    ("https://checkin.example.test/pass.html#t=ab12 cd34ef56", False),
    ("https://checkin.example.test/pass.html#t=ab12cd34ef5ก", False),
    ("javascript:alert(1)//https://checkin.example.test/pass.html#t=ab12cd34ef56", False),
    ("https://checkin.example.test/pass.html#t=" + "a" * 600, False),
    (None, False), (12, False), ("", False),
])
def test_only_a_pass_on_the_check_in_site_is_ever_shown(link, ok, monkeypatch):
    monkeypatch.delenv("BOOTH_PASS_ORIGIN", raising=False)
    monkeypatch.delenv("BOOTH_RETURN_URL", raising=False)
    got = booth_queue.pass_ok(link, CHECKIN)
    assert (got is not None) is ok and (got == link or got is None)
    assert booth_queue.pass_ok(link, None) is None                      # no check-in address = no pass at all


# ---- per guest: a phone online and a pass from check-in, else today's road ------------------------------------------

def test_no_phone_online_is_todays_booth(store, on, judged):
    b = arrive(make(store), "Anan Wongsa", pass_for("tok12345678"))
    desk, _ = desk_for(b, store)
    assert desk.offer() == {"ok": True, "phone": False, "why": "no_phone"}
    assert b.consented_scan() is not None and b._guest["pass"]                # still the booth's, name step and all
    assert desk.queue.summary()["waiting"] == 0


@pytest.mark.parametrize("link", [None, "https://evil.example/pass.html#t=tok12345678"])
def test_a_guest_without_a_pass_this_booth_takes_rings_a_phone_as_today(store, on, judged, link):
    b = arrive(make(store), "Anan Wongsa", link)
    desk, _ = desk_for(b, store)
    device, _ = paired(desk)
    online(desk, device)
    assert desk.offer() == {"ok": True, "phone": True, "ring_s": booth_phone.RING_S}
    assert desk.poll(device)["job"]["state"] == "ringing" and desk.queue.summary()["waiting"] == 0


def test_a_booth_with_no_check_in_to_go_back_to_never_queues(store, on, judged, monkeypatch):
    # The passes' site given on its own (BOOTH_PASS_ORIGIN): the queue is on, but this booth has no check-in page to
    # send its screen back to -- the guest would stand at a "go to the staff" screen with nowhere to go.
    monkeypatch.setenv("BOOTH_PASS_ORIGIN", "https://checkin.example.test")
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    b = arrive(Booth(store / "booth", until=until, link=None, back=None), "Anan Wongsa", pass_for("tok12345678"))
    desk, _ = desk_for(b, store)
    device, _ = paired(desk)
    online(desk, device)
    assert desk.offer()["ring_s"] == booth_phone.RING_S                       # BOOTH_RETURN_URL unset: today's ring


# ---- the queue -----------------------------------------------------------------------------------------------------

def _queue(store, names, clock=None, link=None, archive=None):
    b = make(store, link=link, archive=archive)
    desk, clock = desk_for(b, store, clock)
    phones = [paired(desk) for _ in range(3)]
    online(desk, *(d for d, _ in phones))
    ids = []
    for i, name in enumerate(names):
        arrive(b, name, pass_for("tok%08d" % i))
        r = desk.offer()
        assert r["queued"] is True and r["phone"] is True and r["waiting"] == i + 1, r
        assert b.consented_scan() is None and b._guest is None              # the booth is free for the next guest
        ids.append(r["guest"])
    return b, desk, clock, [d for d, _ in phones], ids


def test_guests_wait_in_the_order_they_agreed_and_two_phones_take_two_guests(store, on, judged):
    b, desk, _, (p1, p2, p3), ids = _queue(store, ["Guest One", "Guest Two", "Guest Three"])
    assert desk.poll(p1)["queue"] == {"waiting": 3} and desk.poll(p1)["mine"] is None
    code, one = desk.queue.take(p1, "th")
    code2, two = desk.queue.take(p2, "th")
    assert code == code2 == 200
    assert (one["guest"]["id"], one["guest"]["name"]) == (ids[0], "Guest One")
    assert (two["guest"]["id"], two["guest"]["name"]) == (ids[1], "Guest Two")
    # A phone that holds a guest gets that one back (a reloaded page), never a second.
    assert desk.queue.take(p1, "th")[1]["guest"]["id"] == ids[0]
    assert desk.poll(p1)["mine"] == {"id": ids[0], "state": "taken"} and desk.poll(p3)["queue"] == {"waiting": 1}
    # A resume never takes the next guest: a page with nothing in hand gets nothing.
    assert desk.queue.take(p3, "th", resume=True) == (409, {"ok": False, "error": "no_guest"})
    assert desk.queue.take(p3, "th")[1]["guest"]["name"] == "Guest Three"
    assert desk.queue.take(paired(desk)[0], "th") == (409, {"ok": False, "error": "empty"})
    # What a phone sees: the registered name of ITS guest, the scan's words -- no link, no consent, no other name.
    text = json.dumps(one, ensure_ascii=False)
    assert "pass.html" not in text and "tok" not in text and "Guest Two" not in text and "consent" not in text
    assert set(one) <= set(booth_phone.PHONE_KEYS) | {"guest"} and set(one["guest"]) == {"id", "name", "state"}


def test_two_phones_at_the_same_instant_never_get_the_same_guest(store, on, judged):
    b, desk, _, _, ids = _queue(store, ["G%d" % i for i in range(8)])
    devices = [paired(desk)[0] for _ in range(12)]
    got, start = [], threading.Barrier(len(devices))

    def take(d):
        start.wait()
        code, view = desk.queue.take(d, "th")
        got.append(view["guest"]["id"] if code == 200 else None)

    threads = [threading.Thread(target=take, args=(d,)) for d in devices]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    taken = [g for g in got if g]
    assert sorted(taken) == sorted(ids) and len(set(taken)) == len(taken) == 8 and got.count(None) == 4


def test_not_them_puts_the_guest_back_first_with_their_poses_gone(store, on, judged):
    b, desk, _, (p1, p2, _p3), ids = _queue(store, ["Guest One", "Guest Two"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    for _ in range(2):
        assert desk.queue.frame(p1, gid, "capture", jpeg(), 640)[0] == 200
    scan = desk.queue._held(p1)["scan"]
    assert scan.pending_count == 2
    assert desk.queue.put_back(p1, gid) == (200, {"ok": True})
    assert scan.pending_count == 0 and desk.poll(p1)["mine"] is None          # the crops left memory
    assert desk.queue.frame(p1, gid, "look", jpeg(), 640)[0] == 409           # this phone has let them go
    # Back at the FRONT: the next phone to take gets them again, a fresh scan.
    view = desk.queue.take(p2, "th")[1]
    assert view["guest"]["id"] == gid and view["step"] == "front" and all(not s["done"] for s in view["steps"])
    assert desk.queue.put_back(p1, gid)[0] == 409                              # only the phone that holds them


def test_a_guest_who_left_is_dropped_and_nothing_of_them_is_kept(store, on, judged):
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest One"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    desk.queue.frame(p1, gid, "capture", jpeg(), 640)
    scan = desk.queue._held(p1)["scan"]
    assert desk.queue.drop(p1, gid) == (200, {"ok": True})
    assert scan.pending_count == 0 and desk.queue._rows == [] and desk.queue.summary()["waiting"] == 0
    assert not consent.people_path().exists() and not any((store / "booth").rglob("*.jpg"))
    assert b.outbox.pending() == 0


def test_the_limits_waiting_a_phone_gone_quiet_and_a_pass_on_screen(store, on, judged, capsys, monkeypatch):
    clock = Clock()
    b, desk, clock, (p1, p2, _p3), ids = _queue(store, ["Guest One", "Guest Two", "Guest Three"], clock=clock)
    # A phone took Guest One and went quiet -- frames with no face do not count as the guest being there.
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    desk.queue.frame(p1, gid, "capture", jpeg(), 640)
    scan = desk.queue._held(p1)["scan"]

    def no_face(self, frame, full_width=None):
        return {"ok": False, "box": None, "yaw": 0.0, **self.state()}

    monkeypatch.setattr(enrollment.Session, "judge", no_face)
    for _ in range(5):
        clock.t += booth_queue.IDLE_S / 4
        assert desk.queue.frame(p1, gid, "look", jpeg(), 640)[0] == 200
    desk.sweep()                                                               # booth_app's housekeeping
    assert scan.pending_count == 0 and desk.poll(p1)["mine"] is None
    assert desk.queue._rows[0]["id"] == gid and desk.queue._rows[0]["state"] == "waiting"   # back at the front
    assert "ไม่ครบ" in capsys.readouterr().out                                 # the scan's own line, no name
    # Nobody takes anybody for WAIT_S from their agreeing: dropped (a name and a link, never face data).
    clock.t += booth_queue.WAIT_S
    desk.sweep()
    assert desk.queue.summary() == {"on": True, "waiting": 0, "with_phone": 0} and desk.queue._rows == []
    # A pass on screen is forgotten after PASS_S, whatever the phone does.
    arrive(b, "Guest Four", pass_for("tok00000004"))
    online(desk, p2)
    assert desk.offer()["queued"] is True
    gid = desk.queue.take(p2, "th")[1]["guest"]["id"]
    scan_all(desk, p2, gid)
    assert desk.queue.save(p2, gid, "Four")[1]["pass_qr"].startswith("<svg")
    clock.t += booth_queue.PASS_S + 1
    desk.sweep()
    assert desk.queue._rows == [] and desk.queue.take(p2, "th", resume=True)[0] == 409


def test_a_full_queue_sends_the_guest_the_old_way(store, on, judged, monkeypatch):
    monkeypatch.setattr(booth_queue, "MAX_WAITING", 1)
    b, desk, _, (p1, _p2, _p3), _ids = _queue(store, ["Guest One"])
    arrive(b, "Guest Two", pass_for("tok00000002"))
    assert desk.offer() == {"ok": True, "phone": True, "ring_s": booth_phone.RING_S}
    assert b.consented_scan() is not None


def test_use_the_booth_camera_on_the_booths_screen_takes_them_back(store, on, judged):
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest One", "Guest Two"])
    r = desk.queue.unqueue(ids[0])
    assert r["ok"] is True and r["step"] == "front"
    assert b.consented_scan() is not None and b._guest["name"] == "Guest One"
    assert desk.queue.summary()["waiting"] == 1
    desk.queue.take(p1, "th")                                                  # Guest Two, taken by a phone
    assert desk.queue.unqueue(ids[1]) == {"ok": False, "taken": True}
    assert desk.queue.unqueue("nope") == {"ok": False, "taken": False}


# ---- one scan per guest --------------------------------------------------------------------------------------------

def test_each_phones_frames_land_in_its_own_guests_scan_never_the_booths(store, on, judged):
    b, desk, _, (p1, p2, _p3), ids = _queue(store, ["Guest One", "Guest Two"])
    g1 = desk.queue.take(p1, "th")[1]["guest"]["id"]
    g2 = desk.queue.take(p2, "th")[1]["guest"]["id"]
    arrive(b, "At The Booth", None)                                            # meanwhile the booth's own guest
    booth_scan = b.consented_scan()
    s1, s2 = desk.queue._held(p1)["scan"], desk.queue._held(p2)["scan"]
    assert len({id(s1), id(s2), id(booth_scan)}) == 3
    judged.clear()
    assert desk.queue.frame(p1, g1, "look", jpeg(), 640)[0] == 200
    assert desk.queue.frame(p2, g2, "capture", jpeg(), 640)[0] == 200
    assert desk.queue.frame(p1, g2, "look", jpeg(), 640)[0] == 409            # not the guest this phone holds
    assert desk.queue.frame(p2, "nope", "look", jpeg(), 640)[0] == 409
    assert [(w, s) for w, s, _ in judged] == [("look", id(s1)), ("capture", id(s2))]
    assert booth_scan.pending_count == 0 and s2.pending_count == 1
    # A frame that is not a picture is said, and the scan goes on (not the end of the guest).
    code, r = desk.queue.frame(p1, g1, "look", "not a picture", 640)
    assert code == 200 and r["ok"] is False and r["step"] == "front"


def test_a_frame_judged_while_the_guest_was_put_back_leaves_nothing(store, on, monkeypatch):
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest One"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    scan = desk.queue._held(p1)["scan"]

    def capture(self, frame, full_width=None):
        desk.queue.put_back(p1, gid)                                           # let go while this frame is judged
        with self._lock:
            self._pending.append({"vec": np.ones(512, np.float32) / 22.6, "crop": np.zeros((4, 4, 3), np.uint8),
                                  "step": "front", "width": 300, "side": 0})
        return {"ok": True, **self.state()}

    monkeypatch.setattr(enrollment.Session, "capture", capture)
    assert desk.queue.frame(p1, gid, "capture", jpeg(), 640) == (409, {"ok": False, "error": "no_guest"})
    assert scan.pending_count == 0


# ---- the name on the phone, saved by the booth's own save ------------------------------------------------------------

def test_the_nickname_is_checked_by_the_booths_own_rules_and_the_guest_stays_held(store, on, judged):
    b, desk, _, (p1, p2, _p3), ids = _queue(store, ["Guest One", "Guest Two"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    code, r = desk.queue.save(p1, gid, "Ann")
    assert code == 200 and r["ok"] is False and "ไม่ครบ" in r["reason"]           # every pose first
    scan_all(desk, p1, gid)
    for bad in ("", "a..b", "x" * 41, "a/b"):
        code, r = desk.queue.save(p1, gid, bad, "en")
        assert code == 200 and r["ok"] is False and r["reason"] and r["also"]["reason"], (bad, r)
        assert not any("฀" <= ch <= "๿" for ch in r["reason"])      # the phone's language, Thai beneath
        assert desk.poll(p1)["mine"] == {"id": gid, "state": "taken"}        # still this phone's guest
    code, r = desk.queue.save(p1, gid, "ต้น")
    assert r["ok"] is True and r["saved"]["name"] == "ต้น" and r["saved"]["renamed"] is False
    # The second "ต้น" is kept as "ต้น -2" (28 Nov: every scan kept), and Emma says "ต้น".
    g2 = desk.queue.take(p2, "th")[1]["guest"]["id"]
    scan_all(desk, p2, g2)
    r = desk.queue.save(p2, g2, "ต้น")[1]
    assert r["saved"] == dict(r["saved"], name="ต้น -2", spoken="ต้น", renamed=True)
    assert guests.spoken_name(r["saved"]["name"]) == "ต้น"


def test_the_save_is_the_booths_own_robot_archive_and_consent(store, on, judged, monkeypatch):
    """The same save path as the booth's name step: the robot's queue gets the kept poses, the model tag, the
    booth's consent record (the v4 the guest agreed to, the booth's end date) and the station; the project
    computer's copy goes with the pictures under a notice that says so."""
    monkeypatch.setattr(consent, "ARCHIVE_VERSIONS", consent.ARCHIVE_VERSIONS | {V4})
    robot, archive = FakeLink(), FakeLink()
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest One"], link=robot, archive=archive)
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    scan_all(desk, p1, gid)
    r = desk.queue.save(p1, gid, "Ann")[1]
    assert r["ok"] is True and r["saved"]["robot"] == "accepted" and r["saved"]["spoken"] == "Ann"
    path, doc = robot.sent[-1]
    assert path == "/guests/add" and doc["name"] == "Ann" and doc["station"] == "booth-1"
    # the booth's rows the scan has: front and the smile (no step-back pose, BOOTH_STEP_BACK off -- owner 30 Nov)
    assert len(doc["vectors"]) == len([k for k in booth_module.ROWS if k != "far"]) == 2 and doc["model_tag"]
    record = consent.load()["Ann"]
    assert doc["consent"] == record and record["consent_version"] == V4 and record["consent_by"] == "Ann"
    assert abs((datetime.fromisoformat(record["expires_at"]) - b.until).total_seconds()) < 5    # the booth's own end
    # The robot took it: the crops here are gone; the archive copy (queued, sent by housekeeping) carries them.
    assert not any((store / "booth" / "enrolled").rglob("*.jpg"))
    b.flush_archive(force=True)
    apath, adoc = archive.sent[-1]
    assert apath == "/archive/add" and adoc["name"] == "Ann" and adoc["pictures"] and adoc["consent"] == record
    # The booth's own save sends exactly these keys for a guest at its screen.
    arrive(b, "Booth Guest", None)
    b._scan = enrollment.Session(pending=[dict(p) for p in _poses()])
    assert b.save("Booth Guest")["ok"] is True
    assert set(robot.sent[-1][1]) == set(doc)


def _poses():
    out = []
    for i, step in enumerate(enrollment.STEPS):
        out.append({"vec": np.ones(512, np.float32) / 22.6, "crop": np.full((40, 40, 3), i * 30, np.uint8),
                    "step": step["key"], "width": 300 - i, "side": 0})
    return out


def test_a_robot_refusal_is_told_on_the_phone_and_the_pass_still_shown(store, on, judged):
    robot = FakeLink(409, {"ok": False, "error": "revoked"})
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest One"], link=robot)
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    scan_all(desk, p1, gid)
    r = desk.queue.save(p1, gid, "Ann", "en")[1]
    assert r["ok"] is True and r["saved"]["robot"] == "refused" and "withdrawn" in r["saved"]["reason"]
    assert r["saved"]["also"]["reason"] == booth_module.REFUSED_TH["revoked"] and r["pass_qr"]
    assert "Ann" not in consent.load()                                       # a refused scan is not kept here


def test_a_guest_who_agreed_to_other_words_is_not_saved_under_new_ones(store, on, judged, monkeypatch):
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest One"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    scan_all(desk, p1, gid)
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v5")
    (on / "event-guest-v5.txt").write_text(V4_NOTICE, encoding="utf-8")
    monkeypatch.setattr(booth_queue, "QUEUE_NOTICE_VERSIONS", booth_queue.QUEUE_NOTICE_VERSIONS | {"event-guest-v5"})
    monkeypatch.setattr(booth_phone, "PHONE_NOTICE_VERSIONS", booth_phone.PHONE_NOTICE_VERSIONS | {"event-guest-v5"})
    r = desk.queue.save(p1, gid, "Ann")[1]
    assert r["ok"] is False and r["reason"] == booth_module.NOTICE_CHANGED and "Ann" not in consent.load()


# ---- the pass: after the save only, as a QR of the check-in site's own link ------------------------------------------

def _read_qr(svg: str) -> str:
    """The QR the phone shows, read back with OpenCV's own decoder (booth_qr's SVG: one path of 1x1 modules)."""
    import re

    n = int(re.search(r'viewBox="0 0 (\d+) ', svg).group(1))
    img = np.full((n, n), 255, np.uint8)
    for x, y in re.findall(r"M(\d+) (\d+)h1v1h-1z", svg):
        img[int(y), int(x)] = 0
    img = cv2.resize(img, (n * 8, n * 8), interpolation=cv2.INTER_NEAREST)
    return cv2.QRCodeDetector().detectAndDecode(img)[0]


def test_the_pass_is_shown_only_after_the_save_and_only_this_guests(store, on, judged):
    b, desk, _, (p1, p2, _p3), ids = _queue(store, ["Guest One", "Guest Two"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    seen = [desk.queue.take(p1, "th")[1], desk.queue.rescan(p1, gid)[1], scan_all(desk, p1, gid),
            desk.poll(p1), desk.queue.alive(p1, gid)[1]]
    assert not any("pass_qr" in v or "pass.html" in json.dumps(v) for v in seen)
    r = desk.queue.save(p1, gid, "Ann")[1]
    assert _read_qr(r["pass_qr"]) == pass_for("tok00000000")                  # Guest One's own, not Guest Two's
    # A reloaded page gets it back while it is on screen; "done" forgets the link.
    again = desk.queue.take(p1, "th", resume=True)[1]
    assert again["guest"]["state"] == "saved" and _read_qr(again["pass_qr"]) == pass_for("tok00000000")
    assert desk.queue.take(p2, "th")[1]["guest"]["name"] == "Guest Two"        # the other phone: the next guest
    assert desk.queue.done(p1, gid) == (200, {"ok": True})
    assert desk.poll(p1)["mine"] is None and desk.queue.take(p1, "th", resume=True)[0] == 409
    assert all(e.get("link") != pass_for("tok00000000") for e in desk.queue._rows)


def test_nothing_of_the_queue_goes_to_the_terminal_but_counts(store, on, judged, capsys):
    b, desk, _, (p1, _p2, _p3), ids = _queue(store, ["Guest Secret"])
    gid = desk.queue.take(p1, "th")[1]["guest"]["id"]
    scan_all(desk, p1, gid)
    desk.queue.save(p1, gid, "Nick Secret")
    out = capsys.readouterr().out
    assert "รอ 1 คน" in out and "Secret" not in out and "pass.html" not in out and "tok" not in out


def test_an_unpaired_phones_guest_goes_back_and_its_pass_is_forgotten(store, on, judged):
    b, desk, _, (p1, p2, _p3), ids = _queue(store, ["Guest One", "Guest Two"])
    g1 = desk.queue.take(p1, "th")[1]["guest"]["id"]
    g2 = desk.queue.take(p2, "th")[1]["guest"]["id"]
    scan_all(desk, p2, g2)
    desk.queue.save(p2, g2, "Two")
    desk.drop_device(p1)
    desk.drop_device(p2)
    assert [(e["id"], e["state"]) for e in desk.queue._rows] == [(g1, "waiting")]


# ---- over the phone's own HTTPS listener --------------------------------------------------------------------------

@pytest.fixture
def served(store, on, judged, monkeypatch):
    pytest.importorskip("cryptography", reason="cryptography not installed: the queue's routes are NOT checked")
    import ipaddress

    monkeypatch.setattr(booth_phone, "CLIENT_NETS", booth_phone.CLIENT_NETS + (ipaddress.ip_network("127.0.0.0/8"),))
    b = make(store)
    out = booth_phone.serve(b, folder=store / "screen", host="127.0.0.1", port=0, ca_port=0, ips=["127.0.0.1"])
    assert out["on"] is True, out
    yield b, booth_phone.DESK, out
    booth_phone.shutdown()


def test_the_routes_need_the_token_and_carry_the_whole_road(served):
    b, desk, out = served
    device, token = paired(desk)
    assert _https(out, "POST", "/api/queue/take", {})[0] == 401
    status, doc, _ = _https(out, "GET", "/api/poll", token=token)
    assert status == 200 and doc["queue"] == {"waiting": 0} and doc["mine"] is None
    arrive(b, "Anan Wongsa", pass_for("tok12345678"))
    assert desk.offer()["queued"] is True
    status, view, _ = _https(out, "POST", "/api/queue/take", {"lang": "en"}, token=token)
    assert status == 200 and view["guest"]["name"] == "Anan Wongsa" and view["guest_lang"] == "en"
    gid = view["guest"]["id"]
    for _ in range(len(enrollment.STEPS) + 2):
        status, shot, _ = _https(out, "POST", "/api/queue/capture", {"guest": gid, "image": jpeg(), "fullWidth": 640},
                                 token=token)
        assert status == 200
        if shot["step"] is None:
            break
    status, saved, _ = _https(out, "POST", "/api/queue/save", {"guest": gid, "name": "Ann"}, token=token)
    assert status == 200 and saved["ok"] and _read_qr(saved["pass_qr"]) == pass_for("tok12345678")
    assert _https(out, "POST", "/api/queue/done", {"guest": gid}, token=token)[1] == {"ok": True}
    assert _https(out, "POST", "/api/queue/nope", {}, token=token)[0] == 404


def test_the_booths_own_door_answers_the_queued_screen(served, monkeypatch):
    b, desk, out = served
    mod = _app()
    monkeypatch.setattr(mod, "BOOTH", b)
    device, _ = paired(desk)
    online(desk, device)
    arrive(b, "Anan Wongsa", pass_for("tok12345678"))
    status, r = _post(mod, "/phone/offer", {})
    assert status == 200 and r["queued"] is True and r["guest"]
    status, r = _post(mod, "/phone/unqueue", {"guest": r["guest"], "lang": "en"})
    assert status == 200 and r["ok"] is True and r["prompt"] == "Look straight at the camera"   # the guest's language
    status, state = _post(mod, "/phone/state", {})
    assert state["queue"] == {"on": True, "waiting": 0, "with_phone": 0}


# ---- the words: v4, approved 30 Nov, beside v3 ------------------------------------------------------------------

def test_the_approved_v4_changes_only_the_phones_clause_and_the_booth_shows_it():
    """The owner approved v4 on 30 Nov ("อนุมัติ v4 แล้ว"): the draft's words with its mark gone, the booth's notice, and
    the robot and the project computer know it."""
    policies = ROOT / "data" / "policies"
    body = (policies / "event-guest-v4.txt").read_bytes().decode("utf-8")
    v3 = (policies / "event-guest-v3.txt").read_bytes().decode("utf-8")
    assert body.count("\r\n") == body.count("\n")                            # CRLF, as every notice
    assert booth_phone.DRAFT_MARK not in body and "{draft_not_approved}" not in body
    assert body.split("\r\n", 1)[0] == v3.split("\r\n", 1)[0]
    assert not (policies / "event-guest-v4.draft.txt").exists() and consent.EVENT_GUEST == V4
    assert V4 in consent.GUEST_VERSIONS and V4 in consent.ARCHIVE_VERSIONS
    for clause in booth_queue.QUEUE_CLAUSE + booth_phone.PHONE_CLAUSE + booth_photos.PHOTO_CLAUSE:
        assert clause in body, clause
    for gone in ("ไม่เห็นชื่อของคุณ", "never sees your name"):
        assert gone in v3 and gone not in body
    old, new = set(v3.split("\r\n")), set(body.split("\r\n"))
    assert len(old - new) == 2 and len(new - old) == 4                       # two bullets changed, two added
    assert all(line.startswith("• ") for line in (old - new) | (new - old))
    until = datetime.now(timezone.utc) + timedelta(days=30)
    assert booth_module.notice(body, until, {"controller": "x", "contact": "y"})[0] is not None
    assert booth_module.notice(booth_phone.DRAFT_MARK + "\r\n\r\n" + body, until,
                               {"controller": "x", "contact": "y"})[0] is None        # the mark back = refused
    # A draft is never in a kit (pack_scan_booth's POLICY_SKIP), and the booth-side gates know v4 (approving it did
    # not switch the phone or the photo off).
    import fnmatch
    import importlib.util

    spec = importlib.util.spec_from_file_location("pack_for_queue_test", ROOT / "scripts" / "pack_scan_booth.py")
    pack = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pack)
    assert any(fnmatch.fnmatch("event-guest-v4.draft.txt", pat) for pat in pack.POLICY_SKIP)
    assert V4 in booth_phone.PHONE_NOTICE_VERSIONS and V4 in booth_photos.PHOTO_NOTICE_VERSIONS
    assert booth_queue.QUEUE_NOTICE_VERSIONS == {V4}


def test_the_approved_v4_opens_the_queue_and_with_a_draft_mark_it_would_not(store, on):
    approved = (ROOT / "data" / "policies" / "event-guest-v4.txt").read_bytes()
    (on / "event-guest-v4.txt").write_bytes(approved)
    assert booth_queue.why_off(CHECKIN) is None
    (on / "event-guest-v4.txt").write_bytes(booth_phone.DRAFT_MARK.encode("utf-8") + b"\r\n\r\n" + approved)
    assert "ร่าง" in booth_queue.why_off(CHECKIN)
