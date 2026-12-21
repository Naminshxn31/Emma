"""The scan's camera dropping mid-scan (28 Nov 2026, the booth PC: the camera "ติดๆดับๆ" -- goes on and off).

The page opened the camera once per scan and never looked at it again: a USB webcam that went away left a black or
frozen circle and the guest got only a stall card. Now client/booth.html watches the track it holds (watchCamera):

* `ended`, or `mute` held longer than 2 s, while the scan is on = the camera is opened again by itself, and the scan
  goes on; a mute that ends sooner is a blip and nothing is done;
* opening it again keeps failing = the camera card, with the browser's reason (test_booth_camera_error.py);
* an event from a camera the page already let go (the guest cancelled, or left while it waited to try again) opens
  nothing;
* every event is told to the booth program (POST /camera/event: what, the error name, how long -- nothing else), which
  prints one line per event in its window and counts the day's drops in /status.

In a real Chromium (fake camera); a drop is the track's own event, dispatched on the track the page holds.
"""
from __future__ import annotations

import importlib.util
import io
import json
import re
import time
from pathlib import Path

import pytest

from tests.test_booth_keyboard import chromium  # noqa: F401 -- the module-scoped browser fixture
from tests.test_booth_page import Stub

ROOT = Path(__file__).resolve().parent.parent

#: Every stream the page is given is kept on window, the next `__fail` opens are refused (NotReadableError), and
#: `__slow` ms is how long the camera takes to open.
KEEP_STREAMS = """(() => { const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  window.__streams = []; window.__asked = 0; window.__fail = 0;
  navigator.mediaDevices.getUserMedia = async (c) => { window.__asked++;
    if (window.__fail > 0) { window.__fail--; throw new DOMException('busy', 'NotReadableError'); }
    if (window.__slow) await new Promise(r => setTimeout(r, window.__slow));
    const s = await real(c); window.__streams.push(s); return s; }; })();"""


@pytest.fixture
def make(chromium):  # noqa: F811
    made = []

    def build():
        s = Stub(chromium)
        s.ctx.add_init_script(KEEP_STREAMS)
        made.append(s)
        return s

    yield build
    for s in made:
        assert not s.errors, s.errors
        s.ctx.close()


def _until(p, check, ms=6000):
    """Wait for something the booth program's side sees (its routes are answered while the page waits)."""
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        if check():
            return True
        p.wait_for_timeout(50)
    return check()


def _events(s):
    return [(b.get("event"), b.get("name"), b.get("ms")) for path, b in s.posts if path == "/camera/event"]


def _fire(p, what, which=-1):
    """The track's own event, on the stream the page holds (the last one it was given, unless `which`)."""
    p.evaluate("""([w, i]) => { const all = window.__streams, s = all[i < 0 ? all.length + i : i];
      s.getVideoTracks()[0].dispatchEvent(new Event(w)); }""", [what, which])


def _live(p):
    """How many of the streams the page was given still have a live camera track."""
    return p.evaluate("window.__streams.filter(s => s.getVideoTracks()[0].readyState === 'live').length")


def _scanning(s):
    p = s.to_scan()
    assert _until(p, lambda: s.looks() > 0)
    return p


def test_a_camera_that_goes_away_mid_scan_is_opened_again_and_the_scan_goes_on(make):
    s = make()
    p = _scanning(s)
    assert p.evaluate("window.__streams.length") == 1
    _fire(p, "ended")
    assert _until(p, lambda: "reopened" in [e for e, _, _ in _events(s)])
    assert p.evaluate("window.__streams.length") == 2
    assert _live(p) == 1                                               # the old one let go: never two at once
    assert p.evaluate("window.__streams[0].getVideoTracks()[0].readyState") == "ended"
    assert p.evaluate("document.getElementById('video').srcObject === window.__streams[1]")
    events = _events(s)
    assert [e for e, _, _ in events] == ["ended", "reopened"]
    assert all(isinstance(ms, int) and 0 <= ms < 60000 for _, _, ms in events)
    assert events[1][2] >= 250                                         # the short wait before trying again
    # Only what happened, its name, how long (and the screen's language, as every POST): no picture, no name.
    assert all(set(b) <= {"event", "name", "ms", "lang"} for path, b in s.posts if path == "/camera/event")
    n = s.looks()
    assert _until(p, lambda: s.looks() > n + 2)                        # the scan keeps looking, on the new camera
    assert p.evaluate("document.getElementById('sScan').hasAttribute('data-fail')") is False


