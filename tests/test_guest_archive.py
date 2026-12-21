"""The project computer's copy of the booth's guests (app/guest_archive.py, app/guest_archive_server.py, the booth's
`archive` outbox). Owner, 29 Nov 2026: "ให้ส่งมาที่เครื่องนี้ด้วย จะได้เก็บไว้ด้วย" -- the face numbers, the name and the
scan pictures, for guests who agreed to notice v3 only."""
from __future__ import annotations

import base64
import contextlib
import json
import re
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from app import booth as booth_module, consent, enrollment, guest_archive, guest_archive_server, guests
from app.config import settings
from tests.test_booth import UNTIL_DAYS, FakeLink, batch, make, policy, scanned  # noqa: F401 -- fixtures

ROOT = Path(__file__).resolve().parent.parent
V3 = "event-guest-v3"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


@pytest.fixture(autouse=True)
def archive_dir(monkeypatch, tmp_path):
    folder = tmp_path / "archive"
    monkeypatch.setattr(settings, "guest_archive_dir", str(folder))
    return folder


@pytest.fixture
def v3(monkeypatch, policy):  # noqa: F811
    """The booth on notice v3 (its words: a stand-in, the real draft is the owner's to approve)."""
    (policy / ("%s.txt" % V3)).write_text("ข้อความของเจ้าของ v3", encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", V3)
    return policy


def _record(name="คุณแขก", version=V3, days=30, at=None):
    at = at or datetime.now(timezone.utc).astimezone().replace(microsecond=0)
    return {"consent_at": at.isoformat(), "consent_by": name, "consent_version": version,
            "expires_at": (at + timedelta(days=days)).isoformat(), "revoked_at": None}


def _vectors(seed=1, n=3):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        v = rng.normal(size=512).astype(np.float32)
        out.append(guests.encode_vector(v / np.linalg.norm(v)))
    return out


def _doc(name="คุณแขก", version=V3, pictures=None, **record):
    return {"name": name, "vectors": _vectors(), "model_tag": "auraface", "station": "booth-1",
            "consent": _record(name, version, **record),
            "pictures": [{"file": "20261129-101500_%d.jpg" % i, "jpg": base64.b64encode(JPEG + bytes([i])).decode()}
                         for i in range(1, 4)] if pictures is None else pictures}


# ---- the store on the project computer -------------------------------------------------------------

@pytest.mark.parametrize("version", ["event-guest-v1", "event-guest-v2"])
def test_a_guest_who_agreed_to_booth_and_robot_only_is_never_kept_here(archive_dir, version):
    assert guest_archive.add(_doc(version=version)) == {"ok": False, "error": "not_agreed"}
    assert not archive_dir.exists() or list(archive_dir.iterdir()) == []


def test_a_kept_guest_is_one_folder_with_their_pictures_and_record(archive_dir):
    doc = _doc()
    assert guest_archive.add(doc) == {"ok": True, "state": "recorded"}
    [folder] = list(archive_dir.iterdir())
    assert folder.name.endswith(" คุณแขก") and re.match(r"^\d{4}-\d\d-\d\d_\d{6} ", folder.name)
    kept = json.loads((folder / "record.json").read_text(encoding="utf-8"))
    assert kept["name"] == "คุณแขก" and kept["vectors"] == doc["vectors"] and kept["station"] == "booth-1"
    assert kept["consent"]["consent_version"] == V3 and kept["consent"]["consent_at"] == doc["consent"]["consent_at"]
    assert sorted(p.name for p in folder.glob("*.jpg")) == kept["pictures"] == [p["file"] for p in doc["pictures"]]
    assert (folder / "20261129-101500_2.jpg").read_bytes() == JPEG + bytes([2])
    assert guest_archive.count() == 1 and guest_archive.status() == {"ok": True, "guests": 1, "versions": [V3, "event-guest-v4"]}


def test_a_retry_of_a_lost_answer_is_not_a_second_copy(archive_dir):
    doc = _doc()
    guest_archive.add(doc)
    assert guest_archive.add(doc) == {"ok": True, "state": "already"}
    assert len(list(archive_dir.iterdir())) == 1
    # a second person by that name (another consent) is a second folder
    assert guest_archive.add(_doc(at=datetime.now(timezone.utc).astimezone() + timedelta(seconds=3)))["ok"]
    assert len(list(archive_dir.iterdir())) == 2


@pytest.mark.parametrize("pictures", [
    [{"file": "a.jpg", "jpg": base64.b64encode(b"GIF89a" + b"\x00" * 9).decode()}],      # not a JPEG
    [{"file": "a.jpg", "jpg": "not base64 !!"}],
    [{"file": "a.jpg", "jpg": base64.b64encode(JPEG).decode()}] * (guest_archive.MAX_PICTURES + 1),
    [{"file": "a.jpg", "jpg": base64.b64encode(JPEG + b"\x00" * guest_archive.MAX_PICTURE_BYTES).decode()}],
    [{"file": "a.jpg"}], "not a list",
])
def test_only_jpegs_within_their_limits_are_kept(archive_dir, pictures):
    assert guest_archive.add(_doc(pictures=pictures))["error"] == "bad_pictures"
    assert not archive_dir.exists() or list(archive_dir.iterdir()) == []


def test_a_picture_name_from_outside_never_becomes_a_path(archive_dir):
    pics = [{"file": "..\\..\\evil.jpg", "jpg": base64.b64encode(JPEG).decode()},
            {"file": "20261129-101500_1.jpg", "jpg": base64.b64encode(JPEG).decode()},
            {"file": "20261129-101500_1.jpg", "jpg": base64.b64encode(JPEG).decode()}]
    assert guest_archive.add(_doc(pictures=pics))["ok"]
    [folder] = list(archive_dir.iterdir())
    assert sorted(p.name for p in folder.iterdir()) == ["20261129-101500_1.jpg", "record.json", "shot_1.jpg",
                                                         "shot_3.jpg"]
    assert not (archive_dir.parent / "evil.jpg").exists()


@pytest.mark.parametrize("doc, error", [
    (dict(_doc(), name="../x"), "bad_name"),
    (dict(_doc(), consent=None), "bad_consent"),
    (dict(_doc(), vectors=["AAAA"]), "bad_vectors"),
])
def test_anything_else_malformed_is_refused_and_nothing_written(archive_dir, doc, error):
    assert guest_archive.add(doc)["error"] == error
    assert not archive_dir.exists() or list(archive_dir.iterdir()) == []


def test_a_consent_already_over_is_not_kept(archive_dir):
    old = datetime.now(timezone.utc).astimezone() - timedelta(days=40)
    assert guest_archive.add(_doc(at=old, days=30)) == {"ok": False, "error": "expired"}


def test_a_withdrawal_removes_that_consent_or_everyone_under_a_name(archive_dir):
    first = _doc()
    guest_archive.add(first)
    guest_archive.add(_doc(at=datetime.now(timezone.utc).astimezone() + timedelta(seconds=5)))
    guest_archive.add(_doc(name="คนอื่น"))
    assert guest_archive.revoke("คุณแขก", first["consent"]["consent_at"]) == {"ok": True, "removed": 1}
    assert sorted(r["name"] for r in guest_archive.entries()) == ["คนอื่น", "คุณแขก"]
    assert guest_archive.revoke("คุณแขก") == {"ok": True, "removed": 1}
    assert [r["name"] for r in guest_archive.entries()] == ["คนอื่น"]
    assert guest_archive.revoke("ไม่มีคนนี้") == {"ok": True, "removed": 0}
    assert len([p for p in archive_dir.iterdir() if p.is_dir()]) == 1      # no folder left behind
    assert (archive_dir / guest_archive.REVOKED_FILE).is_file()            # the marks: a late copy is refused


def test_a_picture_held_open_keeps_the_guest_listed_until_it_can_go(archive_dir, monkeypatch):
    guest_archive.add(_doc())
    real = Path.unlink

    def held(self, *a, **k):
        if self.suffix == ".jpg":
            raise PermissionError("a viewer holds it")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", held)
    assert guest_archive.revoke("คุณแขก") == {"ok": False, "error": "busy"}
    assert guest_archive.count() == 1                       # the record goes last: still listed, still to remove
    monkeypatch.setattr(Path, "unlink", real)
    assert guest_archive.revoke("คุณแขก")["removed"] == 1 and guest_archive.count() == 0


def test_past_its_end_a_guest_goes_and_so_does_a_half_written_add(archive_dir):
    guest_archive.add(_doc(days=2))
    guest_archive.add(_doc(name="อยู่ต่อ", days=30))
    stale = archive_dir / ".incoming-0123456789abcdef"
    stale.mkdir()
    (stale / "x.jpg").write_bytes(JPEG)
    import os
    os.utime(stale, (time.time() - 2 * guest_archive.INCOMING_KEEP_S,) * 2)
    assert guest_archive.purge(datetime.now(timezone.utc).astimezone() + timedelta(days=3)) == 1
    assert [r["name"] for r in guest_archive.entries()] == ["อยู่ต่อ"]
    assert not stale.exists()


def test_an_unreadable_record_is_left_for_a_person_and_counted(archive_dir):
    guest_archive.add(_doc())
    odd = archive_dir / "2026-01-01_000000 ใครสักคน"
    odd.mkdir()
    (odd / "record.json").write_text("{not json", encoding="utf-8")
    assert guest_archive.purge(datetime.now(timezone.utc).astimezone() + timedelta(days=999)) == 1
    assert odd.exists() and guest_archive._unreadable() == 1


@pytest.mark.parametrize("path, synced", [
    (r"C:\Users\x\OneDrive\Documents\condo\data\faces\archive", True),
    (r"C:\Users\x\OneDrive - Company\archive", True),
    (r"C:\Users\x\Dropbox\archive", True),
    (r"G:\My Drive\condo\archive", True),
    (r"C:\Users\x\iCloudDrive\archive", True),
    (r"C:\Users\x\Documents\GitHub\condo-voice\data\faces\archive", False),
])
def test_a_folder_a_sync_client_copies_to_the_cloud_is_refused(path, synced):
    assert (guest_archive.synced_why(Path(path)) is not None) is synced


def test_no_greeter_reads_the_copy():
    """A copy, never a gallery: only the booth (which sends) and the door (which keeps) know this module."""
    imports = re.compile(r"from app import [^\n]*\bguest_archive\b|from app\.guest_archive\b|import app\.guest_archive\b")
    users = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "app").rglob("*.py")
                   if imports.search(p.read_text(encoding="utf-8")))
    assert users == ["app/booth.py", "app/guest_archive_server.py"]
    assert guest_archive.DEFAULT_DIR.name == "archive" and guest_archive.DEFAULT_DIR != Path(settings.face_gallery).parent


