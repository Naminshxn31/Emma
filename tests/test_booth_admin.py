"""The scan booth's staff page (app/booth_admin.py, client/booth-admin.html).

Owner 27 Nov 2026: "ทำหน้าหลังบ้านสำหรับดูด้วย". What these hold down:

* the gate: no BOOTH_PIN = shut (no empty-equals-empty); a wrong PIN is refused and, after PIN_TRIES, the
  PIN is not even compared for LOCKOUT_S; the right one hands out an HttpOnly SameSite=Strict cookie that
  is not the PIN, that works, and that stops working when tampered with, when it ages out, when the PIN
  changes or when the booth restarts; another site's page (Origin) or a rebinding name (Host) is refused;
* the view: one row per person from the booth's own consent file, gallery, scan pictures, outbox and the
  photo store (stubbed: app/booth_photos.py is another module's), newest first, with the counts;
* photos are served only for ids the photo store lists, and only as pictures;
* no guest's name in any log line;
* the page loads nothing from anywhere else;
* the page itself in Chromium against a REAL server wired the way scripts/booth_app.py will be
  (`_StaffServer` below is that wiring): unlock with the pad, the list, the search, the photo viewer,
  photos off, no PIN, the idle lock.

All names here are made up.
"""
from __future__ import annotations

import io
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import booth, booth_admin, consent, enrollment, face_scan, faces
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "client" / "booth-admin.html").read_text(encoding="utf-8")


def _theme_files() -> dict:
    """scripts/booth_app.py's list of the kiosk's theme files it serves at /theme/ (27 Nov: the kiosk's look)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("booth_app_admin_theme", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.THEME_FILES


THEME_FILES = _theme_files()
PIN = "2468"
CHECKIN = "https://checkin.example.test/kiosk"      # a stand-in for the check-in kiosk's address (routed, never fetched)
BKK = booth.BANGKOK
NOW = datetime(2026, 11, 27, 15, 0, tzinfo=BKK)
HOST = {"Host": "127.0.0.1:8771"}

NICHA, ARTHIT, TEST_TH, PIM, OLD, MALI = ("Nicha Example", "Arthit Sample", "ทดสอบ สมมติ", "Pim Demo",
                                          "Old Testcase", "Mali Photoonly")
NAMES = (NICHA, ARTHIT, TEST_TH, PIM, OLD, MALI)


# ---- a booth's folder, made up ----------------------------------------------------------------------

def _rec(name: str, at: datetime, until: datetime, revoked: datetime | None = None) -> dict:
    return {"consent_at": at.isoformat(timespec="seconds"), "consent_by": name,
            "consent_version": consent.EVENT_GUEST, "expires_at": until.isoformat(timespec="seconds"),
            "revoked_at": revoked.isoformat(timespec="seconds") if revoked else None}


def _picture(colour: tuple[int, int, int], size=(900, 1200), label="SAMPLE") -> bytes:
    """A made-up souvenir photo: a gradient and a frame, no face."""
    from PIL import Image, ImageDraw

    w, h = size
    top, bottom = np.array(colour, np.float32), np.array((8, 14, 40), np.float32)
    ramp = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    pixels = (top * (1 - ramp) + bottom * ramp).repeat(w, axis=1).astype(np.uint8)
    img = Image.fromarray(pixels, "RGB")
    draw = ImageDraw.Draw(img)
    pad = w // 18
    draw.rectangle([pad, pad, w - pad, h - pad], outline=(237, 241, 249), width=max(2, w // 120))
    draw.text((pad * 2, h - pad * 3), label, fill=(237, 241, 249))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


class FakePhotos:
    """app/booth_photos.py's interface (enabled, why_off, frames, list_photos with `screen`, photo_path,
    thumb_bytes), over files in a folder."""

    OFF_TH = "BOOTH_KEEP_PHOTO ไม่ได้เปิด — ไม่เก็บรูปที่ระลึก"

    def __init__(self, folder: Path, items: list[dict], on: bool = True):
        self.folder, self.items, self.on = folder, items, on
        self.folder.mkdir(parents=True, exist_ok=True)

    def enabled(self) -> bool:
        return self.on

    def why_off(self):
        return None if self.on else self.OFF_TH

    def frames(self) -> list[dict]:
        return [{"id": "night", "label_en": "Night sky", "label_th": "ฟ้ายามค่ำ", "overlay": None, "window": (0, 0, 1, 1)},
                {"id": "sea", "label_en": "Sea view", "label_th": "วิวทะเล", "overlay": None, "window": (0, 0, 1, 1)}]

    def list_photos(self) -> list[dict]:
        return [{k: v for k, v in p.items() if k != "colour"} for p in self.items]

    def photo_path(self, photo_id):
        # A file already on disk is found even when the list no longer names it (a store that is slow to
        # delete): only booth_admin's own "listed right now" check keeps it off the page.
        if isinstance(photo_id, str) and photo_id.isascii() and photo_id.replace("-", "").isalnum():
            path = self.folder / (photo_id + ".jpg")
            if path.is_file():
                return path
        for p in self.items:
            if p["id"] == photo_id:
                path = self.folder / (photo_id + ".jpg")
                path.write_bytes(_picture(p["colour"]))
                return path
        return None

    def thumb_bytes(self, photo_id):
        for p in self.items:
            if p["id"] == photo_id:
                return _picture(p["colour"], (240, 320))
        return None


def build_store(root: Path, now: datetime = NOW) -> tuple[Path, FakePhotos]:
    """A booth folder in app/booth.py's layout: people.json, gallery.npz, enrolled/<name>/*.jpg, outbox/."""
    store = root / "booth"
    (store / "enrolled").mkdir(parents=True, exist_ok=True)
    until = datetime(now.year + 1, 12, 2, tzinfo=BKK)
    people = {
        NICHA: _rec(NICHA, now - timedelta(hours=2), until),
        ARTHIT: _rec(ARTHIT, now - timedelta(minutes=20), until),                      # still on its way
        TEST_TH: _rec(TEST_TH, now - timedelta(days=1, hours=3), until, revoked=now - timedelta(hours=20)),
        PIM: _rec(PIM, now - timedelta(days=2, hours=1), until, revoked=now - timedelta(minutes=5)),
        OLD: _rec(OLD, now - timedelta(days=400), now - timedelta(days=1)),
    }
    (store / "people.json").write_text(json.dumps(people, ensure_ascii=False, indent=2), encoding="utf-8")
    names = [NICHA, NICHA, ARTHIT, ARTHIT, OLD]
    faces.Gallery(names, np.zeros((len(names), 512), np.float32)).save(store / "gallery.npz")
    shots = store / "enrolled" / ARTHIT
    shots.mkdir()
    for i in range(3):
        (shots / ("%d.jpg" % i)).write_bytes(b"\xff\xd8\xff" + b"0" * 10)
    box = store / "outbox"
    box.mkdir()
    (box / "00000000000000001-0001-add.json").write_text(json.dumps(
        {"kind": "add", "doc": {"name": ARTHIT, "vectors": ["AAAA"], "model_tag": "x"}}, ensure_ascii=False),
        encoding="utf-8")
    (box / "00000000000000002-0002-revoke.json").write_text(json.dumps(
        {"kind": "revoke", "doc": {"name": PIM}}, ensure_ascii=False), encoding="utf-8")
    photos = FakePhotos(root / "photos", [
        {"id": "p-nicha-1", "name": NICHA, "taken_at": (now - timedelta(hours=1, minutes=50)).isoformat(),
         "frame": "night", "expires_at": until.isoformat(), "screen": True, "colour": (40, 90, 200)},
        {"id": "p-nicha-2", "name": NICHA, "taken_at": (now - timedelta(hours=1, minutes=48)).isoformat(),
         "frame": "sea", "expires_at": until.isoformat(), "screen": False, "colour": (30, 140, 170)},
        {"id": "p-arthit-1", "name": ARTHIT, "taken_at": (now - timedelta(minutes=15)).isoformat(),
         "frame": "night", "expires_at": until.isoformat(), "screen": False, "colour": (90, 60, 190)},
        {"id": "p-mali-1", "name": MALI, "taken_at": (now - timedelta(hours=4)).isoformat(),
         "frame": "gold", "expires_at": until.isoformat(), "screen": False, "colour": (150, 120, 60)},
    ])
    return store, photos