def test_a_short_mute_is_a_blip_and_nothing_is_reopened(make):
    s = make()
    p = _scanning(s)
    _fire(p, "mute")
    p.wait_for_timeout(700)
    _fire(p, "unmute")
    p.wait_for_timeout(2300)                                           # past the 2 s a mute may last
    assert p.evaluate("window.__streams.length") == 1 and _live(p) == 1
    events = _events(s)
    assert [e for e, _, _ in events] == ["unmute"]                     # said, and nothing else
    assert 500 <= events[0][2] < 2000
    n = s.looks()
    assert _until(p, lambda: s.looks() > n)


def test_a_camera_that_sends_nothing_for_two_seconds_is_opened_again(make):
    s = make()
    p = _scanning(s)
    _fire(p, "mute")
    p.wait_for_timeout(1500)
    assert p.evaluate("window.__streams.length") == 1                  # not yet: it may still come back by itself
    assert _until(p, lambda: "reopened" in [e for e, _, _ in _events(s)])
    events = _events(s)
    assert [e for e, _, _ in events] == ["mute", "reopened"]
    assert events[0][2] >= 1900
    assert p.evaluate("window.__streams.length") == 2 and _live(p) == 1
    n = s.looks()
    assert _until(p, lambda: s.looks() > n)


def test_a_camera_that_will_not_come_back_says_so_with_the_reason(make):
    s = make()
    p = _scanning(s)
    p.evaluate("window.__fail = 99; window.__asked = 0")
    _fire(p, "ended")
    p.locator("#sScan[data-fail='camera']").wait_for(timeout=10000)
    assert p.evaluate("window.__asked") == 3                           # a few tries, then the card
    first, second = s.lines("#failText")
    assert "Camera in use by another program" in first and first.endswith("[NotReadableError]")
    assert "กล้องถูกโปรแกรมอื่นใช้อยู่" in second
    events = _events(s)
    assert [e for e, _, _ in events] == ["ended", "gave_up"] and events[1][1] == "NotReadableError"
    n = s.looks()
    p.wait_for_timeout(600)
    assert s.looks() == n                                              # the card waits for the guest
    # Try again, with the camera back: the scan goes on.
    p.evaluate("window.__fail = 0")
    p.locator("#retry").tap()
    assert _until(p, lambda: s.looks() > n)
    assert _live(p) == 1


def test_a_drop_after_the_guest_left_opens_nothing(make):
    s = make()
    p = _scanning(s)
    p.locator("#stopScan").tap()
    p.locator("#sWelcome.on").wait_for()
    _fire(p, "ended")
    _fire(p, "mute")
    p.wait_for_timeout(2600)
    assert p.evaluate("window.__streams.length") == 1 and _live(p) == 0
    assert _events(s) == []                                            # not even said: it was not the scan's camera


def test_leaving_while_it_waits_to_try_again_opens_nothing(make):
    s = make()
    p = _scanning(s)
    p.evaluate("window.__fail = 1; window.__asked = 0")
    _fire(p, "ended")
    assert _until(p, lambda: p.evaluate("window.__asked") == 1)        # the first try failed: it waits for the next
    p.locator("#stopScan").tap()
    p.locator("#sWelcome.on").wait_for()
    p.wait_for_timeout(3500)                                           # past every wait it would have tried after
    assert p.evaluate("window.__asked") == 1
    assert p.evaluate("window.__streams.length") == 1 and _live(p) == 0
    assert [e for e, _, _ in _events(s)] == ["ended"]


