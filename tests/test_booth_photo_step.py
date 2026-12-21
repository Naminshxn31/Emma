"""The scan booth's souvenir-photo step, wired (owner 27 Nov 2026: after the scan the guest may pose in a frame,
have it kept, printed or shown on the event's screen). app/booth.py's photo_* and hooks, scripts/booth_app.py's
routes, and client/booth.html's photo screens in a real Chromium with a fake camera.

Photos are kept only under a notice that says so (app/booth_photos.py `enabled`): v1, the notice in use today,
promises the pictures are deleted. These tests switch it on the way the owner would -- an approved v2 notice in
use and BOOTH_KEEP_PHOTO=on -- in a temp folder; with it off the step must not exist at all. Made-up guests,
flat-colour pictures, the robot stood in for: nothing here is anybody's face or name."""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from app import booth as booth_module, booth_admin, booth_photos, consent, enrollment, face_scan
from app.booth import Booth
from app.config import settings
from tests.test_booth import FakeLink, batch

ROOT = Path(__file__).resolve().parent.parent
V2 = "event-guest-v2"
GUEST = "Test Guest"
OTHER = "Other Guest"
#: A v2 notice as far as booth_photos can tell: the photo clause in both languages, no draft mark.
NOTICE_V2 = ("ข้อความทดสอบ\nรูปที่ระลึก (ถ้าคุณเลือกถ่าย)\n———— English ————\n"
             "A test notice\nSouvenir photo (if you choose to take one)\n")