@pytest.fixture
def booth_store(tmp_path, monkeypatch):
    """The process's consent store pointed at a made-up booth (what Booth._configure does)."""
    store, photos = build_store(tmp_path)
    monkeypatch.setattr(enrollment, "ENROLLED", store / "enrolled")
    monkeypatch.setattr(booth_admin, "booth_photos", photos)
    monkeypatch.setenv("BOOTH_PIN", PIN)
    booth_admin.reset()
    yield store, photos
    booth_admin.reset()


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(booth_admin, "_clock", c)
    monkeypatch.setattr(booth_admin, "_wall", c)
    monkeypatch.setattr(face_scan, "_clock", c)          # the wrong-PIN counter the booth's PIN doors share
    return c


def _call(method, path, body=b"", cookie=None, origin=None, host=HOST["Host"], store=None):
    headers = {"Host": host}
    if cookie:
        headers["Cookie"] = "other=1; %s=%s" % (booth_admin.COOKIE, cookie)
    if origin:
        headers["Origin"] = origin
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    status, pairs, payload = booth_admin.handle(method, path, headers, body, store=store)
    return status, pairs, payload


def _json(payload: bytes) -> dict:
    return json.loads(payload.decode("utf-8"))


def _cookie_of(pairs) -> str | None:
    for k, v in pairs:
        if k == "Set-Cookie" and v.startswith(booth_admin.COOKIE + "="):
            return v
    return None


def _unlock(store=None) -> str:
    status, pairs, payload = _call("POST", "/staff/unlock", {"pin": PIN}, origin="http://127.0.0.1:8771", store=store)
    assert status == 200, payload
    header = _cookie_of(pairs)
    return header.split(";", 1)[0].split("=", 1)[1]


# ---- the gate ------------------------------------------------------------------------------------------

def test_no_pin_means_the_page_stays_shut(booth_store, monkeypatch):
    monkeypatch.delenv("BOOTH_PIN", raising=False)
    store, _ = booth_store
    assert booth_admin.check_pin("") == {"ok": False, "error": "no_pin"}
    assert booth_admin.check_pin("anything")["error"] == "no_pin"
    status, _, payload = _call("GET", "/staff/session")
    assert status == 200 and _json(payload)["pin_set"] is False and _json(payload)["open"] is False
    status, pairs, payload = _call("POST", "/staff/unlock", {"pin": ""}, store=store)
    assert status == 503 and _json(payload)["error"] == "no_pin" and _cookie_of(pairs) is None
    status, _, payload = _call("GET", "/staff/list", store=store)
    assert status == 503
    assert booth_admin.cookie_value() is None and booth_admin.cookie_ok("1.abc") is False
    # A blank PIN is no PIN, not a PIN of spaces.
    monkeypatch.setenv("BOOTH_PIN", "   ")
    assert booth_admin.check_pin("   ")["error"] == "no_pin"


def test_a_wrong_pin_is_refused_and_then_the_pin_is_not_even_compared(booth_store, clock):
    store, _ = booth_store
    for left in range(booth_admin.PIN_TRIES - 1, 0, -1):
        status, pairs, payload = _call("POST", "/staff/unlock", {"pin": "1111"}, store=store)
        assert status == 403 and _json(payload) == {"ok": False, "error": "wrong_pin", "tries_left": left}
        assert _cookie_of(pairs) is None
    status, _, payload = _call("POST", "/staff/unlock", {"pin": "1111"}, store=store)
    assert status == 429 and _json(payload)["error"] == "locked" and _json(payload)["wait_s"] == int(booth_admin.LOCKOUT_S)
    # Locked: the right PIN is refused too, and the wait counts down.
    clock.t += 20
    status, pairs, payload = _call("POST", "/staff/unlock", {"pin": PIN}, store=store)
    assert status == 429 and _cookie_of(pairs) is None and _json(payload)["wait_s"] == int(booth_admin.LOCKOUT_S) - 20
    # Served: a fresh set of tries, and the right PIN opens.
    clock.t += booth_admin.LOCKOUT_S
    assert booth_admin.check_pin("1111") == {"ok": False, "error": "wrong_pin", "tries_left": booth_admin.PIN_TRIES - 1}
    assert booth_admin.check_pin(PIN) == {"ok": True}
    # ...which clears the count.
    assert booth_admin.check_pin("1111")["tries_left"] == booth_admin.PIN_TRIES - 1


