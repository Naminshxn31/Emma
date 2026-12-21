"""The lobby screen opens in the ceremony look (owner 25 Nov 2026 ~23:55: "จอตอนเราเปิด ... มันจะมีหน้าแปลกๆ หรือที่มันค้าง"
-> "แก้เลย แล้วขึ้นหุ่น").

A fresh /mirror turned to the ceremony look only on the ceremony call's `ready`: until then the hall saw the sales face
("Hi, I'm Emma -- the concierge for Embassy World. How can I help you today?", "Listening...") then a title card, for
~4 s -- and right after a robot restart, the 3D Emma until the call was back. A page left open across a restart retried on
a 2-4-8-16-30 s backoff, so the hall sat on its old page up to 30 s after the robot was back. ROOM_SCREEN_SHOW_FIRST (robot
.env on event days) opens it with ?show=1: black from the first frame; the retry is capped at 3 s."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app import room_screens
from app.config import settings

PAGE = (Path(__file__).resolve().parents[1] / "client" / "voice-preview.html").read_text(encoding="utf-8")
SCREEN = {"name": "จอล็อบบี้", "agent": "http://192.168.79.250:8765"}


def _query(monkeypatch, on: bool) -> dict:
    monkeypatch.setattr(settings, "room_screen_show_first", on)
    monkeypatch.setattr(room_screens, "_robot_ip_toward", lambda host: "192.168.79.7")
    return parse_qs(urlparse(room_screens.mirror_url(SCREEN)).query)


def test_on_the_screen_opens_with_show(monkeypatch):
    q = _query(monkeypatch, True)
    assert q["show"] == ["1"] and q["ticket"]


def test_off_the_url_is_as_before(monkeypatch):
    assert "show" not in _query(monkeypatch, False)


def test_the_default_is_off_and_the_robot_is_back_in_the_sales_look():
    """Event days only (25-26 Nov): 3 Dec the robot is back in the sales app at the lobby's front, and with this on
    the hold menu's big screen showed the ceremony's logo instead of Emma in every call."""
    root = Path(__file__).resolve().parents[1]
    assert '_get_bool("ROOM_SCREEN_SHOW_FIRST", False)' in (root / "app" / "config.py").read_text(encoding="utf-8")
    env = (root / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    assert "\nROOM_SCREEN_SHOW_FIRST=false\n" in env


def test_the_page_puts_the_show_look_on_before_anything_paints():
    head = PAGE[:PAGE.index("</script>")]
    assert "get('show') === '1') document.documentElement.classList.add('mirror-show')" in head
    assert "location.pathname === '/mirror'" in head                    # the hall's /mirror only


def test_black_until_the_film_stage_is_up():
    css = PAGE[PAGE.index(".mirror-sub, .mirror-back { display: none; }"):]
    rule = css[:css.index("html.mirror.mirror-show { --mirror-side")]
    assert "html.mirror.mirror-show:not(:has(.cs-stage)), html.mirror.mirror-show:not(:has(.cs-stage)) body { background: #000; }" in rule
    assert "html.mirror.mirror-show:not(:has(.cs-stage)) .mirror-back { visibility: hidden; }" in rule


def test_the_boot_builds_the_show_parts_when_the_class_came_from_the_url():
    # mirrorShowMode(true) returns at once when the class is already on: without this, no subtitle box
    boot = PAGE[PAGE.index("    if (mirror) { forwardStoryEngine();"):]
    boot = boot[:boot.index("return;")]
    assert "if (document.documentElement.classList.contains('mirror-show')) mirrorShowParts();" in boot
    assert boot.index("mirrorShowParts()") < boot.index("startMirror()")


def test_a_dropped_hall_page_retries_within_3_s():
    start = PAGE[PAGE.index("    function startMirror() {"):]
    start = start[:start.index("    // ---- the ceremony's screen")]
    assert "mirrorRetry = Math.min(3000, mirrorRetry ? mirrorRetry * 2 : (mirrorBlink ? 500 : 2000));" in start
    assert "Math.min(30000" not in start