def test_leaving_while_the_camera_is_being_opened_again_leaves_it_closed(make):
    s = make()
    p = _scanning(s)
    p.evaluate("window.__slow = 1500; window.__asked = 0")
    _fire(p, "ended")
    assert _until(p, lambda: p.evaluate("window.__asked") == 1)        # the camera is being asked for again
    p.locator("#stopScan").tap()
    p.locator("#sWelcome.on").wait_for()
    assert _until(p, lambda: p.evaluate("window.__streams.length") == 2)   # it arrived after the guest left...
    p.wait_for_timeout(300)
    assert _live(p) == 0                                               # ...and was let go at once
    assert [e for e, _, _ in _events(s)] == ["ended"]


#: The staff's pick ("the-booth-camera") exists unless `__gone` > 0 -- a USB camera re-plugging after a drop: "not
#: found" for a moment. Other cameras (the fake device) stand in for a Camera Hub virtual one.
PICKED = """(() => { const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  window.__streams = []; window.__asked = []; window.__gone = 0;
  navigator.mediaDevices.getUserMedia = async (c) => {
    const picked = !!(c.video && c.video.deviceId); window.__asked.push(picked ? 'pick' : 'any');
    if (picked && window.__gone > 0) { window.__gone--; throw new DOMException('gone', 'NotFoundError'); }
    const v = Object.assign({}, c.video); delete v.deviceId;
    const s = await real({ video: v }); window.__streams.push(s); return s; }; })();"""


@pytest.mark.parametrize("gone, want", [(2, ["pick", "pick", "pick", "pick"]), (99, ["pick", "pick", "pick", "pick", "any"])])
def test_a_dropped_camera_keeps_the_staffs_pick_while_it_comes_back(chromium, gone, want):  # noqa: F811
    """Review 28 Nov: the first try after a drop came 300 ms after it -- a USB camera re-plugging is "not found" then,
    and the "picked camera is gone" fallback opened any camera (a Camera Hub virtual one) and forgot the pick. Now the
    pick is kept through every try but the last; only a camera still not there at the last try falls back."""
    from tests.test_booth_page import BASE
    s = Stub(chromium)
    try:
        s.ctx.add_init_script(PICKED)
        s.ctx.route(BASE + "status*", lambda route: route.fulfill(json={
            "pending": 0, "robot": "ok", "return_url": None, "camera": "the-booth-camera", "late_refused": 0,
            "photos": False}))
        p = s.page
        p.goto(BASE)
        p.wait_for_timeout(300)                                    # /status (with the pick) has reached the page
        p.locator("#begin").tap()
        p.locator("#yes").tap()
        p.locator("#sTips.on").wait_for()
        p.locator("#scanGo").tap()
        assert _until(p, lambda: s.looks() > 0)
        assert p.evaluate("window.__asked") == ["pick"]
        p.evaluate("g => { window.__gone = g; }", gone)
        _fire(p, "ended")
        assert _until(p, lambda: "reopened" in [e for e, _, _ in _events(s)], ms=8000)
        assert p.evaluate("window.__asked") == want
        forgot = any(path == "/camera" and b.get("id") == "" for path, b in s.posts)
        assert forgot is (gone > 2)                                # the pick is forgotten only when it never came back
        assert _live(p) == 1 and not s.errors
    finally:
        s.ctx.close()


# ---- review 28 Nov ----------------------------------------------------------------------------------------------------

def test_a_camera_that_opens_and_dies_again_and_again_ends_on_the_card(make):
    """It opened (getUserMedia answered), then dropped at once, again and again: each reopen restarted the try budget
    and the stall clock -- a black circle, no card, ever. Three streams that die young in a row = the card."""
    s = make()
    p = _scanning(s)
    for n in (1, 2):
        _fire(p, "ended")
        assert _until(p, lambda: p.evaluate("window.__streams.length") == n + 1)
        assert _until(p, lambda: [e for e, _, _ in _events(s)].count("reopened") == n)
    _fire(p, "ended")
    p.locator("#sScan[data-fail='camera']").wait_for(timeout=5000)
    first, second = s.lines("#failText")
    assert "sends no picture" in first and first.endswith("[NoFrames]")
    assert "กล้องเปิดได้แต่ไม่ส่งภาพ" in second
    assert p.evaluate("window.__streams.length") == 3                # no fourth open
    assert _events(s)[-1][:2] == ("gave_up", "NoFrames")
    # Try again is the guest's own: a fresh budget, and a camera that now holds goes on.
    p.locator("#retry").tap()
    n = s.looks()
    assert _until(p, lambda: s.looks() > n)


