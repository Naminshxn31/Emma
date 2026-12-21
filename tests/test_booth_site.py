"""The booth telling the check-in site a guest's face is saved (owner, 14 Dec 2026: "ทำเลย ให้ตู้ส่งข้อมูลสแกนเข้าเว็บ"):
app/booth.py's SiteLink / SiteOutbox / Booth.site and scripts/booth_app.py's wiring. The site's side is
embassy-world-agent-preview's public.booth_face (test/booth_face.test.mjs there): this checks that what the booth sends
is what that function reads -- the pass token or the name's fingerprint, never the name, never a face.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import booth as booth_module, consent, enrollment
from app.booth import Booth, SiteLink, SiteOutbox, name_key, pass_token, site_key
from tests.test_booth import batch, make, policy, scanned  # noqa: F401 -- fixtures

TOKEN = "3f2c9a1e-7b4d-4e8a-9c21-5d6e7f8a9b0c"
PASS = "https://embassy-agent-preview.example.test/pass.html#t=" + TOKEN


class FakeSite:
    """The site's database: answers what the test says, keeps what it was sent."""

    def __init__(self, status=200, body=None):
        self.status, self.body = status, body or {"ok": True, "result": "marked"}
        self.sent: list[tuple[str, dict]] = []
        self.down = False

    def post(self, path, doc, timeout=1.0):
        if self.down:
            raise OSError("no route")
        self.sent.append((path, dict(doc)))
        return self.status, self.body


def booth_with(tmp_path, site) -> Booth:
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    return Booth(tmp_path / "booth", until=until, link=None, site=site)


def on_disk(b: Booth) -> list[str]:
    return [p.read_text(encoding="utf-8") for p in sorted(b.site.folder.glob("*.json"))]


# ---- the fingerprint, the token, the key -------------------------------------------------------------------------

def test_the_name_fingerprint_takes_the_sites_steps():
    """NFC, every run of spaces one space, trimmed, lower case, sha256 hex -- the site's private.name_key."""
    plain = hashlib.sha256("somchai jaidee".encode("utf-8")).hexdigest()
    assert name_key("Somchai Jaidee") == name_key("  somchai \t  JAIDEE ") == plain
    assert name_key("Amélie Durand") == name_key("Amélie Durand")      # an accent typed as two characters
    thai = "สมชาย ใจดี"
    assert name_key(" สมชาย   ใจดี ") == hashlib.sha256(unicodedata.normalize("NFC", thai).encode("utf-8")).hexdigest()
    assert name_key("Somchai Jaidee") != name_key("Somchai")
    assert len(name_key(None)) == 64


def test_the_pass_token_is_the_uuid_after_t():
    assert pass_token(PASS) == TOKEN
    assert pass_token(PASS.replace(TOKEN, TOKEN.upper())) == TOKEN                   # sent lower case
    assert pass_token("https://x.test/pass.html?t=%s&lang=en" % TOKEN) == TOKEN
    for nothing in (None, "", "https://x.test/pass.html", "https://x.test/pass.html#t=tok00000001",
                    "https://x.test/pass.html#t=%sff" % TOKEN, 42):
        assert pass_token(nothing) is None


def test_the_site_key_is_made_from_the_booth_key_for_this_purpose_only():
    k = site_key("the-booth-key")
    assert k == hmac.new(b"the-booth-key", b"emma-booth-face-v1", hashlib.sha256).hexdigest()
    assert len(k) == 64 and "the-booth-key" not in k and k != site_key("another-key")
    with pytest.raises(ValueError):
        site_key("")


# ---- a save queues one report: the fingerprint, never the name ---------------------------------------------------

def test_a_save_reports_the_names_fingerprint_and_never_the_name(make, tmp_path):
    site = FakeSite()
    b = scanned(booth_with(tmp_path, site))
    assert b.save("คุณแขก ทดสอบ")["ok"]
    files = on_disk(b)
    assert len(files) == 1 and "คุณแขก" not in files[0] and "\\u0e04" not in files[0]
    doc = json.loads(files[0])["doc"]
    assert set(doc) == {"station", "nameKey", "at", "ref"} and doc["nameKey"] == name_key("คุณแขก ทดสอบ")
    assert doc["station"] == "booth-1"
    assert abs(datetime.fromisoformat(doc["at"]) - datetime.now(timezone.utc)) < timedelta(seconds=30)
    assert b.status()["site"] == {"linked": True, "pending": 1, "error": None}
    out = b.flush_site()
    assert out["sent"] == 1 and b.site.pending() == 0
    path, sent = site.sent[-1]
    assert path == "/rest/v1/rpc/booth_face" and set(sent) == {"station", "nameKey", "at"}    # no ref, no pass


