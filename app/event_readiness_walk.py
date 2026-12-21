"""The morning card's walk-safety rows (owner 26 Nov ~02:30 "อย่าให้พลาดดีกว่า": catch what stops a walk BEFORE card 1
is pressed, not on it). Part of app/event_readiness.py's GO / NO-GO, kept here so the readiness file stays the file checks
and the robot's state. Read-only, all three: nothing here moves the robot, sets a switch or writes a file.

* The front sonars. 25 Nov evening the costume, lifted by the pageant arm, hung over sonar 5 (x 0.10, z 0.52) and read
  0.18 m; the board's ultrasonic hold (`mapping.observation_map.ultra_obstacle_hold_in_front_dist` 0.5 in its config)
  then held every forward move -- the walk's "asked to go and not moving". The hold cannot be switched off per sensor on
  this firmware (CHANGELOG 25 Nov: `setsensorsmaskctrldata` unsupported, REST `impactsensor/v1/sensors` 404), so the fix
  is the costume, and the time to fix it is before the press.
* The ceremony's light switches (CEREMONY_LIGHTS) answer at all. 25 Nov 23:30: card 1 pressed 30 s after a server restart
  found all three silent and the music went into a lit room.
* The robot's Wi-Fi strength, when this process can read it: the staff phone's heartbeat and the room screen ride on it.

Every read is capped at WAIT_S and they run at once: the staff page waits for the slowest, never for the sum. A read
that has not answered is never a GO: the switch is NO-GO, the sonar is a note that says to look with the eyes.
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit

from app import event_readiness
from app.config import settings
from app.event_readiness import _row

logger = logging.getLogger("condo_voice.event_readiness")

#: How long the check waits for any of these reads. The page polls every 30 s and on "ตรวจอีกครั้ง": a silent board or
#: switch must cost it seconds, not the reads' own timeouts (a light probe's is 3 s per socket step).
WAIT_S = 2.0

# ---- the front sonars ------------------------------------------------------------------------------------------------

#: The nav board's SDK port (app/slamware_sdk.py; scripts/board_walk.py walks on it). REST has no per-sensor reading on
#: this firmware; `getsensorvalues` here does -- read on the robot 25 Nov (scratch sonar_read.py, reply kept below in the
#: tests verbatim).
SDK_PORT = 1445
#: The connect's and the one call's own timeouts: the thread is done in ~2 s even when the board says nothing.
SDK_STEP_S = 1.0
# The front sonars (FRONT_SONARS, id -> height) and the parser of `getsensorvalues` (`front_sonars`) live in
# app/slamware_sdk.py since 26 Nov (review round 6): scripts/board_walk.py reads them mid-glide too, and it cannot import
# this module (the server's settings). 1 and 2 look ±66° to the sides -- in the box they see its walls: not judged.
from app.slamware_sdk import FRONT_SONARS, front_sonars  # noqa: E402 -- re-exported: this module's readers use them here
#: Closer than this = something hanging on the robot itself. The board measures from the robot's CENTRE: with nothing
#: ahead each sonar answers 5.0 m plus its own distance from the centre (25 Nov: 0 -> 5.20 at x 0.20, 5 -> 5.10 at x 0.10,
#: 6 -> 5.11 at x 0.11, 1/2 -> 5.30 at (0.17, ±0.25)), and the body is 0.70 m long: 0.35 is its own front. The costume
#: read 0.18. A person checking from the front stands further out than this -- never a false NO-GO from staff.
SONAR_BLOCKED_M = 0.35
#: The board's own hold reaches this far ahead (its config, above): a thing at 0.35-0.5 may still hold the walk if it is
#: there at the press -- said as a note (a person at the robot's front reads like that too), never NO-GO. NOT measured
#: whether the board counts 0.5 from the centre, as its readings are, or from the front.
SONAR_HOLD_M = 0.5
SONAR_TH = "เซนเซอร์หน้า (โซนาร์) ไม่ถูกบัง"


def _sonar_name(sid: int) -> str:
    return "ตัวที่ %d (สูง %.2f ม.)" % (sid, FRONT_SONARS[sid])


def read_sonar(host: str) -> tuple[dict[int, float] | None, str]:
    """One `getsensorvalues` on its own SDK connection (closed after): (readings, "") or (None, why in Thai). Runs in a
    thread; never raises. Read-only -- the same command the 25 Nov probe ran with the robot standing."""
    from app.slamware_sdk import SlamwareSdk

    try:
        sdk = SlamwareSdk(host, SDK_PORT, timeout=SDK_STEP_S)
    except Exception as e:                               # noqa: BLE001 -- unreadable is a note
        return None, "ต่อบอร์ดไม่ได้ (%s)" % type(e).__name__
    try:
        return front_sonars(sdk.call("getsensorvalues", None, SDK_STEP_S)), ""
    except ValueError as e:
        return None, "คำตอบของบอร์ดไม่ใช่แบบที่รู้จัก (%s)" % str(e)[:60]
    except Exception as e:                               # noqa: BLE001
        return None, "บอร์ดไม่ตอบ (%s)" % type(e).__name__
    finally:
        sdk.close()


def sonar_row(readings: dict[int, float] | None, on_dock: bool, why: str = "") -> dict:
    """NO-GO only for a sonar inside the robot's own outline while she stands on the dock (nothing of the room is that
    close there; off the dock it can be a wall or a person: a note). Unread = a note, never a GO."""
    if readings is None:
        return _row(None, SONAR_TH, "อ่านเซนเซอร์ไม่ได้ (%s) — ดูด้วยตาว่าชายเสื้อไม่บังเซนเซอร์หน้าระดับเอว/อก" % (why or "ไม่รู้ผล"))
    blocked = [sid for sid in FRONT_SONARS if readings[sid] < SONAR_BLOCKED_M]
    near = [sid for sid in FRONT_SONARS if SONAR_BLOCKED_M <= readings[sid] < SONAR_HOLD_M]
    said = " · ".join("%s อ่านได้ %.2f ม." % (_sonar_name(sid), readings[sid]) for sid in blocked or near)
    if blocked and on_dock:
        return _row(False, SONAR_TH, "เซนเซอร์หน้าถูกบัง (เสื้อ?) — จัดชายเสื้อให้พ้นเซนเซอร์: %s · ถ้ายังบังอยู่ หุ่นจะไม่ยอม"
                                     "ออกเดิน (บอร์ดหยุดเมื่อเห็นของชิดหน้า) แล้วกด 'ตรวจอีกครั้ง'" % said)
    if blocked:
        return _row(None, SONAR_TH, "%s — ถ้าเป็นชายเสื้อให้จัดให้พ้นเซนเซอร์ (ตัดสินผ่าน/ไม่ผ่านเมื่อหุ่นอยู่บนแท่น)" % said)
    if near:
        return _row(None, SONAR_TH, "มีของ/คนอยู่ใกล้หน้าหุ่น: %s — ถ้ายังอยู่ตอนกด หุ่นอาจไม่ยอมออกเดิน" % said)
    # the 25 Nov costume hung over sonar 5 with the pageant arm UP; this reads her as she stands (arms down on the dock)
    return _row(True, SONAR_TH, "ตัวที่ %s ไม่มีอะไรใกล้กว่า %.2f ม. (อ่านตอนนี้ — ตอนยกแขนท่านางงาม ชายเสื้อเคยลงมาบังตัวที่ 5: "
                                "ดูด้วยตาตอนซ้อม)" % ("/".join(str(s) for s in FRONT_SONARS), SONAR_BLOCKED_M))


async def _sonar_row() -> dict | None:
    """None (no row) where there is no board to ask (the PC, the sales room). Not while a walk or a pose search holds the
    board: what is in front of a walking robot is the room, and the walk's own SDK connection is busy."""
    from app import event_walk, robot_chassis

    if not robot_chassis.configured():
        return None
    host = urlsplit(settings.robot_chassis_url.strip()).hostname
    if not host:
        return None
    if event_walk.walking() or event_walk.pose_busy():
        return _row(None, SONAR_TH, "ตรวจได้เมื่อหุ่นไม่ได้เดิน")
    h = event_walk.health_view()
    on_dock = bool(h.get("known") and h.get("board") and h.get("docking") == "on_dock")
    task = _task("sonar", read_sonar, host)
    done, _ = await asyncio.wait({task}, timeout=WAIT_S)
    if not done:
        return sonar_row(None, on_dock, "บอร์ดไม่ตอบภายใน %g วิ" % WAIT_S)
    readings, why = task.result()
    return sonar_row(readings, on_dock, why)


