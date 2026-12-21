"""Which USB mic Android is reading: the GCK collar receiver or the robot's Bothlent array (log review 28 Nov 2026).

On the array card 2 played the right line for 1 of Khun Miki's 16 questions; on the collar 15/19 in the morning and 17/19
after the fix -- and Android picks one at boot, by race. Nothing said which: the `mic_device` row's label was "" in all
27 rows. MIC_CARD_STATUS (app/mic_card.py) reads /proc/asound: the card whose capture status is "state: RUNNING". What
these hold down:

* collar / array / unknown with the ALSA id, from the kernel's own files (both running = the collar; the codec or HDMI
  in = unknown); missing, unreadable or not world-readable (the server is `nobody`) = unknown, never an error;
* off (the default) reads nothing and changes nothing; cached a few seconds, read fresh for the row;
* the `mic_device` row carries it; /ceremony/state has `mic`; card 2's readiness and its done mark SAY the array
  warning -- the press still goes, the step stays as ready as it was;
* the page shows it on card 2's tile (once) and in the follow box.
"""
from __future__ import annotations

import json
import os
import stat
import time

import pytest

from app import event_order, mic_card
from app import session as session_module
from app.config import settings
from tests.test_ceremony_follow import begin, fol, run  # noqa: F401 -- fixtures / helpers: card 2 in a tmp ceremony
from tests.test_event_order import call, calls, event  # noqa: F401 -- fixtures

CARDS = [(0, "GCK", "GCK", "SmartlinkTechnology GCK at usb-fc880000.usb-1.3, full speed"),
         (1, "Dongle", "Bothlent UAC Dongle", "Bothlent Bothlent UAC Dongle at usb-xhci-hcd.0.auto-1.2, full speed"),
         (3, "rockchipes8388", "rockchip-es8388", "rockchip-es8388")]


def _asound(root, running=(), cards=CARDS):
    """A /proc/asound of our own, laid out as the robot's (read 28 Nov): `cards`, card<N>/pcm0c/sub0/status."""
    lines = []
    for number, card_id, name, long_name in cards:
        lines.append("%2d [%-15s]: USB-Audio - %s" % (number, card_id, name))
        lines.append("                      %s" % long_name)
        sub = root / ("card%d" % number) / "pcm0c" / "sub0"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / "status").write_text("state: RUNNING\nowner_pid   : 10235\n" if card_id in running else "closed\n",
                                    encoding="utf-8")
    (root / "cards").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


@pytest.fixture
def proc(tmp_path, monkeypatch):
    """MIC_CARD_STATUS on (robot.env), /proc/asound pointed at a tmp folder."""
    root = tmp_path / "asound"
    root.mkdir()
    monkeypatch.setattr(mic_card, "ASOUND", root)
    monkeypatch.setattr(settings, "mic_card_status", True)
    mic_card.reset()
    yield root
    mic_card.reset()


def test_the_collar_the_array_both_and_neither(proc):
    _asound(proc, running=("GCK",))
    s = mic_card.status(fresh=True)
    assert (s["mic"], s["card"], s["warn"], s["text_th"]) == ("collar", "GCK", False, "ไมค์: ปกเสื้อ (GCK)")
    assert mic_card.warning_th() is None
    _asound(proc, running=("Dongle",))
    s = mic_card.status(fresh=True)
    assert (s["mic"], s["card"], s["warn"]) == ("array", "Dongle", True)
    assert mic_card.warning_th() == mic_card.ARRAY_TH == "ไมค์หุ่น (อาร์เรย์) — ไมค์ปกเสื้อไม่ได้ใช้อยู่"
    _asound(proc, running=("GCK", "Dongle"))
    assert mic_card.status(fresh=True)["mic"] == "collar"               # the array may be the app's own (DOA)
    _asound(proc, running=())
    s = mic_card.status(fresh=True)
    assert (s["mic"], s["card"], s["warn"]) == ("unknown", None, False) and s["present"] == ["GCK", "Dongle",
                                                                                            "rockchipes8388"]
    _asound(proc, running=("rockchipes8388",))
    s = mic_card.status(fresh=True)
    assert (s["mic"], s["card"]) == ("unknown", "rockchipes8388")       # some other capture: not ours to name


