"""The scan booth on its real panel (owner 27 Nov 2026, seven photos of the booth: "ปรับ uxui ให้ตรงกับจอ 16:9 ปรับให้มัน
ใหญ่และไม่แย่เหมือนในรูป แล้วปรับกล้องด้วยได้ไหมตอนนี้กล่องต้องปรับไปอีก 90 องศา").

* The camera is mounted a quarter turn off. BOOTH_CAMERA_ROTATE / the staff panel's button say how far, clockwise,
  its picture is turned so people stand upright; the page applies that one number to the circle's preview (turned,
  then mirrored), to every frame it sends to be judged and to the souvenir photo (turned, not mirrored). Proved
  here in a real Chromium whose fake camera plays a picture turned the way a mounted camera would give it.
* The panel draws everything small (a 4K portrait panel at Windows' 100%): booth_app opens the window at a device
  scale factor that draws the 1080-px-wide design on any panel (`screen_scale`), and the page tells the booth
  program what it really sees.

Nothing here is anybody at the event: the faces are insightface's own sample photo (t1.jpg, shipped in its
package), the patterns are flat colours."""
from __future__ import annotations

import base64
import importlib.util
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from app import booth as booth_module, booth_photos, enrollment, face_scan
from app.booth import Booth
from app.config import settings
from tests.test_booth import FakeLink, policy  # noqa: F401 -- `policy`: the fixture
from tests.test_booth_screen import app, started  # noqa: F401 -- booth_app with a fake Chrome; main() stood up
from tests.test_booth_screen import _archive_ready

ROOT = Path(__file__).resolve().parent.parent
THEME = ROOT / "client" / "assets" / "booth-theme"
BASE = "http://127.0.0.1:18785/"            # never answered by a socket: every request is routed below


def _app():
    spec = importlib.util.spec_from_file_location("booth_app_rotation_test", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _page_html() -> str:
    return (ROOT / "client" / "booth.html").read_text(encoding="utf-8")


# ---- the setting ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,want", [(0, 0), (90, 90), ("180", 180), (" 270 ", 270), ("-90", 270), ("90°", 90),
                                      (450, 90), (90.0, 90), (45, None), ("", None), ("ninety", None), (True, None),
                                      (None, None), ([90], None), ("9" * 9, None)])
def test_only_quarter_turns_are_a_setting(raw, want):
    assert booth_module.camera_turn(raw) == want


@pytest.fixture
def store(monkeypatch, tmp_path, policy):  # noqa: F811
    """A booth in a temp folder; what Booth points the process at, put back afterwards."""
    monkeypatch.setattr(enrollment, "ENROLLED", enrollment.ENROLLED)
    monkeypatch.setattr(settings, "face_gallery", settings.face_gallery)
    monkeypatch.setattr(settings, "face_consent_days", settings.face_consent_days)
    monkeypatch.setattr(settings, "face_threshold", settings.face_threshold)
    monkeypatch.setattr(settings, "face_scan_pin", "4321")
    monkeypatch.setattr(settings, "face_scan_enabled", True)
    monkeypatch.setattr(booth_photos, "_folder", booth_photos._folder)
    monkeypatch.delenv("BOOTH_CAMERA_ROTATE", raising=False)
    face_scan.reset()
    return tmp_path


def build(store: Path, camera_file=None, link=None) -> Booth:
    until = datetime.now(timezone.utc).astimezone() + timedelta(days=3)
    return Booth(store / "booth", until=until, link=link or FakeLink(), camera_file=camera_file)


def test_the_turn_starts_at_zero_and_changes_nothing_unless_set(store):
    b = build(store)
    s = b.status()
    assert s["camera_rotate"] == 0 and s["camera_rotate_from"] == "default"


def test_the_env_setting_is_where_it_starts_and_the_staffs_saved_turn_wins(store, monkeypatch):
    kept = store / "screen" / "booth-camera.json"
    monkeypatch.setenv("BOOTH_CAMERA_ROTATE", "90")
    b = build(store, kept)
    assert (b.camera_rotate, b.camera_rotate_from) == (90, "env")
    # Staff turn it on the booth: applied at once, kept on this machine.
    r = b.set_camera_turn(180)
    assert r == {"ok": True, "rotate": 180, "saved": True}
    assert json.loads(kept.read_text(encoding="utf-8"))["rotate"] == 180
    assert b.status()["camera_rotate"] == 180 and b.status()["camera_rotate_from"] == "saved"
    # The next start (the program closed and opened again) uses it, over .env.
    again = build(store, kept)
    assert (again.camera_rotate, again.camera_rotate_from) == (180, "saved")
    # A setting that is not a quarter turn is refused and changes nothing.
    r = again.set_camera_turn(45)
    assert r["ok"] is False and again.camera_rotate == 180
    assert json.loads(kept.read_text(encoding="utf-8"))["rotate"] == 180


@pytest.mark.parametrize("content", ["{not json", json.dumps({"rotate": 45}), json.dumps([90]), ""])
def test_a_saved_turn_that_cannot_be_read_falls_back_to_the_env(store, monkeypatch, content):
    kept = store / "booth-camera.json"
    kept.write_text(content, encoding="utf-8")
    monkeypatch.setenv("BOOTH_CAMERA_ROTATE", "270")
    b = build(store, kept)
    assert (b.camera_rotate, b.camera_rotate_from) == (270, "env")


def test_a_bad_env_setting_is_no_turn(store, monkeypatch):
    monkeypatch.setenv("BOOTH_CAMERA_ROTATE", "sideways")
    assert build(store).camera_rotate == 0


def test_a_turn_that_cannot_be_kept_is_still_applied_and_said(store):
    no_file = build(store)                                       # no camera_file: memory only
    assert no_file.set_camera_turn(90) == {"ok": True, "rotate": 90, "saved": False}
    blocked = store / "a-file"
    blocked.write_text("x", encoding="utf-8")                    # its "folder" is a file: the write fails
    b = build(store, blocked / "booth-camera.json")
    r = b.set_camera_turn(270)
    assert r["ok"] is True and r["saved"] is False and "บันทึก" in r["reason"] and b.camera_rotate == 270