def test_a_second_guest_with_the_same_name_is_reported_by_the_name_they_gave(make, tmp_path):
    """"ต้น -2" is the booth's own record name: the site knows them by what they registered."""
    site = FakeSite()
    b = booth_with(tmp_path, site)
    assert scanned(b).save("ต้น")["ok"]
    r = scanned(b, seed=2).save("ต้น")
    assert r["ok"] and r["name"] == "ต้น -2"
    b.flush_site()
    assert [d["nameKey"] for _, d in site.sent] == [name_key("ต้น")] * 2


def test_no_site_no_report_and_the_booth_saves_as_before(make, tmp_path):
    b = scanned(booth_with(tmp_path, None))
    assert b.save("คุณแขก")["ok"]
    assert b.site.pending() == 0 and not b.site.folder.exists()
    assert b.status()["site"] == {"linked": False, "pending": 0, "error": None}
    assert b.flush_site()["sent"] == 0 and b.check_site() == "no_link"


# ---- the pass token: memory only ---------------------------------------------------------------------------------

def test_a_handed_over_guests_pass_token_goes_from_memory_never_from_disk(make, tmp_path):
    site = FakeSite()
    b = booth_with(tmp_path, site)
    b.hand_over("Anan Wongsa", PASS)
    assert b.claim_hand_over() == "Anan Wongsa"
    scanned(b)
    assert b.save("Anan Wo")["ok"]                                         # a changed name: the pass still says who
    raw = "".join(on_disk(b))
    assert TOKEN not in raw and "pass" not in json.loads(raw)["doc"]
    b.flush_site()
    _, sent = site.sent[-1]
    assert sent["pass"] == TOKEN and sent["nameKey"] == name_key("Anan Wo")
    assert b.site._passes == {}                                            # gone with its report


def test_after_a_restart_a_waiting_report_goes_with_the_fingerprint_alone(make, tmp_path):
    site = FakeSite()
    site.down = True
    b = booth_with(tmp_path, site)
    b.hand_over("Anan Wongsa", PASS)
    b.claim_hand_over()
    assert scanned(b).save("Anan Wongsa")["ok"]
    assert b.flush_site()["error"] == "OSError" and b.site.pending() == 1
    again = SiteOutbox(b.site.folder, site)                                # a new process: nothing in memory
    site.down = False
    assert again.flush()["sent"] == 1
    assert "pass" not in site.sent[-1][1] and site.sent[-1][1]["nameKey"] == name_key("Anan Wongsa")


def test_a_queued_scan_reports_the_pass_the_queue_held(make, tmp_path):
    site = FakeSite()
    b = booth_with(tmp_path, site)
    scan = enrollment.Session(pending=batch(3))
    r = b.save_queued(scan, "Nickname", consent.EVENT_GUEST, pass_url=PASS)
    assert r["ok"], r
    assert TOKEN not in "".join(on_disk(b))
    b.flush_site()
    assert site.sent[-1][1]["pass"] == TOKEN and site.sent[-1][1]["nameKey"] == name_key("Nickname")


# ---- what the site answers ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("result", ["marked", "already", "no_match", "several"])
def test_every_answer_of_the_site_ends_the_report(make, tmp_path, result):
    site = FakeSite(200, {"ok": True, "result": result})
    b = scanned(booth_with(tmp_path, site))
    b.save("คุณแขก")
    assert b.flush_site() == {"sent": 1, "pending": 0, "error": None}


def test_a_report_the_site_calls_invalid_is_dropped(make, tmp_path):
    site = FakeSite(400, {"error": "invalid"})
    b = scanned(booth_with(tmp_path, site))
    b.save("คุณแขก")
    assert b.flush_site()["sent"] == 1 and b.site.pending() == 0