def test_the_staff_page_and_the_booths_other_pin_doors_count_together(booth_store, clock, monkeypatch):
    """Review 27 Nov: this page kept a wrong-PIN count of its own, beside the one the withdrawal and the camera turn
    share (face_scan's, under "local": app/booth.py) -- five guesses a minute here and five more there. Now one
    counter: wrong PINs at any of the doors add up to one lockout, and a right one at any of them starts it again."""
    monkeypatch.setattr(settings, "face_scan_pin", PIN)                # what booth_app gives the withdrawal
    withdraw = lambda pin: face_scan._check_pin(pin, "local")          # noqa: E731 -- Booth.revoke's own call
    for _ in range(3):
        with pytest.raises(face_scan.ScanError) as wrong:
            withdraw("1111")
        assert wrong.value.status == 403
    assert booth_admin.check_pin("1111") == {"ok": False, "error": "wrong_pin", "tries_left": 1}
    assert booth_admin.check_pin("1111")["error"] == "locked"          # the fifth, wherever it was typed
    with pytest.raises(face_scan.ScanError) as locked:
        withdraw(PIN)                                                  # the withdrawal is locked too, right PIN or not
    assert locked.value.status == 429
    assert booth_admin.check_pin(PIN)["error"] == "locked"
    clock.t += booth_admin.LOCKOUT_S
    assert booth_admin.check_pin(PIN) == {"ok": True}
    for left in (4, 3):                                                # the page's right PIN cleared the shared count
        with pytest.raises(face_scan.ScanError) as wrong:
            withdraw("1111")
        assert wrong.value.tries_left == left
    withdraw(PIN)                                                      # and the withdrawal's clears it for the page
    assert booth_admin.check_pin("1111")["tries_left"] == booth_admin.PIN_TRIES - 1


def test_odd_pins_are_wrong_not_errors(booth_store):
    for odd in (None, 2468, ["2468"], "๒๔๖๘", "２４６８", ""):
        assert booth_admin.check_pin(odd)["ok"] is False
        booth_admin.reset()
    assert booth_admin.check_pin(" 2468 ")["ok"] is True          # spaces around, as the withdraw panel allows


def test_the_right_pin_gives_a_cookie_that_is_not_the_pin_and_works(booth_store, clock):
    store, _ = booth_store
    status, pairs, payload = _call("POST", "/staff/unlock", {"pin": PIN}, origin="http://127.0.0.1:8771", store=store)
    assert status == 200 and _json(payload)["ok"] is True
    header = _cookie_of(pairs)
    assert "HttpOnly" in header and "SameSite=Strict" in header and "Path=/staff" in header
    assert "Max-Age=%d" % booth_admin.SESSION_S in header
    value = header.split(";", 1)[0].split("=", 1)[1]
    assert PIN not in value
    status, _, payload = _call("GET", "/staff/session", cookie=value)
    assert _json(payload)["open"] is True
    status, pairs, payload = _call("GET", "/staff/list", cookie=value, store=store)
    assert status == 200 and _json(payload)["ok"] is True
    assert _cookie_of(pairs) is not None                           # each list renews the session
    # No cookie, a tampered one, an old one: locked.
    assert _call("GET", "/staff/list", store=store)[0] == 401
    issued, mac = value.split(".")
    assert _call("GET", "/staff/list", cookie="%s.%s" % (issued, mac[:-1] + ("0" if mac[-1] != "0" else "1")), store=store)[0] == 401
    assert _call("GET", "/staff/list", cookie="%d.%s" % (int(issued) + 60, mac), store=store)[0] == 401
    assert _call("GET", "/staff/list", cookie=PIN, store=store)[0] == 401
    clock.t += booth_admin.SESSION_S
    assert _call("GET", "/staff/list", cookie=value, store=store)[0] == 401


def test_a_new_pin_or_a_restart_ends_every_session(booth_store, monkeypatch, clock):
    store, _ = booth_store
    value = _unlock(store)
    assert booth_admin.cookie_ok(value)
    monkeypatch.setenv("BOOTH_PIN", "13579")
    assert not booth_admin.cookie_ok(value)
    monkeypatch.setenv("BOOTH_PIN", PIN)
    assert booth_admin.cookie_ok(value)
    monkeypatch.setattr(booth_admin, "_SECRET", b"another process" * 2)
    assert not booth_admin.cookie_ok(value)


def test_lock_clears_the_cookie(booth_store):
    status, pairs, _ = _call("POST", "/staff/lock", {})
    header = _cookie_of(pairs)
    assert status == 200 and "Max-Age=0" in header and header.startswith(booth_admin.COOKIE + "=;")


def test_only_this_machine_and_this_page(booth_store):
    store, _ = booth_store
    value = _unlock(store)
    # DNS rebinding: a name that re-resolved to 127.0.0.1 is its own origin to the browser.
    assert _call("GET", "/staff", host="evil.example:8771")[0] == 403
    assert _call("GET", "/staff/list", cookie=value, host="booth.local:8771", store=store)[0] == 403
    # Another site's page posting a guess.
    assert _call("POST", "/staff/unlock", {"pin": PIN}, origin="https://evil.example")[0] == 403
    assert _call("POST", "/staff/unlock", {"pin": PIN}, origin="null")[0] == 403
    assert _call("POST", "/staff/unlock", b"x" * (booth_admin.MAX_BODY + 1), store=store)[0] == 413
    assert _call("POST", "/staff/unlock", b"[1]", store=store)[0] == 400
    assert _call("PUT", "/staff/list", cookie=value, store=store)[0] == 405
    assert _call("GET", "/staffing")[0] == 404
    assert _call("GET", "/")[0] == 404