class _Req:
    """booth_app's Handler with no socket: what it would send."""

    def __init__(self, mod, path, doc, origin="http://127.0.0.1:8771"):
        import io

        body = json.dumps(doc).encode("utf-8")
        h = mod.Handler.__new__(mod.Handler)
        h.headers = {"Host": "127.0.0.1:8771", "Content-Length": str(len(body))}
        if origin:
            h.headers["Origin"] = origin
        h.rfile, h.wfile, h.path = io.BytesIO(body), io.BytesIO(), path
        self.sent = []
        h._send = lambda payload, content_type="application/json", status=200: self.sent.append((status, payload))
        h.send_error = lambda code, *a: self.sent.append((code, None))
        mod.Handler.do_POST(h)

    def json(self):
        return self.sent[0][1]


def test_the_staff_button_turns_it_through_the_booth_program_and_keeps_it(store, monkeypatch, capsys):
    mod = _app()
    monkeypatch.setattr(mod, "SCREEN_PROFILE", store / "booth-screen")
    b = build(store, mod.camera_file())
    monkeypatch.setattr(mod, "BOOTH", b)
    r = _Req(mod, "/camera/rotate", {"rotate": 90, "pin": "4321", "lang": "en"}).json()
    assert r == {"ok": True, "rotate": 90, "saved": True}
    assert booth_module.load_camera_turn(mod.camera_file()) == 90
    assert "หมุนภาพกล้องเป็น 90°" in capsys.readouterr().out
    assert _Req(mod, "/camera/rotate", {"rotate": "sideways", "pin": "4321"}).json()["ok"] is False
    # Another site's page cannot turn the booth's camera.
    assert _Req(mod, "/camera/rotate", {"rotate": 180, "pin": "4321"}, origin="https://evil.example").sent == [(403, None)]
    assert b.camera_rotate == 90
    # The kept turn lives beside the kiosk profile: the folder an update keeps, and out of git.
    assert mod.camera_file().parent == mod.SCREEN_PROFILE
    assert _app().camera_file() == ROOT / "data" / "booth-screen" / "booth-camera.json"


# ---- staff only (review 27 Nov) -------------------------------------------------------------------------------------
# The staff panel opens for anybody who taps "ทีมงาน", and the turn is kept on this machine over .env: a guest who
# played with the button turned every later guest's picture sideways -- a scan that never passes "Look straight"
# (test_a_camera_hung_turned_without_the_setting_never_gets_past_look_straight) -- and it survived a restart.

def test_turning_the_camera_at_the_screen_needs_the_staff_pin(store, monkeypatch, capsys):
    mod = _app()
    monkeypatch.setattr(mod, "SCREEN_PROFILE", store / "booth-screen")
    b = build(store, mod.camera_file())
    monkeypatch.setattr(mod, "BOOTH", b)
    try:
        # PIN_TRIES - 1 of them: the next wrong one would be the lockout (its own test below).
        for body in ({"rotate": 90}, {"rotate": 90, "pin": ""}, {"rotate": 90, "pin": "0000"},
                     {"rotate": 90, "pin": 4321}):
            r = _Req(mod, "/camera/rotate", dict(body, lang="en"))
            (status, reply), = r.sent
            assert status == 403 and reply["ok"] is False and "PIN" in reply["reason"], body
        # Nothing turned, nothing kept, nothing said at the terminal.
        assert b.camera_rotate == 0 and b.status()["camera_rotate_from"] == "default"
        assert not mod.camera_file().exists()
        assert "หมุนภาพกล้องเป็น" not in capsys.readouterr().out
        # The right PIN (the staff's, typed on the booth's pad): turned and kept.
        r = _Req(mod, "/camera/rotate", {"rotate": 90, "pin": " 4321 ", "lang": "en"}).json()
        assert r == {"ok": True, "rotate": 90, "saved": True}
        assert booth_module.load_camera_turn(mod.camera_file()) == 90
    finally:
        face_scan.reset()                       # the wrong PINs above are on the module's counter


def test_no_booth_pin_turns_nothing_at_the_screen_and_keeps_nothing(store, monkeypatch):
    """Refused, not "for this run only": a turn held in memory is still every later guest's scan stuck sideways
    until somebody restarts the booth. The .env setting is the way for a booth with no PIN."""
    mod = _app()
    monkeypatch.setattr(mod, "SCREEN_PROFILE", store / "booth-screen")
    monkeypatch.setattr(settings, "face_scan_pin", "")
    b = build(store, mod.camera_file())
    monkeypatch.setattr(mod, "BOOTH", b)
    assert b.status()["pin_set"] is False
    for pin in ("", None, "0000"):                  # "" == "" must not be a way in
        r = _Req(mod, "/camera/rotate", {"rotate": 90, "pin": pin}).json()
        assert r["ok"] is False and r["error"] == "no_pin" and "BOOTH_PIN" in r["reason"]
        assert "BOOTH_CAMERA_ROTATE" in r["reason"]           # what staff do instead
    assert b.camera_rotate == 0 and not mod.camera_file().exists()
    monkeypatch.setattr(settings, "face_scan_pin", "4321")
    assert b.status()["pin_set"] is True
    assert "4321" not in json.dumps(b.status())                # whether there is one, never which


def test_wrong_pins_at_the_turn_and_at_the_withdrawal_add_up_to_one_lockout(store):
    """One guesser at the public screen gets PIN_TRIES guesses, not PIN_TRIES per button."""
    b = build(store)
    try:
        for _ in range(face_scan.PIN_TRIES - 1):
            with pytest.raises(face_scan.ScanError):
                b.staff_turn_camera(90, "0000")
        with pytest.raises(face_scan.ScanError):
            b.revoke("whoever", "0000")                         # the last try, at the other button
        with pytest.raises(face_scan.ScanError) as locked:
            b.staff_turn_camera(90, "4321")                     # the right PIN, too late: not even compared
        assert locked.value.status == 429 and b.camera_rotate == 0
        with pytest.raises(face_scan.ScanError) as locked:
            b.revoke("whoever", "4321")
        assert locked.value.status == 429
    finally:
        face_scan.reset()


# ---- the screen: what booth_app opens it at, and what the page sees -----------------------------------------

@pytest.mark.parametrize("panel,factor", [((2160, 3840), 2.0), ((3840, 2160), 2.0), ((1440, 2560), 1.33),
                                          ((1200, 1920), 1.11), ((1080, 1920), None), ((1920, 1080), None),
                                          ((768, 1366), None), ((4320, 7680), 4.0), ((8640, 15360), 4.0)])