# ---- the ceremony's lights -------------------------------------------------------------------------------------------

LIGHTS_TH = "สวิตช์ไฟพิธีตอบทุกตัว"


def lights_row(results: list[dict]) -> dict:
    """`event_tour._probe`'s answers (one per switch address): NO-GO when one did not answer, with its address and why."""
    bad = [r for r in results if not r.get("ok")]
    if not bad:
        return _row(True, LIGHTS_TH, "ตอบ %d/%d ตัว (ถามสถานะอย่างเดียว ไม่ได้สั่งไฟ)" % (len(results), len(results)))
    names = " · ".join("%s (%s)" % (r.get("ip"), r.get("reason") or r.get("why") or "ไม่ตอบ") for r in bad)
    return _row(False, LIGHTS_TH, "ไม่ตอบ %d/%d ตัว: %s — ไฟจะไม่ดับ/ติดตามคิว: เช็คว่าสวิตช์มีไฟเข้าและอยู่ Wi-Fi วงเดียวกับหุ่น "
                                  "แล้วกด 'ตรวจอีกครั้ง' (ครั้งแรกหลังเปิดเครื่องอาจตอบช้า)" % (len(bad), len(results), names))


async def _lights_row() -> dict | None:
    """Every switch of CEREMONY_LIGHTS asked Switch.GetStatus at once (`event_tour._probe`, the keep-warm's own read --
    never Switch.Set). None when nothing is set. A probe still out when the cap ends is NO-GO "ไม่ตอบภายใน 2 วิ" and is
    left running: a check that comes while it is still out ("ตรวจอีกครั้ง" at once) waits on it, not on a second ask
    beside it (25 Nov 23:42: a first contact took 2.4 s, the second ~0.1). One that has answered is asked again: an
    answer is only as good as now."""
    from app import event_tour

    ips = sorted({ip for entries in event_tour.lights_plan().values() for _, targets in entries for ip, _ in targets})
    if not ips:
        return None
    tasks = {ip: _task("light:" + ip, event_tour._probe, ip) for ip in ips}
    await asyncio.wait(set(tasks.values()), timeout=WAIT_S)
    results = [tasks[ip].result() if tasks[ip].done()
               else {"ip": ip, "ok": False, "reason": "ไม่ตอบภายใน %g วิ" % WAIT_S} for ip in ips]
    return lights_row(results)


