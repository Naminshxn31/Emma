"""The "บังคับเอง" link to the walking chat's drive console (app/event_drive.py, /event/drive-page; 26 Nov ~03:20, never
yet on the real robot) on the two staff pages. Both read the server's `drive` block (`_drive_block`, the same on
/event/state and /ceremony/state):
* no `drive` (EVENT_DRIVE_CONSOLE off), or `available` false: no link at all;
* available: the cards page has a quiet link under the cards; the event page the walk card's link;
* `suggest` (the latest walk held now / ended short in the last 3 min) or `active` (someone drives): the cards page's
  bar over STOP (its reason, the server's words), the event page's link in the confirm colour with its reason.
Each link leads back to its own page (`?back=`)."""
from __future__ import annotations

from tests.test_ceremony_cards import _ready, real_order  # noqa: F401 -- `real_order`: the fixture
from tests.test_event_order_page import Page, _state, chromium  # noqa: F401 -- `chromium`: the fixture
from tests.test_event_page_debut import EVENT_PAGE, _state as _event_state, served  # noqa: F401 -- `served`

WHY = "การเดินล่าสุดค้างอยู่ — มีคนหรือของขวางทาง"


def _drive(**kw):
    out = {"available": True, "suggest": False, "why_th": None, "active": False, "url": "/event/drive-page"}
    out.update(kw)
    return out


def test_the_cards_page_has_no_link_without_the_console(real_order, chromium):  # noqa: F811
    doc = _state(_ready(real_order))
    page = Page(chromium, doc, mode=None)
    try:
        assert not page.visible("#cardsDrive") and not page.visible("#cardsDriveLink")
        doc2 = _state(_ready(real_order))
        doc2["drive"] = _drive(available=False, why_th="หุ่นกำลังเดินตามฉากอยู่")
        page.redraw(doc2)
        assert not page.visible("#cardsDrive") and not page.visible("#cardsDriveLink")
    finally:
        page.close()


def test_the_cards_page_link_is_quiet_until_a_walk_needs_it(real_order, chromium):  # noqa: F811
    doc = _state(_ready(real_order))
    doc["drive"] = _drive()
    page = Page(chromium, doc, mode=None)
    try:
        assert page.visible("#cardsDriveLink") and not page.visible("#cardsDrive")
        href = page.page.locator("#cardsDriveLink").get_attribute("href")
        assert href == "/event/drive-page?back=/ceremony-control"
        loud = _state(_ready(real_order))
        loud["drive"] = _drive(suggest=True, why_th=WHY)
        page.redraw(loud)
        assert page.visible("#cardsDrive") and not page.visible("#cardsDriveLink")
        assert "บังคับเอง" in page.text("#cardsDrive") and WHY in page.text("#cardsDrive")
        assert page.page.locator("#cardsDrive").get_attribute("href") == "/event/drive-page?back=/ceremony-control"
        driving = _state(_ready(real_order))
        driving["drive"] = _drive(active=True)
        page.redraw(driving)
        assert "มีคนบังคับอยู่" in page.text("#cardsDrive")
    finally:
        page.close()


def test_the_event_page_link_is_in_the_walk_card(chromium, served):  # noqa: F811
    snap = _event_state()
    page = Page(chromium, snap, html=EVENT_PAGE, path="/event-control")
    try:
        assert not page.visible("#driveLink")                              # no `drive`: the switch off
        snap2 = _event_state()
        snap2["drive"] = _drive()
        page.redraw(snap2)
        link = page.page.locator("#driveLink")
        assert page.visible("#driveLink") and "primary" not in (link.get_attribute("class") or "")
        assert link.get_attribute("href") == "/event/drive-page?back=/event-control"
        assert not page.visible("#driveWhy")
        snap3 = _event_state()
        snap3["drive"] = _drive(suggest=True, why_th=WHY)
        page.redraw(snap3)
        assert "primary" in (link.get_attribute("class") or "") and page.text("#driveWhy") == WHY
    finally:
        page.close()
