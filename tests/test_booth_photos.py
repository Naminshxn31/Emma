"""The scan booth's souvenir photo (app/booth_photos.py) and its frames
(data/booth/frames/, scripts/render_booth_frames.py). No camera, no printer, no
browser: made-up guests, flat-colour pictures, the pinned overlays as they are."""
from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from app import booth, booth_photos, consent, enrollment, faces

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "data" / "booth" / "frames"
V2 = "event-guest-v2"
GUEST = "คุณทดสอบ หนึ่ง"
OTHER = "Test Guest Two"
#: The v2 clause the notice must carry for photos to be kept (both languages).
CLAUSE = "รูปที่ระลึก (ถ้าคุณเลือกถ่าย)\n...\nSouvenir photo (if you choose to take one)\n"
#: The approved v2 notice (28 Nov), and the draft it was: the same words under the draft's first line.
APPROVED_V2 = ROOT / "data" / "policies" / "event-guest-v2.txt"
DRAFT_LINE = ("ร่างรออนุมัติ — DRAFT for the owner's approval, not for guests: the booth refuses to open on this line "
              "{draft_not_approved}")


def draft_bytes() -> bytes:
    """What event-guest-v2.draft.txt was before the owner approved it (CRLF, the mark line, a blank line, the words)."""
    return (DRAFT_LINE + "\r\n\r\n").encode("utf-8") + APPROVED_V2.read_bytes()