def test_the_window_is_drawn_at_1080_wide_whatever_the_panel(monkeypatch, panel, factor):
    mod = _app()
    monkeypatch.delenv("BOOTH_SCREEN_SCALE", raising=False)
    got = mod.screen_scale(panel)
    assert got["scale"] == factor and got["panel"] == list(panel)
    if factor and factor < mod.SCALE_MAX:
        assert 1080 <= min(panel) / factor < 1090            # never narrower than the width it was checked at
    flags = mod.scale_flags(got)
    assert flags == (["--force-device-scale-factor=%s" % ("%g" % factor)] if factor else [])


@pytest.mark.parametrize("raw,factor,how", [("off", None, "off"), ("1.5", 1.5, "setting"), ("1", None, "setting"),
                                            ("abc", 2.0, "auto"), ("9", 2.0, "auto"), ("0.2", 2.0, "auto")])
def test_the_setting_overrides_the_panel(monkeypatch, raw, factor, how):
    mod = _app()
    monkeypatch.setenv("BOOTH_SCREEN_SCALE", raw)
    got = mod.screen_scale((2160, 3840))
    assert (got["scale"], got["how"]) == (factor, how)
    if how == "auto":
        assert "ใช้ไม่ได้" in got["text"]                    # a setting that is not one is said, not ignored quietly


def test_an_unknown_panel_opens_as_it_always_did(monkeypatch):
    mod = _app()
    monkeypatch.delenv("BOOTH_SCREEN_SCALE", raising=False)
    monkeypatch.setattr(mod, "panel_size", lambda: None)
    got = mod.screen_scale()
    assert got["scale"] is None and got["how"] == "unknown" and mod.scale_flags(got) == []


def test_the_kiosk_window_gets_the_factor_and_a_1080_panel_gets_no_flag(app, monkeypatch):  # noqa: F811
    monkeypatch.delenv("BOOTH_SCREEN_SCALE", raising=False)
    monkeypatch.setattr(app, "panel_size", lambda: (2160, 3840))
    app.open_screen("http://127.0.0.1:8771/")
    cmd = app.ran[-1]
    assert "--force-device-scale-factor=2" in cmd and "--kiosk" in cmd and cmd[-1] == "http://127.0.0.1:8771/"
    monkeypatch.setattr(app, "panel_size", lambda: (1080, 1920))
    app.open_screen("http://127.0.0.1:8771/")
    assert not any(a.startswith("--force-device-scale-factor") for a in app.ran[-1])


def test_panel_size_reads_this_machine_and_leaves_its_thread_as_it_was():
    import sys

    mod = _app()
    if sys.platform != "win32":
        pytest.skip("NOT CHECKED here: reading the panel's real pixels is Windows only (the booth PC is Windows)")
    import ctypes

    user32 = ctypes.windll.user32
    get = user32.GetThreadDpiAwarenessContext
    get.restype = ctypes.c_void_p
    same = user32.AreDpiAwarenessContextsEqual
    same.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    before = get()
    size = mod.panel_size()
    assert size and min(size) > 0
    assert same(before, get())                               # the awareness was this call's only, and given back


def test_check_says_the_panel_the_factor_and_the_cameras_turn(started, monkeypatch, capsys, tmp_path):  # noqa: F811
    from tests.test_booth import StatusLink, _ok_body

    monkeypatch.setenv("BOOTH_PIN", "1234")
    monkeypatch.setenv("BOOTH_CONTROLLER", "x")
    monkeypatch.setenv("BOOTH_CONTACT", "x")
    monkeypatch.delenv("BOOTH_SCREEN_SCALE", raising=False)
    monkeypatch.delenv("BOOTH_CAMERA_ROTATE", raising=False)
    robot = StatusLink(body=_ok_body())
    robot.pin = "0" * 64
    monkeypatch.setattr(started, "_link", lambda: (robot, None))
    monkeypatch.setattr(started, "panel_size", lambda: (2160, 3840))
    _archive_ready(started, monkeypatch)                     # the v3 copy's row (29 Nov) is not this test's
    assert started.check() == 0                              # notes, not failures
    out = capsys.readouterr().out
    assert "2160×3840" in out and "×2" in out and "1080" in out
    assert "ภาพกล้องหมุน 0°" in out
    monkeypatch.setenv("BOOTH_CAMERA_ROTATE", "45")
    assert started.check() == 1                              # a setting that cannot be: a failure, said
    assert "BOOTH_CAMERA_ROTATE=45 ใช้ไม่ได้" in capsys.readouterr().out


def test_the_saved_turn_is_named_over_the_env_in_check(started, monkeypatch, capsys):  # noqa: F811
    from tests.test_booth import StatusLink, _ok_body

    for k, v in (("BOOTH_PIN", "1234"), ("BOOTH_CONTROLLER", "x"), ("BOOTH_CONTACT", "x"), ("BOOTH_CAMERA_ROTATE", "270")):
        monkeypatch.setenv(k, v)
    robot = StatusLink(body=_ok_body())
    robot.pin = "0" * 64
    monkeypatch.setattr(started, "_link", lambda: (robot, None))
    started.camera_file().parent.mkdir(parents=True, exist_ok=True)
    started.camera_file().write_text(json.dumps({"rotate": 90}), encoding="utf-8")
    _archive_ready(started, monkeypatch)                     # the v3 copy's row (29 Nov) is not this test's
    assert started.check() == 0
    out = capsys.readouterr().out
    assert "ภาพกล้องหมุน 90°" in out and "ใช้แทน BOOTH_CAMERA_ROTATE=270" in out