# ---- the door ------------------------------------------------------------------------------------

@pytest.fixture
def door(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(settings, "guest_sync_key", "K" * 32)
    from app import guest_sync_server
    guest_sync_server.reset()
    yield TestClient(guest_archive_server.app)
    guest_sync_server.reset()


def test_the_door_takes_a_guest_only_with_the_key(door, archive_dir):
    assert door.post("/archive/add", json=_doc()).status_code == 401
    assert guest_archive.count() == 0
    auth = {"Authorization": "Bearer " + "K" * 32}
    r = door.post("/archive/add", json=_doc(), headers=auth)
    assert r.status_code == 200 and r.json() == {"ok": True, "state": "recorded"}
    assert door.post("/archive/add", json=_doc(version="event-guest-v2"), headers=auth).json()["error"] == "not_agreed"
    assert door.get("/archive/status", headers=auth).json()["guests"] == 1
    r = door.post("/archive/revoke", json={"name": "คุณแขก"}, headers=auth)
    assert r.json() == {"ok": True, "removed": 1} and guest_archive.count() == 0


def test_the_door_reads_no_further_than_its_limit(door, monkeypatch):
    monkeypatch.setattr(guest_archive_server, "MAX_BODY", 1000)
    r = door.post("/archive/add", json=_doc(), headers={"Authorization": "Bearer " + "K" * 32})
    assert r.status_code == 400 and guest_archive.count() == 0


def test_the_body_limit_fits_a_full_scan():
    full = _doc(pictures=[{"file": "20261129-101500_%d.jpg" % i,
                           "jpg": base64.b64encode(JPEG + b"\x00" * (guest_archive.MAX_PICTURE_BYTES - 100)).decode()}
                          for i in range(1, guest_archive.MAX_PICTURES + 1)])
    assert len(json.dumps(full, ensure_ascii=False).encode("utf-8")) <= guest_archive_server.MAX_BODY


def test_the_door_does_not_open_without_its_key_certificate_or_a_local_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "guest_sync_key", "")
    assert "GUEST_SYNC_KEY" in guest_archive_server.refusal()
    monkeypatch.setattr(settings, "guest_sync_key", "K" * 32)
    monkeypatch.setattr(settings, "ssl_certfile", "")
    assert "SSL_CERTFILE" in guest_archive_server.refusal()
    monkeypatch.setattr(settings, "ssl_certfile", "c.pem")
    monkeypatch.setattr(settings, "ssl_keyfile", "k.pem")
    monkeypatch.setattr(settings, "guest_archive_dir", str(tmp_path / "OneDrive" / "archive"))
    assert "OneDrive" in guest_archive_server.refusal()
    monkeypatch.setattr(settings, "guest_archive_dir", str(tmp_path / "archive"))
    assert guest_archive_server.refusal() is None