def jpeg(colour=(200, 40, 40), size=(1280, 720)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG", quality=95)
    return out.getvalue()


def later(days=3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")


@pytest.fixture
def store(monkeypatch, tmp_path):
    """The booth's store in a temp folder: consent records beside it, photos in it.
    Nothing switched on: whatever this machine's .env says."""
    monkeypatch.setattr(enrollment, "ENROLLED", tmp_path / "booth" / "enrolled")
    monkeypatch.setattr(booth_photos, "_folder", tmp_path / "booth" / "photos")
    policies = tmp_path / "policies"
    policies.mkdir()
    monkeypatch.setattr(booth_photos, "POLICY_DIR", policies)
    monkeypatch.delenv("BOOTH_KEEP_PHOTO", raising=False)
    monkeypatch.delenv("BOOTH_PHOTO_PRINTER", raising=False)
    return tmp_path


@pytest.fixture
def on(store, monkeypatch):
    """The approved v2 notice in use, the switch on, a made-up guest who agreed to it."""
    (store / "policies" / ("%s.txt" % V2)).write_text(CLAUSE, encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", V2)
    monkeypatch.setenv("BOOTH_KEEP_PHOTO", "on")
    consent.record(GUEST, by=GUEST, version=V2, days=3)
    consent.record(OTHER, by=OTHER, version=V2, days=3)
    return store


def files(store) -> list[Path]:
    folder = store / "booth" / "photos"
    return sorted(folder.iterdir()) if folder.is_dir() else []


# -- off unless the words say so -------------------------------------------------------

def test_off_by_default(store, monkeypatch):
    (store / "policies" / ("%s.txt" % V2)).write_text(CLAUSE, encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", V2)
    consent.record(GUEST, by=GUEST, version=V2, days=3)
    assert not booth_photos.enabled()
    assert "BOOTH_KEEP_PHOTO" in booth_photos.why_off()
    assert booth_photos.save(GUEST, jpeg(), "mount", expires_at=later()) == {"ok": False, "error": "off"}
    assert not [p for p in files(store) if p.suffix == ".jpg"]


def test_refused_under_the_v1_notice(store, monkeypatch):
    """v1 promises the pictures are deleted: no photo is kept under it, switch or not."""
    monkeypatch.setenv("BOOTH_KEEP_PHOTO", "on")
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v1")
    (store / "policies" / "event-guest-v1.txt").write_bytes(
        (ROOT / "data" / "policies" / "event-guest-v1.txt").read_bytes())
    consent.record(GUEST, by=GUEST, version="event-guest-v1", days=3)
    assert not booth_photos.enabled()
    assert booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())["error"] == "off"


def test_a_v1_guest_gets_no_photo_even_once_v2_is_in_use(on):
    """The words a record was given under decide, not the notice on the screen today."""
    consent.record("คุณเมื่อวาน", by="คุณเมื่อวาน", version="event-guest-v1", days=3)
    assert booth_photos.enabled()
    assert booth_photos.save("คุณเมื่อวาน", jpeg(), "mount", expires_at=later())["error"] == "no_consent"
    assert booth_photos.save("nobody here", jpeg(), "mount", expires_at=later())["error"] == "no_consent"
    consent.revoke(GUEST)
    assert booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())["error"] == "no_consent"


def test_a_draft_notice_never_turns_photos_on(store, monkeypatch):
    monkeypatch.setenv("BOOTH_KEEP_PHOTO", "on")
    draft = draft_bytes()
    # the draft under its own name, the draft renamed with its first line kept, a v2 without the clause
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v2.draft")
    (store / "policies" / "event-guest-v2.draft.txt").write_bytes(draft)
    assert not booth_photos.enabled()
    monkeypatch.setattr(consent, "EVENT_GUEST", V2)
    (store / "policies" / ("%s.txt" % V2)).write_bytes(draft)
    assert not booth_photos.enabled() and "ร่าง" in booth_photos.why_off()
    (store / "policies" / ("%s.txt" % V2)).write_text("ข้อความที่ไม่มีหัวข้อรูป Souvenir photo", encoding="utf-8")
    assert not booth_photos.enabled()
    # with the draft line gone and the clause there: on
    text = draft.decode("utf-8").split("\r\n", 2)[2]
    (store / "policies" / ("%s.txt" % V2)).write_text(text, encoding="utf-8")
    assert booth_photos.enabled()


def test_the_draft_would_not_open_the_booth_and_the_approved_notice_does():
    """Renamed without removing its first line, the booth itself refuses it (a blank nothing fills); the approved
    file is those words with the line gone (and v1's words otherwise, below)."""
    draft = draft_bytes().decode("utf-8").replace("\r\n", "\n")
    assert APPROVED_V2.read_text(encoding="utf-8") == draft.split("\n", 2)[2]
    # v2's words stay approved; the booth showed v3 from 29 Nov (v2 + the project computer's copy: test_guest_archive)
    # and v4 from 30 Nov (v3 + the staff phone's queue: test_booth_queue)
    assert consent.EVENT_GUEST == "event-guest-v4" and not (ROOT / "data" / "policies" / "event-guest-v2.draft.txt").exists()
    until = datetime.now(timezone.utc) + timedelta(days=30)
    text, why = booth.notice(draft, until, {"controller": "บริษัททดสอบ", "contact": "000"})
    assert text is None and "draft_not_approved" in why
    body = draft.split("\n", 2)[2]
    assert booth.notice(body, until, {"controller": "บริษัททดสอบ", "contact": "000"})[0] is not None
    v1 = (ROOT / "data" / "policies" / "event-guest-v1.txt").read_text(encoding="utf-8")
    # v1's words, unchanged, up to the insert -- but for the staff phone's (owner, 28 Nov): its own section, and the
    # one Thai sentence that says where the face data stays, which now says where a phone's pictures go too. Both
    # taken back out exactly, so any other change still shows here.
    phone = body.index("สแกนด้วยโทรศัพท์ของเจ้าหน้าที่\n")
    restored = body[:phone] + body[body.index("\n\n", phone) + 2:]
    restored = restored.replace(
        "• ข้อมูลใบหน้าคำนวณที่ตู้นี้ และอยู่ในเครื่องของเราเท่านั้น (ตู้นี้และตัวหุ่น) ไม่ถูกส่งออกไปที่ใด ภาพที่ถ่ายด้วยโทรศัพท์ของ"
        "เจ้าหน้าที่ (ถ้าใช้) ส่งตรงถึงตู้นี้ผ่าน Wi-Fi ของเราเอง และไม่ถูกเก็บไว้ในโทรศัพท์",
        "• ข้อมูลใบหน้าอยู่ในเครื่องของเราเท่านั้น (ตู้นี้และตัวหุ่น) ไม่ถูกส่งออกไปที่ใด")
    assert restored.startswith(v1.split("เก็บนานแค่ไหน")[0])


# -- keep, list, serve -----------------------------------------------------------------

def test_save_list_path_thumb(on):
    r = booth_photos.save(GUEST, jpeg(), "mount", expires_at=later(), screen=True)
    assert r["ok"] and re.fullmatch(r"[0-9a-f]{32}", r["id"]) and r["screen"] is True
    listed = booth_photos.list_photos()
    assert [p["id"] for p in listed] == [r["id"]]
    assert {"id", "name", "taken_at", "frame", "expires_at"} <= set(listed[0])
    assert listed[0]["name"] == GUEST and listed[0]["frame"] == "mount"
    path = booth_photos.photo_path(r["id"])
    assert path is not None and path.parent == on / "booth" / "photos"
    with Image.open(path) as img:
        assert img.size == (1080, 1350) and img.format == "JPEG" and not img.info.get("exif")
    thumb = Image.open(io.BytesIO(booth_photos.thumb_bytes(r["id"])))
    assert thumb.width <= 432 and thumb.height <= 540
    assert booth_photos.photo_path("../index") is None and booth_photos.thumb_bytes("0" * 32) is None
    assert booth_photos.set_screen(r["id"], "yes") == {"ok": True, "screen": False}   # only true is a yes
    assert booth_photos.list_photos()[0]["screen"] is False


def test_a_photo_swapped_on_disk_is_not_served(on):
    """What is printed or shown is the picture the guest saw framed, not a file put in its place."""
    r = booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())
    (on / "booth" / "photos" / ("%s.jpg" % r["id"])).write_bytes(jpeg((0, 255, 0)))
    assert booth_photos.photo_path(r["id"]) is None and booth_photos.thumb_bytes(r["id"]) is None


def test_a_photo_never_outlives_the_face_consent(on):
    record = consent.load()[GUEST]
    r = booth_photos.save(GUEST, jpeg(), "view", expires_at=later(days=300))
    assert r["ok"] and r["expires_at"] == record["expires_at"]
    assert booth_photos.save(GUEST, jpeg(), "view", expires_at="2020-01-01T00:00:00+07:00")["error"] == "bad_expiry"
    assert booth_photos.save(GUEST, jpeg(), "view", expires_at="soon")["error"] == "bad_expiry"


def test_bad_inputs_are_refused_and_nothing_is_written(on):
    assert booth_photos.save(GUEST, jpeg(), "no-such-frame", expires_at=later())["error"] == "bad_frame"
    assert booth_photos.save(GUEST, b"not a picture", "mount", expires_at=later())["error"] == "bad_image"
    assert booth_photos.save(GUEST, b"", "mount", expires_at=later())["error"] == "bad_image"
    assert not files(on)


def test_one_guest_keeps_a_few_not_twenty(on):
    for _ in range(booth_photos.MAX_PER_GUEST):
        assert booth_photos.save(GUEST, jpeg(), "medal", expires_at=later())["ok"]
    assert booth_photos.save(GUEST, jpeg(), "medal", expires_at=later())["error"] == "too_many"
    assert booth_photos.save(OTHER, jpeg(), "medal", expires_at=later())["ok"]


# -- compose ---------------------------------------------------------------------------

@pytest.mark.parametrize("frame_id", ["mount", "view", "medal"])
def test_compose_draws_the_frame_over_the_photo(frame_id):
    """The output is the photo in the window with the pinned overlay on top: close to
    that composite everywhere, and far from the bare photo wherever the frame draws."""
    import numpy as np

    red = (200, 40, 40)
    out = np.asarray(Image.open(io.BytesIO(booth_photos.compose(jpeg(red), frame_id))).convert("RGB"), float)
    frame = next(f for f in booth_photos.frames() if f["id"] == frame_id)
    overlay = Image.open(frame["overlay"]).convert("RGBA")
    x, y, w, h = frame["window"]
    manifest = json.loads((FRAMES / "frames.json").read_text(encoding="utf-8"))
    background = next(f["background"] for f in manifest["frames"] if f["id"] == frame_id)
    bare = Image.new("RGBA", overlay.size, background)
    bare.paste(Image.new("RGBA", (w, h), red + (255,)), (x, y))
    expected = np.asarray(Image.alpha_composite(bare, overlay).convert("RGB"), float)
    bare = np.asarray(bare.convert("RGB"), float)
    alpha = np.asarray(overlay.getchannel("A"))
    # where the frame changes the picture (type, rims, brackets, the mat over the photo's edge)
    changed = np.abs(expected - bare).max(axis=2) > 60
    assert out.shape == (1350, 1080, 3) and changed.sum() > 2000 and (alpha == 0).any()
    # JPEG, and the date drawn after the frame: a little apart from the composite, nowhere much
    assert np.abs(out - expected).mean() < 4.0
    assert np.abs(out - bare)[changed].mean() > 40.0, "the frame's pixels are not in the output"
    assert np.abs(out - expected)[changed].mean() < 15.0
    assert np.abs(out - np.array(red, float))[alpha == 0].mean() < 6.0, "the photo is not in the window"


def test_the_date_is_the_photos_own():
    shot = jpeg((120, 120, 120))
    a = booth_photos.compose(shot, "mount", when=datetime(2026, 11, 27, 10, tzinfo=timezone.utc))
    b = booth_photos.compose(shot, "mount", when=datetime(2027, 3, 4, 10, tzinfo=timezone.utc))
    assert a != b
    # Bangkok's day, not the PC's: 20:00 UTC on the 26th is the 27th in Pattaya
    assert booth_photos.date_text(datetime(2026, 11, 26, 20, tzinfo=timezone.utc), "long") == "27 November 2026"
    assert booth_photos.date_text(datetime(2026, 11, 26, 20, tzinfo=timezone.utc), "dots") == "27.11.2026"


def test_the_date_is_drawn_as_its_frame_says(monkeypatch):
    """The spec in frames.json decides the line: the mount's month in capitals (the kiosk's
    letter-spaced eyebrow), the view's camera dots -- in the pinned Jost, at its weight."""
    drawn = []
    real = booth_photos._draw_tracked

    def seen(draw, x, y, text, font, fill, tracking, anchor):
        drawn.append((text, font.getname()[0], tracking > 0))
        return real(draw, x, y, text, font, fill, tracking, anchor)

    monkeypatch.setattr(booth_photos, "_draw_tracked", seen)
    when = datetime(2026, 11, 27, 10, tzinfo=timezone.utc)
    for frame_id in ("mount", "view", "medal"):
        booth_photos.compose(jpeg(), frame_id, when=when)
    assert drawn == [("27 NOVEMBER 2026", "Jost", True), ("27.11.2026", "Jost", True),
                     ("27 NOVEMBER 2026", "Jost", True)]


def test_the_frames_font_is_the_pinned_jost():
    """Jost has a Weight axis and no optical size: the weight is set, the missing axis is no error."""
    doc = json.loads((FRAMES / "frames.json").read_text(encoding="utf-8"))
    assert doc["font"]["file"] == "Jost-var.woff2" and "Jost" in doc["font"]["license"]
    path = str(FRAMES / doc["font"]["file"])
    light, bold = booth_photos._font(path, 40, 300, 14), booth_photos._font(path, 40, 700, 14)
    assert [a["name"] for a in light.get_variation_axes()] in ([b"Weight"], ["Weight"])
    assert light.getbbox("27 NOVEMBER 2026") != bold.getbbox("27 NOVEMBER 2026")
    # only the pinned font sits with the frames: the booth kit carries this folder whole
    assert sorted(p.name for p in FRAMES.iterdir() if p.suffix.lower() in (".ttf", ".otf", ".woff", ".woff2")) \
        == [doc["font"]["file"]]


# -- names, atomic writes ----------------------------------------------------------------

def test_ids_never_carry_names(on):
    ids = [booth_photos.save(n, jpeg(), "view", expires_at=later())["id"] for n in (GUEST, OTHER, GUEST)]
    assert len(set(ids)) == 3 and all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)
    for path in files(on):
        for word in (GUEST + " " + OTHER).split():
            assert word.lower() not in path.name.lower()
    assert {p.name for p in files(on) if p.suffix == ".jpg"} == {"%s.jpg" % i for i in ids}