def test_a_new_pick_that_will_not_open_mid_scan_says_so(make):
    """The camera <select> on the staff panel, changed mid-scan to a camera that will not open: an uncaught rejection
    with no stream left, and the stall check (which needs a stream) never ran -- a black circle for good."""
    s = make()
    p = _scanning(s)
    p.evaluate("window.__fail = 99")
    p.evaluate("""() => { const sel = document.getElementById('camera');
        sel.dispatchEvent(new Event('change')); }""")
    p.locator("#sScan[data-fail='camera']").wait_for(timeout=5000)
    assert s.lines("#failText")[0].endswith("[NotReadableError]")


def test_two_opens_crossing_never_leave_two_cameras_live(make):
    """openCamera's own guard (a later open wins; the earlier one's late camera is let go), on its own: two picks in a
    row while the camera is slow to open."""
    s = make()
    p = _scanning(s)
    p.evaluate("window.__slow = 1200")
    p.evaluate("""() => { const sel = document.getElementById('camera');
        sel.dispatchEvent(new Event('change')); setTimeout(() => sel.dispatchEvent(new Event('change')), 300); }""")
    assert _until(p, lambda: p.evaluate("window.__streams.length") == 3, ms=8000)
    p.wait_for_timeout(300)
    assert _live(p) == 1
    assert p.evaluate("document.getElementById('video').srcObject === window.__streams[2]")


def test_the_staff_panel_opened_while_the_camera_comes_back_opens_no_second_one(make):
    s = make()
    p = _scanning(s)
    p.evaluate("window.__slow = 1200")
    _fire(p, "ended")
    p.wait_for_timeout(400)                                           # the reopen is waiting for the camera
    p.locator("#staffBtn").tap()
    peak = 0
    for _ in range(30):
        peak = max(peak, _live(p))
        p.wait_for_timeout(100)
    assert peak <= 1
    assert _until(p, lambda: "reopened" in [e for e, _, _ in _events(s)])
    assert p.evaluate("document.getElementById('svideo').srcObject === window.__streams[window.__streams.length - 1]")


def _to_photo(s):
    """The stubbed booth with the souvenir photo on, to the photo step (as test_booth_page's save stub allows)."""
    from tests.test_booth_page import BASE
    s.save = {"ok": True, "robot": "accepted", "photo": True}
    frames = {"on": True, "frames": [{"id": "f1", "window": [0, 0, 100, 100], "size": [100, 100],
                                      "label_en": "A", "label_th": "A"}]}
    s.previews = []
    s.ctx.route(BASE + "frames*", lambda r: r.fulfill(json=frames))
    s.ctx.route(BASE + "photo/preview*", lambda r: (s.previews.append(1),
                r.fulfill(json={"ok": True, "image": "data:image/gif;base64,R0lGODlhAQABAAAAACw="})))
    s.look = dict(s.look, step=None)
    p = s.to_scan()
    p.locator("#sName.on").wait_for(timeout=8000)
    p.locator("#name").fill("Anan")
    p.locator("#save").tap()
    p.locator("#sPhotoAsk.on").wait_for()
    p.locator("#photoGo").tap()
    p.locator("#sPhoto.on").wait_for()
    p.wait_for_function("() => document.getElementById('pvideo').videoWidth > 0")
    return p