def test_the_page_is_served_with_a_policy_that_loads_nothing_else(booth_store):
    status, pairs, payload = _call("GET", "/staff")
    headers = dict(pairs)
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert payload.decode("utf-8").replace("\r\n", "\n") == PAGE
    csp = headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "connect-src 'self'" in csp and "img-src 'self'" in csp
    assert "font-src 'self'" in csp                    # the kiosk's type, from this booth's /theme/
    assert "frame-ancestors 'none'" in csp and headers["X-Frame-Options"] == "DENY"
    assert headers["Cache-Control"] == "no-store"


def test_never_the_machines_own_staff_store(booth_store, monkeypatch, tmp_path):
    """The process's consent store is not the booth's: data/faces/people.json holds colleagues."""
    store, _ = booth_store
    monkeypatch.setattr(enrollment, "ENROLLED", tmp_path / "elsewhere" / "enrolled")
    with pytest.raises(booth_admin.NotTheBooth):
        booth_admin.list_json(store)
    value = _unlock(store)
    status, _, payload = _call("GET", "/staff/list", cookie=value, store=store)
    assert status == 500 and _json(payload)["error"] == "not_the_booth"


# ---- the view --------------------------------------------------------------------------------------------

def test_the_list_from_the_booths_own_files(booth_store):
    store, _ = booth_store
    doc = booth_admin.list_json(store, now=NOW)
    rows = {g["name"]: g for g in doc["guests"]}
    assert set(rows) == set(NAMES)
    # Newest first: the scan 20 minutes ago, the photo-only row (4 h), the one 2 h ago...
    assert [g["name"] for g in doc["guests"]][:2] == [ARTHIT, NICHA]
    assert [g["name"] for g in doc["guests"]][-1] == OLD

    n = rows[NICHA]
    assert (n["state"], n["sync"], n["face_on_booth"], n["shots"]) == ("kept", "synced", True, 0)
    assert n["agreed_time"] == "13:00" and n["day"] == "2026-11-27"
    assert n["until_en"] == "1 December 2027" and n["until_th"] == "1 ธันวาคม 2570"   # the date the guest was told
    assert [p["id"] for p in n["photos"]] == ["p-nicha-1", "p-nicha-2"]
    assert n["photos"][0]["taken_en"] == "27 November 2026, 13:10"
    assert (n["photos"][0]["frame"], n["photos"][0]["frame_en"], n["photos"][0]["frame_th"]) == ("night", "Night sky", "ฟ้ายามค่ำ")
    assert n["photos"][0]["screen"] is True and n["photos"][1]["screen"] is False
    # A frame the store does not label shows its id, not nothing.
    assert (rows[MALI]["photos"][0]["frame_en"], rows[MALI]["photos"][0]["frame_th"]) == ("gold", None)

    a = rows[ARTHIT]
    assert (a["state"], a["sync"], a["face_on_booth"], a["shots"]) == ("kept", "waiting", True, 3)

    t = rows[TEST_TH]
    assert (t["state"], t["sync"], t["face_on_booth"]) == ("withdrawn", "told", False)
    assert t["withdrawn_en"] == "26 November 2026, 19:00" and t["day"] == "2026-11-26"

    assert (rows[PIM]["state"], rows[PIM]["sync"]) == ("withdrawn", "withdraw_waiting")
    assert (rows[OLD]["state"], rows[OLD]["sync"]) == ("expired", "synced")
    m = rows[MALI]
    assert (m["state"], m["sync"], m["consent_at"], len(m["photos"])) == ("no_record", "none", None, 1)

    assert doc["counts"] == {"total": 5, "today": 2, "withdrawn": 2, "expired": 1, "waiting": 2, "photos": 4}
    assert doc["days"]["2026-11-27"] == {"en": "Today", "th": "วันนี้"}
    assert doc["days"]["2026-11-26"] == {"en": "Yesterday", "th": "เมื่อวาน"}
    assert doc["days"]["2026-11-25"] == {"en": "Wednesday 25 November 2026", "th": "25 พฤศจิกายน 2569"}
    assert doc["photos"] == {"enabled": True, "available": True, "error": None, "why_th": None}
    assert doc["problems"] == [] and doc["now_time"] == "15:00"


def test_the_view_carries_no_face_numbers(booth_store):
    store, _ = booth_store
    text = json.dumps(booth_admin.list_json(store, now=NOW), ensure_ascii=False)
    assert "AAAA" not in text and "vectors" not in text and "model_tag" not in text


def test_photos_off_or_not_built_yet(booth_store, monkeypatch):
    store, photos = booth_store
    photos.on = False
    doc = booth_admin.list_json(store, now=NOW)
    assert doc["photos"] == {"enabled": False, "available": True, "error": None, "why_th": FakePhotos.OFF_TH}
    assert doc["counts"]["photos"] is None
    assert all(not g["photos"] for g in doc["guests"]) and MALI not in {g["name"] for g in doc["guests"]}
    assert booth_admin.thumb_bytes("p-nicha-1") is None and booth_admin.photo_bytes("p-nicha-1") is None
    monkeypatch.setattr(booth_admin, "booth_photos", None)
    booth_admin.reset()
    doc = booth_admin.list_json(store, now=NOW)
    assert doc["photos"] == {"enabled": False, "available": False, "error": None, "why_th": None}
    assert booth_admin.photo_bytes("p-nicha-1") is None