def test_index_writes_are_atomic(on, monkeypatch):
    """Through faces.write_atomically, and a write that dies leaves the old index whole
    and no photo the index does not name."""
    first = booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())
    before = (on / "booth" / "photos" / "index.json").read_bytes()
    real = faces.write_atomically
    seen = []

    def dies_halfway(path, write):
        seen.append(Path(path).name)
        if Path(path).name != "index.json":
            return real(path, write)

        def half(fh):
            fh.write(b'{"version": 1, "photos": [')
            raise OSError("disk pulled")
        return real(path, half)

    monkeypatch.setattr(faces, "write_atomically", dies_halfway)
    r = booth_photos.save(OTHER, jpeg(), "mount", expires_at=later())
    assert r == {"ok": False, "error": "write_failed"}
    assert "index.json" in seen
    assert (on / "booth" / "photos" / "index.json").read_bytes() == before
    assert [p.name for p in files(on) if p.suffix in (".jpg", ".tmp")] == ["%s.jpg" % first["id"]]


def test_an_unreadable_index_is_not_an_empty_one(on):
    booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())
    (on / "booth" / "photos" / "index.json").write_text("{half", encoding="utf-8")
    assert booth_photos.list_photos() == []
    assert booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())["error"] == "index_unreadable"
    with pytest.raises(booth_photos.IndexUnreadable):
        booth_photos.delete_for(GUEST)
    assert booth_photos.purge() == 0
    assert [p for p in files(on) if p.suffix == ".jpg"], "nothing deleted while it cannot tell whose"


