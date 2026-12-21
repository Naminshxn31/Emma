"""The scan booth's screen opens full screen by itself (scripts/booth_app.py, owner 27 Nov 2026: "ตู้แสกน ถ้าเราไม่
parsec เข้าไปมันก็แนวตั้ง แต่ไม่เต็มจอ"). Nothing here opens a browser: Popen, the window sweep and webbrowser are
stand-ins that record what would have run."""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import booth as booth_module, booth_photos, enrollment
from app.config import settings
from tests.test_booth import StatusLink, _ok_body, policy  # noqa: F401 -- `policy`: the fixture

ROOT = Path(__file__).resolve().parent.parent


def _app():
    spec = importlib.util.spec_from_file_location("booth_app_screen_test", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def app(monkeypatch, tmp_path):
    """booth_app with a fake Chrome, a recorded Popen / window sweep / webbrowser and its profile in tmp."""
    mod = _app()
    ran, swept, tabs = [], [], []
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.write_bytes(b"")
    monkeypatch.setattr(mod, "SCREEN_BROWSERS", (str(chrome),))
    monkeypatch.setattr(mod, "SCREEN_PROFILE", tmp_path / "booth-screen")
    monkeypatch.setattr(mod.subprocess, "Popen", lambda cmd, **kw: ran.append(cmd))
    monkeypatch.setattr(mod, "screen_windows", lambda close: (swept.append((close, len(ran))), 0)[1])
    monkeypatch.setattr(mod.webbrowser, "open", lambda url: tabs.append(url))
    monkeypatch.delenv("BOOTH_KIOSK", raising=False)
    monkeypatch.delenv("BOOTH_BROWSER", raising=False)
    mod.ran, mod.swept, mod.tabs, mod.chrome = ran, swept, tabs, chrome
    return mod


def test_the_screen_opens_full_screen_in_a_profile_of_its_own(app):
    assert app.open_screen("http://127.0.0.1:8771/") == "chrome"
    (cmd,) = app.ran
    assert cmd[0] == str(app.chrome)
    assert "--kiosk" in cmd
    # Its own profile: with the everyday one Chrome hands the URL to the browser already open and drops --kiosk.
    assert "--user-data-dir=%s" % app.SCREEN_PROFILE in cmd
    assert cmd[-1] == "http://127.0.0.1:8771/"
    # A swipe is not Back and a pinch is not a zoom on a touchscreen nobody can undo.
    assert {"--overscroll-history-navigation=0", "--disable-pinch"} <= set(cmd)
    # One window: an old one of this profile is closed before the new one opens.
    assert app.swept == [(True, 0)]


def test_the_profile_is_the_same_folder_every_start_and_keeps_its_camera_grant(app):
    prefs = app.SCREEN_PROFILE / "Default" / "Preferences"
    prefs.parent.mkdir(parents=True)
    granted = {"http://127.0.0.1:8771,*": {"setting": 1}}
    prefs.write_text(json.dumps({"profile": {"exit_type": "Crashed", "content_settings": {
        "exceptions": {"media_stream_camera": granted}}}}), encoding="utf-8")
    app.open_screen("http://127.0.0.1:8771/")
    app.open_screen("http://127.0.0.1:8771/")
    dirs = {[a for a in cmd if a.startswith("--user-data-dir=")][0] for cmd in app.ran}
    assert dirs == {"--user-data-dir=%s" % app.SCREEN_PROFILE}
    data = json.loads(prefs.read_text(encoding="utf-8"))
    assert data["profile"]["content_settings"]["exceptions"]["media_stream_camera"] == granted
    assert data["profile"]["exit_type"] == "Normal"                  # no "restore pages?" over the booth
    # Nothing a guest typed is offered to the next one; no "save password?" over the check-in sign-in.
    assert data["autofill"]["enabled"] is False and data["autofill"]["profile_enabled"] is False
    assert data["credentials_enable_service"] is False


def test_the_shipped_profile_lives_in_the_booths_folder_and_out_of_git():
    mod = _app()
    assert mod.SCREEN_PROFILE == ROOT / "data" / "booth-screen"
    assert "data/booth-screen/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_beside_the_check_in_kiosk_the_window_opens_the_check_in_page(app):
    # The kiosk hands the guest to the booth in this same window (a form POST) and the booth sends them back
    # there: one full-screen window for both.
    assert app.show_screen("http://127.0.0.1:8771/", "https://kiosk.example/kiosk") == "kiosk"
    assert app.ran[0][-1] == "https://kiosk.example/kiosk" and app.tabs == []


def test_on_its_own_the_window_opens_the_booth(app):
    assert app.show_screen("http://127.0.0.1:8771/", None) == "kiosk"
    assert app.ran[0][-1] == "http://127.0.0.1:8771/" and app.tabs == []


def test_kiosk_off_is_the_old_way(app, monkeypatch):
    monkeypatch.setenv("BOOTH_KIOSK", "off")
    assert app.show_screen("http://127.0.0.1:8771/", "https://kiosk.example/kiosk") == "none"
    assert app.show_screen("http://127.0.0.1:8771/", None) == "tab"
    assert app.ran == [] and app.tabs == ["http://127.0.0.1:8771/"]


def test_no_browser_says_so_and_falls_back_to_a_tab(app, monkeypatch, capsys):
    monkeypatch.setattr(app, "SCREEN_BROWSERS", ())
    assert app.show_screen("http://127.0.0.1:8771/", None) == "tab"
    assert app.ran == [] and app.tabs == ["http://127.0.0.1:8771/"]
    assert "ไม่พบ Chrome หรือ Edge" in capsys.readouterr().out


def test_chrome_first_then_edge_and_edge_gets_its_full_screen_kiosk(app, monkeypatch, tmp_path):
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.write_bytes(b"")
    monkeypatch.setattr(app, "SCREEN_BROWSERS", (str(tmp_path / "nowhere" / "chrome.exe"), str(app.chrome), str(edge)))
    assert app.screen_browser() == str(app.chrome)
    app.open_screen("http://127.0.0.1:8771/")
    assert "--edge-kiosk-type=fullscreen" not in app.ran[-1]
    monkeypatch.setattr(app, "SCREEN_BROWSERS", (str(tmp_path / "nowhere" / "chrome.exe"), str(edge)))
    assert app.screen_browser() == str(edge)
    app.open_screen("http://127.0.0.1:8771/")
    assert "--edge-kiosk-type=fullscreen" in app.ran[-1] and "--kiosk" in app.ran[-1]
    monkeypatch.setenv("BOOTH_BROWSER", '"%s"' % edge)                # named in .env, quotes and all
    monkeypatch.setattr(app, "SCREEN_BROWSERS", (str(app.chrome),))
    assert app.screen_browser() == str(edge)


@pytest.fixture
def started(app, monkeypatch, tmp_path, policy):  # noqa: F811
    """main() up to the server, with the booth's own setup stood in for."""
    monkeypatch.setattr(booth_module, "DEFAULT_STORE", tmp_path / "booth")
    monkeypatch.setattr(enrollment, "ENROLLED", enrollment.ENROLLED)
    monkeypatch.setattr(settings, "face_gallery", settings.face_gallery)
    monkeypatch.setattr(settings, "face_threshold", settings.face_threshold)
    monkeypatch.setattr(settings, "face_consent_days", settings.face_consent_days)
    monkeypatch.setattr(settings, "face_scan_pin", settings.face_scan_pin)
    monkeypatch.setattr(booth_photos, "_folder", booth_photos._folder)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(app.faces, "available", lambda: True)
    monkeypatch.setenv("BOOTH_CONSENT_UNTIL", (datetime.now(timezone.utc).astimezone()
                                               + timedelta(days=30)).isoformat(timespec="seconds"))
    monkeypatch.setenv("BOOTH_RETURN_URL", "https://kiosk.example/kiosk")
    monkeypatch.setattr(app, "_link", lambda: (None, None))
    monkeypatch.setattr(app, "_housekeeping", lambda: None)
    opened = []
    monkeypatch.setattr(app, "open_screen", lambda url: (opened.append(url), "chrome")[1])
    app.opened = opened
    return app


def test_a_second_start_while_the_booth_runs_opens_its_screen_again(started, monkeypatch):
    # Staff closed the screen with Alt+F4; double-clicking start-scan-booth.cmd again brings it back.
    def busy(*_a, **_k):
        raise OSError("port in use")

    monkeypatch.setattr(started, "BoothServer", busy)
    monkeypatch.setattr(started, "_booth_answers", lambda port: True)
    monkeypatch.setattr(sys, "argv", ["booth_app.py", "--port", "18991"])
    assert started.main() == 0
    assert started.opened == ["https://kiosk.example/kiosk"]
    # Something else on the port: nothing is opened over it.
    started.opened.clear()
    monkeypatch.setattr(started, "_booth_answers", lambda port: False)
    assert started.main() == 1 and started.opened == []


def test_a_second_start_builds_nothing_before_it_finds_the_booth_running(started, monkeypatch, capsys):
    """Review 27 Nov: the second double-click built a whole Booth on the running booth's own store, asked the robot
    and ran purge() -- a second process deleting guests' files under the first one's feet -- before it found the
    port taken. Now the port is the first thing it tries."""
    built, asked = [], []

    class NoBooth:
        def __init__(self, *_a, **kw):
            built.append(kw)
            raise AssertionError("a second start built a Booth")

    def busy(*_a, **_k):
        raise OSError("port in use")

    monkeypatch.setattr(started.booth, "Booth", NoBooth)
    monkeypatch.setattr(started, "_link", lambda: (asked.append(1), (None, None))[1])
    monkeypatch.setattr(started, "BoothServer", busy)
    monkeypatch.setattr(started, "_booth_answers", lambda port: True)
    monkeypatch.setattr(sys, "argv", ["booth_app.py", "--port", "18993"])
    assert started.main() == 0
    assert built == [] and asked == [] and started.BOOTH is None
    assert started.opened == ["https://kiosk.example/kiosk"]          # the screen again, on the address of this .env
    assert "เปิดอยู่แล้ว" in capsys.readouterr().out
    # --no-open: said, and still nothing built.
    started.opened.clear()
    monkeypatch.setattr(sys, "argv", ["booth_app.py", "--port", "18993", "--no-open"])
    assert started.main() == 1 and built == [] and asked == [] and started.opened == []


def test_the_first_start_opens_the_screen_unless_told_not_to(started, monkeypatch):
    shown = []

    class Server:
        def __init__(self, *_a):
            pass

        def serve_forever(self):
            raise KeyboardInterrupt

    monkeypatch.setattr(started, "BoothServer", Server)
    monkeypatch.setattr(started, "show_screen", lambda target, back: shown.append((target, back)))
    monkeypatch.setattr(sys, "argv", ["booth_app.py", "--port", "18992"])
    assert started.main() == 0
    assert shown == [("http://127.0.0.1:18992/", "https://kiosk.example/kiosk")]
    shown.clear()
    monkeypatch.setattr(sys, "argv", ["booth_app.py", "--port", "18992", "--no-open"])
    assert started.main() == 0 and shown == []


def test_booth_answers_only_for_a_booth(started):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    class Other(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):
            body = b'{"hello": 1}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    other = ThreadingHTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        assert started._booth_answers(other.server_address[1]) is False
    finally:
        other.shutdown()
        other.server_close()
    started.BOOTH = booth_module.Booth(booth_module.DEFAULT_STORE, until=datetime.now(timezone.utc).astimezone()
                                       + timedelta(days=3), link=None)
    real = started.BoothServer(("127.0.0.1", 0), started.Handler)
    threading.Thread(target=real.serve_forever, daemon=True).start()
    try:
        assert started._booth_answers(real.server_address[1]) is True
    finally:
        real.shutdown()
        real.server_close()


def test_check_beside_a_running_booth_builds_nothing_and_asks_nothing(started, monkeypatch, capsys):
    """Review 27 Nov: start-scan-booth.cmd runs --check first on every double-click, and check() built a Booth over
    the running booth's own store, asked the robot (up to PUSH_TIMEOUT_S) and flushed the outbox beside the running
    booth's own flushes -- its lock is per process. Now a booth answering on the port is left alone: said, the rest of
    the machine still checked, no Booth built. A port something else holds is said in red (the booth will not start
    there), and nothing is built either; a free port is checked as before."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import socket
    import threading

    _ready_but_the_screen(started, monkeypatch)
    robot, copy = started._link()[0], started._archive_link()[0]
    started.BOOTH = booth_module.Booth(booth_module.DEFAULT_STORE, until=datetime.now(timezone.utc).astimezone()
                                       + timedelta(days=3), link=None)
    real = started.BoothServer(("127.0.0.1", 0), started.Handler)            # the booth already running
    threading.Thread(target=real.serve_forever, daemon=True).start()
    built, booth_class = [], booth_module.Booth

    def counted(*a, **kw):
        built.append(1)
        return booth_class(*a, **kw)

    monkeypatch.setattr(started.booth, "Booth", counted)
    try:
        assert started.check(real.server_address[1]) == 0
        out = capsys.readouterr().out
        assert built == [] and robot.asked == 0 and copy.asked == 0
        assert "เปิดอยู่แล้ว" in out and "ไม่ถามหุ่น" in out
        assert "BOOTH_PIN ตั้งแล้ว" in out and "ใบรับรองของหุ่น" in out          # the rest still checked
        assert "ไม่มีข้อมูลค้างส่ง" not in out                                 # the queue was not touched
    finally:
        real.shutdown()
        real.server_close()

    class Other(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):
            body = b'{"hello": 1}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    other = ThreadingHTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        assert started.check(other.server_address[1]) == 1
        (bad,) = _bad_lines(capsys.readouterr().out)
        assert str(other.server_address[1]) in bad and built == [] and robot.asked == 0 and copy.asked == 0
    finally:
        other.shutdown()
        other.server_close()

    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    assert started.check(port) == 0
    out = capsys.readouterr().out
    # Two Booths: the robot's queue and the project computer's copy (v3, 29 Nov) each have their own check.
    assert built == [1, 1] and robot.asked >= 1 and copy.asked >= 1
    assert "ไม่มีข้อมูลค้างส่ง" in out and "เปิดอยู่แล้ว" not in out


def test_check_says_when_the_screen_cannot_open_full_screen(started, monkeypatch, capsys):
    monkeypatch.setenv("BOOTH_PIN", "1234")
    monkeypatch.setenv("BOOTH_CONTROLLER", "x")
    monkeypatch.setenv("BOOTH_CONTACT", "x")
    robot = StatusLink(body=_ok_body())
    robot.pin = "0" * 64
    monkeypatch.setattr(started, "_link", lambda: (robot, None))
    _archive_ready(started, monkeypatch)
    assert started.check() == 0                                       # Chrome found: ready
    assert "จอตู้เปิดเต็มจอด้วย chrome" in capsys.readouterr().out
    monkeypatch.setattr(started, "SCREEN_BROWSERS", ())
    assert started.check() == 1                                       # none: a tab and F11 on a PC with no keyboard
    assert "ไม่พบ Chrome หรือ Edge" in capsys.readouterr().out
    monkeypatch.setenv("BOOTH_KIOSK", "off")
    assert started.check() == 0                                       # asked for the old way: a note, not a failure


def _archive_ready(started, monkeypatch) -> StatusLink:
    """The project computer's copy set up and answering. The notice in use since 29 Nov 02:49 (v3) tells guests a copy
    goes there, and --check says [ !! ] while GUEST_ARCHIVE_URL is unset (the archive chat's decision, CHANGELOG
    29 Nov): every "ready" here sat on that red row from then on -- 15 of these tests failed with two [ !! ] lines
    (found 30 Nov). The tests are about the rest of --check, so the copy is ready like the robot is."""
    monkeypatch.setenv("GUEST_ARCHIVE_URL", "https://archive.example.test:8005")
    copy = StatusLink(body={"ok": True, "guests": 0})
    monkeypatch.setattr(started, "_archive_link", lambda: (copy, None))
    return copy


def _ready_but_the_screen(started, monkeypatch):
    for k, v in (("BOOTH_PIN", "1234"), ("BOOTH_CONTROLLER", "x"), ("BOOTH_CONTACT", "x")):
        monkeypatch.setenv(k, v)
    robot = StatusLink(body=_ok_body())
    robot.pin = "0" * 64
    monkeypatch.setattr(started, "_link", lambda: (robot, None))
    _archive_ready(started, monkeypatch)


def _bad_lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith("[ !! ]")]


def test_check_says_in_red_when_the_screen_would_open_in_edge(started, monkeypatch, capsys, tmp_path):
    """Review 27 Nov (from Microsoft's kiosk docs, not tried on the booth PC): Edge's kiosk may run InPrivate, and
    then the booth's own profile keeps nothing -- the camera grant (asked again in front of a guest), the check-in
    sign-in, "this PC has the face booth". Edge's flags stay as they are; --check says: install Chrome."""
    _ready_but_the_screen(started, monkeypatch)
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.write_bytes(b"")
    monkeypatch.setattr(started, "SCREEN_BROWSERS", (str(tmp_path / "nowhere" / "chrome.exe"), str(edge)))
    assert started.check() == 1
    (bad,) = _bad_lines(capsys.readouterr().out)
    assert "Edge" in bad and "InPrivate" in bad and "Chrome" in bad and str(edge) in bad
    # Named on purpose in .env: still said (it is the same Edge), and which setting chose it.
    monkeypatch.setenv("BOOTH_BROWSER", str(edge))
    assert started.check() == 1
    (bad,) = _bad_lines(capsys.readouterr().out)
    assert "BOOTH_BROWSER" in bad and "Chrome" in bad
    # Chrome there: picked first, nothing said about Edge.
    monkeypatch.delenv("BOOTH_BROWSER")
    monkeypatch.setattr(started, "SCREEN_BROWSERS", (str(started.chrome), str(edge)))
    assert started.check() == 0
    assert "Edge" not in capsys.readouterr().out


def test_the_screen_opened_in_edge_says_so_at_the_terminal_with_its_flags_unchanged(app, monkeypatch, capsys, tmp_path):
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.write_bytes(b"")
    monkeypatch.setattr(app, "SCREEN_BROWSERS", (str(edge),))
    monkeypatch.setattr(app, "panel_size", lambda: (1080, 1920))
    monkeypatch.delenv("BOOTH_SCREEN_SCALE", raising=False)
    app.open_screen("http://127.0.0.1:8771/")
    assert "InPrivate" in capsys.readouterr().out
    assert app.ran[-1][1:] == ["--user-data-dir=%s" % app.SCREEN_PROFILE, *app.SCREEN_FLAGS, *app.EDGE_FLAGS,
                               "http://127.0.0.1:8771/"]


@pytest.mark.parametrize("pin,ready", [("9753", True), ("97531864", True), (" 975318 ", True),
                                       ("975", False), ("975318642", False), ("97x3", False), ("wxyz", False),
                                       ("๙๗๕๓", False), ("97 53", False), ("", False)])
def test_check_wants_a_pin_the_booths_pad_can_type(started, monkeypatch, capsys, pin, ready):
    """The booth's PIN pad has the ten digits and nothing else: a BOOTH_PIN with a letter (or a Thai digit) cannot be
    typed at the screen, so nobody could withdraw a guest or turn the camera there. Said, never the PIN itself."""
    _ready_but_the_screen(started, monkeypatch)
    monkeypatch.setenv("BOOTH_PIN", pin)
    assert started.check() == (0 if ready else 1)
    out = capsys.readouterr().out
    bad = _bad_lines(out)
    if ready:
        assert bad == [] and "BOOTH_PIN ตั้งแล้ว" in out
    else:
        (line,) = bad
        assert "BOOTH_PIN" in line
        if pin.strip():
            assert "หลัก" in line                      # what it should be: 4-8 digits
            assert pin.strip() not in out                # and never what it is


def test_the_launcher_tells_staff_how_to_leave_full_screen():
    text = (ROOT / "start-scan-booth.cmd").read_text(encoding="utf-8")
    assert "Alt+F4" in text
    assert "press F11 for full screen" not in text