def test_with_the_real_photo_store_switched_off(booth_store, monkeypatch):
    """The real app.booth_photos (another module), off as it is by default: said, with its own reason."""
    try:
        from app import booth_photos as real
    except ImportError:
        pytest.skip("app/booth_photos.py is not here -- the page is NOT checked against the real photo store")
    store, _ = booth_store
    monkeypatch.delenv("BOOTH_KEEP_PHOTO", raising=False)
    monkeypatch.setattr(booth_admin, "booth_photos", real)
    booth_admin.reset()
    doc = booth_admin.list_json(store, now=NOW)
    assert doc["photos"]["enabled"] is False and doc["photos"]["available"] is True
    assert isinstance(doc["photos"]["why_th"], str) and doc["photos"]["why_th"]
    assert doc["counts"]["photos"] is None and all(not g["photos"] for g in doc["guests"])
    assert booth_admin.photo_bytes("0" * 32) is None and booth_admin.thumb_bytes("0" * 32) is None


def test_a_photo_store_that_fails_is_a_note_not_a_dead_page(booth_store, monkeypatch):
    store, photos = booth_store

    def boom():
        raise RuntimeError("disk")

    monkeypatch.setattr(photos, "list_photos", boom)
    doc = booth_admin.list_json(store, now=NOW)
    assert doc["photos"]["error"] == "unreadable" and "photos_unreadable" in doc["problems"]
    assert len(doc["guests"]) == 5


def test_damaged_files_are_said_not_guessed(booth_store):
    store, _ = booth_store
    (store / "gallery.npz").write_bytes(b"not a gallery")
    (store / "outbox" / "x.bad").write_bytes(b"?")
    doc = booth_admin.list_json(store, now=NOW)
    assert {"gallery_unreadable", "queue_unreadable"} <= set(doc["problems"])
    assert all(g["face_on_booth"] is None for g in doc["guests"])
    (store / "people.json").write_text("{broken", encoding="utf-8")
    doc = booth_admin.list_json(store, now=NOW)
    assert "consent_unreadable" in doc["problems"]
    assert {g["name"] for g in doc["guests"]} == {NICHA, ARTHIT, MALI}      # photo rows only, no records
    assert all(g["state"] == "no_record" for g in doc["guests"])


def test_an_empty_booth(tmp_path, monkeypatch):
    store = tmp_path / "booth"
    store.mkdir()
    monkeypatch.setattr(enrollment, "ENROLLED", store / "enrolled")
    monkeypatch.setattr(booth_admin, "booth_photos", None)
    doc = booth_admin.list_json(store, now=NOW)
    assert doc["guests"] == [] and doc["counts"]["total"] == 0 and doc["counts"]["waiting"] == 0
    assert doc["problems"] == []


def test_the_booths_status_says_why_the_queue_waits(booth_store):
    store, _ = booth_store
    status = {"robot": "unreachable", "robot_th": booth.ROBOT_STATES_TH["unreachable"], "push_error": "OSError",
              "pending": 2}
    doc = booth_admin.list_json(store, now=NOW, booth_status=status)
    assert doc["robot"] == {"state": "unreachable", "th": booth.ROBOT_STATES_TH["unreachable"], "push_error": "OSError"}


# ---- the photos ---------------------------------------------------------------------------------------------

def test_photos_only_for_ids_the_store_lists_and_only_pictures(booth_store, monkeypatch):
    store, photos = booth_store
    value = _unlock(store)
    status, pairs, payload = _call("GET", "/staff/thumb/p-nicha-1", cookie=value)
    assert status == 200 and dict(pairs)["Content-Type"] == "image/jpeg" and payload[:3] == b"\xff\xd8\xff"
    status, pairs, payload = _call("GET", "/staff/photo/p-nicha-2", cookie=value)
    assert status == 200 and len(payload) > 5000 and dict(pairs)["Cache-Control"] == "no-store"
    for bad in ("nope", "..%2F..%2Fpeople.json", "../people.json", "", "p-nicha-1%00"):
        assert _call("GET", "/staff/photo/" + bad, cookie=value)[0] == 404, bad
    # Not without the cookie.
    assert _call("GET", "/staff/photo/p-nicha-1")[0] == 401
    # The store hands back something that is not a picture: not served.
    (photos.folder / "p-arthit-1.jpg").write_bytes(b"<html>not a picture</html>")
    assert _call("GET", "/staff/photo/p-arthit-1", cookie=value)[0] == 404
    # Deleted from the store: gone from here once the id list is read again.
    photos.items = [p for p in photos.items if p["id"] != "p-nicha-2"]
    booth_admin.reset()
    value = _unlock(store)
    assert _call("GET", "/staff/photo/p-nicha-2", cookie=value)[0] == 404