def test_a_key_the_site_does_not_know_waits_and_tries_again_later(make, tmp_path, monkeypatch):
    site = FakeSite(400, {"error": "unauthorized"})
    b = scanned(booth_with(tmp_path, site))
    b.save("คุณแขก")
    assert b.flush_site()["error"] == "unauthorized" and b.site.pending() == 1
    assert b.status()["site"]["error"] == "unauthorized"
    tries = len(site.sent)
    assert b.flush_site()["error"] == "unauthorized" and len(site.sent) == tries     # backs off SITE_RETRY_S
    b.flush_site(force=True)
    assert len(site.sent) == tries + 1
    site.status, site.body = 200, {"ok": True, "result": "marked"}            # the site learns the key
    assert scanned(b, seed=2).save("คนที่สอง")["ok"]                          # a save tries at once
    assert b.flush_site() == {"sent": 2, "pending": 0, "error": None}
    assert b.status()["site"]["error"] is None


def test_no_network_waits_and_nothing_overtakes(make, tmp_path):
    site = FakeSite()
    site.down = True
    b = booth_with(tmp_path, site)
    scanned(b).save("คนแรก")
    scanned(b, seed=2).save("คนที่สอง")
    assert b.flush_site(force=True)["pending"] == 2
    site.down = False
    b.flush_site(force=True)
    assert [d["nameKey"] for _, d in site.sent] == [name_key("คนแรก"), name_key("คนที่สอง")]


def test_the_check_probes_and_marks_nobody(make, tmp_path):
    site = FakeSite(200, {"ok": True, "result": "ready"})
    b = booth_with(tmp_path, site)
    assert b.check_site() == "ok"
    assert site.sent == [("/rest/v1/rpc/booth_face", {"probe": True, "station": "booth-1"})]
    site.status, site.body = 400, {"error": "unauthorized"}
    assert b.check_site() == "unauthorized"
    site.down = True
    assert b.check_site() == "OSError"
    assert b.site.pending() == 0


def test_wipe_takes_the_waiting_reports_too(make, tmp_path):
    site = FakeSite()
    site.down = True
    b = scanned(booth_with(tmp_path, site))
    b.save("คุณแขก")
    b.outbox.folder.mkdir(parents=True, exist_ok=True)
    for f in [*b.outbox.folder.glob("*.json"), *b.archive.folder.glob("*.json")]:
        f.unlink()                                                          # no robot in this test: nothing to wait for
    assert b.wipe()["ok"] and not b.site.folder.exists()


# ---- SiteLink on the wire ----------------------------------------------------------------------------------------

class _Site(BaseHTTPRequestHandler):
    seen: list = []
    answer = (200, {"ok": True, "result": "marked"})

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).seen.append((self.path, dict(self.headers), json.loads(body)))
        status, doc = type(self).answer
        raw = json.dumps(doc).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def wire():
    _Site.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % server.server_address[1]
    server.shutdown()
    server.server_close()


def test_the_link_posts_what_postgrest_reads(wire):
    link = SiteLink(wire + "/", "anon-key", "k" * 64, "ew-test")
    status, body = link.post("/rest/v1/rpc/booth_face", {"station": "booth-1", "nameKey": "ab" * 32, "at": "x"})
    assert (status, body) == (200, {"ok": True, "result": "marked"})
    path, headers, doc = _Site.seen[-1]
    assert path == "/rest/v1/rpc/booth_face"
    assert headers["apikey"] == "anon-key" and "Authorization" not in headers
    assert headers["Content-Type"] == "application/json"
    assert doc == {"p": {"station": "booth-1", "nameKey": "ab" * 32, "at": "x", "key": "k" * 64, "event": "ew-test"}}


def test_the_link_reads_the_sites_errors(wire):
    link = SiteLink(wire, "anon", "k" * 64, "ew-test")
    _Site.answer = (400, {"code": "P0001", "message": "unauthorized", "details": None})
    assert link.post("/rest/v1/rpc/booth_face", {}) == (400, {"error": "unauthorized"})
    _Site.answer = (404, {"code": "PGRST202", "message": "Could not find the function public.booth_face(p)"})
    assert link.post("/rest/v1/rpc/booth_face", {})[1]["error"].startswith("Could not find the function")
    _Site.answer = (200, {"ok": True, "result": "marked"})