def test_what_the_page_sees_is_numbers_kept_for_status_and_said_once(store, monkeypatch, capsys):
    mod = _app()
    b = build(store)
    monkeypatch.setattr(mod, "BOOTH", b)
    seen = {"inner": [2160, 3840], "dpr": 1, "screen": [2160, 3840]}
    assert _Req(mod, "/screen", seen).json() == {"ok": True}
    line = capsys.readouterr().out
    assert "2160×3840" in line and "กว้างเกินที่ออกแบบ" in line       # too wide for the design: said, with the fix
    assert b.status()["screen"] == {"inner": [2160, 3840], "dpr": 1.0, "screen": [2160, 3840]}
    _Req(mod, "/screen", seen)
    assert capsys.readouterr().out == ""                                   # the same again: not said twice
    _Req(mod, "/screen", {"inner": [1080, 1920], "dpr": 2, "screen": [1080, 1920]})
    line = capsys.readouterr().out
    assert "1080×1920" in line and "กว้างเกิน" not in line
    # Anything but numbers in range is not a report (nothing of it kept or printed).
    for bad in ({"inner": ["<b>", 3]}, {"inner": [1, 2], "dpr": "x"}, {"inner": [0, 5], "dpr": 1}, {"inner": [1e9, 1], "dpr": 1}):
        assert _Req(mod, "/screen", bad).json() == {"ok": False}
    assert _Req(mod, "/screen", []).sent == [(400, None)]                 # not even an object: refused at the door
    assert capsys.readouterr().out == "" and b.status()["screen"]["inner"] == [1080, 1920]


# ---- the page, in a real Chromium with a camera mounted turned ----------------------------------------------------
# The fake camera plays a y4m: what the booth's camera would give when it is mounted so that the setting `turn`
# (clockwise) puts people upright. Patterns: four flat quadrants of the UPRIGHT picture (red top-left, green
# top-right, blue bottom-left, white bottom-right) -- so where each colour lands says how the picture was turned
# and whether it was mirrored.

BGR = {"red": (40, 40, 220), "green": (40, 200, 40), "blue": (220, 60, 40), "white": (235, 235, 235)}
UPRIGHT = (("red", "green"), ("blue", "white"))
MIRRORED = (("green", "red"), ("white", "blue"))
TURN_BACK = {90: cv2.ROTATE_90_COUNTERCLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_CLOCKWISE}