def jpeg(colour=(200, 40, 40), size=(1280, 720)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG", quality=95)
    return out.getvalue()


def data_url(raw: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


@pytest.fixture
def store(monkeypatch, tmp_path):
    """A booth in a temp folder, photos off (v1 in use, no switch). Booth points the process's stores at its
    own folder; these put them back afterwards."""
    monkeypatch.setattr(enrollment, "ENROLLED", enrollment.ENROLLED)
    monkeypatch.setattr(settings, "face_gallery", settings.face_gallery)
    monkeypatch.setattr(settings, "face_consent_days", settings.face_consent_days)
    monkeypatch.setattr(settings, "face_threshold", settings.face_threshold)
    monkeypatch.setattr(settings, "face_scan_pin", "4321")
    monkeypatch.setattr(settings, "face_scan_enabled", True)
    monkeypatch.setattr(booth_photos, "_folder", booth_photos._folder)
    face_scan.reset()
    policies = tmp_path / "policies"
    policies.mkdir()
    (policies / "event-guest-v1.txt").write_text("ข้อความของเจ้าของ", encoding="utf-8")
    # Pinned: the repo's own notice is v2 since 28 Nov (the owner approved it); "off" here is the v1 booth.
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v1")
    monkeypatch.setattr(booth_module, "POLICY_DIR", policies)
    monkeypatch.setattr(booth_photos, "POLICY_DIR", policies)
    for name in ("BOOTH_KEEP_PHOTO", "BOOTH_PHOTO_PRINTER"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.fixture
def on(store, monkeypatch):
    """The souvenir photo switched on as the owner would: an approved v2 notice in use, BOOTH_KEEP_PHOTO=on."""
    (store / "policies" / ("%s.txt" % V2)).write_text(NOTICE_V2, encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", V2)
    monkeypatch.setenv("BOOTH_KEEP_PHOTO", "on")
    assert booth_photos.enabled(), booth_photos.why_off()
    return store


def build(store: Path, link=None) -> Booth:
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    return Booth(store / "booth", until=until, link=link if link is not None else FakeLink())


def saved(b: Booth, name=GUEST, seed=1) -> dict:
    """Start, agree, every pose (a seeded batch), save under `name`."""
    assert b.start()["ok"]
    assert b.answer(True)["ok"]
    b._scan = enrollment.Session(pending=batch(seed))
    r = b.save(name)
    assert r["ok"], r
    return r


def jpgs(store: Path) -> list[Path]:
    folder = store / "booth" / "photos"
    return sorted(folder.glob("*.jpg")) if folder.is_dir() else []


def _app():
    spec = importlib.util.spec_from_file_location("booth_app_photo_test", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Req:
    """booth_app's Handler with no socket: what it would send."""

    def __init__(self, mod, method, path, body=b"", origin="http://127.0.0.1:8771", host="127.0.0.1:8771"):
        self.h = h = mod.Handler.__new__(mod.Handler)
        h.headers = {"Host": host, "Content-Length": str(len(body))}
        if origin:
            h.headers["Origin"] = origin
        h.rfile, h.wfile, h.path = io.BytesIO(body), io.BytesIO(), path
        self.sent = []
        h._send = lambda payload, content_type="application/json", status=200: self.sent.append(
            (status, content_type, payload))
        h.send_error = lambda code, *a: self.sent.append((code, None, None))
        h.send_response = lambda code, *a: self.sent.append((code, "raw", None))
        h.send_header = lambda k, v: self.sent.append(("header", k, v))
        h.end_headers = lambda: None
        getattr(mod.Handler, "do_" + method)(h)

    @property
    def status(self):
        return self.sent[0][0]

    def json(self):
        return self.sent[0][2]


def post(mod, path, doc):
    return _Req(mod, "POST", path, json.dumps(doc).encode("utf-8"))


# ---- off: the step does not exist -----------------------------------------------------------------------

def test_off_the_save_offers_no_photo_and_every_photo_road_refuses(store):
    b = build(store)
    r = saved(b)
    assert r["photo"] is False and b._photo is None
    assert b.photo_frames() == {"ok": True, "on": False, "frames": []}
    assert b.photo_preview(data_url(jpeg()), "mount")["error"] == "off"
    assert b.photo_keep("mount")["error"] == "off"
    status = b.status()
    assert status["photos"] is False and "BOOTH_KEEP_PHOTO" in status["photos_why"] and status["printer"] is False
    assert jpgs(store) == []


def test_off_the_doors_refuse_in_the_guests_language(store, monkeypatch):
    mod = _app()
    b = build(store)
    monkeypatch.setattr(mod, "BOOTH", b)
    saved(b)
    r = post(mod, "/photo/preview", {"image": data_url(jpeg()), "frame": "mount", "lang": "en"}).json()
    assert r["ok"] is False and r["reason"] == "Souvenir photos are not on at this booth"
    assert r["also"]["reason"] == booth_module.PHOTO_TH["off"]               # Thai beneath it
    assert _Req(mod, "GET", "/frame/mount.png").status == 404                 # no overlay while off
    assert _Req(mod, "GET", "/frames").json() == {"ok": True, "on": False, "frames": []}


# ---- on: kept under the name this session saved ------------------------------------------------------------

def test_the_photo_is_kept_under_the_name_this_session_saved(on):
    b = build(on)
    r = saved(b)
    assert r["photo"] is True and b._photo["name"] == GUEST
    frames = b.photo_frames()
    assert frames["on"] is True and [f["id"] for f in frames["frames"]] == ["mount", "view", "medal"]
    assert all(f["size"] == [1080, 1350] and len(f["window"]) == 4 for f in frames["frames"])
    raw = jpeg()
    p = b.photo_preview(data_url(raw), "medal")
    assert p["ok"] and p["image"].startswith("data:image/jpeg;base64,")
    shown = base64.b64decode(p["image"].split(",", 1)[1])
    assert shown == booth_photos.compose(raw, "medal")                   # exactly what would be kept
    # The preview stores nothing: no file, no index -- the raw shot waits in memory.
    assert jpgs(on) == [] and not (on / "booth" / "photos" / "index.json").exists()
    assert b._photo["shot"] == raw
    k = b.photo_keep("medal")
    assert k["ok"] and k["screen"] is False and k["printer"] is False
    (listed,) = booth_photos.list_photos()
    assert listed["id"] == k["id"] and listed["name"] == GUEST and listed["frame"] == "medal"
    assert listed["expires_at"] == consent.load()[GUEST]["expires_at"]        # their consent's own end
    assert b._photo["shot"] is None and b._photo["ids"] == [k["id"]]          # kept: the raw shot let go
    assert len(jpgs(on)) == 1


def test_the_page_cannot_name_whose_photo_it_is(on, monkeypatch):
    mod = _app()
    b = build(on)
    monkeypatch.setattr(mod, "BOOTH", b)
    consent.record(OTHER, by=OTHER, version=V2, days=3)                       # somebody else with a live record
    # No save in this session: there is nobody's photo to take, whatever name the body carries.
    r = post(mod, "/photo/preview", {"image": data_url(jpeg()), "frame": "view", "name": OTHER, "lang": "en"}).json()
    assert r["ok"] is False and r["error"] == "no_session"
    saved(b)
    assert post(mod, "/photo/preview", {"image": data_url(jpeg()), "frame": "view", "name": OTHER}).json()["ok"]
    k = post(mod, "/photo", {"frame": "view", "name": OTHER, "lang": "en"}).json()
    assert k["ok"]
    assert [p["name"] for p in booth_photos.list_photos()] == [GUEST]


def test_keep_is_only_for_the_shot_shown_in_that_frame(on):
    b = build(on)
    saved(b)
    assert b.photo_keep("mount")["error"] == "not_previewed"
    assert b.photo_preview(data_url(jpeg()), "mount")["ok"]
    assert b.photo_keep("view")["error"] == "not_previewed"                   # framed one way, kept another: no
    assert b.photo_preview("data:image/jpeg;base64,!!!", "mount")["error"] == "bad_image"
    assert b.photo_preview(data_url(b"not a picture"), "mount")["error"] == "bad_image"
    assert b.photo_preview(data_url(jpeg()), "no-such-frame")["error"] == "bad_frame"
    assert b.photo_preview("https://example.invalid/a.jpg", "mount")["error"] == "bad_image"
    assert jpgs(on) == []


def test_the_raw_shot_leaves_memory_on_cancel_idle_and_the_next_guest(on):
    b = build(on)
    saved(b, GUEST, seed=1)
    b.photo_preview(data_url(jpeg()), "view")
    b.cancel()
    assert b._photo is None and b.photo_keep("view")["error"] == "no_session"
    saved(b, "Guest Two", seed=2)
    b.photo_preview(data_url(jpeg()), "view")
    b.sweep(b._touched + booth_module.IDLE_S + 1)                              # walked off
    assert b._photo is None
    saved(b, "Guest Three", seed=3)
    b.photo_preview(data_url(jpeg()), "view")
    assert b.start()["ok"] and b._photo is None                                # the next guest starts
    assert jpgs(on) == []


def test_a_refused_scan_is_offered_no_photo(on):
    b = build(on, FakeLink(status=409, body={"ok": False, "error": "same_face"}))
    r = saved(b)
    assert r["robot"] == "refused" and r["photo"] is False and b._photo is None


def test_the_event_screen_and_print_only_for_this_sessions_photo(on, monkeypatch):
    b = build(on)
    consent.record(OTHER, by=OTHER, version=V2, days=3)
    theirs = booth_photos.save(OTHER, jpeg((0, 0, 200)), "view", expires_at=consent.load()[OTHER]["expires_at"])["id"]
    saved(b)
    b.photo_preview(data_url(jpeg()), "mount")
    mine = b.photo_keep("mount")["id"]
    assert b.photo_screen(theirs, True)["error"] == "not_found"
    assert b.photo_screen(mine, "yes") == {"ok": True, "screen": False}         # only JSON true is a yes
    assert b.photo_screen(mine, True) == {"ok": True, "screen": True}
    assert {p["id"]: p["screen"] for p in booth_photos.list_photos()} == {theirs: False, mine: True}
    printed = []

    def fake_print(photo_id):
        printed.append(photo_id)
        return {"ok": True, "hardware": "sent", "error": None} if len(printed) == 1 else \
            {"ok": False, "hardware": "failed", "error": "too_many"}

    monkeypatch.setattr(booth_photos, "print_photo", fake_print)
    assert b.photo_print(theirs)["error"] == "not_found" and printed == []
    assert b.photo_print(mine) == {"ok": True, "hardware": "sent"}
    again = b.photo_print(mine)
    assert again["ok"] is False and again["reason"] == booth_module.PRINT_TH["too_many"]
    b.cancel()                                                                 # the guest is done
    assert b.photo_screen(mine, False)["error"] == "not_found"


def test_print_is_offered_only_where_a_printer_prints_paper(monkeypatch):
    monkeypatch.delenv("BOOTH_PHOTO_PRINTER", raising=False)
    monkeypatch.setattr(settings, "print_enabled", True)
    assert booth_module.printer_ready() is False
    monkeypatch.setenv("BOOTH_PHOTO_PRINTER", "Microsoft Print to PDF")       # a dialog on the screen, not paper
    assert booth_module.printer_ready() is False
    monkeypatch.setenv("BOOTH_PHOTO_PRINTER", "Booth Photo Printer")
    assert booth_module.printer_ready() is True
    monkeypatch.setattr(settings, "print_enabled", False)
    assert booth_module.printer_ready() is False


# ---- the photos go with the guest -------------------------------------------------------------------------

def _kept(b: Booth, name=GUEST, seed=1) -> str:
    saved(b, name, seed)
    b.photo_preview(data_url(jpeg()), "mount")
    return b.photo_keep("mount")["id"]


def test_withdrawal_takes_the_photos(on):
    b = build(on)
    _kept(b)
    r = b.revoke(GUEST, "4321")
    assert r["ok"] and r["photos_removed"] is True
    assert booth_photos.list_photos() == [] and jpgs(on) == []


def test_a_withdrawal_whose_photos_cannot_go_says_so(on):
    b = build(on)
    _kept(b)
    (on / "booth" / "photos" / "index.json").write_text("{half", encoding="utf-8")
    r = b.revoke(GUEST, "4321")
    assert r["ok"] is True and r["photos_removed"] is False                   # said to the staff, not hidden
    assert consent.status(GUEST) == consent.REVOKED                           # the face data is withdrawn anyway
    page = (ROOT / "client" / "booth.html").read_text(encoding="utf-8")
    assert "r.photos_removed === false" in page


def test_a_refusal_after_the_photo_takes_it(on):
    link = FakeLink()
    link.down = True                                                           # the robot is away at the save
    b = build(on, link)
    kept = _kept(b)
    assert booth_photos.photo_path(kept) is not None
    link.down, link.status, link.body = False, 409, {"ok": False, "error": "same_face"}
    b.flush()                                                                  # the queue reaches it: refused
    assert booth_photos.list_photos() == [] and jpgs(on) == [] and b._photo is None


def test_the_purge_takes_photos_whose_guest_has_no_live_record(on):
    b = build(on)
    _kept(b)
    consent.revoke(GUEST)                                                      # withdrawn some other way
    assert len(jpgs(on)) == 1
    b.purge()
    assert jpgs(on) == [] and booth_photos.list_photos() == []


def test_wipe_takes_the_photos_folder(on):
    b = build(on)
    _kept(b)
    assert b.wipe()["ok"] is True
    assert not (on / "booth" / "photos").exists() and b._photo is None


# ---- the doors ------------------------------------------------------------------------------------------

def test_the_doors_for_the_photo_step(on, monkeypatch):
    mod = _app()
    b = build(on)
    monkeypatch.setattr(mod, "BOOTH", b)
    saved(b)
    frames = _Req(mod, "GET", "/frames").json()
    assert frames["on"] is True and {f["id"] for f in frames["frames"]} == {"mount", "view", "medal"}
    overlay = _Req(mod, "GET", "/frame/view.png")
    assert overlay.sent[0][:2] == (200, "image/png") and overlay.sent[0][2].startswith(b"\x89PNG")
    assert _Req(mod, "GET", "/frame/..%2Fframes.png").status == 404
    assert _Req(mod, "GET", "/frame/nothing.png").status == 404
    # The check-in kiosk's sky and the booth's type (27 Nov): only the listed files, each with its own type, nothing
    # else under client/. The type is Kantalad's four faces (owner 27 Nov: "ฟ้อนก็เอา kantalad") -- licensed and
    # gitignored, so served when this machine has them and a 404 (never another file) when it does not.
    theme = ROOT / "client" / "assets" / "booth-theme"
    faces = sorted(rel for rel in mod.THEME_FILES if rel.startswith("fonts/"))
    assert faces == ["fonts/Kantalad-%s.otf" % n for n in ("Bold", "Medium", "Regular", "SemiBold")], faces
    assert {mod.THEME_FILES[rel] for rel in faces} == {"font/otf"}
    earth = _Req(mod, "GET", "/theme/img/earth.jpg")
    assert earth.sent[0][:2] == (200, "image/jpeg") and earth.sent[0][2] == (theme / "img" / "earth.jpg").read_bytes()
    for rel in mod.THEME_FILES:
        r = _Req(mod, "GET", "/theme/" + rel)
        if (theme / rel).is_file():
            assert r.status == 200 and r.sent[0][1] == mod.THEME_FILES[rel] and r.sent[0][2] == (theme / rel).read_bytes(), rel
        else:
            assert r.status == 404, rel
    for bad in ("/theme/../booth.html", "/theme/..%2F..%2Fbooth.html", "/theme/fonts/", "/theme/fonts/Inter.ttf",
                "/theme/img/nebula.jpg/", "/theme/FONTS/Kantalad-Bold.otf", "/font/Inter.ttf",
                # the kiosk's old type is no longer the booth's: off the list, never served
                "/theme/fonts/Jost-var.woff2", "/theme/fonts/Poppins-Regular.woff2", "/theme/fonts/Prompt-Thai-400.woff2"):
        assert _Req(mod, "GET", bad).status == 404, bad
    # Another site's page cannot read them either (the same door as every other route).
    assert _Req(mod, "GET", "/theme/img/earth.jpg", origin="http://evil.example").status == 403
    p = post(mod, "/photo/preview", {"image": data_url(jpeg()), "frame": "view", "lang": "th"}).json()
    assert p["ok"] is True
    k = post(mod, "/photo", {"frame": "view", "screen": False, "lang": "th"}).json()
    assert k["ok"] is True
    assert post(mod, "/photo/screen", {"id": k["id"], "allowed": True}).json() == {"ok": True, "screen": True}
    r = post(mod, "/photo/print", {"id": k["id"], "lang": "en"}).json()      # no printer set
    assert r["ok"] is False and r["reason"] == "Couldn't print. Please ask our staff"
    assert "พิมพ์ไม่สำเร็จ" in r["also"]["reason"]
    assert {"/photo/preview", "/photo", "/photo/screen", "/photo/print"} <= mod.GUEST_ROUTES
    # Another site's page: refused before anything, like every door here.
    other = _Req(mod, "POST", "/photo", json.dumps({"frame": "view"}).encode(), origin="https://evil.example")
    assert other.status == 403


def test_the_staff_register_is_wired_behind_the_same_door(store, monkeypatch):
    mod = _app()
    b = build(store)
    monkeypatch.setattr(mod, "BOOTH", b)
    page = _Req(mod, "GET", "/staff")
    assert page.sent[0] == (200, "raw", None)
    assert ("header", "Content-Type", "text/html; charset=utf-8") in page.sent
    assert page.h.wfile.getvalue() == (ROOT / "client" / "booth-admin.html").read_bytes()
    big = _Req(mod, "POST", "/staff/unlock", b"{" + b" " * (booth_admin.MAX_BODY + 1) + b"}")
    assert big.status == 413
    locked = _Req(mod, "POST", "/staff/lock", b"{}")
    assert locked.status == 200 and any(s[:2] == ("header", "Set-Cookie") for s in locked.sent)
    # A page on another name that re-resolves to 127.0.0.1 (DNS rebinding) gets nothing, as everywhere here.
    assert _Req(mod, "GET", "/staff", origin=None, host="rebind.example:8771").status == 403
    booth_html = (ROOT / "client" / "booth.html").read_text(encoding="utf-8")
    assert 'href="/staff"' in booth_html                                      # the kiosk's only way in


def test_status_and_check_say_whether_photos_are_on(on, monkeypatch, capsys):
    b = build(on)
    s = b.status()
    assert s["photos"] is True and s["photos_why"] is None and s["printer"] is False
    mod = _app()
    monkeypatch.setattr(booth_module, "DEFAULT_STORE", on / "booth")
    monkeypatch.setattr(mod.faces, "available", lambda: True)
    monkeypatch.setattr(mod, "_link", lambda: (None, "no robot in this test"))
    monkeypatch.setenv("BOOTH_CONSENT_UNTIL", (datetime.now(timezone.utc).astimezone()
                                               + timedelta(days=30)).isoformat(timespec="seconds"))
    mod.check()
    out = capsys.readouterr().out
    assert "รูปที่ระลึก: เปิด (กรอบรูป 3 แบบ)" in out and "BOOTH_PHOTO_PRINTER" in out
    monkeypatch.delenv("BOOTH_KEEP_PHOTO")
    mod.check()
    out = capsys.readouterr().out
    assert "[ -- ] รูปที่ระลึก: ปิด — BOOTH_KEEP_PHOTO" in out                 # a note, not a failure


# ---- two languages on every guest line ---------------------------------------------------------------------

def test_every_reply_carries_the_other_language_and_no_pixel_counts():
    reply = {"ok": False, "prompt": "มองตรงมาที่กล้อง", "reason": "เข้ามาใกล้อีกนิด (90px ขอ 120px เผื่อท่าถอยหลัง)"}
    en = booth_module.bilingual(dict(reply), "en")
    assert en["prompt"] == "Look straight at the camera" and en["reason"] == "Come a little closer"
    assert en["also"] == {"prompt": "มองตรงมาที่กล้อง", "reason": "เข้ามาใกล้อีกนิด"}
    th = booth_module.bilingual(dict(reply), "th")
    assert th["reason"] == "เข้ามาใกล้อีกนิด" and th["also"]["reason"] == "Come a little closer"
    # A sentence the same in both is not said twice.
    assert "also" not in booth_module.bilingual({"ok": True, "reason": "Already English"}, "en")


def test_every_photo_sentence_has_english():
    for line in list(booth_module.PHOTO_TH.values()) + list(booth_module.PRINT_TH.values()) + [
            booth_module._PRINT_STAFF]:
        assert booth_module.to_en(line) != booth_module.EN_FALLBACK, line


def test_the_side_already_taken_is_told_to_the_screen(store):
    """enrollment takes either side first: the arrow for "the other side" points by what was taken."""
    b = build(store)
    b.start()
    b.answer(True)
    shots = batch(1)
    shots[1]["side"], shots[2]["side"] = -1, 1
    b._scan = enrollment.Session(pending=shots[:2])
    assert booth_module._turned(b._scan) == [-1]
    b._scan = enrollment.Session(pending=shots[:3])
    assert booth_module._turned(b._scan) == [-1, 1]
    assert b.look("not a picture")["reason"]                                   # a refusal has no `turned`


# ---- the page, in a real Chromium against the real booth program (fake camera) ------------------------------

from tests.test_booth_keyboard import chromium  # noqa: E402,F401 -- the module-scoped browser fixture


class _Server:
    def __init__(self, mod, b: Booth):
        from http.server import ThreadingHTTPServer

        mod.BOOTH = b
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
        self.url = "http://127.0.0.1:%d/" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _every_pose_in(b: Booth):
    """The camera's judgement stood in for (no face model here): the first look after "I agree" is every pose."""
    def look(image, full_width=None):
        with b._lock:
            if b._scan is not None and b._consented and not b._scan.pending_count:
                b._scan = enrollment.Session(pending=batch(7))
            steps = b._scan.state()["steps"] if b._scan is not None else []
        return {"ok": True, "step": None, "box": None, "steps": steps}
    b.look = look


def _to_saved(page, name="test guest"):
    page.locator("#begin").tap()
    page.locator("#yes").wait_for(state="visible")
    page.locator("#yes").tap()
    page.locator("#scanGo").wait_for(state="visible")             # the tips, before the camera
    page.locator("#scanGo").tap()
    page.locator("#sName.on").wait_for(timeout=8000)
    for ch in name:
        page.locator('#kb [data-k="%s"]' % ("space" if ch == " " else ch)).tap()
    page.locator("#save").tap()


@pytest.fixture
def served(monkeypatch):
    made = []

    def start(b):
        mod = _app()
        monkeypatch.setattr(mod, "BOOTH", b)
        s = _Server(mod, b)
        made.append(s)
        return s

    yield start
    for s in made:
        s.close()


def _context(chromium, size=(1080, 1920)):
    ctx = chromium.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True, permissions=["camera"])
    page = ctx.new_page()
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return ctx, page, errors


def test_the_photo_step_end_to_end_with_a_fake_camera(chromium, on, served):
    b = build(on)
    _every_pose_in(b)
    server = served(b)
    ctx, page, errors = _context(chromium)
    try:
        page.clock.install()                                   # time flows; the saved moment's wait is skipped below
        page.goto(server.url)
        page.wait_for_timeout(400)
        _to_saved(page)
        page.locator("#sPhotoAsk.on").wait_for()
        assert page.locator("#stepPhoto").is_visible()          # the step exists on this booth
        assert page.locator("#progress li.on b").inner_text() == "4"
        assert page.locator("#askFrames img").count() == 3
        page.locator("#photoGo").tap()
        page.locator("#sPhoto.on").wait_for()
        page.wait_for_function("document.getElementById('pvideo').videoWidth > 0")
        # The live preview: the camera where compose will put it, mirrored like a mirror, the frame over it.
        assert page.evaluate("getComputedStyle(document.querySelector('#pwin video')).transform") \
            .startswith("matrix(-1")
        page.locator('#frames [data-frame="medal"]').tap()
        assert page.locator("#poverlay").get_attribute("src") == "/frame/medal.png"
        win = page.evaluate("(() => { const s = document.getElementById('pwin').style; "
                            "return [s.left, s.top, s.width, s.height]; })()")
        assert [round(float(v[:-1]), 2) for v in win] == [11.11, 13.33, 77.78, 62.22]   # 120,180 840x840 of 1080x1350
        page.locator("#shoot").tap()
        page.locator("#count.on").wait_for(timeout=2000)        # 3-2-1, on the picture itself
        assert page.locator("#count").inner_text() == "3"
        page.locator("#sPhotoResult.on").wait_for(timeout=10000)
        src = page.locator("#presult").get_attribute("src")
        assert src.startswith("data:image/jpeg;base64,")
        shown = Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1])))
        assert shown.size == (1080, 1350)                       # the framed picture, from the booth program
        assert jpgs(on) == []                                   # shown, not kept
        page.locator("#keep").tap()
        page.locator("#sPhotoShare.on").wait_for()
        page.locator("#shareYes").tap()
        # Saved: said in place for a moment -- no DONE page, so no souvenir panel and no Print on it (owner 27 Nov: "หน้า
        # ในรูปไม่ต้องมี", the page with "Your souvenir photo is kept / Print my photo").
        page.locator("#sName.is-done").wait_for()
        assert page.locator("#doneKeep").count() == 0 and page.locator("#print").count() == 0
        (kept,) = booth_photos.list_photos()
        assert kept["name"] == "Test Guest" and kept["frame"] == "medal" and kept["screen"] is True
        assert len(jpgs(on)) == 1
        # The camera that took it: at least what the photo asks for (the fake device gives what it is asked).
        assert page.evaluate("document.getElementById('pvideo').srcObject") is None
        page.clock.fast_forward(30000)                         # the saved moment (no check-in here: its welcome)
        page.locator("#sWelcome.on").wait_for(timeout=5000)
        for sel in ("#presult", "#shareImg"):
            assert page.locator(sel).get_attribute("src") is None, sel     # nobody's picture left for the next
        page.wait_for_timeout(300)
        assert b._photo is None                                 # and the booth program let go of the step
        assert not errors, errors
    finally:
        ctx.close()