def test_image_type():
    assert booth_admin.image_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert booth_admin.image_type(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert booth_admin.image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert booth_admin.image_type(b"GIF89a") is None and booth_admin.image_type(b"") is None


# ---- no guest's name in any log --------------------------------------------------------------------------

def test_no_guest_name_is_ever_logged(booth_store, caplog, capsys, clock, monkeypatch):
    store, photos = booth_store
    caplog.set_level(logging.DEBUG)
    for _ in range(booth_admin.PIN_TRIES + 1):
        _call("POST", "/staff/unlock", {"pin": "0000"}, store=store)
    clock.t += booth_admin.LOCKOUT_S + 1
    value = _unlock(store)
    _call("GET", "/staff/list", cookie=value, store=store)
    _call("GET", "/staff/thumb/p-nicha-1", cookie=value)
    _call("GET", "/staff/photo/p-mali-1", cookie=value)

    def boom(*_a):
        raise RuntimeError("Nicha Example")              # an exception that carries a name: only its type is logged

    monkeypatch.setattr(photos, "list_photos", boom)
    monkeypatch.setattr(photos, "thumb_bytes", boom)
    booth_admin.reset()
    value = _unlock(store)
    _call("GET", "/staff/list", cookie=value, store=store)
    (store / "gallery.npz").write_bytes(b"broken")
    (store / "people.json").write_text("{broken", encoding="utf-8")
    _call("GET", "/staff/list", cookie=value, store=store)
    out = capsys.readouterr()
    logged = caplog.text + out.out + out.err
    assert caplog.records, "nothing was logged: this test would pass for the wrong reason"
    for name in NAMES:
        assert name not in logged, name
    assert PIN not in logged


# ---- the page's source -------------------------------------------------------------------------------------

def test_the_page_loads_nothing_from_anywhere_else():
    low = PAGE.lower()
    assert "http:" not in low and "https:" not in low
    assert "<link" not in low and "@import" not in low and "<iframe" not in low
    # Its only url()s: the guest screens' font (Kantalad, 27 Nov), from this booth's own list at /theme/.
    refs = re.findall(r"url\(([^)]*)\)", PAGE)
    assert refs, "the kiosk's fonts are gone from the page"
    for ref in refs:
        assert re.fullmatch(r'"/theme/fonts/[A-Za-z0-9-]+\.(?:woff2|otf)"', ref), ref
        assert ref.strip('"')[len("/theme/"):] in THEME_FILES, ref
    assert not re.search(r"""(?:src|href|action)\s*=\s*["'](?!/|#)""", PAGE), "a src/href that is not this booth's"
    assert not re.search(r"""//[a-z0-9-]+\.[a-z]{2,}""", low), "something that looks like a host"
    for path in re.findall(r"""['"](/[a-z][^'"\s]*)['"]""", PAGE):
        # /status: the booth program's own, read for the way back to where guests start (its `return_url`).
        assert (path in ("/", "/staff", "/status") or path.startswith("/staff/")
                or path[len("/theme/"):] in THEME_FILES), path


def test_names_go_into_the_page_as_text_never_as_markup():
    script = PAGE[PAGE.index("<script>"):]
    assert "innerHTML" not in script and "insertAdjacentHTML" not in script and "document.write" not in script


def test_every_target_is_a_finger_s_size():
    assert re.search(r"--tap:\s*max\(48px", PAGE)
    assert ":focus-visible" in PAGE


# ---- in a browser, against a real server wired as booth_app.py will be ------------------------------------

class _StaffServer:
    """scripts/booth_app.py's Handler, the /staff part only: the lines handed to the parent session."""

    def __init__(self, store: Path, status=None, return_url=None):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def _staff(self, method: str, body: bytes = b"") -> None:
                code, headers, payload = booth_admin.handle(method, self.path, self.headers, body,
                                                            store=outer.store, booth_status=outer.status)
                self.send_response(code)
                for key, value in headers:
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def _send(self, body: bytes, kind: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.split("?")[0] == "/staff" or self.path.startswith("/staff/"):
                    self._staff("GET")
                    return
                if self.path.split("?")[0] == "/status":        # booth_app's: where a handed-over screen goes back to
                    self._send(json.dumps({"until": "x", "return_url": outer.return_url}).encode(), "application/json")
                    return
                if self.path.split("?")[0] == "/":               # the booth's own first screen (a stand-in)
                    self._send(b"<!doctype html><title>booth</title>the booth", "text/html; charset=utf-8")
                    return
                rel = self.path[len("/theme/"):] if self.path.startswith("/theme/") else None
                if rel in THEME_FILES:                  # the kiosk's fonts, as booth_app serves them
                    body = (ROOT / "client" / "assets" / "booth-theme" / rel).read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", THEME_FILES[rel])
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_error(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0) or 0)
                if self.path.split("?")[0].startswith("/staff/"):
                    if length > booth_admin.MAX_BODY:
                        self.send_error(413)
                        return
                    self._staff("POST", self.rfile.read(length))
                    return
                self.send_error(404)

        self.store, self.status, self.return_url = store, status, return_url
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture(scope="module")
def chromium():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the staff page's lock, list, search and photo viewer are NOT "
                    "being checked in a browser")
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch(headless=True)
    except Exception as exc:  # noqa: BLE001 -- no Chromium for playwright
        pw.stop()
        pytest.skip("headless Chromium is not installed (%s) -- the staff page is NOT being checked in a browser"
                    % str(exc).splitlines()[0])
    yield browser
    browser.close()
    pw.stop()


@pytest.fixture
def served(booth_store):
    store, photos = booth_store
    server = _StaffServer(store)
    yield server, store, photos
    server.close()