def pattern(w=720, h=1280) -> np.ndarray:
    img = np.zeros((h, w, 3), np.uint8)
    img[:h // 2, :w // 2], img[:h // 2, w // 2:] = BGR["red"], BGR["green"]
    img[h // 2:, :w // 2], img[h // 2:, w // 2:] = BGR["blue"], BGR["white"]
    return img


def mounted(upright: np.ndarray, turn: int) -> np.ndarray:
    """The camera's own picture when it hangs so that turning it `turn` degrees clockwise puts it upright."""
    return upright if not turn else cv2.rotate(upright, TURN_BACK[turn])


def upright_for(turn: int) -> np.ndarray:
    """The upright picture a 1280 x 720 camera gives when it hangs that way: its own picture is always landscape,
    so a quarter turn makes the upright one portrait (720 x 1280)."""
    return pattern(720, 1280) if turn in (90, 270) else pattern(1280, 720)


def write_y4m(path: Path, frames: list[np.ndarray], fps: int = 10) -> Path:
    h, w = frames[0].shape[:2]
    with open(path, "wb") as fh:
        fh.write(b"YUV4MPEG2 W%d H%d F%d:1 Ip A1:1 C420jpeg\n" % (w, h, fps))
        for f in frames:
            fh.write(b"FRAME\n" + cv2.cvtColor(f, cv2.COLOR_BGR2YUV_I420).tobytes())
    return path


def colour(px) -> str:
    return min(BGR, key=lambda k: sum((int(a) - int(b)) ** 2 for a, b in zip(px, BGR[k])))


def quadrants(img: np.ndarray) -> tuple:
    h, w = img.shape[:2]

    def at(fx, fy):
        y, x = int(h * fy), int(w * fx)
        return colour(img[y - 3:y + 4, x - 3:x + 4].reshape(-1, 3).mean(axis=0))

    return ((at(.25, .25), at(.75, .25)), (at(.25, .75), at(.75, .75)))


def decode(data_url: str) -> np.ndarray:
    raw = base64.b64decode(data_url.split(",", 1)[1])
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


@pytest.fixture(scope="module")
def pw():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- the camera's turn on the page is NOT being checked in a browser")
    p = sync_playwright().start()
    yield p
    p.stop()


@pytest.fixture
def camera(pw, tmp_path):
    """camera(frames) -> a headless Chromium whose fake camera plays those frames."""
    made = []

    def launch(frames, fps=10):
        y4m = write_y4m(tmp_path / ("cam%d.y4m" % len(made)), frames, fps)
        try:
            browser = pw.chromium.launch(headless=True, args=[
                "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                "--use-file-for-fake-video-capture=%s" % y4m, "--disable-webgl"])
        except Exception as exc:                                  # noqa: BLE001 -- no Chromium for playwright
            pytest.skip("headless Chromium is not installed (%s) -- the camera's turn is NOT being checked"
                        % str(exc).splitlines()[0])
        made.append(browser)
        return browser

    yield launch
    for b in made:
        b.close()


STAFF_PIN = "4321"


def type_pin(page, pin=STAFF_PIN):
    """On the booth's own PIN pad (the PIN field has the focus: the pad is up)."""
    page.wait_for_function("!document.getElementById('kb').hidden")
    for k in pin:
        page.locator('#kb [data-k="%s"]' % k).tap()


class Page:
    """The booth program as the page sees it, the camera's turn in its /status."""

    def __init__(self, browser, turn=0, size=(1080, 1920), photos=False, pin_set=True):
        self.turn, self.photos, self.posts, self.pin_set = turn, photos, [], pin_set
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=True,
                                       permissions=["camera"])
        # A booth with no sound: no sentence holds a pose (the hold counts from the end of the spoken instruction).
        self.ctx.add_init_script("Object.defineProperty(window, 'speechSynthesis', {value: undefined});")
        self.ctx.route(BASE + "**", self._answer)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(8000)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.look = {"ok": False, "step": "front", "prompt": "Look straight at the camera", "also": {"prompt": "x"},
                     "reason": "", "box": [1, 1, 2, 2], "steps": [], "turned": []}

    def _answer(self, route):
        path = route.request.url[len(BASE) - 1:].split("?")[0].split("#")[0]
        body = {}
        if route.request.method == "POST":
            body = json.loads(route.request.post_data or "{}")
            self.posts.append((path, body))
        if path in ("/", "/index.html"):
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=_page_html())
        if path.startswith("/theme/"):
            # As booth_app serves them: the listed files with their own types; a licensed face this machine does
            # not have (Kantalad is gitignored) is a 404, as on a booth without it.
            kind, file = {".woff2": "font/woff2", ".otf": "font/otf", ".jpg": "image/jpeg", ".js": "text/javascript"}[Path(path).suffix],                 THEME / path[len("/theme/"):]
            if not file.is_file():
                return route.fulfill(status=404, body="")
            return route.fulfill(status=200, content_type=kind, body=file.read_bytes())
        if path == "/voice":
            return route.fulfill(status=404, body="")
        if path.startswith("/frame/"):
            ok, png = cv2.imencode(".png", np.zeros((1350, 1080, 4), np.uint8))
            return route.fulfill(status=200, content_type="image/png", body=png.tobytes())
        if path == "/camera/rotate":
            # As Booth.staff_turn_camera answers: no BOOTH_PIN = refused before any compare; a wrong PIN = 403.
            if not self.pin_set:
                return route.fulfill(json={"ok": False, "error": "no_pin", "rotate": self.turn,
                                           "reason": "ยังไม่ได้ตั้ง BOOTH_PIN — หมุนภาพกล้องบนจอไม่ได้"})
            if body.get("pin") != STAFF_PIN:
                return route.fulfill(status=403, json={"ok": False, "reason": "รหัส PIN ไม่ถูกต้อง"})
            self.turn = booth_module.camera_turn(body.get("rotate"))
            return route.fulfill(json={"ok": True, "rotate": self.turn, "saved": True})
        if path == "/photo/preview":
            return route.fulfill(json={"ok": True, "frame": body.get("frame"), "image": body.get("image")})
        replies = {
            "/status": {"pending": 0, "robot": "ok", "return_url": None, "camera": None, "late_refused": 0,
                        "photos": self.photos, "camera_rotate": self.turn, "camera_rotate_from": "env",
                        "pin_set": self.pin_set},
            "/start": {"ok": True, "consent_text": "Notice."},
            "/consent": dict(self.look, ok=True),
            "/look": self.look,
            "/capture": {"ok": False},
            "/save": {"ok": True, "robot": "accepted", "photo": self.photos},
            "/frames": {"ok": True, "on": True, "frames": [{"id": "t", "label_en": "Test", "label_th": "ทดสอบ",
                                                            "window": [60, 60, 960, 1000], "size": [1080, 1350]}]},
        }
        return route.fulfill(json=replies.get(path, {"ok": True}))

    def to_scan(self):
        p = self.page
        p.goto(BASE)
        p.locator("#begin").tap()
        p.locator("#yes").tap()
        p.locator("#scanGo").tap()
        p.locator("#sScan.on").wait_for()
        p.wait_for_function("document.getElementById('video').videoWidth > 0")
        return p

    def frames(self, path="/look"):
        return [b for p, b in self.posts if p == path]

    def shot(self, sel) -> np.ndarray:
        return cv2.imdecode(np.frombuffer(self.page.locator(sel).screenshot(), np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_circle_shows_the_turned_camera_upright_as_a_mirror_and_sends_it_upright(camera, turn):
    browser = camera([mounted(upright_for(turn), turn)] * 3)
    s = Page(browser, turn)
    try:
        p = s.to_scan()
        assert p.evaluate("[video.videoWidth, video.videoHeight]") == [1280, 720]      # the camera's own picture
        p.wait_for_function("document.documentElement.getAttribute('data-cam-rot') === %s" % json.dumps(str(turn)))
        p.wait_for_timeout(600)
        # What the guest sees: upright, and mirrored like a mirror (their right is the screen's right).
        assert quadrants(s.shot("#stage")) == MIRRORED
        # What the booth program judges: upright, NOT mirrored, at the upright picture's own width.
        deadline = time.time() + 5
        while len(s.frames()) < 2 and time.time() < deadline:
            p.wait_for_timeout(100)
        body = s.frames()[-1]
        frame = decode(body["image"])
        assert quadrants(frame) == UPRIGHT
        side = turn in (90, 270)
        assert frame.shape[:2] == ((1138, 640) if side else (360, 640))
        assert body["fullWidth"] == (720 if side else 1280)
        assert not s.errors, s.errors
    finally:
        s.ctx.close()


def test_without_the_setting_a_turned_camera_is_judged_sideways(camera):
    """The photo of the real booth (24131): the camera mounted a quarter off and nothing turning it back."""
    browser = camera([mounted(upright_for(90), 90)] * 3)
    s = Page(browser, 0)
    try:
        p = s.to_scan()
        p.wait_for_timeout(800)
        frame = decode(s.frames()[-1]["image"])
        assert frame.shape[1] > frame.shape[0]                      # a lying-down picture, as the camera gives it
        assert quadrants(frame) != UPRIGHT
        assert s.frames()[-1]["fullWidth"] == 1280
    finally:
        s.ctx.close()


def test_staff_turn_it_live_from_their_panel_and_see_it(camera):
    browser = camera([mounted(pattern(), 90)])
    s = Page(browser, 0)
    try:
        p = s.to_scan()
        p.locator("#staffBtn").tap()
        p.locator("#staff.on").wait_for()
        # The panel's own check shows the camera too (the scan's stream), as guests will see it.
        p.wait_for_function("document.getElementById('svideo').videoWidth > 0")
        assert "0°" in p.locator("#camTurn").inner_text()
        assert p.locator("#rotate").bounding_box()["height"] >= 48
        # Staff only: the PIN on the booth's own pad, then the button (the pad still up).
        p.locator("#pin").tap()
        type_pin(p)
        p.locator("#rotate").tap()
        p.wait_for_function("document.documentElement.getAttribute('data-cam-rot') === '90'")
        assert ("/camera/rotate", {"lang": "en", "rotate": 90, "pin": STAFF_PIN}) in s.posts
        assert "90°" in p.locator("#camTurn").inner_text()
        p.wait_for_timeout(700)
        assert quadrants(s.shot("#camPeek")) == MIRRORED
        n = len(s.frames())
        p.wait_for_timeout(700)
        assert len(s.frames()) > n and quadrants(decode(s.frames()[-1]["image"])) == UPRIGHT   # live, next frame
        # A quarter at a time, all the way round: one tap each, the PIN held for them (not typed three more times).
        for want in (180, 270, 0):
            p.locator("#rotate").tap()
            p.wait_for_function("document.documentElement.getAttribute('data-cam-rot') === %s" % json.dumps(str(want)))
        assert not s.errors, s.errors
    finally:
        s.ctx.close()


def _turns(s):
    return [b for path, b in s.posts if path == "/camera/rotate"]


def _rot(p):
    return p.evaluate("document.documentElement.getAttribute('data-cam-rot')")


def test_the_turn_asks_for_the_staff_pin_on_the_booths_own_pad(camera):
    """Review 27 Nov: the panel opens for anybody, and the turn sticks for every guest after. The button sends
    nothing without the PIN -- an empty guess would count toward the lockout the withdrawal shares -- and brings
    the booth's PIN pad up instead; the field is emptied once used; a refused PIN is not held for another tap;
    closing the panel lets go of a PIN held for the next quarter."""
    browser = camera([pattern()])
    s = Page(browser, 0)
    try:
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(300)
        p.locator("#staffBtn").tap()
        p.locator("#staff.on").wait_for()
        p.locator("#rotate").tap()
        p.wait_for_function("!document.getElementById('kb').hidden")
        assert _turns(s) == [] and _rot(p) == "0"
        assert p.evaluate("document.activeElement.id") == "pin"                  # the PIN field, its pad up
        assert p.locator('#kb [data-k="q"]').count() == 0 and p.locator('#kb [data-k="0"]').count() == 1
        assert "PIN" in p.locator("#staffSay").inner_text()
        # A wrong PIN: sent, refused, said, not held.
        type_pin(p, "0000")
        p.locator("#rotate").tap()
        p.wait_for_function("document.getElementById('staffSay').textContent.includes('ไม่ถูกต้อง')")
        assert _turns(s) == [{"lang": "en", "rotate": 90, "pin": "0000"}]
        assert _rot(p) == "0" and p.input_value("#pin") == ""
        p.locator("#rotate").tap()                                                # no second try with it
        p.wait_for_function("!document.getElementById('kb').hidden")
        assert len(_turns(s)) == 1
        # The right PIN: turned; the field empty at once (it shows no PIN to the next pair of eyes).
        type_pin(p)
        p.locator("#rotate").tap()
        p.wait_for_function("document.documentElement.getAttribute('data-cam-rot') === '90'")
        assert _turns(s)[-1] == {"lang": "en", "rotate": 90, "pin": STAFF_PIN}
        assert p.input_value("#pin") == ""
        p.locator("#rotate").tap()                                                # the next quarter: one tap
        p.wait_for_function("document.documentElement.getAttribute('data-cam-rot') === '180'")
        # Closed and opened again (the next person to tap "ทีมงาน"): the PIN is not held for them.
        p.locator("#pin").tap()
        type_pin(p, "43")                                                         # half typed, then walked off
        p.locator('#kb [data-k="done"]').tap()          # the corner hides while the keyboard is up
        p.wait_for_function("document.getElementById('kb').hidden")
        p.locator("#staffBtn").tap()
        p.wait_for_function("!document.getElementById('staff').classList.contains('on')")
        p.locator("#staffBtn").tap()
        p.locator("#staff.on").wait_for()
        assert p.input_value("#pin") == ""
        n = len(_turns(s))
        p.locator("#rotate").tap()
        p.wait_for_function("!document.getElementById('kb').hidden")
        assert len(_turns(s)) == n and _rot(p) == "180"
        assert not s.errors, s.errors
    finally:
        s.ctx.close()


def test_with_no_booth_pin_the_panel_says_so_and_sends_nothing(camera):
    browser = camera([pattern()])
    s = Page(browser, 0, pin_set=False)
    try:
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(400)
        p.locator("#staffBtn").tap()
        p.locator("#staff.on").wait_for()
        assert "BOOTH_PIN" in p.locator("#camTurn").inner_text()
        p.locator("#rotate").tap()
        p.wait_for_timeout(200)
        assert _turns(s) == [] and _rot(p) == "0"
        say = p.locator("#staffSay").inner_text()
        assert "BOOTH_PIN" in say and "BOOTH_CAMERA_ROTATE" in say
        # The live check of the camera is still there: it needs no PIN and sends nothing.
        p.wait_for_function("document.getElementById('svideo').videoWidth > 0")
        assert not s.errors, s.errors
    finally:
        s.ctx.close()


def test_the_staff_check_opens_its_own_camera_on_the_first_screen_and_lets_it_go(camera):
    browser = camera([mounted(pattern(), 270)])
    s = Page(browser, 270)
    try:
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(300)
        p.locator("#staffBtn").tap()
        p.wait_for_function("document.getElementById('svideo').videoWidth > 0")
        p.wait_for_timeout(400)
        assert quadrants(s.shot("#camPeek")) == MIRRORED
        assert p.evaluate("document.getElementById('video').srcObject") is None     # not the scan's camera
        assert s.frames() == []                                                    # nothing is sent from it
        p.locator("#staffBtn").tap()
        p.wait_for_function("document.getElementById('svideo').srcObject === null")
        assert not s.errors, s.errors
    finally:
        s.ctx.close()


def _covered(img: np.ndarray) -> bool:
    """The camera reaches every edge of the window: no black strip left by a turned box that does not fit it."""
    h, w = img.shape[:2]
    return all(float(img[y - 2:y + 3, x - 2:x + 3].mean()) > 40
               for x, y in ((w // 2, 3), (w // 2, h - 4), (3, h // 2), (w - 4, h // 2)))


def _split_row(img: np.ndarray) -> float:
    """Where, down the left half, the top colour gives way to the bottom one (a fraction of the height)."""
    h, w = img.shape[:2]
    col = [colour(img[y, w // 4]) for y in range(h)]
    top = col[h // 10]
    return next(y for y in range(h // 10, h) if col[y] != top) / h


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_photo_is_taken_upright_and_its_preview_crops_where_the_kept_photo_does(camera, turn):
    up = upright_for(turn)
    browser = camera([mounted(up, turn)] * 3)
    s = Page(browser, turn, photos=True)
    try:
        p = s.page
        s.look = {"ok": True, "step": None, "box": None, "steps": []}          # every pose in: straight to the name
        p.goto(BASE)
        p.locator("#begin").tap()
        p.locator("#yes").tap()
        p.locator("#scanGo").tap()
        p.locator("#sName.on").wait_for()
        p.fill("#name", "ab")
        p.locator("#save").tap()
        p.locator("#sPhotoAsk.on").wait_for()
        p.locator("#photoGo").tap()
        p.locator("#sPhoto.on").wait_for()
        p.wait_for_function("document.getElementById('pvideo').videoWidth > 0")
        p.wait_for_timeout(500)
        live = s.shot("#pwin")
        assert quadrants(live) == MIRRORED                                     # upright and mirrored, as they pose
        assert _covered(live)                                                  # the whole window, whichever way
        # booth_photos.compose crops the upright photo to the window (960 x 1000) at 45% from the top: the live
        # preview crops the same rows, whichever way the camera hangs (a portrait upright 720 x 1280: rows
        # 238.5..988.5, so the colours change 53.5% down; a landscape one is cropped at the sides only: 50%).
        H, W = up.shape[:2]
        crop_h = min(H, W * 1000 / 960)
        top = 0.45 * (H - crop_h)
        want = (H / 2 - top) / crop_h
        assert abs(_split_row(live) - want) < 0.015, (_split_row(live), want)
        p.locator("#shoot").tap()
        p.locator("#sPhotoResult.on").wait_for(timeout=10000)
        (sent,) = s.frames("/photo/preview")
        photo = decode(sent["image"])
        assert quadrants(photo) == UPRIGHT                                     # kept as others see them: not mirrored
        assert (photo.shape[0] > photo.shape[1]) == (turn in (90, 270))        # the upright picture's own shape
        assert not s.errors, s.errors
    finally:
        s.ctx.close()


def test_the_page_tells_the_booth_what_it_sees(camera):
    browser = camera([pattern()])
    s = Page(browser, 0, size=(1080, 1920))
    try:
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(600)
        (seen,) = s.frames("/screen")
        assert seen["inner"] == [1080, 1920] and seen["dpr"] == 1 and len(seen["screen"]) == 2
        p.locator("#staffBtn").tap()
        assert "1080×1920" in p.locator("#staffScreen").inner_text()
        assert p.locator("#staffScreen").get_attribute("class") == ""
    finally:
        s.ctx.close()
    s = Page(browser, 0, size=(2160, 3840))                                    # a 4K panel at Windows' 100%
    try:
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(600)
        assert s.frames("/screen")[0]["inner"] == [2160, 3840]
        p.locator("#staffBtn").tap()
        assert "กว้างเกินที่ออกแบบ" in p.locator("#staffScreen").inner_text()
        assert p.locator("#staffScreen").get_attribute("class") == "bad"
    finally:
        s.ctx.close()


# ---- end to end: the real booth program and the real face model ---------------------------------------------------
# insightface's own sample photo (t1.jpg): a frontal face and a turned one (yaw -0.04 and -0.43 measured 27 Nov),
# the turned one mirrored for the other side, each on its own grey so the booth program's record says which
# was judged. The fake camera hangs as the booth's does; the setting is what makes it scan.

T1_FRONT, T1_TURNED = (268, 145, 372, 267), (903, 62, 1013, 205)
GREYS = {"front": 96, "right": 60, "left": 150}        # the guest's own right = the turned face as photographed


def _t1() -> Path | None:
    try:
        import insightface
    except Exception:                                   # noqa: BLE001
        return None
    path = Path(insightface.__file__).parent / "data" / "images" / "t1.jpg"
    return path if path.is_file() else None


def _portrait(img, box, grey, mirror=False, size=(540, 960), face_w=210):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    crop = img[max(0, y0 - int(h * .4)):y1 + int(h * .4), max(0, x0 - int(w * .4)):x1 + int(w * .4)]
    if mirror:
        crop = cv2.flip(crop, 1)
    crop = cv2.resize(crop, None, fx=face_w / w, fy=face_w / w, interpolation=cv2.INTER_CUBIC)
    frame = np.full((size[1], size[0], 3), grey, np.uint8)
    ch, cw = crop.shape[:2]
    top, left = int(size[1] * 0.36) - ch // 2, (size[0] - cw) // 2
    frame[top:top + ch, left:left + cw] = crop
    return frame


def _which(frame) -> str | None:
    g = float(frame[2:8, 2:8].mean())
    return min(GREYS, key=lambda k: abs(GREYS[k] - g))


@pytest.fixture
def real_booth(store, monkeypatch):
    from app import faces

    if not faces.available() or _t1() is None:
        pytest.skip("NOT CHECKED: the turned camera against the real face model -- needs data/faces/models "
                    "(gitignored) and insightface's sample photo t1.jpg")
    mod = _app()
    from http.server import ThreadingHTTPServer

    servers = []

    def start(turn):
        b = build(store)
        b.set_camera_turn(turn) if turn else None
        judged = []
        real = b.look

        def look(image, full_width=None):
            reply = real(image, full_width)
            frame = enrollment.decode_data_url(image)
            if frame is not None:
                judged.append((_which(frame), reply.get("box") is not None, reply.get("yaw"), bool(reply.get("ok"))))
            return reply

        b.look = look
        monkeypatch.setattr(mod, "BOOTH", b)

        class Quiet(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass                                    # a page closed mid-request at the end of a test

        httpd = Quiet(("127.0.0.1", 0), mod.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return b, judged, "http://127.0.0.1:%d/" % httpd.server_address[1]

    yield start
    for h in servers:
        h.shutdown()
        h.server_close()


def _face_video(turn) -> list[np.ndarray]:
    img = cv2.imread(str(_t1()))
    seq = ([_portrait(img, T1_FRONT, GREYS["front"])] * 8 + [_portrait(img, T1_TURNED, GREYS["right"])] * 8
           + [_portrait(img, T1_TURNED, GREYS["left"], mirror=True)] * 8)
    return [mounted(f, turn) for f in seq]


def _arcs(page) -> dict:
    return page.evaluate("""() => { const out = {};
      document.querySelectorAll('#ticks line').forEach(l => { const k = l.getAttribute('data-arc');
        (out[k] = out[k] || new Set()).add(l.getAttribute('class') || ''); });
      for (const k in out) out[k] = [...out[k]].sort(); return out; }""")


def _scan(browser, url):
    ctx = browser.new_context(viewport={"width": 1080, "height": 1920}, has_touch=True, permissions=["camera"])
    ctx.add_init_script("Object.defineProperty(window, 'speechSynthesis', {value: undefined});")
    page = ctx.new_page()
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.locator("#begin").tap()
    page.locator("#yes").tap()
    page.locator("#scanGo").tap()
    page.locator("#sScan.on").wait_for()
    return ctx, page, errors


@pytest.mark.allow_face_models
@pytest.mark.parametrize("turn", [0, 90, 270])
def test_a_camera_hung_turned_scans_like_an_upright_one_once_the_turn_is_set(camera, real_booth, turn):
    b, judged, url = real_booth(turn)
    browser = camera(_face_video(turn), fps=4)
    ctx, page, errors = _scan(browser, url)
    try:
        # Front, then both sides, as the booth program records them (the screen fills an arc while a pose is held,
        # so the screen alone would say "taken" a moment early).
        deadline = time.time() + 60
        while time.time() < deadline and booth_module._turned(b._scan) != [-1, 1]:
            page.wait_for_timeout(250)
        assert booth_module._turned(b._scan) == [-1, 1], judged
        # The guest's right fills the screen's right (a mirror), the left the left.
        page.wait_for_function("""() => { const lit = k => [...document.querySelectorAll('#ticks line[data-arc=' + k + ']')]
                                      .every(l => l.getAttribute('class') === 'lit');
                                    return lit('top') && lit('right') && lit('left'); }""")
        steps = {s["key"]: s["done"] for s in b._scan.state()["steps"]}
        assert steps["front"] and steps["side_a"] and steps["side_b"]
        # The booth program judged upright faces: the frontal one straight, the turned ones each its own way --
        # exactly as from an upright camera (turn 0).
        seen = [j for j in judged if j[1]]
        assert {j[0] for j in seen} == {"front", "right", "left"}, judged
        for which, _box, yaw, _ok in seen:
            if which == "front":
                assert abs(yaw) <= enrollment.POSE_FRONTAL, (which, yaw)
            else:
                assert (yaw < -enrollment.POSE_TURNED) if which == "right" else (yaw > enrollment.POSE_TURNED), (which, yaw)
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.allow_face_models
def test_a_camera_hung_turned_without_the_setting_never_gets_past_look_straight(camera, real_booth):
    """The real booth before the setting (photo 24131): the circle shows the room on its side and the scan stays
    on "Look straight at the camera". Measured: the detector still finds the face lying down, but its pose is
    nonsense (|yaw| 0.6-1.4 for a frontal face), so the front pose is never taken."""
    b, judged, url = real_booth(0)
    browser = camera(_face_video(90), fps=4)
    ctx, page, errors = _scan(browser, url)
    try:
        page.wait_for_timeout(9000)                    # the whole video, front and both sides, more than once
        assert len(judged) >= 10, judged               # it was looking all along
        assert not any(ok for *_x, ok in judged), judged
        steps = {s["key"]: s["done"] for s in b._scan.state()["steps"]}
        assert not any(steps.values()) and booth_module._turned(b._scan) == []
        assert set(_arcs(page)["top"]) == {"next"}     # still on the first arc
        assert not errors, errors
    finally:
        ctx.close()


# ---- legibility on a glossy panel -----------------------------------------------------------------------------------

def test_no_light_body_type_and_a_quiet_sky_in_the_source():
    import re

    page = _page_html()
    css = page.split("<style>", 1)[1].split("</style>", 1)[0]
    rules = re.sub(r"@font-face\s*\{[^}]*\}", "", css)
    assert not re.search(r"font-weight:\s*(100|200|300)\b", rules), "light weights on a glossy panel"
    # The sky: still (no animation on it) and dim -- an eighth of the kiosk's brightness, blurred.
    neb = re.search(r"\.scene__neb \{[^}]*\}", css).group(0)
    assert float(re.search(r"opacity:([\d.]+)", neb).group(1)) <= 0.12 and "animation" not in neb
    assert "blur(" in re.search(r"\.scene__neb img \{[^}]*\}", css).group(0)


def test_every_line_a_guest_reads_is_big_heavy_and_on_solid_ground(camera):
    """On every guest screen at 1080 x 1920: no visible text under 18 px or weight 400, the reading copy (the notice,
    leads, tips, the instruction) at 28 px or more, and every line on something solid -- never the stars."""
    browser = camera([pattern()])
    s = Page(browser, 0)
    try:
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(400)
        check = """() => {
          const solid = el => { for (let e = el; e && e !== document.body; e = e.parentElement) {
              const cs = getComputedStyle(e);
              if (cs.backgroundImage !== 'none') return true;
              const m = cs.backgroundColor.match(/rgba?\\(([^)]+)\\)/); if (!m) continue;
              const a = m[1].split(',').map(Number); if (a.length < 4 || a[3] >= 0.99) return true; }
            return false; };
          const bad = [];
          const scope = [document.querySelector('.screen.on'), document.getElementById('top'), document.getElementById('corner')];
          scope.forEach(root => root.querySelectorAll('*').forEach(el => {
            const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
            if (!own || !el.getClientRects().length) return;
            const cs = getComputedStyle(el);
            if (cs.visibility === 'hidden' || +cs.opacity === 0) return;
            const size = parseFloat(cs.fontSize), weight = +cs.fontWeight;
            if (size < 18 || weight < 400 || !solid(el)) bad.push([el.id || el.className || el.tagName, el.textContent.trim().slice(0, 30), size, weight, solid(el)]);
          }));
          return bad; }"""
        reading = {"sWelcome": ["#sWelcome .lead .l1"], "sNotice": ["#noticeText"], "sTips": [".tips li .l1"],
                   "sScan": ["#prompt .l1"]}
        for screen, go in (("sWelcome", None), ("sNotice", "#begin"), ("sTips", "#yes"), ("sScan", "#scanGo")):
            if go:
                p.locator(go).tap()
                p.locator("#%s.on" % screen).wait_for()
                p.wait_for_timeout(700)
            assert p.evaluate(check) == [], screen
            for sel in reading[screen]:
                assert float(p.evaluate("s => getComputedStyle(document.querySelector(s)).fontSize", sel)[:-2]) >= 28, sel
        # The notice uses nearly the whole width now (photo 24129: a narrow tall column).
        p.locator("#stopScan").tap()
        p.locator("#begin").tap()
        p.locator("#sNotice.on").wait_for()
        assert p.locator("#noticeWrap").bounding_box()["width"] >= 0.9 * 1080
    finally:
        s.ctx.close()