# ---- the booth's side ----------------------------------------------------------------------------

class ToArchive(FakeLink):
    """The project computer, through its real store."""

    def post(self, path, doc, timeout=1.0):
        if self.down:
            raise OSError("no route")
        self.sent.append((path, doc))
        if path == "/archive/add":
            result = guest_archive.add(doc)
        elif path == "/archive/revoke":
            result = guest_archive.revoke(doc.get("name"), doc.get("consent_at"))
        else:
            return 404, {}
        return (200 if result["ok"] else 503 if result.get("error") == "busy" else 409), result


def _with_archive(b, link):
    b.archive.link = link
    return b


def test_a_v2_booth_sends_no_copy_even_with_a_computer_set(make, policy, monkeypatch):  # noqa: F811
    """A booth still on v2 (not yet updated): its guests agreed to the booth and the robot only."""
    (policy / "event-guest-v2.txt").write_text("ข้อความของเจ้าของ v2", encoding="utf-8")
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v2")
    to = ToArchive()
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    assert b.save("คุณแขก")["ok"]
    b.flush_archive()
    assert b.archive.pending() == 0 and to.sent == [] and guest_archive.count() == 0
    assert b.status()["archive"] == {"on": False, "linked": True, "pending": 0, "error": None}


def test_a_v3_booth_with_no_computer_set_yet_scans_and_keeps_the_copy_waiting(make, v3):  # noqa: F811
    """29 Nov (v3 approved): the minutes between a booth's code update and its GUEST_ARCHIVE_URL line must not stop
    the booth. The copy waits in the booth's own queue, said in the corner, and goes once the line is there."""
    b = make(FakeLink())
    assert b.start()["ok"]
    b.answer(True)
    b._scan = enrollment.Session(pending=batch(1))
    assert b.save("คุณแขก")["robot"] == "accepted"
    assert b.flush_archive()["error"] == "no_link"
    assert b.status()["archive"] == {"on": True, "linked": False, "pending": 1, "error": "no_link"}
    to = _with_archive(b, ToArchive())
    assert b.flush_archive(force=True)["pending"] == 0 and guest_archive.count() == 1
    assert guest_archive.entries()[0]["pictures"] == len(enrollment.STEPS)


