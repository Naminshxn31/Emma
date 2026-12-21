"""The hall page's heartbeat on the real mirror listener (app/mirror_server.py), in a real Chromium (owner 30 Nov ~16:05
"ให้เสียงหุ่นปิดไปด้วยได้ไหม"; review: a laptop that loses its Wi-Fi closes no socket). The robot's own speaker goes silent
only while a hall page that plays sound says it is alive -- its first frame up is that heartbeat -- and gets its voice
back when the page goes. The rest of the switch: tests/test_hall_voice_switch.py. (Its own file: two module-scoped
Playwright fixtures cannot share one.)"""
import time

from app import face_mirror
from tests.test_hall_voice_page import _open as _open_hall, browser, hall  # noqa: F401


def test_the_real_hall_page_says_it_is_alive_and_its_close_gives_the_robot_its_voice_back(browser, hall):  # noqa: F811
    port, on_loop = hall
    told: list = []

    async def sink(payload):
        told.append(payload)

    def start():
        face_mirror._hall_voice["on"] = True
        face_mirror.call_started()
        face_mirror.robot_voice_to(sink)
        face_mirror.publish_json({"type": "ready", "profile": "ceremony", "output_rate": 24000})

    try:
        page, errors = _open_hall(browser, port, "&sound=1")
        page.wait_for_function("() => window.EmmaMirror.state().socket === 1", timeout=5000)
        on_loop(start)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and not told:
            time.sleep(0.1)
        assert told and told[0]["muted"] is True, told       # its heartbeat came up the real socket
        page.close()
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and told[-1]["muted"] is True:
            time.sleep(0.1)
        assert told[-1] == {"type": "robot_voice", "muted": False}
    finally:
        face_mirror._hall_voice["on"] = None