# -- withdrawal, expiry ----------------------------------------------------------------

def test_delete_for_on_withdrawal(on):
    mine = [booth_photos.save(GUEST, jpeg(), f, expires_at=later())["id"] for f in ("mount", "medal")]
    theirs = booth_photos.save(OTHER, jpeg(), "view", expires_at=later())["id"]
    assert booth_photos.delete_for(GUEST) == 2
    assert [p["id"] for p in booth_photos.list_photos()] == [theirs]
    assert all(booth_photos.photo_path(i) is None for i in mine)
    assert {p.name for p in files(on) if p.suffix == ".jpg"} == {"%s.jpg" % theirs}
    assert booth_photos.delete_for(GUEST) == 0
    assert booth_photos.delete(theirs) is True and booth_photos.list_photos() == []


def test_purge_on_expiry(on):
    soon = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds")
    short = booth_photos.save(GUEST, jpeg(), "mount", expires_at=soon)["id"]
    long = booth_photos.save(OTHER, jpeg(), "mount", expires_at=later())["id"]
    assert booth_photos.purge() == 0
    after = datetime.now(timezone.utc) + timedelta(hours=2)
    assert booth_photos.purge(now=after) == 1
    assert booth_photos.photo_path(short) is None and booth_photos.photo_path(long) is not None
    assert not (on / "booth" / "photos" / ("%s.jpg" % short)).exists()