def test_the_copy_carries_the_kept_crops_and_never_holds_up_the_guest(make, v3, archive_dir):  # noqa: F811
    to = ToArchive()
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    r = b.save("คุณแขก")
    assert r["robot"] == "accepted"
    assert to.sent == []                                     # the guest's wait is the robot's, never this computer's
    assert list((enrollment.ENROLLED / "คุณแขก").glob("*.jpg")) == []   # gone from the booth's own folder, as before
    [queued] = list(b.archive.folder.glob("*.json"))
    doc = json.loads(queued.read_text(encoding="utf-8"))["doc"]
    assert len(doc["pictures"]) == len(enrollment.STEPS)
    assert doc["consent"] == consent.load()["คุณแขก"] and doc["consent"]["consent_version"] == V3
    assert b.status()["archive"]["pending"] == 1
    assert b.flush_archive() == {"sent": 1, "pending": 0, "error": None}
    [entry] = guest_archive.entries()
    assert entry["name"] == "คุณแขก" and entry["pictures"] == len(enrollment.STEPS)
    [folder] = list(archive_dir.iterdir())
    sent = {p["file"]: base64.b64decode(p["jpg"]) for p in doc["pictures"]}
    assert {p.name: p.read_bytes() for p in folder.glob("*.jpg")} == sent
    assert all(raw[:3] == b"\xff\xd8\xff" for raw in sent.values())
    assert b.archive.pending() == 0


def test_a_trimmed_shot_never_reaches_the_computer(make, v3, monkeypatch):  # noqa: F811
    """The save's trim leaves out a shot that does not look like the rest -- maybe somebody else's face."""
    b = _with_archive(make(FakeLink()), ToArchive())
    scanned(b)
    shots = batch(1)
    other = np.random.default_rng(99).normal(size=512).astype(np.float32)
    shots[3]["vec"] = other / np.linalg.norm(other)              # one pose is somebody else
    shots[3]["crop"] = np.full((40, 40, 3), 250, np.uint8)
    b._scan = enrollment.Session(pending=shots)
    r = b.save("คุณแขก")
    assert r["ok"], r
    doc =json.loads(next(b.archive.folder.glob("*.json")).read_text(encoding="utf-8"))["doc"]
    assert len(doc["pictures"]) == len(enrollment.STEPS) - 1
    import cv2
    for p in doc["pictures"]:
        img = cv2.imdecode(np.frombuffer(base64.b64decode(p["jpg"]), np.uint8), cv2.IMREAD_COLOR)
        assert abs(float(img.mean()) - 250) > 20                     # not the other person's crop


def test_a_withdrawal_takes_back_a_copy_not_yet_sent_and_tells_the_computer(make, v3):  # noqa: F811
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    at = consent.load()["คุณแขก"]["consent_at"]
    b.revoke("คุณแขก", "4321")
    entries = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(b.archive.folder.glob("*.json"))]
    assert [e["kind"] for e in entries] == ["revoke"]            # their pictures never leave the booth now
    assert entries[0]["doc"] == {"name": "คุณแขก", "consent_at": at}
    to.down = False
    b.flush_archive()
    assert to.sent == [("/archive/revoke", {"name": "คุณแขก", "consent_at": at})] and guest_archive.count() == 0


def test_a_withdrawal_after_the_copy_arrived_deletes_it_there(make, v3, archive_dir):  # noqa: F811
    b = _with_archive(make(FakeLink()), ToArchive())
    scanned(b)
    b.save("คุณแขก")
    b.flush_archive()
    assert guest_archive.count() == 1
    b.revoke("คุณแขก", "4321")
    b.flush_archive()
    assert guest_archive.count() == 0 and [p for p in archive_dir.iterdir() if p.is_dir()] == []


def test_a_copy_the_computer_cannot_delete_yet_waits_and_is_asked_again(make, v3, monkeypatch):  # noqa: F811
    b = _with_archive(make(FakeLink()), ToArchive())
    scanned(b)
    b.save("คุณแขก")
    b.flush_archive()
    real = Path.unlink
    monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("viewer"))
                        if self.suffix == ".jpg" else real(self, *a, **k))
    b.revoke("คุณแขก", "4321")
    assert b.flush_archive()["pending"] == 1 and b.status()["archive"]["error"] == "busy"
    monkeypatch.setattr(Path, "unlink", real)
    assert b.flush_archive()["pending"] == 0 and guest_archive.count() == 0