def _open(browser, server, width=1440, height=900, idle_ms=None, csp=False, away_ms=None):
    """`csp` False: the page's own policy (no eval) also stops Playwright's wait_for_function, which polls
    by evaluating a string. test_the_pages_own_policy_lets_the_page_work runs with it on. `idle_ms` / `away_ms`:
    the list's idle lock (2 min) and the lock page's way back (1 min), made short."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, bypass_csp=not csp)
    # The check-in kiosk the booth hands guests back to (BOOTH_RETURN_URL): never the internet.
    ctx.route(CHECKIN + "**", lambda route: route.fulfill(status=200, content_type="text/html", body="check-in"))
    page = ctx.new_page()
    page.set_default_timeout(5000)
    if idle_ms is not None or away_ms is not None:
        page.add_init_script("""(() => { const st = window.setTimeout;
          window.setTimeout = (f, ms, ...a) => st(f, ms === 120000 && %d >= 0 ? %d : ms === 60000 && %d >= 0 ? %d : ms, ...a);
        })();""" % (-1 if idle_ms is None else idle_ms, -1 if idle_ms is None else idle_ms,
                    -1 if away_ms is None else away_ms, -1 if away_ms is None else away_ms))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(server.url + "/staff")
    return ctx, page, errors


def _type_pin(page, digits: str):
    for d in digits:
        page.click('#pad button[data-d="%s"]' % d)
    page.click("#pinGo")


def test_the_page_unlocks_lists_searches_and_shows_a_photo(chromium, served):
    server, store, _ = served
    ctx, page, errors = _open(chromium, server)
    try:
        page.wait_for_selector("#vLock", state="visible")
        assert page.locator("#pinGo").is_disabled()
        _type_pin(page, "2469")
        page.wait_for_function("document.getElementById('pinSay').textContent.includes('not right')")
        assert "4 tries left" in page.inner_text("#pinSay")
        assert page.locator("#pinShow i").count() == 0              # the digits are gone after a try
        _type_pin(page, PIN)
        page.wait_for_selector("#vList", state="visible")
        page.wait_for_selector(".guest")
        assert page.locator(".guest").count() == len(NAMES)
        summary = page.inner_text("#sum")
        assert "5 guests registered at this booth" in summary and "2 withdrew" in summary
        assert "on their way to Emma" in summary
        assert page.locator(".day").count() >= 3
        # The cookie: HttpOnly, SameSite=Strict, and not the PIN.
        cookie = [c for c in ctx.cookies() if c["name"] == booth_admin.COOKIE][0]
        assert cookie["httpOnly"] and cookie["sameSite"] == "Strict" and PIN not in cookie["value"]
        assert page.evaluate("document.cookie").find(booth_admin.COOKIE) == -1
        # Status words per row.
        row = page.locator('.guest[data-name="%s"]' % ARTHIT)
        assert "Waiting to reach Emma" in row.inner_text() and "Scan pictures" in row.inner_text()
        assert page.locator('.guest[data-name="%s"]' % PIM).get_attribute("data-show") == "withdraw_waiting"
        # Search.
        page.fill("#q", "nicha")
        page.wait_for_function("document.querySelectorAll('.guest').length === 1")
        assert page.inner_text(".guest .g-name") == NICHA
        assert "1 of 6 shown" in page.inner_text("#shown")
        page.fill("#q", "ทดสอบ")
        page.wait_for_function("document.querySelectorAll('.guest').length === 1")
        page.fill("#q", "zzz")
        page.wait_for_selector("#empty", state="visible")
        assert "No guest matches" in page.inner_text("#empty")
        page.click("#empty button")
        page.wait_for_function("document.querySelectorAll('.guest').length === %d" % len(NAMES))
        # Thumbnails load, and one opens large.
        thumbs = page.locator('.guest[data-name="%s"] .thumb' % NICHA)
        assert thumbs.count() == 2
        page.wait_for_function("[...document.querySelectorAll('.guest[data-name=\"%s\"] .thumb img')]"
                               ".every(i => i.complete && i.naturalWidth > 0)" % NICHA)
        thumbs.nth(1).click()
        page.wait_for_selector("#viewer", state="visible")
        page.wait_for_function("document.getElementById('vImg').naturalWidth > 0")
        assert page.inner_text("#vName") == NICHA
        assert "Frame: Sea view" in page.inner_text("#vMeta") and page.inner_text("#vPos") == "2 of 2"
        assert "Not for the event screen" in page.inner_text("#vMeta")
        assert page.evaluate("document.activeElement.id") == "vClose"
        page.click("#vPrev")
        page.wait_for_function("document.getElementById('vPos').textContent === '1 of 2'")
        page.keyboard.press("Escape")
        page.wait_for_selector("#viewer", state="hidden")
        assert page.evaluate("document.activeElement.classList.contains('thumb')")
        # Lock: the names leave the page.
        page.click("#lockNow")
        page.wait_for_selector("#vLock", state="visible")
        assert page.locator(".guest").count() == 0
        assert NICHA not in page.content()
        for _ in range(40):                                  # the lock's POST clears the cookie
            if not [c for c in ctx.cookies() if c["name"] == booth_admin.COOKIE]:
                break
            page.wait_for_timeout(50)
        assert not [c for c in ctx.cookies() if c["name"] == booth_admin.COOKIE]
        assert not errors, errors
    finally:
        ctx.close()


def test_the_touch_keyboard_types_into_the_search(chromium, served):
    server, _, _ = served
    ctx, page, errors = _open(chromium, server, width=1080, height=1920)
    try:
        page.wait_for_selector("#vLock", state="visible")
        _type_pin(page, PIN)
        page.wait_for_selector(".guest")
        page.click("#q")
        page.wait_for_selector("#kb", state="visible")
        for k in "pim":
            page.locator('#kb [data-k="%s"]' % k).dispatch_event("pointerdown")
        page.wait_for_function("document.querySelectorAll('.guest').length === 1")
        assert page.input_value("#q").lower() == "pim"
        page.locator('#kb [data-k="done"]').dispatch_event("pointerdown")
        page.wait_for_selector("#kb", state="hidden")
        assert not errors, errors
    finally:
        ctx.close()


def test_the_pages_own_policy_lets_the_page_work(chromium, served):
    """With the CSP the server sends (nothing from elsewhere, no eval): unlock, list, thumbnails and the viewer
    all work, and the browser reports no violation."""
    server, _, _ = served
    ctx, page, errors = _open(chromium, server, csp=True)
    try:
        page.evaluate("""() => { window.__csp = [];
          document.addEventListener('securitypolicyviolation', e => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); }""")
        page.locator("#vLock").wait_for(state="visible")
        _type_pin(page, PIN)
        page.locator(".guest").first.wait_for()
        thumb = page.locator('.guest[data-name="%s"] .thumb' % NICHA).first
        thumb.click()
        page.locator("#viewer").wait_for(state="visible")
        for _ in range(40):
            if page.evaluate("() => document.getElementById('vImg').naturalWidth") > 0:
                break
            page.wait_for_timeout(50)
        assert page.evaluate("() => document.getElementById('vImg').naturalWidth") > 0
        # The guest screens' type, through the page's own policy (font-src 'self'): really loaded, not a fallback
        # face -- and nothing on the page set thinner than Medium 500 (owner 28 Nov: 300-449 read thin).
        loaded = page.evaluate("""async () => { await document.fonts.ready;
          return [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family); }""")
        assert loaded and set(loaded) == {"Kantalad"}, loaded
        thin = page.evaluate("""() => [...document.querySelectorAll('body *')]
          .filter(n => [...n.childNodes].some(c => c.nodeType === 3 && c.textContent.trim()))
          .filter(n => parseInt(getComputedStyle(n).fontWeight, 10) < 500)
          .map(n => n.id || n.className || n.tagName)""")
        assert thin == [], thin
        assert page.evaluate("() => window.__csp") == []
        assert not errors, errors
    finally:
        ctx.close()


def test_the_page_says_photos_are_off(chromium, served):
    server, _, photos = served
    photos.on = False
    ctx, page, _ = _open(chromium, server)
    try:
        _type_pin(page, PIN)
        page.wait_for_selector(".guest")
        assert "Souvenir photos are off on this booth" in page.inner_text("#notes")
        assert FakePhotos.OFF_TH in page.inner_text("#notes")          # the store's own reason, for staff
        assert page.locator(".thumb").count() == 0
    finally:
        ctx.close()


def test_no_pin_shows_the_closed_page(chromium, served, monkeypatch):
    server, _, _ = served
    monkeypatch.delenv("BOOTH_PIN", raising=False)
    ctx, page, _ = _open(chromium, server)
    try:
        page.wait_for_selector("#vClosed", state="visible")
        assert "BOOTH_PIN" in page.inner_text("#vClosed")
        assert not page.locator("#vLock").is_visible() and not page.locator("#vList").is_visible()
    finally:
        ctx.close()


def test_the_page_locks_itself_when_nobody_touches_it(chromium, served):
    server, _, _ = served
    ctx, page, _ = _open(chromium, server, idle_ms=600)
    try:
        _type_pin(page, PIN)
        page.wait_for_selector(".guest")
        page.wait_for_selector("#vLock", state="visible", timeout=4000)
        assert "without a touch" in page.inner_text("#pinSay")
        assert page.locator(".guest").count() == 0 and NICHA not in page.content()
    finally:
        ctx.close()


def test_a_wrong_pin_lockout_counts_down_on_the_pad(chromium, served):
    server, _, _ = served
    ctx, page, _ = _open(chromium, server)
    try:
        page.wait_for_selector("#vLock", state="visible")
        for _ in range(booth_admin.PIN_TRIES):
            _type_pin(page, "1")
            page.wait_for_timeout(80)
        page.wait_for_function("document.getElementById('pinSay').textContent.includes('Try again in')")
        assert page.locator('#pad button[data-d="1"]').is_disabled()
    finally:
        ctx.close()


@pytest.mark.parametrize("return_url", [CHECKIN, None])
@pytest.mark.parametrize("view", ["lock", "closed"])
def test_back_from_the_register_goes_where_guests_start(chromium, served, monkeypatch, return_url, view):
    """Review 27 Nov: "Back to the booth" went to the booth's own welcome (location.replace('/')), not to the
    check-in page the booth hands guests back to -- check-in was gone for every guest after. Now the booth program's
    own address for it (/status `return_url`), told "cancel" as the booth's Cancel tells it; the booth when none."""
    server, _, _ = served
    server.return_url = return_url
    if view == "closed":
        monkeypatch.delenv("BOOTH_PIN", raising=False)
    ctx, page, errors = _open(chromium, server)
    try:
        page.wait_for_selector("#v%s" % view.capitalize(), state="visible")
        entries = page.evaluate("history.length")
        page.click("#%sBack" % view)
        if return_url:
            page.wait_for_url(CHECKIN + "#booth=cancel")
        else:
            page.wait_for_url(server.url + "/")
        assert page.evaluate("history.length") == entries          # replaced: this page is not left to go "back" to
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("view", ["lock", "closed"])
def test_a_page_left_alone_goes_back_where_guests_start(chromium, served, monkeypatch, view):
    """A guest who reached the PIN page from the booth's staff panel (it opens without a PIN) and walked off used to
    leave the kiosk there for good. Left a minute without a touch it goes back by itself, told "idle": nobody is
    there, and the check-in kiosk then shows no pass it held for a handed-over guest."""
    server, _, _ = served
    server.return_url = CHECKIN
    if view == "closed":
        monkeypatch.delenv("BOOTH_PIN", raising=False)
    ctx, page, errors = _open(chromium, server, away_ms=700)
    try:
        page.wait_for_selector("#v%s" % view.capitalize(), state="visible")
        page.wait_for_url(CHECKIN + "#booth=idle", timeout=5000)
        assert not errors, errors
    finally:
        ctx.close()


