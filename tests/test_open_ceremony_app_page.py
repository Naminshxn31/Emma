"""The cards page's "เปิดแอป Emma Ceremony" button (owner 26 Nov 2026 ~10:50, app/ceremony.py `open_ceremony_app`): in the
"open Emma Ceremony first" banner, only while Emma Event's call is up (the robot booted into it); two taps -- the first
arms it, the second posts /ceremony/open-ceremony-app -- and what came back is said. After the ceremony (the order
finished, or the hand-over done) the banner still says the ceremony is over; the button only goes back. A separate
module: the browser fixture keeps an event loop running."""
from __future__ import annotations

from tests.test_event_order_page import NOT_CEREMONY_TH, Page, _order, _scenes, _state, chromium  # noqa: F401

PATH = "/ceremony/open-ceremony-app"


def _event_up(**kw):
    doc = _state(_order(_scenes(), next=[1, 0], **kw), ceremony_app=False)
    doc["face"]["event_call"] = True
    return doc


def test_the_button_opens_emma_ceremony_in_two_taps(chromium):  # noqa: F811
    page = Page(chromium, _event_up())
    page.posts[PATH] = {"ok": True, "app": "ceremony"}
    try:
        assert page.visible("#openCeremony")
        assert page.text("#appBannerText") == "หุ่นอยู่ในแอป Emma Event — เปิดแอป Emma Ceremony ก่อนเริ่มพิธี"
        assert "แตะสองครั้ง" in page.text("#openCeremony")
        page.page.click("#openCeremony")
        # (450 ms: a second touch sooner than ARM_MIN_MS is the same double tap, not the confirmation -- review 26 Nov)
        page.page.wait_for_timeout(450)
        assert page.sent == [] and "แตะอีกครั้ง" in page.text("#openCeremony")
        page.page.click("#openCeremony")
        page.page.wait_for_timeout(400)
        assert page.sent == [(PATH, {})]
        assert "เปิดแอป Emma Ceremony แล้ว" in page.toast()
    finally:
        page.close()


def test_a_quick_double_tap_is_not_the_confirmation(chromium):  # noqa: F811
    """Review 26 Nov: every other two-tap button ignores a second touch sooner than ARM_MIN_MS; this one did not -- after
    the hand-over a quick double tap pulled the robot out of Emma Event."""
    page = Page(chromium, _event_up())
    page.posts[PATH] = {"ok": True, "app": "ceremony"}
    try:
        page.page.dblclick("#openCeremony")
        page.page.wait_for_timeout(300)
        assert page.sent == [] and "แตะอีกครั้ง" in page.text("#openCeremony")
    finally:
        page.close()


def test_a_refusal_is_said_and_the_arm_runs_out(chromium):  # noqa: F811
    page = Page(chromium, _event_up())
    page.posts[PATH] = {"ok": False, "error": "walking", "error_th": "หุ่นกำลังเดินอยู่ — รอเดินถึงหรือกดหยุดก่อน"}
    try:
        page.page.click("#openCeremony")
        page.page.wait_for_timeout(4300)                       # the first tap's arm ran out: this is a first tap again
        page.page.click("#openCeremony")
        page.page.wait_for_timeout(450)                        # (past ARM_MIN_MS)
        assert page.sent == []
        page.page.click("#openCeremony")
        page.page.wait_for_timeout(400)
        assert page.sent == [(PATH, {})] and "หุ่นกำลังเดินอยู่" in page.toast()
    finally:
        page.close()


def test_the_button_shows_with_the_robots_page_connected_even_with_no_call(chromium):  # noqa: F811
    """Owner 26 Nov ~13:50, after a reboot: "ในการ์ดไม่สามารถกดให้เปิด app ได้หรอ" -- Emma Event's mic held, no call, and the
    button hid. The server rings for a call itself: the button shows with the robot's page connected at all."""
    doc = _state(_order(_scenes(), next=[1, 0]), ceremony_app=False)
    doc["face"] = {"connected": False, "event_call": False}
    page = Page(chromium, doc)
    try:
        assert page.text("#appBanner") == NOT_CEREMONY_TH and not page.visible("#openCeremony")   # (nobody to ask)
        connected = _state(_order(_scenes(), next=[1, 0]), ceremony_app=False)                  # (connected, no call)
        page.redraw(connected)
        assert page.visible("#openCeremony") and page.text("#appBannerText") == NOT_CEREMONY_TH
        assert page.text("#openCeremony") == "เปิดแอป Emma Ceremony บนหุ่น (แตะสองครั้ง)"
        page.redraw(_event_up(finished=True))
        assert page.text("#appBannerText").startswith("พิธีจบแล้ว")
        assert page.text("#openCeremony") == "กลับไปแอป Emma Ceremony (แตะสองครั้ง)"
        page.redraw(_state(_order(_scenes(), next=None, finished=True), ceremony_app=False))       # (over, no call)
        assert page.text("#openCeremony") == "กลับไปแอป Emma Ceremony (แตะสองครั้ง)"
        page.redraw(_state(_order(_scenes(), next=[1, 0]), ceremony_app=True))
        assert not page.visible("#appBanner")
    finally:
        page.close()