def test_a_scan_the_robot_refused_is_not_kept_on_the_computer(make, v3):  # noqa: F811
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink(status=409, body={"ok": False, "error": "revoked"})), to)
    scanned(b)
    assert b.save("คุณแขก")["robot"] == "refused"
    kinds = [json.loads(p.read_text(encoding="utf-8"))["kind"] for p in sorted(b.archive.folder.glob("*.json"))]
    assert kinds == ["revoke"]
    to.down = False
    b.flush_archive()
    assert guest_archive.count() == 0


def test_a_copy_that_waited_past_its_end_goes_from_the_booth(make, v3):  # noqa: F811
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    assert b.archive.pending() == 1
    b.purge(datetime.now(timezone.utc).astimezone() + timedelta(days=UNTIL_DAYS + 1))
    assert b.archive.pending() == 0


def test_the_booth_is_not_wiped_while_a_copy_waits(make, v3):  # noqa: F811
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    out = b.wipe()
    assert out["ok"] is False and out["archive_pending"] == 1
    to.down = False
    b.flush_archive()
    assert b.wipe()["ok"] and not b.archive.folder.exists()


def test_end_to_end_over_https_with_the_robots_pin(make, v3, monkeypatch, archive_dir):  # noqa: F811
    """The booth's real Link to the real door on TLS, on this machine's LAN certificate (the one the booth pins for
    the robot). Without it this skips, and then the booth-to-computer path is NOT being checked over TLS here."""
    cert, key = ROOT / "certs" / "lan-cert.pem", ROOT / "certs" / "lan-key.pem"
    if not (cert.is_file() and key.is_file()):
        pytest.skip("no certs/lan-*.pem on this machine: the booth's HTTPS to the project computer is NOT checked here")
    import asyncio

    import uvicorn

    monkeypatch.setattr(settings, "guest_sync_key", "K" * 32)
    from app import guest_sync_server
    guest_sync_server.reset()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    class Quiet(uvicorn.Server):
        def capture_signals(self):
            return contextlib.nullcontext()

    server = Quiet(uvicorn.Config(guest_archive_server.app, host="127.0.0.1", port=port, ssl_certfile=str(cert),
                                  ssl_keyfile=str(key), lifespan="off", log_config=None, access_log=False))
    thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        link = booth_module.Link("https://127.0.0.1:%d" % port, "K" * 32, booth_module.cert_pin(cert))
        b = _with_archive(make(FakeLink()), link)
        assert b.check_archive() == "ok"
        scanned(b)
        b.save("คุณแขก")
        assert b.flush_archive() == {"sent": 1, "pending": 0, "error": None}
        assert guest_archive.entries()[0]["pictures"] == len(enrollment.STEPS)
        b.revoke("คุณแขก", "4321")
        assert b.flush_archive()["pending"] == 0 and guest_archive.count() == 0
        wrong = booth_module.Link("https://127.0.0.1:%d" % port, "wrong", booth_module.cert_pin(cert))
        assert _with_archive(make(FakeLink()), wrong).check_archive() == "key"
    finally:
        server.should_exit = True
        thread.join(5.0)
        guest_sync_server.reset()


# ---- the notice ----------------------------------------------------------------------------------

def test_v4_is_the_approved_notice_the_booth_shows_and_v3_stays():
    """The owner approved v3 on 29 Nov ("อนุมัติ v3 แล้ว") and v4 on 30 Nov ("อนุมัติ v4 แล้ว": v3 with the staff phone's
    queue lines -- the project computer's clause word for word): the booth shows v4, no draft beside either, and v1-v3
    stay (their guests name those words). Both are copied to the project computer."""
    v4 = "event-guest-v4"
    assert consent.EVENT_GUEST == v4
    assert {V3, v4} <= consent.ARCHIVE_VERSIONS and {V3, v4} <= consent.GUEST_VERSIONS
    policies = ROOT / "data" / "policies"
    assert booth_module.policy_path() == policies / "event-guest-v4.txt"
    for version in ("v3", "v4"):
        assert "{draft_not_approved}" not in (policies / ("event-guest-%s.txt" % version)).read_bytes().decode("utf-8-sig")
        assert not (policies / ("event-guest-%s.draft.txt" % version)).exists()
    assert all((policies / ("event-guest-v%d.txt" % i)).is_file() for i in (1, 2, 3))
    from app import booth_phone, booth_photos
    assert {V3, v4} <= booth_photos.PHOTO_NOTICE_VERSIONS and {V3, v4} <= booth_phone.PHONE_NOTICE_VERSIONS