def test_no_black_souvenir_photo_after_the_camera_gave_up(make):
    """Review 28 Nov: the stopped stream stayed on the photo's <video> with its last size, the shutter checked only
    that size, and the 3-2-1 sent an all-black picture the guest could keep."""
    s = make()
    p = _to_photo(s)
    p.evaluate("window.__fail = 99")
    _fire(p, "ended")
    assert _until(p, lambda: "gave_up" in [e for e, _, _ in _events(s)], ms=8000)
    p.locator("#shoot").tap()
    p.wait_for_timeout(3800)                                          # past a 3-2-1
    assert s.previews == []
    assert p.locator("#sPhoto.on").count() == 1


def test_a_camera_that_froze_on_the_result_is_opened_again_by_retake(make):
    s = make()
    p = _to_photo(s)
    p.locator("#shoot").tap()
    p.locator("#sPhotoResult.on").wait_for(timeout=8000)
    # It freezes while the guest looks at the shot: a real frozen camera's track says muted (a dispatched event alone
    # does not change the property).
    p.evaluate("""() => { const all = window.__streams, t = all[all.length - 1].getVideoTracks()[0];
        Object.defineProperty(t, 'muted', { get: () => true }); }""")
    _fire(p, "mute")
    p.wait_for_timeout(2600)                                          # no step on: nothing reopens it here
    n = p.evaluate("window.__streams.length")
    p.locator("#retake").tap()
    p.locator("#sPhoto.on").wait_for()
    assert _until(p, lambda: p.evaluate("window.__streams.length") == n + 1)
    assert p.evaluate("document.getElementById('pvideo').srcObject === window.__streams[window.__streams.length - 1]")
    assert _live(p) == 1


# ---- the booth program's side -------------------------------------------------------------------------------------

def _app_source() -> str:
    return (ROOT / "scripts" / "booth_app.py").read_text(encoding="utf-8")


def _app():
    spec = importlib.util.spec_from_file_location("booth_app_camera_drop_test", ROOT / "scripts" / "booth_app.py")
    mod = importlib.util.module_from_spec(spec)
    exec(compile(_app_source(), str(ROOT / "scripts" / "booth_app.py"), "exec"), mod.__dict__)
    return mod


class _Booth:
    lang = "en"
    camera = None

    def status(self):
        return {"pending": 0, "robot": "ok"}


def _call(mod, method, path, doc=None, origin="http://127.0.0.1:8771"):
    body = json.dumps(doc if doc is not None else {}).encode("utf-8")
    h = mod.Handler.__new__(mod.Handler)
    h.headers = {"Host": "127.0.0.1:8771", "Content-Length": str(len(body))}
    if origin:
        h.headers["Origin"] = origin
    h.rfile, h.wfile, h.path = io.BytesIO(body), io.BytesIO(), path
    sent = []
    h._send = lambda payload, content_type="application/json", status=200: sent.append((status, payload))
    h.send_error = lambda code, *a: sent.append((code, None))
    getattr(mod.Handler, "do_" + method)(h)
    return sent


@pytest.fixture
def app(monkeypatch):
    mod = _app()
    monkeypatch.setattr(mod, "BOOTH", _Booth())
    return mod


def test_a_forgotten_pick_is_said_in_the_booths_window(app, capsys):
    """Review 28 Nov: the page's fallback cleared the staff's pick silently, and every later guest was on the PC's
    default camera with nobody knowing why."""
    _call(app, "POST", "/camera", {"id": "the-booth-camera"})
    assert app.BOOTH.camera == "the-booth-camera" and capsys.readouterr().out == ""
    _call(app, "POST", "/camera", {"id": ""})
    out = capsys.readouterr().out
    assert app.BOOTH.camera is None and "กล้องที่ทีมงานเลือกไว้ไม่อยู่แล้ว" in out and out.count("\n") == 1
    _call(app, "POST", "/camera", {"id": ""})                          # nothing was picked: nothing to say
    assert capsys.readouterr().out == ""