def test_purge_with_the_records_drops_the_withdrawn_and_strays(on):
    gone = booth_photos.save(GUEST, jpeg(), "view", expires_at=later())["id"]
    kept = booth_photos.save(OTHER, jpeg(), "view", expires_at=later())["id"]
    stray = on / "booth" / "photos" / ("%s.jpg" % ("a" * 32))
    stray.write_bytes(jpeg())
    (on / "booth" / "photos" / "index.json.x1.tmp").write_bytes(b"{")
    consent.revoke(GUEST)
    assert booth_photos.purge(people=consent.load()) == 2          # the withdrawn guest's + the stray
    assert [p["id"] for p in booth_photos.list_photos()] == [kept]
    assert booth_photos.photo_path(gone) is None and not stray.exists()
    assert not list((on / "booth" / "photos").glob("*.tmp"))
    # a file this module would never have made is not its to sweep
    mine_not = on / "booth" / "photos" / "holiday.jpg"
    mine_not.write_bytes(jpeg())
    booth_photos.purge()
    assert mine_not.exists()


def test_a_photo_past_its_date_is_not_served_before_the_purge(on, monkeypatch):
    r = booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())
    index = on / "booth" / "photos" / "index.json"
    doc = json.loads(index.read_text(encoding="utf-8"))
    doc["photos"][0]["expires_at"] = "2020-01-01T00:00:00+07:00"
    index.write_text(json.dumps(doc), encoding="utf-8")
    assert booth_photos.list_photos() == [] and booth_photos.photo_path(r["id"]) is None