@pytest.mark.parametrize("version", ["v3", "v4"])
def test_the_v3_notice_names_the_project_computer_wherever_v2_said_booth_and_robot_only(version):
    text = (ROOT / "data" / "policies" / ("event-guest-%s.txt" % version)).read_bytes().decode("utf-8-sig")
    for words in ("ตู้นี้ ตัวหุ่น และคอมพิวเตอร์ของโครงการ", "ที่ตัวหุ่น และที่คอมพิวเตอร์ของโครงการ",
                  "this booth, the robot and the project's computer", "on the robot and on the project's computer",
                  "ภาพถ่ายใบหน้าที่ใช้สแกน", "The pictures of your face taken for the scan"):
        assert words in text, words
    for gone in ("ถูกลบทันทีเมื่อส่งข้อมูลถึงหุ่น", "(ตู้นี้และตัวหุ่น)", "deleted as soon as the data reaches the robot",
                 "(this booth and the robot)"):
        assert gone not in text, gone
    # the souvenir photo and the staff phone are still said (their switches look for these words)
    from app import booth_phone, booth_photos
    assert all(w in text for w in booth_photos.PHOTO_CLAUSE) and all(w in text for w in booth_phone.PHONE_CLAUSE)
    blanks = set(re.findall(r"\{([a-z_]+)\}", text))
    assert blanks == {"until_th", "until_en", "controller", "contact"}


# ---- the booth app ---------------------------------------------------------------------------------