def test_the_whole_road_a_save_to_the_wire(make, tmp_path, wire):
    b = booth_with(tmp_path, SiteLink(wire, "anon", site_key("booth-key"), "ew-test"))
    b.hand_over("Anan Wongsa", PASS)
    b.claim_hand_over()
    assert scanned(b).save("Anan Wongsa")["ok"]
    assert b.flush_site()["sent"] == 1
    p = _Site.seen[-1][2]["p"]
    assert p["pass"] == TOKEN and p["nameKey"] == name_key("Anan Wongsa") and p["key"] == site_key("booth-key")
    assert p["event"] == "ew-test" and "name" not in p


# ---- booth_app ---------------------------------------------------------------------------------------------------

def _app():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "booth_app_site_test", Path(__file__).resolve().parent.parent / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def app(monkeypatch):
    for k in ("BOOTH_SITE_URL", "BOOTH_SITE_ANON", "BOOTH_SITE_EVENT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GUEST_SYNC_KEY", "booth-key")
    return _app()


def test_on_by_default_with_the_sites_public_address(app):
    site, why = app._site_link()
    assert why is None and site.url == booth_module.SITE_URL and site.anon == booth_module.SITE_ANON
    assert site.event == booth_module.SITE_EVENT and site.key == site_key("booth-key")


def test_off_no_key_and_a_plain_address_say_so(app, monkeypatch):
    monkeypatch.setenv("BOOTH_SITE_URL", "off")
    assert app._site_link() == (None, None)
    monkeypatch.setenv("BOOTH_SITE_URL", "http://example.test")
    site, why = app._site_link()
    assert site is None and "https://" in why
    monkeypatch.setenv("BOOTH_SITE_URL", "http://127.0.0.1:8095")
    assert app._site_link()[0].url == "http://127.0.0.1:8095"               # the mock site on this machine
    monkeypatch.delenv("BOOTH_SITE_URL")
    monkeypatch.setenv("GUEST_SYNC_KEY", "")
    site, why = app._site_link()
    assert site is None and "GUEST_SYNC_KEY" in why


def test_the_check_line_says_what_the_site_said(app, make, monkeypatch, tmp_path):
    monkeypatch.setattr(booth_module, "Booth", lambda **kw: booth_with(tmp_path, FakeSite(200, {"result": "ready"})))
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    ok, text = app.site_line(until, busy=False)
    assert ok is True and "รับรายงาน" in text
    monkeypatch.setattr(booth_module, "Booth", lambda **kw: booth_with(tmp_path, FakeSite(400, {"error": "unauthorized"})))
    ok, text = app.site_line(until, busy=False)
    assert ok is False and "ยังไม่รู้จักกุญแจ" in text
    down = FakeSite()
    down.down = True
    monkeypatch.setattr(booth_module, "Booth", lambda **kw: booth_with(tmp_path, down))
    ok, text = app.site_line(until, busy=False)
    assert ok is None and "ต่อเว็บเช็กอินไม่ได้" in text
    assert app.site_line(until, busy=True)[0] is None                      # beside a running booth: not asked
    monkeypatch.setenv("BOOTH_SITE_URL", "off")
    assert app.site_line(until, busy=False) == (None, "รายงานสแกนขึ้นเว็บเช็กอิน: ปิด (BOOTH_SITE_URL=off)")


def test_the_door_holds_the_pass_link_for_the_site_with_the_queue_off(app, make, monkeypatch, tmp_path):
    from tests.test_booth_queue import _door

    monkeypatch.delenv("BOOTH_PHONE_QUEUE", raising=False)
    b = booth_with(tmp_path, FakeSite())
    monkeypatch.setattr(app, "BOOTH", b)
    _door(app, "guest=Anan+Wongsa&pass=" + PASS.replace("#", "%23"))
    assert b.claim_hand_over() == "Anan Wongsa" and b._arrival[1] == PASS
    off = booth_with(tmp_path / "off", None)                                 # no site, no queue: never held
    monkeypatch.setattr(app, "BOOTH", off)
    _door(app, "guest=Anan+Wongsa&pass=" + PASS.replace("#", "%23"))
    assert off.claim_hand_over() == "Anan Wongsa" and off._arrival[1] is None