# -- print -----------------------------------------------------------------------------

def test_print_does_nothing_when_unset(on, monkeypatch):
    r = booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())

    def must_not_run(*_a, **_k):
        raise AssertionError("printed with no printer set")

    monkeypatch.setattr(subprocess, "run", must_not_run)
    assert booth_photos.print_photo(r["id"]) == {"ok": False, "hardware": "failed", "error": "off"}
    monkeypatch.setenv("BOOTH_PHOTO_PRINTER", "Microsoft Print to PDF")      # a dialog, not paper
    assert booth_photos.print_photo(r["id"])["error"] == "not_a_paper_printer"


def test_print_sends_one_copy_and_counts_it(on, monkeypatch):
    from app.config import settings
    from app.tools import documents

    r = booth_photos.save(GUEST, jpeg(), "mount", expires_at=later())
    monkeypatch.setattr(settings, "print_enabled", True)      # whatever this machine's .env says
    monkeypatch.setenv("BOOTH_PHOTO_PRINTER", "Booth Photo Printer")
    monkeypatch.setattr(booth_photos.sys, "platform", "win32")
    monkeypatch.setattr(documents, "find_pdf_helper", lambda: r"C:\tools\SumatraPDF.exe")
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    for _ in range(booth_photos.MAX_PRINTS):
        assert booth_photos.print_photo(r["id"]) == {"ok": True, "hardware": "sent", "error": None}
    assert booth_photos.print_photo(r["id"])["error"] == "too_many"
    assert len(calls) == booth_photos.MAX_PRINTS
    assert calls[0][1:3] == ["-print-to", "Booth Photo Printer"] and calls[0][-1].endswith("%s.jpg" % r["id"])
    monkeypatch.setattr(documents, "find_pdf_helper", lambda: "")
    other = booth_photos.save(OTHER, jpeg(), "mount", expires_at=later())["id"]
    assert booth_photos.print_photo(other)["error"] == "no_print_helper"


# -- the frames on disk ----------------------------------------------------------------

def test_frames_json_pins_match_the_files():
    doc = json.loads((FRAMES / "frames.json").read_text(encoding="utf-8"))
    assert doc["size"] == [1080, 1350]
    font = FRAMES / doc["font"]["file"]
    assert hashlib.sha256(font.read_bytes()).hexdigest() == doc["font"]["sha256"]
    ids = []
    for f in doc["frames"]:
        path = FRAMES / f["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == f["sha256"], f["id"]
        with Image.open(path) as img:
            assert img.mode == "RGBA" and img.size == (1080, 1350)
        x, y, w, h = f["window"]
        assert 0 <= x and 0 <= y and x + w <= 1080 and y + h <= 1350
        ids.append(f["id"])
    assert [f["id"] for f in booth_photos.frames()] == ids == ["mount", "view", "medal"]
    assert all(f["label_th"] and f["label_en"] and f["overlay"].is_file() for f in booth_photos.frames())


def test_a_frame_that_is_not_the_pinned_file_is_left_out(tmp_path, monkeypatch):
    import shutil

    copy = tmp_path / "frames"
    shutil.copytree(FRAMES, copy)
    with Image.open(copy / "view.png") as img:
        img.putpixel((0, 0), (1, 2, 3, 255))
        img.save(copy / "view.png")
    monkeypatch.setattr(booth_photos, "FRAMES_DIR", copy)
    assert [f["id"] for f in booth_photos.frames()] == ["mount", "medal"]
    with pytest.raises(ValueError):
        booth_photos.compose(jpeg(), "view")