def _booth_app():
    import importlib.util
    spec = importlib.util.spec_from_file_location("booth_app_for_archive_test", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_one_line_in_the_booths_env_and_the_robots_key_and_pin(monkeypatch, tmp_path):
    app = _booth_app()
    cert = ROOT / "certs" / "lan-cert.pem"
    monkeypatch.delenv("GUEST_ARCHIVE_URL", raising=False)
    monkeypatch.delenv("GUEST_ARCHIVE_CERT", raising=False)
    assert app._archive_link() == (None, None)                        # not set: no copy, nothing said
    monkeypatch.setenv("GUEST_ARCHIVE_URL", "https://192.168.79.6:8005")
    monkeypatch.setenv("GUEST_SYNC_KEY", "")
    link, why = app._archive_link()
    assert link is None and "GUEST_SYNC_KEY" in why
    monkeypatch.setenv("GUEST_SYNC_KEY", "K" * 32)
    monkeypatch.setenv("GUEST_ARCHIVE_URL", "http://192.168.79.6:8005")
    assert "https://" in app._archive_link()[1]
    monkeypatch.setenv("GUEST_ARCHIVE_URL", "https://192.168.79.6:8005")
    monkeypatch.setenv("GUEST_ARCHIVE_CERT", str(tmp_path / "missing.pem"))
    assert app._archive_link()[0] is None
    if not cert.is_file():
        pytest.skip("no certs/lan-cert.pem on this machine: the pin the booth would use is NOT checked here")
    monkeypatch.delenv("GUEST_ARCHIVE_CERT")
    monkeypatch.setenv("GUEST_SYNC_CERT", str(cert))
    link, why = app._archive_link()
    assert why is None and link.key == "K" * 32 and link.pin == booth_module.cert_pin(cert)
    assert (link.host, link.port) == ("192.168.79.6", 8005)


def test_the_booths_housekeeping_sends_the_copy_too(monkeypatch):
    app = _booth_app()
    calls = []

    class Stop(BaseException):
        pass

    class Fake:
        def __getattr__(self, name):
            def call(*a, **k):
                calls.append(name)
                return [] if name == "take_late_refusals" else {}
            return call

    sleeps = []

    def sleep(_s):
        sleeps.append(1)
        if len(sleeps) > 1:
            raise Stop

    monkeypatch.setattr(app, "BOOTH", Fake(), raising=False)
    monkeypatch.setattr(app.time, "sleep", sleep)
    with pytest.raises(Stop):
        app._housekeeping()
    assert "flush" in calls and "flush_archive" in calls


@pytest.mark.parametrize("error", ["not_agreed", "expired", "revoked", "bad_pictures", "bad_vectors", "bad_name",
                                   "bad_request"])
def test_a_copy_the_computer_will_never_take_leaves_the_queue(make, v3, error):  # noqa: F811
    """A computer on other words (or a consent that ran out on the way) says so once; the copy is not kept queued
    -- with its pictures -- on the booth for a year."""
    to = FakeLink(status=409, body={"ok": False, "error": error})
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    assert b.flush_archive() == {"sent": 1, "pending": 0, "error": None}
    assert b.archive.pending() == 0


@pytest.mark.parametrize("error", ["bad_consent", "busy", "key", "403"])
def test_a_fault_of_this_setup_keeps_the_copy_queued(make, v3, error):  # noqa: F811
    to = FakeLink(status=409 if error != "busy" else 503, body={"ok": False, "error": error})
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    assert b.flush_archive()["pending"] == 1 and b.status()["archive"]["error"] == error


# ---- review 29 Nov: each finding, as a test ------------------------------------------------------

def test_a_folder_that_will_not_go_never_leaves_the_name_behind(archive_dir, monkeypatch):
    """Finding 2: the record used to go before a folder that would not (a window open on it): "<date> <name>" stayed
    with nothing listing it and nothing removing it."""
    guest_archive.add(_doc())
    real = __import__("shutil").rmtree
    calls = []

    def stuck(path, *a, **k):
        if Path(path).name.startswith(".removing-") and not calls:
            calls.append(path)
            raise PermissionError("a window holds the folder")
        return real(path, *a, **k)

    monkeypatch.setattr(guest_archive.shutil, "rmtree", stuck)
    assert guest_archive.revoke("คุณแขก") == {"ok": True, "removed": 1}
    left = [p.name for p in archive_dir.iterdir() if p.is_dir()]
    assert len(left) == 1 and left[0].startswith(".removing-") and "คุณแขก" not in left[0]
    assert guest_archive.count() == 0 and not list(archive_dir.glob("*/*.jpg"))   # the pictures went first
    guest_archive.purge()                                                          # the sweep finishes it
    assert [p for p in archive_dir.iterdir() if p.is_dir()] == []


def test_a_folder_that_cannot_be_renamed_is_busy_with_everything_still_listed(archive_dir, monkeypatch):
    guest_archive.add(_doc(pictures=[]))
    real = Path.rename
    monkeypatch.setattr(Path, "rename", lambda self, target: (_ for _ in ()).throw(PermissionError("held"))
                        if not self.name.startswith(".incoming-") else real(self, target))
    assert guest_archive.revoke("คุณแขก") == {"ok": False, "error": "busy"}
    assert guest_archive.count() == 1
    monkeypatch.setattr(Path, "rename", real)
    assert guest_archive.revoke("คุณแขก")["removed"] == 1


def test_a_copy_still_on_its_way_after_a_withdrawal_is_refused(archive_dir):
    """Finding 3: another booth's queued copy arriving after the guest withdrew used to be filed again."""
    doc = _doc()
    assert guest_archive.revoke("คุณแขก", doc["consent"]["consent_at"]) == {"ok": True, "removed": 0}
    assert guest_archive.add(doc) == {"ok": False, "error": "revoked"}
    # a withdrawal by name (a booth that never had them) covers every consent given before it
    other = _doc(name="คนที่สอง")
    guest_archive.revoke("คนที่สอง")
    assert guest_archive.add(other)["error"] == "revoked"
    # ...but not a consent given after it: they registered again
    later = _doc(name="คนที่สอง", at=datetime.now(timezone.utc).astimezone() + timedelta(minutes=5))
    assert guest_archive.add(later)["ok"]
    assert guest_archive.count() == 1 and "คุณแขก" not in json.dumps(guest_archive.entries(), ensure_ascii=False)


def test_withdrawal_marks_are_names_kept_and_go_after_their_week(archive_dir):
    guest_archive.revoke("คุณแขก")
    marks = archive_dir / guest_archive.REVOKED_FILE
    assert marks.is_file()
    guest_archive.purge(datetime.now(timezone.utc).astimezone() + timedelta(days=guest_archive.REVOKED_KEEP_DAYS + 1))
    assert not marks.exists()
    assert guest_archive.add(_doc())["ok"]                    # the mark was the only thing refusing it


def test_a_picture_name_with_a_trailing_newline_is_not_trusted(archive_dir):
    """Finding 8: `$` takes "...jpg\\n"."""
    pics = [{"file": "20261129-101500_1.jpg\n", "jpg": base64.b64encode(JPEG).decode()}]
    assert guest_archive.add(_doc(pictures=pics))["ok"]
    [folder] = [p for p in archive_dir.iterdir() if p.is_dir()]
    assert sorted(p.name for p in folder.iterdir()) == ["record.json", "shot_1.jpg"]


def test_the_copy_keeps_its_pictures_when_the_robots_yes_comes_in_between(make, v3, monkeypatch):  # noqa: F811
    """Finding 5: a housekeeping flush that got the robot's yes between queuing its entry and reading the crops
    deleted them, and the copy went with none."""
    b = _with_archive(make(FakeLink()), ToArchive())
    scanned(b)
    real_add = b.outbox.add

    def add_then_robot_says_yes(kind, doc):
        path = real_add(kind, doc)
        b._drop_shots(doc["name"])                  # what the housekeeping thread's flush does on "accepted"
        return path

    monkeypatch.setattr(b.outbox, "add", add_then_robot_says_yes)
    assert b.save("คุณแขก")["ok"]
    doc = json.loads(next(b.archive.folder.glob("*.json")).read_text(encoding="utf-8"))["doc"]
    assert len(doc["pictures"]) == len(enrollment.STEPS)


class SlowArchive(ToArchive):
    def __init__(self, hold):
        super().__init__()
        self.hold = hold

    def post(self, path, doc, timeout=1.0):
        self.hold.wait(5.0)
        return super().post(path, doc, timeout)


def test_a_delivery_in_flight_never_holds_up_the_guest_or_the_screen(make, v3):  # noqa: F811
    """Finding 4: the flush's lock across the network was taken by the guest's save and by a withdrawal under the
    booth's lock. A computer that hangs for seconds now costs the staff's withdrawal its wait, never a guest's."""
    hold = threading.Event()
    b = _with_archive(make(FakeLink()), SlowArchive(hold))
    scanned(b)
    b.save("คนแรก")
    flusher = threading.Thread(target=b.flush_archive, daemon=True)
    flusher.start()                                          # in flight, held until `hold`
    time.sleep(0.2)
    try:
        scanned(b, seed=2)
        t0 = time.monotonic()
        assert b.save("คนที่สอง")["ok"]
        assert time.monotonic() - t0 < 1.0                   # the guest's save does not wait for that computer
        revoking = threading.Thread(target=lambda: b.revoke("คนแรก", "4321"), daemon=True)
        revoking.start()                                     # waits for the delivery in flight (its copy)...
        time.sleep(0.2)
        t0 = time.monotonic()
        b.alive()
        b.status()
        assert time.monotonic() - t0 < 0.5                   # ...but not under the booth's lock
    finally:
        hold.set()
        flusher.join(5.0)
        revoking.join(5.0)
    b.flush_archive()
    assert [r["name"] for r in guest_archive.entries()] == ["คนที่สอง"]


def test_a_queue_file_that_will_not_go_still_gets_its_withdrawal_sent(make, v3, monkeypatch):  # noqa: F811
    """Finding 1: `drop` raised on a file Windows held: the refusal path lost the robot's entry and never queued the
    copy's withdrawal -- the copy, pictures and all, reached the computer afterwards."""
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink(status=409, body={"ok": False, "error": "revoked"})), to)
    scanned(b)
    real = Path.unlink

    def held(self, *a, **k):
        if self.parent.name == "archive_outbox" and "-add" in self.name:
            raise PermissionError("an indexer holds it")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", held)
    assert b.save("คุณแขก")["robot"] == "refused"
    kinds = [json.loads(p.read_text(encoding="utf-8"))["kind"] for p in sorted(b.archive.folder.glob("*.json"))]
    assert kinds == ["add", "revoke"]                        # the add could not be taken back: its withdrawal follows
    monkeypatch.setattr(Path, "unlink", real)
    to.down = False
    b.flush_archive()
    assert guest_archive.count() == 0 and b.archive.pending() == 0