def test_each_camera_event_is_one_line_in_the_booths_window_and_counted(app, capsys):
    stamp = r"\d\d:\d\d:\d\d"
    for doc, line in [
        ({"event": "ended", "name": "", "ms": 12345, "lang": "en"},
         r"^กล้องหลุด %s \(ended, เปิดมา 12\.3 วิ\) — ต่อใหม่เองถ้าแขกยังสแกน/ถ่ายรูปอยู่ \[ครั้งที่ 1 วันนี้\]$" % stamp),
        ({"event": "reopened", "name": "", "ms": 812, "lang": "th"}, r"^กล้องต่อใหม่แล้ว %s — ใช้เวลา 0\.8 วิ$" % stamp),
        ({"event": "unmute", "name": "", "ms": 640}, r"^กล้องภาพสะดุด %s \(mute 0\.6 วิ\) — กลับมาเอง" % stamp),
        ({"event": "mute", "name": "", "ms": 2001.5}, r"^กล้องไม่ส่งภาพ %s \(mute 2\.0 วิ\) — กำลังต่อใหม่ \[ครั้งที่ 2" % stamp),
        ({"event": "gave_up", "name": "NotReadableError", "ms": 6200},
         r"^กล้องต่อใหม่ไม่ได้ %s \(NotReadableError\) หลัง 6\.2 วิ — " % stamp),
    ]:
        assert _call(app, "POST", "/camera/event", doc) == [(200, {"ok": True})], doc
        out = capsys.readouterr().out
        assert out.count("\n") == 1 and re.search(line, out.strip()), out
    status, reply = _call(app, "GET", "/status")[0]
    assert status == 200 and reply["pending"] == 0                     # the booth's own status, as it was
    drops = reply["camera_drops"]
    assert drops["today"] == 2 and re.fullmatch(stamp, drops["last"])
    assert (drops["reopened"], drops["gave_up"], drops["blips"]) == (1, 1, 1)


@pytest.mark.parametrize("doc", [
    {"event": "exploded", "name": "", "ms": 1},
    {"name": "", "ms": 1},
    {"event": "ended", "name": "Not Readable", "ms": 1},
    {"event": "ended", "name": "<script>", "ms": 1},
    {"event": "ended", "name": "A" * 41, "ms": 1},
    {"event": "ended", "name": 7, "ms": 1},
    {"event": "ended", "name": "", "ms": -1},
    {"event": "ended", "name": "", "ms": 86_400_001},
    {"event": "ended", "name": "", "ms": "12"},
    {"event": "ended", "name": "", "ms": True},
    {"event": "ended", "name": ""},
    {"event": "ended", "name": "", "ms": 1, "image": "data:image/jpeg;base64,AAAA"},
    {"event": "ended", "name": "", "ms": 1, "guest": "Anan"},
])
def test_a_camera_event_with_anything_else_is_refused_and_not_said(app, capsys, doc):
    (status, reply), = _call(app, "POST", "/camera/event", doc)
    assert status == 409 and reply["ok"] is False
    assert capsys.readouterr().out == ""
    assert app.camera_drops()["today"] == 0 and app.camera_drops()["blips"] == 0


def test_another_sites_page_cannot_report_a_camera_event(app, capsys):
    sent = _call(app, "POST", "/camera/event", {"event": "ended", "name": "", "ms": 1}, origin="https://evil.example")
    assert sent == [(403, None)]
    assert capsys.readouterr().out == "" and app.camera_drops()["today"] == 0


def test_the_count_is_the_days(app, capsys, monkeypatch):
    assert _call(app, "POST", "/camera/event", {"event": "ended", "name": "", "ms": 1})[0][0] == 200
    capsys.readouterr()
    assert app.camera_drops()["today"] == 1
    app._CAMERA["day"] = app._CAMERA["day"].replace(year=2000)       # another day's count, as it were
    assert app.camera_drops() == {"today": 0, "last": None, "reopened": 0, "gave_up": 0, "blips": 0}
    assert _call(app, "POST", "/camera/event", {"event": "mute", "name": "", "ms": 2100})[0][0] == 200
    assert "[ครั้งที่ 1 วันนี้]" in capsys.readouterr().out
