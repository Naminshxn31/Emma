"""Which USB microphone Android is reading right now: the GCK collar receiver or the robot's own Bothlent array.

Log review 28 Nov 2026 (.tmp/logreview-1128/report.md sections 1 and 6): the robot has two USB capture devices and
Android takes one of them at boot, by race (11:09 the collar, 11:51 the array). On the array card 2 played the right
line for 1 of Khun Miki's 16 questions; on the collar 15/19 in the morning and 17/19 after the fix. Nothing said which
one was live: the `mic_device` row's label was "" in all 27 rows ("?", "Speakerphone"), and the only way to tell was the
collar's noise gate (exact-zero frames between phrases).

The kernel says it plainly: /proc/asound/cards lists each card by id (" 0 [GCK            ]: USB-Audio - GCK"), and
/proc/asound/card<N>/pcm<D>c/sub<S>/status is "state: RUNNING" for the stream being captured, "closed" otherwise
(read on the robot 28 Nov: card 0 GCK RUNNING; the array, powered off by MIC_PREFER_COLLAR, absent). The server runs
as `nobody`: the files are world-readable on the robot (-r--r--r-- root), and anything that is not -- or missing (a
PC), or unreadable -- is "unknown", never an error. Cached CACHE_S: the ceremony page polls.

MIC_CARD_STATUS off (the default) = `status()` is "unknown" without reading anything, and every caller is as before.
"""
from __future__ import annotations

import logging
import os
import re
import stat
import time
from pathlib import Path

logger = logging.getLogger("condo_voice.mic_card")

#: Where the kernel's sound cards are (tests point it at a folder of their own).
ASOUND = Path("/proc/asound")
#: A reading is reused this long (the ceremony page polls about once a second, per phone).
CACHE_S = 3.0
#: The cards by their ALSA id (the bracket in /proc/asound/cards) -- or a word of the card's own name.
COLLAR_IDS = ("gck",)
ARRAY_IDS = ("dongle",)
_ARRAY_NAMES = ("bothlent",)

COLLAR_TH = "ไมค์: ปกเสื้อ (GCK)"
ARRAY_TH = "ไมค์หุ่น (อาร์เรย์) — ไมค์ปกเสื้อไม่ได้ใช้อยู่"
UNKNOWN_TH = "ไมค์: ไม่ทราบว่าตัวไหน"

_CARD = re.compile(r"^\s*(\d+)\s+\[([^\]]*)\]\s*:\s*(.*)$")
_STOCK: dict = {}


def reset() -> None:
    _STOCK.clear()


def on() -> bool:
    from app.config import settings

    return bool(settings.mic_card_status)


def _read(path: Path) -> str | None:
    """The file's text when anybody may read it (the server is `nobody`: world-readable or nothing); None otherwise."""
    try:
        if not (os.stat(path).st_mode & stat.S_IROTH):
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def _kind(card_id: str, name: str) -> str | None:
    cid, low = card_id.strip().lower(), name.lower()
    if cid in COLLAR_IDS or any(re.search(r"\b%s\b" % k, low) for k in COLLAR_IDS):
        return "collar"
    if cid in ARRAY_IDS or any(k in low for k in _ARRAY_NAMES):
        return "array"
    return None


def _running(number: str) -> bool | None:
    """True = a capture stream of card <number> is RUNNING; False = all of them read, none running; None = none could
    be read."""
    seen = False
    try:
        statuses = sorted((ASOUND / ("card%s" % number)).glob("pcm*c/sub*/status"))
    except OSError:
        return None
    for path in statuses:
        text = _read(path)
        if text is None:
            continue
        seen = True
        if re.search(r"^\s*state:\s*RUNNING\b", text, re.M):
            return True
    return False if seen else None


def _measure() -> dict:
    out = {"mic": "unknown", "card": None, "running": [], "present": []}
    cards = _read(ASOUND / "cards")
    if cards is None:
        return out
    kinds = {}
    for line in cards.splitlines():
        m = _CARD.match(line)
        if not m:
            continue
        number, card_id, name = m.group(1), m.group(2).strip(), m.group(3)
        out["present"].append(card_id)
        running = _running(number)
        if running:
            out["running"].append(card_id)
            kind = _kind(card_id, name)
            if kind is not None:
                kinds.setdefault(kind, card_id)
    # the collar wins when both run (the array may be held by the app itself -- DOA -- while the call reads the GCK)
    for kind in ("collar", "array"):
        if kind in kinds:
            out.update(mic=kind, card=kinds[kind])
            return out
    if out["running"]:
        out["card"] = out["running"][0]           # some other capture (the codec, HDMI in): not ours to name
    return out


def status(*, fresh: bool = False) -> dict:
    """{"mic": "collar" | "array" | "unknown", "card": the running card's ALSA id or None, "running": [ids],
    "present": [ids], "text_th": what the staff page says, "warn": True only for the array}. Never raises."""
    if not on():
        return {"mic": "unknown", "card": None, "running": [], "present": [], "text_th": UNKNOWN_TH, "warn": False}
    held = _STOCK.get("status")
    now = time.monotonic()
    if not fresh and held is not None and now - held[0] < CACHE_S:
        return dict(held[1])
    try:
        got = _measure()
    except Exception:                                    # noqa: BLE001 -- a reading, never an error
        logger.exception("mic card: reading /proc/asound")
        got = {"mic": "unknown", "card": None, "running": [], "present": []}
    got["text_th"] = {"collar": COLLAR_TH + ("" if got["card"] == "GCK" else " [%s]" % got["card"]),
                      "array": ARRAY_TH}.get(got["mic"], UNKNOWN_TH)
    got["warn"] = got["mic"] == "array"
    _STOCK["status"] = (now, got)
    return dict(got)


def warning_th() -> str | None:
    """The card-2 warning (the order's follow step, app/event_order.py): the array is live, the collar is not. None
    otherwise -- the collar, unknown, the switch off. Never a refusal."""
    try:
        s = status()
        return ARRAY_TH if s["mic"] == "array" else None
    except Exception:                                    # noqa: BLE001
        return None


def row() -> dict:
    """The `mic_device` row's fields (session.mic_device_row): read fresh -- the page has just opened its mic. {} with
    the switch off: the row is as it was."""
    if not on():
        return {}
    s = status(fresh=True)
    return {"card_mic": s["mic"], "card_id": s["card"]}