def test_a_withdrawal_with_a_held_queue_file_is_still_done_everywhere(make, v3, monkeypatch):  # noqa: F811
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    real = Path.unlink
    monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("held"))
                        if self.parent.name == "archive_outbox" else real(self, *a, **k))
    r = b.revoke("คุณแขก", "4321")
    assert r["ok"] and consent.status("คุณแขก") == consent.REVOKED and "copy_removed" not in r
    monkeypatch.setattr(Path, "unlink", real)
    to.down = False
    b.flush_archive()
    assert guest_archive.count() == 0


def test_a_withdrawal_that_cannot_be_queued_for_the_computer_is_said(make, v3, monkeypatch):  # noqa: F811
    b = _with_archive(make(FakeLink()), ToArchive())
    scanned(b)
    b.save("คุณแขก")

    def full(kind, doc):
        raise OSError("disk full")

    monkeypatch.setattr(b.archive, "add", full)
    r = b.revoke("คุณแขก", "4321")
    assert r["ok"] and r["copy_removed"] is False and consent.status("คุณแขก") == consent.REVOKED


def test_a_computer_that_is_off_is_tried_again_later_not_every_loop(make, v3, monkeypatch):  # noqa: F811
    to = ToArchive()
    to.down = True
    b = _with_archive(make(FakeLink()), to)
    scanned(b)
    b.save("คุณแขก")
    tries = []
    real_post = to.post
    to.post = lambda *a, **k: (tries.append(1), real_post(*a, **k))[1]
    assert b.flush_archive()["pending"] == 1 and len(tries) == 1
    assert b.flush_archive()["pending"] == 1 and len(tries) == 1          # within ARCHIVE_RETRY_S: not again
    b.revoke("คุณแขก", "4321")                                           # a withdrawal tries at once
    b.flush_archive()
    assert len(tries) == 2
    b._archive_next = time.monotonic() - 1                              # ARCHIVE_RETRY_S later
    to.down = False
    b.flush_archive()
    assert b.archive.pending() == 0


def test_staff_on_the_computer_can_withdraw_a_guest_there(archive_dir, monkeypatch, capsys):
    """The notice says deleted "from every machine": a withdrawal told to the staff here (or after the booth is
    gone) has a way too."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("guest_archive_script", ROOT / "scripts" / "guest_archive.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    guest_archive.add(_doc())
    monkeypatch.setattr("sys.argv", ["guest_archive.py", "revoke", "คุณแขก"])
    assert mod.main() == 0 and guest_archive.count() == 0
    assert guest_archive.add(_doc())["error"] == "revoked"