# ---- the robot's Wi-Fi -----------------------------------------------------------------------------------------------

#: The kernel's wireless table. Readable by the server's user (`nobody`, under su) is NOT known: the robot was off when
#: this was written. Unreadable, absent, or no associated interface = no row. The app does not send the RSSI (checked
#: 26 Nov), and dumpsys / su are not for a page's poll.
WIRELESS = Path("/proc/net/wireless")
WIFI_OK_DBM = -70
WIFI_TH = "สัญญาณ Wi-Fi ของหุ่น"


def wifi_dbm(text: str) -> tuple[float | None, str]:
    """(dBm, interface) from /proc/net/wireless -- two header lines, then "wlan0: 0000   54.  -56.  -256 ...": status,
    link, level, noise. A level in 156..255 is the old unsigned encoding (200 = -56). 0 = not associated: not a reading.
    wlan0 first, else the first interface with a reading."""
    found: dict[str, float] = {}
    for line in text.splitlines()[2:]:
        name, sep, rest = line.partition(":")
        fields = rest.split()
        if not sep or len(fields) < 3:
            continue
        try:
            level = float(fields[2].rstrip("."))
        except ValueError:
            continue
        if 156 <= level <= 255:
            level -= 256
        if -110 <= level < 0:
            found.setdefault(name.strip(), level)
    if not found:
        return None, ""
    name = "wlan0" if "wlan0" in found else next(iter(found))
    return found[name], name


def wifi_row(path: Path | None = None) -> dict | None:
    try:
        text = (path or WIRELESS).read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    dbm, name = wifi_dbm(text)
    if dbm is None:
        return None
    if dbm >= WIFI_OK_DBM:
        return _row(True, WIFI_TH, "%d dBm (%s)" % (round(dbm), name))
    return _row(None, WIFI_TH, "อ่อน %d dBm (ควรดีกว่า %d) — มือถือคุม/จอห้องอาจสะดุดตอนหุ่นเดิน: ย้ายเราเตอร์ให้ใกล้ขึ้น"
                % (round(dbm), WIFI_OK_DBM))


# ---- together --------------------------------------------------------------------------------------------------------

_cache: dict = {"at": 0.0, "rows": None}
#: The reads still out, per loop: a slow one is taken up by the next check, not asked again beside it.
_running: dict = {"loop": None, "tasks": {}}


def _task(key: str, fn, *args) -> asyncio.Task:
    loop = asyncio.get_running_loop()
    if _running["loop"] is not loop:                     # a loop that is gone (the tests: one per test) owns nothing now
        _running.update(loop=loop, tasks={})
    task = _running["tasks"].get(key)
    if task is None or task.done():
        task = loop.create_task(asyncio.to_thread(fn, *args))
        _running["tasks"][key] = task
    return task


async def rows(*, fresh: bool = False) -> list[dict]:
    """The rows, read at once and kept CACHE_S like the file checks (the page polls every 30 s; "ตรวจอีกครั้ง" = fresh).
    A part that fails is still a row -- the card must come up: the lights' is NO-GO (a check that cannot run is not a
    switch that answered, as _files says it), the sonar's and the Wi-Fi's a note (unknown is never their GO either)."""
    now = time.monotonic()
    if not fresh and _cache["rows"] is not None and now - _cache["at"] <= event_readiness.CACHE_S:
        return list(_cache["rows"])
    parts = (("sonar", _sonar_row()), ("lights", _lights_row()), ("wifi", asyncio.to_thread(wifi_row)))
    got = await asyncio.gather(*(c for _, c in parts), return_exceptions=True)
    out = []
    for (name, _), row in zip(parts, got):
        if isinstance(row, BaseException):
            logger.error("readiness: the walk's %s check", name, exc_info=row)
            row = _row(False if name == "lights" else None,
                       {"sonar": SONAR_TH, "lights": LIGHTS_TH, "wifi": WIFI_TH}[name], "ตรวจไม่ได้ (%s)" % type(row).__name__)
        if row is not None:
            out.append(row)
    _cache.update(rows=out, at=now)
    return list(out)


def reset() -> None:
    _cache.update(at=0.0, rows=None)
    _running.update(loop=None, tasks={})
