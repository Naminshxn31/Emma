"""The scan booth that updates itself over the internet (owner 8 Dec 2026: "อัพเดทผ่านไวไฟ จะได้ไม่ต้องลงไปที่ตู้หลายรอบ").

scripts/booth_update.py's update-site half (download_token, update_url, fetch_update, the hold `undo` leaves),
scripts/booth_run.py (the supervisor start-scan-booth.cmd runs), booth_app's "is anybody at the booth?" and
scripts/booth_update_site.py's publish -- against a stand-in for the update site on this machine (plain http to
127.0.0.1, which update_url allows for tests only) and a stand-in booth program. What these pin: the booth takes only
what is signed with its own key and whole; it downloads while guests go on and restarts only when nobody is at it; the
site never holds the key, or the token itself; `undo` is not undone by the next ask.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.test_booth import make, policy  # noqa: F401 -- the booth fixtures
from tests.test_booth_update import KEY, NEW_CODE, OLD_CODE, OWN, _free_port, _kit, _runtime, _tree, _update, upd

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_mod = _load("booth_run_for_test", "scripts/booth_run.py")
site_mod = _load("booth_update_site_for_test", "scripts/booth_update_site.py")

OLD_BUILT = "2026-11-27T22:51:00+07:00"


class Site:
    """The update site (tools/booth-update-site/worker.js) as the booth sees it: the two files for the right token
    only, and every request kept (path, headers)."""

    def __init__(self, key: str = KEY):
        self.token = upd.download_token(key)
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, dict]] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                site.asked.append((self.path, dict(self.headers)))
                body = site.files.get(self.path.split("?")[0])
                status = (401 if self.headers.get("Authorization") != "Bearer " + site.token
                          else 404 if body is None else 200)
                body = body if status == 200 else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, zip_path: Path, manifest: dict) -> None:
        self.files = {"/" + upd.REMOTE_MANIFEST: json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
                      "/" + upd.REMOTE_ZIP: zip_path.read_bytes()}

    def downloads(self) -> int:
        return sum(1 for path, _ in self.asked if path.endswith(".zip"))

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def site():
    s = Site()
    yield s
    s.close()


@pytest.fixture
def port():
    return _free_port()


def _site_kit(tmp_path: Path, site: Site, code=None, station="test-booth") -> Path:
    env = OWN[".env"] + ("BOOTH_UPDATE_URL=%s\nBOOTH_STATION=%s\n" % (site.url, station)).encode()
    return _kit(tmp_path, OLD_CODE if code is None else code, manifest_built=OLD_BUILT, env=env)


# ---- the token and the address ---------------------------------------------------------------------------------------

def test_the_download_token_is_its_own_secret():
    token = upd.download_token(KEY)
    assert token == upd.download_token(KEY) and len(token) == 64 and int(token, 16) >= 0
    assert token != upd.download_token(KEY + "x")
    assert KEY not in token and token != upd._sign_key(KEY).hex()
    # It opens the site and nothing else: what it signs, a booth does not take.
    m = upd.build_manifest(ROOT / "tools", built=OLD_BUILT, commit="t", runtime=_runtime(), guest_key=token)
    assert upd.verify(m, token) and not upd.verify(m, KEY)
    with pytest.raises(ValueError):
        upd.download_token("")


@pytest.mark.parametrize("line,url", [
    ("", upd.UPDATE_URL),
    ("BOOTH_UPDATE_URL=off\n", None),
    ("BOOTH_UPDATE_URL=OFF\n", None),
    ("BOOTH_UPDATE_URL=0\n", None),
    ("BOOTH_UPDATE_URL=https://updates.example.test/booth\n", "https://updates.example.test/booth/"),
    ("BOOTH_UPDATE_URL=http://updates.example.test/\n", None),          # never plain http over the internet
    ("BOOTH_UPDATE_URL=http://127.0.0.1:9999\n", "http://127.0.0.1:9999/"),
    ("BOOTH_UPDATE_URL=file:///C:/updates/\n", None),
])
def test_the_update_site_address(tmp_path, line, url):
    kit = _kit(tmp_path, OLD_CODE, env=OWN[".env"] + line.encode())
    assert upd.update_url(kit) == url


# ---- asking the site ------------------------------------------------------------------------------------------------

def test_a_new_version_is_downloaded_checked_and_left_for_the_booth_to_apply(tmp_path, site, port):
    kit = _site_kit(tmp_path, site)
    before = _tree(kit)
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)

    got = upd.fetch_update(kit, site.url, KEY, {"X-Booth-Station": "test-booth"})
    assert got["what"] == "ready" and got["manifest"] == new
    path = got["path"]
    assert path.parent == kit / upd.INBOX and path.name == "emma-scan-booth-update-%s.zip" % new["code"]
    assert path.read_bytes() == zp.read_bytes()
    assert {p.name for p in (kit / upd.INBOX).iterdir()} == {path.name}       # no download.part left
    assert {k: v for k, v in _tree(kit).items() if not k.startswith(upd.INBOX)} == before   # nothing applied yet
    # The booth asks with the token, never the key.
    for asked, headers in site.asked:
        assert headers["Authorization"] == "Bearer " + site.token and headers["User-Agent"] == "emma-scan-booth"
        assert KEY not in asked and all(KEY not in v for v in headers.values())
    assert site.asked[0][1]["X-Booth-Station"] == "test-booth"

    # Asked again: the zip it has already is not downloaded again.
    assert upd.fetch_update(kit, site.url, KEY)["what"] == "ready" and site.downloads() == 1
    assert upd.run(kit, str(path), port=port) == 0
    for rel, data in NEW_CODE.items():
        assert (kit / rel).read_bytes() == data, rel
    assert upd.fetch_update(kit, site.url, KEY)["what"] == "same" and site.downloads() == 1


def test_a_zip_changed_on_the_way_is_never_kept(tmp_path, site):
    kit = _site_kit(tmp_path, site)
    before = _tree(kit)
    zp, new = _update(tmp_path, NEW_CODE, swap={"app/booth.py": b"something else"})
    site.publish(zp, new)
    with pytest.raises(upd.Refused):
        upd.fetch_update(kit, site.url, KEY)
    assert not list((kit / upd.INBOX).glob("*"))
    assert _tree(kit) == before


def test_a_version_signed_with_another_key_is_refused_before_any_download(tmp_path, site):
    kit = _site_kit(tmp_path, site)
    zp, new = _update(tmp_path, NEW_CODE, key="somebody-elses-key-0123456789abcdef")
    site.publish(zp, new)
    with pytest.raises(upd.Refused):
        upd.fetch_update(kit, site.url, KEY)
    assert site.downloads() == 0 and not (kit / upd.INBOX).exists()


def test_a_publish_between_the_two_asks_is_taken_on_the_next_ask(tmp_path, site):
    kit = _site_kit(tmp_path, site)
    zp_a, a = _update(tmp_path, NEW_CODE, name="a.zip")
    zp_b, b = _update(tmp_path, dict(NEW_CODE, **{"app/booth.py": b"newer booth"}), built="2026-11-29T09:00:00+07:00",
                      name="b.zip")
    site.publish(zp_b, b)
    site.files["/" + upd.REMOTE_MANIFEST] = json.dumps(a).encode()      # latest.json from one, the zip from the other
    with pytest.raises(upd.Refused, match="ระหว่างโหลด"):
        upd.fetch_update(kit, site.url, KEY)
    assert not list((kit / upd.INBOX).glob("*"))
    site.publish(zp_b, b)
    assert upd.fetch_update(kit, site.url, KEY)["what"] == "ready"


def test_the_wrong_token_gets_nothing(tmp_path, site):
    kit = _site_kit(tmp_path, site)
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)
    with pytest.raises(OSError):                                         # 401: the next ask, as for no network
        upd.fetch_update(kit, site.url, "not-this-booths-key")
    assert not (kit / upd.INBOX).exists()


def test_older_and_needs_the_full_kit_change_nothing(tmp_path, site):
    kit = _site_kit(tmp_path, site)
    zp, old = _update(tmp_path, NEW_CODE, built="2026-11-01T10:00:00+07:00", name="old.zip")
    site.publish(zp, old)
    assert upd.fetch_update(kit, site.url, KEY)["what"] == "older"
    zp, big = _update(tmp_path, NEW_CODE, runtime=_runtime(python="9.9.9"), name="big.zip")
    site.publish(zp, big)
    got = upd.fetch_update(kit, site.url, KEY)
    assert got["what"] == "runtime" and got["problems"]
    assert site.downloads() == 0 and not (kit / upd.INBOX).exists()


def test_undo_is_not_undone_by_the_next_ask(tmp_path, site, port):
    kit = _site_kit(tmp_path, site)
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)
    got = upd.fetch_update(kit, site.url, KEY)
    assert upd.run(kit, str(got["path"]), port=port) == 0
    assert upd.run(kit, "undo", port=port) == 0
    assert new["sig"] in upd.held(kit) and not (kit / upd.INBOX).exists()
    assert (kit / "app" / "booth.py").read_bytes() == OLD_CODE["app/booth.py"]
    assert upd.fetch_update(kit, site.url, KEY)["what"] == "held" and site.downloads() == 1
    # A newer one than the version taken back is installed as usual.
    newer = dict(NEW_CODE, **{"app/booth.py": b"the fixed booth"})
    zp2, fixed = _update(tmp_path, newer, built="2026-11-29T09:00:00+07:00", name="fixed.zip")
    site.publish(zp2, fixed)
    got = upd.fetch_update(kit, site.url, KEY)
    assert got["what"] == "ready"
    assert upd.run(kit, str(got["path"]), port=port) == 0
    assert (kit / "app" / "booth.py").read_bytes() == b"the fixed booth"


def test_a_zip_left_in_the_inbox_is_applied_only_while_still_newer(tmp_path, site):
    kit = _site_kit(tmp_path, site)
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)
    path = upd.fetch_update(kit, site.url, KEY)["path"]
    picked = run_mod.ready_in_inbox(kit, upd, KEY)
    assert picked is not None and picked[0] == path and picked[1]["sig"] == new["sig"]
    upd._hold(kit, new["sig"], True)                                     # taken back with undo since
    assert run_mod.ready_in_inbox(kit, upd, KEY) is None and not (kit / upd.INBOX).exists()


# ---- is anybody at the booth? ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("status,quiet", [
    ({"in_use": False, "quiet_s": 300}, True),
    ({"in_use": False, "quiet_s": 120}, True),
    ({"in_use": False, "quiet_s": 30}, False),                           # touched half a minute ago
    ({"in_use": True, "quiet_s": 300}, False),                           # a guest mid-scan, or at the phone desk
    ({"quiet_s": 300}, False),                                           # a booth_app that does not say
    ({"in_use": False, "quiet_s": "300"}, False),
    (None, False),                                                       # no answer
])
def test_only_a_booth_that_says_it_is_quiet_is_restarted(status, quiet):
    assert run_mod.is_quiet(status, 120) is quiet


def test_the_booth_knows_when_a_guest_is_in_its_hands(make):  # noqa: F811
    b = make()
    assert b.in_use() is False
    b.hand_over("คุณแขก")                                               # check-in has just sent a guest
    assert b.in_use() is True
    assert b.in_use(now=time.monotonic() + 120) is False                 # nobody came for it
    b.claim_hand_over()
    assert b.start()["ok"] and b.in_use() is True                       # reading the notice
    b.cancel()
    assert b.in_use() is False
    assert b.start()["ok"]
    b.sweep(now=time.monotonic() + 3600)                                 # walked off: let go, and quiet again
    assert b.in_use() is False


def test_what_counts_as_somebody_at_the_booth():
    app = _load("booth_app_for_autoupdate_test", "scripts/booth_app.py")

    class Ask:
        def __init__(self, **headers):
            self.headers = headers

    def touched(path, **headers) -> bool:
        app._LAST_USE[0] = 0.0
        app._touch(Ask(**headers), path)
        return app._LAST_USE[0] != 0.0

    assert touched("/status", **{"X-Booth-Run": "1"}) is False           # booth_run.py's own look
    assert touched("/status", **{"Sec-Fetch-Site": "same-origin"}) is False   # the booth page's own poll
    assert touched("/status", **{"Sec-Fetch-Site": "cross-site"}) is True     # the kiosk: a guest just checked in
    assert touched("/status") is True
    assert touched("/start", **{"Sec-Fetch-Site": "same-origin"}) is True     # a guest at the screen
    app.BOOTH = None
    assert app.in_use() is True                                          # no booth yet: never restarted
    q = app.quiet()
    assert set(q) == {"quiet_s", "in_use", "code"} and isinstance(q["quiet_s"], int)


def test_check_says_where_the_booth_stands_with_the_update_site(tmp_path, site):
    app = _load("booth_app_for_update_line_test", "scripts/booth_app.py")
    kit = _site_kit(tmp_path, site)
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)
    ok, text = app.update_line(kit, timeout=5)
    assert ok is True and new["code"] in text and "ลงเอง" in text

    same, _ = _update(tmp_path, OLD_CODE, name="same.zip")                 # what the booth already runs
    site.publish(same, upd.installed_manifest(kit))
    ok, text = app.update_line(kit, timeout=5)
    assert ok is True and "รุ่นล่าสุด" in text

    (kit / ".env").write_bytes(("GUEST_SYNC_KEY=another-booths-key-0123456789\nBOOTH_UPDATE_URL=%s\n" % site.url).encode())
    ok, text = app.update_line(kit, timeout=5)                           # 401: a wrong key, not "offline"
    assert ok is False and "GUEST_SYNC_KEY" in text

    (kit / ".env").write_bytes(OWN[".env"] + b"BOOTH_UPDATE_URL=off\n")
    assert app.update_line(kit, timeout=5)[0] is None
    (kit / "python" / "python.exe").unlink()
    assert app.update_line(kit, timeout=5)[0] is None                    # the repo: git, not this


# ---- the supervisor ---------------------------------------------------------------------------------------------------

FAKE_APP = r'''
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

kit, log, mode = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
args = sys.argv[4:]
port = int(args[args.index("--port") + 1])
with log.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps({"args": args, "booth": (kit / "app" / "booth.py").read_text(encoding="utf-8")}) + "\n")
if "--restarted" in args:
    sys.exit(7)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"in_use": mode == "busy", "quiet_s": 999}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = HTTPServer(("127.0.0.1", port), H)
if mode != "quiet":                                  # busy / brief: ends by itself after a while
    threading.Timer(float(mode == "busy" and 4 or 2), lambda: os._exit(0)).start()
server.serve_forever()
'''


def _supervise(tmp_path: Path, kit: Path, port: int, mode: str) -> tuple[int, list[dict]]:
    app = tmp_path / "fake_booth_app.py"
    app.write_text(FAKE_APP, encoding="utf-8")
    log = tmp_path / ("starts-%s.jsonl" % mode)
    out: dict = {}
    argv = [str(kit), str(log), mode, "--port", str(port)]
    worker = threading.Thread(target=lambda: out.update(code=run_mod.supervise(
        argv, kit, app=app, first=0.2, every=3600, quiet_s=0, tick=0.2)), daemon=True)
    worker.start()
    worker.join(60)
    assert not worker.is_alive(), "the supervisor did not end"
    starts = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return out["code"], starts


def test_the_booth_updates_itself_when_nobody_is_at_it(tmp_path, site, port, capsys):
    kit = _site_kit(tmp_path, site)
    old = upd.installed_manifest(kit)
    env = (kit / ".env").read_bytes()
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)

    code, starts = _supervise(tmp_path, kit, port, "quiet")
    assert code == 7                                                     # the restarted booth's own exit, passed on
    assert [s["booth"] for s in starts] == ["old booth", "new booth"]
    assert "--restarted" not in starts[0]["args"]
    assert "--no-open" in starts[1]["args"] and "--restarted" in starts[1]["args"]   # the screen is not opened again
    for rel, data in NEW_CODE.items():
        assert (kit / rel).read_bytes() == data, rel
    assert (kit / ".env").read_bytes() == env
    for rel in ("data/faces/booth/people.json", "data/booth-screen/booth-camera.json"):
        assert (kit / rel).read_bytes() == OWN[rel], rel
    assert upd.installed_manifest(kit)["sig"] == new["sig"]
    assert not list((kit / upd.INBOX).glob("*.zip"))
    assert (kit / upd.BACKUP).is_dir()                                   # `undo` still there
    said = site.asked[0][1]                                              # what the team upstairs sees (--seen)
    assert said["X-Booth-Station"] == "test-booth" and said["X-Booth-Have"] == "%s %s" % (old["code"], OLD_BUILT)
    assert said["X-Booth-State"] == "starting"
    out = capsys.readouterr().out
    assert "โหลดรุ่นใหม่แล้ว" in out and "หยุดตู้เพื่อติดตั้ง" in out and "อัปเดตแล้ว" in out


def test_a_busy_booth_is_never_stopped_and_takes_the_update_at_its_next_start(tmp_path, site, port):
    kit = _site_kit(tmp_path, site)
    before = _tree(kit)
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)

    code, starts = _supervise(tmp_path, kit, port, "busy")             # a guest all along; then the window closes
    assert code == 0 and [s["booth"] for s in starts] == ["old booth"]
    assert site.downloads() == 1                                         # downloaded while the guest went on...
    assert {k: v for k, v in _tree(kit).items() if not k.startswith(upd.INBOX)} == before   # ...and nothing applied
    assert list((kit / upd.INBOX).glob("*.zip"))

    site.files = {}                                                      # the site out of reach the next morning
    code, starts = _supervise(tmp_path, kit, port, "brief")
    assert code == 0 and [s["booth"] for s in starts] == ["new booth"]  # applied before the booth opened
    assert "--restarted" not in starts[0]["args"]                       # a first start: the screen opens as always
    assert upd.installed_manifest(kit)["sig"] == new["sig"]


def test_not_a_kit_or_updates_off_runs_the_booth_as_before(tmp_path, site, port):
    zp, new = _update(tmp_path, NEW_CODE)
    site.publish(zp, new)
    kit = _site_kit(tmp_path, site)
    (kit / ".env").write_bytes(OWN[".env"] + ("BOOTH_UPDATE_URL=off\n").encode())
    code, starts = _supervise(tmp_path, kit, port, "brief")
    assert code == 0 and [s["booth"] for s in starts] == ["old booth"] and not site.asked

    (kit / ".env").write_bytes(OWN[".env"] + ("BOOTH_UPDATE_URL=%s\n" % site.url).encode())
    (kit / "python" / "python.exe").unlink()                             # the repo, not a kit
    code, starts = _supervise(tmp_path, kit, port, "brief")
    assert code == 0 and len(starts) == 2 and not site.asked


# ---- publishing (this PC) ---------------------------------------------------------------------------------------------

def test_publish_puts_up_the_two_files_and_only_the_tokens_hash(tmp_path, monkeypatch):
    zp, new = _update(tmp_path, NEW_CODE)
    monkeypatch.setattr(site_mod, "STAGE", tmp_path / "stage")
    monkeypatch.setattr(site_mod, "_upd", lambda: upd)
    monkeypatch.setattr(site_mod, "wrangler", lambda: ["wrangler"])
    ran = []

    class Done:
        returncode = 0

    monkeypatch.setattr(site_mod.subprocess, "run", lambda cmd, cwd: ran.append((cmd, cwd)) or Done())
    monkeypatch.setattr(upd, "remote_manifest", lambda base, key, headers=None, timeout=20: new)
    site_mod.publish(zp, new, KEY)

    stage = tmp_path / "stage"
    assert ran == [(["wrangler", "deploy"], stage)]
    assert json.loads((stage / "public" / "latest.json").read_text(encoding="utf-8")) == new
    assert (stage / "public" / "emma-scan-booth-update.zip").read_bytes() == zp.read_bytes()
    config = json.loads((stage / "wrangler.json").read_text(encoding="utf-8"))
    token = upd.download_token(KEY)
    assert config["vars"] == {"TOKEN_SHA256": hashlib.sha256(token.encode()).hexdigest()}
    assert config["assets"]["run_worker_first"] is True                  # no file served without the token
    for path in stage.rglob("*"):
        if path.is_file() and path.suffix in (".json", ".js"):
            text = path.read_text(encoding="utf-8")
            assert KEY not in text and token not in text, path


def test_publish_refuses_a_version_not_signed_with_this_pcs_key(tmp_path, monkeypatch):
    zp, other = _update(tmp_path, NEW_CODE, key="somebody-elses-key-0123456789abcdef")
    monkeypatch.setattr(site_mod, "STAGE", tmp_path / "stage")
    monkeypatch.setattr(site_mod, "_upd", lambda: upd)
    monkeypatch.setattr(site_mod.subprocess, "run", lambda *a, **k: pytest.fail("deployed"))
    with pytest.raises(SystemExit):
        site_mod.publish(zp, other, KEY)


@pytest.mark.parametrize("state,words", [
    ("ok", "รุ่นล่าสุดแล้ว"), ("waiting:abc123", "abc123"), ("updated:abc123", "ติดตั้งรุ่น abc123 แล้ว"),
    ("something-new", "something-new"), ("", "?"),
])
def test_seen_says_each_state_in_thai(state, words):
    assert words in site_mod.say_state(state)


def test_the_site_worker_wants_the_token_for_everything_but_health():
    worker = (ROOT / "tools" / "booth-update-site" / "worker.js").read_text(encoding="utf-8")
    assert (worker.index('"/health"') < worker.index("env.TOKEN_SHA256") < worker.index('"/seen"')
            < worker.index("env.ASSETS"))
    conf = json.loads((ROOT / "tools" / "booth-update-site" / "site.json").read_text(encoding="utf-8"))
    assert set(conf) == {"_", "name", "url", "compatibility_date", "kv_seen"}             # nothing secret
    assert conf["url"] == upd.UPDATE_URL and conf["url"].startswith("https://")
