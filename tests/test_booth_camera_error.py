"""The scan's camera failing on the booth (28 Nov 2026, the booth PC's first scan: a photo of "The camera didn't open --
Please ask our staff", and nothing on the screen or in the booth program said why).

Two things, in a real Chromium on client/booth.html (the booth program stubbed as in test_booth_page.py):
* the card names the browser's reason and what staff do about it (in use / not allowed / not found), in both languages;
* a camera picked on the staff panel that is not there any more no longer fails every scan: the default camera opens,
  and the booth program is told to forget the pick.
"""
from __future__ import annotations

import pytest

from tests.test_booth_keyboard import chromium  # noqa: F401 -- the module-scoped browser fixture
from tests.test_booth_page import BASE, Stub


def _forgot(s) -> bool:
    """The page told the booth program to forget the staff's pick (every POST also carries the screen's `lang`)."""
    return any(path == "/camera" and body.get("id") == "" for path, body in s.posts)


def _reject(name: str) -> str:
    return ("navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('no', %r));" % name)


@pytest.fixture
def make(chromium):
    made = []

    def build(init: str | None = None, camera: str | None = None):
        s = Stub(chromium)
        if init:
            s.ctx.add_init_script(init)
        if camera is not None:
            # /status as the booth program gives it once staff picked a camera on the panel (BOOTH.camera).
            s.served_status = 0

            def status(route):
                s.served_status += 1
                route.fulfill(json={"pending": 0, "robot": "ok", "return_url": None, "camera": camera,
                                    "late_refused": 0, "photos": False})
            s.ctx.route(BASE + "status*", status)            # registered last: wins over the stub's own answer
        made.append(s)
        return s

    yield build
    for s in made:
        s.ctx.close()


@pytest.mark.parametrize("name, en, th", [
    ("NotReadableError", "Camera in use by another program", "กล้องถูกโปรแกรมอื่นใช้อยู่"),
    ("NotAllowedError", "Chrome did not allow the camera", "Chrome ไม่ได้อนุญาตกล้อง"),
    ("NotFoundError", "No camera found", "ไม่พบกล้อง"),
    ("AbortError", "Camera in use by another program", "กล้องถูกโปรแกรมอื่นใช้อยู่"),
])
def test_the_card_names_why_the_camera_did_not_open(make, name, en, th):
    s = make(_reject(name))
    p = s.to_scan()
    p.locator("#sScan[data-fail='camera']").wait_for()
    first, second = s.lines("#failText")
    assert first.startswith("Please ask our staff.") and en in first and first.endswith("[%s]" % name)
    assert second.startswith("กรุณาแจ้งเจ้าหน้าที่") and th in second and second.endswith("[%s]" % name)
    assert p.locator("#failText").is_visible()
    assert not s.errors


def test_a_name_without_a_hint_is_still_said(make):
    s = make(_reject("SomethingNewError"))
    p = s.to_scan()
    p.locator("#sScan[data-fail='camera']").wait_for()
    assert s.lines("#failText") == ["Please ask our staff. [SomethingNewError]", "กรุณาแจ้งเจ้าหน้าที่ [SomethingNewError]"]


def test_a_picked_camera_that_is_gone_falls_back_to_the_default_one(make):
    """The pick asks for that camera exactly; Chromium answers OverconstrainedError when it is not there (a fake device
    stands in for the booth's real one)."""
    s = make("""(() => { const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        window.__asked = [];
        navigator.mediaDevices.getUserMedia = (c) => { window.__asked.push(JSON.stringify(c));
          return c.video && c.video.deviceId ? Promise.reject(new DOMException('gone', 'OverconstrainedError'))
                                             : real(c); }; })();""", camera="a-camera-unplugged-yesterday")
    p = s.page
    p.goto(BASE)
    p.wait_for_function("() => true")
    p.wait_for_timeout(300)
    assert s.served_status >= 1                                  # the pick has reached the page
    p.locator("#begin").tap()
    p.locator("#yes").tap()
    p.locator("#sTips.on").wait_for()
    p.locator("#scanGo").tap()
    p.locator("#sScan.on").wait_for()
    p.wait_for_function("() => window.__asked.length >= 2")
    p.wait_for_timeout(600)
    assert p.evaluate("document.getElementById('sScan').hasAttribute('data-fail')") is False
    asked = p.evaluate("window.__asked")
    assert "a-camera-unplugged-yesterday" in asked[0] and "deviceId" not in asked[1]
    assert _forgot(s)                                            # the booth program forgets the pick
    assert s.looks() > 0                                         # and the scan runs on the camera it got
    assert not s.errors


def test_a_camera_in_use_is_not_retried_without_the_pick(make):
    """Only "that camera is not there" falls back: a picked camera that is busy is said, not swapped for another."""
    s = make("""navigator.mediaDevices.getUserMedia = (c) => { (window.__asked = window.__asked || []).push(1);
        return Promise.reject(new DOMException('busy', 'NotReadableError')); };""", camera="the-booth-camera")
    p = s.page
    p.goto(BASE)
    p.wait_for_timeout(300)
    p.locator("#begin").tap()
    p.locator("#yes").tap()
    p.locator("#sTips.on").wait_for()
    p.locator("#scanGo").tap()
    p.locator("#sScan[data-fail='camera']").wait_for()
    assert p.evaluate("window.__asked.length") == 1
    assert not _forgot(s)
    assert s.lines("#failText")[0].endswith("[NotReadableError]")