def test_a_touch_keeps_the_lock_page_and_an_open_list_never_leaves_by_itself(chromium, served):
    server, _, _ = served
    server.return_url = CHECKIN
    ctx, page, errors = _open(chromium, server, away_ms=1200)
    try:
        page.wait_for_selector("#vLock", state="visible")
        for _ in range(4):                                         # somebody typing the PIN: no way back meanwhile
            page.wait_for_timeout(500)
            page.click('#pad button[data-d="1"]')
        assert page.url.startswith(server.url + "/staff")
        page.click("#pinBack")
        page.click("#pinBack")
        page.click("#pinBack")
        page.click("#pinBack")
        _type_pin(page, PIN)
        page.wait_for_selector(".guest")
        page.wait_for_timeout(2000)                                # the list locks first (2 min), it never leaves
        assert page.url.startswith(server.url + "/staff") and page.locator(".guest").count() == len(NAMES)
        assert not errors, errors
    finally:
        ctx.close()


def test_the_pin_pad_does_not_light_the_key_pressed(chromium, served):
    """Review 27 Nov: the pad's keys glowed while pressed (`#pad button:active`), which spells the PIN out for
    whoever stands behind -- the dots show no digit for that reason, and the booth's own PIN pad answers nothing."""
    server, _, _ = served
    ctx, page, _ = _open(chromium, server, width=1080, height=1920)
    looks = """b => { const s = getComputedStyle(b);
      return [s.backgroundColor, s.backgroundImage, s.boxShadow, s.borderColor, s.color, s.transform].join(' | '); }"""
    try:
        page.wait_for_selector("#vLock", state="visible")
        for sel in ('#pad button[data-d="7"]', '#pad button[data-d="0"]', "#pinBack"):
            key = page.locator(sel)
            rest = key.evaluate(looks)
            box = key.bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.mouse.down()
            pressed = key.evaluate(looks)
            page.mouse.up()
            assert pressed == rest, (sel, rest, pressed)
        assert page.locator("#pinShow i").count() == 1             # the keys did work: 7, 0, one deleted
    finally:
        ctx.close()