def test_the_camera_is_asked_for_full_resolution_for_the_photo(chromium, on, served):
    b = build(on)
    _every_pose_in(b)
    server = served(b)
    ctx, page, errors = _context(chromium, (768, 1366))
    try:
        page.goto(server.url)
        _to_saved(page, "ab")
        page.locator("#sPhotoAsk.on").wait_for()
        page.locator("#photoGo").tap()
        page.wait_for_function("document.getElementById('pvideo').videoWidth > 0")
        w, h = page.evaluate("[document.getElementById('pvideo').videoWidth, document.getElementById('pvideo').videoHeight]")
        assert w >= 1920 and h >= 1080, (w, h)
        # Skip: nothing kept, the step let go, straight to done.
        page.locator("#pickSkip").tap()
        page.locator("#sName.is-done").wait_for()
        assert jpgs(on) == []
        page.wait_for_timeout(300)
        assert b._photo is None
        assert not errors, errors
    finally:
        ctx.close()


def test_with_photos_off_the_step_never_appears(chromium, store, served):
    b = build(store)
    _every_pose_in(b)
    server = served(b)
    ctx, page, errors = _context(chromium)
    try:
        page.goto(server.url)
        page.wait_for_timeout(400)
        _to_saved(page)
        page.locator("#sName.is-done").wait_for()
        assert page.locator("#stepPhoto").is_hidden()
        assert page.locator("#progress li.on b").inner_text() == "3"         # read, scan, name: three steps
        # Photos off (the default): the saved moment is the tick and one line -- no photo panel, no Print, no picture.
        assert page.locator("#nameDone img").count() == 0 and page.locator("#doneKeep").count() == 0
        assert page.locator("#print").count() == 0
        assert page.locator("#doneText").inner_text().startswith("Emma will greet you by name")
        assert not any(p in page.evaluate("performance.getEntriesByType('resource').map(e => e.name).join(' ')")
                       for p in ("/frames", "/frame/"))
        assert not errors, errors
    finally:
        ctx.close()