def test_the_robots_own_files_as_they_read_on_28_nov(proc):
    """The array powered off by MIC_PREFER_COLLAR (card 1 gone), the GCK capturing: the robot's text, byte for byte."""
    (proc / "cards").write_text(
        " 0 [GCK            ]: USB-Audio - GCK\n"
        "                      SmartlinkTechnology GCK at usb-fc880000.usb-1.3, full speed\n"
        " 2 [rockchiphdmiin ]: rockchip_hdmiin - rockchip,hdmiin\n"
        "                      rockchip,hdmiin\n", encoding="utf-8")
    for n, text in ((0, "state: RUNNING\nowner_pid   : 10235\ntrigger_time: 18448.755162463\n"), (2, "closed\n")):
        sub = proc / ("card%d" % n) / "pcm0c" / "sub0"
        sub.mkdir(parents=True)
        (sub / "status").write_text(text, encoding="utf-8")
    assert mic_card.status(fresh=True)["mic"] == "collar"


def test_missing_unreadable_or_not_world_readable_is_unknown_never_an_error(proc, monkeypatch):
    assert mic_card.status(fresh=True)["mic"] == "unknown"              # no cards file (a PC: no /proc/asound)
    monkeypatch.setattr(mic_card, "ASOUND", proc / "nowhere")
    assert mic_card.status(fresh=True)["mic"] == "unknown"
    monkeypatch.setattr(mic_card, "ASOUND", proc)
    _asound(proc, running=("Dongle",))
    real_stat = os.stat

    def owner_only(path, *a, **k):                                      # -r-------- root: `nobody` cannot read it
        st = real_stat(path, *a, **k)
        if str(path).endswith("status"):
            return os.stat_result((stat.S_IFREG | 0o400,) + tuple(st)[1:])
        return st

    monkeypatch.setattr(mic_card.os, "stat", owner_only)
    s = mic_card.status(fresh=True)
    assert s["mic"] == "unknown" and mic_card.warning_th() is None
    monkeypatch.setattr(mic_card.os, "stat", real_stat)

    def broken(path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(mic_card, "_read", broken)
    assert mic_card.status(fresh=True)["mic"] == "unknown"              # (logged, never raised)


def test_off_reads_nothing_and_says_unknown(proc, monkeypatch):
    _asound(proc, running=("Dongle",))
    monkeypatch.setattr(settings, "mic_card_status", False)

    def no_read(path):
        raise AssertionError("read %s with the switch off" % path)

    monkeypatch.setattr(mic_card, "_read", no_read)
    assert mic_card.status()["mic"] == "unknown" and mic_card.warning_th() is None and mic_card.row() == {}


def test_off_by_default():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app" / "config.py").read_text(encoding="utf-8")
    assert 'mic_card_status: bool = _get_bool("MIC_CARD_STATUS", False)' in src
    assert settings.mic_card_status is False                            # conftest pins it: no test reads /proc


def test_a_reading_is_reused_a_few_seconds_and_read_fresh_for_the_row(proc, monkeypatch):
    _asound(proc, running=("GCK",))
    assert mic_card.status()["mic"] == "collar"
    _asound(proc, running=("Dongle",))
    assert mic_card.status()["mic"] == "collar"                         # cached: the page polls
    assert mic_card.row() == {"card_mic": "array", "card_id": "Dongle"}  # the row reads now
    _asound(proc, running=("GCK",))
    clock = time.monotonic() + mic_card.CACHE_S + 1
    monkeypatch.setattr(mic_card.time, "monotonic", lambda: clock)
    assert mic_card.status()["mic"] == "collar"


def test_the_mic_device_row_names_the_card_and_is_unchanged_when_off(proc, monkeypatch):
    _asound(proc, running=("Dongle",))
    opened = {"label": "", "rate": 16000, "channels": 1, "agc": True, "ec": True, "ns": True,
              "inputs": ["?", "Speakerphone"]}                     # the page's frame, as all 27 rows had it
    row = session_module.mic_device_row(opened)
    assert row["card_mic"] == "array" and row["card_id"] == "Dongle" and row["label"] == ""
    monkeypatch.setattr(settings, "mic_card_status", False)
    assert set(session_module.mic_device_row(opened)) == {"label", "rate", "channels", "agc", "ec", "ns", "inputs"}


# ---- card 2 -------------------------------------------------------------------------------------------------------

def _follow_step(snap):
    return next(st for sc in snap["scenes"] for st in sc["steps"] if st["do"] == "follow")


def test_card_2_says_the_array_warning_and_still_presses(fol, proc, monkeypatch):  # noqa: F811
    _asound(proc, running=("GCK",))
    collar = _follow_step(run(event_order.snapshot()))
    assert collar["why_th"] is None
    _asound(proc, running=("Dongle",))
    mic_card.reset()
    array = _follow_step(run(event_order.snapshot()))
    assert array["ready"] == collar["ready"] is True, "a warning, never a refusal"
    assert array["why_th"] == mic_card.ARRAY_TH

    async def press():
        await begin()

    run(press())                                                        # (begin asserts the press went: ok)
    mark = event_order.STATE["marks"][event_order._key(1, 0)]
    assert mark["state"] == "done" and mark["error_th"] == mic_card.ARRAY_TH
    assert _follow_step(run(event_order.snapshot()))["mark"]["error_th"] == mic_card.ARRAY_TH


def test_on_a_pc_card_2_is_as_it_was(fol, proc, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mic_card, "ASOUND", proc / "no-proc-asound")
    assert _follow_step(run(event_order.snapshot()))["why_th"] is None

    async def press():
        await begin()

    run(press())
    assert event_order.STATE["marks"][event_order._key(1, 0)].get("error_th") is None


def test_the_ceremony_state_has_the_mic_only_when_on(proc, monkeypatch):
    from fastapi.testclient import TestClient

    from app import event_control_server as server

    _asound(proc, running=("Dongle",))
    monkeypatch.setattr(settings, "event_control_key", "staff-secret")
    with TestClient(server.app) as client:
        client.get("/ceremony-control?key=staff-secret")
        assert client.get("/ceremony/state").json()["mic"] == {
            "mic": "array", "card": "Dongle", "text_th": mic_card.ARRAY_TH, "warn": True}
        monkeypatch.setattr(settings, "mic_card_status", False)
        assert "mic" not in client.get("/ceremony/state").json()


# ---- the page -----------------------------------------------------------------------------------------------------

from tests.test_ceremony_cards import PAGE as CARDS_PAGE, _ready, real_order  # noqa: E402,F401 -- fixture
from tests.test_event_order_page import Page, _state, chromium  # noqa: E402,F401 -- fixture


def _with_mic(order, mic):
    doc = _state(order)
    if mic is not None:
        doc["mic"] = mic
    doc["follow"] = {"enabled": True, "on": False, "can_start": False}
    return doc


def test_card_2_and_the_follow_box_show_which_mic(real_order, chromium):  # noqa: F811
    # (30 Nov: the globe's card is first in the real order since 29 Nov night -- card 2 "คุยกับคุณมิกิ" is the THIRD tile)
    order = _ready(real_order)
    collar = {"mic": "collar", "card": "GCK", "text_th": mic_card.COLLAR_TH, "warn": False}
    page = Page(chromium, _with_mic(order, collar), mode=None)
    try:
        assert page.visible("#card-3 .tmic") and page.text("#card-3 .tmic") == "ไมค์: ปกเสื้อ (GCK)"
        assert "bad" not in page.page.locator("#card-3 .tmic").get_attribute("class")
        assert page.visible("#followMicCard") and page.text("#followMicCard") == "ไมค์: ปกเสื้อ (GCK)"
        # the array: the step's readiness says it (the server's why_th) -- once on the tile, red in the follow box
        array = {"mic": "array", "card": "Dongle", "text_th": mic_card.ARRAY_TH, "warn": True}
        warned = _ready(real_order)
        for sc in warned["scenes"]:
            for st in sc["steps"]:
                if st["do"] == "follow":
                    st["why_th"] = mic_card.ARRAY_TH
        page.redraw(_with_mic(warned, array))
        assert page.page.locator("#card-3").inner_text().count(mic_card.ARRAY_TH) == 1
        assert not page.page.locator("#card-3").is_disabled(), "still pressable"
        assert page.visible("#followMicCard") and page.text("#followMicCard") == mic_card.ARRAY_TH
        assert page.page.locator("#followMicCard").get_attribute("class") == "fmic"
        # no `mic` (the switch off, an older server): no line anywhere
        page.redraw(_with_mic(order, None))
        assert not page.visible("#card-3 .tmic") and not page.visible("#followMicCard")
    finally:
        page.close()


def test_the_page_never_puts_the_mic_line_in_the_tiles_key():
    """Written in place (as the globe's line): a rebuild when it changed would lose a tap at that moment."""
    view = CARDS_PAGE[CARDS_PAGE.index("  function cardView("):CARDS_PAGE.index("  function cardTile(")]
    assert "v.micLine = true" in view and "s.mic" not in view
    assert "renderMicCard(s);" in CARDS_PAGE[CARDS_PAGE.index("  function renderCards("):]
    assert json.dumps(mic_card.ARRAY_TH, ensure_ascii=False).strip('"') not in CARDS_PAGE, "the words are the server's"
